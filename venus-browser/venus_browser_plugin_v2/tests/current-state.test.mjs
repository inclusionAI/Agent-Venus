import test from 'node:test';
import assert from 'node:assert/strict';
import {BrowserExecutor} from '../src/browser-executor.js';
import {Workspace} from '../src/workspace.js';
import {browserPlatform} from '../src/runtime-platform.js';

test('tab indexes follow tool order and active follows the selected task page after switching/closing',async t=>{
  const executor=new BrowserExecutor({onEvent:()=>()=>{}},null,new AbortController().signal);
  t.after(()=>executor.dispose());
  let targets=[{targetId:'A',title:'Alpha'},{targetId:'B',title:'Beta'}];
  executor.root=async(method,args)=>{
    if(method==='Target.getTargets')return{targetInfos:targets};
    if(method==='Target.attachToTarget')return{sessionId:args.targetId};
    if(method==='Target.activateTarget')return{}; // Logical selection, no native focus.
    if(method==='Target.closeTarget'){targets=targets.filter(tab=>tab.targetId!==args.targetId);return{};}
    throw new Error(method);
  };
  executor.command=async method=>method==='Target.getTargetInfo'?{targetInfo:{targetId:executor.targetId}}:{};
  executor.enable=async()=>{};executor.metadata=async()=>({});
  await executor.start('A');
  assert.deepEqual((await executor.tabs()).map(({index,active})=>({index,active})),[{index:0,active:true},{index:1,active:false}]);
  await executor.select(1);
  assert.deepEqual((await executor.tabs()).map(tab=>tab.active),[false,true]);
  await executor.tool('tab_close',{});
  assert.deepEqual(await executor.tabs(),[{targetId:'A',title:'Alpha',index:0,active:true}]);
});

test('task directory metadata includes its parent without inventing an absolute path',()=>{
  const workspace=new Workspace('one');
  workspace.external=true;workspace.root={name:'任务资料'};workspace.handle={name:'task-example'};
  const location=workspace.location();
  assert.equal(location.storage,'directory');assert.equal(location.name,'task-example');
  assert.equal(decodeURIComponent(location.path),'workspace:/任务资料/task-example/');
  assert.equal(decodeURIComponent(location.root_path),'workspace:/任务资料/');
  assert.equal(location.path_kind,'logical');assert.equal(location.absolute_path,null);
});

test('browser OS detection distinguishes macOS, Windows and Linux',()=>{
  assert.equal(browserPlatform('MacIntel'),'mac');assert.equal(browserPlatform('macOS'),'mac');
  assert.equal(browserPlatform('Win32'),'windows');assert.equal(browserPlatform('Windows'),'windows');
  assert.equal(browserPlatform('Linux x86_64'),'linux');assert.equal(browserPlatform(''),'unknown');
});
