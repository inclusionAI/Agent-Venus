"""Real extension/CRX regression, using local fixtures without model requests."""
import asyncio, os, tempfile
from pathlib import Path
from aiohttp import web
from playwright.async_api import async_playwright
from integration import until
ROOT=Path(__file__).resolve().parent.parent

async def main():
 async def fixture(request):
  return web.Response(text='''<!doctype html><title>CRX products</title>
<a href="/products/dress"> Black Mini Dress $50 </a><a href="/products/shoe">Black Mary Jane $80</a>
<a href="/products/x">X</a><input aria-label="Name"><button id="open" onclick="window.open('/other')">Open tab</button>
<button id="load">Load</button>
<script>
document.addEventListener('DOMContentLoaded',()=>document.body.dataset.ready='yes');
document.querySelector('#load').onclick=()=>setTimeout(()=>{const b=document.createElement('button');b.id='late';b.textContent='Ready';b.onclick=e=>document.body.dataset.clicked=e.isTrusted;document.body.append(b);},200);
</script>
''',content_type='text/html')
 app=web.Application();app.router.add_get('/',fixture);app.router.add_get('/other',lambda r:web.Response(text='<title>Other task tab</title><p>Other</p>',content_type='text/html'))
 runner=web.AppRunner(app);await runner.setup();site=web.TCPSite(runner,'127.0.0.1',0);await site.start()
 url=f'http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}'
 with tempfile.TemporaryDirectory(prefix='venus-crx-test-') as tmp:
  async with async_playwright() as p:
   context=await p.chromium.launch_persistent_context(tmp,executable_path=os.environ.get('VENUS_TEST_CHROME','/home/yunzhu/.cache/ms-playwright/chromium-1187/chrome-linux/chrome'),headless=True,ignore_default_args=['--disable-extensions'],args=[f'--disable-extensions-except={ROOT}',f'--load-extension={ROOT}','--no-sandbox','--site-per-process'])
   try:
    worker=context.service_workers[0] if context.service_workers else await context.wait_for_event('serviceworker')
    await until(worker,'Boolean(chrome.storage?.local && chrome.runtime?.id)')
    first=await context.new_page();await first.goto(url+'/other')
    target=await context.new_page();await target.goto(url)
    panel=await context.new_page();panel.on('pageerror',lambda e:print('PANEL ERROR',e,flush=True))
    await panel.goto('chrome-extension://'+worker.url.split('/')[2]+'/sidepanel.html')
    await until(panel,"document.documentElement.dataset.venusReady==='true'")
    async def activate(page):
     await worker.evaluate('''async url=>{const tabs=await chrome.tabs.query({});await chrome.tabs.update(tabs.find(t=>t.url===url).id,{active:true});}''',page.url)
    await activate(target)
    await panel.evaluate('''async()=>{
      const {BrowserBridge}=await import('./src/browser-bridge.js');const {BrowserExecutor}=await import('./src/browser-executor.js');
      const {Workspace}=await import('./src/workspace.js');window.bridge=new BrowserBridge();window.controller=new AbortController();
      window.ex=new BrowserExecutor(bridge,await new Workspace('crx-regression').init(),controller.signal);
      const tab=await bridge.attachCurrentTab('CRX regression');await ex.start(tab.targetId);
    }''')
    async def code(source,timeout=60000):
     return (await panel.evaluate('''async({source,timeout})=>await ex.runCode(source,timeout)''',{'source':source,'timeout':timeout}))['value']
    assert await code('return 42;')==42
    print('PASS: full Playwright client initializes inside disposable sandbox.',flush=True)
    result=await code('''await page.goto('''+repr(url)+''', {waitUntil:'domcontentloaded'});
const data = await page.locator('a[href*="/products/"]').evaluateAll(els => els.map(a => ({href: a.href, text: a.innerText.replace(/\\s+/g,' ').trim()})).filter(x => x.text.length > 3));
return {url: page.url(), n: data.length, items: data.slice(0, 45),ready:await page.locator('body').getAttribute('data-ready')};''')
    assert result['url']==url+'/' and result['n']==2 and result['ready']=='yes',result
    assert result['items'][0]=={'href':url+'/products/dress','text':'Black Mini Dress $50'},result
    assert await code("return await page.locator('a').evaluateAll((els, n)=>els.slice(0,n).map(e=>e.textContent.trim()), 1);")==['Black Mini Dress $50']
    assert await code("return await page.locator('.missing').evaluateAll(els=>els.length);")==0
    assert await code("return await page.locator('a').first().evaluate(async el=>el.href);")==url+'/products/dress'
    print('PASS: reported product extraction, sync page.url, goto waitUntil, evaluate/evaluateAll and serialized arguments.',flush=True)
    await code("await page.getByRole('button',{name:'Load',exact:true}).click(); await page.locator('#late').click();")
    assert await target.locator('body').get_attribute('data-clicked')=='true'
    print('PASS: Playwright auto-waits for dynamically inserted controls and sends trusted clicks.',flush=True)
    result=await code("const [popup]=await Promise.all([page.waitForEvent('popup'),page.getByRole('button',{name:'Open tab'}).click()]);await popup.waitForLoadState('domcontentloaded'); return {title:await popup.title(),url:popup.url()};")
    assert result['title']=='Other task tab',result
    await asyncio.sleep(.2)
    tabs=await panel.evaluate('ex.tabs()');assert len(tabs)==2,tabs
    assert [t['index'] for t in tabs]==[0,1] and [t['active'] for t in tabs]==[True,False],tabs
    await panel.evaluate("ex.tool('tab_select',{index:1})")
    assert await code('return await page.title();')=='Other task tab'
    assert [t['active'] for t in await panel.evaluate('ex.tabs()')]==[False,True]
    await panel.evaluate("ex.tool('tab_select',{index:0})")
    assert await code('return await page.title();')=='CRX products'
    observation=await panel.evaluate("ex.tool('snapshot',{})");assert observation['metadata']['snapshot_depth']==4 and 'Black Mini Dress' in observation['text']
    print('PASS: popup event concurrency, multiple task tabs, tab switching and harness snapshot depth 4.',flush=True)
    # An aborted Playwright auto-wait must not click an element inserted later.
    try:await code("await page.locator('#after-timeout').click({timeout:10000});",800)
    except Exception as error:assert 'timed out' in str(error),error
    else:raise AssertionError('Expected code timeout')
    await target.evaluate("document.body.insertAdjacentHTML('beforeend','<button id=after-timeout onclick=\\\"document.body.dataset.lateClick=1\\\">After timeout</button>')")
    await asyncio.sleep(.5);assert await target.locator('body').get_attribute('data-late-click') is None
    assert await code("return {chrome:typeof chrome,process:typeof process,url:page.url()};")=={'chrome':'undefined','process':'undefined','url':url+'/'}
    print('PASS: timeout cancels pending Playwright action, recovery works, no Chrome/Node globals in model code.',flush=True)
    await panel.evaluate('''async()=>{controller.abort();ex.dispose();await bridge.detach();}''')
    # Next task must use the active tab at task submission, not the previous one.
    await activate(first)
    await panel.evaluate('''async()=>{const {BrowserExecutor}=await import('./src/browser-executor.js');window.controller=new AbortController();window.ex=new BrowserExecutor(bridge,null,controller.signal);const tab=await bridge.attachCurrentTab('next task');await ex.start(tab.targetId);}''')
    assert await code('return await page.title();')=='Other task tab'
    assert len(await panel.evaluate('ex.tabs()'))==1
    await panel.evaluate('''async()=>{controller.abort();ex.dispose();await bridge.detach();}''')
    assert not first.is_closed() and not target.is_closed()
    print('PASS: every new task attaches the current active tab; detach preserves user tabs.',flush=True)
    # Both an existing blank tab and Chrome's protected New Tab are valid starts.
    for start_url in ['about:blank','chrome://newtab/']:
     start_tab=await worker.evaluate('url=>chrome.tabs.create({url,active:true})',start_url)
     await panel.evaluate("""async()=>{
       const {BrowserExecutor}=await import('./src/browser-executor.js');const {Workspace}=await import('./src/workspace.js');
       window.controller=new AbortController();window.ex=new BrowserExecutor(bridge,await new Workspace('blank-start-test').init(),controller.signal);
       window.startTab=await bridge.attachCurrentTab('start from a blank page');await ex.start(startTab.targetId);
     }""")
     assert await panel.evaluate('startTab.id')==start_tab['id']
     assert await code('return page.url();')=='about:blank'
     observation=await panel.evaluate("ex.observation('screenshot')")
     assert observation['url']=='about:blank' and observation['image'].startswith('data:image/')
     await panel.evaluate("ex.tool('snapshot',{})")
     assert await code('await page.goto('+repr(url)+');return await page.title();')=='CRX products'
     await panel.evaluate('async()=>{controller.abort();ex.dispose();await bridge.detach();}')
    print('PASS: about:blank and Chrome New Tab start in the same tab, capture initial observations and navigate with real Playwright.',flush=True)
   finally:await context.close()
 await runner.cleanup()

if __name__=='__main__':asyncio.run(asyncio.wait_for(main(),150))
