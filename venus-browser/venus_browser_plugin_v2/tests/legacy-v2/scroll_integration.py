"""Real extension layout: follow output, preserve history reading, resume, resize."""
import asyncio,os,tempfile
from pathlib import Path
from playwright.async_api import async_playwright
from integration import until
ROOT=Path(__file__).resolve().parent.parent
BOTTOM="(()=>{const c=document.querySelector('#conversation');return c.scrollHeight-c.clientHeight-c.scrollTop<2;})()"
async def main():
 with tempfile.TemporaryDirectory(prefix='venus-scroll-chrome-') as profile:
  async with async_playwright() as p:
   context=await p.chromium.launch_persistent_context(profile,executable_path=os.environ.get('VENUS_TEST_CHROME','/home/yunzhu/.cache/ms-playwright/chromium-1187/chrome-linux/chrome'),headless=True,ignore_default_args=['--disable-extensions'],args=[f'--disable-extensions-except={ROOT}',f'--load-extension={ROOT}','--no-sandbox'],viewport={'width':420,'height':800})
   try:
    worker=context.service_workers[0] if context.service_workers else await context.wait_for_event('serviceworker')
    await until(worker,"Boolean(chrome.storage?.local && chrome.runtime?.id)")
    await worker.evaluate("chrome.storage.local.set({controlPanelEnabled:false})")
    panel=await context.new_page();await panel.goto('chrome-extension://'+worker.url.split('/')[2]+'/sidepanel.html');await until(panel,"document.documentElement.dataset.venusReady==='true'")
    await panel.evaluate(r"""()=>{
      document.querySelector('#settings-panel').classList.add('collapsed');
      document.querySelector('#empty-state').classList.add('hidden');
      window.appendOutput=(n=30)=>{const e=document.createElement('div');e.className='message agent';e.textContent=Array.from({length:n},(_,i)=>'Output '+i).join('\n');document.querySelector('#messages').append(e);return e;};
      appendOutput(100);
    }""")
    await until(panel,BOTTOM)
    async def layout():
     return await panel.evaluate(r"""()=>{const c=document.querySelector('#conversation'),box=document.querySelector('#composer').getBoundingClientRect();return {height:c.clientHeight,overflow:c.scrollHeight>c.clientHeight,bodyOverflow:document.documentElement.scrollHeight>innerHeight+1,composerVisible:box.top>=0&&box.bottom<=innerHeight+1};}""")
    state=await layout();assert state['overflow'] and state['height']>100 and state['composerVisible'] and not state['bodyOverflow'],state
    await panel.evaluate('appendOutput(80)');await until(panel,BOTTOM)
    # Long tool result arriving on an existing card.
    await panel.evaluate("document.querySelector('#messages').lastElementChild.textContent+='\\n'+('Tool result\\n'.repeat(100))")
    await until(panel,BOTTOM)
    # Real user scroll pauses automatic following.
    rect=await panel.locator('#conversation').bounding_box();await panel.mouse.move(rect['x']+rect['width']/2,rect['y']+rect['height']/2)
    await panel.mouse.wheel(0,-350)
    await until(panel,"(()=>{const c=document.querySelector('#conversation');return c.scrollHeight-c.clientHeight-c.scrollTop>200;})()")
    await panel.wait_for_timeout(150)
    top=await panel.locator('#conversation').evaluate('(e)=>e.scrollTop')
    await panel.evaluate('appendOutput(50)');await panel.wait_for_timeout(150)
    assert abs((await panel.locator('#conversation').evaluate('(e)=>e.scrollTop'))-top)<2,'Output pulled reader to bottom'
    # Returning to bottom resumes following.
    await panel.locator('#conversation').evaluate('(e)=>{e.scrollTop=e.scrollHeight;}');await panel.wait_for_timeout(100)
    await panel.evaluate('appendOutput(50)');await until(panel,BOTTOM)
    # Late intrinsic image growth triggers ResizeObserver without a new message.
    await panel.evaluate(r"""()=>{const img=document.createElement('img');img.id='late-image';img.style.display='block';img.style.height='2px';document.querySelector('#messages').append(img);}""")
    await until(panel,BOTTOM)
    await panel.evaluate("document.querySelector('#late-image').style.height='500px'");await until(panel,BOTTOM)
    # Larger and smaller window heights preserve bottom following and fixed composer.
    for height in [1000,600,800]:
     await panel.set_viewport_size({'width':420,'height':height});await until(panel,BOTTOM)
     await panel.evaluate('appendOutput(20)');await until(panel,BOTTOM)
     state=await layout();assert state['composerVisible'] and not state['bodyOverflow'],state
    # Settings has its own scrollbar and cannot expand the whole document.
    await panel.locator('#settings-toggle').click();await until(panel,BOTTOM)
    state=await layout();assert state['composerVisible'] and not state['bodyOverflow'] and state['height']>0,state
    settings=await panel.locator('#settings-panel').evaluate('(e)=>({h:e.clientHeight,total:e.scrollHeight})')
    assert settings['total']>settings['h'],settings
    await panel.locator('#settings-close').click();await until(panel,BOTTOM)
    # New conversation resets following even after reading old content.
    await panel.locator('#conversation').evaluate('(e)=>{e.scrollTop=0;}');await panel.wait_for_timeout(100)
    await panel.locator('#clear-chat').click();await until(panel,"!document.querySelector('#messages').children.length")
    await panel.evaluate("document.querySelector('#empty-state').classList.add('hidden');appendOutput(100)");await until(panel,BOTTOM)
    print('PASS: fixed conversation scroller/composer; appended output and result/image growth follow bottom; user history reading pauses; bottom/new conversation resumes; resize and settings panel remain usable.',flush=True)
   finally:await context.close()
asyncio.run(main())
