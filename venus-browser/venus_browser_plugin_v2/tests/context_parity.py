"""Compare full model inputs for the same native/adaptive trajectory in both compilers."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
HARNESS = Path(os.environ.get("VENUS_HARNESS_ROOT", ROOT.parent / "browser-use" / "browser_venus_dev"))
sys.path.insert(0, str(HARNESS))

from browser_venus.context_compiler import BrowserObservation, ContextCompiler
from browser_venus.prompt_units import PromptUnitCompiler
from browser_venus.runtime_state import EventStore, TaskState
from browser_venus.tool_definitions import build_native_tools


class ContextParity(unittest.TestCase):
    def test_pressure_and_task_history(self):
        # Put the committed plan transition above the extension's 66% gate,
        # where compaction and message retention match the upstream harness.
        class ByteTokenizer:
            def encode(self, text, *, add_special_tokens):
                from types import SimpleNamespace
                return SimpleNamespace(ids=range((len(text.encode('utf-8')) + 2) // 3))

        with tempfile.TemporaryDirectory() as directory, patch(
                'browser_venus.context_budget._text_tokenizer', return_value=ByteTokenizer()):
            state = TaskState('test', 'Check report', 'about:blank', 20, workspace_path=directory)
            store = EventStore(str(Path(directory)/'.logs'), 'test', state.run_id)
            # Compare budgets on identical policy text. Upstream prompt drift
            # is tested separately in prompts.test.mjs.
            prompt = PromptUnitCompiler().compile_static(
                prompt_file=str(ROOT/'prompts'/'unified_core_policy_1.txt'),
                prompt_style='seed', native_tool_calling=True, fork_enabled=False, coordinate_mode='normalized',
                coordinate_norm=999, screenshot_width=1280, screenshot_height=720)
            compiler = ContextCompiler(max_history_steps=None, observation_mode='adaptive',
                                       context_window=20000, context_output_tokens=1000,
                                       context_headroom_tokens=1000)
            fields = ['last_compacted_step', 'summary_compacted_through_step',
                      'context_tool_result_reserve_tokens', 'summary_history_steps',
                      'pressure_compaction', 'summary_pressure_compaction', 'context_estimated_tokens']
            expected, turns = [], []
            for step in range(1, 14):
                state.step = step
                observation = BrowserObservation(f'obs{step}', step, 'p1', 'about:blank', '', '', '', [],
                                                 action_feedback=f'feedback {step}')
                compiled = compiler.compile(static_prompt=prompt, state=state,
                                            observation=observation, event_store=store)
                expected.append([compiled.messages, {k: compiled.manifest[k] for k in fields}])
                store.emit('context.compiled', step=step, payload=compiled.manifest)
                actions = [('snapshot', 'browser.snapshot', [{'type':'text','text':
                            '大' * 20000 if step in (10, 11) else '大' * 8000 if step == 2 else f'page {step}'}])]
                if step in (1, 3, 10):
                    actions.append(('create_plan' if step == 1 else 'update_plan',
                                    'task.create_plan' if step == 1 else 'task.update_plan',
                                    [{'type':'json', 'value':{'revision':step, **({'changed':{'n1':{'status':'completed'}}} if step == 3 else {})}}]))
                content = 'no tagged summary' if step == 2 else f'<conclusion>Step {step}</conclusion>'
                calls, records = [], []
                for index, (name, kind, products) in enumerate(actions):
                    cid = f'call{index}'
                    calls.append(dict(id=cid, type='function', function=dict(name=name, arguments='{}')))
                    store.emit('action.completed', step=step, payload=dict(action_kind=kind,
                               tool_call_id=cid, call_index=index, execution_result=dict(
                                   status='success', error=None, value=products)))
                    records.append(dict(id=cid, name=name, ok=True, result={'products':products}))
                message = dict(content=content, reasoning_content=f'reasoning {step}', tool_calls=calls)
                store.emit('model.response', step=step, payload=message)
                turns.append(dict(step=step, message=message, results=records))
            self.assertTrue(expected[10][1]['pressure_compaction'])
            self.assertTrue(expected[10][1]['summary_pressure_compaction'])
            self.assertTrue(expected[11][1]['pressure_compaction'])
            js = """
              import fs from 'node:fs';
              import {compileContext} from './src/context-compiler.js';
              const {state,turns,fields}=JSON.parse(fs.readFileSync(0,'utf8')), results=[];
              for(const turn of turns) {
                state.step=turn.step;
                state.feedback='feedback '+turn.step;
                const messages=compileContext(state,{contextWindow:20000,contextOutputTokens:1000,contextHeadroomTokens:1000});
                results.push([messages,Object.fromEntries(fields.map(k=>[k,state.contextManifest[k]]))]);
                state.turns.push({...turn,context:state.contextInput});
              }
              console.log(JSON.stringify(results));
            """
            data = dict(state=dict(task=state.goal, maxSteps=20, workspaceLocation=dict(path=directory),
                                   platform='linux', turns=[], tabs=[]), turns=turns, fields=fields)
            actual = json.loads(subprocess.check_output(['node','--input-type=module','-e',js],
                                cwd=ROOT, input=json.dumps(data), text=True))
            for step, (result, wanted) in enumerate(zip(actual, expected, strict=True), 1):
                with self.subTest(step=step):
                    self.assertEqual(result[1], wanted[1])
                    self.assertEqual(result[0], wanted[0])

    def test_native_requests(self):
        with tempfile.TemporaryDirectory() as directory:
            goal = '【deepseek-v4.1-flash-1017】\nCheck the report <v2>'
            state = TaskState('test', goal, 'about:blank', 15, workspace_path=directory)
            store = EventStore(str(Path(directory)/'.logs'), 'test', state.run_id)
            options = dict(coordinate_mode='normalized', coordinate_norm=999,
                           screenshot_width=1280, screenshot_height=720)
            tools = build_native_tools(fork_max_branches=0, **options)
            # The extension requests strict calls and silently normalizes missing refs.
            for tool in tools:
                tool['function']['strict'] = True
                if tool['function']['name'] == 'snapshot':
                    tool['function']['description'] = tool['function']['description'].replace(
                        'A missing ref returns a fresh full-page snapshot with a fallback notice.',
                        'A missing ref is treated as snapshot().')
            prompt = PromptUnitCompiler().compile_static(prompt_style='seed', native_tool_calling=True, fork_enabled=False, **options)
            compiler = ContextCompiler(max_history_steps=None, observation_mode='adaptive',
                                       context_window=None)
            tab = dict(page_id='p1', index=0, active=True, url='about:blank', title='Example token=fixture-tab')
            expected, turns = [], []
            pic = Path(directory) / 'screen.png'
            pic.write_bytes(b'x')
            for step in range(1, 14):
                state.step = step
                observation = BrowserObservation(f'obs{step}', step, 'p1', tab['url'], tab['title'], '',
                                                 'data:image/png;base64,eA==' if step == 1 else '', [tab], action_feedback='token=fixture-feedback')
                store.emit('observation.captured', step=step, payload=observation.event_payload())
                compiled = compiler.compile(static_prompt=prompt, state=state, observation=observation,
                                            event_store=store, native_tools=tools)
                expected.append(compiled.messages)
                store.emit('context.compiled', step=step, payload=compiled.manifest)
                calls, records = [], []
                actions = [('wait', 'gui.wait', None), ('snapshot', 'browser.snapshot', [{'type':'text','text':'Page password=fixture-page'}])]
                if step == 1:
                    actions[0] = ('create_plan', 'task.create_plan', [{'type':'json','value':{'revision':1}}])
                if step == 3:
                    actions[0] = ('command', 'cli.command', [{'type':'text','text':('line\n'*2000).strip(),'stream':'stdout'}])
                if step == 4:
                    actions[0] = ('browser_code', 'browser.code', [{'type':'json','value':{'count':3,'token':'fixture-value'}}])
                if step == 5:
                    actions[0] = ('review_file', 'file.review', [{'type':'text','text':'Report'},{'type':'image','path':'screen.png'}])
                if step == 2:
                    actions[-1] = ('screenshot', 'browser.screenshot', [{'type':'image','path':'screen.png'}])
                content = f'<conclusion>Step {step}</conclusion>'
                for index, (name, kind, products) in enumerate(actions):
                    cid = f'call{index}'  # Provider reuses IDs across steps.
                    calls.append(dict(id=cid,type='function',function=dict(name=name,arguments='{}')))
                    result = dict(status='success',error=None,value=products)
                    if step == 6 and index == 0:
                        result = dict(status='error',error='token=fixture-error',value=None)
                    store.emit('action.failed' if result['error'] else 'action.completed',step=step,payload=dict(action_kind=kind,tool_call_id=cid,
                               call_index=index,execution_result=result,page_id='p1',url=tab['url']))
                    record = dict(id=cid,name=name,ok=True,result={'products':products or []},page=tab)
                    if name == 'screenshot':
                        record.update(result={}, image='data:image/png;base64,eA==')
                    elif name == 'command':
                        record['result'] = {'stdout':products[0]['text']+'\n', 'stderr':''}
                    elif name == 'browser_code':
                        record['result'] = {'value':{'count':3,'token':'fixture-value'}, 'logs':'local metadata'}
                    elif name == 'review_file':
                        record['result'] = {'products':[products[0],{'type':'image','dataUrl':'data:image/png;base64,eA=='}]}
                    if result['error']:
                        record.update(ok=False, result={'error':result['error']})
                    records.append(record)
                store.emit('model.response', step=step, payload=dict(content=content,reasoning_content='r',tool_calls=calls))
                turns.append(dict(step=step, message=dict(role='assistant',content=content,reasoning_content='r',tool_calls=calls),
                                  results=records))
            js = """
              import fs from 'node:fs';
              import {compileContext} from './src/context-compiler.js';
              import {TOOL_DEFINITIONS as tools} from './src/tool-definitions.js';
              const {state,turns}=JSON.parse(fs.readFileSync(0,'utf8')), messages=[];
              for(const turn of turns){
                state.step=turn.step;state.workspaceFiles='workspace_changes:'+String.fromCharCode(10)+'(none)'+String.fromCharCode(10)+'recent_files:'+String.fromCharCode(10)+'  screen.png  1 B';
                messages.push(compileContext(state,{contextWindow:null},tools));
                state.turns.push({...turn,context:state.contextInput});
              }
              console.log(JSON.stringify({tools,messages}));
            """
            data = dict(state=dict(task=goal,maxSteps=15,workspaceLocation=dict(path=directory),platform='linux',feedback='token=fixture-feedback',
                                   tabs=[tab],turns=[],observation=dict(image='data:image/png;base64,eA==')),turns=turns)
            result = json.loads(subprocess.check_output(['node','--input-type=module','-e',js],cwd=ROOT,
                                input=json.dumps(data), text=True))
            self.assertEqual(result['tools'], tools)
            for step, (actual, wanted) in enumerate(zip(result['messages'], expected, strict=True), 1):
                with self.subTest(step=step):
                    self.assertEqual(actual, wanted)


if __name__ == '__main__':
    unittest.main()
