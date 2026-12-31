# -*- coding: utf-8 -*-
# dialogs_qt/tiers_dialogs_qt.py
"""
Dialogs Tiers — PySide6
  - TiersSearchDialogQt  : recherche et sélection d'un tiers existant
  - TiersCreateDialogQt  : création d'un nouveau tiers

Remplacent dialogs/tiers_dialog.py (Tkinter).
Utilisés par AchatFactureDialogQt et VenteFactureDialogQt.
"""
from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning, styled_info
from contextlib import contextmanager
from datetime import datetime, date
import logging
from typing import Optional, Any, cast, List

from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QGridLayout, QLineEdit, QPushButton, QComboBox,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView, QCheckBox, QRadioButton, QGroupBox,
    QListWidget, QListWidgetItem, QLabel, QMessageBox, QTabWidget, QDateEdit, QButtonGroup,
    QScrollArea, QFrame, QSpinBox, QDoubleSpinBox
)
from PySide6.QtCore import Qt, Slot, QDate
from PySide6.QtGui import QColor

from theme_qt import COLORS
from utils_fiscal import (
    calculer_cle_matricule_fiscal, valider_matricule_fiscal,
    parser_matricule_fiscal_complet, formater_matricule_fiscal
)

logger = logging.getLogger(__name__)


def _resolve_type_tiers(raw):
    """
    Convertit n'importe quelle représentation d'un type de tiers
    (membre TypeTiers, nom 'FOURNISSEUR', ou valeur 'Fournisseur')
    en membre de l'énumération TypeTiers. Retourne None si impossible.
    """
    from models import TypeTiers
    if raw is None:
        return None
    if isinstance(raw, TypeTiers):
        return raw
    if isinstance(raw, str):
        # 1) Essai par nom : 'FOURNISSEUR'
        try:
            return TypeTiers[raw]
        except KeyError:
            pass
        # 2) Essai par valeur : 'Fournisseur'
        for tt in TypeTiers:
            if tt.value == raw:
                return tt
    return None


TIERS_COLS = [
    ("ID",         45,  Qt.AlignmentFlag.AlignCenter),
    ("Nom",        200, Qt.AlignmentFlag.AlignLeft),
    ("Type",       95,  Qt.AlignmentFlag.AlignLeft),
    ("Dossier(s)", 135, Qt.AlignmentFlag.AlignLeft),
    ("Compte",     85,  Qt.AlignmentFlag.AlignLeft),
    ("CIN",        92,  Qt.AlignmentFlag.AlignLeft),
    ("IF",         140, Qt.AlignmentFlag.AlignLeft),
    ("Tél.",       95,  Qt.AlignmentFlag.AlignLeft),
    ("Taux RS",    98,  Qt.AlignmentFlag.AlignCenter),
]


def sync_tiers_from_tej_csv_file(
    db_manager,
    filepath: str,
    societe_id: Optional[int] = None,
    create_missing: bool = False,
    overwrite_existing: bool = False,
    update_name: bool = False,
) -> dict:
    """Met à jour (et optionnellement crée) les fiches Tiers depuis un fichier
    bénéficiaires exporté depuis la plateforme TEJ (.csv ou .xlsx).

    Format attendu (colonnes TEJ) :
      Identifiant, Type identifiant, Activité, Nom / Raison Social, Pays,
      Numéro de téléphone, Resident, Email, Adresse, Date de naissance, Date création
    """
    import csv
    import re
    import unicodedata
    from datetime import datetime, date
    from models import Tiers, Societe, TypeTiers

    def _norm_hdr(h: Any) -> str:
        s = unicodedata.normalize("NFKD", str(h or "")).encode("ascii", "ignore").decode("utf-8").lower()
        return re.sub(r"[^a-z0-9]", "", s)

    def _norm_mf(v: Optional[str]) -> str:
        return re.sub(r"[^A-Z0-9]", "", (v or "").upper())

    def _norm_cin(v: Optional[str]) -> str:
        d = re.sub(r"\D", "", v or "")
        return d.zfill(8) if len(d) in (7, 8) else d

    def _norm_name_core(v: Optional[str]) -> str:
        s = unicodedata.normalize("NFKD", v or "").encode("ascii", "ignore").decode("utf-8").lower()
        toks = [tok for tok in re.split(r"[^a-z0-9]+", s) if tok and tok not in {
            "ste", "societe", "sarl", "suarl", "sa", "snc", "ets"
        }]
        core = "".join(toks)
        return core if len(core) >= 4 else re.sub(r"[^a-z0-9]", "", s)

    def _clean_text(v: Any) -> str:
        s = str(v or "").strip()
        s = re.sub(r"\s{2,}", " ", s)
        return s

    def _parse_dob(v: Any) -> Optional[date]:
        s = str(v or "").strip()
        if not s or s in ("--", "-", "N/A", "None"):
            return None
        if isinstance(v, datetime):
            return v.date()
        if isinstance(v, date):
            return v
        for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%Y/%m/%d"):
            try:
                return datetime.strptime(s[:10], fmt).date()
            except ValueError:
                continue
        return None

    # 1. Lire les lignes depuis CSV ou XLSX
    raw_rows: list[dict[str, Any]] = []
    if filepath.lower().endswith(".xlsx"):
        import openpyxl
        wb = openpyxl.load_workbook(filepath, data_only=True, read_only=True)
        ws = wb.active
        if ws is None:
            wb.close()
            raise ValueError("Aucune feuille active dans le fichier Excel.")
        rows_iter = ws.iter_rows(values_only=True)
        hdrs = next(rows_iter, None)
        if not hdrs:
            wb.close()
            raise ValueError("Le fichier Excel est vide.")
        norm_hdrs = [_norm_hdr(h) for h in hdrs]
        for row_vals in rows_iter:
            if not any(v is not None and str(v).strip() != "" for v in row_vals):
                continue
            raw_rows.append({norm_hdrs[i]: row_vals[i] for i in range(min(len(norm_hdrs), len(row_vals)))})
        wb.close()
    else:
        content = None
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                with open(filepath, "r", encoding=enc, newline="") as f:
                    content = f.read()
                break
            except UnicodeDecodeError:
                continue
        if content is None:
            raise ValueError("Impossible de décoder le fichier CSV.")
        first_line = content.splitlines()[0] if content.splitlines() else ""
        delim = ";" if first_line.count(";") > first_line.count(",") else ","
        import io
        reader = csv.reader(io.StringIO(content), delimiter=delim)
        hdrs = next(reader, None)
        if not hdrs:
            raise ValueError("Le fichier CSV est vide.")
        norm_hdrs = [_norm_hdr(h) for h in hdrs]
        for row_vals in reader:
            if not any(v.strip() for v in row_vals):
                continue
            raw_rows.append({norm_hdrs[i]: row_vals[i] for i in range(min(len(norm_hdrs), len(row_vals)))})

    def _get_col(row: dict, *keys: str) -> Any:
        for k in keys:
            if k in row and row[k] is not None:
                return row[k]
        return ""

    res = {
        "total_rows": len(raw_rows),
        "updated": 0,
        "created": 0,
        "unchanged": 0,
        "skipped": 0,
        "details": [],
    }

    session = db_manager.get_session()
    if session is None:
        raise RuntimeError("Impossible d'obtenir une session DB.")

    try:
        all_tiers = session.query(Tiers).all()
        soc_obj = session.get(Societe, societe_id) if societe_id is not None else None

        by_mf_root: dict[str, Any] = {}
        by_cin: dict[str, Any] = {}
        by_name: dict[str, Any] = {}

        from models import _norm_tiers_mf_root, associate_tiers_to_societe

        def _index_tier(t):
            nmf = _norm_mf(t.identifiant_fiscal)
            if len(nmf) >= 6:
                if nmf.isdigit() and len(nmf) in (7, 8):
                    by_cin.setdefault(nmf.zfill(8), t)
                else:
                    rmf = _norm_tiers_mf_root(t.identifiant_fiscal)
                    if rmf:
                        by_mf_root.setdefault(rmf, t)
            ncin = _norm_cin(t.cin)
            if len(ncin) == 8:
                by_cin.setdefault(ncin, t)
            nname = _norm_name_core(t.nom)
            if len(nname) >= 4:
                by_name.setdefault(nname, t)

        for t in all_tiers:
            _index_tier(t)

        for row in raw_rows:
            ident = _clean_text(_get_col(row, "identifiant", "matriculefiscal", "mf", "cin"))
            type_id_str = _clean_text(_get_col(row, "typeidentifiant", "typeid", "type")).lower()
            activite = _clean_text(_get_col(row, "activite", "activit"))
            nom = _clean_text(_get_col(row, "nomraisonsocial", "nomraisonsociale", "raisonsociale", "nom"))
            tel_raw = _clean_text(_get_col(row, "numerodetelephone", "telephone", "tel"))
            email_raw = _clean_text(_get_col(row, "email", "mail"))
            adresse = _clean_text(_get_col(row, "adresse", "address"))
            dob = _parse_dob(_get_col(row, "datedenaissance", "datenaissance", "dob"))

            if not ident and not nom:
                res["skipped"] += 1
                continue

            # Nettoyer valeurs placeholders TEJ ("0", "neant@neant.tn", "--")
            tel = None if (not tel_raw or tel_raw in ("0", "--", "-")) else tel_raw
            email = None if (not email_raw or "neant@" in email_raw.lower() or email_raw in ("--", "-")) else email_raw
            adresse_val = None if (not adresse or adresse in ("--", "-")) else adresse

            is_cin = (
                "cin" in type_id_str
                or "identit" in type_id_str
                or "carte" in type_id_str
                or (ident.isdigit() and len(ident) in (7, 8))
            )
            cin_val = _norm_cin(ident) if (is_cin and ident) else None
            mf_val = ident.upper() if (not is_cin and ident) else None
            mf_root = _norm_tiers_mf_root(mf_val) if mf_val else ""

            # Recherche du tiers existant
            target = None
            if mf_root:
                target = by_mf_root.get(mf_root)
            if target is None and cin_val and len(cin_val) == 8:
                target = by_cin.get(cin_val)
            if target is None and nom:
                cand_by_name = by_name.get(_norm_name_core(nom))
                if cand_by_name is not None:
                    # Vérifier absence de conflit d'identifiant
                    c_mf = _norm_tiers_mf_root(cand_by_name.identifiant_fiscal)
                    c_cin = _norm_cin(cand_by_name.cin)
                    conflict = (
                        (bool(mf_root) and bool(c_mf) and mf_root != c_mf)
                        or (cin_val and len(c_cin) == 8 and cin_val != c_cin)
                    )
                    if not conflict:
                        target = cand_by_name

            if target is not None:
                changes: list[str] = []

                # Identifiant fiscal : compléter si vide, ne jamais raccourcir un MF complet
                if mf_val:
                    cur_mf = (target.identifiant_fiscal or "").strip()
                    if not cur_mf or (overwrite_existing and len(_norm_mf(mf_val)) >= len(_norm_mf(cur_mf)) and cur_mf != mf_val):
                        target.identifiant_fiscal = mf_val
                        changes.append(f"MF={mf_val}")

                # CIN & Type personne
                if cin_val:
                    cur_cin = (target.cin or "").strip()
                    if not cur_cin or (overwrite_existing and _norm_cin(cur_cin) != cin_val):
                        target.cin = cin_val
                        changes.append(f"CIN={cin_val}")
                    if getattr(target, "type_personne", None) != "PP":
                        target.type_personne = "PP"
                        changes.append("PP")
                elif mf_val and not getattr(target, "type_personne", None):
                    target.type_personne = "PM"

                # Date de naissance (requis TEJ pour PP)
                if dob and (not target.date_naissance or (overwrite_existing and target.date_naissance != dob)):
                    target.date_naissance = dob
                    changes.append(f"DN={dob.strftime('%d/%m/%Y')}")

                # Téléphone, Email, Adresse
                if tel and (not (target.telephone or "").strip() or (overwrite_existing and target.telephone != tel)):
                    target.telephone = tel
                    changes.append("Tél")
                if email and (not (target.email or "").strip() or (overwrite_existing and target.email != email)):
                    target.email = email
                    changes.append("Email")
                if adresse_val and (not (target.adresse or "").strip() or (overwrite_existing and target.adresse != adresse_val)):
                    target.adresse = adresse_val
                    changes.append("Adresse")

                # Activité -> stockée dans notes si absente
                if activite:
                    cur_notes = (target.notes or "").strip()
                    if activite.lower() not in cur_notes.lower():
                        if not cur_notes:
                            target.notes = f"Activité : {activite}"
                            changes.append("Activité")
                        elif overwrite_existing:
                            target.notes = f"{cur_notes} | Activité : {activite}"
                            changes.append("Activité")

                # Raison sociale / nom (uniquement si demandé explicitement)
                if update_name and nom and (target.nom or "").strip() != nom:
                    target.nom = nom
                    changes.append("Nom")

                # Association au dossier courant si non encore lié
                if soc_obj is not None and target.societe_id is not None and target.societe_id != societe_id:
                    was_linked = soc_obj in target.societes_associees
                    associate_tiers_to_societe(session, target, societe_id)
                    if not was_linked:
                        changes.append("Dossier")

                if changes:
                    _index_tier(target)
                    res["updated"] += 1
                    res["details"].append(f"✏️ {target.nom} : {', '.join(changes)}")
                else:
                    res["unchanged"] += 1
            elif create_missing:
                new_t = Tiers(
                    societe_id=societe_id,
                    type_tiers=TypeTiers.FOURNISSEUR,
                    is_fournisseur=True,
                    nom=nom or ident,
                    identifiant_fiscal=mf_val,
                    cin=cin_val,
                    type_personne="PP" if is_cin else "PM",
                    date_naissance=dob,
                    telephone=tel,
                    email=email,
                    adresse=adresse_val,
                    notes=f"Activité : {activite}" if activite else None,
                    rs_applicable=True,
                )
                session.add(new_t)
                session.flush()
                _index_tier(new_t)
                res["created"] += 1
                res["details"].append(f"➕ {new_t.nom} ({mf_val or cin_val or '—'})")
            else:
                res["skipped"] += 1

        session.commit()
        return res
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


class _TiersSortItem(QTableWidgetItem):
    """QTableWidgetItem avec clé de tri personnalisée (numérique ou insensible à la casse)."""

    def __init__(self, text: str, sort_key: Any = None):
        super().__init__(text)
        self._sort_key = sort_key if sort_key is not None else text.lower()

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, _TiersSortItem):
            try:
                return bool(self._sort_key < other._sort_key)
            except TypeError:
                return str(self._sort_key) < str(other._sort_key)
        return super().__lt__(other)


def detecter_doublons_salaries_clusters(
    session,
    societe_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Détecte de façon fiable les doublons de salariés (dans un dossier ou inter-sociétés)
    selon :
      1. Même CIN (normalisé 8 chiffres)
      2. Même N° CNSS (chiffres bruts, avec ou sans tiret : 16481594-06 == 1648159406)
      3. Même nom normalisé, préfixe tronqué PolyPaye (>= 10 car.), mots inversés ou
         faute de frappe mineure (similarité >= 0,90) — uniquement si CIN et CNSS ne
         sont pas en conflit.

    Retourne une liste de dicts : `{"keep": Tiers, "duplicates": [Tiers, ...], "reason": str}`.
    """
    import difflib
    import re
    import unicodedata
    from sqlalchemy import and_, or_
    from sqlalchemy.orm import selectinload
    from models import Tiers, TypeTiers, tiers_role_filter

    def _norm_cin(v: Any) -> str:
        d = re.sub(r"\D", "", str(v or ""))
        if not d or set(d) == {"0"}:
            return ""
        return d.zfill(8) if len(d) < 8 else d[:8]

    def _norm_cnss(v: Any) -> str:
        d = re.sub(r"\D", "", str(v or ""))
        if not d or set(d) == {"0"} or len(d) < 6:
            return ""
        # Excel supprime souvent le 0 initial d'un N° CNSS à 10 chiffres (ex: 0712345601 -> 712345601)
        if len(d) == 9:
            d = d.zfill(10)
        return d

    def _same_cnss(c1: str, c2: str) -> bool:
        if not c1 or not c2:
            return False
        if c1 == c2:
            return True
        # Même racine 8 chiffres (l'un sans clé 2 chiffres, l'autre complet 10 chiffres)
        if len(c1) >= 8 and len(c2) >= 8 and c1[:8] == c2[:8]:
            return True
        return False

    def _norm_name(v: Any) -> str:
        s = unicodedata.normalize("NFKD", str(v or "")).encode("ascii", "ignore").decode("utf-8").lower()
        s = re.sub(r"[^a-z0-9\s]", " ", s)
        return " ".join(s.split())

    q = (
        session.query(Tiers)
        .options(selectinload(Tiers.societe), selectinload(Tiers.societes_associees))
        .filter(tiers_role_filter(TypeTiers.SALARIE))
    )
    if societe_id is not None:
        q = q.filter(
            or_(
                Tiers.salarie_societe_id == societe_id,
                and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == societe_id),
            )
        )
    salaries = q.order_by(Tiers.id.asc()).all()
    if len(salaries) < 2:
        return []

    # Pré-calcul des clés normalisées
    meta: list[dict[str, Any]] = []
    for t in salaries:
        n_str = _norm_name(t.nom)
        toks = [tok for tok in n_str.split() if tok not in {"b", "bt", "ben", "bent", "el", "al"}]
        meta.append({
            "obj": t,
            "cin": _norm_cin(t.cin),
            "cnss": _norm_cnss(getattr(t, "matricule_cnss", None)),
            "name": n_str,
            "tokens": set(toks),
        })

    # Union-Find pour regrouper les doublons transitifs
    n = len(meta)
    parent = list(range(n))
    reasons: dict[int, set[str]] = {i: set() for i in range(n)}

    def _find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def _union(i: int, j: int, reason: str) -> None:
        ri, rj = _find(i), _find(j)
        if ri != rj:
            parent[rj] = ri
            reasons[ri].update(reasons[rj])
        reasons[ri].add(reason)

    for i in range(n):
        mi = meta[i]
        for j in range(i + 1, n):
            mj = meta[j]

            # 1. Même CIN
            if mi["cin"] and mj["cin"] and mi["cin"] == mj["cin"]:
                _union(i, j, "CIN identique")
                continue

            # 2. Même N° CNSS (complet 10 chiffres ou racine 8 chiffres, tolérant le 0 initial perdu)
            if _same_cnss(mi["cnss"], mj["cnss"]):
                _union(i, j, "N° CNSS identique")
                continue

            # Deux CIN valides explicitement différents -> personnes distinctes
            if mi["cin"] and mj["cin"] and mi["cin"] != mj["cin"]:
                continue

            ni, nj = mi["name"], mj["name"]
            if not ni or not nj:
                continue

            # 3. Nom complet exactement identique (même si un N° CNSS a une faute de saisie ou un format différent)
            if ni == nj:
                if mi["cnss"] and mj["cnss"] and not _same_cnss(mi["cnss"], mj["cnss"]):
                    if len(ni) >= 12 and len(ni.split()) >= 3:
                        _union(i, j, "Nom identique (CNSS différents)")
                else:
                    _union(i, j, "Nom identique")
                continue

            # Pour les rapprochements approximatifs (préfixe/similarité), ne pas fusionner si deux CNSS différents
            if mi["cnss"] and mj["cnss"] and not _same_cnss(mi["cnss"], mj["cnss"]):
                continue

            # 4. Préfixe / troncature PolyPaye (ex: 'ben abdallah wassim ben ahm' vs '... ben ahmed ben salem')
            short, long_ = (ni, nj) if len(ni) <= len(nj) else (nj, ni)
            if len(short) >= 10 and (long_.startswith(short + " ") or (len(short) >= 16 and long_.startswith(short))):
                _union(i, j, "Nom tronqué / préfixe")
                continue

            # 5. Mêmes mots dans un ordre différent (ex: Nom Prénom vs Prénom Nom)
            if len(mi["tokens"]) >= 2 and mi["tokens"] == mj["tokens"]:
                _union(i, j, "Nom/Prénom inversés")
                continue

            # 6. Faute de frappe mineure (ex: YAHIAQUI vs YAHIAOUI)
            if len(short) >= 10 and difflib.SequenceMatcher(None, ni, nj).ratio() >= 0.90:
                _union(i, j, "Nom similaire")

    groups: dict[int, list[Any]] = {}
    for idx in range(n):
        root = _find(idx)
        groups.setdefault(root, []).append(meta[idx]["obj"])

    def _score_keep(t: Any) -> tuple:
        actif = 1 if getattr(t, "salarie_actif", True) is not False else 0
        has_cin = 1 if _norm_cin(t.cin) else 0
        has_cnss = 1 if _norm_cnss(getattr(t, "matricule_cnss", None)) else 0
        has_dn = 1 if getattr(t, "date_naissance", None) is not None else 0
        has_sal = 1 if float(getattr(t, "salaire_base", 0.0) or 0.0) > 0.0 else 0
        has_pr = 1 if (
            float(getattr(t, "prime_transport", 0.0) or 0.0)
            + float(getattr(t, "prime_presence", 0.0) or 0.0)
            + float(getattr(t, "autres_primes", 0.0) or 0.0)
        ) > 0.0 else 0
        de = getattr(t, "date_entree", None)
        de_ord = de.toordinal() if (de is not None and hasattr(de, "toordinal")) else 0
        nom_len = len((t.nom or "").strip())
        return (actif, has_cin + has_cnss + has_dn, has_sal + has_pr, de_ord, nom_len, -int(t.id or 0))

    clusters: list[dict[str, Any]] = []
    for root, objs in groups.items():
        if len(objs) < 2:
            continue
        ordered = sorted(objs, key=_score_keep, reverse=True)
        clusters.append({
            "keep": ordered[0],
            "duplicates": ordered[1:],
            "reason": ", ".join(sorted(reasons.get(root, set()))),
        })
    return clusters


def _clean_valid_cin(val: Any) -> Optional[str]:
    """Retourne un CIN tunisien valide sur 8 chiffres, ou None si vide / zéros / tiret."""
    import re
    d = re.sub(r"\D", "", str(val or ""))
    if not d or set(d) == {"0"} or len(d) > 8:
        return None
    return d.zfill(8)


def _clean_valid_cnss(val: Any) -> Optional[str]:
    """Retourne un N° CNSS valide (formaté 00000000-00 si 10 chiffres), ou None si vide / zéros / tiret."""
    import re
    s = str(val or "").strip()
    d = re.sub(r"\D", "", s)
    if not d or set(d) == {"0"} or len(d) < 6:
        return None
    if len(d) == 10:
        return f"{d[:8]}-{d[8:]}"
    return s[:30]


def transferer_paies_avant_fusion_tiers(session, keep_id: int, delete_id: int) -> dict[str, Any]:
    """Transfère les fiches de paie (`PaieMensuelle`) et les détails de retenues (`RetenueDetail`)
    du tiers `delete_id` vers `keep_id` avant suppression du doublon (évite `paies_mensuelles_tiers_id_fkey`).

    Garantit qu'aucun N° CIN, N° CNSS, date de naissance, salaire ou prime n'est perdu :
      - Récupère les valeurs valides depuis `keep_t`, `del_t`, `PaieMensuelle` et `RetenueDetail`.
      - Propage le CIN et le N° CNSS valides sur `keep_t` et sur TOUTES ses fiches de paie.
      - Retourne un dictionnaire `preserved` à réappliquer après `db_manager.merge_tiers`.
    """
    from models import PaieMensuelle, RetenueDetail, Societe, Tiers, TypeTiers

    keep_t = session.get(Tiers, keep_id)
    del_t = session.get(Tiers, delete_id)
    if keep_t is None or del_t is None:
        return {
            "paies_transferees": 0,
            "paies_doublons_supprimees": 0,
            "retenues_details": 0,
            "preserved": {},
        }

    # Pré-charger les paies et retenues des deux fiches pour récupérer tout CIN/CNSS présent
    keep_paies = session.query(PaieMensuelle).filter(PaieMensuelle.tiers_id == keep_id).all()
    del_paies = session.query(PaieMensuelle).filter(PaieMensuelle.tiers_id == delete_id).all()
    all_paies_both = list(keep_paies) + list(del_paies)

    ret_details_both = (
        session.query(RetenueDetail)
        .filter(RetenueDetail.tiers_id.in_([keep_id, delete_id]))
        .all()
    )

    # 1. Déterminer le meilleur CIN et le meilleur N° CNSS valides parmi toutes les sources
    best_cin = _clean_valid_cin(getattr(keep_t, "cin", None)) or _clean_valid_cin(getattr(del_t, "cin", None))
    if not best_cin:
        for p in all_paies_both:
            best_cin = _clean_valid_cin(getattr(p, "cin", None))
            if best_cin:
                break
    if not best_cin:
        for rd in ret_details_both:
            best_cin = _clean_valid_cin(getattr(rd, "cin_beneficiaire", None))
            if best_cin:
                break

    best_cnss = (
        _clean_valid_cnss(getattr(keep_t, "matricule_cnss", None))
        or _clean_valid_cnss(getattr(del_t, "matricule_cnss", None))
    )
    if not best_cnss:
        for p in all_paies_both:
            best_cnss = _clean_valid_cnss(getattr(p, "matricule_cnss", None))
            if best_cnss:
                break
    if not best_cnss:
        for rd in ret_details_both:
            cand_if = getattr(rd, "identifiant_fiscal_beneficiaire", None)
            # Ne pas confondre un CIN (8 chiffres) avec un N° CNSS (10 chiffres)
            if cand_if and "-" in str(cand_if):
                best_cnss = _clean_valid_cnss(cand_if)
                if best_cnss:
                    break

    # 2. Compléter les rôles et champs vides sur keep_t depuis del_t
    if getattr(del_t, "is_salarie", False) or getattr(del_t, "type_tiers", None) == TypeTiers.SALARIE:
        keep_t.is_salarie = True
    if getattr(del_t, "is_client", False) or getattr(del_t, "type_tiers", None) == TypeTiers.CLIENT:
        keep_t.is_client = True
    if getattr(del_t, "is_fournisseur", False) or getattr(del_t, "type_tiers", None) == TypeTiers.FOURNISSEUR:
        keep_t.is_fournisseur = True
    if getattr(del_t, "is_bailleur", False) or getattr(del_t, "type_tiers", None) == TypeTiers.BAILLEUR:
        keep_t.is_bailleur = True

    if best_cin:
        keep_t.cin = best_cin
    if best_cnss:
        keep_t.matricule_cnss = best_cnss

    for attr in (
        "date_naissance", "poste_salarie", "date_entree",
        "telephone", "email", "adresse", "banque_beneficiaire", "rib", "identifiant_fiscal",
    ):
        cur_v = getattr(keep_t, attr, None)
        del_v = getattr(del_t, attr, None)
        if (cur_v is None or (isinstance(cur_v, str) and not cur_v.strip())) and del_v:
            setattr(keep_t, attr, del_v)

    for num_attr in (
        "salaire_base", "prime_transport", "prime_presence",
        "prime_rendement", "prime_anciennete", "autres_primes",
    ):
        if float(getattr(keep_t, num_attr, 0.0) or 0.0) <= 0.0:
            dv = float(getattr(del_t, num_attr, 0.0) or 0.0)
            if dv > 0.0:
                setattr(keep_t, num_attr, dv)

    if not getattr(keep_t, "chef_famille", False) and getattr(del_t, "chef_famille", False):
        keep_t.chef_famille = True
    if int(getattr(keep_t, "nb_enfants_charge", 0) or 0) == 0 and int(getattr(del_t, "nb_enfants_charge", 0) or 0) > 0:
        keep_t.nb_enfants_charge = int(del_t.nb_enfants_charge)

    if getattr(keep_t, "salarie_societe_id", None) is None and getattr(del_t, "salarie_societe_id", None) is not None:
        keep_t.salarie_societe_id = del_t.salarie_societe_id

    # Conserver l'association aux deux sociétés si le salarié a changé de société
    if keep_t.societe_id is not None:
        sids_to_link: set[int] = {int(keep_t.societe_id)}
        if del_t.societe_id is not None:
            sids_to_link.add(int(del_t.societe_id))
        if getattr(del_t, "salarie_societe_id", None) is not None:
            sids_to_link.add(int(del_t.salarie_societe_id))
        for sa in getattr(del_t, "societes_associees", []) or []:
            if getattr(sa, "id", None) is not None:
                sids_to_link.add(int(sa.id))
        existing_assoc = {int(sa.id) for sa in (getattr(keep_t, "societes_associees", []) or []) if getattr(sa, "id", None) is not None}
        for sid in sorted(sids_to_link - existing_assoc):
            soc_obj = session.get(Societe, sid)
            if soc_obj is not None:
                keep_t.societes_associees.append(soc_obj)

    # Snapshot des champs critiques à préserver après db_manager.merge_tiers()
    preserved: dict[str, Any] = {
        "cin": best_cin,
        "matricule_cnss": best_cnss,
        "date_naissance": getattr(keep_t, "date_naissance", None),
        "poste_salarie": getattr(keep_t, "poste_salarie", None),
        "date_entree": getattr(keep_t, "date_entree", None),
        "telephone": getattr(keep_t, "telephone", None),
        "email": getattr(keep_t, "email", None),
        "adresse": getattr(keep_t, "adresse", None),
        "banque_beneficiaire": getattr(keep_t, "banque_beneficiaire", None),
        "rib": getattr(keep_t, "rib", None),
        "salaire_base": getattr(keep_t, "salaire_base", None),
        "prime_transport": getattr(keep_t, "prime_transport", None),
        "prime_presence": getattr(keep_t, "prime_presence", None),
        "prime_rendement": getattr(keep_t, "prime_rendement", None),
        "prime_anciennete": getattr(keep_t, "prime_anciennete", None),
        "autres_primes": getattr(keep_t, "autres_primes", None),
        "chef_famille": bool(getattr(keep_t, "chef_famille", False)),
        "nb_enfants_charge": int(getattr(keep_t, "nb_enfants_charge", 0) or 0),
        "salarie_societe_id": getattr(keep_t, "salarie_societe_id", None),
        "is_salarie": bool(getattr(keep_t, "is_salarie", False)),
    }

    # 3. Transférer / dédoublonner les fiches de paie (PaieMensuelle)
    def _paie_merge_key(p_obj: Any) -> tuple[int, str]:
        did = getattr(p_obj, "declaration_id", None)
        if did is not None:
            k_period = int(did)
        else:
            k_period = -(int(getattr(p_obj, "annee", 0) or 0) * 100 + int(getattr(p_obj, "mois", 0) or 0))
        return (k_period, str(getattr(p_obj, "type_paie", None) or "MENSUEL").upper())

    keep_by_key: dict[tuple[int, str], Any] = {}
    for kp in keep_paies:
        if best_cin and not _clean_valid_cin(getattr(kp, "cin", None)):
            kp.cin = best_cin
        if best_cnss and not _clean_valid_cnss(getattr(kp, "matricule_cnss", None)):
            kp.matricule_cnss = best_cnss
        key = _paie_merge_key(kp)
        keep_by_key[key] = kp

    paies_transferees = 0
    paies_doublons_supprimees = 0
    decls_to_resync: set[int] = set()

    for dp in del_paies:
        key = _paie_merge_key(dp)
        kp = keep_by_key.get(key)
        if kp is None:
            dp.tiers_id = keep_id
            if best_cin and not _clean_valid_cin(getattr(dp, "cin", None)):
                dp.cin = best_cin
            if best_cnss and not _clean_valid_cnss(getattr(dp, "matricule_cnss", None)):
                dp.matricule_cnss = best_cnss
            keep_by_key[key] = dp
            paies_transferees += 1
        else:
            kp_closed = bool(getattr(kp, "est_cloturee", False))
            dp_closed = bool(getattr(dp, "est_cloturee", False))
            if dp_closed and not kp_closed:
                session.delete(kp)
                dp.tiers_id = keep_id
                if best_cin and not _clean_valid_cin(getattr(dp, "cin", None)):
                    dp.cin = best_cin
                if best_cnss and not _clean_valid_cnss(getattr(dp, "matricule_cnss", None)):
                    dp.matricule_cnss = best_cnss
                keep_by_key[key] = dp
                paies_transferees += 1
                paies_doublons_supprimees += 1
            else:
                if not kp_closed and float(dp.salaire_brut or 0.0) > float(kp.salaire_brut or 0.0):
                    for fld in (
                        "salaire_base", "jours_travailles", "jours_feries", "jours_conges",
                        "heures_sup", "montant_heures_sup", "prime_transport", "prime_presence",
                        "prime_rendement", "prime_anciennete", "autres_primes", "salaire_brut",
                        "retenue_cnss", "cnss_patronale", "salaire_imposable", "rs_irpp",
                        "css_salarie", "net_a_payer",
                    ):
                        setattr(kp, fld, getattr(dp, fld, None))
                session.delete(dp)
                paies_doublons_supprimees += 1
                if not kp_closed and dp.declaration_id is not None:
                    decls_to_resync.add(int(dp.declaration_id))

    # 4. Réaffecter RetenueDetail (détails nominatifs IRPP / CSS / RS)
    ret_det_updated = (
        session.query(RetenueDetail)
        .filter(RetenueDetail.tiers_id == delete_id)
        .update({"tiers_id": keep_id}, synchronize_session=False)
    )

    session.flush()

    if decls_to_resync:
        try:
            from paie_dialog_qt import synchroniser_paie_vers_declaration
            for did in sorted(decls_to_resync):
                synchroniser_paie_vers_declaration(session, did)
        except Exception as e:
            logger.warning(f"transferer_paies_avant_fusion_tiers resync: {e}")

    # 5. Transférer les primes personnalisées (paie_config.json) si absentes sur keep_id
    try:
        from config_manager import get_primes_salarie, save_primes_salarie
        if not get_primes_salarie(keep_id):
            del_primes = get_primes_salarie(delete_id)
            if del_primes:
                save_primes_salarie(keep_id, del_primes)
    except Exception:
        pass

    return {
        "paies_transferees": paies_transferees,
        "paies_doublons_supprimees": paies_doublons_supprimees,
        "retenues_details": int(ret_det_updated or 0),
        "preserved": preserved,
    }


def restaurer_champs_apres_fusion_tiers(session, keep_id: int, preserved: dict[str, Any]) -> None:
    """Garantit après `db_manager.merge_tiers()` qu'aucun champ critique (CIN, CNSS, date de naissance,
    salaire, primes) n'a été effacé sur `keep_id`."""
    if not preserved:
        return
    from models import Tiers

    keep_t = session.get(Tiers, keep_id)
    if keep_t is None:
        return

    if preserved.get("cin") and not _clean_valid_cin(getattr(keep_t, "cin", None)):
        keep_t.cin = preserved["cin"]
    if preserved.get("matricule_cnss") and not _clean_valid_cnss(getattr(keep_t, "matricule_cnss", None)):
        keep_t.matricule_cnss = preserved["matricule_cnss"]

    for attr in (
        "date_naissance", "poste_salarie", "date_entree",
        "telephone", "email", "adresse", "banque_beneficiaire", "rib", "salarie_societe_id",
    ):
        val = preserved.get(attr)
        cur = getattr(keep_t, attr, None)
        if val and (cur is None or (isinstance(cur, str) and not cur.strip())):
            setattr(keep_t, attr, val)

    for num_attr in (
        "salaire_base", "prime_transport", "prime_presence",
        "prime_rendement", "prime_anciennete", "autres_primes",
    ):
        val = float(preserved.get(num_attr) or 0.0)
        if val > 0.0 and float(getattr(keep_t, num_attr, 0.0) or 0.0) <= 0.0:
            setattr(keep_t, num_attr, val)

    if preserved.get("chef_famille") and not getattr(keep_t, "chef_famille", False):
        keep_t.chef_famille = True
    if int(preserved.get("nb_enfants_charge") or 0) > 0 and int(getattr(keep_t, "nb_enfants_charge", 0) or 0) == 0:
        keep_t.nb_enfants_charge = int(preserved["nb_enfants_charge"])
    if preserved.get("is_salarie"):
        keep_t.is_salarie = True

    session.flush()


