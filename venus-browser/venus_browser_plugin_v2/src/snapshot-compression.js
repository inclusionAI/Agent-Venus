// Port of browser_venus/snapshot_compression.py. Matching uses the no-junk,
// autojunk=False SequenceMatcher algorithm; deltas always reference the latest
// full snapshot in the model-visible window, never another delta.
export const normalizeSnapshot=text=>text.replace(/^(\s*- [\w-]+) \[ref=e\d+\]/gm,'$1');
const chars=s=>Array.from(s).length;
const bytes=s=>new TextEncoder().encode(s).length;
const splitLines=s=>s.replace(/\r\n/g,'\n').split(/[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/).filter((_,i,a)=>i<a.length-1||a[i]!=='');
export function estimatedTokens(text) {
  return (text.match(/[A-Za-z0-9]+|[^\s]/gu)||[]).reduce((sum,s)=>sum+(/^[A-Za-z0-9]+$/.test(s)?Math.max(1,Math.ceil(s.length/4)):1),0);
}
export function redactSnapshotText(text) {
  const sentinel='\0browser_venus_redacted\0';let value=String(text).replaceAll('[REDACTED]',sentinel);
  const named='api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|id[_-]?token|refresh[_-]?token|password|passwd|session[_-]?cookie|authorization|proxy[_-]?authorization|cookie|set[_-]?cookie|secret|token';
  value=value.replace(new RegExp(`(\\b(?:${named})\\b["']?\\s*(?::|=(?!>))\\s*)(["'])(.*?)(\\2)`,'gi'),(_,prefix,q)=>prefix+q+sentinel+q);
  value=value.replace(/(\b(?:proxy-)?authorization\s*:\s*)(?:(?:bearer|basic)\s+)?([^\s"'\\,;}]+)/gi,(_,p)=>p+sentinel);
  value=value.replace(/(\b(?:set-)?cookie\s*:\s*)[^"'\\\r\n]+/gi,(_,p)=>p+sentinel);
  value=value.replace(new RegExp(`(\\b(?:${named})\\b["']?\\s*(?::|=(?!>))\\s*)([^\\s&,;"'\\\\}\\]]+)`,'gi'),(_,p)=>p+sentinel);
  value=value.replace(/(\b(?:[A-Za-z0-9_.-]*(?:session|cookie|csrf)[A-Za-z0-9_.-]*|[A-Za-z0-9_.-]*token)=)[^;\s&,"'\\]+/gi,(_,p)=>p+sentinel);
  value=value.replace(/\bbearer\s+[A-Za-z0-9._~+/=-]{8,}/gi,'Bearer '+sentinel);
  value=value.replace(/(\bcurl\b[^\r\n]*?\s-u\s+)[^\s"']+/gi,(_,p)=>p+sentinel);
  value=value.replace(/(https?:\/\/)[^/@\s:]+:[^/@\s]+@/gi,(_,p)=>p+sentinel+'@');
  value=value.replace(/\bsk-[A-Za-z0-9_-]{12,}\b/g,sentinel).replace(/\bAKIA[0-9A-Z]{16}\b/g,sentinel).replace(/\bAIza[0-9A-Za-z_-]{30,}\b/g,sentinel).replace(/\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b/g,sentinel);
  return value.replaceAll(sentinel,'[REDACTED]');
}
function matchingBlocks(a,b) {
  const b2j=new Map();b.forEach((s,j)=>{if(!b2j.has(s))b2j.set(s,[]);b2j.get(s).push(j);});
  function longest(alo,ahi,blo,bhi) {
    let bi=alo,bj=blo,size=0,j2len=new Map();
    for(let i=alo;i<ahi;i++) {
      const next=new Map();
      for(const j of b2j.get(a[i])||[]) {
        if(j<blo)continue;if(j>=bhi)break;
        const k=(j2len.get(j-1)||0)+1;next.set(j,k);
        if(k>size){bi=i-k+1;bj=j-k+1;size=k;}
      }
      j2len=next;
    }
    while(bi>alo&&bj>blo&&a[bi-1]===b[bj-1]){bi--;bj--;size++;}
    while(bi+size<ahi&&bj+size<bhi&&a[bi+size]===b[bj+size])size++;
    return [bi,bj,size];
  }
  const queue=[[0,a.length,0,b.length]],matches=[];
  while(queue.length) {
    const [alo,ahi,blo,bhi]=queue.pop(),[i,j,k]=longest(alo,ahi,blo,bhi);
    if(k){matches.push([i,j,k]);if(alo<i&&blo<j)queue.push([alo,i,blo,j]);if(i+k<ahi&&j+k<bhi)queue.push([i+k,ahi,j+k,bhi]);}
  }
  matches.sort((x,y)=>x[0]-y[0]||x[1]-y[1]);const merged=[];let i1=0,j1=0,k1=0;
  for(const [i2,j2,k2] of matches){if(i1+k1===i2&&j1+k1===j2)k1+=k2;else{if(k1)merged.push([i1,j1,k1]);[i1,j1,k1]=[i2,j2,k2];}}
  if(k1)merged.push([i1,j1,k1]);merged.push([a.length,b.length,0]);return merged;
}
function groupedOpcodes(a,b,blocks,n=3) {
  const codes=[];let i=0,j=0;
  for(const [ai,bj,size] of blocks) {
    const tag=i<ai?(j<bj?'replace':'delete'):j<bj?'insert':null;
    if(tag)codes.push([tag,i,ai,j,bj]);if(size)codes.push(['equal',ai,ai+size,bj,bj+size]);[i,j]=[ai+size,bj+size];
  }
  if(!codes.length)codes.push(['equal',0,1,0,1]);
  if(codes[0][0]==='equal'){const [tag,i1,i2,j1,j2]=codes[0];codes[0]=[tag,Math.max(i1,i2-n),i2,Math.max(j1,j2-n),j2];}
  if(codes.at(-1)[0]==='equal'){const [tag,i1,i2,j1,j2]=codes.at(-1);codes[codes.length-1]=[tag,i1,Math.min(i2,i1+n),j1,Math.min(j2,j1+n)];}
  const groups=[];let group=[];
  for(let [tag,i1,i2,j1,j2] of codes) {
    if(tag==='equal' && i2-i1>2*n){group.push([tag,i1,Math.min(i2,i1+n),j1,Math.min(j2,j1+n)]);groups.push(group);group=[];i1=Math.max(i1,i2-n);j1=Math.max(j1,j2-n);}
    group.push([tag,i1,i2,j1,j2]);
  }
  if(group.length && !(group.length===1&&group[0][0]==='equal'))groups.push(group);return groups;
}
function unifiedDiff(a,b,blocks,latest,old) {
  const groups=groupedOpcodes(a,b,blocks);if(!groups.length)return '';
  const range=(start,stop)=>{const length=stop-start;if(length===1)return String(start+1);return `${length?start+1:start},${length}`;};
  const lines=[`--- latest-event-${latest}`,`+++ historical-event-${old}`];
  for(const group of groups) {
    const first=group[0],last=group.at(-1);lines.push(`@@ -${range(first[1],last[2])} +${range(first[3],last[4])} @@`);
    for(const [tag,i1,i2,j1,j2] of group) {
      if(tag==='equal')lines.push(...a.slice(i1,i2).map(s=>' '+s));
      else {if(tag==='replace'||tag==='delete')lines.push(...a.slice(i1,i2).map(s=>'-'+s));if(tag==='replace'||tag==='insert')lines.push(...b.slice(j1,j2).map(s=>'+'+s));}
    }
  }
  return lines.join('\n');
}
export function compressSnapshots(events) {
  const groups=new Map(),replacements=new Map(),manifest=[];
  for(const event of [...events].sort((a,b)=>a.seq-b.seq)) {
    const p=event.payload||{},execution=p.execution_result||{},products=execution.value,metadata=p.metadata||{};
    if(event.event_type!=='action.completed'||p.action_kind!=='browser.snapshot'||execution.status!=='success'||!Array.isArray(products)||products.length!==1||products[0]?.type!=='text')continue;
    if(metadata.snapshot_ref||p.action_args?.ref||!p.page_id||!p.url)continue;
    let text=products[0].text;if(typeof text!=='string'||!text.trim()||text.includes('### Scope:'))continue;
    text=redactSnapshotText(text);
    const key=JSON.stringify([p.page_id,p.url,metadata.snapshot_depth,splitLines(text).filter(s=>s.startsWith('### '))]);
    if(!groups.has(key))groups.set(key,[]);groups.get(key).push([event,text]);
  }
  for(const snapshots of groups.values()) {
    const [latest,latestText]=snapshots.at(-1),baseline=normalizeSnapshot(latestText);
    for(const [old,text] of snapshots.slice(0,-1)) {
      const normalized=normalizeSnapshot(text),reference=`turn ${latest.step+1}, event ${latest.seq}`;
      let mode,similarity,rendered;
      if(normalized===baseline){mode='unchanged';similarity=1;rendered=`Historical snapshot unchanged from the full snapshot at ${reference} (ignoring generated ref numbers). Use refs only from the latest full snapshot.`;}
      else {
        const a=splitLines(baseline),b=splitLines(normalized),blocks=matchingBlocks(a,b);
        similarity=(a.length+b.length)?2*blocks.reduce((sum,x)=>sum+x[2],0)/(a.length+b.length):1;
        if(similarity<0.8)continue;mode='reverse_diff';
        rendered=`This is a reverse unified diff version of the historical snapshot, from the full snapshot at ${reference} to this older snapshot (turn ${old.step+1}, event ${old.seq}).\n'-' lines belong to the latest version; '+' lines belong to this older version. Unchanged lines are inherited from the latest full snapshot.\n`+unifiedDiff(a,b,blocks,latest.seq,old.seq);
      }
      const limit=mode==='unchanged'?1:0.6;
      if(bytes(rendered)>=limit*bytes(text)||estimatedTokens(rendered)>=limit*estimatedTokens(text))continue;
      replacements.set(old.seq,rendered);manifest.push({event_seq:old.seq,baseline_event_seq:latest.seq,mode,similarity:Number(similarity.toFixed(4)),original_chars:chars(text),compressed_chars:chars(rendered),size_metric:'estimated_tokens_and_utf8_bytes'});
    }
  }
  return {replacements,manifest};
}
