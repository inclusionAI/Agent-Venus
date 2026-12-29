"""Differential tests against the installed Python harness on the same live page.
Python is test infrastructure only, not an extension runtime dependency.
"""
import asyncio,difflib,inspect,json,os,re,sys,tempfile
from pathlib import Path
from aiohttp import web
from playwright.async_api import async_playwright
from integration import until
ROOT=Path(__file__).resolve().parent.parent
HARNESS=Path(os.environ.get('VENUS_HARNESS_ROOT','/data2/yunzhu/code/browser-use/browser_venus'))
sys.path.insert(0,str(HARNESS))

class SyncProxy:
 """Run original synchronous router calls on the page's existing async connection.
 A fresh connect_over_cdp misses pre-existing OOPIFs in this Chrome build, so
 retain the test connection that observed frame attachment from page creation.
 """
 def __init__(self,obj,loop):self.obj,self.loop=obj,loop
 def wrap(self,value):
  if isinstance(value,list):return [self.wrap(v) for v in value]
  if type(value).__module__.startswith('playwright.async_api'):return SyncProxy(value,self.loop)
  return value
 def __getattr__(self,name):
  value=getattr(self.obj,name)
  if not callable(value):return self.wrap(value)
  def call(*args,**kwargs):
   async def invoke():
    result=value(*args,**kwargs)
    if inspect.isawaitable(result):result=await result
    return result
   return self.wrap(asyncio.run_coroutine_threadsafe(invoke(),self.loop).result(timeout=30))
  return call

def reference(page,workspace,mode,args):
 from browser_venus.unified_tools import ActionRouter
 router=ActionRouter(workspace=workspace,session_name='parity',command_timeout=5,max_output_chars=30000,window_width=1280,window_height=900,coordinate_norm=999,coordinate_mode='normalized',platform='linux',open_links_in_new_tab=False)
 old=page.evaluate("""()=>{const h=document.getElementById('__venus_page_assistant__');if(!h)return null;const style=h.getAttribute('style');h.style.setProperty('display','none','important');return {style};}""")
 try:
  result=router._find_pattern(page,regex=args['regex']) if mode=='find_pattern' else router.capture_page_snapshot(page,ref=args.get('ref'))
  return {'ok':result.ok,'text':result.output,'error':result.error,'metadata':result.metadata}
 finally:
  if old is not None:page.evaluate("""old=>{const h=document.getElementById('__venus_page_assistant__');if(h){if(old.style===null)h.removeAttribute('style');else h.setAttribute('style',old.style);}}""",old)

