# -*- coding: utf-8 -*-
# contrats_location_dialog_qt.py
"""
Gestion des Contrats de Location & Retenues à la source sur loyers (PySide6)
Permet :
  1. La gestion complète des locaux et des propriétaires / bailleurs (nom, CIN, matricule fiscal, contact).
  2. Le suivi des dates de début, durées, loyers initiaux et loyers courants.
  3. Le suivi et l'application des augmentations de loyer successives (avec historique).
  4. La génération et mise à jour automatique de la retenue à la source sur loyer
     (Code DGI 4 ou 5 ou 1, taux légal 15% / 10%) dans la déclaration mensuelle.
  5. L'export conforme vers TEJ (certificat de retenue sur loyer opération RS1_000002).
"""
from __future__ import annotations

from contextlib import contextmanager
import logging
import re
from datetime import datetime, date, timedelta
from typing import Optional, List, Dict, Any, Callable

from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QPushButton, QLineEdit, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView, QCheckBox, QComboBox, QDateEdit,
    QDoubleSpinBox, QSpinBox, QTextEdit, QGroupBox, QMessageBox,
    QTabWidget, QSplitter
)
from PySide6.QtCore import Qt, QDate, Signal, Slot
from PySide6.QtGui import QColor, QFont, QBrush

from theme_qt import COLORS
from msgbox_qt import styled_critical, styled_info, styled_warning
from models import (
    ContratLocation, AugmentationLoyer, EcheanceLoyer, FactureVente,
    Societe, Tiers, TypeTiers, RetenueSource, RetenueDetail, DeclarationMensuelle
)
from constants import CODES_RETENUES

logger = logging.getLogger(__name__)


@contextmanager
def safe_db_session(db_session_or_mgr):
    """Context manager universel pour DatabaseManager, factory, sessionmaker ou context manager."""
    if db_session_or_mgr is None:
        raise RuntimeError("Session de base de données non configurée.")
    if hasattr(db_session_or_mgr, "get_session"):
        session = db_session_or_mgr.get_session()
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
        return

    if not callable(db_session_or_mgr):
        raise RuntimeError("Session de base de données non configurée.")

    res = db_session_or_mgr()
    if hasattr(res, "commit") and hasattr(res, "close"):
        try:
            yield res
            res.commit()
        except Exception:
            res.rollback()
            raise
        finally:
            res.close()
    elif hasattr(res, "__enter__"):
        with res as session:
            yield session
    else:
        raise RuntimeError("Type de session DB non pris en charge.")


class _SessionProxy:
    """Proxy pour une session SQLAlchemy obtenue via un context manager."""
    def __init__(self, session, cm=None):
        self._session = session
        self._cm = cm

    def __getattr__(self, name):
        return getattr(self._session, name)

    def close(self):
        try:
            self._session.close()
        finally:
            if self._cm is not None:
                try:
                    self._cm.__exit__(None, None, None)
                except Exception:
                    pass


class _DbManagerAdapter:
    """Adaptateur fournissant .get_session() pour compatibilité avec les sous-dialogues."""
    def __init__(self, factory):
        self._factory = factory

    def get_session(self):
        if hasattr(self._factory, "get_session"):
            return self._factory.get_session()
        elif callable(self._factory):
            res = self._factory()
            if hasattr(res, "__enter__"):
                session = res.__enter__()
                return _SessionProxy(session, cm=res)
            return res
        return None



# ── Service Métier : Synchronisation des Loyers dans la Déclaration ──────────

def synchroniser_retenues_loyers(session, declaration_id: Any) -> dict:
    """
    Calcule et enregistre les retenues à la source sur loyers pour tous les
    contrats de location actifs de la société pour le mois/année de la déclaration.
    """
    decl = session.query(DeclarationMensuelle).filter_by(id=declaration_id).first()
    if not decl:
        raise ValueError("Déclaration introuvable.")

    annee = decl.annee
    mois = decl.mois
    mois_str = f"{annee:04d}-{mois:02d}"

    # Récupérer les contrats de la société (get_loyer_mois gère is_actif et date_fin)
    contrats = session.query(ContratLocation).filter(
        ContratLocation.societe_id == decl.societe_id,
    ).all()

    contrats_traites = []
    rs_ids_reassigned: set[int] = set()
    total_loyers = 0.0
    total_rs = 0.0

    for contrat in contrats:
        if getattr(contrat, "is_produit", False):
            continue  # Les loyers perçus (Produit / Bailleur) ne génèrent pas de RS à reverser
        base, taux, montant = contrat.calculer_retenue_mois(annee, mois)
        if base <= 0:
            continue

        code_ret = int(contrat.code_retenue or 4)
        intitule_ret = CODES_RETENUES.get(code_ret, f"Retenue sur loyer (Code {code_ret})")

        # 1. Chercher ou créer la ligne RetenueSource globale
        rs_obj = session.query(RetenueSource).filter_by(
            declaration_id=decl.id,
            code=code_ret
        ).first()

        if not rs_obj:
            rs_obj = RetenueSource(
                declaration_id=decl.id,
                code=code_ret,
                intitule=intitule_ret,
                taux=taux,
                assiette=0.0,
                montant=0.0
            )
            session.add(rs_obj)
            session.flush()

        # 2. Chercher si un détail existe déjà pour ce contrat
        det = session.query(RetenueDetail).filter_by(
            declaration_id=decl.id,
            contrat_location_id=contrat.id
        ).first()

        date_pay_str = f"28/{mois:02d}/{annee}"
        cert_ref = f"LOYER-{annee}{mois:02d}-{contrat.id:03d}"

        if det:
            if det.retenue_id and int(det.retenue_id) != int(rs_obj.id):
                rs_ids_reassigned.add(int(det.retenue_id))
            det.retenue_id = rs_obj.id
            det.code_retenue = code_ret
            det.base_retenue = base
            det.taux_retenue = taux
            det.montant_retenue = montant
            det.nom_beneficiaire = contrat.bailleur_nom
            det.cin_beneficiaire = contrat.bailleur_cin
            det.identifiant_fiscal_beneficiaire = contrat.bailleur_identifiant_fiscal
            det.date_paiement = date_pay_str
            det.statut_tej = "Actif"
        else:
            det = RetenueDetail(
                retenue_id=rs_obj.id,
                declaration_id=decl.id,
                tiers_id=contrat.bailleur_tiers_id,
                contrat_location_id=contrat.id,
                nom_beneficiaire=contrat.bailleur_nom,
                cin_beneficiaire=contrat.bailleur_cin,
                identifiant_fiscal_beneficiaire=contrat.bailleur_identifiant_fiscal,
                code_retenue=code_ret,
                intitule_retenue=f"Loyer - {contrat.designation_local}",
                mois=mois,
                base_retenue=base,
                taux_retenue=taux,
                montant_retenue=montant,
                date_creation=f"01/{mois:02d}/{annee}",
                date_paiement=date_pay_str,
                num_cert=cert_ref,
                statut_tej="Actif"
            )
            session.add(det)

        contrats_traites.append({
            "contrat_id": contrat.id,
            "local": contrat.designation_local,
            "bailleur": contrat.bailleur_nom,
            "base": base,
            "taux": taux,
            "montant": montant,
        })
        total_loyers += base
        total_rs += montant

    # Nettoyer les anciens détails de contrats résiliés / passés en PRODUIT pour ce mois
    traites_ids = {item["contrat_id"] for item in contrats_traites}
    old_contrat_dets = (
        session.query(RetenueDetail)
        .filter(
            RetenueDetail.declaration_id == decl.id,
            RetenueDetail.contrat_location_id.isnot(None),
        )
        .all()
    )
    rs_ids_touched: set[int] = set(rs_ids_reassigned)
    for od in old_contrat_dets:
        if od.contrat_location_id not in traites_ids:
            if od.retenue_id:
                rs_ids_touched.add(int(od.retenue_id))
            session.delete(od)

    session.flush()

    # Recalculer uniquement les lignes RetenueSource effectivement touchées par les contrats de location
    for item_t in contrats_traites:
        det_t = session.query(RetenueDetail).filter_by(
            declaration_id=decl.id, contrat_location_id=item_t["contrat_id"]
        ).first()
        if det_t and det_t.retenue_id:
            rs_ids_touched.add(int(det_t.retenue_id))

    for rs in session.query(RetenueSource).filter_by(declaration_id=decl.id).all():
        if rs.id not in rs_ids_touched:
            continue
        rs_dets = session.query(RetenueDetail).filter_by(retenue_id=rs.id).all()
        details_actifs = [d for d in rs_dets if (getattr(d, 'statut_tej', 'Actif') or 'Actif') != 'Annulé']
        if details_actifs:
            rs.assiette = round(sum(d.base_retenue or 0 for d in details_actifs), 3)
            rs.montant = round(sum(d.montant_retenue or 0 for d in details_actifs), 3)
        else:
            rs.assiette = 0.0
            rs.montant = 0.0

    # Recalculer le total de la déclaration
    decl.calculate_total()
    session.commit()

    return {
        "count": len(contrats_traites),
        "total_loyers": round(total_loyers, 3),
        "total_rs": round(total_rs, 3),
        "contrats": contrats_traites
    }


def generer_echeances_loyers_mois(
    session,
    societe_id: int,
    annee: int,
    mois: int,
) -> list[EcheanceLoyer]:
    """Génère (ou met à jour si 'En attente') les échéances mensuelles de loyers (CHARGE et PRODUIT)."""
    contrats = session.query(ContratLocation).filter_by(societe_id=societe_id).all()
    result: list[EcheanceLoyer] = []
    for c in contrats:
        loyer_ht = float(c.get_loyer_mois(annee, mois) or 0.0)
        if loyer_ht <= 0.0:
            continue
        sens = "PRODUIT" if getattr(c, "is_produit", False) else "CHARGE"
        soumis_tva = bool(getattr(c, "soumis_tva", False))
        raw_tva = getattr(c, "taux_tva", None)
        t_tva = (19.0 if raw_tva is None else float(raw_tva)) if soumis_tva else 0.0
        mt_tva = round(loyer_ht * (t_tva / 100.0), 3) if t_tva > 0.0 else 0.0
        base_rs_loyer = round(loyer_ht + mt_tva, 3) if soumis_tva else loyer_ht
        timbre_prod = 1.0 if sens == "PRODUIT" else 0.0
        mt_ttc = round(loyer_ht + mt_tva + timbre_prod, 3)
        t_rs = float(c.taux_retenue) if c.taux_retenue is not None else 0.15
        mt_rs = round(base_rs_loyer * t_rs, 3)
        net_val = round(max(0.0, mt_ttc - mt_rs), 3)

        ech = session.query(EcheanceLoyer).filter_by(
            contrat_id=c.id, annee=annee, mois=mois
        ).first()
        if ech is None:
            ech = EcheanceLoyer(
                contrat_id=c.id,
                societe_id=societe_id,
                annee=annee,
                mois=mois,
                sens_contrat=sens,
                montant_ht=loyer_ht,
                taux_tva=t_tva,
                montant_tva=mt_tva,
                montant_ttc=mt_ttc,
                taux_rs=t_rs,
                montant_rs=mt_rs,
                net_a_regler=net_val,
                statut="En attente",
            )
            session.add(ech)
        elif (ech.statut or "En attente") == "En attente":
            ech.sens_contrat = sens
            ech.montant_ht = loyer_ht
            ech.taux_tva = t_tva
            ech.montant_tva = mt_tva
            ech.montant_ttc = mt_ttc
            ech.taux_rs = t_rs
            ech.montant_rs = mt_rs
            ech.net_a_regler = net_val
        result.append(ech)

    session.commit()
    return result


def generer_factures_vente_loyers(session, declaration_id: int) -> dict[str, Any]:
    """Génère en 1 clic les factures de vente mensuelles pour les contrats de location PRODUIT (idempotent)."""
    decl = session.query(DeclarationMensuelle).filter_by(id=declaration_id).first()
    if not decl:
        raise ValueError("Déclaration introuvable.")

    annee = int(decl.annee)
    mois = int(decl.mois)
    echeances = generer_echeances_loyers_mois(session, int(decl.societe_id), annee, mois)

    created = 0
    skipped = 0
    total_ht = 0.0
    total_ttc = 0.0

    for ech in echeances:
        if (ech.sens_contrat or "").upper() != "PRODUIT":
            continue
        contrat = session.query(ContratLocation).filter_by(id=ech.contrat_id).first()
        if not contrat:
            continue

        num_fac = f"LOYER-{annee:04d}{mois:02d}-{contrat.id}"
        existing = None
        if ech.facture_vente_id:
            existing = session.query(FactureVente).filter_by(id=ech.facture_vente_id).first()
        if existing is None:
            existing = session.query(FactureVente).filter_by(
                declaration_id=decl.id, facture_numero=num_fac
            ).first()
        if existing is not None:
            ech.facture_vente_id = existing.id
            skipped += 1
            continue

        ech_a: Any = ech
        ht = round(float(ech_a.montant_ht or 0.0), 3)
        t_tva = float(ech_a.taux_tva or 0.0)
        mt_tva = round(float(ech_a.montant_tva or 0.0), 3)
        timbre = 1.0
        ttc = round(ht + mt_tva + timbre, 3)

        b7 = t7 = b13 = t13 = b19 = t19 = 0.0
        if mt_tva > 0.0:
            if abs(t_tva - 7.0) < 0.1:
                b7, t7 = ht, mt_tva
            elif abs(t_tva - 13.0) < 0.1:
                b13, t13 = ht, mt_tva
            else:
                b19, t19 = ht, mt_tva

        fv = FactureVente(
            declaration_id=decl.id,
            societe_id=decl.societe_id,
            client_tiers_id=contrat.bailleur_tiers_id,
            client=contrat.bailleur_nom or "Locataire",
            facture_numero=num_fac,
            date_facture=datetime(annee, mois, 1),
            type_facture="Normal",
            type_vente="normale",
            timbre=timbre,
            base_7=b7, tva_7=t7,
            base_13=b13, tva_13=t13,
            base_19=b19, tva_19=t19,
            total_ht=ht,
            total_tva=mt_tva,
            total_ttc=ttc,
        )
        session.add(fv)
        session.flush()
        ech.facture_vente_id = fv.id
        created += 1
        total_ht += ht
        total_ttc += ttc

    if created > 0:
        from import_factures_simple_qt import synchroniser_declaration_apres_import_factures
        synchroniser_declaration_apres_import_factures(session, decl.id, mode="vente")
    session.commit()
    return {
        "created": created,
        "skipped": skipped,
        "total_ht": round(total_ht, 3),
        "total_ttc": round(total_ttc, 3),
    }


def get_alertes_contrats(session, societe_id: int, date_ref: Optional[date] = None) -> list[str]:
    """Retourne la liste des alertes sur les contrats actifs (augmentations échues, fins proches <= 30 j)."""
    ref = date_ref or date.today()
    ref_str = ref.strftime("%Y-%m-%d")
    limit_str = (ref + timedelta(days=30)).strftime("%Y-%m-%d")
    alertes: list[str] = []

    contrats = session.query(ContratLocation).filter_by(societe_id=societe_id, is_actif=True).all()
    for c in contrats:
        p_aug = str(c.date_prochaine_augmentation or "").strip()
        if p_aug and float(c.taux_augmentation or 0.0) > 0.0 and p_aug <= ref_str:
            alertes.append(f"📈 Augmentation échue ({p_aug}) : {c.designation_local} ({c.bailleur_nom})")
        d_fin = str(c.date_fin or "").strip()
        if d_fin and d_fin <= limit_str:
            if d_fin < ref_str:
                alertes.append(f"⏰ Contrat expiré ({d_fin}) encore actif : {c.designation_local}")
            else:
                alertes.append(f"⏳ Fin de contrat proche ({d_fin}) : {c.designation_local}")
    return alertes


def add_contract_period(d: date, periodicity: str) -> date:
    """Calcule la date suivante selon la périodicité de la clause d'augmentation."""
    import calendar
    per = (periodicity or "").lower()
    if "semestr" in per or "6" in per:
        m = d.month + 6
        y = d.year + (m - 1) // 12
        m = ((m - 1) % 12) + 1
    elif "2" in per:
        y = d.year + 2
        m = d.month
    elif "3" in per or "trienn" in per:
        y = d.year + 3
        m = d.month
    elif "5" in per:
        y = d.year + 5
        m = d.month
    else:  # Par défaut : Annuelle (1 an)
        y = d.year + 1
        m = d.month

    max_days = calendar.monthrange(y, m)[1]
    return date(y, m, min(d.day, max_days))


def generer_historique_augmentations_auto(session: Any, contrat: Any, date_cible: Optional[date] = None) -> List[AugmentationLoyer]:
    """
    Génère automatiquement l'historique des augmentations échues pour un ancien contrat de location.
    - Calcule chaque échéance (annuelle, semestrielle, etc.) depuis la date de début jusqu'à date_cible (par défaut aujourd'hui).
    - Crée les enregistrements AugmentationLoyer manquants selon le taux d'augmentation.
    - Met à jour le loyer_mensuel_ht en vigueur et la date_prochaine_augmentation sur le contrat.
    Retourne la liste des augmentations créées.
    """
    c: Any = contrat
    taux_val = getattr(c, 'taux_augmentation', 0.0) or 0.0
    taux = float(taux_val)
    per_val = getattr(c, 'periodicite_augmentation', None) or "Annuelle (1 an)"
    per = str(per_val)
    if taux <= 0 or "sans" in per.lower():
        return []

    d_deb_val = getattr(c, 'date_debut', None)
    if not d_deb_val:
        return []
    d_deb_str = str(d_deb_val)

    try:
        d_deb = datetime.strptime(d_deb_str, "%Y-%m-%d").date()
    except Exception:
        return []

    if date_cible is None:
        date_cible = date.today()

    date_fin_val = getattr(c, 'date_fin', None)
    if date_fin_val:
        try:
            d_fin = datetime.strptime(str(date_fin_val), "%Y-%m-%d").date()
            if d_fin < date_cible:
                date_cible = d_fin
        except Exception:
            pass

    # Déterminer la date de la première augmentation
    date_deb_aug_val = getattr(c, 'date_debut_augmentation', None)
    if date_deb_aug_val:
        try:
            d_deb_aug = datetime.strptime(str(date_deb_aug_val), "%Y-%m-%d").date()
            if d_deb_aug > d_deb:
                cur_echeance = d_deb_aug
            else:
                cur_echeance = add_contract_period(d_deb, per)
        except Exception:
            cur_echeance = add_contract_period(d_deb, per)
    else:
        cur_echeance = add_contract_period(d_deb, per)

    # Récupérer les augmentations existantes pour ce contrat
    existing_augs = session.query(AugmentationLoyer).filter_by(contrat_id=c.id).order_by(AugmentationLoyer.date_effet.asc()).all()
    existing_by_date = {str(a.date_effet): a for a in existing_augs}
    existing_parsed: list[tuple[date, Any]] = []
    for a in existing_augs:
        try:
            existing_parsed.append((datetime.strptime(str(a.date_effet)[:10], "%Y-%m-%d").date(), a))
        except Exception:
            pass

    init_val = getattr(c, 'loyer_initial_ht', None) or getattr(c, 'loyer_mensuel_ht', None) or 0.0
    cur_loyer = float(init_val)
    created: List[AugmentationLoyer] = []

    # Boucle sur les échéances jusqu'à la date cible
    while cur_echeance <= date_cible:
        echeance_str = cur_echeance.strftime("%Y-%m-%d")
        matched_aug = existing_by_date.get(echeance_str)
        if matched_aug is None:
            # Tolérance ±15 jours pour reconnaître une augmentation manuelle saisie à date proche
            for dt_ex, aug_ex in existing_parsed:
                if abs((dt_ex - cur_echeance).days) <= 15:
                    matched_aug = aug_ex
                    break
        if matched_aug is not None:
            cur_loyer = float(matched_aug.nouveau_loyer or cur_loyer)
        else:
            nouv_loyer = round(cur_loyer * (1.0 + (taux / 100.0)), 3)
            aug = AugmentationLoyer(
                contrat_id=c.id,
                date_effet=echeance_str,
                ancien_loyer=cur_loyer,
                nouveau_loyer=nouv_loyer,
                taux_pourcentage=taux,
                motif=f"Augmentation contractuelle auto ({taux:.1f}%)"
            )
            session.add(aug)
            created.append(aug)
            existing_by_date[echeance_str] = aug
            existing_parsed.append((cur_echeance, aug))
            cur_loyer = nouv_loyer

        cur_echeance = add_contract_period(cur_echeance, per)

    # Ne pas écraser loyer_mensuel_ht si une augmentation manuelle postérieure à date_cible existe déjà
    has_newer_manual = any(dt_ex > date_cible for dt_ex, _ in existing_parsed)
    if not has_newer_manual:
        c.loyer_mensuel_ht = cur_loyer
    c.date_prochaine_augmentation = cur_echeance.strftime("%Y-%m-%d")

    return created


