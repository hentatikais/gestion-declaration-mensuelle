#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
commercial_pdf_qt.py — Éditions PDF A4 officielles (conformes DGI Tunisie) et Exports Excel
pour le Pack Gestion Commerciale, Stock & Production.
"""

import html
import os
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

_TITRES_DOC: dict[tuple[str, str], str] = {
    ("VENTE", "DEVIS"): "DEVIS CLIENT",
    ("VENTE", "BC"): "BON DE COMMANDE CLIENT",
    ("VENTE", "BL"): "BON DE LIVRAISON",
    ("VENTE", "RETOUR"): "BON DE RETOUR CLIENT",
    ("VENTE", "FACTURE"): "FACTURE DE VENTE",
    ("VENTE", "AVOIR"): "FACTURE D'AVOIR CLIENT",
    ("ACHAT", "DEVIS"): "DEMANDE DE DEVIS FOURNISSEUR",
    ("ACHAT", "BC"): "BON DE COMMANDE FOURNISSEUR",
    ("ACHAT", "BR"): "BON DE RÉCEPTION FOURNISSEUR",
    ("ACHAT", "FACTURE"): "FACTURE D'ACHAT",
    ("ACHAT", "AVOIR"): "AVOIR FOURNISSEUR",
}


def _esc(val: Any) -> str:
    return html.escape(str(val or "").strip())


def _fmt_dt(val: Any) -> str:
    try:
        v = float(val or 0.0)
    except (ValueError, TypeError):
        v = 0.0
    return f"{v:,.3f}".replace(",", " ")


def _int_to_fr(n: int) -> str:
    """Convertit un entier positif (< 10^12) en français standard (pour arrêté de facture DGI)."""
    if n == 0:
        return "Zéro"
    unites = [
        "", "Un", "Deux", "Trois", "Quatre", "Cinq", "Six", "Sept", "Huit", "Neuf",
        "Dix", "Onze", "Douze", "Treize", "Quatorze", "Quinze", "Seize",
        "Dix-Sept", "Dix-Huit", "Dix-Neuf",
    ]
    dizaines = ["", "", "Vingt", "Trente", "Quarante", "Cinquante", "Soixante", "Soixante", "Quatre-Vingt", "Quatre-Vingt"]

    def _lt100(x: int) -> str:
        if x < 20:
            return unites[x]
        d, u = divmod(x, 10)
        if d in (7, 9):
            u2 = u + 10
            sep = " et " if (d == 7 and u == 1) else "-"
            return f"{dizaines[d]}{sep}{unites[u2]}"
        if u == 0:
            return dizaines[d] + ("s" if d == 8 else "")
        sep = " et " if (u == 1 and d != 8) else "-"
        return f"{dizaines[d]}{sep}{unites[u]}"

    def _lt1000(x: int) -> str:
        c, r = divmod(x, 100)
        if c == 0:
            return _lt100(r)
        c_str = "Cent" if c == 1 else f"{unites[c]} Cent" + ("s" if r == 0 else "")
        return c_str if r == 0 else f"{c_str} {_lt100(r)}"

    parts: list[str] = []
    milliards, rem = divmod(n, 1_000_000_000)
    millions, rem = divmod(rem, 1_000_000)
    milliers, reste = divmod(rem, 1_000)
    if milliards:
        parts.append(f"{_lt1000(milliards)} Milliard" + ("s" if milliards > 1 else ""))
    if millions:
        parts.append(f"{_lt1000(millions)} Million" + ("s" if millions > 1 else ""))
    if milliers:
        parts.append("Mille" if milliers == 1 else f"{_lt1000(milliers)} Mille")
    if reste:
        parts.append(_lt1000(reste))
    return " ".join(parts)


def montant_en_lettres_tnd(montant: float) -> str:
    """Formate un montant en Dinars Tunisiens & Millimes en toutes lettres (arrêté légal de facture)."""
    val = round(abs(float(montant or 0.0)), 3)
    dinars = int(val)
    millimes = round((val - dinars) * 1000)
    if millimes >= 1000:
        dinars += 1
        millimes -= 1000
    d_lbl = "Dinar" if dinars <= 1 else "Dinars"
    m_lbl = "Millime" if millimes <= 1 else "Millimes"
    return f"{_int_to_fr(dinars)} {d_lbl} et {_int_to_fr(millimes)} {m_lbl}"


DEFAULT_FACTURE_TEMPLATE: dict[str, Any] = {
    "style": "MODERNE",                # MODERNE | CLASSIQUE | COMPACT
    "couleur_principale": "#1E3A5F",
    "logo_path": "",
    "logo_position": "GAUCHE",         # GAUCHE | DROITE
    "telephone": "",
    "email": "",
    "site_web": "",
    "banque": "",
    "rib": "",
    "afficher_recap_tva": True,
    "afficher_filigrane": True,
    "afficher_signatures": True,
    "conditions_paiement": "",
    "pied_page": "",
}


def parse_facture_template(raw: Any) -> dict[str, Any]:
    """Parse et normalise le JSON de configuration du modèle de facture société."""
    import json
    cfg = dict(DEFAULT_FACTURE_TEMPLATE)
    data: Any = raw
    if isinstance(raw, str) and raw.strip():
        try:
            data = json.loads(raw)
        except Exception:
            data = {}
    if isinstance(data, dict):
        for k in DEFAULT_FACTURE_TEMPLATE:
            if k in data and data[k] is not None:
                cfg[k] = data[k]
    st_v = str(cfg.get("style") or "MODERNE").strip().upper()
    cfg["style"] = st_v if st_v in ("MODERNE", "CLASSIQUE", "COMPACT") else "MODERNE"
    lp_v = str(cfg.get("logo_position") or "GAUCHE").strip().upper()
    cfg["logo_position"] = lp_v if lp_v in ("GAUCHE", "DROITE") else "GAUCHE"
    cfg["afficher_recap_tva"] = bool(cfg.get("afficher_recap_tva", True))
    cfg["afficher_filigrane"] = bool(cfg.get("afficher_filigrane", True))
    cfg["afficher_signatures"] = bool(cfg.get("afficher_signatures", True))
    return cfg


def _hex_color_safe(val: Any, fallback: Any = NAVY) -> Any:
    s = str(val or "").strip()
    if s.startswith("#") and len(s) in (4, 7):
        try:
            return colors.HexColor(s)
        except Exception:
            pass
    return fallback


def _styles(accent: Any = NAVY, compact: bool = False) -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    f_td = 7.4 if compact else 8.0
    l_td = 9.5 if compact else 10.5
    return {
        "title": ParagraphStyle("CMT", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=13 if compact else 14, leading=16 if compact else 17, textColor=accent, alignment=TA_CENTER, spaceAfter=3),
        "title_w": ParagraphStyle("CMTW", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=13 if compact else 14, leading=16 if compact else 17, textColor=WHITE, alignment=TA_LEFT, spaceAfter=2),
        "sub": ParagraphStyle("CMS", parent=base["Normal"], fontName="Helvetica", fontSize=8.2 if compact else 8.8, leading=11 if compact else 12, textColor=SLATE, alignment=TA_CENTER, spaceAfter=5),
        "sub_w": ParagraphStyle("CMSW", parent=base["Normal"], fontName="Helvetica", fontSize=8.2, leading=11, textColor=colors.HexColor("#E2E8F0"), alignment=TA_LEFT),
        "h2": ParagraphStyle("CMH2", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=10, leading=13, textColor=accent, spaceBefore=4, spaceAfter=2),
        "th": ParagraphStyle("CMTH", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=f_td, leading=l_td, textColor=WHITE, alignment=TA_CENTER),
        "td": ParagraphStyle("CMTD", parent=base["Normal"], fontName="Helvetica", fontSize=f_td, leading=l_td, textColor=colors.black, alignment=TA_LEFT),
        "td_r": ParagraphStyle("CMTDR", parent=base["Normal"], fontName="Helvetica", fontSize=f_td, leading=l_td, textColor=colors.black, alignment=TA_RIGHT),
        "bold": ParagraphStyle("CMB", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=f_td + 0.5, leading=l_td + 0.5, textColor=accent, alignment=TA_LEFT),
        "small": ParagraphStyle("CMSM", parent=base["Normal"], fontName="Helvetica", fontSize=7.3, leading=9.8, textColor=SLATE, alignment=TA_CENTER),
    }


def generer_document_commercial_pdf(
    output_path: str,
    societe: Any,
    doc_comm: Any,
    chiffre: bool = True,
    template_override: Optional[dict[str, Any]] = None,
) -> str:
    """Génère le PDF A4 officiel d'un document commercial (Devis, BC, BL/BR/Retour, Facture, Avoir)
    selon le modèle personnalisable de la société (logo, style, couleur, récap TVA, RIB, filigrane)."""
    tpl = parse_facture_template(
        template_override if template_override is not None else getattr(societe, "facture_template_json", None)
    )
    style_mode = str(tpl["style"])
    compact = style_mode == "COMPACT"
    accent = _hex_color_safe(tpl.get("couleur_principale"), NAVY)
    st = _styles(accent=accent, compact=compact)
    pad_v = 2.2 if compact else 3.5

    pdf = SimpleDocTemplate(
        output_path, pagesize=A4,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=20 * mm,
    )

    sens = str(getattr(doc_comm, "sens", "VENTE") or "VENTE").upper()
    tdoc = str(getattr(doc_comm, "type_doc", "FACTURE") or "FACTURE").upper()
    titre = _TITRES_DOC.get((sens, tdoc), f"{tdoc} {sens}")
    soc_nom = _esc(getattr(societe, "raison_sociale", None) or "Société")
    soc_mf = _esc(getattr(societe, "identifiant_fiscal", None) or "—")
    soc_rc = _esc(getattr(societe, "registre_commerce", None) or "—")
    soc_adr = _esc(getattr(societe, "adresse", None) or "")
    tiers_lbl = "Client" if sens == "VENTE" else "Fournisseur"

    contact_parts = []
    if str(tpl.get("telephone") or "").strip():
        contact_parts.append(f"Tél : {_esc(tpl['telephone'])}")
    if str(tpl.get("email") or "").strip():
        contact_parts.append(f"Email : {_esc(tpl['email'])}")
    if str(tpl.get("site_web") or "").strip():
        contact_parts.append(_esc(tpl["site_web"]))

    soc_block_lines = [
        f"<b>{soc_nom}</b>",
        f"MF : {soc_mf}  ·  RC : {soc_rc}" + (f"  ·  {soc_adr}" if soc_adr else ""),
    ]
    if contact_parts:
        soc_block_lines.append("  ·  ".join(contact_parts))
    soc_para = Paragraph("<br/>".join(soc_block_lines), st["td"])

    logo_flow: Any = None
    lp = str(tpl.get("logo_path") or "").strip()
    if lp and os.path.isfile(lp):
        try:
            from reportlab.lib.utils import ImageReader
            from reportlab.platypus import Image as RLImage
            ir = ImageReader(lp)
            iw, ih = ir.getSize()
            if iw > 0 and ih > 0:
                max_lw, max_lh = 38.0 * mm, 19.0 * mm
                sc = min(max_lw / float(iw), max_lh / float(ih))
                logo_flow = RLImage(lp, width=float(iw) * sc, height=float(ih) * sc)
        except Exception:
            logo_flow = None

    story: list[Any] = []
    if logo_flow is not None:
        if tpl.get("logo_position") == "DROITE":
            hdr_t = Table([[soc_para, logo_flow]], colWidths=[144 * mm, 42 * mm])
            hdr_t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (1, 0), (1, 0), "RIGHT")]))
        else:
            hdr_t = Table([[logo_flow, soc_para]], colWidths=[42 * mm, 144 * mm])
            hdr_t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (0, 0), (0, 0), "LEFT")]))
        story.append(hdr_t)
    else:
        story.append(soc_para)

    story.append(Spacer(1, 2.5 * mm))
    if style_mode == "MODERNE":
        banner = Table(
            [[
                Paragraph(f"{titre} N° {_esc(doc_comm.numero)}", st["title_w"]),
                Paragraph(
                    f"Date : {_esc(doc_comm.date_doc)}<br/>Statut : {_esc(doc_comm.statut)} · TVA : {_esc(doc_comm.regime_tva)}",
                    st["sub_w"],
                ),
            ]],
            colWidths=[126 * mm, 60 * mm],
        )
        banner.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), accent),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ]))
        story.append(banner)
        story.append(Spacer(1, 3 * mm))
    else:
        story.append(HRFlowable(width="100%", thickness=1.2, color=accent))
        story.append(Spacer(1, 2.5 * mm))
        story.append(Paragraph(f"{titre} N° {_esc(doc_comm.numero)}", st["title"]))
        story.append(Paragraph(
            f"Date : {_esc(doc_comm.date_doc)}  ·  Statut : {_esc(doc_comm.statut)}  ·  Régime TVA : {_esc(doc_comm.regime_tva)}",
            st["sub"],
        ))

    mag_lbl = ""
    if getattr(doc_comm, "depot_id", None) is not None:
        try:
            from sqlalchemy.orm import object_session
            from models import DepotStock
            s_cur = object_session(doc_comm)
            if s_cur is not None:
                dep_o: Any = s_cur.get(DepotStock, int(doc_comm.depot_id))
                if dep_o is not None:
                    mag_lbl = f"{dep_o.code} — {dep_o.nom}"
        except Exception:
            pass

    left_info = [
        f"<b>{tiers_lbl} :</b> {_esc(doc_comm.tiers_nom)}",
        f"<b>MF :</b> {_esc(doc_comm.tiers_mf or '—')}",
    ]
    if mag_lbl:
        left_info.append(f"<b>Magasin d'origine :</b> {_esc(mag_lbl)}")
    adr_liv = str(getattr(doc_comm, "adresse_livraison", None) or "").strip()
    if adr_liv:
        left_info.append(f"<b>Adresse de livraison :</b> {_esc(adr_liv)}")
    chauf = str(getattr(doc_comm, "chauffeur_nom", None) or "").strip()
    camion = str(getattr(doc_comm, "camion_immatriculation", None) or "").strip()
    if chauf or camion:
        left_info.append(f"<b>Transport :</b> Chauffeur {_esc(chauf or '—')}  ·  Camion {_esc(camion or '—')}")

    right_info = [
        f"<b>Échéance :</b> {_esc(doc_comm.date_echeance or '—')}",
    ]
    d_souh = str(getattr(doc_comm, "date_livraison_souhaitee", None) or "").strip()
    d_plan = str(getattr(doc_comm, "date_livraison_planifiee", None) or "").strip()
    d_eff = str(getattr(doc_comm, "date_livraison_effective", None) or "").strip()
    if d_souh or d_plan or d_eff:
        liv_parts = []
        if d_souh:
            liv_parts.append(f"Souhaitée : {_esc(d_souh)}")
        if d_plan:
            liv_parts.append(f"Planifiée : {_esc(d_plan)}")
        if d_eff:
            liv_parts.append(f"Effective : {_esc(d_eff)}")
        right_info.append(f"<b>Livraison :</b> {' · '.join(liv_parts)}")
    if getattr(doc_comm, "num_autorisation_suspension", None):
        right_info.append(
            f"<b>Suspension TVA :</b> {_esc(doc_comm.num_autorisation_suspension)} ({_esc(doc_comm.date_autorisation_suspension or '')})"
        )
    else:
        right_info.append(f"<b>Référence :</b> {_esc(doc_comm.notes or '—')}")

    # Indication automatique des documents liés amont (BC / BL(s) / BR(s) / Facture d'origine)
    docs_lies_txt = str(getattr(doc_comm, "docs_lies_label", None) or "").strip()
    if not docs_lies_txt and getattr(doc_comm, "id", None) is not None:
        try:
            from sqlalchemy.orm import object_session
            from commercial_engine import lister_documents_lies
            s_dl = object_session(doc_comm)
            soc_id_dl = getattr(doc_comm, "societe_id", None) or getattr(societe, "id", None)
            if s_dl is not None and soc_id_dl is not None:
                dl_res = lister_documents_lies(s_dl, int(soc_id_dl), int(doc_comm.id))
                amont_nums = [
                    f"{d['type_doc']} {d['numero']}"
                    for d in dl_res.get("documents", [])
                    if d.get("relation") == "AMONT"
                ]
                if amont_nums:
                    docs_lies_txt = " · ".join(amont_nums[:6])
        except Exception:
            docs_lies_txt = ""
    if docs_lies_txt:
        right_info.append(f"<b>Documents liés :</b> {_esc(docs_lies_txt)}")

    info_tbl = Table(
        [[
            Paragraph("<br/>".join(left_info), st["td"]),
            Paragraph("<br/>".join(right_info), st["td"]),
        ]],
        colWidths=[93 * mm, 93 * mm],
    )
    info_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BG),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(info_tbl)
    story.append(Spacer(1, 4 * mm))

    if chiffre:
        rows: list[list[Any]] = [[
            Paragraph("Réf.", st["th"]),
            Paragraph("Désignation", st["th"]),
            Paragraph("Qté", st["th"]),
            Paragraph("PU HT", st["th"]),
            Paragraph("Rem.%", st["th"]),
            Paragraph("TVA%", st["th"]),
            Paragraph("Total HT", st["th"]),
        ]]
        for lg in (getattr(doc_comm, "lignes", None) or []):
            rows.append([
                Paragraph(_esc(lg.reference or "—"), st["td"]),
                Paragraph(_esc(lg.designation), st["td"]),
                Paragraph(f"{float(lg.quantite or 0.0):g} {_esc(lg.unite)}", st["td_r"]),
                Paragraph(_fmt_dt(lg.prix_unitaire_ht), st["td_r"]),
                Paragraph(f"{float(lg.remise_pct or 0.0):g}%" if float(lg.remise_pct or 0.0) > 0 else "—", st["td_r"]),
                Paragraph(f"{float(lg.taux_tva or 0.0):g}%", st["td_r"]),
                Paragraph(_fmt_dt(lg.total_ht), st["td_r"]),
            ])
        col_w = [22 * mm, 72 * mm, 20 * mm, 22 * mm, 13 * mm, 13 * mm, 24 * mm]
    else:
        rows = [[
            Paragraph("Réf.", st["th"]),
            Paragraph("Désignation", st["th"]),
            Paragraph("Unité", st["th"]),
            Paragraph("Quantité livrée", st["th"]),
        ]]
        for lg in (getattr(doc_comm, "lignes", None) or []):
            rows.append([
                Paragraph(_esc(lg.reference or "—"), st["td"]),
                Paragraph(_esc(lg.designation), st["td"]),
                Paragraph(_esc(lg.unite), st["td"]),
                Paragraph(f"{float(lg.quantite or 0.0):g}", st["td_r"]),
            ])
        col_w = [30 * mm, 106 * mm, 22 * mm, 28 * mm]

    # Étirement pleine page A4 : ajoute une zone de remplissage verticale cadrée
    # lorsque le nombre de lignes est faible afin d'ancrer les totaux et signatures en bas de page.
    nb_data_rows = max(0, len(rows) - 1)
    est_row_h_mm = 6.2 if compact else 7.2
    target_body_mm = 90.0 if chiffre else 155.0
    if not tpl.get("afficher_signatures", True):
        target_body_mm += 22.0
    filler_h_mm = target_body_mm - (nb_data_rows * est_row_h_mm)
    row_heights: Optional[list[Any]] = None
    has_filler = False
    if filler_h_mm > 10.0:
        has_filler = True
        rows.append(["" for _ in col_w])
        row_heights = [None] * (len(rows) - 1) + [filler_h_mm * mm]

    tbl = Table(rows, colWidths=col_w, rowHeights=row_heights, repeatRows=1)
    tbl_styles: list[Any] = [
        ("BACKGROUND", (0, 0), (-1, 0), accent),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2 if has_filler else -1), [WHITE, LIGHT_BG]),
        ("BOX", (0, 0), (-1, -1), 0.5, accent),
        ("LINEBEFORE", (1, 0), (-1, -1), 0.35, BORDER),
        ("LINEBELOW", (0, 0), (-1, -2 if has_filler else -1), 0.3, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), pad_v),
        ("BOTTOMPADDING", (0, 0), (-1, -1), pad_v),
    ]
    tbl.setStyle(TableStyle(tbl_styles))
    story.append(tbl)
    story.append(Spacer(1, 4 * mm))

    if chiffre:
        tot_rows: list[list[Any]] = [
            [Paragraph("Total HT Net", st["td"]), Paragraph(f"{_fmt_dt(doc_comm.total_ht)} DT", st["td_r"])],
        ]
        if float(doc_comm.total_fodec or 0.0) > 0.005:
            tot_rows.append([Paragraph("FODEC (1 %)", st["td"]), Paragraph(f"{_fmt_dt(doc_comm.total_fodec)} DT", st["td_r"])])
        tot_rows.append([Paragraph("Total TVA", st["td"]), Paragraph(f"{_fmt_dt(doc_comm.total_tva)} DT", st["td_r"])])
        if float(doc_comm.timbre or 0.0) > 0.005:
            tot_rows.append([Paragraph("Droit de Timbre Fiscal", st["td"]), Paragraph(f"{_fmt_dt(doc_comm.timbre)} DT", st["td_r"])])
        tot_rows.append([Paragraph("<b>TOTAL TTC</b>", st["bold"]), Paragraph(f"<b>{_fmt_dt(doc_comm.total_ttc)} DT</b>", st["td_r"])])
        if float(doc_comm.montant_rs or 0.0) > 0.005:
            tot_rows.append([Paragraph("Retenue à la source", st["td"]), Paragraph(f"-{_fmt_dt(doc_comm.montant_rs)} DT", st["td_r"])])
            tot_rows.append([Paragraph("<b>NET À PAYER</b>", st["bold"]), Paragraph(f"<b>{_fmt_dt(doc_comm.net_a_payer)} DT</b>", st["td_r"])])

        mnt_paye_val = round(float(getattr(doc_comm, "montant_paye", 0.0) or 0.0), 3)
        base_du = (
            float(doc_comm.net_a_payer)
            if float(doc_comm.montant_rs or 0.0) > 0.005
            else float(doc_comm.total_ttc or 0.0)
        )
        reste_a_payer = round(max(0.0, base_du - mnt_paye_val), 3)
        if tdoc not in ("DEVIS", "AVOIR"):
            tot_rows.append([
                Paragraph("Règlements / Acomptes effectués", st["td"]),
                Paragraph(f"{_fmt_dt(mnt_paye_val)} DT", st["td_r"]),
            ])
            tot_rows.append([
                Paragraph("<b>RESTE À PAYER</b>", st["bold"]),
                Paragraph(f"<b>{_fmt_dt(reste_a_payer)} DT</b>", st["td_r"]),
            ])

        t_tot = Table(tot_rows, colWidths=[54 * mm, 34 * mm], hAlign="RIGHT")
        t_tot.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
            ("BACKGROUND", (0, -1), (-1, -1), LIGHT_BG),
            ("TOPPADDING", (0, 0), (-1, -1), pad_v),
            ("BOTTOMPADDING", (0, 0), (-1, -1), pad_v),
        ]))

        # Collecte du détail des règlements / acomptes imputés sur ce document (ou ses documents sources BC/BL)
        reg_rows_data: list[dict[str, Any]] = []
        explicit_regs = getattr(doc_comm, "reglements_detail", None)
        if isinstance(explicit_regs, list):
            reg_rows_data = list(explicit_regs)
        elif getattr(doc_comm, "id", None) is not None and tdoc not in ("DEVIS", "AVOIR"):
            try:
                import json as _json_r
                from sqlalchemy.orm import object_session
                from models import DocumentCommercial as _DC_R, ReglementCommercial as _RC_R
                s_r = object_session(doc_comm)
                if s_r is not None:
                    chain_ids: set[int] = {int(doc_comm.id)}
                    cur_src = getattr(doc_comm, "source_doc_id", None)
                    for _ in range(3):
                        if cur_src is None:
                            break
                        chain_ids.add(int(cur_src))
                        p_doc: Any = s_r.get(_DC_R, int(cur_src))
                        cur_src = getattr(p_doc, "source_doc_id", None) if p_doc is not None else None
                    if getattr(doc_comm, "source_doc_ids_json", None):
                        try:
                            for xid in _json_r.loads(str(doc_comm.source_doc_ids_json)):
                                chain_ids.add(int(xid))
                        except Exception:
                            pass
                    soc_id_r = getattr(doc_comm, "societe_id", None) or getattr(societe, "id", None)
                    if soc_id_r is not None:
                        regs_q = (
                            s_r.query(_RC_R)
                            .filter_by(societe_id=int(soc_id_r))
                            .order_by(_RC_R.date_reglement.asc(), _RC_R.id.asc())
                            .all()
                        )
                        for rg in regs_q:
                            if not rg.imputations_json:
                                continue
                            try:
                                imps = _json_r.loads(str(rg.imputations_json))
                            except Exception:
                                continue
                            mnt_match = sum(
                                float(im.get("montant") or 0.0)
                                for im in (imps or [])
                                if isinstance(im, dict) and im.get("document_id") is not None and int(im["document_id"]) in chain_ids
                            )
                            if mnt_match > 0.005:
                                reg_rows_data.append({
                                    "date": str(rg.date_reglement or "")[:10],
                                    "mode": str(rg.mode_paiement or ""),
                                    "reference": str(rg.reference or ""),
                                    "banque": str(rg.banque or ""),
                                    "montant": round(mnt_match, 3),
                                })
            except Exception:
                reg_rows_data = []

        t_reg_tbl: Any = None
        if reg_rows_data and tdoc not in ("DEVIS", "AVOIR"):
            r_rows: list[list[Any]] = [[
                Paragraph("Date", st["th"]),
                Paragraph("Mode", st["th"]),
                Paragraph("Réf. / Banque", st["th"]),
                Paragraph("Montant (DT)", st["th"]),
            ]]
            for rd in reg_rows_data:
                ref_bq = " · ".join(x for x in (str(rd.get("reference") or "").strip(), str(rd.get("banque") or "").strip()) if x) or "—"
                r_rows.append([
                    Paragraph(_esc(rd.get("date") or "—"), st["td"]),
                    Paragraph(_esc(rd.get("mode") or "—"), st["td"]),
                    Paragraph(_esc(ref_bq), st["td"]),
                    Paragraph(_fmt_dt(rd.get("montant")), st["td_r"]),
                ])
            t_reg_tbl = Table(r_rows, colWidths=[21 * mm, 18 * mm, 31 * mm, 22 * mm])
            t_reg_tbl.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), accent),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, LIGHT_BG]),
                ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), pad_v),
                ("BOTTOMPADDING", (0, 0), (-1, -1), pad_v),
            ]))

        left_stack: list[Any] = []
        if tpl.get("afficher_recap_tva", True):
            tva_map: dict[float, list[float]] = {}
            for lg in (getattr(doc_comm, "lignes", None) or []):
                tx = round(float(getattr(lg, "taux_tva", 0.0) or 0.0), 2)
                base_ht = float(getattr(lg, "total_ht", 0.0) or 0.0) + float(getattr(lg, "total_fodec", 0.0) or 0.0)
                mnt_tva = float(getattr(lg, "total_tva", 0.0) or 0.0)
                if tx not in tva_map:
                    tva_map[tx] = [0.0, 0.0]
                tva_map[tx][0] = round(tva_map[tx][0] + base_ht, 3)
                tva_map[tx][1] = round(tva_map[tx][1] + mnt_tva, 3)
            rec_rows: list[list[Any]] = [[
                Paragraph("Taux TVA", st["th"]),
                Paragraph("Base HT (DT)", st["th"]),
                Paragraph("Montant TVA (DT)", st["th"]),
            ]]
            for tx in sorted(tva_map.keys(), reverse=True):
                rec_rows.append([
                    Paragraph(f"{tx:g} %", st["td_r"]),
                    Paragraph(_fmt_dt(tva_map[tx][0]), st["td_r"]),
                    Paragraph(_fmt_dt(tva_map[tx][1]), st["td_r"]),
                ])
            if len(rec_rows) == 1:
                rec_rows.append([Paragraph("0 %", st["td_r"]), Paragraph(_fmt_dt(doc_comm.total_ht), st["td_r"]), Paragraph("0.000", st["td_r"])])
            t_rec = Table(rec_rows, colWidths=[24 * mm, 34 * mm, 34 * mm])
            t_rec.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), accent),
                ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), pad_v),
                ("BOTTOMPADDING", (0, 0), (-1, -1), pad_v),
            ]))
            left_stack.append(t_rec)

        if t_reg_tbl is not None:
            if left_stack:
                left_stack.append(Spacer(1, 2.5 * mm))
            left_stack.append(Paragraph("<b>Détail des règlements effectués :</b>", st["td"]))
            left_stack.append(Spacer(1, 1 * mm))
            left_stack.append(t_reg_tbl)

        if left_stack:
            pair = Table([[left_stack, t_tot]], colWidths=[96 * mm, 90 * mm])
            pair.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
            story.append(pair)
        else:
            story.append(t_tot)

        story.append(Spacer(1, 4 * mm))
        if str(getattr(doc_comm, "regime_tva", "") or "").upper() == "SUSPENSION":
            st_tva = bool(getattr(doc_comm, "suspend_tva", True))
            st_fod = bool(getattr(doc_comm, "suspend_fodec", True))
            taxes_lbl = "TVA et FODEC" if (st_tva and st_fod) else ("TVA" if st_tva else "FODEC")
            num_a = str(getattr(doc_comm, "num_autorisation_suspension", None) or "—")
            dt_a = str(getattr(doc_comm, "date_autorisation_suspension", None) or "—")
            dt_e = str(getattr(doc_comm, "date_expiration_suspension", None) or "")
            exp_txt = f" (valable jusqu'au {_esc(dt_e)})" if dt_e else ""
            story.append(Paragraph(
                f"<b>Exonération fiscale DGI :</b> Opération en suspension de <b>{taxes_lbl}</b> "
                f"suivant attestation n° <b>{_esc(num_a)}</b> du {_esc(dt_a)}{exp_txt}.",
                st["td"],
            ))
            story.append(Spacer(1, 2 * mm))
        arrete = montant_en_lettres_tnd(float(doc_comm.total_ttc or 0.0))
        story.append(Paragraph(f"<b>Arrêté le présent document à la somme de :</b> {_esc(arrete)}.", st["td"]))

        bq_s = str(tpl.get("banque") or "").strip()
        rib_s = str(tpl.get("rib") or "").strip()
        cond_s = str(tpl.get("conditions_paiement") or "").strip()
        if bq_s or rib_s:
            story.append(Spacer(1, 2 * mm))
            story.append(Paragraph(
                f"<b>Coordonnées bancaires :</b> {_esc(bq_s)}" + (f"  ·  RIB : <b>{_esc(rib_s)}</b>" if rib_s else ""),
                st["td"],
            ))
        if cond_s:
            story.append(Spacer(1, 1.5 * mm))
            story.append(Paragraph(f"<b>Conditions de paiement :</b> {_esc(cond_s)}", st["td"]))

    if tpl.get("afficher_signatures", True):
        story.append(Spacer(1, 5 * mm))
        sig = Table(
            [[
                Paragraph("<b>Cachet & Signature Société</b><br/><i>Date et signature</i>", st["small"]),
                Paragraph(f"<b>Bon pour accord / Réception {tiers_lbl}</b><br/><i>Nom, date et cachet</i>", st["small"]),
            ]],
            colWidths=[93 * mm, 93 * mm],
        )
        sig.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.45, BORDER),
            ("INNERGRID", (0, 0), (-1, -1), 0.45, BORDER),
            ("BACKGROUND", (0, 0), (-1, -1), WHITE),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 22),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        story.append(sig)

    pied_txt = str(tpl.get("pied_page") or "").strip()
    edit_txt = f"GestionDéclarations — Pack Gestion Commerciale · Édité le {datetime.now().strftime('%d/%m/%Y à %H:%M')}"

    wm_text = ""
    if tpl.get("afficher_filigrane", True):
        st_doc = str(getattr(doc_comm, "statut", "") or "").upper()
        if st_doc == "BROUILLON":
            wm_text = "BROUILLON"
        elif st_doc == "ANNULE":
            wm_text = "ANNULÉE"
        elif tdoc == "FACTURE" and float(getattr(doc_comm, "total_ttc", 0.0) or 0.0) > 0.005:
            if float(getattr(doc_comm, "montant_paye", 0.0) or 0.0) + 0.005 >= float(getattr(doc_comm, "total_ttc", 0.0) or 0.0):
                wm_text = "PAYÉE"

    def _draw_wm(canv: Any, _doc: Any) -> None:
        canv.saveState()
        # 1. Filigrane diagonal
        if wm_text:
            canv.setFont("Helvetica-Bold", 56)
            canv.setFillColorRGB(0.88, 0.88, 0.90)
            canv.translate(A4[0] / 2.0, A4[1] / 2.0)
            canv.rotate(38)
            canv.drawCentredString(0, 0, wm_text)
            canv.restoreState()
            canv.saveState()
        # 2. Pied de page fixe ancré en bas de la page A4
        canv.setStrokeColor(BORDER)
        canv.setLineWidth(0.5)
        canv.line(12 * mm, 16 * mm, A4[0] - 12 * mm, 16 * mm)
        canv.setFont("Helvetica", 7.2)
        canv.setFillColor(SLATE)
        if pied_txt:
            canv.drawCentredString(A4[0] / 2.0, 12.2 * mm, pied_txt[:130])
            canv.drawString(12 * mm, 8.5 * mm, edit_txt)
        else:
            canv.drawString(12 * mm, 11.5 * mm, edit_txt)
        canv.drawRightString(A4[0] - 12 * mm, 8.5 * mm if pied_txt else 11.5 * mm, f"Page {canv.getPageNumber()}")
        canv.restoreState()

    pdf.build(story, onFirstPage=_draw_wm, onLaterPages=_draw_wm)
    return output_path


def generer_apercu_modele_facture_pdf(
    output_path: str,
    societe: Any,
    template_cfg: dict[str, Any],
) -> str:
    """Génère une facture PDF d'exemple pour prévisualiser instantanément un modèle personnalisé."""
    from types import SimpleNamespace

    sample = SimpleNamespace(
        sens="VENTE",
        type_doc="FACTURE",
        numero="FV-2026-0042",
        date_doc=datetime.now().strftime("%Y-%m-%d"),
        date_echeance=datetime.now().strftime("%Y-%m-%d"),
        statut="VALIDE",
        regime_tva="LOCAL",
        tiers_nom="CLIENT DÉMONSTRATION SARL",
        tiers_mf="1234567/A/M/000",
        notes="Commande client BC-2026-0018",
        depot_id=None,
        adresse_livraison="Zone Industrielle Charguia 2, Tunis",
        chauffeur_nom="",
        camion_immatriculation="",
        date_livraison_souhaitee="",
        date_livraison_planifiee="",
        date_livraison_effective="",
        num_autorisation_suspension="",
        date_autorisation_suspension="",
        date_expiration_suspension="",
        suspend_tva=False,
        suspend_fodec=False,
        lignes=[
            SimpleNamespace(reference="ART-001", designation="Produit Industriel Standard", unite="U", quantite=5.0, prix_unitaire_ht=200.0, remise_pct=5.0, taux_tva=19.0, total_ht=950.0, total_fodec=0.0, total_tva=180.500),
            SimpleNamespace(reference="SRV-002", designation="Installation & Mise en service", unite="F", quantite=1.0, prix_unitaire_ht=300.0, remise_pct=0.0, taux_tva=7.0, total_ht=300.0, total_fodec=0.0, total_tva=21.000),
        ],
        total_ht=1250.0,
        total_fodec=0.0,
        total_tva=201.500,
        timbre=1.000,
        total_ttc=1452.500,
        montant_rs=0.0,
        net_a_payer=1452.500,
        montant_paye=0.0,
    )
    return generer_document_commercial_pdf(output_path, societe, sample, chiffre=True, template_override=template_cfg)


