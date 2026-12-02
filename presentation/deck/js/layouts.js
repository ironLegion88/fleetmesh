/* Layout renderers: (slide, ctx) -> html string. Content comes from slides.json; numbers from data/results.json. */
(function (g) {
  const L = {};
  const COL = { maroon: 'var(--maroon)', brick: 'var(--brick)', ochre: 'var(--ochre)', olive: 'var(--olive)', slate: 'var(--slate)' };
  const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;');

  const title = (s, cls = 'a-left rot-l') =>
    `<h1 class="title display ${cls}" data-jitter${s.tsize ? ` style="font-size:${s.tsize}px"` : ''}>${s.title.split('|').map(l => `<span class="ln">${esc(l)}</span>`).join('')}</h1>`;
  const ROTS = [-3, 2, -2, 3];
  const badge = (t, i = 0) => `<span class="stamp ${t.type} a-slam" style="--i:${i};--rot:${ROTS[i % 4]}deg">${esc(t.text)}</span>`;
  const tags = (s) => `<div class="tags stagger" style="--d:1300ms">${(s.tags || []).map((t, i) => badge(t, i)).join('')}</div>`;
  /* placed sticker: stk(name, width, x, y, rot, delay[, extra classes]) ; x/y are stage px (right/bottom via {r:..}/{b:..}) */
  const stk = (n, w, x, y, rot, d, cls = 'wig', ex = '') => `<i class="stk stk-${n} abs a-pop ${cls}" style="--s:${w}px;--rot:${rot}deg;--d:${d}ms;${x.r != null ? 'right:' + x.r : 'left:' + x}px;${y.b != null ? 'bottom:' + y.b : 'top:' + y}px;${ex}"></i>`;
  const tape = (cls = '', st = '') => `<i class="tape-img ${cls}" style="${st}"></i>`;
  const framed = (inner, cap, cls = '', rot = -1) => `<div class="polaroid framed a-up ${cls}" style="--rot:${rot}deg;--d:250ms">${tape('corner')}${tape('corner r')}<div class="photo">${inner}</div><div class="cap">${esc(cap)}</div></div>`;
  const stars = (x, y, d) => `<span class="star a-pop abs" style="left:${x}px;top:${y}px;--d:${d}ms"></span>`;
  const bullets = (arr, ctx, extra = '') => `<ul class="bul stagger ${extra}">${arr.map((b, i) => `<li class="a-left" style="--i:${i};--d:350ms">${ctx.tpl(b)}</li>`).join('')}</ul>`;

  L.cover = (s, ctx) => `
    <div class="cover">
    <div class="art a-right" style="--d:420ms">${DeckArt.cover(ctx)}</div>
    ${stk('cat-3', 560, { r: 20 }, 40, 4, 900, 'wig cat')}
    ${title(s, 'a-left')}
    <div class="sub body-t a-left" style="--d:250ms">${esc(s.sub)}</div>
    <div class="band a-left" style="--d:350ms">${esc(s.band)}</div>
    <div class="bl stagger">${s.bullets.map((b, i) => `<div class="a-left" style="--i:${i};--d:450ms"><span class="num-bullet">${i + 1})</span>${esc(b)}</div>`).join('')}</div>
    <div class="sticker-gray abs a-pop wig" style="right:560px;top:640px;--d:1100ms;--rot:-6deg"><span class="display" style="font-size:90px;filter:none">!!</span></div>
    ${stk('sparkle', 90, 1100, 70, 10, 1500)}
    </div>${tags(s)}`;

  L.split = (s, ctx) => `
    <div class="split ${s.art === 'testbed' ? 'testbed-l' : ''} ${s.paras ? '' : 'noparas'}">
    ${title(s)}
    <div class="col">${(s.paras || []).map((p, i) => `<p class="a-left" style="--d:${250 + i * 100}ms">${ctx.tpl(p)}</p>`).join('')}
      ${bullets(s.bullets || [], ctx)}</div>
    <div class="artbox">${s.art === 'testbed' ? framed(DeckArt[s.art](ctx), 'Two boards, one cable', 'tb', 1.2) : DeckArt[s.art](ctx)}</div>
    ${s.art === 'fleet' ? stk('cat-2', 190, 1250, 890, -5, 1500) + stk('question', 110, 1130, 40, 8, 1700) : stk('sparkle', 90, 880, 70, -8, 1700) + stk('lightning', 100, 1790, 20, 10, 1800)}
    </div>${tags(s)}`;

  L.art = (s, ctx) => `
    <div class="art">
    ${title(s)}
    <div class="cap-r a-right" style="--d:300ms">${ctx.tpl(s.caption)}</div>
    <div class="artbox">${framed(DeckArt[s.art](ctx), 'Fig. 1: one cable, one deadline, one fallback', 'arch', -.6)}
      <span class="stamp missed a-slam abs" style="--d:1900ms;--rot:-7deg;left:840px;top:288px;font-size:28px">REMOTE TOO LATE -&gt; LOCAL</span>
      <span class="stamp fallback sm a-slam abs" style="--d:2250ms;--rot:5deg;left:150px;top:470px">Fallback</span></div>
    ${stk('cat-chip', 120, 1730, 905, 6, 1600)}${stk('star-solid', 50, 1850, 4, 0, 1800, 'wig')}
    </div>${tags(s)}`;

  L.steps = (s, ctx) => {
    const rots = [-2, 1.5, -1, 2];
    return `<div class="steps">
    ${title(s)}
    <div class="row stagger">${s.steps.map((st, i) => `<div class="st a-right" style="--i:${i};--d:250ms;--rot:${rots[i % 4]}deg"><div class="n">${i + 1}</div><h3>${esc(st.h)}</h3><p>${ctx.tpl(st.t)}</p></div>`).join('')}</div>
    <div class="story a-up" style="--d:900ms"><div class="big-num a-pop" style="--d:1300ms">${ctx.tpl(s.story.big, true)}</div><div><h3>${esc(s.story.head)}</h3><p>${ctx.tpl(s.story.t, true)}</p></div></div>
    ${stk('arrow-curl', 130, 1700, 120, 10, 1500)}
    </div>${tags(s)}`;
  };

  const asideHTML = (arr, ctx, d0) => `<div class="aside stagger">${arr.map((a, i) => `<div class="tile a-right ${i === 0 ? 'inv' : ''}" style="--i:${i};--d:${d0}ms;--rot:${[1.2, -1, .8][i % 3]}deg">${a.big ? `<div class="big-num">${ctx.tpl(a.big, true)}</div>` : ''}<div class="t">${ctx.tpl(a.t)}</div></div>`).join('')}</div>`;

  const hatch = `<pattern id="hatch" width="14" height="14" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="14" stroke="#662121" stroke-width="3" stroke-opacity=".3"/></pattern>`;
  const lines = (txt, max) => { const w = txt.split(' '), out = []; let c = ''; w.forEach(x => { if ((c + ' ' + x).trim().length > max && c) { out.push(c); c = x; } else c = (c + ' ' + x).trim(); }); out.push(c); return out; };

  const SCOL = { MEASURED: '#662121', SIMULATED: '#4B5A28', PLANNED: '#3E4A56', PENDING: '#8E2D1F' };
  const svgStamp = (label, cx, y, d) => { const c = SCOL[label] || SCOL.PENDING, dash = label === 'PENDING' ? ' stroke-dasharray="8 5"' : '';
    return `<g class="a-slam" style="--d:${d}ms;--rot:${(cx % 7) - 3}deg"><rect x="${cx - 74}" y="${y - 4}" width="148" height="38" fill="none" stroke="${c}" stroke-width="4" rx="5"${dash}/><rect x="${cx - 68}" y="${y + 2}" width="136" height="26" fill="none" stroke="${c}" stroke-width="2" rx="3"/><text x="${cx}" y="${y + 24}" text-anchor="middle" style="font-family:var(--font-label);font-weight:900;font-size:25px;letter-spacing:.08em;fill:${c}">${label}</text></g>`; };

  function barChart(s, ctx) {
    const W = 1200, H = 600, x0 = 130, x1 = 1160, yb = 440, yt = 70;
    const vals = s.series.map(x => ctx.R(x.key));
    const nums = vals.filter(v => v && typeof v.value === 'number').map(v => v.value);
    const nice = (m) => { const p = Math.pow(10, Math.floor(Math.log10(m))); const f = m / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p; };
    const ymax = s.ymax || (nums.length ? nice(Math.max(...nums) * 1.1) : 100);
    const slot = (x1 - x0) / s.series.length, bw = Math.min(150, slot * .56);
    let o = `<svg viewBox="0 0 ${W} ${H}"><defs>${hatch}</defs>`;
    for (let k = 0; k <= 4; k++) { const y = yb - (yb - yt) * k / 4; o += `<path d="M${x0} ${y}H${x1}" stroke="#662121" stroke-width="2" stroke-dasharray="4 6" opacity=".4"/><text class="axis-t" x="${x0 - 14}" y="${y + 7}" text-anchor="end">${+(ymax * k / 4).toFixed(1)}</text>`; }
    o += `<text class="axis-t" transform="translate(30 ${(yb + yt) / 2}) rotate(-90)" text-anchor="middle" style="font-size:24px">${esc(s.y)}</text>`;
    s.series.forEach((sr, i) => {
      const v = vals[i], cx = x0 + slot * (i + .5), d = 500 + i * 160;
      const lab = lines(sr.label, 11).map((t, j) => `<tspan x="${cx}" dy="${j ? 30 : 0}">${esc(t)}</tspan>`).join('');
      o += `<text class="lab-t" x="${cx}" y="${yb + 42}" text-anchor="middle">${lab}</text>`;
      if (v && typeof v.value === 'number') {
        const h = (yb - yt) * v.value / ymax, y = yb - h;
        o += `<rect class="a-grow" style="--d:${d}ms" x="${cx - bw / 2}" y="${y}" width="${bw}" height="${h}" fill="${COL[sr.color] || COL.maroon}" stroke="#662121" stroke-width="4"/>`;
        o += `<text class="val-t a-fade" style="--d:${d + 700}ms" x="${cx}" y="${y - 14}" text-anchor="middle">${+v.value}</text>`;
        o += svgStamp(v.label, cx, yb + 90, d + 800);
      } else {
        const h = (yb - yt) * .55;
        o += `<rect class="a-fade" style="--d:${d}ms" x="${cx - bw / 2}" y="${yb - h}" width="${bw}" height="${h}" fill="url(#hatch)" stroke="#662121" stroke-width="4" stroke-dasharray="14 9"/>`;
        o += `<text class="lab-t a-pop" style="--d:${d + 400}ms;font-size:34px" transform="translate(${cx + 10} ${yb - h / 2}) rotate(-90)" text-anchor="middle">pending</text>`;
        o += svgStamp('PENDING', cx, yb + 90, d + 800);
      }
    });
    o += `<path d="M${x0} ${yb}H${x1}" stroke="#662121" stroke-width="5"/><path d="M${x0} ${yt - 10}V${yb}" stroke="#662121" stroke-width="5"/></svg>`;
    return o;
  }

  L.bars = (s, ctx) => `
    <div class="bars${s.id === 'constrained' ? ' dense' : ''}">
    ${title(s)}
    ${s.lead ? `<div class="lead-t a-right" style="--d:300ms">${ctx.tpl(s.lead)}</div>` : ''}
    <div class="chartbox a-up" style="--d:300ms"><span class="tape"></span>${barChart(s, ctx)}</div>
    ${asideHTML(s.aside || [], ctx, 600)}
    </div>${s.id === 'results' ? stk('cat-7', 210, 770, 20, -6, 1500) : stk('cat-laptop', 115, 1790, 918, 5, 1500)}${stk('star', 60, 1750, 14, 0, 1500, 'wig')}${tags(s)}`;

  function kneeChart(s, ctx) {
    const W = 1200, H = 600, x0 = 120, x1 = 1150, yb = 480, yt = 60;
    const cap = ctx.R('load_capacity'), knee = ctx.R('load_knee'), curve = ctx.R('load_curve');
    let o = `<svg viewBox="0 0 ${W} ${H}">`;
    for (let k = 0; k <= 4; k++) { const y = yb - (yb - yt) * k / 4; o += `<path d="M${x0} ${y}H${x1}" stroke="#662121" stroke-width="2" stroke-dasharray="4 6" opacity=".4"/><text class="axis-t" x="${x0 - 14}" y="${y + 7}" text-anchor="end">${k * 25}</text>`; }
    o += `<path d="M${x0} ${yb}H${x1}" stroke="#662121" stroke-width="5"/><path d="M${x0} ${yt - 10}V${yb}" stroke="#662121" stroke-width="5"/>`;
    o += `<text class="axis-t" transform="translate(30 ${(yb + yt) / 2}) rotate(-90)" text-anchor="middle" style="font-size:24px">${esc(s.y)}</text><text class="axis-t" x="${(x0 + x1) / 2}" y="${yb + 82}" text-anchor="middle" style="font-size:26px">${esc(s.x)}</text>`;
    const have = curve && Array.isArray(curve.value) && curve.value.length > 1;
    if (have) {
      const xm = Math.max(...curve.value.map(p => p[0]));
      const pts = curve.value.map(p => `${x0 + (x1 - x0) * p[0] / xm},${yb - (yb - yt) * p[1] / 100}`).join(' ');
      o += `<polyline class="a-draw" pathLength="1" style="--d:500ms" points="${pts}" fill="none" stroke="#13110E" stroke-width="6" stroke-linejoin="round" stroke-linecap="round"/>`;
      for (let t = 0; t <= xm + 0.01; t += 8) { const x = x0 + (x1 - x0) * t / xm; o += `<path d="M${x} ${yb}v12" stroke="#662121" stroke-width="3"/><text class="axis-t" x="${x}" y="${yb + 38}" text-anchor="middle">${t}</text>`; }
      [['load_capacity', cap, '#662121'], ['load_knee', knee, '#8E2D1F']].forEach(([k, v, c]) => { if (v && typeof v.value === 'number') { const x = x0 + (x1 - x0) * v.value / xm, isK = k === 'load_knee'; o += `<path d="M${x} ${yt}V${yb}" stroke="${c}" stroke-width="4" stroke-dasharray="10 8"/><text class="lab-t" x="${isK ? x + 10 : x - 10}" y="${yt + 150}" text-anchor="${isK ? 'start' : 'end'}" style="fill:${c}">${isK ? 'knee' : 'capacity'}</text>`; } });
    } else {
      o += `<path class="a-draw" pathLength="1" style="--d:500ms" d="M${x0 + 20} ${yt + 40}C420 ${yt + 40} 560 ${yt + 60} 700 ${yt + 150}S980 ${yb - 60} ${x1 - 20} ${yb - 40}" fill="none" stroke="#662121" stroke-width="6" stroke-linecap="round" opacity=".55"/>`;
      o += `<g class="a-pop" style="--d:1100ms;--rot:-8deg"><rect x="470" y="170" width="440" height="130" fill="none" stroke="#662121" stroke-width="7"/><text class="stampt" x="690" y="258" text-anchor="middle" style="font-size:84px">PENDING</text></g>`;
      o += `<g class="a-pop" style="--d:1500ms;--rot:5deg"><path d="M120 300l40-50 56 24 40-38 24 80-70 40z" fill="var(--tape-gray)" transform="translate(40 -60)"/><text class="stampt" x="236" y="270" text-anchor="middle">?</text></g>`;
    }
    return o + '</svg>';
  }

  L.knee = (s, ctx) => `
    <div class="knee">
    ${title(s)}
    <div class="lead-t a-right" style="--d:300ms">${ctx.tpl(s.lead)}</div>
    <div class="plan-t a-right" style="--d:450ms;top:215px">${ctx.tpl(s.plan)}</div>
    <div class="chartbox a-up" style="--d:300ms"><span class="tape"></span>${kneeChart(s, ctx)}</div>
    ${asideHTML(s.aside, ctx, 600)}
    </div>${stk('cat-stopwatch', 190, 1640, 840, 5, 1500)}${stk('star', 60, 1750, 14, 0, 1500, 'wig')}${tags(s)}`;

  L.scene = (s, ctx) => `
    <div class="scene" data-scene="${s.scene}">
    <div class="hdr"><div class="stitle display a-left" data-jitter style="filter:none">${esc(s.title)}</div>
      <div class="react">${s.scene === 'sim' ? stk('cat-laptop', 150, 0, 0, -6, 700, 'wig r', 'position:relative;left:auto;top:auto') + stk('plane', 90, 0, 0, 8, 900, 'wig r', 'position:relative;left:auto;top:auto') + stk('sparkle', 70, 0, 0, 0, 1100, 'wig r', 'position:relative;left:auto;top:auto')
        : stk('cat-headset', 150, 0, 0, -6, 700, 'wig r', 'position:relative;left:auto;top:auto') + stk('lightning', 80, 0, 0, 8, 900, 'wig r', 'position:relative;left:auto;top:auto') + stk('wifi', 80, 0, 0, -4, 1100, 'wig r', 'position:relative;left:auto;top:auto')}</div>
      <div class="sp"></div>${s.scene === 'dashboard' ? '' : (s.tags || []).slice(0, 1).map(t => badge(t, 0)).join('')}
      <div class="sw" data-sw><span class="on" data-m="live">${s.scene === 'sim' ? 'Run' : 'Live'}</span><span data-m="replay">Replay</span></div></div>
    <div class="view"><iframe title="${esc(s.title)}" allow="fullscreen" hidden></iframe>
      ${s.qualifier ? `<div class="scene-q">${esc(s.qualifier)}</div>` : ''}
      <div class="offline">
        <div class="mock">${ctx.mockPanel(s)}${stk('cat-2', 220, { r: -50 }, -60, 6, 400)}${stk('question', 100, -30, -40, -10, 600)}</div>
        <div class="msg"><h2 data-fbh></h2><p data-fbp></p><p>${esc(s.start_hint || '')}</p>
          <button class="btn" data-retry>Retry</button><button class="btn" data-fbreplay>Show replay</button></div></div></div>
    ${s.caveat ? `<div class="cav-card a-pop" style="--d:900ms;--rot:-1.5deg">${tape('corner')}<b>Caveat</b> ${esc(s.caveat)}</div>` : ''}
    </div>`;

  L.roadmap = (s, ctx) => `
    <div class="roadmap">
    ${title(s)}
    <div class="pol stagger">${s.policies.map((p, i) => `<div class="p a-up" style="--i:${i};--d:300ms;--rot:${[-1.5, 1, -.5, 1.5, -1, .8][i]}deg"><div class="id">${p.id}</div><div class="t">${esc(p.t)}</div>${p.note ? `<div class="pn">${esc(p.note)}</div>` : ''}</div>`).join('')}</div>
    <div class="contract a-right" style="--d:500ms"><h3>${esc(s.contract_h || 'Runtime contract')}</h3>${bullets(s.contract, ctx)}</div>
    <div class="weeks stagger">${s.weeks.map((w, i) => `<div class="wk a-left" style="--i:${i};--d:1000ms"><b>${esc(w.w)}</b>${esc(w.t)}</div>`).join('')}</div>
    <div class="sticker-gray abs a-pop" style="left:1400px;top:110px;--d:1800ms;--rot:5deg"><span class="label" style="font-size:30px">${esc(s.sticker || 'Plan, not results')}</span></div>
    ${stk('cat-8', 240, 1030, 24, -5, 1500)}${stk('arrow-straight', 140, 1560, 700, 0, 1900)}
    </div>${tags(s)}`;

  L.cards = (s, ctx) => `
    <div class="cards">
    ${title(s)}
    <div class="cgrid stagger">${s.cards.map((c, i) => `<div class="card a-up ${i === s.cards.length - 1 ? 'hot' : ''}" style="--i:${i};--d:300ms;--rot:${[-1, .8, -.6, 1, -.8, .6][i % 6]}deg"><h3>${esc(c.h)}</h3><p>${ctx.tpl(c.t)}</p></div>`).join('')}</div>
    </div>${stk('cat-5', 470, 1380, 40, 3, 1400)}${stk('exclaim', 110, 1330, 190, -8, 1700)}${tags(s)}`;

  L.limits = (s, ctx) => `
    <div class="limits">
    ${title(s)}
    <div class="l card torn a-left" style="--d:300ms"><h3>Limits</h3>${bullets(s.limits, ctx)}</div>
    <div class="n card a-right" style="--d:450ms"><h3>Next</h3>${bullets(s.next, ctx)}</div>
    </div>${stk('cat-stopwatch', 200, 1100, 60, 6, 1400)}${stk('squiggle', 330, 1380, 120, 0, 1600)}${tags(s)}`;

  L.closing = (s, ctx) => `
    <div class="closing">
    ${title(s, 'a-left')}
    ${s.script ? `<div class="script script a-up" style="--d:500ms">${esc(s.script)}</div>` : ''}
    <div class="recap stagger">${s.recap.map((r, i) => `<div class="polaroid a-right" style="--i:${i};--d:700ms;--rot:${[-4, 2, -2][i]}deg"><div class="photo">${r.cols ? `<div class="big-num two">${r.cols.map((c, j) => `${j ? '<small class="vs">vs</small>' : ''}<span>${esc(c)}</span>`).join('')}</div>` : `<div class="big-num">${r.k ? ctx.tpl('{{' + r.k + '|v}}') : esc(r.big)}</div>`}</div><div class="cap">${esc(r.t)}</div></div>`).join('')}</div>
    <div class="sticker-gray abs a-pop wig" style="left:150px;top:880px;--d:1600ms;--rot:-6deg"><span class="display" style="font-size:80px;filter:none">!!</span></div>
    ${stk('cat-1', 300, 1590, 850, 4, 1600)}${stk('heart', 90, 1680, 80, 10, 1700)}${stk('sparkle', 90, 120, 100, -8, 1900)}${stars(1740, 150, 1800)}
    </div>${tags(s)}`;

  L.thanks = (s, ctx) => `
    <div class="thanks">
    <div class="tile-paper paper-light a-pop" style="--d:150ms;--rot:-1.2deg"></div>
    ${title(s, 'a-left')}
    <div class="script a-up" style="--d:700ms">${esc(s.script)}</div>
    ${stk('cat-7', 600, { r: 110 }, 190, 5, 900, 'wig cat', '--s:600px')}
    <div class="bang abs a-pop wig" style="--d:1500ms;--rot:-8deg"><span class="display" style="filter:none">!!</span></div>
    ${stk('sparkle', 90, 1230, 90, -8, 1800)}
    </div>`;

  /* a native chart from js/charts.js (slide.chart) with the lead text and aside tiles of the bars layout */
  L.fig = (s, ctx) => `
    <div class="bars fig dense f-${s.id}">
    ${title(s)}
    ${s.lead ? `<div class="lead-t a-right" style="--d:300ms">${ctx.tpl(s.lead)}</div>` : ''}
    <div class="chartbox a-up" style="--d:300ms${s.chartbox ? ';' + s.chartbox : ''}"><span class="tape"></span>${DeckCharts[s.chart](s, ctx)}</div>
    ${asideHTML(s.aside || [], ctx, 600)}
    </div>${stk(s.sticker || 'cat-laptop', s.sticker_w || 115, s.sticker_x || 1790, s.sticker_y || 918, 5, 1500)}${stk('star', 60, 1750, 14, 0, 1500, 'wig')}${tags(s)}`;

  /* evidence chips + one-line limit, bottom right of claim slides. Full run IDs live only in the chip tooltips. */
  L.limitLine = (s) => `<div class="limit-line a-fade" style="--d:1400ms">${(s.ev || []).map(e => `<b class="evc" title="${esc(e.id)}">${esc(e.k)}</b>`).join('')}${s.limit ? `<span class="lim"><b>Limit:</b> ${esc(s.limit)}</span>` : ''}</div>`;
  g.DeckLayouts = L;
})(window);
