import test from 'node:test';
import assert from 'node:assert/strict';
import {compileWithMemory,compileContext} from '../src/context-compiler.js';
import {activeTools,needsAutoSnapshot} from '../src/runtime-client.js';
import {nativeToolReply} from '../src/context-messages.js';
import {reviewData} from '../src/skill-review.js';
import {memoryTrajectory} from '../src/working-memory.js';
import {createPlan,updatePlan,planChanges} from '../src/plan-store.js';
import {compileSystemPrompt} from '../src/prompts.js';

const turn=(step,name,result={},args={})=>{
  const id='c'+step;
  return {step,runId:'chosen',message:{content:'<conclusion>Step '+step+'</conclusion>',reasoning_content:'private',
    tool_calls:[{type:'function',id,function:{name,arguments:JSON.stringify(args)}}]},
    results:[{id,name,ok:true,result}]};
};
const checkpointSettings={contextWindow:20000,contextOutputTokens:1000,contextHeadroomTokens:1000};
const checkpoint=turn(3,'update_plan',{changes:{changed:{n1:{status:'completed'}}}});
test('only browser interactions since the most recent observation require an automatic snapshot',()=>{
  const changed={name:'browser_code',result:{metadata:{page_changed:true}}};
  const read={name:'browser_code',result:{metadata:{page_changed:false}}};
  for(const name of ['review_file','command','search_skills','load_skills','update_plan','create_plan','save_as_pdf']) {
    assert.equal(needsAutoSnapshot([{name},read]),false);
    assert.equal(needsAutoSnapshot([changed,{name},read]),true);
  }
  assert.equal(needsAutoSnapshot([changed,{name:'snapshot'},read]),false);
  assert.equal(needsAutoSnapshot([read,{name:'click',result:{executed:false}}]),false);
  assert.equal(needsAutoSnapshot([changed,{name:'finished'}]),false);
  assert.equal(needsAutoSnapshot([{name:'find_pattern'},changed]),true);
});
test('skill schemas respect the per-run search limit and outstanding IDs, with no branch tools or policy',()=>{
  const names=(...a)=>activeTools(...a).map(t=>t.function.name);
  const first=names(1,true,null,new Map());
  assert.ok(first.includes('search_skills')&&!first.includes('load_skills'));
  assert.ok(!first.includes('fork_context'));
  assert.doesNotMatch(compileSystemPrompt(),/fork_context|\{fork_policy\}/);
  assert.ok(!names(1,false,null,new Map()).includes('search_skills'));
  assert.ok(names(7,true,[],new Map(),2).includes('search_skills'));
  assert.ok(!names(8,true,[],new Map(),3).includes('search_skills'));
  assert.ok(names(8,true,['one'],new Map(),3).includes('load_skills'));
  assert.ok(!names(3,true,['one'],new Map([['one',{}]])).includes('load_skills'));
});
test('search survives the first pressure boundary and loaded procedures remain across future checkpoints',()=>{
  const s={task:'test',turns:[turn(1,'search_skills',{products:[{type:'json',value:['one']}]})],step:2,contextCompaction:{cutoff:1}};
  assert.ok(compileContext(s).some(m=>m.tool_call_id==='c1'));
  s.turns.push(turn(2,'load_skills',{products:[{type:'text',text:'Useful lesson'}]}),checkpoint);
  s.step=4;
  const rows=compileContext(s);
  assert.deepEqual(rows.filter(m=>m.role==='tool').map(m=>m.tool_call_id),['c2','c3']);
  assert.match(JSON.stringify(rows),/Useful lesson/);
});
test('memory covers the committed checkpoint once and appears before the live batch',async()=>{
  const state={task:'test',step:4,turns:[turn(1,'command'),turn(2,'snapshot',{text:'x'.repeat(24000)}),checkpoint]};
  let calls=0;
  const update=async({through,reason})=>{
    calls++;assert.equal(through,3);assert.equal(reason,'plan');
    return {through,covered:3,revision:1,text:'<working_memory>done</working_memory>'};
  };
  const messages=await compileWithMemory(state,checkpointSettings,[],update);
  assert.equal(messages[2].content,'<working_memory>done</working_memory>');
  assert.equal(messages[3].tool_calls[0].function.name,'update_plan');
  assert.doesNotMatch(JSON.stringify(messages),/Step 1|Step 2/);
  await compileWithMemory(state,checkpointSettings,[],update);
  assert.equal(calls,1);
});
test('memory fallback preserves uncovered conclusions and skips duplicate updates at the same boundary',async()=>{
  const state={task:'test',step:4,turns:[turn(1,'command'),turn(2,'snapshot',{text:'x'.repeat(24000)}),checkpoint]};
  const messages=await compileWithMemory(state,checkpointSettings,[],async()=>({through:3,covered:1,error:'bad response',text:'fallback'}));
  assert.match(JSON.stringify(messages),/Step 2/);
  assert.doesNotMatch(JSON.stringify(messages),/Step 1/);
  assert.equal(state.contextManifest.working_memory_fallback,true);
});
test('plan deltas track execution modes and experience without requiring a status change',()=>{
  const p=createPlan({task:'verify'});
  const q=updatePlan(p,[{op:'update_node',node_id:'n1',execution_mode:'sequential'}],'correction');
  assert.deepEqual(planChanges(p,q).changed,{n1:{execution_mode:'sequential'}});
  assert.deepEqual(updatePlan(q,[],'details').experiences,[{revision:2,experience:'correction'},{revision:3,experience:'details'}]);
  assert.throws(()=>updatePlan(p,[{op:'update_node',node_id:'n1',execution_mode:'parallel'}]));
});
test('actor sees full long results and errors, auxiliary memory uses excerpts and script metadata',()=>{
  const text='x'.repeat(9000),t=turn(1,'browser_code',{value:text,metadata:{script_path:'main.py',script_mode:'saved',script_sha256:'a'.repeat(64)}},{params:{key:'sample'}});
  const record=t.results[0],call=t.message.tool_calls[0];
  assert.equal(nativeToolReply(call,record).content.result.value[0].text,JSON.stringify(text));
  const row=memoryTrajectory([t],0,1).at(-1);
  assert.match(row.args,/main.py.*param_keys.*key/);
  assert.match(row.result,/excerpt/);
  assert.equal(nativeToolReply(call,{ok:false,result:{error:text}}).content.result.error,text);
});
test('manual skill review isolates one run, excluding reasoning, image bytes and snapshots',()=>{
  const turns=[{...turn(1,'command',{stdout:'other secret'}),runId:'other'},turn(2,'snapshot',{text:'snapshot secret'}),
    turn(3,'screenshot',{image:'data:image/png;base64,private'}),turn(4,'command',{stdout:'visible'})];
  const json=JSON.stringify(reviewData({turns},'conversation','chosen'));
  assert.match(json,/visible/);assert.doesNotMatch(json,/secret|private|data:image/);
});

