import { artifactSize, artifactType } from './artifacts.js';
import { presentArtifacts } from './artifact-presentation.js';

function element(tag, className, text) {
  const node=document.createElement(tag);
  if(className)node.className=className;
  if(text!==undefined)node.textContent=text;
  return node;
}

export function renderArtifactCards(parent, bundle, {conversationId, request, answer=''}) {
  if(!bundle)return;
  const {main,other,process}=presentArtifacts(bundle.files||[],answer,bundle.workspacePath);
  const count=main.length+other.length+process.length;
  if(!count && !bundle.warning)return;
  const section=element('section','artifact-section');
  section.setAttribute('aria-label','本次产物');
  section.append(element('h3','artifact-heading',`本次产物${count?' · '+count:''}`));
  const root=element('div','artifact-root',bundle.workspacePath);
  root.title=bundle.workspacePath;
  section.append(root);
  const context={conversationId,workspacePath:bundle.workspacePath};
  const cards=new Map();
  function card(file) {
    const row=element('article','artifact-card');
    row.dataset.path=file.path;
    const heading=element('div','artifact-card-heading');
    const name=element('strong','artifact-name',file.name||file.path.split('/').at(-1));
    name.title=file.path;
    heading.append(name,element('span','artifact-change',file.change==='updated'?'已更新':'新生成'));
    const info=element('div','artifact-info',`${artifactType(file.path).label} · ${artifactSize(file.size)}`);
    const path=element('div','artifact-path',file.path);
    const status=element('div','artifact-status');
    status.setAttribute('role','status');
    const button=element('button','secondary-button artifact-open','打开所在文件夹');
    button.type='button';
    button.setAttribute('aria-label',`打开 ${file.name||file.path} 所在文件夹`);
    button.addEventListener('click',async()=>{
      button.disabled=true;status.textContent='正在打开…';
      try {
        await request('open_artifact_folder',{...context,path:file.path});
        status.textContent='已请求打开文件夹';
      } catch(error) {status.textContent=error.message;}
      finally {button.disabled=false;}
    });
    row.append(heading,info,path,button,status);
    cards.set(file.path,{file,status,row});
    return row;
  }
  const primary=element('div','artifact-primary');
  for(const file of main)primary.append(card(file));
  section.append(primary);
  if(other.length || process.length) {
    const details=element('details','artifact-others');
    details.append(element('summary','',`查看其余 ${other.length+process.length} 个文件`));
    const search=element('input','artifact-search');
    search.type='search';search.placeholder='搜索全部文件名或路径';
    search.setAttribute('aria-label','搜索本次全部产物');
    const results=element('div','artifact-search-status');
    results.setAttribute('role','status');
    details.append(search,results);
    for(const file of other)details.append(card(file));
    let processDetails;
    if(process.length) {
      processDetails=element('details','artifact-process');
      processDetails.append(element('summary','',`过程文件 · ${process.length}`));
      for(const file of process)processDetails.append(card(file));
      details.append(processDetails);
    }
    let processWasOpen=false,searching=false;
    const filter=()=>{
      const query=search.value.trim().normalize('NFC').toLocaleLowerCase();
      if(query && !searching)processWasOpen=processDetails?.open||false;
      let count=0;
      for(const {file,row} of cards.values()) {
        const matches=!query || `${file.path}\n${file.name||''}`.normalize('NFC').toLocaleLowerCase().includes(query);
        row.hidden=!matches;if(matches)count++;
      }
      if(processDetails) {
        const hasMatches=process.some(file=>!cards.get(file.path).row.hidden);
        processDetails.hidden=!hasMatches;
        if(query)processDetails.open=hasMatches;
        else if(searching)processDetails.open=processWasOpen;
      }
      searching=Boolean(query);
      results.textContent=query?(count?`匹配 ${count} 个文件`:'没有匹配的文件'):'';
    };
    search.addEventListener('input',filter);
    details.addEventListener('toggle',()=>{
      if(!details.open){search.value='';filter();}
    });
    section.append(details);
  }
  if(bundle.warning)section.append(element('p','artifact-warning',bundle.warning));
  {
    const button=element('button','secondary-button','打开任务文件夹');
    button.type='button';
    const status=element('div','artifact-status');
    status.setAttribute('role','status');
    button.addEventListener('click',async()=>{
      button.disabled=true;
      try {await request('open_artifact_folder',{...context,path:''});status.textContent='已请求打开文件夹';}
      catch(error){status.textContent=error.message;}
      finally {button.disabled=false;}
    });
    section.append(button,status);
  }
  parent.append(section);
  // Read-only verification also runs for persisted cards when a conversation reopens.
  if(cards.size)request('artifact_status',{...context,paths:[...cards.keys()]}).then(statuses=>{
    for(const current of statuses) {
      const entry=cards.get(current.path);
      if(!entry)continue;
      if(!current.exists)entry.status.textContent=current.reason||'文件已移动或删除';
      else if(current.fingerprint!==entry.file.fingerprint)entry.status.textContent='此文件在本次任务结束后又有更新';
    }
  }).catch(error=>{
    for(const entry of cards.values())entry.status.textContent=`暂无法核对文件：${error.message}`;
  });
  return section;
}
