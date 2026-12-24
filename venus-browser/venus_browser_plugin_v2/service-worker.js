import { ExtensionCDP } from "./src/cdp-bridge.js";
import { WorkspaceDownloads } from "./src/workspace-downloads.js";
import { prepareTaskTab } from "./src/start-page.js";
const sessions = new Map();
const pageAssistantStates = new Map();
const pendingPageTasks = new Map();
const hiddenPageAssistantTabs = new Set();
const sidePanelCloseTimers = new Map();
let sessionSequence = 0;

chrome.runtime.onInstalled.addListener(async () => {
  await chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true });
  await chrome.storage.local.setAccessLevel({ accessLevel: "TRUSTED_CONTEXTS" });
  await chrome.storage.session.setAccessLevel({ accessLevel: "TRUSTED_CONTEXTS" });
});

chrome.sidePanel.onOpened?.addListener((info) => {
  clearTimeout(sidePanelCloseTimers.get(info.windowId));
  sidePanelCloseTimers.delete(info.windowId);
  handleNativeSidePanelVisibility(info, true).catch(() => {});
});

chrome.sidePanel.onClosed?.addListener((info) => {
  clearTimeout(sidePanelCloseTimers.get(info.windowId));
  const timer = setTimeout(async () => {
    sidePanelCloseTimers.delete(info.windowId);
    if (Number.isInteger(info.tabId)) {
      const [activeTab] = await chrome.tabs.query({ active: true, windowId: info.windowId });
      if (activeTab?.id !== info.tabId) return;
    }
    await handleNativeSidePanelVisibility(info, false);
  }, 250);
  sidePanelCloseTimers.set(info.windowId, timer);
});


chrome.runtime.onConnect.addListener((port) => {
  if (port.name !== 'venus-agent-session') return;
  const session = { id: `venus-${++sessionSequence}`, port, attachedTabs: new Set(),
    activeTabId: null, assistantTabId: null, windowId: null, closed: false,
    controlEnabled: true, panelVisible: false, controlState: readyControlState() };
  session.cdp = new ExtensionCDP({
    emit: (payload) => sendEvent(session, 'cdp_event', payload),
    onTab: async (tabId) => {
      await session.downloads?.attach({tabId});
      session.activeTabId = tabId;
      await bindPageAssistantToTab(session, await chrome.tabs.get(tabId));
    },
  });
  session.downloads = new WorkspaceDownloads(session.cdp);
  session.cdp.downloadCaptureActive = () => session.downloads.active;
  session.cdp.beforeStop = () => session.downloads.stop();
  sessions.set(session.id, session);
  port.onMessage.addListener((message) => {
    handleRequest(session, message).catch((error) => respond(session, message.requestId, false, null, error.message));
  });
  port.onDisconnect.addListener(() => {
    session.closed = true;
    sessions.delete(session.id);
    session.cdp.dispose();
    if (session.assistantTabId) setPageAssistantEnabled(session.assistantTabId, false);
  });
});
chrome.tabs.onActivated.addListener(({ tabId, windowId }) => syncIdlePageAssistantTab(tabId, windowId).catch(() => {}));
chrome.tabs.onRemoved.addListener((tabId) => {
  pageAssistantStates.delete(tabId); pendingPageTasks.delete(tabId); hiddenPageAssistantTabs.delete(tabId);
});
async function handleRequest(session, message) {
  if (!message?.requestId) return;
  let result;
  switch (message.type) {
    case 'show_control': result = await showIdleControl(session); break;
    case 'claim_page_task': result = await claimPendingPageTask(session, message.tabId); break;
    case 'set_panel_visibility': result = await setPanelVisibility(session, message.visible); break;
    case 'set_control_enabled': result = await setControlEnabled(session, message.enabled); break;
    case 'update_control': result = await updateControlIndicator(session, message.payload); break;
    case 'control_heartbeat': result = { renewed: true }; break;
    case 'attach_current': {
      const [active] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
      if (!active?.id) throw new Error('没有可接管的当前标签页');
      if ([...sessions.values()].some((other) => other !== session && other.cdp.active)) throw new Error('当前页面已有任务正在运行');
      const tab = await prepareTaskTab(active);
      session.controlState = { mode: 'running', task: message.task, think: '正在查看当前页面…' };
      const info = await session.cdp.start(tab.id);
      result = { ...tabSummary(tab), targetId: info.targetId };
      break;
    }
    case 'downloads_start': await session.downloads.start(message.conversationId); result = { started: true }; break;
    case 'downloads_stop': await session.downloads.stop(); result = { stopped: true }; break;
    case 'downloads_status': result = await session.downloads.status(message.wait); break;
    case 'dialog_status': {
      const tabIds=[...session.cdp.tabs.keys()];
      result=[...session.cdp.dialogs.values()].map(({tabId,id,type,message,default_value,page_url})=>({
        id,type,message,default_value,page_url,tab_index:tabIds.includes(tabId)?tabIds.indexOf(tabId):null,
      }));
      break;
    }
    case 'harness_dialog': result = await session.cdp.handleDialog(message.args); break;
    case 'harness_cdp_reset': session.cdp.announced.clear(); session.cdp.forwardedChildren.clear(); session.cdp.aliases.clear(); session.cdp.browserSessions.clear(); session.cdp.autoAttach = false; result = {}; break;
    case 'harness_cdp': result = await session.cdp.command(message.message); break;
    case 'detach': await session.cdp.stop(); result = { detached: true }; break;
    default: throw new Error(`未知浏览器请求：${message.type}`);
  }
  respond(session, message.requestId, true, result);
}
function sendCdp(tabId, method, params) { return chrome.debugger.sendCommand({ tabId }, method, params); }
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  const tabId = sender.tab?.id;
  if (!Number.isInteger(tabId)) return false;
  if (message?.type === "venus_page_assistant_ready") {
    chrome.storage.local.get(["controlPanelEnabled"]).then((stored) => {
      const visibleSession = [...sessions.values()].reverse().find((session) => {
        if (session.closed || session.assistantTabId !== tabId) return false;
        if (session.windowId !== sender.tab.windowId) return false;
        return isTaskControlActive(session) || (session.panelVisible && session.controlEnabled);
      });
      const panelVisible = Boolean(visibleSession)
        && visibleSession.panelVisible
        && visibleSession.controlEnabled
        && stored.controlPanelEnabled !== false
        && !hiddenPageAssistantTabs.has(tabId);
      sendResponse({
        enabled: Boolean(visibleSession) && (isTaskControlActive(visibleSession) || panelVisible),
        panelVisible,
        state: visibleSession?.controlState
          ?? pageAssistantStates.get(tabId)
          ?? readyControlState(),
      });
    });
    return true;
  }
  if (message?.type === "venus_page_assistant_event") {
    handlePageAssistantEvent(tabId, message).catch((error) => {
      sendPageAssistantUpdate(tabId, {
        mode: "ready",
        notice: humanizeError(error),
      });
    });
  }
  return false;
});

