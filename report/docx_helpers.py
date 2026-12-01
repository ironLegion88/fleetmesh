"""python-docx helpers: styles, inline markup, captions with SEQ fields, tables, TOC field."""
import re
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

BODY, HEAD = "Cambria", "Calibri"
BLUE = RGBColor(0x2F, 0x5D, 0x8A)
GREY = RGBColor(0x59, 0x59, 0x59)
TAGCOL = {"MEASURED": RGBColor(0x1F, 0x4E, 0x79), "SIMULATED": RGBColor(0xB4, 0x4A, 0x00),
          "IMPLEMENTED": RGBColor(0x38, 0x56, 0x23), "PROTOTYPE": RGBColor(0x54, 0x82, 0x35),
          "FUTURE": RGBColor(0x59, 0x59, 0x59)}
ALERT = RGBColor(0x9C, 0x00, 0x06)


def set_font(style_or_run, name, size=None, bold=None, italic=None, color=None):
    f = style_or_run.font
    f.name = name
    rpr = style_or_run.element.get_or_add_rPr() if hasattr(style_or_run.element, "get_or_add_rPr") else style_or_run._element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts"); rpr.append(rf)
    for a in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rf.set(qn(a), name)
    if size: f.size = Pt(size)
    if bold is not None: f.bold = bold
    if italic is not None: f.italic = italic
    if color is not None: f.color.rgb = color


def new_document():
    d = Document()
    s = d.sections[0]
    s.page_width, s.page_height = Cm(21.0), Cm(29.7)
    s.left_margin = s.right_margin = Cm(2.2); s.top_margin = Cm(2.3); s.bottom_margin = Cm(2.1)
    st = d.styles
    set_font(st["Normal"], BODY, 10.5)
    pf = st["Normal"].paragraph_format; pf.space_after = Pt(6); pf.line_spacing = 1.12
    for name, size, before, after in [("Heading 1", 15, 16, 6), ("Heading 2", 12, 11, 4), ("Heading 3", 10.5, 8, 3)]:
        set_font(st[name], HEAD, size, True, False, BLUE)
        st[name].paragraph_format.space_before = Pt(before); st[name].paragraph_format.space_after = Pt(after)
        st[name].paragraph_format.keep_with_next = True
    set_font(st["Title"], HEAD, 23, True, False, RGBColor(0x1F, 0x1F, 0x1F))
    st["Title"].paragraph_format.space_after = Pt(4)
    # remove the default blue bottom border python-docx puts on Title
    ppr = st["Title"].element.get_or_add_pPr()
    for b in ppr.findall(qn("w:pBdr")): ppr.remove(b)
    set_font(st["Caption"], HEAD, 9, True, False, GREY)
    st["Caption"].paragraph_format.space_before = Pt(4); st["Caption"].paragraph_format.space_after = Pt(8)
    for n in ("TOC 1", "TOC 2"):
        try:
            set_font(st[n], HEAD, 10)
        except KeyError:
            pass
    return d


def _run(p, text, bold=None, italic=None, color=None, size=None, font=None, mono=False):
    r = p.add_run(text)
    if mono:
        set_font(r, "Consolas", (size or 10.5) - 1.5)
    elif font:
        set_font(r, font, size)
    if bold is not None: r.bold = bold
    if italic is not None: r.italic = italic
    if color is not None: r.font.color.rgb = color
    if size and not mono and not font: r.font.size = Pt(size)
    return r


TOKEN = re.compile(r"(\*\*.+?\*\*|\*.+?\*|`.+?`|\[\[[A-Z]+\]\])")


def markup(p, text, size=None, color=None, bold=None):
    for part in TOKEN.split(text):
        if not part:
            continue
        if part.startswith("**"):
            _run(p, part[2:-2], bold=True, size=size, color=color)
        elif part.startswith("[[") :
            tag = part[2:-2]
            _run(p, tag, bold=True, color=TAGCOL.get(tag), size=(size or 10.5) - 1.5, font=HEAD)
        elif part.startswith("*"):
            _run(p, part[1:-1], italic=True, size=size, color=color, bold=bold)
        elif part.startswith("`"):
            _run(p, part[1:-1], mono=True, size=size, color=color)
        else:
            _run(p, part, size=size, color=color, bold=bold)
    return p