test('review includes previous guidance, terminal replies and relevant browser actions up to the selected run',()=>{
  const userTurns=['请预订会议室','在时间条上拖动','继续','后续隐私'].map((task,i)=>({task,runId:['first','teach','chosen','later'][i]}));
  const prior=(which,...args)=>({...turn(...args),runId:which,page:{title:'空间资源预定'}});
  const turns=[prior('first',1,'call_user',{content:'怎么选择时间？'}),
    prior('teach',2,'browser_code',{value:'拖动完成'},{code:'page.mouse.move()'}),
    prior('teach',3,'command',{stdout:'shell secret'}),prior('teach',4,'snapshot',{text:'snapshot secret'}),
    prior('teach',5,'screenshot',{image:'private'}),prior('teach',6,'finished',{content:'<think>private</think>已选时段'}),
    prior('chosen',7,'click',{},{}),prior('later',8,'browser_code',{value:'后续隐私'})];
  const {events,state}=reviewData({userTurns,turns},'chat','chosen');
  assert.deepEqual(events.filter(e=>e.event_type==='user.input').map(e=>e.payload.content),userTurns.slice(0,3).map(t=>t.task));
  assert.deepEqual(events.map(e=>e.seq),events.map((_,i)=>i+1));
  assert.equal(state.step,1);
  assert.equal(state.goal,'继续');
  const text=JSON.stringify(events);
  for(const phrase of ['怎么选择时间？','拖动完成','已选时段'])assert.ok(text.includes(phrase));
  assert.doesNotMatch(text,/private|secret|后续隐私/);
});

test('conversation review caps earlier exchanges and browser excerpts',()=>{
  const userTurns=Array.from({length:50},(_,i)=>({runId:String(i),task:'教你'+i+'文'.repeat(2500)}));
  const turns=userTurns.map(({runId},i)=>({...turn(i,'browser_code',{value:'x'.repeat(10000)}),runId,page:{title:'site'}}));
  const {events}=reviewData({userTurns,turns},'chat','49');
  const past=events.filter(e=>e.run_id!=='49');
  assert.ok(past.some(e=>e.run_id==='48'));
  assert.ok(!past.some(e=>e.run_id==='0'));
  assert.ok(JSON.stringify(past).length<30000);
});
