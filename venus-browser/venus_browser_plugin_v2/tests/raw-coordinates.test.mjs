import test from 'node:test';
import assert from 'node:assert/strict';
import {BrowserExecutor} from '../src/browser-executor.js';
import {TOOL_DEFINITIONS} from '../src/tool-definitions.js';
import {validateValue} from '../src/context-compiler.js';
function executor(t) {
  const e=new BrowserExecutor({onEvent:()=>()=>{}},null,new AbortController().signal),commands=[];
  e.metadata=async()=>({width:2560,height:1440,dpr:2});
  e.command=async(method,params)=>{commands.push({method,...params});};
  t.after(()=>e.dispose());return {e,commands};
}
for(const [name,count] of [['click',1],['double_click',2],['triple_click',3],['long_press',1]])test(`${name} dispatches normalized screenshot coordinates in viewport CSS pixels`,async t=>{
  const {e,commands}=executor(t);await e.tool(name,{point:[499.5,499.5],duration:.001});
  assert.equal(commands.filter(c=>c.type==='mousePressed').length,count);
  assert.ok(commands.every(c=>c.x===1280&&c.y===720));
});
test('drag maps both normalized endpoints',async t=>{
  const {e,commands}=executor(t);const result=await e.tool('drag',{start:[499.5,499.5],end:[999,999]});
  assert.equal(result.metadata.executor_info.phase,'end');
  assert.deepEqual(commands.filter(c=>c.type!=='mouseMoved').map(c=>c.type),['mousePressed','mouseReleased']);
  assert.deepEqual([commands[0].x,commands[0].y],[1280,720]);
  assert.deepEqual([commands.at(-1).x,commands.at(-1).y],[2559,1439]);
});
test('drag phase is optional and only accepts dragging or end',()=>{
  const schema=TOOL_DEFINITIONS.find(t=>t.function.name==='drag').function.parameters;
  assert.deepEqual(schema.required,['start','end']);
  assert.deepEqual(schema.properties.phase.enum,['dragging','end']);
  assert.equal(schema.properties.phase.default,'end');
  const args={start:[10,20],end:[40,50]};
  validateValue(args,schema);
  for(const phase of ['dragging','end'])validateValue({...args,phase},schema);
  for(const phase of ['start','stop','',null,true,[]])assert.throws(()=>validateValue({...args,phase},schema));
});
test('drag shares one press across segments, snapshots and screenshots',async t=>{
  const {e,commands}=executor(t);
  e.observation=async()=>({});
  const segment=(x,y,phase)=>e.tool('drag',{start:[x,250],end:[y,250],phase});
  await segment(20,200,'dragging');
  await e.tool('snapshot',{});
  await segment(200,500,'dragging');
  await e.tool('screenshot',{});
  assert.equal(commands.at(-1).buttons,1);
  assert.ok(!commands.some(c=>c.type==='mouseReleased'));
  await segment(500,800,'end');
  assert.deepEqual(commands.filter(c=>c.type!=='mouseMoved').map(c=>c.type),['mousePressed','mouseReleased']);
  assert.ok(commands.slice(1,-1).every(c=>c.buttons===1));
  assert.equal(commands.at(-1).buttons,0);
});
test('a failed drag or invalid continuation releases the held mouse once',async t=>{
  const {e,commands}=executor(t);
  const args={start:[0,0],end:[100,100],phase:'dragging'};
  const send=e.command;
  e.command=async(method,params)=>{
    if(params.type==='mouseMoved'&&params.buttons===1)throw new Error('movement failed');
    return send(method,params);
  };
  await assert.rejects(e.tool('drag',args),/movement failed/);
  e.command=send;
  await e.tool('drag',args);
  await assert.rejects(e.tool('drag',{...args,end:[-1,100]}),/normalized/);
  await e.tool('drag',args);
  await assert.rejects(e.tool('drag',{...args,phase:'start'}),/phase/);
  await e.dispose();
  assert.equal(commands.filter(c=>c.type==='mouseReleased').length,3);
});
test('changing page, starting another gesture or stopping releases on the original session',async t=>{
  const controller=new AbortController(),events=[];
  let emit;
  const bridge={onEvent:fn=>{emit=fn;return ()=>{};},request:async(_, {message})=>{events.push(message);return {};}};
  const e=new BrowserExecutor(bridge,null,controller.signal);
  t.after(()=>e.dispose());
  e.metadata=async()=>({url:'https://example.test/',width:1000,height:1000});
  e.sessionId='original';
  const drag=()=>e.tool('drag',{start:[10,10],end:[90,10],phase:'dragging'});
  await drag();
  e.sessionId='new';
  await assert.rejects(drag(),/page changed/);
  await drag();
  emit('cdp_event',{sessionId:'new',method:'Page.frameNavigated',params:{frame:{id:'main'}}});
  await drag();
  await e.tool('click',{point:[42,80]});
  await drag();
  controller.abort();
  await e.dispose();
  const releases=events.filter(m=>m.params.type==='mouseReleased');
  assert.deepEqual(releases.map(m=>m.sessionId),['original','new','new','new','new']);
  assert.deepEqual(releases.map(m=>m.params.x),[90,90,90,42,90]);
});
test('upload maps normalized coordinates to DOM file input hit testing',async t=>{
  const {e}=executor(t);let request;e.files=async()=>['fixture'];e.dom=async value=>{request=value;};
  await e.tool('upload',{point:[999,999],filenames:['file.txt']});
  assert.deepEqual(request.point,[2559,1439]);
});
test('invalid and out-of-viewport points fail before any pointer events',async t=>{
  const {e,commands}=executor(t);
  for(const point of [[-1,0],[0,NaN],[Infinity,0],[2560,0],[0,1440],[1],[1,2,3]])await assert.rejects(e.tool('click',{point}));
  await assert.rejects(e.tool('drag',{start:[1,1],end:[2560,0]}));
  assert.deepEqual(commands,[]);
  await e.tool('click',{point:[0,0]});await e.tool('click',{point:[999,999]});
});
test('all GUI coordinate fields accept only the normalized range',()=>{
  let count=0;
  for(const tool of TOOL_DEFINITIONS)for(const [key,schema] of Object.entries(tool.function.parameters.properties||{})) {
    if(!['point','start','end'].includes(key))continue;
    validateValue([999,999],schema);
    assert.throws(()=>validateValue([1000,825],schema));
    assert.throws(()=>validateValue([-1,825],schema));
    assert.equal(schema.items.maximum,999);assert.match(schema.description,/normalized screenshot/);count++;
  }
  assert.equal(count,8);
});
