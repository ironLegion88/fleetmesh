/* Native SVG charts for the held-out results. Each function(slide, ctx) returns an SVG string for the chart box.
   Data: data/heldout.json (window.DECK.heldout). Ink, paper and stamp colours come from tokens.css.
   Dense chart text uses the neutral chart typeface set in deck.css (.chartbox .axis-t / .lab-t); big numbers keep the display face. */
(function (g) {
  const C = {};
  const M = 'var(--maroon)', INK = 'var(--ink)', BR = 'var(--brick)', OC = 'var(--ochre)', OL = 'var(--olive)', SL = 'var(--slate)', PH = 'var(--paper-hi)';
  const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;');
  const lin = (v, a, b, p, q) => p + (q - p) * (v - a) / (b - a);
  const T = (x, y, t, o = {}) => `<text class="${o.cls || 'axis-t'}" x="${x}" y="${y}" text-anchor="${o.a || 'middle'}"${o.st ? ` style="${o.st}"` : ''}${o.rot ? ` transform="rotate(${o.rot} ${x} ${y})"` : ''}>${esc(t)}</text>`;
  const axes = (x0, x1, yt, yb) => `<path d="M${x0} ${yb}H${x1}" stroke="${M}" stroke-width="5"/><path d="M${x0} ${yt}V${yb}" stroke="${M}" stroke-width="5"/>`;
  const grid = (x0, x1, y) => `<path d="M${x0} ${y}H${x1}" stroke="${M}" stroke-width="2" stroke-dasharray="4 6" opacity=".4"/>`;
  const POL = { B0: SL, B1: BR, B2: OC, 'B3-A100': M, 'B3-A200': M, 'B3-A400': M, B4: OL, 'B4-onnx': OL, B5: INK };
  const LAB = { 'B3-A100': 'B3 100', 'B3-A200': 'B3 200', 'B3-A400': 'B3 400' };
  const ORDER = ['B0', 'B1', 'B2', 'B3-A100', 'B3-A200', 'B3-A400', 'B4', 'B4-onnx', 'B5'];
  const H = () => window.DECK.heldout;
  const svg = (inner, w = 1200, h = 600) => `<svg viewBox="0 0 ${w} ${h}">${inner}</svg>`;

  /* ---- useful rate against the foreground tail cost, MAIN and HEAVY side by side (same axes) ---- */
  C.tradeoff = () => {
    const A = H().arms, W = 1250, HT = 690, yt = 80, yb = 520, ya = 90.4, yz = 94.6, xa = -1.2, xz = 16.6;
    /* label offsets in px: dx, dy, text-anchor; a leader line joins the dot to its label */
    const OFF = {
      MAIN: { B0: [46, -30, 'start'], B1: [34, 46, 'start'], B2: [50, -42, 'start'], B5: [-48, 46, 'end'], B4: [50, 30, 'start'], 'B3-A100': [-6, -50, 'middle'], 'B3-A200': [10, -58, 'start'], 'B3-A400': [50, -30, 'start'], 'B4-onnx': [-56, 40, 'end'] },
      HEAVY: { B0: [46, -30, 'start'], B1: [40, 40, 'start'], B2: [-2, -44, 'middle'], B5: [-48, 46, 'end'], B4: [50, 32, 'start'], 'B3-A100': [-6, -50, 'middle'], 'B3-A200': [10, -58, 'start'], 'B3-A400': [50, -30, 'start'], 'B4-onnx': [48, 44, 'start'] }
    };
    let o = '';
    [['MAIN', 120, 610, 'Jittered foreground, 100 ms period'], ['HEAVY', 735, 1225, 'Steady foreground, 50 ms period']].forEach(([cond, x0, x1, ttl], pi) => {
      o += T((x0 + x1) / 2, 40, ttl, { cls: 'lab-t', st: 'font-size:28px' });
      for (let v = 91; v <= 94; v++) { const y = lin(v, ya, yz, yb, yt); o += grid(x0, x1, y); o += T(x0 - 12, y + 8, v, { a: 'end', st: 'font-size:26px' }); }
      for (let v = 0; v <= 15; v += 5) { const x = lin(v, xa, xz, x0, x1); o += `<path d="M${x} ${yb}v10" stroke="${M}" stroke-width="3"/>` + T(x, yb + 42, v, { st: 'font-size:26px' }); }
      o += axes(x0, x1, yt - 10, yb) + T((x0 + x1) / 2, yb + 90, 'Foreground p99 added (ms)', { st: 'font-size:28px' });
      ORDER.forEach((a, k) => {
        const m = A[cond][a], x = lin(m.p99_delta_ms.mean, xa, xz, x0, x1), y = lin(m.timely_useful_rate_pp.mean, ya, yz, yb, yt);
        const xl = lin(m.p99_delta_ms.min, xa, xz, x0, x1), xr = lin(m.p99_delta_ms.max, xa, xz, x0, x1);
        const yl = lin(m.timely_useful_rate_pp.min, ya, yz, yb, yt), yu = lin(m.timely_useful_rate_pp.max, ya, yz, yb, yt), c = POL[a];
        const d = 500 + k * 90, off = OFF[cond][a], lx = x + off[0], ly = y + off[1];
        o += `<g class="a-fade" style="--d:${d}ms"><path d="M${xl} ${y}H${xr}M${x} ${yu}V${yl}" stroke="${c}" stroke-width="4" opacity=".6"/>`;
        o += `<path d="M${x} ${y}L${lx - (off[2] === 'start' ? 6 : off[2] === 'end' ? -6 : 0)} ${ly + (off[1] > 0 ? -22 : 6)}" stroke="${c}" stroke-width="2.5" opacity=".8"/>`;
        if (a.startsWith('B3')) o += `<rect x="${x - 12}" y="${y - 12}" width="24" height="24" fill="${c}" stroke="${PH}" stroke-width="2" transform="rotate(45 ${x} ${y})"/>`;
        else if (a === 'B4-onnx') o += `<circle cx="${x}" cy="${y}" r="13" fill="${PH}" stroke="${c}" stroke-width="6"/>`;
        else o += `<circle cx="${x}" cy="${y}" r="14" fill="${c}" stroke="${PH}" stroke-width="2.5"/>`;
        o += T(lx, ly, LAB[a] || a, { cls: 'lab-t', a: off[2], st: `font-size:26px;fill:${c}` }) + '</g>';
      });
    });
    o += T(30, 300, 'Timely useful (% of 240 offers)', { rot: -90, st: 'font-size:27px' });
    o += `<g class="a-pop" style="--d:1500ms">${T(120, 654, 'dot = mean of three blocks; bars = min to max across the three blocks; diamonds = B3, ring = B4-onnx', { a: 'start', st: 'font-size:23px;opacity:.9' })}</g>`;
    return svg(o, W, HT);
  };

  /* ---- B3 allowance: three small multiples ---- */
  C.allowance = () => {
    const A = H().arms, xs = [100, 200, 400], panels = [['admission_pct', 'Helper decisions|accepted (%)', 0, 100], ['borrowed_ms_per_s', 'Borrowed service|time (ms/s)', 0, 320], ['p99_delta_ms', 'Foreground p99|added (ms)', 0, 14]];
    let o = '';
    panels.forEach(([k, ttl, lo, hi], i) => {
      const x0 = 110 + i * 395, x1 = x0 + 290, yt = 120, yb = 440;
      ttl.split('|').forEach((ln, li) => { o += T((x0 + x1) / 2, 44 + li * 32, ln, { cls: 'lab-t', st: 'font-size:26px' }); });
      for (let q = 0; q <= 2; q++) { const v = lo + (hi - lo) * q / 2, y = lin(v, lo, hi, yb, yt); o += grid(x0, x1, y) + T(x0 - 10, y + 8, Math.round(v), { a: 'end', st: 'font-size:26px' }); }
      xs.forEach((a, j) => { const x = lin(j, -.4, 2.4, x0, x1); o += `<path d="M${x} ${yb}v10" stroke="${M}" stroke-width="3"/>` + T(x, yb + 42, a, { st: 'font-size:26px' }); });
      o += axes(x0, x1, yt - 10, yb) + T((x0 + x1) / 2, yb + 88, 'allowance (ms per s)', { st: 'font-size:25px' });
      [['MAIN', M, '', 'c'], ['HEAVY', SL, '14 9', 's']].forEach(([cond, c, dash, mk], ci) => {
        const pts = ['B3-A100', 'B3-A200', 'B3-A400'].map((a, j) => { const v = A[cond][a][k]; return [lin(j, -.4, 2.4, x0, x1), lin(typeof v === 'object' ? v.mean : v, lo, hi, yb, yt), typeof v === 'object' ? v.mean : v]; });
        o += `<polyline class="a-draw" pathLength="1" style="--d:${500 + i * 150}ms" points="${pts.map(p => p[0] + ',' + p[1]).join(' ')}" fill="none" stroke="${c}" stroke-width="6" stroke-dasharray="${dash || 'none'}" stroke-linecap="round"/>`;
        pts.forEach((p, j) => {
          o += mk === 'c' ? `<circle class="a-pop" style="--d:${900 + j * 90}ms" cx="${p[0]}" cy="${p[1]}" r="10" fill="${c}" stroke="${PH}" stroke-width="2"/>`
            : `<rect class="a-pop" style="--d:${900 + j * 90}ms" x="${p[0] - 9}" y="${p[1] - 9}" width="18" height="18" fill="${PH}" stroke="${c}" stroke-width="5"/>`;
          if (ci === 0) o += T(p[0], p[1] - 20, Math.round(p[2] * (k === 'p99_delta_ms' ? 10 : 1)) / (k === 'p99_delta_ms' ? 10 : 1), { cls: 'val-t', st: 'font-size:30px' });
        });
      });
    });
    o += `<path d="M830 556H880" stroke="${M}" stroke-width="6"/><circle cx="855" cy="556" r="9" fill="${M}"/>${T(895, 565, 'MAIN', { a: 'start', st: 'font-size:25px' })}<path d="M1010 556H1060" stroke="${SL}" stroke-width="6" stroke-dasharray="10 7"/><rect x="1026" y="547" width="18" height="18" fill="${PH}" stroke="${SL}" stroke-width="5"/>${T(1075, 565, 'HEAVY', { a: 'start', st: 'font-size:25px' })}`;
    return svg(o, 1250, 600);
  };

  /* ---- B4: predicted against measured admission, and why HEAVY admitted nothing ---- */
  C.b4 = () => {
    const P = H().predicted_vs_measured, x0 = 100, x1 = 540, yt = 90, yb = 440;
    let o = grid(x0, x1, yt) + grid(x0, x1, (yt + yb) / 2);
    [0, 50, 100].forEach(v => { o += T(x0 - 10, lin(v, 0, 100, yb, yt) + 8, v, { a: 'end', st: 'font-size:26px' }); });
    o += T(320, 52, 'Helper decisions accepted (%)', { cls: 'lab-t', st: 'font-size:26px' });
    const slot = (x1 - x0) / P.length;
    P.forEach((p, i) => {
      const cx = x0 + slot * (i + .5), w = 50, d = 500 + i * 140;
      const yp = lin(p.predicted_pct, 0, 100, yb, yt), ym = lin(p.measured_pct, 0, 100, yb, yt);
      o += `<rect class="a-grow" style="--d:${d}ms" x="${cx - w - 3}" y="${yp}" width="${w}" height="${yb - yp}" fill="var(--paper-lo)" stroke="${M}" stroke-width="3" stroke-dasharray="9 6"/>`;
      o += `<rect class="a-grow" style="--d:${d + 120}ms" x="${cx + 3}" y="${ym}" width="${w}" height="${Math.max(yb - ym, 2)}" fill="${OL}" stroke="${M}" stroke-width="3"/>`;
      o += T(cx - w / 2 - 3, yp - 10, Math.round(p.predicted_pct), { cls: 'val-t', st: 'font-size:30px;opacity:.6' }) + T(cx + w / 2 + 3, ym - 10, Math.round(p.measured_pct), { cls: 'val-t', st: 'font-size:34px' });
      o += T(cx, yb + 40, p.condition, { cls: 'lab-t', st: 'font-size:24px' }) + T(cx, yb + 70, p.arm, { cls: 'lab-t', st: 'font-size:24px' });
    });
    o += axes(x0, x1, yt - 10, yb);
    o += `<rect x="${x0}" y="560" width="30" height="20" fill="var(--paper-lo)" stroke="${M}" stroke-width="3" stroke-dasharray="6 4"/>${T(x0 + 40, 578, 'replay prediction', { a: 'start', st: 'font-size:24px' })}<rect x="${x0 + 250}" y="560" width="30" height="20" fill="${OL}" stroke="${M}" stroke-width="3"/>${T(x0 + 290, 578, 'measured', { a: 'start', st: 'font-size:24px' })}`;
    /* right: HEAVY schedule. Top: one 250 ms cycle. Bottom: zoom on the first 32 ms. */
    const px0 = 650, px1 = 1215, sx = (t) => lin(t, 0, 250, px0, px1);
    o += T((px0 + px1) / 2, 46, 'HEAVY: one 250 ms cycle', { cls: 'lab-t', st: 'font-size:26px' });
    for (let t = 0; t <= 250; t += 50) {
      o += `<path class="a-fade" style="--d:${700 + t * 3}ms" d="M${sx(t)} 96V176" stroke="${INK}" stroke-width="6"/>` + T(sx(t), 84, t, { st: 'font-size:23px' });
      if (t < 250) o += `<rect class="a-grow" style="--d:${700 + t * 3}ms" x="${sx(t)}" y="112" width="${lin(25, 0, 250, 0, px1 - px0)}" height="44" fill="${M}"/>`;
    }
    o += T(px0, 208, 'foreground release every 50 ms', { a: 'start', st: 'font-size:23px' });
    o += `<g class="a-pop" style="--d:1500ms"><path d="M${sx(3)} 262V218" stroke="${BR}" stroke-width="6"/><path d="M${sx(13)} 262V218" stroke="${BR}" stroke-width="6"/>` + T(px0 + 90, 250, 'borrowed burst pair at the start of each cycle', { a: 'start', st: 'font-size:23px' }) + '</g>';
    const zx0 = 650, zx1 = 1215, zs = (t) => lin(t, 0, 32, zx0, zx1);
    o += `<g class="a-fade" style="--d:1700ms">`;
    o += T((zx0 + zx1) / 2, 296, 'zoom: first 32 ms after a release', { cls: 'lab-t', st: 'font-size:24px' });
    o += `<rect x="${zs(0)}" y="372" width="${zs(25) - zs(0)}" height="44" fill="${M}"/>` + T(zs(12.5), 402, 'foreground running', { st: `font-size:22px;fill:${PH}` });
    o += `<path d="M${zs(0)} 330V440" stroke="${INK}" stroke-width="6"/>` + T(zs(0) + 12, 346, 'release', { a: 'start', st: 'font-size:22px' });
    [3, 13].forEach(t => { o += `<path d="M${zs(t)} 488V434" stroke="${BR}" stroke-width="7"/><path d="M${zs(t) - 12} 452L${zs(t)} 426L${zs(t) + 12} 452z" fill="${BR}"/>`; });
    o += `<path d="M${zs(2)} 508H${zs(16)}M${zs(2)} 496V520M${zs(16)} 496V520" stroke="${BR}" stroke-width="4" fill="none"/>` + T((zs(2) + zs(16)) / 2, 546, 'arrivals 2 to 16 ms after a release', { st: `font-size:23px;fill:${BR};font-weight:700` });
    for (let t = 0; t <= 30; t += 10) o += `<path d="M${zs(t)} 560v8" stroke="${M}" stroke-width="3"/>` + T(zs(t), 592, t + ' ms', { st: 'font-size:21px' });
    o += '</g>';
    o += T(px0, 632, 'The guard saw a busy foreground at every arrival:', { a: 'start', st: 'font-size:24px;font-weight:700' });
    o += T(px0, 662, '363 of 363 decisions refused.', { a: 'start', st: 'font-size:24px;font-weight:700' });
    o += T(x0, 628, 'The replay assumed arrivals spread', { a: 'start', st: 'font-size:22px;opacity:.9' }) + T(x0, 656, 'evenly across the cycle.', { a: 'start', st: 'font-size:22px;opacity:.9' });
    return svg(o, 1250, 690);
  };

  /* ---- start-up transient ---- */
  C.cold = () => {
    const cs = H().cold_start, x0 = 100, x1 = 620, yt = 90, yb = 440, N = 21, mx = 45;
    let o = T((x0 + x1) / 2, 50, 'Requests not committed in time, by offer index', { cls: 'lab-t', st: 'font-size:24px' });
    const bw = (x1 - x0) / N;
    o += `<rect x="${x0}" y="${yt - 10}" width="${bw * 6}" height="${yb - yt + 10}" fill="${BR}" opacity=".12"/>`;
    [0, 20, 40].forEach(v => { const y = lin(v, 0, mx, yb, yt); o += grid(x0, x1, y) + T(x0 - 10, y + 8, v, { a: 'end', st: 'font-size:25px' }); });
    for (let i = 0; i < N; i++) {
      const v = cs.lost_by_offer_index[String(i)] || 0, x = x0 + bw * i, h = lin(v, 0, mx, 0, yb - yt);
      if (v) o += `<rect class="a-grow" style="--d:${500 + i * 40}ms" x="${x + 3}" y="${yb - h}" width="${bw - 6}" height="${h}" fill="${i < 6 ? BR : OC}" stroke="${M}" stroke-width="2"/>`;
      if (i % 4 === 0) o += T(x + bw / 2, yb + 36, i, { st: 'font-size:25px' });
    }
    o += axes(x0, x1, yt - 10, yb) + T((x0 + x1) / 2, yb + 82, 'offer index within an arm', { st: 'font-size:26px' });
    const late = Object.entries(cs.lost_by_offer_index).filter(([k]) => +k > 20).map(([k]) => k), early = Object.entries(cs.lost_by_offer_index).filter(([k]) => +k < 6).reduce((a, [, v]) => a + v, 0);
    const first17 = Object.entries(cs.lost_by_offer_index).filter(([k]) => +k < 17).reduce((a, [, v]) => a + v, 0);
    o += T(x1 - 6, yt + 30, `${cs.lost_total} in all, 54 policy-treatment arms`, { a: 'end', st: 'font-size:24px;font-weight:700' });
    o += T(x1 - 6, yt + 62, `${early} in offers 0-5; ${first17} in offers 0-16`, { a: 'end', st: 'font-size:23px' });
    o += T(x1 - 6, yt + 92, `${late.length} more beyond offer 20 (offers ${late.join(', ')})`, { a: 'end', st: 'font-size:22px;opacity:.9' });
    /* right: response time of B1 by offer index */
    const rx0 = 740, rx1 = 1200, ry0 = 90, ry1 = 440, L = cs.b1_latency_ms_by_offer_index, ks = Object.keys(L).map(Number).sort((a, b) => a - b);
    const kx = (k) => lin(k, 0, 11, rx0 + 20, rx1 - 10);
    o += T((rx0 + rx1) / 2, 50, 'Response time of B1, first offers (ms)', { cls: 'lab-t', st: 'font-size:24px' });
    o += `<rect x="${kx(-.5)}" y="${ry0 - 10}" width="${kx(5.5) - kx(-.5)}" height="${ry1 - ry0 + 10}" fill="${BR}" opacity=".12"/>` + T((kx(-.5) + kx(5.5)) / 2, ry0 + 130, 'initialization', { st: `font-size:23px;fill:${BR};font-weight:700` }) + T((kx(-.5) + kx(5.5)) / 2, ry0 + 158, 'interval', { st: `font-size:23px;fill:${BR};font-weight:700` });
    [0, 100, 250].forEach(v => { const y = lin(v, 0, 280, ry1, ry0); o += grid(rx0, rx1, y) + T(rx0 - 10, y + 8, v, { a: 'end', st: 'font-size:25px' }); });
    o += `<path d="M${rx0} ${lin(250, 0, 280, ry1, ry0)}H${rx1}" stroke="${BR}" stroke-width="5" stroke-dasharray="10 8"/>` + T(rx1, lin(250, 0, 280, ry1, ry0) - 12, '250 ms deadline', { a: 'end', st: `fill:${BR};font-size:24px;font-weight:700` });
    const pts = ks.map(k => [kx(k), lin(L[String(k)], 0, 280, ry1, ry0)]);
    o += `<polyline class="a-draw" pathLength="1" style="--d:600ms" points="${pts.map(p => p.join(',')).join(' ')}" fill="none" stroke="${M}" stroke-width="6" stroke-linejoin="round"/>`;
    pts.forEach(p => { o += `<circle cx="${p[0]}" cy="${p[1]}" r="7" fill="${M}"/>`; });
    ks.forEach(k => { if (k % 2 === 0) o += T(kx(k), yb + 36, k, { st: 'font-size:25px' }); });
    o += axes(rx0, rx1, ry0 - 10, ry1) + T((rx0 + rx1) / 2, yb + 82, 'offer index', { st: 'font-size:26px' });
    o += `<g class="a-pop" style="--d:1500ms">${T(rx1 - 8, 168, 'first inference of', { a: 'end', st: 'font-size:22px' })}${T(rx1 - 8, 196, 'the new helper:', { a: 'end', st: 'font-size:22px' })}${T(rx1 - 8, 224, '748 to 808 ms', { a: 'end', st: 'font-size:22px' })}</g>`;
    return svg(o, 1250, 560);
  };

  /* ---- fault matrix: measured values, measured zeros, excluded cells, cells with no baseline ---- */
  C.faults = () => {
    const E = H().e4, cases = [['NOM', 'no fault'], ['OVL', 'overload'], ['UNA', 'unavailable'], ['DIS', 'disconnect'], ['TMO', 'blackhole'], ['EXP', 'late reply']];
    const pols = [['B1', 'B1', 'remote only'], ['B5', 'B5', 'remote first'], ['seq-nano', 'Sequential', 'Nano fallback'], ['par-nano-wr', 'Parallel', 'local + remote']];
    const x0 = 290, y0 = 100, cw = 152, ch = 92;
    let o = '';
    cases.forEach(([c, t], j) => { o += T(x0 + cw * (j + .5), 66, t, { cls: 'lab-t', st: 'font-size:25px' }); });
    pols.forEach(([p, a, b], i) => {
      o += T(x0 - 14, y0 + ch * i + 44, a, { cls: 'lab-t', a: 'end', st: 'font-size:27px' }) + T(x0 - 14, y0 + ch * i + 74, b, { a: 'end', st: 'font-size:23px' });
      cases.forEach(([c], j) => {
        const r = E.find(e => e.policy === p && e.case === c), x = x0 + cw * j, y = y0 + ch * i, d = 400 + (i * 6 + j) * 45;
        if (!r) {
          const excl = p === 'B5' && (c === 'UNA' || c === 'TMO');
          if (excl) o += `<g class="a-fade" style="--d:${d}ms"><rect x="${x + 4}" y="${y + 4}" width="${cw - 8}" height="${ch - 8}" fill="url(#hatchx)" stroke="${M}" stroke-width="3"/><rect x="${x + 24}" y="${y + ch / 2 - 18}" width="${cw - 48}" height="36" fill="${PH}" opacity=".92"/>${T(x + cw / 2, y + ch / 2 + 9, 'excluded', { cls: 'lab-t', st: 'font-size:24px' })}</g>`;
          else o += `<rect class="a-fade" style="--d:${d}ms" x="${x + 4}" y="${y + 4}" width="${cw - 8}" height="${ch - 8}" fill="none" stroke="${M}" stroke-width="3" stroke-dasharray="8 7" opacity=".55"/>` + T(x + cw / 2, y + ch / 2 + 8, 'no baseline', { st: 'opacity:.75;font-size:22px' });
          return;
        }
        const v = r.useful_pct, a = v / 100, dark = v > 70;
        if (v === 0) { o += `<g class="a-pop" style="--d:${d}ms"><rect x="${x + 4}" y="${y + 4}" width="${cw - 8}" height="${ch - 8}" fill="var(--sticker)" stroke="${BR}" stroke-width="6"/>` + T(x + cw / 2, y + ch / 2 + 17, '0', { cls: 'val-t', st: `font-size:56px;fill:${BR}` }) + '</g>'; return; }
        o += `<g class="a-pop" style="--d:${d}ms"><rect x="${x + 4}" y="${y + 4}" width="${cw - 8}" height="${ch - 8}" fill="${M}" fill-opacity="${(0.06 + 0.94 * a).toFixed(2)}" stroke="${M}" stroke-width="3"/>` +
          T(x + cw / 2, y + ch / 2 + 17, Math.round(v), { cls: 'val-t', st: `font-size:56px;fill:${dark ? 'var(--paper-hi)' : 'var(--maroon)'}` }) + '</g>';
      });
    });
    /* legend: the three kinds of cell that carry no ordinary value */
    const ly = 500;
    o += `<defs><pattern id="hatchx" width="14" height="14" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="14" stroke="#662121" stroke-width="3" stroke-opacity=".45"/></pattern></defs>`;
    o += `<rect x="${x0}" y="${ly}" width="40" height="28" fill="${M}" fill-opacity=".6" stroke="${M}" stroke-width="3"/>` + T(x0 + 52, ly + 23, 'measured', { a: 'start', st: 'font-size:23px' });
    o += `<rect x="${x0 + 190}" y="${ly}" width="40" height="28" fill="var(--sticker)" stroke="${BR}" stroke-width="5"/>` + T(x0 + 242, ly + 23, 'measured zero', { a: 'start', st: 'font-size:23px' });
    o += `<rect x="${x0 + 420}" y="${ly}" width="40" height="28" fill="url(#hatchx)" stroke="${M}" stroke-width="3"/>` + T(x0 + 472, ly + 23, 'excluded by the checker', { a: 'start', st: 'font-size:23px' });
    o += `<rect x="${x0 + 740}" y="${ly}" width="40" height="28" fill="none" stroke="${M}" stroke-width="3" stroke-dasharray="6 5"/>` + T(x0 + 792, ly + 23, 'no baseline', { a: 'start', st: 'font-size:23px' });
    o += T(x0, 570, 'Timely useful (% of 240 offers). 22 planned cells, 20 accepted, 2 excluded; one arm per cell.', { a: 'start', st: 'font-size:23px' });
    o += T(x0, 600, 'Foreground misses: 0 of 303 jobs in every accepted arm.', { a: 'start', st: 'font-size:23px;opacity:.9' });
    return svg(o, 1250, 620);
  };

  /* ---- 250 ms budget, and the deadline-boundary race (two host-relative timelines) ---- */
  C.race = () => {
    const bx0 = 80, bx1 = 1170, sx = (t) => lin(t, 0, 250, bx0, bx1);
    let o = T(bx0, 40, 'One request, 250 ms: sequential fallback in B2 and B5', { cls: 'lab-t', a: 'start', st: 'font-size:25px' });
    o += `<rect class="a-grow" style="--d:400ms" x="${sx(0)}" y="60" width="${sx(102.8) - sx(0)}" height="58" fill="var(--paper-lo)" stroke="${M}" stroke-width="4"/>`;
    o += `<rect class="a-grow" style="--d:650ms" x="${sx(102.8)}" y="60" width="${sx(223.8) - sx(102.8)}" height="58" fill="${OC}" fill-opacity=".3" stroke="${M}" stroke-width="4"/>`;
    o += `<rect class="a-grow" style="--d:800ms" x="${sx(223.8)}" y="60" width="${Math.max(sx(224.8) - sx(223.8), 4)}" height="58" fill="${M}"/>`;
    o += `<rect class="a-grow" style="--d:900ms" x="${sx(224.8)}" y="60" width="${sx(250) - sx(224.8)}" height="58" fill="${BR}" fill-opacity=".35" stroke="${M}" stroke-width="4"/>`;
    o += T((sx(0) + sx(102.8)) / 2, 98, 'remote wait 102.8 ms', { st: 'font-size:25px' }) + T((sx(102.8) + sx(223.8)) / 2, 98, 'local estimate 121 ms', { st: 'font-size:25px' }) + T((sx(224.8) + sx(250)) / 2, 98, 'H 25', { st: 'font-size:23px' });
    o += `<path d="M${sx(102.8)} 134V150H${sx(250)}V134" stroke="${M}" stroke-width="3" fill="none"/>` + T((sx(102.8) + sx(250)) / 2, 178, 'reserve 147 ms = 121 local + 1 validation + 25 hand-off (counted once)', { st: 'font-size:23px' });
    o += T(sx(0), 214, 'R: release', { a: 'start', st: 'font-size:23px' }) + T(sx(250), 214, 'C = 250 ms: commit strictly before', { a: 'end', st: `fill:${BR};font-size:23px;font-weight:700` });
    o += `<path d="M${sx(250)} 52V126" stroke="${BR}" stroke-width="7"/>`;
    /* two host-relative timelines, each with its own origin */
    const zx0 = 230, zx1 = 1160, zs = (t) => lin(t, 0, 115, zx0, zx1);
    o += T(bx0, 262, 'Two host-relative timelines, not aligned to each other (ms)', { cls: 'lab-t', a: 'start', st: 'font-size:25px' });
    /* Pi */
    o += T(zx0 - 16, 322, 'Pi clock', { cls: 'lab-t', a: 'end', st: 'font-size:25px' }) + T(zx0 - 16, 350, 'since release', { a: 'end', st: 'font-size:21px' });
    o += `<path d="M${zx0} 330H${zx1}" stroke="${INK}" stroke-width="2" opacity=".5"/>`;
    o += `<rect class="a-grow" style="--d:900ms" x="${zs(0)}" y="304" width="${zs(102.8) - zs(0)}" height="52" fill="var(--paper-lo)" stroke="${M}" stroke-width="3"/>` + T(zs(51), 338, 'remote call, client timeout 102.8 ms', { st: 'font-size:23px' });
    o += `<path class="a-fade" style="--d:1500ms" d="M${zs(102.8)} 284V382" stroke="${BR}" stroke-width="6" stroke-dasharray="14 9"/>` + T(zs(102.8) - 12, 296, 'client deadline; the Pi gives up at 104.5 to 105.4', { a: 'end', st: `fill:${BR};font-size:22px;font-weight:700` });
    /* Jetson */
    o += T(zx0 - 16, 466, 'Jetson clock', { cls: 'lab-t', a: 'end', st: 'font-size:25px' }) + T(zx0 - 16, 494, 'since admission', { a: 'end', st: 'font-size:21px' });
    o += `<path d="M${zx0} 474H${zx1}" stroke="${INK}" stroke-width="2" opacity=".5"/>`;
    o += `<rect class="a-grow" style="--d:1000ms" x="${zs(0)}" y="448" width="${zs(50) - zs(0)}" height="52" fill="var(--paper-lo)" stroke="${M}" stroke-width="3"/>` + T(zs(25), 482, 'second request waits 46 to 55', { st: 'font-size:22px' });
    o += `<rect class="a-grow" style="--d:1150ms" x="${zs(50)}" y="448" width="${zs(101.3) - zs(50)}" height="52" fill="#DCC08C" stroke="${M}" stroke-width="3"/>` + T(zs(75.6), 482, 'serves 45 to 53', { st: 'font-size:22px' });
    o += `<rect class="a-fade" style="--d:1500ms" x="${zs(100.6)}" y="430" width="${zs(102) - zs(100.6)}" height="88" fill="${BR}" opacity=".45"/><path class="a-fade" style="--d:1500ms" d="M${zs(101.3)} 428V524" stroke="${BR}" stroke-width="5" stroke-dasharray="12 8"/>`;
    o += `<g class="a-pop" style="--d:1700ms">${T(zs(101.3) - 12, 420, 'helper waiter deadline, about 100.6 to 102.0', { a: 'end', st: `fill:${BR};font-size:22px;font-weight:700` })}${T(zs(101.3) - 14, 544, 'reply written 0.13 ms before to 0.72 ms after that deadline', { a: 'end', st: 'font-size:22px' })}</g>`;
    o += T(bx0, 584, 'A pattern consistent with a deadline-boundary race.', { a: 'start', st: 'font-size:23px;opacity:.9' });
    o += T(bx0, 612, 'The local fallback then committed 38.6 to 40.3 ms before the cutoff.', { a: 'start', st: 'font-size:23px;opacity:.9' });
    return svg(o, 1250, 620);
  };

  /* ---- paired foreground trials ---- */
  C.paired = () => {
    const P = H().paired, x0 = 120, x1 = 1210, yt = 70, yb = 410, ymax = 110, n = P.labels.length, slot = (x1 - x0) / n;
    let o = '';
    [0, 25, 50, 75, 100].forEach(v => { const y = lin(v, 0, ymax, yb, yt); o += grid(x0, x1, y) + T(x0 - 12, y + 8, v, { a: 'end', st: 'font-size:27px' }); });
    o += `<path d="M${x0} ${lin(100, 0, ymax, yb, yt)}H${x1}" stroke="${BR}" stroke-width="5" stroke-dasharray="14 9"/>` + T(x1 - 4, lin(100, 0, ymax, yb, yt) - 12, '100 ms deadline (all conditions)', { a: 'end', st: `fill:${BR};font-size:27px;font-weight:700` });
    for (let i = 0; i < n; i++) {
      const cx = x0 + slot * (i + .5), w = 62, d = 450 + i * 120;
      [[P.p95_alone_ms[i], -w - 3, 'var(--paper-lo)'], [P.p95_shared_ms[i], 3, OC]].forEach(([v, dx, c], j) => {
        const y = lin(v, 0, ymax, yb, yt);
        o += `<rect class="a-grow" style="--d:${d + j * 90}ms" x="${cx + dx}" y="${y}" width="${w}" height="${yb - y}" fill="${c}" stroke="${M}" stroke-width="3"/>` + T(cx + dx + w / 2, y - 10, Math.round(v), { cls: 'val-t', st: 'font-size:30px' });
      });
      const parts = P.labels[i].split(', ');
      o += T(cx, yb + 38, parts[0], { cls: 'lab-t', st: 'font-size:27px' }) + T(cx, yb + 68, parts[1], { st: 'font-size:23px' }) + T(cx, yb + 96, parts[2], { st: 'font-size:23px' });
      o += T(cx, yb + 148, P.overlap_pct[i] + '%', { cls: 'val-t', st: `font-size:36px;fill:${OL}` });
    }
    o += axes(x0, x1, yt - 10, yb) + T(32, 240, 'Foreground p95 (ms)', { rot: -90, st: 'font-size:27px' });
    o += T(x0 - 8, yb + 142, 'executions', { a: 'end', st: 'font-size:22px' }) + T(x0 - 8, yb + 168, 'overlapped', { a: 'end', st: 'font-size:22px' });
    o += `<rect x="${x0 + 6}" y="26" width="30" height="22" fill="var(--paper-lo)" stroke="${M}" stroke-width="3"/>` + T(x0 + 48, 46, 'helper only', { a: 'start', st: 'font-size:26px' }) + `<rect x="${x0 + 240}" y="26" width="30" height="22" fill="${OC}" stroke="${M}" stroke-width="3"/>` + T(x0 + 282, 46, 'shared with borrowed work', { a: 'start', st: 'font-size:26px' });
    return svg(o, 1250, 600);
  };

  /* ---- what the simulator assumed: simulated foreground damage only, nothing measured is plotted here ---- */
  C.sim = () => {
    const S = H().sim_city_rush_hour_fg_pp, ks = ['B0', 'B1', 'B2', 'B3', 'B4', 'B5'], x0 = 140, x1 = 1130, yt = 80, yb = 440, ymax = 100, slot = (x1 - x0) / ks.length;
    let o = '';
    [0, 25, 50, 75, 100].forEach(v => { const y = lin(v, 0, ymax, yb, yt); o += grid(x0, x1, y) + T(x0 - 12, y + 8, v, { a: 'end', st: 'font-size:26px' }); });
    ks.forEach((k, i) => {
      const cx = x0 + slot * (i + .5), v = S[k], y = lin(v, 0, ymax, yb, yt), d = 450 + i * 130;
      if (v > 0) o += `<rect class="a-grow" style="--d:${d}ms" x="${cx - 60}" y="${y}" width="120" height="${yb - y}" fill="${OL}" fill-opacity=".55" stroke="${M}" stroke-width="3" stroke-dasharray="10 7"/>`;
      o += T(cx, (v > 0 ? y : yb) - 12, v.toFixed(1), { cls: 'val-t', st: 'font-size:34px' }) + T(cx, yb + 40, k, { cls: 'lab-t', st: 'font-size:27px' });
    });
    o += axes(x0, x1, yt - 10, yb) + T(32, 260, 'Simulated foreground misses added (pp)', { rot: -90, st: 'font-size:25px' });
    o += T(x0, 520, 'SIMULATED — 40 vehicles, 5 helpers, assumed shared FIFO.', { a: 'start', st: 'font-size:27px;font-weight:700' });
    o += T(x0, 556, 'City rush hour, mean of three seeds. Borrowed and foreground work share one queue in the model.', { a: 'start', st: 'font-size:23px;opacity:.9' });
    return svg(o, 1200, 600);
  };

  g.DeckCharts = C;
})(window);
