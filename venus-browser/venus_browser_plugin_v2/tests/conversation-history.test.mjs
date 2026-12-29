import test from 'node:test';
import assert from 'node:assert/strict';
import {previousExchanges,previousMemoryRun} from '../src/conversation-history.js';
import {compileContext,compileWithMemory} from '../src/context-compiler.js';
import {estimateRequestTokens} from '../src/context-budget.js';

function exchange(id,task,answer,terminal='finished') {
  return {user:{runId:id,task,images:['private-image']},turn:{runId:id,step:1,
    message:{reasoning_content:'private-thought',content:'private-progress',tool_calls:[{id:'tool'}]},
    results:[{name:'snapshot',ok:true,result:{text:'private-snapshot'}},
      {name:'command',ok:true,result:{stdout:'private-stdout'}},
      {name:'screenshot',ok:true,image:'private-image'},
      {name:terminal,ok:Boolean(answer),result:{content:answer||'unexecuted-answer'}}]}};
}
function exchanges(...items) {
  return previousExchanges({turns:items.map(x=>x.turn),userTurns:items.map(x=>x.user)});
}

test('only prior questions and delivered answers cross runs, never old tool calls, images or reasoning',()=>{
  const history=exchanges(exchange('a','查资料','已保存 submit/report.md'),exchange('b','继续','需要你登录','call_user'));
  assert.deepEqual(history,[{role:'user',content:'查资料'},{role:'assistant',content:'已保存 submit/report.md'},
    {role:'user',content:'继续'},{role:'assistant',content:'需要你登录'}]);
  const state={task:'已登录，生成 PPT',conversationHistory:history,turns:[],step:1,
    memory:{through:0,covered:0,text:'<working_memory>@V1 核对金额</working_memory>'}};
  const messages=compileContext(state);
  assert.deepEqual(messages.slice(1,-2),history);
  assert.match(messages.at(-2).content,/@V1 核对金额/);
  assert.equal(messages.at(-1).content,state.task);
  assert.doesNotMatch(JSON.stringify(messages),/private-|unexecuted-answer/);
  assert.equal(compileContext({task:'fresh',turns:[]}).length,2);
  assert.deepEqual(exchanges(),[]);
});

test('failed runs keep their question without inventing a final answer',()=>{
  const history=exchanges(exchange('stopped','Finish the report',null));
  assert.equal(history.length,1);
  assert.equal(history[0].role,'user');
  assert.match(history[0].content,/without a final reply.*\nFinish the report/);
});

test('old memory checkpoints can be located even after later short runs',()=>{
  const state={events:[{event_type:'memory.updated',step:3}],turns:[{step:3,runId:'old'},{step:4,runId:'short'}]};
  assert.equal(previousMemoryRun(state),'old');
  assert.equal(previousMemoryRun({...state,memoryRunId:'new'}),'new');
});

test('bounded history keeps recent pairs, long answer ends and a complete current request',()=>{
  const prior=Array.from({length:100},(_,i)=>exchange(String(i),'old '+i,'内容'.repeat(300)));
  const history=exchanges(...prior);
  assert.equal(history.at(-2).content,'old 99');
  assert.equal(history.length%2,0);
  assert.ok(history.length<200);
  const large=exchanges(...prior,exchange('long','last','头部'+'📄'.repeat(40000)+'submit/end.pdf'));
  assert.equal(large.length,2);
  assert.match(large[1].content,/^头部.*excerpt.*submit\/end.pdf$/);
  assert.ok(estimateRequestTokens(large)-estimateRequestTokens([])<=8192);
  const state={task:'new',conversationHistory:history,turns:[],step:1};
  const base=estimateRequestTokens(compileContext({task:'new',turns:[]}));
  const messages=compileContext(state,{contextWindow:Math.ceil((base+10)/0.8),contextOutputTokens:1,contextHeadroomTokens:0});
  assert.deepEqual(messages.slice(1),[{role:'user',content:'new'}]);
});

test('first plan checkpoint starts at local step one and replaces the inherited view',async()=>{
  const history=exchanges(exchange('old','研究','报告'));
  const state={task:'复核',conversationHistory:history,step:2,memory:{through:0,covered:0,text:'@V1 open'},
    turns:[{step:1,message:{content:'verified',tool_calls:[{id:'u',function:{name:'update_plan',arguments:'{}'}}]},
      results:[{id:'u',name:'update_plan',ok:true,result:{changes:{changed:{n1:{status:'completed'}}}}}]}]};
  const small=await compileWithMemory(state,{},[],()=>assert.fail('short runs keep inherited memory'));
  assert.match(JSON.stringify(small),/@V1 open/);
  const settings={contextWindow:Math.floor(estimateRequestTokens(small)/0.7),contextOutputTokens:1,contextHeadroomTokens:0};
  const messages=await compileWithMemory(state,settings,[],async({through,reason})=>{
    assert.equal(through,1);
    assert.equal(reason,'plan');
    return {through:1,covered:1,text:'@P1 resolved'};
  });
  assert.deepEqual(messages.slice(1,3),history);
  assert.match(JSON.stringify(messages),/@P1 resolved/);
  assert.doesNotMatch(JSON.stringify(messages),/@V1 open/);
});
