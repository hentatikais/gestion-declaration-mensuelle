#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
recouvrement_juridique.py — Règles métier & conformité juridique tunisienne
pour les chèques impayés et traites impayées (Loi n° 2024-41 / BCT / Code de Commerce / COC).
"""

import re
from datetime import date, datetime, timedelta
from typing import Any, Optional

# Date d'entrée en vigueur du plafond unitaire de 30 000 DT par chèque (Loi n° 2024-41)
DATE_PLAFOND_30K_LOI_2024_41 = date(2025, 2, 2)
SEUIL_PENAL_LOI_2024_41 = 5000.0
PLAFOND_UNITAIRE_LOI_2024_41 = 30000.0

MOTIFS_CNP_ANR = (
    "absence de provision",
    "sans provision",
    "provision insuffisante",
    "provision indisponible",
    "insuffisance de provision",
    "compte cloture",
    "compte clôturé",
    "compte ferme",
    "compte fermé",
    "opposition",
    "interdiction bancaire",
    "interdit de chequier",
    "interdit de chéquier",
    "defaut de provision",
    "défaut de provision",
)

MOTIFS_PAPILLON_REJET = (
    "signature non conforme",
    "absence de signature",
    "defaut de signature",
    "défaut de signature",
    "surcharge",
    "rature",
    "cheque barre",
    "chèque barré",
    "irregulier",
    "irrégulier",
    "discordance",
    "chiffres/lettres",
    "chiffres et lettres",
    "endossement",
    "deces",
    "décès",
    "prescrit",
    "vice de forme",
    "date erronee",
    "date erronée",
    "mention obligatoire",
    "papillon",
)


def _to_date(val: Any) -> Optional[date]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    if not s:
        return None
    # YYYY-MM-DD
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        try:
            return date.fromisoformat(s[:10])
        except ValueError:
            pass
    # DD/MM/YYYY
    m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", s[:10])
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    return None


def _add_months(d: date, months: int) -> date:
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    # Borner au dernier jour du mois cible
    for day in (d.day, 31, 30, 29, 28):
        try:
            return date(y, m, min(d.day, day))
        except ValueError:
            continue
    return date(y, m, 28)


def normaliser_numero_cheque(raw: Any) -> str:
    """Normalise un numéro de chèque tunisien sur 7 chiffres (ex. '4521' -> '0004521')."""
    digits = re.sub(r"\D", "", str(raw or ""))
    if not digits:
        return ""
    if len(digits) <= 7:
        return digits.zfill(7)
    return digits[-7:]


def classify_motif_rejet(motif: Optional[str]) -> dict[str, Any]:
    """Classifie un motif de rejet de chèque selon le droit tunisien :
      - `CNP_ANR` (Art. 410 ter C.com / BCT) : défaut/insuffisance de provision, compte clôturé, opposition
      - `PAPILLON_REJET` (Art. 410 bis C.com / SIBTEL) : vice de forme (signature, surcharge, discordance, décès, prescrit…)
    """
    txt = (motif or "").strip().lower()
    for kw in MOTIFS_PAPILLON_REJET:
        if kw in txt:
            return {
                "categorie": "PAPILLON_REJET",
                "label": "Papillon de rejet (Vice de forme)",
                "article": "Art. 410 bis C.com / SIBTEL",
                "requires_cnp": False,
                "est_vice_forme": True,
            }
    for kw in MOTIFS_CNP_ANR:
        if kw in txt:
            return {
                "categorie": "CNP_ANR",
                "label": "CNP / ANR (Défaut de provision / Opposition)",
                "article": "Art. 410 ter C.com / BCT",
                "requires_cnp": True,
                "est_vice_forme": False,
            }
    # Par défaut en l'absence de vice de forme explicite : CNP (ANR)
    return {
        "categorie": "CNP_ANR",
        "label": "CNP / ANR (Défaut de provision)",
        "article": "Art. 410 ter C.com / BCT",
        "requires_cnp": True,
        "est_vice_forme": False,
    }


def evaluer_regles_loi_2024_41(
    montant: float,
    date_emission: Any = None,
) -> dict[str, Any]:
    """Évalue la conformité d'un chèque impayé aux règles de la Loi n° 2024-41 :
      - Seuil pénal > 5 000 DT (≤ 5 000 DT : recouvrement civil uniquement)
      - Plafond unitaire 30 000 DT pour tout chèque émis à partir du 02/02/2025
    """
    mnt = round(max(0.0, float(montant or 0.0)), 3)
    d_em = _to_date(date_emission)
    voie_penale = mnt > SEUIL_PENAL_LOI_2024_41
    alerte_plafond_30k = (
        d_em is not None
        and d_em >= DATE_PLAFOND_30K_LOI_2024_41
        and mnt > PLAFOND_UNITAIRE_LOI_2024_41
    )
    resume = (
        "Voie pénale + civile (> 5 000 DT — Loi 2024-41)"
        if voie_penale
        else "Voie civile uniquement (≤ 5 000 DT — Loi 2024-41)"
    )
    if alerte_plafond_30k:
        resume += " · ⚠️ Dépasse le plafond unitaire de 30 000 DT (post-02/02/2025)"
    return {
        "montant": mnt,
        "voie_penale_ouverte": voie_penale,
        "civil_uniquement": not voie_penale,
        "alerte_plafond_30k": alerte_plafond_30k,
        "resume": resume,
    }


def calculer_preavis_bct_7j(
    date_presentation: Any,
    cnp_obtenu: bool = False,
    today: Optional[date] = None,
) -> dict[str, Any]:
    """Calcule l'échéance du préavis bancaire BCT de 7 jours ouvrables après présentation
    et lève l'alerte « CNP à réclamer à la banque » une fois le délai expiré."""
    ref_today = today or date.today()
    d_pres = _to_date(date_presentation)
    if d_pres is None:
        return {
            "date_fin_preavis": None,
            "jours_restants": None,
            "est_expire": False,
            "alerte_cnp_a_reclamer": False,
        }
    cur = d_pres
    added = 0
    while added < 7:
        cur += timedelta(days=1)
        if cur.weekday() < 5:  # Lundi–Vendredi (jours ouvrables bancaires BCT)
            added += 1
    jours_rest = (cur - ref_today).days
    est_expire = ref_today > cur
    return {
        "date_fin_preavis": cur,
        "jours_restants": jours_rest,
        "est_expire": est_expire,
        "alerte_cnp_a_reclamer": est_expire and not cnp_obtenu,
    }


def calculer_prescriptions(
    type_titre: str,
    date_ref: Any,
    today: Optional[date] = None,
) -> dict[str, Any]:
    """Calcule les dates légales de prescription tunisiennes :
      - Chèque (depuis date présentation/émission) :
          • Cambiaire : 6 mois (Art. 402 C.com)
          • Pénale    : 3 ans  (Art. 5 CPP)
          • Civile    : 15 ans (Art. 402 COC)
      - Traite (depuis date échéance) :
          • Recours tireur/endosseurs : 1 an  (Art. 335 C.com)
          • Action contre tiré accepteur : 3 ans (Art. 335 C.com)
    """
    ref_today = today or date.today()
    d0 = _to_date(date_ref)
    if d0 is None:
        return {
            "echeances": {},
            "prochaine_label": None,
            "prochaine_date": None,
            "jours_restants": None,
            "alerte_imminente": False,
            "est_prescrit_court": False,
        }

    t_norm = (type_titre or "CHEQUE").strip().upper()
    if t_norm == "TRAITE":
        echeances = {
            "Recours (1 an — Art. 335 C.com)": _add_months(d0, 12),
            "Tiré accepteur (3 ans — Art. 335 C.com)": _add_months(d0, 36),
        }
        court_date = echeances["Recours (1 an — Art. 335 C.com)"]
    else:
        echeances = {
            "Cambiaire (6 mois — Art. 402 C.com)": _add_months(d0, 6),
            "Pénale (3 ans — Art. 5 CPP)": _add_months(d0, 36),
            "Civile (15 ans — Art. 402 COC)": _add_months(d0, 180),
        }
        court_date = echeances["Cambiaire (6 mois — Art. 402 C.com)"]

    # Trouver la prochaine prescription non encore dépassée (ou la plus courte si dépassée)
    futures = [(lbl, dt) for lbl, dt in echeances.items() if dt >= ref_today]
    if futures:
        proch_lbl, proch_dt = min(futures, key=lambda x: x[1])
    else:
        proch_lbl, proch_dt = max(echeances.items(), key=lambda x: x[1])

    j_rest = (proch_dt - ref_today).days
    return {
        "echeances": echeances,
        "prochaine_label": proch_lbl,
        "prochaine_date": proch_dt,
        "jours_restants": j_rest,
        "alerte_imminente": 0 <= j_rest <= 30,
        "est_prescrit_court": ref_today > court_date,
    }


def analyser_alertes_dossier(
    cheques: list[dict[str, Any]],
    traites: list[dict[str, Any]],
    today: Optional[date] = None,
    echeancier: Optional[list[dict[str, Any]]] = None,
) -> list[str]:
    """Synthétise les alertes juridiques proactives (Loi 2024-41, BCT 7j, Prescriptions < 30j, Rupture d'accord) d'un dossier."""
    ref_today = today or date.today()
    alertes: list[str] = []

    if echeancier:
        rup = detecter_rupture_accord(echeancier, today=ref_today)
        if rup["en_rupture"]:
            alertes.append(
                f"🚨 RUPTURE D'ACCORD : {rup['nb_en_retard']} échéance(s) dépassée(s) non réglée(s) "
                f"({rup['montant_en_retard']:,.3f} DT en retard depuis le {rup['premiere_date_retard']}) — "
                "Déchéance du terme / escalade recommandée !"
            )

    for ch in cheques:
        num = normaliser_numero_cheque(ch.get("numero")) or str(ch.get("numero") or "?")
        mnt = float(ch.get("montant") or 0.0)
        cls = classify_motif_rejet(ch.get("motif_rejet"))
        loi = evaluer_regles_loi_2024_41(mnt, ch.get("date_emission"))
        if loi["alerte_plafond_30k"]:
            alertes.append(f"⚠️ Chèque n° {num} ({mnt:,.3f} DT) : dépasse le plafond légal de 30 000 DT (Loi 2024-41).")
        if cls["requires_cnp"]:
            bct = calculer_preavis_bct_7j(ch.get("date_presentation"), bool(ch.get("cnp_obtenu")), today=ref_today)
            if bct["alerte_cnp_a_reclamer"]:
                alertes.append(
                    f"🏦 Chèque n° {num} : préavis BCT 7 j expiré le {bct['date_fin_preavis'].strftime('%d/%m/%Y')} — CNP (ANR) à réclamer à la banque !"
                )
        presc = calculer_prescriptions("CHEQUE", ch.get("date_presentation") or ch.get("date_emission"), today=ref_today)
        if presc["alerte_imminente"]:
            alertes.append(
                f"⏳ Chèque n° {num} : prescription {presc['prochaine_label']} dans {presc['jours_restants']} j ({presc['prochaine_date'].strftime('%d/%m/%Y')})."
            )
        elif presc["est_prescrit_court"]:
            alertes.append(f"🔴 Chèque n° {num} : délai cambiaire (6 mois) expiré — recours civil/pénal à privilégier.")

    for tr in traites:
        num = str(tr.get("numero") or "?")
        presc = calculer_prescriptions("TRAITE", tr.get("date_echeance"), today=ref_today)
        if presc["alerte_imminente"]:
            alertes.append(
                f"⏳ Traite n° {num} : prescription {presc['prochaine_label']} dans {presc['jours_restants']} j ({presc['prochaine_date'].strftime('%d/%m/%Y')})."
            )
        elif presc["jours_restants"] is not None and presc["jours_restants"] < 0:
            alertes.append(
                f"🔴 Traite n° {num} : action contre tiré accepteur (3 ans — Art. 335 C.com) prescrite depuis {abs(presc['jours_restants'])} j !"
            )
        elif presc["est_prescrit_court"]:
            alertes.append(
                f"🟠 Traite n° {num} : délai de recours 1 an (Art. 335 C.com) expiré — recours limité au tiré accepteur (3 ans)."
            )
    return alertes


