# -*- coding: utf-8 -*-
"""
documents_salaries_pdf.py
=========================
Génération PDF et impression selon les formulaires officiels tunisiens :
  1. Certificat de Retenue d'Impôt sur le Revenu (IRPP — Traitements et Salaires)
     — Formulaire officiel DGI (Art. 55 du Code de l'IRPP et de l'IS)
     + Lot multi-pages pour tous les salariés d'un exercice.
  2. Demande d'Immatriculation d'un Travailleur Salarié — Formulaire officiel CNSS N45
     (version Française « DEMANDE D'IMMATRICULATION D'UN TRAVAILLEUR SALARIE »
      et version Arabe « مطلب تسجيل عامل أجير »).
  3. Déclaration de Recrutement de Nouveaux Employés — Formulaire officiel CNSS AT 18
     (A4 Paysage — Loi n° 94-28 du 21 février 1994, délai 48h, jusqu'à 5 employés).
  4. Attestation des Salaires Déclarés — Formulaire officiel CNSS P 02
     (« شهادة في الأجور المصرح بها » — tableau trimestriel auto-rempli depuis la paie).

Fournit également le dialogue PySide6 `DocumentsSalariesDialogQt`.
"""
from __future__ import annotations

import logging
import os
import re
import tempfile
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as _rl_canvas
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from constants import MOIS_NOMS
from paie_pdf_qt import _NumberedCanvas, afficher_apercu_pdf, montant_en_lettres

logger = logging.getLogger(__name__)

# Support arabe (reshaping + bidi)
try:
    import arabic_reshaper  # type: ignore[import-untyped]
    from bidi.algorithm import get_display  # type: ignore[import-untyped]
    _ARABIC_OK = True
except Exception:
    _ARABIC_OK = False

_ARABIC_FONT_REG: Optional[str] = None
_ARABIC_FONT_BOLD: Optional[str] = None


def _ensure_arabic_fonts() -> Tuple[str, str]:
    """Enregistre une police TrueType supportant l'arabe (Arial/Tahoma Windows) pour ReportLab."""
    global _ARABIC_FONT_REG, _ARABIC_FONT_BOLD
    if _ARABIC_FONT_REG is not None and _ARABIC_FONT_BOLD is not None:
        return _ARABIC_FONT_REG, _ARABIC_FONT_BOLD

    reg_candidates = [
        ("ArialAR", r"C:\Windows\Fonts\arial.ttf"),
        ("TahomaAR", r"C:\Windows\Fonts\tahoma.ttf"),
        ("DejaVuAR", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]
    bold_candidates = [
        ("ArialAR-Bold", r"C:\Windows\Fonts\arialbd.ttf"),
        ("TahomaAR-Bold", r"C:\Windows\Fonts\tahomabd.ttf"),
        ("DejaVuAR-Bold", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ]
    for name, path in reg_candidates:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                _ARABIC_FONT_REG = name
                break
            except Exception:
                pass
    for name, path in bold_candidates:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                _ARABIC_FONT_BOLD = name
                break
            except Exception:
                pass
    if _ARABIC_FONT_REG is None:
        _ARABIC_FONT_REG = "Helvetica"
    if _ARABIC_FONT_BOLD is None:
        _ARABIC_FONT_BOLD = _ARABIC_FONT_REG
    return _ARABIC_FONT_REG, _ARABIC_FONT_BOLD


def _ar(text: Any) -> str:
    """Met en forme le texte arabe pour ReportLab (reshaping + bidi)."""
    s = str(text or "")
    if not s:
        return ""
    if _ARABIC_OK and any("\u0600" <= ch <= "\u06FF" for ch in s):
        try:
            # Protéger les numéros avec tiret (ex. 686393-21, 12152454-06) contre l'inversion BiDi
            s_prot = re.sub(r"(\d)-(\d)", "\\1\u200e-\u200e\\2", s)
            return str(get_display(arabic_reshaper.reshape(s_prot))).replace("\u200e", "")
        except Exception:
            return s
    return s


# =============================================================================
#  HELPERS FORMATAGE & DESSIN OFFICIEL CNSS
# =============================================================================

def _fmt_dt(val: Any) -> str:
    try:
        return f"{float(val or 0.0):,.3f}".replace(",", " ")
    except (TypeError, ValueError):
        return "0.000"


def _fmt_date(val: Any, default: str = "") -> str:
    if val is None:
        return default
    if isinstance(val, (date, datetime)):
        return val.strftime("%d/%m/%Y")
    s = str(val).strip()
    if not s:
        return default
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return f"{s[8:10]}/{s[5:7]}/{s[0:4]}"
    return s


def _safe(val: Any, default: str = "") -> str:
    s = str(val or "").strip()
    return s if s else default


def _esc(val: Any) -> str:
    s = str(val or "")
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _split_mf_tunisie(mf_raw: Any) -> Tuple[str, str, str, str, str]:
    raw = re.sub(r"\s+", "", str(mf_raw or "").upper())
    parts = [p for p in re.split(r"[/\-]", raw) if p]
    mat, cle, tva, cat, etab = "", "", "", "", ""
    if parts:
        p0 = parts[0]
        m = re.match(r"^(\d{6,8})([A-Z])?$", p0)
        if m:
            mat = m.group(1)
            cle = m.group(2) or ""
        else:
            mat = p0
        if not cle and len(parts) > 1 and len(parts[1]) == 1 and parts[1].isalpha():
            cle = parts[1]
            rest = parts[2:]
        else:
            rest = parts[1:]
        if len(rest) >= 1:
            tva = rest[0][:2]
        if len(rest) >= 2:
            cat = rest[1][:2]
        if len(rest) >= 3:
            etab = rest[2][:4]
    return mat, cle, tva, cat, etab


def _split_cnss_affiliation(cnss_raw: Any, main_len: int = 6) -> Tuple[str, str]:
    """Découpe un N° d'affiliation CNSS (8 chiffres = 6 + clé 2 chiffres, ex: '686393-21') en (corps, clé)."""
    digits = re.sub(r"\D+", "", str(cnss_raw or ""))
    if not digits:
        return "", ""
    if len(digits) <= 2:
        return digits, ""
    return digits[:-2][-main_len:], digits[-2:]


def _fmt_cnss_aff(cnss_raw: Any) -> str:
    """Met en forme un N° d'affiliation CNSS employeur au format `686393-21` (6 chiffres + tiret + 2 chiffres)."""
    digits = re.sub(r"\D+", "", str(cnss_raw or ""))
    if not digits:
        return ""
    if len(digits) <= 6:
        return digits
    if len(digits) <= 8:
        return f"{digits[:6]}-{digits[6:]}"
    return f"{digits[:-2]}-{digits[-2:]}"


def _split_nom_prenom(full_name: str) -> Tuple[str, str]:
    s = re.sub(r"\s+", " ", (full_name or "").strip())
    if not s:
        return "", ""
    parts = s.split(" ")
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], " ".join(parts[1:])


def _draw_comb(
    c: _rl_canvas.Canvas,
    x: float,
    y: float,
    n_boxes: int,
    value: str = "",
    box_w: float = 4.6 * mm,
    box_h: float = 4.5 * mm,
    tick_ratio: float = 0.65,
    font_size: float = 8.5,
) -> float:
    """Dessine un peigne de cases ouvert en haut (style officiel CNSS |_|_|_|) et retourne x_fin."""
    c.saveState()
    c.setStrokeColor(colors.black)
    c.setLineWidth(0.7)
    total_w = n_boxes * box_w
    # Base horizontale + bord gauche + bord droit pleine hauteur
    c.line(x, y, x + total_w, y)
    c.line(x, y, x, y + box_h)
    c.line(x + total_w, y, x + total_w, y + box_h)
    # Séparateurs internes
    for i in range(1, n_boxes):
        xi = x + i * box_w
        c.line(xi, y, xi, y + box_h * tick_ratio)
    # Chiffres centrés
    val_clean = (value or "").strip()
    if val_clean:
        c.setFont("Helvetica-Bold", font_size)
        c.setFillColor(colors.HexColor("#0F172A"))
        chars = val_clean[-n_boxes:]
        offset = n_boxes - len(chars) if val_clean.isdigit() else 0
        for idx, ch in enumerate(chars):
            cx = x + (offset + idx + 0.5) * box_w
            c.drawCentredString(cx, y + 1.1 * mm, ch)
    c.restoreState()
    return x + total_w


def _draw_checkbox(c: _rl_canvas.Canvas, x: float, y: float, checked: bool, size: float = 3.8 * mm) -> None:
    c.saveState()
    c.setStrokeColor(colors.black)
    c.setLineWidth(0.8)
    c.rect(x, y, size, size, stroke=1, fill=0)
    if checked:
        c.setLineWidth(1.2)
        c.line(x + 0.6 * mm, y + 0.6 * mm, x + size - 0.6 * mm, y + size - 0.6 * mm)
        c.line(x + 0.6 * mm, y + size - 0.6 * mm, x + size - 0.6 * mm, y + 0.6 * mm)
    c.restoreState()


def _draw_dotted_field(
    c: _rl_canvas.Canvas,
    x_label: float,
    y: float,
    label: str,
    value: str,
    x_end: float,
    label_font: str = "Helvetica",
    val_font: str = "Helvetica-Bold",
    font_size: float = 8.4,
    label_bold: bool = False,
) -> None:
    """Dessine 'Label : ......valeur......' avec pointillés officiels jusqu'à x_end."""
    c.saveState()
    lf = "Helvetica-Bold" if label_bold else label_font
    c.setFont(lf, font_size)
    c.setFillColor(colors.black)
    c.drawString(x_label, y, label)
    lw = pdfmetrics.stringWidth(label, lf, font_size)
    x_line = x_label + lw + 1.5 * mm
    if x_end > x_line:
        c.setStrokeColor(colors.HexColor("#64748B"))
        c.setLineWidth(0.45)
        c.setDash(1, 1.5)
        c.line(x_line, y - 0.8 * mm, x_end, y - 0.8 * mm)
        c.setDash()
        if value:
            c.setFont(val_font, font_size)
            c.setFillColor(colors.HexColor("#0F172A"))
            c.drawString(x_line + 1.2 * mm, y + 0.2 * mm, value)
    c.restoreState()


def _draw_cnss_bilingual_header(c: _rl_canvas.Canvas, page_w: float, page_h: float, margin_x: float = 12 * mm) -> float:
    """Dessine l'en-tête bilingue officiel CNSS (vert CNSS + arabe/français) et retourne le y sous l'en-tête."""
    ar_reg, ar_bold = _ensure_arabic_fonts()
    cnss_green = colors.HexColor("#1E8449")
    y_top = page_h - 10 * mm

    c.saveState()
    # Gauche (Français)
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 7.2)
    c.drawString(margin_x, y_top, "République Tunisienne")
    c.setFont("Helvetica", 7.2)
    c.drawString(margin_x, y_top - 3.3 * mm, "Ministère des Affaires Sociales")
    c.setFillColor(cnss_green)
    c.setFont("Helvetica-Bold", 11.0)
    c.drawString(margin_x, y_top - 8.2 * mm, "Caisse Nationale")
    c.drawString(margin_x, y_top - 12.0 * mm, "de Sécurité Sociale")

    # Centre : sigle officiel CNSS (templates/logo_cnss.png)
    cx = page_w / 2.0
    cy = y_top - 6.5 * mm
    import sys as _sys
    from pathlib import Path as _Path
    _base_dir = _Path(_sys.executable).parent if getattr(_sys, "frozen", False) else _Path(__file__).parent
    _logo_path = _base_dir / "templates" / "logo_cnss.png"
    if _logo_path.exists():
        logo_w = 28 * mm
        logo_h = logo_w * (51.0 / 111.0)
        c.drawImage(
            str(_logo_path),
            cx - logo_w / 2.0,
            y_top - 12.8 * mm,
            width=logo_w,
            height=logo_h,
            mask="auto",
            preserveAspectRatio=True,
        )
    else:
        c.setStrokeColor(cnss_green)
        c.setFillColor(cnss_green)
        c.setLineWidth(1.5)
        c.circle(cx, cy + 3.2 * mm, 1.8 * mm, stroke=0, fill=1)
        c.line(cx, cy + 1.2 * mm, cx, cy - 4.5 * mm)
        c.setFont("Helvetica-Bold", 6.5)
        c.drawCentredString(cx, cy - 7.0 * mm, "C.N.S.S.")

    # Droite (Arabe)
    rx = page_w - margin_x
    c.setFillColor(colors.black)
    c.setFont(ar_bold, 8.2)
    c.drawRightString(rx, y_top, _ar("الجمهورية التونسية"))
    c.setFont(ar_reg, 8.0)
    c.drawRightString(rx, y_top - 3.6 * mm, _ar("وزارة الشؤون الاجتماعية"))
    c.setFillColor(cnss_green)
    c.setFont(ar_bold, 12.0)
    c.drawRightString(rx, y_top - 10.2 * mm, _ar("الصندوق الوطني للضمان الاجتماعي"))

    # Ligne de séparation verte
    y_sep = y_top - 14.5 * mm
    c.setStrokeColor(cnss_green)
    c.setLineWidth(0.9)
    c.line(margin_x, y_sep, page_w - margin_x, y_sep)
    c.restoreState()
    return y_sep - 2.5 * mm


def _draw_cnss_footer(c: _rl_canvas.Canvas, page_w: float, margin_x: float = 12 * mm) -> None:
    """Dessine le pied de page officiel CNSS (Siège social : 49, Avenue Taïeb M'HIRI - 1002 Tunis Belvédère)."""
    ar_reg, _ = _ensure_arabic_fonts()
    c.saveState()
    c.setStrokeColor(colors.HexColor("#1E8449"))
    c.setLineWidth(0.7)
    c.line(margin_x, 14.5 * mm, page_w - margin_x, 14.5 * mm)
    c.setFillColor(colors.HexColor("#1E293B"))
    c.setFont(ar_reg, 7.2)
    c.drawCentredString(
        page_w / 2.0, 10.8 * mm,
        _ar("المقر الاجتماعي : 49 شارع الطيب المهيري - 1002 تونس البلفدير - الهاتف : 744 796 71 (216) - تيليكس : 14063"),
    )
    c.setFont("Helvetica", 7.0)
    c.drawCentredString(
        page_w / 2.0, 7.2 * mm,
        "Siège social : 49, Avenue Taïeb M'HIRI - 1002 Tunis Belvédère - Tél. : (216) 71 796 744-LG. - Télex : 14063",
    )
    c.drawCentredString(page_w / 2.0, 4.2 * mm, "Adresse E-mail : cnss.dg@cnss.nat.tn")
    c.restoreState()


def _draw_vertical_form_code(c: _rl_canvas.Canvas, code: str, x: float = 5.5 * mm, y: float = 28 * mm) -> None:
    """Dessine la référence officielle verticale dans la marge gauche (ex: AT 18, N45, P 02)."""
    c.saveState()
    c.translate(x, y)
    c.rotate(90)
    c.setFont("Helvetica-Bold", 8.5)
    c.setFillColor(colors.black)
    c.drawString(0, 0, code)
    c.restoreState()


def _make_canvas_maker(footer_txt: str) -> Any:
    def _factory(*args: Any, **kwargs: Any) -> _NumberedCanvas:
        return _NumberedCanvas(*args, footer_left=footer_txt, **kwargs)
    return _factory


def _build_official_styles() -> Dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "rep_header": ParagraphStyle(
            "rep_header", parent=base["Normal"],
            fontName="Helvetica-Bold", fontSize=8.0, leading=10.0,
            alignment=TA_LEFT, textColor=colors.HexColor("#0F172A"),
        ),
        "form_title": ParagraphStyle(
            "form_title", parent=base["Normal"],
            fontName="Helvetica-Bold", fontSize=12.0, leading=14.5,
            alignment=TA_CENTER, textColor=colors.HexColor("#0F172A"),
        ),
        "form_subtitle": ParagraphStyle(
            "form_subtitle", parent=base["Normal"],
            fontName="Helvetica-Bold", fontSize=8.5, leading=10.8,
            alignment=TA_CENTER, textColor=colors.HexColor("#334155"),
        ),
        "section_hdr": ParagraphStyle(
            "section_hdr", parent=base["Normal"],
            fontName="Helvetica-Bold", fontSize=8.5, leading=10.4,
            alignment=TA_LEFT, textColor=colors.white,
        ),
        "label": ParagraphStyle(
            "label", parent=base["Normal"],
            fontName="Helvetica-Bold", fontSize=7.8, leading=9.8,
            alignment=TA_LEFT, textColor=colors.HexColor("#1E293B"),
        ),
        "val": ParagraphStyle(
            "val", parent=base["Normal"],
            fontName="Helvetica", fontSize=8.2, leading=10.2,
            alignment=TA_LEFT, textColor=colors.HexColor("#0F172A"),
        ),
        "val_b": ParagraphStyle(
            "val_b", parent=base["Normal"],
            fontName="Helvetica-Bold", fontSize=8.3, leading=10.2,
            alignment=TA_LEFT, textColor=colors.HexColor("#0F172A"),
        ),
        "val_cb": ParagraphStyle(
            "val_cb", parent=base["Normal"],
            fontName="Helvetica-Bold", fontSize=8.2, leading=10.0,
            alignment=TA_CENTER, textColor=colors.HexColor("#0F172A"),
        ),
        "val_r": ParagraphStyle(
            "val_r", parent=base["Normal"],
            fontName="Helvetica", fontSize=8.2, leading=10.0,
            alignment=TA_RIGHT, textColor=colors.HexColor("#0F172A"),
        ),
        "val_rb": ParagraphStyle(
            "val_rb", parent=base["Normal"],
            fontName="Helvetica-Bold", fontSize=8.5, leading=10.4,
            alignment=TA_RIGHT, textColor=colors.HexColor("#0F172A"),
        ),
        "small_j": ParagraphStyle(
            "small_j", parent=base["Normal"],
            fontName="Helvetica", fontSize=7.4, leading=9.6,
            alignment=TA_JUSTIFY, textColor=colors.HexColor("#1E293B"),
        ),
        "tiny_r": ParagraphStyle(
            "tiny_r", parent=base["Normal"],
            fontName="Helvetica", fontSize=6.9, leading=8.5,
            alignment=TA_RIGHT, textColor=colors.HexColor("#0F172A"),
        ),
        "tiny_c": ParagraphStyle(
            "tiny_c", parent=base["Normal"],
            fontName="Helvetica-Bold", fontSize=6.9, leading=8.5,
            alignment=TA_CENTER, textColor=colors.HexColor("#0F172A"),
        ),
    }


def _section_banner(title: str, width: float, bg_hex: str, st: Dict[str, ParagraphStyle]) -> Table:
    t = Table([[Paragraph(_esc(title), st["section_hdr"])]], colWidths=[width])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bg_hex)),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor(bg_hex)),
    ]))
    return t


# =============================================================================
#  1. CERTIFICAT DE RETENUE D'IMPÔT SUR LE REVENU (IRPP — SALAIRES)
#     Formulaire officiel DGI Tunisie (Art. 55 Code IRPP/IS)
# =============================================================================

