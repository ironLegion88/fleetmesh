# FleetMesh style spec: "Red Bold Scrapbook"

Source: Canva template, 10 slides, 1440x810 (16:9), 36.5 s MP4 (1920x1080, 30 fps). Reference renders: `reference/pages/p01..p10.png`, `reference/frames/` (deduped 4 fps), contact sheets `reference/*_sheet*.png`. Working demo: `style-demo.html` (uses `tokens.css`).

**Vibe:** a hand-assembled zine on crumpled kraft paper. Maroon cut-paper letters, black-and-white halftone cutout stickers with a cream border and a hard black drop shadow, tilted polaroids, doodled stars and exclamation marks. Warm, flat, loud, two-ink (maroon on cream). It is playful, not corporate.

## 1. Palette (pixel-sampled from the PDF renders)

| Token | Hex | Role | Share |
|---|---|---|---|
| `--paper` | #F2DAAE | background (varies #E4CCA4 to #F6E0B4 across creases) | ~58% |
| `--paper-hi` / `--paper-lo` / `--paper-crease` | #F6E0B4 / #E4CCA4 / #D9BE92 | crease light, shade, deep crease | texture |
| `--maroon` | #662121 | ALL text, titles, bands, doodles. The only ink. | ~4% |
| `--maroon-soft` | #753630 | heart sticker, tinted maroon | <1% |
| `--ink` | #13110E | black hard shadow under cutouts, halftone dots | ~3% |
| `--sticker` (alt #FCEDE3) | #FBE4C8 | cream die-cut border of stickers/cutouts | ~2% |
| `--polaroid` / `--polaroid-aged` | #FFFFFF / #F1F1EB | photo frames | ~2% |
| `--tape-gray` | #DAD4C8 | torn-paper gray sticker behind doodles | <1% |
| `--brown-shadow` | #C49C7C | soft shadow variant under cream stickers | <1% |

Halftone photos render as black dots on cream (mid grays are dot density only). Derived accents NOT in the reference, for charts and status: `--brick #8E2D1F`, `--ochre #7A5410`, `--olive #4B5A28`, `--slate #3E4A56` (darkened in v2 so every one is >=3:1 against crumpled paper; see section 8). Keep them muted and always outlined in maroon. Never use blue, cool grays or pure white backgrounds.

## 2. Fonts

- Display: **NF Pagkaki Regular** (Canva-only, not on Google; subset embedded in the PDF but only per-page glyphs, so not reusable). Look: all-caps, thick, jagged hand-cut paper letters, uneven letter heights/rotation, some lowercase (i, u, w) used as odd small forms and a dotted "i". Stand-in: **Londrina Solid 900** + SVG roughen filter (`#rough`, displacement 3.5) + per-letter JS jitter (+/-3deg, +/-2px). Fallbacks: `'NF Pagkaki','Impact',sans-serif`.
- Body and labels in the reference: **Schoolbell** (Google, free). Wobbly handwriting, maroon, 20-22 px at 1280 wide, line-height ~1.45, left or justified (justified gives rivers; fine, that is the look). Fallback `'Gochi Hand','Comic Sans MS',cursive`.
- Label/band text: the reference uses a condensed handwriting-caps (small, in a solid maroon bar, cream text). Use Londrina Solid 400 uppercase, letter-spacing .05em.
- Hierarchy (1440 px slide): display title 150-200 px (two lines, tight 0.92 leading; "STATISTIC"/"CONCLUSION" fill width), section sub-labels 24-28 px display caps (RESEARCH, names on polaroids), big numbers 56 px display (10% 40% 30%), body 20-22 px, tag/band 16-18 px, closing script line ("for your attention") 60 px Schoolbell lowercase.

## 3. Textures and recipes (tokens.css plus assets/)

- **Crumpled paper (v2):** `body` and `.paper` use `assets/paper/paper-kraft.jpg`, a seamless 1024 px tile (83 KB) built from the reference crumple map with shading boosted ~1.3x (deep creases, directional light) over the same `--paper` colour. Variants: `.paper-dark` (`paper-dark.jpg`), `.paper-light` (`paper-light.jpg`). Override with `--paper-img`. Also `.torn-edge` strip, `.tape-img`. `url()` paths in tokens.css resolve relative to tokens.css, so link it from `presentation/` or copy `assets/` next to it. Rebuild: `python tools/build_assets.py <reference.pdf> assets`.
- **Halftone photo:** `.halftone` = linear-gradient (dark to light) multiplied with a radial-gradient dot tile (7 px), then `filter: grayscale(1) contrast(9)`, `mix-blend-mode: multiply`. Real art uses actual photos pushed through a halftone; for FleetMesh use truck/map/robot imagery the same way, or this CSS on any gradient.
- **Die-cut sticker:** `.cutout` = stacked `drop-shadow(+-3px 0 var(--sticker))` (cream border, 6 px) plus `drop-shadow(8px 8px 0 var(--ink))` hard black offset. `.cutout.soft` swaps black for `--brown-shadow` 5 px. Edges slightly irregular (use a polygon `clip-path` or irregular SVG mask).
- **Tape:** semi-transparent #DECDAA with ragged clip-path ends (`.tape`). Implied in the reference by the cream strip photo frames (slides 5, 6: wide skewed paper strip with black offset shadow, like a torn photo strip; skewed `clip-path: polygon`).
- **Polaroid:** white card, 12/12/52 px padding, soft shadow `0 6 14 rgba(70,40,10,.28)`, rotation -5 to +4 deg, slightly different off-white per card. Caption in display caps, centered.
- **Gray scrap sticker:** `.sticker-gray` torn polygon, hosting maroon marker doodles: `!!`, `?`, three tick marks, hearts. Doodles are maroon, sketchy, double-stroked (hatching on the `?`).
- **Doodles:** hand-drawn outlined stars (maroon 2 px stroke, no fill, 3 sizes clustered), heart (filled maroon-soft with a lighter swoosh), camera (halftone sticker). `.star` is a ready SVG.
- Not present in the reference: stamps, handwritten margin notes, charts, tables, maps. Those below are extrapolations.

## 4. Layout catalog (10 slides, 9 distinct)

1. **Cover (p01):** huge 2-line title left, short blurb, maroon band label, 2x2 bullet list; giant halftone cutout cat bleeding off right edge; `!!` sticker overlapping its lower-left.
2. **Team (p02):** centered title flanked by outlined stars; row of 4 tilted polaroids (staggered baselines, different rotations).
3. **Overview (p03):** title + 2 paragraphs left (40% width), big cutout head right with sticker overlap.
4. **Background (p04):** cutout with sunglasses top-left, stars, right-aligned title top-right, two text columns beneath (left justified, right wide).
5. **Goals (p05):** big title left, wide skewed photo strip with black offset right, `!!` sticker on its corner; below 2 columns of numbered items (display numeral + ")" glyph, 22 px body).
6. **Process (p06):** skewed photo strip bleeding off the top-left with a sketched `?`, title right; below 3 columns (display subheading + justified body).
7. **Statistic (p07):** title top-left, 3 columns with big % figures; huge cutout peeking from the right edge, tick-mark doodle.
8. **Conclusion (p08):** full-width title, central cutout with glasses, text columns left (left-aligned) and right (right-aligned), stars.
9. **Documentation (p09):** centered title, 2 text columns, 3 tilted polaroids, camera sticker and heart sticker overlapping corners.
10. **Thank you (p10):** stacked rotated title (YOU overlaps THANK), script subline, cutout with glasses + `!!` sticker.

Margins: ~60-100 px sides at 1440, content block vertically centered; overlap and bleed off edges are encouraged. Everything is slightly rotated (-6 to +6 deg) except body text. Columns gutter ~40 px.

## 5. Components for the FleetMesh interface

- **Dashboard tile (`.tile`):** `--paper-hi` card, 3 px maroon border, 6 px hard maroon offset shadow, optional tape on a corner, label in Londrina caps, value in display 56 px. Alert tile = inverted (maroon fill, cream text). A tiny rotation (+/-1 deg) per tile helps.
- **Card (`.card`, `.card.torn`):** as tile; torn variant uses `--sticker` fill with ragged clip-path.
- **Band (`.band`):** solid maroon rectangle, cream caps, no radius. Use for section tags, status, buttons.
- **Chart:** flat fills maroon / brick / ochre, 3 px maroon outline on each mark, dashed maroon gridlines at 80% opacity (`.chart-grid`), line series `.chart-line` 4 px ink, line series in `--ink` with round joins, direct text in Schoolbell 16 px, legend swatches as outlined squares (`.legend`). No gradients, no shadows inside the plot.
- **Table (`table.scrap`):** maroon header row with cream caps, 2 px dashed maroon row rules.
- **Map/canvas:** `--paper-hi` field, roads as maroon strokes at 75% opacity, routes dashed maroon 2.5 px, nodes as circles with cream 3 px stroke + 2 px black offset shadow (maroon default, brick/ochre for states), band label in a corner. Sim canvas should clear to the paper texture.
- Numbers `10% 40% 30%` style: display font, maroon, centered above the paragraph.

## 6. Motion (inferred from 30 fps frames; timings +/-100 ms)

Observed: paper background is static; only content moves. Slides hold 3 s (simple) to 6+ s (text-heavy). No looping micro-animations were seen during holds (frames identical).

| Motion | Observed | Recipe |
|---|---|---|
| **Slide transition** | Whole slide pans left, next slide's elements arrive from the right, ~0.85 s total (3.8 to 4.65 s). Elements travel at slightly different speeds (title/text lead, big cutout trails), producing parallax-like overlap. | Outgoing `translateX(0 to -115%)`, incoming `translateX(115% to 0)`, 850 ms, `cubic-bezier(.65,0,.35,1)` (classes `.slide-out`/`.slide-in`). Add 0 to 120 ms per-element lag. Keep background fixed. |
| **Intro entrance (slide 1)** | Title flies in from the left already tilted (~-8 deg) and settles flat by ~0.9 s; blurb ~0.2 s later; band + list ~0.3 s; cat cutout from the right ~0.4 s; `!!` sticker pops last (~1.0 s). | `.a-left` (translateX(-120%) rotate(-8deg) to 0), 700 ms `cubic-bezier(.22,1,.36,1)`, delays 0/200/300 ms; `.a-right` for the cutout at 420 ms. |
| **Staggered polaroids (slide 2)** | Cards enter from the right in order, 100-150 ms apart, settling into their tilt; name captions arrive with them; stars appear after. | `.a-right` with `--i` * 110 ms (`.stagger`), end at `--rot`. |
| **Sticker pop-in** | Doodles/stickers appear late in each sequence with a quick scale-in; overshoot is plausible but not clearly resolvable at 4 to 10 fps. | `.a-pop`: scale .2 to 1.12 to 1, rotate -25 to +4 to rest, 520 ms `cubic-bezier(.34,1.56,.64,1)`. |
| **Text blocks** | Slide in horizontally with the slide, same ease; later columns slightly after earlier ones. | `.a-left` / `.a-up`, 600 to 700 ms, 100 ms stagger. |
| **Wiggle (optional)** | Not observed. | `.a-wiggle` on hover: +/-3 deg, 420 ms x2. |

GSAP equivalent: `gsap.from(el,{x:-300,rotation:-8,opacity:0,duration:.7,ease:"expo.out",delay:i*.11})`; transition `gsap.to(out,{xPercent:-115,duration:.85,ease:"power2.inOut"})`.

**Cannot be inferred:** exact Canva easing curves (assumed), whether stickers overshoot, per-element speeds in the transition (approximate), audio, any hover/click behaviour, text-reveal granularity (appears whole-block), whether the real transition is Canva's "Pan"/"Slide" preset. Frame rate sampling was 4 fps (10 fps near transitions).

## 7. Usage rules for implementers

1. Include `tokens.css` and the `#rough` SVG filter once (snippet in the file's last comment and in `style-demo.html`). Set `class="paper"` on the page or slide root.
2. Maroon is the only text color; invert (cream on maroon) for emphasis.
3. Rotate, overlap and bleed things; keep body text upright and readable (min 18 px on a 1280 stage).
4. Prefer hard offset shadows over blurs, except polaroids.
5. Keep animation to entrances and slide transitions; honor `prefers-reduced-motion` (included).
6. Google Fonts used: Londrina Solid, Schoolbell, Gochi Hand (fallback). For offline, self-host them or fall back to Impact/Comic Sans.

## 8. Contrast rules (v2, enforced by `python tools/contrast_check.py`)
- Text on paper: `--maroon` or `--ink` only (4.66:1 worst case on the darkest 3% of the tile; 7+ typical). Never paper-hi, white, sticker or tape-gray text on paper.
- Light text (`--paper-hi`, `#fff`) only on fills: maroon, ink, maroon-soft, brick, olive, slate, ochre. Classes: `.btn`, `.band`, `.tile.dark`, `.tile.brick`, `.stamp.missed`.
- Chart marks and lines need >=3:1 on paper: use maroon/ink/brick/olive/slate/ochre (all pass), gridlines `.chart-grid` (maroon 80%), outlines 3 px ink.
- Small text over deep creases: add `.legible` (paper halo). Checker covers 42 pairs: before v2 9 failed, after v2 0.

## 9. Sticker catalog (assets/stickers, manifest in `assets/stickers/MANIFEST.json`)
Use `<i class="stk stk-NAME" style="--s:160px;--rot:-4deg"></i>`. `--s` is the width; aspect ratio is built in. Add `.pop` (hover pop) or `.stk-pop-in` (entrance pop, 520 ms) or `.stk-bounce`. Cutouts have cream border + hard black shadow baked in; line doodles are maroon; add `.shadow` for a hard ink offset on doodles.
- **Cats, extracted from the reference** (halftone, die-cut): `stk-cat-1` peeking tabby, `-2` narrow-eyed face, `-3` cat-eye sunglasses, `-4` face strip (wide), `-5` face in torn trapezoid (wide), `-6` sitting cat, `-7` round glasses, `-8` glasses + whiskers. Also `stk-camera`, `stk-scribbles`.
- **Cats, drawn halftone SVG:** `stk-cat-headset`, `stk-cat-chip`, `stk-cat-stopwatch`, `stk-cat-laptop`.
- **Doodles (SVG):** `star`, `star-solid`, `sparkle`, `arrow-curl`, `arrow-straight`, `arrow-loop`, `plane` (paper plane), `lightning`, `wifi`, `chip`, `circuit`, `paperclip`, `scribble`, `underline`, `squiggle`, `circle-scribble`, `heart`, `question`, `exclaim` (the `!!`), `bubble`, `bubble-round`, `server`, `truck` (all as `stk-NAME`).
- **Live-text components:** stamps `.stamp.measured|simulated|planned|fallback|missed` (+ `.sm`, `.lg`; needs the `#rough` SVG filter on the page); sticky note `.note` (inline `background` for other colours); speech bubble `.bubble`; tape `.tape-img` (`.corner` for a card corner); text underlines `.u-scribble`, `.u-squiggle`; torn paper strip `.torn-edge`.
- Total `assets/` weight is about 1.8 MB. Rebuild SVGs with `python tools/build_svgs.py assets`.
- Source of extracted cats: the reference PDF embeds each cutout as an image with alpha (no GrabCut needed); the MP4 contains the same images at lower resolution, so no frames were used. Per-file provenance is in the manifest.
