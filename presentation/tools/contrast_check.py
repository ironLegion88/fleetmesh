"""WCAG contrast audit for the FleetMesh scrapbook tokens.
Run: python contrast_check.py   (reads ../tokens.css; paper tile sampled from ../assets/paper if present)
Text pairs must be >= 4.5:1, graphics (chart lines, bars, icons, borders) >= 3:1. Exit 1 on any failure."""
import re, sys, os
here = os.path.dirname(os.path.abspath(__file__)); root = os.path.dirname(here)
css = open(os.path.join(root, "tokens.css"), encoding="utf-8").read()
V = {k: v for k, v in re.findall(r"--([\w-]+):\s*(#[0-9A-Fa-f]{6})", css)}


def rgb(h): h = h.lstrip("#"); return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
def lin(c): c /= 255; return c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
def L(c): r, g, b = (lin(x) for x in c); return .2126 * r + .7152 * g + .0722 * b
def ratio(a, b): la, lb = sorted((L(a), L(b)), reverse=True); return (la + .05) / (lb + .05)
def mix(fg, bg, a): return tuple(round(f * a + b * (1 - a)) for f, b in zip(fg, bg))
def C(n): return rgb(V[n]) if n in V else rgb(n)


# paper background as it really renders: darkest 3% of the tile (worst case for dark text) and brightest 3% (worst for light text)
paper_dark_px = P10 = C("paper-lo")
try:
    from PIL import Image; import numpy as np
    a = np.array(Image.open(os.path.join(root, "assets", "paper", "paper-kraft.jpg")).convert("RGB")).reshape(-1, 3)
    lum = a @ np.array([.2126, .7152, .0722]); idx = np.argsort(lum)
    n = len(idx) // 33; paper_dark_px = tuple(int(x) for x in a[idx[:n]].mean(0)); n10 = len(idx) // 10; P10 = tuple(int(x) for x in a[idx[:n10]].mean(0))
except Exception as e:
    print("note: no tile sampling:", e)
PD = paper_dark_px
text, gfx = [], []
for bgn, bg in (("paper (darkest crease)", PD), ("paper", C("paper")), ("paper-hi", C("paper-hi")), ("paper-lo", C("paper-lo")), ("sticker", C("sticker"))):
    for fgn in ("maroon", "ink"):
        text.append((f"{fgn} text on {bgn}", C(fgn), bg))
for bgn in ("maroon", "ink", "maroon-soft"):
    text.append((f"paper-hi text on {bgn} (buttons/bands/th)", C("paper-hi"), C(bgn)))
    text.append((f"white text on {bgn}", rgb("#FFFFFF"), C(bgn)))
for bgn in ("brick", "olive", "slate"):
    text.append((f"white text on {bgn}", rgb("#FFFFFF"), C(bgn)))
text.append(("paper-hi text on ochre", C("paper-hi"), C("ochre")))
text.append(("polaroid caption maroon on white", C("maroon"), rgb("#FFFFFF")))
for n_ in ("brick", "olive", "slate"):
    text.append((f"{n_} text on paper-hi", C(n_), C("paper-hi")))
for col in ("maroon", "ink", "brick", "ochre", "olive", "slate"):
    for bgn in ("paper (darkest crease)", "paper-hi"):
        gfx.append((f"chart fill/line {col} vs {bgn}", C(col), P10 if "crease" in bgn else C("paper-hi")))
gfx.append(("chart gridline (maroon@80% on paper-hi)", mix(C("maroon"), C("paper-hi"), .8), C("paper-hi")))
gfx.append(("chart gridline (maroon@80% on paper darkest)", mix(C("maroon"), P10, .8), P10))
gfx.append(("map road line (maroon@70% on paper-hi)", mix(C("maroon"), C("paper-hi"), .7), C("paper-hi")))
gfx.append(("legend swatch border maroon on paper", C("maroon"), P10))
gfx.append(("card border maroon on paper", C("maroon"), P10))
gfx.append(("dot marker cream border on maroon", C("sticker"), C("maroon")))
fails = 0
for title, items, need in (("TEXT (>=4.5)", text, 4.5), ("GRAPHICS (>=3.0)", gfx, 3.0)):
    print("\n" + title)
    for name, fg, bg in items:
        r = ratio(fg, bg); ok = r >= need; fails += not ok
        print(f"  {'ok  ' if ok else 'FAIL'} {r:5.2f}  {name}")
print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
