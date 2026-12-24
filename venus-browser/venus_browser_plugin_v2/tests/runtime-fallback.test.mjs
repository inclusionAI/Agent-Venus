import test from 'node:test';
import assert from 'node:assert/strict';
import {RuntimeClient} from '../src/runtime-client.js';
import {BrowserExecutor} from '../src/browser-executor.js';
import {LocalWorkspace as Workspace} from '../src/local-workspace.js';
import {store} from '../src/storage.js';
import {usageTotals} from '../src/token-usage.js';

const conclusion='<conclusion>Observed: fixture. Result: checked. Next: continue.</conclusion>';
const call=(name,args={},id=name)=>({id,type:'function',function:{name,arguments:JSON.stringify(args)}});
const finish=()=>call('finished',{content:'done'});
const toolBody=message=>JSON.parse(typeof message.content==='string'?message.content:message.content.map(p=>p.type==='text'?p.text:'<image>').join(''));
const runtimeText=request=>request.messages.at(-1)?.role==='tool'?toolBody(request.messages.at(-1)).result.runtime_state||'':'';

async function run(t,batches,{failTool,abortTool,content=conclusion,downloads,initialStep=0,initialState,modelUsage={prompt_tokens:3,completion_tokens:2},finishReason,artifactSnapshots=[],abortArtifactScan=false,platform='mac',saveActionScreenshots=false,failScreenshotWrite=false,abortScreenshotWrite=false}={}) {
  let state;const requests=[],executed=[],events=[],timeline=[],writes=[],controller=new AbortController();
  const snapshot={text:'### Main frame\n- text "fresh state"',url:'https://example.test/',page_id:'page',metadata:{snapshot_depth:4,snapshot_ref:null}};
  t.mock.method(store,'get',async()=>initialState?structuredClone(initialState):initialStep?{step:initialStep,events:[],turns:[],userTurns:[],plan:null}:undefined);
  t.mock.method(store,'put',async(_,value)=>{state=structuredClone(value);});
  for(const [method,fn] of Object.entries({init:async function(){this.info={name:'task-fixture',path:'/tmp/venus/task-fixture',storage:'local',absolute_path:'/tmp/venus/task-fixture'};return this;},list:async()=>[],write:async(path,data)=>{
    if(path.startsWith('trajectory/')) {
      timeline.push('save');
      if(abortScreenshotWrite){controller.abort(new Error('Stopped'));controller.signal.throwIfAborted();}
      if(failScreenshotWrite)throw new Error('disk full');
      writes.push({path,bytes:[...data]});
    }
    return {};
  }}))t.mock.method(Workspace.prototype,method,fn);
  t.mock.method(BrowserExecutor.prototype,'start',async()=>({}));
  t.mock.method(BrowserExecutor.prototype,'pendingDialogs',async()=>null);
  t.mock.method(BrowserExecutor.prototype,'tabs',async()=>[]);
  if(downloads)t.mock.method(BrowserExecutor.prototype,'downloads',async()=>downloads(executed));
  t.mock.method(BrowserExecutor.prototype,'observation',async name=>{
    timeline.push('capture');
    return name==='snapshot'?snapshot:{image:'data:image/jpeg;base64,eA==',url:snapshot.url};
  });
  t.mock.method(BrowserExecutor.prototype,'tool',async name=>{
    executed.push(name);timeline.push(name);
    if(name===abortTool){controller.abort(new Error('Stopped'));controller.signal.throwIfAborted();}
    if(name===failTool || (Array.isArray(failTool)&&failTool.includes(name)))throw new Error('intentional failure');
    return ['snapshot','find_pattern'].includes(name)?snapshot:name==='screenshot'?{image:'data:image/jpeg;base64,eA=='}:{value:'ok'};
  });
  t.mock.method(globalThis,'fetch',async(_,options)=>{
    const index=requests.length;requests.push(JSON.parse(options.body));
    assert.ok(index<batches.length,'No unintended extra model rounds');
    return Response.json({choices:[{message:{content,tool_calls:batches[index]},finish_reason:finishReason}],usage:modelUsage});
  });
  const runtime=new RuntimeClient();runtime.bridge={onEvent:()=>()=>{}};runtime.onEvent(e=>events.push(structuredClone(e)));
  let inventoryCalls=0;
  t.mock.method(runtime,'request',async method=>{
    assert.equal(method,'artifact_inventory');
    if(++inventoryCalls===2 && abortArtifactScan)controller.abort(new Error('Stopped during artifact collection'));
    const snapshot=artifactSnapshots.shift()||{files:[],complete:true,workspacePath:'/tmp/venus/task-fixture'};
    if(snapshot instanceof Error)throw snapshot;
    return structuredClone(snapshot);
  });
  let error;
  try{await runtime.runLocked({conversationId:'test',runId:'run',task:'test',platform,settings:{model:'test',apiUrl:'https://example.test/v1',maxSteps:batches.length,saveActionScreenshots}},controller.signal);}catch(e){error=e;}
  return {state,requests,executed,events,error,writes,timeline};
}