def _build_certificat_irpp_story(
    data: Dict[str, Any],
    st: Dict[str, ParagraphStyle],
    avail_w: float,
) -> List[Any]:
    story: List[Any] = []
    accent = "#1E3A8A"
    border_c = colors.HexColor("#334155")
    grid_c = colors.HexColor("#94A3B8")
    tint_bg = colors.HexColor("#F1F5F9")

    annee = int(data.get("annee") or date.today().year)
    num_cert = _safe(data.get("num_certificat"), f"IRPP-{annee}-001")

    hdr_tbl = Table(
        [[
            Paragraph(
                "RÉPUBLIQUE TUNISIENNE<br/>MINISTÈRE DES FINANCES<br/>"
                "DIRECTION GÉNÉRALE DES IMPÔTS",
                st["rep_header"],
            ),
            Paragraph(
                f"<b>EXERCICE : {annee}</b><br/>"
                f"Période : Du 01/01/{annee} au 31/12/{annee}<br/>"
                f"Certificat N° : <b>{_esc(num_cert)}</b>",
                ParagraphStyle("hdr_r", parent=st["val_r"], fontSize=8.0, leading=10.5),
            ),
        ]],
        colWidths=[avail_w * 0.56, avail_w * 0.44],
    )
    hdr_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(hdr_tbl)

    title_box = Table(
        [
            [Paragraph("CERTIFICAT DE RETENUE D'IMPÔT SUR LE REVENU", st["form_title"])],
            [Paragraph(
                "TRAITEMENTS, SALAIRES, PENSIONS ET RENTES VIAGÈRES<br/>"
                "(Article 55 du Code de l'Impôt sur le Revenu des Personnes Physiques et de l'Impôt sur les Sociétés)",
                st["form_subtitle"],
            )],
        ],
        colWidths=[avail_w],
    )
    title_box.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 1.2, colors.HexColor(accent)),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EFF6FF")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(title_box)
    story.append(Spacer(1, 4 * mm))

    # CADRE A : EMPLOYEUR
    story.append(_section_banner("A — PERSONNE OU ORGANISME PAYEUR (EMPLOYEUR)", avail_w, accent, st))
    mat, cle, tva, cat, etab = _split_mf_tunisie(data.get("employeur_mf", ""))
    mf_grid = Table(
        [
            [
                Paragraph("Matricule Fiscal", st["tiny_c"]),
                Paragraph("Clé", st["tiny_c"]),
                Paragraph("Code TVA", st["tiny_c"]),
                Paragraph("Cat.", st["tiny_c"]),
                Paragraph("N° Étab.", st["tiny_c"]),
                Paragraph("N° Affiliation CNSS", st["tiny_c"]),
            ],
            [
                Paragraph(_esc(mat or "—"), st["val_cb"]),
                Paragraph(_esc(cle or "—"), st["val_cb"]),
                Paragraph(_esc(tva or "—"), st["val_cb"]),
                Paragraph(_esc(cat or "—"), st["val_cb"]),
                Paragraph(_esc(etab or "000"), st["val_cb"]),
                Paragraph(_esc(_fmt_cnss_aff(data.get("employeur_cnss")) or "—"), st["val_cb"]),
            ],
        ],
        colWidths=[
            avail_w * 0.24, avail_w * 0.08, avail_w * 0.11,
            avail_w * 0.09, avail_w * 0.12, avail_w * 0.36,
        ],
    )
    mf_grid.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, grid_c),
        ("BOX", (0, 0), (-1, -1), 0.7, border_c),
        ("BACKGROUND", (0, 0), (-1, 0), tint_bg),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    story.append(mf_grid)

    emp_info = Table(
        [
            [Paragraph("<b>Raison sociale / Nom &amp; Prénom :</b>", st["label"]), Paragraph(_esc(_safe(data.get("employeur_nom"), "—")), st["val_b"])],
            [Paragraph("<b>Activité :</b>", st["label"]), Paragraph(_esc(_safe(data.get("employeur_activite"), "—")), st["val"])],
            [Paragraph("<b>Adresse complète :</b>", st["label"]), Paragraph(_esc(_safe(data.get("employeur_adresse"), "—")), st["val"])],
        ],
        colWidths=[avail_w * 0.32, avail_w * 0.68],
    )
    emp_info.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, grid_c),
        ("BOX", (0, 0), (-1, -1), 0.7, border_c),
        ("BACKGROUND", (0, 0), (0, -1), tint_bg),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(emp_info)
    story.append(Spacer(1, 3.5 * mm))

    # CADRE B : BÉNÉFICIAIRE
    story.append(_section_banner("B — BÉNÉFICIAIRE (SALARIÉ)", avail_w, accent, st))
    chef_txt = "Oui (Chef de famille)" if data.get("chef_famille") else "Non"
    nb_enf = int(data.get("nb_enfants") or 0)
    nb_etu = int(data.get("nb_enfants_etudiants") or 0)
    nb_hand = int(data.get("nb_enfants_handicapes") or 0)
    nb_par = int(data.get("parents_charge") or 0)
    sit_fam = f"Chef de famille : {chef_txt}  |  Enfants à charge : {nb_enf}"
    if nb_etu:
        sit_fam += f" (dont {nb_etu} étudiant(s))"
    if nb_hand:
        sit_fam += f" (dont {nb_hand} handicapé(s))"
    if nb_par:
        sit_fam += f"  |  Parents à charge : {nb_par}"

    ben_tbl = Table(
        [
            [
                Paragraph("<b>Nom et Prénom :</b>", st["label"]), Paragraph(_esc(_safe(data.get("salarie_nom"), "—")), st["val_b"]),
                Paragraph("<b>N° C.I.N. / Passeport :</b>", st["label"]), Paragraph(_esc(_safe(data.get("salarie_cin"), "—")), st["val_b"]),
            ],
            [
                Paragraph("<b>N° Immatriculation CNSS :</b>", st["label"]), Paragraph(_esc(_safe(data.get("salarie_cnss"), "—")), st["val"]),
                Paragraph("<b>Date de naissance :</b>", st["label"]), Paragraph(_esc(_fmt_date(data.get("salarie_date_naissance"), "—")), st["val"]),
            ],
            [
                Paragraph("<b>Emploi / Qualification :</b>", st["label"]), Paragraph(_esc(_safe(data.get("salarie_poste"), "—")), st["val"]),
                Paragraph("<b>Date d'entrée :</b>", st["label"]), Paragraph(_esc(_fmt_date(data.get("salarie_date_entree"), "—")), st["val"]),
            ],
            [Paragraph("<b>Adresse :</b>", st["label"]), Paragraph(_esc(_safe(data.get("salarie_adresse"), "—")), st["val"]), "", ""],
            [Paragraph("<b>Situation familiale :</b>", st["label"]), Paragraph(_esc(sit_fam), st["val"]), "", ""],
        ],
        colWidths=[avail_w * 0.23, avail_w * 0.32, avail_w * 0.22, avail_w * 0.23],
    )
    ben_tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, grid_c),
        ("BOX", (0, 0), (-1, -1), 0.7, border_c),
        ("BACKGROUND", (0, 0), (0, -1), tint_bg),
        ("BACKGROUND", (2, 0), (2, 2), tint_bg),
        ("SPAN", (1, 3), (3, 3)),
        ("SPAN", (1, 4), (3, 4)),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(ben_tbl)
    story.append(Spacer(1, 3.5 * mm))

    # CADRE C : RÉMUNÉRATIONS ET RETENUES
    story.append(_section_banner("C — RÉMUNÉRATIONS PAYÉES ET RETENUES EFFECTUÉES (EN DINARS TUNISIENS)", avail_w, accent, st))
    brut = float(data.get("salaire_brut") or 0.0)
    cnss = float(data.get("retenue_cnss") or 0.0)
    avantages = float(data.get("avantages_nature") or 0.0)
    imposable = float(data.get("salaire_imposable") or max(0.0, brut - cnss + avantages))
    rs_irpp = float(data.get("rs_irpp") or 0.0)
    css = float(data.get("css_salarie") or 0.0)
    total_retenues = round(rs_irpp + css, 3)
    net_servi = float(data.get("net_a_payer") or max(0.0, brut - cnss - rs_irpp - css))
    nb_mois = int(data.get("nb_mois") or 0)

    rem_rows = [
        [Paragraph("<b>Désignation des rubriques</b>", st["label"]), Paragraph("<b>Montant (DT)</b>", ParagraphStyle("mr", parent=st["label"], alignment=TA_RIGHT))],
        [Paragraph(f"Revenu brut annuel global (traitements, salaires, primes et indemnités — Exercice {annee})", st["val"]), Paragraph(_fmt_dt(brut), st["val_r"])],
        [Paragraph("Cotisations sociales obligatoires retenues à la source (CNSS — part salariale)", st["val"]), Paragraph(_fmt_dt(cnss), st["val_r"])],
    ]
    if avantages > 0:
        rem_rows.append([Paragraph("Avantages en nature évalués", st["val"]), Paragraph(_fmt_dt(avantages), st["val_r"])])
    rem_rows.extend([
        [Paragraph("<b>Revenu net imposable (soumis à la retenue à la source)</b>", st["val_b"]), Paragraph(_fmt_dt(imposable), st["val_rb"])],
        [Paragraph("<b>Retenue à la source — Impôt sur le Revenu (IRPP)</b>", st["val_b"]), Paragraph(_fmt_dt(rs_irpp), st["val_rb"])],
        [Paragraph("Contribution Sociale de Solidarité (CSS)", st["val"]), Paragraph(_fmt_dt(css), st["val_r"])],
        [Paragraph("<b>TOTAL DES RETENUES FISCALES OPÉRÉES (IRPP + CSS)</b>", st["val_b"]), Paragraph(_fmt_dt(total_retenues), st["val_rb"])],
        [Paragraph("<b>Montant net servi au bénéficiaire</b>", st["val_b"]), Paragraph(_fmt_dt(net_servi), st["val_rb"])],
    ])
    rem_tbl = Table(rem_rows, colWidths=[avail_w * 0.74, avail_w * 0.26])
    idx_tot = len(rem_rows) - 2
    idx_net = len(rem_rows) - 1
    rem_tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, grid_c),
        ("BOX", (0, 0), (-1, -1), 0.8, border_c),
        ("BACKGROUND", (0, 0), (-1, 0), tint_bg),
        ("BACKGROUND", (0, idx_tot), (-1, idx_tot), colors.HexColor("#DBEAFE")),
        ("BACKGROUND", (0, idx_net), (-1, idx_net), colors.HexColor("#ECFDF5")),
        ("TOPPADDING", (0, 0), (-1, -1), 3.2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(rem_tbl)

    lettres = montant_en_lettres(total_retenues)
    story.append(Spacer(1, 2.5 * mm))
    story.append(Paragraph(
        f"<b>Arrêté le présent certificat à la somme totale de retenues fiscales (IRPP + CSS) de :</b> "
        f"<i>{_esc(lettres)}</i> ({_fmt_dt(total_retenues)} DT).",
        st["small_j"],
    ))

    mensuel: List[Dict[str, Any]] = data.get("detail_mensuel") or []
    if data.get("inclure_ventilation", False) and mensuel:
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("<b>Détail récapitulatif par période de paie :</b>", st["label"]))
        story.append(Spacer(1, 1 * mm))
        m_rows = [[
            Paragraph("Période", st["tiny_c"]), Paragraph("Brut (DT)", st["tiny_c"]),
            Paragraph("CNSS (DT)", st["tiny_c"]), Paragraph("Imposable (DT)", st["tiny_c"]),
            Paragraph("IRPP (DT)", st["tiny_c"]), Paragraph("CSS (DT)", st["tiny_c"]),
            Paragraph("Net payé (DT)", st["tiny_c"]),
        ]]
        for m in mensuel:
            m_lbl = _safe(m.get("periode"), f"{int(m.get('mois', 0)):02d}/{annee}")
            m_rows.append([
                Paragraph(_esc(m_lbl), ParagraphStyle("ml", parent=st["tiny_c"], fontName="Helvetica", alignment=TA_LEFT)),
                Paragraph(_fmt_dt(m.get("salaire_brut")), st["tiny_r"]),
                Paragraph(_fmt_dt(m.get("retenue_cnss")), st["tiny_r"]),
                Paragraph(_fmt_dt(m.get("salaire_imposable")), st["tiny_r"]),
                Paragraph(_fmt_dt(m.get("rs_irpp")), st["tiny_r"]),
                Paragraph(_fmt_dt(m.get("css_salarie")), st["tiny_r"]),
                Paragraph(_fmt_dt(m.get("net_a_payer")), st["tiny_r"]),
            ])
        m_tbl = Table(
            m_rows,
            colWidths=[
                avail_w * 0.22, avail_w * 0.13, avail_w * 0.13,
                avail_w * 0.14, avail_w * 0.13, avail_w * 0.11, avail_w * 0.14,
            ],
        )
        m_tbl.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, grid_c),
            ("BOX", (0, 0), (-1, -1), 0.6, border_c),
            ("BACKGROUND", (0, 0), (-1, 0), tint_bg),
            ("TOPPADDING", (0, 0), (-1, -1), 1.8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1.8),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ]))
        story.append(m_tbl)

    story.append(Spacer(1, 4 * mm))
    ville = _safe(data.get("lieu_edition") or data.get("employeur_ville"), "Tunis")
    date_ed = _fmt_date(data.get("date_edition"), date.today().strftime("%d/%m/%Y"))
    cert_box = Table(
        [
            [Paragraph(
                "Je soussigné, certifie exacts les renseignements figurant sur le présent certificat "
                "et m'expose aux sanctions prévues par la loi pour toute inexactitude.",
                st["small_j"],
            )],
            [Paragraph(
                f"<b>Fait à {_esc(ville)}, le {_esc(date_ed)}</b><br/>"
                "<i>Cachet et signature de l'employeur (ou du représentant légal)</i><br/><br/><br/><br/>",
                ParagraphStyle("sig_r", parent=st["val"], alignment=TA_RIGHT),
            )],
        ],
        colWidths=[avail_w],
    )
    cert_box.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.7, border_c),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(cert_box)
    return story


def generer_certificat_retenue_irpp_pdf(pdf_path: str, data: Dict[str, Any]) -> str:
    return generer_lot_certificats_irpp_pdf(pdf_path, [data])


def generer_lot_certificats_irpp_pdf(pdf_path: str, items: Sequence[Dict[str, Any]]) -> str:
    if not items:
        raise ValueError("Aucun certificat à générer.")
    st = _build_official_styles()
    margin = 12 * mm
    doc = SimpleDocTemplate(
        pdf_path,
        pagesize=A4,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=10 * mm,
        bottomMargin=12 * mm,
        title="Certificat de Retenue d'Impôt sur le Revenu (IRPP — Salaires)",
    )
    avail_w = A4[0] - 2 * margin
    story: List[Any] = []
    for idx, item in enumerate(items):
        if idx > 0:
            story.append(PageBreak())
        story.extend(_build_certificat_irpp_story(item, st, avail_w))

    footer_txt = (
        f"Certificat de Retenue IRPP (Art. 55 Code IRPP/IS) — "
        f"{_safe(items[0].get('employeur_nom'), '')} — Édité le {datetime.now().strftime('%d/%m/%Y')}"
    )
    doc.build(story, canvasmaker=_make_canvas_maker(footer_txt))
    return pdf_path


# =============================================================================
#  2. DEMANDE D'IMMATRICULATION D'UN TRAVAILLEUR SALARIÉ — CNSS N45 (FR & AR)
# =============================================================================

CNSS_N45_REGIMES_FR = [
    ("non_agricole", "Salarié dans le secteur non agricole"),
    ("agricole", "Salarié dans le secteur agricole"),
    ("agricole_ameliore", "Salarié dans le secteur agricole (régime amélioré)"),
    ("etat", "Employé par l'Etat"),
    ("collectivites", "Employé par les Collectivités Locales"),
    ("epa", "Employé par les Etablissements Publics à Caractère Administratif"),
    ("pecheur", "Pêcheur travaillant sur un bateau dont la jauge brute ne dépasse pas 5 tonneaux"),
    ("maison", "Employé de maison"),
]

CNSS_N45_REGIMES_AR = [
    ("non_agricole", "أجير في القطاع غير الفلاحي"),
    ("agricole", "أجير في القطاع الفلاحي"),
    ("agricole_ameliore", "أجير في القطاع الفلاحي (النظام المحسن)"),
    ("etat", "مستخدم لدى الدولة"),
    ("collectivites", "مستخدم لدى الجماعات المحلية"),
    ("epa", "مستخدم لدى المؤسسات العمومية ذات الصبغة الإدارية"),
    ("pecheur", "صياد بحري عامل على مركب لا تفوق حمولته 5 أطنان حجمية"),
    ("maison", "مستخدم في الأعمال المنزلية"),
]


def _resolve_n45_regime_code(val: Any) -> str:
    s = str(val or "").strip().lower()
    if s in {k for k, _ in CNSS_N45_REGIMES_FR}:
        return s
    if "amélior" in s or "ameliore" in s or "rsaa" in s:
        return "agricole_ameliore"
    if "agricole" in s and "non" not in s:
        return "agricole"
    if "collectivit" in s:
        return "collectivites"
    if "public" in s or "epa" in s:
        return "epa"
    if "pêche" in s or "peche" in s:
        return "pecheur"
    if "maison" in s or "domest" in s:
        return "maison"
    if "etat" in s or "état" in s:
        return "etat"
    return "non_agricole"


def generer_demande_immatriculation_cnss_pdf(
    pdf_path: str,
    data: Dict[str, Any],
    langue: str = "fr",
) -> str:
    """Génère le formulaire officiel CNSS N45 (FR : Demande d'immatriculation | AR : مطلب تسجيل عامل أجير)."""
    if str(langue or data.get("langue") or "fr").lower().startswith("ar"):
        return _generer_n45_ar(pdf_path, data)
    return _generer_n45_fr(pdf_path, data)


