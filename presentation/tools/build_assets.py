"""Build paper tiles + cutout stickers from the Canva reference PDF.
Run: python build_assets.py <reference.pdf> <out_assets_dir>  (needs pymupdf pillow numpy)"""
import sys, io, json
import numpy as np, pymupdf
from PIL import Image, ImageDraw, ImageFilter
pdf, out = sys.argv[1], sys.argv[2]
d = pymupdf.open(pdf)

def img(xref, smask=0):
    pix = pymupdf.Pixmap(d, xref)
    if pix.alpha: pix = pymupdf.Pixmap(pix, 0)
    if pix.colorspace.n > 3: pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    if smask: pix = pymupdf.Pixmap(pix, pymupdf.Pixmap(d, smask))
    return Image.open(io.BytesIO(pix.tobytes("png")))

# ---- paper: reference crumple overlay (grey, alpha .35) -> luminance map, boosted, made seamless
L = np.array(img(241).convert("L")).astype(float)[:1600, :1600]
L = L[::1, ::1]
import cv2
def seamless(a):
    h, w = a.shape[:2]
    a = a.astype(np.float32) - cv2.GaussianBlur(a.astype(np.float32), (0, 0), 90)  # high-pass: small edge mismatch
    def ss(t): return t * t * (3 - 2 * t)
    wx = ss(1 - np.abs(np.linspace(-1, 1, w)))[None, :]; wy = ss(1 - np.abs(np.linspace(-1, 1, h)))[:, None]
    a = a * wx + np.roll(a, w // 2, 1) * (1 - wx)   # seamless in x for every row
    a = a * wy + np.roll(a, h // 2, 0) * (1 - wy)   # then in y
    return a
s = seamless(L)
s = (s - s.mean()) / s.std()
def make(name, base, k, size=1024):
    b = np.array(base, float)
    sh = np.clip(1 + k * s * 0.07, 0.74, 1.07)[..., None]   # +-8.5% per sigma * k
    # directional highlight: lift positive slopes warm, deepen creases
    arr = np.clip(b * sh, 0, 255).astype(np.uint8)
    im = Image.fromarray(arr).resize((size, size), Image.LANCZOS)
    im.save(f"{out}/paper/{name}.jpg", quality=80, optimize=True, progressive=True)
make("paper-kraft", (244, 221, 178), 1.3)
make("paper-dark", (216, 188, 142), 1.3)
make("paper-light", (251, 238, 212), 1.15)

# ---- torn edge (alpha strip, cream) and tape (translucent)
rng = np.random.default_rng(4)
W, H = 1200, 90
xs = np.arange(W); edge = 40 + np.cumsum(rng.normal(0, 2.2, W)); edge = edge - np.convolve(edge, np.ones(120)/120, 'same') * 0 
edge = 38 + 14*np.sin(xs/57.0) + 6*np.sin(xs/13.0) + rng.normal(0, 2.2, W)
m = np.zeros((H, W), np.uint8)
for x in xs: m[int(np.clip(edge[x], 0, H-1)):, x] = 255
fib = np.zeros((H, W, 4), np.uint8); fib[..., :3] = (252, 240, 220); fib[..., 3] = m
t = Image.fromarray(fib)
# white fibrous rim: lighter band along edge
rim = Image.fromarray(m).filter(ImageFilter.GaussianBlur(3)); rim = np.array(rim).astype(int)
t2 = np.array(t); band = (m > 0) & (rim < 250)
t2[band, :3] = (255, 252, 244)
Image.fromarray(t2).save(f"{out}/paper/torn-edge.webp", quality=88)
Wt, Ht = 360, 100
tp = Image.new("RGBA", (Wt, Ht), (0, 0, 0, 0)); dr = ImageDraw.Draw(tp)
pts = [(0, 10)] + [(i*6, 6 + (3 if (i//2) % 2 else 0)) for i in range(1, 8)]
poly = [(10, 8), (350, 4)] ; 
zig_top = [(x, 8 + (4 if (x//12) % 2 else 0)) for x in range(8, 352, 12)]
zig_bot = [(x, 92 - (4 if (x//12) % 2 else 0)) for x in range(352, 8, -12)]
dr.polygon([(0, 8)] + zig_top + [(352, 8)] + zig_bot, fill=(226, 206, 160, 190))
a = np.array(tp).astype(float); n = rng.normal(0, 7, a.shape[:2])[..., None]
a[..., :3] = np.clip(a[..., :3] + n, 0, 255)
Image.fromarray(a.astype(np.uint8)).save(f"{out}/paper/tape.webp", quality=90)

# ---- cutouts (already die-cut with cream border + black shadow + alpha in the PDF)
SRC = [
 ("cat-1", 247, 1, 1, "peeking tabby, ears up, cream border, hard black shadow"),
 ("cat-2", 57, 3, 3, "tabby face, narrow eyes"),
 ("cat-3", 64, 4, 4, "cat with cat-eye sunglasses"),
 ("cat-4", 71, 5, 5, "cat face strip (paper-strip crop)"),
 ("cat-5", 78, 6, 6, "cat face in torn trapezoid"),
 ("cat-6", 88, 7, 7, "sitting cat, whiskers"),
 ("cat-7", 97, 8, 8, "cat with round glasses (large)"),
 ("cat-8", 124, 10, 10, "cat with glasses, whiskers, side-on"),
 ("sticker-camera", 111, 9, 9, "vintage camera cutout, torn white border"),
 ("sticker-scribbles", 92, 7, 7, "three torn black scribble patches"),
]
man = []
sm = {x[0]: x[1] for p in d for x in p.get_images(full=True)}
for name, xref, pg, _, desc in SRC:
    im = img(xref, sm[xref]).convert("RGBA")
    bb = im.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    im = im.crop(bb)
    im.thumbnail((720, 720), Image.LANCZOS)
    f = f"stickers/{name}.webp"
    im.save(f"{out}/{f}", quality=84, method=6)
    man.append({"name": name, "file": f, "source": f"Red Bold Scrapbook Team Project Presentation.pdf page {pg}, embedded image xref {xref} (+soft mask), extracted by tools/build_assets.py", "size": list(im.size), "note": desc})
json.dump({"extracted": man}, open(f"{out}/stickers/MANIFEST.extracted.json", "w"), indent=1)
print("done")