def para(d, text, align=None, after=None, size=None, keep=False, indent=None):
    p = d.add_paragraph()
    markup(p, text, size=size)
    if align == "j": p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    if after is not None: p.paragraph_format.space_after = Pt(after)
    if keep: p.paragraph_format.keep_with_next = True
    if indent: p.paragraph_format.left_indent = Cm(indent)
    return p


def item(d, label, text, indent=0.9):
    p = d.add_paragraph(); pf = p.paragraph_format
    pf.left_indent = Cm(indent); pf.first_line_indent = Cm(-0.6); pf.space_after = Pt(3)
    markup(p, f"{label}\t{text}")
    pf.tab_stops.add_tab_stop(Cm(indent))
    return p


def field(p, instr, cached="1", size=None, bold=None, color=None):
    def fc(t):
        r = p.add_run(); e = OxmlElement("w:fldChar"); e.set(qn("w:fldCharType"), t); r._r.append(e); return r
    fc("begin")
    r = p.add_run(); it = OxmlElement("w:instrText"); it.set(qn("xml:space"), "preserve"); it.text = f" {instr} "; r._r.append(it)
    fc("separate")
    rr = p.add_run(cached)
    if size: rr.font.size = Pt(size)
    if bold is not None: rr.bold = bold
    if color is not None: rr.font.color.rgb = color
    fc("end")


class Counters:
    fig = 0
    tab = 0


def caption(d, kind, text, keep_next=False):
    if kind == "Figure":
        Counters.fig += 1; n = Counters.fig
    else:
        Counters.tab += 1; n = Counters.tab
    p = d.add_paragraph(style="Caption")
    _run(p, f"{kind} ", bold=True, color=GREY, size=9, font=HEAD)
    field(p, f"SEQ {kind} \\* ARABIC", str(n), size=9, bold=True, color=GREY)
    markup(p, ". " + text, size=9, color=GREY)
    for r in p.runs:
        if r.font.name is None:
            set_font(r, HEAD)
    if keep_next: p.paragraph_format.keep_with_next = True
    return p


def figure(d, path, width_cm, text):
    p = d.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.keep_with_next = True; p.paragraph_format.space_after = Pt(2)
    p.add_run().add_picture(str(path), width=Cm(width_cm))
    c = caption(d, "Figure", text)
    return c


def shade(cell, hexcolor):
    tcpr = cell._tc.get_or_add_tcPr()
    sh = OxmlElement("w:shd"); sh.set(qn("w:val"), "clear"); sh.set(qn("w:color"), "auto"); sh.set(qn("w:fill"), hexcolor); tcpr.append(sh)


def cell_borders(cell, **kw):
    tcpr = cell._tc.get_or_add_tcPr()
    b = OxmlElement("w:tcBorders")
    for edge, (sz, col) in kw.items():
        e = OxmlElement(f"w:{edge}"); e.set(qn("w:val"), "single"); e.set(qn("w:sz"), str(sz)); e.set(qn("w:color"), col); b.append(e)
    tcpr.append(b)


