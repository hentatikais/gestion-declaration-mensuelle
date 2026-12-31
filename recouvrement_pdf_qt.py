#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
recouvrement_pdf_qt.py — Générateur PDF des documents officiels de recouvrement & contentieux (Tunisie) :
  1. Mise en demeure (LRAR) — Société → Débiteur
  2. Demande de sommation / exploit — Société → Huissier Notaire
  3. Bordereau de transmission & mandat — Société → Société de Recouvrement / Maître (Avocat)
  4. Relevé de compte débiteur & chronologie complète des pièces/échanges
"""

import html
import os
import re
from datetime import date, datetime
from typing import Any, Optional

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

try:
    import arabic_reshaper  # type: ignore[import-untyped]
    from bidi.algorithm import get_display  # type: ignore[import-untyped]
    _ARABIC_OK = True
except Exception:
    _ARABIC_OK = False

_AR_FONT_REG: Optional[str] = None
_AR_FONT_BOLD: Optional[str] = None


def _ensure_arabic_fonts() -> tuple[str, str]:
    global _AR_FONT_REG, _AR_FONT_BOLD
    if _AR_FONT_REG is not None and _AR_FONT_BOLD is not None:
        return _AR_FONT_REG, _AR_FONT_BOLD
    for name, path in (
        ("RecArialAR", r"C:\Windows\Fonts\arial.ttf"),
        ("RecTahomaAR", r"C:\Windows\Fonts\tahoma.ttf"),
        ("RecDejaVuAR", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ):
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                _AR_FONT_REG = name
                break
            except Exception:
                pass
    for name, path in (
        ("RecArialAR-Bold", r"C:\Windows\Fonts\arialbd.ttf"),
        ("RecTahomaAR-Bold", r"C:\Windows\Fonts\tahomabd.ttf"),
        ("RecDejaVuAR-Bold", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ):
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                _AR_FONT_BOLD = name
                break
            except Exception:
                pass
    if _AR_FONT_REG is None:
        _AR_FONT_REG = "Helvetica"
    if _AR_FONT_BOLD is None:
        _AR_FONT_BOLD = _AR_FONT_REG
    return _AR_FONT_REG, _AR_FONT_BOLD


def _ar(text: Any) -> str:
    s = str(text or "")
    if not s:
        return ""
    if _ARABIC_OK and any("\u0600" <= ch <= "\u06FF" for ch in s):
        try:
            s_prot = re.sub(r"(\d)-(\d)", "\\1\u200e-\u200e\\2", s)
            return str(get_display(arabic_reshaper.reshape(s_prot))).replace("\u200e", "")
        except Exception:
            return s
    return s


def _montant_en_lettres_fr(val: float) -> str:
    try:
        from paie_pdf_qt import montant_en_lettres
        return montant_en_lettres(val or 0.0)
    except Exception:
        return _fmt_dt(val)

NAVY = colors.HexColor("#1B365D")
SLATE = colors.HexColor("#475569")
LIGHT_BG = colors.HexColor("#F1F5F9")
BORDER = colors.HexColor("#CBD5E1")
ACCENT_RED = colors.HexColor("#B91C1C")
WHITE = colors.white

STATUT_LABELS = {
    "AMIABLE": "Relance amiable",
    "MISE_EN_DEMEURE": "Mise en demeure (LRAR)",
    "HUISSIER": "Sommation / Huissier Notaire",
    "RECOUVREMENT_EXTERNE": "Société de recouvrement",
    "CONTENTIEUX": "Contentieux / Maître (Avocat)",
    "PROTOCOLE": "Protocole d'accord / Échéancier",
    "RECOUVRE": "Recouvré / Soldé",
    "IRRECOUVRABLE": "Créance irrécouvrable",
}

INTERVENANT_LABELS = {
    "INTERNE": "Gestion interne (Société)",
    "SOCIETE_RECOUVREMENT": "Société de recouvrement",
    "HUISSIER": "Huissier Notaire",
    "AVOCAT": "Maître (Avocat)",
}

TYPE_DOC_LABELS = {
    "RELANCE_AMIABLE": "Lettre de relance amiable",
    "MISE_EN_DEMEURE": "Mise en demeure (LRAR)",
    "AVIS_PAPILLON_REJET": "Avis de régularisation — Papillon de rejet",
    "DEMANDE_CNP_BANQUE": "Demande de CNP (ANR) à la Banque",
    "SUIVI_ARP_BANQUE": "Suivi ARP / Restitution Banque",
    "AVIS_REJET_BANQUE": "Avis d'impayé / Rejet bancaire (Traite)",
    "PROTET_HUISSIER": "Protêt faute de paiement (Huissier)",
    "SOMMATION_HUISSIER": "Sommation / Exploit d'Huissier",
    "CONSTAT_HUISSIER": "PV / Constat d'Huissier",
    "BORDEREAU_RECOUVREMENT": "Bordereau — Société de recouvrement",
    "MANDAT_AVOCAT": "Mandat / Transmission à Maître",
    "PROTOCOLE_ACCORD": "Protocole d'accord / Reconnaissance de dette",
    "REQUETE_INJONCTION": "Requête / Injonction de payer",
    "JUGEMENT": "Jugement / Titre exécutoire",
    "DECOMPTE_INTERETS": "Décompte complet & Intérêts légaux BCT",
    "QUITTANCE_PAIEMENT": "Quittance de règlement",
    "ATTESTATION_PAIEMENT": "Attestation de paiement (FR / AR / Bilingue)",
    "QUITTANCE_SOLDE": "Quittance / Mainlevée / Solde",
    "AUTRE": "Autre pièce justificative",
}

ACTEUR_LABELS = {
    "SOCIETE": "Société",
    "DEBITEUR": "Débiteur / Tiré",
    "BANQUE": "Banque",
    "SOCIETE_RECOUVREMENT": "Sté Recouvrement",
    "HUISSIER": "Huissier Notaire",
    "AVOCAT": "Maître (Avocat)",
    "TRIBUNAL": "Tribunal",
}


def _esc(val: Any) -> str:
    return html.escape(str(val or "").strip())


def _fmt_dt(val: Any) -> str:
    try:
        v = float(val or 0.0)
    except (ValueError, TypeError):
        v = 0.0
    return f"{v:,.3f} DT".replace(",", " ")


def _fmt_date_fr(val: Any) -> str:
    if val is None:
        return "—"
    if hasattr(val, "strftime"):
        return val.strftime("%d/%m/%Y")
    s = str(val).strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return f"{s[8:10]}/{s[5:7]}/{s[0:4]}"
    return _esc(s) if s else "—"


def _build_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "RecTitle", parent=base["Normal"], fontName="Helvetica-Bold",
            fontSize=14, leading=18, textColor=NAVY, alignment=TA_CENTER, spaceAfter=4,
        ),
        "subtitle": ParagraphStyle(
            "RecSub", parent=base["Normal"], fontName="Helvetica",
            fontSize=9.5, leading=13, textColor=SLATE, alignment=TA_CENTER, spaceAfter=8,
        ),
        "h2": ParagraphStyle(
            "RecH2", parent=base["Normal"], fontName="Helvetica-Bold",
            fontSize=10.5, leading=14, textColor=NAVY, spaceBefore=8, spaceAfter=4,
        ),
        "body": ParagraphStyle(
            "RecBody", parent=base["Normal"], fontName="Helvetica",
            fontSize=9.5, leading=14, textColor=colors.black, alignment=TA_JUSTIFY, spaceAfter=5,
        ),
        "left": ParagraphStyle(
            "RecLeft", parent=base["Normal"], fontName="Helvetica",
            fontSize=9, leading=12.5, textColor=colors.black, alignment=TA_LEFT,
        ),
        "right": ParagraphStyle(
            "RecRight", parent=base["Normal"], fontName="Helvetica",
            fontSize=9, leading=12.5, textColor=colors.black, alignment=TA_RIGHT,
        ),
        "bold": ParagraphStyle(
            "RecBold", parent=base["Normal"], fontName="Helvetica-Bold",
            fontSize=9, leading=12.5, textColor=colors.black, alignment=TA_LEFT,
        ),
        "th": ParagraphStyle(
            "RecTH", parent=base["Normal"], fontName="Helvetica-Bold",
            fontSize=8.5, leading=11, textColor=WHITE, alignment=TA_CENTER,
        ),
        "td": ParagraphStyle(
            "RecTD", parent=base["Normal"], fontName="Helvetica",
            fontSize=8.5, leading=11, textColor=colors.black, alignment=TA_LEFT,
        ),
        "td_r": ParagraphStyle(
            "RecTDR", parent=base["Normal"], fontName="Helvetica",
            fontSize=8.5, leading=11, textColor=colors.black, alignment=TA_RIGHT,
        ),
        "small": ParagraphStyle(
            "RecSmall", parent=base["Normal"], fontName="Helvetica",
            fontSize=8, leading=10.5, textColor=SLATE, alignment=TA_CENTER,
        ),
        "ar_title": ParagraphStyle(
            "RecArTitle", parent=base["Normal"], fontName=_ensure_arabic_fonts()[1],
            fontSize=14, leading=20, textColor=NAVY, alignment=TA_CENTER, spaceAfter=4,
        ),
        "ar_sub": ParagraphStyle(
            "RecArSub", parent=base["Normal"], fontName=_ensure_arabic_fonts()[0],
            fontSize=9.5, leading=14, textColor=SLATE, alignment=TA_CENTER, spaceAfter=6,
        ),
        "ar_body": ParagraphStyle(
            "RecArBody", parent=base["Normal"], fontName=_ensure_arabic_fonts()[0],
            fontSize=10, leading=16, textColor=colors.black, alignment=TA_RIGHT, spaceAfter=6,
        ),
        "ar_bold": ParagraphStyle(
            "RecArBold", parent=base["Normal"], fontName=_ensure_arabic_fonts()[1],
            fontSize=10, leading=15, textColor=NAVY, alignment=TA_RIGHT, spaceAfter=4,
        ),
    }


def _header_parties_block(
    st: dict[str, ParagraphStyle],
    societe: Any,
    right_title: str,
    right_lines: list[str],
) -> Table:
    soc_nom = _esc(getattr(societe, "raison_sociale", None) or "Société")
    soc_mf = _esc(getattr(societe, "identifiant_fiscal", None) or "—")
    soc_adr = _esc(getattr(societe, "adresse", None) or "")
    soc_tel = _esc(getattr(societe, "telephone", None) or "")
    left_html = f"<b>{soc_nom}</b><br/>MF : {soc_mf}"
    if soc_adr:
        left_html += f"<br/>{soc_adr}"
    if soc_tel:
        left_html += f"<br/>Tél : {soc_tel}"

    right_html = f"<b>{_esc(right_title)}</b><br/>" + "<br/>".join(_esc(x) for x in right_lines if x)

    tbl = Table(
        [[Paragraph(left_html, st["left"]), Paragraph(right_html, st["left"])]],
        colWidths=[86 * mm, 88 * mm],
    )
    tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (0, 0), (0, 0), LIGHT_BG),
        ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#F8FAFC")),
        ("BOX", (0, 0), (0, 0), 0.6, BORDER),
        ("BOX", (1, 0), (1, 0), 0.6, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    return tbl


def _factures_table(st: dict[str, ParagraphStyle], factures: list[Any], dossier: Any) -> Table:
    headers = [
        Paragraph("N° Facture", st["th"]),
        Paragraph("Date", st["th"]),
        Paragraph("Total TTC", st["th"]),
        Paragraph("Déjà réglé", st["th"]),
        Paragraph("Reste impayé", st["th"]),
    ]
    rows: list[list[Any]] = [headers]
    if factures:
        for f in factures:
            ttc = abs(float(getattr(f, "total_ttc", 0.0) or 0.0))
            paye = abs(float(getattr(f, "montant_paye", 0.0) or 0.0))
            reste = round(max(0.0, ttc - paye), 3)
            rows.append([
                Paragraph(_esc(getattr(f, "facture_numero", None) or f"#{getattr(f, 'id', '')}"), st["td"]),
                Paragraph(_fmt_date_fr(getattr(f, "date_facture", None)), st["td"]),
                Paragraph(_fmt_dt(ttc), st["td_r"]),
                Paragraph(_fmt_dt(paye), st["td_r"]),
                Paragraph(f"<b>{_fmt_dt(reste)}</b>", st["td_r"]),
            ])
    else:
        rows.append([
            Paragraph(f"Créance globale — Dossier {_esc(dossier.reference)}", st["td"]),
            Paragraph(_fmt_date_fr(dossier.date_ouverture), st["td"]),
            Paragraph(_fmt_dt(dossier.montant_principal), st["td_r"]),
            Paragraph(_fmt_dt(dossier.montant_recouvre), st["td_r"]),
            Paragraph(f"<b>{_fmt_dt(dossier.reste_a_recouvrer)}</b>", st["td_r"]),
        ])

    # Synthèse créance (Principal + Intérêts + Frais - Recouvré = Solde)
    rows.append([
        Paragraph("<b>Principal impayé</b>", st["td"]), "", "", "",
        Paragraph(f"<b>{_fmt_dt(dossier.montant_principal)}</b>", st["td_r"]),
    ])
    if float(dossier.interets_retard or 0.0) > 0.0:
        rows.append([
            Paragraph("Intérêts de retard", st["td"]), "", "", "",
            Paragraph(_fmt_dt(dossier.interets_retard), st["td_r"]),
        ])
    if float(dossier.frais_recouvrement or 0.0) > 0.0:
        rows.append([
            Paragraph("Frais de recouvrement / actes (huissier, timbres, honoraires)", st["td"]), "", "", "",
            Paragraph(_fmt_dt(dossier.frais_recouvrement), st["td_r"]),
        ])
    if float(dossier.montant_recouvre or 0.0) > 0.0:
        rows.append([
            Paragraph("Déjà encaissé / recouvré (-)", st["td"]), "", "", "",
            Paragraph(f"- {_fmt_dt(dossier.montant_recouvre)}", st["td_r"]),
        ])
    if float(getattr(dossier, "remises_accordees", 0.0) or 0.0) > 0.0:
        rows.append([
            Paragraph("Remises amiables accordées (-)", st["td"]), "", "", "",
            Paragraph(f"- {_fmt_dt(getattr(dossier, 'remises_accordees', 0.0))}", st["td_r"]),
        ])
    rows.append([
        Paragraph("<b>TOTAL NET RESTANT DÛ</b>", st["bold"]), "", "", "",
        Paragraph(f"<b><font color='#B91C1C'>{_fmt_dt(dossier.reste_a_recouvrer)}</font></b>", st["td_r"]),
    ])

    tbl = Table(rows, colWidths=[56 * mm, 26 * mm, 30 * mm, 30 * mm, 32 * mm])
    style_cmds: list[Any] = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#FEF2F2")),
        ("SPAN", (0, -1), (3, -1)),
    ]
    n_data = len(factures) if factures else 1
    for r_i in range(n_data + 1, len(rows) - 1):
        style_cmds.append(("SPAN", (0, r_i), (3, r_i)))
        style_cmds.append(("BACKGROUND", (0, r_i), (-1, r_i), LIGHT_BG))
    tbl.setStyle(TableStyle(style_cmds))
    return tbl


def _traites_table(st: dict[str, ParagraphStyle], traites: list[dict[str, Any]], dossier: Any) -> Table:
    """Tableau détaillé des traites / lettres de change revenues impayées."""
    headers = [
        Paragraph("N° Traite", st["th"]),
        Paragraph("Échéance", st["th"]),
        Paragraph("Banque / Domiciliation", st["th"]),
        Paragraph("Motif de rejet", st["th"]),
        Paragraph("Montant", st["th"]),
    ]
    rows: list[list[Any]] = [headers]
    if traites:
        for tr in traites:
            num_t = str(tr.get("numero") or "—")
            ech_t = _fmt_date_fr(tr.get("date_echeance"))
            bq_t = str(tr.get("banque") or "—")
            rib_t = str(tr.get("rib") or "").strip()
            dom_txt = f"{_esc(bq_t)}<br/><font size='7.5' color='#475569'>{_esc(rib_t)}</font>" if rib_t else _esc(bq_t)
            motif_t = str(tr.get("motif_rejet") or "Défaut de paiement / Provision insuffisante")
            mnt_t = float(tr.get("montant") or 0.0)
            rows.append([
                Paragraph(f"<b>{_esc(num_t)}</b>", st["td"]),
                Paragraph(ech_t, st["td"]),
                Paragraph(dom_txt, st["td"]),
                Paragraph(_esc(motif_t), st["td"]),
                Paragraph(f"<b>{_fmt_dt(mnt_t)}</b>", st["td_r"]),
            ])
    else:
        rows.append([
            Paragraph(f"Effet(s) impayé(s) — {_esc(dossier.reference)}", st["td"]),
            Paragraph(_fmt_date_fr(dossier.date_ouverture), st["td"]),
            Paragraph("—", st["td"]),
            Paragraph("Défaut de paiement à l'échéance", st["td"]),
            Paragraph(f"<b>{_fmt_dt(dossier.montant_principal)}</b>", st["td_r"]),
        ])

    if float(dossier.interets_retard or 0.0) > 0.0:
        rows.append([
            Paragraph("Intérêts de retard légaux", st["td"]), "", "", "",
            Paragraph(_fmt_dt(dossier.interets_retard), st["td_r"]),
        ])
    if float(dossier.frais_recouvrement or 0.0) > 0.0:
        rows.append([
            Paragraph("Frais bancaires d'impayé, protêt et actes", st["td"]), "", "", "",
            Paragraph(_fmt_dt(dossier.frais_recouvrement), st["td_r"]),
        ])
    if float(dossier.montant_recouvre or 0.0) > 0.0:
        rows.append([
            Paragraph("Acomptes déjà réglés (-)", st["td"]), "", "", "",
            Paragraph(f"- {_fmt_dt(dossier.montant_recouvre)}", st["td_r"]),
        ])
    if float(getattr(dossier, "remises_accordees", 0.0) or 0.0) > 0.0:
        rows.append([
            Paragraph("Remises amiables accordées (-)", st["td"]), "", "", "",
            Paragraph(f"- {_fmt_dt(getattr(dossier, 'remises_accordees', 0.0))}", st["td_r"]),
        ])
    rows.append([
        Paragraph("<b>TOTAL NET À RÉGLER SUR EFFETS IMPAYÉS</b>", st["bold"]), "", "", "",
        Paragraph(f"<b><font color='#B91C1C'>{_fmt_dt(dossier.reste_a_recouvrer)}</font></b>", st["td_r"]),
    ])

    tbl = Table(rows, colWidths=[30 * mm, 24 * mm, 44 * mm, 46 * mm, 30 * mm])
    style_cmds: list[Any] = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#FEF2F2")),
        ("SPAN", (0, -1), (3, -1)),
    ]
    n_data = len(traites) if traites else 1
    for r_i in range(n_data + 1, len(rows) - 1):
        style_cmds.append(("SPAN", (0, r_i), (3, r_i)))
        style_cmds.append(("BACKGROUND", (0, r_i), (-1, r_i), LIGHT_BG))
    tbl.setStyle(TableStyle(style_cmds))
    return tbl


def _cheques_table(
    st: dict[str, ParagraphStyle],
    cheques: list[dict[str, Any]],
    dossier: Any,
    title_total: str = "TOTAL NET SUR CHÈQUES IMPAYÉS",
) -> Table:
    """Tableau détaillé des chèques impayés (N° 7 chiffres, Banque, Présentation, Motif / Classification, Montant)."""
    from recouvrement_juridique import classify_motif_rejet, normaliser_numero_cheque

    headers = [
        Paragraph("N° Chèque", st["th"]),
        Paragraph("Banque", st["th"]),
        Paragraph("Présentation", st["th"]),
        Paragraph("Motif & Classification", st["th"]),
        Paragraph("Montant", st["th"]),
    ]
    rows: list[list[Any]] = [headers]
    tot_ch = 0.0
    for ch in cheques:
        num = normaliser_numero_cheque(ch.get("numero")) or str(ch.get("numero") or "—")
        bq = str(ch.get("banque") or "—")
        d_pr = _fmt_date_fr(ch.get("date_presentation") or ch.get("date_emission"))
        motif = str(ch.get("motif_rejet") or "—")
        cls = classify_motif_rejet(motif)
        tag = "Papillon (410 bis)" if cls["est_vice_forme"] else "CNP/ANR (410 ter)"
        cnp_txt = f" · CNP: {_esc(ch.get('cnp_numero'))}" if ch.get("cnp_numero") else ""
        arp_txt = f" · ARP: {_esc(ch.get('arp_ref'))}" if ch.get("arp_ref") else ""
        mnt = float(ch.get("montant") or 0.0)
        tot_ch += mnt
        rows.append([
            Paragraph(f"<b>{_esc(num)}</b>", st["td"]),
            Paragraph(_esc(bq), st["td"]),
            Paragraph(d_pr, st["td"]),
            Paragraph(f"{_esc(motif)}<br/><font size='7.5' color='#475569'>{tag}{cnp_txt}{arp_txt}</font>", st["td"]),
            Paragraph(f"<b>{_fmt_dt(mnt)}</b>", st["td_r"]),
        ])
    if not cheques:
        tot_ch = 0.0
        rows.append([
            Paragraph("—", st["td"]),
            Paragraph("—", st["td"]),
            Paragraph(_fmt_date_fr(dossier.date_ouverture), st["td"]),
            Paragraph("Aucun chèque éligible renseigné", st["td"]),
            Paragraph(_fmt_dt(tot_ch), st["td_r"]),
        ])

    rows.append([
        Paragraph(f"<b>{_esc(title_total)}</b>", st["bold"]), "", "", "",
        Paragraph(f"<b><font color='#B91C1C'>{_fmt_dt(tot_ch)}</font></b>", st["td_r"]),
    ])

    tbl = Table(rows, colWidths=[26 * mm, 34 * mm, 24 * mm, 60 * mm, 30 * mm])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#FEF2F2")),
        ("SPAN", (0, -1), (3, -1)),
    ]))
    return tbl


def generer_document_recouvrement_pdf(
    output_path: str,
    modele: str,
    societe: Any,
    dossier: Any,
    factures: Optional[list[Any]] = None,
    documents: Optional[list[Any]] = None,
    delai_jours: int = 8,
    traites: Optional[list[dict[str, Any]]] = None,
    cheques: Optional[list[dict[str, Any]]] = None,
    nb_echeances_protocole: int = 3,
    paiement_cible: Optional[dict[str, Any]] = None,
    societe_emettrice: Any = None,
) -> str:
    """Génère un document PDF officiel de recouvrement.

    `modele` :
      - `'MISE_EN_DEMEURE'`               : Mise en demeure LRAR (Société → Débiteur)
      - `'SOMMATION_HUISSIER'`            : Demande de sommation / exploit (Société → Huissier Notaire)
      - `'BORDEREAU_TRANSMISSION'`        : Bordereau de transmission & mandat (Société → Sté Recouvrement / Maître)
      - `'RELEVE_CHRONOLOGIE'`            : Relevé de compte débiteur & chronologie des pièces/échanges
      - `'AVIS_PAPILLON_REJET'`           : Avis de régularisation Papillon de rejet (Art. 410 bis)
      - `'DEMANDE_CNP_BANQUE'`            : Demande de CNP (ANR) à la Banque (Art. 410 ter)
      - `'PROTOCOLE_ACCORD'`              : Protocole d'accord amiable / reconnaissance de dette + échéancier
      - `'AVIS_TRAITE_IMPAYEE'`           : Avis de traite impayée & Mise en demeure (Société → Tiré)
      - `'PROTET_HUISSIER'`               : Demande de Protêt faute de paiement (Société → Huissier Notaire)
      - `'INJONCTION_TRAITE'`             : Transmission / Dossier d'Injonction de payer sur traite impayée (Société → Maître)
      - `'DECOMPTE_INTERETS'`             : Décompte complet titre par titre + Intérêts légaux BCT (8 %/an)
      - `'QUITTANCE_PAIEMENT'`            : Quittance officielle de règlement (partiel ou solde)
      - `'ATTESTATION_PAIEMENT_FR'`       : Attestation de paiement en Français
      - `'ATTESTATION_PAIEMENT_AR'`       : Attestation de paiement en Arabe (شهادة خلاص)
      - `'ATTESTATION_PAIEMENT_BILINGUE'` : Attestation de paiement Bilingue FR / AR
    """
    soc_em = societe_emettrice if societe_emettrice is not None else societe
    st = _build_styles()
    doc = SimpleDocTemplate(
        output_path,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )
    story: list[Any] = []
    today_str = date.today().strftime("%d/%m/%Y")
    factures_list = list(factures or [])
    docs_list = list(documents or [])
    if traites is not None:
        traites_list = list(traites)
    else:
        import json as _json
        try:
            traites_list = _json.loads(getattr(dossier, "traites_impayees_json", None) or "[]")
            if not isinstance(traites_list, list):
                traites_list = []
        except Exception:
            traites_list = []
    if cheques is not None:
        cheques_list = list(cheques)
    else:
        import json as _json_c
        try:
            cheques_list = _json_c.loads(getattr(dossier, "cheques_impayes_json", None) or "[]")
            if not isinstance(cheques_list, list):
                cheques_list = []
        except Exception:
            cheques_list = []

    deb_lines = [
        dossier.debiteur_nom or "Débiteur",
        f"MF / CIN : {dossier.debiteur_mf}" if dossier.debiteur_mf else "",
        dossier.debiteur_adresse or "",
        f"Tél : {dossier.debiteur_telephone}" if dossier.debiteur_telephone else "",
        f"Email : {dossier.debiteur_email}" if dossier.debiteur_email else "",
    ]
    int_lbl = INTERVENANT_LABELS.get(dossier.type_intervenant or "INTERNE", "Intervenant")
    int_lines = [
        dossier.intervenant_nom or int_lbl,
        dossier.intervenant_qualite or int_lbl,
        dossier.intervenant_adresse or "",
        f"Tél : {dossier.intervenant_telephone}" if dossier.intervenant_telephone else "",
        f"Email : {dossier.intervenant_email}" if dossier.intervenant_email else "",
    ]

    if modele == "MISE_EN_DEMEURE":
        story.append(_header_parties_block(st, societe, "DESTINATAIRE (DÉBITEUR)", deb_lines))
        story.append(Spacer(1, 5 * mm))
        story.append(Paragraph(f"Tunis, le {today_str}  —  Réf. Dossier : {_esc(dossier.reference)}", st["right"]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("LETTRE DE MISE EN DEMEURE DE PAYER", st["title"]))
        story.append(Paragraph("Envoi recommandé avec accusé de réception (LRAR)", st["subtitle"]))
        story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(
            f"<b>Objet :</b> Mise en demeure de règlement — Solde impayé de <b>{_fmt_dt(dossier.reste_a_recouvrer)}</b>",
            st["body"],
        ))
        story.append(Paragraph(
            "Madame, Monsieur,", st["body"],
        ))
        story.append(Paragraph(
            f"Sauf erreur ou omission de notre part, votre compte fait apparaître à ce jour un solde débiteur "
            f"échu et impayé d'un montant total de <b>{_fmt_dt(dossier.reste_a_recouvrer)}</b>, détaillé ci-dessous :",
            st["body"],
        ))
        story.append(Spacer(1, 2 * mm))
        story.append(_factures_table(st, factures_list, dossier))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(
            f"Par la présente, nous vous mettons formellement en demeure de procéder au règlement intégral de "
            f"cette somme sous un délai ferme de <b>{delai_jours} jours</b> à compter de la réception de ce courrier.",
            st["body"],
        ))
        story.append(Paragraph(
            "À défaut de paiement dans le délai imparti, nous nous verrons contraints de transmettre immédiatement "
            "le dossier à notre Huissier Notaire / Conseil juridique (Maître) afin d'engager toute procédure de "
            "recouvrement judiciaire, tous frais, intérêts légaux et honoraires demeurant à votre charge.",
            st["body"],
        ))
        story.append(Paragraph("Veuillez agréer, Madame, Monsieur, l'expression de nos salutations distinguées.", st["body"]))

    elif modele == "SOMMATION_HUISSIER":
        story.append(_header_parties_block(st, societe, "À L'ATTENTION DE L'HUISSIER NOTAIRE", int_lines))
        story.append(Spacer(1, 5 * mm))
        story.append(Paragraph(f"Le {today_str}  —  Réf. Dossier : {_esc(dossier.reference)}", st["right"]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("DEMANDE D'EXPLOIT / SOMMATION DE PAYER", st["title"]))
        story.append(Paragraph("Transmission de dossier à Monsieur/Madame l'Huissier Notaire", st["subtitle"]))
        story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph("1. Identification du débiteur", st["h2"]))
        story.append(Paragraph("<br/>".join(_esc(x) for x in deb_lines if x), st["left"]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("2. Décompte détaillé de la créance", st["h2"]))
        story.append(_factures_table(st, factures_list, dossier))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(
            f"Nous vous prions de bien vouloir signifier au débiteur ci-dessus une <b>sommation de payer</b> "
            f"pour le montant total de <b>{_fmt_dt(dossier.reste_a_recouvrer)}</b> (outre les frais de votre exploit), "
            f"et de nous retourner l'original de l'acte signifié dès accomplissement.",
            st["body"],
        ))

    elif modele == "BORDEREAU_TRANSMISSION":
        dest_title = "SOCIÉTÉ DE RECOUVREMENT / MAÎTRE (AVOCAT)"
        story.append(_header_parties_block(st, societe, dest_title, int_lines))
        story.append(Spacer(1, 5 * mm))
        story.append(Paragraph(f"Le {today_str}  —  Réf. Dossier : {_esc(dossier.reference)}", st["right"]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("BORDEREAU DE TRANSMISSION & MANDAT DE RECOUVREMENT", st["title"]))
        story.append(Paragraph(
            f"Intervenant mandaté : {_esc(dossier.intervenant_nom or int_lbl)} ({_esc(int_lbl)})",
            st["subtitle"],
        ))
        story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph("1. Débiteur concerné", st["h2"]))
        story.append(Paragraph("<br/>".join(_esc(x) for x in deb_lines if x), st["left"]))
        if float(dossier.commission_pct or 0.0) > 0.0:
            story.append(Paragraph(
                f"<b>Conditions convenues :</b> Commission de recouvrement de <b>{float(dossier.commission_pct):.2f} %</b> sur sommes recouvrées.",
                st["body"],
            ))
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph("2. Créances transmises", st["h2"]))
        story.append(_factures_table(st, factures_list, dossier))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("3. Inventaire des pièces jointes au dossier", st["h2"]))
        if docs_list:
            p_rows = [[
                Paragraph("Date", st["th"]),
                Paragraph("Type de pièce", st["th"]),
                Paragraph("Émetteur → Dest.", st["th"]),
                Paragraph("Réf. / Objet", st["th"]),
            ]]
            for d_item in docs_list:
                p_rows.append([
                    Paragraph(_fmt_date_fr(d_item.date_document), st["td"]),
                    Paragraph(_esc(TYPE_DOC_LABELS.get(d_item.type_document, d_item.type_document)), st["td"]),
                    Paragraph(
                        f"{_esc(ACTEUR_LABELS.get(d_item.emetteur, d_item.emetteur))} → "
                        f"{_esc(ACTEUR_LABELS.get(d_item.destinataire, d_item.destinataire))}",
                        st["td"],
                    ),
                    Paragraph(_esc(f"{d_item.reference_piece or ''} {d_item.objet or ''}".strip()), st["td"]),
                ])
            ptbl = Table(p_rows, colWidths=[24 * mm, 46 * mm, 44 * mm, 60 * mm])
            ptbl.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            story.append(ptbl)
        else:
            story.append(Paragraph("Factures impayées originales et relevé de compte certifié.", st["body"]))

    elif modele == "AVIS_TRAITE_IMPAYEE":
        story.append(_header_parties_block(st, societe, "DESTINATAIRE (TIRÉ / DÉBITEUR)", deb_lines))
        story.append(Spacer(1, 5 * mm))
        story.append(Paragraph(f"Tunis, le {today_str}  —  Réf. Dossier : {_esc(dossier.reference)}", st["right"]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("AVIS DE TRAITE IMPAYÉE & MISE EN DEMEURE", st["title"]))
        story.append(Paragraph("Lettre de change revenue impayée à l'échéance (Code de Commerce — Art. 308 et s.)", st["subtitle"]))
        story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(
            f"<b>Objet :</b> Avis de retour impayé et mise en demeure — Montant dû : <b>{_fmt_dt(dossier.reste_a_recouvrer)}</b>",
            st["body"],
        ))
        story.append(Paragraph("Madame, Monsieur,", st["body"]))
        story.append(Paragraph(
            "Nous avons le regret de vous informer que la/les lettre(s) de change (traite(s)) tirée(s) sur vous "
            "et présentée(s) à l'encaissement nous a/ont été retournée(s) <b>impayée(s)</b> par la banque :",
            st["body"],
        ))
        story.append(Spacer(1, 2 * mm))
        story.append(_traites_table(st, traites_list, dossier))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(
            f"Nous vous mettons formellement en demeure de régulariser intégralement cet effet impayé (principal, "
            f"frais bancaires de rejet et accessoires) par virement ou chèque certifié sous un délai impératif de "
            f"<b>{delai_jours} jours</b> à compter de la réception de la présente.",
            st["body"],
        ))
        story.append(Paragraph(
            "À défaut de règlement dans ce délai, nous ferons dresser immédiatement un <b>protêt faute de paiement</b> "
            "par Huissier Notaire et saisirons notre Avocat aux fins d'<b>injonction de payer</b> et d'exécution forcée, "
            "l'intégralité des frais, dépens et intérêts légaux demeurant à votre charge.",
            st["body"],
        ))

    elif modele == "PROTET_HUISSIER":
        story.append(_header_parties_block(st, societe, "À L'ATTENTION DE L'HUISSIER NOTAIRE", int_lines))
        story.append(Spacer(1, 5 * mm))
        story.append(Paragraph(f"Le {today_str}  —  Réf. Dossier : {_esc(dossier.reference)}", st["right"]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("DEMANDE DE PROTÊT FAUTE DE PAIEMENT", st["title"]))
        story.append(Paragraph("Effet de commerce revenu impayé — Code de Commerce tunisien (Art. 316 et s.)", st["subtitle"]))
        story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph("1. Identification du Tiré (Débiteur)", st["h2"]))
        avalistes = [str(tr.get("avaliste") or "").strip() for tr in traites_list if str(tr.get("avaliste") or "").strip()]
        deb_block = list(deb_lines)
        if avalistes:
            deb_block.append(f"Avaliste(s) : {', '.join(dict.fromkeys(avalistes))}")
        story.append(Paragraph("<br/>".join(_esc(x) for x in deb_block if x), st["left"]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("2. Effet(s) de commerce impayé(s) à protester", st["h2"]))
        story.append(_traites_table(st, traites_list, dossier))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(
            f"Nous vous remettons ci-joint l'original de la/des traite(s) impayée(s) ainsi que l'avis de rejet bancaire, "
            f"et vous prions de bien vouloir dresser et signifier un <b>protêt faute de paiement</b> au domicile du tiré "
            f"(et de l'avaliste le cas échéant) pour la somme totale de <b>{_fmt_dt(dossier.reste_a_recouvrer)}</b>, "
            f"puis de nous retourner l'acte de protêt enregistré afin d'engager la procédure judiciaire.",
            st["body"],
        ))

    elif modele == "INJONCTION_TRAITE":
        story.append(_header_parties_block(st, societe, "À L'ATTENTION DE MAÎTRE (AVOCAT) / RECOUVREMENT", int_lines))
        story.append(Spacer(1, 5 * mm))
        story.append(Paragraph(f"Le {today_str}  —  Réf. Dossier : {_esc(dossier.reference)}", st["right"]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("DOSSIER D'INJONCTION DE PAYER — TRAITE(S) IMPAYÉE(S)", st["title"]))
        story.append(Paragraph("Transmission de dossier contentieux sur effets de commerce impayés", st["subtitle"]))
        story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph("1. Débiteur / Tiré poursuivi", st["h2"]))
        story.append(Paragraph("<br/>".join(_esc(x) for x in deb_lines if x), st["left"]))
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph("2. Détail des traites impayées et décompte de créance", st["h2"]))
        story.append(_traites_table(st, traites_list, dossier))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("3. Pièces justificatives remises à Maître", st["h2"]))
        pieces_txt = [
            "• Original(aux) de la/des lettre(s) de change (traite(s)) revenue(s) impayée(s) ;",
            "• Avis d'impayé / Certificat de non-paiement délivré par la banque ;",
            "• Protêt faute de paiement / Mise en demeure LRAR (selon pièces jointes au dossier).",
        ]
        for d_item in docs_list:
            pieces_txt.append(
                f"• {_fmt_date_fr(d_item.date_document)} — {_esc(TYPE_DOC_LABELS.get(d_item.type_document, d_item.type_document))} "
                f"({_esc(d_item.reference_piece or d_item.objet or '—')})"
            )
        story.append(Paragraph("<br/>".join(pieces_txt), st["left"]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph(
            f"Nous vous donnons mandat par la présente pour déposer une requête en <b>injonction de payer</b> "
            f"et poursuivre le recouvrement judiciaire de la somme de <b>{_fmt_dt(dossier.reste_a_recouvrer)}</b> "
            f"augmentée des intérêts légaux et frais de justice.",
            st["body"],
        ))

    elif modele == "AVIS_PAPILLON_REJET":
        from recouvrement_juridique import classify_motif_rejet
        # Filtrage strict : uniquement les chèques en vice de forme (Papillon de rejet — Art. 410 bis C.com / SIBTEL)
        cheques_papillon = [
            ch for ch in cheques_list
            if classify_motif_rejet(ch.get("motif_rejet"))["est_vice_forme"]
        ]
        story.append(_header_parties_block(st, societe, "DESTINATAIRE (TIREUR / DÉBITEUR)", deb_lines))
        story.append(Spacer(1, 5 * mm))
        story.append(Paragraph(f"Tunis, le {today_str}  —  Réf. Dossier : {_esc(dossier.reference)}", st["right"]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("AVIS DE RÉGULARISATION — PAPILLON DE REJET", st["title"]))
        story.append(Paragraph("Rejet pour vice de forme (Art. 410 bis Code de Commerce / SIBTEL — Hors CNP)", st["subtitle"]))
        story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(
            "<b>Objet :</b> Demande de remplacement / régularisation de chèque(s) rejeté(s) pour vice de forme",
            st["body"],
        ))
        story.append(Paragraph("Madame, Monsieur,", st["body"]))
        story.append(Paragraph(
            "Nous vous informons que le(s) chèque(s) ci-dessous nous a/ont été retourné(s) par la banque accompagné(s) "
            "d'un <b>Papillon de rejet</b> pour vice de forme (Art. 410 bis du Code de Commerce / SIBTEL) :",
            st["body"],
        ))
        story.append(Spacer(1, 2 * mm))
        story.append(_cheques_table(st, cheques_papillon, dossier, "TOTAL CHÈQUES EN PAPILLON DE REJET"))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(
            f"Nous vous invitons à procéder à la régularisation ou au remplacement de ce(s) titre(s) (ou au règlement par "
            f"virement bancaire / espèces) dans un délai de <b>{delai_jours} jours</b> à compter de la réception du présent avis. "
            f"L'original du/des chèque(s) rejeté(s) vous sera restitué contre règlement effectif.",
            st["body"],
        ))

    elif modele == "DEMANDE_CNP_BANQUE":
        from recouvrement_juridique import classify_motif_rejet
        cheques_cnp = [
            ch for ch in cheques_list
            if classify_motif_rejet(ch.get("motif_rejet"))["requires_cnp"]
        ]
        bq_nom = (cheques_cnp[0].get("banque") if cheques_cnp else None) or "Monsieur le Directeur d'Agence Bancaire"
        bq_lines = [
            str(bq_nom),
            "Service Chèques Impayés / Contentieux Bancaire",
            f"Tireur : {dossier.debiteur_nom or '—'}",
            f"MF / CIN : {dossier.debiteur_mf or '—'}",
        ]
        story.append(_header_parties_block(st, societe, "À L'ATTENTION DE LA BANQUE TIRÉE", bq_lines))
        story.append(Spacer(1, 5 * mm))
        story.append(Paragraph(f"Tunis, le {today_str}  —  Réf. Dossier : {_esc(dossier.reference)}", st["right"]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("DEMANDE DE DÉLIVRANCE DE CNP (ANR) & SUIVI ARP", st["title"]))
        story.append(Paragraph("Art. 410 ter du Code de Commerce · Loi n° 2024-41 & Circulaires BCT", st["subtitle"]))
        story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(
            "<b>Objet :</b> Demande de délivrance de Certificat de Non-Paiement (CNP / ANR) après expiration du préavis BCT (7 jours ouvrables) et état des ARP / restitutions",
            st["body"],
        ))
        story.append(Paragraph("Monsieur le Directeur,", st["body"]))
        story.append(Paragraph(
            "Le délai légal de préavis de régularisation de <b>7 jours ouvrables</b> (BCT) étant arrivé à expiration sans "
            "régularisation par le tireur, nous vous prions de bien vouloir nous délivrer le(s) <b>Certificat(s) de "
            "Non-Paiement (CNP / ANR)</b> afférent(s) au(x) chèque(s) impayé(s) ci-après, et de nous confirmer le sort "
            "de toute Attestation de Régularisation / Paiement (ARP) ou restitution éventuelle :",
            st["body"],
        ))
        story.append(Spacer(1, 2 * mm))
        story.append(_cheques_table(st, cheques_cnp, dossier, "TOTAL CHÈQUES SOUMIS À CNP (ANR)"))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(
            "Dans l'attente de la remise du CNP réglementaire nous permettant de faire valoir nos droits conformément "
            "aux dispositions de la Loi n° 2024-41, veuillez agréer, Monsieur le Directeur, nos salutations distinguées.",
            st["body"],
        ))

    elif modele == "PROTOCOLE_ACCORD":
        story.append(_header_parties_block(st, societe, "LE DÉBITEUR (RECONNAISSANT LA DETTE)", deb_lines))
        story.append(Spacer(1, 5 * mm))
        story.append(Paragraph(f"Tunis, le {today_str}  —  Réf. Dossier : {_esc(dossier.reference)}", st["right"]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("PROTOCOLE D'ACCORD AMIABLE & RECONNAISSANCE DE DETTE", st["title"]))
        story.append(Paragraph("Engagement de règlement échelonné — Dossier " + _esc(dossier.reference), st["subtitle"]))
        story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
        story.append(Spacer(1, 4 * mm))
        soc_nom_p = _esc(getattr(societe, "raison_sociale", None) or "la Société")
        story.append(Paragraph(
            f"Entre <b>{soc_nom_p}</b> (le Créancier), d'une part, et <b>{_esc(dossier.debiteur_nom)}</b> "
            f"(le Débiteur), d'autre part, il a été convenu et arrêté ce qui suit :",
            st["body"],
        ))
        story.append(Paragraph("Article 1 — Reconnaissance de dette", st["h2"]))
        rem_acc = float(getattr(dossier, "remises_accordees", 0.0) or 0.0)
        rem_txt = f", remises accordées : {_fmt_dt(rem_acc)}" if rem_acc > 0.0 else ""
        story.append(Paragraph(
            f"Le Débiteur reconnaît expressément et sans réserve devoir au Créancier la somme nette totale de "
            f"<b>{_fmt_dt(dossier.reste_a_recouvrer)}</b> (principal : {_fmt_dt(dossier.montant_principal)}, "
            f"intérêts : {_fmt_dt(dossier.interets_retard)}, frais : {_fmt_dt(dossier.frais_recouvrement)}, "
            f"déjà réglé : {_fmt_dt(dossier.montant_recouvre)}{rem_txt}).",
            st["body"],
        ))
        story.append(Paragraph("Article 2 — Échéancier de règlement convenu", st["h2"]))
        import json as _json_ech
        try:
            ech_saved = _json_ech.loads(getattr(dossier, "echeancier_json", None) or "[]")
            if not isinstance(ech_saved, list):
                ech_saved = []
        except Exception:
            ech_saved = []
        e_rows: list[list[Any]] = [[
            Paragraph("Échéance N°", st["th"]),
            Paragraph("Date limite", st["th"]),
            Paragraph("Montant à régler", st["th"]),
            Paragraph("Mode de règlement", st["th"]),
        ]]
        if ech_saved:
            nb_e = len(ech_saved)
            for idx_e, ech_item in enumerate(ech_saved, 1):
                mt_e = round(float(ech_item.get("montant") or 0.0), 3)
                dt_e = _fmt_date_fr(ech_item.get("date_echeance"))
                st_e = str(ech_item.get("statut") or "A_PAYER")
                e_rows.append([
                    Paragraph(f"Échéance {idx_e}/{nb_e}", st["td"]),
                    Paragraph(dt_e, st["td"]),
                    Paragraph(f"<b>{_fmt_dt(mt_e)}</b>", st["td_r"]),
                    Paragraph("Payée ✅" if st_e == "PAYE" else "Virement / Chèque certifié / Espèces", st["td"]),
                ])
        else:
            nb_e = max(1, nb_echeances_protocole or 3)
            reste_tot = float(dossier.reste_a_recouvrer or 0.0)
            part_e = round(reste_tot / nb_e, 3) if nb_e > 0 else reste_tot
            from recouvrement_juridique import _add_months
            cum_e = 0.0
            for idx_e in range(1, nb_e + 1):
                mt_e = round(reste_tot - cum_e, 3) if idx_e == nb_e else part_e
                cum_e += mt_e
                dt_e = _add_months(date.today(), idx_e).strftime("%d/%m/%Y")
                e_rows.append([
                    Paragraph(f"Échéance {idx_e}/{nb_e}", st["td"]),
                    Paragraph(dt_e, st["td"]),
                    Paragraph(f"<b>{_fmt_dt(mt_e)}</b>", st["td_r"]),
                    Paragraph("Virement / Chèque certifié / Espèces", st["td"]),
                ])
        etbl = Table(e_rows, colWidths=[34 * mm, 32 * mm, 42 * mm, 66 * mm])
        etbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
        ]))
        story.append(etbl)
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("Article 3 — Clause de déchéance du terme", st["h2"]))
        story.append(Paragraph(
            "Le défaut de paiement d'une seule échéance à sa date limite entraînera de plein droit la déchéance du terme "
            "et rendra immédiatement exigible l'intégralité du solde restant dû, autorisant le Créancier à reprendre "
            "immédiatement toute poursuite judiciaire ou voie d'exécution sans nouvelle mise en demeure.",
            st["body"],
        ))

    elif modele == "DECOMPTE_INTERETS":
        import json as _json_p
        from recouvrement_juridique import calculer_decompte_complet_dossier
        try:
            paiements_list = _json_p.loads(getattr(dossier, "paiements_json", None) or "[]")
        except Exception:
            paiements_list = []
        dec = calculer_decompte_complet_dossier(
            principal_dossier=float(getattr(dossier, "montant_principal", 0.0) or 0.0),
            frais_dossier=float(getattr(dossier, "frais_recouvrement", 0.0) or 0.0),
            date_ouverture=getattr(dossier, "date_ouverture", None),
            cheques=cheques_list,
            traites=traites_list,
            factures=factures_list,
            paiements=paiements_list,
            recouvre_dossier=float(getattr(dossier, "montant_recouvre", 0.0) or 0.0),
            remises_dossier=float(getattr(dossier, "remises_accordees", 0.0) or 0.0),
        )
        story.append(_header_parties_block(st, soc_em, "DÉBITEUR CONCERNÉ", deb_lines))
        story.append(Spacer(1, 5 * mm))
        story.append(Paragraph(f"Arrêté au {today_str}  —  Réf. Dossier : {_esc(dossier.reference)}", st["right"]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("DÉCOMPTE COMPLET DE CRÉANCE & INTÉRÊTS LÉGAUX BCT (8 % / AN)", st["title"]))
        story.append(Paragraph("Calcul titre par titre (Principal + Intérêts légaux + Frais bancaires & Huissier)", st["subtitle"]))
        story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
        story.append(Spacer(1, 4 * mm))
        d_rows: list[list[Any]] = [[
            Paragraph("Nature / Titre", st["th"]),
            Paragraph("Date départ", st["th"]),
            Paragraph("Jours", st["th"]),
            Paragraph("Principal", st["th"]),
            Paragraph("Intérêts 8%", st["th"]),
            Paragraph("Frais", st["th"]),
            Paragraph("Total ligne", st["th"]),
        ]]
        for lg in dec["lignes"]:
            frais_lg = round(float(lg["frais_bancaires"]) + float(lg["frais_protet"]), 3)
            d_rows.append([
                Paragraph(f"{_esc(lg['type'])} {_esc(lg['reference'])}", st["td"]),
                Paragraph(_fmt_date_fr(lg["date_depart"]), st["td"]),
                Paragraph(str(lg["jours"]), st["td_r"]),
                Paragraph(_fmt_dt(lg["principal"]), st["td_r"]),
                Paragraph(_fmt_dt(lg["interets"]), st["td_r"]),
                Paragraph(_fmt_dt(frais_lg), st["td_r"]),
                Paragraph(f"<b>{_fmt_dt(lg['total_ligne'])}</b>", st["td_r"]),
            ])
        d_rows.extend([
            [Paragraph("<b>TOTAL PRINCIPAL</b>", st["bold"]), "", "", "", "", "", Paragraph(f"<b>{_fmt_dt(dec['principal'])}</b>", st["td_r"])],
            [Paragraph("Intérêts légaux BCT (8 %/an)", st["td"]), "", "", "", "", "", Paragraph(_fmt_dt(dec["interets_bct"]), st["td_r"])],
            [Paragraph("Frais bancaires, protêt & recouvrement", st["td"]), "", "", "", "", "", Paragraph(_fmt_dt(dec["frais_total"]), st["td_r"])],
            [Paragraph("Déjà réglé (paiements nets)", st["td"]), "", "", "", "", "", Paragraph(f"- {_fmt_dt(dec['total_recouvre'])}", st["td_r"])],
            [Paragraph("Remises accordées", st["td"]), "", "", "", "", "", Paragraph(f"- {_fmt_dt(dec['total_remises'])}", st["td_r"])],
            [Paragraph("<b>NET À PAYER ARRÊTÉ AU " + today_str + "</b>", st["bold"]), "", "", "", "", "", Paragraph(f"<b>{_fmt_dt(dec['reste_net_a_payer'])}</b>", st["td_r"])],
        ])
        dtbl = Table(d_rows, colWidths=[38 * mm, 22 * mm, 14 * mm, 25 * mm, 25 * mm, 22 * mm, 28 * mm])
        dtbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("BACKGROUND", (0, -1), (-1, -1), LIGHT_BG),
            ("SPAN", (0, -6), (5, -6)),
            ("SPAN", (0, -5), (5, -5)),
            ("SPAN", (0, -4), (5, -4)),
            ("SPAN", (0, -3), (5, -3)),
            ("SPAN", (0, -2), (5, -2)),
            ("SPAN", (0, -1), (5, -1)),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(dtbl)
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph(
            f"Arrêté le présent décompte à la somme de : <b>{_esc(_montant_en_lettres_fr(dec['reste_net_a_payer']))}</b>.",
            st["body"],
        ))

    elif modele == "QUITTANCE_PAIEMENT":
        p_obj = paiement_cible or {}
        if p_obj:
            mnt_p = round(
                float(p_obj.get("montant_principal") or 0.0)
                + float(p_obj.get("montant_interets") or 0.0)
                + float(p_obj.get("montant_frais") or 0.0),
                3,
            )
            rem_p = round(
                float(p_obj.get("remise_principal") or 0.0)
                + float(p_obj.get("remise_interets") or 0.0),
                3,
            )
            dt_p = _fmt_date_fr(p_obj.get("date_paiement"))
            mode_p = str(p_obj.get("mode_paiement") or "Virement / Espèces")
            ref_p = str(p_obj.get("reference") or p_obj.get("id") or "—")
            titre_p = str(p_obj.get("titre_ref") or "Dossier global")
        else:
            mnt_p = round(float(getattr(dossier, "montant_recouvre", 0.0) or 0.0), 3)
            rem_p = round(float(getattr(dossier, "remises_accordees", 0.0) or 0.0), 3)
            dt_p = today_str
            mode_p = "Règlement(s) enregistré(s)"
            ref_p = str(dossier.reference or "—")
            titre_p = "Ensemble du dossier"

        story.append(_header_parties_block(st, soc_em, "DÉBITEUR / PAYEUR", deb_lines))
        story.append(Spacer(1, 5 * mm))
        story.append(Paragraph(f"Tunis, le {today_str}  —  Réf. Dossier : {_esc(dossier.reference)}", st["right"]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("QUITTANCE DE RÈGLEMENT", st["title"]))
        solde_label = "POUR SOLDE DE TOUT COMPTE" if dossier.reste_a_recouvrer <= 0.005 else "À VALOIR SUR CRÉANCE (RÈGLEMENT PARTIEL)"
        story.append(Paragraph(solde_label, st["subtitle"]))
        story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
        story.append(Spacer(1, 4 * mm))
        soc_nom_q = _esc(getattr(soc_em, "raison_sociale", None) or "la Société")
        story.append(Paragraph(
            f"Nous soussignés, <b>{soc_nom_q}</b>, reconnaissons avoir reçu de <b>{_esc(dossier.debiteur_nom)}</b> "
            f"en date du <b>{_esc(dt_p)}</b> la somme de <b>{_fmt_dt(mnt_p)}</b> "
            f"(<i>{_esc(_montant_en_lettres_fr(mnt_p))}</i>), par <b>{_esc(mode_p)}</b> "
            f"(Réf. : {_esc(ref_p)}), imputée sur : <b>{_esc(titre_p)}</b>.",
            st["body"],
        ))
        q_rows = [
            [Paragraph("Poste", st["th"]), Paragraph("Montant", st["th"])],
            [Paragraph("Montant encaissé (objet de la présente quittance)", st["td"]), Paragraph(f"<b>{_fmt_dt(mnt_p)}</b>", st["td_r"])],
            [Paragraph("Remise(s) amiable(s) consentie(s)", st["td"]), Paragraph(_fmt_dt(rem_p), st["td_r"])],
            [Paragraph("Total recouvré cumulé sur le dossier", st["td"]), Paragraph(_fmt_dt(dossier.montant_recouvre), st["td_r"])],
            [Paragraph("<b>SOLDE RESTANT DÛ SUR LE DOSSIER</b>", st["bold"]), Paragraph(f"<b>{_fmt_dt(dossier.reste_a_recouvrer)}</b>", st["td_r"])],
        ]
        qtbl = Table(q_rows, colWidths=[124 * mm, 50 * mm])
        qtbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
            ("BACKGROUND", (0, -1), (-1, -1), LIGHT_BG),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(Spacer(1, 2 * mm))
        story.append(qtbl)
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(
            "Dont quittance délivrée pour servir et valoir ce que de droit, sous réserve d'encaissement effectif "
            "en cas de règlement par effet de commerce ou chèque.",
            st["body"],
        ))

    elif modele in ("ATTESTATION_PAIEMENT_FR", "ATTESTATION_PAIEMENT_AR", "ATTESTATION_PAIEMENT_BILINGUE"):
        from recouvrement_juridique import montant_en_lettres_ar
        p_obj = paiement_cible or {}
        if p_obj:
            mnt_att = round(
                float(p_obj.get("montant_principal") or 0.0)
                + float(p_obj.get("montant_interets") or 0.0)
                + float(p_obj.get("montant_frais") or 0.0),
                3,
            )
            dt_att = _fmt_date_fr(p_obj.get("date_paiement"))
            titre_att = str(p_obj.get("titre_ref") or dossier.reference or "")
        else:
            mnt_att = round(float(getattr(dossier, "montant_recouvre", 0.0) or 0.0), 3)
            if mnt_att <= 0.0:
                mnt_att = round(float(getattr(dossier, "montant_principal", 0.0) or 0.0), 3)
            dt_att = today_str
            titre_att = str(dossier.reference or "")

        soc_nom_a = str(getattr(soc_em, "raison_sociale", None) or "la Société")
        soc_mf_a = str(getattr(soc_em, "identifiant_fiscal", None) or "—")
        lettres_fr = _montant_en_lettres_fr(mnt_att)
        lettres_ar = montant_en_lettres_ar(mnt_att)

        story.append(_header_parties_block(st, soc_em, "BÉNÉFICIAIRE DE L'ATTESTATION", deb_lines))
        story.append(Spacer(1, 5 * mm))

        if modele in ("ATTESTATION_PAIEMENT_FR", "ATTESTATION_PAIEMENT_BILINGUE"):
            story.append(Paragraph(f"Tunis, le {today_str}  —  Réf. : {_esc(dossier.reference)}", st["right"]))
            story.append(Spacer(1, 2 * mm))
            story.append(Paragraph("ATTESTATION DE PAIEMENT", st["title"]))
            story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
            story.append(Spacer(1, 3 * mm))
            story.append(Paragraph(
                f"Nous soussignés, <b>{_esc(soc_nom_a)}</b> (MF : {_esc(soc_mf_a)}), attestons par la présente "
                f"avoir encaissé de la part de <b>{_esc(dossier.debiteur_nom)}</b> "
                f"(MF / CIN : {_esc(dossier.debiteur_mf or '—')}) en date du <b>{_esc(dt_att)}</b> "
                f"la somme de <b>{_fmt_dt(mnt_att)}</b>, soit en toutes lettres : "
                f"<b>{_esc(lettres_fr)}</b>, au titre du dossier / titre référencé <b>{_esc(titre_att)}</b>.",
                st["body"],
            ))
            solde_fr = (
                "Le dossier est désormais intégralement soldé (solde restant dû : 0,000 DT)."
                if dossier.reste_a_recouvrer <= 0.005
                else f"Solde restant dû sur le dossier à ce jour : {_fmt_dt(dossier.reste_a_recouvrer)}."
            )
            story.append(Paragraph(solde_fr, st["body"]))
            story.append(Paragraph("La présente attestation est délivrée à l'intéressé(e) pour servir et valoir ce que de droit.", st["body"]))

        if modele == "ATTESTATION_PAIEMENT_BILINGUE":
            story.append(Spacer(1, 5 * mm))
            story.append(HRFlowable(width="100%", thickness=0.6, color=BORDER))
            story.append(Spacer(1, 4 * mm))

        if modele in ("ATTESTATION_PAIEMENT_AR", "ATTESTATION_PAIEMENT_BILINGUE"):
            story.append(Paragraph(_esc(_ar("شهادة خلاص")), st["ar_title"]))
            story.append(Paragraph(_esc(_ar(f"تونس في {today_str}  —  المرجع: {dossier.reference or ''}")), st["ar_sub"]))
            story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
            story.append(Spacer(1, 3 * mm))
            ar_p1 = (
                f"نشهد نحن الممضون أسفله، شركة {soc_nom_a} (المعرف الجبائي: {soc_mf_a})، "
                f"أننا تسلمنا من السيد(ة) / شركة {dossier.debiteur_nom or ''} "
                f"(المعرف / ب.ت.و: {dossier.debiteur_mf or '—'}) بتاريخ {dt_att} "
                f"مبلغاً مالياً قدره {_fmt_dt(mnt_att)}، أي بلسان القلم:"
            )
            story.append(Paragraph(_esc(_ar(ar_p1)), st["ar_body"]))
            story.append(Paragraph(_esc(_ar(lettres_ar)), st["ar_bold"]))
            ar_p2 = (
                f"وذلك بعنوان تسوية الملف / السند عدد {titre_att}."
                + (
                    " وقد تمت تصفية الدين بالكامل (الباقي: 0.000 دت)."
                    if dossier.reste_a_recouvrer <= 0.005
                    else f" المبلغ المتبقي بالملف إلى هذا التاريخ: {_fmt_dt(dossier.reste_a_recouvrer)}."
                )
            )
            story.append(Paragraph(_esc(_ar(ar_p2)), st["ar_body"]))
            story.append(Paragraph(_esc(_ar("سلمت هذه الشهادة للمعني بالأمر للإدلاء بها لدى من يهمه الأمر.")), st["ar_body"]))

    else:  # RELEVE_CHRONOLOGIE
        story.append(_header_parties_block(st, societe, "DÉBITEUR & INTERVENANT", deb_lines + ["—"] + int_lines[:2]))
        story.append(Spacer(1, 5 * mm))
        story.append(Paragraph(f"Édité le {today_str}  —  Dossier {_esc(dossier.reference)}", st["right"]))
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("RELEVÉ DE COMPTE DÉBITEUR & CHRONOLOGIE DU DOSSIER", st["title"]))
        story.append(Paragraph(
            f"Statut actuel : {_esc(STATUT_LABELS.get(dossier.statut, dossier.statut))}  ·  "
            f"Ouvert le {_fmt_date_fr(dossier.date_ouverture)}",
            st["subtitle"],
        ))
        story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph("1. Situation financière de la créance", st["h2"]))
        story.append(_factures_table(st, factures_list, dossier))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph("2. Chronologie des documents et échanges", st["h2"]))
        if docs_list:
            c_rows = [[
                Paragraph("Date", st["th"]),
                Paragraph("Document", st["th"]),
                Paragraph("Émetteur → Dest.", st["th"]),
                Paragraph("Objet / Réf.", st["th"]),
                Paragraph("Frais", st["th"]),
            ]]
            for d_item in docs_list:
                c_rows.append([
                    Paragraph(_fmt_date_fr(d_item.date_document), st["td"]),
                    Paragraph(_esc(TYPE_DOC_LABELS.get(d_item.type_document, d_item.type_document)), st["td"]),
                    Paragraph(
                        f"{_esc(ACTEUR_LABELS.get(d_item.emetteur, d_item.emetteur))} → "
                        f"{_esc(ACTEUR_LABELS.get(d_item.destinataire, d_item.destinataire))}",
                        st["td"],
                    ),
                    Paragraph(_esc(f"{d_item.objet or ''} ({d_item.reference_piece or '—'})"), st["td"]),
                    Paragraph(_fmt_dt(d_item.frais_acte), st["td_r"]),
                ])
            ctbl = Table(c_rows, colWidths=[22 * mm, 42 * mm, 38 * mm, 50 * mm, 22 * mm])
            ctbl.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            story.append(ctbl)
        else:
            story.append(Paragraph("Aucun échange ou document encore enregistré sur ce dossier.", st["body"]))

    story.append(Spacer(1, 10 * mm))
    sig_tbl = Table(
        [[
            Paragraph("<b>Pour la Société (Cachet & Signature)</b><br/><br/><br/>", st["left"]),
            Paragraph(
                "<b>Accusé de réception / Visa intervenant</b><br/><br/><br/>"
                if modele in ("BORDEREAU_TRANSMISSION", "SOMMATION_HUISSIER", "PROTET_HUISSIER", "INJONCTION_TRAITE", "DEMANDE_CNP_BANQUE", "PROTOCOLE_ACCORD")
                else f"<b>Fait le {today_str}</b><br/><br/><br/>",
                st["right"],
            ),
        ]],
        colWidths=[87 * mm, 87 * mm],
    )
    sig_tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(sig_tbl)
    story.append(Spacer(1, 4 * mm))
    story.append(HRFlowable(width="100%", thickness=0.4, color=BORDER))
    story.append(Paragraph(
        f"GestionDéclarations — Module Recouvrement & Contentieux · Document généré le {datetime.now().strftime('%d/%m/%Y à %H:%M')}",
        st["small"],
    ))

    doc.build(story)
    return output_path


def generer_pv_inventaire_pdf(
    output_path: str,
    societe: Any,
    inventaire_result: dict[str, Any],
    agent_nom: str = "",
) -> str:
    """Génère le Procès-Verbal d'inventaire physique A4 par boîte/emplacement."""
    st = _build_styles()
    doc = SimpleDocTemplate(
        output_path, pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
    )
    story: list[Any] = []
    today_str = date.today().strftime("%d/%m/%Y")
    boite = str(inventaire_result.get("boite_cible") or "—")

    story.append(_header_parties_block(st, societe, "CONTRÔLE PHYSIQUE DES TITRES", [
        f"Boîte / Emplacement : {boite}",
        f"Date d'inventaire : {today_str}",
        f"Agent contrôleur : {agent_nom or 'Non précisé'}",
    ]))
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph("PROCÈS-VERBAL D'INVENTAIRE PHYSIQUE DES TITRES", st["title"]))
    story.append(Paragraph(f"Boîte / Emplacement : {_esc(boite)}  ·  Édité le {today_str}", st["subtitle"]))
    story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
    story.append(Spacer(1, 4 * mm))

    presents = list(inventaire_result.get("presents") or [])
    manquants = list(inventaire_result.get("manquants") or [])
    mal_classes = list(inventaire_result.get("mal_classes") or [])
    inconnus = list(inventaire_result.get("inconnus") or [])

    syn_rows = [
        [
            Paragraph("Attendus", st["th"]),
            Paragraph("Pointés", st["th"]),
            Paragraph("Présents OK", st["th"]),
            Paragraph("Manquants", st["th"]),
            Paragraph("Mal classés", st["th"]),
            Paragraph("Inconnus", st["th"]),
        ],
        [
            Paragraph(str(inventaire_result.get("nb_attendus", 0)), st["td_r"]),
            Paragraph(str(inventaire_result.get("nb_scannes", 0)), st["td_r"]),
            Paragraph(f"<b>{len(presents)}</b>", st["td_r"]),
            Paragraph(f"<b>{len(manquants)}</b>", st["td_r"]),
            Paragraph(f"<b>{len(mal_classes)}</b>", st["td_r"]),
            Paragraph(f"<b>{len(inconnus)}</b>", st["td_r"]),
        ],
    ]
    stbl = Table(syn_rows, colWidths=[29 * mm] * 6)
    stbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("BACKGROUND", (0, 1), (-1, 1), LIGHT_BG),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(stbl)
    story.append(Spacer(1, 4 * mm))

    def _add_section(title_txt: str, items: list[dict[str, Any]], show_boite: bool = False):
        story.append(Paragraph(title_txt, st["h2"]))
        if not items:
            story.append(Paragraph("Aucun titre dans cette catégorie.", st["left"]))
            return
        rows = [[
            Paragraph("N° Titre", st["th"]),
            Paragraph("Nature", st["th"]),
            Paragraph("Dossier", st["th"]),
            Paragraph("Débiteur", st["th"]),
            Paragraph("Montant", st["th"]),
            Paragraph("Boîte enregistrée" if show_boite else "Banque", st["th"]),
        ]]
        for it in items:
            rows.append([
                Paragraph(_esc(it.get("numero")), st["td"]),
                Paragraph(_esc(it.get("type_titre")), st["td"]),
                Paragraph(_esc(it.get("reference")), st["td"]),
                Paragraph(_esc(it.get("debiteur")), st["td"]),
                Paragraph(_fmt_dt(it.get("montant")), st["td_r"]),
                Paragraph(_esc(it.get("boite_actuelle") if show_boite else it.get("banque")), st["td"]),
            ])
        t = Table(rows, colWidths=[26 * mm, 18 * mm, 26 * mm, 48 * mm, 26 * mm, 30 * mm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ]))
        story.append(t)

    _add_section("1. Titres manquants (attendus dans la boîte mais absents)", manquants)
    _add_section("2. Titres mal classés (présents ici mais enregistrés dans une autre boîte)", mal_classes, show_boite=True)
    _add_section("3. Titres présents conformes", presents)

    if inconnus:
        story.append(Paragraph("4. Numéros pointés inconnus en base", st["h2"]))
        story.append(Paragraph(", ".join(_esc(x) for x in inconnus), st["body"]))

    story.append(Spacer(1, 10 * mm))
    sig = Table(
        [[
            Paragraph("<b>Visa Agent Contrôleur</b><br/><br/><br/>", st["left"]),
            Paragraph("<b>Visa Direction / Trésorerie</b><br/><br/><br/>", st["right"]),
        ]],
        colWidths=[87 * mm, 87 * mm],
    )
    story.append(sig)
    story.append(HRFlowable(width="100%", thickness=0.4, color=BORDER))
    story.append(Paragraph(
        f"GestionDéclarations — PV d'Inventaire Physique · Généré le {datetime.now().strftime('%d/%m/%Y à %H:%M')}",
        st["small"],
    ))
    doc.build(story)
    return output_path


