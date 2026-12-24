"""Real extension -> WebSocket MCP -> Python Playwright -> extension CDP."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
from aiohttp import web
from playwright.async_api import async_playwright
from websockets.asyncio.server import serve
from venus_mcp.server import Service

ROOT = Path(__file__).resolve().parent.parent

async def main():
    app = web.Application()
    model_calls=[]
    async def model(request):
        body=await request.json();model_calls.append(body)
        batches=[ [('command',{'cmd':'echo runtime-ok'}),('browser_code',{'code':"return await page.title()"})], [('finished',{'content':'runtime complete'})] ]
        batch=batches[min(len(model_calls)-1,len(batches)-1)]
        return web.json_response({'choices':[{'message':{'role':'assistant','content':'<conclusion>Observed: fixture. Result: verified. Next: continue.</conclusion>','tool_calls':[{'id':f'model-{len(model_calls)}-{i}','type':'function','function':{'name':name,'arguments':json.dumps(args)}} for i,(name,args) in enumerate(batch)]}}],'usage':{'prompt_tokens':8000,'completion_tokens':100}})
    app.router.add_post('/v1/chat/completions',model)
    app.router.add_get('/', lambda r: web.Response(text=f'''<title>Local MCP test</title><main><label>Name<input id="name"></label><button onclick="document.querySelector('#result').textContent=document.querySelector('#name').value">Save</button><p id="result"></p><input id="upload" type="file"><a href="/download" download>Download</a><iframe src="/frame"></iframe><iframe id="cross" src="http://localhost:{r.url.port}/frame"></iframe><button onclick="confirm('Proceed?')">Confirm</button><table><tr style="font-weight:700"><td>Bold text</td></tr></table></main>''', content_type='text/html'))
    app.router.add_get('/frame', lambda r: web.Response(text='<label>Frame name<input></label>', content_type='text/html'))
    app.router.add_get('/download', lambda r: web.Response(body=b'local download contents', headers={'Content-Disposition':'attachment; filename=proof.txt'}))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, '127.0.0.1', 0)
    await site.start()
    url = f'http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/'
    with tempfile.TemporaryDirectory(prefix='venus-local-test-') as tmp:
        service = Service(Path(tmp)/'workspace', 'test-token-for-local-integration-only')
        async with serve(service.handle, '127.0.0.1', 0, max_size=32*1024*1024) as server:
            service.port = server.sockets[0].getsockname()[1]
            async with async_playwright() as p:
                browser = await p.chromium.launch_persistent_context(str(Path(tmp)/'profile'), executable_path=os.environ.get('VENUS_TEST_CHROME',None), headless=True, ignore_default_args=['--disable-extensions'], args=[f'--disable-extensions-except={ROOT}',f'--load-extension={ROOT}','--no-sandbox','--site-per-process'])
                try:
                    worker = browser.service_workers[0] if browser.service_workers else await browser.wait_for_event('serviceworker')
                    extension = worker.url.split('/')[2]
                    target = await browser.new_page()
                    # The test driver must not auto-dismiss dialogs owned by the extension.
                    target.on("dialog", lambda _: None)
                    await target.goto(url)
                    panel = await browser.new_page()
                    panel.on('console',lambda message: print(message.text,flush=True) if message.text.startswith('STAGE') else None)
                    panel.on('pageerror',lambda error: print('PANEL ERROR',error,flush=True))
                    await panel.goto(f'chrome-extension://{extension}/sidepanel.html')
                    await worker.evaluate('''async url=>{const tabs=await chrome.tabs.query({});await chrome.tabs.update(tabs.find(t=>t.url===url).id,{active:true});}''',url)
                    result = await panel.evaluate('''async settings=>{
                        const {BrowserBridge}=await import('./src/browser-bridge.js');
                        const {LocalMcpClient}=await import('./src/local-mcp.js');
                        const {LocalWorkspace}=await import('./src/local-workspace.js');
                        const {BrowserExecutor}=await import('./src/browser-executor.js');
                        const bridge=new BrowserBridge();const controller=new AbortController();
                        const local=new LocalMcpClient(settings,bridge,controller.signal);
                        const workspace=await new LocalWorkspace('integration',local).init();
                        const executor=new BrowserExecutor(bridge,workspace,controller.signal,local);
                        globalThis.testHarness={bridge,controller,local,workspace,executor};
                        const tab=await bridge.attachCurrentTab('integration');await executor.start(tab.targetId);
                        const snapshot=await executor.observation('snapshot');
                        const command=await executor.tool('command',{cmd:`python -c "from pathlib import Path; Path('upload.txt').write_text('created by command')"`});
                        const review=await executor.tool('review_file',{file_name:'upload.txt'});
                        if(!review.products[0].text.endsWith('created by command'))throw new Error('Missing review text');
                        const code=await executor.tool('browser_code',{code:"await page.get_by_label('Name', exact=True).fill('Python via MCP')\\nawait page.get_by_role('button', name='Save').click()\\nawait page.locator('#upload').set_input_files('upload.txt')\\nawait page.frame_locator('iframe').first.get_by_label('Frame name').fill('iframe works')\\nawait page.frame_locator('#cross').get_by_label('Frame name').fill('cross frame works')\\nreturn await page.locator('#result').inner_text()"});
                        console.log('STAGE Python UI and frames complete');
                        const again=await executor.tool('browser_code',{code:"return await page.get_by_label('Name', exact=True).input_value()"});
                        await executor.tool('browser_code',{code:"await page.get_by_role('link', name='Download').click()"});
                        const downloads=await executor.downloads();
                        console.log('STAGE download records '+JSON.stringify(downloads));
                        const downloaded=await executor.tool('command',{cmd:`python -c "from pathlib import Path; print(Path('proof.txt').read_text())"`});
                        console.log('STAGE download complete');
                        let dialogError='';
                        try {await executor.tool('browser_code',{code:"await page.get_by_role('button', name='Confirm', exact=True).click()\\nreturn 'should not reach'"});} catch(error) {dialogError=error.message;}
                        console.log('STAGE dialog interrupted');
                        const dialogs=await executor.observation('snapshot');
                        if(dialogs.metadata?.pending_dialogs?.length)await executor.tool('handle_dialog',{id:dialogs.metadata.pending_dialogs[0].id,accept:false,prompt_text:null});
                        return {snapshot,command,code,again,downloads,downloaded,dialogError,dialogs};
                    }''',{'localMcpUrl':f'ws://127.0.0.1:{service.port}/mcp','localMcpToken':service.token})
                    print('STAGE result',json.dumps({k:result[k] for k in ['code','again','downloads','dialogError','dialogs']},ensure_ascii=False),flush=True)
                    assert result['code']['value']=='Python via MCP'
                    assert result['again']['value']=='Python via MCP'
                    assert 'local download contents' in result['downloaded']['stdout']
                    assert '[frame_id=1]' in result['snapshot']['text']
                    assert 'font-weight=' in result['snapshot']['text']
                    assert '[frame_id=2]' in result['snapshot']['text']
                    assert 'Native browser dialog opened' in result['dialogError']
                    assert len(result['dialogs']['metadata']['pending_dialogs'])==1
                    runtime_result=await panel.evaluate('''async ({url,settings})=>{
                        const {RuntimeClient}=await import('./src/runtime-client.js');
                        const {store}=await import('./src/storage.js');
                        const h=testHarness;h.executor.dispose();h.local.close();await h.bridge.request('downloads_stop');
                        const runtime=new RuntimeClient();runtime.setBridge(h.bridge);
                        await runtime.runLocked({conversationId:'runtime-integration',runId:'runtime-1',task:'test local tools',targetId:h.executor.targetId,settings:{...settings,apiUrl:url+'v1/chat/completions',model:'mock',maxSteps:3,contextWindow:131072,contextOutputTokens:8192}},new AbortController().signal);
                        return await store.get('runtime-integration');
                    }''',{'url':url,'settings':{'localMcpUrl':f'ws://127.0.0.1:{service.port}/mcp','localMcpToken':service.token}})
                    assert runtime_result['status']=='completed',runtime_result.get('error')
                    assert len(model_calls)==2
                    assert any(t['function']['name']=='command' for t in model_calls[0]['tools'])
                    failures = [(r['name'], r['result'].get('error')) for t in runtime_result['turns']
                                for r in t['results'] if not r['ok']]
                    assert not failures, failures
                    assert model_calls[0]['parallel_tool_calls'] is False
                    assert model_calls[0]['messages'][1] == {'role':'user','content':'test local tools'}
                    replies = [json.loads(m['content']) for m in model_calls[1]['messages'] if m['role']=='tool']
                    assert [r['name'] for r in replies] == ['command','browser_code','snapshot']
                    assert replies[0]['result']['value'] == [{'type':'text','text':'runtime-ok','stream':'stdout'}]
                    assert 'runtime_state' in replies[-1]['result']
                    await panel.evaluate('async()=>{const h=testHarness;h.executor.dispose();h.local.close();await h.bridge.detach();}')
                    print('Local MCP integration passed',flush=True)
                finally:
                    await browser.close()
    await runner.cleanup()

if __name__=='__main__':
    asyncio.run(main())