def generer_ordre_fabrication_pdf(
    output_path: str,
    societe: Any,
    of_obj: Any,
    article_pf: Any,
    lignes_mp_info: list[dict[str, Any]],
) -> str:
    """Génère la fiche atelier officielle d'un Ordre de Fabrication (OF) en PDF A4."""
    st = _styles()
    pdf = SimpleDocTemplate(output_path, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    story: list[Any] = [
        Paragraph(f"<b>{_esc(getattr(societe, 'raison_sociale', 'Société'))}</b>", st["sub"]),
        Paragraph(f"ORDRE DE FABRICATION — {_esc(of_obj.numero)}", st["title"]),
        Paragraph(
            f"Produit fini : <b>{_esc(getattr(article_pf, 'reference', ''))} — {_esc(getattr(article_pf, 'designation', ''))}</b>  ·  "
            f"Qté prévue : {float(of_obj.quantite_prevue or 0.0):g}  ·  Statut : {_esc(of_obj.statut)}",
            st["sub"],
        ),
        HRFlowable(width="100%", thickness=1.0, color=NAVY),
        Spacer(1, 4 * mm),
    ]
    rows: list[list[Any]] = [[
        Paragraph("Réf. MP", st["th"]),
        Paragraph("Matière Première / Composant", st["th"]),
        Paragraph("Qté théorique", st["th"]),
        Paragraph("Qté consommée", st["th"]),
        Paragraph("CUMP (DT)", st["th"]),
        Paragraph("Coût (DT)", st["th"]),
    ]]
    for m in lignes_mp_info:
        q_th = float(m.get("quantite_theorique", 0.0))
        q_co = float(m.get("quantite_consommee", 0.0))
        cu = float(m.get("cout_unitaire_cump", 0.0))
        rows.append([
            Paragraph(_esc(m.get("reference", "")), st["td"]),
            Paragraph(_esc(m.get("designation", "")), st["td"]),
            Paragraph(f"{q_th:g}", st["td_r"]),
            Paragraph(f"{q_co:g}" if q_co > 0 else "—", st["td_r"]),
            Paragraph(_fmt_dt(cu), st["td_r"]),
            Paragraph(_fmt_dt((q_co if q_co > 0 else q_th) * cu), st["td_r"]),
        ])
    t = Table(rows, colWidths=[24 * mm, 66 * mm, 24 * mm, 24 * mm, 22 * mm, 22 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    story.append(t)
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph(
        f"<b>Coût Matières :</b> {_fmt_dt(of_obj.cout_matieres)} DT  ·  "
        f"<b>Frais Atelier :</b> {_fmt_dt(of_obj.frais_atelier)} DT  ·  "
        f"<b>Coût Total :</b> {_fmt_dt(of_obj.cout_total)} DT  ·  "
        f"<b>Coût Unitaire de Revient :</b> {_fmt_dt(of_obj.cout_unitaire_revient)} DT",
        st["td"],
    ))
    pdf.build(story)
    return output_path


def generer_etat_stock_pdf(output_path: str, societe: Any, stock_rows: list[dict[str, Any]]) -> str:
    """Génère l'état des stocks valorisés au CUMP en PDF A4."""
    st = _styles()
    pdf = SimpleDocTemplate(output_path, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    tot_val = round(sum(float(r.get("valeur_stock", 0.0)) for r in stock_rows), 3)
    story: list[Any] = [
        Paragraph(f"<b>{_esc(getattr(societe, 'raison_sociale', 'Société'))}</b>", st["sub"]),
        Paragraph("ÉTAT DES STOCKS VALORISÉS (CUMP)", st["title"]),
        Paragraph(f"Arrêté au {datetime.now().strftime('%d/%m/%Y')}  ·  Valeur totale : {_fmt_dt(tot_val)} DT", st["sub"]),
        HRFlowable(width="100%", thickness=1.0, color=NAVY),
        Spacer(1, 4 * mm),
    ]
    rows: list[list[Any]] = [[
        Paragraph("Réf.", st["th"]),
        Paragraph("Désignation", st["th"]),
        Paragraph("Type", st["th"]),
        Paragraph("Physique", st["th"]),
        Paragraph("Réservé", st["th"]),
        Paragraph("Dispo.", st["th"]),
        Paragraph("CUMP", st["th"]),
        Paragraph("Valeur (DT)", st["th"]),
    ]]
    for r in stock_rows:
        rows.append([
            Paragraph(_esc(r.get("reference", "")), st["td"]),
            Paragraph(_esc(r.get("designation", "")), st["td"]),
            Paragraph(_esc(r.get("type_article", "")), st["td"]),
            Paragraph(f"{float(r.get('stock_physique', 0.0)):g}", st["td_r"]),
            Paragraph(f"{float(r.get('stock_reserve', 0.0)):g}", st["td_r"]),
            Paragraph(f"{float(r.get('stock_disponible', 0.0)):g}", st["td_r"]),
            Paragraph(_fmt_dt(r.get("cump", 0.0)), st["td_r"]),
            Paragraph(_fmt_dt(r.get("valeur_stock", 0.0)), st["td_r"]),
        ])
    rows.append([
        Paragraph("<b>TOTAL VALORISATION STOCK</b>", st["bold"]), "", "", "", "", "", "",
        Paragraph(f"<b>{_fmt_dt(tot_val)}</b>", st["td_r"]),
    ])
    t = Table(rows, colWidths=[20 * mm, 52 * mm, 18 * mm, 17 * mm, 17 * mm, 17 * mm, 19 * mm, 22 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
        ("BACKGROUND", (0, -1), (-1, -1), LIGHT_BG),
        ("SPAN", (0, -1), (6, -1)),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(t)
    pdf.build(story)
    return output_path


def exporter_commercial_excel(
    output_path: str,
    societe_nom: str,
    docs: list[Any],
    articles_stock: list[dict[str, Any]],
    ofs: list[Any],
) -> str:
    """Exporte le module Commercial, Stock & Production en Excel (.xlsx) sur 3 feuilles."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    hdr_fill = PatternFill(start_color="1B365D", end_color="1B365D", fill_type="solid")
    hdr_font = Font(bold=True, color="FFFFFF", size=10)
    num_fmt = "#,##0.000"

    def _hdr(ws, cols: list[str]):
        ws.append(cols)
        for i in range(1, len(cols) + 1):
            c = ws.cell(row=1, column=i)
            c.fill = hdr_fill
            c.font = hdr_font
            c.alignment = Alignment(horizontal="center", vertical="center")

    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "Documents Commerciaux"
    _hdr(ws1, ["Sens", "Type", "Numéro", "Date", "Tiers", "Statut", "Total HT", "Total TVA", "Total TTC", "Payé"])
    for d in docs:
        ws1.append([d.sens, d.type_doc, d.numero, d.date_doc, d.tiers_nom, d.statut, d.total_ht, d.total_tva, d.total_ttc, d.montant_paye])
        for ci in range(7, 11):
            ws1.cell(row=ws1.max_row, column=ci).number_format = num_fmt

    ws2 = wb.create_sheet("État des Stocks CUMP")
    _hdr(ws2, ["Référence", "Désignation", "Type", "Physique", "Réservé", "Disponible", "CUMP", "Valeur Stock"])
    for r in articles_stock:
        ws2.append([r["reference"], r["designation"], r["type_article"], r["stock_physique"], r["stock_reserve"], r["stock_disponible"], r["cump"], r["valeur_stock"]])
        for ci in (7, 8):
            ws2.cell(row=ws2.max_row, column=ci).number_format = num_fmt

    ws3 = wb.create_sheet("Ordres de Fabrication")
    _hdr(ws3, ["Numéro OF", "Date Lancement", "Statut", "Qté Prévue", "Qté Produite", "Coût MP", "Coût Total", "Coût Revient Unit."])
    for o in ofs:
        ws3.append([o.numero, o.date_lancement, o.statut, o.quantite_prevue, o.quantite_produite, o.cout_matieres, o.cout_total, o.cout_unitaire_revient])
        for ci in range(6, 9):
            ws3.cell(row=ws3.max_row, column=ci).number_format = num_fmt

    for ws in (ws1, ws2, ws3):
        for idx_c, col in enumerate(ws.columns, 1):
            w = max((len(str(cell.value or "")) for cell in col), default=10)
            ws.column_dimensions[get_column_letter(idx_c)].width = min(42, max(12, w + 3))

    wb.save(output_path)
    return output_path


def generer_fiche_stock_article_pdf(
    session: Any,
    societe_id: int,
    article_id: int,
    output_path: str,
    depot_id: int | None = None,
    type_mvt: str | None = None,
    date_debut: str | None = None,
    date_fin: str | None = None,
) -> str:
    """Génère la Fiche de Stock (Kardex) PDF A4 d'un article avec historique des mouvements et couches ouvertes."""
    from models import Societe
    from stock_production_engine import get_historique_mouvements_article

    soc: Any = session.query(Societe).filter_by(id=societe_id).first()
    data = get_historique_mouvements_article(
        session, societe_id, article_id,
        depot_id=depot_id, type_mvt=type_mvt, date_debut=date_debut, date_fin=date_fin,
    )
    art = data["article"]
    mvts = data["mouvements"]
    tot = data["totaux"]
    couches = data["couches_ouvertes"]

    doc = SimpleDocTemplate(
        output_path, pagesize=A4,
        leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
    )
    styles = getSampleStyleSheet()
    st_title = ParagraphStyle("FS_T", parent=styles["Heading1"], fontSize=14, textColor=NAVY, spaceAfter=2)
    st_sub = ParagraphStyle("FS_S", parent=styles["Normal"], fontSize=9, textColor=SLATE, spaceAfter=6)
    st_cell = ParagraphStyle("FS_C", parent=styles["Normal"], fontSize=7.5, leading=9.5)
    st_cell_r = ParagraphStyle("FS_CR", parent=st_cell, alignment=TA_RIGHT)
    st_hdr = ParagraphStyle("FS_H", parent=st_cell, textColor=WHITE, fontName="Helvetica-Bold")
    st_sec = ParagraphStyle("FS_SEC", parent=styles["Heading3"], fontSize=10, textColor=NAVY, spaceBefore=8, spaceAfter=4)

    story: list[Any] = [
        Paragraph(f"FICHE DE STOCK (KARDEX) — {_esc(art['reference'])}", st_title),
        Paragraph(
            f"<b>{_esc(art['designation'])}</b> · Unité : {_esc(art['unite'])} · "
            f"Valorisation : <b>{_esc(art['methode_valorisation'])}</b> · "
            f"Société : {_esc(soc.raison_sociale if soc else '')} · Édité le {datetime.now().strftime('%d/%m/%Y %H:%M')}",
            st_sub,
        ),
        HRFlowable(width="100%", thickness=1, color=NAVY, spaceAfter=6),
    ]

    # Synthèse KPI
    kpi_rows = [[
        Paragraph(f"<b>Stock Réel</b><br/>{art['stock_reel']:g} {_esc(art['unite'])}", st_cell),
        Paragraph(f"<b>Réservé</b><br/>{art['stock_reserve']:g}", st_cell),
        Paragraph(f"<b>Attendu (BC/OF)</b><br/>{art['stock_en_commande']:g}", st_cell),
        Paragraph(f"<b>Stock Virtuel</b><br/>{art['stock_virtuel']:g}", st_cell),
        Paragraph(f"<b>CUMP</b><br/>{_fmt_dt(art['cump'])} DT", st_cell_r),
        Paragraph(f"<b>Valeur Réelle</b><br/><b>{_fmt_dt(art['valeur_stock'])} DT</b>", st_cell_r),
    ]]
    t_kpi = Table(kpi_rows, colWidths=[30 * mm, 24 * mm, 30 * mm, 28 * mm, 34 * mm, 40 * mm])
    t_kpi.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BG),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_kpi)
    story.append(Spacer(1, 5 * mm))

    story.append(Paragraph(f"Historique des mouvements ({tot['nb_mouvements']} ligne(s))", st_sec))
    rows: list[list[Any]] = [[
        Paragraph("Date", st_hdr),
        Paragraph("Dépôt", st_hdr),
        Paragraph("Type", st_hdr),
        Paragraph("Référence / Motif", st_hdr),
        Paragraph("Entrée", st_hdr),
        Paragraph("Sortie", st_hdr),
        Paragraph("Coût Unit.", st_hdr),
        Paragraph("Valeur", st_hdr),
        Paragraph("Stock ap.", st_hdr),
    ]]
    for m in mvts:
        rows.append([
            Paragraph(_esc(m["date_mvt"]), st_cell),
            Paragraph(_esc(m["depot_nom"]), st_cell),
            Paragraph(_esc(m["type_mvt"]), st_cell),
            Paragraph(_esc(m["reference_motif"]), st_cell),
            Paragraph(f"+{m['quantite_entree']:g}" if m["quantite_entree"] > 0 else "", st_cell_r),
            Paragraph(f"-{m['quantite_sortie']:g}" if m["quantite_sortie"] > 0 else "", st_cell_r),
            Paragraph(_fmt_dt(m["cout_unitaire"]), st_cell_r),
            Paragraph(_fmt_dt(m["valeur_totale"]), st_cell_r),
            Paragraph(f"{m['stock_apres']:g}", st_cell_r),
        ])
    rows.append([
        Paragraph("<b>TOTAUX</b>", st_cell), Paragraph("", st_cell), Paragraph("", st_cell), Paragraph("", st_cell),
        Paragraph(f"<b>+{tot['total_entrees']:g}</b>", st_cell_r),
        Paragraph(f"<b>-{tot['total_sorties']:g}</b>", st_cell_r),
        Paragraph("", st_cell_r),
        Paragraph(f"<b>{_fmt_dt(tot['valeur_entrees'])} / {_fmt_dt(tot['valeur_sorties'])}</b>", st_cell_r),
        Paragraph(f"<b>{art['stock_reel']:g}</b>", st_cell_r),
    ])

    t = Table(rows, colWidths=[18 * mm, 24 * mm, 24 * mm, 42 * mm, 14 * mm, 14 * mm, 18 * mm, 18 * mm, 14 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, LIGHT_BG]),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#E2E8F0")),
        ("GRID", (0, 0), (-1, -1), 0.3, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(t)

    if couches:
        story.append(Spacer(1, 5 * mm))
        story.append(Paragraph(f"Couches de stock ouvertes ({art['methode_valorisation']} — {len(couches)} lot(s))", st_sec))
        c_rows: list[list[Any]] = [[
            Paragraph("Date Entrée", st_hdr),
            Paragraph("Dépôt", st_hdr),
            Paragraph("Lot", st_hdr),
            Paragraph("Qté Initiale", st_hdr),
            Paragraph("Qté Restante", st_hdr),
            Paragraph("Coût Unit. (DT)", st_hdr),
            Paragraph("Valeur Restante (DT)", st_hdr),
        ]]
        for c in couches:
            c_rows.append([
                Paragraph(_esc(c["date_entree"]), st_cell),
                Paragraph(_esc(c["depot_nom"]), st_cell),
                Paragraph(_esc(c["numero_lot"] or "—"), st_cell),
                Paragraph(f"{c['quantite_initiale']:g}", st_cell_r),
                Paragraph(f"<b>{c['quantite_restante']:g}</b>", st_cell_r),
                Paragraph(_fmt_dt(c["cout_unitaire"]), st_cell_r),
                Paragraph(_fmt_dt(c["valeur_restante"]), st_cell_r),
            ])
        tc = Table(c_rows, colWidths=[22 * mm, 38 * mm, 24 * mm, 24 * mm, 24 * mm, 26 * mm, 28 * mm], repeatRows=1)
        tc.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, LIGHT_BG]),
            ("GRID", (0, 0), (-1, -1), 0.3, BORDER),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        story.append(tc)

    doc.build(story)
    return output_path


def generer_bon_transfert_pdf(
    session: Any,
    societe_id: int,
    bon_id: int,
    output_path: str,
    valorise: bool = True,
) -> str:
    """Génère le document PDF A4 officiel « BON DE TRANSFERT INTER-MAGASINS » avec signatures."""
    from models import BonTransfert, DepotStock, Societe

    soc: Any = session.query(Societe).filter_by(id=societe_id).first()
    bon: Any = session.query(BonTransfert).filter_by(id=bon_id, societe_id=societe_id).first()
    if bon is None:
        raise ValueError("Bon de transfert introuvable.")
    dep_src: Any = session.query(DepotStock).filter_by(id=bon.depot_source_id).first()
    dep_dst: Any = session.query(DepotStock).filter_by(id=bon.depot_dest_id).first()

    doc = SimpleDocTemplate(
        output_path, pagesize=A4,
        leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
    )
    styles = getSampleStyleSheet()
    st_title = ParagraphStyle("BT_T", parent=styles["Heading1"], fontSize=14, textColor=NAVY, spaceAfter=2)
    st_sub = ParagraphStyle("BT_S", parent=styles["Normal"], fontSize=9, textColor=SLATE, spaceAfter=6)
    st_cell = ParagraphStyle("BT_C", parent=styles["Normal"], fontSize=8.5, leading=10.5)
    st_cell_r = ParagraphStyle("BT_CR", parent=st_cell, alignment=TA_RIGHT)
    st_hdr = ParagraphStyle("BT_H", parent=st_cell, textColor=WHITE, fontName="Helvetica-Bold")

    story: list[Any] = [
        Paragraph(f"BON DE TRANSFERT INTER-MAGASINS N° {_esc(bon.numero)}", st_title),
        Paragraph(
            f"Société : <b>{_esc(soc.raison_sociale if soc else '')}</b> · "
            f"Date : <b>{_esc(bon.date_transfert)}</b> · Statut : <b>{_esc(bon.statut)}</b>",
            st_sub,
        ),
        HRFlowable(width="100%", thickness=1, color=NAVY, spaceAfter=6),
    ]

    info_rows = [
        [
            Paragraph(f"<b>MAGASIN EXPÉDITEUR (SOURCE)</b><br/>{_esc(f'{dep_src.code} — {dep_src.nom}' if dep_src else f'#{bon.depot_source_id}')}<br/>Expéditeur : {_esc(bon.expediteur or '—')}<br/>Date expédition : {_esc(bon.date_expedition or '—')}", st_cell),
            Paragraph(f"<b>MAGASIN DESTINATAIRE</b><br/>{_esc(f'{dep_dst.code} — {dep_dst.nom}' if dep_dst else f'#{bon.depot_dest_id}')}<br/>Réceptionnaire : {_esc(bon.receptionnaire or '—')}<br/>Date réception : {_esc(bon.date_reception or '—')}", st_cell),
        ],
        [
            Paragraph(f"<b>Transporteur :</b> {_esc(bon.transporteur or '—')}  ·  <b>Véhicule :</b> {_esc(bon.immatriculation or '—')}", st_cell),
            Paragraph(f"<b>Motif :</b> {_esc(bon.motif or 'Réapprovisionnement interne')}", st_cell),
        ],
    ]
    t_info = Table(info_rows, colWidths=[91 * mm, 91 * mm])
    t_info.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), LIGHT_BG),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t_info)
    story.append(Spacer(1, 6 * mm))

    if valorise:
        rows: list[list[Any]] = [[
            Paragraph("Réf.", st_hdr),
            Paragraph("Désignation", st_hdr),
            Paragraph("Unité", st_hdr),
            Paragraph("Lot", st_hdr),
            Paragraph("Qté Dem.", st_hdr),
            Paragraph("Qté Exp.", st_hdr),
            Paragraph("Qté Reçue", st_hdr),
            Paragraph("Coût Unit.", st_hdr),
            Paragraph("Valeur (DT)", st_hdr),
        ]]
        col_w = [20 * mm, 50 * mm, 12 * mm, 16 * mm, 16 * mm, 16 * mm, 16 * mm, 18 * mm, 18 * mm]
    else:
        rows = [[
            Paragraph("Réf.", st_hdr),
            Paragraph("Désignation", st_hdr),
            Paragraph("Unité", st_hdr),
            Paragraph("Lot", st_hdr),
            Paragraph("Qté Demandée", st_hdr),
            Paragraph("Qté Expédiée", st_hdr),
            Paragraph("Qté Reçue", st_hdr),
        ]]
        col_w = [24 * mm, 74 * mm, 14 * mm, 20 * mm, 16 * mm, 17 * mm, 17 * mm]

    for lg in (bon.lignes or []):
        base_r = [
            Paragraph(_esc(lg.reference or ""), st_cell),
            Paragraph(_esc(lg.designation or ""), st_cell),
            Paragraph(_esc(lg.unite or "PCE"), st_cell),
            Paragraph(_esc(lg.numero_lot or "—"), st_cell),
            Paragraph(f"{float(lg.quantite_demandee or 0):g}", st_cell_r),
            Paragraph(f"{float(lg.quantite_expediee or 0):g}", st_cell_r),
            Paragraph(f"{float(lg.quantite_recue or 0):g}", st_cell_r),
        ]
        if valorise:
            base_r.extend([
                Paragraph(_fmt_dt(lg.cout_unitaire), st_cell_r),
                Paragraph(_fmt_dt(lg.valeur_totale), st_cell_r),
            ])
        rows.append(base_r)

    if valorise:
        rows.append([
            Paragraph("<b>TOTAL VALORISÉ</b>", st_cell),
            Paragraph("", st_cell), Paragraph("", st_cell), Paragraph("", st_cell),
            Paragraph("", st_cell), Paragraph("", st_cell), Paragraph("", st_cell), Paragraph("", st_cell),
            Paragraph(f"<b>{_fmt_dt(bon.valeur_totale)} DT</b>", st_cell_r),
        ])

    t = Table(rows, colWidths=col_w, repeatRows=1)
    t_style = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, LIGHT_BG]),
        ("GRID", (0, 0), (-1, -1), 0.3, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    if valorise:
        t_style.append(("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#E2E8F0")))
    t.setStyle(TableStyle(t_style))
    story.append(t)

    if bon.notes:
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(f"<b>Notes :</b> {_esc(bon.notes)}", st_cell))

    story.append(Spacer(1, 10 * mm))
    sig_rows = [[
        Paragraph("<b>Magasinier Expéditeur</b><br/><i>Date, visa et cachet</i><br/><br/><br/>", st_cell),
        Paragraph("<b>Transporteur / Chauffeur</b><br/><i>Nom, CIN et signature</i><br/><br/><br/>", st_cell),
        Paragraph("<b>Magasinier Réceptionnaire</b><br/><i>Bon pour réception conforme</i><br/><br/><br/>", st_cell),
    ]]
    t_sig = Table(sig_rows, colWidths=[60 * mm, 62 * mm, 60 * mm])
    t_sig.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 16),
    ]))
    story.append(t_sig)

    doc.build(story)
    return output_path