function readyControlState() {
  return {
    mode: "ready",
    task: "Venus Browser Agent",
    think: "输入新任务",
    outcome: "finished",
    content: "",
    notice: "",
    noticeTimeoutMs: 0,
  };
}


async function sendPageAssistantUpdate(tabId, payload) {
  const state = normalizeControlState(payload, pageAssistantStates.get(tabId) ?? readyControlState());
  pageAssistantStates.set(tabId, state);
  const message = { type: "venus_page_assistant_update", state };
  try {
    await chrome.tabs.sendMessage(tabId, message);
  } catch {
    await chrome.scripting.executeScript({
      target: { tabId },
      files: ["page-assistant.js"],
    }).catch(() => {});
    await chrome.tabs.sendMessage(tabId, message).catch(() => {});
  }
  return state;
}


async function handlePageAssistantEvent(tabId, message) {
  const openSessions = [...sessions.values()].reverse();
  const matchingSession = openSessions.find((candidate) => (
    candidate.assistantTabId === tabId || candidate.activeTabId === tabId
  ));
  if (message.event === "stop") {
    if (matchingSession) sendEvent(matchingSession, "stop_requested", { tabId });
    return;
  }
  if (message.event !== "run_task") return;
  const task = String(message.task || "").trim().slice(0, 10_000);
  if (!task) return;
  const session = matchingSession ?? openSessions[0];
  pendingPageTasks.set(tabId, task);
  if (!session || session.closed) {
    // Chrome only preserves the click's user gesture until the first async
    // boundary. Invoke sidePanel.open synchronously, before configuration IO.
    const openRequest = chrome.sidePanel.open({ tabId });
    try {
      await openRequest;
    } catch (error) {
      // The panel can already be visible while its runtime port is still
      // connecting. Give that connection a chance to consume the queued task.
      await sleep(500);
      if (!pendingPageTasks.has(tabId)) return;
      pendingPageTasks.delete(tabId);
      throw error;
    }
    return;
  }
  if (["running", "starting"].includes(session.controlState.mode)) {
    pendingPageTasks.delete(tabId);
    await sendPageAssistantUpdate(tabId, {
      mode: "ready",
      task: "Venus Browser Agent",
      think: "输入新任务",
      notice: "已有任务正在运行，请等待当前任务结束或先停止任务。",
    });
    return;
  }
  session.assistantTabId = tabId;
  sendEvent(session, "page_task_available", { tabId });
}


