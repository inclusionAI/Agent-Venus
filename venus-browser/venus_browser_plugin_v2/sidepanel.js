/**
 * 使用示例：可在 Side Panel 或网页底部的页面助手输入任务，按 Ctrl/⌘ + Enter 或点击箭头运行。
 */
import { AgentSession, AgentState, isSkippedStep, skillStepSummary, visibleTranscript } from "./src/agent-session.js";
import { BrowserBridge } from "./src/browser-bridge.js";
import { createConversationScroller } from "./src/conversation-scroll.js";
import { ConversationStore } from "./src/conversation-store.js";
import {
  missingConfigurationFields,
  missingConfigurationMessage,
} from "./src/config-validation.js";
import { runtime } from "./src/runtime-client.js";
import { formatTokenStatistics } from "./src/token-usage.js";
import { renderSkillReview } from "./src/skill-review.js";
import { renderArtifactCards } from "./src/artifact-cards.js";
import {
  DEFAULT_MAX_STEPS,
  DEFAULT_TEMPERATURE,
  hasApiPermission,
  loadSettings,
  requestApiPermission,
  saveSettings,
} from "./src/settings.js";

const elements = {
  settingsToggle: byId("settings-toggle"),
  controlPanelToggle: byId("control-panel-toggle"),
  settingsClose: byId("settings-close"),
  settingsPanel: byId("settings-panel"),
  apiUrl: byId("api-url"),
  localMcpUrl: byId("local-mcp-url"), localMcpToken: byId("local-mcp-token"),
  contextWindow: byId("context-window"), contextOutputTokens: byId("context-output"), contextHeadroomTokens: byId("context-headroom"),
  model: byId("model"),
  maxSteps: byId("max-steps"),
  temperature: byId("temperature"),
  apiKey: byId("api-key"),
  rememberKey: byId("remember-key"),
  saveActionScreenshots: byId("save-action-screenshots"),
  workspaceLabel: byId("workspace-label"),
  chooseWorkspace: byId("choose-workspace"),
  keyToggle: byId("key-toggle"),
  testModel: byId("test-model"),
  saveSettings: byId("save-settings"),
  settingsFeedback: byId("settings-feedback"),
  statusDot: byId("status-dot"),
  statusLabel: byId("status-label"),
  tabLabel: byId("tab-label"),
  conversationSelect: byId("conversation-select"),
  deleteConversation: byId("delete-conversation"),
  conversation: byId("conversation"),
  emptyState: byId("empty-state"),
  messages: byId("messages"),
  composer: byId("composer"),
  taskInput: byId("task-input"),
  imageInput: byId("image-input"),
  imagePreview: byId("image-preview"),
  addImage: byId("add-image"),
  runTask: byId("run-task"),
  stopTask: byId("stop-task"),
  clearChat: byId("clear-chat"),
};

const browser = new BrowserBridge();
runtime.setBridge(browser);
const conversationStore = new ConversationStore();
const conversationScroller = createConversationScroller(elements.conversation, elements.messages);
const stepCards = new Map();

let activeSession = null;
let taskRunLocked = false;
let currentSettings = null;
let currentConversation = null;
let workspaceHandle = null;
let pendingImages = [];
let controlHeartbeatTimer = null;
let panelInitialized = false;
let deferredPageTaskTabId = null;
const workspaceNoticeConversations = new Set();

const IMAGE_TYPES = new Set(["image/png", "image/jpeg", "image/webp", "image/gif"]);
const MAX_IMAGES = 4;
const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
const MAX_IMAGE_TOTAL_BYTES = 20 * 1024 * 1024;
const CONTROL_PANEL_ENABLED_KEY = "controlPanelEnabled";
const HAS_NATIVE_SIDE_PANEL_VISIBILITY = Boolean(
  chrome.sidePanel?.onOpened && chrome.sidePanel?.onClosed,
);

initialize().catch((error) => {
  renderError(`插件初始化失败：${error.message}`);
  setStatus(AgentState.ERROR, "初始化失败");
});

