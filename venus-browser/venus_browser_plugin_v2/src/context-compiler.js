import {compileSystemPrompt, PROMPT_SOURCES} from './prompts.js';
import {contextThreshold, estimateContextInput, estimateRequestTokens} from './context-budget.js';
import {taskTools, historyResponseText, prepareMidtrainMessages, nativeToolReply,
  attachToolImage, serializeToolReply, currentRuntimeText} from './context-messages.js';

function render(state,cutoff,summaryCutoff) {
  const messages=[{role:'system',content:compileSystemPrompt()}];
  // Extension task attachments remain user input, never tool-generated evidence.
  const task=(state.task||'').replace(/^【deepseek-v4\.1-flash-1017】(?:\r?\n)?/, '');
  const attachments=(state.images||[]).map(image=>typeof image==='string'?image:image.dataUrl||image.dataURL||image.url).filter(url=>url?.startsWith('data:image/'));
  messages.push({role:'user',content:attachments.length?[{type:'text',text:task},...attachments.map(url=>({type:'image_url',image_url:{url}}))]:task});
  const turns=(state.turns||[]).filter(turn=>turn.step<state.step).sort((a,b)=>a.step-b.step);
  const runtimeByStep=new Map();
  for(const turn of turns)if(turn.step>cutoff&&turn.context)runtimeByStep.set(turn.step,turn.context);
  // Old event logs may have runtime text without a saved input observation.
  for(const event of state.events||[])if(event.event_type==='context.compiled'&&event.step>cutoff&&event.step<state.step&&typeof event.payload?.runtime_text==='string'&&!runtimeByStep.has(event.step))runtimeByStep.set(event.step,{runtimeText:event.payload.runtime_text});
  const runtimeText=currentRuntimeText(state,cutoff);
  runtimeByStep.set(state.step,{runtimeText,image:state.step===1?state.observation?.image:null});
  const initialRuntimeStep=Math.min(...runtimeByStep.keys()),imageSteps=new Set([cutoff+1]);
  imageSteps.add(state.step);
  function addRuntime(step) {
    const input=runtimeByStep.get(step),previous=messages.at(-1);
    if(!input||step===initialRuntimeStep||previous?.role!=='tool')return;
    let text=input.runtimeText||'';
    if(input.image&&imageSteps.has(step))text+='\n'+attachToolImage(previous,{type:'image_url',image_url:{url:input.image}});
    previous.content.result.runtime_state=text;
  }
  const usedIds=new Set(),summarySteps=[],resultSteps=new Set();
  for(const turn of turns) {
    const compacted=turn.step<=cutoff;
    if(!compacted)addRuntime(turn.step);
    // Keep the original batch index when compaction drops earlier calls. The
    // harness uses that index to disambiguate provider IDs reused across turns.
    const calls=(turn.message.tool_calls||[]).map((call,index)=>({call,index}))
      .filter(({call})=>!compacted||(taskTools.has(call.function.name)&&turn.results.some(result=>result.id===call.id&&!result.invalidBatch)));
    const content=turn.step<=summaryCutoff?'':historyResponseText(turn.message,compacted);
    if(compacted&&content)summarySteps.push(turn.step);
    if(!calls.length){if(content)messages.push({role:'assistant',content});continue;}
    const pairs=calls.map(({call:original,index})=>{
      const {id,type='function',function:{name,arguments:args='{}'}}=original;
      const call={id,type,function:{name,arguments:args}};
      if(usedIds.has(call.id)) {
        call.id=`${original.id}__step_${turn.step}_${index}`;
        while(usedIds.has(call.id))call.id+='_';
      }
      usedIds.add(call.id);
      return {call,record:turn.results.find(result=>result.id===original.id)};
    });
    messages.push({role:'assistant',content,tool_calls:pairs.map(pair=>pair.call)});
    for(const {call,record} of pairs)messages.push(nativeToolReply(call,record));
    resultSteps.add(turn.step);
  }
  addRuntime(state.step);
  for(const message of messages)if(message.role==='tool')serializeToolReply(message);
  Object.assign(state.contextManifest,{runtime_text:runtimeText,summary_history_steps:summarySteps,
    tool_result_steps:[...resultSteps],history_image_steps:[...imageSteps].filter(step=>step<state.step&&runtimeByStep.get(step)?.image).sort((a,b)=>a-b)});
  return prepareMidtrainMessages(messages);
}
// The upstream reserve serializes event action kinds, while actual model
// replies use the public tool names. Keep the two wire sizes distinct.
function actionKind(name) {
  if(taskTools.has(name))return 'task.'+(name==='finished'?'finish':name);
  if(name==='browser_code')return 'browser.code';
  if(name==='command')return 'cli.command';
  if(name==='review_file')return 'file.review';
  if(['click','double_click','triple_click','long_press','drag','scroll','type','hotkey','wait'].includes(name))return 'gui.'+name.replaceAll('_','');
  return 'browser.'+name;
}
function toolResultReserve(state,step) {
  const turn=state.turns?.find(turn=>turn.step===step);
  if(!turn)return 0;
  const replies=(turn.message.tool_calls||[]).flatMap(call=>{
    const record=turn.results.find(result=>result.id===call.id);
    if(!record)return [];
    const reply=nativeToolReply(call,record);
    reply.content.name=record.invalidBatch?'native.'+call.function.name:actionKind(call.function.name);
    return [serializeToolReply(reply)];
  });
  return replies.length?estimateRequestTokens(replies)-estimateRequestTokens([]):0;
}
export function compileContext(state,settings={},tools=[]) {
  state.step??=Math.max(0,...(state.turns||[]).map(t=>t.step))+1;
  const threshold=contextThreshold(settings),interval=settings.compactIntervals??50;
  if(!Number.isInteger(interval)||interval<1)throw new Error('compactIntervals must be a positive integer');
  const last=state.contextCompaction||{cutoff:0,summaryCutoff:0};
  let cutoff=last.cutoff+Math.floor(Math.max(0,state.step-1-last.cutoff)/interval)*interval,summaryCutoff=last.summaryCutoff;
  state.contextManifest={compiler_version:32,prompt_sources:PROMPT_SOURCES,tool_call_transport:'native_api',
    assistant_history_policy:'swift_merge_leading_reasoning_content',runtime_state_policy:'merged_only',
    last_compacted_step:cutoff,summary_compacted_through_step:summaryCutoff,context_threshold_tokens:threshold,
    compact_intervals:interval,compaction_text_policy:'conclusion_only',snapshot_compression:[],plan_checkpoint:false,plan_checkpoint_included:false};
  let messages=render(state,cutoff,summaryCutoff),estimated=estimateContextInput(messages,state,tools);
  state.contextManifest.context_estimated_tokens_before=estimated;
  const triggered=threshold!==null&&estimated>threshold;
  if(triggered&&cutoff<state.step-1) {
    cutoff=state.step-1;state.contextManifest.last_compacted_step=cutoff;
    messages=render(state,cutoff,summaryCutoff);estimated=estimateContextInput(messages,state,tools);
  }
  const reserve=threshold!==null&&state.step>1&&cutoff===state.step-1?toolResultReserve(state,cutoff):0;
  const projected=estimated+reserve;
  let summaryTriggered=false;
  if(threshold!==null&&(estimated>threshold||(projected>threshold&&(last.summaryStep||0)<state.step))) {
    const steps=state.contextManifest.summary_history_steps,keep=Math.ceil(steps.length/3);
    if(steps.length>keep) {
      summaryCutoff=steps[steps.length-keep-1];summaryTriggered=true;
      state.contextManifest.summary_compacted_through_step=summaryCutoff;
      messages=render(state,cutoff,summaryCutoff);estimated=estimateContextInput(messages,state,tools);
    }
  }
  Object.assign(state.contextManifest,{pressure_compaction:triggered,summary_pressure_compaction:summaryTriggered,
    context_tool_result_reserve_tokens:reserve,context_projected_tokens_before_summary:projected,
    compaction_checkpoint:state.step>1&&cutoff===state.step-1,tool_result_first_step:cutoff+1,
    compaction_window_step:state.step-cutoff,context_text_tokenizer:'utf8_bytes_div_3',message_count:messages.length});
  state.contextCompaction={cutoff,summaryCutoff,summaryStep:summaryTriggered?state.step:(last.summaryStep||0)};
  state.snapshotCompression=[];
  // Store the exact input used by this model turn, not today's state reconstructed
  // later. Subsequent compactions must not rewrite historical runtime feedback.
  state.contextInput={runtimeText:state.contextManifest.runtime_text,image:state.step===1?(state.observation?.image??null):null};
  if(threshold!==null&&estimated>threshold)throw new Error(`Context remains above budget after compaction: estimated ${estimated} tokens > ${threshold}. Retained task tools and current state exceed the budget after keeping only the latest third of summaries.`);
  return messages;
}
export function validateValue(value,schema,defs={}) {
  if(Array.isArray(schema.type)){for(const type of schema.type){try{validateValue(value,{...schema,type},defs);return;}catch{}}throw new Error('Invalid argument type');}
  if(schema.type==='null'){if(value!==null)throw new Error('Expected null');return;}
  if(schema.type==='boolean'){if(typeof value!=='boolean')throw new Error('Expected boolean');return;}
  if(schema.$ref)return validateValue(value,defs[schema.$ref.split('/').at(-1)],defs);
  if(schema.anyOf) {for(const choice of schema.anyOf){try{validateValue(value,choice,defs);return;}catch{}}throw new Error('Arguments do not match any supported variant');}
  if(schema.enum && !schema.enum.includes(value))throw new Error('Invalid enum argument');
  if(schema.type==='object') {
    if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('Expected object');
    for(const key of schema.required||[])if(!(key in value))throw new Error(`Missing argument ${key}`);
    for(const key of Object.keys(value)) {if(!(key in (schema.properties||{}))) {if(schema.additionalProperties===false)throw new Error(`Unknown argument ${key}`);}else validateValue(value[key],schema.properties[key],defs);}
  } else if(schema.type==='array') {
    if(!Array.isArray(value)||value.length<(schema.minItems||0)||value.length>(schema.maxItems??Infinity))throw new Error('Invalid array argument');
    if(schema.uniqueItems&&new Set(value.map(item=>JSON.stringify(item))).size!==value.length)throw new Error('Array values must be unique');
    for(const item of value)validateValue(item,schema.items,defs);
  } else if(schema.type==='string') {
    if(typeof value!=='string'||value.length<(schema.minLength||0)||value.length>(schema.maxLength??Infinity)||(schema.pattern&&!new RegExp(schema.pattern).test(value)))throw new Error('Invalid string argument');
  } else if(schema.type==='number'||schema.type==='integer') {
    if(!Number.isFinite(value)||(schema.type==='integer'&&!Number.isInteger(value))||value<(schema.minimum??-Infinity)||value>(schema.maximum??Infinity)||(schema.exclusiveMinimum!==undefined&&value<=schema.exclusiveMinimum))throw new Error('Invalid numeric argument');
  }
}
