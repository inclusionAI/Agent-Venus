import test from 'node:test';
import assert from 'node:assert/strict';
import {addUsage, emptyUsage, formatTokenStatistics, normalizeUsage, pricePeriod, usageCost, usageTotals} from '../src/token-usage.js';
import {requestModel, readCompletion} from '../src/model-client.js';

const peak = '2026-11-16T10:00:00+08:00';
const offPeak = '2026-11-16T12:00:00+08:00';
const usage = {prompt_tokens: 1_000_000, prompt_cache_hit_tokens: 400_000, prompt_cache_miss_tokens: 600_000, completion_tokens: 100_000};
const close = (a, b) => assert.ok(Math.abs(a-b)<1e-10, `${a} != ${b}`);

test('Beijing weekday boundaries ignore client timezone, holidays and weekend make-up work', () => {
  for (const [time, period] of [
    ['08:59:59','offPeak'], ['09:00:00','peak'], ['11:59:59','peak'], ['12:00:00','offPeak'],
    ['13:59:59','offPeak'], ['14:00:00','peak'], ['17:59:59','peak'], ['18:00:00','offPeak'],
  ]) assert.equal(pricePeriod(`2026-11-16T${time}+08:00`), period);
  assert.equal(pricePeriod('2026-11-16T01:00:00Z'), 'peak');
  assert.equal(pricePeriod('2026-11-15T17:00:00-08:00'), 'peak');
  assert.equal(pricePeriod('2026-11-14T10:00:00+08:00'), 'offPeak');
  assert.equal(pricePeriod('2026-11-15T10:00:00+08:00'), 'offPeak');
  assert.equal(pricePeriod('2026-02-14T10:00:00+08:00'), 'offPeak'); // make-up Saturday
  assert.equal(pricePeriod('2026-01-01T10:00:00+08:00'), 'peak'); // holidays deliberately ignored
  assert.throws(() => pricePeriod('invalid'), /timestamp/);
});

test('cache aliases, derivation and missing or contradictory statistics', () => {
  assert.deepEqual(normalizeUsage(usage), {input:1_000_000,hit:400_000,miss:600_000,output:100_000,unknownCache:0});
  assert.deepEqual(normalizeUsage({prompt_tokens:10,prompt_tokens_details:{cached_tokens:6},completion_tokens:3}), {input:10,hit:6,miss:4,output:3,unknownCache:0});
  assert.equal(normalizeUsage({prompt_tokens:10,prompt_cache_miss_tokens:4}).hit, 6);
  assert.equal(normalizeUsage({prompt_cache_hit_tokens:6,prompt_cache_miss_tokens:4}).input, 10);
  assert.equal(normalizeUsage({prompt_tokens:10}).unknownCache, 10);
  assert.equal(normalizeUsage({prompt_tokens:10,prompt_cache_hit_tokens:8,prompt_cache_miss_tokens:5}).unknownCache, 10);
  assert.equal(normalizeUsage({prompt_tokens:10,prompt_cache_hit_tokens:12}).unknownCache, 10);
  assert.equal(normalizeUsage({prompt_tokens:-1,completion_tokens:'3'}).input, null);
  assert.equal(normalizeUsage({prompt_tokens:0,completion_tokens:0}).unknownCache, 0);
});

test('cost sums request-specific peak and off-peak rates and survives persistence', () => {
  const first = addUsage(emptyUsage(),usage,peak);
  close(usageCost(first).minimum, 2.016);
  const persisted = JSON.parse(JSON.stringify(first));
  addUsage(persisted,usage,offPeak);
  close(usageCost(persisted).minimum, 3.024);
  close(usageCost(persisted).maximum, 3.024);
  assert.equal(usageCost(persisted).incomplete, false);
  assert.deepEqual(usageTotals(persisted), {requests:2,input:2_000_000,hit:800_000,miss:1_200_000,unknownCache:0,output:200_000,missingInput:0,missingOutput:0});
});

test('unreported caching yields a range, missing usage cannot masquerade as zero cost', () => {
  const summary = addUsage(emptyUsage(),{prompt_tokens:1_000_000,completion_tokens:100_000},offPeak);
  close(usageCost(summary).minimum, .42);
  close(usageCost(summary).maximum, 1.4);
  assert.match(formatTokenStatistics({usage:summary}), /缓存状态未提供.*1,000,000/);
  assert.match(formatTokenStatistics({usage:summary}), /¥0.420000 – ¥1.400000/);
  addUsage(summary,{},peak);
  assert.equal(usageCost(summary).incomplete, true);
  assert.match(formatTokenStatistics({usage:summary}), /无法结算完整成本/);
  assert.match(formatTokenStatistics({usage:addUsage(emptyUsage(),{},peak)}), /无法估算成本/);
  assert.doesNotMatch(formatTokenStatistics({usage:addUsage(emptyUsage(),{},peak)}), /¥0.000000/);
});

