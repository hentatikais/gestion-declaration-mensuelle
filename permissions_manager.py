# -*- coding: utf-8 -*-
"""
permissions_manager.py
======================
Moteur centralisé de gestion des droits d'accès par utilisateur :
- Accès par dossier (tous les dossiers ou liste de `societe_id` autorisés)
- Accès par onglet de la barre latérale (`societes`, `retenues`, `tfp`, `dc`,
  `tva`, `autres`, `factures`, `municipales`, `recap`)
- Accès par module/fonction (`tiers`, `paie`, `export_tej`, `etat_resultat`,
  `irpp_is`, `dashboard`, `backup`, `parametres`)
- Mode lecture seule (`read_only`)

Rétrocompatibilité :
- Les administrateurs (`is_admin = True`) ont toujours un accès complet.
- Un utilisateur sans `permissions_json` (ancien compte) conserve l'accès
  standard complet pour ne rien casser à la mise à jour.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Iterable, Optional

logger = logging.getLogger(__name__)

# Niveaux d'accès par onglet / module
ACCESS_RW   = "rw"    # Lecture / Écriture
ACCESS_RO   = "ro"    # Lecture seule
ACCESS_NONE = "none"  # Pas d'accès

VALID_ACCESS_LEVELS: tuple[str, ...] = (ACCESS_RW, ACCESS_RO, ACCESS_NONE)

ACCESS_LEVEL_LABELS: list[tuple[str, str]] = [
    (ACCESS_RW,   "✏️ Lecture / Écriture"),
    (ACCESS_RO,   "👁️ Lecture seule"),
    (ACCESS_NONE, "🚫 Pas d'accès"),
]


def _make_levels(all_ids: list[str], rw_ids: Iterable[str] = (), ro_ids: Iterable[str] = ()) -> dict[str, str]:
    rw_set = set(rw_ids)
    ro_set = set(ro_ids)
    return {
        k: (ACCESS_RW if k in rw_set else ACCESS_RO if k in ro_set else ACCESS_NONE)
        for k in all_ids
    }


# Onglets de la barre latérale (ordre identique à app_qt.NAV_ITEMS)
ALL_TABS: list[tuple[str, str]] = [
    ("societes",    "🏢 Sociétés / Dossiers"),
    ("retenues",    "👤 Retenues à la source"),
    ("tfp",         "📊 TFP / FOPROLOS"),
    ("dc",          "🏭 Droit de consommation"),
    ("tva",         "💰 TVA"),
    ("autres",      "📋 Autres taxes CA"),
    ("factures",    "🧾 Factures (Achats & Ventes)"),
    ("municipales", "🏛️ Taxes municipales (TCL)"),
    ("recap",       "📈 Récapitulatif & Marges"),
]

ALL_TAB_IDS: list[str] = [tid for tid, _ in ALL_TABS]

# Modules et fonctionnalités transversales (menus & dialogues)
ALL_FEATURES: list[tuple[str, str]] = [
    ("tiers",               "👥 Tiers / Bénéficiaires"),
    ("reglements",          "💳 Règlements & Paiements"),
    ("impression_paiement", "🖨️ Impression Chèques / Traites / Virements"),
    ("recouvrement",        "⚖️ Recouvrement & Contentieux"),
    ("comptabilite",        "📚 Comptabilité Générale (SCE)"),
    ("commercial",          "🛒 Gestion Commerciale, Stock & Production"),
    ("commercial_accorder_derogation_prod", "🛒 Commercial : Accord dérogation lancement production"),
    ("production_autoriser_modif_bc", "🏭 Production : Autoriser modif BC avec OF"),
    ("direction_financiere_valider_caisse", "🏦 Direction Financière : Valider caisses & banque"),
    ("paie",                "💼 Paie & Salaires"),
    ("export_tej",    "📤 Export / Import TEJ"),
    ("etat_resultat", "📑 État de résultat & Bilan"),
    ("irpp_is",       "🏛️ IRPP / IS & Acomptes"),
    ("dashboard",     "📊 Tableau de bord annuel"),
    ("backup",        "💾 Sauvegarde / Restauration"),
    ("parametres",    "⚙️ Paramètres & Configuration"),
    ("audit_journal", "📜 Journal transactions (tous utilisateurs)"),
]

ALL_FEATURE_IDS: list[str] = [fid for fid, _ in ALL_FEATURES]

# Fonctionnalités opt-in : refusées par défaut pour les non-admins sauf si explicitement accordées
_OPT_IN_FEATURES: frozenset[str] = frozenset({
    "audit_journal",
    "commercial_accorder_derogation_prod",
    "production_autoriser_modif_bc",
    "direction_financiere_valider_caisse",
})

# Profils prédéfinis pour configuration rapide en 1 clic
PERMISSION_PROFILES: dict[str, dict[str, Any]] = {
    "Complet (Lecture / Écriture)": {
        "read_only": False,
        "all_societes": True,
        "tab_levels": _make_levels(ALL_TAB_IDS, rw_ids=ALL_TAB_IDS),
        "feature_levels": _make_levels(
            ALL_FEATURE_IDS,
            rw_ids=[f for f in ALL_FEATURE_IDS if f not in _OPT_IN_FEATURES],
        ),
    },
    "Comptable / Saisie": {
        "read_only": False,
        "all_societes": True,
        "tab_levels": _make_levels(ALL_TAB_IDS, rw_ids=ALL_TAB_IDS),
        "feature_levels": _make_levels(
            ALL_FEATURE_IDS,
            rw_ids=["tiers", "reglements", "impression_paiement", "recouvrement", "comptabilite", "paie", "export_tej", "etat_resultat", "irpp_is"],
            ro_ids=["dashboard", "commercial"],
        ),
    },
    "Commercial": {
        "read_only": False,
        "all_societes": True,
        "tab_levels": _make_levels(ALL_TAB_IDS, ro_ids=["societes"]),
        "feature_levels": _make_levels(
            ALL_FEATURE_IDS,
            rw_ids=["commercial", "commercial_accorder_derogation_prod", "tiers"],
            ro_ids=["recouvrement", "reglements"],
        ),
    },
    "Responsable Production": {
        "read_only": False,
        "all_societes": True,
        "tab_levels": _make_levels(ALL_TAB_IDS, ro_ids=["societes"]),
        "feature_levels": _make_levels(
            ALL_FEATURE_IDS,
            rw_ids=["commercial", "production_autoriser_modif_bc"],
            ro_ids=["tiers"],
        ),
    },
    "Direction Financière / Financier": {
        "read_only": False,
        "all_societes": True,
        "tab_levels": _make_levels(ALL_TAB_IDS, ro_ids=["societes", "factures", "recap"]),
        "feature_levels": _make_levels(
            ALL_FEATURE_IDS,
            rw_ids=[
                "tiers", "reglements", "impression_paiement", "recouvrement",
                "direction_financiere_valider_caisse", "dashboard", "etat_resultat", "irpp_is",
            ],
            ro_ids=["commercial", "comptabilite"],
        ),
    },
    "Facturation uniquement": {
        "read_only": False,
        "all_societes": True,
        "tab_levels": _make_levels(ALL_TAB_IDS, rw_ids=["factures"], ro_ids=["societes", "recap"]),
        "feature_levels": _make_levels(ALL_FEATURE_IDS, rw_ids=["tiers", "reglements", "impression_paiement"]),
    },
    "Paie & RH uniquement": {
        "read_only": False,
        "all_societes": True,
        "tab_levels": _make_levels(ALL_TAB_IDS, rw_ids=["retenues", "tfp"], ro_ids=["societes"]),
        "feature_levels": _make_levels(ALL_FEATURE_IDS, rw_ids=["paie"], ro_ids=["tiers"]),
    },
    "Consultation seule (Lecture seule)": {
        "read_only": True,
        "all_societes": True,
        "tab_levels": _make_levels(ALL_TAB_IDS, ro_ids=ALL_TAB_IDS),
        "feature_levels": _make_levels(ALL_FEATURE_IDS, ro_ids=["tiers", "reglements", "impression_paiement", "etat_resultat", "dashboard"]),
    },
}


def default_permissions(read_only: bool = False) -> dict[str, Any]:
    """Permissions par défaut (accès complet Lecture / Écriture hors fonctionnalités opt-in, ou Lecture seule si read_only=True)."""
    lvl = ACCESS_RO if read_only else ACCESS_RW
    feat_levels = {f: (ACCESS_NONE if f in _OPT_IN_FEATURES else lvl) for f in ALL_FEATURE_IDS}
    return {
        "read_only": read_only,
        "all_societes": True,
        "societe_ids": [],
        "tab_levels": {t: lvl for t in ALL_TAB_IDS},
        "feature_levels": feat_levels,
        "allowed_tabs": list(ALL_TAB_IDS),
        "allowed_features": [f for f in ALL_FEATURE_IDS if feat_levels[f] != ACCESS_NONE],
    }


def is_admin_user(user: Any) -> bool:
    return bool(user is not None and getattr(user, "is_admin", False))


def is_guest(user: Any) -> bool:
    return bool(user is not None and getattr(user, "role", None) == "guest")


def _normalize_level(val: Any, fallback: str = ACCESS_RW) -> str:
    s = str(val or "").strip().lower()
    if s in VALID_ACCESS_LEVELS:
        return s
    return fallback


def parse_permissions_json(raw: Optional[str]) -> dict[str, Any]:
    """Parse et normalise un JSON de permissions (compatible ancien format booléen et nouveau 3 niveaux)."""
    base = default_permissions()
    if not raw or not raw.strip():
        return base
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            return default_permissions(read_only=True)
    except Exception as e:
        logger.warning(f"parse_permissions_json: JSON invalide ({e}) -> repli lecture seule")
        return default_permissions(read_only=True)

    legacy_ro = bool(data.get("read_only", False))
    default_allowed_level = ACCESS_RO if legacy_ro else ACCESS_RW
    all_societes = bool(data.get("all_societes", True))
    raw_sids = data.get("societe_ids") or []
    societe_ids = sorted({int(x) for x in raw_sids if str(x).isdigit()})

    raw_tab_levels = data.get("tab_levels")
    if isinstance(raw_tab_levels, dict):
        tab_levels = {
            t: _normalize_level(raw_tab_levels.get(t), default_allowed_level)
            for t in ALL_TAB_IDS
        }
    else:
        raw_tabs = data.get("allowed_tabs")
        if isinstance(raw_tabs, list):
            tab_levels = {
                t: (default_allowed_level if t in raw_tabs else ACCESS_NONE)
                for t in ALL_TAB_IDS
            }
        else:
            tab_levels = {t: default_allowed_level for t in ALL_TAB_IDS}

    raw_feat_levels = data.get("feature_levels")
    if isinstance(raw_feat_levels, dict):
        feature_levels = {
            f: _normalize_level(
                raw_feat_levels.get(f),
                ACCESS_NONE if f in _OPT_IN_FEATURES else default_allowed_level,
            )
            for f in ALL_FEATURE_IDS
        }
    else:
        raw_feats = data.get("allowed_features")
        if isinstance(raw_feats, list):
            feature_levels = {
                f: (default_allowed_level if f in raw_feats else ACCESS_NONE)
                for f in ALL_FEATURE_IDS
            }
        else:
            feature_levels = {
                f: (ACCESS_NONE if f in _OPT_IN_FEATURES else default_allowed_level)
                for f in ALL_FEATURE_IDS
            }

    allowed_tabs = [t for t in ALL_TAB_IDS if tab_levels[t] != ACCESS_NONE]
    allowed_features = [f for f in ALL_FEATURE_IDS if feature_levels[f] != ACCESS_NONE]
    has_any_write = any(v == ACCESS_RW for v in tab_levels.values()) or any(
        v == ACCESS_RW for v in feature_levels.values()
    )
    read_only = not has_any_write

    return {
        "read_only": read_only,
        "all_societes": all_societes,
        "societe_ids": societe_ids,
        "tab_levels": tab_levels,
        "feature_levels": feature_levels,
        "allowed_tabs": allowed_tabs,
        "allowed_features": allowed_features,
    }


def serialize_permissions(perms: dict[str, Any]) -> str:
    """Sérialise un dictionnaire de permissions normalisé en JSON compact."""
    norm = parse_permissions_json(json.dumps(perms))
    return json.dumps(norm, ensure_ascii=False)


def get_user_permissions(user: Any) -> dict[str, Any]:
    """Retourne les permissions effectives d'un utilisateur."""
    if user is None or is_admin_user(user):
        return default_permissions()
    if is_guest(user):
        p = default_permissions()
        p["read_only"] = True
        p["tab_levels"] = {t: ACCESS_RO for t in ALL_TAB_IDS}
        p["feature_levels"] = _make_levels(ALL_FEATURE_IDS, ro_ids=["tiers", "dashboard"])
        p["allowed_tabs"] = list(ALL_TAB_IDS)
        p["allowed_features"] = ["tiers", "dashboard"]
        return p
    raw = getattr(user, "permissions_json", None)
    return parse_permissions_json(raw)


