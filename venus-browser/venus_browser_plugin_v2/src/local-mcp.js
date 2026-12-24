export function localEndpoint(value = 'ws://127.0.0.1:38765/mcp') {
  const url = new URL(value);
  if (url.protocol !== 'ws:' || !['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname) || url.username || url.password || url.search || url.hash || url.pathname !== '/mcp') throw new Error('本地服务地址必须是 ws://127.0.0.1:端口/mcp');
  return url.href;
}

// MCP 2025-11-25 with a custom WebSocket transport and Venus CDP extensions.
export class LocalMcpClient {
  constructor(settings = {}, bridge = null, signal = null) {
    this.settings = settings; this.bridge = bridge; this.signal = signal;
    this.pending = new Map(); this.sequence = 0;
    this.abort = () => this.close(signal.reason || new Error('Stopped'));
    signal?.addEventListener('abort', this.abort, {once: true});
  }
  async connect() {
    if (this.closedReason) throw this.closedReason;
    if (this.ready) return this;
    if (this.connecting) return this.connecting;
    this.connecting = this.open().catch(error => { this.close(error); throw error; });
    return this.connecting;
  }
  async open() {
    this.signal?.throwIfAborted();
    if (!this.settings.localMcpToken) throw new Error('请先运行本地服务，并在设置中填写连接密钥');
    const socket = this.socket = new WebSocket(localEndpoint(this.settings.localMcpUrl));
    socket.addEventListener('message', event => this.receive(event).catch(error => this.close(error)));
    socket.addEventListener('close', () => this.close(new Error('本地服务连接已断开；已执行的操作可能已生效，请检查后再重试')));
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => { reject(new Error('本地服务连接超时，请启动 venus-mcp')); socket.close(); }, 5000);
      socket.addEventListener('open', () => {clearTimeout(timer); resolve();}, {once: true});
      socket.addEventListener('error', () => {clearTimeout(timer); reject(new Error('无法连接本地服务，请启动服务，并核对设置中的地址与启动终端显示的地址一致'));}, {once: true});
      socket.addEventListener('close', () => {clearTimeout(timer); reject(new Error('本地服务已断开'));}, {once: true});
    });
    this.signal?.throwIfAborted();
    const initialized = await this.request('initialize', {protocolVersion: '2025-11-25', capabilities: {experimental: {'venus/cdp': {}}}, clientInfo: {name: 'venus-chrome', version: '2.0.0'}, _meta: {'venus/token': this.settings.localMcpToken}}, 10000);
    if (initialized.protocolVersion !== '2025-11-25') throw new Error('不支持的本地 MCP 协议版本，请更新插件或服务');
    this.send({method: 'notifications/initialized'});
    this.remove = this.bridge?.onEvent((event, params) => {
      // Response-stage interception belongs to the extension download adapter.
      if(params.method==='Fetch.requestPaused'&&(params.params?.responseStatusCode!==undefined||params.params?.responseErrorReason))return;
      if (event === 'cdp_event' && this.ready) this.send({method: 'venus/cdp_event', params});
    });
    this.ready = true;
    this.heartbeat = setInterval(() => this.request('ping', {}, 10000).catch(error => this.close(error)), 20000);
    return this;
  }
  send(message) { this.socket.send(JSON.stringify({jsonrpc: '2.0', ...message})); }
  request(method, params = {}, timeout = 135000) {
    this.signal?.throwIfAborted();
    const id = ++this.sequence;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        try {this.send({method: 'notifications/cancelled', params: {requestId: id, reason: 'Client timeout'}});} catch {}
        reject(new Error('本地操作超时，可能已部分执行，请检查后再重试'));
      }, timeout);
      this.pending.set(id, {resolve, reject, timer});
      try { this.send({id, method, params}); }
      catch (error) { clearTimeout(timer); this.pending.delete(id); reject(error); }
    });
  }
  async receive(event) {
    const message = JSON.parse(event.data);
    if (message.jsonrpc !== '2.0') throw new Error('Invalid MCP response');
    if (message.method && message.id != null) {
      try {
        if (!this.bridge) throw new Error('No browser attached');
        let result;
        if (message.method === 'venus/cdp') result = await this.bridge.request('harness_cdp', message.params, 65000);
        else if (message.method === 'venus/cdp_reset') result = await this.bridge.request('harness_cdp_reset');
        else throw new Error('Unsupported reverse method');
        this.send({id: message.id, result});
      } catch (error) { this.send({id: message.id, error: {code: -32000, message: error.message}}); }
      return;
    }
    const call = this.pending.get(message.id);
    if (!call) return;
    this.pending.delete(message.id); clearTimeout(call.timer);
    message.error ? call.reject(new Error(message.error.message)) : call.resolve(message.result);
  }
  async tool(name, args, conversationId, targetId) {
    await this.connect();
    const result = await this.request('tools/call', {name, arguments: args, _meta: {conversationId, targetId}});
    if (result.isError) throw new Error((result.structuredContent?.error ? result.structuredContent.error + (result.structuredContent.logs ? '\n'+result.structuredContent.logs : '') : '') || result.content?.map(c => c.text || '').join('\n') || 'Local tool failed');
    return result.structuredContent ?? JSON.parse(result.content[0].text);
  }
  async workspace(conversationId, operation, params = {}, timeout = 135000) {
    await this.connect();
    return this.request('venus/workspace', {conversationId, operation, ...params}, timeout);
  }
  close(reason = new Error('Local service closed')) {
    this.closedReason ||= reason;
    this.ready = false; clearInterval(this.heartbeat); this.remove?.(); this.remove = null;
    this.signal?.removeEventListener('abort', this.abort);
    for (const [id, call] of this.pending) {
      try {this.send({method: 'notifications/cancelled', params: {requestId: id, reason: reason.message}});} catch {}
      clearTimeout(call.timer); call.reject(reason);
    }
    this.pending.clear();
    const socket = this.socket; this.socket = null;
    if (socket && socket.readyState < 2) socket.close();
  }
}