# =============================================================================
#  PRIORITÉ 2 — WORKFLOW GUIDÉ, INTÉRÊTS BCT (8 %/AN), MULTI-PAIEMENTS & RELANCES
# =============================================================================

TAUX_INTERET_LEGAL_BCT = 0.08  # 8 % / an (taux légal de référence BCT Tunisie)

DEFAULT_WORKFLOW_DELAYS: dict[str, int] = {
    "relance": 3,
    "mdm": 15,
    "amiable_src": 30,
    "judiciaire": 45,
    "contentieux_long": 90,
}

# 6 étapes cliquables du workflow de recouvrement guidé
WORKFLOW_STEPS: list[tuple[str, str, str]] = [
    ("IMPAYE", "1. Impayé", "AMIABLE"),
    ("RELANCE", "2. Relance", "AMIABLE"),
    ("MDM", "3. MDM", "MISE_EN_DEMEURE"),
    ("AMIABLE_SRC", "4. Amiable / SRC", "PROTOCOLE"),
    ("JUDICIAIRE", "5. Judiciaire", "CONTENTIEUX"),
    ("REGLE", "6. Réglé", "RECOUVRE"),
]

_WORKFLOW_ORDER = [s[0] for s in WORKFLOW_STEPS]


def statut_to_workflow_step(
    statut: Optional[str],
    has_relance: bool = False,
) -> str:
    """Convertit un statut de dossier en étape de la barre de workflow guidé."""
    st = (statut or "AMIABLE").strip().upper()
    if st == "RECOUVRE":
        return "REGLE"
    if st in ("CONTENTIEUX", "HUISSIER", "IRRECOUVRABLE"):
        return "JUDICIAIRE"
    if st in ("PROTOCOLE", "RECOUVREMENT_EXTERNE"):
        return "AMIABLE_SRC"
    if st == "MISE_EN_DEMEURE":
        return "MDM"
    return "RELANCE" if has_relance else "IMPAYE"


def advance_workflow_step(
    dossier: Any,
    target_step: str,
    target_statut: Optional[str] = None,
    today: Optional[date] = None,
) -> str:
    """Positionne librement le dossier sur l'étape de workflow choisie (permet de sauter des étapes)."""
    step = (target_step or "").strip().upper()
    step_map = {code: default_st for code, _lbl, default_st in WORKFLOW_STEPS}
    if step not in step_map:
        raise ValueError(f"Étape de workflow inconnue : {target_step}")
    new_statut = (target_statut or "").strip().upper() or step_map[step]
    # Si passage sur AMIABLE_SRC alors que l'intervenant est une SRC, conserver RECOUVREMENT_EXTERNE
    if step == "AMIABLE_SRC" and not target_statut:
        if getattr(dossier, "type_intervenant", None) == "SOCIETE_RECOUVREMENT":
            new_statut = "RECOUVREMENT_EXTERNE"
    dossier.statut = new_statut
    dossier.date_derniere_action = (today or date.today()).isoformat()
    return new_statut


def detecter_rupture_accord(
    echeancier: Optional[list[dict[str, Any]]],
    today: Optional[date] = None,
) -> dict[str, Any]:
    """Détecte automatiquement une rupture d'accord (au moins une échéance dépassée non soldée)."""
    ref_today = today or date.today()
    en_retard: list[dict[str, Any]] = []
    montant_retard = 0.0
    premiere_dt: Optional[date] = None

    for ech in (echeancier or []):
        statut_e = str(ech.get("statut") or "A_PAYER").strip().upper()
        if statut_e in ("PAYE", "ANNULE"):
            continue
        mnt = round(float(ech.get("montant") or 0.0), 3)
        paye = round(float(ech.get("montant_paye") or 0.0), 3)
        reste = round(max(0.0, mnt - paye), 3)
        if reste <= 0.005:
            continue
        dt_e = _to_date(ech.get("date_echeance"))
        if dt_e is not None and dt_e < ref_today:
            en_retard.append({
                "numero": ech.get("numero"),
                "date_echeance": dt_e.isoformat(),
                "montant": mnt,
                "reste": reste,
            })
            montant_retard += reste
            if premiere_dt is None or dt_e < premiere_dt:
                premiere_dt = dt_e

    return {
        "en_rupture": len(en_retard) > 0,
        "nb_en_retard": len(en_retard),
        "montant_en_retard": round(montant_retard, 3),
        "premiere_date_retard": premiere_dt.strftime("%d/%m/%Y") if premiere_dt else None,
        "echeances_en_retard": en_retard,
    }


def get_workflow_recommendation(
    dossier: Any,
    cheques: Optional[list[dict[str, Any]]] = None,
    traites: Optional[list[dict[str, Any]]] = None,
    echeancier: Optional[list[dict[str, Any]]] = None,
    documents: Optional[list[Any]] = None,
    delays: Optional[dict[str, int]] = None,
    today: Optional[date] = None,
) -> dict[str, Any]:
    """Calcule la recommandation automatique de prochaine étape de recouvrement selon :
      - les délais configurables (3 / 15 / 30 / 45 / 90 j),
      - la nature des titres (Chèque CNP vs Papillon, Traite, Facture),
      - l'état de l'accord amiable (détection de rupture d'accord).
    """
    ref_today = today or date.today()
    cfg = dict(DEFAULT_WORKFLOW_DELAYS)
    if delays:
        cfg.update({k: v for k, v in delays.items() if k in cfg})

    statut = str(getattr(dossier, "statut", None) or (dossier.get("statut") if isinstance(dossier, dict) else "AMIABLE")).upper()
    reste = float(
        getattr(dossier, "reste_a_recouvrer", 0.0)
        if not isinstance(dossier, dict)
        else dossier.get("reste_a_recouvrer", 0.0)
    )
    docs_list = list(documents or [])
    has_relance = any(
        str(getattr(d, "type_document", None) or (d.get("type_document") if isinstance(d, dict) else "")).upper()
        in ("RELANCE_AMIABLE", "MISE_EN_DEMEURE", "AVIS_PAPILLON_REJET", "AVIS_REJET_BANQUE")
        for d in docs_list
    )
    current_step = statut_to_workflow_step(statut, has_relance=has_relance)

    # Si soldé ou déjà marqué réglé
    if statut == "RECOUVRE" or reste <= 0.005:
        return {
            "current_step": "REGLE" if statut == "RECOUVRE" else current_step,
            "recommended_step": "REGLE",
            "urgency": "OK",
            "reason": "Créance intégralement soldée — délivrer une attestation de paiement / quittance.",
            "action_label": "Émettre quittance / Attestation",
            "jours_depuis_impaye": 0,
            "rupture_accord": False,
        }

    # Calculer l'ancienneté depuis la date d'impayé la plus ancienne
    dates_ref: list[date] = []
    d_ouv = _to_date(getattr(dossier, "date_ouverture", None) if not isinstance(dossier, dict) else dossier.get("date_ouverture"))
    if d_ouv:
        dates_ref.append(d_ouv)
    for ch in (cheques or []):
        dt = _to_date(ch.get("date_presentation") or ch.get("date_emission"))
        if dt:
            dates_ref.append(dt)
    for tr in (traites or []):
        dt = _to_date(tr.get("date_echeance"))
        if dt:
            dates_ref.append(dt)
    dt_orig = min(dates_ref) if dates_ref else ref_today
    jours = max(0, (ref_today - dt_orig).days)

    # 1. Rupture d'accord → escalade immédiate en Judiciaire
    rup = detecter_rupture_accord(echeancier, today=ref_today)
    if rup["en_rupture"]:
        return {
            "current_step": current_step,
            "recommended_step": "JUDICIAIRE",
            "urgency": "CRITICAL",
            "reason": (
                f"Rupture d'accord ({rup['nb_en_retard']} échéance(s) impayée(s), "
                f"{rup['montant_en_retard']:,.3f} DT) : activer la déchéance du terme et passer au Judiciaire."
            ),
            "action_label": "Passer en Judiciaire (Huissier / Maître)",
            "jours_depuis_impaye": jours,
            "rupture_accord": True,
        }

    # 2. Spécificités Chèques (CNP à réclamer ou Papillon de rejet)
    ch_list = list(cheques or [])
    has_cnp_expire = False
    has_papillon_only = bool(ch_list) and all(
        classify_motif_rejet(c.get("motif_rejet"))["est_vice_forme"] for c in ch_list
    )
    for ch in ch_list:
        cls = classify_motif_rejet(ch.get("motif_rejet"))
        if cls["requires_cnp"]:
            bct = calculer_preavis_bct_7j(ch.get("date_presentation"), bool(ch.get("cnp_obtenu")), today=ref_today)
            if bct["alerte_cnp_a_reclamer"]:
                has_cnp_expire = True

    if has_cnp_expire and current_step in ("IMPAYE", "RELANCE"):
        return {
            "current_step": current_step,
            "recommended_step": "MDM",
            "urgency": "HIGH",
            "reason": "Préavis BCT (7 j ouvrables) expiré sans CNP : réclamer le CNP à la banque et adresser une Mise en Demeure.",
            "action_label": "Réclamer CNP & envoyer MDM",
            "jours_depuis_impaye": jours,
            "rupture_accord": False,
        }

    if has_papillon_only and current_step == "IMPAYE":
        return {
            "current_step": current_step,
            "recommended_step": "RELANCE",
            "urgency": "MEDIUM",
            "reason": "Chèque(s) en Papillon de rejet (vice de forme Art. 410 bis) : envoyer l'Avis de régularisation amiable.",
            "action_label": "Envoyer Avis Papillon de rejet",
            "jours_depuis_impaye": jours,
            "rupture_accord": False,
        }

    # 3. Protocole en cours sans rupture
    if statut == "PROTOCOLE":
        return {
            "current_step": current_step,
            "recommended_step": "AMIABLE_SRC",
            "urgency": "OK",
            "reason": "Protocole d'accord en cours sans retard détecté — suivre les encaissements de l'échéancier.",
            "action_label": "Suivre l'échéancier",
            "jours_depuis_impaye": jours,
            "rupture_accord": False,
        }

    # 4. Escalade selon les seuils de délais configurables (3 / 15 / 30 / 45 / 90 j)
    if jours >= cfg["contentieux_long"]:
        return {
            "current_step": current_step,
            "recommended_step": "JUDICIAIRE",
            "urgency": "CRITICAL",
            "reason": f"Impayé ancien ({jours} j ≥ {cfg['contentieux_long']} j) : procédure judiciaire urgente (Injonction / Maître) avant prescription.",
            "action_label": "Transmettre à Maître / Tribunal",
            "jours_depuis_impaye": jours,
            "rupture_accord": False,
        }
    if jours >= cfg["judiciaire"]:
        return {
            "current_step": current_step,
            "recommended_step": "JUDICIAIRE",
            "urgency": "HIGH",
            "reason": f"Délai de {jours} j (≥ {cfg['judiciaire']} j) dépassé : engager l'Huissier (Protêt / Sommation) ou Maître.",
            "action_label": "Passer en étape Judiciaire",
            "jours_depuis_impaye": jours,
            "rupture_accord": False,
        }
    if jours >= cfg["amiable_src"]:
        return {
            "current_step": current_step,
            "recommended_step": "AMIABLE_SRC",
            "urgency": "MEDIUM",
            "reason": f"Délai de {jours} j (≥ {cfg['amiable_src']} j) : formaliser un Protocole d'accord ou mandater une Société de recouvrement (SRC).",
            "action_label": "Protocole / Mandat SRC",
            "jours_depuis_impaye": jours,
            "rupture_accord": False,
        }
    if jours >= cfg["mdm"]:
        return {
            "current_step": current_step,
            "recommended_step": "MDM",
            "urgency": "MEDIUM",
            "reason": f"Délai de {jours} j (≥ {cfg['mdm']} j) : adresser une Mise en demeure officielle (LRAR).",
            "action_label": "Envoyer Mise en demeure LRAR",
            "jours_depuis_impaye": jours,
            "rupture_accord": False,
        }
    if jours >= cfg["relance"]:
        return {
            "current_step": current_step,
            "recommended_step": "RELANCE",
            "urgency": "LOW",
            "reason": f"Délai de {jours} j (≥ {cfg['relance']} j) : effectuer une relance amiable (WhatsApp / SMS / téléphone).",
            "action_label": "Envoyer relance WhatsApp / SMS",
            "jours_depuis_impaye": jours,
            "rupture_accord": False,
        }
    return {
        "current_step": current_step,
        "recommended_step": "IMPAYE",
        "urgency": "OK",
        "reason": f"Impayé récent ({jours} j < {cfg['relance']} j) : en attente du délai de première relance.",
        "action_label": "Surveiller / Préparer relance",
        "jours_depuis_impaye": jours,
        "rupture_accord": False,
    }


