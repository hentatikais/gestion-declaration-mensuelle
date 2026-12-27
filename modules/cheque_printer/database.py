# -*- coding: utf-8 -*-
"""
modules/cheque_printer/database.py
==================================
Couche d'accès aux données **unifiée SQLAlchemy** (PostgreSQL / SQLite)
utilisant la base de données unique de GestionDeclarations (`models.py` :
`cp_banques`, `cp_comptes`, `cp_modeles`, `cp_echelonnements`, `cp_documents`,
ainsi que les tables partagées `societes` et `tiers`).

Expose une API compatible avec toutes les vues PySide6 de `cheque_printer`
(lignes retournées sous forme de `dict` accessibles par `row["col"]`).
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sys
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, cast

import config_manager
from modules.cheque_printer import societe_context

logger = logging.getLogger(__name__)

# ── Dossier des images de fond (persistant dans APP_DIR, survivant aux MAJ Velopack) ──
def _get_backgrounds_dir() -> str:
    d = config_manager.APP_DIR / "cheque_printer" / "backgrounds"
    try:
        d.mkdir(parents=True, exist_ok=True)
        return str(d)
    except OSError:
        import tempfile
        fb = Path(tempfile.gettempdir()) / "GestionDeclarations" / "cheque_printer" / "backgrounds"
        fb.mkdir(parents=True, exist_ok=True)
        return str(fb)


def _get_bundled_backgrounds_dir() -> Optional[Path]:
    candidates = [
        Path(__file__).resolve().parents[2] / "resources" / "cheque_backgrounds",
    ]
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.insert(0, exe_dir / "resources" / "cheque_backgrounds")
        candidates.insert(1, exe_dir / "_internal" / "resources" / "cheque_backgrounds")
    for c in candidates:
        if c.is_dir():
            return c
    return None


BACKGROUNDS_DIR = _get_backgrounds_dir()

# ── Largeurs par défaut (en mm) & modèles intégrés ────────────────────────────
DEFAULT_LARGEUR_PAR_CLE: dict[str, int] = {
    # Chèque
    "LIEU_DATE": 55, "BENEFICIAIRE": 130, "MONTANT_LETTRES": 125,
    "MONTANT_LETTRES_2": 125, "MONTANT_CHIFFRES": 27, "MONTANT_CHIFFRES_2": 27,
    "PAYABLE_A": 130, "SIGNATURE": 45, "NUMERO": 40,
    # Traite
    "AGENCE_EMETTRICE": 90, "LIEU_DATE_EMISSION": 60, "DATE_ECHEANCE": 30, "DATE_ECHEANCE_2": 26,
    "LIEU_EMISSION": 42, "LIEU_EMISSION_2": 24, "DATE_EMISSION": 30, "DATE_EMISSION_2": 26,
    "RIB_DOMICILIATION": 90, "RIB_BANQUE": 8, "RIB_AGENCE": 12, "RIB_COMPTE": 32, "RIB_CLE": 8,
    "RIB_BANQUE_2": 8, "RIB_AGENCE_2": 12, "RIB_COMPTE_2": 32, "RIB_CLE_2": 8,
    "TIRE_NOM": 65, "TIRE_ADRESSE": 50, "TIREUR_NOM": 55, "DOMICILIATION": 36,
    # Virement
    "TITRE": 150, "LOCALITE": 120, "DATE": 50,
    "DONNEUR_ORDRE_NOM": 150, "DONNEUR_ORDRE_COMPTE": 100, "DONNEUR_ORDRE_BANQUE": 150,
    "BENEFICIAIRE_NOM": 150, "BENEFICIAIRE_RIB": 150, "BENEFICIAIRE_BANQUE": 150,
    "MOTIF": 180, "CACHET": 80,
}
LARGEUR_PAR_DEFAUT = 100
NB_LIGNES_VIREMENT_MAX = 10
for _i in range(1, NB_LIGNES_VIREMENT_MAX + 1):
    DEFAULT_LARGEUR_PAR_CLE[f"LIGNE{_i}_NOM"] = 95
    DEFAULT_LARGEUR_PAR_CLE[f"LIGNE{_i}_BANQUE"] = 28
    DEFAULT_LARGEUR_PAR_CLE[f"LIGNE{_i}_COMPTE"] = 32
    DEFAULT_LARGEUR_PAR_CLE[f"LIGNE{_i}_MONTANT"] = 30
DEFAULT_LARGEUR_PAR_CLE["TOTAL"] = 30

DEFAULT_FIELDS: dict[str, dict[str, Any]] = {
    "cheque": {
        "largeur_mm": 175, "hauteur_mm": 80,
        "champs": [
            {"key": "MONTANT_CHIFFRES", "label": "Montant en chiffres", "x": 145, "y": 10, "size": 12, "bold": True, "align": "left"},
            {"key": "MONTANT_LETTRES", "label": "Montant en lettres", "x": 10, "y": 26, "size": 10, "bold": False, "align": "left"},
            {"key": "MONTANT_LETTRES_2", "label": "Montant en lettres (suite)", "x": 10, "y": 34, "size": 10, "bold": False, "align": "left"},
            {"key": "BENEFICIAIRE", "label": "Bénéficiaire (Au Bénéfice de)", "x": 15, "y": 44, "size": 11, "bold": True, "align": "left"},
            {"key": "LIEU_DATE", "label": "Lieu et date (près de la signature)", "x": 128, "y": 62, "size": 10, "bold": False, "align": "left"},
            {"key": "SIGNATURE", "label": "Signature", "x": 155, "y": 70, "size": 9, "bold": False, "align": "left"},
            {"key": "PAYABLE_A", "label": "Payable à (uniquement si non pré-imprimé)", "x": 15, "y": 55, "size": 9, "bold": False, "align": "left"},
        ],
    },
    "traite": {
        "largeur_mm": 210, "hauteur_mm": 95,
        "champs": [
            {"key": "NUMERO", "label": "N° traite", "x": 15, "y": 8, "size": 10, "bold": True, "align": "left"},
            {"key": "AGENCE_EMETTRICE", "label": "Agence émettrice", "x": 15, "y": 16, "size": 9, "bold": False, "align": "left"},
            {"key": "LIEU_EMISSION", "label": "Lieu d'émission", "x": 130, "y": 8, "size": 10, "bold": False, "align": "left"},
            {"key": "DATE_EMISSION", "label": "Date d'émission", "x": 130, "y": 15, "size": 10, "bold": False, "align": "left"},
            {"key": "DATE_ECHEANCE", "label": "Date d'échéance", "x": 130, "y": 22, "size": 10, "bold": True, "align": "left"},
            {"key": "RIB_DOMICILIATION", "label": "RIB / domiciliation bancaire (chiffres)", "x": 15, "y": 46, "size": 10, "bold": False, "align": "left"},
            {"key": "MONTANT_CHIFFRES", "label": "Montant en chiffres", "x": 150, "y": 30, "size": 12, "bold": True, "align": "left"},
            {"key": "MONTANT_LETTRES", "label": "Montant en lettres", "x": 15, "y": 32, "size": 10, "bold": False, "align": "left"},
            {"key": "MONTANT_LETTRES_2", "label": "Montant en lettres (suite)", "x": 15, "y": 40, "size": 10, "bold": False, "align": "left"},
            {"key": "TIRE_NOM", "label": "Nom du tiré (celui qui doit payer)", "x": 15, "y": 55, "size": 10, "bold": True, "align": "left"},
            {"key": "TIRE_ADRESSE", "label": "Adresse du tiré", "x": 15, "y": 62, "size": 9, "bold": False, "align": "left"},
            {"key": "BENEFICIAIRE_NOM", "label": "Bénéficiaire (à l'ordre de qui payer)", "x": 15, "y": 70, "size": 9, "bold": False, "align": "left"},
            {"key": "DOMICILIATION", "label": "Domiciliation bancaire (texte)", "x": 15, "y": 78, "size": 9, "bold": False, "align": "left"},
            {"key": "SIGNATURE", "label": "Signature du tireur", "x": 150, "y": 82, "size": 9, "bold": False, "align": "left"},
            {"key": "LIEU_DATE_EMISSION", "label": "Lieu et date d'émission (ancien champ combiné)", "x": 130, "y": 8, "size": 10, "bold": False, "align": "left"},
        ],
    },
    "virement": {
        "largeur_mm": 210, "hauteur_mm": 297,
        "champs": [
            {"key": "TITRE", "label": "Titre du document", "x": 65, "y": 15, "size": 15, "bold": True, "align": "left"},
            {"key": "AGENCE_EMETTRICE", "label": "Agence émettrice", "x": 15, "y": 30, "size": 10, "bold": False, "align": "left"},
            {"key": "LOCALITE", "label": "Localité", "x": 15, "y": 38, "size": 10, "bold": False, "align": "left"},
            {"key": "DATE", "label": "Date", "x": 150, "y": 38, "size": 10, "bold": False, "align": "left"},
            {"key": "DONNEUR_ORDRE_NOM", "label": "Nom donneur d'ordre", "x": 15, "y": 55, "size": 10, "bold": True, "align": "left"},
            {"key": "DONNEUR_ORDRE_COMPTE", "label": "N° compte donneur d'ordre", "x": 15, "y": 63, "size": 10, "bold": False, "align": "left"},
            {"key": "DONNEUR_ORDRE_BANQUE", "label": "Banque du donneur d'ordre", "x": 15, "y": 71, "size": 10, "bold": False, "align": "left"},
            {"key": "BENEFICIAIRE_NOM", "label": "Nom bénéficiaire", "x": 15, "y": 90, "size": 10, "bold": True, "align": "left"},
            {"key": "BENEFICIAIRE_RIB", "label": "RIB bénéficiaire", "x": 15, "y": 98, "size": 10, "bold": False, "align": "left"},
            {"key": "BENEFICIAIRE_BANQUE", "label": "Banque bénéficiaire", "x": 15, "y": 106, "size": 10, "bold": False, "align": "left"},
            {"key": "MONTANT_CHIFFRES", "label": "Montant en chiffres", "x": 140, "y": 125, "size": 12, "bold": True, "align": "left"},
            {"key": "MONTANT_LETTRES", "label": "Montant en lettres", "x": 15, "y": 125, "size": 10, "bold": False, "align": "left"},
            {"key": "MONTANT_LETTRES_2", "label": "Montant en lettres (suite)", "x": 15, "y": 133, "size": 10, "bold": False, "align": "left"},
            {"key": "MOTIF", "label": "Motif du virement", "x": 15, "y": 150, "size": 9, "bold": False, "align": "left"},
            {"key": "CACHET", "label": "Cachet de la société", "x": 15, "y": 250, "size": 9, "bold": False, "align": "left"},
            {"key": "SIGNATURE", "label": "Signature autorisée", "x": 140, "y": 250, "size": 9, "bold": False, "align": "left"},
        ],
    },
}
for _cfg in DEFAULT_FIELDS.values():
    for _champ in _cfg["champs"]:
        _champ.setdefault("largeur", DEFAULT_LARGEUR_PAR_CLE.get(_champ["key"], LARGEUR_PAR_DEFAUT))

NOM_VIREMENT_AMEN = "Amen Bank - Ordre de virement (4 bénéficiaires)"
NOM_TRAITE_IORT = "Traite officielle Tunisie (IORT)"
CASES_COMPTE_AMEN_MM = [25.9, 30.95, 40.95, 45.45, 49.95, 60.25, 65.4, 70.55, 75.6, 80.6, 85.6]


def champs_traite_iort() -> list[dict[str, Any]]:
    """Coordonnées en mm calibrées sur la lettre de change officielle tunisienne (IORT — NT 112.23, 175 × 105 mm)."""
    return [
        # Zone haute
        _champ_modele("LIEU_EMISSION", "Lieu de création (haut)", 91.3, 14.1, 9, False, 42),
        _champ_modele("DATE_ECHEANCE", "Date d'échéance (haut)", 55.9, 19.7, 10, True, 28),
        _champ_modele("DATE_EMISSION", "Date de création (haut)", 91.2, 19.7, 10, False, 28),
        _champ_modele("RIB_BANQUE", "RIB - Code banque (haut)", 52.1, 28.3, 10, False, 8),
        _champ_modele("RIB_AGENCE", "RIB - Code agence (haut)", 62.5, 28.3, 10, False, 12),
        _champ_modele("RIB_COMPTE", "RIB - N° compte (haut)", 79.9, 28.3, 10, False, 32),
        _champ_modele("RIB_CLE", "RIB - Clé (haut)", 117.5, 28.3, 10, False, 8),
        _champ_modele("MONTANT_CHIFFRES", "Montant en chiffres (haut)", 138.7, 28.3, 11, True, 34),
        # Zone centrale
        _champ_modele("BENEFICIAIRE_NOM", "Bénéficiaire (à l'ordre de)", 47.4, 45.9, 10, True, 85),
        _champ_modele("MONTANT_CHIFFRES_2", "Montant en chiffres (milieu)", 138.9, 42.9, 11, True, 34),
        _champ_modele("MONTANT_LETTRES", "Montant en toutes lettres", 17.0, 51.9, 9, False, 150),
        # Zone basse (rappel dates, RIB bas, tiré & domiciliation)
        _champ_modele("LIEU_EMISSION_2", "Lieu de création (bas)", 9.7, 61.8, 9, False, 24),
        _champ_modele("DATE_EMISSION_2", "Date de création (bas)", 35.7, 61.8, 9, False, 25),
        _champ_modele("DATE_ECHEANCE_2", "Date d'échéance (bas)", 62.9, 61.8, 9, True, 25),
        _champ_modele("TIRE_NOM", "Nom du tiré", 107.8, 61.8, 9, True, 62),
        _champ_modele("RIB_BANQUE_2", "RIB - Code banque (bas)", 4.7, 72.2, 9, False, 8),
        _champ_modele("RIB_AGENCE_2", "RIB - Code agence (bas)", 12.5, 72.2, 9, False, 12),
        _champ_modele("RIB_COMPTE_2", "RIB - N° compte (bas)", 31.8, 72.2, 9, False, 32),
        _champ_modele("RIB_CLE_2", "RIB - Clé (bas)", 69.3, 72.2, 9, False, 8),
        _champ_modele("DOMICILIATION", "Domiciliation bancaire", 141.0, 74.5, 9, False, 32),
        _champ_modele("TIRE_ADRESSE", "Adresse du tiré", 93.2, 78.6, 9, False, 46),
        _champ_modele("TIREUR_NOM", "Nom du tireur (bas)", 54.7, 88.0, 9, False, 40),
    ]


def _champ_modele(key, label, x, y, size=9, bold=False, largeur=None):
    return {
        "key": key, "label": label, "x": x, "y": y, "size": size, "bold": bold,
        "align": "left",
        "largeur": largeur if largeur is not None else DEFAULT_LARGEUR_PAR_CLE.get(key, LARGEUR_PAR_DEFAUT),
    }


def champs_virement_amen() -> list[dict[str, Any]]:
    champs = [
        _champ_modele("DONNEUR_ORDRE_NOM", "Donneur d'ordre (cadre)", 10, 13.5, 10, True, 76),
        _champ_modele("DONNEUR_ORDRE_COMPTE", "N° de compte du donneur d'ordre", 24.5, 34.5, 10, False, 70),
        _champ_modele("LOCALITE", "Localité (avant « le »)", 98.5, 7, 10, False, 26),
        _champ_modele("DATE", "Date (après « le »)", 132, 7, 10, False, 40),
        _champ_modele("AGENCE_EMETTRICE", "Agence de ...", 117, 33, 10, False, 80),
    ]
    for i, y in enumerate((62, 72, 82, 92), start=1):
        champs += [
            _champ_modele(f"LIGNE{i}_NOM", f"Bénéficiaire {i} - nom et prénom", 9.5, y, 9, False, 89),
            {**_champ_modele(f"LIGNE{i}_BANQUE", f"Bénéficiaire {i} - banque", 100.0, y, 9, False, 25.5), "align": "center"},
            {**_champ_modele(f"LIGNE{i}_COMPTE", f"Bénéficiaire {i} - n° de compte", 127.0, y, 10, False, 40.0), "align": "center"},
            _champ_modele(f"LIGNE{i}_MONTANT", f"Bénéficiaire {i} - montant", 169, y, 9, False, 28),
        ]
    champs += [
        _champ_modele("TOTAL", "Total", 169, 101.5, 10, True, 28),
        _champ_modele("MOTIF", "Objet du virement", 35, 104.5, 9, False, 118),
        _champ_modele("MONTANT_LETTRES", "Montant en toutes lettres", 44, 109.5, 8.5, False, 113),
        _champ_modele("MONTANT_LETTRES_2", "Montant en toutes lettres (suite)", 44, 114.2, 8.5, False, 113),
    ]
    for c in champs:
        cle = str(c.get("key", ""))
        if cle == "DONNEUR_ORDRE_COMPTE":
            c["cases_x_mm"] = list(CASES_COMPTE_AMEN_MM)
            c["y"] = 35.8
        elif re.fullmatch(r"LIGNE\d+_COMPTE", cle):
            c["reduire_pour_tenir"] = True
            c["taille_min"] = 6.5
        elif re.fullmatch(r"LIGNE\d+_(BANQUE|MONTANT)", cle):
            c["reduire_pour_tenir"] = True
            c["taille_min"] = 6
    return champs


# ── Gestionnaire de connexion SQLAlchemy unifié ───────────────────────────────
_db_manager: Any = None


def set_db_manager(db_manager: Any) -> None:
    """Rattache le `DatabaseManager` unique de GestionDeclarations."""
    global _db_manager, BACKGROUNDS_DIR
    # Déballer QtDBManager si nécessaire
    if hasattr(db_manager, "_db") and db_manager._db is not None:
        _db_manager = db_manager._db
    else:
        _db_manager = db_manager
    BACKGROUNDS_DIR = _get_backgrounds_dir()


def _get_manager() -> Any:
    if _db_manager is None:
        raise RuntimeError("modules.cheque_printer.database: DatabaseManager non initialisé (appeler set_db_manager).")
    return _db_manager


@contextmanager
def _session_scope():
    mgr = _get_manager()
    session = mgr.get_session()
    if session is None:
        raise RuntimeError("Impossible d'obtenir une session SQLAlchemy.")
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db() -> None:
    """Garantit la création des tables `cp_*` et des modèles par défaut (idempotent)."""
    global BACKGROUNDS_DIR
    BACKGROUNDS_DIR = _get_backgrounds_dir()
    mgr = _get_manager()
    if hasattr(mgr, "ensure_tables_created"):
        mgr.ensure_tables_created()

    from models import CpModele
    with _session_scope() as s:
        for type_doc, cfg in DEFAULT_FIELDS.items():
            if s.query(CpModele).filter_by(type=type_doc).count() == 0:
                s.add(CpModele(
                    type=type_doc,
                    nom=f"Modèle standard - {type_doc}",
                    banque_id=None,
                    largeur_mm=cfg["largeur_mm"],
                    hauteur_mm=cfg["hauteur_mm"],
                    champs_json=json.dumps(cfg["champs"], ensure_ascii=False),
                    par_defaut=True,
                ))

        nom_complet = "Ordre de virement complet (signature)"
        if s.query(CpModele).filter_by(type="virement", nom=nom_complet).count() == 0:
            cfg = DEFAULT_FIELDS["virement"]
            s.add(CpModele(
                type="virement",
                nom=nom_complet,
                banque_id=None,
                largeur_mm=cfg["largeur_mm"],
                hauteur_mm=cfg["hauteur_mm"],
                champs_json=json.dumps(cfg["champs"], ensure_ascii=False),
                par_defaut=False,
            ))

        amen_row = s.query(CpModele).filter_by(type="virement", nom=NOM_VIREMENT_AMEN).first()
        if amen_row is None:
            s.add(CpModele(
                type="virement",
                nom=NOM_VIREMENT_AMEN,
                banque_id=None,
                largeur_mm=210.0,
                hauteur_mm=142.2,
                champs_json=json.dumps(champs_virement_amen(), ensure_ascii=False),
                fond_image="fond_amen_rib_large.jpeg" if resoudre_fond("fond_amen_rib_large.jpeg") else None,
                par_defaut=False,
            ))
        else:
            # Migration douce : agrandir la colonne RIB (x=127, largeur=40, police 10pt) et ajuster montant en lettres
            try:
                old_champs = json.loads(amen_row.champs_json or "[]")
                needs_mig = any(
                    c.get("key") == "LIGNE1_COMPTE" and float(c.get("largeur", 0) or 0) <= 32.0
                    for c in old_champs if isinstance(c, dict)
                )
                if needs_mig:
                    fresh_by_key = {c["key"]: c for c in champs_virement_amen()}
                    updated = []
                    for c in old_champs:
                        k = c.get("key") if isinstance(c, dict) else None
                        if k in fresh_by_key and (
                            re.fullmatch(r"LIGNE\d+_(BANQUE|COMPTE)", str(k))
                            or k in ("MONTANT_LETTRES", "MONTANT_LETTRES_2")
                        ):
                            updated.append(fresh_by_key[k])
                        else:
                            updated.append(c)
                    amen_row.champs_json = json.dumps(updated, ensure_ascii=False)
            except Exception:
                pass

        if s.query(CpModele).filter_by(type="traite", nom=NOM_TRAITE_IORT).count() == 0:
            s.add(CpModele(
                type="traite",
                nom=NOM_TRAITE_IORT,
                banque_id=None,
                largeur_mm=175.0,
                hauteur_mm=105.0,
                champs_json=json.dumps(champs_traite_iort(), ensure_ascii=False),
                fond_image=None,
                par_defaut=True,
            ))

        # Nettoyer automatiquement d'éventuels doublons de comptes (ex. ancien import sans dossier)
        _deduplicate_comptes_in_session(s)


# ── Helpers de conversion ORM -> dict ─────────────────────────────────────────
def _banque_dict(b) -> dict[str, Any]:
    return {"id": b.id, "nom": b.nom, "code": b.code or ""}


def _compte_dict(c, banque_nom: str = "") -> dict[str, Any]:
    return {
        "id": c.id,
        "banque_id": c.banque_id,
        "societe_id": c.societe_id,
        "numero": c.numero or "",
        "titulaire": c.titulaire or "",
        "rib": c.rib or "",
        "agence": c.agence or "",
        "actif": 1 if c.actif else 0,
        "banque_nom": banque_nom or (c.banque.nom if c.banque else ""),
    }


def _tiers_type_str(t) -> str:
    if getattr(t, "is_fournisseur", False):
        return "fournisseur"
    if getattr(t, "is_client", False):
        return "client"
    raw = getattr(t, "type_tiers", None)
    val = (raw.value if hasattr(raw, "value") else str(raw or "")).lower()
    return "client" if "client" in val else "fournisseur"


def _tiers_dict(t) -> dict[str, Any]:
    return {
        "id": t.id,
        "type": _tiers_type_str(t),
        "nom": t.nom or "",
        "adresse": t.adresse or "",
        "telephone": t.telephone or "",
        "matricule_fiscal": t.identifiant_fiscal or "",
        "rib": getattr(t, "rib", None) or "",
        "banque_beneficiaire": getattr(t, "banque_beneficiaire", None) or "",
        "actif": 1,
    }


def _modele_dict(m) -> dict[str, Any]:
    return {
        "id": m.id,
        "type": m.type,
        "nom": m.nom,
        "banque_id": m.banque_id,
        "largeur_mm": float(m.largeur_mm),
        "hauteur_mm": float(m.hauteur_mm),
        "champs_json": m.champs_json,
        "plafond": m.plafond,
        "date_expiration": m.date_expiration,
        "fond_image": m.fond_image,
        "par_defaut": 1 if m.par_defaut else 0,
    }


def _doc_dict(d, tiers_nom: Optional[str] = None, compte_numero: Optional[str] = None,
              banque_nom: Optional[str] = None, modele_nom: Optional[str] = None) -> dict[str, Any]:
    return {
        "id": d.id,
        "type": d.type,
        "societe_id": d.societe_id,
        "modele_id": d.modele_id,
        "compte_id": d.compte_id,
        "tiers_id": d.tiers_id,
        "numero": d.numero,
        "montant": float(d.montant or 0.0),
        "montant_lettres": d.montant_lettres,
        "date_emission": d.date_emission,
        "date_echeance": d.date_echeance,
        "lieu": d.lieu,
        "motif": d.motif,
        "statut": d.statut or "imprime",
        "donnees_json": d.donnees_json,
        "lignes_json": d.lignes_json,
        "date_impression": d.date_impression,
        "created_at": d.created_at,
        "echelonnement_id": d.echelonnement_id,
        "numero_echeance": d.numero_echeance,
        "total_echeances": d.total_echeances,
        "tiers_nom_snapshot": d.tiers_nom_snapshot,
        "tiers_rib_snapshot": d.tiers_rib_snapshot,
        "tiers_banque_beneficiaire_snapshot": d.tiers_banque_beneficiaire_snapshot,
        "tiers_adresse_snapshot": d.tiers_adresse_snapshot,
        "compte_numero_snapshot": d.compte_numero_snapshot,
        "compte_titulaire_snapshot": d.compte_titulaire_snapshot,
        "compte_rib_snapshot": d.compte_rib_snapshot,
        "compte_agence_snapshot": d.compte_agence_snapshot,
        "banque_nom_snapshot": d.banque_nom_snapshot,
        "tiers_nom": tiers_nom if tiers_nom is not None else d.tiers_nom_snapshot,
        "compte_numero": compte_numero if compte_numero is not None else d.compte_numero_snapshot,
        "banque_nom": banque_nom if banque_nom is not None else d.banque_nom_snapshot,
        "modele_nom": modele_nom,
    }


# ── Sociétés (lecture seule depuis la table partagée `societes`) ──────────────
def list_societes() -> list[dict[str, Any]]:
    from models import Societe
    with _session_scope() as s:
        rows = s.query(Societe).filter(Societe.is_active == True).order_by(Societe.raison_sociale).all()  # noqa: E712
        return [{"id": r.id, "nom": r.raison_sociale, "actif": 1} for r in rows]


# ── Banques ───────────────────────────────────────────────────────────────────
def list_banques() -> list[dict[str, Any]]:
    from models import CpBanque
    with _session_scope() as s:
        return [_banque_dict(b) for b in s.query(CpBanque).order_by(CpBanque.nom).all()]


def add_banque(nom: str, code: str = "") -> int:
    from models import CpBanque
    with _session_scope() as s:
        b = CpBanque(nom=nom.strip(), code=(code or "").strip())
        s.add(b)
        s.flush()
        return cast(int, b.id)


def update_banque(banque_id: int, nom: str, code: str) -> None:
    from models import CpBanque
    with _session_scope() as s:
        b = s.query(CpBanque).filter_by(id=banque_id).first()
        if b:
            b.nom = nom.strip()
            b.code = (code or "").strip()


def delete_banque(banque_id: int) -> None:
    from models import CpBanque
    with _session_scope() as s:
        b = s.query(CpBanque).filter_by(id=banque_id).first()
        if b:
            s.delete(b)


# ── Comptes ───────────────────────────────────────────────────────────────────
def list_comptes(societe_id: Optional[int] = None) -> list[dict[str, Any]]:
    from models import CpBanque, CpCompte
    sid = societe_id if societe_id is not None else societe_context.courante_id()
    with _session_scope() as s:
        q = s.query(CpCompte, CpBanque.nom).join(CpBanque, CpBanque.id == CpCompte.banque_id)
        if sid is not None:
            q = q.filter(CpCompte.societe_id == sid)
        q = q.order_by(CpBanque.nom, CpCompte.numero)
        return [_compte_dict(c, b_nom) for c, b_nom in q.all()]


def add_compte(banque_id: int, numero: str, titulaire: str, rib: str = "",
               agence: str = "", societe_id: Optional[int] = None) -> int:
    from models import CpCompte
    sid = societe_id if societe_id is not None else societe_context.courante_id()
    with _session_scope() as s:
        c = CpCompte(
            banque_id=banque_id, societe_id=sid, numero=numero,
            titulaire=titulaire, rib=rib, agence=agence, actif=True,
        )
        s.add(c)
        s.flush()
        return cast(int, c.id)


def update_compte(compte_id: int, banque_id: int, numero: str, titulaire: str,
                  rib: str, agence: str, actif: int = 1) -> None:
    from models import CpCompte
    with _session_scope() as s:
        c = s.query(CpCompte).filter_by(id=compte_id).first()
        if c:
            c.banque_id = banque_id
            c.numero = numero
            c.titulaire = titulaire
            c.rib = rib
            c.agence = agence
            c.actif = bool(actif)


def delete_compte(compte_id: int) -> None:
    from models import CpCompte
    with _session_scope() as s:
        c = s.query(CpCompte).filter_by(id=compte_id).first()
        if c:
            s.delete(c)


# ── Tiers (partagés directement avec la table `tiers` de GestionDeclarations) ─
def list_tiers(type_filter: Optional[str] = None) -> list[dict[str, Any]]:
    from models import Societe, Tiers
    sid = societe_context.courante_id()
    with _session_scope() as s:
        q = s.query(Tiers)
        if sid is not None:
            q = q.filter(
                (Tiers.societe_id == sid)
                | (Tiers.societe_id.is_(None))
                | (Tiers.societes_associees.any(Societe.id == sid))
            )
        rows = q.order_by(Tiers.nom).all()
        out = [_tiers_dict(t) for t in rows]
        if type_filter:
            out = [r for r in out if r["type"] == type_filter]
        return out


def get_tiers(tiers_id: int) -> Optional[dict[str, Any]]:
    from models import Tiers
    with _session_scope() as s:
        t = s.query(Tiers).filter_by(id=tiers_id).first()
        return _tiers_dict(t) if t else None


def add_tiers(type_: str, nom: str, adresse: str = "", telephone: str = "",
              matricule_fiscal: str = "", rib: str = "", banque_beneficiaire: str = "") -> int:
    from models import Tiers, TypeTiers
    sid = societe_context.courante_id()
    is_cli = (type_ == "client")
    with _session_scope() as s:
        t = Tiers(
            societe_id=sid,
            type_tiers=TypeTiers.CLIENT if is_cli else TypeTiers.FOURNISSEUR,
            is_fournisseur=not is_cli,
            is_client=is_cli,
            nom=nom.strip(),
            adresse=adresse or None,
            telephone=telephone or None,
            identifiant_fiscal=matricule_fiscal or None,
            rib=rib or None,
            banque_beneficiaire=banque_beneficiaire or None,
        )
        s.add(t)
        s.flush()
        return cast(int, t.id)


def update_tiers(tiers_id: int, type_: str, nom: str, adresse: str, telephone: str,
                 matricule_fiscal: str, rib: str, banque_beneficiaire: str, actif: int = 1) -> None:
    from models import Tiers
    is_cli = (type_ == "client")
    with _session_scope() as s:
        t = s.query(Tiers).filter_by(id=tiers_id).first()
        if t:
            # Préserver les rôles existants (multi-rôles, Salarié, Bailleur) : ajout non destructif
            if is_cli:
                t.is_client = True
            else:
                t.is_fournisseur = True
            t.nom = nom.strip()
            t.adresse = adresse or None
            t.telephone = telephone or None
            t.identifiant_fiscal = matricule_fiscal or None
            t.rib = rib or None
            t.banque_beneficiaire = banque_beneficiaire or None


def delete_tiers(tiers_id: int) -> None:
    from models import Tiers
    db_mgr = _db_manager
    if db_mgr is not None and hasattr(db_mgr, "check_tiers_deletable"):
        ok_del, reason = db_mgr.check_tiers_deletable(tiers_id)
        if not ok_del:
            raise ValueError(reason or "Impossible de supprimer ce tiers car il est lié à des pièces existantes.")
    with _session_scope() as s:
        t = s.query(Tiers).filter_by(id=tiers_id).first()
        if t:
            s.delete(t)


# ── Modèles d'impression & images de fond ─────────────────────────────────────
def enregistrer_fond_modele(source_path: Optional[str]) -> Optional[str]:
    if not source_path or not os.path.isfile(source_path):
        return None
    bg_dir = _get_backgrounds_dir()
    if os.path.dirname(os.path.abspath(source_path)) == os.path.abspath(bg_dir):
        return os.path.basename(source_path)
    ext = os.path.splitext(source_path)[1].lower() or ".png"
    nom_fichier = f"fond_{uuid.uuid4().hex}{ext}"
    shutil.copyfile(source_path, os.path.join(bg_dir, nom_fichier))
    return nom_fichier


def resoudre_fond(fond_image: Optional[str]) -> Optional[str]:
    if not fond_image:
        return None
    bg_dir = _get_backgrounds_dir()
    candidat = os.path.join(bg_dir, fond_image)
    if os.path.isfile(candidat):
        return candidat
    if os.path.isabs(fond_image) and os.path.isfile(fond_image):
        return fond_image
    nom = os.path.basename(fond_image)
    candidat = os.path.join(bg_dir, nom)
    if os.path.isfile(candidat):
        return candidat
    bundled = _get_bundled_backgrounds_dir()
    if bundled is not None:
        b_cand = bundled / nom
        if b_cand.is_file():
            return str(b_cand)
    return None


def list_modeles(type_filter: Optional[str] = None) -> list[dict[str, Any]]:
    from models import CpModele
    with _session_scope() as s:
        q = s.query(CpModele)
        if type_filter:
            q = q.filter_by(type=type_filter).order_by(CpModele.nom)
        else:
            q = q.order_by(CpModele.type, CpModele.nom)
        return [_modele_dict(m) for m in q.all()]


def get_modele(modele_id: int) -> Optional[dict[str, Any]]:
    from models import CpModele
    with _session_scope() as s:
        m = s.query(CpModele).filter_by(id=modele_id).first()
        return _modele_dict(m) if m else None


def add_modele(type_: str, nom: str, banque_id: Optional[int], largeur_mm: float, hauteur_mm: float,
               champs: Any, plafond: Optional[float] = None, date_expiration: Optional[str] = None,
               fond_image: Optional[str] = None) -> int:
    from models import CpModele
    with _session_scope() as s:
        m = CpModele(
            type=type_, nom=nom, banque_id=banque_id,
            largeur_mm=float(largeur_mm), hauteur_mm=float(hauteur_mm),
            champs_json=json.dumps(champs, ensure_ascii=False),
            plafond=plafond, date_expiration=date_expiration, fond_image=fond_image,
        )
        s.add(m)
        s.flush()
        return cast(int, m.id)


def update_modele(modele_id: int, nom: str, banque_id: Optional[int], largeur_mm: float,
                  hauteur_mm: float, champs: Any, plafond: Optional[float] = None,
                  date_expiration: Optional[str] = None, fond_image: Optional[str] = None,
                  conserver_fond_existant: bool = False) -> None:
    from models import CpModele
    with _session_scope() as s:
        m = s.query(CpModele).filter_by(id=modele_id).first()
        if not m:
            return
        if conserver_fond_existant and fond_image is None:
            fond_image = m.fond_image
        m.nom = nom
        m.banque_id = banque_id
        m.largeur_mm = float(largeur_mm)
        m.hauteur_mm = float(hauteur_mm)
        m.champs_json = json.dumps(champs, ensure_ascii=False)
        m.plafond = plafond
        m.date_expiration = date_expiration
        m.fond_image = fond_image


def delete_modele(modele_id: int) -> None:
    from models import CpModele
    with _session_scope() as s:
        m = s.query(CpModele).filter_by(id=modele_id).first()
        if m:
            s.delete(m)


def duplicate_modele(modele_id: int, nouveau_nom: str) -> Optional[int]:
    m = get_modele(modele_id)
    if not m:
        return None
    return add_modele(
        m["type"], nouveau_nom, m["banque_id"], m["largeur_mm"], m["hauteur_mm"],
        json.loads(m["champs_json"]), m["plafond"], m["date_expiration"], m["fond_image"],
    )


# ── Snapshots & Documents / Historique ────────────────────────────────────────
def _snapshot_tiers(session, tiers_id: Optional[int]) -> dict[str, Optional[str]]:
    vide: dict[str, Optional[str]] = {"nom": None, "rib": None, "banque_beneficiaire": None, "adresse": None}
    if not tiers_id:
        return vide
    from models import Tiers
    t = session.query(Tiers).filter_by(id=tiers_id).first()
    if not t:
        return vide
    return {
        "nom": t.nom,
        "rib": getattr(t, "rib", None),
        "banque_beneficiaire": getattr(t, "banque_beneficiaire", None),
        "adresse": t.adresse,
    }


def _snapshot_compte(session, compte_id: Optional[int]) -> dict[str, Optional[str]]:
    vide: dict[str, Optional[str]] = {"numero": None, "titulaire": None, "rib": None, "agence": None, "banque_nom": None}
    if not compte_id:
        return vide
    from models import CpBanque, CpCompte
    row = (
        session.query(CpCompte, CpBanque.nom)
        .outerjoin(CpBanque, CpBanque.id == CpCompte.banque_id)
        .filter(CpCompte.id == compte_id)
        .first()
    )
    if not row:
        return vide
    c, b_nom = row
    return {
        "numero": c.numero, "titulaire": c.titulaire, "rib": c.rib,
        "agence": c.agence, "banque_nom": b_nom,
    }


def add_document(type_: str, modele_id: Optional[int], compte_id: Optional[int], tiers_id: Optional[int],
                 numero: Optional[str], montant: float, montant_lettres: str, date_emission: Optional[str],
                 date_echeance: Optional[str], lieu: Optional[str], motif: Optional[str],
                 donnees_extra: Optional[dict] = None, statut: str = "imprime",
                 echelonnement_id: Optional[int] = None, numero_echeance: Optional[int] = None,
                 total_echeances: Optional[int] = None, lignes: Optional[list] = None,
                 societe_id: Optional[int] = None) -> int:
    from models import CpCompte, CpDocument
    now = datetime.now().isoformat(timespec="seconds")
    with _session_scope() as s:
        t = _snapshot_tiers(s, tiers_id)
        c = _snapshot_compte(s, compte_id)
        sid = societe_id
        if sid is None and compte_id:
            comp = s.query(CpCompte).filter_by(id=compte_id).first()
            if comp:
                sid = comp.societe_id
        if sid is None:
            sid = societe_context.courante_id()

        d = CpDocument(
            type=type_, societe_id=sid, modele_id=modele_id, compte_id=compte_id, tiers_id=tiers_id,
            numero=numero, montant=float(montant), montant_lettres=montant_lettres,
            date_emission=date_emission, date_echeance=date_echeance, lieu=lieu, motif=motif,
            statut=statut,
            donnees_json=json.dumps(donnees_extra or {}, ensure_ascii=False),
            lignes_json=json.dumps(lignes, ensure_ascii=False) if lignes else None,
            date_impression=now, created_at=now,
            echelonnement_id=echelonnement_id, numero_echeance=numero_echeance, total_echeances=total_echeances,
            tiers_nom_snapshot=t["nom"], tiers_rib_snapshot=t["rib"],
            tiers_banque_beneficiaire_snapshot=t["banque_beneficiaire"], tiers_adresse_snapshot=t["adresse"],
            compte_numero_snapshot=c["numero"], compte_titulaire_snapshot=c["titulaire"],
            compte_rib_snapshot=c["rib"], compte_agence_snapshot=c["agence"], banque_nom_snapshot=c["banque_nom"],
        )
        s.add(d)
        s.flush()
        return cast(int, d.id)


def list_documents(type_filter: Optional[str] = None, tiers_id: Optional[int] = None,
                   compte_id: Optional[int] = None, date_debut: Optional[str] = None,
                   date_fin: Optional[str] = None, echelonnement_id: Optional[int] = None,
                   societe_id: Optional[int] = None) -> list[dict[str, Any]]:
    from models import CpBanque, CpCompte, CpDocument, CpModele, Tiers
    with _session_scope() as s:
        q = (
            s.query(CpDocument, Tiers.nom, CpCompte.numero, CpBanque.nom, CpModele.nom)
            .outerjoin(Tiers, Tiers.id == CpDocument.tiers_id)
            .outerjoin(CpCompte, CpCompte.id == CpDocument.compte_id)
            .outerjoin(CpBanque, CpBanque.id == CpCompte.banque_id)
            .outerjoin(CpModele, CpModele.id == CpDocument.modele_id)
        )
        if type_filter:
            q = q.filter(CpDocument.type == type_filter)
        if tiers_id:
            q = q.filter(CpDocument.tiers_id == tiers_id)
        if compte_id:
            q = q.filter(CpDocument.compte_id == compte_id)
        if date_debut:
            q = q.filter(CpDocument.date_emission >= date_debut)
        if date_fin:
            q = q.filter(CpDocument.date_emission <= date_fin)
        if echelonnement_id:
            q = q.filter(CpDocument.echelonnement_id == echelonnement_id)
        sid = societe_id if societe_id is not None else societe_context.courante_id()
        if sid is not None:
            q = q.filter(CpDocument.societe_id == sid)
        q = q.order_by(CpDocument.created_at.desc())
        docs = [
            _doc_dict(d, t_nom or d.tiers_nom_snapshot, c_num or d.compte_numero_snapshot,
                      b_nom or d.banque_nom_snapshot, m_nom)
            for d, t_nom, c_num, b_nom, m_nom in q.all()
        ]

        # Inclure également les règlements déjà enregistrés sur FactureAchat / FactureVente
        # (Espèces, Virement, Chèque, Traite, Carte — groupés ou unitaires, passés et futurs)
        # lorsqu'ils n'ont pas déjà fait l'objet d'un document imprimé dans cp_documents.
        if compte_id is None and echelonnement_id is None:
            from models import FactureAchat, FactureVente

            def _mode_to_doc_type(mode_raw: Optional[str]) -> Optional[str]:
                s_m = (mode_raw or "").strip().lower()
                if not s_m:
                    return None
                if s_m.startswith("esp"):
                    return "especes"
                if "vir" in s_m:
                    return "virement"
                if "ch" in s_m and ("que" in s_m or "è" in s_m or "cheq" in s_m):
                    return "cheque"
                if "traite" in s_m or "effet" in s_m or "billet" in s_m:
                    return "traite"
                if "carte" in s_m:
                    return "carte"
                return None

            existing_doc_keys = set()
            existing_doc_keys_no_ref = set()
            existing_doc_refs = set()
            existing_sum_by_type_tiers: dict[tuple, float] = {}
            for doc in docs:
                d_type = str(doc.get("type") or "").strip().lower()
                d_sid = doc.get("societe_id")
                d_tid = doc.get("tiers_id")
                d_dt = str(doc.get("date_emission") or "")[:10]
                d_num = str(doc.get("numero") or "").strip().upper()
                d_mnt = round(float(doc.get("montant") or 0.0), 3)
                existing_doc_keys.add((d_type, d_sid, d_tid, d_dt, d_num, d_mnt))
                existing_doc_keys_no_ref.add((d_type, d_sid, d_tid, d_dt, d_mnt))
                if d_num:
                    existing_doc_refs.add((d_type, d_sid, d_tid, d_num))
                t_key_sum = (d_type, d_sid, d_tid)
                existing_sum_by_type_tiers[t_key_sum] = round(
                    existing_sum_by_type_tiers.get(t_key_sum, 0.0) + d_mnt, 3
                )

            grouped_pay: dict[tuple, dict[str, Any]] = {}
            for sens_lbl, model, tid_col, nom_col in (
                ("Achat", FactureAchat, FactureAchat.fournisseur_tiers_id, "fournisseur"),
                ("Vente", FactureVente, FactureVente.client_tiers_id, "client"),
            ):
                qf = s.query(model, Tiers.nom).outerjoin(Tiers, Tiers.id == tid_col).filter(
                    model.montant_paye > 0.0005,
                    model.mode_paiement.isnot(None),
                )
                if sid is not None:
                    qf = qf.filter(model.societe_id == sid)
                if tiers_id is not None:
                    qf = qf.filter(tid_col == tiers_id)
                for fac, t_nom_db in qf.all():
                    doc_type = _mode_to_doc_type(getattr(fac, "mode_paiement", None))
                    if not doc_type:
                        continue
                    if type_filter and doc_type != type_filter:
                        continue
                    dt_p = getattr(fac, "date_paiement", None) or getattr(fac, "date_facture", None)
                    if dt_p is not None and hasattr(dt_p, "strftime"):
                        dt_iso = dt_p.strftime("%Y-%m-%d")
                    elif dt_p:
                        dt_iso = str(dt_p)[:10]
                    else:
                        dt_iso = ""
                    if date_debut and dt_iso and dt_iso < date_debut:
                        continue
                    if date_fin and dt_iso and dt_iso > date_fin:
                        continue
                    is_av = (getattr(fac, "type_facture", "Normal") or "").strip().lower().startswith("avoir")
                    mp = round(abs(float(getattr(fac, "montant_paye", 0.0) or 0.0)), 3)
                    mp_signed = -mp if is_av else mp
                    ref_p = (getattr(fac, "reference_paiement", None) or "").strip()
                    tid_v = getattr(fac, "fournisseur_tiers_id" if sens_lbl == "Achat" else "client_tiers_id", None)
                    nom_v = (t_nom_db or getattr(fac, nom_col, None) or "").strip()
                    num_f = getattr(fac, "facture_numero", None) or f"#{fac.id}"
                    mode_lbl = (getattr(fac, "mode_paiement", None) or doc_type).strip()
                    gkey = (doc_type, sens_lbl, fac.societe_id, tid_v, nom_v.upper(), dt_iso, ref_p.upper())
                    if gkey not in grouped_pay:
                        grouped_pay[gkey] = {
                            "type": doc_type,
                            "mode_lbl": mode_lbl,
                            "sens": sens_lbl,
                            "societe_id": fac.societe_id,
                            "tiers_id": tid_v,
                            "tiers_nom": nom_v,
                            "date_emission": dt_iso,
                            "numero": ref_p or mode_lbl.upper(),
                            "montant": 0.0,
                            "factures": [],
                        }
                    grouped_pay[gkey]["montant"] = round(grouped_pay[gkey]["montant"] + mp_signed, 3)
                    grouped_pay[gkey]["factures"].append(num_f)

            synth_idx = 0
            for grp in grouped_pay.values():
                mnt = round(float(grp["montant"]), 3)
                if mnt <= 0.0005:
                    continue
                dedup_k = (
                    grp["type"],
                    grp["societe_id"],
                    grp["tiers_id"],
                    grp["date_emission"],
                    grp["numero"].strip().upper(),
                    mnt,
                )
                dedup_k_noref = (
                    grp["type"],
                    grp["societe_id"],
                    grp["tiers_id"],
                    grp["date_emission"],
                    mnt,
                )
                dedup_k_ref_only = (
                    grp["type"],
                    grp["societe_id"],
                    grp["tiers_id"],
                    grp["numero"].strip().upper(),
                )
                covered_sum = existing_sum_by_type_tiers.get(
                    (grp["type"], grp["societe_id"], grp["tiers_id"]), 0.0
                )
                if (
                    dedup_k in existing_doc_keys
                    or dedup_k_noref in existing_doc_keys_no_ref
                    or dedup_k_ref_only in existing_doc_refs
                    or (covered_sum > 0.0005 and abs(covered_sum - mnt) <= 0.05)
                ):
                    continue
                synth_idx += 1
                facs_list = grp["factures"]
                facs_txt = ", ".join(facs_list[:6]) + ("…" if len(facs_list) > 6 else "")
                docs.append({
                    "id": -100000 - synth_idx,
                    "type": grp["type"],
                    "societe_id": grp["societe_id"],
                    "modele_id": None,
                    "compte_id": None,
                    "tiers_id": grp["tiers_id"],
                    "numero": grp["numero"],
                    "montant": mnt,
                    "montant_lettres": "",
                    "date_emission": grp["date_emission"],
                    "date_echeance": None,
                    "lieu": "",
                    "motif": f"Règlement {grp['sens']} — {grp['mode_lbl']} ({facs_txt})",
                    "statut": "enregistre",
                    "donnees_json": "{}",
                    "lignes_json": None,
                    "date_impression": grp["date_emission"],
                    "created_at": grp["date_emission"],
                    "echelonnement_id": None,
                    "numero_echeance": None,
                    "total_echeances": None,
                    "tiers_nom": grp["tiers_nom"],
                    "compte_numero": "",
                    "banque_nom": "",
                    "modele_nom": "",
                })
            docs.sort(key=lambda x: str(x.get("date_emission") or x.get("created_at") or ""), reverse=True)

        return docs


def get_document(doc_id: int) -> Optional[dict[str, Any]]:
    from models import CpDocument
    with _session_scope() as s:
        d = s.query(CpDocument).filter_by(id=doc_id).first()
        return _doc_dict(d) if d else None


def update_document(doc_id: int, compte_id: Optional[int], tiers_id: Optional[int],
                    numero: Optional[str], montant: float, montant_lettres: str,
                    date_emission: Optional[str], date_echeance: Optional[str],
                    lieu: Optional[str], motif: Optional[str],
                    donnees_extra: Optional[dict] = None, lignes: Optional[list] = None) -> None:
    from datetime import date as _date
    from models import CpDocument, FactureAchat
    with _session_scope() as s:
        d = s.query(CpDocument).filter_by(id=doc_id).first()
        if not d:
            return
        old_montant = round(float(d.montant or 0.0), 3)
        old_numero = (d.numero or "").strip()
        new_montant = round(float(montant), 3)
        new_numero = (numero or "").strip()

        # Extraire _allocations existantes (depuis donnees_extra ou l'ancien donnees_json)
        extra_dict = dict(donnees_extra or {})
        raw_allocs = extra_dict.get("_allocations")
        if not isinstance(raw_allocs, list):
            try:
                prev_d = json.loads(d.donnees_json or "{}")
                if isinstance(prev_d, dict) and isinstance(prev_d.get("_allocations"), list):
                    raw_allocs = prev_d["_allocations"]
                    extra_dict["_allocations"] = raw_allocs
            except (ValueError, TypeError):
                raw_allocs = None

        if isinstance(raw_allocs, list) and raw_allocs:
            allocs: list[list[Any]] = [
                [int(it[0]), round(float(it[1]), 3)]
                for it in raw_allocs
                if isinstance(it, (list, tuple)) and len(it) >= 2
            ]
            if allocs:
                new_dt = None
                if date_emission:
                    try:
                        new_dt = _date.fromisoformat(date_emission[:10])
                    except ValueError:
                        new_dt = None
                delta = round(new_montant - old_montant, 3)
                # Mettre à jour les allocations en cas de changement de montant
                if abs(delta) > 0.0005:
                    pos_allocs = [a for a in allocs if a[1] >= 0.0]
                    deltas_by_fa = {}
                    if len(pos_allocs) == 1:
                        old_a = pos_allocs[0][1]
                        new_a = round(max(0.0, old_a + delta), 3)
                        pos_allocs[0][1] = new_a
                        deltas_by_fa = {pos_allocs[0][0]: round(new_a - old_a, 3)}
                    elif len(pos_allocs) > 1:
                        sum_old = sum(a[1] for a in pos_allocs)
                        rem = delta
                        for idx_a, a in enumerate(pos_allocs):
                            old_a = a[1]
                            if idx_a == len(pos_allocs) - 1:
                                step = round(rem, 3)
                            else:
                                ratio = (old_a / sum_old) if sum_old > 0.0 else (1.0 / len(pos_allocs))
                                step = round(delta * ratio, 3)
                                rem = round(rem - step, 3)
                            new_a = round(max(0.0, old_a + step), 3)
                            a[1] = new_a
                            deltas_by_fa[a[0]] = round(new_a - old_a, 3)
                    extra_dict["_allocations"] = allocs
                else:
                    deltas_by_fa = {}

                # Propager montant, date et référence aux FactureAchat liées
                for fid, _amt in allocs:
                    fa = s.query(FactureAchat).filter_by(id=fid).first()
                    if fa is None:
                        continue
                    if fid in deltas_by_fa and abs(deltas_by_fa[fid]) > 0.0005:
                        cur_mp = round(float(getattr(fa, "montant_paye", 0.0) or 0.0), 3)
                        fa.montant_paye = round(max(0.0, cur_mp + deltas_by_fa[fid]), 3)
                    if new_dt is not None:
                        fa.date_paiement = new_dt
                    if new_numero and hasattr(fa, "reference_paiement"):
                        cur_ref = (getattr(fa, "reference_paiement", None) or "").strip()
                        if not cur_ref or (old_numero and old_numero in cur_ref):
                            fa.reference_paiement = (
                                cur_ref.replace(old_numero, new_numero) if (old_numero and old_numero in cur_ref) else new_numero
                            )

        t = _snapshot_tiers(s, tiers_id)
        c = _snapshot_compte(s, compte_id)
        d.compte_id = compte_id
        d.tiers_id = tiers_id
        d.numero = numero
        d.montant = new_montant
        d.montant_lettres = montant_lettres
        d.date_emission = date_emission
        d.date_echeance = date_echeance
        d.lieu = lieu
        d.motif = motif
        d.donnees_json = json.dumps(extra_dict, ensure_ascii=False)
        d.tiers_nom_snapshot = t["nom"]
        d.tiers_rib_snapshot = t["rib"]
        d.tiers_banque_beneficiaire_snapshot = t["banque_beneficiaire"]
        d.tiers_adresse_snapshot = t["adresse"]
        d.compte_numero_snapshot = c["numero"]
        d.compte_titulaire_snapshot = c["titulaire"]
        d.compte_rib_snapshot = c["rib"]
        d.compte_agence_snapshot = c["agence"]
        d.banque_nom_snapshot = c["banque_nom"]
        if lignes is not None:
            d.lignes_json = json.dumps(lignes, ensure_ascii=False) if lignes else None


def delete_document(doc_id: int, annuler_reglement_factures: bool = True) -> int:
    """Supprime un document de l'historique et, par défaut, annule le règlement
    correspondant sur les factures d'achat associées.

    Retourne le nombre de factures/avoirs remis en non réglé (ou diminués).
    """
    from models import CpDocument, FactureAchat
    nb_reverted = 0
    with _session_scope() as s:
        d = s.query(CpDocument).filter_by(id=doc_id).first()
        if not d:
            return 0

        if annuler_reglement_factures:
            allocs: list[tuple[int, float]] = []
            try:
                donnees = json.loads(d.donnees_json or "{}")
                if isinstance(donnees, dict) and isinstance(donnees.get("_allocations"), list):
                    for item in donnees["_allocations"]:
                        if isinstance(item, (list, tuple)) and len(item) >= 2:
                            allocs.append((int(item[0]), float(item[1])))
            except (ValueError, TypeError):
                allocs = []

            if allocs:
                for fid, amt in allocs:
                    fa = s.query(FactureAchat).filter_by(id=fid).first()
                    if fa is None:
                        continue
                    old_mp = round(abs(float(getattr(fa, "montant_paye", 0.0) or 0.0)), 3)
                    new_mp = round(max(0.0, old_mp - abs(amt)), 3)
                    fa.montant_paye = new_mp
                    if new_mp <= 0.0005:
                        fa.montant_paye = 0.0
                        fa.mode_paiement = None
                        fa.date_paiement = None
                        if hasattr(fa, "reference_paiement"):
                            fa.reference_paiement = None
                    nb_reverted += 1
            else:
                # Fallback pour les anciens documents sans _allocations :
                # retrouver les factures payées avec même dossier, tiers, mode, date et référence/montant
                mode_map = {"cheque": "Chèque", "traite": "Traite", "virement": "Virement", "especes": "Espèces"}
                mode_lbl = mode_map.get((d.type or "").strip().lower())
                qf = s.query(FactureAchat).filter(FactureAchat.montant_paye > 0.0005)
                if d.societe_id is not None:
                    qf = qf.filter(FactureAchat.societe_id == d.societe_id)
                if d.tiers_id is not None:
                    qf = qf.filter(FactureAchat.fournisseur_tiers_id == d.tiers_id)
                if mode_lbl:
                    qf = qf.filter(FactureAchat.mode_paiement.ilike(mode_lbl))
                cands = qf.all()
                d_dt = str(d.date_emission or "")[:10]
                d_ref = (d.numero or "").strip().upper()
                matched: list[Any] = []
                for fa in cands:
                    fa_dt_raw = getattr(fa, "date_paiement", None)
                    fa_dt = fa_dt_raw.strftime("%Y-%m-%d") if hasattr(fa_dt_raw, "strftime") else str(fa_dt_raw or "")[:10]
                    if d_dt and fa_dt and fa_dt != d_dt:
                        continue
                    fa_ref = (getattr(fa, "reference_paiement", None) or "").strip().upper()
                    if d_ref and fa_ref and d_ref not in fa_ref:
                        continue
                    matched.append(fa)
                if matched:
                    tot_matched = round(sum(
                        (-1.0 if (getattr(fa, "type_facture", "Normal") or "").strip().lower().startswith("avoir") else 1.0)
                        * abs(float(getattr(fa, "montant_paye", 0.0) or 0.0))
                        for fa in matched
                    ), 3)
                    doc_mnt = round(float(d.montant or 0.0), 3)
                    if abs(tot_matched - doc_mnt) <= 0.05 or (len(matched) == 1 and abs(abs(float(matched[0].montant_paye or 0.0)) - doc_mnt) <= 0.05):
                        for fa in matched:
                            fa.montant_paye = 0.0
                            fa.mode_paiement = None
                            fa.date_paiement = None
                            if hasattr(fa, "reference_paiement"):
                                fa.reference_paiement = None
                            nb_reverted += 1

        s.delete(d)
    return nb_reverted


def marquer_imprime(doc_id: Optional[int]) -> None:
    if doc_id is None:
        return
    from models import CpDocument
    with _session_scope() as s:
        d = s.query(CpDocument).filter_by(id=doc_id).first()
        if d:
            d.date_impression = datetime.now().isoformat(timespec="seconds")
            d.statut = "imprime"


def marquer_imprime_lot(doc_ids: list[Optional[int]]) -> None:
    ids = [i for i in (doc_ids or []) if i is not None]
    if not ids:
        return
    from models import CpDocument
    now = datetime.now().isoformat(timespec="seconds")
    with _session_scope() as s:
        for d in s.query(CpDocument).filter(CpDocument.id.in_(ids)).all():
            d.date_impression = now
            d.statut = "imprime"


# ── Échelonnements ────────────────────────────────────────────────────────────
def add_echelonnement(type_: str, compte_id: Optional[int], tiers_id: Optional[int],
                      modele_id: Optional[int], montant_total: float, nombre_echeances: int,
                      motif: str = "", lieu: str = "") -> int:
    from models import CpEchelonnement
    with _session_scope() as s:
        e = CpEchelonnement(
            type=type_, societe_id=societe_context.courante_id(),
            compte_id=compte_id, tiers_id=tiers_id, modele_id=modele_id,
            montant_total=float(montant_total), nombre_echeances=nombre_echeances,
            motif=motif, lieu=lieu, created_at=datetime.now().isoformat(timespec="seconds"),
        )
        s.add(e)
        s.flush()
        return cast(int, e.id)


def list_echelonnements() -> list[dict[str, Any]]:
    from models import CpBanque, CpCompte, CpEchelonnement, Tiers
    sid = societe_context.courante_id()
    with _session_scope() as s:
        q = (
            s.query(CpEchelonnement, Tiers.nom, CpCompte.numero, CpBanque.nom)
            .outerjoin(Tiers, Tiers.id == CpEchelonnement.tiers_id)
            .outerjoin(CpCompte, CpCompte.id == CpEchelonnement.compte_id)
            .outerjoin(CpBanque, CpBanque.id == CpCompte.banque_id)
        )
        if sid is not None:
            q = q.filter(CpEchelonnement.societe_id == sid)
        q = q.order_by(CpEchelonnement.created_at.desc())
        out = []
        for e, t_nom, c_num, b_nom in q.all():
            out.append({
                "id": e.id, "type": e.type, "societe_id": e.societe_id,
                "compte_id": e.compte_id, "tiers_id": e.tiers_id, "modele_id": e.modele_id,
                "montant_total": float(e.montant_total or 0.0),
                "nombre_echeances": e.nombre_echeances,
                "motif": e.motif, "lieu": e.lieu, "created_at": e.created_at,
                "tiers_nom": t_nom, "compte_numero": c_num, "banque_nom": b_nom,
            })
        return out


def get_echelonnement(echelonnement_id: int) -> Optional[dict[str, Any]]:
    from models import CpEchelonnement
    with _session_scope() as s:
        e = s.query(CpEchelonnement).filter_by(id=echelonnement_id).first()
        if not e:
            return None
        return {
            "id": e.id, "type": e.type, "societe_id": e.societe_id,
            "compte_id": e.compte_id, "tiers_id": e.tiers_id, "modele_id": e.modele_id,
            "montant_total": float(e.montant_total or 0.0),
            "nombre_echeances": e.nombre_echeances,
            "motif": e.motif, "lieu": e.lieu, "created_at": e.created_at,
        }


def delete_echelonnement(echelonnement_id: int, supprimer_documents: bool = False) -> None:
    from models import CpDocument, CpEchelonnement
    doc_ids_to_del: list[int] = []
    if supprimer_documents:
        with _session_scope() as s:
            doc_ids_to_del = [
                int(d.id) for d in s.query(CpDocument).filter_by(echelonnement_id=echelonnement_id).all()
                if d.id is not None
            ]
    for doc_id in doc_ids_to_del:
        delete_document(doc_id)
    with _session_scope() as s:
        e = s.query(CpEchelonnement).filter_by(id=echelonnement_id).first()
        if e:
            s.delete(e)


# ── Utilitaire d'import depuis l'ancien `cheque_printer.db` (SQLite autonome) ─
def _norm_import_text(val: Optional[str]) -> str:
    """Normalise un libellé pour appariement tolérant (casse, accents, espaces)."""
    import unicodedata
    txt = unicodedata.normalize("NFKD", val or "")
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    txt = re.sub(r"[^a-z0-9]+", " ", txt.lower()).strip()
    return txt


def _norm_compte_numero(val: Optional[str]) -> str:
    """Normalise un numéro de compte / RIB pour la détection de doublons (supprime espaces et tirets)."""
    return re.sub(r"[\s\-_/.]+", "", (val or "").strip()).upper()


def _build_societe_norm_index(session) -> list[tuple[int, str, str, str]]:
    from models import Societe
    idx: list[tuple[int, str, str, str]] = []
    for soc in session.query(Societe).all():
        n_full = _norm_import_text(soc.raison_sociale)
        n_short = re.sub(r"^(ste|societe|sarl|suarl|sa|ets)\s+", "", n_full).strip()
        n_compact = n_short.replace(" ", "")
        idx.append((cast(int, soc.id), n_full, n_short, n_compact))
    return idx


def _match_societe_in_index(name_hint: Optional[str], soc_idx: list[tuple[int, str, str, str]]) -> Optional[int]:
    n = _norm_import_text(name_hint)
    if not n:
        return None
    n_short = re.sub(r"^(ste|societe|sarl|suarl|sa|ets)\s+", "", n).strip()
    n_compact = n_short.replace(" ", "")
    # Correspondance exacte (avec ou sans espaces, ex: FIVE STARS vs FIVESTARS)
    for sid_pg, nf, ns, nc in soc_idx:
        if n == nf or (n_short and n_short == ns) or (n_compact and n_compact == nc):
            return sid_pg
    # Correspondance par inclusion unique
    cands = [
        sid_pg for sid_pg, nf, ns, nc in soc_idx
        if (
            (len(n_short) >= 4 and (n_short in nf or nf in n_short or (ns and (n_short in ns or ns in n_short))))
            or (len(n_compact) >= 5 and nc and (n_compact in nc or nc in n_compact))
        )
    ]
    if len(cands) == 1:
        return cands[0]
    return None


def _deduplicate_comptes_in_session(session) -> int:
    """Rattache les comptes orphelins dont le titulaire correspond à une société et fusionne les doublons."""
    from models import CpCompte, CpDocument, CpEchelonnement

    soc_idx = _build_societe_norm_index(session)
    comptes = session.query(CpCompte).order_by(CpCompte.id.asc()).all()
    if not comptes:
        return 0

    # 1. Rattacher les comptes sans société dont le titulaire correspond clairement à une société
    for c in comptes:
        if c.societe_id is None and c.titulaire:
            m_sid = _match_societe_in_index(c.titulaire, soc_idx)
            if m_sid is not None:
                c.societe_id = m_sid

    # 2. Regrouper par (banque_id, numero_normalisé) et fusionner les doublons
    # (même société OU un doublon orphelin societe_id=None face à un compte rattaché)
    groups: dict[tuple[int, str], list[Any]] = {}
    for c in comptes:
        key_num = _norm_compte_numero(c.numero) or _norm_compte_numero(c.rib)
        if not key_num:
            continue
        groups.setdefault((cast(int, c.banque_id), key_num), []).append(c)

    removed = 0
    for _key, items in groups.items():
        if len(items) <= 1:
            continue
        # Grouper par societe_id ; les orphelins (None) fusionnent dans le 1er compte rattaché s'il y en a un
        by_sid: dict[Optional[int], list[Any]] = {}
        for c in items:
            by_sid.setdefault(c.societe_id, []).append(c)

        non_null_sids = [sid for sid in by_sid if sid is not None]
        if None in by_sid and len(non_null_sids) == 1:
            target_sid = non_null_sids[0]
            by_sid[target_sid].extend(by_sid.pop(None))

        for _sid, dup_list in by_sid.items():
            if len(dup_list) <= 1:
                continue
            # Garder de préférence celui avec societe_id renseigné et le plus d'infos (rib/agence)
            dup_list.sort(
                key=lambda x: (
                    0 if x.societe_id is not None else 1,
                    0 if (x.rib or "").strip() else 1,
                    0 if (x.agence or "").strip() else 1,
                    int(x.id),
                )
            )
            keeper = dup_list[0]
            for dup in dup_list[1:]:
                if dup.rib and not keeper.rib:
                    keeper.rib = dup.rib
                if dup.agence and not keeper.agence:
                    keeper.agence = dup.agence
                if dup.titulaire and not keeper.titulaire:
                    keeper.titulaire = dup.titulaire
                session.query(CpDocument).filter_by(compte_id=dup.id).update({"compte_id": keeper.id})
                session.query(CpEchelonnement).filter_by(compte_id=dup.id).update({"compte_id": keeper.id})
                session.delete(dup)
                removed += 1
    if removed:
        session.flush()
    return removed


def _norm_import_date(val: Optional[str]) -> Optional[str]:
    """Convertit DD/MM/YYYY ou DD-MM-YYYY en YYYY-MM-DD pour les filtres d'historique."""
    if not val:
        return None
    s = val.strip()
    m = re.fullmatch(r"(\d{2})[/\-](\d{2})[/\-](\d{4})", s)
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    return s


