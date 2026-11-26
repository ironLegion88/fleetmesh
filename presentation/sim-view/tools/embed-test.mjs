// Embed contract test: loads tools/embed-harness.html (iframe like the deck), sends deck + {fm:'set'} messages, screenshots each step.
//   node tools/embed-test.mjs
import { spawn } from 'node:child_process';
import { writeFileSync, mkdirSync } from 'node:fs';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';
const EDGE = process.env.BROWSER || 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const out = path.join(root, 'screenshots'); mkdirSync(out, { recursive: true });
const PORT = 9333 + Math.floor(Math.random() * 500), sleep = ms => new Promise(r => setTimeout(r, ms));
const proc = spawn(EDGE, ['--headless=new', '--hide-scrollbars', `--remote-debugging-port=${PORT}`, '--allow-file-access-from-files', '--window-size=1920,1080', '--user-data-dir=' + path.join(process.env.TEMP || '.', 'fm-emb-' + PORT), 'about:blank'], { stdio: 'ignore' });
let tgt; for (let i = 0; i < 50; i++) { try { tgt = (await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()).find(t => t.type === 'page'); if (tgt) break; } catch (e) {} await sleep(200); }
const ws = new WebSocket(tgt.webSocketDebuggerUrl); await new Promise(r => ws.onopen = r);
let id = 0; const pend = new Map();
ws.onmessage = m => { const d = JSON.parse(m.data); if (d.id && pend.has(d.id)) { pend.get(d.id)(d); pend.delete(d.id); } };
const send = (method, params = {}) => new Promise(r => { const i = ++id; pend.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async e => (await send('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true })).result?.result?.value;
await send('Page.enable'); await send('Emulation.setDeviceMetricsOverride', { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false });
const shot = async n => { const r = await send('Page.captureScreenshot', { format: 'jpeg', quality: 86 }); writeFileSync(path.join(out, n + '.jpg'), Buffer.from(r.result.data, 'base64')); };
const st = () => ev('(function(){var w=document.getElementById("f").contentWindow;return JSON.stringify({t:+w.__fm.state.t.toFixed(1),playing:w.__fm.state.playing,scen:w.__fm.state.scen,pols:w.__fm.state.pols,frames:w.__fm.frames,errors:w.__fm.errors.length,embed:w.document.body.classList.contains("embed")})})()');
await send('Page.navigate', { url: pathToFileURL(path.join(root, 'tools', 'embed-harness.html')).href }); await sleep(3500);
console.log('after load (replay=1 + deck replay cmd):', await st()); await sleep(2000); console.log('2 s later:', await st()); await shot('embed-deck-replay');
await ev('send({fm:"set",scenario:"helper-failure-t60",policy:"B3",compare:"B4",t:60.3,play:false,speed:1})'); await sleep(2500);
console.log('after set (compare, t=60.3, paused):', await st()); await shot('embed-compare-failure');
await ev('send({fm:"set",scenario:"link-degradation",policy:"B2",compare:null,t:40.3,play:false})'); await sleep(2500);
console.log('after set (link-degradation single, t=40.3):', await st()); await shot('embed-link-degradation');
await ev('send({fm:"set",play:true,speed:4})'); await sleep(2000); console.log('after play 4x:', await st());
await ev('send({type:"fleetmesh-deck",cmd:"live"})'); await sleep(500); console.log('deck live cmd:', await st());
ws.close(); proc.kill(); process.exit(0);
