import fs from 'node:fs';
import crypto from 'node:crypto';
import path from 'node:path';

export function memoryReadError(tool, response) {
  const info = response.structuredContent || {};
  if (info.error_code === 'MEMORY_OWNER_TYPE_MISMATCH') {
    return new Error(`${tool}: MEMORY_OWNER_TYPE_MISMATCH. owner=agent accepts case, skill, profile (default case); owner=user accepts episode, atomic_fact, foresight, reflection, profile (default episode). Correct the arguments and retry.`);
  }
  // Never echo arbitrary server text, stored content, credentials or traceback bodies.
  const type = typeof info.error_type === 'string' && /^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(info.error_type) ? info.error_type : 'UnknownError';
  return new Error(`${tool}: Protea MCP read failed (${type}); check arguments and service configuration. This response alone does not establish a connection failure.`);
}

export function normalize(messages) {
  const rows = [];
  for (const m of messages) {
    if (m.role === 'user') rows.push({role: 'user', content: typeof m.content === 'string' ? m.content : (m.content || []).filter(x => x.type === 'text').map(x => x.text).join('\n')});
    if (m.role === 'assistant') {
      const parts = typeof m.content === 'string' ? [{type: 'text', text: m.content}] : m.content || [];
      const calls = parts.filter(x => x.type === 'toolCall').map(x => ({id: x.id, type: 'function', function: {name: x.name, arguments: JSON.stringify(x.arguments)}}));
      const content = parts.filter(x => x.type === 'text').map(x => x.text).join('\n');
      if (content || calls.length) rows.push({role: 'assistant', content, ...(calls.length ? {tool_calls: calls} : {})});
    }
    if (m.role === 'toolResult') rows.push({role: 'tool', tool_call_id: m.toolCallId, content: JSON.stringify(m.content)});
  }
  return rows;
}

export async function connect(config) {
  const {Client} = await import('@modelcontextprotocol/sdk/client/index.js');
  const {StdioClientTransport} = await import('@modelcontextprotocol/sdk/client/stdio.js');
  const transport = new StdioClientTransport({command: config.command, args: config.args || [], env: {...process.env, ...config.env}, stderr: 'inherit'});
  const client = new Client({name: 'pi-protea', version: '0.1.0'});
  try { await client.connect(transport); return client; }
  catch (error) { await client.close().catch(() => {}); throw error; }
}

// Only cut at boundaries with complete tool-call/result groups.
export function nextBatch(rows) {
  const pending = new Set();
  const seen = new Set();
  let boundary = 0;
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    if (row.role !== 'tool' && pending.size) throw Error('Incomplete tool group before next message');
    for (const call of row.tool_calls || []) {
      if (!call.id || seen.has(call.id)) throw Error('Duplicate or missing tool-call ID');
      seen.add(call.id); pending.add(call.id);
    }
    if (row.role === 'tool' && !pending.delete(row.tool_call_id)) throw Error('Orphan tool result');
    // Conservative headroom for Python JSON formatting and argument normalization.
    if (i >= 500 || Buffer.byteLength(JSON.stringify(rows.slice(0, i + 1))) > 450000) {
      if (!boundary) throw Error('One message/tool group exceeds MCP input limits');
      return rows.slice(0, boundary);
    }
    if (!pending.size) boundary = i + 1;
  }
  return rows.slice(0, boundary);
}