def generer_bordereau_remise_caisse_pdf(
    output_path: str,
    societe: Any,
    remise: dict[str, Any],
    dossier_ref: str = "",
    debiteur_nom: str = "",
) -> str:
    """Génère le bordereau officiel A4 de remise en caisse / trésorerie (avec statut de validation agent)."""
    st = _build_styles()
    doc = SimpleDocTemplate(
        output_path, pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
    )
    story: list[Any] = []
    today_str = date.today().strftime("%d/%m/%Y")
    mnt = round(float(remise.get("montant") or 0.0), 3)
    statut_r = str(remise.get("statut") or "EN_ATTENTE").upper()
    statut_lbl = "VALIDÉE PAR AGENT" if statut_r == "VALIDEE" else "EN ATTENTE DE VALIDATION"

    story.append(_header_parties_block(st, societe, "TRÉSORERIE / CAISSE", [
        f"Bordereau N° : {remise.get('id') or '—'}",
        f"Date remise : {_fmt_date_fr(remise.get('date_remise'))}",
        f"Statut : {statut_lbl}",
        f"Agent validateur : {remise.get('agent_validateur') or '—'}",
    ]))
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph("BORDEREAU DE REMISE EN CAISSE (RECOUVREMENT)", st["title"]))
    story.append(Paragraph(f"Dossier {_esc(dossier_ref)}  ·  Débiteur : {_esc(debiteur_nom)}", st["subtitle"]))
    story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
    story.append(Spacer(1, 4 * mm))

    rows = [
        [Paragraph("Rubrique", st["th"]), Paragraph("Détail", st["th"])],
        [Paragraph("Référence bordereau", st["td"]), Paragraph(_esc(remise.get("id") or "—"), st["td"])],
        [Paragraph("Date de remise", st["td"]), Paragraph(_fmt_date_fr(remise.get("date_remise")), st["td"])],
        [Paragraph("Mode de règlement", st["td"]), Paragraph(_esc(remise.get("mode") or "Espèces / Chèque"), st["td"])],
        [Paragraph("Référence pièce / reçu", st["td"]), Paragraph(_esc(remise.get("reference") or "—"), st["td"])],
        [Paragraph("Agent remettant", st["td"]), Paragraph(_esc(remise.get("agent_remettant") or "—"), st["td"])],
        [Paragraph("Agent validateur (Caisse)", st["td"]), Paragraph(_esc(remise.get("agent_validateur") or "En attente"), st["td"])],
        [Paragraph("Date de validation", st["td"]), Paragraph(_fmt_date_fr(remise.get("date_validation")), st["td"])],
        [Paragraph("<b>MONTANT REMIS EN CAISSE</b>", st["bold"]), Paragraph(f"<b>{_fmt_dt(mnt)}</b>", st["td_r"])],
    ]
    tbl = Table(rows, colWidths=[66 * mm, 108 * mm])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("BACKGROUND", (0, -1), (-1, -1), LIGHT_BG),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        f"Arrêté le présent bordereau à la somme de : <b>{_esc(_montant_en_lettres_fr(mnt))}</b>.",
        st["body"],
    ))
    if remise.get("notes"):
        story.append(Paragraph(f"<b>Observations :</b> {_esc(remise.get('notes'))}", st["body"]))

    story.append(Spacer(1, 12 * mm))
    sig = Table(
        [[
            Paragraph("<b>Signature Agent Remettant</b><br/><br/><br/>", st["left"]),
            Paragraph("<b>Cachet & Visa Caisse / Trésorerie</b><br/><br/><br/>", st["right"]),
        ]],
        colWidths=[87 * mm, 87 * mm],
    )
    story.append(sig)
    story.append(HRFlowable(width="100%", thickness=0.4, color=BORDER))
    story.append(Paragraph(
        f"GestionDéclarations — Bordereau Remise en Caisse · Édité le {today_str}",
        st["small"],
    ))
    doc.build(story)
    return output_path


