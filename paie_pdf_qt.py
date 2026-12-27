# -*- coding: utf-8 -*-
"""
paie_pdf_qt.py
==============
Génération PDF professionnelle pour le module Paie (Tunisie) :
  1. `generer_journal_paie_pdf(...)` — Journal de paie mensuel (A4 Paysage)
     avec totaux et récapitulatif des charges sociales et fiscales.
  2. `generer_fiches_paie_pdf(...)`  — Bulletin(s) de paie individuel(s) ou
     lot complet multi-pages (A4 Paysage, 1 salarié par page : 2 exemplaires
     côte à côte — Salarié à gauche | ligne de découpe | Décharge à droite).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Sequence

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as _rl_canvas
from reportlab.platypus import (
    KeepInFrame,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from constants import MOIS_NOMS


class _NumberedCanvas(_rl_canvas.Canvas):
    """Canvas ReportLab avec numérotation 'Page X / Y' et mention légale en pied de page."""

    def __init__(self, *args, footer_left: str = "", draw_center_cut: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []
        self._footer_left = footer_left
        self._draw_center_cut = draw_center_cut

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_page_footer(num_pages)
            super().showPage()
        super().save()

    def _draw_page_footer(self, page_count: int):
        w, h = self._pagesize
        self.saveState()
        if self._draw_center_cut:
            self.setStrokeColor(colors.HexColor("#475569"))
            self.setLineWidth(0.75)
            self.setDash(2, 2)
            self.line(w / 2.0, 9.5 * mm, w / 2.0, h - 6.5 * mm)
            self.setDash()
        self.setFont("Helvetica", 7.2)
        self.setFillColor(colors.HexColor("#64748B"))
        if self._footer_left:
            self.drawString(8 * mm, 4.5 * mm, self._footer_left)
        self.drawRightString(w - 8 * mm, 4.5 * mm, f"Page {self._pageNumber} / {page_count}")
        self.restoreState()


def _default_date_paiement_str(mois: int, annee: int, date_cloture: Any = None) -> str:
    import calendar
    if date_cloture is not None and hasattr(date_cloture, "strftime"):
        return date_cloture.strftime("%d/%m/%Y")
    last_day = calendar.monthrange(annee, mois)[1]
    return f"{last_day:02d}/{mois:02d}/{annee}"

try:
    from modules.cheque_printer.num2words_fr import montant_en_lettres
except Exception:
    def montant_en_lettres(val: float) -> str:  # type: ignore[misc]
        return f"{val:,.3f} DT"


def _fmt(val: Any) -> str:
    try:
        return f"{float(val or 0.0):,.3f}".replace(",", " ")
    except (TypeError, ValueError):
        return "0.000"


def _fmt_j(val: Any) -> str:
    try:
        v = float(val or 0.0)
        return f"{int(v)}" if abs(v - int(v)) < 1e-6 else f"{v:.1f}"
    except (TypeError, ValueError):
        return "0"


def _safe(val: Any, default: str = "—") -> str:
    s = str(val or "").strip()
    return s if s else default


def _type_paie_label(tp: Any) -> str:
    m = {
        "MENSUEL": "Paie mensuelle",
        "13E_MOIS": "13ème mois",
        "14E_MOIS": "14ème mois",
        "PRIME_SUPP": "Prime supplémentaire",
    }
    return m.get(str(tp or "MENSUEL").upper(), str(tp or "Paie mensuelle"))


def _build_styles():
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "PaieTitle", parent=base["Heading1"],
            fontName="Helvetica-Bold", fontSize=14, leading=17,
            textColor=colors.HexColor("#1E3A8A"), alignment=TA_CENTER, spaceAfter=2,
        ),
        "subtitle": ParagraphStyle(
            "PaieSub", parent=base["Normal"],
            fontName="Helvetica", fontSize=9, leading=12,
            textColor=colors.HexColor("#475569"), alignment=TA_CENTER, spaceAfter=6,
        ),
        "hdr_left": ParagraphStyle(
            "PaieHdrL", parent=base["Normal"],
            fontName="Helvetica", fontSize=8.5, leading=11.5,
            textColor=colors.HexColor("#0F172A"), alignment=TA_LEFT,
        ),
        "cell": ParagraphStyle(
            "PaieCell", parent=base["Normal"],
            fontName="Helvetica", fontSize=7.5, leading=9.5,
            textColor=colors.HexColor("#0F172A"), alignment=TA_LEFT,
        ),
        "cell_r": ParagraphStyle(
            "PaieCellR", parent=base["Normal"],
            fontName="Helvetica", fontSize=7.5, leading=9.5,
            textColor=colors.HexColor("#0F172A"), alignment=TA_RIGHT,
        ),
        "cell_b": ParagraphStyle(
            "PaieCellB", parent=base["Normal"],
            fontName="Helvetica-Bold", fontSize=7.5, leading=9.5,
            textColor=colors.HexColor("#0F172A"), alignment=TA_LEFT,
        ),
        "cell_rb": ParagraphStyle(
            "PaieCellRB", parent=base["Normal"],
            fontName="Helvetica-Bold", fontSize=7.5, leading=9.5,
            textColor=colors.HexColor("#0F172A"), alignment=TA_RIGHT,
        ),
        "th": ParagraphStyle(
            "PaieTH", parent=base["Normal"],
            fontName="Helvetica-Bold", fontSize=7.5, leading=9.5,
            textColor=colors.white, alignment=TA_CENTER,
        ),
        "bul_cell": ParagraphStyle(
            "BulCell", parent=base["Normal"],
            fontName="Helvetica", fontSize=8.5, leading=11,
            textColor=colors.HexColor("#0F172A"), alignment=TA_LEFT,
        ),
        "bul_cell_r": ParagraphStyle(
            "BulCellR", parent=base["Normal"],
            fontName="Helvetica", fontSize=8.5, leading=11,
            textColor=colors.HexColor("#0F172A"), alignment=TA_RIGHT,
        ),
        "bul_cell_b": ParagraphStyle(
            "BulCellB", parent=base["Normal"],
            fontName="Helvetica-Bold", fontSize=8.5, leading=11,
            textColor=colors.HexColor("#0F172A"), alignment=TA_LEFT,
        ),
        "bul_cell_rb": ParagraphStyle(
            "BulCellRB", parent=base["Normal"],
            fontName="Helvetica-Bold", fontSize=8.5, leading=11,
            textColor=colors.HexColor("#0F172A"), alignment=TA_RIGHT,
        ),
        "small": ParagraphStyle(
            "PaieSmall", parent=base["Normal"],
            fontName="Helvetica", fontSize=7.5, leading=10,
            textColor=colors.HexColor("#64748B"), alignment=TA_LEFT,
        ),
    }


def generer_journal_paie_pdf(
    output_path: str,
    societe: Any,
    mois: int,
    annee: int,
    lignes: Sequence[Any],
    taux_tfp: float = 0.02,
    taux_fopro: float = 0.01,
    est_cloturee: bool = False,
    date_cloture: Any = None,
    tiers_map: dict[int, Any] | None = None,
) -> str:
    """Génère le Livre / Journal de Paie mensuel en PDF (A4 Paysage — conforme Art. 144 Code du Travail)."""
    st = _build_styles()
    doc = SimpleDocTemplate(
        output_path,
        pagesize=landscape(A4),
        leftMargin=8 * mm,
        rightMargin=8 * mm,
        topMargin=10 * mm,
        bottomMargin=12 * mm,
        title=f"Livre de Paie {mois:02d}/{annee}",
    )

    mois_nom = MOIS_NOMS.get(mois, f"Mois {mois}")
    soc_nom = _safe(getattr(societe, "raison_sociale", ""), "Société")
    from utils_math import format_affiliation_cnss
    soc_mf = _safe(getattr(societe, "identifiant_fiscal", ""))
    soc_cnss = format_affiliation_cnss(_safe(getattr(societe, "affiliation_cnss", "")))
    soc_adr = " — ".join(
        p for p in [
            str(getattr(societe, "adresse", "") or "").strip(),
            str(getattr(societe, "ville", "") or "").strip(),
        ] if p
    ) or "—"
    date_pay_str = _default_date_paiement_str(mois, annee, date_cloture)

    statut_txt = "CLÔTURÉ"
    if est_cloturee and date_cloture is not None:
        dc_str = date_cloture.strftime("%d/%m/%Y %H:%M") if hasattr(date_cloture, "strftime") else str(date_cloture)
        statut_txt = f"CLÔTURÉ le {dc_str}"
    elif not est_cloturee:
        statut_txt = "PROVISOIRE (non clôturé)"

    story: list[Any] = []
    story.append(Paragraph(f"LIVRE / JOURNAL DE PAIE — {mois_nom.upper()} {annee}", st["title"]))
    story.append(Paragraph(
        f"<b>{soc_nom}</b>  |  MF : {soc_mf}  |  CNSS : {soc_cnss}  |  Date de paiement : <b>{date_pay_str}</b>  |  Statut : <b>{statut_txt}</b>",
        st["subtitle"],
    ))
    story.append(Paragraph(
        f"Adresse : {soc_adr}  ·  Édité le {datetime.now().strftime('%d/%m/%Y à %H:%M')}  ·  Effectif : {len(lignes)} salarié(s)  ·  Conforme Art. 143 &amp; 144 Code du Travail",
        st["small"],
    ))
    story.append(Spacer(1, 4 * mm))

    headers = [
        "N°", "Salarié & Qualification", "CIN / CNSS", "Jrs / H.Sup",
        "Brut", "CNSS Sal.", "Imposable", "IRPP",
        "CSS", "Net à Payer", "CNSS Pat.", "TFP / FOP.", "Émargement",
    ]
    rows_data: list[list[Any]] = [[Paragraph(h, st["th"]) for h in headers]]

    tot_brut = tot_cnss_s = tot_imp = tot_irpp = tot_css = tot_net = 0.0
    tot_cnss_p = tot_tfp = tot_fopro = 0.0
    tmap = tiers_map or {}

    for idx, lg in enumerate(lignes, start=1):
        brut = float(getattr(lg, "salaire_brut", 0.0) or 0.0)
        cnss_s = float(getattr(lg, "retenue_cnss", 0.0) or 0.0)
        imp = float(getattr(lg, "salaire_imposable", 0.0) or 0.0)
        irpp = float(getattr(lg, "rs_irpp", 0.0) or 0.0)
        css = float(getattr(lg, "css_salarie", 0.0) or 0.0)
        net = float(getattr(lg, "net_a_payer", 0.0) or 0.0)
        cnss_p = float(getattr(lg, "cnss_patronale", 0.0) or 0.0)
        soumis_tfp = bool(getattr(lg, "soumis_tfp", True))
        soumis_fop = bool(getattr(lg, "soumis_foprolos", True))
        tfp_v = round(brut * taux_tfp, 3) if soumis_tfp else 0.0
        fop_v = round(brut * taux_fopro, 3) if soumis_fop else 0.0

        tot_brut += brut
        tot_cnss_s += cnss_s
        tot_imp += imp
        tot_irpp += irpp
        tot_css += css
        tot_net += net
        tot_cnss_p += cnss_p
        tot_tfp += tfp_v
        tot_fopro += fop_v

        cin_cnss = " / ".join(
            x for x in [
                str(getattr(lg, "cin", "") or "").strip(),
                str(getattr(lg, "matricule_cnss", "") or "").strip(),
            ] if x
        ) or "—"
        j_tot = (
            float(getattr(lg, "jours_travailles", 0.0) or 0.0)
            + float(getattr(lg, "jours_feries", 0.0) or 0.0)
            + float(getattr(lg, "jours_conges", 0.0) or 0.0)
            + float(getattr(lg, "jours_absences_payees", 0.0) or 0.0)
        )
        h_sup = float(getattr(lg, "heures_sup", 0.0) or 0.0)
        ptg_txt = f"{_fmt_j(j_tot)}j" + (f" +{h_sup:g}h" if h_sup > 0 else "")

        nom_txt = _safe(getattr(lg, "salarie_nom", ""))
        tid_l = getattr(lg, "tiers_id", None)
        t_obj = tmap.get(int(tid_l)) if tid_l is not None else None
        poste = str(getattr(t_obj, "poste_salarie", "") or "").strip() if t_obj is not None else ""
        tp = str(getattr(lg, "type_paie", "MENSUEL") or "MENSUEL").upper()
        if tp != "MENSUEL":
            nom_txt += f" ({_type_paie_label(tp)})"
        if poste:
            nom_txt += f"<br/><font size='6.5' color='#475569'>{poste}</font>"

        rows_data.append([
            Paragraph(str(idx), st["cell_r"]),
            Paragraph(nom_txt, st["cell"]),
            Paragraph(cin_cnss, st["cell"]),
            Paragraph(ptg_txt, st["cell_r"]),
            Paragraph(_fmt(brut), st["cell_r"]),
            Paragraph(_fmt(cnss_s), st["cell_r"]),
            Paragraph(_fmt(imp), st["cell_r"]),
            Paragraph(_fmt(irpp), st["cell_r"]),
            Paragraph(_fmt(css), st["cell_r"]),
            Paragraph(_fmt(net), st["cell_rb"]),
            Paragraph(_fmt(cnss_p), st["cell_r"]),
            Paragraph(_fmt(tfp_v + fop_v), st["cell_r"]),
            Paragraph("", st["cell"]),
        ])

    # Ligne TOTAUX
    rows_data.append([
        Paragraph("", st["cell_b"]),
        Paragraph(f"TOTAUX ({len(lignes)} salarié(s))", st["cell_b"]),
        Paragraph("", st["cell_b"]),
        Paragraph("", st["cell_b"]),
        Paragraph(_fmt(tot_brut), st["cell_rb"]),
        Paragraph(_fmt(tot_cnss_s), st["cell_rb"]),
        Paragraph(_fmt(tot_imp), st["cell_rb"]),
        Paragraph(_fmt(tot_irpp), st["cell_rb"]),
        Paragraph(_fmt(tot_css), st["cell_rb"]),
        Paragraph(_fmt(tot_net), st["cell_rb"]),
        Paragraph(_fmt(tot_cnss_p), st["cell_rb"]),
        Paragraph(_fmt(tot_tfp + tot_fopro), st["cell_rb"]),
        Paragraph("", st["cell_b"]),
    ])

    # Largeur utile A4 paysage = 297 - 16 = 281 mm
    col_w = [
        8 * mm, 45 * mm, 29 * mm, 16 * mm,
        20 * mm, 18 * mm, 20 * mm, 18 * mm,
        15 * mm, 21 * mm, 19 * mm, 19 * mm, 33 * mm,
    ]
    tbl = Table(rows_data, colWidths=col_w, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#F8FAFC")]),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#DBEAFE")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("LINEABOVE", (0, -1), (-1, -1), 1.0, colors.HexColor("#1E3A8A")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 5 * mm))

    # Récapitulatif global des charges sociales et fiscales
    tot_cnss_global = round(tot_cnss_s + tot_cnss_p, 3)
    tot_rs_css = round(tot_irpp + tot_css, 3)
    cout_employeur = round(tot_brut + tot_cnss_p + tot_tfp + tot_fopro, 3)

    recap_rows = [
        [
            Paragraph("<b>RÉCAPITULATIF CHARGES SOCIALES &amp; FISCALES</b>", st["th"]),
            Paragraph("<b>Montant (DT)</b>", st["th"]),
            Paragraph("<b>SYNTHÈSE EMPLOYEUR</b>", st["th"]),
            Paragraph("<b>Montant (DT)</b>", st["th"]),
        ],
        [
            Paragraph("Retenue à la source IRPP (Code 1)", st["cell"]),
            Paragraph(_fmt(tot_irpp), st["cell_r"]),
            Paragraph("Total Masse Salariale Brute", st["cell"]),
            Paragraph(_fmt(tot_brut), st["cell_r"]),
        ],
        [
            Paragraph("Retenue CSS Salaires (Code 3)", st["cell"]),
            Paragraph(_fmt(tot_css), st["cell_r"]),
            Paragraph("CNSS Part Patronale", st["cell"]),
            Paragraph(_fmt(tot_cnss_p), st["cell_r"]),
        ],
        [
            Paragraph("<b>Total Retenues Salaires (IRPP + CSS)</b>", st["cell_b"]),
            Paragraph(_fmt(tot_rs_css), st["cell_rb"]),
            Paragraph("TFP + FOPROLOS", st["cell"]),
            Paragraph(_fmt(tot_tfp + tot_fopro), st["cell_r"]),
        ],
        [
            Paragraph("CNSS Total à déclarer (Salariale + Patronale)", st["cell_b"]),
            Paragraph(_fmt(tot_cnss_global), st["cell_rb"]),
            Paragraph("<b>COÛT TOTAL EMPLOYEUR</b>", st["cell_b"]),
            Paragraph(_fmt(cout_employeur), st["cell_rb"]),
        ],
    ]
    recap_tbl = Table(recap_rows, colWidths=[82 * mm, 35 * mm, 82 * mm, 35 * mm])
    recap_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F1F5F9")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(recap_tbl)
    story.append(Spacer(1, 8 * mm))

    sig_tbl = Table(
        [[
            Paragraph("<b>Cachet &amp; Signature de la Direction</b>", st["cell_b"]),
            Paragraph("<b>Visa Comptabilité / RH</b>", st["cell_b"]),
        ]],
        colWidths=[138 * mm, 139 * mm],
    )
    sig_tbl.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER")]))
    story.append(sig_tbl)

    doc.build(
        story,
        canvasmaker=lambda *a, **kw: _NumberedCanvas(
            *a,
            footer_left=f"Livre de Paie — {soc_nom} · {mois_nom} {annee} (Art. 144 Code du Travail)",
            draw_center_cut=False,
            **kw,
        ),
    )
    return output_path


def generer_fiches_paie_pdf(
    output_path: str,
    societe: Any,
    mois: int,
    annee: int,
    lignes: Sequence[Any],
    taux_tfp: float = 0.02,
    taux_fopro: float = 0.01,
    est_cloturee: bool = False,
    date_cloture: Any = None,
    tiers_map: dict[int, Any] | None = None,
) -> str:
    """Génère les Bulletins de Paie en PDF (A4 Paysage, 1 salarié par page avec 2 exemplaires
    côte à côte : Exemplaire Salarié à gauche | ligne de découpe verticale | Décharge Employeur à droite)."""
    st = _build_styles()
    st_soc = ParagraphStyle(
        "BulSoc", parent=st["hdr_left"], fontName="Helvetica", fontSize=7.4, leading=9.3,
        textColor=colors.HexColor("#0F172A"),
    )
    st_fiche_t = ParagraphStyle(
        "BulFicheT", parent=st["title"], fontName="Helvetica-Bold", fontSize=9.6, leading=11.5,
        textColor=colors.HexColor("#0F172A"), alignment=TA_CENTER, spaceAfter=0,
    )
    st_info = ParagraphStyle(
        "BulInfo", parent=st["hdr_left"], fontName="Helvetica", fontSize=7.3, leading=9.4,
        textColor=colors.HexColor("#0F172A"),
    )
    st_info_r = ParagraphStyle(
        "BulInfoR", parent=st_info, alignment=TA_RIGHT,
    )
    st_base_val = ParagraphStyle(
        "BulBaseVal", parent=st_info, fontName="Helvetica-Bold", fontSize=7.8, leading=9.4,
        alignment=TA_RIGHT,
    )
    st_th_box = ParagraphStyle(
        "BulTHBox", parent=st["cell_b"], fontName="Helvetica-Bold", fontSize=7.4, leading=9.2,
        textColor=colors.HexColor("#0F172A"), alignment=TA_CENTER,
    )
    st_c = ParagraphStyle(
        "BulCSm", parent=st["bul_cell"], fontName="Helvetica", fontSize=7.4, leading=9.5,
        textColor=colors.HexColor("#0F172A"), alignment=TA_LEFT,
    )
    st_cr = ParagraphStyle(
        "BulCRSm", parent=st_c, alignment=TA_RIGHT,
    )
    st_cb = ParagraphStyle(
        "BulCBSm", parent=st_c, fontName="Helvetica-Bold",
    )
    st_crb = ParagraphStyle(
        "BulCRBSm", parent=st_cb, alignment=TA_RIGHT,
    )
    st_sig = ParagraphStyle(
        "BulSig", parent=st_c, fontSize=7.2, leading=9.2, alignment=TA_LEFT,
    )
    st_sig_r = ParagraphStyle(
        "BulSigR", parent=st_sig, alignment=TA_RIGHT,
    )
    st_net = ParagraphStyle(
        "BulNet", parent=st_cb, fontSize=8.6, leading=10.5, alignment=TA_CENTER,
    )
    st_art = ParagraphStyle(
        "BulArtSm", parent=st["small"], fontSize=5.8, leading=7.2,
        textColor=colors.HexColor("#475569"),
    )

    doc = SimpleDocTemplate(
        output_path,
        pagesize=landscape(A4),
        leftMargin=8 * mm,
        rightMargin=8 * mm,
        topMargin=7 * mm,
        bottomMargin=10 * mm,
        title=f"Bulletins de Paie {mois:02d}/{annee}",
    )

    mois_nom = MOIS_NOMS.get(mois, f"Mois {mois}")
    soc_nom = _safe(getattr(societe, "raison_sociale", ""), "Société")
    soc_act = str(getattr(societe, "activite", "") or "").strip()
    from utils_math import format_affiliation_cnss
    soc_mf = _safe(getattr(societe, "identifiant_fiscal", ""))
    soc_cnss = format_affiliation_cnss(_safe(getattr(societe, "affiliation_cnss", "")))
    soc_adr = " — ".join(
        p for p in [
            str(getattr(societe, "adresse", "") or "").strip(),
            str(getattr(societe, "ville", "") or "").strip(),
        ] if p
    ) or "—"
    date_pay_str = _default_date_paiement_str(mois, annee, date_cloture)
    tmap = tiers_map or {}
    border_col = colors.HexColor("#0F172A")

    def _build_single_copy(lg: Any, copy_badge: str, badge_fg: str, is_decharge: bool) -> list[Any]:
        tp_raw = str(getattr(lg, "type_paie", "MENSUEL") or "MENSUEL").upper()
        tp_lbl = _type_paie_label(tp_raw)
        is_closed = est_cloturee or bool(getattr(lg, "est_cloturee", False))
        tid_l = getattr(lg, "tiers_id", None)
        t_obj = tmap.get(int(tid_l)) if tid_l is not None else None
        poste_sal = _safe(getattr(t_obj, "poste_salarie", "")) if t_obj is not None else "—"
        d_ent = getattr(t_obj, "date_entree", None) if t_obj is not None else None
        d_ent_str = d_ent.strftime("%d/%m/%Y") if d_ent and hasattr(d_ent, "strftime") else "—"
        rib_sal = str(getattr(t_obj, "rib", "") or "").strip() if t_obj is not None else ""
        mode_pay_txt = f"Virement ({rib_sal})" if rib_sal else "Espèces / Chèque"

        sit_fam = "Chef de famille" if bool(getattr(lg, "chef_famille", False)) else "Célibataire / Non chef"
        nb_enf = int(getattr(lg, "nb_enfants", 0) or 0)
        base_j = float(getattr(lg, "base_jours", 26.0) or 26.0)
        j_trav = float(getattr(lg, "jours_travailles", base_j) or 0.0)
        j_fer = float(getattr(lg, "jours_feries", 0.0) or 0.0)
        j_cong = float(getattr(lg, "jours_conges", 0.0) or 0.0)
        j_abs_p = float(getattr(lg, "jours_absences_payees", 0.0) or 0.0)
        h_sup = float(getattr(lg, "heures_sup", 0.0) or 0.0)

        s_base = float(getattr(lg, "salaire_base", 0.0) or 0.0)
        m_cong = float(getattr(lg, "montant_conges", 0.0) or 0.0)
        m_abs_p = float(getattr(lg, "montant_absences_payees", 0.0) or 0.0)
        sol_ant = float(getattr(lg, "solde_conge_anterieur", 0.0) or 0.0)
        sol_acq = float(getattr(lg, "conge_acquis_mois", 0.0) or 0.0)
        sol_rest = float(getattr(lg, "solde_conge_restant", 0.0) or 0.0)
        p_trans = float(getattr(lg, "prime_transport", 0.0) or 0.0)
        p_pres = float(getattr(lg, "prime_presence", 0.0) or 0.0)
        p_rend = float(getattr(lg, "prime_rendement", 0.0) or 0.0)
        p_anc = float(getattr(lg, "prime_anciennete", 0.0) or 0.0)
        p_aut = float(getattr(lg, "autres_primes", 0.0) or 0.0)
        m_hsup = float(getattr(lg, "montant_heures_sup", 0.0) or 0.0)
        brut = float(getattr(lg, "salaire_brut", 0.0) or 0.0)
        t_cnss_s = float(getattr(lg, "taux_cnss", 9.68) or 0.0)
        cnss_s = float(getattr(lg, "retenue_cnss", 0.0) or 0.0)
        imp = float(getattr(lg, "salaire_imposable", 0.0) or 0.0)
        irpp = float(getattr(lg, "rs_irpp", 0.0) or 0.0)
        css = float(getattr(lg, "css_salarie", 0.0) or 0.0)
        net = float(getattr(lg, "net_a_payer", 0.0) or 0.0)
        t_cnss_p = float(getattr(lg, "taux_cnss_patronale", 17.07) or 0.0)
        cnss_p = float(getattr(lg, "cnss_patronale", 0.0) or 0.0)
        tfp_v = round(brut * taux_tfp, 3) if bool(getattr(lg, "soumis_tfp", True)) else 0.0
        fop_v = round(brut * taux_fopro, 3) if bool(getattr(lg, "soumis_foprolos", True)) else 0.0

        # 1. En-tête Société + Fiche de Paie (135 mm)
        soc_lines = [f"<b><i>{soc_nom}</i></b>"]
        if soc_act:
            soc_lines.append(f"<i>{soc_act}</i>")
        soc_lines.append(f"<i>{soc_adr}</i>")
        soc_lines.append(f"<b>N° CNSS :</b> {soc_cnss}  ·  <b>MF :</b> {soc_mf}")

        titre_lines = [
            "<b>Fiche de Paie</b>",
            f"<b>{mois_nom} {annee}</b>",
        ]
        if tp_raw != "MENSUEL":
            titre_lines.append(f"<font size='6.8'>{tp_lbl}</font>")
        statut_tag = "" if is_closed else " · PROVISOIRE"
        titre_lines.append(f"<font size='6.6' color='{badge_fg}'><b>{copy_badge}{statut_tag}</b></font>")

        hdr_tbl = Table(
            [[Paragraph("<br/>".join(soc_lines), st_soc), Paragraph("<br/>".join(titre_lines), st_fiche_t)]],
            colWidths=[85 * mm, 50 * mm],
        )
        hdr_tbl.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.9, border_col),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ]))

        # 2. Bloc Salarié avec encadré Salaire de Base (135 mm)
        cin_str = _safe(getattr(lg, "cin", ""))
        mat_cnss = _safe(getattr(lg, "matricule_cnss", ""))
        nom_sal = _safe(getattr(lg, "salarie_nom", ""))
        base_box = Table(
            [[Paragraph(_fmt(s_base if s_base > 0 else brut), st_base_val)]],
            colWidths=[23 * mm],
        )
        base_box.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.75, border_col),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ]))

        info_rows = [
            [
                Paragraph(f"<b>CIN / Matricule :</b> {cin_str}", st_info),
                Paragraph(f"<b>N° Aff. CNSS :</b> {mat_cnss}", st_info),
                "",
            ],
            [
                Paragraph(f"<b>Nom Prénom :</b> <b>{nom_sal}</b>", st_info),
                Paragraph(f"<b>Date Embauche :</b> {d_ent_str}", st_info),
                "",
            ],
            [
                Paragraph(f"<b>Qualification :</b> {poste_sal}", st_info),
                Paragraph(f"<b>Payé le :</b> {date_pay_str}", st_info),
                "",
            ],
            [
                Paragraph(f"<b>État Civil :</b> {sit_fam} ({nb_enf} enf.)", st_info),
                Paragraph("<b>Salaire de Base :</b>", st_info_r),
                base_box,
            ],
            [
                Paragraph(f"<font size='6.4' color='#475569'><b>Mode :</b> {mode_pay_txt}</font>", st_info),
                Paragraph(
                    f"<font size='6.4' color='#475569'><b>Base :</b> {_fmt_j(base_j)} J</font>",
                    st_info_r,
                ),
                "",
            ],
        ]
        info_tbl = Table(info_rows, colWidths=[68 * mm, 42 * mm, 25 * mm])
        info_tbl.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.9, border_col),
            ("SPAN", (1, 0), (2, 0)),
            ("SPAN", (1, 1), (2, 1)),
            ("SPAN", (1, 2), (2, 2)),
            ("SPAN", (1, 4), (2, 4)),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 1.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 4),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ]))

        # 3. Corps du bulletin (4 colonnes : Élément de salaires | Nbr J/H | Gains | Retenues = 135 mm)
        bul_rows: list[list[Any]] = [[
            Paragraph("Élément de salaires", st_th_box),
            Paragraph("Nbr J/H", st_th_box),
            Paragraph("Gains", st_th_box),
            Paragraph("Retenues", st_th_box),
        ]]

        def _add_gain(label: str, val: float, qte_txt: str = "", bold: bool = False):
            if val > 0.0005 or bold:
                bul_rows.append([
                    Paragraph(label, st_cb if bold else st_c),
                    Paragraph(qte_txt, st_cr),
                    Paragraph(_fmt(val), st_crb if bold else st_cr),
                    Paragraph("", st_cr),
                ])

        def _add_ret(label: str, val: float, qte_txt: str = ""):
            bul_rows.append([
                Paragraph(label, st_c),
                Paragraph(qte_txt, st_cr),
                Paragraph("", st_cr),
                Paragraph(_fmt(val), st_cr),
            ])

        sum_details = s_base + p_trans + p_pres + p_rend + p_anc + p_aut + m_hsup
        j_eff = j_trav + j_fer + j_cong + j_abs_p
        if sum_details > 0.0005:
            if j_cong > 0.0005 or j_abs_p > 0.0005:
                if m_cong <= 0.0005 and j_cong > 0.0005 and j_eff > 0.0:
                    m_cong = round(s_base * (j_cong / j_eff), 3)
                if m_abs_p <= 0.0005 and j_abs_p > 0.0005 and j_eff > 0.0:
                    m_abs_p = round(s_base * (j_abs_p / j_eff), 3)
                s_base_trav = round(max(0.0, s_base - m_cong - m_abs_p), 3)
                mode_rem_l = str(getattr(lg, "mode_remuneration", None) or "MENSUEL").strip().upper()
                taux_u_l = float(getattr(lg, "taux_unitaire", 0.0) or 0.0)
                h_trav_l = float(getattr(lg, "heures_travaillees", 0.0) or 0.0)
                if mode_rem_l == "HORAIRE":
                    q_trav = f"{h_trav_l:.1f} H × {taux_u_l:.3f}" if (h_trav_l > 0.0 and taux_u_l > 0.0) else f"{_fmt_j(j_trav)} J"
                    lbl_trav, lbl_base = "Heures Travaillées", "Salaire de Base (Horaire)"
                elif mode_rem_l == "JOURNALIER":
                    q_trav = f"{_fmt_j(j_trav)} J × {taux_u_l:.3f}" if taux_u_l > 0.0 else f"{_fmt_j(j_trav)} J"
                    lbl_trav, lbl_base = "Jours Travaillés", "Salaire de Base (Journalier)"
                else:
                    q_trav, lbl_trav, lbl_base = f"{_fmt_j(j_trav)} J", "Jours Travaillés", "Salaire de Base"
                _add_gain(lbl_trav, s_base_trav, q_trav)
                if j_fer > 0.0005:
                    bul_rows.append([Paragraph("Jours Fériés", st_c), Paragraph(f"{_fmt_j(j_fer)} J", st_cr), "", ""])
                if j_cong > 0.0005:
                    _add_gain("Indemnité Congés Payés", m_cong, f"{_fmt_j(j_cong)} J")
                if j_abs_p > 0.0005:
                    _add_gain("Absences Exceptionnelles Payées", m_abs_p, f"{_fmt_j(j_abs_p)} J")
                _add_gain(lbl_base, s_base, "", bold=True)
            else:
                mode_rem_l = str(getattr(lg, "mode_remuneration", None) or "MENSUEL").strip().upper()
                taux_u_l = float(getattr(lg, "taux_unitaire", 0.0) or 0.0)
                h_trav_l = float(getattr(lg, "heures_travaillees", 0.0) or 0.0)
                if mode_rem_l == "HORAIRE":
                    q_trav = f"{h_trav_l:.1f} H × {taux_u_l:.3f}" if (h_trav_l > 0.0 and taux_u_l > 0.0) else f"{_fmt_j(j_trav)} J"
                    lbl_trav, lbl_base = "Heures Travaillées", "Salaire de Base (Horaire)"
                elif mode_rem_l == "JOURNALIER":
                    q_trav = f"{_fmt_j(j_trav)} J × {taux_u_l:.3f}" if taux_u_l > 0.0 else f"{_fmt_j(j_trav)} J"
                    lbl_trav, lbl_base = "Jours Travaillés", "Salaire de Base (Journalier)"
                else:
                    q_trav, lbl_trav, lbl_base = f"{_fmt_j(j_trav)} J", "Jours Travaillés", "Salaire de Base"
                _add_gain(lbl_trav, s_base, q_trav)
                if j_fer > 0.0005:
                    bul_rows.append([Paragraph("Jours Fériés", st_c), Paragraph(f"{_fmt_j(j_fer)} J", st_cr), "", ""])
                _add_gain(lbl_base, s_base, "", bold=True)

            # Charger les libellés et formules des primes attribuées au salarié
            primes_by_rub: dict[str, list[dict[str, Any]]] = {}
            if tid_l is not None:
                try:
                    from config_manager import get_primes_salarie, infer_mode_calcul_prime
                    for _pr in get_primes_salarie(int(tid_l)):
                        _rub_k = str(_pr.get("rubrique", "autres_primes")).strip()
                        _lib_p = str(_pr.get("libelle", "")).strip()
                        _mnt_p = float(_pr.get("montant", 0.0) or 0.0)
                        _code_p = str(_pr.get("code", "")).strip()
                        _mode_p = infer_mode_calcul_prime(_code_p, _lib_p, str(_pr.get("mode_calcul", "") or ""))
                        if _lib_p and _mnt_p > 0.0005:
                            primes_by_rub.setdefault(_rub_k, []).append({
                                "libelle": _lib_p,
                                "montant": _mnt_p,
                                "mode_calcul": _mode_p,
                            })
                except Exception:
                    primes_by_rub = {}

            def _add_rubrique_primes(rub_key: str, default_label: str, total_val: float, qte_txt: str = ""):
                if total_val <= 0.0005:
                    return
                items = primes_by_rub.get(rub_key)
                if not items:
                    _add_gain(default_label, total_val, qte_txt)
                    return
                from xml.sax.saxutils import escape as _xml_escape
                from config_manager import calculer_prime_individuelle
                # Calculer le poids réel de chaque prime selon sa formule (mensuelle vs journalière × j_trav)
                eff_weights = [
                    calculer_prime_individuelle(
                        montant_ref=it["montant"],
                        mode_calcul=it.get("mode_calcul", "PRORATA_PAYE"),
                        jours_travailles=j_trav,
                        jours_feries=j_fer,
                        jours_conges=j_cong,
                        jours_absences_payees=j_abs_p,
                        base_jours=base_j,
                    )
                    for it in items
                ]
                sum_ref = sum(eff_weights)
                if sum_ref <= 0.0005:
                    _add_gain(default_label, total_val, qte_txt)
                    return
                ratio_r = total_val / sum_ref
                rem = round(total_val, 3)
                for idx_p, (it, w_eff) in enumerate(zip(items, eff_weights)):
                    if idx_p == len(items) - 1:
                        v_p = round(max(0.0, rem), 3)
                    else:
                        v_p = round(w_eff * ratio_r, 3)
                        rem = round(rem - v_p, 3)
                    q_it = f"{_fmt_j(j_trav)} J" if it.get("mode_calcul") == "JOURNALIER_TRAVAILLE" else qte_txt
                    _add_gain(_xml_escape(it["libelle"]), v_p, q_it)

            _add_rubrique_primes("prime_presence", "Prime de Présence", p_pres, f"{_fmt_j(j_eff)} J" if p_pres > 0 else "")
            _add_rubrique_primes("prime_transport", "Prime de Transport", p_trans, f"{_fmt_j(j_eff)} J" if p_trans > 0 else "")
            _add_rubrique_primes("prime_rendement", "Prime de Rendement", p_rend)
            _add_rubrique_primes("prime_anciennete", "Prime d'Ancienneté", p_anc)
            _add_gain("Heures Supplémentaires", m_hsup, f"{h_sup:g} H" if h_sup > 0 else "")
            _add_rubrique_primes("autres_primes", "Autres Primes / Indemnités", p_aut)
            ecart = round(brut - sum_details, 3)
            if abs(ecart) > 0.01:
                _add_gain("Complément Brut", ecart)
        else:
            _add_gain("Salaire Brut Mensuel", brut, f"{_fmt_j(j_eff)} J")

        _add_gain("Salaire Brut", brut, "", bold=True)
        _add_ret("CNSS", cnss_s, f"{t_cnss_s:.2f} %")
        _add_gain("Salaire Imposable", imp, "", bold=True)
        if irpp > 0.0005:
            _add_ret("IRPP (Retenue à la source)", irpp, "Barème")
        if css > 0.0005:
            _add_ret("CSS (Contrib. Sociale)", css, "CSS")
        _add_gain("Salaire Net d'Impôts", net, "", bold=True)

        # Ligne d'espacement vertical pour prolonger les colonnes jusqu'au bloc Signatures / Net à Payer
        has_conges_bar = any(abs(v) > 0.0005 for v in (sol_ant, sol_acq, j_cong, j_abs_p, sol_rest))
        nb_body = len(bul_rows) - 1
        spacer_h = max(10.0, (90.5 if has_conges_bar else 96.0) - nb_body * 4.7)
        bul_rows.append(["", "", "", ""])
        row_heights: list[float | None] = [5.8 * mm] + [None] * nb_body + [spacer_h * mm]

        bul_tbl = Table(bul_rows, colWidths=[67 * mm, 18 * mm, 25 * mm, 25 * mm], rowHeights=row_heights)
        bul_tbl.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.9, border_col),
            ("LINEBELOW", (0, 0), (-1, 0), 0.85, border_col),
            ("LINEBEFORE", (1, 0), (1, -1), 0.75, border_col),
            ("LINEBEFORE", (2, 0), (2, -1), 0.75, border_col),
            ("LINEBEFORE", (3, 0), (3, -1), 0.75, border_col),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F8FAFC")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 1.4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1.4),
            ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
        ]))

        # 4. Bloc Signatures + Net à Payer (aligné sur 85 mm | 50 mm comme les colonnes du tableau)
        lettres = montant_en_lettres(net) if net > 0 else "zéro dinar"
        sig_inner = Table(
            [
                [Paragraph("", st_sig), Paragraph("<b>Signature Employeur</b>", st_sig_r)],
                [
                    Paragraph(
                        f"<b>Bon pour décharge — Reçu le {date_pay_str}</b><br/>Signature Employé"
                        if is_decharge else "<b>Signature Employé</b>",
                        st_sig,
                    ),
                    Paragraph("", st_sig_r),
                ],
            ],
            colWidths=[51 * mm, 32 * mm],
            rowHeights=[6 * mm, 17 * mm],
        )
        sig_inner.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, 0), "TOP"),
            ("VALIGN", (0, 1), (-1, 1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
            ("LEFTPADDING", (0, 0), (-1, -1), 2),
            ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ]))

        net_cell = Paragraph(
            f"<b>Net à Payer :  {_fmt(net)} DT</b><br/>"
            f"<font size='6.0' color='#475569'><i>{lettres}</i></font>",
            st_net,
        )
        bot_tbl = Table([[sig_inner, net_cell]], colWidths=[85 * mm, 50 * mm], rowHeights=[24 * mm])
        bot_tbl.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.9, border_col),
            ("LINEBEFORE", (1, 0), (1, 0), 0.75, border_col),
            ("VALIGN", (0, 0), (0, 0), "TOP"),
            ("VALIGN", (1, 0), (1, 0), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("LEFTPADDING", (0, 0), (-1, -1), 2),
            ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ]))

        legal_p = Paragraph(
            f"<b>Charges pat. (info) :</b> CNSS ({t_cnss_p:.2f}%) {_fmt(cnss_p)} · TFP {_fmt(tfp_v)} · FOP. {_fmt(fop_v)} DT  |  "
            f"<i>Art. 145 Code du Travail : l'acceptation sans réserve ne vaut pas renonciation au paiement du salaire dû.</i>",
            st_art,
        )

        card_elems: list[Any] = [hdr_tbl, info_tbl, bul_tbl]
        if has_conges_bar:
            abs_txt = f"  ·  <b>Abs. payées :</b> {j_abs_p:.2f} j" if j_abs_p > 0.0005 else ""
            conge_bar = Table(
                [[Paragraph(
                    f"<b>Congés (j) :</b> Antérieur {sol_ant:.2f}  ·  Acquis +{sol_acq:.2f}  ·  "
                    f"Pris -{j_cong:.2f}  ·  <b>Solde Restant : {sol_rest:.2f} j</b>{abs_txt}",
                    st_info,
                )]],
                colWidths=[135 * mm],
            )
            conge_bar.setStyle(TableStyle([
                ("BOX", (0, 0), (-1, -1), 0.75, border_col),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F0FDF4")),
                ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]))
            card_elems.append(conge_bar)
        card_elems.extend([bot_tbl, Spacer(1, 1 * mm), legal_p])
        return card_elems

    story: list[Any] = []
    for idx, lg in enumerate(lignes):
        if idx > 0:
            story.append(PageBreak())

        copy_sal = _build_single_copy(lg, "Exemplaire Salarié", "#1E3A8A", is_decharge=False)
        copy_emp = _build_single_copy(lg, "Décharge Employeur", "#92400E", is_decharge=True)

        pair_tbl = Table(
            [[
                KeepInFrame(135 * mm, 190 * mm, copy_sal, mode="shrink"),
                "",
                KeepInFrame(135 * mm, 190 * mm, copy_emp, mode="shrink"),
            ]],
            colWidths=[135 * mm, 11 * mm, 135 * mm],
        )
        pair_tbl.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ]))
        story.append(pair_tbl)

    doc.build(
        story,
        canvasmaker=lambda *a, **kw: _NumberedCanvas(
            *a,
            footer_left=f"Bulletin de Paie (Salarié + Décharge) — {soc_nom} · {mois_nom} {annee} (Art. 143 & 145)",
            draw_center_cut=True,
            **kw,
        ),
    )
    return output_path


def afficher_apercu_pdf(
    parent: Any,
    pdf_path: str,
    default_filename: str,
    title: str = "Aperçu avant impression",
    landscape_mode: bool = False,
) -> None:
    """Ouvre une fenêtre d'aperçu PDF permettant d'imprimer directement ou d'enregistrer en PDF."""
    import os
    import shutil
    import fitz
    from PySide6.QtCore import Qt, QMarginsF
    from PySide6.QtGui import QImage, QPageLayout, QPageSize, QPainter, QPixmap
    from PySide6.QtPrintSupport import QPrintDialog, QPrinter
    from PySide6.QtWidgets import (
        QDialog,
        QFileDialog,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QScrollArea,
        QVBoxLayout,
    )
    from msgbox_qt import styled_critical, styled_info

    class _PaiePdfPreviewDialog(QDialog):
        def __init__(self):
            super().__init__(parent)
            self.setWindowTitle(title)
            self.setWindowFlags(
                self.windowFlags()
                | Qt.WindowType.WindowMinMaxButtonsHint
                | Qt.WindowType.WindowCloseButtonHint
            )
            self.resize(1060, 720)
            self.setMinimumSize(780, 540)
            self._doc = fitz.open(pdf_path)
            self._page_idx = 0
            self._zoom = 1.25

            vl = QVBoxLayout(self)
            vl.setContentsMargins(10, 10, 10, 10)
            vl.setSpacing(8)

            # Barre d'outils
            bar = QHBoxLayout()
            bar.setSpacing(6)

            btn_print = QPushButton("🖨️ Imprimer…")
            btn_print.setStyleSheet(
                "background:#2563EB;color:white;border:none;border-radius:6px;padding:7px 16px;font-weight:600;"
            )
            btn_print.clicked.connect(self._do_print)

            btn_save = QPushButton("💾 Enregistrer en PDF…")
            btn_save.setStyleSheet(
                "background:#198754;color:white;border:none;border-radius:6px;padding:7px 16px;font-weight:600;"
            )
            btn_save.clicked.connect(self._do_save_pdf)

            self._btn_prev = QPushButton("◀ Préc.")
            self._btn_prev.setStyleSheet(
                "background:#F1F5F9;color:#1E293B;border:1px solid #CBD5E1;border-radius:6px;padding:6px 10px;font-weight:600;"
            )
            self._btn_prev.clicked.connect(lambda: self._go_page(self._page_idx - 1))

            self._lbl_page = QLabel("")
            self._lbl_page.setStyleSheet("font-weight:600; color:#1E293B; padding:0 6px;")

            self._btn_next = QPushButton("Suiv. ▶")
            self._btn_next.setStyleSheet(
                "background:#F1F5F9;color:#1E293B;border:1px solid #CBD5E1;border-radius:6px;padding:6px 10px;font-weight:600;"
            )
            self._btn_next.clicked.connect(lambda: self._go_page(self._page_idx + 1))

            btn_zm = QPushButton("🔍 −")
            btn_zm.setStyleSheet(
                "background:#F1F5F9;color:#1E293B;border:1px solid #CBD5E1;border-radius:6px;padding:6px 10px;font-weight:600;"
            )
            btn_zm.clicked.connect(lambda: self._set_zoom(self._zoom - 0.2))

            btn_zp = QPushButton("🔍 +")
            btn_zp.setStyleSheet(
                "background:#F1F5F9;color:#1E293B;border:1px solid #CBD5E1;border-radius:6px;padding:6px 10px;font-weight:600;"
            )
            btn_zp.clicked.connect(lambda: self._set_zoom(self._zoom + 0.2))

            btn_close = QPushButton("Fermer")
            btn_close.setStyleSheet(
                "background:#64748B;color:white;border:none;border-radius:6px;padding:7px 16px;font-weight:600;"
            )
            btn_close.clicked.connect(self.accept)

            bar.addWidget(btn_print)
            bar.addWidget(btn_save)
            bar.addSpacing(12)
            bar.addWidget(self._btn_prev)
            bar.addWidget(self._lbl_page)
            bar.addWidget(self._btn_next)
            bar.addSpacing(12)
            bar.addWidget(btn_zm)
            bar.addWidget(btn_zp)
            bar.addStretch()
            bar.addWidget(btn_close)
            vl.addLayout(bar)

            # Zone d'aperçu scrollable
            self._scroll = QScrollArea()
            self._scroll.setWidgetResizable(True)
            self._scroll.setStyleSheet("background:#CBD5E1; border:1px solid #94A3B8; border-radius:6px;")
            self._lbl_img = QLabel()
            self._lbl_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._lbl_img.setStyleSheet("padding:14px; background:transparent;")
            self._scroll.setWidget(self._lbl_img)
            vl.addWidget(self._scroll, stretch=1)

            self._render_current_page()

        def _go_page(self, idx: int) -> None:
            if 0 <= idx < len(self._doc):
                self._page_idx = idx
                self._render_current_page()

        def _set_zoom(self, z: float) -> None:
            self._zoom = max(0.5, min(3.0, round(z, 2)))
            self._render_current_page()

        def _render_current_page(self) -> None:
            total = len(self._doc)
            self._lbl_page.setText(f"Page {self._page_idx + 1} / {total}")
            self._btn_prev.setEnabled(self._page_idx > 0)
            self._btn_next.setEnabled(self._page_idx < total - 1)
            page = self._doc[self._page_idx]
            pix = page.get_pixmap(matrix=fitz.Matrix(self._zoom, self._zoom), alpha=False)
            qimg = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
            self._lbl_img.setPixmap(QPixmap.fromImage(qimg))

        def _do_save_pdf(self) -> None:
            dest, _ = QFileDialog.getSaveFileName(
                self, "Enregistrer le document PDF", default_filename, "Fichiers PDF (*.pdf)"
            )
            if not dest:
                return
            if not dest.lower().endswith(".pdf"):
                dest += ".pdf"
            try:
                shutil.copyfile(pdf_path, dest)
                styled_info(self, "PDF enregistré ✅", f"Fichier enregistré avec succès :\n{dest}")
            except Exception as e:
                styled_critical(self, "Erreur", f"Impossible d'enregistrer le PDF :\n{e}")

        def _do_print(self) -> None:
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            orient = QPageLayout.Orientation.Landscape if landscape_mode else QPageLayout.Orientation.Portrait
            printer.setPageLayout(
                QPageLayout(QPageSize(QPageSize.PageSizeId.A4), orient, QMarginsF(0, 0, 0, 0))
            )
            printer.setFullPage(True)
            dlg = QPrintDialog(printer, self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            painter = QPainter()
            if not painter.begin(printer):
                styled_critical(self, "Erreur d'impression", "Impossible d'initialiser l'imprimante.")
                return
            try:
                rect = printer.pageRect(QPrinter.Unit.DevicePixel)
                for i in range(len(self._doc)):
                    if i > 0:
                        printer.newPage()
                    page = self._doc[i]
                    pix = page.get_pixmap(dpi=250, alpha=False)
                    qimg = QImage(
                        pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888
                    ).copy()
                    scaled = qimg.scaled(
                        int(rect.width()),
                        int(rect.height()),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    x = int((rect.width() - scaled.width()) / 2)
                    y = int((rect.height() - scaled.height()) / 2)
                    painter.drawImage(x, y, scaled)
            finally:
                painter.end()

        def closeEvent(self, event) -> None:
            try:
                self._doc.close()
            except Exception:
                pass
            super().closeEvent(event)

    try:
        dlg = _PaiePdfPreviewDialog()
        dlg.exec()
    finally:
        try:
            if os.path.isfile(pdf_path):
                os.remove(pdf_path)
        except Exception:
            pass

