# -*- coding: utf-8 -*-
"""
cnss_trimestrielle_dialog_qt.py
===============================
Module complet de Déclaration Trimestrielle des Salaires CNSS (Tunisie) :
  1. Mode Manuel (Imprimé officiel papier / PDF) :
     - Bordereau récapitulatif trimestriel de déclaration et de paiement CNSS
       (Salarié + Patronale + Accident de Travail, total en chiffres et en lettres).
     - État nominatif des salaires (Modèle I16) paginé à 12 salariés par page,
       avec sous-total par page, report et total général.
     - Saisie manuelle complète possible (ajout/modification/suppression de lignes)
       en plus du chargement automatique depuis la Paie mensuelle des 3 mois.
  2. Mode Support Magnétique (CD / e-CNSS) :
     - Génération du fichier texte plat officiel CNSS « DS » à longueur fixe
       strictement égale à 122 caractères par ligne (CRLF, ASCII majuscules sans accents) :
         Pos   1-  8 ( 8) : N° Affiliation Employeur (sans clé)
         Pos   9- 10 ( 2) : Clé Employeur
         Pos  11- 14 ( 4) : Code Exploitation (ex. 0000)
         Pos  15- 15 ( 1) : Trimestre (1..4)
         Pos  16- 19 ( 4) : Année (AAAA)
         Pos  20- 22 ( 3) : N° Page (001.., 12 lignes par page)
         Pos  23- 24 ( 2) : N° Ligne (01..12)
         Pos  25- 32 ( 8) : N° Assuré CNSS (sans clé)
         Pos  33- 34 ( 2) : Clé Assuré CNSS
         Pos  35- 94 (60) : Nom et Prénom du salarié (majuscules ASCII)
         Pos  95-102 ( 8) : N° CIN (8 chiffres)
         Pos 103-112 (10) : Salaire brut trimestriel en millimes (sans virgule)
         Pos 113-122 (10) : Zone réserve (0000000000)
     - Nom officiel : DS<Emp8><Cle2><Exp4>.<T><AAAA>
     - Génération d'un dossier complet prêt à graver sur CD :
       fichier DS + Bordereau d'accompagnement CD (PDF) + fiche récapitulative TXT.
  3. Export Excel (.xlsx) : Récapitulatif + État nominatif I16.
"""
from __future__ import annotations

import logging
import math
import os
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, Sequence

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from constants import MOIS_NOMS
from msgbox_qt import (
    styled_critical,
    styled_info,
    styled_question,
    styled_warning,
)
from theme_qt import COLORS

logger = logging.getLogger(__name__)

# ── Constantes CNSS Tunisie ───────────────────────────────────────────────────
DS_RECORD_LEN = 122
DS_LINES_PER_PAGE = 12

TRIMESTRES_META: dict[int, tuple[str, tuple[int, int, int], str]] = {
    1: ("T1 — Janvier · Février · Mars", (1, 2, 3), "15 avril"),
    2: ("T2 — Avril · Mai · Juin", (4, 5, 6), "15 juillet"),
    3: ("T3 — Juillet · Août · Septembre", (7, 8, 9), "15 octobre"),
    4: ("T4 — Octobre · Novembre · Décembre", (10, 11, 12), "15 janvier (N+1)"),
}


def _btn_style(bg: str, fg: str = "#FFFFFF") -> str:
    return (
        f"QPushButton {{ background:{bg}; color:{fg}; border:none; border-radius:6px; "
        f"padding:6px 12px; font-weight:600; font-size:9pt; }}"
        f"QPushButton:hover {{ opacity:0.9; }}"
        f"QPushButton:disabled {{ background:#CBD5E1; color:#64748B; }}"
    )


def _fmt_dt(val: Any) -> str:
    try:
        return f"{float(val or 0.0):,.3f}".replace(",", " ")
    except (TypeError, ValueError):
        return "0.000"


def _parse_float(txt: Any) -> float:
    if txt is None:
        return 0.0
    s = str(txt).strip().replace("\u00a0", "").replace(" ", "").replace(",", ".")
    if not s:
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def parse_cnss_affiliation(raw: Any) -> tuple[str, str]:
    """Décompose un numéro CNSS (employeur ou assuré) en (num_8_chiffres, cle_2_chiffres).

    Exemples :
      '12345678-90' -> ('12345678', '90')
      '123456-78'   -> ('00123456', '78')
      '1234567890'  -> ('12345678', '90')
      '12345678'    -> ('12345678', '00')
      ''            -> ('00000000', '00')
    """
    s = str(raw or "").strip()
    if not s:
        return ("00000000", "00")
    # Séparateur explicite (- / espace)
    parts = [re.sub(r"\D", "", p) for p in re.split(r"[-/\s]+", s) if p.strip()]
    parts = [p for p in parts if p]
    if len(parts) >= 2:
        num = parts[0].zfill(8)[-8:]
        cle = parts[1].zfill(2)[-2:]
        return (num, cle)
    digits = re.sub(r"\D", "", s)
    if not digits:
        return ("00000000", "00")
    if len(digits) >= 9:
        return (digits[:-2].zfill(8)[-8:], digits[-2:].zfill(2))
    return (digits.zfill(8)[-8:], "00")


