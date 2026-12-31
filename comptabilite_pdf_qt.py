#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
comptabilite_pdf_qt.py — Exports officiels PDF A4 (Balance Générale 6 colonnes,
Bilan SCE Actif/Passif, Grand Livre) & Excel (.xlsx 4 feuilles) pour le Pack Comptabilité Générale.
"""

import html
from datetime import datetime
from typing import Any, Optional

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NAVY = colors.HexColor("#1B365D")
SLATE = colors.HexColor("#475569")
LIGHT_BG = colors.HexColor("#F1F5F9")
BORDER = colors.HexColor("#CBD5E1")
WHITE = colors.white


def _esc(val: Any) -> str:
    return html.escape(str(val or "").strip())


def _fmt_dt(val: Any) -> str:
    try:
        v = float(val or 0.0)
    except (ValueError, TypeError):
        v = 0.0
    return f"{v:,.3f}".replace(",", " ")


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("CT", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=13.5, leading=17, textColor=NAVY, alignment=TA_CENTER, spaceAfter=3),
        "sub": ParagraphStyle("CS", parent=base["Normal"], fontName="Helvetica", fontSize=9, leading=12, textColor=SLATE, alignment=TA_CENTER, spaceAfter=6),
        "h2": ParagraphStyle("CH2", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=10, leading=13, textColor=NAVY, spaceBefore=6, spaceAfter=3),
        "th": ParagraphStyle("CTH", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=WHITE, alignment=TA_CENTER),
        "td": ParagraphStyle("CTD", parent=base["Normal"], fontName="Helvetica", fontSize=8, leading=10.5, textColor=colors.black, alignment=TA_LEFT),
        "td_r": ParagraphStyle("CTDR", parent=base["Normal"], fontName="Helvetica", fontSize=8, leading=10.5, textColor=colors.black, alignment=TA_RIGHT),
        "bold": ParagraphStyle("CB", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=8.5, leading=11, textColor=NAVY, alignment=TA_LEFT),
        "small": ParagraphStyle("CSM", parent=base["Normal"], fontName="Helvetica", fontSize=7.5, leading=10, textColor=SLATE, alignment=TA_CENTER),
    }


def _header(st: dict[str, ParagraphStyle], societe: Any, titre: str, sous_titre: str) -> list[Any]:
    soc_nom = _esc(getattr(societe, "raison_sociale", None) or "Société")
    soc_mf = _esc(getattr(societe, "identifiant_fiscal", None) or "—")
    return [
        Paragraph(f"<b>{soc_nom}</b>  ·  MF : {soc_mf}", st["sub"]),
        Paragraph(titre, st["title"]),
        Paragraph(sous_titre, st["sub"]),
        HRFlowable(width="100%", thickness=1.0, color=NAVY),
        Spacer(1, 4 * mm),
    ]


def generer_balance_pdf(output_path: str, societe: Any, balance_data: dict[str, Any], exercice: int) -> str:
    """Génère la Balance Générale 6 colonnes (A4) en PDF."""
    st = _styles()
    doc = SimpleDocTemplate(output_path, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    eq_lbl = "ÉQUILIBRÉE ✅" if balance_data.get("equilibree") else "DÉSÉQUILIBRÉE ⚠️"
    story = _header(st, societe, f"BALANCE GÉNÉRALE DES COMPTES — EXERCICE {exercice}", f"Système Comptable des Entreprises (SCE Tunisie)  ·  Statut : {eq_lbl}")

    rows: list[list[Any]] = [[
        Paragraph("Compte", st["th"]),
        Paragraph("Intitulé du compte", st["th"]),
        Paragraph("Mvt Débit", st["th"]),
        Paragraph("Mvt Crédit", st["th"]),
        Paragraph("Solde Déb.", st["th"]),
        Paragraph("Solde Créd.", st["th"]),
    ]]
    for lg in balance_data.get("lignes", []):
        rows.append([
            Paragraph(_esc(lg["compte_numero"]), st["td"]),
            Paragraph(_esc(lg["compte_libelle"]), st["td"]),
            Paragraph(_fmt_dt(lg["mvt_debit"]), st["td_r"]),
            Paragraph(_fmt_dt(lg["mvt_credit"]), st["td_r"]),
            Paragraph(_fmt_dt(lg["solde_debiteur"]) if lg["solde_debiteur"] > 0 else "", st["td_r"]),
            Paragraph(_fmt_dt(lg["solde_crediteur"]) if lg["solde_crediteur"] > 0 else "", st["td_r"]),
        ])
    rows.append([
        Paragraph("<b>TOTAUX</b>", st["bold"]), "",
        Paragraph(f"<b>{_fmt_dt(balance_data.get('total_mvt_debit'))}</b>", st["td_r"]),
        Paragraph(f"<b>{_fmt_dt(balance_data.get('total_mvt_credit'))}</b>", st["td_r"]),
        Paragraph(f"<b>{_fmt_dt(balance_data.get('total_solde_debiteur'))}</b>", st["td_r"]),
        Paragraph(f"<b>{_fmt_dt(balance_data.get('total_solde_crediteur'))}</b>", st["td_r"]),
    ])
    tbl = Table(rows, colWidths=[22 * mm, 64 * mm, 24 * mm, 24 * mm, 24 * mm, 24 * mm], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
        ("BACKGROUND", (0, -1), (-1, -1), LIGHT_BG),
        ("SPAN", (0, -1), (1, -1)),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph(f"GestionDéclarations — Pack Comptabilité Générale SCE · Édité le {datetime.now().strftime('%d/%m/%Y à %H:%M')}", st["small"]))
    doc.build(story)
    return output_path


def generer_bilan_sce_pdf(output_path: str, societe: Any, bilan_data: dict[str, Any], exercice: int) -> str:
    """Génère le Bilan SCE Tunisien (Actif / Capitaux Propres & Passifs) en PDF A4."""
    st = _styles()
    doc = SimpleDocTemplate(output_path, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    eq_lbl = "ACTIF = PASSIF ✅" if bilan_data.get("equilibre") else "ÉCART DÉTECTÉ ⚠️"
    story = _header(st, societe, f"BILAN COMPTABLE SCE — EXERCICE {exercice}", f"Arrêté au 31/12/{exercice}  ·  Résultat net : {_fmt_dt(bilan_data.get('resultat_net'))} DT  ·  {eq_lbl}")

    def _section_tbl(title_s: str, items: list[dict[str, Any]], total_lbl: str, total_val: float) -> Table:
        rows: list[list[Any]] = [[Paragraph(title_s, st["th"]), Paragraph("Compte", st["th"]), Paragraph("Montant (DT)", st["th"])]]
        if not items:
            rows.append([Paragraph("Aucun mouvement", st["td"]), Paragraph("—", st["td"]), Paragraph("0.000", st["td_r"])])
        for it in items:
            rows.append([Paragraph(_esc(it["libelle"]), st["td"]), Paragraph(_esc(it["compte"]), st["td"]), Paragraph(_fmt_dt(it["montant"]), st["td_r"])])
        rows.append([Paragraph(f"<b>{total_lbl}</b>", st["bold"]), "", Paragraph(f"<b>{_fmt_dt(total_val)}</b>", st["td_r"])])
        t = Table(rows, colWidths=[114 * mm, 26 * mm, 40 * mm], repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
            ("BACKGROUND", (0, -1), (-1, -1), LIGHT_BG),
            ("SPAN", (0, -1), (1, -1)),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ]))
        return t

    def _grand_total_tbl(label: str, val: float) -> Table:
        t = Table([[Paragraph(f"<b>{label}</b>", st["bold"]), "", Paragraph(f"<b>{_fmt_dt(val)} DT</b>", st["td_r"])]], colWidths=[114 * mm, 26 * mm, 40 * mm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#DBEAFE")),
            ("GRID", (0, 0), (-1, -1), 0.6, NAVY),
            ("SPAN", (0, 0), (1, 0)),
            ("TOPPADDING", (0, 0), (-1, -1), 4.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
        ]))
        return t

    story.append(Paragraph("ACTIFS", st["h2"]))
    story.append(_section_tbl("Actifs Non Courants (Classe 2 — Net d'amortissements)", bilan_data.get("actifs_non_courants", []), "Sous-total Actifs Non Courants", bilan_data.get("total_actifs_non_courants", 0.0)))
    story.append(Spacer(1, 2.5 * mm))
    story.append(_section_tbl("Actifs Courants (Classes 3, 4 & 5 — Net de provisions)", bilan_data.get("actifs_courants", []), "Sous-total Actifs Courants", bilan_data.get("total_actifs_courants", 0.0)))
    story.append(Spacer(1, 2.5 * mm))
    story.append(_grand_total_tbl("TOTAL GÉNÉRAL ACTIF", bilan_data.get("total_actif", 0.0)))
    story.append(Spacer(1, 5 * mm))

    story.append(Paragraph("CAPITAUX PROPRES & PASSIFS (NCT 01)", st["h2"]))
    story.append(_section_tbl("Capitaux Propres & Résultat Net", bilan_data.get("capitaux_propres", []), "Sous-total Capitaux Propres", bilan_data.get("total_capitaux_propres", 0.0)))
    story.append(Spacer(1, 2.5 * mm))
    p_nc = bilan_data.get("passifs_non_courants")
    p_c = bilan_data.get("passifs_courants")
    if p_nc is not None or p_c is not None:
        story.append(_section_tbl("Passifs Non Courants (Classes 15 & 16)", p_nc or [], "Sous-total Passifs Non Courants", bilan_data.get("total_passifs_non_courants", 0.0)))
        story.append(Spacer(1, 2.5 * mm))
        story.append(_section_tbl("Passifs Courants (Classes 4 & 5 créditeurs)", p_c or [], "Sous-total Passifs Courants", bilan_data.get("total_passifs_courants", 0.0)))
    else:
        story.append(_section_tbl("Passifs (Classes 16, 4 & 5 créditeurs)", bilan_data.get("passifs", []), "Sous-total Passifs", bilan_data.get("total_passifs", 0.0)))
    story.append(Spacer(1, 2.5 * mm))
    story.append(_grand_total_tbl("TOTAL CAPITAUX PROPRES & PASSIFS", bilan_data.get("total_passif_cp", 0.0)))
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph(f"GestionDéclarations — Bilan SCE Tunisie (NCT 01) · Édité le {datetime.now().strftime('%d/%m/%Y à %H:%M')}", st["small"]))
    doc.build(story)
    return output_path


def generer_journal_general_pdf(output_path: str, societe: Any, ecritures: list[Any], exercice: int) -> str:
    """Génère le Journal Général chronologique (livre légal SCE Tunisie) en PDF A4."""
    st = _styles()
    doc = SimpleDocTemplate(output_path, pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    tot_d = 0.0
    tot_c = 0.0
    rows: list[list[Any]] = [[
        Paragraph("Date", st["th"]),
        Paragraph("Jnl", st["th"]),
        Paragraph("Pièce", st["th"]),
        Paragraph("Compte", st["th"]),
        Paragraph("Libellé / Tiers", st["th"]),
        Paragraph("Débit", st["th"]),
        Paragraph("Crédit", st["th"]),
    ]]
    for ecr in (ecritures or []):
        dt = str(getattr(ecr, "date_ecriture", "") or "")
        jnl = str(getattr(ecr, "journal_code", "") or "")
        piece = str(getattr(ecr, "numero_piece", "") or "")
        lib_e = str(getattr(ecr, "libelle", "") or "")
        for lg in (getattr(ecr, "lignes", None) or []):
            d = round(float(getattr(lg, "debit", 0.0) or 0.0), 3)
            c = round(float(getattr(lg, "credit", 0.0) or 0.0), 3)
            tot_d = round(tot_d + d, 3)
            tot_c = round(tot_c + c, 3)
            cpt = str(getattr(lg, "compte_numero", "") or "")
            tiers = str(getattr(lg, "tiers_nom", "") or "")
            lib_l = str(getattr(lg, "libelle", "") or lib_e)
            if tiers and tiers.lower() not in lib_l.lower():
                lib_l = f"{lib_l} ({tiers})"
            rows.append([
                Paragraph(_esc(dt), st["td"]),
                Paragraph(_esc(jnl), st["td"]),
                Paragraph(_esc(piece), st["td"]),
                Paragraph(_esc(cpt), st["td"]),
                Paragraph(_esc(lib_l), st["td"]),
                Paragraph(_fmt_dt(d) if d > 0 else "", st["td_r"]),
                Paragraph(_fmt_dt(c) if c > 0 else "", st["td_r"]),
            ])

    rows.append([
        Paragraph(f"<b>TOTAUX JOURNAL GÉNÉRAL ({len(ecritures or [])} écritures)</b>", st["bold"]),
        "", "", "", "",
        Paragraph(f"<b>{_fmt_dt(tot_d)}</b>", st["td_r"]),
        Paragraph(f"<b>{_fmt_dt(tot_c)}</b>", st["td_r"]),
    ])

    eq_lbl = "ÉQUILIBRÉ ✅" if abs(tot_d - tot_c) <= 0.005 else "ÉCART ⚠️"
    story = _header(
        st, societe,
        f"JOURNAL GÉNÉRAL — EXERCICE {exercice}",
        f"Livre légal chronologique SCE Tunisie  ·  {len(ecritures or [])} écriture(s)  ·  {eq_lbl}",
    )
    tbl = Table(rows, colWidths=[18 * mm, 12 * mm, 24 * mm, 19 * mm, 67 * mm, 23 * mm, 23 * mm], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.3, BORDER),
        ("BACKGROUND", (0, -1), (-1, -1), LIGHT_BG),
        ("SPAN", (0, -1), (4, -1)),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph(f"GestionDéclarations — Journal Général SCE · Édité le {datetime.now().strftime('%d/%m/%Y à %H:%M')}", st["small"]))
    doc.build(story)
    return output_path


def generer_grand_livre_pdf(output_path: str, societe: Any, gl_data: dict[str, Any], exercice: int) -> str:
    """Génère le Grand Livre Général (A4) en PDF."""
    st = _styles()
    doc = SimpleDocTemplate(output_path, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    story = _header(st, societe, f"GRAND LIVRE DES COMPTES — EXERCICE {exercice}", f"Total Débit : {_fmt_dt(gl_data.get('total_debit'))} DT  ·  Total Crédit : {_fmt_dt(gl_data.get('total_credit'))} DT")

    for cpt in gl_data.get("comptes", []):
        story.append(Paragraph(f"{_esc(cpt['compte_numero'])} — {_esc(cpt['compte_libelle'])}", st["h2"]))
        rows: list[list[Any]] = [[
            Paragraph("Date", st["th"]),
            Paragraph("Jnl", st["th"]),
            Paragraph("Pièce", st["th"]),
            Paragraph("Libellé", st["th"]),
            Paragraph("Let.", st["th"]),
            Paragraph("Débit", st["th"]),
            Paragraph("Crédit", st["th"]),
            Paragraph("Solde", st["th"]),
        ]]
        for m in cpt.get("mouvements", []):
            rows.append([
                Paragraph(_esc(m["date"]), st["td"]),
                Paragraph(_esc(m["journal"]), st["td"]),
                Paragraph(_esc(m["piece"]), st["td"]),
                Paragraph(_esc(m["libelle"]), st["td"]),
                Paragraph(_esc(m["lettrage"]), st["td"]),
                Paragraph(_fmt_dt(m["debit"]) if m["debit"] > 0 else "", st["td_r"]),
                Paragraph(_fmt_dt(m["credit"]) if m["credit"] > 0 else "", st["td_r"]),
                Paragraph(_fmt_dt(m["solde_progressif"]), st["td_r"]),
            ])
        rows.append([
            Paragraph("<b>Total compte</b>", st["bold"]), "", "", "", "",
            Paragraph(f"<b>{_fmt_dt(cpt['total_debit'])}</b>", st["td_r"]),
            Paragraph(f"<b>{_fmt_dt(cpt['total_credit'])}</b>", st["td_r"]),
            Paragraph(f"<b>{_fmt_dt(cpt['solde'])}</b>", st["td_r"]),
        ])
        t = Table(rows, colWidths=[19 * mm, 12 * mm, 22 * mm, 55 * mm, 10 * mm, 21 * mm, 21 * mm, 22 * mm], repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("GRID", (0, 0), (-1, -1), 0.3, BORDER),
            ("BACKGROUND", (0, -1), (-1, -1), LIGHT_BG),
            ("SPAN", (0, -1), (4, -1)),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        story.append(t)
        story.append(Spacer(1, 3 * mm))

    doc.build(story)
    return output_path


def exporter_comptabilite_excel(
    output_path: str,
    societe_nom: str,
    exercice: int,
    balance_data: dict[str, Any],
    bilan_data: dict[str, Any],
    gl_data: dict[str, Any],
    ecritures: Optional[list[Any]] = None,
) -> str:
    """Exporte la comptabilité SCE en Excel (.xlsx) sur 4 feuilles (Balance 6 col., Bilan SCE, Grand Livre, Journal Général)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    hdr_fill = PatternFill(start_color="1B365D", end_color="1B365D", fill_type="solid")
    hdr_font = Font(bold=True, color="FFFFFF", size=10)
    bold_font = Font(bold=True)
    num_fmt = "#,##0.000"

    def _hdr(ws, cols: list[str]):
        ws.append(cols)
        for i in range(1, len(cols) + 1):
            c = ws.cell(row=1, column=i)
            c.fill = hdr_fill
            c.font = hdr_font
            c.alignment = Alignment(horizontal="center", vertical="center")

    # 1. Balance Générale
    ws_b = wb.active
    assert ws_b is not None
    ws_b.title = "Balance 6 colonnes"
    _hdr(ws_b, ["Compte", "Libellé", "Classe", "Mvt Débit", "Mvt Crédit", "Solde Débiteur", "Solde Créditeur"])
    for lg in balance_data.get("lignes", []):
        ws_b.append([lg["compte_numero"], lg["compte_libelle"], lg["classe"], lg["mvt_debit"], lg["mvt_credit"], lg["solde_debiteur"], lg["solde_crediteur"]])
        for ci in range(4, 8):
            ws_b.cell(row=ws_b.max_row, column=ci).number_format = num_fmt
    ws_b.append(["TOTAL", societe_nom, exercice, balance_data["total_mvt_debit"], balance_data["total_mvt_credit"], balance_data["total_solde_debiteur"], balance_data["total_solde_crediteur"]])
    for ci in range(1, 8):
        ws_b.cell(row=ws_b.max_row, column=ci).font = bold_font
        if ci >= 4:
            ws_b.cell(row=ws_b.max_row, column=ci).number_format = num_fmt

    # 2. Bilan SCE (NCT 01)
    ws_bi = wb.create_sheet("Bilan SCE")
    _hdr(ws_bi, ["Section", "Compte", "Libellé", "Montant (DT)"])
    bilan_sections: tuple[tuple[str, str], ...] = (
        ("Actif Non Courant", "actifs_non_courants"),
        ("Actif Courant", "actifs_courants"),
        ("Capitaux Propres", "capitaux_propres"),
        ("Passif Non Courant", "passifs_non_courants"),
        ("Passif Courant", "passifs_courants"),
    )
    if "passifs_non_courants" not in bilan_data and "passifs_courants" not in bilan_data:
        bilan_sections = (
            ("Actif Non Courant", "actifs_non_courants"),
            ("Actif Courant", "actifs_courants"),
            ("Capitaux Propres", "capitaux_propres"),
            ("Passifs", "passifs"),
        )
    for sec, key in bilan_sections:
        for it in bilan_data.get(key, []):
            ws_bi.append([sec, it["compte"], it["libelle"], it["montant"]])
            ws_bi.cell(row=ws_bi.max_row, column=4).number_format = num_fmt
    ws_bi.append(["TOTAL ACTIF", "", "", bilan_data["total_actif"]])
    ws_bi.cell(row=ws_bi.max_row, column=1).font = bold_font
    ws_bi.cell(row=ws_bi.max_row, column=4).font = bold_font
    ws_bi.cell(row=ws_bi.max_row, column=4).number_format = num_fmt
    ws_bi.append(["TOTAL CAPITAUX PROPRES & PASSIFS", "", "", bilan_data["total_passif_cp"]])
    ws_bi.cell(row=ws_bi.max_row, column=1).font = bold_font
    ws_bi.cell(row=ws_bi.max_row, column=4).font = bold_font
    ws_bi.cell(row=ws_bi.max_row, column=4).number_format = num_fmt

    # 3. Grand Livre
    ws_gl = wb.create_sheet("Grand Livre")
    _hdr(ws_gl, ["Compte", "Date", "Journal", "Pièce", "Tiers", "Libellé", "Lettrage", "Débit", "Crédit", "Solde"])
    for cpt in gl_data.get("comptes", []):
        for m in cpt.get("mouvements", []):
            ws_gl.append([cpt["compte_numero"], m["date"], m["journal"], m["piece"], m["tiers"], m["libelle"], m["lettrage"], m["debit"], m["credit"], m["solde_progressif"]])
            for ci in range(8, 11):
                ws_gl.cell(row=ws_gl.max_row, column=ci).number_format = num_fmt

    # 4. Journal Général
    ws_jg = wb.create_sheet("Journal Général")
    _hdr(ws_jg, ["Date", "Journal", "Pièce", "Statut", "Compte", "Tiers", "Libellé", "Débit", "Crédit"])
    tot_jd = tot_jc = 0.0
    for ecr in (ecritures or []):
        dt = str(getattr(ecr, "date_ecriture", "") or "")
        jnl = str(getattr(ecr, "journal_code", "") or "")
        piece = str(getattr(ecr, "numero_piece", "") or "")
        statut = str(getattr(ecr, "statut", "") or "")
        lib_e = str(getattr(ecr, "libelle", "") or "")
        for lg in (getattr(ecr, "lignes", None) or []):
            d = round(float(getattr(lg, "debit", 0.0) or 0.0), 3)
            c = round(float(getattr(lg, "credit", 0.0) or 0.0), 3)
            tot_jd = round(tot_jd + d, 3)
            tot_jc = round(tot_jc + c, 3)
            ws_jg.append([
                dt, jnl, piece, statut,
                str(getattr(lg, "compte_numero", "") or ""),
                str(getattr(lg, "tiers_nom", "") or ""),
                str(getattr(lg, "libelle", "") or lib_e),
                d, c,
            ])
            ws_jg.cell(row=ws_jg.max_row, column=8).number_format = num_fmt
            ws_jg.cell(row=ws_jg.max_row, column=9).number_format = num_fmt
    ws_jg.append(["TOTAL", "", "", "", "", "", f"{len(ecritures or [])} écriture(s)", tot_jd, tot_jc])
    for ci in range(1, 10):
        ws_jg.cell(row=ws_jg.max_row, column=ci).font = bold_font
        if ci >= 8:
            ws_jg.cell(row=ws_jg.max_row, column=ci).number_format = num_fmt

    for ws in (ws_b, ws_bi, ws_gl, ws_jg):
        for idx_c, col in enumerate(ws.columns, 1):
            w = max((len(str(cell.value or "")) for cell in col), default=10)
            ws.column_dimensions[get_column_letter(idx_c)].width = min(44, max(12, w + 3))

    wb.save(output_path)
    return output_path
