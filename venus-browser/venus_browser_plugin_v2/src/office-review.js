import {OfficeZip} from './office-zip.js';
export const OFFICE_MAX_CHARS=6000;
const MAX_BLOCKS=30000,MAX_XML=4*1024*1024;
const formats=new Set(['docx','xlsx','pptx']);
const CACHE_VERSION=3;
const WORD_NAMESPACES=new Set(['http://schemas.openxmlformats.org/wordprocessingml/2006/main','http://purl.oclc.org/ooxml/wordprocessingml/main']);
const all=(node,name)=>[...node.getElementsByTagNameNS('*',name)];
const children=(node,name)=>[...node.children].filter(n=>!name||n.localName===name);
const first=(node,name)=>all(node,name)[0];
const attr=(node,name)=>node?[...node.attributes].find(a=>a.localName===name)?.value||'':'';
export const escapeXml=value=>String(value??'').replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g,'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&apos;');
const attributes=values=>Object.entries(values).filter(([,v])=>v!==undefined&&v!=='').map(([k,v])=>` ${k}="${escapeXml(v)}"`).join('');
function resolvePart(base,target) {
  if(/[\\\0?#]/.test(target))throw new Error('Invalid Office relationship path');
  const url=new URL(target,`https://office.invalid/${base}`);
  if(url.origin!=='https://office.invalid')throw new Error('External Office relationship is not read');
  const path=decodeURIComponent(url.pathname.slice(1));
  if(path.split('/').some(p=>!p||p==='.'||p==='..')||/[\\\0:]/.test(path))throw new Error('Invalid Office relationship path');
  return path;
}
async function relationships(zip,part) {
  const slash=part.lastIndexOf('/'),name=part.slice(slash+1);
  const path=(slash<0?'':part.slice(0,slash+1))+'_rels/'+name+'.rels';
  const doc=await zip.xml(path,true),result=new Map();
  for(const rel of doc?all(doc,'Relationship'):[]) {
    const external=attr(rel,'TargetMode')==='External';
    result.set(attr(rel,'Id'),{type:attr(rel,'Type').split('/').at(-1),external,
      path:external?'':resolvePart(part,attr(rel,'Target'))});
  }
  return result;
}
function plainText(node) {
  const parts=[];
  function visit(n) {
    if(['del','moveFrom','rPh'].includes(n.localName))return;
    if(n.localName==='t'){parts.push(n.textContent);return;}
    if(n.localName==='tab')parts.push('\t');
    if(n.localName==='br')parts.push('\n');
    for(const child of n.children)visit(child);
  }
  visit(node);return parts.join('');
}
function collector() {
  const blocks=[];let size=0;
  function add(tag,attrs={},text='') {
    // Split long paragraphs/cells into numbered pieces without breaking XML or losing text.
    const head=`<${tag}${attributes(attrs)}`,tail=`</${tag}>`;
    if(head.length>450)throw new Error('Office structural label exceeds review limits');
    let chunk='',part=1;
    function push(last) {
      const block=`${head} part="${part++}" last_part="${last}">${chunk}${tail}`;
      size+=block.length;if(blocks.length>=MAX_BLOCKS||size>MAX_XML)throw new Error('Office review exceeds 30,000 blocks or 4 MB of extracted XML. Split the document.');
      blocks.push(block);chunk='';
    }
    for(const char of String(text)) {
      const escaped=escapeXml(char);if(chunk.length+escaped.length>600)push(false);chunk+=escaped;
    }
    push(true);
  }
  return {blocks,add};
}
async function extract(zip,format,workspace,digest,signal) {
  const {blocks,add}=collector();const imageFiles=new Map();let images=0,operations=0;
  const tick=async()=>{signal?.throwIfAborted();if(++operations%100===0)await new Promise(resolve=>setTimeout(resolve,0));};
  async function pictures(node,rels,context) {
    const refs=[...all(node,'blip').map(n=>attr(n,'embed')||attr(n,'link')),...all(node,'imagedata').map(n=>attr(n,'id'))].filter(Boolean);
    for(const id of refs) {
      const rel=rels.get(id);
      if(!rel||rel.external){add('image',{...context,status:'external-or-missing'});continue;}
      const ext=rel.path.split('.').at(-1).toLowerCase();
      if(!['png','jpg','jpeg','webp','gif'].includes(ext)){add('image',{...context,format:ext,status:'unsupported-image-format'});continue;}
      let path=imageFiles.get(rel.path);
      if(!path) {
        if(images>=64){add('image',{...context,status:'image-extraction-limit'});continue;}
        path=`.tmp/review-office/${digest}/image-${++images}.${ext}`;
        const bytes=await zip.read(rel.path);await workspace.write(path,bytes,false,signal);imageFiles.set(rel.path,path);
      }
      const description=attr(first(node,'docPr')||first(node,'cNvPr'),'descr');
      add('image',{...context,src:path},description);
    }
    if(all(node,'chart').length||all(node,'relIds').length)add('unsupported',{...context,kind:'chart-or-diagram'},'Visual rendering is not included.');
  }
  if(format==='docx') {
    const part='word/document.xml',doc=await zip.xml(part),rels=await relationships(zip,part),body=first(doc,'body');
    if(!body)throw new Error('DOCX main body missing');
    let paragraph=0,table=0;
    async function walk(node,context={}) {
      for(const child of node.children) {
        await tick();
        if(child.localName==='p') {
          const style=attr(first(child,'pStyle'),'val');
          const num=attr(first(child,'numId'),'val'),level=attr(first(child,'ilvl'),'val');
          const ctx={...context,paragraph:++paragraph,style:style.slice(0,80),list:num,level};
          const tag=/^heading/i.test(style)?'heading':'paragraph';
          let text='',segment=0,hasContent=false;
          const flush=()=>{
            if(text){add(tag,{...ctx,segment:++segment},text);text='';hasContent=true;}
          };
          // A rendered break can be inside a run or a table cell. Preserve the
          // exact inline order so text and images stay on their saved side.
          async function inline(node) {
            const word=WORD_NAMESPACES.has(node.namespaceURI);
            if(word && ['del','moveFrom','pPr','rPr'].includes(node.localName))return;
            if(word && node.localName==='lastRenderedPageBreak') {
              flush();add('page_break',{source:'lastRenderedPageBreak'});hasContent=true;return;
            }
            if(word && node.localName==='t'){text+=node.textContent;return;}
            if(word && node.localName==='tab'){text+='\t';return;}
            if(word && node.localName==='br'){text+='\n';return;}
            if(word && ['drawing','pict','object'].includes(node.localName)) {
              flush();await pictures(node,rels,{...ctx,segment:++segment});hasContent=true;return;
            }
            for(const element of node.children)await inline(element);
          }
          await inline(child);flush();
          if(!hasContent)add(tag,{...ctx,segment:1});
        } else if(child.localName==='tbl') {
          const id=++table;let row=0;
          for(const tr of children(child,'tr')) {row++;let column=0;
            for(const tc of children(tr,'tc'))await walk(tc,{table:id,row,column:++column,colspan:attr(first(tc,'gridSpan'),'val'),vertical_merge: first(tc,'vMerge')?(attr(first(tc,'vMerge'),'val')||'continue'):''});
          }
        } else if(!['del','moveFrom','sectPr'].includes(child.localName))await walk(child,context);
      }
    }
    await walk(body);
  } else if(format==='xlsx') {
    const part='xl/workbook.xml',doc=await zip.xml(part),rels=await relationships(zip,part);
    const date1904=['1','true'].includes(attr(first(doc,'workbookPr'),'date1904'));
    add('workbook',{date_system:date1904?'1904':'1900'},'Numeric values and formula results are stored values; formulas are not recalculated.');
    const stringsRel=[...rels.values()].find(r=>r.type==='sharedStrings'&&!r.external);
    const stringsDoc=stringsRel?await zip.xml(stringsRel.path):null;
    const strings=stringsDoc?all(stringsDoc,'si').map(plainText):[];
    const stylesRel=[...rels.values()].find(r=>r.type==='styles'&&!r.external);
    const styles=stylesRel?await zip.xml(stylesRel.path):null;
    const numberFormats=new Map(styles?all(styles,'numFmt').map(n=>[attr(n,'numFmtId'),attr(n,'formatCode')]):[]);
    const xfs=styles&&first(styles,'cellXfs')?children(first(styles,'cellXfs'),'xf'):[];
    for(const [index,sheet] of all(doc,'sheet').entries()) {
      await tick();const rel=rels.get(attr(sheet,'id'));if(!rel||rel.external)throw new Error('Missing XLSX worksheet relationship');
      const ctx={sheet:index+1,name:attr(sheet,'name'),state:attr(sheet,'state')||'visible'};
      const sheetDoc=await zip.xml(rel.path),rows=all(sheetDoc,'row');
      let previousRow=0;
      const rowNumbers=rows.map(row=>{
        const number=Number(attr(row,'r')||previousRow+1);
        if(!Number.isInteger(number)||number<1||number>1048576)throw new Error('Invalid XLSX row number');
        previousRow=number;return number;
      });
      add('sheet',{...ctx,last_row:rowNumbers.reduce((max,n)=>Math.max(max,n),0)});
      for(const [rowIndex,row] of rows.entries()) {
        await tick();let nextColumn=1;
        for(const cell of children(row,'c')) {
          let column='',number=nextColumn;
          while(number){number--;column=String.fromCharCode(65+number%26)+column;number=Math.floor(number/26);}
          const reference=attr(cell,'r')||`${column}${rowNumbers[rowIndex]}`;
          const match=/^([A-Z]{1,3})([1-9][0-9]*)$/.exec(reference);
          if(!match||Number(match[2])>1048576)throw new Error('Invalid XLSX cell reference');
          nextColumn=[...match[1]].reduce((n,c)=>n*26+c.charCodeAt(0)-64,0)+1;
          const type=attr(cell,'t'),value=first(cell,'v')?.textContent||'',formula=first(cell,'f');
          const style=xfs[Number(attr(cell,'s')||0)],formatId=attr(style,'numFmtId');
          const cc={sheet:index+1,name:ctx.name,ref:reference,row_hidden:attr(row,'hidden'),type:type||'n',num_fmt_id:formatId};
          if(numberFormats.has(formatId))add('number_format',{sheet:index+1,ref:cc.ref},numberFormats.get(formatId));
          if(formula)add('formula',{sheet:index+1,ref:cc.ref,formula_type:attr(formula,'t'),shared_index:attr(formula,'si'),range:attr(formula,'ref')},formula.textContent);
          let text=value;
          if(type==='s') {
            if(!/^\d+$/.test(value)||strings[Number(value)]===undefined)throw new Error('Invalid XLSX shared string reference');
            text=strings[Number(value)];
          } else if(type==='inlineStr')text=plainText(cell);
          if(text||formula)add('cell',{...cc,cached:formula?'true':''},text);
        }
      }
      for(const merge of all(sheetDoc,'mergeCell'))add('merge',{sheet:index+1,range:attr(merge,'ref')});
      const sheetRels=await relationships(zip,rel.path);
      for(const drawing of all(sheetDoc,'drawing')) {
        const d=sheetRels.get(attr(drawing,'id'));if(!d||d.external)continue;
        const drawingDoc=await zip.xml(d.path),drawingRels=await relationships(zip,d.path);
        for(const anchor of children(drawingDoc.documentElement)) {
          const from=first(anchor,'from');
          await pictures(anchor,drawingRels,{sheet:index+1,row:first(from||anchor,'row')?.textContent,column:first(from||anchor,'col')?.textContent,anchor_index_base:0});
        }
      }
    }
  } else {
    const part='ppt/presentation.xml',doc=await zip.xml(part),rels=await relationships(zip,part);
    let slide=0;
    for(const slideId of all(doc,'sldId')) {
      await tick();slide++;
      // sldId contains both a numeric id and an r:id relationship.
      const rid=[...slideId.attributes].find(a=>a.localName==='id'&&a.namespaceURI)?.value;
      const rel=rels.get(rid);if(!rel||rel.external)throw new Error('Missing PPTX slide relationship');
      const slideDoc=await zip.xml(rel.path),slideRels=await relationships(zip,rel.path);
      add('slide',{number:slide,hidden:attr(slideDoc.documentElement,'show')==='0'});
      let shape=0;
      async function shapes(node) {
        for(const child of node.children) {
          await tick();
          if(child.localName==='grpSp'){await shapes(child);continue;}
          if(!['sp','pic','graphicFrame','cxnSp'].includes(child.localName))continue;
          const ctx={slide,shape:++shape};const placeholder=attr(first(child,'ph'),'type');
          const table=first(child,'tbl');
          if(table) {
            let row=0;for(const tr of children(table,'tr')) {row++;let column=0;
              for(const tc of children(tr,'tc'))add('cell',{...ctx,row,column:++column,colspan:attr(tc,'gridSpan'),rowspan:attr(tc,'rowSpan')},all(tc,'p').map(plainText).join('\n'));
            }
          } else for(const p of all(child,'p'))add(['title','ctrTitle'].includes(placeholder)?'title':'paragraph',{...ctx,level:attr(first(p,'pPr'),'lvl')},plainText(p));
          await pictures(child,slideRels,ctx);
        }
      }
      const tree=first(slideDoc,'spTree');if(tree)await shapes(tree);
      const notes=[...slideRels.values()].find(r=>r.type==='notesSlide'&&!r.external);
      if(notes) {
        const notesDoc=await zip.xml(notes.path);
        for(const sp of all(notesDoc,'sp'))if(attr(first(sp,'ph'),'type')==='body')for(const p of all(sp,'p'))add('notes',{slide},plainText(p));
      }
    }
  }
  return blocks;
}
// Page boundaries for DOCX/PPTX. XLSX uses sheet-specific row ranges below.
export function officePages(blocks,format) {
  const pages=[];let start=0;
  for(let i=0;i<blocks.length;i++) {
    if(format==='docx') {
      if(/^<page_break source="lastRenderedPageBreak"(?:\s|>)/.test(blocks[i])) {
        // Leading/consecutive markers preserve empty saved pages too.
        pages.push({start,end:i});start=i;
      }
      continue;
    }
    if(/^<slide\s/.test(blocks[i]) && i>start){pages.push({start,end:i});start=i;}
  }
  if(format==='docx' && !pages.length)return [];
  if(format==='pptx' && !blocks.length)return [];
  pages.push({start,end:blocks.length});return pages;
}
export function officeOptions(options={}) {
  const offset=options.offset??0,maxChars=options.max_chars??3000,page=options.page;
  if(!Number.isInteger(offset)||offset<0)throw new Error('offset must be a nonnegative block index');
  if(page!==undefined && (!Number.isInteger(page)||page<1))throw new Error('page must be a positive integer (1-based)');
  if(!Number.isInteger(maxChars)||maxChars<1500||maxChars>OFFICE_MAX_CHARS)throw new Error('max_chars must be 1500–6000');
  const sheet=options.sheet;
  if(sheet!==undefined && !(Number.isInteger(sheet)&&sheet>=1) && !(typeof sheet==='string'&&sheet.length>0&&sheet.length<=31))throw new Error('sheet must be a 1-based index or an exact worksheet name');
  return {offset,maxChars,page,sheet};
}
function blockInfo(block) {
  const header=block.slice(0,block.indexOf('>')+1);
  const entities={'&quot;':'"','&apos;':"'",'&lt;':'<','&gt;':'>','&amp;':'&'};
  const attrs=Object.fromEntries([...header.matchAll(/([a-z_]+)="([^"]*)"/g)].map(([,k,v])=>[k,v.replace(/&(?:quot|apos|lt|gt|amp);/g,e=>entities[e])]));
  return {tag:/^<([a-z_]+)/.exec(header)?.[1],attrs};
}
function xlsxChunk(blocks,options,digest) {
  const {maxChars,sheet}=officeOptions(options),page=options.page??1;
  const sheets=new Map(),records=[];let dateSystem='1900';
  for(const [index,block] of blocks.entries()) {
    const {tag,attrs:a}=blockInfo(block);
    if(tag==='workbook'){dateSystem=a.date_system||dateSystem;continue;}
    if(tag==='sheet') {
      const id=Number(a.sheet),last=Number(a.last_row||0);
      if(!Number.isInteger(id)||id<1||!Number.isInteger(last)||last<0||last>1048576)throw new Error('Invalid cached XLSX sheet metadata');
      sheets.set(id,{index:id,name:a.name,state:a.state,last_row:last});continue;
    }
    if(!a.sheet)continue;
    const id=Number(a.sheet);let start=1,end=1;
    if(tag==='merge') {
      const range=/^\$?[A-Z]+\$?([1-9][0-9]*)(?::\$?[A-Z]+\$?([1-9][0-9]*))?$/.exec(a.range||'');
      if(!range)throw new Error('Invalid XLSX merged range');
      start=Number(range[1]);end=Number(range[2]||range[1]);
    } else if(a.ref) {
      const ref=/^[A-Z]+([1-9][0-9]*)$/.exec(a.ref);
      if(!ref)throw new Error('Invalid cached XLSX cell reference');
      start=end=Number(ref[1]);
    } else if(a.row!==undefined)start=end=Number(a.row)+(a.anchor_index_base==='0'?1:0);
    // Absolute (unanchored) drawings have no row: expose them on the first page.
    if(!Number.isInteger(start)||!Number.isInteger(end)||start<1||end<start||end>1048576)throw new Error('Invalid XLSX row range');
    records.push({index,block,sheet:id,start,end});
    const metadata=sheets.get(id);if(metadata)metadata.last_row=Math.max(metadata.last_row,end);
  }
  const chosen=sheet===undefined?sheets.values().next().value:typeof sheet==='number'?sheets.get(sheet):[...sheets.values()].find(s=>s.name===sheet);
  if(!chosen)throw new Error(`Unknown XLSX sheet; use an index from 1 to ${sheets.size} or an exact name`);
  const totalPages=Math.max(1,Math.ceil(chosen.last_row/100));
  if(page>totalPages)throw new Error(`page out of range: total_pages=${totalPages} for sheet ${chosen.index}`);
  const rowStart=(page-1)*100+1,rowEnd=page*100;
  const selected=records.filter(r=>r.sheet===chosen.index&&r.start<=rowEnd&&r.end>=rowStart);
  const offset=options.offset??selected[0]?.index??0;
  let at=selected.findIndex(r=>r.index===offset);
  if(!selected.length) {if(offset!==0)throw new Error('Empty XLSX page requires offset 0');at=0;}
  else if(at<0)throw new Error('offset is not in the selected XLSX sheet/page; use the returned next_offset');
  const open=`<document format="xlsx" source="${digest}" page_kind="worksheet_rows" page="${page}" total_pages="${totalPages}" sheet="${chosen.index}" sheet_name="${escapeXml(chosen.name)}" row_start="${rowStart}" row_end="${rowEnd}" last_row="${chosen.last_row}" date_system="${dateSystem}" offset="${offset}">\n`;
  const footer='</document>';let text=open,index=at;
  while(index<selected.length&&text.length+selected[index].block.length+1+200+footer.length<=maxChars)text+=selected[index++].block+'\n';
  if(index===at&&index<selected.length)throw new Error('Increase max_chars to fit the next XML block');
  const truncated=index<selected.length,nextOffset=truncated?selected[index].index:null;
  const nextPage=!truncated&&page<totalPages?page+1:null;
  text+=`<continuation truncated="${truncated}"${truncated?` next_offset="${nextOffset}"`:''}${nextPage?` next_page="${nextPage}"`:''}/>`+'\n'+footer;
  return {format:'office_xml',document_type:'xlsx',text,offset,next_offset:nextOffset,total_blocks:blocks.length,truncated,
    page,page_kind:'worksheet_rows',total_pages:totalPages,next_page:nextPage,sheet:chosen.index,sheet_name:chosen.name,
    row_start:rowStart,row_end:rowEnd,last_row:chosen.last_row,total_sheets:sheets.size,
    sheets:[...sheets.values()].slice(0,20),sheets_truncated:sheets.size>20,
    note:'Each page covers 100 original worksheet row numbers, including empty rows. Empty cells are omitted. Keep sheet and page when using next_offset, then use next_page. Shared merges appear on every overlapping page; images use their anchor row (absolute drawings appear on page 1). Values/formula results are stored, not recalculated; numeric formatting is not rendered. Images are workspace file references. At most 20 sheet names are listed; other sheets can be selected by 1-based index.'};
}
export function officeChunk(blocks,format,options={},digest='') {
  const {maxChars,page,sheet}=officeOptions(options);
  if(format==='xlsx')return xlsxChunk(blocks,options,digest);
  if(sheet!==undefined)throw new Error('sheet applies only to XLSX');
  const pages=officePages(blocks,format);
  const unavailable=format==='docx'&&!pages.length;
  const pageKind=format==='docx'?(unavailable?'unavailable':'last_rendered'):'slide';
  const totalPages=unavailable?null:pages.length;
  if(page!==undefined && unavailable)throw new Error('DOCX has no w:lastRenderedPageBreak markers; saved pagination unavailable. Omit page and use offset to read the content.');
  if(page!==undefined && page>pages.length)throw new Error(`page out of range: total_pages=${pages.length} (1-based)`);
  const selected=page===undefined?{start:0,end:blocks.length}:pages[page-1];
  const offset=options.offset??selected.start;
  if(offset<selected.start||offset>selected.end)throw new Error(`offset must be within selected range ${selected.start}–${selected.end}`);
  const open=`<document format="${format}" source="${digest}" offset="${offset}" total_blocks="${blocks.length}" page_kind="${pageKind}" total_pages="${totalPages??'unknown'}"${page===undefined?'':` page="${page}"`}>\n`;
  const footer='</document>';let text=open,index=offset;
  while(index<selected.end&&text.length+blocks[index].length+1+200+footer.length<=maxChars)text+=blocks[index++]+'\n';
  if(index===offset&&index<selected.end)throw new Error('Increase max_chars to fit the next XML block');
  const truncated=index<selected.end;
  const nextPage=page!==undefined && !truncated && page<pages.length?page+1:null;
  text+=`<continuation truncated="${truncated}"${truncated?` next_offset="${index}"`:''}${nextPage?` next_page="${nextPage}"`:''}/>`+'\n'+footer;
  return {format:'office_xml',document_type:format,text,offset,next_offset:truncated?index:null,total_blocks:blocks.length,truncated,
    page:page??null,page_kind:pageKind,total_pages:totalPages,next_page:nextPage,
    note:'Partial semantic extraction, not visual layout. DOCX last_rendered follows saved w:lastRenderedPageBreak markers, which can be stale/incomplete; it is not newly calculated pagination or printed page-number labels. DOCX unavailable means no markers: omit page and use offset. PPTX slide is the original slide index. When page is selected, truncated/next_offset refer only to that page; keep the same page when continuing. Images are workspace file references; charts, layout, and embedded objects are not rendered. Formula values may be stale.'};
}
export async function reviewOffice(file,path,workspace,options={},signal) {
  officeOptions(options);signal?.throwIfAborted();
  const format=path.split('.').at(-1).toLowerCase();if(!formats.has(format))throw new Error('Unsupported Office format');
  const bytes=new Uint8Array(await file.arrayBuffer());signal?.throwIfAborted();
  const digest=[...new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))].map(b=>b.toString(16).padStart(2,'0')).join('').slice(0,24);
  const cachePath=`.tmp/review-office/${digest}/v${CACHE_VERSION}-${format}.json`;
  let blocks;
  try {
    const cached=JSON.parse(await (await workspace.read(cachePath)).text());
    if(cached.version===CACHE_VERSION&&cached.digest===digest&&cached.format===format&&Array.isArray(cached.blocks)&&cached.blocks.length<=MAX_BLOCKS&&cached.blocks.every(b=>typeof b==='string'&&b.length<=1300)&&cached.blocks.reduce((n,b)=>n+b.length,0)<=MAX_XML) {
      const xml='<cache>'+cached.blocks.join('')+'</cache>';
      if(!/<!DOCTYPE|<!ENTITY/i.test(xml)) {
        const parsed=new DOMParser().parseFromString(xml,'application/xml');
        if(!parsed.getElementsByTagName('parsererror').length && parsed.documentElement.children.length===cached.blocks.length)blocks=cached.blocks;
      }
    }
  } catch(error) {if(error.name!=='NotFoundError'&&!(error instanceof SyntaxError))throw error;}
  if(!blocks) {
    blocks=await extract(new OfficeZip(bytes,signal),format,workspace,digest,signal);
    await workspace.write(cachePath,JSON.stringify({version:CACHE_VERSION,digest,format,blocks}),false,signal);
  }
  signal?.throwIfAborted();return {...officeChunk(blocks,format,options,digest),file_name:path};
}
