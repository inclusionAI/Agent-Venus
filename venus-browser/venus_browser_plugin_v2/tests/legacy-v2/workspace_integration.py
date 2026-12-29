"""Real Chrome filesystem checks for task directory isolation and persistence."""
import asyncio, os, tempfile
from pathlib import Path
from playwright.async_api import async_playwright
from integration import until
ROOT = Path(__file__).resolve().parent.parent

async def main():
 with tempfile.TemporaryDirectory(prefix='venus-workspace-test-') as tmp:
  async with async_playwright() as p:
   context = await p.chromium.launch_persistent_context(tmp, executable_path=os.environ.get('VENUS_TEST_CHROME','/home/yunzhu/.cache/ms-playwright/chromium-1187/chrome-linux/chrome'), headless=True, ignore_default_args=['--disable-extensions'], args=[f'--disable-extensions-except={ROOT}',f'--load-extension={ROOT}','--no-sandbox'])
   try:
    worker = context.service_workers[0] if context.service_workers else await context.wait_for_event('serviceworker')
    panel = await context.new_page()
    await panel.goto('chrome-extension://' + worker.url.split('/')[2] + '/sidepanel.html')
    await until(panel, "document.documentElement.dataset.venusReady==='true'")
    result = await panel.evaluate('''async()=>{
      const {Workspace,workspaceInfo}=await import('./src/workspace.js');
      const {store}=await import('./src/storage.js');
      const check=(ok,message)=>{if(!ok)throw new Error(message);};
      const opfs=await navigator.storage.getDirectory();
      const legacy=await opfs.getDirectoryHandle('conversation-legacy',{create:true});
      const oldFile=await legacy.getFileHandle('old.txt',{create:true});
      const writer=await oldFile.createWritable();await writer.write('legacy');await writer.close();
      const restored=await new Workspace('legacy').init();
      check(await (await restored.read('old.txt')).text()==='legacy','Old OPFS files lost');
      const privateTask=await new Workspace('private-new').init();
      check(/^task-[a-f0-9-]{36}$/.test(privateTask.location().name),'Private task name');
      check(privateTask.location().path===`opfs:/${privateTask.handle.name}/`,'Private task path');

      // A real directory handle stands in for the picker; exercise actual browser I/O.
      const root=await opfs.getDirectoryHandle('Chosen workspace',{create:true});
      await store.put('workspace',root,'handles');
      const shared=await root.getFileHandle('plan.json',{create:true});
      const sharedWriter=await shared.createWritable();await sharedWriter.write('old shared plan');await sharedWriter.close();
      await store.put('task-a',{plan:{root:{task:'A'}}});
      const [a,a2,b]=await Promise.all([new Workspace('task-a').init(),new Workspace('task-a').init(),new Workspace('task-b').init()]);
      check(await a.handle.isSameEntry(a2.handle),'Concurrent init chose different directories');
      check(!await a.handle.isSameEntry(b.handle),'Tasks share directory');
      check(/^task-[a-f0-9-]{36}$/.test(a.handle.name),'Task name is not random');
      check(decodeURIComponent(a.location().path)===`workspace:/Chosen workspace/${a.handle.name}/`,'Task location missing parent');
      check((await a.rpc('readJSON',['plan.json'])).root.task==='A','Own saved plan not restored');
      await b.write('plan.json',JSON.stringify({root:{task:'B'}}),true);
      await a.rpc('writeText',['notes/result.txt','A file']);
      await b.rpc('writeText',['notes/result.txt','B file']);
      check(await a.rpc('readText',['notes/result.txt'])==='A file','A file overwritten');
      check(await b.rpc('readText',['notes/result.txt'])==='B file','B file overwritten');
      check(await (await shared.getFile()).text()==='old shared plan','Shared root file modified');
      check((await a.list()).every(x=>!x.name.startsWith('task-')),'List escaped task');
      for(const bad of ['../plan.json','/plan.json']) {
        let blocked=false;try{await a.read(bad);}catch{blocked=true;}check(blocked,'Cross-task path allowed');
      }
      let protectedPlan=false;try{await a.rpc('writeJSON',['plan.json',{}]);}catch{protectedPlan=true;}
      check(protectedPlan,'Plan protection lost');
      // The service worker and panel use the same Workspace class and persisted mapping.
      await a.saveDownload('download.txt',(async function*(){yield new TextEncoder().encode('download A');})(),new AbortController().signal);
      const info=await workspaceInfo('task-a');
      check(info.path==='Chosen workspace' && info.name==='Chosen workspace','Settings must show only the chosen root');
      const otherInfo=await workspaceInfo('task-b');
      check(otherInfo.path===info.path,'New task did not reuse chosen root');
      check(info.permission==='granted' && otherInfo.permission==='granted','Root access state missing');
      return {a:a.location(),b:b.location(),info};
    }''')
    assert result['a']['path'] != result['b']['path']
    target = await context.new_page()
    await target.set_content('<title>Workspace download fixture</title><a download="captured.txt" href="data:text/plain,service-worker-file">Download</a>')
    await worker.evaluate("async()=>{const tabs=await chrome.tabs.query({});await chrome.tabs.update(tabs.find(t=>t.title==='Workspace download fixture').id,{active:true});}")
    await panel.evaluate("""async()=>{
      const {BrowserBridge}=await import('./src/browser-bridge.js');window.downloadBridge=new BrowserBridge();
      await downloadBridge.attachCurrentTab('Workspace download fixture');
      await downloadBridge.request('downloads_start',{conversationId:'task-a'});
    }""")
    await target.get_by_text('Download',exact=True).click()
    await until(panel,"downloadBridge.request('downloads_status',{wait:true}).then(records=>records.some(r=>r.status==='completed'&&r.path==='captured.txt'))")
    captured=await panel.evaluate("""async()=>{
      const {Workspace}=await import('./src/workspace.js');const a=await new Workspace('task-a').init();
      const text=await a.rpc('readText',['captured.txt']);
      await downloadBridge.request('downloads_stop');await downloadBridge.detach();return text;
    }""")
    assert captured=='service-worker-file',captured
    await panel.reload()
    await until(panel,"document.documentElement.dataset.venusReady==='true'")
    assert await panel.locator('#workspace-label').inner_text() == 'Chosen workspace'
    assert await panel.locator('#workspace-label').get_attribute('title') == 'Chosen workspace'
    await panel.evaluate("""()=>{globalThis.showDirectoryPicker=async()=>{throw new DOMException('The user aborted a request.','AbortError');};}""")
    before_cancel=await panel.locator('body').inner_text()
    await panel.locator('#choose-workspace').evaluate('(el)=>el.click()')
    await panel.wait_for_timeout(100)
    assert 'The user aborted a request' not in await panel.locator('body').inner_text()
    assert await panel.locator('#workspace-label').inner_text() == 'Chosen workspace'

    # Simulate an expired grant on the real persisted handle; exercise the UI gesture.
    await panel.evaluate("""()=>{
      window.permissionState='prompt';window.permissionRequests=0;
      const originalQuery=FileSystemHandle.prototype.queryPermission;
      FileSystemHandle.prototype.queryPermission=function(options){
        return this.name==='Chosen workspace'?Promise.resolve(window.permissionState):originalQuery.call(this,options);
      };
      FileSystemHandle.prototype.requestPermission=async function(){
        if(!navigator.userActivation.isActive)throw new Error('Missing authorization gesture');
        window.permissionRequests++;window.permissionState='granted';return 'granted';
      };
    }""")
    await panel.locator('#clear-chat').evaluate('(el)=>el.click()')
    await until(panel,"document.querySelector('#choose-workspace').textContent==='授权目录'")
    assert await panel.locator('#workspace-label').inner_text() == 'Chosen workspace'
    await panel.evaluate("document.querySelector('#settings-panel').classList.remove('collapsed')")
    await panel.locator('#choose-workspace').click()
    await until(panel,"document.querySelector('#choose-workspace').textContent==='更改目录'")
    assert await panel.evaluate('window.permissionRequests') == 1
    assert await panel.locator('#workspace-label').inner_text() == 'Chosen workspace'
    restored = await panel.evaluate('''async()=>{
      const {Workspace}=await import('./src/workspace.js');const a=await new Workspace('task-a').init();
      return {path:a.location().path,text:await a.rpc('readText',['notes/result.txt'])};
    }''')
    assert restored == {'path':result['a']['path'],'text':'A file'},restored
    print('PASS: random per-task directories, isolated plans/files/downloads, concurrent initialization, cross-context resolution, reload persistence, legacy data and relative path protection.',flush=True)
   finally:
    await context.close()

asyncio.run(main())
