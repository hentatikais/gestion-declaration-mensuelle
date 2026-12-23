# -*- coding: utf-8 -*-
# constants.py
"""
Constantes partagées — GestionDeclarations Qt
==============================================
Source unique de vérité pour les constantes utilisées
dans plusieurs modules (MOIS_NOMS, TAUX_*, etc.).

Import :
    from constants import MOIS_NOMS, TAUX_TVA_DEFAUT
"""
from __future__ import annotations

# ── Noms des mois (utilisé dans toute l'application) ─────────────────────────
MOIS_NOMS: dict[int, str] = {
    1: "Janvier",   2: "Février",   3: "Mars",
    4: "Avril",     5: "Mai",       6: "Juin",
    7: "Juillet",   8: "Août",      9: "Septembre",
    10: "Octobre",  11: "Novembre", 12: "Décembre",
}

MOIS_ABBREV: dict[int, str] = {
    1: "Jan", 2: "Fév", 3: "Mar", 4: "Avr",
    5: "Mai", 6: "Jun", 7: "Jul", 8: "Aoû",
    9: "Sep", 10: "Oct", 11: "Nov", 12: "Déc",
}

# ── Taux TVA officiels Tunisie ────────────────────────────────────────────────
TAUX_TVA: list[float] = [0.07, 0.13, 0.19]
TAUX_TVA_LABELS: dict[float, str] = {
    0.07: "7%",
    0.13: "13%",
    0.19: "19%",
}

# ── Taux TFP / FOPROLOS ───────────────────────────────────────────────────────
TAUX_TFP_DEFAUT:      float = 0.02   # 2%
TAUX_FOPROLOS_DEFAUT: float = 0.01   # 1%

TFP_SECTEURS: list[tuple[str, float, bool]] = [
    ("Services / Commerce / Autres (2%)",       0.02, False),
    ("Industrie / Manufacturier (1%)",           0.01, False),
    ("Agriculture & Pêche (Exonéré)",           0.00, True),
    ("Société totalement exportatrice (Exonéré)", 0.00, True),
    ("Éducation / Enseignement (Exonéré)",       0.00, True),
]

def detect_tfp_regime(societe) -> tuple[float, bool, str]:
    """
    Détermine le taux TFP, le statut d'exonération et le libellé du secteur
    à partir du type d'activité et de la description de l'activité de la société.
    Retourne : (taux: float, exonere: bool, secteur_label: str)
    """
    if not societe:
        return 0.02, False, "Services / Commerce / Autres (2%)"

    type_act = (getattr(societe, 'type_activite', '') or '').strip().lower()
    activite = (getattr(societe, 'activite', '') or '').strip().lower()
    combined = f"{type_act} {activite}"

    # 1. Totalement exportatrice (exonérée)
    if any(k in combined for k in ["totalement export", "exportatrice", "exportation", "totalement exp"]):
        return 0.00, True, "Société totalement exportatrice (Exonéré)"

    # 2. Agriculture et pêche (exonérée)
    if any(k in combined for k in ["agri", "agricole", "agriculture", "pêche", "peche", "aquaculture"]):
        return 0.00, True, "Agriculture & Pêche (Exonéré)"

    # 3. Éducation, enseignement, formation (exonérée)
    if any(k in combined for k in ["educat", "éducat", "enseign", "ecole", "école", "formation"]):
        return 0.00, True, "Éducation & Enseignement (Exonéré)"

    # 4. Industrie / Manufacturier (1%)
    if any(k in combined for k in ["industr", "manufact", "usine", "fabrication", "confection"]):
        return 0.01, False, "Industrie / Manufacturier (1%)"

    # 5. Par défaut : Services / Commerce / Autres (2%)
    return 0.02, False, "Services / Commerce / Autres (2%)"


# ── Taux TCL ─────────────────────────────────────────────────────────────────
TAUX_TCL_DEFAUT:    float = 0.002    # 0.2%
TCL_MINIMUM_DEFAUT: float = 50.0     # 50 DT minimum

# ── FODEC ─────────────────────────────────────────────────────────────────────
TAUX_FODEC: float = 0.01             # 1%

# ── Droit de timbre ───────────────────────────────────────────────────────────
TIMBRE_FACTURE: float = 1.000        # 1.000 DT par facture (LF 2023+)

