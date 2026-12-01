/* Native SVG charts for the held-out results. Each function(slide, ctx) returns an SVG string for the 1200x600 chart box.
   Data: data/heldout.json (window.DECK.heldout). Ink, paper and stamp colours come from tokens.css. */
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
  const svg = (inner) => `<svg viewBox="0 0 1200 600">${inner}</svg>`;

  /* ---- useful rate against the foreground tail cost, MAIN and HEAVY side by side ---- */
  C.tradeoff = () => {
    const A = H().arms, yt = 80, yb = 470, ya = 90.4, yz = 94.6, xa = -1, xz = 16;
    const OFF = {
      MAIN: { B0: [14, -16, 'start'], B1: [14, 8, 'start'], B2: [14, -6, 'start'], B5: [-14, 22, 'end'], B4: [14, 8, 'start'], 'B3-A100': [14, -12, 'start'], 'B3-A200': [-14, -16, 'end'], 'B3-A400': [14, -16, 'start'], 'B4-onnx': [-14, 22, 'end'] },
      HEAVY: { B0: [14, -16, 'start'], B1: [14, 8, 'start'], B2: [14, -14, 'start'], B5: [-14, 22, 'end'], B4: [14, 20, 'start'], 'B3-A100': [-14, -16, 'end'], 'B3-A200': [14, -20, 'start'], 'B3-A400': [14, 28, 'start'], 'B4-onnx': [14, 24, 'start'] }
    };
    let o = '';
    [['MAIN', 100, 560, 'Jittered foreground, 100 ms period'], ['HEAVY', 670, 1130, 'Steady foreground, 50 ms period']].forEach(([cond, x0, x1, ttl], pi) => {
      o += T((x0 + x1) / 2, 44, ttl, { cls: 'lab-t', st: 'font-size:25px' });
      for (let v = 91; v <= 94; v++) { const y = lin(v, ya, yz, yb, yt); o += grid(x0, x1, y); if (pi === 0) o += T(x0 - 12, y + 7, v, { a: 'end' }); }
      for (let v = 0; v <= 15; v += 5) { const x = lin(v, xa, xz, x0, x1); o += `<path d="M${x} ${yb}v10" stroke="${M}" stroke-width="3"/>` + T(x, yb + 38, v); }
      o += axes(x0, x1, yt - 10, yb) + T((x0 + x1) / 2, yb + 82, 'Foreground p99 added (ms)', { st: 'font-size:25px' });
      ORDER.forEach((a, k) => {
        const m = A[cond][a], x = lin(m.p99_delta_ms.mean, xa, xz, x0, x1), y = lin(m.timely_useful_rate_pp.mean, ya, yz, yb, yt);
        const xl = lin(m.p99_delta_ms.min, xa, xz, x0, x1), xr = lin(m.p99_delta_ms.max, xa, xz, x0, x1);
        const yl = lin(m.timely_useful_rate_pp.min, ya, yz, yb, yt), yu = lin(m.timely_useful_rate_pp.max, ya, yz, yb, yt), c = POL[a];
        const d = 500 + k * 90, off = OFF[cond][a];
        o += `<g class="a-fade" style="--d:${d}ms"><path d="M${xl} ${y}H${xr}M${x} ${yu}V${yl}" stroke="${c}" stroke-width="3" opacity=".55"/>`;
        if (a.startsWith('B3')) o += `<rect x="${x - 10}" y="${y - 10}" width="20" height="20" fill="${c}" stroke="${PH}" stroke-width="2" transform="rotate(45 ${x} ${y})"/>`;
        else if (a === 'B4-onnx') o += `<circle cx="${x}" cy="${y}" r="11" fill="${PH}" stroke="${c}" stroke-width="5"/>`;
        else o += `<circle cx="${x}" cy="${y}" r="12" fill="${c}" stroke="${PH}" stroke-width="2.5"/>`;
        o += T(x + off[0], y + off[1], LAB[a] || a, { cls: 'lab-t', a: off[2], st: `font-size:22px;fill:${c}` }) + '</g>';
      });
    });
    o += `<g class="a-pop" style="--d:1500ms"><path d="M112 118 L112 100" stroke="${M}" stroke-width="0"/>${T(122, 112, 'higher is better for the requester', { a: 'start', st: 'font-size:21px;opacity:.8' })}</g>`;
    o += T(30, 280, 'Timely useful (% of 240 offers)', { rot: -90, st: 'font-size:24px' });
    return svg(o);
  };

  /* ---- B3 allowance: three small multiples ---- */
  C.allowance = () => {
    const A = H().arms, xs = [100, 200, 400], panels = [['admission_pct', 'Helper decisions accepted (%)', 0, 100], ['borrowed_ms_per_s', 'Borrowed GPU time (ms per s)', 0, 320], ['p99_delta_ms', 'Foreground p99 added (ms)', 0, 14]];
    let o = '';
    panels.forEach(([k, ttl, lo, hi], i) => {
      const x0 = 100 + i * 385, x1 = x0 + 300, yt = 110, yb = 440;
      o += T((x0 + x1) / 2, 56, ttl, { cls: 'lab-t', st: 'font-size:22px' });
      for (let q = 0; q <= 2; q++) { const v = lo + (hi - lo) * q / 2, y = lin(v, lo, hi, yb, yt); o += grid(x0, x1, y) + T(x0 - 10, y + 7, Math.round(v), { a: 'end' }); }
      xs.forEach((a, j) => { const x = lin(j, -.4, 2.4, x0, x1); o += `<path d="M${x} ${yb}v10" stroke="${M}" stroke-width="3"/>` + T(x, yb + 38, a); });
      o += axes(x0, x1, yt - 10, yb) + T((x0 + x1) / 2, yb + 82, 'allowance (ms per s)', { st: 'font-size:22px' });
      [['MAIN', M, ''], ['HEAVY', SL, '14 9']].forEach(([cond, c, dash], ci) => {
        const pts = ['B3-A100', 'B3-A200', 'B3-A400'].map((a, j) => { const v = A[cond][a][k]; return [lin(j, -.4, 2.4, x0, x1), lin(typeof v === 'object' ? v.mean : v, lo, hi, yb, yt), typeof v === 'object' ? v.mean : v]; });
        o += `<polyline class="a-draw" pathLength="1" style="--d:${500 + i * 150}ms" points="${pts.map(p => p[0] + ',' + p[1]).join(' ')}" fill="none" stroke="${c}" stroke-width="6" stroke-dasharray="${dash || 'none'}" stroke-linecap="round"/>`;
        pts.forEach((p, j) => { o += `<circle class="a-pop" style="--d:${900 + j * 90}ms" cx="${p[0]}" cy="${p[1]}" r="9" fill="${c}" stroke="${PH}" stroke-width="2"/>`; if (ci === 0) o += T(p[0], p[1] - 20, Math.round(p[2] * (k === 'p99_delta_ms' ? 10 : 1)) / (k === 'p99_delta_ms' ? 10 : 1), { cls: 'val-t', st: 'font-size:28px' }); });
      });
    });
    o += `<rect x="900" y="552" width="22" height="6" fill="${M}"/>${T(930, 560, 'MAIN', { a: 'start' })}<path d="M1010 555H1040" stroke="${SL}" stroke-width="6" stroke-dasharray="8 6"/>${T(1050, 560, 'HEAVY', { a: 'start' })}`;
    return svg(o);
  };

  /* ---- B4: predicted against measured admission, and why HEAVY admitted nothing ---- */
  C.b4 = () => {
    const P = H().predicted_vs_measured, x0 = 90, x1 = 560, yt = 90, yb = 440;
    let o = grid(x0, x1, yt) + grid(x0, x1, (yt + yb) / 2);
    [0, 50, 100].forEach(v => { o += T(x0 - 10, lin(v, 0, 100, yb, yt) + 7, v, { a: 'end' }); });
    o += T(325, 52, 'Helper decisions accepted (%)', { cls: 'lab-t', st: 'font-size:23px' });
    const slot = (x1 - x0) / P.length;
    P.forEach((p, i) => {
      const cx = x0 + slot * (i + .5), w = 62, d = 500 + i * 140;
      const yp = lin(p.predicted_pct, 0, 100, yb, yt), ym = lin(p.measured_pct, 0, 100, yb, yt);
      o += `<rect class="a-grow" style="--d:${d}ms" x="${cx - w - 3}" y="${yp}" width="${w}" height="${yb - yp}" fill="var(--paper-lo)" stroke="${M}" stroke-width="3" stroke-dasharray="9 6"/>`;
      o += `<rect class="a-grow" style="--d:${d + 120}ms" x="${cx + 3}" y="${ym}" width="${w}" height="${Math.max(yb - ym, 2)}" fill="${OL}" stroke="${M}" stroke-width="3"/>`;
      o += T(cx - w / 2 - 3, yp - 10, Math.round(p.predicted_pct), { cls: 'val-t', st: 'font-size:30px;opacity:.6' }) + T(cx + w / 2 + 3, ym - 10, Math.round(p.measured_pct), { cls: 'val-t', st: 'font-size:34px' });
      o += T(cx, yb + 36, p.condition, { cls: 'lab-t', st: 'font-size:22px' }) + T(cx, yb + 64, p.arm, { cls: 'lab-t', st: 'font-size:22px' });
    });
    o += axes(x0, x1, yt - 10, yb);
    o += `<rect x="${x0 + 6}" y="555" width="30" height="18" fill="var(--paper-lo)" stroke="${M}" stroke-width="3" stroke-dasharray="6 4"/>${T(x0 + 46, 570, 'replay prediction', { a: 'start', st: 'font-size:21px' })}<rect x="${x0 + 250}" y="555" width="30" height="18" fill="${OL}" stroke="${M}" stroke-width="3"/>${T(x0 + 290, 570, 'measured', { a: 'start', st: 'font-size:21px' })}`;
    /* right: one 250 ms cycle of the HEAVY schedule */
    const px0 = 640, px1 = 1160, sx = (t) => lin(t, 0, 250, px0, px1);
    o += T((px0 + px1) / 2, 52, 'HEAVY: one 250 ms cycle', { cls: 'lab-t', st: 'font-size:23px' });
    for (let t = 0; t < 250; t += 50) o += `<rect class="a-grow" style="--d:${700 + t * 3}ms" x="${sx(t)}" y="150" width="${lin(28, 0, 250, 0, px1 - px0)}" height="64" fill="${M}"/><path d="M${sx(t)} 138V226" stroke="${INK}" stroke-width="3"/>`;
    o += T(px0, 120, 'foreground release every 50 ms', { a: 'start', st: 'font-size:23px' });
    [3, 13].forEach((t, i) => { o += `<g class="a-pop" style="--d:${1500 + i * 150}ms"><path d="M${sx(t)} 400V268" stroke="${BR}" stroke-width="6"/><path d="M${sx(t) - 13} 282L${sx(t)} 258L${sx(t) + 13} 282z" fill="${BR}"/></g>`; });
    o += `<g class="a-fade" style="--d:1900ms"><rect x="${sx(-2)}" y="132" width="${sx(44) - sx(-2)}" height="290" fill="none" stroke="${BR}" stroke-width="4" stroke-dasharray="12 8"/></g>`;
    o += T(px0 + 130, 300, 'borrowed pair arrives', { a: 'start' }) + T(px0 + 130, 332, '2 to 16 ms after a release,', { a: 'start' }) + T(px0 + 130, 364, 'while the foreground is busy', { a: 'start' });
    o += T(px0, 470, 'The guard saw a busy foreground at every arrival:', { a: 'start', st: 'font-size:24px;font-weight:700' }) + T(px0, 504, 'all 363 decisions were refusals.', { a: 'start', st: 'font-size:24px;font-weight:700' });
    o += T(px0, 546, 'The replay assumed arrivals spread evenly across the cycle.', { a: 'start', st: 'font-size:21px;opacity:.85' });
    return svg(o);
  };

  /* ---- start-up transient ---- */
  C.cold = () => {
    const cs = H().cold_start, x0 = 100, x1 = 620, yt = 90, yb = 440, N = 21, mx = 45;
    let o = T((x0 + x1) / 2, 50, 'Requests not committed in time, by offer index', { cls: 'lab-t', st: 'font-size:22px' });
    [0, 20, 40].forEach(v => { const y = lin(v, 0, mx, yb, yt); o += grid(x0, x1, y) + T(x0 - 10, y + 7, v, { a: 'end' }); });
    const bw = (x1 - x0) / N;
    for (let i = 0; i < N; i++) {
      const v = cs.lost_by_offer_index[String(i)] || 0, x = x0 + bw * i, h = lin(v, 0, mx, 0, yb - yt);
      if (v) o += `<rect class="a-grow" style="--d:${500 + i * 40}ms" x="${x + 3}" y="${yb - h}" width="${bw - 6}" height="${h}" fill="${i < 6 ? BR : OC}" stroke="${M}" stroke-width="2"/>`;
      if (i % 4 === 0) o += T(x + bw / 2, yb + 34, i);
    }
    o += axes(x0, x1, yt - 10, yb) + T((x0 + x1) / 2, yb + 78, 'offer index within an arm', { st: 'font-size:24px' });
    const late = Object.entries(cs.lost_by_offer_index).filter(([k]) => +k > 20).reduce((a, [, v]) => a + v, 0);
    o += T(x1 - 6, yt + 70, `${late} later in the arm`, { a: 'end', st: 'font-size:23px;opacity:.85' });
    o += T(x1 - 6, yt + 36, `${cs.lost_total} in all, 54 borrowing arms`, { a: 'end', st: 'font-size:23px' });
    /* right: response time of B1 by offer index */
    const rx0 = 720, rx1 = 1150, ry0 = 90, ry1 = 440, L = cs.b1_latency_ms_by_offer_index, ks = Object.keys(L).map(Number).sort((a, b) => a - b);
    o += T((rx0 + rx1) / 2, 50, 'Response time of B1, first offers (ms)', { cls: 'lab-t', st: 'font-size:22px' });
    [0, 100, 250].forEach(v => { const y = lin(v, 0, 280, ry1, ry0); o += grid(rx0, rx1, y) + T(rx0 - 10, y + 7, v, { a: 'end' }); });
    o += `<path d="M${rx0} ${lin(250, 0, 280, ry1, ry0)}H${rx1}" stroke="${BR}" stroke-width="4" stroke-dasharray="10 8"/>` + T(rx1, lin(250, 0, 280, ry1, ry0) - 12, '250 ms deadline', { a: 'end', st: `fill:${BR};font-size:22px` });
    const pts = ks.map(k => [lin(k, 0, 11, rx0 + 20, rx1 - 10), lin(L[String(k)], 0, 280, ry1, ry0)]);
    o += `<polyline class="a-draw" pathLength="1" style="--d:600ms" points="${pts.map(p => p.join(',')).join(' ')}" fill="none" stroke="${M}" stroke-width="6" stroke-linejoin="round"/>`;
    pts.forEach(p => { o += `<circle cx="${p[0]}" cy="${p[1]}" r="7" fill="${M}"/>`; });
    ks.forEach(k => { if (k % 2 === 0) o += T(lin(k, 0, 11, rx0 + 20, rx1 - 10), yb + 34, k); });
    o += axes(rx0, rx1, ry0 - 10, ry1) + T((rx0 + rx1) / 2, yb + 78, 'offer index', { st: 'font-size:24px' });
    o += `<g class="a-pop" style="--d:1500ms">${T(905, 300, 'first inference', { st: 'font-size:23px' })}${T(905, 327, '748 to 808 ms', { st: 'font-size:23px' })}</g>`;
    return svg(o);
  };

  /* ---- fault matrix ---- */
  C.faults = () => {
    const E = H().e4, cases = [['NOM', 'no fault'], ['OVL', 'overload'], ['UNA', 'unavailable'], ['DIS', 'disconnect'], ['TMO', 'blackhole'], ['EXP', 'late reply']];
    const pols = [['B1', 'B1', 'remote only'], ['B5', 'B5', 'remote first'], ['seq-nano', 'Sequential', 'Nano fallback'], ['par-nano-wr', 'Parallel', 'local + remote']];
    const x0 = 270, y0 = 100, cw = 150, ch = 102;
    let o = '';
    cases.forEach(([c, t], j) => { o += T(x0 + cw * (j + .5), 66, t, { cls: 'lab-t', st: 'font-size:23px' }); });
    pols.forEach(([p, a, b], i) => {
      o += T(x0 - 14, y0 + ch * i + 46, a, { cls: 'lab-t', a: 'end', st: 'font-size:25px' }) + T(x0 - 14, y0 + ch * i + 78, b, { a: 'end', st: 'font-size:21px' });
      cases.forEach(([c], j) => {
        const r = E.find(e => e.policy === p && e.case === c), x = x0 + cw * j, y = y0 + ch * i, d = 400 + (i * 6 + j) * 45;
        if (!r) { o += `<rect class="a-fade" style="--d:${d}ms" x="${x + 4}" y="${y + 4}" width="${cw - 8}" height="${ch - 8}" fill="none" stroke="${M}" stroke-width="3" stroke-dasharray="8 7" opacity=".5"/>` + T(x + cw / 2, y + ch / 2 + 9, p === 'B5' && (c === 'UNA' || c === 'TMO') ? 'not scored' : 'not run', { st: 'opacity:.7;font-size:22px' }); return; }
        const v = r.useful_pct, a = v / 100, dark = v > 70;
        o += `<g class="a-pop" style="--d:${d}ms"><rect x="${x + 4}" y="${y + 4}" width="${cw - 8}" height="${ch - 8}" fill="${M}" fill-opacity="${(0.06 + 0.94 * a).toFixed(2)}" stroke="${M}" stroke-width="3"/>` +
          T(x + cw / 2, y + ch / 2 + 16, Math.round(v), { cls: 'val-t', st: `font-size:56px;fill:${dark ? 'var(--paper-hi)' : 'var(--maroon)'}` }) + '</g>';
      });
    });
    o += T(x0, 556, 'Timely useful (% of 240 offers). Foreground misses: 0 of 303 jobs in every arm.', { a: 'start', st: 'font-size:23px' });
    return svg(o);
  };

  /* ---- 250 ms budget, and the deadline-boundary race ---- */
  C.race = () => {
    const bx0 = 80, bx1 = 1120, sx = (t) => lin(t, 0, 250, bx0, bx1);
    let o = T(bx0, 44, 'One request, 250 ms: sequential fallback in B2 and B5', { cls: 'lab-t', a: 'start', st: 'font-size:24px' });
    o += `<rect class="a-grow" style="--d:400ms" x="${sx(0)}" y="64" width="${sx(102.8) - sx(0)}" height="62" fill="var(--paper-lo)" stroke="${M}" stroke-width="4"/>`;
    o += `<rect class="a-grow" style="--d:700ms" x="${sx(102.8)}" y="64" width="${sx(250) - sx(102.8)}" height="62" fill="${OC}" fill-opacity=".35" stroke="${M}" stroke-width="4"/>`;
    o += T((sx(0) + sx(102.8)) / 2, 104, 'remote wait: 102.8 ms', { st: 'font-size:25px' }) + T((sx(102.8) + sx(250)) / 2, 104, 'reserve for a local run: 147 ms', { st: 'font-size:25px' });
    o += `<path d="M${sx(250)} 52V138" stroke="${BR}" stroke-width="7"/>` + T(sx(250), 164, 'C = 250 ms: commit strictly before', { a: 'end', st: `fill:${BR};font-size:23px` }) + T(sx(0), 164, 'R: release', { a: 'start', st: 'font-size:23px' });
    /* zoom: Pi lane and Jetson lane up to the 102.8 ms boundary */
    const zx0 = 150, zx1 = 1100, zs = (t) => lin(t, 0, 115, zx0, zx1);
    o += T(bx0, 238, 'Zoom on the remote wait of one burst pair, ms after release', { cls: 'lab-t', a: 'start', st: 'font-size:24px' });
    o += `<path d="M${zx0} 300H${zx1}M${zx0} 440H${zx1}" stroke="${INK}" stroke-width="2" opacity=".5"/>` + T(zx0 - 14, 306, 'Pi', { cls: 'lab-t', a: 'end' }) + T(zx0 - 14, 446, 'Jetson', { cls: 'lab-t', a: 'end' });
    o += `<rect class="a-grow" style="--d:900ms" x="${zs(0)}" y="276" width="${zs(102.8) - zs(0)}" height="48" fill="var(--paper-lo)" stroke="${M}" stroke-width="3"/>` + T(zs(51), 308, 'remote call, client timeout 102.8 ms', { st: 'font-size:23px' });
    o += `<rect class="a-grow" style="--d:1000ms" x="${zs(2)}" y="416" width="${zs(52) - zs(2)}" height="48" fill="var(--paper-lo)" stroke="${M}" stroke-width="3"/>` + T(zs(27), 448, 'first request', { st: 'font-size:22px' });
    o += `<rect class="a-grow" style="--d:1150ms" x="${zs(52)}" y="416" width="${zs(101.4) - zs(52)}" height="48" fill="#DCC08C" stroke="${M}" stroke-width="3"/>` + T(zs(77), 448, 'second: waits 46 to 55, serves 45 to 53', { st: 'font-size:21px' });
    o += `<path class="a-fade" style="--d:1500ms" d="M${zs(102.8)} 250V500" stroke="${BR}" stroke-width="6" stroke-dasharray="14 9"/>` + T(zs(102.8) + 12, 262, 'deadline boundary', { a: 'start', st: `fill:${BR};font-size:23px` });
    o += `<g class="a-pop" style="--d:1700ms">${T(zs(102.8) - 14, 508, 'reply written 0.1 ms before to 0.7 ms after', { a: 'end', st: 'font-size:22px' })}${T(zs(102.8) - 14, 352, 'client gives up at 104.5 to 105.4 ms', { a: 'end', st: 'font-size:22px' })}</g>`;
    o += T(bx0, 560, 'The local fallback then finished 38.6 to 40.3 ms before the cutoff in all three cases.', { a: 'start', st: 'font-size:23px;opacity:.9' });
    return svg(o);
  };

  /* ---- paired foreground trials ---- */
  C.paired = () => {
    const P = H().paired, x0 = 110, x1 = 1160, yt = 70, yb = 420, ymax = 110, n = P.labels.length, slot = (x1 - x0) / n;
    let o = '';
    [0, 25, 50, 75, 100].forEach(v => { const y = lin(v, 0, ymax, yb, yt); o += grid(x0, x1, y) + T(x0 - 12, y + 7, v, { a: 'end' }); });
    o += `<path d="M${x0} ${lin(100, 0, ymax, yb, yt)}H${x1}" stroke="${BR}" stroke-width="5" stroke-dasharray="14 9"/>` + T(x1 - 4, lin(100, 0, ymax, yb, yt) - 12, '100 ms deadline', { a: 'end', st: `fill:${BR};font-size:24px` });
    for (let i = 0; i < n; i++) {
      const cx = x0 + slot * (i + .5), w = 58, d = 450 + i * 120;
      [[P.p95_alone_ms[i], -w - 3, 'var(--paper-lo)'], [P.p95_shared_ms[i], 3, OC]].forEach(([v, dx, c], j) => {
        const y = lin(v, 0, ymax, yb, yt);
        o += `<rect class="a-grow" style="--d:${d + j * 90}ms" x="${cx + dx}" y="${y}" width="${w}" height="${yb - y}" fill="${c}" stroke="${M}" stroke-width="3"/>` + T(cx + dx + w / 2, y - 9, Math.round(v), { cls: 'val-t', st: 'font-size:27px' });
      });
      const parts = P.labels[i].split(', ');
      o += T(cx, yb + 32, parts[0], { st: 'font-size:22px' }) + T(cx, yb + 58, parts[1], { st: 'font-size:20px' }) + T(cx, yb + 82, parts[2], { st: 'font-size:20px' });
      o += T(cx, yb + 128, P.overlap_pct[i] + '%', { cls: 'val-t', st: `font-size:34px;fill:${OL}` });
    }
    o += axes(x0, x1, yt - 10, yb) + T(30, 245, 'Foreground p95 (ms)', { rot: -90, st: 'font-size:24px' });
    o += T(x0 - 6, yb + 134, 'overlap', { a: 'end', st: 'font-size:21px' }) + T(x0 - 6, yb + 158, 'with fg', { a: 'end', st: 'font-size:21px' });
    o += `<rect x="${x0 + 6}" y="30" width="26" height="18" fill="var(--paper-lo)" stroke="${M}" stroke-width="3"/>` + T(x0 + 42, 46, 'helper only', { a: 'start', st: 'font-size:22px' }) + `<rect x="${x0 + 200}" y="30" width="26" height="18" fill="${OC}" stroke="${M}" stroke-width="3"/>` + T(x0 + 236, 46, 'shared with borrowed work', { a: 'start', st: 'font-size:22px' });
    return svg(o);
  };

  /* ---- simulation against the boards ---- */
  C.sim = () => {
    const S = H().sim_city_rush_hour_fg_pp, ks = ['B0', 'B1', 'B2', 'B3', 'B4', 'B5'], x0 = 130, x1 = 1130, yt = 80, yb = 440, ymax = 100, slot = (x1 - x0) / ks.length;
    let o = '';
    [0, 25, 50, 75, 100].forEach(v => { const y = lin(v, 0, ymax, yb, yt); o += grid(x0, x1, y) + T(x0 - 12, y + 7, v, { a: 'end' }); });
    ks.forEach((k, i) => {
      const cx = x0 + slot * (i + .5), v = S[k], y = lin(v, 0, ymax, yb, yt), d = 450 + i * 130;
      if (v > 0) o += `<rect class="a-grow" style="--d:${d}ms" x="${cx - 60}" y="${y}" width="120" height="${yb - y}" fill="${OL}" fill-opacity=".55" stroke="${M}" stroke-width="3" stroke-dasharray="10 7"/>`;
      o += T(cx, (v > 0 ? y : yb) - 12, v.toFixed(1), { cls: 'val-t', st: 'font-size:34px' }) + T(cx, yb + 38, k, { cls: 'lab-t' });
      o += `<g class="a-pop" style="--d:${d + 600}ms"><rect x="${cx - 60}" y="${yb - 7}" width="120" height="14" fill="${M}"/></g>`;
    });
    o += axes(x0, x1, yt - 10, yb) + T(30, 260, 'Foreground misses added (pp)', { rot: -90, st: 'font-size:24px' });
    o += `<g class="a-pop" style="--d:1700ms">${T(x1, 520, 'solid line: measured on the boards, 0.00 pp in all 54 pairs', { a: 'end', st: 'font-size:24px;font-weight:700' })}</g>`;
    o += T(x0, 520, 'dashed: simulated, city rush hour', { a: 'start', st: 'font-size:24px' }) + T(x0, 554, 'one shared queue, 40 vehicles, 5 helpers', { a: 'start', st: 'font-size:21px;opacity:.85' });
    return svg(o);
  };

  g.DeckCharts = C;
})(window);