test('settlement separates task, conversation and current context without rounding each request', () => {
  const task = addUsage(emptyUsage(),usage,offPeak);
  const total = addUsage(structuredClone(task),usage,peak);
  const text = formatTokenStatistics({usage:task,totalUsage:total,contextTokens:83565,historyIncomplete:true});
  assert.match(text, /本次任务\n输入（缓存命中）：400,000/);
  assert.match(text, /会话累计（自启用统计起）\n输入（缓存命中）：800,000/);
  assert.match(text, /预估总成本：¥3.024000/);
  assert.match(text, /当前上下文 token：83,565/);
  assert.match(text, /不考虑节假日/);
  const tiny=emptyUsage();
  for(let i=0;i<1000;i++)addUsage(tiny,{prompt_tokens:1,prompt_cache_hit_tokens:1,completion_tokens:0},offPeak);
  close(usageCost(tiny).minimum,.00002);
});

test('SSE usage chunks retain cache counts and do not count cumulative snapshots twice', async () => {
  const chunks=[{choices:[{index:0,delta:{content:'OK'},finish_reason:'stop'}],usage:{prompt_tokens:10,prompt_cache_hit_tokens:6,prompt_cache_miss_tokens:4}},
    {usage:{completion_tokens:2}},{usage:{completion_tokens:3}}];
  const response=new Response(chunks.map(c=>`data: ${JSON.stringify(c)}\n\n`).join('')+'data: [DONE]\n\n',{headers:{'content-type':'text/event-stream'}});
  const parsed=await readCompletion(response);
  assert.deepEqual(parsed.usage,{prompt_tokens:10,prompt_cache_hit_tokens:6,prompt_cache_miss_tokens:4,completion_tokens:3});
});

test('truncated model responses are accounted for before an error is raised', async t => {
  t.mock.method(globalThis,'fetch',async()=>Response.json({choices:[{message:{content:'cut off'},finish_reason:'length'}],usage}));
  const recorded=[];
  await assert.rejects(requestModel({model:'deepseek-flash',apiUrl:'https://example.test'},[],[],undefined,undefined,async(raw,metadata)=>recorded.push({raw,metadata})), /截断/);
  assert.equal(recorded.length,1);
  assert.deepEqual(recorded[0].raw,usage);
  assert.ok(Number.isFinite(Date.parse(recorded[0].metadata.requestedAt)));
});

test('interrupted stream reports unavailable usage instead of a zero bill', async t => {
  t.mock.method(globalThis,'fetch',async()=>new Response(new ReadableStream({start(controller){controller.error(new Error('connection lost'));}}),{headers:{'content-type':'text/event-stream'}}));
  const recorded=[];
  await assert.rejects(requestModel({model:'deepseek-flash',apiUrl:'https://example.test'},[],[],undefined,undefined,async(raw)=>recorded.push(raw)), /connection lost/);
  assert.deepEqual(recorded,[{}]);
});

const modelSettings=()=>({model:'fixture',apiUrl:'https://example.test/v1'});
test('max_tokens follows the output budget or defaults to 16384',async t=>{
  const limits=[];
  t.mock.method(globalThis,'fetch',async(_,options)=>{
    limits.push(JSON.parse(options.body).max_tokens);
    return Response.json({choices:[{message:{content:'OK'}}]});
  });
  await requestModel(modelSettings(),[],[]);
  await requestModel({...modelSettings(),contextOutputTokens:8192},[],[]);
  assert.deepEqual(limits,[16384,8192]);
});

const sseHeaders={'content-type':'text/event-stream'};
const sseChunk=(delta,finish_reason=null)=>new TextEncoder().encode(
  'data: '+JSON.stringify({choices:[{index:0,delta,finish_reason}]})+'\r\n\r\n');
const modelAbort=()=>new DOMException('BodyStreamBuffer was aborted','AbortError');

test('missing usage gives one note, while earlier measured costs remain visible',()=>{
  const missing=addUsage(emptyUsage(),{},offPeak);
  assert.equal(formatTokenStatistics({usage:missing,totalUsage:missing}),'未获取到 token 用量，无法估算成本。');
  const mixed=addUsage(structuredClone(missing),usage,peak);
  const text=formatTokenStatistics({usage:missing,totalUsage:mixed});
  assert.match(text,/会话累计\n输入（缓存命中）：400,000/);
  assert.match(text,/已知用量预估成本/);
});

