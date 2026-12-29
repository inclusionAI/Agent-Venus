// Serialized into the tab. Snapshots pass a candidate element. Input follows
// the current focus, including open shadow roots and same-origin frames.
export function identifyEditor(target) {
  if(target===undefined) {
    target=document.activeElement;
    while(target) {
      const child=target.shadowRoot?.activeElement || target.contentDocument?.activeElement;
      if(!child)break;
      target=child;
    }
  }
  if(!target)return null;
  const surfaces=[
    ['Monaco','textarea.inputarea, .native-edit-context','.monaco-editor'],
    ['CodeMirror 6','.cm-content','.cm-editor'],
    ['CodeMirror 5','textarea, .CodeMirror-code[contenteditable]','.CodeMirror'],
    ['Ace','textarea.ace_text-input','.ace_editor'],
    ['ProseMirror','.ProseMirror[contenteditable]','.ProseMirror'],
    ['Slate','[data-slate-editor="true"]','[data-slate-editor="true"]']
  ];
  for(const [kind,selector,container] of surfaces) {
    if(!target.matches(selector))continue;
    const root=target.closest(container);
    if(!root)continue;
    if(kind==='CodeMirror 5' && target.closest('.CodeMirror-dialog, .CodeMirror-panel, .CodeMirror-search-field'))continue;
    return {kind,root,target};
  }
  return null;
}