def get_tab_access(user: Any, tab_id: str) -> str:
    """Retourne le niveau d'accès (`'rw'`, `'ro'` ou `'none'`) pour l'onglet `tab_id`."""
    if user is None or is_admin_user(user):
        return ACCESS_RW
    perms = get_user_permissions(user)
    if tab_id not in ALL_TAB_IDS:
        return ACCESS_RO if (is_guest(user) or perms.get("read_only")) else ACCESS_RW
    return perms["tab_levels"].get(tab_id, ACCESS_RO if perms.get("read_only") else ACCESS_RW)


def get_feature_access(user: Any, feature_id: str) -> str:
    """Retourne le niveau d'accès (`'rw'`, `'ro'` ou `'none'`) pour le module `feature_id`."""
    if user is None or is_admin_user(user):
        return ACCESS_RW
    perms = get_user_permissions(user)
    if feature_id not in ALL_FEATURE_IDS:
        return ACCESS_RO if (is_guest(user) or perms.get("read_only")) else ACCESS_RW
    return perms["feature_levels"].get(feature_id, ACCESS_RO if perms.get("read_only") else ACCESS_RW)


def can_write_tab(user: Any, tab_id: str) -> bool:
    """Retourne True si l'utilisateur a les droits Lecture / Écriture sur l'onglet `tab_id`."""
    return get_tab_access(user, tab_id) == ACCESS_RW


