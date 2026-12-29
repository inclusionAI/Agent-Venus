import {OfficeZip} from './office-zip.js';

async function renderOffice(bytes, format, pages, signal) {
  const zip = new OfficeZip(bytes, signal);
  const main = format === 'pptx' ? 'ppt/presentation.xml' : 'word/document.xml';
  if (!zip.entries.has(main)) throw new Error(`Missing ${main}`);
  const parts = [];
  for (const name of zip.entries.keys()) {
    if (/\.(xml|rels)$/i.test(name) || /^(word|ppt)\/media\/[^/]+\.(png|jpe?g|gif|webp|bmp)$/i.test(name))
      parts.push([name,await zip.read(name)]);
  }
  signal?.throwIfAborted();
  const frame = document.createElement('iframe');
  frame.inert = true;
  frame.setAttribute('aria-hidden','true');
  frame.style.cssText = 'position:fixed;left:-10000px;top:0;width:1400px;height:1200px;pointer-events:none;border:0';
  frame.src = chrome.runtime.getURL('src/office-preview/frame.html');
  const {port1,port2} = new MessageChannel();
  let timer, abort;
  try {
    return await new Promise((resolve,reject)=>{
      timer = setTimeout(()=>reject(new Error('Office preview timed out')),30000);
      abort = ()=>reject(signal.reason);
      signal?.addEventListener('abort',abort,{once:true});
      port1.onmessage = ({data})=>data.error ? reject(new Error(data.error)) : resolve(data);
      frame.onload = ()=>frame.contentWindow.postMessage({parts,pages,format},'*',[port2,...parts.map(([,data])=>data.buffer)]);
      document.body.append(frame);
    });
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort',abort);
    frame.remove();
    port1.close();
    port2.close();
  }
}

export async function previewOffice(result,signal) {
  const {data,header,pages,format} = result.products[0];
  signal?.throwIfAborted();
  const bytes = Uint8Array.from(atob(data),c=>c.charCodeAt(0));
  const {total,selected,images,missingImages} = await renderOffice(bytes,format,pages,signal);
  const slides = format === 'pptx';
  const note = slides
    ? 'Static slides. Fonts, charts, diagrams and effects may differ from PowerPoint. Animations are omitted.'
    : 'Fonts, wrapping and page breaks can differ from Word. Oversized blocks are tiled. Do not infer exact Word page counts.';
  let summary = `${header}\n${format.toUpperCase()} browser preview (approximate). ${note}\nPreview pages: ${selected.join(', ')} of ${total}.`;
  if (selected.length < total) summary += ' PARTIAL view. Request other preview pages with pages (max 20).';
  if (missingImages) summary += ` ${missingImages} embedded images could not be rendered.`;
  const products = [{type:'text',text:summary}];
  images.forEach((dataUrl,i)=>products.push({type:'text',text:`${slides?'Slide':'Preview'} ${selected[i]} of ${total}`},{type:'image',dataUrl}));
  return {products,metadata:{...result.metadata,renderer:slides?'pptx-browser':'docx-preview',approximate:true,
    pages:total,selected_pages:selected,review_mode:'image',preview_long_edge:1080,missing_images:missingImages}};
}
