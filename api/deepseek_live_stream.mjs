/** Forward upstream live assistant frames; full SDK composition stays intact. */
import { readFileSync } from 'node:fs';
import { createInterface } from 'node:readline';
export const name = 'biggy-harness-live-stream';
export const inject = ['tools'];
export function apply(ctx, config = {}) {
  // Host responses share SDK stdin; the SDK ignores unknown response IDs.
  // Prefixing IDs keeps this direction independent of its own request IDs.
  if (config.hermesToolsManifest) {
    const pending = new Map();
    const input = createInterface({ input: process.stdin, terminal: false });
    let sequence = 0;
    input.on('line', line => {
      let frame;
      try { frame = JSON.parse(line); } catch { return; }
      const waiter = pending.get(frame.id);
      if (!waiter || frame.method) return;
      pending.delete(frame.id);
      if (frame.error) waiter.reject(new Error(frame.error.message));
      else waiter.resolve(frame.result);
    });
    ctx.on('dispose', () => {
      input.close();
      for (const waiter of pending.values()) waiter.reject(new Error('Harness tool bridge closed'));
      pending.clear();
    });
    const definitions = JSON.parse(readFileSync(config.hermesToolsManifest, 'utf8'));
    for (const tool of definitions) {
      ctx.tools.register({
        ...tool, name: `hermes__${tool.name}`,
        description: `Existing Hermes tool: ${tool.description || tool.name}`,
        output: { schema: {type: 'string'}, render: (_args, value) => [{type: 'text', text: value}] },
        execute(args, exec) {
          if (exec.signal.aborted) throw new Error('Cancelled by user');
          const id = `biggy-hermes-${++sequence}`;
          return new Promise((resolve, reject) => {
            pending.set(id, {resolve, reject});
            process.stdout.write(JSON.stringify({jsonrpc: '2.0', id, method: 'biggy.hermes-tool',
              params: {name: tool.name, arguments: args, call_id: exec.callId}}) + '\n');
          });
        }
      });
    }
  }
  ctx.on('agent/assistant-stream', ({agent, frame}) => {
    process.stdout.write(JSON.stringify({
      jsonrpc: '2.0', method: 'biggy.assistant-stream',
      params: {sessionId: agent.session.id, frame}
    }) + '\n');
  }, {global: true});
}
