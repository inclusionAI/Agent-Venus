import test from 'node:test';
import assert from 'node:assert/strict';
import {downloadFilename} from '../src/workspace-downloads.js';

test('download names flatten traversal, preserve Unicode and reserve runtime files',()=>{
  assert.equal(downloadFilename('attachment; filename="../plan.json"'),'download-plan.json');
  assert.equal(downloadFilename("attachment; filename*=UTF-8''%E6%8A%A5%E5%91%8A.csv"),'报告.csv');
  assert.equal(downloadFilename('', 'https://example.test/a%20b.txt?token=1'),'a b.txt');
  assert.equal(downloadFilename('', '', 'C:\\unsafe\\file.txt'),'file.txt');
  assert.equal(downloadFilename('', '', '.'),'download');
  assert.equal(downloadFilename('', '', 'CON.txt'),'download-CON.txt');
  assert.equal(downloadFilename('', '', 'a\u0000b.txt'),'a_b.txt');
  assert.equal(downloadFilename('', 'https://example.test/a', 'chosen.csv'),'chosen.csv');
  assert.equal(downloadFilename('attachment; filename="server.csv"', '', 'chosen.csv'),'server.csv');
});
