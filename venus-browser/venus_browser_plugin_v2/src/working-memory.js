import {actionKind} from './context-compiler.js';
import {nativeToolReply} from './context-messages.js';
import {MEMORY_UPDATE} from './prompt-templates.js';
import {requestModel} from './model-client.js';
import {cleanUrl} from './snapshot.js';

function excerpt(value,limit) {
  const text=typeof value==='string'?value:JSON.stringify(value);
  const chars=Array.from(text);
  return chars.length<=limit?text:chars.slice(0,Math.floor(limit*2/3)).join('')+' …[excerpt]… '+chars.slice(-Math.floor(limit/3)).join('');
}

export function memoryTrajectory(turns,covered,through) {
  const rows=[];
  for(const {step,message,results} of turns) {
    if(step<=covered||step>through)continue;
    const content=message.content?.trim();
    if(content&&!content.startsWith('{"native_tool_calls"'))rows.push({step,actor_statement:excerpt(content,900)});
    for(const record of results) {
      if(['load_skills','search_skills'].includes(record.name))continue;
      const call=message.tool_calls.find(c=>c.id===record.id);
      if(!call)continue;
      const action=actionKind(record.name),metadata=record.result?.metadata||{};
      let args={};
      try {args=JSON.parse(call.function.arguments);}catch{}
      if(metadata.script_path)args={script_path:metadata.script_path,mode:metadata.script_mode,
        sha256:metadata.script_sha256?.slice(0,12),param_keys:Object.keys(args.params||{}),...args};
      const {value,error}=nativeToolReply(call,record).content.result;
      rows.push({step,action,ok:record.ok,url:excerpt(cleanUrl(record.page?.url||''),350),
        args:excerpt(args,1600),result:excerpt(error??(action==='file.review'?'':value)??'',action==='browser.snapshot'?3200:4800)});
    }
  }
  return rows;
}

export function memoryUpdater(state,settings,workspace,signal,onUsage,event) {
  const rpc=(op,params)=>workspace.client.workspace(workspace.id,op,{runId:state.runId,...params});
  return async request=>{
    if('budget' in request)return rpc('memory_render',request);
    const {through,reason}=request,from=(state.memory?.covered||0)+1;
    const page=state.tabs.find(tab=>tab.active)||state.observation||{};
    const {messages,error}=await rpc('memory_prepare',{...request,step:state.step,goal:state.task,
      budget:settings.workingMemoryTokens??8192,system:MEMORY_UPDATE,plan:state.plan,
      observation:{page_id:page.page_id||page.targetId||'',title:page.title||'',url:page.url||'',tabs:state.tabs},
      rows:memoryTrajectory(state.turns,from-1,through)});
    const data={through,usage:{}};
    if(error)data.error=error;
    else try {
      const {message,usage}=await requestModel(settings,messages,[],signal,undefined,onUsage);
      data.usage={prompt_tokens:usage.prompt_tokens||0,completion_tokens:usage.completion_tokens||0};
      if(message.tool_calls?.length)throw new Error('Unexpected memory tool call');
      data.content=message.content;
    } catch(e) {
      signal.throwIfAborted();
      data.error=e.name||'ModelError';
    }
    const result=await rpc('memory_commit',data);
    const {text,...info}=result;
    await event('memory.updated',{...info,through_step:through,from_step:from,reason,...data.usage});
    return result;
  };
}
