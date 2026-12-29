'use strict';

// docx-preview 0.4.1 only needs JSZip's read interface. The extension has
// already decompressed and checked these parts using its bounded OfficeZip.
window.JSZip = {
  async loadAsync(parts) {
    const files = Object.create(null);
    for (const [name, bytes] of parts) {
      files[name] = {async: async type => {
        if (type === 'blob') return new Blob([bytes]);
        if (type === 'uint8array') return bytes;
        if (type !== 'string') throw new Error('Unsupported DOCX part type');
        const encoding = bytes[0] === 255 ? 'utf-16le' : bytes[0] === 254 ? 'utf-16be' : 'utf-8';
        const text = new TextDecoder(encoding, {fatal:true}).decode(bytes);
        if (/<!DOCTYPE|<!ENTITY/i.test(text)) throw new Error('Unsupported DTD in DOCX');
        return text;
      }};
    }
    return {files};
  }
};

const styles = document.getElementById('styles');
const content = document.getElementById('content');
const edge = 1080;

// Each drawing is self-contained. External content, iframes, script and
// Office HTML imports are disabled by the sandbox policy and renderer options.
async function rasterize(section, width, height, top) {
  const node = document.createElement('div');
  node.className = 'docx-wrapper';
  node.style.cssText = 'display:block;padding:0;background:white';
  node.append(...[...styles.children].map(s=>s.cloneNode(true)), section.cloneNode(true));
  const body = new XMLSerializer().serializeToString(node);
  const scale = edge / Math.max(width, height);
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 ${top} ${width} ${height}"><foreignObject width="${width}" height="${Math.ceil(section.getBoundingClientRect().height)}">${body}</foreignObject></svg>`;
  const image = new Image();
  image.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
  await image.decode();
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#fff';
  ctx.fillRect(0,0,canvas.width,canvas.height);
  ctx.drawImage(image,0,0,canvas.width,canvas.height);
  return canvas.toDataURL('image/png');
}

// Keep whole paragraphs and tables together when a section has no saved
// breaks. Measure before moving blocks to avoid a reflow for each paragraph.
function splitSection(section, pageHeight) {
  const articles = section.querySelectorAll(':scope > article');
  if (articles.length !== 1 || section.offsetHeight <= pageHeight + 1) return [section];
  const article = articles[0];
  const usable = article.getBoundingClientRect().height - (section.getBoundingClientRect().height - pageHeight);
  if (usable < 80) return [section];
  const groups = [];
  let start;
  for (const block of article.children) {
    const {top,bottom} = block.getBoundingClientRect();
    if (!groups.length || bottom - start > usable - 40) {
      start = top;
      groups.push([]);
      if (groups.length > 1000) throw new Error('Too many DOCX preview pages');
    }
    groups.at(-1).push(block);
  }
  if (groups.length < 2) return [section];
  article.replaceChildren();
  const template = section.cloneNode(true);
  let previous = section;
  return groups.map((blocks,i)=>{
    const page = i ? template.cloneNode(true) : section;
    if (i) previous.after(page);
    page.querySelector(':scope > article').append(...blocks);
    previous = page;
    return page;
  });
}

function selectPages(pages,total) {
  if (!total) throw new Error('Office file contains no renderable pages');
  const selected = pages ?? Array.from({length:Math.min(total,5)},(_,i)=>i+1);
  if (selected.some(n=>!Number.isInteger(n) || n<1 || n>total))
    throw new Error(`Page out of range: ${total} preview pages`);
  return selected;
}

async function renderSlides(parts,pages) {
  const deck = new pptxBrowser.default();
  try {
    await deck.load(parts);
    const {cx,cy} = deck.slideSize;
    if (!(cx>0 && cy>0 && cx/cy>=0.1 && cx/cy<=10)) throw new Error('Unsupported slide dimensions');
    const selected = selectPages(pages,deck.slideCount);
    const canvas = document.createElement('canvas');
    const images = [];
    for (const number of selected) {
      await deck.renderSlide(number-1,canvas,Math.round(edge*Math.min(1,cx/cy)));
      images.push(canvas.toDataURL('image/png'));
    }
    return {images,selected,total:deck.slideCount};
  } finally {
    deck.destroy();
  }
}

async function renderDocx(parts, pages) {
  await docx.renderAsync(parts, content, styles, {
    breakPages:true, ignoreLastRenderedPageBreak:false, useBase64URL:true,
    renderAltChunks:false, renderComments:false, ignoreFonts:true
  });
  const images = await Promise.allSettled([...content.querySelectorAll('img')].map(img=>img.decode()));
  await document.fonts.ready;
  const previews = [];
  for (const section of content.querySelectorAll('.docx-wrapper > section.docx')) {
    const {width,height} = section.getBoundingClientRect();
    const pageHeight = parseFloat(getComputedStyle(section).minHeight) || width * 1.414;
    if (width < 80 || width > 5000 || height < 1 || pageHeight < 80 || pageHeight > 5000)
      throw new Error('Unsupported DOCX page dimensions');
    for (const page of splitSection(section,pageHeight)) {
      // Overlap oversized blocks so a line crossing a tile edge stays legible.
      const tile = page.offsetHeight <= pageHeight + 64 ? Math.max(pageHeight,page.offsetHeight) : pageHeight;
      const stride = tile - 32;
      const count = 1 + Math.max(0,Math.ceil((page.offsetHeight - tile) / stride));
      if (previews.length + count > 1000) throw new Error('Too many DOCX preview pages');
      for (let i=0; i<count; i++) previews.push({section:page,width,height:tile,top:i*stride});
    }
  }
  const selected = selectPages(pages,previews.length);
  const result = [];
  for (const number of selected) {
    const page = previews[number-1];
    result.push(await rasterize(page.section,page.width,page.height,page.top));
  }
  return {images:result, selected, total:previews.length, missingImages:images.filter(x=>x.status==='rejected').length};
}

window.addEventListener('message', async event => {
  if (event.source !== parent || !event.ports[0]) return;
  const port = event.ports[0];
  const render = event.data.format === 'pptx' ? renderSlides : renderDocx;
  try { port.postMessage(await render(event.data.parts,event.data.pages)); }
  catch (error) { port.postMessage({error:error.message}); }
  finally { port.close(); }
}, {once:true});
