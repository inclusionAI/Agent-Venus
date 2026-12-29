"""Real Chrome: task downloads share the workspace, without replaying requests."""
import asyncio, os, tempfile, time
from pathlib import Path
from aiohttp import web
from playwright.async_api import async_playwright
from integration import until
ROOT=Path(__file__).resolve().parents[1]

async def main():
 counts={}
 async def fixture(request):
  response=web.Response(text='''<title>Download fixture</title>
<a id="file" href="/file">File</a><a id="plain" href="/plain" download="plain.txt">Plain</a>
<a id="redirect" href="/redirect" download="redirected.txt">Redirect</a>
<a id="unicode" href="/unicode">Unicode</a><a id="plan" href="/plan">Plan</a>
<a id="delayed" href="/delayed" download="delayed.txt">Delayed</a><a id="binary" href="/binary">Binary</a>
<iframe id="cross" src="http://localhost:PORT/frame"></iframe>
<a id="large" href="/large">Large</a><a id="slow" href="/slow">Slow</a>
<form method="POST" action="/post"><input name="token" value="one-use"><button>Export</button></form>
<button id="blob" onclick="downloadBlob(false)">Blob</button><button id="attached" onclick="downloadBlob(true)">Attached blob</button>
<button id="data" onclick="const a=document.createElement('a');a.href='data:text/plain;base64,ZGF0YSBieXRlcw==';a.download='data.txt';a.click()">Data</button>
<script>function downloadBlob(attached){const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['blob bytes'],{type:'text/plain'}));a.download='blob.txt';if(attached)document.body.append(a);a.click();URL.revokeObjectURL(a.href);a.remove();}</script>'''.replace('PORT',str(request.url.port)),content_type='text/html')
  response.set_cookie('session','authorized');return response
 async def file(request):
  name=request.match_info['name'];counts[name]=counts.get(name,0)+1
  if name=='frame':return web.Response(text='<a href="/framefile" download="frame.txt">Frame download</a>',content_type='text/html')
  if name=='delayed':await asyncio.sleep(.6)
  if name=='redirect':raise web.HTTPFound('/plain')
  if name=='post':
   assert request.cookies.get('session')=='authorized'
   assert (await request.post())['token']=='one-use'
   assert counts[name]==1,'POST must not be replayed'
  headers={} if name in ['plain','delayed','framefile'] else {'Content-Disposition':f'attachment; filename="{name}.txt"'}
  if name=='unicode':headers={'Content-Disposition':"attachment; filename*=UTF-8''%E6%8A%A5%E5%91%8A.txt"}
  if name=='plan':headers={'Content-Disposition':'attachment; filename="../plan.json"'}
  if name=='binary':return web.Response(body=bytes(range(256))*32,headers=headers,content_type='application/octet-stream')
  if name=='large':return web.Response(body=b'x'*(21*1024*1024),headers=headers)
  if name=='slow':
   response=web.StreamResponse(headers=headers);await response.prepare(request);await response.write(b'partial'*1024)
   await asyncio.sleep(8)
   try:await response.write_eof()
   except ConnectionResetError:pass
   return response
  return web.Response(body=(name+' bytes').encode(),headers=headers,content_type='text/plain')
 app=web.Application();app.router.add_get('/',fixture);app.router.add_route('*','/{name}',file)
 runner=web.AppRunner(app);await runner.setup();site=web.TCPSite(runner,'127.0.0.1',0);await site.start();url=f'http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}'
 with tempfile.TemporaryDirectory(prefix='venus-download-test-') as tmp:
  async with async_playwright() as p:
   context=await p.chromium.launch_persistent_context(tmp,executable_path=os.environ.get('VENUS_TEST_CHROME','/home/yunzhu/.cache/ms-playwright/chromium-1187/chrome-linux/chrome'),headless=True,ignore_default_args=['--disable-extensions'],args=[f'--disable-extensions-except={ROOT}',f'--load-extension={ROOT}','--no-sandbox','--site-per-process'])
   try:
    worker=context.service_workers[0] if context.service_workers else await context.wait_for_event('serviceworker')
    await until(worker,'Boolean(chrome.storage?.local && chrome.runtime?.id)')
    page=await context.new_page();await page.goto(url)
    other=await context.new_page();await other.goto(url)
    panel=await context.new_page();panel.on('pageerror',lambda e:print('PANEL ERROR',e,flush=True))
    await panel.goto('chrome-extension://'+worker.url.split('/')[2]+'/sidepanel.html');await until(panel,"document.documentElement.dataset.venusReady==='true'")
    await worker.evaluate('''async url=>{const tabs=await chrome.tabs.query({});await chrome.tabs.update(tabs.find(t=>t.url===url).id,{active:true});}''',page.url)
    await panel.evaluate('''async()=>{
      const {BrowserBridge}=await import('./src/browser-bridge.js');const {BrowserExecutor}=await import('./src/browser-executor.js');const {Workspace}=await import('./src/workspace.js');
      window.bridge=new BrowserBridge();window.controller=new AbortController();window.workspace=await new Workspace('download-test').init();
      await workspace.write('file.txt','existing');await workspace.write('plan.json','protected',true);
      window.ex=new BrowserExecutor(bridge,workspace,controller.signal);const tab=await bridge.attachCurrentTab('download test');await ex.start(tab.targetId);
    }''')
    async def code(source):return (await panel.evaluate('source=>ex.runCode(source)',source))['value']
    async def status():return await panel.evaluate('ex.downloads()')
    native=[];page.on('download',lambda d:native.append(d))
    async def click(selector):
     await code(f'await page.locator({selector!r}).click();');return await status()
    records=await click('#file')
    assert records[-1]['status']=='completed' and records[-1]['path']=='file (1).txt',records
    assert await code("return await workspace.readText('file (1).txt');")=='file bytes'
    assert await code("return await workspace.readText('file.txt');")=='existing'
    await click('#file');assert (await status())[-1]['path']=='file (2).txt'
    assert counts['file']==2
    await click('#plain');assert await code("return await workspace.readText('plain.txt');")=='plain bytes'
    await click('#redirect');assert await code("return await workspace.readText('redirected.txt');")=='plain bytes'
    await click('button:text-is("Export")');assert await code("return await workspace.readText('post.txt');")=='post bytes'
    await click('#unicode');assert await code("return await workspace.readText('报告.txt');")=='unicode bytes'
    await click('#plan');assert await code("return await workspace.readText('download-plan.json');")=='plan bytes'
    assert await code("return await workspace.readText('plan.json');")=='protected'
    print('PASS: original GET/POST with cookies, redirects, Unicode names, collision suffixes and plan protection.',flush=True)
    for selector,path,expected in [('#blob','blob.txt','blob bytes'),('#attached','blob (1).txt','blob bytes'),('#data','data.txt','data bytes')]:
     records=await click(selector)
     assert records[-1]['status']=='completed',records
     assert await code(f'return await workspace.readText({path!r});')==expected
    print('PASS: attached/detached blob and data exports, including immediate revokeObjectURL.',flush=True)
    assert await code("await page.locator('#delayed').click();return await workspace.readText('delayed.txt');")=='delayed bytes'
    await click('#binary')
    binary=await panel.evaluate("async()=>Array.from(new Uint8Array(await (await workspace.read('binary.txt')).arrayBuffer()))")
    assert binary==list(range(256))*32
    await code("await page.frameLocator('#cross').locator('a').click();");await status()
    assert await code("return await workspace.readText('frame.txt');")=='framefile bytes'
    await panel.evaluate('url=>ex.tool("launch",{url})',url)
    await click('#blob');assert (await status())[-1]['path']=='blob (2).txt'
    await panel.evaluate("ex.tool('tab_close',{})")
    print('PASS: delayed responses are readable in the same code call, binary bytes, cross-origin iframe and new task tab downloads.',flush=True)
    await code('await page.reload();');await click('#blob');assert (await status())[-1]['path']=='blob (3).txt'
    await click('#large');assert (await status())[-1]['status']=='failed'
    assert not any(f['name']=='large.txt' for f in await code('return await workspace.list();'))
    assert all([await d.failure() for d in native]),'Task downloads must not create Chrome Downloads duplicates'
    async with other.expect_download() as d:await other.locator('#file').click()
    assert (await d.value).suggested_filename=='file.txt'
    print('PASS: hooks survive navigation, size failures leave no partial files, unrelated tabs keep native downloads.',flush=True)
    # Start a long transfer, then stop without allowing partial workspace files.
    await page.evaluate("document.querySelector('#slow').click()")
    await asyncio.sleep(.3)
    in_progress=await panel.evaluate("bridge.request('downloads_status',{wait:false})")
    assert any(d['filename']=='slow.txt' and d['status']=='pending' for d in in_progress),in_progress
    stopped_at=time.monotonic()
    await panel.evaluate('''async()=>{controller.abort();ex.dispose();await bridge.request('downloads_stop',{},15000);await bridge.detach();}''')
    print('STOP SECONDS',time.monotonic()-stopped_at,flush=True)
    assert time.monotonic()-stopped_at<6
    assert not any(f['name']=='slow.txt' for f in await panel.evaluate('workspace.list()'))
    async with page.expect_download() as d:await page.locator('#blob').click()
    assert (await d.value).suggested_filename=='blob.txt'
    print('PASS: stop cancels incomplete writes and restores normal downloads/prototype behavior.',flush=True)
   finally:await context.close()
 await runner.cleanup()
if __name__=='__main__':asyncio.run(asyncio.wait_for(main(),180))