def _generer_n45_fr(pdf_path: str, data: Dict[str, Any]) -> str:
    page_w, page_h = A4
    margin_x = 12 * mm
    c = _rl_canvas.Canvas(pdf_path, pagesize=A4)
    c.setTitle("Demande d'Immatriculation d'un Travailleur Salarié — CNSS N45")

    y = _draw_cnss_bilingual_header(c, page_w, page_h, margin_x)
    _draw_vertical_form_code(c, "N45", x=5.5 * mm, y=28 * mm)

    # Titre officiel
    c.setFont("Helvetica-Bold", 12.2)
    c.setFillColor(colors.black)
    c.drawCentredString(page_w / 2.0, y - 3.5 * mm, "DEMANDE D'IMMATRICULATION")
    c.drawCentredString(page_w / 2.0, y - 8.5 * mm, "D'UN TRAVAILLEUR SALARIE")
    y -= 13 * mm

    # 8 cases à cocher officielles (2 colonnes x 4 lignes)
    reg_code = _resolve_n45_regime_code(data.get("regime_cnss"))
    col_l_x = margin_x + 4 * mm
    col_r_x = page_w / 2.0 + 3 * mm
    for idx in range(4):
        code_l, lbl_l = CNSS_N45_REGIMES_FR[idx]
        code_r, lbl_r = CNSS_N45_REGIMES_FR[idx + 4]
        _draw_checkbox(c, col_l_x, y - 0.8 * mm, checked=(reg_code == code_l))
        c.setFont("Helvetica-Bold", 7.6)
        c.drawString(col_l_x + 5.2 * mm, y, lbl_l)

        _draw_checkbox(c, col_r_x, y - 0.8 * mm, checked=(reg_code == code_r))
        # Découper si libellé long sur 2 lignes
        if len(lbl_r) > 46:
            split_i = lbl_r.rfind(" ", 0, 46)
            c.drawString(col_r_x + 5.2 * mm, y + 0.8 * mm, lbl_r[:split_i])
            c.drawString(col_r_x + 5.2 * mm, y - 2.3 * mm, lbl_r[split_i + 1:])
        else:
            c.drawString(col_r_x + 5.2 * mm, y, lbl_r)
        y -= 6.5 * mm

    y -= 1.5 * mm

    # ── CADRE L'EMPLOYEUR + CADRE LE TRAVAILLEUR (grand cadre extérieur) ─────
    box_x = margin_x
    box_w = page_w - 2 * margin_x
    outer_top = y
    outer_bottom = 44 * mm
    c.setStrokeColor(colors.black)
    c.setLineWidth(0.9)
    c.rect(box_x, outer_bottom, box_w, outer_top - outer_bottom, stroke=1, fill=0)

    # Sous-cadre titre "L'employeur"
    c.setLineWidth(0.8)
    c.rect(box_x, outer_top - 6.8 * mm, 28 * mm, 6.8 * mm, stroke=1, fill=0)
    c.setFont("Helvetica-Bold", 9.0)
    c.drawCentredString(box_x + 14 * mm, outer_top - 4.7 * mm, "L'employeur")

    # Numéro d'affiliation (6+2 cases), Date d'effet, N° tél Portable
    aff_main, aff_key = _split_cnss_affiliation(data.get("employeur_cnss"), main_len=6)
    c.setFont("Helvetica-Bold", 8.0)
    c.drawString(box_x + 30 * mm, outer_top - 4.6 * mm, "Numéro d'affiliation")
    x_next = _draw_comb(c, box_x + 60 * mm, outer_top - 5.6 * mm, 6, aff_main, box_w=4.3 * mm, box_h=4.3 * mm)
    x_next = _draw_comb(c, x_next + 1.2 * mm, outer_top - 5.6 * mm, 2, aff_key, box_w=4.3 * mm, box_h=4.3 * mm)
    _draw_dotted_field(
        c, x_next + 2.5 * mm, outer_top - 4.6 * mm,
        "Date d'effet :", _fmt_date(data.get("date_entree"), ""),
        box_x + box_w - 42 * mm, font_size=7.6, label_bold=True,
    )
    _draw_dotted_field(
        c, box_x + box_w - 41 * mm, outer_top - 4.6 * mm,
        "N° tél Portable :", _safe(data.get("employeur_tel"), ""),
        box_x + box_w - 2 * mm, font_size=7.6, label_bold=True,
    )

    ye = outer_top - 12 * mm
    _draw_dotted_field(c, box_x + 3 * mm, ye, "Nom ou Raison Sociale :", _safe(data.get("employeur_nom")), box_x + box_w - 3 * mm)
    ye -= 5.2 * mm
    _draw_dotted_field(c, box_x + 3 * mm, ye, "Adresse postale :", _safe(data.get("employeur_adresse")), box_x + box_w - 3 * mm)
    ye -= 5.2 * mm
    _draw_dotted_field(c, box_x + 3 * mm, ye, "Adresse e-mail :", _safe(data.get("employeur_email")), box_x + box_w - 3 * mm)

    ye -= 6.5 * mm
    nom = _safe(data.get("nom"))
    prenom = _safe(data.get("prenom"))
    if not nom and not prenom:
        nom, prenom = _split_nom_prenom(_safe(data.get("salarie_nom")))
    full_sal = f"{nom} {prenom}".strip()

    _draw_dotted_field(c, box_x + 3 * mm, ye, "Je soussigné", _safe(data.get("representant_legal")), box_x + box_w - 3 * mm)
    ye -= 5.0 * mm
    _draw_dotted_field(c, box_x + 3 * mm, ye, "certifie en ma qualité de", _safe(data.get("qualite_representant"), "Gérant / Employeur"), box_x + box_w - 3 * mm)
    ye -= 5.0 * mm
    _draw_dotted_field(c, box_x + 3 * mm, ye, "que M (me)", full_sal, box_x + box_w - 3 * mm)
    ye -= 5.0 * mm
    _draw_dotted_field(c, box_x + 3 * mm, ye, "est employé(e) à notre service en qualité de", _safe(data.get("poste")), box_x + box_w - 3 * mm)
    ye -= 5.0 * mm
    _draw_dotted_field(c, box_x + 3 * mm, ye, "depuis le (indiquer le jour, le mois et l'année)", _fmt_date(data.get("date_entree")), box_x + box_w - 3 * mm)

    ye -= 5.5 * mm
    c.setFont("Helvetica-Bold", 7.8)
    c.drawString(box_x + 3 * mm, ye, "Je demande son immatriculation")
    c.setFont("Helvetica", 7.8)
    c.drawString(box_x + 51 * mm, ye, "aux régimes de sécurité sociale et m'engage à informer la Caisse Nationale de tout changement")
    ye -= 3.8 * mm
    c.drawString(box_x + 3 * mm, ye, "de sa situation professionnelle.")

    ville = _safe(data.get("lieu_edition") or data.get("employeur_ville"), "Tunis")
    date_ed = _fmt_date(data.get("date_edition"), date.today().strftime("%d/%m/%Y"))
    ye -= 5.8 * mm
    _draw_dotted_field(c, box_x + 95 * mm, ye, "Fait à", ville, box_x + 137 * mm, font_size=8.0)
    _draw_dotted_field(c, box_x + 139 * mm, ye, "le", date_ed, box_x + box_w - 4 * mm, font_size=8.0)
    ye -= 4.5 * mm
    c.setFont("Helvetica-Bold", 8.2)
    c.drawCentredString(box_x + 135 * mm, ye, "Cachet et signature")

    # ── CADRE LE TRAVAILLEUR ─────────────────────────────────────────────────
    trav_top = ye - 10 * mm
    trav_x = box_x + 3 * mm
    trav_w = box_w - 6 * mm
    trav_bottom = outer_bottom + 2.5 * mm
    c.setStrokeColor(colors.black)
    c.setLineWidth(0.8)
    c.rect(trav_x, trav_bottom, trav_w, trav_top - trav_bottom, stroke=1, fill=0)

    c.rect(trav_x, trav_top - 6.8 * mm, 34 * mm, 6.8 * mm, stroke=1, fill=0)
    c.setFont("Helvetica-Bold", 9.0)
    c.drawCentredString(trav_x + 17 * mm, trav_top - 4.7 * mm, "Le travailleur")

    c.setFont("Helvetica-Bold", 8.2)
    c.drawString(trav_x + 40 * mm, trav_top - 4.7 * mm, "N° Téléphone portable :")
    tel_digits = re.sub(r"\D+", "", _safe(data.get("telephone")))
    _draw_comb(c, trav_x + trav_w - 42 * mm, trav_top - 5.6 * mm, 8, tel_digits, box_w=4.8 * mm, box_h=4.6 * mm)

    yt = trav_top - 11.8 * mm
    mid_x = trav_x + trav_w * 0.49
    right_x = trav_x + trav_w - 2.5 * mm

    _draw_dotted_field(c, trav_x + 2.5 * mm, yt, "Nom de famille :", nom, mid_x - 2 * mm)
    _draw_dotted_field(c, mid_x + 1 * mm, yt, "Prénom :", prenom, right_x)
    yt -= 5.0 * mm
    _draw_dotted_field(c, trav_x + 2.5 * mm, yt, "Prénom du père :", _safe(data.get("nom_pere")), mid_x - 2 * mm)
    _draw_dotted_field(c, mid_x + 1 * mm, yt, "Prénom du grand-père :", _safe(data.get("prenom_grand_pere")), right_x)
    yt -= 5.0 * mm
    _draw_dotted_field(c, trav_x + 2.5 * mm, yt, "Nom de la mère :", _safe(data.get("nom_mere")), mid_x - 2 * mm)
    _draw_dotted_field(c, mid_x + 1 * mm, yt, "Prénom de la mère :", _safe(data.get("prenom_mere")), right_x)
    yt -= 5.0 * mm
    _draw_dotted_field(c, trav_x + 2.5 * mm, yt, "Sexe :", _safe(data.get("sexe"), "Masculin"), mid_x - 2 * mm)
    _draw_dotted_field(c, mid_x + 1 * mm, yt, "Nationalité :", _safe(data.get("nationalite"), "Tunisienne"), right_x)
    yt -= 5.0 * mm
    _draw_dotted_field(c, trav_x + 2.5 * mm, yt, "Date de naissance :", _fmt_date(data.get("date_naissance")), mid_x - 2 * mm)
    _draw_dotted_field(c, mid_x + 1 * mm, yt, "Lieu :", _safe(data.get("lieu_naissance")), right_x)
    yt -= 5.0 * mm
    _draw_dotted_field(c, trav_x + 2.5 * mm, yt, "Etat civil (célibataire, marié, divorcé ou veuf) :", _safe(data.get("etat_civil"), "Célibataire"), right_x)
    yt -= 5.0 * mm
    _draw_dotted_field(c, trav_x + 2.5 * mm, yt, "Pièce d'identité N° :", _safe(data.get("cin")), trav_x + 74 * mm, label_bold=True)
    _draw_dotted_field(c, trav_x + 75 * mm, yt, "type :", _safe(data.get("type_piece"), "C.I.N."), trav_x + 118 * mm, label_bold=True)
    _draw_dotted_field(c, trav_x + 119 * mm, yt, "délivrée le :", _safe(data.get("cin_delivrance")), right_x, label_bold=True)
    yt -= 5.0 * mm
    _draw_dotted_field(c, trav_x + 2.5 * mm, yt, "Acte de naissance : Gouvernorat :", _safe(data.get("acte_gouvernorat")), trav_x + 102 * mm, label_bold=True)
    _draw_dotted_field(c, trav_x + 103 * mm, yt, "Municipalité :", _safe(data.get("acte_municipalite")), right_x)
    yt -= 5.0 * mm
    _draw_dotted_field(c, trav_x + 8 * mm, yt, "Arrondissement :", _safe(data.get("acte_arrondissement")), trav_x + 72 * mm)
    _draw_dotted_field(c, trav_x + 74 * mm, yt, "Année :", _safe(data.get("acte_annee")), trav_x + 110 * mm)
    _draw_dotted_field(c, trav_x + 112 * mm, yt, "Numéro acte de naissance :", _safe(data.get("acte_numero")), right_x)
    yt -= 5.0 * mm
    _draw_dotted_field(c, trav_x + 2.5 * mm, yt, "Adresse du domicile :", _safe(data.get("adresse")), trav_x + 116 * mm, label_bold=True)
    _draw_dotted_field(c, trav_x + 118 * mm, yt, "Localité :", _safe(data.get("localite")), right_x)
    yt -= 5.2 * mm
    _draw_dotted_field(c, trav_x + 2.5 * mm, yt, "Appt n°", _safe(data.get("appt_num")), trav_x + 32 * mm)
    _draw_dotted_field(c, trav_x + 34 * mm, yt, "Imm n°", _safe(data.get("imm_num")), trav_x + 64 * mm)
    _draw_dotted_field(c, trav_x + 66 * mm, yt, "Cité :", _safe(data.get("cite")), trav_x + 126 * mm)
    c.setFont("Helvetica", 8.0)
    c.drawString(trav_x + 128 * mm, yt, "Code Postal")
    cp_digits = re.sub(r"\D+", "", _safe(data.get("code_postal")))
    _draw_comb(c, trav_x + trav_w - 22 * mm, yt - 1.0 * mm, 4, cp_digits, box_w=4.8 * mm, box_h=4.2 * mm)
    yt -= 5.2 * mm
    _draw_dotted_field(c, trav_x + 2.5 * mm, yt, "Adresse e-mail :", _safe(data.get("email")), right_x, label_bold=True)

    yt -= 5.8 * mm
    c.setFont("Helvetica-Bold", 7.6)
    c.drawString(trav_x + 2.5 * mm, yt, "Déclare sur l'honneur")
    c.setFont("Helvetica", 7.6)
    c.drawString(trav_x + 34 * mm, yt, "que les renseignements ci-dessus sont sincères et exacts, et autorise la CNSS à accéder aux données")
    yt -= 3.8 * mm
    c.drawString(trav_x + 2.5 * mm, yt, "personnelles concernant ma personne et celles de mes ayants droit extraites du fichier de l'état civil.")

    yt -= 5.8 * mm
    _draw_dotted_field(c, trav_x + 92 * mm, yt, "Fait à", ville, trav_x + 134 * mm, font_size=8.0)
    _draw_dotted_field(c, trav_x + 136 * mm, yt, "le", date_ed, right_x, font_size=8.0)
    yt -= 4.5 * mm
    c.setFont("Helvetica-Bold", 8.2)
    c.drawCentredString(trav_x + 132 * mm, yt, "Signature")

    # ── BAS DE PAGE OFFICIEL : PIÈCES À FOURNIR | TRÈS IMPORTANT ────────────
    foot_top = 41.5 * mm
    foot_bottom = 10 * mm
    foot_h = foot_top - foot_bottom
    left_w = box_w * 0.66
    right_w = box_w - left_w - 1.5 * mm

    c.setStrokeColor(colors.black)
    c.setLineWidth(0.8)
    c.rect(box_x, foot_bottom, left_w, foot_h, stroke=1, fill=0)
    c.rect(box_x + left_w + 1.5 * mm, foot_bottom, right_w, foot_h, stroke=1, fill=0)

    # Gauche : Pièces à fournir
    yl = foot_top - 4.0 * mm
    c.setFont("Helvetica-Bold", 7.8)
    c.drawString(box_x + 2 * mm, yl, "Pièces à fournir :")
    c.setFont("Helvetica-Bold", 7.0)
    yl -= 3.6 * mm
    c.drawString(box_x + 4 * mm, yl, "Dans tous les cas :")
    c.setFont("Helvetica", 7.0)
    yl -= 3.2 * mm
    c.drawString(box_x + 2 * mm, yl, "- Copie de la Carte d'Identité Nationale du travailleur.")
    c.setFont("Helvetica-Bold", 7.0)
    yl -= 3.5 * mm
    c.drawString(box_x + 4 * mm, yl, "Pour les personnes employées par l'Etat, les collectivités locales et les")
    yl -= 3.0 * mm
    c.drawString(box_x + 2 * mm, yl, "établissements publics à caractère administratif :")
    c.setFont("Helvetica", 7.0)
    yl -= 3.1 * mm
    c.drawString(box_x + 2 * mm, yl, "- Attestation de salaire mensuel selon le modèle prévu à cet effet.")
    c.setFont("Helvetica-Bold", 7.0)
    yl -= 3.4 * mm
    c.drawString(box_x + 4 * mm, yl, "Pour les pêcheurs travaillant sur des bateaux dont la jauge brute ne dépasse pas 5 tonneaux :")
    c.setFont("Helvetica", 6.8)
    yl -= 3.0 * mm
    c.drawString(box_x + 2 * mm, yl, "- Demande manuscrite d'option pour le régime institué par la loi n°2002-32.")

    # Droite : Très Important
    rx_box = box_x + left_w + 3.5 * mm
    yr = foot_top - 4.0 * mm
    c.setFont("Helvetica-Bold", 7.8)
    c.drawString(rx_box, yr, "Très Important :")
    c.setFont("Helvetica", 6.9)
    lines_imp = [
        "Pour inscrire les membres de sa",
        "famille, le salarié doit déposer, par",
        "l'intermédiaire de son employeur ou",
        "directement auprès de l'un des bureaux",
        "régionaux ou locaux de la Caisse",
        "Nationale de Sécurité Sociale, une",
        "« demande d'inscription d'ayants droit »",
        "dûment remplie accompagnée des",
        "pièces indiquées sur l'imprimé.",
    ]
    for ln in lines_imp:
        yr -= 3.0 * mm
        c.drawString(rx_box, yr, ln)

    c.showPage()
    c.save()
    return pdf_path


def _generer_n45_ar(pdf_path: str, data: Dict[str, Any]) -> str:
    """Version arabe officielle du formulaire CNSS N45 (« مطلب تسجيل عامل أجير »)."""
    page_w, page_h = A4
    margin_x = 12 * mm
    ar_reg, ar_bold = _ensure_arabic_fonts()
    c = _rl_canvas.Canvas(pdf_path, pagesize=A4)
    c.setTitle("مطلب تسجيل عامل أجير — CNSS N45")

    y = _draw_cnss_bilingual_header(c, page_w, page_h, margin_x)
    _draw_vertical_form_code(c, "N45", x=5.5 * mm, y=28 * mm)

    c.setFont(ar_bold, 15.0)
    c.setFillColor(colors.black)
    c.drawCentredString(page_w / 2.0, y - 5.5 * mm, _ar("مطلب تسجيل عامل أجير"))
    y -= 13.5 * mm

    # 8 checkboxes (droite puis gauche en arabe)
    reg_code = _resolve_n45_regime_code(data.get("regime_cnss"))
    rx = page_w - margin_x - 6 * mm
    lx = page_w / 2.0 - 2 * mm
    for idx in range(4):
        code_r, lbl_r = CNSS_N45_REGIMES_AR[idx]
        code_l, lbl_l = CNSS_N45_REGIMES_AR[idx + 4]
        _draw_checkbox(c, rx, y - 0.8 * mm, checked=(reg_code == code_r))
        c.setFont(ar_bold, 8.2)
        c.drawRightString(rx - 2 * mm, y, _ar(lbl_r))

        _draw_checkbox(c, lx, y - 0.8 * mm, checked=(reg_code == code_l))
        c.drawRightString(lx - 2 * mm, y, _ar(lbl_l))
        y -= 6.0 * mm

    y -= 2 * mm
    box_x = margin_x
    box_w = page_w - 2 * margin_x
    outer_top = y
    outer_bottom = 44 * mm
    c.setStrokeColor(colors.black)
    c.setLineWidth(0.9)
    c.rect(box_x, outer_bottom, box_w, outer_top - outer_bottom, stroke=1, fill=0)

    # Cadre المؤجر
    c.rect(box_x + box_w - 24 * mm, outer_top - 6.8 * mm, 24 * mm, 6.8 * mm, stroke=1, fill=0)
    c.setFont(ar_bold, 9.5)
    c.drawCentredString(box_x + box_w - 12 * mm, outer_top - 4.7 * mm, _ar("المؤجر"))

    aff_main, aff_key = _split_cnss_affiliation(data.get("employeur_cnss"), main_len=6)
    c.setFont(ar_bold, 8.2)
    c.drawRightString(box_x + box_w - 26 * mm, outer_top - 4.7 * mm, _ar("رقم الانخراط :"))
    x_aff_next = _draw_comb(c, box_x + box_w - 82 * mm, outer_top - 5.6 * mm, 6, aff_main, box_w=4.3 * mm, box_h=4.3 * mm)
    _draw_comb(c, x_aff_next + 1.4 * mm, outer_top - 5.6 * mm, 2, aff_key, box_w=4.3 * mm, box_h=4.3 * mm)
    c.setFont(ar_reg, 8.0)
    c.drawRightString(box_x + box_w - 85 * mm, outer_top - 4.7 * mm, _ar(f"تاريخ الفاعلية : {_fmt_date(data.get('date_entree'))}"))
    c.drawString(box_x + 3 * mm, outer_top - 4.7 * mm, _ar(f"الهاتف الجوال : {_safe(data.get('employeur_tel'))}"))

    def _ar_line(yl: float, lbl: str, val: str, x_r: float = box_x + box_w - 3 * mm) -> None:
        c.setFont(ar_bold, 8.4)
        c.drawRightString(x_r, yl, _ar(f"{lbl} : {val}"))

    ye = outer_top - 12 * mm
    _ar_line(ye, "الاسم أو التسمية الاجتماعية", _safe(data.get("employeur_nom")))
    ye -= 5.2 * mm
    _ar_line(ye, "العنوان البريدي", _safe(data.get("employeur_adresse")))
    ye -= 5.2 * mm
    _ar_line(ye, "العنوان الإلكتروني", _safe(data.get("employeur_email")))

    nom = _safe(data.get("nom"))
    prenom = _safe(data.get("prenom"))
    if not nom and not prenom:
        nom, prenom = _split_nom_prenom(_safe(data.get("salarie_nom")))
    full_sal = f"{prenom} {nom}".strip()

    ye -= 6.5 * mm
    _ar_line(ye, "إني الممضي أسفله", _safe(data.get("representant_legal")))
    ye -= 5.0 * mm
    _ar_line(ye, "أشهد بصفتي", _safe(data.get("qualite_representant"), "المؤجر / الوكيل"))
    ye -= 5.0 * mm
    _ar_line(ye, "أن السيد(ة)", full_sal)
    ye -= 5.0 * mm
    _ar_line(ye, "يشتغل لدينا بصفة", _safe(data.get("poste")))
    ye -= 5.0 * mm
    _ar_line(ye, "منذ (اليوم والشهر والسنة)", _fmt_date(data.get("date_entree")))
    ye -= 5.5 * mm
    c.setFont(ar_bold, 8.0)
    c.drawRightString(box_x + box_w - 3 * mm, ye, _ar("وأطلب تسجيله بأنظمة الضمان الاجتماعي وألتزم بإعلام الصندوق الوطني بكل تغيير يطرأ على وضعيته المهنية."))

    ville = _safe(data.get("lieu_edition") or data.get("employeur_ville"), "تونس")
    date_ed = _fmt_date(data.get("date_edition"), date.today().strftime("%d/%m/%Y"))
    ye -= 6.0 * mm
    c.setFont(ar_reg, 8.4)
    c.drawCentredString(box_x + 55 * mm, ye, _ar(f"حرر بـ {ville}   في   {date_ed}"))
    ye -= 4.5 * mm
    c.setFont(ar_bold, 8.5)
    c.drawCentredString(box_x + 55 * mm, ye, _ar("الإمضاء والختم"))

    # Cadre العامل
    trav_top = ye - 10 * mm
    trav_x = box_x + 3 * mm
    trav_w = box_w - 6 * mm
    trav_bottom = outer_bottom + 2.5 * mm
    c.rect(trav_x, trav_bottom, trav_w, trav_top - trav_bottom, stroke=1, fill=0)
    c.rect(trav_x + trav_w - 28 * mm, trav_top - 6.8 * mm, 28 * mm, 6.8 * mm, stroke=1, fill=0)
    c.setFont(ar_bold, 9.5)
    c.drawCentredString(trav_x + trav_w - 14 * mm, trav_top - 4.7 * mm, _ar("العامل"))

    c.setFont(ar_bold, 8.2)
    c.drawRightString(trav_x + 76 * mm, trav_top - 4.7 * mm, _ar("رقم الهاتف الجوال :"))
    tel_digits = re.sub(r"\D+", "", _safe(data.get("telephone")))
    _draw_comb(c, trav_x + 12 * mm, trav_top - 5.6 * mm, 8, tel_digits, box_w=4.8 * mm, box_h=4.6 * mm)

    yt = trav_top - 12 * mm
    xr = trav_x + trav_w - 3 * mm
    xm = trav_x + trav_w * 0.48
    _ar_line(yt, "الاسم", prenom, xr); _ar_line(yt, "اللقب العائلي", nom, xm)
    yt -= 5.2 * mm
    _ar_line(yt, "اسم الأب", _safe(data.get("nom_pere")), xr); _ar_line(yt, "اسم الجد", _safe(data.get("prenom_grand_pere")), xm)
    yt -= 5.2 * mm
    _ar_line(yt, "اسم الأم", _safe(data.get("prenom_mere")), xr); _ar_line(yt, "لقبها", _safe(data.get("nom_mere")), xm)
    yt -= 5.2 * mm
    _ar_line(yt, "الجنس", _safe(data.get("sexe")), xr); _ar_line(yt, "الجنسية", _safe(data.get("nationalite"), "تونسية"), xm)
    yt -= 5.2 * mm
    _ar_line(yt, "تاريخ الولادة", _fmt_date(data.get("date_naissance")), xr); _ar_line(yt, "مكانها", _safe(data.get("lieu_naissance")), xm)
    yt -= 5.2 * mm
    _ar_line(yt, "الحالة المدنية (أعزب، متزوج، مطلق، أرمل)", _safe(data.get("etat_civil")), xr)
    yt -= 5.2 * mm
    _ar_line(yt, "رسم الولادة : الولاية / البلدية", f"{_safe(data.get('acte_gouvernorat'))} / {_safe(data.get('acte_municipalite'))}", xr)
    yt -= 5.2 * mm
    _ar_line(yt, "سنة الترسيم", _safe(data.get("acte_annee")), xr); _ar_line(yt, "عدد رسم الولادة", _safe(data.get("acte_numero")), xm)
    yt -= 5.2 * mm
    _ar_line(yt, "وثيقة التعريف رقم", _safe(data.get("cin")), xr); _ar_line(yt, "تاريخ إصدارها", _safe(data.get("cin_delivrance")), xm)
    yt -= 5.2 * mm
    _ar_line(yt, "عنوان المسكن", _safe(data.get("adresse")), xr)
    yt -= 5.2 * mm
    _ar_line(yt, "الترقيم البريدي", _safe(data.get("code_postal")), xr); _ar_line(yt, "العنوان الإلكتروني", _safe(data.get("email")), xm)

    yt -= 6.2 * mm
    c.setFont(ar_bold, 7.8)
    c.drawRightString(xr, yt, _ar("أصرح على شرفي بصدق وصحة الإرشادات المذكورة أعلاه وأرخص للصندوق الوطني للضمان الاجتماعي بالنفاذ إلى معطيات الحالة المدنية."))
    yt -= 6.0 * mm
    c.setFont(ar_reg, 8.4)
    c.drawCentredString(trav_x + 55 * mm, yt, _ar(f"حرر بـ {ville}   في   {date_ed}"))
    yt -= 4.5 * mm
    c.setFont(ar_bold, 8.5)
    c.drawCentredString(trav_x + 55 * mm, yt, _ar("الإمضاء"))

    # Bas de page arabe
    foot_top = 41.5 * mm
    foot_bottom = 10 * mm
    c.rect(box_x, foot_bottom, box_w, foot_top - foot_bottom, stroke=1, fill=0)
    c.setFont(ar_bold, 8.2)
    c.drawRightString(box_x + box_w - 3 * mm, foot_top - 5 * mm, _ar("الوثائق المطلوبة :"))
    c.setFont(ar_reg, 7.8)
    c.drawRightString(box_x + box_w - 5 * mm, foot_top - 10 * mm, _ar("- نسخة من بطاقة التعريف الوطنية للعامل."))
    c.drawRightString(box_x + box_w - 5 * mm, foot_top - 15 * mm, _ar("- شهادة في الأجر الشهري (بالنسبة للمستخدمين لدى الدولة أو الجماعات المحلية أو المؤسسات العمومية)."))
    c.drawRightString(box_x + box_w - 5 * mm, foot_top - 22 * mm, _ar("هام جدا : لترسيم أفراد العائلة، يتعين إيداع مطلب ترسيم أولي الحق مصحوبا بالوثائق المطلوبة."))

    c.showPage()
    c.save()
    return pdf_path


# =============================================================================
#  3. DÉCLARATION DE RECRUTEMENT DE NOUVEAUX EMPLOYÉS — CNSS AT 18 (A4 PAYSAGE)
#     Loi n° 94-28 du 21 février 1994 (Accidents du Travail — délai 48 heures)
# =============================================================================