async function initialize() {
  browser.connect();
  browser.onEvent((event, payload) => {
    if (event === "debugger_detached" && activeSession?.running) {
      if (payload.recoverable) {
        setStatus(AgentState.OBSERVING, "页面目标已切换，正在重新接管");
      } else {
        stopControlHeartbeat();
        const message = `浏览器控制已被释放：${payload.reason ?? "unknown"}`;
        renderError(message);
        stopTask(message).catch(handleUiError);
      }
    } else if (event === "disconnect" && activeSession?.running) {
      stopControlHeartbeat();
      stopTask(payload.reason ?? "插件后台连接已断开，任务已终止。").catch(handleUiError);
    } else if (event === "stop_requested" && activeSession?.running) {
      stopTask().catch(handleUiError);
    } else if (event === "page_task_available") {
      deferredPageTaskTabId = payload.tabId;
      if (panelInitialized) drainPageTaskInbox().catch(handleUiError);
    } else if (event === "file_transfer") {
      renderFileTransferEvent(payload);
    }
  });

  const [loadedSettings, panelPreference] = await Promise.all([
    loadSettings(), chrome.storage.local.get([CONTROL_PANEL_ENABLED_KEY]),
  ]);
  currentSettings = loadedSettings;
  setControlPanelToggle(panelPreference[CONTROL_PANEL_ENABLED_KEY] !== false);

  populateSettings(currentSettings);
  elements.settingsPanel.classList.toggle(
    "collapsed",
    Boolean(currentSettings.apiUrl && currentSettings.model && currentSettings.apiKey &&
      currentSettings.localMcpUrl && currentSettings.localMcpToken),
  );
  currentConversation = await conversationStore.getOrCreateActiveConversation();
  await refreshConversationList();
  await restoreConversation(currentConversation.id);
  await refreshWorkspaceUi();
  bindEvents();
  setStatus(AgentState.IDLE, "空闲");
  if (controlPanelToggleEnabled()) {
    await browser.showControl().catch((error) => {
      console.warn("Venus could not show the idle control panel", error);
    });
  } else {
    await browser.setControlEnabled(false);
  }
  panelInitialized = true;
  document.documentElement.dataset.venusReady = "true";
  await drainPageTaskInbox();
  syncPanelVisibility();
}

async function drainPageTaskInbox() {
  if (!panelInitialized || isTaskBusy()) return;
  const tabId = deferredPageTaskTabId;
  deferredPageTaskTabId = null;
  const claimed = await browser.claimPageTask(tabId).catch(() => null);
  const pendingTask = claimed?.pendingTask;
  if (!pendingTask?.task || isTaskBusy()) return;
  elements.taskInput.value = pendingTask.task;
  await runTask({ task: pendingTask.task, source: "control" });
}

function bindEvents() {
  elements.settingsToggle.addEventListener("click", () => {
    elements.settingsPanel.classList.toggle("collapsed");
  });
  elements.settingsClose.addEventListener("click", () => {
    elements.settingsPanel.classList.add("collapsed");
  });
  elements.controlPanelToggle.addEventListener("click", () => {
    const enabled = !controlPanelToggleEnabled();
    setControlPanelToggle(enabled);
    setControlPanelEnabled(enabled).catch(handleUiError);
  });
  elements.keyToggle.addEventListener("click", () => {
    const reveal = elements.apiKey.type === "password";
    elements.apiKey.type = reveal ? "text" : "password";
    elements.keyToggle.textContent = reveal ? "隐藏" : "显示";
  });
  elements.saveActionScreenshots.addEventListener("change", async () => {
    const enabled = elements.saveActionScreenshots.checked;
    elements.saveActionScreenshots.disabled = true;
    try {
      await chrome.storage.local.set({saveActionScreenshots: enabled});
      if (currentSettings) currentSettings.saveActionScreenshots = enabled;
      feedback(enabled ? "已开启执行前截图，下次启动任务生效" : "已关闭执行前截图，下次启动任务生效", "success");
    } catch (error) {
      elements.saveActionScreenshots.checked = !enabled;
      feedback(error.message, "error");
    } finally {
      elements.saveActionScreenshots.disabled = isTaskBusy();
    }
  });
  elements.saveSettings.addEventListener("click", saveSettingsFromForm);
  elements.testModel.addEventListener("click", testModelConnection);
  elements.chooseWorkspace.addEventListener("click", () => chooseWorkspace().catch(handleUiError));
  elements.addImage.addEventListener("click", () => elements.imageInput.click());
  elements.imageInput.addEventListener("change", () => {
    addImageFiles(elements.imageInput.files).catch(handleUiError);
    elements.imageInput.value = "";
  });
  elements.runTask.addEventListener("click", () => runTask().catch(handleUiError));
  elements.stopTask.addEventListener("click", () => stopTask().catch(handleUiError));
  elements.clearChat.addEventListener("click", () => startNewConversation().catch(handleUiError));
  elements.deleteConversation.addEventListener("click", () => deleteCurrentConversation().catch(handleUiError));
  elements.conversationSelect.addEventListener("change", () => switchConversation().catch(handleUiError));
  elements.taskInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      runTask().catch(handleUiError);
    }
  });
  elements.taskInput.addEventListener("paste", (event) => {
    const images = [...(event.clipboardData?.files ?? [])].filter((file) => file.type.startsWith("image/"));
    if (!images.length) return;
    event.preventDefault();
    addImageFiles(images).catch(handleUiError);
  });
  elements.composer.addEventListener("dragover", (event) => {
    if (isTaskBusy()) return;
    event.preventDefault();
    elements.composer.classList.add("dragging");
  });
  elements.composer.addEventListener("dragleave", () => elements.composer.classList.remove("dragging"));
  elements.composer.addEventListener("drop", (event) => {
    elements.composer.classList.remove("dragging");
    if (isTaskBusy()) return;
    event.preventDefault();
    addImageFiles(event.dataTransfer?.files).catch(handleUiError);
  });
  window.addEventListener("pagehide", () => {
    if (!HAS_NATIVE_SIDE_PANEL_VISIBILITY) {
      browser.setPanelVisibility(false).catch(() => {});
    }
    stopControlHeartbeat();
    activeSession?.stop();
  });
  window.addEventListener("focus", assertPanelOpenVisibility);
  window.addEventListener("pageshow", assertPanelOpenVisibility);
  if (!HAS_NATIVE_SIDE_PANEL_VISIBILITY) {
    document.addEventListener("visibilitychange", syncPanelVisibility);
  }
}