def calculer_interets_legaux_bct(
    montant: float,
    date_depart: Any,
    date_fin: Any = None,
    taux_annuel: float = TAUX_INTERET_LEGAL_BCT,
) -> dict[str, Any]:
    """Calcule les intérêts légaux tunisiens (8 %/an BCT par défaut) prorata temporis (base 365 j)."""
    mnt = round(max(0.0, montant or 0.0), 3)
    d0 = _to_date(date_depart)
    d1 = _to_date(date_fin) or date.today()
    if d0 is None or d1 <= d0 or mnt <= 0.0:
        return {
            "principal": mnt,
            "jours_retard": 0,
            "taux_annuel": taux_annuel,
            "interets": 0.0,
        }
    jours = (d1 - d0).days
    interets = round(mnt * taux_annuel * (jours / 365.0), 3)
    return {
        "principal": mnt,
        "jours_retard": jours,
        "taux_annuel": taux_annuel,
        "interets": interets,
    }


def synthetiser_paiements(paiements: Optional[list[dict[str, Any]]]) -> dict[str, Any]:
    """Agrège les paiements actifs (non annulés) et les remises accordées d'un dossier."""
    tot_pr = 0.0
    tot_int = 0.0
    tot_fr = 0.0
    rem_pr = 0.0
    rem_int = 0.0
    nb_actifs = 0
    nb_annules = 0
    par_titre: dict[str, float] = {}

    for p in (paiements or []):
        if bool(p.get("annule")):
            nb_annules += 1
            continue
        nb_actifs += 1
        mp = round(max(0.0, float(p.get("montant_principal") or 0.0)), 3)
        mi = round(max(0.0, float(p.get("montant_interets") or 0.0)), 3)
        mf = round(max(0.0, float(p.get("montant_frais") or 0.0)), 3)
        rp = round(max(0.0, float(p.get("remise_principal") or 0.0)), 3)
        ri = round(max(0.0, float(p.get("remise_interets") or 0.0)), 3)
        tot_pr += mp
        tot_int += mi
        tot_fr += mf
        rem_pr += rp
        rem_int += ri
        tref = str(p.get("titre_ref") or "").strip()
        if tref:
            par_titre[tref] = round(par_titre.get(tref, 0.0) + mp + mi + mf, 3)

    total_recouvre = round(tot_pr + tot_int + tot_fr, 3)
    total_remises = round(rem_pr + rem_int, 3)
    return {
        "total_principal_paye": round(tot_pr, 3),
        "total_interets_payes": round(tot_int, 3),
        "total_frais_payes": round(tot_fr, 3),
        "total_recouvre": total_recouvre,
        "remise_principal": round(rem_pr, 3),
        "remise_interets": round(rem_int, 3),
        "total_remises": total_remises,
        "nb_actifs": nb_actifs,
        "nb_annules": nb_annules,
        "par_titre": par_titre,
    }


def annuler_reglement_titre(
    paiements: list[dict[str, Any]],
    paiement_id: str,
    motif: str = "",
    today: Optional[date] = None,
) -> tuple[list[dict[str, Any]], dict[str, Any], bool]:
    """Annule un règlement spécifique (titre par titre) tout en conservant sa trace d'audit."""
    updated = [dict(p) for p in (paiements or [])]
    found = False
    for p in updated:
        if str(p.get("id") or "") == paiement_id and not bool(p.get("annule")):
            p["annule"] = True
            p["date_annulation"] = (today or date.today()).isoformat()
            p["motif_annulation"] = (motif or "Annulation règlement").strip()
            found = True
            break
    return updated, synthetiser_paiements(updated), found


def generer_echeancier_structure(
    montant_total: float,
    nb_echeances: int,
    date_debut: Optional[date] = None,
    intervalle_mois: int = 1,
) -> list[dict[str, Any]]:
    """Génère un échéancier structuré en N échéances égales (dernier terme ajusté au millime)."""
    tot = round(max(0.0, montant_total or 0.0), 3)
    n = max(1, nb_echeances or 1)
    d0 = date_debut or date.today()
    step_m = max(1, intervalle_mois or 1)
    part = round(tot / n, 3)
    cum = 0.0
    out: list[dict[str, Any]] = []
    for i in range(1, n + 1):
        mt = round(tot - cum, 3) if i == n else part
        cum = round(cum + mt, 3)
        dt = _add_months(d0, i * step_m)
        out.append({
            "id": f"ECH-{i:02d}",
            "numero": i,
            "date_echeance": dt.isoformat(),
            "montant": mt,
            "montant_paye": 0.0,
            "statut": "A_PAYER",
            "notes": "",
        })
    return out


