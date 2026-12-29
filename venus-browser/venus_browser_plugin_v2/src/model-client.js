import { normalizeApiEndpoint, DEFAULT_TEMPERATURE } from './settings.js';
import { DEFAULT_OUTPUT_TOKENS } from './context-budget.js';
import { delay } from './browser-executor.js';

const IDLE_TIMEOUT = 120_000;
const USAGE_GRACE = 5_000;
// Remember unsupported optional parameters only for the current provider and settings.
const rejectedOptions = new WeakMap();
const reasoningOf = value => value.reasoning_content || value.reasoning || '';
export class ModelOutputTruncatedError extends Error {
  constructor(message='模型输出被截断，请调整模型端输出长度限制') {
    super(message);
    this.code='MODEL_OUTPUT_TRUNCATED';
  }
}

function appendToolDelta(calls, delta) {
  const index = delta?.index;
  if (!Number.isSafeInteger(index) || index < 0) throw new Error('流式工具调用缺少有效的 index');
  if (delta.type != null && delta.type !== '' && delta.type !== 'function') {
    throw new Error('流式工具调用类型必须是 function');
  }
  const call = calls.get(index) ?? {id:'', type:'function', function:{name:'', arguments:''}};
  const {name, arguments:args} = delta.function ?? {};
  if ([delta.id, name, args].some(value => value != null && typeof value !== 'string')) {
    throw new Error('流式工具调用的 ID、名称和参数片段必须是字符串');
  }
  call.id += delta.id ?? '';
  call.function.name += name ?? '';
  call.function.arguments += args ?? '';
  calls.set(index, call);
}

function completeStreamCalls(finish, calls) {
  if (finish === 'length') throw new ModelOutputTruncatedError();
  if (finish == null) throw new Error('模型响应流中断，缺少结束标记 finish_reason，已停止执行。');
  if (finish !== 'stop' && finish !== 'tool_calls') throw new Error('模型响应未正常结束，finish_reason=' + finish);
  if (finish === 'tool_calls' && !calls.size) throw new Error('模型返回 tool_calls 结束标记，但没有工具调用');
  const ids = new Set();
  return [...calls.keys()].sort((a,b) => a-b).map(index => {
    const call = calls.get(index);
    if (!call.id || !call.function.name || ids.has(call.id)) {
      throw new Error('流式工具调用缺少 ID、名称或存在重复 ID');
    }
    ids.add(call.id);
    let args;
    try { args = JSON.parse(call.function.arguments); }
    catch { throw new Error('流式工具参数不完整或不是有效的 JSON'); }
    if (!args || typeof args !== 'object' || Array.isArray(args)) {
      throw new Error('流式工具参数必须是 JSON 对象');
    }
    return call;
  });
}

export async function readCompletion(response,onText=()=>{},{signal,onProgress,usage={}}={}) {
  if(!response.headers.get('content-type')?.includes('text/event-stream'))return response.json();
  const reader=response.body.getReader(), decoder=new TextDecoder(), calls=new Map();
  let buffer='', content=null, reasoning='', finish=null;
  function event(block) {
    const data=block.split('\n').filter(l=>l.startsWith('data:')).map(l=>l.slice(5).trimStart()).join('\n').trim();
    if(!data)return;
    if(data==='[DONE]')return true;
    const item=JSON.parse(data);
    if(item.error)throw new Error('模型 API 返回错误：'+(item.error.message || item.error.code || '未知错误'));
    if(item.usage) {
      const details=usage.prompt_tokens_details;
      Object.assign(usage,item.usage);
      if(item.usage.prompt_tokens_details)usage.prompt_tokens_details={...details,...item.usage.prompt_tokens_details};
    }
    const choices=item.choices ?? [];
    if(!Array.isArray(choices) || choices.length>1 || (choices.length && choices[0]?.index!==0)) {
      throw new Error('流式响应仅支持 index 为 0 的单个候选结果');
    }
    if(!choices.length)return;
    const choice=choices[0], delta=choice.delta ?? {};
    const text=delta.content, thought=reasoningOf(delta), tools=delta.tool_calls ?? [];
    if((text!=null && typeof text!=='string') || typeof thought!=='string' || !Array.isArray(tools)) {
      throw new Error('流式响应的内容或工具调用格式无效');
    }
    if(finish!=null && (text || thought || tools.length))throw new Error('流式响应在结束标记后仍包含生成内容');
    if(text!=null) {
      content=(content ?? '')+text;
      if(text)onText(content);
    }
    reasoning+=thought;
    for(const tool of tools)appendToolDelta(calls,tool);
    if(choice.finish_reason!=null) {
      if(finish!=null && finish!==choice.finish_reason)throw new Error('流式响应包含冲突的结束标记');
      finish=choice.finish_reason;
    }
  }
  try {
    stream: while(true) {
      let chunk;
      try {chunk=await reader.read();}
      catch(error) {
        signal?.throwIfAborted();
        // A completed choice may be followed by a separate, optional usage event.
        if(finish)break;
        throw error;
      }
      const {done,value}=chunk;
      buffer+=decoder.decode(value,{stream:!done});
      buffer=buffer.replace(/\r\n/g,'\n');
      let i;
      while((i=buffer.indexOf('\n\n'))>=0) {
        if(event(buffer.slice(0,i)))break stream;
        buffer=buffer.slice(i+2);
      }
      if(done){if(buffer.trim())event(buffer);break;}
      if(value.length)onProgress?.(finish);
    }
  }finally{
    // [DONE] ends the response even if a proxy keeps the HTTP connection open.
    reader.cancel().catch(()=>{});
    reader.releaseLock();
  }
  signal?.throwIfAborted();
  const tool_calls=completeStreamCalls(finish,calls);
  return {choices:[{message:{role:'assistant',content,reasoning_content:reasoning,tool_calls},finish_reason:finish}],usage};
}

