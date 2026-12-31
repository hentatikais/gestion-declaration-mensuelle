# -*- coding: utf-8 -*-
"""Moteur Paie & RH Avancée (Phase 3 Sage 100 Paie & RH — Tunisie).

Fonctionnalités :
1. Avances & Prêts au personnel avec échéancier mensuel et remboursement automatique.
2. Solde de Tout Compte (STC) & Attestations RH PDF (Travail / Salaire / Reçu STC).
3. Ordre de Virement de Masse Salaires (CSV bancaire RIB + contrôle RIB manquants).
4. OD Comptable Automatique de Paie (Livre de Paie -> Journal PAIE SCE).
5. Suivi Contrats RH (CDI, CDD, SIVP, Karama, Stage) & Alertes fin de contrat / essai.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime
from typing import Any, Optional


def _parse_iso(val: Optional[str]) -> Optional[date]:
    if not val:
        return None
    s = val.strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


# ══════════════════════════════════════════════════════════════════════════════
# 1. AVANCES & PRÊTS AU PERSONNEL
# ══════════════════════════════════════════════════════════════════════════════

def creer_avance_pret_salarie(
    session: Any,
    societe_id: int,
    tiers_id: int,
    montant_total: float,
    nb_mensualites: int = 1,
    type_avance: str = "AVANCE",
    date_octroi: Optional[str] = None,
    debut_retenue_mois: Optional[str] = None,
    reference: str = "",
    notes: str = "",
) -> Any:
    """Crée une avance ou un prêt salarié avec mensualité calculée."""
    from models import AvancePretSalarie

    mnt = round(float(montant_total or 0.0), 3)
    if mnt <= 0.005:
        raise ValueError("Le montant de l'avance/prêt doit être positif.")
    nb = max(1, nb_mensualites or 1)
    mens = round(mnt / nb, 3)
    d_oct = date_octroi or date.today().isoformat()
    deb_m = (debut_retenue_mois or d_oct[:7]).strip()[:7]

    av: Any = AvancePretSalarie(
        societe_id=societe_id,
        tiers_id=tiers_id,
        type_avance=(type_avance or "AVANCE").strip().upper(),
        reference=(reference or f"AV-{date.today().strftime('%Y%m%d')}").strip(),
        date_octroi=d_oct,
        montant_total=mnt,
        nb_mensualites=nb,
        mensualite=mens,
        montant_rembourse=0.0,
        reste_a_rembourser=mnt,
        debut_retenue_mois=deb_m,
        statut="ACTIF",
        notes=(notes or "").strip() or None,
    )
    session.add(av)
    session.flush()
    return av


def calculer_retenue_avances_mois(
    session: Any,
    societe_id: int,
    tiers_id: int,
    annee: int,
    mois: int,
) -> dict[str, Any]:
    """Calcule la retenue totale d'avances/prêts due par un salarié pour un mois donné."""
    from models import AvancePretSalarie

    ym = f"{annee:04d}-{mois:02d}"
    avances: list[Any] = (
        session.query(AvancePretSalarie)
        .filter_by(societe_id=societe_id, tiers_id=tiers_id, statut="ACTIF")
        .order_by(AvancePretSalarie.id)
        .all()
    )
    details: list[dict[str, Any]] = []
    tot = 0.0
    for av in avances:
        if str(av.debut_retenue_mois or "") > ym:
            continue
        reste = round(float(av.reste_a_rembourser or 0.0), 3)
        if reste <= 0.005:
            continue
        ret = round(min(reste, float(av.mensualite or reste)), 3)
        details.append({
            "avance_id": int(av.id),
            "type_avance": str(av.type_avance),
            "reference": str(av.reference),
            "retenue": ret,
            "reste_avant": reste,
            "reste_apres": round(max(0.0, reste - ret), 3),
        })
        tot = round(tot + ret, 3)
    return {"tiers_id": tiers_id, "periode": ym, "total_retenue": tot, "details": details}