def reparer_cin_cnss_salaries(session, societe_id: Optional[int] = None) -> dict[str, int]:
    """Récupère les N° CIN et N° CNSS manquants sur les fiches Tiers Salariés depuis
    l'historique des fiches de paie (`PaieMensuelle`) et les détails de retenues (`RetenueDetail`),
    puis resynchronise les CIN / N° CNSS vers les fiches de paie qui en seraient dépourvues."""
    import re
    import unicodedata
    from sqlalchemy import and_, or_
    from models import PaieMensuelle, RetenueDetail, Tiers, TypeTiers, tiers_role_filter

    def _norm_nom(v: Any) -> str:
        s = unicodedata.normalize("NFKD", str(v or "")).encode("ascii", "ignore").decode("utf-8").lower()
        return " ".join(re.sub(r"[^a-z0-9\s]", " ", s).split())

    q = session.query(Tiers).filter(tiers_role_filter(TypeTiers.SALARIE))
    if societe_id is not None:
        q = q.filter(
            or_(
                Tiers.salarie_societe_id == societe_id,
                and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == societe_id),
            )
        )
    salaries = q.all()
    if not salaries:
        return {"cin_repares": 0, "cnss_repares": 0, "paies_maj": 0, "encore_incomplets": 0}

    # Indexer tous les CIN / N° CNSS existants dans PaieMensuelle et RetenueDetail
    cin_by_tid: dict[int, str] = {}
    cnss_by_tid: dict[int, str] = {}
    cin_by_nom: dict[str, str] = {}
    cnss_by_nom: dict[str, str] = {}

    for p in session.query(PaieMensuelle).order_by(PaieMensuelle.id.desc()).all():
        c_v = _clean_valid_cin(getattr(p, "cin", None))
        n_v = _clean_valid_cnss(getattr(p, "matricule_cnss", None))
        nk = _norm_nom(getattr(p, "salarie_nom", None))
        if p.tiers_id is not None:
            tid = int(p.tiers_id)
            if c_v and tid not in cin_by_tid:
                cin_by_tid[tid] = c_v
            if n_v and tid not in cnss_by_tid:
                cnss_by_tid[tid] = n_v
        if nk:
            if c_v and nk not in cin_by_nom:
                cin_by_nom[nk] = c_v
            if n_v and nk not in cnss_by_nom:
                cnss_by_nom[nk] = n_v

    for rd in session.query(RetenueDetail).order_by(RetenueDetail.id.desc()).all():
        c_v = _clean_valid_cin(getattr(rd, "cin_beneficiaire", None))
        if_v = getattr(rd, "identifiant_fiscal_beneficiaire", None)
        n_v = _clean_valid_cnss(if_v) if (if_v and "-" in str(if_v)) else None
        nk = _norm_nom(getattr(rd, "nom_beneficiaire", None))
        if rd.tiers_id is not None:
            tid = int(rd.tiers_id)
            if c_v and tid not in cin_by_tid:
                cin_by_tid[tid] = c_v
            if n_v and tid not in cnss_by_tid:
                cnss_by_tid[tid] = n_v
        if nk:
            if c_v and nk not in cin_by_nom:
                cin_by_nom[nk] = c_v
            if n_v and nk not in cnss_by_nom:
                cnss_by_nom[nk] = n_v

    cin_repares = cnss_repares = paies_maj = encore_incomplets = 0
    for t in salaries:
        tid = int(t.id)
        nk = _norm_nom(t.nom)
        cur_cin = _clean_valid_cin(t.cin)
        cur_cnss = _clean_valid_cnss(getattr(t, "matricule_cnss", None))

        if not cur_cin:
            found_cin = cin_by_tid.get(tid) or (cin_by_nom.get(nk) if nk else None)
            if found_cin:
                t.cin = found_cin
                cur_cin = found_cin
                cin_repares += 1
        elif t.cin != cur_cin:
            t.cin = cur_cin

        if not cur_cnss:
            found_cnss = cnss_by_tid.get(tid) or (cnss_by_nom.get(nk) if nk else None)
            if found_cnss:
                t.matricule_cnss = found_cnss
                cur_cnss = found_cnss
                cnss_repares += 1
        elif getattr(t, "matricule_cnss", None) != cur_cnss:
            t.matricule_cnss = cur_cnss

        if not cur_cin or not cur_cnss:
            encore_incomplets += 1

        # Propager vers les fiches de paie du salarié si manquants
        if cur_cin or cur_cnss:
            for p in session.query(PaieMensuelle).filter(PaieMensuelle.tiers_id == tid).all():
                changed = False
                if cur_cin and not _clean_valid_cin(p.cin):
                    p.cin = cur_cin
                    changed = True
                if cur_cnss and not _clean_valid_cnss(p.matricule_cnss):
                    p.matricule_cnss = cur_cnss
                    changed = True
                if changed:
                    paies_maj += 1

    session.flush()
    return {
        "cin_repares": cin_repares,
        "cnss_repares": cnss_repares,
        "paies_maj": paies_maj,
        "encore_incomplets": encore_incomplets,
    }


