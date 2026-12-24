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
