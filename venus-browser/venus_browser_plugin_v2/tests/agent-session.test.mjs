import test from 'node:test';
import assert from 'node:assert/strict';
import { AgentSession, skillStepSummary, visibleTranscript } from '../src/agent-session.js';

function fixture() {
  let listener;
  const requests = [], presented = [];
  const runtime = {
    onEvent(fn) { listener = fn; return () => { listener = null; }; },
    async request(method, params) {
      requests.push({ method, params });
      if (method === 'start') queueMicrotask(() => {
        const event = (event_type, payload) => listener({runId:'run',event:'harness_event',payload:{event_type,step:1,payload}});
        event('model.response',{content:'summary',prompt_tokens:27});
        for (let index=0;index<2;index++) {
          event('action.proposed',{kind:'browser.code',args:{code:'x'},call_index:index,tool_call_id:`c${index}`});
          event('action.completed',{action_kind:'browser.code',call_index:index,ok:true,execution_result:{status:'success',value:index}});
        }
        listener({runId:'run',event:'result',payload:{status:'completed',total_completion_tokens:10,total_prompt_tokens:27,final_result_response:'done'}});
      });
      return {};
    },
  };
  let attached=0,detached=0;
  const browser = { async attachCurrentTab(){attached++;return {targetId:'T'};},async detach(){detached++;} };
  const session = new AgentSession({runtime,browser,runId:'run',conversationId:'conv',settings:{model:'test'},onStep: e=>presented.push(structuredClone(e))});
  return {session,requests,presented,counts:()=>({attached,detached})};
}
test('multiple native tools in one model turn have distinct cards and matching results',async()=>{
  const {session,presented,counts,requests}=fixture();
  await session.run('task');
  assert.deepEqual(presented.map(x=>[x.step,x.phase]),[['1.1','proposed'],['1.1','executed'],['1.2','proposed'],['1.2','executed']]);
  assert.equal(presented[3].result.value,1);
  assert.equal(session.contextTokens,27);
  assert.deepEqual(counts(),{attached:1,detached:1});
  assert.deepEqual(requests.map(x=>x.method),['start']);
  assert.equal(requests[0].params.conversationId,'conv');
});
test('truncation reports the current attempt without creating an action card',async()=>{
  const {session,presented}=fixture();
  let status;
  session.onState=value=>{status=value;};
  await session.handle({event:'harness_event',payload:{event_type:'model.retry',step:17,
    payload:{reason:'length',attempt:2,limit:3}}});
  assert.equal(status.state,'thinking');
  assert.match(status.label,/17.*重试.*2\/3/);
  assert.deepEqual(presented,[]);
});
test('the completed snapshot card shows the effective no-argument call',async()=>{
  const {session,presented}=fixture();
  const event=(event_type,payload)=>session.handle({event:'harness_event',payload:{event_type,step:1,payload}});
  await event('action.proposed',{kind:'browser.snapshot',args:{ref:'e900'}});
  await event('action.completed',{action_kind:'browser.snapshot',ok:true,action_args:{},execution_result:{metadata:{snapshot_ref:null}}});
  assert.equal(presented.at(-1).rawAction,'browser.snapshot()');
  assert.deepEqual(presented.at(-1).action.args,{});
});
test('stopping during browser attach never starts the worker and still releases the tab',async()=>{
  let attachedResolve,started=false,detached=0;
  const runtime={onEvent(){return ()=>{};},async request(method){if(method==='start')started=true;return {};}};
  const browser={attachCurrentTab(){return new Promise(r=>attachedResolve=r);},async detach(){detached++;}};
  const session=new AgentSession({runtime,browser,runId:'run'});
  const running=session.run('task');
  await new Promise(r=>setImmediate(r));
  await session.stop();attachedResolve({targetId:'T'});await running;
  assert.equal(started,false);assert.ok(detached>=1);assert.equal(session.running,false);
});


test('skipped terminal tools are not presented as successful completion', async()=>{
  const {session,presented}=fixture();
  await session.handle({event:'harness_event',payload:{event_type:'action.proposed',step:1,payload:{kind:'task.finish',args:{content:'not done'},call_index:0}}});
  await session.handle({event:'harness_event',payload:{event_type:'action.skipped',step:1,payload:{action_kind:'task.finish',call_index:0,ok:false,execution_result:{status:'skipped',executed:false,error:'Not executed: create_plan: Invalid argument'}}}});
  assert.equal(presented.at(-1).phase,'skipped');
  assert.equal(session.terminalContent,undefined);
});

test('detailed usage is not doubled by model.response or final result and survives an error',async()=>{
  const {emptyUsage,addUsage,usageTotals}=await import('../src/token-usage.js');
  let final;
  const {session}=fixture();
  session.onFinal = payload => {final=payload;};
  session.resolve = () => {};
  const raw={prompt_tokens:10,prompt_cache_hit_tokens:7,prompt_cache_miss_tokens:3,completion_tokens:2};
  const summary=addUsage(emptyUsage(),raw,'2026-11-16T10:00:00+08:00');
  const event=(event_type,payload)=>session.handle({event:'harness_event',payload:{event_type,step:1,payload}});
  await event('model.usage',{usage:raw,run_usage:summary,total_usage:summary});
  await event('model.response',{content:'ok',prompt_tokens:10,completion_tokens:2});
  assert.equal(session.promptTokens,10);assert.equal(session.outputTokens,2);
  await assert.rejects(session.handle({event:'error',payload:{message:'error after usage'}}),/error after usage/);
  assert.equal(usageTotals(session.totalUsage).hit,7);
  await session.handle({event:'result',payload:{status:'completed',usage:summary,total_usage:summary,total_prompt_tokens:10,total_completion_tokens:2}});
  assert.equal(session.outputTokens,2);
  assert.equal(usageTotals(final.usage).miss,3);
  assert.equal(final.contextTokens,10);
});

test('skill cards count unique hits and show loaded titles',()=>{
  const matches=[{id:'site/id',title:'拖动时间条'}];
  const result={products:[{value:[{query:'会议室',matches},{query:'预定',matches}]}]};
  assert.equal(skillStepSummary('skill.search',result),'搜索技能库 · 会议室、预定 · 命中 1 条经验\n拖动时间条');
  assert.equal(skillStepSummary('task.load_skills',{metadata:{site_skills:matches}}),'已加载技能\n✓ 拖动时间条');
  assert.equal(skillStepSummary('skill.search',{error:'disconnected'}),undefined);
});

test('restoring history hides skipped proposals and results only in their own run',()=>{
  const pair=(runId,step,result,phase)=>[
    {kind:'step',runId,step},{kind:'result',runId,step,result,phase}
  ];
  const keep=[
    {kind:'message',runId:'a',text:'question'},
    ...pair('a','7.1',{error:'Original failure'},'failed'),
    ...pair('b','7.2',{status:'success'},'executed'),
    ...pair('b','7.3',{status:'error',executed:false,error:'Invalid argument'},'failed'),
    {kind:'message',runId:'b',text:'answer'}
  ];
  const all=[...keep,...pair('a','7.2',{status:'skipped',executed:false}),
    ...pair('a','7.3',{},'skipped'),...pair(undefined,'8.1',{error:'Not executed: batch aborted'},'failed')];
  assert.deepEqual(visibleTranscript(all),keep);
  assert.equal(all.length,keep.length+6);
});
