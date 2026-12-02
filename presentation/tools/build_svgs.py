"""Generate hand-drawn style SVG stickers into assets/stickers/svg/. Run: python build_svgs.py <assets_dir>"""
import sys, os
out = os.path.join(sys.argv[1], "stickers", "svg"); os.makedirs(out, exist_ok=True)
M, INK, CREAM, PAPER = "#662121", "#13110E", "#FBE4C8", "#F2DAAE"


import re
def _dedupe(body):
    def fix(m):
        t = m.group(0)
        if t.count('stroke-width=') > 1:
            t = t.replace('stroke-width="4"', '', 1) if 'stroke-width="4"' in t else t
        return t
    return re.sub(r"<[^>]*>", fix, body)


def save(name, body, vb="0 0 100 100"):
    body = _dedupe(body)
    open(f"{out}/{name}.svg", "w", encoding="utf-8").write(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}">{body}</svg>')


S = f'fill="none" stroke="{M}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"'
# --- doodles (maroon ink line art; use on paper)
save("star", f'<path d="M50 6l12 30 33 2-26 21 9 32-28-18-28 18 9-32L5 38l33-2z" {S}/>')
save("star-solid", f'<path d="M50 6l12 30 33 2-26 21 9 32-28-18-28 18 9-32L5 38l33-2z" fill="{M}" stroke="{CREAM}" stroke-width="5" stroke-linejoin="round"/>')
save("sparkle", f'<path d="M50 8C54 36 64 46 92 50 64 54 54 64 50 92 46 64 36 54 8 50 36 46 46 36 50 8z" {S}/>')
save("arrow-curl", f'<path d="M8 78C20 30 60 18 84 40M84 40l-6-22M84 40l-22 2" {S}/>')
save("arrow-straight", f'<path d="M6 54C30 46 56 58 90 48M90 48L72 32M90 48L70 66" {S}/>')
save("arrow-loop", f'<path d="M8 80C30 90 52 70 44 52 38 38 22 50 34 62 46 74 80 60 90 24M90 24l-18 6M90 24l-4 20" {S}/>')
save("plane", f'<path d="M6 46L94 10 70 90 48 64 34 78 36 58z" fill="{CREAM}" stroke="{M}" stroke-width="4" stroke-linejoin="round"/><path d="M94 10L36 58M48 64L94 10" {S}/>')
save("lightning", f'<path d="M58 4L18 56h26L36 96l46-58H56z" fill="{M}" stroke="{CREAM}" stroke-width="5" stroke-linejoin="round"/>')
save("wifi", f'<path d="M10 40C32 20 68 20 90 40M24 54C38 42 62 42 76 54M38 68C45 62 55 62 62 68" {S}/><circle cx="50" cy="82" r="5" fill="{M}"/>')
save("chip", f'<rect x="26" y="26" width="48" height="48" rx="4" {S}/><rect x="40" y="40" width="20" height="20" {S}/><path d="M36 26V10M50 26V10M64 26V10M36 74v16M50 74v16M64 74v16M26 36H10M26 50H10M26 64H10M74 36h16M74 50h16M74 64h16" {S}/>')
save("circuit", f'<path d="M6 20H38L52 34H94M6 50H30L44 64H70L82 52H94M6 80H50L60 90H94" {S}/><circle cx="38" cy="20" r="5" fill="{PAPER}" stroke="{M}" stroke-width="4"/><circle cx="94" cy="34" r="4" fill="{M}"/><circle cx="94" cy="50" r="4" fill="{M}"/><circle cx="70" cy="64" r="5" fill="{PAPER}" stroke="{M}" stroke-width="4"/><circle cx="94" cy="90" r="4" fill="{M}"/>')
save("paperclip", f'<path d="M34 70V28C34 10 62 10 62 28V76C62 94 28 94 28 72V34" {S}/>', "0 0 90 100")
save("scribble", f'<path d="M6 60C20 20 30 90 42 40 52 10 60 90 72 38 80 14 90 60 94 46" {S} stroke-width="5"/>')
save("underline", f'<path d="M4 20C30 10 60 26 96 12M10 30C40 24 70 34 92 24" {S} stroke-width="5"/>', "0 0 100 40")
save("squiggle", f'<path d="M4 20c8-14 14 14 22 0s14 14 22 0 14 14 22 0 14 14 22 0" {S} stroke-width="5"/>', "0 0 100 40")
save("circle-scribble", f'<path d="M50 8C16 6 4 40 14 66 26 94 80 96 92 60 100 30 70 8 38 14 20 18 14 28 16 30" {S} stroke-width="4"/>')
save("heart", f'<path d="M50 90C10 60 4 34 24 20c14-8 22 0 26 10 4-10 12-18 26-10 20 14 14 40-26 70z" fill="{M}" stroke="{CREAM}" stroke-width="4"/>')
save("question", f'<path d="M30 30C30 6 70 6 70 30 70 48 50 50 50 66M50 82v6" {S} stroke-width="7"/>')
save("exclaim", f'<path d="M30 10L38 64M30 82v6M62 14L68 66M64 84v6" {S} stroke-width="8"/>')
save("bubble", f'<path d="M14 12H86Q94 12 94 20V58Q94 66 86 66H50L30 88V66H14Q6 66 6 58V20Q6 12 14 12z" fill="{CREAM}" stroke="{INK}" stroke-width="4" stroke-linejoin="round"/>')
save("bubble-round", f'<ellipse cx="50" cy="40" rx="44" ry="32" fill="{CREAM}" stroke="{INK}" stroke-width="4"/><path d="M30 64L18 92 52 70" fill="{CREAM}" stroke="{INK}" stroke-width="4" stroke-linejoin="round"/><path d="M28 62L50 71" stroke="{CREAM}" stroke-width="6"/>')
save("server", f'<rect x="14" y="14" width="72" height="22" {S}/><rect x="14" y="40" width="72" height="22" {S}/><rect x="14" y="66" width="72" height="22" {S}/><circle cx="26" cy="25" r="3" fill="{M}"/><circle cx="26" cy="51" r="3" fill="{M}"/><circle cx="26" cy="77" r="3" fill="{M}"/><path d="M44 25h34M44 51h34M44 77h34" {S} stroke-width="3"/>')
save("truck", f'<path d="M8 66V32h46v34M54 44h22l14 14v8H54" {S}/><circle cx="28" cy="70" r="9" fill="{CREAM}" stroke="{M}" stroke-width="4"/><circle cx="74" cy="70" r="9" fill="{CREAM}" stroke="{M}" stroke-width="4"/>')

