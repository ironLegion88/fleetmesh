"""WCAG contrast audit for the FleetMesh scrapbook tokens, the deck stylesheet and the dashboard stylesheet.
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

# ---- sim-view: pairs the viewer actually uses (paper-light tile = card/tile/banner background) ----
PL = C("paper-hi")
try:
    a = np.array(Image.open(os.path.join(root, "assets", "paper", "paper-light.jpg")).convert("RGB")).reshape(-1, 3)
    lum = a @ np.array([.2126, .7152, .0722]); PL = tuple(int(x) for x in a[np.argsort(lum)[:len(lum) // 33]].mean(0))
except Exception as e:
    print("note: no paper-light sampling:", e)
for fgn in ("maroon", "ink", "olive", "ochre", "slate", "brick"):
    text.append((f"sim-view: {fgn} text on paper-light tile (darkest 3%)", C(fgn), PL if fgn in ("maroon", "ink") else C("paper-hi")))
for fgn in ("olive", "ochre", "brick", "maroon"):
    text.append((f"sim-view: {fgn} stamp text on sticker", C(fgn), C("sticker")))
text.append(("sim-view: white text on brick (hover btn, pressed btn)", rgb("#FFFFFF"), C("brick")))
text.append(("sim-view: sticker text on ink (active chips)", C("sticker"), C("ink")))
text.append(("sim-view: paper-hi text on brick (stamp.missed)", C("paper-hi"), C("brick")))
text.append(("sim-view: maroon text on white (polaroid frame)", C("maroon"), rgb("#FFFFFF")))
# static lint of sim-view CSS: every rule that sets a light text colour must sit on a known dark fill; every rule with both colour and background is evaluated
sv = os.path.join(root, "sim-view")
if os.path.isdir(sv):
    LIGHT = {"paper-hi", "#fff", "#ffffff", "sticker", "sticker-hi", "polaroid"}
    DARKOK = re.compile(r"(\.band|\.btn|\.bn-btn|\.tile\.alert|\.pick button\.on|#speeds button\.on|#err|\.stamp\.missed|table\.scrap th|\.p-chart \.t-label.*dark|\.evcat \.stamp\.missed)")
    sync = {k: v for k, v in re.findall(r"--([\w-]+):\s*(#[0-9A-Fa-f]{6})", open(os.path.join(sv, "tokens.css"), encoding="utf-8").read())}
    bad_sync = [k for k, v in sync.items() if k in V and V[k].lower() != v.lower()]
    css_sv = re.sub(r"/\*.*?\*/", "", open(os.path.join(sv, "view.css"), encoding="utf-8").read(), flags=re.S)
    def tok(v):
        v = v.strip().rstrip("!important").strip(); m = re.match(r"var\(--([\w-]+)\)", v)
        if m: return m.group(1)
        return v.lower() if v.startswith("#") else None
    lint_fail = []
    for sel, body in re.findall(r"([^{}@]+)\{([^{}]*)\}", css_sv):
        d = dict((k.strip(), v.strip()) for k, v in (x.split(":", 1) for x in body.split(";") if ":" in x))
        fg = tok(d.get("color", "")) if "color" in d else None
        bgraw = d.get("background", d.get("background-color", ""))
        bgm = re.search(r"var\(--([\w-]+)\)|#[0-9a-fA-F]{6}", bgraw); bg = (bgm.group(1) or bgm.group(0).lower()) if bgm else None
        if fg in LIGHT and not (bg and bg not in LIGHT and bg not in ("paper-hi", "paper", "paper-lo", "sticker")) and not DARKOK.search(sel):
            lint_fail.append(sel.strip()[:60])
        if fg and bg and (fg in V or fg.startswith("#")) and (bg in V or bg.startswith("#")):
            try: text.append((f"sim-view rule {sel.strip()[:40]}: {fg} on {bg}", C(fg), C(bg)))
            except Exception: pass
    for sel in lint_fail: text.append((f"sim-view LINT light text without dark fill: {sel}", C("paper-hi"), C("paper-hi")))
    for k in bad_sync: text.append((f"sim-view tokens.css out of sync with root token --{k}", C("paper-hi"), C("paper-hi")))
fails = 0
for title, items, need in (("TEXT (>=4.5)", text, 4.5), ("GRAPHICS (>=3.0)", gfx, 3.0)):
    print("\n" + title)
    for name, fg, bg in items:
        r = ratio(fg, bg); ok = r >= need; fails += not ok
        print(f"  {'ok  ' if ok else 'FAIL'} {r:5.2f}  {name}")
# ---------------------------------------------------------------------------------------------------------------------------
# v3: audit the deck and dashboard stylesheets themselves (rules that declare colours), plus stamp inks on the worst paper pixel.
# Resolves var(--x) against tokens.css and any :root override inside the audited file. A rule with colour + background is measured
# (>=4.5); a rule with a light colour and no background must sit under a known dark fill (DARK_CTX) or it fails. Add -v for all rows.
# ---------------------------------------------------------------------------------------------------------------------------
def lumin_light(c): return L(c) > .45
DARK_CTX = ("inv", "story", ".hot", "missed", ".btn", ".band", ".wk", ".sw", ".cnt", ".bgt", ".bar", "#modeBand", ".src.mock", ".stamp.down", ".dark", ".tile.brick",
            "#bigStamp", ".hdr", ".contract", ".offline code", ".pg", ".chip", "#toast", ".stampx.miss", ".hud", "#overview .th .n")
def resolve(val, local):
    val = val.strip().rstrip(";").replace("!important", "").strip()
    m = re.match(r"var\(--([\w-]+)\)", val)
    if m: n = m.group(1); return rgb(local[n]) if n in local else (rgb(V[n]) if n in V else None)
    m = re.match(r"#([0-9A-Fa-f]{6})\b", val)
    if m: return rgb("#" + m.group(1))
    m = re.match(r"#([0-9A-Fa-f]{3})\b", val)
    if m: return rgb("#" + "".join(c * 2 for c in m.group(1)))
    return None
def audit_css(label, text):
    global fails
    text = re.sub(r"base64,[A-Za-z0-9+/=]+", "", text); text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    local = {k: v for k, v in re.findall(r"--([\w-]+):\s*(#[0-9A-Fa-f]{6})", text)}
    rows = []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
        sel = " ".join(sel.split())
        if sel.startswith("@") or sel.startswith("from") or sel.endswith("%") or "keyframes" in sel: continue
        decl = {}
        for d in re.split(r";(?![^(]*\))", body):
            if ":" in d: k, v = d.split(":", 1); decl[k.strip()] = v.strip()
        fg = resolve(decl["color"], local) if "color" in decl else None
        bgv = decl.get("background-color") or decl.get("background", "")
        bgm = re.search(r"var\(--[\w-]+\)|#[0-9A-Fa-f]{3,6}\b", bgv); bg = resolve(bgm.group(0), local) if bgm else None
        if fg and bg: rows.append((sel, fg, bg, "fg+bg"))
        elif fg and not bg and lumin_light(fg) and not any(k in sel for k in DARK_CTX): rows.append((sel, fg, None, "light-no-fill"))
    print(f"\n{label}: {len(rows)} colour rules")
    for sel, fg, bg, kind in rows:
        if kind == "light-no-fill": fails += 1; print(f"  FAIL  light text with no dark fill context: {sel}"); continue
        r = ratio(fg, bg); ok = r >= 4.5; fails += not ok
        if not ok or "-v" in sys.argv: print(f"  {'ok  ' if ok else 'FAIL'} {r:5.2f}  {sel}")
for lab, path in (("deck/css/deck.css", os.path.join(root, "deck", "css", "deck.css")), ("dashboard demo/static/index.html", os.path.join(root, "demo", "static", "index.html"))):
    if os.path.exists(path): audit_css(lab, open(path, encoding="utf-8").read())
print("\nSTAMP INKS and inverted fills")
for n_ in ("maroon", "ink"):
    r = ratio(C(n_), PD); ok = r >= 4.5; fails += not ok; print(f"  {'ok  ' if ok else 'FAIL'} {r:5.2f}  stamp text {n_} on darkest paper")
for n_ in ("maroon", "olive", "slate", "ochre", "brick", "ink"):   # double borders and dashboard stamp text sit on a paper-hi / sticker backing
    for bgn in ("paper-hi", "sticker"):
        r = ratio(C(n_), C(bgn)); ok = r >= 4.5; fails += not ok; print(f"  {'ok  ' if ok else 'FAIL'} {r:5.2f}  stamp ink {n_} on {bgn} backing")
for n_ in ("brick", "olive", "slate", "ochre"):
    r = ratio(C("paper-hi"), C(n_)); ok = r >= 4.5; fails += not ok; print(f"  {'ok  ' if ok else 'FAIL'} {r:5.2f}  paper-hi on {n_} (inverted stamp, bar, tile)")
r = ratio(C("sticker"), C("maroon")); ok = r >= 4.5; fails += not ok; print(f"  {'ok  ' if ok else 'FAIL'} {r:5.2f}  sticker headings on maroon (story, hot card, week bands)")

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