class TiersSearchDialogQt(QDialog):
    """
    Fenêtre de recherche et sélection d'un tiers.

    Usage :
        dlg = TiersSearchDialogQt(parent, db_manager,
                                   type_tiers=TypeTiers.FOURNISSEUR)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            tiers = dlg.selected_tiers
    """

    def __init__(self, parent: Optional[QWidget], db_manager,
                 type_tiers=None, title: str = "Rechercher un tiers",
                 societe_id: Optional[int] = None, mode: str = "select"):
        super().__init__(parent)
        self.db_manager    = db_manager
        self.type_tiers    = type_tiers
        self.societe_id    = societe_id
        self.mode          = mode
        self.selected_tiers = None

        if self.mode == "manage" and title == "Rechercher un tiers":
            title = "📁 Fichier des Tiers (Clients & Fournisseurs)"
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumSize(900, 540)
        self.resize(1040, 620)
        self._build()
        self._apply_theme()
        from ui_studio_manager import apply_window_customization
        apply_window_customization(self, "TiersCreateDialogQt")
        self._search()

    @contextmanager
    def _db_session(self):
        session = self.db_manager.get_session()
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _build(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(14, 14, 14, 14)

        bar = QHBoxLayout()
        self._search_field = QLineEdit()
        self._search_field.setPlaceholderText("Nom, CIN ou identifiant fiscal…")
        self._search_field.returnPressed.connect(self._search)
        from ui_components_qt import Debouncer
        self._search_debouncer = Debouncer(self._search, delay_ms=200, parent=self)
        self._search_field.textChanged.connect(self._search_debouncer.trigger)
        bar.addWidget(self._search_field, stretch=1)

        self._type_combo = QComboBox()
        self._type_combo.addItems(["Tous les types", "Fournisseurs", "Clients", "Salariés", "Autres"])
        from models import TypeTiers
        if self.type_tiers == TypeTiers.FOURNISSEUR:
            self._type_combo.setCurrentIndex(1)
        elif self.type_tiers == TypeTiers.CLIENT:
            self._type_combo.setCurrentIndex(2)
        elif self.type_tiers == TypeTiers.SALARIE:
            self._type_combo.setCurrentIndex(3)
        elif self.type_tiers == TypeTiers.AUTRE:
            self._type_combo.setCurrentIndex(4)
        self._type_combo.currentIndexChanged.connect(self._on_type_filter_changed)
        bar.addWidget(self._type_combo)

        self._btn_search = QPushButton("🔍 Rechercher")
        self._btn_search.clicked.connect(self._search)
        bar.addWidget(self._btn_search)
        vl.addLayout(bar)

        # ── Filtrage par dossier (société) ─────────────────────────────
        bar_dossier = QHBoxLayout()
        lbl_dossier = QLabel("🏢 Dossier :")
        lbl_dossier.setStyleSheet(f"font-weight: bold; color: {COLORS['text_primary']};")
        bar_dossier.addWidget(lbl_dossier)

        self._dossier_combo = QComboBox()
        self._dossier_combo.addItem("🏢 Tous les dossiers", None)
        try:
            from models import Societe
            from compat_bridge import get_current_user
            from permissions_manager import filter_accessible_societes, can_access_societe
            user = get_current_user()
            if self.societe_id is not None and not can_access_societe(user, self.societe_id):
                self.societe_id = None
            with self._db_session() as session:
                socs = session.query(Societe).order_by(Societe.raison_sociale).all()
                socs = filter_accessible_societes(user, socs)
                for s in socs:
                    self._dossier_combo.addItem(f"📁 {s.raison_sociale}", s.id)
            if self.societe_id is not None:
                idx_soc = self._dossier_combo.findData(self.societe_id)
                if idx_soc >= 0:
                    self._dossier_combo.setCurrentIndex(idx_soc)
        except Exception as e:
            logger.debug(f"TiersSearchDialogQt dossier combo: {e}")
        self._dossier_combo.currentIndexChanged.connect(self._search)
        bar_dossier.addWidget(self._dossier_combo)

        self._chk_inclure_globaux = QCheckBox("Inclure tiers globaux")
        self._chk_inclure_globaux.setChecked(True)
        self._chk_inclure_globaux.toggled.connect(self._search)
        bar_dossier.addSpacing(8)
        bar_dossier.addWidget(self._chk_inclure_globaux)
        bar_dossier.addStretch()
        vl.addLayout(bar_dossier)

        from i18n import tr
        self._table = QTableWidget(0, len(TIERS_COLS))
        self._table.setHorizontalHeaderLabels([tr(c[0]) for c in TIERS_COLS])
        self._table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.horizontalHeader().setSortIndicatorShown(True)
        self._table.setSortingEnabled(True)
        self._table.cellDoubleClicked.connect(self._on_table_cell_double_clicked)
        self._table.itemSelectionChanged.connect(self._update_btn_state)
        for i, (_, w, _) in enumerate(TIERS_COLS):
            self._table.setColumnWidth(i, w)
        vl.addWidget(self._table)

        btn_bar = QHBoxLayout()
        self._btn_new = QPushButton(tr("➕ Nouveau tiers"))
        self._btn_new.clicked.connect(self._create_new)

        self._btn_edit = QPushButton(tr("✏️ Modifier"))
        self._btn_edit.clicked.connect(self._edit_selected_tiers)
        self._btn_edit.setEnabled(False)

        self._btn_delete = QPushButton(tr("🗑️ Supprimer"))
        self._btn_delete.setToolTip("Supprimer le tiers sélectionné s'il n'a ni facture (client ou fournisseur) ni contrat de location")
        self._btn_delete.clicked.connect(self._delete_selected_tiers)
        self._btn_delete.setEnabled(False)

        self._btn_merge = QPushButton(tr("🔀 Fusionner"))
        self._btn_merge.setToolTip("Sélectionnez deux tiers pour les fusionner manuellement")
        self._btn_merge.clicked.connect(self._merge_selected)
        self._btn_merge.setEnabled(False)

        self._btn_auto_merge = QPushButton(tr("⚡ Fusionner doublons auto"))
        self._btn_auto_merge.setToolTip("Détecte et fusionne automatiquement tous les doublons de tiers")
        self._btn_auto_merge.clicked.connect(self._auto_merge_duplicates)

        self._btn_repair_cin = QPushButton(tr("🔧 Réparer CIN/CNSS"))
        self._btn_repair_cin.setToolTip(
            "Restaure les N° CIN et N° CNSS manquants des salariés depuis les fiches de paie et retenues"
        )
        self._btn_repair_cin.clicked.connect(self._repair_salaries_cin_cnss)

        self._btn_factures = QPushButton(tr("📄 Factures"))
        self._btn_factures.setToolTip("Consulter la liste des factures associées au tiers sélectionné (Remarque 10)")
        self._btn_factures.clicked.connect(self._show_selected_tiers_factures)
        self._btn_factures.setEnabled(False)

        self._btn_suspensions = QPushButton(tr("🛡️ Suspensions TVA/FODEC"))
        self._btn_suspensions.setToolTip("Gérer les attestations d'exonération / suspension de TVA et FODEC du tiers sélectionné")
        self._btn_suspensions.clicked.connect(self._open_selected_tiers_suspensions)
        self._btn_suspensions.setEnabled(False)

        self._btn_doc_comm = QPushButton(tr("🛒 Document Commercial"))
        self._btn_doc_comm.setToolTip("Créer directement un Devis, BC, BL/BR ou Facture pour le tiers sélectionné")
        self._btn_doc_comm.clicked.connect(self._create_doc_comm_for_selected_tiers)
        self._btn_doc_comm.setEnabled(False)

        self._btn_releve_pdf = QPushButton(tr("📑 Relevé de compte PDF"))
        self._btn_releve_pdf.setToolTip("Générer le Relevé de compte chronologique Client / Fournisseur en PDF A4 (Sage 100)")
        self._btn_releve_pdf.clicked.connect(self._export_selected_tiers_releve_pdf)
        self._btn_releve_pdf.setEnabled(False)

        self._btn_sans_tiers = QPushButton(tr("⚠️ Factures sans tiers"))
        self._btn_sans_tiers.setToolTip("Afficher la liste des factures dont le tiers n'est pas encore enregistré (Remarque 11)")
        self._btn_sans_tiers.clicked.connect(self._open_factures_sans_tiers)

        self._btn_export = QPushButton(tr("📊 Exporter"))
        self._btn_export.setToolTip("Exporter la liste des tiers affichés vers Excel (.xlsx) ou CSV (.csv)")
        self._btn_export.clicked.connect(self._export_tiers)

        self._btn_import_tej = QPushButton(tr("📥 MAJ TEJ"))
        self._btn_import_tej.setToolTip("Mettre à jour (ou importer) les tiers depuis un fichier bénéficiaires exporté de la plateforme TEJ (.csv / .xlsx)")
        self._btn_import_tej.clicked.connect(self._import_update_tiers_tej)

        self._btn_reindex = QPushButton(tr("🔢 Renuméroter IDs"))
        self._btn_reindex.setToolTip("Comble les creux d'ID tiers (1..N) et met à jour toutes les clés étrangères en toute sécurité")
        self._btn_reindex.clicked.connect(self._reindex_tiers_ids)

        self._btn_sel = QPushButton(tr("✅ Sélectionner"))
        self._btn_sel.clicked.connect(self._accept)

        self._btn_cancel = QPushButton(tr("Annuler") if self.mode != "manage" else tr("Fermer"))
        self._btn_cancel.clicked.connect(self.reject)

        btn_bar_tools = QHBoxLayout()
        btn_bar_tools.setSpacing(6)
        btn_bar_tools.addWidget(self._btn_factures)
        btn_bar_tools.addWidget(self._btn_suspensions)
        btn_bar_tools.addWidget(self._btn_doc_comm)
        btn_bar_tools.addWidget(self._btn_releve_pdf)
        btn_bar_tools.addWidget(self._btn_merge)
        btn_bar_tools.addWidget(self._btn_auto_merge)
        btn_bar_tools.addWidget(self._btn_repair_cin)
        btn_bar_tools.addWidget(self._btn_sans_tiers)
        btn_bar_tools.addWidget(self._btn_export)
        btn_bar_tools.addWidget(self._btn_import_tej)
        if self.mode == "manage":
            btn_bar_tools.addWidget(self._btn_reindex)
        btn_bar_tools.addStretch()
        vl.addLayout(btn_bar_tools)

        btn_bar = QHBoxLayout()
        btn_bar.setSpacing(8)
        btn_bar.addWidget(self._btn_new)
        btn_bar.addWidget(self._btn_edit)
        btn_bar.addWidget(self._btn_delete)
        btn_bar.addStretch()
        if self.mode != "manage":
            btn_bar.addWidget(self._btn_sel)
        btn_bar.addWidget(self._btn_cancel)
        vl.addLayout(btn_bar)
        from theme_qt import clamp_dialog_to_screen
        clamp_dialog_to_screen(self)

    def _apply_theme(self):
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {COLORS['surface']};
                color: {COLORS['text_primary']};
            }}
        """)
        self._search_field.setStyleSheet(f"""
            QLineEdit {{
                background-color: {COLORS['surface']};
                color: {COLORS['text_primary']};
                border: 1px solid {COLORS['border']};
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 10pt;
            }}
            QLineEdit:focus {{
                border: 2px solid {COLORS['border_focus']};
            }}
        """)
        self._btn_search.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['primary']};
                color: {COLORS['text_on_primary']};
                border: none;
                border-radius: 6px;
                padding: 6px 14px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {COLORS['primary_dark']};
            }}
        """)
        self._table.setStyleSheet(f"""
            QTableWidget {{
                background-color: {COLORS['surface']};
                color: {COLORS['text_primary']};
                border: 1px solid {COLORS['border']};
                border-radius: 8px;
                gridline-color: {COLORS['divider']};
                alternate-background-color: {COLORS['surface_hover']};
                selection-background-color: {COLORS['primary_50']};
                selection-color: {COLORS['primary']};
                outline: none;
            }}
            QHeaderView::section {{
                background-color: {COLORS['surface']};
                color: {COLORS['text_secondary']};
                padding: 8px;
                border: none;
                border-bottom: 2px solid {COLORS['border']};
                font-weight: 700;
            }}
            QTableCornerButton::section {{
                background-color: {COLORS['surface']};
                border: none;
                border-bottom: 2px solid {COLORS['border']};
            }}
        """)
        self._btn_new.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['primary']};
                color: {COLORS['text_on_primary']};
                border: none;
                border-radius: 6px;
                padding: 6px 16px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {COLORS['primary_dark']};
            }}
        """)
        self._btn_edit.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['warning']};
                color: #ffffff;
                border: none;
                border-radius: 6px;
                padding: 6px 16px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {COLORS.get('warning_hover', COLORS['warning'])};
            }}
            QPushButton:disabled {{
                background-color: {COLORS['border']};
                color: {COLORS['text_hint']};
            }}
        """)
        if getattr(self, '_btn_delete', None) is not None:
            self._btn_delete.setStyleSheet(f"""
                QPushButton {{
                    background-color: {COLORS.get('error', '#ef4444')};
                    color: #ffffff;
                    border: none;
                    border-radius: 6px;
                    padding: 6px 16px;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    background-color: {COLORS.get('error_hover', '#dc2626')};
                }}
                QPushButton:disabled {{
                    background-color: {COLORS['border']};
                    color: {COLORS['text_hint']};
                }}
            """)
        if getattr(self, '_btn_sel', None) is not None:
            self._btn_sel.setStyleSheet(f"""
                QPushButton {{
                    background-color: {COLORS['success']};
                    color: {COLORS['text_on_primary']};
                    border: none;
                    border-radius: 6px;
                    padding: 6px 16px;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    background-color: {COLORS.get('success_hover', COLORS['success'])};
                }}
            """)
        self._btn_cancel.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['error']};
                color: {COLORS['text_on_primary']};
                border: none;
                border-radius: 6px;
                padding: 6px 16px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {COLORS.get('error_hover', COLORS['error'])};
            }}
        """)

        # Style contrasté (mode clair + sombre) pour la barre d'outils secondaire
        tool_btn_qss = f"""
            QPushButton {{
                background-color: {COLORS['surface_hover']};
                color: {COLORS['text_primary']};
                border: 1px solid {COLORS['border']};
                border-radius: 6px;
                padding: 5px 12px;
                font-weight: 600;
                font-size: 9pt;
            }}
            QPushButton:hover {{
                background-color: {COLORS['primary_50']};
                border-color: {COLORS['primary']};
                color: {COLORS['primary']};
            }}
            QPushButton:disabled {{
                background-color: {COLORS['bg']};
                color: {COLORS['text_hint']};
                border-color: {COLORS['border']};
            }}
        """
        for tb in (
            "_btn_factures", "_btn_suspensions", "_btn_doc_comm", "_btn_releve_pdf", "_btn_merge", "_btn_auto_merge", "_btn_repair_cin",
            "_btn_sans_tiers", "_btn_export", "_btn_import_tej", "_btn_reindex",
        ):
            btn_w = getattr(self, tb, None)
            if btn_w is not None:
                btn_w.setStyleSheet(tool_btn_qss)

    def refresh_theme(self):
        self._apply_theme()
        self._table.viewport().update()
        self.update()

    @Slot()
    def _search(self):
        query = self._search_field.text().strip().lower()
        selected_soc_id = self._dossier_combo.currentData() if hasattr(self, '_dossier_combo') else self.societe_id
        inclure_globaux = self._chk_inclure_globaux.isChecked() if hasattr(self, '_chk_inclure_globaux') else True
        try:
            from models import Tiers, Societe, TypeTiers
            from sqlalchemy import and_, or_
            from sqlalchemy.orm import selectinload
            from compat_bridge import get_current_user
            from permissions_manager import get_allowed_societe_ids, can_access_societe
            user = get_current_user()
            allowed_ids = get_allowed_societe_ids(user)
            if selected_soc_id is not None and not can_access_societe(user, selected_soc_id):
                self._populate([], selected_soc_id=selected_soc_id)
                return
            with self._db_session() as session:
                q = session.query(Tiers).options(
                    selectinload(Tiers.societes_associees),
                    selectinload(Tiers.societe)
                )
                if self.type_tiers:
                    from models import tiers_role_filter
                    q = q.filter(tiers_role_filter(self.type_tiers))
                if selected_soc_id is not None:
                    if self.type_tiers == TypeTiers.SALARIE:
                        # Un tiers salarié n'apparaît comme salarié que dans sa société employeur unique
                        q = q.filter(or_(
                            Tiers.salarie_societe_id == selected_soc_id,
                            and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == selected_soc_id),
                        ))
                    elif inclure_globaux:
                        q = q.filter(or_(
                            Tiers.societe_id == None,
                            Tiers.societe_id == selected_soc_id,
                            Tiers.societes_associees.any(Societe.id == selected_soc_id)
                        ))
                    else:
                        q = q.filter(or_(
                            Tiers.societe_id == selected_soc_id,
                            Tiers.societes_associees.any(Societe.id == selected_soc_id)
                        ))
                elif allowed_ids is not None:
                    if not allowed_ids:
                        if self.type_tiers != TypeTiers.SALARIE and inclure_globaux:
                            q = q.filter(Tiers.societe_id == None)
                        else:
                            self._populate([], selected_soc_id=selected_soc_id)
                            return
                    elif self.type_tiers == TypeTiers.SALARIE:
                        q = q.filter(or_(
                            Tiers.salarie_societe_id.in_(allowed_ids),
                            and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id.in_(allowed_ids)),
                        ))
                    elif inclure_globaux:
                        q = q.filter(or_(
                            Tiers.societe_id == None,
                            Tiers.societe_id.in_(allowed_ids),
                            Tiers.societes_associees.any(Societe.id.in_(allowed_ids))
                        ))
                    else:
                        q = q.filter(or_(
                            Tiers.societe_id.in_(allowed_ids),
                            Tiers.societes_associees.any(Societe.id.in_(allowed_ids))
                        ))
                tiers_list = q.order_by(Tiers.nom).all()
                if query:
                    tiers_list = [
                        t for t in tiers_list
                        if query in (t.nom or "").lower()
                        or query in (t.cin or "").lower()
                        or query in (t.identifiant_fiscal or "").lower()
                    ]
                self._populate(tiers_list, selected_soc_id=selected_soc_id)
        except Exception as e:
            logger.error(f"TiersSearchDialogQt._search: {e}")

    def _populate(self, tiers_list, selected_soc_id=None):
        t = self._table
        was_sorting = t.isSortingEnabled()
        t.setSortingEnabled(False)
        t.setUpdatesEnabled(False)
        try:
            t.setRowCount(0)
            for tiers in tiers_list:
                r = t.rowCount()
                t.insertRow(r)
                from models import tiers_roles_label
                type_str = tiers_roles_label(tiers, societe_id=selected_soc_id)
                if getattr(tiers, 'rs_applicable', False) and getattr(tiers, 'rs_defaut_taux', None) is not None:
                    code_str = f" (C{tiers.rs_defaut_code})" if getattr(tiers, 'rs_defaut_code', None) else ""
                    rs_raw = float(tiers.rs_defaut_taux)
                    rs_dec = (rs_raw / 100.0) if rs_raw >= 0.5 else rs_raw
                    rs_str = f"{rs_dec * 100:.1f}%{code_str}"
                    rs_sort = rs_dec
                elif getattr(tiers, 'rs_applicable', False):
                    rs_str = "Oui"
                    rs_sort = 0.0
                else:
                    rs_str = "—"
                    rs_sort = -1.0

                # Libellé du ou des dossiers
                assoc = getattr(tiers, 'societes_associees', [])
                soc_main = getattr(tiers, 'societe', None)
                dossier_names: list[str] = []
                if soc_main and soc_main.raison_sociale:
                    dossier_names.append(soc_main.raison_sociale)
                for sa in assoc:
                    if sa.raison_sociale and sa.raison_sociale not in dossier_names:
                        dossier_names.append(sa.raison_sociale)

                if not dossier_names and tiers.societe_id is None:
                    dossier_str = "🌐 Global"
                elif len(dossier_names) == 1:
                    dossier_str = dossier_names[0]
                elif len(dossier_names) > 1:
                    dossier_str = f"{len(dossier_names)} dossiers"
                else:
                    dossier_str = "—"

                ct_val = tiers.get_compte_tiers(self.societe_id) if hasattr(tiers, "get_compte_tiers") else (getattr(tiers, 'compte_tiers', '') or "")
                vals = [str(tiers.id), tiers.nom or "",
                        type_str,
                        dossier_str,
                        ct_val,
                        tiers.cin or "", tiers.identifiant_fiscal or "",
                        tiers.telephone or "",
                        rs_str]
                sort_keys = [
                    int(tiers.id or 0),
                    (tiers.nom or "").lower(),
                    type_str.lower(),
                    dossier_str.lower(),
                    ct_val.lower(),
                    (tiers.cin or "").lower(),
                    (tiers.identifiant_fiscal or "").lower(),
                    (tiers.telephone or "").lower(),
                    rs_sort,
                ]
                for c, (v, sk, (_, _, align)) in enumerate(zip(vals, sort_keys, TIERS_COLS)):
                    item = _TiersSortItem(str(v), sk)
                    item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    if c == 0:
                        item.setData(Qt.ItemDataRole.UserRole, tiers.id)
                    t.setItem(r, c, item)
        finally:
            t.setSortingEnabled(was_sorting)
            t.setUpdatesEnabled(True)

    @Slot(int)
    def _on_type_filter_changed(self, idx: int):
        from models import TypeTiers
        type_mapping = {
            0: None,
            1: TypeTiers.FOURNISSEUR,
            2: TypeTiers.CLIENT,
            3: TypeTiers.SALARIE,
            4: TypeTiers.AUTRE,
        }
        self.type_tiers = type_mapping.get(idx, None)
        self._search()

    @Slot()
    def _auto_merge_duplicates(self):
        try:
            from models import TypeTiers

            selected_soc_id = (
                self._dossier_combo.currentData()
                if hasattr(self, "_dossier_combo")
                else self.societe_id
            )

            # 1. Détection spécialisée Salariés (CIN, CNSS normalisé, nom tronqué PolyPaye, inter-sociétés)
            sal_clusters: list[dict[str, Any]] = []
            with self._db_session() as s_det:
                sal_clusters = detecter_doublons_salaries_clusters(s_det, societe_id=selected_soc_id)
                # Si un dossier précis est sélectionné et qu'aucun doublon interne n'est trouvé,
                # vérifier aussi les doublons inter-sociétés (salariés mutés)
                if not sal_clusters and selected_soc_id is not None and self.type_tiers == TypeTiers.SALARIE:
                    all_sal_clusters = detecter_doublons_salaries_clusters(s_det, societe_id=None)
                    sal_clusters = [
                        c for c in all_sal_clusters
                        if any(
                            (getattr(x, "salarie_societe_id", None) == selected_soc_id or x.societe_id == selected_soc_id)
                            for x in ([c["keep"]] + c["duplicates"])
                        )
                    ]
                # Extraire des snapshots légers avant fermeture de session
                sal_clusters_data = []
                for c in sal_clusters:
                    def _info_t(t_o):
                        soc_o = getattr(t_o, "societe", None)
                        return {
                            "id": int(t_o.id),
                            "nom": t_o.nom or "",
                            "cin": t_o.cin or "",
                            "cnss": getattr(t_o, "matricule_cnss", None) or "",
                            "soc": soc_o.raison_sociale if soc_o else "Global",
                        }
                    sal_clusters_data.append({
                        "keep": _info_t(c["keep"]),
                        "duplicates": [_info_t(d) for d in c["duplicates"]],
                        "reason": c.get("reason", ""),
                    })

            # 2. Combiner avec la détection standard pour les autres tiers (si filtre != Salariés seuls)
            clusters_data: list[dict[str, Any]] = list(sal_clusters_data)
            seen_ids: set[int] = {
                x["id"]
                for c in clusters_data
                for x in ([c["keep"]] + c["duplicates"])
            }
            if self.type_tiers != TypeTiers.SALARIE:
                std_clusters = self.db_manager.find_duplicate_tiers_clusters(societe_id=selected_soc_id) or []
                for sc in std_clusters:
                    k_o = sc["keep"]
                    dups_o = [d for d in sc["duplicates"] if int(d.id) not in seen_ids]
                    if int(k_o.id) in seen_ids or not dups_o:
                        continue
                    clusters_data.append({
                        "keep": {"id": int(k_o.id), "nom": k_o.nom or "", "cin": k_o.cin or "", "cnss": "", "soc": ""},
                        "duplicates": [{"id": int(d.id), "nom": d.nom or "", "cin": d.cin or "", "cnss": "", "soc": ""} for d in dups_o],
                        "reason": "Doublon tiers",
                    })
                    seen_ids.add(int(k_o.id))
                    for d in dups_o:
                        seen_ids.add(int(d.id))

            if not clusters_data:
                styled_info(self, "Doublons de tiers", "Aucun doublon détecté.")
                return

            msg_lines = [f"⚠️ {len(clusters_data)} groupe(s) de doublons détecté(s) :\n"]
            for c in clusters_data[:8]:
                k = c["keep"]
                k_meta = " · ".join(x for x in (k["soc"], k["cin"], k["cnss"]) if x)
                dups_txt = ", ".join(
                    f"{d['nom']} (ID {d['id']}" + (f" · {d['soc']}" if d["soc"] else "") + ")"
                    for d in c["duplicates"]
                )
                reason_txt = f" [{c['reason']}]" if c.get("reason") else ""
                msg_lines.append(
                    f"• Conserver : {k['nom']} (ID {k['id']}" + (f" · {k_meta}" if k_meta else "") + f"){reason_txt}\n"
                    f"  Supprimer : {dups_txt}"
                )
            if len(clusters_data) > 8:
                msg_lines.append(f"... et {len(clusters_data) - 8} autre(s) groupe(s).")
            msg_lines.append(
                "\nToutes les fiches de paie, factures et retenues seront transférées au tiers conservé."
            )
            msg_lines.append("Confirmer la fusion automatique ?")
            rep = QMessageBox.question(
                self, "Fusion automatique",
                "\n".join(msg_lines),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes
            )
            if rep != QMessageBox.StandardButton.Yes:
                return

            tot_deleted = tot_fa = tot_fv = tot_ret = tot_paies = tot_paies_dup = 0
            for c in clusters_data:
                k_id = int(c["keep"]["id"])
                for dup in c["duplicates"]:
                    d_id = int(dup["id"])
                    with self._db_session() as s_merge:
                        p_res = transferer_paies_avant_fusion_tiers(s_merge, k_id, d_id)
                        m_res = self.db_manager.merge_tiers(k_id, d_id, session=s_merge)
                        restaurer_champs_apres_fusion_tiers(s_merge, k_id, p_res.get("preserved", {}))
                    tot_deleted += 1
                    tot_fa += int(m_res.get("factures_achat", 0))
                    tot_fv += int(m_res.get("factures_vente", 0))
                    tot_ret += int(m_res.get("retenues", 0))
                    tot_paies += int(p_res.get("paies_transferees", 0))
                    tot_paies_dup += int(p_res.get("paies_doublons_supprimees", 0))
            styled_info(
                self, "Fusion terminée",
                f"✔ {len(clusters_data)} groupe(s) fusionné(s) avec succès !\n"
                f"Doublons supprimés : {tot_deleted}\n"
                f"Factures d'achat réassignées : {tot_fa}\n"
                f"Factures de vente réassignées : {tot_fv}\n"
                f"Retenues réassignées : {tot_ret}\n"
                f"Fiches de paie transférées : {tot_paies}\n"
                f"Doublons paie fusionnés : {tot_paies_dup}"
            )
            self._search()
        except Exception as e:
            logger.error(f"_auto_merge_duplicates: {e}")
            styled_critical(self, "Erreur", str(e))

    @Slot()
    def _repair_salaries_cin_cnss(self):
        """Restaure les N° CIN et N° CNSS manquants sur les salariés depuis les fiches de paie et retenues."""
        try:
            selected_soc_id = (
                self._dossier_combo.currentData()
                if hasattr(self, "_dossier_combo")
                else self.societe_id
            )
            with self._db_session() as session:
                res = reparer_cin_cnss_salaries(session, societe_id=selected_soc_id)
            self._search()
            extra = (
                f"\n\nℹ️ {res['encore_incomplets']} salarié(s) restent encore sans CIN ou sans N° CNSS "
                "(vous pouvez réimporter le fichier Excel « Liste des Salariés » PolyPaye pour les compléter automatiquement)."
                if res["encore_incomplets"] > 0
                else "\n\n✅ Tous les salariés disposent désormais de leur CIN et N° CNSS."
            )
            styled_info(
                self,
                "Réparation CIN / CNSS terminée",
                f"🔧 Résultat de la récupération :\n\n"
                f"• N° CIN récupérés sur Tiers     : {res['cin_repares']}\n"
                f"• N° CNSS récupérés sur Tiers    : {res['cnss_repares']}\n"
                f"• Fiches de paie complétées      : {res['paies_maj']}"
                f"{extra}",
            )
        except Exception as e:
            logger.error(f"_repair_salaries_cin_cnss: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible de réparer les CIN / CNSS :\n{e}")

    def _on_table_cell_double_clicked(self, row: int, col: int):
        if row < 0:
            return
        if self.mode == "manage":
            self._edit_selected_tiers()
        else:
            self._accept()

    @Slot()
    def _accept(self):
        row = self._table.currentRow()
        if row < 0:
            styled_warning(self, "Attention", "Sélectionnez un tiers.")
            return
        if self.mode == "manage":
            self._edit_selected_tiers()
            return
        it0 = self._table.item(row, 0)
        tiers_id = None
        if it0 is not None:
            tiers_id = it0.data(Qt.ItemDataRole.UserRole)
        try:
            from models import Tiers
            with self._db_session() as session:
                self.selected_tiers = session.query(Tiers).filter_by(
                    id=tiers_id).first()
            self.accept()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    @Slot()
    def _create_new(self):
        current_soc_id = self._dossier_combo.currentData() if hasattr(self, '_dossier_combo') else self.societe_id
        if current_soc_id is None:
            current_soc_id = self.societe_id
        dlg = TiersCreateDialogQt(self, self.db_manager, self.type_tiers,
                                  societe_id=current_soc_id)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.created_tiers:
            self.selected_tiers = dlg.created_tiers
            if self.mode != "manage":
                self.accept()
            else:
                self._search()

    @Slot()
    def _update_btn_state(self):
        selected_rows = self._table.selectionModel().selectedRows()
        n = len(selected_rows)
        if hasattr(self, '_btn_edit'):
            self._btn_edit.setEnabled(n == 1)
        if hasattr(self, '_btn_delete'):
            self._btn_delete.setEnabled(n == 1)
        if hasattr(self, '_btn_factures'):
            self._btn_factures.setEnabled(n == 1)
        if hasattr(self, '_btn_suspensions'):
            self._btn_suspensions.setEnabled(n == 1)
        if hasattr(self, '_btn_doc_comm'):
            self._btn_doc_comm.setEnabled(n == 1)
        if hasattr(self, '_btn_releve_pdf'):
            self._btn_releve_pdf.setEnabled(n == 1)
        if hasattr(self, '_btn_merge'):
            self._btn_merge.setEnabled(n == 2)
        if hasattr(self, '_btn_sel'):
            self._btn_sel.setEnabled(n == 1)

    @Slot()
    def _show_selected_tiers_factures(self):
        """Ouvre le dialogue de factures pour le tiers sélectionné avec navigation par flèches (Remarque 10)."""
        row = self._table.currentRow()
        if row < 0:
            return
        it0 = self._table.item(row, 0)
        it1 = self._table.item(row, 1)
        tiers_id = it0.data(Qt.ItemDataRole.UserRole) if it0 is not None else None
        nom = it1.text() if it1 is not None else ""
        if tiers_id:
            all_ids = []
            for r in range(self._table.rowCount()):
                it = self._table.item(r, 0)
                if it is not None:
                    tid = it.data(Qt.ItemDataRole.UserRole)
                    if tid is not None:
                        all_ids.append(tid)
            from tiers_factures_widget_qt import TiersFacturesDialogQt
            dlg = TiersFacturesDialogQt(
                self, self.db_manager, tiers_id, nom,
                all_tiers_ids=all_ids, current_index=row
            )
            dlg.exec()

    def _resolve_active_societe_id_for_tiers(self) -> Optional[int]:
        soc_id = self._dossier_combo.currentData() if hasattr(self, "_dossier_combo") else self.societe_id
        if soc_id is not None:
            return int(soc_id)
        if self.societe_id is not None:
            return self.societe_id
        try:
            from models import Societe
            with self._db_session() as session:
                s0 = session.query(Societe).order_by(Societe.id.asc()).first()
                return int(s0.id) if s0 is not None else None
        except Exception:
            return None

    @Slot()
    def _open_selected_tiers_suspensions(self):
        row = self._table.currentRow()
        if row < 0:
            return
        it0 = self._table.item(row, 0)
        it1 = self._table.item(row, 1)
        tiers_id = it0.data(Qt.ItemDataRole.UserRole) if it0 is not None else None
        nom = it1.text() if it1 is not None else ""
        soc_id = self._resolve_active_societe_id_for_tiers()
        if not tiers_id or not soc_id:
            styled_warning(self, "Société requise", "Sélectionnez d'abord une société/dossier et un tiers.")
            return
        from commercial_dialog_qt import SuspensionsTiersDialogQt
        dlg = SuspensionsTiersDialogQt(self, self.db_manager, soc_id, int(tiers_id), tiers_nom=nom)
        dlg.exec()

    @Slot()
    def _create_doc_comm_for_selected_tiers(self):
        row = self._table.currentRow()
        if row < 0:
            return
        it0 = self._table.item(row, 0)
        tiers_id = it0.data(Qt.ItemDataRole.UserRole) if it0 is not None else None
        soc_id = self._resolve_active_societe_id_for_tiers()
        if not tiers_id or not soc_id:
            styled_warning(self, "Société requise", "Sélectionnez d'abord une société/dossier et un tiers.")
            return
        from commercial_dialog_qt import ouvrir_nouveau_document_commercial_pour_tiers
        ouvrir_nouveau_document_commercial_pour_tiers(self, self.db_manager, soc_id, int(tiers_id))

    @Slot()
    def _export_selected_tiers_releve_pdf(self):
        import os
        import tempfile
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        row = self._table.currentRow()
        if row < 0:
            return
        it0 = self._table.item(row, 0)
        tiers_id = it0.data(Qt.ItemDataRole.UserRole) if it0 is not None else None
        soc_id = self._resolve_active_societe_id_for_tiers()
        if not tiers_id or not soc_id:
            styled_warning(self, "Société requise", "Sélectionnez d'abord une société/dossier et un tiers.")
            return
        s = self.db_manager.get_session() if self.db_manager else None
        if not s:
            return
        try:
            from models import Societe
            from releve_compte_tiers import calculer_releve_compte_tiers, generer_releve_compte_tiers_pdf
            soc_obj = s.get(Societe, soc_id)
            soc_nom = str(soc_obj.raison_sociale or "") if soc_obj is not None else f"Société #{soc_id}"
            soc_mf = str(soc_obj.identifiant_fiscal or "") if soc_obj is not None else ""
            data = calculer_releve_compte_tiers(s, soc_id, int(tiers_id), inclure_bl_br=True)
            safe_name = "".join(c if c.isalnum() or c in ("_", "-") else "_" for c in data["tiers_nom"])[:30]
            out_p = os.path.join(tempfile.gettempdir(), f"releve_{safe_name}_{tiers_id}.pdf")
            generer_releve_compte_tiers_pdf(out_p, soc_nom, soc_mf, data)
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_p)))
        except Exception as e:
            styled_warning(self, "Relevé de compte impossible", str(e))
        finally:
            s.close()

    @Slot()
    def _export_tiers(self):
        """Exporte la liste des tiers actuellement affichée vers Excel (.xlsx) ou CSV (.csv)."""
        row_count = self._table.rowCount()
        if row_count == 0:
            styled_warning(self, "Export", "Aucun tiers à exporter dans la liste actuelle.")
            return

        from PySide6.QtWidgets import QFileDialog
        from datetime import datetime
        default_name = f"Liste_Tiers_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
        filepath, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Exporter la liste des tiers",
            default_name,
            "Fichier Excel (*.xlsx);;Fichier CSV (*.csv)"
        )
        if not filepath:
            return

        headers = [c[0] for c in TIERS_COLS]
        rows_data: list[list[str]] = []
        for r in range(row_count):
            if self._table.isRowHidden(r):
                continue
            row_vals = []
            for c in range(len(headers)):
                it = self._table.item(r, c)
                row_vals.append(it.text() if it else "")
            rows_data.append(row_vals)

        try:
            is_csv = filepath.lower().endswith(".csv") or "csv" in (selected_filter or "").lower()
            if is_csv:
                import csv
                if not filepath.lower().endswith(".csv"):
                    filepath += ".csv"
                with open(filepath, "w", encoding="utf-8-sig", newline="") as f:
                    writer = csv.writer(f, delimiter=";")
                    writer.writerow(headers)
                    writer.writerows(rows_data)
            else:
                import openpyxl
                from openpyxl.styles import Font, PatternFill, Alignment
                from openpyxl.utils import get_column_letter
                if not filepath.lower().endswith(".xlsx"):
                    filepath += ".xlsx"
                wb = openpyxl.Workbook()
                ws = wb.active
                assert ws is not None
                ws.title = "Liste des Tiers"
                # En-têtes stylisés
                header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
                header_font = Font(bold=True, color="FFFFFF", size=10)
                ws.append(headers)
                for col_idx in range(1, len(headers) + 1):
                    cell = ws.cell(row=1, column=col_idx)
                    cell.fill = header_fill
                    cell.font = header_font
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                for row_vals in rows_data:
                    ws.append(row_vals)
                ws.auto_filter.ref = ws.dimensions
                ws.freeze_panes = "A2"
                # Largeurs de colonnes automatiques
                for col_idx, col_cells in enumerate(ws.columns, start=1):
                    max_len = max((len(str(cell.value or "")) for cell in col_cells), default=10)
                    col_letter = get_column_letter(col_idx)
                    ws.column_dimensions[col_letter].width = min(max(max_len + 3, 10), 45)
                wb.save(filepath)

            styled_info(
                self,
                "Export réussi",
                f"✅ {len(rows_data)} tiers exporté(s) avec succès :\n\n{filepath}"
            )
        except Exception as e:
            logger.error(f"TiersSearchDialogQt._export_tiers: {e}", exc_info=True)
            styled_critical(self, "Erreur d'export", f"Impossible d'exporter la liste des tiers :\n{e}")

    @Slot()
    def _import_update_tiers_tej(self):
        """Met à jour (et optionnellement crée) les tiers depuis un fichier bénéficiaires TEJ (.csv / .xlsx)."""
        from PySide6.QtWidgets import QFileDialog
        from msgbox_qt import _get_colors, _btn_style

        filepath, _ = QFileDialog.getOpenFileName(
            self,
            "Sélectionner le fichier bénéficiaires TEJ",
            "",
            "Fichiers TEJ (*.csv *.xlsx);;Fichiers CSV (*.csv);;Fichiers Excel (*.xlsx);;Tous les fichiers (*.*)"
        )
        if not filepath:
            return

        # Dialogue d'options de mise à jour
        colors = _get_colors()
        opt_dlg = QDialog(self)
        opt_dlg.setWindowTitle("Options — Mise à jour Tiers depuis TEJ")
        opt_dlg.setMinimumWidth(460)
        opt_dlg.setStyleSheet(f"""
            QDialog {{ background-color: {colors.get('surface', '#FFFFFF')}; }}
            QLabel, QCheckBox {{ color: {colors.get('text_primary', '#0F172A')}; font-size: 9.5pt; }}
        """)
        ol = QVBoxLayout(opt_dlg)
        ol.setContentsMargins(16, 14, 16, 14)
        ol.setSpacing(10)

        import os
        ol.addWidget(QLabel(f"<b>Fichier sélectionné :</b> {os.path.basename(filepath)}"))

        chk_overwrite = QCheckBox("Écraser aussi les champs déjà remplis (téléphone, email, adresse, date de naissance)")
        chk_overwrite.setChecked(False)
        chk_overwrite.setToolTip(
            "Si décoché : seuls les champs vides sont complétés.\n"
            "Un matricule fiscal complet (ex: 1234567A/M/000) n'est jamais raccourci."
        )
        ol.addWidget(chk_overwrite)

        chk_create = QCheckBox("Créer aussi les nouveaux tiers absents de la base")
        chk_create.setChecked(False)
        chk_create.setToolTip("Si décoché : seuls les tiers déjà présents en base sont mis à jour.")
        ol.addWidget(chk_create)

        chk_update_name = QCheckBox("Mettre à jour la raison sociale / nom depuis TEJ (si écrasement actif)")
        chk_update_name.setChecked(False)
        chk_update_name.setEnabled(False)
        chk_overwrite.toggled.connect(chk_update_name.setEnabled)
        ol.addWidget(chk_update_name)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_run = QPushButton("📥 Lancer la mise à jour")
        btn_run.setStyleSheet(_btn_style(colors.get("primary", "#3B82F6"), "#FFFFFF"))
        btn_run.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_run.clicked.connect(opt_dlg.accept)
        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.clicked.connect(opt_dlg.reject)
        btn_row.addWidget(btn_run)
        btn_row.addWidget(btn_cancel)
        ol.addLayout(btn_row)

        if opt_dlg.exec() != QDialog.DialogCode.Accepted:
            return

        selected_soc_id = self._dossier_combo.currentData() if hasattr(self, '_dossier_combo') else self.societe_id
        try:
            res = sync_tiers_from_tej_csv_file(
                self.db_manager,
                filepath,
                societe_id=selected_soc_id,
                create_missing=chk_create.isChecked(),
                overwrite_existing=chk_overwrite.isChecked(),
                update_name=chk_update_name.isChecked() and chk_overwrite.isChecked(),
            )
            self._search()
            details_preview = ""
            if res.get("details"):
                preview_lines = res["details"][:10]
                if len(res["details"]) > 10:
                    preview_lines.append(f"… et {len(res['details']) - 10} autre(s).")
                details_preview = "\n\nDétails :\n" + "\n".join(preview_lines)
            styled_info(
                self,
                "Mise à jour TEJ terminée",
                f"📊 Résultat de la synchronisation TEJ :\n\n"
                f"• Lignes analysées   : {res['total_rows']}\n"
                f"• Tiers mis à jour   : {res['updated']}\n"
                f"• Tiers créés        : {res['created']}\n"
                f"• Déjà à jour        : {res['unchanged']}\n"
                f"• Non trouvés/ignorés: {res['skipped']}"
                f"{details_preview}"
            )
        except Exception as e:
            logger.error(f"TiersSearchDialogQt._import_update_tiers_tej: {e}", exc_info=True)
            styled_critical(self, "Erreur import TEJ", f"Impossible de traiter le fichier TEJ :\n{e}")

    @Slot()
    def _reindex_tiers_ids(self):
        """Comble les creux dans les IDs de la table tiers (1..N) et réinitialise la séquence."""
        from msgbox_qt import styled_question
        if not styled_question(
            self,
            "Renuméroter les IDs Tiers",
            "Cette opération va renuméroter tous les tiers de 1 à N sans trous,\n"
            "mettre à jour automatiquement toutes les factures, retenues et contrats liés,\n"
            "et réinitialiser le compteur auto-incrémenté.\n\n"
            "Continuer ?",
            yes_text="Renuméroter",
            no_text="Annuler",
        ):
            return
        try:
            res = self.db_manager.reindex_tiers_ids()
            self._search()
            styled_info(
                self,
                "Renumérotation terminée",
                f"✅ {res['total_tiers']} tiers présents ({res['reindexed']} ID(s) renuméroté(s)).\n"
                f"Prochain ID disponible : {res['next_id']}."
            )
        except Exception as e:
            logger.error(f"TiersSearchDialogQt._reindex_tiers_ids: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible de renuméroter les IDs tiers :\n{e}")

    @Slot()
    def _open_factures_sans_tiers(self):
        """Ouvre le dialogue des factures sans tiers (Remarque 11)."""
        from factures_sans_tiers_dialog_qt import FacturesSansTiersDialogQt
        current_soc_id = self._dossier_combo.currentData() if hasattr(self, '_dossier_combo') else self.societe_id
        dlg = FacturesSansTiersDialogQt(self, self.db_manager, societe_id=current_soc_id)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._search()

    @Slot()
    def _edit_selected_tiers(self):
        row = self._table.currentRow()
        if row < 0:
            return
        it0 = self._table.item(row, 0)
        tiers_id = None
        if it0 is not None:
            tiers_id = it0.data(Qt.ItemDataRole.UserRole)
        current_soc_id = self._dossier_combo.currentData() if hasattr(self, '_dossier_combo') else self.societe_id
        if current_soc_id is None:
            current_soc_id = self.societe_id

        all_ids = []
        for r in range(self._table.rowCount()):
            it = self._table.item(r, 0)
            if it is not None:
                tid = it.data(Qt.ItemDataRole.UserRole)
                if tid is not None:
                    all_ids.append(tid)

        dlg = TiersCreateDialogQt(
            self, self.db_manager, self.type_tiers,
            tiers_id=tiers_id, societe_id=current_soc_id,
            all_tiers_ids=all_ids, current_index=row
        )
        if dlg.exec() == QDialog.DialogCode.Accepted or dlg.created_tiers is not None or getattr(dlg, 'deleted_tiers_id', None) is not None:
            self._search()

    @Slot()
    def _delete_selected_tiers(self):
        """Supprime le tiers sélectionné s'il n'a ni facture ni contrat de location."""
        row = self._table.currentRow()
        if row < 0:
            styled_warning(self, "Sélection", "Veuillez sélectionner un tiers à supprimer.")
            return

        it0 = self._table.item(row, 0)
        it1 = self._table.item(row, 1)
        tiers_id = it0.data(Qt.ItemDataRole.UserRole) if it0 is not None else None
        nom = it1.text() if it1 is not None else "ce tiers"

        if not tiers_id:
            return

        can_del, reason, counts = self.db_manager.check_tiers_deletable(tiers_id)
        if not can_del:
            styled_warning(
                self,
                "Suppression impossible",
                f"Le tiers « {nom} » ne peut pas être supprimé car des factures (clients ou fournisseurs) ou contrats y sont rattachés :\n\n{reason}"
            )
            return

        reply = QMessageBox.question(
            self,
            "Confirmation de suppression",
            f"Voulez-vous vraiment supprimer définitivement le tiers « {nom} » (ID: {tiers_id}) ?\n\nCette action est irréversible.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                self.db_manager.delete_tiers(tiers_id)
                styled_info(self, "Suppression réussie", f"Le tiers « {nom} » a été supprimé avec succès.")
                self._search()
            except Exception as e:
                styled_critical(self, "Erreur de suppression", f"Impossible de supprimer le tiers : {e}")

    @Slot()
    def _merge_selected(self):
        """Fusionne les deux tiers sélectionnés (l'un absorbe l'autre)."""
        selected_rows = self._table.selectionModel().selectedRows()
        if len(selected_rows) != 2:
            return
        row_a, row_b = selected_rows[0].row(), selected_rows[1].row()
        ita0 = self._table.item(row_a, 0)
        ita1 = self._table.item(row_a, 1)
        itb0 = self._table.item(row_b, 0)
        itb1 = self._table.item(row_b, 1)
        id_a = None
        nom_a = ""
        if ita0 is not None:
            id_a = ita0.data(Qt.ItemDataRole.UserRole)
        if ita1 is not None:
            nom_a = ita1.text()
        id_b = None
        nom_b = ""
        if itb0 is not None:
            id_b = itb0.data(Qt.ItemDataRole.UserRole)
        if itb1 is not None:
            nom_b = itb1.text()

        box = QMessageBox(self)
        box.setWindowTitle("🔀 Fusionner les tiers")
        box.setText(
            f"Quel tiers voulez-vous CONSERVER ?\n\n"
            f"L'autre sera supprimé et toutes ses factures seront"
            f" réassignées au tiers conservé."
        )
        btn_keep_a = box.addButton(f"✔ Garder : {nom_a}", QMessageBox.ButtonRole.AcceptRole)
        btn_keep_b = box.addButton(f"✔ Garder : {nom_b}", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Annuler", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked == btn_keep_a:
            keep_id, delete_id, keep_nom = id_a, id_b, nom_a
        elif clicked == btn_keep_b:
            keep_id, delete_id, keep_nom = id_b, id_a, nom_b
        else:
            return

        if QMessageBox.question(
            self, "Confirmer la fusion",
            f"ATTENTION : cette opération est irréversible.\n\n"
            f"Tiers conservé : {keep_nom}\n"
            f"Tiers supprimé : {nom_a if keep_id == id_b else nom_b}\n\n"
            "Confirmer la fusion ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        ) != QMessageBox.StandardButton.Yes:
            return
        if keep_id is None or delete_id is None:
            return
        keep_id_int = int(keep_id)
        delete_id_int = int(delete_id)
        try:
            with self._db_session() as s_merge:
                p_res = transferer_paies_avant_fusion_tiers(s_merge, keep_id_int, delete_id_int)
                result = self.db_manager.merge_tiers(keep_id_int, delete_id_int, session=s_merge)
                restaurer_champs_apres_fusion_tiers(s_merge, keep_id_int, p_res.get("preserved", {}))
            QMessageBox.information(
                self, "Fusion réussie",
                f"✔ Fusion effectuée avec succès !\n\n"
                f"Factures achat réassignées : {result.get('factures_achat', 0)}\n"
                f"Factures vente réassignées : {result.get('factures_vente', 0)}\n"
                f"Retenues réassignées      : {result.get('retenues', 0)}\n"
                f"Fiches de paie transférées : {p_res.get('paies_transferees', 0)}\n"
                f"Doublons paie fusionnés    : {p_res.get('paies_doublons_supprimees', 0)}"
            )
            self._search()
        except Exception as e:
            styled_critical(self, "Erreur de fusion", str(e))


class TiersCreateDialogQt(QDialog):
    """
    Fenêtre de création / modification d'un tiers.

    Usage :
        dlg = TiersCreateDialogQt(parent, db_manager, TypeTiers.CLIENT)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            tiers = dlg.created_tiers
    """

    def __init__(self, parent: Optional[QWidget], db_manager,
                 type_tiers=None, title: str = "Nouveau tiers",
                 tiers_id: Optional[Any] = None,
                 societe_id: Optional[Any] = None,
                 default_nom: str = "",
                 all_tiers_ids: Optional[Any] = None,
                 current_index: Optional[int] = None):
        super().__init__(parent)
        self.db_manager    = db_manager
        self.type_tiers    = type_tiers
        self.tiers_id      = tiers_id
        self.societe_id    = societe_id
        self.default_nom   = default_nom
        self.created_tiers = None
        self.deleted_tiers_id: Optional[int] = None
        self.is_editing    = tiers_id is not None
        self._snapshot: dict = {}

        self._init_navigation(all_tiers_ids, current_index)

        if self.is_editing:
            self.setWindowTitle("Modifier le tiers")
        else:
            self.setWindowTitle(title)

        self.setModal(True)
        self.setMinimumWidth(760)
        self.setMinimumHeight(460)
        self._build()
        self._apply_theme()
        from ui_studio_manager import apply_window_customization
        apply_window_customization(self, "TiersCreateDialogQt")

        if self.is_editing:
            self._load_tiers_data()
        else:
            if self.default_nom:
                self._fields["nom"].setText(self.default_nom)
            if self.societe_id is not None:
                self._rb_dispo_dossiers.setChecked(True)
                for i in range(self._dossiers_list_widget.count()):
                    it = self._dossiers_list_widget.item(i)
                    if it is not None and it.data(Qt.ItemDataRole.UserRole) == self.societe_id:
                        it.setCheckState(Qt.CheckState.Checked)
            else:
                self._rb_dispo_global.setChecked(True)
            self._on_dispo_mode_changed()
            self._on_type_tiers_changed()

        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self._fit_to_content)
        QTimer.singleShot(40, self._fit_to_content)

    def _init_navigation(self, all_tiers_ids: Optional[List[int]] = None, current_index: Optional[int] = None):
        """Initialise la liste ordonnée des IDs pour la navigation par flèches entre tiers/fournisseurs."""
        self._nav_ids: List[int] = []
        self._nav_index: int = -1

        if all_tiers_ids is not None and len(all_tiers_ids) > 0:
            self._nav_ids = [x for x in all_tiers_ids if x is not None]
        elif self.is_editing:
            try:
                from models import Tiers
                with self._db_session() as session:
                    q = session.query(Tiers.id)
                    if self.type_tiers:
                        tt = _resolve_type_tiers(self.type_tiers)
                        if tt is not None:
                            q = q.filter(Tiers.type_tiers == tt)
                    if self.societe_id is not None:
                        q = q.filter((Tiers.societe_id == self.societe_id) | (Tiers.societe_id.is_(None)))
                    self._nav_ids = [int(tid) for (tid,) in q.order_by(Tiers.nom).all()]
            except Exception as e:
                logger.debug(f"_init_navigation: {e}")

        if self.tiers_id is not None:
            if self.tiers_id in self._nav_ids:
                self._nav_index = self._nav_ids.index(self.tiers_id)
            elif current_index is not None and 0 <= current_index < len(self._nav_ids):
                self._nav_index = current_index
            else:
                self._nav_ids.insert(0, self.tiers_id)
                self._nav_index = 0

    @contextmanager
    def _db_session(self):
        session = self.db_manager.get_session()
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ─── Résolution robuste du type de tiers ────────────────────────────
    @staticmethod
    def _resolve_type_tiers(raw):
        """Voir la fonction module `_resolve_type_tiers`."""
        return _resolve_type_tiers(raw)
    # ────────────────────────────────────────────────────────────────────

    def _build(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(14, 14, 14, 14)

        # ── Barre de Navigation entre Fournisseurs / Tiers par flèches ──
        self._nav_bar_widget = QWidget()
        h_nav = QHBoxLayout(self._nav_bar_widget)
        h_nav.setContentsMargins(0, 0, 0, 2)
        h_nav.setSpacing(6)

        self._btn_nav_first = QPushButton("⏮ Premier")
        self._btn_nav_first.setToolTip("Aller au premier tiers (Ctrl+Home)")
        self._btn_nav_first.clicked.connect(lambda: self._navigate_tiers_index(0))

        self._btn_nav_prev = QPushButton("◀ Précédent")
        self._btn_nav_prev.setToolTip("Tiers précédent (Flèche Gauche, Alt+Gauche ou PageUp)")
        self._btn_nav_prev.clicked.connect(lambda: self._navigate_tiers(-1))

        self._lbl_nav_info = QLabel("—")
        self._lbl_nav_info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_nav_info.setStyleSheet(f"""
            QLabel {{
                background-color: {COLORS.get('surface_alt', '#f1f5f9')};
                border: 1px solid {COLORS['border']};
                border-radius: 6px;
                padding: 4px 14px;
                font-weight: 600;
                font-size: 10pt;
                color: {COLORS['text_primary']};
            }}
        """)

        self._btn_nav_next = QPushButton("Suivant ▶")
        self._btn_nav_next.setToolTip("Tiers suivant (Flèche Droite, Alt+Droite ou PageDown)")
        self._btn_nav_next.clicked.connect(lambda: self._navigate_tiers(1))

        self._btn_nav_last = QPushButton("Dernier ⏭")
        self._btn_nav_last.setToolTip("Aller au dernier tiers (Ctrl+End)")
        self._btn_nav_last.clicked.connect(lambda: self._navigate_tiers_index(len(self._nav_ids) - 1))

        for btn in (self._btn_nav_first, self._btn_nav_prev, self._btn_nav_next, self._btn_nav_last):
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {COLORS.get('surface_hover', '#e2e8f0')};
                    color: {COLORS['text_primary']};
                    border: 1px solid {COLORS['border']};
                    border-radius: 5px;
                    padding: 5px 12px;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    background-color: {COLORS.get('primary_light', '#dbeafe')};
                    border-color: {COLORS['primary']};
                }}
                QPushButton:disabled {{
                    color: {COLORS.get('text_disabled', '#94a3b8')};
                    background-color: {COLORS.get('surface', '#ffffff')};
                    border-color: {COLORS.get('border', '#e2e8f0')};
                }}
            """)

        h_nav.addWidget(self._btn_nav_first)
        h_nav.addWidget(self._btn_nav_prev)
        h_nav.addWidget(self._lbl_nav_info, stretch=1)
        h_nav.addWidget(self._btn_nav_next)
        h_nav.addWidget(self._btn_nav_last)

        vl.addWidget(self._nav_bar_widget)
        self._nav_bar_widget.setVisible(self.is_editing and len(self._nav_ids) > 1)

        self._tabs = QTabWidget()

        # ── Onglet 1 : Identité ──
        tab_identite = QWidget()
        fl_id = QFormLayout(tab_identite)
        fl_id.setSpacing(8)
        fl_id.setContentsMargins(14, 10, 14, 10)

        self._type_combo = QComboBox()
        try:
            from models import TypeTiers
            for tt in TypeTiers:
                self._type_combo.addItem(tt.value, userData=tt.name)  # 'FOURNISSEUR'
            if self.type_tiers:
                target_name = self.type_tiers.name if isinstance(self.type_tiers, TypeTiers) \
                              else str(self.type_tiers)
                idx = self._type_combo.findData(target_name)
                if idx >= 0:
                    self._type_combo.setCurrentIndex(idx)
        except Exception as e:
            logger.debug(f"TiersCreateDialogQt type combo: {e}")
        fl_id.addRow("Type principal :", self._type_combo)

        # ── Rôles cumulables (Multi-rôles : Fournisseur, Client, Salarié, Bailleur) ──
        v_roles = QVBoxLayout()
        v_roles.setSpacing(4)
        h_roles = QHBoxLayout()
        h_roles.setSpacing(10)
        self._chk_role_fourn = QCheckBox("🏭 Fournisseur")
        self._chk_role_client = QCheckBox("👤 Client")
        self._chk_role_sal = QCheckBox("💼 Salarié")
        self._chk_role_bailleur = QCheckBox("🏠 Bailleur")
        # Rétrocompatibilité : alias vers _chk_bailleur_identite
        self._chk_bailleur_identite = self._chk_role_bailleur
        for cb_r in (self._chk_role_fourn, self._chk_role_client, self._chk_role_sal, self._chk_role_bailleur):
            cb_r.setToolTip(
                "Cochez plusieurs rôles si ce tiers cumule plusieurs statuts "
                "(ex. Client + Fournisseur, Salarié + Client, Bailleur + Fournisseur) sans créer de doublon."
            )
            cb_r.toggled.connect(self._on_roles_changed)
            h_roles.addWidget(cb_r)
        self._chk_role_bailleur.toggled.connect(self._on_bailleur_identite_chk_changed)
        h_roles.addStretch()
        v_roles.addLayout(h_roles)

        self._lbl_bailleur_rs_badge = QLabel("")
        self._lbl_bailleur_rs_badge.setStyleSheet(f"""
            QLabel {{
                background-color: {COLORS.get('surface_alt', '#f1f5f9')};
                border: 1px solid {COLORS['border']};
                border-radius: 4px;
                padding: 2px 8px;
                font-weight: 600;
                font-size: 8.5pt;
                color: {COLORS['primary_light'] if COLORS['bg'] == '#020617' else '#0369a1'};
            }}
        """)
        self._lbl_bailleur_rs_badge.setVisible(False)
        v_roles.addWidget(self._lbl_bailleur_rs_badge)
        fl_id.addRow("Rôles cumulés :", v_roles)
        # Initialisation des cases depuis le type sélectionné par défaut
        self._sync_role_checkbox_from_combo(reset_others=True)

        # ── Forme juridique : PM vs PP (Remarque 14) ──
        h_type_pers = QHBoxLayout()
        self._rb_pm = QRadioButton("🏢 Personne Morale (PM)")
        self._rb_pp = QRadioButton("👤 Personne Physique (PP)")
        self._rb_pm.setChecked(True)
        self._bg_type_pers = QButtonGroup(self)
        self._bg_type_pers.addButton(self._rb_pm, 0)
        self._bg_type_pers.addButton(self._rb_pp, 1)
        self._bg_type_pers.idToggled.connect(self._on_type_personne_changed)
        h_type_pers.addWidget(self._rb_pm)
        h_type_pers.addWidget(self._rb_pp)
        h_type_pers.addStretch()
        fl_id.addRow("Forme juridique :", h_type_pers)

        self._fields: dict[str, QLineEdit] = {}
        self._fields["nom"] = QLineEdit()
        self._fields["nom"].setPlaceholderText("(obligatoire)")
        fl_id.addRow("Nom / Raison Sociale * :", self._fields["nom"])

        self._ct_map: dict[str, str] = {}
        self._ct_cur_sid: Optional[int] = int(self.societe_id) if self.societe_id is not None else None
        h_ct = QHBoxLayout()
        h_ct.setContentsMargins(0, 0, 0, 0)
        h_ct.setSpacing(6)
        self._cb_ct_dossier = QComboBox()
        self._cb_ct_dossier.setMinimumWidth(180)
        self._cb_ct_dossier.setToolTip("Choisissez le dossier (société) pour consulter ou saisir son N° de compte tiers spécifique.")
        self._populate_ct_dossiers_combo()
        self._cb_ct_dossier.currentIndexChanged.connect(self._on_ct_dossier_changed)
        self._fields["compte_tiers"] = QLineEdit()
        self._fields["compte_tiers"].setPlaceholderText("Ex: 40100001 ou 41100001")
        self._fields["compte_tiers"].setToolTip(
            "Numéro de compte comptable auxiliaire spécifique au dossier sélectionné à gauche."
        )
        self._fields["compte_tiers"].textChanged.connect(self._on_ct_text_changed)
        h_ct.addWidget(self._cb_ct_dossier)
        h_ct.addWidget(self._fields["compte_tiers"], stretch=1)
        fl_id.addRow("Compte tiers :", h_ct)

        self._sp_plafond_credit = QDoubleSpinBox()
        self._sp_plafond_credit.setRange(0.0, 999999999.0)
        self._sp_plafond_credit.setDecimals(3)
        self._sp_plafond_credit.setSuffix(" DT")
        self._sp_plafond_credit.setSpecialValueText("Illimité (0 DT)")
        self._sp_plafond_credit.setToolTip(
            "Plafond d'encours client bloquant (Sage 100) : bloque la validation des BC/BL si dépassé "
            "(sauf dérogation Double Visa Commercial + Direction Financière). 0 = illimité."
        )
        fl_id.addRow("Plafond encours client :", self._sp_plafond_credit)

        # ── Spécifique Personne Physique (CIN + Date de naissance sur la même ligne, Remarque 12) ──
        from PySide6.QtCore import QRegularExpression
        from PySide6.QtGui import QRegularExpressionValidator
        self._w_pp_container = QWidget()
        fl_pp = QFormLayout(self._w_pp_container)
        fl_pp.setContentsMargins(0, 0, 0, 0)
        fl_pp.setSpacing(8)

        h_cin_dn = QHBoxLayout()
        h_cin_dn.setSpacing(10)

        self._fields["cin"] = QLineEdit()
        self._fields["cin"].setPlaceholderText("00000000")
        self._fields["cin"].setMaxLength(8)
        self._fields["cin"].setFixedWidth(115)
        self._fields["cin"].setValidator(QRegularExpressionValidator(QRegularExpression(r"^\d{0,8}$"), self))
        self._fields["cin"].setToolTip("CIN sur 8 chiffres (complété automatiquement à gauche par des 0)")
        self._fields["cin"].textChanged.connect(self._on_cin_changed)
        self._fields["cin"].editingFinished.connect(self._pad_cin_zeros)
        h_cin_dn.addWidget(self._fields["cin"])

        self._chk_has_dn = QCheckBox("Date de naissance :")
        self._chk_has_dn.setToolTip("Obligatoire pour les personnes physiques avec CIN dans TEJ (Remarque 12)")
        self._date_naissance_edit = QDateEdit()
        self._date_naissance_edit.setDisplayFormat("dd/MM/yyyy")
        self._date_naissance_edit.setCalendarPopup(True)
        self._date_naissance_edit.setDate(QDate(1985, 1, 1))
        self._date_naissance_edit.setEnabled(False)
        self._chk_has_dn.toggled.connect(self._date_naissance_edit.setEnabled)
        h_cin_dn.addWidget(self._chk_has_dn)
        h_cin_dn.addWidget(self._date_naissance_edit)
        h_cin_dn.addStretch()

        fl_pp.addRow("CIN :", h_cin_dn)

        fl_id.addRow(self._w_pp_container)

        # ── Matricule Fiscal structuré & Validé (Remarques 13 & 14) ──
        self._w_mf_container = QWidget()
        vl_mf = QVBoxLayout(self._w_mf_container)
        vl_mf.setContentsMargins(0, 0, 0, 0)
        vl_mf.setSpacing(6)

        # Ligne numéro (7 chiffres) + clé (1 lettre)
        h_mf1 = QHBoxLayout()
        h_mf1.setSpacing(6)
        h_mf1.addWidget(QLabel("N° (7 ch.) :"))
        self._mf_num = QLineEdit()
        self._mf_num.setPlaceholderText("1234567")
        self._mf_num.setMaxLength(7)
        self._mf_num.setFixedWidth(90)
        self._mf_num.textChanged.connect(self._on_mf_parts_changed)
        h_mf1.addWidget(self._mf_num)

        h_mf1.addWidget(QLabel("Clé :"))
        self._mf_cle = QLineEdit()
        self._mf_cle.setPlaceholderText("A")
        self._mf_cle.setMaxLength(1)
        self._mf_cle.setFixedWidth(40)
        self._mf_cle.textChanged.connect(self._on_mf_parts_changed)
        h_mf1.addWidget(self._mf_cle)

        self._btn_calc_cle = QPushButton("🔑 Clé auto")
        self._btn_calc_cle.setToolTip("Calculer la clé selon l'algorithme officiel tunisien Modulo 23 (Remarque 13)")
        self._btn_calc_cle.setProperty("variant", "primary")
        self._btn_calc_cle.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS['primary']}; color: #ffffff; "
            f"border: none; border-radius: 6px; padding: 5px 10px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {COLORS['primary_dark']}; }}"
        )
        self._btn_calc_cle.setMinimumWidth(105)
        self._btn_calc_cle.clicked.connect(self._auto_calc_mf_cle)
        h_mf1.addWidget(self._btn_calc_cle)

        self._lbl_cle_status = QLabel("—")
        self._lbl_cle_status.setStyleSheet("font-weight: 600; font-size: 8.5pt;")
        h_mf1.addWidget(self._lbl_cle_status)
        h_mf1.addStretch()
        vl_mf.addLayout(h_mf1)

        # Ligne Code TVA + Catégorie + Établissement
        h_mf2 = QHBoxLayout()
        h_mf2.setSpacing(8)
        h_mf2.addWidget(QLabel("Code TVA :"))
        self._combo_code_tva = QComboBox()
        self._combo_code_tva.addItems(["A", "B", "D", "N", "P"])
        self._combo_code_tva.setToolTip("A: Assujetti obligatoire, B: Option, P: Partiel, D: Non assujetti, N: Non soumis")
        self._combo_code_tva.currentIndexChanged.connect(self._on_mf_parts_changed)
        h_mf2.addWidget(self._combo_code_tva)

        h_mf2.addWidget(QLabel("Catégorie :"))
        self._combo_code_cat = QComboBox()
        self._combo_code_cat.currentIndexChanged.connect(self._on_mf_parts_changed)
        h_mf2.addWidget(self._combo_code_cat)

        h_mf2.addWidget(QLabel("Étab :"))
        self._mf_etab = QLineEdit("000")
        self._mf_etab.setMaxLength(3)
        self._mf_etab.setFixedWidth(45)
        self._mf_etab.textChanged.connect(self._on_mf_parts_changed)
        h_mf2.addWidget(self._mf_etab)
        h_mf2.addStretch()
        vl_mf.addLayout(h_mf2)

        # Ligne champ complet
        h_mf3 = QHBoxLayout()
        self._fields["identifiant_fiscal"] = QLineEdit()
        self._fields["identifiant_fiscal"].setPlaceholderText("Format officiel complet : 1234567A/A/M/000")
        self._fields["identifiant_fiscal"].setFixedWidth(240)
        self._fields["identifiant_fiscal"].textChanged.connect(self._on_full_mf_text_changed)
        h_mf3.addWidget(QLabel("Matricule complet :"))
        h_mf3.addWidget(self._fields["identifiant_fiscal"])
        h_mf3.addStretch()
        vl_mf.addLayout(h_mf3)

        fl_id.addRow("Matricule Fiscal :", self._w_mf_container)
        self._lbl_mf_row = fl_id.labelForField(self._w_mf_container)
        self._lbl_cin_row = fl_pp.labelForField(h_cin_dn)

        # ── Section Coordonnées (fusionnée dans l'onglet Identité & Coordonnées) ──
        sep_coord = QFrame()
        sep_coord.setFrameShape(QFrame.Shape.HLine)
        sep_coord.setStyleSheet(f"color: {COLORS.get('border', '#CBD5E1')}; margin-top: 6px;")
        fl_id.addRow(sep_coord)

        lbl_sec_coord = QLabel("<b>📞 Coordonnées</b>")
        lbl_sec_coord.setStyleSheet(f"color: {COLORS['text_primary']}; font-size: 9.5pt;")
        fl_id.addRow(lbl_sec_coord)

        row_tel_em = QHBoxLayout()
        row_tel_em.setContentsMargins(0, 0, 0, 0)
        row_tel_em.setSpacing(10)
        tel_f = QLineEdit()
        tel_f.setFixedWidth(185)
        tel_f.setPlaceholderText("Ex : 71 123 456")
        self._fields["telephone"] = tel_f
        email_f = QLineEdit()
        email_f.setMinimumWidth(240)
        email_f.setMaximumWidth(320)
        email_f.setPlaceholderText("Ex : nom@domaine.tn")
        self._fields["email"] = email_f
        row_tel_em.addWidget(tel_f)
        row_tel_em.addSpacing(8)
        row_tel_em.addWidget(QLabel("Email :"))
        row_tel_em.addWidget(email_f)
        row_tel_em.addStretch()
        fl_id.addRow("Téléphone :", row_tel_em)

        for key, label in [
            ("adresse",   "Adresse"),
            ("notes",     "Notes"),
        ]:
            field = QLineEdit()
            field.setMinimumWidth(520)
            field.setMaximumWidth(640)
            self._fields[key] = field
            fl_id.addRow(label + " :", field)

        # ── Coordonnées bancaires (Banque & RIB pour impression paiements) ──
        row_bank = QHBoxLayout()
        row_bank.setSpacing(8)
        f_banque = QLineEdit()
        f_banque.setPlaceholderText("Ex : Amen Bank, BIAT, BNA…")
        f_banque.setMinimumWidth(210)
        self._fields["banque_beneficiaire"] = f_banque
        f_rib = QLineEdit()
        f_rib.setPlaceholderText("RIB (20 chiffres) / N° compte")
        f_rib.setMaxLength(64)
        f_rib.setMinimumWidth(230)
        self._fields["rib"] = f_rib
        row_bank.addWidget(f_banque, stretch=1)
        row_bank.addWidget(QLabel("RIB :"))
        row_bank.addWidget(f_rib, stretch=1)
        fl_id.addRow("🏦 Banque :", row_bank)

        self._type_combo.currentIndexChanged.connect(self._on_type_tiers_changed)
        self._on_type_personne_changed(0, True)
        self._on_type_tiers_changed()

        scroll_identite = QScrollArea()
        scroll_identite.setWidgetResizable(True)
        scroll_identite.setFrameShape(QFrame.Shape.NoFrame)
        scroll_identite.setWidget(tab_identite)
        self._tabs.addTab(scroll_identite, "👤 Identité && Coordonnées")

        # ── Onglet 3 : Fiscalité ──
        tab_fisc = QWidget()
        fl_fisc = QFormLayout(tab_fisc)
        fl_fisc.setSpacing(12)
        fl_fisc.setContentsMargins(14, 16, 14, 14)

        self._type_achat_defaut_combo = QComboBox()
        self._type_achat_defaut_combo.addItem("-- Par défaut (Autres achats locaux) --", None)
        self._type_achat_defaut_combo.addItem("Autres achats locaux", "autres_locaux")
        self._type_achat_defaut_combo.addItem("Frais généraux (Électricité, Eau, Télécom, Services…)", "frais_generaux")
        self._type_achat_defaut_combo.addItem("Autres achats importés", "autres_importes")
        self._type_achat_defaut_combo.addItem("Équipements locaux", "equipements_locaux")
        self._type_achat_defaut_combo.addItem("Équipements importés", "equipements_importes")
        self._type_achat_defaut_combo.addItem("Immobilisations", "immobilisations")
        self._type_achat_defaut_combo.setToolTip(
            "Type d'achat pré-sélectionné automatiquement lors de la saisie d'une facture d'achat "
            "pour ce fournisseur (ex : Frais généraux pour STEG, SONEDE, Télécom…)."
        )
        fl_fisc.addRow("Type d'achat par défaut :", self._type_achat_defaut_combo)

        self._tva_taux_combo = QComboBox()
        self._tva_taux_combo.addItem("-- Non défini --", None)
        self._tva_taux_combo.addItem("0%",   0.0)
        self._tva_taux_combo.addItem("7%",   7.0)
        self._tva_taux_combo.addItem("13%", 13.0)
        self._tva_taux_combo.addItem("19%", 19.0)
        # Connexion APRÈS la création de _tva_regime_lbl pour éviter le déclenchement prématuré
        fl_fisc.addRow("TVA par défaut :", self._tva_taux_combo)

        self._tva_regime_combo = QComboBox()
        self._tva_regime_combo.setVisible(False)
        fl_fisc.addRow("Régime TVA :", self._tva_regime_combo)
        self._tva_regime_lbl = fl_fisc.labelForField(self._tva_regime_combo)
        if self._tva_regime_lbl:
            self._tva_regime_lbl.setVisible(False)

        self._chk_rs_applicable = QCheckBox("Fournisseur assujetti à la retenue à la source (RS)")
        self._chk_rs_applicable.setToolTip(
            "Cochez si ce fournisseur est assujetti à la retenue à la source sur ses factures ou loyers."
        )
        self._chk_rs_applicable.toggled.connect(self._on_rs_applicable_changed)
        fl_fisc.addRow("Retenue à la source :", self._chk_rs_applicable)

        self._rs_taux_combo = QComboBox()
        self._rs_taux_combo.addItem("1.0% — Achats ≥ 1000 DT TTC (Sociétés IS 15% - Case 29)", {"taux": 0.01, "code": 29})
        self._rs_taux_combo.addItem("0.5% — Achats ≥ 1000 DT TTC (Sociétés IS 10% - Case 30)", {"taux": 0.005, "code": 30})
        self._rs_taux_combo.addItem("1.5% — Achats ≥ 1000 DT TTC (Autres personnes - Case 32)", {"taux": 0.015, "code": 32})
        self._rs_taux_combo.addItem("3.0% — Honoraires, commissions PM / PP réel (Case 9)", {"taux": 0.03, "code": 9})
        self._rs_taux_combo.addItem("10.0% — Honoraires PP non soumis au réel (Case 9)", {"taux": 0.10, "code": 9})
        self._rs_taux_combo.addItem("10.0% — Loyers payés aux Personnes Physiques (Code DGI 4 / TEJ RS1_000002)", {"taux": 0.10, "code": 4})
        self._rs_taux_combo.addItem("10.0% — Loyers payés aux Personnes Morales (Code DGI 5 / TEJ RS1_000002)", {"taux": 0.10, "code": 5})
        self._rs_taux_combo.addItem("5.0% — Loyers d'hôtels PM / PP réel (Code DGI 11 / TEJ RS1_000001)", {"taux": 0.05, "code": 11})
        self._rs_taux_combo.addItem("15.0% — Loyers non-résidents / cas spécifiques (Code DGI 10)", {"taux": 0.15, "code": 10})
        self._rs_taux_combo.addItem("20.0% — Jetons de présence / tantièmes (Case 12)", {"taux": 0.20, "code": 12})
        self._rs_taux_combo.addItem("5.0% — Redevances / Autres (Case 11)", {"taux": 0.05, "code": 11})
        self._rs_taux_combo.setVisible(False)
        fl_fisc.addRow("Taux / Nature RS :", self._rs_taux_combo)
        self._rs_taux_lbl = fl_fisc.labelForField(self._rs_taux_combo)
        if self._rs_taux_lbl:
            self._rs_taux_lbl.setVisible(False)

        # ── Rubrique spécifique Bailleur / Loyers ──
        self._chk_bailleur = QCheckBox("🏠 Bailleur / Propriétaire de locaux loués (Retenue sur Loyers)")
        self._chk_bailleur.setToolTip(
            "Cochez si ce tiers est un bailleur. Active et configure automatiquement la retenue sur loyers (Code DGI 4 PP ou Code 5 PM à 15%)."
        )
        self._chk_bailleur.toggled.connect(self._on_bailleur_chk_changed)
        fl_fisc.addRow("Rubrique Bailleur :", self._chk_bailleur)

        # Connexion du signal TVA ici (après création de _tva_regime_lbl et _rs_taux_lbl)
        self._tva_taux_combo.currentIndexChanged.connect(self._on_tva_taux_changed)

        scroll_fisc = QScrollArea()
        scroll_fisc.setWidgetResizable(True)
        scroll_fisc.setFrameShape(QFrame.Shape.NoFrame)
        scroll_fisc.setWidget(tab_fisc)
        self._scroll_fisc = scroll_fisc
        self._tabs.addTab(scroll_fisc, "⚙️ Fiscalité")

        # ── Onglet Paie & IRPP (visible uniquement pour TypeTiers.SALARIE) ──
        # Disposition 2 colonnes exploitant pleinement l'espace de la fenêtre
        tab_paie = QWidget()
        grid_paie = QGridLayout(tab_paie)
        grid_paie.setHorizontalSpacing(14)
        grid_paie.setVerticalSpacing(12)
        grid_paie.setContentsMargins(12, 12, 12, 12)
        grid_paie.setColumnStretch(0, 11)
        grid_paie.setColumnStretch(1, 10)

        # ── Colonne gauche (Haut) : Contrat, Employeur unique & CNSS ──
        grp_contrat = QGroupBox("🏢 Contrat, Employeur unique && CNSS")
        fl_contrat = QFormLayout(grp_contrat)
        fl_contrat.setSpacing(8)
        fl_contrat.setContentsMargins(12, 14, 12, 10)

        self._cb_sal_societe = QComboBox()
        self._cb_sal_societe.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._cb_sal_societe.setMinimumContentsLength(18)
        self._cb_sal_societe.setToolTip(
            "Société employeur unique où ce tiers est salarié actif.\n"
            "Dans toutes les autres sociétés, il n'intervient que comme Client, Fournisseur ou Bailleur."
        )
        row_emp_sal = QHBoxLayout()
        row_emp_sal.setSpacing(6)
        row_emp_sal.addWidget(self._cb_sal_societe, stretch=1)
        self._btn_transfert_soc = QPushButton("🔄 Mutation")
        self._btn_transfert_soc.setToolTip(
            "Transférer ce salarié vers une autre société en conservant tout son historique de paie "
            "dans l'ancienne société"
        )
        self._btn_transfert_soc.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS.get('info', '#0284C7')}; color: #ffffff; "
            f"border: none; border-radius: 6px; padding: 5px 10px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {COLORS['primary_dark']}; }}"
        )
        self._btn_transfert_soc.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_transfert_soc.clicked.connect(self._open_transfert_societe_dialog)
        row_emp_sal.addWidget(self._btn_transfert_soc)
        fl_contrat.addRow("Employeur * :", row_emp_sal)

        self._ed_mat_cnss = QLineEdit()
        self._ed_mat_cnss.setMaxLength(11)
        self._ed_mat_cnss.setPlaceholderText("Ex : 00000000-00")
        self._ed_mat_cnss.textEdited.connect(self._on_mat_cnss_edited)
        fl_contrat.addRow("N° CNSS :", self._ed_mat_cnss)

        self._ed_poste_sal = QLineEdit()
        self._ed_poste_sal.setPlaceholderText("Ex : Serveur, Caissier, Comptable...")
        fl_contrat.addRow("Poste :", self._ed_poste_sal)

        row_cat_ech = QHBoxLayout()
        row_cat_ech.setSpacing(6)
        self._ed_cat_sal = QLineEdit()
        self._ed_cat_sal.setPlaceholderText("Ex : Cat. 1, Cadre...")
        self._ed_ech_sal = QLineEdit()
        self._ed_ech_sal.setPlaceholderText("Ex : Éch. 1, Éch. 2...")
        self._ed_ech_sal.setMaximumWidth(120)
        row_cat_ech.addWidget(self._ed_cat_sal, stretch=1)
        row_cat_ech.addWidget(QLabel("Échelon :"))
        row_cat_ech.addWidget(self._ed_ech_sal)
        fl_contrat.addRow("Catégorie :", row_cat_ech)

        row_entree = QHBoxLayout()
        row_entree.setSpacing(6)
        self._chk_has_entree = QCheckBox("Date")
        self._date_entree_edit = QDateEdit()
        self._date_entree_edit.setDisplayFormat("dd/MM/yyyy")
        self._date_entree_edit.setCalendarPopup(True)
        self._date_entree_edit.setDate(QDate.currentDate())
        self._date_entree_edit.setEnabled(False)
        self._chk_has_entree.toggled.connect(self._date_entree_edit.setEnabled)
        row_entree.addWidget(self._chk_has_entree)
        row_entree.addWidget(self._date_entree_edit, stretch=1)
        fl_contrat.addRow("Entrée :", row_entree)

        self._chk_sal_actif = QCheckBox("Salarié actif")
        self._chk_sal_actif.setChecked(True)
        self._chk_sal_actif.setToolTip(
            "Un tiers ne peut être salarié actif que dans une seule société.\n"
            "Décochez si le salarié a quitté l'entreprise."
        )
        self._chk_sal_actif.toggled.connect(self._on_salarie_actif_changed)
        fl_contrat.addRow("Statut :", self._chk_sal_actif)

        self._date_sortie_edit = QDateEdit()
        self._date_sortie_edit.setDisplayFormat("dd/MM/yyyy")
        self._date_sortie_edit.setCalendarPopup(True)
        self._date_sortie_edit.setDate(QDate.currentDate())
        self._date_sortie_edit.setVisible(False)
        fl_contrat.addRow("Date de sortie :", self._date_sortie_edit)
        self._lbl_date_sortie = fl_contrat.labelForField(self._date_sortie_edit)
        if self._lbl_date_sortie is not None:
            self._lbl_date_sortie.setVisible(False)

        lbl_emp_note = QLabel(
            "ℹ️ Un salarié actif ne peut appartenir qu'à une seule société comme salarié "
            "(autres sociétés : Client / Fournisseur / Bailleur uniquement)."
        )
        lbl_emp_note.setWordWrap(True)
        lbl_emp_note.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 8.5pt;")
        fl_contrat.addRow(lbl_emp_note)

        grid_paie.addWidget(grp_contrat, 0, 0)

        # ── Colonne gauche (Bas) : Rémunération (Salaire de base + Primes → Brut) ──
        grp_remun = QGroupBox("💰 Rémunération : Base + Primes → Salaire Brut")
        vl_remun = QVBoxLayout(grp_remun)
        vl_remun.setSpacing(8)
        vl_remun.setContentsMargins(12, 14, 12, 10)

        def _mk_money_spin(tip: str = "") -> QDoubleSpinBox:
            sp = QDoubleSpinBox()
            sp.setRange(0.0, 999_999.999)
            sp.setDecimals(3)
            sp.setSuffix(" D")
            sp.setMinimumWidth(96)
            sp.setMaximumWidth(135)
            if tip:
                sp.setToolTip(tip)
            sp.valueChanged.connect(self._update_brut_resume)
            return sp

        g_remun = QGridLayout()
        g_remun.setHorizontalSpacing(6)
        g_remun.setVerticalSpacing(6)

        self._cb_mode_remun = QComboBox()
        self._cb_mode_remun.addItem("📅 Mensuel (DT / mois)", "MENSUEL")
        self._cb_mode_remun.addItem("📆 Journalier (DT / jour)", "JOURNALIER")
        self._cb_mode_remun.addItem("⏱️ Horaire (DT / heure)", "HORAIRE")
        self._cb_mode_remun.setToolTip(
            "Mode de rémunération du salarié :\n"
            "• Mensuel : salaire de base mensuel proratisé aux jours payés\n"
            "• Journalier : taux journalier × jours payés\n"
            "• Horaire : taux horaire × heures travaillées"
        )
        self._cb_mode_remun.currentIndexChanged.connect(self._on_mode_remun_changed)

        self._sp_sal_base = _mk_money_spin("Salaire de base mensuel (avant primes, en Dinars).")
        self._sp_prime_transport = _mk_money_spin("Indemnité / Prime de transport mensuelle.")
        self._sp_prime_presence = _mk_money_spin("Prime de présence / assiduité mensuelle.")
        self._sp_prime_rendement = _mk_money_spin("Prime de rendement / productivité mensuelle.")
        self._sp_prime_anciennete = _mk_money_spin("Prime d'ancienneté mensuelle.")
        self._sp_autres_primes = _mk_money_spin("Autres primes imposables / cotisables mensuelles.")

        self._sal_primes_detail: Optional[list[dict]] = None
        btn_sal_primes = QPushButton("🎁 Primes && Indemnités…")
        btn_sal_primes.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_sal_primes.setStyleSheet(
            f"QPushButton{{background:{COLORS['primary']};color:white;border:none;"
            f"border-radius:6px;padding:5px 10px;font-weight:600;}}"
            f"QPushButton:hover{{background:{COLORS['primary_dark']};}}"
        )
        btn_sal_primes.setToolTip(
            "Ouvre le tableau des primes et indemnités du catalogue pour ce salarié "
            "(montants individuels, formules de calcul, régimes CNSS / IRPP)."
        )
        btn_sal_primes.clicked.connect(self._open_sal_primes_dialog)

        self._lbl_sal_base = QLabel("Base :")
        g_remun.addWidget(QLabel("Mode paie :"), 0, 0)
        g_remun.addWidget(self._cb_mode_remun, 0, 1)
        g_remun.addWidget(btn_sal_primes, 0, 2, 1, 2)

        g_remun.addWidget(self._lbl_sal_base, 1, 0)
        g_remun.addWidget(self._sp_sal_base, 1, 1)
        g_remun.addWidget(QLabel("Transport :"), 1, 2)
        g_remun.addWidget(self._sp_prime_transport, 1, 3)

        g_remun.addWidget(QLabel("Présence :"), 2, 0)
        g_remun.addWidget(self._sp_prime_presence, 2, 1)
        g_remun.addWidget(QLabel("Rendement :"), 2, 2)
        g_remun.addWidget(self._sp_prime_rendement, 2, 3)

        g_remun.addWidget(QLabel("Ancienneté :"), 3, 0)
        g_remun.addWidget(self._sp_prime_anciennete, 3, 1)
        g_remun.addWidget(QLabel("Autres :"), 3, 2)
        g_remun.addWidget(self._sp_autres_primes, 3, 3)

        g_remun.setColumnStretch(1, 1)
        g_remun.setColumnStretch(3, 1)
        vl_remun.addLayout(g_remun)

        self._lbl_brut_resume = QLabel("")
        self._lbl_brut_resume.setWordWrap(True)
        self._lbl_brut_resume.setStyleSheet(
            "background: #EFF6FF; border: 1px solid #BFDBFE; border-radius: 6px; "
            "color: #1E3A8A; font-weight: 700; font-size: 9pt; padding: 6px 8px;"
        )
        vl_remun.addWidget(self._lbl_brut_resume)
        self._update_brut_resume()

        grid_paie.addWidget(grp_remun, 1, 0)

        # ── Colonne droite (Pleine hauteur) : Situation familiale & Abattements IRPP ──
        grp_irpp = QGroupBox("📊 Situation familiale && Abattements IRPP")
        fl_irpp = QFormLayout(grp_irpp)
        fl_irpp.setSpacing(8)
        fl_irpp.setContentsMargins(10, 14, 10, 10)

        self._chk_chef_famille = QCheckBox("Chef de famille (300 D/an)")
        self._chk_chef_famille.setToolTip("Abattement chef de famille : 300 D / an.")
        self._chk_chef_famille.toggled.connect(self._update_irpp_ded_resume)
        fl_irpp.addRow(self._chk_chef_famille)

        self._sp_enf_charge = QSpinBox()
        self._sp_enf_charge.setRange(0, 10)
        self._sp_enf_charge.setMaximumWidth(95)
        self._sp_enf_charge.setToolTip("100 D / an par enfant à charge (jusqu'à 4 enfants selon barème IRPP).")
        self._sp_enf_charge.valueChanged.connect(self._update_irpp_ded_resume)
        fl_irpp.addRow("Enfants à charge :", self._sp_enf_charge)

        self._sp_enf_etud = QSpinBox()
        self._sp_enf_etud.setRange(0, 10)
        self._sp_enf_etud.setMaximumWidth(95)
        self._sp_enf_etud.setToolTip("1 000 D / an par enfant étudiant non boursier âgé de moins de 25 ans.")
        self._sp_enf_etud.valueChanged.connect(self._update_irpp_ded_resume)
        fl_irpp.addRow("Enfants étudiants :", self._sp_enf_etud)

        self._sp_enf_hand = QSpinBox()
        self._sp_enf_hand.setRange(0, 10)
        self._sp_enf_hand.setMaximumWidth(95)
        self._sp_enf_hand.setToolTip("2 000 D / an par enfant infirme / handicapé (quel que soit le rang).")
        self._sp_enf_hand.valueChanged.connect(self._update_irpp_ded_resume)
        fl_irpp.addRow("Enfants handicapés :", self._sp_enf_hand)

        self._sp_parents_charge = QSpinBox()
        self._sp_parents_charge.setRange(0, 2)
        self._sp_parents_charge.setMaximumWidth(95)
        self._sp_parents_charge.setToolTip("Parents à charge (5 % du revenu net, plafonné à 450 D / an par parent).")
        self._sp_parents_charge.valueChanged.connect(self._update_irpp_ded_resume)
        fl_irpp.addRow("Parents à charge :", self._sp_parents_charge)

        self._sp_autres_ded_irpp = QDoubleSpinBox()
        self._sp_autres_ded_irpp.setRange(0.0, 999_999.999)
        self._sp_autres_ded_irpp.setDecimals(3)
        self._sp_autres_ded_irpp.setSuffix(" D/an")
        self._sp_autres_ded_irpp.setMinimumWidth(115)
        self._sp_autres_ded_irpp.setMaximumWidth(155)
        self._sp_autres_ded_irpp.setToolTip(
            "Assurance-vie, intérêts crédit logement (1re habitation), réinvestissement CEA, etc."
        )
        self._sp_autres_ded_irpp.valueChanged.connect(self._update_irpp_ded_resume)
        fl_irpp.addRow("Autres déductions :", self._sp_autres_ded_irpp)

        self._lbl_irpp_ded_resume = QLabel("")
        self._lbl_irpp_ded_resume.setWordWrap(True)
        self._lbl_irpp_ded_resume.setStyleSheet(
            f"background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 6px; "
            f"color: {COLORS.get('primary', '#2563EB')}; font-weight: 600; font-size: 9pt; padding: 7px 9px;"
        )
        fl_irpp.addRow(self._lbl_irpp_ded_resume)
        self._update_irpp_ded_resume()

        grid_paie.addWidget(grp_irpp, 0, 1, 2, 1)
        grid_paie.setRowStretch(2, 1)

        scroll_paie = QScrollArea()
        scroll_paie.setWidgetResizable(True)
        scroll_paie.setFrameShape(QFrame.Shape.NoFrame)
        scroll_paie.setWidget(tab_paie)
        self._tab_paie_scroll = scroll_paie
        self._tabs.addTab(scroll_paie, "💼 Paie && IRPP")

        # ── Onglet 4 : Disponibilité par dossier ──
        tab_dispo = QWidget()
        vl_dispo = QVBoxLayout(tab_dispo)
        vl_dispo.setSpacing(10)
        vl_dispo.setContentsMargins(14, 16, 14, 14)

        self._rb_dispo_global = QRadioButton("🌐 Tous les dossiers (Global — visible par toutes les sociétés)")
        self._rb_dispo_global.setToolTip("Un tiers global apparaît dans toutes les sociétés.")
        vl_dispo.addWidget(self._rb_dispo_global)

        self._rb_dispo_dossiers = QRadioButton("📁 Limiter aux dossiers sélectionnés :")
        self._rb_dispo_dossiers.setToolTip("Ce tiers ne sera accessible que dans les dossiers cochés ci-dessous.")
        vl_dispo.addWidget(self._rb_dispo_dossiers)

        self._dossiers_list_widget = QListWidget()
        self._dossiers_list_widget.setMinimumHeight(170)
        self._dossiers_list_widget.itemDoubleClicked.connect(self._toggle_dossier_item)
        self._dossiers_list_widget.itemClicked.connect(self._on_dossier_item_clicked)
        vl_dispo.addWidget(self._dossiers_list_widget, stretch=1)

        bar_btns = QHBoxLayout()
        btn_sel_all = QPushButton("☑️ Tout cocher")
        btn_sel_all.setMinimumWidth(130)
        btn_sel_all.clicked.connect(self._select_all_dossiers)
        btn_desel_all = QPushButton("⬜ Tout décocher")
        btn_desel_all.setMinimumWidth(130)
        btn_desel_all.clicked.connect(self._deselect_all_dossiers)
        bar_btns.addWidget(btn_sel_all)
        bar_btns.addWidget(btn_desel_all)
        bar_btns.addStretch()
        vl_dispo.addLayout(bar_btns)

        self._populate_dossiers_list()
        self._rb_dispo_global.toggled.connect(self._on_dispo_mode_changed)

        # Rétrocompatibilité : alias vers radio global
        self._chk_global = self._rb_dispo_global

        scroll_dispo = QScrollArea()
        scroll_dispo.setWidgetResizable(True)
        scroll_dispo.setFrameShape(QFrame.Shape.NoFrame)
        scroll_dispo.setWidget(tab_dispo)
        self._tabs.addTab(scroll_dispo, "🏢 Disponibilité")

        # ── Onglet 5 : Factures associées (Remarque 10) ──
        tid_fact = self.tiers_id
        if self.is_editing and tid_fact is not None:
            from tiers_factures_widget_qt import TiersFacturesWidget
            self._tab_factures_widget = TiersFacturesWidget(
                self, self.db_manager, int(tid_fact), self.default_nom
            )
            self._tabs.addTab(self._tab_factures_widget, "📄 Factures && Relevé")

        self._tabs.currentChanged.connect(self._on_tab_changed)
        vl.addWidget(self._tabs)

        bar = QHBoxLayout()
        self._btn_delete = QPushButton("🗑️ Supprimer")
        self._btn_delete.setToolTip("Supprimer ce tiers s'il n'a ni facture ni contrat de location")
        self._btn_delete.clicked.connect(self._delete_current_tiers)
        self._btn_delete.setVisible(self.is_editing and bool(self.tiers_id))

        self._btn_suspensions_card = QPushButton("🛡️ Suspensions TVA/FODEC")
        self._btn_suspensions_card.setToolTip("Gérer les attestations de suspension TVA / FODEC, leur validité et leurs documents scannés")
        self._btn_suspensions_card.clicked.connect(self._open_tiers_suspensions_card)
        self._btn_suspensions_card.setVisible(self.is_editing and bool(self.tiers_id))

        self._btn_new_doc_card = QPushButton("🛒 Nouveau Document")
        self._btn_new_doc_card.setToolTip("Créer un document commercial (Devis, BC, BL/BR, Facture) directement pour ce tiers")
        self._btn_new_doc_card.clicked.connect(self._create_doc_comm_from_card)
        self._btn_new_doc_card.setVisible(self.is_editing and bool(self.tiers_id))

        self._btn_ok = QPushButton("💾 Enregistrer" if self.is_editing else "💾 Créer")
        self._btn_ok.clicked.connect(self._save)
        self._btn_cancel = QPushButton("Annuler")
        self._btn_cancel.clicked.connect(self.reject)
        bar.addWidget(self._btn_delete)
        bar.addWidget(self._btn_suspensions_card)
        bar.addWidget(self._btn_new_doc_card)
        bar.addStretch()
        bar.addWidget(self._btn_ok)
        bar.addWidget(self._btn_cancel)
        vl.addLayout(bar)

    def _resolve_card_societe_id(self) -> Optional[int]:
        if self.societe_id is not None:
            return self.societe_id
        try:
            from models import Societe
            with self._db_session() as session:
                s0 = session.query(Societe).order_by(Societe.id.asc()).first()
                return int(s0.id) if s0 is not None else None
        except Exception:
            return None

    @Slot()
    def _open_tiers_suspensions_card(self):
        if not self.tiers_id:
            return
        soc_id = self._resolve_card_societe_id()
        if not soc_id:
            styled_warning(self, "Société requise", "Aucune société active trouvée pour enregistrer une attestation.")
            return
        nom = self._fields["nom"].text().strip() if "nom" in getattr(self, "_fields", {}) else ""
        from commercial_dialog_qt import SuspensionsTiersDialogQt
        dlg = SuspensionsTiersDialogQt(self, self.db_manager, soc_id, int(self.tiers_id), tiers_nom=nom)
        dlg.exec()

    @Slot()
    def _create_doc_comm_from_card(self):
        if not self.tiers_id:
            return
        soc_id = self._resolve_card_societe_id()
        if not soc_id:
            styled_warning(self, "Société requise", "Aucune société active trouvée pour créer un document commercial.")
            return
        from commercial_dialog_qt import ouvrir_nouveau_document_commercial_pour_tiers
        ouvrir_nouveau_document_commercial_pour_tiers(self, self.db_manager, soc_id, int(self.tiers_id))

    def _on_tab_changed(self, _index: int = 0) -> None:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self._fit_to_content)

    def _fit_to_content(self) -> None:
        """Adapte automatiquement la taille de la fenêtre au contenu de l'onglet actif
        (compact en mode PP/Salarié, ajusté en mode PM/Matricule Fiscal, sans espace vide excessif)."""
        try:
            cur = self._tabs.currentWidget()
            if cur is None:
                return

            # Si l'onglet actif est la table des factures, réserver une taille confortable
            if cur is getattr(self, "_tab_factures_widget", None):
                content_w, content_h = 1080, 560
            elif isinstance(cur, QScrollArea):
                inner = cur.widget()
                if inner is not None:
                    lay = inner.layout()
                    if lay is not None:
                        lay.invalidate()
                        lay.activate()
                        sh = lay.sizeHint()
                    else:
                        sh = inner.sizeHint()
                else:
                    sh = cur.sizeHint()
                content_w = sh.width() + 28
                content_h = sh.height() + 14
            else:
                sh = cur.sizeHint()
                content_w = sh.width() + 24
                content_h = sh.height() + 14

            # Hauteur hors contenu d'onglet : barre de navigation + barre d'onglets + boutons + marges
            tab_bar_h = self._tabs.tabBar().sizeHint().height() if self._tabs.tabBar() else 36
            nav_h = 46 if getattr(self, "_nav_bar_visible", False) or (len(getattr(self, "_nav_ids", [])) > 1) else 0
            footer_h = 56
            margins_h = 36

            target_w = max(760, content_w + 28)
            target_h = max(460, content_h + tab_bar_h + nav_h + footer_h + margins_h)

            from PySide6.QtWidgets import QApplication
            scr = self.screen() or QApplication.primaryScreen()
            if scr is not None:
                ag = scr.availableGeometry()
                target_w = min(target_w, int(ag.width() * 0.90))
                target_h = min(target_h, int(ag.height() * 0.90))

            self.resize(target_w, target_h)
        except Exception as e:
            logger.debug(f"TiersCreateDialogQt._fit_to_content: {e}")

    def _on_type_personne_changed(self, button_id: int = 0, checked: bool = True):
        """Met à jour l'interface selon que le tiers est une PP ou une PM (Remarques 12 & 14)."""
        if not checked:
            return
        is_pp = self._rb_pp.isChecked()
        if hasattr(self, '_w_pp_container'):
            self._w_pp_container.setVisible(is_pp)

        if hasattr(self, '_combo_code_cat'):
            self._combo_code_cat.blockSignals(True)
            cur_cat = self._combo_code_cat.currentData() or ""
            self._combo_code_cat.clear()
            if is_pp:
                self._combo_code_cat.addItem("P — Profession Libérale", "P")
                self._combo_code_cat.addItem("C — Commerçant / Artisan", "C")
                self._combo_code_cat.addItem("N — Salarié / Non professionnel", "N")
            else:
                self._combo_code_cat.addItem("M — Personne Morale (Société)", "M")
                self._combo_code_cat.addItem("P — Professionnel", "P")

            idx = self._combo_code_cat.findData(cur_cat)
            if idx >= 0:
                self._combo_code_cat.setCurrentIndex(idx)
            self._combo_code_cat.blockSignals(False)

        is_bailleur = (hasattr(self, '_chk_bailleur') and self._chk_bailleur.isChecked()) or \
                      (hasattr(self, '_chk_bailleur_identite') and self._chk_bailleur_identite.isChecked())
        if is_bailleur:
            self._select_rs_loyer_for_type()
            self._update_bailleur_badge(True)

        self._on_mf_parts_changed()
        if self.isVisible():
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self._fit_to_content)

    def _sync_role_checkbox_from_combo(self, reset_others: bool = False):
        """Synchronise les cases multi-rôles lorsque le type principal change."""
        if not hasattr(self, "_chk_role_fourn"):
            return
        from models import TypeTiers
        tt = _resolve_type_tiers(self._type_combo.currentData()) if hasattr(self, "_type_combo") else None
        role_cbs = (self._chk_role_fourn, self._chk_role_client, self._chk_role_sal, self._chk_role_bailleur)
        for cb in role_cbs:
            cb.blockSignals(True)
        try:
            if reset_others:
                self._chk_role_fourn.setChecked(tt == TypeTiers.FOURNISSEUR)
                self._chk_role_client.setChecked(tt == TypeTiers.CLIENT)
                self._chk_role_sal.setChecked(tt == TypeTiers.SALARIE)
                self._chk_role_bailleur.setChecked(tt == TypeTiers.BAILLEUR)
            else:
                if tt == TypeTiers.FOURNISSEUR:
                    self._chk_role_fourn.setChecked(True)
                elif tt == TypeTiers.CLIENT:
                    self._chk_role_client.setChecked(True)
                elif tt == TypeTiers.SALARIE:
                    self._chk_role_sal.setChecked(True)
                elif tt == TypeTiers.BAILLEUR:
                    self._chk_role_bailleur.setChecked(True)
        finally:
            for cb in role_cbs:
                cb.blockSignals(False)
        if tt == TypeTiers.BAILLEUR and hasattr(self, "_chk_bailleur"):
            self._on_bailleur_identite_chk_changed(True)

    def _on_roles_changed(self, *_args):
        """Gère le cochage/décochage d'un rôle cumulé et met à jour les onglets/règles."""
        from models import TypeTiers
        if hasattr(self, "_type_combo") and hasattr(self, "_chk_role_fourn"):
            cur_tt = _resolve_type_tiers(self._type_combo.currentData())
            # Si le rôle correspondant au type principal est décoché, basculer sur un autre rôle coché
            role_active = (
                (cur_tt == TypeTiers.FOURNISSEUR and self._chk_role_fourn.isChecked())
                or (cur_tt == TypeTiers.CLIENT and self._chk_role_client.isChecked())
                or (cur_tt == TypeTiers.SALARIE and self._chk_role_sal.isChecked())
                or (cur_tt == TypeTiers.BAILLEUR and self._chk_role_bailleur.isChecked())
                or (cur_tt == TypeTiers.AUTRE)
            )
            if not role_active:
                new_tt = None
                if self._chk_role_fourn.isChecked():
                    new_tt = TypeTiers.FOURNISSEUR
                elif self._chk_role_client.isChecked():
                    new_tt = TypeTiers.CLIENT
                elif self._chk_role_bailleur.isChecked():
                    new_tt = TypeTiers.BAILLEUR
                elif self._chk_role_sal.isChecked():
                    new_tt = TypeTiers.SALARIE
                else:
                    new_tt = TypeTiers.AUTRE
                idx = self._type_combo.findData(new_tt.name)
                if idx >= 0:
                    self._type_combo.blockSignals(True)
                    self._type_combo.setCurrentIndex(idx)
                    self._type_combo.blockSignals(False)
        self._apply_roles_ui_rules()

    def _is_salarie_selected(self) -> bool:
        """Retourne True si le tiers possède le rôle Salarié (principal ou cumulé)."""
        from models import TypeTiers
        if hasattr(self, "_chk_role_sal") and self._chk_role_sal.isChecked():
            return True
        raw = self._type_combo.currentData() if hasattr(self, "_type_combo") else None
        return _resolve_type_tiers(raw) == TypeTiers.SALARIE

    def _has_commercial_role(self) -> bool:
        """Retourne True si le tiers est Fournisseur, Client, Bailleur ou Autre (non salarié exclusif)."""
        from models import TypeTiers
        if hasattr(self, "_chk_role_fourn") and (
            self._chk_role_fourn.isChecked()
            or self._chk_role_client.isChecked()
            or self._chk_role_bailleur.isChecked()
        ):
            return True
        raw = self._type_combo.currentData() if hasattr(self, "_type_combo") else None
        tt = _resolve_type_tiers(raw)
        return tt in (TypeTiers.FOURNISSEUR, TypeTiers.CLIENT, TypeTiers.BAILLEUR, TypeTiers.AUTRE)

    def _on_mat_cnss_edited(self, text: str):
        from utils_math import format_matricule_cnss
        field = self._ed_mat_cnss
        cur_pos = field.cursorPosition()
        digits_before = sum(1 for ch in text[:cur_pos] if ch.isdigit())
        formatted = format_matricule_cnss(text)
        if formatted != text:
            field.blockSignals(True)
            field.setText(formatted)
            new_pos = 0
            seen = 0
            for ch in formatted:
                if seen >= digits_before:
                    break
                new_pos += 1
                if ch.isdigit():
                    seen += 1
            field.setCursorPosition(new_pos)
            field.blockSignals(False)

    def _on_type_tiers_changed(self, *_args):
        """Synchronise les rôles et applique les règles UI selon le type de tiers."""
        self._sync_role_checkbox_from_combo(reset_others=False)
        self._apply_roles_ui_rules()

    def _apply_roles_ui_rules(self):
        """Applique les règles métier :
        - Tout Salarié (seul ou cumulé) : PP obligatoire, CIN + Date de naissance obligatoires, onglet Paie & IRPP visible.
        - Salarié UNIQUEMENT (sans Client ni Fournisseur) : Matricule Fiscal masqué, onglets Fiscalité et Factures masqués.
        - Salarié + Client / Fournisseur : MF optionnel visible, onglets Fiscalité, Factures et Paie & IRPP tous visibles.
        """
        is_sal = self._is_salarie_selected()
        has_comm = self._has_commercial_role()
        is_sal_only = is_sal and not has_comm

        if is_sal:
            if hasattr(self, "_rb_pp") and not self._rb_pp.isChecked():
                self._rb_pp.setChecked(True)
            if hasattr(self, "_rb_pm"):
                self._rb_pm.setEnabled(False)
                self._rb_pm.setToolTip("Un salarié ne peut être qu'une Personne Physique (PP).")
            if hasattr(self, "_w_mf_container"):
                self._w_mf_container.setVisible(not is_sal_only)
            if getattr(self, "_lbl_mf_row", None) is not None:
                self._lbl_mf_row.setVisible(not is_sal_only)
            if hasattr(self, "_chk_has_dn"):
                self._chk_has_dn.setChecked(True)
                self._chk_has_dn.setEnabled(False)
                self._chk_has_dn.setText("Date de naissance * :")
            if hasattr(self, "_date_naissance_edit"):
                self._date_naissance_edit.setEnabled(True)
            lbl_cin = getattr(self, "_lbl_cin_row", None)
            if isinstance(lbl_cin, QLabel):
                lbl_cin.setText("CIN * :")
        else:
            if hasattr(self, "_rb_pm"):
                self._rb_pm.setEnabled(True)
                self._rb_pm.setToolTip("")
            if hasattr(self, "_w_mf_container"):
                self._w_mf_container.setVisible(True)
            if getattr(self, "_lbl_mf_row", None) is not None:
                self._lbl_mf_row.setVisible(True)
            if hasattr(self, "_chk_has_dn"):
                self._chk_has_dn.setEnabled(True)
                self._chk_has_dn.setText("Date de naissance :")
            lbl_cin = getattr(self, "_lbl_cin_row", None)
            if isinstance(lbl_cin, QLabel):
                lbl_cin.setText("CIN :")

        if hasattr(self, "_tabs"):
            if hasattr(self, "_tab_paie_scroll"):
                idx_paie = self._tabs.indexOf(self._tab_paie_scroll)
                if idx_paie >= 0:
                    self._tabs.setTabVisible(idx_paie, is_sal)
            if hasattr(self, "_scroll_fisc"):
                idx_fisc = self._tabs.indexOf(self._scroll_fisc)
                if idx_fisc >= 0:
                    self._tabs.setTabVisible(idx_fisc, not is_sal_only)
            if hasattr(self, "_tab_factures_widget"):
                idx_fact = self._tabs.indexOf(self._tab_factures_widget)
                if idx_fact >= 0:
                    self._tabs.setTabVisible(idx_fact, not is_sal_only)

    def _open_transfert_societe_dialog(self):
        """Transfère un salarié vers une autre société employeur sans perdre ses anciens bulletins de paie."""
        if not hasattr(self, "_cb_sal_societe") or self._cb_sal_societe.count() <= 2:
            styled_info(
                self,
                "Mutation impossible",
                "Il faut au moins deux sociétés enregistrées pour transférer un salarié.",
            )
            return

        cur_emp_id = self._cb_sal_societe.currentData()
        cur_emp_lbl = self._cb_sal_societe.currentText().replace("🏢 ", "").strip()

        dlg = QDialog(self)
        dlg.setWindowTitle("🔄 Mutation de salarié — Changer de société")
        dlg.setModal(True)
        dlg.setMinimumWidth(460)
        vl = QVBoxLayout(dlg)
        vl.setSpacing(10)
        vl.setContentsMargins(16, 16, 16, 16)

        lbl_info = QLabel(
            f"<b>Société employeur actuelle :</b> {cur_emp_lbl}<br><br>"
            "La mutation rattache ce salarié à sa nouvelle société employeur tout en "
            "<b>conservant intact</b> tout son historique de bulletins de paie dans l'ancienne société "
            "(aucun doublon créé)."
        )
        lbl_info.setWordWrap(True)
        vl.addWidget(lbl_info)

        fl = QFormLayout()
        fl.setSpacing(8)
        cb_new_soc = QComboBox()
        for i in range(self._cb_sal_societe.count()):
            sid = self._cb_sal_societe.itemData(i)
            if sid is not None and sid != cur_emp_id:
                cb_new_soc.addItem(self._cb_sal_societe.itemText(i), userData=sid)
        fl.addRow("Nouvelle société :", cb_new_soc)

        de_new = QDateEdit()
        de_new.setDisplayFormat("dd/MM/yyyy")
        de_new.setCalendarPopup(True)
        de_new.setDate(QDate.currentDate())
        fl.addRow("Date d'entrée (nouvelle) :", de_new)

        chk_trace = QCheckBox("Ajouter une mention de mutation dans le champ Notes")
        chk_trace.setChecked(True)
        fl.addRow(chk_trace)
        vl.addLayout(fl)

        btns = QHBoxLayout()
        btns.addStretch()
        b_ok = QPushButton("✅ Valider la mutation")
        b_ok.setStyleSheet(
            f"background:{COLORS['success']};color:white;border:none;border-radius:6px;padding:6px 14px;font-weight:600;"
        )
        b_ok.clicked.connect(dlg.accept)
        b_ca = QPushButton("Annuler")
        b_ca.setStyleSheet("background:#64748B;color:white;border:none;border-radius:6px;padding:6px 14px;font-weight:600;")
        b_ca.clicked.connect(dlg.reject)
        btns.addWidget(b_ok)
        btns.addWidget(b_ca)
        vl.addLayout(btns)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        new_sid = cb_new_soc.currentData()
        new_lbl = cb_new_soc.currentText().replace("🏢 ", "").strip()
        if new_sid is None:
            return

        # Mettre à jour l'employeur, la date d'entrée, le statut actif et l'association aux deux dossiers
        idx_n = self._cb_sal_societe.findData(new_sid)
        if idx_n >= 0:
            self._cb_sal_societe.setCurrentIndex(idx_n)
        self._chk_has_entree.setChecked(True)
        self._date_entree_edit.setDate(de_new.date())
        self._chk_sal_actif.setChecked(True)
        self._on_salarie_actif_changed(True)

        # Conserver l'ancienne et la nouvelle société cochées dans Disponibilité (si mode dossiers limités)
        if hasattr(self, "_dossiers_list_widget") and not self._rb_dispo_global.isChecked():
            for i in range(self._dossiers_list_widget.count()):
                it = self._dossiers_list_widget.item(i)
                if it is not None and it.data(Qt.ItemDataRole.UserRole) in (cur_emp_id, new_sid):
                    it.setCheckState(Qt.CheckState.Checked)

        if chk_trace.isChecked() and "notes" in self._fields:
            trace_txt = f"Mutation : {cur_emp_lbl} → {new_lbl} ({de_new.date().toString('dd/MM/yyyy')})"
            cur_notes = self._fields["notes"].text().strip()
            self._fields["notes"].setText(f"{cur_notes} | {trace_txt}" if cur_notes else trace_txt)

        styled_info(
            self,
            "Mutation préparée ✅",
            f"Le salarié est maintenant affecté à « {new_lbl} » à compter du {de_new.date().toString('dd/MM/yyyy')}.\n\n"
            "Cliquez sur « 💾 Enregistrer » pour confirmer la mutation (les anciens bulletins de "
            f"« {cur_emp_lbl} » restent intacts).",
        )

    def _on_salarie_actif_changed(self, checked: bool = True):
        """Affiche la date de sortie uniquement lorsque le salarié est marqué inactif."""
        show_sortie = not checked
        if hasattr(self, "_date_sortie_edit"):
            self._date_sortie_edit.setVisible(show_sortie)
            self._date_sortie_edit.setEnabled(show_sortie)
        if getattr(self, "_lbl_date_sortie", None) is not None:
            self._lbl_date_sortie.setVisible(show_sortie)

    def _on_mode_remun_changed(self):
        mode = str(self._cb_mode_remun.currentData() or "MENSUEL") if hasattr(self, "_cb_mode_remun") else "MENSUEL"
        if hasattr(self, "_lbl_sal_base"):
            if mode == "JOURNALIER":
                self._lbl_sal_base.setText("Taux/jour :")
                self._sp_sal_base.setSuffix(" D/j")
                self._sp_sal_base.setToolTip("Taux journalier de base (en Dinars / jour travaillé).")
            elif mode == "HORAIRE":
                self._lbl_sal_base.setText("Taux/heure :")
                self._sp_sal_base.setSuffix(" D/h")
                self._sp_sal_base.setToolTip("Taux horaire de base (en Dinars / heure travaillée).")
            else:
                self._lbl_sal_base.setText("Base :")
                self._sp_sal_base.setSuffix(" D")
                self._sp_sal_base.setToolTip("Salaire de base mensuel (avant primes, en Dinars).")
        self._update_brut_resume()

    def _open_sal_primes_dialog(self):
        """Ouvre une fenêtre dédiée pour attribuer/ajuster les primes & indemnités du salarié."""
        try:
            from config_manager import (
                RUBRIQUES_PRIMES,
                agreger_primes_par_rubrique,
                get_primes_catalogue,
                get_primes_salarie,
            )
            cat = get_primes_catalogue()
            rub_labels = dict(RUBRIQUES_PRIMES)
        except Exception as e:
            styled_critical(self, "Erreur", f"Impossible de charger le catalogue des primes :\n{e}")
            return

        dlg = QDialog(self)
        nom_s = self._ed_nom.text().strip() if hasattr(self, "_ed_nom") else ""
        dlg.setWindowTitle(f"🎁 Primes & Indemnités — {nom_s}" if nom_s else "🎁 Primes & Indemnités du salarié")
        dlg.resize(780, 460)
        vl = QVBoxLayout(dlg)
        vl.setContentsMargins(14, 12, 14, 12)
        vl.setSpacing(10)

        lbl_h = QLabel(
            "Cochez les primes et indemnités applicables à ce salarié et ajustez les montants (DT). "
            "Les 5 rubriques de la fiche (Transport, Présence, Rendement, Ancienneté, Autres) "
            "seront mises à jour automatiquement à la validation."
        )
        lbl_h.setWordWrap(True)
        lbl_h.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:8.8pt;")
        vl.addWidget(lbl_h)

        tbl = QTableWidget(0, 5)
        tbl.setHorizontalHeaderLabels([
            "Attribuer", "Prime / Indemnité", "Rubrique · Formule", "Régime", "Montant (DT)"
        ])
        tbl.setAlternatingRowColors(True)
        tbl.verticalHeader().setVisible(False)
        hdr = tbl.horizontalHeader()
        if hdr is not None:
            hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        tbl.setColumnWidth(0, 82)
        tbl.setColumnWidth(2, 220)
        tbl.setColumnWidth(3, 115)
        tbl.setColumnWidth(4, 120)
        vl.addWidget(tbl, stretch=1)

        lbl_tot = QLabel("Total primes attribuées : 0.000 D")
        lbl_tot.setStyleSheet(
            "background:#EFF6FF; border:1px solid #BFDBFE; border-radius:6px; "
            "color:#1E3A8A; font-weight:700; font-size:9pt; padding:6px 10px;"
        )
        vl.addWidget(lbl_tot)

        # Déterminer la source initiale : sélection en cours en mémoire -> sauvegarde salarié -> spinboxes actuels
        assigned_by_code: dict[str, dict] = {}
        has_saved = False
        if self._sal_primes_detail is not None:
            has_saved = True
            for sp in self._sal_primes_detail:
                ck = str(sp.get("code", "")).strip()
                if ck:
                    assigned_by_code[ck] = sp
        elif self.tiers_id is not None:
            saved_list = get_primes_salarie(int(self.tiers_id))
            if saved_list:
                has_saved = True
                for sp in saved_list:
                    ck = str(sp.get("code", "")).strip()
                    if ck:
                        assigned_by_code[ck] = sp

        rub_vals = {
            "prime_transport": float(self._sp_prime_transport.value()),
            "prime_presence": float(self._sp_prime_presence.value()),
            "prime_rendement": float(self._sp_prime_rendement.value()),
            "prime_anciennete": float(self._sp_prime_anciennete.value()),
            "autres_primes": float(self._sp_autres_primes.value()),
        }

        state = {"updating": True}
        used_rub_fb: set[str] = set()
        for item in cat:
            r = tbl.rowCount()
            tbl.insertRow(r)
            code = str(item.get("code", "")).strip()
            lib = str(item.get("libelle", "")).strip()
            rub = str(item.get("rubrique", "autres_primes")).strip()
            def_mnt = float(item.get("montant", 0.0) or 0.0)

            if has_saved:
                if code in assigned_by_code:
                    checked = True
                    mnt_val = float(assigned_by_code[code].get("montant", def_mnt) or 0.0)
                else:
                    checked = False
                    mnt_val = def_mnt
            else:
                tr_v = rub_vals.get(rub, 0.0)
                if tr_v > 0.0 and rub not in used_rub_fb and (code == rub or bool(item.get("par_defaut", False))):
                    checked = True
                    mnt_val = tr_v
                    used_rub_fb.add(rub)
                else:
                    checked = False
                    mnt_val = def_mnt

            it_chk = QTableWidgetItem("")
            it_chk.setFlags(
                Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
            )
            it_chk.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            it_chk.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it_chk.setData(
                Qt.ItemDataRole.UserRole,
                {
                    "code": code,
                    "libelle": lib,
                    "rubrique": rub,
                    "mode_calcul": item.get("mode_calcul", "PRORATA_PAYE"),
                    "soumis_cnss": bool(item.get("soumis_cnss", True)),
                    "imposable": bool(item.get("imposable", True)),
                },
            )
            tbl.setItem(r, 0, it_chk)

            it_lib = QTableWidgetItem(lib)
            it_lib.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
            tbl.setItem(r, 1, it_lib)

            mode_short = {
                "PRORATA_PAYE": "Jrs payés",
                "JOURS_TRAVAILLES_SEULEMENT": "Jrs trav. seuls",
                "JOURNALIER_TRAVAILLE": "DT/j × Jrs trav.",
                "FORFAIT_FIXE": "Forfait fixe",
            }.get(str(item.get("mode_calcul", "PRORATA_PAYE")), "Jrs payés")
            it_rub = QTableWidgetItem(f"{rub_labels.get(rub, rub)} · {mode_short}")
            it_rub.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
            tbl.setItem(r, 2, it_rub)

            reg_txt = f"{'CNSS' if item.get('soumis_cnss', True) else 'Hors CNSS'} · {'IRPP' if item.get('imposable', True) else 'Non imp.'}"
            it_reg = QTableWidgetItem(reg_txt)
            it_reg.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
            it_reg.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            tbl.setItem(r, 3, it_reg)

            it_mnt = QTableWidgetItem(f"{mnt_val:.3f}")
            it_mnt.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            tbl.setItem(r, 4, it_mnt)
        state["updating"] = False

        def _collect_tbl() -> list[dict]:
            out: list[dict] = []
            for r_i in range(tbl.rowCount()):
                ic = tbl.item(r_i, 0)
                if ic is None or ic.checkState() != Qt.CheckState.Checked:
                    continue
                meta = ic.data(Qt.ItemDataRole.UserRole)
                if not isinstance(meta, dict):
                    continue
                im = tbl.item(r_i, 4)
                raw = (im.text() if im else "0").replace(" ", "").replace("DT", "").replace("D", "").replace(",", ".")
                try:
                    mnt = round(max(0.0, float(raw or 0.0)), 3)
                except ValueError:
                    mnt = 0.0
                out.append({
                    "code": meta["code"],
                    "libelle": meta["libelle"],
                    "rubrique": meta["rubrique"],
                    "mode_calcul": meta.get("mode_calcul", "PRORATA_PAYE"),
                    "soumis_cnss": bool(meta.get("soumis_cnss", True)),
                    "imposable": bool(meta.get("imposable", True)),
                    "montant": mnt,
                })
            return out

        def _refresh_tot():
            agg = agreger_primes_par_rubrique(_collect_tbl())
            parts = [
                f"{lbl} : {agg[k]:,.3f} D"
                for k, lbl in (
                    ("prime_transport", "Transport"),
                    ("prime_presence", "Présence"),
                    ("prime_rendement", "Rendement"),
                    ("prime_anciennete", "Ancienneté"),
                    ("autres_primes", "Autres"),
                )
                if agg[k] > 0.0
            ]
            det = f"  ({' · '.join(parts)})" if parts else ""
            lbl_tot.setText(f"Total primes attribuées : {agg['total']:,.3f} D{det}")

        def _on_item_ch(it: QTableWidgetItem):
            if state["updating"]:
                return
            if it.column() == 4:
                raw = it.text().replace(" ", "").replace("DT", "").replace("D", "").replace(",", ".")
                try:
                    v = round(max(0.0, float(raw or 0.0)), 3)
                except ValueError:
                    v = 0.0
                state["updating"] = True
                try:
                    it.setText(f"{v:.3f}")
                    if v > 0.0:
                        ic = tbl.item(it.row(), 0)
                        if ic is not None and ic.checkState() != Qt.CheckState.Checked:
                            ic.setCheckState(Qt.CheckState.Checked)
                finally:
                    state["updating"] = False
            _refresh_tot()

        tbl.itemChanged.connect(_on_item_ch)
        _refresh_tot()

        btns = QHBoxLayout()
        btns.addStretch()
        b_ok = QPushButton("✅ Appliquer à cette fiche")
        b_ok.setStyleSheet(
            f"QPushButton{{background:{COLORS['success']};color:white;border:none;"
            f"border-radius:6px;padding:7px 16px;font-weight:600;}}"
        )
        def _accept_primes():
            # Valide toute cellule encore en cours d'édition avant lecture du tableau
            tbl.clearFocus()
            tbl.setCurrentCell(-1, -1)
            dlg.accept()

        b_ok.clicked.connect(_accept_primes)
        b_ko = QPushButton("Annuler")
        b_ko.clicked.connect(dlg.reject)
        btns.addWidget(b_ok)
        btns.addWidget(b_ko)
        vl.addLayout(btns)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        chosen = _collect_tbl()
        self._sal_primes_detail = chosen
        agg = agreger_primes_par_rubrique(chosen)
        for sp, key in (
            (self._sp_prime_transport, "prime_transport"),
            (self._sp_prime_presence, "prime_presence"),
            (self._sp_prime_rendement, "prime_rendement"),
            (self._sp_prime_anciennete, "prime_anciennete"),
            (self._sp_autres_primes, "autres_primes"),
        ):
            sp.blockSignals(True)
            sp.setValue(float(agg[key]))
            sp.blockSignals(False)
        self._update_brut_resume()

    def _update_brut_resume(self):
        """Calcule et affiche en temps réel : Salaire de base + Primes = Salaire Brut mensuel."""
        if not hasattr(self, "_lbl_brut_resume"):
            return
        mode = str(self._cb_mode_remun.currentData() or "MENSUEL") if hasattr(self, "_cb_mode_remun") else "MENSUEL"
        base = float(self._sp_sal_base.value())
        primes = (
            float(self._sp_prime_transport.value())
            + float(self._sp_prime_presence.value())
            + float(self._sp_prime_rendement.value())
            + float(self._sp_prime_anciennete.value())
            + float(self._sp_autres_primes.value())
        )
        if mode == "JOURNALIER":
            eq_m = round(base * 26.0, 3)
            brut = round(eq_m + primes, 3)
            self._lbl_brut_resume.setText(
                f"Taux jour : {base:,.3f} D/j (≈ {eq_m:,.3f} D / 26j)  +  Primes : {primes:,.3f} D  =  Brut estimé : {brut:,.3f} D"
            )
        elif mode == "HORAIRE":
            eq_m = round(base * 208.0, 3)
            brut = round(eq_m + primes, 3)
            self._lbl_brut_resume.setText(
                f"Taux horaire : {base:,.3f} D/h (≈ {eq_m:,.3f} D / 208h)  +  Primes : {primes:,.3f} D  =  Brut estimé : {brut:,.3f} D"
            )
        else:
            brut = round(base + primes, 3)
            self._lbl_brut_resume.setText(
                f"Base : {base:,.3f} D   +   Primes : {primes:,.3f} D   =   Salaire Brut : {brut:,.3f} D"
            )

    def _update_irpp_ded_resume(self):
        """Met à jour le résumé des abattements annuels IRPP du salarié (Art. 40 CIRPPIS)."""
        if not hasattr(self, "_lbl_irpp_ded_resume"):
            return
        ded_chef = 300.0 if self._chk_chef_famille.isChecked() else 0.0
        nb_etud = min(4, self._sp_enf_etud.value())
        nb_enf = min(max(0, 4 - nb_etud), self._sp_enf_charge.value())
        ded_enf = nb_enf * 100.0
        ded_etud = nb_etud * 1000.0
        ded_hand = self._sp_enf_hand.value() * 2000.0
        nb_par = min(2, self._sp_parents_charge.value())
        ded_autres = float(self._sp_autres_ded_irpp.value())
        total_fixe = ded_chef + ded_enf + ded_etud + ded_hand + ded_autres
        extra_par = f" + {nb_par} parent(s) (plaf. {nb_par * 450} D/an)" if nb_par > 0 else ""
        self._lbl_irpp_ded_resume.setText(
            f"Abattements fixes : {total_fixe:,.3f} D / an{extra_par} (hors frais prof. 10 %)."
        )

    def _on_bailleur_identite_chk_changed(self, checked: bool):
        """Synchronise la case bailleur de l'onglet Identité avec l'onglet Fiscalité."""
        if hasattr(self, '_chk_bailleur'):
            self._chk_bailleur.blockSignals(True)
            self._chk_bailleur.setChecked(checked)
            self._chk_bailleur.blockSignals(False)
        self._on_bailleur_chk_changed(checked)

    def _on_bailleur_chk_changed(self, checked: bool):
        """Active et configure la rubrique Retenue sur Loyer pour le bailleur."""
        if hasattr(self, '_chk_bailleur_identite'):
            self._chk_bailleur_identite.blockSignals(True)
            self._chk_bailleur_identite.setChecked(checked)
            self._chk_bailleur_identite.blockSignals(False)
        if checked:
            self._chk_rs_applicable.setChecked(True)
            self._select_rs_loyer_for_type()
        self._update_bailleur_badge(checked)

    def _update_bailleur_badge(self, is_bailleur: bool):
        """Affiche ou masque le badge explicatif de la retenue sur loyer dans l'onglet Identité."""
        if not hasattr(self, '_lbl_bailleur_rs_badge'):
            return
        if not is_bailleur:
            self._lbl_bailleur_rs_badge.setVisible(False)
            return
        is_pp = self._rb_pp.isChecked() if hasattr(self, '_rb_pp') else True
        code = 4 if is_pp else 5
        type_lbl = "PP" if is_pp else "PM"
        self._lbl_bailleur_rs_badge.setText(f"🏷️ RS Loyer : Code {code} ({type_lbl}) 10.0% | TEJ RS1_000002")
        self._lbl_bailleur_rs_badge.setVisible(True)

    def _select_rs_loyer_for_type(self):
        """Sélectionne automatiquement Code 4 (PP) ou Code 5 (PM) à 10 % (Art. 52 CIRPPIS) pour les loyers."""
        if not hasattr(self, '_rs_taux_combo') or not hasattr(self, '_rb_pp'):
            return
        is_pp = self._rb_pp.isChecked()
        target_code = 4 if is_pp else 5
        for i in range(self._rs_taux_combo.count()):
            d = self._rs_taux_combo.itemData(i)
            if d and isinstance(d, dict) and d.get("code") == target_code and abs(d.get("taux", 0) - 0.10) < 0.001:
                self._rs_taux_combo.setCurrentIndex(i)
                break

    def _on_cin_changed(self, text: str):
        """Bascule automatiquement sur Personne Physique si un CIN est saisi."""
        if text.strip() and hasattr(self, '_rb_pp') and not self._rb_pp.isChecked():
            self._rb_pp.setChecked(True)

    def _pad_cin_zeros(self):
        """Complète automatiquement le CIN à 8 chiffres avec des zéros à gauche."""
        raw = "".join(ch for ch in self._fields["cin"].text() if ch.isdigit())
        if raw and len(raw) < 8:
            self._fields["cin"].setText(raw.zfill(8))

    def _auto_calc_mf_cle(self):
        """Calcule automatiquement la clé de contrôle selon l'algorithme Modulo 23 (Remarque 13)."""
        num = self._mf_num.text().strip()
        cle = calculer_cle_matricule_fiscal(num)
        if cle:
            self._mf_cle.setText(cle)
        else:
            styled_warning(self, "Matricule", "Veuillez saisir un numéro à 7 chiffres pour calculer la clé.")

    def _on_mf_parts_changed(self):
        """Valide la clé en direct et assemble le matricule complet formaté (Remarques 13 & 14)."""
        if getattr(self, '_updating_mf', False):
            return
        if not hasattr(self, '_mf_num') or not hasattr(self, '_mf_cle'):
            return
        self._updating_mf = True
        try:
            num = self._mf_num.text().strip()
            cle = self._mf_cle.text().strip().upper()
            tva = self._combo_code_tva.currentText().strip() if hasattr(self, '_combo_code_tva') else "A"
            cat_d = self._combo_code_cat.currentData() if hasattr(self, '_combo_code_cat') else None
            cat = str(cat_d or "M")
            if len(cat) > 1 and "—" in cat:
                cat = cat.split("—")[0].strip()
            etab = self._mf_etab.text().strip() if hasattr(self, '_mf_etab') else "000"
            etab = etab or "000"

            if len(num) == 7:
                cle_calc = calculer_cle_matricule_fiscal(num)
                if cle:
                    if cle == cle_calc:
                        self._lbl_cle_status.setText("✅ Clé valide")
                        self._lbl_cle_status.setStyleSheet("color: #16A34A; font-weight: bold;")
                    else:
                        self._lbl_cle_status.setText(f"❌ Attendue: {cle_calc}")
                        self._lbl_cle_status.setStyleSheet("color: #EF4444; font-weight: bold;")
                else:
                    self._lbl_cle_status.setText(f"💡 Suggérée: {cle_calc}")
                    self._lbl_cle_status.setStyleSheet("color: #2563EB; font-weight: bold;")
            else:
                self._lbl_cle_status.setText("—")
                self._lbl_cle_status.setStyleSheet(f"color: {COLORS['text_secondary']};")

            if num and cle:
                full = formater_matricule_fiscal(num, cle, tva, cat, etab)
                self._fields["identifiant_fiscal"].setText(full)
        finally:
            self._updating_mf = False

    def _on_full_mf_text_changed(self, text: str):
        """Décompose le matricule complet dans les champs élémentaires lors d'une saisie directe."""
        if getattr(self, '_updating_mf', False):
            return
        if not text.strip():
            if hasattr(self, '_mf_num'):
                self._updating_mf = True
                try:
                    self._mf_num.clear()
                    if hasattr(self, '_mf_cle'):
                        self._mf_cle.clear()
                    if hasattr(self, '_mf_etab'):
                        self._mf_etab.setText("000")
                    if hasattr(self, '_lbl_cle_status'):
                        self._lbl_cle_status.clear()
                finally:
                    self._updating_mf = False
            return
        parsed = parser_matricule_fiscal_complet(text)
        if parsed.get("num") and hasattr(self, '_mf_num'):
            self._updating_mf = True
            try:
                self._mf_num.setText(parsed["num"])
                self._mf_cle.setText(parsed["cle"])
                if parsed.get("tva") and hasattr(self, '_combo_code_tva'):
                    idx_tva = self._combo_code_tva.findText(parsed["tva"])
                    if idx_tva >= 0:
                        self._combo_code_tva.setCurrentIndex(idx_tva)
                if parsed.get("cat") and hasattr(self, '_combo_code_cat'):
                    idx_cat = self._combo_code_cat.findData(parsed["cat"])
                    if idx_cat >= 0:
                        self._combo_code_cat.setCurrentIndex(idx_cat)
                if parsed.get("etab") and hasattr(self, '_mf_etab'):
                    self._mf_etab.setText(parsed["etab"])

                if parsed.get("valide"):
                    self._lbl_cle_status.setText("✅ Clé valide")
                    self._lbl_cle_status.setStyleSheet("color: #16A34A; font-weight: bold;")
                elif parsed.get("cle_attendue"):
                    self._lbl_cle_status.setText(f"❌ Attendue: {parsed['cle_attendue']}")
                    self._lbl_cle_status.setStyleSheet("color: #EF4444; font-weight: bold;")
            finally:
                self._updating_mf = False

    def _on_rs_applicable_changed(self, checked: bool):
        if not hasattr(self, '_rs_taux_combo') or not hasattr(self, '_rs_taux_lbl'):
            return
        self._rs_taux_combo.setVisible(checked)
        if self._rs_taux_lbl:
            self._rs_taux_lbl.setVisible(checked)

    def _on_tva_taux_changed(self):
        # Guard : _tva_regime_combo peut ne pas encore exister si appelé prématurément
        if not hasattr(self, '_tva_regime_combo') or not hasattr(self, '_tva_regime_lbl'):
            return
        taux = self._tva_taux_combo.currentData()
        self._tva_regime_combo.clear()
        if taux == 0.0:
            self._tva_regime_combo.addItem("Non assujetti", "non_assujetti")
            self._tva_regime_combo.addItem("Suspension",    "suspension")
            self._tva_regime_combo.addItem("Exonéré",       "exonere")
            self._tva_regime_combo.setVisible(True)
            if self._tva_regime_lbl:
                self._tva_regime_lbl.setVisible(True)
        elif taux is not None and taux > 0:
            self._tva_regime_combo.addItem("Déductible",     "deductible")
            self._tva_regime_combo.addItem("Non déductible", "non_deductible")
            self._tva_regime_combo.setVisible(True)
            if self._tva_regime_lbl:
                self._tva_regime_lbl.setVisible(True)
        else:
            self._tva_regime_combo.setVisible(False)
            if self._tva_regime_lbl:
                self._tva_regime_lbl.setVisible(False)

    def _apply_theme(self):
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {COLORS['surface']};
                color: {COLORS['text_primary']};
            }}
            QLabel {{
                color: {COLORS['text_primary']};
                font-weight: 500;
            }}
            QCheckBox {{
                color: {COLORS['text_primary']};
            }}
            QLineEdit, QComboBox {{
                background-color: {COLORS['surface']};
                color: {COLORS['text_primary']};
                border: 1px solid {COLORS['border']};
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 10pt;
            }}
            QLineEdit:focus, QComboBox:focus {{
                border: 2px solid {COLORS['border_focus']};
            }}
            QTabWidget::pane {{
                border: 1px solid {COLORS['border']};
                border-radius: 6px;
                background-color: {COLORS['surface']};
                top: -1px;
            }}
            QTabBar::tab {{
                background: {COLORS.get('surface_alt', '#f1f5f9')};
                color: {COLORS['text_secondary']};
                border: 1px solid {COLORS['border']};
                border-bottom: none;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                padding: 8px 16px;
                font-weight: 600;
                margin-right: 2px;
            }}
            QTabBar::tab:selected {{
                background: {COLORS['surface']};
                color: {COLORS['primary']};
                border-color: {COLORS['border']};
                border-bottom: 2px solid {COLORS['primary']};
            }}
            QTabBar::tab:hover:!selected {{
                background: {COLORS.get('surface_hover', '#e2e8f0')};
            }}
        """)
        self._btn_ok.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['success']};
                color: {COLORS['text_on_primary']};
                border: none;
                border-radius: 6px;
                padding: 7px 18px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {COLORS.get('success_hover', COLORS['success'])};
            }}
        """)
        self._btn_cancel.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['error']};
                color: {COLORS['text_on_primary']};
                border: none;
                border-radius: 6px;
                padding: 7px 18px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {COLORS.get('error_hover', COLORS['error'])};
            }}
        """)
        if getattr(self, '_btn_delete', None) is not None:
            self._btn_delete.setStyleSheet(f"""
                QPushButton {{
                    background-color: {COLORS.get('error', '#ef4444')};
                    color: {COLORS['text_on_primary']};
                    border: none;
                    border-radius: 6px;
                    padding: 7px 18px;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    background-color: {COLORS.get('error_hover', '#dc2626')};
                }}
            """)

    def refresh_theme(self):
        self._apply_theme()
        self.update()

    def _populate_dossiers_list(self):
        self._dossiers_list_widget.clear()
        if hasattr(self, "_cb_sal_societe"):
            self._cb_sal_societe.clear()
            self._cb_sal_societe.addItem("— Sélectionner la société employeur —", userData=None)
        try:
            from models import Societe
            from compat_bridge import get_current_user
            from permissions_manager import filter_accessible_societes
            with self._db_session() as session:
                socs = session.query(Societe).order_by(Societe.raison_sociale).all()
                socs = filter_accessible_societes(get_current_user(), socs)
                for s in socs:
                    it = QListWidgetItem(f"📁 {s.raison_sociale} (IF: {s.identifiant_fiscal or '—'})")
                    it.setData(Qt.ItemDataRole.UserRole, s.id)
                    it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    it.setCheckState(Qt.CheckState.Unchecked)
                    self._dossiers_list_widget.addItem(it)
                    if hasattr(self, "_cb_sal_societe"):
                        self._cb_sal_societe.addItem(f"🏢 {s.raison_sociale}", userData=s.id)
            if hasattr(self, "_cb_sal_societe") and self.societe_id is not None:
                idx_s = self._cb_sal_societe.findData(self.societe_id)
                if idx_s >= 0:
                    self._cb_sal_societe.setCurrentIndex(idx_s)
        except Exception as e:
            logger.debug(f"_populate_dossiers_list: {e}")

    def _on_dispo_mode_changed(self):
        is_global = self._rb_dispo_global.isChecked()
        self._dossiers_list_widget.setEnabled(not is_global)

    def _toggle_dossier_item(self, item: QListWidgetItem):
        if not self._rb_dispo_dossiers.isChecked():
            self._rb_dispo_dossiers.setChecked(True)
        if item is not None:
            new_state = Qt.CheckState.Unchecked if item.checkState() == Qt.CheckState.Checked else Qt.CheckState.Checked
            item.setCheckState(new_state)

    def _on_dossier_item_clicked(self, item: QListWidgetItem):
        if not self._rb_dispo_dossiers.isChecked():
            self._rb_dispo_dossiers.setChecked(True)

    def _select_all_dossiers(self):
        self._rb_dispo_dossiers.setChecked(True)
        for i in range(self._dossiers_list_widget.count()):
            it = self._dossiers_list_widget.item(i)
            if it is not None:
                it.setCheckState(Qt.CheckState.Checked)

    def _deselect_all_dossiers(self):
        for i in range(self._dossiers_list_widget.count()):
            it = self._dossiers_list_widget.item(i)
            if it is not None:
                it.setCheckState(Qt.CheckState.Unchecked)

    def _populate_ct_dossiers_combo(self):
        """Remplit le sélecteur de dossier (société) associé au champ Compte tiers."""
        self._ct_dossier_names: dict[int, str] = {}
        self._cb_ct_dossier.blockSignals(True)
        try:
            self._cb_ct_dossier.clear()
            if self.db_manager:
                try:
                    from models import Societe
                    with self._db_session() as session:
                        socs = session.query(Societe).order_by(Societe.raison_sociale.asc()).all()
                        for s in socs:
                            sid = int(s.id)
                            nom_s = (s.raison_sociale or f"Dossier #{sid}").strip()
                            self._ct_dossier_names[sid] = nom_s
                            self._cb_ct_dossier.addItem(f"🏢 {nom_s}", userData=sid)
                except Exception as e:
                    logger.debug(f"_populate_ct_dossiers_combo: {e}")
            if self._cb_ct_dossier.count() == 0:
                self._cb_ct_dossier.addItem("🌐 Défaut", userData=None)
                self._ct_cur_sid = None
            else:
                target_idx = 0
                if self.societe_id is not None:
                    idx_f = self._cb_ct_dossier.findData(int(self.societe_id))
                    if idx_f >= 0:
                        target_idx = idx_f
                self._cb_ct_dossier.setCurrentIndex(target_idx)
                cur_d = self._cb_ct_dossier.currentData()
                self._ct_cur_sid = int(cur_d) if cur_d is not None else None
        finally:
            self._cb_ct_dossier.blockSignals(False)

    def _refresh_ct_combo_labels(self):
        """Affiche [N° compte] à côté du nom de chaque dossier déjà configuré."""
        if not hasattr(self, "_cb_ct_dossier"):
            return
        self._cb_ct_dossier.blockSignals(True)
        try:
            for i in range(self._cb_ct_dossier.count()):
                sid = self._cb_ct_dossier.itemData(i)
                if sid is None:
                    continue
                nom_s = self._ct_dossier_names.get(int(sid), f"Dossier #{sid}")
                ct_v = (self._ct_map.get(str(int(sid))) or "").strip()
                self._cb_ct_dossier.setItemText(i, f"🏢 {nom_s} [{ct_v}]" if ct_v else f"🏢 {nom_s}")
        finally:
            self._cb_ct_dossier.blockSignals(False)

    def _on_ct_text_changed(self, text: str):
        if self._ct_cur_sid is not None:
            self._ct_map[str(self._ct_cur_sid)] = text.strip()
            self._refresh_ct_combo_labels()

    def _on_ct_dossier_changed(self, _idx: int):
        new_d = self._cb_ct_dossier.currentData()
        new_sid = int(new_d) if new_d is not None else None
        self._ct_cur_sid = new_sid
        val = self._ct_map.get(str(new_sid), "") if new_sid is not None else ""
        self._fields["compte_tiers"].blockSignals(True)
        self._fields["compte_tiers"].setText(val)
        self._fields["compte_tiers"].blockSignals(False)

    def _load_tiers_data(self):
        try:
            from models import Tiers
            with self._db_session() as session:
                t: Any = session.query(Tiers).filter_by(id=self.tiers_id).first()
                if t:
                    if t.type_tiers:
                        tt = _resolve_type_tiers(t.type_tiers)
                        if tt is not None:
                            idx = self._type_combo.findData(tt.name)
                            if idx >= 0:
                                self._type_combo.blockSignals(True)
                                self._type_combo.setCurrentIndex(idx)
                                self._type_combo.blockSignals(False)

                    # Charger les rôles cumulés (multi-rôles)
                    if hasattr(self, "_chk_role_fourn"):
                        from models import TypeTiers
                        tt_db = _resolve_type_tiers(t.type_tiers)
                        rs_c_db = getattr(t, "rs_defaut_code", None)
                        role_cbs = (self._chk_role_fourn, self._chk_role_client, self._chk_role_sal, self._chk_role_bailleur)
                        for cb in role_cbs:
                            cb.blockSignals(True)
                        self._chk_role_fourn.setChecked(bool(getattr(t, "is_fournisseur", False)) or tt_db == TypeTiers.FOURNISSEUR)
                        self._chk_role_client.setChecked(bool(getattr(t, "is_client", False)) or tt_db == TypeTiers.CLIENT)
                        self._chk_role_sal.setChecked(bool(getattr(t, "is_salarie", False)) or tt_db == TypeTiers.SALARIE)
                        self._chk_role_bailleur.setChecked(
                            bool(getattr(t, "is_bailleur", False)) or tt_db == TypeTiers.BAILLEUR or rs_c_db in (4, 5, 11)
                        )
                        for cb in role_cbs:
                            cb.blockSignals(False)

                    self._fields["nom"].setText(t.nom or "")
                    self._ct_map = dict(t.get_compte_tiers_map()) if hasattr(t, "get_compte_tiers_map") else {}
                    # Si l'ancien champ unique existait avant migration, le conserver pour le dossier d'origine
                    legacy_ct = str(getattr(t, "compte_tiers", None) or "").strip()
                    if legacy_ct and not self._ct_map:
                        if t.societe_id is not None:
                            self._ct_map[str(int(t.societe_id))] = legacy_ct
                        elif self._ct_cur_sid is not None:
                            self._ct_map[str(self._ct_cur_sid)] = legacy_ct
                    self._refresh_ct_combo_labels()
                    cur_sid = self._cb_ct_dossier.currentData() if hasattr(self, "_cb_ct_dossier") else self.societe_id
                    self._ct_cur_sid = int(cur_sid) if cur_sid is not None else None
                    ct_val = (
                        self._ct_map.get(str(self._ct_cur_sid), "")
                        if self._ct_cur_sid is not None
                        else legacy_ct
                    )
                    self._fields["compte_tiers"].blockSignals(True)
                    self._fields["compte_tiers"].setText(ct_val)
                    self._fields["compte_tiers"].blockSignals(False)
                    if hasattr(self, "_sp_plafond_credit"):
                        self._sp_plafond_credit.setValue(float(getattr(t, "plafond_credit", 0.0) or 0.0))
                    raw_cin_db = (t.cin or "").strip()
                    if raw_cin_db and raw_cin_db.isdigit() and len(raw_cin_db) < 8:
                        raw_cin_db = raw_cin_db.zfill(8)
                    self._fields["cin"].setText(raw_cin_db)
                    self._fields["identifiant_fiscal"].setText(t.identifiant_fiscal or "")
                    self._fields["telephone"].setText(t.telephone or "")
                    self._fields["email"].setText(t.email or "")
                    self._fields["adresse"].setText(t.adresse or "")
                    self._fields["notes"].setText(t.notes or "")
                    self._fields["banque_beneficiaire"].setText(getattr(t, "banque_beneficiaire", None) or "")
                    self._fields["rib"].setText(getattr(t, "rib", None) or "")

                    # Forme juridique & date de naissance (Remarques 12 & 14)
                    tp = getattr(t, 'type_personne', None)
                    if tp == "PP" or (t.cin and not t.identifiant_fiscal):
                        self._rb_pp.setChecked(True)
                    else:
                        self._rb_pm.setChecked(True)
                    self._on_type_personne_changed()

                    dn = getattr(t, 'date_naissance', None)
                    if dn:
                        self._chk_has_dn.setChecked(True)
                        if isinstance(dn, (datetime, QDate)):
                            if isinstance(dn, datetime):
                                self._date_naissance_edit.setDate(QDate(dn.year, dn.month, dn.day))
                            else:
                                self._date_naissance_edit.setDate(dn)
                        elif hasattr(dn, 'year') and hasattr(dn, 'month') and hasattr(dn, 'day'):
                            self._date_naissance_edit.setDate(QDate(dn.year, dn.month, dn.day))
                        elif isinstance(dn, str):
                            qd = QDate.fromString(dn, "yyyy-MM-dd")
                            if not qd.isValid():
                                qd = QDate.fromString(dn, "dd/MM/yyyy")
                            if qd.isValid():
                                self._date_naissance_edit.setDate(qd)
                    else:
                        self._chk_has_dn.setChecked(False)

                    if t.identifiant_fiscal:
                        self._fields["identifiant_fiscal"].setText(t.identifiant_fiscal)
                        self._on_full_mf_text_changed(t.identifiant_fiscal)

                    # Appliquer les règles spécifiques Salarié (PP + CIN + Date de naissance + Onglet Paie & IRPP)
                    self._on_type_tiers_changed()

                    # Champs spécifiques Paie & IRPP
                    if hasattr(self, "_ed_mat_cnss"):
                        if hasattr(self, "_cb_sal_societe"):
                            emp_soc_id = getattr(t, "salarie_societe_id", None) or t.societe_id or self.societe_id
                            idx_emp = self._cb_sal_societe.findData(emp_soc_id)
                            self._cb_sal_societe.setCurrentIndex(idx_emp if idx_emp >= 0 else 0)
                        from utils_math import format_matricule_cnss
                        self._ed_mat_cnss.setText(format_matricule_cnss(getattr(t, "matricule_cnss", None)))
                        self._ed_poste_sal.setText(getattr(t, "poste_salarie", None) or "")
                        if hasattr(self, "_ed_cat_sal"):
                            self._ed_cat_sal.setText(getattr(t, "categorie_salarie", None) or "")
                        if hasattr(self, "_ed_ech_sal"):
                            self._ed_ech_sal.setText(getattr(t, "echelon_salarie", None) or "")
                        if hasattr(self, "_cb_mode_remun"):
                            m_rem = str(getattr(t, "mode_remuneration", None) or "MENSUEL").upper()
                            idx_mr = self._cb_mode_remun.findData(m_rem)
                            self._cb_mode_remun.setCurrentIndex(idx_mr if idx_mr >= 0 else 0)
                            self._on_mode_remun_changed()
                        self._sp_sal_base.setValue(float(getattr(t, "salaire_base", 0.0) or 0.0))
                        self._sp_prime_transport.setValue(float(getattr(t, "prime_transport", 0.0) or 0.0))
                        self._sp_prime_presence.setValue(float(getattr(t, "prime_presence", 0.0) or 0.0))
                        self._sp_prime_rendement.setValue(float(getattr(t, "prime_rendement", 0.0) or 0.0))
                        self._sp_prime_anciennete.setValue(float(getattr(t, "prime_anciennete", 0.0) or 0.0))
                        self._sp_autres_primes.setValue(float(getattr(t, "autres_primes", 0.0) or 0.0))
                        self._sal_primes_detail = None
                        self._update_brut_resume()

                        def _apply_qdate(edit_w: QDateEdit, val_d) -> bool:
                            if not val_d:
                                return False
                            if isinstance(val_d, datetime):
                                edit_w.setDate(QDate(val_d.year, val_d.month, val_d.day))
                                return True
                            if isinstance(val_d, QDate):
                                edit_w.setDate(val_d)
                                return True
                            if hasattr(val_d, "year") and hasattr(val_d, "month") and hasattr(val_d, "day"):
                                edit_w.setDate(QDate(val_d.year, val_d.month, val_d.day))
                                return True
                            if isinstance(val_d, str):
                                qd_p = QDate.fromString(val_d, "yyyy-MM-dd")
                                if not qd_p.isValid():
                                    qd_p = QDate.fromString(val_d, "dd/MM/yyyy")
                                if qd_p.isValid():
                                    edit_w.setDate(qd_p)
                                    return True
                            return False

                        has_ent = _apply_qdate(self._date_entree_edit, getattr(t, "date_entree", None))
                        self._chk_has_entree.setChecked(has_ent)

                        actif_v = getattr(t, "salarie_actif", True)
                        is_actif = True if actif_v is None else bool(actif_v)
                        self._chk_sal_actif.setChecked(is_actif)
                        if not _apply_qdate(self._date_sortie_edit, getattr(t, "date_sortie", None)):
                            self._date_sortie_edit.setDate(QDate.currentDate())
                        self._on_salarie_actif_changed(is_actif)

                        self._chk_chef_famille.setChecked(bool(getattr(t, "chef_famille", False)))
                        self._sp_enf_charge.setValue(int(getattr(t, "nb_enfants_charge", 0) or 0))
                        self._sp_enf_etud.setValue(int(getattr(t, "nb_enfants_etudiants", 0) or 0))
                        self._sp_enf_hand.setValue(int(getattr(t, "nb_enfants_handicapes", 0) or 0))
                        self._sp_parents_charge.setValue(int(getattr(t, "parents_charge", 0) or 0))
                        self._sp_autres_ded_irpp.setValue(float(getattr(t, "autres_deductions_irpp", 0.0) or 0.0))
                        self._update_irpp_ded_resume()

                    # Disponibilité par dossier
                    assoc_ids = set()
                    if t.societe_id is not None:
                        assoc_ids.add(t.societe_id)
                    for sa in getattr(t, 'societes_associees', []):
                        assoc_ids.add(sa.id)

                    if not assoc_ids:
                        self._rb_dispo_global.setChecked(True)
                    else:
                        self._rb_dispo_dossiers.setChecked(True)
                        for i in range(self._dossiers_list_widget.count()):
                            it = self._dossiers_list_widget.item(i)
                            if it is not None:
                                soc_id = it.data(Qt.ItemDataRole.UserRole)
                                it.setCheckState(Qt.CheckState.Checked if soc_id in assoc_ids else Qt.CheckState.Unchecked)
                    self._on_dispo_mode_changed()

                    type_achat_def = getattr(t, 'type_achat_defaut', None)
                    idx_ta = self._type_achat_defaut_combo.findData(type_achat_def)
                    self._type_achat_defaut_combo.setCurrentIndex(idx_ta if idx_ta >= 0 else 0)

                    taux = getattr(t, 'tva_defaut_taux', None)
                    self._tva_taux_combo.setCurrentIndex(0)
                    if taux is not None:
                        idx = self._tva_taux_combo.findData(taux)
                        if idx >= 0:
                            self._tva_taux_combo.setCurrentIndex(idx)
                    self._on_tva_taux_changed()
                    regime = getattr(t, 'tva_defaut_regime', None)
                    self._tva_regime_combo.setCurrentIndex(0)
                    if regime:
                        idx_r = self._tva_regime_combo.findData(regime)
                        if idx_r >= 0:
                            self._tva_regime_combo.setCurrentIndex(idx_r)

                    rs_app = bool(getattr(t, 'rs_applicable', False))
                    self._chk_rs_applicable.setChecked(rs_app)
                    rs_taux = getattr(t, 'rs_defaut_taux', None)
                    rs_code = getattr(t, 'rs_defaut_code', None)
                    self._rs_taux_combo.setCurrentIndex(0)
                    if rs_taux is not None:
                        rs_taux_dec = (float(rs_taux) / 100.0) if float(rs_taux) >= 0.5 else float(rs_taux)
                        for i in range(self._rs_taux_combo.count()):
                            d = self._rs_taux_combo.itemData(i)
                            if d and isinstance(d, dict) and abs(d.get("taux", 0) - rs_taux_dec) < 0.0001:
                                if rs_code is None or d.get("code") == rs_code:
                                    self._rs_taux_combo.setCurrentIndex(i)
                                    break
                    self._on_rs_applicable_changed(rs_app)

                    if hasattr(self, '_chk_bailleur'):
                        from models import TypeTiers
                        tt_db_b = _resolve_type_tiers(t.type_tiers)
                        is_b = bool(getattr(t, "is_bailleur", False)) or tt_db_b == TypeTiers.BAILLEUR or rs_code in (4, 5, 11)
                        self._chk_bailleur.blockSignals(True)
                        self._chk_bailleur.setChecked(is_b)
                        self._chk_bailleur.blockSignals(False)
                        if hasattr(self, '_chk_bailleur_identite'):
                            self._chk_bailleur_identite.blockSignals(True)
                            self._chk_bailleur_identite.setChecked(is_b)
                            self._chk_bailleur_identite.blockSignals(False)
                        self._update_bailleur_badge(is_b)

                    if hasattr(self, '_tab_factures_widget') and self.tiers_id:
                        self._tab_factures_widget.set_tiers_id(self.tiers_id, t.nom or "")
        except Exception as e:
            logger.error(f"Erreur chargement tiers: {e}")
        finally:
            if hasattr(self, '_btn_delete'):
                self._btn_delete.setVisible(self.is_editing and bool(self.tiers_id))
            self._snapshot = self._take_snapshot()
            self._update_navigation_ui()

    def _take_snapshot(self) -> dict:
        """Capture l'état actuel des champs pour détecter les modifications."""
        return {
            "nom": self._fields.get("nom").text().strip() if "nom" in self._fields else "",
            "compte_tiers": self._fields.get("compte_tiers").text().strip() if "compte_tiers" in self._fields else "",
            "cin": self._fields.get("cin").text().strip() if "cin" in self._fields else "",
            "telephone": self._fields.get("telephone").text().strip() if "telephone" in self._fields else "",
            "email": self._fields.get("email").text().strip() if "email" in self._fields else "",
            "adresse": self._fields.get("adresse").text().strip() if "adresse" in self._fields else "",
            "notes": self._fields.get("notes").text().strip() if "notes" in self._fields else "",
            "banque_beneficiaire": self._fields.get("banque_beneficiaire").text().strip() if "banque_beneficiaire" in self._fields else "",
            "rib": self._fields.get("rib").text().strip() if "rib" in self._fields else "",
            "mf_num": self._mf_num.text().strip() if hasattr(self, "_mf_num") else "",
            "mf_cle": self._mf_cle.text().strip() if hasattr(self, "_mf_cle") else "",
            "is_bailleur": self._chk_bailleur.isChecked() if hasattr(self, "_chk_bailleur") else False,
            "is_pp": self._rb_pp.isChecked() if hasattr(self, "_rb_pp") else False,
            "has_dn": self._chk_has_dn.isChecked() if hasattr(self, "_chk_has_dn") else False,
            "dn": self._date_naissance_edit.date().toString("yyyy-MM-dd") if hasattr(self, "_date_naissance_edit") else "",
            "rs_app": self._chk_rs_applicable.isChecked() if hasattr(self, "_chk_rs_applicable") else False,
            "type_achat_defaut": self._type_achat_defaut_combo.currentData() if hasattr(self, "_type_achat_defaut_combo") else None,
            "mat_cnss": self._ed_mat_cnss.text().strip() if hasattr(self, "_ed_mat_cnss") else "",
            "poste_sal": self._ed_poste_sal.text().strip() if hasattr(self, "_ed_poste_sal") else "",
            "sal_base": round(self._sp_sal_base.value(), 3) if hasattr(self, "_sp_sal_base") else 0.0,
            "prime_transport": round(self._sp_prime_transport.value(), 3) if hasattr(self, "_sp_prime_transport") else 0.0,
            "prime_presence": round(self._sp_prime_presence.value(), 3) if hasattr(self, "_sp_prime_presence") else 0.0,
            "prime_rendement": round(self._sp_prime_rendement.value(), 3) if hasattr(self, "_sp_prime_rendement") else 0.0,
            "prime_anciennete": round(self._sp_prime_anciennete.value(), 3) if hasattr(self, "_sp_prime_anciennete") else 0.0,
            "autres_primes": round(self._sp_autres_primes.value(), 3) if hasattr(self, "_sp_autres_primes") else 0.0,
            "has_entree": self._chk_has_entree.isChecked() if hasattr(self, "_chk_has_entree") else False,
            "date_entree": self._date_entree_edit.date().toString("yyyy-MM-dd") if hasattr(self, "_date_entree_edit") else "",
            "sal_actif": self._chk_sal_actif.isChecked() if hasattr(self, "_chk_sal_actif") else True,
            "date_sortie": self._date_sortie_edit.date().toString("yyyy-MM-dd") if hasattr(self, "_date_sortie_edit") else "",
            "chef_famille": self._chk_chef_famille.isChecked() if hasattr(self, "_chk_chef_famille") else False,
            "enf_charge": self._sp_enf_charge.value() if hasattr(self, "_sp_enf_charge") else 0,
            "enf_etud": self._sp_enf_etud.value() if hasattr(self, "_sp_enf_etud") else 0,
            "enf_hand": self._sp_enf_hand.value() if hasattr(self, "_sp_enf_hand") else 0,
            "parents_charge": self._sp_parents_charge.value() if hasattr(self, "_sp_parents_charge") else 0,
            "autres_ded_irpp": round(self._sp_autres_ded_irpp.value(), 3) if hasattr(self, "_sp_autres_ded_irpp") else 0.0,
            "role_fourn": self._chk_role_fourn.isChecked() if hasattr(self, "_chk_role_fourn") else False,
            "role_client": self._chk_role_client.isChecked() if hasattr(self, "_chk_role_client") else False,
            "role_sal": self._chk_role_sal.isChecked() if hasattr(self, "_chk_role_sal") else False,
            "role_bailleur": self._chk_role_bailleur.isChecked() if hasattr(self, "_chk_role_bailleur") else False,
        }

    def _is_dirty(self) -> bool:
        if not self._snapshot:
            return False
        return self._take_snapshot() != self._snapshot

    def _navigate_tiers(self, step: int):
        self._navigate_tiers_index(self._nav_index + step)

    def _navigate_tiers_index(self, target_idx: int):
        if not self._nav_ids or target_idx < 0 or target_idx >= len(self._nav_ids):
            return
        if target_idx == self._nav_index:
            return

        if self._is_dirty():
            nom_cur = self._fields.get("nom").text().strip() if "nom" in self._fields else ""
            res = QMessageBox.question(
                self,
                "Enregistrer les modifications ?",
                f"Des modifications ont été apportées au tiers '{nom_cur}'.\n\n"
                "Voulez-vous les enregistrer avant de changer de fiche ?",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save
            )
            if res == QMessageBox.StandardButton.Save:
                if not self._save_data():
                    return
            elif res == QMessageBox.StandardButton.Cancel:
                return

        new_tiers_id = self._nav_ids[target_idx]
        self._nav_index = target_idx
        self.tiers_id = new_tiers_id
        self._load_tiers_data()

    def _update_navigation_ui(self):
        if not hasattr(self, '_nav_bar_widget'):
            return
        total = len(self._nav_ids)
        if not self.is_editing or total <= 1:
            self._nav_bar_widget.setVisible(False)
            return

        self._nav_bar_widget.setVisible(True)
        cur_pos = self._nav_index + 1 if self._nav_index >= 0 else 1
        nom_cur = self._fields.get("nom").text().strip() if "nom" in self._fields else ""
        from models import TypeTiers
        type_str = "Fournisseur" if self.type_tiers == TypeTiers.FOURNISSEUR else "Tiers"
        self._lbl_nav_info.setText(f"📍 {type_str} {cur_pos} / {total} : {nom_cur}")

        self._btn_nav_first.setEnabled(self._nav_index > 0)
        self._btn_nav_prev.setEnabled(self._nav_index > 0)
        self._btn_nav_next.setEnabled(self._nav_index < total - 1)
        self._btn_nav_last.setEnabled(self._nav_index < total - 1)

        self.setWindowTitle(f"Modifier le {type_str.lower()} — {nom_cur}")

    def keyPressEvent(self, event):
        if self.is_editing and len(self._nav_ids) > 1:
            if event.modifiers() & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ControlModifier):
                if event.key() == Qt.Key.Key_Left:
                    self._navigate_tiers(-1)
                    event.accept()
                    return
                elif event.key() == Qt.Key.Key_Right:
                    self._navigate_tiers(1)
                    event.accept()
                    return
                elif event.key() == Qt.Key.Key_Home:
                    self._navigate_tiers_index(0)
                    event.accept()
                    return
                elif event.key() == Qt.Key.Key_End:
                    self._navigate_tiers_index(len(self._nav_ids) - 1)
                    event.accept()
                    return
            elif event.key() == Qt.Key.Key_PageUp:
                self._navigate_tiers(-1)
                event.accept()
                return
            elif event.key() == Qt.Key.Key_PageDown:
                self._navigate_tiers(1)
                event.accept()
                return
        super().keyPressEvent(event)

    def _save_data(self) -> bool:
        nom = self._fields["nom"].text().strip()
        if not nom:
            styled_warning(self, "Attention", "Le nom du tiers est obligatoire.")
            return False
        try:
            from models import Tiers, TypeTiers
            with self._db_session() as session:
                from sqlalchemy import or_

                # ── Résolution robuste du type de tiers ──
                raw = self._type_combo.currentData()   # 'FOURNISSEUR' (nom)
                type_val = _resolve_type_tiers(raw)     # → TypeTiers.FOURNISSEUR
                if type_val is None:
                    styled_warning(self, "Erreur", "Type de tiers invalide.")
                    return False
                # ─────────────────────────────────────────

                from models import TypeTiers
                is_salarie = self._is_salarie_selected()
                is_salarie_only = is_salarie and not self._has_commercial_role()
                is_pp = True if is_salarie else self._rb_pp.isChecked()
                raw_cin_in = "".join(ch for ch in self._fields["cin"].text() if ch.isdigit())
                if raw_cin_in and len(raw_cin_in) < 8:
                    raw_cin_in = raw_cin_in.zfill(8)
                    self._fields["cin"].setText(raw_cin_in)
                cin = raw_cin_in or None if is_pp else None

                # Règle métier stricte Salarié : PP uniquement, reconnu par CIN (8 chiffres) + date de naissance
                if is_salarie:
                    if not cin or len(cin) != 8:
                        styled_warning(
                            self, "CIN obligatoire (Salarié)",
                            "Un tiers Salarié est obligatoirement une Personne Physique (PP) "
                            "reconnue par son CIN (8 chiffres) et sa date de naissance."
                        )
                        self._fields["cin"].setFocus()
                        return False
                    if not self._chk_has_dn.isChecked() or not self._date_naissance_edit.date().isValid():
                        styled_warning(
                            self, "Date de naissance obligatoire (Salarié)",
                            "La date de naissance est obligatoire pour un tiers Salarié "
                            "(identification par CIN et date de naissance / TEJ)."
                        )
                        self._date_naissance_edit.setFocus()
                        return False

                    # Contrôle d'unicité : un tiers ne peut être salarié actif que dans UNE SEULE société
                    if hasattr(self, "_chk_sal_actif") and self._chk_sal_actif.isChecked():
                        emp_soc_chk = self._cb_sal_societe.currentData() if hasattr(self, "_cb_sal_societe") else None
                        if emp_soc_chk is None:
                            emp_soc_chk = self.societe_id
                        if emp_soc_chk is None:
                            styled_warning(
                                self,
                                "Société employeur requise",
                                "Un tiers salarié actif doit être rattaché à une société employeur unique "
                                "(onglet 💼 Paie & IRPP).",
                            )
                            if hasattr(self, "_tab_paie_scroll"):
                                self._tabs.setCurrentWidget(self._tab_paie_scroll)
                            return False
                        from models import Societe, tiers_role_filter
                        from sqlalchemy import or_
                        from utils_math import format_matricule_cnss
                        cnss_chk = format_matricule_cnss(self._ed_mat_cnss.text()) if hasattr(self, "_ed_mat_cnss") else ""
                        conds_sal = [Tiers.cin == cin]
                        if cnss_chk:
                            conds_sal.append(Tiers.matricule_cnss == cnss_chk)
                        other_sals = session.query(Tiers).filter(
                            tiers_role_filter(TypeTiers.SALARIE),
                            or_(*conds_sal),
                        ).all()
                        for o in other_sals:
                            if self.tiers_id is not None and o.id == self.tiers_id:
                                continue
                            if getattr(o, "salarie_actif", True) is False:
                                continue
                            o_emp_id = getattr(o, "salarie_societe_id", None) or o.societe_id
                            if o_emp_id is not None and o_emp_id != emp_soc_chk:
                                o_soc = session.get(Societe, o_emp_id)
                                o_soc_name = o_soc.raison_sociale if o_soc else f"ID {o_emp_id}"
                                styled_warning(
                                    self,
                                    "Salarié déjà actif dans une autre société",
                                    f"Le tiers « {o.nom} » (CIN : {o.cin or '—'}) est déjà salarié actif "
                                    f"dans la société « {o_soc_name} ».\n\n"
                                    "Un tiers ne peut être actif comme salarié que dans une seule société.\n"
                                    "Dans une autre société, il ne peut intervenir que comme Client, Fournisseur ou Bailleur "
                                    "(ou désactivez son statut salarié dans l'autre société).",
                                )
                                return False

                if is_salarie_only:
                    num_mf = ""
                    cle_mf = ""
                    if_val = None
                else:
                    # Validation & formatage Matricule Fiscal (Remarques 13 & 14)
                    num_mf = self._mf_num.text().strip()
                    cle_mf = self._mf_cle.text().strip().upper()
                    if num_mf:
                        if len(num_mf) != 7:
                            styled_warning(self, "Matricule Fiscal", "Le numéro de matricule fiscal doit comporter 7 chiffres.")
                            return False
                        cle_calc = calculer_cle_matricule_fiscal(num_mf)
                        if cle_mf and cle_mf != cle_calc:
                            res_cle = QMessageBox.question(
                                self, "Clé de contrôle erronée",
                                f"La clé saisie '{cle_mf}' est différente de la clé calculée '{cle_calc}' (Modulo 23).\n\n"
                                "Voulez-vous la corriger automatiquement ?",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                            )
                            if res_cle == QMessageBox.StandardButton.Yes:
                                cle_mf = cle_calc
                                self._mf_cle.setText(cle_calc)
                                self._on_mf_parts_changed()

                    if num_mf and cle_mf:
                        tva_c = self._combo_code_tva.currentText().strip()
                        cat_c = self._combo_code_cat.currentData() or self._combo_code_cat.currentText().strip() or "M"
                        if len(cat_c) > 1 and "—" in cat_c:
                            cat_c = cat_c.split("—")[0].strip()
                        etab_c = self._mf_etab.text().strip() or "000"
                        if_val = formater_matricule_fiscal(num_mf, cle_mf, tva_c, cat_c, etab_c)
                        self._fields["identifiant_fiscal"].setText(if_val)
                    else:
                        if_val = self._fields["identifiant_fiscal"].text().strip() or None

                # Rappel Date de Naissance si PP avec CIN (Remarque 12)
                if is_pp and not is_salarie and cin and not self._chk_has_dn.isChecked():
                    styled_warning(
                        self, "Date de naissance",
                        "Note : La date de naissance est obligatoire pour la plateforme TEJ pour les tiers avec CIN."
                    )

                # --- Contrôle de doublons (normalisé : MF racine, CIN 8 chiffres, Nom normalisé) ---
                import re as _re, unicodedata as _ud
                def _norm_d_mf(v):
                    return _re.sub(r"[^A-Z0-9]", "", (v or "").upper())[:8]
                def _norm_d_cin(v):
                    d = _re.sub(r"\D", "", v or "")
                    return d.zfill(8) if len(d) in (7, 8) else d
                def _norm_d_name(v):
                    s = _ud.normalize("NFKD", v or "").encode("ascii", "ignore").decode("utf-8").lower()
                    toks = [tok for tok in _re.split(r"[^a-z0-9]+", s) if tok and tok not in {
                        "ste", "societe", "sarl", "suarl", "sa", "snc", "ets"
                    }]
                    return "".join(toks) if len("".join(toks)) >= 4 else _re.sub(r"[^a-z0-9]", "", s)

                target_mf = _norm_d_mf(if_val)
                target_cin = _norm_d_cin(cin)
                target_name = _norm_d_name(nom)

                q_all = session.query(Tiers)
                if self.is_editing:
                    q_all = q_all.filter(Tiers.id != self.tiers_id)

                duplicate = None
                for cand in q_all.all():
                    c_mf = _norm_d_mf(cand.identifiant_fiscal)
                    c_cin = _norm_d_cin(cand.cin)
                    c_name = _norm_d_name(cand.nom)
                    if target_mf and len(target_mf) >= 7 and c_mf == target_mf:
                        duplicate = cand
                        break
                    if target_cin and len(target_cin) == 8 and c_cin == target_cin:
                        duplicate = cand
                        break
                    if target_name and len(target_name) >= 4 and c_name == target_name:
                        # Ne pas bloquer si MF ou CIN sont explicitement différents
                        if (len(target_mf) >= 7 and len(c_mf) >= 7 and target_mf[:7] != c_mf[:7]):
                            continue
                        if (len(target_cin) == 8 and len(c_cin) == 8 and target_cin != c_cin):
                            continue
                        duplicate = cand
                        break

                if duplicate:
                    from msgbox_qt import styled_question
                    if (not self.is_editing
                        and self.societe_id is not None
                        and (duplicate.societe_id is None
                             or duplicate.societe_id != self.societe_id)
                    ):
                        if styled_question(
                            self, "Tiers existant",
                            f"Ce tiers existe déjà :\n"
                            f"  Nom : {duplicate.nom}\n"
                            f"  ID  : {duplicate.id}\n\n"
                            "Voulez-vous l'associer à votre société au lieu de créer un doublon ?",
                            yes_text="Associer", no_text="Ignorer"
                        ):
                            from models import Societe
                            soc_cur = session.get(Societe, self.societe_id)
                            if soc_cur and soc_cur not in duplicate.societes_associees:
                                duplicate.societes_associees.append(soc_cur)
                            session.commit()
                            session.refresh(duplicate)
                            self.created_tiers = duplicate
                            self._snapshot = self._take_snapshot()
                            return True
                    else:
                        msg = "Un tiers avec des informations similaires existe déjà :\n\n"
                        msg += f"- Nom : {duplicate.nom}\n"
                        if duplicate.cin:
                            msg += f"- CIN : {duplicate.cin}\n"
                        if duplicate.identifiant_fiscal:
                            msg += f"- IF : {duplicate.identifiant_fiscal}\n"
                        msg += "\nSouhaitez-vous quand même enregistrer ?"
                        if not styled_question(
                            self, "Doublon potentiel", msg,
                            yes_text="Enregistrer quand même", no_text="Annuler"
                        ):
                            return False
                # --- Fin contrôle ---

                t: Any = None
                if self.is_editing:
                    t = session.query(Tiers).filter_by(id=self.tiers_id).first()
                    if not t:
                        styled_warning(self, "Erreur", "Tiers introuvable.")
                        return False
                else:
                    t = cast(Any, Tiers())
                    session.add(t)

                t.type_tiers = type_val
                if hasattr(self, "_chk_role_fourn"):
                    t.is_fournisseur = self._chk_role_fourn.isChecked() or type_val == TypeTiers.FOURNISSEUR
                    t.is_client = self._chk_role_client.isChecked() or type_val == TypeTiers.CLIENT
                    t.is_salarie = self._chk_role_sal.isChecked() or type_val == TypeTiers.SALARIE
                    t.is_bailleur = self._chk_role_bailleur.isChecked() or type_val == TypeTiers.BAILLEUR
                else:
                    t.is_fournisseur = (type_val == TypeTiers.FOURNISSEUR)
                    t.is_client = (type_val == TypeTiers.CLIENT)
                    t.is_salarie = (type_val == TypeTiers.SALARIE)
                    t.is_bailleur = (type_val == TypeTiers.BAILLEUR)
                t.nom = nom
                t.type_personne = "PP" if is_pp else "PM"
                # Enregistrer la saisie courante dans _ct_map puis sauvegarder tous les dossiers
                cur_ct_txt = self._fields["compte_tiers"].text().strip()
                if self._ct_cur_sid is not None:
                    self._ct_map[str(self._ct_cur_sid)] = cur_ct_txt
                if hasattr(t, "set_compte_tiers"):
                    if self._ct_map:
                        for sid_k, val_k in self._ct_map.items():
                            try:
                                t.set_compte_tiers(val_k, int(sid_k))
                            except (TypeError, ValueError):
                                pass
                    else:
                        t.set_compte_tiers(cur_ct_txt, self.societe_id)
                else:
                    t.compte_tiers = cur_ct_txt or None
                if hasattr(self, "_sp_plafond_credit"):
                    t.plafond_credit = float(self._sp_plafond_credit.value())
                t.cin = cin
                if is_pp and self._chk_has_dn.isChecked():
                    qd = self._date_naissance_edit.date()
                    t.date_naissance = date(qd.year(), qd.month(), qd.day())
                else:
                    t.date_naissance = None

                t.identifiant_fiscal = if_val
                t.mf_code_tva = self._combo_code_tva.currentText().strip() if num_mf else None
                cat_saved = self._combo_code_cat.currentData() or self._combo_code_cat.currentText().strip()
                if cat_saved and "—" in cat_saved:
                    cat_saved = cat_saved.split("—")[0].strip()
                t.mf_categorie = cat_saved if num_mf else None
                t.mf_etablissement = self._mf_etab.text().strip() if num_mf else None

                t.telephone = self._fields["telephone"].text().strip() or None
                t.email = self._fields["email"].text().strip() or None
                t.adresse = self._fields["adresse"].text().strip() or None
                t.notes = self._fields["notes"].text().strip() or None
                t.banque_beneficiaire = self._fields["banque_beneficiaire"].text().strip() or None
                t.rib = self._fields["rib"].text().strip() or None

                if self._rb_dispo_global.isChecked():
                    t.societe_id = None
                    t.societes_associees = []
                else:
                    checked_soc_ids = []
                    for i in range(self._dossiers_list_widget.count()):
                        it = self._dossiers_list_widget.item(i)
                        if it is not None and it.checkState() == Qt.CheckState.Checked:
                            checked_soc_ids.append(it.data(Qt.ItemDataRole.UserRole))
                    if not checked_soc_ids:
                        styled_warning(self, "Disponibilité", "Veuillez cocher au moins un dossier, ou choisir 'Tous les dossiers (Global)'.")
                        return False
                    t.societe_id = checked_soc_ids[0]
                    from models import Societe
                    t.societes_associees = session.query(Societe).filter(Societe.id.in_(checked_soc_ids)).all()

                t.type_achat_defaut = (
                    self._type_achat_defaut_combo.currentData()
                    if hasattr(self, "_type_achat_defaut_combo")
                    else None
                )

                tva_taux = self._tva_taux_combo.currentData()
                t.tva_defaut_taux = tva_taux
                t.tva_defaut_regime = (
                    self._tva_regime_combo.currentData()
                    if tva_taux is not None
                    else None
                )

                t.rs_applicable = self._chk_rs_applicable.isChecked()
                if t.rs_applicable:
                    rs_data = self._rs_taux_combo.currentData()
                    if isinstance(rs_data, dict):
                        t.rs_defaut_taux = rs_data.get("taux", 0.01)
                        t.rs_defaut_code = rs_data.get("code", 29)
                    else:
                        t.rs_defaut_taux = 0.01
                        t.rs_defaut_code = 29
                else:
                    t.rs_defaut_taux = None
                    t.rs_defaut_code = None

                # Champs spécifiques Paie & IRPP (Salarié)
                if is_salarie and hasattr(self, "_ed_mat_cnss"):
                    emp_soc_id = self._cb_sal_societe.currentData() if hasattr(self, "_cb_sal_societe") else None
                    if emp_soc_id is None:
                        emp_soc_id = t.societe_id or self.societe_id
                    is_sal_actif = self._chk_sal_actif.isChecked()
                    t.salarie_societe_id = emp_soc_id
                    # Si disponibilité limitée à des dossiers, s'assurer que la société employeur y figure
                    if emp_soc_id is not None and not self._rb_dispo_global.isChecked():
                        from models import Societe
                        emp_soc_obj = session.get(Societe, emp_soc_id)
                        if emp_soc_obj is not None and emp_soc_obj not in t.societes_associees:
                            t.societes_associees.append(emp_soc_obj)
                    from utils_math import format_matricule_cnss
                    t.matricule_cnss = format_matricule_cnss(self._ed_mat_cnss.text()) or None
                    t.poste_salarie = self._ed_poste_sal.text().strip() or None
                    if hasattr(self, "_ed_cat_sal"):
                        t.categorie_salarie = self._ed_cat_sal.text().strip() or None
                    if hasattr(self, "_ed_ech_sal"):
                        t.echelon_salarie = self._ed_ech_sal.text().strip() or None
                    for _sp_m in (
                        self._sp_sal_base,
                        self._sp_prime_transport,
                        self._sp_prime_presence,
                        self._sp_prime_rendement,
                        self._sp_prime_anciennete,
                        self._sp_autres_primes,
                    ):
                        _sp_m.interpretText()
                    if hasattr(self, "_cb_mode_remun"):
                        t.mode_remuneration = str(self._cb_mode_remun.currentData() or "MENSUEL")
                    t.salaire_base = round(float(self._sp_sal_base.value()), 3)
                    t.prime_transport = round(float(self._sp_prime_transport.value()), 3)
                    t.prime_presence = round(float(self._sp_prime_presence.value()), 3)
                    t.prime_rendement = round(float(self._sp_prime_rendement.value()), 3)
                    t.prime_anciennete = round(float(self._sp_prime_anciennete.value()), 3)
                    t.autres_primes = round(float(self._sp_autres_primes.value()), 3)
                    if self._chk_has_entree.isChecked():
                        qd_e = self._date_entree_edit.date()
                        t.date_entree = date(qd_e.year(), qd_e.month(), qd_e.day())
                    else:
                        t.date_entree = None
                    t.salarie_actif = is_sal_actif
                    if t.salarie_actif:
                        t.date_sortie = None
                    else:
                        qd_s = self._date_sortie_edit.date()
                        t.date_sortie = date(qd_s.year(), qd_s.month(), qd_s.day())
                    t.chef_famille = self._chk_chef_famille.isChecked()
                    t.nb_enfants_charge = self._sp_enf_charge.value()
                    t.nb_enfants_etudiants = self._sp_enf_etud.value()
                    t.nb_enfants_handicapes = self._sp_enf_hand.value()
                    t.parents_charge = self._sp_parents_charge.value()
                    t.autres_deductions_irpp = round(self._sp_autres_ded_irpp.value(), 3)
                elif not is_salarie:
                    t.salarie_societe_id = None

                session.commit()
                session.refresh(t)
                if is_salarie and getattr(t, "id", None) is not None:
                    try:
                        from config_manager import get_primes_salarie, save_primes_salarie
                        tid_sv = int(t.id)
                        if self._sal_primes_detail is not None:
                            save_primes_salarie(tid_sv, self._sal_primes_detail)
                            self._sal_primes_detail = None
                        else:
                            # Si l'utilisateur a modifié directement les spinboxes de la fiche,
                            # synchroniser le détail enregistré dans config_manager pour éviter un retour à l'ancien montant
                            existing_pr = get_primes_salarie(tid_sv)
                            if existing_pr:
                                rub_targets = {
                                    "prime_transport": round(float(t.prime_transport or 0.0), 3),
                                    "prime_presence": round(float(t.prime_presence or 0.0), 3),
                                    "prime_rendement": round(float(t.prime_rendement or 0.0), 3),
                                    "prime_anciennete": round(float(t.prime_anciennete or 0.0), 3),
                                    "autres_primes": round(float(t.autres_primes or 0.0), 3),
                                }
                                changed_pr = False
                                new_pr_list: list[dict] = []
                                by_rub: dict[str, list[dict]] = {}
                                for item_p in existing_pr:
                                    r_k = str(item_p.get("rubrique", "autres_primes")).strip()
                                    by_rub.setdefault(r_k, []).append(dict(item_p))
                                for r_k, items_r in by_rub.items():
                                    if r_k not in rub_targets:
                                        new_pr_list.extend(items_r)
                                        continue
                                    target_v = rub_targets[r_k]
                                    cur_sum = round(sum(float(x.get("montant", 0.0) or 0.0) for x in items_r), 3)
                                    if abs(cur_sum - target_v) >= 0.001:
                                        changed_pr = True
                                        if target_v <= 0.0:
                                            continue
                                        if len(items_r) == 1:
                                            items_r[0]["montant"] = target_v
                                        elif cur_sum > 0.0:
                                            ratio_r = target_v / cur_sum
                                            rem = target_v
                                            for idx_r, x_r in enumerate(items_r):
                                                if idx_r < len(items_r) - 1:
                                                    nv = round(float(x_r.get("montant", 0.0) or 0.0) * ratio_r, 3)
                                                    x_r["montant"] = nv
                                                    rem = round(rem - nv, 3)
                                                else:
                                                    x_r["montant"] = max(0.0, rem)
                                        else:
                                            items_r[0]["montant"] = target_v
                                    new_pr_list.extend(items_r)
                                # Ajouter les nouvelles rubriques saisies dans les spinboxes qui n'existaient pas encore dans paie_config
                                _rub_defaults = {
                                    "prime_transport": ("TRANSPORT", "Indemnité de Transport", "JOURS_TRAVAILLES_SEULEMENT"),
                                    "prime_presence": ("PRESENCE", "Prime de Présence", "JOURS_TRAVAILLES_SEULEMENT"),
                                    "prime_rendement": ("RENDEMENT", "Prime de Rendement", "PRORATA_PAYE"),
                                    "prime_anciennete": ("ANCIENNETE", "Prime d'Ancienneté", "PRORATA_PAYE"),
                                    "autres_primes": ("AUTRES", "Autres Primes", "PRORATA_PAYE"),
                                }
                                for r_k, target_v in rub_targets.items():
                                    if r_k not in by_rub and target_v > 0.0:
                                        c_def, l_def, m_def = _rub_defaults[r_k]
                                        new_pr_list.append({
                                            "code": c_def,
                                            "libelle": l_def,
                                            "rubrique": r_k,
                                            "montant": target_v,
                                            "mode_calcul": m_def,
                                            "soumis_cnss": True,
                                            "soumis_irpp": True,
                                        })
                                        changed_pr = True
                                if changed_pr:
                                    save_primes_salarie(tid_sv, new_pr_list)
                    except Exception:
                        pass
                self.created_tiers = t

            self._snapshot = self._take_snapshot()
            self._update_navigation_ui()
            return True
        except Exception as e:
            styled_critical(self, "Erreur", str(e))
            return False

    @Slot()
    def _save(self):
        if self._save_data():
            self.accept()

    @Slot()
    def _delete_current_tiers(self):
        """Supprime le tiers affiché s'il n'a ni factures ni contrat de location."""
        if not self.is_editing or not self.tiers_id:
            return

        nom = self._fields.get("nom").text().strip() if "nom" in self._fields else "ce tiers"

        can_del, reason, counts = self.db_manager.check_tiers_deletable(self.tiers_id)
        if not can_del:
            styled_warning(
                self,
                "Suppression impossible",
                f"Le tiers « {nom} » ne peut pas être supprimé car des factures (clients ou fournisseurs) ou contrats y sont rattachés :\n\n{reason}"
            )
            return

        reply = QMessageBox.question(
            self,
            "Confirmation de suppression",
            f"Voulez-vous vraiment supprimer définitivement le tiers « {nom} » (ID: {self.tiers_id}) ?\n\nCette action est irréversible.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                deleted_id = self.tiers_id
                self.db_manager.delete_tiers(deleted_id)
                self.deleted_tiers_id = deleted_id
                styled_info(self, "Suppression réussie", f"Le tiers « {nom} » a été supprimé avec succès.")
                self.accept()
            except Exception as e:
                styled_critical(self, "Erreur de suppression", f"Impossible de supprimer le tiers : {e}")