def normalize_cnss_text(text: Any, length: int) -> str:
    """Normalise un libellé en ASCII majuscules sans accents, cadré à gauche sur `length` car."""
    s = str(text or "").strip()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.upper()
    s = re.sub(r"[^A-Z0-9 '\-.]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:length].ljust(length)


def normalize_digits(raw: Any, length: int) -> str:
    """Extrait uniquement les chiffres, cadrés à droite avec zéros à gauche sur `length` car."""
    digits = re.sub(r"\D", "", str(raw or ""))
    return digits[-length:].zfill(length)


def format_cnss_ds_filename(
    num_emp: str,
    cle_emp: str,
    code_exp: str,
    trimestre: int,
    annee: int,
) -> str:
    """Retourne le nom officiel du fichier DS CNSS : DS<Emp8><Cle2><Exp4>.<T><AAAA>."""
    e8 = normalize_digits(num_emp, 8)
    c2 = normalize_digits(cle_emp, 2)
    x4 = normalize_digits(code_exp, 4)
    t1 = max(1, min(4, trimestre))
    a4 = f"{annee:04d}"[-4:]
    return f"DS{e8}{c2}{x4}.{t1}{a4}"


def validate_cnss_rows(
    num_emp: str,
    cle_emp: str,
    code_exp: str,
    rows: Sequence[dict[str, Any]],
) -> tuple[list[str], list[str]]:
    """Contrôle la conformité avant dépôt (manuel ou CD).

    Retourne `(erreurs_bloquantes, avertissements)`.
    """
    errors: list[str] = []
    warnings: list[str] = []

    e8 = normalize_digits(num_emp, 8)
    c2 = normalize_digits(cle_emp, 2)
    x4 = normalize_digits(code_exp, 4)
    if e8 == "00000000":
        errors.append("N° Affiliation CNSS Employeur manquant ou nul.")
    if c2 == "00" and e8 != "00000000":
        warnings.append("Clé employeur CNSS égale à '00' : vérifiez le numéro d'affiliation (ex. 12345678-90).")
    if len(re.sub(r"\D", "", code_exp or "")) > 4:
        warnings.append(f"Code exploitation tronqué à 4 chiffres ({x4}).")

    if not rows:
        errors.append("Aucun salarié présent dans la déclaration trimestrielle.")
        return errors, warnings

    seen_cnss: dict[str, int] = {}
    for idx, row in enumerate(rows, start=1):
        nom = str(row.get("nom", "") or "").strip()
        ass_num = normalize_digits(row.get("num_assure", ""), 8)
        ass_cle = normalize_digits(row.get("cle_assure", ""), 2)
        cin = normalize_digits(row.get("cin", ""), 8)
        brut = round(float(row.get("total_brut", 0.0) or 0.0), 3)

        if not nom:
            errors.append(f"Ligne {idx} : Nom et prénom du salarié manquant.")
        if ass_num == "00000000":
            warnings.append(f"Ligne {idx} ({nom or 'Sans nom'}) : N° Assuré CNSS manquant (00000000).")
        else:
            key = f"{ass_num}-{ass_cle}"
            if key in seen_cnss:
                warnings.append(
                    f"Ligne {idx} ({nom}) : N° Assuré CNSS {key} en doublon avec la ligne {seen_cnss[key]}."
                )
            else:
                seen_cnss[key] = idx
        if cin == "00000000":
            warnings.append(f"Ligne {idx} ({nom or 'Sans nom'}) : N° CIN manquant (requis sur le fichier DS).")
        if brut <= 0.0:
            warnings.append(f"Ligne {idx} ({nom or 'Sans nom'}) : Salaire brut trimestriel nul (0.000 DT).")

    return errors, warnings


def build_cnss_ds_lines(
    num_emp: str,
    cle_emp: str,
    code_exp: str,
    trimestre: int,
    annee: int,
    rows: Sequence[dict[str, Any]],
) -> list[str]:
    """Génère les enregistrements texte plats CNSS (strictement 122 caractères chacun)."""
    e8 = normalize_digits(num_emp, 8)
    c2 = normalize_digits(cle_emp, 2)
    x4 = normalize_digits(code_exp, 4)
    t1 = str(max(1, min(4, trimestre)))
    a4 = f"{annee:04d}"[-4:]

    lines: list[str] = []
    for idx, row in enumerate(rows):
        page = (idx // DS_LINES_PER_PAGE) + 1
        ligne = (idx % DS_LINES_PER_PAGE) + 1
        ass8 = normalize_digits(row.get("num_assure", ""), 8)
        ass_c2 = normalize_digits(row.get("cle_assure", ""), 2)
        identite = normalize_cnss_text(row.get("nom", ""), 60)
        cin8 = normalize_digits(row.get("cin", ""), 8)
        brut_millimes = max(0, round(float(row.get("total_brut", 0.0) or 0.0) * 1000.0))
        sal10 = f"{brut_millimes:010d}"[-10:]
        reserve10 = "0000000000"

        rec = (
            f"{e8}{c2}{x4}{t1}{a4}"
            f"{page:03d}{ligne:02d}"
            f"{ass8}{ass_c2}"
            f"{identite}"
            f"{cin8}{sal10}{reserve10}"
        )
        if len(rec) != DS_RECORD_LEN:
            raise ValueError(f"Longueur d'enregistrement DS invalide : {len(rec)} != {DS_RECORD_LEN}")
        lines.append(rec)
    return lines


def build_cnss_recap_cd_text(
    societe_info: dict[str, Any],
    num_emp: str,
    cle_emp: str,
    code_exp: str,
    trimestre: int,
    annee: int,
    filename_ds: str,
    rows: Sequence[dict[str, Any]],
    taux_sal: float,
    taux_pat: float,
    taux_at: float,
) -> str:
    """Génère le fichier texte récapitulatif de contrôle accompagnant le CD CNSS."""
    tot_m1 = round(sum(float(r.get("m1", 0.0) or 0.0) for r in rows), 3)
    tot_m2 = round(sum(float(r.get("m2", 0.0) or 0.0) for r in rows), 3)
    tot_m3 = round(sum(float(r.get("m3", 0.0) or 0.0) for r in rows), 3)
    tot_brut = round(sum(float(r.get("total_brut", 0.0) or 0.0) for r in rows), 3)
    cot_sal = round(tot_brut * taux_sal / 100.0, 3)
    cot_pat = round(tot_brut * taux_pat / 100.0, 3)
    cot_at = round(tot_brut * taux_at / 100.0, 3)
    tot_cot = round(cot_sal + cot_pat + cot_at, 3)
    nb_pages = max(1, math.ceil(len(rows) / DS_LINES_PER_PAGE)) if rows else 0
    m1_i, m2_i, m3_i = TRIMESTRES_META[trimestre][1]
    echeance = TRIMESTRES_META[trimestre][2]

    txt_lines = [
        "========================================================================",
        "  RECAPITULATIF DECLARATION TRIMESTRIELLE DES SALAIRES CNSS (SUPPORT CD)",
        "========================================================================",
        f"  Date d'edition        : {datetime.now().strftime('%d/%m/%Y %H:%M')}",
        f"  Raison sociale        : {societe_info.get('raison_sociale', '')}",
        f"  Matricule fiscal      : {societe_info.get('identifiant_fiscal', '')}",
        f"  N° Affiliation CNSS   : {normalize_digits(num_emp, 8)}-{normalize_digits(cle_emp, 2)}",
        f"  Code Exploitation     : {normalize_digits(code_exp, 4)}",
        f"  Periode               : Trimestre {trimestre} / {annee} ({MOIS_NOMS.get(m1_i)} - {MOIS_NOMS.get(m2_i)} - {MOIS_NOMS.get(m3_i)})",
        f"  Echeance legale       : {echeance}",
        "------------------------------------------------------------------------",
        f"  Nom du fichier DS     : {filename_ds}",
        f"  Longueur par ligne    : {DS_RECORD_LEN} caracteres (norme CNSS)",
        f"  Effectif declare      : {len(rows)} salarie(s)",
        f"  Nombre de pages (I16) : {nb_pages} page(s) (12 lignes/page)",
        "------------------------------------------------------------------------",
        f"  Masse salariale {MOIS_NOMS.get(m1_i, 'Mois 1'):<10} : {_fmt_dt(tot_m1):>15} DT",
        f"  Masse salariale {MOIS_NOMS.get(m2_i, 'Mois 2'):<10} : {_fmt_dt(tot_m2):>15} DT",
        f"  Masse salariale {MOIS_NOMS.get(m3_i, 'Mois 3'):<10} : {_fmt_dt(tot_m3):>15} DT",
        f"  TOTAL BRUT TRIMESTRIEL     : {_fmt_dt(tot_brut):>15} DT ({round(tot_brut * 1000):d} millimes)",
        "------------------------------------------------------------------------",
        f"  Part Salariale ({taux_sal:5.2f} %)   : {_fmt_dt(cot_sal):>15} DT",
        f"  Part Patronale ({taux_pat:5.2f} %)   : {_fmt_dt(cot_pat):>15} DT",
        f"  Accident Trav. ({taux_at:5.2f} %)   : {_fmt_dt(cot_at):>15} DT",
        f"  TOTAL COTISATIONS A PAYER  : {_fmt_dt(tot_cot):>15} DT",
        "========================================================================",
    ]
    return "\r\n".join(txt_lines) + "\r\n"


def generer_cnss_trimestrielle_pdf(
    output_path: str,
    societe_info: dict[str, Any],
    num_emp: str,
    cle_emp: str,
    code_exp: str,
    trimestre: int,
    annee: int,
    rows: Sequence[dict[str, Any]],
    taux_sal: float,
    taux_pat: float,
    taux_at: float,
    mode_cd: bool = False,
    filename_ds: str = "",
    include_i16_pages: bool = True,
) -> str:
    """Génère le PDF officiel de la Déclaration Trimestrielle CNSS (Bordereau + État Nominatif I16)."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    from paie_pdf_qt import _NumberedCanvas, montant_en_lettres

    m1_i, m2_i, m3_i = TRIMESTRES_META[trimestre][1]
    echeance = TRIMESTRES_META[trimestre][2]
    m1_nom = MOIS_NOMS.get(m1_i, "Mois 1")
    m2_nom = MOIS_NOMS.get(m2_i, "Mois 2")
    m3_nom = MOIS_NOMS.get(m3_i, "Mois 3")

    e8 = normalize_digits(num_emp, 8)
    c2 = normalize_digits(cle_emp, 2)
    x4 = normalize_digits(code_exp, 4)

    tot_m1 = round(sum(float(r.get("m1", 0.0) or 0.0) for r in rows), 3)
    tot_m2 = round(sum(float(r.get("m2", 0.0) or 0.0) for r in rows), 3)
    tot_m3 = round(sum(float(r.get("m3", 0.0) or 0.0) for r in rows), 3)
    tot_brut = round(sum(float(r.get("total_brut", 0.0) or 0.0) for r in rows), 3)
    cot_sal = round(tot_brut * taux_sal / 100.0, 3)
    cot_pat = round(tot_brut * taux_pat / 100.0, 3)
    cot_at = round(tot_brut * taux_at / 100.0, 3)
    tot_cot = round(cot_sal + cot_pat + cot_at, 3)
    nb_pages_i16 = max(1, math.ceil(len(rows) / DS_LINES_PER_PAGE)) if rows else 0

    styles = getSampleStyleSheet()
    st_title = ParagraphStyle(
        "CnssTitle", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=13, leading=16, alignment=TA_CENTER, textColor=colors.HexColor("#0F172A"),
    )
    st_sub = ParagraphStyle(
        "CnssSub", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=9.5, leading=12, alignment=TA_CENTER, textColor=colors.HexColor("#1D4ED8"),
    )
    st_sec = ParagraphStyle(
        "CnssSec", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=9.5, leading=12, textColor=colors.HexColor("#0F172A"), spaceBefore=6, spaceAfter=3,
    )
    st_cell = ParagraphStyle(
        "CnssCell", parent=styles["Normal"], fontName="Helvetica",
        fontSize=8.3, leading=10.5, textColor=colors.HexColor("#1E293B"),
    )
    st_cell_b = ParagraphStyle(
        "CnssCellB", parent=st_cell, fontName="Helvetica-Bold",
    )
    st_cell_r = ParagraphStyle(
        "CnssCellR", parent=st_cell, alignment=TA_RIGHT,
    )
    st_cell_rb = ParagraphStyle(
        "CnssCellRB", parent=st_cell_b, alignment=TA_RIGHT,
    )
    st_cell_c = ParagraphStyle(
        "CnssCellC", parent=st_cell, alignment=TA_CENTER,
    )
    st_small = ParagraphStyle(
        "CnssSmall", parent=styles["Normal"], fontName="Helvetica",
        fontSize=7.8, leading=10, textColor=colors.HexColor("#475569"),
    )

    page_size = landscape(A4)
    doc = SimpleDocTemplate(
        output_path,
        pagesize=page_size,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=14 * mm,
        title=f"Déclaration Trimestrielle CNSS T{trimestre}/{annee}",
    )

    story: list[Any] = []
    mode_badge = (
        "BORDEREAU D'ACCOMPAGNEMENT — DÉPÔT SUR SUPPORT MAGNÉTIQUE (CD / e-CNSS)"
        if mode_cd
        else "DÉCLARATION TRIMESTRIELLE DES SALAIRES — MODE MANUEL (IMPRIMÉ PAPIER)"
    )

    # ── PAGE 1 : BORDEREAU RÉCAPITULATIF & PAIEMENT ──────────────────────────
    hdr_tbl = Table(
        [[
            Paragraph(
                "<b>RÉPUBLIQUE TUNISIENNE</b><br/>"
                "Ministère des Affaires Sociales<br/>"
                "<b>Caisse Nationale de Sécurité Sociale (CNSS)</b>",
                st_cell,
            ),
            Paragraph(
                f"<b>DÉCLARATION DE SALAIRES TRIMESTRIELLE (DS)</b><br/>"
                f"<font size='9' color='#1D4ED8'>Trimestre {trimestre} / {annee} "
                f"({m1_nom} · {m2_nom} · {m3_nom})</font>",
                st_title,
            ),
            Paragraph(
                f"<b>Échéance légale :</b><br/>{echeance}<br/>"
                f"<b>Édité le :</b> {datetime.now().strftime('%d/%m/%Y')}",
                st_cell_r,
            ),
        ]],
        colWidths=[75 * mm, 140 * mm, 58 * mm],
    )
    hdr_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BOX", (0, 0), (-1, -1), 0.9, colors.HexColor("#1E3A8A")),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(hdr_tbl)
    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph(mode_badge, st_sub))
    story.append(Spacer(1, 3 * mm))

    # Identification Employeur
    story.append(Paragraph("1. Identification de l'Employeur", st_sec))
    emp_data = [
        [
            Paragraph("<b>Raison sociale :</b>", st_cell),
            Paragraph(str(societe_info.get("raison_sociale", "—")), st_cell_b),
            Paragraph("<b>N° Affiliation CNSS :</b>", st_cell),
            Paragraph(f"<b>{e8}-{c2}</b>", st_cell_b),
        ],
        [
            Paragraph("<b>Matricule fiscal :</b>", st_cell),
            Paragraph(str(societe_info.get("identifiant_fiscal", "—")), st_cell),
            Paragraph("<b>Code Exploitation :</b>", st_cell),
            Paragraph(f"<b>{x4}</b>", st_cell_b),
        ],
        [
            Paragraph("<b>Adresse :</b>", st_cell),
            Paragraph(str(societe_info.get("adresse", "—") or "—"), st_cell),
            Paragraph("<b>Effectif / Pages I16 :</b>", st_cell),
            Paragraph(f"<b>{len(rows)} salarié(s) — {nb_pages_i16} page(s)</b>", st_cell_b),
        ],
    ]
    emp_tbl = Table(emp_data, colWidths=[38 * mm, 115 * mm, 42 * mm, 78 * mm])
    emp_tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F1F5F9")),
        ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#F1F5F9")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(emp_tbl)
    story.append(Spacer(1, 3.5 * mm))

    # Ventilation mensuelle + Décompte des cotisations côte à côte
    story.append(Paragraph("2. Récapitulatif de la Masse Salariale & Décompte des Cotisations CNSS", st_sec))
    ms_rows = [
        [Paragraph("<b>Mois du trimestre</b>", st_cell_b), Paragraph("<b>Masse Salariale Brute (DT)</b>", st_cell_rb)],
        [Paragraph(f"1er mois — {m1_nom} {annee}", st_cell), Paragraph(_fmt_dt(tot_m1), st_cell_r)],
        [Paragraph(f"2e mois — {m2_nom} {annee}", st_cell), Paragraph(_fmt_dt(tot_m2), st_cell_r)],
        [Paragraph(f"3e mois — {m3_nom} {annee}", st_cell), Paragraph(_fmt_dt(tot_m3), st_cell_r)],
        [Paragraph("<b>TOTAL ASSIETTE TRIMESTRIELLE</b>", st_cell_b), Paragraph(f"<b>{_fmt_dt(tot_brut)}</b>", st_cell_rb)],
    ]
    ms_tbl = Table(ms_rows, colWidths=[68 * mm, 52 * mm])
    ms_tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#EFF6FF")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))

    cot_rows = [
        [
            Paragraph("<b>Rubrique de cotisation</b>", st_cell_b),
            Paragraph("<b>Taux</b>", st_cell_c),
            Paragraph("<b>Montant (DT)</b>", st_cell_rb),
        ],
        [
            Paragraph("Cotisation Salariale (dont 0,50 % fonds perte d'emploi)", st_cell),
            Paragraph(f"{taux_sal:.2f} %", st_cell_c),
            Paragraph(_fmt_dt(cot_sal), st_cell_r),
        ],
        [
            Paragraph("Cotisation Patronale (régime général)", st_cell),
            Paragraph(f"{taux_pat:.2f} %", st_cell_c),
            Paragraph(_fmt_dt(cot_pat), st_cell_r),
        ],
        [
            Paragraph("Accident de Travail & Maladies Prof. (AT/MP)", st_cell),
            Paragraph(f"{taux_at:.2f} %", st_cell_c),
            Paragraph(_fmt_dt(cot_at), st_cell_r),
        ],
        [
            Paragraph("<b>TOTAL COTISATIONS CNSS À PAYER</b>", st_cell_b),
            Paragraph(f"<b>{taux_sal + taux_pat + taux_at:.2f} %</b>", st_cell_c),
            Paragraph(f"<b>{_fmt_dt(tot_cot)}</b>", st_cell_rb),
        ],
    ]
    cot_tbl = Table(cot_rows, colWidths=[85 * mm, 24 * mm, 38 * mm])
    cot_tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#065F46")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#ECFDF5")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))

    side_tbl = Table([[ms_tbl, "", cot_tbl]], colWidths=[120 * mm, 6 * mm, 147 * mm])
    side_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(side_tbl)
    story.append(Spacer(1, 3 * mm))

    # Montant en toutes lettres
    lettres = montant_en_lettres(tot_cot)
    story.append(
        Paragraph(
            f"<b>Arrêté le présent bordereau à la somme totale à payer de :</b> "
            f"<font color='#065F46'><b>{lettres}</b></font> ({_fmt_dt(tot_cot)} DT).",
            st_cell,
        )
    )

    if mode_cd:
        story.append(Spacer(1, 3.5 * mm))
        story.append(Paragraph("3. Caractéristiques du Support Magnétique (CD / Téléchargement e-CNSS)", st_sec))
        cd_tbl = Table(
            [
                [
                    Paragraph("<b>Nom du fichier DS</b>", st_cell_b),
                    Paragraph("<b>Format</b>", st_cell_b),
                    Paragraph("<b>Nb Enregistrements</b>", st_cell_b),
                    Paragraph("<b>Total Brut (millimes)</b>", st_cell_b),
                ],
                [
                    Paragraph(f"<b>{filename_ds or format_cnss_ds_filename(e8, c2, x4, trimestre, annee)}</b>", st_cell),
                    Paragraph(f"Texte plat — {DS_RECORD_LEN} car./ligne (CRLF)", st_cell),
                    Paragraph(f"{len(rows)} ligne(s) / {nb_pages_i16} page(s)", st_cell),
                    Paragraph(f"{round(tot_brut * 1000):d} millimes", st_cell_r),
                ],
            ],
            colWidths=[75 * mm, 78 * mm, 55 * mm, 65 * mm],
        )
        cd_tbl.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#93C5FD")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DBEAFE")),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.append(cd_tbl)

    story.append(Spacer(1, 6 * mm))
    sig_tbl = Table(
        [[
            Paragraph(
                "<b>Cadre réservé à l'Employeur</b><br/><br/>"
                "Je certifie exacte et sincère la présente déclaration.<br/>"
                f"Fait à {societe_info.get('ville') or '..................'}, le {datetime.now().strftime('%d/%m/%Y')}<br/><br/>"
                "<i>Cachet et signature :</i>",
                st_small,
            ),
            Paragraph(
                "<b>Cadre réservé à la CNSS (Bureau Régional)</b><br/><br/>"
                "Date de réception : ____ / ____ / ________<br/>"
                "N° Quittance / Référence paiement : ________________________<br/><br/>"
                "<i>Visa et cachet de l'agent CNSS :</i>",
                st_small,
            ),
        ]],
        colWidths=[136 * mm, 137 * mm],
        rowHeights=[34 * mm],
    )
    sig_tbl.setStyle(TableStyle([
        ("BOX", (0, 0), (0, 0), 0.6, colors.HexColor("#94A3B8")),
        ("BOX", (1, 0), (1, 0), 0.6, colors.HexColor("#94A3B8")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(sig_tbl)

    # ── PAGES SUIVANTES : ÉTAT NOMINATIF I16 (12 LIGNES / PAGE) ──────────────
    if include_i16_pages and rows:
        report_cumul = 0.0
        for p_idx in range(nb_pages_i16):
            story.append(PageBreak())
            chunk = rows[p_idx * DS_LINES_PER_PAGE : (p_idx + 1) * DS_LINES_PER_PAGE]
            page_num = p_idx + 1

            story.append(
                Paragraph(
                    f"<b>ÉTAT NOMINATIF DES SALAIRES CNSS (MODÈLE I16) — "
                    f"TRIMESTRE {trimestre} / {annee} — PAGE {page_num:03d} / {nb_pages_i16:03d}</b>",
                    st_title,
                )
            )
            story.append(
                Paragraph(
                    f"Employeur : <b>{societe_info.get('raison_sociale', '')}</b>  |  "
                    f"N° Affiliation CNSS : <b>{e8}-{c2}</b>  |  Code Exploitation : <b>{x4}</b>",
                    st_cell_c,
                )
            )
            story.append(Spacer(1, 3 * mm))

            tbl_data: list[list[Any]] = [[
                Paragraph("<b>Lig.</b>", st_cell_c),
                Paragraph("<b>N° Assuré CNSS</b>", st_cell_c),
                Paragraph("<b>Nom et Prénom du Salarié</b>", st_cell_b),
                Paragraph("<b>N° CIN</b>", st_cell_c),
                Paragraph(f"<b>{m1_nom}<br/>(DT)</b>", st_cell_rb),
                Paragraph(f"<b>{m2_nom}<br/>(DT)</b>", st_cell_rb),
                Paragraph(f"<b>{m3_nom}<br/>(DT)</b>", st_cell_rb),
                Paragraph("<b>Total Trim.<br/>(DT)</b>", st_cell_rb),
            ]]

            page_m1 = page_m2 = page_m3 = page_tot = 0.0
            for l_idx in range(DS_LINES_PER_PAGE):
                if l_idx < len(chunk):
                    r = chunk[l_idx]
                    a8 = normalize_digits(r.get("num_assure", ""), 8)
                    ac2 = normalize_digits(r.get("cle_assure", ""), 2)
                    cin8 = normalize_digits(r.get("cin", ""), 8)
                    vm1 = round(float(r.get("m1", 0.0) or 0.0), 3)
                    vm2 = round(float(r.get("m2", 0.0) or 0.0), 3)
                    vm3 = round(float(r.get("m3", 0.0) or 0.0), 3)
                    vtot = round(float(r.get("total_brut", 0.0) or 0.0), 3)
                    page_m1 += vm1
                    page_m2 += vm2
                    page_m3 += vm3
                    page_tot += vtot
                    tbl_data.append([
                        Paragraph(f"{l_idx + 1:02d}", st_cell_c),
                        Paragraph(f"{a8}-{ac2}", st_cell_c),
                        Paragraph(str(r.get("nom", "") or ""), st_cell),
                        Paragraph(cin8 if cin8 != "00000000" else "—", st_cell_c),
                        Paragraph(_fmt_dt(vm1), st_cell_r),
                        Paragraph(_fmt_dt(vm2), st_cell_r),
                        Paragraph(_fmt_dt(vm3), st_cell_r),
                        Paragraph(f"<b>{_fmt_dt(vtot)}</b>", st_cell_rb),
                    ])
                else:
                    tbl_data.append([
                        Paragraph(f"{l_idx + 1:02d}", st_cell_c),
                        Paragraph("", st_cell_c),
                        Paragraph("", st_cell),
                        Paragraph("", st_cell_c),
                        Paragraph("", st_cell_r),
                        Paragraph("", st_cell_r),
                        Paragraph("", st_cell_r),
                        Paragraph("", st_cell_r),
                    ])

            cumul_apres = round(report_cumul + page_tot, 3)
            tbl_data.append([
                Paragraph("", st_cell),
                Paragraph("", st_cell),
                Paragraph(f"<b>Sous-total Page {page_num:03d}</b>", st_cell_b),
                Paragraph("", st_cell),
                Paragraph(f"<b>{_fmt_dt(page_m1)}</b>", st_cell_rb),
                Paragraph(f"<b>{_fmt_dt(page_m2)}</b>", st_cell_rb),
                Paragraph(f"<b>{_fmt_dt(page_m3)}</b>", st_cell_rb),
                Paragraph(f"<b>{_fmt_dt(page_tot)}</b>", st_cell_rb),
            ])
            tbl_data.append([
                Paragraph("", st_cell),
                Paragraph("", st_cell),
                Paragraph(
                    f"<b>Report précédent : {_fmt_dt(report_cumul)} DT  —  "
                    f"{'TOTAL GÉNÉRAL' if page_num == nb_pages_i16 else 'À reporter'} :</b>",
                    st_cell_b,
                ),
                Paragraph("", st_cell),
                Paragraph("", st_cell),
                Paragraph("", st_cell),
                Paragraph("", st_cell),
                Paragraph(f"<b>{_fmt_dt(cumul_apres)}</b>", st_cell_rb),
            ])
            report_cumul = cumul_apres

            i16_tbl = Table(
                tbl_data,
                colWidths=[12 * mm, 32 * mm, 94 * mm, 25 * mm, 27 * mm, 27 * mm, 27 * mm, 29 * mm],
            )
            i16_tbl.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#94A3B8")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ROWBACKGROUNDS", (0, 1), (-1, DS_LINES_PER_PAGE), [colors.white, colors.HexColor("#F8FAFC")]),
                ("BACKGROUND", (0, -2), (-1, -2), colors.HexColor("#EFF6FF")),
                ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#ECFDF5")),
                ("SPAN", (2, -1), (6, -1)),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]))
            story.append(i16_tbl)

    footer_txt = (
        f"Déclaration Trimestrielle CNSS T{trimestre}/{annee} — "
        f"{societe_info.get('raison_sociale', '')} (N° {e8}-{c2})"
    )
    def _make_canvas(*args: Any, **kw: Any) -> Any:
        kw.pop("draw_center_cut", None)
        return _NumberedCanvas(*args, footer_left=footer_txt, draw_center_cut=False, **kw)

    doc.build(story, canvasmaker=_make_canvas)
    return output_path


def exporter_cnss_trimestrielle_excel(
    output_path: str,
    societe_info: dict[str, Any],
    num_emp: str,
    cle_emp: str,
    code_exp: str,
    trimestre: int,
    annee: int,
    rows: Sequence[dict[str, Any]],
    taux_sal: float,
    taux_pat: float,
    taux_at: float,
) -> str:
    """Exporte la Déclaration Trimestrielle CNSS vers un classeur Excel (.xlsx)."""
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = openpyxl.Workbook()
    ws_recap = wb.active
    if ws_recap is None:
        ws_recap = wb.create_sheet("Récapitulatif CNSS")
    else:
        ws_recap.title = "Récapitulatif CNSS"

    m1_i, m2_i, m3_i = TRIMESTRES_META[trimestre][1]
    e8 = normalize_digits(num_emp, 8)
    c2 = normalize_digits(cle_emp, 2)
    x4 = normalize_digits(code_exp, 4)

    tot_m1 = round(sum(float(r.get("m1", 0.0) or 0.0) for r in rows), 3)
    tot_m2 = round(sum(float(r.get("m2", 0.0) or 0.0) for r in rows), 3)
    tot_m3 = round(sum(float(r.get("m3", 0.0) or 0.0) for r in rows), 3)
    tot_brut = round(sum(float(r.get("total_brut", 0.0) or 0.0) for r in rows), 3)
    cot_sal = round(tot_brut * taux_sal / 100.0, 3)
    cot_pat = round(tot_brut * taux_pat / 100.0, 3)
    cot_at = round(tot_brut * taux_at / 100.0, 3)
    tot_cot = round(cot_sal + cot_pat + cot_at, 3)

    hdr_fill = PatternFill("solid", fgColor="1E3A8A")
    hdr_font = Font(bold=True, color="FFFFFF", size=11)
    bold_font = Font(bold=True)

    ws_recap.append([f"DÉCLARATION TRIMESTRIELLE CNSS — T{trimestre} / {annee}"])
    ws_recap["A1"].font = Font(bold=True, size=13, color="1E3A8A")
    ws_recap.append(["Raison sociale", societe_info.get("raison_sociale", "")])
    ws_recap.append(["N° Affiliation CNSS", f"{e8}-{c2}"])
    ws_recap.append(["Code Exploitation", x4])
    ws_recap.append(["Effectif déclaré", len(rows)])
    ws_recap.append([])
    ws_recap.append(["Rubrique", "Taux / Info", "Montant (DT)"])
    for col_i in range(1, 4):
        cell = ws_recap.cell(row=7, column=col_i)
        cell.fill = hdr_fill
        cell.font = hdr_font

    for lbl, info, val in [
        (f"Masse salariale {MOIS_NOMS.get(m1_i)}", "", tot_m1),
        (f"Masse salariale {MOIS_NOMS.get(m2_i)}", "", tot_m2),
        (f"Masse salariale {MOIS_NOMS.get(m3_i)}", "", tot_m3),
        ("TOTAL ASSIETTE TRIMESTRIELLE", f"{round(tot_brut * 1000):d} millimes", tot_brut),
        ("Cotisation Salariale", f"{taux_sal:.2f} %", cot_sal),
        ("Cotisation Patronale", f"{taux_pat:.2f} %", cot_pat),
        ("Accident de Travail (AT/MP)", f"{taux_at:.2f} %", cot_at),
        ("TOTAL COTISATIONS CNSS À PAYER", f"{taux_sal + taux_pat + taux_at:.2f} %", tot_cot),
    ]:
        ws_recap.append([lbl, info, val])
        r_num = ws_recap.max_row
        ws_recap.cell(row=r_num, column=3).number_format = "#,##0.000"
        if lbl.startswith("TOTAL"):
            for c_i in range(1, 4):
                ws_recap.cell(row=r_num, column=c_i).font = bold_font

    ws_recap.column_dimensions["A"].width = 36
    ws_recap.column_dimensions["B"].width = 24
    ws_recap.column_dimensions["C"].width = 20

    # Feuille 2 : État Nominatif I16
    ws_det = wb.create_sheet("État Nominatif I16")
    headers = [
        "Page", "Ligne", "N° Assuré", "Clé", "Nom & Prénom", "CIN",
        f"{MOIS_NOMS.get(m1_i)} (DT)", f"{MOIS_NOMS.get(m2_i)} (DT)",
        f"{MOIS_NOMS.get(m3_i)} (DT)", "Total Trimestre (DT)",
        "CNSS Sal.", "CNSS Pat.+AT", "Total Cotis.",
    ]
    ws_det.append(headers)
    for col_i in range(1, len(headers) + 1):
        c = ws_det.cell(row=1, column=col_i)
        c.fill = hdr_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="center")

    for idx, r in enumerate(rows):
        page = (idx // DS_LINES_PER_PAGE) + 1
        ligne = (idx % DS_LINES_PER_PAGE) + 1
        vm1 = round(float(r.get("m1", 0.0) or 0.0), 3)
        vm2 = round(float(r.get("m2", 0.0) or 0.0), 3)
        vm3 = round(float(r.get("m3", 0.0) or 0.0), 3)
        vtot = round(float(r.get("total_brut", 0.0) or 0.0), 3)
        v_sal = round(vtot * taux_sal / 100.0, 3)
        v_pat = round(vtot * (taux_pat + taux_at) / 100.0, 3)
        ws_det.append([
            f"{page:03d}", f"{ligne:02d}",
            normalize_digits(r.get("num_assure", ""), 8),
            normalize_digits(r.get("cle_assure", ""), 2),
            str(r.get("nom", "") or ""),
            normalize_digits(r.get("cin", ""), 8),
            vm1, vm2, vm3, vtot, v_sal, v_pat, round(v_sal + v_pat, 3),
        ])
        r_num = ws_det.max_row
        for c_i in range(7, 14):
            ws_det.cell(row=r_num, column=c_i).number_format = "#,##0.000"

    for col_letter, width in [
        ("A", 8), ("B", 8), ("C", 13), ("D", 6), ("E", 32), ("F", 12),
        ("G", 15), ("H", 15), ("I", 15), ("J", 18), ("K", 14), ("L", 15), ("M", 15),
    ]:
        ws_det.column_dimensions[col_letter].width = width

    wb.save(output_path)
    return output_path


class CnssTrimestrielleDialogQt(QDialog):
    """Dialogue complet de Déclaration Trimestrielle CNSS (Mode Manuel & Support CD)."""

    COL_PAGE = 0
    COL_LIGNE = 1
    COL_NUM_ASS = 2
    COL_CLE_ASS = 3
    COL_NOM = 4
    COL_CIN = 5
    COL_M1 = 6
    COL_M2 = 7
    COL_M3 = 8
    COL_TOT = 9
    COL_SAL = 10
    COL_PAT = 11
    COL_COT = 12

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager: Any,
        societe_id: int,
        annee: Optional[int] = None,
        trimestre: Optional[int] = None,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        now = datetime.now()
        self._annee = annee or now.year
        self._trimestre = trimestre or ((now.month - 1) // 3 + 1)
        self._societe_info: dict[str, Any] = {}
        self._updating_table = False

        self.setWindowTitle("📋 Déclaration Trimestrielle CNSS (DS — Manuel & Support CD)")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(1240, 760)

        self._load_societe_params()
        self._build_ui()
        self._load_from_paie()

    # ── Chargement société & taux ────────────────────────────────────────────
    def _load_societe_params(self) -> None:
        from config_manager import get_paie_config
        from models import Societe

        pcfg = get_paie_config()
        def_sal = float(pcfg.get("taux_cnss_salarie", 9.68))
        def_pat = float(pcfg.get("taux_cnss_patronale", 17.07))

        session = self.db_manager.get_session()
        try:
            soc = session.query(Societe).filter(Societe.id == self.societe_id).first()
            if soc:
                t_sal = float(soc.taux_cnss_salarie) if soc.taux_cnss_salarie is not None else def_sal
                t_pat = float(soc.taux_cnss_patronale) if soc.taux_cnss_patronale is not None else def_pat
                t_at = float(soc.taux_accident_travail) if soc.taux_accident_travail is not None else 0.0
                # Harmonisation LF 2025/2026 si anciennes valeurs par défaut DB (9.18 / 16.57)
                if abs(t_sal - 9.18) < 1e-4 and abs(def_sal - 9.68) < 1e-4:
                    t_sal = def_sal
                if abs(t_pat - 16.57) < 1e-4 and abs(def_pat - 17.07) < 1e-4:
                    t_pat = def_pat
                self._societe_info = {
                    "id": soc.id,
                    "raison_sociale": soc.raison_sociale or "",
                    "identifiant_fiscal": soc.identifiant_fiscal or "",
                    "affiliation_cnss": soc.affiliation_cnss or "",
                    "adresse": soc.adresse or "",
                    "ville": soc.ville or "",
                    "taux_sal": t_sal,
                    "taux_pat": t_pat,
                    "taux_at": t_at,
                }
            else:
                self._societe_info = {
                    "id": self.societe_id,
                    "raison_sociale": "",
                    "identifiant_fiscal": "",
                    "affiliation_cnss": "",
                    "adresse": "",
                    "ville": "",
                    "taux_sal": def_sal,
                    "taux_pat": def_pat,
                    "taux_at": 0.0,
                }
        finally:
            session.close()

    # ── Interface ────────────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(10)

        # En-tête
        hdr = QLabel(
            f"<b>Déclaration Trimestrielle des Salaires CNSS (DS)</b> — "
            f"{self._societe_info.get('raison_sociale', '')}"
        )
        hdr.setStyleSheet("font-size: 12pt; color: #0F172A;")
        vl.addWidget(hdr)

        # Panneau Paramètres (Période + Employeur + Mode)
        grp_top = QGroupBox("⚙️ Période, Identification Employeur CNSS && Mode de Déclaration")
        grid = QGridLayout(grp_top)
        grid.setSpacing(8)

        # Ligne 0 : Trimestre + Année + Mode
        grid.addWidget(QLabel("Trimestre :"), 0, 0)
        self._cb_trim = QComboBox()
        for t_id, (t_lbl, _, _) in TRIMESTRES_META.items():
            self._cb_trim.addItem(t_lbl, t_id)
        idx_t = self._cb_trim.findData(self._trimestre)
        if idx_t >= 0:
            self._cb_trim.setCurrentIndex(idx_t)
        self._cb_trim.currentIndexChanged.connect(self._on_period_changed)
        grid.addWidget(self._cb_trim, 0, 1)

        grid.addWidget(QLabel("Année :"), 0, 2)
        self._sp_annee = QSpinBox()
        self._sp_annee.setRange(2000, 2100)
        self._sp_annee.setValue(self._annee)
        self._sp_annee.valueChanged.connect(self._on_period_changed)
        grid.addWidget(self._sp_annee, 0, 3)

        mode_box = QHBoxLayout()
        self._rb_manuel = QRadioButton("📝 Mode Manuel (Imprimé Papier / PDF)")
        self._rb_cd = QRadioButton("💿 Mode Support Magnétique (CD / e-CNSS — DS 122 car.)")
        self._rb_cd.setChecked(True)
        self._rb_manuel.toggled.connect(self._on_mode_changed)
        mode_box.addWidget(self._rb_manuel)
        mode_box.addWidget(self._rb_cd)
        grid.addLayout(mode_box, 0, 4, 1, 4)

        # Ligne 1 : N° Affiliation Employeur + Code Exploitation + Taux
        emp8, cle2 = parse_cnss_affiliation(self._societe_info.get("affiliation_cnss", ""))
        aff_init = f"{emp8}-{cle2}" if emp8 != "00000000" else ""

        grid.addWidget(QLabel("N° Affiliation CNSS :"), 1, 0)
        self._ed_affil = QLineEdit(aff_init)
        self._ed_affil.setPlaceholderText("Ex: 12345678-90")
        self._ed_affil.textChanged.connect(self._refresh_ds_preview)
        grid.addWidget(self._ed_affil, 1, 1)

        grid.addWidget(QLabel("Code Exploitation :"), 1, 2)
        self._ed_code_exp = QLineEdit("0000")
        self._ed_code_exp.setMaxLength(4)
        self._ed_code_exp.setFixedWidth(70)
        self._ed_code_exp.setToolTip("Code exploitation CNSS sur 4 chiffres (défaut : 0000)")
        self._ed_code_exp.textChanged.connect(self._refresh_ds_preview)
        grid.addWidget(self._ed_code_exp, 1, 3)

        grid.addWidget(QLabel("CNSS Sal. :"), 1, 4)
        self._sp_taux_sal = QDoubleSpinBox()
        self._sp_taux_sal.setRange(0.0, 30.0)
        self._sp_taux_sal.setDecimals(2)
        self._sp_taux_sal.setSuffix(" %")
        self._sp_taux_sal.setValue(float(self._societe_info.get("taux_sal", 9.68)))
        self._sp_taux_sal.valueChanged.connect(self._recalc_all_rows)
        grid.addWidget(self._sp_taux_sal, 1, 5)

        taux_right = QHBoxLayout()
        taux_right.addWidget(QLabel("Pat. :"))
        self._sp_taux_pat = QDoubleSpinBox()
        self._sp_taux_pat.setRange(0.0, 40.0)
        self._sp_taux_pat.setDecimals(2)
        self._sp_taux_pat.setSuffix(" %")
        self._sp_taux_pat.setValue(float(self._societe_info.get("taux_pat", 17.07)))
        self._sp_taux_pat.valueChanged.connect(self._recalc_all_rows)
        taux_right.addWidget(self._sp_taux_pat)

        taux_right.addWidget(QLabel("AT :"))
        self._sp_taux_at = QDoubleSpinBox()
        self._sp_taux_at.setRange(0.0, 15.0)
        self._sp_taux_at.setDecimals(2)
        self._sp_taux_at.setSuffix(" %")
        self._sp_taux_at.setValue(float(self._societe_info.get("taux_at", 0.0)))
        self._sp_taux_at.valueChanged.connect(self._recalc_all_rows)
        taux_right.addWidget(self._sp_taux_at)

        btn_save_soc = QPushButton("💾 Mémoriser")
        btn_save_soc.setToolTip("Enregistre le N° Affiliation CNSS et le taux AT sur la fiche Société")
        btn_save_soc.setStyleSheet(_btn_style("#475569"))
        btn_save_soc.clicked.connect(self._save_societe_cnss)
        taux_right.addWidget(btn_save_soc)
        grid.addLayout(taux_right, 1, 6, 1, 2)

        vl.addWidget(grp_top)

        # Barre d'actions grille
        act_bar = QHBoxLayout()
        act_bar.setSpacing(6)

        btn_reload = QPushButton("🔄 Charger depuis la Paie du trimestre")
        btn_reload.setStyleSheet(_btn_style("#0284C7"))
        btn_reload.clicked.connect(self._load_from_paie)
        act_bar.addWidget(btn_reload)

        btn_add = QPushButton("➕ Ajouter salarié (manuel)")
        btn_add.setStyleSheet(_btn_style("#10B981"))
        btn_add.clicked.connect(self._add_manual_row)
        act_bar.addWidget(btn_add)

        btn_del = QPushButton("🗑️ Supprimer ligne")
        btn_del.setStyleSheet(_btn_style("#DC2626"))
        btn_del.clicked.connect(self._delete_selected_row)
        act_bar.addWidget(btn_del)

        btn_check = QPushButton("🔍 Contrôler avant dépôt")
        btn_check.setStyleSheet(_btn_style("#D97706"))
        btn_check.clicked.connect(self._run_validation_dialog)
        act_bar.addWidget(btn_check)

        act_bar.addStretch()
        self._lbl_echeance = QLabel("")
        self._lbl_echeance.setStyleSheet(
            "background:#FEF3C7; color:#92400E; border:1px solid #FCD34D; "
            "border-radius:6px; padding:4px 10px; font-weight:600; font-size:8.8pt;"
        )
        act_bar.addWidget(self._lbl_echeance)
        vl.addLayout(act_bar)

        # Onglets : État Nominatif + Aperçu Fichier DS
        self._tabs = QTabWidget()

        # Onglet 1 : Grille nominative
        tab_grid = QWidget()
        gl = QVBoxLayout(tab_grid)
        gl.setContentsMargins(6, 6, 6, 6)

        self._table = QTableWidget(0, 13)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.itemChanged.connect(self._on_table_item_changed)
        hh = self._table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(self.COL_NOM, QHeaderView.ResizeMode.Stretch)
        for col, w in [
            (self.COL_PAGE, 52), (self.COL_LIGNE, 50),
            (self.COL_NUM_ASS, 96), (self.COL_CLE_ASS, 45),
            (self.COL_CIN, 86),
            (self.COL_M1, 95), (self.COL_M2, 95), (self.COL_M3, 95),
            (self.COL_TOT, 105), (self.COL_SAL, 95), (self.COL_PAT, 110), (self.COL_COT, 105),
        ]:
            self._table.setColumnWidth(col, w)
        gl.addWidget(self._table)
        self._tabs.addTab(tab_grid, "📋 État Nominatif (Modèle I16 — 12 lignes / page)")

        # Onglet 2 : Aperçu fichier DS (122 car.)
        tab_ds = QWidget()
        dl = QVBoxLayout(tab_ds)
        dl.setContentsMargins(8, 8, 8, 8)
        dl.setSpacing(6)

        self._lbl_ds_info = QLabel("")
        self._lbl_ds_info.setStyleSheet("font-weight:600; color:#1E3A8A;")
        dl.addWidget(self._lbl_ds_info)

        self._txt_ds_preview = QPlainTextEdit()
        self._txt_ds_preview.setReadOnly(True)
        self._txt_ds_preview.setFont(QFont("Consolas", 9))
        self._txt_ds_preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        dl.addWidget(self._txt_ds_preview, stretch=1)

        self._lbl_ds_status = QLabel("")
        self._lbl_ds_status.setWordWrap(True)
        dl.addWidget(self._lbl_ds_status)
        self._tabs.addTab(tab_ds, "💿 Aperçu Fichier DS (Support CD / e-CNSS — 122 car.)")

        vl.addWidget(self._tabs, stretch=1)

        # Bandeau totaux
        self._lbl_totals = QLabel("")
        self._lbl_totals.setWordWrap(True)
        self._lbl_totals.setStyleSheet(
            "background:#F1F5F9; border:1px solid #CBD5E1; border-radius:6px; "
            "padding:8px 12px; font-weight:600; font-size:9.3pt; color:#0F172A;"
        )
        vl.addWidget(self._lbl_totals)

        # Barre boutons d'export / impression
        foot = QHBoxLayout()
        foot.setSpacing(8)

        self._btn_pdf_manuel = QPushButton("🖨️ Déclaration Manuelle (PDF — I16 + Bordereau)")
        self._btn_pdf_manuel.setToolTip(
            "Génère le PDF prêt à imprimer : Bordereau récapitulatif de paiement + État nominatif I16 (12 lignes/page)"
        )
        self._btn_pdf_manuel.setStyleSheet(_btn_style("#0369A1"))
        self._btn_pdf_manuel.clicked.connect(lambda: self._export_pdf(mode_cd=False))
        foot.addWidget(self._btn_pdf_manuel)

        self._btn_gen_ds = QPushButton("💿 Générer Fichier DS (CD / e-CNSS)")
        self._btn_gen_ds.setToolTip(
            "Enregistre le fichier plat officiel CNSS DS (122 caractères/ligne) pour gravure CD ou import e-CNSS"
        )
        self._btn_gen_ds.setStyleSheet(_btn_style("#7C3AED"))
        self._btn_gen_ds.clicked.connect(self._export_ds_file)
        foot.addWidget(self._btn_gen_ds)

        self._btn_pack_cd = QPushButton("📦 Préparer Dossier CD complet")
        self._btn_pack_cd.setToolTip(
            "Crée un dossier prêt à graver sur CD contenant : fichier DS (122 car.) + Bordereau CD (PDF) + Récapitulatif TXT"
        )
        self._btn_pack_cd.setStyleSheet(_btn_style("#059669"))
        self._btn_pack_cd.clicked.connect(self._export_cd_package)
        foot.addWidget(self._btn_pack_cd)

        btn_xl = QPushButton("📊 Exporter Excel")
        btn_xl.setStyleSheet(_btn_style("#0F766E"))
        btn_xl.clicked.connect(self._export_excel)
        foot.addWidget(btn_xl)

        foot.addStretch()

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(_btn_style("#64748B"))
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

        self._update_headers_and_echeance()
        self._on_mode_changed()

    def _update_headers_and_echeance(self) -> None:
        m1_i, m2_i, m3_i = TRIMESTRES_META[self._trimestre][1]
        echeance = TRIMESTRES_META[self._trimestre][2]
        self._table.setHorizontalHeaderLabels([
            "Page", "Ligne", "N° Assuré", "Clé", "Nom & Prénom", "N° CIN",
            f"{MOIS_NOMS.get(m1_i, 'M1')}", f"{MOIS_NOMS.get(m2_i, 'M2')}",
            f"{MOIS_NOMS.get(m3_i, 'M3')}", "Total Trim.",
            "CNSS Sal.", "CNSS Pat.+AT", "Total Cotis.",
        ])
        self._lbl_echeance.setText(f"📅 Échéance dépôt CNSS T{self._trimestre}/{self._annee} : {echeance}")

    def _on_mode_changed(self) -> None:
        is_cd = self._rb_cd.isChecked()
        self._btn_gen_ds.setEnabled(True)
        self._btn_pack_cd.setEnabled(True)
        self._btn_pdf_manuel.setText(
            "🖨️ Bordereau CD + I16 (PDF)" if is_cd else "🖨️ Déclaration Manuelle (PDF — I16 + Bordereau)"
        )

    def _on_period_changed(self) -> None:
        t_val = self._cb_trim.currentData()
        if t_val is not None:
            self._trimestre = int(t_val)
        self._annee = self._sp_annee.value()
        self._update_headers_and_echeance()
        self._load_from_paie()

    def _save_societe_cnss(self) -> None:
        from models import Societe

        aff = self._ed_affil.text().strip()
        at_val = round(self._sp_taux_at.value(), 2)
        session = self.db_manager.get_session()
        try:
            soc = session.query(Societe).filter(Societe.id == self.societe_id).first()
            if soc:
                soc.affiliation_cnss = aff or None
                soc.taux_accident_travail = at_val
                session.commit()
                self._societe_info["affiliation_cnss"] = aff
                self._societe_info["taux_at"] = at_val
                styled_info(self, "Enregistré", "Paramètres CNSS employeur mémorisés sur la fiche société.")
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    # ── Chargement depuis la Paie Mensuelle des 3 mois ───────────────────────
    def _load_from_paie(self) -> None:
        from models import PaieMensuelle, Tiers

        m1_i, m2_i, m3_i = TRIMESTRES_META[self._trimestre][1]
        mois_list = [m1_i, m2_i, m3_i]

        session = self.db_manager.get_session()
        try:
            lignes = (
                session.query(PaieMensuelle)
                .filter(
                    PaieMensuelle.societe_id == self.societe_id,
                    PaieMensuelle.annee == self._annee,
                    PaieMensuelle.mois.in_(mois_list),
                )
                .order_by(PaieMensuelle.salarie_nom.asc(), PaieMensuelle.mois.asc())
                .all()
            )
            tiers_map: dict[int, Any] = {}
            t_ids = {l.tiers_id for l in lignes if l.tiers_id}
            if t_ids:
                for t in session.query(Tiers).filter(Tiers.id.in_(t_ids)).all():
                    tiers_map[t.id] = t

            grouped: dict[str, dict[str, Any]] = {}
            for l in lignes:
                t_obj = tiers_map.get(l.tiers_id) if l.tiers_id else None
                mat_raw = (l.matricule_cnss or (getattr(t_obj, "matricule_cnss", "") if t_obj else "") or "").strip()
                cin_raw = (l.cin or (getattr(t_obj, "cin", "") if t_obj else "") or "").strip()
                nom = (l.salarie_nom or (getattr(t_obj, "nom", "") if t_obj else "") or "").strip()

                mat_digits = re.sub(r"\D", "", mat_raw)
                cin_digits = re.sub(r"\D", "", cin_raw)
                if l.tiers_id:
                    gkey = f"T:{l.tiers_id}"
                elif mat_digits:
                    gkey = f"M:{mat_digits}"
                elif cin_digits:
                    gkey = f"C:{cin_digits}"
                else:
                    gkey = f"N:{nom.upper()}"

                if gkey not in grouped:
                    a8, ac2 = parse_cnss_affiliation(mat_raw)
                    grouped[gkey] = {
                        "num_assure": a8 if a8 != "00000000" else "",
                        "cle_assure": ac2 if a8 != "00000000" else "",
                        "nom": nom,
                        "cin": normalize_digits(cin_raw, 8) if re.sub(r"\D", "", cin_raw) else "",
                        "m1": 0.0,
                        "m2": 0.0,
                        "m3": 0.0,
                    }
                rec = grouped[gkey]
                brut = round(float(l.salaire_brut or 0.0), 3)
                if l.mois == m1_i:
                    rec["m1"] = round(rec["m1"] + brut, 3)
                elif l.mois == m2_i:
                    rec["m2"] = round(rec["m2"] + brut, 3)
                elif l.mois == m3_i:
                    rec["m3"] = round(rec["m3"] + brut, 3)

            rows = sorted(grouped.values(), key=lambda x: (x["nom"].upper(), x["num_assure"]))
            self._populate_table(rows)
        except Exception as e:
            logger.error(f"_load_from_paie: {e}", exc_info=True)
            styled_critical(self, "Erreur chargement paie", str(e))
        finally:
            session.close()

    def _populate_table(self, rows: Sequence[dict[str, Any]]) -> None:
        self._updating_table = True
        try:
            self._table.setRowCount(0)
            for idx, r in enumerate(rows):
                self._insert_row_at(idx, r)
        finally:
            self._updating_table = False
        self._recalc_all_rows()

    def _insert_row_at(self, idx: int, r: dict[str, Any]) -> None:
        self._table.insertRow(idx)
        page = (idx // DS_LINES_PER_PAGE) + 1
        ligne = (idx % DS_LINES_PER_PAGE) + 1
        m1 = round(float(r.get("m1", 0.0) or 0.0), 3)
        m2 = round(float(r.get("m2", 0.0) or 0.0), 3)
        m3 = round(float(r.get("m3", 0.0) or 0.0), 3)
        tot = round(m1 + m2 + m3, 3)

        readonly_flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled

        def _mk(txt: str, align: Qt.AlignmentFlag, editable: bool = True) -> QTableWidgetItem:
            it = QTableWidgetItem(txt)
            it.setTextAlignment(align)
            if not editable:
                it.setFlags(readonly_flags)
                it.setBackground(QColor("#F8FAFC"))
            return it

        self._table.setItem(idx, self.COL_PAGE, _mk(f"{page:03d}", Qt.AlignmentFlag.AlignCenter, False))
        self._table.setItem(idx, self.COL_LIGNE, _mk(f"{ligne:02d}", Qt.AlignmentFlag.AlignCenter, False))
        self._table.setItem(idx, self.COL_NUM_ASS, _mk(str(r.get("num_assure", "") or ""), Qt.AlignmentFlag.AlignCenter))
        self._table.setItem(idx, self.COL_CLE_ASS, _mk(str(r.get("cle_assure", "") or ""), Qt.AlignmentFlag.AlignCenter))
        self._table.setItem(idx, self.COL_NOM, _mk(str(r.get("nom", "") or ""), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter))
        self._table.setItem(idx, self.COL_CIN, _mk(str(r.get("cin", "") or ""), Qt.AlignmentFlag.AlignCenter))
        self._table.setItem(idx, self.COL_M1, _mk(f"{m1:.3f}", Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
        self._table.setItem(idx, self.COL_M2, _mk(f"{m2:.3f}", Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
        self._table.setItem(idx, self.COL_M3, _mk(f"{m3:.3f}", Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
        self._table.setItem(idx, self.COL_TOT, _mk(f"{tot:.3f}", Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, False))
        self._table.setItem(idx, self.COL_SAL, _mk("0.000", Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, False))
        self._table.setItem(idx, self.COL_PAT, _mk("0.000", Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, False))
        self._table.setItem(idx, self.COL_COT, _mk("0.000", Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, False))

    def _add_manual_row(self) -> None:
        self._updating_table = True
        try:
            idx = self._table.rowCount()
            self._insert_row_at(idx, {"num_assure": "", "cle_assure": "", "nom": "", "cin": "", "m1": 0.0, "m2": 0.0, "m3": 0.0})
        finally:
            self._updating_table = False
        self._recalc_all_rows()
        self._table.setCurrentCell(self._table.rowCount() - 1, self.COL_NOM)

    def _delete_selected_row(self) -> None:
        row = self._table.currentRow()
        if row < 0:
            styled_warning(self, "Sélection", "Veuillez sélectionner une ligne à supprimer.")
            return
        self._updating_table = True
        try:
            self._table.removeRow(row)
        finally:
            self._updating_table = False
        self._recalc_all_rows()

    def _on_table_item_changed(self, _item: QTableWidgetItem) -> None:
        if self._updating_table:
            return
        self._recalc_all_rows()

    def _collect_rows(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for r in range(self._table.rowCount()):
            def _txt(col: int) -> str:
                it = self._table.item(r, col)
                return it.text().strip() if it else ""

            m1 = round(_parse_float(_txt(self.COL_M1)), 3)
            m2 = round(_parse_float(_txt(self.COL_M2)), 3)
            m3 = round(_parse_float(_txt(self.COL_M3)), 3)
            rows.append({
                "num_assure": _txt(self.COL_NUM_ASS),
                "cle_assure": _txt(self.COL_CLE_ASS),
                "nom": _txt(self.COL_NOM),
                "cin": _txt(self.COL_CIN),
                "m1": m1,
                "m2": m2,
                "m3": m3,
                "total_brut": round(m1 + m2 + m3, 3),
            })
        return rows

    def _recalc_all_rows(self) -> None:
        t_sal = self._sp_taux_sal.value()
        t_pat = self._sp_taux_pat.value()
        t_at = self._sp_taux_at.value()

        tot_m1 = tot_m2 = tot_m3 = tot_brut = 0.0
        self._updating_table = True
        try:
            for r in range(self._table.rowCount()):
                page = (r // DS_LINES_PER_PAGE) + 1
                ligne = (r % DS_LINES_PER_PAGE) + 1
                it_p = self._table.item(r, self.COL_PAGE)
                it_l = self._table.item(r, self.COL_LIGNE)
                if it_p:
                    it_p.setText(f"{page:03d}")
                if it_l:
                    it_l.setText(f"{ligne:02d}")

                def _num(col: int) -> float:
                    it = self._table.item(r, col)
                    return round(_parse_float(it.text() if it else ""), 3)

                m1 = _num(self.COL_M1)
                m2 = _num(self.COL_M2)
                m3 = _num(self.COL_M3)
                tot = round(m1 + m2 + m3, 3)
                c_sal = round(tot * t_sal / 100.0, 3)
                c_pat = round(tot * (t_pat + t_at) / 100.0, 3)
                c_tot = round(c_sal + c_pat, 3)

                for col, val in [
                    (self.COL_TOT, tot), (self.COL_SAL, c_sal),
                    (self.COL_PAT, c_pat), (self.COL_COT, c_tot),
                ]:
                    it = self._table.item(r, col)
                    if it:
                        it.setText(f"{val:.3f}")

                tot_m1 += m1
                tot_m2 += m2
                tot_m3 += m3
                tot_brut += tot
        finally:
            self._updating_table = False

        n = self._table.rowCount()
        nb_pages = max(1, math.ceil(n / DS_LINES_PER_PAGE)) if n else 0
        cot_sal = round(tot_brut * t_sal / 100.0, 3)
        cot_pat = round(tot_brut * t_pat / 100.0, 3)
        cot_at = round(tot_brut * t_at / 100.0, 3)
        cot_tot = round(cot_sal + cot_pat + cot_at, 3)

        self._lbl_totals.setText(
            f"Effectif : {n} ({nb_pages} p.)  |  "
            f"M1 : {_fmt_dt(tot_m1)} D · M2 : {_fmt_dt(tot_m2)} D · M3 : {_fmt_dt(tot_m3)} D  |  "
            f"Total Brut : {_fmt_dt(tot_brut)} D  |  "
            f"CNSS Sal. ({t_sal:.2f}%) : {_fmt_dt(cot_sal)} D  |  "
            f"Pat. ({t_pat:.2f}%) : {_fmt_dt(cot_pat)} D  |  "
            f"AT ({t_at:.2f}%) : {_fmt_dt(cot_at)} D  |  "
            f"TOTAL À PAYER : {_fmt_dt(cot_tot)} D"
        )
        self._refresh_ds_preview()

    def _refresh_ds_preview(self) -> None:
        emp8, cle2 = parse_cnss_affiliation(self._ed_affil.text())
        code_exp = self._ed_code_exp.text().strip() or "0000"
        rows = self._collect_rows()
        fname = format_cnss_ds_filename(emp8, cle2, code_exp, self._trimestre, self._annee)
        lines = build_cnss_ds_lines(emp8, cle2, code_exp, self._trimestre, self._annee, rows)
        errs, warns = validate_cnss_rows(emp8, cle2, code_exp, rows)

        self._lbl_ds_info.setText(
            f"Fichier DS officiel : {fname}  |  {len(lines)} ligne(s)  |  Longueur fixe : {DS_RECORD_LEN} car./ligne"
        )
        ruler = (
            "12345678|90|1234|T|AAAA|PAG|LG|12345678|90|"
            + "IDENTITE (60 CARACTERES)".ljust(60, ".")
            + "|CIN8____|BRUT_MILL.|RESERVE___|"
        )
        preview = [
            f"Règle repère ({DS_RECORD_LEN} car. sans séparateurs '|') :",
            ruler,
            "-" * DS_RECORD_LEN,
            *lines,
        ]
        self._txt_ds_preview.setPlainText("\n".join(preview))

        if errs:
            self._lbl_ds_status.setStyleSheet("color:#B91C1C; font-weight:600;")
            self._lbl_ds_status.setText(
                f"❌ {len(errs)} erreur(s) bloquante(s), {len(warns)} avertissement(s) : " + " · ".join(errs[:3])
            )
        elif warns:
            self._lbl_ds_status.setStyleSheet("color:#B45309; font-weight:600;")
            self._lbl_ds_status.setText(
                f"⚠️ Fichier générable mais {len(warns)} avertissement(s) : " + " · ".join(warns[:3])
            )
        else:
            self._lbl_ds_status.setStyleSheet("color:#047857; font-weight:600;")
            self._lbl_ds_status.setText("✅ Aucune anomalie détectée : fichier DS 122 caractères prêt pour dépôt CD / e-CNSS.")

    def _run_validation_dialog(self) -> bool:
        emp8, cle2 = parse_cnss_affiliation(self._ed_affil.text())
        code_exp = self._ed_code_exp.text().strip() or "0000"
        rows = self._collect_rows()
        errs, warns = validate_cnss_rows(emp8, cle2, code_exp, rows)
        if not errs and not warns:
            styled_info(
                self,
                "Contrôle CNSS réussi",
                f"✅ Toutes les vérifications sont conformes ({len(rows)} salarié(s), "
                f"enregistrement fixe {DS_RECORD_LEN} caractères).",
            )
            return True
        msg_parts: list[str] = []
        if errs:
            msg_parts.append("❌ Erreurs bloquantes :\n• " + "\n• ".join(errs))
        if warns:
            msg_parts.append("⚠️ Avertissements :\n• " + "\n• ".join(warns[:15]))
            if len(warns) > 15:
                msg_parts.append(f"... et {len(warns) - 15} autre(s) avertissement(s).")
        styled_warning(self, "Rapport de contrôle CNSS", "\n\n".join(msg_parts))
        return not errs

    # ── Exports : PDF Manuel / Fichier DS / Dossier CD complet / Excel ───────
    def _export_pdf(self, mode_cd: Optional[bool] = None) -> None:
        rows = self._collect_rows()
        if not rows:
            styled_warning(self, "Vide", "Aucun salarié à imprimer.")
            return
        use_cd = self._rb_cd.isChecked() if mode_cd is None else mode_cd
        emp8, cle2 = parse_cnss_affiliation(self._ed_affil.text())
        code_exp = self._ed_code_exp.text().strip() or "0000"
        ds_name = format_cnss_ds_filename(emp8, cle2, code_exp, self._trimestre, self._annee)
        suffix = "Bordereau_CD" if use_cd else "Declaration_Manuelle_I16"
        default_name = f"CNSS_T{self._trimestre}_{self._annee}_{suffix}.pdf"
        path, _ = QFileDialog.getSaveFileName(self, "Enregistrer la Déclaration CNSS (PDF)", default_name, "PDF (*.pdf)")
        if not path:
            return
        try:
            generer_cnss_trimestrielle_pdf(
                output_path=path,
                societe_info=self._societe_info,
                num_emp=emp8,
                cle_emp=cle2,
                code_exp=code_exp,
                trimestre=self._trimestre,
                annee=self._annee,
                rows=rows,
                taux_sal=self._sp_taux_sal.value(),
                taux_pat=self._sp_taux_pat.value(),
                taux_at=self._sp_taux_at.value(),
                mode_cd=use_cd,
                filename_ds=ds_name,
                include_i16_pages=True,
            )
            styled_info(self, "PDF généré", f"Déclaration trimestrielle CNSS enregistrée :\n{path}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        except Exception as e:
            logger.error(f"_export_pdf CNSS: {e}", exc_info=True)
            styled_critical(self, "Erreur PDF", str(e))

    def _export_ds_file(self) -> None:
        emp8, cle2 = parse_cnss_affiliation(self._ed_affil.text())
        code_exp = self._ed_code_exp.text().strip() or "0000"
        rows = self._collect_rows()
        errs, warns = validate_cnss_rows(emp8, cle2, code_exp, rows)
        if errs:
            styled_warning(self, "Erreurs bloquantes", "Corrigez avant génération :\n• " + "\n• ".join(errs))
            return
        if warns:
            ok = styled_question(
                self,
                "Avertissements CNSS",
                f"{len(warns)} avertissement(s) détecté(s) (ex: {warns[0]}).\n\n"
                "Voulez-vous tout de même générer le fichier DS ?",
            )
            if not ok:
                return

        default_name = format_cnss_ds_filename(emp8, cle2, code_exp, self._trimestre, self._annee)
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Enregistrer le fichier DS (Support Magnétique CD / e-CNSS)",
            default_name,
            "Fichier DS CNSS (*);;Fichier texte (*.txt)",
        )
        if not path:
            return
        try:
            lines = build_cnss_ds_lines(emp8, cle2, code_exp, self._trimestre, self._annee, rows)
            content = "\r\n".join(lines) + "\r\n"
            Path(path).write_bytes(content.encode("ascii", errors="replace"))
            styled_info(
                self,
                "Fichier DS généré",
                f"✅ Fichier DS CNSS généré avec succès :\n{path}\n\n"
                f"• {len(lines)} enregistrement(s) de {DS_RECORD_LEN} caractères exactement.\n"
                "• Prêt pour gravure sur CD ou téléchargement sur le portail e-CNSS.",
            )
        except Exception as e:
            logger.error(f"_export_ds_file: {e}", exc_info=True)
            styled_critical(self, "Erreur génération DS", str(e))

    def _export_cd_package(self) -> None:
        emp8, cle2 = parse_cnss_affiliation(self._ed_affil.text())
        code_exp = self._ed_code_exp.text().strip() or "0000"
        rows = self._collect_rows()
        errs, warns = validate_cnss_rows(emp8, cle2, code_exp, rows)
        if errs:
            styled_warning(self, "Erreurs bloquantes", "Corrigez avant préparation du CD :\n• " + "\n• ".join(errs))
            return
        if warns:
            ok = styled_question(
                self,
                "Avertissements CNSS",
                f"{len(warns)} avertissement(s) détecté(s) (ex: {warns[0]}).\n\n"
                "Continuer la préparation du dossier CD ?",
            )
            if not ok:
                return

        base_dir = QFileDialog.getExistingDirectory(self, "Choisir le dossier de destination pour le CD CNSS")
        if not base_dir:
            return
        try:
            folder_name = f"CNSS_CD_T{self._trimestre}_{self._annee}_{emp8}_{cle2}"
            out_dir = Path(base_dir) / folder_name
            out_dir.mkdir(parents=True, exist_ok=True)

            ds_name = format_cnss_ds_filename(emp8, cle2, code_exp, self._trimestre, self._annee)
            ds_path = out_dir / ds_name
            lines = build_cnss_ds_lines(emp8, cle2, code_exp, self._trimestre, self._annee, rows)
            ds_path.write_bytes(("\r\n".join(lines) + "\r\n").encode("ascii", errors="replace"))

            recap_txt = build_cnss_recap_cd_text(
                societe_info=self._societe_info,
                num_emp=emp8,
                cle_emp=cle2,
                code_exp=code_exp,
                trimestre=self._trimestre,
                annee=self._annee,
                filename_ds=ds_name,
                rows=rows,
                taux_sal=self._sp_taux_sal.value(),
                taux_pat=self._sp_taux_pat.value(),
                taux_at=self._sp_taux_at.value(),
            )
            recap_path = out_dir / f"RECAP_CD_T{self._trimestre}_{self._annee}.txt"
            recap_path.write_text(recap_txt, encoding="utf-8")

            pdf_path = out_dir / f"Bordereau_CD_CNSS_T{self._trimestre}_{self._annee}.pdf"
            generer_cnss_trimestrielle_pdf(
                output_path=str(pdf_path),
                societe_info=self._societe_info,
                num_emp=emp8,
                cle_emp=cle2,
                code_exp=code_exp,
                trimestre=self._trimestre,
                annee=self._annee,
                rows=rows,
                taux_sal=self._sp_taux_sal.value(),
                taux_pat=self._sp_taux_pat.value(),
                taux_at=self._sp_taux_at.value(),
                mode_cd=True,
                filename_ds=ds_name,
                include_i16_pages=True,
            )

            styled_info(
                self,
                "Dossier CD CNSS prêt",
                f"✅ Dossier prêt à graver sur CD créé :\n{out_dir}\n\n"
                f"1. {ds_name} ({len(lines)} lignes × {DS_RECORD_LEN} car.) — à graver à la racine du CD\n"
                f"2. {pdf_path.name} — Bordereau d'accompagnement CD + État I16 à imprimer et signer\n"
                f"3. {recap_path.name} — Fiche de contrôle texte",
            )
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(out_dir)))
        except Exception as e:
            logger.error(f"_export_cd_package: {e}", exc_info=True)
            styled_critical(self, "Erreur préparation CD", str(e))

    def _export_excel(self) -> None:
        rows = self._collect_rows()
        if not rows:
            styled_warning(self, "Vide", "Aucun salarié à exporter.")
            return
        emp8, cle2 = parse_cnss_affiliation(self._ed_affil.text())
        code_exp = self._ed_code_exp.text().strip() or "0000"
        default_name = f"CNSS_Trimestrielle_T{self._trimestre}_{self._annee}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "Exporter Déclaration CNSS (Excel)", default_name, "Excel (*.xlsx)")
        if not path:
            return
        try:
            exporter_cnss_trimestrielle_excel(
                output_path=path,
                societe_info=self._societe_info,
                num_emp=emp8,
                cle_emp=cle2,
                code_exp=code_exp,
                trimestre=self._trimestre,
                annee=self._annee,
                rows=rows,
                taux_sal=self._sp_taux_sal.value(),
                taux_pat=self._sp_taux_pat.value(),
                taux_at=self._sp_taux_at.value(),
            )
            styled_info(self, "Excel exporté", f"Fichier Excel enregistré :\n{path}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        except Exception as e:
            logger.error(f"_export_excel CNSS: {e}", exc_info=True)
            styled_critical(self, "Erreur Excel", str(e))