def import_from_legacy_sqlite(sqlite_path: str, societe_id: Optional[int] = None) -> dict[str, Any]:
    """Importe banques, comptes, modèles, échelonnements et historique d'un ancien `cheque_printer.db`.

    - Les comptes et documents sont rattachés automatiquement au dossier (société) correspondant
      si l'ancien fichier contient une table `societes` ou si le titulaire correspond à une société
      existante ; sinon ils sont rattachés à la société courante (`societe_id` ou `societe_context`).
    - Idempotent : relancer l'import ne crée pas de doublons.
    """
    import sqlite3
    stats: dict[str, Any] = {
        "banques": 0,
        "comptes": 0,
        "modeles": 0,
        "echelonnements": 0,
        "documents": 0,
        "date_min": None,
    }
    if not sqlite_path or not os.path.isfile(sqlite_path):
        return stats

    def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
        r = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        return r is not None

    def _rget(row: sqlite3.Row, key: str, default: Any = None) -> Any:
        return row[key] if key in row.keys() else default

    src_bg = Path(sqlite_path).resolve().parent / "backgrounds"
    conn = sqlite3.connect(sqlite_path)
    conn.row_factory = sqlite3.Row
    try:
        from models import (
            CpBanque, CpCompte, CpDocument, CpEchelonnement, CpModele, Societe, Tiers,
        )
        with _session_scope() as s:
            default_sid = societe_id if societe_id is not None else societe_context.courante_id()

            # 0. Index des sociétés PG pour rattachement multi-dossiers intelligent
            soc_norm_map = _build_societe_norm_index(s)
            if default_sid is None and len(soc_norm_map) == 1:
                default_sid = soc_norm_map[0][0]

            def _match_societe(name_hint: Optional[str]) -> Optional[int]:
                return _match_societe_in_index(name_hint, soc_norm_map)

            legacy_soc_matched: dict[int, int] = {}
            if _table_exists(conn, "societes"):
                for row in conn.execute("SELECT * FROM societes").fetchall():
                    m_sid = _match_societe(_rget(row, "nom") or _rget(row, "raison_sociale"))
                    if m_sid is not None:
                        legacy_soc_matched[int(row["id"])] = m_sid

            # 1. Banques (appariement insensible à la casse/accents)
            existing_banques = s.query(CpBanque).all()
            banque_by_norm: dict[str, CpBanque] = {
                _norm_import_text(b.nom): b for b in existing_banques if b.nom
            }
            banque_map: dict[int, int] = {}
            banque_nom_by_pg_id: dict[int, str] = {
                cast(int, b.id): str(b.nom or "") for b in existing_banques
            }

            def _ensure_banque(nom_raw: str, code_raw: str = "") -> int:
                nom = (nom_raw or "").strip() or "Banque non spécifiée"
                nk = _norm_import_text(nom)
                ex_b = banque_by_norm.get(nk)
                if ex_b is None:
                    ex_b = CpBanque(nom=nom, code=(code_raw or "").strip())
                    s.add(ex_b)
                    s.flush()
                    banque_by_norm[nk] = ex_b
                    banque_nom_by_pg_id[cast(int, ex_b.id)] = nom
                    stats["banques"] += 1
                return cast(int, ex_b.id)

            if _table_exists(conn, "banques"):
                for row in conn.execute("SELECT * FROM banques").fetchall():
                    bid = _ensure_banque(_rget(row, "nom") or "", _rget(row, "code") or "")
                    banque_map[int(row["id"])] = bid

            # 2. Comptes bancaires (jamais ignorés même si banque_id manquant)
            compte_map: dict[int, int] = {}
            legacy_compte_info: dict[int, dict[str, Any]] = {}
            if _table_exists(conn, "comptes"):
                for row in conn.execute("SELECT * FROM comptes").fetchall():
                    raw_bid = _rget(row, "banque_id")
                    bid = banque_map.get(int(raw_bid)) if raw_bid is not None else None
                    if not bid:
                        b_nom_hint = _rget(row, "banque_nom") or _rget(row, "banque") or ""
                        bid = _ensure_banque(str(b_nom_hint))

                    rib = str(_rget(row, "rib") or "").strip()
                    numero = str(_rget(row, "numero") or "").strip() or rib
                    titulaire = str(_rget(row, "titulaire") or "").strip()
                    agence = str(_rget(row, "agence") or "").strip()
                    actif_val = _rget(row, "actif", 1)
                    actif = bool(actif_val) if actif_val is not None else True

                    raw_lsid = _rget(row, "societe_id")
                    target_sid: Optional[int] = None
                    if raw_lsid is not None and int(raw_lsid) in legacy_soc_matched:
                        target_sid = legacy_soc_matched[int(raw_lsid)]
                    if target_sid is None:
                        target_sid = _match_societe(titulaire)
                    if target_sid is None:
                        target_sid = default_sid

                    if not numero and not titulaire:
                        continue

                    ex_c = (
                        s.query(CpCompte)
                        .filter_by(banque_id=bid, numero=numero, societe_id=target_sid)
                        .first()
                    )
                    if not ex_c and rib:
                        ex_c = (
                            s.query(CpCompte)
                            .filter_by(banque_id=bid, rib=rib, societe_id=target_sid)
                            .first()
                        )
                    # Adopter un éventuel compte orphelin (societe_id=None) issu d'un ancien import
                    if not ex_c and target_sid is not None:
                        ex_c = (
                            s.query(CpCompte)
                            .filter_by(banque_id=bid, numero=numero, societe_id=None)
                            .first()
                        )
                        if ex_c is not None:
                            ex_c.societe_id = target_sid
                    if not ex_c:
                        ex_c = CpCompte(
                            banque_id=bid,
                            societe_id=target_sid,
                            numero=numero,
                            titulaire=titulaire or "Titulaire",
                            rib=rib,
                            agence=agence,
                            actif=actif,
                        )
                        s.add(ex_c)
                        s.flush()
                        stats["comptes"] += 1
                    else:
                        if rib and not ex_c.rib:
                            ex_c.rib = rib
                        if agence and not ex_c.agence:
                            ex_c.agence = agence
                        if titulaire and not ex_c.titulaire:
                            ex_c.titulaire = titulaire

                    lcid = int(row["id"])
                    compte_map[lcid] = cast(int, ex_c.id)
                    legacy_compte_info[lcid] = {
                        "societe_id": target_sid,
                        "numero": numero,
                        "titulaire": titulaire,
                        "rib": rib,
                        "agence": agence,
                        "banque_nom": banque_nom_by_pg_id.get(bid, ""),
                    }

            # 3. Modèles d'impression
            modele_map: dict[int, int] = {}
            if _table_exists(conn, "modeles"):
                for row in conn.execute("SELECT * FROM modeles").fetchall():
                    m_type = _rget(row, "type") or "cheque"
                    m_nom = _rget(row, "nom") or ""
                    ex_m = s.query(CpModele).filter_by(type=m_type, nom=m_nom).first()
                    fond = _rget(row, "fond_image")
                    if fond and src_bg.is_dir():
                        cand = src_bg / os.path.basename(str(fond))
                        if cand.is_file():
                            fond = enregistrer_fond_modele(str(cand))
                    if not ex_m:
                        raw_mbid = _rget(row, "banque_id")
                        ex_m = CpModele(
                            type=m_type,
                            nom=m_nom,
                            banque_id=banque_map.get(int(raw_mbid)) if raw_mbid is not None else None,
                            largeur_mm=float(_rget(row, "largeur_mm") or 175.0),
                            hauteur_mm=float(_rget(row, "hauteur_mm") or 80.0),
                            champs_json=_rget(row, "champs_json") or "[]",
                            plafond=_rget(row, "plafond"),
                            date_expiration=_rget(row, "date_expiration"),
                            fond_image=fond,
                            par_defaut=bool(_rget(row, "par_defaut", 0)),
                        )
                        s.add(ex_m)
                        s.flush()
                        stats["modeles"] += 1
                    modele_map[int(row["id"])] = cast(int, ex_m.id)

            # 4. Index des tiers (pour relier l'historique aux tiers existants + snapshots)
            legacy_tiers_info: dict[int, dict[str, Optional[str]]] = {}
            if _table_exists(conn, "tiers"):
                for row in conn.execute("SELECT * FROM tiers").fetchall():
                    legacy_tiers_info[int(row["id"])] = {
                        "nom": _rget(row, "nom"),
                        "rib": _rget(row, "rib"),
                        "banque_beneficiaire": _rget(row, "banque_beneficiaire"),
                        "adresse": _rget(row, "adresse"),
                    }

            pg_tiers = s.query(Tiers).all()
            tiers_by_soc_norm: dict[tuple[Optional[int], str], int] = {}
            tiers_by_norm_any: dict[str, int] = {}
            for t in pg_tiers:
                nt = _norm_import_text(t.nom)
                if nt:
                    tiers_by_soc_norm[(t.societe_id, nt)] = cast(int, t.id)
                    tiers_by_norm_any.setdefault(nt, cast(int, t.id))

            def _resolve_pg_tiers_id(legacy_tid: Any, target_sid: Optional[int], nom_hint: Optional[str]) -> Optional[int]:
                nom = nom_hint
                if not nom and legacy_tid is not None:
                    info = legacy_tiers_info.get(int(legacy_tid))
                    if info:
                        nom = info.get("nom")
                nt = _norm_import_text(nom)
                if not nt:
                    return None
                return (
                    tiers_by_soc_norm.get((target_sid, nt))
                    or tiers_by_soc_norm.get((None, nt))
                    or tiers_by_norm_any.get(nt)
                )

            # 5. Échelonnements
            echelonnement_map: dict[int, int] = {}
            if _table_exists(conn, "echelonnements"):
                for row in conn.execute("SELECT * FROM echelonnements").fetchall():
                    raw_cid = _rget(row, "compte_id")
                    pg_cid = compte_map.get(int(raw_cid)) if raw_cid is not None else None
                    c_info = legacy_compte_info.get(int(raw_cid), {}) if raw_cid is not None else {}

                    raw_lsid = _rget(row, "societe_id")
                    target_sid = None
                    if raw_lsid is not None and int(raw_lsid) in legacy_soc_matched:
                        target_sid = legacy_soc_matched[int(raw_lsid)]
                    if target_sid is None:
                        target_sid = c_info.get("societe_id")
                    if target_sid is None:
                        target_sid = default_sid

                    raw_mid = _rget(row, "modele_id")
                    pg_mid = modele_map.get(int(raw_mid)) if raw_mid is not None else None
                    pg_tid = _resolve_pg_tiers_id(_rget(row, "tiers_id"), target_sid, None)

                    e_type = _rget(row, "type") or "traite"
                    m_tot = float(_rget(row, "montant_total") or 0.0)
                    nb_ech = int(_rget(row, "nombre_echeances") or 1)
                    created_at = _rget(row, "created_at")

                    ex_e = (
                        s.query(CpEchelonnement)
                        .filter_by(
                            type=e_type,
                            societe_id=target_sid,
                            compte_id=pg_cid,
                            montant_total=m_tot,
                            nombre_echeances=nb_ech,
                            created_at=created_at,
                        )
                        .first()
                    )
                    if not ex_e:
                        ex_e = CpEchelonnement(
                            type=e_type,
                            societe_id=target_sid,
                            compte_id=pg_cid,
                            tiers_id=pg_tid,
                            modele_id=pg_mid,
                            montant_total=m_tot,
                            nombre_echeances=nb_ech,
                            motif=_rget(row, "motif"),
                            lieu=_rget(row, "lieu"),
                            created_at=created_at,
                        )
                        s.add(ex_e)
                        s.flush()
                        stats["echelonnements"] += 1
                    echelonnement_map[int(row["id"])] = cast(int, ex_e.id)

            # 6. Historique des documents (chèques, traites, virements)
            if _table_exists(conn, "documents"):
                for row in conn.execute("SELECT * FROM documents").fetchall():
                    raw_cid = _rget(row, "compte_id")
                    pg_cid = compte_map.get(int(raw_cid)) if raw_cid is not None else None
                    c_info = legacy_compte_info.get(int(raw_cid), {}) if raw_cid is not None else {}

                    raw_lsid = _rget(row, "societe_id")
                    target_sid = None
                    if raw_lsid is not None and int(raw_lsid) in legacy_soc_matched:
                        target_sid = legacy_soc_matched[int(raw_lsid)]
                    if target_sid is None:
                        target_sid = c_info.get("societe_id")
                    if target_sid is None:
                        target_sid = _match_societe(_rget(row, "compte_titulaire_snapshot"))
                    if target_sid is None:
                        target_sid = default_sid

                    raw_mid = _rget(row, "modele_id")
                    pg_mid = modele_map.get(int(raw_mid)) if raw_mid is not None else None
                    raw_eid = _rget(row, "echelonnement_id")
                    pg_eid = echelonnement_map.get(int(raw_eid)) if raw_eid is not None else None

                    raw_tid = _rget(row, "tiers_id")
                    t_info = legacy_tiers_info.get(int(raw_tid), {}) if raw_tid is not None else {}
                    t_nom_snap = _rget(row, "tiers_nom_snapshot") or t_info.get("nom")
                    t_rib_snap = _rget(row, "tiers_rib_snapshot") or t_info.get("rib")
                    t_bq_snap = _rget(row, "tiers_banque_beneficiaire_snapshot") or t_info.get("banque_beneficiaire")
                    t_adr_snap = _rget(row, "tiers_adresse_snapshot") or t_info.get("adresse")
                    pg_tid = _resolve_pg_tiers_id(raw_tid, target_sid, t_nom_snap)

                    c_num_snap = _rget(row, "compte_numero_snapshot") or c_info.get("numero")
                    c_tit_snap = _rget(row, "compte_titulaire_snapshot") or c_info.get("titulaire")
                    c_rib_snap = _rget(row, "compte_rib_snapshot") or c_info.get("rib")
                    c_ag_snap = _rget(row, "compte_agence_snapshot") or c_info.get("agence")
                    b_nom_snap = _rget(row, "banque_nom_snapshot") or c_info.get("banque_nom")

                    d_type = _rget(row, "type") or "cheque"
                    d_num = _rget(row, "numero")
                    d_montant = float(_rget(row, "montant") or 0.0)
                    d_em = _norm_import_date(_rget(row, "date_emission"))
                    d_ech = _norm_import_date(_rget(row, "date_echeance"))
                    d_created = _rget(row, "created_at")
                    d_impr = _rget(row, "date_impression") or d_created

                    # Déduplication idempotente
                    dup_q = s.query(CpDocument).filter_by(
                        societe_id=target_sid,
                        type=d_type,
                        numero=d_num,
                        montant=d_montant,
                        date_emission=d_em,
                    )
                    if d_created:
                        dup_q = dup_q.filter_by(created_at=d_created)
                    else:
                        dup_q = dup_q.filter_by(
                            tiers_nom_snapshot=t_nom_snap,
                            compte_numero_snapshot=c_num_snap,
                        )
                    if dup_q.first():
                        continue

                    s.add(CpDocument(
                        type=d_type,
                        societe_id=target_sid,
                        modele_id=pg_mid,
                        compte_id=pg_cid,
                        tiers_id=pg_tid,
                        numero=d_num,
                        montant=d_montant,
                        montant_lettres=_rget(row, "montant_lettres"),
                        date_emission=d_em,
                        date_echeance=d_ech,
                        lieu=_rget(row, "lieu"),
                        motif=_rget(row, "motif"),
                        statut=_rget(row, "statut") or "imprime",
                        donnees_json=_rget(row, "donnees_json"),
                        lignes_json=_rget(row, "lignes_json"),
                        date_impression=d_impr,
                        created_at=d_created or d_impr,
                        echelonnement_id=pg_eid,
                        numero_echeance=_rget(row, "numero_echeance"),
                        total_echeances=_rget(row, "total_echeances"),
                        tiers_nom_snapshot=t_nom_snap,
                        tiers_rib_snapshot=t_rib_snap,
                        tiers_banque_beneficiaire_snapshot=t_bq_snap,
                        tiers_adresse_snapshot=t_adr_snap,
                        compte_numero_snapshot=c_num_snap,
                        compte_titulaire_snapshot=c_tit_snap,
                        compte_rib_snapshot=c_rib_snap,
                        compte_agence_snapshot=c_ag_snap,
                        banque_nom_snapshot=b_nom_snap,
                    ))
                    stats["documents"] += 1
                    if d_em and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d_em):
                        if stats["date_min"] is None or d_em < stats["date_min"]:
                            stats["date_min"] = d_em

            # 7. Nettoyage final d'éventuels doublons de comptes préexistants
            _deduplicate_comptes_in_session(s)
    finally:
        conn.close()
    return stats
