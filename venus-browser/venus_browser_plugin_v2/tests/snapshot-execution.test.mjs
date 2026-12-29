import test from 'node:test';
import assert from 'node:assert/strict';
import {Snapshotter,renderSnapshotNodes} from '../src/snapshot.js';
import {BrowserExecutor} from '../src/browser-executor.js';

function fixture({matches=[],nodes=[{role:'button',ref:'e1',locator:{text:'Save'}}],frames}={}) {
  const calls=[];
  const executor={refs:new Map([['e900',{stale:true}]]),
    poll:fn=>fn(),metadata:async()=>({url:'https://example.test/'}),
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
  assert.equal(text,await fixture().snapshotter.capture());
  assert.match(text,/^### Main frame/);
  assert.match(calls[0].expression,/"start":1/);
  assert.match(calls[0].expression,/"scopeRef":null,"preserveRefs":false/);
  assert.equal(executor.refs.has('e900'),false);
});

test('a missing ref produces exactly the same observation and metadata as snapshot()',async()=>{
  const expected=await fixture().snapshotter.observation('snapshot');
  assert.equal(expected.metadata.snapshot_ref,null);
  assert.deepEqual(await fixture().snapshotter.observation('snapshot',{ref:'e900'}),expected);
  const scoped=fixture({matches:[{visible:true}]});
  assert.equal((await scoped.snapshotter.observation('snapshot',{ref:'e900'})).metadata.snapshot_ref,'e900');
  const {snapshotter,executor}=fixture({matches:[{visible:true}]});
  const collect=executor.evaluateInPage;
  executor.evaluateInPage=async (expression,frame)=>{
    if(expression.includes('"scopeRef":"e900"'))throw new Error('Snapshot root is no longer present. Refresh the snapshot.');
    return collect(expression,frame);
  };
  assert.deepEqual(await snapshotter.observation('snapshot',{ref:'e900'}),expected);
});

test('invalid snapshot data retries the whole page once without page JSON serialization',async()=>{
  const nodes=[{role:'button',ref:'e1',locator:{tag:'button',id:'save',text:'Save'}}];
  const expected=await fixture({nodes}).snapshotter.observation('snapshot');
  for(const [args,matches] of [[{ref:'e1'},[{visible:true}]],[{ref:'e900'},[]],[{},[]]]) {
    for(const invalid of ['{"nodes":{}}','null','{']) {
      const {snapshotter,executor,calls}=fixture({matches,nodes});
      const collect=executor.evaluateInPage;
      executor.evaluateInPage=async(expression,frame)=>{
        const valid=await collect(expression,frame);
        if(expression.startsWith('JSON.stringify('))return invalid;
        const result=JSON.parse(valid);
        result.nodes[0].locator=Object.entries(result.nodes[0].locator);
        return result;
      };
      assert.deepEqual(await snapshotter.observation('snapshot',args),expected);
      assert.equal(calls.length,2);
      assert.match(calls[1].expression,/"start":1,.*"scopeRef":null,"preserveRefs":false/);
      assert.deepEqual([...executor.refs.keys()],['e1']);
    }
  }
});

test('invalid data from a child of the scoped element also resets the whole scope',async()=>{
  const frames=[{index:0,frameId:'main'},{index:1,frameId:'child',parentId:'main',ownerRef:'e2'}];
  const {snapshotter,executor}=fixture({frames});
  snapshotter.refs=async frame=>({maximum:2,matches:frame.index===0?[{visible:true}]:[]});
  executor.evaluateInPage=async(expression,frame)=>{
    if(frame.index===0)return JSON.stringify({nodes:[{role:'iframe',ref:'e2'}],next:3});
    if(expression.includes('"preserveRefs":true'))return '{}';
    return {nodes:[{role:'text',name:'Child content'}],next:3};
  };
  const result=await snapshotter.observation('snapshot',{ref:'e1'});
  assert.equal(result.metadata.snapshot_ref,null);
  assert.match(result.text,/^### Main frame/);
  assert.match(result.text,/Child content/);
});

test('an empty subtree falls back but a persistently invalid full snapshot stops',async()=>{
  const {snapshotter,executor}=fixture({matches:[{visible:true}]});
  const collect=executor.evaluateInPage;
  executor.evaluateInPage=async(expression,frame)=>expression.includes('"scopeRef":"e1"')
    ? JSON.stringify({nodes:[],next:901}) : collect(expression,frame);
  assert.deepEqual(await snapshotter.observation('snapshot',{ref:'e1'}),await fixture().snapshotter.observation('snapshot'));
  let attempts=0;
  executor.evaluateInPage=async()=>{attempts++;return '{}';};
  await assert.rejects(snapshotter.capture({ref:'e1'}),/Invalid semantic snapshot result/);
  assert.equal(attempts,2);
});

test('whitespace in a snapshot ref requests the full page even if the trimmed ref exists',async()=>{
  const expected=await fixture().snapshotter.observation('snapshot');
  for(const ref of ['\ne1','e1\r\n','\te1',' e1 ','e 1','\n','']) {
    const {snapshotter}=fixture({matches:[{visible:true}]});
    snapshotter.refs=async()=>assert.fail('should not resolve a scope');
    assert.deepEqual(await snapshotter.observation('snapshot',{ref}),expected);
  }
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

test('snapshot and find_pattern expose editor type and focus without duplicating textboxes or creating refs',async()=>{
  const {snapshotter,executor}=fixture();
  executor.evaluateInPage=async()=>JSON.stringify({
    nodes:[
      {role:'textbox',ref:'e1',states:[],locator:{id:'ordinary'}},
      {role:'textbox',ref:'e2',states:['readonly'],locator:{tag:'div'},value:'example'}
    ],
    editors:[
      {editor:'monaco',ref:null,focused:true,label:'代码编辑器'},
      {editor:'codemirror-6',ref:'e2',focused:false,readonly:true}
    ],next:3,documentId:'fixture'
  });
  const {text}=await snapshotter.observation('snapshot');
  assert.equal(text,[
    '### Main frame [frame_id=0]',
    '- textbox [editor="monaco"] [focused] [aria-label="代码编辑器"]',
    '- textbox [id="ordinary"]',
    '- textbox [editor="codemirror-6"] [readonly] [value="example"] [tag="div"]'
  ].join('\n'));
  assert.deepEqual([...executor.refs.keys()],['e1','e2']);
  const match=await snapshotter.observation('find_pattern',{regex:'editor="monaco"'});
  assert.equal(match.metadata.match_count,1);
  assert.match(match.text,/\[editor="monaco"\] \[focused\]/);
  assert.doesNotMatch(match.text,/ordinary|codemirror/);
});

test('a deep editor remains discoverable at the snapshot depth limit and is only marked once on expansion',async()=>{
  const {snapshotter,executor}=fixture();
  executor.evaluateInPage=async()=>{
    let node={role:'textbox',ref:'e5',states:[],locator:{tag:'div'}};
    for(let n=4;n>0;n--)node={role:'group',ref:'e'+n,children:[node]};
    return JSON.stringify({nodes:[node],editors:[{editor:'slate',ref:'e5',focused:true}],next:6});
  };
  const limited=await snapshotter.capture();
  assert.match(limited,/collapsed/);
  assert.match(limited,/textbox \[editor="slate"\] \[focused\]/);
  const full=await snapshotter.capture({depth:null});
  assert.equal(full.match(/\[editor=/g).length,1);
  assert.match(full,/textbox \[editor="slate"\] \[focused\] \[tag="div"\]/);
});
