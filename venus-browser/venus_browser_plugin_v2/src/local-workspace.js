import { Workspace, safePath, base64 } from './workspace.js';
export class LocalWorkspace extends Workspace {
  constructor(id, client) { super(id); this.client = client; this.copiedDownloads = new Map(); }
  async init() { this.info = await this.client.workspace(this.id, 'info'); return this; }
  location() { return this.info; }
  async read(path) {
    const result = await this.client.workspace(this.id, 'read', {path});
    return new File([Uint8Array.from(atob(result.data), c => c.charCodeAt(0))], path.split('/').at(-1), {type: result.type});
  }
  async review(path,options={}) {
    const result=await this.client.workspace(this.id,'review',{path,pages:options.pages,mode:options.mode});
    return this.attachProductImages(result);
  }
  async attachProductImages(result) {
    for(const product of result.products||[]) {
      if(product.type!=='image'||!product.path)continue;
      const {data,type}=await this.client.workspace(this.id,'read',{path:product.path});
      product.dataUrl=`data:${type};base64,${data}`;
      delete product.path;
    }
    return result;
  }
  async write(path, data, internal = false, signal) {
    signal?.throwIfAborted();
    if (!internal && safePath(path)[0] === 'plan.json') throw new Error('Use plan tools to change plan.json');
    const bytes = typeof data === 'string' ? new TextEncoder().encode(data) : data instanceof Blob ? new Uint8Array(await data.arrayBuffer()) : new Uint8Array(data);
    return this.client.workspace(this.id, 'write', {path, data: base64(bytes)});
  }
  async list(path = '') { return this.client.workspace(this.id, 'list', {path}); }
  async importDownloads(records) {
    for (const record of records) {
      if (record.status !== 'completed' || !record.path || this.copiedDownloads.has(record.id)) continue;
      // Browser downloads are staged in OPFS by the background worker, then moved
      // into the same local directory used by Python, shell and review_file.
      this.staging ||= await new Workspace(this.id,true).init();
      const file = await this.staging.read(record.path);
      const saved = await this.client.workspace(this.id, 'saveDownload', {path: record.path, data: base64(new Uint8Array(await file.arrayBuffer()))});
      this.copiedDownloads.set(record.id, saved.path);
    }
    return records.map(record => this.copiedDownloads.has(record.id) ? {...record, path: this.copiedDownloads.get(record.id)} : record);
  }
}
