import test from 'node:test';
import assert from 'node:assert/strict';
import {BrowserExecutor} from '../src/browser-executor.js';
for(const method of ['Page.captureScreenshot','Page.createIsolatedWorld'])test(`CDP failure identifies ${method} and preserves original reason`,async t=>{
  const original=new DOMException('The request is not allowed by the user agent or the platform in the current context.','NotAllowedError');
  const executor=new BrowserExecutor({onEvent:()=>()=>{},request:async()=>{throw original;}},null,new AbortController().signal);
  t.after(()=>executor.dispose());
  await assert.rejects(executor.command(method),e=>e.name==='NotAllowedError'&&e.message===`${method}: ${original.message}`&&e.cause===original);
});
test('CDP errors do not mask an explicit task cancellation',async t=>{
  const controller=new AbortController(),reason=new Error('User stopped');
  const executor=new BrowserExecutor({onEvent:()=>()=>{},request:async()=>{controller.abort(reason);throw new Error('connection closed');}},null,controller.signal);
  t.after(()=>executor.dispose());await assert.rejects(executor.command('Page.captureScreenshot'),e=>e===reason);
});
