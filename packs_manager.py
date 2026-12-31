#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
packs_manager.py — Système de Packs / Modules activables à la carte pour GestionDeclarations_Qt.

Permet de conserver une seule application unifiée (1 seul .exe, 1 seule base PostgreSQL/SQLite,
1 seul .gdbackup) tout en activant ou masquant dynamiquement les grands modules métier :
  • socle        : Sociétés, Tiers, Utilisateurs, Sauvegarde, Paramètres (toujours actif)
  • fiscalite    : Déclarations mensuelles DGI, Factures, TEJ, IRPP/IS, Résultat, Immobilisations, Décl. Employeur
  • paie_rh      : Paie mensuelle, Conventions & Grilles, Congés, CNSS Trimestrielle, Imprimés Salariés
  • tresorerie   : Moyens de paiement (Chèques, Espèces, Traites, Virements), Contrats & Échéancier Loyers
  • recouvrement : Recouvrement & Contentieux (Chèques Loi 2024-41, Traites, Workflow, BCT 8 %, Inventaire, Caisse)
"""

import hashlib
import hmac
import logging
from typing import Any, Iterable, Optional

logger = logging.getLogger(__name__)

PACK_SOCLE = "socle"
PACK_FISCALITE = "fiscalite"
PACK_PAIE_RH = "paie_rh"
PACK_TRESORERIE = "tresorerie"
PACK_RECOUVREMENT = "recouvrement"
PACK_COMPTABILITE = "comptabilite"
PACK_COMMERCIAL = "commercial"
PACK_RESTAURATION = "restauration"

ALL_PACKS: list[dict[str, Any]] = [
    {
        "id": PACK_SOCLE,
        "code": "SOC",
        "label": "🏢 Socle Commun (obligatoire)",
        "description": "Sociétés / Dossiers, Fichier Tiers, Utilisateurs & Sécurité, Sauvegarde .gdbackup, Paramètres.",
        "required": True,
    },
    {
        "id": PACK_FISCALITE,
        "code": "FISC",
        "label": "📊 Pack Fiscalité & Facturation",
        "description": "Déclarations Mensuelles DGI (TVA, RS, TFP, FOPROLOS, DC, TCL, Timbre), Factures Achats/Ventes, TEJ XML, IRPP/IS, État de Résultat, Immobilisations, Clôture annuelle.",
        "required": False,
    },
    {
        "id": PACK_PAIE_RH,
        "code": "PAIE",
        "label": "💼 Pack Paie, CNSS & RH",
        "description": "Journal de Paie mensuelle (IRPP/CSS/CNSS), Conventions Collectives & Grilles, Congés & Absences, Déclaration Trimestrielle CNSS (DS/CD), Imprimés Salariés.",
        "required": False,
    },
    {
        "id": PACK_TRESORERIE,
        "code": "TRESO",
        "label": "💳 Pack Trésorerie & Loyers",
        "description": "Moyens de paiement (Impression Chèques, Traites IORT, Virements, Espèces) et Contrats / Échéanciers de Location.",
        "required": False,
    },
    {
        "id": PACK_RECOUVREMENT,
        "code": "RECOV",
        "label": "⚖️ Pack Recouvrement & Contentieux",
        "description": "Dossiers impayés, Chèques Loi 2024-41 (CNP/Papillon), Traites (Protêt/Injonction), Workflow guidé, Intérêts BCT 8 %, Inventaire physique, Remises en caisse, File d'appels & Audit.",
        "required": False,
    },
    {
        "id": PACK_COMPTABILITE,
        "code": "COMPTA",
        "label": "📚 Pack Comptabilité Générale (SCE Tunisie)",
        "description": "Plan Comptable SCE (Classes 1–7), Journaux (ACH/VTE/BQ/CA/PAIE/OD), saisie OD équilibrée, synchronisation auto Factures/Paie/Amortissements, Grand Livre & Lettrage, Balance 6 colonnes et Bilan SCE (PDF & Excel).",
        "required": False,
    },
    {
        "id": PACK_COMMERCIAL,
        "code": "COMM",
        "label": "🛒 Pack Gestion Commerciale, Stock & Production",
        "description": "Cycle Achats & Ventes complet (Devis, BC, BL/BR, Multi-BL → Facture, Avoirs), Règlements alignés DGI/TEJ, Stocks multi-dépôts valorisés (CUMP), Nomenclatures (BOM), Ordres de Fabrication (OF) et Caisse Tactile (POS).",
        "required": False,
    },
    {
        "id": PACK_RESTAURATION,
        "code": "RESTO",
        "label": "🍽️ Pack Restauration (Tables, Serveurs, Cuisine & Wi-Fi)",
        "description": "Plan de salle & tables, serveurs avec PIN & commissions, notes de table ouvertes, multi-cuisines/bars avec imprimantes 80 mm dédiées, écran Cuisine KDS, split bill et terminal serveur mobile Wi-Fi.",
        "required": False,
    },
]

ALL_PACK_IDS: tuple[str, ...] = tuple(p["id"] for p in ALL_PACKS)
_CODE_TO_PACK: dict[str, str] = {p["code"]: p["id"] for p in ALL_PACKS}
_PACK_TO_CODE: dict[str, str] = {p["id"]: p["code"] for p in ALL_PACKS}
_PACK_LABELS: dict[str, str] = {p["id"]: p["label"] for p in ALL_PACKS}

# Préréglages commerciaux en 1 clic
PACK_PRESETS: dict[str, list[str]] = {
    "Pack Intégral (Tous les modules)": [PACK_SOCLE, PACK_FISCALITE, PACK_PAIE_RH, PACK_TRESORERIE, PACK_RECOUVREMENT, PACK_COMPTABILITE, PACK_COMMERCIAL, PACK_RESTAURATION],
    "Pack Restaurant / Café / Salon de Thé": [PACK_SOCLE, PACK_COMMERCIAL, PACK_RESTAURATION, PACK_PAIE_RH, PACK_FISCALITE, PACK_COMPTABILITE],
    "Pack PME Commerciale & Production (Commercial + Fiscalité + Trésorerie + Comptabilité)": [PACK_SOCLE, PACK_COMMERCIAL, PACK_FISCALITE, PACK_TRESORERIE, PACK_COMPTABILITE],
    "Pack Gestion Commerciale, Stock & Production seule": [PACK_SOCLE, PACK_COMMERCIAL],
    "Pack Cabinet Comptable (Fiscalité + Paie + Comptabilité)": [PACK_SOCLE, PACK_FISCALITE, PACK_PAIE_RH, PACK_COMPTABILITE],
    "Pack Comptabilité Générale SCE seule": [PACK_SOCLE, PACK_COMPTABILITE],
    "Pack Fiscalité & Facturation seule": [PACK_SOCLE, PACK_FISCALITE],
    "Pack Paie & RH seule": [PACK_SOCLE, PACK_PAIE_RH],
    "Pack Trésorerie & Recouvrement": [PACK_SOCLE, PACK_TRESORERIE, PACK_RECOUVREMENT],
}

# Mapping onglets barre latérale -> pack requis
TAB_TO_PACK: dict[str, str] = {
    "societes": PACK_SOCLE,
    "retenues": PACK_FISCALITE,
    "tfp": PACK_FISCALITE,
    "dc": PACK_FISCALITE,
    "tva": PACK_FISCALITE,
    "autres": PACK_FISCALITE,
    "factures": PACK_FISCALITE,
    "municipales": PACK_FISCALITE,
    "recap": PACK_FISCALITE,
}

# Mapping features (permissions_manager.ALL_FEATURES) -> pack requis
FEATURE_TO_PACK: dict[str, str] = {
    "tiers": PACK_SOCLE,
    "backup": PACK_SOCLE,
    "parametres": PACK_SOCLE,
    "audit_journal": PACK_SOCLE,
    "export_tej": PACK_FISCALITE,
    "etat_resultat": PACK_FISCALITE,
    "irpp_is": PACK_FISCALITE,
    "dashboard": PACK_FISCALITE,
    "paie": PACK_PAIE_RH,
    "reglements": PACK_TRESORERIE,
    "impression_paiement": PACK_TRESORERIE,
    "recouvrement": PACK_RECOUVREMENT,
    "comptabilite": PACK_COMPTABILITE,
    "commercial": PACK_COMMERCIAL,
    "restauration": PACK_RESTAURATION,
}

# Clé interne de signature pour les clés d'activation de packs (usage éditeur / client)
_PACK_KEY_SECRET = b"GestionDeclarations-Packs-v1-2026-TN"


def _normalize_packs(packs: Optional[Iterable[str]]) -> list[str]:
    if packs is None:
        return list(ALL_PACK_IDS)
    valid = {p.strip().lower() for p in packs if p.strip().lower() in ALL_PACK_IDS}
    valid.add(PACK_SOCLE)
    return [pid for pid in ALL_PACK_IDS if pid in valid]


def get_enabled_packs() -> list[str]:
    """Retourne la liste des packs activés (tous activés par défaut pour rétrocompatibilité)."""
    try:
        from config_manager import get_app_config
        cfg = get_app_config()
        raw = cfg.get("enabled_packs")
        if isinstance(raw, list) and len(raw) > 0:
            return _normalize_packs(raw)
    except Exception as e:
        logger.debug(f"get_enabled_packs fallback: {e}")
    return list(ALL_PACK_IDS)


def set_enabled_packs(packs: Iterable[str]) -> list[str]:
    """Enregistre la liste des packs activés dans `app_state.json` (via `config_manager`)."""
    from config_manager import get_app_config, save_app_config
    norm = _normalize_packs(packs)
    cfg = get_app_config()
    cfg["enabled_packs"] = norm
    save_app_config(cfg)
    return norm


def is_pack_enabled(pack_id: str) -> bool:
    pid = (pack_id or "").strip().lower()
    if pid == PACK_SOCLE:
        return True
    return pid in get_enabled_packs()


def get_societe_enabled_packs(societe_obj: Any = None) -> list[str]:
    """Retourne les packs activés pour un dossier (Societe).

    Si `societe_obj.modules_actifs_json` est renseigné, retourne sa liste normalisée
    (filtrée par les packs globaux autorisés). Sinon retourne `get_enabled_packs()`.
    """
    global_packs = get_enabled_packs()
    if societe_obj is None:
        return global_packs
    raw = getattr(societe_obj, "modules_actifs_json", None)
    if not raw:
        return global_packs
    try:
        import json as _json
        parsed = _json.loads(raw) if isinstance(raw, str) else raw
        if isinstance(parsed, list) and len(parsed) > 0:
            norm = _normalize_packs(parsed)
            return [p for p in norm if p in global_packs or p == PACK_SOCLE]
    except Exception:
        pass
    return global_packs


def set_societe_enabled_packs(societe_obj: Any, packs: Iterable[str]) -> list[str]:
    """Enregistre la liste des modules activés sur un objet `Societe` (champ `modules_actifs_json`)."""
    import json as _json
    norm = _normalize_packs(packs)
    societe_obj.modules_actifs_json = _json.dumps(norm, ensure_ascii=False)
    return norm


def is_pack_enabled_for_societe(pack_id: str, societe_obj: Any = None) -> bool:
    """Vérifie si un module/pack est activé à la fois globalement et pour le dossier donné."""
    pid = (pack_id or "").strip().lower()
    if pid == PACK_SOCLE:
        return True
    return pid in get_societe_enabled_packs(societe_obj)


def get_pack_label(pack_id: str) -> str:
    return _PACK_LABELS.get((pack_id or "").strip().lower(), pack_id)


def get_pack_for_tab(tab_id: str) -> str:
    return TAB_TO_PACK.get((tab_id or "").strip().lower(), PACK_SOCLE)


def get_pack_for_feature(feature_id: str) -> str:
    return FEATURE_TO_PACK.get((feature_id or "").strip().lower(), PACK_SOCLE)


def is_tab_enabled_by_packs(tab_id: str) -> bool:
    return is_pack_enabled(get_pack_for_tab(tab_id))


def is_feature_enabled_by_packs(feature_id: str) -> bool:
    return is_pack_enabled(get_pack_for_feature(feature_id))


def generate_pack_activation_key(packs: Iterable[str], client_tag: str = "") -> str:
    """Génère une clé d'activation signée (HMAC-SHA256) pour un ensemble de packs.
    Format : `GD-<CODES>-<SIG8>` (ex. `GD-FISC-PAIE-A1B2C3D4`)."""
    norm = [p for p in _normalize_packs(packs) if p != PACK_SOCLE]
    codes = [_PACK_TO_CODE[p] for p in norm] if norm else ["SOC"]
    payload = "-".join(codes)
    tag = (client_tag or "").strip().upper()
    msg = f"{payload}|{tag}".encode("utf-8")
    sig = hmac.new(_PACK_KEY_SECRET, msg, hashlib.sha256).hexdigest()[:8].upper()
    return f"GD-{payload}-{sig}"


def decode_pack_activation_key(key: str, client_tag: str = "") -> Optional[list[str]]:
    """Vérifie et décode une clé d'activation signée. Retourne la liste des packs ou `None` si invalide."""
    raw = (key or "").strip().upper()
    parts = [p for p in raw.split("-") if p]
    if len(parts) < 3 or parts[0] != "GD":
        return None
    codes = parts[1:-1]
    if not codes or any(c not in _CODE_TO_PACK for c in codes):
        return None
    packs = [_CODE_TO_PACK[c] for c in codes]
    expected = generate_pack_activation_key(packs, client_tag=client_tag)
    if not hmac.compare_digest(raw, expected):
        return None
    return _normalize_packs(packs)