def calculer_decompte_complet_dossier(
    principal_dossier: float,
    frais_dossier: float = 0.0,
    date_ouverture: Any = None,
    cheques: Optional[list[dict[str, Any]]] = None,
    traites: Optional[list[dict[str, Any]]] = None,
    factures: Optional[list[Any]] = None,
    paiements: Optional[list[dict[str, Any]]] = None,
    taux_annuel: float = TAUX_INTERET_LEGAL_BCT,
    today: Optional[date] = None,
    recouvre_dossier: float = 0.0,
    remises_dossier: float = 0.0,
    inclure_factures_si_titres: bool = False,
) -> dict[str, Any]:
    """Calcule le décompte complet titre par titre (principal + intérêts BCT 8 %/an + frais bancaires + frais protêt/huissier - paiements - remises).
    Évite le double comptage : si des chèques ou traites sont présents, les factures ne sont pas additionnées en doublon sauf si `inclure_factures_si_titres=True`."""
    ref_today = today or date.today()
    lignes: list[dict[str, Any]] = []
    tot_principal_titres = 0.0
    tot_interets = 0.0
    tot_frais_bancaires = 0.0
    tot_frais_protet = 0.0

    for ch in (cheques or []):
        mnt = round(max(0.0, float(ch.get("montant") or 0.0)), 3)
        d_ref = ch.get("date_presentation") or ch.get("date_emission") or date_ouverture
        calc = calculer_interets_legaux_bct(mnt, d_ref, date_fin=ref_today, taux_annuel=taux_annuel)
        fb = round(max(0.0, float(ch.get("frais_bancaires") or ch.get("frais_rejet") or 0.0)), 3)
        fp = round(max(0.0, float(ch.get("frais_huissier") or ch.get("frais_protet") or 0.0)), 3)
        tot_principal_titres += mnt
        tot_interets += calc["interets"]
        tot_frais_bancaires += fb
        tot_frais_protet += fp
        lignes.append({
            "type": "Chèque",
            "reference": normaliser_numero_cheque(ch.get("numero")) or str(ch.get("numero") or "—"),
            "date_depart": str(d_ref or "—"),
            "jours": calc["jours_retard"],
            "principal": mnt,
            "interets": calc["interets"],
            "frais_bancaires": fb,
            "frais_protet": fp,
            "total_ligne": round(mnt + calc["interets"] + fb + fp, 3),
        })

    for tr in (traites or []):
        mnt = round(max(0.0, float(tr.get("montant") or 0.0)), 3)
        d_ref = tr.get("date_echeance") or date_ouverture
        calc = calculer_interets_legaux_bct(mnt, d_ref, date_fin=ref_today, taux_annuel=taux_annuel)
        fb = round(max(0.0, float(tr.get("frais_rejet") or tr.get("frais_bancaires") or 0.0)), 3)
        fp = round(max(0.0, float(tr.get("frais_protet") or tr.get("frais_huissier") or 0.0)), 3)
        tot_principal_titres += mnt
        tot_interets += calc["interets"]
        tot_frais_bancaires += fb
        tot_frais_protet += fp
        lignes.append({
            "type": "Traite",
            "reference": str(tr.get("numero") or "—"),
            "date_depart": str(d_ref or "—"),
            "jours": calc["jours_retard"],
            "principal": mnt,
            "interets": calc["interets"],
            "frais_bancaires": fb,
            "frais_protet": fp,
            "total_ligne": round(mnt + calc["interets"] + fb + fp, 3),
        })

    has_titres_cambiaires = bool(cheques) or bool(traites)
    for fv in (factures or []):
        if has_titres_cambiaires and not inclure_factures_si_titres:
            break
        if isinstance(fv, dict):
            mnt = round(max(0.0, float(fv.get("reste") or fv.get("ttc") or 0.0)), 3)
            d_ref = fv.get("date_facture") or fv.get("date") or date_ouverture
            ref_f = str(fv.get("numero") or "—")
        else:
            ttc = abs(float(getattr(fv, "total_ttc", 0.0) or 0.0))
            paye = abs(float(getattr(fv, "montant_paye", 0.0) or 0.0))
            mnt = round(max(0.0, ttc - paye), 3)
            d_ref = getattr(fv, "date_facture", None) or date_ouverture
            ref_f = str(getattr(fv, "facture_numero", None) or f"#{getattr(fv, 'id', '')}")
        if mnt <= 0.005:
            continue
        calc = calculer_interets_legaux_bct(mnt, d_ref, date_fin=ref_today, taux_annuel=taux_annuel)
        tot_principal_titres += mnt
        tot_interets += calc["interets"]
        lignes.append({
            "type": "Facture",
            "reference": ref_f,
            "date_depart": d_ref.isoformat() if isinstance(d_ref, date) else str(d_ref or "—"),
            "jours": calc["jours_retard"],
            "principal": mnt,
            "interets": calc["interets"],
            "frais_bancaires": 0.0,
            "frais_protet": 0.0,
            "total_ligne": round(mnt + calc["interets"], 3),
        })

    # Fallback si aucun titre détaillé : calcul sur le principal global depuis la date d'ouverture
    if not lignes and (principal_dossier or 0.0) > 0.0:
        mnt = round(principal_dossier or 0.0, 3)
        calc = calculer_interets_legaux_bct(mnt, date_ouverture, date_fin=ref_today, taux_annuel=taux_annuel)
        tot_principal_titres = mnt
        tot_interets = calc["interets"]
        lignes.append({
            "type": "Créance globale",
            "reference": "Principal",
            "date_depart": str(date_ouverture or "—"),
            "jours": calc["jours_retard"],
            "principal": mnt,
            "interets": calc["interets"],
            "frais_bancaires": 0.0,
            "frais_protet": 0.0,
            "total_ligne": round(mnt + calc["interets"], 3),
        })

    principal_ret = round(max(principal_dossier or 0.0, tot_principal_titres), 3)
    frais_total = round(max(frais_dossier or 0.0, tot_frais_bancaires + tot_frais_protet), 3)
    synt_p = synthetiser_paiements(paiements)
    tot_rec_eff = synt_p["total_recouvre"] if paiements else round(max(0.0, recouvre_dossier or 0.0), 3)
    tot_rem_eff = synt_p["total_remises"] if paiements else round(max(0.0, remises_dossier or 0.0), 3)
    total_du_brut = round(principal_ret + round(tot_interets, 3) + frais_total, 3)
    reste_net = round(max(0.0, total_du_brut - tot_rec_eff - tot_rem_eff), 3)

    return {
        "taux_annuel": taux_annuel,
        "date_arrete": ref_today.isoformat(),
        "lignes": lignes,
        "principal": principal_ret,
        "interets_bct": round(tot_interets, 3),
        "frais_bancaires": round(tot_frais_bancaires, 3),
        "frais_protet_huissier": round(tot_frais_protet, 3),
        "frais_total": frais_total,
        "total_du_brut": total_du_brut,
        "total_recouvre": tot_rec_eff,
        "total_remises": tot_rem_eff,
        "reste_net_a_payer": reste_net,
    }


def build_relance_message(
    societe_nom: str,
    debiteur_nom: str,
    reference: str,
    reste_du: float,
    titres_resume: str = "",
    langue: str = "FR",
    canal: str = "WHATSAPP",
    date_echeance: Optional[str] = None,
    telephone_societe: str = "",
    rib_societe: str = "",
) -> str:
    """Construit un message de relance pré-rempli (WhatsApp ou SMS) en FR, AR ou BILINGUE."""
    soc = (societe_nom or "Notre Société").strip()
    deb = (debiteur_nom or "Madame, Monsieur").strip()
    ref = (reference or "").strip()
    mnt_str = f"{(reste_du or 0.0):,.3f} DT".replace(",", " ")
    lang = (langue or "FR").strip().upper()
    is_sms = (canal or "WHATSAPP").strip().upper() == "SMS"
    ech_fr = f" avant le {date_echeance}" if date_echeance else " dans les meilleurs délais"
    ech_ar = f" قبل تاريخ {date_echeance}" if date_echeance else " في أقرب الآجال"

    if is_sms:
        msg_fr = (
            f"[{soc}] Rappel impayé ({ref}) : solde dû {mnt_str}. "
            f"Merci de régulariser{ech_fr} pour éviter toute procédure."
        )
        msg_ar = (
            f"[{soc}] تذكير بدين غير مستخلص ({ref}): المبلغ المتبقي {mnt_str}. "
            f"يرجى التسوية{ech_ar} تفادياً للإجراءات القانونية."
        )
    else:
        details_fr = f"\n• Détail des titres : {titres_resume}" if titres_resume else ""
        rib_fr = f"\n• RIB pour virement : {rib_societe}" if rib_societe else ""
        tel_fr = f"\n• Contact : {telephone_societe}" if telephone_societe else ""
        msg_fr = (
            f"Bonjour {deb},\n\n"
            f"Sauf erreur ou omission de notre part, votre dossier de recouvrement n° *{ref}* "
            f"auprès de *{soc}* présente un solde impayé de *{mnt_str}*.{details_fr}\n\n"
            f"Nous vous remercions de bien vouloir procéder à la régularisation{ech_fr} "
            f"afin d'éviter le transfert du dossier au contentieux.{rib_fr}{tel_fr}\n\n"
            f"Cordialement,\nService Recouvrement — {soc}"
        )

        details_ar = f"\n• تفاصيل السندات: {titres_resume}" if titres_resume else ""
        rib_ar = f"\n• رقم الحساب البنكي (RIB): {rib_societe}" if rib_societe else ""
        tel_ar = f"\n• الهاتف: {telephone_societe}" if telephone_societe else ""
        msg_ar = (
            f"السلام عليكم {deb}،\n\n"
            f"نذكركم بأن ملف الاستخلاص عدد *{ref}* لدى *{soc}* يسجل مبلغاً متبقياً غير مستخلص قدره *{mnt_str}*.{details_ar}\n\n"
            f"الرجاء التفضل بتسوية الوضعية{ech_ar} تفادياً لإحالة الملف على النزاعات والإجراءات القانونية.{rib_ar}{tel_ar}\n\n"
            f"مع فائق الاحترام،\nمصلحة الاستخلاص — {soc}"
        )

    if lang == "AR":
        return msg_ar
    if lang == "BILINGUE":
        return f"{msg_fr}\n\n{'—' * 28}\n\n{msg_ar}"
    return msg_fr


def build_whatsapp_url(telephone: str, message: str) -> str:
    """Construit une URL `https://wa.me/...` propre avec préfixe Tunisie +216 si numéro local à 8 chiffres."""
    from urllib.parse import quote
    digits = re.sub(r"\D", "", telephone or "")
    if len(digits) == 8:
        digits = "216" + digits
    elif digits.startswith("00"):
        digits = digits[2:]
    encoded = quote(message or "")
    return f"https://wa.me/{digits}?text={encoded}" if digits else f"https://wa.me/?text={encoded}"


def montant_en_lettres_ar(val: float) -> str:
    """Convertit un montant en Dinars Tunisiens (3 décimales) en toutes lettres en arabe."""
    v = round(abs(val or 0.0), 3)
    dinars = int(v)
    millimes = round((v - dinars) * 1000)
    if millimes >= 1000:
        dinars += 1
        millimes = 0

    unites = ["", "واحد", "اثنان", "ثلاثة", "أربعة", "خمسة", "ستة", "سبعة", "ثمانية", "تسعة"]
    dizaines = ["", "عشرة", "عشرون", "ثلاثون", "أربعون", "خمسون", "ستون", "سبعون", "ثمانون", "تسعون"]
    onze_19 = [
        "عشرة", "أحد عشر", "اثنا عشر", "ثلاثة عشر", "أربعة عشر",
        "خمسة عشر", "ستة عشر", "سبعة عشر", "ثمانية عشر", "تسعة عشر",
    ]
    centaines = ["", "مائة", "مائتان", "ثلاثمائة", "أربعمائة", "خمسمائة", "ستمائة", "سبعمائة", "ثمانمائة", "تسعمائة"]

    def _under_1000(n: int) -> str:
        parts: list[str] = []
        c = n // 100
        r = n % 100
        if c:
            parts.append(centaines[c])
        if r:
            if r < 10:
                parts.append(unites[r])
            elif 10 <= r < 20:
                parts.append(onze_19[r - 10])
            else:
                u = r % 10
                d = r // 10
                if u:
                    parts.append(f"{unites[u]} و{dizaines[d]}")
                else:
                    parts.append(dizaines[d])
        return " و".join(parts)

    def _int_to_ar(n: int) -> str:
        if n == 0:
            return "صفر"
        parts: list[str] = []
        millions = n // 1_000_000
        rem = n % 1_000_000
        milliers = rem // 1000
        reste = rem % 1000

        if millions:
            if millions == 1:
                parts.append("مليون")
            elif millions == 2:
                parts.append("مليونان")
            elif 3 <= millions <= 10:
                parts.append(f"{_under_1000(millions)} ملايين")
            else:
                parts.append(f"{_under_1000(millions)} مليون")

        if milliers:
            if milliers == 1:
                parts.append("ألف")
            elif milliers == 2:
                parts.append("ألفان")
            elif 3 <= milliers <= 10:
                parts.append(f"{_under_1000(milliers)} آلاف")
            else:
                parts.append(f"{_under_1000(milliers)} ألف")

        if reste:
            parts.append(_under_1000(reste))
        return " و".join(parts)

    if dinars == 2:
        res = "ديناران تونسيان"
    else:
        d_txt = _int_to_ar(dinars)
        mod100 = dinars % 100
        if dinars in (0, 1) or (dinars >= 100 and mod100 == 0):
            unit_d = "دينار تونسي"
        elif 3 <= mod100 <= 10:
            unit_d = "دنانير تونسية"
        else:
            unit_d = "ديناراً تونسياً"
        res = f"{d_txt} {unit_d}"
    if millimes > 0:
        m_mod100 = millimes % 100
        if millimes == 1:
            res += " ومليم واحد"
        elif millimes == 2:
            res += " ومليمان"
        elif 3 <= m_mod100 <= 10:
            res += f" و{_int_to_ar(millimes)} مليمات"
        else:
            res += f" و{_int_to_ar(millimes)} مليماً"
    return res