def generer_attestations_par_cheque_pdf(
    output_path: str,
    societe: Any,
    dossier: Any,
    langue: str = "BILINGUE",
    gerant_nom: str = "",
    gerant_cin: str = "",
) -> str:
    """Génère un PDF A4 multi-pages avec 1 attestation de paiement séparée par chèque/traite (FR / AR / Bilingue),
    incluant le nom et CIN du gérant si renseignés."""
    import json as _json_ch
    from recouvrement_juridique import montant_en_lettres_ar

    st = _build_styles()
    doc = SimpleDocTemplate(
        output_path, pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
    )
    lang = (langue or "BILINGUE").strip().upper()
    today_str = date.today().strftime("%d/%m/%Y")
    soc_nom = str(getattr(societe, "raison_sociale", None) or "la Société")
    soc_mf = str(getattr(societe, "identifiant_fiscal", None) or "—")
    deb_nom = str(getattr(dossier, "debiteur_nom", None) or "")
    deb_mf = str(getattr(dossier, "debiteur_mf", None) or "—")
    ref_dos = str(getattr(dossier, "reference", None) or "")

    titres: list[dict[str, Any]] = []
    for raw_field, nature in (("cheques_impayes_json", "Chèque"), ("traites_impayees_json", "Traite")):
        try:
            items = _json_ch.loads(getattr(dossier, raw_field, None) or "[]")
        except Exception:
            items = []
        for it in items:
            titres.append({
                "nature": nature,
                "numero": str(it.get("numero") or "—"),
                "banque": str(it.get("banque") or "—"),
                "montant": round(float(it.get("montant") or 0.0), 3),
            })
    if not titres:
        titres.append({
            "nature": "Dossier",
            "numero": ref_dos or "—",
            "banque": "—",
            "montant": round(float(getattr(dossier, "montant_recouvre", 0.0) or getattr(dossier, "montant_principal", 0.0) or 0.0), 3),
        })

    gerant_fr = f", représentée par son gérant <b>{_esc(gerant_nom)}</b>" + (f" (CIN : {_esc(gerant_cin)})" if gerant_cin else "") if gerant_nom else ""
    gerant_ar = f"، ممثلة في شخص وكيلها {gerant_nom}" + (f" (ب.ت.و: {gerant_cin})" if gerant_cin else "") if gerant_nom else ""

    story: list[Any] = []
    for idx_t, t in enumerate(titres):
        if idx_t > 0:
            story.append(PageBreak())
        mnt = float(t["montant"])
        l_fr = _montant_en_lettres_fr(mnt)
        l_ar = montant_en_lettres_ar(mnt)
        story.append(_header_parties_block(st, societe, "BÉNÉFICIAIRE", [
            deb_nom, f"MF / CIN : {deb_mf}", f"Dossier : {ref_dos}",
        ]))
        story.append(Spacer(1, 5 * mm))

        if lang in ("FR", "BILINGUE"):
            story.append(Paragraph(f"Tunis, le {today_str}  —  Attestation {idx_t + 1}/{len(titres)}", st["right"]))
            story.append(Paragraph("ATTESTATION DE PAIEMENT INDIVIDUELLE", st["title"]))
            story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
            story.append(Spacer(1, 3 * mm))
            story.append(Paragraph(
                f"Nous soussignés, <b>{_esc(soc_nom)}</b> (MF : {_esc(soc_mf)}){gerant_fr}, attestons avoir reçu de "
                f"<b>{_esc(deb_nom)}</b> (MF / CIN : {_esc(deb_mf)}) le règlement intégral du titre suivant : "
                f"<b>{_esc(t['nature'])} n° {_esc(t['numero'])}</b> tiré sur <b>{_esc(t['banque'])}</b>, "
                f"d'un montant de <b>{_fmt_dt(mnt)}</b> (<i>{_esc(l_fr)}</i>).",
                st["body"],
            ))
            story.append(Paragraph("La présente attestation est délivrée à l'intéressé(e) pour servir et valoir ce que de droit.", st["body"]))

        if lang == "BILINGUE":
            story.append(Spacer(1, 5 * mm))
            story.append(HRFlowable(width="100%", thickness=0.6, color=BORDER))
            story.append(Spacer(1, 4 * mm))

        if lang in ("AR", "BILINGUE"):
            story.append(Paragraph(_esc(_ar("شهادة خلاص فردية")), st["ar_title"]))
            story.append(Paragraph(_esc(_ar(f"تونس في {today_str}  —  سند {idx_t + 1}/{len(titres)}")), st["ar_sub"]))
            story.append(HRFlowable(width="100%", thickness=1.0, color=NAVY))
            story.append(Spacer(1, 3 * mm))
            ar_t = (
                f"نشهد نحن الممضون أسفله، شركة {soc_nom} (المعرف الجبائي: {soc_mf}){gerant_ar}، "
                f"أننا تسلمنا من السيد(ة) / شركة {deb_nom} (المعرف / ب.ت.و: {deb_mf}) "
                f"الخلاص الكامل للسند عدد {t['numero']} المسحوب على {t['banque']} بمبلغ {_fmt_dt(mnt)}، أي بلسان القلم:"
            )
            story.append(Paragraph(_esc(_ar(ar_t)), st["ar_body"]))
            story.append(Paragraph(_esc(_ar(l_ar)), st["ar_bold"]))
            story.append(Paragraph(_esc(_ar("سلمت هذه الشهادة للمعني بالأمر للإدلاء بها لدى من يهمه الأمر.")), st["ar_body"]))

        story.append(Spacer(1, 10 * mm))
        story.append(Paragraph("<b>Cachet & Signature de la Société</b>", st["right"]))

    doc.build(story)
    return output_path


