import test from 'node:test';
import assert from 'node:assert/strict';
import {artifactSize, artifactType, diffArtifacts} from '../src/artifacts.js';
const file=(path,fingerprint='1')=>({path,name:path.split('/').at(-1),fingerprint,size:1024});
const inventory=(files,complete=true)=>({files,complete,workspacePath:'/local/task'});

test('only added or updated files become artifacts, including nested paths',()=>{
  const before=inventory([file('submit/old.pdf'),file('submit/report.docx'),file('submit/deleted.txt')]);
  const after=inventory([file('submit/old.pdf'),file('submit/report.docx','2'),file('submit/nested/slides.pptx'),file('submit/generate.py'),file('outside.pdf'),file('other/submit/extra.pdf')]);
  const result=diffArtifacts(before,after);
  assert.deepEqual(new Map(result.files.map(f=>[f.path,f.change])),new Map([
    ['submit/report.docx','updated'],['submit/nested/slides.pptx','created'],['submit/generate.py','created']]));
  assert.equal(result.files.at(-1).path,'submit/generate.py');
  assert.equal(result.warning,'');
  assert.equal(artifactType('report.DOCX').label,'Word 文档');
  assert.equal(artifactSize(1536),'1.5 KB');
});

test('an incomplete baseline does not label unseen old files as newly generated',()=>{
  const result=diffArtifacts(inventory([file('submit/known.docx')],false),inventory([file('submit/known.docx','2'),file('submit/unknown.docx')]));
  assert.deepEqual(result.files.map(f=>f.path),['submit/known.docx']);
  assert.match(result.warning,/未列全/);
  assert.match(diffArtifacts(inventory([]),inventory([file('submit/new.docx')],false)).warning,/未列全/);
  assert.throws(()=>diffArtifacts(inventory([]),{...inventory([]),workspacePath:'/different'}),/发生了变化/);
});