# ── Statuts déclaration ───────────────────────────────────────────────────────
STATUT_LABELS: dict[str, str] = {
    "brouillon":  "Brouillon",
    "en_attente": "En attente",
    "validée":    "Validée",
    "payée":      "Payée",
    "annulée":    "Annulée",
}

# ── Types de déclaration ──────────────────────────────────────────────────────
TYPE_DECL_LABELS: dict[int, str] = {
    0: "Spontanée",
    1: "Régularisation",
    2: "Rectificative",
    3: "Taxation d'office",
    4: "Cessation",
}

# ── Codes retenues à la source (description courte) ──────────────────────────
# Codes RS sur salaires / pensions : déclarés uniquement dans la Déclaration Mensuelle
# (global) et la Déclaration Employeur (Annexe 1) — strictement HORS plateforme TEJ.
RS_CODES_SALAIRES_HORS_TEJ: frozenset[int] = frozenset({1, 2, 3})

# ── 49 codes officiels DGI (formulaire déclaration mensuelle des retenues) ──
CODES_RETENUES: dict[int, str] = {
    # Page 1 — codes 1-12
    1:  "Traitements, salaires, pensions et rentes viagères (Régime commun)",
    2:  "Traitements, salaires, primes, indemnités et autres avantages en nature payés aux étrangers",
    3:  "Contribution Sociale de Solidarité (CSS) sur les salaires, pensions et rentes",
    4:  "Commissions, courtages, loyers et activités non commerciales (Résidents - PP)",
    5:  "Commissions, courtages, loyers et activités non commerciales (Résidents - PM)",
    6:  "Commissions, courtages, loyers et activités non commerciales (Non-résidents - PP)",
    7:  "Commissions, courtages, loyers et activités non commerciales (Non-résidents - PM)",
    8:  "Honoraires payés aux personnes physiques non soumises au régime réel",
    9:  "Honoraires payés aux personnes morales et aux personnes physiques soumises au régime réel",
    10: "Rémunérations payées aux artistes et créateurs",
    11: "Loyers d'hôtels payés aux personnes morales et aux personnes physiques soumises au régime réel",
    12: "Rémunérations payées pour l'efficacité de la prestation de services au profit de tiers",
    # Page 2 — codes 13-32
    13: "Intérêts des dépôts d'épargne spéciaux auprès des banques et de la CENT",
    14: "Autres revenus de capitaux mobiliers (Résidents - PP)",
    15: "Autres revenus de capitaux mobiliers (Résidents - PM)",
    16: "Autres revenus de capitaux mobiliers (Non-résidents - PP)",
    17: "Autres revenus de capitaux mobiliers (Non-résidents - PM)",
    18: "Dividendes (Revenant aux personnes physiques résidentes)",
    19: "Dividendes (Revenant aux personnes morales résidentes et aux non-résidents)",
    20: "Jetons de présence et rémunérations des membres des conseils et comités (Résidents - PP)",
    21: "Jetons de présence et rémunérations des membres des conseils et comités (Résidents - PM)",
    22: "Jetons de présence et rémunérations des membres des conseils et comités (Non-résidents - PP)",
    23: "Jetons de présence et rémunérations des membres des conseils et comités (Non-résidents - PM)",
    24: "Rémunérations payées aux salariés et non-salariés pour travail temporaire ou occasionnel en dehors de leur activité principale",
    25: "Intérêts des prêts payés aux banques non établies en Tunisie",
    26: "Prix de cession d'immeubles et droits y relatifs déclarés dans l'acte (Résidents ou établis)",
    27: "Prix de cession d'immeubles et droits y relatifs (Non-résidents - PP)",
    28: "Prix de cession d'immeubles et droits y relatifs (Non-résidents - PM non établies)",
    29: "Achats ≥ 1000 DT TTC (Auprès des sociétés soumises à l'IS au taux de 15%)",
    30: "Achats ≥ 1000 DT TTC (Auprès des sociétés soumises à l'IS au taux de 10%)",
    31: "Achats ≥ 1000 DT TTC (Auprès des entreprises individuelles bénéficiant de l'abattement de 2/3)",
    32: "Achats ≥ 1000 DT TTC (Auprès des autres entreprises)",
    # Page 3 — codes 33-44
    33: "Retenue à la source de la TVA sur les montants payés par les établissements et entreprises publics (≥ 1000 DT TTC)",
    34: "Retenue à la source de la TVA au titre des opérations réalisées avec des personnes n'ayant pas d'établissement en Tunisie",
    35: "Rémunérations payées aux non-résidents réalisant des chantiers, montages ou services de moins de 6 mois",
    36: "Paiements aux non-résidents opérant via un établissement stable sans déclaration d'existence (Régime fiscal privilégié)",
    37: "Paiements aux non-résidents opérant via un établissement stable sans déclaration d'existence (Autres pays)",
    38: "Avance sur les ventes réalisées par les industriels et grossistes aux forfaitaires",
    39: "Avance sur les ventes par les fabricants et embouteilleurs de bières, vins et boissons alcoolisées",
    40: "Plus-values de cession d'actions, de parts sociales ou de parts de fonds (Non-résidents non établis - PP)",
    41: "Plus-values de cession d'actions, de parts sociales ou de parts de fonds (Non-résidents non établis - PM)",
    42: "Autres rémunérations payées aux non-résidents non établis (PP)",
    43: "Autres rémunérations payées aux non-résidents non établis (PM)",
    44: "Rémunérations payées à des personnes résidentes ou établies dans un pays à régime fiscal privilégié",
    # Page 4 — codes 45-49
    45: "Commissions revenant aux distributeurs agréés de réseaux de télécommunications (PP)",
    46: "Commissions revenant aux distributeurs agréés de réseaux de télécommunications (PM)",
    47: "Retenue à la source au titre des droits d'enregistrement dus sur les marchés publics",
    48: "Retenue à la source sur les gains provenant des jeux de pari, de hasard et de loterie",
    49: "Ventes des entreprises industrielles et commerciales aux distributeurs ≤ 20 000 DT par an",
}

