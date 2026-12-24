import test from 'node:test';
import assert from 'node:assert/strict';
import {ensureWorkspacePermission,workspaceInfo} from '../src/workspace.js';
import {store} from '../src/storage.js';

function fixture(t,{permission='prompt',result='granted',active=true}={}) {
  let requests=0;
  const root={name:'My workspace',queryPermission:async()=>permission,
    requestPermission:async options=>{assert.deepEqual(options,{mode:'readwrite'});requests++;permission=result;return result;}};
  t.mock.method(store,'get',async(key,table)=>{assert.equal(key,'workspace');assert.equal(table,'handles');return root;});
  const original=Object.getOwnPropertyDescriptor(globalThis,'navigator');
  Object.defineProperty(globalThis,'navigator',{configurable:true,value:{userActivation:{isActive:active}}});
  t.after(()=>{if(original)Object.defineProperty(globalThis,'navigator',original);else delete globalThis.navigator;});
  return {root,requests:()=>requests};
}
test('saved root renews access on a panel user gesture without reopening the picker',async t=>{
  const f=fixture(t);
  await ensureWorkspacePermission({interactive:true});
  assert.equal(f.requests(),1);
  await ensureWorkspacePermission({interactive:true});
  assert.equal(f.requests(),1);
});
test('authorized directory needs no permission prompt',async t=>{
  const f=fixture(t,{permission:'granted'});
  await ensureWorkspacePermission({interactive:true});assert.equal(f.requests(),0);
});
test('settings retain the selected root while access is pending, without creating task folders',async t=>{
  fixture(t);
  assert.deepEqual(await workspaceInfo('new-task'),{name:'My workspace',path:'My workspace',external:true,permission:'prompt'});
});
test('page-assistant/background requests do not prompt without a panel gesture',async t=>{
  const f=fixture(t);
  await assert.rejects(ensureWorkspacePermission(),/授权目录/);
  assert.equal(f.requests(),0);
});
test('expired user activation requires an explicit authorization click',async t=>{
  const f=fixture(t,{active:false});
  await assert.rejects(ensureWorkspacePermission({interactive:true}),/无需重新选择/);
  assert.equal(f.requests(),0);
});
test('denied access stops startup and preserves the saved directory',async t=>{
  const f=fixture(t,{result:'denied'});
  await assert.rejects(ensureWorkspacePermission({interactive:true}),{name:'WorkspacePermissionError'});
  assert.equal(f.requests(),1);
  assert.equal((await workspaceInfo('task')).path,'My workspace');
});
test('private workspace needs no external directory permission',async t=>{
  t.mock.method(store,'get',async()=>undefined);
  await ensureWorkspacePermission({interactive:true});
  assert.equal((await workspaceInfo('task')).permission,'granted');
});