def _draw_at18_page(
    c: _rl_canvas.Canvas,
    data: Dict[str, Any],
    employes_page: Sequence[Dict[str, Any]],
) -> None:
    """Dessine une page officielle CNSS AT 18 (A4 Paysage, 5 lignes numérotées 1 à 5)."""
    page_w, page_h = landscape(A4)
    margin_x = 12 * mm

    y = _draw_cnss_bilingual_header(c, page_w, page_h, margin_x)
    _draw_vertical_form_code(c, "AT 18", x=6.0 * mm, y=30 * mm)

    # Titre à gauche + encadré "Important : 48 heures" à droite
    imp_w = 88 * mm
    imp_h = 16.5 * mm
    imp_x = page_w - margin_x - imp_w
    imp_y = y - imp_h - 1 * mm

    c.setFont("Helvetica-Bold", 13.0)
    c.setFillColor(colors.black)
    c.drawCentredString((margin_x + imp_x) / 2.0, y - 5.5 * mm, "DECLARATION DE RECRUTEMENT DE NOUVEAUX EMPLOYES")
    c.setFont("Helvetica", 8.5)
    c.drawCentredString(
        (margin_x + imp_x) / 2.0, y - 10.5 * mm,
        "Loi n° 94-28 du 21 février 1994 relative à la réparation des préjudices",
    )
    c.drawCentredString(
        (margin_x + imp_x) / 2.0, y - 14.5 * mm,
        "résultant des Accidents du Travail et des Maladies Professionnelles",
    )

    c.setStrokeColor(colors.black)
    c.setLineWidth(0.9)
    c.rect(imp_x, imp_y, imp_w, imp_h, stroke=1, fill=0)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(imp_x + 3 * mm, imp_y + imp_h - 4.8 * mm, "Important :")
    c.setFont("Helvetica", 8.2)
    c.drawString(imp_x + 21 * mm, imp_y + imp_h - 4.8 * mm, "Les employeurs doivent déclarer les")
    c.drawString(imp_x + 3 * mm, imp_y + imp_h - 9.3 * mm, "travailleurs nouvellement recrutés dans un délai de")
    c.setFont("Helvetica-Bold", 8.2)
    c.drawString(imp_x + 3 * mm, imp_y + imp_h - 13.8 * mm, "48 heures à partir de la date de leur recrutement.")

    # ── CADRE EMPLOYEUR ──────────────────────────────────────────────────────
    emp_top = imp_y - 3.5 * mm
    emp_h = 21.5 * mm
    emp_y = emp_top - emp_h
    emp_x = margin_x + 12 * mm
    emp_w = page_w - 2 * margin_x - 24 * mm
    c.setLineWidth(0.8)
    c.rect(emp_x, emp_y, emp_w, emp_h, stroke=1, fill=0)

    c.rect(emp_x, emp_top - 6.8 * mm, 26 * mm, 6.8 * mm, stroke=1, fill=0)
    c.setFont("Helvetica-Bold", 10.0)
    c.drawCentredString(emp_x + 13 * mm, emp_top - 4.8 * mm, "Employeur")

    aff_main, aff_key = _split_cnss_affiliation(data.get("employeur_cnss"), main_len=6)
    c.setFont("Helvetica", 8.8)
    c.drawString(emp_x + 125 * mm, emp_top - 4.8 * mm, "Numéro d'affiliation à la CNSS")
    x_c = _draw_comb(c, emp_x + 173 * mm, emp_top - 5.8 * mm, 6, aff_main, box_w=4.8 * mm, box_h=4.6 * mm)
    _draw_comb(c, x_c + 2.0 * mm, emp_top - 5.8 * mm, 2, aff_key, box_w=4.8 * mm, box_h=4.6 * mm)

    _draw_dotted_field(
        c, emp_x + 2.5 * mm, emp_top - 12.2 * mm,
        "Nom ou Raison Sociale :", _safe(data.get("employeur_nom")), emp_x + emp_w - 3 * mm, font_size=8.6,
    )
    _draw_dotted_field(
        c, emp_x + 2.5 * mm, emp_top - 18.8 * mm,
        "Adresse :", _safe(data.get("employeur_adresse")), emp_x + 128 * mm, font_size=8.6,
    )
    c.setFont("Helvetica", 8.6)
    c.drawString(emp_x + 130 * mm, emp_top - 18.8 * mm, "Code postal")
    cp_emp = re.sub(r"\D+", "", _safe(data.get("employeur_cp")))
    x_cp = _draw_comb(c, emp_x + 149 * mm, emp_top - 19.6 * mm, 4, cp_emp, box_w=4.8 * mm, box_h=4.3 * mm)
    _draw_dotted_field(
        c, x_cp + 2.5 * mm, emp_top - 18.8 * mm,
        "Tél :", _safe(data.get("employeur_tel")), emp_x + emp_w - 3 * mm, font_size=8.6,
    )

    # ── PHRASE LÉGALE ART. 7 LOI 94-28 ───────────────────────────────────────
    y_dec = emp_y - 6.0 * mm
    _draw_dotted_field(
        c, emp_x, y_dec,
        "Je soussigné", _safe(data.get("representant_legal")), emp_x + 96 * mm, font_size=8.4,
    )
    _draw_dotted_field(
        c, emp_x + 98 * mm, y_dec,
        "en ma qualité de", _safe(data.get("qualite_representant"), "Gérant / Employeur"), emp_x + 205 * mm, font_size=8.4,
    )
    c.setFont("Helvetica", 8.4)
    c.drawString(emp_x + 206 * mm, y_dec, ", déclare à la")
    c.drawString(
        emp_x, y_dec - 4.4 * mm,
        "Caisse Nationale, conformément aux dispositions de l'article 7 de la loi n°94-28 du 21 février 1994 avoir recruté les nouveaux employés figurant sur la liste ci-dessous.",
    )

    # ── TABLEAU OFFICIEL 5 LIGNES (1..5) x 10 COLONNES ──────────────────────
    tbl_x = margin_x + 5 * mm
    tbl_top = y_dec - 7.5 * mm
    hdr_h = 16 * mm
    row_h = 11.5 * mm
    tbl_h = hdr_h + 5 * row_h

    col_ws = [
        48 * mm, 13 * mm, 21 * mm, 28 * mm, 28 * mm,
        40 * mm, 24 * mm, 26 * mm, 22 * mm, 18 * mm,
    ]
    tbl_w = sum(col_ws)

    c.setStrokeColor(colors.black)
    c.setLineWidth(0.8)
    c.rect(tbl_x, tbl_top - tbl_h, tbl_w, tbl_h, stroke=1, fill=0)

    c.setLineWidth(0.6)
    c.line(tbl_x, tbl_top - hdr_h, tbl_x + tbl_w, tbl_top - hdr_h)
    for r in range(1, 5):
        yr = tbl_top - hdr_h - r * row_h
        c.line(tbl_x, yr, tbl_x + tbl_w, yr)

    cx = tbl_x
    for idx, cw in enumerate(col_ws[:-1]):
        cx += cw
        if idx == 8:
            c.line(cx, tbl_top - tbl_h, cx, tbl_top - hdr_h / 2.0)
        else:
            c.line(cx, tbl_top - tbl_h, cx, tbl_top)

    x_sal = tbl_x + sum(col_ws[:8])
    c.line(x_sal, tbl_top - hdr_h / 2.0, tbl_x + tbl_w, tbl_top - hdr_h / 2.0)

    headers = [
        ["Identité complète (1)"],
        ["Sexe", "M", "ou F"],
        ["Date de", "naissance"],
        ["Numéro de la carte", "d'Identité Nationale"],
        ["N° Matricule CNSS", "s'il existe"],
        ["Adresse"],
        ["Date de", "recrutement"],
        ["Statut", "professionnel (2)"],
    ]
    c.setFont("Helvetica", 7.8)
    cx = tbl_x
    for idx, lines in enumerate(headers):
        cw = col_ws[idx]
        mid_y = tbl_top - hdr_h / 2.0 + (len(lines) - 1) * 1.8 * mm
        for li, ln in enumerate(lines):
            c.drawCentredString(cx + cw / 2.0, mid_y - li * 3.5 * mm, ln)
        cx += cw
    c.drawCentredString(x_sal + (col_ws[8] + col_ws[9]) / 2.0, tbl_top - 5.2 * mm, "Salaire convenu")
    c.drawCentredString(x_sal + col_ws[8] / 2.0, tbl_top - hdr_h + 2.5 * mm, "Montant")
    c.drawCentredString(x_sal + col_ws[8] + col_ws[9] / 2.0, tbl_top - hdr_h + 4.3 * mm, "Par")
    c.drawCentredString(x_sal + col_ws[8] + col_ws[9] / 2.0, tbl_top - hdr_h + 1.3 * mm, "(3)")

    from reportlab.lib.utils import simpleSplit

    def _draw_wrapped_cell(
        x_cell: float,
        y_cell_top: float,
        cell_w: float,
        cell_h: float,
        text: str,
        align: str = "left",
        font_name: str = "Helvetica-Bold",
        font_size: float = 7.8,
        pad_x: float = 1.5 * mm,
    ) -> None:
        if not text:
            return
        max_w = max(4.0, cell_w - 2 * pad_x)
        fsize = font_size
        lines = simpleSplit(text, font_name, fsize, max_w)
        if len(lines) > 2:
            fsize = 6.6
            lines = simpleSplit(text, font_name, fsize, max_w)
        lines = lines[:3]
        leading = fsize * 1.18
        total_h = len(lines) * leading
        y_start = y_cell_top - (cell_h - total_h) / 2.0 - fsize * 0.82
        c.setFont(font_name, fsize)
        for li, ln in enumerate(lines):
            yl = y_start - li * leading
            if align == "center":
                c.drawCentredString(x_cell + cell_w / 2.0, yl, ln)
            elif align == "right":
                c.drawRightString(x_cell + cell_w - pad_x, yl, ln)
            else:
                c.drawString(x_cell + pad_x, yl, ln)

    for i in range(5):
        y_row_top = tbl_top - hdr_h - i * row_h
        y_row_mid = tbl_top - hdr_h - (i + 0.62) * row_h
        c.setFont("Helvetica-Bold", 8.8)
        c.drawRightString(tbl_x - 1.5 * mm, y_row_mid, str(i + 1))

        if i < len(employes_page):
            emp = employes_page[i]
            sexe_v = _safe(emp.get("sexe"), "M").upper()
            sexe_short = "F" if sexe_v.startswith("F") else "M"
            mt_v = _fmt_dt(emp.get("salaire_montant")) if emp.get("salaire_montant") else ""
            vals = [
                _safe(emp.get("identite")),
                sexe_short,
                _fmt_date(emp.get("date_naissance")),
                _safe(emp.get("cin")),
                _safe(emp.get("matricule_cnss")),
                _safe(emp.get("adresse")),
                _fmt_date(emp.get("date_recrutement")),
                _safe(emp.get("statut_prof")),
                mt_v,
                _safe(emp.get("salaire_par"), "Mois"),
            ]
            cx = tbl_x
            for col_i, val in enumerate(vals):
                cw = col_ws[col_i]
                if col_i in (0, 5):
                    _draw_wrapped_cell(cx, y_row_top, cw, row_h, val, align="left")
                elif col_i == 7:
                    _draw_wrapped_cell(cx, y_row_top, cw, row_h, val, align="center")
                elif col_i in (1, 2, 3, 4, 6, 9):
                    c.setFont("Helvetica-Bold", 8.0)
                    c.drawCentredString(cx + cw / 2.0, y_row_mid, val)
                elif col_i == 8:
                    c.setFont("Helvetica-Bold", 8.0)
                    c.drawRightString(cx + cw - 1.5 * mm, y_row_mid, val)
                cx += cw

    # ── NOTES DE BAS DE TABLEAU + SIGNATURE ──────────────────────────────────
    y_notes = tbl_top - tbl_h - 4.5 * mm
    c.setFont("Helvetica", 7.0)
    c.drawString(tbl_x, y_notes, "1- Telle qu'elle figure sur l'extrait d'acte de naissance ou à défaut, sur la Carte d'Identité Nationale.")
    c.drawString(tbl_x, y_notes - 3.6 * mm, "2- Permanent, temporaire, contractuel, stagiaire, apprenti en cours de formation, auxiliaire familial, autres à préciser.")
    c.drawString(tbl_x, y_notes - 7.2 * mm, "3- Heure, jour, semaine, mois, ................................................")

    ville = _safe(data.get("lieu_edition") or data.get("employeur_ville"), "Tunis")
    date_ed = _fmt_date(data.get("date_edition"), date.today().strftime("%d/%m/%Y"))
    _draw_dotted_field(c, page_w - 122 * mm, y_notes - 2.5 * mm, "Fait à", ville, page_w - 64 * mm, font_size=8.4)
    _draw_dotted_field(c, page_w - 62 * mm, y_notes - 2.5 * mm, "le", date_ed, page_w - margin_x - 2 * mm, font_size=8.4)
    c.setFont("Helvetica-Bold", 8.8)
    c.drawCentredString(page_w - 62 * mm, y_notes - 9.0 * mm, "Signature et cachet de l'entreprise")

    _draw_cnss_footer(c, page_w, margin_x)


def generer_declaration_recrutement_pdf(pdf_path: str, data: Dict[str, Any]) -> str:
    """Génère le formulaire officiel CNSS AT 18 (A4 Paysage — multi-salariés, 5 employés par page)."""
    c = _rl_canvas.Canvas(pdf_path, pagesize=landscape(A4))
    c.setTitle("Déclaration de Recrutement de Nouveaux Employés — CNSS AT 18")

    employes: List[Dict[str, Any]] = list(data.get("employes") or [])
    if not employes:
        nom = _safe(data.get("nom"))
        prenom = _safe(data.get("prenom"))
        ident = f"{nom} {prenom}".strip() or _safe(data.get("salarie_nom"))
        if ident:
            employes = [{
                "identite": ident,
                "sexe": _safe(data.get("sexe"), "M"),
                "date_naissance": _fmt_date(data.get("date_naissance")),
                "cin": _safe(data.get("cin")),
                "matricule_cnss": _safe(data.get("matricule_cnss")),
                "adresse": _safe(data.get("adresse")),
                "date_recrutement": _fmt_date(data.get("date_recrutement") or data.get("date_entree")),
                "statut_prof": _safe(data.get("statut_prof") or data.get("nature_contrat"), "Permanent"),
                "salaire_montant": data.get("salaire_brut"),
                "salaire_par": _safe(data.get("salaire_par"), "Mois"),
            }]

    if not employes:
        _draw_at18_page(c, data, [])
        c.showPage()
    else:
        for start in range(0, len(employes), 5):
            _draw_at18_page(c, data, employes[start:start + 5])
            c.showPage()

    c.save()
    return pdf_path


# =============================================================================
#  4. ATTESTATION DES SALAIRES DÉCLARÉS — CNSS P 02 (شهادة في الأجور المصرح بها)
# =============================================================================

def generer_attestation_salaires_cnss_pdf(pdf_path: str, data: Dict[str, Any]) -> str:
    """Génère le formulaire officiel CNSS P 02 (« شهادة في الأجور المصرح بها »)."""
    page_w, page_h = A4
    margin_x = 14 * mm
    ar_reg, ar_bold = _ensure_arabic_fonts()
    c = _rl_canvas.Canvas(pdf_path, pagesize=A4)
    c.setTitle("شهادة في الأجور المصرح بها — CNSS P 02")

    y = _draw_cnss_bilingual_header(c, page_w, page_h, margin_x)
    _draw_vertical_form_code(c, "P 02", x=6.0 * mm, y=58 * mm)

    c.setFont(ar_bold, 15.0)
    c.setFillColor(colors.black)
    c.drawCentredString(page_w / 2.0, y - 6 * mm, _ar("شهادة في الأجور المصرح بها"))

    xr = page_w - margin_x
    yl = y - 16 * mm

    # Employeur + N° Affiliation (6+2 cases)
    c.setFont(ar_bold, 9.2)
    c.drawRightString(xr, yl, _ar(f"إني الممضي أسفله : {_safe(data.get('employeur_nom'))}"))
    yl -= 8.0 * mm
    c.drawRightString(xr, yl, _ar("المؤجر المنخرط بالصندوق الوطني تحت رقم :"))
    aff_main, aff_key = _split_cnss_affiliation(data.get("employeur_cnss"), main_len=6)
    x_aff_p02 = _draw_comb(c, xr - 106 * mm, yl - 1.2 * mm, 6, aff_main, box_w=5.0 * mm, box_h=4.8 * mm)
    _draw_comb(c, x_aff_p02 + 2.0 * mm, yl - 1.2 * mm, 2, aff_key, box_w=5.0 * mm, box_h=4.8 * mm)

    # Salarié + N° CNSS (8+2 cases)
    yl -= 8.5 * mm
    sal_nom = _safe(data.get("salarie_nom"))
    c.drawRightString(xr, yl, _ar(f"أشهد بأن السيد(ة) : {sal_nom}"))
    c.setFont(ar_reg, 7.2)
    c.drawCentredString(page_w / 2.0, yl - 3.6 * mm, _ar("(الهوية حسب بطاقة المضمون الاجتماعي أو بطاقة التعريف الوطنية)"))

    yl -= 10.0 * mm
    c.setFont(ar_bold, 9.2)
    c.drawRightString(xr, yl, _ar("المسجل(ة) بالصندوق الوطني تحت رقم :"))
    sal_main, sal_key = _split_cnss_affiliation(data.get("salarie_cnss"), main_len=8)
    x_sal_p02 = _draw_comb(c, xr - 114 * mm, yl - 1.2 * mm, 8, sal_main, box_w=4.8 * mm, box_h=4.8 * mm)
    _draw_comb(c, x_sal_p02 + 2.0 * mm, yl - 1.2 * mm, 2, sal_key, box_w=4.8 * mm, box_h=4.8 * mm)

    # Période d'emploi (من اليوم/الشهر/السنة إلى اليوم/الشهر/السنة)
    def _split_dmy(d_str: str) -> Tuple[str, str, str]:
        s = _fmt_date(d_str)
        m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", s)
        return (m.group(1), m.group(2), m.group(3)) if m else ("", "", "")

    d1, m1, y1 = _split_dmy(str(data.get("date_debut") or ""))
    d2, m2, y2 = _split_dmy(str(data.get("date_fin") or ""))

    yl -= 10.5 * mm
    c.setFont(ar_bold, 9.0)
    c.drawRightString(xr, yl, _ar("اشتغل(ت) لدينا خلال الفترة الممتدة من :"))
    x_p = xr - 58 * mm
    _draw_comb(c, x_p - 10 * mm, yl - 1.0 * mm, 2, d1, box_w=4.6 * mm, box_h=4.5 * mm)
    _draw_comb(c, x_p - 23 * mm, yl - 1.0 * mm, 2, m1, box_w=4.6 * mm, box_h=4.5 * mm)
    _draw_comb(c, x_p - 45 * mm, yl - 1.0 * mm, 4, y1, box_w=4.6 * mm, box_h=4.5 * mm)
    c.drawRightString(x_p - 48 * mm, yl, _ar("إلى"))
    _draw_comb(c, x_p - 65 * mm, yl - 1.0 * mm, 2, d2, box_w=4.6 * mm, box_h=4.5 * mm)
    _draw_comb(c, x_p - 78 * mm, yl - 1.0 * mm, 2, m2, box_w=4.6 * mm, box_h=4.5 * mm)
    _draw_comb(c, x_p - 100 * mm, yl - 1.0 * mm, 4, y2, box_w=4.6 * mm, box_h=4.5 * mm)

    c.setFont(ar_reg, 7.0)
    for lbl_d, x_lbl in [("اليوم", x_p - 5 * mm), ("الشهر", x_p - 18 * mm), ("السنة", x_p - 36 * mm),
                         ("اليوم", x_p - 60 * mm), ("الشهر", x_p - 73 * mm), ("السنة", x_p - 91 * mm)]:
        c.drawCentredString(x_lbl, yl - 4.2 * mm, _ar(lbl_d))

    yl -= 10.5 * mm
    c.setFont(ar_bold, 9.0)
    c.drawRightString(xr, yl, _ar("وأن الأجور التي تقاضاها (تها) قد وقع تضمينها بتصاريح الأجور كما يلي :"))

    # ── TABLEAU OFFICIEL 12 LIGNES (gauche -> droite : الأجور | الهوية | السطر | الصفحة | الثلاثية والسنة)
    tbl_x = margin_x
    tbl_w = page_w - 2 * margin_x
    col_ws = [38 * mm, 76 * mm, 16 * mm, 18 * mm, tbl_w - 148 * mm]
    hdr_h = 11 * mm
    n_rows = 12
    row_h = 8.8 * mm
    tbl_top = yl - 3.5 * mm
    tbl_h = hdr_h + n_rows * row_h

    c.setStrokeColor(colors.black)
    c.setLineWidth(0.9)
    c.rect(tbl_x, tbl_top - tbl_h, tbl_w, tbl_h, stroke=1, fill=0)
    c.setLineWidth(0.6)
    c.line(tbl_x, tbl_top - hdr_h, tbl_x + tbl_w, tbl_top - hdr_h)
    for r in range(1, n_rows):
        yr = tbl_top - hdr_h - r * row_h
        c.line(tbl_x, yr, tbl_x + tbl_w, yr)

    cx = tbl_x
    for cw in col_ws[:-1]:
        cx += cw
        c.line(cx, tbl_top - tbl_h, cx, tbl_top)

    hdr_labels = [
        "الأجور المصرح بها",
        "الهوية كما ذكرت ضمن التصريح بالأجور",
        "السطر",
        "الصفحة",
        "الثلاثية والسنة",
    ]
    c.setFont(ar_bold, 8.6)
    cx = tbl_x
    for cw, htxt in zip(col_ws, hdr_labels):
        c.drawCentredString(cx + cw / 2.0, tbl_top - hdr_h / 2.0 - 1.2 * mm, _ar(htxt))
        cx += cw

    trimestres: List[Dict[str, Any]] = list(data.get("trimestres") or [])
    for idx in range(min(n_rows, len(trimestres))):
        tr = trimestres[idx]
        yr_mid = tbl_top - hdr_h - (idx + 0.65) * row_h
        vals = [
            f"{_fmt_dt(tr.get('salaire_brut'))} DT",
            _ar(_safe(tr.get("identite"), sal_nom)),
            _safe(tr.get("ligne"), ""),
            _safe(tr.get("page"), ""),
            _ar(_safe(tr.get("trimestre_label"), "")),
        ]
        c.setFont(ar_bold, 8.4)
        cx = tbl_x
        for col_i, (cw, val) in enumerate(zip(col_ws, vals)):
            if col_i == 0:
                c.drawRightString(cx + cw - 2.5 * mm, yr_mid, val)
            else:
                c.drawCentredString(cx + cw / 2.0, yr_mid, val)
            cx += cw

    # Signature bas de page
    ville = _safe(data.get("lieu_edition") or data.get("employeur_ville"), "تونس")
    date_ed = _fmt_date(data.get("date_edition"), date.today().strftime("%d/%m/%Y"))
    y_sig = tbl_top - tbl_h - 10 * mm
    c.setFont(ar_reg, 9.0)
    c.drawCentredString(margin_x + 48 * mm, y_sig, _ar(f"حرر بـ {ville}   في   {date_ed}"))
    c.setFont(ar_bold, 9.2)
    c.drawCentredString(margin_x + 48 * mm, y_sig - 6.0 * mm, _ar("إمضاء وختم المؤجر"))

    _draw_cnss_footer(c, page_w, margin_x)
    c.showPage()
    c.save()
    return pdf_path


