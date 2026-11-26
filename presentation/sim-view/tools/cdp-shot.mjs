// Headless Edge/Chrome test driver (Node 22, no dependencies). Screenshots at 1920x1080 plus a playback check.
//   node tools/cdp-shot.mjs            -> screenshots/*.png and a stats report on stdout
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

const proc = spawn(EDGE, ['--headless=new', '--disable-gpu', '--hide-scrollbars', `--remote-debugging-port=${PORT}`, '--allow-file-access-from-files',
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

async function go(q, wait = 2600) { await send('Page.navigate', { url: base + q }); await send('Page.bringToFront'); await send('Emulation.setFocusEmulationEnabled', { enabled: true }); await sleep(wait); }
async function shot(name) { const r = await send('Page.captureScreenshot', { format: 'jpeg', quality: 86 }); writeFileSync(path.join(out, name + '.jpg'), Buffer.from(r.result.data, 'base64')); console.log('shot', name); }

const shots = [
  ['city-rush-hour', '?scenario=city-rush-hour&policy=B4&t=75'],
  ['helper-failure', '?scenario=helper-failure-t60&policy=B3&t=61.2'],
  ['link-degradation', '?scenario=link-degradation&policy=B3&t=45'],
  ['lab-pair', '?scenario=lab-pair&policy=B0&t=20'],
  ['compare', '?scenario=city-rush-hour&policy=B2&compare=B4&t=80'],
  ['compare-failure', '?scenario=helper-failure-t60&policy=B3&compare=B4&t=70'],
  ['embed', '?scenario=helper-failure-t60&policy=B4&t=65&embed=1'],
];
for (const [n, q] of shots) { await go(q); await shot(n); console.log(' state', await ev('document.documentElement.getAttribute("data-fm")')); }

// calibration panel open
await go('?scenario=city-rush-hour&policy=B4&t=30'); await ev('document.getElementById("calbtn").click()'); await sleep(900); await shot('calibration-panel');

// playback check: 8x autoplay, count real rAF-driven frames and errors, measure frame time
await go('?scenario=city-rush-hour&policy=B2&compare=B4&t=55&speed=8&autoplay=1', 3500);
const f0 = await ev('window.__fm.frames'); const t0 = await ev('window.__fm.state.t'); await sleep(4000);
const f1 = await ev('window.__fm.frames'); const t1 = await ev('window.__fm.state.t');
console.log(`playback 8x compare: frames ${f1 - f0} in 4 s (${((f1 - f0) / 4).toFixed(1)} fps), sim t ${t0.toFixed(1)} -> ${t1.toFixed(1)}, errors ${await ev('window.__fm.errors.length')}`);
await shot('playing-8x');
// end-of-run tile values vs summary
await go('?scenario=city-rush-hour&policy=B3&t=120', 4500);
console.log('end tiles B3:', await ev('Array.from(document.querySelectorAll(".tile .t-val")).map(e=>e.textContent).join(" | ")'), '(summary: 97.7 % timely, fg miss +5.1 pp)');
// scenario switch + pan
await ev('document.querySelectorAll("#scen button")[2].click()'); await sleep(2600);
console.log('after scenario switch:', await ev('window.__fm.state.scen'), 'errors', await ev('window.__fm.errors.length'));
// heavy frame cost: time 60 draws
const cost = await ev('(function(){var P=1,t0=performance.now();for(var i=0;i<60;i++){window.__fm.state.t=(window.__fm.state.t+0.05)%100;window.FMViewer.seek(window.__fm.state.t);}return (performance.now()-t0)/60;})()');
console.log('seek cost ms avg', cost && cost.toFixed(2));
console.log('page errors:', logs.length ? logs : 'none');
ws.close(); proc.kill(); process.exit(0);