# =============================================================================
#  PRIORITÉ 3 — DASHBOARD KPI, INVENTAIRE PHYSIQUE, ANTI-DOUBLON & AUDIT 1 CLIC
# =============================================================================

def _safe_json_loads(raw: Any, default: Any) -> Any:
    import json
    if raw is None:
        return default
    if isinstance(raw, (list, dict)):
        return raw
    try:
        val = json.loads(str(raw) or "")
        return val if isinstance(val, type(default)) else default
    except Exception:
        return default


def _norm_key_text(val: Any) -> str:
    return re.sub(r"\s+", " ", str(val or "").strip().lower())


def detecter_sorties_en_retard(
    suivi_physique: Optional[dict[str, Any]],
    seuil_jours: int = 3,
    today: Optional[date] = None,
) -> list[dict[str, Any]]:
    """Retourne les mouvements de sortie pour signature certificat non retournés depuis ≥ `seuil_jours` jours."""
    ref_today = today or date.today()
    mvts = (suivi_physique or {}).get("mouvements") or []
    retards: list[dict[str, Any]] = []
    for m in mvts:
        if m.get("date_retour"):
            continue
        d_sortie = _to_date(m.get("date_sortie"))
        if d_sortie is None:
            continue
        jours = (ref_today - d_sortie).days
        if jours >= seuil_jours:
            retards.append({
                "id": m.get("id"),
                "titre_ref": m.get("titre_ref") or "Dossier",
                "porteur": m.get("porteur") or "Non précisé",
                "motif": m.get("motif") or "Signature certificat",
                "date_sortie": d_sortie.isoformat(),
                "jours_dehors": jours,
            })
    return retards


def verifier_doublon_titre(
    dossiers_existants: list[Any],
    numero: Any,
    banque: Any,
    debiteur: Any,
    exclude_dossier_id: Optional[int] = None,
    type_titre: str = "CHEQUE",
) -> list[dict[str, Any]]:
    """Contrôle anti-doublon strict sur `(N° titre normalisé + Banque normalisée + Débiteur normalisé)`."""
    t_norm = (type_titre or "CHEQUE").strip().upper()
    num_cible = normaliser_numero_cheque(numero) if t_norm == "CHEQUE" else _norm_key_text(numero)
    bq_cible = _norm_key_text(banque)
    deb_cible = _norm_key_text(debiteur)
    if not num_cible:
        return []

    doublons: list[dict[str, Any]] = []
    for d in (dossiers_existants or []):
        did = getattr(d, "id", None) if not isinstance(d, dict) else d.get("id")
        if exclude_dossier_id is not None and did is not None and int(did) == exclude_dossier_id:
            continue
        d_deb = _norm_key_text(getattr(d, "debiteur_nom", None) if not isinstance(d, dict) else d.get("debiteur_nom"))
        if deb_cible and d_deb and d_deb != deb_cible:
            continue
        d_ref = str(getattr(d, "reference", None) if not isinstance(d, dict) else d.get("reference") or "")

        field = "cheques_impayes_json" if t_norm == "CHEQUE" else "traites_impayees_json"
        raw_items = getattr(d, field, None) if not isinstance(d, dict) else d.get(field)
        items = _safe_json_loads(raw_items, [])
        for it in items:
            it_num = normaliser_numero_cheque(it.get("numero")) if t_norm == "CHEQUE" else _norm_key_text(it.get("numero"))
            it_bq = _norm_key_text(it.get("banque"))
            if it_num == num_cible and (not bq_cible or not it_bq or it_bq == bq_cible):
                doublons.append({
                    "dossier_id": did,
                    "reference": d_ref,
                    "debiteur": str(getattr(d, "debiteur_nom", None) if not isinstance(d, dict) else d.get("debiteur_nom") or ""),
                    "numero": it_num,
                    "banque": str(it.get("banque") or ""),
                    "type_titre": t_norm,
                })
    return doublons


def effectuer_inventaire_boite(
    dossiers: list[Any],
    boite_cible: str,
    numeros_scannes: list[str],
) -> dict[str, Any]:
    """Compare une liste de numéros pointés (7 chiffres ou réf. traite) aux titres attendus dans `boite_cible`.
    Classe chaque titre en : `presents`, `manquants`, `mal_classes`, `inconnus` (supporte les homonymes multi-banques)."""
    boite_norm = _norm_key_text(boite_cible)
    # Indexer tous les titres connus par numéro normalisé (listes pour éviter toute collision multi-banques)
    index_titres: dict[str, list[dict[str, Any]]] = {}
    attendus_boite: dict[str, list[dict[str, Any]]] = {}

    for d in (dossiers or []):
        did = getattr(d, "id", None) if not isinstance(d, dict) else d.get("id")
        d_ref = str(getattr(d, "reference", None) if not isinstance(d, dict) else d.get("reference") or "")
        d_deb = str(getattr(d, "debiteur_nom", None) if not isinstance(d, dict) else d.get("debiteur_nom") or "")
        suivi = _safe_json_loads(
            getattr(d, "suivi_physique_json", None) if not isinstance(d, dict) else d.get("suivi_physique_json"),
            {},
        )
        d_boite = str(suivi.get("boite_archive") or "").strip()
        d_empl = str(suivi.get("emplacement") or "").strip()

        for field, t_type in (("cheques_impayes_json", "CHEQUE"), ("traites_impayees_json", "TRAITE")):
            raw_l = getattr(d, field, None) if not isinstance(d, dict) else d.get(field)
            for idx_it, it in enumerate(_safe_json_loads(raw_l, [])):
                raw_num = str(it.get("numero") or "").strip()
                if not raw_num:
                    continue
                key = normaliser_numero_cheque(raw_num) if t_type == "CHEQUE" else raw_num.upper()
                b_it = str(it.get("boite_archive") or d_boite).strip()
                e_it = str(it.get("emplacement") or d_empl).strip()
                entry = {
                    "dossier_id": did,
                    "reference": d_ref,
                    "debiteur": d_deb,
                    "type_titre": t_type,
                    "index_titre": idx_it,
                    "numero": key,
                    "banque": str(it.get("banque") or ""),
                    "montant": round(float(it.get("montant") or 0.0), 3),
                    "boite_actuelle": b_it,
                    "emplacement_actuel": e_it,
                }
                index_titres.setdefault(key, []).append(entry)
                if _norm_key_text(b_it) == boite_norm and boite_norm:
                    attendus_boite.setdefault(key, []).append(entry)

    scannes_norm: list[str] = []
    seen_scan: set[str] = set()
    for raw in (numeros_scannes or []):
        s = (raw or "").strip()
        if not s:
            continue
        k = normaliser_numero_cheque(s) if re.fullmatch(r"\d{1,12}", re.sub(r"[\s-]", "", s)) else s.upper()
        if k and k not in seen_scan:
            seen_scan.add(k)
            scannes_norm.append(k)

    presents: list[dict[str, Any]] = []
    mal_classes: list[dict[str, Any]] = []
    inconnus: list[str] = []

    for k in scannes_norm:
        if k in attendus_boite:
            presents.extend(attendus_boite[k])
        elif k in index_titres:
            mal_classes.extend(index_titres[k])
        else:
            inconnus.append(k)

    manquants: list[dict[str, Any]] = []
    for k, lst_e in attendus_boite.items():
        if k not in seen_scan:
            manquants.extend(lst_e)

    nb_attendus = sum(len(v) for v in attendus_boite.values())
    return {
        "boite_cible": boite_cible.strip(),
        "nb_attendus": nb_attendus,
        "nb_scannes": len(scannes_norm),
        "presents": presents,
        "manquants": manquants,
        "mal_classes": mal_classes,
        "inconnus": inconnus,
    }


def calculer_dashboard_recouvrement(
    dossiers: list[Any],
    today: Optional[date] = None,
    seuil_sortie_j: int = 3,
) -> dict[str, Any]:
    """Calcule les KPI globaux, l'encours Interne vs SRC, les encaissements des 6 derniers mois et les alertes proactives."""
    ref_today = today or date.today()
    nb_total = len(dossiers or [])
    nb_actifs = 0
    nb_soldes = 0
    encours_interne = 0.0
    encours_src = 0.0
    encours_judiciaire = 0.0
    total_du = 0.0
    total_recouvre = 0.0
    reste_total = 0.0
    alertes_globales: list[str] = []

    # Préparer les 6 derniers mois (ordre chronologique)
    mois_keys: list[str] = []
    cur_y, cur_m = ref_today.year, ref_today.month
    for offset in range(5, -1, -1):
        m = cur_m - offset
        y = cur_y
        while m <= 0:
            m += 12
            y -= 1
        mois_keys.append(f"{y:04d}-{m:02d}")
    enc_par_mois: dict[str, float] = {k: 0.0 for k in mois_keys}

    for d in (dossiers or []):
        statut = str(getattr(d, "statut", None) or "AMIABLE").upper()
        t_int = str(getattr(d, "type_intervenant", None) or "INTERNE").upper()
        ref = str(getattr(d, "reference", None) or "")
        du = float(getattr(d, "montant_total_du", 0.0) or 0.0)
        rec = float(getattr(d, "montant_recouvre", 0.0) or 0.0)
        reste = float(getattr(d, "reste_a_recouvrer", 0.0) or 0.0)

        total_du += du
        total_recouvre += rec
        reste_total += reste

        if statut == "RECOUVRE":
            nb_soldes += 1
        elif statut != "IRRECOUVRABLE":
            nb_actifs += 1
            if t_int in ("HUISSIER", "AVOCAT") or statut in ("HUISSIER", "CONTENTIEUX"):
                encours_judiciaire += reste
            elif t_int == "SOCIETE_RECOUVREMENT" or statut == "RECOUVREMENT_EXTERNE":
                encours_src += reste
            else:
                encours_interne += reste

        # Encaissements mensuels (6 derniers mois) depuis paiements_json
        paiements = _safe_json_loads(getattr(d, "paiements_json", None), [])
        for p in paiements:
            if bool(p.get("annule")):
                continue
            dt_p = str(p.get("date_paiement") or "")[:7]
            if dt_p in enc_par_mois:
                mnt_p = (
                    float(p.get("montant_principal") or 0.0)
                    + float(p.get("montant_interets") or 0.0)
                    + float(p.get("montant_frais") or 0.0)
                )
                enc_par_mois[dt_p] = round(enc_par_mois[dt_p] + mnt_p, 3)

        # Alertes proactives par dossier
        cheques = _safe_json_loads(getattr(d, "cheques_impayes_json", None), [])
        traites = _safe_json_loads(getattr(d, "traites_impayees_json", None), [])
        ech = _safe_json_loads(getattr(d, "echeancier_json", None), [])
        suivi = _safe_json_loads(getattr(d, "suivi_physique_json", None), {})

        for al in analyser_alertes_dossier(cheques, traites, today=ref_today, echeancier=ech):
            alertes_globales.append(f"[{ref}] {al}")

        # ARP non encaissées (chèques avec arp_ref mais statut != PAYE / REGLE)
        for ch in cheques:
            arp = str(ch.get("arp_ref") or "").strip()
            st_ch = str(ch.get("statut_cheque") or "IMPAYE").upper()
            if arp and st_ch not in ("PAYE", "REGLE", "ENCAISSE"):
                alertes_globales.append(
                    f"[{ref}] 🏛️ Chèque n° {normaliser_numero_cheque(ch.get('numero'))} : ARP ({arp}) enregistrée mais non encore encaissée."
                )

        # Sorties signature en retard ≥ seuil_sortie_j
        for ret in detecter_sorties_en_retard(suivi, seuil_jours=seuil_sortie_j, today=ref_today):
            alertes_globales.append(
                f"[{ref}] 📤 Sortie signature en retard ({ret['jours_dehors']} j) : {ret['titre_ref']} chez {ret['porteur']}."
            )

    taux_rec = round((total_recouvre / total_du) * 100.0, 1) if total_du > 0.005 else 0.0
    enc_list = [
        {"mois": k, "label": f"{k[5:7]}/{k[0:4]}", "montant": round(enc_par_mois[k], 3)}
        for k in mois_keys
    ]
    return {
        "nb_total": nb_total,
        "nb_actifs": nb_actifs,
        "nb_soldes": nb_soldes,
        "encours_interne": round(encours_interne, 3),
        "encours_src": round(encours_src, 3),
        "encours_judiciaire": round(encours_judiciaire, 3),
        "total_du": round(total_du, 3),
        "total_recouvre": round(total_recouvre, 3),
        "reste_total": round(reste_total, 3),
        "taux_recouvrement_pct": taux_rec,
        "encaissements_6_mois": enc_list,
        "alertes_globales": alertes_globales,
    }


