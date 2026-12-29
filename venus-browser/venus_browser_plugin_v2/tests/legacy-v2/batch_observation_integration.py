"""Real Chrome timeout: trailing snapshot runs, intermediate actions remain skipped."""
import asyncio,json,os,tempfile
from pathlib import Path
from aiohttp import web
from playwright.async_api import async_playwright
from integration import until
ROOT=Path(__file__).resolve().parent.parent
async def main():
 calls=[];url=''
 async def model(request):
  body=await request.json();calls.append(body);i=len(calls)
  if i==1:tools=[('browser_code',{'code':f"await page.goto({json.dumps(url+'/destination')}, {{waitUntil:'domcontentloaded'}}); await page.waitForTimeout(3500); return page.url();"}),('click',{'point':[20,20]})]
  else:tools=[('finished',{'content':'recovery complete'})]
  return web.json_response({'choices':[{'message':{'role':'assistant','content':'<conclusion>Observed: local fixture. Result: inspect results. Next: continue.</conclusion>','tool_calls':[{'id':f'{i}-{j}','type':'function','function':{'name':name,'arguments':json.dumps(args)}} for j,(name,args) in enumerate(tools)]}}],'usage':{'prompt_tokens':1,'completion_tokens':1}})
 async def page(request):return web.Response(text='<title>Recovery destination</title><main><h1>Fresh destination content</h1><button>Continue here</button></main>',content_type='text/html')
 app=web.Application();app.router.add_post('/v1/chat/completions',model);app.router.add_get('/destination',page)
 runner=web.AppRunner(app);await runner.setup();site=web.TCPSite(runner,'127.0.0.1',0);await site.start();url=f'http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}'
 try:
  with tempfile.TemporaryDirectory(prefix='venus-recovery-chrome-') as profile:
   async with async_playwright() as p:
    context=await p.chromium.launch_persistent_context(profile,executable_path=os.environ.get('VENUS_TEST_CHROME','/home/yunzhu/.cache/ms-playwright/chromium-1187/chrome-linux/chrome'),headless=True,ignore_default_args=['--disable-extensions'],args=[f'--disable-extensions-except={ROOT}',f'--load-extension={ROOT}','--no-sandbox'])
    try:
     worker=context.service_workers[0] if context.service_workers else await context.wait_for_event('serviceworker');await until(worker,"Boolean(chrome.storage?.local && chrome.runtime?.id)")
     await worker.evaluate("""async url=>{
       await chrome.storage.local.set({apiUrl:url+'/v1',model:'fixture',maxSteps:3,temperature:0,controlPanelEnabled:false});
       await chrome.storage.session.set({apiKey:'test-key'});
       const original=chrome.debugger.sendCommand.bind(chrome.debugger);globalThis.captureCalls=0;
       chrome.debugger.sendCommand=async function(source,method,params){
         if(method==='Page.captureScreenshot' && ++globalThis.captureCalls===2)throw new Error('The request is not allowed by the user agent or the platform in the current context.');
         return original(source,method,params);
       };
     }""",url)
     target=await context.new_page();await target.set_content('<title>Recovery start</title><p>Blank-like start</p>')
     panel=await context.new_page();await panel.goto('chrome-extension://'+worker.url.split('/')[2]+'/sidepanel.html');await until(panel,"document.documentElement.dataset.venusReady==='true'")
     await worker.evaluate("async()=>{const tabs=await chrome.tabs.query({});await chrome.tabs.update(tabs.find(t=>t.title==='Recovery start').id,{active:true});}")
     await panel.locator('#task-input').fill('Navigate and recover');await panel.locator('#run-task').evaluate('(el)=>el.click()')
     try:await until(panel,"document.querySelector('#messages').textContent.includes('recovery complete')",30)
     except TimeoutError:
      print('STATUS',await panel.locator('#status-label').inner_text());print((await panel.locator('#messages').inner_text())[-3000:]);raise
     assert len(calls)==2,len(calls)
     current=json.loads(calls[1]['messages'][-1]['content'][0]['text'])
     assert 'JavaScript execution timed out' in current['feedback'],current
     assert 'Recovery screenshot failed' not in current['feedback'],current
     results=[json.loads(m['content']) for m in calls[1]['messages'] if m['role']=='tool']
     assert results[1]['status']=='skipped',results
     assert results[2]['ok'] is True,results
     assert current['observation']['url']==url+'/destination',current
     assert 'Fresh destination content' in json.dumps(calls[1]['messages'][-1]),current
     assert not any(c['type']=='image_url' for c in calls[1]['messages'][-1]['content'])
     assert await target.title()=='Recovery destination'
     assert await worker.evaluate('globalThis.captureCalls')==1
     print('PASS: actual navigation timeout; intervening click skipped; trailing automatic snapshot executes and reaches model; original error retained; no redundant recovery screenshot.',flush=True)
    finally:await context.close()
 finally:await runner.cleanup()
asyncio.run(main())
