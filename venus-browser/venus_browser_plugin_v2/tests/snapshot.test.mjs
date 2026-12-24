import {fileURLToPath} from 'node:url';
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync,existsSync} from 'node:fs';
import {SNAPSHOT_SCRIPT} from '../src/snapshot-script.js';
import {SNAPSHOT_DEPTH,renderSnapshotNodes,findPattern,limitSnapshot} from '../src/snapshot.js';
import {compressSnapshots,redactSnapshotText} from '../src/snapshot-compression.js';
import {compileContext} from '../src/context-compiler.js';
const fixture=name=>JSON.parse(readFileSync(new URL(name,import.meta.url),'utf8'));
test('collector is byte-identical to the harness SNAPSHOT_SCRIPT',t=>{
 const root=process.env.VENUS_HARNESS_ROOT||fileURLToPath(new URL('../../',import.meta.url));
 const path=existsSync(root+'/venus_browser/snapshot.py') ? root+'/venus_browser/snapshot.py' : root+'/browser_venus/snapshot.py';
 if(!existsSync(path)){t.skip('Original harness is not installed');return;}
 const source=readFileSync(path,'utf8').split('SNAPSHOT_SCRIPT = r"""')[1].split('"""')[0].trim();
 assert.equal(SNAPSHOT_SCRIPT.toString(),source);assert.equal(SNAPSHOT_DEPTH,5);
});
test('renderer matches Python byte-for-byte at depth four and with full expansion',()=>{
 const f=fixture('snapshot-render-oracle.json');
 assert.equal(renderSnapshotNodes(f.nodes,4),f.default);assert.equal(renderSnapshotNodes(f.nodes,null),f.full);
 assert.ok(f.default.includes('[collapsed;'));assert.ok(!f.default.includes('[text="Deep"]'));
 assert.ok(f.full.includes('[text="Deep"]'));
});
test('find_pattern includes frame and ancestors, excludes neighboring branches, caps matches at 50',()=>{
 const f=fixture('snapshot-render-oracle.json');
 const result=findPattern('### Main frame\n'+f.full+'\n\n### Frame 1: other\n- button [text="Other"]','Deep');
 assert.equal(result.match_count,1);assert.match(result.text,/### Main frame/);assert.match(result.text,/table/);assert.doesNotMatch(result.text,/Other|machine_name/);
 const many='### Main frame\n'+Array.from({length:55},(_,i)=>`- button [text="Match ${i}"]`).join('\n');
 const found=findPattern(many,'Match');assert.equal(found.match_count,55);assert.match(found.text,/5 more matches/);
 assert.equal(findPattern(many,'absent').text,'No matches found for "absent".');
 assert.throws(()=>findPattern(many,'['),/Invalid regular expression/);
});
test('snapshot output cap matches Python code-point length, not UTF-16 length',()=>{
 const text='🌙'.repeat(30001),result=limitSnapshot(text);
 assert.equal(Array.from(result).length,30000);assert.match(result,/\.\.\. too long to show$/);
});
test('snapshot compression exactly matches Python duplicate, reverse-diff and boundary fixtures',()=>{
 for(const f of fixture('snapshot-compression-oracle.json')) {
  const input=structuredClone(f.events),r=compressSnapshots(input);
  assert.deepEqual(Object.fromEntries(r.replacements),f.replacements,f.name);
  assert.deepEqual(r.manifest,f.manifest,f.name);assert.deepEqual(input,f.events,'must not mutate durable events');
 }
});
test('snapshot text redaction matches harness examples',()=>{
 for(const f of fixture('snapshot-redaction-oracle.json'))assert.equal(redactSnapshotText(f.input),f.output,f.input);
});
test('context keeps historical snapshots stable until a compaction boundary',()=>{
 const text='### Main frame\n'+Array.from({length:300},(_,i)=>`- button [text="Unique row ${i} with a sufficiently long visible label"]`).join('\n');
 const turns=[1,2].map(step=>({step,message:{role:'assistant',content:'<conclusion>Observed</conclusion>',tool_calls:[{id:`c${step}`,type:'function',function:{name:'snapshot',arguments:'{}'}}]},results:[{id:`c${step}`,name:'snapshot',ok:true,result:{text,page_id:'p',url:'https://example.test',metadata:{snapshot_depth:4,snapshot_ref:null}}}]}));
 const state={step:3,task:'test',turns,userTurns:[],observation:{text},events:[]};
 const messages=compileContext(state);
 assert.deepEqual(messages.filter(m=>m.role==='tool').map(m=>JSON.parse(m.content).result.value[0].text),[text,text]);
 assert.deepEqual(state.snapshotCompression,[]);
 state.step=51;
 assert.equal(compileContext(state).filter(m=>m.role==='tool').length,0);
});
test('v3 renderer matches upstream frame containment, per-frame depth and font weight',()=>{
 const f=fixture('snapshot-v3-oracle.json');
 const text=renderSnapshotNodes(f.nodes,f.depth,f.documents);
 assert.equal(text,f.expected);
 const found=findPattern('### Main frame [frame_id=0]\n'+text,'Inside frame');
 assert.match(found.text,/iframe/);assert.match(found.text,/Frame 1/);assert.match(found.text,/main/);
 assert.doesNotMatch(found.text,/Amount/);
});
