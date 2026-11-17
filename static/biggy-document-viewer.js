/* Shared in-GUI document windows. Modules may opt out with data-document-external. */
(() => {
  'use strict';
  // Allow a cache-busted import to replace a stale viewer that lacks presentation
  // support. Skip only when an already-capable viewer is installed.
  if (window.BiggyDocumentViewer && window.BiggyDocumentViewer.supportsNativePdfLink && window.BiggyDocumentViewer.supportsPresentation && window.BiggyDocumentViewer.supportsUglysReference && window.BiggyDocumentViewer.supportsInlineRagPdf) return;
  const viewers = new Set();
  let layer = 100000;
  const oldRoot = '/api/extensions/smedley-engineering/sidecar/';
  function documentURL(value) {
    let url;
    try { url = new URL(value, location.href); } catch (_) { return null; }
    if (url.origin !== location.origin) return null;
    if (url.pathname.startsWith(oldRoot)) url.pathname = '/api/biggy/rag/' + url.pathname.slice(oldRoot.length);
    const path = url.pathname;
    const evidenceOk = /^\/(?:biggy-workspace\/)?api\/v1\/evidence\/ev_[A-Za-z0-9]+\/(?:original(?:\.(?:png|jpe?g|webp))?|analysis(?:\.txt)?)$/.test(path);
    const presentationOk = /^\/api\/presentation\/file\/prv_[A-Za-z0-9_-]+$/.test(path);
    if (path !== '/api/biggy/uglys/lookup' && !evidenceOk && !presentationOk &&
        !/^\/api\/biggy\/rag\/(doc|preview)\//.test(path) &&
        !/^\/api\/biggy\/rag-file(?:-path\/|$)/.test(path) &&
        !path.startsWith('/api/jarvis-ii/rag-document/') &&
        !/\.(pdf|txt|docx?|rtf|xlsx?|pptx?|png|jpe?g|webp|gif|mp4|webm)(?:$)/i.test(path)) return null;
    return url.href;
  }
  if (!document.getElementById('biggy-document-viewer-style')) {
    const style = document.createElement('style');
    style.id = 'biggy-document-viewer-style';
    style.textContent = `
.biggy-document-window{position:fixed;display:flex;flex-direction:column;box-sizing:border-box;min-width:0;min-height:0;background:#182a39;color:#edf5fb;border:1px solid #62899f;border-radius:9px;box-shadow:0 12px 45px #0009;overflow:hidden;font:14px system-ui}
.biggy-document-header{display:flex;align-items:center;gap:12px;padding:8px 12px;min-height:36px;cursor:move;touch-action:none;background:#142230;flex-shrink:0}
.biggy-document-title{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin:0;font:600 14px system-ui}
.biggy-document-close{color:#fff;background:#29485b;border:1px solid #7196aa;border-radius:4px;min-height:32px;padding:4px 12px;cursor:pointer}
.biggy-document-frame{flex:1;width:100%;min-height:0;border:0;background:white}
.biggy-document-text{display:flex;flex:1;min-height:0;flex-direction:column;background:#fff;color:#182230;overflow:hidden}.biggy-document-status{padding:10px 16px;flex-shrink:0}.biggy-document-original{margin:0;padding:16px;flex:1;min-height:0;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;font:14px ui-monospace,monospace}
.biggy-document-resize{position:absolute;bottom:0;right:0;width:24px;height:24px;background:#29485b;color:white;border:0;border-top-left-radius:5px;cursor:nwse-resize;touch-action:none;font-size:18px}
`;
    document.head.append(style);
  }
  const TEXT_MAX_BYTES = 1024 * 1024;
  async function readOriginalText(url, signal) {
    const response = await fetch(url, {
      credentials: 'same-origin', referrerPolicy: 'same-origin',
      redirect: 'error', cache: 'no-store', signal,
    });
    if (!response.ok) {
      await response.body?.cancel();
      throw new Error(`Original unavailable (HTTP ${response.status}).`);
    }
    const type = (response.headers.get('Content-Type') || '').split(';')[0].trim().toLowerCase();
    if (!['text/plain', 'text/markdown', 'text/csv', 'application/json', 'application/yaml', 'text/yaml'].includes(type)) {
      await response.body?.cancel();
      throw new Error('Original did not return a supported text document.');
    }
    const lengthHeader = response.headers.get('Content-Length');
    const expectedLength = lengthHeader == null ? null : Number(lengthHeader);
    if (expectedLength != null && (!Number.isSafeInteger(expectedLength) || expectedLength < 0 || expectedLength > TEXT_MAX_BYTES)) {
      await response.body?.cancel();
      throw new Error('Original is too large to display here (maximum 1 MiB).');
    }
    if (!response.body?.getReader) throw new Error('Original text could not be read by this browser.');
    const reader = response.body.getReader();
    const decoder = new TextDecoder('utf-8', { fatal: true });
    let size = 0, text = '';
    try {
      while (true) {
        const chunk = await reader.read();
        if (chunk.done) break;
        size += chunk.value.byteLength;
        if (size > TEXT_MAX_BYTES) throw new Error('Original is too large to display here (maximum 1 MiB).');
        text += decoder.decode(chunk.value, { stream: true });
      }
      text += decoder.decode();
      if (expectedLength != null && expectedLength !== size) throw new Error('Original transfer was incomplete.');
      return text;
    } catch (error) {
      await reader.cancel().catch(() => {});
      throw error;
    } finally { reader.releaseLock(); }
  }

  function inlineRagPdfURL(value) {
    let target;try{target=new URL(value,location.href);}catch{return null;}
    if(target.origin!==location.origin||!/^#page=[1-9][0-9]*$/.test(target.hash)
      ||!Number.isSafeInteger(Number(target.hash.slice(6))))return null;
    let source;
    try{
      if(target.pathname.startsWith('/api/biggy/rag/preview/'))source=decodeURIComponent(target.pathname.slice('/api/biggy/rag/preview/'.length));
      else if(target.pathname.startsWith('/api/biggy/rag-file-path/'))source=decodeURIComponent(target.pathname.slice('/api/biggy/rag-file-path/'.length));
      else if(target.pathname==='/api/biggy/rag-file'&&target.searchParams.getAll('path').length===1)source=target.searchParams.get('path');
      else return null;
    }catch{return null;}
    if(!source||source.length>2048||!source.toLowerCase().endsWith('.pdf')||/[\\\x00-\x1f\x7f:%?#]/.test(source)
      ||source.split('/').some(p=>!p||p==='.'||p==='..'))return null;
    target.pathname='/api/biggy/rag-file-path/'+source.split('/').map(encodeURIComponent).join('/');
    target.search='';return target.href;
  }
  function open(value, title, opener) {
    const url = documentURL(value);
    if (!url) return false;
    // Workspace iframes share the shell's viewer rather than clipping a popup
    // to their own calendar frame. A standalone embed gets the same component.
    try {
      if (parent !== window && parent.location.origin === location.origin && parent.BiggyDocumentViewer) {
        return parent.BiggyDocumentViewer.open(url, title, opener);
      }
    } catch (_) { /* An unrelated parent cannot receive document access. */ }
    const panel = document.createElement('section');
    panel.className = 'biggy-document-window';
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-label', 'Document viewer');
    panel.setAttribute('data-testid', 'biggy-document-viewer');
    panel.setAttribute('data-build', 'biggy-document-text-20261003-v1');
    const header = document.createElement('div'); header.className = 'biggy-document-header';
    header.tabIndex = 0; header.setAttribute('aria-label', 'Move document window');
    const heading = document.createElement('h2'); heading.className = 'biggy-document-title';
    try { heading.textContent = title || decodeURIComponent(new URL(url).pathname.split('/').pop()); }
    catch (_) { heading.textContent = title || 'Document'; }
    const close = document.createElement('button'); close.type = 'button'; close.className = 'biggy-document-close'; close.textContent = 'Close document';
    const frame = document.createElement('iframe'); frame.className = 'biggy-document-frame'; frame.title = heading.textContent; frame.referrerPolicy = 'same-origin';
    if(new URL(url).pathname.includes('/preview/')) frame.setAttribute('sandbox','allow-same-origin');
    const isPresentationVideo = /^\/api\/presentation\/file\//.test(new URL(url).pathname);
    let media = frame;
    if (isPresentationVideo) {
      media = document.createElement('video');
      media.className = 'biggy-document-frame';
      media.controls = true;
      media.playsInline = true;
      media.setAttribute('data-testid', 'biggy-presentation-video');
    }
    const originalURL = new URL(url);
    const originalPath = originalURL.pathname === '/api/biggy/rag-file'
      ? (originalURL.searchParams.get('path') || '') : originalURL.pathname;
    const isTextDocument = /\.(md|markdown|txt|csv|json|ya?ml)$/i.test(originalPath);
    const isPdfDocument = /\.pdf$/i.test(originalPath);
    // Only authenticated, library-confined RAG PDF routes use native inline PDF.
    // Other document formats and non-RAG PDFs retain their existing behavior.
    const inlinePdfURL = isPdfDocument ? inlineRagPdfURL(url) : null;
    const inlineRagPdf = !!inlinePdfURL;
    if (inlineRagPdf) {
      const page = new URL(inlinePdfURL).hash.slice(6);
        // Only this ledger-confined application/pdf endpoint is unsandboxed.
        frame.removeAttribute('sandbox');
        frame.setAttribute('data-testid', 'biggy-rag-pdf-frame');
        frame.dataset.physicalPage = page;
        frame.title = heading.textContent + ' · native PDF page ' + page;
    }
    const textAbort = isTextDocument ? new AbortController() : null;
    let textStatus = null, textBody = null, closed = false;
    const textTimer = isTextDocument ? setTimeout(() => textAbort.abort(), 30000) : null;
    if (isTextDocument) {
      media = document.createElement('section'); media.className = 'biggy-document-text';
      textStatus = document.createElement('div'); textStatus.className = 'biggy-document-status';
      textStatus.setAttribute('role', 'status'); textStatus.textContent = 'Loading original document…';
      textBody = document.createElement('pre'); textBody.className = 'biggy-document-original'; textBody.hidden = true;
      media.append(textStatus, textBody);
    } else if (isPdfDocument && !inlineRagPdf) {
      // Native PDF plugins cannot run inside a sandboxed iframe. Keep the
      // sandbox and global CSP intact; use a normal authenticated owner gesture.
      media = document.createElement('section'); media.className = 'biggy-document-text';
      const notice = document.createElement('p'); notice.className = 'biggy-document-status';
      notice.textContent = 'Open the original PDF in a separate tab.';
      const link = document.createElement('a'); link.className = 'biggy-document-status';
      link.textContent = 'Open original PDF'; link.href = url; link.target = '_blank';
      link.rel = 'noopener'; link.referrerPolicy = 'same-origin';
      link.setAttribute('data-document-external', '');
      media.append(notice, link);
    }
    const resize = document.createElement('button'); resize.type = 'button'; resize.className = 'biggy-document-resize'; resize.textContent = '↘'; resize.setAttribute('aria-label','Resize document window');
    header.append(heading,close); panel.append(header,media,resize);
    const viewport = () => ({w:window.innerWidth,h:window.innerHeight});
    let box = {x:40+viewers.size*24,y:40+viewers.size*24,w:Math.min(1000,innerWidth-80),h:Math.min(760,innerHeight-80)};
    if (inlineRagPdf) { box.x = (innerWidth-box.w)/2; box.y = (innerHeight-box.h)/2; }
    let drag = null;
    function layout() {
      const v=viewport(); box.w=Math.min(v.w,Math.max(Math.min(300,v.w),box.w)); box.h=Math.min(v.h,Math.max(Math.min(200,v.h),box.h));
      box.x=Math.max(0,Math.min(v.w-box.w,box.x)); box.y=Math.max(0,Math.min(v.h-box.h,box.y));
      Object.assign(panel.style,{left:box.x+'px',top:box.y+'px',width:box.w+'px',height:box.h+'px'});
    }
    function raise(){panel.style.zIndex=String(++layer);}
    function finish(){drag=null;media.style.pointerEvents='';}
    function start(event,mode){
      if(event.button!==0 || event.target.closest('.biggy-document-close'))return;
      raise();drag={mode,x:event.clientX,y:event.clientY,box:{...box},id:event.pointerId};
      event.currentTarget.setPointerCapture(event.pointerId);media.style.pointerEvents='none';event.preventDefault();
    }
    function move(event){if(!drag||drag.id!==event.pointerId)return; const dx=event.clientX-drag.x,dy=event.clientY-drag.y;
      box={...drag.box}; if(drag.mode==='move'){box.x+=dx;box.y+=dy;}else{box.w+=dx;box.h+=dy;}layout();}
    for(const [handle,mode] of [[header,'move'],[resize,'resize']]){
      handle.addEventListener('pointerdown',e=>start(e,mode));handle.addEventListener('pointermove',move);
      handle.addEventListener('pointerup',finish);handle.addEventListener('pointercancel',finish);handle.addEventListener('lostpointercapture',finish);
      handle.addEventListener('keydown',e=>{const delta={ArrowLeft:[-20,0],ArrowRight:[20,0],ArrowUp:[0,-20],ArrowDown:[0,20]}[e.key];if(!delta)return;
        e.preventDefault();if(mode==='move'){box.x+=delta[0];box.y+=delta[1];}else{box.w+=delta[0];box.h+=delta[1];}layout();});
    }
    function remove(){
      closed = true; clearTimeout(textTimer); textAbort?.abort();
      finish();window.removeEventListener('resize',layout);viewers.delete(panel);
      if (media.tagName === 'VIDEO') { try { media.pause(); media.removeAttribute('src'); media.load(); } catch (_) {} }
      else { media.src = 'about:blank'; }
      panel.remove();try{opener?.focus({preventScroll:true});}catch(_){}
    }
    close.addEventListener('click',remove);panel.addEventListener('keydown',e=>{if(e.key==='Escape'){e.stopPropagation();remove();}});
    panel.addEventListener('pointerdown',raise);window.addEventListener('resize',layout);
    (document.fullscreenElement||document.body).append(panel);viewers.add(panel);raise();layout();
    if (isTextDocument) {
      readOriginalText(url, textAbort.signal).then(text => {
        if (closed) return;
        textStatus.textContent = text ? 'Original document loaded.' : 'Original document is empty.';
        textBody.textContent = text; textBody.hidden = !text;
        media.setAttribute('data-state', 'ready');
      }).catch(error => {
        if (closed) return;
        textStatus.textContent = textAbort.signal.aborted
          ? 'Could not open original: request timed out.' : `Could not open original: ${error.message}`;
        textStatus.setAttribute('role', 'alert'); media.setAttribute('data-state', 'error');
      }).finally(() => clearTimeout(textTimer));
    } else if (inlineRagPdf) { media.src = inlinePdfURL; }
    else if (!isPdfDocument) { media.src = url; }
    close.focus({preventScroll:true});
    return true;
  }
  window.BiggyDocumentViewer = { open, supportsNativePdfLink: true, supportsInlineRagPdf: true, supportsUglysReference: true, supportsPresentation: true, supportsTextDocuments: true, build: 'biggy-document-inline-rag-pdf-v1' };
  const watched = new WeakSet();
  function watch(doc) {
    if(watched.has(doc))return; watched.add(doc);
    doc.addEventListener('click', event => {
      const link=event.target.closest?.('a[href]');
      if(!link||link.hasAttribute('download')||link.hasAttribute('data-document-external'))return;
      if(open(link.href,link.dataset.documentTitle||'',link)){event.preventDefault();event.stopImmediatePropagation();}
    }, true);
    function watchFrame(frame){
      if(frame.classList.contains('biggy-document-frame'))return;
      try{if(frame.contentDocument)watch(frame.contentDocument);}catch(_){/* Cross-origin modules retain their explicit behavior. */}
    }
    doc.addEventListener('load',event=>{if(event.target.tagName==='IFRAME')watchFrame(event.target);},true);
    doc.querySelectorAll('iframe').forEach(watchFrame);
  }
  watch(document);
})();