# =============================================================================
#  5. ATTESTATION DE TRAVAIL (FRANÇAIS & ARABE « شهادة عمل »)
# =============================================================================

def generer_attestation_travail_pdf(
    pdf_path: str,
    data: Dict[str, Any],
    langue: str = "fr",
) -> str:
    """Génère une Attestation de Travail officielle (A4 Portrait, Français ou Arabe « شهادة عمل »)."""
    if str(langue or data.get("langue") or "fr").lower().startswith("ar"):
        return _generer_attestation_travail_ar(pdf_path, data)
    return _generer_attestation_travail_fr(pdf_path, data)


def _generer_attestation_travail_fr(pdf_path: str, data: Dict[str, Any]) -> str:
    st = _build_official_styles()
    margin = 18 * mm
    doc = SimpleDocTemplate(
        pdf_path,
        pagesize=A4,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title="Attestation de Travail",
    )
    avail_w = A4[0] - 2 * margin
    accent = "#1E3A8A"
    border_c = colors.HexColor("#334155")
    grid_c = colors.HexColor("#94A3B8")
    tint_bg = colors.HexColor("#F8FAFC")

    base = getSampleStyleSheet()
    st_body = ParagraphStyle(
        "att_body", parent=base["Normal"],
        fontName="Helvetica", fontSize=10.5, leading=16.5,
        alignment=TA_JUSTIFY, textColor=colors.HexColor("#0F172A"),
    )
    st_emp = ParagraphStyle(
        "att_emp", parent=base["Normal"],
        fontName="Helvetica-Bold", fontSize=11.5, leading=14.5,
        alignment=TA_LEFT, textColor=colors.HexColor("#0F172A"),
    )
    st_emp_sub = ParagraphStyle(
        "att_emp_s", parent=base["Normal"],
        fontName="Helvetica", fontSize=8.5, leading=11.5,
        alignment=TA_LEFT, textColor=colors.HexColor("#475569"),
    )
    st_big_title = ParagraphStyle(
        "att_title", parent=base["Normal"],
        fontName="Helvetica-Bold", fontSize=16.0, leading=20.0,
        alignment=TA_CENTER, textColor=colors.HexColor(accent),
    )

    emp_nom = _safe(data.get("employeur_nom"), "—")
    emp_mf = _safe(data.get("employeur_mf"), "—")
    emp_cnss = _fmt_cnss_aff(data.get("employeur_cnss")) or "—"
    emp_act = _safe(data.get("employeur_activite"))
    emp_adr = _safe(data.get("employeur_adresse"), "—")
    emp_tel = _safe(data.get("employeur_tel"))
    emp_email = _safe(data.get("employeur_email"))
    ref_att = _safe(data.get("reference"))

    contact_parts = [p for p in [f"Tél. : {emp_tel}" if emp_tel else "", f"Email : {emp_email}" if emp_email else ""] if p]
    sub_lines = [f"MF : {emp_mf}  |  N° Affiliation CNSS : {emp_cnss}"]
    if emp_act:
        sub_lines.append(f"Activité : {emp_act}")
    sub_lines.append(f"Adresse : {emp_adr}")
    if contact_parts:
        sub_lines.append("  |  ".join(contact_parts))

    story: List[Any] = [
        Paragraph(_esc(emp_nom), st_emp),
        Paragraph("<br/>".join(_esc(ln) for ln in sub_lines), st_emp_sub),
        Spacer(1, 3 * mm),
    ]

    sep = Table([[""]], colWidths=[avail_w], rowHeights=[1.2])
    sep.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(accent))]))
    story.append(sep)
    story.append(Spacer(1, 12 * mm))

    # Titre encadré
    t_rows = [[Paragraph("ATTESTATION DE TRAVAIL", st_big_title)]]
    if ref_att:
        t_rows.append([Paragraph(f"Réf. : {_esc(ref_att)}", st["form_subtitle"])])
    t_box = Table(t_rows, colWidths=[avail_w])
    t_box.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 1.3, colors.HexColor(accent)),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EFF6FF")),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(t_box)
    story.append(Spacer(1, 10 * mm))

    rep = _safe(data.get("representant_legal"), "Le Représentant Légal")
    qual = _safe(data.get("qualite_representant"), "Gérant")
    civ = _safe(data.get("civilite"), "M. / Mme")
    sal_nom = _safe(data.get("salarie_nom"), "—")
    sal_cin = _safe(data.get("cin"), "—")
    sal_cnss = _safe(data.get("matricule_cnss"), "—")
    sal_dn = _fmt_date(data.get("date_naissance"), "—")
    sal_adr = _safe(data.get("adresse"), "—")
    poste = _safe(data.get("poste"), "—")
    contrat = _safe(data.get("nature_contrat"), "CDI")
    d_entree = _fmt_date(data.get("date_entree"), "—")
    d_sortie = _fmt_date(data.get("date_sortie"), "")

    story.append(Paragraph(
        f"Je soussigné(e), <b>{_esc(rep)}</b>, agissant en qualité de <b>{_esc(qual)}</b> de la société "
        f"<b>{_esc(emp_nom)}</b>, immatriculée au Matricule Fiscal <b>{_esc(emp_mf)}</b> et affiliée à la "
        f"Caisse Nationale de Sécurité Sociale (C.N.S.S.) sous le numéro <b>{_esc(emp_cnss)}</b>, "
        f"sise à {_esc(emp_adr)},",
        st_body,
    ))
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph("<b>ATTESTE PAR LA PRÉSENTE QUE :</b>", ParagraphStyle("at_c", parent=st_body, alignment=TA_CENTER)))
    story.append(Spacer(1, 4 * mm))

    # Fiche salarié encadrée
    sal_tbl = Table(
        [
            [Paragraph("<b>Nom et Prénom :</b>", st["label"]), Paragraph(f"<b>{_esc(civ)} {_esc(sal_nom)}</b>", st["val_b"])],
            [Paragraph("<b>N° C.I.N. :</b>", st["label"]), Paragraph(_esc(sal_cin), st["val_b"])],
            [Paragraph("<b>N° Immatriculation CNSS :</b>", st["label"]), Paragraph(_esc(sal_cnss), st["val"])],
            [Paragraph("<b>Date de naissance :</b>", st["label"]), Paragraph(_esc(sal_dn), st["val"])],
            [Paragraph("<b>Adresse :</b>", st["label"]), Paragraph(_esc(sal_adr), st["val"])],
            [Paragraph("<b>Poste / Fonction :</b>", st["label"]), Paragraph(_esc(poste), st["val_b"])],
        ],
        colWidths=[avail_w * 0.34, avail_w * 0.66],
    )
    sal_tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, grid_c),
        ("BOX", (0, 0), (-1, -1), 0.9, border_c),
        ("BACKGROUND", (0, 0), (0, -1), tint_bg),
        ("TOPPADDING", (0, 0), (-1, -1), 4.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(sal_tbl)
    story.append(Spacer(1, 7 * mm))

    if d_sortie:
        per_txt = (
            f"a été employé(e) au sein de notre entreprise en qualité de <b>{_esc(poste)}</b> "
            f"(contrat <b>{_esc(contrat)}</b>) du <b>{_esc(d_entree)}</b> au <b>{_esc(d_sortie)}</b>."
        )
    else:
        per_txt = (
            f"est employé(e) au sein de notre entreprise en qualité de <b>{_esc(poste)}</b> "
            f"(contrat <b>{_esc(contrat)}</b>) depuis le <b>{_esc(d_entree)}</b> et continue "
            f"d'exercer ses fonctions <b>à ce jour</b>."
        )
    story.append(Paragraph(f"{_esc(civ)} <b>{_esc(sal_nom)}</b> {per_txt}", st_body))

    if data.get("inclure_salaire") and float(data.get("salaire_brut") or 0.0) > 0:
        brut = float(data.get("salaire_brut") or 0.0)
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(
            f"L'intéressé(e) perçoit une rémunération mensuelle brute de <b>{_fmt_dt(brut)} DT</b> "
            f"(<i>{_esc(montant_en_lettres(brut))}</i>).",
            st_body,
        ))

    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph(
        "La présente attestation est délivrée à l'intéressé(e), sur sa demande, pour servir et valoir ce que de droit.",
        st_body,
    ))
    story.append(Spacer(1, 14 * mm))

    ville = _safe(data.get("lieu_edition") or data.get("employeur_ville"), "Tunis")
    date_ed = _fmt_date(data.get("date_edition"), date.today().strftime("%d/%m/%Y"))
    story.append(Paragraph(
        f"<b>Fait à {_esc(ville)}, le {_esc(date_ed)}</b><br/><br/>"
        f"<b>{_esc(qual)} — {_esc(emp_nom)}</b><br/>"
        "<i>(Cachet et signature)</i>",
        ParagraphStyle("att_sig", parent=st_body, alignment=TA_RIGHT, leading=14.0),
    ))

    footer_txt = f"Attestation de Travail — {emp_nom} — MF : {emp_mf}"
    doc.build(story, canvasmaker=_make_canvas_maker(footer_txt))
    return pdf_path


def _generer_attestation_travail_ar(pdf_path: str, data: Dict[str, Any]) -> str:
    """Version arabe officielle : شهادة عمل (A4 Portrait)."""
    page_w, page_h = A4
    margin_x = 18 * mm
    ar_reg, ar_bold = _ensure_arabic_fonts()
    c = _rl_canvas.Canvas(pdf_path, pagesize=A4)
    c.setTitle("شهادة عمل — Attestation de Travail")

    emp_nom = _safe(data.get("employeur_nom"), "—")
    emp_mf = _safe(data.get("employeur_mf"), "—")
    emp_cnss = _fmt_cnss_aff(data.get("employeur_cnss")) or "—"
    emp_adr = _safe(data.get("employeur_adresse"), "—")
    xr = page_w - margin_x
    y = page_h - 18 * mm

    c.setFont(ar_bold, 12.0)
    c.drawRightString(xr, y, _ar(emp_nom))
    c.setFont(ar_reg, 9.0)
    c.drawRightString(xr, y - 5.5 * mm, _ar(f"المعرف الجبائي : {emp_mf}  |  رقم الانخراط بالضمان الاجتماعي : {emp_cnss}"))
    c.drawRightString(xr, y - 10.5 * mm, _ar(f"العنوان : {emp_adr}"))

    c.setStrokeColor(colors.HexColor("#1E3A8A"))
    c.setLineWidth(1.2)
    c.line(margin_x, y - 14.5 * mm, xr, y - 14.5 * mm)

    # Titre encadré
    ty = y - 34 * mm
    c.setFillColor(colors.HexColor("#EFF6FF"))
    c.rect(margin_x + 25 * mm, ty, page_w - 2 * margin_x - 50 * mm, 13 * mm, stroke=1, fill=1)
    c.setFillColor(colors.HexColor("#1E3A8A"))
    c.setFont(ar_bold, 18.0)
    c.drawCentredString(page_w / 2.0, ty + 3.8 * mm, _ar("شهادة عمل"))

    rep = _safe(data.get("representant_legal"), "الممثل القانوني")
    qual = _safe(data.get("qualite_representant"), "الوكيل")
    sal_nom = _safe(data.get("salarie_nom"), "—")
    sal_cin = _safe(data.get("cin"), "—")
    sal_cnss = _safe(data.get("matricule_cnss"), "—")
    poste = _safe(data.get("poste"), "—")
    d_entree = _fmt_date(data.get("date_entree"), "—")
    d_sortie = _fmt_date(data.get("date_sortie"), "")

    c.setFillColor(colors.black)
    yl = ty - 16 * mm
    c.setFont(ar_reg, 11.0)
    c.drawRightString(xr, yl, _ar(f"إني الممضي أسفله، {rep}، بصفتي {qual} لمؤسسة {emp_nom}،"))
    yl -= 7.5 * mm
    c.drawRightString(xr, yl, _ar(f"المنخرطة بالصندوق الوطني للضمان الاجتماعي تحت رقم {emp_cnss}،"))
    yl -= 10 * mm
    c.setFont(ar_bold, 12.0)
    c.drawCentredString(page_w / 2.0, yl, _ar("أشهد بأن :"))

    yl -= 12 * mm
    c.setFont(ar_bold, 11.0)
    c.drawRightString(xr, yl, _ar(f"السيد(ة) : {sal_nom}"))
    yl -= 7.5 * mm
    c.setFont(ar_reg, 11.0)
    c.drawRightString(xr, yl, _ar(f"صاحب(ة) بطاقة التعريف الوطنية عدد : {sal_cin}"))
    yl -= 7.5 * mm
    c.drawRightString(xr, yl, _ar(f"المسجل(ة) بالصندوق الوطني للضمان الاجتماعي تحت رقم : {sal_cnss}"))
    yl -= 7.5 * mm
    if d_sortie:
        c.drawRightString(xr, yl, _ar(f"قد اشتغل(ت) لدينا بخطة : {poste}، خلال الفترة الممتدة من {d_entree} إلى {d_sortie}."))
    else:
        c.drawRightString(xr, yl, _ar(f"يشتغل(تشتغل) لدينا بخطة : {poste}، منذ تاريخ {d_entree} ولا يزال(تزال) مباشرا(ة) لعمله(ها) إلى حد هذا اليوم."))

    if data.get("inclure_salaire") and float(data.get("salaire_brut") or 0.0) > 0:
        brut = float(data.get("salaire_brut") or 0.0)
        yl -= 8.0 * mm
        c.drawRightString(xr, yl, _ar(f"ويتقاضى(تتقاضى) أجرا شهريا خاما قدره : {_fmt_dt(brut)} دينار."))

    yl -= 12 * mm
    c.drawRightString(xr, yl, _ar("وقد سلمت له(ها) هذه الشهادة بطلب منه(ها) للإدلاء بها لدى من يهمه الأمر."))

    ville = _safe(data.get("lieu_edition") or data.get("employeur_ville"), "تونس")
    date_ed = _fmt_date(data.get("date_edition"), date.today().strftime("%d/%m/%Y"))
    yl -= 20 * mm
    c.setFont(ar_bold, 11.0)
    c.drawCentredString(margin_x + 48 * mm, yl, _ar(f"حرر بـ {ville}   في   {date_ed}"))
    c.drawCentredString(margin_x + 48 * mm, yl - 8.5 * mm, _ar("إمضاء وختم المؤجر"))

    c.showPage()
    c.save()
    return pdf_path


# =============================================================================
#  AGRÉGATION PAIE (IRPP ANNUEL + TRIMESTRES CNSS P 02)
# =============================================================================

def aggreger_paie_salarie_pour_certificat(
    session: Any,
    societe_id: int,
    annee: int,
    mois_debut: int = 1,
    mois_fin: int = 12,
    tiers_id: Optional[int] = None,
    cin: Optional[str] = None,
    salarie_nom: Optional[str] = None,
) -> Dict[str, Any]:
    from models import PaieMensuelle
    from utils_fiscal import active_declarations_for_year

    active_ids = list(active_declarations_for_year(session, societe_id, annee, max_mois=mois_fin).keys())
    q = (
        session.query(PaieMensuelle)
        .filter(
            PaieMensuelle.societe_id == societe_id,
            PaieMensuelle.annee == annee,
            PaieMensuelle.mois >= mois_debut,
            PaieMensuelle.mois <= mois_fin,
        )
    )
    if active_ids:
        q = q.filter(
            (PaieMensuelle.declaration_id.is_(None))
            | (PaieMensuelle.declaration_id.in_(active_ids))
        )
    all_rows = q.order_by(PaieMensuelle.mois.asc(), PaieMensuelle.id.asc()).all()

    cin_norm = re.sub(r"\s+", "", (cin or "").upper())
    nom_norm = re.sub(r"\s+", " ", (salarie_nom or "").strip().upper())

    matched = []
    for p in all_rows:
        if tiers_id is not None and p.tiers_id is not None and int(p.tiers_id) == tiers_id:
            matched.append(p)
            continue
        p_cin = re.sub(r"\s+", "", str(p.cin or "").upper())
        if cin_norm and p_cin and p_cin == cin_norm:
            matched.append(p)
            continue
        p_nom = re.sub(r"\s+", " ", str(p.salarie_nom or "").strip().upper())
        if nom_norm and p_nom == nom_norm:
            matched.append(p)

    brut = round(sum(float(p.salaire_brut or 0.0) for p in matched), 3)
    cnss = round(sum(float(p.retenue_cnss or 0.0) for p in matched), 3)
    imposable = round(sum(float(p.salaire_imposable or 0.0) for p in matched), 3)
    rs_irpp = round(sum(float(p.rs_irpp or 0.0) for p in matched), 3)
    css = round(sum(float(p.css_salarie or 0.0) for p in matched), 3)
    net = round(sum(float(p.net_a_payer or 0.0) for p in matched), 3)

    last = matched[-1] if matched else None
    detail_mensuel = []
    for p in matched:
        tp = str(getattr(p, "type_paie", "MENSUEL") or "MENSUEL").upper()
        m_name = MOIS_NOMS.get(int(p.mois), f"Mois {p.mois}")
        lbl = f"{m_name} {annee}" if tp == "MENSUEL" else f"{m_name} {annee} ({tp})"
        detail_mensuel.append({
            "mois": int(p.mois),
            "periode": lbl,
            "salaire_brut": float(p.salaire_brut or 0.0),
            "retenue_cnss": float(p.retenue_cnss or 0.0),
            "salaire_imposable": float(p.salaire_imposable or 0.0),
            "rs_irpp": float(p.rs_irpp or 0.0),
            "css_salarie": float(p.css_salarie or 0.0),
            "net_a_payer": float(p.net_a_payer or 0.0),
        })

    return {
        "nb_mois": len(matched),
        "salaire_brut": brut,
        "retenue_cnss": cnss,
        "salaire_imposable": imposable,
        "rs_irpp": rs_irpp,
        "css_salarie": css,
        "net_a_payer": net,
        "chef_famille": bool(getattr(last, "chef_famille", False)) if last else False,
        "nb_enfants": int(getattr(last, "nb_enfants", 0) or 0) if last else 0,
        "nb_enfants_etudiants": int(getattr(last, "nb_enfants_etudiants", 0) or 0) if last else 0,
        "nb_enfants_handicapes": int(getattr(last, "nb_enfants_handicapes", 0) or 0) if last else 0,
        "parents_charge": int(getattr(last, "parents_charge", 0) or 0) if last else 0,
        "detail_mensuel": detail_mensuel,
    }


