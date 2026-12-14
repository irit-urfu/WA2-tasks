import fs from 'node:fs';
import path from 'node:path';

const base = process.env.BOARDY_BASE || 'http://127.0.0.1:18090';
const wsUrl = process.env.BOARDY_WS || base.replace(/^http/, 'ws') + '/api/ws';
const outputPath = process.argv[2] || 'e2e-result.json';
const report = [];
function check(name, ok, detail) {
  report.push({ name, ok, detail });
  console.log(`${ok ? 'OK' : 'FAIL'} ${name}: ${detail}`);
}
async function register(name, email) {
  let response = await fetch(`${base}/register`);
  let html = await response.text();
  let cookies = response.headers.getSetCookie().map(x => x.split(';')[0]).join('; ');
  const csrf = html.match(/name="_token"\s+value="([^"]+)"/)?.[1];
  if (!csrf) throw new Error(`CSRF not found: ${html.slice(0, 500)}`);
  response = await fetch(`${base}/register`, {
    method: 'POST', redirect: 'manual',
    headers: { Cookie: cookies, 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ _token: csrf, name, email, password: 'secret123' }),
  });
  const text = await response.text();
  if (![200, 302, 303].includes(response.status)) throw new Error(`Register: ${response.status} ${text.slice(0, 1000)}`);
  const updatedCookies = new Map();
  for (const part of cookies.split('; ').filter(Boolean)) {
    const [key, ...rest] = part.split('=');
    updatedCookies.set(key, rest.join('='));
  }
  for (const header of response.headers.getSetCookie()) {
    const [nameValue] = header.split(';');
    const [key, ...rest] = nameValue.split('=');
    updatedCookies.set(key, rest.join('='));
  }
  cookies = [...updatedCookies].map(([key, value]) => `${key}=${value}`).join('; ');
  response = await fetch(`${base}/comments/token`, { headers: { Cookie: cookies } });
  const tokenBody = await response.text();
  let tokenData;
  try { tokenData = JSON.parse(tokenBody); } catch { throw new Error(`Token: ${response.status} ${tokenBody.slice(0, 1000)}`); }
  if (response.status !== 200 || !tokenData.access_token) throw new Error(`Token: ${response.status} ${tokenBody.slice(0, 1000)}`);
  return { cookies, token: tokenData.access_token };
}
async function api(path, { method = 'GET', token, body } = {}) {
  const response = await fetch(base + path, {
    method,
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const text = await response.text();
  let json;
  try { json = JSON.parse(text); } catch { json = text; }
  return { status: response.status, json, cache: response.headers.get('x-comments-cache') || response.headers.get('x-feed-cache') };
}
async function createAd(user, title) {
  let response = await fetch(`${base}/ads/create`, { headers: { Cookie: user.cookies } });
  const html = await response.text();
  const csrf = html.match(/name="_token"\s+value="([^"]+)"/)?.[1];
  if (!csrf) throw new Error(`CSRF for ad not found: ${html.slice(0, 500)}`);
  response = await fetch(`${base}/ads`, {
    method: 'POST', redirect: 'manual',
    headers: { Cookie: user.cookies, 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ _token: csrf, title, description: 'E2E description', price: '100' }),
  });
  const text = await response.text();
  if (![200, 302, 303].includes(response.status)) throw new Error(`Create ad: ${response.status} ${text.slice(0, 1000)}`);
}
async function feed() {
  const response = await fetch(base + '/');
  return { status: response.status, cache: response.headers.get('x-feed-cache'), html: await response.text() };
}
function openClient(name) {
  const messages = [];
  const ws = new WebSocket(wsUrl);
  ws.onmessage = event => {
    const data = JSON.parse(event.data);
    messages.push(data);
    console.log(`WS ${name}: ${event.data}`);
  };
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(`WS ${name}: open timeout`)), 10000);
    ws.onopen = () => { clearTimeout(timer); resolve({ ws, messages }); };
    ws.onerror = event => { clearTimeout(timer); reject(new Error(`WS ${name}: ${event.message || 'error'}`)); };
  });
}
async function waitFor(messages, type, timeout = 10000) {
  const start = Date.now();
  while (Date.now() - start < timeout) {
    if (messages.some(x => x.type === type)) return true;
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  return false;
}
try {
  const run = Date.now();
  const user1 = await register('E2E One', `e2e-one-${run}@example.test`);
  const user2 = await register('E2E Two', `e2e-two-${run}@example.test`);
  check('JWT', Boolean(user1.token && user2.token), 'два токена получены');
  const ws1 = await openClient('client-1');
  const ws2 = await openClient('client-2');
  let result = await api('/api/ads/1/comments', { method: 'POST', body: { body: 'unauthorized' } });
  check('401', result.status === 401, String(result.status));
  result = await api('/api/ads/1/comments', { method: 'POST', token: user1.token, body: { body: '   ' } });
  check('422', result.status === 422, String(result.status));
  result = await api('/api/ads/1/comments', { method: 'POST', token: user1.token, body: { body: 'E2E initial' } });
  check('CREATE', result.status === 201 && result.json.body === 'E2E initial', `${result.status}, id=${result.json.id}`);
  const id = result.json.id;
  result = await api(`/api/comments/${id}`, { method: 'PUT', token: user2.token, body: { body: 'forbidden' } });
  const forbiddenUpdate = result.status;
  result = await api(`/api/comments/${id}`, { method: 'DELETE', token: user2.token });
  check('403', forbiddenUpdate === 403 && result.status === 403, `PUT=${forbiddenUpdate}, DELETE=${result.status}`);
  result = await api('/api/ads/1/comments');
  const miss1 = result.cache;
  result = await api('/api/ads/1/comments');
  check('CACHE miss→hit', miss1 === 'miss' && result.cache === 'hit', `${miss1}→${result.cache}`);
  result = await api(`/api/comments/${id}`, { method: 'PUT', token: user1.token, body: { body: 'E2E updated' } });
  check('UPDATE', result.status === 200 && result.json.body === 'E2E updated', String(result.status));
  result = await api('/api/ads/1/comments');
  check('CACHE fresh miss after UPDATE', result.cache === 'miss' && result.json.items.some(x => x.body === 'E2E updated'), `${result.cache}, body=${result.json.items?.[0]?.body}`);
  result = await api(`/api/comments/${id}`, { method: 'DELETE', token: user1.token });
  check('DELETE', result.status === 200 && result.json.ok === true, String(result.status));
  result = await api('/api/ads/1/comments');
  const deletedPresent = result.json.items.some(x => x.id === id);
  check('CACHE fresh miss after DELETE', result.cache === 'miss' && !deletedPresent, `${result.cache}, count=${result.json.count}, deleted_present=${deletedPresent}`);
  check('WS create both', (await waitFor(ws1.messages, 'new_comment')) && (await waitFor(ws2.messages, 'new_comment')), 'оба клиента получили new_comment');
  check('WS update both', (await waitFor(ws1.messages, 'update_comment')) && (await waitFor(ws2.messages, 'update_comment')), 'оба клиента получили update_comment');
  check('WS delete both', (await waitFor(ws1.messages, 'delete_comment')) && (await waitFor(ws2.messages, 'delete_comment')), 'оба клиента получили delete_comment');
  const firstTitle = `E2E feed first ${run}`;
  await createAd(user1, firstTitle);
  let page = await feed();
  const feedMiss = page.cache;
  const firstVisible = page.html.includes(firstTitle);
  page = await feed();
  check('FEED CACHE miss→hit', feedMiss === 'miss' && firstVisible && page.cache === 'hit', `${feedMiss}→${page.cache}; title=${firstVisible}`);
  const secondTitle = `E2E feed second ${run}`;
  await createAd(user1, secondTitle);
  page = await feed();
  check('FEED CACHE fresh miss after CREATE', page.cache === 'miss' && page.html.includes(secondTitle), `${page.cache}; title=${page.html.includes(secondTitle)}`);
  ws1.ws.close(); ws2.ws.close();
} catch (error) {
  check('UNCAUGHT', false, String(error));
}
fs.mkdirSync(path.dirname(path.resolve(outputPath)), { recursive: true });
fs.writeFileSync(outputPath, JSON.stringify({ base, report }, null, 2));
console.log('REPORT ' + JSON.stringify(report));
if (report.some(x => !x.ok)) process.exitCode = 1;
