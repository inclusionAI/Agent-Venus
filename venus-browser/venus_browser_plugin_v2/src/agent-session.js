import { browserPlatform } from './runtime-platform.js';
import { runtime as defaultRuntime } from './runtime-client.js';
import { emptyUsage, normalizeUsage, usageTotals } from './token-usage.js';
export const AgentState = Object.freeze({
  IDLE: 'idle', ATTACHING: 'attaching', OBSERVING: 'observing', THINKING: 'thinking',
  EXECUTING: 'executing', WAITING_USER: 'waiting_user', FINISHED: 'finished', STOPPED: 'stopped', ERROR: 'error',
});
export function isSkippedStep(entry) {
  return entry.phase==='skipped' || entry.result?.status==='skipped' || /^Not executed:/.test(entry.result?.error || '');
}

// Older transcripts saved proposals separately from their results. Filter
// both halves before the side panel applies its history limit.
export function visibleTranscript(entries) {
  const key=entry=>JSON.stringify([entry.runId,String(entry.step)]);
  const skipped=new Set(entries.filter(entry=>entry.kind==='result' && isSkippedStep(entry)).map(key));
  return entries.filter(entry=>!['step','result'].includes(entry.kind) || !skipped.has(key(entry)));
}
export function skillStepSummary(name,result) {
  if(name==='skill.search') {
    const groups=result?.products?.[0]?.value;
    if(!Array.isArray(groups)||groups.some(group=>!Array.isArray(group?.matches)))return;
    const hits=new Map(groups.flatMap(group=>group.matches.map(item=>[item.id,item.title])));
    return [`搜索技能库 · ${groups.map(group=>group.query).join('、')} · 命中 ${hits.size} 条经验`,...hits.values()].join('\n');
  }
  if(name==='task.load_skills'&&result?.metadata?.site_skills) {
    const items=result.metadata.site_skills;
    return items.length?['已加载技能',...items.map(item=>'✓ '+(item.title||item.site+'/'+item.selected[0]))].join('\n'):'所选技能已加载，无需重复加载';
  }
}

