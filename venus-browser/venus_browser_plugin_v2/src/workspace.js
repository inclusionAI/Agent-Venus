import { reviewOffice, officeOptions } from './office-review.js';
import { store } from './storage.js';
export function safePath(path) {
  if(typeof path!=='string' || !path || path.length>1024 || /[\\\0:]/.test(path))throw new Error('Use a workspace-relative path');
  const parts=path.split('/');if(parts.some(p=>!p || p==='.' || p==='..'))throw new Error('Path must stay within workspace');return parts;
}
export function base64(bytes) { let s='';for(let i=0;i<bytes.length;i+=32768)s+=String.fromCharCode(...bytes.subarray(i,i+32768));return btoa(s); }
// Permission restoration belongs to a user gesture in the panel, never a worker.
export async function ensureWorkspacePermission({interactive=false}={}) {
  const root=await store.get('workspace','handles');
  if(!root)return;
  let permission=await root.queryPermission({mode:'readwrite'});
  if(permission!=='granted' && interactive && globalThis.navigator?.userActivation?.isActive) {
    permission=await root.requestPermission({mode:'readwrite'});
  }
  if(permission!=='granted') {
    const error=new Error(`Workspace「${root.name}」尚未获得读写授权，请在侧栏设置中点击“授权目录”，无需重新选择目录`);
    error.name='WorkspacePermissionError';throw error;
  }
}
export class Workspace {
  constructor(id, privateOnly=false) { this.id=id; this.privateOnly=privateOnly; }
  async init() {
    if(typeof this.id!=='string' || !this.id)throw new Error('Workspace requires a conversation ID');
    this.root=this.privateOnly?null:await store.get('workspace','handles');
    this.external=Boolean(this.root);
    if(this.external) {
      if(await this.root.queryPermission({mode:'readwrite'})!=='granted')throw new Error('Workspace 读写权限尚未生效，请在侧栏设置中点击“授权目录”恢复访问，无需重新选择目录');
    } else this.root=await navigator.storage.getDirectory();
    // The panel and download service must resolve the same directory, even on first use.
    await navigator.locks.request(`venus-task-workspace:${this.id}`,async()=>{
      const key=`task-directory:${this.id}`;
      let name=await store.get(key,'handles');
      if(!name) {
        // Existing private workspaces already have task isolation; preserve their files.
        if(!this.external) {
          const legacy=`conversation-${this.id}`;
          if(safePath(legacy).length!==1)throw new Error('Invalid conversation ID');
          try {this.handle=await this.root.getDirectoryHandle(legacy);name=legacy;}
          catch(error) {if(error.name!=='NotFoundError')throw error;}
        }
        if(!name) {
          do {
            name=`task-${crypto.randomUUID()}`;
            try {await this.root.getDirectoryHandle(name);name=null;}
            catch(error) {if(error.name==='TypeMismatchError')name=null;else if(error.name!=='NotFoundError')throw error;}
          } while(!name);
        }
      }
      if(safePath(name).length!==1)throw new Error('Invalid task directory');
      let created=false;
      try {this.handle=await this.root.getDirectoryHandle(name);}
      catch(error) {
        if(error.name!=='NotFoundError')throw error;
        this.handle=await this.root.getDirectoryHandle(name,{create:true});created=true;
      }
      if(created) {
        // Restore only this conversation's plan; root files may belong to other tasks.
        const state=await store.get(this.id);
        if(state?.plan)await this.write('plan.json',JSON.stringify(state.plan,null,2),true);
      }
      await store.put(key,name,'handles');
    });
    return this;
  }
  location() {
    const name=this.handle.name;
    const storage=this.external?'directory':'opfs';
    // Directory handles expose a basename, never the user's OS absolute path.
    const root_path=this.external?`workspace:/${encodeURIComponent(this.root.name)}/`:'opfs:/';
    return {name,storage,path:`${root_path}${encodeURIComponent(name)}/`,root_path,path_kind:'logical',absolute_path:null};
  }
  async file(path, create=false) {
    const parts=safePath(path);let h=this.handle;
    for(const part of parts.slice(0,-1))h=await h.getDirectoryHandle(part,{create});
    return h.getFileHandle(parts.at(-1),{create});
  }
  async read(path) {const f=await (await this.file(path)).getFile();if(f.size>20*1024*1024)throw new Error('File exceeds 20 MB');return f;}
  async write(path,data, internal=false,signal) {
    signal?.throwIfAborted();
    if(!internal && safePath(path)[0]==='plan.json')throw new Error('Use plan tools to change plan.json');
    const handle=await this.file(path,true);signal?.throwIfAborted();
    const stream=await handle.createWritable();
    try {signal?.throwIfAborted();await stream.write(data);signal?.throwIfAborted();await stream.close();}catch(e){await stream.abort().catch(()=>{});throw e;}
    return {path,bytes:typeof data==='string'?new TextEncoder().encode(data).length:data.size??data.byteLength};
  }
  async saveDownload(filename,chunks,signal) {
    // Serialize allocation and commit across panels/tasks; never overwrite existing files.
    return navigator.locks.request('venus-download-file', {signal}, async()=>{
      signal.throwIfAborted();
      const names=new Set((await this.list()).map(entry=>entry.name.toLowerCase()));
      // list() is capped for context size; allocation must check every candidate on disk.
      const dot=filename.lastIndexOf('.'),stem=dot>0?filename.slice(0,dot):filename,ext=dot>0?filename.slice(dot):'';
      let path=filename;
      for(let n=0;;n++) {
        path=n?`${stem} (${n})${ext}`:filename;
        if(names.has(path.toLowerCase()))continue;
        try{await this.handle.getFileHandle(path);continue;}catch(error){if(error.name==='TypeMismatchError')continue;if(error.name!=='NotFoundError')throw error;}
        break;
      }
      signal.throwIfAborted();
      const handle=await this.file(path,true);let writer,bytes=0;
      const iterator=chunks[Symbol.asyncIterator]();
      const next=()=>new Promise((resolve,reject)=>{
        const abort=()=>reject(signal.reason);
        signal.addEventListener('abort',abort,{once:true});
        if(signal.aborted){abort();signal.removeEventListener('abort',abort);return;}
        Promise.resolve(iterator.next()).then(resolve,reject).finally(()=>signal.removeEventListener('abort',abort));
      });
      try {
        writer=await handle.createWritable();
        while(true){signal.throwIfAborted();const {value,done}=await next();if(done)break;
          bytes+=value.byteLength;if(bytes>20*1024*1024)throw new Error('Download exceeds 20 MB');
          signal.throwIfAborted();await writer.write(value);
        }
        signal.throwIfAborted();await writer.close();return {path,bytes};
      }catch(error){await writer?.abort().catch(()=>{});await this.handle.removeEntry(path).catch(()=>{});throw error;}
    });
  }
  async list(path='') {
    let h=this.handle;
    if(path)for(const part of safePath(path))h=await h.getDirectoryHandle(part);
    const result=[];for await(const entry of h.values()) {result.push({name:entry.name,kind:entry.kind});if(result.length>=1000)break;}return result;
  }
  async rpc(method,args,signal) {
    signal?.throwIfAborted();
    if(method==='list')return this.list(args[0]);
    if(method==='readText')return (await this.read(args[0])).text();
    if(method==='readJSON')return JSON.parse(await (await this.read(args[0])).text());
    if(method==='writeText') {if(typeof args[1]!=='string')throw new Error('Expected text');return this.write(args[0],args[1],false,signal);}
    if(method==='writeJSON')return this.write(args[0],JSON.stringify(args[1],null,2),false,signal);
    if(method==='download') {
      const url=new URL(args[0]);if(!['http:','https:'].includes(url.protocol))throw new Error('HTTP(S) downloads only');
      safePath(args[1]);const r=await fetch(url,{signal,credentials:'include'});if(!r.ok)throw new Error(`Download HTTP ${r.status}`);
      const blob=await r.blob();if(blob.size>20*1024*1024)throw new Error('Download exceeds 20 MB');signal?.throwIfAborted();return this.write(args[1],blob,false,signal);
    }
    throw new Error(`Unsupported workspace method ${method}`);
  }
  async review(path,options={},signal) {
    signal?.throwIfAborted();
    const f=await this.read(path);
    if(/\.(docx|xlsx|pptx)$/i.test(path))return reviewOffice(f,path,this,options,signal);
    if(options.offset!=null || options.max_chars!=null || options.page!=null || options.sheet!=null) {
      officeOptions(options);
      throw new Error('sheet/page/offset/max_chars apply only to DOCX, XLSX and PPTX');
    }
    if(/^image\/(png|jpeg|webp|gif)$/.test(f.type) || /\.(png|jpe?g|webp|gif)$/i.test(path)) {
      const mime=f.type || (/\.png$/i.test(path)?'image/png':/\.webp$/i.test(path)?'image/webp':/\.gif$/i.test(path)?'image/gif':'image/jpeg');
      return {text:`Image: ${path}`,image:`data:${mime};base64,${base64(new Uint8Array(await f.arrayBuffer()))}`};
    }
    if(/\.(pdf|doc|ppt|xls|zip)$/i.test(path))throw new Error('PDF and legacy DOC/XLS/PPT extraction is unavailable; use DOCX/XLSX/PPTX or the browser document viewer');
    const content=await f.text();return {text:content.length>5000?content.slice(0,4900)+'\n[Truncated; read a smaller section with workspace.readText]':content};
  }
}
export async function workspaceInfo(id,choose=false) {
  // Invoke picker synchronously before the first await to preserve user activation.
  const selection=choose ? globalThis.showDirectoryPicker({mode:'readwrite',id:'venus-workspace'}) : null;
  if(selection)await store.put('workspace',await selection,'handles');
  const root=await store.get('workspace','handles');
  const permission=root?await root.queryPermission({mode:'readwrite'}):'granted';
  // A stored directory remains configured even when Chrome needs renewed consent.
  // Reading settings must not require access to (or create) a task directory.
  const path=root?root.name:'浏览器内置 workspace';
  return {name:path,path,external:Boolean(root),permission};
}