def generer_bordereau_remise_banque_pdf(
    session: Any,
    societe_id: int,
    remise_id: int,
    output_path: str,
) -> str:
    """Génère le Bordereau officiel A4 de Remise en Banque (Chèques / Traites à l'encaissement ou à l'escompte)."""
    from models import RemiseBanque, Societe

    soc: Any = session.query(Societe).filter_by(id=societe_id).first()
    rem: Any = session.query(RemiseBanque).filter_by(id=remise_id, societe_id=societe_id).first()
    if rem is None:
        raise ValueError("Bordereau de remise en banque introuvable.")

    titres_map = {
        "ENCAISSEMENT_CHEQUES": "BORDEREAU DE REMISE DE CHÈQUES À L'ENCAISSEMENT",
        "ENCAISSEMENT_TRAITES": "BORDEREAU DE REMISE DE TRAITES À L'ENCAISSEMENT",
        "ESCOMPTE_TRAITES": "BORDEREAU DE REMISE DE TRAITES À L'ESCOMPTE",
    }
    titre = titres_map.get(str(rem.type_remise), "BORDEREAU DE REMISE EN BANQUE")

    doc = SimpleDocTemplate(
        output_path, pagesize=A4,
        leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
    )
    styles = getSampleStyleSheet()
    st_t = ParagraphStyle("RB_T", parent=styles["Heading1"], fontSize=13.5, textColor=NAVY, spaceAfter=2)
    st_s = ParagraphStyle("RB_S", parent=styles["Normal"], fontSize=9, textColor=SLATE, spaceAfter=6)
    st_c = ParagraphStyle("RB_C", parent=styles["Normal"], fontSize=8.5, leading=10.5)
    st_cr = ParagraphStyle("RB_CR", parent=st_c, alignment=TA_RIGHT)
    st_h = ParagraphStyle("RB_H", parent=st_c, textColor=WHITE, fontName="Helvetica-Bold")

    story: list[Any] = [
        Paragraph(f"{titre} — N° {_esc(rem.numero)}", st_t),
        Paragraph(
            f"Société : <b>{_esc(soc.raison_sociale if soc else '')}</b> (MF : {_esc(getattr(soc, 'identifiant_fiscal', '') if soc else '')}) · "
            f"Date remise : <b>{_esc(rem.date_remise)}</b> · Statut : <b>{_esc(rem.statut)}</b>",
            st_s,
        ),
        HRFlowable(width="100%", thickness=1, color=NAVY, spaceAfter=6),
    ]

    info = [[
        Paragraph(f"<b>Banque de remise :</b> {_esc(rem.banque_nom)}<br/><b>RIB / Compte :</b> {_esc(rem.rib_compte or '—')}", st_c),
        Paragraph(f"<b>Date de valeur :</b> {_esc(rem.date_valeur or 'En attente')}<br/><b>Nombre d'effets :</b> {len(rem.lignes or [])}", st_c),
    ]]
    t_info = Table(info, colWidths=[110 * mm, 72 * mm])
    t_info.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BG),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t_info)
    story.append(Spacer(1, 5 * mm))

    rows: list[list[Any]] = [[
        Paragraph("#", st_h),
        Paragraph("Type", st_h),
        Paragraph("N° Chèque / Traite", st_h),
        Paragraph("Tireur / Client", st_h),
        Paragraph("Banque tirée", st_h),
        Paragraph("Échéance", st_h),
        Paragraph("Montant (DT)", st_h),
        Paragraph("Statut", st_h),
    ]]
    for lg in (rem.lignes or []):
        rows.append([
            Paragraph(str(lg.ordre), st_cr),
            Paragraph(_esc(lg.type_effet), st_c),
            Paragraph(_esc(lg.numero_effet), st_c),
            Paragraph(_esc(lg.tireur_nom or "—"), st_c),
            Paragraph(_esc(lg.banque_tiree or "—"), st_c),
            Paragraph(_esc(lg.date_echeance or "—"), st_c),
            Paragraph(_fmt_dt(lg.montant), st_cr),
            Paragraph(_esc(lg.statut_ligne), st_c),
        ])

    t = Table(rows, colWidths=[9 * mm, 16 * mm, 28 * mm, 42 * mm, 28 * mm, 20 * mm, 22 * mm, 17 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, LIGHT_BG]),
        ("GRID", (0, 0), (-1, -1), 0.3, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    story.append(t)
    story.append(Spacer(1, 5 * mm))

    tot_rows: list[list[Any]] = [
        [Paragraph("Montant Brut Remis", st_c), Paragraph(f"{_fmt_dt(rem.montant_brut)} DT", st_cr)],
    ]
    if float(rem.frais_bancaires or 0.0) > 0:
        tot_rows.append([Paragraph("Commissions bancaires", st_c), Paragraph(f"-{_fmt_dt(rem.frais_bancaires)} DT", st_cr)])
    if float(rem.agios_escompte or 0.0) > 0:
        tot_rows.append([Paragraph("Agios d'escompte", st_c), Paragraph(f"-{_fmt_dt(rem.agios_escompte)} DT", st_cr)])
    if float(rem.tva_frais or 0.0) > 0:
        tot_rows.append([Paragraph("TVA sur frais", st_c), Paragraph(f"-{_fmt_dt(rem.tva_frais)} DT", st_cr)])
    tot_rows.append([Paragraph("<b>MONTANT NET CRÉDITÉ</b>", st_c), Paragraph(f"<b>{_fmt_dt(rem.montant_net)} DT</b>", st_cr)])

    t_tot = Table(tot_rows, colWidths=[56 * mm, 34 * mm], hAlign="RIGHT")
    t_tot.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.35, BORDER),
        ("BACKGROUND", (0, -1), (-1, -1), LIGHT_BG),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    story.append(t_tot)
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        f"<b>Arrêté le présent bordereau à la somme brute de :</b> {_esc(montant_en_lettres_tnd(float(rem.montant_brut or 0.0)))}.",
        st_c,
    ))
    story.append(Spacer(1, 10 * mm))
    t_sig = Table(
        [[
            Paragraph("<b>Cachet & Signature du Remettant</b><br/><br/><br/>", st_c),
            Paragraph("<b>Accusé de Réception Banque</b><br/><i>Date, visa et cachet du guichet</i><br/><br/><br/>", st_c),
        ]],
        colWidths=[91 * mm, 91 * mm],
    )
    t_sig.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 16),
    ]))
    story.append(t_sig)
    doc.build(story)
    return output_path


