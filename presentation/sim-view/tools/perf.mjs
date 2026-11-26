// FPS probe: real requestAnimationFrame rate and frame cost while playing at 1920x1080.
//   node tools/perf.mjs [query]
import { spawn } from 'node:child_process';
import { writeFileSync, mkdirSync } from 'node:fs';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

const EDGE = process.env.BROWSER || 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const out = path.join(root, 'screenshots'); mkdirSync(out, { recursive: true });
const base = pathToFileURL(path.join(root, 'index.html')).href;
const PORT = 9333 + Math.floor(Math.random() * 500);
const sleep = ms => new Promise(r => setTimeout(r, ms));

const proc = spawn(EDGE, ['--headless=new', '--hide-scrollbars', `--remote-debugging-port=${PORT}`, '--allow-file-access-from-files',
  '--window-size=1920,1080', '--user-data-dir=' + path.join(process.env.TEMP || '.', 'fm-cdp-' + PORT), 'about:blank'], { stdio: 'ignore' });
let tgt;
for (let i = 0; i < 50; i++) { try { tgt = (await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()).find(t => t.type === 'page'); if (tgt) break; } catch (e) {} await sleep(200); }
const ws = new WebSocket(tgt.webSocketDebuggerUrl); await new Promise(r => ws.onopen = r);
let id = 0; const pend = new Map(); const logs = [];
ws.onmessage = m => { const d = JSON.parse(m.data); if (d.id && pend.has(d.id)) { pend.get(d.id)(d); pend.delete(d.id); }
  else if (d.method === 'Runtime.exceptionThrown') logs.push('EXC ' + JSON.stringify(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text));
  else if (d.method === 'Runtime.consoleAPICalled' && d.params.type === 'error') logs.push('CONSOLE ' + d.params.args.map(a => a.value || a.description).join(' ')); };
const send = (method, params = {}) => new Promise(r => { const i = ++id; pend.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async expr => (await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true })).result?.result?.value;
await send('Runtime.enable'); await send('Page.enable');
await send('Emulation.setDeviceMetricsOverride', { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false });

async function go(q, wait = 2600) { await send('Page.navigate', { url: base + q }); await sleep(wait); }
async function shot(name) { const r = await send('Page.captureScreenshot', { format: 'png' }); writeFileSync(path.join(out, name + '.png'), Buffer.from(r.result.data, 'base64')); console.log('shot', name); }


const q = process.argv[2] || '?scenario=helper-failure-t60&policy=B3&compare=B4&t=40&speed=8&autoplay=1';
await go(q, 2500); if (process.env.INJECT) await ev('(function(){var s=document.createElement(style);s.textContent=process_css;document.head.appendChild(s);})()'.replace('process_css', JSON.stringify(process.env.INJECT)));
console.log(await ev(`new Promise(res=>{var n=0,t0=performance.now(),worst=0,l=t0,fr0=window.__fm.frames,tt=window.__fm.state.t;function f(now){n++;worst=Math.max(worst,now-l);l=now;if(now-t0<5000)requestAnimationFrame(f);else res('rAF fps '+(n/((now-t0)/1000)).toFixed(1)+', worst frame '+worst.toFixed(0)+' ms, app draws '+(window.__fm.frames-fr0)+', sim t '+tt.toFixed(1)+' -> '+window.__fm.state.t.toFixed(1)+', errors '+window.__fm.errors.length)}requestAnimationFrame(f)})`));
await shot('perf-last');
ws.close(); proc.kill(); process.exit(0);
