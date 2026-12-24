import test from 'node:test';
import assert from 'node:assert/strict';
import {Snapshotter,renderSnapshotNodes} from '../src/snapshot.js';
import {BrowserExecutor} from '../src/browser-executor.js';

function fixture({matches=[],nodes=[{role:'button',ref:'e1',locator:{text:'Save'}}],frames}={}) {
  const calls=[];
  const executor={refs:new Map([['e900',{stale:true}]]),
    evaluateInPage:async(expression,frame)=>{calls.push({expression,frame});return JSON.stringify({nodes,next:2,documentId:'document'});},
    dom:async({op})=>{if(op==='count')return matches.length;throw new Error('Must not act on an invalid ref');}};
  const snapshotter=new Snapshotter(executor);
  snapshotter.frames=async()=>frames||[{index:0,frameId:'main',sessionId:'tab',url:'https://example.test'}];
  snapshotter.describeFrame=async frame=>{frame.hidden ||= false;};
  snapshotter.refs=async()=>({maximum:900,matches});
  return {snapshotter,executor,calls};
}

test('missing scoped ref returns a fresh full snapshot and restarts ref numbering',async()=>{
  const {snapshotter,executor,calls}=fixture();
  const text=await snapshotter.capture({ref:'e900'});
  assert.match(text,/^### Snapshot fallback: ref e900 matched 0 elements/);
  assert.match(text,/### Main frame/);
  assert.match(calls[0].expression,/"start":1/);
  assert.match(calls[0].expression,/"scopeRef":null,"preserveRefs":false/);
  assert.equal(executor.refs.has('e900'),false);
});

test('ambiguous, hidden and malformed refs still fail, and selection never falls back',async()=>{
  await assert.rejects(fixture({matches:[{visible:true},{visible:true}]}).snapshotter.capture({ref:'e1'}),/matched 2 elements/);
  await assert.rejects(fixture({matches:[{visible:false}]}).snapshotter.capture({ref:'e1'}),/not visible/);
  await assert.rejects(fixture().snapshotter.capture({ref:'bad'}),/observed e-number/);
  const {snapshotter,calls}=fixture();
  await assert.rejects(snapshotter.select('e1','new'),/matched 0 elements/);
  assert.equal(calls.length,0);
});

test('valid scoped capture preserves refs; clickable output always exposes its ref',async()=>{
  const {snapshotter,calls}=fixture({matches:[{visible:true}]});
  assert.match(await snapshotter.capture({ref:'e1'}),/^### Scope:/);
  assert.match(calls[0].expression,/"start":901/);
  assert.match(calls[0].expression,/"scopeRef":"e1","preserveRefs":true/);
  assert.equal(renderSnapshotNodes([{role:'clickable',ref:'e7',locator:{'click-source':'react-onClick',text:'Open'}}]),'- clickable [ref=e7] [click-source="react-onClick"] [text="Open"]');
});

test('empty snapshots fail; unloaded frames are reported without evaluating them',async()=>{
  await assert.rejects(fixture({nodes:[]}).snapshotter.capture(),/snapshot was empty/);
  const frames=[{index:0,frameId:'main',url:'https://example.test'},{index:1,frameId:'lazy',parentId:'main',url:''}];
  const {snapshotter,calls}=fixture({frames});
  assert.match(await snapshotter.capture(),/1 unloaded frame\(s\) skipped/);
  assert.equal(calls.length,1);
});

test('child timeout retains captured content; root timeout fails',async()=>{
  const frames=[{index:0,frameId:'main'},{index:1,frameId:'child',parentId:'main',ownerRef:'e2'}];
  const {snapshotter,executor}=fixture({frames});
  executor.evaluateInPage=async(_expression,frame)=>{
    if(frame.index===1)throw new Error('Runtime.evaluate: Execution was terminated (timed out)');
    return JSON.stringify({nodes:[{role:'iframe',ref:'e2'}],next:3});
  };
  assert.match(await snapshotter.capture(),/Incomplete snapshot: frame 1 timed out/);
  executor.evaluateInPage=async()=>{throw new Error('Snapshot deadline reached');};
  await assert.rejects(snapshotter.capture(),/Snapshot timed out \(overall limit 3s\)/);
});

test('page evaluation selects default contexts per frame and replaces them after navigation',async()=>{
  let listener;const commands=[];
  const bridge={onEvent:fn=>{listener=fn;return ()=>{};},request:async(_name,{message})=>{commands.push(message);return {result:{value:'ok'}};}};
  const ex=new BrowserExecutor(bridge,null,new AbortController().signal);
  const emit=(sessionId,method,params)=>listener('cdp_event',{sessionId,method,params});
  const create=(sessionId,id,frameId,isDefault=true)=>emit(sessionId,'Runtime.executionContextCreated',{context:{id,uniqueId:`context-${id}`,auxData:{frameId,isDefault}}});
  create('tab',1,'main');create('tab',2,'main',false);create('child',3,'oopif');
  await ex.evaluateInPage('document.title',{sessionId:'tab',frameId:'main'});
  assert.equal(commands.at(-1).params.uniqueContextId,'context-1');
  await ex.evaluateInPage('document.title',{sessionId:'child',frameId:'oopif'});
  assert.equal(commands.at(-1).sessionId,'child');
  emit('tab','Runtime.executionContextsCleared',{});create('tab',4,'main');
  await ex.evaluateInPage('document.title',{sessionId:'tab',frameId:'main'});
  assert.equal(commands.at(-1).params.uniqueContextId,'context-4');
  emit('tab','Target.detachedFromTarget',{sessionId:'child'});
  await assert.rejects(ex.evaluateInPage('document.title',{sessionId:'child',frameId:'oopif'}),/Cannot find default execution context/);
  ex.dispose();
});
