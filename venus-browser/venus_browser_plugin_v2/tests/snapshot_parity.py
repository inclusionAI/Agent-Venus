"""Differential tests against the installed Python harness on the same live page.
Python is test infrastructure only, not an extension runtime dependency.
"""
import argparse,ast,asyncio,difflib,inspect,json,os,re,sys,tempfile,time,importlib.util
from types import SimpleNamespace
from typing import Any,Optional
from pathlib import Path
from aiohttp import web
from playwright.async_api import async_playwright
async def until(page,expression):
 await page.locator('html[data-venus-ready="true"]').wait_for(state="attached")
ROOT=Path(__file__).resolve().parent.parent
HARNESS=Path(os.environ.get('VENUS_HARNESS_ROOT','/data2/yunzhu/code/browser-use/browser_venus_dev'))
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

# Load only the upstream snapshot method and collector. This executes the actual
# source, without importing unrelated CLI/model/image dependencies of the harness.
source=HARNESS/'browser_venus'
spec=importlib.util.spec_from_file_location('snapshot_oracle',source/'snapshot.py')
oracle=importlib.util.module_from_spec(spec);spec.loader.exec_module(oracle)
router=next(n for n in ast.parse((source/'unified_tools.py').read_text()).body if isinstance(n,ast.ClassDef) and n.name=='ActionRouter')
method=next(n for n in router.body if isinstance(n,ast.FunctionDef) and n.name=='_snapshot_text')
namespace=dict(vars(oracle),Any=Any,Optional=Optional,asyncio=asyncio,time=time,re=re,SyncBase=(),
 _SNAPSHOT_TIMEOUT_SECONDS=3,_SNAPSHOT_FRAME_TIMEOUT_SECONDS=1,_SNAPSHOT_REF_ATTRIBUTE='data-browser-venus-ref')
exec(compile(ast.Module(body=[method],type_ignores=[]),str(source/'unified_tools.py'),'exec'),namespace)
class Reference:
 dialogs=SimpleNamespace(attach=lambda context:None,pending_text=lambda:'')
 _snapshot_text=namespace['_snapshot_text']
 def _limit_output(self,text):
  suffix="\n### Snapshot truncated at 100,000 characters. Use find_pattern to search the full page or snapshot(ref='e...') to inspect a region."
  return text if len(text)<=100000 else text[:100000-len(suffix)]+suffix

def reference(page,workspace,mode,args):
 try:
  text=Reference()._snapshot_text(page,depth=oracle.SNAPSHOT_DEPTH,ref=args.get('ref'))
  return {'ok':True,'text':Reference()._limit_output(text),'metadata':{'snapshot_depth':oracle.SNAPSHOT_DEPTH,'original_chars':len(text),'truncated':len(text)>100000,'snapshot_ref':args.get('ref'),'timeout_seconds':3}}
 except Exception as e:return {'ok':False,'error':str(e)}

