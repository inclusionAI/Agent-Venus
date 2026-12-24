import { localEndpoint } from './local-mcp.js';
import { DEFAULT_CONTEXT_WINDOW, DEFAULT_OUTPUT_TOKENS } from './context-budget.js';
export const DEFAULT_MAX_STEPS = 15;
export const DEFAULT_TEMPERATURE = 0.5;
export function normalizeApiEndpoint(input) {
  const url = new URL(String(input || '').trim());
  if (!['http:', 'https:'].includes(url.protocol)) throw new Error('API URL 必须使用 HTTP/HTTPS');
  url.hash = ''; url.search = '';
  url.pathname = url.pathname.replace(/\/+$/, '');
  if (!url.pathname.endsWith('/chat/completions')) url.pathname += '/chat/completions';
  return url.href;
}
export function normalizeMaxSteps(value = DEFAULT_MAX_STEPS) {
  const n = Number(value);
  if (!Number.isInteger(n) || n < 1 || n > 500) throw new Error('最大步数必须是 1 到 500 之间的整数');
  return n;
}
export function normalizeTemperature(value = DEFAULT_TEMPERATURE) {
  const n = Number(value);
  if (!Number.isFinite(n) || n < 0 || n > 2) throw new Error('Temperature 必须是 0 到 2 之间的数字');
  return n;
}
// Host permissions already cover HTTP(S) model endpoints.
export async function requestApiPermission(url) { normalizeApiEndpoint(url); return true; }
export async function hasApiPermission(url) { normalizeApiEndpoint(url); return true; }
async function loadModelDefaults() {
  try {
    const response = await fetch(chrome.runtime.getURL('config/model-defaults.local.json'), { cache: 'no-store' });
    if (!response.ok) return {};
    const data = await response.json();
    return Object.fromEntries(['api_url', 'api_key', 'model'].map(key =>
      [key, typeof data?.[key] === 'string' ? data[key].trim() : '']));
  } catch { return {}; }
}

export async function loadSettings() {
  const [local, session, defaults] = await Promise.all([
    chrome.storage.local.get(['apiUrl', 'model', 'apiKey', 'rememberKey', 'maxSteps', 'temperature', 'saveActionScreenshots', 'localMcpUrl', 'localMcpToken', 'contextWindow', 'contextOutputTokens', 'contextHeadroomTokens']),
    chrome.storage.session.get(['apiKey']),
    loadModelDefaults(),
  ]);

  const apiUrl = local.apiUrl || defaults.api_url || '';
  // Never fill the configured default credential into a different saved endpoint.
  let sameEndpoint = false;
  try { sameEndpoint = normalizeApiEndpoint(apiUrl) === normalizeApiEndpoint(defaults.api_url); } catch {}
  return {
    localMcpUrl: local.localMcpUrl || 'ws://127.0.0.1:38765/mcp', localMcpToken: local.localMcpToken || '',
    // Older versions stored null by default. An explicitly cleared field now persists as ''.
    contextWindow: local.contextWindow === '' ? null : local.contextWindow ?? DEFAULT_CONTEXT_WINDOW,
    contextOutputTokens: local.contextOutputTokens ?? DEFAULT_OUTPUT_TOKENS, contextHeadroomTokens: local.contextHeadroomTokens ?? 65536,
    apiUrl, model: local.model || defaults.model || '',
    apiKey: [session.apiKey, local.apiKey].find(key => key && key !== '__runtime__')
      || (sameEndpoint ? defaults.api_key : '') || '',
    rememberKey: Boolean(local.rememberKey),
    saveActionScreenshots: local.saveActionScreenshots === true,
    maxSteps: local.maxSteps || DEFAULT_MAX_STEPS,
    temperature: local.temperature ?? DEFAULT_TEMPERATURE,
  };
}
export async function saveSettings(settings) {
  const { contextWindow = DEFAULT_CONTEXT_WINDOW } = settings;
  const result = { localMcpUrl: localEndpoint(settings.localMcpUrl), localMcpToken: String(settings.localMcpToken || '').trim(),
    contextWindow: contextWindow === null || contextWindow === '' ? null : Number(contextWindow),
    contextOutputTokens: Number(settings.contextOutputTokens ?? DEFAULT_OUTPUT_TOKENS), contextHeadroomTokens: Number(settings.contextHeadroomTokens ?? 65536),
    apiUrl: normalizeApiEndpoint(settings.apiUrl), model: String(settings.model).trim(),
    apiKey: String(settings.apiKey || ''), rememberKey: Boolean(settings.rememberKey),
    saveActionScreenshots: settings.saveActionScreenshots === true,
    maxSteps: normalizeMaxSteps(settings.maxSteps), temperature: normalizeTemperature(settings.temperature) };
  if ((result.contextWindow !== null && (!Number.isInteger(result.contextWindow) || result.contextWindow < 1)) || !Number.isInteger(result.contextOutputTokens) || result.contextOutputTokens < 1 || !Number.isInteger(result.contextHeadroomTokens) || result.contextHeadroomTokens < 0 || (result.contextWindow !== null && result.contextWindow <= result.contextOutputTokens + result.contextHeadroomTokens)) throw new Error('上下文窗口必须大于输出预算与预留 token 之和');
  const { apiKey, ...stored } = result;
  await chrome.storage.local.set({ ...stored, contextWindow: result.contextWindow ?? '' });
  await chrome.storage.session.set({ apiKey });
  if (result.rememberKey && apiKey !== '__runtime__') await chrome.storage.local.set({ apiKey });
  else await chrome.storage.local.remove('apiKey');
  return result;
}
