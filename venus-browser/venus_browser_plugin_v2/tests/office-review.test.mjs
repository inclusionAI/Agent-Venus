import test from 'node:test';
import assert from 'node:assert/strict';
import {officeChunk,officeOptions,escapeXml} from '../src/office-review.js';
import {OfficeZip} from '../src/office-zip.js';
import {compileContext,validateValue} from '../src/context-compiler.js';
import {TOOL_DEFINITIONS} from '../src/tool-definitions.js';

test('Office chunks keep complete records and provide a lossless continuation cursor',()=>{
  const records=Array.from({length:100},(_,n)=>`<paragraph index="${n}">${escapeXml('复杂<&"😀'.repeat(12))}</paragraph>`);
  const seen=[];let offset=0;
  do {
    const result=officeChunk(records,'docx',{offset,max_chars:1500});
    assert.ok(result.text.length<=1500);assert.match(result.text,/<\/document>$/);
    const got=[...result.text.matchAll(/<paragraph[^>]*>[\s\S]*?<\/paragraph>/g)].map(m=>m[0]);
    assert.ok(got.length);seen.push(...got);offset=result.next_offset;
    assert.equal(result.truncated,offset!==null);
  }while(offset!==null);
  assert.deepEqual(seen,records);
  assert.throws(()=>officeOptions({max_chars:6001}));assert.throws(()=>officeOptions({offset:-1}));
  assert.throws(()=>officeChunk(records,'docx',{offset:101}));
});

test('Office history retains complete tool products until the context checkpoint',()=>{
  const turns=Array.from({length:8},(_,step)=>({step:step+1,message:{role:'assistant',content:'review',tool_calls:[]},results:[]}));
  for(const turn of turns)for(let i=0;i<5;i++) {
    const id=`${turn.step}-${i}`;turn.message.tool_calls.push({id,type:'function',function:{name:'review_file',arguments:JSON.stringify({file_name:'report.docx',offset:i})}});
    turn.results.push({id,name:'review_file',ok:true,result:{format:'office_xml',file_name:'report.xlsx',offset:i,sheet:2,page:3,text:`<document>${'A'.repeat(2800)}</document>`}});
  }
  const messages=compileContext({turns,task:'review',userTurns:[],observation:{}});
  const tools=messages.filter(m=>m.role==='tool');assert.equal(tools.length,40);
  const bodies=tools.map(m=>JSON.parse(m.content).result.value[0].value);
  assert.ok(bodies.every(b=>b.format==='office_xml'&&!b.content_omitted));
  assert.ok(bodies.every(b=>b.sheet===2&&b.page===3));assert.match(bodies.at(-1).text,/<\/document>$/);
  for(const m of messages.filter(m=>m.role==='assistant'&&!m.tool_calls))assert.ok(!m.content.includes('AAAA'));
  assert.deepEqual(tools.map(m=>m.tool_call_id),messages.flatMap(m=>(m.tool_calls||[]).map(c=>c.id)));
});

test('Office paging arguments are exposed and corrupt/non-ZIP documents fail clearly',()=>{
  const definition=TOOL_DEFINITIONS.find(t=>t.function.name==='review_file').function;
  assert.equal(definition.strict,true);
  const schema=definition.parameters;
  validateValue({file_name:'report.docx'},schema);
  validateValue({file_name:'report.pptx',pages:[2],mode:'image'},schema);
  assert.throws(()=>validateValue({file_name:'report.pdf',pages:[0]},schema));
  validateValue({file_name:'report.txt',offset:2,limit:5,allow_large:true},schema);
  assert.throws(()=>validateValue({file_name:'report.txt',offset:0},schema));
  assert.throws(()=>new OfficeZip(new Uint8Array(10)),/ZIP/);
  assert.throws(()=>new OfficeZip(new TextEncoder().encode('not an office archive'.repeat(5))),/ZIP/);
});

test('page selects real PPTX slides and long slides can continue without leaking into the next slide',()=>{
  const slide=n=>`<slide number="${n}"></slide>`;
  const text=(n,i)=>`<paragraph slide="${n}" index="${i}">${'x'.repeat(500)}</paragraph>`;
  const records=[slide(1),text(1,1),slide(2),...Array.from({length:8},(_,i)=>text(2,i)),slide(3),text(3,1)];
  let options={page:2,max_chars:1500};const selected=[];
  do {
    const r=officeChunk(records,'pptx',options);
    assert.equal(r.page_kind,'slide');assert.equal(r.total_pages,3);assert.equal(r.page,2);
    assert.ok(!r.text.includes('slide="1"')&&!r.text.includes('slide="3"'));
    selected.push(...[...r.text.matchAll(/<(?:slide|paragraph)\b[^>]*>[\s\S]*?<\/(?:slide|paragraph)>/g)].map(m=>m[0]));
    if(!r.truncated){assert.equal(r.next_page,3);break;}
    assert.equal(r.next_page,null);options={...options,offset:r.next_offset};
  }while(true);
  assert.deepEqual(selected,records.slice(2,11));
  assert.throws(()=>officeChunk(records,'pptx',{page:4}),/page out of range/);
  assert.throws(()=>officeChunk(records,'pptx',{page:2,offset:0}),/selected range/);
  assert.throws(()=>officeOptions({page:0}),/positive integer/);
});