test('every nonterminal batch without a trailing observation receives a snapshot',async t=>{
  const batches=Array.from({length:10},()=>[call('wait',{},'first'),call('wait',{},'second')]);
  const r=await run(t,[...batches,[finish()]]);
  assert.equal(r.error,undefined);
  assert.deepEqual(r.state.turns.filter(turn=>turn.message.tool_calls.some(c=>c.id.startsWith('auto_snapshot_'))).map(turn=>turn.step),Array.from({length:10},(_,i)=>i+1));
  assert.equal(r.executed.filter(name=>name==='snapshot').length,10);
});

test('continuation preserves the conversation step cadence',async t=>{
  const r=await run(t,[[call('wait')],[call('wait')],[finish()]],{initialStep:3});
  assert.equal(r.error,undefined);
  assert.deepEqual(r.state.turns.map(turn=>turn.message.tool_calls.map(c=>c.function.name)),[['wait','snapshot'],['wait','snapshot'],['finished']]);
});

test('explicit snapshots remain available without duplication',async t=>{
  const r=await run(t,[[call('snapshot')],[call('wait')],[finish()]]);
  assert.equal(r.error,undefined);
  assert.deepEqual(r.executed,['snapshot','wait','snapshot']);
  assert.equal(r.state.turns[0].message.tool_calls.length,1);
});

test('empty model responses between checkpoints request tools without appending a snapshot',async t=>{
  const r=await run(t,[[],[finish()]]);
  assert.equal(r.error,undefined);
  assert.deepEqual(r.executed,[]);
  assert.match(r.state.events.find(e=>e.event_type==='context.compiled'&&e.step===2).payload.runtime_text,/did not contain a valid action/);
});

test('a missing observation at step 5 is executed and replayed with a valid native tool pair',async t=>{
  const r=await run(t,[[call('browser_code',{code:'return 1;'})],[finish()]],{initialStep:4});
  assert.equal(r.error,undefined);assert.deepEqual(r.executed,['browser_code','snapshot']);
  const turn=r.state.turns[0],auto=turn.message.tool_calls.at(-1);
  assert.equal(auto.function.name,'snapshot');assert.equal(auto.function.arguments,'{}');
  assert.equal(turn.results.at(-1).id,auto.id);assert.equal(turn.results.at(-1).ok,true);
  assert.equal(turn.results.at(-1).result.metadata.snapshot_depth,4);
  const actionEvents=r.events.filter(e=>e.payload?.payload?.tool_call_id===auto.id);
  assert.deepEqual(actionEvents.map(e=>e.payload.event_type),['action.proposed','action.completed']);
  assert.ok(actionEvents.every(e=>e.payload.payload.runtime_default_observation));
  const replay=r.requests[1].messages;
  assert.ok(replay.some(m=>m.role==='assistant'&&m.tool_calls?.some(c=>c.id===auto.id)));
  assert.equal(replay.filter(m=>m.role==='tool'&&m.tool_call_id===auto.id).length,1);
  assert.match(JSON.stringify(replay),/fresh state/);
  assert.equal(r.state.feedback,'');
});

for(const names of [['snapshot','wait'],['wait','snapshot','wait']])test(`observation before an action still needs a trailing observation: ${names.join(', ')}`,async t=>{
  const r=await run(t,[names.map((name,i)=>call(name,{},`explicit_${i}`)),[finish()]],{initialStep:4});
  assert.equal(r.error,undefined);assert.deepEqual(r.executed,[...names,'snapshot']);
  assert.equal(r.state.turns[0].message.tool_calls.at(-1).function.name,'snapshot');
});