# --- halftone cats (SVG): cream border + hard black shadow + dot shading
HEAD = "M28 74L26 14 70 46Q100 38 130 46L174 14 172 74Q192 108 168 146Q142 192 100 192 58 192 32 146 8 108 28 74z"


def cat(name, extra=""):
    body = f'''<defs><pattern id="d" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(30)"><circle cx="3.5" cy="3.5" r="2.4" fill="{INK}"/></pattern>
<linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".95"/><stop offset=".55" stop-color="#fff" stop-opacity=".45"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
<mask id="m"><rect width="200" height="210" fill="url(#g)"/></mask></defs>
<path d="{HEAD}" transform="translate(8 8)" fill="{INK}" stroke="{INK}" stroke-width="12" stroke-linejoin="round"/>
<path d="{HEAD}" fill="{CREAM}" stroke="{CREAM}" stroke-width="12" stroke-linejoin="round"/>
<path d="{HEAD}" fill="#d9ccb6"/><path d="{HEAD}" fill="url(#d)" mask="url(#m)"/>
<g fill="#fff" stroke="{INK}" stroke-width="3"><ellipse cx="68" cy="100" rx="17" ry="14"/><ellipse cx="132" cy="100" rx="17" ry="14"/></g>
<g fill="{INK}"><ellipse cx="70" cy="101" rx="7" ry="10"/><ellipse cx="130" cy="101" rx="7" ry="10"/><path d="M92 130h16l-8 10z"/></g>
<path d="M100 140v8M100 148Q90 158 82 150M100 148Q110 158 118 150" fill="none" stroke="{INK}" stroke-width="3" stroke-linecap="round"/>
<path d="M56 140L14 132M56 148L16 156M144 140l42-8M144 148l40 8" stroke="{INK}" stroke-width="2.5" stroke-linecap="round"/>{extra}'''
    save(name, body, "-10 -10 224 224")


cat("cat-headset", f'<path d="M26 74C16 -6 184 -6 174 74" fill="none" stroke="{INK}" stroke-width="9" stroke-linecap="round"/><rect x="12" y="68" width="22" height="42" rx="9" fill="{M}" stroke="{INK}" stroke-width="4"/><rect x="166" y="68" width="22" height="42" rx="9" fill="{M}" stroke="{INK}" stroke-width="4"/><path d="M24 108C26 150 56 164 78 160" fill="none" stroke="{INK}" stroke-width="5" stroke-linecap="round"/><circle cx="82" cy="160" r="8" fill="{M}" stroke="{INK}" stroke-width="3"/>')
cat("cat-chip", f'<g transform="translate(100 62)"><path d="M-8-18v-8M0-18v-8M8-18v-8M-8 18v8M0 18v8M8 18v8M-18-8h-8M-18 0h-8M-18 8h-8M18-8h8M18 0h8M18 8h8" stroke="{INK}" stroke-width="3"/><rect x="-18" y="-18" width="36" height="36" rx="3" fill="{M}" stroke="{INK}" stroke-width="3"/><rect x="-8" y="-8" width="16" height="16" fill="none" stroke="{CREAM}" stroke-width="3"/></g>')
cat("cat-stopwatch", f'<g transform="translate(150 150)"><rect x="-6" y="-48" width="12" height="9" fill="{INK}"/><circle r="36" fill="{CREAM}" stroke="{INK}" stroke-width="6"/><circle r="28" fill="#fff" stroke="{M}" stroke-width="3"/><path d="M0 0V-20M0 0L14 8" stroke="{M}" stroke-width="4" stroke-linecap="round"/><path d="M-24-24l-6-6M24-24l6-6" stroke="{INK}" stroke-width="5" stroke-linecap="round"/></g><ellipse cx="116" cy="180" rx="18" ry="12" fill="{CREAM}" stroke="{INK}" stroke-width="4"/>')
cat("cat-laptop", f'<path d="M30 152H170L186 196H14z" fill="#b8b0a2" stroke="{INK}" stroke-width="5" stroke-linejoin="round"/><rect x="40" y="140" width="120" height="14" fill="{INK}"/><rect x="62" y="156" width="76" height="24" rx="6" fill="{CREAM}" stroke="{INK}" stroke-width="3"/><path d="M80 168h8M96 168h8M112 168h8" stroke="{INK}" stroke-width="3" stroke-linecap="round"/><ellipse cx="62" cy="150" rx="16" ry="10" fill="{CREAM}" stroke="{INK}" stroke-width="4"/><ellipse cx="138" cy="150" rx="16" ry="10" fill="{CREAM}" stroke="{INK}" stroke-width="4"/>')
print(len(os.listdir(out)), "svgs")