def enregistrer_remboursement_mensuel_avances(
    session: Any,
    societe_id: int,
    tiers_id: int,
    annee: int,
    mois: int,
) -> float:
    """Impute la mensualité du mois sur les avances/prêts actifs du salarié et solde si reste = 0."""
    from models import AvancePretSalarie

    calc = calculer_retenue_avances_mois(session, societe_id, tiers_id, annee, mois)
    for d in calc["details"]:
        av: Any = session.get(AvancePretSalarie, d["avance_id"])
        if av is None:
            continue
        av.montant_rembourse = round(float(av.montant_rembourse or 0.0) + d["retenue"], 3)
        av.reste_a_rembourser = round(max(0.0, float(av.montant_total or 0.0) - float(av.montant_rembourse)), 3)
        if av.reste_a_rembourser <= 0.005:
            av.reste_a_rembourser = 0.0
            av.statut = "SOLDE"
    session.flush()
    return float(calc["total_retenue"])


# ══════════════════════════════════════════════════════════════════════════════
# 2. SOLDE DE TOUT COMPTE (STC) & ATTESTATIONS RH PDF
# ══════════════════════════════════════════════════════════════════════════════

def calculer_solde_tout_compte(
    session: Any,
    societe_id: int,
    tiers_id: int,
    date_sortie: str,
    motif_depart: str = "DEMISSION",
    jours_conges_restants: Optional[float] = None,
    indemnite_depart_manuelle: Optional[float] = None,
) -> dict[str, Any]:
    """Calcule le Solde de Tout Compte (STC) selon les usages du Code du Travail Tunisien."""
    from models import AvancePretSalarie, PaieMensuelle, Tiers

    sal: Any = session.query(Tiers).filter_by(id=tiers_id).first()
    if sal is None:
        raise ValueError("Salarié introuvable.")

    d_sort = _parse_iso(date_sortie) or date.today()
    d_ent = _parse_iso(str(getattr(sal, "date_entree", None) or ""))
    anciennete_ans = max(0.0, round((d_sort - d_ent).days / 365.25, 2)) if d_ent else 0.0

    # Dernière paie ou salaire de base fiche salarié
    last_paie: Any = (
        session.query(PaieMensuelle)
        .filter_by(societe_id=societe_id, tiers_id=tiers_id)
        .order_by(PaieMensuelle.annee.desc(), PaieMensuelle.mois.desc())
        .first()
    )
    sal_brut_ref = float(
        getattr(last_paie, "salaire_brut", None)
        or (
            float(getattr(sal, "salaire_base", 0.0) or 0.0)
            + float(getattr(sal, "prime_transport", 0.0) or 0.0)
            + float(getattr(sal, "prime_presence", 0.0) or 0.0)
            + float(getattr(sal, "prime_rendement", 0.0) or 0.0)
            + float(getattr(sal, "prime_anciennete", 0.0) or 0.0)
            + float(getattr(sal, "autres_primes", 0.0) or 0.0)
        )
    )
    sal_brut_ref = round(sal_brut_ref, 3)

    # Prorata dernier mois (base 26 jours ouvrables Tunisie)
    jours_mois = min(26, d_sort.day)
    salaire_prorata = round(sal_brut_ref * (jours_mois / 26.0), 3)

    # Congés non pris
    if jours_conges_restants is not None:
        j_cg = max(0.0, float(jours_conges_restants))
    elif last_paie is not None:
        j_cg = max(0.0, float(getattr(last_paie, "solde_conge_restant", 0.0) or 0.0))
    else:
        j_cg = max(0.0, float(getattr(sal, "solde_conge_initial", 0.0) or 0.0))
    indemnite_conges = round((sal_brut_ref / 26.0) * j_cg, 3)

    # Gratification de fin de service (Art. 22 Code du Travail : 1 jour/mois de service, plafonné à 3 mois, si licenciement)
    motif = (motif_depart or "DEMISSION").strip().upper()
    if indemnite_depart_manuelle is not None:
        indemnite_depart = round(max(0.0, float(indemnite_depart_manuelle)), 3)
    elif motif in ("LICENCIEMENT", "RETRAITE"):
        mois_service = int(anciennete_ans * 12)
        jours_grat = min(90, mois_service)  # plafonné à 3 mois
        indemnite_depart = round((sal_brut_ref / 30.0) * jours_grat, 3)
    else:
        indemnite_depart = 0.0

    # Retenue CNSS 9.18% sur salaire prorata + indemnité congés
    base_cnss = round(salaire_prorata + indemnite_conges, 3)
    retenue_cnss = round(base_cnss * 0.0918, 3)

    # Reste des avances / prêts actifs
    avances_actives: list[Any] = (
        session.query(AvancePretSalarie)
        .filter_by(societe_id=societe_id, tiers_id=tiers_id, statut="ACTIF")
        .all()
    )
    solde_avances = round(sum(float(a.reste_a_rembourser or 0.0) for a in avances_actives), 3)

    brut_stc = round(salaire_prorata + indemnite_conges + indemnite_depart, 3)
    net_stc = round(max(0.0, brut_stc - retenue_cnss - solde_avances), 3)

    return {
        "tiers_id": tiers_id,
        "salarie_nom": str(sal.nom or ""),
        "cin": str(getattr(sal, "cin", None) or ""),
        "matricule_cnss": str(getattr(sal, "matricule_cnss", None) or ""),
        "poste": str(getattr(sal, "poste_salarie", None) or ""),
        "date_entree": d_ent.isoformat() if d_ent else "",
        "date_sortie": d_sort.isoformat(),
        "anciennete_ans": anciennete_ans,
        "motif_depart": motif,
        "salaire_brut_ref": sal_brut_ref,
        "jours_prorata": jours_mois,
        "salaire_prorata": salaire_prorata,
        "jours_conges_restants": j_cg,
        "indemnite_conges": indemnite_conges,
        "indemnite_depart": indemnite_depart,
        "retenue_cnss": retenue_cnss,
        "solde_avances_prets": solde_avances,
        "brut_stc": brut_stc,
        "net_a_payer_stc": net_stc,
    }


