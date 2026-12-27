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
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional, Sequence

from PySide6.QtCore import Qt, QUrl, Slot
from PySide6.QtGui import QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QCheckBox,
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
    """Génère le PDF officiel CNSS Tunisie (A4 Paysage) :
      - Page 1 : Modèle officiel **I 3** — Etat Récapitulatif des Salaires Déclarés
      - Pages suivantes : Modèle officiel **I 16** — Déclaration Trimestrielle des Salariés et des Salaires (12 lignes/page)
    """
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen import canvas as rl_canvas

    from documents_salaries_pdf import _draw_cnss_bilingual_header
    from paie_pdf_qt import montant_en_lettres

    page_w, page_h = landscape(A4)  # 297 x 210 mm
    m1_i, m2_i, m3_i = TRIMESTRES_META[trimestre][1]
    m1_nom = MOIS_NOMS.get(m1_i, "1er mois")
    m2_nom = MOIS_NOMS.get(m2_i, "2ème mois")
    m3_nom = MOIS_NOMS.get(m3_i, "3ème mois")

    e8 = normalize_digits(num_emp, 8)
    c2 = normalize_digits(cle_emp, 2)
    x4 = normalize_digits(code_exp, 4)
    # Format officiel 6+2 chiffres pour l'affiliation employeur (ex: 686393-21)
    aff_core = e8[2:] if e8.startswith("00") else e8.lstrip("0") or e8[-6:]
    aff_display = f"{aff_core.zfill(6)}-{c2}"

    tot_m1 = round(sum(float(r.get("m1", 0.0) or 0.0) for r in rows), 3)
    tot_m2 = round(sum(float(r.get("m2", 0.0) or 0.0) for r in rows), 3)
    tot_m3 = round(sum(float(r.get("m3", 0.0) or 0.0) for r in rows), 3)
    tot_brut = round(sum(float(r.get("total_brut", 0.0) or 0.0) for r in rows), 3)
    taux_ss = round(taux_sal + taux_pat, 2)
    cot_ss = round(tot_brut * taux_ss / 100.0, 3)
    cot_at = round(tot_brut * taux_at / 100.0, 3)
    tot_cot = round(cot_ss + cot_at, 3)
    nb_pages_i16 = max(1, math.ceil(len(rows) / DS_LINES_PER_PAGE)) if rows else 0

    emp_nom = str(societe_info.get("raison_sociale", "") or "").strip()
    emp_mf = str(societe_info.get("identifiant_fiscal", "") or "").strip()
    emp_adr = str(societe_info.get("adresse", "") or "").strip()
    emp_ville = str(societe_info.get("ville", "") or "").strip()
    emp_cp = str(societe_info.get("code_postal", "") or "").strip()
    emp_nat = str(societe_info.get("nature_dossier", "") or "").strip().upper()
    is_pp = emp_nat == "PP"
    date_jour = datetime.now().strftime("%d/%m/%Y")

    # Effectif permanents / occasionnels
    nb_occ = sum(1 for r in rows if "occ" in str(r.get("categorie", "") or "").lower())
    nb_perm = len(rows) - nb_occ

    c = rl_canvas.Canvas(output_path, pagesize=(page_w, page_h))
    c.setTitle(f"Déclaration Trimestrielle CNSS T{trimestre}/{annee} — I3 & I16")

    def _draw_wrapped(
        x: float, y_top: float, w: float, text: str,
        font: str = "Helvetica", size: float = 8.0,
        leading: float = 9.5, max_lines: int = 2, align: str = "left",
    ) -> None:
        if not text:
            return
        c.setFont(font, size)
        lines = simpleSplit(text, font, size, max(10.0, w))[:max_lines]
        for i_l, ln in enumerate(lines):
            yy = y_top - i_l * leading
            if align == "center":
                c.drawCentredString(x + w / 2.0, yy, ln)
            elif align == "right":
                c.drawRightString(x + w, yy, ln)
            else:
                c.drawString(x, yy, ln)

    # =========================================================================
    #  PAGE 1 : FORMULAIRE OFFICIEL CNSS I 3 — ETAT RECAPITULATIF DES SALAIRES
    # =========================================================================
    mx = 15 * mm
    usable_w = page_w - 2 * mx  # 267 mm

    # En-tête officiel CNSS bilingue avec logo transparent
    y_after_hdr = _draw_cnss_bilingual_header(c, page_w, page_h, mx)

    # Titre officiel centré
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 13.5)
    c.drawCentredString(page_w / 2.0, y_after_hdr - 9 * mm, "Etat Récapitulatif des Salaires Déclarés")
    if mode_cd:
        ds_fn = filename_ds or format_cnss_ds_filename(e8, c2, x4, trimestre, annee)
        c.setFont("Helvetica-Bold", 8.2)
        c.setFillColor(colors.HexColor("#1D4ED8"))
        c.drawCentredString(
            page_w / 2.0, y_after_hdr - 14.5 * mm,
            f"Bordereau d'accompagnement Support Magnétique (CD / e-CNSS) — Fichier : {ds_fn} ({len(rows)} enreg.)",
        )
        c.setFillColor(colors.black)

    # Coordonnées des 2 colonnes principales (gauche: 112 mm, écart: 6 mm, droite: 149 mm)
    left_x = mx
    left_w = 112 * mm
    right_x = left_x + left_w + 6 * mm
    right_w = usable_w - left_w - 6 * mm

    top_row_y = y_after_hdr - 20 * mm

    # ── Bloc Haut-Gauche 1 : Trimestre et année | Numéro Employeur | BR ──
    t1_h_hdr = 9.5 * mm
    t1_h_val = 9.5 * mm
    t1_tot_h = t1_h_hdr + t1_h_val
    t1_y = top_row_y - t1_tot_h
    c1_w, c2_w, c3_w = 30 * mm, 66 * mm, 16 * mm

    c.setStrokeColor(colors.black)
    c.setLineWidth(1.2)
    c.rect(left_x, t1_y, left_w, t1_tot_h, stroke=1, fill=0)
    c.setLineWidth(0.9)
    c.line(left_x, t1_y + t1_h_val, left_x + left_w, t1_y + t1_h_val)
    c.line(left_x + c1_w, t1_y, left_x + c1_w, top_row_y)
    c.line(left_x + c1_w + c2_w, t1_y, left_x + c1_w + c2_w, top_row_y)

    c.setFont("Helvetica", 8.5)
    c.drawCentredString(left_x + c1_w / 2, top_row_y - 4.0 * mm, "Trimestre")
    c.drawCentredString(left_x + c1_w / 2, top_row_y - 7.8 * mm, "et année")
    c.drawCentredString(left_x + c1_w + c2_w / 2, top_row_y - 5.8 * mm, "Numéro Employeur")
    c.drawCentredString(left_x + c1_w + c2_w + c3_w / 2, top_row_y - 5.8 * mm, "BR")

    c.setFont("Helvetica-Bold", 10.5)
    c.drawCentredString(left_x + c1_w / 2, t1_y + 3.2 * mm, f"T{trimestre} / {annee}")
    c.drawCentredString(left_x + c1_w + c2_w / 2, t1_y + 3.2 * mm, aff_display)

    # ── Bloc Haut-Gauche 2 : Nombre de salariés | Permanents | Occasionnels | Total ──
    t2_top = t1_y - 3.5 * mm
    t2_h_hdr = 7.5 * mm
    t2_h_val = 9.5 * mm
    t2_tot_h = t2_h_hdr + t2_h_val
    t2_y = t2_top - t2_tot_h
    s1_w, s2_w, s3_w, s4_w = 30 * mm, 27 * mm, 28 * mm, 27 * mm

    c.setLineWidth(1.2)
    c.rect(left_x, t2_y, left_w, t2_tot_h, stroke=1, fill=0)
    c.setLineWidth(0.9)
    c.line(left_x + s1_w, t2_y, left_x + s1_w, t2_top)
    c.line(left_x + s1_w, t2_y + t2_h_val, left_x + left_w, t2_y + t2_h_val)
    c.line(left_x + s1_w + s2_w, t2_y, left_x + s1_w + s2_w, t2_top)
    c.line(left_x + s1_w + s2_w + s3_w, t2_y, left_x + s1_w + s2_w + s3_w, t2_top)

    c.setFont("Helvetica", 8.5)
    c.drawCentredString(left_x + s1_w / 2, t2_y + t2_tot_h / 2 + 1.2 * mm, "Nombre de")
    c.drawCentredString(left_x + s1_w / 2, t2_y + t2_tot_h / 2 - 2.6 * mm, "salariés")
    c.drawCentredString(left_x + s1_w + s2_w / 2, t2_top - 4.8 * mm, "Permanents")
    c.drawCentredString(left_x + s1_w + s2_w + s3_w / 2, t2_top - 4.8 * mm, "Occasionnels")
    c.drawCentredString(left_x + s1_w + s2_w + s3_w + s4_w / 2, t2_top - 4.8 * mm, "Total")

    c.setFont("Helvetica-Bold", 10.5)
    c.drawCentredString(left_x + s1_w + s2_w / 2, t2_y + 3.2 * mm, str(nb_perm))
    c.drawCentredString(left_x + s1_w + s2_w + s3_w / 2, t2_y + 3.2 * mm, str(nb_occ))
    c.drawCentredString(left_x + s1_w + s2_w + s3_w + s4_w / 2, t2_y + 3.2 * mm, str(len(rows)))

    # ── Bloc Haut-Droit : Nom et adresse de l'employeur ──
    emp_box_h = top_row_y - t2_y
    c.setLineWidth(1.2)
    c.rect(right_x, t2_y, right_w, emp_box_h, stroke=1, fill=0)
    c.setFont("Helvetica", 8.8)
    c.drawCentredString(right_x + right_w / 2, top_row_y - 4.5 * mm, "Nom et adresse de l'employeur")
    if is_pp:
        c.setFont("Helvetica-Bold", 13.0)
        c.drawString(right_x + 3.5 * mm, top_row_y - 12 * mm, "P P")
    text_x_emp = right_x + (18 * mm if is_pp else 6 * mm)
    c.setFont("Helvetica-Bold", 11.0)
    c.drawString(text_x_emp, top_row_y - 13 * mm, emp_nom[:60])
    adr_full = ", ".join(p for p in (emp_adr, emp_cp, emp_ville) if p)
    _draw_wrapped(text_x_emp, top_row_y - 20 * mm, right_w - 22 * mm, adr_full, font="Helvetica", size=9.0, leading=11.0, max_lines=2)
    if emp_mf:
        c.setFont("Helvetica", 8.5)
        c.drawString(text_x_emp, t2_y + 3.5 * mm, f"Matricule fiscal : {emp_mf}    |    Code exploitation : {x4}")

    # ── Rangée Centrale : Réservé CNSS (gauche) + Décompte cotisations (droite) ──
    mid_top = t2_y - 5.5 * mm
    mid_h = 52 * mm
    mid_y = mid_top - mid_h

    # Timbre vertical I 3 dans la marge gauche
    c.saveState()
    c.translate(mx - 4.5 * mm, mid_y + 10 * mm)
    c.rotate(90)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(0, 0, "I 3")
    c.restoreState()

    # Bloc gauche : Réservé aux services de la CNSS
    c.setLineWidth(1.2)
    c.rect(left_x, mid_y, left_w, mid_h, stroke=1, fill=0)
    c.setFont("Helvetica-Bold", 9.0)
    c.drawCentredString(left_x + left_w / 2, mid_top - 5.2 * mm, "Réservé aux services de la CNSS")
    c.setFont("Helvetica", 8.5)
    c.drawString(left_x + 3.5 * mm, mid_top - 12 * mm, "Montant payé : ......................................   le ......................")

    pay_opts = [
        "Espèces",
        "Chèque n° ....................................  sur ..........................",
        "Virement sur ...................................................................",
        "Mandat n° .......................................................................",
        "Traite avalisée par ..........................................................",
    ]
    c.setLineWidth(0.75)
    for i_p, p_lbl in enumerate(pay_opts):
        yp = mid_top - (19.5 + i_p * 6.8) * mm
        c.rect(left_x + 4.5 * mm, yp - 0.6 * mm, 3.6 * mm, 3.6 * mm, stroke=1, fill=0)
        c.drawString(left_x + 10.5 * mm, yp, p_lbl)

    # Bloc droit : Tableau Salaires déclarés | Taux de cotisation | Montant à payer
    dec_h_hdr = 6.5 * mm
    dec_h_row = 7.8 * mm
    dec_tot_h = dec_h_hdr + 2 * dec_h_row
    dec_y = mid_top - dec_tot_h
    d1_w, d2_w, d3_w, d4_w = 48 * mm, 38 * mm, 16 * mm, right_w - (48 + 38 + 16) * mm

    c.setLineWidth(1.2)
    c.rect(right_x, dec_y, right_w, dec_tot_h, stroke=1, fill=0)
    c.setLineWidth(0.9)
    # Ligne sous en-tête
    c.line(right_x, mid_top - dec_h_hdr, right_x + right_w, mid_top - dec_h_hdr)
    # Séparation entre Sécurité sociale et Accidents du travail (colonnes 2, 3, 4)
    c.line(right_x + d1_w, dec_y + dec_h_row, right_x + right_w, dec_y + dec_h_row)
    # Colonnes verticales
    c.line(right_x + d1_w, dec_y, right_x + d1_w, mid_top)
    c.line(right_x + d1_w + d2_w, dec_y, right_x + d1_w + d2_w, mid_top - dec_h_hdr)
    c.line(right_x + d1_w + d2_w + d3_w, dec_y, right_x + d1_w + d2_w + d3_w, mid_top)

    c.setFont("Helvetica", 8.5)
    c.drawCentredString(right_x + d1_w / 2, mid_top - 4.5 * mm, "Salaires déclarés")
    c.drawCentredString(right_x + d1_w + (d2_w + d3_w) / 2, mid_top - 4.5 * mm, "Taux de cotisation")
    c.drawCentredString(right_x + d1_w + d2_w + d3_w + d4_w / 2, mid_top - 4.5 * mm, "Montant à payer")

    # Valeurs tableau cotisations
    c.setFont("Helvetica-Bold", 10.5)
    c.drawCentredString(right_x + d1_w / 2, dec_y + dec_h_row - 1.0 * mm, _fmt_dt(tot_brut))

    c.setFont("Helvetica", 8.5)
    c.drawString(right_x + d1_w + 2.5 * mm, dec_y + dec_h_row + 2.5 * mm, "Sécurité sociale")
    c.drawString(right_x + d1_w + 2.5 * mm, dec_y + 2.5 * mm, "Accidents du travail")

    c.setFont("Helvetica-Bold", 8.8)
    c.drawCentredString(right_x + d1_w + d2_w + d3_w / 2, dec_y + dec_h_row + 2.5 * mm, f"{taux_ss:.2f}%")
    c.drawCentredString(right_x + d1_w + d2_w + d3_w / 2, dec_y + 2.5 * mm, f"{taux_at:.2f}%")

    c.setFont("Helvetica-Bold", 9.5)
    c.drawRightString(right_x + right_w - 3 * mm, dec_y + dec_h_row + 2.5 * mm, _fmt_dt(cot_ss))
    c.drawRightString(right_x + right_w - 3 * mm, dec_y + 2.5 * mm, _fmt_dt(cot_at))

    # 3 cases sous le tableau : Cotisations / Pénalités (+ Nombre de jours de retard) / Total à payer
    box_x = right_x + d1_w + d2_w + d3_w
    box_w = d4_w
    box_h = 7.6 * mm

    # Cotisations
    y_cot = dec_y - 10.5 * mm
    c.setLineWidth(1.1)
    c.rect(box_x, y_cot, box_w, box_h, stroke=1, fill=0)
    c.setFont("Helvetica", 8.8)
    c.drawRightString(box_x - 3 * mm, y_cot + 2.3 * mm, "Cotisations")
    c.setFont("Helvetica-Bold", 9.5)
    c.drawRightString(box_x + box_w - 3 * mm, y_cot + 2.3 * mm, _fmt_dt(tot_cot))

    # Pénalités + Nombre de jours de retard
    y_pen = y_cot - 10.2 * mm
    c.rect(right_x + 8 * mm, y_pen, 62 * mm, box_h, stroke=1, fill=0)
    c.setFont("Helvetica", 8.5)
    c.drawString(right_x + 11 * mm, y_pen + 2.3 * mm, "Nombre de jours de retard :")
    c.rect(box_x, y_pen, box_w, box_h, stroke=1, fill=0)
    c.drawRightString(box_x - 3 * mm, y_pen + 2.3 * mm, "Pénalités")

    # Total à payer
    y_tot = y_pen - 10.2 * mm
    c.setLineWidth(1.3)
    c.rect(box_x, y_tot, box_w, box_h + 1.0 * mm, stroke=1, fill=0)
    c.setFont("Helvetica-Bold", 9.2)
    c.drawRightString(box_x - 3 * mm, y_tot + 2.8 * mm, "Total à payer")
    c.setFont("Helvetica-Bold", 10.5)
    c.drawRightString(box_x + box_w - 3 * mm, y_tot + 2.8 * mm, _fmt_dt(tot_cot))

    # ── Pied de page officiel I 3 : Arrêté en toutes lettres + Fait à / Signature ──
    y_arr = mid_y - 9.5 * mm
    c.setFont("Helvetica", 8.8)
    c.drawString(
        mx, y_arr,
        "La présente déclaration de salaires certifiée sincère et conforme à nos documents comptables est arrêtée à la somme de :",
    )
    lettres_cot = f"{montant_en_lettres(tot_cot)} ({_fmt_dt(tot_cot)} DT)"
    c.setLineWidth(0.5)
    c.setDash(1, 2)
    c.line(mx, y_arr - 7.5 * mm, page_w - mx, y_arr - 7.5 * mm)
    c.line(mx, y_arr - 14.5 * mm, page_w - mx, y_arr - 14.5 * mm)
    c.setDash()
    _draw_wrapped(mx + 2 * mm, y_arr - 5.8 * mm, usable_w - 4 * mm, lettres_cot, font="Helvetica-Bold", size=9.2, leading=19.8, max_lines=2)

    y_sig = y_arr - 23.5 * mm
    c.setFont("Helvetica-Bold", 8.8)
    c.drawString(right_x + 4 * mm, y_sig, f"Fait à  {emp_ville or '.....................................'}   le  {date_jour}")
    c.drawCentredString(right_x + right_w * 0.58, y_sig - 6.0 * mm, "Signature et cachet de l'employeur")

    c.showPage()

    # =========================================================================
    #  PAGES SUIVANTES : FORMULAIRE OFFICIEL CNSS I 16 (12 LIGNES / PAGE)
    # =========================================================================
    if include_i16_pages and rows:
        rep_m1 = 0.0
        rep_m2 = 0.0
        rep_m3 = 0.0
        rep_tot = 0.0

        for p_idx in range(nb_pages_i16):
            chunk = rows[p_idx * DS_LINES_PER_PAGE : (p_idx + 1) * DS_LINES_PER_PAGE]
            page_num = p_idx + 1
            is_last = page_num == nb_pages_i16

            mx16 = 10 * mm
            uw16 = page_w - 2 * mx16  # 277 mm
            top16 = page_h - 9 * mm

            # En-tête officiel I 16
            c.setFillColor(colors.black)
            c.setFont("Helvetica", 6.8)
            c.drawCentredString(mx16 + 26 * mm, top16, "REPUBLIQUE TUNISIENNE")
            c.drawCentredString(mx16 + 26 * mm, top16 - 3.0 * mm, "MINISTERE DES AFFAIRES SOCIALES")
            c.drawCentredString(mx16 + 26 * mm, top16 - 6.0 * mm, "CAISSE NATIONALE DE SECURITE SOCIALE")
            c.drawCentredString(mx16 + 26 * mm, top16 - 9.0 * mm, "49. Av. TAIEB MHIRI - TUNIS - Tel : 71. 796. 744")

            c.setFont("Helvetica-Bold", 12.2)
            c.drawCentredString(page_w / 2.0 + 14 * mm, top16 - 2.0 * mm, "DECLARATION TRIMESTRIELLE DES SALARIES ET DES SALAIRES")
            c.setFont("Helvetica", 8.0)
            c.drawCentredString(
                page_w / 2.0 + 14 * mm, top16 - 6.5 * mm,
                "doit être remise à la Caisse sous peine de pénalités dans les 15 premiers jours qui suivent le trimestre",
            )

            # 3 cadres d'identification
            id_top = top16 - 14.5 * mm
            id_h = 24.0 * mm
            id_y = id_top - id_h

            # Cadre 1 (gauche: 56 mm) : N° Employeur / BR | Trimestre / Page N° | Année
            b1_w = 56 * mm
            c.setLineWidth(1.1)
            c.rect(mx16, id_y, b1_w, id_h, stroke=1, fill=0)
            c.setLineWidth(0.8)
            r_h = id_h / 3.0
            c.line(mx16, id_y + r_h, mx16 + b1_w, id_y + r_h)
            c.line(mx16, id_y + 2 * r_h, mx16 + b1_w, id_y + 2 * r_h)
            c.line(mx16 + b1_w / 2.0, id_y, mx16 + b1_w / 2.0, id_y + 2 * r_h)

            c.setFont("Helvetica", 7.2)
            c.drawString(mx16 + 2 * mm, id_top - 4.5 * mm, "N° Employeur :")
            c.setFont("Helvetica-Bold", 8.8)
            c.drawString(mx16 + 22 * mm, id_top - 4.8 * mm, aff_display)

            c.setFont("Helvetica", 7.2)
            c.drawString(mx16 + 2 * mm, id_y + r_h + 2.8 * mm, "BR :")
            c.drawString(mx16 + b1_w / 2.0 + 2 * mm, id_y + r_h + 2.8 * mm, f"Trimestre :  {trimestre}")
            c.drawString(mx16 + 2 * mm, id_y + 2.8 * mm, f"Page N° :  {page_num:02d}/{nb_pages_i16:02d}")
            c.drawString(mx16 + b1_w / 2.0 + 2 * mm, id_y + 2.8 * mm, f"Année :  {annee}")

            # Cadre 2 (milieu: 42 mm) : Code d'exploitation / Matricule fiscal
            b2_x = mx16 + b1_w + 4 * mm
            b2_w = 42 * mm
            c.setLineWidth(1.1)
            c.rect(b2_x, id_y, b2_w, id_h, stroke=1, fill=0)
            c.setLineWidth(0.8)
            c.line(b2_x, id_y + id_h / 2.0, b2_x + b2_w, id_y + id_h / 2.0)

            c.setFont("Helvetica", 7.2)
            c.drawCentredString(b2_x + b2_w / 2.0, id_top - 3.6 * mm, "Code d'exploitation")
            c.setFont("Helvetica-Bold", 9.0)
            c.drawCentredString(b2_x + b2_w / 2.0, id_y + id_h / 2.0 + 2.2 * mm, x4)

            c.setFont("Helvetica", 7.2)
            c.drawCentredString(b2_x + b2_w / 2.0, id_y + id_h / 2.0 - 3.4 * mm, "Matricule fiscal")
            c.setFont("Helvetica-Bold", 8.0)
            c.drawCentredString(b2_x + b2_w / 2.0, id_y + 2.2 * mm, emp_mf[:22])

            # Cadre 3 (droite) : NOM ET ADRESSE DE L'EMPLOYEUR
            b3_x = b2_x + b2_w + 10 * mm
            b3_w = mx16 + uw16 - b3_x
            c.setFont("Helvetica-Bold", 8.8)
            c.drawCentredString(b3_x + b3_w / 2.0, id_top + 1.8 * mm, "NOM ET ADRESSE DE L'EMPLOYEUR")
            c.setLineWidth(1.1)
            c.rect(b3_x, id_y, b3_w, id_h, stroke=1, fill=0)
            c.setFont("Helvetica-Bold", 10.0)
            c.drawString(b3_x + 4 * mm, id_top - 6.5 * mm, emp_nom[:62])
            adr_line = ", ".join(p for p in (emp_adr, emp_cp, emp_ville) if p)
            _draw_wrapped(b3_x + 4 * mm, id_top - 12.5 * mm, b3_w - 8 * mm, adr_line, font="Helvetica", size=8.3, leading=10.0, max_lines=2)

            # ── Tableau officiel I 16 (En-tête 2 niveaux + 12 lignes numérotées) ──
            tbl_top = id_y - 3.0 * mm
            hdr_h1 = 12.0 * mm
            hdr_h2 = 6.5 * mm
            hdr_tot = hdr_h1 + hdr_h2
            row_h = 8.4 * mm
            tbl_h = hdr_tot + DS_LINES_PER_PAGE * row_h
            tbl_y = tbl_top - tbl_h

            # Largeurs des colonnes (somme = 277 mm)
            # N°Ordre(10), Mat(26), Clé(8), Identité(77), N°Emp(15), Catég(24), M1(28), M2(28), M3(28), Total(33)
            col_ws = [10 * mm, 26 * mm, 8 * mm, 77 * mm, 15 * mm, 24 * mm, 28 * mm, 28 * mm, 28 * mm, 33 * mm]
            xs = [mx16]
            for cw in col_ws:
                xs.append(xs[-1] + cw)

            # Timbre vertical I 16 dans la marge gauche
            c.saveState()
            c.translate(mx16 - 3.5 * mm, tbl_y + 28 * mm)
            c.rotate(90)
            c.setFont("Helvetica-Bold", 8.5)
            c.drawString(0, 0, "I 16")
            c.restoreState()

            # Cadre extérieur + lignes horizontales
            c.setLineWidth(1.2)
            c.rect(mx16, tbl_y, uw16, tbl_h, stroke=1, fill=0)
            c.setLineWidth(1.0)
            c.line(mx16, tbl_top - hdr_tot, mx16 + uw16, tbl_top - hdr_tot)
            # Sous-ligne d'en-tête pour REMUNERATION MENSUELLE + TOTAL GENERAL
            c.line(xs[6], tbl_top - hdr_h1, xs[10], tbl_top - hdr_h1)
            c.setLineWidth(0.65)
            for li in range(1, DS_LINES_PER_PAGE):
                yy = tbl_top - hdr_tot - li * row_h
                c.line(mx16, yy, mx16 + uw16, yy)

            # Lignes verticales
            c.setLineWidth(0.8)
            for ci in (1, 3, 4, 5, 6, 9):
                c.line(xs[ci], tbl_y, xs[ci], tbl_top)
            # Séparation Matricule / clé (uniquement sous la zone de titre)
            c.setLineWidth(0.55)
            c.line(xs[2], tbl_y, xs[2], tbl_top - hdr_tot)
            # Séparation M1 / M2 / M3 (sous REMUNERATION MENSUELLE)
            c.setLineWidth(0.8)
            c.line(xs[7], tbl_y, xs[7], tbl_top - hdr_h1)
            c.line(xs[8], tbl_y, xs[8], tbl_top - hdr_h1)

            # Titres colonnes
            c.setFont("Helvetica-Bold", 7.3)
            c.drawCentredString((xs[0] + xs[1]) / 2, tbl_top - 7.5 * mm, "N°")
            c.drawCentredString((xs[0] + xs[1]) / 2, tbl_top - 11.2 * mm, "Ordre")
            c.drawCentredString((xs[1] + xs[3]) / 2, tbl_top - 6.8 * mm, "MATRICULE DE")
            c.drawCentredString((xs[1] + xs[3]) / 2, tbl_top - 10.5 * mm, "L'ASSURE")
            c.setFont("Helvetica", 7.0)
            c.drawCentredString((xs[2] + xs[3]) / 2, tbl_top - 15.8 * mm, "clé")

            c.setFont("Helvetica-Bold", 8.0)
            c.drawCentredString((xs[3] + xs[4]) / 2, tbl_top - 9.8 * mm, "IDENTITE DU SALARIE (1)")
            c.setFont("Helvetica-Bold", 7.0)
            c.drawCentredString((xs[4] + xs[5]) / 2, tbl_top - 6.5 * mm, "N°")
            c.drawCentredString((xs[4] + xs[5]) / 2, tbl_top - 9.8 * mm, "chez")
            c.drawCentredString((xs[4] + xs[5]) / 2, tbl_top - 13.0 * mm, "l'Emp")

            c.drawCentredString((xs[5] + xs[6]) / 2, tbl_top - 6.5 * mm, "Categ")
            c.drawCentredString((xs[5] + xs[6]) / 2, tbl_top - 9.8 * mm, "Profession")
            c.drawCentredString((xs[5] + xs[6]) / 2, tbl_top - 13.0 * mm, "nelle")

            c.setFont("Helvetica-Bold", 8.0)
            c.drawCentredString((xs[6] + xs[9]) / 2, tbl_top - 4.8 * mm, "REMUNERATION MENSUELLE")
            c.setFont("Helvetica", 6.8)
            c.drawString(xs[6] + 2 * mm, tbl_top - 10.2 * mm, f"Reports : {_fmt_dt(rep_m1)}" if p_idx > 0 else "Reports des Montants")
            if p_idx > 0:
                c.drawRightString(xs[8] - 2 * mm, tbl_top - 10.2 * mm, _fmt_dt(rep_m2))
                c.drawRightString(xs[9] - 2 * mm, tbl_top - 10.2 * mm, _fmt_dt(rep_m3))

            c.setFont("Helvetica-Bold", 7.5)
            c.drawCentredString((xs[6] + xs[7]) / 2, tbl_top - hdr_h1 - 4.3 * mm, f"1er mois ({m1_nom[:4]})")
            c.drawCentredString((xs[7] + xs[8]) / 2, tbl_top - hdr_h1 - 4.3 * mm, f"2ème mois ({m2_nom[:4]})")
            c.drawCentredString((xs[8] + xs[9]) / 2, tbl_top - hdr_h1 - 4.3 * mm, f"3ème mois ({m3_nom[:4]})")

            c.setFont("Helvetica-Bold", 8.0)
            c.drawCentredString((xs[9] + xs[10]) / 2, tbl_top - 6.8 * mm, "TOTAL GENERAL")
            if p_idx > 0:
                c.setFont("Helvetica-Bold", 7.8)
                c.drawRightString(xs[10] - 2 * mm, tbl_top - hdr_h1 - 4.5 * mm, _fmt_dt(rep_tot))

            # 12 lignes numérotées
            page_m1 = page_m2 = page_m3 = page_tot = 0.0
            for l_idx in range(DS_LINES_PER_PAGE):
                row_bot = tbl_top - hdr_tot - (l_idx + 1) * row_h
                y_mid = row_bot + 2.8 * mm

                c.setFont("Helvetica-Bold", 8.0)
                c.drawCentredString((xs[0] + xs[1]) / 2, y_mid, str(l_idx + 1))

                if l_idx < len(chunk):
                    r = chunk[l_idx]
                    a8 = normalize_digits(r.get("num_assure", ""), 8)
                    ac2 = normalize_digits(r.get("cle_assure", ""), 2)
                    vm1 = round(float(r.get("m1", 0.0) or 0.0), 3)
                    vm2 = round(float(r.get("m2", 0.0) or 0.0), 3)
                    vm3 = round(float(r.get("m3", 0.0) or 0.0), 3)
                    vtot = round(float(r.get("total_brut", 0.0) or 0.0), 3)
                    page_m1 += vm1
                    page_m2 += vm2
                    page_m3 += vm3
                    page_tot += vtot

                    c.setFont("Helvetica", 8.2)
                    if a8 != "00000000":
                        c.drawCentredString((xs[1] + xs[2]) / 2, y_mid, a8)
                        c.drawCentredString((xs[2] + xs[3]) / 2, y_mid, ac2)
                    nom_sal = str(r.get("nom", "") or "").strip()
                    c.setFont("Helvetica-Bold", 7.8)
                    c.drawString(xs[3] + 2.0 * mm, y_mid, nom_sal[:42])
                    c.setFont("Helvetica", 7.5)
                    num_emp_int = str(r.get("num_interne", "") or (p_idx * DS_LINES_PER_PAGE + l_idx + 1))
                    c.drawCentredString((xs[4] + xs[5]) / 2, y_mid, num_emp_int[:8])
                    cat_p = str(r.get("categorie", "") or r.get("poste", "") or "")[:14]
                    c.drawCentredString((xs[5] + xs[6]) / 2, y_mid, cat_p)

                    c.setFont("Helvetica", 8.2)
                    if vm1:
                        c.drawRightString(xs[7] - 2.0 * mm, y_mid, _fmt_dt(vm1))
                    if vm2:
                        c.drawRightString(xs[8] - 2.0 * mm, y_mid, _fmt_dt(vm2))
                    if vm3:
                        c.drawRightString(xs[9] - 2.0 * mm, y_mid, _fmt_dt(vm3))
                    c.setFont("Helvetica-Bold", 8.3)
                    c.drawRightString(xs[10] - 2.0 * mm, y_mid, _fmt_dt(vtot))

            rep_m1 = round(rep_m1 + page_m1, 3)
            rep_m2 = round(rep_m2 + page_m2, 3)
            rep_m3 = round(rep_m3 + page_m3, 3)
            rep_tot = round(rep_tot + page_tot, 3)

            # ── Pied de page officiel I 16 ──
            # Case Total à reporter (ou Total Général sur la dernière page)
            tot_box_h = 8.5 * mm
            tot_box_y = tbl_y - tot_box_h - 1.5 * mm
            c.setLineWidth(1.2)
            c.rect(xs[9], tot_box_y, col_ws[9], tot_box_h, stroke=1, fill=0)
            c.setFont("Helvetica-Bold", 8.5)
            c.drawRightString(xs[9] - 3 * mm, tot_box_y + 2.8 * mm, "Total général" if is_last else "Total à reporter")
            c.setFont("Helvetica-Bold", 9.5)
            c.drawRightString(xs[10] - 2.5 * mm, tot_box_y + 2.8 * mm, _fmt_dt(rep_tot))

            # Certifié sincère + arrêté en toutes lettres (sur la dernière page)
            c.setFont("Helvetica", 7.8)
            c.drawString(
                mx16, tbl_y - 4.8 * mm,
                "Certifié sincère et conforme à nos documents comptables et arrêté à la somme de : (en toutes lettres) (2)",
            )
            c.setLineWidth(0.6)
            c.line(mx16, tbl_y - 9.2 * mm, xs[6] - 4 * mm, tbl_y - 9.2 * mm)
            if is_last:
                c.setFont("Helvetica-Bold", 8.2)
                c.drawString(mx16 + 1 * mm, tbl_y - 8.2 * mm, montant_en_lettres(tot_brut)[:95])

            # Notes officielles (1) et (2) + Signature
            c.setFont("Helvetica-Bold", 6.8)
            c.drawString(mx16, tbl_y - 14.5 * mm, "(1) l'identité doit être conforme à la carte d'assuré ou à l'extrait de naissance.")
            c.drawString(mx16, tbl_y - 18.2 * mm, "(2) L'arrêté doit correspondre au total des salaires déclarés pendant le trimestre (à indiquer sur la dernière page).")

            c.setFont("Helvetica-Bold", 8.2)
            c.drawString(xs[6] - 12 * mm, tbl_y - 14.5 * mm, f"Fait à  {emp_ville or '..........................'}   le  {date_jour}")
            c.drawCentredString((xs[6] + xs[10]) / 2.0 + 4 * mm, tbl_y - 18.5 * mm, "Cachet et signature de l'Entreprise")
            c.setFont("Helvetica-Bold", 6.8)
            c.drawCentredString((xs[6] + xs[10]) / 2.0 + 4 * mm, tbl_y - 21.8 * mm, "(sur toutes les pages)")

            c.showPage()

    c.save()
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
                    "code_postal": soc.code_postal or "",
                    "ville": soc.ville or "",
                    "nature_dossier": getattr(soc, "nature_dossier", None) or "PM",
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
        hdr.setStyleSheet(f"font-size: 12pt; color: {COLORS['text_primary']};")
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
        self._ed_affil.setPlaceholderText("Ex: 686393-21")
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
        self._lbl_ds_info.setStyleSheet(f"font-weight:600; color:{COLORS['primary_light'] if COLORS['bg'] == '#020617' else COLORS['primary_dark']};")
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
        self._btn_pdf_manuel.clicked.connect(lambda: self._export_pdf(mode_cd=self._rb_cd.isChecked()))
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
            from utils_fiscal import active_declarations_for_year
            active_decl_ids = list(active_declarations_for_year(session, self.societe_id, self._annee).keys())
            q_paie = session.query(PaieMensuelle).filter(
                PaieMensuelle.societe_id == self.societe_id,
                PaieMensuelle.annee == self._annee,
                PaieMensuelle.mois.in_(mois_list),
            )
            if active_decl_ids:
                q_paie = q_paie.filter(
                    (PaieMensuelle.declaration_id.is_(None))
                    | (PaieMensuelle.declaration_id.in_(active_decl_ids))
                )
            lignes = q_paie.order_by(PaieMensuelle.salarie_nom.asc(), PaieMensuelle.mois.asc()).all()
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

                t_cnss = float(getattr(l, "taux_cnss", 0.0) or 0.0)
                if t_cnss <= 0.0:
                    continue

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
                brut_raw = round(float(l.salaire_brut or 0.0), 3)
                # Exclure les primes exonérées de CNSS (reconstituer l'assiette soumise si retenue_cnss < brut * taux)
                p_non_cnss = float(getattr(l, "primes_non_cnss", 0.0) or 0.0)
                if p_non_cnss > 0.0:
                    brut = round(max(0.0, brut_raw - p_non_cnss), 3)
                else:
                    ret_cnss = float(getattr(l, "retenue_cnss", 0.0) or 0.0)
                    if ret_cnss <= 0.0 and brut_raw > 0.0:
                        brut = 0.0
                    elif ret_cnss > 0.0 and abs(brut_raw * (t_cnss / 100.0) - ret_cnss) > 0.05:
                        brut = min(brut_raw, round(ret_cnss / (t_cnss / 100.0), 3))
                    else:
                        brut = brut_raw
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
                it.setBackground(QColor(COLORS['surface_alt']))
                it.setForeground(QColor(COLORS['text_secondary']))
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


