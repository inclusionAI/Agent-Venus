// This self-contained function is serialized into a CDP isolated world.
// It never runs in the privileged extension origin.
export function pageDOM(request) {
  const normalize=s=>String(s??'').replace(/\s+/g,' ').trim();
  const all=(root)=>{
    const out=[];
    for(const e of root.querySelectorAll('*')) {
      if(e.closest('#__venus_page_assistant__') || e.tagName.toLowerCase().startsWith('venus-'))continue;
      out.push(e);if(e.shadowRoot)out.push(...all(e.shadowRoot));
    }
    return out;
  };
  const visible=e=> {const s=getComputedStyle(e);return s.visibility!=='hidden' && s.display!=='none' && e.getClientRects().length>0;};
  const match=(value,expected,exact=false)=> {
    value=normalize(value);
    if(expected && typeof expected==='object' && expected.__regex)return new RegExp(expected.source,expected.flags).test(value);
    return exact ? value===normalize(expected) : value.toLowerCase().includes(normalize(expected).toLowerCase());
  };
  const role=e=>e.getAttribute('role') || ({BUTTON:'button',A:e.hasAttribute('href')?'link':'',TEXTAREA:'textbox',SELECT:e.multiple?'listbox':'combobox',OPTION:'option',IMG:'img',TABLE:'table',TR:'row',TH:'columnheader',TD:'cell',FORM:'form',NAV:'navigation',MAIN:'main',DIALOG:'dialog',UL:'list',OL:'list',LI:'listitem',H1:'heading',H2:'heading',H3:'heading',H4:'heading',SUMMARY:'button',PROGRESS:'progressbar',IFRAME:'iframe'}[e.tagName]) || (e.tagName==='INPUT'?({checkbox:'checkbox',radio:'radio',button:'button',submit:'button',range:'slider',number:'spinbutton'}[e.type] || 'textbox'):'');
  const label=e=> normalize(e.getAttribute('aria-label') || (e.getAttribute('aria-labelledby')||'').split(/\s+/).map(id=>e.getRootNode().getElementById?.(id)?.textContent||'').join(' ') || [...(e.labels||[])].map(l=>l.textContent).join(' '));
  const name=e=>label(e) || normalize(e.getAttribute('alt') || (['submit','button'].includes(e.type)?e.value:'') || e.innerText || e.textContent || e.getAttribute('title'));
  function resolve(chain) {
    let roots=[document];
    for(const step of chain||[]) {
      if(step.kind==='nth'){roots=roots.slice(step.index<0?roots.length+step.index:step.index,(step.index<0?roots.length+step.index:step.index)+1);continue;}
      if(step.kind==='filter'){roots=roots.filter(e=>match(e.innerText||e.textContent,step.options.hasText));continue;}
      let found=[];
      for(const root of roots) {
        const candidates=all(root);
        if(step.kind==='locator')found.push(...candidates.filter(e=>e.matches(step.value)));
        else if(step.kind==='getByRole')found.push(...candidates.filter(e=>role(e)===step.value && (step.options?.name===undefined || match(name(e),step.options.name,step.options.exact)) && (step.options?.includeHidden || visible(e))));
        else if(step.kind==='getByLabel')found.push(...candidates.filter(e=>match(label(e),step.value,step.options?.exact)));
        else if(step.kind==='getByPlaceholder')found.push(...candidates.filter(e=>e.hasAttribute('placeholder') && match(e.getAttribute('placeholder'),step.value,step.options?.exact)));
        else if(step.kind==='getByTestId')found.push(...candidates.filter(e=>e.getAttribute('data-testid')===step.value));
        else if(step.kind==='getByText') {
          const matching=candidates.filter(e=>!['SCRIPT','STYLE','NOSCRIPT'].includes(e.tagName) && match(e.innerText||e.textContent,step.value,step.options?.exact));
          found.push(...matching.filter(e=>!matching.some(c=>c!==e && e.contains(c))));
        } else throw new Error(`Unsupported locator ${step.kind}`);
      }
      roots=[...new Set(found)];
    }
    return roots;
  }
  if(request.op==='metadata')return {url:location.href,title:document.title,width:innerWidth,height:innerHeight,dpr:devicePixelRatio};
  let elements;
  if(request.point) {const e=document.elementFromPoint(...request.point);elements=e?[e]:[];}
  else elements=resolve(request.chain);
  if(request.op==='count')return elements.length;
  if(request.op==='allTextContents')return elements.map(e=>e.textContent);
  if(request.op==='isVisible')return elements.some(visible);
  if(request.op==='waitFor') {
    const state=request.args?.[0]?.state||'visible';
    if(!['visible','hidden','attached','detached'].includes(state))throw new Error('Invalid wait state');
    return state==='visible'?elements.some(visible):state==='hidden'?!elements.some(visible):state==='attached'?elements.length>0:elements.length===0;
  }
  if(!elements.length)throw new Error('RETRY: No matching element');
  if(elements.length!==1)throw new Error(`Strict locator matched ${elements.length} elements; use an exact locator or nth()`);
  const e=elements[0],arg=request.args?.[0];
  if(request.op==='element')return e;
  if(request.op==='innerText')return e.innerText;
  if(request.op==='textContent')return e.textContent;
  if(request.op==='inputValue')return e.value;
  if(request.op==='getAttribute')return e.getAttribute(arg);
  if(request.op==='isEnabled')return !e.matches(':disabled') && e.getAttribute('aria-disabled')!=='true';
  if(request.op==='isChecked')return !!e.checked;
  if(request.op==='setInputFiles') {
    if(e.tagName!=='INPUT' || e.type!=='file')throw new Error('Expected a file input');
    if(arg.length>1 && !e.multiple)throw new Error('File input does not allow multiple files');
    const dt=new DataTransfer();
    for(const file of arg)dt.items.add(new File([Uint8Array.from(atob(file.data),c=>c.charCodeAt(0))],file.name,{type:file.type}));
    e.files=dt.files;e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));return [...e.files].map(f=>f.name);
  }
  if(!visible(e))throw new Error('RETRY: Element is hidden');
  if(e.matches(':disabled') || e.getAttribute('aria-disabled')==='true')throw new Error('RETRY: Element is disabled');
  e.scrollIntoView({block:'center',inline:'center'});
  if(request.op==='scrollIntoViewIfNeeded')return true;
  if(request.op==='focus'){e.focus();return true;}
  if(request.op==='fill') {
    if(e.readOnly || !(e.tagName==='INPUT'||e.tagName==='TEXTAREA'||e.isContentEditable))throw new Error('Element is not editable');
    e.focus();
    if(e.isContentEditable){const range=document.createRange();range.selectNodeContents(e);const s=getSelection();s.removeAllRanges();s.addRange(range);}
    else {try{e.select();}catch{/* CDP select-all handles inputs without selectionRange. */}}
    return true;
  }
  if(request.op==='selectDropdown') {
    if(e.tagName!=='SELECT')throw new Error('Expected a native HTML select');
    const options=[...e.options].filter(o=>!o.disabled);
    const option=options.find(o=>o.value===arg)||options.find(o=>o.label===arg)||(/^\d+$/.test(arg)&&options.find(o=>o.index===Number(arg)));
    if(!option)throw new Error('No enabled option with this value, label, or index');
    for(const item of e.options)item.selected=item===option;
    e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));
    return {selected:[option.value],label:option.label};
  }
  if(request.op==='selectOption') {
    if(e.tagName!=='SELECT')throw new Error('Expected a native select; use click for custom dropdowns');
    const values=Array.isArray(arg)?arg:[arg], selected=[];
    for(const value of values) {
      const option=[...e.options].find(o=>typeof value==='object'?('label' in value?o.label===value.label:'index' in value?o.index===value.index:o.value===value.value):o.value===value);
      if(!option)throw new Error('RETRY: Option not found');selected.push(option);
    }
    if(selected.length>1&&!e.multiple)throw new Error('Select does not allow multiple values');
    for(const o of e.options)o.selected=selected.includes(o);
    e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));return selected.map(o=>o.value);
  }
  if(request.op==='frameOffset'){const r=e.getBoundingClientRect();return {left:r.left+e.clientLeft,top:r.top+e.clientTop};}
  const r=e.getBoundingClientRect(),x=Math.max(0,Math.min(innerWidth-1,r.x+r.width/2)),y=Math.max(0,Math.min(innerHeight-1,r.y+r.height/2));
  const top=e.getRootNode().elementFromPoint?.(x,y) || document.elementFromPoint(x,y);
  if(!request.force && top!==e && !e.contains(top) && !top?.contains(e))throw new Error('RETRY: Element is covered');
  return {x,y,checked:!!e.checked,tag:e.tagName};
}
