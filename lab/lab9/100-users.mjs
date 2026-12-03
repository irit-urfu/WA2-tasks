import fs from 'node:fs';
import path from 'node:path';

const base = process.env.BOARDY_BASE || 'http://127.0.0.1:18090';
const duration = Number(process.argv[2] || 120);
const concurrency = Number(process.argv[3] || 100);
const outputPath = process.argv[4] || 'lab/lab9/evidence/100-users.json';
const results = [];
let active = 0;
let maxActive = 0;

async function request(pathName) {
  const start = performance.now();
  try {
    const response = await fetch(base + pathName, { signal: AbortSignal.timeout(10000) });
    await response.arrayBuffer();
    results.push({ path: pathName, status: response.status, ms: performance.now() - start });
  } catch (error) {
    results.push({ path: pathName, status: 0, ms: performance.now() - start, error: String(error) });
  }
}
async function worker(id, deadline) {
  const pathName = id % 2 === 0 ? '/' : '/api/feed';
  while (performance.now() < deadline) {
    active++;
    maxActive = Math.max(maxActive, active);
    await request(pathName);
    active--;
    await new Promise(resolve => setTimeout(resolve, 10));
  }
}
const deadline = performance.now() + duration * 1000;
const startedAt = new Date().toISOString();
await Promise.all(Array.from({ length: concurrency }, (_, id) => worker(id, deadline)));
const percentile = (values, p) => values.length ? values[Math.min(values.length - 1, Math.ceil(values.length * p) - 1)] : null;
const byPath = Object.fromEntries(['/', '/api/feed'].map(pathName => {
  const subset = results.filter(x => x.path === pathName);
  const times = subset.map(x => x.ms).sort((a, b) => a - b);
  return [pathName, {
    requests: subset.length,
    errors: subset.filter(x => x.status !== 200).length,
    statuses: subset.reduce((acc, x) => { acc[x.status] = (acc[x.status] || 0) + 1; return acc; }, {}),
    p50: percentile(times, .5),
    p95: percentile(times, .95),
    max: percentile(times, 1),
  }];
}));
const errors = results.filter(x => x.status !== 200).length;
const output = {
  startedAt,
  durationSeconds: duration,
  configuredConcurrency: concurrency,
  maxActive,
  requests: results.length,
  errors,
  errorRatePercent: results.length ? errors / results.length * 100 : null,
  byPath,
  failedSamples: results.filter(x => x.status !== 200).slice(0, 20),
};
fs.mkdirSync(path.dirname(path.resolve(outputPath)), { recursive: true });
fs.writeFileSync(outputPath, JSON.stringify(output, null, 2));
console.log(JSON.stringify(output, null, 2));
if (output.errorRatePercent === null || output.errorRatePercent >= 1) process.exitCode = 1;