# ── Dialogue d'Édition / Création de Contrat ──────────────────────────────────

class ContratEditDialogQt(QDialog):
    """Création ou modification d'un contrat de location organisée en 2 onglets thématiques."""

    def __init__(self, parent: Optional[QWidget] = None, db_session_factory: Optional[Callable] = None,
                 societe_id: Any = 0, contrat_id: Optional[int] = None):
        super().__init__(parent)
        self.db_session = (lambda s=db_session_factory: safe_db_session(s))
        self.societe_id = societe_id
        self.contrat_id = contrat_id

        self.db_manager: Any = None
        if hasattr(db_session_factory, "get_session"):
            self.db_manager = db_session_factory
        elif parent is not None and hasattr(parent, "db_manager"):
            self.db_manager = parent.db_manager
        if self.db_manager is None:
            self.db_manager = _DbManagerAdapter(db_session_factory)

        self.setWindowTitle("Nouveau Contrat de Location" if not contrat_id else "Modifier le Contrat de Location")
        self.resize(780, 580)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self._build_ui()
        if self.contrat_id:
            self._load_contrat()
        from ui_components_qt import DirtyTracker
        self._dirty_tracker = DirtyTracker(self, save_callback=self._save_contrat)
        self._dirty_tracker.mark_clean()

    def reject(self):
        if hasattr(self, "_dirty_tracker") and not self._dirty_tracker.confirm_close():
            return
        super().reject()

    @contextmanager
    def _get_session(self):
        """Fournit une session de base de données sécurisée."""
        with safe_db_session(self.db_session) as session:
            yield session

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(12)

        # ── Conteneur d'Onglets ───────────────────────────────────────
        self._tabs = QTabWidget()
        self._tabs.setStyleSheet(f"""
            QTabWidget::pane {{
                border: 1px solid {COLORS['border']};
                background: {COLORS['surface']};
                border-radius: 6px;
                padding: 10px;
            }}
            QTabBar::tab {{
                background: {COLORS.get('surface_hover', '#1e293b')};
                color: {COLORS['text_secondary']};
                border: 1px solid {COLORS['border']};
                border-bottom: none;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                padding: 10px 24px;
                margin-right: 6px;
                font-weight: 600;
                font-size: 10pt;
            }}
            QTabBar::tab:selected {{
                background: {COLORS['surface']};
                color: {COLORS['primary']};
                border-bottom: 3px solid {COLORS['primary']};
                font-weight: 700;
            }}
            QTabBar::tab:hover:!selected {{
                background: {COLORS.get('sidebar_hover', '#334155')};
                color: {COLORS['text_primary']};
            }}
        """)

        # ═════════════════════════════════════════════════════════════
        # ── ONGLET 1 : 🏢 Local & Propriétaire (Bailleur) ─────────────
        # ═════════════════════════════════════════════════════════════
        tab_1 = QWidget()
        vl_1 = QVBoxLayout(tab_1)
        vl_1.setContentsMargins(8, 8, 8, 8)
        vl_1.setSpacing(12)

        # 1.1 Local / Immeuble loué
        gb_local = QGroupBox("📍 Local / Immeuble loué")
        fl_local = QFormLayout(gb_local)
        fl_local.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        fl_local.setSpacing(10)

        self._combo_sens = QComboBox()
        self._combo_sens.addItem("📤 Loyer Payé — Charge (Société locataire, Cpt 613)", "CHARGE")
        self._combo_sens.addItem("📥 Loyer Perçu — Produit (Société bailleur, Cpt 732)", "PRODUIT")
        self._combo_sens.currentIndexChanged.connect(self._on_sens_changed)
        fl_local.addRow("Nature du contrat * :", self._combo_sens)

        self._txt_designation = QLineEdit()
        self._txt_designation.setPlaceholderText("Ex: Siège social, Bureau N° 4, Dépôt Charguia...")
        fl_local.addRow("Désignation du local * :", self._txt_designation)

        self._txt_adresse_local = QLineEdit()
        self._txt_adresse_local.setPlaceholderText("Adresse complète du local loué")
        fl_local.addRow("Adresse du local :", self._txt_adresse_local)

        vl_1.addWidget(gb_local)

        # 1.2 Propriétaire (Bailleur) ou Locataire (Client)
        self._gb_bailleur = QGroupBox("👤 Propriétaire (Bailleur)")
        vl_bailleur = QVBoxLayout(self._gb_bailleur)
        vl_bailleur.setSpacing(8)

        bar_tiers = QHBoxLayout()
        btn_pick_tiers = QPushButton("🔍 Choisir parmi les Tiers...")
        btn_pick_tiers.setStyleSheet(f"background:{COLORS['primary']}; color:white; font-weight:600; padding:5px 12px; border-radius:4px;")
        btn_pick_tiers.clicked.connect(self._pick_tiers)
        bar_tiers.addWidget(btn_pick_tiers)

        self._btn_edit_tiers = QPushButton("✏️ Fiche Tiers Bailleur")
        self._btn_edit_tiers.setToolTip("Ouvrir la fiche Tiers complète du cocontractant pour la consulter ou la modifier")
        self._btn_edit_tiers.setStyleSheet(f"background:{COLORS.get('surface_alt', '#f1f5f9')}; color:{COLORS['text_primary']}; border:1px solid {COLORS['border']}; font-weight:600; padding:5px 12px; border-radius:4px;")
        self._btn_edit_tiers.clicked.connect(self._edit_or_create_bailleur_tiers)
        bar_tiers.addWidget(self._btn_edit_tiers)

        bar_tiers.addStretch()
        vl_bailleur.addLayout(bar_tiers)

        fl_bailleur = QFormLayout()
        fl_bailleur.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        fl_bailleur.setSpacing(8)

        self._selected_tiers_id: Optional[int] = None
        self._txt_nom_bailleur = QLineEdit()
        self._txt_nom_bailleur.setPlaceholderText("Nom complet ou Raison sociale du propriétaire")
        fl_bailleur.addRow("Nom / Raison Sociale * :", self._txt_nom_bailleur)

        h_id = QHBoxLayout()
        self._txt_cin_bailleur = QLineEdit()
        self._txt_cin_bailleur.setPlaceholderText("8 chiffres (Personne physique)")
        self._txt_mf_bailleur = QLineEdit()
        self._txt_mf_bailleur.setPlaceholderText("Ex: 1234567/A/M/000 (Personne morale)")
        h_id.addWidget(QLabel("CIN :"))
        h_id.addWidget(self._txt_cin_bailleur)
        h_id.addWidget(QLabel("Matricule Fiscal :"))
        h_id.addWidget(self._txt_mf_bailleur)
        fl_bailleur.addRow("Identifiant fiscal / CIN :", h_id)

        h_contact = QHBoxLayout()
        self._txt_tel_bailleur = QLineEdit()
        self._txt_tel_bailleur.setPlaceholderText("Téléphone")
        self._txt_email_bailleur = QLineEdit()
        self._txt_email_bailleur.setPlaceholderText("Email")
        h_contact.addWidget(QLabel("Tél :"))
        h_contact.addWidget(self._txt_tel_bailleur)
        h_contact.addWidget(QLabel("Email :"))
        h_contact.addWidget(self._txt_email_bailleur)
        fl_bailleur.addRow("Contact :", h_contact)

        self._txt_adresse_bailleur = QLineEdit()
        self._txt_adresse_bailleur.setPlaceholderText("Adresse du propriétaire")
        fl_bailleur.addRow("Adresse propriétaire :", self._txt_adresse_bailleur)

        # ── Rubrique Retenue à la source sur loyer du bailleur ──
        h_rs_info = QHBoxLayout()
        self._lbl_rs_bailleur_info = QLabel("Rubrique DGI : Code 4 (PP) — Taux légal 15.0% (Certificat TEJ RS1_000002)")
        self._lbl_rs_bailleur_info.setStyleSheet(f"""
            QLabel {{
                background-color: {COLORS['surface_alt']};
                border: 1px solid {COLORS['border']};
                border-radius: 5px;
                padding: 5px 12px;
                font-weight: 600;
                color: {COLORS['info']};
            }}
        """)
        h_rs_info.addWidget(self._lbl_rs_bailleur_info, stretch=1)
        fl_bailleur.addRow("Retenue Source Loyer :", h_rs_info)

        vl_bailleur.addLayout(fl_bailleur)
        vl_1.addWidget(self._gb_bailleur)
        vl_1.addStretch()

        self._tabs.addTab(tab_1, "🏢 Local & Propriétaire")

        # ═════════════════════════════════════════════════════════════
        # ── ONGLET 2 : 💰 Conditions Financières & Augmentations ──────
        # ═════════════════════════════════════════════════════════════
        tab_2 = QWidget()
        vl_2 = QVBoxLayout(tab_2)
        vl_2.setContentsMargins(8, 8, 8, 8)
        vl_2.setSpacing(12)

        # 2.1 Conditions Financières & Fiscales (Retenue TEJ)
        gb_finance = QGroupBox("💰 Conditions Financières & Fiscales (Retenue TEJ)")
        fl_finance = QFormLayout(gb_finance)
        fl_finance.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        fl_finance.setSpacing(10)

        # Dates début / fin
        h_dates = QHBoxLayout()
        self._date_debut = QDateEdit(QDate.currentDate())
        self._date_debut.setCalendarPopup(True)
        self._date_debut.setDisplayFormat("dd/MM/yyyy")
        self._date_debut.dateChanged.connect(self._on_date_debut_changed)
        h_dates.addWidget(self._date_debut)

        self._chk_duree_indeterminee = QCheckBox("Durée indéterminée / Tacite reconduction")
        self._chk_duree_indeterminee.setChecked(True)

        self._date_fin = QDateEdit(QDate.currentDate().addYears(1))
        self._date_fin.setCalendarPopup(True)
        self._date_fin.setDisplayFormat("dd/MM/yyyy")
        self._date_fin.setEnabled(False)
        self._chk_duree_indeterminee.toggled.connect(lambda chk: self._date_fin.setEnabled(not chk))

        h_dates.addWidget(QLabel("au"))
        h_dates.addWidget(self._date_fin)
        h_dates.addWidget(self._chk_duree_indeterminee)
        h_dates.addStretch()
        fl_finance.addRow("Période de contrat * :", h_dates)

        # Loyers
        h_loyers = QHBoxLayout()
        self._spin_loyer_init = QDoubleSpinBox()
        self._spin_loyer_init.setRange(0.0, 999999.0)
        self._spin_loyer_init.setDecimals(3)
        self._spin_loyer_init.setSuffix(" DT HT")
        self._spin_loyer_init.setValue(1000.0)

        self._spin_loyer_actuel = QDoubleSpinBox()
        self._spin_loyer_actuel.setRange(0.0, 999999.0)
        self._spin_loyer_actuel.setDecimals(3)
        self._spin_loyer_actuel.setSuffix(" DT HT")
        self._spin_loyer_actuel.setValue(1000.0)

        self._spin_loyer_init.valueChanged.connect(self._on_loyer_init_changed)

        h_loyers.addWidget(QLabel("Initial :"))
        h_loyers.addWidget(self._spin_loyer_init)
        h_loyers.addSpacing(15)
        h_loyers.addWidget(QLabel("Actuel en vigueur :"))
        h_loyers.addWidget(self._spin_loyer_actuel)
        h_loyers.addStretch()
        fl_finance.addRow("Loyer mensuel HT * :", h_loyers)

        # Régime TVA locative
        h_tva = QHBoxLayout()
        self._chk_soumis_tva = QCheckBox("Loyer soumis à TVA")
        self._chk_soumis_tva.setChecked(False)
        self._spin_taux_tva = QDoubleSpinBox()
        self._spin_taux_tva.setRange(0.0, 30.0)
        self._spin_taux_tva.setDecimals(2)
        self._spin_taux_tva.setSuffix(" %")
        self._spin_taux_tva.setValue(19.0)
        self._spin_taux_tva.setEnabled(False)
        self._chk_soumis_tva.toggled.connect(self._spin_taux_tva.setEnabled)
        h_tva.addWidget(self._chk_soumis_tva)
        h_tva.addWidget(QLabel("Taux TVA :"))
        h_tva.addWidget(self._spin_taux_tva)
        h_tva.addStretch()
        fl_finance.addRow("TVA sur loyer :", h_tva)

        # Taux de Retenue & Code DGI
        h_ret = QHBoxLayout()
        self._combo_taux_rs = QComboBox()
        self._combo_taux_rs.addItem("15.0 % — Taux légal standard (Personnes physiques / Loyers)", 0.15)
        self._combo_taux_rs.addItem("10.0 % — Taux conventionnel / Régime spécifique", 0.10)
        self._combo_taux_rs.addItem("5.0 % — Personnes morales / Sociétés réelles", 0.05)
        self._combo_taux_rs.addItem("Autre taux personnalisé...", -1)
        self._combo_taux_rs.currentIndexChanged.connect(self._on_taux_changed)

        self._spin_taux_custom = QDoubleSpinBox()
        self._spin_taux_custom.setRange(0.0, 100.0)
        self._spin_taux_custom.setDecimals(2)
        self._spin_taux_custom.setSuffix(" %")
        self._spin_taux_custom.setValue(15.0)
        self._spin_taux_custom.setEnabled(False)

        h_ret.addWidget(self._combo_taux_rs)
        h_ret.addWidget(self._spin_taux_custom)
        h_ret.addStretch()
        fl_finance.addRow("Taux Retenue Source :", h_ret)

        h_dgi = QHBoxLayout()
        self._combo_code_dgi = QComboBox()
        self._combo_code_dgi.addItem("Code 4 — Commissions, courtages, loyers (PP)", 4)
        self._combo_code_dgi.addItem("Code 5 — Commissions, courtages, loyers (PM)", 5)
        self._combo_code_dgi.addItem("Code 1 — Loyers servis à des résidents établis (TEJ RS1_000002)", 1)
        self._combo_code_dgi.addItem("Code 11 — Loyers d'hôtels (TEJ RS1_000001)", 11)
        h_dgi.addWidget(self._combo_code_dgi)
        h_dgi.addStretch()
        fl_finance.addRow("Code DGI / TEJ :", h_dgi)

        # Synchronisation de la rubrique Retenue Source du bailleur
        self._combo_code_dgi.currentIndexChanged.connect(self._sync_bailleur_rs_info)
        self._spin_taux_custom.valueChanged.connect(self._sync_bailleur_rs_info)
        self._txt_cin_bailleur.textChanged.connect(self._on_bailleur_id_changed)
        self._txt_mf_bailleur.textChanged.connect(self._on_bailleur_id_changed)

        vl_2.addWidget(gb_finance)

        # 2.2 Clause d'Augmentation Contractuelle & Statut
        gb_aug = QGroupBox("📈 Clause d'Augmentation Contractuelle & Statut")
        fl_aug = QFormLayout(gb_aug)
        fl_aug.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        fl_aug.setSpacing(10)

        # Taux et Périodicité
        h_aug_p = QHBoxLayout()
        self._spin_taux_aug = QDoubleSpinBox()
        self._spin_taux_aug.setRange(0.0, 100.0)
        self._spin_taux_aug.setDecimals(2)
        self._spin_taux_aug.setSuffix(" %")
        self._spin_taux_aug.setValue(5.0)

        self._combo_periodicite_aug = QComboBox()
        self._combo_periodicite_aug.addItems([
            "Annuelle (1 an)",
            "Tous les 2 ans",
            "Tous les 3 ans (Triennale)",
            "Tous les 5 ans",
            "Semestrielle (6 mois)",
            "Sans augmentation"
        ])
        self._combo_periodicite_aug.currentIndexChanged.connect(self._recalculer_prochaine_echeance)

        h_aug_p.addWidget(self._spin_taux_aug)
        h_aug_p.addSpacing(15)
        h_aug_p.addWidget(QLabel("Périodicité :"))
        h_aug_p.addWidget(self._combo_periodicite_aug)
        h_aug_p.addStretch()
        fl_aug.addRow("Taux & Périodicité :", h_aug_p)

        # Début des augmentations
        h_deb_aug = QHBoxLayout()
        self._date_debut_aug = QDateEdit(QDate.currentDate())
        self._date_debut_aug.setCalendarPopup(True)
        self._date_debut_aug.setDisplayFormat("dd/MM/yyyy")
        self._date_debut_aug.dateChanged.connect(self._recalculer_prochaine_echeance)

        btn_recalc = QPushButton("🔄 Recalculer échéance")
        btn_recalc.setStyleSheet("background:#334155;color:white;padding:4px 10px;border-radius:4px;font-size:8.5pt;")
        btn_recalc.clicked.connect(self._recalculer_prochaine_echeance)

        h_deb_aug.addWidget(self._date_debut_aug)
        h_deb_aug.addSpacing(10)
        h_deb_aug.addWidget(btn_recalc)
        h_deb_aug.addStretch()
        fl_aug.addRow("Début des augmentations * :", h_deb_aug)

        # Prochaine échéance prévue
        h_prochaine = QHBoxLayout()
        self._date_prochaine_aug = QDateEdit(QDate.currentDate().addYears(1))
        self._date_prochaine_aug.setCalendarPopup(True)
        self._date_prochaine_aug.setDisplayFormat("dd/MM/yyyy")
        h_prochaine.addWidget(self._date_prochaine_aug)
        h_prochaine.addStretch()
        fl_aug.addRow("Prochaine échéance prévue :", h_prochaine)

        # Remplissage automatique pour ancien contrat
        self._chk_auto_gen_historique = QCheckBox("⚡ Remplir automatiquement l'historique des augmentations échues jusqu'à aujourd'hui")
        self._chk_auto_gen_historique.setToolTip(
            "Si ce contrat a débuté il y a plus d'un an, calcule et enregistre automatiquement\n"
            "chaque palier d'augmentation échu dans l'historique et actualise le loyer en vigueur."
        )
        self._chk_auto_gen_historique.setStyleSheet(f"color: {COLORS['primary']}; font-weight: 600;")
        fl_aug.addRow("Historique auto :", self._chk_auto_gen_historique)

        # Statut & Notes
        h_statut_notes = QHBoxLayout()
        self._chk_actif = QCheckBox("Contrat actif (déclarations mensuelles & TEJ)")
        self._chk_actif.setChecked(True)
        self._chk_actif.toggled.connect(self._on_actif_toggled)
        h_statut_notes.addWidget(self._chk_actif)
        self._lbl_inactif_info = QLabel("⚠ Date de fin obligatoire (fin de calcul du loyer)")
        self._lbl_inactif_info.setStyleSheet("color: #dc2626; font-weight: 600; font-size: 9pt;")
        self._lbl_inactif_info.setVisible(False)
        h_statut_notes.addWidget(self._lbl_inactif_info)
        h_statut_notes.addStretch()
        fl_aug.addRow("Statut :", h_statut_notes)

        self._txt_notes = QLineEdit()
        self._txt_notes.setPlaceholderText("Notes, référence contrat, clauses particulières...")
        fl_aug.addRow("Notes :", self._txt_notes)

        vl_2.addWidget(gb_aug)
        vl_2.addStretch()

        self._tabs.addTab(tab_2, "💰 Conditions Financières & Augmentations")

        # Ajout du tab widget à la fenêtre
        vl.addWidget(self._tabs)

        # ── Boutons Enregistrer / Annuler ─────────────────────────────
        bar_btn = QHBoxLayout()
        bar_btn.addStretch()

        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet("padding:7px 16px; border-radius:4px;")
        btn_cancel.clicked.connect(self.reject)

        btn_save = QPushButton("💾 Enregistrer le Contrat")
        btn_save.setStyleSheet(f"background:{COLORS['success']};color:white;font-weight:bold;padding:7px 20px;border-radius:4px;")
        btn_save.clicked.connect(self._save_contrat)

        bar_btn.addWidget(btn_cancel)
        bar_btn.addWidget(btn_save)
        vl.addLayout(bar_btn)

        self._sync_bailleur_rs_info()

    def _on_loyer_init_changed(self, val: float):
        if not self.contrat_id:
            self._spin_loyer_actuel.setValue(val)

    def _on_date_debut_changed(self, qd: QDate):
        if not self.contrat_id and hasattr(self, '_date_debut_aug'):
            self._date_debut_aug.setDate(qd)
            self._recalculer_prochaine_echeance()
            if hasattr(self, '_chk_auto_gen_historique'):
                is_old = qd <= QDate.currentDate().addMonths(-11)
                self._chk_auto_gen_historique.setChecked(is_old)

    def _recalculer_prochaine_echeance(self):
        if not hasattr(self, '_date_debut_aug') or not hasattr(self, '_combo_periodicite_aug'):
            return
        qd_base = self._date_debut_aug.date()
        per = self._combo_periodicite_aug.currentText()
        if "sans" in per.lower():
            return
        if "2" in per:
            next_d = qd_base.addYears(2)
        elif "3" in per or "trienn" in per.lower():
            next_d = qd_base.addYears(3)
        elif "5" in per:
            next_d = qd_base.addYears(5)
        elif "semestr" in per.lower() or "6" in per:
            next_d = qd_base.addMonths(6)
        else:
            next_d = qd_base.addYears(1)
        self._date_prochaine_aug.setDate(next_d)

    def _on_taux_changed(self, idx: int):
        val = self._combo_taux_rs.currentData()
        if val == -1:
            self._spin_taux_custom.setEnabled(True)
        else:
            self._spin_taux_custom.setEnabled(False)
            self._spin_taux_custom.setValue(val * 100)
        self._sync_bailleur_rs_info()

    def _sync_bailleur_rs_info(self, *args):
        if not hasattr(self, '_lbl_rs_bailleur_info'):
            return
        val = self._combo_taux_rs.currentData()
        if val == -1:
            taux_val = self._spin_taux_custom.value()
            taux_str = f"{taux_val:.1f}%"
        else:
            taux_val = float(val) * 100
            taux_str = f"{taux_val:.1f}%"

        c_dgi = self._combo_code_dgi.currentData()
        code_dgi = int(c_dgi) if c_dgi is not None else 4

        if code_dgi == 4:
            type_str = "PP (Personne Physique)"
            cert_tej = "RS1_000002"
        elif code_dgi == 5:
            type_str = "PM (Personne Morale)"
            cert_tej = "RS1_000002"
        elif code_dgi == 11:
            type_str = "Loyers d'hôtels"
            cert_tej = "RS1_000001"
        elif code_dgi == 1:
            type_str = "Résidents établis"
            cert_tej = "RS1_000002"
        else:
            type_str = f"Code {code_dgi}"
            cert_tej = "RS1"

        self._lbl_rs_bailleur_info.setText(
            f"Rubrique DGI : Code {code_dgi} — {type_str} | Taux {taux_str} (Certificat TEJ {cert_tej})"
        )

    def _on_bailleur_id_changed(self, *args):
        """Ajuste automatiquement le Code DGI (PP vs PM) selon les identifiants saisis."""
        if self.contrat_id:
            self._sync_bailleur_rs_info()
            return
        cin = self._txt_cin_bailleur.text().strip()
        mf = self._txt_mf_bailleur.text().strip()
        if mf and not cin:
            idx = self._combo_code_dgi.findData(5)
            if idx >= 0 and self._combo_code_dgi.currentIndex() != idx:
                self._combo_code_dgi.setCurrentIndex(idx)
        elif cin and not mf:
            idx = self._combo_code_dgi.findData(4)
            if idx >= 0 and self._combo_code_dgi.currentIndex() != idx:
                self._combo_code_dgi.setCurrentIndex(idx)
        self._sync_bailleur_rs_info()

    def _sync_from_tiers(self, t):
        if not t:
            return
        rs_code = getattr(t, 'rs_defaut_code', None) or getattr(t, 'code_retenue_source', None)
        if rs_code:
            idx = self._combo_code_dgi.findData(int(rs_code))
            if idx >= 0:
                self._combo_code_dgi.setCurrentIndex(idx)
        else:
            tp = getattr(t, 'type_personne', None)
            tp_val = getattr(tp, 'value', str(tp or ''))
            if tp_val == 'PM' or (t.identifiant_fiscal and not t.cin):
                idx = self._combo_code_dgi.findData(5)
                if idx >= 0:
                    self._combo_code_dgi.setCurrentIndex(idx)
            else:
                idx = self._combo_code_dgi.findData(4)
                if idx >= 0:
                    self._combo_code_dgi.setCurrentIndex(idx)

        rs_taux = getattr(t, 'rs_defaut_taux', None) or getattr(t, 'taux_retenue_source', None)
        if rs_taux is not None and float(rs_taux) > 0:
            taux_f = float(rs_taux)
            idx_t = self._combo_taux_rs.findData(taux_f)
            if idx_t >= 0:
                self._combo_taux_rs.setCurrentIndex(idx_t)
            else:
                idx_c = self._combo_taux_rs.findData(-1)
                if idx_c >= 0:
                    self._combo_taux_rs.setCurrentIndex(idx_c)
                self._spin_taux_custom.setValue(taux_f * 100)

        self._sync_bailleur_rs_info()

    def _pick_tiers(self):
        """Sélectionne un tiers existant (avec recherche instantanée et tri) pour remplir le bailleur."""
        with self._get_session() as session:
            tiers_list = session.query(Tiers).order_by(Tiers.nom).all()
            if not tiers_list:
                styled_warning(self, "Tiers", "Aucun tiers enregistré dans la base.")
                return

            tiers_by_id = {t.id: t for t in tiers_list}

            dlg = QDialog(self)
            dlg.setWindowTitle("Sélectionner le Propriétaire (Tiers)")
            dlg.resize(700, 480)
            dl_v = QVBoxLayout(dlg)
            dl_v.setContentsMargins(14, 14, 14, 14)
            dl_v.setSpacing(10)

            # Barre de recherche instantanée
            search_row = QHBoxLayout()
            search_edit = QLineEdit()
            search_edit.setPlaceholderText("🔍 Rechercher par nom, CIN, matricule fiscal ou type…")
            search_edit.setClearButtonEnabled(True)
            lbl_count = QLabel(f"{len(tiers_list)} tiers")
            lbl_count.setStyleSheet("color: #64748B; font-weight: 600;")
            search_row.addWidget(search_edit, stretch=1)
            search_row.addWidget(lbl_count)
            dl_v.addLayout(search_row)

            t_w = QTableWidget(0, 4)
            t_w.setHorizontalHeaderLabels(["Nom / Raison Sociale", "CIN", "Matricule Fiscal", "Type"])
            t_w.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            t_w.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            t_w.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            t_w.setAlternatingRowColors(True)
            t_w.verticalHeader().setVisible(False)
            t_w.setSortingEnabled(False)
            h = t_w.horizontalHeader()
            h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
            h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
            h.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)

            for t in tiers_list:
                r = t_w.rowCount()
                t_w.insertRow(r)
                it0 = QTableWidgetItem(t.nom or "")
                it0.setData(Qt.ItemDataRole.UserRole, t.id)
                t_w.setItem(r, 0, it0)
                t_w.setItem(r, 1, QTableWidgetItem(t.cin or ""))
                t_w.setItem(r, 2, QTableWidgetItem(t.identifiant_fiscal or ""))
                type_name = getattr(t.type_tiers, 'value', str(t.type_tiers or ""))
                t_w.setItem(r, 3, QTableWidgetItem(type_name))

            t_w.setSortingEnabled(True)
            dl_v.addWidget(t_w, stretch=1)

            def _filter_rows(text: str):
                tokens = text.strip().lower().split()
                visible = 0
                for row in range(t_w.rowCount()):
                    if not tokens:
                        match = True
                    else:
                        row_txt = " ".join(
                            (it.text() if (it := t_w.item(row, c)) is not None else "")
                            for c in range(4)
                        ).lower()
                        match = all(tok in row_txt for tok in tokens)
                    t_w.setRowHidden(row, not match)
                    if match:
                        visible += 1
                lbl_count.setText(f"{visible} / {len(tiers_list)} tiers")

            search_edit.textChanged.connect(_filter_rows)

            btn_box = QHBoxLayout()
            btn_box.addStretch()
            b_ok = QPushButton("✅ Sélectionner")
            b_cancel = QPushButton("Annuler")
            try:
                from msgbox_qt import _btn_style
                b_ok.setStyleSheet(_btn_style("#3B82F6", "#FFFFFF"))
                b_cancel.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
                b_ok.setCursor(Qt.CursorShape.PointingHandCursor)
                b_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
            except Exception:
                pass
            btn_box.addWidget(b_ok)
            btn_box.addWidget(b_cancel)
            dl_v.addLayout(btn_box)

            b_cancel.clicked.connect(dlg.reject)

            def on_sel():
                r = t_w.currentRow()
                if r >= 0 and not t_w.isRowHidden(r):
                    it0 = t_w.item(r, 0)
                    tid = it0.data(Qt.ItemDataRole.UserRole) if it0 is not None else None
                    selected_t = tiers_by_id.get(tid)
                    if selected_t is not None:
                        self._selected_tiers_id = selected_t.id
                        self._txt_nom_bailleur.setText(selected_t.nom or "")
                        self._txt_cin_bailleur.setText(selected_t.cin or "")
                        self._txt_mf_bailleur.setText(selected_t.identifiant_fiscal or "")
                        self._txt_tel_bailleur.setText(selected_t.telephone or "")
                        self._txt_email_bailleur.setText(selected_t.email or "")
                        self._txt_adresse_bailleur.setText(selected_t.adresse or "")
                        self._sync_from_tiers(selected_t)
                        dlg.accept()
                        return
                styled_warning(dlg, "Sélection", "Veuillez sélectionner une ligne.")

            b_ok.clicked.connect(on_sel)
            t_w.doubleClicked.connect(on_sel)
            search_edit.setFocus()
            dlg.exec()

    def _edit_or_create_bailleur_tiers(self):
        """Ouvre la fiche Tiers complète du bailleur pour consultation ou modification (Remarque 15)."""
        from tiers_dialogs_qt import TiersCreateDialogQt
        from models import TypeTiers
        nom = self._txt_nom_bailleur.text().strip()
        dlg = TiersCreateDialogQt(
            self, self.db_manager,
            type_tiers=TypeTiers.FOURNISSEUR,
            tiers_id=self._selected_tiers_id,
            societe_id=self.societe_id,
            default_nom=nom
        )
        if dlg.exec() == TiersCreateDialogQt.DialogCode.Accepted and dlg.created_tiers:
            t = dlg.created_tiers
            self._selected_tiers_id = t.id
            self._txt_nom_bailleur.setText(t.nom or "")
            self._txt_cin_bailleur.setText(t.cin or "")
            self._txt_mf_bailleur.setText(t.identifiant_fiscal or "")
            self._txt_tel_bailleur.setText(t.telephone or "")
            self._txt_email_bailleur.setText(t.email or "")
            self._txt_adresse_bailleur.setText(t.adresse or "")
            self._sync_from_tiers(t)

    def _load_contrat(self):
        with self._get_session() as session:
            c = session.query(ContratLocation).filter_by(id=self.contrat_id).first()
            if not c:
                return
            sens_val = str(getattr(c, "sens_contrat", None) or "CHARGE").strip().upper()
            idx_sens = self._combo_sens.findData(sens_val)
            self._combo_sens.setCurrentIndex(idx_sens if idx_sens >= 0 else 0)
            self._on_sens_changed()

            self._chk_soumis_tva.setChecked(bool(getattr(c, "soumis_tva", False)))
            self._spin_taux_tva.setValue(float(getattr(c, "taux_tva", 19.0) or 19.0))

            self._txt_designation.setText(c.designation_local or "")
            self._txt_adresse_local.setText(c.adresse_local or "")
            self._txt_nom_bailleur.setText(c.bailleur_nom or "")
            self._txt_cin_bailleur.setText(c.bailleur_cin or "")
            self._txt_mf_bailleur.setText(c.bailleur_identifiant_fiscal or "")
            self._txt_tel_bailleur.setText(c.bailleur_telephone or "")
            self._txt_email_bailleur.setText(c.bailleur_email or "")
            self._txt_adresse_bailleur.setText(c.bailleur_adresse or "")
            self._selected_tiers_id = c.bailleur_tiers_id

            if c.date_debut:
                qd = QDate.fromString(c.date_debut, "yyyy-MM-dd")
                if qd.isValid():
                    self._date_debut.setDate(qd)

            if c.date_fin:
                qd_fin = QDate.fromString(c.date_fin, "yyyy-MM-dd")
                if qd_fin.isValid():
                    self._date_fin.setDate(qd_fin)
                    self._chk_duree_indeterminee.setChecked(False)
            else:
                self._chk_duree_indeterminee.setChecked(True)

            self._spin_loyer_init.setValue(float(c.loyer_initial_ht or 0))
            self._spin_loyer_actuel.setValue(float(c.loyer_mensuel_ht or c.loyer_initial_ht or 0))

            t_val = float(c.taux_retenue or 0.15)
            idx = self._combo_taux_rs.findData(t_val)
            if idx >= 0:
                self._combo_taux_rs.setCurrentIndex(idx)
            else:
                self._combo_taux_rs.setCurrentIndex(self._combo_taux_rs.findData(-1))
                self._spin_taux_custom.setValue(t_val * 100)

            c_dgi = int(c.code_retenue or 4)
            idx_dgi = self._combo_code_dgi.findData(c_dgi)
            if idx_dgi >= 0:
                self._combo_code_dgi.setCurrentIndex(idx_dgi)

            self._spin_taux_aug.setValue(float(c.taux_augmentation or 0))

            per_aug = getattr(c, 'periodicite_augmentation', 'Annuelle (1 an)') or "Annuelle (1 an)"
            idx_per = self._combo_periodicite_aug.findText(per_aug)
            if idx_per >= 0:
                self._combo_periodicite_aug.setCurrentIndex(idx_per)
            else:
                for i in range(self._combo_periodicite_aug.count()):
                    txt = self._combo_periodicite_aug.itemText(i)
                    if per_aug.lower() in txt.lower():
                        self._combo_periodicite_aug.setCurrentIndex(i)
                        break

            date_deb_aug = getattr(c, 'date_debut_augmentation', None)
            if date_deb_aug:
                qd_deb_a = QDate.fromString(date_deb_aug, "yyyy-MM-dd")
                if qd_deb_a.isValid():
                    self._date_debut_aug.setDate(qd_deb_a)
            elif c.date_debut:
                qd_deb = QDate.fromString(c.date_debut, "yyyy-MM-dd")
                if qd_deb.isValid():
                    self._date_debut_aug.setDate(qd_deb)

            if c.date_prochaine_augmentation:
                qd_p = QDate.fromString(c.date_prochaine_augmentation, "yyyy-MM-dd")
                if qd_p.isValid():
                    self._date_prochaine_aug.setDate(qd_p)

            self._chk_actif.blockSignals(True)
            self._chk_actif.setChecked(bool(c.is_actif))
            self._chk_actif.blockSignals(False)
            self._on_actif_toggled(bool(c.is_actif), loading=True)
            self._txt_notes.setText(c.notes or "")
            self._sync_bailleur_rs_info()

    def _on_sens_changed(self):
        """Adapte les libellés du formulaire selon le sens CHARGE (Locataire) ou PRODUIT (Bailleur)."""
        is_prod = (self._combo_sens.currentData() == "PRODUIT")
        if is_prod:
            self._gb_bailleur.setTitle("👤 Locataire (Client / Preneur)")
            self._btn_edit_tiers.setText("✏️ Fiche Tiers Locataire")
            self._txt_nom_bailleur.setPlaceholderText("Nom complet ou Raison sociale du locataire")
            self._chk_actif.setText("Contrat actif (État de résultat, Marge & IS/IRPP)")
        else:
            self._gb_bailleur.setTitle("👤 Propriétaire (Bailleur)")
            self._btn_edit_tiers.setText("✏️ Fiche Tiers Bailleur")
            self._txt_nom_bailleur.setPlaceholderText("Nom complet ou Raison sociale du propriétaire")
            self._chk_actif.setText("Contrat actif (déclarations mensuelles & TEJ)")

    def _on_actif_toggled(self, actif: bool, loading: bool = False):
        """Lie le passage Actif -> Inactif à la date de fin du contrat (fin de calcul du loyer)."""
        self._lbl_inactif_info.setVisible(not actif)
        if not actif:
            # Un contrat inactif doit avoir une date de fin explicite
            was_indet = self._chk_duree_indeterminee.isChecked()
            self._chk_duree_indeterminee.setChecked(False)
            self._chk_duree_indeterminee.setEnabled(False)
            self._date_fin.setEnabled(True)
            if not loading and was_indet:
                # Pré-remplir avec la date du jour (ou date_debut si ultérieure)
                today = QDate.currentDate()
                d_deb = self._date_debut.date()
                self._date_fin.setDate(today if today >= d_deb else d_deb)
                self._date_fin.setFocus()
        else:
            self._chk_duree_indeterminee.setEnabled(True)
            self._date_fin.setEnabled(not self._chk_duree_indeterminee.isChecked())

    def _save_contrat(self):
        designation = self._txt_designation.text().strip()
        bailleur = self._txt_nom_bailleur.text().strip()
        if not designation:
            styled_warning(self, "Validation", "Veuillez renseigner la désignation du local.")
            self._tabs.setCurrentIndex(0)
            self._txt_designation.setFocus()
            return
        if not bailleur:
            styled_warning(self, "Validation", "Veuillez renseigner le nom du propriétaire (bailleur).")
            self._tabs.setCurrentIndex(0)
            self._txt_nom_bailleur.setFocus()
            return

        loyer_init = self._spin_loyer_init.value()
        loyer_actuel = self._spin_loyer_actuel.value()
        if loyer_init <= 0:
            styled_warning(self, "Validation", "Le montant du loyer initial doit être supérieur à zéro.")
            self._tabs.setCurrentIndex(1)
            self._spin_loyer_init.setFocus()
            return

        taux_data = self._combo_taux_rs.currentData()
        if taux_data == -1:
            taux_rs = self._spin_taux_custom.value() / 100.0
        else:
            taux_rs = float(taux_data)

        code_dgi = int(self._combo_code_dgi.currentData() or 4)

        d_deb = self._date_debut.date().toString("yyyy-MM-dd")
        is_actif = self._chk_actif.isChecked()
        d_fin = None if (is_actif and self._chk_duree_indeterminee.isChecked()) else self._date_fin.date().toString("yyyy-MM-dd")
        if not is_actif and not d_fin:
            styled_warning(
                self, "Validation",
                "Un contrat inactif / résilié doit obligatoirement avoir une date de fin\n"
                "(cette date correspond à la fin du calcul du loyer)."
            )
            self._tabs.setCurrentIndex(1)
            self._date_fin.setEnabled(True)
            self._date_fin.setFocus()
            return
        if d_fin and d_fin < d_deb:
            styled_warning(
                self, "Validation",
                "La date de fin du contrat ne peut pas être antérieure à la date de début."
            )
            self._tabs.setCurrentIndex(1)
            self._date_fin.setFocus()
            return
        d_p_aug = self._date_prochaine_aug.date().toString("yyyy-MM-dd")

        try:
            with self._get_session() as session:
                if self.contrat_id:
                    c_target = session.query(ContratLocation).filter_by(id=self.contrat_id).first()
                else:
                    c_target = ContratLocation(societe_id=self.societe_id)

                if not c_target:
                    return

                c: Any = c_target
                c.designation_local = designation
                c.adresse_local = self._txt_adresse_local.text().strip() or None
                c.bailleur_nom = bailleur
                c.bailleur_cin = self._txt_cin_bailleur.text().strip() or None
                c.bailleur_identifiant_fiscal = self._txt_mf_bailleur.text().strip() or None
                c.bailleur_telephone = self._txt_tel_bailleur.text().strip() or None
                c.bailleur_email = self._txt_email_bailleur.text().strip() or None
                c.bailleur_adresse = self._txt_adresse_bailleur.text().strip() or None
                c.bailleur_tiers_id = self._selected_tiers_id
                c.date_debut = d_deb
                c.date_fin = d_fin
                c.loyer_initial_ht = loyer_init
                c.loyer_mensuel_ht = loyer_actuel
                c.taux_retenue = taux_rs
                c.code_retenue = code_dgi
                c.sens_contrat = str(self._combo_sens.currentData() or "CHARGE")
                c.soumis_tva = self._chk_soumis_tva.isChecked()
                c.taux_tva = self._spin_taux_tva.value() if c.soumis_tva else 0.0
                c.taux_augmentation = self._spin_taux_aug.value()
                c.periodicite_augmentation = self._combo_periodicite_aug.currentText()
                c.date_debut_augmentation = self._date_debut_aug.date().toString("yyyy-MM-dd")
                c.date_prochaine_augmentation = d_p_aug
                c.is_actif = self._chk_actif.isChecked()
                c.notes = self._txt_notes.text().strip() or None

                # Synchronisation automatique de la fiche Tiers du bailleur (Remarque 15)
                from models import Tiers, TypeTiers
                import re as _re, unicodedata as _ud
                t_bailleur: Any = None
                if self._selected_tiers_id:
                    t_bailleur = session.query(Tiers).filter_by(id=self._selected_tiers_id).first()
                elif bailleur:
                    def _norm_b_name(v):
                        s = _ud.normalize("NFKD", v or "").encode("ascii", "ignore").decode("utf-8")
                        return _re.sub(r"[^a-z0-9]", "", s.lower())
                    def _norm_b_mf(v):
                        return _re.sub(r"[^A-Z0-9]", "", (v or "").upper())[:8]
                    def _norm_b_cin(v):
                        d = _re.sub(r"\D", "", v or "")
                        return d.zfill(8) if len(d) in (7, 8) else d

                    cin_search = _norm_b_cin(self._txt_cin_bailleur.text().strip())
                    mf_search = _norm_b_mf(self._txt_mf_bailleur.text().strip())
                    nom_search = _norm_b_name(bailleur)

                    candidats = session.query(Tiers).filter(
                        (Tiers.societe_id == self.societe_id) | (Tiers.societe_id.is_(None))
                    ).all()
                    for cand in candidats:
                        if mf_search and len(mf_search) >= 7 and _norm_b_mf(cand.identifiant_fiscal) == mf_search:
                            t_bailleur = cand
                            break
                        if cin_search and len(cin_search) == 8 and _norm_b_cin(cand.cin) == cin_search:
                            t_bailleur = cand
                            break
                    if t_bailleur is None and nom_search:
                        for cand in candidats:
                            if _norm_b_name(cand.nom) == nom_search:
                                t_bailleur = cand
                                break
                    # Recherche globale (tous dossiers) avant toute création : évite les doublons inter-sociétés
                    if t_bailleur is None:
                        from models import find_existing_tiers
                        t_bailleur = find_existing_tiers(
                            session,
                            mf=self._txt_mf_bailleur.text().strip() or None,
                            cin=self._txt_cin_bailleur.text().strip() or None,
                            nom=bailleur,
                        )

                if t_bailleur:
                    from models import associate_tiers_to_societe
                    associate_tiers_to_societe(session, t_bailleur, self.societe_id)
                    t_bailleur.is_bailleur = True
                    t_bailleur.nom = bailleur
                    cin_b = self._txt_cin_bailleur.text().strip() or None
                    if cin_b:
                        t_bailleur.cin = cin_b
                        t_bailleur.type_personne = "PP"
                    mf_b = self._txt_mf_bailleur.text().strip() or None
                    if mf_b:
                        t_bailleur.identifiant_fiscal = mf_b
                    t_bailleur.telephone = self._txt_tel_bailleur.text().strip() or None
                    t_bailleur.email = self._txt_email_bailleur.text().strip() or None
                    t_bailleur.adresse = self._txt_adresse_bailleur.text().strip() or None
                    c.bailleur_tiers_id = t_bailleur.id
                elif bailleur:
                    new_t = Tiers(
                        nom=bailleur,
                        type_tiers=TypeTiers.FOURNISSEUR,
                        societe_id=self.societe_id,
                        cin=self._txt_cin_bailleur.text().strip() or None,
                        identifiant_fiscal=self._txt_mf_bailleur.text().strip() or None,
                        telephone=self._txt_tel_bailleur.text().strip() or None,
                        email=self._txt_email_bailleur.text().strip() or None,
                        adresse=self._txt_adresse_bailleur.text().strip() or None,
                        type_personne="PP" if self._txt_cin_bailleur.text().strip() else "PM",
                        rs_applicable=True,
                        rs_defaut_taux=taux_rs,
                        rs_defaut_code=code_dgi
                    )
                    session.add(new_t)
                    session.flush()
                    c.bailleur_tiers_id = new_t.id

                if not self.contrat_id:
                    session.add(c)
                session.flush()

                # Si demandé, générer l'historique des augmentations échues
                if hasattr(self, '_chk_auto_gen_historique') and self._chk_auto_gen_historique.isChecked():
                    generer_historique_augmentations_auto(session, c)

                session.commit()
            if hasattr(self, "_dirty_tracker"):
                self._dirty_tracker.mark_clean()
            self.accept()
        except Exception as e:
            logger.error(f"Erreur enregistrement contrat : {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'enregistrer le contrat : {e}")