def table(d, header, rows, widths_cm, text, align=None, font_size=8.5, bold_first_col=False, keep=None, group=None):
    caption(d, "Table", text, keep_next=True)
    t = d.add_table(rows=1, cols=len(header)); t.alignment = WD_TABLE_ALIGNMENT.CENTER; t.autofit = False
    tblpr = t._tbl.tblPr
    lay = OxmlElement("w:tblLayout"); lay.set(qn("w:type"), "fixed"); tblpr.append(lay)
    align = align or ["l"] * len(header)
    def fill(cell, txt, hdr=False, a="l"):
        cell.text = ""
        p = cell.paragraphs[0]; p.paragraph_format.space_after = Pt(1); p.paragraph_format.space_before = Pt(1); p.paragraph_format.line_spacing = 1.0
        markup(p, str(txt), size=font_size, bold=True if hdr else None)
        for r in p.runs:
            if r.font.name is None: set_font(r, HEAD, font_size)
        p.alignment = {"l": WD_ALIGN_PARAGRAPH.LEFT, "r": WD_ALIGN_PARAGRAPH.RIGHT, "c": WD_ALIGN_PARAGRAPH.CENTER}[a]
    for i, h in enumerate(header):
        c = t.rows[0].cells[i]; fill(c, h, True, align[i]); shade(c, "DCE6F1"); cell_borders(c, top=(8, "2F5D8A"), bottom=(8, "2F5D8A"))
    trpr = t.rows[0]._tr.get_or_add_trPr(); th = OxmlElement("w:tblHeader"); th.set(qn("w:val"), "true"); trpr.append(th)
    for ri, row in enumerate(rows):
        cells = t.add_row().cells
        for i, v in enumerate(row):
            fill(cells[i], v, False, align[i])
            if ri == len(rows) - 1:
                cell_borders(cells[i], bottom=(8, "2F5D8A"))
            else:
                cell_borders(cells[i], bottom=(2, "BFBFBF"))
        cant = OxmlElement("w:cantSplit"); t.rows[-1]._tr.get_or_add_trPr().append(cant)
    for row in t.rows:
        for i, w in enumerate(widths_cm):
            row.cells[i].width = Cm(w)
    if keep is None:
        keep = len(rows) <= 6
    if keep:  # keep small tables on one page
        for row in t.rows[:-1]:
            for c in row.cells:
                for p in c.paragraphs:
                    p.paragraph_format.keep_with_next = True
    if group:  # keep each group of rows together (header stays with the first group)
        for ri, row in enumerate(t.rows[1:]):
            if (ri + 1) % group != 0:
                for c in row.cells:
                    for p in c.paragraphs:
                        p.paragraph_format.keep_with_next = True
        for c in t.rows[0].cells:
            for p in c.paragraphs:
                p.paragraph_format.keep_with_next = True
    sp = d.add_paragraph(); sp.paragraph_format.space_after = Pt(4)
    return t


def callout(d, title, lines, fill="FFF2CC", edge="BF9000"):
    t = d.add_table(rows=1, cols=1); t.alignment = WD_TABLE_ALIGNMENT.CENTER
    c = t.rows[0].cells[0]; c.width = Cm(16.4); shade(c, fill)
    cell_borders(c, top=(12, edge), bottom=(12, edge), left=(12, edge), right=(12, edge))
    t.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    p = c.paragraphs[0]; p.paragraph_format.space_after = Pt(2); p.paragraph_format.keep_with_next = True
    _run(p, title, bold=True, size=10, font=HEAD, color=ALERT if fill == "FFF2CC" else GREY)
    for ln in lines:
        q = c.add_paragraph(); q.paragraph_format.space_after = Pt(2); markup(q, ln, size=9.5)
    d.add_paragraph().paragraph_format.space_after = Pt(2)


def header_footer(d, header_text, footer_left):
    s = d.sections[0]
    hp = s.header.paragraphs[0]; hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r = _run(hp, header_text, color=GREY, size=8, font=HEAD)
    ppr = hp._p.get_or_add_pPr(); bd = OxmlElement("w:pBdr"); b = OxmlElement("w:bottom")
    b.set(qn("w:val"), "single"); b.set(qn("w:sz"), "4"); b.set(qn("w:color"), "BFBFBF"); b.set(qn("w:space"), "1"); bd.append(b); ppr.append(bd)
    fp = s.footer.paragraphs[0]; fp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _run(fp, footer_left + "   ", color=GREY, size=8, font=HEAD)
    field(fp, "PAGE", "1", size=8, bold=True, color=BLUE)


def toc(d):
    p = d.add_paragraph()
    field(p, 'TOC \\o "1-2" \\h \\z \\u', "Right-click and choose Update Field to build the table of contents.")


def page_break(d):
    d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
