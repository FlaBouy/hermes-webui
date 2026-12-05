// ROSPIDER pane heartbeat + STOP path (2026-12-05). Runs off the page's main thread on its own rosbridge
// connection, so 3D rendering, mesh loading or a busy service call cannot delay the 5 Hz operator heartbeat
// or a STOP. Messages from the page: {op:'start', url, identity} | {op:'stop', reason} | {op:'end'}.
let ws = null, url = '', identity = '', timer = 0, ended = false, retry = 0, advertised = false;

function send(o) { if (ws && ws.readyState === 1) { ws.send(JSON.stringify(o)); return true; } return false; }

function connect() {
  ws = new WebSocket(url); advertised = false;
  ws.onopen = () => {
    retry = 0;
    send({ op: 'advertise', topic: '/hep/heartbeat', type: 'hephaestus_msgs/msg/Heartbeat' });
    send({ op: 'advertise', topic: '/hep/stop', type: 'std_msgs/msg/String' });
    advertised = true; postMessage({ op: 'link', up: true });
  };
  ws.onclose = () => {
    postMessage({ op: 'link', up: false });
    if (!ended) setTimeout(connect, Math.min(3000, 250 * 2 ** retry++));
  };
}

onmessage = (e) => {
  const m = e.data || {};
  if (m.op === 'start') {
    url = m.url; identity = m.identity; connect();
    timer = setInterval(() => { if (advertised) send({ op: 'publish', topic: '/hep/heartbeat', msg: { identity } }); }, 200);
  } else if (m.op === 'stop') {
    const ok = send({ op: 'publish', topic: '/hep/stop', msg: { data: m.reason || `STOP by ${identity} (GUI)` } });
    postMessage({ op: 'stopped', ok });
  } else if (m.op === 'end') {
    ended = true; clearInterval(timer); try { ws && ws.close(); } catch (_) { /* ignore */ }
    close();
  }
};
