import { artifactType, isSubmitFile } from './artifacts.js';

const DOCUMENTS=new Set(['doc','docx','xls','xlsx','ppt','pptx','pdf']);
const IMAGES=new Set(['png','jpg','jpeg','webp','gif']);
const PROCESS_FOLDERS=new Set(['scripts','logs','screenshots','captures','trajectory','raw','raw_data','tmp','temp','cache','__pycache__']);
const boundary=char=>!char || /[\s`"'<>()[\]{}，。；：！？、,;:!?]/u.test(char);
function normalize(value,foldCase=false) {
  const text=String(value||'').replace(/\\/g,'/').normalize('NFC');
  return foldCase?text.toLowerCase():text;
}
function referenceIn(text,path) {
  for(let index=text.indexOf(path);index>=0;index=text.indexOf(path,index+1)) {
    if(boundary(text[index-1]) && boundary(text[index+path.length]))return true;
  }
  return false;
}

// This only prioritizes presentation. It never changes the artifact inventory,
// moves files or asks the model to produce another answer.
export function presentArtifacts(files,answer='',workspacePath='',limit=5) {
  // Older conversations saved the entire workspace. Filter before matching names.
  files=files.filter(isSubmitFile);
  const windows=/^(?:[a-z]:[\\/]|\\\\)/i.test(workspacePath);
  const root=normalize(workspacePath,windows).replace(/\/$/,'');
  const text=normalize(String(answer).replace(/(?:%[\da-f]{2})+/gi,value=>{
    try{return decodeURIComponent(value);}catch{return value;}
  }),windows);
  const names=new Map();
  for(const file of files) {
    const name=normalize(file.path,windows).split('/').at(-1);
    names.set(name,(names.get(name)||0)+1);
  }
  const ranked=files.map(file=>{
    const path=normalize(file.path,windows),name=path.split('/').at(-1);
    const exact=[`./${path}`];
    if(path.includes('/'))exact.push(path);
    if(root) {
      const absolute=`${root}/${path}`;
      exact.push(absolute,`file://${absolute.startsWith('/')?'':'/'}${absolute}`);
    }
    const mention=exact.some(value=>referenceIn(text,value))?2:
      names.get(name)===1 && referenceIn(text,name)?1:0;
    const extension=name.split('.').at(-1).toLowerCase();
    const process=!artifactType(file.path).primary || path.split('/').slice(0,-1).some(part=>PROCESS_FOLDERS.has(part.toLowerCase())) ||
      (IMAGES.has(extension) && /^(?:screenshot|capture|截图)(?:[_. -]|\d|$)/i.test(name));
    return {file,mention,process,priority:DOCUMENTS.has(extension)?0:1};
  }).sort((a,b)=>b.mention-a.mention || a.priority-b.priority || a.file.path.localeCompare(b.file.path,undefined,{numeric:true}));
  const deliverables=ranked.filter(item=>item.mention || !item.process);
  return {
    main:deliverables.slice(0,limit).map(item=>item.file),
    other:deliverables.slice(limit).map(item=>item.file),
    process:ranked.filter(item=>!item.mention && item.process).map(item=>item.file),
  };
}