def generer_attestation_rh_pdf(
    session: Any,
    societe_id: int,
    tiers_id: int,
    type_doc: str,
    output_path: str,
    stc_data: Optional[dict[str, Any]] = None,
) -> str:
    """Génère une Attestation de Travail, Attestation de Salaire ou Reçu pour Solde de Tout Compte (PDF A4)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from models import Societe, Tiers

    soc: Any = session.get(Societe, societe_id)
    sal: Any = session.get(Tiers, tiers_id)
    if sal is None:
        raise ValueError("Salarié introuvable.")

    st_base = getSampleStyleSheet()
    navy = colors.HexColor("#1E3A8A")
    st_h = ParagraphStyle("rh_h", parent=st_base["Normal"], fontSize=14, leading=18, textColor=navy, alignment=1, spaceAfter=8)
    st_b = ParagraphStyle("rh_b", parent=st_base["Normal"], fontSize=10, leading=15, spaceAfter=6)
    st_s = ParagraphStyle("rh_s", parent=st_base["Normal"], fontSize=8.5, leading=11, textColor=colors.HexColor("#64748B"))

    doc = SimpleDocTemplate(output_path, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=20 * mm, bottomMargin=20 * mm)
    soc_nom = str(getattr(soc, "raison_sociale", None) or "Société")
    soc_mf = str(getattr(soc, "identifiant_fiscal", None) or "")
    soc_adr = str(getattr(soc, "adresse", None) or "")
    sal_nom = str(sal.nom or "")
    sal_cin = str(getattr(sal, "cin", None) or "—")
    sal_cnss = str(getattr(sal, "matricule_cnss", None) or "—")
    sal_poste = str(getattr(sal, "poste_salarie", None) or "Salarié(e)")
    sal_ent = str(getattr(sal, "date_entree", None) or "—")

    story: list[Any] = [
        Paragraph(f"<b>{soc_nom}</b>", ParagraphStyle("rh_soc", parent=st_base["Normal"], fontSize=12, textColor=navy)),
        Paragraph(f"MF : {soc_mf}  ·  {soc_adr}", st_s),
        Spacer(1, 4 * mm),
        HRFlowable(width="100%", thickness=1.2, color=navy),
        Spacer(1, 10 * mm),
    ]

    td = (type_doc or "TRAVAIL").strip().upper()
    if td == "STC" and stc_data:
        story.append(Paragraph("<b>REÇU POUR SOLDE DE TOUT COMPTE</b>", st_h))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(
            f"Je soussigné(e) <b>{sal_nom}</b> (CIN : <b>{sal_cin}</b>, N° CNSS : <b>{sal_cnss}</b>), "
            f"occupant le poste de <b>{sal_poste}</b> depuis le <b>{stc_data.get('date_entree') or sal_ent}</b>, "
            f"reconnais avoir reçu de la société <b>{soc_nom}</b> à l'occasion de mon départ le "
            f"<b>{stc_data['date_sortie']}</b> (Motif : {stc_data['motif_depart']}) la somme nette de "
            f"<b>{stc_data['net_a_payer_stc']:,.3f} DT</b> pour solde de tout compte, décomposée comme suit :",
            st_b,
        ))
        rows = [
            ["Élément", "Montant (DT)"],
            [f"Salaire prorata ({stc_data['jours_prorata']} j / 26)", f"{stc_data['salaire_prorata']:,.3f}"],
            [f"Indemnité compensatrice de congés ({stc_data['jours_conges_restants']:g} j)", f"{stc_data['indemnite_conges']:,.3f}"],
            ["Gratification / Indemnité de départ", f"{stc_data['indemnite_depart']:,.3f}"],
            ["Retenue CNSS (9,18 %)", f"- {stc_data['retenue_cnss']:,.3f}"],
            ["Solde Avances / Prêts à déduire", f"- {stc_data['solde_avances_prets']:,.3f}"],
            ["NET À PAYER (SOLDE DE TOUT COMPTE)", f"{stc_data['net_a_payer_stc']:,.3f} DT"],
        ]
        t = Table(rows, colWidths=[120 * mm, 45 * mm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), navy),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#EFF6FF")),
            ("ALIGN", (1, 0), (1, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(Spacer(1, 4 * mm))
        story.append(t)
    elif td == "SALAIRE":
        sal_base = float(getattr(sal, "salaire_base", 0.0) or 0.0)
        story.append(Paragraph("<b>ATTESTATION DE SALAIRE</b>", st_h))
        story.append(Spacer(1, 6 * mm))
        story.append(Paragraph(
            f"Nous soussignés, <b>{soc_nom}</b> (MF : {soc_mf}), attestons par la présente que "
            f"<b>M./Mme {sal_nom}</b>, titulaire de la CIN n° <b>{sal_cin}</b> et immatriculé(e) à la CNSS sous le n° <b>{sal_cnss}</b>, "
            f"est employé(e) au sein de notre entreprise en qualité de <b>{sal_poste}</b> depuis le <b>{sal_ent}</b>, "
            f"et perçoit un salaire de base mensuel brut de <b>{sal_base:,.3f} DT</b>.",
            st_b,
        ))
        story.append(Paragraph("La présente attestation est délivrée à l'intéressé(e) pour servir et valoir ce que de droit.", st_b))
    else:
        story.append(Paragraph("<b>ATTESTATION DE TRAVAIL</b>", st_h))
        story.append(Spacer(1, 6 * mm))
        story.append(Paragraph(
            f"Nous soussignés, <b>{soc_nom}</b> (MF : {soc_mf}), attestons par la présente que "
            f"<b>M./Mme {sal_nom}</b>, titulaire de la CIN n° <b>{sal_cin}</b> et immatriculé(e) à la CNSS sous le n° <b>{sal_cnss}</b>, "
            f"est employé(e) au sein de notre société en qualité de <b>{sal_poste}</b> depuis le <b>{sal_ent}</b> jusqu'à ce jour.",
            st_b,
        ))
        story.append(Paragraph("La présente attestation est délivrée à l'intéressé(e), sur sa demande, pour servir et valoir ce que de droit.", st_b))

    story.append(Spacer(1, 18 * mm))
    story.append(Paragraph(f"Fait à {getattr(soc, 'ville', None) or 'Tunis'}, le {date.today().strftime('%d/%m/%Y')}", st_b))
    story.append(Spacer(1, 10 * mm))
    story.append(Paragraph("<b>La Direction / Service RH</b>" + ("&nbsp;" * 40 + "<b>Signature du Salarié</b>" if td == "STC" else ""), st_b))
    doc.build(story)
    return output_path


# ══════════════════════════════════════════════════════════════════════════════
# 3. ORDRE DE VIREMENT DE MASSE SALAIRES (CSV BANCAIRE)
# ══════════════════════════════════════════════════════════════════════════════

def generer_virement_masse_salaires(
    session: Any,
    societe_id: int,
    annee: int,
    mois: int,
    output_csv_path: Optional[str] = None,
) -> dict[str, Any]:
    """Prépare et exporte l'ordre de virement de masse des salaires du mois (avec contrôle RIB)."""
    from models import PaieMensuelle, Tiers

    paies: list[Any] = (
        session.query(PaieMensuelle)
        .filter_by(societe_id=societe_id, annee=annee, mois=mois)
        .order_by(PaieMensuelle.salarie_nom)
        .all()
    )
    lignes: list[dict[str, Any]] = []
    sans_rib: list[str] = []
    total_net = 0.0

    for p in paies:
        net = round(float(p.net_a_payer or 0.0), 3)
        if net <= 0.005:
            continue
        t: Any = session.get(Tiers, p.tiers_id) if p.tiers_id else None
        rib = str(getattr(t, "rib", None) or "").strip().replace(" ", "")
        bnq = str(getattr(t, "banque_beneficiaire", None) or "").strip()
        nom = str(p.salarie_nom or (t.nom if t else ""))
        if not rib:
            sans_rib.append(nom)
        lignes.append({
            "tiers_id": p.tiers_id,
            "salarie_nom": nom,
            "cin": str(p.cin or ""),
            "rib": rib,
            "banque": bnq,
            "montant": net,
            "motif": f"SALAIRE {mois:02d}/{annee}",
        })
        total_net = round(total_net + net, 3)

    if output_csv_path:
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["Beneficiaire", "CIN", "RIB", "Banque", "Montant_DT", "Motif"])
        for lg in lignes:
            w.writerow([lg["salarie_nom"], lg["cin"], lg["rib"], lg["banque"], f"{lg['montant']:.3f}", lg["motif"]])
        with open(output_csv_path, "w", encoding="utf-8-sig", newline="") as f:
            f.write(buf.getvalue())

    return {
        "annee": annee,
        "mois": mois,
        "nb_salaries": len(lignes),
        "total_net": total_net,
        "sans_rib": sans_rib,
        "lignes": lignes,
        "output_csv_path": output_csv_path,
    }