def charger_lignes_cnss_depuis_paie(
    session: Any,
    societe_id: int,
    annee: int,
    trimestre: int,
) -> tuple[list[dict[str, Any]], dict[int, dict[str, Any]]]:
    """Agrège les 3 mois de `PaieMensuelle` du trimestre pour la déclaration CNSS.
    Retourne `(rows, mois_stats)` où `mois_stats[m] = {'nb': int, 'brut': float}`."""
    from models import PaieMensuelle, Tiers
    from utils_fiscal import active_declarations_for_year

    m1_i, m2_i, m3_i = TRIMESTRES_META[trimestre][1]
    mois_list = [m1_i, m2_i, m3_i]
    mois_stats: dict[int, dict[str, Any]] = {m: {"nb": 0, "brut": 0.0} for m in mois_list}

    active_decl_ids = list(active_declarations_for_year(session, societe_id, annee).keys())
    q_paie = session.query(PaieMensuelle).filter(
        PaieMensuelle.societe_id == societe_id,
        PaieMensuelle.annee == annee,
        PaieMensuelle.mois.in_(mois_list),
    )
    if active_decl_ids:
        q_paie = q_paie.filter(
            (PaieMensuelle.declaration_id.is_(None))
            | (PaieMensuelle.declaration_id.in_(active_decl_ids))
        )
    lignes = q_paie.order_by(PaieMensuelle.salarie_nom.asc(), PaieMensuelle.mois.asc()).all()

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

        t_cnss = float(getattr(l, "taux_cnss", 0.0) or 0.0)
        if t_cnss <= 0.0:
            continue
        if gkey not in grouped:
            a8, ac2 = parse_cnss_affiliation(mat_raw)
            grouped[gkey] = {
                "num_assure": a8 if a8 != "00000000" else "",
                "cle_assure": ac2 if a8 != "00000000" else "",
                "nom": nom,
                "cin": normalize_digits(cin_raw, 8) if cin_digits else "",
                "m1": 0.0,
                "m2": 0.0,
                "m3": 0.0,
            }
        rec = grouped[gkey]
        brut_raw = round(float(l.salaire_brut or 0.0), 3)
        p_non_cnss = float(getattr(l, "primes_non_cnss", 0.0) or 0.0)
        if p_non_cnss > 0.0:
            brut = round(max(0.0, brut_raw - p_non_cnss), 3)
        else:
            ret_cnss = float(getattr(l, "retenue_cnss", 0.0) or 0.0)
            if ret_cnss <= 0.0 and brut_raw > 0.0:
                brut = 0.0
            elif ret_cnss > 0.0 and abs(brut_raw * (t_cnss / 100.0) - ret_cnss) > 0.05:
                brut = min(brut_raw, round(ret_cnss / (t_cnss / 100.0), 3))
            else:
                brut = brut_raw
        if l.mois in mois_stats:
            mois_stats[l.mois]["nb"] += 1
            mois_stats[l.mois]["brut"] = round(mois_stats[l.mois]["brut"] + brut, 3)
        if l.mois == m1_i:
            rec["m1"] = round(rec["m1"] + brut, 3)
        elif l.mois == m2_i:
            rec["m2"] = round(rec["m2"] + brut, 3)
        elif l.mois == m3_i:
            rec["m3"] = round(rec["m3"] + brut, 3)

    rows = sorted(grouped.values(), key=lambda x: (x["nom"].upper(), x["num_assure"]))
    for idx_r, r_item in enumerate(rows):
        r_item["page"] = (idx_r // DS_LINES_PER_PAGE) + 1
        r_item["ligne"] = (idx_r % DS_LINES_PER_PAGE) + 1
        r_item["total_brut"] = round(r_item["m1"] + r_item["m2"] + r_item["m3"], 3)
        r_item["total"] = r_item["total_brut"]
    return rows, mois_stats


class CnssAssistantGenerationDialogQt(QDialog):
    """Fenêtre rapide de génération de la Déclaration Trimestrielle CNSS directement depuis la Paie mensuelle :
    choix du trimestre, synthèse des 3 mois pointés, et sélection des fichiers à générer."""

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
        today = date.today()
        self._annee = annee or today.year
        self._trimestre = trimestre or ((today.month - 1) // 3 + 1)
        self._societe_info: dict[str, Any] = {}
        self._rows: list[dict[str, Any]] = []
        self._taux_sal = 9.68
        self._taux_pat = 17.07
        self._taux_at = 0.0
        self._affil_raw = ""
        self._code_exp = "0000"

        self.setWindowTitle("💿 Déclaration Trimestrielle CNSS — Génération des fichiers")
        self.setMinimumWidth(640)
        self._load_societe_params()
        self._build_ui()
        self._refresh_trimestre_preview()

    def _load_societe_params(self) -> None:
        from config_manager import get_paie_config
        pcfg = get_paie_config()
        self._taux_sal = float(pcfg.get("taux_cnss_salarie", 9.68))
        self._taux_pat = float(pcfg.get("taux_cnss_patronale", 17.07))
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import Societe
            soc = session.get(Societe, self.societe_id)
            if soc is not None:
                self._societe_info = {
                    "raison_sociale": soc.raison_sociale or "",
                    "adresse": soc.adresse or "",
                    "ville": soc.ville or "",
                    "code_postal": soc.code_postal or "",
                    "identifiant_fiscal": soc.identifiant_fiscal or "",
                    "activite": soc.activite or "",
                }
                self._affil_raw = str(getattr(soc, "affiliation_cnss", "") or "").strip()
                def_sal = float(pcfg.get("taux_cnss_salarie", 9.68))
                def_pat = float(pcfg.get("taux_cnss_patronale", 17.07))
                if getattr(soc, "taux_cnss_salarie", None) is not None:
                    self._taux_sal = float(soc.taux_cnss_salarie)
                if getattr(soc, "taux_cnss_patronale", None) is not None:
                    self._taux_pat = float(soc.taux_cnss_patronale)
                # Harmonisation LF 2025/2026 si anciennes valeurs par défaut DB (9.18 / 16.57)
                if abs(self._taux_sal - 9.18) < 1e-4 and abs(def_sal - 9.68) < 1e-4:
                    self._taux_sal = def_sal
                if abs(self._taux_pat - 16.57) < 1e-4 and abs(def_pat - 17.07) < 1e-4:
                    self._taux_pat = def_pat
                self._taux_at = float(getattr(soc, "taux_accident_travail", 0.0) or 0.0)
        finally:
            session.close()

    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setContentsMargins(16, 14, 16, 14)
        vl.setSpacing(12)

        soc_nom = self._societe_info.get("raison_sociale", "")
        lbl_t = QLabel(f"💿 Déclaration Trimestrielle CNSS (DS) — {soc_nom}" if soc_nom else "💿 Déclaration Trimestrielle CNSS (DS)")
        lbl_t.setStyleSheet(f"font-size:12pt; font-weight:700; color:{COLORS['primary']};")
        vl.addWidget(lbl_t)

        # 1. Choix du trimestre & année
        grp_per = QGroupBox("1. Période de déclaration (données issues de la paie mensuelle)")
        gp = QVBoxLayout(grp_per)
        gp.setSpacing(8)

        row_p = QHBoxLayout()
        row_p.addWidget(QLabel("<b>Année :</b>"))
        self._sp_annee = QSpinBox()
        self._sp_annee.setRange(2020, 2035)
        self._sp_annee.setValue(self._annee)
        self._sp_annee.valueChanged.connect(self._on_period_changed)
        row_p.addWidget(self._sp_annee)

        row_p.addSpacing(14)
        row_p.addWidget(QLabel("<b>Trimestre :</b>"))
        self._cb_trim = QComboBox()
        for t_idx in (1, 2, 3, 4):
            m_a, m_b, m_c = TRIMESTRES_META[t_idx][1]
            self._cb_trim.addItem(f"T{t_idx} — {MOIS_NOMS[m_a]} · {MOIS_NOMS[m_b]} · {MOIS_NOMS[m_c]}", t_idx)
        self._cb_trim.setCurrentIndex(max(0, self._trimestre - 1))
        self._cb_trim.currentIndexChanged.connect(self._on_period_changed)
        row_p.addWidget(self._cb_trim, stretch=1)
        gp.addLayout(row_p)

        self._lbl_mois_summary = QLabel("")
        self._lbl_mois_summary.setWordWrap(True)
        self._lbl_mois_summary.setStyleSheet(
            "background:#F8FAFC; border:1px solid #CBD5E1; border-radius:6px; "
            "color:#1E293B; font-size:9pt; padding:8px 10px;"
        )
        gp.addWidget(self._lbl_mois_summary)

        self._lbl_ctrl_status = QLabel("")
        self._lbl_ctrl_status.setWordWrap(True)
        self._lbl_ctrl_status.setStyleSheet("font-size:8.8pt; font-weight:600;")
        gp.addWidget(self._lbl_ctrl_status)
        vl.addWidget(grp_per)

        # 2. Choix des fichiers à créer
        grp_files = QGroupBox("2. Fichiers à générer")
        gf = QVBoxLayout(grp_files)
        gf.setSpacing(6)

        self._chk_ds = QCheckBox("💿 Fichier magnétique DS (CD / e-CNSS — format officiel 122 car.)")
        self._chk_ds.setChecked(True)
        self._chk_pdf_cd = QCheckBox("📄 Bordereau de dépôt CD + État nominatif I16 (PDF)")
        self._chk_pdf_cd.setChecked(True)
        self._chk_pdf_man = QCheckBox("🖨️ Déclaration Manuelle CNSS (I16 + Bordereau PDF)")
        self._chk_pdf_man.setChecked(False)
        self._chk_recap_txt = QCheckBox("📝 Fiche de contrôle texte (RECAP_CD_*.txt)")
        self._chk_recap_txt.setChecked(True)
        self._chk_excel = QCheckBox("📊 Tableau de contrôle Excel (.xlsx)")
        self._chk_excel.setChecked(True)

        for chk in (self._chk_ds, self._chk_pdf_cd, self._chk_pdf_man, self._chk_recap_txt, self._chk_excel):
            gf.addWidget(chk)
        vl.addWidget(grp_files)

        # 3. Pied de fenêtre
        foot = QHBoxLayout()
        btn_detail = QPushButton("✏️ Ouvrir le tableau détaillé (édition)…")
        btn_detail.setStyleSheet(_btn_style(COLORS["info"]))
        btn_detail.clicked.connect(self._open_detailed_editor)
        foot.addWidget(btn_detail)

        foot.addStretch()
        self._btn_generate = QPushButton("🚀 Générer les fichiers sélectionnés…")
        self._btn_generate.setStyleSheet(_btn_style(COLORS["success"]))
        self._btn_generate.clicked.connect(self._on_generate_selected)
        foot.addWidget(self._btn_generate)

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(_btn_style("#64748B"))
        btn_close.clicked.connect(self.reject)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    @Slot()
    def _on_period_changed(self) -> None:
        self._annee = self._sp_annee.value()
        self._trimestre = int(self._cb_trim.currentData() or 1)
        self._refresh_trimestre_preview()

    def _refresh_trimestre_preview(self) -> None:
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            self._rows, m_stats = charger_lignes_cnss_depuis_paie(
                session, self.societe_id, self._annee, self._trimestre
            )
        finally:
            session.close()

        m1, m2, m3 = TRIMESTRES_META[self._trimestre][1]
        lines_html = []
        for m in (m1, m2, m3):
            st = m_stats[m]
            if st["nb"] > 0:
                lines_html.append(f"✅ <b>{MOIS_NOMS[m]} {self._annee}</b> : {st['nb']} salarié(s) · {_fmt_dt(st['brut'])} D")
            else:
                lines_html.append(f"⚠️ <b>{MOIS_NOMS[m]} {self._annee}</b> : aucune paie mensuelle saisie")

        tot_ass = round(sum(r["total"] for r in self._rows), 3)
        t_tot = self._taux_sal + self._taux_pat + self._taux_at
        cot_tot = round(tot_ass * (t_tot / 100.0), 3)
        lines_html.append(
            f"<br><b>Total T{self._trimestre}/{self._annee} :</b> {len(self._rows)} salarié(s)  |  "
            f"Assiette CNSS : <b>{_fmt_dt(tot_ass)} D</b>  |  "
            f"Cotisations ({t_tot:.2f} %) : <b>{_fmt_dt(cot_tot)} D</b>"
        )
        self._lbl_mois_summary.setText("<br>".join(lines_html))

        emp8, cle2 = parse_cnss_affiliation(self._affil_raw)
        errs, warns = validate_cnss_rows(emp8, cle2, self._code_exp, self._rows)
        if not self._rows:
            self._lbl_ctrl_status.setText("⚠️ Aucune ligne de paie sur ce trimestre — saisissez d'abord la paie mensuelle ou utilisez « Édition détaillée ».")
            self._lbl_ctrl_status.setStyleSheet("color:#B45309; font-weight:600; font-size:8.8pt;")
        elif errs:
            self._lbl_ctrl_status.setText(f"❌ {len(errs)} erreur(s) bloquante(s) : {errs[0]}")
            self._lbl_ctrl_status.setStyleSheet("color:#DC2626; font-weight:600; font-size:8.8pt;")
        elif warns:
            self._lbl_ctrl_status.setText(f"⚠️ Prêt avec {len(warns)} avertissement(s) (ex. {warns[0]})")
            self._lbl_ctrl_status.setStyleSheet("color:#B45309; font-weight:600; font-size:8.8pt;")
        else:
            self._lbl_ctrl_status.setText(f"✅ Contrôle CNSS OK — Affiliation {emp8}-{cle2} · Prêt à générer.")
            self._lbl_ctrl_status.setStyleSheet("color:#047857; font-weight:600; font-size:8.8pt;")

        self._btn_generate.setEnabled(len(self._rows) > 0)

    @Slot()
    def _open_detailed_editor(self) -> None:
        dlg = CnssTrimestrielleDialogQt(
            self,
            self.db_manager,
            societe_id=self.societe_id,
            annee=self._annee,
            trimestre=self._trimestre,
        )
        dlg.exec()
        self._load_societe_params()
        self._refresh_trimestre_preview()

    @Slot()
    def _on_generate_selected(self) -> None:
        if not any((
            self._chk_ds.isChecked(),
            self._chk_pdf_cd.isChecked(),
            self._chk_pdf_man.isChecked(),
            self._chk_recap_txt.isChecked(),
            self._chk_excel.isChecked(),
        )):
            styled_warning(self, "Sélection requise", "Veuillez cocher au moins un fichier à générer.")
            return

        emp8, cle2 = parse_cnss_affiliation(self._affil_raw)
        errs, warns = validate_cnss_rows(emp8, cle2, self._code_exp, self._rows)
        if errs:
            styled_warning(
                self, "Erreurs bloquantes CNSS",
                "Corrigez ces points (via la fiche Société / Salarié ou « Édition détaillée ») :\n• " + "\n• ".join(errs),
            )
            return
        if warns:
            if not styled_question(
                self, "Avertissements CNSS",
                f"{len(warns)} avertissement(s) détecté(s) (ex. {warns[0]}).\n\nPoursuivre la génération des fichiers ?",
            ):
                return

        base_dir = QFileDialog.getExistingDirectory(self, "Choisir le dossier de destination des fichiers CNSS")
        if not base_dir:
            return

        try:
            out_dir = Path(base_dir) / f"CNSS_T{self._trimestre}_{self._annee}_{emp8}_{cle2}"
            out_dir.mkdir(parents=True, exist_ok=True)
            ds_name = format_cnss_ds_filename(emp8, cle2, self._code_exp, self._trimestre, self._annee)
            created: list[str] = []

            if self._chk_ds.isChecked():
                ds_path = out_dir / ds_name
                lines = build_cnss_ds_lines(emp8, cle2, self._code_exp, self._trimestre, self._annee, self._rows)
                ds_path.write_bytes(("\r\n".join(lines) + "\r\n").encode("ascii", errors="replace"))
                created.append(f"💿 {ds_name} ({len(lines)} lignes)")

            if self._chk_pdf_cd.isChecked():
                p_cd = out_dir / f"Bordereau_CD_CNSS_T{self._trimestre}_{self._annee}.pdf"
                generer_cnss_trimestrielle_pdf(
                    output_path=str(p_cd),
                    societe_info=self._societe_info,
                    num_emp=emp8,
                    cle_emp=cle2,
                    code_exp=self._code_exp,
                    trimestre=self._trimestre,
                    annee=self._annee,
                    rows=self._rows,
                    taux_sal=self._taux_sal,
                    taux_pat=self._taux_pat,
                    taux_at=self._taux_at,
                    mode_cd=True,
                    filename_ds=ds_name,
                    include_i16_pages=True,
                )
                created.append(f"📄 {p_cd.name}")

            if self._chk_pdf_man.isChecked():
                p_man = out_dir / f"Declaration_Manuelle_CNSS_T{self._trimestre}_{self._annee}.pdf"
                generer_cnss_trimestrielle_pdf(
                    output_path=str(p_man),
                    societe_info=self._societe_info,
                    num_emp=emp8,
                    cle_emp=cle2,
                    code_exp=self._code_exp,
                    trimestre=self._trimestre,
                    annee=self._annee,
                    rows=self._rows,
                    taux_sal=self._taux_sal,
                    taux_pat=self._taux_pat,
                    taux_at=self._taux_at,
                    mode_cd=False,
                    include_i16_pages=True,
                )
                created.append(f"🖨️ {p_man.name}")

            if self._chk_recap_txt.isChecked():
                recap_txt = build_cnss_recap_cd_text(
                    societe_info=self._societe_info,
                    num_emp=emp8,
                    cle_emp=cle2,
                    code_exp=self._code_exp,
                    trimestre=self._trimestre,
                    annee=self._annee,
                    filename_ds=ds_name,
                    rows=self._rows,
                    taux_sal=self._taux_sal,
                    taux_pat=self._taux_pat,
                    taux_at=self._taux_at,
                )
                p_txt = out_dir / f"RECAP_CD_T{self._trimestre}_{self._annee}.txt"
                p_txt.write_text(recap_txt, encoding="utf-8")
                created.append(f"📝 {p_txt.name}")

            if self._chk_excel.isChecked():
                p_xl = out_dir / f"CNSS_T{self._trimestre}_{self._annee}.xlsx"
                exporter_cnss_trimestrielle_excel(
                    output_path=str(p_xl),
                    societe_info=self._societe_info,
                    num_emp=emp8,
                    cle_emp=cle2,
                    code_exp=self._code_exp,
                    trimestre=self._trimestre,
                    annee=self._annee,
                    rows=self._rows,
                    taux_sal=self._taux_sal,
                    taux_pat=self._taux_pat,
                    taux_at=self._taux_at,
                )
                created.append(f"📊 {p_xl.name}")

            styled_info(
                self, "Fichiers CNSS générés ✅",
                f"Dossier créé :\n{out_dir}\n\n" + "\n".join(created),
            )
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(out_dir)))
        except Exception as e:
            logger.error(f"CnssAssistantGenerationDialogQt._on_generate_selected: {e}", exc_info=True)
            styled_critical(self, "Erreur génération CNSS", str(e))