# Taux par défaut pour chaque code (pour le dialog de création/modification)
TAUX_RETENUES: dict[int, float] = {
    1: 0.0,   2: 0.0,   3: 0.005, 4: 0.10,  5: 0.10,
    6: 0.15,  7: 0.15,  8: 0.10,  9: 0.03,  10: 0.05,
    11: 0.05, 12: 0.10, 13: 0.20, 14: 0.20, 15: 0.20,
    16: 0.20, 17: 0.20, 18: 0.10, 19: 0.10, 20: 0.20,
    21: 0.20, 22: 0.20, 23: 0.20, 24: 0.15, 25: 0.10,
    26: 0.025,27: 0.025,28: 0.10, 29: 0.01, 30: 0.005,
    31: 0.005,32: 0.015,33: 0.25, 34: 1.0,  35: 0.10,
    36: 0.25, 37: 0.15, 38: 0.01, 39: 0.05, 40: 0.10,
    41: 0.15, 42: 0.15, 43: 0.15, 44: 0.25, 45: 0.015,
    46: 0.01, 47: 0.005,48: 0.25, 49: 0.03,
}

# ── Codes taxes CA (FODEC et divers, codes 1-30) ─────────────────────────────
# Section "معاليم أخرى على رقم المعاملات" du formulaire de déclaration mensuelle DGI
# Codes 1-6 : page 6 du PDF — Codes 7-30 : page 7 du PDF
# Taux : valeur décimale (0.01 = 1%). Taux 0 = taux variable ou spécifique par produit.
CODES_AUTRES_TAXES: dict[int, tuple[str, float, str]] = {
    # Page 6
    1:  ("المعلوم المهني (FODEC)", 0.01, "%"),
    2:  ("المعلوم على المصبرات الغذائية", 0.01, "%"),
    3:  ("المعلوم الموظف على منتوجات الصيد البحري", 0.02, "%"),
    4:  ("المعلوم على القطانيا والصوجا", 0.025, "%"),
    5:  ("المعلوم على الخضر والغالل", 0.02, "%"),
    6:  ("المعلوم على اللحوم", 0.050, "د/كغ"),
    # Page 7
    7:  ("المعلوم الموظف على مستغلي المؤسسات السياحية والمطاعم", 0.01, "%"),
    8:  ("المعلوم على الرحالت الجوية والبحرية الدولية", 20.0, "د/مسافر"),
    9:  ("األتاوة لفائدة صندوق تنمية المواصالت وتكنولوجيات المعلومات", 0.05, "%"),
    10: ("المعلوم على البيوعات المحلية للشاي والقهوة", 0.150, "د/كغ"),
    11: ("المعلوم التعويضي على اإلسمنت", 2.0, "د/طن"),
    12: ("المعلوم على بيع اإلسمنت", 1.0, "د/طن"),
    13: ("مساهمة منتجي الطماطم", 0.005, "د/كغ"),
    14: ("مساهمة مستغلي وحدات التحويل", 0.028, "د/كغ"),
    15: ("معلوم للمحافظة على البيئة لفائدة صندوق مقاومة التلوث", 0.07, "%"),
    16: ("معلوم على أجهزة تكييف الهواء", 10.0, "د/1000 واط"),
    17: ("معلوم على المصابيح واألنابيب", 0.60, "%"),
    18: ("معلوم على المنتجات الطاقية المستهلكة", 0.0, ""),
    19: ("معلوم على األلعاب المباشرة بالهاتف أو المراسلات", 0.01, "%"),
    20: ("معلوم لفائدة صندوق التشجيع على اإلبداع األدبي والفني", 0.01, "%"),
    21: ("معلوم لفائدة صندوق تمويل الراحة البيولوجية في قطاع الصيد", 0.01, "%"),
    22: ("أتاوة الدعم (المطاعم المصنفة والمقاهي وقاعات الشاي)", 0.03, "%"),
    23: ("أتاوة الدعم (المالهي ومحالت صنع المرطبات)", 0.01, "%"),
    24: ("معلوم تضامني - الخضر والغالل", 0.01, "%"),
    25: ("معلوم تضامني - الحبوب المجمعة", 0.01, "%"),
    26: ("معلوم تضامني - الزيتون", 0.01, "%"),
    27: ("معلوم تضامني - منتجات الصيد البحري", 0.01, "%"),
    28: ("معلوم اإلقامة بالنزل السياحية", 0.0, "حسب الصنف"),
    29: ("معلوم لفائدة صندوق دعم الصحة العمومية", 0.01, "%"),
    30: ("المعلوم على السكر", 0.100, "د/كغ"),
}

