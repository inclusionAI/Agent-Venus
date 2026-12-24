import { QuietTabs } from './quiet-tabs.js';

// A browser-level CDP transport over chrome.debugger. Only task-owned tabs are
// exposed. Native child sessions (OOPIFs/workers) retain their real session IDs.
export class ExtensionCDP {
  constructor({ emit, onTab = async () => {}, backend = null }) {
    this.backend = backend;
    this.dialogs = new Map(); this.dialogSequence = 0;
    this.aliases = new Map(); this.aliasSequence = 0; this.browserSessions = new Set();
    this.attaching = new Map();
    this.earlyEvents = new Map();
    this.childEvents = new Map();
    this.forwardedChildren = new Set();
    this.emit = emit;
    this.onTab = onTab;
    this.tabs = new Map();
    this.children = new Map();
    this.announced = new Set();
    this.autoAttach = false;
    this.active = false;
    this.quietTabs = new QuietTabs(async (tabId, url) => {
      try {
        const parent = await chrome.tabs.get(tabId);
        if (!this.active || !this.tabs.has(tabId)) return;
        const tab = await chrome.tabs.create({url, windowId: parent.windowId, openerTabId: tabId, active: false});
        if (this.active) await this.attach(tab.id);
      } catch (error) {
        this.emit({method: 'Venus.bridgeError', params: {message: `Could not open background tab: ${error.message}`}});
      }
    });
    this.onEvent = (source, method, params) => this.forwardEvent(source, method, params).catch((error) => {
      this.emit({ method: 'Venus.bridgeError', params: { message: error.message } });
    });
    this.onDetach = (source, reason) => this.detached(source, reason);
    this.onCreated = (tab) => {
      if (!this.backend && this.active && this.tabs.has(tab.openerTabId)) {
        this.attach(tab.id).catch((error) => this.emit({ method: "Venus.bridgeError", params: { message: error.message } }));
      }
    };
    chrome.debugger.onEvent.addListener(this.onEvent);
    chrome.debugger.onDetach.addListener(this.onDetach);
    chrome.tabs.onCreated.addListener(this.onCreated);

  }

  async start(tabId) {
    await this.stop();
    this.active = true;
    try { return await this.attach(tabId); }
    catch (error) { await this.stop(); throw error; }
  }

  async attach(tabId) {
    if (!this.active) throw new Error('Browser session is stopped');
    if (this.tabs.has(tabId)) return this.tabs.get(tabId).info;
    if (this.attaching.has(tabId)) return this.attaching.get(tabId);
    this.earlyEvents.set(tabId, []);
    const request = this.attachNew(tabId);
    this.attaching.set(tabId, request);
    try { return await request; }
    finally { this.attaching.delete(tabId); this.earlyEvents.delete(tabId); }
  }

  async attachNew(tabId) {
    if (this.backend) await this.backend.attach(tabId);
    else await chrome.debugger.attach({ tabId }, "1.3");
    try {
      const { targetInfo } = await chrome.debugger.sendCommand({ tabId }, "Target.getTargetInfo");
      if (!this.active) throw new Error('Browser session is stopped');
      // Keep background rendering/actionability available without focusing the OS
      // window. Playwright uses the same emulation for its Chromium pages.
      await chrome.debugger.sendCommand({tabId}, 'Emulation.setFocusEmulationEnabled', {enabled:true});
      const info = { ...targetInfo, type: "page", attached: true, browserContextId: "venus-default-context" };
      const entry = { tabId, info, sessionId: `venus-tab-${tabId}` };
      this.tabs.set(tabId, entry);
      await this.quietTabs.install({tabId});
      if (!this.active) throw new Error('Browser session is stopped');
      if (this.autoAttach) this.announce(entry);
      for (const args of this.earlyEvents.get(tabId) || []) await this.forwardEvent(...args);
      await this.onTab(tabId);
      return info;
    } catch (error) {
      await this.quietTabs.restoreDetached(tabId);
      if (this.backend) await this.backend.detach(tabId).catch(() => {});
      else await chrome.debugger.detach({ tabId }).catch(() => {});
      this.tabs.delete(tabId);
      throw error;
    }
  }

  announce(entry) {
    if (this.announced.has(entry.sessionId)) return;
    this.announced.add(entry.sessionId);
    this.emit({ method: "Target.attachedToTarget", params: {
      sessionId: entry.sessionId, targetInfo: entry.info, waitingForDebugger: false,
    } });
  }

