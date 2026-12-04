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
    ("tiers",         "👥 Tiers / Bénéficiaires"),
    ("reglements",    "💳 Règlements & Paiements"),
    ("paie",          "💼 Paie & Salaires"),
    ("export_tej",    "📤 Export / Import TEJ"),
    ("etat_resultat", "📑 État de résultat & Bilan"),
    ("irpp_is",       "🏛️ IRPP / IS & Acomptes"),
    ("dashboard",     "📊 Tableau de bord annuel"),
    ("backup",        "💾 Sauvegarde / Restauration"),
    ("parametres",    "⚙️ Paramètres & Configuration"),
]

ALL_FEATURE_IDS: list[str] = [fid for fid, _ in ALL_FEATURES]

# Profils prédéfinis pour configuration rapide en 1 clic
PERMISSION_PROFILES: dict[str, dict[str, Any]] = {
    "Complet (Standard)": {
        "read_only": False,
        "all_societes": True,
        "allowed_tabs": list(ALL_TAB_IDS),
        "allowed_features": list(ALL_FEATURE_IDS),
    },
    "Comptable / Saisie": {
        "read_only": False,
        "all_societes": True,
        "allowed_tabs": list(ALL_TAB_IDS),
        "allowed_features": ["tiers", "reglements", "paie", "export_tej", "etat_resultat", "irpp_is", "dashboard"],
    },
    "Facturation uniquement": {
        "read_only": False,
        "all_societes": True,
        "allowed_tabs": ["societes", "factures", "recap"],
        "allowed_features": ["tiers"],
    },
    "Paie & RH uniquement": {
        "read_only": False,
        "all_societes": True,
        "allowed_tabs": ["societes", "retenues", "tfp"],
        "allowed_features": ["tiers", "paie"],
    },
    "Consultation seule (Lecture seule)": {
        "read_only": True,
        "all_societes": True,
        "allowed_tabs": list(ALL_TAB_IDS),
        "allowed_features": ["tiers", "etat_resultat", "dashboard"],
    },
}


def default_permissions() -> dict[str, Any]:
    """Permissions par défaut (accès complet standard, rétrocompatible)."""
    return {
        "read_only": False,
        "all_societes": True,
        "societe_ids": [],
        "allowed_tabs": list(ALL_TAB_IDS),
        "allowed_features": list(ALL_FEATURE_IDS),
    }


def is_admin_user(user: Any) -> bool:
    return bool(user is not None and getattr(user, "is_admin", False))


def is_guest(user: Any) -> bool:
    return bool(user is not None and getattr(user, "role", None) == "guest")


def parse_permissions_json(raw: Optional[str]) -> dict[str, Any]:
    """Parse et normalise un JSON de permissions."""
    base = default_permissions()
    if not raw or not raw.strip():
        return base
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            return base
    except Exception as e:
        logger.debug(f"parse_permissions_json: JSON invalide ({e})")
        return base

    read_only = bool(data.get("read_only", False))
    all_societes = bool(data.get("all_societes", True))
    raw_sids = data.get("societe_ids") or []
    societe_ids = sorted({int(x) for x in raw_sids if str(x).isdigit()})

    raw_tabs = data.get("allowed_tabs")
    if isinstance(raw_tabs, list):
        allowed_tabs = [t for t in ALL_TAB_IDS if t in raw_tabs]
    else:
        allowed_tabs = list(ALL_TAB_IDS)

    raw_feats = data.get("allowed_features")
    if isinstance(raw_feats, list):
        allowed_features = [f for f in ALL_FEATURE_IDS if f in raw_feats]
    else:
        allowed_features = list(ALL_FEATURE_IDS)

    return {
        "read_only": read_only,
        "all_societes": all_societes,
        "societe_ids": societe_ids,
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
        p["allowed_features"] = ["tiers", "dashboard"]
        return p
    raw = getattr(user, "permissions_json", None)
    return parse_permissions_json(raw)


def can_write(user: Any) -> bool:
    """Retourne True si l'utilisateur est autorisé à modifier/ajouter/supprimer."""
    if user is None:
        return True
    if is_admin_user(user):
        return True
    if is_guest(user):
        return False
    return not get_user_permissions(user)["read_only"]


def can_access_tab(user: Any, tab_id: str) -> bool:
    """Retourne True si l'utilisateur peut accéder à l'onglet `tab_id`."""
    if user is None or is_admin_user(user):
        return True
    if tab_id not in ALL_TAB_IDS:
        return True
    return tab_id in get_user_permissions(user)["allowed_tabs"]


def can_access_feature(user: Any, feature_id: str) -> bool:
    """Retourne True si l'utilisateur peut utiliser le module/menu `feature_id`."""
    if user is None or is_admin_user(user):
        return True
    if feature_id not in ALL_FEATURE_IDS:
        return True
    return feature_id in get_user_permissions(user)["allowed_features"]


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
    mode = "👁️ Lecture seule" if perms["read_only"] else "✏️ Écriture"
    dossiers = "Tous dossiers" if perms["all_societes"] else f"{len(perms['societe_ids'])} dossier(s)"
    tabs = f"{len(perms['allowed_tabs'])}/{len(ALL_TAB_IDS)} onglets"
    return f"{mode} · {dossiers} · {tabs}"