def can_view_all_audit_transactions(user: Any) -> bool:
    """Retourne True si l'utilisateur peut consulter les transactions de tous les utilisateurs
    (administrateur ou droit 'audit_journal' explicitement accordé)."""
    if is_admin_user(user):
        return True
    if user is None or is_guest(user):
        return False
    return get_feature_access(user, "audit_journal") != ACCESS_NONE


def can_authorize_modif_bc_production(user: Any) -> bool:
    """Retourne True si l'utilisateur peut autoriser/refuser une demande de modification de BC avec OF actif
    (administrateur ou droit opt-in 'production_autoriser_modif_bc' en Lecture/Écriture)."""
    if is_admin_user(user):
        return True
    if user is None:
        return True
    if is_guest(user):
        return False
    return can_write_feature(user, "production_autoriser_modif_bc")


def can_validate_caisse_direction_financiere(user: Any) -> bool:
    """Retourne True si l'utilisateur peut valider/rejeter une clôture de caisse ou verser la Caisse Principale en Banque
    (administrateur ou droit opt-in 'direction_financiere_valider_caisse' en Lecture/Écriture)."""
    if is_admin_user(user):
        return True
    if user is None:
        return True
    if is_guest(user):
        return False
    return can_write_feature(user, "direction_financiere_valider_caisse")