for(const name of ['find_pattern','screenshot'])test(`${name} before a later action still receives a trailing snapshot`,async t=>{
  const r=await run(t,[[call(name,name==='find_pattern'?{regex:'fresh'}:{}),call('wait')],[finish()]],{initialStep:4});
  assert.equal(r.error,undefined);assert.deepEqual(r.executed,[name,'wait','snapshot']);
});

for(const name of ['snapshot','find_pattern','screenshot'])test(`a batch already ending in ${name} gets no duplicate`,async t=>{
  const r=await run(t,[[call(name,name==='find_pattern'?{regex:'fresh'}:{})],[finish()]],{initialStep:4});
  assert.equal(r.error,undefined);assert.deepEqual(r.executed,[name]);
  assert.equal(r.state.turns[0].message.tool_calls.length,1);
});

for(const name of ['finished','call_user'])test(`${name} remains the terminal action without a fallback`,async t=>{
  const r=await run(t,[[call('wait'),call(name,{content:'done'})]],{initialStep:4});
  assert.equal(r.error,undefined);assert.deepEqual(r.executed,['wait']);
  assert.equal(r.state.turns[0].message.tool_calls.at(-1).function.name,name);
});

test('unique trailing snapshot IDs avoid provider collisions',async t=>{
  const r=await run(t,[[call('wait',{},'auto_snapshot_run_1')],[finish()]],{initialStep:4});
  assert.equal(r.error,undefined);assert.deepEqual(r.executed,['wait','snapshot']);
  const ids=r.state.turns[0].message.tool_calls.map(c=>c.id);
  assert.equal(new Set(ids).size,2);
});

test('batch failure executes the appended snapshot and retains failure feedback',async t=>{
  const r=await run(t,[[call('wait')],[finish()]],{initialStep:4,failTool:'wait'});
  assert.equal(r.error,undefined);assert.deepEqual(r.executed,['wait','snapshot']);
  const result=r.state.turns[0].results.at(-1);
  assert.equal(result.name,'snapshot');assert.equal(result.ok,true);
  assert.deepEqual(r.timeline,['capture','wait','snapshot']);
  assert.match(JSON.stringify(r.requests[1].messages),/intentional failure/);
});

test('snapshot failure is recorded and does not recursively append more snapshots',async t=>{
  const r=await run(t,[[call('wait')],[finish()]],{initialStep:4,failTool:'snapshot'});
  assert.equal(r.error,undefined);assert.deepEqual(r.executed,['wait','snapshot']);
  assert.equal(r.state.turns[0].results.at(-1).ok,false);
});

test('stop during an action never executes the fallback',async t=>{
  const r=await run(t,[[call('wait')]],{initialStep:4,abortTool:'wait'});
  assert.ok(r.error);assert.deepEqual(r.executed,['wait']);assert.equal(r.state.status,'stopped');
  assert.equal(r.state.turns[0].results.at(-1).name,'snapshot');
  assert.equal(r.state.turns[0].results.at(-1).ok,false);
});

for(const [label,content] of [
  ['missing',''],['untagged','I will continue.'],['repeated',conclusion+conclusion],
  ['overlong',`<conclusion>${'x'.repeat(801)}</conclusion>`],
])test(`${label} summary allows execution and produces no extra model instructions`,async t=>{
  const r=await run(t,[[call('wait')],[finish()]],{content});
  assert.equal(r.error,undefined);assert.deepEqual(r.executed,['wait','snapshot']);
  assert.ok(r.state.turns[0].results.every(result=>result.ok));
  assert.equal(r.state.turns[0].message.content,content);
  const current=runtimeText(r.requests[1]);
  assert.doesNotMatch(current,/Summary format reminder/);
  assert.equal(r.state.status,'completed');
});

test('missing summary cannot bypass invalid tool arguments',async t=>{
  const r=await run(t,[[call('click',{point:[-1,825]})],[finish()]],{initialStep:4,content:''});
  assert.equal(r.error,undefined);assert.deepEqual(r.executed,[]);
  assert.ok(r.state.turns[0].results.every(r=>!r.ok));
  const current=runtimeText(r.requests[1]);
  assert.match(current,/did not contain a valid action/);
  assert.doesNotMatch(current,/Summary format reminder/);
});

