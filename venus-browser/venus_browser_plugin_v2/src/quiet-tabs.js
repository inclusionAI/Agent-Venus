const BINDING = '__venusOpenBackgroundTab';
const STATE = '__venusQuietTabs';

// Runs in each task document's main world. A background tab cannot provide the
// synchronous WindowProxy returned by window.open; return null (popup blocked).
function installQuietTabs(binding, key) {
  if (window[key]) return;
  const originalOpen = window.open;
  const originalFocus = window.focus;
  const originalSubmit = HTMLFormElement.prototype.submit;
  const needsTab = target => {
    const name = (target || '_blank').toLowerCase();
    if (['_self', '_parent', '_top'].includes(name)) return false;
    return name === '_blank' || !window.frames[target];
  };
  const openBackground = url => {
    const resolved = new URL(url || 'about:blank', document.baseURI);
    if (!['http:', 'https:'].includes(resolved.protocol) && resolved.href !== 'about:blank') {
      console.warn('Venus quiet mode only opens HTTP(S) background tabs.');
      return;
    }
    window[binding](resolved.href);
  };
  function quietOpen(url, target, features) {
    if (!needsTab(target)) {
      const name = target.toLowerCase();
      const frame = name === '_self' ? window : name === '_parent' ? window.parent
        : name === '_top' ? window.top : window.frames[target];
      if (url) frame.location.href = new URL(url, document.baseURI).href;
      return frame;
    }
    openBackground(url);
    return null;
  }
  function quietFocus() {}
  const click = event => {
    if (event.defaultPrevented || (event.button !== 0 && event.button !== 1)) return;
    const link = event.composedPath().find(node => node?.matches?.('a[href],area[href]'));
    if (!link || link.hasAttribute('download')) return;
    const target = link.target || document.querySelector('base[target]')?.target || '_self';
    if (!needsTab(target) && !event.ctrlKey && !event.metaKey && !event.shiftKey && event.button !== 1) return;
    event.preventDefault();
    openBackground(link.href);
  };
  // Native form submissions can carry POST bodies/files. Keep those intact in
  // the current task tab rather than replaying credentials via the extension.
  const submitHere = (form, submitter, action) => {
    const target = submitter?.hasAttribute('formtarget') ? submitter.formTarget
      : form.target || document.querySelector('base[target]')?.target || '_self';
    if (!needsTab(target)) return action?.();
    const node = submitter?.hasAttribute('formtarget') ? submitter : form;
    const attribute = node === form ? 'target' : 'formtarget';
    const previous = node.getAttribute(attribute);
    node.setAttribute(attribute, '_self');
    try { return action?.(); }
    finally { setTimeout(() => previous === null ? node.removeAttribute(attribute) : node.setAttribute(attribute, previous), 0); }
  };
  const submit = event => { if (!event.defaultPrevented) submitHere(event.target, event.submitter); };
  function quietSubmit() { return submitHere(this, null, () => originalSubmit.call(this)); }
  window.open = quietOpen;
  window.focus = quietFocus;
  HTMLFormElement.prototype.submit = quietSubmit;
  window.addEventListener('click', click);
  window.addEventListener('auxclick', click);
  window.addEventListener('submit', submit);
  window[key] = () => {
    window.removeEventListener('click', click);
    window.removeEventListener('auxclick', click);
    window.removeEventListener('submit', submit);
    if (window.open === quietOpen) window.open = originalOpen;
    if (window.focus === quietFocus) window.focus = originalFocus;
    if (HTMLFormElement.prototype.submit === quietSubmit) HTMLFormElement.prototype.submit = originalSubmit;
    delete window[key];
  };
}

export const QUIET_TABS_SCRIPT = `(${installQuietTabs})(${JSON.stringify(BINDING)},${JSON.stringify(STATE)})`;
export const QUIET_TABS_CLEANUP = `window[${JSON.stringify(STATE)}]?.()`;

export class QuietTabs {
  constructor(open) {
    this.open = open;
    this.sessions = new Map();
    this.pending = new Set();
  }

  key(source) { return `${source.tabId}:${source.sessionId || ''}`; }

  async install(source) {
    const key = this.key(source);
    if (this.sessions.has(key)) return this.sessions.get(key).ready;
    const state = {source, contexts: new Set(), script: null, openings: []};
    this.sessions.set(key, state);
    const send = (method, params) => chrome.debugger.sendCommand(source, method, params);
    state.ready = (async () => {
      await send('Runtime.enable');
      await send('Runtime.addBinding', {name: BINDING});
      await send('Page.enable');
      const result = await send('Page.addScriptToEvaluateOnNewDocument', {source: QUIET_TABS_SCRIPT, runImmediately: true});
      state.script = result.identifier;
    })();
    return state.ready;
  }

  event(source, method, params) {
    const state = this.sessions.get(this.key(source));
    if (state) {
      if (method === 'Runtime.executionContextCreated' && params.context.auxData?.isDefault) state.contexts.add(params.context.id);
      if (method === 'Runtime.executionContextDestroyed') state.contexts.delete(params.executionContextId);
      if (method === 'Runtime.executionContextsCleared') state.contexts.clear();
    }
    if (method !== 'Runtime.bindingCalled' || params.name !== BINDING) return false;
    if (!state || state.stopping || !state.contexts.has(params.executionContextId)) return true;
    const url = params.payload;
    if (url !== 'about:blank' && !/^https?:\/\//i.test(url)) return true;
    const now = Date.now();
    state.openings = state.openings.filter(time => now - time < 1000);
    if (state.openings.length >= 10) return true;
    state.openings.push(now);
    const request = this.open(source.tabId, url);
    this.pending.add(request);
    request.finally(() => this.pending.delete(request)).catch(() => {});
    return true;
  }

  forget(tabId, sessionId) {
    for (const [key, state] of this.sessions) {
      if (state.source.tabId === tabId && (!sessionId || state.source.sessionId === sessionId)) this.sessions.delete(key);
    }
  }

  async restoreDetached(tabId) {
    this.forget(tabId);
    // Cancelling Chrome's debugger banner drops CDP before normal cleanup can
    // run. Restore existing documents through the already-granted scripting API.
    await chrome.scripting?.executeScript({
      target: {tabId, allFrames: true}, world: 'MAIN',
      func: key => { window[key]?.(); }, args: [STATE],
    }).catch(() => {});
  }

  async stop() {
    await Promise.allSettled([...this.pending]);
    const states = [...this.sessions.values()];
    for (const state of states) state.stopping = true;
    await Promise.allSettled(states.map(async state => {
      await state.ready.catch(() => {});
      const send = (method, params) => chrome.debugger.sendCommand(state.source, method, params);
      if (state.script) await send('Page.removeScriptToEvaluateOnNewDocument', {identifier: state.script}).catch(() => {});
      await Promise.allSettled([...state.contexts].map(contextId => send('Runtime.evaluate', {expression: QUIET_TABS_CLEANUP, contextId})));
      await send('Runtime.removeBinding', {name: BINDING}).catch(() => {});
    }));
    this.sessions.clear();
  }
}