def can_approve_derogation_prod_commercial(user: Any) -> bool:
    """Retourne True si l'utilisateur peut donner le Visa Commercial sur une dérogation de lancement production."""
    if is_admin_user(user):
        return True
    if user is None:
        return True
    if is_guest(user):
        return False
    return can_write_feature(user, "commercial_accorder_derogation_prod")


def can_approve_derogation_prod_financier(user: Any) -> bool:
    """Retourne True si l'utilisateur peut donner le Visa Financier sur une dérogation de lancement production."""
    return can_validate_caisse_direction_financiere(user)


def can_write_feature(user: Any, feature_id: str) -> bool:
    """Retourne True si l'utilisateur a les droits Lecture / Écriture sur le module `feature_id`."""
    return get_feature_access(user, feature_id) == ACCESS_RW


def can_write(user: Any, tab_id: Optional[str] = None, feature_id: Optional[str] = None) -> bool:
    """Retourne True si l'utilisateur est autorisé à modifier/ajouter/supprimer."""
    if user is None:
        return True
    if is_admin_user(user):
        return True
    if is_guest(user):
        return False
    if feature_id is not None:
        return can_write_feature(user, feature_id)
    if tab_id is not None:
        return can_write_tab(user, tab_id)
    return not get_user_permissions(user)["read_only"]


