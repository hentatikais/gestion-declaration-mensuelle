# -*- coding: utf-8 -*-
"""Moteur & export PDF A4 du Relevé de Compte / Échéancier Tiers (Client ou Fournisseur) façon Sage 100.

Regroupe par ordre chronologique :
  - Solde initial (mouvements validés strictement antérieurs à `date_debut`)
  - Factures, BL/BR non facturés (optionnel) et Avoirs validés (`DocumentCommercial`)
  - Règlements enregistrés (`ReglementCommercial`)
  - Solde progressif ligne par ligne + Total Débit / Crédit / Solde final dû.
"""
from __future__ import annotations

import html as _html
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional


def _d(v: Any) -> Decimal:
    try:
        return Decimal(str(v if v is not None else 0))
    except Exception:
        return Decimal("0")


def _r3(v: Decimal) -> float:
    return float(v.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def calculer_releve_compte_tiers(
    session: Any,
    societe_id: int,
    tiers_id: int,
    sens: Optional[str] = None,  # "CLIENT" | "FOURNISSEUR" | None (auto-détecté)
    date_debut: Optional[str] = None,
    date_fin: Optional[str] = None,
    inclure_bl_br: bool = False,
) -> dict[str, Any]:
    """Calcule le relevé de compte chronologique d'un tiers (Client ou Fournisseur)."""
    from models import DocumentCommercial, ReglementCommercial, Tiers

    t_obj: Any = session.get(Tiers, tiers_id)
    if t_obj is None:
        raise ValueError("Tiers introuvable.")

    if not sens:
        if bool(getattr(t_obj, "is_client", False)) and not bool(getattr(t_obj, "is_fournisseur", False)):
            sens_use = "CLIENT"
        elif bool(getattr(t_obj, "is_fournisseur", False)) and not bool(getattr(t_obj, "is_client", False)):
            sens_use = "FOURNISSEUR"
        else:
            raw_t = str(getattr(t_obj, "type_tiers", "") or "").upper()
            sens_use = "FOURNISSEUR" if "FOURN" in raw_t else "CLIENT"
    else:
        sens_use = sens.strip().upper()

    doc_sens = "VENTE" if sens_use == "CLIENT" else "ACHAT"
    types_doc = ["FACTURE", "AVOIR"] + (["BL", "BR"] if inclure_bl_br else [])

    docs: list[Any] = (
        session.query(DocumentCommercial)
        .filter(
            DocumentCommercial.societe_id == societe_id,
            DocumentCommercial.tiers_id == tiers_id,
            DocumentCommercial.sens == doc_sens,
            DocumentCommercial.statut == "VALIDE",
            DocumentCommercial.type_doc.in_(types_doc),
        )
        .order_by(DocumentCommercial.date_doc, DocumentCommercial.id)
        .all()
    )
    regs: list[Any] = (
        session.query(ReglementCommercial)
        .filter(
            ReglementCommercial.societe_id == societe_id,
            ReglementCommercial.tiers_id == tiers_id,
            ReglementCommercial.sens == sens_use,
        )
        .order_by(ReglementCommercial.date_reglement, ReglementCommercial.id)
        .all()
    )

    d_deb = (date_debut or "").strip()[:10]
    d_fin = (date_fin or "").strip()[:10]

    events: list[dict[str, Any]] = []
    for doc in docs:
        dt_s = str(doc.date_doc or "")[:10]
        mnt = _d(doc.net_a_payer if float(doc.net_a_payer or 0.0) > 0.0 else doc.total_ttc)
        is_avoir = str(doc.type_doc) == "AVOIR"
        if sens_use == "CLIENT":
            debit = Decimal("0") if is_avoir else mnt
            credit = mnt if is_avoir else Decimal("0")
        else:
            # Fournisseur : Facture au Crédit (dette +), Avoir au Débit (dette -)
            debit = mnt if is_avoir else Decimal("0")
            credit = Decimal("0") if is_avoir else mnt
        events.append({
            "date": dt_s,
            "echeance": str(doc.date_echeance or "")[:10],
            "type": str(doc.type_doc),
            "reference": str(doc.numero or ""),
            "libelle": f"{doc.type_doc} {doc.numero}",
            "debit": debit,
            "credit": credit,
            "sort_ord": 0,
        })

    for reg in regs:
        dt_s = str(reg.date_reglement or "")[:10]
        mnt_reg = _d(getattr(reg, "montant_net", None) or getattr(reg, "montant_brut", 0.0))
        if mnt_reg <= Decimal("0"):
            continue
        if sens_use == "CLIENT":
            debit, credit = Decimal("0"), mnt_reg
        else:
            debit, credit = mnt_reg, Decimal("0")
        ref_r = str(reg.reference or f"REG-{reg.id}")
        events.append({
            "date": dt_s,
            "echeance": str(getattr(reg, "date_echeance", "") or "")[:10],
            "type": "REGLEMENT",
            "reference": ref_r,
            "libelle": f"Règlement {reg.mode_paiement or ''}".strip(),
            "debit": debit,
            "credit": credit,
            "sort_ord": 1,
        })

    events.sort(key=lambda x: (x["date"], x["sort_ord"], x["reference"]))

    solde_init_d = Decimal("0")
    tot_deb_d = Decimal("0")
    tot_cred_d = Decimal("0")
    lignes: list[dict[str, Any]] = []

    def _signed_delta(ev: dict[str, Any]) -> Decimal:
        # Pour CLIENT : solde dû = Débit - Crédit ; pour FOURNISSEUR : dette = Crédit - Débit
        return (ev["debit"] - ev["credit"]) if sens_use == "CLIENT" else (ev["credit"] - ev["debit"])

    for ev in events:
        if d_deb and ev["date"] < d_deb:
            solde_init_d += _signed_delta(ev)
            continue
        if d_fin and ev["date"] > d_fin:
            continue
        tot_deb_d += ev["debit"]
        tot_cred_d += ev["credit"]
        lignes.append({
            "date": ev["date"],
            "echeance": ev["echeance"],
            "type": ev["type"],
            "reference": ev["reference"],
            "libelle": ev["libelle"],
            "debit": _r3(ev["debit"]),
            "credit": _r3(ev["credit"]),
            "solde_progressif": 0.0,
        })

    run_d = solde_init_d
    for lg in lignes:
        if sens_use == "CLIENT":
            run_d += _d(lg["debit"]) - _d(lg["credit"])
        else:
            run_d += _d(lg["credit"]) - _d(lg["debit"])
        lg["solde_progressif"] = _r3(run_d)

    return {
        "tiers_id": int(t_obj.id),
        "tiers_nom": str(getattr(t_obj, "nom", "") or ""),
        "tiers_mf": str(getattr(t_obj, "identifiant_fiscal", "") or ""),
        "sens": sens_use,
        "date_debut": d_deb,
        "date_fin": d_fin,
        "solde_initial": _r3(solde_init_d),
        "total_debit": _r3(tot_deb_d),
        "total_credit": _r3(tot_cred_d),
        "solde_final": _r3(run_d),
        "lignes": lignes,
    }


def generer_releve_compte_tiers_pdf(
    output_path: str,
    societe_nom: str,
    societe_mf: str,
    data: dict[str, Any],
) -> str:
    """Génère le Relevé de Compte Tiers (Client ou Fournisseur) en PDF A4."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    def _f(v: float) -> str:
        return f"{float(v or 0.0):,.3f}".replace(",", " ")

    role_lbl = "Client" if data["sens"] == "CLIENT" else "Fournisseur"
    periode_lbl = f"du {data['date_debut'] or 'Début'} au {data['date_fin'] or datetime.now().strftime('%Y-%m-%d')}"

    doc = SimpleDocTemplate(
        output_path, pagesize=A4,
        leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
    )
    styles = getSampleStyleSheet()
    st_t = ParagraphStyle("RT", parent=styles["Title"], fontSize=14, textColor=colors.HexColor("#1B365D"), spaceAfter=4)
    st_s = ParagraphStyle("RS", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#475569"), spaceAfter=8)

    story: list[Any] = [
        Paragraph(f"Relevé de Compte {role_lbl}", st_t),
        Paragraph(
            f"Émetteur : <b>{_html.escape(societe_nom)}</b>"
            + (f" (MF : {_html.escape(societe_mf)})" if societe_mf else "")
            + f" · Période {periode_lbl} · Édité le {datetime.now().strftime('%d/%m/%Y %H:%M')}",
            st_s,
        ),
        Paragraph(
            f"<b>{role_lbl} :</b> {_html.escape(data['tiers_nom'])}"
            + (f"  |  <b>MF :</b> {_html.escape(data['tiers_mf'])}" if data["tiers_mf"] else ""),
            styles["Normal"],
        ),
        Spacer(1, 5 * mm),
    ]

    t_kpi = Table(
        [
            ["Solde Initial", "Total Débit", "Total Crédit", "Solde Final Dû"],
            [
                f"{_f(data['solde_initial'])} DT",
                f"{_f(data['total_debit'])} DT",
                f"{_f(data['total_credit'])} DT",
                f"{_f(data['solde_final'])} DT",
            ],
        ],
        colWidths=[45 * mm] * 4,
    )
    t_kpi.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1B365D")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.extend([t_kpi, Spacer(1, 5 * mm)])

    rows = [["Date", "Échéance", "Type", "Référence", "Libellé", "Débit", "Crédit", "Solde"]]
    for lg in data["lignes"]:
        rows.append([
            lg["date"],
            lg["echeance"] or "—",
            lg["type"],
            lg["reference"][:16],
            lg["libelle"][:28],
            _f(lg["debit"]) if lg["debit"] else "",
            _f(lg["credit"]) if lg["credit"] else "",
            _f(lg["solde_progressif"]),
        ])
    t_mv = Table(rows, colWidths=[19 * mm, 19 * mm, 18 * mm, 24 * mm, 42 * mm, 20 * mm, 20 * mm, 20 * mm], repeatRows=1)
    t_mv.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("ALIGN", (5, 1), (-1, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
    ]))
    story.append(t_mv)
    doc.build(story)
    return output_path