function assertPanelOpenVisibility() {
  if (document.visibilityState !== "visible") return;
  browser.setPanelVisibility(true).catch(() => {});
}

function syncPanelVisibility() {
  if (HAS_NATIVE_SIDE_PANEL_VISIBILITY) return;
  browser.setPanelVisibility(document.visibilityState === "visible").catch(() => {});
}

async function setControlPanelEnabled(enabled) {
  elements.controlPanelToggle.disabled = true;
  try {
    await chrome.storage.local.set({ [CONTROL_PANEL_ENABLED_KEY]: enabled });
    await browser.setControlEnabled(enabled);
  } catch (error) {
    setControlPanelToggle(!enabled);
    await chrome.storage.local.set({ [CONTROL_PANEL_ENABLED_KEY]: !enabled }).catch(() => {});
    throw error;
  } finally {
    elements.controlPanelToggle.disabled = false;
  }
}

function controlPanelToggleEnabled() {
  return elements.controlPanelToggle.getAttribute("aria-checked") === "true";
}

function setControlPanelToggle(enabled) {
  elements.controlPanelToggle.setAttribute("aria-checked", enabled ? "true" : "false");
  elements.controlPanelToggle.setAttribute("aria-label", enabled ? "隐藏页面助手" : "显示页面助手");
}

async function saveSettingsFromForm() {
  setSettingsBusy(true);
  feedback("正在检查设置……");
  try {
    const draft = settingsFromForm();
    const missing = await validateRequiredConfiguration(draft);
    if (missing.length) {
      throw new Error(missingConfigurationMessage(missing));
    }
    feedback("正在请求模型地址访问权限……");
    const granted = await requestApiPermission(draft.apiUrl);
    if (!granted) {
      throw new Error("未授予模型 API 地址访问权限");
    }
    currentSettings = await saveSettings(draft);
    populateSettings(currentSettings);
    feedback("设置已保存", "success");
  } catch (error) {
    feedback(error.message, "error");
  } finally {
    setSettingsBusy(false);
  }
}

async function testModelConnection() {
  setSettingsBusy(true);
  feedback("正在连接模型……");
  const controller = new AbortController();
  try {
    const draft = settingsFromForm();
    const granted = await requestApiPermission(draft.apiUrl);
    if (!granted) {
      throw new Error("未授予模型 API 地址访问权限");
    }
    currentSettings = await saveSettings(draft);
    await runtime.request("test_model", currentSettings);
    feedback("连接成功", "success");
  } catch (error) {
    feedback(error.message, "error");
  } finally {
    setSettingsBusy(false);
  }
}

