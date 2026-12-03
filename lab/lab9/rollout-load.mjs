import fs from 'node:fs';
import path from 'node:path';

const base = process.env.BOARDY_BASE || 'http://127.0.0.1:18090';
const wsUrl = process.env.BOARDY_WS || base.replace(/^http/, 'ws') + '/api/ws';
const wsReconnectUrl = process.env.BOARDY_WS_RECONNECT || wsUrl;
const duration = Number(process.argv[2] || 75);
const outputPath = process.argv[3] || 'rollout-load.json';
const startedAt = new Date().toISOString();
const results = [];
const releases = {};
const ws = { opens: 0, closes: 0, errors: 0 };
let socket;
let stopped = false;

let firstConnection = true;
function connectWs() {
  if (stopped) return;
  socket = new WebSocket(firstConnection ? wsUrl : wsReconnectUrl);
  firstConnection = false;
  socket.onopen = () => { ws.opens++; };
  socket.onclose = () => {
    ws.closes++;
    if (!stopped) setTimeout(connectWs, 200);
  };
  socket.onerror = () => { ws.errors++; };
}
async function register() {
  let response = await fetch(base + '/register');
  const html = await response.text();
  let cookies = response.headers.getSetCookie().map(x => x.split(';')[0]).join('; ');
  const csrf = html.match(/name="_token"\s+value="([^"]+)"/)?.[1];
  if (!csrf) throw new Error('CSRF not found');
  response = await fetch(base + '/register', {
    method: 'POST', redirect: 'manual',
    headers: { Cookie: cookies, 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ _token: csrf, name: 'Rollout User', email: `rollout-${Date.now()}@example.test`, password: 'secret123' }),
  });
  if (![200, 302, 303].includes(response.status)) throw new Error(`Register: ${response.status}`);
  const jar = new Map(cookies.split('; ').filter(Boolean).map(part => {
    const [key, ...rest] = part.split('=');
    return [key, rest.join('=')];
  }));
  for (const header of response.headers.getSetCookie()) {
    const [pair] = header.split(';');
    const [key, ...rest] = pair.split('=');
    jar.set(key, rest.join('='));
  }
  return [...jar].map(([key, value]) => `${key}=${value}`).join('; ');
}
async function get(path, cookies) {
  const start = performance.now();
  try {
    const response = await fetch(base + path, {
      headers: cookies ? { Cookie: cookies } : {},
      signal: AbortSignal.timeout(10000),
    });
    const text = await response.text();
    const result = { path, status: response.status, ms: performance.now() - start };
    if (path === '/release.txt') {
      const release = text.trim();
      releases[release] = (releases[release] || 0) + 1;
    }
    if (path === '/comments/token' && (response.status !== 200 || !JSON.parse(text).access_token)) {
      result.sessionError = true;
    }
    results.push(result);
  } catch (error) {
    results.push({ path, status: 0, ms: performance.now() - start, error: String(error) });
  }
}
const cookies = await register();
connectWs();
const pending = new Set();
const started = performance.now();
let next = 0;
while (performance.now() - started < duration * 1000) {
  const delay = next * 200 - (performance.now() - started);
  if (delay > 0) await new Promise(resolve => setTimeout(resolve, delay));
  for (const path of ['/', '/api/health', '/api/ads/1/comments', '/release.txt', '/comments/token']) {
    const task = get(path, path === '/comments/token' ? cookies : null).finally(() => pending.delete(task));
    pending.add(task);
  }
  next++;
}
await Promise.all(pending);
stopped = true;
socket?.close();
const percentile = p => {
  const values = results.map(x => x.ms).sort((a, b) => a - b);
  return values.length ? values[Math.min(values.length - 1, Math.ceil(values.length * p) - 1)] : null;
};
const output = {
  startedAt,
  durationSeconds: duration,
  requests: results.length,
  errors: results.filter(x => x.status === 0 || x.status >= 500 || x.sessionError).length,
  statuses: results.reduce((acc, x) => { acc[x.status] = (acc[x.status] || 0) + 1; return acc; }, {}),
  errorsByPath: Object.fromEntries(['/', '/api/health', '/api/ads/1/comments', '/release.txt', '/comments/token'].map(path => [path, results.filter(x => x.path === path && (x.status === 0 || x.status >= 500 || x.sessionError)).length])),
  p50: percentile(.5),
  p95: percentile(.95),
  max: percentile(1),
  releases,
  websocket: { ...ws, initialUrl: wsUrl, reconnectUrl: wsReconnectUrl },
  failedSamples: results.filter(x => x.status === 0 || x.status >= 500 || x.sessionError).slice(0, 20),
};
fs.mkdirSync(path.dirname(path.resolve(outputPath)), { recursive: true });
fs.writeFileSync(outputPath, JSON.stringify(output, null, 2));
console.log(JSON.stringify(output, null, 2));
if (output.errors) process.exitCode = 1;