async def main():
 os.environ["NO_PROXY"]="127.0.0.1,localhost"
 os.environ["no_proxy"]="127.0.0.1,localhost"
 app=web.Application();app.router.add_get('/',lambda r:web.Response(text='<title>Snapshot parity</title><p>ready</p>',content_type='text/html'))
 app.router.add_get('/frame',lambda r:web.Response(text='<form aria-label="Remote form"><label>Remote name<input></label><button>REMOTE SAVE</button></form>',content_type='text/html'))
 runner=web.AppRunner(app);await runner.setup();site=web.TCPSite(runner,'127.0.0.1',0);await site.start();port=site._server.sockets[0].getsockname()[1]
 url=f'http://127.0.0.1:{port}/'
 with tempfile.TemporaryDirectory(prefix='venus-snapshot-parity-') as tmp:
  async with async_playwright() as p:
   context=await p.chromium.launch_persistent_context(tmp,executable_path=os.environ.get('VENUS_TEST_CHROME','/home/yunzhu/.cache/ms-playwright/chromium-1187/chrome-linux/chrome'),headless=True,ignore_default_args=['--disable-extensions'],args=[f'--disable-extensions-except={ROOT}',f'--load-extension={ROOT}','--no-sandbox','--site-per-process'],viewport={'width':1280,'height':900})
   try:
    worker=context.service_workers[0] if context.service_workers else await context.wait_for_event('serviceworker');await asyncio.sleep(.5)
    extension_id=worker.url.split('/')[2]
    target=await context.new_page();await target.goto(url)
    panel=await context.new_page();panel.on('pageerror',lambda e:print('PANEL ERROR',e,flush=True))
    await panel.goto(f'chrome-extension://{extension_id}/sidepanel.html');await until(panel,"document.documentElement.dataset.venusReady==='true'")
    await worker.evaluate('''async url=>{const tabs=await chrome.tabs.query({});await chrome.tabs.update(tabs.find(t=>t.url===url).id,{active:true});}''',url)
    await panel.evaluate('''async()=>{const {BrowserBridge}=await import('./src/browser-bridge.js');const {BrowserExecutor}=await import('./src/browser-executor.js');window.testBridge=new BrowserBridge();window.testController=new AbortController();window.testExecutor=new BrowserExecutor(testBridge,null,testController.signal);const tab=await testBridge.attachCurrentTab('snapshot parity');await testExecutor.start(tab.targetId);}''')
    async def plugin(mode='snapshot',args=None):
     return await panel.evaluate('''async({mode,args})=>{try{return {ok:true,...await testExecutor.tool(mode,args||{})};}catch(e){return {ok:false,error:e.message};}}''',{'mode':mode,'args':args or {}})
    async def compare(label,mode='snapshot',args=None):
     actual=await plugin(mode,args)
     expected=await asyncio.to_thread(reference,SyncProxy(target,asyncio.get_running_loop()),tmp,mode,args or {})
     assert actual['ok']==expected['ok'],(label,actual,expected)
     if actual['ok']:
      if actual['text']!=expected['text']:
       diff='\n'.join(difflib.unified_diff(expected['text'].splitlines(),actual['text'].splitlines(),fromfile='Python harness',tofile='JS extension'))
       raise AssertionError(label+'\n'+diff)
      assert actual['metadata']==expected['metadata'],(label,actual['metadata'],expected['metadata'])
     print('PARITY',label,'OK',flush=True);return actual
    async def content(html):
     await target.set_content('<title>Snapshot parity</title>'+html)
     await asyncio.sleep(.1)
    await content('<div>'*12+'<button id="deep">Deep DOM button</button>'+'</div>'*12)
    result=await compare('deep unsemantic wrappers do not consume depth');assert 'Deep DOM button' in result['text']
    await content('<section aria-label="Layer">'*10+'<button>Deep semantic button</button>'+'</section>'*10)
    result=await compare('default depth is four semantic levels');assert 'Deep semantic button' not in result['text']
    assert len(re.findall(r'^\s*- region',result['text'],re.M))==4
    await compare('find_pattern searches beyond collapsed depth','find_pattern',{'regex':'Deep semantic button'})
    await compare('Python-style leading ignore-case flag','find_pattern',{'regex':'(?i)deep semantic BUTTON'})
    ref=re.findall(r'\[ref=(e\d+)\]',(await plugin())['text'])[-1]
    await compare('scoped expansion retains semantic depth four','snapshot',{'ref':ref})
    await content('''<main aria-label="Main"><form aria-label="Order">
<label for="name">First label</label><label for="name">Second label</label><input id="name" name="machine_name" value="A &amp; B" required readonly>
<button aria-labelledby="caption" aria-label="Fallback" disabled aria-expanded="false">Save</button><span id="caption" hidden>Commit changes</span>
<label>Choice<select id="choice"><option value="a">Alpha</option><option value="b" disabled>Beta</option></select></label>
<label><input type="checkbox" checked>Agree</label><input type="password" aria-label="Password" value="not-for-snapshot">
<h2>Section title</h2><div contenteditable role="textbox" aria-label="Notes">Editable text</div></form></main>''')
    result=await compare('labels, names, states, native options, editable values and password suppression');assert 'not-for-snapshot' not in result['text']
    assert '[name="machine_name"]' in result['text'] and '[label=["First label", "Second label"]]' in result['text']
    await compare('search retains ancestors without unrelated neighbors','find_pattern',{'regex':'machine_name'})
    form_ref=await target.locator('form').get_attribute('data-browser-venus-ref')
    await target.locator('form').evaluate("e=>e.insertAdjacentHTML('beforeend','<button id=new>New action</button>')")
    await compare('scoped refresh preserves old refs and allocates new refs','snapshot',{'ref':form_ref})
    await target.locator('main').evaluate('(e,ref)=>e.setAttribute("data-browser-venus-ref",ref)',form_ref)
    await compare('ambiguous refs fail without whole-page fallback','snapshot',{'ref':form_ref})
    await content('''<button id="covered" style="position:fixed;left:20px;top:20px;width:150px;height:40px">Covered save</button>
<div style="position:fixed;left:20px;top:70px">Covered text</div><div style="position:fixed;left:0;top:0;width:200px;height:110px;background:white;z-index:10"><button>Sticky save</button></div>
<button style="position:fixed;left:180px;top:50px;width:100px;height:40px">Partial save</button><button style="position:absolute;top:2000px">Scrollable save</button>''')
    result=await compare('occlusion and offscreen content');assert 'Covered save' not in result['text'] and 'Scrollable save' in result['text'];assert await target.evaluate('scrollY')==0
    await content('''<input type="checkbox" id="toggle" style="opacity:0;position:absolute;width:16px;height:20px"><label for="toggle" style="display:inline-block;padding-left:24px">Visible toggle</label><div aria-hidden="true"><button>Hidden aria</button></div><div inert><button>Inert button</button></div>''')
    await compare('transparent label-presented toggles, aria-hidden and inert')
    await content('<div id="host"><span slot="content">Slotted text</span></div>')
    await target.locator('#host').evaluate("e=>e.attachShadow({mode:'open'}).innerHTML='<form aria-label=Shadow><label>Name<input></label><slot name=content></slot><button>Shadow save</button></form>'")
    await compare('shadow DOM and slots')
    shadow_ref=await target.locator('form').get_attribute('data-browser-venus-ref');await compare('shadow ref scope','snapshot',{'ref':shadow_ref})
    await content(f'''<button>OUTSIDE CONTROL</button><iframe id="same" name="same" srcdoc='<form aria-label="Inner form"><button>INNER SAVE</button></form>'></iframe><iframe id="cross" name="cross" src="http://localhost:{port}/frame"></iframe><iframe id="hidden" name="hidden" style="display:none" srcdoc='<button>HIDDEN FRAME</button>'></iframe>''')
    await target.frame_locator('#cross').get_by_text('REMOTE SAVE').wait_for();await target.frame_locator('#same').get_by_text('INNER SAVE').wait_for();await asyncio.sleep(.2)
    result=await compare('same-origin, cross-origin and hidden iframes');assert 'HIDDEN FRAME' not in result['text']
    await compare('cross-origin find_pattern preserves only matching frame and ancestors','find_pattern',{'regex':'REMOTE SAVE'})
    remote_ref=await target.frame_locator('#cross').locator('form').get_attribute('data-browser-venus-ref');await compare('cross-origin ref scope','snapshot',{'ref':remote_ref})
    await target.locator('#cross').evaluate("e=>e.style.display='none'");await compare('hidden frame scoped access fails','snapshot',{'ref':remote_ref})
    await compare('missing refs fail','snapshot',{'ref':'e999999'})
    await compare('invalid regex fails','find_pattern',{'regex':'['})
    await content(''.join(f'<button>Row {i} '+'x'*120+'</button>' for i in range(350)))
    result=await compare('30000 character cap');assert len(result['text'])==30000 and result['text'].endswith('... too long to show')
    await compare('50 match cap','find_pattern',{'regex':'Row'})
    print('PASS: snapshot and find_pattern outputs match the original harness on the same live pages.',flush=True)
   finally:await context.close()
 await runner.cleanup()
if __name__=='__main__':asyncio.run(asyncio.wait_for(main(),240))
