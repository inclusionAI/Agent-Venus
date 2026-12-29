import test from 'node:test';
import assert from 'node:assert/strict';
import {compileContext,compileWithMemory} from '../src/context-compiler.js';
import {contextThreshold,estimateRequestTokens,recordContextUsage} from '../src/context-budget.js';
const turn=(step,name='snapshot',text='snapshot')=>({step,message:{role:'assistant',content:`<conclusion>Done ${step}</conclusion>`,tool_calls:[{id:`c${step}`,type:'function',function:{name,arguments:'{}'}}]},results:[{id:`c${step}`,name,ok:true,result:{text}}]});
const state=()=>({step:3,task:'test',turns:[turn(1),turn(2)],observation:{},userTurns:[]});
test('committed status changes compact earlier history and preserve the checkpoint batch',()=>{
 const s=state();s.turns=Array.from({length:49},(_,i)=>turn(i+1,i===0?'update_plan':'snapshot'));s.step=50;
 assert.equal(compileContext(s).filter(m=>m.role==='tool').length,49);
 assert.equal(s.contextManifest.last_compacted_step,0);
 s.turns.push(turn(50,'update_plan'));s.step=51;
 const patch=s.turns[49].results[0].result.changes={changed:{n2:{status:'in_progress'}}};
 assert.equal(compileContext(s).filter(m=>m.role==='tool').length,50);
 // Grow a snapshot to put the estimated request between the plan and pressure thresholds.
 s.turns[1].results[0].result.text+='x'.repeat(3*(175000-s.contextManifest.context_estimated_tokens));
 patch.changed.n2.status='blocked';

 const messages=compileContext(s);assert.deepEqual(messages.filter(m=>m.role==='tool').map(m=>m.tool_call_id),['c1','c50']);
 assert.equal(s.contextCompaction.cutoff,49);
 s.step=52;assert.deepEqual(compileContext(s).filter(m=>m.role==='tool').map(m=>m.tool_call_id),['c1','c50']);
 assert.match(JSON.stringify(messages),/Done 2/);
});
test('default token pressure compacts independently of plan updates unless disabled',()=>{
 assert.equal(contextThreshold(),180224);
 const s=state();s.turns[0]=turn(1,'snapshot','x'.repeat(550000));
 compileContext(s,{contextWindow:null});
 assert.equal(s.contextCompaction.cutoff,0);
 compileContext(s);
 assert.equal(s.contextManifest.pressure_compaction,true);
 assert.equal(s.contextCompaction.cutoff,2);
});
test('historical prefix remains stable and next estimate uses measured usage plus delta',()=>{
 const s=state(),first=compileContext(s);recordContextUsage(first,s,{prompt_tokens:10000,completion_tokens:50});
 s.turns.push({...turn(3),context:structuredClone(s.contextInput)});s.step=4;const second=compileContext(s);
 assert.deepEqual(second.slice(0,first.length),first);
 assert.equal(s.contextManifest.context_estimation_method,'previous_usage_plus_delta');
 assert.ok(s.contextManifest.context_estimated_tokens>10050);
});
test('pressure compacts history, preserves current observation and reports overflow',()=>{
 const s=state();s.turns[0].results[0].result.text='large historical result '.repeat(1500);
 compileContext(s,{contextWindow:12000,contextOutputTokens:1000,contextHeadroomTokens:1000});
 assert.equal(s.contextManifest.pressure_compaction,true);assert.equal(s.contextCompaction.cutoff,2);
 s.turns[0]=turn(1,'update_plan');
 s.turns[0].results[0].result={changes:{revision:1,added:{n1:{task:'durable plan changes '.repeat(10000)}}}};
 assert.throws(()=>compileContext(s,{contextWindow:12000,contextOutputTokens:1000,contextHeadroomTokens:1000}),/above budget/);
});
test('image base64 is not estimated as text and tool schemas count toward budget',()=>{
 const image={role:'user',content:[{type:'image_url',image_url:{url:'data:image/png;base64,'+'A'.repeat(100000)}}]};
 assert.ok(estimateRequestTokens([image])<17000);
 assert.ok(estimateRequestTokens([],[{description:'x'.repeat(10000)}])>3000);
 assert.throws(()=>contextThreshold({contextWindow:100,contextOutputTokens:100,contextHeadroomTokens:1}));
});

const window20k={contextWindow:20000,contextOutputTokens:1000,contextHeadroomTokens:1000};
function planState(tokens,status='completed') {
 const s=state();
 s.turns[1]=turn(2,'update_plan');
 s.turns[1].results[0].result={changes:{changed:{n2:{status}}}};
 const base=estimateRequestTokens(compileContext(structuredClone(s)));
 s.turns[0].results[0].result.text+='x'.repeat(3*(tokens-base));
 return s;
}