// Presentation adapter: the extension harness orchestrates browser and local MCP tools.
export class AgentSession {
  constructor(options) {
    Object.assign(this, { onState() {}, onStep() {}, onThink() {}, onFinal() {}, onAttached() {},
      previousCompletionTokens: 0, taskImages: [], ...options });
    this.runtime = options.runtime || defaultRuntime;
    this.running = false;
    this.outputTokens = this.promptTokens = this.contextTokens = 0;
    this.hasPromptTokenUsage = this.hasOutputTokenUsage = false;
    this.usage = emptyUsage();
    this.totalUsage = null;
    this.hasDetailedUsage = false;
    this.artifacts = null;
    this.runHistory = [];
    this.entries = new Map();
    this.queue = Promise.resolve();
  }
  state(state, label) {
    this.onState({ state, label });
    // Keep initial page feedback current until the model supplies its own thought.
    if (!this.think && [AgentState.ATTACHING, AgentState.OBSERVING, AgentState.THINKING].includes(state)) {
      this.browser.updateControl?.({ think: label })?.catch(() => {});
    }
  }
  async run(task) {
    if (this.running) throw new Error('已有任务正在运行');
    this.running = true;
    this.stopping = false;
    const completion = new Promise((resolve, reject) => { this.resolve = resolve; this.reject = reject; });
    completion.catch(() => {});
    const remove = this.runtime.onEvent((event) => {
      if (event.event !== 'disconnected' && event.runId !== this.runId) return;
      this.queue = this.queue.then(() => this.handle(event)).catch((error) => this.reject(error));
    });
    try {
      this.state(AgentState.ATTACHING, '正在查看当前页面…');
      if (this.stopping) return;
      const tab = await this.browser.attachCurrentTab(task);
      if (this.stopping) return;
      this.onAttached(tab);
      await this.runtime.request('start', {
        task, runId: this.runId, conversationId: this.conversationId,
        targetId: tab.targetId, settings: this.settings, images: this.taskImages,
        platform: browserPlatform(),
      });
      if (this.stopping) await this.runtime.request('stop');
      else this.state(AgentState.OBSERVING, '正在查看当前页面…');
      await completion;
      await this.queue;
    } catch (error) {
      if (!this.stopping) {
        const interrupted=error.code==='BROWSER_CONTROL_LOST';
        this.state(interrupted?AgentState.STOPPED:AgentState.ERROR, interrupted?'已停止':'运行出错');
        await this.runtime.request('stop').catch(() => {});
        throw error;
      }
    } finally {
      remove(); this.running = false;
      await this.browser.detach();
    }
  }
  async handle(message) {
    if (message.event === 'disconnected') throw new Error('插件运行时已断开，任务已停止');
    if (message.event === 'error') throw Object.assign(new Error(message.payload.message),{code:message.payload.code});
    if (message.event === 'stopped') { this.state(AgentState.STOPPED,'已停止'); this.resolve(); return; }
    if (message.event === 'result') {
      const result = message.payload;
      this.artifacts = result.artifacts || this.artifacts;
      if (result.usage) {
        this.usage = result.usage;
        this.totalUsage = result.total_usage;
        this.historyIncomplete = result.history_incomplete;
        const totals = usageTotals(this.usage);
        this.promptTokens = totals.input;
        this.outputTokens = totals.output;
        this.hasPromptTokenUsage = totals.requests > totals.missingInput;
        this.hasOutputTokenUsage = totals.requests > totals.missingOutput;
      } else {
        this.outputTokens = result.total_completion_tokens || 0;
        this.promptTokens = result.total_prompt_tokens || 0;
        this.hasOutputTokenUsage = this.hasPromptTokenUsage = true;
      }
      if (result.status === 'failed' || result._failed || result.status === 'skipped') throw new Error(result.error || 'Harness task did not complete');
      const type = result.status === 'waiting_user' ? 'call_user' : 'finished';
      this.state(type === 'finished' ? AgentState.FINISHED : AgentState.WAITING_USER, type === 'finished' ? '任务完成' : '等待用户');
      await this.onFinal({ type, content: result.final_result_response || this.terminalContent || '',
        outputTokens: this.outputTokens, contextTokens: this.hasPromptTokenUsage ? this.contextTokens : null,
        usage: this.usage, totalUsage: this.totalUsage, historyIncomplete: this.historyIncomplete, artifacts: this.artifacts });
      this.resolve(); return;
    }
    if (message.event !== 'harness_event') return;
    const { event_type: type, step, payload } = message.payload;
    if (type === 'artifacts.collected') {
      this.artifacts = payload;
    } else if (type === 'observation.captured') {
      this.tab = { url: payload.url, title: payload.title };
      this.state(AgentState.OBSERVING, `正在观察页面 · ${step}`);
    } else if (type === 'context.compiled') {
      this.state(AgentState.THINKING, `正在请求模型 · ${step}`);
    } else if (type === 'model.retry' && payload.reason === 'skill_search') {
      this.state(AgentState.THINKING, `首步计划或技能搜索不符合要求，正在重试（第 ${payload.attempt}/${payload.limit} 次请求）`);
    } else if (type === 'model.retry' && payload.reason === 'length') {
      this.state(AgentState.THINKING, `第 ${step} 步输出被截断，正在重试（第 ${payload.attempt}/${payload.limit} 次请求）`);
    } else if (type === 'model.usage' || type === 'usage.restored') {
      this.hasDetailedUsage = true;
      this.usage = payload.run_usage;
      this.totalUsage = payload.total_usage;
      this.historyIncomplete = payload.history_incomplete;
      const normalized = normalizeUsage(payload.usage), totals = usageTotals(this.usage);
      this.contextTokens = normalized.input;
      this.hasPromptTokenUsage ||= normalized.input !== null;
      this.hasOutputTokenUsage ||= normalized.output !== null;
      this.promptTokens = totals.input;
      this.outputTokens = totals.output;
    } else if (type === 'model.response') {
      this.think = payload.content || '';
      if (!this.hasDetailedUsage) {
        this.contextTokens = payload.prompt_tokens || 0;
        this.hasPromptTokenUsage = this.hasOutputTokenUsage = true;
        this.promptTokens += payload.prompt_tokens || 0;
        this.outputTokens += payload.completion_tokens || 0;
      }
      this.onThink({ think: this.think });
    } else if (type === 'action.proposed') {
      // Keep skipped calls in the runtime journal without flashing a pending card.
      if(payload.skipped)return;
      const index = payload.call_index ?? 0;
      const entry = {
        runId: this.runId, step: `${step}.${index + 1}`, harnessStep: step, callIndex: index,
        toolCallId: payload.tool_call_id, at: new Date().toISOString(), tab: this.tab,
        think: this.think || payload.thought || '', rawResponse: this.think || '',
        rawAction: payload.kind==='browser.snapshot'&&!payload.args?.ref
          ? 'browser.snapshot()' : `${payload.kind}(${JSON.stringify(payload.args)})`,
        action: { name: payload.kind, args: payload.args }, phase: 'proposed',
      };
      this.entries.set(`${step}:${index}`, entry); this.runHistory.push(entry);
      this.state(AgentState.EXECUTING, `正在执行 ${payload.kind}`);
      await this.onStep(entry);
    } else if (type === 'action.completed' || type === 'action.failed' || type === 'action.skipped') {
      const entry = this.entries.get(`${step}:${payload.call_index ?? 0}`);
      if (!entry) return;
      const terminal = payload.ok && ['task.finish', 'task.call_user'].includes(payload.action_kind);
      if (payload.action_kind==='browser.snapshot' && payload.execution_result?.metadata?.snapshot_ref===null) {
        entry.action.args = {};
        entry.rawAction = 'browser.snapshot()';
      }
      entry.result = payload.execution_result;
      entry.phase = payload.execution_result?.status === 'skipped' ? 'skipped' : terminal ? 'terminal' : payload.ok ? 'executed' : 'failed';
      if (terminal) this.terminalContent = payload.final_answer || payload.action_args?.content || '';
      await this.onStep(entry);
    }
  }
  async stop() {
    this.stopping = true;
    try { if (this.running) await this.runtime.request('stop'); }
    finally {
      await this.queue;
      await this.browser.detach(); this.resolve?.();
      this.state(AgentState.STOPPED, '已停止');
    }
  }
}
