import test from 'node:test';
import assert from 'node:assert/strict';
import {runInNewContext} from 'node:vm';
import {BrowserExecutor} from '../src/browser-executor.js';

const code='class Solution:\n    def check(self):\n        return "中文"\n';

function fixture(t,{surface="textarea.inputarea",container=".monaco-editor",handled=true,readOnly=false}={}) {
  const commands=[],pastes=[];
  const executor=new BrowserExecutor({onEvent:()=>()=>{}},null,new AbortController().signal);
  t.after(()=>executor.dispose());
  const view={
    setTimeout:fn=>fn(),
    DataTransfer:class {
      setData(type,value){assert.equal(type,'text/plain');this.text=value;}
    },
    ClipboardEvent:class {
      constructor(type,options){assert.equal(type,'paste');Object.assign(this,options);}
    }
  };
  const target={
    ownerDocument:{defaultView:view},readOnly,getAttribute:()=>null,
    matches:selector=>selector.split(', ').includes(surface),
    closest:selector=>selector===container?target:null,
    dispatchEvent(event){
      assert.ok(event.cancelable && event.bubbles && event.composed);
      pastes.push(event.clipboardData.text);
      return !handled;
    }
  };
  const document={activeElement:{shadowRoot:{activeElement:{contentDocument:{activeElement:target}}}}};
  executor.evaluateInPage=executor.evaluate=async expression=>runInNewContext(expression,{document});
  executor.command=async(method,params)=>{commands.push([method,params]);return {};};
  return {target,view,executor,type:content=>executor.tool('type',{content}),commands,pastes};
}

test('gui.type gives the focused Monaco editor a single multiline paste with exact whitespace',async t=>{
  const {type,commands,pastes}=fixture(t);
  assert.deepEqual(await type(code),{});
  assert.deepEqual(pastes,[code]);
  assert.deepEqual(commands,[]);
});

test('gui.type retains normal CDP insertion for single lines and other text areas',async t=>{
  const editor=fixture(t);
  await editor.type('a中b');
  assert.deepEqual(editor.commands,[['Input.insertText',{text:'a中b'}]]);
  assert.deepEqual(editor.pastes,[]);
  const ordinary=fixture(t,{surface:'textarea',container:null});
  await ordinary.type(code);
  assert.deepEqual(ordinary.commands,[['Input.insertText',{text:code}]]);
  assert.deepEqual(ordinary.pastes,[]);
});

test('gui.type never inserts a second copy if Monaco does not acknowledge paste',async t=>{
  const {type,commands,pastes}=fixture(t,{handled:false});
  await assert.rejects(type(code),/did not acknowledge/);
  assert.deepEqual(pastes,[code]);
  assert.deepEqual(commands,[]);
});

test('gui.type rejects a read-only Monaco editor without changing its contents',async t=>{
  const {type,commands,pastes}=fixture(t,{readOnly:true});
  await assert.rejects(type(code),/read-only/);
  assert.deepEqual(pastes,[]);
  assert.deepEqual(commands,[]);
});

for(const [name,surface,container] of [
  ['Monaco EditContext','.native-edit-context','.monaco-editor'],
  ['CodeMirror 5','textarea','.CodeMirror'],
  ['CodeMirror 6','.cm-content','.cm-editor'],
  ['Ace','textarea.ace_text-input','.ace_editor'],
  ['ProseMirror / Tiptap','.ProseMirror[contenteditable]','.ProseMirror'],
  ['Slate','[data-slate-editor="true"]','[data-slate-editor="true"]']
])test(`gui.type delivers one paste to ${name} inside a focused frame and shadow root`,async t=>{
  const {type,pastes,commands}=fixture(t,{surface,container});
  await type(code);
  assert.deepEqual(pastes,[code]);
  assert.deepEqual(commands,[]);
});

test('gui.type validates selection replacement using the model and tolerates CRLF',async t=>{
  const {type,target,pastes,commands}=fixture(t,{surface:'.cm-content',container:'.cm-editor'});
  let value='prefix OLD suffix';
  const selection={ranges:[{}],main:{from:7,to:10}};
  target.cmTile={root:{view:{state:{selection,doc:{toString:()=>value}}}}};
  const dispatch=target.dispatchEvent;
  target.dispatchEvent=event=>{
    value='prefix '+event.clipboardData.text.replaceAll('\r\n','\n')+' suffix';
    return dispatch(event);
  };
  await type(code.replaceAll('\n','\r\n'));
  assert.equal(value,'prefix '+code+' suffix');
  assert.equal(pastes.length,1);
  assert.deepEqual(commands,[]);
});

test('gui.type detects lost indentation even when paste was acknowledged, without leaking text or retrying',async t=>{
  const {type,view,target,pastes,commands}=fixture(t);
  let value='private original';
  const model={getOffsetAt:pos=>pos,getValue:()=>value};
  const instance={
    getDomNode:()=>target,
    getModel:()=>model,getSelections:()=>[{}],
    getSelection:()=>({getStartPosition:()=>0,getEndPosition:()=>value.length})
  };
  view.monaco={editor:{getEditors:()=>[instance]}};
  const dispatch=target.dispatchEvent;
  target.dispatchEvent=event=>{value=code.replaceAll('    ','');return dispatch(event);};
  await assert.rejects(type(code),err=>/differs after paste/.test(err.message) && !/private|Solution/.test(err.message));
  assert.deepEqual(pastes,[code]);
  assert.deepEqual(commands,[]);
});

test('gui.type does not paste when focus changes during editor detection',async t=>{
  const {type,executor,pastes,commands}=fixture(t);
  executor.evaluateInPage=async expression=>runInNewContext(expression,{document:{activeElement:null}});
  await assert.rejects(type(code),/focus changed/);
  assert.deepEqual(pastes,[]);
  assert.deepEqual(commands,[]);
});

test('gui.type leaves a search input inside an editor on the normal input path',async t=>{
  const {type,pastes,commands}=fixture(t,{surface:'input'});
  await type(code);
  assert.deepEqual(pastes,[]);
  assert.deepEqual(commands,[['Input.insertText',{text:code}]]);
});

test('gui.type edits writable Monaco selections without invoking site paste listeners',async t=>{
  const {type,view,target,pastes,commands}=fixture(t);
  let value='aOLDz',stops=0,locked=false,reject=false;
  const range={getStartPosition:()=>1,getEndPosition:()=>4};
  const instance={
    getDomNode:()=>target,getSelections:()=>[range],getSelection:()=>range,
    getModel:()=>({getValue:()=>value,getOffsetAt:n=>n}),
    getOption:key=>{assert.equal(key,0);return locked;},
    pushUndoStop:()=>stops++,
    executeEdits(source,[edit]){
      assert.equal(edit.range,range);
      if(reject)return false;
      value=value.slice(0,1)+edit.text+value.slice(4);
      return true;
    }
  };
  view.monaco={editor:{getEditors:()=>[instance],EditorOption:{readOnly:0}}};
  await type(code);
  assert.equal(value,'a'+code+'z');
  assert.equal(stops,2);
  locked=true;
  await assert.rejects(type(code),/read-only/);
  assert.equal(stops,2);
  locked=false;
  reject=true;
  await assert.rejects(type(code),/rejected the edit/);
  assert.equal(value,'a'+code+'z');
  assert.deepEqual(pastes,[]);
  assert.deepEqual(commands,[]);
});