async function runTask({ task: taskOverride = null, source = "sidepanel" } = {}) {
  if (isTaskBusy()) {
    return;
  }
  const fromControl = source === "control";
  const typedTask = fromControl ? String(taskOverride || "").trim() : elements.taskInput.value.trim();
  const taskImages = fromControl ? [] : pendingImages.map(copyImageAttachment);
  if (!typedTask && taskImages.length === 0) {
    renderError("请输入任务或添加图片");
    if (fromControl) {
      await restoreControlComposer("请输入任务");
    } else {
      elements.taskInput.focus();
    }
    return;
  }
  const task = typedTask || "请根据我附加的图片完成任务。";
  let agentStarted = false;
  let controlNotice = "无法启动任务，请在 Side Panel 查看详细信息。";

  // Lock before the first await. Permission checks, settings persistence and
  // context preparation can all take long enough for another submit event to
  // arrive; activeSession does not exist yet during that window.
  taskRunLocked = true;
  setRunningUi(true, false);
  setStatus(AgentState.THINKING, "正在准备任务");
  try {
    try {
      await browser.updateControl({
        mode: "starting", task, think: "正在检查配置…",
      }).catch(() => {});
      const draft = settingsFromForm();
      const missing = await validateRequiredConfiguration(draft);
      if (!draft.localMcpUrl.trim()) missing.push("本地服务地址");
      if (!draft.localMcpToken.trim()) missing.push("本地服务连接密钥");
      if (missing.length) {
        throw new Error(missingConfigurationMessage(missing));
      }
      const granted = fromControl
        ? await hasApiPermission(draft.apiUrl)
        : await requestApiPermission(draft.apiUrl);
      if (!granted) {
        throw new Error(fromControl
          ? "请先在 Side Panel 授予模型 API 地址访问权限"
          : "未授予模型 API 地址访问权限");
      }
      currentSettings = await saveSettings(draft);
    } catch (error) {
      controlNotice = error.message;
      await refreshWorkspaceUi();
      elements.settingsPanel.classList.remove("collapsed");
      feedback(error.message, "error");
      setStatus(AgentState.ERROR, "无法启动任务");
      return;
    }

    const conversationId = currentConversation.id;
    const runId = makeId();
    try {
      if (currentConversation.title === "新会话" && currentConversation.nextSequence === 1) {
        currentConversation = await conversationStore.renameConversation(conversationId, task);
        await refreshConversationList();
      }
      await conversationStore.appendEntry(conversationId, {
        kind: "message",
        role: "user",
        text: task,
        attachments: taskImages,
        runId,
      });
    } catch (error) {
      controlNotice = error.message;
      renderError(`无法保存会话：${error.message}`);
      setStatus(AgentState.ERROR, "无法启动任务");
      return;
    }
    conversationScroller.reset();
    renderMessage("user", task, taskImages);
    elements.taskInput.value = "";
    pendingImages = [];
    renderPendingImages();

    activeSession = new AgentSession({
      browser,
      runtime,
      settings: currentSettings,
      conversationId,
      taskImages,
      previousCompletionTokens: currentConversation.completionTokens,
      runId,
      maxSteps: currentSettings.maxSteps,
      onState: ({ state, label }) => {
        setStatus(state, label);
      },
      onAttached: (tab) => {
        elements.tabLabel.textContent = tab.title || tab.url || `Tab ${tab.id}`;
        elements.tabLabel.title = tab.url || "";
        startControlHeartbeat();
      },
      onStep: async (entry) => {
        if (entry.phase === "terminal") stopControlHeartbeat();
        renderStep(entry);
        if (entry.phase === "proposed") {
          await browser.updateControl({
            mode: "running",
            task,
            think: entry.think || "模型未提供分析。",
          });
          await conversationStore.appendEntry(conversationId, stepRecord(entry));
        } else if (["executed", "failed", "skipped", "terminal"].includes(entry.phase)) {
          await conversationStore.appendEntry(conversationId, {
            kind: "result",
            runId: entry.runId,
            step: entry.step,
            ...(entry.action.name === "browser.snapshot" ? {rawAction: entry.rawAction} : {}),
            phase: entry.phase,
            result: entry.result,
          });
        }
      },
      onThink: ({ think }) => {
        browser.updateControl({
          mode: "running",
          task,
          think,
        }).catch(() => {});
      },
      onFinal: async ({ type, content, contextTokens, usage, totalUsage, historyIncomplete, artifacts }) => {
        const role = type === "call_user" ? "system" : "agent";
        const finalText = content || (type === "call_user" ? "需要用户接管" : "任务完成");
        const statistics = formatTokenStatistics({
          contextTokens,
          usage, totalUsage, historyIncomplete,
        });
        const text = `${finalText}\n\n${statistics}`;
        await conversationStore.appendEntry(conversationId, {
          kind: "message",
          role,
          text,
          runId,
          artifacts, statistics,
        });
        renderMessage(role, text, [], {artifacts, statistics, conversationId, runId});
        await browser.updateControl({
          mode: "complete",
          task,
          outcome: type,
          content: finalText,
          noticeTimeoutMs: 3_000,
        });
        setTimeout(() => {
          browser.updateControl({ content: "", noticeTimeoutMs: 0 }).catch(() => {});
        }, 3_000);
      },
    });
    agentStarted = true;
    setRunningUi(true);

    try {
      await activeSession.run(task);
    } catch (error) {
      controlNotice = error.message;
      const statistics = formatSessionTokenStatistics(activeSession);
      const artifacts = activeSession.artifacts;
      const errorText = `${error.message}\n\n${statistics}`;
      await conversationStore.appendEntry(conversationId, {
        kind: "message",
        role: "error",
        text: errorText,
        runId,
        artifacts, statistics,
      }).catch(() => {});
      renderMessage('error', errorText, [], {artifacts, statistics, conversationId, runId});
      await restoreControlComposer(error.message);
    } finally {
      stopControlHeartbeat();
      if (activeSession?.hasPromptTokenUsage) {
        await conversationStore.updatePromptTokens(
          conversationId,
          activeSession.promptTokens,
        ).catch((error) => {
          console.warn("Venus could not persist prompt token usage", error);
        });
      }
      if (activeSession?.hasOutputTokenUsage) {
        await conversationStore.addCompletionTokens(
          conversationId,
          activeSession.outputTokens,
        ).catch((error) => {
          console.warn("Venus could not persist completion token usage", error);
        });
      }
      currentConversation = await conversationStore.getConversation(conversationId).catch(() => currentConversation);
      await refreshConversationList().catch(() => {});
    }
  } finally {
    taskRunLocked = false;
    setRunningUi(false);
    if (!agentStarted) {
      await restoreControlComposer(controlNotice);
    }
  }
}

async function restoreControlComposer(notice = "", noticeTimeoutMs = 0) {
  await browser.updateControl({
    mode: "ready",
    task: "Venus Browser Agent",
    think: "输入新任务",
    notice,
    noticeTimeoutMs,
  }).catch(() => {});
}