test('real tool errors remain visible in the failed tool reply',async t=>{
  const r=await run(t,[[call('wait')],[finish()]],{initialStep:4,content:'',failTool:'wait'});
  assert.equal(r.error,undefined);assert.deepEqual(r.executed,['wait','snapshot']);
  assert.equal(r.state.turns[0].results.at(-1).ok,true);
  const current=runtimeText(r.requests[1]);
  assert.match(JSON.stringify(r.requests[1].messages),/intentional failure/);
  assert.doesNotMatch(current,/Summary format reminder/);
});

test('empty text without tools does not add an observation or finish the task implicitly',async t=>{
  const r=await run(t,[[]],{initialStep:4,content:''});
  assert.match(r.error.message,/最大步数/);
  assert.deepEqual(r.executed,[]);assert.notEqual(r.state.status,'completed');
});


test('captured downloads appear in the action result and the next model context',async t=>{
  const record={id:'d',status:'completed',path:'report.csv',bytes:4};
  const r=await run(t,[[call('browser_code',{code:'await page.locator("a").click();'})],[finish()]],{downloads:executed=>executed.length?[record]:[]});
  assert.equal(r.error,undefined);
  assert.deepEqual(r.state.turns[0].results[0].result.downloads,[record]);
  assert.match(JSON.stringify(r.requests[1].messages.at(-1)),/report.csv/);
});

test('a newly failed download cannot silently finish in the same model batch',async t=>{
  const record={id:'d',status:'failed',filename:'report.csv',error:'Download HTTP 403'};
  const r=await run(t,[[call('browser_code',{code:'await page.locator("a").click();'}),finish()],[call('call_user',{content:'Download failed'})]],{downloads:executed=>executed.length?[record]:[]});
  assert.equal(r.error,undefined);
  assert.equal(r.state.turns[0].results[1].ok,false);
  assert.match(r.state.turns[0].results[1].result.error,/download failed/);
  assert.equal(r.state.status,'waiting_user');
  assert.match(JSON.stringify(r.requests[1].messages),/HTTP 403/);
});


test('continuation attaches runtime state to live tool replies and omits standalone checkpoint state',async t=>{
  const r=await run(t,[[call('wait')],[finish()]],{initialStep:40,platform:'MacIntel'});
  assert.equal(r.error,undefined);
  assert.deepEqual(r.requests[0].messages.map(m=>m.role),['system','user']);
  assert.equal(r.requests[1].messages.at(-1).role,'tool');
  const text=runtimeText(r.requests[1]);
  assert.match(text,/Browser platform: macOS/);
  assert.match(text,/step=2\/2/);
  assert.match(text,/workspace_path:\/tmp\/venus\/task-fixture/);
  assert.doesNotMatch(text,/workspace_location|"plan"|user_turns/);
});


test('trajectory captures and writes each action before execution, including fallback and terminal',async t=>{
  const r=await run(t,[[call('wait')],[finish()]],{initialStep:4,saveActionScreenshots:true});
  assert.equal(r.error,undefined);
  assert.deepEqual(r.timeline,['capture','capture','save','wait','capture','save','snapshot','capture','save']);
  assert.equal(r.writes.length,3);
  assert.match(r.writes[0].path,/^trajectory\/step-0005-action-01-before-[a-f0-9-]+\.jpg$/);
  assert.match(r.writes[1].path,/step-0005-action-02/);assert.match(r.writes[2].path,/step-0006-action-01/);
  assert.deepEqual(r.writes[0].bytes,[120]);
  assert.equal(r.state.turns[0].results[0].result.trajectory.before_screenshot,r.writes[0].path);
});
test('trajectory is off by default and adds no screenshot captures or files',async t=>{
  const r=await run(t,[[call('wait')],[finish()]]);
  assert.deepEqual(r.timeline,['capture','wait','snapshot']);assert.deepEqual(r.writes,[]);
});
test('trajectory preserves the before image of failed actions but skips unexecuted calls',async t=>{
  const r=await run(t,[[call('wait'),call('click',{point:[1,1]})],[finish()]],{initialStep:4,saveActionScreenshots:true,failTool:'wait'});
  assert.equal(r.writes.length,3);
  assert.ok(r.state.turns[0].results[0].result.trajectory.before_screenshot);
  assert.equal(r.state.turns[0].results[1].result.status,'skipped');
  assert.equal(r.state.turns[0].results[1].result.trajectory,undefined);
});
test('trajectory save failures are reported without preventing the actual action',async t=>{
  const r=await run(t,[[call('wait')],[finish()]],{initialStep:4,saveActionScreenshots:true,failScreenshotWrite:true});
  assert.equal(r.error,undefined);assert.deepEqual(r.executed,['wait','snapshot']);
  assert.match(r.state.turns[0].results[0].result.trajectory.error,/disk full/);
  assert.doesNotMatch(JSON.stringify(r.requests[1].messages),/disk full/);
});
test('stopping during screenshot save prevents the following action',async t=>{
  const r=await run(t,[[call('wait')]],{saveActionScreenshots:true,abortScreenshotWrite:true});
  assert.ok(r.error);assert.deepEqual(r.executed,[]);assert.equal(r.state.status,'stopped');
});


