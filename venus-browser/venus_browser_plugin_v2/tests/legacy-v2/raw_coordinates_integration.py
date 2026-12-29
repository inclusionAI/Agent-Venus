"""Verify real CDP pointer routing at raw CSS coordinates above 999 and DPR=2."""
import asyncio, os, tempfile
from pathlib import Path
from playwright.async_api import async_playwright
from integration import until
ROOT=Path(__file__).resolve().parent.parent
async def main():
 with tempfile.TemporaryDirectory(prefix='venus-raw-coordinates-chrome-') as profile:
  async with async_playwright() as p:
   context=await p.chromium.launch_persistent_context(profile,executable_path=os.environ.get('VENUS_TEST_CHROME','/home/yunzhu/.cache/ms-playwright/chromium-1187/chrome-linux/chrome'),headless=True,ignore_default_args=['--disable-extensions'],args=[f'--disable-extensions-except={ROOT}',f'--load-extension={ROOT}','--no-sandbox'],viewport={'width':2560,'height':1440},device_scale_factor=2)
   try:
    worker=context.service_workers[0] if context.service_workers else await context.wait_for_event('serviceworker')
    await until(worker,"Boolean(chrome.storage?.local && chrome.runtime?.id)")
    await worker.evaluate("chrome.storage.local.set({controlPanelEnabled:false})")
    target=await context.new_page();await target.set_content('<title>Raw coordinate fixture</title><button style="position:fixed;left:2100px;top:800px;width:100px;height:60px" onclick="document.body.dataset.hit=event.clientX+\',\'+event.clientY">Target</button>')
    panel=await context.new_page();await panel.goto('chrome-extension://'+worker.url.split('/')[2]+'/sidepanel.html');await until(panel,"document.documentElement.dataset.venusReady==='true'")
    await worker.evaluate("async()=>{const tabs=await chrome.tabs.query({});await chrome.tabs.update(tabs.find(t=>t.title==='Raw coordinate fixture').id,{active:true});}")
    result=await panel.evaluate("""async()=>{
      const {BrowserBridge}=await import('./src/browser-bridge.js');const {BrowserExecutor}=await import('./src/browser-executor.js');
      const bridge=new BrowserBridge(),executor=new BrowserExecutor(bridge,null,new AbortController().signal);
      try {
        const tab=await bridge.attachCurrentTab('raw coordinate test');const meta=await executor.start(tab.targetId);
        await executor.tool('click',{point:[2137,825]});
        let error;try{await executor.tool('click',{point:[meta.width,825]});}catch(e){error=e.message;}
        return {meta,error};
      }finally{executor.dispose();await bridge.detach();}
    }""")
    assert result['meta']['width']==2560 and result['meta']['dpr']==2,result
    assert await target.locator('body').get_attribute('data-hit')=='2137,825'
    assert 'outside' in result['error'],result
    print('PASS: raw [2137,825] hits the correct button in a 2560x1440 CSS viewport at DPR 2; out-of-viewport clicks rejected.',flush=True)
   finally:await context.close()
asyncio.run(main())