async function stopTask(message = "用户已停止任务，浏览器控制已释放。") {
  elements.stopTask.disabled = true;
  stopControlHeartbeat();
  try {
    const stoppedRunId=activeSession?.runId;
    await activeSession?.stop();
    const statistics = formatSessionTokenStatistics(activeSession);
    const artifacts = activeSession?.artifacts;
    const text = `${String(message || "用户已停止任务，浏览器控制已释放。")}\n\n${statistics}`;
    if (currentConversation) {
      await conversationStore.appendEntry(currentConversation.id, {
        kind: "message",
        role: "system",
        text, runId:stoppedRunId, stopped:true,
        artifacts, statistics,
      });
    }
    renderMessage("system", text, [], {artifacts, statistics, conversationId:currentConversation?.id, runId:stoppedRunId, stopped:true});
    setStatus(AgentState.STOPPED, "已停止");
    await restoreControlComposer(text, 3_000);
    setTimeout(() => {
      browser.updateControl({ notice: "", noticeTimeoutMs: 0 }).catch(() => {});
    }, 3_000);
  } finally {
    setRunningUi(false);
    elements.stopTask.disabled = false;
  }
}

function formatSessionTokenStatistics(session) {
  return formatTokenStatistics({
    contextTokens: session?.hasPromptTokenUsage ? session.contextTokens : null,
    usage: session?.usage,
    totalUsage: session?.totalUsage,
    historyIncomplete: session?.historyIncomplete,
  });
}

function startControlHeartbeat() {
  stopControlHeartbeat();
  const renew = () => browser.heartbeat().catch(() => {});
  renew();
  controlHeartbeatTimer = setInterval(renew, 2_000);
}

function stopControlHeartbeat() {
  if (controlHeartbeatTimer === null) return;
  clearInterval(controlHeartbeatTimer);
  controlHeartbeatTimer = null;
}

function renderStep(entry) {
  // Older transcripts only store the display number (e.g. "12.3").
  const batchStep = entry.harnessStep ?? String(entry.step).replace(/\.\d+$/, "");
  const stepKey = `${entry.runId ?? "legacy"}:${batchStep}`;
  let card = stepCards.get(stepKey);
  if (isSkippedStep(entry)) {
    // A legacy runtime can report a skip after showing the proposal.
    if (card) {
      const key = String(entry.step);
      card.refs.calls.get(key)?.block.remove();
      card.refs.calls.delete(key);
      if (!card.refs.calls.size) {
        card.remove();
        stepCards.delete(stepKey);
      }
    }
    return;
  }
  if (!card) {
    card = document.createElement("article");
    card.className = "step-card";

    const header = document.createElement("div");
    header.className = "step-header";
    const number = document.createElement("span");
    number.className = "step-number";
    number.textContent = `STEP ${batchStep}`;
    header.append(number);

    const actions = document.createElement("div");
    actions.className = "step-actions";
    const think = document.createElement("p");
    think.className = "step-think hidden";
    card.append(header, actions, think);
    card.refs = { actions, think, calls: new Map() };
    stepCards.set(stepKey, card);
    elements.messages.append(card);
  }

  let call = card.refs.calls.get(String(entry.step));
  if (!call) {
    const block = document.createElement("section");
    block.className = "step-tool";
    const header = document.createElement("div");
    header.className = "step-tool-header";
    const number = document.createElement("span");
    number.className = "step-tool-number";
    number.textContent = `STEP ${entry.step}`;
    const page = document.createElement("span");
    page.className = "step-page";
    const phase = document.createElement("span");
    phase.className = "step-phase";
    phase.textContent = "待执行";
    header.append(number, page, phase);

    const action = document.createElement("div");
    action.className = "step-action";
    const result = document.createElement("pre");
    result.className = "step-result hidden";
    block.append(header, action, result);
    card.refs.actions.append(block);
    call = { block, action, page, phase, result, name: entry.action?.name };
    card.refs.calls.set(String(entry.step), call);
  }
  if (entry.rawAction != null) call.action.textContent = entry.rawAction;
  if (entry.tab?.url) call.page.textContent = compactHost(entry.tab.url);
  if (entry.think?.trim()) {
    const conclusion = entry.think.match(/<conclusion>([\s\S]*?)<\/conclusion>/i);
    card.refs.think.textContent = conclusion ? conclusion[1].trim() : entry.think.trim();
    card.refs.think.classList.remove("hidden");
  }

  if (["executed", "failed", "terminal"].includes(entry.phase)) {
    call.phase.textContent = entry.phase === "terminal"
      ? "已完成"
      : entry.phase === "failed"
        ? "执行失败"
        : "已执行";
    call.result.classList.remove("hidden");
    call.result.textContent = skillStepSummary(call.name, entry.result) ?? compactJson(entry.result);
  }
  scrollConversationToBottom();
}

