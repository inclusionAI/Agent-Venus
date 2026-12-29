"""Real UI/MCP cancellation, with Chrome's global onDetach event simulated.

The test actually detaches Chrome's debugger; explicit API detach does not fire
onDetach, so the user-cancellation notification is delivered by the fixture.
"""
import asyncio
import json
import os
from pathlib import Path
import tempfile
from aiohttp import web
from playwright.async_api import async_playwright, expect
from websockets.asyncio.server import serve
from venus_mcp.server import Service

ROOT = Path(__file__).resolve().parent.parent


async def main():
    mode = 'cdp'
    calls = []
    worker = None

    async def model(request):
        calls.append(await request.json())
        if mode == 'cdp':
            await worker.evaluate('globalThis.blockScreenshot=true')
            name, args = 'screenshot', {}
        elif mode == 'command':
            code = "from pathlib import Path; import time; Path('partial.txt').write_text('partial'); time.sleep(30); Path('late.txt').write_text('must not run')"
            name, args = 'command', {'cmd': 'python -c '+json.dumps(code)}
        else:
            name, args = 'finished', {'content': '手动继续成功'}
        return web.json_response({'choices': [{'message': {'role': 'assistant', 'content': 'Fixture',
            'tool_calls': [{'id': f'call-{len(calls)}', 'type': 'function', 'function': {
                'name': name, 'arguments': json.dumps(args)}}]}}],
            'usage': {'prompt_tokens': 1000, 'completion_tokens': 10}})

    app = web.Application()
    app.router.add_post('/v1/chat/completions', model)
    app.router.add_get('/', lambda _: web.Response(text='<title>Cancel fixture</title><p>Task page</p>',content_type='text/html'))
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        site = web.TCPSite(runner, '127.0.0.1', 0)
        await site.start()
        url = f'http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/'
        with tempfile.TemporaryDirectory(prefix='venus-cancel-') as tmp:
            service = Service(Path(tmp)/'workspace', 'test-token-cancel-only')
            async with serve(service.handle, '127.0.0.1', 0) as server:
                service.port = server.sockets[0].getsockname()[1]
                async with async_playwright() as p:
                    browser = await p.chromium.launch_persistent_context(str(Path(tmp)/'profile'),
                        executable_path=os.environ.get('VENUS_TEST_CHROME','/home/yunzhu/.cache/ms-playwright/chromium-1187/chrome-linux/chrome'),
                        headless=os.environ.get('VENUS_TEST_HEADED')!='1',ignore_default_args=['--disable-extensions'],
                        args=[f'--disable-extensions-except={ROOT}',f'--load-extension={ROOT}','--no-sandbox'])
                    try:
                        worker = browser.service_workers[0] if browser.service_workers else await browser.wait_for_event('serviceworker')
                        target = await browser.new_page()
                        await target.goto(url)
                        panel = await browser.new_page()
                        extension=worker.url.split('/')[2]
                        await panel.goto(f'chrome-extension://{extension}/manifest.json')
                        await worker.evaluate('''()=>{
                            globalThis.detachListeners=new Set();globalThis.ownedTabs=new Set();globalThis.attachCount=0;
                            const add=chrome.debugger.onDetach.addListener.bind(chrome.debugger.onDetach);
                            const remove=chrome.debugger.onDetach.removeListener.bind(chrome.debugger.onDetach);
                            chrome.debugger.onDetach.addListener=fn=>{detachListeners.add(fn);add(fn);};
                            chrome.debugger.onDetach.removeListener=fn=>{detachListeners.delete(fn);remove(fn);};
                            const attach=chrome.debugger.attach.bind(chrome.debugger);
                            chrome.debugger.attach=async(source,version)=>{await attach(source,version);ownedTabs.add(source.tabId);attachCount++;};
                            const send=chrome.debugger.sendCommand.bind(chrome.debugger);
                            chrome.debugger.sendCommand=(source,method,params)=>{
                                if(blockScreenshot&&method==='Page.captureScreenshot') {
                                    globalThis.blockScreenshot=false;globalThis.screenshotBlocked=true;
                                    return new Promise(resolve=>{globalThis.releaseScreenshot=()=>resolve({});});
                                }
                                return send(source,method,params);
                            };
                            globalThis.blockScreenshot=false;globalThis.screenshotBlocked=false;
                            globalThis.cancelDebugger=async()=>{
                                const tabs=[...ownedTabs];ownedTabs.clear();
                                for(const tabId of tabs)await chrome.debugger.detach({tabId});
                                for(const tabId of tabs)for(const fn of detachListeners)fn({tabId},'canceled_by_user');
                            };
                        }''')
                        # The other window stays outside the task's owned tabs.
                        other = await worker.evaluate('async url=>chrome.windows.create({url,focused:false})',url+'?other')
                        errors=[]
                        panel.on('pageerror',lambda error:errors.append(str(error)))
                        await panel.evaluate('settings=>chrome.storage.local.set(settings)',{
                            'apiUrl':url+'v1/chat/completions','model':'mock','apiKey':'mock-only',
                            'localMcpUrl':f'ws://127.0.0.1:{service.port}/mcp','localMcpToken':service.token,
                            'controlPanelEnabled':False,'maxSteps':3})
                        await panel.goto(f'chrome-extension://{extension}/sidepanel.html')
                        await panel.locator('html[data-venus-ready="true"]').wait_for(state='attached')
                        conversation=await panel.evaluate('async()=>{const {ConversationStore}=await import("./src/conversation-store.js");return new ConversationStore().getOrCreateActiveConversation();}')
                        directory=service.root/('task-'+conversation['id'])

                        async def start_task():
                            await worker.evaluate('''async url=>{
                                const tab=(await chrome.tabs.query({})).find(tab=>tab.url===url);
                                await chrome.windows.update(tab.windowId,{focused:true});
                                await chrome.tabs.update(tab.id,{active:true});
                            }''',url)
                            await panel.evaluate('()=>{document.querySelector("#task-input").value="测试取消";document.querySelector("#run-task").click();}')

                        for index, kind in enumerate(['cdp','command']):
                            mode=kind
                            await start_task()
                            for _ in range(200):
                                pending=await worker.evaluate('screenshotBlocked') if kind=='cdp' else (directory/'partial.txt').exists()
                                if pending:break
                                await asyncio.sleep(.05)
                            assert pending,kind
                            assert await worker.evaluate('ownedTabs.size')==1
                            assert other['tabs'][0]['id'] not in await worker.evaluate('[...ownedTabs]')
                            before=await worker.evaluate('attachCount')
                            started=asyncio.get_running_loop().time()
                            await worker.evaluate('cancelDebugger()')
                            failure=panel.locator('.message.error').nth(index)
                            await expect(failure).to_contain_text('已取消 Chrome 调试',timeout=10000)
                            await expect(panel.locator('#run-task')).to_be_enabled(timeout=10000)
                            await expect(panel.locator('#status-label')).to_have_text('已停止')
                            assert asyncio.get_running_loop().time()-started<10
                            assert await worker.evaluate('attachCount')==before
                            if kind=='cdp':
                                # Late replies must not revive the cancelled run.
                                await worker.evaluate('releaseScreenshot()')
                            else:
                                await expect(failure.locator('.artifact-card[data-path="partial.txt"]')).to_be_visible()
                                assert not service.locks[str(directory)].locked()
                                assert not (directory/'late.txt').exists()
                            assert len(calls)==index+1,calls
                            print(f'{kind}: cancellation rendered and input restored without automatic reattachment',flush=True)
                        mode='finish'
                        await start_task()
                        await expect(panel.locator('.message.agent')).to_contain_text('手动继续成功')
                        await expect(panel.locator('#run-task')).to_be_enabled()
                        assert len(calls)==3
                        assert not errors,errors
                        print('Pending CDP, MCP process cancellation, artifacts, unrelated window isolation and manual resume passed.',flush=True)
                    finally:
                        await browser.close()
    finally:
        await runner.cleanup()


if __name__ == '__main__':
    asyncio.run(main())