test('failed terminal batch replays tool errors without inserting an unsolicited screenshot',async t=>{
  const r=await run(t,[[call('wait'),finish()],[finish()]],{failTool:'wait'});
  assert.equal(r.error,undefined);
  assert.deepEqual(r.timeline,['capture','wait']);
  assert.match(JSON.stringify(r.requests[1].messages),/intentional failure/);
  assert.ok(!r.requests[1].messages.some(m=>Array.isArray(m.content)&&m.content.some(p=>p.type==='image_url')));
});

test('consecutive identical observation tools keep the last call and its arguments',async t=>{
  const r=await run(t,[[call('snapshot',{},'old'),call('snapshot',{ref:''},'new')],[finish()]]);
  assert.deepEqual(r.executed,['snapshot']);
  const calls=r.requests[1].messages.find(m=>m.tool_calls).tool_calls;
  assert.deepEqual(calls,[call('snapshot',{},'new')]);
  assert.equal(r.requests[0].parallel_tool_calls,false);
});
test('explicit screenshot is returned exactly once even on the next live turn',async t=>{
  const r=await run(t,[[call('screenshot')],[call('wait')],[finish()]]);
  for(const request of r.requests.slice(1)){
    const images=request.messages.flatMap(m=>Array.isArray(m.content)?m.content:[]).filter(p=>p.type==='image_url');
    assert.equal(images.length,1);
  }
});

for(const name of ['snapshot','find_pattern','screenshot'])test(`explicit final ${name} runs after failure while intervening actions stay skipped`,async t=>{
  const observation=call(name,name==='find_pattern'?{regex:'fresh'}:{});
  const r=await run(t,[[call('wait'),call('click',{point:[1,1]}),observation],[finish()]],{failTool:'wait'});
  assert.equal(r.error,undefined);assert.deepEqual(r.executed,['wait',name]);
  const results=r.state.turns[0].results;
  assert.equal(results[1].result.status,'skipped');assert.equal(results[2].ok,true);
  assert.deepEqual(r.timeline,['capture','wait',name]);
  assert.match(JSON.stringify(r.requests[1].messages),/intentional failure/);
});
test('final observation failure preserves both original and observation errors without an extra capture',async t=>{
  const r=await run(t,[[call('wait')],[finish()]],{initialStep:4,failTool:['wait','snapshot']});
  assert.equal(r.error,undefined);assert.deepEqual(r.executed,['wait','snapshot']);
  const replies=r.requests[1].messages.filter(m=>m.role==='tool').map(toolBody);
  assert.deepEqual(replies.map(r=>[r.name,r.result.error]),[['wait','intentional failure'],['snapshot','intentional failure']]);
  assert.deepEqual(r.timeline,['capture','wait','snapshot']);
});
test('invalid final observation arguments are never executed',async t=>{
  const r=await run(t,[[call('wait'),call('snapshot',{unknown:true})],[finish()]]);
  assert.equal(r.error,undefined);assert.deepEqual(r.executed,[]);
  assert.equal(r.state.turns[0].results[0].result.status,'error');
  assert.equal(r.state.turns[0].results[1].ok,false);
  assert.match(r.state.turns[0].results[1].result.error,/Unknown argument unknown/);
});
test('malformed JSON in final observation is not silently changed to empty arguments',async t=>{
  const invalid=call('snapshot');invalid.function.arguments='{';
  const r=await run(t,[[call('wait'),invalid],[finish()]]);
  assert.equal(r.error,undefined);assert.deepEqual(r.executed,[]);
  assert.equal(r.state.turns[0].results[1].ok,false);
});

