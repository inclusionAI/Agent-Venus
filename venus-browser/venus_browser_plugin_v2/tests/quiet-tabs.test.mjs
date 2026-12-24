import test from 'node:test';
import assert from 'node:assert/strict';
import {QuietTabs, QUIET_TABS_CLEANUP} from '../src/quiet-tabs.js';

test('background popup binding is limited to owned main worlds and HTTP(S) URLs', async () => {
  const calls = [], opened = [];
  globalThis.chrome = {debugger: {async sendCommand(source, method, params) {
    calls.push({source, method, params});
    return method === 'Page.addScriptToEvaluateOnNewDocument' ? {identifier: 'script-1'} : {};
  }}};
  const quiet = new QuietTabs(async (...args) => opened.push(args));
  const source = {tabId: 7, sessionId: 'iframe'};
  await quiet.install(source);
  quiet.event(source, 'Runtime.executionContextCreated', {context: {id: 12, auxData: {isDefault: true}}});
  quiet.event(source, 'Runtime.executionContextCreated', {context: {id: 13, auxData: {isDefault: false}}});
  const binding = (source, payload, executionContextId = 12) => quiet.event(source, 'Runtime.bindingCalled', {
    name: '__venusOpenBackgroundTab', payload, executionContextId,
  });
  binding({tabId: 8}, 'https://example.test/foreign');
  binding(source, 'https://example.test/isolated', 13);
  binding(source, 'file:///etc/passwd');
  binding(source, 'javascript:alert(1)');
  binding(source, 'https://example.test/popup');
  assert.deepEqual(opened, [[7, 'https://example.test/popup']]);
  quiet.event(source, 'Runtime.executionContextDestroyed', {executionContextId: 12});
  binding(source, 'https://example.test/stale');
  assert.equal(opened.length, 1);
  quiet.event(source, 'Runtime.executionContextCreated', {context: {id: 14, auxData: {isDefault: true}}});
  await quiet.stop();
  assert.ok(calls.some(call => call.method === 'Runtime.evaluate' && call.params.contextId === 14 && call.params.expression === QUIET_TABS_CLEANUP));
  assert.ok(calls.some(call => call.method === 'Page.removeScriptToEvaluateOnNewDocument' && call.params.identifier === 'script-1'));
  assert.ok(calls.some(call => call.method === 'Runtime.removeBinding'));
  binding(source, 'https://example.test/after-stop', 14);
  assert.equal(opened.length, 1);
});

test('stop waits for an in-flight installation and removes its script', async () => {
  let finishInstall;
  const methods = [];
  globalThis.chrome = {debugger: {async sendCommand(source, method, params) {
    methods.push([method, params]);
    if (method === 'Page.addScriptToEvaluateOnNewDocument') return new Promise(resolve => { finishInstall = resolve; });
    return {};
  }}};
  const quiet = new QuietTabs(async () => {});
  const installing = quiet.install({tabId: 1});
  while (!finishInstall) await new Promise(resolve => setImmediate(resolve));
  const stopping = quiet.stop();
  finishInstall({identifier: 'pending-script'});
  await installing;
  await stopping;
  assert.ok(methods.some(([method, params]) => method === 'Page.removeScriptToEvaluateOnNewDocument' && params.identifier === 'pending-script'));
  assert.equal(quiet.sessions.size, 0);
});
