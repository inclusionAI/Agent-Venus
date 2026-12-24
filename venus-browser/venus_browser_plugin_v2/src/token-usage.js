// User-supplied DeepSeek Flash prices, CNY per million tokens.
// Weekday/time schedule only: holidays and make-up workdays are not consulted.
export const TOKEN_PRICES = Object.freeze({
  offPeak: Object.freeze({hit: 0.02, miss: 1, output: 4}),
  peak: Object.freeze({hit: 0.04, miss: 2, output: 8}),
});

const count = value => Number.isSafeInteger(value) && value >= 0 ? value : null;
export function normalizeUsage(usage = {}) {
  usage ||= {};
  let input = count(usage.prompt_tokens);
  let hit = count(usage.prompt_cache_hit_tokens) ?? count(usage.prompt_tokens_details?.cached_tokens);
  let miss = count(usage.prompt_cache_miss_tokens);
  if (input === null && hit !== null && miss !== null) input = hit + miss;
  if (input !== null) {
    if (hit === null && miss !== null && miss <= input) hit = input - miss;
    if (miss === null && hit !== null && hit <= input) miss = input - hit;
    if (hit !== null && miss !== null && hit + miss !== input) hit = miss = null;
    if ((hit ?? 0) > input || (miss ?? 0) > input) hit = miss = null;
  }
  return {input, hit, miss, output: count(usage.completion_tokens),
    unknownCache: input === null ? 0 : input - (hit ?? 0) - (miss ?? 0)};
}

export function pricePeriod(requestedAt) {
  const date = new Date(new Date(requestedAt).getTime() + 8 * 60 * 60 * 1000);
  if (!Number.isFinite(date.getTime())) throw new Error('Invalid model request timestamp');
  const day = date.getUTCDay(), minute = date.getUTCHours() * 60 + date.getUTCMinutes();
  return day >= 1 && day <= 5 && ((minute >= 540 && minute < 720) || (minute >= 840 && minute < 1080))
    ? 'peak' : 'offPeak';
}

function emptyBucket() {
  return {requests: 0, input: 0, hit: 0, miss: 0, unknownCache: 0, output: 0, missingInput: 0, missingOutput: 0};
}
export function emptyUsage() {
  return {version: 1, peak: emptyBucket(), offPeak: emptyBucket()};
}
export function addUsage(summary, rawUsage, requestedAt) {
  const usage = normalizeUsage(rawUsage), bucket = summary[pricePeriod(requestedAt)];
  bucket.requests++;
  for (const key of ['input', 'hit', 'miss', 'unknownCache', 'output']) bucket[key] += usage[key] ?? 0;
  if (usage.input === null) bucket.missingInput++;
  if (usage.output === null) bucket.missingOutput++;
  return summary;
}
export function usageTotals(summary = emptyUsage()) {
  const total = emptyBucket();
  for (const bucket of [summary.peak, summary.offPeak]) {
    for (const key of Object.keys(total)) total[key] += bucket[key];
  }
  return total;
}
export function usageCost(summary = emptyUsage()) {
  let minimum = 0, maximum = 0;
  for (const period of ['peak', 'offPeak']) {
    const b = summary[period], p = TOKEN_PRICES[period];
    const known = b.hit * p.hit + b.miss * p.miss + b.output * p.output;
    minimum += (known + b.unknownCache * p.hit) / 1_000_000;
    maximum += (known + b.unknownCache * p.miss) / 1_000_000;
  }
  const totals = usageTotals(summary);
  return {minimum, maximum, incomplete: totals.missingInput > 0 || totals.missingOutput > 0};
}

const number = value => value.toLocaleString('en-US');
const money = value => `¥${value.toFixed(6)}`;
const hasUsage = totals => totals.requests > totals.missingInput || totals.requests > totals.missingOutput
  || totals.hit > 0 || totals.miss > 0;
function usageLines(title, summary) {
  const totals = usageTotals(summary);
  if (!totals.requests) return `${title}：暂无已记录的 API 用量`;
  if (!hasUsage(totals)) return `${title}：未获取到 token 用量，无法估算成本。`;
  const cost = usageCost(summary);
  const cacheNote = totals.unknownCache || totals.missingInput ? '（已知部分）' : '';
  const lines = [title,
    `输入（缓存命中）：${number(totals.hit)} token${cacheNote}`,
    `输入（缓存未命中）：${number(totals.miss)} token${cacheNote}`,
    `输出：${number(totals.output)} token${totals.missingOutput ? '（已知部分）' : ''}`];
  if (totals.unknownCache) lines.push(`输入（缓存状态未提供）：${number(totals.unknownCache)} token`);
  const amount = totals.unknownCache ? `${money(cost.minimum)} – ${money(cost.maximum)}` : money(cost.minimum);
  lines.push(`${cost.incomplete ? '已知用量预估成本' : '预估总成本'}：${amount}`);
  if (cost.incomplete) lines.push('部分请求未返回完整用量，无法结算完整成本。');
  return lines.join('\n');
}
export function formatTokenStatistics({usage = emptyUsage(), totalUsage, contextTokens = null, historyIncomplete = false} = {}) {
  if (!hasUsage(usageTotals(usage)) && (!totalUsage || !hasUsage(usageTotals(totalUsage)))) {
    return [contextTokens == null ? '' : `当前上下文 token：${number(contextTokens)}`,
      '未获取到 token 用量，无法估算成本。'].filter(Boolean).join('\n');
  }
  const sections = [usageLines('本次任务', usage)];
  if (totalUsage) sections.push(usageLines(historyIncomplete ? '会话累计（自启用统计起）' : '会话累计', totalUsage));
  if (contextTokens != null) sections.push(`当前上下文 token：${number(contextTokens)}`);
  sections.push('按 DeepSeek Flash 费率估算（元／百万 token）：\n'
    + '空闲：命中 0.02 / 未命中 1 / 输出 4；高峰：命中 0.04 / 未命中 2 / 输出 8。\n'
    + '按请求开始的北京时间计费；周一至周五 9–12 点、14–18 点为高峰，其余为空闲，不考虑节假日。');
  return sections.join('\n\n');
}
