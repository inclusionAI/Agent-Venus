import test from 'node:test';
import assert from 'node:assert/strict';
import {createPlan,updatePlan} from '../src/plan-store.js';
import {compileContext,validateValue} from '../src/context-compiler.js';
import {TOOL_DEFINITIONS} from '../src/tool-definitions.js';
import {safePath} from '../src/workspace.js';
import {readCompletion} from '../src/model-client.js';
test('plan updates are atomic, derive parent statuses, and invalidate evidence when reopened',()=>{
 const initial=createPlan({task:'root',children:[{task:'a'},{task:'b'}]});
 const complete=updatePlan(initial,[{op:'update_node',node_id:'n2',status:'completed'},{op:'update_node',node_id:'n3',status:'completed'},{op:'update_node',node_id:'n1',result:'done',evidence:[{ref:'url',summary:'verified'}]}]);
 assert.equal(complete.root.status,'completed');
 const reopened=updatePlan(complete,[{op:'add_child',parent_id:'n1',task:'new'}]);
 assert.equal(reopened.root.status,'in_progress');assert.equal(reopened.root.result,'');assert.deepEqual(reopened.root.evidence,[]);
 assert.throws(()=>updatePlan(initial,[{op:'update_node',node_id:'n2',status:'completed'},{op:'update_node',node_id:'n1',status:'completed'}]));
 assert.equal(initial.root.children[0].status,'pending');
});
test('context compaction retains complete call-result pairs and repairs interrupted calls',()=>{
 const turns=Array.from({length:16},(_,i)=>({step:i,message:{role:'assistant',content:'observed',tool_calls:[{id:`c${i}`,type:'function',function:{name:'snapshot',arguments:'{}'}}]},results:i===15?[]:[{id:`c${i}`,name:'snapshot',ok:true,result:{text:'ok'}}]}));
 const messages=compileContext({turns,task:'continue',userTurns:[],observation:{},plan:null,contextCompaction:{cutoff:10}});
 const calls=messages.filter(m=>m.tool_calls).flatMap(m=>m.tool_calls.map(c=>c.id));
 assert.deepEqual(calls,['c11','c12','c13','c14','c15']);assert.deepEqual(messages.filter(m=>m.role==='tool').map(m=>m.tool_call_id),calls);
 assert.match(messages.find(m=>m.tool_call_id==='c15').content,/Tool call was not executed/);
});
test('local schema includes command and accepts Python tool and recursive plan',()=>{
 assert.equal(TOOL_DEFINITIONS.some(t=>t.function.name==='command'),true);
 for(const [name,args] of [['browser_code',{code:'await page.locator("#name").fill("x")'}],['create_plan',{task:'x',children:[{task:'y'}]}]]) {
  const p=TOOL_DEFINITIONS.find(t=>t.function.name===name).function.parameters;validateValue(args,p,p.$defs||{});
 }
 assert.throws(()=>safePath('../secret'));assert.throws(()=>safePath('/etc/passwd'));assert.throws(()=>safePath('C:\\foo'));assert.deepEqual(safePath('out/data.csv'),['out','data.csv']);
});
test('SSE parser reconstructs fragmented tool arguments and usage',async()=>{
 const items=[{choices:[{index:0,delta:{content:'<conclusion>ok</conclusion>',tool_calls:[{index:0,id:'c1',function:{name:'browser_code',arguments:'{"code":'}}]}}]}, {choices:[{index:0,delta:{tool_calls:[{index:0,function:{arguments:'"return 1;"}'}}]},finish_reason:'tool_calls'}]}, {choices:[],usage:{prompt_tokens:12,completion_tokens:8}}];
 const raw=items.map(x=>'data: '+JSON.stringify(x)+'\n\n').join('')+'data: [DONE]\n\n';
 const stream=new ReadableStream({start(c){for(let i=0;i<raw.length;i+=7)c.enqueue(new TextEncoder().encode(raw.slice(i,i+7)));c.close();}});
 const r=await readCompletion(new Response(stream,{headers:{'content-type':'text/event-stream'}}));
 assert.deepEqual(JSON.parse(r.choices[0].message.tool_calls[0].function.arguments),{code:'return 1;'});assert.equal(r.usage.prompt_tokens,12);
});

test('create_plan accepts redundant pending statuses at every depth and assigns runtime state',()=>{
 const args={task:'Build outfit',status:'pending',children:[
  {task:'Dress',children:[{task:'Search candidate',status:'pending'},{task:'Verify Medium',status:'pending'}]},
  {task:'Shoes',children:[{task:'Verify size 9 or 9.5',status:'pending'}]},
  {task:'Deliver summary',status:'pending'},
 ]};
 const schema=TOOL_DEFINITIONS.find(t=>t.function.name==='create_plan').function.parameters;
 assert.throws(()=>validateValue(args,schema,schema.$defs)); // Older stored plans may contain pending statuses.
 const original=structuredClone(args),plan=createPlan(args);
 const flatten=n=>[n,...n.children.flatMap(flatten)];
 const nodes=flatten(plan.root);
 assert.equal(nodes.length,7);assert.equal(new Set(nodes.map(n=>n.id)).size,7);
 assert.ok(nodes.every(n=>n.status==='pending' && n.result==='' && n.evidence.length===0));
 assert.deepEqual(args,original);
 for(const status of ['completed','in_progress','blocked']) {
  const invalid={task:'root',children:[{task:'unverified',status}]};
  assert.throws(()=>validateValue(invalid,schema,schema.$defs));
  assert.throws(()=>createPlan(invalid),/must start pending/);
 }
});

test('add_child accepts pending and rejects inconsistent parent status updates',()=>{
 const plan=createPlan({task:'root'});
 const operations=[{op:'add_child',parent_id:'n1',task:'new work',status:'pending',children:[{task:'verify',status:'pending'}]}];
 const schema=TOOL_DEFINITIONS.find(t=>t.function.name==='update_plan').function.parameters;
 assert.throws(()=>validateValue({operations},schema,schema.$defs));
 const next=updatePlan(plan,operations);
 assert.equal(next.root.children[0].children[0].status,'pending');
 const invalid=[{op:'add_child',parent_id:'n1',task:'unverified',status:'completed'}];
 assert.throws(()=>validateValue({operations:invalid},schema,schema.$defs));
 assert.throws(()=>updatePlan(plan,invalid),/must start pending/);
 assert.equal(plan.next_id,2);assert.deepEqual(plan.root.children,[]);
 assert.throws(()=>updatePlan(next,[{op:'update_node',node_id:'n1',status:'completed'}]),/Parent node n1 status conflict: requested completed, but children derive pending/);
 const completed=updatePlan(next,[{op:'update_node',node_id:'n3',status:'completed'}]);
 assert.equal(completed.root.status,'completed');
});
