"""Chrome/MCP background navigation, Python actions, tab selection and screenshots.

A separate Chrome window represents the user's foreground workspace. macOS
Space switching still requires validation on a physical Mac.
"""
import asyncio
import base64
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
    app.router.add_get('/{page}', lambda r: web.Response(text=f'''<title>{r.match_info['page']}</title>
        <h1>{r.match_info['page']}</h1><label>Name<input id="name"></label>
        <button onclick="document.querySelector('#result').textContent=document.querySelector('#name').value">Save</button>
        <p id="result"></p><a href="/popup" target="_blank">Popup</a>
        <button onclick="window.open('/script-popup');window.focus()">Script popup</button>
        <form method="post" action="/posted" target="_blank"><input name="value" value="preserve POST"><button>Submit form</button></form>
        ''',content_type='text/html'))
    async def posted(request):
        data = await request.post()
        return web.Response(text=f'<title>posted</title><p>{data["value"]}</p>',content_type='text/html')
    app.router.add_post('/posted',posted)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        site = web.TCPSite(runner,'127.0.0.1',0)
        await site.start()
        url = f'http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}'
        with tempfile.TemporaryDirectory(prefix='venus-background-browser-') as tmp:
            service = Service(Path(tmp)/'workspace','test-token-background-browser-only')
            async with serve(service.handle,'127.0.0.1',0,max_size=32*1024*1024) as server:
                service.port = server.sockets[0].getsockname()[1]
                async with async_playwright() as p:
                    browser = await p.chromium.launch_persistent_context(str(Path(tmp)/'profile'),
                        executable_path=os.environ.get('VENUS_TEST_CHROME','/home/yunzhu/.cache/ms-playwright/chromium-1187/chrome-linux/chrome'),
                        headless=os.environ.get('VENUS_TEST_HEADED')!='1',ignore_default_args=['--disable-extensions'],
                        args=[f'--disable-extensions-except={ROOT}',f'--load-extension={ROOT}','--no-sandbox'])
                    try:
                        worker = browser.service_workers[0] if browser.service_workers else await browser.wait_for_event('serviceworker')
                        target = await browser.new_page()
                        await target.goto(url+'/original')
                        panel = await browser.new_page()
                        await panel.goto(f'chrome-extension://{worker.url.split("/")[2]}/manifest.json')
                        settings={'localMcpUrl':f'ws://127.0.0.1:{service.port}/mcp','localMcpToken':service.token,'controlPanelEnabled':False}
                        await panel.evaluate('settings=>chrome.storage.local.set(settings)',settings)
                        await panel.goto(f'chrome-extension://{worker.url.split("/")[2]}/sidepanel.html')
                        await panel.locator('html[data-venus-ready="true"]').wait_for(state='attached')
                        await worker.evaluate('async url=>{const tabs=await chrome.tabs.query({});await chrome.tabs.update(tabs.find(t=>t.url===url).id,{active:true});}',url+'/original')
                        await panel.evaluate('''async settings=>{
                            const {BrowserBridge}=await import('./src/browser-bridge.js');
                            const {LocalMcpClient}=await import('./src/local-mcp.js');
                            const {LocalWorkspace}=await import('./src/local-workspace.js');
                            const {BrowserExecutor}=await import('./src/browser-executor.js');
                            const bridge=new BrowserBridge(), controller=new AbortController();
                            const local=new LocalMcpClient(settings,bridge,controller.signal);
                            const workspace=await new LocalWorkspace('background',local).init();
                            const executor=new BrowserExecutor(bridge,workspace,controller.signal,local);
                            const tab=await bridge.attachCurrentTab('background test');await executor.start(tab.targetId);
                            globalThis.h={bridge,local,executor};
                        }''',settings)
                        guard = await worker.evaluate('''async url=>{
                            const win=await chrome.windows.create({url,focused:true});
                            const [tab]=await chrome.tabs.query({windowId:win.id,active:true});
                            globalThis.nativeFocusCalls=[];globalThis.activationEvents=[];
                            const send=chrome.debugger.sendCommand.bind(chrome.debugger);
                            chrome.debugger.sendCommand=async(source,method,params)=>{
                                if(['Page.bringToFront','Target.activateTarget'].includes(method))nativeFocusCalls.push(method);
                                return send(source,method,params);
                            };
                            chrome.tabs.onActivated.addListener(event=>activationEvents.push(event));
                            return {windowId:win.id,tabId:tab.id,focusedWindows:(await chrome.windows.getAll()).filter(w=>w.focused).map(w=>w.id)};
                        }''',url+'/user-work')
                        if os.environ.get('VENUS_TEST_HEADED')=='1':
                            assert guard['focusedWindows']==[guard['windowId']],guard
                        async def assert_background(stage):
                            state=await worker.evaluate('''async()=>({windows:await chrome.windows.getAll(),activeTabs:await chrome.tabs.query({active:true}),focus:nativeFocusCalls,activations:activationEvents})''')
                            focused=[window['id'] for window in state['windows'] if window['focused']]
                            # Headless Chromium can report both windows as focused;
                            # preserve the baseline rather than inventing OS focus.
                            assert focused==guard['focusedWindows'],(stage,state)
                            assert any(tab['id']==guard['tabId'] for tab in state['activeTabs']),(stage,state)
                            assert not state['focus'],(stage,state)
                            assert all(event['windowId']!=guard['windowId'] for event in state['activations']),(stage,state)
                        # Legacy visibilitychange used to detach the debugger here.
                        await panel.evaluate('h.bridge.setPanelVisibility(false)')
                        result=await panel.evaluate('''async url=>h.executor.tool('browser_code',{code:
                            `await page.goto(${JSON.stringify(url+'/navigated')})\nawait page.get_by_label('Name', exact=True).fill('background works')\nawait page.get_by_role('button', name='Save').click()\nreturn await page.locator('#result').inner_text()`})''',url)
                        assert result['value']=='background works',result
                        await assert_background('navigation and Python input')
                        await panel.evaluate('url=>h.executor.tool("launch",{url})',url+'/new-background-tab')
                        await assert_background('launch')
                        result=await panel.evaluate('h.executor.tool("browser_code",{code:"return await page.title()"})')
                        assert result['value']=='new-background-tab',result
                        await panel.evaluate('h.executor.tool("tab_select",{index:0})')
                        await panel.evaluate('h.executor.command("Page.bringToFront")')
                        await panel.evaluate('h.executor.command("Target.activateTarget",{targetId:h.executor.targetId})')
                        await assert_background('selection and forwarded activation requests')
                        screenshot=await panel.evaluate('h.executor.observation("screenshot")')
                        image=base64.b64decode(screenshot['image'].split(',',1)[1])
                        assert len(image)>2000
                        Path('/tmp/venus-background-task.jpg').write_bytes(image)
                        snapshot=await panel.evaluate('h.executor.observation("snapshot")')
                        assert 'background works' in snapshot['text'],snapshot
                        await assert_background('screenshots and snapshot')
                        await panel.evaluate('h.executor.tool("tab_select",{index:1})')
                        await panel.evaluate('h.executor.tool("tab_close",{})')
                        await assert_background('closing a background task tab')
                        await panel.evaluate('h.executor.tool("browser_code",{code:"await page.get_by_role(\'link\', name=\'Popup\').click()"})')
                        await worker.evaluate('''async url=>{
                            for(let n=0;n<100;n++) {
                                if((await chrome.tabs.query({})).some(t=>t.url===url))return;
                                await new Promise(resolve=>setTimeout(resolve,50));
                            }
                            throw new Error('Background popup was not created');
                        }''',url+'/popup')
                        await assert_background('target=_blank popup')
                        await panel.evaluate('h.executor.tool("tab_select",{index:1})')
                        result=await panel.evaluate('h.executor.tool("browser_code",{code:"await page.get_by_label(\'Name\', exact=True).fill(\'popup works\')\\nreturn await page.get_by_label(\'Name\', exact=True).input_value()"})')
                        assert result['value']=='popup works',result
                        await assert_background('select and interact with intercepted popup')
                        await panel.evaluate('h.executor.tool("browser_code",{code:"await page.get_by_role(\'button\', name=\'Script popup\', exact=True).click()"})')
                        await worker.evaluate('''async url=>{
                            for(let n=0;n<100;n++) {
                                if((await chrome.tabs.query({})).some(t=>t.url===url))return;
                                await new Promise(resolve=>setTimeout(resolve,50));
                            }
                            throw new Error('Script popup was not created');
                        }''',url+'/script-popup')
                        await assert_background('window.open and window.focus')
                        await panel.evaluate('h.executor.tool("browser_code",{code:"await page.get_by_role(\'button\', name=\'Submit form\', exact=True).click()"})')
                        result=await panel.evaluate('h.executor.tool("browser_code",{code:"return await page.locator(\'body\').inner_text()"})')
                        assert 'preserve POST' in result['value'],result
                        await assert_background('POST target=_blank stays in the task tab')
                        await panel.evaluate('async()=>{h.executor.dispose();h.local.close();await h.bridge.detach();}')
                        assert await target.evaluate('typeof window.__venusQuietTabs')=='undefined'
                        await target.goto(url+'/after-stop')
                        assert await target.evaluate('typeof window.__venusQuietTabs')=='undefined'
                        async with browser.expect_page() as opened:
                            await target.evaluate("document.querySelector('a').click()")
                        normal_popup=await opened.value
                        await normal_popup.wait_for_load_state()
                        assert normal_popup.url==url+'/popup'
                        # Explicit debugger.detach does not emit onDetach. Model
                        # Chrome's cancellation event after dropping the real CDP
                        # connection, then exercise the scripting cleanup fallback.
                        await panel.evaluate('''async url=>{
                            const {ExtensionCDP}=await import('./src/cdp-bridge.js');
                            const tab=(await chrome.tabs.query({})).find(tab=>tab.url===url);
                            globalThis.detachTest=new ExtensionCDP({emit(){}});
                            await detachTest.start(tab.id);
                            await chrome.debugger.detach({tabId:tab.id});
                            detachTest.detached({tabId:tab.id},'canceled_by_user');
                        }''',url+'/after-stop')
                        await target.wait_for_function('typeof window.__venusQuietTabs === "undefined"')
                        await panel.evaluate('detachTest.dispose()')
                        print('Background navigation, Python actions, tab/popup selection, POST, screenshot, hidden-panel continuation, cleanup and simulated debugger cancellation passed.',flush=True)
                    finally:
                        await browser.close()
    finally:
        await runner.cleanup()

if __name__=='__main__':
    asyncio.run(main())
