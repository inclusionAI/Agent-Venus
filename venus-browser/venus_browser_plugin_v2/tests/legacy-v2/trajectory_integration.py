"""Real Chrome: settings persistence and before-action JPEG pixels in task workspace."""
import asyncio, base64, io, json, os, tempfile
from pathlib import Path
from aiohttp import web
from PIL import Image
from playwright.async_api import async_playwright
from integration import until
ROOT=Path(__file__).resolve().parent.parent

async def main():
 calls=[]
 async def model(request):
  calls.append(await request.json())
  tools=[('browser_code',{'code':"await page.evaluate(() => {document.body.style.background='rgb(0, 0, 255)';}); return 'blue';"}),('finished',{'content':f'trajectory done {len(calls)}'})]
  return web.json_response({'choices':[{'message':{'role':'assistant','content':'<conclusion>Observed: color fixture. Result: ready. Next: change color.</conclusion>','tool_calls':[{'id':f'call-{len(calls)}-{i}','type':'function','function':{'name':name,'arguments':json.dumps(args)}} for i,(name,args) in enumerate(tools)]}}],'usage':{'prompt_tokens':1,'completion_tokens':1}})
 async def fixture(request):
  return web.Response(text='<html><head><title>Trajectory fixture</title></head><body style="margin:0;background:rgb(255,0,0)">fixture</body></html>',content_type='text/html')
 app=web.Application();app.router.add_post('/v1/chat/completions',model);app.router.add_get('/',fixture)
 runner=web.AppRunner(app);await runner.setup();site=web.TCPSite(runner,'127.0.0.1',0);await site.start();port=site._server.sockets[0].getsockname()[1];url=f'http://127.0.0.1:{port}'
 try:
  with tempfile.TemporaryDirectory(prefix='venus-trajectory-chrome-') as profile:
   async with async_playwright() as p:
    context=await p.chromium.launch_persistent_context(profile,executable_path=os.environ.get('VENUS_TEST_CHROME','/home/yunzhu/.cache/ms-playwright/chromium-1187/chrome-linux/chrome'),headless=True,ignore_default_args=['--disable-extensions'],args=[f'--disable-extensions-except={ROOT}',f'--load-extension={ROOT}','--no-sandbox'],viewport={'width':900,'height':700})
    try:
     worker=context.service_workers[0] if context.service_workers else await context.wait_for_event('serviceworker')
     await until(worker,"Boolean(chrome.storage?.local && chrome.runtime?.id)")
     await worker.evaluate("url=>chrome.storage.local.set({apiUrl:url+'/v1',model:'fixture',maxSteps:3,temperature:0,controlPanelEnabled:false})",url)
     await worker.evaluate("chrome.storage.session.set({apiKey:'test-key'})")
     target=await context.new_page();await target.goto(url)
     panel=await context.new_page();await panel.goto('chrome-extension://'+worker.url.split('/')[2]+'/sidepanel.html')
     await until(panel,"document.documentElement.dataset.venusReady==='true'")
     assert not await panel.locator('#save-action-screenshots').is_checked()
     await panel.evaluate("document.querySelector('#settings-panel').classList.remove('collapsed')")
     await panel.locator('#save-action-screenshots').check()
     await until(panel,"chrome.storage.local.get('saveActionScreenshots').then(x=>x.saveActionScreenshots===true)")
     await panel.reload();await until(panel,"document.documentElement.dataset.venusReady==='true'")
     assert await panel.locator('#save-action-screenshots').is_checked()
     async def submit(task,done):
      await worker.evaluate("async()=>{const tabs=await chrome.tabs.query({});await chrome.tabs.update(tabs.find(t=>t.title==='Trajectory fixture').id,{active:true});}")
      await panel.locator('#task-input').fill(task)
      await panel.locator('#run-task').evaluate('(el)=>el.click()')
      try:
       await until(panel,f"document.querySelector('#messages').textContent.includes('{done}')",30)
      except TimeoutError:
       print('STATUS',await panel.locator('#status-label').inner_text(),flush=True)
       print('MESSAGES',(await panel.locator('#messages').inner_text())[-3000:],flush=True)
       print('FEEDBACK',await panel.locator('#settings-feedback').inner_text(),flush=True)
       raise
      await until(panel,"!document.querySelector('#run-task').disabled")
     await submit('Change fixture color','trajectory done 1')
     async def images():
      return await panel.evaluate("""async()=>{
       const {store}=await import('./src/storage.js');const {Workspace,base64}=await import('./src/workspace.js');
       const db=await store.db();const states=await new Promise((resolve,reject)=>{const r=db.transaction('states').objectStore('states').getAll();r.onsuccess=()=>resolve(r.result);r.onerror=()=>reject(r.error);});
       const state=states.find(s=>s?.turns?.length);const root=await navigator.storage.getDirectory();
       const dir=await root.getDirectoryHandle(state.workspaceLocation.name);const files=await dir.getDirectoryHandle('trajectory');const output=[];
       for await(const handle of files.values()){const f=await handle.getFile();output.push({name:f.name,data:base64(new Uint8Array(await f.arrayBuffer()))});}
       return output.sort((a,b)=>a.name.localeCompare(b.name));
      }""")
     saved=await images();assert len(saved)==2,saved
     for i,item in enumerate(saved):
      assert item['name'].startswith(f'step-0001-action-0{i+1}-before-')
      img=Image.open(io.BytesIO(base64.b64decode(item['data']))).convert('RGB')
      r,g,b=img.getpixel((100,100))
      assert (r>220 and b<30) if i==0 else (b>220 and r<30),(item['name'],(r,g,b))
     assert 'trajectory/step-0001-action-01' in await panel.locator('#messages').inner_text()
     await panel.evaluate("document.querySelector('#settings-panel').classList.remove('collapsed')")
     await panel.locator('#save-action-screenshots').uncheck()
     await until(panel,"chrome.storage.local.get('saveActionScreenshots').then(x=>x.saveActionScreenshots===false)")
     await submit('Repeat with screenshots disabled','trajectory done 2')
     assert await images()==saved,'Disabled setting wrote or changed trajectory files'
     print('PASS: toggle persisted across reload; JPEG before action 1 is red, before action 2 is blue; task directory and UI paths correct; disabling preserves existing files and adds none.',flush=True)
    finally:await context.close()
 finally:await runner.cleanup()

asyncio.run(main())
