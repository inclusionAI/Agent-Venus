import test from 'node:test';
import assert from 'node:assert/strict';
import { ExtensionCDP } from '../src/cdp-bridge.js';
function mockChrome() {
  const emitter=()=>({listeners:new Set(),addListener(fn){this.listeners.add(fn);},removeListener(fn){this.listeners.delete(fn);}});
  const calls=[];
  globalThis.chrome={
    debugger:{onEvent:emitter(),onDetach:emitter(),async attach(x){calls.push(['attach',x]);},async detach(x){calls.push(['detach',x]);},
      async sendCommand(source,method,params){calls.push([method,source,params]);if(method==='Target.getTargetInfo')return{targetInfo:{targetId:`T${source.tabId}`,type:'page',browserContextId:'private'}};if(method==='Page.getFrameTree')return{frameTree:{frame:{parentId:'T7'}}};return {}; }},
    tabs:{onCreated:emitter(),async get(id){return{id,windowId:1};},async sendMessage(){},async update(...args){calls.push(['tabs.update',...args]);},async remove(){},async create(options){calls.push(['tabs.create',options]);return{id:3};}},
  };
  return calls;
}
test('task tab isolation and OOPIF session routing',async()=>{
  const calls=mockChrome(),events=[];
  const bridge=new ExtensionCDP({emit:e=>events.push(e)});
  await bridge.start(7);
  await bridge.command({method:'Target.setAutoAttach',params:{autoAttach:true}});
  assert.equal(events[0].params.targetInfo.targetId,'T7');
  assert.equal(events[0].params.targetInfo.browserContextId,"venus-default-context");
  await assert.rejects(bridge.command({method:'Target.closeTarget',params:{targetId:'T8'}}),/not owned/);
  await bridge.forwardEvent({tabId:7},'Target.attachedToTarget',{sessionId:'child',targetInfo:{type:'iframe',targetId:'F1'}});
  assert.equal(events[1].method,'Page.frameAttached');
  assert.equal(events[1].params.parentFrameId,'T7');
  await bridge.command({sessionId:'child',method:'Runtime.evaluate',params:{expression:'1'}});
  assert.deepEqual(calls.at(-1)[1],{tabId:7,sessionId:'child'});
  await bridge.dispose();
  assert.equal(globalThis.chrome.debugger.onEvent.listeners.size,0);
  await assert.rejects(bridge.command({method:'Target.getTargets'}),/stopped/);
});
test('stop preserves user tabs and releases every owned attachment',async()=>{
  const calls=mockChrome();const bridge=new ExtensionCDP({emit(){}});
  await bridge.start(1);await bridge.attach(2);await bridge.stop();
  assert.deepEqual(calls.filter(x=>x[0]==='detach').map(x=>x[1].tabId).sort(),[1,2]);
  assert.equal(bridge.tabs.size,0);await bridge.dispose();
});
test('Chrome global cancellation stops all task routing once and never attaches another tab',async()=>{
  const calls=mockChrome(),events=[],bridge=new ExtensionCDP({emit:event=>events.push(event)});
  await bridge.start(1);await bridge.attach(2);
  bridge.aliases.set('alias',1);
  bridge.detached({tabId:99},'canceled_by_user');
  assert.equal(bridge.active,true); // An unrelated tab does not belong to this session.
  bridge.detached({tabId:1},'canceled_by_user');
  bridge.detached({tabId:2},'canceled_by_user');
  assert.equal(bridge.active,false);
  assert.equal(bridge.aliases.size,0);
  const errors=events.filter(event=>event.method==='Venus.bridgeError');
  assert.equal(errors.length,1);
  assert.match(errors[0].params.message,/任意窗口/);
  await assert.rejects(bridge.command({method:'Target.getTargets'}),/stopped/);
  await assert.rejects(bridge.attach(3),/stopped/);
  assert.deepEqual(calls.filter(([method])=>method==='attach').map(call=>call[1].tabId),[1,2]);
  await bridge.dispose();
});
test('closing one task tab preserves the session, closing the last ends it',async()=>{
  mockChrome();const events=[],bridge=new ExtensionCDP({emit:event=>events.push(event)});
  await bridge.start(1);await bridge.attach(2);
  bridge.detached({tabId:2},'target_closed');assert.equal(bridge.active,true);
  assert.ok(!events.some(event=>event.method==='Venus.bridgeError'));
  bridge.detached({tabId:1},'target_closed');assert.equal(bridge.active,false);
  assert.equal(events.filter(event=>event.method==='Venus.bridgeError').length,1);
  await bridge.dispose();
});
test('page activation selects the tab without forwarding native window focus commands',async()=>{
  const calls=mockChrome(),selected=[];
  const bridge=new ExtensionCDP({emit(){},onTab:async id=>selected.push(id)});
  await bridge.start(1);await bridge.attach(2);
  await bridge.command({sessionId:'venus-tab-1',method:'Page.bringToFront'});
  await bridge.command({method:'Target.activateTarget',params:{targetId:'T2'}});
  await bridge.command({sessionId:'venus-tab-2',method:'Target.activateTarget',params:{targetId:'T1'}});
  assert.deepEqual(selected,[1,2,1,2,1]);
  assert.ok(!calls.some(([method])=>['Page.bringToFront','Target.activateTarget'].includes(method)));
  assert.deepEqual(calls.filter(([method])=>method==='tabs.update'),[
    ['tabs.update',1,{active:true}],['tabs.update',2,{active:true}],['tabs.update',1,{active:true}],
  ]);
  await assert.rejects(bridge.command({method:'Target.activateTarget',params:{targetId:'foreign'}}),/not owned/);
  await assert.rejects(bridge.command({method:'Page.bringToFront',sessionId:'foreign'}),/Unknown/);
  await bridge.dispose();
});

