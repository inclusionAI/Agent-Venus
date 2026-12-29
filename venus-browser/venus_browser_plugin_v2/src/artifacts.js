const PRIMARY = new Set(['docx','doc','pdf','pptx','ppt','xlsx','xls','csv','md','txt','html','htm','png','jpg','jpeg','webp','svg','gif','zip','7z','tar','gz','mp3','mp4','wav']);
export function artifactType(path) {
  const extension = path.split('/').at(-1).split('.').at(-1).toLowerCase();
  const label = ({docx:'Word 文档',doc:'Word 文档',pdf:'PDF 文档',pptx:'演示文稿',ppt:'演示文稿',xlsx:'Excel 表格',xls:'Excel 表格',csv:'数据表',md:'Markdown 文档'})[extension] || (extension ? extension.toUpperCase()+' 文件' : '文件');
  return {primary:PRIMARY.has(extension),label};
}
// MCP paths are workspace-relative and use forward slashes on every platform.
export function isSubmitFile(file) {
  const path=file?.path;
  return typeof path==='string' && path.startsWith('submit/') && !path.includes('\\') &&
    path.split('/').every(part=>part && part!=='.' && part!=='..');
}
export function diffArtifacts(before, after) {
  if (before.workspacePath !== after.workspacePath) throw new Error('任务期间本地工作目录发生了变化');
  const baseline = new Map(before.files.filter(isSubmitFile).map(file => [file.path, file.fingerprint]));
  const files = after.files.filter(isSubmitFile).filter(file => baseline.has(file.path)
    ? baseline.get(file.path) !== file.fingerprint : before.complete).map(file => ({...file,change:baseline.has(file.path)?'updated':'created'}));
  files.sort((a,b) => Number(artifactType(b.path).primary)-Number(artifactType(a.path).primary) || a.path.localeCompare(b.path));
  return {files,workspacePath:after.workspacePath,
    warning:before.complete && after.complete ? '' : '文件较多或部分目录不可读，本次产物可能未列全；可打开任务文件夹查看。'};
}
export function artifactSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024*1024) return `${(bytes/1024).toFixed(1)} KB`;
  if (bytes < 1024*1024*1024) return `${(bytes/1024/1024).toFixed(1)} MB`;
  return `${(bytes/1024/1024/1024).toFixed(1)} GB`;
}
