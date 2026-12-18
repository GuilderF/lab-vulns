"""Geração do parecer A4 em memória, sem arquivos temporários ou conteúdo externo."""
from __future__ import annotations

from html import escape
from io import BytesIO
from pathlib import Path
from threading import Lock
import unicodedata

import reportlab
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .domain import ROLES
from .reporting import LABELS, SUPPORT, reference

LOCK = Lock()
INK, GREEN, GRAY = "#153B35", "#086C5E", "#49625C"
PAPER, LIGHT, BORDER = "#F2F7F5", "#E1F3EC", "#CCDCD6"
AMBER, RED = "#8A510C", "#A43131"
HEADING = "VulnLabBold"
NORMAL = "VulnLabText"


def register():
    if NORMAL not in pdfmetrics.getRegisteredFontNames():
        fonts = Path(reportlab.__file__).parent / "fonts"
        for key, name in ((NORMAL, "Vera.ttf"), (HEADING, "VeraBd.ttf")):
            pdfmetrics.registerFont(TTFont(key, str(fonts / name)))


def plain(value, font=NORMAL):
    text = unicodedata.normalize("NFC", str(value)).replace("\t", "    ")
    supported = pdfmetrics.getFont(font).face.charWidths
    # Os formatos digitais preservam a grafia original, inclusive alfabetos sem glifo.
    return "".join(c if c == "\n" or ord(c) in supported else f"[U+{ord(c):04X}]" for c in text)


def para(value, size=10, color=INK, *, bold=False, space=6, before=0, keep=False, **kw):
    font = HEADING if bold else NORMAL
    style = ParagraphStyle("vl", fontName=font, fontSize=size, textColor=colors.HexColor(color),
                           leading=size*1.42, spaceAfter=space, spaceBefore=before,
                           keepWithNext=keep, splitLongWords=True, **kw)
    return Paragraph(escape(plain(value, font)).replace("\n", "<br/>"), style)


def render(data):
    # As fontes TrueType do ReportLab têm estado global por documento.
    with LOCK:
        register()
        return build(data)


def build(data):
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=39, rightMargin=39, topMargin=73,
                            bottomMargin=60, title=f"VulnLab - Revisão {data['id']}", author="VulnLab")
    width, height = A4
    def chrome(c, _doc):
        c.saveState()
        c.setFillColor(colors.HexColor(GREEN))
        c.roundRect(45, height-52, 25, 25, 7, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont(HEADING, 14)
        c.drawCentredString(57.5, height-44, "V")
        c.setFillColor(colors.HexColor(INK))
        c.setFont(HEADING, 12)
        c.drawString(79, height-44, "VulnLab")
        c.setFillColor(colors.HexColor(AMBER if data["demo"] else GREEN))
        c.setFont(HEADING, 8)
        c.drawRightString(width-45, height-43,
                          "DEMONSTRAÇÃO  /  DADOS FICTÍCIOS" if data["demo"] else "REVISÃO DOCUMENTAL")
        c.setStrokeColor(colors.HexColor(BORDER))
        for y in (height-65, 43):
            c.line(45, y, width-45, y)
        c.setFillColor(colors.HexColor(GRAY))
        c.setFont(NORMAL, 8)
        c.drawString(45, 27, f"Revisão #{data['id']}    /    {data['created']}")
        c.drawRightString(width-45, 27, f"Página {c.getPageNumber()}")
        c.restoreState()

    def section(value):
        return para(value, 13, bold=True, before=10, space=7, keep=True)

    statements = data["statements"]
    docs = data["documents"]
    conflicts = sum(item["state"] == "conflict" for item in statements)
    items = [(len(docs), "Documentos"), (len(statements), "Afirmações"), (conflicts, "Divergências")]
    cells = [[para(str(n), 18, RED if n and name == "Divergências" else GREEN, bold=True, space=1),
              para(name, 9, GRAY, space=0)] for n, name in items]
    totals = Table([cells], colWidths=[(width-90)/3]*3, style=TableStyle([
        ("BACKGROUND", (0,0), (-1,-1), colors.HexColor(PAPER)),
        ("LEFTPADDING", (0,0), (-1,-1), 13), ("TOPPADDING", (0,0), (-1,-1), 8),
        ("BOTTOMPADDING", (0,0), (-1,-1), 10),
        ("INNERGRID", (0,0), (-1,-1), 1, colors.white)]))
    story = [para(f"Revisão #{data['id']}", 23, bold=True, space=1),
             para(f"{data['project']}  /  {data['mode']}  /  Perfil v{data['profile_version']}  /  {data['prompt_version']}",
                  9, GRAY, space=13), totals, Spacer(1, 11),
             para(data["decision"], 11, AMBER if data["demo"] else GREEN, bold=True, space=2),
             para("Apoio confirmado pelo responsável." if data["confirmed"] else
                  "Sem confirmação humana de apoio.", 9, GRAY), section("Objetivo"),
             para(data["objective"]), para(data["notice"], 9, GRAY),
             section("Evidências e pareceres")]
    for item in statements:
        color = {"gap": AMBER, "conflict": RED}.get(item["state"], GREEN)
        story.extend([para(item["id"]+"   /   "+LABELS[item["state"]], 9, color, bold=True, before=8,
                           keep=True, space=3), para(item["claim"], 11, bold=True, keep=True)])
        combined = {}
        for row in item["opinions"]:
            identity = tuple(row[k] for k in ("classification", "support", "doc", "start", "end", "quote"))
            combined.setdefault(identity, (row, []))[1].append(ROLES[row["role"]])
        for row, roles in combined.values():
            label = f"{', '.join(roles)}  /  {row['classification']}  /  {reference(row)}"
            story.append(para(label, 9, GREEN, bold=True, before=4, space=5, keep=bool(row["quote"])))
            if row["quote"]:
                story.append(para(row["quote"], 9.5, backColor=colors.HexColor(PAPER),
                                  borderPadding=5, leftIndent=6, rightIndent=6, before=3, space=7))
                story.append(para(SUPPORT[row["support"]], 8, GRAY, space=5))
    story.append(section("Documentos de origem"))
    for d in docs:
        story.extend([para(f"{d['id']}   /   {d['state']}   /   {d['lines']} linhas", 9, bold=True,
                           keep=True, space=2, before=4), para("SHA-256  "+d["hash"], 8, GRAY)])
    doc.build(story, onFirstPage=chrome, onLaterPages=chrome)
    return buf.getvalue()