def generer_bordereau_lot_pdf(
    output_path: str,
    societe: Any,
    dossiers: list[Any],
    type_bordereau: str = "SRC",
    intervenant_nom: str = "",
) -> str:
    """Génère un bordereau A4 groupé (Remise en lot à une SRC OU PV de Créances Irrécouvrables)."""
    st = _build_styles()
    doc = SimpleDocTemplate(
        output_path, pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
    )
    today_str = date.today().strftime("%d/%m/%Y")
    is_irr = (type_bordereau or "SRC").strip().upper() == "IRRECOUVRABLE"
    title_txt = "BORDEREAU / PV DE CRÉANCES IRRÉCOUVRABLES" if is_irr else "BORDEREAU DE REMISE GROUPÉE EN SOCIÉTÉ DE RECOUVREMENT (SRC)"
    right_title = "DIRECTION / COMPTABILITÉ" if is_irr else "SOCIÉTÉ DE RECOUVREMENT (SRC)"

    story: list[Any] = [
        _header_parties_block(st, societe, right_title, [
            intervenant_nom or ("Passage en perte / Provision" if is_irr else "Société de recouvrement mandatée"),
            f"Date d'édition : {today_str}",
            f"Nombre de dossiers : {len(dossiers)}",
        ]),
        Spacer(1, 5 * mm),
        Paragraph(title_txt, st["title"]),
        HRFlowable(width="100%", thickness=1.0, color=NAVY),
        Spacer(1, 4 * mm),
    ]

    rows: list[list[Any]] = [[
        Paragraph("Référence", st["th"]),
        Paragraph("Débiteur", st["th"]),
        Paragraph("Ouverture", st["th"]),
        Paragraph("Principal", st["th"]),
        Paragraph("Recouvré", st["th"]),
        Paragraph("Reste dû", st["th"]),
    ]]
    tot_pr = tot_rec = tot_res = 0.0
    for d in dossiers:
        pr = round(float(getattr(d, "montant_principal", 0.0) or 0.0), 3)
        rec = round(float(getattr(d, "montant_recouvre", 0.0) or 0.0), 3)
        res = round(float(getattr(d, "reste_a_recouvrer", 0.0) or 0.0), 3)
        tot_pr += pr
        tot_rec += rec
        tot_res += res
        rows.append([
            Paragraph(_esc(getattr(d, "reference", "")), st["td"]),
            Paragraph(_esc(getattr(d, "debiteur_nom", "")), st["td"]),
            Paragraph(_fmt_date_fr(getattr(d, "date_ouverture", None)), st["td"]),
            Paragraph(_fmt_dt(pr), st["td_r"]),
            Paragraph(_fmt_dt(rec), st["td_r"]),
            Paragraph(f"<b>{_fmt_dt(res)}</b>", st["td_r"]),
        ])
    rows.append([
        Paragraph(f"<b>TOTAL ({len(dossiers)} dossier(s))</b>", st["bold"]), "", "",
        Paragraph(f"<b>{_fmt_dt(tot_pr)}</b>", st["td_r"]),
        Paragraph(f"<b>{_fmt_dt(tot_rec)}</b>", st["td_r"]),
        Paragraph(f"<b>{_fmt_dt(tot_res)}</b>", st["td_r"]),
    ])
    tbl = Table(rows, colWidths=[26 * mm, 52 * mm, 22 * mm, 24 * mm, 24 * mm, 26 * mm])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("BACKGROUND", (0, -1), (-1, -1), LIGHT_BG),
        ("SPAN", (0, -1), (2, -1)),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        f"Arrêté le présent bordereau à la somme nette de : <b>{_esc(_montant_en_lettres_fr(tot_res))}</b>.",
        st["body"],
    ))
    story.append(Spacer(1, 10 * mm))
    story.append(Table(
        [[
            Paragraph("<b>Cachet & Signature Société</b><br/><br/><br/>", st["left"]),
            Paragraph("<b>Accusé de réception / Visa</b><br/><br/><br/>", st["right"]),
        ]],
        colWidths=[87 * mm, 87 * mm],
    ))
    doc.build(story)
    return output_path