test('new targets stay in the background even when requested through a page session',async()=>{
  for(const pageSession of [false,true]) {
    const calls=mockChrome(),bridge=new ExtensionCDP({emit(){}});
    await bridge.start(1);
    const target=await bridge.command({method:'Target.createTarget',params:{url:'https://example.test/'},...(pageSession?{sessionId:'venus-tab-1'}:{})});
    assert.equal(target.targetId,'T3');
    assert.deepEqual(calls.find(([method])=>method==='tabs.create')[1],{url:'https://example.test/',windowId:1,active:false});
    assert.ok(!calls.some(([method])=>method==='Target.createTarget'));
    await bridge.stop();
    assert.deepEqual(calls.filter(([method])=>method==='Emulation.setFocusEmulationEnabled').map(call=>[call[1].tabId,call[2].enabled]),[[1,true],[3,true],[1,false],[3,false]]);
    await bridge.dispose();
  }
});

test('OOPIF attachment is delivered once per relay and replayed once after reset',async()=>{
 mockChrome();const events=[],bridge=new ExtensionCDP({emit:e=>events.push(e)});
 await bridge.start(7);
 const params={sessionId:'child',targetInfo:{type:'iframe',targetId:'F1'}};
 await bridge.forwardEvent({tabId:7},'Target.attachedToTarget',params);
 await bridge.command({sessionId:'venus-tab-7',method:'Target.setAutoAttach',params:{autoAttach:true,flatten:true}});
 await bridge.command({sessionId:'child',method:'Target.setAutoAttach',params:{autoAttach:true,flatten:true}});
 assert.equal(events.filter(e=>e.method==='Target.attachedToTarget').length,1);
 bridge.forwardedChildren.clear();
 await bridge.command({sessionId:'venus-tab-7',method:'Target.setAutoAttach',params:{autoAttach:true,flatten:true}});
 assert.equal(events.filter(e=>e.method==='Target.attachedToTarget').length,2);
 await bridge.dispose();
});
test('native dialogs require an observed ID and cannot be dismissed by driver cleanup',async()=>{
 const calls=mockChrome(),bridge=new ExtensionCDP({emit(){}});await bridge.start(7);
 await bridge.forwardEvent({tabId:7},'Page.javascriptDialogOpening',{type:'prompt',message:'Name?',defaultPrompt:'default'});
 const dialog=[...bridge.dialogs.values()][0];
 await assert.rejects(bridge.command({sessionId:'venus-tab-7',method:'Page.handleJavaScriptDialog',params:{accept:false}}),/Use handle_dialog/);
 await assert.rejects(bridge.handleDialog({id:'d999',accept:true,prompt_text:null}),/Unknown/);
 await bridge.handleDialog({id:dialog.id,accept:true,prompt_text:null});
 assert.deepEqual(calls.at(-1),['Page.handleJavaScriptDialog',{tabId:7},{accept:true,promptText:'default'}]);
 assert.equal(bridge.dialogs.size,0);await bridge.dispose();
});
test('Playwright Fetch cleanup preserves extension response-stage downloads',async()=>{
 const calls=mockChrome(),bridge=new ExtensionCDP({emit(){}});await bridge.start(7);bridge.downloadCaptureActive=()=>true;
 await bridge.command({sessionId:'venus-tab-7',method:'Fetch.disable'});
 assert.deepEqual(calls.at(-1),['Fetch.enable',{tabId:7},{patterns:[{urlPattern:'*',requestStage:'Response'}]}]);
 await bridge.command({sessionId:'venus-tab-7',method:'Fetch.enable',params:{patterns:[{urlPattern:'https://example.test/*',requestStage:'Request'}]}});
 assert.equal(calls.at(-1)[2].patterns.length,2);await bridge.dispose();
});
