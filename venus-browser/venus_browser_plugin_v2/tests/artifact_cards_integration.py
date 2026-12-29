"""Real extension and local MCP: artifact cards, folder button, history and stop.

Only the OS file-manager launch is mocked, so this never opens desktop windows.
"""
import asyncio
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch
from aiohttp import web
from playwright.async_api import async_playwright, expect
from websockets.asyncio.server import serve
from venus_mcp.server import Service

ROOT = Path(__file__).resolve().parent.parent

async def main():
    calls = []
    def tool(name, args):
        return {'id': f'{name}-{len(calls)}', 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}
    async def model(request):
        calls.append(await request.json())
        if len(calls) in (2, 4):
            tools = [tool('finished', {'content':'已生成 [尽调报告](submit/交付/尽调报告.docx)，附表见 `appendix_6.pdf`。原始数据 `raw.json`。'})]
        else:
            if len(calls) == 1:
                code = "from pathlib import Path; Path('submit/交付').mkdir(parents=True,exist_ok=True); Path('submit/交付/尽调报告.docx').write_text('report v1'); Path('submit/generate.py').write_text('# generator')"
                code += "; [Path(f'submit/appendix_{i}.pdf').write_text('appendix') for i in range(7)]; Path('screenshots').mkdir(exist_ok=True); Path('screenshots/01.png').write_text('capture'); Path('raw.json').write_text('{}')"
            elif len(calls) == 3:
                code = "from pathlib import Path; Path('submit/交付/尽调报告.docx').write_text('report v2 updated'); Path('submit/summary.md').write_text('# Summary')"
            else:
                code = "from pathlib import Path; import time; Path('submit/partial.txt').write_text('partial result'); time.sleep(30)"
            tools = [tool('command', {'cmd': 'python -c '+json.dumps(code, ensure_ascii=False)})]
            if len(calls) in (1, 3):
                tools.insert(0, tool('create_plan', {'task':'生成测试文件' if len(calls)==1 else '更新测试报告'}))
        return web.json_response({'choices':[{'message':{'role':'assistant', 'content':'<conclusion>Observed: test. Result: file operation. Next: finish.</conclusion>', 'tool_calls':tools}}],
            'usage':{'prompt_tokens':8000, 'prompt_cache_hit_tokens':6000, 'prompt_cache_miss_tokens':2000, 'completion_tokens':100}})
    app = web.Application()
    app.router.add_post('/v1/chat/completions', model)
    app.router.add_get('/', lambda _: web.Response(text='<title>Artifact fixture</title><p>Test page</p>', content_type='text/html'))
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        site = web.TCPSite(runner, '127.0.0.1', 0)
        await site.start()
        url = f'http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/'
        with tempfile.TemporaryDirectory(prefix='venus-artifacts-') as tmp:
            service = Service(Path(tmp)/'workspace', 'test-token-artifact-integration-only')
            async with serve(service.handle, '127.0.0.1', 0) as server:
                service.port = server.sockets[0].getsockname()[1]
                async with async_playwright() as p:
                    browser = await p.chromium.launch_persistent_context(str(Path(tmp)/'profile'),
                        executable_path=os.environ.get('VENUS_TEST_CHROME','/home/yunzhu/.cache/ms-playwright/chromium-1187/chrome-linux/chrome'),
                        headless=True, viewport={'width':480,'height':1100}, ignore_default_args=['--disable-extensions'],
                        args=[f'--disable-extensions-except={ROOT}',f'--load-extension={ROOT}','--no-sandbox'])
                    try:
                        worker = browser.service_workers[0] if browser.service_workers else await browser.wait_for_event('serviceworker')
                        target = await browser.new_page()
                        await target.goto(url)
                        panel = await browser.new_page()
                        errors = []
                        panel.on('pageerror', lambda error: errors.append(str(error)))
                        await panel.goto(f'chrome-extension://{worker.url.split("/")[2]}/manifest.json')
                        await panel.evaluate('settings=>chrome.storage.local.set(settings)', {
                            'apiUrl':url+'v1/chat/completions','model':'mock','apiKey':'mock-only',
                            'localMcpUrl':f'ws://127.0.0.1:{service.port}/mcp','localMcpToken':service.token,
                            'controlPanelEnabled':False,'maxSteps':3})
                        await panel.goto(f'chrome-extension://{worker.url.split("/")[2]}/sidepanel.html')
                        async def ready():
                            await panel.locator('html[data-venus-ready="true"]').wait_for(state='attached')
                        async def start_task(index):
                            await worker.evaluate('async url=>{const tabs=await chrome.tabs.query({});await chrome.tabs.update(tabs.find(t=>t.url===url).id,{active:true});}',url)
                            await panel.evaluate('index=>{document.querySelector("#task-input").value="生成产物 "+index;document.querySelector("#run-task").click();}',index)
                        async def completed(index):
                            await panel.locator('.message.agent').nth(index-1).wait_for(state='attached')
                            await expect(panel.locator('#run-task')).to_be_enabled()
                            return panel.locator('.message.agent').nth(index-1)
                        await ready()
                        conversation = await panel.evaluate('async()=>{const {ConversationStore}=await import("./src/conversation-store.js");return new ConversationStore().getOrCreateActiveConversation();}')
                        directory = service.root/('task-'+conversation['id'])
                        directory.mkdir(exist_ok=True)
                        (directory/'submit').mkdir(exist_ok=True)
                        (directory/'submit/unchanged.pdf').write_text('existing input')
                        await start_task(1)
                        first = await completed(1)
                        cards = first.locator('.artifact-card')
                        assert await cards.count() == 9
                        await expect(first.locator('.artifact-heading')).to_have_text('本次产物 · 9')
                        assert await cards.evaluate_all("rows=>rows.every(row=>row.dataset.path.startsWith('submit/'))")
                        assert (directory/'raw.json').exists() and (directory/'screenshots/01.png').exists()
                        assert await first.locator('.artifact-card:visible').count() == 5
                        expected=['submit/交付/尽调报告.docx','submit/appendix_6.pdf','submit/appendix_0.pdf','submit/appendix_1.pdf','submit/appendix_2.pdf']
                        assert await first.locator('.artifact-primary .artifact-card').evaluate_all('(rows)=>rows.map(row=>row.dataset.path)') == expected
                        report = first.locator('.artifact-card[data-path="submit/交付/尽调报告.docx"]')
                        assert '新生成' in await report.inner_text()
                        assert 'Word 文档' in await report.inner_text()
                        assert not await first.locator('.artifact-others').evaluate('(element)=>element.open')
                        assert 'unchanged.pdf' not in await first.locator('.artifact-section').inner_text()
                        assert 'plan.json' not in await first.locator('.artifact-section').inner_text()
                        assert await first.get_by_role('button', name='下载副本').count() == 0
                        await first.locator('.artifact-others > summary').click()
                        search=first.get_by_role('searchbox',name='搜索本次全部产物')
                        await search.fill('raw.json')
                        await expect(first.locator('.artifact-card:visible')).to_have_count(0)
                        await search.fill('generate.py')
                        await expect(first.locator('.artifact-card:visible')).to_have_count(1)
                        await expect(first.locator('.artifact-card[data-path="submit/generate.py"]')).to_be_visible()
                        await search.fill('not-a-file')
                        await expect(first.locator('.artifact-card:visible')).to_have_count(0)
                        await expect(first.locator('.artifact-search-status')).to_have_text('没有匹配的文件')
                        await search.fill('appendix_6.pdf')
                        await expect(first.locator('.artifact-card:visible')).to_have_count(1)
                        await expect(first.locator('.artifact-card[data-path="submit/appendix_6.pdf"]')).to_be_visible()
                        await first.locator('.artifact-others > summary').click()
                        await expect(first.locator('.artifact-card:visible')).to_have_count(5)
                        assert not await first.locator('.artifact-process').evaluate('(element)=>element.open')
                        with patch('venus_mcp.artifacts.platform.system',return_value='Windows'), patch('venus_mcp.artifacts.os.startfile',create=True) as launch:
                            launch.assert_not_called()
                            await report.get_by_role('button').click()
                            await expect(report.locator('.artifact-status')).to_have_text('已请求打开文件夹')
                            launch.assert_called_once_with(str(directory/'submit/交付'))
                        with patch('venus_mcp.artifacts.platform.system',return_value='Windows'), patch('venus_mcp.artifacts.os.startfile',create=True) as launch:
                            await first.get_by_role('button',name='打开任务文件夹',exact=True).click()
                            await expect(first.locator('.artifact-section > .artifact-status')).to_have_text('已请求打开文件夹')
                            launch.assert_called_once_with(str(directory))
                        await panel.reload()
                        await ready()
                        first = panel.locator('.message.agent').first
                        assert await first.locator('.artifact-card').count() == 9
                        assert await first.locator('.artifact-primary .artifact-card').evaluate_all('(rows)=>rows.map(row=>row.dataset.path)') == expected
                        assert await first.locator('.artifact-card:visible').count() == 5
                        await first.locator('.artifact-section').scroll_into_view_if_needed()
                        await panel.screenshot(path='/tmp/venus-artifact-cards.png')
                        await start_task(2)
                        second = await completed(2)
                        # Same conversation after a reload, with a fresh plan for the second task.
                        plan=json.loads((directory/'plan.json').read_text(encoding='utf-8'))
                        assert plan['root']['task']=='更新测试报告' and plan['revision']==1
                        archive,=(directory/'.tmp/plans').glob('*.json')
                        assert json.loads(archive.read_text(encoding='utf-8'))['root']['task']=='生成测试文件'
                        assert 'Plan exists' not in str(calls[3]['messages'])
                        assert await second.locator('.artifact-card').count() == 2
                        assert '已更新' in await second.locator('.artifact-card[data-path="submit/交付/尽调报告.docx"]').inner_text()
                        assert '新生成' in await second.locator('.artifact-card[data-path="submit/summary.md"]').inner_text()
                        (directory/'submit/summary.md').unlink()
                        await panel.reload()
                        await ready()
                        missing = panel.locator('.message.agent').nth(1).locator('.artifact-card[data-path="submit/summary.md"]')
                        await expect(missing.locator('.artifact-status')).to_contain_text('文件已移动或删除')
                        with patch('venus_mcp.artifacts.platform.system',return_value='Windows'), patch('venus_mcp.artifacts.os.startfile',create=True) as launch:
                            await missing.get_by_role('button').click()
                            await expect(missing.locator('.artifact-status')).to_contain_text('无法打开其所在文件夹')
                            launch.assert_not_called()
                        await start_task(3)
                        for _ in range(200):
                            if (directory/'submit/partial.txt').exists():break
                            await asyncio.sleep(.05)
                        assert (directory/'submit/partial.txt').exists()
                        await panel.evaluate('document.querySelector("#stop-task").click()')
                        partial = panel.locator('.message.system .artifact-card[data-path="submit/partial.txt"]')
                        await partial.wait_for(state='attached')
                        await expect(panel.locator('#run-task')).to_be_enabled()
                        assert '新生成' in await partial.inner_text()
                        assert not errors, errors
                        assert len(calls) == 5
                        print('Artifact ranking, five-card limit, folding, search, folder buttons, history, missing file and stop passed.',flush=True)
                    finally:
                        await browser.close()
    finally:
        await runner.cleanup()

if __name__ == '__main__':
    asyncio.run(main())
