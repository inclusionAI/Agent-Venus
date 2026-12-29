import {estimateRequestTokens} from './context-budget.js';
import {getDocument, PDFWorker} from './pdfjs/pdf.min.mjs';

const asset = name => new URL('./pdfjs/' + name, import.meta.url).href;
const LONG_EDGE = 1080;
const TEXT_LIMIT = 25000;

function pageText(items) {
  // Keep the content stream order and PDF.js line breaks. Separate columns
  // whose glyphs have a horizontal gap but no literal space in the PDF.
  let text = '', previous;
  for (const item of items) {
    if (typeof item.str !== 'string') continue;
    if (previous && item.str && !previous.hasEOL && !/\s$/.test(previous.str) && !/^\s/.test(item.str)) {
      const gap = item.transform[4] - previous.transform[4] - previous.width;
      if (gap > Math.max(previous.height, item.height) * 0.25) text += ' ';
    }
    text += item.str;
    if (item.hasEOL) text += '\n';
    previous = item;
  }
  return text.trim();
}

async function pageImage(page, signal) {
  const size = page.getViewport({scale:1});
  const viewport = page.getViewport({scale:LONG_EDGE / Math.max(size.width, size.height)});
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(viewport.width));
  canvas.height = Math.max(1, Math.round(viewport.height));
  const rendering = page.render({canvas, viewport});
  const cancel = () => rendering.cancel();
  signal.addEventListener('abort',cancel,{once:true});
  try {
    await rendering.promise;
    signal.throwIfAborted();
    return {type:'image',dataUrl:canvas.toDataURL('image/png')};
  } finally {
    signal.removeEventListener('abort',cancel);
    canvas.width = canvas.height = 0;
  }
}

async function readPages(pdf, request, metadata, signal) {
  const total = pdf.numPages;
  const selected = request.pages ?? Array.from({length:total <= 10 ? total : 5},(_,i)=>i+1);
  if (!selected.length || selected.some(n=>n>total))
    throw new Error(`Page out of range: document has ${total} pages (1-based).`);
  const imagesOnly = request.mode === 'image';
  let summary = `${request.header}\ntotal_pages=${total}; selected_pages=[${selected.join(', ')}]\n`;
  if (selected.length < total) {
    summary += 'PARTIAL view. Request other pages by range or list (max 20 per call). ';
    const last = selected.at(-1);
    if (last < total && selected.every((n,i)=>n===selected[0]+i))
      summary += `Continue with pages="${last+1}-${Math.min(total,last+5)}".`;
    summary += '\n';
  }
  summary += imagesOnly ? 'PNG previews, longest edge 1080px.'
    : 'Extracted PDF text. Verify columns and layout with mode="image". Read attached page images visually.';
  const products = [{type:'text',text:summary}];
  const visualPages = [];
  for (const number of selected) {
    signal.throwIfAborted();
    const page = await pdf.getPage(number);
    try {
      let text = '';
      if (!imagesOnly) {
        try { text = pageText((await page.getTextContent()).items); }
        catch { signal.throwIfAborted(); } // A broken text layer may still render.
      }
      signal.throwIfAborted();
      const label = `Page ${number} of ${total}`;
      if (/[^\s\p{C}\uFFFD]/u.test(text)) {
        products.push({type:'text',text:`--- ${label} ---\n${text}`});
      } else {
        if (!imagesOnly) visualPages.push(number);
        products.push({type:'text',text:imagesOnly ? label : `${label}: no readable text layer. Read this page image directly.`});
        products.push(await pageImage(page,signal));
      }
    } finally { page.cleanup(); }
  }
  const text = products.filter(p=>p.type==='text').map(p=>p.text).join('\n');
  if (estimateRequestTokens([{role:'tool',content:JSON.stringify(text)}]) > TEXT_LIMIT)
    throw new Error('Document text exceeds the read budget. Select fewer pages or use mode="image".');
  const mode = imagesOnly || visualPages.length===selected.length ? 'image' : visualPages.length ? 'mixed' : 'text';
  return {products,metadata:{...metadata,renderer:'pdf.js',pages:total,selected_pages:selected,
    review_mode:mode,visual_fallback_pages:visualPages,...(mode==='text'?{}:{preview_long_edge:LONG_EDGE})}};
}

export async function previewPdf(result, signal) {
  const request = result.products[0];
  const deadline = AbortSignal.timeout(60000);
  const stop = signal ? AbortSignal.any([signal,deadline]) : deadline;
  stop.throwIfAborted();
  const data = Uint8Array.fromBase64 ? Uint8Array.fromBase64(request.data) : decodeBase64(request.data);
  // Own a dedicated parser worker so cancellation can also stop a stalled PDF.
  const port = new Worker(asset('pdf.worker.min.mjs'),{type:'module'});
  const worker = new PDFWorker({port});
  let loading, abort;
  try {
    const interrupted = new Promise((_,reject)=>{
      abort = ()=>reject(stop.reason);
      stop.addEventListener('abort',abort,{once:true});
      port.onerror = ()=>reject(new Error('Could not load the bundled PDF.js worker.'));
    });
    loading = getDocument({data,worker,cMapUrl:asset('cmaps/'),cMapPacked:true,
      standardFontDataUrl:asset('standard_fonts/'),wasmUrl:asset('wasm/'),useWasm:false,
      useWorkerFetch:true,enableXfa:false,canvasMaxAreaInBytes:32*1024*1024});
    const review = loading.promise.then(pdf=>readPages(pdf,request,result.metadata,stop));
    return await Promise.race([review,interrupted]);
  } catch (error) {
    if (error.name==='PasswordException') throw new Error('This PDF is password protected. Review an unlocked copy.');
    if (deadline.aborted) throw new Error('PDF review timed out after 60 seconds. Try fewer pages.');
    throw error;
  } finally {
    stop.removeEventListener('abort',abort);
    port.onerror = null;
    if (loading) {
      const cleanup = loading.destroy().catch(()=>{});
      if (!stop.aborted) await Promise.race([cleanup,new Promise(resolve=>setTimeout(resolve,500))]);
    }
    worker.destroy();
    port.terminate();
  }
}

function decodeBase64(encoded) {
  const binary = atob(encoded);
  const data = new Uint8Array(binary.length);
  for (let i=0; i<binary.length; i++) data[i] = binary.charCodeAt(i);
  return data;
}
