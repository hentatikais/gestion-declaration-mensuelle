# -*- coding: utf-8 -*-
"""
Service d'audit automatique & explicite du Journal des Transactions Utilisateurs.
Enregistre automatiquement les créations, modifications (avec diff Avant/Après) et
suppressions SQLAlchemy, ainsi que les événements métier (CONNEXION, DECONNEXION,
EXPORT, IMPORT, SAUVEGARDE, RESTAURATION, etc.).
"""
from __future__ import annotations

import json
import logging
import socket
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Optional

from sqlalchemy import event, inspect as sa_inspect

logger = logging.getLogger(__name__)

_MACHINE_NAME = socket.gethostname()

_SENSITIVE_FIELDS = frozenset({
    "password", "password_hash", "salt", "secret", "token", "api_key", "reset_code",
})

_IGNORED_TABLES = frozenset({
    "audit_transactions",
})

_TABLE_LABELS: dict[str, str] = {
    "societes": "Société / Dossier",
    "declarations_mensuelles": "Déclaration mensuelle",
    "factures_achat": "Facture d'achat",
    "factures_vente": "Facture de vente",
    "retenues_source": "Retenue à la source",
    "retenue_details": "Détail Retenue à la source",
    "tiers": "Tiers / Salarié",
    "paies_mensuelles": "Paie mensuelle",
    "contrats_location": "Contrat de location",
    "contrat_location_avenants": "Avenant loyer",
    "loyers_echeances": "Échéance loyer",
    "immobilisations": "Immobilisation",
    "charges_diverses": "Frais généraux / Charge",
    "depots_tej": "Dépôt TEJ",
    "irpp_is_declarations": "IRPP / IS & Acomptes",
    "utilisateurs": "Utilisateur",
    "users": "Utilisateur",
    "banques": "Banque",
    "comptes_bancaires": "Compte bancaire",
    "cheques_emis": "Chèque / Traite",
}