# ── Catégories hôtel (taxe hôtelière) ────────────────────────────────────────
HOTEL_CATEGORIES: dict[str, str] = {
    "hotel_5":   "Hôtel 5 étoiles",
    "hotel_4":   "Hôtel 4 étoiles",
    "hotel_3":   "Hôtel 3 étoiles",
    "hotel_2":   "Hôtel 2 étoiles",
    "hotel_1":   "Hôtel 1 étoile",
    "residence": "Résidence touristique",
    "auberge":   "Auberge de jeunesse",
}

HOTEL_TAUX: dict[str, float] = {
    "hotel_5":   5.0,
    "hotel_4":   4.0,
    "hotel_3":   3.0,
    "hotel_2":   2.0,
    "hotel_1":   1.0,
    "residence": 1.5,
    "auberge":   0.5,
}

# ── Version application ───────────────────────────────────────────────────────
APP_VERSION    = "1.0.0-beta.7"
APP_NAME       = "GestionDeclarations"
APP_ID         = "GestionDeclarations"
APP_ORG        = "CinqEtoiles"
GITHUB_REPO_URL = "https://github.com/hentatikais/gestion-declaration-mensuelle"

# ── Réception des remarques / propositions utilisateurs (par mail) ────────────
# Renseignez votre email destinataire (et optionnellement une clé Web3Forms ou
# une URL Formspree pour l'envoi direct sans client mail local).
# Peut aussi être configuré depuis l'interface (Aide → Envoyer une remarque → ⚙️).
FEEDBACK_EMAIL      = ""
FEEDBACK_ENDPOINT   = ""   # Ex: "https://formspree.io/f/xxxxxxxx" ou "https://api.web3forms.com/submit"
FEEDBACK_ACCESS_KEY = ""   # Clé publique Web3Forms (gratuit sur https://web3forms.com)
