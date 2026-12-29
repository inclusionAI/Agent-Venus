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
from venus_mcp.site_skills import SiteSkillStore
from venus_mcp.skill_merging import LESSON_FIELDS

ROOT = Path(__file__).resolve().parent.parent

async def main():
    app = web.Application()
    model_calls, auxiliary = [], []
    async def model(request):
        body=await request.json()
        if not body.get('tools'):
            prompt=body['messages'][0]['content']
            data=json.loads(body['messages'][1]['content'])
            auxiliary.append(prompt[:32])
            if 'Maintain structured working memory' in prompt:
                assert 'V verification risk' in prompt
                if data['task']=='核对刚才的标题':
                    assert data['previous']['V1']['evidence']==['run:runtime-1:step:1']
                    assert data['trajectory'][0]['step']==1
                    result={'operations':[dict(op='delete',id='V1',reason='step:1 checked the record title')]}
                else:
                    result={'operations':[
                        dict(op='add',type='P',content='Verified the local title',evidence=['step:1']),
                        dict(op='add',type='V',content='Recheck whether the title identifies the intended record.',evidence=['step:1'])]}
            elif 'merge_skills, the second stage' in prompt:
                item,=data['candidates']
                existing=[row['id'] for row in data['existing_skill']['lessons']]
                result={'updates':[dict(lesson={k:item[k] for k in LESSON_FIELDS},candidate_ids=[item['id']],
                                        merge_ids=existing,relation='supports')], 'discarded_candidates':[]}
            elif 'candidates' in data:
                result={'lessons':data['candidates']}
            else:
                seqs=[m['seq'] for m in data['messages'] if m.get('action_kind') in ('browser.code','cli.command')]
                result={'lessons':[dict(site='VenusFixture',site_caption='本地 MCP 测试页面',
                    title='核对页面标题',when='打开测试页面后',do='调用 page.title() 读取标题',
                    avoid='重复打开同一页面',check='确认标题与预期一致',evidence=seqs,confidence='observed',
                    importance_score=65,estimated_steps_saved=2,importance_reason='核对标题可以减少重复导航。')]}
            return web.json_response({'choices':[{'message':{'role':'assistant','content':json.dumps(result)}}],
                                      'usage':{'prompt_tokens':300,'completion_tokens':50}})
        model_calls.append(body)
        batches=[
            [('create_plan',{'task':'Verify title','execution_mode':'sequential'}),
             ('command',{'cmd':'echo runtime-ok'}),('browser_code',{'code':"return await page.title()"})],
            [('update_plan',{'operations':[{'op':'update_node','node_id':'n1','status':'completed'}],
                             'experience':'通过核对页面标题避免重复导航。'})],
            [('finished',{'content':'runtime complete'})],
            [('finished',{'content':'short answer'})],
            [('create_plan',{'task':'Check again'}),('browser_code',{'code':'return await page.title()'})],
            [('update_plan',{'operations':[{'op':'update_node','node_id':'n1','status':'completed'}],'experience':''})],
            [('finished',{'content':'verified'})]]
        batch=batches[min(len(model_calls)-1,len(batches)-1)]
        # Exercise the plan gate above 66% of the default window and below the pressure threshold.
        prompt_tokens = 175000 if batch[0][0] == 'update_plan' else 8000
        return web.json_response({'choices':[{'message':{'role':'assistant','content':'<conclusion>Observed: fixture. Result: verified. Next: continue.</conclusion>','tool_calls':[{'id':f'model-{len(model_calls)}-{i}','type':'function','function':{'name':name,'arguments':json.dumps(args)}} for i,(name,args) in enumerate(batch)]}}],'usage':{'prompt_tokens':prompt_tokens,'completion_tokens':100}})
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
        service.catalog=SiteSkillStore(Path(tmp)/'skills')
        async with serve(service.handle, '127.0.0.1', 0, max_size=32*1024*1024) as server:
            service.port = server.sockets[0].getsockname()[1]
            async with async_playwright() as p:
                browser = await p.chromium.launch_persistent_context(str(Path(tmp)/'profile'), executable_path=os.environ.get('VENUS_TEST_CHROME','/home/yunzhu/.cache/ms-playwright/chromium-1187/chrome-linux/chrome'), headless=True, ignore_default_args=['--disable-extensions'], args=[f'--disable-extensions-except={ROOT}',f'--load-extension={ROOT}','--no-sandbox','--site-per-process'])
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
                        const path='scripts/lookup.py';
                        const saved=await executor.tool('browser_code',{code:"return params['key']",script_path:path,params:{key:'one'}});
                        const loaded=await executor.tool('browser_code',{script_path:path,params:{key:'two'}});
                        if(saved.value!=='one'||loaded.value!=='two'||saved.metadata.script_sha256!==loaded.metadata.script_sha256)
                          throw new Error('Workspace script replay failed');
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
                    assert result['code']['metadata']['page_changed'] is True
                    assert result['again']['metadata']['page_changed'] is False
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
                        await runtime.runLocked({conversationId:'runtime-integration',runId:'runtime-1',task:'test local tools',targetId:h.executor.targetId,settings:{...settings,apiUrl:url+'v1/chat/completions',model:'mock',maxSteps:3}},new AbortController().signal);
                        return await store.get('runtime-integration');
                    }''',{'url':url,'settings':{'localMcpUrl':f'ws://127.0.0.1:{service.port}/mcp','localMcpToken':service.token}})
                    assert runtime_result['status']=='completed',runtime_result.get('error')
                    assert len(model_calls)==3
                    assert len(auxiliary)==1, auxiliary
                    assert 'check open @V risks' in model_calls[0]['messages'][0]['content']
                    assert any('<working_memory ' in str(m['content']) and 'Verified the local title' in str(m['content'])
                               and '@V1 Recheck whether the title' in str(m['content'])
                               for m in model_calls[2]['messages'])
                    assert all(t['function']['name'] not in {'search_skills', 'load_skills'}
                               for request in model_calls for t in request['tools'])
                    assert not list((Path(tmp)/'skills').glob('*/knowledge.json'))
                    assert any(t['function']['name']=='command' for t in model_calls[0]['tools'])
                    failures = [(r['name'], r['result'].get('error')) for t in runtime_result['turns']
                                for r in t['results'] if not r['ok']]
                    assert not failures, failures
                    assert model_calls[0]['parallel_tool_calls'] is False
                    assert model_calls[0]['messages'][1] == {'role':'user','content':'test local tools'}
                    replies = [json.loads(m['content']) for m in model_calls[1]['messages'] if m['role']=='tool']
                    assert [r['name'] for r in replies] == ['create_plan','command','browser_code']
                    assert replies[1]['result']['value'] == [{'type':'text','text':'runtime-ok','stream':'stdout'}]
                    assert 'runtime_state' in replies[-1]['result']
                    await panel.evaluate('''async settings=>{
                        const {RuntimeClient}=await import('./src/runtime-client.js');
                        const h=testHarness,runtime=new RuntimeClient();runtime.setBridge(h.bridge);
                        for(const [conversationId,runId,task] of [
                          ['runtime-integration','runtime-2','简短追问'],
                          ['runtime-integration','runtime-3','核对刚才的标题'],
                          ['other-conversation','runtime-4','fresh']
                        ]) {
                          await h.bridge.request('downloads_stop');
                          await runtime.runLocked({conversationId,runId,task,targetId:h.executor.targetId,
                            settings:{...settings,model:'mock',maxSteps:3}},new AbortController().signal);
                        }
                    }''',dict(apiUrl=url+'v1/chat/completions',localMcpUrl=f'ws://127.0.0.1:{service.port}/mcp',
                             localMcpToken=service.token))
                    assert len(model_calls)==8 and len(auxiliary)==2
                    follow=model_calls[3]['messages'][1:]
                    assert [m['role'] for m in follow]==['user','assistant','user','user']
                    assert [m['content'] for m in follow[:2]]==['test local tools','runtime complete']
                    assert '@V1 Recheck' in follow[2]['content'] and follow[-1]['content']=='简短追问'
                    assert 'runtime-ok' not in str(follow) and 'tool_calls' not in str(follow)
                    assert '@V1 Recheck' in str(model_calls[4]['messages']) and 'short answer' in str(model_calls[4]['messages'])
                    assert '@V1 Recheck' not in str(model_calls[6]['messages'])
                    assert model_calls[7]['messages'][1:]==[{'role':'user','content':'fresh'}]
                    await panel.evaluate('async()=>{const h=testHarness;h.executor.dispose();h.local.close();await h.bridge.detach();}')
                    await panel.evaluate("""async settings=>{
                        await chrome.storage.local.set(settings);
                        const {renderSkillReview}=await import('./src/skill-review.js');
                        renderSkillReview(document.body,'runtime-integration','runtime-1');
                    }""",dict(apiUrl=url+'v1/chat/completions',model='mock',
                              localMcpUrl=f'ws://127.0.0.1:{service.port}/mcp',localMcpToken=service.token))
                    button=panel.locator('.skill-review button').last
                    await button.click()
                    await panel.wait_for_function("""()=>['重新复盘','重试复盘'].includes(document.querySelector('.skill-review button').textContent)""")
                    notice=await panel.locator('.skill-review').last.inner_text()
                    assert '已写入技能库' in notice and 'venusfixture' in notice, (notice,auxiliary)
                    assert len(auxiliary)==5, auxiliary
                    assert '核对页面标题' in (Path(tmp)/'skills/venusfixture/SKILL.md').read_text(encoding='utf-8')
                    await panel.evaluate("""async()=>{
                        const {learnRun}=await import('./src/skill-review.js');
                        const {LocalMcpClient}=await import('./src/local-mcp.js');
                        const {loadSettings}=await import('./src/settings.js');
                        await learnRun('runtime-integration','runtime-1',()=>{});
                        const local=new LocalMcpClient(await loadSettings());
                        try {
                          const info=await local.workspace('new-task','info');
                          if(!info.skills)throw new Error('Newly learned skills were not discovered');
                          const search=await local.workspace('new-task','search_skills',{step:1,runId:'other',queries:['页面标题']});
                          const id=search.products[0].value[0].matches[0].id;
                          const loaded=await local.workspace('new-task','load_skills',{step:2,runId:'other',ids:[id]});
                          if(!loaded.products[0].text.includes('核对页面标题'))throw new Error('Missing learned lesson');
                        } finally {local.close();}
                    }""")
                    assert len(auxiliary)==5
                    assert await button.is_enabled() and await button.inner_text() == '重新复盘'
                    await button.click()
                    await panel.wait_for_function("""()=>document.querySelector('.skill-review button').textContent==='重新复盘'""")
                    assert len(auxiliary)==8
                    assert '合并后技能库无变化' in await panel.locator('.skill-review').last.inner_text()
                    assert '审核保留 1 条' in await panel.locator('.skill-review details div').last.text_content()
                    knowledge=json.loads((Path(tmp)/'skills/venusfixture/knowledge.json').read_text())
                    lesson,=knowledge['lessons']
                    assert lesson['occurrence_count']==1 and len(lesson['evidence'])==1
                    print('Local MCP integration passed',flush=True)
                finally:
                    await browser.close()
    await runner.cleanup()

if __name__=='__main__':
    asyncio.run(main())