test('usage persists per request, resets task totals on continuation and never enters model context',async t=>{
  const modelUsage={prompt_tokens:10,prompt_cache_hit_tokens:6,prompt_cache_miss_tokens:4,completion_tokens:2};
  const first=await run(t,[[call('wait')],[finish()]],{modelUsage});
  assert.equal(usageTotals(first.state.usage).input,20);
  assert.equal(usageTotals(first.state.totalUsage).hit,12);
  const usageEvents=first.events.filter(e=>e.payload?.event_type==='model.usage');
  assert.equal(usageEvents.length,2);
  assert.equal(usageTotals(usageEvents[0].payload.payload.run_usage).requests,1);
  assert.equal(first.events.at(-1).payload.usage.peak.requests+first.events.at(-1).payload.usage.offPeak.requests,2);
  const second=await run(t,[[finish()]],{initialState:first.state,modelUsage});
  assert.equal(second.error,undefined);
  assert.deepEqual(second.requests[0].messages.map(m=>m.role),['system','user']);
  assert.equal(usageTotals(second.state.usage).input,10);
  assert.equal(usageTotals(second.state.totalUsage).input,30);
  assert.equal(usageTotals(second.state.totalUsage).output,6);
  assert.doesNotMatch(JSON.stringify(second.requests[0].messages),/totalUsage|run_usage|DeepSeek Flash/);
});

test('usage returned for truncated output is saved and emitted even without model.response',async t=>{
  const r=await run(t,[[finish()]],{finishReason:'length',modelUsage:{prompt_tokens:20,prompt_cache_hit_tokens:15,prompt_cache_miss_tokens:5,completion_tokens:7}});
  assert.match(r.error.message,/截断/);
  assert.equal(r.state.status,'failed');
  assert.equal(usageTotals(r.state.totalUsage).output,7);
  assert.ok(r.events.some(e=>e.payload?.event_type==='model.usage'));
  assert.ok(!r.events.some(e=>e.payload?.event_type==='model.response'));
});

test('stop preserves usage and old sessions mark historical cost as unavailable',async t=>{
  const initialState={step:1,events:[],turns:[{step:1,message:{content:'old'},results:[]}],userTurns:[],plan:null};
  const r=await run(t,[[call('wait')]],{initialState,abortTool:'wait'});
  assert.equal(r.state.status,'stopped');
  assert.equal(r.state.usageHistoryIncomplete,true);
  assert.equal(usageTotals(r.state.totalUsage).output,2);
  assert.equal(usageTotals(r.state.totalUsage).unknownCache,3);
});

for(const stopped of [false,true])test(`artifacts are collected after ${stopped?'stop':'completion'} without entering model context`,async t=>{
  const snapshot=files=>({files,complete:true,workspacePath:'/tmp/venus/task-fixture'});
  const file={path:'nested/report.docx',name:'report.docx',size:123,fingerprint:'new'};
  const r=await run(t,stopped?[[call('wait')]]:[[finish()]],{abortTool:stopped?'wait':undefined,artifactSnapshots:[snapshot([]),snapshot([file])]});
  assert.equal(r.state.artifacts.files[0].change,'created');
  assert.ok(r.events.some(e=>e.payload?.event_type==='artifacts.collected'));
  assert.doesNotMatch(JSON.stringify(r.requests[0].messages),/artifact_inventory|fingerprint|本次产物/);
  if(!stopped)assert.deepEqual(r.events.at(-1).payload.artifacts,r.state.artifacts);
});

test('an old or unavailable artifact service does not turn a completed task into a failure',async t=>{
  const r=await run(t,[[finish()]],{artifactSnapshots:[new Error('Unknown workspace operation')]});
  assert.equal(r.error,undefined);
  assert.equal(r.state.status,'completed');
  assert.deepEqual(r.state.artifacts.files,[]);
  assert.match(r.state.artifacts.warning,/本地服务已更新/);
});

test('stopping during the final artifact scan retains files and does not emit completion',async t=>{
  const snapshot=files=>({files,complete:true,workspacePath:'/tmp/venus/task-fixture'});
  const r=await run(t,[[finish()]],{abortArtifactScan:true,artifactSnapshots:[snapshot([]),snapshot([{path:'report.docx',fingerprint:'new',size:2}])]});
  assert.equal(r.state.status,'stopped');
  assert.equal(r.state.artifacts.files[0].path,'report.docx');
  assert.ok(!r.events.some(e=>e.event==='result'));
});
