import test from 'node:test';
import assert from 'node:assert/strict';
import {presentArtifacts} from '../src/artifact-presentation.js';
import {renderArtifactCards} from '../src/artifact-cards.js';

const files=(...paths)=>paths.map(path=>({path:'submit/'+path,name:path.split('/').at(-1),size:10}));
const paths=items=>items.map(file=>file.path.slice('submit/'.length));

test('mentioned paths and unique names precede office documents, with only five main cards',()=>{
  const input=files('a.png','b.pdf','c.docx','d.xlsx','e.pptx','f.md','data.csv','scripts/generate.py');
  const original=structuredClone(input);
  const result=presentArtifacts(input,'交付：[生成脚本](submit/scripts/generate.py)，数据见 `data.csv`。');
  assert.deepEqual(paths(result.main),['scripts/generate.py','data.csv','b.pdf','c.docx','d.xlsx']);
  assert.deepEqual(paths(result.other),['e.pptx','a.png','f.md']);
  assert.deepEqual(result.process,[]);
  assert.deepEqual(input,original);
});

test('ambiguous basenames are not promoted, while explicit paths identify one file',()=>{
  const input=files('a/report.json','b/report.json','report.json');
  assert.equal(presentArtifacts(input,'`report.json` 已生成').main.length,0);
  assert.deepEqual(paths(presentArtifacts(input,'[查看](submit/a/report.json)').main),['a/report.json']);
  assert.deepEqual(paths(presentArtifacts(input,'`./submit/report.json`').main),['report.json']);
});

test('substrings, other directories, and external URLs do not identify local files',()=>{
  const input=files('generate.py','scripts/helper.py');
  const result=presentArtifacts(input,'old_generate.py generate.py.bak /other/generate.py https://example.test/scripts/helper.py');
  assert.deepEqual(result.main,[]);
  assert.equal(result.process.length,2);
});

test('Windows paths and percent-encoded file links support spaces, Unicode and case folding',()=>{
  const input=files('scripts/生成 脚本.py','DATA.JSON');
  const root='C:\\Users\\名字\\VenusWorkspace\\task';
  const answer='[脚本](file:///C:/Users/名字/VenusWorkspace/task/submit/scripts/%E7%94%9F%E6%88%90%20%E8%84%9A%E6%9C%AC.py)，另见 `c:\\users\\名字\\venusworkspace\\task\\submit\\data.json`';
  const result=presentArtifacts(input,answer,root);
  assert.equal(result.main.length,2);
  assert.deepEqual(result.process,[]);
});

test('process files fold by default and an explicitly referenced screenshot can be promoted',()=>{
  const input=files('report.docx','screenshots/01.png','capture-02.jpg','generate.py','logs/result.txt','raw/data.csv','chart.svg');
  const result=presentArtifacts(input);
  assert.deepEqual(paths(result.main),['report.docx','chart.svg']);
  assert.equal(result.process.length,5);
  assert.equal(presentArtifacts(input,'`submit/screenshots/01.png`').main[0].path,'submit/screenshots/01.png');
});

test('all files remain available even when more than five are referenced',()=>{
  const input=files(...Array.from({length:12},(_,i)=>`file${i}.txt`),'generate.py');
  const result=presentArtifacts(input,input.map(file=>`\`${file.path}\``).join(' '));
  assert.equal(result.main.length,5);
  assert.equal(result.other.length,8);
  assert.deepEqual(new Set([...result.main,...result.other,...result.process].map(file=>file.path)),new Set(input.map(file=>file.path)));
  assert.deepEqual(presentArtifacts([]),{main:[],other:[],process:[]});
});

test('old conversations only show files under the root submit directory, even for explicit mentions',()=>{
  const outside=['report.pdf','archive/submit/hidden.pdf','submit-old/a.docx','submit/../hidden.txt',
    'submit/','submit','/submit/external.txt','raw/data.json'].map(path=>({path}));
  const eligible=files('nested/data.json','report.pdf');
  const answer='`archive/submit/hidden.pdf` `data.json`';
  const result=presentArtifacts([...outside,...eligible],answer);
  assert.deepEqual(result,{main:eligible,other:[],process:[]});
  assert.deepEqual(presentArtifacts(outside,answer),{main:[],other:[],process:[]});
  assert.equal(renderArtifactCards(null,{files:outside,workspacePath:'/task'},{answer}),undefined);
});
