"""Real Chrome OOXML parsing, paging, embedded images, cache and limits."""
import asyncio,base64,io,os,tempfile,zipfile,json
from pathlib import Path
from xml.etree import ElementTree as ET
from docx import Document
from docx.oxml import OxmlElement
from docx.enum.text import WD_BREAK
from docx.shared import Inches as WordInches
from openpyxl import Workbook
from openpyxl.drawing.image import Image as SheetImage
from pptx import Presentation
from pptx.util import Inches
from PIL import Image
from playwright.async_api import async_playwright
from integration import until
ROOT=Path(__file__).resolve().parent.parent

def fixtures():
 picture=io.BytesIO();Image.new('RGB',(20,12),(12,40,220)).save(picture,format='PNG');png=picture.getvalue()
 doc=Document();doc.add_heading('季度报告 & <重点>',level=1)
 long='长段落 <&> 😀 '+''.join(f'唯一内容{i}；' for i in range(900))
 doc.add_paragraph(long)
 table=doc.add_table(rows=2,cols=2);table.cell(0,0).text='地区';table.cell(0,1).text='金额';table.cell(1,0).text='华东';table.cell(1,1).text='1200'
 doc.add_picture(io.BytesIO(png),width=WordInches(.3));d=io.BytesIO();doc.save(d)
 # Saved Word pagination: inside a run, before/after images, and inside a table cell.
 saved=Document();para=saved.add_paragraph();run=para.add_run('第一页前半')
 run._r.append(OxmlElement('w:lastRenderedPageBreak'));run.add_text('第二页后半')
 para.add_run().add_picture(io.BytesIO(png),width=WordInches(.2))
 para.add_run()._r.append(OxmlElement('w:lastRenderedPageBreak'))
 para.add_run().add_picture(io.BytesIO(png),width=WordInches(.2));para.add_run('第三页图片后')
 cell=saved.add_table(rows=1,cols=1).cell(0,0);r=cell.paragraphs[0].add_run('第三页表格前')
 r._r.append(OxmlElement('w:lastRenderedPageBreak'));r.add_text('第四页表格后')
 manual=saved.add_paragraph('手动换页前');manual.add_run().add_break(WD_BREAK.PAGE);manual.add_run('手动换页后')
 manual.paragraph_format.page_break_before=True
 deleted=OxmlElement('w:del');deleted_run=OxmlElement('w:r');deleted_run.append(OxmlElement('w:lastRenderedPageBreak'));deleted.append(deleted_run);manual._p.append(deleted)
 saved_bytes=io.BytesIO();saved.save(saved_bytes)
 book=Workbook();sheet=book.active;sheet.title='销售 & 表';sheet.append(['shared 中文 <&>',1200,'=B1*2']);sheet['A2']='多行\n内容';sheet['B2']=45300;sheet['B2'].number_format='yyyy-mm-dd';sheet.merge_cells('A3:B3');sheet['A3']='合并内容';sheet.add_image(SheetImage(io.BytesIO(png)),'D4')
 book.create_sheet('第二页')['A1']='Second sheet';x=io.BytesIO();book.save(x)
 # Real shared-string relationship plus cached formula value, exercising both storage forms.
 zin=zipfile.ZipFile(io.BytesIO(x.getvalue()));out=io.BytesIO()
 ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
 with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as zout:
  for item in zin.infolist():
   data=zin.read(item.filename)
   if item.filename=='xl/worksheets/sheet1.xml':
    root=ET.fromstring(data)
    for c in root.iter('{'+ns+'}c'):
     if c.get('r')=='A1':
      for child in list(c):c.remove(child)
      c.set('t','s');ET.SubElement(c,'{'+ns+'}v').text='0'
     if c.get('r')=='C1':c.find('{'+ns+'}v').text='2400'
    data=ET.tostring(root)
   if item.filename=='xl/_rels/workbook.xml.rels':
    root=ET.fromstring(data);ET.SubElement(root,'{http://schemas.openxmlformats.org/package/2006/relationships}Relationship',Id='rIdShared',Type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings',Target='sharedStrings.xml');data=ET.tostring(root)
   zout.writestr(item,data)
  zout.writestr('xl/sharedStrings.xml',f'<sst xmlns="{ns}"><si><t>shared 中文 &lt;&amp;&gt;</t></si></sst>')
 rows_book=Workbook();dense=rows_book.active;dense.title='100行测试'
 for row in range(1,206):dense.cell(row,1,f'记录-{row}')
 dense['B101']='=A101';dense['C100']='BOUNDARY-100';dense['C101']='BOUNDARY-101';dense['D101']='yyyyyyyyyyyy'*300
 dense.merge_cells('E99:F102');dense['E99']='Cross page merge';dense.add_image(SheetImage(io.BytesIO(png)),'G101')
 sparse=rows_book.create_sheet('Sparse & 表');sparse['A1']='Sparse first';sparse['A201']='Sparse third page'
 rows_book.create_sheet('Empty');rows_bytes=io.BytesIO();rows_book.save(rows_bytes)
 slides=Presentation()
 for title in ['Original first','Original second']:
  slide=slides.slides.add_slide(slides.slide_layouts[1]);slide.shapes.title.text=title
  slide.placeholders[1].text='PPT 正文 <&>'
  slide.notes_slide.notes_text_frame.text='Speaker note '+title
 slide=slides.slides[0];slide.shapes.add_picture(io.BytesIO(png),Inches(1),Inches(3))
 tbl=slide.shapes.add_table(2,2,Inches(2),Inches(3),Inches(3),Inches(1)).table
 tbl.cell(0,0).text='产品';tbl.cell(1,1).text='99'
 ids=slides.slides._sldIdLst;ids.insert(0,ids[-1]);p=io.BytesIO();slides.save(p)
 bomb=io.BytesIO()
 with zipfile.ZipFile(bomb,'w',zipfile.ZIP_DEFLATED) as z:z.writestr('word/document.xml','x'*(8*1024*1024+1))
 dtd=io.BytesIO()
 with zipfile.ZipFile(dtd,'w',zipfile.ZIP_DEFLATED) as z:z.writestr('word/document.xml','<!DOCTYPE x [<!ENTITY test "hello">]><x/>')
 damaged=io.BytesIO()
 with zipfile.ZipFile(damaged,'w',zipfile.ZIP_STORED) as z:z.writestr('word/document.xml','<document><body>intact</body></document>')
 corrupt=damaged.getvalue().replace(b'intact',b'broken')
 return {'rows.xlsx':rows_bytes.getvalue(),'saved-pages.docx':saved_bytes.getvalue(),'corrupt.docx':corrupt,'report.docx':d.getvalue(),'report.xlsx':out.getvalue(),'report.pptx':p.getvalue(),'too-large.docx':bomb.getvalue(),'dtd.docx':dtd.getvalue()},long,png

async def main():
 files,long,png=fixtures()
 with tempfile.TemporaryDirectory(prefix='venus-office-test-') as tmp:
  async with async_playwright() as p:
   context=await p.chromium.launch_persistent_context(tmp,executable_path=os.environ.get('VENUS_TEST_CHROME','/home/yunzhu/.cache/ms-playwright/chromium-1187/chrome-linux/chrome'),headless=True,ignore_default_args=['--disable-extensions'],args=[f'--disable-extensions-except={ROOT}',f'--load-extension={ROOT}','--no-sandbox'])
   try:
    worker=context.service_workers[0] if context.service_workers else await context.wait_for_event('serviceworker')
    panel=await context.new_page();errors=[];panel.on('pageerror',lambda e:errors.append(str(e)))
    await panel.goto('chrome-extension://'+worker.url.split('/')[2]+'/sidepanel.html');await until(panel,"document.documentElement.dataset.venusReady==='true'")
    await panel.evaluate('''async files=>{
      const {Workspace}=await import('./src/workspace.js');const {BrowserExecutor}=await import('./src/browser-executor.js');
      window.ws=await new Workspace('office-test').init();
      for(const [path,data] of Object.entries(files))await ws.write(path,Uint8Array.from(atob(data),c=>c.charCodeAt(0)));
      window.ex=new BrowserExecutor({onEvent:()=>()=>{}},ws,new AbortController().signal);
      ex.downloads=async()=>{throw new Error('Review should not wait for downloads');};
    }''',{k:base64.b64encode(v).decode() for k,v in files.items()})
    async def review(name,**opts):return await panel.evaluate("args=>ex.tool('review_file',args)",{'file_name':name,**opts})
    async def read_all(name,limit=3000,**selection):
     chunks=[];elements=[];options={'max_chars':limit,**selection}
     for _ in range(200):
      chunk=await review(name,**options);assert len(chunk['text'])<=limit,chunk
      root=ET.fromstring(chunk['text']);elements.extend(c for c in root if c.tag!='continuation');chunks.append(chunk)
      if chunk['truncated']:
       options['offset']=chunk['next_offset']
      elif name.endswith('.xlsx') and 'page' not in selection and chunk['next_page']:
       options={'max_chars':limit,'sheet':chunk['sheet'],'page':chunk['next_page']}
      elif name.endswith('.xlsx') and 'sheet' not in selection and 'page' not in selection and chunk['sheet']<chunk['total_sheets']:
       options={'max_chars':limit,'sheet':chunk['sheet']+1,'page':1}
      else:break
     else:raise AssertionError('Pagination did not finish')
     if not name.endswith('.xlsx') and 'page' not in selection:assert len(elements)==chunks[0]['total_blocks']
     return chunks,elements
    chunks,elements=await read_all('report.docx',1500)
    assert len(chunks)>1
    assert ''.join(e.text or '' for e in elements if e.tag=='paragraph' and e.get('paragraph')=='2')==long
    assert any(e.tag=='heading' and e.text=='季度报告 & <重点>' for e in elements)
    assert any(e.get('table')=='1' and e.get('row')=='2' and e.text=='1200' for e in elements)
    image_path=next(e.get('src') for e in elements if e.tag=='image')
    image=await review(image_path);assert base64.b64decode(image['image'].split(',')[1])==png
    assert await review('report.docx',offset=chunks[1]['offset'],max_chars=1500)==chunks[1]
    _,cells=await read_all('report.xlsx')
    assert any(e.tag=='cell' and e.get('ref')=='A1' and e.text=='shared 中文 <&>' for e in cells)
    assert any(e.tag=='formula' and e.text=='B1*2' for e in cells)
    assert any(e.tag=='cell' and e.get('ref')=='C1' and e.text=='2400' and e.get('cached')=='true' for e in cells)
    assert any(e.tag=='merge' and e.get('range')=='A3:B3' for e in cells)
    assert any(e.tag=='number_format' and e.text=='yyyy-mm-dd' for e in cells)
    assert any(e.tag=='cell' and e.get('sheet')=='2' and e.text=='Second sheet' for e in cells)
    assert any(e.tag=='image' and e.get('src') for e in cells)
    _,slides=await read_all('report.pptx')
    assert next(e for e in slides if e.tag=='title').text=='Original second'
    assert any(e.tag=='notes' and e.get('slide')=='2' and 'Original first' in (e.text or '') for e in slides)
    assert any(e.tag=='cell' and e.get('slide')=='2' and e.text=='99' for e in slides)
    assert any(e.tag=='image' and e.get('src') for e in slides)
    for page,title in [(1,'Original second'),(2,'Original first')]:
     chunk=await review('report.pptx',page=page,max_chars=6000)
     assert chunk['page']==page and chunk['page_kind']=='slide' and chunk['total_pages']==2
     page_elements=list(ET.fromstring(chunk['text']))
     assert next(e for e in page_elements if e.tag=='title').text==title
     assert all(e.get('slide') in (None,str(page)) for e in page_elements)
    first=await review('rows.xlsx')
    assert first['sheet']==1 and first['page']==1 and first['total_pages']==3
    assert first['row_start']==1 and first['row_end']==100 and first['page_kind']=='worksheet_rows'
    page_one,one=await read_all('rows.xlsx',1500,page=1)
    page_two,two=await read_all('rows.xlsx',1500,page=2,sheet='100行测试')
    assert any(e.get('ref')=='A100' and e.text=='记录-100' for e in one)
    assert not any(e.get('ref')=='A101' for e in one)
    assert any(e.get('ref')=='A101' and e.text=='记录-101' for e in two)
    assert any(e.get('ref')=='A200' and e.text=='记录-200' for e in two)
    assert not any(e.get('ref') in ['A100','A201'] for e in two)
    assert ''.join(e.text or '' for e in two if e.get('ref')=='D101')=='yyyyyyyyyyyy'*300
    assert any(e.tag=='merge' and e.get('range')=='E99:F102' for e in one)
    assert any(e.tag=='merge' and e.get('range')=='E99:F102' for e in two)
    assert not any(e.tag=='image' for e in one) and any(e.tag=='image' for e in two)
    assert any(e.tag=='formula' and e.get('ref')=='B101' for e in two)
    assert len(page_two)>1 and all(r['row_start']==101 and r['row_end']==200 for r in page_two)
    gap=await review('rows.xlsx',sheet='Sparse & 表',page=2)
    assert gap['total_pages']==3 and not gap['truncated'] and '<cell' not in gap['text']
    assert gap['next_page']==3
    third=await review('rows.xlsx',sheet=2,page=3)
    assert 'Sparse third page' in third['text'] and third['row_start']==201
    empty=await review('rows.xlsx',sheet='Empty')
    assert empty['total_pages']==1 and empty['page']==1 and not empty['truncated']
    assert chunks[0]['page_kind']=='unavailable' and chunks[0]['total_pages'] is None
    saved_pages=[]
    for page in range(1,5):
     result=await review('saved-pages.docx',page=page,max_chars=6000)
     assert result['page_kind']=='last_rendered' and result['total_pages']==4
     assert not result['truncated'];saved_pages.append(list(ET.fromstring(result['text'])))
    texts=[''.join(e.text or '' for e in elements) for elements in saved_pages]
    assert texts[0]=='第一页前半',texts
    assert texts[1]=='第二页后半',texts
    assert texts[2]=='第三页图片后第三页表格前',texts
    assert '第四页表格后' in texts[3] and '手动换页前' in texts[3] and '手动换页后' in texts[3],texts
    assert sum(e.tag=='image' for e in saved_pages[1])==1
    assert sum(e.tag=='image' for e in saved_pages[2])==1
    assert any(e.get('table')=='1' and e.text=='第四页表格后' for e in saved_pages[3])
    # A v1 cache made before page markers were preserved must not override the new extraction.
    old_cache=await panel.evaluate("""async()=>{
      const result=await ws.review('saved-pages.docx');
      const hash=new DOMParser().parseFromString(result.text,'application/xml').documentElement.getAttribute('source');
      const tmp=await ws.handle.getDirectoryHandle('.tmp');const cacheRoot=await tmp.getDirectoryHandle('review-office');const folder=await cacheRoot.getDirectoryHandle(hash);await folder.removeEntry('v3-docx.json');
      await ws.write(`.tmp/review-office/${hash}/v1-docx.json`,JSON.stringify({version:1,digest:hash,format:'docx',blocks:['<paragraph>stale cache</paragraph>']}));
      return ws.review('saved-pages.docx',{page:2});
    }""")
    assert old_cache['total_pages']==4 and '第二页后半' in old_cache['text'] and 'stale cache' not in old_cache['text']
    for name,opts,expected in [('rows.xlsx',{'page':4},'out of range'),('rows.xlsx',{'sheet':'Missing'},'Unknown XLSX sheet'),('report.docx',{'sheet':1},'only to XLSX'),('report.docx',{'page':1},'no w:lastRenderedPageBreak'),('saved-pages.docx',{'page':5},'out of range'),('corrupt.docx',{},'checksum'),('too-large.docx',{},'extraction limit'),('dtd.docx',{},'DTD'),('report.docx',{'max_chars':6001},'max_chars'),('report.docx',{'offset':-1},'offset'),('report.pptx',{'page':3},'out of range'),('report.docx',{'page':0},'page')]:
     try:await review(name,**opts)
     except Exception as e:assert expected in str(e),str(e)
     else:raise AssertionError('Expected failure: '+name)
    await panel.evaluate("ws.write('bad.docx',new Uint8Array([1,2,3]))")
    try:await review('bad.docx')
    except Exception as e:assert 'ZIP' in str(e)
    else:raise AssertionError('Malformed file accepted')
    await panel.reload();await until(panel,"document.documentElement.dataset.venusReady==='true'")
    cached=await panel.evaluate("async()=>{const {Workspace}=await import('./src/workspace.js');return (await new Workspace('office-test').init()).review('report.docx',{max_chars:1500});}")
    assert cached==chunks[0]
    regenerated=await panel.evaluate('''async()=>{
      const {Workspace}=await import('./src/workspace.js');const ws=await new Workspace('office-test').init();
      const initial=await ws.review('report.docx',{max_chars:1500});
      const hash=new DOMParser().parseFromString(initial.text,'application/xml').documentElement.getAttribute('source');
      const path=`.tmp/review-office/${hash}/v3-docx.json`;
      const cache=JSON.parse(await (await ws.read(path)).text());cache.blocks=['<invalid>'];
      await ws.write(path,JSON.stringify(cache));
      return ws.review('report.docx',{max_chars:1500});
    }''')
    assert regenerated==chunks[0]
    new_doc=Document();new_doc.add_paragraph('Changed document');stream=io.BytesIO();new_doc.save(stream)
    changed=await panel.evaluate('''async data=>{
      const {Workspace}=await import('./src/workspace.js');const ws=await new Workspace('office-test').init();
      await ws.write('report.docx',Uint8Array.from(atob(data),c=>c.charCodeAt(0)));return ws.review('report.docx');
    }''',base64.b64encode(stream.getvalue()).decode())
    assert 'Changed document' in changed['text'] and '季度报告' not in changed['text']
    assert not errors,errors
    print('PASS: actual DOCX/XLSX/PPTX, ordered content, lossless bounded XML paging, shared strings/formulas/styles, images, cache reload, parsing limits saved Word page boundaries and XLSX 100-row worksheet pages.',flush=True)
   finally:await context.close()

asyncio.run(main())
