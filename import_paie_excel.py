# -*- coding: utf-8 -*-
# import_paie_excel.py
"""
Importateur Excel de Paie (format PolyPaye) :
  - Feuille « Liste des Salariés » -> création / mise à jour des Tiers Salariés (PP)
  - Feuille « Journal Détaillé »   -> création / mise à jour des PaieMensuelle par mois/année
    (avec pointage, primes, brut, CNSS salariale/patronale, imposable, IRPP, CSS, Net)
    et synchronisation vers les déclarations mensuelles nouvellement créées.
"""
from __future__ import annotations

import logging
import os
import unicodedata
from datetime import date, datetime
from typing import Any, Optional

logger = logging.getLogger(__name__)


def _norm_hdr(val: Any) -> str:
    """Normalise un en-tête de colonne Excel (minuscules, sans accents, espaces simples)."""
    s = str(val or "").strip().lower()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return " ".join(s.split())


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace("\u202f", "").replace("\xa0", "").replace(" ", "").replace(",", ".")
    if not s or s.startswith("="):
        return default
    try:
        return float(s)
    except ValueError:
        return default


def _to_int(val: Any, default: int = 0) -> int:
    try:
        return round(_to_float(val, float(default)))
    except (TypeError, ValueError):
        return default


def _to_date(val: Any) -> Optional[date]:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def _clean_cin(val: Any) -> Optional[str]:
    digits = "".join(ch for ch in str(val or "") if ch.isdigit())
    if not digits or set(digits) == {"0"}:
        return None
    if len(digits) < 8:
        digits = digits.zfill(8)
    return digits[:8]


def _cnss_digits(val: Any) -> str:
    digits = "".join(ch for ch in str(val or "") if ch.isdigit())
    return "" if (not digits or set(digits) == {"0"}) else digits


def _clean_cnss(val: Any) -> Optional[str]:
    s = str(val or "").strip()
    digits = _cnss_digits(s)
    if not digits:
        return None
    if len(digits) == 10:
        return f"{digits[:8]}-{digits[8:]}"
    return s[:30]


def _norm_nom(val: Any) -> str:
    s = _norm_hdr(val)
    return " ".join(s.split())


def _find_header_row(ws, required_tokens: tuple[str, ...], max_scan: int = 12) -> tuple[int, dict[str, int]]:
    """Trouve la ligne d'en-tête contenant les mots-clés requis et retourne (row_idx_0based, {norm_hdr: col_idx})."""
    for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
        if r_idx >= max_scan:
            break
        hdrs = {_norm_hdr(c): i for i, c in enumerate(row) if c is not None and str(c).strip()}
        joined = " | ".join(hdrs.keys())
        if all(tok in joined for tok in required_tokens):
            return r_idx, hdrs
    return -1, {}


def _col_idx(hdrs: dict[str, int], *patterns: str) -> Optional[int]:
    """Retourne l'indice de la première colonne dont l'en-tête normalisé matche un motif."""
    for pat in patterns:
        if pat in hdrs:
            return hdrs[pat]
    for pat in patterns:
        for h, idx in hdrs.items():
            if pat in h:
                return idx
    return None


def _cell(row: tuple, idx: Optional[int]) -> Any:
    if idx is None or idx < 0 or idx >= len(row):
        return None
    return row[idx]


