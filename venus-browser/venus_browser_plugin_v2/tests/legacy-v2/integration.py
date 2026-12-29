"""Test driver only: real Chromium + extension, deterministic mock model.
The installed extension uses no Python/Node service or native messaging host.
"""
import asyncio,json,os,tempfile
from pathlib import Path
from aiohttp import web
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parent.parent
async def until(page,expression,seconds=30):
 for _ in range(seconds*10):
  if await page.evaluate(expression):return
  await asyncio.sleep(.1)
 raise TimeoutError(expression)
async def main():
 calls=[];batches=[]
 async def model(request):
  body=await request.json();calls.append(body);index=len(calls)-1
  batch=batches[min(index,len(batches)-1)]
  print('MODEL',index+1,[x[0] for x in batch],flush=True)
  tools=[{'id':f'call_{index}_{i}','type':'function','function':{'name':name,'arguments':json.dumps(args)}} for i,(name,args) in enumerate(batch)]
  # Exercise SSE responses end-to-end, including split tool argument chunks.
  response=web.StreamResponse(headers={'Content-Type':'text/event-stream'});await response.prepare(request)
  async def emit(value):await response.write(('data: '+json.dumps(value)+'\n\n').encode())
  await emit({'choices':[{'delta':{'content':'<conclusion>Observed: local test page. Result: testing. Next: execute verified test steps.</conclusion>'}}]})
  for i,t in enumerate(tools):
   a=t['function']['arguments'];cut=len(a)//2
   await emit({'choices':[{'delta':{'tool_calls':[{'index':i,'id':t['id'],'type':'function','function':{'name':t['function']['name'],'arguments':a[:cut]}}]}}]})
   await emit({'choices':[{'delta':{'tool_calls':[{'index':i,'function':{'arguments':a[cut:]}}]}}]})
  await emit({'choices':[{'delta':{},'finish_reason':'tool_calls'}],'usage':{'prompt_tokens':100,'completion_tokens':50}})
  await response.write(b'data: [DONE]\n\n');await response.write_eof();return response
 async def target_page(request):
  return web.Response(text=f'''<!doctype html><title>Venus JS integration</title>
<label>Name<input id="name"></label><button onclick="document.querySelector('#result').textContent=document.querySelector('#name').value; document.body.dataset.trusted=event.isTrusted">Save</button><p id="result"></p>
<label>Upload<input id="upload" type="file"></label><select id="kind"><option value="a">Alpha</option><option value="b">Beta</option></select><label><input id="checked" type="checkbox">Agree</label>
<a href="/download" download>Download</a><iframe id="same" src="/frame"></iframe><iframe id="cross" src="http://localhost:{port}/frame"></iframe><div id="shadow"></div>
<script>document.querySelector('#shadow').attachShadow({{mode:'open'}}).innerHTML='<label>Shadow name<input id="shadow-name"></label>';</script>''',content_type='text/html')
 app=web.Application();app.router.add_post('/v1/chat/completions',model);app.router.add_get('/',target_page)
 app.router.add_get('/frame',lambda r:web.Response(text='<label>Frame name<input id="frame-name"></label><button onclick="document.body.dataset.clicked=event.isTrusted">Frame save</button>',content_type='text/html'))
 app.router.add_get('/download',lambda r:web.Response(body=b'file from download',headers={'Content-Disposition':'attachment; filename=download.txt','Content-Type':'text/plain'}))
 runner=web.AppRunner(app);await runner.setup();site=web.TCPSite(runner,'127.0.0.1',0);await site.start();port=site._server.sockets[0].getsockname()[1];url=f'http://127.0.0.1:{port}'
 batches.extend([
  [('create_plan',{'task':'Complete integration','children':[{'task':'Fill and verify browser and files'}]})],
  [('browser_code',{'code':'''await page.getByLabel('Name', {exact:true}).fill('Venus JS');
await page.getByRole('button', {name:'Save',exact:true}).click();
await workspace.writeText('proof.txt', 'hello from JavaScript');
await page.locator('#upload').setInputFiles('proof.txt');
await page.locator('#kind').selectOption({label:'Beta'});
await page.getByLabel('Agree').check();
await page.getByLabel('Shadow name').fill('shadow ok');
await page.frameLocator('#same').getByLabel('Frame name').fill('same frame');
await page.frameLocator('#same').getByRole('button',{name:'Frame save'}).click();
await page.frameLocator('#cross').getByLabel('Frame name').fill('cross frame');
await page.frameLocator('#cross').getByRole('button',{name:'Frame save'}).click();
return await page.locator('#result').innerText();'''})],
  [('browser_code',{'code':f"await workspace.download('{url}/download','download.txt'); return await workspace.readText('download.txt');"}),('review_file',{'file_name':'proof.txt'}),('save_as_pdf',{'filename':'page.pdf'}),('launch',{'url':url+'/frame'}),('snapshot',{})],
  [('tab_close',{}),('update_plan',{'operations':[{'op':'update_node','node_id':'n2','status':'completed','result':'verified','evidence':[{'ref':url,'summary':'UI and files verified'}]}]}),('finished',{'content':'integration complete'})],
  [('browser_code',{'code':"return {text: await workspace.readText('proof.txt'), files:await workspace.list()};"}),('finished',{'content':'followup complete'})],
  [('browser_code',{'code':"await page.waitForTimeout(10000); await workspace.writeText('should-not-exist.txt','bad');"}),('snapshot',{})]
 ])
 with tempfile.TemporaryDirectory(prefix='venus-js-test-') as tmp:
  async with async_playwright() as p:
   context=await p.chromium.launch_persistent_context(tmp,executable_path=os.environ.get('VENUS_TEST_CHROME','/home/yunzhu/.cache/ms-playwright/chromium-1187/chrome-linux/chrome'),headless=True,ignore_default_args=['--disable-extensions'],args=[f'--disable-extensions-except={ROOT}',f'--load-extension={ROOT}','--no-sandbox','--site-per-process'],viewport={'width':1280,'height':900})
   try:
    worker=context.service_workers[0] if context.service_workers else await context.wait_for_event('serviceworker');extension_id=worker.url.split('/')[2]
    await until(worker,"Boolean(chrome.storage?.local && chrome.runtime?.id)")
    worker.on('console',lambda msg:print('WORKER',msg.text[:400],flush=True) if msg.type=='error' else None)
    await worker.evaluate('''async url=>{await chrome.storage.local.set({apiUrl:url+'/v1/chat/completions',model:'test',maxSteps:8,temperature:0});await chrome.storage.session.set({apiKey:'test-key'});}''',url)
    target=await context.new_page();await target.goto(url)
    panel=await context.new_page();panel.on('pageerror',lambda e:print('PANEL ERROR',e,flush=True));panel.on('console',lambda m:print('PANEL',m.text[:800],flush=True) if m.type=='error' else None)
    await panel.goto(f'chrome-extension://{extension_id}/sidepanel.html');await until(panel,"document.documentElement.dataset.venusReady==='true'")
    async def activate():await worker.evaluate('''async url=>{const tabs=await chrome.tabs.query({});await chrome.tabs.update(tabs.find(t=>t.url===url).id,{active:true});}''',target.url)
    async def submit(text):
     await activate();await panel.evaluate("text=>{document.querySelector('#task-input').value=text;document.querySelector('#run-task').click();}",text)
    await submit('Fill and verify the test form and create files')
    for _ in range(100):
     await asyncio.sleep(.3)
     status=await panel.locator('#status-label').inner_text()
     if status in ['任务完成','运行出错','运行失败','无法启动任务']:break
    print('STATUS',status,flush=True)
    if status!='任务完成':
     print((await panel.locator('#messages').inner_text())[-7000:],flush=True)
     print('STATE',await panel.evaluate("async()=>{const {store}=await import('./src/storage.js');const db=await store.db();return await new Promise(r=>{const q=db.transaction('states').objectStore('states').getAll();q.onsuccess=()=>r(q.result.map(s=>({status:s.status,error:s.error,turns:s.turns})));});}"),flush=True)
    assert status=='任务完成'
    failures=await panel.evaluate("async()=>{const {store}=await import('./src/storage.js');const db=await store.db();return await new Promise(r=>{const q=db.transaction('states').objectStore('states').getAll();q.onsuccess=()=>r(q.result.flatMap(s=>s.turns.flatMap(t=>t.results.filter(x=>!x.ok))));});}")
    assert not failures, failures
    assert await target.locator('#result').inner_text()=='Venus JS'
    assert await target.locator('body').get_attribute('data-trusted')=='true'
    assert await target.locator('#upload').evaluate('(e)=>e.files[0].name')=='proof.txt'
    assert await target.locator('#kind').input_value()=='b'
    assert await target.locator('#checked').is_checked()
    assert await target.locator('#shadow-name').input_value()=='shadow ok'
    for frame,expected in [('#same','same frame'),('#cross','cross frame')]:
     assert await target.frame_locator(frame).locator('#frame-name').input_value()==expected
     assert await target.frame_locator(frame).locator('body').get_attribute('data-clicked')=='true'
    assert len(calls)==4
    for request in calls[1:3]:
     history=request['messages']
     automatic=[c for m in history if m.get('role')=='assistant' for c in m.get('tool_calls',[]) if c['id'].startswith('auto_snapshot_')]
     assert automatic, 'Missing automatic snapshot in native tool history'
     for call in automatic:
      assert call['function']['name']=='snapshot'
      assert sum(m.get('tool_call_id')==call['id'] for m in history)==1
     assert any('page_observation' in part.get('text','') for m in history if isinstance(m.get('content'),list) for part in m['content'])
    transcript=await panel.locator('#messages').inner_text()
    assert 'STEP 1.2' in transcript and 'STEP 2.2' in transcript and transcript.count('browser.snapshot({})')>=2
    print('PASS: missing observations automatically create snapshot actions, UI cards and replayable tool-result pairs.',flush=True)
    async def check_step_groups():
     groups=await panel.locator('.step-card').evaluate_all("""cards=>cards.map(card=>({
       label:card.querySelector('.step-header').textContent,
       tools:card.querySelectorAll('.step-tool').length,
       conclusions:card.querySelectorAll('.step-think').length,
       last:card.lastElementChild.className,
       repeated:card.textContent.split('Observed: local test page.').length-1,
       colors:[...card.querySelectorAll('.step-tool')].map(t=>getComputedStyle(t).backgroundColor)
     }))""")
     assert [g['label'] for g in groups]==['STEP 1','STEP 2','STEP 3','STEP 4'],groups
     assert [g['tools'] for g in groups]==[2,2,5,3],groups
     assert all(g['conclusions']==1 and g['last']=='step-think' and g['repeated']==1 for g in groups),groups
     assert all(len(set(g['colors']))==g['tools'] for g in groups),groups
    await check_step_groups()
    print('PASS: tools grouped by step with separate pastel colors and one conclusion at the bottom.',flush=True)
    artifacts=await panel.evaluate("""async()=>{const root=await navigator.storage.getDirectory();for await(const dir of root.values()){if(dir.kind!=='directory')continue;const read=async name=>(await (await dir.getFileHandle(name)).getFile()).text();return {proof:await read('proof.txt'),download:await read('download.txt'),plan:JSON.parse(await read('plan.json')),pdf:(await read('page.pdf')).slice(0,4)};}}""")
    assert artifacts['proof']=='hello from JavaScript';assert artifacts['download']=='file from download';assert artifacts['pdf']=='%PDF';assert artifacts['plan']['root']['status']=='completed' 
    assert all(t['function']['name']!='command' for t in calls[0]['tools'])
    assert 'Python Playwright' not in json.dumps(calls[0]['messages'])
    assert any(m['role']=='tool' for m in calls[1]['messages'])
    print('PASS: real extension harness, SSE, JS locators, trusted input, same/cross-origin frames, shadow DOM, files, upload, PDF, tabs and plans.',flush=True)
    await until(panel,"!document.querySelector('#run-task').disabled")
    await panel.reload();await until(panel,"document.documentElement.dataset.venusReady==='true'")
    assert 'integration complete' in await panel.locator('#messages').inner_text()
    await check_step_groups()
    await submit('Read the file from the previous task');await until(panel,"document.querySelector('#messages').textContent.includes('followup complete')")
    assert len(calls)==5
    assert any(m.get('tool_call_id')=='call_1_0' for m in calls[4]['messages'])
    print('PASS: sidebar reload, persisted transcript and native tool history continuation.',flush=True)
    await until(panel,"!document.querySelector('#run-task').disabled")
    await submit('Run slow code')
    await until(panel,"document.querySelector('#status-label').textContent.includes('正在执行 browser.code')")
    await asyncio.sleep(.3);await panel.evaluate("document.querySelector('#stop-task').click()")
    await until(panel,"document.querySelector('#status-label').textContent==='已停止'")
    await until(panel,"!document.querySelector('#run-task').disabled")
    result=await panel.evaluate('''async()=>{const {store}=await import('./src/storage.js');const db=await store.db();const states=await new Promise(r=>{const q=db.transaction('states').objectStore('states').getAll();q.onsuccess=()=>r(q.result);});const s=states[0];return {status:s.status,steps:s.turns.map(t=>t.step),last:s.turns.at(-1)};}''')
    assert result['status']=='stopped';assert result['steps']==[1,2,3,4,5,6]
    assert result['last']['results'][0]['ok'] is False
    await worker.evaluate('''async url=>{const tabs=await chrome.tabs.query({});const tabId=tabs.find(t=>t.url===url).id;await chrome.debugger.attach({tabId},'1.3');await chrome.debugger.detach({tabId});}''',target.url)
    # Infinite generated JS is confined to a disposable worker; no UI freeze.
    timed=await panel.evaluate('''async()=>{const {CodeRunner}=await import('./src/code-runner.js');const start=Date.now();try{await new CodeRunner().run('while(true){}',()=>{},new AbortController().signal,400);return false;}catch(e){return /timed out/.test(e.message)&&Date.now()-start<3000;}}''')
    assert timed
    await asyncio.sleep(.2)
    absent=await panel.evaluate("""async()=>{const root=await navigator.storage.getDirectory();for await(const dir of root.values()){if(dir.kind!=='directory')continue;try{await dir.getFileHandle('should-not-exist.txt');return false;}catch(e){if(e.name!=='NotFoundError')throw e;}}return true;}""")
    assert absent
    print('PASS: cancellation, partial-effect reporting, debugger release, and infinite-code timeout without freezing panel.',flush=True)
    batches.extend([
      [('browser_code',{'code':"throw new Error('intentional failure');"}),('browser_code',{'code':"await workspace.writeText('skipped.txt','bad');"}),('finished',{'content':'must not finish'})],
      [('call_user',{'content':'failure observed'})]
    ])
    await submit('Test failed batch')
    await until(panel,"document.querySelector('#messages').textContent.includes('failure observed')")
    assert len(calls)==8
    feedback=[m for m in calls[7]['messages'] if m.get('tool_call_id','').startswith('call_6_')]
    assert len(feedback)==3 and all(json.loads(m['content'])['ok'] is False for m in feedback)
    results=[json.loads(m['content']) for m in feedback]
    assert results[0]['error']=='intentional failure'
    assert all(r['status']=='skipped' and r['executed'] is False for r in results[1:])
    assert all(r['error']=='Not executed: browser_code: intentional failure' for r in results[1:])
    assert await panel.get_by_text('未执行（本批次已中止）',exact=True).count()>=2
    await until(panel,"!document.querySelector('#run-task').disabled")
    await activate()
    checks=await panel.evaluate("""async()=>{
      const {BrowserBridge}=await import('./src/browser-bridge.js');
      const {BrowserExecutor}=await import('./src/browser-executor.js');
      const {CodeRunner}=await import('./src/code-runner.js');
      const {Workspace}=await import('./src/workspace.js');const {store}=await import('./src/storage.js');
      const db=await store.db();const id=await new Promise(r=>{const q=db.transaction('states').objectStore('states').getAllKeys();q.onsuccess=()=>r(q.result[0]);});
      const workspace=await new Workspace(id).init();const browser=new BrowserBridge();const controller=new AbortController();
      const ex=new BrowserExecutor(browser,workspace,controller.signal);
      try {
        const tab=await browser.attachCurrentTab('edge cases');await ex.start(tab.targetId);
        const observation=await ex.tool('snapshot',{});
        const option={ref:await ex.evaluate('document.querySelector("#kind").getAttribute("data-browser-venus-ref")')};
        await ex.rpc({scope:'page',method:'reload',args:[]});
        let stale=false;try{await ex.tool('select_dropdown',{ref:option.ref,val:'a'});}catch(e){stale=/Stale|refresh the snapshot/.test(e.message);}
        let timed=false;try{await ex.runCode("await page.waitForTimeout(1500); await workspace.writeText('late.txt','bad');",200);}catch(e){timed=/timed out/.test(e.message);}
        await new Promise(r=>setTimeout(r,1700));
        const files=await workspace.list();
        const result=await ex.tool('browser_code',{code:"return {title:await page.title(), chrome:typeof chrome, process:typeof process};"});
        return {stale,timed,noLateFile:!files.some(f=>['late.txt','skipped.txt'].includes(f.name)),result};
      }finally{controller.abort();ex.dispose();await browser.detach();}
    }""")
    assert checks['stale'] and checks['timed'] and checks['noLateFile'],checks
    assert checks['result']['value']['chrome']=='undefined' and checks['result']['value']['process']=='undefined',checks
    assert checks['result']['value']['title']=='Venus JS integration',checks
    print('PASS: failed batch skips later actions, waiting-user terminal, stale-ref rejection, RPC timeout cancels delayed writes, and sandbox cannot access Chrome/Node globals.',flush=True)
   finally:await context.close()
 await runner.cleanup()
if __name__=='__main__':asyncio.run(asyncio.wait_for(main(),180))