# ══════════════════════════════════════════════════════════════════════════════
# 4. OD COMPTABLE AUTOMATIQUE DE PAIE (LIVRE DE PAIE -> JOURNAL PAIE SCE)
# ══════════════════════════════════════════════════════════════════════════════

def generer_od_comptable_paie(
    session: Any,
    societe_id: int,
    annee: int,
    mois: int,
    auto_valider: bool = False,
) -> Any:
    """Génère l'écriture comptable SCE équilibrée (Journal PAIE) à partir des fiches de paie du mois."""
    from models import EcritureComptable, LigneEcritureComptable, PaieMensuelle

    paies: list[Any] = (
        session.query(PaieMensuelle)
        .filter_by(societe_id=societe_id, annee=annee, mois=mois)
        .all()
    )
    if not paies:
        raise ValueError(f"Aucune fiche de paie enregistrée pour {mois:02d}/{annee}.")

    tot_brut = round(sum(float(p.salaire_brut or 0.0) for p in paies), 3)
    tot_cnss_sal = round(sum(float(p.retenue_cnss or 0.0) for p in paies), 3)
    tot_cnss_pat = round(sum(float(p.cnss_patronale or 0.0) for p in paies), 3)
    tot_irpp_css = round(sum(float(p.rs_irpp or 0.0) + float(p.css_salarie or 0.0) for p in paies), 3)
    tot_net = round(sum(float(p.net_a_payer or 0.0) for p in paies), 3)

    # Écart éventuel d'arrondi ou retenues avances/autres (brut - cnss_sal - irpp_css - net)
    autres_retenues = round(tot_brut - tot_cnss_sal - tot_irpp_css - tot_net, 3)

    import calendar
    last_day = calendar.monthrange(annee, mois)[1]
    d_ec = f"{annee:04d}-{mois:02d}-{last_day:02d}"
    num_piece = f"PAIE-{annee:04d}-{mois:02d}"

    # Remplace une éventuelle OD PAIE brouillard existante du même mois
    existing: Any = (
        session.query(EcritureComptable)
        .filter_by(societe_id=societe_id, exercice=annee, journal_code="PAIE", numero_piece=num_piece)
        .first()
    )
    if existing is not None:
        if str(existing.statut) == "VALIDE":
            raise ValueError(f"L'OD de Paie {num_piece} est déjà validée en comptabilité.")
        session.delete(existing)
        session.flush()

    ec: Any = EcritureComptable(
        societe_id=societe_id,
        exercice=annee,
        journal_code="PAIE",
        numero_piece=num_piece,
        date_ecriture=d_ec,
        libelle=f"Centralisation Paie {mois:02d}/{annee} ({len(paies)} salarié(s))",
        source_type="OD_PAIE",
        statut="VALIDE" if auto_valider else "BROUILLARD",
    )
    session.add(ec)
    session.flush()

    def _add_l(cpt: str, lbl: str, deb: float, crd: float):
        if abs(deb) <= 0.0005 and abs(crd) <= 0.0005:
            return
        session.add(LigneEcritureComptable(
            ecriture_id=ec.id, societe_id=societe_id,
            compte_numero=cpt, compte_libelle=lbl, libelle=f"{lbl} {mois:02d}/{annee}",
            debit=round(deb, 3), credit=round(crd, 3),
        ))

    _add_l("640000", "Salaires et compléments de salaires", tot_brut, 0.0)
    _add_l("647000", "Charges sociales légales (CNSS patronale)", tot_cnss_pat, 0.0)
    _add_l("425000", "Personnel — Rémunérations dues (Net à payer)", 0.0, tot_net)
    _add_l("432000", "État — Impôts et taxes retenus à la source (IRPP + CSS)", 0.0, tot_irpp_css)
    _add_l("437000", "Organismes sociaux — CNSS (Salariale + Patronale)", 0.0, round(tot_cnss_sal + tot_cnss_pat, 3))
    if autres_retenues > 0.005:
        _add_l("421000", "Personnel — Avances, acomptes et oppositions", 0.0, autres_retenues)
    elif autres_retenues < -0.005:
        _add_l("640900", "Ajustement arrondis paie", abs(autres_retenues), 0.0)

    session.flush()
    return ec