def _find_or_create_salarie(
    session,
    societe_id: int,
    nom_complet: str,
    cin: Optional[str] = None,
    mat_cnss: Optional[str] = None,
    extra: Optional[dict[str, Any]] = None,
) -> tuple[Any, bool]:
    """Trouve ou crée un Tiers Salarié (PP) pour la société. Retourne (tiers_obj, created)."""
    from sqlalchemy import and_, or_
    from models import Tiers, TypeTiers, tiers_role_filter

    nom_clean = " ".join((nom_complet or "").split()).strip()
    existing = None

    if cin:
        existing = session.query(Tiers).filter(
            Tiers.cin == cin,
            or_(
                Tiers.salarie_societe_id == societe_id,
                and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == societe_id),
            ),
        ).first()
    if existing is None and mat_cnss:
        mat_dig = _cnss_digits(mat_cnss)
        existing = session.query(Tiers).filter(
            Tiers.matricule_cnss == mat_cnss,
            or_(
                Tiers.salarie_societe_id == societe_id,
                and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == societe_id),
            ),
        ).first()
        if existing is None and mat_dig:
            cands_cnss = session.query(Tiers).filter(
                Tiers.matricule_cnss.isnot(None),
                or_(
                    Tiers.salarie_societe_id == societe_id,
                    and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == societe_id),
                ),
            ).all()
            for cand in cands_cnss:
                if _cnss_digits(cand.matricule_cnss) == mat_dig:
                    existing = cand
                    break
    if existing is None and nom_clean:
        existing = session.query(Tiers).filter(
            tiers_role_filter(TypeTiers.SALARIE),
            Tiers.nom.ilike(nom_clean),
            or_(
                Tiers.salarie_societe_id == societe_id,
                and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == societe_id),
            ),
        ).first()
    # Appariement par préfixe unique (ex: 'EL BASSET FAJRA' -> 'EL BASSET FAJRA BT AHMED')
    if existing is None and nom_clean and len(nom_clean) >= 8:
        cands = session.query(Tiers).filter(
            tiers_role_filter(TypeTiers.SALARIE),
            Tiers.nom.ilike(f"{nom_clean} %"),
            or_(
                Tiers.salarie_societe_id == societe_id,
                and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == societe_id),
            ),
        ).all()
        if len(cands) == 1:
            existing = cands[0]

    # Recherche inter-sociétés par CIN ou N° CNSS (cas d'un salarié qui change de société : évite tout doublon)
    from_other_soc = False
    if existing is None and cin:
        existing = session.query(Tiers).filter(Tiers.cin == cin).first()
        if existing is not None:
            from_other_soc = True
    if existing is None and mat_cnss:
        mat_dig = _cnss_digits(mat_cnss)
        existing = session.query(Tiers).filter(Tiers.matricule_cnss == mat_cnss).first()
        if existing is None and mat_dig:
            for cand in session.query(Tiers).filter(Tiers.matricule_cnss.isnot(None)).all():
                if _cnss_digits(cand.matricule_cnss) == mat_dig:
                    existing = cand
                    break
        if existing is not None:
            from_other_soc = True

    created = False
    if existing is None:
        existing = Tiers(
            societe_id=societe_id,
            salarie_societe_id=societe_id,
            type_tiers=TypeTiers.SALARIE,
            is_salarie=True,
            type_personne="PP",
            nom=nom_clean or "Salarié",
            cin=cin,
            matricule_cnss=mat_cnss,
            identifiant_fiscal=None,
            salarie_actif=True,
        )
        session.add(existing)
        created = True
    else:
        existing.is_salarie = True
        existing.type_personne = "PP"
        if getattr(existing, "salarie_societe_id", None) is None:
            existing.salarie_societe_id = societe_id
        elif from_other_soc:
            # Salarié muté dans une autre société : conserver l'association aux deux dossiers
            from models import Societe
            if existing.societe_id is not None:
                soc_new = session.get(Societe, societe_id)
                if soc_new is not None and soc_new not in existing.societes_associees:
                    existing.societes_associees.append(soc_new)
                soc_old = session.get(Societe, existing.societe_id)
                if soc_old is not None and soc_old not in existing.societes_associees:
                    existing.societes_associees.append(soc_old)
            if not extra or extra.get("salarie_actif", True) is not False:
                existing.salarie_societe_id = societe_id
        if cin and not existing.cin:
            existing.cin = cin
        if mat_cnss and not existing.matricule_cnss:
            existing.matricule_cnss = mat_cnss

    if extra:
        for k, v in extra.items():
            if v is not None:
                setattr(existing, k, v)

    session.flush()
    return existing, created


