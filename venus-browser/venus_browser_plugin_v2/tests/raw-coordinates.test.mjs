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
  const {e,commands}=executor(t);await e.tool('drag',{start:[499.5,499.5],end:[999,999]});
  assert.deepEqual([commands[0].x,commands[0].y],[1280,720]);
  assert.deepEqual([commands.at(-1).x,commands.at(-1).y],[2559,1439]);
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
