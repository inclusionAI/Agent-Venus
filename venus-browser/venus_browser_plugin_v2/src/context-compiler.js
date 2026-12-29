import {compileSystemPrompt, PROMPT_SOURCES} from './prompts.js';
import {DEFAULT_CONTEXT_WINDOW, contextThreshold, estimateContextInput, estimateRequestTokens} from './context-budget.js';
import {taskTools, historyResponseText, prepareMidtrainMessages, nativeToolReply,
  attachToolImage, serializeToolReply, currentRuntimeText} from './context-messages.js';

function render(state,cutoff,summaryCutoff,memoryText) {
  if(memoryText)summaryCutoff=Math.max(summaryCutoff,Math.min(cutoff,state.memory.covered));
  state.contextManifest.summary_compacted_through_step=summaryCutoff;
  state.contextManifest.working_memory_chars=Array.from(memoryText).length;
  state.contextManifest.compaction_text_policy=memoryText?'working_memory':'conclusion_only';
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
  let memoryPosition;
  for(const turn of turns) {
    if(turn.step>cutoff)memoryPosition??=messages.length;
    const compacted=turn.step<=cutoff;
    if(!compacted)addRuntime(turn.step);
    // Keep the original batch index when compaction drops earlier calls. The
    // harness uses that index to disambiguate provider IDs reused across turns.
    const calls=(turn.message.tool_calls||[]).map((call,index)=>({call,index}))
      .filter(({call})=>!compacted||((taskTools.has(call.function.name)||(call.function.name==='search_skills'&&turn.step===state.step-1))&&turn.results.some(result=>result.id===call.id&&!result.invalidBatch)));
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
  // A step-zero view is prior conversation data. Keep the new request after it.
  if(memoryText)messages.splice(state.memory.through===0?1:memoryPosition??messages.length,0,{role:'user',content:memoryText});
  for(const message of messages)if(message.role==='tool')serializeToolReply(message);
  Object.assign(state.contextManifest,{runtime_text:runtimeText,summary_history_steps:summarySteps,
    tool_result_steps:[...resultSteps],history_image_steps:[...imageSteps].filter(step=>step<state.step&&runtimeByStep.get(step)?.image).sort((a,b)=>a-b)});
  return prepareMidtrainMessages(messages);
}
// The upstream reserve serializes event action kinds, while actual model
// replies use the public tool names. Keep the two wire sizes distinct.
export function actionKind(name) {
  if(name==='search_skills')return 'skill.search';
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
// The synchronous path also serves offline replay. The live driver handles the
// single auxiliary model request and any smaller views of its committed journal.
export function compileContext(state,settings={},tools=[]) {
  return compile(state,settings,tools,false).next().value;
}
export async function compileWithMemory(state,settings,tools,updater) {
  const steps=compile(state,settings,tools,Boolean(updater));
  let next=steps.next();
  while(!next.done)next=steps.next(await updater(next.value));
  return next.value;
}
function* compile(state,settings,tools,enabled) {
  state.step??=Math.max(0,...(state.turns||[]).map(t=>t.step))+1;
  const threshold=contextThreshold(settings),last=state.contextCompaction||{};
  // Clearing the window disables pressure compaction. Use the default window
  // for the plan gate so short tasks still retain their full history.
  const planThreshold=Math.floor((settings.contextWindow??DEFAULT_CONTEXT_WINDOW)*66/100);
  let planStep=last.planStep||0,updateStep=0,planChanged=false;
  for(const turn of state.turns||[])if(turn.step<state.step)for(const record of turn.results) {
    if(record.name!=='update_plan'||!record.ok)continue;
    updateStep=Math.max(updateStep,turn.step);
    if(turn.step!==state.step-1)continue;
    const delta=record.result?.changes||record.result?.products?.find(p=>p.type==='json')?.value;
    if(Object.values(delta?.changed||{}).some(p=>['completed','blocked'].includes(p.status)))planChanged=true;
  }
  let cutoff=last.cutoff||0,summaryCutoff=last.summaryCutoff||0;
  state.contextManifest={compiler_version:33,prompt_sources:PROMPT_SOURCES,tool_call_transport:'native_api',
    assistant_history_policy:'swift_merge_leading_reasoning_content',runtime_state_policy:'merged_only',
    last_compacted_step:cutoff,context_threshold_tokens:threshold,snapshot_compression:[],
    last_plan_update_step:updateStep,plan_compaction_threshold_tokens:planThreshold,
    plan_checkpoint_included:false,max_action_result_chars:null,limited_action_kinds:[],
    site_skills:state.loadedSkills||[],site_skill_context_version:7};
  let messages,estimated;
  function rebuild(view=state.memory?.text||'') {
    state.contextManifest.last_compacted_step=cutoff;
    const current=render(state,cutoff,summaryCutoff,view);
    let history=state.conversationHistory||[];
    for(;;) {
      // Final answers are already user-visible text. Never parse them as actor reasoning.
      messages=history.length?[current[0],...history,...current.slice(1)]:current;
      estimated=estimateContextInput(messages,state,tools);
      if(threshold===null||estimated<=threshold||!history.length)break;
      // Drop older exchanges together before sacrificing the current task.
      let start=Math.ceil(history.length/2);
      if(history[start]?.role==='assistant')start++;
      history=history.slice(start);
    }
    state.contextManifest.conversation_history_messages=history.length;
  }
  rebuild();
  state.contextManifest.context_estimated_tokens_before=estimated;
  // Measure the upcoming request before dropping any current-run turns.
  // A skipped transition is not a pending checkpoint for a later step.
  const needsMemory=through=>enabled&&through>(state.memory?.through||0);
  if(planChanged && estimated>planThreshold && state.step-1>planStep) {
    planStep=state.step-1;
    cutoff=Math.max(cutoff,planStep-1);
    if(needsMemory(planStep))state.memory=yield {through:planStep,reason:'plan',limit:threshold};
    rebuild();
  }
  const planCheckpoint=planStep>0&&planStep===state.step-1;
  state.contextManifest.plan_checkpoint=planCheckpoint;
  state.contextManifest.last_plan_compaction_step=planStep;
  const triggered=threshold!==null&&estimated>threshold;
  if(triggered) {
    cutoff=state.step-1;
    if(!planCheckpoint&&needsMemory(cutoff))state.memory=yield {through:cutoff,reason:'token_pressure',limit:threshold};
    rebuild();
  }
  const checkpoint=state.step>1&&(planCheckpoint||cutoff===state.step-1);
  const reserve=threshold!==null&&checkpoint?toolResultReserve(state,state.step-1):0;
  const projected=estimated+reserve;
  let summaryTriggered=false,reduced=false;
  if(threshold!==null&&(estimated>threshold||(projected>threshold&&(last.summaryStep||0)<state.step))) {
    const steps=state.contextManifest.summary_history_steps,keep=Math.ceil(steps.length/3);
    if(steps.length>keep) {
      summaryCutoff=steps[steps.length-keep-1];summaryTriggered=true;
      rebuild();
    }
  }
  if(enabled&&state.memory?.text&&threshold!==null&&estimated>threshold) {
    let budget=estimateRequestTokens([{role:'user',content:state.memory.text}]);
    while(budget&&estimated>threshold) {
      const anchor=state.contextUsageAnchor,scale=anchor?.raw_input_tokens?anchor.prompt_tokens/anchor.raw_input_tokens:1;
      budget=Math.max(0,Math.min(Math.floor(budget*.75),budget-Math.ceil((estimated-threshold)/scale)-32));
      reduced=true;
      summaryCutoff=state.contextManifest.summary_compacted_through_step;
      rebuild(yield {budget});
      if(!state.contextManifest.working_memory_chars)break;
    }
  }
  Object.assign(state.contextManifest,{pressure_compaction:triggered,summary_pressure_compaction:summaryTriggered,
    context_tool_result_reserve_tokens:reserve,context_projected_tokens_before_summary:projected,
    working_memory_revision:state.memory?.revision||0,working_memory_through_step:state.memory?.through||0,
    working_memory_fallback:Boolean(state.memory?.error),working_memory_reduced:reduced,
    compaction_checkpoint:checkpoint,tool_result_first_step:cutoff+1,
    compaction_window_step:state.step-cutoff,context_text_tokenizer:'utf8_bytes_div_3',message_count:messages.length});
  state.contextCompaction={cutoff,planStep,summaryCutoff,summaryStep:summaryTriggered?state.step:(last.summaryStep||0)};
  state.snapshotCompression=[];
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
