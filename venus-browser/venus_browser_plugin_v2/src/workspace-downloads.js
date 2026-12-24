import { Workspace } from './workspace.js';
import { captureDownloads, captureDetachedAnchors } from './download-capture.js';
const world='venus-workspace-downloads';
const binding='__venusDownloadSignal',key='__venusWorkspaceDownloads',eventName='venus-workspace-download';
const sourceKey=source=>`${source.tabId}:${source.sessionId||''}`;
const command=(source,method,params={})=>chrome.debugger.sendCommand(source,method,params);
const decode=data=>Uint8Array.from(atob(data),c=>c.charCodeAt(0));
export function downloadFilename(disposition='',url='',hint='') {
  const encoded=disposition.match(/filename\*\s*=\s*UTF-8''([^;]+)/i);
  const plain=disposition.match(/filename\s*=\s*(?:"((?:\\.|[^"\\])*)"|([^;]+))/i);
  let name=hint;
  if(encoded)try{name=decodeURIComponent(encoded[1].trim());}catch{}
  if(!encoded&&plain)name=(plain[1]??plain[2]).replace(/\\(.)/g,'$1').trim();
  if(!name)try{name=decodeURIComponent(new URL(url).pathname.split('/').at(-1));}catch{}
  // Browser suggested names are untrusted; flatten paths and reserve plan.json.
  name=String(name||'download').split(/[\\/]/).at(-1).replace(/[\x00-\x1f\x7f<>:"|?*]/g,'_').replace(/[. ]+$/g,'').trim();
  const encoder=new TextEncoder();let bytes=0;name=[...name].filter(char=>(bytes+=encoder.encode(char).length)<=180).join('')||'download';
  if(name.toLowerCase()==='plan.json')name='download-plan.json';
  if(/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(name))name=`download-${name}`;
  return name;
}
export class WorkspaceDownloads {
  constructor(cdp){this.cdp=cdp;this.sources=new Map();this.pending=new Set();this.records=[];this.hints=new Map();this.intents=new Set();}
  async start(conversationId) {
    if(this.active) {if(this.conversationId!==conversationId)throw new Error('Download workspace cannot change during a task');return;}
    this.workspace=await new Workspace(conversationId,true).init();this.conversationId=conversationId;
    this.controller=new AbortController();this.active=true;this.records=[];
    this.listener=(source,method,params)=>{
      if(!this.cdp.tabs.has(source.tabId))return;
      if(!this.active){
        if(method==='Fetch.requestPaused'&&this.sources.has(sourceKey(source)))command(source,'Fetch.failRequest',{requestId:params.requestId,errorReason:'Aborted'}).catch(()=>{});
        return;
      }
      if(method==='Target.attachedToTarget'&&params.targetInfo.type==='iframe')this.attach({tabId:source.tabId,sessionId:params.sessionId}).catch(error=>this.failure(error));
      if(method==='Fetch.requestPaused'&&this.sources.has(sourceKey(source)))this.response(source,params).catch(error=>this.failure(error));
      if(method==='Runtime.executionContextCreated'&&params.context.name===world)this.sources.get(sourceKey(source))?.contexts.add(params.context.id);
      if(method==='Runtime.bindingCalled'&&params.name===binding){this.sources.get(sourceKey(source))?.contexts.add(params.executionContextId);this.bound(source,params);}
    };
    chrome.debugger.onEvent.addListener(this.listener);
    try {
      for(const {tabId} of this.cdp.tabs.values())await this.attach({tabId});
      for(const [sessionId,{tabId}] of this.cdp.children)if(this.cdp.childEvents.get(sessionId)?.[2]?.targetInfo.type==='iframe')await this.attach({tabId,sessionId});
    }catch(error){await this.stop();throw error;}
  }
  async attach(source) {
    if(!this.active)return;
    const id=sourceKey(source);if(this.sources.has(id))return this.sources.get(id).ready;
    const entry={source,scripts:[],contexts:new Set()};this.sources.set(id,entry);
    entry.ready=(async()=>{
      await command(source,'Runtime.addBinding',{name:binding,executionContextName:world});
      for(const [fn,args,worldName] of [[captureDownloads,[binding,eventName,key],world],[captureDetachedAnchors,[eventName,key],undefined]]) {
        const {identifier}=await command(source,'Page.addScriptToEvaluateOnNewDocument',{source:`(${fn.toString()})(...${JSON.stringify(args)})`,...(worldName?{worldName}:{}),runImmediately:true});
        entry.scripts.push(identifier);
      }
      // Response-stage interception preserves cookies, POST bodies and single-use URLs.
      // Never enable at browser scope; unrelated user tabs retain native downloads.
      await command(source,'Fetch.enable',{patterns:[{urlPattern:'*',requestStage:'Response'}]});
    })();
    return entry.ready;
  }
  failure(error){this.records.push({id:crypto.randomUUID(),status:'failed',error:error.message});this.records=this.records.slice(-50);}
  remember(source,url,filename) {
    const record={id:crypto.randomUUID(),filename:downloadFilename('',url,filename),status:'pending'};
    const hint={filename,at:Date.now(),record};
    const pending=new Promise(resolve=>{hint.resolve=()=>{clearTimeout(hint.timer);this.intents.delete(hint);this.pending.delete(pending);resolve();};});
    hint.timer=setTimeout(()=>{Object.assign(record,{status:'failed',error:'Download did not return a file response within 45 seconds'});hint.resolve();},45000);
    this.intents.add(hint);this.pending.add(pending);this.records.push(record);this.records=this.records.slice(-50);
    this.hints.set(`${source.tabId}:${url}`,hint);
    if(this.hints.size>200)this.hints.delete(this.hints.keys().next().value);
  }
  bound(source,params) {
    let value;try{value=JSON.parse(params.payload);}catch{return;}
    if(value.kind==='hint'&&typeof value.url==='string'&&/^https?:/i.test(value.url))this.remember(source,value.url,String(value.filename||''));
    if(value.kind==='local'&&typeof value.id==='string'&&/^[a-f0-9-]{36}$/.test(value.id)) {
      const expression=method=>`globalThis[${JSON.stringify(key)}]?.${method}(${JSON.stringify(value.id)})`;
      const evaluate=async method=>{
        const r=await command(source,'Runtime.evaluate',{expression:expression(method),contextId:params.executionContextId,returnByValue:true,awaitPromise:true});
        if(r.exceptionDetails)throw new Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);
        if(!r.result.value)throw new Error('Download page was closed or navigated away');return r.result.value;
      };
      this.save(downloadFilename('', '', value.filename),async function*(signal){
        while(true){signal.throwIfAborted();const chunk=await evaluate('read');if(chunk.data)yield decode(chunk.data);if(chunk.eof)break;}
      },()=>command(source,'Runtime.evaluate',{expression:expression('release'),contextId:params.executionContextId}).catch(()=>{}));
    }
  }
  async response(source,p) {
    const headers=p.responseHeaders||[],header=name=>headers.find(h=>h.name.toLowerCase()===name)?.value||'';
    const hintKey=`${source.tabId}:${p.request.url}`,hint=this.hints.get(hintKey);
    const observed=hint&&Date.now()-hint.at<45000;
    const document=['Document','Other'].includes(p.resourceType);
    const attachment=/^attachment(?:\s*;|\s*$)/i.test(header('content-disposition'));
    const binary=/^(application\/(octet-stream|zip|x-7z-compressed)|binary\/)/i.test(header('content-type'));
    const match=document&&(observed||attachment||binary);
    if(match&&p.responseStatusCode>=300&&p.responseStatusCode<400&&header('location')) {
      if(hint){this.hints.delete(hintKey);this.hints.set(`${source.tabId}:${new URL(header('location'),p.request.url).href}`,hint);}
    }
    if(!match || !p.responseStatusCode || (p.responseStatusCode>=300&&p.responseStatusCode<400)) {
      await command(source,'Fetch.continueRequest',{requestId:p.requestId}).catch(()=>{});return;
    }
    this.hints.delete(hintKey);
    const filename=downloadFilename(header('content-disposition'),p.request.url,hint?.filename);
    let stream;
    // Register synchronously before awaiting CDP, so workspace reads can wait for it.
    this.save(filename,async function*(signal){
      if(p.responseStatusCode<200||p.responseStatusCode>=300)throw new Error(`Download HTTP ${p.responseStatusCode}`);
      if(Number(header('content-length'))>20*1024*1024)throw new Error('Download exceeds 20 MB');
      ({stream}=await command(source,'Fetch.takeResponseBodyAsStream',{requestId:p.requestId}));
      while(true){
        signal.throwIfAborted();const part=await command(source,'IO.read',{handle:stream,size:65536});
        if(part.data)yield part.base64Encoded?decode(part.data):new TextEncoder().encode(part.data);
        if(part.eof)break;
      }
    },async aborted=>{
      if(aborted)await command(source,'Fetch.failRequest',{requestId:p.requestId,errorReason:'Aborted'}).catch(()=>{});
      // An empty 204 prevents Chrome from writing a second copy in Downloads.
      if(!aborted)await command(source,'Fetch.fulfillRequest',{requestId:p.requestId,responseCode:204,responseHeaders:[],body:''}).catch(async()=>{
        await command(source,'Fetch.failRequest',{requestId:p.requestId,errorReason:'Aborted'}).catch(()=>{});
      });
      if(stream)await command(source,'IO.close',{handle:stream}).catch(()=>{});
    },hint?.record);
    hint?.resolve();
  }
  save(filename,chunks,cleanup,existingRecord) {
    const record=existingRecord||{id:crypto.randomUUID(),filename,status:'pending'};record.filename=filename;
    if(!existingRecord)this.records.push(record);this.records=this.records.slice(-50);
    const signal=AbortSignal.any([this.controller.signal,AbortSignal.timeout(45000)]);
    const work=(async()=>{
      try {const result=await this.workspace.saveDownload(filename,chunks(signal),signal);Object.assign(record,{...result,status:'completed'});}
      catch(error){Object.assign(record,{status:'failed',error:error.message});}
      finally{await cleanup(signal.aborted);}
    })();
    this.pending.add(work);work.finally(()=>this.pending.delete(work));
  }
  async status(wait=false) {
    if(wait)while(this.pending.size)await Promise.all([...this.pending]);
    return this.records.map(r=>({...r}));
  }
  stop() {
    if(this.stopping)return this.stopping;
    this.stopping=this.stopActive().finally(()=>{this.stopping=null;});return this.stopping;
  }
  async stopActive() {
    if(!this.active)return;
    this.active=false;this.controller.abort(new Error('Download interrupted: task stopped'));
    for(const hint of [...this.intents]){Object.assign(hint.record,{status:'failed',error:'Download interrupted: task stopped'});hint.resolve();}
    // A navigation may be waiting for headers, before a download record exists.
    // Keep handling paused requests until Fetch is disabled, and stop navigation
    // before evaluating cleanup scripts in the old document.
    await Promise.allSettled([...this.sources.values()].map(({source})=>command(source,'Page.stopLoading')));
    // Abort each original transfer before disabling Fetch (disable resumes paused requests).
    await Promise.allSettled([...this.pending]);
    await Promise.allSettled([...this.sources.values()].map(async entry=>{
      await entry.ready.catch(()=>{});
      const {source}=entry;
      await command(source,'Fetch.disable').catch(()=>{});
      for(const contextId of entry.contexts)await command(source,'Runtime.evaluate',{expression:`globalThis[${JSON.stringify(key)}]?.stop()`,contextId}).catch(()=>{});
      for(const identifier of entry.scripts)await command(source,'Page.removeScriptToEvaluateOnNewDocument',{identifier}).catch(()=>{});
      const {frameTree}=await command(source,'Page.getFrameTree').catch(()=>({}));
      const frames=[];const visit=tree=>{frames.push(tree.frame.id);for(const child of tree.childFrames||[])visit(child);};if(frameTree)visit(frameTree);
      for(const frameId of frames){
        const {executionContextId}=await command(source,'Page.createIsolatedWorld',{frameId,worldName:world}).catch(()=>({}));
        if(!executionContextId)continue;
        await command(source,'Runtime.evaluate',{expression:`globalThis[${JSON.stringify(key)}]?.stop()`,contextId:executionContextId}).catch(()=>{});
      }
      await command(source,'Runtime.evaluate',{expression:`(function stop(win){try{win[${JSON.stringify(key)}]?.stop();for(let i=0;i<win.frames.length;i++)stop(win.frames[i]);}catch{}})(window)`}).catch(()=>{});
      await command(source,'Runtime.removeBinding',{name:binding}).catch(()=>{});
    }));
    await Promise.allSettled([...this.pending]);
    chrome.debugger.onEvent.removeListener(this.listener);this.sources.clear();this.hints.clear();
  }
}
