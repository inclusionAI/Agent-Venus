// Adapt tool values for the browser transport.
import {cleanUrl} from './snapshot.js';

export const taskTools=new Set(['create_plan','update_plan','finished','call_user']);
const limitedTools=new Set(['browser_code','command']);
export function limitActionText(text,max=5000) {
  const chars=Array.from(String(text));
  if(chars.length<=max)return String(text);
  const suffix=`\n[TRUNCATED: action output was ${chars.length} characters; limited to ${max} characters including this notice. Narrow the query or read a smaller section.]`;
  return chars.slice(0,Math.max(0,max-suffix.length)).join('')+suffix;
}
export function historyResponseText(message,compacted=false) {
  let content=String(message.content||'').trim();
  try {const parsed=JSON.parse(content);if(parsed&&typeof parsed==='object'&&Array.isArray(parsed.native_tool_calls))content='';}catch{}
  const prefix=content.split(/<(?:action|tool_call)(?:\s|>)/i)[0];
  if(compacted) {
    const conclusion=[...prefix.matchAll(/<conclusion\s*>([\s\S]*?)<\/conclusion\s*>/gi)].map(m=>m[1].trim()).find(Boolean);
    return conclusion?`<think>\n\n</think>\n<conclusion>${conclusion}</conclusion>`:'';
  }
  let reasoning=String(message.reasoning_content||'').trim();
  const inline=content.match(/^<think>([\s\S]*?)<\/think>\s*/);
  if(inline) {
    const embedded=inline[1].trim();
    if(reasoning&&embedded&&embedded!==reasoning)reasoning+='\n\n'+embedded;
    else if(!reasoning)reasoning=embedded;
    content=content.slice(inline[0].length);
  }else if(reasoning&&content===reasoning)content='';
  if(!reasoning&&!content)return message.tool_calls?.length?'<think>\n\n</think>\n':'';
  return `<think>\n${reasoning}\n</think>\n${content}`;
}
export function prepareMidtrainMessages(messages) {
  const merged=[];
  for(const source of messages) {
    const message=structuredClone(source);
    if(message.role==='assistant') {
      let content=message.content||'';
      if('reasoning_content' in message){content=`<think>\n${message.reasoning_content||''}\n</think>\n\n${content}`;delete message.reasoning_content;}
      else {
        content=content.trim();
        if(content.includes('<think>')&&content.includes('</think>')) {
          const end=content.indexOf('</think>'),before=content.slice(0,end),reasoning=before.slice(before.lastIndexOf('<think>')+7).trim();
          content=`<think>\n${reasoning}\n</think>\n\n${content.slice(end+8).replace(/^\n+/,'')}`;
        }
      }
      message.content=content;
      const previous=merged.at(-1);
      if(previous?.role==='assistant'&&!previous.tool_calls?.length) {
        previous.content+=content;if(message.tool_calls?.length)previous.tool_calls=message.tool_calls;continue;
      }
    }
    merged.push(message);
  }
  for(const message of merged)if(message.role==='assistant') {
    const match=message.content.match(/^<think>\n([\s\S]*?)\n<\/think>\n\n/);
    if(match){message.reasoning_content=match[1];message.content=message.content.slice(match[0].length);}
  }
  return merged;
}