# ── Dialogue d'Augmentation de Loyer ──────────────────────────────────────────

class AugmentationLoyerDialogQt(QDialog):
    """Enregistre une augmentation de loyer avec calcul automatique et historique."""

    def __init__(self, parent: Optional[QWidget], db_session_factory: Callable, contrat_id: int):
        super().__init__(parent)
        self.db_session = (lambda s=db_session_factory: safe_db_session(s))
        self.contrat_id = contrat_id

        self.setWindowTitle("📈 Appliquer une Augmentation de Loyer")
        self.resize(520, 360)
        self._build_ui()
        self._load_contrat_info()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(12)

        fl = QFormLayout()
        fl.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self._lbl_contrat = QLabel("Chargement...")
        self._lbl_contrat.setStyleSheet("font-weight:bold; color:#0d6efd;")
        fl.addRow("Contrat :", self._lbl_contrat)

        self._lbl_loyer_actuel = QLabel("0.000 DT HT")
        self._lbl_loyer_actuel.setStyleSheet("font-weight:bold; font-size:11pt; color:#166534;")
        fl.addRow("Loyer actuel :", self._lbl_loyer_actuel)

        self._date_effet = QDateEdit(QDate.currentDate())
        self._date_effet.setCalendarPopup(True)
        self._date_effet.setDisplayFormat("dd/MM/yyyy")
        fl.addRow("Date d'effet * :", self._date_effet)

        h_calc = QHBoxLayout()
        self._spin_pct = QDoubleSpinBox()
        self._spin_pct.setRange(0.0, 100.0)
        self._spin_pct.setDecimals(2)
        self._spin_pct.setSuffix(" %")
        self._spin_pct.setValue(5.0)
        self._spin_pct.valueChanged.connect(self._recalc_nouveau_loyer)

        self._spin_nouveau_loyer = QDoubleSpinBox()
        self._spin_nouveau_loyer.setRange(0.0, 999999.0)
        self._spin_nouveau_loyer.setDecimals(3)
        self._spin_nouveau_loyer.setSuffix(" DT HT")
        self._spin_nouveau_loyer.valueChanged.connect(self._on_nouveau_loyer_changed)

        h_calc.addWidget(QLabel("Taux : +"))
        h_calc.addWidget(self._spin_pct)
        h_calc.addSpacing(10)
        h_calc.addWidget(QLabel("→ Nouveau montant :"))
        h_calc.addWidget(self._spin_nouveau_loyer)
        fl.addRow("Calcul augmentation :", h_calc)

        self._txt_motif = QLineEdit("Augmentation contractuelle annuelle")
        fl.addRow("Motif / Référence :", self._txt_motif)

        self._chk_update_prochaine = QCheckBox("Avancer automatiquement la date de prochaine augmentation (+1 an)")
        self._chk_update_prochaine.setChecked(True)
        fl.addRow("", self._chk_update_prochaine)

        vl.addLayout(fl)

        bar_btn = QHBoxLayout()
        bar_btn.addStretch()
        btn_cancel = QPushButton("Annuler")
        btn_cancel.clicked.connect(self.reject)

        btn_save = QPushButton("✅ Valider l'Augmentation")
        btn_save.setStyleSheet(f"background:{COLORS['success']};color:white;font-weight:bold;padding:6px 14px;border-radius:4px;")
        btn_save.clicked.connect(self._save_augmentation)

        bar_btn.addWidget(btn_cancel)
        bar_btn.addWidget(btn_save)
        vl.addLayout(bar_btn)

    def _load_contrat_info(self):
        with self.db_session() as session:
            c = session.query(ContratLocation).filter_by(id=self.contrat_id).first()
            if not c:
                return
            self._loyer_actuel = float(c.loyer_mensuel_ht or c.loyer_initial_ht or 0.0)
            self._lbl_contrat.setText(f"{c.designation_local} (Bailleur : {c.bailleur_nom})")
            self._lbl_loyer_actuel.setText(f"{self._loyer_actuel:.3f} DT HT")

            # Init avec le taux prévu du contrat
            pct = float(c.taux_augmentation or 5.0)
            self._spin_pct.setValue(pct)
            self._recalc_nouveau_loyer()

    def _recalc_nouveau_loyer(self):
        pct = self._spin_pct.value()
        nouv = round(self._loyer_actuel * (1.0 + pct / 100.0), 3)
        self._spin_nouveau_loyer.blockSignals(True)
        self._spin_nouveau_loyer.setValue(nouv)
        self._spin_nouveau_loyer.blockSignals(False)

    def _on_nouveau_loyer_changed(self, nouv: float):
        if self._loyer_actuel > 0:
            pct = round(((nouv - self._loyer_actuel) / self._loyer_actuel) * 100.0, 2)
            self._spin_pct.blockSignals(True)
            self._spin_pct.setValue(pct)
            self._spin_pct.blockSignals(False)

    def _save_augmentation(self):
        nouv = self._spin_nouveau_loyer.value()
        if nouv <= self._loyer_actuel:
            if QMessageBox.question(
                self, "Confirmation",
                f"Le nouveau loyer ({nouv:.3f} DT) n'est pas supérieur à l'ancien ({self._loyer_actuel:.3f} DT).\nVoulez-vous continuer ?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            ) != QMessageBox.StandardButton.Yes:
                return

        d_effet = self._date_effet.date().toString("yyyy-MM-dd")
        motif = self._txt_motif.text().strip() or "Augmentation loyer"

        try:
            with self.db_session() as session:
                c = session.query(ContratLocation).filter_by(id=self.contrat_id).first()
                if not c:
                    return

                aug = AugmentationLoyer(
                    contrat_id=c.id,
                    date_effet=d_effet,
                    ancien_loyer=self._loyer_actuel,
                    nouveau_loyer=nouv,
                    taux_pourcentage=self._spin_pct.value(),
                    motif=motif
                )
                session.add(aug)

                # Mettre à jour le loyer actuel en vigueur sur le contrat
                c_any: Any = c
                c_any.loyer_mensuel_ht = nouv
                if self._chk_update_prochaine.isChecked():
                    per = str(getattr(c, 'periodicite_augmentation', 'Annuelle') or "")
                    qd_eff = self._date_effet.date()
                    if "2" in per:
                        next_d = qd_eff.addYears(2)
                    elif "3" in per or "trienn" in per.lower():
                        next_d = qd_eff.addYears(3)
                    elif "5" in per:
                        next_d = qd_eff.addYears(5)
                    elif "semestr" in per.lower() or "6" in per:
                        next_d = qd_eff.addMonths(6)
                    else:
                        next_d = qd_eff.addYears(1)
                    c_any.date_prochaine_augmentation = next_d.toString("yyyy-MM-dd")

                session.commit()
            styled_info(self, "Augmentation Validée", f"Le loyer a été mis à jour avec succès : {nouv:.3f} DT HT.")
            self.accept()
        except Exception as e:
            logger.error(f"Erreur application augmentation : {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'enregistrer l'augmentation : {e}")


# ── Dialogue de Correction d'une Augmentation (Remarque 6) ───────────────────

class AugmentationEditDialogQt(QDialog):
    """Permet de corriger une augmentation de loyer existante (Remarque 6)."""

    def __init__(self, parent: Optional[QWidget], db_session_factory: Callable, aug_id: int):
        super().__init__(parent)
        self.db_session = (lambda s=db_session_factory: safe_db_session(s))
        self.aug_id = aug_id

        self.setWindowTitle("✏️ Corriger une Augmentation de Loyer")
        self.resize(520, 350)
        self._build_ui()
        self._load_data()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(12)

        fl = QFormLayout()
        fl.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self._lbl_contrat = QLabel("—")
        self._lbl_contrat.setStyleSheet("font-weight:bold; color:#0d6efd;")
        fl.addRow("Contrat :", self._lbl_contrat)

        self._date_effet = QDateEdit()
        self._date_effet.setCalendarPopup(True)
        self._date_effet.setDisplayFormat("dd/MM/yyyy")
        fl.addRow("Date d'effet * :", self._date_effet)

        self._spin_ancien = QDoubleSpinBox()
        self._spin_ancien.setRange(0.0, 999999.0)
        self._spin_ancien.setDecimals(3)
        self._spin_ancien.setSuffix(" DT HT")
        self._spin_ancien.valueChanged.connect(self._recalc_taux)
        fl.addRow("Ancien loyer :", self._spin_ancien)

        h_calc = QHBoxLayout()
        self._spin_pct = QDoubleSpinBox()
        self._spin_pct.setRange(-100.0, 500.0)
        self._spin_pct.setDecimals(2)
        self._spin_pct.setSuffix(" %")
        self._spin_pct.valueChanged.connect(self._on_pct_changed)

        self._spin_nouveau = QDoubleSpinBox()
        self._spin_nouveau.setRange(0.0, 999999.0)
        self._spin_nouveau.setDecimals(3)
        self._spin_nouveau.setSuffix(" DT HT")
        self._spin_nouveau.valueChanged.connect(self._on_nouveau_changed)

        h_calc.addWidget(QLabel("Taux : +"))
        h_calc.addWidget(self._spin_pct)
        h_calc.addSpacing(10)
        h_calc.addWidget(QLabel("→ Nouveau montant :"))
        h_calc.addWidget(self._spin_nouveau)
        fl.addRow("Nouveau loyer :", h_calc)

        self._txt_motif = QLineEdit()
        fl.addRow("Motif :", self._txt_motif)

        self._chk_sync_contrat = QCheckBox("Mettre à jour le loyer actuel du contrat si c'est la dernière augmentation")
        self._chk_sync_contrat.setChecked(True)
        fl.addRow("", self._chk_sync_contrat)

        vl.addLayout(fl)

        bar_btn = QHBoxLayout()
        bar_btn.addStretch()
        btn_cancel = QPushButton("Annuler")
        btn_cancel.clicked.connect(self.reject)

        btn_save = QPushButton("💾 Enregistrer les modifications")
        btn_save.setStyleSheet(f"background:{COLORS['success']};color:white;font-weight:bold;padding:6px 14px;border-radius:4px;")
        btn_save.clicked.connect(self._save_data)

        bar_btn.addWidget(btn_cancel)
        bar_btn.addWidget(btn_save)
        vl.addLayout(bar_btn)

    def _load_data(self):
        with self.db_session() as session:
            aug = session.query(AugmentationLoyer).filter_by(id=self.aug_id).first()
            if not aug:
                styled_warning(self, "Erreur", "Augmentation introuvable.")
                self.reject()
                return

            c = session.query(ContratLocation).filter_by(id=aug.contrat_id).first()
            if c:
                self._lbl_contrat.setText(f"{c.designation_local} ({c.bailleur_nom})")

            qd = QDate.fromString(str(aug.date_effet or ""), "yyyy-MM-dd")
            if qd.isValid():
                self._date_effet.setDate(qd)

            self._spin_ancien.setValue(float(aug.ancien_loyer or 0.0))
            self._spin_nouveau.setValue(float(aug.nouveau_loyer or 0.0))
            self._spin_pct.setValue(float(aug.taux_pourcentage or 0.0))
            self._txt_motif.setText(aug.motif or "")

    def _recalc_taux(self):
        anc = self._spin_ancien.value()
        nouv = self._spin_nouveau.value()
        if anc > 0:
            pct = round(((nouv - anc) / anc) * 100.0, 2)
            self._spin_pct.blockSignals(True)
            self._spin_pct.setValue(pct)
            self._spin_pct.blockSignals(False)

    def _on_pct_changed(self, pct: float):
        anc = self._spin_ancien.value()
        if anc > 0:
            nouv = round(anc * (1.0 + pct / 100.0), 3)
            self._spin_nouveau.blockSignals(True)
            self._spin_nouveau.setValue(nouv)
            self._spin_nouveau.blockSignals(False)

    def _on_nouveau_changed(self, nouv: float):
        anc = self._spin_ancien.value()
        if anc > 0:
            pct = round(((nouv - anc) / anc) * 100.0, 2)
            self._spin_pct.blockSignals(True)
            self._spin_pct.setValue(pct)
            self._spin_pct.blockSignals(False)

    def _save_data(self):
        d_effet = self._date_effet.date().toString("yyyy-MM-dd")
        anc = self._spin_ancien.value()
        nouv = self._spin_nouveau.value()
        pct = self._spin_pct.value()
        motif = self._txt_motif.text().strip() or "Augmentation loyer"

        try:
            with self.db_session() as session:
                aug = session.query(AugmentationLoyer).filter_by(id=self.aug_id).first()
                if not aug:
                    return
                aug.date_effet = d_effet
                aug.ancien_loyer = anc
                aug.nouveau_loyer = nouv
                aug.taux_pourcentage = pct
                aug.motif = motif

                if self._chk_sync_contrat.isChecked():
                    c = session.query(ContratLocation).filter_by(id=aug.contrat_id).first()
                    if c:
                        latest = session.query(AugmentationLoyer).filter_by(contrat_id=c.id)\
                                        .order_by(AugmentationLoyer.date_effet.desc()).first()
                        if latest and latest.id == aug.id:
                            c.loyer_mensuel_ht = nouv

                session.commit()
            styled_info(self, "Succès", "L'augmentation a été modifiée avec succès.")
            self.accept()
        except Exception as e:
            styled_critical(self, "Erreur", f"Impossible d'enregistrer les modifications : {e}")


# ── Dialogue Historique des Augmentations ─────────────────────────────────────

class HistoriqueAugmentationsDialogQt(QDialog):
    """Affiche la chronologie des augmentations pour un contrat avec correction et impression (Remarque 6)."""

    def __init__(self, parent: Optional[QWidget], db_session_factory: Callable, contrat_id: int):
        super().__init__(parent)
        self.db_session = (lambda s=db_session_factory: safe_db_session(s))
        self.contrat_id = contrat_id

        self.setWindowTitle("📜 Historique des Augmentations de Loyer")
        self.resize(760, 460)
        self._build_ui()
        self._load_table()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(10)

        self._lbl_header = QLabel("Historique des révisions du contrat")
        self._lbl_header.setStyleSheet(f"font-weight:bold; font-size:11pt; color:{COLORS['text_primary']};")
        vl.addWidget(self._lbl_header)

        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels([
            "Date d'effet", "Ancien Loyer", "Nouveau Loyer", "Hausse (%)", "Motif", "Date Saisie"
        ])
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.cellDoubleClicked.connect(lambda r, c: self._edit_augmentation())
        vl.addWidget(self._table)

        bar_btn = QHBoxLayout()

        btn_auto = QPushButton("⚡ Remplir l'historique auto")
        btn_auto.setToolTip("Générer automatiquement toutes les augmentations échues depuis le début du contrat")
        btn_auto.setStyleSheet(f"background:#0d9488;color:white;font-weight:600;padding:6px 14px;border-radius:4px;")
        btn_auto.clicked.connect(self._auto_fill_history)
        bar_btn.addWidget(btn_auto)

        btn_edit = QPushButton("✏️ Modifier / Corriger")
        btn_edit.setToolTip("Corriger l'augmentation sélectionnée (date d'effet, montants, taux, motif)")
        btn_edit.setStyleSheet(f"background:{COLORS.get('warning', '#f59e0b')};color:white;font-weight:600;padding:6px 14px;border-radius:4px;")
        btn_edit.clicked.connect(self._edit_augmentation)
        bar_btn.addWidget(btn_edit)

        btn_del = QPushButton("🗑 Supprimer")
        btn_del.setToolTip("Supprimer l'augmentation sélectionnée")
        btn_del.setStyleSheet(f"background:{COLORS.get('error', '#dc3545')};color:white;font-weight:600;padding:6px 14px;border-radius:4px;")
        btn_del.clicked.connect(self._del_augmentation)
        bar_btn.addWidget(btn_del)

        btn_print = QPushButton("🖨️ Imprimer l'historique")
        btn_print.setToolTip("Imprimer ou exporter en PDF la chronologie des augmentations du contrat")
        btn_print.setStyleSheet(f"background:{COLORS.get('primary', '#2563eb')};color:white;font-weight:600;padding:6px 14px;border-radius:4px;")
        btn_print.clicked.connect(self._print_historique)
        bar_btn.addWidget(btn_print)

        bar_btn.addStretch()

        btn_close = QPushButton("Fermer")
        btn_close.clicked.connect(self.accept)
        bar_btn.addWidget(btn_close)
        vl.addLayout(bar_btn)

    def _load_table(self):
        with self.db_session() as session:
            c = session.query(ContratLocation).filter_by(id=self.contrat_id).first()
            if not c:
                return
            self._lbl_header.setText(f"Contrat : {c.designation_local} — Bailleur : {c.bailleur_nom}")
            augs = session.query(AugmentationLoyer).filter_by(contrat_id=self.contrat_id)\
                          .order_by(AugmentationLoyer.date_effet.desc()).all()

            self._table.setRowCount(len(augs))
            for r, a in enumerate(augs):
                it_date = QTableWidgetItem(str(a.date_effet or ""))
                it_date.setData(Qt.ItemDataRole.UserRole, a.id)
                self._table.setItem(r, 0, it_date)
                self._table.setItem(r, 1, QTableWidgetItem(f"{float(a.ancien_loyer or 0):.3f} DT"))
                self._table.setItem(r, 2, QTableWidgetItem(f"{float(a.nouveau_loyer or 0):.3f} DT"))
                self._table.setItem(r, 3, QTableWidgetItem(f"+{float(a.taux_pourcentage or 0):.2f} %"))
                self._table.setItem(r, 4, QTableWidgetItem(a.motif or ""))
                dt_str = a.created_at.strftime("%d/%m/%Y %H:%M") if a.created_at else "—"
                self._table.setItem(r, 5, QTableWidgetItem(dt_str))

    def _auto_fill_history(self):
        """Génère automatiquement les augmentations échues depuis la date de début du contrat."""
        with self.db_session() as session:
            c = session.query(ContratLocation).filter_by(id=self.contrat_id).first()
            if not c:
                return
            taux = float(c.taux_augmentation or 0)
            per = c.periodicite_augmentation or "Annuelle (1 an)"
            if taux <= 0 or "sans" in per.lower():
                styled_warning(self, "Augmentations", "Ce contrat n'a pas de clause d'augmentation active (taux à 0% ou sans augmentation).")
                return

            reply = QMessageBox.question(
                self, "Génération automatique de l'historique",
                f"Voulez-vous générer automatiquement toutes les augmentations échues pour ce contrat ?\n\n"
                f"• Début du contrat : {c.date_debut}\n"
                f"• Loyer initial : {float(c.loyer_initial_ht or 0):.3f} DT HT\n"
                f"• Clause : +{taux:.2f}% ({per})\n\n"
                f"Chaque palier échu sera calculé et ajouté à l'historique,\n"
                f"et le loyer actuel du contrat sera actualisé.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

            creees = generer_historique_augmentations_auto(session, c)
            session.commit()

        if creees:
            styled_info(self, "Historique généré", f"{len(creees)} augmentation(s) ont été générées automatiquement.\nLe loyer actuel du contrat a été mis à jour.")
        else:
            styled_info(self, "Information", "Toutes les augmentations échues sont déjà présentes dans l'historique.")
        self._load_table()

    def _edit_augmentation(self):
        """Ouvre le dialogue de modification de l'augmentation sélectionnée."""
        r = self._table.currentRow()
        if r < 0:
            styled_warning(self, "Sélection", "Veuillez sélectionner une augmentation à modifier.")
            return
        it = self._table.item(r, 0)
        if not it:
            return
        aug_id = it.data(Qt.ItemDataRole.UserRole)
        dlg = AugmentationEditDialogQt(self, self.db_session, aug_id)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._load_table()

    def _del_augmentation(self):
        r = self._table.currentRow()
        if r < 0:
            styled_warning(self, "Sélection", "Veuillez sélectionner une augmentation à supprimer.")
            return
        it = self._table.item(r, 0)
        if not it:
            return
        aug_id = it.data(Qt.ItemDataRole.UserRole)
        if QMessageBox.question(
            self, "Confirmation", "Voulez-vous vraiment supprimer cet enregistrement d'augmentation ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) != QMessageBox.StandardButton.Yes:
            return

        with self.db_session() as session:
            aug = session.query(AugmentationLoyer).filter_by(id=aug_id).first()
            if aug:
                cid = aug.contrat_id
                session.delete(aug)
                session.commit()
                # Recalculer le loyer_mensuel_ht du contrat selon la dernière augmentation restante
                c = session.query(ContratLocation).filter_by(id=cid).first()
                if c:
                    latest = session.query(AugmentationLoyer).filter_by(contrat_id=cid)\
                                    .order_by(AugmentationLoyer.date_effet.desc()).first()
                    c.loyer_mensuel_ht = latest.nouveau_loyer if latest else (c.loyer_initial_ht or 0.0)
                    session.commit()
        self._load_table()

    def _print_historique(self):
        """Imprime ou exporte l'historique des augmentations en PDF vectoriel (ReportLab)."""
        import tempfile
        import os as _os
        try:
            with self.db_session() as session:
                c = session.query(ContratLocation).filter_by(id=self.contrat_id).first()
                if not c:
                    return
                soc = session.query(Societe).filter_by(id=c.societe_id).first()
                _ = list(c.augmentations)
                tmp_path = _os.path.join(
                    tempfile.gettempdir(),
                    f"historique_loyer_contrat_{self.contrat_id}.pdf",
                )
                exporter_contrats_pdf(
                    tmp_path,
                    soc,
                    [c],
                    inclure_historique=True,
                    titre_filtre=f"Historique — {c.designation_local or ''}",
                )
            from paie_pdf_qt import afficher_apercu_pdf
            afficher_apercu_pdf(
                self,
                tmp_path,
                f"historique_loyer_contrat_{self.contrat_id}_{date.today().strftime('%Y%m%d')}.pdf",
                title="Aperçu de l'Historique des Augmentations de Loyer",
                landscape_mode=True,
            )
        except Exception as e:
            logger.error(f"Erreur impression historique loyer : {e}", exc_info=True)
            styled_critical(self, "Erreur Impression", str(e))


# ── Dialogue Principal : Gestion des Contrats de Location ─────────────────────

class ContratsLocationDialogQt(QDialog):
    """
    Gestionnaire central des contrats de location :
    - Vue d'ensemble des locaux loués et propriétaires
    - Création, modification, archivage
    - Application des augmentations de loyer
    - Synchronisation avec la déclaration mensuelle (Retenue Source)
    """

    contrats_updated = Signal()

    def __init__(self, parent: QWidget, db_session_factory: Callable,
                 societe_id: int, current_declaration_id: Optional[int] = None):
        super().__init__(parent)
        self.db_session = (lambda s=db_session_factory: safe_db_session(s))
        self.societe_id = societe_id
        self.current_declaration_id = current_declaration_id

        self.db_manager: Any = None
        if hasattr(db_session_factory, "get_session"):
            self.db_manager = db_session_factory
        elif parent is not None and hasattr(parent, "db_manager"):
            self.db_manager = parent.db_manager
        if self.db_manager is None:
            self.db_manager = _DbManagerAdapter(db_session_factory)

        self.setWindowTitle("🏢 Gestion des Contrats de Location & Retenues sur Loyers")
        self.resize(1150, 680)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self._build_ui()
        self._load_contrats()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(12, 12, 12, 12)
        vl.setSpacing(10)

        # ── 1. En-tête Récapitulatif ──────────────────────────────────
        header_widget = QWidget()
        header_widget.setStyleSheet(
            f"background-color: {COLORS['surface_alt']}; border: 1px solid {COLORS['border']}; "
            "border-radius: 6px; padding: 6px;"
        )
        hl = QHBoxLayout(header_widget)
        self._lbl_soc_info = QLabel("Société...")
        self._lbl_soc_info.setStyleSheet(f"font-weight: bold; font-size: 11pt; color: {COLORS['text_primary']}; border: none;")
        hl.addWidget(self._lbl_soc_info)
        hl.addStretch()

        self._lbl_kpi = QLabel("0 contrat(s) | Loyers mensuels : 0.000 DT | Retenue mensuelle : 0.000 DT")
        self._lbl_kpi.setStyleSheet(f"font-weight: 600; font-size: 10pt; color: {COLORS['info']}; border: none;")
        hl.addWidget(self._lbl_kpi)
        vl.addWidget(header_widget)

        # Bannière d'alertes (augmentations échues / contrats arrivant à expiration)
        self._lbl_alertes = QLabel("")
        self._lbl_alertes.setWordWrap(True)
        self._lbl_alertes.setStyleSheet(
            f"background-color: {COLORS['warning_light']}; color: {COLORS['warning']}; "
            f"border: 1px solid {COLORS['warning']}; "
            "border-radius: 6px; padding: 6px 10px; font-weight: 600; font-size: 9pt;"
        )
        self._lbl_alertes.setVisible(False)
        vl.addWidget(self._lbl_alertes)

        # ── 2. Barre d'outils ─────────────────────────────────────────
        bar = QHBoxLayout()
        self._btn_add = QPushButton("➕ Nouveau Contrat")
        self._btn_add.setStyleSheet(f"background:{COLORS['success']};color:white;font-weight:bold;padding:6px 14px;border-radius:4px;")
        self._btn_add.clicked.connect(self._on_add_contrat)

        self._btn_edit = QPushButton("✏️ Modifier")
        self._btn_edit.setStyleSheet(f"background:{COLORS['primary']};color:white;padding:6px 14px;border-radius:4px;")
        self._btn_edit.clicked.connect(self._on_edit_contrat)

        self._btn_aug = QPushButton("📈 Appliquer Augmentation")
        self._btn_aug.setStyleSheet("background:#7c3aed;color:white;font-weight:600;padding:6px 14px;border-radius:4px;")
        self._btn_aug.clicked.connect(self._on_appliquer_augmentation)

        self._btn_hist = QPushButton("📜 Historique Augmentations")
        self._btn_hist.setStyleSheet("background:#475569;color:white;padding:6px 12px;border-radius:4px;")
        self._btn_hist.clicked.connect(self._on_historique_augmentations)

        self._btn_del = QPushButton("🗑 Supprimer")
        self._btn_del.setStyleSheet(f"background:{COLORS.get('error', '#dc3545')};color:white;padding:6px 12px;border-radius:4px;")
        self._btn_del.clicked.connect(self._on_del_contrat)

        self._btn_sync = QPushButton("⚡ Sync RS Loyers")
        self._btn_sync.setStyleSheet("background:#0284c7;color:white;font-weight:bold;padding:6px 12px;border-radius:4px;")
        self._btn_sync.setToolTip(
            "Génère et synchronise automatiquement les retenues à la source sur loyers CHARGES (Code DGI 4/5/1)\n"
            "dans la déclaration mensuelle active pour l'export TEJ."
        )
        self._btn_sync.clicked.connect(self._on_sync_declaration)

        self._btn_facturer_prod = QPushButton("🧾 Facturer Loyers Produits")
        self._btn_facturer_prod.setStyleSheet("background:#0F766E;color:white;font-weight:bold;padding:6px 12px;border-radius:4px;")
        self._btn_facturer_prod.setToolTip(
            "Génère en 1 clic les factures de vente mensuelles pour tous les contrats PRODUIT actifs du mois."
        )
        self._btn_facturer_prod.clicked.connect(self._on_facturer_produits)

        self._btn_echeancier = QPushButton("📅 Échéancier & Règlements")
        self._btn_echeancier.setStyleSheet("background:#1D4ED8;color:white;font-weight:bold;padding:6px 12px;border-radius:4px;")
        self._btn_echeancier.setToolTip(
            "Ouvre le suivi mensuel des paiements (Charges) et encaissements (Produits) avec impression de chèque/virement."
        )
        self._btn_echeancier.clicked.connect(self._on_open_echeancier)

        bar.addWidget(self._btn_add)
        bar.addWidget(self._btn_edit)
        bar.addWidget(self._btn_aug)
        bar.addWidget(self._btn_hist)
        bar.addWidget(self._btn_del)
        bar.addSpacing(10)
        bar.addWidget(self._btn_sync)
        bar.addWidget(self._btn_facturer_prod)
        bar.addWidget(self._btn_echeancier)
        bar.addStretch()
        bar.addWidget(QLabel("Afficher :"))
        self._combo_filtre_sens = QComboBox()
        self._combo_filtre_sens.addItem("Tous les contrats", "ALL")
        self._combo_filtre_sens.addItem("📤 Loyers Payés (Charges)", "CHARGE")
        self._combo_filtre_sens.addItem("📥 Loyers Perçus (Produits)", "PRODUIT")
        self._combo_filtre_sens.currentIndexChanged.connect(self._load_contrats)
        bar.addWidget(self._combo_filtre_sens)
        vl.addLayout(bar)

        # ── 3. Tableau des Contrats ───────────────────────────────────
        self._table = QTableWidget(0, 11)
        headers = [
            "Local / Désignation (Sens)", "Bailleur / Locataire", "Identifiant (CIN / MF)",
            "Date Début", "Date Fin", "Loyer Mensuel HT", "Taux RS", "Montant RS",
            "Prochaine Échéance Augm.", "Clause Augm.", "Statut"
        ]
        self._table.setHorizontalHeaderLabels(headers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.doubleClicked.connect(self._on_edit_contrat)
        vl.addWidget(self._table, stretch=1)

        # ── 4. Barre Inférieure ───────────────────────────────────────
        bar_bot = QHBoxLayout()
        lbl_hint = QLabel("💡 Astuce : Double-cliquez sur un contrat pour le modifier rapidement.")
        lbl_hint.setStyleSheet("color:#64748b; font-style:italic;")
        bar_bot.addWidget(lbl_hint)
        bar_bot.addStretch()

        self._btn_pdf_print = QPushButton("🖨️ Exporter PDF / Imprimer…")
        self._btn_pdf_print.setStyleSheet("background:#334155;color:white;font-weight:bold;padding:6px 14px;border-radius:4px;")
        self._btn_pdf_print.setToolTip(
            "Exporter en PDF ou imprimer la liste des contrats (ou le contrat sélectionné), "
            "avec ou sans l'historique des augmentations de loyer."
        )
        self._btn_pdf_print.clicked.connect(self._on_export_print_contrats)
        bar_bot.addWidget(self._btn_pdf_print)

        btn_close = QPushButton("Fermer")
        btn_close.clicked.connect(self.accept)
        bar_bot.addWidget(btn_close)
        vl.addLayout(bar_bot)

    def _load_contrats(self):
        with self.db_session() as session:
            soc = session.query(Societe).filter_by(id=self.societe_id).first()
            if soc:
                self._lbl_soc_info.setText(f"Société : {soc.raison_sociale} (MF : {soc.identifiant_fiscal or '—'})")

            contrats_all = session.query(ContratLocation).filter_by(societe_id=self.societe_id)\
                                  .order_by(ContratLocation.is_actif.desc(), ContratLocation.date_debut.desc()).all()

            filtre_sens = self._combo_filtre_sens.currentData() if hasattr(self, "_combo_filtre_sens") else "ALL"
            if filtre_sens == "CHARGE":
                contrats = [c for c in contrats_all if not getattr(c, "is_produit", False)]
            elif filtre_sens == "PRODUIT":
                contrats = [c for c in contrats_all if getattr(c, "is_produit", False)]
            else:
                contrats = contrats_all

            self._table.setRowCount(len(contrats))
            tot_ch_loyers = 0.0
            tot_ch_rs = 0.0
            tot_pr_loyers = 0.0
            tot_pr_rs = 0.0

            for c in contrats_all:
                if not c.is_actif:
                    continue
                l_c = float(c.loyer_mensuel_ht or c.loyer_initial_ht or 0.0)
                r_c = round(l_c * float(c.taux_retenue or 0.15), 3)
                if getattr(c, "is_produit", False):
                    tot_pr_loyers += l_c
                    tot_pr_rs += r_c
                else:
                    tot_ch_loyers += l_c
                    tot_ch_rs += r_c

            for r, c in enumerate(contrats):
                loyer = float(c.loyer_mensuel_ht or c.loyer_initial_ht or 0.0)
                taux = float(c.taux_retenue or 0.15)
                rs = round(loyer * taux, 3)
                is_prod = getattr(c, "is_produit", False)
                badge = "📥 [PRODUIT] " if is_prod else "📤 [CHARGE] "

                it_local = QTableWidgetItem(f"{badge}{c.designation_local or ''}")
                it_local.setData(Qt.ItemDataRole.UserRole, c.id)
                if is_prod:
                    it_local.setForeground(QBrush(QColor("#0F766E")))

                ident = c.bailleur_identifiant_fiscal or c.bailleur_cin or "—"
                d_deb = c.date_debut or "—"
                d_fin = c.date_fin or "Indéterminée"
                p_aug = c.date_prochaine_augmentation or "—"
                per_str = getattr(c, 'periodicite_augmentation', 'Annuelle') or "Annuelle"
                deb_aug = getattr(c, 'date_debut_augmentation', None)
                if c.taux_augmentation:
                    aug_info = f"+{c.taux_augmentation:.1f} % ({per_str})"
                    if deb_aug:
                        aug_info += f" dès {deb_aug}"
                else:
                    aug_info = "Non définie"
                if c.is_actif:
                    statut_str = "Actif"
                elif c.date_fin:
                    statut_str = f"Inactif (fin {c.date_fin})"
                else:
                    statut_str = "Inactif / Résilié"

                self._table.setItem(r, 0, it_local)
                self._table.setItem(r, 1, QTableWidgetItem(c.bailleur_nom or ""))
                self._table.setItem(r, 2, QTableWidgetItem(ident))
                self._table.setItem(r, 3, QTableWidgetItem(d_deb))
                self._table.setItem(r, 4, QTableWidgetItem(d_fin))

                it_l = QTableWidgetItem(f"{loyer:.3f} DT")
                it_l.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._table.setItem(r, 5, it_l)

                it_t = QTableWidgetItem(f"{taux * 100:.1f} %")
                it_t.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self._table.setItem(r, 6, it_t)

                it_rs = QTableWidgetItem(f"{rs:.3f} DT")
                it_rs.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                it_rs.setForeground(QBrush(QColor("#047857")))
                self._table.setItem(r, 7, it_rs)

                self._table.setItem(r, 8, QTableWidgetItem(p_aug))
                self._table.setItem(r, 9, QTableWidgetItem(aug_info))

                it_st = QTableWidgetItem(statut_str)
                it_st.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if c.is_actif:
                    it_st.setForeground(QBrush(QColor("#166534")))
                else:
                    it_st.setForeground(QBrush(QColor("#94a3b8")))
                self._table.setItem(r, 10, it_st)

            nb_actifs = sum(1 for c in contrats_all if c.is_actif)
            if tot_pr_loyers > 0.0:
                net_loc = tot_pr_loyers - tot_ch_loyers
                self._lbl_kpi.setText(
                    f"{len(contrats_all)} contrat(s) ({nb_actifs} actif(s)) | "
                    f"📤 Charges : {tot_ch_loyers:.3f} DT (RS {tot_ch_rs:.3f}) | "
                    f"📥 Produits : {tot_pr_loyers:.3f} DT (RS subie {tot_pr_rs:.3f}) | "
                    f"Net : {net_loc:+.3f} DT/mois"
                )
            else:
                self._lbl_kpi.setText(
                    f"{len(contrats_all)} contrat(s) ({nb_actifs} actif(s)) | "
                    f"Loyers mensuels : {tot_ch_loyers:.3f} DT HT | Retenue mensuelle : {tot_ch_rs:.3f} DT"
                )

            alertes = get_alertes_contrats(session, self.societe_id)
            if alertes:
                self._lbl_alertes.setText("  •  ".join(alertes[:4]) + (f"  (+{len(alertes) - 4} autre(s))" if len(alertes) > 4 else ""))
                self._lbl_alertes.setVisible(True)
            else:
                self._lbl_alertes.setVisible(False)

    def _selected_contrat_id(self) -> Optional[int]:
        r = self._table.currentRow()
        if r < 0:
            return None
        it = self._table.item(r, 0)
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def _on_add_contrat(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        dlg = ContratEditDialogQt(self, self.db_session, self.societe_id)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._load_contrats()
            self.contrats_updated.emit()

    def _on_edit_contrat(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        cid = self._selected_contrat_id()
        if not cid:
            styled_warning(self, "Sélection", "Veuillez sélectionner un contrat à modifier.")
            return
        dlg = ContratEditDialogQt(self, self.db_session, self.societe_id, contrat_id=cid)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._load_contrats()
            self.contrats_updated.emit()

    def _on_appliquer_augmentation(self):
        cid = self._selected_contrat_id()
        if not cid:
            styled_warning(self, "Sélection", "Veuillez sélectionner un contrat auquel appliquer une augmentation.")
            return
        dlg = AugmentationLoyerDialogQt(self, self.db_session, cid)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._load_contrats()
            self.contrats_updated.emit()

    def _on_historique_augmentations(self):
        cid = self._selected_contrat_id()
        if not cid:
            styled_warning(self, "Sélection", "Veuillez sélectionner un contrat pour consulter son historique.")
            return
        dlg = HistoriqueAugmentationsDialogQt(self, self.db_session, cid)
        dlg.exec()
        self._load_contrats()

    def _on_del_contrat(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        cid = self._selected_contrat_id()
        if not cid:
            styled_warning(self, "Sélection", "Veuillez sélectionner un contrat à supprimer.")
            return
        if QMessageBox.question(
            self, "Confirmation", "Voulez-vous vraiment supprimer ce contrat de location et ses augmentations associées ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) != QMessageBox.StandardButton.Yes:
            return

        with self.db_session() as session:
            session.query(RetenueDetail).filter_by(contrat_location_id=cid).update(
                {RetenueDetail.contrat_location_id: None}, synchronize_session=False
            )
            c = session.query(ContratLocation).filter_by(id=cid).first()
            if c:
                session.delete(c)
                session.commit()
        self._load_contrats()
        self.contrats_updated.emit()

    def _on_sync_declaration(self):
        if not self.current_declaration_id:
            styled_warning(self, "Déclaration requise", "Veuillez d'abord ouvrir ou charger une déclaration mensuelle.")
            return

        try:
            with self.db_session() as session:
                res = synchroniser_retenues_loyers(session, self.current_declaration_id)

            if res["count"] == 0:
                styled_info(self, "Synchronisation Retenues", "Aucun contrat de location actif trouvé pour ce mois.")
            else:
                styled_info(
                    self, "Retenues sur Loyers Mises à Jour",
                    f"✅ {res['count']} contrat(s) de location synchronisé(s) dans la déclaration !\n\n"
                    f"• Total Loyers HT : {res['total_loyers']:.3f} DT\n"
                    f"• Total Retenue Source : {res['total_rs']:.3f} DT\n\n"
                    "Les certificats TEJ correspondants sont prêts pour l'export."
                )
            self.contrats_updated.emit()
        except Exception as e:
            logger.error(f"Erreur synchronisation retenues loyers : {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Échec de la mise à jour des retenues : {e}")

    def _on_facturer_produits(self):
        if not self.current_declaration_id:
            styled_warning(self, "Déclaration requise", "Veuillez d'abord ouvrir ou charger une déclaration mensuelle.")
            return
        try:
            with self.db_session() as session:
                res = generer_factures_vente_loyers(session, self.current_declaration_id)
            if res["created"] == 0 and res["skipped"] == 0:
                styled_info(self, "Facturation Loyers", "Aucun contrat de location PRODUIT actif trouvé pour ce mois.")
            else:
                styled_info(
                    self, "Factures de Vente Loyers Générées",
                    f"✅ {res['created']} facture(s) de vente créée(s) ({res['skipped']} déjà existante(s)).\n\n"
                    f"• Total HT : {res['total_ht']:.3f} DT\n"
                    f"• Total TTC : {res['total_ttc']:.3f} DT"
                )
            self.contrats_updated.emit()
        except Exception as e:
            logger.error(f"Erreur facturation loyers produits : {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Échec de la génération des factures de vente : {e}")

    def _on_open_echeancier(self):
        an = date.today().year
        mo = date.today().month
        if self.current_declaration_id:
            try:
                with self.db_session() as session:
                    d = session.query(DeclarationMensuelle).filter_by(id=self.current_declaration_id).first()
                    if d:
                        an, mo = int(d.annee), int(d.mois)
            except Exception:
                pass
        dlg = EcheancierLoyersDialogQt(self, self.db_session, self.societe_id, annee=an, mois=mo, db_manager=self.db_manager)
        dlg.exec()

    def _on_export_print_contrats(self):
        """Ouvre le dialogue d'options d'export PDF / impression (avec ou sans historique des augmentations)."""
        from PySide6.QtWidgets import QRadioButton, QFileDialog
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl

        sel_id = self._selected_contrat_id()
        filtre_sens = self._combo_filtre_sens.currentData() if hasattr(self, "_combo_filtre_sens") else "ALL"
        filtre_lbl = self._combo_filtre_sens.currentText() if hasattr(self, "_combo_filtre_sens") else "Tous les contrats"

        opt_dlg = QDialog(self)
        opt_dlg.setWindowTitle("🖨️ Exporter PDF / Imprimer — Contrats de Location")
        opt_dlg.setMinimumWidth(440)
        vl = QVBoxLayout(opt_dlg)
        vl.setSpacing(10)

        gb_scope = QGroupBox("Périmètre d'édition")
        vl_s = QVBoxLayout(gb_scope)
        rb_all = QRadioButton(f"Tous les contrats affichés ({filtre_lbl})")
        rb_sel = QRadioButton("Uniquement le contrat sélectionné")
        rb_all.setChecked(True)
        rb_sel.setEnabled(sel_id is not None)
        vl_s.addWidget(rb_all)
        vl_s.addWidget(rb_sel)
        vl.addWidget(gb_scope)

        chk_hist = QCheckBox("Inclure l'historique détaillé des augmentations de loyer")
        chk_hist.setChecked(True)
        chk_hist.setStyleSheet("font-weight: 600;")
        vl.addWidget(chk_hist)

        action_choice = {"mode": None}
        btns = QHBoxLayout()
        btn_pdf = QPushButton("📄 Exporter en PDF…")
        btn_pdf.setStyleSheet("background:#0F766E;color:white;font-weight:bold;padding:6px 14px;border-radius:4px;")
        btn_prt = QPushButton("🖨️ Aperçu & Imprimer")
        btn_prt.setStyleSheet(f"background:{COLORS['primary']};color:white;font-weight:bold;padding:6px 14px;border-radius:4px;")
        btn_ko = QPushButton("Annuler")

        def _choose(m):
            action_choice["mode"] = m
            opt_dlg.accept()

        btn_pdf.clicked.connect(lambda: _choose("pdf"))
        btn_prt.clicked.connect(lambda: _choose("print"))
        btn_ko.clicked.connect(opt_dlg.reject)
        btns.addWidget(btn_pdf)
        btns.addWidget(btn_prt)
        btns.addStretch()
        btns.addWidget(btn_ko)
        vl.addLayout(btns)

        if opt_dlg.exec() != QDialog.DialogCode.Accepted or not action_choice["mode"]:
            return

        inclure_hist = chk_hist.isChecked()
        only_selected = rb_sel.isChecked() and sel_id is not None

        try:
            with self.db_session() as session:
                soc = session.query(Societe).filter_by(id=self.societe_id).first()
                q = session.query(ContratLocation).filter_by(societe_id=self.societe_id)
                if only_selected:
                    contrats = q.filter_by(id=sel_id).all()
                    titre_f = "Fiche Contrat Sélectionné"
                else:
                    contrats = q.order_by(ContratLocation.is_actif.desc(), ContratLocation.date_debut.desc()).all()
                    if filtre_sens == "CHARGE":
                        contrats = [c for c in contrats if not getattr(c, "is_produit", False)]
                    elif filtre_sens == "PRODUIT":
                        contrats = [c for c in contrats if getattr(c, "is_produit", False)]
                    titre_f = filtre_lbl

                if not contrats:
                    styled_warning(self, "Aucun contrat", "Aucun contrat à exporter ou imprimer.")
                    return

                # Précharger les augmentations avant fermeture de session
                for c in contrats:
                    _ = list(c.augmentations)

                if action_choice["mode"] == "pdf":
                    suffix = "avec_historique" if inclure_hist else "synthese"
                    default_name = f"contrats_location_{suffix}_{date.today().strftime('%Y%m%d')}.pdf"
                    filepath, _ = QFileDialog.getSaveFileName(
                        self, "Exporter les Contrats de Location en PDF", default_name, "Fichiers PDF (*.pdf)"
                    )
                    if not filepath:
                        return
                    exporter_contrats_pdf(
                        filepath, soc, contrats, inclure_historique=inclure_hist, titre_filtre=titre_f
                    )
                    if QMessageBox.question(
                        self, "PDF Généré",
                        f"✅ Export PDF enregistré :\n{filepath}\n\nVoulez-vous l'ouvrir maintenant ?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                    ) == QMessageBox.StandardButton.Yes:
                        QDesktopServices.openUrl(QUrl.fromLocalFile(filepath))
                else:
                    import tempfile, os as _os
                    tmp_path = _os.path.join(
                        tempfile.gettempdir(),
                        f"contrats_location_preview_{self.societe_id}.pdf",
                    )
                    exporter_contrats_pdf(
                        tmp_path, soc, contrats, inclure_historique=inclure_hist, titre_filtre=titre_f
                    )
                    from paie_pdf_qt import afficher_apercu_pdf
                    suffix = "avec_historique" if inclure_hist else "synthese"
                    afficher_apercu_pdf(
                        self,
                        tmp_path,
                        f"contrats_location_{suffix}_{date.today().strftime('%Y%m%d')}.pdf",
                        title="Aperçu avant impression — Contrats de Location",
                        landscape_mode=True,
                    )
        except Exception as e:
            logger.error(f"Erreur export/impression contrats : {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible de générer l'édition PDF / impression : {e}")


class EcheancierLoyersDialogQt(QDialog):
    """Suivi mensuel des échéances de loyers (paiements Charges & encaissements Produits + impression chèque)."""

    def __init__(self, parent, db_session_factory, societe_id: int, annee: int, mois: int, db_manager=None):
        super().__init__(parent)
        self.db_session = db_session_factory
        self.societe_id = societe_id
        self.db_manager = db_manager
        self.setWindowTitle("📅 Échéancier & Règlements des Loyers")
        self.resize(1120, 600)
        self._build_ui(annee, mois)
        self._refresh(generate=True)

    def _build_ui(self, annee: int, mois: int):
        vl = QVBoxLayout(self)
        vl.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel("Mois :"))
        self._sp_mois = QSpinBox()
        self._sp_mois.setRange(1, 12)
        self._sp_mois.setValue(mois)
        top.addWidget(self._sp_mois)

        top.addWidget(QLabel("Année :"))
        self._sp_annee = QSpinBox()
        self._sp_annee.setRange(2000, 2100)
        self._sp_annee.setValue(annee)
        top.addWidget(self._sp_annee)

        self._cb_sens = QComboBox()
        self._cb_sens.addItem("Tous", "ALL")
        self._cb_sens.addItem("📤 Charges (Payés)", "CHARGE")
        self._cb_sens.addItem("📥 Produits (Perçus)", "PRODUIT")
        top.addWidget(self._cb_sens)

        btn_gen = QPushButton("🔄 Générer / Actualiser")
        btn_gen.setStyleSheet(f"background:{COLORS['primary']};color:white;font-weight:bold;padding:5px 12px;border-radius:4px;")
        btn_gen.clicked.connect(lambda: self._refresh(generate=True))
        top.addWidget(btn_gen)

        top.addStretch()
        self._lbl_tot = QLabel("")
        self._lbl_tot.setStyleSheet("font-weight:600; color:#0369a1;")
        top.addWidget(self._lbl_tot)
        vl.addLayout(top)

        self._sp_mois.valueChanged.connect(lambda: self._refresh(generate=True))
        self._sp_annee.valueChanged.connect(lambda: self._refresh(generate=True))
        self._cb_sens.currentIndexChanged.connect(lambda: self._refresh(generate=False))

        self._table = QTableWidget(0, 10)
        self._table.setHorizontalHeaderLabels([
            "Sens", "Local", "Bailleur / Locataire", "HT", "TVA", "TTC", "RS",
            "Net à régler", "Statut", "Règlement (Date / Mode / Réf)"
        ])
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.horizontalHeader().setStretchLastSection(True)
        vl.addWidget(self._table, stretch=1)

        bot = QHBoxLayout()
        btn_pay = QPushButton("✅ Enregistrer Règlement / Encaissement")
        btn_pay.setStyleSheet(f"background:{COLORS['success']};color:white;font-weight:bold;padding:6px 14px;border-radius:4px;")
        btn_pay.clicked.connect(self._on_mark_regle)
        bot.addWidget(btn_pay)

        btn_print = QPushButton("🖨️ Imprimer Chèque / Virement")
        btn_print.setStyleSheet("background:#7c3aed;color:white;font-weight:bold;padding:6px 14px;border-radius:4px;")
        btn_print.clicked.connect(self._on_print_cheque)
        bot.addWidget(btn_print)

        bot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.clicked.connect(self.accept)
        bot.addWidget(btn_close)
        vl.addLayout(bot)

    def _selected_echeance_id(self) -> Optional[int]:
        r = self._table.currentRow()
        if r < 0:
            return None
        it = self._table.item(r, 0)
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def _refresh(self, generate: bool = False):
        an = self._sp_annee.value()
        mo = self._sp_mois.value()
        filtre = self._cb_sens.currentData()
        with self.db_session() as session:
            if generate:
                generer_echeances_loyers_mois(session, self.societe_id, an, mo)
            q = session.query(EcheanceLoyer).filter_by(societe_id=self.societe_id, annee=an, mois=mo)
            rows = q.order_by(EcheanceLoyer.sens_contrat.asc(), EcheanceLoyer.id.asc()).all()
            if filtre in ("CHARGE", "PRODUIT"):
                rows = [e for e in rows if (e.sens_contrat or "CHARGE").upper() == filtre]

            self._table.setRowCount(len(rows))
            tot_ch = tot_pr = 0.0
            for idx, e in enumerate(rows):
                c = session.query(ContratLocation).filter_by(id=e.contrat_id).first()
                is_prod = (e.sens_contrat or "CHARGE").upper() == "PRODUIT"
                if is_prod:
                    tot_pr += float(e.net_a_regler or 0.0)
                else:
                    tot_ch += float(e.net_a_regler or 0.0)

                it_s = QTableWidgetItem("📥 PRODUIT" if is_prod else "📤 CHARGE")
                it_s.setData(Qt.ItemDataRole.UserRole, e.id)
                if is_prod:
                    it_s.setForeground(QBrush(QColor("#0F766E")))
                self._table.setItem(idx, 0, it_s)
                self._table.setItem(idx, 1, QTableWidgetItem(c.designation_local if c else f"#{e.contrat_id}"))
                self._table.setItem(idx, 2, QTableWidgetItem(c.bailleur_nom if c else "—"))
                for col_i, val in enumerate([e.montant_ht, e.montant_tva, e.montant_ttc, e.montant_rs, e.net_a_regler], start=3):
                    it_v = QTableWidgetItem(f"{float(val or 0.0):.3f}")
                    it_v.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._table.setItem(idx, col_i, it_v)

                st = e.statut or "En attente"
                it_st = QTableWidgetItem(st)
                it_st.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if st in ("Payé", "Encaissé"):
                    it_st.setForeground(QBrush(QColor("#166534")))
                elif st == "Impayé":
                    it_st.setForeground(QBrush(QColor("#dc2626")))
                self._table.setItem(idx, 8, it_st)

                reg_txt = " — ".join(x for x in [e.date_reglement, e.mode_reglement, e.reference_reglement] if x) or "—"
                self._table.setItem(idx, 9, QTableWidgetItem(reg_txt))

            self._lbl_tot.setText(f"Net Charges : {tot_ch:.3f} DT  |  Net Produits : {tot_pr:.3f} DT")

    def _on_mark_regle(self):
        eid = self._selected_echeance_id()
        if not eid:
            styled_warning(self, "Sélection", "Veuillez sélectionner une échéance.")
            return
        with self.db_session() as session:
            ech = session.query(EcheanceLoyer).filter_by(id=eid).first()
            if not ech:
                return
            is_prod = (ech.sens_contrat or "CHARGE").upper() == "PRODUIT"
            dlg = QDialog(self)
            dlg.setWindowTitle("Enregistrer Encaissement" if is_prod else "Enregistrer Règlement")
            fl = QFormLayout(dlg)
            cb_st = QComboBox()
            cb_st.addItems(["Encaissé" if is_prod else "Payé", "En attente", "Impayé"])
            if ech.statut in ("Payé", "Encaissé", "En attente", "Impayé"):
                cb_st.setCurrentText(ech.statut)
            ed_dt = QDateEdit(QDate.fromString(ech.date_reglement, "yyyy-MM-dd") if ech.date_reglement else QDate.currentDate())
            ed_dt.setCalendarPopup(True)
            ed_dt.setDisplayFormat("dd/MM/yyyy")
            cb_mode = QComboBox()
            cb_mode.addItems(["Chèque", "Virement", "Espèces", "Traite"])
            if ech.mode_reglement:
                cb_mode.setCurrentText(ech.mode_reglement)
            ed_ref = QLineEdit(ech.reference_reglement or "")
            ed_ref.setPlaceholderText("N° chèque / référence virement...")
            fl.addRow("Statut :", cb_st)
            fl.addRow("Date :", ed_dt)
            fl.addRow("Mode :", cb_mode)
            fl.addRow("Référence :", ed_ref)
            btns = QHBoxLayout()
            b_ok = QPushButton("Valider")
            b_ko = QPushButton("Annuler")
            b_ok.clicked.connect(dlg.accept)
            b_ko.clicked.connect(dlg.reject)
            btns.addStretch(); btns.addWidget(b_ok); btns.addWidget(b_ko)
            fl.addRow(btns)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                ech.statut = cb_st.currentText()
                ech.date_reglement = ed_dt.date().toString("yyyy-MM-dd") if ech.statut in ("Payé", "Encaissé") else None
                ech.mode_reglement = cb_mode.currentText()
                ech.reference_reglement = ed_ref.text().strip() or None
                session.commit()
        self._refresh(generate=False)

    def _on_print_cheque(self):
        eid = self._selected_echeance_id()
        if not eid:
            styled_warning(self, "Sélection", "Veuillez sélectionner une échéance de loyer à imprimer.")
            return
        try:
            from modules.cheque_printer.ui.cheque_printer_dialog import ChequePrinterDialog, map_mode_to_print_type
            with self.db_session() as session:
                ech = session.query(EcheanceLoyer).filter_by(id=eid).first()
                if not ech:
                    return
                if (ech.sens_contrat or "CHARGE").upper() == "PRODUIT":
                    styled_warning(self, "Information", "L'impression de chèque/virement concerne les loyers payés (Charges).")
                    return
                c = session.query(ContratLocation).filter_by(id=ech.contrat_id).first()
                soc = session.query(Societe).filter_by(id=self.societe_id).first()
                mode_str = ech.mode_reglement or "Chèque"
                ptype = map_mode_to_print_type(mode_str) or "cheque"
                prefill = {
                    "type": ptype,
                    "tiers_id": c.bailleur_tiers_id if c else None,
                    "tiers_nom": c.bailleur_nom if c else "",
                    "montant": float(ech.net_a_regler or 0.0),
                    "numero": ech.reference_reglement or "",
                    "motif": f"Loyer {ech.mois:02d}/{ech.annee} — {c.designation_local if c else ''}",
                    "date_emission": ech.date_reglement or date.today().strftime("%Y-%m-%d"),
                }
            dlg = ChequePrinterDialog(
                self, self.db_manager, societe=soc,
                initial_tab=ptype, prefill=prefill, payment_type_filter=ptype,
            )
            dlg.exec()
        except Exception as e:
            logger.error(f"Erreur impression paiement loyer : {e}", exc_info=True)
            styled_critical(self, "Erreur Impression", str(e))


def _fmt_date_fr(val: Any, default: str = "—") -> str:
    """Convertit une date ISO (YYYY-MM-DD) ou date/datetime en DD/MM/YYYY."""
    if not val:
        return default
    if isinstance(val, (datetime, date)):
        return val.strftime("%d/%m/%Y")
    s = str(val).strip()
    if not s:
        return default
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return f"{m.group(3)}/{m.group(2)}/{m.group(1)}"
    return s


def _fmt_mt(val: float, signed: bool = False) -> str:
    """Formate un montant avec séparateur de milliers espace et 3 décimales."""
    fmt = f"{val:+,.3f}" if signed else f"{val:,.3f}"
    return fmt.replace(",", " ")


def build_contrats_location_html(
    soc: Any,
    contrats: list[Any],
    inclure_historique: bool = True,
    titre_filtre: str = "",
) -> str:
    """Construit un document HTML A4 Paysage propre pour l'export et l'impression des contrats."""
    import html as _h

    soc_nom = _h.escape(str(getattr(soc, "raison_sociale", "") or "Société"))
    soc_mf = _h.escape(str(getattr(soc, "identifiant_fiscal", "") or "—"))
    soc_adr = _h.escape(str(getattr(soc, "adresse", "") or ""))
    today_str = date.today().strftime("%d/%m/%Y")
    filtre_html = f" — {_h.escape(titre_filtre)}" if titre_filtre else ""
    hist_badge = "Avec historique des augmentations" if inclure_historique else "Synthèse (sans historique)"

    tot_ch = tot_ch_rs = tot_pr = tot_pr_rs = 0.0
    tot_init = tot_act = tot_rs = 0.0
    nb_actifs = 0
    for c in contrats:
        l_i = float(getattr(c, "loyer_initial_ht", 0.0) or 0.0)
        l_m = float(getattr(c, "loyer_mensuel_ht", 0.0) or l_i)
        rs_m = round(l_m * float(getattr(c, "taux_retenue", 0.15) or 0.0), 3)
        tot_init += l_i
        tot_act += l_m
        tot_rs += rs_m
        if getattr(c, "is_actif", False):
            nb_actifs += 1
            if getattr(c, "is_produit", False):
                tot_pr += l_m
                tot_pr_rs += rs_m
            else:
                tot_ch += l_m
                tot_ch_rs += rs_m

    rows_html = []
    for idx, c in enumerate(contrats):
        bg = "#F8FAFC" if idx % 2 == 1 else "#FFFFFF"
        is_prod = bool(getattr(c, "is_produit", False))
        sens_lbl = "PRODUIT" if is_prod else "CHARGE"
        sens_color = "#0F766E" if is_prod else "#B45309"
        l_init = float(getattr(c, "loyer_initial_ht", 0.0) or 0.0)
        l_act = float(getattr(c, "loyer_mensuel_ht", 0.0) or l_init)
        t_rs = float(getattr(c, "taux_retenue", 0.15) or 0.0)
        mt_rs = round(l_act * t_rs, 3)
        tva_str = f"{float(getattr(c, 'taux_tva', 19.0) or 0.0):.0f}%" if getattr(c, "soumis_tva", False) else "0%"
        d_deb = _h.escape(_fmt_date_fr(getattr(c, "date_debut", None), "—"))
        d_fin = _h.escape(_fmt_date_fr(getattr(c, "date_fin", None), "Indét."))
        ident = _h.escape(str(getattr(c, "bailleur_identifiant_fiscal", "") or getattr(c, "bailleur_cin", "") or "—"))
        p_aug = _h.escape(_fmt_date_fr(getattr(c, "date_prochaine_augmentation", None), "—"))
        t_aug = float(getattr(c, "taux_augmentation", 0.0) or 0.0)
        clause = f"+{t_aug:.1f}%" if t_aug > 0 else "—"
        if getattr(c, "is_actif", False):
            st_html = '<span style="color:#166534;font-weight:bold;">Actif</span>'
        else:
            st_html = f'<span style="color:#64748b;">Inactif ({d_fin})</span>'

        rows_html.append(
            f"<tr style='background:{bg};'>"
            f"<td style='color:{sens_color};font-weight:bold;text-align:center;'>{sens_lbl}</td>"
            f"<td><b>{_h.escape(str(getattr(c, 'designation_local', '') or ''))}</b></td>"
            f"<td>{_h.escape(str(getattr(c, 'bailleur_nom', '') or ''))}</td>"
            f"<td>{ident}</td>"
            f"<td style='text-align:center;'>{d_deb} → {d_fin}</td>"
            f"<td style='text-align:right;'>{_fmt_mt(l_init)}</td>"
            f"<td style='text-align:right;font-weight:bold;'>{_fmt_mt(l_act)}</td>"
            f"<td style='text-align:center;'>{tva_str}</td>"
            f"<td style='text-align:right;'>{t_rs*100:.1f}% ({_fmt_mt(mt_rs)})</td>"
            f"<td style='text-align:center;'>{clause} / {p_aug}</td>"
            f"<td style='text-align:center;'>{st_html}</td>"
            f"</tr>"
        )

    rows_html.append(
        f"<tr style='background:#EFF6FF;font-weight:bold;'>"
        f"<td colspan='5' style='text-align:right;color:#1E3A8A;'>TOTAL ({len(contrats)} contrat(s))</td>"
        f"<td style='text-align:right;color:#1E3A8A;'>{_fmt_mt(tot_init)}</td>"
        f"<td style='text-align:right;color:#1E3A8A;'>{_fmt_mt(tot_act)}</td>"
        f"<td></td>"
        f"<td style='text-align:right;color:#1E3A8A;'>{_fmt_mt(tot_rs)}</td>"
        f"<td colspan='2'></td>"
        f"</tr>"
    )

    hist_sections = []
    if inclure_historique:
        for c in contrats:
            augs = sorted(
                list(getattr(c, "augmentations", None) or []),
                key=lambda a: str(getattr(a, "date_effet", "") or "")
            )
            if not augs:
                continue
            a_rows = []
            for a_idx, a in enumerate(augs):
                a_bg = "#F8FAFC" if a_idx % 2 == 1 else "#FFFFFF"
                anc = float(getattr(a, "ancien_loyer", 0.0) or 0.0)
                nouv = float(getattr(a, "nouveau_loyer", 0.0) or 0.0)
                ecart = round(nouv - anc, 3)
                tx = float(getattr(a, "taux_pourcentage", 0.0) or 0.0)
                a_rows.append(
                    f"<tr style='background:{a_bg};'>"
                    f"<td style='text-align:center;'>{_h.escape(_fmt_date_fr(getattr(a, 'date_effet', None), '—'))}</td>"
                    f"<td style='text-align:right;'>{_fmt_mt(anc)} DT</td>"
                    f"<td style='text-align:center;'>+{tx:.2f} %</td>"
                    f"<td style='text-align:right;font-weight:bold;'>{_fmt_mt(nouv)} DT</td>"
                    f"<td style='text-align:right;color:#0F766E;'>+{_fmt_mt(ecart)} DT</td>"
                    f"<td>{_h.escape(str(getattr(a, 'motif', '') or '—'))}</td>"
                    f"</tr>"
                )
            sens_tag = "PRODUIT" if getattr(c, "is_produit", False) else "CHARGE"
            hist_sections.append(
                f"<div style='margin-top:14px; page-break-inside:avoid;'>"
                f"<h4 style='margin:0 0 4px 0; color:#1E3A8A; font-size:10pt;'>"
                f"Historique des augmentations — [{sens_tag}] "
                f"{_h.escape(str(getattr(c, 'designation_local', '') or ''))} "
                f"({_h.escape(str(getattr(c, 'bailleur_nom', '') or ''))}) — {len(augs)} palier(s)"
                f"</h4>"
                f"<table class='sub' width='100%'>"
                f"<thead><tr><th>Date d'effet</th><th>Ancien Loyer HT</th><th>Taux</th>"
                f"<th>Nouveau Loyer HT</th><th>Écart</th><th>Motif</th></tr></thead>"
                f"<tbody>{''.join(a_rows)}</tbody></table></div>"
            )

    hist_block = ""
    if inclure_historique:
        if hist_sections:
            hist_block = (
                "<h3 style='margin-top:18px; color:#0F172A; border-bottom:2px solid #2563EB; padding-bottom:4px;'>"
                "Détail de l'historique des augmentations de loyer</h3>"
                + "".join(hist_sections)
            )
        else:
            hist_block = (
                "<p style='margin-top:14px; color:#64748b; font-style:italic;'>"
                "Aucune augmentation enregistrée sur les contrats sélectionnés.</p>"
            )

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<style>
  body {{ font-family: 'Segoe UI', Arial, sans-serif; font-size: 8.5pt; color: #0F172A; }}
  h2 {{ margin: 0 0 4px 0; color: #1E3A8A; font-size: 13pt; }}
  .meta {{ color: #475569; font-size: 8.5pt; margin-bottom: 10px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 6px; }}
  th {{ background: #1E3A8A; color: #FFFFFF; padding: 5px 6px; border: 1px solid #1E3A8A; font-size: 8pt; }}
  td {{ padding: 4px 6px; border: 1px solid #CBD5E1; font-size: 8pt; }}
  table.sub th {{ background: #475569; border-color: #475569; }}
</style></head><body>
  <h2>État des Contrats de Location{filtre_html}</h2>
  <div class="meta">
    <b>{soc_nom}</b> — MF : {soc_mf}{(' — ' + soc_adr) if soc_adr else ''} &nbsp;|&nbsp;
    Édité le {today_str} &nbsp;|&nbsp; <i>{hist_badge}</i>
  </div>
  <table width="100%" style="background:#F1F5F9;border:1px solid #CBD5E1;margin-bottom:10px;">
    <tr>
      <td style="border:none;padding:6px 10px;"><b>{len(contrats)}</b> contrat(s) ({nb_actifs} actif(s))</td>
      <td style="border:none;padding:6px 10px;"><b>Charges actives :</b> {_fmt_mt(tot_ch)} DT/mois (RS : {_fmt_mt(tot_ch_rs)} DT)</td>
      <td style="border:none;padding:6px 10px;"><b>Produits actifs :</b> {_fmt_mt(tot_pr)} DT/mois (RS subie : {_fmt_mt(tot_pr_rs)} DT)</td>
      <td style="border:none;padding:6px 10px;text-align:right;"><b>Solde net :</b> {_fmt_mt(tot_pr - tot_ch, signed=True)} DT/mois</td>
    </tr>
  </table>
  <table width="100%">
    <thead>
      <tr>
        <th>Sens</th><th>Local</th><th>Bailleur / Locataire</th><th>CIN / MF</th>
        <th>Période</th><th>Loyer Init.</th><th>Loyer Actuel</th><th>TVA</th>
        <th>RS (Taux / Mt)</th><th>Augm. / Proch.</th><th>Statut</th>
      </tr>
    </thead>
    <tbody>{''.join(rows_html)}</tbody>
  </table>
  {hist_block}
</body></html>"""


def _configure_a4_landscape_printer(printer):
    from PySide6.QtGui import QPageLayout, QPageSize
    from PySide6.QtCore import QMarginsF
    printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    printer.setPageOrientation(QPageLayout.Orientation.Landscape)
    printer.setPageMargins(QMarginsF(10, 10, 10, 10), QPageLayout.Unit.Millimeter)


def _render_html_to_pdf(html_content: str, filepath: str) -> str:
    from PySide6.QtGui import QTextDocument
    from PySide6.QtPrintSupport import QPrinter
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(filepath)
    _configure_a4_landscape_printer(printer)
    doc = QTextDocument()
    doc.setDocumentMargin(0)
    doc.setPageSize(printer.pageRect(QPrinter.Unit.Point).size())
    doc.setHtml(html_content)
    doc.print_(printer)
    return filepath


def exporter_contrats_pdf(
    filepath: str,
    soc: Any,
    contrats: list[Any],
    inclure_historique: bool = True,
    titre_filtre: str = "",
) -> str:
    """Exporte une liste de contrats de location en PDF A4 Paysage vectoriel (ReportLab)."""
    import html as _h
    import os as _os
    from reportlab.lib import colors as rl_colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_RIGHT
    from reportlab.platypus import (
        SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, KeepTogether, HRFlowable,
    )
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    # Polices TrueType Unicode (support complet arabe + français) & reshaping BiDi
    try:
        from documents_salaries_pdf import _ensure_arabic_fonts, _ar
        font_reg, font_bold = _ensure_arabic_fonts()
    except Exception:
        font_reg, font_bold = "Helvetica", "Helvetica-Bold"
        def _ar(text: Any) -> str:
            return str(text or "")

    font_italic = font_reg
    font_bold_italic = font_bold
    if font_reg != "Helvetica":
        for fname, fpath, target in (
            ("ArialAR-Italic", r"C:\Windows\Fonts\ariali.ttf", "i"),
            ("ArialAR-BoldItalic", r"C:\Windows\Fonts\arialbi.ttf", "bi"),
        ):
            if _os.path.exists(fpath):
                try:
                    if fname not in pdfmetrics.getRegisteredFontNames():
                        pdfmetrics.registerFont(TTFont(fname, fpath))
                    if target == "i":
                        font_italic = fname
                    else:
                        font_bold_italic = fname
                except Exception:
                    pass
        try:
            pdfmetrics.registerFontFamily(
                font_reg,
                normal=font_reg,
                bold=font_bold,
                italic=font_italic,
                boldItalic=font_bold_italic,
            )
        except Exception:
            pass

    def _pdf_txt(val: Any) -> str:
        return _h.escape(_ar(str(val or "")))

    soc_nom = str(getattr(soc, "raison_sociale", "") or "Société")
    soc_mf = str(getattr(soc, "identifiant_fiscal", "") or "—")
    soc_adr = str(getattr(soc, "adresse", "") or "")
    today_str = date.today().strftime("%d/%m/%Y")
    filtre_txt = f" — {titre_filtre}" if titre_filtre else ""
    hist_badge = "Avec historique des augmentations" if inclure_historique else "Synthèse (sans historique)"

    # Palette
    NAVY = rl_colors.HexColor("#1E3A8A")
    SLATE_DARK = rl_colors.HexColor("#0F172A")
    SLATE_MED = rl_colors.HexColor("#475569")
    SLATE_LIGHT = rl_colors.HexColor("#F8FAFC")
    KPI_BG = rl_colors.HexColor("#F1F5F9")
    TOTAL_BG = rl_colors.HexColor("#EFF6FF")
    BORDER = rl_colors.HexColor("#CBD5E1")
    SUB_HDR = rl_colors.HexColor("#334155")
    BLUE_ACCENT = rl_colors.HexColor("#2563EB")

    # Styles
    base_styles = getSampleStyleSheet()
    st_title = ParagraphStyle(
        "LocTitle", parent=base_styles["Normal"],
        fontName=font_bold, fontSize=14, leading=18, textColor=NAVY,
    )
    st_meta = ParagraphStyle(
        "LocMeta", parent=base_styles["Normal"],
        fontName=font_reg, fontSize=8.5, leading=12, textColor=SLATE_MED,
    )
    st_kpi_lbl = ParagraphStyle(
        "LocKpiLbl", parent=base_styles["Normal"],
        fontName=font_bold, fontSize=7.5, leading=10, textColor=SLATE_MED,
    )
    st_kpi_val = ParagraphStyle(
        "LocKpiVal", parent=base_styles["Normal"],
        fontName=font_bold, fontSize=9.5, leading=12, textColor=SLATE_DARK,
    )
    st_kpi_sub = ParagraphStyle(
        "LocKpiSub", parent=base_styles["Normal"],
        fontName=font_reg, fontSize=7.5, leading=10, textColor=SLATE_MED,
    )
    st_th = ParagraphStyle(
        "LocTh", parent=base_styles["Normal"],
        fontName=font_bold, fontSize=7.8, leading=10, textColor=rl_colors.white, alignment=TA_CENTER,
    )
    st_cell = ParagraphStyle(
        "LocCell", parent=base_styles["Normal"],
        fontName=font_reg, fontSize=7.8, leading=10, textColor=SLATE_DARK, alignment=TA_LEFT,
    )
    st_cell_c = ParagraphStyle("LocCellC", parent=st_cell, alignment=TA_CENTER)
    st_cell_r = ParagraphStyle("LocCellR", parent=st_cell, alignment=TA_RIGHT)
    st_cell_b = ParagraphStyle("LocCellB", parent=st_cell, fontName=font_bold)
    st_cell_rb = ParagraphStyle("LocCellRB", parent=st_cell_r, fontName=font_bold)
    st_tot_r = ParagraphStyle(
        "LocTotR", parent=st_cell_rb, textColor=NAVY, fontSize=8.2,
    )
    st_sec = ParagraphStyle(
        "LocSec", parent=base_styles["Normal"],
        fontName=font_bold, fontSize=10.5, leading=14, textColor=SLATE_DARK,
        spaceBefore=6, spaceAfter=3,
    )
    st_sub = ParagraphStyle(
        "LocSub", parent=base_styles["Normal"],
        fontName=font_bold, fontSize=8.8, leading=12, textColor=NAVY,
        spaceBefore=4, spaceAfter=3,
    )

    # Canvas numéroté avec pied de page propre
    footer_left = f"{_ar(soc_nom)}  —  État des Contrats de Location  |  Édité le {today_str}"

    class _ContratsCanvas(rl_canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_page_states = []

        def showPage(self):
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            num_pages = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self._draw_footer(num_pages)
                super().showPage()
            super().save()

        def _draw_footer(self, page_count: int):
            self.saveState()
            page_w, _ = landscape(A4)
            self.setStrokeColor(BORDER)
            self.setLineWidth(0.5)
            self.line(12 * mm, 11 * mm, page_w - 12 * mm, 11 * mm)
            self.setFont(font_reg, 7.5)
            self.setFillColor(SLATE_MED)
            self.drawString(12 * mm, 7.2 * mm, footer_left)
            self.drawRightString(page_w - 12 * mm, 7.2 * mm, f"Page {self._pageNumber} / {page_count}")
            self.restoreState()

    doc = SimpleDocTemplate(
        filepath,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=15 * mm,
        title=f"État des Contrats de Location{filtre_txt}",
        author=soc_nom,
    )
    usable_w = landscape(A4)[0] - 24 * mm  # 273 mm

    # Totaux
    tot_ch = tot_ch_rs = tot_pr = tot_pr_rs = 0.0
    tot_init = tot_act = tot_rs = 0.0
    nb_actifs = 0
    for c in contrats:
        l_i = float(getattr(c, "loyer_initial_ht", 0.0) or 0.0)
        l_m = float(getattr(c, "loyer_mensuel_ht", 0.0) or l_i)
        rs_m = round(l_m * float(getattr(c, "taux_retenue", 0.15) or 0.0), 3)
        tot_init += l_i
        tot_act += l_m
        tot_rs += rs_m
        if getattr(c, "is_actif", False):
            nb_actifs += 1
            if getattr(c, "is_produit", False):
                tot_pr += l_m
                tot_pr_rs += rs_m
            else:
                tot_ch += l_m
                tot_ch_rs += rs_m

    story: list[Any] = []

    # 1. En-tête document
    meta_parts = [f"<b>{_pdf_txt(soc_nom)}</b>", f"MF : {_h.escape(soc_mf)}"]
    if soc_adr:
        meta_parts.append(_pdf_txt(soc_adr))
    hdr_left = [
        Paragraph(f"État des Contrats de Location{_pdf_txt(filtre_txt)}", st_title),
        Paragraph(" — ".join(meta_parts), st_meta),
    ]
    hdr_right = Paragraph(
        f"<font color='#475569'>Édité le <b>{today_str}</b><br/><i>{_h.escape(hist_badge)}</i></font>",
        ParagraphStyle("LocHdrR", parent=st_meta, alignment=TA_RIGHT),
    )
    hdr_tbl = Table([[hdr_left, hdr_right]], colWidths=[usable_w * 0.72, usable_w * 0.28])
    hdr_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(hdr_tbl)
    story.append(HRFlowable(width="100%", thickness=1.5, color=NAVY, spaceBefore=0, spaceAfter=6))

    # 2. Bandeau KPI (4 cartes alignées sur 100% largeur)
    solde_net = tot_pr - tot_ch
    solde_color = "#0F766E" if solde_net >= 0 else "#B45309"
    kpi_cells = [
        [
            Paragraph("CONTRATS", st_kpi_lbl),
            Paragraph(f"{len(contrats)} contrat(s)", st_kpi_val),
            Paragraph(f"{nb_actifs} actif(s) · {len(contrats) - nb_actifs} inactif(s)", st_kpi_sub),
        ],
        [
            Paragraph("CHARGES ACTIVES (LOYERS PAYÉS)", st_kpi_lbl),
            Paragraph(f"<font color='#B45309'>{_fmt_mt(tot_ch)} DT/mois</font>", st_kpi_val),
            Paragraph(f"RS mensuelle : {_fmt_mt(tot_ch_rs)} DT", st_kpi_sub),
        ],
        [
            Paragraph("PRODUITS ACTIFS (LOYERS PERÇUS)", st_kpi_lbl),
            Paragraph(f"<font color='#0F766E'>{_fmt_mt(tot_pr)} DT/mois</font>", st_kpi_val),
            Paragraph(f"RS subie : {_fmt_mt(tot_pr_rs)} DT", st_kpi_sub),
        ],
        [
            Paragraph("SOLDE NET MENSUEL", st_kpi_lbl),
            Paragraph(f"<font color='{solde_color}'>{_fmt_mt(solde_net, signed=True)} DT/mois</font>", st_kpi_val),
            Paragraph(f"Total RS (tous contrats) : {_fmt_mt(tot_rs)} DT", st_kpi_sub),
        ],
    ]
    kpi_tbl = Table([kpi_cells], colWidths=[usable_w * 0.20, usable_w * 0.27, usable_w * 0.27, usable_w * 0.26])
    kpi_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), KPI_BG),
        ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.6, BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(kpi_tbl)
    story.append(Spacer(1, 5 * mm))

    # 3. Tableau principal des contrats (somme des largeurs = 273 mm)
    col_w = [
        18 * mm,  # Sens
        31 * mm,  # Local
        40 * mm,  # Bailleur / Locataire
        24 * mm,  # CIN / MF
        35 * mm,  # Période
        22 * mm,  # Loyer Init.
        22 * mm,  # Loyer Actuel
        11 * mm,  # TVA
        27 * mm,  # RS (Taux / Mt)
        29 * mm,  # Augm. / Proch.
        14 * mm,  # Statut
    ]
    headers = [
        "Sens", "Local", "Bailleur / Locataire", "CIN / MF",
        "Période", "Loyer Init.", "Loyer Actuel", "TVA",
        "RS (Taux / Mt)", "Augm. / Proch.", "Statut",
    ]
    data_rows: list[list[Any]] = [[Paragraph(h, st_th) for h in headers]]
    for c in contrats:
        is_prod = bool(getattr(c, "is_produit", False))
        sens_lbl = "PRODUIT" if is_prod else "CHARGE"
        sens_hex = "#0F766E" if is_prod else "#B45309"
        l_init = float(getattr(c, "loyer_initial_ht", 0.0) or 0.0)
        l_act = float(getattr(c, "loyer_mensuel_ht", 0.0) or l_init)
        t_rs = float(getattr(c, "taux_retenue", 0.15) or 0.0)
        mt_rs = round(l_act * t_rs, 3)
        tva_str = f"{float(getattr(c, 'taux_tva', 19.0) or 0.0):.0f}%" if getattr(c, "soumis_tva", False) else "0%"
        d_deb = _fmt_date_fr(getattr(c, "date_debut", None), "—")
        d_fin = _fmt_date_fr(getattr(c, "date_fin", None), "Indét.")
        ident = str(getattr(c, "bailleur_identifiant_fiscal", "") or getattr(c, "bailleur_cin", "") or "—")
        p_aug = _fmt_date_fr(getattr(c, "date_prochaine_augmentation", None), "—")
        t_aug = float(getattr(c, "taux_augmentation", 0.0) or 0.0)
        clause = f"+{t_aug:.1f}%" if t_aug > 0 else "—"
        if getattr(c, "is_actif", False):
            st_p = Paragraph("<font color='#166534'><b>Actif</b></font>", st_cell_c)
        else:
            st_p = Paragraph(f"<font color='#64748B'>Inactif</font>", st_cell_c)

        data_rows.append([
            Paragraph(f"<font color='{sens_hex}'><b>{sens_lbl}</b></font>", st_cell_c),
            Paragraph(_pdf_txt(getattr(c, "designation_local", "")), st_cell_b),
            Paragraph(_pdf_txt(getattr(c, "bailleur_nom", "")), st_cell),
            Paragraph(_pdf_txt(ident), st_cell_c),
            Paragraph(f"{_h.escape(d_deb)} → {_h.escape(d_fin)}", st_cell_c),
            Paragraph(_fmt_mt(l_init), st_cell_r),
            Paragraph(_fmt_mt(l_act), st_cell_rb),
            Paragraph(tva_str, st_cell_c),
            Paragraph(f"{t_rs*100:.1f}% ({_fmt_mt(mt_rs)})", st_cell_r),
            Paragraph(f"{clause} / {_h.escape(p_aug)}", st_cell_c),
            st_p,
        ])

    # Ligne TOTAL
    total_row_idx = len(data_rows)
    data_rows.append([
        Paragraph(f"TOTAL ({len(contrats)} contrat(s))", st_tot_r),
        "", "", "", "",
        Paragraph(_fmt_mt(tot_init), st_tot_r),
        Paragraph(_fmt_mt(tot_act), st_tot_r),
        "",
        Paragraph(_fmt_mt(tot_rs), st_tot_r),
        "", "",
    ])

    main_tbl = Table(data_rows, colWidths=col_w, repeatRows=1)
    main_style = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.45, BORDER),
        ("BOX", (0, 0), (-1, -1), 0.75, NAVY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, 0), 5.5),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 5.5),
        ("TOPPADDING", (0, 1), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 4),
        ("SPAN", (0, total_row_idx), (4, total_row_idx)),
        ("SPAN", (9, total_row_idx), (10, total_row_idx)),
        ("BACKGROUND", (0, total_row_idx), (-1, total_row_idx), TOTAL_BG),
        ("LINEABOVE", (0, total_row_idx), (-1, total_row_idx), 1.0, NAVY),
        ("TOPPADDING", (0, total_row_idx), (-1, total_row_idx), 5),
        ("BOTTOMPADDING", (0, total_row_idx), (-1, total_row_idx), 5),
    ]
    for r_i in range(1, total_row_idx):
        if r_i % 2 == 0:
            main_style.append(("BACKGROUND", (0, r_i), (-1, r_i), SLATE_LIGHT))
    main_tbl.setStyle(TableStyle(main_style))
    story.append(main_tbl)

    # 4. Historique des augmentations de loyer (pleine largeur 273 mm)
    if inclure_historique:
        story.append(Spacer(1, 6 * mm))
        story.append(Paragraph("Détail de l'historique des augmentations de loyer", st_sec))
        story.append(HRFlowable(width="100%", thickness=1.2, color=BLUE_ACCENT, spaceBefore=0, spaceAfter=4))

        sub_col_w = [26 * mm, 34 * mm, 22 * mm, 36 * mm, 32 * mm, 123 * mm]  # = 273 mm
        sub_headers = ["Date d'effet", "Ancien Loyer HT", "Taux", "Nouveau Loyer HT", "Écart", "Motif"]

        has_any_aug = False
        for c in contrats:
            augs = sorted(
                list(getattr(c, "augmentations", None) or []),
                key=lambda a: str(getattr(a, "date_effet", "") or "")
            )
            if not augs:
                continue
            has_any_aug = True
            sens_tag = "PRODUIT" if getattr(c, "is_produit", False) else "CHARGE"
            local_txt = _pdf_txt(getattr(c, "designation_local", ""))
            bail_txt = _pdf_txt(getattr(c, "bailleur_nom", ""))
            sub_title = Paragraph(
                f"Historique des augmentations — [{sens_tag}] {local_txt} ({bail_txt}) — {len(augs)} palier(s)",
                st_sub,
            )

            a_data: list[list[Any]] = [[Paragraph(h, st_th) for h in sub_headers]]
            for a in augs:
                anc = float(getattr(a, "ancien_loyer", 0.0) or 0.0)
                nouv = float(getattr(a, "nouveau_loyer", 0.0) or 0.0)
                ecart = round(nouv - anc, 3)
                tx = float(getattr(a, "taux_pourcentage", 0.0) or 0.0)
                a_data.append([
                    Paragraph(_h.escape(_fmt_date_fr(getattr(a, "date_effet", None), "—")), st_cell_c),
                    Paragraph(f"{_fmt_mt(anc)} DT", st_cell_r),
                    Paragraph(f"+{tx:.2f} %", st_cell_c),
                    Paragraph(f"{_fmt_mt(nouv)} DT", st_cell_rb),
                    Paragraph(f"<font color='#0F766E'><b>+{_fmt_mt(ecart)} DT</b></font>", st_cell_r),
                    Paragraph(_pdf_txt(getattr(a, "motif", "") or "—"), st_cell),
                ])

            sub_tbl = Table(a_data, colWidths=sub_col_w, repeatRows=1)
            sub_style = [
                ("BACKGROUND", (0, 0), (-1, 0), SUB_HDR),
                ("GRID", (0, 0), (-1, -1), 0.45, BORDER),
                ("BOX", (0, 0), (-1, -1), 0.65, SUB_HDR),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, 0), 4.5),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 4.5),
                ("TOPPADDING", (0, 1), (-1, -1), 3.8),
                ("BOTTOMPADDING", (0, 1), (-1, -1), 3.8),
            ]
            for r_i in range(1, len(a_data)):
                if r_i % 2 == 0:
                    sub_style.append(("BACKGROUND", (0, r_i), (-1, r_i), SLATE_LIGHT))
            sub_tbl.setStyle(TableStyle(sub_style))
            aug_block: list[Any] = [sub_title, sub_tbl, Spacer(1, 3.5 * mm)]
            story.append(KeepTogether(aug_block))

        if not has_any_aug:
            story.append(Paragraph(
                "<i><font color='#64748B'>Aucune augmentation enregistrée sur les contrats sélectionnés.</font></i>",
                st_meta,
            ))

    doc.build(story, canvasmaker=_ContratsCanvas)
    return filepath


def _preview_print_html(parent, html_content: str, title: str = "Aperçu avant impression"):
    from PySide6.QtGui import QTextDocument
    from PySide6.QtPrintSupport import QPrinter, QPrintPreviewDialog
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    _configure_a4_landscape_printer(printer)
    preview = QPrintPreviewDialog(printer, parent)
    preview.setWindowTitle(title)
    preview.resize(1050, 720)

    def _paint(p):
        doc = QTextDocument()
        doc.setDocumentMargin(0)
        doc.setPageSize(p.pageRect(QPrinter.Unit.Point).size())
        doc.setHtml(html_content)
        doc.print_(p)

    preview.paintRequested.connect(_paint)
    preview.exec()