def generer_releve_commissions_pdf(
    session: Any,
    societe_id: int,
    date_debut: str,
    date_fin: str,
    output_path: str,
    commercial_id: int | None = None,
) -> str:
    """Génère le Relevé officiel A4 des Commissions Commerciaux sur la période."""
    from commissions_engine import calculer_commissions_periode
    from models import Societe

    soc: Any = session.query(Societe).filter_by(id=societe_id).first()
    data = calculer_commissions_periode(session, societe_id, date_debut, date_fin, commercial_id=commercial_id)

    doc = SimpleDocTemplate(
        output_path, pagesize=A4,
        leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
    )
    styles = getSampleStyleSheet()
    st_t = ParagraphStyle("RC_T", parent=styles["Heading1"], fontSize=14, textColor=NAVY, spaceAfter=2)
    st_s = ParagraphStyle("RC_S", parent=styles["Normal"], fontSize=9, textColor=SLATE, spaceAfter=6)
    st_c = ParagraphStyle("RC_C", parent=styles["Normal"], fontSize=8.5, leading=10.5)
    st_cr = ParagraphStyle("RC_CR", parent=st_c, alignment=TA_RIGHT)
    st_h = ParagraphStyle("RC_H", parent=st_c, textColor=WHITE, fontName="Helvetica-Bold")

    story: list[Any] = [
        Paragraph("RELEVÉ DE COMMISSIONS COMMERCIAUX", st_t),
        Paragraph(
            f"Société : <b>{_esc(soc.raison_sociale if soc else '')}</b> · "
            f"Période : <b>{_esc(date_debut)} → {_esc(date_fin)}</b> · Édité le {datetime.now().strftime('%d/%m/%Y %H:%M')}",
            st_s,
        ),
        HRFlowable(width="100%", thickness=1, color=NAVY, spaceAfter=6),
    ]

    rows: list[list[Any]] = [[
        Paragraph("Code", st_h),
        Paragraph("Commercial", st_h),
        Paragraph("Base / Décl.", st_h),
        Paragraph("Docs", st_h),
        Paragraph("CA HT (DT)", st_h),
        Paragraph("Marge HT", st_h),
        Paragraph("Atteinte Obj.", st_h),
        Paragraph("Commission (DT)", st_h),
    ]]
    for c in data["commerciaux"]:
        rows.append([
            Paragraph(_esc(c["code"]), st_c),
            Paragraph(f"<b>{_esc(c['nom'])}</b>", st_c),
            Paragraph(f"{_esc(c['base_calcul'])}<br/>{_esc(c['declenchement'])}", st_c),
            Paragraph(str(c["nb_docs"]), st_cr),
            Paragraph(_fmt_dt(c["ca_ht"]), st_cr),
            Paragraph(_fmt_dt(c["marge_ht"]), st_cr),
            Paragraph(f"{c['atteinte_pct']:.1f} %" if c["objectif_ht"] > 0 else "—", st_cr),
            Paragraph(f"<b>{_fmt_dt(c['commission_totale'])}</b>", st_cr),
        ])
    rows.append([
        Paragraph("<b>TOTAL</b>", st_c), Paragraph("", st_c), Paragraph("", st_c), Paragraph("", st_c),
        Paragraph(f"<b>{_fmt_dt(data['total_ca_ht'])}</b>", st_cr), Paragraph("", st_cr), Paragraph("", st_cr),
        Paragraph(f"<b>{_fmt_dt(data['total_commissions'])} DT</b>", st_cr),
    ])

    t = Table(rows, colWidths=[18 * mm, 36 * mm, 28 * mm, 12 * mm, 24 * mm, 22 * mm, 18 * mm, 24 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [WHITE, LIGHT_BG]),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#E2E8F0")),
        ("GRID", (0, 0), (-1, -1), 0.3, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    story.append(t)
    doc.build(story)
    return output_path


def generer_demande_modif_bc_pdf(
    session: Any,
    societe_id: int,
    demande_id: int,
    output_path: str,
) -> str:
    """Génère le document PDF A4 officiel de Demande d'Autorisation de Modification de BC (Commercial -> Responsable Production)."""
    import json
    from models import DemandeModificationBC, DocumentCommercial, OrdreFabrication, Societe

    soc: Any = session.query(Societe).filter_by(id=societe_id).first()
    dem: Any = session.query(DemandeModificationBC).filter_by(id=demande_id, societe_id=societe_id).first()
    if dem is None:
        raise ValueError("Demande d'autorisation introuvable.")
    bc: Any = session.get(DocumentCommercial, int(dem.bc_document_id))
    of_ids: list[int] = []
    if dem.of_ids_json:
        try:
            of_ids = [int(x) for x in json.loads(dem.of_ids_json)]
        except Exception:
            of_ids = []
    ofs: list[Any] = (
        session.query(OrdreFabrication).filter(OrdreFabrication.id.in_(of_ids)).all()
        if of_ids else []
    )

    doc = SimpleDocTemplate(
        output_path, pagesize=A4,
        leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
    )
    styles = getSampleStyleSheet()
    st_t = ParagraphStyle("DM_T", parent=styles["Heading1"], fontSize=13.5, textColor=NAVY, spaceAfter=2)
    st_s = ParagraphStyle("DM_S", parent=styles["Normal"], fontSize=9, textColor=SLATE, spaceAfter=6)
    st_c = ParagraphStyle("DM_C", parent=styles["Normal"], fontSize=9, leading=12)
    st_h = ParagraphStyle("DM_H", parent=st_c, textColor=WHITE, fontName="Helvetica-Bold")

    story: list[Any] = [
        Paragraph(f"DEMANDE D'AUTORISATION DE MODIFICATION BC — N° DM-{dem.id:05d}", st_t),
        Paragraph(
            f"Société : <b>{_esc(soc.raison_sociale if soc else '')}</b> · "
            f"Date demande : <b>{_esc(str(dem.date_demande)[:16])}</b> · Statut : <b>{_esc(dem.statut)}</b>",
            st_s,
        ),
        HRFlowable(width="100%", thickness=1, color=NAVY, spaceAfter=6),
    ]

    of_txt = ", ".join(f"{o.numero} ({o.statut})" for o in ofs) or "—"
    rows = [
        [Paragraph("<b>Bon de Commande concerné</b>", st_c), Paragraph(f"<b>{_esc(bc.numero if bc else f'#{dem.bc_document_id}')}</b> · Client : {_esc(bc.tiers_nom if bc else '—')}", st_c)],
        [Paragraph("<b>Ordres de Fabrication impactés</b>", st_c), Paragraph(_esc(of_txt), st_c)],
        [Paragraph("<b>Demandeur (Commercial)</b>", st_c), Paragraph(_esc(dem.demandeur_nom), st_c)],
        [Paragraph("<b>Motif de la modification</b>", st_c), Paragraph(_esc(dem.motif_modification), st_c)],
        [Paragraph("<b>Détail des modifications</b>", st_c), Paragraph(_esc(dem.detail_modification or "—"), st_c)],
        [Paragraph("<b>Décision Responsable Production</b>", st_c), Paragraph(
            f"<b>{_esc(dem.statut)}</b>"
            + (f" par {_esc(dem.valide_par_production)} le {_esc(str(dem.date_decision or '')[:16])}" if dem.valide_par_production else " (En attente de visa)"),
            st_c,
        )],
        [Paragraph("<b>Commentaire Production</b>", st_c), Paragraph(_esc(dem.commentaire_production or "—"), st_c)],
    ]
    t = Table(rows, colWidths=[60 * mm, 122 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), LIGHT_BG),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t)
    story.append(Spacer(1, 12 * mm))

    t_sig = Table(
        [[
            Paragraph("<b>Visa Commercial Demandeur</b><br/><i>Date et signature</i><br/><br/><br/>", st_c),
            Paragraph("<b>Accord Responsable Production</b><br/><i>Bon pour modification / Refus motivé</i><br/><br/><br/>", st_c),
        ]],
        colWidths=[91 * mm, 91 * mm],
    )
    t_sig.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 18),
    ]))
    story.append(t_sig)
    doc.build(story)
    return output_path


