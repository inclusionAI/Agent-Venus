// Port of browser_venus/context_budget.py: usage-anchored incremental estimates.
export const DEFAULT_CONTEXT_WINDOW = 262144;
export const DEFAULT_OUTPUT_TOKENS = 16384;
export function contextThreshold({contextWindow=DEFAULT_CONTEXT_WINDOW,contextOutputTokens=DEFAULT_OUTPUT_TOKENS,contextHeadroomTokens=65536}={}) {
  if(contextWindow===null)return null;
  if(!Number.isInteger(contextWindow)||contextWindow<=0||!Number.isInteger(contextOutputTokens)||contextOutputTokens<=0||!Number.isInteger(contextHeadroomTokens)||contextHeadroomTokens<0)throw new Error('Invalid context budget');
  const threshold=Math.floor(Math.min(contextWindow*.8,contextWindow-contextOutputTokens-contextHeadroomTokens));
  if(threshold<=0)throw new Error('Context window must exceed output budget plus headroom');
  return threshold;
}
function imageCost(url) {
  // Same 28-pixel patch estimate as upstream; unknown image reserves 16384.
  try {
    const data=Uint8Array.from(atob(url.split(',')[1]),c=>c.charCodeAt(0)),view=new DataView(data.buffer);
    let width,height;
    if(data[0]===137&&data[1]===80){width=view.getUint32(16);height=view.getUint32(20);}
    else if(data[0]===255&&data[1]===216) {
      for(let i=2;i+8<data.length;) {
        if(data[i]!==255)break;
        const marker=data[i+1];
        if([0xc0,0xc1,0xc2].includes(marker)){height=view.getUint16(i+5);width=view.getUint16(i+7);break;}
        const length=view.getUint16(i+2);if(length<2)break;i+=length+2;
      }
    }
    if(width&&height)return Math.ceil(width/28)*Math.ceil(height/28)+32;
  }catch{}
  return 16384;
}
export function estimateRequestTokens(messages,tools=[]) {
  let images=0;
  const wire=JSON.stringify({messages,tools},(_key,value)=>{
    if(value?.type==='image_url'){images+=imageCost(value.image_url?.url||'');return {type:'image_url',image_url:'<image>'};}return value;
  });
  return Math.ceil(new TextEncoder().encode(wire).length/3)+images+messages.length*8+32;
}
function fingerprint(value) {
  const text=JSON.stringify(value);let a=2166136261,b=5381;
  for(let i=0;i<text.length;i++){a=Math.imul(a^text.charCodeAt(i),16777619);b=Math.imul(b,33)^text.charCodeAt(i);}
  return `${text.length}:${a>>>0}:${b>>>0}`;
}
const epoch=state=>[state.contextManifest?.last_compacted_step||0,state.contextManifest?.summary_compacted_through_step||0].join(':');
export function estimateContextInput(messages,state,tools=[]) {
  const anchor=state.contextUsageAnchor,raw=estimateRequestTokens(messages,tools),hashes=anchor?.history_hashes||[];
  const incremental=anchor?.prompt_tokens>0&&anchor.step===state.step-1&&anchor.epoch===epoch(state)&&anchor.tools_hash===fingerprint(tools)&&messages.length>=hashes.length&&hashes.every((hash,i)=>fingerprint(messages[i])===hash);
  let estimated,delta=null,method;
  if(incremental) {
    const added=messages.slice(hashes.length),index=added.findIndex(m=>m.role==='assistant');if(index>=0)added.splice(index,1);
    delta=estimateRequestTokens(added)-estimateRequestTokens([]);
    estimated=anchor.prompt_tokens+anchor.completion_tokens+delta;method='previous_usage_plus_delta';
  }else {
    estimated=Math.ceil(raw*(anchor?.raw_input_tokens>0?anchor.prompt_tokens/anchor.raw_input_tokens:1));
    method=anchor?'usage_calibrated_reset':'initial_local_estimate';
  }
  Object.assign(state.contextManifest,{context_estimation_method:method,context_unscaled_tokens:raw,context_new_content_estimated_tokens:delta,context_previous_prompt_tokens:anchor?.prompt_tokens||0,context_previous_completion_tokens:anchor?.completion_tokens||0,context_estimated_tokens:estimated});
  return estimated;
}
export function recordContextUsage(messages,state,usage,tools=[]) {
  state.contextUsageAnchor=usage.prompt_tokens>0?{step:state.step,prompt_tokens:usage.prompt_tokens,completion_tokens:usage.completion_tokens||0,raw_input_tokens:estimateRequestTokens(messages,tools),history_hashes:messages.map(fingerprint),tools_hash:fingerprint(tools),epoch:epoch(state)}:null;
}
