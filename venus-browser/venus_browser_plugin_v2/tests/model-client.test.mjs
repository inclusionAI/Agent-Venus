import test from 'node:test';
import assert from 'node:assert/strict';
import {readCompletion, requestModel} from '../src/model-client.js';
import {compileContext} from '../src/context-compiler.js';
import {TOOL_DEFINITIONS} from '../src/tool-definitions.js';

const settings = () => ({model:'fixture', apiUrl:'https://example.test/v1'});
const stream = (...chunks) => new Response(
  chunks.map(item => 'data: ' + JSON.stringify(item) + '\n\n').join('') + 'data: [DONE]\n\n',
  {headers:{'content-type':'text/event-stream'}}
);
const choice = (delta, finish_reason=null) => ({choices:[{index:0,delta,finish_reason}]});
const call = (overrides={}) => ({
  index:0, id:'one', type:'function', function:{name:'snapshot',arguments:'{}'}, ...overrides
});
const tools = (...calls) => choice({tool_calls:calls},'tool_calls');

test('model requests keep strict mode for every tool, including zero-argument screenshot',async t=>{
  let sent;
  t.mock.method(globalThis,'fetch',async(_,options)=>{
    sent=JSON.parse(options.body).tools;
    return Response.json({choices:[{message:{content:'ok'}}]});
  });
  await requestModel(settings(),[],TOOL_DEFINITIONS);
  assert.equal(sent.length,TOOL_DEFINITIONS.length);
  for(const {function:fn} of sent)assert.equal(fn.strict,true,fn.name);
  const screenshot=sent.find(t=>t.function.name==='screenshot').function.parameters;
  assert.deepEqual(screenshot.properties,{});
  assert.deepEqual(screenshot.required,[]);
  assert.equal(screenshot.additionalProperties,false);
});

test('thinking is enabled at the top level and a rejected option does not disable usage',async t=>{
  const sent=[], config=settings();
  t.mock.method(globalThis,'fetch',async(_,options)=>{
    const body=JSON.parse(options.body);
    sent.push(body);
    if(body.model==='fixture' && body.chat_template_kwargs) {
      return Response.json({detail:[{loc:['body','chat_template_kwargs'],msg:'Extra inputs are not permitted'}]},{status:422});
    }
    return Response.json({choices:[{message:{content:'ok'}}]});
  });
  const messages=[{role:'user',content:'test'}];
  await requestModel(config,messages,[]);
  await requestModel(config,messages,[]);
  config.model='other';
  await requestModel(config,messages,[]);
  assert.deepEqual(sent.map(b=>b.chat_template_kwargs),[{thinking:true},undefined,undefined,{thinking:true}]);
  for(const body of sent){
    assert.deepEqual(body.messages,messages);
    assert.deepEqual(body.stream_options,{include_usage:true});
    assert.equal(body.max_tokens,16384);
    assert.equal(body.temperature,1.0);
  }
});

test('reasoning aliases survive JSON and SSE parsing and the next model request',async t=>{
  const answers=[
    Response.json({choices:[{message:{reasoning:'first second',content:null,tool_calls:[call()]}}]}),
    stream(choice({reasoning:'first '}),choice({reasoning_content:'second',reasoning:'ignored'}),tools(call())),
  ];
  t.mock.method(globalThis,'fetch',async()=>answers.shift());
  for(let i=0;i<2;i++){
    const {message}=await requestModel(settings(),[],[]);
    assert.equal(message.reasoning_content,'first second');
    assert.equal(message.content,'');
    const turn={step:1,message,results:[{id:'one',name:'snapshot',ok:true,result:{text:'page'}}]};
    const history=compileContext({task:'test',step:2,turns:[turn]});
    const assistant=history.find(m=>m.role==='assistant');
    assert.equal(assistant.reasoning_content,'first second');
    assert.equal(assistant.content,'');
    assert.equal(assistant.tool_calls[0].id,history.at(-1).tool_call_id);
  }
});

test('reasoning fills absent content only without a tool call, with canonical field priority',async t=>{
  const answers=[
    Response.json({choices:[{message:{reasoning_content:'primary',reasoning:'secondary',content:null}}]}),
    stream(choice({reasoning:'primary'},'stop')),
  ];
  t.mock.method(globalThis,'fetch',async()=>answers.shift());
  for(let i=0;i<2;i++){
    const {message}=await requestModel(settings(),[],[]);
    assert.deepEqual(message,{role:'assistant',content:'primary',reasoning_content:'primary'});
  }
});

test('interleaved tool fragments accept empty delta types and assemble by numeric index',async()=>{
  const result=await readCompletion(stream(
    choice({tool_calls:[call({index:12,id:'last'}),call({index:2,id:'fir',function:{name:'snap',arguments:'{'}})]}),
    tools({index:2,type:'',id:'st',function:{name:'shot',arguments:'}'}}),
    {choices:[],usage:{prompt_tokens:5}}
  ));
  const calls=result.choices[0].message.tool_calls;
  assert.deepEqual(calls.map(c=>c.id),['first','last']);
  assert.deepEqual(calls[0].function,{name:'snapshot',arguments:'{}'});
  assert.deepEqual(result.usage,{prompt_tokens:5});
});

test('reject incomplete streams even with DONE, without dispatching or replaying tools',async t=>{
  const cases=[
    [[choice({content:'incomplete'})],/finish_reason/],
    [[choice({tool_calls:[call()]})],/finish_reason/],
    [[choice({},'content_filter')],/finish_reason/],
    [[choice({},'tool_calls')],/没有工具调用/],
    [[{choices:[{index:1,delta:{},finish_reason:'stop'}]}],/候选/],
    [[{choices:[{delta:{},finish_reason:'stop'}]}],/候选/],
    [[{choices:[{index:0},{index:1}]}],/候选/],
    [[choice({},'stop'),choice({content:'more'})],/结束标记后/],
    [[choice({},'stop'),choice({reasoning:'more'})],/结束标记后/],
    [[choice({},'stop'),tools(call())],/结束标记后/],
    [[tools(call({type:'unknown'}))],/类型/],
    ...[undefined,-1,0.5,'0'].map(index=>[[tools(call({index}))],/index/]),
    [[tools(call({id:''}))],/ID/],
    [[tools(call({function:{arguments:'{}'}}))],/名称/],
    [[tools(call(),call({index:1}))],/重复/],
    [[tools(call({function:{name:'snapshot',arguments:'{"ref":'}}))],/不完整/],
    ...['[]','null','"x"','42'].map(args=>[[tools(call({function:{name:'snapshot',arguments:args}}))],/JSON 对象/]),
  ];
  const fetch=t.mock.method(globalThis,'fetch',async()=>stream(...chunks));
  let chunks;
  for(const [events,expected] of cases){
    chunks=events;
    await assert.rejects(requestModel(settings(),[],[]),expected);
  }
  assert.equal(fetch.mock.callCount(),cases.length);
});

test('truncated streamed output is rejected but separately reported usage is billed once',async t=>{
  const usage={prompt_tokens:12,completion_tokens:7};
  t.mock.method(globalThis,'fetch',async()=>stream(
    choice({tool_calls:[call()]},'length'), {choices:[],usage}
  ));
  const recorded=[];
  await assert.rejects(requestModel(settings(),[],[],undefined,undefined,u=>recorded.push(u)),/截断/);
  assert.deepEqual(recorded,[usage]);
});