def auditer_coherence_recouvrement(
    dossiers: list[Any],
    today: Optional[date] = None,
    seuil_sortie_j: int = 3,
) -> dict[str, Any]:
    """Audit de cohérence en 1 clic : statuts ↔ soldes, écarts paiements, doublons stricts, sorties retard, ruptures."""
    ref_today = today or date.today()
    anomalies: list[dict[str, Any]] = []
    seen_titres: dict[tuple[str, str, str, str], str] = {}

    for d in (dossiers or []):
        did = getattr(d, "id", None)
        ref = str(getattr(d, "reference", None) or f"#{did}")
        statut = str(getattr(d, "statut", None) or "AMIABLE").upper()
        deb_norm = _norm_key_text(getattr(d, "debiteur_nom", None))
        total_du = float(getattr(d, "montant_total_du", 0.0) or 0.0)
        rec = float(getattr(d, "montant_recouvre", 0.0) or 0.0)
        rem = float(getattr(d, "remises_accordees", 0.0) or 0.0)
        reste = float(getattr(d, "reste_a_recouvrer", 0.0) or 0.0)

        # 1. Cohérence statut ↔ solde
        if statut == "RECOUVRE" and reste > 0.005:
            anomalies.append({
                "severity": "HIGH",
                "code": "STATUT_SOLDE_INCOHERENT",
                "dossier_id": did,
                "reference": ref,
                "message": f"Dossier marqué RECOUVRE alors que le reste dû est de {reste:,.3f} DT.",
                "auto_fixable": True,
            })
        elif statut not in ("RECOUVRE", "IRRECOUVRABLE") and total_du > 0.005 and reste <= 0.005:
            anomalies.append({
                "severity": "MEDIUM",
                "code": "SOLDE_NUL_NON_CLOTURE",
                "dossier_id": did,
                "reference": ref,
                "message": f"Solde intégralement réglé (0,000 DT) mais statut encore « {statut} ».",
                "auto_fixable": True,
            })

        # 2. Cohérence paiements_json ↔ montant_recouvre / remises_accordees
        paiements = _safe_json_loads(getattr(d, "paiements_json", None), [])
        if paiements:
            synt = synthetiser_paiements(paiements)
            if abs(synt["total_recouvre"] - rec) > 0.005 or abs(synt["total_remises"] - rem) > 0.005:
                anomalies.append({
                    "severity": "HIGH",
                    "code": "ECART_PAIEMENTS",
                    "dossier_id": did,
                    "reference": ref,
                    "message": (
                        f"Écart paiements : total journalisé = {synt['total_recouvre']:,.3f} DT "
                        f"(remises {synt['total_remises']:,.3f} DT) vs dossier = {rec:,.3f} DT "
                        f"(remises {rem:,.3f} DT)."
                    ),
                    "auto_fixable": True,
                })

        # 3. Doublons stricts (N° titre + Banque + Débiteur)
        for field, t_type in (("cheques_impayes_json", "CHEQUE"), ("traites_impayees_json", "TRAITE")):
            for it in _safe_json_loads(getattr(d, field, None), []):
                num_k = normaliser_numero_cheque(it.get("numero")) if t_type == "CHEQUE" else _norm_key_text(it.get("numero"))
                bq_k = _norm_key_text(it.get("banque"))
                if not num_k:
                    continue
                sig = (t_type, num_k, bq_k, deb_norm)
                if sig in seen_titres:
                    anomalies.append({
                        "severity": "CRITICAL",
                        "code": "DOUBLON_TITRE",
                        "dossier_id": did,
                        "reference": ref,
                        "message": f"Doublon strict détecté : {t_type} n° {num_k} ({it.get('banque') or '—'}) déjà présent dans {seen_titres[sig]}.",
                        "auto_fixable": False,
                    })
                else:
                    seen_titres[sig] = ref

        # 4. Sorties signature en retard ≥ seuil_sortie_j
        suivi = _safe_json_loads(getattr(d, "suivi_physique_json", None), {})
        for ret in detecter_sorties_en_retard(suivi, seuil_jours=seuil_sortie_j, today=ref_today):
            anomalies.append({
                "severity": "MEDIUM",
                "code": "SORTIE_SIGNATURE_RETARD",
                "dossier_id": did,
                "reference": ref,
                "message": f"Titre « {ret['titre_ref']} » sorti chez {ret['porteur']} depuis {ret['jours_dehors']} j (≥ 3 j).",
                "auto_fixable": False,
            })

        # 5. Rupture d'accord non escaladée
        ech = _safe_json_loads(getattr(d, "echeancier_json", None), [])
        rup = detecter_rupture_accord(ech, today=ref_today)
        if rup["en_rupture"] and statut in ("AMIABLE", "PROTOCOLE"):
            anomalies.append({
                "severity": "HIGH",
                "code": "RUPTURE_ACCORD_NON_ESCALADEE",
                "dossier_id": did,
                "reference": ref,
                "message": f"Rupture d'accord ({rup['nb_en_retard']} échéance(s), {rup['montant_en_retard']:,.3f} DT) encore en statut {statut}.",
                "auto_fixable": False,
            })

    nb_dos = max(1, len(dossiers or []))
    malus = sum(15 if a["severity"] == "CRITICAL" else (10 if a["severity"] == "HIGH" else 5) for a in anomalies)
    score = max(0, min(100, 100 - int(malus / nb_dos * 2))) if anomalies else 100
    return {
        "score_sante_pct": score,
        "nb_dossiers_audites": len(dossiers or []),
        "nb_anomalies": len(anomalies),
        "anomalies": anomalies,
    }


def append_audit_entry(
    audit_list: Optional[list[dict[str, Any]]],
    action: str,
    details: str,
    utilisateur: str = "",
) -> list[dict[str, Any]]:
    """Ajoute une entrée horodatée au journal d'audit dédié d'un dossier."""
    out = list(audit_list or [])
    out.append({
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "action": (action or "").strip(),
        "details": (details or "").strip(),
        "utilisateur": (utilisateur or "Système").strip(),
    })
    return out[-200:]


# =============================================================================
#  AMÉLIORATIONS — SYNC FACTURATION/TRÉSORERIE, EXPORT EXCEL, PARAMÈTRES & EMAIL
# =============================================================================

DEFAULT_RECOUVREMENT_PARAMS: dict[str, Any] = {
    "relance": 3,
    "mdm": 15,
    "amiable_src": 30,
    "judiciaire": 45,
    "contentieux_long": 90,
    "taux_bct_pct": 8.0,
    "seuil_sortie_j": 3,
}


def load_recouvrement_params(societe_id: Optional[int] = None) -> dict[str, Any]:
    """Charge les paramètres Recouvrement (délais workflow, taux BCT %, seuil sortie signature) depuis `config_manager`."""
    from config_manager import get_app_config
    params = dict(DEFAULT_RECOUVREMENT_PARAMS)
    try:
        data = get_app_config()
        key = f"recouvrement_params_{societe_id}" if societe_id else "recouvrement_params"
        saved = data.get(key) or data.get("recouvrement_params") or {}
        if isinstance(saved, dict):
            for k in DEFAULT_RECOUVREMENT_PARAMS:
                if k in saved and saved[k] is not None:
                    params[k] = float(saved[k]) if k == "taux_bct_pct" else int(saved[k])
    except Exception:
        pass
    return params


def save_recouvrement_params(params: dict[str, Any], societe_id: Optional[int] = None) -> None:
    """Enregistre les paramètres Recouvrement via `config_manager` (`%APPDATA%/GestionDeclarations/app_state.json`)."""
    from config_manager import get_app_config, save_app_config
    data = get_app_config()
    clean = dict(DEFAULT_RECOUVREMENT_PARAMS)
    for k in DEFAULT_RECOUVREMENT_PARAMS:
        if k in params and params[k] is not None:
            clean[k] = round(float(params[k]), 3) if k == "taux_bct_pct" else max(1, int(params[k]))
    key = f"recouvrement_params_{societe_id}" if societe_id else "recouvrement_params"
    data[key] = clean
    save_app_config(data)