def generer_derogation_production_pdf(
    session: Any,
    societe_id: int,
    derogation_id: int,
    output_path: str,
) -> str:
    """Génère le Bon officiel A4 de Dérogation Lancement Production (Double Visa Commercial + Direction Financière)."""
    from models import DemandeDerogationProduction, DocumentCommercial, Societe

    soc: Any = session.query(Societe).filter_by(id=societe_id).first()
    derog: Any = session.query(DemandeDerogationProduction).filter_by(id=derogation_id, societe_id=societe_id).first()
    if derog is None:
        raise ValueError("Demande de dérogation introuvable.")
    bc: Any = session.get(DocumentCommercial, int(derog.bc_document_id))

    doc = SimpleDocTemplate(
        output_path, pagesize=A4,
        leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
    )
    styles = getSampleStyleSheet()
    st_t = ParagraphStyle("DP_T", parent=styles["Heading1"], fontSize=14, textColor=NAVY, spaceAfter=2)
    st_s = ParagraphStyle("DP_S", parent=styles["Normal"], fontSize=9, textColor=SLATE, spaceAfter=6)
    st_c = ParagraphStyle("DP_C", parent=styles["Normal"], fontSize=9, leading=12)

    t_derog = str(getattr(derog, "type_derogation", "LANCEMENT_PRODUCTION") or "LANCEMENT_PRODUCTION").upper()
    titre_pdf = (
        "DÉROGATION DE LIVRAISON AVANT PAIEMENT INTÉGRAL"
        if t_derog == "LIVRAISON_AVANT_PAIEMENT"
        else "DÉROGATION DE LANCEMENT PRODUCTION (ACOMPTE INSUFFISANT)"
    )
    lbl_doc = "Bon de Livraison / Commande" if t_derog == "LIVRAISON_AVANT_PAIEMENT" else "Bon de Commande Client"
    story: list[Any] = [
        Paragraph(titre_pdf, st_t),
        Paragraph(
            f"Société : <b>{_esc(soc.raison_sociale if soc else '')}</b> · "
            f"Dérogation <b>DEROG-{int(derog.id):04d}</b> · Statut global : <b>{_esc(derog.statut_global)}</b>",
            st_s,
        ),
        HRFlowable(width="100%", thickness=1, color=NAVY, spaceAfter=8),
    ]

    rows = [
        [Paragraph(f"<b>{lbl_doc}</b>", st_c), Paragraph(_esc(f"{bc.type_doc} {bc.numero} du {bc.date_doc} — {bc.tiers_nom}" if bc else f"Doc #{derog.bc_document_id}"), st_c)],
        [Paragraph("<b>Montant TTC / Payé</b>", st_c), Paragraph(f"{_fmt_dt(derog.montant_paye)} DT payé sur {_fmt_dt(derog.montant_ttc)} DT TTC (<b>{float(derog.pct_paye or 0.0):.1f} %</b> vs <b>{float(derog.pct_requis or 0.0):.1f} %</b> requis)", st_c)],
        [Paragraph("<b>Demandeur / Date</b>", st_c), Paragraph(f"{_esc(derog.demandeur_nom)} — {_esc(str(derog.date_demande or '')[:16])}", st_c)],
        [Paragraph("<b>Motif de la dérogation</b>", st_c), Paragraph(_esc(derog.motif), st_c)],
        [Paragraph("<b>1. Visa Commercial</b>", st_c), Paragraph(
            f"<b>{_esc(derog.accord_commercial_statut)}</b>"
            + (f" par {_esc(derog.accord_commercial_par)} le {_esc(str(derog.accord_commercial_date or '')[:16])}" if derog.accord_commercial_par else " (En attente)")
            + (f"<br/><i>{_esc(derog.accord_commercial_note)}</i>" if derog.accord_commercial_note else ""),
            st_c,
        )],
        [Paragraph("<b>2. Visa Direction Financière</b>", st_c), Paragraph(
            f"<b>{_esc(derog.accord_financier_statut)}</b>"
            + (f" par {_esc(derog.accord_financier_par)} le {_esc(str(derog.accord_financier_date or '')[:16])}" if derog.accord_financier_par else " (En attente)")
            + (f"<br/><i>{_esc(derog.accord_financier_note)}</i>" if derog.accord_financier_note else ""),
            st_c,
        )],
    ]
    t = Table(rows, colWidths=[58 * mm, 124 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), LIGHT_BG),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t)
    story.append(Spacer(1, 10 * mm))

    t_sig = Table(
        [[
            Paragraph("<b>Visa Direction Commerciale</b><br/><i>Date et signature</i><br/><br/><br/>", st_c),
            Paragraph("<b>Visa Direction Financière</b><br/><i>Date et signature</i><br/><br/><br/>", st_c),
        ]],
        colWidths=[91 * mm, 91 * mm],
    )
    t_sig.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 18),
    ]))
    story.append(t_sig)
    doc.build(story)
    return output_path


