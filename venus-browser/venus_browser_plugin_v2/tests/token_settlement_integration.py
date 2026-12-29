"""Real extension UI: settlement, persisted continuation and truncated-response billing."""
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
    calls = []
    release_stream = asyncio.Event()
    async def model(request):
        calls.append(await request.json())
        if len(calls) == 6:
            # A partial command from a length-limited SSE response must never run.
            tool = {'index': 0, 'id': 'discarded', 'type': 'function',
                    'function': {'name': 'command', 'arguments': '{"cmd":"partial-command'}}
            chunk = {'choices': [{'index': 0, 'delta': {'tool_calls': [tool]}, 'finish_reason': 'length'}]}
            return web.Response(text=f'data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n', content_type='text/event-stream')
        if len(calls) == 7:
            # Some providers send DONE without usage and keep the response open.
            stream = web.StreamResponse(headers={'Content-Type': 'text/event-stream'})
            await stream.prepare(request)
            tool = {'index': 0, 'id': 'finish-4', 'type': 'function',
                    'function': {'name': 'finished', 'arguments': '{"content":"无用量任务完成"}'}}
            chunk = {'choices': [{'index': 0, 'delta': {'tool_calls': [tool]}, 'finish_reason': 'tool_calls'}]}
            await stream.write(f'data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n'.encode())
            await release_stream.wait()
            return stream
        return web.json_response({
            'choices': [{'message': {'role': 'assistant', 'content': '<conclusion>Observed: test. Result: verified. Next: finish.</conclusion>',
                'tool_calls': [{'id': f'finish-{len(calls)}', 'type': 'function', 'function': {'name': 'finished', 'arguments': '{"content":"结算验证完成"}'}}]},
                'finish_reason': 'length' if 3 <= len(calls) <= 5 else 'tool_calls'}],
            'usage': {'prompt_tokens': 8000, 'prompt_cache_hit_tokens': 6000, 'prompt_cache_miss_tokens': 2000, 'completion_tokens': 100}})
    app = web.Application()
    app.router.add_post('/v1/chat/completions', model)
    app.router.add_get('/', lambda _: web.Response(text='<title>Settlement fixture</title><p>Test page</p>', content_type='text/html'))
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        site = web.TCPSite(runner, '127.0.0.1', 0)
        await site.start()
        url = f'http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/'
        with tempfile.TemporaryDirectory(prefix='venus-settlement-') as tmp:
            service = Service(Path(tmp)/'workspace', 'test-token-settlement-integration')
            async with serve(service.handle, '127.0.0.1', 0) as server:
                service.port = server.sockets[0].getsockname()[1]
                async with async_playwright() as p:
                    browser = await p.chromium.launch_persistent_context(str(Path(tmp)/'profile'),
                        executable_path=os.environ.get('VENUS_TEST_CHROME', '/home/yunzhu/.cache/ms-playwright/chromium-1187/chrome-linux/chrome'),
                        headless=True, viewport={'width': 480, 'height': 1050}, ignore_default_args=['--disable-extensions'],
                        args=[f'--disable-extensions-except={ROOT}', f'--load-extension={ROOT}', '--no-sandbox'])
                    try:
                        worker = browser.service_workers[0] if browser.service_workers else await browser.wait_for_event('serviceworker')
                        target = await browser.new_page()
                        await target.goto(url)
                        panel = await browser.new_page()
                        errors = []
                        panel.on('pageerror', lambda error: errors.append(str(error)))
                        await panel.goto(f'chrome-extension://{worker.url.split("/")[2]}/manifest.json')
                        await panel.evaluate('settings=>chrome.storage.local.set(settings)', {
                            'apiUrl': url+'v1/chat/completions', 'model': 'deepseek-flash', 'apiKey': 'mock-only',
                            'localMcpUrl': f'ws://127.0.0.1:{service.port}/mcp', 'localMcpToken': service.token,
                            'controlPanelEnabled': False, 'maxSteps': 2})
                        await panel.goto(f'chrome-extension://{worker.url.split("/")[2]}/sidepanel.html')
                        async def ready():
                            await panel.locator('html[data-venus-ready="true"]').wait_for(state='attached')
                        async def run_task(index, selector):
                            await worker.evaluate('async url=>{const tabs=await chrome.tabs.query({});await chrome.tabs.update(tabs.find(t=>t.url===url).id,{active:true});}', url)
                            await panel.evaluate('index=>{document.querySelector("#task-input").value="验证结算 "+index;document.querySelector("#run-task").click();}', index)
                            await panel.locator(selector).nth(index-1 if index < 3 else 0).wait_for(state='attached')
                            await expect(panel.locator('#run-task')).to_be_enabled()
                            return await panel.locator(selector).last.inner_text()
                        await ready()
                        first = await run_task(1, '.message.agent')
                        assert '输入（缓存命中）：6,000 token' in first, first
                        assert '输入（缓存未命中）：2,000 token' in first, first
                        assert '输出：100 token' in first, first
                        assert '当前上下文 token：8,000' in first, first
                        assert '预估总成本：¥' in first, first
                        await panel.reload()
                        await ready()
                        assert first == await panel.locator('.message.agent').last.inner_text()
                        second = await run_task(2, '.message.agent')
                        assert calls[1]['messages'][1:]==[
                            {'role':'user','content':'验证结算 1'},
                            {'role':'assistant','content':'结算验证完成'},
                            {'role':'user','content':'验证结算 2'}]
                        assert '会话累计\n输入（缓存命中）：12,000 token' in second, second
                        assert '输入（缓存未命中）：4,000 token' in second, second
                        assert '输出：200 token' in second, second
                        assert second.count('输入（缓存命中）：6,000 token') == 1, second
                        await panel.screenshot(path='/tmp/venus-token-settlement.png')
                        third = await run_task(3, '.message.error')
                        assert '模型输出被截断' in third and '连续 3 次' in third, third
                        assert '会话累计\n输入（缓存命中）：30,000 token' in third, third
                        assert '输出：300 token' in third, third
                        assert '输出：500 token' in third, third
                        state = await panel.evaluate('''async()=>{
                            const {ConversationStore}=await import('./src/conversation-store.js');
                            const {store}=await import('./src/storage.js');
                            const {usageCost}=await import('./src/token-usage.js');
                            const conversation=await new ConversationStore().getOrCreateActiveConversation();
                            const state=await store.get(conversation.id);
                            return {cost:usageCost(state.totalUsage),usage:state.totalUsage};
                        }''')
                        assert f'¥{state["cost"]["minimum"]:.6f}' in third, third
                        assert state['usage']['peak']['requests'] + state['usage']['offPeak']['requests'] == 5
                        await panel.locator('#clear-chat').evaluate('el=>el.click()')
                        await expect(panel.locator('#status-label')).to_have_text('新会话')
                        fourth = await asyncio.wait_for(run_task(4, '.message.agent'), timeout=5)
                        release_stream.set()
                        assert '无用量任务完成' in fourth, fourth
                        assert fourth.count('无法估算成本') == 1, fourth
                        assert 'DeepSeek Flash' not in fourth and '当前上下文 token' not in fourth, fourth
                        assert await panel.locator('.message.error').count() == 0
                        assert not errors, errors
                        assert len(calls) == 7
                        assert calls[5]['messages'][1:]==[{'role':'user','content':'验证结算 4'}]
                        assert calls[6]['messages'][:-1] == calls[5]['messages']
                        assert 'output limit' in calls[6]['messages'][-1]['content']
                        assert 'partial-command' not in str(calls[6])
                        assert all(body.get('chat_template_kwargs') == {'thinking': True} for body in calls)
                        print('Settlement UI, reload, continuation, error billing and SSE without usage passed.', flush=True)
                    finally:
                        release_stream.set()
                        await browser.close()
    finally:
        await runner.cleanup()

if __name__ == '__main__':
    asyncio.run(main())
