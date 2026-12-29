// Python-compatible tree schema, atomic updates and ancestor invalidation.
const statuses = ['pending', 'in_progress', 'blocked', 'completed'];
function object(value, allowed, required) {
  if (!value || typeof value !== 'object' || Array.isArray(value)
    || Object.keys(value).some(k => !allowed.includes(k)) || required.some(k => !(k in value))) throw new Error('Invalid plan fields');
}
function text(value, nonempty = false) {
  if (typeof value !== 'string' || (nonempty && !value.trim())) throw new Error('Expected plan text');
  return value.trim();
}
function aggregate(children) {
  const s = new Set(children.map(c => c.status));
  return s.size === 1 && s.has('completed') ? 'completed' : s.size === 1 && s.has('pending') ? 'pending'
    : s.has('blocked') && [...s].every(x => ['blocked','completed'].includes(x)) ? 'blocked' : 'in_progress';
}
function mode(value='undecided') {
  if(!['undecided','sequential'].includes(value))throw new Error('Invalid sequential plan execution_mode');
  return value;
}
function node(spec, plan, depth = 0) {
  if (depth > 30 || plan.next_id > 2000) throw new Error('Plan is too large');
  object(spec, ['task','children','status','execution_mode'], ['task']);
  if ('status' in spec && spec.status !== 'pending') throw new Error('New plan nodes must start pending; use update_plan after verification');
  if (spec.children !== undefined && !Array.isArray(spec.children)) throw new Error('children must be an array');
  const n = {id:`n${plan.next_id++}`,task:text(spec.task,true),status:'pending',execution_mode:mode(spec.execution_mode),result:'',evidence:[],children:[]};
  n.children = (spec.children || []).map(c => node(c,plan,depth+1)); return n;
}
export function createPlan(spec, existing = null) {
  if (existing) throw new Error('Plan exists; use update_plan');
  const p = {schema_version:1,revision:1,next_id:1}; p.root = node(spec,p); return p;
}
// Same committed delta as PlanStore.changes: new IDs, field patches (including
// implicit ancestor changes), and removed IDs. Never infer changes from a call.
export function planChanges(before,after) {
  function flatten(plan) {
    const nodes={};
    function visit(n,parent) {
      nodes[n.id]={parent_id:parent,task:n.task,status:n.status,execution_mode:mode(n.execution_mode),result:n.result,evidence:structuredClone(n.evidence),child_ids:n.children.map(c=>c.id)};
      n.children.forEach(child=>visit(child,n.id));
    }
    if(plan)visit(plan.root,null);return nodes;
  }
  const old=flatten(before),next=flatten(after),delta={revision:after.revision},added={},changed={};
  for(const [id,node] of Object.entries(next)) {
    if(!old[id])added[id]=node;
    else {
      const patch=Object.fromEntries(Object.entries(node).filter(([key,value])=>JSON.stringify(value)!==JSON.stringify(old[id][key])));
      if(Object.keys(patch).length)changed[id]=patch;
    }
  }
  const removed=Object.keys(old).filter(id=>!next[id]);
  if(Object.keys(added).length)delta.added=added;
  if(Object.keys(changed).length)delta.changed=changed;
  if(removed.length)delta.removed=removed;
  return delta;
}
export function updatePlan(existing, operations, experience='') {
  if (!existing) throw new Error('Create a plan first');
  if (!Array.isArray(operations)) throw new Error('operations must be an array');
  text(experience);
  const p = structuredClone(existing);
  const parentStatuses = new Map();
  function locate(id, n=p.root, ancestors=[]) {
    if (n.id === id) return {n,ancestors};
    for (const c of n.children) { const found=locate(id,c,[...ancestors,n]); if(found)return found; }
  }
  function find(id) { const found=locate(id); if(!found)throw new Error(`Unknown node ${id}`); return found; }
  const invalidate = nodes => nodes.forEach(n => { n.result='';n.evidence=[]; });
  for (const op of operations) {
    if(op.op === 'update_node') {
      object(op,['op','node_id','task','status','result','evidence','execution_mode'],['op','node_id']);
      if(Object.keys(op).length===2)throw new Error('No update fields');
      const {n,ancestors}=find(op.node_id), changes={};
      for(const k of ['task','status','result','evidence','execution_mode']) if(k in op) {
        if(k==='execution_mode'){changes[k]=mode(op[k]);continue;}
        if(k==='status') {
          if(!statuses.includes(op[k]))throw new Error(`Invalid plan status: ${op[k]}`);
          // A parent status is an assertion about the final batch, not an override.
          if(n.children.length){parentStatuses.set(n.id,op[k]);continue;}
          parentStatuses.delete(n.id);
        }
        if(k==='evidence') {
          if(!Array.isArray(op[k]))throw new Error('Invalid evidence');
          changes[k]=op[k].map(e=>{object(e,['ref','summary'],['ref','summary']);return {ref:text(e.ref,true),summary:text(e.summary,true)};});
        } else changes[k]=text(op[k],k==='task');
      }
      if(Object.keys(changes).some(k=>JSON.stringify(changes[k])!==JSON.stringify(n[k]))) {
        if(Object.keys(changes).some(k=>k!=='execution_mode'&&JSON.stringify(changes[k])!==JSON.stringify(n[k])))invalidate(ancestors);
        const changedTask='task' in changes && changes.task!==n.task;
        if(changedTask || (n.status==='completed' && changes.status && changes.status!=='completed'))invalidate([n]);
        if(changedTask && !n.children.length)n.status='pending';
        Object.assign(n,changes);
      }
    } else if(op.op==='add_child') {
      object(op,['op','parent_id','task','children','status','execution_mode'],['op','parent_id','task']);
      const {n,ancestors}=find(op.parent_id);
      n.children.push(node({task:op.task,execution_mode:op.execution_mode,...('children' in op ? {children:op.children}:{}),...('status' in op ? {status:op.status}:{})},p));invalidate([...ancestors,n]);
    } else if(op.op==='remove_subtree') {
      object(op,['op','node_id','reason'],['op','node_id','reason']);text(op.reason,true);
      const {n,ancestors}=find(op.node_id), parent=ancestors.at(-1);
      if(!parent)throw new Error('Cannot remove root');
      parent.children=parent.children.filter(c=>c!==n);if(!parent.children.length)parent.status='pending';invalidate(ancestors);
    } else throw new Error('Unknown plan operation');
  }
  function recalc(n) { n.children.forEach(recalc);if(n.children.length)n.status=aggregate(n.children); }
  recalc(p.root);
  for(const [id,requested] of parentStatuses) {
    const found=locate(id);
    // A later removal can remove the node or turn it into a leaf.
    if(found?.n.children.length && found.n.status!==requested) {
      throw new Error(`Parent node ${id} status conflict: requested ${requested}, but children derive ${found.n.status} after this batch. Update the child statuses or use ${found.n.status} for the parent`);
    }
  }
  p.revision++;(p.experiences??=[]).push({revision:p.revision,experience});return p;
}