def aggreger_salaires_trimestriels_cnss(
    session: Any,
    societe_id: int,
    tiers_id: Optional[int] = None,
    cin: Optional[str] = None,
    salarie_nom: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Agrège les salaires bruts déclarés par trimestre (T1..T4 / Année) pour le formulaire CNSS P 02."""
    from models import PaieMensuelle
    from utils_fiscal import active_declarations_for_year

    rows_all = (
        session.query(PaieMensuelle)
        .filter(PaieMensuelle.societe_id == societe_id)
        .order_by(PaieMensuelle.annee.asc(), PaieMensuelle.mois.asc())
        .all()
    )
    active_by_year: Dict[int, set[int]] = {}
    for an_i in {int(p.annee) for p in rows_all if p.annee}:
        active_by_year[an_i] = set(active_declarations_for_year(session, societe_id, an_i).keys())
    rows = [
        p for p in rows_all
        if p.declaration_id is None
        or not active_by_year.get(int(p.annee))
        or int(p.declaration_id) in active_by_year[int(p.annee)]
    ]
    cin_norm = re.sub(r"\s+", "", (cin or "").upper())
    nom_norm = re.sub(r"\s+", " ", (salarie_nom or "").strip().upper())

    by_trim: Dict[Tuple[int, int], float] = {}
    nom_ref = salarie_nom or ""
    for p in rows:
        ok = False
        if tiers_id is not None and p.tiers_id is not None and int(p.tiers_id) == tiers_id:
            ok = True
        elif cin_norm and re.sub(r"\s+", "", str(p.cin or "").upper()) == cin_norm:
            ok = True
        elif nom_norm and re.sub(r"\s+", " ", str(p.salarie_nom or "").strip().upper()) == nom_norm:
            ok = True
        if not ok:
            continue
        t_cnss = float(getattr(p, "taux_cnss", 0.0) or 0.0)
        if t_cnss <= 0.0:
            continue
        brut_raw = round(float(p.salaire_brut or 0.0), 3)
        ret_cnss = float(getattr(p, "retenue_cnss", 0.0) or 0.0)
        if ret_cnss <= 0.0 and brut_raw > 0.0:
            brut_soumis = 0.0
        elif ret_cnss > 0.0 and abs(brut_raw * (t_cnss / 100.0) - ret_cnss) > 0.05:
            brut_soumis = min(brut_raw, round(ret_cnss / (t_cnss / 100.0), 3))
        else:
            brut_soumis = brut_raw
        an = int(p.annee)
        tr = (int(p.mois) - 1) // 3 + 1
        by_trim[(an, tr)] = round(by_trim.get((an, tr), 0.0) + brut_soumis, 3)
        if p.salarie_nom:
            nom_ref = str(p.salarie_nom)

    out: List[Dict[str, Any]] = []
    for (an, tr), total_b in sorted(by_trim.items()):
        out.append({
            "trimestre_label": f"T{tr} / {an}",
            "page": "1",
            "ligne": "",
            "identite": nom_ref,
            "salaire_brut": total_b,
        })
    return out


# =============================================================================
#  DIALOGUE PYSIDE6 : DOCUMENTS OFFICIELS SALARIÉS (4 ONGLETS)
# =============================================================================

class DocumentsSalariesDialogQt:
    """Wrapper léger pour éviter d'importer PySide6 lors d'usages headless/PDF purs."""

    @staticmethod
    def create(
        parent: Any,
        db_manager: Any,
        societe_id: int,
        annee: Optional[int] = None,
        initial_tiers_id: Optional[int] = None,
        initial_salarie_nom: Optional[str] = None,
        initial_tab: int = 0,
        single_tab: bool = False,
    ):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import (
            QCheckBox,
            QComboBox,
            QCompleter,
            QDialog,
            QDoubleSpinBox,
            QFormLayout,
            QGroupBox,
            QHBoxLayout,
            QLabel,
            QLineEdit,
            QPushButton,
            QScrollArea,
            QSpinBox,
            QTableWidget,
            QTableWidgetItem,
            QTabWidget,
            QVBoxLayout,
            QWidget,
        )
        from msgbox_qt import styled_critical, styled_warning

        class _Dialog(QDialog):
            def __init__(self):
                super().__init__(parent)
                self.db_manager = db_manager
                self.societe_id = societe_id
                self.default_annee = annee if annee is not None else date.today().year
                self._initial_tiers_id = initial_tiers_id
                self._initial_salarie_nom = initial_salarie_nom
                self._soc_info: Dict[str, Any] = {}
                self._salaries: List[Dict[str, Any]] = []
                self._last_detail_mensuel: List[Dict[str, Any]] = []
                self._last_nb_mois: int = 0

                tab_titles = {
                    0: "Certificat de Retenue IRPP Salarié (Annuel — DGI)",
                    1: "Demande d'Immatriculation d'un Travailleur Salarié (CNSS N45)",
                    2: "Déclaration de Recrutement de Nouveaux Employés (CNSS AT 18)",
                    3: "Attestation des Salaires Déclarés (CNSS P 02)",
                    4: "Attestation de Travail (FR / شهادة عمل)",
                }
                if single_tab and initial_tab in tab_titles:
                    self.setWindowTitle(tab_titles[initial_tab])
                else:
                    self.setWindowTitle("Documents Officiels Salariés — IRPP · CNSS N45 · AT 18 · P 02 · Attestation")
                self.resize(920, 700)
                self._load_societe_and_salaries()
                self._build_ui()
                self._select_initial_salarie()
                if 0 <= initial_tab < self._tabs.count():
                    self._tabs.setCurrentIndex(initial_tab)
                if single_tab:
                    self._tabs.tabBar().setVisible(False)
                    self._tabs.setDocumentMode(True)

            def _load_societe_and_salaries(self) -> None:
                from models import PaieMensuelle, Societe, Tiers, TypeTiers
                from sqlalchemy import or_

                session = self.db_manager.get_session()
                if not session:
                    return
                try:
                    soc = session.query(Societe).filter_by(id=self.societe_id).first()
                    if soc:
                        adr_parts = [p for p in [soc.adresse, soc.code_postal, soc.ville] if p]
                        nat_s = (getattr(soc, "nature_dossier", None) or "").strip().upper()
                        cat_s = (getattr(soc, "code_categorie", None) or "").strip().upper()
                        is_pp = nat_s == "PP" or (nat_s not in ("PM", "PP") and cat_s in ("P", "C", "N"))
                        rep_val = (getattr(soc, "representant_legal", None) or "").strip()
                        if is_pp and not rep_val:
                            rep_val = (soc.raison_sociale or "").strip()
                        qual_val = (getattr(soc, "qualite_representant", None) or "").strip()
                        if not qual_val:
                            qual_val = "Propriétaire" if is_pp else "Gérant"
                        self._soc_info = {
                            "nom": soc.raison_sociale or "",
                            "mf": soc.identifiant_fiscal or "",
                            "cnss": _fmt_cnss_aff(soc.affiliation_cnss),
                            "activite": soc.activite or "",
                            "adresse": ", ".join(adr_parts),
                            "cp": soc.code_postal or "",
                            "ville": soc.ville or "Tunis",
                            "tel": soc.telephone or "",
                            "email": soc.email or "",
                            "representant_legal": rep_val,
                            "qualite_representant": qual_val,
                        }

                    tiers_rows = (
                        session.query(Tiers)
                        .filter(
                            or_(Tiers.is_salarie.is_(True), Tiers.type_tiers == TypeTiers.SALARIE),
                            or_(Tiers.salarie_societe_id == self.societe_id, Tiers.societe_id == self.societe_id),
                        )
                        .order_by(Tiers.nom.asc())
                        .all()
                    )
                    seen_keys: set[str] = set()
                    import json as _json
                    for t in tiers_rows:
                        brut_def = round(float(t.salaire_base or 0.0) + float(t.total_primes or 0.0), 3)
                        immat_saved: Dict[str, Any] = {}
                        raw_immat = getattr(t, "cnss_immat_json", None)
                        if raw_immat:
                            try:
                                parsed_im = _json.loads(str(raw_immat))
                                if isinstance(parsed_im, dict):
                                    immat_saved = parsed_im
                            except Exception:
                                pass
                        today_d = date.today()
                        is_actif = (t.salarie_actif is not False) and (t.date_sortie is None or t.date_sortie > today_d)
                        rec = {
                            "tiers_id": int(t.id),
                            "nom_complet": t.nom or "",
                            "cin": t.cin or "",
                            "matricule_cnss": t.matricule_cnss or "",
                            "date_naissance": t.date_naissance,
                            "date_entree": t.date_entree,
                            "date_sortie": t.date_sortie,
                            "actif": is_actif,
                            "poste": t.poste_salarie or "",
                            "adresse": t.adresse or "",
                            "telephone": t.telephone or "",
                            "email": t.email or "",
                            "rib": t.rib or "",
                            "salaire_brut": brut_def,
                            "chef_famille": bool(t.chef_famille),
                            "nb_enfants": int(t.nb_enfants_charge or 0),
                            "nb_enfants_etudiants": int(t.nb_enfants_etudiants or 0),
                            "nb_enfants_handicapes": int(t.nb_enfants_handicapes or 0),
                            "parents_charge": int(t.parents_charge or 0),
                            "cnss_immat": immat_saved,
                        }
                        self._salaries.append(rec)
                        if rec["cin"]:
                            seen_keys.add(f"CIN:{rec['cin'].strip().upper()}")
                        seen_keys.add(f"NOM:{rec['nom_complet'].strip().upper()}")

                    paie_rows = (
                        session.query(PaieMensuelle)
                        .filter(PaieMensuelle.societe_id == self.societe_id)
                        .order_by(PaieMensuelle.annee.desc(), PaieMensuelle.mois.desc())
                        .all()
                    )
                    for p in paie_rows:
                        c_k = f"CIN:{(p.cin or '').strip().upper()}" if p.cin else ""
                        n_k = f"NOM:{(p.salarie_nom or '').strip().upper()}"
                        if (c_k and c_k in seen_keys) or n_k in seen_keys:
                            continue
                        if c_k:
                            seen_keys.add(c_k)
                        seen_keys.add(n_k)
                        self._salaries.append({
                            "tiers_id": int(p.tiers_id) if p.tiers_id is not None else None,
                            "nom_complet": p.salarie_nom or "",
                            "cin": p.cin or "",
                            "matricule_cnss": p.matricule_cnss or "",
                            "date_naissance": None,
                            "date_entree": None,
                            "date_sortie": None,
                            "actif": bool(p.annee and int(p.annee) >= date.today().year),
                            "poste": "",
                            "adresse": "",
                            "telephone": "",
                            "email": "",
                            "rib": "",
                            "salaire_brut": float(p.salaire_brut or 0.0),
                            "chef_famille": bool(p.chef_famille),
                            "nb_enfants": int(p.nb_enfants or 0),
                            "nb_enfants_etudiants": int(p.nb_enfants_etudiants or 0),
                            "nb_enfants_handicapes": int(p.nb_enfants_handicapes or 0),
                            "parents_charge": int(p.parents_charge or 0),
                        })
                finally:
                    session.close()

            def _build_ui(self) -> None:
                vl = QVBoxLayout(self)
                vl.setContentsMargins(12, 10, 12, 10)
                vl.setSpacing(8)

                top_box = QGroupBox(
                    f"Employeur : {self._soc_info.get('nom', '—')}  |  "
                    f"MF : {self._soc_info.get('mf', '—')}  |  "
                    f"CNSS : {self._soc_info.get('cnss', '—')}"
                )
                top_hl = QHBoxLayout(top_box)
                top_hl.addWidget(QLabel("<b>Salarié :</b>"))
                self._cb_salarie = QComboBox()
                self._cb_salarie.setMinimumWidth(330)
                self._cb_salarie.setEditable(True)
                self._cb_salarie.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
                le_sal = self._cb_salarie.lineEdit()
                if le_sal is not None:
                    le_sal.setPlaceholderText("🔍 Rechercher un salarié (nom, CIN, CNSS)…")
                    le_sal.setClearButtonEnabled(True)
                    le_sal.textEdited.connect(self._on_salarie_text_edited)
                self._sal_completer = QCompleter(self._cb_salarie.model(), self._cb_salarie)
                self._sal_completer.setFilterMode(Qt.MatchFlag.MatchContains)
                self._sal_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
                self._sal_completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
                self._sal_completer.activated.connect(self._on_completer_activated)
                self._cb_salarie.setCompleter(self._sal_completer)
                self._cb_salarie.currentIndexChanged.connect(self._on_salarie_changed)
                top_hl.addWidget(self._cb_salarie, stretch=1)

                self._chk_anciens_salaries = QCheckBox("Anciens salariés")
                self._chk_anciens_salaries.setChecked(False)
                self._chk_anciens_salaries.setToolTip("Afficher également les salariés inactifs / sortis dans la liste")
                self._chk_anciens_salaries.toggled.connect(lambda _c: self._populate_salarie_combo(preserve_selection=True))
                top_hl.addWidget(self._chk_anciens_salaries)

                self._populate_salarie_combo(preserve_selection=False)

                top_hl.addWidget(QLabel("Lieu :"))
                self._ed_lieu = QLineEdit(self._soc_info.get("ville") or "Tunis")
                self._ed_lieu.setMaximumWidth(105)
                top_hl.addWidget(self._ed_lieu)

                top_hl.addWidget(QLabel("Date :"))
                self._ed_date_ed = QLineEdit(date.today().strftime("%d/%m/%Y"))
                self._ed_date_ed.setMaximumWidth(90)
                top_hl.addWidget(self._ed_date_ed)
                vl.addWidget(top_box)

                self._tabs = QTabWidget()
                self._tabs.addTab(self._build_tab_certificat_irpp(), "📄 Certificat IRPP (DGI)")
                self._tabs.addTab(self._build_tab_immat_cnss(), "🏥 Immatriculation CNSS (N45)")
                self._tabs.addTab(self._build_tab_recrutement_at18(), "📋 Déclaration Recrutement (AT 18)")
                self._tabs.addTab(self._build_tab_salaires_p02(), "🧾 Salaires Déclarés (P 02)")
                self._tabs.addTab(self._build_tab_attestation_travail(), "✍️ Attestation de Travail")
                vl.addWidget(self._tabs, stretch=1)

                foot = QHBoxLayout()
                foot.addStretch()
                btn_close = QPushButton("Fermer")
                btn_close.clicked.connect(self.reject)
                foot.addWidget(btn_close)
                vl.addLayout(foot)

            # ── ONGLET 1 : CERTIFICAT RETENUE IRPP (ANNUEL) ─────────────────
            def _build_tab_certificat_irpp(self) -> QWidget:
                w = QWidget()
                vl = QVBoxLayout(w)
                vl.setSpacing(8)

                per_hl = QHBoxLayout()
                per_hl.addWidget(QLabel("<b>Exercice fiscal (Année) :</b>"))
                self._sp_irpp_annee = QSpinBox()
                self._sp_irpp_annee.setRange(2015, 2040)
                self._sp_irpp_annee.setValue(self.default_annee)
                self._sp_irpp_annee.valueChanged.connect(lambda _v: self._load_irpp_from_paie())
                per_hl.addWidget(self._sp_irpp_annee)

                btn_reload = QPushButton("🔄 Charger la paie annuelle")
                btn_reload.setStyleSheet("background:#1E3A8A;color:white;font-weight:bold;padding:5px 12px;border-radius:4px;")
                btn_reload.clicked.connect(self._load_irpp_from_paie)
                per_hl.addWidget(btn_reload)
                per_hl.addStretch()
                vl.addLayout(per_hl)

                self._lbl_irpp_info = QLabel("")
                self._lbl_irpp_info.setStyleSheet("color:#0369A1;font-size:9pt;")
                vl.addWidget(self._lbl_irpp_info)

                fl = QFormLayout()
                fl.setSpacing(6)
                self._ed_irpp_num = QLineEdit(f"IRPP-{self.default_annee}-001")
                self._sp_irpp_brut = self._make_money_spin()
                self._sp_irpp_cnss = self._make_money_spin()
                self._sp_irpp_av = self._make_money_spin()
                self._sp_irpp_imp = self._make_money_spin()
                self._sp_irpp_rs = self._make_money_spin()
                self._sp_irpp_css = self._make_money_spin()
                self._sp_irpp_net = self._make_money_spin()

                fl.addRow("N° de certificat :", self._ed_irpp_num)
                fl.addRow("Salaire brut annuel global (DT) :", self._sp_irpp_brut)
                fl.addRow("Retenue CNSS annuelle salariale (DT) :", self._sp_irpp_cnss)
                fl.addRow("Avantages en nature annuels (DT) :", self._sp_irpp_av)
                fl.addRow("Revenu net imposable annuel (DT) :", self._sp_irpp_imp)
                fl.addRow("Retenue IRPP annuelle effectuée (DT) :", self._sp_irpp_rs)
                fl.addRow("CSS annuelle retenue (DT) :", self._sp_irpp_css)
                fl.addRow("Montant net annuel servi (DT) :", self._sp_irpp_net)
                vl.addLayout(fl)
                vl.addStretch()

                act_hl = QHBoxLayout()
                btn_one = QPushButton("🖨️ Aperçu & Imprimer Certificat Annuel (Salarié)")
                btn_one.setStyleSheet("background:#1E3A8A;color:white;font-weight:bold;padding:7px 14px;border-radius:5px;")
                btn_one.clicked.connect(self._print_certificat_irpp_one)
                act_hl.addWidget(btn_one)

                btn_all = QPushButton("📚 Lot PDF — Tous les salariés de l'exercice")
                btn_all.setStyleSheet("background:#0F766E;color:white;font-weight:bold;padding:7px 14px;border-radius:5px;")
                btn_all.clicked.connect(self._print_certificat_irpp_all)
                act_hl.addWidget(btn_all)
                act_hl.addStretch()
                vl.addLayout(act_hl)
                return w

            # ── ONGLET 2 : DEMANDE D'IMMATRICULATION CNSS N45 ───────────────
            def _build_tab_immat_cnss(self) -> QWidget:
                outer = QWidget()
                ovl = QVBoxLayout(outer)
                self._lbl_n45_blocked = QLabel("")
                self._lbl_n45_blocked.setWordWrap(True)
                self._lbl_n45_blocked.setStyleSheet(
                    "background:#FEF2F2;border:1px solid #FECACA;border-radius:5px;"
                    "padding:6px 10px;color:#991B1B;font-weight:bold;font-size:9pt;"
                )
                self._lbl_n45_blocked.setVisible(False)
                ovl.addWidget(self._lbl_n45_blocked)
                scroll = QScrollArea()
                scroll.setWidgetResizable(True)
                inner = QWidget()
                fl = QFormLayout(inner)
                fl.setSpacing(5)

                self._n45_lang = QComboBox()
                self._n45_lang.addItem("Français — DEMANDE D'IMMATRICULATION (N45)", userData="fr")
                self._n45_lang.addItem("العربية — مطلب تسجيل عامل أجير (N45)", userData="ar")

                self._n45_regime = QComboBox()
                for code, lbl in CNSS_N45_REGIMES_FR:
                    self._n45_regime.addItem(lbl, userData=code)

                self._n45_rep = QLineEdit(self._soc_info.get("representant_legal", ""))
                self._n45_rep.setPlaceholderText("Nom & prénom du gérant / représentant")
                self._n45_qual = QLineEdit(self._soc_info.get("qualite_representant") or "Gérant")
                self._n45_nom = QLineEdit()
                self._n45_prenom = QLineEdit()
                self._n45_pere = QLineEdit()
                self._n45_gpere = QLineEdit()
                self._n45_nom_mere = QLineEdit()
                self._n45_prenom_mere = QLineEdit()
                self._n45_sexe = QComboBox(); self._n45_sexe.addItems(["Masculin", "Féminin"])
                self._n45_nat = QLineEdit("Tunisienne")
                self._n45_dn = QLineEdit(); self._n45_dn.setPlaceholderText("JJ/MM/AAAA")
                self._n45_ln = QLineEdit()
                self._n45_ec = QComboBox(); self._n45_ec.addItems(["Célibataire", "Marié(e)", "Divorcé(e)", "Veuf(ve)"])
                self._n45_cin = QLineEdit()
                self._n45_type_p = QLineEdit("C.I.N.")
                self._n45_cin_del = QLineEdit(); self._n45_cin_del.setPlaceholderText("JJ/MM/AAAA")
                self._n45_acte_gouv = QLineEdit()
                self._n45_acte_mun = QLineEdit()
                self._n45_acte_arr = QLineEdit()
                self._n45_acte_an = QLineEdit()
                self._n45_acte_num = QLineEdit()
                self._n45_adr = QLineEdit()
                self._n45_loc = QLineEdit()
                self._n45_cp = QLineEdit()
                self._n45_tel = QLineEdit()
                self._n45_email = QLineEdit()
                self._n45_date_entree = QLineEdit(); self._n45_date_entree.setPlaceholderText("JJ/MM/AAAA")
                self._n45_poste = QLineEdit()

                fl.addRow("<b>Langue du formulaire N45 :</b>", self._n45_lang)
                fl.addRow("<b>Catégorie / Régime CNSS :</b>", self._n45_regime)
                fl.addRow("Je soussigné (Employeur) :", self._n45_rep)
                fl.addRow("En qualité de :", self._n45_qual)
                fl.addRow("Employé(e) en qualité de (poste) :", self._n45_poste)
                fl.addRow("Depuis le (date d'effet) :", self._n45_date_entree)
                fl.addRow("Nom de famille * :", self._n45_nom)
                fl.addRow("Prénom * :", self._n45_prenom)
                fl.addRow("Prénom du père :", self._n45_pere)
                fl.addRow("Prénom du grand-père :", self._n45_gpere)
                fl.addRow("Nom de la mère :", self._n45_nom_mere)
                fl.addRow("Prénom de la mère :", self._n45_prenom_mere)
                fl.addRow("Sexe :", self._n45_sexe)
                fl.addRow("Nationalité :", self._n45_nat)
                fl.addRow("Date de naissance :", self._n45_dn)
                fl.addRow("Lieu de naissance :", self._n45_ln)
                fl.addRow("État civil :", self._n45_ec)
                fl.addRow("Pièce d'identité N° :", self._n45_cin)
                fl.addRow("Type pièce :", self._n45_type_p)
                fl.addRow("Délivrée le :", self._n45_cin_del)
                fl.addRow("Acte naissance — Gouvernorat :", self._n45_acte_gouv)
                fl.addRow("Acte naissance — Municipalité :", self._n45_acte_mun)
                fl.addRow("Acte naissance — Arrondissement :", self._n45_acte_arr)
                fl.addRow("Acte naissance — Année :", self._n45_acte_an)
                fl.addRow("Acte naissance — Numéro :", self._n45_acte_num)
                fl.addRow("Adresse du domicile :", self._n45_adr)
                fl.addRow("Localité :", self._n45_loc)
                fl.addRow("Code Postal :", self._n45_cp)
                fl.addRow("N° Téléphone portable :", self._n45_tel)
                fl.addRow("Adresse e-mail :", self._n45_email)

                scroll.setWidget(inner)
                ovl.addWidget(scroll, stretch=1)

                act_hl = QHBoxLayout()
                self._btn_save_n45 = QPushButton("💾 Enregistrer la demande")
                self._btn_save_n45.setStyleSheet("background:#1E3A8A;color:white;font-weight:bold;padding:7px 14px;border-radius:5px;")
                self._btn_save_n45.clicked.connect(lambda: self._save_immat_cnss_to_db(silent=False))
                act_hl.addWidget(self._btn_save_n45)

                self._btn_cnss_n45 = QPushButton("🖨️ Aperçu & Imprimer Formulaire Officiel CNSS N45")
                self._btn_cnss_n45.setStyleSheet("background:#1E8449;color:white;font-weight:bold;padding:7px 14px;border-radius:5px;")
                self._btn_cnss_n45.clicked.connect(self._print_immat_cnss)
                act_hl.addWidget(self._btn_cnss_n45)
                act_hl.addStretch()
                ovl.addLayout(act_hl)
                return outer

            # ── ONGLET 3 : DÉCLARATION DE RECRUTEMENT CNSS AT 18 (MULTI-SALARIÉS)
            def _build_tab_recrutement_at18(self) -> QWidget:
                w = QWidget()
                vl = QVBoxLayout(w)
                vl.setSpacing(8)

                info = QLabel(
                    "<b>Formulaire officiel CNSS AT 18 (A4 Paysage — Loi n° 94-28 du 21/02/1994, délai 48h).</b> "
                    "Ajoutez <b>plusieurs salariés</b> ci-dessous (au-delà de 5 salariés, le PDF génère automatiquement plusieurs feuilles AT 18)."
                )
                info.setWordWrap(True)
                info.setStyleSheet("color:#1E3A8A;font-size:9pt;")
                vl.addWidget(info)

                hdr_fl = QHBoxLayout()
                hdr_fl.addWidget(QLabel("Je soussigné :"))
                self._at18_rep = QLineEdit(self._soc_info.get("representant_legal", ""))
                self._at18_rep.setPlaceholderText("Nom & prénom du gérant")
                hdr_fl.addWidget(self._at18_rep, stretch=1)
                hdr_fl.addWidget(QLabel("En ma qualité de :"))
                self._at18_qual = QLineEdit(self._soc_info.get("qualite_representant") or "Gérant")
                self._at18_qual.setMaximumWidth(160)
                hdr_fl.addWidget(self._at18_qual)
                vl.addLayout(hdr_fl)

                bar = QHBoxLayout()
                btn_pick_multi = QPushButton("👥 Sélectionner plusieurs salariés…")
                btn_pick_multi.setStyleSheet("background:#1E3A8A;color:white;font-weight:bold;padding:5px 10px;border-radius:4px;")
                btn_pick_multi.clicked.connect(self._at18_select_multiple_salaries)
                btn_add_cur = QPushButton("➕ Ajouter le salarié du haut")
                btn_add_cur.clicked.connect(self._at18_add_current_salarie)
                btn_add_blank = QPushButton("📝 Ligne vide")
                btn_add_blank.clicked.connect(self._at18_add_blank_row)
                btn_del_row = QPushButton("🗑️ Retirer la ligne")
                btn_del_row.clicked.connect(self._at18_remove_selected_row)
                btn_clear = QPushButton("🧹 Vider")
                btn_clear.clicked.connect(lambda: self._at18_table.setRowCount(0))
                bar.addWidget(btn_pick_multi)
                bar.addWidget(btn_add_cur)
                bar.addWidget(btn_add_blank)
                bar.addWidget(btn_del_row)
                bar.addWidget(btn_clear)
                bar.addStretch()
                vl.addLayout(bar)

                self._at18_table = QTableWidget(0, 10)
                self._at18_table.setHorizontalHeaderLabels([
                    "Identité complète", "Sexe", "Date naiss.", "N° CIN", "N° CNSS",
                    "Adresse", "Date recrut.", "Statut prof.", "Salaire (DT)", "Par",
                ])
                self._at18_table.horizontalHeader().setStretchLastSection(True)
                vl.addWidget(self._at18_table, stretch=1)

                act_hl = QHBoxLayout()
                btn_at18 = QPushButton("🖨️ Aperçu & Imprimer Formulaire Officiel CNSS AT 18 (Paysage)")
                btn_at18.setStyleSheet("background:#1E8449;color:white;font-weight:bold;padding:7px 14px;border-radius:5px;")
                btn_at18.clicked.connect(self._print_recrutement_at18)
                act_hl.addWidget(btn_at18)
                act_hl.addStretch()
                vl.addLayout(act_hl)
                return w

            # ── ONGLET 4 : ATTESTATION SALAIRES DÉCLARÉS CNSS P 02 ──────────
            def _build_tab_salaires_p02(self) -> QWidget:
                w = QWidget()
                vl = QVBoxLayout(w)
                vl.setSpacing(8)

                info = QLabel(
                    "<b>Formulaire officiel CNSS P 02 (« شهادة في الأجور المصرح بها »).</b> "
                    "Les trimestres sont pré-remplis automatiquement depuis la paie enregistrée (modifiables dans le tableau)."
                )
                info.setWordWrap(True)
                info.setStyleSheet("color:#1E3A8A;font-size:9pt;")
                vl.addWidget(info)

                per_hl = QHBoxLayout()
                per_hl.addWidget(QLabel("Période d'emploi — Du :"))
                self._p02_d1 = QLineEdit(); self._p02_d1.setPlaceholderText("JJ/MM/AAAA"); self._p02_d1.setMaximumWidth(105)
                per_hl.addWidget(self._p02_d1)
                per_hl.addWidget(QLabel("Au :"))
                self._p02_d2 = QLineEdit(date.today().strftime("%d/%m/%Y")); self._p02_d2.setMaximumWidth(105)
                per_hl.addWidget(self._p02_d2)
                btn_reload_p02 = QPushButton("🔄 Charger les trimestres depuis la Paie")
                btn_reload_p02.clicked.connect(self._load_p02_from_paie)
                per_hl.addWidget(btn_reload_p02)
                per_hl.addStretch()
                vl.addLayout(per_hl)

                self._p02_table = QTableWidget(0, 5)
                self._p02_table.setHorizontalHeaderLabels([
                    "Trimestre / Année", "Page", "Ligne", "Identité déclarée", "Salaire brut déclaré (DT)",
                ])
                self._p02_table.horizontalHeader().setStretchLastSection(True)
                vl.addWidget(self._p02_table, stretch=1)

                act_hl = QHBoxLayout()
                btn_p02 = QPushButton("🖨️ Aperçu & Imprimer Formulaire Officiel CNSS P 02")
                btn_p02.setStyleSheet("background:#1E8449;color:white;font-weight:bold;padding:7px 14px;border-radius:5px;")
                btn_p02.clicked.connect(self._print_salaires_p02)
                act_hl.addWidget(btn_p02)
                act_hl.addStretch()
                vl.addLayout(act_hl)
                return w

            # ── ONGLET 5 : ATTESTATION DE TRAVAIL (FR / AR) ─────────────────
            def _build_tab_attestation_travail(self) -> QWidget:
                w = QWidget()
                vl = QVBoxLayout(w)
                vl.setSpacing(8)
                fl = QFormLayout()
                fl.setSpacing(6)

                self._att_lang = QComboBox()
                self._att_lang.addItem("Français — ATTESTATION DE TRAVAIL", userData="fr")
                self._att_lang.addItem("العربية — شهادة عمل", userData="ar")
                self._att_ref = QLineEdit(); self._att_ref.setPlaceholderText("ex: ATT-2026-001 (optionnel)")
                self._att_rep = QLineEdit(self._soc_info.get("representant_legal", ""))
                self._att_rep.setPlaceholderText("Nom & prénom du gérant / représentant légal")
                self._att_qual = QLineEdit(self._soc_info.get("qualite_representant") or "Gérant")
                self._att_civ = QComboBox(); self._att_civ.addItems(["M.", "Mme", "Mlle", "M. / Mme"])
                self._att_poste = QLineEdit()
                self._att_contrat = QComboBox(); self._att_contrat.addItems(["CDI", "CDD", "CIVP", "Karama", "Stage", "Autre"])
                self._att_d1 = QLineEdit(); self._att_d1.setPlaceholderText("JJ/MM/AAAA")
                self._att_d2 = QLineEdit(); self._att_d2.setPlaceholderText("Laisser vide si toujours en poste")
                self._att_chk_sal = QCheckBox("Mentionner le salaire mensuel brut sur l'attestation")
                self._att_brut = self._make_money_spin()

                fl.addRow("<b>Langue :</b>", self._att_lang)
                fl.addRow("Référence :", self._att_ref)
                fl.addRow("Signataire (Employeur) :", self._att_rep)
                fl.addRow("Qualité du signataire :", self._att_qual)
                fl.addRow("Civilité salarié :", self._att_civ)
                fl.addRow("Poste / Fonction :", self._att_poste)
                fl.addRow("Nature du contrat :", self._att_contrat)
                fl.addRow("Date d'entrée :", self._att_d1)
                fl.addRow("Date de sortie (si parti) :", self._att_d2)
                fl.addRow("", self._att_chk_sal)
                fl.addRow("Salaire mensuel brut (DT) :", self._att_brut)
                vl.addLayout(fl)
                vl.addStretch()

                act_hl = QHBoxLayout()
                btn_att = QPushButton("🖨️ Aperçu & Imprimer Attestation de Travail")
                btn_att.setStyleSheet("background:#1E3A8A;color:white;font-weight:bold;padding:7px 14px;border-radius:5px;")
                btn_att.clicked.connect(self._print_attestation_travail)
                act_hl.addWidget(btn_att)
                act_hl.addStretch()
                vl.addLayout(act_hl)
                return w

            @staticmethod
            def _make_money_spin() -> QDoubleSpinBox:
                sp = QDoubleSpinBox()
                sp.setRange(0.0, 999_999_999.0)
                sp.setDecimals(3)
                sp.setSingleStep(10.0)
                sp.wheelEvent = lambda e: e.ignore()  # type: ignore[method-assign]
                return sp

            def _populate_salarie_combo(self, preserve_selection: bool = False) -> None:
                prev_s_idx = self._cb_salarie.currentData() if preserve_selection else None
                only_without_cnss = single_tab and initial_tab == 1
                include_anciens = self._chk_anciens_salaries.isChecked()

                self._cb_salarie.blockSignals(True)
                self._cb_salarie.clear()
                new_cb_idx = -1
                for idx, s in enumerate(self._salaries):
                    if only_without_cnss and (s.get("matricule_cnss") or "").strip():
                        continue
                    is_act = bool(s.get("actif", True))
                    if not include_anciens and not is_act:
                        continue
                    lbl = s["nom_complet"]
                    if s["cin"]:
                        lbl += f" — CIN: {s['cin']}"
                    if s["matricule_cnss"]:
                        lbl += f" — CNSS: {s['matricule_cnss']}"
                    if not is_act:
                        lbl += " [Ancien]"
                    self._cb_salarie.addItem(lbl, userData=idx)
                    if prev_s_idx is not None and idx == prev_s_idx:
                        new_cb_idx = self._cb_salarie.count() - 1

                self._cb_salarie.setCurrentIndex(new_cb_idx)
                le_sal = self._cb_salarie.lineEdit()
                if new_cb_idx < 0 and le_sal is not None:
                    le_sal.clear()
                self._cb_salarie.blockSignals(False)
                if preserve_selection:
                    self._on_salarie_changed(new_cb_idx)

            def _on_completer_activated(self, text: str) -> None:
                idx = self._cb_salarie.findText(text, Qt.MatchFlag.MatchExactly)
                if idx >= 0:
                    self._cb_salarie.setCurrentIndex(idx)

            def _on_salarie_text_edited(self, text: str) -> None:
                if not text.strip():
                    self._cb_salarie.blockSignals(True)
                    self._cb_salarie.setCurrentIndex(-1)
                    self._cb_salarie.blockSignals(False)
                    self._on_salarie_changed(-1)

            def _select_initial_salarie(self) -> None:
                if self._initial_tiers_id is None and not self._initial_salarie_nom:
                    # Champ vide au départ : l'utilisateur recherche ou choisit un salarié
                    self._cb_salarie.setCurrentIndex(-1)
                    le_sal = self._cb_salarie.lineEdit()
                    if le_sal is not None:
                        le_sal.clear()
                    self._on_salarie_changed(-1)
                    return

                def _find_in_combo() -> int:
                    for cb_i in range(self._cb_salarie.count()):
                        s_idx = self._cb_salarie.itemData(cb_i)
                        if not isinstance(s_idx, int) or not (0 <= s_idx < len(self._salaries)):
                            continue
                        s = self._salaries[s_idx]
                        if self._initial_tiers_id is not None and s.get("tiers_id") == self._initial_tiers_id:
                            return cb_i
                        if self._initial_salarie_nom and s.get("nom_complet", "").strip().upper() == self._initial_salarie_nom.strip().upper():
                            return cb_i
                    return -1

                target_cb = _find_in_combo()
                if target_cb < 0 and not self._chk_anciens_salaries.isChecked():
                    # Si le salarié ciblé est un ancien salarié, activer automatiquement l'option
                    self._chk_anciens_salaries.setChecked(True)
                    target_cb = _find_in_combo()
                if target_cb >= 0:
                    self._cb_salarie.setCurrentIndex(target_cb)
                    self._on_salarie_changed(target_cb)
                else:
                    self._cb_salarie.setCurrentIndex(-1)
                    le_sal = self._cb_salarie.lineEdit()
                    if le_sal is not None:
                        le_sal.clear()
                    self._on_salarie_changed(-1)

            def _current_salarie(self) -> Dict[str, Any]:
                idx = self._cb_salarie.currentData()
                if isinstance(idx, int) and 0 <= idx < len(self._salaries):
                    return self._salaries[idx]
                return {}

            def _on_salarie_changed(self, _idx: int) -> None:
                s = self._current_salarie()
                nom, prenom = _split_nom_prenom(s.get("nom_complet", ""))
                dn_str = _fmt_date(s.get("date_naissance"), "")
                de_str = _fmt_date(s.get("date_entree"), "")
                ec_idx = 1 if s.get("chef_famille") else 0

                # Règle métier : la demande d'immatriculation CNSS N45 n'est accessible que si le matricule CNSS est vide
                has_cnss = bool((s.get("matricule_cnss") or "").strip())
                self._btn_cnss_n45.setEnabled(not has_cnss)
                self._btn_save_n45.setEnabled(not has_cnss)
                if has_cnss:
                    self._lbl_n45_blocked.setText(
                        f"⚠️ Ce salarié dispose déjà d'un matricule CNSS ({s.get('matricule_cnss')}). "
                        "La demande d'immatriculation CNSS (N45) n'est accessible que pour les salariés sans matricule CNSS."
                    )
                    self._lbl_n45_blocked.setVisible(True)
                    if not single_tab:
                        self._tabs.setTabEnabled(1, False)
                        if self._tabs.currentIndex() == 1:
                            self._tabs.setCurrentIndex(0)
                else:
                    self._lbl_n45_blocked.setVisible(False)
                    if not single_tab:
                        self._tabs.setTabEnabled(1, True)

                # Pré-remplir N45 (reprend les données enregistrées dans cnss_immat_json si présentes)
                im = s.get("cnss_immat") or {}
                idx_reg = self._n45_regime.findData(im.get("regime_cnss") or "non_agricole")
                if idx_reg >= 0:
                    self._n45_regime.setCurrentIndex(idx_reg)
                self._n45_rep.setText(im.get("representant_legal") or self._soc_info.get("representant_legal", ""))
                self._n45_qual.setText(im.get("qualite_representant") or self._soc_info.get("qualite_representant") or "Gérant")
                self._n45_nom.setText(im.get("nom") or nom)
                self._n45_prenom.setText(im.get("prenom") or prenom)
                self._n45_pere.setText(im.get("nom_pere", ""))
                self._n45_gpere.setText(im.get("prenom_grand_pere", ""))
                self._n45_nom_mere.setText(im.get("nom_mere", ""))
                self._n45_prenom_mere.setText(im.get("prenom_mere", ""))
                if im.get("sexe"):
                    self._n45_sexe.setCurrentText(str(im["sexe"]))
                self._n45_nat.setText(im.get("nationalite") or "Tunisienne")
                self._n45_dn.setText(im.get("date_naissance") or dn_str)
                self._n45_ln.setText(im.get("lieu_naissance", ""))
                if im.get("etat_civil"):
                    self._n45_ec.setCurrentText(str(im["etat_civil"]))
                else:
                    self._n45_ec.setCurrentIndex(ec_idx)
                self._n45_cin.setText(im.get("cin") or s.get("cin", ""))
                self._n45_type_p.setText(im.get("type_piece") or "C.I.N.")
                self._n45_cin_del.setText(im.get("cin_delivrance", ""))
                self._n45_acte_gouv.setText(im.get("acte_gouvernorat", ""))
                self._n45_acte_mun.setText(im.get("acte_municipalite", ""))
                self._n45_acte_arr.setText(im.get("acte_arrondissement", ""))
                self._n45_acte_an.setText(im.get("acte_annee", ""))
                self._n45_acte_num.setText(im.get("acte_numero", ""))
                self._n45_adr.setText(im.get("adresse") or s.get("adresse", ""))
                self._n45_loc.setText(im.get("localite", ""))
                self._n45_cp.setText(im.get("code_postal", ""))
                self._n45_tel.setText(im.get("telephone") or s.get("telephone", ""))
                self._n45_email.setText(im.get("email") or s.get("email", ""))
                self._n45_date_entree.setText(im.get("date_entree") or de_str)
                self._n45_poste.setText(im.get("poste") or s.get("poste", ""))

                # Pré-remplir AT 18 uniquement si le tableau est encore vide (ne jamais écraser une liste multi-salariés)
                if self._at18_table.rowCount() == 0 and s:
                    self._at18_append_salarie(s)

                # Pré-remplir Attestation de Travail
                self._att_poste.setText(s.get("poste", ""))
                self._att_d1.setText(de_str)
                self._att_d2.setText(_fmt_date(s.get("date_sortie"), ""))
                self._att_brut.setValue(float(s.get("salaire_brut") or 0.0))

                # Pré-remplir P 02
                self._p02_d1.setText(de_str)
                if s.get("date_sortie"):
                    self._p02_d2.setText(_fmt_date(s.get("date_sortie")))
                else:
                    self._p02_d2.setText(date.today().strftime("%d/%m/%Y"))
                self._load_p02_from_paie()
                self._load_irpp_from_paie()

            def _at18_append_salarie(self, s: Dict[str, Any]) -> None:
                r = self._at18_table.rowCount()
                self._at18_table.insertRow(r)
                vals = [
                    s.get("nom_complet", ""),
                    "M",
                    _fmt_date(s.get("date_naissance"), ""),
                    s.get("cin", ""),
                    s.get("matricule_cnss", ""),
                    s.get("adresse", ""),
                    _fmt_date(s.get("date_entree"), ""),
                    "Permanent",
                    f"{float(s.get('salaire_brut') or 0.0):.3f}",
                    "Mois",
                ]
                for c_i, v in enumerate(vals):
                    self._at18_table.setItem(r, c_i, QTableWidgetItem(v))

            def _at18_add_current_salarie(self) -> None:
                s = self._current_salarie()
                if not s:
                    return
                self._at18_append_salarie(s)

            def _at18_add_blank_row(self) -> None:
                r = self._at18_table.rowCount()
                self._at18_table.insertRow(r)
                defaults = ["", "M", "", "", "", "", date.today().strftime("%d/%m/%Y"), "Permanent", "0.000", "Mois"]
                for c_i, v in enumerate(defaults):
                    self._at18_table.setItem(r, c_i, QTableWidgetItem(v))

            def _at18_remove_selected_row(self) -> None:
                r = self._at18_table.currentRow()
                if r >= 0:
                    self._at18_table.removeRow(r)

            def _at18_select_multiple_salaries(self) -> None:
                """Ouvre un sélecteur multi-salariés (cases à cocher) pour remplir AT 18 en un clic."""
                if not self._salaries:
                    styled_warning(self, "Aucun salarié", "Aucun salarié enregistré pour cette société.")
                    return
                from PySide6.QtWidgets import QListWidget, QListWidgetItem
                dlg = QDialog(self)
                dlg.setWindowTitle("Sélectionner les salariés à déclarer (AT 18)")
                dlg.resize(520, 440)
                dvl = QVBoxLayout(dlg)

                hl_top = QHBoxLayout()
                ed_filter = QLineEdit()
                ed_filter.setPlaceholderText("🔍 Filtrer par nom, CIN ou date d'entrée…")
                ed_filter.setClearButtonEnabled(True)
                chk_anc = QCheckBox("Anciens salariés")
                chk_anc.setChecked(self._chk_anciens_salaries.isChecked())
                hl_top.addWidget(ed_filter, stretch=1)
                hl_top.addWidget(chk_anc)
                dvl.addLayout(hl_top)

                lst = QListWidget()
                existing_noms: set[str] = set()
                for r in range(self._at18_table.rowCount()):
                    it_r = self._at18_table.item(r, 0)
                    if it_r is not None:
                        existing_noms.add(it_r.text().strip().upper())
                for idx, s in enumerate(self._salaries):
                    de = _fmt_date(s.get("date_entree"), "—")
                    is_act = bool(s.get("actif", True))
                    lbl = f"{s['nom_complet']}  |  CIN: {s.get('cin') or '—'}  |  Entrée: {de}"
                    if not is_act:
                        lbl += "  [Ancien]"
                    it = QListWidgetItem(lbl)
                    it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    it.setCheckState(
                        Qt.CheckState.Checked if s["nom_complet"].strip().upper() in existing_noms else Qt.CheckState.Unchecked
                    )
                    it.setData(Qt.ItemDataRole.UserRole, idx)
                    lst.addItem(it)
                dvl.addWidget(lst, stretch=1)

                def _apply_filter(_txt: str = "") -> None:
                    q = ed_filter.text().strip().lower()
                    inc_anc = chk_anc.isChecked()
                    for i in range(lst.count()):
                        it_i = lst.item(i)
                        if it_i is not None:
                            s_idx = it_i.data(Qt.ItemDataRole.UserRole)
                            is_act_i = bool(self._salaries[s_idx].get("actif", True)) if isinstance(s_idx, int) else True
                            hide_anc = (not inc_anc) and (not is_act_i)
                            hide_txt = bool(q) and q not in it_i.text().lower()
                            it_i.setHidden(hide_anc or hide_txt)

                ed_filter.textChanged.connect(_apply_filter)
                chk_anc.toggled.connect(lambda _c: _apply_filter())
                _apply_filter()

                def _set_all_visible(state: Qt.CheckState) -> None:
                    for i in range(lst.count()):
                        it_i = lst.item(i)
                        if it_i is not None and not it_i.isHidden():
                            it_i.setCheckState(state)

                hl_sel = QHBoxLayout()
                b_all = QPushButton("Tout cocher")
                b_all.clicked.connect(lambda: _set_all_visible(Qt.CheckState.Checked))
                b_none = QPushButton("Tout décocher")
                b_none.clicked.connect(lambda: _set_all_visible(Qt.CheckState.Unchecked))
                hl_sel.addWidget(b_all); hl_sel.addWidget(b_none); hl_sel.addStretch()
                b_ok = QPushButton("✅ Valider la sélection")
                b_ok.setStyleSheet("background:#1E8449;color:white;font-weight:bold;padding:5px 12px;border-radius:4px;")
                b_ok.clicked.connect(dlg.accept)
                b_ca = QPushButton("Annuler")
                b_ca.clicked.connect(dlg.reject)
                hl_sel.addWidget(b_ok); hl_sel.addWidget(b_ca)
                dvl.addLayout(hl_sel)

                if dlg.exec() == QDialog.DialogCode.Accepted:
                    self._at18_table.setRowCount(0)
                    for i in range(lst.count()):
                        it_i = lst.item(i)
                        if it_i is not None and it_i.checkState() == Qt.CheckState.Checked:
                            s_idx = it_i.data(Qt.ItemDataRole.UserRole)
                            if isinstance(s_idx, int) and 0 <= s_idx < len(self._salaries):
                                self._at18_append_salarie(self._salaries[s_idx])

            def _load_p02_from_paie(self) -> None:
                s = self._current_salarie()
                self._p02_table.setRowCount(0)
                if not s:
                    return
                session = self.db_manager.get_session()
                if not session:
                    return
                try:
                    rows = aggreger_salaires_trimestriels_cnss(
                        session, self.societe_id,
                        tiers_id=s.get("tiers_id"), cin=s.get("cin"), salarie_nom=s.get("nom_complet"),
                    )
                finally:
                    session.close()
                for tr in rows[-12:]:
                    r = self._p02_table.rowCount()
                    self._p02_table.insertRow(r)
                    self._p02_table.setItem(r, 0, QTableWidgetItem(tr["trimestre_label"]))
                    self._p02_table.setItem(r, 1, QTableWidgetItem(tr["page"]))
                    self._p02_table.setItem(r, 2, QTableWidgetItem(tr["ligne"]))
                    self._p02_table.setItem(r, 3, QTableWidgetItem(tr["identite"]))
                    self._p02_table.setItem(r, 4, QTableWidgetItem(f"{tr['salaire_brut']:.3f}"))

            def _load_irpp_from_paie(self) -> None:
                s = self._current_salarie()
                an = self._sp_irpp_annee.value()
                self._ed_irpp_num.setText(f"IRPP-{an}-{(self._cb_salarie.currentIndex() + 1):03d}")
                if not s:
                    self._last_detail_mensuel = []
                    self._last_nb_mois = 0
                    self._lbl_irpp_info.setText("Aucun salarié sélectionné — saisie manuelle.")
                    return

                session = self.db_manager.get_session()
                if not session:
                    return
                try:
                    agg = aggreger_paie_salarie_pour_certificat(
                        session, self.societe_id, an, 1, 12,
                        tiers_id=s.get("tiers_id"), cin=s.get("cin"), salarie_nom=s.get("nom_complet"),
                    )
                finally:
                    session.close()

                self._sp_irpp_brut.setValue(agg["salaire_brut"])
                if hasattr(self, "_sp_irpp_av"):
                    self._sp_irpp_av.setValue(0.0)
                self._sp_irpp_cnss.setValue(agg["retenue_cnss"])
                self._sp_irpp_imp.setValue(agg["salaire_imposable"])
                self._sp_irpp_rs.setValue(agg["rs_irpp"])
                self._sp_irpp_css.setValue(agg["css_salarie"])
                self._sp_irpp_net.setValue(agg["net_a_payer"])
                self._last_detail_mensuel = agg["detail_mensuel"]
                self._last_nb_mois = agg["nb_mois"]
                if agg["nb_mois"] > 0:
                    self._lbl_irpp_info.setText(
                        f"✅ Cumul annuel {an} chargé ({agg['nb_mois']} bulletin(s) de paie agrégé(s))."
                    )
                else:
                    self._lbl_irpp_info.setText(
                        f"ℹ️ Aucun bulletin de paie trouvé pour ce salarié sur l'exercice {an} (saisie manuelle possible)."
                    )

            def _build_irpp_payload(self, s: Dict[str, Any], agg: Optional[Dict[str, Any]] = None, num_cert: str = "") -> Dict[str, Any]:
                an = self._sp_irpp_annee.value()
                if agg is None:
                    brut, cnss, av = self._sp_irpp_brut.value(), self._sp_irpp_cnss.value(), self._sp_irpp_av.value()
                    imp, rs, css, net = self._sp_irpp_imp.value(), self._sp_irpp_rs.value(), self._sp_irpp_css.value(), self._sp_irpp_net.value()
                    detail_m, nb_m = self._last_detail_mensuel, self._last_nb_mois
                else:
                    brut, cnss, av = agg["salaire_brut"], agg["retenue_cnss"], 0.0
                    imp, rs, css, net = agg["salaire_imposable"], agg["rs_irpp"], agg["css_salarie"], agg["net_a_payer"]
                    detail_m, nb_m = agg["detail_mensuel"], agg["nb_mois"]

                return {
                    "annee": an,
                    "num_certificat": num_cert or self._ed_irpp_num.text().strip() or f"IRPP-{an}-001",
                    "employeur_nom": self._soc_info.get("nom", ""),
                    "employeur_mf": self._soc_info.get("mf", ""),
                    "employeur_cnss": self._soc_info.get("cnss", ""),
                    "employeur_activite": self._soc_info.get("activite", ""),
                    "employeur_adresse": self._soc_info.get("adresse", ""),
                    "employeur_ville": self._soc_info.get("ville", "Tunis"),
                    "salarie_nom": s.get("nom_complet", ""), "salarie_cin": s.get("cin", ""),
                    "salarie_cnss": s.get("matricule_cnss", ""),
                    "salarie_date_naissance": s.get("date_naissance"),
                    "salarie_date_entree": s.get("date_entree"),
                    "salarie_poste": s.get("poste", ""), "salarie_adresse": s.get("adresse", ""),
                    "chef_famille": s.get("chef_famille", False), "nb_enfants": s.get("nb_enfants", 0),
                    "nb_enfants_etudiants": s.get("nb_enfants_etudiants", 0),
                    "nb_enfants_handicapes": s.get("nb_enfants_handicapes", 0),
                    "parents_charge": s.get("parents_charge", 0),
                    "salaire_brut": brut, "retenue_cnss": cnss, "avantages_nature": av,
                    "salaire_imposable": imp, "rs_irpp": rs, "css_salarie": css, "net_a_payer": net,
                    "nb_mois": nb_m, "detail_mensuel": detail_m,
                    "inclure_ventilation": False,
                    "lieu_edition": self._ed_lieu.text().strip() or "Tunis",
                    "date_edition": self._ed_date_ed.text().strip() or date.today().strftime("%d/%m/%Y"),
                }

            def _print_certificat_irpp_one(self) -> None:
                s = self._current_salarie()
                payload = self._build_irpp_payload(s)
                if not payload["salarie_nom"]:
                    styled_warning(self, "Salarié manquant", "Sélectionnez un salarié.")
                    return
                try:
                    tmp = os.path.join(tempfile.gettempdir(), f"certificat_irpp_{payload['annee']}.pdf")
                    generer_certificat_retenue_irpp_pdf(tmp, payload)
                    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", payload["salarie_nom"]).strip("_") or "salarie"
                    afficher_apercu_pdf(
                        self, tmp,
                        default_filename=f"Certificat_IRPP_{slug}_{payload['annee']}.pdf",
                        title=f"Certificat de Retenue IRPP — {payload['salarie_nom']} ({payload['annee']})",
                    )
                except Exception as e:
                    logger.error(f"_print_certificat_irpp_one: {e}", exc_info=True)
                    styled_critical(self, "Erreur PDF", f"Impossible de générer le certificat IRPP :\n{e}")

            def _print_certificat_irpp_all(self) -> None:
                an = self._sp_irpp_annee.value()
                if not self._salaries:
                    styled_warning(self, "Aucun salarié", "Aucun salarié trouvé pour cette société.")
                    return
                session = self.db_manager.get_session()
                if not session:
                    return
                items: List[Dict[str, Any]] = []
                try:
                    for idx, s in enumerate(self._salaries, start=1):
                        agg = aggreger_paie_salarie_pour_certificat(
                            session, self.societe_id, an, 1, 12,
                            tiers_id=s.get("tiers_id"), cin=s.get("cin"), salarie_nom=s.get("nom_complet"),
                        )
                        if agg["nb_mois"] > 0:
                            items.append(self._build_irpp_payload(s, agg=agg, num_cert=f"IRPP-{an}-{idx:03d}"))
                finally:
                    session.close()
                if not items:
                    styled_warning(self, "Aucune paie", f"Aucun bulletin de paie trouvé sur l'exercice {an}.")
                    return
                try:
                    tmp = os.path.join(tempfile.gettempdir(), f"lot_certificats_irpp_{an}.pdf")
                    generer_lot_certificats_irpp_pdf(tmp, items)
                    afficher_apercu_pdf(
                        self, tmp,
                        default_filename=f"Certificats_IRPP_Lot_{an}.pdf",
                        title=f"Lot Certificats IRPP ({len(items)} salarié(s)) — {an}",
                    )
                except Exception as e:
                    logger.error(f"_print_certificat_irpp_all: {e}", exc_info=True)
                    styled_critical(self, "Erreur PDF", f"Impossible de générer le lot de certificats :\n{e}")

            def _collect_n45_payload(self) -> Dict[str, Any]:
                lang = str(self._n45_lang.currentData() or "fr")
                return {
                    "langue": lang,
                    "regime_cnss": str(self._n45_regime.currentData() or "non_agricole"),
                    "employeur_nom": self._soc_info.get("nom", ""),
                    "employeur_cnss": self._soc_info.get("cnss", ""),
                    "employeur_adresse": self._soc_info.get("adresse", ""),
                    "employeur_email": self._soc_info.get("email", ""),
                    "employeur_tel": self._soc_info.get("tel", ""),
                    "employeur_ville": self._soc_info.get("ville", "Tunis"),
                    "representant_legal": self._n45_rep.text().strip(),
                    "qualite_representant": self._n45_qual.text().strip(),
                    "nom": self._n45_nom.text().strip(),
                    "prenom": self._n45_prenom.text().strip(),
                    "nom_pere": self._n45_pere.text().strip(),
                    "prenom_grand_pere": self._n45_gpere.text().strip(),
                    "nom_mere": self._n45_nom_mere.text().strip(),
                    "prenom_mere": self._n45_prenom_mere.text().strip(),
                    "sexe": self._n45_sexe.currentText(),
                    "nationalite": self._n45_nat.text().strip(),
                    "date_naissance": self._n45_dn.text().strip(),
                    "lieu_naissance": self._n45_ln.text().strip(),
                    "etat_civil": self._n45_ec.currentText(),
                    "cin": self._n45_cin.text().strip(),
                    "type_piece": self._n45_type_p.text().strip(),
                    "cin_delivrance": self._n45_cin_del.text().strip(),
                    "acte_gouvernorat": self._n45_acte_gouv.text().strip(),
                    "acte_municipalite": self._n45_acte_mun.text().strip(),
                    "acte_arrondissement": self._n45_acte_arr.text().strip(),
                    "acte_annee": self._n45_acte_an.text().strip(),
                    "acte_numero": self._n45_acte_num.text().strip(),
                    "adresse": self._n45_adr.text().strip(),
                    "localite": self._n45_loc.text().strip(),
                    "code_postal": self._n45_cp.text().strip(),
                    "telephone": self._n45_tel.text().strip(),
                    "email": self._n45_email.text().strip(),
                    "date_entree": self._n45_date_entree.text().strip(),
                    "poste": self._n45_poste.text().strip(),
                    "lieu_edition": self._ed_lieu.text().strip() or "Tunis",
                    "date_edition": self._ed_date_ed.text().strip() or date.today().strftime("%d/%m/%Y"),
                }

            def _save_immat_cnss_to_db(self, silent: bool = False) -> bool:
                """Enregistre les données de la Demande d'Immatriculation CNSS (N45) sur la fiche salarié (Tiers)."""
                import json as _json
                from compat_bridge import get_current_user, require_write
                from permissions_manager import can_write as _can_write_n45
                if silent:
                    if not _can_write_n45(get_current_user()):
                        return False
                elif not require_write(self):
                    return False
                from msgbox_qt import styled_info
                from models import Tiers, TypeTiers

                payload = self._collect_n45_payload()
                if not payload["nom"]:
                    if not silent:
                        styled_warning(self, "Champ requis", "Saisissez au moins le nom de famille du travailleur.")
                    return False

                def _parse_d(txt: str) -> Optional[date]:
                    t = (txt or "").strip()
                    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
                        try:
                            return datetime.strptime(t[:10], fmt).date()
                        except ValueError:
                            pass
                    return None

                s = self._current_salarie()
                tiers_id = s.get("tiers_id") if s else None
                session = self.db_manager.get_session()
                if not session:
                    return False
                try:
                    t_row = session.query(Tiers).filter_by(id=tiers_id).first() if tiers_id is not None else None
                    if t_row is None and payload["cin"]:
                        t_row = (
                            session.query(Tiers)
                            .filter(Tiers.cin == payload["cin"], Tiers.salarie_societe_id == self.societe_id)
                            .first()
                        )
                    if t_row is None and payload["cin"]:
                        from models import associate_tiers_to_societe, find_existing_tiers
                        t_row = find_existing_tiers(session, cin=payload["cin"])
                        if t_row is not None:
                            associate_tiers_to_societe(session, t_row, self.societe_id)
                            t_row.is_salarie = True
                            t_row.salarie_societe_id = self.societe_id
                    if t_row is None:
                        t_row = Tiers(
                            societe_id=self.societe_id,
                            salarie_societe_id=self.societe_id,
                            type_tiers=TypeTiers.SALARIE,
                            is_salarie=True,
                            salarie_actif=True,
                            nom=f"{payload['nom']} {payload['prenom']}".strip(),
                        )
                        session.add(t_row)

                    t_obj: Any = t_row
                    full_nom = f"{payload['nom']} {payload['prenom']}".strip()
                    if full_nom:
                        t_obj.nom = full_nom
                    if payload["cin"]:
                        t_obj.cin = payload["cin"]
                    dn_parsed = _parse_d(payload["date_naissance"])
                    if dn_parsed:
                        t_obj.date_naissance = dn_parsed
                    de_parsed = _parse_d(payload["date_entree"])
                    if de_parsed:
                        t_obj.date_entree = de_parsed
                    if payload["adresse"]:
                        t_obj.adresse = payload["adresse"]
                    if payload["telephone"]:
                        t_obj.telephone = payload["telephone"]
                    if payload["email"]:
                        t_obj.email = payload["email"]
                    if payload["poste"]:
                        t_obj.poste_salarie = payload["poste"]
                    t_obj.cnss_immat_json = _json.dumps(payload, ensure_ascii=False)
                    session.commit()
                    saved_tid = int(t_obj.id)
                except Exception as e:
                    session.rollback()
                    logger.error(f"_save_immat_cnss_to_db: {e}", exc_info=True)
                    if not silent:
                        styled_critical(self, "Erreur d'enregistrement", f"Impossible d'enregistrer la demande :\n{e}")
                    return False
                finally:
                    session.close()

                # Mettre à jour le cache mémoire du salarié sélectionné
                if s:
                    s["tiers_id"] = saved_tid
                    s["cnss_immat"] = payload
                    if full_nom:
                        s["nom_complet"] = full_nom
                    if payload["cin"]:
                        s["cin"] = payload["cin"]
                    if payload["poste"]:
                        s["poste"] = payload["poste"]
                    if payload["adresse"]:
                        s["adresse"] = payload["adresse"]
                    if payload["telephone"]:
                        s["telephone"] = payload["telephone"]
                    if payload["email"]:
                        s["email"] = payload["email"]
                    if dn_parsed:
                        s["date_naissance"] = dn_parsed
                    if de_parsed:
                        s["date_entree"] = de_parsed
                if not silent:
                    styled_info(
                        self,
                        "Demande enregistrée ✅",
                        f"Les données de la demande d'immatriculation CNSS (N45) de {payload['nom']} {payload['prenom']} ont été enregistrées.",
                    )
                return True

            def _print_immat_cnss(self) -> None:
                if not self._n45_nom.text().strip():
                    styled_warning(self, "Champ requis", "Saisissez au moins le nom de famille du travailleur.")
                    return
                self._save_immat_cnss_to_db(silent=True)
                payload = self._collect_n45_payload()
                lang = payload["langue"]
                try:
                    tmp = os.path.join(tempfile.gettempdir(), f"cnss_N45_{lang}.pdf")
                    generer_demande_immatriculation_cnss_pdf(tmp, payload, langue=lang)
                    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", f"{payload['nom']}_{payload['prenom']}").strip("_") or "salarie"
                    afficher_apercu_pdf(
                        self, tmp,
                        default_filename=f"CNSS_N45_{lang.upper()}_{slug}.pdf",
                        title=f"Formulaire Officiel CNSS N45 ({lang.upper()}) — {payload['nom']} {payload['prenom']}",
                    )
                except Exception as e:
                    logger.error(f"_print_immat_cnss: {e}", exc_info=True)
                    styled_critical(self, "Erreur PDF", f"Impossible de générer le formulaire N45 :\n{e}")

            def _print_recrutement_at18(self) -> None:
                employes: List[Dict[str, Any]] = []
                for r in range(self._at18_table.rowCount()):
                    def _cell(ci: int) -> str:
                        it = self._at18_table.item(r, ci)
                        return it.text().strip() if it else ""
                    ident = _cell(0)
                    if not ident:
                        continue
                    try:
                        sal_v = float(_cell(8).replace(" ", "").replace(",", ".") or 0.0)
                    except ValueError:
                        sal_v = 0.0
                    employes.append({
                        "identite": ident,
                        "sexe": _cell(1) or "M",
                        "date_naissance": _cell(2),
                        "cin": _cell(3),
                        "matricule_cnss": _cell(4),
                        "adresse": _cell(5),
                        "date_recrutement": _cell(6),
                        "statut_prof": _cell(7) or "Permanent",
                        "salaire_montant": sal_v,
                        "salaire_par": _cell(9) or "Mois",
                    })
                if not employes:
                    styled_warning(self, "Liste vide", "Ajoutez au moins un salarié dans le tableau AT 18.")
                    return
                payload = {
                    "employeur_nom": self._soc_info.get("nom", ""),
                    "employeur_cnss": self._soc_info.get("cnss", ""),
                    "employeur_adresse": self._soc_info.get("adresse", ""),
                    "employeur_cp": self._soc_info.get("cp", ""),
                    "employeur_tel": self._soc_info.get("tel", ""),
                    "employeur_ville": self._soc_info.get("ville", "Tunis"),
                    "representant_legal": self._at18_rep.text().strip(),
                    "qualite_representant": self._at18_qual.text().strip(),
                    "employes": employes,
                    "lieu_edition": self._ed_lieu.text().strip() or "Tunis",
                    "date_edition": self._ed_date_ed.text().strip() or date.today().strftime("%d/%m/%Y"),
                }
                try:
                    tmp = os.path.join(tempfile.gettempdir(), "cnss_AT18.pdf")
                    generer_declaration_recrutement_pdf(tmp, payload)
                    afficher_apercu_pdf(
                        self, tmp,
                        default_filename=f"CNSS_AT18_Recrutement_{date.today().strftime('%Y%m%d')}.pdf",
                        title=f"Formulaire Officiel CNSS AT 18 ({len(employes)} employé(s))",
                        landscape_mode=True,
                    )
                except Exception as e:
                    logger.error(f"_print_recrutement_at18: {e}", exc_info=True)
                    styled_critical(self, "Erreur PDF", f"Impossible de générer le formulaire AT 18 :\n{e}")

            def _print_salaires_p02(self) -> None:
                s = self._current_salarie()
                if not s:
                    styled_warning(self, "Salarié manquant", "Sélectionnez un salarié.")
                    return
                trimestres: List[Dict[str, Any]] = []
                for r in range(min(12, self._p02_table.rowCount())):
                    def _c(ci: int) -> str:
                        it = self._p02_table.item(r, ci)
                        return it.text().strip() if it else ""
                    lbl = _c(0)
                    if not lbl:
                        continue
                    try:
                        sb = float(_c(4).replace(" ", "").replace(",", ".") or 0.0)
                    except ValueError:
                        sb = 0.0
                    trimestres.append({
                        "trimestre_label": lbl,
                        "page": _c(1),
                        "ligne": _c(2),
                        "identite": _c(3) or s.get("nom_complet", ""),
                        "salaire_brut": sb,
                    })
                payload = {
                    "employeur_nom": self._soc_info.get("nom", ""),
                    "employeur_cnss": self._soc_info.get("cnss", ""),
                    "employeur_ville": self._soc_info.get("ville", "Tunis"),
                    "salarie_nom": s.get("nom_complet", ""),
                    "salarie_cnss": s.get("matricule_cnss", ""),
                    "date_debut": self._p02_d1.text().strip(),
                    "date_fin": self._p02_d2.text().strip(),
                    "trimestres": trimestres,
                    "lieu_edition": self._ed_lieu.text().strip() or "Tunis",
                    "date_edition": self._ed_date_ed.text().strip() or date.today().strftime("%d/%m/%Y"),
                }
                try:
                    tmp = os.path.join(tempfile.gettempdir(), "cnss_P02.pdf")
                    generer_attestation_salaires_cnss_pdf(tmp, payload)
                    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", s.get("nom_complet", "salarie")).strip("_") or "salarie"
                    afficher_apercu_pdf(
                        self, tmp,
                        default_filename=f"CNSS_P02_Salaires_{slug}.pdf",
                        title=f"Formulaire Officiel CNSS P 02 — {s.get('nom_complet', '')}",
                    )
                except Exception as e:
                    logger.error(f"_print_salaires_p02: {e}", exc_info=True)
                    styled_critical(self, "Erreur PDF", f"Impossible de générer le formulaire P 02 :\n{e}")

            def _print_attestation_travail(self) -> None:
                s = self._current_salarie()
                if not s:
                    styled_warning(self, "Salarié manquant", "Sélectionnez un salarié.")
                    return
                lang = str(self._att_lang.currentData() or "fr")
                payload = {
                    "langue": lang,
                    "reference": self._att_ref.text().strip(),
                    "employeur_nom": self._soc_info.get("nom", ""),
                    "employeur_mf": self._soc_info.get("mf", ""),
                    "employeur_cnss": self._soc_info.get("cnss", ""),
                    "employeur_activite": self._soc_info.get("activite", ""),
                    "employeur_adresse": self._soc_info.get("adresse", ""),
                    "employeur_ville": self._soc_info.get("ville", "Tunis"),
                    "employeur_tel": self._soc_info.get("tel", ""),
                    "employeur_email": self._soc_info.get("email", ""),
                    "representant_legal": self._att_rep.text().strip(),
                    "qualite_representant": self._att_qual.text().strip(),
                    "civilite": self._att_civ.currentText(),
                    "salarie_nom": s.get("nom_complet", ""),
                    "cin": s.get("cin", ""),
                    "matricule_cnss": s.get("matricule_cnss", ""),
                    "date_naissance": s.get("date_naissance"),
                    "adresse": s.get("adresse", ""),
                    "poste": self._att_poste.text().strip() or s.get("poste", ""),
                    "nature_contrat": self._att_contrat.currentText(),
                    "date_entree": self._att_d1.text().strip(),
                    "date_sortie": self._att_d2.text().strip(),
                    "inclure_salaire": self._att_chk_sal.isChecked(),
                    "salaire_brut": self._att_brut.value(),
                    "lieu_edition": self._ed_lieu.text().strip() or "Tunis",
                    "date_edition": self._ed_date_ed.text().strip() or date.today().strftime("%d/%m/%Y"),
                }
                try:
                    tmp = os.path.join(tempfile.gettempdir(), f"attestation_travail_{lang}.pdf")
                    generer_attestation_travail_pdf(tmp, payload, langue=lang)
                    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", s.get("nom_complet", "salarie")).strip("_") or "salarie"
                    afficher_apercu_pdf(
                        self, tmp,
                        default_filename=f"Attestation_Travail_{slug}.pdf",
                        title=f"Attestation de Travail ({lang.upper()}) — {s.get('nom_complet', '')}",
                    )
                except Exception as e:
                    logger.error(f"_print_attestation_travail: {e}", exc_info=True)
                    styled_critical(self, "Erreur PDF", f"Impossible de générer l'attestation de travail :\n{e}")

        return _Dialog()
