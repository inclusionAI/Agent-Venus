"""Browser PDF/Office review without native converters, OCR or network access."""
import asyncio
import base64
import io
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from docx import Document
from docx.shared import Inches
from PIL import Image
from playwright.async_api import async_playwright
from pptx import Presentation
from websockets.asyncio.server import serve

from venus_mcp.server import Service, task_directory

ROOT = Path(__file__).resolve().parents[1]


def fixtures(folder):
    def picture(color):
        stream = io.BytesIO()
        Image.new('RGB', (320, 80), color).save(stream, 'PNG')
        stream.seek(0)
        return stream

    doc = Document()
    doc.sections[0].header.paragraphs[0].text = 'VENUS  /  文档审阅'
    doc.sections[0].footer.paragraphs[0].text = '页脚  /  Review'
    doc.add_heading('一季度业务回顾', level=1)
    table = doc.add_table(rows=2, cols=2)
    table.style = 'Table Grid'
    table.cell(0, 0).text = '区域'
    table.cell(0, 1).text = '项目数'
    table.cell(1, 0).text = '华南'
    table.cell(1, 1).text = '13'
    doc.add_picture(picture('#087785'), width=Inches(3))
    doc.add_page_break()
    doc.add_heading('下一步计划', level=1)
    for n in range(60):
        doc.add_paragraph(f'第 {n+1} 条进展：核对表格与图片，确认后提交。')
    doc.add_picture(picture('#e77241'), width=Inches(2))
    doc.save(folder / 'report.docx')

    deck = Presentation()
    for n in range(6):
        shapes = deck.slides.add_slide(deck.slide_layouts[5]).shapes
        shapes.title.text = f'第 {n+1} 页 · 业务回顾'
        table = shapes.add_table(2, 2, Inches(1), Inches(2), Inches(8), Inches(1.5)).table
        table.cell(0, 0).text = '区域'
        table.cell(0, 1).text = '项目数'
        table.cell(1, 0).text = '华南'
        table.cell(1, 1).text = str(13 + n)
        shapes.add_picture(picture('#087785' if n == 0 else '#e77241'), Inches(1), Inches(4), width=Inches(4))
    deck.save(folder / 'slides.pptx')


def check_image(item, color, label):
    assert item['type'] == 'image' and item['dataUrl'].startswith('data:image/png;base64,')
    data = base64.b64decode(item['dataUrl'].split(',')[1])
    if os.environ.get('VENUS_PREVIEW_TEST_OUTPUT'):
        (Path(os.environ['VENUS_PREVIEW_TEST_OUTPUT']) / (label + '.png')).write_bytes(data)
    with Image.open(io.BytesIO(data)) as im:
        assert max(im.size) == 1080, im.size
        counts = im.convert('RGB').getcolors(maxcolors=im.width*im.height)
        assert any(pixel == color and count > 1000 for count, pixel in counts), label


async def pdf_fixtures(browser, folder):
    page = await browser.new_page()
    try:
        await page.set_content("""<style>section{break-after:page;font-size:36px}</style>
            <section>Venus 报告 123</section>
            <section><canvas width="450" height="250"></canvas></section>
            <section>Last page 789</section>""")
        await page.evaluate("""()=>{
            const ctx=document.querySelector('canvas').getContext('2d');
            ctx.fillStyle='#087785';ctx.fillRect(0,0,450,250);
            ctx.fillStyle='white';ctx.font='40px sans-serif';ctx.fillText('Scanned 456',40,100);
        }""")
        await page.pdf(path=folder/'mixed.PDF', print_background=True)
        await page.set_content(''.join(f'<p style="break-after:page">Item {i}</p>' for i in range(1, 12)))
        await page.pdf(path=folder/'long.pdf')
        (folder/'broken.pdf').write_bytes(b'not a pdf')
    finally:
        await page.close()


async def check_pdf(panel):
    result = await panel.evaluate("""async ()=>{
        const {nativeToolReply,serializeToolReply} = await import('./src/context-messages.js');
        const result = await ws.review('mixed.PDF');
        const reply = nativeToolReply({id:'test',function:{name:'review_file'}},{ok:true,result});
        const parts = serializeToolReply(reply).content;
        const images = parts.filter(x=>x.type==='image_url');
        if (images.length!==1 || !images[0].image_url.url.startsWith('data:image/png;base64,') ||
            parts.some(x=>/pdf-preview|JVBERi0/.test(x.text))) throw new Error('Invalid PDF tool reply');
        return result;
    }""")
    meta = result['metadata']
    assert meta['renderer']=='pdf.js' and meta['review_mode']=='mixed' and meta['pages']==3, meta
    assert meta['selected_pages']==[1,2,3] and meta['visual_fallback_pages']==[2], meta
    assert meta['ocr_pages']==[]
    products = result['products']
    assert '报告' in products[1]['text'] and 'Last page 789' in products[-1]['text'], products[1]
    check_image(products[3], (8,119,133), 'scan')
    explicit = await panel.evaluate("()=>ws.review('mixed.PDF',{mode:'text',pages:'2'})")
    assert explicit['metadata']['review_mode']=='image'
    check_image(explicit['products'][2], (8,119,133), 'scan-explicit')
    images = await panel.evaluate("()=>ws.review('mixed.PDF',{mode:'image',pages:[3,1]})")
    assert images['metadata']['selected_pages']==[3,1] and images['metadata']['review_mode']=='image'
    assert [p['type'] for p in images['products']]==['text','text','image','text','image']
    short = await panel.evaluate("()=>ws.review('long.pdf')")
    assert short['metadata']['selected_pages']==[1,2,3,4,5] and 'PARTIAL' in short['products'][0]['text']
    assert short['metadata']['review_mode']=='text' and all(p['type']=='text' for p in short['products'])
    last = await panel.evaluate("()=>ws.review('long.pdf',{pages:'10-11'})")
    assert 'Item 11' in last['products'][-1]['text']
    for name, options, reason in [('long.pdf',{'pages':[12]},'Page out of range'),
                                  ('long.pdf',{'pages':[1,1]},'distinct'),('broken.pdf',{},'PDF')]:
        error = await panel.evaluate('([name,options])=>ws.review(name,options).catch(e=>e.message)', [name,options])
        assert reason in error, error
    await panel.evaluate("""async ()=>{
        const {previewPdf}=await import('./src/pdf-preview.js');
        const raw=await ws.client.workspace(ws.id,'review',{path:'mixed.PDF',browserPreview:true});
        const controller=new AbortController();
        const pending=previewPdf(raw,controller.signal);
        controller.abort();
        const reason=await pending.then(()=>null,error=>error.name);
        if(reason!=='AbortError') throw new Error('PDF cancellation did not propagate');
        const retry=await ws.review('mixed.PDF',{pages:[1]});
        if(!retry.products[1].text.includes('123')) throw new Error('PDF retry failed');
    }""")
    print('PDF.js text, scan, page selection and model reply passed',flush=True)