def generer_rapport_mensuel_recouvrement_pdf(
    output_path: str,
    societe: Any,
    dossiers: list[Any],
    mois: Optional[int] = None,
    annee: Optional[int] = None,
) -> str:
    """Génère le Rapport Mensuel & État Comptable de Recouvrement A4."""
    from recouvrement_juridique import calculer_dashboard_recouvrement

    st = _build_styles()
    doc = SimpleDocTemplate(
        output_path, pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
    )
    today = date.today()
    m_lbl = f"{mois or today.month:02d}/{annee or today.year}"
    dash = calculer_dashboard_recouvrement(dossiers)

    story: list[Any] = [
        _header_parties_block(st, societe, "RAPPORT MENSUEL & ÉTAT COMPTABLE", [
            f"Période : {m_lbl}",
            f"Édité le : {today.strftime('%d/%m/%Y')}",
            f"Dossiers : {dash['nb_total']} (Actifs : {dash['nb_actifs']} · Soldés : {dash['nb_soldes']})",
        ]),
        Spacer(1, 5 * mm),
        Paragraph(f"RAPPORT MENSUEL DE RECOUVREMENT — {m_lbl}", st["title"]),
        Paragraph("Synthèse comptable : Encours Interne / SRC / Judiciaire, Taux de recouvrement & Encaissements 6 mois", st["subtitle"]),
        HRFlowable(width="100%", thickness=1.0, color=NAVY),
        Spacer(1, 4 * mm),
    ]

    kpi_rows = [
        [Paragraph("Indicateur", st["th"]), Paragraph("Montant / Valeur", st["th"])],
        [Paragraph("Total créances gérées (Principal + Intérêts + Frais)", st["td"]), Paragraph(_fmt_dt(dash["total_du"]), st["td_r"])],
        [Paragraph("Total recouvré cumulé", st["td"]), Paragraph(_fmt_dt(dash["total_recouvre"]), st["td_r"])],
        [Paragraph("Taux global de recouvrement", st["td"]), Paragraph(f"<b>{dash['taux_recouvrement_pct']:.1f} %</b>", st["td_r"])],
        [Paragraph("Encours gestion interne", st["td"]), Paragraph(_fmt_dt(dash["encours_interne"]), st["td_r"])],
        [Paragraph("Encours confié SRC", st["td"]), Paragraph(_fmt_dt(dash["encours_src"]), st["td_r"])],
        [Paragraph("Encours Judiciaire (Huissier / Maître)", st["td"]), Paragraph(_fmt_dt(dash["encours_judiciaire"]), st["td_r"])],
        [Paragraph("<b>SOLDE RESTANT À RECOUVRER</b>", st["bold"]), Paragraph(f"<b>{_fmt_dt(dash['reste_total'])}</b>", st["td_r"])],
    ]
    ktbl = Table(kpi_rows, colWidths=[124 * mm, 50 * mm])
    ktbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("BACKGROUND", (0, -1), (-1, -1), LIGHT_BG),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(ktbl)
    story.append(Spacer(1, 4 * mm))

    story.append(Paragraph("Évolution des encaissements (6 derniers mois)", st["h2"]))
    m_rows: list[list[Any]] = [[Paragraph("Mois", st["th"]), Paragraph("Encaissements (DT)", st["th"])]]
    for item in dash["encaissements_6_mois"]:
        m_rows.append([Paragraph(_esc(item["label"]), st["td"]), Paragraph(_fmt_dt(item["montant"]), st["td_r"])])
    mtbl = Table(m_rows, colWidths=[87 * mm, 87 * mm])
    mtbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    story.append(mtbl)
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph(
        f"GestionDéclarations — Rapport Mensuel Recouvrement · Édité le {datetime.now().strftime('%d/%m/%Y à %H:%M')}",
        st["small"],
    ))
    doc.build(story)
    return output_path
