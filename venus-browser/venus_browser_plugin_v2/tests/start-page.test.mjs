import test from 'node:test';
import assert from 'node:assert/strict';
import {isBootstrapUrl,prepareTaskTab} from '../src/start-page.js';

test('HTTP(S) and about:blank task starts preserve the current tab',async()=>{
  for(const url of ['about:blank','https://example.test/','http://example.test/']){
    const tab={id:7,url};assert.equal(await prepareTaskTab(tab,{}),tab);
  }
});
test('Chrome new-tab pages become an attachable blank page in the same tab',async()=>{
  for(const url of ['', 'chrome://newtab/', 'chrome://new-tab-page/', 'chrome-search://local-ntp/local-ntp.html']) {
    const calls=[];const tabs={async update(id,options){calls.push({id,...options});},async get(id){return{id,url:'about:blank'};}};
    const result=await prepareTaskTab({id:7,url},tabs);
    assert.deepEqual(calls,[{id:7,url:'about:blank'}]);assert.equal(result.id,7);assert.equal(result.url,'about:blank');
  }
});
test('a new-tab navigation already heading to a website is not overwritten',async()=>{
  const tab={id:7,url:'chrome://newtab/',pendingUrl:'https://example.test/'};
  assert.equal(await prepareTaskTab(tab,{}),tab);
});
test('internal browser pages and other extensions are not treated as blank pages',async()=>{
  for(const url of ['chrome://settings/','chrome://extensions/','chrome://newtab-other/','chrome-extension://other/page.html','file:///tmp/page.html']) {
    assert.equal(isBootstrapUrl(url),false);
    await assert.rejects(prepareTaskTab({id:7,url},{}),/内部页面/);
  }
});
