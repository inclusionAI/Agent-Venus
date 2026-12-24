import test from 'node:test';
import assert from 'node:assert/strict';
import {BrowserBridge} from '../src/browser-bridge.js';
import {RuntimeClient} from '../src/runtime-client.js';
import {AgentSession, AgentState} from '../src/agent-session.js';

function fixture() {
  const listeners=new Set(),sent=[];
  globalThis.chrome={runtime:{connect:()=>({onMessage:{addListener:fn=>listeners.add(fn)},
    onDisconnect:{addListener(){}},postMessage:message=>sent.push(message)})}};
  const bridge=new BrowserBridge();
  const emit=message=>{for(const fn of listeners)fn(message);};
  const reply=result=>emit({requestId:sent.at(-1).requestId,ok:true,result});
  const cancel=()=>emit({type:'event',event:'cdp_event',payload:{method:'Venus.bridgeError',params:{
    reason:'canceled_by_user',message:'已取消 Chrome 调试，任务已停止',
  }}});
  return {bridge,sent,reply,cancel};
}

test('debugger cancellation rejects pending browser commands and requires explicit reattachment',async()=>{
  const {bridge,sent,reply,cancel}=fixture();
  const pending=bridge.request('harness_cdp',{message:{method:'Page.captureScreenshot'}},65000);
  const rejected=assert.rejects(pending,/已取消 Chrome 调试/);
  cancel();
  await rejected;
  assert.equal(bridge.pending.size,0);
  const count=sent.length;
  await assert.rejects(bridge.request('harness_cdp',{message:{method:'Page.enable'}}),/已取消/);
  assert.equal(sent.length,count);
  const cleanup=bridge.detach();reply({});await cleanup;
  const attach=bridge.attachCurrentTab('user explicitly resumes');reply({targetId:'T2'});
  assert.deepEqual(await attach,{targetId:'T2'});
  const command=bridge.request('harness_cdp',{});reply({value:'resumed'});
  assert.deepEqual(await command,{value:'resumed'});
});

test('cancellation during attach rejects immediately instead of waiting for its timeout',async()=>{
  const {bridge,cancel}=fixture();
  const attaching=bridge.attachCurrentTab();
  const rejected=assert.rejects(attaching,/已取消 Chrome 调试/);
  cancel();await rejected;
  assert.equal(bridge.pending.size,0);
});

test('browser interruption reaches the session UI as stopped with a visible error and releases control',async()=>{
  const {bridge,reply,cancel}=fixture();
  bridge.updateControl=async()=>{};
  const runtime=new RuntimeClient();runtime.setBridge(bridge);
  const events=[],states=[];
  runtime.onEvent(event=>events.push(event));
  // Simulate a CDP operation whose backend never responds.
  runtime.run=async()=>bridge.request('harness_cdp',{},65000);
  const session=new AgentSession({runtime,browser:bridge,runId:'r',conversationId:'c',settings:{},
    onState:state=>states.push(state.state)});
  const run=session.run('task');
  const rejected=assert.rejects(run,/已取消 Chrome 调试/);
  reply({targetId:'T'});
  await new Promise(resolve=>setImmediate(resolve));
  const active=runtime.active;
  cancel();cancel();
  await active.promise;
  await new Promise(resolve=>setImmediate(resolve));
  reply({}); // The session still performs its normal detach cleanup.
  await rejected;
  assert.equal(runtime.active,null);
  assert.equal(session.running,false);
  assert.equal(states.at(-1),AgentState.STOPPED);
  assert.deepEqual(events.map(event=>event.event),['error']);
  assert.equal(events[0].payload.code,'BROWSER_CONTROL_LOST');
});

test('ordinary stop remains a stop and is not relabelled by late detach events',async()=>{
  const {bridge,cancel}=fixture();bridge.connect();
  const runtime=new RuntimeClient();runtime.setBridge(bridge);
  const events=[];runtime.onEvent(event=>events.push(event));
  runtime.run=async(params,signal)=>new Promise((resolve,reject)=>{
    signal.addEventListener('abort',()=>reject(signal.reason),{once:true});
  });
  await runtime.request('start',{runId:'r'});
  const stopping=runtime.request('stop');cancel();await stopping;
  assert.deepEqual(events.map(event=>event.event),['stopped']);
});