async def exercise(browser, service):
    worker = browser.service_workers[0] if browser.service_workers else await browser.wait_for_event('serviceworker')
    panel = await browser.new_page()
    await panel.goto(worker.url.rsplit('/', 1)[0] + '/sidepanel.html')
    await panel.wait_for_selector('html[data-venus-ready=true]')
    external = []
    async def deny(route):
        external.append(route.request.url)
        await route.abort()
    await panel.route('http://**/*', deny)
    await panel.route('https://**/*', deny)
    tabs = list(browser.pages)
    await panel.evaluate("""async settings=>{
        const {LocalWorkspace} = await import('./src/local-workspace.js');
        const {LocalMcpClient} = await import('./src/local-mcp.js');
        window.ws = await new LocalWorkspace('preview',new LocalMcpClient(settings)).init();
    }""", dict(localMcpUrl=f'ws://127.0.0.1:{service.port}/mcp', localMcpToken=service.token))
    await check_pdf(panel)
    for name in ('report.docx', 'slides.pptx'):
        result = await panel.evaluate("""async name=>{
            const {nativeToolReply,serializeToolReply} = await import('./src/context-messages.js');
            const result = await ws.review(name);
            const reply = nativeToolReply({id:'test',function:{name:'review_file'}},{ok:true,result});
            const parts = serializeToolReply(reply).content;
            const images = parts.filter(x=>x.type==='image_url');
            if (images.length!==result.metadata.selected_pages.length ||
                images.some(x=>!x.image_url.url.startsWith('data:image/png;base64,')) ||
                parts.some(x=>x.text?.includes('office-preview'))) throw new Error('Invalid model reply');
            return result;
        }""", name)
        meta = result['metadata']
        print(name, meta, flush=True)
        assert meta['approximate'] and meta['selected_pages'] == list(range(1, min(meta['pages'], 5)+1))
        assert all(item['type'] in ('text', 'image') and 'data' not in item for item in result['products'])
        assert 'approximate' in result['products'][0]['text']
        check_image(result['products'][2], (8, 119, 133), name+'-first')
        if name.endswith('pptx'):
            assert meta['pages'] == 6 and 'PARTIAL' in result['products'][0]['text']
        else:
            assert 3 <= meta['pages'] <= 5
        selected = [meta['pages'], 1]
        view = await panel.evaluate('([name,pages])=>ws.review(name,{mode:"image",pages})', [name, selected])
        assert view['metadata']['selected_pages'] == selected
        check_image(view['products'][2], (231, 114, 65), name+'-last')
        assert view['products'][4] == result['products'][2]
        text = await panel.evaluate('name=>ws.review(name,{mode:"text"})', name)
        assert '华南' in text['products'][0]['text'] and len(text['products']) == 1
        error = await panel.evaluate('name=>ws.review(name,{pages:"99"}).catch(e=>e.message)', name)
        assert 'Page out of range' in error, error
        assert not await panel.locator('iframe[src$="office-preview/frame.html"]').count()
    assert not external and tabs == browser.pages, external
    await panel.evaluate('ws.client.close()')


async def main():
    with tempfile.TemporaryDirectory() as tmp, patch('venus_mcp.document_review.find_tool', return_value=None):
        service = Service(Path(tmp)/'workspace', 'test-token-for-local-integration-only')
        fixtures(task_directory(service.root, 'preview'))
        async with serve(service.handle, '127.0.0.1', 0, max_size=32*1024*1024) as server, async_playwright() as p:
            service.port = server.sockets[0].getsockname()[1]
            browser = await p.chromium.launch_persistent_context(
                str(Path(tmp)/'profile'), executable_path=os.environ.get('VENUS_TEST_CHROME', p.chromium.executable_path),
                headless=True, ignore_default_args=['--disable-extensions'],
                args=[f'--disable-extensions-except={ROOT}', f'--load-extension={ROOT}', '--no-sandbox'])
            try:
                await pdf_fixtures(browser, task_directory(service.root, 'preview'))
                await exercise(browser, service)
            finally:
                await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