# ══════════════════════════════════════════════════════════════════════════════
# 5. SUIVI CONTRATS RH (CDI / CDD / SIVP / KARAMA) & ALERTES
# ══════════════════════════════════════════════════════════════════════════════

def creer_contrat_travail_rh(
    session: Any,
    societe_id: int,
    tiers_id: int,
    type_contrat: str,
    date_debut: str,
    date_fin: Optional[str] = None,
    date_fin_essai: Optional[str] = None,
    poste: str = "",
    salaire_brut_contractuel: float = 0.0,
    reference: str = "",
    notes: str = "",
) -> Any:
    from models import ContratTravailRH

    c: Any = ContratTravailRH(
        societe_id=societe_id,
        tiers_id=tiers_id,
        type_contrat=(type_contrat or "CDI").strip().upper(),
        reference=(reference or "").strip() or None,
        poste=(poste or "").strip() or None,
        date_debut=date_debut,
        date_fin=date_fin or None,
        date_fin_essai=date_fin_essai or None,
        salaire_brut_contractuel=round(float(salaire_brut_contractuel or 0.0), 3),
        statut="ACTIF",
        notes=(notes or "").strip() or None,
    )
    session.add(c)
    session.flush()
    return c


def lister_alertes_contrats_rh(
    session: Any,
    societe_id: int,
    jours_horizon: int = 30,
    date_ref: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Liste les contrats dont la fin de contrat ou la fin de période d'essai approche."""
    from models import ContratTravailRH, Tiers

    d_ref = _parse_iso(date_ref) or date.today()
    contrats: list[Any] = (
        session.query(ContratTravailRH)
        .filter_by(societe_id=societe_id, statut="ACTIF")
        .all()
    )
    alertes: list[dict[str, Any]] = []
    for c in contrats:
        t: Any = session.get(Tiers, c.tiers_id)
        nom = str(t.nom) if t else f"Salarié #{c.tiers_id}"
        for kind, d_str in (("FIN_CONTRAT", c.date_fin), ("FIN_ESSAI", c.date_fin_essai)):
            d_ech = _parse_iso(d_str)
            if d_ech is None:
                continue
            delta = (d_ech - d_ref).days
            if delta <= jours_horizon:
                alertes.append({
                    "contrat_id": int(c.id),
                    "tiers_id": int(c.tiers_id),
                    "salarie_nom": nom,
                    "type_contrat": str(c.type_contrat),
                    "type_alerte": kind,
                    "date_echeance": d_ech.isoformat(),
                    "jours_restants": delta,
                })
    alertes.sort(key=lambda x: x["jours_restants"])
    return alertes