def importer_liste_salaries_excel(session, societe_id: int, filepath: str) -> dict[str, Any]:
    """Importe la feuille « Liste des Salariés » d'un fichier PolyPaye vers `Tiers`."""
    import openpyxl

    wb = openpyxl.load_workbook(filepath, data_only=True, read_only=True)
    try:
        ws = wb["Liste des Salariés"]
        hdr_row_idx, hdrs = _find_header_row(ws, ("nom", "prenom"))
        if hdr_row_idx < 0:
            raise ValueError("En-tête introuvable dans « Liste des Salariés ».")

        i_nom = _col_idx(hdrs, "nom")
        i_pre = _col_idx(hdrs, "prenom")
        i_dn = _col_idx(hdrs, "date naissance")
        i_chef = _col_idx(hdrs, "chef famille")
        i_enf = _col_idx(hdrs, "nbr enfants", "enfants")
        i_cin = _col_idx(hdrs, "n° cin", "cin")
        i_adr = _col_idx(hdrs, "adresse")
        i_ville = _col_idx(hdrs, "ville")
        i_tel = _col_idx(hdrs, "telephone")
        i_qual = _col_idx(hdrs, "qualification")
        i_emb = _col_idx(hdrs, "date embauche")
        i_sort = _col_idx(hdrs, "date sortie")
        i_stat = _col_idx(hdrs, "statut")
        i_base = _col_idx(hdrs, "salaire de base")
        i_banque = _col_idx(hdrs, "banque")
        i_rib = _col_idx(hdrs, "n° rib", "rib")
        i_cnss = _col_idx(hdrs, "n° cnss", "cnss")

        crees = maj = 0
        for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
            if r_idx <= hdr_row_idx:
                continue
            nom = str(_cell(row, i_nom) or "").strip()
            pre = str(_cell(row, i_pre) or "").strip()
            nom_complet = f"{nom} {pre}".strip()
            if not nom_complet:
                continue

            cin = _clean_cin(_cell(row, i_cin))
            mat_cnss = _clean_cnss(_cell(row, i_cnss))
            chef_raw = str(_cell(row, i_chef) or "").strip().lower()
            chef = chef_raw in ("oui", "o", "1", "true", "yes")
            nb_enf = _to_int(_cell(row, i_enf), 0)
            if nb_enf < 0 or nb_enf > 15:
                nb_enf = 0  # Protège contre les valeurs corrompues PolyPaye (ex: 33554432)

            adr = str(_cell(row, i_adr) or "").strip()
            ville = str(_cell(row, i_ville) or "").strip()
            if ville and ville.lower() not in adr.lower():
                adr = f"{adr}, {ville}".strip(", ")

            statut_raw = str(_cell(row, i_stat) or "").strip().lower()
            d_sortie = _to_date(_cell(row, i_sort))
            actif = False if ("sorti" in statut_raw or "inactif" in statut_raw) else True

            base_val = round(max(0.0, _to_float(_cell(row, i_base), 0.0)), 3)
            extra = {
                "date_naissance": _to_date(_cell(row, i_dn)),
                "chef_famille": chef,
                "nb_enfants_charge": nb_enf,
                "adresse": adr or None,
                "telephone": str(_cell(row, i_tel) or "").strip()[:20] or None,
                "poste_salarie": str(_cell(row, i_qual) or "").strip()[:100] or None,
                "date_entree": _to_date(_cell(row, i_emb)),
                "date_sortie": d_sortie,
                "salarie_actif": actif,
                "salaire_base": base_val if base_val > 0 else None,
                "banque_beneficiaire": str(_cell(row, i_banque) or "").strip()[:120] or None,
                "rib": str(_cell(row, i_rib) or "").strip()[:64] or None,
            }
            _, created = _find_or_create_salarie(
                session, societe_id, nom_complet, cin=cin, mat_cnss=mat_cnss, extra=extra
            )
            if created:
                crees += 1
            else:
                maj += 1

        return {
            "fichier": os.path.basename(filepath),
            "type": "Liste Salariés",
            "salaries_crees": crees,
            "salaries_maj": maj,
            "bulletins_importes": 0,
            "mois_touches": 0,
        }
    finally:
        wb.close()


