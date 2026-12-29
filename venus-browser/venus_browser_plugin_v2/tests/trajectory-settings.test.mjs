import test from 'node:test';
import assert from 'node:assert/strict';
import {loadSettings,saveSettings} from '../src/settings.js';

function mockSettingsStorage(t) {
  const local={},session={};
  const original=globalThis.chrome;
  globalThis.chrome={runtime:{getURL:path=>'https://fixture.test/'+path},storage:{}};
  for(const [name,values] of Object.entries({local,session}))globalThis.chrome.storage[name]={
    get:async keys=>Object.fromEntries(keys.filter(key=>key in values).map(key=>[key,values[key]])),
    set:async data=>Object.assign(values,data),remove:async key=>{delete values[key];},
  };
  t.after(()=>{if(original===undefined)delete globalThis.chrome;else globalThis.chrome=original;});
  t.mock.method(globalThis,'fetch',async()=>Response.json({}));
  return local;
}

test('context window defaults on for new and legacy settings and respects saved overrides',async t=>{
  const local=mockSettingsStorage(t);
  const settings={apiUrl:'https://fixture.test/v1',model:'fixture'};
  assert.equal((await loadSettings()).contextWindow,262144);
  local.contextWindow=null;
  assert.equal((await loadSettings()).contextWindow,262144);
  assert.equal((await saveSettings(settings)).contextWindow,262144);
  await saveSettings({...settings,contextWindow:''});
  assert.equal((await loadSettings()).contextWindow,null);
  await saveSettings({...settings,contextWindow:'200000'});
  assert.equal((await loadSettings()).contextWindow,200000);
});

test('max steps defaults to 200 and preserves previously saved values',async t=>{
  mockSettingsStorage(t);
  const settings={apiUrl:'https://fixture.test/v1',model:'fixture'};
  assert.equal((await loadSettings()).maxSteps,200);
  assert.equal((await saveSettings(settings)).maxSteps,200);
  await saveSettings({...settings,maxSteps:15});
  assert.equal((await loadSettings()).maxSteps,15);
});

test('temperature defaults to 1.0 and preserves saved overrides including zero',async t=>{
  mockSettingsStorage(t);
  const settings={apiUrl:'https://fixture.test/v1',model:'fixture'};
  assert.equal((await loadSettings()).temperature,1.0);
  assert.equal((await saveSettings(settings)).temperature,1.0);
  for(const temperature of [0.5,0]) {
    await saveSettings({...settings,temperature});
    assert.equal((await loadSettings()).temperature,temperature);
  }
});

test('output budget defaults to 16384 and respects a saved override',async t=>{
  mockSettingsStorage(t);
  const settings={apiUrl:'https://fixture.test/v1',model:'fixture'};
  assert.equal((await loadSettings()).contextOutputTokens,16384);
  assert.equal((await saveSettings(settings)).contextOutputTokens,16384);
  await saveSettings({...settings,contextOutputTokens:'8192'});
  assert.equal((await loadSettings()).contextOutputTokens,8192);
});

test('trajectory setting defaults off, persists on, and can be disabled again',async t=>{
  mockSettingsStorage(t);
  assert.equal((await loadSettings()).saveActionScreenshots,false);
  const settings={apiUrl:'https://fixture.test/v1',model:'fixture',apiKey:'',maxSteps:30,temperature:0,saveActionScreenshots:true};
  await saveSettings(settings);
  assert.equal((await loadSettings()).saveActionScreenshots,true);
  await saveSettings({...settings,saveActionScreenshots:false});
  assert.equal((await loadSettings()).saveActionScreenshots,false);
});

test('fresh install uses editable Agent Venus defaults and no implicit MCP endpoint', async t=>{
  mockSettingsStorage(t);
  const settings=await loadSettings();
  assert.equal(settings.apiUrl,'https://venusapi.alipay.com/router/agent-venus-35ba3b/v1/chat/completions');
  assert.equal(settings.apiKey,'EMPTY');
  assert.equal(settings.model,'Agent-Venus-35BA3B');
  assert.equal(settings.localMcpUrl,'');
  assert.equal((await saveSettings(settings)).localMcpUrl,'');
  assert.equal((await loadSettings()).localMcpUrl,'');
  const {LocalMcpClient}=await import('../src/local-mcp.js');
  await assert.rejects(new LocalMcpClient({localMcpToken:'fixture'}).connect(),/本地服务地址/);
});

test('custom model, remembered key and local address survive reopening and the address can be cleared',async t=>{
  mockSettingsStorage(t);
  const custom={apiUrl:'https://example.test/v1/chat/completions',apiKey:'custom-key',model:'custom-model',
    rememberKey:true,localMcpUrl:'ws://127.0.0.1:51345/mcp'};
  await saveSettings({...await loadSettings(),...custom});
  await chrome.storage.session.remove('apiKey');
  const loaded=await loadSettings();
  for(const [key,value] of Object.entries(custom))assert.equal(loaded[key],value);
  await saveSettings({...loaded,localMcpUrl:'  ',rememberKey:false});
  assert.equal((await loadSettings()).apiKey,custom.apiKey);
  await chrome.storage.session.remove('apiKey');
  assert.equal((await loadSettings()).apiKey,'');
  assert.equal((await loadSettings()).localMcpUrl,'');
  await assert.rejects(saveSettings({...loaded,localMcpUrl:'ws://example.com:12345/mcp'}),/本地服务地址/);
});