function renderMessage(role, text, attachments = [], {artifacts, statistics, conversationId, runId, stopped} = {}) {
  elements.emptyState.classList.add("hidden");
  const message = document.createElement("div");
  message.className = `message ${role}`;
  const messageText = document.createElement("div");
  messageText.className = "message-text";
  const fullText = String(text ?? "");
  const separated = statistics && fullText.endsWith(`\n\n${statistics}`);
  messageText.textContent = separated ? fullText.slice(0, -statistics.length-2) : fullText;
  message.append(messageText);
  renderArtifactCards(message, artifacts, {conversationId, answer:role==='agent'?messageText.textContent:'', request:(method,params)=>runtime.request(method,params)});
  if(separated) {
    const usage = document.createElement('div');
    usage.className = 'message-text message-statistics';
    usage.textContent = statistics;
    message.append(usage);
    if(runId&&conversationId&&(role!=='system'||stopped))renderSkillReview(message,conversationId,runId);
  }
  const images = normalizeStoredImages(attachments);
  if (images.length) {
    const gallery = document.createElement("div");
    gallery.className = "message-images";
    for (const attachment of images) {
      const item = document.createElement("div");
      const image = document.createElement("img");
      image.className = "message-image";
      image.src = attachment.dataUrl;
      image.alt = attachment.name || "用户图片";
      const name = document.createElement("span");
      name.className = "message-image-name";
      name.textContent = attachment.name || "图片";
      name.title = attachment.name || "图片";
      item.append(image, name);
      gallery.append(item);
    }
    message.append(gallery);
  }
  elements.messages.append(message);
  scrollConversationToBottom();
  return message;
}

async function addImageFiles(fileList) {
  const files = [...(fileList ?? [])];
  if (!files.length) return;
  if (pendingImages.length + files.length > MAX_IMAGES) {
    throw new Error(`每条消息最多添加 ${MAX_IMAGES} 张图片`);
  }

  const typedFiles = files.map((file) => ({ file, mimeType: imageMimeType(file) }));
  for (const { file, mimeType } of typedFiles) {
    if (!IMAGE_TYPES.has(mimeType)) {
      throw new Error(`不支持的图片格式：${file.name || file.type || "unknown"}`);
    }
    if (file.size > MAX_IMAGE_BYTES) {
      throw new Error(`图片 ${file.name || "未命名图片"} 超过 10 MiB`);
    }
  }
  const totalBytes = pendingImages.reduce((total, image) => total + image.size, 0)
    + typedFiles.reduce((total, item) => total + item.file.size, 0);
  if (totalBytes > MAX_IMAGE_TOTAL_BYTES) {
    throw new Error("待发送图片总大小不能超过 20 MiB");
  }

  const attachments = await Promise.all(typedFiles.map(({ file, mimeType }) => readImageFile(file, mimeType)));
  pendingImages.push(...attachments);
  renderPendingImages();
}

async function readImageFile(file, mimeType) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  const chunkSize = 32 * 1024;
  for (let offset = 0; offset < bytes.length; offset += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + chunkSize));
  }
  return {
    id: makeId(),
    name: String(file.name || `image-${Date.now()}.${imageExtension(mimeType)}`),
    mimeType,
    size: file.size,
    dataUrl: `data:${mimeType};base64,${btoa(binary)}`,
  };
}

function renderPendingImages() {
  elements.imagePreview.replaceChildren();
  elements.imagePreview.classList.toggle("hidden", pendingImages.length === 0);
  for (const attachment of pendingImages) {
    const item = document.createElement("div");
    item.className = "image-preview-item";
    const image = document.createElement("img");
    image.src = attachment.dataUrl;
    image.alt = attachment.name;
    const name = document.createElement("span");
    name.textContent = attachment.name;
    name.title = attachment.name;
    const remove = document.createElement("button");
    remove.className = "remove-image";
    remove.type = "button";
    remove.textContent = "×";
    remove.title = `移除 ${attachment.name}`;
    remove.disabled = isTaskBusy();
    remove.addEventListener("click", () => {
      pendingImages = pendingImages.filter((imageAttachment) => imageAttachment.id !== attachment.id);
      renderPendingImages();
    });
    item.append(image, remove, name);
    elements.imagePreview.append(item);
  }
}

function clearPendingImages() {
  pendingImages = [];
  elements.imageInput.value = "";
  renderPendingImages();
}