def importer_journal_paie_excel(
    session,
    societe_id: int,
    filepath: str,
    sync_new_declarations: bool = True,
    filtre_annee: Optional[int] = None,
    filtre_mois: Optional[int] = None,
) -> dict[str, Any]:
    """Importe la feuille « Journal Détaillé » d'un fichier PolyPaye vers `PaieMensuelle`
    (et crée les `DeclarationMensuelle` / `Tiers` manquants si besoin)."""
    import openpyxl
    from models import DeclarationMensuelle, PaieMensuelle, RetenueSource
    from paie_dialog_qt import synchroniser_paie_vers_declaration

    wb = openpyxl.load_workbook(filepath, data_only=True, read_only=True)
    try:
        ws = wb["Journal Détaillé"]
        hdr_row_idx, hdrs = _find_header_row(ws, ("annee", "mois", "nom"))
        if hdr_row_idx < 0:
            raise ValueError("En-tête introuvable dans « Journal Détaillé ».")

        i_an = _col_idx(hdrs, "annee")
        i_mo = _col_idx(hdrs, "mois")
        i_nom = _col_idx(hdrs, "nom")
        i_pre = _col_idx(hdrs, "prenom")
        i_qual = _col_idx(hdrs, "qualification")
        i_enf = _col_idx(hdrs, "nbr enfants", "enfants")
        i_jtrav = _col_idx(hdrs, "jrs trav.", "trav. (jrs/hrs)", "trav.")
        i_jfer = _col_idx(hdrs, "jrs feries")
        i_jcong = _col_idx(hdrs, "jrs conges")
        i_hsup = _col_idx(hdrs, "h. sup")
        i_sbase = _col_idx(hdrs, "salaire base")
        i_rtrav = _col_idx(hdrs, "remun. jrs trav.", "remun. travail")
        i_rfer = _col_idx(hdrs, "remun. jrs feries")
        i_rcong = _col_idx(hdrs, "remun. jrs conges")
        i_acc = _col_idx(hdrs, "accident travail")
        i_sspr = _col_idx(hdrs, "salaire sans primes")
        i_icp = _col_idx(hdrs, "icp - cp", "icp - ip", "icp")
        i_ppres = _col_idx(hdrs, "prime presence")
        i_ptrans = _col_idx(hdrs, "prime transport")
        i_pcais = _col_idx(hdrs, "prime caisse")
        i_pnuit = _col_idx(hdrs, "prime de nuit")
        i_mhsup = _col_idx(hdrs, "heures sup.")
        i_ess = _col_idx(hdrs, "avantage essence")
        i_ind = _col_idx(hdrs, "indemn. conge")
        i_rapp = _col_idx(hdrs, "rappel augm.", "rappels salaire", "rappel")
        i_brut = _col_idx(hdrs, "salaire brut")
        i_cnss_s = _col_idx(hdrs, "cnss salarie")
        i_imp = _col_idx(hdrs, "salaire imposable")
        i_irpp = _col_idx(hdrs, "irpp", "i.r.p.p", "retenue irpp", "rs irpp", "r.s", "retenue a la source", "impot")
        i_css = _col_idx(hdrs, "css", "c.s.s", "contrib. sociale", "contribution sociale", "solidarite")
        i_arr_p = _col_idx(hdrs, "arrondi prec.")
        i_arr_n = _col_idx(hdrs, "arrondi nouv.")
        i_net = _col_idx(hdrs, "net a payer")
        i_cnss_p = _col_idx(hdrs, "cnss patronale")
        i_mat_cnss = _col_idx(hdrs, "n° cnss")

        # Cache des déclarations existantes (annee, mois) -> (decl_id, was_new)
        decl_cache: dict[tuple[int, int], tuple[int, bool]] = {}
        for d in session.query(DeclarationMensuelle).filter_by(societe_id=societe_id).all():
            decl_cache[(int(d.annee), int(d.mois))] = (int(d.id), False)

        # Identifier les mois déjà clôturés afin de ne jamais les modifier lors de l'import
        closed_decl_ids: set[int] = {
            int(did)
            for (did,) in session.query(PaieMensuelle.declaration_id)
            .filter(
                PaieMensuelle.societe_id == societe_id,
                PaieMensuelle.est_cloturee == True,  # noqa: E712
            )
            .distinct()
            .all()
            if did is not None
        }
        # Protéger aussi toute déclaration déjà VALIDEE, PAYEE ou ANNULEE
        from models import StatutDeclaration as _SD_imp
        for (did_lock,) in (
            session.query(DeclarationMensuelle.id)
            .filter(
                DeclarationMensuelle.societe_id == societe_id,
                DeclarationMensuelle.statut.in_([_SD_imp.VALIDEE, _SD_imp.PAYEE, _SD_imp.ANNULEE]),
            )
            .all()
        ):
            if did_lock is not None:
                closed_decl_ids.add(int(did_lock))

        # Cache des salariés existants en mémoire pour éviter les requêtes répétées sur 2000 lignes
        sal_cache: dict[str, Any] = {}
        salaries_crees = 0
        bulletins_importes = 0
        mois_clotures_ignores: set[tuple[int, int]] = set()
        decls_to_sync: set[int] = set()
        mois_touches: set[tuple[int, int]] = set()

        for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
            if r_idx <= hdr_row_idx:
                continue
            an = _to_int(_cell(row, i_an), 0)
            mo = _to_int(_cell(row, i_mo), 0)
            if an < 2000 or an > 2100 or mo < 1 or mo > 12:
                continue
            if filtre_annee is not None and an != filtre_annee:
                continue
            if filtre_mois is not None and mo != filtre_mois:
                continue

            nom = str(_cell(row, i_nom) or "").strip()
            pre = str(_cell(row, i_pre) or "").strip()
            nom_complet = f"{nom} {pre}".strip()
            if not nom_complet:
                continue

            mat_cnss = _clean_cnss(_cell(row, i_mat_cnss))
            nb_enf = _to_int(_cell(row, i_enf), 0)
            if nb_enf < 0 or nb_enf > 15:
                nb_enf = 0

            # Salarié (Tiers)
            s_key = (mat_cnss or nom_complet.lower())
            tiers_obj = sal_cache.get(s_key)
            if tiers_obj is None:
                sbase_ref = round(max(0.0, _to_float(_cell(row, i_sbase), 0.0)), 3)
                extra_s = {
                    "poste_salarie": str(_cell(row, i_qual) or "").strip()[:100] or None,
                }
                tiers_obj, created = _find_or_create_salarie(
                    session, societe_id, nom_complet, cin=None, mat_cnss=mat_cnss, extra=extra_s
                )
                if created:
                    salaries_crees += 1
                    if sbase_ref > 0 and not getattr(tiers_obj, "salaire_base", None):
                        tiers_obj.salaire_base = sbase_ref
                sal_cache[s_key] = tiers_obj

            # Déclaration mensuelle
            if (an, mo) not in decl_cache:
                from models import StatutDeclaration
                new_d = DeclarationMensuelle(
                    societe_id=societe_id,
                    mois=mo,
                    annee=an,
                    statut=StatutDeclaration.BROUILLON,
                )
                session.add(new_d)
                session.flush()
                new_d_id: Any = getattr(new_d, "id")
                decl_cache[(an, mo)] = (int(new_d_id), True)
            decl_id, was_new = decl_cache[(an, mo)]
            if decl_id in closed_decl_ids:
                mois_clotures_ignores.add((an, mo))
                continue
            mois_touches.add((an, mo))

            # Pointage
            j_trav_raw = _to_float(_cell(row, i_jtrav), 26.0)
            # Si > 31 (saisi en heures dans PolyPaye), convertir en jours (8h/jour)
            j_trav = round(j_trav_raw / 8.0, 2) if j_trav_raw > 31.0 else round(j_trav_raw, 2)
            j_fer = round(_to_float(_cell(row, i_jfer), 0.0), 2)
            j_cong = round(_to_float(_cell(row, i_jcong), 0.0), 2)
            h_sup = round(_to_float(_cell(row, i_hsup), 0.0), 2)

            # Rémunération (gère les formules Excel non cachées en recalculant proprement)
            s_base = round(_to_float(_cell(row, i_sbase), 0.0), 3)
            r_trav = round(_to_float(_cell(row, i_rtrav), 0.0), 3)
            r_fer = round(_to_float(_cell(row, i_rfer), 0.0), 3)
            r_cong = round(_to_float(_cell(row, i_rcong), 0.0), 3)
            r_acc = round(_to_float(_cell(row, i_acc), 0.0), 3)
            s_sans_pr = _to_float(_cell(row, i_sspr), -1.0)
            if s_sans_pr < 0.0:
                s_sans_pr = round(r_trav + r_fer + r_cong + r_acc, 3)
                if s_sans_pr == 0.0 and s_base > 0.0:
                    # Si s_base est un taux horaire (pointage en heures > 31), multiplier par les heures
                    if j_trav_raw > 31.0 and s_base < 100.0:
                        s_sans_pr = round(s_base * j_trav_raw, 3)
                    else:
                        s_sans_pr = s_base

            p_pres = round(_to_float(_cell(row, i_ppres), 0.0), 3)
            p_trans = round(_to_float(_cell(row, i_ptrans), 0.0), 3)
            m_hsup = round(_to_float(_cell(row, i_mhsup), 0.0), 3)
            # Ne pas inclure m_hsup dans p_autres (montant_heures_sup est stocké dans sa propre colonne)
            p_autres = round(
                _to_float(_cell(row, i_icp), 0.0)
                + _to_float(_cell(row, i_pcais), 0.0)
                + _to_float(_cell(row, i_pnuit), 0.0)
                + _to_float(_cell(row, i_ess), 0.0)
                + _to_float(_cell(row, i_ind), 0.0)
                + _to_float(_cell(row, i_rapp), 0.0),
                3,
            )

            brut_raw = _to_float(_cell(row, i_brut), -1.0)
            brut_from_fallback = brut_raw < 0.0
            if brut_from_fallback:
                brut_val = round(s_sans_pr + p_pres + p_trans + p_autres + m_hsup, 3)
            else:
                brut_val = round(brut_raw, 3)

            cnss_s = round(_to_float(_cell(row, i_cnss_s), 0.0), 3)
            cnss_p = round(_to_float(_cell(row, i_cnss_p), 0.0), 3)

            # Garde-fou formules Excel non cachées : si brut_val est absent ou incohérent
            # avec la CNSS salarié, reconstituer le brut depuis CNSS.
            brut_reconstruit = False
            if cnss_s > 0.0:
                ref_rate = 0.0968
                if cnss_p > 0.0:
                    ratio_cnss = cnss_p / cnss_s
                    if abs(ratio_cnss - (16.57 / 9.18)) < 0.03:
                        ref_rate = 0.0918
                    elif abs(ratio_cnss - (17.07 / 9.68)) < 0.03:
                        ref_rate = 0.0968
                incoherent_extreme = (brut_val <= 0.0 or (cnss_s / brut_val) > 0.15 or (cnss_s / brut_val) < 0.05)
                incoherent_fallback = (brut_from_fallback and brut_val > 0.0 and abs((cnss_s / brut_val) - ref_rate) > 0.003)
                if incoherent_extreme or incoherent_fallback:
                    brut_val = round(cnss_s / ref_rate, 3)
                    brut_reconstruit = True

            imp_val = _to_float(_cell(row, i_imp), -1.0)
            if imp_val < 0.0 or (brut_reconstruit and imp_val <= 0.0):
                imp_val = round(max(0.0, brut_val - cnss_s), 3)
            else:
                imp_val = round(imp_val, 3)

            irpp_v = round(_to_float(_cell(row, i_irpp), 0.0), 3)
            css_v = round(_to_float(_cell(row, i_css), 0.0), 3)
            arr_p = _to_float(_cell(row, i_arr_p), 0.0)
            arr_n = _to_float(_cell(row, i_arr_n), 0.0)
            net_val = _to_float(_cell(row, i_net), -1.0)
            if net_val < 0.0 or (brut_reconstruit and net_val <= 0.0):
                net_val = round(max(0.0, imp_val - irpp_v - css_v - arr_p + arr_n), 3)
            else:
                net_val = round(net_val, 3)

            taux_s = round((cnss_s / brut_val) * 100.0, 2) if brut_val > 0 and cnss_s > 0 else 9.68
            taux_p = round((cnss_p / brut_val) * 100.0, 2) if brut_val > 0 and cnss_p > 0 else 17.07

            # Upsert idempotent et anti-doublon par (declaration_id, tiers_id / CIN / CNSS / nom ou préfixe)
            tiers_cin = _clean_cin(getattr(tiers_obj, "cin", None))
            tiers_cnss = _clean_cnss(mat_cnss or getattr(tiers_obj, "matricule_cnss", None))
            tiers_cnss_dig = _cnss_digits(tiers_cnss)
            nom_norm = _norm_nom(nom_complet)
            tiers_nom_norm = _norm_nom(getattr(tiers_obj, "nom", None))

            all_decl_rows = session.query(PaieMensuelle).filter(
                PaieMensuelle.declaration_id == decl_id,
            ).order_by(PaieMensuelle.id.asc()).all()

            matched_rows = []
            for p_cand in all_decl_rows:
                if (getattr(p_cand, "type_paie", None) or "MENSUEL") != "MENSUEL":
                    continue
                same = False
                if tiers_obj.id is not None and p_cand.tiers_id == tiers_obj.id:
                    same = True
                elif tiers_cin and _clean_cin(p_cand.cin) == tiers_cin:
                    same = True
                elif tiers_cnss_dig and _cnss_digits(p_cand.matricule_cnss) == tiers_cnss_dig:
                    same = True
                else:
                    cand_nom_norm = _norm_nom(p_cand.salarie_nom)
                    if cand_nom_norm and (
                        cand_nom_norm == nom_norm
                        or (tiers_nom_norm and cand_nom_norm == tiers_nom_norm)
                        or (len(nom_norm) >= 8 and cand_nom_norm.startswith(nom_norm + " "))
                        or (len(cand_nom_norm) >= 8 and nom_norm.startswith(cand_nom_norm + " "))
                    ):
                        same = True
                if same:
                    matched_rows.append(p_cand)

            existing_p = matched_rows[0] if matched_rows else None
            # Supprimer les éventuels doublons déjà présents pour ce salarié sur ce mois
            for dup_p in matched_rows[1:]:
                session.delete(dup_p)

            fields = {
                "tiers_id": tiers_obj.id,
                "salarie_nom": getattr(tiers_obj, "nom", None) or nom_complet,
                "cin": tiers_cin,
                "matricule_cnss": tiers_cnss,
                "salaire_base": s_base if s_base > 0 else s_sans_pr,
                "base_jours": 26.0,
                "jours_travailles": j_trav,
                "jours_feries": j_fer,
                "jours_conges": j_cong,
                "heures_sup": h_sup,
                "montant_heures_sup": m_hsup,
                "prime_transport": p_trans,
                "prime_presence": p_pres,
                "autres_primes": p_autres,
                "salaire_brut": brut_val,
                "taux_cnss": taux_s,
                "retenue_cnss": cnss_s,
                "taux_cnss_patronale": taux_p,
                "cnss_patronale": cnss_p,
                "salaire_imposable": imp_val,
                "rs_irpp": irpp_v,
                "css_salarie": css_v,
                "net_a_payer": net_val,
                "soumis_tfp": True,
                "soumis_foprolos": True,
                "chef_famille": bool(getattr(tiers_obj, "chef_famille", False)),
                "nb_enfants": nb_enf or int(getattr(tiers_obj, "nb_enfants_charge", 0) or 0),
            }
            if existing_p is None:
                session.add(PaieMensuelle(
                    declaration_id=decl_id,
                    societe_id=societe_id,
                    mois=mo,
                    annee=an,
                    **fields,
                ))
            else:
                for k, v in fields.items():
                    setattr(existing_p, k, v)
            session.flush()

            bulletins_importes += 1
            if sync_new_declarations and decl_id not in closed_decl_ids:
                decls_to_sync.add(decl_id)

        session.flush()
        for did in sorted(decls_to_sync):
            synchroniser_paie_vers_declaration(session, did)

        return {
            "fichier": os.path.basename(filepath),
            "type": "Journal de Paie",
            "salaries_crees": salaries_crees,
            "salaries_maj": 0,
            "bulletins_importes": bulletins_importes,
            "mois_touches": len(mois_touches),
            "mois_clotures_ignores": len(mois_clotures_ignores),
            "declarations_sync": len(decls_to_sync),
        }
    finally:
        wb.close()