def can_access_tab(user: Any, tab_id: str) -> bool:
    """Retourne True si l'utilisateur peut accéder à l'onglet `tab_id` (L/É ou Lecture seule)."""
    return get_tab_access(user, tab_id) != ACCESS_NONE


def can_access_feature(user: Any, feature_id: str) -> bool:
    """Retourne True si l'utilisateur peut accéder au module `feature_id` (L/É ou Lecture seule)."""
    return get_feature_access(user, feature_id) != ACCESS_NONE


def get_allowed_societe_ids(user: Any) -> Optional[list[int]]:
    """Retourne None si tous les dossiers sont accessibles, sinon la liste des IDs autorisés."""
    if user is None or is_admin_user(user):
        return None
    perms = get_user_permissions(user)
    if perms["all_societes"]:
        return None
    return list(perms["societe_ids"])


def can_access_societe(user: Any, societe_id: Optional[int]) -> bool:
    """Retourne True si l'utilisateur a accès au dossier `societe_id`."""
    if user is None or is_admin_user(user) or societe_id is None:
        return True
    perms = get_user_permissions(user)
    if perms["all_societes"]:
        return True
    return societe_id in perms["societe_ids"]


def filter_accessible_societes(user: Any, societes: Iterable[Any]) -> list[Any]:
    """Filtre une liste d'objets `Societe` selon les droits de `user`."""
    if user is None or is_admin_user(user):
        return list(societes)
    perms = get_user_permissions(user)
    if perms["all_societes"]:
        return list(societes)
    allowed = set(perms["societe_ids"])
    return [s for s in societes if getattr(s, "id", None) in allowed]


def format_permissions_summary(user: Any) -> str:
    """Résumé court des droits pour affichage dans la table des utilisateurs."""
    if is_admin_user(user):
        return "🔑 Admin (Accès total)"
    perms = get_user_permissions(user)
    t_lvls = list(perms["tab_levels"].values())
    n_rw = sum(1 for v in t_lvls if v == ACCESS_RW)
    n_ro = sum(1 for v in t_lvls if v == ACCESS_RO)
    n_no = sum(1 for v in t_lvls if v == ACCESS_NONE)
    dossiers = "Tous dossiers" if perms["all_societes"] else f"{len(perms['societe_ids'])} dossier(s)"
    parts = [dossiers]
    if n_rw:
        parts.append(f"✏️ {n_rw} L/É")
    if n_ro:
        parts.append(f"👁️ {n_ro} Lect.")
    if n_no:
        parts.append(f"🚫 {n_no} Refus")
    return " · ".join(parts)