function modelError(error,signal,timeout) {
  if(signal?.aborted)return signal.reason;
  if(timeout.aborted)return timeout.reason;
  if(error.name==='AbortError'||/BodyStreamBuffer was aborted/i.test(error.message))
    return new Error('模型响应流中断，未收到完整结果。请检查网络或模型服务后重试。',{cause:error});
  return error;
}

async function unsupportedOptions(response) {
  if(![400,422].includes(response.status))return [];
  const text=await response.text();
  let detail;
  try {detail=JSON.parse(text);} catch {detail=text;}
  // Validation errors can echo the entire request. Only inspect error fields.
  const errors=detail?.error ?? detail?.detail ?? detail;
  const fields=[errors].flat().flatMap(item=>typeof item==='string'?[item]:[item?.param,item?.loc,item?.message,item?.msg,item?.code]);
  const rejected=[];
  if(fields.some(value=>/\b(stream_options|include_usage)\b/i.test(String(value))))rejected.push('stream_options');
  if(fields.some(value=>/\bchat_template_kwargs\b/i.test(String(value))))rejected.push('chat_template_kwargs');
  return rejected;
}

export async function requestModel(settings,messages,tools,signal,onText,onUsage=async()=>{}) {
  if(!settings.model || !settings.apiUrl)throw new Error('请先配置模型 API URL 和 Model');
  const endpoint=normalizeApiEndpoint(settings.apiUrl);
  const provider=JSON.stringify([endpoint,settings.model]);
  const body={model:settings.model,messages,max_tokens:settings.contextOutputTokens??DEFAULT_OUTPUT_TOKENS,temperature:settings.temperature??DEFAULT_TEMPERATURE,stream:true,
    ...(tools?.length?{tools,tool_choice:'auto',parallel_tool_calls:tools.some(tool=>tool.function?.name==='search_skills')}:{})};
  const cached=rejectedOptions.get(settings);
  const rejected=cached?.provider===provider?cached.options:new Set();
  if(!rejected.has('stream_options'))body.stream_options={include_usage:true};
  if(!rejected.has('chat_template_kwargs'))body.chat_template_kwargs={thinking:true};
  for(let attempt=0;attempt<3;attempt++) {
    signal?.throwIfAborted();
    const timeout=new AbortController(),combined=signal?AbortSignal.any([signal,timeout.signal]):timeout.signal;
    let timer,waitingForUsage=false;
    function onProgress(finish) {
      if(waitingForUsage)return;
      waitingForUsage=Boolean(finish);
      clearTimeout(timer);
      // Bound the optional tail independently from the active generation timeout.
      timer=waitingForUsage
        ? setTimeout(()=>timeout.abort(),USAGE_GRACE)
        : setTimeout(()=>timeout.abort(new Error('模型服务连续 120 秒未返回数据，请稍后重试。')),IDLE_TIMEOUT);
    }
    const requestedAt=new Date().toISOString();
    let result;
    onProgress();
    try {
      let response;
      try {
        response=await fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/json',...(settings.apiKey?{Authorization:`Bearer ${settings.apiKey}`}:{})},body:JSON.stringify(body),signal:combined});
      }catch(error){
        await onUsage({}, {requestedAt});
        if(attempt===2||combined.aborted)throw modelError(error,signal,timeout.signal);
        await delay(500*2**attempt,signal);continue;
      }
      onProgress();
      if(!response.ok) {
        // Only retry a rejected parameter before generation, never a partial stream.
        const unsupported=await unsupportedOptions(response).catch(()=>[]);
        if(unsupported.some(key=>Object.hasOwn(body,key))) {
          for(const key of unsupported){delete body[key];rejected.add(key);}
          rejectedOptions.set(settings,{provider,options:rejected});
          attempt--;
          continue;
        }
        await onUsage({}, {requestedAt});
        const retry=response.status===429 || response.status>=500;
        if(retry && attempt<2){await response.body?.cancel();await delay(500*2**attempt,signal);continue;}
        throw new Error(`模型 API 请求失败：HTTP ${response.status} ${response.statusText}`);
      }
      const usage={};
      try {
        result=await readCompletion(response,onText,{signal,onProgress,usage});
        signal?.throwIfAborted();
      } catch(error) {
        await onUsage(usage, {requestedAt});
        throw modelError(error,signal,timeout.signal);
      }
    }finally{clearTimeout(timer);}
    // Record billable output even when it was truncated or the response is invalid.
    await onUsage(result.usage||{}, {requestedAt});
    const choice=result.choices?.[0];
    if(choice?.finish_reason==='length')throw new ModelOutputTruncatedError();
    const message=choice?.message;
    if(!message)throw new Error('模型响应缺少 choices[0].message');
    const reasoning=reasoningOf(message), calls=message.tool_calls;
    const content=message.content ?? (calls?.length?'':reasoning);
    return {message:{role:'assistant',content:content.trim(),...(reasoning?{reasoning_content:reasoning}:{}),...(calls?.length?{tool_calls:calls}:{})},usage:result.usage||{}};
  }
}