def generer_statistiques_commerciales_pdf(
    session: Any,
    societe_id: int,
    exercice: int,
    output_path: str,
) -> str:
    """Génère le rapport PDF A4 Statistiques Commerciales & Palmarès (Top Clients, Top Articles, Familles, Magasins)."""
    from commercial_avance_engine import calculer_statistiques_commerciales
    from models import Societe

    soc: Any = session.query(Societe).filter_by(id=societe_id).first()
    data = calculer_statistiques_commerciales(session, societe_id, exercice)
    syn = data["synthese"]
    st = _styles()

    doc = SimpleDocTemplate(
        output_path, pagesize=A4,
        leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
    )
    ev_txt = f"{syn['evolution_pct']:+.1f} %" if syn["evolution_pct"] is not None else "N/A"
    story: list[Any] = [
        Paragraph(f"<b>{_esc(soc.raison_sociale if soc else 'Société')}</b>", st["h2"]),
        Paragraph(f"STATISTIQUES COMMERCIALES & PALMARÈS — EXERCICE {exercice}", st["title"]),
        Paragraph(
            f"CA HT : <b>{_fmt_dt(syn['ca_ht'])} DT</b>  ·  Marge HT : <b>{_fmt_dt(syn['marge_ht'])} DT ({syn['taux_marge_pct']:.1f} %)</b>  ·  "
            f"Factures : <b>{syn['nb_factures']}</b>  ·  Évolution N vs N-1 : <b>{ev_txt}</b>",
            st["sub"],
        ),
        HRFlowable(width="100%", thickness=1.0, color=NAVY),
        Spacer(1, 4 * mm),
    ]

    # Top Clients
    story.append(Paragraph("🏆 Top Clients (CA HT)", st["h2"]))
    r_cli: list[list[Any]] = [[
        Paragraph("#", st["th"]), Paragraph("Client", st["th"]), Paragraph("Docs", st["th"]),
        Paragraph("CA HT (DT)", st["th"]), Paragraph("CA TTC (DT)", st["th"]), Paragraph("Part %", st["th"]),
    ]]
    for i, c in enumerate(data["top_clients"], 1):
        r_cli.append([
            Paragraph(str(i), st["td_r"]), Paragraph(_esc(c["tiers_nom"]), st["td"]),
            Paragraph(str(c["nb_docs"]), st["td_r"]), Paragraph(_fmt_dt(c["ca_ht"]), st["td_r"]),
            Paragraph(_fmt_dt(c["ca_ttc"]), st["td_r"]), Paragraph(f"{c['part_pct']:.1f} %", st["td_r"]),
        ])
    t_cli = Table(r_cli, colWidths=[10 * mm, 82 * mm, 16 * mm, 28 * mm, 28 * mm, 18 * mm], repeatRows=1)
    t_cli.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY), ("GRID", (0, 0), (-1, -1), 0.35, BORDER), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    story.append(t_cli)
    story.append(Spacer(1, 5 * mm))

    # Top Articles
    story.append(Paragraph("📦 Top Articles (CA & Marge HT)", st["h2"]))
    r_art: list[list[Any]] = [[
        Paragraph("#", st["th"]), Paragraph("Réf.", st["th"]), Paragraph("Désignation", st["th"]),
        Paragraph("Qté", st["th"]), Paragraph("CA HT (DT)", st["th"]), Paragraph("Marge HT", st["th"]), Paragraph("Marge %", st["th"]),
    ]]
    for i, a in enumerate(data["top_articles"], 1):
        r_art.append([
            Paragraph(str(i), st["td_r"]), Paragraph(_esc(a["reference"]), st["td"]),
            Paragraph(_esc(a["designation"]), st["td"]), Paragraph(f"{a['quantite']:g}", st["td_r"]),
            Paragraph(_fmt_dt(a["ca_ht"]), st["td_r"]), Paragraph(_fmt_dt(a["marge_ht"]), st["td_r"]),
            Paragraph(f"{a['taux_marge_pct']:.1f} %", st["td_r"]),
        ])
    t_art = Table(r_art, colWidths=[9 * mm, 24 * mm, 63 * mm, 16 * mm, 26 * mm, 26 * mm, 18 * mm], repeatRows=1)
    t_art.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY), ("GRID", (0, 0), (-1, -1), 0.35, BORDER), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    story.append(t_art)

    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph(f"GestionERP Tunisie — Édité le {datetime.now().strftime('%d/%m/%Y à %H:%M')}", st["small"]))
    doc.build(story)
    return output_path