function takePendingPageTask(session, tab) {
  const task = Number.isInteger(tab?.id) ? pendingPageTasks.get(tab.id) : null;
  if (!task) return null;
  pendingPageTasks.delete(tab.id);
  session.assistantTabId = tab.id;
  session.controlState = normalizeControlState({
    mode: "starting",
    task,
    think: "正在启动…",
  }, readyControlState());
  return { tabId: tab.id, task };
}


async function handleNativeSidePanelVisibility(info, visible) {
  const matchingSessions = [...sessions.values()].filter((session) => {
    if (Number.isInteger(info?.windowId)) return session.windowId === info.windowId;
    return Number.isInteger(info?.tabId) && session.assistantTabId === info.tabId;
  });
  await Promise.allSettled(matchingSessions.map((session) => (
    setPanelVisibility(session, visible, {closed:!visible})
  )));
}


async function showIdleControl(session) {
  session.controlEnabled = true;
  session.panelVisible = true;
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab?.id || !isControllableUrl(tab.url)) {
    return { shown: false };
  }
  session.assistantTabId = tab.id;
  session.windowId = tab.windowId;
  hiddenPageAssistantTabs.delete(tab.id);
  session.controlState = readyControlState();
  await setPageAssistantEnabled(tab.id, true, true);
  await sendPageAssistantUpdate(tab.id, session.controlState);
  return { shown: true, tabId: tab.id };
}


async function claimPendingPageTask(session, requestedTabId = null) {
  const requested = Number(requestedTabId);
  const queuedTabId = Number.isInteger(requested) && pendingPageTasks.has(requested)
    ? requested
    : [...pendingPageTasks.keys()].at(-1);
  if (!Number.isInteger(queuedTabId)) return { pendingTask: null };
  const tab = await chrome.tabs.get(queuedTabId).catch(() => null);
  if (!tab) {
    pendingPageTasks.delete(queuedTabId);
    return { pendingTask: null };
  }
  const pendingTask = takePendingPageTask(session, tab);
  if (pendingTask) {
    session.panelVisible = true;
    session.windowId = tab.windowId;
  }
  return { pendingTask };
}


async function setPanelVisibility(session, visible, {closed=false} = {}) {
  session.panelVisible = Boolean(visible);
  // Occlusion / a different desktop is not a request to stop. Only a real
  // sidePanel.onClosed event (or pagehide / port disconnect) ends the task.
  if (closed && session.cdp?.active) { sendEvent(session, "stop_requested", {}); await session.cdp.stop(); }
  if (!session.assistantTabId) return { visible: session.panelVisible };
  const shouldShowPanel = session.panelVisible && session.controlEnabled;
  if (shouldShowPanel) hiddenPageAssistantTabs.delete(session.assistantTabId);
  else hiddenPageAssistantTabs.add(session.assistantTabId);
  const shouldMount = isTaskControlActive(session) || shouldShowPanel;
  await setPageAssistantEnabled(session.assistantTabId, shouldMount, shouldShowPanel);
  if (shouldMount) {
    await sendPageAssistantUpdate(session.assistantTabId, session.controlState);
  }
  return { visible: session.panelVisible };
}


async function setControlEnabled(session, enabled) {
  session.controlEnabled = Boolean(enabled);
  if (session.controlEnabled && session.assistantTabId) {
    await sendPageAssistantUpdate(session.assistantTabId, session.controlState);
  }
  if (session.assistantTabId) {
    if (session.controlEnabled) hiddenPageAssistantTabs.delete(session.assistantTabId);
    else hiddenPageAssistantTabs.add(session.assistantTabId);
    const shouldShowPanel = session.controlEnabled && session.panelVisible;
    await setPageAssistantEnabled(
      session.assistantTabId,
      isTaskControlActive(session) || shouldShowPanel,
      shouldShowPanel,
    );
  }
  return { enabled: session.controlEnabled };
}


