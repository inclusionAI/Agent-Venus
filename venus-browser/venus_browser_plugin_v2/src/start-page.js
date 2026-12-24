// Blank/new-tab pages are valid task starting points. CRX can attach directly to
// about:blank; Chrome's protected new-tab UI is converted in the SAME tab first.
export function isBootstrapUrl(rawUrl) {
  const value=String(rawUrl||'').trim().toLowerCase();
  if(!value || value==='about:blank')return true;
  try {
    const url=new URL(value);
    return (url.protocol==='chrome:' && ['newtab','new-tab-page','new-tab-page-third-party'].includes(url.hostname))
      || (url.protocol==='chrome-search:' && url.hostname==='local-ntp');
  }catch{return false;}
}
export async function prepareTaskTab(tab,tabs=chrome.tabs) {
  const url=tab.pendingUrl||tab.url||'';
  if(/^https?:\/\//i.test(url) || url==='about:blank')return tab;
  if(!isBootstrapUrl(url))throw new Error('当前页面是无法接管的浏览器内部页面。请切换到网页或新标签页后再开始任务。');
  await tabs.update(tab.id,{url:'about:blank'});
  const deadline=Date.now()+5000;
  do {
    const current=await tabs.get(tab.id);
    if(current.url==='about:blank' && !current.pendingUrl)return current;
    if(current.pendingUrl && current.pendingUrl!=='about:blank')throw new Error('任务起始页面已切换，请重新提交任务');
    await new Promise(resolve=>setTimeout(resolve,50));
  }while(Date.now()<deadline);
  throw new Error('任务空白页未能就绪，请重试');
}
