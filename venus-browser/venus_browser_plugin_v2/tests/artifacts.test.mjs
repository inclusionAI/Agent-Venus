import test from 'node:test';
import assert from 'node:assert/strict';
import {artifactSize, artifactType, diffArtifacts} from '../src/artifacts.js';
const file=(path,fingerprint='1')=>({path,name:path.split('/').at(-1),fingerprint,size:1024});
const inventory=(files,complete=true)=>({files,complete,workspacePath:'/local/task'});

test('only added or updated files become artifacts, including nested paths',()=>{
  const before=inventory([file('old.pdf'),file('report.docx'),file('deleted.txt')]);
  const after=inventory([file('old.pdf'),file('report.docx','2'),file('nested/slides.pptx'),file('generate.py')]);
  const result=diffArtifacts(before,after);
  assert.deepEqual(new Map(result.files.map(f=>[f.path,f.change])),new Map([
    ['report.docx','updated'],['nested/slides.pptx','created'],['generate.py','created']]));
  assert.equal(result.files.at(-1).path,'generate.py');
  assert.equal(result.warning,'');
  assert.equal(artifactType('report.DOCX').label,'Word 文档');
  assert.equal(artifactSize(1536),'1.5 KB');
});

test('an incomplete baseline does not label unseen old files as newly generated',()=>{
  const result=diffArtifacts(inventory([file('known.docx')],false),inventory([file('known.docx','2'),file('unknown.docx')]));
  assert.deepEqual(result.files.map(f=>f.path),['known.docx']);
  assert.match(result.warning,/未列全/);
  assert.match(diffArtifacts(inventory([]),inventory([file('new.docx')],false)).warning,/未列全/);
  assert.throws(()=>diffArtifacts(inventory([]),{...inventory([]),workspacePath:'/different'}),/发生了变化/);
});