// Runs in the page world so optional editor models are visible. Contents and
// selection offsets stay in the tab. Never retry a possibly applied edit.
export async function insertEditorText(focus,kind,text) {
  const editor=focus();
  if(editor?.kind!==kind)throw new Error('Editor focus changed before paste.');
  const {root,target}=editor,doc=target.ownerDocument,view=doc.defaultView;
  const normalize=value=>value.replace(/\r\n?/g,'\n');
  const readOnly=()=>{throw new Error(`The focused ${kind} editor is read-only.`);};
  if(target.readOnly || target.disabled || target.getAttribute('aria-readonly')==='true' ||
     target.getAttribute('contenteditable')==='false' || root.getAttribute('aria-readonly')==='true')readOnly();

  // Only flatten simple text blocks. Widgets, nested lists and hard breaks
  // don't have a reliable one-to-one correspondence with plain text.
  function richText() {
    const slate=kind==='Slate';
    if(!root.children.length || root.children.length>2000)return;
    const blocks=Array.from(root.children);
    if(blocks.some(b=>!b.matches(slate?'[data-slate-node="element"]':'p,pre,h1,h2,h3,h4,h5,h6')) ||
       root.querySelector('[data-slate-void], [data-slate-node="element"] [data-slate-node="element"], img, br:not(.ProseMirror-trailingBreak):not([data-slate-zero-width] br)'))return;
    const content=node=>{
      if(!slate || !node.querySelector('[data-slate-zero-width],[data-slate-placeholder]'))return node.textContent;
      const copy=node.cloneNode(true);
      for(const el of copy.querySelectorAll('[data-slate-zero-width],[data-slate-placeholder]'))el.remove();
      return copy.textContent;
    };
    const read=()=>Array.from(root.children,content).join('\n');
    const selection=target.getRootNode().getSelection?.() || view.getSelection();
    if(selection?.rangeCount!==1)return;
    const range=selection.getRangeAt(0);
    const starts=[0];
    for(const block of blocks)starts.push(starts.at(-1)+content(block).length+1);
    const offset=(node,index)=>{
      if(node===root)return index===blocks.length?starts[index]-1:starts[index];
      const i=blocks.findIndex(b=>b.contains(node));
      if(i<0)return;
      const prefix=doc.createRange();
      prefix.selectNodeContents(blocks[i]);
      prefix.setEnd(node,index);
      return starts[i]+content(prefix.cloneContents()).length;
    };
    return {read,from:offset(range.startContainer,range.startOffset),to:offset(range.endContainer,range.endOffset)};
  }

  function selectionInfo() {
    if(kind==='Monaco') {
      const api=view.monaco?.editor;
      const instance=api?.getEditors?.().find(e=>e.getDomNode()===root);
      if(instance?.getSelections()?.length!==1)return;
      const model=instance.getModel(),s=instance.getSelection();
      const info={read:()=>model.getValue(),from:model.getOffsetAt(s.getStartPosition()),to:model.getOffsetAt(s.getEndPosition())};
      const locked=api.EditorOption?.readOnly!=null && instance.getOption?.(api.EditorOption.readOnly);
      if(locked)return {readOnly:true};
      // A site's paste listener may request access to the system clipboard.
      // Use one undoable edit when the instance confirms it is writable.
      if(api.EditorOption?.readOnly!=null && locked===false && instance.executeEdits && instance.pushUndoStop) {
        info.insert=()=>{
          instance.pushUndoStop();
          const applied=instance.executeEdits('venus',[{range:s,text,forceMoveMarkers:true}]);
          instance.pushUndoStop();
          if(!applied)throw new Error('Monaco rejected the edit. Inspect the editor before retrying.');
        };
      }
      return info;
    }
    if(kind==='CodeMirror 5') {
      const cm=root.CodeMirror;
      if(cm?.getOption('readOnly'))return {readOnly:true};
      if(cm?.listSelections().length!==1)return;
      return {read:()=>cm.getValue(),from:cm.indexFromPos(cm.getCursor('from')),to:cm.indexFromPos(cm.getCursor('to'))};
    }
    if(kind==='CodeMirror 6') {
      const cm=target.cmTile?.root?.view || target.cmView?.view;
      if(cm?.state.readOnly)return {readOnly:true};
      if(cm?.state.selection.ranges.length!==1)return;
      const {from,to}=cm.state.selection.main;
      return {read:()=>cm.state.doc.toString(),from,to};
    }
    if(kind==='Ace') {
      const ace=root.env?.editor;
      if(ace?.getReadOnly())return {readOnly:true};
      if(!ace || ace.inMultiSelectMode)return;
      const model=ace.getSession().getDocument(),s=ace.getSelectionRange();
      return {read:()=>model.getValue(),from:model.positionToIndex(s.start),to:model.positionToIndex(s.end)};
    }
    return richText();
  }

  // Bundled editors may not publish their model. Never infer their contents
  // from a hidden textarea or a virtualized viewport.
  let info,expected;
  try {
    info=selectionInfo();
    if(Number.isInteger(info?.from) && Number.isInteger(info.to)) {
      const before=info.read();
      expected=normalize(before.slice(0,info.from)+text+before.slice(info.to));
    }
  } catch { /* Optional model API unavailable on this version. */ }
  if(info?.readOnly)readOnly();
  if(info?.insert && expected!==undefined) {
    info.insert();
    if(normalize(info.read())!==expected)throw new Error('Monaco text differs after editing. Inspect the editor before retrying.');
    return;
  }
  const data=new view.DataTransfer();
  data.setData('text/plain',text);
  if(kind==='ProseMirror' && normalize(text).includes('\n\n')) {
    // ProseMirror's default plain-text parser collapses consecutive breaks.
    // Preserve blank paragraphs and indentation without interpreting markup.
    const fragment=doc.createElement('div');
    for(const line of normalize(text).split('\n')) {
      const p=doc.createElement('p');
      p.textContent=line;
      fragment.appendChild(p);
    }
    fragment.firstChild.setAttribute('data-pm-slice','1 1 []');
    data.setData('text/html',fragment.innerHTML);
  }
  const event=new view.ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true,composed:true});
  const handled=!target.dispatchEvent(event);
  if(expected!==undefined) {
    await Promise.resolve();
    if(normalize(info.read())!==expected) {
      // React-based editors can commit after the event handler returns.
      await new Promise(resolve=>view.setTimeout(resolve,50));
      if(normalize(info.read())!==expected)throw new Error(`${kind} text differs after paste. Inspect the editor before retrying.`);
    }
  } else if(!handled)throw new Error(`${kind} did not acknowledge paste. Check the editor before retrying.`);
}
