# -*- coding: utf-8 -*-
"""Moteur Prévisionnel de Trésorerie (Cash-Flow glissant 30 / 60 / 90 jours) façon Sage 100.

Consolide :
  - Solde initial : Caisses physiques actives (`CaissePoste.solde_especes`) + Comptes bancaires SCE (`532xxx`).
  - Encaissements prévus :
      • Documents commerciaux VENTE (`FACTURE` validées & `BL` validés non facturés) avec reste dû > 0.
      • Échéances de loyers `PRODUIT` non encore encaissées.
  - Décaissements prévus :
      • Documents commerciaux ACHAT (`FACTURE` validées & `BR` validés non facturés) avec reste dû > 0.
      • Échéances de loyers `CHARGE` non encore payées.
      • Masse salariale mensuelle nette estimée (moyenne / dernier mois `PaieMensuelle`) projetée par mois sur l'horizon.
"""
from __future__ import annotations

import calendar
import html as _html
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional


def _d(v: Any) -> Decimal:
    try:
        return Decimal(str(v if v is not None else 0))
    except Exception:
        return Decimal("0")


def _r3(v: Decimal) -> float:
    return float(v.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def _parse_iso_date(raw: Any, fallback: date) -> date:
    if isinstance(raw, date):
        return raw
    s = str(raw or "").strip()[:10]
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        try:
            return date(int(s[0:4]), int(s[5:7]), int(s[8:10]))
        except ValueError:
            return fallback
    return fallback


def _bucket_for_delta(days_delta: int) -> str:
    if days_delta < 0:
        return "ECHU"
    if days_delta <= 30:
        return "J0_30"
    if days_delta <= 60:
        return "J31_60"
    return "J61_90"


_BUCKET_LABELS: dict[str, str] = {
    "ECHU": "⚠️ Échu (en retard)",
    "J0_30": "J+0 à J+30",
    "J31_60": "J+31 à J+60",
    "J61_90": "J+61 à J+90",
}


def calculer_previsionnel_tresorerie(
    session: Any,
    societe_id: int,
    horizon_jours: int = 90,
    date_ref: Optional[date] = None,
    inclure_paie_estimee: bool = True,
    inclure_dgi_cnss: bool = True,
) -> dict[str, Any]:
    """Calcule le prévisionnel de trésorerie glissant sur `horizon_jours` (30, 60 ou 90 jours)."""
    from sqlalchemy import func
    from models import (
        CaissePoste,
        DeclarationMensuelle,
        DocumentCommercial,
        EcheanceLoyer,
        EcritureComptable,
        LigneEcritureComptable,
        PaieMensuelle,
        Societe,
    )

    ref = date_ref or date.today()
    horizon = max(1, min(365, horizon_jours))
    fin_date = ref + timedelta(days=horizon)

    # 1. Solde initial : Caisses physiques + Banques SCE (532xxx)
    solde_caisses_d = sum(
        (_d(c.solde_especes) for c in session.query(CaissePoste).filter_by(societe_id=societe_id, actif=True).all()),
        Decimal("0"),
    )
    bq_row = (
        session.query(
            func.coalesce(func.sum(LigneEcritureComptable.debit), 0.0),
            func.coalesce(func.sum(LigneEcritureComptable.credit), 0.0),
        )
        .join(EcritureComptable, LigneEcritureComptable.ecriture_id == EcritureComptable.id)
        .filter(
            LigneEcritureComptable.societe_id == societe_id,
            EcritureComptable.statut == "VALIDE",
            LigneEcritureComptable.compte_numero.like("532%"),
        )
        .first()
    )
    solde_banques_d = (_d(bq_row[0]) - _d(bq_row[1])) if bq_row else Decimal("0")
    solde_initial_d = solde_caisses_d + solde_banques_d

    flux: list[dict[str, Any]] = []

    # 2. Documents commerciaux (Ventes & Achats validés avec reste à régler)
    docs: list[Any] = (
        session.query(DocumentCommercial)
        .filter(
            DocumentCommercial.societe_id == societe_id,
            DocumentCommercial.statut == "VALIDE",
            DocumentCommercial.type_doc.in_(["FACTURE", "BL", "BR"]),
        )
        .all()
    )
    for doc in docs:
        net_val = _d(doc.net_a_payer if float(doc.net_a_payer or 0.0) > 0.0 else doc.total_ttc)
        reste_d = max(Decimal("0"), net_val - _d(doc.montant_paye))
        if reste_d <= Decimal("0.005"):
            continue
        ech = _parse_iso_date(doc.date_echeance or doc.date_doc, ref)
        if ech > fin_date:
            continue
        is_enc = str(doc.sens) == "VENTE"
        delta = (ech - ref).days
        flux.append({
            "date": ech.isoformat(),
            "tranche": _bucket_for_delta(delta),
            "jours": delta,
            "sens": "ENCAISSEMENT" if is_enc else "DECAISSEMENT",
            "categorie": "Vente Client" if is_enc else "Achat Fournisseur",
            "reference": str(doc.numero or ""),
            "libelle": str(doc.tiers_nom or ("Client" if is_enc else "Fournisseur")),
            "montant": _r3(reste_d),
        })

    # 3. Échéances de loyers impayées (PRODUIT = encaissement, CHARGE = décaissement)
    loyers: list[Any] = (
        session.query(EcheanceLoyer)
        .filter(
            EcheanceLoyer.societe_id == societe_id,
            EcheanceLoyer.statut.notin_(("Payé", "Paye", "Encaissé", "Encaisse")),
        )
        .all()
    )
    for loy in loyers:
        m_net = _d(loy.net_a_regler)
        if m_net <= Decimal("0.005"):
            continue
        last_d = calendar.monthrange(int(loy.annee), int(loy.mois))[1]
        ech = date(int(loy.annee), int(loy.mois), min(5, last_d))
        if ech > fin_date:
            continue
        is_enc = str(loy.sens_contrat).upper() == "PRODUIT"
        delta = (ech - ref).days
        flux.append({
            "date": ech.isoformat(),
            "tranche": _bucket_for_delta(delta),
            "jours": delta,
            "sens": "ENCAISSEMENT" if is_enc else "DECAISSEMENT",
            "categorie": "Loyer à recevoir" if is_enc else "Loyer à payer",
            "reference": f"LOY-{loy.annee}-{int(loy.mois):02d}",
            "libelle": f"Échéance loyer {int(loy.mois):02d}/{loy.annee}",
            "montant": _r3(m_net),
        })

    # 4. Masse salariale mensuelle nette estimée (projetée sur chaque fin de mois de l'horizon)
    paie_mensuelle_est_d = Decimal("0")
    if inclure_paie_estimee:
        last_p = (
            session.query(PaieMensuelle.annee, PaieMensuelle.mois)
            .filter_by(societe_id=societe_id)
            .order_by(PaieMensuelle.annee.desc(), PaieMensuelle.mois.desc())
            .first()
        )
        if last_p is not None:
            tot_net_p = (
                session.query(func.coalesce(func.sum(PaieMensuelle.net_a_payer), 0.0))
                .filter_by(societe_id=societe_id, annee=int(last_p[0]), mois=int(last_p[1]))
                .scalar()
            )
            paie_mensuelle_est_d = max(Decimal("0"), _d(tot_net_p))
        if paie_mensuelle_est_d > Decimal("0.005"):
            y, m = ref.year, ref.month
            while True:
                last_day = calendar.monthrange(y, m)[1]
                dt_p = date(y, m, last_day)
                if dt_p > fin_date:
                    break
                if dt_p >= ref:
                    delta = (dt_p - ref).days
                    flux.append({
                        "date": dt_p.isoformat(),
                        "tranche": _bucket_for_delta(delta),
                        "jours": delta,
                        "sens": "DECAISSEMENT",
                        "categorie": "Paie estimée",
                        "reference": f"PAIE-{y}-{m:02d}",
                        "libelle": f"Masse salariale nette estimée {m:02d}/{y}",
                        "montant": _r3(paie_mensuelle_est_d),
                    })
                m += 1
                if m > 12:
                    m = 1
                    y += 1

    # 5. Échéances fiscales DGI & cotisations trimestrielles CNSS (Tunisie)
    cnss_trim_est_d = Decimal("0")
    if inclure_dgi_cnss:
        soc_obj: Any = session.get(Societe, societe_id)
        nat_dos = str(getattr(soc_obj, "nature_dossier", "PM") or "PM").upper() if soc_obj is not None else "PM"
        jour_ech_dgi = 15 if nat_dos == "PP" else 28

        decls: list[Any] = (
            session.query(DeclarationMensuelle)
            .filter(DeclarationMensuelle.societe_id == societe_id)
            .all()
        )
        for decl in decls:
            st_raw = getattr(decl.statut, "value", decl.statut)
            st_s = str(st_raw or "").upper()
            if st_s in ("PAYEE", "PAYE", "PAYÉE"):
                continue
            reste_dgi_d = max(Decimal("0"), _d(decl.montant_total) - _d(decl.montant_paye))
            if reste_dgi_d <= Decimal("0.005"):
                continue
            dm, dy = int(decl.mois), int(decl.annee)
            em, ey = (1, dy + 1) if dm == 12 else (dm + 1, dy)
            last_em = calendar.monthrange(ey, em)[1]
            ech_dgi = date(ey, em, min(jour_ech_dgi, last_em))
            if ech_dgi > fin_date:
                continue
            delta = (ech_dgi - ref).days
            flux.append({
                "date": ech_dgi.isoformat(),
                "tranche": _bucket_for_delta(delta),
                "jours": delta,
                "sens": "DECAISSEMENT",
                "categorie": "Échéance DGI",
                "reference": f"DGI-{dy}-{dm:02d}",
                "libelle": f"Déclaration fiscale {dm:02d}/{dy} ({nat_dos})",
                "montant": _r3(reste_dgi_d),
            })

        # Cotisations CNSS trimestrielles estimées (échéance le 15/01, 15/04, 15/07, 15/10)
        last_p_cnss = (
            session.query(PaieMensuelle.annee, PaieMensuelle.mois)
            .filter_by(societe_id=societe_id)
            .order_by(PaieMensuelle.annee.desc(), PaieMensuelle.mois.desc())
            .first()
        )
        if last_p_cnss is not None:
            cnss_row = (
                session.query(
                    func.coalesce(func.sum(PaieMensuelle.retenue_cnss), 0.0),
                    func.coalesce(func.sum(PaieMensuelle.cnss_patronale), 0.0),
                )
                .filter_by(societe_id=societe_id, annee=int(last_p_cnss[0]), mois=int(last_p_cnss[1]))
                .first()
            )
            if cnss_row is not None:
                cnss_mens_d = max(Decimal("0"), _d(cnss_row[0]) + _d(cnss_row[1]))
                cnss_trim_est_d = cnss_mens_d * Decimal("3")
        if cnss_trim_est_d > Decimal("0.005"):
            for yr in (ref.year, ref.year + 1):
                for q_m, q_lbl in ((1, f"T4 {yr - 1}"), (4, f"T1 {yr}"), (7, f"T2 {yr}"), (10, f"T3 {yr}")):
                    dt_cnss = date(yr, q_m, 15)
                    if ref <= dt_cnss <= fin_date:
                        delta = (dt_cnss - ref).days
                        flux.append({
                            "date": dt_cnss.isoformat(),
                            "tranche": _bucket_for_delta(delta),
                            "jours": delta,
                            "sens": "DECAISSEMENT",
                            "categorie": "CNSS estimée",
                            "reference": f"CNSS-{q_lbl.replace(' ', '-')}",
                            "libelle": f"Cotisations CNSS estimées ({q_lbl})",
                            "montant": _r3(cnss_trim_est_d),
                        })

    # Trier chronologiquement et calculer le solde cumulé projeté
    flux.sort(key=lambda x: (x["date"], 0 if x["sens"] == "ENCAISSEMENT" else 1, x["reference"]))
    cumul_d = solde_initial_d
    tot_enc_d = Decimal("0")
    tot_dec_d = Decimal("0")
    buckets: dict[str, dict[str, Decimal]] = {
        k: {"enc": Decimal("0"), "dec": Decimal("0")}
        for k in ("ECHU", "J0_30", "J31_60", "J61_90")
    }
    alerte_negative = cumul_d < Decimal("0")

    for f_row in flux:
        m_d = _d(f_row["montant"])
        bk = buckets[f_row["tranche"]]
        if f_row["sens"] == "ENCAISSEMENT":
            cumul_d += m_d
            tot_enc_d += m_d
            bk["enc"] += m_d
        else:
            cumul_d -= m_d
            tot_dec_d += m_d
            bk["dec"] += m_d
        if cumul_d < Decimal("0"):
            alerte_negative = True
        f_row["solde_cumule"] = _r3(cumul_d)

    tranches_out: list[dict[str, Any]] = []
    run_d = solde_initial_d
    for code in ("ECHU", "J0_30", "J31_60", "J61_90"):
        if code == "J31_60" and horizon <= 30:
            continue
        if code == "J61_90" and horizon <= 60:
            continue
        enc_b = buckets[code]["enc"]
        dec_b = buckets[code]["dec"]
        net_b = enc_b - dec_b
        run_d += net_b
        tranches_out.append({
            "code": code,
            "libelle": _BUCKET_LABELS[code],
            "encaissements": _r3(enc_b),
            "decaissements": _r3(dec_b),
            "variation_nette": _r3(net_b),
            "solde_fin_tranche": _r3(run_d),
        })

    return {
        "date_ref": ref.isoformat(),
        "horizon_jours": horizon,
        "solde_caisses": _r3(solde_caisses_d),
        "solde_banques": _r3(solde_banques_d),
        "solde_initial": _r3(solde_initial_d),
        "total_encaissements": _r3(tot_enc_d),
        "total_decaissements": _r3(tot_dec_d),
        "solde_projete": _r3(cumul_d),
        "alerte_negative": alerte_negative,
        "paie_mensuelle_estimee": _r3(paie_mensuelle_est_d),
        "cnss_trimestrielle_estimee": _r3(cnss_trim_est_d),
        "tranches": tranches_out,
        "flux": flux,
    }


def generer_previsionnel_tresorerie_pdf(
    output_path: str,
    societe_nom: str,
    data: dict[str, Any],
) -> str:
    """Exporte le Prévisionnel de Trésorerie (30/60/90 j) en PDF A4 structuré."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    def _f(v: float) -> str:
        return f"{float(v or 0.0):,.3f}".replace(",", " ")

    doc = SimpleDocTemplate(
        output_path, pagesize=A4,
        leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
    )
    styles = getSampleStyleSheet()
    st_t = ParagraphStyle("TP", parent=styles["Title"], fontSize=14, textColor=colors.HexColor("#1B365D"), spaceAfter=4)
    st_s = ParagraphStyle("SP", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#475569"), spaceAfter=10)

    story: list[Any] = [
        Paragraph(f"Prévisionnel de Trésorerie — {data['horizon_jours']} jours", st_t),
        Paragraph(
            f"Société : <b>{_html.escape(societe_nom)}</b> · Date de référence : {data['date_ref']} · "
            f"Généré le {datetime.now().strftime('%d/%m/%Y %H:%M')}",
            st_s,
        ),
    ]

    # Synthèse KPI
    t_kpi = Table(
        [
            ["Solde Initial", "Encaissements Prévus", "Décaissements Prévus", "Solde Projeté"],
            [
                f"{_f(data['solde_initial'])} DT",
                f"+{_f(data['total_encaissements'])} DT",
                f"-{_f(data['total_decaissements'])} DT",
                f"{_f(data['solde_projete'])} DT",
            ],
        ],
        colWidths=[45 * mm] * 4,
    )
    t_kpi.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1B365D")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9.5),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.extend([t_kpi, Spacer(1, 6 * mm)])

    # Synthèse par tranche
    rows_tr = [["Tranche", "Encaissements", "Décaissements", "Variation Nette", "Solde Fin Tranche"]]
    for tr in data["tranches"]:
        rows_tr.append([
            tr["libelle"].replace("⚠️ ", ""),
            _f(tr["encaissements"]),
            _f(tr["decaissements"]),
            _f(tr["variation_nette"]),
            _f(tr["solde_fin_tranche"]),
        ])
    t_tr = Table(rows_tr, colWidths=[52 * mm, 32 * mm, 32 * mm, 32 * mm, 34 * mm])
    t_tr.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
    ]))
    story.extend([t_tr, Spacer(1, 6 * mm)])

    # Détail des flux (jusqu'à 200 lignes)
    rows_f = [["Date", "Catégorie", "Référence", "Tiers / Libellé", "Encais.", "Décais.", "Solde Cumulé"]]
    for fx in data["flux"][:200]:
        rows_f.append([
            fx["date"],
            fx["categorie"],
            fx["reference"][:18],
            fx["libelle"][:30],
            _f(fx["montant"]) if fx["sens"] == "ENCAISSEMENT" else "",
            _f(fx["montant"]) if fx["sens"] == "DECAISSEMENT" else "",
            _f(fx["solde_cumule"]),
        ])
    t_f = Table(rows_f, colWidths=[21 * mm, 29 * mm, 28 * mm, 46 * mm, 20 * mm, 20 * mm, 22 * mm], repeatRows=1)
    t_f.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("ALIGN", (4, 1), (-1, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
    ]))
    story.append(t_f)
    doc.build(story)
    return output_path
