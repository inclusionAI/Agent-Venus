// Read only requested OOXML ZIP entries. No filesystem extraction or external requests.
const MAX_PART = 8 * 1024 * 1024;
const MAX_TOTAL = 40 * 1024 * 1024;
const crcTable=Uint32Array.from({length:256},(_,n)=>{
  for(let bit=0;bit<8;bit++)n=n&1?0xedb88320^(n>>>1):n>>>1;return n>>>0;
});
function crc32(bytes) {
  let value=0xffffffff;
  for(const byte of bytes)value=crcTable[(value^byte)&255]^(value>>>8);
  return (value^0xffffffff)>>>0;
}
const decoder = new TextDecoder('utf-8', {fatal:true});
function validName(name) {
  return name && !/[\\\0]/.test(name) && !name.startsWith('/') && !name.includes(':')
    && !name.split('/').some(p => p === '.' || p === '..');
}
export class OfficeZip {
  constructor(bytes, signal) {
    this.bytes=bytes;this.signal=signal;this.entries=new Map();this.total=0;
    const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
    let end=-1;
    for(let i=bytes.length-22;i>=Math.max(0,bytes.length-65557);i--) {
      if(view.getUint32(i,true)===0x06054b50 && i+22+view.getUint16(i+20,true)===bytes.length){end=i;break;}
    }
    if(end<0)throw new Error('Not an unencrypted DOCX/XLSX/PPTX ZIP package');
    const count=view.getUint16(end+10,true),size=view.getUint32(end+12,true),offset=view.getUint32(end+16,true);
    if(view.getUint16(end+4,true)||view.getUint16(end+6,true)||view.getUint16(end+8,true)!==count || count===65535 || size===0xffffffff || offset===0xffffffff)throw new Error('Multipart and ZIP64 Office archives are unsupported');
    if(count>10000 || offset+size>end)throw new Error('Office archive directory exceeds limits');
    let position=offset;
    for(let i=0;i<count;i++) {
      if(position+46>offset+size || view.getUint32(position,true)!==0x02014b50)throw new Error('Invalid Office ZIP directory');
      const flags=view.getUint16(position+8,true),method=view.getUint16(position+10,true);
      const compressed=view.getUint32(position+20,true),length=view.getUint32(position+24,true),local=view.getUint32(position+42,true);
      const nameLength=view.getUint16(position+28,true),extra=view.getUint16(position+30,true),comment=view.getUint16(position+32,true);
      const next=position+46+nameLength+extra+comment;
      if(next>offset+size)throw new Error('Invalid Office ZIP entry');
      const name=decoder.decode(bytes.subarray(position+46,position+46+nameLength));
      if(!validName(name)||this.entries.has(name))throw new Error('Invalid or duplicate Office package path');
      if(flags&1 || [compressed,length,local].includes(0xffffffff) || view.getUint16(position+34,true))throw new Error('Encrypted, multipart and ZIP64 Office entries are unsupported');
      this.entries.set(name,{flags,method,compressed,length,local,crc:view.getUint32(position+16,true)});position=next;
    }
    if(position!==offset+size)throw new Error('Invalid Office ZIP directory size');
    this.directoryOffset=offset;
  }
  async read(name) {
    this.signal?.throwIfAborted();
    const entry=this.entries.get(name);if(!entry)throw new Error(`Office package part missing: ${name}`);
    if(entry.length>MAX_PART || this.total+entry.length>MAX_TOTAL)throw new Error('Office extraction limit: 8 MB per part, 40 MB total. Split the document.');
    const view=new DataView(this.bytes.buffer,this.bytes.byteOffset,this.bytes.byteLength),p=entry.local;
    if(p+30>this.directoryOffset || view.getUint32(p,true)!==0x04034b50)throw new Error('Invalid Office ZIP local entry');
    if(view.getUint16(p+6,true)&1 || view.getUint16(p+8,true)!==entry.method)throw new Error('Invalid Office ZIP compression');
    const n=view.getUint16(p+26,true),extra=view.getUint16(p+28,true),start=p+30+n+extra;
    if(start+entry.compressed>this.directoryOffset || decoder.decode(this.bytes.subarray(p+30,p+30+n))!==name)throw new Error('Invalid Office ZIP part bounds');
    const compressed=this.bytes.subarray(start,start+entry.compressed);let bytes;
    if(entry.method===0)bytes=compressed.slice();
    else if(entry.method===8) {
      const reader=new Blob([compressed]).stream().pipeThrough(new DecompressionStream('deflate-raw')).getReader();
      const chunks=[];let total=0;
      const abort=()=>{reader.cancel().catch(()=>{});};this.signal?.addEventListener('abort',abort,{once:true});
      try {
        while(true) {
          this.signal?.throwIfAborted();const {done,value}=await reader.read();if(done)break;
          total+=value.length;if(total>entry.length || total>MAX_PART)throw new Error('Office ZIP expands beyond declared limits');
          chunks.push(value);
        }
      } finally {this.signal?.removeEventListener('abort',abort);await reader.cancel().catch(()=>{});}
      bytes=new Uint8Array(total);let at=0;for(const chunk of chunks){bytes.set(chunk,at);at+=chunk.length;}
    } else throw new Error(`Unsupported Office ZIP compression: ${entry.method}`);
    this.signal?.throwIfAborted();
    if(bytes.length!==entry.length)throw new Error('Office ZIP part length mismatch');
    if(crc32(bytes)!==entry.crc)throw new Error('Office ZIP checksum mismatch; file may be damaged');
    this.total+=bytes.length;return bytes;
  }
  async xml(name,optional=false) {
    if(optional&&!this.entries.has(name))return null;
    const bytes=await this.read(name);
    const utf16=bytes[0]===0xff&&bytes[1]===0xfe?'utf-16le':bytes[0]===0xfe&&bytes[1]===0xff?'utf-16be':null;
    const text=(utf16?new TextDecoder(utf16,{fatal:true}):decoder).decode(bytes);
    if(/<!DOCTYPE|<!ENTITY/i.test(text))throw new Error('DTD/entity declarations are unsupported in Office XML');
    const doc=new DOMParser().parseFromString(text,'application/xml');
    if(doc.getElementsByTagName('parsererror').length)throw new Error(`Malformed Office XML: ${name}`);
    return doc;
  }
}