export async function registerMemory(pi, cfg, client) {
  let state = {version: 1, rows: [], inFlight: null};
  let pendingPath, lockPath, lockFd, active = false, queue = Promise.resolve();
  const log = event => {
    if (!cfg.receipts) return;
    try { fs.appendFileSync(cfg.receipts, JSON.stringify({at: Date.now(), ...event}) + '\n', {mode: 0o600}); }
    catch (error) { console.error('[pi-protea] receipt log failed:', error.message); }
  };
  const persist = () => {
    if (!pendingPath) return;
    const tmp = pendingPath + '.tmp';
    const fd = fs.openSync(tmp, 'w', 0o600);
    try { fs.writeFileSync(fd, JSON.stringify(state)); fs.fsyncSync(fd); } finally { fs.closeSync(fd); }
    fs.renameSync(tmp, pendingPath);
    const parent = fs.openSync(path.dirname(pendingPath), 'r');
    try { fs.fsyncSync(parent); } finally { fs.closeSync(parent); }
  };
  const release = () => {
    if (lockFd !== undefined) { fs.closeSync(lockFd); lockFd = undefined; fs.unlinkSync(lockPath); }
  };
  pi.on('session_start', (_event, ctx) => {
    if (active) throw Error('Pi memory session already initialized');
    const session = ctx.sessionManager.getSessionFile() || crypto.randomUUID();
    // Bind restored messages to both the Pi session and the configured MCP destination.
    const key = crypto.createHash('sha256').update(JSON.stringify([session, cfg.mcp || {}])).digest('hex');
    pendingPath = cfg.receipts ? cfg.receipts + '.' + key + '.pending.json' : null;
    if (pendingPath) {
      lockPath = pendingPath + '.lock';
      try { lockFd = fs.openSync(lockPath, 'wx', 0o600); }
      catch { throw Error('Memory session is locked; inspect the existing writer before removing its lock'); }
      try {
        if (fs.existsSync(pendingPath)) {
          state = JSON.parse(fs.readFileSync(pendingPath, 'utf8'));
          if (state.version !== 1 || !Array.isArray(state.rows)) throw Error('Invalid memory checkpoint');
        }
      } catch (error) { release(); throw error; }
    }
    active = true;
    if (state.inFlight) log({kind: 'reconciliation_required', batch: state.inFlight, pendingPath});
  });
  const listing = await client.listTools();
  const names = ['recall_agent_experience', 'get_memory', 'list_memories', 'search_memory'];
  for (const tool of listing.tools.filter(t => names.includes(t.name))) {
    pi.registerTool({name: 'protea_' + tool.name, label: 'Protea ' + tool.name, description: tool.description, parameters: tool.inputSchema,
      execute: async (id, args) => {
        const response = await client.callTool({name: tool.name, arguments: args}, undefined, {timeout: 180000});
        log({kind: 'recall', tool: tool.name});
        if (response.isError) throw memoryReadError(tool.name, response);
        return {content: response.content, details: response.structuredContent || {}};
      }});
  }
  pi.on('message_end', event => {
    if (!active) throw Error('Memory session has not started');
    // Never persist raw assistant events containing reasoning blocks.
    state.rows.push(...normalize([event.message]));
    persist();
  });
  const flush = () => {
    const next = queue.then(async () => {
      if (!active) throw Error('Memory session has not started');
      if (state.inFlight) throw Error('Previous write outcome requires reconciliation; refusing automatic resubmission');
      while (state.rows.length) {
        const batch = nextBatch(state.rows);
        if (!batch.length) return; // A still-running tool group is not a valid checkpoint.
        state.inFlight = {id: crypto.randomUUID(), count: batch.length, sha256: crypto.createHash('sha256').update(JSON.stringify(batch)).digest('hex')};
        // Write intent before dispatch. A crash or lost response must never cause a blind retry.
        persist();
        try {
          const response = await client.callTool({name: 'record_trajectory', arguments: {messages: batch, wait: true}}, undefined, {timeout: 900000});
          const payload = response.structuredContent || {};
          const result = payload.result || payload;
          if (response.isError || result.status !== 'completed') {
            log({kind: 'checkpoint_unresolved', batch: state.inFlight, response});
            throw Error('Checkpoint did not complete; inspect the server receipt before retrying');
          }
          const previous = state;
          state = {version: 1, rows: state.rows.slice(batch.length), inFlight: null};
          try { persist(); } catch (error) { state = previous; throw error; }
          log({kind: 'checkpoint', batch: previous.inFlight, response});
        } catch (error) {
          log({kind: 'checkpoint_failure', batch: state.inFlight, error: String(error)});
          throw error;
        }
      }
    });
    queue = next.catch(() => {});
    return next;
  };
  if (cfg.autoRecord !== false) pi.on('agent_settled', async () => {
    try { await flush(); } catch (error) { console.error('[pi-protea]', error.message); }
  });
  pi.registerCommand('protea-save', {description: 'Save complete observed conversation groups to Protea', handler: flush});
  pi.on('session_shutdown', async () => {
    await queue;
    try { await client.close(); } finally { release(); active = false; }
  });
}

export default async function(pi) {
  const configPath = process.env.PROTEA_PI_CONFIG;
  if (!configPath) throw Error('Set PROTEA_PI_CONFIG to the plugin configuration');
  const cfg = JSON.parse(fs.readFileSync(configPath, 'utf8'));
  if (!cfg.memory) return;
  const client = await connect(cfg.mcp);
  try { await registerMemory(pi, cfg, client); }
  catch (error) { await client.close().catch(() => {}); throw error; }
}