test('XLSX pages select original row numbers within a worksheet and preserve bounded continuation',()=>{
  const records=[
    '<workbook date_system="1900"></workbook>',
    '<sheet sheet="1" name="Sales &amp; Data" last_row="205"></sheet>',
    ...Array.from({length:205},(_,i)=>`<cell sheet="1" ref="A${i+1}">${'x'.repeat(40)}-${i+1}</cell>`),
    '<formula sheet="1" ref="B101">A101*2</formula>',
    '<cell sheet="1" ref="B101" cached="true">10</cell>',
    '<merge sheet="1" range="A99:B102"></merge>',
    '<image sheet="1" row="100" anchor_index_base="0" src="image.png"></image>',
    '<sheet sheet="2" name="Other" last_row="201"></sheet>',
    '<cell sheet="2" ref="A1">first</cell>',
    '<cell sheet="2" ref="A201">last</cell>',
    '<sheet sheet="3" name="Empty" last_row="0"></sheet>',
  ];
  const first=officeChunk(records,'xlsx');
  assert.equal(first.page,1);assert.equal(first.sheet,1);assert.equal(first.row_start,1);assert.equal(first.row_end,100);
  assert.equal(first.total_pages,3);assert.equal(first.page_kind,'worksheet_rows');assert.equal(first.total_sheets,3);
  let options={page:2,sheet:'Sales & Data',max_chars:1500};const found=[];
  do {
    const r=officeChunk(records,'xlsx',options);
    assert.ok(r.text.length<=1500);assert.equal(r.row_start,101);assert.equal(r.row_end,200);
    assert.ok(!r.text.includes('ref="A100"')&&!r.text.includes('ref="A201"'));
    assert.ok(!r.text.includes('>first<'));assert.equal(r.sheet_name,'Sales & Data');
    found.push(...r.text.split('\n').slice(1,-2));
    if(!r.truncated){assert.equal(r.next_page,3);break;}
    assert.equal(r.next_page,null);options={...options,offset:r.next_offset};
  }while(true);
  assert.equal(found.filter(b=>b.startsWith('<cell')).length,101);
  assert.equal(found.filter(b=>b.startsWith('<formula')).length,1);
  assert.equal(found.filter(b=>b.startsWith('<merge')).length,1);
  assert.equal(found.filter(b=>b.startsWith('<image')).length,1);
  const empty=officeChunk(records,'xlsx',{sheet:2,page:2});
  assert.equal(empty.total_pages,3);assert.equal(empty.truncated,false);assert.equal(empty.next_page,3);assert.ok(!empty.text.includes('<cell'));
  assert.match(officeChunk(records,'xlsx',{sheet:2,page:3}).text,/>last</);
  assert.equal(officeChunk(records,'xlsx',{sheet:'Empty'}).total_pages,1);
  assert.throws(()=>officeChunk(records,'xlsx',{sheet:2,page:4}),/out of range/);
  assert.throws(()=>officeChunk(records,'xlsx',{sheet:'Missing'}),/Unknown XLSX sheet/);
  assert.throws(()=>officeChunk(records,'docx',{sheet:1}),/only to XLSX/);
});

test('DOCX pages follow only saved break markers, including empty pages, and never character counts',()=>{
  const marker='<page_break source="lastRenderedPageBreak" part="1" last_part="true"></page_break>';
  const p=n=>`<paragraph>${n}</paragraph>`;
  const records=[marker,p('page 2 before'),p('page 2 after'),marker,marker,p('page 4'),marker];
  for(const [page,expected] of [[1,[]],[2,[marker,p('page 2 before'),p('page 2 after')]],[3,[marker]],[4,[marker,p('page 4')]],[5,[marker]]]) {
    const r=officeChunk(records,'docx',{page});
    assert.equal(r.page_kind,'last_rendered');assert.equal(r.total_pages,5);
    assert.deepEqual(r.text.split('\n').slice(1,-2),expected);
  }
  const noMarkers=Array.from({length:30},()=>p('text'.repeat(150)));
  const r=officeChunk(noMarkers,'docx');
  assert.equal(r.page_kind,'unavailable');assert.equal(r.total_pages,null);assert.equal(r.truncated,true);
  assert.throws(()=>officeChunk(noMarkers,'docx',{page:1}),/no w:lastRenderedPageBreak/);
  const longSlide=[...noMarkers,marker,p('next page')];
  let options={page:1,max_chars:1500},count=0;
  do {
    const chunk=officeChunk(longSlide,'docx',options);assert.equal(chunk.total_pages,2);
    assert.ok(!chunk.text.includes('next page'));count+=(chunk.text.match(/<paragraph>/g)||[]).length;
    if(!chunk.truncated){assert.equal(chunk.next_page,2);break;}
    options={...options,offset:chunk.next_offset};
  }while(true);
  assert.equal(count,30);
});
