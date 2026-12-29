import test from 'node:test';
import assert from 'node:assert/strict';
import {LocalMcpClient} from '../src/local-mcp.js';

async function heartbeatFixture(t) {
  t.mock.timers.enable({apis:['setTimeout','setInterval']});
  const original=globalThis.WebSocket,sent=[];
  globalThis.WebSocket=class extends EventTarget {
    readyState=1;
    constructor(){super();queueMicrotask(()=>this.dispatchEvent(new Event('open')));}
    close(){this.readyState=3;}
    send(raw) {
      const msg=JSON.parse(raw);
      if(msg.method==='initialize')this.reply(msg.id,{protocolVersion:'2025-11-25'});
      else if(msg.id || msg.method==='notifications/cancelled')sent.push(msg);
    }
    reply(id,result={}) {
      this.dispatchEvent(new MessageEvent('message',{data:JSON.stringify({jsonrpc:'2.0',id,result})}));
    }
  };
  const client=new LocalMcpClient({localMcpUrl:'ws://127.0.0.1:38765/mcp',localMcpToken:'test'});
  t.after(()=>{client.close();globalThis.WebSocket=original;});
  await client.connect();
  return {client,sent,tick:ms=>t.mock.timers.tick(ms)};
}

test('late heartbeat and ordinary replies restore liveness without replaying work',async t=>{
  const {client,sent,tick}=await heartbeatFixture(t);
  tick(20000);tick(10000);tick(10000);tick(10000);
  assert.equal(client.ready,true);
  assert.deepEqual(sent.map(m=>m.method),['ping','ping']);
  client.socket.reply(sent[0].id);
  tick(10000);tick(10000);tick(10000);
  const task=client.request('tools/call',{name:'command'});
  client.socket.reply(sent.at(-1).id,{ok:true});
  assert.deepEqual(await task,{ok:true});
  tick(10000);tick(10000);tick(10000);
  assert.equal(client.ready,true);
  assert.deepEqual(sent.map(m=>m.method),['ping','ping','ping','ping','tools/call','ping']);
});

test('three unanswered heartbeats close the connection',async t=>{
  const {client,sent,tick}=await heartbeatFixture(t);
  tick(20000);tick(10000);tick(10000);tick(10000);tick(10000);tick(9999);
  assert.equal(client.ready,true);
  tick(1);
  assert.equal(client.ready,false);
  await assert.rejects(client.connect(),/心跳超时.*连续 3 次/);
  assert.doesNotMatch(client.closedReason.message,/部分执行/);
  tick(60000);
  assert.deepEqual(sent.map(m=>m.method),['ping','ping','ping']);
});

test('real disconnects immediately reject pending work even during a heartbeat',async t=>{
  const {client,tick}=await heartbeatFixture(t);
  tick(20000);
  const work=client.request('tools/call',{name:'command'});
  client.socket.dispatchEvent(new Event('close'));
  await assert.rejects(work,/连接已断开/);
  assert.equal(client.ready,false);
  assert.equal(client.pending.size,0);
});

test('request timeouts identify the operation and duration without exposing arguments',async t=>{
  const {client,sent,tick}=await heartbeatFixture(t);
  const read=client.request('venus/workspace',{operation:'artifact_inventory'},10000);
  tick(10000);
  await assert.rejects(read,/artifact_inventory，10 秒）$/);
  const work=client.request('tools/call',{name:'browser_code',arguments:{code:'secret'}},5000);
  tick(5000);
  await assert.rejects(work,error=>/browser\.code，5 秒.*部分执行/.test(error.message)&&!error.message.includes('secret'));
  assert.deepEqual(sent.map(m=>m.method),['venus/workspace','notifications/cancelled','tools/call','notifications/cancelled']);
});