for(const status of ['completed','blocked'])test(status+' compacts only above 66% of the configured window',async()=>{
 for(const tokens of [13199,13200,13201]) {
  const s=planState(tokens,status),updates=[];
  const messages=await compileWithMemory(s,window20k,[],async request=>{
   updates.push(request);
   return {through:2,covered:2,text:'condensed'};
  });
  const expected=tokens>13200;
  assert.equal(s.contextManifest.context_estimated_tokens_before,tokens);
  assert.equal(s.contextManifest.plan_compaction_threshold_tokens,13200);
  assert.equal(s.contextManifest.pressure_compaction,false);
  assert.equal(s.contextManifest.plan_checkpoint,expected);
  assert.equal(s.contextCompaction.cutoff,expected?1:0);
  assert.deepEqual(updates,expected?[{through:2,reason:'plan',limit:16000}]:[]);
  assert.equal(messages.some(m=>m.tool_call_id==='c1'),!expected);
  assert.ok(messages.some(m=>m.tool_call_id==='c2'));
 }
});

test('skipped plan transitions are not replayed when a later unrelated step crosses 66%',async()=>{
 const s=planState(13000);
 const skip=()=>assert.fail('a fresh committed status transition is required');
 await compileWithMemory(s,window20k,[],skip);
 s.turns.push(turn(3,'snapshot','x'.repeat(3000)));
 s.step=4;
 await compileWithMemory(s,window20k,[],skip);
 assert.ok(s.contextManifest.context_estimated_tokens>13200);
 assert.equal(s.contextCompaction.cutoff,0);
 assert.equal(s.contextManifest.last_plan_compaction_step,0);
 s.turns.push(turn(4,'update_plan'));
 s.turns.at(-1).results[0].result={changes:{changed:{n3:{status:'blocked'},n4:{status:'completed'}}}};
 s.step=5;
 const calls=[];
 await compileWithMemory(s,window20k,[],async request=>{
  calls.push(request);
  return {through:4,covered:4,text:'updated'};
 });
 assert.deepEqual(calls,[{through:4,reason:'plan',limit:16000}]);
 assert.equal(s.contextCompaction.cutoff,3);
 assert.equal(s.contextManifest.last_plan_compaction_step,4);
});

test('a failed or nonterminal update cannot trigger plan compaction above the gate',async()=>{
 for(const status of ['in_progress','pending','completed']) {
  const s=planState(14000,status);
  if(status==='completed')s.turns[1].results[0].ok=false;
  await compileWithMemory(s,window20k,[],()=>assert.fail('unexpected memory request'));
  assert.equal(s.contextCompaction.cutoff,0);
 }
});

test('pressure protection still works below 66% when output and headroom require it',async()=>{
 const s=planState(12000),calls=[];
 await compileWithMemory(s,{...window20k,contextHeadroomTokens:8000},[],async request=>{
  calls.push(request);
  return {through:2,covered:2,text:'condensed'};
 });
 assert.deepEqual(calls,[{through:2,reason:'token_pressure',limit:11000}]);
 assert.equal(s.contextManifest.plan_checkpoint,false);
 assert.equal(s.contextManifest.pressure_compaction,true);
});

test('default plan gate is independent of the pressure switch and uses pre-compaction usage',()=>{
 for(const settings of [{},{contextWindow:null}]) {
  for(const tokens of [173015,173016]) {
   const s=planState(tokens);
   compileContext(s,settings);
   assert.equal(s.contextManifest.context_estimated_tokens_before,tokens);
   assert.equal(s.contextManifest.plan_checkpoint,tokens===173016);
   assert.equal(s.contextManifest.pressure_compaction,false);
  }
 }
});

test('the plan gate uses measured usage plus the latest batch, not only raw text size',async()=>{
 const s=planState(8000);
 s.step=2;
 const previous=compileContext(s,window20k);
 recordContextUsage(previous,s,{prompt_tokens:13000,completion_tokens:300});
 s.step=3;
 const calls=[];
 await compileWithMemory(s,window20k,[],async request=>{
  calls.push(request);
  return {through:2,covered:2,text:'condensed'};
 });
 assert.ok(s.contextManifest.context_estimated_tokens_before>=13300);
 assert.deepEqual(calls,[{through:2,reason:'plan',limit:16000}]);
});

test('plan and pressure compaction on the same batch share one memory request',async()=>{
 const s=planState(9000),calls=[];
 const extra=turn(2,'snapshot','x'.repeat(34000));
 extra.message.tool_calls[0].id=extra.results[0].id='large';
 s.turns[1].message.tool_calls.push(...extra.message.tool_calls);
 s.turns[1].results.push(...extra.results);
 await compileWithMemory(s,window20k,[],async request=>{
  calls.push(request);
  return {through:2,covered:2,text:'condensed'};
 });
 assert.ok(s.contextManifest.plan_checkpoint && s.contextManifest.pressure_compaction);
 assert.deepEqual(calls,[{through:2,reason:'plan',limit:16000}]);
 assert.equal(s.contextCompaction.cutoff,2);
});