def importer_fichier_paie_excel(
    session,
    societe_id: int,
    filepath: str,
    filtre_annee: Optional[int] = None,
    filtre_mois: Optional[int] = None,
) -> dict[str, Any]:
    """Détecte automatiquement le type de fichier PolyPaye (Liste Salariés ou Journal Détaillé) et l'importe.
    Si `filtre_annee` / `filtre_mois` sont fournis, seules les lignes du mois demandé sont importées."""
    import openpyxl

    wb = openpyxl.load_workbook(filepath, read_only=True)
    sheets = list(wb.sheetnames)
    wb.close()

    if "Liste des Salariés" in sheets:
        return importer_liste_salaries_excel(session, societe_id, filepath)
    if "Journal Détaillé" in sheets:
        return importer_journal_paie_excel(
            session,
            societe_id,
            filepath,
            filtre_annee=filtre_annee,
            filtre_mois=filtre_mois,
        )
    raise ValueError(
        f"Format Excel non reconnu ({os.path.basename(filepath)}) : "
        f"feuilles trouvées = {sheets}. Attendu : « Liste des Salariés » ou « Journal Détaillé »."
    )
def dedupliquer_paies_declaration(session, declaration_id: int) -> dict[str, int]:
    """Détecte et supprime les doublons de `PaieMensuelle` sur une déclaration non clôturée
    (ex. suite à une ancienne importation + une nouvelle importation).
    Conserve la ligne la plus récente / complète et resynchronise la déclaration."""
    from models import PaieMensuelle
    from paie_dialog_qt import synchroniser_paie_vers_declaration

    rows = (
        session.query(PaieMensuelle)
        .filter_by(declaration_id=declaration_id)
        .order_by(PaieMensuelle.id.asc())
        .all()
    )
    if not rows:
        return {"supprimes": 0, "restants": 0}
    if any(bool(getattr(r, "est_cloturee", False)) for r in rows):
        return {"supprimes": 0, "restants": len(rows)}

    # Grouper les lignes qui représentent le même salarié (même type_paie)
    groups: list[list[Any]] = []
    for r in rows:
        tp = getattr(r, "type_paie", None) or "MENSUEL"
        r_tid = getattr(r, "tiers_id", None)
        r_cin = _clean_cin(getattr(r, "cin", None))
        r_cnss = _cnss_digits(getattr(r, "matricule_cnss", None))
        r_nom = _norm_nom(getattr(r, "salarie_nom", None))

        placed = False
        for grp in groups:
            ref = grp[0]
            if (getattr(ref, "type_paie", None) or "MENSUEL") != tp:
                continue
            g_tid = getattr(ref, "tiers_id", None)
            g_cin = _clean_cin(getattr(ref, "cin", None))
            g_cnss = _cnss_digits(getattr(ref, "matricule_cnss", None))
            g_nom = _norm_nom(getattr(ref, "salarie_nom", None))

            same = False
            if r_tid is not None and g_tid is not None and r_tid == g_tid:
                same = True
            elif r_cin and g_cin and r_cin == g_cin:
                same = True
            elif r_cnss and g_cnss and r_cnss == g_cnss:
                same = True
            elif r_nom and g_nom and (
                r_nom == g_nom
                or (len(r_nom) >= 8 and g_nom.startswith(r_nom + " "))
                or (len(g_nom) >= 8 and r_nom.startswith(g_nom + " "))
            ):
                same = True
            if same:
                grp.append(r)
                placed = True
                break
        if not placed:
            groups.append([r])

    def _score_row(r: Any) -> tuple:
        has_irpp_css = 1 if (float(r.rs_irpp or 0.0) > 0.0 or float(r.css_salarie or 0.0) > 0.0) else 0
        has_brut = 1 if float(r.salaire_brut or 0.0) > 0.0 else 0
        has_cin = 1 if _clean_cin(getattr(r, "cin", None)) else 0
        has_cnss = 1 if _cnss_digits(getattr(r, "matricule_cnss", None)) else 0
        return (has_brut, has_irpp_css, has_cin + has_cnss, int(r.id or 0))

    supprimes = 0
    for grp in groups:
        if len(grp) <= 1:
            continue
        # Garder la ligne la plus complète / la plus récente (dernier import)
        grp_sorted = sorted(grp, key=_score_row, reverse=True)
        keep = grp_sorted[0]
        # Compléter CIN / N° CNSS / tiers_id sur la ligne conservée si manquant
        for dup in grp_sorted[1:]:
            if not keep.tiers_id and dup.tiers_id:
                keep.tiers_id = dup.tiers_id
            if not keep.cin and dup.cin:
                keep.cin = dup.cin
            if not keep.matricule_cnss and dup.matricule_cnss:
                keep.matricule_cnss = dup.matricule_cnss
            session.delete(dup)
            supprimes += 1

    if supprimes > 0:
        session.flush()
        synchroniser_paie_vers_declaration(session, declaration_id)

    return {"supprimes": supprimes, "restants": len(rows) - supprimes}