def synchroniser_paiement_factures_et_titres(
    session: Any,
    societe_id: int,
    dossier: Any,
    montant_principal_paye: float,
    titre_ref: str = "",
) -> dict[str, Any]:
    """Synchronise un paiement Recouvrement vers :
      1. Les factures de vente liées (`FactureVente.montant_paye` / `date_paiement`), du plus ancien au plus récent.
      2. Les chèques / traites liés dans `CpDocument` si `titre_ref` correspond exactement à un titre impayé du dossier
         et que le cumul réglé sur ce titre couvre son montant.
    """
    from models import CpDocument, FactureVente

    factures_maj = 0
    titres_maj = 0
    restant = round(max(0.0, montant_principal_paye or 0.0), 3)
    montant_impute = 0.0

    # 1. Mise à jour des factures de vente liées (imputation FIFO)
    fv_ids = _safe_json_loads(getattr(dossier, "facture_vente_ids_json", None), [])
    if fv_ids and restant > 0.005:
        factures: list[Any] = (
            session.query(FactureVente)
            .filter(FactureVente.societe_id == societe_id, FactureVente.id.in_(fv_ids))
            .order_by(FactureVente.date_facture, FactureVente.id)
            .all()
        )
        for fv in factures:
            if restant <= 0.005:
                break
            ttc = abs(float(getattr(fv, "total_ttc", 0.0) or 0.0))
            paye = abs(float(getattr(fv, "montant_paye", 0.0) or 0.0))
            du_fv = round(max(0.0, ttc - paye), 3)
            if du_fv <= 0.005:
                continue
            imput = round(min(du_fv, restant), 3)
            fv.montant_paye = round(paye + imput, 3)
            fv.date_paiement = date.today()
            restant = round(restant - imput, 3)
            montant_impute = round(montant_impute + imput, 3)
            factures_maj += 1

    # 2. Mise à jour du statut dans CpDocument uniquement si correspondance exacte du numéro ET titre intégralement réglé
    t_ref = (titre_ref or "").strip()
    if t_ref:
        paiements_all = _safe_json_loads(getattr(dossier, "paiements_json", None), [])
        cumul_par_titre = synthetiser_paiements(paiements_all).get("par_titre", {})
        cumul_tref = round(float(cumul_par_titre.get(t_ref, montant_principal_paye) or 0.0), 3)
        for field, t_type in (("cheques_impayes_json", "cheque"), ("traites_impayees_json", "traite")):
            items = _safe_json_loads(getattr(dossier, field, None), [])
            changed_items = False
            for it in items:
                num = str(it.get("numero") or "").strip()
                if not num:
                    continue
                # Correspondance délimitée exacte (ex. "Chèque n° 0001234 (...)" ou "Traite n° TR-1 (...)")
                pat = rf"(?:^|\s|n°\s*){re.escape(num)}(?:\s|\(|$)"
                if re.search(pat, t_ref):
                    mnt_titre = round(float(it.get("montant") or 0.0), 3)
                    if mnt_titre <= 0.005 or cumul_tref + 0.005 >= mnt_titre:
                        cp_id = it.get("cp_doc_id")
                        if cp_id:
                            cp_doc: Any = session.get(CpDocument, int(cp_id))
                            if (
                                cp_doc is not None
                                and getattr(cp_doc, "societe_id", None) in (societe_id, None)
                                and hasattr(cp_doc, "statut")
                            ):
                                cp_doc.statut = "encaisse" if t_type == "cheque" else "paye"
                                titres_maj += 1
                        if t_type == "cheque":
                            it["statut_cheque"] = "PAYE"
                        else:
                            it["statut"] = "PAYE"
                        changed_items = True
            if changed_items:
                import json
                setattr(dossier, field, json.dumps(items, ensure_ascii=False))

    return {
        "factures_maj": factures_maj,
        "titres_maj": titres_maj,
        "montant_impute": montant_impute,
    }