async function bindPageAssistantToTab(session, tab) {
  if (!Number.isInteger(tab?.id)) return;
  const previousTabId = session.assistantTabId;
  if (Number.isInteger(previousTabId) && previousTabId !== tab.id) {
    hiddenPageAssistantTabs.add(previousTabId);
    await setPageAssistantEnabled(previousTabId, false);
  }
  session.assistantTabId = tab.id;
  session.windowId = tab.windowId;
  if (session.attachedTabs.has(tab.id)) {
    await sendCdp(tab.id, "Runtime.evaluate", {
      expression: `document.getElementById('__venus_control_indicator__')?.remove()`,
    }).catch(() => {});
  }
  const shouldShowPanel = session.controlEnabled && session.panelVisible;
  if (shouldShowPanel) {
    hiddenPageAssistantTabs.delete(tab.id);
  } else {
    hiddenPageAssistantTabs.add(tab.id);
  }
  const shouldMount = isTaskControlActive(session) || shouldShowPanel;
  await setPageAssistantEnabled(tab.id, shouldMount, shouldShowPanel);
  if (shouldMount) await sendPageAssistantUpdate(tab.id, session.controlState);
}


async function syncIdlePageAssistantTab(tabId, windowId) {
  const tab = await chrome.tabs.get(tabId).catch(() => null);
  const matchingSessions = [...sessions.values()].filter((session) => (
    !session.closed
    && session.windowId === windowId
    && session.panelVisible
    && session.controlEnabled
    && !["running", "starting"].includes(session.controlState.mode)
  ));
  for (const session of matchingSessions) {
    if (tab && isControllableUrl(tab.url)) {
      await bindPageAssistantToTab(session, tab);
      continue;
    }
    if (Number.isInteger(session.assistantTabId)) {
      hiddenPageAssistantTabs.add(session.assistantTabId);
      await setPageAssistantEnabled(session.assistantTabId, false);
    }
    session.assistantTabId = null;
  }
}


async function setPageAssistantEnabled(tabId, visible, panelVisible = visible) {
  await chrome.tabs.sendMessage(tabId, {
    type: "venus_page_assistant_visible",
    visible,
    panelVisible,
  }).catch(() => {});
}


function isTaskControlActive(session) {
  return ["running", "starting"].includes(session?.controlState?.mode);
}


async function updateControlIndicator(session, payload = {}) {
  session.controlState = normalizeControlState(payload, session.controlState);
  const tabId = session.assistantTabId ?? session.activeTabId;
  if (Number.isInteger(tabId)) {
    await sendPageAssistantUpdate(tabId, session.controlState);
  }
  return { updated: Number.isInteger(tabId) };
}


function normalizeControlState(payload, previous = {}) {
  const mode = ["running", "starting", "complete", "ready"].includes(payload?.mode)
    ? payload.mode
    : previous.mode || "running";
  return {
    mode,
    task: compactControlText(payload?.task ?? previous.task, 90),
    think: compactControlText(payload?.think ?? previous.think, 110),
    outcome: payload?.outcome === "call_user" ? "call_user" : "finished",
    content: String(payload?.content ?? "").trim(),
    notice: compactControlText(payload?.notice, 180),
    noticeTimeoutMs: Math.max(0, Math.min(10_000, Number(payload?.noticeTimeoutMs) || 0)),
  };
}


function respond(session, requestId, ok, result = null, error = null) {
  if (!requestId || session.closed) {
    return;
  }
  try {
    session.port.postMessage({ requestId, ok, result, error });
  } catch {
    // The panel may have closed between command completion and response.
  }
}


function sendEvent(session, event, payload = {}) {
  if (session.closed) {
    return;
  }
  try {
    session.port.postMessage({ type: "event", event, payload });
  } catch {
    // Ignore closed ports.
  }
}


function tabSummary(tab) {
  return {
    id: tab.id,
    windowId: tab.windowId,
    title: tab.title ?? "",
    url: tab.url ?? "",
    status: tab.status ?? "",
  };
}


function isControllableUrl(rawUrl) {
  try {
    return ["http:", "https:"].includes(new URL(rawUrl).protocol);
  } catch {
    return false;
  }
}


function humanizeError(error) {
  return error instanceof Error ? error.message : String(error ?? "未知错误");
}


function sleep(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

function compactControlText(value, maxLength) {
  const text = String(value || "").replace(/\s+/g, " ").trim();
  return text.length > maxLength ? `${text.slice(0, maxLength - 1)}…` : text;
}

