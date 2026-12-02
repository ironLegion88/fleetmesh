/* Hand-built SVG art for the deck (maroon ink on paper). Each function(ctx) returns an SVG string. */
(function (g) {
  const M = 'var(--maroon)', INK = 'var(--ink)', ST = 'var(--sticker)', PH = 'var(--paper-hi)';
  const defs = (id) => `<defs>
    <pattern id="ht-${id}" width="9" height="9" patternUnits="userSpaceOnUse"><circle cx="4.5" cy="4.5" r="2.7" fill="#13110E"/></pattern>
    <pattern id="hd-${id}" width="9" height="9" patternUnits="userSpaceOnUse"><circle cx="4.5" cy="4.5" r="4" fill="#13110E"/></pattern>
    <pattern id="hl-${id}" width="9" height="9" patternUnits="userSpaceOnUse"><circle cx="4.5" cy="4.5" r="1.4" fill="#13110E"/></pattern>
    <marker id="ar-${id}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="#662121"/></marker>
  </defs>`;
  const star = (x, y, s, d) => `<path class="a-pop" style="--d:${d}ms" transform="translate(${x} ${y}) scale(${s})" d="M0 -22l6 15 16 1-12 10 4 16-14-9-14 9 4-16-12-10 16-1z" fill="none" stroke="${M}" stroke-width="${2.4 / s}" stroke-linejoin="round"/>`;
  const truck = (id, x, y, s, rot) => `<g transform="translate(${x} ${y}) scale(${s}) rotate(${rot || 0})">
    <rect x="60" y="230" width="560" height="360" rx="14" fill="${ST}"/><rect x="60" y="230" width="560" height="360" rx="14" fill="url(#ht-${id})"/>
    <rect x="100" y="270" width="200" height="120" fill="${ST}"/><rect x="100" y="270" width="200" height="120" fill="url(#hl-${id})"/>
    <path d="M640 330h170l120 130v130H640z" fill="${ST}"/><path d="M640 330h170l120 130v130H640z" fill="url(#hd-${id})"/>
    <path d="M672 362h122l70 88H672z" fill="${ST}"/><path d="M672 362h122l70 88H672z" fill="url(#hl-${id})"/>
    <g fill="${INK}"><circle cx="210" cy="610" r="72"/><circle cx="340" cy="610" r="72"/><circle cx="800" cy="610" r="72"/></g>
    <g fill="${ST}"><circle cx="210" cy="610" r="26"/><circle cx="340" cy="610" r="26"/><circle cx="800" cy="610" r="26"/></g></g>`;
  const robot = (id, x, y, s) => `<g transform="translate(${x} ${y}) scale(${s})">
    <rect x="40" y="120" width="220" height="190" rx="22" fill="${ST}"/><rect x="40" y="120" width="220" height="190" rx="22" fill="url(#ht-${id})"/>
    <rect x="80" y="40" width="140" height="100" rx="18" fill="${ST}"/><rect x="80" y="40" width="140" height="100" rx="18" fill="url(#hl-${id})"/>
    <circle cx="125" cy="88" r="16" fill="${INK}"/><circle cx="178" cy="88" r="16" fill="${INK}"/>
    <path d="M150 40V0" stroke="${INK}" stroke-width="8"/><circle cx="150" cy="-4" r="12" fill="${INK}"/>
    <rect x="60" y="310" width="60" height="70" fill="${INK}"/><rect x="180" y="310" width="60" height="70" fill="${INK}"/></g>`;

  const A = {};

  A.cover = () => `<svg viewBox="0 0 1000 900" class="cutout" style="width:100%;height:100%;overflow:visible">${defs('cv')}
    ${truck('cv', 20, 90, 1.0, -4)}
    <g fill="none" stroke="${M}" stroke-width="7" stroke-linecap="round" class="a-draw" style="--d:900ms"><path pathLength="1" d="M900 250c40-30 60-80 40-130" /></g>
    <g fill="none" stroke="${INK}" stroke-width="6" stroke-linecap="round"><path class="a-draw" style="--d:1000ms" pathLength="1" d="M860 300c70-20 110-90 90-170"/><path class="a-draw" style="--d:1100ms" pathLength="1" d="M810 340c110-20 190-110 170-230"/></g></svg>`;

  A.fleet = () => `<svg viewBox="0 0 860 880">${defs('fl')}
    <g class="a-pop" style="--d:300ms;--rot:-3deg"><rect x="470" y="40" width="330" height="230" rx="16" fill="${INK}" transform="translate(9 9)"/><rect x="470" y="40" width="330" height="230" rx="16" fill="${ST}" stroke="${M}" stroke-width="5"/>
      <rect x="520" y="80" width="130" height="100" fill="${INK}"/><rect x="520" y="80" width="130" height="100" fill="url(#hl-fl)"/><circle cx="730" cy="130" r="38" fill="none" stroke="${M}" stroke-width="6"/><circle cx="730" cy="130" r="14" fill="${M}"/>
      <text x="635" y="238" text-anchor="middle" class="lab-t" style="font-size:44px">Nearby helper</text></g>
    <g fill="none" stroke="${M}" stroke-width="5" stroke-dasharray="14 12" marker-end="url(#ar-fl)"><path class="a-fade" style="--d:900ms" d="M300 430C320 330 420 270 520 275"/><path class="a-fade" style="--d:1100ms" d="M600 450C640 400 650 350 620 285"/></g>
    <g class="a-left" style="--d:0ms;--rot:-2deg">${truck('fl', 10, 330, .46)}</g>
    <g class="a-right" style="--d:150ms;--rot:2deg">${robot('fl', 540, 430, .7)}</g>
    <text x="150" y="780" text-anchor="middle" class="lab-t" style="font-size:40px">vehicle</text><text x="650" y="780" text-anchor="middle" class="lab-t" style="font-size:40px">robot</text>
    <g class="a-pop" style="--d:1300ms;--rot:6deg"><path d="M330 210l30-40 40 20 30-30 20 60-60 30z" fill="var(--tape-gray)"/><text x="410" y="236" text-anchor="middle" class="stampt">?</text></g>
    ${star(60, 130, 1.1, 1500)}${star(110, 80, .7, 1600)}</svg>`;

  A.architecture = () => `<svg viewBox="0 0 1780 620">${defs('ar')}
    <g class="a-left" style="--d:0ms"><rect x="49" y="109" width="400" height="360" fill="${INK}"/><rect x="40" y="100" width="400" height="360" fill="${PH}" stroke="${M}" stroke-width="5"/>
      <text x="240" y="152" text-anchor="middle" class="lab-t" style="font-size:44px">Pi 5 requester</text>
      <g stroke="${M}" stroke-width="4" fill="${ST}"><rect x="70" y="180" width="70" height="52"/><rect x="90" y="190" width="70" height="52" /><rect x="110" y="200" width="70" height="52"/></g>
      <text x="192" y="212" class="axis-t" style="font-size:27px">replayed</text><text x="192" y="244" class="axis-t" style="font-size:27px">COCO images</text>
      <rect x="70" y="290" width="150" height="56" fill="none" stroke="${M}" stroke-width="4"/><text x="145" y="328" text-anchor="middle" class="axis-t" style="font-size:30px">policy</text>
      <rect x="240" y="378" width="170" height="62" fill="${ST}" stroke="${C('ochre')}" stroke-width="6"/><text x="325" y="410" text-anchor="middle" class="axis-t" style="font-size:28px">local Tiny</text><text x="325" y="434" text-anchor="middle" class="axis-t" style="font-size:23px">fallback</text></g>
    <g class="a-right" style="--d:150ms"><rect x="1349" y="109" width="400" height="360" fill="${INK}"/><rect x="1340" y="100" width="400" height="360" fill="${PH}" stroke="${M}" stroke-width="5"/>
      <text x="1540" y="152" text-anchor="middle" class="lab-t" style="font-size:44px">Jetson helper</text>
      <rect x="1370" y="180" width="160" height="62" fill="none" stroke="${M}" stroke-width="4"/><text x="1450" y="208" text-anchor="middle" class="axis-t" style="font-size:26px">admission</text><text x="1450" y="236" text-anchor="middle" class="axis-t" style="font-size:26px">and expiry</text>
      <rect x="1550" y="180" width="160" height="62" fill="${ST}" stroke="${C('ochre')}" stroke-width="6"/><text x="1630" y="208" text-anchor="middle" class="axis-t" style="font-size:26px">CUDA</text><text x="1630" y="236" text-anchor="middle" class="axis-t" style="font-size:26px">YOLOX-Tiny</text></g>
    <g class="a-pop" style="--d:1700ms;--rot:-2deg"><rect x="1370" y="290" width="340" height="140" fill="none" stroke="${C('brick')}" stroke-width="5" stroke-dasharray="12 8"/>
      <text x="1540" y="340" text-anchor="middle" class="lab-t" style="font-size:36px;fill:${C('brick')}">foreground task</text><text x="1540" y="378" text-anchor="middle" class="axis-t" style="font-size:27px">own periodic stream,</text><text x="1540" y="406" text-anchor="middle" class="axis-t" style="font-size:27px">own deadlines</text></g>
    <g class="a-fade" style="--d:500ms"><path id="lnk" d="M440 250H1340" fill="none" stroke="${INK}" stroke-width="16"/><path d="M440 250H1340" fill="none" stroke="${PH}" stroke-width="5" stroke-dasharray="3 14"/>
      <text x="660" y="318" text-anchor="middle" class="lab-t" style="font-size:34px">direct link, ${'1 GbE'}</text></g>
    <g fill="${C('ochre')}" stroke="${M}" stroke-width="3" class="a-fade" style="--d:1500ms">
      <circle r="14"><animateMotion dur="3s" repeatCount="indefinite" begin="0s" path="M440 232H1340"/></circle>
      <circle r="14"><animateMotion dur="3s" repeatCount="indefinite" begin="1s" path="M440 232H1340"/></circle>
      <circle r="14" fill="${PH}"><animateMotion dur="3s" repeatCount="indefinite" begin="1.8s" path="M1340 268H440"/></circle></g>
    <text x="610" y="196" class="axis-t a-fade" style="font-size:30px;--d:1500ms">JPEG + deadline</text><text x="1000" y="318" class="axis-t a-fade" style="font-size:0">.</text>
    <text x="1190" y="214" text-anchor="end" class="axis-t a-fade" style="font-size:30px;--d:1500ms">result + status</text>
    <g class="a-pop" style="--d:900ms;--rot:-4deg"><rect x="780" y="40" width="220" height="86" fill="var(--tape-gray)" stroke="${M}" stroke-width="3"/><circle cx="830" cy="83" r="26" fill="none" stroke="${M}" stroke-width="5"/><path d="M830 83V66M830 83l14 8" stroke="${M}" stroke-width="5" fill="none" stroke-linecap="round"/><text x="935" y="94" text-anchor="middle" class="lab-t" style="font-size:34px">deadline</text></g>
    <path class="a-draw" style="--d:1300ms" pathLength="1" d="M890 270C890 520 360 560 300 470" fill="none" stroke="${C('ochre')}" stroke-width="8" stroke-dasharray="1" marker-end="url(#ar-ar)"/>
    <text x="640" y="598" text-anchor="middle" class="axis-t a-fade" style="font-size:25px;--d:1700ms">Remote failure or skipped route: attempt local Tiny if the remaining budget permits</text>
    <g class="a-fade" style="--d:2100ms"><text x="1060" y="494" class="lab-t" style="font-size:26px">R</text><text x="1740" y="494" text-anchor="end" class="lab-t" style="font-size:26px">C = min(D, F) = 250 ms</text>
      <rect x="1060" y="503" width="279.5999999999999" height="46" fill="${ST}" stroke="${M}" stroke-width="4"/><text x="1199.8" y="534" text-anchor="middle" class="axis-t" style="font-size:24px">remote ~103 ms</text>
      <rect x="1339.6" y="503" width="329.10000000000014" height="46" fill="var(--tape-gray)" stroke="${C('brick')}" stroke-width="5" stroke-dasharray="10 6"/><text x="1504.15" y="534" text-anchor="middle" class="axis-t" style="font-size:24px">local 121 ms</text>
      <rect x="1668.7" y="503" width="3" height="46" fill="${C('brick')}"/>
      <rect x="1671.7" y="503" width="68.29999999999995" height="46" fill="${C('ochre')}" fill-opacity=".45" stroke="${C('brick')}" stroke-width="5"/><text x="1705.85" y="534" text-anchor="middle" class="axis-t" style="font-size:22px">H 25</text>
      <text x="1670.2" y="572" text-anchor="middle" class="axis-t" style="font-size:20px">+1 ms validation</text>
      <text x="1539.8" y="596" text-anchor="middle" class="axis-t" style="font-size:22px">reserve 147 ms = 121 local + 1 validation</text>
      <text x="1539.8" y="618" text-anchor="middle" class="axis-t" style="font-size:22px">+ 25 hand-off (counted once)</text></g>
    <image class="a-plane" href="../assets/stickers/svg/plane.svg" x="-60" y="-60" width="120" height="120" style="--d:1800ms"/>
    ${star(980, 520, 1, 2000)}${star(1010, 575, .6, 2100)}</svg>`;

  function C(n) { return `var(--${n})`; }

  A.testbed = (ctx) => `<svg viewBox="0 0 900 760">${defs('tb')}
    <g class="a-left" style="--rot:-3deg;--d:0ms"><rect x="52" y="72" width="400" height="260" rx="18" fill="${INK}"/><rect x="40" y="60" width="400" height="260" rx="18" fill="${ST}" stroke="${M}" stroke-width="5"/>
      <g fill="${INK}"><rect x="62" y="76" width="300" height="12"/></g><g fill="${M}">${Array.from({ length: 20 }, (_, i) => `<circle cx="${70 + i * 15}" cy="82" r="3.2" fill="${ST}"/>`).join('')}</g>
      <rect x="120" y="120" width="130" height="100" fill="${INK}"/><rect x="120" y="120" width="130" height="100" fill="url(#hl-tb)"/>
      <rect x="290" y="120" width="60" height="60" fill="none" stroke="${M}" stroke-width="4"/><rect x="362" y="120" width="58" height="60" fill="none" stroke="${M}" stroke-width="4"/>
      <rect x="370" y="220" width="70" height="70" fill="none" stroke="${M}" stroke-width="5"/><rect x="62" y="240" width="60" height="50" fill="${INK}"/>
      <circle cx="60" cy="300" r="8" fill="${M}"/><circle cx="420" cy="300" r="8" fill="${M}"/>
      <rect x="60" y="326" width="320" height="52" fill="${M}"/><text x="220" y="364" text-anchor="middle" style="font-family:var(--font-label);font-size:32px;letter-spacing:.06em;fill:var(--paper-hi);text-transform:uppercase">Pi 5 8 GB / requester</text></g>
    <g class="a-right" style="--rot:2deg;--d:200ms"><rect x="472" y="432" width="400" height="236" rx="18" fill="${INK}"/><rect x="460" y="420" width="400" height="236" rx="18" fill="${ST}" stroke="${M}" stroke-width="5"/>
      <rect x="500" y="450" width="230" height="130" fill="${INK}"/><rect x="500" y="450" width="230" height="130" fill="url(#ht-tb)"/>
      ${Array.from({ length: 9 }, (_, i) => `<path d="M${510 + i * 24} 452v126" stroke="${ST}" stroke-width="3"/>`).join('')}
      <circle cx="800" cy="520" r="44" fill="${ST}" stroke="${M}" stroke-width="5"/><circle cx="800" cy="520" r="14" fill="${M}"/>
      <rect x="500" y="600" width="70" height="40" fill="none" stroke="${M}" stroke-width="4"/>
      <rect x="480" y="676" width="360" height="52" fill="${M}"/><text x="660" y="714" text-anchor="middle" style="font-family:var(--font-label);font-size:32px;letter-spacing:.06em;fill:var(--paper-hi);text-transform:uppercase">Orin Nano / helper</text></g>
    <path class="a-draw" style="--d:900ms" pathLength="1" d="M440 250C620 250 640 330 600 420" fill="none" stroke="${INK}" stroke-width="14" stroke-linecap="round"/>
    <path class="a-draw" style="--d:900ms" pathLength="1" d="M440 250C620 250 640 330 600 420" fill="none" stroke="${C('ochre')}" stroke-width="5" stroke-linecap="round"/>
    <g class="a-pop" style="--d:1500ms;--rot:3deg"><rect x="590" y="230" width="270" height="86" fill="var(--tape-gray)" stroke="${M}" stroke-width="3"/><text x="725" y="266" text-anchor="middle" class="lab-t" style="font-size:30px">direct link</text><text x="725" y="302" text-anchor="middle" class="axis-t" style="font-size:24px">${ctx.plain('link_rate')}, ${ctx.plain('link_rtt')}</text></g>
    <g class="a-fade" style="--d:1900ms" fill="none" stroke="${M}" stroke-width="3" stroke-dasharray="3 9" stroke-linecap="round"><path d="M80 470c50-50 120-50 170 0"/><path d="M110 500c32-30 80-30 112 0"/></g>
    <text x="165" y="540" text-anchor="middle" class="axis-t a-fade" style="font-size:24px;--d:1900ms">Wi-Fi: management only</text>
    ${star(820, 120, 1, 2200)}${star(760, 70, .6, 2300)}</svg>`;

  g.DeckArt = A;
})(window);
