/* FleetMesh simulation viewer. SIMULATION replay, not a measured result.
   Plain canvas + DOM, no dependencies, works from file://. See README.md. */
(function () {
'use strict';
var $ = function (s, r) { return (r || document).querySelector(s); };
var C = { maroon: '#662121', ink: '#13110E', paper: '#F2DAAE', hi: '#F6E0B4', lo: '#E4CCA4', crease: '#D9BE92',
  sticker: '#FBE4C8', brick: '#8E2D1F', ochre: '#7A5410', olive: '#4B5A28', slate: '#3E4A56', tape: '#DECDAA', gray: '#DAD4C8' };
var DISP = '900 20px "Londrina Solid", Impact, sans-serif', LAB = '400 20px "Londrina Solid", Impact, sans-serif', HAND = '20px Schoolbell, "Comic Sans MS", cursive';
var Q = new URLSearchParams(location.search);
var EMBED = Q.get('embed') === '1';
if (EMBED) document.body.classList.add('embed');
var SCEN_LABEL = { 'city-rush-hour': 'City rush hour', 'helper-failure-t60': 'Helper failure t=60', 'link-degradation': 'Link degradation', 'lab-pair': 'Lab pair' };
var POLS = ['B0', 'B1', 'B2', 'B3', 'B4', 'B5'];
var MISS_WORD = ['LATE', 'REJECTED', 'NO HELPER', 'LOST', 'EXPIRED', 'DROPPED', 'NO HELPER', 'UNFINISHED'];
var LIFE = 0.9; // wall-clock seconds one flow animation lives
var SPEEDS = [1, 2, 4, 8];

var S = { scen: Q.get('scenario') || 'city-rush-hour', pols: [Q.get('policy') || 'B4'], t: parseFloat(Q.get('t')) || 0,
  playing: false, speed: SPEEDS.indexOf(parseFloat(Q.get('speed'))) >= 0 ? parseFloat(Q.get('speed')) : 1, dur: 120 };
if (!FM.index[S.scen]) S.scen = 'city-rush-hour';
if (Q.get('compare')) S.pols.push(Q.get('compare'));
var panels = [], clk = 0, dirty = true, lastHud = 0, stageScale = 1, busy = false, gen = 0;
var dbg = window.__fm = { frames: 0, errors: [], state: S };
window.addEventListener('error', function (e) { dbg.errors.push(String(e.message)); });

/* ---------- helpers ---------- */
var IMG = {}; ['chip', 'headset', 'stopwatch'].forEach(function (n) { var i = new Image(); i.onload = function () { IMG[n] = i; dirty = true; }; i.src = 'assets/stickers/svg/cat-' + n + '.svg'; });
function mulberry(a) { return function () { a |= 0; a = a + 0x6D2B79F5 | 0; var t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
function hash(s) { var h = 2166136261; for (var i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return h >>> 0; }
function clamp(v, a, b) { return v < a ? a : v > b ? b : v; }
function easeOutBack(x) { var c = 1.70158; return 1 + (c + 1) * Math.pow(x - 1, 3) + c * Math.pow(x - 1, 2); }
function ease(x) { return x < .5 ? 2 * x * x : 1 - Math.pow(-2 * x + 2, 2) / 2; }
function fmtT(t) { return t.toFixed(1); }
function jitter(el) {
  var txt = el.textContent, rng = mulberry(hash(txt)); el.textContent = '';
  el.setAttribute('aria-label', txt);
  for (var i = 0; i < txt.length; i++) {
    var s = document.createElement('span'); s.className = 'ch'; s.setAttribute('aria-hidden', 'true');
    s.textContent = txt[i] === ' ' ? ' ' : txt[i];
    s.style.setProperty('--r', ((rng() - .5) * 6).toFixed(1) + 'deg'); s.style.setProperty('--y', ((rng() - .5) * 4).toFixed(1) + 'px');
    el.appendChild(s);
  }
}

/* ---------- data loading ---------- */
function load(sc, p) {
  var key = sc + '|' + p;
  if (FM.D[key]) return Promise.resolve(FM.D[key]);
  return new Promise(function (res, rej) {
    var s = document.createElement('script'); s.src = 'data/' + sc + '__' + p + '.js';
    s.onload = function () { FM.D[key] ? res(FM.D[key]) : rej(new Error('bad data ' + key)); };
    s.onerror = function () { rej(new Error('cannot load ' + s.src)); };
    document.head.appendChild(s);
  });
}
function prefix(a) { var o = new Float64Array(a.length + 1); for (var i = 0; i < a.length; i++) o[i + 1] = o[i] + a[i]; return o; }
function prep(d) {
  if (d.pre) return d;
  d.pre = { off: prefix(d.s1.offered), tim: prefix(d.s1.timely), fr: prefix(d.s1.fg_released), fm: prefix(d.s1.fg_missed),
    br: prefix(d.fg_base[0]), bm: prefix(d.fg_base[1]), busy: prefix(d.busy_s) };
  d.lab = d.size < 100;
  var g = {}, spans = [], groups = [];
  d.events.forEach(function (e) {
    if (e.kind === 'helper_fail') { spans.push({ t0: e.t, t1: e.t + e.dur, kind: 'fail', h: e.helper });
      var k = 'f' + e.t; (g[k] = g[k] || { t: e.t, kind: 'fail', hs: [], dur: e.dur }).hs.push(e.helper); }
    else if (e.kind === 'helper_recover') { var k2 = 'r' + e.t; (g[k2] = g[k2] || { t: e.t, kind: 'recover', hs: [] }).hs.push(e.helper); }
    else if (e.kind === 'link_degrade') { spans.push({ t0: e.t, t1: e.t + e.dur, kind: 'deg', e: e });
      groups.push({ t: e.t, kind: 'deg', sub: 'latency x' + e.lat_mult + '  bandwidth x' + e.bw_mult + '  loss +' + Math.round(e.loss_add * 100) + '%' });
      groups.push({ t: e.t + e.dur, kind: 'restore', sub: 'links back to normal' }); }
  });
  Object.keys(g).forEach(function (k) { groups.push(g[k]); });
  groups.sort(function (a, b) { return a.t - b.t; });
  groups.forEach(function (x) {
    if (x.kind === 'fail') { x.text = x.hs.length > 1 ? 'HELPERS ' + x.hs.join('+') + ' DOWN' : 'HELPER ' + x.hs[0] + ' DOWN'; x.sub = 'queued work lost, back at t=' + (x.t + x.dur) + ' s'; }
    else if (x.kind === 'recover') { x.text = 'BACK ONLINE'; x.sub = 'helper' + (x.hs.length > 1 ? 's ' : ' ') + x.hs.join('+') + ' recovered'; }
    else if (x.kind === 'deg') x.text = 'LINK DEGRADED';
    else if (x.kind === 'restore') x.text = 'LINK RESTORED';
  });
  d.spans = spans; d.groups = groups;
  return d;
}
function cum(a, t) { if (t >= S.dur) return a[a.length - 1]; var i = Math.min(a.length - 2, Math.floor(t)), f = t - i; return a[i] + f * (a[i + 1] - a[i]); }

/* ---------- stage fit ---------- */
function fit() {
  var s = Math.min(innerWidth / 1920, innerHeight / 1080), st = $('#stage');
  stageScale = s;
  st.style.transform = 'translate(' + ((innerWidth - 1920 * s) / 2) + 'px,' + ((innerHeight - 1080 * s) / 2) + 'px) scale(' + s + ')';
}

/* ---------- panel construction ---------- */
function tileHTML(label) { return '<div class="tile"><i class="tape-img"></i><div class="in paper-light"><div class="t-label">' + label + '</div><div class="t-val">-</div><div class="t-sub">&nbsp;</div></div></div>'; }
var CATS = ['stk-cat-7', 'stk-cat-8'];
function buildPanel(k, d, cmp) {
  var el = document.createElement('section'); el.className = 'panel';
  var legend = '<ul>' +
    '<li><svg viewBox="0 0 30 20"><rect x="3" y="5" width="22" height="11" rx="3" fill="#662121" stroke="#FBE4C8" stroke-width="2"/></svg>vehicle (dark gold = offloading)</li>' +
    '<li><svg viewBox="0 0 30 20"><rect x="3" y="3" width="24" height="15" fill="#FBE4C8" stroke="#662121" stroke-width="2.5"/></svg>helper node, slips = queue</li>' +
    '<li><svg viewBox="0 0 30 20"><path d="M2 10H22" stroke="#662121" stroke-width="2" stroke-dasharray="3 3"/><path d="M28 10l-7-5 2 5-2 5z" fill="#FBE4C8" stroke="#662121"/></svg>request / response flow</li>' +
    '<li><svg viewBox="0 0 30 20"><rect x="3" y="4" width="24" height="12" fill="#FBE4C8" stroke="#8E2D1F" stroke-width="2"/><path d="M5 5l20 10M25 5L5 15" stroke="#8E2D1F" stroke-width="2.5"/></svg>crossed stamp = missed deadline</li></ul>';
  el.innerHTML =
    '<div class="p-head"><span class="band">' + d.policy + '</span><i class="stk cat-av a-wiggle stk-pop-in ' + CATS[k % 2] + '" style="--s:64px;--rot:' + (k ? 5 : -5) + 'deg;animation-delay:' + (300 + k * 120) + 'ms"></i><span class="pname">' + d.policy_name + '</span><div class="pick"></div></div>' +
    '<div class="p-map paper"><canvas class="bg"></canvas><canvas class="fg"></canvas><span class="band tag">' + (SCEN_LABEL[d.scenario] || d.scenario) + '</span><i class="tape-img t1"></i><i class="tape-img t2"></i><span class="stamp simulated sm sim-st">Simulated</span><div class="evbox"></div></div>' +
    '<div class="p-tiles">' + tileHTML('Timely rate') + tileHTML('Foreground miss change') + tileHTML('Helper utilization') + tileHTML('Queue depth now') + '</div>' +
    '<div class="p-chart card"><i class="tape-img corner"></i><span class="t-label">Queue depth over time</span><canvas></canvas></div>' +
    '<div class="p-extra"><div class="card torn outcard"><i class="stk stk-cat-laptop stk-pop-in" style="--s:84px;--rot:6deg;animation-delay:700ms"></i><h3>Full-run outcomes</h3><table class="outc"></table><h3 style="margin-top:8px">Helper util, full run</h3><div class="hb"></div><div class="samp" style="margin-top:4px">* helper was down part of the run</div></div>' +
    '<div class="card legendbox"><i class="tape-img corner" style="left:auto;right:-20px;--rot:34deg"></i><i class="stk stk-cat-headset stk-pop-in lg-cat" style="--s:70px;--rot:8deg;animation-delay:800ms"></i><h3>How to read it</h3>' + legend + '<div class="samp"></div></div></div>';
  var pk = $('.pick', el);
  POLS.forEach(function (p) {
    var b = document.createElement('button'); b.textContent = p; b.title = FM.index[d.scenario].policies[p].name;
    if (p === d.policy) b.className = 'on';
    b.onclick = function () { S.pols[k] = p; rebuild(false); };
    pk.appendChild(b);
  });
  var rot = [-.4, .5][k] || 0; $('.p-map', el).style.setProperty('--rot', rot + 'deg');
  var tl = el.querySelectorAll('.tile'); for (var i = 0; i < tl.length; i++) tl[i].style.setProperty('--rot', ((i % 2 ? 1 : -1) * (.5 + i * .25)) + 'deg');
  var kids = el.children; for (i = 0; i < kids.length; i++) kids[i].style.setProperty('--i', i + k);
  // static tables
  var oc = d.sum.outcomes, rows = '';
  Object.keys(oc).forEach(function (o) { rows += '<tr><td>' + o + '</td><td>' + oc[o].toLocaleString() + '</td></tr>'; });
  rows += '<tr><td><b>offered</b></td><td>' + d.sum.offered.toLocaleString() + '</td></tr>';
  $('.outc', el).innerHTML = rows;
  var hb = ''; d.sum_helpers.forEach(function (h) { hb += '<div class="hbar"><span>H' + h.helper + '</span><i style="width:' + Math.round(h.utilization * 180) + 'px"></i><em>' + Math.round(h.utilization * 100) + '%' + (h.down_s ? ' *' : '') + '</em></div>'; });
  $('.hb', el).innerHTML = hb;
  $('.samp', el).textContent = 'Counters are exact. Drawn flows are a sample (' + d.samp.flows_kept.toLocaleString() + ' of ' + d.samp.flows_total.toLocaleString() + ' attempts), stamps ' + d.samp.stamps_kept.toLocaleString() + ' of ' + d.samp.stamps_total.toLocaleString() + ' misses. Seed ' + d.seed + '.';
  var jt = $('.band', el);
  return el;
}

function Panel(k, d, el) {
  d = prep(d);
  var P = this; P.k = k; P.d = d; P.el = el; P.seed = hash(d.scenario);
  P.map = $('.p-map', el); P.bg = $('canvas.bg', el); P.fg = $('canvas.fg', el); P.bgx = P.bg.getContext('2d'); P.fgx = P.fg.getContext('2d');
  P.chartEl = $('.p-chart canvas', el); P.cx = P.chartEl.getContext('2d');
  P.tiles = el.querySelectorAll('.tile'); P.tv = []; P.tsub = [];
  for (var i = 0; i < P.tiles.length; i++) { P.tv.push($('.t-val', P.tiles[i])); P.tsub.push($('.t-sub', P.tiles[i])); }
  P.vi = new Int32Array(d.veh.length); P.vx = new Float32Array(d.veh.length); P.vy = new Float32Array(d.veh.length); P.vh = new Float32Array(d.veh.length);
  P.vact = new Float64Array(d.veh.length);
  P.anims = []; P.stamps = []; P.bigs = []; P.fptr = 0; P.fcum = 0; P.sptr = 0; P.scum = 0; P.gptr = 0; P.prevT = 0;
  P.hrot = d.helpers.map(function (h, i) { return (mulberry(i * 77 + 5)() - .5) * 0.1; });
  P.layout();
}
Panel.prototype.layout = function () {
  var P = this, S0 = P.map.clientWidth || 730; P.S = S0; P.u = S0 / 730;
  P.bs = Math.min(2, (window.devicePixelRatio || 1) * stageScale);
  [P.bg, P.fg].forEach(function (c) { c.width = Math.round(S0 * P.bs); c.height = Math.round(S0 * P.bs); });
  P.bgx.setTransform(P.bs, 0, 0, P.bs, 0, 0); P.fgx.setTransform(P.bs, 0, 0, P.bs, 0, 0);
  var cw = P.chartEl.clientWidth || 600, ch = P.chartEl.clientHeight || 200; P.cw = cw; P.ch = ch; P.cbs = Math.min(2, (window.devicePixelRatio || 1) * stageScale);
  P.chartEl.width = Math.round(cw * P.cbs); P.chartEl.height = Math.round(ch * P.cbs);
  P.cbase = document.createElement('canvas'); P.cbase.width = P.chartEl.width; P.cbase.height = P.chartEl.height;
  P.pad = P.S * .04; P.k = (P.S - 2 * P.pad) / P.d.size;
  P.sprites = makeSprites(P);
  P.torn = tornPath(P);
  drawBG(P); drawChartBase(P); dirty = true;
};
Panel.prototype.w2s = function (x, y) { return [x * this.k + this.pad, y * this.k + this.pad]; };
Panel.prototype.hpos = function (i) {
  var h = this.d.helpers[i], S0 = this.S;
  if (this.d.lab) return [S0 * .76, S0 * .5];
  return this.w2s(h[1], h[2]);
};

/* ---------- sprites ---------- */
function makeSprites(P) {
  var u = P.u * (P.d.lab ? 2.3 : 1.25), bs = P.bs, W = Math.ceil(46 * u), H = Math.ceil(38 * u), out = {};
  function mk(body, sil) {
    var c = document.createElement('canvas'); c.width = Math.ceil(W * bs); c.height = Math.ceil(H * bs);
    var x = c.getContext('2d'); x.scale(bs, bs); x.translate(W / 2, H / 2);
    function shape() { x.beginPath(); if (x.roundRect) x.roundRect(-10 * u, -5.5 * u, 20 * u, 11 * u, 3 * u); else x.rect(-10 * u, -5.5 * u, 20 * u, 11 * u); }
    function ears() { x.beginPath(); x.moveTo(3.5 * u, -5 * u); x.lineTo(5.6 * u, -9.6 * u); x.lineTo(8.6 * u, -5 * u); x.moveTo(3.5 * u, 5 * u); x.lineTo(5.6 * u, 9.6 * u); x.lineTo(8.6 * u, 5 * u); }
    ears(); x.lineJoin = 'round'; x.lineWidth = 5 * u; x.strokeStyle = sil ? C.ink : C.sticker; x.stroke(); x.fillStyle = sil ? C.ink : body; x.fill();
    shape(); x.lineJoin = 'round'; x.lineWidth = 6 * u; x.strokeStyle = sil ? C.ink : C.sticker; x.stroke(); x.fillStyle = sil ? C.ink : body; x.fill();
    if (!sil) {
      x.fillStyle = C.sticker; x.fillRect(2 * u, -4 * u, 4.5 * u, 8 * u); // windscreen
      x.fillStyle = C.ink; x.globalAlpha = .55; x.fillRect(-9 * u, -6.7 * u, 4 * u, 1.6 * u); x.fillRect(-9 * u, 5.1 * u, 4 * u, 1.6 * u); x.fillRect(4 * u, -6.7 * u, 4 * u, 1.6 * u); x.fillRect(4 * u, 5.1 * u, 4 * u, 1.6 * u); x.globalAlpha = 1;
      x.fillStyle = C.sticker; x.globalAlpha = .5; for (var i = 0; i < 4; i++) x.fillRect(-8 * u + i * 2 * u, -2 * u + (i % 2) * 2.2 * u, 1.1 * u, 1.1 * u); x.globalAlpha = 1;
    }
    return c;
  }
  out.W = W; out.H = H; out.n = mk(C.maroon, false); out.o = mk(C.ochre, false); out.s = mk('', true);
  return out;
}

/* ---------- background art ---------- */
function wobblyLine(x, x0, y0, x1, y1, rng, amp) {
  var n = Math.max(3, Math.round(Math.hypot(x1 - x0, y1 - y0) / 60));
  x.moveTo(x0, y0);
  for (var i = 1; i <= n; i++) { var f = i / n; x.lineTo(x0 + (x1 - x0) * f + (i < n ? (rng() - .5) * amp : 0), y0 + (y1 - y0) * f + (i < n ? (rng() - .5) * amp : 0)); }
}
function star(x, cx, cy, r, rot) {
  x.save(); x.translate(cx, cy); x.rotate(rot); x.beginPath();
  for (var i = 0; i < 10; i++) { var a = -Math.PI / 2 + i * Math.PI / 5, rr = i % 2 ? r * .45 : r; x.lineTo(Math.cos(a) * rr, Math.sin(a) * rr); }
  x.closePath(); x.stroke(); x.restore();
}
function drawBG(P) {
  var x = P.bgx, S0 = P.S, u = P.u, rng = mulberry(P.seed), d = P.d;
  x.clearRect(0, 0, S0, S0); x.lineJoin = 'round'; x.lineCap = 'round';
  if (d.lab) return drawLabBG(P, rng);
  var W = d.size, g = 250, n = Math.round(W / g), K = P.k, pd = P.pad;
  function X(wx) { return wx * K + pd; }
  var riverC = 640;
  function riverDist(wx, wy) { return Math.abs(wx + wy - riverC) / 1.4142; }
  // blocks
  for (var i = 0; i < n; i++) for (var j = 0; j < n; j++) {
    var cx = i * g + g / 2, cy = j * g + g / 2, dc = Math.hypot(cx - 1000, cy - 1000), r = rng();
    if (riverDist(cx, cy) < 120) continue;
    var ins = 26, x0 = X(i * g + ins), y0 = X(j * g + ins), w = (g - 2 * ins) * K, jx = function () { return (rng() - .5) * 3 * u; };
    x.beginPath(); x.moveTo(x0 + jx(), y0 + jx()); x.lineTo(x0 + w + jx(), y0 + jx()); x.lineTo(x0 + w + jx(), y0 + w + jx()); x.lineTo(x0 + jx(), y0 + w + jx()); x.closePath();
    var park = r < .09 && dc > 450;
    x.fillStyle = park ? 'rgba(75,90,40,.38)' : dc < 420 ? 'rgba(251,228,200,.85)' : 'rgba(228,204,164,.65)'; x.fill();
    x.lineWidth = 1.6 * u; x.strokeStyle = 'rgba(102,33,33,.55)'; x.stroke();
    x.strokeStyle = C.maroon; x.lineWidth = 1.5 * u;
    if (park) { for (var t = 0; t < 4; t++) { var tx = x0 + w * (.2 + rng() * .6), ty = y0 + w * (.2 + rng() * .6); x.beginPath(); x.arc(tx, ty, 5 * u, 0, 6.3); x.fillStyle = 'rgba(75,90,40,.8)'; x.fill(); x.stroke(); } }
    else {
      var nb = dc < 420 ? 4 : r > .55 ? 2 : 1;
      for (t = 0; t < nb; t++) {
        var bw = (8 + rng() * 9) * u, bh = (8 + rng() * (dc < 420 ? 16 : 8)) * u, bx = x0 + w * (.12 + .72 * rng()) - bw / 2, by = y0 + w * (.15 + .7 * rng()) - bh / 2;
        x.beginPath(); x.rect(bx, by, bw, bh); x.fillStyle = 'rgba(246,224,180,.9)'; x.fill(); x.stroke();
        x.beginPath(); x.moveTo(bx - 1.5 * u, by); x.lineTo(bx + bw / 2, by - 4.5 * u); x.lineTo(bx + bw + 1.5 * u, by); x.stroke();
      }
    }
  }
  // river
  x.save(); x.beginPath();
  for (var s = -100; s <= 2100; s += 60) { var rx = s, ry = riverC - s + 50 * Math.sin(s / 260); if (s === -100) x.moveTo(X(rx), X(ry)); else x.lineTo(X(rx), X(ry)); }
  x.strokeStyle = 'rgba(62,74,86,.34)'; x.lineWidth = 150 * K; x.lineCap = 'butt'; x.stroke();
  x.strokeStyle = C.maroon; x.lineWidth = 2.2 * u; x.setLineDash([9 * u, 7 * u]);
  [-1, 1].forEach(function (sg) { x.beginPath(); for (var s2 = -100; s2 <= 2100; s2 += 60) { var ry2 = riverC - s2 + 50 * Math.sin(s2 / 260) + sg * 75 * 1.4142; if (s2 === -100) x.moveTo(X(s2), X(ry2)); else x.lineTo(X(s2), X(ry2)); } x.globalAlpha = .55; x.stroke(); });
  x.setLineDash([]); x.globalAlpha = .6; x.lineWidth = 2 * u;
  for (s = 60; s < 1000; s += 70) { var wx = s + 20, wy = riverC - wx + 50 * Math.sin(wx / 260); x.beginPath(); x.moveTo(X(wx) - 7 * u, X(wy)); x.quadraticCurveTo(X(wx) - 3.5 * u, X(wy) - 5 * u, X(wx), X(wy)); x.quadraticCurveTo(X(wx) + 3.5 * u, X(wy) + 5 * u, X(wx) + 7 * u, X(wy)); x.stroke(); }
  x.restore();
  // streets: outline then inner
  var lines = [];
  for (i = 0; i <= n; i++) { lines.push([i * g, 0, i * g, W, i % 2 === 0]); lines.push([0, i * g, W, i * g, i % 2 === 0]); }
  [0, 1].forEach(function (pass) {
    x.beginPath();
    var r2 = mulberry(P.seed + 9);
    lines.forEach(function (l) { wobblyLine(x, X(l[0]), X(l[1]), X(l[2]), X(l[3]), r2, 1.6 * u); });
    if (pass === 0) { x.strokeStyle = 'rgba(102,33,33,.42)'; x.lineWidth = 9 * u; } else { x.strokeStyle = C.hi; x.lineWidth = 5 * u; }
    x.stroke();
  });
  // center dashes on avenues
  x.beginPath(); x.setLineDash([6 * u, 8 * u]); x.strokeStyle = 'rgba(102,33,33,.45)'; x.lineWidth = 1.3 * u;
  lines.forEach(function (l) { if (l[4]) { x.moveTo(X(l[0]), X(l[1])); x.lineTo(X(l[2]), X(l[3])); } });
  x.stroke(); x.setLineDash([]);
  // labels
  function label(t, wx, wy, size, rot, a) { x.save(); x.translate(X(wx), X(wy)); x.rotate(rot); x.globalAlpha = a; x.font = '900 ' + size * u + 'px "Londrina Solid", Impact'; x.fillStyle = C.maroon; x.textAlign = 'center'; x.textBaseline = 'middle';
    x.lineWidth = 5 * u; x.strokeStyle = C.hi; x.strokeText(t, 0, 0); x.fillText(t, 0, 0); x.restore(); }
  label('DOWNTOWN', 1000, 790, 50, -.05, .85); label('UPTOWN', 1620, 280, 40, .06, .75); label('OLD TOWN', 330, 1180, 38, -.08, .75);
  label('MARKET ST.', 1500, 1810, 34, -.03, .75); label('HARBOR', 210, 330, 38, .78, .85);
  x.font = '14px Schoolbell'; x.fillStyle = C.maroon; x.globalAlpha = .75; x.textAlign = 'center';
  [['MAIN ST', 1250, 1000 - 14, 0], ['ELM AVE', 750 - 14, 1550, -1.5708], ['2ND ST', 1750, 500 - 14, 0]].forEach(function (s3) { x.save(); x.translate(X(s3[1]), X(s3[2])); x.rotate(s3[3]); x.fillText(s3[0], 0, 0); x.restore(); });
  x.globalAlpha = 1;
  // doodles: stars + compass
  x.strokeStyle = C.maroon; x.lineWidth = 2.2 * u;
  star(x, S0 - 52 * u, 46 * u, 15 * u, .2); star(x, S0 - 84 * u, 66 * u, 9 * u, -.3); star(x, S0 - 34 * u, 76 * u, 7 * u, .5);
  x.save(); x.translate(60 * u, S0 - 60 * u); x.beginPath(); x.arc(0, 0, 24 * u, 0, 6.3); x.fillStyle = 'rgba(251,228,200,.9)'; x.fill(); x.stroke();
  x.beginPath(); x.moveTo(0, -18 * u); x.lineTo(6 * u, 4 * u); x.lineTo(0, 0); x.lineTo(-6 * u, 4 * u); x.closePath(); x.fillStyle = C.maroon; x.fill();
  x.font = '900 ' + 13 * u + 'px "Londrina Solid"'; x.textAlign = 'center'; x.fillText('N', 0, 17 * u); x.restore();
  x.font = HAND.replace('20px', 14 * u + 'px'); x.fillStyle = C.maroon; x.textAlign = 'left'; x.globalAlpha = .8; x.fillText('grid = 250 m (not to scale: stickers are bigger than cars)', 100 * u, S0 - 18 * u); x.globalAlpha = 1;
}
function drawLabBG(P, rng) {
  var x = P.bgx, S0 = P.S, u = P.u;
  x.fillStyle = 'rgba(196,156,124,.55)'; x.fillRect(S0 * .04, S0 * .18, S0 * .92, S0 * .64);
  x.strokeStyle = 'rgba(102,33,33,.35)'; x.lineWidth = 1.5 * u;
  for (var i = 0; i < 26; i++) { x.beginPath(); wobblyLine(x, S0 * .04, S0 * .18 + i * S0 * .64 / 26, S0 * .96, S0 * .18 + i * S0 * .64 / 26 + (rng() - .5) * 4, rng, 3); x.stroke(); }
  x.fillStyle = 'rgba(75,90,40,.35)'; x.strokeStyle = C.maroon; x.lineWidth = 2.5 * u; x.fillRect(S0 * .12, S0 * .3, S0 * .76, S0 * .4); x.strokeRect(S0 * .12, S0 * .3, S0 * .76, S0 * .4);
  x.strokeStyle = 'rgba(246,224,180,.7)'; x.lineWidth = 1.2 * u;
  for (i = 1; i < 12; i++) { x.beginPath(); x.moveTo(S0 * (.12 + i * .76 / 12), S0 * .3); x.lineTo(S0 * (.12 + i * .76 / 12), S0 * .7); x.stroke(); }
  for (i = 1; i < 6; i++) { x.beginPath(); x.moveTo(S0 * .12, S0 * (.3 + i * .4 / 6)); x.lineTo(S0 * .88, S0 * (.3 + i * .4 / 6)); x.stroke(); }
  // ethernet cable
  x.strokeStyle = C.ink; x.lineWidth = 5 * u; x.beginPath(); x.moveTo(S0 * .26, S0 * .6); x.bezierCurveTo(S0 * .4, S0 * .8, S0 * .55, S0 * .35, S0 * .72, S0 * .56); x.stroke();
  x.strokeStyle = C.ochre; x.lineWidth = 2.5 * u; x.stroke();
  x.fillStyle = C.maroon; x.font = '900 ' + 44 * u + 'px "Londrina Solid"'; x.textAlign = 'center'; x.fillText('LAB BENCH', S0 / 2, S0 * .13);
  x.font = '20px Schoolbell'.replace('20', 17 * u); x.fillText('1 Pi-like requester, 1 Jetson-like helper, wired direct link (0.29 ms RTT), 10 Hz', S0 / 2, S0 * .9);
  x.strokeStyle = C.maroon; x.lineWidth = 2.2 * u; star(x, S0 - 56 * u, 56 * u, 16 * u, .2); star(x, S0 - 92 * u, 80 * u, 9 * u, -.3);
  x.beginPath(); x.arc(S0 * .2, S0 * .84, 20 * u, 0, 6.3); x.stroke(); x.beginPath(); x.arc(S0 * .2, S0 * .84, 14 * u, .4, 5.4); x.stroke();
}
function tornPath(P) {
  var S0 = P.S, u = P.u, rng = mulberry(P.seed + 3), p = new Path2D(), pts = [];
  p.rect(0, 0, S0, S0);
  var ins = 30 * u, side = [[0, 0, 1, 0], [S0, 0, 0, 1], [S0, S0, -1, 0], [0, S0, 0, -1]];
  var q = new Path2D();
  var inner = [];
  for (var t = 0; t <= S0; t += 17 * u) inner.push([t, ins + rng() * 16 * u]);
  for (t = 0; t <= S0; t += 17 * u) inner.push([S0 - ins - rng() * 16 * u, t]);
  for (t = S0; t >= 0; t -= 17 * u) inner.push([t, S0 - ins - rng() * 16 * u]);
  for (t = S0; t >= 0; t -= 17 * u) inner.push([ins + rng() * 16 * u, t]);
  q.moveTo(inner[0][0], inner[0][1]); for (var i = 1; i < inner.length; i++) q.lineTo(inner[i][0], inner[i][1]); q.closePath();
  p.addPath(q); return { p: p, q: q };
}

/* ---------- chart ---------- */
function drawChartBase(P) {
  var x = P.cbase.getContext('2d'), d = P.d, s = P.cbs, W = P.cw, H = P.ch; x.setTransform(s, 0, 0, s, 0, 0); x.clearRect(0, 0, W, H);
  var L = 40, R = 14, T = 30, B = 28, pw = W - L - R, ph = H - T - B, mx = Math.max(2, Math.ceil(Math.max.apply(null, d.depth_s) + .2)), dur = d.duration;
  P.cm = { L: L, T: T, pw: pw, ph: ph, dur: dur, mx: mx };
  x.lineJoin = 'round'; x.lineCap = 'round';
  d.spans.forEach(function (sp) {
    var xa = L + sp.t0 / dur * pw, xb = L + Math.min(sp.t1, dur) / dur * pw;
    x.fillStyle = sp.kind === 'fail' ? 'rgba(142,45,31,.22)' : 'rgba(122,84,16,.28)'; x.fillRect(xa, T, xb - xa, ph);
    x.strokeStyle = sp.kind === 'fail' ? C.brick : C.ochre; x.lineWidth = 2; x.setLineDash([5, 4]); x.strokeRect(xa, T, xb - xa, ph); x.setLineDash([]);
  });
  x.strokeStyle = 'rgba(102,33,33,.4)'; x.lineWidth = 1.6; x.setLineDash([4, 5]);
  var step = mx > 8 ? 4 : mx > 4 ? 2 : 1;
  x.fillStyle = C.maroon; x.font = '14px Schoolbell'; x.textAlign = 'right';
  for (var v = 0; v <= mx; v += step) { var y = T + ph - v / mx * ph; x.beginPath(); x.moveTo(L, y); x.lineTo(L + pw, y); x.stroke(); x.fillText(String(v), L - 6, y + 4); }
  x.setLineDash([]); x.textAlign = 'center';
  for (var tt = 0; tt <= dur; tt += (dur > 70 ? 20 : 10)) x.fillText(tt + 's', L + tt / dur * pw, H - 8);
  // area + line (hand wobble)
  var rng = mulberry(P.seed + 11), pts = d.depth_s.map(function (v, i) { return [L + (i + .5) / dur * pw + (rng() - .5) * 1.4, T + ph - Math.min(v, mx) / mx * ph + (rng() - .5) * 1.4]; });
  x.beginPath(); x.moveTo(pts[0][0], T + ph); pts.forEach(function (p) { x.lineTo(p[0], p[1]); }); x.lineTo(pts[pts.length - 1][0], T + ph); x.closePath(); x.fillStyle = 'rgba(122,84,16,.35)'; x.fill();
  x.beginPath(); pts.forEach(function (p, i) { i ? x.lineTo(p[0], p[1]) : x.moveTo(p[0], p[1]); }); x.strokeStyle = C.ink; x.lineWidth = 2.6; x.stroke();
  x.strokeStyle = C.maroon; x.lineWidth = 2.5; x.beginPath(); x.moveTo(L, T); x.lineTo(L, T + ph); x.lineTo(L + pw, T + ph); x.stroke();
}
function drawChart(P, t) {
  var x = P.cx, s = P.cbs; x.setTransform(1, 0, 0, 1, 0, 0); x.clearRect(0, 0, P.chartEl.width, P.chartEl.height); x.drawImage(P.cbase, 0, 0);
  x.setTransform(s, 0, 0, s, 0, 0); var m = P.cm, px = m.L + t / m.dur * m.pw;
  x.strokeStyle = C.maroon; x.lineWidth = 3; x.beginPath(); x.moveTo(px, m.T - 4); x.lineTo(px, m.T + m.ph); x.stroke();
  x.fillStyle = C.maroon; x.beginPath(); x.moveTo(px - 6, m.T - 12); x.lineTo(px + 6, m.T - 12); x.lineTo(px, m.T - 3); x.closePath(); x.fill();
}

/* ---------- per-frame simulation state ---------- */
function vehPos(P, t) {
  var d = P.d;
  if (d.lab) { for (var i = 0; i < d.veh.length; i++) { P.vx[i] = P.S * .22; P.vy[i] = P.S * .6; P.vh[i] = 0; } return; }
  for (i = 0; i < d.veh.length; i++) {
    var p = d.veh[i][1], n = p.length, j = P.vi[i];
    while (j + 3 < n && p[j + 3] <= t) j += 3;
    while (j > 0 && p[j] > t) j -= 3;
    P.vi[i] = j;
    var x, y;
    if (j + 3 >= n) { x = p[j + 1]; y = p[j + 2]; }
    else { var f = clamp((t - p[j]) / (p[j + 3] - p[j] || 1), 0, 1); x = p[j + 1] + (p[j + 4] - p[j + 1]) * f; y = p[j + 2] + (p[j + 5] - p[j + 2]) * f;
      var dx = p[j + 4] - p[j + 1], dy = p[j + 5] - p[j + 2]; if (dx || dy) P.vh[i] = Math.atan2(dy, dx); }
    P.vx[i] = x * P.k + P.pad; P.vy[i] = y * P.k + P.pad;
  }
}
Panel.prototype.spawnFlow = function (r, born) {
  var F = this.d.flows, o = r * 9; if (this.anims.length > 110) return;
  this.anims.push({ veh: F[o + 1], kind: F[o + 2], node: F[o + 3], out: F[o + 4], born: born });
  if (F[o + 2] === 2) this.vact[F[o + 1]] = born + LIFE * .75;
};
Panel.prototype.spawnStamp = function (r, born) {
  if (this.stamps.length > 9) return; var o = r * 3;
  this.stamps.push({ veh: this.d.stamps[o + 1], code: this.d.stamps[o + 2], born: born, rot: (mulberry(r * 31 + 7)() - .5) * .35 });
};
var EVCAT = { fail: ['stk-cat-headset', 'missed', 'sad'], deg: ['stk-cat-stopwatch', 'fallback', 'sad'], recover: ['stk-cat-chip', 'simulated', 'glad'], restore: ['stk-cat-chip', 'simulated', 'glad'] };
function esc(v) { return String(v).replace(/[&<>]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]; }); }
Panel.prototype.react = function (g) {
  var box = $('.evbox', this.el), m = EVCAT[g.kind] || EVCAT.deg; if (!box) return;
  var old = box.querySelector('.evcat'); if (old) old.remove();
  var e = document.createElement('div'); e.className = 'evcat ' + m[2];
  e.innerHTML = '<i class="stk ' + m[0] + '" style="--s:128px"></i><div class="evt"><span class="stamp ' + m[1] + ' lg">' + esc(g.text) + '</span><span class="evs">' + esc(g.sub || '') + '</span></div>';
  box.appendChild(e); e.addEventListener('animationend', function (ev) { if (ev.target === e) e.remove(); });
};
var lastMiss = 0;
Panel.prototype.missFlash = function () {
  var now = performance.now(); if (now - lastMiss < 2600) return; lastMiss = now;
  var box = $('.evbox', this.el); if (!box) return; var old = box.querySelector('.msd'); if (old) old.remove();
  var e = document.createElement('span'); e.className = 'stamp missed msd'; e.textContent = 'Deadline missed'; box.appendChild(e);
  e.addEventListener('animationend', function () { e.remove(); });
};
Panel.prototype.seek = function (t) {
  var P = this, d = P.d; P.anims = []; P.stamps = []; P.bigs = []; P.vi.fill(0); P.vact.fill(0);
  var F = d.flows, n = F.length / 9, c = 0, r = 0, tk = t * 1000;
  var lifeS = .6; // sim seconds shown aged after a seek
  for (; r < n; r++) { var nx = c + F[r * 9]; if (nx > tk) break; c = nx; var age = (tk - nx) / 1000;
    if (age < lifeS && (F[r * 9 + 2] === 2 || r % 4 === 0)) P.spawnFlow(r, clk - age / lifeS * LIFE); }
  P.fptr = r; P.fcum = c;
  var St = d.stamps, ns = St.length / 3; c = 0;
  for (r = 0; r < ns; r++) { nx = c + St[r * 3]; if (nx > tk) break; c = nx; age = (tk - nx) / 1000; if (age < lifeS) P.spawnStamp(r, clk - age / lifeS * 1.2); }
  P.sptr = r; P.scum = c;
  P.gptr = 0; d.groups.forEach(function (g, gi) { if (g.t <= t) { P.gptr = gi + 1; if (t - g.t < 2) P.react(g); } });
  P.prevT = t;
};
Panel.prototype.advance = function (t) {
  var P = this, d = P.d, F = d.flows, n = F.length / 9, tk = t * 1000, rb = 10, lb = 3, sb = 1;
  while (P.fptr < n) { var nx = P.fcum + F[P.fptr * 9]; if (nx > tk) break; P.fcum = nx;
    var k = F[P.fptr * 9 + 2]; if (k === 2 ? rb-- > 0 : lb-- > 0) P.spawnFlow(P.fptr, clk); P.fptr++; }
  var St = d.stamps, ns = St.length / 3;
  while (P.sptr < ns) { nx = P.scum + St[P.sptr * 3]; if (nx > tk) break; P.scum = nx; if (sb-- > 0) { P.spawnStamp(P.sptr, clk); P.missFlash(); } P.sptr++; }
  while (P.gptr < d.groups.length && d.groups[P.gptr].t <= t) { P.react(d.groups[P.gptr]); P.gptr++; }
  P.prevT = t;
};
function helperDown(d, i, t) { for (var j = 0; j < d.events.length; j++) { var e = d.events[j]; if (e.kind === 'helper_fail' && e.helper === i && t >= e.t && t < e.t + e.dur) return true; } return false; }
function degraded(d, t) { for (var j = 0; j < d.spans.length; j++) { var s = d.spans[j]; if (s.kind === 'deg' && t >= s.t0 && t < s.t1) return s.e; } return null; }

/* ---------- drawing ---------- */
function plane(x, px, py, ang, size, fill) {
  x.save(); x.translate(px, py); x.rotate(ang); x.beginPath(); x.moveTo(size, 0); x.lineTo(-size * .8, -size * .6); x.lineTo(-size * .35, 0); x.lineTo(-size * .8, size * .6); x.closePath();
  x.save(); x.translate(2, 2); x.fillStyle = C.ink; x.fill(); x.restore();
  x.fillStyle = fill; x.strokeStyle = C.maroon; x.lineWidth = 1.6; x.lineJoin = 'round'; x.fill(); x.stroke();
  x.beginPath(); x.moveTo(size, 0); x.lineTo(-size * .35, 0); x.stroke(); x.restore();
}
function cross(x, px, py, r, col, lw) { x.strokeStyle = col; x.lineWidth = lw; x.lineCap = 'round'; x.beginPath(); x.moveTo(px - r, py - r); x.lineTo(px + r, py + r); x.moveTo(px + r, py - r); x.lineTo(px - r, py + r); x.stroke(); }
function drawHelper(P, i, t, qi) {
  var x = P.fgx, d = P.d, u = P.u * (d.lab ? 1.5 : 1), pos = P.hpos(i), hx = pos[0], hy = pos[1], down = helperDown(d, i, t);
  var cw = 66 * u, chh = 44 * u, q = d.q[i], o = qi * 3, wt = q[o], wb = q[o + 1], bz = q[o + 2];
  x.save(); x.translate(hx, hy); x.rotate(P.hrot[i]);
  // queue slips (stacked paper), borrowed = ochre
  if (!down) {
    var nsl = Math.min(wt, 8), r = mulberry(i * 101 + qi);
    for (var j = 0; j < nsl; j++) {
      var sy = -chh / 2 - 4 * u - j * 7.5 * u, sx = (j % 2 ? 2 : -2) * u + (j % 3) * .7 * u;
      x.save(); x.translate(sx, sy); x.rotate(((j % 3) - 1) * .05);
      x.fillStyle = C.ink; x.fillRect(-24 * u + 2, -4 * u + 2, 48 * u, 8.5 * u);
      x.fillStyle = j < wb ? C.ochre : C.sticker; x.fillRect(-24 * u, -4 * u, 48 * u, 8.5 * u); x.strokeStyle = C.maroon; x.lineWidth = 1.4 * u; x.strokeRect(-24 * u, -4 * u, 48 * u, 8.5 * u);
      x.beginPath(); x.moveTo(-18 * u, 0); x.lineTo(8 * u, 0); x.stroke(); x.restore();
    }
    if (wt > 8) { x.fillStyle = C.maroon; x.font = '900 ' + 15 * u + 'px "Londrina Solid"'; x.textAlign = 'left'; x.fillText('+' + (wt - 8), 28 * u, -chh / 2 - 40 * u); }
  }
  // cat mascot peeking from behind the card
  var ci = IMG.chip; if (ci) { x.save(); x.globalAlpha = down ? .5 : 1; x.translate(cw / 2 + 8 * u, -2 * u); x.rotate(.18); x.drawImage(ci, -17 * u, -26 * u, 40 * u, 40 * u); x.restore(); }
  // card
  x.fillStyle = C.ink; x.fillRect(-cw / 2 + 5 * u, -chh / 2 + 5 * u, cw, chh);
  x.fillStyle = down ? C.gray : C.sticker; x.fillRect(-cw / 2, -chh / 2, cw, chh);
  x.strokeStyle = C.maroon; x.lineWidth = 3 * u; x.strokeRect(-cw / 2, -chh / 2, cw, chh);
  x.fillStyle = C.maroon; x.font = '900 ' + 21 * u + 'px "Londrina Solid"'; x.textAlign = 'left'; x.textBaseline = 'alphabetic';
  x.font = '900 ' + (d.lab ? 15 : 21) * u + 'px "Londrina Solid"'; x.fillText(d.lab ? 'JETSON' : 'H' + d.helpers[i][0], -cw / 2 + 7 * u, chh / 2 - 9 * u);
  x.font = '400 ' + 11 * u + 'px "Londrina Solid"'; x.fillText('GPU HELPER', -cw / 2 + 7 * u, -chh / 2 + 13 * u);
  x.beginPath(); x.arc(cw / 2 - 11 * u, chh / 2 - 13 * u, 6 * u, 0, 6.3); x.fillStyle = bz && !down ? C.brick : C.sticker; x.fill(); x.lineWidth = 2 * u; x.stroke();
  // tape
  x.save(); x.translate(-cw / 2 + 10 * u, -chh / 2 - 1); x.rotate(-.5); x.fillStyle = 'rgba(222,205,170,.85)'; x.fillRect(-14 * u, -5 * u, 28 * u, 10 * u); x.strokeStyle = 'rgba(102,33,33,.3)'; x.lineWidth = 1; x.strokeRect(-14 * u, -5 * u, 28 * u, 10 * u); x.restore();
  if (down) { cross(x, 0, 0, 19 * u, C.brick, 5 * u); x.save(); x.rotate(-.12); x.fillStyle = C.brick; x.fillRect(-26 * u, chh / 2 + 4 * u, 52 * u, 16 * u); x.fillStyle = C.sticker; x.font = '900 ' + 14 * u + 'px "Londrina Solid"'; x.textAlign = 'center'; x.fillText('DOWN', 0, chh / 2 + 17 * u); x.restore(); }
  x.restore();
}
function drawFlow(P, a, f, u) {
  var x = P.fgx, vx = P.vx[a.veh], vy = P.vy[a.veh], bad = a.out >= 5 || a.out === 2, fade = f < .08 ? f / .08 : f > .82 ? Math.max(0, (1 - f) / .18) : 1;
  if (a.kind < 2) { // local ring
    var rad = 13 * u, p = clamp(f / .7, 0, 1), col = a.out >= 5 ? C.brick : a.kind === 1 ? C.olive : C.maroon;
    x.globalAlpha = fade * .9; x.strokeStyle = col; x.lineWidth = 3 * u; x.beginPath(); x.arc(vx, vy, rad, -1.57, -1.57 + 6.28 * p); x.stroke();
    if (a.kind === 1) { x.fillStyle = col; x.font = '900 ' + 10 * u + 'px "Londrina Solid"'; x.textAlign = 'center'; x.fillText('N', vx, vy - rad - 3 * u); }
    if (a.out >= 5 && p >= 1) cross(x, vx, vy, 6 * u, C.brick, 2.5 * u);
    x.globalAlpha = 1; return;
  }
  var hp = P.hpos(a.node >= 0 && a.node < P.d.helpers.length ? a.node : 0), hx = hp[0], hy = hp[1], ang = Math.atan2(hy - vy, hx - vx);
  x.globalAlpha = fade * .8; x.strokeStyle = bad ? C.brick : C.maroon; x.lineWidth = 2.4 * u; x.setLineDash([6 * u, 6 * u]);
  x.beginPath(); x.moveTo(vx, vy); x.lineTo(hx, hy); x.stroke(); x.setLineDash([]);
  x.globalAlpha = fade;
  var failX = a.out >= 5;
  if (f < .4) { var e = ease(f / .4); plane(x, vx + (hx - vx) * e, vy + (hy - vy) * e, ang, 9 * u, C.sticker); }
  else if (failX) cross(x, hx + (vx - hx) * .12, hy + (vy - hy) * .12, 7 * u, C.brick, 3 * u);
  else if (f >= .6 && a.out !== 3 && a.out !== 4) { var e2 = (f - .6) / .4; plane(x, hx + (vx - hx) * e2, hy + (vy - hy) * e2, ang + Math.PI, 7 * u, a.out === 2 ? C.ochre : C.hi); }
  x.globalAlpha = 1;
}
function drawStamp(P, s, f, u) {
  var x = P.fgx, sc = f < .18 ? easeOutBack(f / .18) : 1, al = f > .7 ? Math.max(0, (1 - f) / .3) : 1, vx = P.vx[s.veh], vy = P.vy[s.veh];
  var w = 54 * u, h = 25 * u; x.save(); x.globalAlpha = al; x.translate(vx + 22 * u, vy - 26 * u); x.rotate(s.rot); x.scale(sc, sc);
  x.fillStyle = C.ink; x.fillRect(-w / 2 + 3 * u, -h / 2 + 3 * u, w, h);
  x.fillStyle = C.sticker; x.fillRect(-w / 2, -h / 2, w, h); x.strokeStyle = C.brick; x.lineWidth = 2.5 * u; x.strokeRect(-w / 2, -h / 2, w, h);
  x.lineWidth = 1 * u; x.strokeRect(-w / 2 + 3 * u, -h / 2 + 3 * u, w - 6 * u, h - 6 * u);
  x.fillStyle = C.brick; x.font = '900 ' + 15 * u + 'px "Londrina Solid"'; x.textAlign = 'center'; x.textBaseline = 'middle'; x.fillText(MISS_WORD[s.code] || 'MISSED', 0, 1 * u);
  cross(x, 0, 0, h * .9, C.brick, 3 * u); x.restore();
}
function drawBig(P, b, f) {
  var x = P.fgx, g = b.g, S0 = P.S, u = P.u, sc = f < .14 ? easeOutBack(f / .14) : 1, al = f > .8 ? Math.max(0, (1 - f) / .2) : 1;
  var col = g.kind === 'fail' ? C.brick : g.kind === 'recover' || g.kind === 'restore' ? C.olive : C.ochre, tcol = g.kind === 'deg' ? C.maroon : C.sticker;
  x.save(); x.globalAlpha = al; x.translate(S0 / 2, S0 * (g.kind === 'fail' ? .38 : .3)); x.rotate(g.kind === 'recover' ? .06 : -.1); x.scale(sc * (1 + (1 - f) * .02), sc);
  var w = S0 * .82, h = 128 * u;
  x.fillStyle = C.ink; x.fillRect(-w / 2 + 9 * u, -h / 2 + 9 * u, w, h);
  x.fillStyle = g.kind === 'deg' ? C.sticker : col; x.fillRect(-w / 2, -h / 2, w, h);
  x.strokeStyle = g.kind === 'deg' ? col : C.sticker; x.lineWidth = 5 * u; x.strokeRect(-w / 2 + 10 * u, -h / 2 + 10 * u, w - 20 * u, h - 20 * u);
  x.lineWidth = 2 * u; x.strokeRect(-w / 2 + 18 * u, -h / 2 + 18 * u, w - 36 * u, h - 36 * u);
  x.fillStyle = g.kind === 'deg' ? col : tcol; x.textAlign = 'center'; x.textBaseline = 'middle';
  x.font = '900 ' + 62 * u + 'px "Londrina Solid", Impact'; x.fillText(g.text, 0, -10 * u);
  x.font = '17px Schoolbell'.replace('17', 18 * u); x.fillStyle = g.kind === 'deg' ? C.maroon : tcol; x.fillText(g.sub || '', 0, 36 * u);
  x.restore();
}
Panel.prototype.draw = function (t) {
  var P = this, x = P.fgx, d = P.d, u = P.u, S0 = P.S, i;
  x.clearRect(0, 0, S0, S0); x.lineJoin = 'round'; x.lineCap = 'round';
  vehPos(P, t);
  var qi = Math.min(d.ns - 1, Math.floor(t / d.dtq));
  // helper first (below vehicles), but flow lines under helpers
  var tmp = P.anims;
  var a, f;
  for (i = 0; i < d.helpers.length; i++) drawHelper(P, i, t, qi);
  // vehicles
  var sp = P.sprites, sw = sp.W, sh = sp.H, vs = d.lab ? 1 : 1;
  for (i = 0; i < d.veh.length; i++) {
    var hx = P.vx[i], hy = P.vy[i], ang = P.vh[i];
    x.save(); x.translate(hx + 2.5 * u, hy + 2.5 * u); x.rotate(ang); x.drawImage(sp.s, -sw / 2, -sh / 2, sw, sh); x.restore();
    x.save(); x.translate(hx, hy); x.rotate(ang); x.drawImage(clk < P.vact[i] ? sp.o : sp.n, -sw / 2, -sh / 2, sw, sh); x.restore();
  }
  if (d.lab) { x.fillStyle = C.maroon; x.font = '900 ' + 20 * u + 'px "Londrina Solid"'; x.textAlign = 'center'; x.fillText('PI-LIKE REQUESTER', P.vx[0], P.vy[0] + 52 * u); }
  for (i = 0; i < tmp.length; i++) { a = tmp[i]; f = (clk - a.born) / LIFE; if (f >= 0 && f <= 1) drawFlow(P, a, f, u); }
  for (i = 0; i < P.stamps.length; i++) { var s = P.stamps[i]; f = (clk - s.born) / 1.3; if (f >= 0 && f <= 1) drawStamp(P, s, f, u); }
  // degradation torn overlay
  var dg = degraded(d, t);
  if (dg) {
    x.save(); x.fillStyle = 'rgba(142,45,31,.30)'; x.fill(P.torn.p, 'evenodd');
    x.strokeStyle = C.brick; x.lineWidth = 3 * u; x.setLineDash([10 * u, 6 * u]); x.stroke(P.torn.q); x.setLineDash([]);
    var lw = 300 * u; x.translate(S0 - lw - 28 * u, S0 - 54 * u); x.rotate(-.03); x.fillStyle = C.ink; x.fillRect(4 * u, 4 * u, lw, 30 * u); x.fillStyle = C.brick; x.fillRect(0, 0, lw, 30 * u);
    x.fillStyle = C.sticker; x.font = '400 ' + 20 * u + 'px "Londrina Solid"'; x.textAlign = 'center'; x.textBaseline = 'middle'; x.fillText('LINKS DEGRADED  LAT x' + dg.lat_mult + '  BW x' + dg.bw_mult, lw / 2, 16 * u); x.restore();
  }
  // gc
  if (P.anims.length) P.anims = P.anims.filter(function (z) { return clk - z.born <= LIFE; });
  if (P.stamps.length) P.stamps = P.stamps.filter(function (z) { return clk - z.born <= 1.3; });
};

/* ---------- HUD ---------- */
function setTxt(el, v) { if (el.textContent !== v) el.textContent = v; }
Panel.prototype.hud = function (t) {
  var P = this, d = P.d, pr = d.pre, o = cum(pr.off, t), tm = cum(pr.tim, t), fr = cum(pr.fr, t), fm = cum(pr.fm, t), br = cum(pr.br, t), bm = cum(pr.bm, t);
  var rate = o > 0 ? tm / o : null, pp = fr > 0 ? 100 * (fm / fr - (br > 0 ? bm / br : 0)) : 0, ut = t > 0 ? cum(pr.busy, t) / t : 0;
  var qi = Math.min(d.ns - 1, Math.floor(t / d.dtq)), tot = 0, mx = 0, h;
  for (h = 0; h < d.q.length; h++) { var w = d.q[h][qi * 3]; tot += w; if (w > mx) mx = w; }
  var fullU = d.sum_helpers.reduce(function (a, b) { return a + b.utilization; }, 0) / d.sum_helpers.length;
  var fgpp = d.sum.foreground_interference ? d.sum.foreground_interference.fg_miss_change_pp : 0;
  setTxt(P.tv[0], rate === null ? '-' : (rate * 100).toFixed(1) + '%');
  setTxt(P.tsub[0], 'full run ' + (d.sum.timely_useful_rate * 100).toFixed(1) + '%');
  setTxt(P.tv[1], (pp >= 0 ? '+' : '') + pp.toFixed(1) + ' pp');
  setTxt(P.tsub[1], 'vs B0 baseline; full run ' + (fgpp >= 0 ? '+' : '') + fgpp.toFixed(1) + ' pp');
  setTxt(P.tv[2], (ut * 100).toFixed(0) + '%');
  setTxt(P.tsub[2], 'full run ' + (fullU * 100).toFixed(0) + '%');
  setTxt(P.tv[3], (tot / d.q.length).toFixed(1));
  setTxt(P.tsub[3], 'peak helper now: ' + mx + ' waiting');
  P.tiles[0].classList.toggle('alert', rate !== null && rate < .9);
  P.tiles[1].classList.toggle('alert', pp >= 2);
  drawChart(P, t);
};

/* ---------- scrub bar ---------- */
var scrubc = $('#scrubc'), sx = scrubc.getContext('2d'), scrubInfo = null;
function drawScrub() {
  var w = scrubc.clientWidth, h = scrubc.clientHeight, bs = Math.min(2, (window.devicePixelRatio || 1) * stageScale);
  if (scrubc.width !== Math.round(w * bs)) { scrubc.width = Math.round(w * bs); scrubc.height = Math.round(h * bs); }
  sx.setTransform(bs, 0, 0, bs, 0, 0); sx.clearRect(0, 0, w, h);
  var y = h / 2 - 6, L = 14, R = w - 14, dur = S.dur, px = L + S.t / dur * (R - L);
  sx.lineCap = 'round'; sx.lineJoin = 'round';
  var d = panels[0] && panels[0].d;
  if (d) d.spans.forEach(function (sp) { var a = L + sp.t0 / dur * (R - L), b = L + Math.min(sp.t1, dur) / dur * (R - L); sx.fillStyle = sp.kind === 'fail' ? 'rgba(142,45,31,.45)' : 'rgba(122,84,16,.5)'; sx.fillRect(a, y - 9, b - a, 18); sx.strokeStyle = sp.kind === 'fail' ? C.brick : C.ochre; sx.lineWidth = 2; sx.strokeRect(a, y - 9, b - a, 18); });
  sx.strokeStyle = C.maroon; sx.lineWidth = 4; sx.beginPath(); sx.moveTo(L, y); for (var xx = L; xx < R; xx += 40) sx.lineTo(xx + 40, y + ((xx / 40) % 2 ? 1.2 : -1.2)); sx.stroke();
  sx.lineWidth = 2; sx.fillStyle = C.maroon; sx.font = '14px Schoolbell'; sx.textAlign = 'center';
  for (var tt = 0; tt <= dur; tt += (dur > 70 ? 10 : 10)) { var tx = L + tt / dur * (R - L); sx.beginPath(); sx.moveTo(tx, y - 7); sx.lineTo(tx, y + 7); sx.stroke(); if (tt % 20 === 0) sx.fillText(tt + 's', tx, y + 24); }
  if (d) d.groups.forEach(function (g) { if (g.kind === 'recover' || g.kind === 'restore') return; var tx = L + g.t / dur * (R - L); sx.fillStyle = g.kind === 'fail' ? C.brick : C.ochre; sx.strokeStyle = C.maroon; sx.lineWidth = 2; sx.beginPath(); sx.moveTo(tx, y - 10); sx.lineTo(tx, y - 28); sx.lineTo(tx + 20, y - 22); sx.lineTo(tx, y - 16); sx.stroke(); sx.fill(); });
  sx.fillStyle = C.ink; sx.beginPath(); sx.arc(px + 2.5, y + 2.5, 13, 0, 6.3); sx.fill();
  sx.fillStyle = C.sticker; sx.strokeStyle = C.maroon; sx.lineWidth = 3.5; sx.beginPath(); sx.arc(px, y, 13, 0, 6.3); sx.fill(); sx.stroke();
  sx.fillStyle = C.maroon; sx.beginPath(); sx.arc(px, y, 4, 0, 6.3); sx.fill();
}

/* ---------- main loop ---------- */
var last = performance.now();
function frame(now) {
  var dt = Math.min(.1, (now - last) / 1000); last = now;
  try {
    var moved = false;
    if (S.playing && !busy) {
      var nt = S.t + dt * S.speed; clk += dt;
      if (nt >= S.dur) { nt = S.dur; setPlaying(false); }
      S.t = nt; panels.forEach(function (p) { p.advance(nt); }); moved = true;
    }
    if (moved || dirty) {
      panels.forEach(function (p) { p.draw(S.t); });
      if (now - lastHud > 90 || dirty) { lastHud = now; panels.forEach(function (p) { p.hud(S.t); }); setTxt($('#clock'), 't ' + fmtT(S.t) + ' / ' + S.dur + ' s'); $('#seek').value = String(Math.round(S.t / S.dur * 1000)); drawScrub(); }
      dirty = false; dbg.frames++;
    }
  } catch (e) { dbg.errors.push(String(e && e.stack || e)); }
  requestAnimationFrame(frame);
}

/* ---------- control wiring ---------- */
function setPlaying(v) { S.playing = v; $('#play').textContent = v ? 'Pause' : (S.t >= S.dur ? 'Replay' : 'Play'); dirty = true; }
function seekTo(t) { S.t = clamp(t, 0, S.dur); panels.forEach(function (p) { p.seek(S.t); }); dirty = true; if (!S.playing) $('#play').textContent = 'Play'; }
$('#play').onclick = function () { if (!S.playing && S.t >= S.dur) seekTo(0); setPlaying(!S.playing); };
$('#rewind').onclick = function () { seekTo(0); };
$('#seek').addEventListener('input', function (e) { seekTo(e.target.value / 1000 * S.dur); });
(function () { var b = $('#speeds'); SPEEDS.forEach(function (s) { var el = document.createElement('button'); el.textContent = s + 'x'; el.onclick = function () { S.speed = s; mark(); }; b.appendChild(el); }); function mark() { Array.prototype.forEach.call(b.children, function (c, i) { c.classList.toggle('on', SPEEDS[i] === S.speed); }); } window.__markSpeed = mark; mark(); })();
$('#cmpbtn').onclick = function () { setCompare(S.pols.length < 2); };
function setCompare(on) {
  if (on && S.pols.length < 2) S.pols.push(S.pols[0] === 'B4' ? 'B2' : 'B4');
  if (!on) S.pols.length = 1;
  rebuild(false);
}
document.addEventListener('keydown', function (e) {
  if (e.target && e.target.tagName === 'INPUT' && e.target.type !== 'range') return;
  if (e.code === 'Space') { e.preventDefault(); $('#play').click(); }
  else if (e.code === 'ArrowRight') seekTo(S.t + 2); else if (e.code === 'ArrowLeft') seekTo(S.t - 2); else if (e.code === 'Home') seekTo(0);
});
(function () {
  var cb = $('#calbtn'), cp = $('#calpanel'), c = window.CALIB;
  var h = '<h2>Measured vs assumed</h2><p style="margin:0 0 6px">This is a <b>simulation</b>. Only the rows marked <span class="stamp measured sm">Measured</span> come from measured board runs; everything marked <span class="stamp fallback sm">Assumed</span> was chosen by the simulator author.</p>' +
    '<div class="runs">Run IDs: CPU <code>' + c.runs.CPU + '</code>; CUDA <code>' + c.runs.CUDA + '</code>; CLOCK <code>' + c.runs.CLOCK + '</code></div><h3><span class="stamp measured sm">Measured</span> service time, min / p50 / p95 / p99 / max</h3><table class="scrap"><tr><th>Quantity</th><th>Value</th><th>Source run</th></tr>';
  c.measured.forEach(function (r) { h += '<tr><td>' + r[0] + '</td><td>' + r[1] + '</td><td>' + r[2] + '</td></tr>'; });
  h += '</table><h3>Derived from measured values</h3><ul>' + c.derived.map(function (s) { return '<li>' + s + '</li>'; }).join('') + '</ul><h3><span class="stamp fallback sm">Assumed</span> not measured</h3><ul>' + c.assumed.map(function (s) { return '<li>' + s + '</li>'; }).join('') + '</ul><p style="margin:10px 0 0;font-size:17px"><b>Caveats.</b> ' + c.caveat + ' Source: presentation/sim/CALIBRATION.md.</p>';
  cp.innerHTML = h;
  cb.onclick = function () { var open = cp.hidden; cp.hidden = !open; cp.classList.toggle('open', open); cb.setAttribute('aria-expanded', String(open)); };
})();

/* ---------- build / rebuild ---------- */
function buildTop() {
  var sc = $('#scen'); sc.innerHTML = '';
  Object.keys(FM.index).forEach(function (k) { var b = document.createElement('button'); b.className = 'band btn' + (k === S.scen ? ' on' : ''); b.textContent = SCEN_LABEL[k] || k; b.onclick = function () { if (k !== S.scen) changeScenario(k); }; sc.appendChild(b); });
  $('#cmpbtn').setAttribute('aria-pressed', String(S.pols.length > 1));
  $('#cmpbtn').textContent = S.pols.length > 1 ? 'Compare: on' : 'Compare';
}
function rebuild(resetT) {
  var my = ++gen, main = $('#main'), keepT = resetT ? 0 : S.t;
  return Promise.all(S.pols.map(function (p) { return load(S.scen, p); })).then(function (ds) {
    if (my !== gen) return;
    main.className = S.pols.length > 1 ? 'compare' : 'single'; main.innerHTML = '';
    var els = ds.map(function (d, k) { var el = buildPanel(k, d, S.pols.length > 1); main.appendChild(el); return el; });
    S.dur = ds[0].duration; panels = [];
    return (document.fonts && document.fonts.ready || Promise.resolve()).then(function () {
      if (my !== gen) return;
      panels = ds.map(function (d, k) { return new Panel(k, d, els[k]); });
      buildTop(); seekTo(keepT); dirty = true;
      setTimeout(function () { var s = FM.index[S.scen]; POLS.forEach(function (p) { if (S.pols.indexOf(p) < 0) load(S.scen, p).catch(function () {}); }); }, 1500);
    });
  }).catch(function (e) { var er = $('#err'); er.hidden = false; er.textContent = 'Data failed to load: ' + e.message; dbg.errors.push(String(e)); });
}
function changeScenario(k) {
  if (busy) return; busy = true; var main = $('#main');
  main.classList.add('pan-out');
  setTimeout(function () {
    S.scen = k; S.t = 0; setPlaying(false); flyPlane();
    rebuild(true).then(function () { main.classList.remove('pan-out'); main.classList.add('pan-in'); setTimeout(function () { main.classList.remove('pan-in'); busy = false; }, 880); });
  }, 850);
}
window.addEventListener('resize', function () { fit(); panels.forEach(function (p) { p.layout(); }); dirty = true; });
function flyPlane() { var p = $('#plane'); if (!p) return; p.classList.remove('fly'); void p.offsetWidth; p.classList.add('fly'); }
window.addEventListener('message', function (e) {
  var m = e.data;
  if (m && m.type === 'fleetmesh-deck') { // deck contract: cmd 'replay' restarts, 'live' just plays on
    if (m.cmd === 'replay') { seekTo(0); setPlaying(true); } else if (!S.playing && S.t < S.dur) setPlaying(true);
    flyPlane(); return;
  }
  if (!m || m.fm !== 'set') return;
  if (m.speed) { S.speed = m.speed; window.__markSpeed(); }
  var need = false;
  if (m.scenario && FM.index[m.scenario] && m.scenario !== S.scen) { S.scen = m.scenario; S.t = 0; need = true; }
  if (m.policy && m.policy !== S.pols[0]) { S.pols[0] = m.policy; need = true; }
  if ('compare' in m) { if (m.compare) { S.pols[1] = m.compare; } else S.pols.length = 1; need = true; }
  var go = function () { if (typeof m.t === 'number') seekTo(m.t); if ('play' in m) setPlaying(!!m.play); };
  if (need) rebuild(false).then(go); else go();
});
setInterval(function () { document.documentElement.setAttribute('data-fm', 'frames=' + dbg.frames + ' errors=' + dbg.errors.length + (dbg.errors.length ? ' ' + dbg.errors[0].slice(0, 200) : '')); }, 250);
window.FMViewer = { state: S, seek: seekTo, play: function (v) { setPlaying(v !== false); } };

fit();
$('#title').getAttribute('data-jitter') !== null && jitter($('#title'));
buildTop();
rebuild(false).then(function () {
  if (Q.get('autoplay') === '1' || Q.get('replay') === '1') setPlaying(true);
  flyPlane();
  if (EMBED) panels.length && (dirty = true);
  requestAnimationFrame(frame);
});
})();