async def main(installed_copy=False):
 os.environ["NO_PROXY"]="127.0.0.1,localhost"
 os.environ["no_proxy"]="127.0.0.1,localhost"
 app=web.Application();app.router.add_get('/',lambda r:web.Response(text='<title>Snapshot parity</title><p>ready</p>',content_type='text/html'))
 app.router.add_get('/frame',lambda r:web.Response(text='<form aria-label="Remote form"><label>Remote name<input></label><button>REMOTE SAVE</button><div id=react>Remote React</div></form><script>react.__reactProps$test={onClick(){}}</script>',content_type='text/html'))
 runner=web.AppRunner(app);await runner.setup();site=web.TCPSite(runner,'127.0.0.1',0);await site.start();port=site._server.sockets[0].getsockname()[1]
 url=f'http://127.0.0.1:{port}/'
 with tempfile.TemporaryDirectory(prefix='venus-snapshot-parity-') as tmp:
  extension=ROOT
  if installed_copy:
   sys.path.insert(0,str(ROOT/'local-mcp'))
   from venus_mcp.installation import copy_extension
   extension=copy_extension(ROOT,Path(tmp)/'extension')
   assert (extension/'src/snapshot.js').read_bytes()==(ROOT/'src/snapshot.js').read_bytes()
  async with async_playwright() as p:
   context=await p.chromium.launch_persistent_context(str(Path(tmp)/'profile'),executable_path=os.environ.get('VENUS_TEST_CHROME','/home/yunzhu/.cache/ms-playwright/chromium-1187/chrome-linux/chrome'),headless=True,ignore_default_args=['--disable-extensions'],args=[f'--disable-extensions-except={extension}',f'--load-extension={extension}','--no-sandbox','--site-per-process'],viewport={'width':1280,'height':900})
   try:
    worker=context.service_workers[0] if context.service_workers else await context.wait_for_event('serviceworker');await asyncio.sleep(.5)
    extension_id=worker.url.split('/')[2]
    target=await context.new_page();await target.goto(url)
    panel=await context.new_page();panel.on('pageerror',lambda e:print('PANEL ERROR',e,flush=True))
    await panel.goto(f'chrome-extension://{extension_id}/manifest.json');await panel.evaluate('chrome.storage.local.set({controlPanelEnabled:false})');await panel.goto(f'chrome-extension://{extension_id}/sidepanel.html');await until(panel,"document.documentElement.dataset.venusReady==='true'")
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
    # Ref e1 existed in the previous document. A full fallback can immediately
    # reuse that number, so reset the DOM before running the Python comparison.
    await content('<form aria-label="Old form"><button>Old button</button></form>')
    assert (await plugin())['ok']
    assert await target.locator('[data-browser-venus-ref="e1"]').count()==1
    await target.goto(url+'?new-document')
    fresh='<form aria-label="New form"><button>New button</button></form><p>Outside form</p>'
    await content(fresh)
    assert await target.locator('[data-browser-venus-ref="e1"]').count()==0
    actual=await plugin('snapshot',{'ref':'e1'})
    print('snapshot({"ref":"e1"})',actual.get('error') or actual['text'].splitlines()[0],flush=True)
    assert actual['ok'] and 'Outside form' in actual['text'] and 'New button' in actual['text'],actual
    assert actual['text'].startswith('### Main frame') and actual['metadata']['snapshot_ref'] is None
    assert await target.locator('[data-browser-venus-ref="e1"]').count()==1
    await content(fresh)
    expected=await asyncio.to_thread(reference,SyncProxy(target,asyncio.get_running_loop()),tmp,'snapshot',{})
    assert expected['ok'] and actual['text']==expected['text'] and actual['metadata']==expected['metadata']
    await content("""<div id=react>React action</div><div id=capture>Capture action</div><div id=native>Native action</div>
<div id=noop>React noop</div><div id=disabled>Disabled React</div><div id=wrapper><button>Inner button</button></div>
<div id=offscreen style="position:absolute;top:3000px">Offscreen handler</div><div id=pointer style="cursor:pointer">Only pointer CSS</div>""")
    await target.evaluate("""()=>{globalThis.invocations=0;const handler=()=>invocations++;
      react.__reactProps$test={onClick:handler};capture.__reactEventHandlers$test={onClickCapture:handler};native.onclick=handler;
      noop.__reactProps$test={};noop.onclick=handler;disabled.__reactProps$test={onClick:handler,disabled:true};
      wrapper.__reactProps$test={onClick:handler};offscreen.onclick=handler;}""")
    result=await compare('main-world React and native handlers, noop and disabled filtering')
    for source_name in ['react-onClick','react-onClickCapture','onclick']:assert f'[click-source="{source_name}"]' in result['text'],result
    assert len(re.findall(r'- clickable \[ref=e\d+\]',result['text']))==3,result
    assert await target.evaluate('invocations')==0
    await target.goto(url+'?navigation=1');await compare('default context refreshed after navigation')
    await content('<div>'*12+'<button id="deep">Deep DOM button</button>'+'</div>'*12)
    result=await compare('deep unsemantic wrappers do not consume depth');assert 'Deep DOM button' in result['text']
    await content('<section aria-label="Layer">'*10+'<button>Deep semantic button</button>'+'</section>'*10)
    result=await compare('default depth is four semantic levels');assert 'Deep semantic button' not in result['text']
    assert len(re.findall(r'^\s*- region',result['text'],re.M))==oracle.SNAPSHOT_DEPTH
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
    remote_ref=await target.frame_locator('#cross').locator('form').get_attribute('data-browser-venus-ref');await compare('cross-origin ref scope','snapshot',{'ref':remote_ref})
    await target.locator('#cross').evaluate("e=>e.style.display='none'");await compare('hidden frame scoped access fails','snapshot',{'ref':remote_ref})
    result=await plugin('snapshot',{'ref':'e999999'})
    full=await compare('missing refs return fresh full snapshot')
    assert result['ok'] and result['text']==full['text'] and result['metadata']==full['metadata']
    await content(''.join(f'<button>Row {i} '+'x'*120+'</button>' for i in range(900)))
    result=await compare('100000 character cap');assert len(result['text'])==100000 and 'Snapshot truncated at 100,000' in result['text']
    await content('<div></div>');await compare('empty semantic snapshot fails')
    print('PASS: snapshot outputs match current Python harness on live Chrome pages.',flush=True)
   finally:await context.close()
 await runner.cleanup()
if __name__=='__main__':
 parser=argparse.ArgumentParser()
 parser.add_argument('--installed-copy',action='store_true',help='Load a temporary copy made by the source installer')
 asyncio.run(asyncio.wait_for(main(parser.parse_args().installed_copy),240))
