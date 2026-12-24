import test from 'node:test';
import assert from 'node:assert/strict';
import {createPlan,updatePlan} from '../src/plan-store.js';
const tree=()=>createPlan({task:'root',children:[{task:'first'},{task:'second'}]});
const status=(id,value)=>({op:'update_node',node_id:id,status:value});
const evidence=[{ref:'https://fixture.test',summary:'verified'}];

for(const [children,expected] of [
  [['pending','pending'],'pending'],[['completed','completed'],'completed'],
  [['blocked','completed'],'blocked'],[['blocked','blocked'],'blocked'],
  [['pending','completed'],'in_progress'],[['pending','blocked'],'in_progress'],
  [['in_progress','blocked'],'in_progress'],
])test(`parent accepts child-derived ${expected} for ${children.join('+')} regardless of operation order`,()=>{
  const changes=[status('n2',children[0]),status('n3',children[1])];
  for(const operations of [[status('n1',expected),...changes],[...changes,status('n1',expected)]]) {
    const result=updatePlan(tree(),operations);
    assert.equal(result.root.status,expected);assert.equal(result.revision,2);
  }
});
test('nested parents are checked against recursively derived final state',()=>{
  const initial=createPlan({task:'root',children:[{task:'branch',children:[{task:'leaf'}]}]});
  const next=updatePlan(initial,[status('n1','completed'),status('n2','completed'),status('n3','completed')]);
  assert.equal(next.root.status,'completed');assert.equal(next.root.children[0].status,'completed');
});
test('parent status with refreshed result and evidence is accepted',()=>{
  const next=updatePlan(tree(),[status('n2','completed'),status('n3','completed'),{...status('n1','completed'),task:'updated root',result:'all done',evidence}]);
  assert.equal(next.root.task,'updated root');assert.equal(next.root.result,'all done');assert.deepEqual(next.root.evidence,evidence);
});
test('redundant parent status does not invalidate summaries or ancestor evidence',()=>{
  const initial=createPlan({task:'root',children:[{task:'branch',children:[{task:'leaf'}]}]});
  const complete=updatePlan(initial,[status('n3','completed'),{op:'update_node',node_id:'n2',result:'branch done',evidence},{op:'update_node',node_id:'n1',result:'root done',evidence}]);
  const next=updatePlan(complete,[status('n2','completed')]);
  assert.deepEqual(next.root,complete.root);
});
test('inconsistent parent status rolls back children, summaries and revision',()=>{
  const initial=tree(),before=structuredClone(initial);
  assert.throws(()=>updatePlan(initial,[status('n2','completed'),{...status('n1','completed'),task:'wrong',result:'wrong',evidence}]),/Parent node n1 status conflict: requested completed, but children derive in_progress/);
  assert.deepEqual(initial,before);
  assert.throws(()=>updatePlan(initial,[status('n1','invented')]),/Invalid plan status/);
});
test('final parent assertion wins if multiple operations set its status',()=>{
  const next=updatePlan(tree(),[status('n1','completed'),status('n1','pending')]);
  assert.equal(next.root.status,'pending');
  assert.throws(()=>updatePlan(tree(),[status('n1','pending'),status('n1','completed')]),/status conflict/);
});
test('adding unfinished work reopens a completed parent and matching assertion is allowed',()=>{
  const complete=updatePlan(tree(),[status('n2','completed'),status('n3','completed')]);
  const add={op:'add_child',parent_id:'n1',task:'extra'};
  assert.equal(updatePlan(complete,[status('n1','in_progress'),add]).root.status,'in_progress');
  assert.throws(()=>updatePlan(complete,[status('n1','completed'),add]),/children derive in_progress/);
});
test('parent assertions removed by later structural changes do not apply to absent parents',()=>{
  const initial=createPlan({task:'root',children:[{task:'branch',children:[{task:'leaf'}]}]});
  const next=updatePlan(initial,[status('n2','completed'),{op:'remove_subtree',node_id:'n2',reason:'scope changed'}]);
  assert.deepEqual(next.root.children,[]);assert.equal(next.root.status,'pending');
});