def exporter_portefeuille_recouvrement_excel(
    output_path: str,
    dossiers: list[Any],
    societe_nom: str = "",
    today: Optional[date] = None,
) -> str:
    """Exporte le portefeuille Recouvrement complet en Excel (.xlsx) sur 4 feuilles :
      1. Dossiers Recouvrement
      2. Balance âgée (0–30 j / 31–60 j / 61–90 j / > 90 j)
      3. Chèques & Traites impayés
      4. Paiements & Remises en caisse
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    ref_today = today or date.today()
    wb = Workbook()
    hdr_fill = PatternFill(start_color="1B365D", end_color="1B365D", fill_type="solid")
    hdr_font = Font(bold=True, color="FFFFFF", size=10)
    bold_font = Font(bold=True)
    num_fmt = "#,##0.000"

    def _style_header(ws, headers: list[str]):
        ws.append(headers)
        for c_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=c_idx)
            cell.fill = hdr_fill
            cell.font = hdr_font
            cell.alignment = Alignment(horizontal="center", vertical="center")

    # Feuille 1 : Dossiers
    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "Dossiers"
    _style_header(ws1, [
        "Référence", "Ouverture", "Débiteur", "MF / CIN", "Intervenant", "Type",
        "Principal (DT)", "Intérêts (DT)", "Frais (DT)", "Remises (DT)",
        "Recouvré (DT)", "Reste dû (DT)", "Statut", "Ancienneté (j)",
    ])

    # Feuille 2 : Balance âgée
    ws2 = wb.create_sheet("Balance âgée")
    _style_header(ws2, [
        "Référence", "Débiteur", "Statut", "Ancienneté (j)",
        "0–30 j (DT)", "31–60 j (DT)", "61–90 j (DT)", "> 90 j (DT)", "Total Reste dû (DT)",
    ])

    # Feuille 3 : Chèques & Traites
    ws3 = wb.create_sheet("Chèques & Traites")
    _style_header(ws3, [
        "Dossier", "Débiteur", "Nature", "N° Titre", "Banque",
        "Date réf.", "Montant (DT)", "Motif / Catégorie", "Boîte archive",
    ])

    # Feuille 4 : Paiements & Remises en caisse
    ws4 = wb.create_sheet("Paiements & Caisse")
    _style_header(ws4, [
        "Dossier", "Débiteur", "Type", "Date", "Mode", "Référence",
        "Montant (DT)", "Remises (DT)", "Statut / Validateur",
    ])

    b_tot = [0.0, 0.0, 0.0, 0.0, 0.0]

    for d in (dossiers or []):
        ref = str(getattr(d, "reference", None) or "")
        ouv = str(getattr(d, "date_ouverture", None) or "")
        deb = str(getattr(d, "debiteur_nom", None) or "")
        mf = str(getattr(d, "debiteur_mf", None) or "")
        int_nom = str(getattr(d, "intervenant_nom", None) or "")
        t_int = str(getattr(d, "type_intervenant", None) or "INTERNE")
        pr = round(float(getattr(d, "montant_principal", 0.0) or 0.0), 3)
        inter = round(float(getattr(d, "interets_retard", 0.0) or 0.0), 3)
        fr = round(float(getattr(d, "frais_recouvrement", 0.0) or 0.0), 3)
        rem = round(float(getattr(d, "remises_accordees", 0.0) or 0.0), 3)
        rec = round(float(getattr(d, "montant_recouvre", 0.0) or 0.0), 3)
        reste = round(float(getattr(d, "reste_a_recouvrer", 0.0) or 0.0), 3)
        statut = str(getattr(d, "statut", None) or "AMIABLE")

        d_ouv = _to_date(ouv) or ref_today
        age_j = max(0, (ref_today - d_ouv).days)

        ws1.append([ref, ouv, deb, mf, int_nom, t_int, pr, inter, fr, rem, rec, reste, statut, age_j])
        for c_i in range(7, 13):
            ws1.cell(row=ws1.max_row, column=c_i).number_format = num_fmt

        if reste > 0.005 and statut != "RECOUVRE":
            t0 = reste if age_j <= 30 else 0.0
            t1 = reste if 31 <= age_j <= 60 else 0.0
            t2 = reste if 61 <= age_j <= 90 else 0.0
            t3 = reste if age_j > 90 else 0.0
            b_tot[0] += t0
            b_tot[1] += t1
            b_tot[2] += t2
            b_tot[3] += t3
            b_tot[4] += reste
            ws2.append([ref, deb, statut, age_j, t0, t1, t2, t3, reste])
            for c_i in range(5, 10):
                ws2.cell(row=ws2.max_row, column=c_i).number_format = num_fmt

        suivi = _safe_json_loads(getattr(d, "suivi_physique_json", None), {})
        d_boite = str(suivi.get("boite_archive") or "")
        for ch in _safe_json_loads(getattr(d, "cheques_impayes_json", None), []):
            cls = classify_motif_rejet(ch.get("motif_rejet"))
            ws3.append([
                ref, deb, "Chèque", normaliser_numero_cheque(ch.get("numero")),
                str(ch.get("banque") or ""), str(ch.get("date_presentation") or ch.get("date_emission") or ""),
                round(float(ch.get("montant") or 0.0), 3),
                f"{ch.get('motif_rejet') or ''} ({cls['categorie']})",
                str(ch.get("boite_archive") or d_boite),
            ])
            ws3.cell(row=ws3.max_row, column=7).number_format = num_fmt
        for tr in _safe_json_loads(getattr(d, "traites_impayees_json", None), []):
            ws3.append([
                ref, deb, "Traite", str(tr.get("numero") or ""),
                str(tr.get("banque") or ""), str(tr.get("date_echeance") or ""),
                round(float(tr.get("montant") or 0.0), 3),
                str(tr.get("motif_rejet") or "Impayée"),
                str(tr.get("boite_archive") or d_boite),
            ])
            ws3.cell(row=ws3.max_row, column=7).number_format = num_fmt

        for p in _safe_json_loads(getattr(d, "paiements_json", None), []):
            mnt_p = round(
                float(p.get("montant_principal") or 0.0)
                + float(p.get("montant_interets") or 0.0)
                + float(p.get("montant_frais") or 0.0),
                3,
            )
            rem_p = round(float(p.get("remise_principal") or 0.0) + float(p.get("remise_interets") or 0.0), 3)
            ws4.append([
                ref, deb, "Paiement", str(p.get("date_paiement") or ""),
                str(p.get("mode_paiement") or ""), str(p.get("reference") or p.get("id") or ""),
                mnt_p, rem_p, "Annulé" if p.get("annule") else "Actif",
            ])
            ws4.cell(row=ws4.max_row, column=7).number_format = num_fmt
            ws4.cell(row=ws4.max_row, column=8).number_format = num_fmt

        for rc in _safe_json_loads(getattr(d, "remises_caisse_json", None), []):
            ws4.append([
                ref, deb, "Remise caisse", str(rc.get("date_remise") or ""),
                str(rc.get("mode") or ""), str(rc.get("id") or ""),
                round(float(rc.get("montant") or 0.0), 3), 0.0,
                f"{rc.get('statut', 'EN_ATTENTE')} ({rc.get('agent_validateur') or '—'})",
            ])
            ws4.cell(row=ws4.max_row, column=7).number_format = num_fmt

    ws2.append(["TOTAL BALANCE ÂGÉE", societe_nom, "", "", *[round(x, 3) for x in b_tot]])
    for c_i in range(1, 10):
        cell = ws2.cell(row=ws2.max_row, column=c_i)
        cell.font = bold_font
        if c_i >= 5:
            cell.number_format = num_fmt

    from openpyxl.utils import get_column_letter
    for ws in (ws1, ws2, ws3, ws4):
        for col_idx, col in enumerate(ws.columns, 1):
            max_len = max((len(str(c.value or "")) for c in col), default=10)
            ws.column_dimensions[get_column_letter(col_idx)].width = min(42, max(12, max_len + 3))

    wb.save(output_path)
    return output_path


def build_mailto_url(destinataire_email: str, objet: str, corps: str) -> str:
    """Construit une URL `mailto:` encodée proprement (conserve `@` pour Outlook/Windows)."""
    from urllib.parse import quote
    to_addr = (destinataire_email or "").strip()
    return f"mailto:{quote(to_addr, safe='@.,;+')}?subject={quote(objet or '')}&body={quote(corps or '')}"


# =============================================================================
#  PARITÉ COMPLÈTE CHEQUES_IMPAYES v1.2 — SCORING PRIORITÉ & IMPORT EXCEL MASSIF
# =============================================================================

def calculer_score_priorite_dossier(
    dossier: Any,
    cheques: Optional[list[dict[str, Any]]] = None,
    traites: Optional[list[dict[str, Any]]] = None,
    echeancier: Optional[list[dict[str, Any]]] = None,
    today: Optional[date] = None,
) -> dict[str, Any]:
    """Calcule un score de priorité de relance (0–100) pour trier la file d'appels :
      • Montant restant dû (jusqu'à 30 pts)
      • Ancienneté de l'impayé (jusqu'à 25 pts)
      • Voie pénale Loi 2024-41 (> 5 000 DT) ou préavis BCT 7 j expiré (+15 pts)
      • Rupture d'accord amiable (+20 pts)
      • Prescription imminente (< 30 j) ou dépassée (+15 pts)
    """
    ref_today = today or date.today()
    statut = str(getattr(dossier, "statut", None) or "AMIABLE").upper()
    reste = round(float(getattr(dossier, "reste_a_recouvrer", 0.0) or 0.0), 3)
    if statut in ("RECOUVRE", "IRRECOUVRABLE") or reste <= 0.005:
        return {
            "score": 0,
            "niveau": "SOLDE",
            "facteurs": ["Dossier clôturé / soldé"],
            "jours_impaye": 0,
        }

    ch_list = cheques if cheques is not None else _safe_json_loads(getattr(dossier, "cheques_impayes_json", None), [])
    tr_list = traites if traites is not None else _safe_json_loads(getattr(dossier, "traites_impayees_json", None), [])
    ech_list = echeancier if echeancier is not None else _safe_json_loads(getattr(dossier, "echeancier_json", None), [])

    score = 0
    facteurs: list[str] = []

    # 1. Montant restant dû (0–30 pts)
    if reste >= 20000.0:
        score += 30
        facteurs.append("Enjeu élevé (≥ 20 000 DT)")
    elif reste >= 10000.0:
        score += 24
        facteurs.append("Enjeu important (≥ 10 000 DT)")
    elif reste >= 5000.0:
        score += 18
        facteurs.append("Seuil > 5 000 DT")
    elif reste >= 1500.0:
        score += 12
    else:
        score += 6

    # 2. Ancienneté (0–25 pts)
    d_ouv = _to_date(getattr(dossier, "date_ouverture", None)) or ref_today
    jours = max(0, (ref_today - d_ouv).days)
    if jours >= 90:
        score += 25
        facteurs.append(f"Retard critique ({jours} j)")
    elif jours >= 45:
        score += 18
        facteurs.append(f"Retard élevé ({jours} j)")
    elif jours >= 15:
        score += 12
    elif jours >= 3:
        score += 6

    # 3. Rupture d'accord (+20 pts)
    rup = detecter_rupture_accord(ech_list, today=ref_today)
    if rup["en_rupture"]:
        score += 20
        facteurs.append(f"Rupture d'accord ({rup['nb_en_retard']} éch.)")

    # 4. Voie pénale Loi 2024-41 / Préavis BCT expiré / Prescription (< 30 j)
    penal_bonus = False
    bct_bonus = False
    presc_bonus = False
    for ch in ch_list:
        mnt_c = float(ch.get("montant") or 0.0)
        if mnt_c > SEUIL_PENAL_LOI_2024_41:
            penal_bonus = True
        cls = classify_motif_rejet(ch.get("motif_rejet"))
        if cls["requires_cnp"]:
            bct = calculer_preavis_bct_7j(ch.get("date_presentation"), bool(ch.get("cnp_obtenu")), today=ref_today)
            if bct["alerte_cnp_a_reclamer"]:
                bct_bonus = True
        pr = calculer_prescriptions("CHEQUE", ch.get("date_presentation") or ch.get("date_emission"), today=ref_today)
        if pr["alerte_imminente"] or pr["est_prescrit_court"]:
            presc_bonus = True
    for tr in tr_list:
        pr = calculer_prescriptions("TRAITE", tr.get("date_echeance"), today=ref_today)
        if pr["alerte_imminente"] or pr["est_prescrit_court"]:
            presc_bonus = True

    if penal_bonus:
        score += 10
        facteurs.append("Voie pénale Loi 2024-41")
    if bct_bonus:
        score += 10
        facteurs.append("CNP à réclamer (BCT 7 j)")
    if presc_bonus:
        score += 15
        facteurs.append("Prescription imminente / critique")

    score = min(100, score)
    niveau = "CRITIQUE" if score >= 75 else ("HAUTE" if score >= 50 else ("MOYENNE" if score >= 25 else "BASSE"))
    return {
        "score": score,
        "niveau": niveau,
        "facteurs": facteurs or ["Suivi standard"],
        "jours_impaye": jours,
    }


def importer_titres_impayes_excel(
    xlsx_path: str,
    societe_id: int,
    session: Any,
) -> dict[str, Any]:
    """Importe en masse un fichier Excel (.xlsx) de chèques / traites impayés et boîtes d'archive
    dans `DossierRecouvrement` (regroupés par débiteur, avec contrôle anti-doublon strict)."""
    import json
    from openpyxl import load_workbook
    from models import DossierRecouvrement

    wb = load_workbook(xlsx_path, data_only=True)
    ws = wb.active
    if ws is None:
        return {"dossiers_crees": 0, "titres_importes": 0, "doublons_ignores": 0, "erreurs": ["Feuille Excel vide"]}

    rows = list(ws.iter_rows(values_only=True))
    if len(rows) < 2:
        return {"dossiers_crees": 0, "titres_importes": 0, "doublons_ignores": 0, "erreurs": ["Aucune ligne de données"]}

    # Détection souple des en-têtes
    headers = [_norm_key_text(c) for c in rows[0]]

    def _find_col(*keywords: str) -> Optional[int]:
        for idx, h in enumerate(headers):
            if any(kw in h for kw in keywords):
                return idx
        return None

    c_deb = _find_col("debiteur", "débiteur", "client", "tireur", "nom", "raison")
    c_num = _find_col("numero", "numéro", "n°", "cheque", "chèque", "traite", "effet")
    c_type = _find_col("nature", "type")
    c_bq = _find_col("banque", "bank", "etablissement")
    c_mnt = _find_col("montant", "ttc", "solde", "somme")
    c_dt = _find_col("date", "echeance", "échéance", "presentation", "émission", "emission")
    c_mot = _find_col("motif", "rejet", "observation")
    c_boite = _find_col("boite", "boîte", "archive", "emplacement")
    c_tel = _find_col("tel", "tél", "gsm", "mobile", "phone")

    if c_deb is None or c_mnt is None:
        return {
            "dossiers_crees": 0, "titres_importes": 0, "doublons_ignores": 0,
            "erreurs": ["Colonnes obligatoires introuvables : au moins 'Débiteur' (ou 'Client') et 'Montant'."],
        }

    existants: list[Any] = session.query(DossierRecouvrement).filter_by(societe_id=societe_id).all()
    by_deb: dict[str, Any] = {_norm_key_text(d.debiteur_nom): d for d in existants if d.debiteur_nom}

    dossiers_crees = 0
    titres_importes = 0
    doublons_ignores = 0
    erreurs: list[str] = []
    next_seq = len(existants) + 1

    for r_idx, row in enumerate(rows[1:], 2):
        try:
            deb = str(row[c_deb] or "").strip()
            if not deb:
                continue
            raw_m = row[c_mnt]
            if raw_m is None or str(raw_m).strip() == "":
                continue
            mnt = round(abs(float(str(raw_m).replace(" ", "").replace(",", "."))), 3)
            if mnt <= 0.0:
                continue

            raw_num = str(row[c_num] or "").strip() if c_num is not None else f"IMP-{r_idx}"
            raw_type = _norm_key_text(row[c_type]) if c_type is not None else ""
            is_traite = "traite" in raw_type or "lettre" in raw_type or "effet" in raw_type or raw_num.upper().startswith("TR")
            t_type = "TRAITE" if is_traite else "CHEQUE"
            num_norm = raw_num if is_traite else (normaliser_numero_cheque(raw_num) or raw_num)
            bq = str(row[c_bq] or "").strip() if c_bq is not None else ""
            dt_val = _to_date(row[c_dt]) if c_dt is not None else None
            dt_iso = dt_val.isoformat() if dt_val else date.today().isoformat()
            motif = str(row[c_mot] or "").strip() if c_mot is not None else ("Défaut de paiement" if is_traite else "Provision insuffisante")
            boite = str(row[c_boite] or "").strip() if c_boite is not None else ""
            tel = str(row[c_tel] or "").strip() if c_tel is not None else ""

            # Contrôle anti-doublon strict
            if verifier_doublon_titre(existants, num_norm, bq, deb, type_titre=t_type):
                doublons_ignores += 1
                continue

            deb_k = _norm_key_text(deb)
            dos: Any = by_deb.get(deb_k)
            if dos is None:
                ref_new = f"REC-{date.today().year}-{next_seq:03d}"
                next_seq += 1
                dos = DossierRecouvrement(
                    societe_id=societe_id,
                    reference=ref_new,
                    date_ouverture=dt_iso,
                    debiteur_nom=deb,
                    debiteur_telephone=tel or None,
                    montant_principal=0.0,
                    statut="AMIABLE",
                    suivi_physique_json=json.dumps({"boite_archive": boite, "emplacement": ""}, ensure_ascii=False) if boite else None,
                )
                session.add(dos)
                session.flush()
                by_deb[deb_k] = dos
                existants.append(dos)
                dossiers_crees += 1

            if is_traite:
                tr_l = _safe_json_loads(dos.traites_impayees_json, [])
                tr_l.append({
                    "numero": num_norm, "banque": bq, "date_echeance": dt_iso,
                    "montant": mnt, "motif_rejet": motif, "boite_archive": boite,
                })
                dos.traites_impayees_json = json.dumps(tr_l, ensure_ascii=False)
            else:
                ch_l = _safe_json_loads(dos.cheques_impayes_json, [])
                cls = classify_motif_rejet(motif)
                ch_l.append({
                    "numero": num_norm, "banque": bq, "date_emission": dt_iso,
                    "date_presentation": dt_iso, "montant": mnt,
                    "motif_rejet": motif, "categorie_rejet": cls["categorie"],
                    "statut_cheque": "IMPAYE", "cnp_obtenu": False, "boite_archive": boite,
                })
                dos.cheques_impayes_json = json.dumps(ch_l, ensure_ascii=False)

            dos.montant_principal = round(float(dos.montant_principal or 0.0) + mnt, 3)
            titres_importes += 1
        except Exception as e:
            erreurs.append(f"Ligne {r_idx}: {e}")

    wb.close()
    return {
        "dossiers_crees": dossiers_crees,
        "titres_importes": titres_importes,
        "doublons_ignores": doublons_ignores,
        "erreurs": erreurs,
    }