  source(sessionId) {
    if(this.aliases.has(sessionId))return {tabId:this.aliases.get(sessionId)};
    for (const entry of this.tabs.values()) {
      if (entry.sessionId === sessionId) return { tabId: entry.tabId };
    }
    const child = this.children.get(sessionId);
    if (child) return { tabId: child.tabId, sessionId };
    throw new Error(`Unknown or released CDP session: ${sessionId}`);
  }

  target(targetId) {
    const entry = [...this.tabs.values()].find((item) => item.info.targetId === targetId);
    if (!entry) throw new Error("Target is not owned by this task");
    return entry;
  }

  async command(message) {
    const { method, params = {}, sessionId } = message;
    if (!this.active) throw new Error("Browser session is stopped");
    if(method==='Page.handleJavaScriptDialog')throw new Error('Use handle_dialog with the observed dialog ID; automatic Playwright dismissal is disabled');
    const source=sessionId && !this.browserSessions.has(sessionId) ? this.source(sessionId) : null;
    // Activate the tab within its existing window, never the OS window. Native
    // CDP activation can move the user to Chrome's macOS Space; tabs.update's
    // active flag explicitly leaves window focus unchanged.
    if(method==='Page.bringToFront') {
      if(!source)throw new Error('Page selection requires an owned page session');
      await chrome.tabs.update(source.tabId, {active:true});
      await this.onTab(source.tabId);
      return {};
    }
    if(method==='Target.activateTarget') {
      const tabId = this.target(params.targetId).tabId;
      await chrome.tabs.update(tabId, {active:true});
      await this.onTab(tabId);
      return {};
    }
    if (source && !method.startsWith("Browser.") && method!=='Target.createTarget') {
      if(this.downloadCaptureActive?.() && ['Fetch.enable','Fetch.disable'].includes(method)) {
        const patterns=method==='Fetch.enable'?(params.patterns||[{urlPattern:'*',requestStage:'Request'}]):[];
        return chrome.debugger.sendCommand(source,'Fetch.enable',{...(method==='Fetch.enable'?params:{}),patterns:[...patterns,{urlPattern:'*',requestStage:'Response'}]});
      }
      // CRX owns auto-attachment and debugger lifecycle; never override its filters.
      if (this.backend && method === 'Target.setAutoAttach') return {};
      if (method === 'Target.setAutoAttach' && this.aliases.has(sessionId)) return {};
      if (method === 'Target.setAutoAttach') {
        const result=await chrome.debugger.sendCommand(source,method,params);
        for(const args of this.childEvents.values())if(args[0].tabId===source.tabId&&(args[0].sessionId||null)===(source.sessionId||null))await this.forwardEvent(...args);
        return result;
      }
      // Hide our UI during screenshots; it is not part of the task page.
      if (method === "Page.captureScreenshot") {
        await chrome.tabs.sendMessage(source.tabId, { type: "venus_page_assistant_capture_visibility", visible: false }).catch(() => {});
        try { return await chrome.debugger.sendCommand(source, method, params); }
        finally { await chrome.tabs.sendMessage(source.tabId, { type: "venus_page_assistant_capture_visibility", visible: true }).catch(() => {}); }
      }
      return chrome.debugger.sendCommand(source, method, params);
    }
    switch (method) {
      case "Browser.getVersion": {
        const first = this.tabs.values().next().value;
        return chrome.debugger.sendCommand({ tabId: first.tabId }, method, params).catch(() => ({
          protocolVersion: "1.3", product: `Chrome/${navigator.userAgent.match(/Chrome\/([\d.]+)/)?.[1] || "140.0.0.0"}`,
          revision: "", userAgent: navigator.userAgent, jsVersion: "",
        }));
      }
      case "Target.setAutoAttach":
        this.autoAttach = Boolean(params.autoAttach);
        if (this.autoAttach) for (const entry of this.tabs.values()) this.announce(entry);
        return {};
      case 'Target.attachToBrowserTarget': {const id=`venus-browser-${++this.aliasSequence}`;this.browserSessions.add(id);return {sessionId:id};}
      case "Target.setDiscoverTargets": return {};
      case "Browser.setDownloadBehavior": return {}; // Downloads are owned by WorkspaceDownloads.
      case "Target.getBrowserContexts": return { browserContextIds: [] };
      case "Target.getTargets": {
        const targetInfos=[];
        for(const entry of this.tabs.values()) {
          const tab=await chrome.tabs.get(entry.tabId);
          entry.info={...entry.info,title:tab.title||entry.info.title,url:tab.url||entry.info.url};
          targetInfos.push(entry.info);
        }
        return {targetInfos};
      }
      case "Target.getTargetInfo": return { targetInfo: params.targetId ? this.target(params.targetId).info : { targetId: "venus-browser", type: "browser", title: "Venus", url: "", attached: true } };
      case "Target.attachToTarget": {
        const entry = this.target(params.targetId);
        if(params.flatten && this.announced.has(entry.sessionId)) {
          const alias=`venus-extra-${++this.aliasSequence}`;this.aliases.set(alias,entry.tabId);
          this.emit({...(sessionId?{sessionId}:{}),method:'Target.attachedToTarget',params:{sessionId:alias,targetInfo:entry.info,waitingForDebugger:false}});
          return {sessionId:alias};
        }
        this.announce(entry);
        // The executor is created after initial CRX attachment; replay OOPIF roots.
        for (const args of this.childEvents.values()) if (args[0].tabId === entry.tabId) await this.forwardEvent(...args);
        return { sessionId: entry.sessionId };
      }
      case "Target.createTarget": {
        if (params.browserContextId) throw new Error("Creating browser contexts is not supported");
        const url = params.url || "about:blank";
        if (url !== "about:blank" && !/^https?:\/\//i.test(url)) throw new Error("Only HTTP(S) task tabs can be opened");
        const first = this.tabs.values().next().value;
        const parent = await chrome.tabs.get(first.tabId);
        const tab = await chrome.tabs.create({ url, windowId: parent.windowId, active: false });
        const info = await this.attach(tab.id);
        return { targetId: info.targetId };
      }
      case "Target.closeTarget": {
        const entry = this.target(params.targetId);
        if (this.tabs.size <= 1) throw new Error("Cannot close the last task tab");
        await chrome.tabs.remove(entry.tabId);
        return { success: true };
      }
      case "Target.detachFromTarget":
        if(this.aliases.delete(params.sessionId))this.emit({...(sessionId?{sessionId}:{}),method:'Target.detachedFromTarget',params:{sessionId:params.sessionId}});
        return {}; // The task owns primary debugger attachments.
      case "Browser.getWindowForTarget": {
        const entry = params.targetId ? this.target(params.targetId) : this.tabs.get(this.source(sessionId).tabId);
        const tab = await chrome.tabs.get(entry.tabId);
        const window = await chrome.windows.get(tab.windowId);
        return { windowId: window.id, bounds: { left: window.left, top: window.top, width: window.width, height: window.height, windowState: window.state } };
      }
      default: throw new Error(`Unsupported browser-level CDP command: ${method}`);
    }
  }

  async forwardEvent(source, method, params) {
    const entry = this.tabs.get(source.tabId);
    if (!entry) {
      this.earlyEvents.get(source.tabId)?.push([source, method, params]);
      return;
    }
    const sessionId = source.sessionId || entry.sessionId;
    if (this.quietTabs.event(source, method, params)) return;
    if(method==='Page.javascriptDialogOpening')this.dialogs.set(source.tabId,{id:`d${++this.dialogSequence}`,type:params.type,message:params.message,default_value:params.defaultPrompt||'',page_url:params.url,sessionId,tabId:source.tabId});
    if(method==='Page.javascriptDialogClosed')this.dialogs.delete(source.tabId);
    if (method === "Target.attachedToTarget") {
      this.childEvents.set(params.sessionId, [source, method, params]);
      if(this.forwardedChildren.has(params.sessionId))return;
      this.forwardedChildren.add(params.sessionId);
      this.children.set(params.sessionId, { tabId: source.tabId, targetId: params.targetInfo.targetId });
      if (params.targetInfo.type === 'iframe') {
        if (this.active) await this.quietTabs.install({tabId: source.tabId, sessionId: params.sessionId});
        // Include already-existing cross-origin iframe parentage for clients
        // that build a unified frame tree from extension debugger events.
        const { frameTree } = await chrome.debugger.sendCommand(
          { tabId: source.tabId, sessionId: params.sessionId }, 'Page.getFrameTree');
        const parentFrameId = frameTree.frame.parentId
          || this.children.get(source.sessionId)?.targetId || entry.info.targetId;
        this.emit({ sessionId, method: 'Page.frameAttached', params: {
          frameId: params.targetInfo.targetId, parentFrameId,
        } });
      }
    }
    if (method === "Target.detachedFromTarget") { this.quietTabs.forget(source.tabId, params.sessionId); this.forwardedChildren.delete(params.sessionId); this.children.delete(params.sessionId); this.childEvents.delete(params.sessionId); }
    this.emit({ sessionId, method, params });
    if(!source.sessionId&&!method.startsWith('Target.'))for(const [alias,tabId] of this.aliases)if(tabId===source.tabId)this.emit({sessionId:alias,method,params});
  }

  detached(source, reason) {
    const entry = this.tabs.get(source.tabId);
    if (!entry) return;
    this.quietTabs.restoreDetached(source.tabId).catch(() => {});
    this.tabs.delete(source.tabId);this.dialogs.delete(source.tabId);
    this.backend?.pages.delete(source.tabId);
    for (const [id, args] of this.childEvents) if (args[0].tabId === source.tabId) this.childEvents.delete(id);
    this.announced.delete(entry.sessionId);
    for (const [id, tabId] of this.aliases) if (tabId === source.tabId) this.aliases.delete(id);
    for (const [id, child] of this.children) if (child.tabId === source.tabId) this.children.delete(id);
    this.emit({ method: "Target.detachedFromTarget", params: { sessionId: entry.sessionId, targetId: entry.info.targetId } });
    if (this.active && (reason !== 'target_closed' || this.tabs.size === 0)) {
      // Chrome's global Cancel button can detach many task tabs. Stop once,
      // reject further commands and never reattach without a new user request.
      this.active = false;
      const message = reason === 'canceled_by_user'
        ? '已取消 Chrome 调试，任务已停止。在任意窗口点击调试提示的“取消”，都会断开此扩展的浏览器控制。请检查已执行的操作后，再手动继续任务。'
        : reason === 'target_closed'
          ? '任务页面已关闭，浏览器控制已断开，任务已停止。'
          : `浏览器调试连接已断开（${reason}），任务已停止。请检查页面后再手动继续任务。`;
      this.emit({method:'Venus.bridgeError',params:{message,reason,tabId:source.tabId}});
    }
  }

  async handleDialog({id,accept,prompt_text}) {
    const dialog=[...this.dialogs.values()].find(d=>d.id===id);
    if(!dialog)throw new Error('Unknown or already handled dialog ID');
    if(typeof accept!=='boolean')throw new Error('accept must be a boolean');
    if(prompt_text!==null&&(typeof prompt_text!=='string'||dialog.type!=='prompt'||!accept))throw new Error('prompt_text is only valid when accepting a prompt');
    await chrome.debugger.sendCommand({tabId:dialog.tabId},'Page.handleJavaScriptDialog',{accept,...(accept&&dialog.type==='prompt'?{promptText:prompt_text??dialog.default_value}:{})});
    if(this.dialogs.get(dialog.tabId)?.id===id)this.dialogs.delete(dialog.tabId);
    return {handled:true,id};
  }

  async stop() {
    this.active = false;
    await Promise.allSettled([...this.attaching.values()]);
    await this.quietTabs.stop();
    await this.beforeStop?.();
    const entries = [...this.tabs.values()];
    this.dialogs.clear();this.tabs.clear(); this.children.clear(); this.aliases.clear(); this.browserSessions.clear(); this.announced.clear(); this.childEvents.clear(); this.forwardedChildren.clear();
    this.autoAttach = false;
    await Promise.allSettled(entries.map(({tabId}) => chrome.debugger.sendCommand({tabId},'Emulation.setFocusEmulationEnabled',{enabled:false})));
    if (this.backend) await this.backend.stop();
    else await Promise.allSettled(entries.map(({ tabId }) => chrome.debugger.detach({ tabId })));
  }

  async dispose() {
    await this.stop();
    chrome.debugger.onEvent.removeListener(this.onEvent);
    chrome.debugger.onDetach.removeListener(this.onDetach);
    chrome.tabs.onCreated.removeListener(this.onCreated);
  }
}