function imageMimeType(file) {
  const declared = String(file?.type || "").toLowerCase();
  if (IMAGE_TYPES.has(declared)) return declared;
  const extension = String(file?.name || "").split(".").at(-1)?.toLowerCase();
  return ({ jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png", webp: "image/webp", gif: "image/gif" })[extension] || declared;
}

function imageExtension(mimeType) {
  return mimeType === "image/jpeg" ? "jpg" : mimeType.split("/").at(-1) || "png";
}

function copyImageAttachment(attachment) {
  return {
    id: String(attachment.id || makeId()),
    name: String(attachment.name || "图片"),
    mimeType: String(attachment.mimeType || "image/png"),
    size: Number(attachment.size) || 0,
    dataUrl: String(attachment.dataUrl || ""),
  };
}

function normalizeStoredImages(attachments) {
  return (Array.isArray(attachments) ? attachments : [])
    .filter((attachment) => IMAGE_TYPES.has(String(attachment?.mimeType || "").toLowerCase()))
    .filter((attachment) => /^data:image\/(?:png|jpeg|webp|gif);base64,/i.test(String(attachment?.dataUrl || "")))
    .map(copyImageAttachment);
}

function recentConversationImages(entries) {
  const images = [];
  let totalBytes = 0;
  for (let index = entries.length - 1; index >= 0 && images.length < MAX_IMAGES; index -= 1) {
    const attachments = normalizeStoredImages(entries[index]?.attachments).reverse();
    for (const attachment of attachments) {
      if (images.length >= MAX_IMAGES) break;
      if (totalBytes + attachment.size > MAX_IMAGE_TOTAL_BYTES) continue;
      images.unshift(attachment);
      totalBytes += attachment.size;
    }
  }
  return images;
}

function renderError(text) {
  renderMessage("error", text);
}

function renderFileTransferEvent(event) {
  if (event.type === "upload" && event.status === "selected") {
    renderMessage("system", `已从 workspace 选择上传文件：${event.files.join(", ")}`);
  } else if (event.type === "upload" && event.status === "failed") {
    renderError(`自动选择上传文件失败：${event.error}`);
  } else if (event.type === "download" && event.status === "completed") {
    renderMessage("system", `下载完成：${event.filename} → ${event.workspace}`);
  } else if (event.type === "download" && event.status === "canceled") {
    renderError(`下载已取消：${event.filename}`);
  }
}

function clearRenderedConversation() {
  elements.messages.replaceChildren();
  conversationScroller.reset();
  stepCards.clear();
  elements.emptyState.classList.remove("hidden");
}

async function startNewConversation() {
  if (isTaskBusy()) return;
  clearPendingImages();
  currentConversation = await conversationStore.createConversation();
  await refreshConversationList();
  await refreshWorkspaceUi();
  clearRenderedConversation();
  setStatus(AgentState.IDLE, "新会话");
  elements.taskInput.focus();
}

async function switchConversation() {
  if (isTaskBusy()) return;
  clearPendingImages();
  currentConversation = await conversationStore.setActiveConversation(
    elements.conversationSelect.value,
  );
  await restoreConversation(currentConversation.id);
  await refreshWorkspaceUi();
  setStatus(AgentState.IDLE, "已恢复会话");
}

async function deleteCurrentConversation() {
  if (isTaskBusy() || !currentConversation) return;
  if (!window.confirm(`删除会话“${currentConversation.title}”？此操作无法撤销。`)) return;
  workspaceNoticeConversations.delete(currentConversation.id);
  await conversationStore.deleteConversation(currentConversation.id);
  clearPendingImages();
  currentConversation = await conversationStore.getOrCreateActiveConversation();
  await refreshConversationList();
  await restoreConversation(currentConversation.id);
  await refreshWorkspaceUi();
  setStatus(AgentState.IDLE, "会话已删除");
}

async function refreshConversationList() {
  const conversations = await conversationStore.listConversations();
  elements.conversationSelect.replaceChildren();
  for (const conversation of conversations) {
    const option = document.createElement("option");
    option.value = conversation.id;
    option.textContent = conversation.title;
    option.title = `${conversation.title} · ${formatDate(conversation.updatedAt)}`;
    option.selected = conversation.id === currentConversation?.id;
    elements.conversationSelect.append(option);
  }
}

async function restoreConversation(conversationId) {
  clearRenderedConversation();
  const entries = visibleTranscript(await conversationStore.listEntries(conversationId));
  const hasWorkspaceNotice = entries.some((entry) => (
    entry.kind === "message"
    && entry.role === "system"
    && (entry.messageType === "workspace_ready" || String(entry.text || "").startsWith("文件 workspace 已就绪："))
  ));
  if (hasWorkspaceNotice) workspaceNoticeConversations.add(conversationId);
  else workspaceNoticeConversations.delete(conversationId);
  const visibleEntries = entries.slice(-300);
  if (visibleEntries.length < entries.length) {
    renderMessage("system", `较早的 ${entries.length - visibleEntries.length} 条记录已折叠，但仍保存在本地 transcript 中。`);
  }
  for (const entry of visibleEntries) {
    if (entry.kind === "message") {
      renderMessage(entry.role, entry.text, entry.attachments, {artifacts:entry.artifacts, statistics:entry.statistics, conversationId, runId:entry.runId, stopped:entry.stopped});
    } else if (entry.kind === "step") {
      renderStep({ ...entry, phase: "proposed" });
    } else if (entry.kind === "result") {
      renderStep({ ...entry, phase: entry.phase ?? "executed" });
    }
  }
  if (entries.length === 0) {
    elements.emptyState.classList.remove("hidden");
  }
}

function stepRecord(entry) {
  return {
    kind: "step",
    runId: entry.runId,
    step: entry.step,
    tab: entry.tab,
    viewport: entry.viewport,
    think: entry.think,
    rawResponse: entry.rawResponse,
    rawAction: entry.rawAction,
    action: entry.action,
  };
}

function settingsFromForm() {
  return {
    localMcpUrl: elements.localMcpUrl.value, localMcpToken: elements.localMcpToken.value,
    contextWindow: elements.contextWindow.value, contextOutputTokens: elements.contextOutputTokens.value, contextHeadroomTokens: elements.contextHeadroomTokens.value,
    apiUrl: elements.apiUrl.value,
    model: elements.model.value,
    maxSteps: elements.maxSteps.value,
    temperature: elements.temperature.value,
    apiKey: elements.apiKey.value,
    rememberKey: elements.rememberKey.checked,
    saveActionScreenshots: elements.saveActionScreenshots.checked,
  };
}

async function validateRequiredConfiguration(settings) {
  return missingConfigurationFields(settings);
}

async function announceWorkspaceOnce(conversationId, workspace) {
  if (workspaceNoticeConversations.has(conversationId)) return;
  workspaceNoticeConversations.add(conversationId);
  const text = `文件 workspace 已就绪：${workspace.name}`;
  await conversationStore.appendEntry(conversationId, {
    kind: "message",
    role: "system",
    messageType: "workspace_ready",
    text,
  }).catch((error) => {
    console.warn("Venus could not persist the workspace-ready notice", error);
  });
  renderMessage("system", text);
}

function populateSettings(settings) {
  for (const key of ["localMcpUrl","localMcpToken","contextWindow","contextOutputTokens","contextHeadroomTokens"]) elements[key].value = settings[key] ?? "";
  elements.apiUrl.value = settings.apiUrl ?? "";
  elements.model.value = settings.model ?? "";
  elements.maxSteps.value = String(settings.maxSteps ?? DEFAULT_MAX_STEPS);
  elements.temperature.value = String(settings.temperature ?? DEFAULT_TEMPERATURE);
  elements.apiKey.value = settings.apiKey ?? "";
  elements.rememberKey.checked = Boolean(settings.rememberKey);
  elements.saveActionScreenshots.checked = settings.saveActionScreenshots === true;
  elements.apiUrl.disabled = false;
  elements.model.disabled = false;
  elements.apiKey.disabled = false;
  elements.rememberKey.disabled = false;
}

function displayWorkspace(workspace) {
  workspaceHandle = workspace;
  elements.workspaceLabel.textContent = workspace.path;
  elements.workspaceLabel.title = workspace.path;
  elements.chooseWorkspace.textContent = "测试本地服务";
}
async function chooseWorkspace() {
  if (isTaskBusy()) return;
  try {
    currentSettings = await saveSettings(settingsFromForm());
    const workspace = await runtime.request("workspace", {conversationId: currentConversation.id, settings: currentSettings});
    displayWorkspace(workspace);
    feedback("本地服务连接成功", "success");
  } catch (error) { feedback(error.message, "error"); }
}

async function refreshWorkspaceUi() {
  if (!currentSettings.localMcpUrl || !currentSettings.localMcpToken) {
    workspaceHandle = null;
    elements.workspaceLabel.textContent = "本地服务尚未配置";
    elements.workspaceLabel.title = "";
    return;
  }
  try {
    displayWorkspace(await runtime.request("workspace", { conversationId: currentConversation.id }));
  } catch {
    workspaceHandle = null;
    elements.workspaceLabel.textContent = "Workspace 暂不可用";
  }
}

function setSettingsBusy(busy) {
  elements.saveSettings.disabled = busy;
  elements.testModel.disabled = busy;
}

function feedback(text, kind = "") {
  elements.settingsFeedback.textContent = text;
  elements.settingsFeedback.className = `feedback ${kind}`.trim();
}

function isTaskBusy() {
  return taskRunLocked || Boolean(activeSession?.running);
}

function setRunningUi(running, stoppable = running) {
  elements.runTask.disabled = running;
  elements.stopTask.classList.toggle("hidden", !stoppable);
  elements.taskInput.disabled = running;
  elements.clearChat.disabled = running;
  elements.conversationSelect.disabled = running;
  elements.deleteConversation.disabled = running;
  elements.chooseWorkspace.disabled = running;
  elements.saveActionScreenshots.disabled = running;
  elements.addImage.disabled = running;
  elements.imageInput.disabled = running;
  for (const button of elements.imagePreview.querySelectorAll(".remove-image")) {
    button.disabled = running;
  }
}

function setStatus(state, label) {
  const runningStates = [AgentState.ATTACHING, AgentState.OBSERVING, AgentState.THINKING, AgentState.EXECUTING];
  const className = runningStates.includes(state)
    ? "running"
    : state === AgentState.FINISHED
      ? "success"
      : state === AgentState.WAITING_USER
        ? "warning"
        : state === AgentState.ERROR
          ? "error"
          : "idle";
  elements.statusDot.className = `status-dot ${className}`;
  elements.statusLabel.textContent = label || state;
}

function compactJson(value) {
  const text = JSON.stringify(value, null, 2);
  return text.length <= 1400 ? text : `${text.slice(0, 1400)}\n…`;
}

function compactHost(rawUrl) {
  try {
    return new URL(rawUrl).hostname;
  } catch {
    return "page";
  }
}

function scrollConversationToBottom() {
  conversationScroller.schedule();
}

function formatDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? "" : date.toLocaleString();
}

function makeId() {
  return globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function handleUiError(error) {
  renderError(error?.message ?? String(error));
  setStatus(AgentState.ERROR, "操作失败");
}

function byId(id) {
  const element = document.getElementById(id);
  if (!element) {
    throw new Error(`Missing element #${id}`);
  }
  return element;
}
