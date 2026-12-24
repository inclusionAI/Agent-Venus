// These functions run in page worlds, without extension APIs or filesystem access.
export function captureDownloads(binding, eventName, key) {
  if(globalThis[key])return;
  const items=new Map();
  const notify=value=>globalThis[binding](JSON.stringify(value));
  function begin(url,filename) {
    if(!/^(blob:|data:)/i.test(url))return false;
    const id=crypto.randomUUID?.() || Array.from(crypto.getRandomValues(new Uint8Array(16)),byte=>byte.toString(16).padStart(2,'0')).join('').replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/,'$1-$2-$3-$4-$5');
    const controller=new AbortController();
    // Start fetch synchronously, before a site revokes its object URL after click().
    const item={controller,total:0,reader:fetch(url,{signal:controller.signal}).then(r=>{
      if(!r.ok)throw new Error(`Download HTTP ${r.status}`);return r.body.getReader();
    })};
    item.reader.catch(()=>{});items.set(id,item);notify({kind:'local',id,filename});return true;
  }
  function click(event) {
    const anchor=event.composedPath().find(el=>el?.localName==='a'&&el.hasAttribute('download'));
    if(!anchor || event.defaultPrevented)return;
    if(begin(anchor.href,anchor.download))event.preventDefault();
    else if(/^https?:/i.test(anchor.href))notify({kind:'hint',url:anchor.href,filename:anchor.download});
  }
  function detached(event) {
    const {url,filename}=event.detail||{};
    if(typeof url!=='string'||typeof filename!=='string')return;
    if(begin(url,filename))event.preventDefault();
    else if(/^https?:/i.test(url))notify({kind:'hint',url,filename});
  }
  addEventListener('click',click,true);addEventListener(eventName,detached,true);
  globalThis[key]={
    async read(id) {
      const item=items.get(id);if(!item)throw new Error('Download source is no longer available');
      const {value,done}=await (await item.reader).read();
      item.total+=value?.byteLength||0;if(item.total>20*1024*1024)throw new Error('Download exceeds 20 MB');
      let data='';if(value)for(let i=0;i<value.length;i+=32768)data+=String.fromCharCode(...value.subarray(i,i+32768));
      return {data:btoa(data),eof:done};
    },
    release(id){const item=items.get(id);item?.controller.abort();items.delete(id);},
    stop(){removeEventListener('click',click,true);removeEventListener(eventName,detached,true);for(const id of items.keys())this.release(id);delete globalThis[key];}
  };
}

// Detached anchors never reach window's click listener. Preserve the site's
// click handlers, but suppress the native default if the isolated collector accepts it.
export function captureDetachedAnchors(eventName,key) {
  if(globalThis[key])return;
  const original=HTMLAnchorElement.prototype.click;
  function click(...args) {
    let captured=false;
    if(!this.isConnected&&this.hasAttribute('download')) {
      const event=new CustomEvent(eventName,{cancelable:true,detail:{url:this.href,filename:this.download}});
      dispatchEvent(event);captured=event.defaultPrevented;
    }
    const prevent=event=>event.preventDefault();
    if(captured)this.addEventListener('click',prevent,{capture:true,once:true});
    try{return original.apply(this,args);}finally{if(captured)this.removeEventListener('click',prevent,true);}
  }
  HTMLAnchorElement.prototype.click=click;
  globalThis[key]={stop(){if(HTMLAnchorElement.prototype.click===click)HTMLAnchorElement.prototype.click=original;delete globalThis[key];}};
}