def _serialize_val(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    if isinstance(val, Decimal):
        return float(val)
    if isinstance(val, Enum):
        return val.value
    if isinstance(val, (bytes, bytearray)):
        return f"<{len(val)} octets>"
    if isinstance(val, (int, float, bool)):
        return val
    s = str(val)
    return s if len(s) <= 240 else s[:237] + "…"


def _current_user_meta() -> tuple[Optional[int], str, str, str]:
    try:
        from compat_bridge import get_current_user
        u = get_current_user()
    except Exception:
        u = None
    if u is None:
        return None, "systeme", "Système", ""
    if isinstance(u, dict):
        uid = u.get("id")
        uname = str(u.get("username") or u.get("login") or "utilisateur")
        fname = str(u.get("full_name") or u.get("nom_complet") or uname)
        role = str(u.get("role") or "")
        return (int(uid) if uid is not None else None), uname, fname, role
    uid = getattr(u, "id", None)
    uname = str(getattr(u, "username", None) or getattr(u, "login", None) or "utilisateur")
    fname = str(getattr(u, "full_name", None) or getattr(u, "nom_complet", None) or uname)
    role_v = getattr(u, "role", "")
    role = role_v.value if isinstance(role_v, Enum) else str(role_v or "")
    return (int(uid) if uid is not None else None), uname, fname, role


def _extract_entity_id(obj: Any) -> Optional[str]:
    val = getattr(obj, "id", None)
    return str(val) if val is not None else None


def _extract_societe_info(session: Any, obj: Any) -> tuple[Optional[int], Optional[str]]:
    tname = getattr(obj, "__tablename__", "")
    if tname == "societes":
        return getattr(obj, "id", None), getattr(obj, "raison_sociale", None)
    sid = getattr(obj, "societe_id", None) or getattr(obj, "salarie_societe_id", None)
    if sid is None and hasattr(obj, "declaration") and getattr(obj, "declaration", None) is not None:
        sid = getattr(obj.declaration, "societe_id", None)
    if sid is None:
        return None, None
    soc_nom = None
    try:
        cache = session.info.setdefault("_audit_soc_cache", {})
        if sid in cache:
            soc_nom = cache[sid]
        else:
            from models import Societe
            row = session.query(Societe.raison_sociale).filter_by(id=sid).first()
            soc_nom = row[0] if row else None
            cache[sid] = soc_nom
    except Exception:
        pass
    return int(sid), soc_nom


def _build_summary(action: str, module: str, obj: Any) -> str:
    tname = getattr(obj, "__tablename__", "")
    parts: list[str] = []
    if tname == "societes":
        parts.append(str(getattr(obj, "raison_sociale", "") or ""))
    elif tname in ("factures_achat", "factures_vente"):
        num = getattr(obj, "numero_facture", None) or getattr(obj, "numero", None) or ""
        tiers = getattr(obj, "fournisseur_nom", None) or getattr(obj, "client_nom", None) or ""
        ttc = getattr(obj, "montant_ttc", None)
        if num:
            parts.append(f"N° {num}")
        if tiers:
            parts.append(str(tiers))
        if ttc is not None:
            try:
                parts.append(f"{float(ttc):,.3f} DT".replace(",", " "))
            except Exception:
                pass
    elif tname == "paies_mensuelles":
        nom = getattr(obj, "salarie_nom", "") or ""
        m = getattr(obj, "mois", None)
        a = getattr(obj, "annee", None)
        if m and a:
            parts.append(f"{int(m):02d}/{a}")
        if nom:
            parts.append(str(nom))
    elif tname == "declarations_mensuelles":
        m = getattr(obj, "mois", None)
        a = getattr(obj, "annee", None)
        if m and a:
            parts.append(f"Période {int(m):02d}/{a}")
    elif tname == "tiers":
        nom = getattr(obj, "nom", "") or ""
        cin = getattr(obj, "cin", "") or getattr(obj, "identifiant_fiscal", "") or ""
        if nom:
            parts.append(str(nom))
        if cin:
            parts.append(str(cin))
    elif tname in ("utilisateurs", "users"):
        parts.append(str(getattr(obj, "username", "") or getattr(obj, "full_name", "") or ""))
    elif tname == "contrats_location":
        parts.append(str(getattr(obj, "reference", "") or getattr(obj, "designation", "") or ""))
    else:
        for attr in ("nom", "libelle", "designation", "reference", "numero", "fichier_nom", "beneficiaire_nom"):
            v = getattr(obj, attr, None)
            if v:
                parts.append(str(v))
                break

    detail = " — ".join(p for p in parts if p)
    eid = _extract_entity_id(obj)
    if detail:
        return f"{module} : {detail}"[:500]
    if eid:
        return f"{module} #{eid}"[:500]
    return f"{action} {module}"[:500]


def _collect_column_values(obj: Any) -> dict[str, Any]:
    data: dict[str, Any] = {}
    try:
        mapper = sa_inspect(obj).mapper
        for col in mapper.column_attrs:
            k = col.key
            if k in _SENSITIVE_FIELDS:
                continue
            val = getattr(obj, k, None)
            if val is not None and val != "":
                data[k] = _serialize_val(val)
    except Exception:
        pass
    return data


def _collect_diff(obj: Any) -> dict[str, dict[str, Any]]:
    diff: dict[str, dict[str, Any]] = {}
    try:
        state = sa_inspect(obj)
        for col in state.mapper.column_attrs:
            k = col.key
            if k in _SENSITIVE_FIELDS or k in ("date_modification", "updated_at"):
                continue
            hist = state.attrs[k].history
            if not hist.has_changes():
                continue
            old_v = _serialize_val(hist.deleted[0]) if hist.deleted else None
            new_v = _serialize_val(hist.added[0]) if hist.added else None
            if old_v != new_v:
                diff[k] = {"avant": old_v, "apres": new_v}
    except Exception:
        pass
    return diff


def install_audit_listeners(session_factory: Any) -> None:
    """Installe l'écouteur SQLAlchemy `before_flush` sur un sessionmaker (idempotent)."""
    if getattr(session_factory, "_audit_listener_installed", False):
        return

    @event.listens_for(session_factory, "before_flush")
    def _audit_before_flush(session: Any, _flush_context: Any, _instances: Any) -> None:
        if session.info.get("_audit_disabled"):
            return
        try:
            from models import AuditTransaction

            pending: list[AuditTransaction] = []
            uid, uname, ufull, urole = _current_user_meta()
            now_dt = datetime.now()

            for obj in list(session.new):
                tname = getattr(obj, "__tablename__", "")
                if not tname or tname in _IGNORED_TABLES or isinstance(obj, AuditTransaction):
                    continue
                mod = _TABLE_LABELS.get(tname, tname)
                sid, snom = _extract_societe_info(session, obj)
                vals = _collect_column_values(obj)
                pending.append(AuditTransaction(
                    created_at=now_dt,
                    user_id=uid,
                    username=uname,
                    user_full_name=ufull,
                    user_role=urole,
                    action="CREATION",
                    module=mod,
                    table_name=tname,
                    entity_id=_extract_entity_id(obj),
                    societe_id=sid,
                    societe_nom=snom,
                    summary=_build_summary("CREATION", mod, obj),
                    details_json=json.dumps(vals, ensure_ascii=False) if vals else None,
                    machine_name=_MACHINE_NAME,
                ))

            for obj in list(session.dirty):
                tname = getattr(obj, "__tablename__", "")
                if not tname or tname in _IGNORED_TABLES or isinstance(obj, AuditTransaction):
                    continue
                if not session.is_modified(obj, include_collections=False):
                    continue
                diff = _collect_diff(obj)
                if not diff:
                    continue
                mod = _TABLE_LABELS.get(tname, tname)
                sid, snom = _extract_societe_info(session, obj)
                pending.append(AuditTransaction(
                    created_at=now_dt,
                    user_id=uid,
                    username=uname,
                    user_full_name=ufull,
                    user_role=urole,
                    action="MODIFICATION",
                    module=mod,
                    table_name=tname,
                    entity_id=_extract_entity_id(obj),
                    societe_id=sid,
                    societe_nom=snom,
                    summary=_build_summary("MODIFICATION", mod, obj),
                    details_json=json.dumps(diff, ensure_ascii=False),
                    machine_name=_MACHINE_NAME,
                ))

            for obj in list(session.deleted):
                tname = getattr(obj, "__tablename__", "")
                if not tname or tname in _IGNORED_TABLES or isinstance(obj, AuditTransaction):
                    continue
                mod = _TABLE_LABELS.get(tname, tname)
                sid, snom = _extract_societe_info(session, obj)
                vals = _collect_column_values(obj)
                pending.append(AuditTransaction(
                    created_at=now_dt,
                    user_id=uid,
                    username=uname,
                    user_full_name=ufull,
                    user_role=urole,
                    action="SUPPRESSION",
                    module=mod,
                    table_name=tname,
                    entity_id=_extract_entity_id(obj),
                    societe_id=sid,
                    societe_nom=snom,
                    summary=_build_summary("SUPPRESSION", mod, obj),
                    details_json=json.dumps(vals, ensure_ascii=False) if vals else None,
                    machine_name=_MACHINE_NAME,
                ))

            if pending:
                session.info["_audit_disabled"] = True
                try:
                    for entry in pending:
                        session.add(entry)
                finally:
                    session.info["_audit_disabled"] = False
        except Exception as e:
            logger.debug(f"_audit_before_flush ignoré : {e}")

    setattr(session_factory, "_audit_listener_installed", True)


def log_user_transaction(
    db_manager: Any,
    action: str,
    module: str,
    summary: str,
    societe_id: Optional[int] = None,
    societe_nom: Optional[str] = None,
    entity_id: Optional[str] = None,
    details: Optional[dict[str, Any]] = None,
) -> None:
    """Enregistre explicitement un événement utilisateur (CONNEXION, DECONNEXION, EXPORT, IMPORT, SAUVEGARDE…)."""
    if db_manager is None:
        return
    session = db_manager.get_session()
    if not session:
        return
    try:
        from models import AuditTransaction
        uid, uname, ufull, urole = _current_user_meta()
        session.info["_audit_disabled"] = True
        entry = AuditTransaction(
            created_at=datetime.now(),
            user_id=uid,
            username=uname,
            user_full_name=ufull,
            user_role=urole,
            action=action.upper().strip(),
            module=module.strip(),
            entity_id=str(entity_id) if entity_id is not None else None,
            societe_id=societe_id,
            societe_nom=societe_nom,
            summary=summary[:500],
            details_json=json.dumps(details, ensure_ascii=False) if details else None,
            machine_name=_MACHINE_NAME,
        )
        session.add(entry)
        session.commit()
    except Exception as e:
        try:
            session.rollback()
        except Exception:
            pass
        logger.debug(f"log_user_transaction ignoré : {e}")
    finally:
        session.close()
