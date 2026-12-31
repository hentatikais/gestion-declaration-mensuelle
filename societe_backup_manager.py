# -*- coding: utf-8 -*-
"""
societe_backup_manager.py
=========================
Gestionnaire de Sauvegarde Complète et Restauration d'une Société.

Fonctionnalités :
  1. Sauvegarde Complète (Export) :
     - Métadonnées de la société (table societes)
     - Paramètres comptables Sage 100 (achats, ventes, retenues)
     - Tiers rattachés (clients, fournisseurs, salariés)
     - Toutes les Déclarations Mensuelles de la société
     - Toutes les sous-tables fiscales :
       * TVA
       * TFP
       * FOPROLOS
       * Droit de Consommation
       * Autres Taxes CA (FODEC, etc.)
       * Timbre Fiscal
       * Taxes Municipales (TCL, etc.)
       * Retenues à la source & Détails (certificats TEJ)
     - Factures d'achat et Factures de vente
     - Historique de soumission TEJ (TejSubmissionLog)
     - Métadonnées d'export (date, version schéma, type de base source : SQLite / PostgreSQL)

  2. Restauration Complète (Import) :
     - Vérification de l'existence préalable de la société dans la base cible
     - Prise en compte de la nature de la base :
       * PostgreSQL : gestion fine des types natifs (DateTime), respect strict des séquences SERIAL
         (aucun conflit d'ID, réassignation dynamique des clés primaires et réassociation des clés étrangères)
       * SQLite : respect de l'intégrité référentielle (PRAGMA foreign_keys), ordre de suppression/insertion
       * Interopérabilité totale : permet de restaurer une sauvegarde SQLite vers PostgreSQL et vice-versa
     - Mode "Remplacer" (écrase déclarations/factures en préservant l'intégrité)
     - Mode "Copier" (crée une société distincte avec nouveau matricule/nom)
     - Mode "Nouveau" (création si inexistante)

  3. Dialogue Utilisateur PyQt/PySide :
     - Restauration interactive avec affichage détaillé (statistiques, comparaison base source vs cible,
       avertissement si la société existe déjà avec options Remplacer / Copier / Annuler).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, date
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, cast

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QGroupBox, QRadioButton, QButtonGroup, QLineEdit,
    QMessageBox, QScrollArea, QWidget, QFrame
)

from models import (
    Societe, DeclarationMensuelle, TVA, TFP, FOPROLOS, DroitConsommation,
    AutresTaxesCA, TimbreFiscal, TaxesMunicipales, RetenueSource,
    RetenueDetail, FactureAchat, FactureVente, Tiers, TejSubmissionLog,
    StatutDeclaration, tiers_societes
)
from theme_qt import COLORS
from msgbox_qt import styled_info, styled_warning, styled_critical

logger = logging.getLogger("societe_backup")
BACKUP_SCHEMA_VERSION = "2.1"


# ─────────────────────────────────────────────────────────────────────────────
# 1. UTILITAIRES DE SÉRIALISATION / DÉSÉRIALISATION
# ─────────────────────────────────────────────────────────────────────────────

def _serialize_val(val: Any) -> Any:
    """Convertit les types non sérialisables JSON (dates, Decimal, Enum) en types standard."""
    if val is None:
        return None
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    if isinstance(val, Decimal):
        return float(val)
    if isinstance(val, Enum):
        return val.name
    return val


def _deserialize_datetime(val: Any) -> Optional[datetime]:
    if not val:
        return None
    if isinstance(val, datetime):
        return val
    try:
        return datetime.fromisoformat(str(val))
    except Exception:
        return None


def _deserialize_date(val: Any) -> Optional[date]:
    if not val:
        return None
    if isinstance(val, date):
        return val
    if isinstance(val, datetime):
        return val.date()
    try:
        return date.fromisoformat(str(val)[:10])
    except Exception:
        return None


def _model_to_dict(obj: Any, exclude_cols: Tuple[str, ...] = ("id",)) -> Dict[str, Any]:
    """Sérialise un objet SQLAlchemy en dictionnaire sans les colonnes exclues."""
    if obj is None:
        return {}
    res = {}
    for col in obj.__table__.columns:
        if col.name not in exclude_cols:
            res[col.name] = _serialize_val(getattr(obj, col.name, None))
    return res


# ─────────────────────────────────────────────────────────────────────────────
# 2. EXPORTATION COMPLÈTE (SAUVEGARDE)
# ─────────────────────────────────────────────────────────────────────────────

def export_societe_complete(db_manager, societe_id: int, file_path: str) -> Dict[str, Any]:
    """
    Exporte une société et toutes ses données dans un fichier JSON portable.
    """
    session = db_manager.get_session()
    if session is None:
        raise RuntimeError("Impossible d'obtenir une session de base de données.")

    try:
        soc = session.query(Societe).filter_by(id=societe_id).first()
        if not soc:
            raise ValueError(f"Société introuvable (ID: {societe_id})")

        source_db_type = getattr(db_manager, "db_type", "sqlite")
        logger.info(f"Début sauvegarde complète société '{soc.raison_sociale}' (Base: {source_db_type})")

        # 1. Fiche société
        soc_data = _model_to_dict(soc, exclude_cols=("id", "grille_salaire_id"))
        soc_data["_orig_societe_id"] = societe_id
        if getattr(soc, "grille_salaire_id", None) is not None:
            soc_data["_orig_grille_salaire_id"] = soc.grille_salaire_id

        # 2. Paramètres Sage 100
        from config_manager import (
            get_sage100_vente_params, get_sage100_achat_params, get_sage100_rs_params
        )
        sage_params = {
            "vente": get_sage100_vente_params(societe_id),
            "achat": get_sage100_achat_params(societe_id),
            "rs": get_sage100_rs_params(societe_id),
        }

        # 3. Tiers rattachés (propriétaires ou associés)
        # On leur attribue un _backup_tier_id pour le remapping
        tiers_list = []
        tier_to_bkid: Dict[int, int] = {}
        all_tiers = session.query(Tiers).filter(
            (Tiers.societe_id == societe_id)
            | (Tiers.salarie_societe_id == societe_id)
            | (Tiers.societes_associees.any(id=societe_id))
        ).all()

        for idx, t in enumerate(all_tiers, start=1):
            tier_to_bkid[t.id] = idx
            td = _model_to_dict(t, exclude_cols=("id", "societe_id", "salarie_societe_id", "grille_salaire_id"))
            td["_backup_tier_id"] = idx
            if getattr(t, "salarie_societe_id", None) == societe_id:
                td["_is_salarie_of_soc"] = True
            if getattr(t, "grille_salaire_id", None) is not None:
                td["_orig_grille_salaire_id"] = t.grille_salaire_id
            tiers_list.append(td)

        # 4. Déclarations mensuelles et toute leur arborescence
        decls_list = []
        declarations = session.query(DeclarationMensuelle).filter_by(
            societe_id=societe_id
        ).order_by(DeclarationMensuelle.annee, DeclarationMensuelle.mois).all()

        nb_fa = 0
        nb_fv = 0
        nb_rs_det = 0
        nb_tej_logs = 0

        # Mappage local pour rapprocher factures, retenues, loyers et rectificatives
        fa_to_bkid: Dict[int, int] = {}
        fv_to_bkid: Dict[int, int] = {}
        rd_to_bkid: Dict[int, int] = {}
        decl_to_bkid: Dict[int, int] = {d.id: idx for idx, d in enumerate(declarations, start=1)}

        global_fa_idx = 1
        global_fv_idx = 1
        global_rd_idx = 1

        from models import (
            AugmentationLoyer,
            AugmentationSalariale,
            BaremePrimes,
            ChargeDiverse,
            CongeAbsence,
            ContratLocation,
            CpBanque,
            CpCompte,
            CpDocument,
            CpEchelonnement,
            DeclarationIrppIs,
            EcheanceLoyer,
            EtatResultatAnnuel,
            GrilleSalaire,
            GrilleSalaireLigne,
            GrilleSalaireVersion,
            Immobilisation,
            PaieMensuelle,
        )

        # Pré-indexation des contrats de location pour remapper RetenueDetail.contrat_location_id
        all_contrats = session.query(ContratLocation).filter_by(societe_id=societe_id).all()
        contrat_to_bkid: Dict[int, int] = {c.id: idx for idx, c in enumerate(all_contrats, start=1)}

        for d_idx, d in enumerate(declarations, start=1):
            decl_dict = _model_to_dict(
                d, exclude_cols=("id", "societe_id", "declaration_originale_id", "validee_par", "payee_par")
            )
            decl_dict["_backup_decl_id"] = d_idx
            if getattr(d, "declaration_originale_id", None) in decl_to_bkid:
                decl_dict["_backup_orig_decl_id"] = decl_to_bkid[d.declaration_originale_id]

            # Paie mensuelle rattachée à cette déclaration
            paies_d = session.query(PaieMensuelle).filter_by(declaration_id=d.id).all()
            paies_list = []
            for p_row in paies_d:
                pd_d = _model_to_dict(p_row, exclude_cols=("id", "declaration_id", "societe_id", "tiers_id"))
                if p_row.tiers_id in tier_to_bkid:
                    pd_d["_backup_tier_id"] = tier_to_bkid[p_row.tiers_id]
                paies_list.append(pd_d)
            decl_dict["paies_mensuelles"] = paies_list

            # Sous-tables 1-to-1
            decl_dict["tva"] = _model_to_dict(d.tva, exclude_cols=("id", "declaration_id")) if d.tva else None
            decl_dict["tfp"] = _model_to_dict(d.tfp, exclude_cols=("id", "declaration_id")) if d.tfp else None
            decl_dict["foprolos"] = _model_to_dict(d.foprolos, exclude_cols=("id", "declaration_id")) if d.foprolos else None
            decl_dict["droit_consommation"] = _model_to_dict(d.droit_consommation, exclude_cols=("id", "declaration_id")) if d.droit_consommation else None
            decl_dict["taxes_municipales"] = _model_to_dict(d.taxes_municipales, exclude_cols=("id", "declaration_id")) if d.taxes_municipales else None

            # Sous-tables 1-to-N
            decl_dict["autres_taxes_ca"] = [
                _model_to_dict(tx, exclude_cols=("id", "declaration_id"))
                for tx in (d.autres_taxes_ca or [])
            ]
            decl_dict["timbre_fiscal"] = [
                _model_to_dict(tf, exclude_cols=("id", "declaration_id"))
                for tf in (getattr(d, "timbre_fiscal", None) or session.query(TimbreFiscal).filter_by(declaration_id=d.id).all())
            ]

            # Retenues à la source et détails
            rs_list = []
            for rs in (d.retenue_source or []):
                rs_d = _model_to_dict(rs, exclude_cols=("id", "declaration_id"))
                details_list = []
                for det in (rs.details or []):
                    rd_d = _model_to_dict(
                        det,
                        exclude_cols=("id", "retenue_id", "declaration_id", "tiers_id", "facture_achat_id", "contrat_location_id"),
                    )
                    rd_d["_backup_rd_id"] = global_rd_idx
                    rd_to_bkid[det.id] = global_rd_idx
                    if det.tiers_id in tier_to_bkid:
                        rd_d["_backup_tier_id"] = tier_to_bkid[det.tiers_id]
                    if det.facture_achat_id:
                        rd_d["_orig_fa_id"] = det.facture_achat_id
                    if getattr(det, "contrat_location_id", None) in contrat_to_bkid:
                        rd_d["_backup_contrat_id"] = contrat_to_bkid[det.contrat_location_id]
                    details_list.append(rd_d)
                    global_rd_idx += 1
                    nb_rs_det += 1
                rs_d["details"] = details_list
                rs_list.append(rs_d)
            decl_dict["retenues_source"] = rs_list

            # Factures d'achat
            fa_list = []
            for fa in (d.factures_achat or []):
                fa_d = _model_to_dict(fa, exclude_cols=("id", "declaration_id", "societe_id", "fournisseur_tiers_id", "rapprochement_decl_id", "retenue_detail_id"))
                fa_d["_backup_fa_id"] = global_fa_idx
                fa_to_bkid[fa.id] = global_fa_idx
                if fa.fournisseur_tiers_id in tier_to_bkid:
                    fa_d["_backup_tier_id"] = tier_to_bkid[fa.fournisseur_tiers_id]
                if fa.retenue_detail_id:
                    fa_d["_orig_rd_id"] = fa.retenue_detail_id
                if getattr(fa, "rapprochement_decl_id", None) in decl_to_bkid:
                    fa_d["_backup_rapp_decl_id"] = decl_to_bkid[fa.rapprochement_decl_id]
                fa_list.append(fa_d)
                global_fa_idx += 1
                nb_fa += 1
            decl_dict["factures_achat"] = fa_list

            # Factures de vente
            fv_list = []
            for fv in (d.factures_vente or []):
                fv_d = _model_to_dict(fv, exclude_cols=("id", "declaration_id", "societe_id", "client_tiers_id"))
                fv_d["_backup_fv_id"] = global_fv_idx
                fv_to_bkid[fv.id] = global_fv_idx
                if fv.client_tiers_id in tier_to_bkid:
                    fv_d["_backup_tier_id"] = tier_to_bkid[fv.client_tiers_id]
                fv_list.append(fv_d)
                global_fv_idx += 1
                nb_fv += 1
            decl_dict["factures_vente"] = fv_list

            # TEJ logs
            tej_list = []
            for tl in (d.tej_submissions or []):
                tl_d = _model_to_dict(tl, exclude_cols=("id", "declaration_id", "societe_id"))
                tej_list.append(tl_d)
                nb_tej_logs += 1
            decl_dict["tej_submissions"] = tej_list

            decls_list.append(decl_dict)

        # Mettre à jour les références croisées FA <-> RD dans l'export
        for dec in decls_list:
            for fa_d in dec["factures_achat"]:
                orig_rd = fa_d.pop("_orig_rd_id", None)
                if orig_rd and orig_rd in rd_to_bkid:
                    fa_d["_backup_rd_id"] = rd_to_bkid[orig_rd]
            for rs_d in dec["retenues_source"]:
                for rd_d in rs_d["details"]:
                    orig_fa = rd_d.pop("_orig_fa_id", None)
                    if orig_fa and orig_fa in fa_to_bkid:
                        rd_d["_backup_fa_id"] = fa_to_bkid[orig_fa]

        # 5. Contrats de location (avec augmentations et échéances)
        contrats_list = []
        for c_idx, ct in enumerate(all_contrats, start=1):
            ct_d = _model_to_dict(ct, exclude_cols=("id", "societe_id", "bailleur_tiers_id"))
            ct_d["_backup_contrat_id"] = c_idx
            if ct.bailleur_tiers_id in tier_to_bkid:
                ct_d["_backup_tier_id"] = tier_to_bkid[ct.bailleur_tiers_id]
            ct_d["augmentations"] = [
                _model_to_dict(au, exclude_cols=("id", "contrat_id"))
                for au in session.query(AugmentationLoyer).filter_by(contrat_id=ct.id).all()
            ]
            ech_l = []
            for ec in session.query(EcheanceLoyer).filter_by(contrat_id=ct.id).all():
                ec_d = _model_to_dict(ec, exclude_cols=("id", "contrat_id", "societe_id", "facture_vente_id"))
                if ec.facture_vente_id in fv_to_bkid:
                    ec_d["_backup_fv_id"] = fv_to_bkid[ec.facture_vente_id]
                ech_l.append(ec_d)
            ct_d["echeances"] = ech_l
            contrats_list.append(ct_d)

        # 6. Fiscalité annuelle & comptabilité (IRPP/IS, État résultat, Immobilisations, Charges diverses)
        irpp_is_list = [
            _model_to_dict(r, exclude_cols=("id", "societe_id"))
            for r in session.query(DeclarationIrppIs).filter_by(societe_id=societe_id).all()
        ]
        etats_res_list = [
            _model_to_dict(r, exclude_cols=("id", "societe_id"))
            for r in session.query(EtatResultatAnnuel).filter_by(societe_id=societe_id).all()
        ]
        immos_list = []
        for im in session.query(Immobilisation).filter_by(societe_id=societe_id).all():
            im_d = _model_to_dict(im, exclude_cols=("id", "societe_id", "facture_achat_id"))
            if im.facture_achat_id in fa_to_bkid:
                im_d["_backup_fa_id"] = fa_to_bkid[im.facture_achat_id]
            immos_list.append(im_d)
        charges_div_list = [
            _model_to_dict(ch, exclude_cols=("id", "societe_id"))
            for ch in session.query(ChargeDiverse).filter_by(societe_id=societe_id).all()
        ]

        # 6b. Recouvrement & Contentieux (Dossiers + Documents)
        from models import DocumentRecouvrement, DossierRecouvrement
        recouvrement_list = []
        for dos in session.query(DossierRecouvrement).filter_by(societe_id=societe_id).all():
            dos_d = _model_to_dict(
                dos,
                exclude_cols=("id", "societe_id", "debiteur_tiers_id", "intervenant_tiers_id", "facture_vente_ids_json"),
            )
            if dos.debiteur_tiers_id in tier_to_bkid:
                dos_d["_backup_debiteur_tiers_id"] = tier_to_bkid[dos.debiteur_tiers_id]
            if dos.intervenant_tiers_id in tier_to_bkid:
                dos_d["_backup_intervenant_tiers_id"] = tier_to_bkid[dos.intervenant_tiers_id]
            try:
                raw_fv_ids = json.loads(dos.facture_vente_ids_json or "[]")
                if isinstance(raw_fv_ids, list):
                    dos_d["_backup_fv_ids"] = [fv_to_bkid[int(fid)] for fid in raw_fv_ids if int(fid) in fv_to_bkid]
            except Exception:
                pass
            dos_d["documents"] = [
                _model_to_dict(doc, exclude_cols=("id", "dossier_id", "societe_id"))
                for doc in session.query(DocumentRecouvrement).filter_by(dossier_id=dos.id).all()
            ]
            recouvrement_list.append(dos_d)

        # 7. RH : Grilles de salaires (lignes + versions), Barèmes primes, Augmentations, Congés
        all_grilles = session.query(GrilleSalaire).filter_by(societe_id=societe_id).all()
        grille_to_bkid: Dict[int, int] = {g.id: idx for idx, g in enumerate(all_grilles, start=1)}
        grilles_list = []
        for g_idx, gr in enumerate(all_grilles, start=1):
            g_d = _model_to_dict(gr, exclude_cols=("id", "societe_id"))
            g_d["_backup_grille_id"] = g_idx
            g_d["_orig_grille_id"] = gr.id
            g_d["lignes"] = [
                _model_to_dict(lg, exclude_cols=("id", "grille_id"))
                for lg in session.query(GrilleSalaireLigne).filter_by(grille_id=gr.id).all()
            ]
            g_d["versions"] = [
                _model_to_dict(v, exclude_cols=("id", "grille_id"))
                for v in session.query(GrilleSalaireVersion).filter_by(grille_id=gr.id).all()
            ]
            grilles_list.append(g_d)

        baremes_primes_list = []
        for bp in session.query(BaremePrimes).filter_by(societe_id=societe_id).all():
            bp_d = _model_to_dict(bp, exclude_cols=("id", "societe_id", "grille_salaire_id"))
            if getattr(bp, "grille_salaire_id", None) in grille_to_bkid:
                bp_d["_backup_grille_id"] = grille_to_bkid[bp.grille_salaire_id]
            baremes_primes_list.append(bp_d)

        augs_sal_list = []
        for ag in session.query(AugmentationSalariale).filter_by(societe_id=societe_id).all():
            ag_d = _model_to_dict(ag, exclude_cols=("id", "societe_id", "tiers_id"))
            if ag.tiers_id in tier_to_bkid:
                ag_d["_backup_tier_id"] = tier_to_bkid[ag.tiers_id]
            augs_sal_list.append(ag_d)

        conges_list = []
        for cg in session.query(CongeAbsence).filter_by(societe_id=societe_id).all():
            cg_d = _model_to_dict(cg, exclude_cols=("id", "societe_id", "tiers_id"))
            if cg.tiers_id in tier_to_bkid:
                cg_d["_backup_tier_id"] = tier_to_bkid[cg.tiers_id]
            conges_list.append(cg_d)

        # 8. Moyens de paiement (Comptes bancaires, Échelonnements, Documents)
        banques_by_id = {b.id: b.nom for b in session.query(CpBanque).all()}
        all_comptes = session.query(CpCompte).filter_by(societe_id=societe_id).all()
        compte_to_bkid: Dict[int, int] = {cp.id: idx for idx, cp in enumerate(all_comptes, start=1)}
        cp_comptes_list = []
        for cp_idx, cp in enumerate(all_comptes, start=1):
            cp_d = _model_to_dict(cp, exclude_cols=("id", "societe_id", "banque_id"))
            cp_d["_backup_compte_id"] = cp_idx
            cp_d["_banque_nom"] = banques_by_id.get(cp.banque_id, "")
            cp_comptes_list.append(cp_d)

        all_echel = session.query(CpEchelonnement).filter_by(societe_id=societe_id).all()
        echel_to_bkid: Dict[int, int] = {e.id: idx for idx, e in enumerate(all_echel, start=1)}
        cp_echel_list = []
        for e_idx, ec in enumerate(all_echel, start=1):
            ec_d = _model_to_dict(ec, exclude_cols=("id", "societe_id", "compte_id", "tiers_id", "modele_id"))
            ec_d["_backup_echel_id"] = e_idx
            if ec.compte_id in compte_to_bkid:
                ec_d["_backup_compte_id"] = compte_to_bkid[ec.compte_id]
            if ec.tiers_id in tier_to_bkid:
                ec_d["_backup_tier_id"] = tier_to_bkid[ec.tiers_id]
            cp_echel_list.append(ec_d)

        cp_docs_list = []
        for doc in session.query(CpDocument).filter_by(societe_id=societe_id).all():
            doc_d = _model_to_dict(doc, exclude_cols=("id", "societe_id", "compte_id", "tiers_id", "modele_id", "echelonnement_id"))
            if doc.compte_id in compte_to_bkid:
                doc_d["_backup_compte_id"] = compte_to_bkid[doc.compte_id]
            if doc.tiers_id in tier_to_bkid:
                doc_d["_backup_tier_id"] = tier_to_bkid[doc.tiers_id]
            if doc.echelonnement_id in echel_to_bkid:
                doc_d["_backup_echel_id"] = echel_to_bkid[doc.echelonnement_id]
            cp_docs_list.append(doc_d)

        stats = {
            "nb_declarations": len(decls_list),
            "nb_tiers": len(tiers_list),
            "nb_factures_achat": nb_fa,
            "nb_factures_vente": nb_fv,
            "nb_certificats_tej": nb_rs_det,
            "nb_tej_logs": nb_tej_logs,
            "nb_contrats_location": len(contrats_list),
            "nb_immobilisations": len(immos_list),
            "nb_grilles_salaires": len(grilles_list),
            "nb_conges": len(conges_list),
            "nb_cp_documents": len(cp_docs_list),
            "declarations": len(decls_list),
            "tiers": len(tiers_list),
            "factures_achat": nb_fa,
            "factures_vente": nb_fv,
        }

        # Comptabilité Générale SCE (Plan, Écritures + Lignes, Clôtures)
        from models import ClotureComptable, CompteComptable, EcritureComptable, LigneEcritureComptable
        comptes_compta_list = [
            _model_to_dict(c, exclude_cols=("id", "societe_id"))
            for c in session.query(CompteComptable).filter_by(societe_id=societe_id).all()
        ]
        ecritures_compta_list = []
        for ecr in session.query(EcritureComptable).filter_by(societe_id=societe_id).all():
            ed = _model_to_dict(ecr, exclude_cols=("id", "societe_id"))
            ed["lignes"] = [
                _model_to_dict(lg, exclude_cols=("id", "ecriture_id", "societe_id"))
                for lg in session.query(LigneEcritureComptable).filter_by(ecriture_id=ecr.id).all()
            ]
            ecritures_compta_list.append(ed)
        clotures_compta_list = [
            _model_to_dict(cl, exclude_cols=("id", "societe_id"))
            for cl in session.query(ClotureComptable).filter_by(societe_id=societe_id).all()
        ]

        # Gestion Commerciale, Stock & Production (11 tables)
        from models import (
            Article,
            DepotStock,
            DocumentCommercial,
            FamilleArticle,
            LigneDocumentCommercial,
            LigneOrdreFabrication,
            MouvementStock,
            NomenclatureLigne,
            OrdreFabrication,
            ReglementCommercial,
            StockDepot,
        )
        familles_art_list = []
        for fa_art in session.query(FamilleArticle).filter_by(societe_id=societe_id).order_by(FamilleArticle.parent_id.asc(), FamilleArticle.id.asc()).all():
            fad = _model_to_dict(fa_art, exclude_cols=("id", "societe_id"))
            fad["_orig_id"] = int(fa_art.id)
            familles_art_list.append(fad)
        depots_comm_list = []
        for dep in session.query(DepotStock).filter_by(societe_id=societe_id).all():
            dd = _model_to_dict(dep, exclude_cols=("id", "societe_id"))
            dd["_orig_id"] = int(dep.id)
            depots_comm_list.append(dd)
        articles_comm_list = []
        for art in session.query(Article).filter_by(societe_id=societe_id).all():
            ad = _model_to_dict(art, exclude_cols=("id", "societe_id"))
            ad["_orig_id"] = int(art.id)
            articles_comm_list.append(ad)
        stocks_depots_list = [
            _model_to_dict(sd, exclude_cols=("id", "societe_id"))
            for sd in session.query(StockDepot).filter_by(societe_id=societe_id).all()
        ]
        nomenclatures_list = [
            _model_to_dict(nl, exclude_cols=("id", "societe_id"))
            for nl in session.query(NomenclatureLigne).filter_by(societe_id=societe_id).all()
        ]
        docs_comm_list = []
        for dc in session.query(DocumentCommercial).filter_by(societe_id=societe_id).order_by(DocumentCommercial.id).all():
            dcd = _model_to_dict(dc, exclude_cols=("id", "societe_id"))
            dcd["_orig_id"] = int(dc.id)
            dcd["lignes"] = [
                _model_to_dict(lg, exclude_cols=("id", "document_id", "societe_id"))
                for lg in session.query(LigneDocumentCommercial).filter_by(document_id=dc.id).all()
            ]
            docs_comm_list.append(dcd)
        reglements_comm_list = [
            _model_to_dict(rc, exclude_cols=("id", "societe_id"))
            for rc in session.query(ReglementCommercial).filter_by(societe_id=societe_id).all()
        ]
        ordres_fab_list = []
        for of in session.query(OrdreFabrication).filter_by(societe_id=societe_id).all():
            ofd = _model_to_dict(of, exclude_cols=("id", "societe_id"))
            ofd["_orig_id"] = int(of.id)
            ofd["lignes"] = [
                _model_to_dict(lgo, exclude_cols=("id", "ordre_fabrication_id"))
                for lgo in session.query(LigneOrdreFabrication).filter_by(ordre_fabrication_id=of.id).all()
            ]
            ordres_fab_list.append(ofd)
        mouvements_stock_list = [
            _model_to_dict(ms, exclude_cols=("id", "societe_id"))
            for ms in session.query(MouvementStock).filter_by(societe_id=societe_id).order_by(MouvementStock.id).all()
        ]
        from models import (
            BonTransfert,
            CommercialVendeur,
            CoucheStock,
            DemandeModificationBC,
            ListePrix,
            PromotionCommerciale,
            RegleCommission,
            RemiseBanque,
            SoucheNumerotation,
            SuspensionTiers,
        )
        demandes_modif_bc_list = [
            _model_to_dict(dm, exclude_cols=("id", "societe_id"))
            for dm in session.query(DemandeModificationBC).filter_by(societe_id=societe_id).order_by(DemandeModificationBC.id).all()
        ]
        from models import DemandeDerogationProduction
        demandes_derog_prod_list = [
            _model_to_dict(dd, exclude_cols=("id", "societe_id"))
            for dd in session.query(DemandeDerogationProduction).filter_by(societe_id=societe_id).order_by(DemandeDerogationProduction.id).all()
        ]
        from models import AbonnementCommercial, LotSerieStock
        lots_series_list = [
            _model_to_dict(ls, exclude_cols=("id", "societe_id"))
            for ls in session.query(LotSerieStock).filter_by(societe_id=societe_id).order_by(LotSerieStock.id).all()
        ]
        abonnements_comm_list = [
            _model_to_dict(ab, exclude_cols=("id", "societe_id"))
            for ab in session.query(AbonnementCommercial).filter_by(societe_id=societe_id).order_by(AbonnementCommercial.id).all()
        ]
        # Phases 2, 3, 4 Sage 100 (Rapprochement, Analytique, Modèles, Avances/Contrats RH, Devises)
        from models import (
            AvancePretSalarie,
            AxeAnalytique,
            ContratTravailRH,
            ModeleEcritureComptable,
            ReleveBancaire,
            TauxChangeDevise,
        )
        releves_banque_list = []
        for rb in session.query(ReleveBancaire).filter_by(societe_id=societe_id).order_by(ReleveBancaire.id).all():
            rb_d = _model_to_dict(rb, exclude_cols=("id", "societe_id"))
            rb_d["lignes"] = [
                _model_to_dict(lg, exclude_cols=("id", "releve_id", "societe_id", "ligne_ecriture_id"))
                for lg in (rb.lignes or [])
            ]
            releves_banque_list.append(rb_d)
        axes_analytiques_list = []
        for ax in session.query(AxeAnalytique).filter_by(societe_id=societe_id).order_by(AxeAnalytique.id).all():
            ax_d = _model_to_dict(ax, exclude_cols=("id", "societe_id"))
            secs_out = []
            for sec in (ax.sections or []):
                sd = _model_to_dict(sec, exclude_cols=("id", "axe_id", "societe_id"))
                sd["_orig_id"] = int(sec.id)
                secs_out.append(sd)
            ax_d["sections"] = secs_out
            axes_analytiques_list.append(ax_d)
        from models import BudgetAnalytique
        budgets_analytiques_list = [
            _model_to_dict(ba, exclude_cols=("id", "societe_id"))
            for ba in session.query(BudgetAnalytique).filter_by(societe_id=societe_id).order_by(BudgetAnalytique.id).all()
        ]
        modeles_ecritures_list = [
            _model_to_dict(me, exclude_cols=("id", "societe_id", "derniere_ecriture_id"))
            for me in session.query(ModeleEcritureComptable).filter_by(societe_id=societe_id).order_by(ModeleEcritureComptable.id).all()
        ]
        avances_prets_list = [
            _model_to_dict(av, exclude_cols=("id", "societe_id"))
            for av in session.query(AvancePretSalarie).filter_by(societe_id=societe_id).order_by(AvancePretSalarie.id).all()
        ]
        contrats_rh_list = [
            _model_to_dict(cr, exclude_cols=("id", "societe_id"))
            for cr in session.query(ContratTravailRH).filter_by(societe_id=societe_id).order_by(ContratTravailRH.id).all()
        ]
        taux_change_list = [
            _model_to_dict(tc, exclude_cols=("id", "societe_id"))
            for tc in session.query(TauxChangeDevise).filter_by(societe_id=societe_id).order_by(TauxChangeDevise.id).all()
        ]
        commerciaux_list = []
        for cm in session.query(CommercialVendeur).filter_by(societe_id=societe_id).order_by(CommercialVendeur.id).all():
            cmd = _model_to_dict(cm, exclude_cols=("id", "societe_id"))
            cmd["_orig_id"] = int(cm.id)
            commerciaux_list.append(cmd)
        regles_comm_list = [
            _model_to_dict(rc, exclude_cols=("id", "societe_id"))
            for rc in session.query(RegleCommission).filter_by(societe_id=societe_id).order_by(RegleCommission.id).all()
        ]
        couches_stock_list = [
            _model_to_dict(cs, exclude_cols=("id", "societe_id", "mouvement_entree_id"))
            for cs in session.query(CoucheStock).filter_by(societe_id=societe_id).order_by(CoucheStock.id).all()
        ]
        souches_num_list = [
            _model_to_dict(sn, exclude_cols=("id", "societe_id"))
            for sn in session.query(SoucheNumerotation).filter_by(societe_id=societe_id).order_by(SoucheNumerotation.id).all()
        ]
        listes_prix_list = []
        for lp in session.query(ListePrix).filter_by(societe_id=societe_id).order_by(ListePrix.id).all():
            lpd = _model_to_dict(lp, exclude_cols=("id", "societe_id"))
            lpd["lignes"] = [
                _model_to_dict(lg, exclude_cols=("id", "liste_prix_id", "societe_id"))
                for lg in (lp.lignes or [])
            ]
            listes_prix_list.append(lpd)
        promotions_list = [
            _model_to_dict(pr, exclude_cols=("id", "societe_id"))
            for pr in session.query(PromotionCommerciale).filter_by(societe_id=societe_id).order_by(PromotionCommerciale.id).all()
        ]
        remises_banque_list = []
        for rb in session.query(RemiseBanque).filter_by(societe_id=societe_id).order_by(RemiseBanque.id).all():
            rbd = _model_to_dict(rb, exclude_cols=("id", "societe_id"))
            rbd["lignes"] = [
                _model_to_dict(lg, exclude_cols=("id", "remise_id", "societe_id", "reglement_commercial_id"))
                for lg in (rb.lignes or [])
            ]
            remises_banque_list.append(rbd)
        suspensions_tiers_list = []
        for st_r in session.query(SuspensionTiers).filter_by(societe_id=societe_id).order_by(SuspensionTiers.id).all():
            std = _model_to_dict(st_r, exclude_cols=("id", "societe_id"))
            std["_orig_id"] = int(st_r.id)
            suspensions_tiers_list.append(std)
        bons_transfert_list = []
        for bt in session.query(BonTransfert).filter_by(societe_id=societe_id).order_by(BonTransfert.id).all():
            btd = _model_to_dict(bt, exclude_cols=("id", "societe_id"))
            btd["lignes"] = [
                _model_to_dict(lg, exclude_cols=("id", "bon_transfert_id", "societe_id"))
                for lg in (bt.lignes or [])
            ]
            bons_transfert_list.append(btd)

        # Liquidité multi-magasins & multi-caisses (Caisses, Sessions, Mouvements)
        from models import CaissePoste, MouvementCaisse, SessionCaisse
        caisses_postes_list = []
        for cp in session.query(CaissePoste).filter_by(societe_id=societe_id).all():
            cpd = _model_to_dict(cp, exclude_cols=("id", "societe_id"))
            cpd["_orig_id"] = int(cp.id)
            caisses_postes_list.append(cpd)
        sessions_caisse_list = []
        for sc in session.query(SessionCaisse).filter_by(societe_id=societe_id).all():
            scd = _model_to_dict(sc, exclude_cols=("id", "societe_id"))
            scd["_orig_id"] = int(sc.id)
            sessions_caisse_list.append(scd)
        mouvements_caisse_list = [
            _model_to_dict(mc, exclude_cols=("id", "societe_id"))
            for mc in session.query(MouvementCaisse).filter_by(societe_id=societe_id).order_by(MouvementCaisse.id).all()
        ]

        # Pack Restauration (Zones, Serveurs, Tables, Postes préparation, Commandes & Lignes)
        from models import (
            CommandeTable,
            LigneCommandeTable,
            PostePreparation,
            ServeurRestaurant,
            TableRestaurant,
            ZoneSalle,
        )
        zones_salle_list = []
        for zs in session.query(ZoneSalle).filter_by(societe_id=societe_id).order_by(ZoneSalle.id).all():
            zsd = _model_to_dict(zs, exclude_cols=("id", "societe_id"))
            zsd["_orig_id"] = int(zs.id)
            zones_salle_list.append(zsd)
        serveurs_resto_list = []
        for sr in session.query(ServeurRestaurant).filter_by(societe_id=societe_id).order_by(ServeurRestaurant.id).all():
            srd = _model_to_dict(sr, exclude_cols=("id", "societe_id"))
            srd["_orig_id"] = int(sr.id)
            serveurs_resto_list.append(srd)
        tables_resto_list = []
        for tr in session.query(TableRestaurant).filter_by(societe_id=societe_id).order_by(TableRestaurant.id).all():
            trd = _model_to_dict(tr, exclude_cols=("id", "societe_id"))
            trd["_orig_id"] = int(tr.id)
            tables_resto_list.append(trd)
        postes_prep_list = [
            _model_to_dict(pp, exclude_cols=("id", "societe_id"))
            for pp in session.query(PostePreparation).filter_by(societe_id=societe_id).order_by(PostePreparation.id).all()
        ]
        commandes_tables_list = []
        for ct in session.query(CommandeTable).filter_by(societe_id=societe_id).order_by(CommandeTable.id).all():
            ctd = _model_to_dict(ct, exclude_cols=("id", "societe_id"))
            ctd["lignes"] = [
                _model_to_dict(lg, exclude_cols=("id", "commande_id", "societe_id"))
                for lg in session.query(LigneCommandeTable).filter_by(commande_id=ct.id).order_by(LigneCommandeTable.id).all()
            ]
            commandes_tables_list.append(ctd)

        full_backup = {
            "backup_version": BACKUP_SCHEMA_VERSION,
            "backup_type": "complete_company",
            "created_at": datetime.now().isoformat(),
            "source_db_type": source_db_type,
            "societe": soc_data,
            "sage100_params": sage_params,
            "tiers": tiers_list,
            "declarations": decls_list,
            "contrats_location": contrats_list,
            "declarations_irpp_is": irpp_is_list,
            "etats_resultat_annuels": etats_res_list,
            "immobilisations": immos_list,
            "charges_diverses": charges_div_list,
            "dossiers_recouvrement": recouvrement_list,
            "comptes_comptables": comptes_compta_list,
            "ecritures_comptables": ecritures_compta_list,
            "clotures_comptables": clotures_compta_list,
            "familles_articles": familles_art_list,
            "depots_stock": depots_comm_list,
            "articles": articles_comm_list,
            "stocks_depots": stocks_depots_list,
            "nomenclatures_lignes": nomenclatures_list,
            "documents_commerciaux": docs_comm_list,
            "reglements_commerciaux": reglements_comm_list,
            "ordres_fabrication": ordres_fab_list,
            "mouvements_stock": mouvements_stock_list,
            "couches_stock": couches_stock_list,
            "bons_transfert": bons_transfert_list,
            "suspensions_tiers": suspensions_tiers_list,
            "remises_banque": remises_banque_list,
            "listes_prix": listes_prix_list,
            "promotions_commerciales": promotions_list,
            "souches_numerotation": souches_num_list,
            "commerciaux": commerciaux_list,
            "regles_commissions": regles_comm_list,
            "demandes_modif_bc": demandes_modif_bc_list,
            "demandes_derogation_prod": demandes_derog_prod_list,
            "lots_series_stock": lots_series_list,
            "abonnements_commerciaux": abonnements_comm_list,
            "releves_bancaires": releves_banque_list,
            "axes_analytiques": axes_analytiques_list,
            "budgets_analytiques": budgets_analytiques_list,
            "modeles_ecritures_comptables": modeles_ecritures_list,
            "avances_prets_salaries": avances_prets_list,
            "contrats_travail_rh": contrats_rh_list,
            "taux_change_devises": taux_change_list,
            "caisses_postes": caisses_postes_list,
            "sessions_caisse": sessions_caisse_list,
            "mouvements_caisse": mouvements_caisse_list,
            "zones_salle": zones_salle_list,
            "serveurs_restaurant": serveurs_resto_list,
            "tables_restaurant": tables_resto_list,
            "postes_preparation": postes_prep_list,
            "commandes_tables": commandes_tables_list,
            "grilles_salaires": grilles_list,
            "baremes_primes": baremes_primes_list,
            "augmentations_salariales": augs_sal_list,
            "conges_absences": conges_list,
            "cp_comptes": cp_comptes_list,
            "cp_echelonnements": cp_echel_list,
            "cp_documents": cp_docs_list,
            "stats": stats,
        }

        # Écriture fichier JSON
        out_path = Path(file_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(full_backup, f, ensure_ascii=False, indent=2)

        logger.info(f"✅ Sauvegarde complète réussie ({out_path}) : {stats}")
        return {
            "success": True,
            "identifiant_fiscal": soc.identifiant_fiscal,
            "raison_sociale": soc.raison_sociale,
            "file_path": str(out_path),
            "stats": stats,
        }
    finally:
        session.close()


# ─────────────────────────────────────────────────────────────────────────────
# 3. INSPECTION DE FICHIER DE SAUVEGARDE
# ─────────────────────────────────────────────────────────────────────────────

def inspect_societe_backup(file_path: str) -> Dict[str, Any]:
    """
    Lit et valide un fichier de sauvegarde, et extrait les informations récapitulatives.
    """
    p = Path(file_path)
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"Le fichier '{file_path}' n'existe pas.")

    with open(p, "r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, dict):
        raise ValueError("Format de fichier invalide (pas un objet JSON).")

    soc = data.get("societe")
    if not soc or not isinstance(soc, dict):
        raise ValueError("Le fichier ne contient pas de données de société valides.")

    mf = soc.get("identifiant_fiscal") or ""
    rs = soc.get("raison_sociale") or "Société sans nom"
    stats = data.get("stats", {})
    if not stats:
        # Calculer les stats si non présentes
        decls = data.get("declarations", [])
        stats = {
            "nb_declarations": len(decls),
            "nb_tiers": len(data.get("tiers", [])),
            "nb_factures_achat": sum(len(d.get("factures_achat", [])) for d in decls),
            "nb_factures_vente": sum(len(d.get("factures_vente", [])) for d in decls),
            "nb_certificats_tej": sum(
                sum(len(r.get("details", [])) for r in d.get("retenues_source", []))
                for d in decls
            ),
        }
    if "declarations" not in stats and "nb_declarations" in stats:
        stats["declarations"] = stats["nb_declarations"]
    if "tiers" not in stats and "nb_tiers" in stats:
        stats["tiers"] = stats["nb_tiers"]
    if "factures_achat" not in stats and "nb_factures_achat" in stats:
        stats["factures_achat"] = stats["nb_factures_achat"]
    if "factures_vente" not in stats and "nb_factures_vente" in stats:
        stats["factures_vente"] = stats["nb_factures_vente"]

    return {
        "raison_sociale": rs,
        "identifiant_fiscal": mf,
        "created_at": data.get("created_at", ""),
        "source_db_type": data.get("source_db_type", "inconnu"),
        "backup_version": data.get("backup_version", "1.0"),
        "schema_version": data.get("backup_version", "1.0"),
        "stats": stats,
        "raw_data": data,
    }


def check_societe_exists(db_manager, identifiant_fiscal: str) -> Optional[Dict[str, Any]]:
    """Vérifie si une société existe déjà dans la base avec cet identifiant fiscal."""
    if not identifiant_fiscal:
        return None
    session = db_manager.get_session()
    if session is None:
        return None
    try:
        clean_mf = identifiant_fiscal.strip().upper()
        soc = session.query(Societe).filter(
            (Societe.identifiant_fiscal == clean_mf) |
            (Societe.identifiant_fiscal == identifiant_fiscal.strip())
        ).first()
        if soc:
            nb_decls = session.query(DeclarationMensuelle).filter_by(societe_id=soc.id).count()
            return {
                "id": soc.id,
                "raison_sociale": soc.raison_sociale,
                "identifiant_fiscal": soc.identifiant_fiscal,
                "nb_declarations": nb_decls,
            }
        return None
    finally:
        session.close()


# ─────────────────────────────────────────────────────────────────────────────
# 4. RESTAURATION COMPLÈTE (AVEC PRISE EN COMPTE DE LA NATURE DE LA BD)
# ─────────────────────────────────────────────────────────────────────────────

def restore_societe_complete(
    db_manager,
    backup_data: Dict[str, Any],
    mode: str = "replace",  # "replace" | "copy" | "new"
    copy_mf: Optional[str] = None,
    copy_nom: Optional[str] = None
) -> Dict[str, Any]:
    """
    Restaure l'intégralité d'une société et de toutes ses déclarations/factures.
    Prend en compte la nature de la base (SQLite / PostgreSQL) :
    - N'impose pas de PK dures (laisse auto-increment / SERIAL agir naturellement)
    - Remappe dynamiquement en mémoire toutes les clés étrangères
    - Gère l'ordre d'insertion pour satisfaire les FK et la transaction atomique
    """
    target_db_type = getattr(db_manager, "db_type", "sqlite")
    session = db_manager.get_session()
    if session is None:
        raise RuntimeError("Impossible d'obtenir une session de base de données.")

    try:
        soc_dict = dict(backup_data.get("societe", {}))
        clean_mf = (soc_dict.get("identifiant_fiscal") or "").strip().upper()

        if mode == "copy":
            if copy_mf:
                soc_dict["identifiant_fiscal"] = copy_mf.strip().upper()
            else:
                soc_dict["identifiant_fiscal"] = f"{clean_mf}_COP"
            if copy_nom:
                soc_dict["raison_sociale"] = copy_nom.strip()
            else:
                soc_dict["raison_sociale"] = f"{soc_dict.get('raison_sociale', '')} (Copie)"
            existing_target = None
        else:
            existing_target = session.query(Societe).filter(
                (Societe.identifiant_fiscal == clean_mf) |
                (Societe.identifiant_fiscal == soc_dict.get("identifiant_fiscal", "").strip())
            ).first()

        # ── Cas 1 : Remplacement d'une société existante ────────────────────
        if existing_target and mode == "replace":
            target_soc_id = existing_target.id
            logger.info(f"Remplacement société existante ID {target_soc_id} ({existing_target.raison_sociale})")

            # 1. Mise à jour de la fiche société
            for k, v in soc_dict.items():
                if hasattr(existing_target, k) and k != "id":
                    if k == "date_creation":
                        setattr(existing_target, k, _deserialize_datetime(v) or datetime.now())
                    else:
                        setattr(existing_target, k, v)

            # 2. Suppression propre de l'arborescence existante (cascade manuelle respectant l'ordre FK)
            decl_ids = [d.id for d in session.query(DeclarationMensuelle.id).filter_by(societe_id=target_soc_id).all()]
            if decl_ids:
                from models import EcheanceLoyer, Immobilisation, PaieMensuelle
                # Détacher les FK externes (immobilisations, échéances loyers, auto-FK rectificatives) + purger paies liées
                fa_ids = [r[0] for r in session.query(FactureAchat.id).filter(FactureAchat.declaration_id.in_(decl_ids)).all()]
                if fa_ids:
                    session.query(Immobilisation).filter(Immobilisation.facture_achat_id.in_(fa_ids)).update(
                        {Immobilisation.facture_achat_id: None}, synchronize_session=False
                    )
                fv_ids = [r[0] for r in session.query(FactureVente.id).filter(FactureVente.declaration_id.in_(decl_ids)).all()]
                if fv_ids:
                    session.query(EcheanceLoyer).filter(EcheanceLoyer.facture_vente_id.in_(fv_ids)).update(
                        {EcheanceLoyer.facture_vente_id: None}, synchronize_session=False
                    )
                session.query(PaieMensuelle).filter(PaieMensuelle.declaration_id.in_(decl_ids)).delete(
                    synchronize_session=False
                )
                session.query(DeclarationMensuelle).filter(DeclarationMensuelle.id.in_(decl_ids)).update(
                    {DeclarationMensuelle.declaration_originale_id: None}, synchronize_session=False
                )
                # Détacher d'abord les liaisons croisées entre factures et certificats TEJ
                session.query(FactureAchat).filter(FactureAchat.declaration_id.in_(decl_ids)).update(
                    {FactureAchat.retenue_detail_id: None, FactureAchat.rapprochement_decl_id: None},
                    synchronize_session=False
                )
                session.query(RetenueDetail).filter(RetenueDetail.declaration_id.in_(decl_ids)).update(
                    {RetenueDetail.facture_achat_id: None},
                    synchronize_session=False
                )
                # Supprimer les détails et factures
                session.query(RetenueDetail).filter(RetenueDetail.declaration_id.in_(decl_ids)).delete(synchronize_session=False)
                session.query(FactureAchat).filter(FactureAchat.declaration_id.in_(decl_ids)).delete(synchronize_session=False)
                session.query(FactureVente).filter(FactureVente.declaration_id.in_(decl_ids)).delete(synchronize_session=False)
                session.query(TejSubmissionLog).filter(TejSubmissionLog.declaration_id.in_(decl_ids)).delete(synchronize_session=False)
                # Supprimer les tables de taxes 1-to-1 et 1-to-N
                session.query(TVA).filter(TVA.declaration_id.in_(decl_ids)).delete(synchronize_session=False)
                session.query(TFP).filter(TFP.declaration_id.in_(decl_ids)).delete(synchronize_session=False)
                session.query(FOPROLOS).filter(FOPROLOS.declaration_id.in_(decl_ids)).delete(synchronize_session=False)
                session.query(DroitConsommation).filter(DroitConsommation.declaration_id.in_(decl_ids)).delete(synchronize_session=False)
                session.query(AutresTaxesCA).filter(AutresTaxesCA.declaration_id.in_(decl_ids)).delete(synchronize_session=False)
                session.query(TimbreFiscal).filter(TimbreFiscal.declaration_id.in_(decl_ids)).delete(synchronize_session=False)
                session.query(TaxesMunicipales).filter(TaxesMunicipales.declaration_id.in_(decl_ids)).delete(synchronize_session=False)
                session.query(RetenueSource).filter(RetenueSource.declaration_id.in_(decl_ids)).delete(synchronize_session=False)
                # Supprimer les déclarations
                session.query(DeclarationMensuelle).filter(DeclarationMensuelle.id.in_(decl_ids)).delete(synchronize_session=False)

            # Purger les tables métier étendues uniquement si présentes dans la sauvegarde (rétrocompatibilité v2.0)
            from models import (
                AugmentationLoyer as _AL,
                AugmentationSalariale as _AS,
                BaremePrimes as _BP,
                ChargeDiverse as _CD,
                CongeAbsence as _CA,
                ContratLocation as _CL,
                CpCompte as _CC,
                CpDocument as _CDoc,
                CpEchelonnement as _CEch,
                DeclarationIrppIs as _DI,
                EcheanceLoyer as _EL,
                EtatResultatAnnuel as _ER,
                GrilleSalaire as _GS,
                GrilleSalaireLigne as _GSL,
                GrilleSalaireVersion as _GSV,
                Immobilisation as _IM,
            )
            if "contrats_location" in backup_data:
                ct_ids = [r[0] for r in session.query(_CL.id).filter_by(societe_id=target_soc_id).all()]
                if ct_ids:
                    session.query(_AL).filter(_AL.contrat_id.in_(ct_ids)).delete(synchronize_session=False)
                    session.query(_EL).filter(_EL.contrat_id.in_(ct_ids)).delete(synchronize_session=False)
                session.query(_CL).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "declarations_irpp_is" in backup_data:
                session.query(_DI).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "etats_resultat_annuels" in backup_data:
                session.query(_ER).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "immobilisations" in backup_data:
                session.query(_IM).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "charges_diverses" in backup_data:
                session.query(_CD).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "dossiers_recouvrement" in backup_data:
                from models import DocumentRecouvrement as _DR, DossierRecouvrement as _DOS
                session.query(_DR).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_DOS).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "comptes_comptables" in backup_data or "ecritures_comptables" in backup_data:
                from models import (
                    ClotureComptable as _CL_C,
                    CompteComptable as _CPT_C,
                    EcritureComptable as _ECR_C,
                    LigneEcritureComptable as _LG_C,
                )
                session.query(_LG_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_ECR_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_CPT_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_CL_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if any(k in backup_data for k in ("familles_articles", "depots_stock", "articles", "documents_commerciaux", "ordres_fabrication")):
                from models import (
                    Article as _ART_C,
                    DepotStock as _DEP_C,
                    DocumentCommercial as _DOC_C,
                    FamilleArticle as _FAM_C,
                    LigneDocumentCommercial as _LDOC_C,
                    LigneOrdreFabrication as _LOF_C,
                    MouvementStock as _MVT_C,
                    NomenclatureLigne as _NOM_C,
                    OrdreFabrication as _OF_C,
                    ReglementCommercial as _REG_C,
                    StockDepot as _SD_C,
                )
                session.query(_MVT_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                from models import CoucheStock as _CS_C
                session.query(_CS_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                of_ids = [r[0] for r in session.query(_OF_C.id).filter_by(societe_id=target_soc_id).all()]
                if of_ids:
                    session.query(_LOF_C).filter(_LOF_C.ordre_fabrication_id.in_(of_ids)).delete(synchronize_session=False)
                session.query(_OF_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_REG_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_LDOC_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_DOC_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_NOM_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_SD_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_ART_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_FAM_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_DEP_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "demandes_modif_bc" in backup_data:
                from models import DemandeModificationBC as _DMBC_C
                session.query(_DMBC_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "demandes_derogation_prod" in backup_data:
                from models import DemandeDerogationProduction as _DDP_C
                session.query(_DDP_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "lots_series_stock" in backup_data:
                from models import LotSerieStock as _LSS_C
                session.query(_LSS_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "abonnements_commerciaux" in backup_data:
                from models import AbonnementCommercial as _ABC_C
                session.query(_ABC_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "releves_bancaires" in backup_data:
                from models import LigneReleveBancaire as _LRB_C, ReleveBancaire as _RB_C
                session.query(_LRB_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_RB_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "axes_analytiques" in backup_data or "budgets_analytiques" in backup_data:
                from models import AxeAnalytique as _AX_C, BudgetAnalytique as _BA_C, SectionAnalytique as _SEC_C, VentilationAnalytique as _VA_C
                session.query(_BA_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                if "axes_analytiques" in backup_data:
                    session.query(_VA_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                    session.query(_SEC_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                    session.query(_AX_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "modeles_ecritures_comptables" in backup_data:
                from models import ModeleEcritureComptable as _MEC_C
                session.query(_MEC_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "avances_prets_salaries" in backup_data:
                from models import AvancePretSalarie as _APS_C
                session.query(_APS_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "contrats_travail_rh" in backup_data:
                from models import ContratTravailRH as _CTRH_C
                session.query(_CTRH_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "taux_change_devises" in backup_data:
                from models import TauxChangeDevise as _TCD_C
                session.query(_TCD_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if any(k in backup_data for k in ("commerciaux", "regles_commissions")):
                from models import CommercialVendeur as _CM_C, RegleCommission as _RC_C
                session.query(_RC_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_CM_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "souches_numerotation" in backup_data:
                from models import SoucheNumerotation as _SN_C
                session.query(_SN_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "promotions_commerciales" in backup_data:
                from models import PromotionCommerciale as _PR_C
                session.query(_PR_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "listes_prix" in backup_data:
                from models import LigneListePrix as _LLP_C, ListePrix as _LP_C
                session.query(_LLP_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_LP_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "remises_banque" in backup_data:
                from models import LigneRemiseBanque as _LRB_C, RemiseBanque as _RB_C
                session.query(_LRB_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_RB_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "suspensions_tiers" in backup_data:
                from models import SuspensionTiers as _ST_C
                session.query(_ST_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "bons_transfert" in backup_data:
                from models import BonTransfert as _BT_C, LigneBonTransfert as _LBT_C
                session.query(_LBT_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_BT_C).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if any(k in backup_data for k in ("zones_salle", "serveurs_restaurant", "tables_restaurant", "postes_preparation", "commandes_tables")):
                from models import (
                    CommandeTable as _CT_R,
                    LigneCommandeTable as _LCT_R,
                    PostePreparation as _PP_R,
                    ServeurRestaurant as _SR_R,
                    TableRestaurant as _TR_R,
                    ZoneSalle as _ZS_R,
                )
                session.query(_LCT_R).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_CT_R).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_PP_R).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_TR_R).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_SR_R).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_ZS_R).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if any(k in backup_data for k in ("caisses_postes", "sessions_caisse", "mouvements_caisse")):
                from models import (
                    CaissePoste as _CP_L,
                    MouvementCaisse as _MC_L,
                    SessionCaisse as _SC_L,
                )
                session.query(_MC_L).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_SC_L).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
                session.query(_CP_L).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "baremes_primes" in backup_data:
                session.query(_BP).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "grilles_salaires" in backup_data:
                gr_ids = [r[0] for r in session.query(_GS.id).filter_by(societe_id=target_soc_id).all()]
                if gr_ids:
                    session.query(_GSL).filter(_GSL.grille_id.in_(gr_ids)).delete(synchronize_session=False)
                    session.query(_GSV).filter(_GSV.grille_id.in_(gr_ids)).delete(synchronize_session=False)
                session.query(_GS).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "augmentations_salariales" in backup_data:
                session.query(_AS).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "conges_absences" in backup_data:
                session.query(_CA).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "cp_documents" in backup_data:
                session.query(_CDoc).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "cp_echelonnements" in backup_data:
                session.query(_CEch).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)
            if "cp_comptes" in backup_data:
                session.query(_CC).filter_by(societe_id=target_soc_id).delete(synchronize_session=False)

            # Détacher les liaisons de tiers
            session.execute(tiers_societes.delete().where(tiers_societes.c.societe_id == target_soc_id))
            session.flush()
            target_soc = existing_target

        # ── Cas 2 : Création d'une nouvelle société (ou mode Copie) ─────────
        else:
            logger.info(f"Création nouvelle société '{soc_dict.get('raison_sociale')}' (MF: {soc_dict.get('identifiant_fiscal')})")
            soc_kwargs = {}
            for k, v in soc_dict.items():
                if hasattr(Societe, k) and k != "id":
                    if k == "date_creation":
                        soc_kwargs[k] = _deserialize_datetime(v) or datetime.now()
                    else:
                        soc_kwargs[k] = v
            target_soc = Societe(**soc_kwargs)
            session.add(target_soc)
            session.flush()
            target_soc_id = target_soc.id

        # ── Restauration des Paramètres Sage 100 ─────────────────────────────
        sage_params = backup_data.get("sage100_params", {})
        if sage_params:
            from config_manager import (
                set_sage100_vente_params, set_sage100_achat_params, set_sage100_rs_params
            )
            if "vente" in sage_params:
                set_sage100_vente_params(target_soc_id, sage_params["vente"])
            if "achat" in sage_params:
                set_sage100_achat_params(target_soc_id, sage_params["achat"])
            if "rs" in sage_params:
                set_sage100_rs_params(target_soc_id, sage_params["rs"])

        # ── Restauration des Tiers & Réassignation ID ────────────────────────
        from sqlalchemy import Date as _SaDate, DateTime as _SaDateTime
        from models import PaieMensuelle

        def _coerce_dates(model_cls: Any, kw: Dict[str, Any]) -> Dict[str, Any]:
            for col in model_cls.__table__.columns:
                if col.name in kw and kw[col.name] is not None:
                    if isinstance(col.type, _SaDateTime):
                        kw[col.name] = _deserialize_datetime(kw[col.name])
                    elif isinstance(col.type, _SaDate):
                        kw[col.name] = _deserialize_date(kw[col.name])
            return kw

        old_soc_id_raw = soc_dict.get("_orig_societe_id")
        old_soc_id_str = str(old_soc_id_raw) if old_soc_id_raw is not None else None
        # backup_tier_id -> new_db_tier_id
        tier_id_map: Dict[int, int] = {}

        for td in backup_data.get("tiers", []):
            bkid = td.get("_backup_tier_id")
            is_sal_soc = bool(td.get("_is_salarie_of_soc", False))
            clean_mf_tier = (td.get("identifiant_fiscal") or "").strip().upper()
            clean_cin = (td.get("cin") or "").strip()
            clean_nom = (td.get("nom") or "").strip()

            # Vérifier si ce tiers existe déjà dans la base
            existing_tier = None
            if clean_mf_tier:
                existing_tier = session.query(Tiers).filter_by(identifiant_fiscal=clean_mf_tier).first()
            if not existing_tier and clean_cin:
                existing_tier = session.query(Tiers).filter_by(cin=clean_cin).first()
            if not existing_tier and clean_nom:
                existing_tier = session.query(Tiers).filter_by(nom=clean_nom).first()

            if existing_tier:
                # Lier le tiers existant à notre société
                if target_soc not in existing_tier.societes_associees:
                    existing_tier.societes_associees.append(target_soc)
                if is_sal_soc and getattr(existing_tier, "salarie_societe_id", None) is None:
                    existing_tier.salarie_societe_id = target_soc_id
                if bkid:
                    tier_id_map[bkid] = cast(Any, existing_tier).id
            else:
                # Créer le tiers
                t_kwargs = {}
                for k, v in td.items():
                    if hasattr(Tiers, k) and not k.startswith("_") and k != "id":
                        t_kwargs[k] = v
                _coerce_dates(Tiers, t_kwargs)
                if t_kwargs.get("created_at") is None:
                    t_kwargs["created_at"] = datetime.now()
                # Remapper la clé société dans comptes_tiers_par_societe si l'ID société a changé
                if old_soc_id_str and old_soc_id_str != str(target_soc_id) and t_kwargs.get("comptes_tiers_par_societe"):
                    try:
                        ct_map = json.loads(t_kwargs["comptes_tiers_par_societe"])
                        if isinstance(ct_map, dict) and old_soc_id_str in ct_map:
                            ct_map[str(target_soc_id)] = ct_map.pop(old_soc_id_str)
                            t_kwargs["comptes_tiers_par_societe"] = json.dumps(ct_map, ensure_ascii=False)
                    except Exception as _e:
                        logger.debug(f"Remap comptes_tiers_par_societe ignoré : {_e}")
                t_kwargs["societe_id"] = target_soc_id
                if is_sal_soc:
                    t_kwargs["salarie_societe_id"] = target_soc_id
                new_tier = Tiers(**t_kwargs)
                new_tier.societes_associees.append(target_soc)
                session.add(new_tier)
                session.flush()
                if bkid:
                    tier_id_map[bkid] = cast(Any, new_tier).id

        # ── Restauration des Déclarations Mensuelles ──────────────────────────
        decl_id_map: Dict[int, int] = {}
        fa_id_map: Dict[int, int] = {}
        fv_id_map: Dict[int, int] = {}
        rd_id_map: Dict[int, int] = {}
        fa_to_reconcile: List[Tuple[Any, int]] = []
        fa_rapp_to_reconcile: List[Tuple[Any, int]] = []
        rd_to_reconcile: List[Tuple[Any, int]] = []
        rd_contrat_to_reconcile: List[Tuple[Any, int]] = []
        decl_orig_to_reconcile: List[Tuple[Any, int]] = []

        def _cols_only_top(model_cls, raw_d: dict, extra_skip: tuple[str, ...] = ()) -> dict:
            allowed = {c.name for c in model_cls.__table__.columns}
            skip_set = {"id", *extra_skip}
            return {k: v for k, v in raw_d.items() if k in allowed and k not in skip_set}

        total_restored_decls = 0
        total_restored_fa = 0
        total_restored_fv = 0

        decl_cols = {c.name for c in DeclarationMensuelle.__table__.columns}
        for dec_data in backup_data.get("declarations", []):
            d_kwargs = {}
            for k, v in dec_data.items():
                if k in decl_cols and k not in ("id", "societe_id", "declaration_originale_id"):
                    if k == "statut":
                        if isinstance(v, StatutDeclaration):
                            d_kwargs[k] = v
                        elif isinstance(v, str):
                            v_clean = v.strip().upper()
                            try:
                                d_kwargs[k] = StatutDeclaration[v_clean]
                            except KeyError:
                                try:
                                    d_kwargs[k] = StatutDeclaration(v.strip().lower())
                                except Exception:
                                    d_kwargs[k] = StatutDeclaration.BROUILLON
                        else:
                            d_kwargs[k] = StatutDeclaration.BROUILLON
                    else:
                        d_kwargs[k] = v
            _coerce_dates(DeclarationMensuelle, d_kwargs)

            d_kwargs["societe_id"] = target_soc_id
            new_decl = DeclarationMensuelle(**d_kwargs)
            session.add(new_decl)
            session.flush()
            new_decl_id = new_decl.id
            bkid_decl = dec_data.get("_backup_decl_id")
            if bkid_decl:
                decl_id_map[bkid_decl] = cast(Any, new_decl_id)
            if dec_data.get("_backup_orig_decl_id"):
                decl_orig_to_reconcile.append((new_decl, int(dec_data["_backup_orig_decl_id"])))
            total_restored_decls += 1

            def _cols_only(model_cls, raw_d: dict, extra_skip: tuple[str, ...] = ()) -> dict:
                allowed = {c.name for c in model_cls.__table__.columns}
                skip_set = {"id", "declaration_id", *extra_skip}
                return {k: v for k, v in raw_d.items() if k in allowed and k not in skip_set}

            # Paies mensuelles
            for pd_d in dec_data.get("paies_mensuelles", []):
                p_kwargs = _cols_only(PaieMensuelle, pd_d)
                _coerce_dates(PaieMensuelle, p_kwargs)
                p_kwargs["declaration_id"] = new_decl_id
                p_kwargs["societe_id"] = target_soc_id
                bk_t_p = pd_d.get("_backup_tier_id")
                if bk_t_p and bk_t_p in tier_id_map:
                    p_kwargs["tiers_id"] = tier_id_map[bk_t_p]
                session.add(PaieMensuelle(**p_kwargs))

            # Sous-tables 1-to-1
            if dec_data.get("tva"):
                tva_kw = _cols_only(TVA, dec_data["tva"])
                _coerce_dates(TVA, tva_kw)
                session.add(TVA(declaration_id=new_decl_id, **tva_kw))
            if dec_data.get("tfp"):
                tfp_kw = _cols_only(TFP, dec_data["tfp"])
                _coerce_dates(TFP, tfp_kw)
                session.add(TFP(declaration_id=new_decl_id, **tfp_kw))
            if dec_data.get("foprolos"):
                fop_kw = _cols_only(FOPROLOS, dec_data["foprolos"])
                _coerce_dates(FOPROLOS, fop_kw)
                session.add(FOPROLOS(declaration_id=new_decl_id, **fop_kw))
            if dec_data.get("droit_consommation"):
                dc_kwargs = _cols_only(DroitConsommation, dec_data["droit_consommation"])
                dc_kwargs["date_creation"] = _deserialize_datetime(dc_kwargs.get("date_creation")) or datetime.now()
                dc_kwargs["date_modification"] = _deserialize_datetime(dc_kwargs.get("date_modification")) or datetime.now()
                session.add(DroitConsommation(declaration_id=new_decl_id, **dc_kwargs))
            if dec_data.get("taxes_municipales"):
                tm_kwargs = _cols_only(TaxesMunicipales, dec_data["taxes_municipales"])
                tm_kwargs["created_at"] = _deserialize_datetime(tm_kwargs.get("created_at")) or datetime.now()
                tm_kwargs["updated_at"] = _deserialize_datetime(tm_kwargs.get("updated_at")) or datetime.now()
                session.add(TaxesMunicipales(declaration_id=new_decl_id, **tm_kwargs))

            # Sous-tables 1-to-N
            for tx in dec_data.get("autres_taxes_ca", []):
                tx_kw = _cols_only(AutresTaxesCA, tx)
                session.add(AutresTaxesCA(declaration_id=new_decl_id, **tx_kw))
            for tf in dec_data.get("timbre_fiscal", []):
                tf_kw = _cols_only(TimbreFiscal, tf)
                session.add(TimbreFiscal(declaration_id=new_decl_id, **tf_kw))

            # Factures d'achat (Passe 1 : sans retenue_detail_id pour éviter cycle FK)
            for fa_d in dec_data.get("factures_achat", []):
                bkid_fa = fa_d.get("_backup_fa_id")
                bkid_rd = fa_d.get("_backup_rd_id")
                bkid_tier = fa_d.get("_backup_tier_id")

                fa_kwargs = _cols_only(FactureAchat, fa_d, extra_skip=("retenue_detail_id",))
                _coerce_dates(FactureAchat, fa_kwargs)

                fa_kwargs["declaration_id"] = new_decl_id
                fa_kwargs["societe_id"] = target_soc_id
                if bkid_tier and bkid_tier in tier_id_map:
                    fa_kwargs["fournisseur_tiers_id"] = tier_id_map[bkid_tier]

                new_fa = FactureAchat(**fa_kwargs)
                session.add(new_fa)
                session.flush()

                if bkid_fa:
                    fa_id_map[bkid_fa] = cast(Any, new_fa).id
                if bkid_rd:
                    fa_to_reconcile.append((new_fa, bkid_rd))
                if fa_d.get("_backup_rapp_decl_id"):
                    fa_rapp_to_reconcile.append((new_fa, int(fa_d["_backup_rapp_decl_id"])))
                total_restored_fa += 1

            # Retenues à la source & détails
            for rs_d in dec_data.get("retenues_source", []):
                details = rs_d.get("details", [])
                rs_clean = _cols_only(RetenueSource, rs_d)
                new_rs = RetenueSource(declaration_id=new_decl_id, **rs_clean)
                session.add(new_rs)
                session.flush()

                for rd_d in details:
                    bkid_rd = rd_d.get("_backup_rd_id")
                    bkid_tier = rd_d.get("_backup_tier_id")
                    bkid_fa = rd_d.get("_backup_fa_id")

                    rd_kwargs = _cols_only(RetenueDetail, rd_d, extra_skip=("retenue_id",))
                    _coerce_dates(RetenueDetail, rd_kwargs)

                    rd_kwargs["declaration_id"] = new_decl_id
                    rd_kwargs["retenue_id"] = new_rs.id
                    if bkid_tier and bkid_tier in tier_id_map:
                        rd_kwargs["tiers_id"] = tier_id_map[bkid_tier]
                    if bkid_fa and bkid_fa in fa_id_map:
                        rd_kwargs["facture_achat_id"] = fa_id_map[bkid_fa]

                    new_rd = RetenueDetail(**rd_kwargs)
                    session.add(new_rd)
                    session.flush()
                    if bkid_fa and bkid_fa not in fa_id_map:
                        rd_to_reconcile.append((new_rd, int(bkid_fa)))
                    if rd_d.get("_backup_contrat_id"):
                        rd_contrat_to_reconcile.append((new_rd, int(rd_d["_backup_contrat_id"])))
                    if bkid_rd:
                        rd_id_map[bkid_rd] = cast(Any, new_rd).id

            # Factures de vente
            for fv_d in dec_data.get("factures_vente", []):
                bkid_fv = fv_d.get("_backup_fv_id")
                bkid_tier = fv_d.get("_backup_tier_id")
                fv_kwargs = _cols_only(FactureVente, fv_d)
                _coerce_dates(FactureVente, fv_kwargs)
                fv_kwargs["declaration_id"] = new_decl_id
                fv_kwargs["societe_id"] = target_soc_id
                if bkid_tier and bkid_tier in tier_id_map:
                    fv_kwargs["client_tiers_id"] = tier_id_map[bkid_tier]
                new_fv = FactureVente(**fv_kwargs)
                session.add(new_fv)
                if bkid_fv:
                    session.flush()
                    fv_id_map[bkid_fv] = cast(Any, new_fv).id
                total_restored_fv += 1

            # TEJ logs
            for tl_d in dec_data.get("tej_submissions", []):
                tl_kwargs = _cols_only(TejSubmissionLog, tl_d)
                if "date_soumission" in tl_kwargs:
                    tl_kwargs["date_soumission"] = _deserialize_datetime(tl_kwargs["date_soumission"]) or datetime.now()
                tl_kwargs["declaration_id"] = new_decl_id
                tl_kwargs["societe_id"] = target_soc_id
                session.add(TejSubmissionLog(**tl_kwargs))

        # ── Restauration des 14 tables métier étendues (v2.1+) ───────────────
        from models import (
            AugmentationLoyer,
            AugmentationSalariale,
            BaremePrimes,
            ChargeDiverse,
            CongeAbsence,
            ContratLocation,
            CpBanque,
            CpCompte,
            CpDocument,
            CpEchelonnement,
            DeclarationIrppIs,
            EcheanceLoyer,
            EtatResultatAnnuel,
            GrilleSalaire,
            GrilleSalaireLigne,
            GrilleSalaireVersion,
            Immobilisation,
        )

        # Contrats de location + augmentations + échéances
        contrat_id_map: Dict[int, int] = {}
        for ct_d in backup_data.get("contrats_location", []):
            bk_ct = ct_d.get("_backup_contrat_id")
            ct_kw = _cols_only_top(ContratLocation, ct_d, extra_skip=("societe_id", "bailleur_tiers_id"))
            _coerce_dates(ContratLocation, ct_kw)
            ct_kw["societe_id"] = target_soc_id
            bk_t = ct_d.get("_backup_tier_id")
            if bk_t and bk_t in tier_id_map:
                ct_kw["bailleur_tiers_id"] = tier_id_map[bk_t]
            new_ct = ContratLocation(**ct_kw)
            session.add(new_ct)
            session.flush()
            if bk_ct:
                contrat_id_map[int(bk_ct)] = cast(Any, new_ct).id
            for au_d in ct_d.get("augmentations", []):
                au_kw = _cols_only_top(AugmentationLoyer, au_d, extra_skip=("contrat_id",))
                _coerce_dates(AugmentationLoyer, au_kw)
                au_kw["contrat_id"] = new_ct.id
                session.add(AugmentationLoyer(**au_kw))
            for ec_d in ct_d.get("echeances", []):
                ec_kw = _cols_only_top(EcheanceLoyer, ec_d, extra_skip=("contrat_id", "societe_id", "facture_vente_id"))
                _coerce_dates(EcheanceLoyer, ec_kw)
                ec_kw["contrat_id"] = new_ct.id
                ec_kw["societe_id"] = target_soc_id
                bk_fv = ec_d.get("_backup_fv_id")
                if bk_fv and bk_fv in fv_id_map:
                    ec_kw["facture_vente_id"] = fv_id_map[bk_fv]
                session.add(EcheanceLoyer(**ec_kw))

        # Fiscalité annuelle & comptabilité
        for ir_d in backup_data.get("declarations_irpp_is", []):
            ir_kw = _cols_only_top(DeclarationIrppIs, ir_d, extra_skip=("societe_id",))
            _coerce_dates(DeclarationIrppIs, ir_kw)
            ir_kw["societe_id"] = target_soc_id
            session.add(DeclarationIrppIs(**ir_kw))
        for er_d in backup_data.get("etats_resultat_annuels", []):
            er_kw = _cols_only_top(EtatResultatAnnuel, er_d, extra_skip=("societe_id",))
            _coerce_dates(EtatResultatAnnuel, er_kw)
            er_kw["societe_id"] = target_soc_id
            session.add(EtatResultatAnnuel(**er_kw))
        for im_d in backup_data.get("immobilisations", []):
            im_kw = _cols_only_top(Immobilisation, im_d, extra_skip=("societe_id", "facture_achat_id"))
            _coerce_dates(Immobilisation, im_kw)
            im_kw["societe_id"] = target_soc_id
            bk_fa = im_d.get("_backup_fa_id")
            if bk_fa and bk_fa in fa_id_map:
                im_kw["facture_achat_id"] = fa_id_map[bk_fa]
            session.add(Immobilisation(**im_kw))
        for ch_d in backup_data.get("charges_diverses", []):
            ch_kw = _cols_only_top(ChargeDiverse, ch_d, extra_skip=("societe_id",))
            _coerce_dates(ChargeDiverse, ch_kw)
            ch_kw["societe_id"] = target_soc_id
            session.add(ChargeDiverse(**ch_kw))

        # Recouvrement & Contentieux (Dossiers + Documents)
        from models import DocumentRecouvrement, DossierRecouvrement
        for dos_d in backup_data.get("dossiers_recouvrement", []):
            dos_kw = _cols_only_top(
                DossierRecouvrement,
                dos_d,
                extra_skip=("societe_id", "debiteur_tiers_id", "intervenant_tiers_id", "facture_vente_ids_json"),
            )
            _coerce_dates(DossierRecouvrement, dos_kw)
            dos_kw["societe_id"] = target_soc_id
            bk_deb = dos_d.get("_backup_debiteur_tiers_id")
            if bk_deb and int(bk_deb) in tier_id_map:
                dos_kw["debiteur_tiers_id"] = tier_id_map[int(bk_deb)]
            bk_int = dos_d.get("_backup_intervenant_tiers_id")
            if bk_int and int(bk_int) in tier_id_map:
                dos_kw["intervenant_tiers_id"] = tier_id_map[int(bk_int)]
            bk_fvs = dos_d.get("_backup_fv_ids")
            if isinstance(bk_fvs, list):
                remapped_fvs = [fv_id_map[int(bk)] for bk in bk_fvs if int(bk) in fv_id_map]
                dos_kw["facture_vente_ids_json"] = json.dumps(remapped_fvs) if remapped_fvs else None
            new_dos = DossierRecouvrement(**dos_kw)
            session.add(new_dos)
            session.flush()
            for doc_d in dos_d.get("documents", []):
                doc_kw = _cols_only_top(DocumentRecouvrement, doc_d, extra_skip=("dossier_id", "societe_id"))
                _coerce_dates(DocumentRecouvrement, doc_kw)
                doc_kw["dossier_id"] = new_dos.id
                doc_kw["societe_id"] = target_soc_id
                session.add(DocumentRecouvrement(**doc_kw))

        # Comptabilité Générale SCE (Plan, Écritures + Lignes, Clôtures)
        from models import ClotureComptable, CompteComptable, EcritureComptable, LigneEcritureComptable
        for cpt_d in backup_data.get("comptes_comptables", []):
            cpt_kw = _cols_only_top(CompteComptable, cpt_d, extra_skip=("societe_id",))
            _coerce_dates(CompteComptable, cpt_kw)
            cpt_kw["societe_id"] = target_soc_id
            session.add(CompteComptable(**cpt_kw))
        for ecr_d in backup_data.get("ecritures_comptables", []):
            ecr_kw = _cols_only_top(EcritureComptable, ecr_d, extra_skip=("societe_id",))
            _coerce_dates(EcritureComptable, ecr_kw)
            ecr_kw["societe_id"] = target_soc_id
            new_ecr = EcritureComptable(**ecr_kw)
            session.add(new_ecr)
            session.flush()
            for lg_d in ecr_d.get("lignes", []):
                lg_kw = _cols_only_top(LigneEcritureComptable, lg_d, extra_skip=("ecriture_id", "societe_id"))
                _coerce_dates(LigneEcritureComptable, lg_kw)
                lg_kw["ecriture_id"] = new_ecr.id
                lg_kw["societe_id"] = target_soc_id
                session.add(LigneEcritureComptable(**lg_kw))
        for cl_d in backup_data.get("clotures_comptables", []):
            cl_kw = _cols_only_top(ClotureComptable, cl_d, extra_skip=("societe_id",))
            _coerce_dates(ClotureComptable, cl_kw)
            cl_kw["societe_id"] = target_soc_id
            session.add(ClotureComptable(**cl_kw))

        # Gestion Commerciale, Stock & Production (11 tables)
        from models import (
            Article,
            DepotStock,
            DocumentCommercial,
            FamilleArticle,
            LigneDocumentCommercial,
            LigneOrdreFabrication,
            MouvementStock,
            NomenclatureLigne,
            OrdreFabrication,
            ReglementCommercial,
            StockDepot,
        )
        famille_id_map: Dict[int, int] = {}
        # Passe 1 : familles racines (parent_id=None), Passe 2 : sous-familles
        fam_raw = backup_data.get("familles_articles", [])
        for pass_sub in (False, True):
            for fm_d in fam_raw:
                is_sub = fm_d.get("parent_id") is not None
                if is_sub != pass_sub:
                    continue
                orig_id = fm_d.get("_orig_id")
                fm_kw = _cols_only_top(FamilleArticle, fm_d, extra_skip=("societe_id", "parent_id"))
                _coerce_dates(FamilleArticle, fm_kw)
                fm_kw["societe_id"] = target_soc_id
                if is_sub and int(fm_d["parent_id"]) in famille_id_map:
                    fm_kw["parent_id"] = famille_id_map[int(fm_d["parent_id"])]
                nfm: Any = FamilleArticle(**fm_kw)
                session.add(nfm)
                session.flush()
                if orig_id is not None:
                    famille_id_map[int(orig_id)] = int(nfm.id)

        depot_id_map: Dict[int, int] = {}
        for dep_d in backup_data.get("depots_stock", []):
            orig_id = dep_d.get("_orig_id")
            dep_kw = _cols_only_top(DepotStock, dep_d, extra_skip=("societe_id",))
            _coerce_dates(DepotStock, dep_kw)
            dep_kw["societe_id"] = target_soc_id
            nd: Any = DepotStock(**dep_kw)
            session.add(nd)
            session.flush()
            if orig_id is not None:
                depot_id_map[int(orig_id)] = int(nd.id)

        article_id_map: Dict[int, int] = {}
        for art_d in backup_data.get("articles", []):
            orig_id = art_d.get("_orig_id")
            art_kw = _cols_only_top(Article, art_d, extra_skip=("societe_id", "fournisseur_defaut_tiers_id", "famille_id", "sous_famille_id"))
            _coerce_dates(Article, art_kw)
            art_kw["societe_id"] = target_soc_id
            ft = art_d.get("fournisseur_defaut_tiers_id")
            if ft is not None and int(ft) in tier_id_map:
                art_kw["fournisseur_defaut_tiers_id"] = tier_id_map[int(ft)]
            if art_d.get("famille_id") is not None and int(art_d["famille_id"]) in famille_id_map:
                art_kw["famille_id"] = famille_id_map[int(art_d["famille_id"])]
            if art_d.get("sous_famille_id") is not None and int(art_d["sous_famille_id"]) in famille_id_map:
                art_kw["sous_famille_id"] = famille_id_map[int(art_d["sous_famille_id"])]
            na: Any = Article(**art_kw)
            session.add(na)
            session.flush()
            if orig_id is not None:
                article_id_map[int(orig_id)] = int(na.id)

        for sd_d in backup_data.get("stocks_depots", []):
            aid = sd_d.get("article_id")
            did = sd_d.get("depot_id")
            if aid is None or did is None or int(aid) not in article_id_map or int(did) not in depot_id_map:
                continue
            sd_kw = _cols_only_top(StockDepot, sd_d, extra_skip=("societe_id", "article_id", "depot_id"))
            _coerce_dates(StockDepot, sd_kw)
            sd_kw["societe_id"] = target_soc_id
            sd_kw["article_id"] = article_id_map[int(aid)]
            sd_kw["depot_id"] = depot_id_map[int(did)]
            session.add(StockDepot(**sd_kw))

        for nl_d in backup_data.get("nomenclatures_lignes", []):
            pf = nl_d.get("produit_fini_id")
            cp = nl_d.get("composant_id")
            if pf is None or cp is None or int(pf) not in article_id_map or int(cp) not in article_id_map:
                continue
            nl_kw = _cols_only_top(NomenclatureLigne, nl_d, extra_skip=("societe_id", "produit_fini_id", "composant_id"))
            nl_kw["societe_id"] = target_soc_id
            nl_kw["produit_fini_id"] = article_id_map[int(pf)]
            nl_kw["composant_id"] = article_id_map[int(cp)]
            session.add(NomenclatureLigne(**nl_kw))

        doc_comm_id_map: Dict[int, int] = {}
        for dc_d in backup_data.get("documents_commerciaux", []):
            orig_id = dc_d.get("_orig_id")
            dc_kw = _cols_only_top(
                DocumentCommercial, dc_d,
                extra_skip=("societe_id", "depot_id", "tiers_id", "source_doc_id", "facture_vente_id", "facture_achat_id", "declaration_id"),
            )
            _coerce_dates(DocumentCommercial, dc_kw)
            dc_kw["societe_id"] = target_soc_id
            if dc_d.get("depot_id") is not None and int(dc_d["depot_id"]) in depot_id_map:
                dc_kw["depot_id"] = depot_id_map[int(dc_d["depot_id"])]
            if dc_d.get("tiers_id") is not None and int(dc_d["tiers_id"]) in tier_id_map:
                dc_kw["tiers_id"] = tier_id_map[int(dc_d["tiers_id"])]
            if dc_d.get("source_doc_id") is not None and int(dc_d["source_doc_id"]) in doc_comm_id_map:
                dc_kw["source_doc_id"] = doc_comm_id_map[int(dc_d["source_doc_id"])]
            if dc_d.get("facture_vente_id") is not None and int(dc_d["facture_vente_id"]) in fv_id_map:
                dc_kw["facture_vente_id"] = fv_id_map[int(dc_d["facture_vente_id"])]
            ndc: Any = DocumentCommercial(**dc_kw)
            session.add(ndc)
            session.flush()
            if orig_id is not None:
                doc_comm_id_map[int(orig_id)] = int(ndc.id)
            for lg_d in dc_d.get("lignes", []):
                lg_kw = _cols_only_top(LigneDocumentCommercial, lg_d, extra_skip=("document_id", "societe_id", "article_id"))
                lg_kw["document_id"] = ndc.id
                lg_kw["societe_id"] = target_soc_id
                if lg_d.get("article_id") is not None and int(lg_d["article_id"]) in article_id_map:
                    lg_kw["article_id"] = article_id_map[int(lg_d["article_id"])]
                session.add(LigneDocumentCommercial(**lg_kw))

        for rc_d in backup_data.get("reglements_commerciaux", []):
            rc_kw = _cols_only_top(
                ReglementCommercial, rc_d,
                extra_skip=("societe_id", "tiers_id", "moyen_paiement_id", "retenue_detail_id"),
            )
            _coerce_dates(ReglementCommercial, rc_kw)
            rc_kw["societe_id"] = target_soc_id
            if rc_d.get("tiers_id") is not None and int(rc_d["tiers_id"]) in tier_id_map:
                rc_kw["tiers_id"] = tier_id_map[int(rc_d["tiers_id"])]
            session.add(ReglementCommercial(**rc_kw))

        of_id_map: Dict[int, int] = {}
        for of_d in backup_data.get("ordres_fabrication", []):
            orig_id = of_d.get("_orig_id")
            pf = of_d.get("article_pf_id")
            if pf is None or int(pf) not in article_id_map:
                continue
            of_kw = _cols_only_top(
                OrdreFabrication, of_d,
                extra_skip=("societe_id", "article_pf_id", "depot_mp_id", "depot_pf_id", "document_vente_source_id"),
            )
            _coerce_dates(OrdreFabrication, of_kw)
            of_kw["societe_id"] = target_soc_id
            of_kw["article_pf_id"] = article_id_map[int(pf)]
            if of_d.get("depot_mp_id") is not None and int(of_d["depot_mp_id"]) in depot_id_map:
                of_kw["depot_mp_id"] = depot_id_map[int(of_d["depot_mp_id"])]
            if of_d.get("depot_pf_id") is not None and int(of_d["depot_pf_id"]) in depot_id_map:
                of_kw["depot_pf_id"] = depot_id_map[int(of_d["depot_pf_id"])]
            if of_d.get("document_vente_source_id") is not None and int(of_d["document_vente_source_id"]) in doc_comm_id_map:
                of_kw["document_vente_source_id"] = doc_comm_id_map[int(of_d["document_vente_source_id"])]
            nof: Any = OrdreFabrication(**of_kw)
            session.add(nof)
            session.flush()
            if orig_id is not None:
                of_id_map[int(orig_id)] = int(nof.id)
            for lgo_d in of_d.get("lignes", []):
                mp = lgo_d.get("article_mp_id")
                if mp is None or int(mp) not in article_id_map:
                    continue
                lgo_kw = _cols_only_top(LigneOrdreFabrication, lgo_d, extra_skip=("ordre_fabrication_id", "article_mp_id"))
                lgo_kw["ordre_fabrication_id"] = nof.id
                lgo_kw["article_mp_id"] = article_id_map[int(mp)]
                session.add(LigneOrdreFabrication(**lgo_kw))

        for ms_d in backup_data.get("mouvements_stock", []):
            aid = ms_d.get("article_id")
            did = ms_d.get("depot_id")
            if aid is None or did is None or int(aid) not in article_id_map or int(did) not in depot_id_map:
                continue
            ms_kw = _cols_only_top(
                MouvementStock, ms_d,
                extra_skip=("societe_id", "article_id", "depot_id", "document_id", "ordre_fabrication_id"),
            )
            _coerce_dates(MouvementStock, ms_kw)
            ms_kw["societe_id"] = target_soc_id
            ms_kw["article_id"] = article_id_map[int(aid)]
            ms_kw["depot_id"] = depot_id_map[int(did)]
            if ms_d.get("document_id") is not None and int(ms_d["document_id"]) in doc_comm_id_map:
                ms_kw["document_id"] = doc_comm_id_map[int(ms_d["document_id"])]
            if ms_d.get("ordre_fabrication_id") is not None and int(ms_d["ordre_fabrication_id"]) in of_id_map:
                ms_kw["ordre_fabrication_id"] = of_id_map[int(ms_d["ordre_fabrication_id"])]
            session.add(MouvementStock(**ms_kw))

        from models import CoucheStock
        for cs_d in backup_data.get("couches_stock", []):
            aid = cs_d.get("article_id")
            did = cs_d.get("depot_id")
            if aid is None or did is None or int(aid) not in article_id_map or int(did) not in depot_id_map:
                continue
            cs_kw = _cols_only_top(CoucheStock, cs_d, extra_skip=("societe_id", "article_id", "depot_id", "mouvement_entree_id"))
            _coerce_dates(CoucheStock, cs_kw)
            cs_kw["societe_id"] = target_soc_id
            cs_kw["article_id"] = article_id_map[int(aid)]
            cs_kw["depot_id"] = depot_id_map[int(did)]
            session.add(CoucheStock(**cs_kw))

        from models import BonTransfert, LigneBonTransfert
        for bt_d in backup_data.get("bons_transfert", []):
            src_d = bt_d.get("depot_source_id")
            dst_d = bt_d.get("depot_dest_id")
            if src_d is None or dst_d is None or int(src_d) not in depot_id_map or int(dst_d) not in depot_id_map:
                continue
            bt_kw = _cols_only_top(BonTransfert, bt_d, extra_skip=("societe_id", "depot_source_id", "depot_dest_id", "lignes"))
            _coerce_dates(BonTransfert, bt_kw)
            bt_kw["societe_id"] = target_soc_id
            bt_kw["depot_source_id"] = depot_id_map[int(src_d)]
            bt_kw["depot_dest_id"] = depot_id_map[int(dst_d)]
            nbt: Any = BonTransfert(**bt_kw)
            session.add(nbt)
            session.flush()
            for lg_d in bt_d.get("lignes", []):
                aid = lg_d.get("article_id")
                if aid is None or int(aid) not in article_id_map:
                    continue
                lg_kw = _cols_only_top(LigneBonTransfert, lg_d, extra_skip=("societe_id", "bon_transfert_id", "article_id"))
                _coerce_dates(LigneBonTransfert, lg_kw)
                lg_kw["societe_id"] = target_soc_id
                lg_kw["bon_transfert_id"] = int(nbt.id)
                lg_kw["article_id"] = article_id_map[int(aid)]
                session.add(LigneBonTransfert(**lg_kw))

        from models import SuspensionTiers
        for st_d in backup_data.get("suspensions_tiers", []):
            tid_s = st_d.get("tiers_id")
            if tid_s is None or int(tid_s) not in tier_id_map:
                continue
            st_kw = _cols_only_top(SuspensionTiers, st_d, extra_skip=("societe_id", "tiers_id"))
            _coerce_dates(SuspensionTiers, st_kw)
            st_kw["societe_id"] = target_soc_id
            st_kw["tiers_id"] = tier_id_map[int(tid_s)]
            session.add(SuspensionTiers(**st_kw))

        from models import LigneRemiseBanque, RemiseBanque
        for rb_d in backup_data.get("remises_banque", []):
            rb_kw = _cols_only_top(RemiseBanque, rb_d, extra_skip=("societe_id", "lignes"))
            _coerce_dates(RemiseBanque, rb_kw)
            rb_kw["societe_id"] = target_soc_id
            nrb: Any = RemiseBanque(**rb_kw)
            session.add(nrb)
            session.flush()
            for lg_d in rb_d.get("lignes", []):
                lg_kw = _cols_only_top(LigneRemiseBanque, lg_d, extra_skip=("societe_id", "remise_id", "reglement_commercial_id"))
                _coerce_dates(LigneRemiseBanque, lg_kw)
                lg_kw["societe_id"] = target_soc_id
                lg_kw["remise_id"] = int(nrb.id)
                session.add(LigneRemiseBanque(**lg_kw))

        from models import LigneListePrix, ListePrix, PromotionCommerciale
        for lp_d in backup_data.get("listes_prix", []):
            lp_kw = _cols_only_top(ListePrix, lp_d, extra_skip=("societe_id", "tiers_id", "depot_id", "lignes"))
            _coerce_dates(ListePrix, lp_kw)
            lp_kw["societe_id"] = target_soc_id
            if lp_d.get("tiers_id") is not None and int(lp_d["tiers_id"]) in tier_id_map:
                lp_kw["tiers_id"] = tier_id_map[int(lp_d["tiers_id"])]
            if lp_d.get("depot_id") is not None and int(lp_d["depot_id"]) in depot_id_map:
                lp_kw["depot_id"] = depot_id_map[int(lp_d["depot_id"])]
            nlp: Any = ListePrix(**lp_kw)
            session.add(nlp)
            session.flush()
            for lg_d in lp_d.get("lignes", []):
                lg_kw = _cols_only_top(LigneListePrix, lg_d, extra_skip=("societe_id", "liste_prix_id", "article_id", "famille_id"))
                lg_kw["societe_id"] = target_soc_id
                lg_kw["liste_prix_id"] = int(nlp.id)
                if lg_d.get("article_id") is not None and int(lg_d["article_id"]) in article_id_map:
                    lg_kw["article_id"] = article_id_map[int(lg_d["article_id"])]
                if lg_d.get("famille_id") is not None and int(lg_d["famille_id"]) in famille_id_map:
                    lg_kw["famille_id"] = famille_id_map[int(lg_d["famille_id"])]
                session.add(LigneListePrix(**lg_kw))

        for pr_d in backup_data.get("promotions_commerciales", []):
            pr_kw = _cols_only_top(PromotionCommerciale, pr_d, extra_skip=("societe_id", "tiers_id", "depot_id", "article_id", "famille_id"))
            _coerce_dates(PromotionCommerciale, pr_kw)
            pr_kw["societe_id"] = target_soc_id
            if pr_d.get("tiers_id") is not None and int(pr_d["tiers_id"]) in tier_id_map:
                pr_kw["tiers_id"] = tier_id_map[int(pr_d["tiers_id"])]
            if pr_d.get("depot_id") is not None and int(pr_d["depot_id"]) in depot_id_map:
                pr_kw["depot_id"] = depot_id_map[int(pr_d["depot_id"])]
            if pr_d.get("article_id") is not None and int(pr_d["article_id"]) in article_id_map:
                pr_kw["article_id"] = article_id_map[int(pr_d["article_id"])]
            if pr_d.get("famille_id") is not None and int(pr_d["famille_id"]) in famille_id_map:
                pr_kw["famille_id"] = famille_id_map[int(pr_d["famille_id"])]
            session.add(PromotionCommerciale(**pr_kw))

        # Liquidité multi-magasins & multi-caisses
        from models import CaissePoste, MouvementCaisse, SessionCaisse
        caisse_id_map: Dict[int, int] = {}
        for cp_d in backup_data.get("caisses_postes", []):
            orig_id = cp_d.get("_orig_id")
            did = cp_d.get("depot_id")
            if did is None or int(did) not in depot_id_map:
                continue
            cp_kw = _cols_only_top(CaissePoste, cp_d, extra_skip=("societe_id", "depot_id"))
            _coerce_dates(CaissePoste, cp_kw)
            cp_kw["societe_id"] = target_soc_id
            cp_kw["depot_id"] = depot_id_map[int(did)]
            ncp: Any = CaissePoste(**cp_kw)
            session.add(ncp)
            session.flush()
            if orig_id is not None:
                caisse_id_map[int(orig_id)] = int(ncp.id)

        session_caisse_id_map: Dict[int, int] = {}
        for sc_d in backup_data.get("sessions_caisse", []):
            orig_id = sc_d.get("_orig_id")
            did = sc_d.get("depot_id")
            cid = sc_d.get("caisse_id")
            if did is None or cid is None or int(did) not in depot_id_map or int(cid) not in caisse_id_map:
                continue
            sc_kw = _cols_only_top(SessionCaisse, sc_d, extra_skip=("societe_id", "depot_id", "caisse_id"))
            _coerce_dates(SessionCaisse, sc_kw)
            sc_kw["societe_id"] = target_soc_id
            sc_kw["depot_id"] = depot_id_map[int(did)]
            sc_kw["caisse_id"] = caisse_id_map[int(cid)]
            nsc: Any = SessionCaisse(**sc_kw)
            session.add(nsc)
            session.flush()
            if orig_id is not None:
                session_caisse_id_map[int(orig_id)] = int(nsc.id)

        for mc_d in backup_data.get("mouvements_caisse", []):
            did = mc_d.get("depot_id")
            cid = mc_d.get("caisse_id")
            if did is None or cid is None or int(did) not in depot_id_map or int(cid) not in caisse_id_map:
                continue
            mc_kw = _cols_only_top(MouvementCaisse, mc_d, extra_skip=("societe_id", "depot_id", "caisse_id", "session_caisse_id"))
            _coerce_dates(MouvementCaisse, mc_kw)
            mc_kw["societe_id"] = target_soc_id
            mc_kw["depot_id"] = depot_id_map[int(did)]
            mc_kw["caisse_id"] = caisse_id_map[int(cid)]
            if mc_d.get("session_caisse_id") is not None and int(mc_d["session_caisse_id"]) in session_caisse_id_map:
                mc_kw["session_caisse_id"] = session_caisse_id_map[int(mc_d["session_caisse_id"])]
            session.add(MouvementCaisse(**mc_kw))

        # Pack Restauration
        from models import (
            CommandeTable,
            LigneCommandeTable,
            PostePreparation,
            ServeurRestaurant,
            TableRestaurant,
            ZoneSalle,
        )
        zone_salle_id_map: Dict[int, int] = {}
        for zs_d in backup_data.get("zones_salle", []):
            orig_id = zs_d.get("_orig_id")
            zs_kw = _cols_only_top(ZoneSalle, zs_d, extra_skip=("societe_id",))
            _coerce_dates(ZoneSalle, zs_kw)
            zs_kw["societe_id"] = target_soc_id
            nzs: Any = ZoneSalle(**zs_kw)
            session.add(nzs)
            session.flush()
            if orig_id is not None:
                zone_salle_id_map[int(orig_id)] = int(nzs.id)

        serveur_resto_id_map: Dict[int, int] = {}
        for sr_d in backup_data.get("serveurs_restaurant", []):
            orig_id = sr_d.get("_orig_id")
            sr_kw = _cols_only_top(ServeurRestaurant, sr_d, extra_skip=("societe_id",))
            _coerce_dates(ServeurRestaurant, sr_kw)
            sr_kw["societe_id"] = target_soc_id
            nsr: Any = ServeurRestaurant(**sr_kw)
            session.add(nsr)
            session.flush()
            if orig_id is not None:
                serveur_resto_id_map[int(orig_id)] = int(nsr.id)

        table_resto_id_map: Dict[int, int] = {}
        for tr_d in backup_data.get("tables_restaurant", []):
            orig_id = tr_d.get("_orig_id")
            zid = tr_d.get("zone_id")
            if zid is None or int(zid) not in zone_salle_id_map:
                continue
            tr_kw = _cols_only_top(TableRestaurant, tr_d, extra_skip=("societe_id", "zone_id"))
            _coerce_dates(TableRestaurant, tr_kw)
            tr_kw["societe_id"] = target_soc_id
            tr_kw["zone_id"] = zone_salle_id_map[int(zid)]
            ntr: Any = TableRestaurant(**tr_kw)
            session.add(ntr)
            session.flush()
            if orig_id is not None:
                table_resto_id_map[int(orig_id)] = int(ntr.id)

        for pp_d in backup_data.get("postes_preparation", []):
            pp_kw = _cols_only_top(PostePreparation, pp_d, extra_skip=("societe_id", "zone_id"))
            _coerce_dates(PostePreparation, pp_kw)
            pp_kw["societe_id"] = target_soc_id
            if pp_d.get("zone_id") is not None and int(pp_d["zone_id"]) in zone_salle_id_map:
                pp_kw["zone_id"] = zone_salle_id_map[int(pp_d["zone_id"])]
            session.add(PostePreparation(**pp_kw))

        for ct_d in backup_data.get("commandes_tables", []):
            tid = ct_d.get("table_id")
            if tid is None or int(tid) not in table_resto_id_map:
                continue
            ct_kw = _cols_only_top(
                CommandeTable, ct_d,
                extra_skip=("societe_id", "table_id", "serveur_id", "depot_id", "caisse_id"),
            )
            _coerce_dates(CommandeTable, ct_kw)
            ct_kw["societe_id"] = target_soc_id
            ct_kw["table_id"] = table_resto_id_map[int(tid)]
            if ct_d.get("serveur_id") is not None and int(ct_d["serveur_id"]) in serveur_resto_id_map:
                ct_kw["serveur_id"] = serveur_resto_id_map[int(ct_d["serveur_id"])]
            if ct_d.get("depot_id") is not None and int(ct_d["depot_id"]) in depot_id_map:
                ct_kw["depot_id"] = depot_id_map[int(ct_d["depot_id"])]
            if ct_d.get("caisse_id") is not None and int(ct_d["caisse_id"]) in caisse_id_map:
                ct_kw["caisse_id"] = caisse_id_map[int(ct_d["caisse_id"])]
            nct: Any = CommandeTable(**ct_kw)
            session.add(nct)
            session.flush()
            for lg_d in ct_d.get("lignes", []):
                lg_kw = _cols_only_top(LigneCommandeTable, lg_d, extra_skip=("societe_id", "commande_id", "article_id"))
                _coerce_dates(LigneCommandeTable, lg_kw)
                lg_kw["societe_id"] = target_soc_id
                lg_kw["commande_id"] = int(nct.id)
                if lg_d.get("article_id") is not None and int(lg_d["article_id"]) in article_id_map:
                    lg_kw["article_id"] = article_id_map[int(lg_d["article_id"])]
                session.add(LigneCommandeTable(**lg_kw))

        from models import SoucheNumerotation
        for sn_d in backup_data.get("souches_numerotation", []):
            sn_kw = _cols_only_top(SoucheNumerotation, sn_d, extra_skip=("societe_id", "depot_id", "caisse_id"))
            _coerce_dates(SoucheNumerotation, sn_kw)
            sn_kw["societe_id"] = target_soc_id
            if sn_d.get("depot_id") is not None and int(sn_d["depot_id"]) in depot_id_map:
                sn_kw["depot_id"] = depot_id_map[int(sn_d["depot_id"])]
            if sn_d.get("caisse_id") is not None and int(sn_d["caisse_id"]) in caisse_id_map:
                sn_kw["caisse_id"] = caisse_id_map[int(sn_d["caisse_id"])]
            session.add(SoucheNumerotation(**sn_kw))

        from models import CommercialVendeur, RegleCommission
        comm_id_map: Dict[int, int] = {}
        for cm_d in backup_data.get("commerciaux", []):
            orig_id = cm_d.get("_orig_id")
            cm_kw = _cols_only_top(CommercialVendeur, cm_d, extra_skip=("societe_id", "tiers_id", "depot_id"))
            _coerce_dates(CommercialVendeur, cm_kw)
            cm_kw["societe_id"] = target_soc_id
            if cm_d.get("tiers_id") is not None and int(cm_d["tiers_id"]) in tier_id_map:
                cm_kw["tiers_id"] = tier_id_map[int(cm_d["tiers_id"])]
            if cm_d.get("depot_id") is not None and int(cm_d["depot_id"]) in depot_id_map:
                cm_kw["depot_id"] = depot_id_map[int(cm_d["depot_id"])]
            ncm: Any = CommercialVendeur(**cm_kw)
            session.add(ncm)
            session.flush()
            if orig_id is not None:
                comm_id_map[int(orig_id)] = int(ncm.id)

        for rc_d in backup_data.get("regles_commissions", []):
            rc_kw = _cols_only_top(RegleCommission, rc_d, extra_skip=("societe_id", "commercial_id", "famille_id", "article_id"))
            _coerce_dates(RegleCommission, rc_kw)
            rc_kw["societe_id"] = target_soc_id
            if rc_d.get("commercial_id") is not None and int(rc_d["commercial_id"]) in comm_id_map:
                rc_kw["commercial_id"] = comm_id_map[int(rc_d["commercial_id"])]
            if rc_d.get("famille_id") is not None and int(rc_d["famille_id"]) in famille_id_map:
                rc_kw["famille_id"] = famille_id_map[int(rc_d["famille_id"])]
            if rc_d.get("article_id") is not None and int(rc_d["article_id"]) in article_id_map:
                rc_kw["article_id"] = article_id_map[int(rc_d["article_id"])]
            session.add(RegleCommission(**rc_kw))

        from models import DemandeModificationBC
        for dm_d in backup_data.get("demandes_modif_bc", []):
            bc_old = dm_d.get("bc_document_id")
            if bc_old is None or int(bc_old) not in doc_comm_id_map:
                continue
            dm_kw = _cols_only_top(DemandeModificationBC, dm_d, extra_skip=("societe_id", "bc_document_id"))
            _coerce_dates(DemandeModificationBC, dm_kw)
            dm_kw["societe_id"] = target_soc_id
            dm_kw["bc_document_id"] = doc_comm_id_map[int(bc_old)]
            session.add(DemandeModificationBC(**dm_kw))

        from models import DemandeDerogationProduction
        for dd_d in backup_data.get("demandes_derogation_prod", []):
            bc_old = dd_d.get("bc_document_id")
            if bc_old is None or int(bc_old) not in doc_comm_id_map:
                continue
            dd_kw = _cols_only_top(DemandeDerogationProduction, dd_d, extra_skip=("societe_id", "bc_document_id"))
            _coerce_dates(DemandeDerogationProduction, dd_kw)
            dd_kw["societe_id"] = target_soc_id
            dd_kw["bc_document_id"] = doc_comm_id_map[int(bc_old)]
            session.add(DemandeDerogationProduction(**dd_kw))

        from models import AbonnementCommercial, LotSerieStock
        for ls_d in backup_data.get("lots_series_stock", []):
            a_old = ls_d.get("article_id")
            d_old = ls_d.get("depot_id")
            if a_old is None or d_old is None or int(a_old) not in article_id_map or int(d_old) not in depot_id_map:
                continue
            ls_kw = _cols_only_top(LotSerieStock, ls_d, extra_skip=("societe_id", "article_id", "depot_id"))
            _coerce_dates(LotSerieStock, ls_kw)
            ls_kw["societe_id"] = target_soc_id
            ls_kw["article_id"] = article_id_map[int(a_old)]
            ls_kw["depot_id"] = depot_id_map[int(d_old)]
            session.add(LotSerieStock(**ls_kw))

        for ab_d in backup_data.get("abonnements_commerciaux", []):
            ab_kw = _cols_only_top(AbonnementCommercial, ab_d, extra_skip=("societe_id", "tiers_id", "depot_id", "commercial_id"))
            _coerce_dates(AbonnementCommercial, ab_kw)
            ab_kw["societe_id"] = target_soc_id
            if ab_d.get("tiers_id") is not None and int(ab_d["tiers_id"]) in tier_id_map:
                ab_kw["tiers_id"] = tier_id_map[int(ab_d["tiers_id"])]
            if ab_d.get("depot_id") is not None and int(ab_d["depot_id"]) in depot_id_map:
                ab_kw["depot_id"] = depot_id_map[int(ab_d["depot_id"])]
            if ab_d.get("commercial_id") is not None and int(ab_d["commercial_id"]) in comm_id_map:
                ab_kw["commercial_id"] = comm_id_map[int(ab_d["commercial_id"])]
            session.add(AbonnementCommercial(**ab_kw))

        # Restauration Phases 2, 3, 4 Sage 100
        from models import (
            AvancePretSalarie,
            AxeAnalytique,
            ContratTravailRH,
            LigneReleveBancaire,
            ModeleEcritureComptable,
            ReleveBancaire,
            SectionAnalytique,
            TauxChangeDevise,
        )
        for rb_d in backup_data.get("releves_bancaires", []):
            rb_kw = _cols_only_top(ReleveBancaire, rb_d, extra_skip=("societe_id",))
            _coerce_dates(ReleveBancaire, rb_kw)
            rb_kw["societe_id"] = target_soc_id
            new_rb: Any = ReleveBancaire(**rb_kw)
            session.add(new_rb)
            session.flush()
            for lg_d in rb_d.get("lignes", []):
                lg_kw = _cols_only_top(LigneReleveBancaire, lg_d, extra_skip=("releve_id", "societe_id", "ligne_ecriture_id"))
                _coerce_dates(LigneReleveBancaire, lg_kw)
                lg_kw["releve_id"] = new_rb.id
                lg_kw["societe_id"] = target_soc_id
                session.add(LigneReleveBancaire(**lg_kw))

        section_id_map: Dict[int, int] = {}
        for ax_d in backup_data.get("axes_analytiques", []):
            ax_kw = _cols_only_top(AxeAnalytique, ax_d, extra_skip=("societe_id",))
            _coerce_dates(AxeAnalytique, ax_kw)
            ax_kw["societe_id"] = target_soc_id
            new_ax: Any = AxeAnalytique(**ax_kw)
            session.add(new_ax)
            session.flush()
            for sec_d in ax_d.get("sections", []):
                orig_sid = sec_d.get("_orig_id")
                sec_kw = _cols_only_top(SectionAnalytique, sec_d, extra_skip=("axe_id", "societe_id"))
                _coerce_dates(SectionAnalytique, sec_kw)
                sec_kw["axe_id"] = new_ax.id
                sec_kw["societe_id"] = target_soc_id
                new_sec: Any = SectionAnalytique(**sec_kw)
                session.add(new_sec)
                session.flush()
                if orig_sid is not None:
                    section_id_map[int(orig_sid)] = int(new_sec.id)

        from models import BudgetAnalytique
        for ba_d in backup_data.get("budgets_analytiques", []):
            orig_sid = ba_d.get("section_id")
            if orig_sid is None or int(orig_sid) not in section_id_map:
                continue
            ba_kw = _cols_only_top(BudgetAnalytique, ba_d, extra_skip=("societe_id", "section_id"))
            _coerce_dates(BudgetAnalytique, ba_kw)
            ba_kw["societe_id"] = target_soc_id
            ba_kw["section_id"] = section_id_map[int(orig_sid)]
            session.add(BudgetAnalytique(**ba_kw))

        for me_d in backup_data.get("modeles_ecritures_comptables", []):
            me_kw = _cols_only_top(ModeleEcritureComptable, me_d, extra_skip=("societe_id", "derniere_ecriture_id"))
            _coerce_dates(ModeleEcritureComptable, me_kw)
            me_kw["societe_id"] = target_soc_id
            session.add(ModeleEcritureComptable(**me_kw))

        for av_d in backup_data.get("avances_prets_salaries", []):
            t_old = av_d.get("tiers_id")
            if t_old is None or int(t_old) not in tier_id_map:
                continue
            av_kw = _cols_only_top(AvancePretSalarie, av_d, extra_skip=("societe_id", "tiers_id"))
            _coerce_dates(AvancePretSalarie, av_kw)
            av_kw["societe_id"] = target_soc_id
            av_kw["tiers_id"] = tier_id_map[int(t_old)]
            session.add(AvancePretSalarie(**av_kw))

        for cr_d in backup_data.get("contrats_travail_rh", []):
            t_old = cr_d.get("tiers_id")
            if t_old is None or int(t_old) not in tier_id_map:
                continue
            cr_kw = _cols_only_top(ContratTravailRH, cr_d, extra_skip=("societe_id", "tiers_id"))
            _coerce_dates(ContratTravailRH, cr_kw)
            cr_kw["societe_id"] = target_soc_id
            cr_kw["tiers_id"] = tier_id_map[int(t_old)]
            session.add(ContratTravailRH(**cr_kw))

        for tc_d in backup_data.get("taux_change_devises", []):
            tc_kw = _cols_only_top(TauxChangeDevise, tc_d, extra_skip=("societe_id",))
            _coerce_dates(TauxChangeDevise, tc_kw)
            tc_kw["societe_id"] = target_soc_id
            session.add(TauxChangeDevise(**tc_kw))

        # RH : Grilles, Barèmes primes, Augmentations, Congés
        grille_id_map: Dict[int, int] = {}
        orig_grille_id_map: Dict[int, int] = {}
        for gr_d in backup_data.get("grilles_salaires", []):
            bk_gr = gr_d.get("_backup_grille_id")
            orig_gr_id = gr_d.get("_orig_grille_id")
            gr_kw = _cols_only_top(GrilleSalaire, gr_d, extra_skip=("societe_id",))
            _coerce_dates(GrilleSalaire, gr_kw)
            gr_kw["societe_id"] = target_soc_id
            new_gr = GrilleSalaire(**gr_kw)
            session.add(new_gr)
            session.flush()
            new_gr_id = cast(Any, new_gr).id
            if bk_gr:
                grille_id_map[int(bk_gr)] = new_gr_id
            if orig_gr_id is not None:
                orig_grille_id_map[int(orig_gr_id)] = new_gr_id
            for lg_d in gr_d.get("lignes", []):
                lg_kw = _cols_only_top(GrilleSalaireLigne, lg_d, extra_skip=("grille_id",))
                _coerce_dates(GrilleSalaireLigne, lg_kw)
                lg_kw["grille_id"] = new_gr.id
                session.add(GrilleSalaireLigne(**lg_kw))
            for v_d in gr_d.get("versions", []):
                v_kw = _cols_only_top(GrilleSalaireVersion, v_d, extra_skip=("grille_id",))
                _coerce_dates(GrilleSalaireVersion, v_kw)
                v_kw["grille_id"] = new_gr.id
                session.add(GrilleSalaireVersion(**v_kw))

        # Remapper Societe.grille_salaire_id et Tiers.grille_salaire_id si présents
        if orig_grille_id_map:
            soc_orig_gr = (backup_data.get("societe") or {}).get("_orig_grille_salaire_id")
            if soc_orig_gr is not None and int(soc_orig_gr) in orig_grille_id_map:
                cast(Any, target_soc).grille_salaire_id = orig_grille_id_map[int(soc_orig_gr)]
            for td in backup_data.get("tiers", []):
                bk_tid = td.get("_backup_tier_id")
                t_orig_gr = td.get("_orig_grille_salaire_id")
                if bk_tid and bk_tid in tier_id_map and t_orig_gr is not None and int(t_orig_gr) in orig_grille_id_map:
                    t_rest = session.get(Tiers, tier_id_map[bk_tid])
                    if t_rest is not None:
                        cast(Any, t_rest).grille_salaire_id = orig_grille_id_map[int(t_orig_gr)]

        for bp_d in backup_data.get("baremes_primes", []):
            bp_kw = _cols_only_top(BaremePrimes, bp_d, extra_skip=("societe_id", "grille_salaire_id"))
            _coerce_dates(BaremePrimes, bp_kw)
            bp_kw["societe_id"] = target_soc_id
            bk_gr = bp_d.get("_backup_grille_id")
            if bk_gr and int(bk_gr) in grille_id_map:
                bp_kw["grille_salaire_id"] = grille_id_map[int(bk_gr)]
            session.add(BaremePrimes(**bp_kw))

        for ag_d in backup_data.get("augmentations_salariales", []):
            bk_t = ag_d.get("_backup_tier_id")
            if not (bk_t and bk_t in tier_id_map):
                continue
            ag_kw = _cols_only_top(AugmentationSalariale, ag_d, extra_skip=("societe_id", "tiers_id"))
            _coerce_dates(AugmentationSalariale, ag_kw)
            ag_kw["societe_id"] = target_soc_id
            ag_kw["tiers_id"] = tier_id_map[bk_t]
            session.add(AugmentationSalariale(**ag_kw))

        for cg_d in backup_data.get("conges_absences", []):
            bk_t = cg_d.get("_backup_tier_id")
            if not (bk_t and bk_t in tier_id_map):
                continue
            cg_kw = _cols_only_top(CongeAbsence, cg_d, extra_skip=("societe_id", "tiers_id"))
            _coerce_dates(CongeAbsence, cg_kw)
            cg_kw["societe_id"] = target_soc_id
            cg_kw["tiers_id"] = tier_id_map[bk_t]
            session.add(CongeAbsence(**cg_kw))

        # Moyens de paiement (Comptes bancaires, Échelonnements, Documents)
        compte_id_map: Dict[int, int] = {}
        for cp_d in backup_data.get("cp_comptes", []):
            bk_cp = cp_d.get("_backup_compte_id")
            bn_nom = str(cp_d.get("_banque_nom") or "").strip() or "Banque"
            bq = session.query(CpBanque).filter_by(nom=bn_nom).first()
            if bq is None:
                bq = CpBanque(nom=bn_nom)
                session.add(bq)
                session.flush()
            cp_kw = _cols_only_top(CpCompte, cp_d, extra_skip=("societe_id", "banque_id"))
            _coerce_dates(CpCompte, cp_kw)
            cp_kw["societe_id"] = target_soc_id
            cp_kw["banque_id"] = bq.id
            new_cp = CpCompte(**cp_kw)
            session.add(new_cp)
            session.flush()
            if bk_cp:
                compte_id_map[int(bk_cp)] = cast(Any, new_cp).id

        echel_id_map: Dict[int, int] = {}
        for ec_d in backup_data.get("cp_echelonnements", []):
            bk_ec = ec_d.get("_backup_echel_id")
            ec_kw = _cols_only_top(CpEchelonnement, ec_d, extra_skip=("societe_id", "compte_id", "tiers_id", "modele_id"))
            _coerce_dates(CpEchelonnement, ec_kw)
            ec_kw["societe_id"] = target_soc_id
            bk_cp = ec_d.get("_backup_compte_id")
            if bk_cp and int(bk_cp) in compte_id_map:
                ec_kw["compte_id"] = compte_id_map[int(bk_cp)]
            bk_t = ec_d.get("_backup_tier_id")
            if bk_t and bk_t in tier_id_map:
                ec_kw["tiers_id"] = tier_id_map[bk_t]
            new_ec = CpEchelonnement(**ec_kw)
            session.add(new_ec)
            session.flush()
            if bk_ec:
                echel_id_map[int(bk_ec)] = cast(Any, new_ec).id

        for doc_d in backup_data.get("cp_documents", []):
            doc_kw = _cols_only_top(
                CpDocument, doc_d, extra_skip=("societe_id", "compte_id", "tiers_id", "modele_id", "echelonnement_id")
            )
            _coerce_dates(CpDocument, doc_kw)
            doc_kw["societe_id"] = target_soc_id
            bk_cp = doc_d.get("_backup_compte_id")
            if bk_cp and int(bk_cp) in compte_id_map:
                doc_kw["compte_id"] = compte_id_map[int(bk_cp)]
            bk_t = doc_d.get("_backup_tier_id")
            if bk_t and bk_t in tier_id_map:
                doc_kw["tiers_id"] = tier_id_map[bk_t]
            bk_ec = doc_d.get("_backup_echel_id")
            if bk_ec and int(bk_ec) in echel_id_map:
                doc_kw["echelonnement_id"] = echel_id_map[int(bk_ec)]
            session.add(CpDocument(**doc_kw))

        # Passe 2 : finaliser les rapprochements FactureAchat <-> RetenueDetail, Loyers et rectificatives
        for fa_obj, bkid_rd in fa_to_reconcile:
            if bkid_rd in rd_id_map:
                fa_obj.retenue_detail_id = rd_id_map[bkid_rd]
        for fa_obj, bkid_rapp in fa_rapp_to_reconcile:
            if bkid_rapp in decl_id_map:
                fa_obj.rapprochement_decl_id = decl_id_map[bkid_rapp]
        for rd_obj, bkid_fa in rd_to_reconcile:
            if bkid_fa in fa_id_map:
                rd_obj.facture_achat_id = fa_id_map[bkid_fa]
        for rd_obj, bkid_ct in rd_contrat_to_reconcile:
            if bkid_ct in contrat_id_map:
                rd_obj.contrat_location_id = contrat_id_map[bkid_ct]
        for d_obj, bkid_orig in decl_orig_to_reconcile:
            if bkid_orig in decl_id_map:
                d_obj.declaration_originale_id = decl_id_map[bkid_orig]

        session.commit()
        logger.info(
            f"✅ Restauration complète terminée pour société '{target_soc.raison_sociale}' : "
            f"{total_restored_decls} déclarations, {total_restored_fa} achats, {total_restored_fv} ventes"
        )

        return {
            "success": True,
            "mode": mode,
            "societe_id": target_soc_id,
            "raison_sociale": target_soc.raison_sociale,
            "identifiant_fiscal": target_soc.identifiant_fiscal,
            "stats": {
                "declarations": total_restored_decls,
                "factures_achat": total_restored_fa,
                "factures_vente": total_restored_fv,
                "tiers": len(tier_id_map),
            },
            "nb_declarations": total_restored_decls,
            "nb_factures_achat": total_restored_fa,
            "nb_factures_vente": total_restored_fv,
            "nb_tiers": len(tier_id_map),
            "target_db_type": target_db_type,
        }
    except Exception as e:
        session.rollback()
        logger.error(f"❌ Échec de la restauration : {e}", exc_info=True)
        raise
    finally:
        session.close()


def run_auto_backup_all_societes(
    db_manager: Any,
    target_dir: str,
    keep_last: int = 10,
) -> dict[str, Any]:
    """Sauvegarde automatique (.gdbackup v2.1) de toutes les sociétés dans `target_dir`
    avec rotation (conserve les `keep_last` archives les plus récentes par société)."""
    import re as _re
    from models import Societe

    out_dir = Path(target_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    keep_n = max(1, keep_last or 10)

    session = db_manager.get_session() if db_manager else None
    if session is None:
        return {"exported": 0, "deleted_old": 0, "errors": ["Session DB indisponible"], "dir": str(out_dir)}
    try:
        socs = session.query(Societe).order_by(Societe.id.asc()).all()
        soc_list = [(int(s.id), str(s.raison_sociale or f"soc_{s.id}")) for s in socs]
    finally:
        session.close()

    exported = 0
    deleted_old = 0
    errors: list[str] = []
    for sid, nom in soc_list:
        safe = _re.sub(r"[^A-Za-z0-9_-]+", "_", nom).strip("_")[:40] or f"soc_{sid}"
        prefix = f"auto_backup_{sid}_{safe}_"
        dest = out_dir / f"{prefix}{ts}.gdbackup"
        try:
            export_societe_complete(db_manager, sid, str(dest))
            exported += 1
            existing = sorted(
                out_dir.glob(f"{prefix}*.gdbackup"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for old_f in existing[keep_n:]:
                try:
                    old_f.unlink()
                    deleted_old += 1
                except Exception:
                    pass
        except Exception as e:
            errors.append(f"{nom}: {e}")
            logger.warning(f"run_auto_backup_all_societes({nom}): {e}")

    return {"exported": exported, "deleted_old": deleted_old, "errors": errors, "dir": str(out_dir)}


# ─────────────────────────────────────────────────────────────────────────────
# 5. DIALOGUE INTERACTIF DE RESTAURATION
# ─────────────────────────────────────────────────────────────────────────────

class RestoreSocieteDialog(QDialog):
    """
    Dialogue de vérification et de confirmation lors de la restauration.
    Alerte clairement l'utilisateur si la société existe déjà et offre les options :
      - Remplacer (Écraser)
      - Créer une copie
      - Annuler
    """
    def __init__(self, parent, backup_info: Dict[str, Any], existing_info: Optional[Dict[str, Any]], target_db_type: str = "sqlite", db_type: Optional[str] = None):
        super().__init__(parent)
        self.backup_info = backup_info
        self.existing_info = existing_info
        self.target_db_type = db_type or target_db_type
        self.choice_mode = "cancel"
        self.copy_mf = ""
        self.copy_nom = ""

        self.setWindowTitle("📥 Restauration de Société — Vérification")
        self.setFixedSize(560, 480)
        self.setModal(True)
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(20, 20, 20, 20)

        # En-tête
        title = QLabel("Restauration Complète de Société")
        title.setStyleSheet(f"font-size: 14pt; font-weight: bold; color: {COLORS.get('primary', '#2563EB')};")
        layout.addWidget(title)

        # Résumé sauvegarde
        stats = self.backup_info.get("stats", {})
        src_db = self.backup_info.get("source_db_type", "inconnu").upper()
        tgt_db = self.target_db_type.upper()

        box_src = QGroupBox("📦 Fichier de sauvegarde sélectionné")
        box_src.setStyleSheet("QGroupBox { font-weight: bold; border: 1px solid #cbd5e1; border-radius: 6px; margin-top: 6px; padding: 10px; }")
        l_src = QVBoxLayout(box_src)
        l_src.addWidget(QLabel(f"<b>Société :</b> {self.backup_info.get('raison_sociale')}"))
        l_src.addWidget(QLabel(f"<b>Matricule fiscal :</b> {self.backup_info.get('identifiant_fiscal')}"))
        l_src.addWidget(QLabel(
            f"<b>Contenu :</b> {stats.get('nb_declarations', 0)} déclarations  |  "
            f"{stats.get('nb_factures_achat', 0)} achats  |  "
            f"{stats.get('nb_factures_vente', 0)} ventes  |  "
            f"{stats.get('nb_tiers', 0)} tiers"
        ))
        compat_text = f"Source : <b>{src_db}</b>  ➔  Cible : <b>{tgt_db}</b>"
        if src_db != tgt_db:
            compat_text += "  <span style='color:#059669;'><i>(Conversion automatique inter-bases gérée)</i></span>"
        l_src.addWidget(QLabel(compat_text))
        layout.addWidget(box_src)

        # Avertissement si la société existe déjà
        if self.existing_info:
            warn_box = QGroupBox("⚠️ Conflit détecté : La société existe déjà en base")
            warn_box.setStyleSheet("QGroupBox { font-weight: bold; color: #b91c1c; border: 1.5px solid #ef4444; border-radius: 6px; margin-top: 6px; padding: 10px; background: #fef2f2; }")
            l_warn = QVBoxLayout(warn_box)
            l_warn.addWidget(QLabel(
                f"La société <b>{self.existing_info.get('raison_sociale')}</b> "
                f"(MF: {self.existing_info.get('identifiant_fiscal')}) existe déjà dans la base actuelle "
                f"avec <b>{self.existing_info.get('nb_declarations', 0)} déclaration(s)</b>."
            ))

            self.group = QButtonGroup(self)
            self.rad_replace = QRadioButton("🔄 Remplacer (Écraser les déclarations existantes par la sauvegarde)")
            self.rad_replace.setChecked(True)
            self.rad_copy = QRadioButton("📋 Créer une copie (Conserver l'existante et restaurer sous un nouveau matricule)")

            self.group.addButton(self.rad_replace)
            self.group.addButton(self.rad_copy)

            l_warn.addWidget(self.rad_replace)
            l_warn.addWidget(self.rad_copy)

            # Champs pour mode copie
            self.copy_fields = QWidget()
            cf_layout = QHBoxLayout(self.copy_fields)
            cf_layout.setContentsMargins(20, 4, 4, 4)
            self.txt_copy_mf = QLineEdit(f"{self.backup_info.get('identifiant_fiscal')}-COP")
            self.txt_copy_mf.setPlaceholderText("Nouveau matricule")
            cf_layout.addWidget(QLabel("Nouveau MF :"))
            cf_layout.addWidget(self.txt_copy_mf)
            self.copy_fields.setVisible(False)
            l_warn.addWidget(self.copy_fields)

            self.rad_copy.toggled.connect(self._toggle_copy_fields)

            layout.addWidget(warn_box)
        else:
            ok_box = QLabel("✅ Cette société n'existe pas encore dans votre base. Elle sera créée intégralement.")
            ok_box.setStyleSheet("color: #047857; font-weight: 500; font-size: 10pt; padding: 6px;")
            layout.addWidget(ok_box)

        layout.addStretch()

        # Boutons d'action
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet("padding: 7px 16px; border-radius: 4px; background: #64748b; color: white;")
        btn_cancel.clicked.connect(self.reject)

        self.btn_confirm = QPushButton("🚀 Démarrer la restauration")
        self.btn_confirm.setStyleSheet("padding: 7px 20px; border-radius: 4px; background: #2563eb; color: white; font-weight: bold;")
        self.btn_confirm.clicked.connect(self._on_confirm)

        btn_layout.addWidget(btn_cancel)
        btn_layout.addWidget(self.btn_confirm)
        layout.addLayout(btn_layout)

    def _toggle_copy_fields(self, checked: bool):
        if hasattr(self, "copy_fields"):
            self.copy_fields.setVisible(checked)

    def _on_confirm(self):
        if self.existing_info:
            if self.rad_copy.isChecked():
                self.choice_mode = "copy"
                self.copy_mf = self.txt_copy_mf.text().strip().upper()
                if not self.copy_mf:
                    styled_warning(self, "Attention", "Veuillez indiquer un nouveau matricule fiscal pour la copie.")
                    return
            else:
                self.choice_mode = "replace"
        else:
            self.choice_mode = "new"
        self.accept()
