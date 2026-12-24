import test from 'node:test';
import assert from 'node:assert/strict';
import {compileContext} from '../src/context-compiler.js';
import {contextThreshold,estimateRequestTokens,recordContextUsage} from '../src/context-budget.js';
const turn=(step,name='snapshot',text='snapshot')=>({step,message:{role:'assistant',content:`<conclusion>Done ${step}</conclusion>`,tool_calls:[{id:`c${step}`,type:'function',function:{name,arguments:'{}'}}]},results:[{id:`c${step}`,name,ok:true,result:{text}}]});
const state=()=>({step:3,task:'test',turns:[turn(1),turn(2)],observation:{},userTurns:[]});
test('periodic boundaries never resurrect results and preserve update_plan pairs',()=>{
 const s=state();s.turns=Array.from({length:49},(_,i)=>turn(i+1,i===0?'update_plan':'snapshot'));s.step=50;
 assert.equal(compileContext(s).filter(m=>m.role==='tool').length,49);
 assert.equal(s.contextManifest.compact_intervals,50);
 s.turns.push(turn(50));s.step=51;
 const messages=compileContext(s);assert.deepEqual(messages.filter(m=>m.role==='tool').map(m=>m.tool_call_id),['c1']);
 assert.equal(s.contextCompaction.cutoff,50);
 s.step=52;assert.deepEqual(compileContext(s).filter(m=>m.role==='tool').map(m=>m.tool_call_id),['c1']);
 assert.match(JSON.stringify(messages),/Done 2/);
});
test('default token pressure compacts before the first periodic boundary unless disabled',()=>{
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