export function nativeToolReply(call,record) {
  const name=call.function.name,raw=record?.result||{},ok=Boolean(record?.ok);
  const error=ok?null:(record?String(raw.error||'Action execution failed.'):'Tool call was not executed.');
  let value=null;
  if(ok) {
    if(Array.isArray(raw.products))value=raw.products.length?structuredClone(raw.products):null;
    else if(name==='browser_code'){
      if(raw.value!=null)value=[typeof raw.value==='string'?{type:'text',text:JSON.stringify(raw.value)}:{type:'json',value:raw.value}];
    } else if(name==='command'){
      const streams=['stdout','stderr'].filter(stream=>raw[stream]?.trim());
      if(streams.length)value=streams.map(stream=>({type:'text',text:raw[stream].trim(),stream}));
    } else if(['snapshot','find_pattern','screenshot'].includes(name)&&raw.text)value=[{type:'text',text:raw.text}];
    else if(raw.image||record.image)value=[];
    else if(taskTools.has(name)) {
      value=raw.changes?[{type:'json',value:raw.changes}]:['create_plan','update_plan'].includes(name)
        ?[{type:'json',value:{revision:raw.revision??null,changes:'unavailable in this recorded event; read plan.json for current node IDs'}}]
        :raw.content?[{type:'text',text:raw.content}]:null;
    } else if(name==='review_file') {
      const {trajectory,metadata,status,...data}=raw;
      if(Object.keys(data).length)value=[{type:'json',value:data}];
    }
  }
  const imageProducts=[];
  for(const product of value||[])if(product.type==='image'&&product.dataUrl){
    imageProducts.push([product,product.dataUrl]);delete product.dataUrl;
  }
  const reply={role:'tool',tool_call_id:call.id,content:{name,status:ok?'success':'error',result:{value,error}},images:[]};
  for(const [product,url] of imageProducts)product.images=attachToolImage(reply,{type:'image_url',image_url:{url}});
  if(ok&&(record.image||raw.image)) {
    const marker=attachToolImage(reply,{type:'image_url',image_url:{url:record.image||raw.image}});
    reply.content.result.value=[...(reply.content.result.value||[]),{type:'image',images:marker}];
  }
  if(limitedTools.has(name)) {
    if(error)reply.content.result.error=limitActionText(error);
    value=reply.content.result.value;
    if(value) {
      const textProducts=value.filter(p=>p.type!=='image'),imageProducts=value.filter(p=>p.type==='image'),serialized=JSON.stringify(textProducts);
      if(Array.from(serialized).length>5000)reply.content.result.value=[{type:'text',text:limitActionText(serialized)},...imageProducts];
    }
  }
  return reply;
}
export function attachToolImage(reply,image) {
  let index=reply.images.length,marker=`__venus_image_${index}__`;
  while(JSON.stringify(reply.content).includes(marker)||reply.images.some(item=>item.marker===marker))marker=`__venus_image_${++index}__`;
  reply.images.push({marker,image});return marker;
}
export function serializeToolReply(reply) {
  const body=JSON.stringify(reply.content);
  if(!reply.images.length){reply.content=body;delete reply.images;return reply;}
  const parts=[];let cursor=0;
  const byMarker=new Map(reply.images.map(({marker,image})=>[marker,image]));
  for(const match of body.matchAll(/__venus_image_\d+__/g))if(byMarker.has(match[0])) {
    if(match.index>cursor)parts.push({type:'text',text:body.slice(cursor,match.index)});
    parts.push(byMarker.get(match[0]));cursor=match.index+match[0].length;
  }
  if(cursor<body.length)parts.push({type:'text',text:body.slice(cursor)});
  reply.content=parts;delete reply.images;return reply;
}

export function currentRuntimeText(state,cutoff) {
  const counts=new Map();
  for(const turn of state.turns||[])for(const result of turn.results||[])if(['snapshot','find_pattern'].includes(result.name)) {
    const page=result.page||result.result||{},key=JSON.stringify([page.page_id||'',cleanUrl(page.url||'')]);counts.set(key,(counts.get(key)||0)+1);
  }
  const quote=value=>{
    const text=String(value??''),delimiter=text.includes("'")&&!text.includes('"')?'"':"'";
    return delimiter+text.replace(/\\/g,'\\\\').replaceAll(delimiter,'\\'+delimiter).replace(/\n/g,'\\n').replace(/\r/g,'\\r').replace(/\t/g,'\\t')+delimiter;
  };
  const tabs=(state.tabs||[]).map(tab=>{
    const id=tab.page_id||tab.targetId||'',url=cleanUrl(tab.url||'');
    return `- index=${tab.index} page_id=${id} active=${tab.active?'True':'False'} url=${quote(url)} title=${quote(tab.title)} this page has been snapshot or searched for ${counts.get(JSON.stringify([id,url]))||0} times.`;
  });
  const artifacts=(state.contextArtifacts||[]).slice(-20).map(file=>typeof file==='string'?`- kind=file path=${quote(file)}`:`- kind=${file.kind||file.type||'file'} path=${quote(file.path||file.name)}`);
  const platform={mac:'macOS',macos:'macOS',darwin:'macOS',linux:'Linux',windows:'Windows'}[String(state.platform||'').toLowerCase()]||state.platform||'unknown';
  let feedback=state.step-1>cutoff&&state.feedback?state.feedback:'(none)';
  const last=state.turns?.at(-1)?.results?.at(-1);if(limitedTools.has(last?.name))feedback=limitActionText(feedback);
  return `<runtime_state>\nBrowser platform: ${platform}.\nstatus=${state.status||'running'} step=${state.step}/${state.maxSteps??''}\nworkspace_path:${state.workspaceLocation?.path||''}\nruntime_feedback=${feedback}\ntabs:\n${tabs.join('\n')||'- (none)'}\nartifacts:\n${artifacts.join('\n')||'- (none)'}\n</runtime_state>`;
}
