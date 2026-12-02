// Screenshot every slide of the deck (static render, 1920x1080) with headless Edge. Needs the deck served: python deck/serve.py 8080
//   node tools/deck-shots.mjs [outdir] [first] [last]
import { spawn } from 'node:child_process';
import { writeFileSync, mkdirSync } from 'node:fs';
import path from 'node:path';

const EDGE = process.env.BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const out = path.resolve(process.argv[2] || 'deck-shots'); mkdirSync(out, { recursive: true });
const first = +(process.argv[3] || 1), last = +(process.argv[4] || 99);
const base = process.env.DECK || 'http://localhost:8080/deck/index.html';
const PORT = 9333 + Math.floor(Math.random() * 500);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const proc = spawn(EDGE, ['--headless=new', '--disable-gpu', '--hide-scrollbars', `--remote-debugging-port=${PORT}`, '--window-size=1920,1080',
  '--user-data-dir=' + path.join(process.env.TEMP || '.', 'fm-deck-' + PORT), 'about:blank'], { stdio: 'ignore' });
let tgt;
for (let i = 0; i < 50; i++) { try { tgt = (await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()).find(t => t.type === 'page'); if (tgt) break; } catch (e) {} await sleep(200); }
const ws = new WebSocket(tgt.webSocketDebuggerUrl); await new Promise(r => ws.onopen = r);
let id = 0; const pend = new Map(); const logs = [];
ws.onmessage = m => { const d = JSON.parse(m.data); if (d.id && pend.has(d.id)) { pend.get(d.id)(d); pend.delete(d.id); }
  else if (d.method === 'Runtime.exceptionThrown') logs.push('EXC ' + JSON.stringify(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text)); };
const send = (method, params = {}) => new Promise(r => { const i = ++id; pend.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async expr => (await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true })).result?.result?.value;
await send('Runtime.enable'); await send('Page.enable');
await send('Emulation.setDeviceMetricsOverride', { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false });
await send('Page.navigate', { url: base + '?static&s=1' }); await sleep(2500);
const n = await ev('window.DECK.slides.length');
for (let i = first; i <= Math.min(n, last); i++) {
  await send('Page.navigate', { url: base + `?static&s=${i}` }); await sleep(1800);
  // overflow check: any element whose box leaves the 1920x1080 stage, or text clipped inside its own box
  const bad = await ev(`(() => { const st = document.getElementById('stage').getBoundingClientRect(), o = [];
    document.querySelectorAll('.slide *').forEach(e => { const r = e.getBoundingClientRect(); if (r.width && (r.right > st.right + 4 || r.bottom > st.bottom + 4 || r.left < st.left - 4) && !e.closest('.stk') && !e.classList.contains('stk') && !e.closest('.tape-img')) o.push(e.tagName + '.' + e.className + ' ' + Math.round(r.right) + 'x' + Math.round(r.bottom)); });
    return o.slice(0, 6); })()`);
  const r = await send('Page.captureScreenshot', { format: 'jpeg', quality: 80 });
  writeFileSync(path.join(out, String(i).padStart(2, '0') + '.jpg'), Buffer.from(r.result.data, 'base64'));
  console.log(i, bad && bad.length ? 'OVERFLOW ' + JSON.stringify(bad) : 'ok');
}
if (logs.length) console.log(logs.join('\n'));
proc.kill(); process.exit(0);
