import { identifyEditor, insertEditorText } from './editor-input.js';
import { pageDOM } from './page-dom.js';
import { Snapshotter } from './snapshot.js';
import { base64 } from './workspace.js';
const interruptsDrag=new Set(['click','double_click','triple_click','long_press','scroll','type','hotkey',
  'launch','tab_select','tab_close','press_back','upload','select_dropdown']);
function viewportPoint(p,meta) {
  if(!Array.isArray(p)||p.length!==2||p.some(v=>!Number.isFinite(v)||v<0||v>999))throw new Error('Expected normalized screenshot coordinates in [0, 999]');
  return p.map((v,i)=>{
    const dimension=i===0?meta.width:meta.height;
    return Math.min(Math.floor(v/999*dimension),dimension-1);
  });
}
export const delay=(ms,signal)=>new Promise((resolve,reject)=>{
  signal?.throwIfAborted();
  const abort=()=>{clearTimeout(t);reject(signal.reason);};
  const t=setTimeout(()=>{signal?.removeEventListener('abort',abort);resolve();},ms);
  signal?.addEventListener('abort',abort,{once:true});
});
export class BrowserExecutor {
  constructor(bridge,workspace,signal,local=null) {
    Object.assign(this,{bridge,workspace,signal,local});this.children=new Map();this.refs=new Map();this.pageContexts=new Map();this.frameOrder=new Map();this.frameSequence=0;this.snapshotter=new Snapshotter(this);
    this.abortDownloads=()=>{if(this.downloadsStarted)bridge.request('downloads_stop',{},10000).catch(()=>{});};
    signal.addEventListener('abort',this.abortDownloads,{once:true});
    this.abortDrag=()=>this.releaseDrag();
    signal.addEventListener('abort',this.abortDrag,{once:true});
    this.remove=bridge.onEvent((event,p)=>{
      if(event!=='cdp_event')return;
      if(this.heldDrag && this.heldDrag.sessionId===p.sessionId &&
        ((p.method==='Page.frameNavigated'&&!p.params.frame.parentId) ||
         (p.method==='Page.navigatedWithinDocument'&&p.params.frameId===this.heldDrag.targetId&&p.params.url!==this.heldDrag.url))) {
        this.releaseDrag();
      }
      const rootSession=[...this.children.values()].find(c=>c.sessionId===p.sessionId)?.rootSessionId||p.sessionId;
      if(p.method==='Page.frameAttached') {
        const key=`${rootSession}:${p.params.frameId}`;
        if(!this.frameOrder.has(key))this.frameOrder.set(key,++this.frameSequence);
      }
      if(p.method==='Page.frameDetached'&&p.params.reason!=='swap')this.frameOrder.delete(`${rootSession}:${p.params.frameId}`);
      if(p.method==='Runtime.executionContextCreated') {
        const context=p.params.context;
        if(context.auxData?.isDefault)this.pageContexts.set(`${p.sessionId}:${context.auxData.frameId}`,{sessionId:p.sessionId,...context});
      }
      if(p.method==='Runtime.executionContextsCleared'||p.method==='Runtime.executionContextDestroyed'||p.method==='Target.detachedFromTarget') {
        const session=p.method==='Target.detachedFromTarget'?p.params.sessionId:p.sessionId;
        for(const [key,context] of this.pageContexts)if(context.sessionId===session && (p.method!=='Runtime.executionContextDestroyed'||context.id===p.params.executionContextId))this.pageContexts.delete(key);
      }
      if(p.method==='Target.attachedToTarget' && p.params.targetInfo.type==='iframe') {
        const parent=[...this.children.values()].find(c=>c.sessionId===p.sessionId);
        this.children.set(p.params.targetInfo.targetId,{sessionId:p.params.sessionId,frameId:p.params.targetInfo.targetId,rootSessionId:parent?.rootSessionId||p.sessionId,parentFrameId:parent?.frameId});
        this.command('Target.setAutoAttach',{autoAttach:true,waitForDebuggerOnStart:false,flatten:true},p.params.sessionId).catch(()=>{});
      }
      if(p.method==='Target.detachedFromTarget')for(const [id,c] of this.children)if(c.sessionId===p.params.sessionId)this.children.delete(id);
    });
  }
  dispose(){
    this.remove();
    this.signal.removeEventListener('abort',this.abortDownloads);
    this.signal.removeEventListener('abort',this.abortDrag);
    return this.releaseDrag();
  }
  check(){this.signal.throwIfAborted();this.operationSignal?.throwIfAborted();}
  async command(method,params={},sessionId=this.sessionId) {
    this.check();
    try {return await this.bridge.request('harness_cdp',{message:{method,params,...(sessionId?{sessionId}:{})}},65000);}
    catch(error) {
      this.check();
      const detail=new Error(`${method}: ${error.message||String(error)}`,{cause:error});
      detail.name=error.name||'Error';throw detail;
    }
  }
  async root(method,params={}) {return this.command(method,params,null);}
  async start(targetId) {
    await this.releaseDrag();
    const result=await this.root('Target.attachToTarget',{targetId});this.sessionId=result.sessionId;this.targetId=targetId;
    await this.root('Target.activateTarget',{targetId});
    await this.enable();
    if(this.workspace && !this.downloadsStarted){await this.bridge.request('downloads_start',{conversationId:this.workspace.id});this.downloadsStarted=true;}
    return this.metadata();
  }
  async downloads(wait=true) {
    if(!this.downloadsStarted)return [];
    this.check();
    return new Promise((resolve,reject)=>{
      const abort=()=>reject(this.signal.reason);this.signal.addEventListener('abort',abort,{once:true});
      this.bridge.request('downloads_status',{wait},60000).then(records=>this.workspace?.importDownloads ? this.workspace.importDownloads(records) : records).then(resolve,reject).finally(()=>this.signal.removeEventListener('abort',abort));
    });
  }
  async enable() {
    await this.command('Page.enable');await this.command('DOM.enable');await this.command('Runtime.enable');
    await this.command('Target.setAutoAttach',{autoAttach:true,waitForDebuggerOnStart:false,flatten:true});
  }
  async location() {const {frameTree}=await this.command('Page.getFrameTree');return {sessionId:this.sessionId,frameId:frameTree.frame.id};}
  async evaluate(expression,location,byValue=true) {
    this.check();location ||= await this.location();
    const {executionContextId}=await this.command('Page.createIsolatedWorld',{frameId:location.frameId,worldName:'venus-js-harness'},location.sessionId);
    const r=await this.command('Runtime.evaluate',{expression,contextId:executionContextId,returnByValue:byValue,awaitPromise:true,userGesture:true,timeout:10000},location.sessionId);
    if(r.exceptionDetails)throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return byValue?r.result.value:r.result;
  }
  // Playwright frame.evaluate runs in the page world. Snapshot collection must
  // use that same world to see React's own properties on DOM elements.
  async evaluateInPage(expression,location,timeout=3000) {
    this.check();location ||= await this.location();
    const key=`${location.sessionId}:${location.frameId}`;
    if(!this.pageContexts.has(key)){
      // A previous Playwright client may have already enabled the Runtime
      // domain. Resubscribe to receive the current default worlds for this tab.
      await this.command('Runtime.disable',{},location.sessionId);
      await this.command('Runtime.enable',{},location.sessionId);
    }
    const context=this.pageContexts.get(key);
    if(!context)throw new Error('Cannot find default execution context for snapshot frame');
    const result=await this.command('Runtime.evaluate',{expression,
      ...(context.uniqueId?{uniqueContextId:context.uniqueId}:{contextId:context.id}),
      returnByValue:true,awaitPromise:true,timeout:Math.max(1,timeout)},location.sessionId);
    if(result.exceptionDetails)throw new Error(result.exceptionDetails.exception?.description||result.exceptionDetails.text);
    return result.result.value;
  }
  dom(request,location,byValue=true){return this.evaluate(`(${pageDOM.toString()})(${JSON.stringify(request)})`,location,byValue);}
  metadata(){return this.dom({op:'metadata'});}
  async frameLocation(frames=[]) {
    let location=await this.location();
    for(const chain of frames) {
      const owner=location;const obj=await this.dom({op:'element',chain},owner,false);
      try {
        const {node}=await this.command('DOM.describeNode',{objectId:obj.objectId,depth:1},location.sessionId);
        const id=node.contentDocument?.frameId || node.frameId;
        if(!id)throw new Error('Locator is not an iframe');
        location=this.children.get(id) || {sessionId:location.sessionId,frameId:id};
      } finally {if(obj.objectId)await this.command('Runtime.releaseObject',{objectId:obj.objectId},owner.sessionId).catch(()=>{});}
    }
    return location;
  }
  async poll(fn,timeout=10000) {
    const end=Date.now()+Math.min(30000,Math.max(1,timeout));let last;
    do {this.check();try{return await fn();}catch(e){last=e;if(!/RETRY:|Cannot find context|Execution context was destroyed|Cannot find default execution context/.test(e.message))throw e;}
      await delay(100,this.operationSignal||this.signal);
    }while(Date.now()<end);
    throw last;
  }
  releaseDrag(reportError=false) {
    const held=this.heldDrag;
    if(!held)return this.dragCleanup;
    this.heldDrag=null;
    const {x,y,sessionId}=held;
    const method='Input.dispatchMouseEvent',params={type:'mouseReleased',x,y,button:'left',buttons:0,clickCount:1};
    // The task may already be cancelled. Only the final button-up can bypass check().
    const release=this.signal.aborted
      ? this.bridge.request('harness_cdp',{message:{method,params,sessionId}},1500)
      : this.command(method,params,sessionId);
    this.dragCleanup=release.catch(()=>{});
    return reportError?release:this.dragCleanup;
  }
  async drag({start,end,phase='end'}) {
    try {
      if(phase!=='dragging'&&phase!=='end')throw new Error("Drag phase must be 'dragging' or 'end'");
      const previous=this.heldDrag;
      const meta=await this.metadata();
      if(previous && (previous!==this.heldDrag || previous.sessionId!==this.sessionId ||
        previous.targetId!==this.targetId || previous.url!==meta.url))throw new Error('Drag page changed. Capture a fresh screenshot.');
      const [x,y]=viewportPoint(start,meta),[ex,ey]=viewportPoint(end,meta);
      const held=previous||{sessionId:this.sessionId,targetId:this.targetId,url:meta.url,x,y};
      const send=params=>this.command('Input.dispatchMouseEvent',params,held.sessionId);
      await send({type:'mouseMoved',x,y,button:previous?'left':'none',buttons:previous?1:0});
      if(!previous) {
        this.heldDrag=held;
        await send({type:'mousePressed',x,y,button:'left',buttons:1,clickCount:1});
      }
      for(let i=1;i<=10;i++) {
        if(this.heldDrag!==held)throw new Error('Drag interrupted by page navigation.');
        held.x=x+Math.floor((ex-x)*i/10);
        held.y=y+Math.floor((ey-y)*i/10);
        await send({type:'mouseMoved',x:held.x,y:held.y,button:'left',buttons:1});
        await delay(20,this.signal);
      }
      if(this.heldDrag!==held)throw new Error('Drag interrupted by page navigation.');
      if(phase==='end') {
        await this.releaseDrag(true);
        await delay(500,this.signal);
      }
      return {metadata:{executor_info:{start:[x,y],end:[ex,ey],phase}}};
    } catch(error) {
      await this.releaseDrag();
      throw error;
    }
  }
  async click(x,y,count=1,hold=0,session=this.sessionId) {
    if(!Number.isFinite(x)||!Number.isFinite(y))throw new Error('Invalid pointer coordinates');
    await this.command('Input.dispatchMouseEvent',{type:'mouseMoved',x,y},session);
    for(let i=1;i<=count;i++) {
      await this.command('Input.dispatchMouseEvent',{type:'mousePressed',x,y,button:'left',clickCount:i},session);
      try{if(hold)await delay(Math.min(hold,10000),this.operationSignal||this.signal);}
      finally{await this.command('Input.dispatchMouseEvent',{type:'mouseReleased',x,y,button:'left',clickCount:i},session);}
    }
  }
  async key(chord,session=this.sessionId) {
    if(typeof chord!=='string')throw new Error('Expected key string');
    const parts=chord.split('+'),last=parts.pop(),aliases={enter:'Enter',return:'Enter',tab:'Tab',escape:'Escape',esc:'Escape',backspace:'Backspace',delete:'Delete',space:' ',arrowdown:'ArrowDown',arrowup:'ArrowUp',arrowleft:'ArrowLeft',arrowright:'ArrowRight',home:'Home',end:'End',pageup:'PageUp',pagedown:'PageDown'};
    const key=aliases[last.toLowerCase()]||last;
    const modifiers=parts.reduce((n,k)=>n|({alt:1,control:2,ctrl:2,meta:4,cmd:4,command:4,shift:8,controlormeta:/Mac/.test(navigator.platform)?4:2}[k.toLowerCase()]||0),0);
    const codes={Enter:13,Tab:9,Escape:27,Backspace:8,Delete:46,' ':32,ArrowLeft:37,ArrowUp:38,ArrowRight:39,ArrowDown:40,Home:36,End:35,PageUp:33,PageDown:34};
    const windowsVirtualKeyCode=codes[key] || (key.length===1?key.toUpperCase().charCodeAt(0):0);
    const text=!modifiers && key.length===1?key:!modifiers&&key==='Enter'?'\r':undefined;
    const params={key,modifiers,windowsVirtualKeyCode,...(text?{text,unmodifiedText:text}:{})};
    const commands=(modifiers&6)&&key.toLowerCase()==='a'?['selectAll']:undefined;
    await this.command('Input.dispatchKeyEvent',{type:'keyDown',...params,...(commands?{commands}:{})},session);
    await this.command('Input.dispatchKeyEvent',{type:'keyUp',key,modifiers,windowsVirtualKeyCode},session);
  }
  async files(paths) {
    await this.downloads();
    if(typeof paths==='string')paths=[paths];
    if(!Array.isArray(paths))throw new Error('Expected workspace paths');
    return Promise.all(paths.map(async path=>{const f=await this.workspace.read(path);return {name:f.name,type:f.type,data:base64(new Uint8Array(await f.arrayBuffer()))};}));
  }
  async locator(message) {
    const {method,args=[],chain=[],frames=[]}=message;
    const allowed=['click','dblclick','fill','press','check','uncheck','selectOption','hover','focus','scrollIntoViewIfNeeded','setInputFiles','innerText','textContent','inputValue','getAttribute','count','allTextContents','isVisible','isEnabled','isChecked','waitFor'];
    if(!allowed.includes(method))throw new Error(`Unsupported locator method ${method}`);
    let location=await this.frameLocation(frames);
    if(method==='setInputFiles')return this.dom({op:method,chain,args:[await this.files(args[0])]},location);
    if(method==='waitFor')return this.poll(async()=>{
      location=await this.frameLocation(frames);
      const result=await this.dom({op:method,chain,args},location);if(!result)throw new Error('RETRY: Wait condition not met');return true;
    },args[0]?.timeout);
    const result=await this.poll(async()=>{
      location=await this.frameLocation(frames);
      return this.dom({op:['click','dblclick','check','uncheck','hover'].includes(method)?'point':method==='press'?'focus':method,chain,args},location);
    },(method==='fill'?args[1]:args[0])?.timeout);
    if(method==='fill') {
      if(typeof args[0]!=='string')throw new Error('fill expects a string');
      await this.key('ControlOrMeta+a',location.sessionId);
      if(args[0]==='')await this.key('Backspace',location.sessionId);
      else await this.command('Input.insertText',{text:args[0]},location.sessionId);
      return true;
    }
    if(method==='press'){await this.key(args[0],location.sessionId);return true;}
    if(method==='hover'){await this.command('Input.dispatchMouseEvent',{type:'mouseMoved',x:result.x,y:result.y},location.sessionId);return true;}
    if(['click','dblclick','check','uncheck'].includes(method)) {
      if((method==='check'&&result.checked)||(method==='uncheck'&&!result.checked))return true;
      // Input coordinates in a same-process child frame need its owner offset.
      let x=result.x,y=result.y;
      if(frames.length && location.sessionId===this.sessionId) {
        for(let i=0;i<frames.length;i++) {
          const parent=await this.frameLocation(frames.slice(0,i));
          const point=await this.dom({op:'frameOffset',chain:frames[i]},parent);
          x+=point.left??0;y+=point.top??0;
        }
      }
      await this.click(x,y,method==='dblclick'?2:1,0,location.sessionId);
      if(method==='check'||method==='uncheck') {
        const checked=await this.dom({op:'isChecked',chain},location);if(checked!==(method==='check'))throw new Error('Checkbox did not reach the requested state');
      }
      return true;
    }
    return result;
  }
  async rpc(message,signal) {
    // Each call retains its own cancellation scope even if its worker exits
    // while an asynchronous CDP/file request is still settling.
    const scope=Object.create(this);scope.operationSignal=signal||this.signal;
    return scope.executeRpc(message);
  }
  async executeRpc(message) {
    const signal=this.operationSignal;this.check();
    const {scope,method,args=[]}=message;
    if(scope==='workspace'&&method==='readUpload')return (await this.files(args[0]))[0];
    if(scope==='workspace'){await this.downloads();return this.workspace.rpc(method,args,signal||this.signal);}
    if(scope==='locator')return this.locator(message);
    if(scope==='keyboard') {
      if(method==='press')return this.key(args[0]);
      if(['type','insertText'].includes(method) && typeof args[0]==='string')return this.command('Input.insertText',{text:args[0]});
    }
    if(scope==='mouse') {
      if(method==='click')return this.click(args[0],args[1]);
      if(method==='wheel')return this.command('Input.dispatchMouseEvent',{type:'mouseWheel',x:1,y:1,deltaX:args[0],deltaY:args[1]});
    }
    if(scope==='page') {
      if(method==='url'||method==='title')return (await this.metadata())[method];
      if(method==='waitForTimeout')return delay(Math.min(10000,Math.max(0,Number(args[0])||0)),signal||this.signal);
      if(method==='waitForSelector')return this.locator({method:'waitFor',chain:[{kind:'locator',value:args[0]}],args:[args[1]||{}]});
      if(method==='goto') {
        const url=new URL(args[0]);if(!['http:','https:'].includes(url.protocol))throw new Error('HTTP(S) navigation only');
        const r=await this.command('Page.navigate',{url:url.href});if(r.errorText)throw new Error(r.errorText);
        await delay(150,signal||this.signal);return this.poll(()=>this.metadata());
      }
      if(method==='reload'){await this.command('Page.reload');await delay(150,signal||this.signal);return this.poll(()=>this.metadata());}
      if(method==='goBack') {
        const {entries,currentIndex}=await this.command('Page.getNavigationHistory');if(currentIndex<1)return null;
        await this.command('Page.navigateToHistoryEntry',{entryId:entries[currentIndex-1].id});await delay(150,signal||this.signal);return this.poll(()=>this.metadata());
      }
    }
    throw new Error(`Unsupported API ${scope}.${method}`);
  }
  runCode(args) {return this.local.tool('browser_code',typeof args==='string'?{code:args}:args,this.workspace.id,this.targetId);}
  async tabs() {
    const {targetInfos}=await this.root('Target.getTargets');
    return targetInfos.map((tab,index)=>({...tab,index,active:tab.targetId===this.targetId}));
  }
  async select(index) {
    await this.releaseDrag();
    const tabs=await this.tabs(),tab=tabs[index];if(!tab)throw new Error('Unknown task tab index');
    this.sessionId=(await this.root('Target.attachToTarget',{targetId:tab.targetId})).sessionId;this.targetId=tab.targetId;
    await this.root('Target.activateTarget',{targetId:tab.targetId});await this.enable();return this.metadata();
  }
  async pendingDialogs() {
    const rows=await this.bridge.request('dialog_status');
    if(!rows.length)return null;
    const text='### Pending browser dialogs\n'+JSON.stringify(rows,null,2)
      +'\nUse handle_dialog(id, accept, prompt_text) before further page actions.'
      +'\nDOM capture is deferred while a native dialog blocks page execution.';
    return {text,metadata:{pending_dialogs:rows}};
  }
  async observation(name,args={}) {
    this.operationSignal=null;
    const pending=await this.pendingDialogs();
    if(pending)return {page_id:this.targetId,...pending};
    const metadata=await this.poll(()=>this.metadata());
    if(name==='screenshot') {
      const {data}=await this.command('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});
      return {...metadata,image:`data:image/png;base64,${data}`};
    }
    return this.snapshotter.observation(name,args);
  }

  async tool(name,args) {
    this.operationSignal=null;this.check();
    if(this.heldDrag && interruptsDrag.has(name))await this.releaseDrag(true);
    if(name==='drag')return this.drag(args);
    if(['snapshot','find_pattern','screenshot'].includes(name))return this.observation(name,args);
    if(name==='handle_dialog'){
      await this.bridge.request('harness_dialog',{args});
      return {products:[{type:'text',text:`Dialog ${args.id} ${args.accept?'accepted':'dismissed'}.`}]};
    }
    if(name==='browser_code'){if((await this.bridge.request('dialog_status')).length)throw new Error('Handle the pending native dialog first');return this.runCode(args);}
    if(name==='command')return this.workspace.attachProductImages(await this.local.tool('command',args,this.workspace.id));
    if(name==='launch') {
      const {targetId}=await this.root('Target.createTarget',{url:args.url});return this.start(targetId);
    }
    if(name==='tab_select')return this.select(args.index);
    if(name==='tab_close') {
      // Resolve target from this page's native Target.getTargetInfo.
      const {targetInfo}=await this.command('Target.getTargetInfo');
      await this.root('Target.closeTarget',{targetId:targetInfo.targetId});return this.select(0);
    }
    if(name==='review_file')return this.workspace.review(args.file_name,args,this.largeReadTokens);
    if(name==='save_as_pdf') {
      const {data}=await this.command('Page.printToPDF',{printBackground:true});
      const saved=await this.workspace.write(args.filename,Uint8Array.from(atob(data),c=>c.charCodeAt(0)));
      const root=this.workspace.location().path;
      const absolute=root.includes('\\')?root+'\\'+saved.path.replaceAll('/','\\'):root+'/'+saved.path;
      return {products:[{type:'file',path:saved.path}],artifactPaths:[absolute]};
    }
    if(name==='press_back')return this.rpc({scope:'page',method:'goBack'});
    if(name==='wait')return delay(1000,this.signal);
    if(name==='type') {
      if(/[\r\n]/.test(args.content)) {
        const kind=await this.evaluate(`(${identifyEditor})()?.kind`);
        if(kind) {
          await this.evaluateInPage(`(${insertEditorText})(${identifyEditor},${JSON.stringify(kind)},${JSON.stringify(args.content)})`);
          return {};
        }
      }
      return this.command('Input.insertText',{text:args.content});
    }
    if(name==='hotkey') {for(let i=0;i<Math.min(args.repeat||1,50);i++)await this.key(args.keys.join('+'));return true;}
    if(name==='select_dropdown') {
      return this.snapshotter.select(args.ref,args.val);
    }
    const meta=await this.metadata();
    const point=p=>viewportPoint(p,meta);
    if(name==='upload'){
      await this.dom({op:'setInputFiles',point:point(args.point),args:[await this.files(args.filenames)]});
      return {products:[{type:'text',text:`Uploaded ${args.filenames.length} file(s).`}]};
    }
    if(['click','double_click','triple_click','long_press'].includes(name))return this.click(...point(args.point),name==='double_click'?2:name==='triple_click'?3:1,name==='long_press'?(args.duration||1)*1000:0);
    if(name==='scroll') {
      const [x,y]=args.point?point(args.point):[Math.floor(meta.width/2),Math.floor(meta.height/2)];
      const pixels=args.pixels??Math.floor(meta.height*2/3);
      const deltaX=args.direction==='left'?-pixels:args.direction==='right'?pixels:0;
      const deltaY=args.direction==='up'?-pixels:args.direction==='down'?pixels:0;
      for(let i=0;i<(args.repeat??1);i++){
        if(i)await delay(80,this.signal);
        await this.command('Input.dispatchMouseEvent',{type:'mouseWheel',x,y,deltaX,deltaY});
      }
      return;
    }
    throw new Error(`Unknown tool ${name}`);
  }
}