test('DONE completes tool calls without usage even if the provider leaves the connection open',async t=>{
  let cancelled=false;
  const tool={id:'tool',type:'function',function:{name:'finished',arguments:'{"content":"done"}'}};
  t.mock.method(globalThis,'fetch',async()=>new Response(new ReadableStream({
    start(c) {
      c.enqueue(sseChunk({tool_calls:[{index:0,...tool}]},'tool_calls'));
      c.enqueue(new TextEncoder().encode('data: [DONE] \r\n\r\n'));
    },
    cancel(){cancelled=true;},
  }),{headers:sseHeaders}));
  const result=await requestModel(modelSettings(),[],[]);
  assert.deepEqual(result.message.tool_calls,[tool]);
  assert.deepEqual(result.usage,{});
  assert.ok(cancelled);
});

test('explicit stream_options rejection retries once without usage options, preserving tools',async t=>{
  const requests=[],settings=modelSettings(),recorded=[];
  t.mock.method(globalThis,'fetch',async(_,options)=>{
    const body=JSON.parse(options.body);requests.push(body);
    if(body.stream_options)return Response.json({error:{message:'Unsupported parameter: stream_options'}},{status:400});
    return Response.json({choices:[{message:{role:'assistant',content:'OK'},finish_reason:'stop'}]});
  });
  for(let i=0;i<2;i++){
    const {message}=await requestModel(settings,[],[{type:'function'}],undefined,undefined,raw=>recorded.push(raw));
    assert.equal(message.content,'OK');
  }
  assert.deepEqual(requests.map(b=>b.stream_options),[{include_usage:true},undefined,undefined]);
  const {stream_options,...withoutOptions}=requests[0];
  assert.deepEqual(requests[1],withoutOptions);
  assert.deepEqual(recorded,[{},{}]);
});

test('unrelated validation errors do not trigger a second request',async t=>{
  const fetch=t.mock.method(globalThis,'fetch',async(_,options)=>Response.json({
    detail:[{msg:'invalid model',loc:['body','model'],input:JSON.parse(options.body)}],
  },{status:422}));
  await assert.rejects(requestModel(modelSettings(),[],[]),/HTTP 422/);
  assert.equal(fetch.mock.callCount(),1);
});

test('a transport abort after finish preserves output, but a partial stream fails without replay',async t=>{
  for(const finished of [true,false]) {
    let first=true;
    const fetch=t.mock.method(globalThis,'fetch',async()=>new Response(new ReadableStream({
      pull(c){
        if(first){first=false;c.enqueue(sseChunk({content:'answer'},finished?'stop':null));}
        else c.error(modelAbort());
      },
    }),{headers:sseHeaders}));
    const result=requestModel(modelSettings(),[],[]);
    if(finished)assert.equal((await result).message.content,'answer');
    else await assert.rejects(result,/模型响应流中断/);
    assert.equal(fetch.mock.callCount(),1);
    fetch.mock.restore();
  }
});

test('user cancellation while waiting for an optional usage event still stops the task',async t=>{
  const controller=new AbortController();
  t.mock.method(globalThis,'fetch',async(_,options)=>new Response(new ReadableStream({
    start(c){
      c.enqueue(sseChunk({content:'answer'},'stop'));
      options.signal.addEventListener('abort',()=>c.error(modelAbort()),{once:true});
    },
  }),{headers:sseHeaders}));
  await assert.rejects(requestModel(modelSettings(),[],[],controller.signal,()=>{
    queueMicrotask(()=>controller.abort(new Error('Stopped by user')));
  }),/Stopped by user/);
});

test('a premature EOF cannot dispatch partial streamed tool calls',async()=>{
  const partial=sseChunk({tool_calls:[{index:0,id:'1',function:{name:'command',arguments:'{"cmd":'}}]});
  await assert.rejects(readCompletion(new Response(partial,{headers:sseHeaders})),/缺少结束标记/);
});

test('continuous chunks can span more than 120 seconds, but idle streams time out',async t=>{
  t.mock.timers.enable({apis:['setTimeout']});
  let stream,signal;
  t.mock.method(globalThis,'fetch',async(_,options)=>{
    signal=options.signal;
    return new Response(new ReadableStream({
      start(c){stream=c;signal.addEventListener('abort',()=>c.error(modelAbort()),{once:true});},
    }),{headers:sseHeaders});
  });
  const flush=()=>new Promise(resolve=>setImmediate(resolve));
  const pending=requestModel(modelSettings(),[],[]);
  await flush();
  for(let i=0;i<3;i++){
    t.mock.timers.tick(90_000);
    assert.equal(signal.aborted,false);
    stream.enqueue(sseChunk({content:'part'}));
    await flush();
  }
  stream.enqueue(sseChunk({},'stop'));
  await flush();
  t.mock.timers.tick(5_000);
  assert.equal((await pending).message.content,'partpartpart');
  const idle=requestModel(modelSettings(),[],[]);
  await flush();
  t.mock.timers.tick(120_000);
  await assert.rejects(idle,/120 秒未返回数据/);
});
