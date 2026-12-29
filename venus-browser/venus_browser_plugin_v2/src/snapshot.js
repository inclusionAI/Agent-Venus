import { SNAPSHOT_SCRIPT } from './snapshot-script.js';
import { identifyEditor } from './editor-input.js';
export const SNAPSHOT_DEPTH = 4;
export const SNAPSHOT_MAX_CHARS = 100000;
export const SNAPSHOT_REF_ATTRIBUTE = 'data-browser-venus-ref';
// Never trim a broken ref into a real scope: "\ne1" requests the full page.
export function omitSnapshotRef(ref) {
  return typeof ref==='string' && (ref==='' || /\s/.test(ref));
}
const regions = new Set(['dialog','alertdialog','form','table','grid','treegrid','region','main','navigation','complementary','banner','contentinfo','article','group','tabpanel','list','rowgroup','iframe']);
// Python json.dumps(..., ensure_ascii=False) uses spaces between container items.
export function quote(value) {
  if(Array.isArray(value))return '['+value.map(quote).join(', ')+']';
  if(value && typeof value==='object')return '{'+Object.entries(value).map(([k,v])=>quote(k)+': '+quote(v)).join(', ')+'}';
  return JSON.stringify(value);
}
export function renderSnapshotNodes(nodes,depth=SNAPSHOT_DEPTH,documents={}) {
  const frameAncestors=new Set();
  const mark=node=>{let found=Boolean(documents[node.ref]);for(const child of node.children||[])found=mark(child)||found;if(found)frameAncestors.add(node);return found;};
  for(const tree of [nodes,...Object.values(documents).map(d=>d.nodes)])tree.forEach(mark);
  const lines=[],normalize=value=>String(Array.isArray(value)?value.join(' '):value).trim().replace(/\s+/g,' ');
  function visit(node,level,localDepth) {
    const children=node.children||[],collapsed=children.length>0 && depth!==null && localDepth+1>=depth && !frameAncestors.has(node);
    const document=documents[node.ref];
    let line='  '.repeat(level)+'- '+node.role;
    if(node.ref && (regions.has(node.role)||node.role==='clickable'||collapsed))line+=` [ref=${node.ref}]`;
    if(node.editor)line+=' [editor='+quote(node.editor)+']';
    if(node.role==='text' && node.name)line+=' '+quote(node.name);
    for(const state of node.states||[])line+=' ['+String(state).replaceAll('\n',' ')+']';
    if('font_weight' in node)line+=' [font-weight='+quote(node.font_weight)+']';
    if('value' in node)line+=' [value='+quote(node.value)+']';
    if('url' in node)line+=' [url='+quote(node.url)+']';
    for(const [key,value] of Object.entries(node.locator||{}))line+=' ['+key+'='+quote(value)+']';
    if(node.role!=='text' && node.name) {
      const locator=node.locator||{};
      const naming=['label','aria-label','placeholder','title','alt','text'].filter(k=>k in locator).map(k=>locator[k]);
      naming.push(node.value||'');
      if(!naming.map(normalize).includes(normalize(node.name)))line+=' [derived-name='+quote(node.name)+']';
    }
    if(document)line+=` [frame_id=${document.index}]`;
    if(collapsed)line+=node.ref?` [collapsed; use snapshot(ref="${node.ref}") to expand or find_pattern to search descendants]`:' [collapsed; use find_pattern to search descendants]';
    else if(children.length||document)line+=':';
    lines.push(line);
    if(!collapsed)children.forEach(child=>visit(child,level+1,localDepth+1));
    if(document){lines.push("  ".repeat(level+1)+document.heading);document.nodes.forEach(child=>visit(child,level+1,0));}
  }
  nodes.forEach(node=>visit(node,0,0));return lines.join('\n');
}
export function limitSnapshot(text,max=SNAPSHOT_MAX_CHARS) {
  const chars=Array.from(text);if(!max||max<0||chars.length<=max)return text;
  const suffix=`\n### Snapshot truncated at ${max.toLocaleString('en-US')} characters. Use find_pattern to search the full page or snapshot(ref='e...') to inspect a region.`;
  return chars.slice(0,Math.max(0,max-suffix.length)).join('')+suffix.slice(0,max);
}
export function compilePattern(regex) {
  if(typeof regex!=='string')throw new Error('Invalid regular expression: expected a string');
  let source=regex,flags='iu',match;
  // Common Python-generated spellings retain their intended behavior in JS.
  while((match=source.match(/^\(\?([imsu]+)\)/))) {
    for(const flag of match[1])if(!flags.includes(flag))flags+=flag;
    source=source.slice(match[0].length);
  }
  source=source.replace(/\(\?P<([A-Za-z_]\w*)>/g,'(?<$1>').replace(/\(\?P=([A-Za-z_]\w*)\)/g,'\\k<$1>');
  try{return new RegExp(source,flags);}catch(e){throw new Error(`Invalid regular expression: ${e.message}`);}
}
export function findPattern(snapshot,regex,max=null) {
  const pattern=compilePattern(regex);
  const lines=snapshot.split(/\r?\n/),contexts=new Map();let ancestors=[],headings=[];
  for(const [i,line] of lines.entries()) {
    if(line.trimStart().startsWith('### ')){const indent=line.length-line.trimStart().length;headings=headings.filter(([level])=>level<indent);headings.push([indent,i]);ancestors=ancestors.filter(([level])=>level<indent);}
    else if(line.trimStart().startsWith('- ')) {
      const indent=line.length-line.trimStart().length;
      while(ancestors.length && ancestors.at(-1)[0]>=indent)ancestors.pop();
      headings=headings.filter(([level])=>level<=indent);
      contexts.set(i,[...headings.map(h=>h[1]),...ancestors.map(a=>a[1])]);ancestors.push([indent,i]);
    }
  }
  const matching=[...contexts.keys()].filter(i=>pattern.test(lines[i]));
  if(!matching.length)return {text:`No matches found for ${quote(regex)}.`,match_count:0};
  const selected=new Set();for(const i of matching.slice(0,50)){selected.add(i);contexts.get(i).forEach(x=>selected.add(x));}
  let text=`### Matches for ${quote(regex)}\n`+[...selected].sort((a,b)=>a-b).map(i=>lines[i]).join('\n');
  if(matching.length>50)text+=`\n... ${matching.length-50} more matches`;
  return {text:limitSnapshot(text,max),match_count:matching.length};
}
export function cleanUrl(value) {
  const text=String(value||'');let url;try{url=new URL(text);}catch{return text;}
  if(!['google.com','www.google.com'].includes(url.hostname.toLowerCase().replace(/\.$/,'')) || url.pathname.replace(/\/+$/,'')!=='/search' || !url.searchParams.has('q'))return text;
  const keep=new Set(['q','tbm','udm','start','num','hl','gl','lr','cr','safe','tbs','filter','nfpr','as_q','as_epq','as_oq','as_eq','as_sitesearch','as_filetype']);
  const encode=s=>encodeURIComponent(s).replace(/[!'()*]/g,c=>'%'+c.charCodeAt(0).toString(16).toUpperCase()).replace(/%20/g,'+');
  const query=[...url.searchParams].filter(([k])=>keep.has(k)).map(([k,v])=>encode(k)+'='+encode(v)).join('&');
  return text.split(/[?#]/)[0]+'?'+query;
}
// Adapter helpers execute in the page's main world; DOM collection above is
// the unmodified upstream script. Extension UI is hidden only during collection.
function collectAdapter(script,args,identify,direct) {
  const host=document.getElementById('__venus_page_assistant__');
  const style=host?.getAttribute('style');
  if(host)host.style.setProperty('display','none','important');
  try {
    const documentId=globalThis.__venusSnapshotDocumentId ||= (crypto.randomUUID?.() || Array.from(crypto.getRandomValues(new Uint8Array(16)),byte=>byte.toString(16).padStart(2,'0')).join(''));
    const result=script(args);
    if(direct) {
      // chrome.debugger sorts object keys. Keep the collector's locator order.
      const pack=nodes=>{
        for(const node of nodes) {
          if(node.locator)node.locator=Object.entries(node.locator);
          if(node.children)pack(node.children);
        }
      };
      if(Array.isArray(result?.nodes))pack(result.nodes);
    }
    const editors=new Map();
    const parent=el=>el.parentElement || el.getRootNode().host;
    const scan=tree=>{
      for(const target of tree.querySelectorAll('*')) {
        if(target.shadowRoot)scan(target.shadowRoot);
        if(!target.matches('textarea, [contenteditable], .native-edit-context, .cm-content, [data-slate-editor]'))continue;
        const surface=identify(target);
        if(!surface)continue;
        const {kind,root}=surface;
        // Virtualized editors hide their keyboard input. Check the visible
        // wrapper instead and never read the hidden input's value.
        if(!root.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}))continue;
        const rect=root.getBoundingClientRect();
        if(!rect.width || !rect.height)continue;
        let inScope=!args.scopeRef,hidden=false,atWrapper=false;
        for(let el=target;el;el=parent(el)) {
          if(!inScope && el.getAttribute(args.attribute)===args.scopeRef)inScope=true;
          if(el===root)atWrapper=true;
          if(atWrapper && (el.hidden || el.inert || el.getAttribute('aria-hidden')==='true')){hidden=true;break;}
        }
        if(hidden || !inScope)continue;
        const focused=target.getRootNode().activeElement===target && document.hasFocus();
        if(editors.has(root) && !focused)continue;
        editors.set(root,{editor:kind.toLowerCase().replace(' ','-'),focused,
          ref:target.getAttribute(args.attribute),label:target.getAttribute('aria-label'),
          readonly:target.readOnly || target.getAttribute('aria-readonly')==='true' || root.getAttribute('aria-readonly')==='true'});
      }
    };
    scan(document);
    return {...result,editors:[...editors.values()],documentId};
  }finally{if(host){if(style===null)host.removeAttribute('style');else host.setAttribute('style',style);}}
}
// Prefer an existing textbox. If the input was hidden or its ancestor will
// collapse, expose a short frame-local hint without inventing an element ref.
function annotateEditors(nodes,editors,depth) {
  if(!editors?.length)return;
  const controls=new Map();
  const visit=(items,level)=>{
    for(const node of items) {
      if(node.role==='textbox' && node.ref)controls.set(node.ref,node);
      if(node.children?.length && (depth===null || level+1<depth))visit(node.children,level+1);
    }
  };
  visit(nodes,0);
  const hints=[];
  for(const {editor,ref,label,focused,readonly} of editors) {
    let node=controls.get(ref);
    if(!node) {
      node={role:'textbox',states:[],locator:label?{'aria-label':label}:{}};
      hints.push(node);
    }
    node.editor=editor;
    if(focused)node.states.push('focused');
    if(readonly && !node.states.includes('readonly'))node.states.push('readonly');
  }
  nodes.unshift(...hints);
}
function inspectRefs({attribute,ref,clear=false}) {
  const elements=[];const collect=root=>{for(const el of root.querySelectorAll('*')){elements.push(el);if(el.shadowRoot)collect(el.shadowRoot);}};collect(document);
  let maximum=0;const matches=[];
  for(const el of elements) {
    const value=el.getAttribute(attribute);if(!/^e\d+$/.test(value||''))continue;
    maximum=Math.max(maximum,Number(value.slice(1)));
    if(value===ref){const r=el.getBoundingClientRect(),style=getComputedStyle(el);matches.push({visible:r.width>0&&r.height>0&&!['hidden','collapse'].includes(style.visibility)});}
    if(clear)el.removeAttribute(attribute);
  }
  return {maximum,matches,documentId:globalThis.__venusSnapshotDocumentId};
}
function ownerInfo() {
  const el=this,rect=el.getBoundingClientRect(),style=getComputedStyle(el);
  return {ref:el.getAttribute('data-browser-venus-ref'),visible:rect.width>0&&rect.height>0&&!['hidden','collapse'].includes(style.visibility)&&!el.closest('[aria-hidden="true"], [inert]')};
}
export class Snapshotter {
  constructor(executor){this.executor=executor;}
  async refs(frame,ref=null,clear=false) {
    return this.executor.evaluateInPage(`(${inspectRefs.toString()})(${JSON.stringify({attribute:SNAPSHOT_REF_ATTRIBUTE,ref,clear})})`,frame);
  }
  async frames() {
    const ex=this.executor,frames=new Map();
    const add=(tree,sessionId,parentId=null)=>{
      const previous=frames.get(tree.frame.id);
      frames.set(tree.frame.id,{...previous,...tree.frame,frameId:tree.frame.id,sessionId,parentId:tree.frame.parentId||parentId||previous?.parentId||null});
      for(const child of tree.childFrames||[])add(child,sessionId,tree.frame.id);
    };
    const {frameTree}=await ex.command('Page.getFrameTree');add(frameTree,ex.sessionId);
    // Page.getFrameTree via chrome.debugger omits some existing OOPIFs. Merge
    // only child sessions belonging to the currently selected task tab.
    for(const child of ex.children.values())if(child.rootSessionId===ex.sessionId) {
      try{const {frameTree:tree}=await ex.command('Page.getFrameTree',{},child.sessionId);add(tree,child.sessionId,child.parentFrameId);}
      catch{/* Detached between discovery and capture. */}
    }
    // Keep discovery indexes stable; render children at their owner's DOM node.
    const order=frame=>frame.frameId===frameTree.frame.id?-1:(ex.frameOrder.get(`${ex.sessionId}:${frame.frameId}`)??Infinity);
    const ordered=[...frames.values()].sort((a,b)=>order(a)-order(b));
    ordered.forEach((frame,index)=>{frame.index=index;});
    const depth=frame=>{let n=0;const seen=new Set();while(frame.parentId&&frames.has(frame.parentId)&&!seen.has(frame.parentId)){seen.add(frame.parentId);frame=frames.get(frame.parentId);n++;}return n;};
    return ordered.sort((a,b)=>depth(a)-depth(b));
  }
  async describeFrame(frame,frames) {
    if(frame.described)return;
    if(frame.index===0){frame.described=true;frame.hidden=false;return;}
    const parent=frames.find(f=>f.frameId===frame.parentId);
    if(!parent)throw new Error('Frame owner unavailable');
    await this.describeFrame(parent,frames);
    if(parent.hidden){frame.hidden=true;frame.described=true;return;}
    const ex=this.executor;
    const {backendNodeId}=await ex.command('DOM.getFrameOwner',{frameId:frame.frameId},parent.sessionId);
    const {object}=await ex.command('DOM.resolveNode',{backendNodeId},parent.sessionId);
    try {
      const result=await ex.command('Runtime.callFunctionOn',{objectId:object.objectId,functionDeclaration:ownerInfo.toString(),returnByValue:true},parent.sessionId);
      if(result.exceptionDetails)throw new Error(result.exceptionDetails.text);
      frame.ownerRef=result.result.value.ref;frame.hidden=!result.result.value.visible;frame.described=true;
    }finally{await ex.command('Runtime.releaseObject',{objectId:object.objectId},parent.sessionId).catch(()=>{});}
  }
  async capture(options={}) {
    return (await this.captureDetails(options)).text;
  }
  async captureDetails({ref=null,depth=SNAPSHOT_DEPTH,limit=true},deadline=Date.now()+3000,direct=false) {
    if(omitSnapshotRef(ref))ref=null;
    const ex=this.executor;
    let frameDeadline=deadline;
    const bounded=async(promise,ms=Math.min(deadline,frameDeadline)-Date.now())=>{
      let timer;
      try{return await Promise.race([promise,new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error('Snapshot deadline reached')),Math.max(1,ms));})]);}
      finally{clearTimeout(timer);}
    };
    const frames=await bounded(this.frames()),captured=new Map(),notices=[],prefix=[];
    let next=1,root=frames[0],targets=frames.filter(frame=>frame.index===0||frame.url!==''),hasContent=false;
    const unloaded=frames.length-targets.length;
    if(ref!==null) {
      if(!/^e\d+$/.test(ref))throw new Error('Snapshot ref must be an observed e-number, e.g. e12.');
      const matches=[];
      for(const frame of targets) {
        if(frame.unavailable)continue;
        const inspected=await bounded(this.refs(frame,ref));next=Math.max(next,inspected.maximum+1);
        for(const candidate of inspected.matches)matches.push({frame,...candidate});
      }
      if(matches.length===0) {
        // A stale scope becomes snapshot({}) using the same frames and deadline.
        ref=null;next=1;
      }else {
        if(matches.length>1)throw new Error(`Snapshot ref ${ref} matched ${matches.length} elements; refresh the snapshot and use a current unique ref. No whole-page fallback.`);
        if(!matches[0].visible)throw new Error(`Snapshot ref ${ref} is not visible; refresh the snapshot.`);
        root=matches[0].frame;
        const descendant=frame=>{let current=frame;while(current){if(current===root)return true;current=frames.find(f=>f.frameId===current.parentId);}return false;};
        targets=targets.filter(descendant);
        prefix.push(`### Scope: [ref=${ref}] (element subtree in its owning frame)`);
      }
    }
    if(ref===null)ex.refs.clear();
    for(const frame of targets) {
      frameDeadline=Math.min(deadline,Date.now()+(frame.index===0?3000:1000));
      let ownerRef=null;
      try {
        if(Date.now()>=deadline)throw new Error('Snapshot deadline reached');
        if(frame!==root) {
          const parent=captured.get(frame.parentId);
          if(!parent?.ownerRefs.size){if(ref===null)await bounded(this.refs(frame,null,true));continue;}
          await bounded(this.describeFrame(frame,frames));
          ownerRef=frame.ownerRef;
          if(!parent.ownerRefs.has(ownerRef)){if(ref===null)await bounded(this.refs(frame,null,true));continue;}
        }
        await bounded(this.describeFrame(frame,frames));
        if(frame.hidden){if(frame===root&&ref!==null)throw new Error(`Snapshot ref ${ref} belongs to a hidden frame.`);if(ref===null)await bounded(this.refs(frame,null,true));continue;}
        if(frame.unavailable)throw new Error('Frame owner unavailable');
        const args={start:next,attribute:SNAPSHOT_REF_ATTRIBUTE,scopeRef:frame===root?ref:null,preserveRefs:ref!==null};
        const collect=`(${collectAdapter.toString()})(${SNAPSHOT_SCRIPT.toString()},${JSON.stringify(args)},${identifyEditor},${direct})`;
        let result=await bounded(ex.evaluateInPage(direct?collect:`JSON.stringify(${collect})`,frame,frameDeadline-Date.now()));
        if(typeof result==='string') {
          try{result=JSON.parse(result);}catch{result=null;}
        }
        if(!Array.isArray(result?.nodes)) {
          // Page scripts can override JSON serialization. Retry the full page
          // once using CDP's returnByValue, within the original deadline.
          if(!direct&&(frame===root||ref!==null))return this.captureDetails({depth,limit},deadline,true);
          throw new Error('Invalid semantic snapshot result.');
        }
        annotateEditors(result.nodes,result.editors,depth);
        next=result.next;const ownerRefs=new Set();
        const register=nodes=>{
          for(const node of nodes) {
            if(direct&&Array.isArray(node.locator))node.locator=Object.fromEntries(node.locator);
            if(node.ref)ex.refs.set(node.ref,{...frame,localRef:node.ref,documentId:result.documentId});
            if(node.role==='iframe')ownerRefs.add(node.ref);
            register(node.children||[]);
          }
        };
        register(result.nodes);
        hasContent ||= result.nodes.length>0;
        captured.set(frame.frameId,{nodes:result.nodes,index:frame.index,ownerRef,ownerRefs,heading:frame.index===0?'### Main frame [frame_id=0]':`### Frame ${frame.index} [parent_frame_id=${frames.find(f=>f.frameId===frame.parentId)?.index??0}]`});
      }catch(error){
        // A page can remove the scoped root between the ref check and DOM collection.
        if(frame===root&&ref!==null&&error.message.includes('Snapshot root is no longer present.')) {
          return this.captureDetails({depth,limit},deadline);
        }
        if(/deadline|timed out/i.test(error.message)) {
          if(frame.index===0||ref!==null||!hasContent)throw new Error('Snapshot timed out (overall limit 3s).');
          notices.push(`### Incomplete snapshot: frame ${frame.index} timed out; remaining frames were not inspected. Previously captured content follows above.`);break;
        }
        if(frame===root||ref!==null)throw new Error(`Could not capture semantic snapshot: ${error.message}`);
        notices.push(`### Frame ${frame.index}: snapshot unavailable`);
      }
    }
    const document=captured.get(root.frameId);
    if(!document||!hasContent) {
      if(ref!==null)return this.captureDetails({depth,limit},deadline);
      throw new Error('Accessibility snapshot was empty.');
    }
    if(unloaded&&ref===null)notices.push(`### Incomplete snapshot: ${unloaded} unloaded frame(s) skipped.`);
    const documents=Object.fromEntries([...captured.values()].filter(d=>d!==document).map(d=>[d.ownerRef,d]));
    const text=[...prefix,document.heading+'\n'+renderSnapshotNodes(document.nodes,depth,documents),...notices].join('\n\n').trim();
    return {text:limit?limitSnapshot(text):text,ref};
  }
  async select(ref,value) {
    const ex=this.executor;
    const selector=/^e\d+$/.test(ref)?`[${SNAPSHOT_REF_ATTRIBUTE}="${ref}"]`:ref.startsWith('select-')?`[data-browser-venus-select-id=${JSON.stringify(ref)}]`:ref;
    const chain=[{kind:'locator',value:selector}];
    let count=0,location;
    for(const frame of await this.frames()){
      const matches=await ex.dom({op:'count',chain},frame);
      if(matches){count+=matches;location=frame;}
    }
    if(count!==1)throw new Error(`Dropdown selector matched ${count} elements; use a unique selector.`);
    const selected=await ex.dom({op:'selectDropdown',chain,args:[value]},location);
    return {products:[{type:'text',text:quote({ref,...selected})}]};
  }
  async observation(name,args={}) {
    const ex=this.executor,metadata=await ex.poll(()=>ex.metadata());let text,details;
    if(name==='find_pattern') {
      // Validate before rebuilding refs, as the Python router does.
      compilePattern(args.regex);
      const result=findPattern(await this.capture({depth:null,limit:false}),args.regex);text=result.text;details={match_count:result.match_count};
    } else {
      const {text:raw,ref}=await this.captureDetails({ref:args.ref??null,limit:false});
      text=limitSnapshot(raw);
      details={snapshot_depth:SNAPSHOT_DEPTH,snapshot_ref:ref,timeout_seconds:3,truncated:text!==raw,original_chars:Array.from(raw).length};
    }
    return {...metadata,url:cleanUrl(metadata.url),page_id:ex.sessionId,text,metadata:details};
  }
}
