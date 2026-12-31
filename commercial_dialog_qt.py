#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
commercial_dialog_qt.py — Interface complète du Pack Gestion Commerciale, Stock & Production (6 onglets).
  1. 📊 Tableau de bord & Besoins (MRP : aiguillage automatique Achat vs Production)
  2. 🛒 Ventes (Devis · BC · BL · Multi-BL → Facture · Avoirs · Règlements · PDF)
  3. 📥 Achats (Devis · BC · BR · Multi-BR → Facture · Avoirs · Règlements + RS/TEJ · PDF)
  4. 📦 Articles, Stocks multi-dépôts (CUMP) & Inventaire
  5. 🏭 Production, Nomenclatures (BOM) & Ordres de Fabrication (OF)
  6. 💳 Règlements & Échéances
"""

import csv
import os
from datetime import date
from typing import Any, Callable, Optional

from PySide6.QtCore import QDate, Qt, QUrl, Slot
from PySide6.QtGui import QColor, QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy.orm import joinedload

from commercial_engine import (
    creer_document_commercial,
    creer_suspension_tiers,
    demander_autorisation_modif_bc,
    demander_derogation_lancement_production,
    enregistrer_reglement_commercial,
    facturer_multi_bons,
    generer_approvisionnements_depuis_besoins,
    get_suspension_valide_tiers,
    lancer_of_depuis_bon_commande,
    lister_documents_lies,
    lister_historique_document,
    lister_reglements_document,
    lister_suspensions_tiers,
    modifier_document_brouillon,
    parser_pieces_jointes_ligne,
    statuer_demande_modif_bc,
    statuer_derogation_lancement_production,
    supprimer_document_brouillon,
    transformer_document,
    valider_document_commercial,
    verifier_encours_et_recouvrement_client,
)
from commercial_pdf_qt import (
    exporter_commercial_excel,
    generer_bon_transfert_pdf,
    generer_bordereau_remise_banque_pdf,
    generer_demande_modif_bc_pdf,
    generer_derogation_production_pdf,
    generer_document_commercial_pdf,
    generer_etat_stock_pdf,
    generer_fiche_stock_article_pdf,
    generer_ordre_fabrication_pdf,
    generer_releve_commissions_pdf,
)
from commissions_engine import (
    BASE_CA_HT,
    BASE_CA_TTC,
    BASE_MARGE_HT,
    DECL_FACTURE_ENCAISSEE,
    DECL_FACTURE_VALIDEE,
    TYPE_COMM_FIXE_LIGNE,
    TYPE_COMM_FIXE_UNITE,
    TYPE_COMM_POURCENTAGE,
    calculer_commissions_periode,
    creer_commercial,
    creer_regle_commission,
)
from msgbox_qt import styled_critical, styled_info, styled_question, styled_warning
from remise_banque_engine import (
    TYPE_ENCAISSEMENT_CHEQUES,
    TYPE_ENCAISSEMENT_TRAITES,
    TYPE_ESCOMPTE_TRAITES,
    creer_remise_banque,
    declarer_effet_impaye,
    deposer_remise_banque,
    encaisser_remise_banque,
    lister_effets_eligibles_remise,
)
from stock_production_engine import (
    TYPE_ARTICLE_ACHAT,
    TYPE_ARTICLE_PRODUCTION,
    TYPE_ARTICLE_SERVICE,
    ajouter_ligne_nomenclature,
    analyser_besoins_approvisionnement,
    annuler_bon_transfert,
    calculer_cout_theorique_bom,
    calculer_stock_par_magasin_article,
    cloturer_ordre_fabrication,
    creer_bon_transfert,
    creer_famille_article,
    creer_ordre_fabrication,
    enregistrer_inventaire_depot,
    enregistrer_mouvement_stock,
    ensure_default_depot,
    expedier_bon_transfert,
    exploser_nomenclature,
    get_historique_mouvements_article,
    get_stock_article_global,
    receptionner_bon_transfert,
    transferer_bon_direct,
    transferer_stock_depots,
)
from tarifs_promotions_engine import (
    TYPE_PROMO_PRIX_FIXE,
    TYPE_PROMO_REMISE_MONTANT,
    TYPE_PROMO_REMISE_PCT,
    ajouter_ligne_liste_prix,
    creer_liste_prix,
    creer_promotion,
    resoudre_tarif_article,
)
from theme_qt import COLORS, apply_table_theme, auto_fit_dialog, btn_style, make_kpi_card
from ui_components_qt import MoneySpinBox


def _fmt_dt(val: Any) -> str:
    try:
        v = float(val or 0.0)
    except (ValueError, TypeError):
        v = 0.0
    return f"{v:,.3f}".replace(",", " ")


class _FamillesManagerDialog(QDialog):
    """Gestion des Familles et Sous-Familles d'articles avec héritage automatique TVA / FODEC."""

    def __init__(self, parent, db_manager: Any, societe_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.setWindowTitle("🏷️ Familles & Sous-Familles d'Articles (Config TVA par défaut)")
        self.setModal(True)
        self.resize(820, 520)
        self._build_ui()
        self._reload()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        top = QHBoxLayout()
        b_fam = QPushButton("➕ Nouvelle Famille")
        b_fam.setStyleSheet(btn_style(COLORS["success"]))
        b_fam.clicked.connect(lambda: self._add_famille(is_sub=False))
        b_sub = QPushButton("➕ Nouvelle Sous-Famille (hérite TVA)")
        b_sub.setStyleSheet(btn_style(COLORS["primary"]))
        b_sub.clicked.connect(lambda: self._add_famille(is_sub=True))
        top.addWidget(b_fam)
        top.addWidget(b_sub)
        top.addStretch()
        vl.addLayout(top)

        self._tbl = QTableWidget(0, 6)
        self._tbl.setHorizontalHeaderLabels(["Niveau", "Code", "Nom", "Famille parente", "TVA défaut", "FODEC"])
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        b_c = QPushButton("Fermer")
        b_c.setStyleSheet(btn_style("#64748B"))
        b_c.clicked.connect(self.accept)
        foot.addWidget(b_c)
        vl.addLayout(foot)

    def _reload(self):
        self._tbl.setRowCount(0)
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import FamilleArticle
            rows: list[Any] = (
                session.query(FamilleArticle)
                .filter_by(societe_id=self.societe_id, actif=True)
                .order_by(FamilleArticle.parent_id.asc(), FamilleArticle.nom.asc())
                .all()
            )
            by_id = {int(f.id): str(f.nom) for f in rows}
            for f in rows:
                r = self._tbl.rowCount()
                self._tbl.insertRow(r)
                niv = "↳ Sous-Famille" if f.parent_id is not None else "📁 Famille"
                par = by_id.get(int(f.parent_id), "—") if f.parent_id is not None else "—"
                for ci, val in enumerate((
                    niv, str(f.code), str(f.nom), par, f"{float(f.taux_tva_defaut or 0.0):g} %",
                    "Oui (1 %)" if f.soumis_fodec_defaut else "Non",
                )):
                    self._tbl.setItem(r, ci, QTableWidgetItem(val))
        finally:
            session.close()

    def _add_famille(self, is_sub: bool):
        parent_id: Optional[int] = None
        default_tva = 19.0
        default_fod = False
        if is_sub:
            session = self.db_manager.get_session()
            roots: list[tuple[int, str, float, bool]] = []
            if session:
                try:
                    from models import FamilleArticle
                    roots = [
                        (int(f.id), f"{f.code} — {f.nom} (TVA {float(f.taux_tva_defaut):g}%)", float(f.taux_tva_defaut), bool(f.soumis_fodec_defaut))
                        for f in session.query(FamilleArticle).filter_by(societe_id=self.societe_id, parent_id=None, actif=True).order_by(FamilleArticle.nom).all()
                    ]
                finally:
                    session.close()
            if not roots:
                styled_warning(self, "Famille requise", "Créez d'abord au moins une Famille racine.")
                return
            lbls = [x[1] for x in roots]
            sel, ok0 = QInputDialog.getItem(self, "Famille parente", "Rattacher la sous-famille à :", lbls, 0, False)
            if not ok0:
                return
            idx0 = lbls.index(sel)
            parent_id, _l, default_tva, default_fod = roots[idx0]

        code, ok1 = QInputDialog.getText(self, "Code", "Code unique (ex. ALIM, BOISSONS) :")
        if not ok1 or not code.strip():
            return
        nom, ok2 = QInputDialog.getText(self, "Nom", "Nom de la famille :", text=code.strip().title())
        if not ok2 or not nom.strip():
            return
        tva_opts = ["19", "13", "7", "0"]
        cur_idx = tva_opts.index(str(int(default_tva))) if str(int(default_tva)) in tva_opts else 0
        tva_s, ok3 = QInputDialog.getItem(self, "TVA par défaut", "Taux TVA % (hérité automatiquement) :", tva_opts, cur_idx, False)
        if not ok3:
            return
        fod_ok = styled_question(self, "FODEC (1 %)", f"Soumettre cette famille au FODEC 1 % par défaut ? (Défaut : {'Oui' if default_fod else 'Non'})")
        valo_opts = ["CMUP", "FIFO", "LIFO"]
        valo_s, ok4 = QInputDialog.getItem(self, "Méthode de valorisation par défaut", "Méthode (héritée par les sous-familles et articles) :", valo_opts, 0, False)
        if not ok4:
            return

        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            creer_famille_article(
                session, self.societe_id, code, nom, parent_id=parent_id,
                taux_tva_defaut=float(tva_s), soumis_fodec_defaut=fod_ok,
                methode_valorisation_defaut=valo_s,
            )
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Erreur", err)
        else:
            self._reload()


class _ArticleEditDialog(QDialog):
    """Fiche Article enrichie (Famille/Sous-Famille avec héritage TVA, Image, Description détaillée, Marge temps réel)."""

    def __init__(
        self,
        parent,
        fournisseurs: list[tuple[int, str]],
        familles: list[dict[str, Any]],
        initial: Optional[dict[str, Any]] = None,
        on_open_historique: Optional[Callable[[], None]] = None,
    ):
        super().__init__(parent)
        self.fournisseurs = fournisseurs
        self.familles = familles
        self._on_open_historique = on_open_historique
        self._image_path: str = str(initial.get("image_path") or "") if initial else ""
        self.payload: Optional[dict[str, Any]] = None
        self.setWindowTitle("✏️ Fiche Article Enrichie" if initial else "➕ Nouvel Article (Fiche complète)")
        self.setModal(True)
        self.resize(940, 620)
        self._build_ui(initial)
        auto_fit_dialog(self)

    def _build_ui(self, init: Optional[dict[str, Any]]):
        vl = QVBoxLayout(self)
        cols = QHBoxLayout()
        cols.setSpacing(16)

        # ── Colonne gauche : Identification, Famille/Sous-Famille, Workflow & Logistique ──
        fl = QFormLayout()
        self._ed_ref = QLineEdit(str(init.get("reference", "")) if init else "")
        self._ed_cb = QLineEdit(str(init.get("code_barres", "") or "") if init else "")
        self._ed_des = QLineEdit(str(init.get("designation", "")) if init else "")
        self._ed_marque = QLineEdit(str(init.get("marque", "") or "") if init else "")
        self._ed_uni = QLineEdit(str(init.get("unite", "PCE")) if init else "PCE")
        self._ed_emp = QLineEdit(str(init.get("emplacement_depot", "") or "") if init else "")
        self._ed_emp.setPlaceholderText("ex. Allée A · Rayon 3")

        self._cb_fam = QComboBox()
        self._cb_fam.addItem("— Aucune famille —", userData=None)
        for f in self.familles:
            if f.get("parent_id") is None:
                self._cb_fam.addItem(f"{f['nom']} (TVA {f['taux_tva_defaut']:g}%)", userData=f)

        self._cb_sfam = QComboBox()
        self._cb_sfam.addItem("— Aucune sous-famille —", userData=None)

        self._cb_valo = QComboBox()
        self._cb_valo.addItem("CMUP / CUMP (Coût Moyen Pondéré — NCT 04)", userData="CMUP")
        self._cb_valo.addItem("FIFO / PEPS (Premier Entré, Premier Sorti — NCT 04)", userData="FIFO")
        self._cb_valo.addItem("LIFO / DEPS (Dernier Entré, Premier Sorti — Interne)", userData="LIFO")

        self._cb_type = QComboBox()
        self._cb_type.addItem("🛒 ACHAT (Négoce / Matière Première)", userData=TYPE_ARTICLE_ACHAT)
        self._cb_type.addItem("🏭 PRODUCTION (Produit Fabriqué via BOM/OF)", userData=TYPE_ARTICLE_PRODUCTION)
        self._cb_type.addItem("🛠️ SERVICE (Sans gestion de stock)", userData=TYPE_ARTICLE_SERVICE)

        self._sp_poids = QDoubleSpinBox()
        self._sp_poids.setRange(0.0, 99_999.0)
        self._sp_poids.setDecimals(3)
        self._sp_colis = QDoubleSpinBox()
        self._sp_colis.setRange(1.0, 99_999.0)
        self._sp_colis.setDecimals(2)
        self._sp_gar = QSpinBox()
        self._sp_gar.setRange(0, 120)

        self._cb_frn = QComboBox()
        self._cb_frn.addItem("— Aucun fournisseur par défaut —", userData=None)
        for tid, nom in self.fournisseurs:
            self._cb_frn.addItem(nom, userData=tid)

        fl.addRow("Référence * :", self._ed_ref)
        fl.addRow("Code-barres :", self._ed_cb)
        fl.addRow("Désignation * :", self._ed_des)
        fl.addRow("📁 Famille :", self._cb_fam)
        fl.addRow("↳ Sous-Famille :", self._cb_sfam)
        fl.addRow("Workflow / Type :", self._cb_type)
        fl.addRow("Valorisation Stock :", self._cb_valo)
        fl.addRow("Marque :", self._ed_marque)
        fl.addRow("Unité :", self._ed_uni)
        fl.addRow("Emplacement :", self._ed_emp)
        fl.addRow("Poids (kg) :", self._sp_poids)
        fl.addRow("Colisage (qté/colis) :", self._sp_colis)
        fl.addRow("Garantie (mois) :", self._sp_gar)
        fl.addRow("Fournisseur défaut :", self._cb_frn)
        cols.addLayout(fl, 1)

        # ── Colonne droite : Image produit, Description détaillée, Tarifs & Marge temps réel ──
        rv = QVBoxLayout()
        img_row = QHBoxLayout()
        self._lbl_img = QLabel("Aucune image")
        self._lbl_img.setFixedSize(170, 125)
        self._lbl_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_img.setStyleSheet("border: 1.5px dashed #94A3B8; border-radius: 8px; background: #F8FAFC; color: #64748B;")
        img_btns = QVBoxLayout()
        b_pick = QPushButton("🖼️ Choisir image…")
        b_pick.setStyleSheet(btn_style(COLORS["info"]))
        b_pick.clicked.connect(self._pick_image)
        b_clr = QPushButton("🗑️ Retirer image")
        b_clr.setStyleSheet(btn_style("#64748B"))
        b_clr.clicked.connect(self._clear_image)
        img_btns.addWidget(b_pick)
        img_btns.addWidget(b_clr)
        img_btns.addStretch()
        img_row.addWidget(self._lbl_img)
        img_row.addLayout(img_btns)
        rv.addLayout(img_row)

        rv.addWidget(QLabel("<b>Description détaillée :</b>"))
        self._ed_desc = QTextEdit()
        self._ed_desc.setMaximumHeight(95)
        self._ed_desc.setPlaceholderText("Caractéristiques techniques, composition, conditions de stockage…")
        rv.addWidget(self._ed_desc)

        fr = QFormLayout()
        self._sp_pa = MoneySpinBox(min_val=0.0, max_val=99_999_999.0, decimals=3)
        self._sp_pv = MoneySpinBox(min_val=0.0, max_val=99_999_999.0, decimals=3)
        self._sp_pvg = MoneySpinBox(min_val=0.0, max_val=99_999_999.0, decimals=3)
        self._cb_tva = QComboBox()
        for tx in (19.0, 13.0, 7.0, 0.0):
            self._cb_tva.addItem(f"{tx:g} %", userData=tx)
        self._chk_fodec = QCheckBox("Soumis au FODEC (1 %)")
        self._lbl_marge = QLabel("PV TTC : 0,000 DT  ·  Marge : 0,0 %")
        self._lbl_marge.setStyleSheet("font-weight: 700; color: #059669;")
        self._sp_smin = QDoubleSpinBox()
        self._sp_smin.setRange(0.0, 999_999.0)
        self._sp_smin.setDecimals(2)
        self._sp_smax = QDoubleSpinBox()
        self._sp_smax.setRange(0.0, 999_999.0)
        self._sp_smax.setDecimals(2)

        fr.addRow("Prix Achat HT :", self._sp_pa)
        fr.addRow("Prix Vente HT :", self._sp_pv)
        fr.addRow("Prix Vente Gros HT :", self._sp_pvg)
        fr.addRow("TVA (héritée famille) :", self._cb_tva)
        fr.addRow("", self._chk_fodec)
        fr.addRow("Synthèse :", self._lbl_marge)
        fr.addRow("Stock Min / Max :", self._wrap_minmax())
        rv.addLayout(fr)
        cols.addLayout(rv, 1)
        vl.addLayout(cols, 1)

        # Connexions héritage Famille -> Sous-Famille -> TVA/FODEC + Marge temps réel
        self._cb_fam.currentIndexChanged.connect(self._on_famille_changed)
        self._cb_sfam.currentIndexChanged.connect(self._on_sous_famille_changed)
        self._sp_pa.valueChanged.connect(self._refresh_marge)
        self._sp_pv.valueChanged.connect(self._refresh_marge)
        self._cb_tva.currentIndexChanged.connect(self._refresh_marge)
        self._chk_fodec.toggled.connect(self._refresh_marge)

        if init:
            idx = self._cb_type.findData(str(init.get("type_article", TYPE_ARTICLE_ACHAT)))
            if idx >= 0:
                self._cb_type.setCurrentIndex(idx)
            idx_v = self._cb_valo.findData(str(init.get("methode_valorisation", "CMUP")))
            if idx_v >= 0:
                self._cb_valo.setCurrentIndex(idx_v)
            self._sp_poids.setValue(float(init.get("poids_kg", 0.0) or 0.0))
            self._sp_colis.setValue(max(1.0, float(init.get("conditionnement_colis", 1.0) or 1.0)))
            self._sp_gar.setValue(int(init.get("garantie_mois", 0) or 0))
            self._ed_desc.setPlainText(str(init.get("description_detaillee") or ""))
            self._sp_pa.setValue(float(init.get("prix_achat_ht", 0.0) or 0.0))
            self._sp_pv.setValue(float(init.get("prix_vente_ht", 0.0) or 0.0))
            self._sp_pvg.setValue(float(init.get("prix_vente_gros_ht", 0.0) or 0.0))
            self._sp_smin.setValue(float(init.get("stock_min", 0.0) or 0.0))
            self._sp_smax.setValue(float(init.get("stock_max", 0.0) or 0.0))
            if init.get("fournisseur_defaut_tiers_id") is not None:
                idx_f = self._cb_frn.findData(int(init["fournisseur_defaut_tiers_id"]))
                if idx_f >= 0:
                    self._cb_frn.setCurrentIndex(idx_f)
            # Sélectionner famille / sous-famille sans écraser la TVA déjà enregistrée
            self._cb_fam.blockSignals(True)
            self._cb_sfam.blockSignals(True)
            fid_init = init.get("famille_id")
            if fid_init is not None:
                for i in range(1, self._cb_fam.count()):
                    fd = self._cb_fam.itemData(i)
                    if isinstance(fd, dict) and int(fd["id"]) == int(fid_init):
                        self._cb_fam.setCurrentIndex(i)
                        break
            self._populate_sous_familles(fid_init)
            sfid_init = init.get("sous_famille_id")
            if sfid_init is not None:
                for i in range(1, self._cb_sfam.count()):
                    sfd = self._cb_sfam.itemData(i)
                    if isinstance(sfd, dict) and int(sfd["id"]) == int(sfid_init):
                        self._cb_sfam.setCurrentIndex(i)
                        break
            self._cb_fam.blockSignals(False)
            self._cb_sfam.blockSignals(False)
            idx_t = self._cb_tva.findData(float(init.get("taux_tva", 19.0)))
            if idx_t >= 0:
                self._cb_tva.setCurrentIndex(idx_t)
            self._chk_fodec.setChecked(bool(init.get("soumis_fodec", False)))

        self._refresh_image_preview()
        self._refresh_marge()

        foot = QHBoxLayout()
        if self._on_open_historique is not None:
            b_hist = QPushButton("📜 Historique des mouvements de stock…")
            b_hist.setStyleSheet(btn_style("#2563EB"))
            b_hist.clicked.connect(self._on_open_historique)
            foot.addWidget(b_hist)
        foot.addStretch()
        b_c = QPushButton("Annuler")
        b_c.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        b_c.clicked.connect(self.reject)
        b_ok = QPushButton("💾 Enregistrer la fiche article")
        b_ok.setStyleSheet(btn_style(COLORS["success"]))
        b_ok.clicked.connect(self._on_ok)
        foot.addWidget(b_c)
        foot.addWidget(b_ok)
        vl.addLayout(foot)

    def _wrap_minmax(self) -> QWidget:
        w = QWidget()
        hl = QHBoxLayout(w)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(self._sp_smin)
        hl.addWidget(QLabel("/"))
        hl.addWidget(self._sp_smax)
        return w

    def _populate_sous_familles(self, parent_fam_id: Optional[int]):
        self._cb_sfam.clear()
        self._cb_sfam.addItem("— Aucune sous-famille —", userData=None)
        if parent_fam_id is None:
            return
        for f in self.familles:
            if f.get("parent_id") is not None and int(f["parent_id"]) == parent_fam_id:
                self._cb_sfam.addItem(f"{f['nom']} (TVA {f['taux_tva_defaut']:g}%)", userData=f)

    def _apply_fiscal_defaults(self, fam_dict: Optional[dict[str, Any]]):
        if not isinstance(fam_dict, dict):
            return
        idx_t = self._cb_tva.findData(float(fam_dict.get("taux_tva_defaut", 19.0)))
        if idx_t >= 0:
            self._cb_tva.setCurrentIndex(idx_t)
        self._chk_fodec.setChecked(bool(fam_dict.get("soumis_fodec_defaut", False)))
        idx_v = self._cb_valo.findData(str(fam_dict.get("methode_valorisation_defaut", "CMUP")))
        if idx_v >= 0:
            self._cb_valo.setCurrentIndex(idx_v)
        self._refresh_marge()

    def _on_famille_changed(self):
        fd = self._cb_fam.currentData()
        self._cb_sfam.blockSignals(True)
        self._populate_sous_familles(int(fd["id"]) if isinstance(fd, dict) else None)
        self._cb_sfam.blockSignals(False)
        self._apply_fiscal_defaults(fd)

    def _on_sous_famille_changed(self):
        sfd = self._cb_sfam.currentData()
        if isinstance(sfd, dict):
            self._apply_fiscal_defaults(sfd)
        else:
            self._apply_fiscal_defaults(self._cb_fam.currentData())

    def _pick_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choisir l'image de l'article", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if path:
            self._image_path = path
            self._refresh_image_preview()

    def _clear_image(self):
        self._image_path = ""
        self._refresh_image_preview()

    def _refresh_image_preview(self):
        if self._image_path and os.path.isfile(self._image_path):
            pix = QPixmap(self._image_path)
            if not pix.isNull():
                self._lbl_img.setPixmap(pix.scaled(166, 121, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                return
        self._lbl_img.setPixmap(QPixmap())
        self._lbl_img.setText("Aucune image")

    def _refresh_marge(self):
        pa = self._sp_pa.value()
        pv = self._sp_pv.value()
        tva = float(self._cb_tva.currentData() or 0.0)
        fod = 1.0 if self._chk_fodec.isChecked() else 0.0
        pv_ttc = round(pv * (1.0 + fod / 100.0) * (1.0 + tva / 100.0), 3)
        marge_pct = ((pv - pa) / pv * 100.0) if pv > 0 else 0.0
        col = "#DC2626" if (pv > 0 and pv < pa) else "#059669"
        self._lbl_marge.setStyleSheet(f"font-weight: 700; color: {col};")
        self._lbl_marge.setText(f"PV TTC : {_fmt_dt(pv_ttc)} DT  ·  Marge : {marge_pct:.1f} %")

    def _on_ok(self):
        ref = self._ed_ref.text().strip()
        des = self._ed_des.text().strip()
        if not ref or not des:
            styled_warning(self, "Champs requis", "Référence et désignation sont obligatoires.")
            return
        t_art = str(self._cb_type.currentData() or TYPE_ARTICLE_ACHAT)
        fd = self._cb_fam.currentData()
        sfd = self._cb_sfam.currentData()
        cat_lbl = str(sfd["nom"]) if isinstance(sfd, dict) else (str(fd["nom"]) if isinstance(fd, dict) else "Général")
        self.payload = {
            "reference": ref,
            "code_barres": self._ed_cb.text().strip() or None,
            "designation": des,
            "description_detaillee": self._ed_desc.toPlainText().strip() or None,
            "image_path": self._image_path or None,
            "marque": self._ed_marque.text().strip() or None,
            "emplacement_depot": self._ed_emp.text().strip() or None,
            "poids_kg": round(self._sp_poids.value(), 3),
            "conditionnement_colis": round(self._sp_colis.value(), 2),
            "garantie_mois": self._sp_gar.value(),
            "famille_id": int(fd["id"]) if isinstance(fd, dict) else None,
            "sous_famille_id": int(sfd["id"]) if isinstance(sfd, dict) else None,
            "categorie": cat_lbl,
            "unite": self._ed_uni.text().strip() or "PCE",
            "type_article": t_art,
            "methode_valorisation": str(self._cb_valo.currentData() or "CMUP"),
            "prix_achat_ht": round(self._sp_pa.value(), 3),
            "prix_vente_ht": round(self._sp_pv.value(), 3),
            "prix_vente_gros_ht": round(self._sp_pvg.value(), 3),
            "taux_tva": float(self._cb_tva.currentData() or 19.0),
            "soumis_fodec": self._chk_fodec.isChecked(),
            "stock_min": round(self._sp_smin.value(), 3),
            "stock_max": round(self._sp_smax.value(), 3),
            "fournisseur_defaut_tiers_id": self._cb_frn.currentData(),
            "compte_achat_sce": "601000" if t_art == TYPE_ARTICLE_ACHAT else "607000",
            "compte_vente_sce": "701000" if t_art == TYPE_ARTICLE_PRODUCTION else ("706000" if t_art == TYPE_ARTICLE_SERVICE else "707000"),
            "compte_stock_sce": "355000" if t_art == TYPE_ARTICLE_PRODUCTION else "370000",
        }
        self.accept()


class _ArticleHistoriqueStockDialog(QDialog):
    """Fiche de Stock (Kardex) complète d'un article : mouvements chronologiques, filtres, couches FIFO/LIFO, export PDF/CSV."""

    def __init__(self, parent, db_manager, societe_id: int, article_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.article_id = article_id
        self._last_data: Optional[dict[str, Any]] = None
        self.setWindowTitle("📜 Fiche de Stock (Historique des mouvements)")
        self.setModal(True)
        self.resize(1120, 680)
        self._build_ui()
        self._load_depots()
        self._reload()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)

        self._lbl_header = QLabel("<b>Fiche de Stock</b>")
        self._lbl_header.setStyleSheet("font-size: 14px; color: #0F172A;")
        vl.addWidget(self._lbl_header)

        kpi_row = QHBoxLayout()
        self._k_reel, _, self._v_reel = make_kpi_card("Stock Réel", "0", COLORS["primary"])
        self._k_virt, _, self._v_virt = make_kpi_card("Stock Virtuel", "0", "#2563EB")
        self._k_valo, _, self._v_valo = make_kpi_card("Méthode / CUMP", "CMUP", "#4F46E5")
        self._k_val, _, self._v_val = make_kpi_card("Valeur Réelle", "0,000 DT", COLORS["success"])
        for c in (self._k_reel, self._k_virt, self._k_valo, self._k_val):
            kpi_row.addWidget(c, 1)
        vl.addLayout(kpi_row)

        flt = QHBoxLayout()
        self._cb_depot = QComboBox()
        self._cb_depot.addItem("🌐 Tous les magasins", userData=None)
        self._cb_depot.currentIndexChanged.connect(self._reload)

        self._cb_type = QComboBox()
        self._cb_type.addItem("Tous types", userData=None)
        for code, lbl in (
            ("ENTREE_ACHAT", "Entrée Achat"),
            ("SORTIE_VENTE", "Sortie Vente"),
            ("AVOIR_CLIENT", "Avoir Client"),
            ("AVOIR_FOURNISSEUR", "Avoir Fournisseur"),
            ("ENTREE_PROD_PF", "Entrée Production (PF)"),
            ("SORTIE_PROD_MP", "Sortie Production (MP)"),
            ("TRANSFERT_ENTREE", "Transfert Entrée"),
            ("TRANSFERT_SORTIE", "Transfert Sortie"),
            ("INVENTAIRE", "Inventaire"),
        ):
            self._cb_type.addItem(lbl, userData=code)
        self._cb_type.currentIndexChanged.connect(self._reload)

        self._chk_dates = QCheckBox("Période :")
        self._chk_dates.stateChanged.connect(self._reload)
        self._dt_deb = QDateEdit()
        self._dt_deb.setCalendarPopup(True)
        self._dt_deb.setDate(QDate(date.today().year, 1, 1))
        self._dt_deb.dateChanged.connect(self._reload)
        self._dt_fin = QDateEdit()
        self._dt_fin.setCalendarPopup(True)
        self._dt_fin.setDate(QDate.currentDate())
        self._dt_fin.dateChanged.connect(self._reload)

        self._ed_q = QLineEdit()
        self._ed_q.setPlaceholderText("🔍 Filtrer par réf. doc, lot ou motif…")
        self._ed_q.textChanged.connect(self._apply_text_filter)

        flt.addWidget(QLabel("Magasin :"))
        flt.addWidget(self._cb_depot)
        flt.addWidget(QLabel("Type :"))
        flt.addWidget(self._cb_type)
        flt.addWidget(self._chk_dates)
        flt.addWidget(self._dt_deb)
        flt.addWidget(QLabel("→"))
        flt.addWidget(self._dt_fin)
        flt.addWidget(self._ed_q, 1)
        vl.addLayout(flt)

        self._tbl_mvt = QTableWidget(0, 10)
        self._tbl_mvt.setHorizontalHeaderLabels([
            "Date", "Magasin / Dépôt", "Type", "Référence / Motif / Lot",
            "Entrée", "Sortie", "Coût Unit.", "Valeur (DT)", "Stock Après", "CUMP Après",
        ])
        self._tbl_mvt.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_mvt.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_mvt.verticalHeader().setVisible(False)
        self._tbl_mvt.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_mvt)
        vl.addWidget(self._tbl_mvt, 3)

        self._lbl_totaux = QLabel("")
        self._lbl_totaux.setStyleSheet("font-weight: 700; color: #1E293B; padding: 2px 4px;")
        vl.addWidget(self._lbl_totaux)

        self._lbl_couches = QLabel("<b>Couches de stock ouvertes (Lots FIFO / LIFO) :</b>")
        vl.addWidget(self._lbl_couches)
        self._tbl_couches = QTableWidget(0, 7)
        self._tbl_couches.setHorizontalHeaderLabels([
            "Date Entrée", "Magasin / Dépôt", "N° Lot", "Qté Initiale", "Qté Restante", "Coût Unit. (DT)", "Valeur Restante (DT)",
        ])
        self._tbl_couches.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_couches.verticalHeader().setVisible(False)
        self._tbl_couches.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._tbl_couches.setMaximumHeight(165)
        apply_table_theme(self._tbl_couches)
        vl.addWidget(self._tbl_couches, 1)

        foot = QHBoxLayout()
        b_pdf = QPushButton("📄 Exporter Fiche PDF")
        b_pdf.setStyleSheet(btn_style(COLORS.get("purple", "#7C3AED")))
        b_pdf.clicked.connect(self._export_pdf)
        b_csv = QPushButton("📊 Exporter CSV")
        b_csv.setStyleSheet(btn_style("#0D9488"))
        b_csv.clicked.connect(self._export_csv)
        foot.addWidget(b_pdf)
        foot.addWidget(b_csv)
        foot.addStretch()
        b_close = QPushButton("Fermer")
        b_close.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        b_close.clicked.connect(self.accept)
        foot.addWidget(b_close)
        vl.addLayout(foot)

    def _load_depots(self):
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DepotStock
            self._cb_depot.blockSignals(True)
            self._cb_depot.clear()
            self._cb_depot.addItem("🌐 Tous les magasins", userData=None)
            for d in session.query(DepotStock).filter_by(societe_id=self.societe_id, actif=True).order_by(DepotStock.id).all():
                self._cb_depot.addItem(f"🏪 {d.code} — {d.nom}", userData=int(d.id))
            self._cb_depot.blockSignals(False)
        finally:
            session.close()

    def _current_filters(self) -> tuple[Optional[int], Optional[str], Optional[str], Optional[str]]:
        dep_id = self._cb_depot.currentData()
        t_mvt = self._cb_type.currentData()
        d_deb = self._dt_deb.date().toString("yyyy-MM-dd") if self._chk_dates.isChecked() else None
        d_fin = self._dt_fin.date().toString("yyyy-MM-dd") if self._chk_dates.isChecked() else None
        return dep_id, t_mvt, d_deb, d_fin

    def _reload(self):
        dep_id, t_mvt, d_deb, d_fin = self._current_filters()
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            self._last_data = get_historique_mouvements_article(
                session, self.societe_id, self.article_id,
                depot_id=dep_id, type_mvt=t_mvt, date_debut=d_deb, date_fin=d_fin,
            )
        except Exception as e:
            styled_warning(self, "Historique indisponible", str(e))
            return
        finally:
            session.close()

        art = self._last_data["article"]
        self.setWindowTitle(f"📜 Fiche de Stock — {art['reference']} · {art['designation']}")
        self._lbl_header.setText(
            f"<b>{art['reference']} — {art['designation']}</b>  "
            f"<span style='color:#64748B;'>({art['type_article']} · Unité : {art['unite']} · Valorisation : {art['methode_valorisation']})</span>"
        )
        self._v_reel.setText(f"{art['stock_reel']:g} {art['unite']}")
        self._v_virt.setText(f"{art['stock_virtuel']:g} {art['unite']}")
        self._v_valo.setText(f"{art['methode_valorisation']} · {_fmt_dt(art['cump'])} DT")
        self._v_val.setText(f"{_fmt_dt(art['valeur_stock'])} DT")

        self._apply_text_filter()

        couches = self._last_data["couches_ouvertes"]
        show_c = bool(couches) or art["methode_valorisation"] in ("FIFO", "LIFO")
        self._lbl_couches.setVisible(show_c)
        self._tbl_couches.setVisible(show_c)
        self._tbl_couches.setRowCount(0)
        for c in couches:
            r = self._tbl_couches.rowCount()
            self._tbl_couches.insertRow(r)
            for ci, val in enumerate((
                c["date_entree"], c["depot_nom"], c["numero_lot"] or "—",
                f"{c['quantite_initiale']:g}", f"{c['quantite_restante']:g}",
                _fmt_dt(c["cout_unitaire"]), _fmt_dt(c["valeur_restante"]),
            )):
                it = QTableWidgetItem(val)
                if ci >= 3:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._tbl_couches.setItem(r, ci, it)

    def _apply_text_filter(self):
        if not self._last_data:
            return
        q_txt = self._ed_q.text().strip().lower()
        mvts = self._last_data["mouvements"]
        self._tbl_mvt.setRowCount(0)
        ent_q = sor_q = ent_v = sor_v = 0.0
        nb = 0
        for m in mvts:
            hay = f"{m['date_mvt']} {m['depot_nom']} {m['type_mvt']} {m['reference_motif']} {m['numero_lot']}".lower()
            if q_txt and q_txt not in hay:
                continue
            nb += 1
            ent_q += m["quantite_entree"]
            sor_q += m["quantite_sortie"]
            if m["sens"] == "ENTREE":
                ent_v += m["valeur_totale"]
            else:
                sor_v += m["valeur_totale"]

            r = self._tbl_mvt.rowCount()
            self._tbl_mvt.insertRow(r)
            vals = (
                m["date_mvt"],
                m["depot_nom"],
                m["type_mvt"],
                m["reference_motif"] or "—",
                f"+{m['quantite_entree']:g}" if m["quantite_entree"] > 0 else "",
                f"-{m['quantite_sortie']:g}" if m["quantite_sortie"] > 0 else "",
                _fmt_dt(m["cout_unitaire"]),
                _fmt_dt(m["valeur_totale"]),
                f"{m['stock_apres']:g}",
                _fmt_dt(m["cump_apres"]),
            )
            for ci, val in enumerate(vals):
                it = QTableWidgetItem(val)
                if ci >= 4:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if ci == 4 and val:
                    it.setForeground(QColor("#059669"))
                elif ci == 5 and val:
                    it.setForeground(QColor("#DC2626"))
                self._tbl_mvt.setItem(r, ci, it)

        self._lbl_totaux.setText(
            f"Mouvements affichés : {nb}  |  Total Entrées : +{ent_q:g} ({_fmt_dt(ent_v)} DT)  |  "
            f"Total Sorties : -{sor_q:g} ({_fmt_dt(sor_v)} DT)"
        )

    def _export_pdf(self):
        if not self._last_data:
            return
        ref = self._last_data["article"]["reference"].replace("/", "_")
        path, _ = QFileDialog.getSaveFileName(self, "Exporter Fiche de Stock PDF", f"Fiche_Stock_{ref}.pdf", "PDF (*.pdf)")
        if not path:
            return
        dep_id, t_mvt, d_deb, d_fin = self._current_filters()
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            generer_fiche_stock_article_pdf(
                session, self.societe_id, self.article_id, path,
                depot_id=dep_id, type_mvt=t_mvt, date_debut=d_deb, date_fin=d_fin,
            )
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        except Exception as e:
            styled_critical(self, "Erreur PDF", str(e))
        finally:
            session.close()

    def _export_csv(self):
        if not self._last_data:
            return
        ref = self._last_data["article"]["reference"].replace("/", "_")
        path, _ = QFileDialog.getSaveFileName(self, "Exporter Historique CSV", f"Historique_Stock_{ref}.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow(["Date", "Magasin", "Type", "Référence / Motif", "Entrée", "Sortie", "Coût Unit.", "Valeur", "Stock Après", "CUMP Après"])
                for m in self._last_data["mouvements"]:
                    w.writerow([
                        m["date_mvt"], m["depot_nom"], m["type_mvt"], m["reference_motif"],
                        m["quantite_entree"], m["quantite_sortie"], m["cout_unitaire"],
                        m["valeur_totale"], m["stock_apres"], m["cump_apres"],
                    ])
            styled_info(self, "Export CSV ✅", f"Historique exporté vers :\n{path}")
        except Exception as e:
            styled_critical(self, "Erreur CSV", str(e))


class _LignePiecesJointesDialog(QDialog):
    """Gestion / Consultation des pièces jointes d'une ligne d'article d'un document commercial."""

    def __init__(
        self,
        parent,
        titre_ligne: str,
        pieces: list[dict[str, str]],
        read_only: bool = False,
    ):
        super().__init__(parent)
        self._pieces: list[dict[str, str]] = [dict(p) for p in (pieces or [])]
        self._read_only = read_only
        self.setWindowTitle(f"📎 Pièces jointes — {titre_ligne}")
        self.setModal(True)
        self.resize(640, 380)
        self._build_ui(titre_ligne)
        self._reload_table()
        auto_fit_dialog(self)

    @property
    def pieces(self) -> list[dict[str, str]]:
        return list(self._pieces)

    def _build_ui(self, titre_ligne: str):
        vl = QVBoxLayout(self)
        vl.addWidget(QLabel(f"<b>Ligne article :</b> {titre_ligne}"))

        if not self._read_only:
            bar = QHBoxLayout()
            b_add = QPushButton("➕ Ajouter fichier(s)…")
            b_add.setStyleSheet(btn_style(COLORS["success"]))
            b_add.clicked.connect(self._add_files)
            b_scan = QPushButton("🖨️ Scanner un document")
            b_scan.setStyleSheet(btn_style("#0D9488"))
            b_scan.setToolTip("Numériser une ou plusieurs pages depuis un scanner Windows (WIA) en PDF")
            b_scan.clicked.connect(self._scan_document)
            b_open = QPushButton("👁️ Ouvrir")
            b_open.setStyleSheet(btn_style(COLORS["info"]))
            b_open.clicked.connect(self._open_selected)
            b_del = QPushButton("🗑️ Retirer")
            b_del.setStyleSheet(btn_style(COLORS["danger"]))
            b_del.clicked.connect(self._remove_selected)
            bar.addWidget(b_add)
            bar.addWidget(b_scan)
            bar.addWidget(b_open)
            bar.addWidget(b_del)
            bar.addStretch()
            vl.addLayout(bar)
        else:
            bar = QHBoxLayout()
            b_open = QPushButton("👁️ Ouvrir la pièce jointe")
            b_open.setStyleSheet(btn_style(COLORS["info"]))
            b_open.clicked.connect(self._open_selected)
            bar.addWidget(b_open)
            bar.addStretch()
            vl.addLayout(bar)

        self._tbl = QTableWidget(0, 2)
        self._tbl.setHorizontalHeaderLabels(["Nom du fichier", "Chemin"])
        self._tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._tbl.cellDoubleClicked.connect(lambda _r, _c: self._open_selected())
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        if not self._read_only:
            b_c = QPushButton("Annuler")
            b_c.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
            b_c.clicked.connect(self.reject)
            b_ok = QPushButton("✅ Valider")
            b_ok.setStyleSheet(btn_style(COLORS["primary"]))
            b_ok.clicked.connect(self.accept)
            foot.addWidget(b_c)
            foot.addWidget(b_ok)
        else:
            b_cl = QPushButton("Fermer")
            b_cl.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
            b_cl.clicked.connect(self.accept)
            foot.addWidget(b_cl)
        vl.addLayout(foot)

    def _reload_table(self):
        self._tbl.setRowCount(0)
        for p in self._pieces:
            r = self._tbl.rowCount()
            self._tbl.insertRow(r)
            self._tbl.setItem(r, 0, QTableWidgetItem(p.get("nom", "")))
            self._tbl.setItem(r, 1, QTableWidgetItem(p.get("chemin", "")))

    def _add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Sélectionner une ou plusieurs pièces jointes",
            "",
            "Tous fichiers (*.*);;PDF (*.pdf);;Images (*.png *.jpg *.jpeg *.webp);;Documents (*.docx *.xlsx *.doc *.xls)",
        )
        if not paths:
            return
        existing = {p["chemin"] for p in self._pieces}
        for path in paths:
            if path and path not in existing:
                self._pieces.append({"nom": os.path.basename(path), "chemin": path})
                existing.add(path)
        self._reload_table()

    def _scan_document(self):
        from document_scanner_qt import scanner_document_qt
        scanned_path = scanner_document_qt(self, prefix="PJ_DOC", as_pdf=True, allow_multipage=True)
        if not scanned_path:
            return
        existing = {p["chemin"] for p in self._pieces}
        if scanned_path not in existing:
            self._pieces.append({"nom": os.path.basename(scanned_path), "chemin": scanned_path})
            self._reload_table()
            styled_info(self, "Document scanné joint ✅", f"Pièce jointe ajoutée :\n{os.path.basename(scanned_path)}")

    def _open_selected(self):
        r = self._tbl.currentRow()
        if r < 0 or r >= len(self._pieces):
            return
        ch = self._pieces[r].get("chemin", "")
        if not ch or not os.path.isfile(ch):
            styled_warning(self, "Fichier introuvable", f"Le fichier est introuvable à l'emplacement :\n{ch}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(ch))

    def _remove_selected(self):
        r = self._tbl.currentRow()
        if 0 <= r < len(self._pieces):
            self._pieces.pop(r)
            self._reload_table()


class SuspensionsTiersDialogQt(QDialog):
    """Gestion des attestations de suspension TVA / FODEC d'un Tiers (validité, plafond, documents justificatifs)."""

    def __init__(self, parent, db_manager, societe_id: int, tiers_id: int, tiers_nom: str = ""):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.tiers_id = tiers_id
        self.tiers_nom = tiers_nom
        self._rows: list[dict[str, Any]] = []
        self.setWindowTitle(f"🛡️ Suspensions TVA / FODEC — {tiers_nom or f'Tiers #{tiers_id}'}")
        self.setModal(True)
        self.resize(980, 520)
        self._build_ui()
        self._reload()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.addWidget(QLabel(
            f"<b>Attestations d'exonération / suspension de TVA et FODEC — {self.tiers_nom or f'Tiers #{self.tiers_id}'}</b>"
        ))

        bar = QHBoxLayout()
        for lbl, col_k, fn in (
            ("➕ Nouvelle Attestation", COLORS["success"], self._add_suspension),
            ("👁️ Ouvrir Document", COLORS["info"], self._open_doc),
            ("📎 Joindre / Remplacer Doc", "#2563EB", self._attach_doc),
            ("🔄 Activer / Désactiver", COLORS["warning"], self._toggle_active),
            ("🗑️ Supprimer", COLORS["danger"], self._delete_selected),
        ):
            b = QPushButton(lbl)
            b.setStyleSheet(btn_style(col_k))
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch()
        vl.addLayout(bar)

        self._tbl = QTableWidget(0, 9)
        self._tbl.setHorizontalHeaderLabels([
            "N° Autorisation", "Type", "Portée", "Délivrée le", "Début", "Expiration",
            "Statut Validité", "Plafond HT", "Document joint",
        ])
        self._tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        self._tbl.cellDoubleClicked.connect(lambda _r, _c: self._open_doc())
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        b_cl.clicked.connect(self.accept)
        foot.addWidget(b_cl)
        vl.addLayout(foot)

    def _reload(self):
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            self._rows = lister_suspensions_tiers(session, self.societe_id, self.tiers_id)
        finally:
            session.close()
        self._tbl.setRowCount(0)
        for s_row in self._rows:
            r = self._tbl.rowCount()
            self._tbl.insertRow(r)
            portee = "TVA + FODEC" if (s_row["suspend_tva"] and s_row["suspend_fodec"]) else ("TVA" if s_row["suspend_tva"] else "FODEC")
            st = s_row["statut"]
            jr = s_row["jours_restants"]
            st_lbl = {
                "VALIDE": f"✅ VALIDE (J-{jr})",
                "EXPIRE_BIENTOT": f"⚠️ EXPIRE BIENTÔT (J-{jr})",
                "EXPIREE": f"❌ EXPIRÉE ({jr} j)",
                "FUTURE": "🕒 FUTURE",
                "INACTIVE": "⛔ INACTIVE",
            }.get(st, st)
            plaf = f"{_fmt_dt(s_row['plafond_ht'])} DT" if s_row["plafond_ht"] else "Illimité"
            doc_lbl = f"📎 {s_row['document_nom']}" if s_row["document_nom"] else "— Aucun —"
            for ci, val in enumerate((
                s_row["numero_autorisation"], s_row["type_exoneration"], portee,
                s_row["date_delivrance"], s_row["date_debut"], s_row["date_expiration"],
                st_lbl, plaf, doc_lbl,
            )):
                it = QTableWidgetItem(val)
                if ci == 6:
                    if st == "VALIDE":
                        it.setForeground(QColor("#059669"))
                    elif st == "EXPIRE_BIENTOT":
                        it.setForeground(QColor("#D97706"))
                    else:
                        it.setForeground(QColor("#DC2626"))
                self._tbl.setItem(r, ci, it)

    def _selected_row(self) -> Optional[dict[str, Any]]:
        r = self._tbl.currentRow()
        if 0 <= r < len(self._rows):
            return self._rows[r]
        return None

    def _add_suspension(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("➕ Nouvelle Attestation de Suspension TVA / FODEC")
        dlg.setModal(True)
        dlg.resize(520, 420)
        vl = QVBoxLayout(dlg)
        fl = QFormLayout()
        ed_num = QLineEdit()
        ed_num.setPlaceholderText("ex. ATT-TVA-2026/00451")
        cb_type = QComboBox()
        cb_type.addItem("Attestation Générale (Annuelle)", userData="GENERALE")
        cb_type.addItem("Autorisation Ponctuelle (BC Visé)", userData="PONCTUELLE")
        cb_type.addItem("Régime Export / Totalement Exportatrice", userData="EXPORT")

        dt_del = QDateEdit(QDate.currentDate())
        dt_del.setCalendarPopup(True)
        dt_del.setDisplayFormat("dd/MM/yyyy")
        dt_deb = QDateEdit(QDate(date.today().year, 1, 1))
        dt_deb.setCalendarPopup(True)
        dt_deb.setDisplayFormat("dd/MM/yyyy")
        dt_exp = QDateEdit(QDate(date.today().year, 12, 31))
        dt_exp.setCalendarPopup(True)
        dt_exp.setDisplayFormat("dd/MM/yyyy")

        chk_tva = QCheckBox("Suspendre la TVA (0 %)")
        chk_tva.setChecked(True)
        chk_fod = QCheckBox("Suspendre le FODEC (0 %)")
        chk_fod.setChecked(True)
        portee_w = QWidget()
        pl = QHBoxLayout(portee_w)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addWidget(chk_tva)
        pl.addWidget(chk_fod)

        sp_plaf = MoneySpinBox(min_val=0.0, max_val=999_999_999.0, decimals=3)
        sp_plaf.setValue(0.0)
        ed_bur = QLineEdit()
        ed_bur.setPlaceholderText("ex. Bureau de Contrôle des Impôts Tunis 1")
        ed_doc = QLineEdit()
        ed_doc.setPlaceholderText("Aucun document joint")
        ed_doc.setReadOnly(True)
        b_pick = QPushButton("📎 Parcourir…")
        b_pick.setStyleSheet(btn_style(COLORS["info"]))
        b_pick.clicked.connect(lambda: ed_doc.setText(
            QFileDialog.getOpenFileName(dlg, "Joindre attestation scannée", "", "Documents (*.pdf *.png *.jpg *.jpeg *.webp);;Tous (*.*)")[0] or ed_doc.text()
        ))
        b_scan_s = QPushButton("🖨️ Scanner")
        b_scan_s.setStyleSheet(btn_style("#0D9488"))
        b_scan_s.setToolTip("Numériser l'attestation depuis un scanner Windows (WIA) en PDF")

        def _do_scan_susp():
            from document_scanner_qt import scanner_document_qt
            sp = scanner_document_qt(dlg, prefix="ATTESTATION_SUSP", as_pdf=True, allow_multipage=True)
            if sp:
                ed_doc.setText(sp)

        b_scan_s.clicked.connect(_do_scan_susp)
        doc_w = QWidget()
        dl = QHBoxLayout(doc_w)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.addWidget(ed_doc, 1)
        dl.addWidget(b_pick)
        dl.addWidget(b_scan_s)

        fl.addRow("N° Autorisation * :", ed_num)
        fl.addRow("Type :", cb_type)
        fl.addRow("Portée * :", portee_w)
        fl.addRow("Date délivrance :", dt_del)
        fl.addRow("Valable du :", dt_deb)
        fl.addRow("Valable jusqu'au * :", dt_exp)
        fl.addRow("Plafond HT (0 = illimité) :", sp_plaf)
        fl.addRow("Bureau de contrôle :", ed_bur)
        fl.addRow("Document scanné :", doc_w)
        vl.addLayout(fl)

        ft = QHBoxLayout()
        ft.addStretch()
        bc = QPushButton("Annuler")
        bc.setStyleSheet(btn_style("#64748B"))
        bc.clicked.connect(dlg.reject)
        bo = QPushButton("💾 Enregistrer")
        bo.setStyleSheet(btn_style(COLORS["success"]))
        bo.clicked.connect(dlg.accept)
        ft.addWidget(bc)
        ft.addWidget(bo)
        vl.addLayout(ft)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            creer_suspension_tiers(
                session, self.societe_id, self.tiers_id,
                numero_autorisation=ed_num.text().strip(),
                date_delivrance=dt_del.date().toString("yyyy-MM-dd"),
                date_debut=dt_deb.date().toString("yyyy-MM-dd"),
                date_expiration=dt_exp.date().toString("yyyy-MM-dd"),
                type_exoneration=str(cb_type.currentData() or "GENERALE"),
                suspend_tva=chk_tva.isChecked(),
                suspend_fodec=chk_fod.isChecked(),
                plafond_ht=sp_plaf.value() if sp_plaf.value() > 0 else None,
                bureau_controle=ed_bur.text().strip(),
                document_path=ed_doc.text().strip(),
            )
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Erreur attestation", err)
        else:
            self._reload()

    def _open_doc(self):
        row = self._selected_row()
        if not row:
            return
        p = row.get("document_path") or ""
        if not p or not os.path.isfile(p):
            styled_warning(self, "Document introuvable", "Aucun fichier valide n'est joint à cette attestation.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(p))

    def _attach_doc(self):
        row = self._selected_row()
        if not row:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Joindre attestation scannée", "", "Documents (*.pdf *.png *.jpg *.jpeg *.webp);;Tous (*.*)")
        if not path:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import SuspensionTiers
            s_obj: Any = session.query(SuspensionTiers).filter_by(id=row["id"], societe_id=self.societe_id).first()
            if s_obj is not None:
                s_obj.document_path = path
                s_obj.document_nom = os.path.basename(path)
                session.commit()
        finally:
            session.close()
        self._reload()

    def _toggle_active(self):
        row = self._selected_row()
        if not row:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import SuspensionTiers
            s_obj: Any = session.query(SuspensionTiers).filter_by(id=row["id"], societe_id=self.societe_id).first()
            if s_obj is not None:
                s_obj.actif = not bool(s_obj.actif)
                session.commit()
        finally:
            session.close()
        self._reload()

    def _delete_selected(self):
        row = self._selected_row()
        if not row:
            return
        if not styled_question(self, "Supprimer attestation", f"Supprimer l'attestation « {row['numero_autorisation']} » ?"):
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import SuspensionTiers
            s_obj: Any = session.query(SuspensionTiers).filter_by(id=row["id"], societe_id=self.societe_id).first()
            if s_obj is not None:
                session.delete(s_obj)
                session.commit()
        finally:
            session.close()
        self._reload()


class _DocumentEditDialog(QDialog):
    """Saisie / Modification d'un document commercial (Vente ou Achat) avec calcul temps réel HT/TVA/TTC/Marge."""

    def __init__(
        self,
        parent,
        sens: str,
        tiers_list: list[tuple[int, str, str]],
        articles_list: list[dict[str, Any]],
        initial: Optional[dict[str, Any]] = None,
        db_manager: Any = None,
        societe_id: Optional[int] = None,
    ):
        super().__init__(parent)
        self.sens = sens.upper()
        self.tiers_list = tiers_list
        self.articles_list = articles_list
        self.db_manager = db_manager
        self.societe_id = societe_id
        self._active_susp: Optional[dict[str, Any]] = None
        self.payload: Optional[dict[str, Any]] = None
        lbl_s = "Vente" if self.sens == "VENTE" else "Achat"
        self.setWindowTitle(f"✏️ Modifier Document {lbl_s}" if initial and initial.get("lignes") else f"➕ Nouveau Document {lbl_s}")
        self.setModal(True)
        self.resize(1020, 620)
        self._build_ui(initial)
        auto_fit_dialog(self)

    def _build_ui(self, init: Optional[dict[str, Any]]):
        vl = QVBoxLayout(self)

        top = QHBoxLayout()
        self._cb_type = QComboBox()
        types = [("DEVIS", "Devis"), ("BC", "Bon de Commande"), ("BL", "Bon de Livraison"), ("FACTURE", "Facture"), ("AVOIR", "Avoir")] if self.sens == "VENTE" else [
            ("DEVIS", "Devis Fournisseur"), ("BC", "Bon de Commande"), ("BR", "Bon de Réception"), ("FACTURE", "Facture Achat"), ("AVOIR", "Avoir Fournisseur")
        ]
        for code, lbl in types:
            self._cb_type.addItem(lbl, userData=code)
        if init and init.get("lignes"):
            idx = self._cb_type.findData(str(init.get("type_doc", "DEVIS")))
            if idx >= 0:
                self._cb_type.setCurrentIndex(idx)
            self._cb_type.setEnabled(False)
        elif init and init.get("type_doc"):
            idx = self._cb_type.findData(str(init.get("type_doc", "DEVIS")))
            if idx >= 0:
                self._cb_type.setCurrentIndex(idx)

        self._dt_doc = QDateEdit()
        self._dt_doc.setDisplayFormat("dd/MM/yyyy")
        self._dt_doc.setCalendarPopup(True)
        t = date.today()
        self._dt_doc.setDate(QDate(t.year, t.month, t.day))
        if init and init.get("date_doc"):
            ps = str(init["date_doc"])[:10].split("-")
            if len(ps) == 3 and all(p.isdigit() for p in ps):
                self._dt_doc.setDate(QDate(int(ps[0]), int(ps[1]), int(ps[2])))

        self._cb_tiers = QComboBox()
        self._cb_tiers.setEditable(True)
        self._cb_tiers.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        for tid, nom, mf in self.tiers_list:
            self._cb_tiers.addItem(nom, userData=(tid, mf))
        try:
            from PySide6.QtWidgets import QCompleter
            comp = self._cb_tiers.completer()
            if comp is not None:
                comp.setFilterMode(Qt.MatchFlag.MatchContains)
                comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
                comp.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        except Exception:
            pass
        if init and init.get("tiers_nom"):
            self._cb_tiers.setCurrentText(str(init["tiers_nom"]))

        _lbl_t = "Client" if self.sens == "VENTE" else "Fournisseur"
        btn_search_tiers = QPushButton("🔍")
        btn_search_tiers.setToolTip(f"Rechercher un {_lbl_t.lower()} (nom, MF, téléphone…)")
        btn_search_tiers.setFixedWidth(34)
        btn_search_tiers.setStyleSheet(btn_style(COLORS["info"]))
        btn_search_tiers.clicked.connect(self._search_tiers_dialog)

        btn_new_tiers = QPushButton("➕")
        btn_new_tiers.setToolTip(f"Créer un nouveau {_lbl_t.lower()} directement")
        btn_new_tiers.setFixedWidth(34)
        btn_new_tiers.setStyleSheet(btn_style(COLORS["success"]))
        btn_new_tiers.clicked.connect(self._create_tiers_dialog)

        self._cb_reg = QComboBox()
        for rcode, rlbl in (("LOCAL", "Local (TVA)"), ("EXPORT", "Export (0 %)"), ("SUSPENSION", "Suspension TVA (0 %)")):
            self._cb_reg.addItem(rlbl, userData=rcode)
        self._cb_reg.currentIndexChanged.connect(self._recalc)
        if init:
            idx_r = self._cb_reg.findData(str(init.get("regime_tva", "LOCAL")))
            if idx_r >= 0:
                self._cb_reg.setCurrentIndex(idx_r)

        self._sp_timb = MoneySpinBox(min_val=0.0, max_val=100.0, decimals=3)
        self._sp_timb.setValue(float(init.get("timbre", 0.0)) if init else 0.0)
        self._sp_timb.valueChanged.connect(self._recalc)

        # En-tête compact façon Sage 100 en 3 onglets (Général & Tiers · Livraison & Transport · Fiscalité & Suspension)
        hdr_tabs = QTabWidget()
        hdr_tabs.setMaximumHeight(112)

        # Onglet 1 : Général & Tiers
        tab_gen = QWidget()
        gen_l = QVBoxLayout(tab_gen)
        gen_l.setContentsMargins(8, 6, 8, 6)
        gen_l.setSpacing(6)
        top.addWidget(QLabel("Type :"))
        top.addWidget(self._cb_type)
        top.addWidget(QLabel("Date :"))
        top.addWidget(self._dt_doc)
        top.addWidget(QLabel("Client :" if self.sens == "VENTE" else "Fournisseur :"))
        top.addWidget(self._cb_tiers, 1)
        top.addWidget(btn_search_tiers)
        top.addWidget(btn_new_tiers)
        gen_l.addLayout(top)

        gen_row2 = QHBoxLayout()
        self._cb_depot = QComboBox()
        if self.db_manager and self.societe_id:
            s_dp = self.db_manager.get_session()
            if s_dp:
                try:
                    from models import DepotStock
                    for dp in s_dp.query(DepotStock).filter_by(societe_id=self.societe_id, actif=True).order_by(DepotStock.id).all():
                        self._cb_depot.addItem(f"🏪 {dp.code} — {dp.nom}", userData=int(dp.id))
                finally:
                    s_dp.close()
        if init and init.get("depot_id") is not None:
            idx_dp = self._cb_depot.findData(int(init["depot_id"]))
            if idx_dp >= 0:
                self._cb_depot.setCurrentIndex(idx_dp)

        self._cb_comm = QComboBox()
        self._cb_comm.addItem("— Aucun commercial —", userData=None)
        if self.sens == "VENTE" and self.db_manager and self.societe_id:
            s_cm = self.db_manager.get_session()
            if s_cm:
                try:
                    from models import CommercialVendeur
                    for cm in s_cm.query(CommercialVendeur).filter_by(societe_id=self.societe_id, actif=True).order_by(CommercialVendeur.nom).all():
                        self._cb_comm.addItem(f"👔 {cm.nom} ({cm.code})", userData=int(cm.id))
                finally:
                    s_cm.close()
        if init and init.get("commercial_id") is not None:
            idx_cm = self._cb_comm.findData(int(init["commercial_id"]))
            if idx_cm >= 0:
                self._cb_comm.setCurrentIndex(idx_cm)
        self._cb_comm.setVisible(self.sens == "VENTE")

        gen_row2.addWidget(QLabel("Magasin :"))
        gen_row2.addWidget(self._cb_depot)
        if self.sens == "VENTE":
            gen_row2.addWidget(QLabel("Commercial :"))
            gen_row2.addWidget(self._cb_comm)
        gen_row2.addStretch()
        gen_l.addLayout(gen_row2)
        hdr_tabs.addTab(tab_gen, "📋 Général & Tiers")

        # Onglet 2 : Livraison & Transport
        tab_liv = QWidget()
        liv_vl = QVBoxLayout(tab_liv)
        liv_vl.setContentsMargins(8, 6, 8, 6)
        liv_vl.setSpacing(6)
        log_row = QHBoxLayout()

        self._w_liv = QWidget()
        liv_l = QHBoxLayout(self._w_liv)
        liv_l.setContentsMargins(0, 0, 0, 0)
        self._ed_liv_souh = QLineEdit(str(init.get("date_livraison_souhaitee", "") or "") if init else "")
        self._ed_liv_souh.setPlaceholderText("Souhaitée (AAAA-MM-JJ)")
        self._ed_liv_souh.setMaximumWidth(145)
        self._ed_liv_plan = QLineEdit(str(init.get("date_livraison_planifiee", "") or "") if init else "")
        self._ed_liv_plan.setPlaceholderText("Planifiée (AAAA-MM-JJ)")
        self._ed_liv_plan.setMaximumWidth(145)
        self._ed_liv_eff = QLineEdit(str(init.get("date_livraison_effective", "") or "") if init else "")
        self._ed_liv_eff.setPlaceholderText("Effective (AAAA-MM-JJ)")
        self._ed_liv_eff.setMaximumWidth(145)
        liv_l.addWidget(QLabel("Dates livraison :"))
        liv_l.addWidget(self._ed_liv_souh)
        liv_l.addWidget(self._ed_liv_plan)
        liv_l.addWidget(self._ed_liv_eff)

        self._w_trsp = QWidget()
        tr_l = QHBoxLayout(self._w_trsp)
        tr_l.setContentsMargins(0, 0, 0, 0)
        self._ed_chauf = QLineEdit(str(init.get("chauffeur_nom", "") or "") if init else "")
        self._ed_chauf.setPlaceholderText("Chauffeur")
        self._ed_chauf.setMaximumWidth(145)
        self._ed_camion = QLineEdit(str(init.get("camion_immatriculation", "") or "") if init else "")
        self._ed_camion.setPlaceholderText("Camion / Immat.")
        self._ed_camion.setMaximumWidth(135)
        tr_l.addWidget(QLabel("🚚"))
        tr_l.addWidget(self._ed_chauf)
        tr_l.addWidget(self._ed_camion)

        log_row.addWidget(self._w_liv)
        log_row.addWidget(self._w_trsp)
        log_row.addStretch()
        liv_vl.addLayout(log_row)

        adr_row = QHBoxLayout()
        self._ed_adr_liv = QLineEdit(str(init.get("adresse_livraison", "") or "") if init else "")
        self._ed_adr_liv.setPlaceholderText("Adresse de livraison (pré-remplie depuis la fiche client, modifiable librement — ex. chantier / dépôt client)")
        adr_row.addWidget(QLabel("📍 Adresse livraison :"))
        adr_row.addWidget(self._ed_adr_liv, 1)
        liv_vl.addLayout(adr_row)
        hdr_tabs.addTab(tab_liv, "🚚 Livraison & Transport")

        def _sync_log_visibility():
            td = str(self._cb_type.currentData() or "DEVIS").upper()
            self._w_liv.setVisible(td in ("BC", "BL", "BR"))
            self._w_trsp.setVisible(td in ("BL", "BR"))

        self._cb_type.currentIndexChanged.connect(lambda _=0: _sync_log_visibility())
        _sync_log_visibility()

        # Onglet 3 : Fiscalité, Timbre & Suspension TVA / FODEC
        tab_fisc = QWidget()
        fisc_vl = QVBoxLayout(tab_fisc)
        fisc_vl.setContentsMargins(8, 6, 8, 6)
        fisc_vl.setSpacing(6)
        fisc_r1 = QHBoxLayout()
        fisc_r1.addWidget(QLabel("Régime TVA :"))
        fisc_r1.addWidget(self._cb_reg)
        fisc_r1.addWidget(QLabel("Timbre fiscal :"))
        fisc_r1.addWidget(self._sp_timb)
        fisc_r1.addStretch()
        fisc_vl.addLayout(fisc_r1)

        susp_row = QHBoxLayout()
        self._lbl_susp_info = QLabel("")
        self._lbl_susp_info.setStyleSheet("color: #059669; font-weight: 600;")
        self._chk_susp_tva = QCheckBox("Suspendre TVA")
        self._chk_susp_tva.setChecked(True)
        self._chk_susp_tva.stateChanged.connect(self._recalc)
        self._chk_susp_fod = QCheckBox("Suspendre FODEC")
        self._chk_susp_fod.setChecked(True)
        self._chk_susp_fod.stateChanged.connect(self._recalc)
        self._ed_num_susp = QLineEdit(str(init.get("num_autorisation_suspension", "") or "") if init else "")
        self._ed_num_susp.setPlaceholderText("N° Attestation suspension")
        self._ed_num_susp.setMaximumWidth(210)
        susp_row.addWidget(self._lbl_susp_info, 1)
        susp_row.addWidget(self._chk_susp_tva)
        susp_row.addWidget(self._chk_susp_fod)
        susp_row.addWidget(self._ed_num_susp)
        fisc_vl.addLayout(susp_row)
        hdr_tabs.addTab(tab_fisc, "⚖️ Fiscalité & Suspension")

        vl.addWidget(hdr_tabs)

        if init and init.get("tiers_id") is not None:
            for i in range(self._cb_tiers.count()):
                td = self._cb_tiers.itemData(i)
                if isinstance(td, tuple) and int(td[0]) == int(init["tiers_id"]):
                    self._cb_tiers.setCurrentIndex(i)
                    break

        self._cb_tiers.currentIndexChanged.connect(self._check_tiers_suspension)
        self._dt_doc.dateChanged.connect(self._check_tiers_suspension)
        self._cb_reg.currentIndexChanged.connect(self._sync_susp_controls)

        self._tbl = QTableWidget(0, 8)
        self._tbl.setHorizontalHeaderLabels(["Article", "Désignation", "Qté", "PU HT", "Rem.%", "TVA%", "Total HT", "Pièces jointes"])
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        bar = QHBoxLayout()
        b_add = QPushButton("➕ Ajouter ligne")
        b_add.setStyleSheet(btn_style(COLORS["info"]))
        b_add.clicked.connect(lambda: self._add_row())
        b_del = QPushButton("🗑️ Retirer ligne")
        b_del.setStyleSheet(btn_style(COLORS["danger"]))
        b_del.clicked.connect(self._del_row)
        self._lbl_tot = QLabel("HT : 0,000  ·  TVA : 0,000  ·  TTC : 0,000 DT")
        self._lbl_tot.setStyleSheet("font-weight: 700;")
        bar.addWidget(b_add)
        bar.addWidget(b_del)
        bar.addStretch()
        bar.addWidget(self._lbl_tot)
        vl.addLayout(bar)

        foot = QHBoxLayout()
        foot.addStretch()
        b_c = QPushButton("Annuler")
        b_c.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        b_c.clicked.connect(self.reject)
        b_ok = QPushButton("💾 Enregistrer (Brouillard)")
        b_ok.setStyleSheet(btn_style(COLORS["success"]))
        b_ok.clicked.connect(self._on_ok)
        foot.addWidget(b_c)
        foot.addWidget(b_ok)
        vl.addLayout(foot)

        if init and init.get("lignes"):
            for lg in init["lignes"]:
                self._add_row(lg)
        else:
            self._add_row()
        self._check_tiers_suspension()
        self._recalc()

    def _sync_susp_controls(self):
        is_susp = str(self._cb_reg.currentData() or "LOCAL") == "SUSPENSION"
        self._chk_susp_tva.setVisible(is_susp)
        self._chk_susp_fod.setVisible(is_susp)
        self._ed_num_susp.setVisible(is_susp)
        self._recalc()

    def _select_or_add_tiers_obj(self, tiers_obj: Any) -> None:
        if tiers_obj is None:
            return
        if isinstance(tiers_obj, dict):
            tid_v = tiers_obj.get("id")
            nom_v = str(tiers_obj.get("nom") or "").strip()
            mf_v = str(tiers_obj.get("identifiant_fiscal") or tiers_obj.get("matricule_fiscal") or "").strip()
        else:
            tid_v = getattr(tiers_obj, "id", None)
            nom_v = str(getattr(tiers_obj, "nom", "") or "").strip()
            mf_v = str(getattr(tiers_obj, "identifiant_fiscal", "") or getattr(tiers_obj, "matricule_fiscal", "") or "").strip()
        if tid_v is None or not nom_v:
            return
        tid_i = int(tid_v)
        for i in range(self._cb_tiers.count()):
            td = self._cb_tiers.itemData(i)
            if isinstance(td, tuple) and int(td[0]) == tid_i:
                self._cb_tiers.setItemText(i, nom_v)
                self._cb_tiers.setItemData(i, (tid_i, mf_v))
                self._cb_tiers.setCurrentIndex(i)
                self._check_tiers_suspension()
                return
        self.tiers_list.append((tid_i, nom_v, mf_v))
        self._cb_tiers.addItem(nom_v, userData=(tid_i, mf_v))
        self._cb_tiers.setCurrentIndex(self._cb_tiers.count() - 1)
        self._check_tiers_suspension()

    @Slot()
    def _search_tiers_dialog(self):
        if not self.db_manager:
            styled_warning(self, "Base requise", "Connexion base de données indisponible.")
            return
        try:
            from models import TypeTiers
            from tiers_dialogs_qt import TiersSearchDialogQt
            tt = TypeTiers.CLIENT if self.sens == "VENTE" else TypeTiers.FOURNISSEUR
            lbl = "Rechercher un Client" if self.sens == "VENTE" else "Rechercher un Fournisseur"
            dlg = TiersSearchDialogQt(
                self, self.db_manager, type_tiers=tt, title=lbl, societe_id=self.societe_id, mode="select"
            )
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_tiers is not None:
                self._select_or_add_tiers_obj(dlg.selected_tiers)
        except Exception as e:
            styled_critical(self, "Erreur recherche tiers", str(e))

    @Slot()
    def _create_tiers_dialog(self):
        if not self.db_manager:
            styled_warning(self, "Base requise", "Connexion base de données indisponible.")
            return
        try:
            from models import TypeTiers
            from tiers_dialogs_qt import TiersCreateDialogQt
            tt = TypeTiers.CLIENT if self.sens == "VENTE" else TypeTiers.FOURNISSEUR
            lbl = "Nouveau Client" if self.sens == "VENTE" else "Nouveau Fournisseur"
            cur_txt = self._cb_tiers.currentText().strip()
            if isinstance(self._cb_tiers.currentData(), tuple) and self._cb_tiers.itemText(self._cb_tiers.currentIndex()) == cur_txt:
                cur_txt = ""
            dlg = TiersCreateDialogQt(
                self, self.db_manager, type_tiers=tt, title=lbl, societe_id=self.societe_id, default_nom=cur_txt
            )
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.created_tiers is not None:
                self._select_or_add_tiers_obj(dlg.created_tiers)
        except Exception as e:
            styled_critical(self, "Erreur création tiers", str(e))

    def _check_tiers_suspension(self):
        self._active_susp = None
        self._lbl_susp_info.setText("")
        if not self.db_manager or not self.societe_id:
            self._sync_susp_controls()
            return
        tdata = self._cb_tiers.currentData()
        if not isinstance(tdata, tuple):
            self._sync_susp_controls()
            return
        tid = int(tdata[0])
        dt_s = self._dt_doc.date().toString("yyyy-MM-dd")
        session = self.db_manager.get_session()
        if not session:
            self._sync_susp_controls()
            return
        try:
            # Pré-sélectionner le commercial attitré et l'adresse par défaut du client
            from models import Tiers
            t_c: Any = session.get(Tiers, tid)
            if t_c is not None:
                if self.sens == "VENTE" and hasattr(self, "_cb_comm") and getattr(t_c, "commercial_id", None) is not None:
                    idx_cm = self._cb_comm.findData(int(t_c.commercial_id))
                    if idx_cm >= 0:
                        self._cb_comm.setCurrentIndex(idx_cm)
                if hasattr(self, "_ed_adr_liv") and not self._ed_adr_liv.text().strip():
                    adr_c = str(getattr(t_c, "adresse", None) or "").strip()
                    if adr_c:
                        self._ed_adr_liv.setText(adr_c)

            s_obj = get_suspension_valide_tiers(session, self.societe_id, tid, date_doc=dt_s)
            if s_obj is not None:
                self._active_susp = {
                    "id": int(s_obj.id),
                    "numero": str(s_obj.numero_autorisation or ""),
                    "date_delivrance": str(s_obj.date_delivrance or ""),
                    "date_expiration": str(s_obj.date_expiration or ""),
                    "suspend_tva": bool(s_obj.suspend_tva),
                    "suspend_fodec": bool(s_obj.suspend_fodec),
                }
                idx_s = self._cb_reg.findData("SUSPENSION")
                if idx_s >= 0:
                    self._cb_reg.blockSignals(True)
                    self._cb_reg.setCurrentIndex(idx_s)
                    self._cb_reg.blockSignals(False)
                self._chk_susp_tva.setChecked(bool(s_obj.suspend_tva))
                self._chk_susp_fod.setChecked(bool(s_obj.suspend_fodec))
                self._ed_num_susp.setText(str(s_obj.numero_autorisation or ""))
                portee = "TVA + FODEC" if (s_obj.suspend_tva and s_obj.suspend_fodec) else ("TVA" if s_obj.suspend_tva else "FODEC")
                self._lbl_susp_info.setStyleSheet("color: #059669; font-weight: 700;")
                self._lbl_susp_info.setText(
                    f"🛡️ Attestation valide détectée : {s_obj.numero_autorisation} ({portee} · jusqu'au {s_obj.date_expiration})"
                )
            else:
                all_s = lister_suspensions_tiers(session, self.societe_id, tid, date_ref=dt_s)
                if all_s:
                    last_s = all_s[0]
                    self._lbl_susp_info.setStyleSheet("color: #DC2626; font-weight: 700;")
                    self._lbl_susp_info.setText(
                        f"⚠️ Attestation {last_s['numero_autorisation']} non valide au {dt_s} ({last_s['statut']}, exp. {last_s['date_expiration']})"
                    )
        finally:
            session.close()
        self._sync_susp_controls()

    def _add_row(self, init_lg: Optional[dict[str, Any]] = None):
        r = self._tbl.rowCount()
        self._tbl.insertRow(r)
        cb_art = QComboBox()
        cb_art.addItem("— Ligne libre —", userData=None)
        for a in self.articles_list:
            cb_art.addItem(f"{a['reference']} — {a['designation']}", userData=a)
        self._tbl.setCellWidget(r, 0, cb_art)
        self._tbl.setItem(r, 1, QTableWidgetItem(str(init_lg.get("designation", "")) if init_lg else ""))

        sp_q = QDoubleSpinBox()
        sp_q.setRange(0.01, 999_999.0)
        sp_q.setDecimals(2)
        sp_q.setValue(float(init_lg.get("quantite", 1.0)) if init_lg else 1.0)
        sp_pu = MoneySpinBox(min_val=0.0, max_val=99_999_999.0, decimals=3)
        sp_pu.setValue(float(init_lg.get("prix_unitaire_ht", 0.0)) if init_lg else 0.0)
        sp_rem = QDoubleSpinBox()
        sp_rem.setRange(0.0, 100.0)
        sp_rem.setDecimals(2)
        sp_rem.setValue(float(init_lg.get("remise_pct", 0.0)) if init_lg else 0.0)
        sp_tva = QDoubleSpinBox()
        sp_tva.setRange(0.0, 30.0)
        sp_tva.setDecimals(1)
        sp_tva.setValue(float(init_lg.get("taux_tva", 19.0)) if init_lg else 19.0)

        if init_lg and init_lg.get("article_id") is not None:
            for i in range(1, cb_art.count()):
                ad = cb_art.itemData(i)
                if isinstance(ad, dict) and int(ad["id"]) == int(init_lg["article_id"]):
                    cb_art.setCurrentIndex(i)
                    break

        def _on_art_changed(_idx: int, row_i: int = r):
            ad = cb_art.currentData()
            if isinstance(ad, dict):
                self._tbl.setItem(row_i, 1, QTableWidgetItem(str(ad["designation"])))
                pu_val = float(ad["prix_vente_ht"] if self.sens == "VENTE" else ad["prix_achat_ht"])
                rem_val = 0.0
                if self.sens == "VENTE" and self.db_manager and self.societe_id:
                    s_t = self.db_manager.get_session()
                    if s_t:
                        try:
                            tdata = self._cb_tiers.currentData()
                            tid_c = int(tdata[0]) if isinstance(tdata, tuple) else None
                            res_t = resoudre_tarif_article(
                                s_t, self.societe_id, int(ad["id"]),
                                quantite=sp_q.value(), tiers_id=tid_c,
                                depot_id=self._cb_depot.currentData(),
                                date_doc=self._dt_doc.date().toString("yyyy-MM-dd"),
                            )
                            pu_val = float(res_t["prix_unitaire_ht"])
                            rem_val = float(res_t["remise_pct"])
                            if res_t.get("detail_tarif"):
                                it_des = self._tbl.item(row_i, 1)
                                if it_des is not None:
                                    it_des.setToolTip(f"Tarif appliqué : {res_t['detail_tarif']}")
                        except Exception:
                            pass
                        finally:
                            s_t.close()
                sp_pu.setValue(pu_val)
                sp_rem.setValue(rem_val)
                sp_tva.setValue(float(ad["taux_tva"]))
            self._recalc()

        cb_art.currentIndexChanged.connect(_on_art_changed)
        for sp in (sp_q, sp_pu, sp_rem, sp_tva):
            sp.valueChanged.connect(self._recalc)

        self._tbl.setCellWidget(r, 2, sp_q)
        self._tbl.setCellWidget(r, 3, sp_pu)
        self._tbl.setCellWidget(r, 4, sp_rem)
        self._tbl.setCellWidget(r, 5, sp_tva)
        it_ht = QTableWidgetItem("0,000")
        it_ht.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._tbl.setItem(r, 6, it_ht)

        init_pj = parser_pieces_jointes_ligne(
            init_lg.get("pieces_jointes") if init_lg and init_lg.get("pieces_jointes") is not None else (init_lg.get("pieces_jointes_json") if init_lg else None)
        )
        btn_pj = QPushButton()
        btn_pj.setProperty("pieces_jointes", init_pj)

        def _sync_pj_btn(b: QPushButton = btn_pj):
            lst = b.property("pieces_jointes") or []
            n = len(lst)
            if n == 0:
                b.setText("📎 Joindre")
                b.setStyleSheet(btn_style("#64748B"))
                b.setToolTip("Joindre un ou plusieurs fichiers à cette ligne d'article")
            else:
                b.setText(f"📎 {n} fichier{'s' if n > 1 else ''}")
                b.setStyleSheet(btn_style("#2563EB"))
                b.setToolTip("\n".join(str(x.get("nom", "")) for x in lst))

        def _edit_pj(_checked: bool = False, b: QPushButton = btn_pj):
            # Retrouver la ligne courante du bouton (robuste même après suppression d'une autre ligne)
            des_lbl = "Ligne article"
            for ri in range(self._tbl.rowCount()):
                if self._tbl.cellWidget(ri, 7) is b:
                    it_d = self._tbl.item(ri, 1)
                    if it_d and it_d.text().strip():
                        des_lbl = it_d.text().strip()
                    break
            cur_lst = list(b.property("pieces_jointes") or [])
            dlg_pj = _LignePiecesJointesDialog(self, des_lbl, cur_lst, read_only=False)
            if dlg_pj.exec() == QDialog.DialogCode.Accepted:
                b.setProperty("pieces_jointes", dlg_pj.pieces)
                _sync_pj_btn(b)

        _sync_pj_btn(btn_pj)
        btn_pj.clicked.connect(_edit_pj)
        self._tbl.setCellWidget(r, 7, btn_pj)
        self._tbl.setRowHeight(r, 34)

    def _del_row(self):
        r = self._tbl.currentRow()
        if r >= 0 and self._tbl.rowCount() > 1:
            self._tbl.removeRow(r)
            self._recalc()

    def _recalc(self):
        reg = str(self._cb_reg.currentData() or "LOCAL")
        exo_tva = (reg == "EXPORT") or (reg == "SUSPENSION" and self._chk_susp_tva.isChecked())
        exo = reg in ("EXPORT", "SUSPENSION")
        tot_ht = tot_tva = 0.0
        for r in range(self._tbl.rowCount()):
            sp_q = self._tbl.cellWidget(r, 2)
            sp_pu = self._tbl.cellWidget(r, 3)
            sp_rem = self._tbl.cellWidget(r, 4)
            sp_tva = self._tbl.cellWidget(r, 5)
            q = sp_q.value() if isinstance(sp_q, QDoubleSpinBox) else 0.0
            pu = sp_pu.value() if isinstance(sp_pu, MoneySpinBox) else 0.0
            rem = sp_rem.value() if isinstance(sp_rem, QDoubleSpinBox) else 0.0
            tva_p = 0.0 if exo_tva else (sp_tva.value() if isinstance(sp_tva, QDoubleSpinBox) else 0.0)
            ht = round(q * pu * (1.0 - rem / 100.0), 3)
            tva = round(ht * tva_p / 100.0, 3)
            tot_ht = round(tot_ht + ht, 3)
            tot_tva = round(tot_tva + tva, 3)
            it = self._tbl.item(r, 6)
            if it is not None:
                it.setText(_fmt_dt(ht))
        timb = 0.0 if exo else round(self._sp_timb.value(), 3)
        ttc = round(tot_ht + tot_tva + timb, 3)
        self._lbl_tot.setText(f"HT : {_fmt_dt(tot_ht)}  ·  TVA : {_fmt_dt(tot_tva)}  ·  Timbre : {_fmt_dt(timb)}  ·  TTC : {_fmt_dt(ttc)} DT")

    def _on_ok(self):
        lignes: list[dict[str, Any]] = []
        for r in range(self._tbl.rowCount()):
            cb_art = self._tbl.cellWidget(r, 0)
            ad = cb_art.currentData() if isinstance(cb_art, QComboBox) else None
            it_d = self._tbl.item(r, 1)
            des = (it_d.text().strip() if it_d else "") or (ad["designation"] if isinstance(ad, dict) else "")
            if not des:
                continue
            sp_q = self._tbl.cellWidget(r, 2)
            sp_pu = self._tbl.cellWidget(r, 3)
            sp_rem = self._tbl.cellWidget(r, 4)
            sp_tva = self._tbl.cellWidget(r, 5)
            btn_pj = self._tbl.cellWidget(r, 7)
            pj_list = list(btn_pj.property("pieces_jointes") or []) if isinstance(btn_pj, QPushButton) else []
            lignes.append({
                "article_id": int(ad["id"]) if isinstance(ad, dict) else None,
                "reference": str(ad["reference"]) if isinstance(ad, dict) else "",
                "designation": des,
                "unite": str(ad["unite"]) if isinstance(ad, dict) else "PCE",
                "quantite": sp_q.value() if isinstance(sp_q, QDoubleSpinBox) else 1.0,
                "prix_unitaire_ht": sp_pu.value() if isinstance(sp_pu, MoneySpinBox) else 0.0,
                "remise_pct": sp_rem.value() if isinstance(sp_rem, QDoubleSpinBox) else 0.0,
                "taux_tva": sp_tva.value() if isinstance(sp_tva, QDoubleSpinBox) else 19.0,
                "taux_fodec": 1.0 if (isinstance(ad, dict) and ad.get("soumis_fodec")) else 0.0,
                "pieces_jointes": pj_list,
            })
        if not lignes:
            styled_warning(self, "Lignes requises", "Ajoutez au moins une ligne article.")
            return
        qd = self._dt_doc.date()
        tdata = self._cb_tiers.currentData()
        tid = int(tdata[0]) if isinstance(tdata, tuple) else None
        tmf = str(tdata[1]) if isinstance(tdata, tuple) else ""
        reg_sel = str(self._cb_reg.currentData() or "LOCAL")
        susp_d = self._active_susp if reg_sel == "SUSPENSION" else None
        self.payload = {
            "type_doc": str(self._cb_type.currentData() or "DEVIS"),
            "date_doc": f"{qd.year():04d}-{qd.month():02d}-{qd.day():02d}",
            "depot_id": self._cb_depot.currentData(),
            "date_livraison_souhaitee": self._ed_liv_souh.text().strip(),
            "date_livraison_planifiee": self._ed_liv_plan.text().strip(),
            "date_livraison_effective": self._ed_liv_eff.text().strip(),
            "chauffeur_nom": self._ed_chauf.text().strip(),
            "camion_immatriculation": self._ed_camion.text().strip(),
            "adresse_livraison": self._ed_adr_liv.text().strip(),
            "tiers_id": tid,
            "commercial_id": self._cb_comm.currentData() if self.sens == "VENTE" else None,
            "tiers_nom": self._cb_tiers.currentText().strip() or ("Client" if self.sens == "VENTE" else "Fournisseur"),
            "tiers_mf": tmf,
            "regime_tva": reg_sel,
            "suspension_tiers_id": int(susp_d["id"]) if susp_d else None,
            "num_autorisation_suspension": self._ed_num_susp.text().strip() if reg_sel == "SUSPENSION" else "",
            "date_autorisation_suspension": str(susp_d["date_delivrance"]) if susp_d else "",
            "date_expiration_suspension": str(susp_d["date_expiration"]) if susp_d else "",
            "suspend_tva": self._chk_susp_tva.isChecked() if reg_sel == "SUSPENSION" else False,
            "suspend_fodec": self._chk_susp_fod.isChecked() if reg_sel == "SUSPENSION" else False,
            "timbre": round(self._sp_timb.value(), 3),
            "lignes": lignes,
        }
        self.accept()


class _BonTransfertEditDialog(QDialog):
    """Création d'un Bon de Transfert Inter-Magasins multi-articles (numéroté BT-AAAA-NNNNN)."""

    def __init__(self, parent, depots: list[tuple[int, str]], articles: list[dict[str, Any]]):
        super().__init__(parent)
        self.depots = depots
        self.articles = [a for a in articles if str(a.get("type_article", "")).upper() != TYPE_ARTICLE_SERVICE]
        self.payload: Optional[dict[str, Any]] = None
        self.setWindowTitle("🔄 Nouveau Bon de Transfert Inter-Magasins")
        self.setModal(True)
        self.resize(860, 540)
        self._build_ui()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)

        fl = QFormLayout()
        row_dep = QHBoxLayout()
        self._cb_src = QComboBox()
        self._cb_dst = QComboBox()
        for did, lbl in self.depots:
            self._cb_src.addItem(lbl, userData=did)
            self._cb_dst.addItem(lbl, userData=did)
        if len(self.depots) >= 2:
            self._cb_dst.setCurrentIndex(1)
        row_dep.addWidget(QLabel("Source :"))
        row_dep.addWidget(self._cb_src, 1)
        row_dep.addWidget(QLabel("→ Destination :"))
        row_dep.addWidget(self._cb_dst, 1)
        fl.addRow("Magasins * :", row_dep)

        row_tr = QHBoxLayout()
        self._dt = QDateEdit()
        self._dt.setCalendarPopup(True)
        self._dt.setDisplayFormat("dd/MM/yyyy")
        self._dt.setDate(QDate.currentDate())
        self._ed_tr = QLineEdit()
        self._ed_tr.setPlaceholderText("Nom chauffeur / transporteur")
        self._ed_imm = QLineEdit()
        self._ed_imm.setPlaceholderText("Immatriculation")
        row_tr.addWidget(self._dt)
        row_tr.addWidget(self._ed_tr, 1)
        row_tr.addWidget(self._ed_imm)
        fl.addRow("Date / Transport :", row_tr)

        self._ed_motif = QLineEdit()
        self._ed_motif.setPlaceholderText("ex. Réapprovisionnement magasin Sousse")
        fl.addRow("Motif :", self._ed_motif)
        vl.addLayout(fl)

        self._tbl = QTableWidget(0, 4)
        self._tbl.setHorizontalHeaderLabels(["Article", "Quantité", "N° Lot (optionnel)", "Commentaire"])
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._tbl.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        bar = QHBoxLayout()
        b_add = QPushButton("➕ Ajouter article")
        b_add.setStyleSheet(btn_style(COLORS["info"]))
        b_add.clicked.connect(self._add_row)
        b_del = QPushButton("🗑️ Retirer ligne")
        b_del.setStyleSheet(btn_style(COLORS["danger"]))
        b_del.clicked.connect(self._del_row)
        bar.addWidget(b_add)
        bar.addWidget(b_del)
        bar.addStretch()
        vl.addLayout(bar)

        foot = QHBoxLayout()
        foot.addStretch()
        b_c = QPushButton("Annuler")
        b_c.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        b_c.clicked.connect(self.reject)
        b_ok = QPushButton("💾 Créer Bon de Transfert (Brouillon)")
        b_ok.setStyleSheet(btn_style(COLORS["success"]))
        b_ok.clicked.connect(self._on_ok)
        foot.addWidget(b_c)
        foot.addWidget(b_ok)
        vl.addLayout(foot)

        self._add_row()

    def _add_row(self):
        r = self._tbl.rowCount()
        self._tbl.insertRow(r)
        cb = QComboBox()
        for a in self.articles:
            cb.addItem(f"{a['reference']} — {a['designation']}", userData=int(a["id"]))
        sp = QDoubleSpinBox()
        sp.setRange(0.01, 999_999.0)
        sp.setDecimals(2)
        sp.setValue(1.0)
        self._tbl.setCellWidget(r, 0, cb)
        self._tbl.setCellWidget(r, 1, sp)
        self._tbl.setItem(r, 2, QTableWidgetItem(""))
        self._tbl.setItem(r, 3, QTableWidgetItem(""))
        self._tbl.setRowHeight(r, 32)

    def _del_row(self):
        r = self._tbl.currentRow()
        if r >= 0 and self._tbl.rowCount() > 1:
            self._tbl.removeRow(r)

    def _on_ok(self):
        src_id = self._cb_src.currentData()
        dst_id = self._cb_dst.currentData()
        if src_id is None or dst_id is None or int(src_id) == int(dst_id):
            styled_warning(self, "Dépôts invalides", "Choisissez deux magasins différents (source et destination).")
            return
        lignes: list[dict[str, Any]] = []
        for r in range(self._tbl.rowCount()):
            cb = self._tbl.cellWidget(r, 0)
            sp = self._tbl.cellWidget(r, 1)
            aid = cb.currentData() if isinstance(cb, QComboBox) else None
            qte = sp.value() if isinstance(sp, QDoubleSpinBox) else 0.0
            if aid is None or qte <= 0:
                continue
            it_lot = self._tbl.item(r, 2)
            it_com = self._tbl.item(r, 3)
            lignes.append({
                "article_id": int(aid),
                "quantite": qte,
                "numero_lot": it_lot.text().strip() if it_lot else "",
                "commentaire": it_com.text().strip() if it_com else "",
            })
        if not lignes:
            styled_warning(self, "Articles requis", "Ajoutez au moins un article à transférer.")
            return
        qd = self._dt.date()
        self.payload = {
            "depot_source_id": int(src_id),
            "depot_dest_id": int(dst_id),
            "date_transfert": f"{qd.year():04d}-{qd.month():02d}-{qd.day():02d}",
            "transporteur": self._ed_tr.text().strip(),
            "immatriculation": self._ed_imm.text().strip(),
            "motif": self._ed_motif.text().strip(),
            "lignes": lignes,
        }
        self.accept()


class _RemiseBanqueEditDialog(QDialog):
    """Création d'un Bordereau de Remise en Banque groupé (Chèques / Traites à l'encaissement ou à l'escompte)."""

    def __init__(self, parent, db_manager, societe_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.payload: Optional[dict[str, Any]] = None
        self._eligibles: list[dict[str, Any]] = []
        self.setWindowTitle("🏛️ Nouveau Bordereau de Remise en Banque")
        self.setModal(True)
        self.resize(900, 560)
        self._build_ui()
        self._load_eligibles()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        fl = QFormLayout()
        self._cb_type = QComboBox()
        self._cb_type.addItem("💳 Remise Chèques à l'encaissement (531200)", userData=TYPE_ENCAISSEMENT_CHEQUES)
        self._cb_type.addItem("📜 Remise Traites à l'encaissement (531300)", userData=TYPE_ENCAISSEMENT_TRAITES)
        self._cb_type.addItem("⚡ Remise Traites à l'escompte (531400)", userData=TYPE_ESCOMPTE_TRAITES)
        self._cb_type.currentIndexChanged.connect(self._load_eligibles)

        row_bq = QHBoxLayout()
        self._dt = QDateEdit(QDate.currentDate())
        self._dt.setCalendarPopup(True)
        self._dt.setDisplayFormat("dd/MM/yyyy")
        self._ed_bq = QLineEdit()
        self._ed_bq.setPlaceholderText("ex. BIAT, BNA, Attijari, STB…")
        self._ed_rib = QLineEdit()
        self._ed_rib.setPlaceholderText("RIB (20 chiffres)")
        row_bq.addWidget(self._dt)
        row_bq.addWidget(self._ed_bq, 1)
        row_bq.addWidget(self._ed_rib, 1)
        fl.addRow("Type de remise * :", self._cb_type)
        fl.addRow("Date / Banque / RIB * :", row_bq)
        vl.addLayout(fl)

        self._tbl = QTableWidget(0, 6)
        self._tbl.setHorizontalHeaderLabels(["Incl.", "N° Effet", "Tireur / Client", "Banque tirée", "Échéance", "Montant (DT)"])
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        bar = QHBoxLayout()
        b_add = QPushButton("➕ Ajouter chèque / traite manuel")
        b_add.setStyleSheet(btn_style(COLORS["info"]))
        b_add.clicked.connect(self._add_manual_row)
        self._lbl_tot = QLabel("Total Brut sélectionné : 0,000 DT")
        self._lbl_tot.setStyleSheet("font-weight: 700; color: #0F172A;")
        bar.addWidget(b_add)
        bar.addStretch()
        bar.addWidget(self._lbl_tot)
        vl.addLayout(bar)

        foot = QHBoxLayout()
        foot.addStretch()
        b_c = QPushButton("Annuler")
        b_c.setStyleSheet(btn_style("#64748B"))
        b_c.clicked.connect(self.reject)
        b_ok = QPushButton("💾 Créer le Bordereau")
        b_ok.setStyleSheet(btn_style(COLORS["success"]))
        b_ok.clicked.connect(self._on_ok)
        foot.addWidget(b_c)
        foot.addWidget(b_ok)
        vl.addLayout(foot)

    def _load_eligibles(self):
        tr = str(self._cb_type.currentData() or TYPE_ENCAISSEMENT_CHEQUES)
        want_te = "CHEQUE" if tr == TYPE_ENCAISSEMENT_CHEQUES else "TRAITE"
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            self._eligibles = lister_effets_eligibles_remise(session, self.societe_id, type_effet=want_te)
        finally:
            session.close()
        self._tbl.setRowCount(0)
        for ef in self._eligibles:
            self._append_row(ef, checked=True)
        self._recalc()

    def _append_row(self, ef: dict[str, Any], checked: bool = True):
        r = self._tbl.rowCount()
        self._tbl.insertRow(r)
        chk = QCheckBox()
        chk.setChecked(checked)
        chk.setProperty("reglement_commercial_id", ef.get("reglement_commercial_id"))
        chk.stateChanged.connect(self._recalc)
        self._tbl.setCellWidget(r, 0, chk)
        self._tbl.setItem(r, 1, QTableWidgetItem(str(ef.get("numero_effet") or "")))
        self._tbl.setItem(r, 2, QTableWidgetItem(str(ef.get("tireur_nom") or "")))
        self._tbl.setItem(r, 3, QTableWidgetItem(str(ef.get("banque_tiree") or "")))
        self._tbl.setItem(r, 4, QTableWidgetItem(str(ef.get("date_echeance") or date.today().isoformat())))
        sp_m = MoneySpinBox(min_val=0.0, max_val=99_999_999.0, decimals=3)
        sp_m.setValue(float(ef.get("montant") or 0.0))
        sp_m.valueChanged.connect(self._recalc)
        self._tbl.setCellWidget(r, 5, sp_m)
        self._tbl.setRowHeight(r, 32)

    def _add_manual_row(self):
        self._append_row({
            "reglement_commercial_id": None,
            "numero_effet": f"EFF-{self._tbl.rowCount() + 1}",
            "tireur_nom": "",
            "banque_tiree": "",
            "date_echeance": date.today().isoformat(),
            "montant": 0.0,
        }, checked=True)
        self._recalc()

    def _recalc(self):
        tot = 0.0
        nb = 0
        for r in range(self._tbl.rowCount()):
            chk = self._tbl.cellWidget(r, 0)
            sp = self._tbl.cellWidget(r, 5)
            if isinstance(chk, QCheckBox) and chk.isChecked() and isinstance(sp, MoneySpinBox):
                tot = round(tot + sp.value(), 3)
                nb += 1
        self._lbl_tot.setText(f"Effets sélectionnés : {nb}  ·  Total Brut : {_fmt_dt(tot)} DT")

    def _on_ok(self):
        bq = self._ed_bq.text().strip()
        if not bq:
            styled_warning(self, "Banque requise", "Saisissez le nom de la banque de remise.")
            return
        tr = str(self._cb_type.currentData() or TYPE_ENCAISSEMENT_CHEQUES)
        te = "CHEQUE" if tr == TYPE_ENCAISSEMENT_CHEQUES else "TRAITE"
        lignes: list[dict[str, Any]] = []
        for r in range(self._tbl.rowCount()):
            chk = self._tbl.cellWidget(r, 0)
            sp = self._tbl.cellWidget(r, 5)
            if not (isinstance(chk, QCheckBox) and chk.isChecked() and isinstance(sp, MoneySpinBox)):
                continue
            if sp.value() <= 0:
                continue
            it1 = self._tbl.item(r, 1)
            it2 = self._tbl.item(r, 2)
            it3 = self._tbl.item(r, 3)
            it4 = self._tbl.item(r, 4)
            lignes.append({
                "reglement_commercial_id": chk.property("reglement_commercial_id"),
                "type_effet": te,
                "numero_effet": it1.text().strip() if it1 else f"EFF-{r + 1}",
                "tireur_nom": it2.text().strip() if it2 else "",
                "banque_tiree": it3.text().strip() if it3 else "",
                "date_echeance": it4.text().strip() if it4 else date.today().isoformat(),
                "montant": sp.value(),
            })
        if not lignes:
            styled_warning(self, "Effets requis", "Sélectionnez ou saisissez au moins un chèque/traite avec montant > 0.")
            return
        self.payload = {
            "type_remise": tr,
            "banque_nom": bq,
            "rib_compte": self._ed_rib.text().strip(),
            "date_remise": self._dt.date().toString("yyyy-MM-dd"),
            "lignes": lignes,
        }
        self.accept()


class _DocumentHistoriqueDialog(QDialog):
    """Chronologie complète des opérations effectuées sur un document commercial."""

    def __init__(self, parent, db_manager, societe_id: int, doc_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.doc_id = doc_id
        self.setWindowTitle("📜 Historique des opérations du document")
        self.setModal(True)
        self.resize(880, 480)
        self._build_ui()
        self._reload()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        self._lbl_hdr = QLabel("<b>Chargement de l'historique…</b>")
        self._lbl_hdr.setWordWrap(True)
        vl.addWidget(self._lbl_hdr)

        self._tbl = QTableWidget(0, 5)
        self._tbl.setHorizontalHeaderLabels(["Date / Heure", "Opération", "Intervenant", "Détail", "Statut / Impact"])
        self._tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        b_cl.clicked.connect(self.accept)
        foot.addWidget(b_cl)
        vl.addLayout(foot)

    def _reload(self):
        if not self.db_manager or not self.societe_id:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            data = lister_historique_document(s, self.societe_id, self.doc_id)
        except Exception as e:
            styled_warning(self, "Historique document", str(e))
            return
        finally:
            s.close()

        d0 = data["document"]
        self.setWindowTitle(f"📜 Historique — {d0['type_doc']} {d0['numero']}")
        self._lbl_hdr.setText(
            f"<b>{d0['type_doc']} {d0['numero']}</b>  ·  Tiers : <b>{d0['tiers_nom']}</b>  ·  "
            f"Statut actuel : <b>{d0['statut']}</b>  ·  {len(data['evenements'])} événement(s)"
        )
        self._tbl.setRowCount(0)
        for ev in data["evenements"]:
            r = self._tbl.rowCount()
            self._tbl.insertRow(r)
            for ci, val in enumerate((
                ev["date"],
                ev["categorie"],
                ev["acteur"],
                ev["detail"],
                ev["statut"],
            )):
                self._tbl.setItem(r, ci, QTableWidgetItem(val))


class _DocumentsLiesDialog(QDialog):
    """Fenêtre affichant toute la chaîne des documents liés (Devis ↔ BC ↔ OF ↔ BL/BR ↔ Retour ↔ Facture ↔ Avoir)."""

    def __init__(self, parent, db_manager, societe_id: int, doc_id: int, on_export_doc_pdf=None, on_export_of_pdf=None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.doc_id = doc_id
        self._on_export_doc_pdf = on_export_doc_pdf
        self._on_export_of_pdf = on_export_of_pdf
        self._row_meta: dict[int, tuple[str, int, str]] = {}
        self.setWindowTitle("🔗 Documents liés (Chaîne documentaire)")
        self.setModal(True)
        self.resize(820, 440)
        self._build_ui()
        self._reload()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        self._lbl_hdr = QLabel("<b>Chaîne documentaire…</b>")
        self._lbl_hdr.setWordWrap(True)
        vl.addWidget(self._lbl_hdr)

        self._tbl = QTableWidget(0, 7)
        self._tbl.setHorizontalHeaderLabels([
            "Position", "Type", "Numéro", "Date", "Statut", "Total TTC / Coût (DT)", "Payé / Produit",
        ])
        self._tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        foot = QHBoxLayout()
        b_pdf = QPushButton("📄 Ouvrir PDF du document sélectionné")
        b_pdf.setStyleSheet(btn_style(COLORS.get("purple", "#7C3AED")))
        b_pdf.clicked.connect(self._open_selected_pdf)
        foot.addWidget(b_pdf)
        foot.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        b_cl.clicked.connect(self.accept)
        foot.addWidget(b_cl)
        vl.addLayout(foot)

    def _reload(self):
        if not self.db_manager or not self.societe_id:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            data = lister_documents_lies(s, self.societe_id, self.doc_id)
        except Exception as e:
            styled_warning(self, "Documents liés", str(e))
            return
        finally:
            s.close()

        d0 = data["document"]
        self.setWindowTitle(f"🔗 Documents liés — {d0['type_doc']} {d0['numero']}")
        self._lbl_hdr.setText(
            f"<b>Document sélectionné :</b> {d0['type_doc']} <b>{d0['numero']}</b>  ·  "
            f"Tiers : <b>{d0['tiers_nom']}</b>  ·  Statut : <b>{d0['statut']}</b>"
        )
        self._tbl.setRowCount(0)
        self._row_meta.clear()

        rel_labels = {
            "AMONT": "⬆️ Amont",
            "COURANT": "📍 Courant",
            "AVAL": "⬇️ Aval",
            "OF": "🏭 Fabrication",
        }
        for d in data["documents"]:
            r = self._tbl.rowCount()
            self._tbl.insertRow(r)
            self._row_meta[r] = ("DOC", int(d["id"]), str(d["numero"]))
            for ci, val in enumerate((
                rel_labels.get(d["relation"], d["relation"]),
                d["type_doc"],
                d["numero"],
                d["date_doc"],
                d["statut"],
                _fmt_dt(d["total_ttc"]),
                _fmt_dt(d["montant_paye"]),
            )):
                it = QTableWidgetItem(val)
                if ci in (5, 6):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._tbl.setItem(r, ci, it)

        for o in data["ordres_fabrication"]:
            r = self._tbl.rowCount()
            self._tbl.insertRow(r)
            self._row_meta[r] = ("OF", int(o["id"]), str(o["numero"]))
            for ci, val in enumerate((
                rel_labels["OF"],
                "OF",
                o["numero"],
                o["date_doc"],
                o["statut"],
                _fmt_dt(o["cout_total"]),
                f"{o['quantite_produite']:g} / {o['quantite_prevue']:g}",
            )):
                it = QTableWidgetItem(val)
                if ci in (5, 6):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._tbl.setItem(r, ci, it)

    def _open_selected_pdf(self):
        r = self._tbl.currentRow()
        meta = self._row_meta.get(r)
        if meta is None:
            styled_warning(self, "Sélection requise", "Sélectionnez un document ou un OF dans la chaîne.")
            return
        kind, obj_id, num = meta
        if kind == "OF" and callable(self._on_export_of_pdf):
            self._on_export_of_pdf(obj_id, num)
        elif kind == "DOC" and callable(self._on_export_doc_pdf):
            self._on_export_doc_pdf(obj_id)


class _DocumentReglementsDialog(QDialog):
    """Fenêtre de consultation détaillée des règlements et acomptes d'un document commercial."""

    def __init__(self, parent, db_manager, societe_id: int, doc_id: int, sens: str, on_new_reglement=None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.doc_id = doc_id
        self.sens = sens
        self._on_new_reglement = on_new_reglement
        self.setWindowTitle("💰 Détail des paiements du document")
        self.setModal(True)
        self.resize(860, 460)
        self._build_ui()
        self._reload()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        self._lbl_hdr = QLabel("<b>Chargement…</b>")
        self._lbl_hdr.setWordWrap(True)
        vl.addWidget(self._lbl_hdr)

        self._lbl_kpi = QLabel("")
        self._lbl_kpi.setStyleSheet(
            f"background: {COLORS.get('bg_card', '#F8FAFC')}; border: 1px solid {COLORS.get('border', '#CBD5E1')}; "
            "border-radius: 6px; padding: 8px 12px; font-size: 10pt;"
        )
        vl.addWidget(self._lbl_kpi)

        self._tbl = QTableWidget(0, 9)
        self._tbl.setHorizontalHeaderLabels([
            "Date", "Mode", "Référence", "Banque", "Échéance", "Imputé (DT)", "RS (TEJ)", "Net (DT)", "Type",
        ])
        self._tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        foot = QHBoxLayout()
        if callable(self._on_new_reglement):
            b_add = QPushButton("➕ Enregistrer un règlement")
            b_add.setStyleSheet(btn_style(COLORS["success"]))
            b_add.clicked.connect(self._do_add_reglement)
            foot.addWidget(b_add)
        foot.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        b_cl.clicked.connect(self.accept)
        foot.addWidget(b_cl)
        vl.addLayout(foot)

    def _reload(self):
        if not self.db_manager or not self.societe_id:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            data = lister_reglements_document(s, self.societe_id, self.doc_id)
        except Exception as e:
            styled_warning(self, "Détail paiements", str(e))
            return
        finally:
            s.close()

        d = data["document"]
        self.setWindowTitle(f"💰 Paiements — {d['type_doc']} {d['numero']}")
        self._lbl_hdr.setText(
            f"<b>{d['type_doc']} {d['numero']}</b> du {d['date_doc']}  ·  "
            f"Tiers : <b>{d['tiers_nom']}</b>  ·  Statut : <b>{d['statut']}</b>"
        )
        rs_txt = f"  ·  RS : <b>{_fmt_dt(d['montant_rs'])} DT</b>  ·  Net : <b>{_fmt_dt(d['net_a_payer'])} DT</b>" if d["montant_rs"] > 0.005 else ""
        self._lbl_kpi.setText(
            f"Total TTC : <b>{_fmt_dt(d['total_ttc'])} DT</b>{rs_txt}  ·  "
            f"<span style='color:#059669'>Payé : <b>{_fmt_dt(d['montant_paye'])} DT</b></span>  ·  "
            f"<span style='color:#DC2626'>Reste à payer : <b>{_fmt_dt(d['reste_a_payer'])} DT</b></span>"
        )
        self._tbl.setRowCount(0)
        for rg in data["reglements"]:
            r = self._tbl.rowCount()
            self._tbl.insertRow(r)
            for ci, val in enumerate((
                rg["date_reglement"],
                rg["mode_paiement"],
                rg["reference"] or "—",
                rg["banque"] or "—",
                rg["date_echeance"] or "—",
                _fmt_dt(rg["montant_impute"]),
                _fmt_dt(rg["montant_rs"]),
                _fmt_dt(rg["montant_net"]),
                "Acompte" if rg["est_acompte"] else "Règlement",
            )):
                it = QTableWidgetItem(val)
                if ci in (5, 6, 7):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._tbl.setItem(r, ci, it)

    def _do_add_reglement(self):
        if callable(self._on_new_reglement):
            self._on_new_reglement()
            self._reload()


class _ModeleFactureDialogQt(QDialog):
    """Éditeur de Modèle de Facture PDF personnalisable par société (Logo, Style, Couleur, RIB, Récap TVA, Filigrane)."""

    def __init__(self, parent, db_manager, societe_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.setWindowTitle("🎨 Modèle de Facture & Documents Commerciaux")
        self.setModal(True)
        self.resize(680, 560)
        self._build_ui()
        self._load_current()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        fl = QFormLayout()

        self._cb_style = QComboBox()
        for code, lbl in (
            ("MODERNE", "Moderne (Bandeau en-tête coloré)"),
            ("CLASSIQUE", "Classique Tunisien (Ligne & titre centré)"),
            ("COMPACT", "Compact (Marges et police réduites — nombreuses lignes)"),
        ):
            self._cb_style.addItem(lbl, userData=code)

        self._ed_col = QLineEdit("#1E3A5F")
        self._btn_col = QPushButton("🎨 Choisir")
        self._btn_col.setStyleSheet(btn_style(COLORS["info"]))
        self._btn_col.clicked.connect(self._pick_color)
        col_w = QWidget()
        col_l = QHBoxLayout(col_w)
        col_l.setContentsMargins(0, 0, 0, 0)
        col_l.addWidget(self._ed_col, 1)
        col_l.addWidget(self._btn_col)

        self._ed_logo = QLineEdit()
        self._ed_logo.setPlaceholderText("Chemin image logo (PNG/JPG)…")
        self._cb_logo_pos = QComboBox()
        self._cb_logo_pos.addItem("Gauche", userData="GAUCHE")
        self._cb_logo_pos.addItem("Droite", userData="DROITE")
        b_logo = QPushButton("🖼️ Parcourir…")
        b_logo.setStyleSheet(btn_style(COLORS["info"]))
        b_logo.clicked.connect(self._pick_logo)
        b_clr_logo = QPushButton("✖")
        b_clr_logo.setFixedWidth(30)
        b_clr_logo.setStyleSheet(btn_style(COLORS["danger"]))
        b_clr_logo.clicked.connect(lambda: self._ed_logo.setText(""))
        logo_w = QWidget()
        logo_l = QHBoxLayout(logo_w)
        logo_l.setContentsMargins(0, 0, 0, 0)
        logo_l.addWidget(self._ed_logo, 1)
        logo_l.addWidget(self._cb_logo_pos)
        logo_l.addWidget(b_logo)
        logo_l.addWidget(b_clr_logo)

        self._ed_tel = QLineEdit()
        self._ed_tel.setPlaceholderText("ex. +216 71 000 000")
        self._ed_email = QLineEdit()
        self._ed_email.setPlaceholderText("ex. contact@societe.tn")
        self._ed_web = QLineEdit()
        self._ed_web.setPlaceholderText("ex. www.societe.tn")
        self._ed_bq = QLineEdit()
        self._ed_bq.setPlaceholderText("ex. BIAT Agence Lac")
        self._ed_rib = QLineEdit()
        self._ed_rib.setPlaceholderText("ex. 08 000 0000000000000 00")
        self._ed_cond = QLineEdit()
        self._ed_cond.setPlaceholderText("ex. Paiement à 30 jours net par virement ou chèque")
        self._ed_pied = QLineEdit()
        self._ed_pied.setPlaceholderText("ex. SARL au capital de 100 000 DT — Merci de votre confiance")

        self._chk_tva = QCheckBox("Afficher le tableau récapitulatif TVA par taux (19 % · 13 % · 7 % · 0 %)")
        self._chk_wm = QCheckBox("Afficher le filigrane automatique (BROUILLON / PAYÉE / ANNULÉE)")
        self._chk_sig = QCheckBox("Afficher le bloc Cachet & Signatures en bas de page")

        fl.addRow("Style visuel :", self._cb_style)
        fl.addRow("Couleur principale :", col_w)
        fl.addRow("Logo société :", logo_w)
        fl.addRow("Téléphone :", self._ed_tel)
        fl.addRow("Email :", self._ed_email)
        fl.addRow("Site web :", self._ed_web)
        fl.addRow("Banque :", self._ed_bq)
        fl.addRow("RIB / IBAN :", self._ed_rib)
        fl.addRow("Conditions paiement :", self._ed_cond)
        fl.addRow("Pied de page légal :", self._ed_pied)
        fl.addRow("", self._chk_tva)
        fl.addRow("", self._chk_wm)
        fl.addRow("", self._chk_sig)
        vl.addLayout(fl)

        foot = QHBoxLayout()
        b_prev = QPushButton("👁️ Aperçu PDF")
        b_prev.setStyleSheet(btn_style("#7C3AED"))
        b_prev.clicked.connect(self._preview_pdf)
        foot.addWidget(b_prev)
        foot.addStretch()
        b_can = QPushButton("Annuler")
        b_can.setStyleSheet(btn_style("#64748B"))
        b_can.clicked.connect(self.reject)
        b_ok = QPushButton("💾 Enregistrer")
        b_ok.setStyleSheet(btn_style(COLORS["success"]))
        b_ok.clicked.connect(self._save)
        foot.addWidget(b_can)
        foot.addWidget(b_ok)
        vl.addLayout(foot)

    def _collect_cfg(self) -> dict[str, Any]:
        return {
            "style": str(self._cb_style.currentData() or "MODERNE"),
            "couleur_principale": self._ed_col.text().strip() or "#1E3A5F",
            "logo_path": self._ed_logo.text().strip(),
            "logo_position": str(self._cb_logo_pos.currentData() or "GAUCHE"),
            "telephone": self._ed_tel.text().strip(),
            "email": self._ed_email.text().strip(),
            "site_web": self._ed_web.text().strip(),
            "banque": self._ed_bq.text().strip(),
            "rib": self._ed_rib.text().strip(),
            "conditions_paiement": self._ed_cond.text().strip(),
            "pied_page": self._ed_pied.text().strip(),
            "afficher_recap_tva": self._chk_tva.isChecked(),
            "afficher_filigrane": self._chk_wm.isChecked(),
            "afficher_signatures": self._chk_sig.isChecked(),
        }

    def _load_current(self):
        from commercial_pdf_qt import parse_facture_template
        raw = None
        if self.db_manager and self.societe_id:
            s = self.db_manager.get_session()
            if s:
                try:
                    from models import Societe
                    soc: Any = s.query(Societe).filter_by(id=self.societe_id).first()
                    if soc is not None:
                        raw = getattr(soc, "facture_template_json", None)
                finally:
                    s.close()
        cfg = parse_facture_template(raw)
        i_st = self._cb_style.findData(cfg["style"])
        if i_st >= 0:
            self._cb_style.setCurrentIndex(i_st)
        self._ed_col.setText(str(cfg["couleur_principale"]))
        self._ed_logo.setText(str(cfg["logo_path"]))
        i_lp = self._cb_logo_pos.findData(cfg["logo_position"])
        if i_lp >= 0:
            self._cb_logo_pos.setCurrentIndex(i_lp)
        self._ed_tel.setText(str(cfg["telephone"]))
        self._ed_email.setText(str(cfg["email"]))
        self._ed_web.setText(str(cfg["site_web"]))
        self._ed_bq.setText(str(cfg["banque"]))
        self._ed_rib.setText(str(cfg["rib"]))
        self._ed_cond.setText(str(cfg["conditions_paiement"]))
        self._ed_pied.setText(str(cfg["pied_page"]))
        self._chk_tva.setChecked(bool(cfg["afficher_recap_tva"]))
        self._chk_wm.setChecked(bool(cfg["afficher_filigrane"]))
        self._chk_sig.setChecked(bool(cfg["afficher_signatures"]))

    def _pick_color(self):
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QColorDialog
        c = QColorDialog.getColor(QColor(self._ed_col.text().strip() or "#1E3A5F"), self, "Couleur principale de la facture")
        if c.isValid():
            self._ed_col.setText(c.name().upper())

    def _pick_logo(self):
        p, _ = QFileDialog.getOpenFileName(self, "Choisir le logo société", "", "Images (*.png *.jpg *.jpeg *.bmp)")
        if p:
            self._ed_logo.setText(p)

    def _preview_pdf(self):
        import tempfile
        from commercial_pdf_qt import generer_apercu_modele_facture_pdf
        from types import SimpleNamespace
        soc: Any = SimpleNamespace(raison_sociale="MA SOCIÉTÉ SARL", identifiant_fiscal="0000000/A/M/000", registre_commerce="B01000002026", adresse="Tunis")
        if self.db_manager and self.societe_id:
            s = self.db_manager.get_session()
            if s:
                try:
                    from models import Societe
                    soc_db = s.query(Societe).filter_by(id=self.societe_id).first()
                    if soc_db is not None:
                        soc = soc_db
                    out = os.path.join(tempfile.gettempdir(), f"apercu_facture_{self.societe_id}.pdf")
                    generer_apercu_modele_facture_pdf(out, soc, self._collect_cfg())
                    QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out)))
                    return
                except Exception as e:
                    styled_critical(self, "Erreur aperçu PDF", str(e))
                    return
                finally:
                    s.close()
        try:
            out = os.path.join(tempfile.gettempdir(), "apercu_facture_demo.pdf")
            generer_apercu_modele_facture_pdf(out, soc, self._collect_cfg())
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out)))
        except Exception as e:
            styled_critical(self, "Erreur aperçu PDF", str(e))

    def _save(self):
        import json
        if not self.db_manager or not self.societe_id:
            self.accept()
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import Societe
            soc: Any = s.query(Societe).filter_by(id=self.societe_id).first()
            if soc is not None:
                soc.facture_template_json = json.dumps(self._collect_cfg(), ensure_ascii=False)
                s.commit()
            styled_info(self, "Modèle enregistré ✅", "Le modèle de facture personnalisé sera appliqué à toutes les éditions PDF de cette société.")
            self.accept()
        except Exception as e:
            s.rollback()
            styled_critical(self, "Erreur enregistrement", str(e))
        finally:
            s.close()


class CommercialDialogQt(QDialog):
    """Fenêtre principale du Pack Gestion Commerciale, Stock & Production (6 onglets)."""

    def __init__(self, parent, db_manager, societe_id: Optional[int] = None, exercice: Optional[int] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.exercice = exercice or date.today().year
        self._vte_ids: dict[int, int] = {}
        self._ach_ids: dict[int, int] = {}
        self._art_ids: dict[int, int] = {}
        self._of_ids: dict[int, int] = {}
        self._bt_ids: dict[int, int] = {}
        self._rb_ids: dict[int, int] = {}
        self._lp_ids: dict[int, int] = {}
        self._pr_ids: dict[int, int] = {}
        self._cm_ids: dict[int, int] = {}
        self._sc_ids: dict[int, int] = {}
        self._mag_dep_ids: dict[int, int] = {}
        self._dmbc_ids: dict[int, int] = {}
        self._derog_ids: dict[int, int] = {}

        self.setWindowTitle("🛒 Gestion Commerciale, Stock & Production — Achats · Ventes · CUMP · OF")
        self.resize(1360, 820)
        self._build_ui()
        self._refresh_all()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(14, 14, 14, 14)

        # Barre de menu normalisée façon Sage 100 lorsque la fenêtre est ouverte en dialogue autonome
        if type(self.parent()).__name__ != "ModuleShellWindowQt":
            from PySide6.QtWidgets import QMenuBar
            mb_loc = QMenuBar(self)
            m_str = mb_loc.addMenu("Structure")
            m_str.addAction("📦 Articles && Stocks", lambda: self._tabs.setCurrentIndex(3))
            m_str.addAction("🏷️ Familles && Sous-Familles…", self._manage_familles)
            m_str.addAction("🏢 Dépôts, Magasins && Caisses…", self._manage_depots)
            m_str.addAction("➕ Nouveau Dépôt / Magasin…", self._add_depot)
            m_str.addSeparator()
            m_str.addAction("🏷️ Tarifs && Promotions", lambda: self._tabs.setCurrentIndex(5))
            m_str.addAction("➕ Nouvelle Liste de Prix…", self._add_liste_prix)
            m_str.addAction("🔥 Nouvelle Promotion…", self._add_promotion)
            m_str.addSeparator()
            m_str.addAction("👔 Commerciaux && Commissions", lambda: self._tabs.setCurrentIndex(6))
            m_str.addAction("🔢 Souches && Préfixes…", self._manage_souches_numerotation)
            m_str.addAction("🎨 Modèle de Facture (Logo · RIB · Style)…", self._manage_modele_facture)
            m_str.addSeparator()
            m_str.addAction("💱 Multi-Devises && Frais d'approche Import…", self._open_devises_import)
            m_str.addAction("🎁 Kits && Packs Commerciaux…", self._open_kits_packs)
            m_str.addAction("🎨 Gammes && Variantes d'articles…", self._open_gammes_variantes)
            m_str.addAction("🔀 Articles Intermédiaires Multi-Sociétés (POS)…", self._open_packs_multi_societes)

            m_trt = mb_loc.addMenu("Traitement")
            m_trt.addAction("🛒 Documents des Ventes", lambda: self._tabs.setCurrentIndex(1))
            m_trt.addAction("📥 Documents des Achats", lambda: self._tabs.setCurrentIndex(2))
            m_trt.addAction("🔄 Transferts Magasins", lambda: self._tabs.setCurrentIndex(4))
            m_trt.addAction("🏭 Production && OF", lambda: self._tabs.setCurrentIndex(7))
            m_trt.addSeparator()
            m_trt.addAction("💳 Règlements && Échéances", lambda: self._tabs.setCurrentIndex(8))
            m_trt.addAction("🏛️ Remises en Banque", lambda: self._tabs.setCurrentIndex(9))
            m_trt.addAction("🏦 Caisses && Validation DF", lambda: self._tabs.setCurrentIndex(10))
            m_trt.addSeparator()
            m_trt.addAction("📥 Entrée / Sortie stock manuelle…", self._manual_stock_mvt)
            m_trt.addAction("📋 Inventaire Physique…", self._inventaire_depot)
            m_trt.addAction("🏷️ Lots, Séries && Péremptions FEFO…", self._open_lots_series)
            m_trt.addSeparator()
            m_trt.addAction("🔁 Abonnements && Facturation récurrente…", self._open_abonnements)
            m_trt.addAction("🔗 Contremarque (BC Client → BC Fournisseur)…", self._creer_contremarque_depuis_selection)
            m_trt.addAction("📧 Envoyer document PDF par E-mail (SMTP)…", self._send_doc_email)
            m_trt.addAction("🍽️ Restauration (Tables, Serveurs, Cuisine && Wi-Fi)…", self._open_restauration)

            m_et = mb_loc.addMenu("État")
            m_et.addAction("📊 Tableau de bord && Besoins MRP", lambda: self._tabs.setCurrentIndex(0))
            m_et.addAction("🏆 Statistiques Commerciales && Palmarès…", self._open_stats_commerciales)
            m_et.addSeparator()
            m_et.addAction("📄 État des Stocks valorisé (PDF)…", self._export_stock_pdf)
            m_et.addAction("📊 Export Excel Commercial (3 feuilles)…", self._export_excel)
            vl.setMenuBar(mb_loc)

        hdr = QHBoxLayout()
        hdr.addWidget(QLabel("<b>Exercice :</b>"))
        self._sp_ex = QSpinBox()
        self._sp_ex.setRange(2000, 2100)
        self._sp_ex.setValue(self.exercice)
        self._sp_ex.valueChanged.connect(self._on_exercice_changed)
        hdr.addWidget(self._sp_ex)

        btn_mrp = QPushButton("⚡ Lancer Besoins (BC Fournisseurs & OF)")
        btn_mrp.setStyleSheet(btn_style(COLORS["primary"]))
        btn_mrp.clicked.connect(self._run_mrp_auto)

        btn_pos = QPushButton("🖥️ Caisse Tactile (POS)")
        btn_pos.setStyleSheet(btn_style("#7C3AED"))
        btn_pos.clicked.connect(self._open_pos_caisse)

        btn_xlsx = QPushButton("📊 Export Excel (3 feuilles)")
        btn_xlsx.setStyleSheet(btn_style("#0D9488"))
        btn_xlsx.clicked.connect(self._export_excel)

        btn_souches = QPushButton("🔢 Souches & Préfixes")
        btn_souches.setStyleSheet(btn_style("#475569"))
        btn_souches.clicked.connect(self._manage_souches_numerotation)

        hdr.addWidget(btn_mrp)
        hdr.addWidget(btn_pos)
        hdr.addWidget(btn_xlsx)
        hdr.addWidget(btn_souches)
        hdr.addStretch()
        vl.addLayout(hdr)

        # KPIs
        kpi = QHBoxLayout()
        c1, _, self._kpi_ca = make_kpi_card("🛒 CA Ventes (Factures)", "0.000 D", COLORS["success"])
        c2, _, self._kpi_ach = make_kpi_card("📥 Achats (Factures)", "0.000 D", COLORS["primary"])
        c3, _, self._kpi_stk = make_kpi_card("📦 Valeur Stock (CUMP)", "0.000 D", COLORS["info"])
        c4, _, self._kpi_of = make_kpi_card("🏭 OF Actifs / Ruptures", "0 / 0", COLORS["warning"])
        for c in (c1, c2, c3, c4):
            kpi.addWidget(c, 1)
        vl.addLayout(kpi)

        # Conteneur principal : Panneau latéral de navigation (gauche) + Pages empilées (droite)
        body = QHBoxLayout()
        body.setSpacing(12)

        self._sidebar = QFrame()
        self._sidebar.setFixedWidth(225)
        self._sidebar.setStyleSheet(
            f"QFrame {{ background: {COLORS.get('sidebar_bg', '#1E293B')}; border-radius: 10px; }}"
        )
        sb_l = QVBoxLayout(self._sidebar)
        sb_l.setContentsMargins(10, 12, 10, 12)
        sb_l.setSpacing(5)

        def _add_sb_section(title: str) -> None:
            lbl_s = QLabel(title)
            lbl_s.setStyleSheet(
                "color: #94A3B8; font-size: 7.8pt; font-weight: 700; letter-spacing: 0.6px; "
                "padding: 8px 6px 2px 6px; background: transparent;"
            )
            sb_l.addWidget(lbl_s)

        _add_sb_section("PILOTAGE")

        self._tabs = QStackedWidget()
        self._nav_buttons: list[tuple[int, QPushButton]] = []

        def _add_page(widget: QWidget, label: str, in_sidebar: bool = True, section_before: str = "") -> None:
            idx = self._tabs.addWidget(widget)
            if not in_sidebar:
                return
            if section_before:
                _add_sb_section(section_before)
            btn = QPushButton(label.replace("&", "&&"))
            btn.setCheckable(True)
            btn.setMinimumHeight(38)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=idx: self._tabs.setCurrentIndex(i))
            sb_l.addWidget(btn)
            self._nav_buttons.append((idx, btn))

        # ── Page 1 : Tableau de bord & Besoins ──
        t1 = QWidget()
        v1 = QVBoxLayout(t1)
        v1.addWidget(QLabel("<b>Besoins détectés (Stock Disponible &lt; Stock Minimum — aiguillage automatique Achat vs Production) :</b>"))
        self._tbl_mrp = QTableWidget(0, 5)
        self._tbl_mrp.setHorizontalHeaderLabels(["Action recommandée", "Réf.", "Article", "Quantité besoin", "Détail / Origine"])
        self._tbl_mrp.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_mrp.verticalHeader().setVisible(False)
        self._tbl_mrp.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._tbl_mrp.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_mrp)
        v1.addWidget(self._tbl_mrp, 1)
        _add_page(t1, "📊 Tableau de bord & Besoins")

        # ── Page 2 : Ventes ──
        self._tbl_vte, t2 = self._build_docs_tab("VENTE")
        _add_page(t2, "🛒 Ventes (Devis→Facture)", section_before="TRAITEMENT")

        # ── Page 3 : Achats ──
        self._tbl_ach, t3 = self._build_docs_tab("ACHAT")
        _add_page(t3, "📥 Achats (Devis→Facture)")

        # ── Onglet 4 : Articles & Stocks ──
        t4 = QWidget()
        v4 = QVBoxLayout(t4)
        b4 = QHBoxLayout()
        for lbl, col_k, fn in (
            ("➕ Nouvel Article", COLORS["success"], self._add_article),
            ("✏️ Modifier", COLORS["info"], self._edit_article),
            ("🏷️ Familles & Sous-Familles", "#4F46E5", self._manage_familles),
            ("🏢 Nouveau Dépôt", COLORS.get("secondary", "#475569"), self._add_depot),
            ("📥 Entrée / Sortie", COLORS["primary"], self._manual_stock_mvt),
            ("🔄 Transfert Dépôts", "#0D9488", self._transfer_stock),
            ("📊 Détail par Magasin", "#2563EB", self._show_article_stock_by_magasin),
            ("📜 Historique Stock", "#0F766E", self._show_article_historique),
            ("📋 Inventaire", COLORS["warning"], self._inventaire_depot),
            ("📄 État Stock PDF", COLORS.get("purple", "#7C3AED"), self._export_stock_pdf),
        ):
            b = QPushButton(lbl)
            b.setStyleSheet(btn_style(col_k))
            b.clicked.connect(fn)
            b4.addWidget(b)
        b4.addStretch()
        v4.addLayout(b4)

        flt4 = QHBoxLayout()
        self._cb_flt_depot = QComboBox()
        self._cb_flt_depot.addItem("🌐 Global (Tous magasins)", userData=None)
        self._cb_flt_depot.currentIndexChanged.connect(self._refresh_all)
        self._cb_flt_art_type = QComboBox()
        self._cb_flt_art_type.addItem("Tous types", userData="")
        self._cb_flt_art_type.addItem("🛒 ACHAT", userData=TYPE_ARTICLE_ACHAT)
        self._cb_flt_art_type.addItem("🏭 PRODUCTION", userData=TYPE_ARTICLE_PRODUCTION)
        self._cb_flt_art_type.addItem("🛠️ SERVICE", userData=TYPE_ARTICLE_SERVICE)
        self._cb_flt_art_type.currentIndexChanged.connect(self._refresh_all)
        self._ed_flt_art = QLineEdit()
        self._ed_flt_art.setPlaceholderText("🔍 Rechercher par référence, désignation, famille ou marque…")
        self._ed_flt_art.textChanged.connect(self._refresh_all)
        flt4.addWidget(QLabel("Périmètre :"))
        flt4.addWidget(self._cb_flt_depot)
        flt4.addWidget(QLabel("Type :"))
        flt4.addWidget(self._cb_flt_art_type)
        flt4.addWidget(self._ed_flt_art, 1)
        v4.addLayout(flt4)

        self._tbl_art = QTableWidget(0, 11)
        self._tbl_art.setHorizontalHeaderLabels(["Réf.", "Désignation", "Famille / Sous-Famille", "Workflow", "PU Vente", "Réel", "Réservé", "Attendu (BC/OF)", "Virtuel", "CUMP", "Valeur Réelle"])
        self._tbl_art.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_art.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_art.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_art.verticalHeader().setVisible(False)
        self._tbl_art.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_art)
        v4.addWidget(self._tbl_art, 1)
        _add_page(t4, "📦 Articles & Stocks", in_sidebar=False)

        # ── Page 4b : Bons de Transfert Inter-Magasins ──
        t_bt = QWidget()
        v_bt = QVBoxLayout(t_bt)
        b_bt = QHBoxLayout()
        for lbl, col_k, fn in (
            ("➕ Nouveau Bon de Transfert", COLORS["success"], self._new_bon_transfert),
            ("🚚 Expédier (Sortie Source)", COLORS["primary"], self._expedier_bon_transfert),
            ("✅ Réceptionner (Entrée Dest.)", "#059669", self._receptionner_bon_transfert),
            ("⚡ Direct (Exp. + Réc.)", "#0D9488", self._direct_bon_transfert),
            ("📄 Bon de Transfert PDF", COLORS.get("purple", "#7C3AED"), self._export_bon_transfert_pdf),
            ("❌ Annuler (Brouillon)", COLORS["danger"], self._annuler_bon_transfert),
        ):
            b = QPushButton(lbl)
            b.setStyleSheet(btn_style(col_k))
            b.clicked.connect(fn)
            b_bt.addWidget(b)
        b_bt.addStretch()
        v_bt.addLayout(b_bt)

        self._tbl_bt = QTableWidget(0, 8)
        self._tbl_bt.setHorizontalHeaderLabels([
            "N° Bon", "Date", "Magasin Source", "Magasin Dest.", "Transporteur", "Nb Articles", "Valeur (DT)", "Statut",
        ])
        self._tbl_bt.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_bt.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_bt.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_bt.verticalHeader().setVisible(False)
        self._tbl_bt.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_bt)
        v_bt.addWidget(self._tbl_bt, 1)
        _add_page(t_bt, "🔄 Transferts Magasins")

        # ── Page 4c : Listes de Prix & Promotions ──
        t_tp = QWidget()
        v_tp = QVBoxLayout(t_tp)

        b_lp = QHBoxLayout()
        for lbl, col_k, fn in (
            ("➕ Nouvelle Liste de Prix", COLORS["success"], self._add_liste_prix),
            ("➕ Ajouter Tarif / Palier Qté", COLORS["primary"], self._add_ligne_liste_prix),
            ("🔄 Activer / Désactiver Liste", COLORS["warning"], self._toggle_liste_prix),
            ("🗑️ Supprimer Liste", COLORS["danger"], self._delete_liste_prix),
        ):
            b = QPushButton(lbl)
            b.setStyleSheet(btn_style(col_k))
            b.clicked.connect(fn)
            b_lp.addWidget(b)
        b_lp.addStretch()
        v_tp.addWidget(QLabel("<b>Listes de Prix (Grilles Tarifaires & Paliers Dégressifs) :</b>"))
        v_tp.addLayout(b_lp)

        self._tbl_lp = QTableWidget(0, 8)
        self._tbl_lp.setHorizontalHeaderLabels([
            "Code", "Nom de la Grille", "Type", "Priorité", "Validité", "Remise Glob. %", "Nb Règles", "Actif",
        ])
        self._tbl_lp.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_lp.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_lp.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_lp.verticalHeader().setVisible(False)
        self._tbl_lp.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_lp)
        v_tp.addWidget(self._tbl_lp, 1)

        b_pr = QHBoxLayout()
        for lbl, col_k, fn in (
            ("➕ Nouvelle Promotion / Solde", "#7C3AED", self._add_promotion),
            ("🔄 Activer / Désactiver Promo", COLORS["warning"], self._toggle_promotion),
            ("🗑️ Supprimer Promo", COLORS["danger"], self._delete_promotion),
        ):
            b = QPushButton(lbl)
            b.setStyleSheet(btn_style(col_k))
            b.clicked.connect(fn)
            b_pr.addWidget(b)
        b_pr.addStretch()
        v_tp.addWidget(QLabel("<b>Promotions & Soldes Temporaires (appliqués automatiquement en Ventes et POS) :</b>"))
        v_tp.addLayout(b_pr)

        self._tbl_pr = QTableWidget(0, 8)
        self._tbl_pr.setHorizontalHeaderLabels([
            "Code", "Nom de la Promotion", "Période (Du → Au)", "Type", "Valeur", "Qté Min", "Cumulable", "Statut",
        ])
        self._tbl_pr.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_pr.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_pr.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_pr.verticalHeader().setVisible(False)
        self._tbl_pr.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_pr)
        v_tp.addWidget(self._tbl_pr, 1)
        _add_page(t_tp, "🏷️ Tarifs & Promotions", in_sidebar=False)

        # ── Page 4d : Commerciaux & Commissions ──
        t_cm = QWidget()
        v_cm = QVBoxLayout(t_cm)
        b_cm = QHBoxLayout()
        for lbl, col_k, fn in (
            ("➕ Nouveau Commercial", COLORS["success"], self._add_commercial),
            ("➕ Règle Commission (Famille / Article)", COLORS["primary"], self._add_regle_commission),
            ("👥 Affecter Clients", "#0D9488", self._assign_clients_to_commercial),
            ("🔄 Activer / Désactiver", COLORS["warning"], self._toggle_commercial),
            ("📄 Relevé Commissions PDF", COLORS.get("purple", "#7C3AED"), self._export_commissions_pdf),
        ):
            b = QPushButton(lbl)
            b.setStyleSheet(btn_style(col_k))
            b.clicked.connect(fn)
            b_cm.addWidget(b)
        b_cm.addStretch()
        v_cm.addLayout(b_cm)

        flt_cm = QHBoxLayout()
        self._dt_cm_deb = QDateEdit(QDate(self.exercice, 1, 1))
        self._dt_cm_deb.setCalendarPopup(True)
        self._dt_cm_deb.setDisplayFormat("dd/MM/yyyy")
        self._dt_cm_deb.dateChanged.connect(self._refresh_all)
        self._dt_cm_fin = QDateEdit(QDate(self.exercice, 12, 31))
        self._dt_cm_fin.setCalendarPopup(True)
        self._dt_cm_fin.setDisplayFormat("dd/MM/yyyy")
        self._dt_cm_fin.dateChanged.connect(self._refresh_all)
        flt_cm.addWidget(QLabel("<b>Période de calcul des commissions :</b> Du"))
        flt_cm.addWidget(self._dt_cm_deb)
        flt_cm.addWidget(QLabel("Au"))
        flt_cm.addWidget(self._dt_cm_fin)
        flt_cm.addStretch()
        v_cm.addLayout(flt_cm)

        self._tbl_cm = QTableWidget(0, 10)
        self._tbl_cm.setHorizontalHeaderLabels([
            "Code", "Commercial", "Magasin", "Base / Décl.", "Taux Défaut", "Docs", "CA HT (DT)", "Marge HT", "Atteinte Obj.", "Commission Due (DT)",
        ])
        self._tbl_cm.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_cm.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_cm.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_cm.verticalHeader().setVisible(False)
        self._tbl_cm.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_cm)
        v_cm.addWidget(self._tbl_cm, 1)
        _add_page(t_cm, "👔 Commerciaux & Comm.", in_sidebar=False)

        # ── Onglet 5 : Production & BOM (OF) ──
        t5 = QWidget()
        v5 = QVBoxLayout(t5)
        b5 = QHBoxLayout()
        for lbl, col_k, fn in (
            ("🧩 Ajouter composant BOM", COLORS["info"], self._add_bom_line),
            ("➕ Nouvel Ordre de Fabrication (OF)", COLORS["success"], self._new_of),
            ("✅ Clôturer OF (Entrée Stock PF)", COLORS["primary"], self._close_of),
            ("📄 Fiche Atelier OF PDF", COLORS.get("purple", "#7C3AED"), self._export_of_pdf),
        ):
            b = QPushButton(lbl)
            b.setStyleSheet(btn_style(col_k))
            b.clicked.connect(fn)
            b5.addWidget(b)
        b5.addStretch()
        v5.addLayout(b5)

        self._tbl_of = QTableWidget(0, 8)
        self._tbl_of.setHorizontalHeaderLabels(["N° OF", "Date", "Produit Fini", "Statut", "Qté Prévue", "Qté Produite", "Coût MP", "Coût Revient Unit."])
        self._tbl_of.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_of.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_of.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_of.verticalHeader().setVisible(False)
        self._tbl_of.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_of)
        v5.addWidget(self._tbl_of, 1)

        v5.addWidget(QLabel("<b>🔔 Demandes d'autorisation de modification BC (Commercial → Responsable Production) :</b>"))
        b5_dm = QHBoxLayout()
        for lbl, col_k, fn in (
            ("✅ Autoriser Modif BC (Prod.)", COLORS["success"], lambda: self._statuer_demande_modif_bc(True)),
            ("❌ Refuser Modif BC", COLORS["danger"], lambda: self._statuer_demande_modif_bc(False)),
            ("📄 PDF Demande", COLORS.get("purple", "#7C3AED"), self._export_demande_modif_bc_pdf),
        ):
            b = QPushButton(lbl)
            b.setStyleSheet(btn_style(col_k))
            b.clicked.connect(fn)
            b5_dm.addWidget(b)
        b5_dm.addStretch()
        v5.addLayout(b5_dm)

        self._tbl_dmbc = QTableWidget(0, 7)
        self._tbl_dmbc.setHorizontalHeaderLabels([
            "N° Demande", "Date", "BC N°", "Demandeur (Commercial)", "Motif / Modifications demandées", "Statut", "Décision Production",
        ])
        self._tbl_dmbc.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_dmbc.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_dmbc.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_dmbc.verticalHeader().setVisible(False)
        self._tbl_dmbc.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_dmbc)
        v5.addWidget(self._tbl_dmbc, 1)

        v5.addWidget(QLabel("<b>🔓 Dérogations Production (Acompte) & Livraison (Avant Paiement Intégral) — Double Visa Commercial + Financier :</b>"))
        b5_dg = QHBoxLayout()
        for lbl, col_k, fn in (
            ("⚙️ Règles Acompte / Livraison", COLORS.get("secondary", "#475569"), self._config_seuil_acompte_prod),
            ("✅ Visa Commercial", "#2563EB", lambda: self._statuer_derogation_prod("COMMERCIAL", True)),
            ("✅ Visa Financier", COLORS["success"], lambda: self._statuer_derogation_prod("FINANCIER", True)),
            ("❌ Refuser Dérogation", COLORS["danger"], self._refuser_derogation_prod),
            ("📄 PDF Dérogation", COLORS.get("purple", "#7C3AED"), self._export_derogation_prod_pdf),
        ):
            b = QPushButton(lbl)
            b.setStyleSheet(btn_style(col_k))
            b.clicked.connect(fn)
            b5_dg.addWidget(b)
        b5_dg.addStretch()
        v5.addLayout(b5_dg)

        self._tbl_derog = QTableWidget(0, 8)
        self._tbl_derog.setHorizontalHeaderLabels([
            "N° Dérog.", "BC N°", "% Payé / Requis", "Demandeur", "Motif", "Visa Commercial", "Visa Financier", "Statut Global",
        ])
        self._tbl_derog.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_derog.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_derog.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_derog.verticalHeader().setVisible(False)
        self._tbl_derog.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_derog)
        v5.addWidget(self._tbl_derog, 1)
        _add_page(t5, "🏭 Production & OF")

        # ── Onglet 6 : Règlements & Échéances ──
        t6 = QWidget()
        v6 = QVBoxLayout(t6)
        self._tbl_reg = QTableWidget(0, 8)
        self._tbl_reg.setHorizontalHeaderLabels(["Date", "Sens", "Tiers", "Mode", "Référence", "Montant Brut", "RS (TEJ)", "Montant Net"])
        self._tbl_reg.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_reg.verticalHeader().setVisible(False)
        self._tbl_reg.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_reg)
        v6.addWidget(self._tbl_reg, 1)
        _add_page(t6, "💳 Règlements & Échéances", section_before="TRÉSORERIE")

        # ── Page 6b : Bordereaux de Remise en Banque (Chèques & Traites) ──
        t_rb = QWidget()
        v_rb = QVBoxLayout(t_rb)
        b_rb = QHBoxLayout()
        for lbl, col_k, fn in (
            ("➕ Nouveau Bordereau", COLORS["success"], self._new_remise_banque),
            ("📤 Déposer en Banque (OD)", COLORS["primary"], self._deposer_remise_banque),
            ("✅ Confirmer Encaissement (Avis crédit)", "#059669", self._encaisser_remise_banque),
            ("⚠️ Déclarer Effet Impayé", COLORS["danger"], self._declarer_impaye_remise),
            ("⚖️ Ouvrir Recouvrement", "#4F46E5", self._open_recouvrement_from_remise),
            ("📄 Bordereau PDF", COLORS.get("purple", "#7C3AED"), self._export_remise_banque_pdf),
        ):
            b = QPushButton(lbl)
            b.setStyleSheet(btn_style(col_k))
            b.clicked.connect(fn)
            b_rb.addWidget(b)
        b_rb.addStretch()
        v_rb.addLayout(b_rb)

        self._tbl_rb = QTableWidget(0, 9)
        self._tbl_rb.setHorizontalHeaderLabels([
            "N° Bordereau", "Date", "Type", "Banque", "Nb Effets", "Brut (DT)", "Frais/Agios", "Net Crédité", "Statut",
        ])
        self._tbl_rb.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_rb.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_rb.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_rb.verticalHeader().setVisible(False)
        self._tbl_rb.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_rb)
        v_rb.addWidget(self._tbl_rb, 1)
        _add_page(t_rb, "🏛️ Remises en Banque")

        # ── Page 7 : Caisses, Liquidité par Magasin & Validation Direction Financière ──
        t7 = QWidget()
        v7 = QVBoxLayout(t7)
        b7 = QHBoxLayout()
        for lbl, col_k, fn in (
            ("➕ Nouvelle Caisse POS", COLORS["success"], self._add_caisse_pos),
            ("🏢 Magasins & Caisses (Détails / Caissiers)", COLORS["primary"], self._manage_depots),
            ("✅ Valider Recette (DF)", COLORS["primary"], self._valider_session_df),
            ("❌ Rejeter (Recomptage)", COLORS["danger"], self._rejeter_session_df),
            ("🏦 Verser Caisse Principale → Banque", "#0D9488", self._verser_cp_banque),
        ):
            b = QPushButton(lbl)
            b.setStyleSheet(btn_style(col_k))
            b.clicked.connect(fn)
            b7.addWidget(b)
        b7.addStretch()
        v7.addLayout(b7)

        v7.addWidget(QLabel("<b>Liquidité consolidée par Magasin (Caisse Principale du Dépôt + Caisses POS) :</b>"))
        self._tbl_liq_mag = QTableWidget(0, 6)
        self._tbl_liq_mag.setHorizontalHeaderLabels(["Magasin / Dépôt", "Solde Caisse Principale", "Nb Caisses POS", "Solde Caisses POS", "En attente DF", "Liquidité Totale"])
        self._tbl_liq_mag.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_liq_mag.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_liq_mag.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_liq_mag.verticalHeader().setVisible(False)
        self._tbl_liq_mag.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_liq_mag)
        v7.addWidget(self._tbl_liq_mag, 1)

        v7.addWidget(QLabel("<b>Clôtures de Caisses — Validation obligatoire Direction Financière :</b>"))
        self._tbl_df = QTableWidget(0, 9)
        self._tbl_df.setHorizontalHeaderLabels(["Date Clôture", "Magasin", "Caisse", "Caissier", "Destination", "Théorique", "Compté", "Écart", "Statut DF"])
        self._tbl_df.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_df.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_df.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_df.verticalHeader().setVisible(False)
        self._tbl_df.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_df)
        v7.addWidget(self._tbl_df, 1)
        _add_page(t7, "🏦 Caisses & Validation DF")

        sb_l.addStretch()
        self._tabs.currentChanged.connect(self._sync_sidebar_selection)
        self._sync_sidebar_selection(0)

        body.addWidget(self._sidebar)
        body.addWidget(self._tabs, 1)
        vl.addLayout(body, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    def _sync_sidebar_selection(self, active_idx: int):
        for page_idx, btn in self._nav_buttons:
            is_act = page_idx == active_idx
            btn.setChecked(is_act)
            if is_act:
                btn.setStyleSheet(
                    f"QPushButton {{ background: {COLORS['primary']}; color: white; font-weight: 700; "
                    f"text-align: left; padding: 8px 12px; border-radius: 8px; border: none; }}"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { background: transparent; color: #E2E8F0; font-weight: 600; "
                    "text-align: left; padding: 8px 12px; border-radius: 8px; border: none; }"
                    "QPushButton:hover { background: rgba(255,255,255,0.12); }"
                )

    def _build_docs_tab(self, sens: str) -> tuple[QTableWidget, QWidget]:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setSpacing(7)

        # Ligne 1 : Actions principales (toujours visibles sans débordement horizontal)
        bar1 = QHBoxLayout()
        bar1.setSpacing(6)
        for lbl, col_k, fn in (
            ("➕ Nouveau", COLORS["success"], lambda _=False, s=sens: self._new_doc(s)),
            ("✏️ Modifier", COLORS["info"], lambda _=False, s=sens: self._edit_doc(s)),
            ("✅ Valider", COLORS["primary"], lambda _=False, s=sens: self._validate_doc(s)),
            ("➡️ Transformer", COLORS["warning"], lambda _=False, s=sens: self._transform_doc(s)),
            ("📑 Multi-Bons", "#0D9488", lambda _=False, s=sens: self._facturer_multi(s)),
            ("💳 Régler", COLORS["success"], lambda _=False, s=sens: self._regler_doc(s)),
            ("📄 PDF", COLORS.get("purple", "#7C3AED"), lambda _=False, s=sens: self._export_doc_pdf(s)),
            ("🗑️ Supprimer", COLORS["danger"], lambda _=False, s=sens: self._delete_doc(s)),
        ):
            b = QPushButton(lbl)
            b.setStyleSheet(btn_style(col_k))
            b.clicked.connect(fn)
            bar1.addWidget(b)
        bar1.addStretch()
        v.addLayout(bar1)

        # Ligne 2 : Consultation, traçabilité & workflows Production/Dérogation
        bar2 = QHBoxLayout()
        bar2.setSpacing(6)
        for lbl, col_k, fn in (
            ("💰 Détail Paiements", "#0284C7", lambda _=False, s=sens: self._show_doc_reglements(s)),
            ("🔗 Docs liés", "#4F46E5", lambda _=False, s=sens: self._show_doc_lies(s)),
            ("📜 Historique", "#475569", lambda _=False, s=sens: self._show_doc_historique(s)),
            ("📎 Pièces jointes", "#2563EB", lambda _=False, s=sens: self._show_doc_pieces_jointes(s)),
        ):
            b = QPushButton(lbl)
            b.setStyleSheet(btn_style(col_k, padding="4px 10px"))
            b.clicked.connect(fn)
            bar2.addWidget(b)
        if sens == "VENTE":
            for lbl, col_k, fn in (
                ("🏭 Lancer OF (BC)", "#0F766E", self._lancer_of_depuis_bc),
                ("🔓 Dérogation Prod./Liv.", "#7C3AED", self._demander_derogation_prod),
                ("📝 Demande Modif BC", "#D97706", self._demander_modif_bc_prod),
            ):
                b = QPushButton(lbl)
                b.setStyleSheet(btn_style(col_k, padding="4px 10px"))
                b.clicked.connect(fn)
                bar2.addWidget(b)
        bar2.addStretch()
        v.addLayout(bar2)

        flt = QHBoxLayout()
        cb_t = QComboBox()
        cb_t.addItem("Tous les documents", userData="")
        for code, lbl in (
            [("DEVIS", "Devis"), ("BC", "BC"), ("BL", "BL"), ("RETOUR", "Retours (BR Client)"), ("FACTURE", "Factures"), ("AVOIR", "Avoirs")]
            if sens == "VENTE"
            else [("DEVIS", "Devis"), ("BC", "BC"), ("BR", "BR"), ("FACTURE", "Factures"), ("AVOIR", "Avoirs")]
        ):
            cb_t.addItem(lbl, userData=code)
        cb_t.currentIndexChanged.connect(self._refresh_all)
        cb_st = QComboBox()
        cb_st.addItem("Tous statuts", userData="")
        for scode, slbl in (
            ("BROUILLON", "Brouillon"),
            ("VALIDE", "Validé"),
            ("PARTIEL", "Partiel"),
            ("TRANSFORME", "Transformé"),
            ("RETOURNE", "Retourné"),
            ("ANNULE", "Annulé"),
        ):
            cb_st.addItem(slbl, userData=scode)
        cb_st.currentIndexChanged.connect(self._refresh_all)

        ed_q = QLineEdit()
        ed_q.setPlaceholderText("🔍 Rechercher par numéro, tiers, magasin ou statut…")
        ed_q.textChanged.connect(self._refresh_all)
        flt.addWidget(QLabel("Type :"))
        flt.addWidget(cb_t)
        flt.addWidget(QLabel("Statut :"))
        flt.addWidget(cb_st)
        flt.addWidget(ed_q, 1)
        v.addLayout(flt)

        lbl_tot_list = QLabel("Nb docs : 0  ·  Total HT : 0,000 DT  ·  Total TTC : 0,000 DT  ·  Payé : 0,000 DT  ·  Solde : 0,000 DT")
        lbl_tot_list.setStyleSheet(
            f"background: {COLORS.get('bg_card', '#F1F5F9')}; border: 1px solid {COLORS.get('border', '#CBD5E1')}; "
            "border-radius: 6px; padding: 6px 10px; font-weight: 600; font-size: 9pt;"
        )
        if sens == "VENTE":
            self._cb_flt_vte, self._cb_flt_st_vte, self._ed_flt_vte, self._lbl_tot_vte = cb_t, cb_st, ed_q, lbl_tot_list
        else:
            self._cb_flt_ach, self._cb_flt_st_ach, self._ed_flt_ach, self._lbl_tot_ach = cb_t, cb_st, ed_q, lbl_tot_list

        tbl = QTableWidget(0, 10)
        tbl.setHorizontalHeaderLabels(["Type", "Numéro", "Date", "Magasin", "Tiers", "Statut", "Total HT", "Total TTC", "Payé", "DGI"])
        tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tbl.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tbl.verticalHeader().setVisible(False)
        tbl.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        tbl.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        tbl.customContextMenuRequested.connect(lambda pos, s=sens, t=tbl: self._show_doc_context_menu(s, t, pos))
        apply_table_theme(tbl)
        v.addWidget(tbl, 1)
        v.addWidget(lbl_tot_list)
        return tbl, w

    def _show_doc_context_menu(self, sens: str, tbl: QTableWidget, pos):
        """Menu contextuel clic droit façon Sage 100 sur la liste des documents commerciaux."""
        from PySide6.QtWidgets import QMenu
        if tbl.currentRow() < 0:
            return
        m = QMenu(self)
        m.addAction("✏️ Modifier (Brouillard)", lambda: self._edit_doc(sens))
        m.addAction("✅ Valider", lambda: self._validate_doc(sens))
        m.addAction("➡️ Transformer…", lambda: self._transform_doc(sens))
        m.addAction("📑 Facturer Multi-Bons", lambda: self._facturer_multi(sens))
        m.addSeparator()
        m.addAction("💳 Régler…", lambda: self._regler_doc(sens))
        m.addAction("💰 Détail Paiements", lambda: self._show_doc_reglements(sens))
        m.addAction("🔗 Documents liés", lambda: self._show_doc_lies(sens))
        m.addAction("📜 Historique des opérations", lambda: self._show_doc_historique(sens))
        m.addAction("📎 Pièces jointes", lambda: self._show_doc_pieces_jointes(sens))
        if sens == "VENTE":
            m.addSeparator()
            m.addAction("🏭 Lancer OF depuis BC", self._lancer_of_depuis_bc)
            m.addAction("🔓 Dérogation Production / Livraison", self._demander_derogation_prod)
            m.addAction("📝 Demande Modif BC (Production)", self._demander_modif_bc_prod)
        m.addSeparator()
        m.addAction("📄 Imprimer PDF…", lambda: self._export_doc_pdf(sens))
        m.addAction("🗑️ Supprimer (Brouillard)", lambda: self._delete_doc(sens))
        m.exec(tbl.viewport().mapToGlobal(pos))

    def _on_exercice_changed(self, val: int):
        self.exercice = val
        self._refresh_all()

    def _refresh_all(self):
        if not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import Article, DocumentCommercial, OrdreFabrication, ReglementCommercial

            ensure_default_depot(session, self.societe_id)
            session.commit()

            # 1. Documents Ventes & Achats
            from models import DepotStock as _DS_HDR
            _dep_codes_doc = {
                int(dp.id): str(dp.code)
                for dp in session.query(_DS_HDR).filter_by(societe_id=self.societe_id).all()
            }
            ca_tot = ach_tot = 0.0
            for sens, tbl, id_map, cb_flt, cb_st_flt, ed_flt, lbl_tot in (
                ("VENTE", self._tbl_vte, self._vte_ids, getattr(self, "_cb_flt_vte", None), getattr(self, "_cb_flt_st_vte", None), getattr(self, "_ed_flt_vte", None), getattr(self, "_lbl_tot_vte", None)),
                ("ACHAT", self._tbl_ach, self._ach_ids, getattr(self, "_cb_flt_ach", None), getattr(self, "_cb_flt_st_ach", None), getattr(self, "_ed_flt_ach", None), getattr(self, "_lbl_tot_ach", None)),
            ):
                tbl.setRowCount(0)
                id_map.clear()
                flt_type = str(cb_flt.currentData() or "") if cb_flt is not None else ""
                flt_st = str(cb_st_flt.currentData() or "") if cb_st_flt is not None else ""
                flt_txt = ed_flt.text().strip().lower() if ed_flt is not None else ""
                docs: list[Any] = (
                    session.query(DocumentCommercial)
                    .filter_by(societe_id=self.societe_id, sens=sens, exercice=self.exercice)
                    .order_by(DocumentCommercial.date_doc.desc(), DocumentCommercial.id.desc())
                    .all()
                )
                sum_ht = sum_ttc = sum_paye = 0.0
                nb_vis = 0
                for d in docs:
                    if str(d.type_doc) == "FACTURE" and str(d.statut) == "VALIDE":
                        if sens == "VENTE":
                            ca_tot = round(ca_tot + float(d.total_ttc or 0.0), 3)
                        else:
                            ach_tot = round(ach_tot + float(d.total_ttc or 0.0), 3)
                    if flt_type and str(d.type_doc) != flt_type:
                        continue
                    if flt_st and str(d.statut or "").upper() != flt_st:
                        continue
                    mag_c = _dep_codes_doc.get(int(d.depot_id), "—") if d.depot_id is not None else "—"
                    if flt_txt and flt_txt not in f"{d.numero} {d.tiers_nom} {d.statut} {mag_c}".lower():
                        continue
                    r = tbl.rowCount()
                    tbl.insertRow(r)
                    id_map[r] = int(d.id)
                    nb_vis += 1
                    sum_ht = round(sum_ht + float(d.total_ht or 0.0), 3)
                    sum_ttc = round(sum_ttc + float(d.total_ttc or 0.0), 3)
                    sum_paye = round(sum_paye + float(d.montant_paye or 0.0), 3)
                    dgi_ok = "✅" if (d.facture_vente_id or d.facture_achat_id) else "—"
                    _st_colors = {
                        "VALIDE": "#059669",
                        "TRANSFORME": "#0D9488",
                        "PARTIEL": "#D97706",
                        "BROUILLON": "#2563EB",
                        "RETOURNE": "#7C3AED",
                        "ANNULE": "#DC2626",
                    }
                    for ci, val in enumerate((
                        str(d.type_doc), str(d.numero), str(d.date_doc), mag_c, str(d.tiers_nom), str(d.statut),
                        _fmt_dt(d.total_ht), _fmt_dt(d.total_ttc), _fmt_dt(d.montant_paye), dgi_ok,
                    )):
                        it = QTableWidgetItem(val)
                        if ci in (6, 7, 8):
                            it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                        elif ci == 5:
                            col_st = _st_colors.get(val.upper())
                            if col_st:
                                it.setForeground(QColor(col_st))
                                f_st = it.font()
                                f_st.setBold(True)
                                it.setFont(f_st)
                        tbl.setItem(r, ci, it)
                if lbl_tot is not None:
                    solde_l = round(max(0.0, sum_ttc - sum_paye), 3)
                    lbl_tot.setText(
                        f"Nb docs : {nb_vis}  ·  Total HT : {_fmt_dt(sum_ht)} DT  ·  "
                        f"Total TTC : {_fmt_dt(sum_ttc)} DT  ·  Payé : {_fmt_dt(sum_paye)} DT  ·  "
                        f"Solde : {_fmt_dt(solde_l)} DT"
                    )

            # 2. Articles & Stocks (Global ou par Magasin/Dépôt — Réel & Virtuel)
            from models import DepotStock, FamilleArticle
            # Mettre à jour le sélecteur de magasin/dépôt sans déclencher de boucle
            cur_dep_sel = self._cb_flt_depot.currentData() if hasattr(self, "_cb_flt_depot") else None
            if hasattr(self, "_cb_flt_depot"):
                self._cb_flt_depot.blockSignals(True)
                self._cb_flt_depot.clear()
                self._cb_flt_depot.addItem("🌐 Global (Tous magasins)", userData=None)
                for dep_r in session.query(DepotStock).filter_by(societe_id=self.societe_id, actif=True).order_by(DepotStock.id).all():
                    self._cb_flt_depot.addItem(f"🏢 {dep_r.code} — {dep_r.nom}", userData=int(dep_r.id))
                if cur_dep_sel is not None:
                    idx_d = self._cb_flt_depot.findData(int(cur_dep_sel))
                    if idx_d >= 0:
                        self._cb_flt_depot.setCurrentIndex(idx_d)
                self._cb_flt_depot.blockSignals(False)
            selected_depot_id: Optional[int] = int(cur_dep_sel) if cur_dep_sel is not None else None

            fams_by_id = {
                int(f.id): str(f.nom)
                for f in session.query(FamilleArticle).filter_by(societe_id=self.societe_id).all()
            }
            self._tbl_art.setRowCount(0)
            self._art_ids.clear()
            arts: list[Any] = (
                session.query(Article)
                .filter_by(societe_id=self.societe_id, actif=True)
                .order_by(Article.reference)
                .all()
            )
            art_map = {int(a.id): a for a in arts}
            tot_val_stk = 0.0
            flt_at = str(self._cb_flt_art_type.currentData() or "") if hasattr(self, "_cb_flt_art_type") else ""
            flt_aq = self._ed_flt_art.text().strip().lower() if hasattr(self, "_ed_flt_art") else ""
            for a in arts:
                stk = get_stock_article_global(session, self.societe_id, int(a.id), depot_id=selected_depot_id)
                tot_val_stk = round(tot_val_stk + stk["valeur_stock"], 3)
                fam_lbl = fams_by_id.get(int(a.famille_id), "") if a.famille_id is not None else ""
                sfam_lbl = fams_by_id.get(int(a.sous_famille_id), "") if a.sous_famille_id is not None else ""
                grp_lbl = f"{fam_lbl} › {sfam_lbl}" if (fam_lbl and sfam_lbl) else (fam_lbl or sfam_lbl or str(a.categorie or "—"))
                if flt_at and str(a.type_article) != flt_at:
                    continue
                if flt_aq and flt_aq not in f"{a.reference} {a.designation} {grp_lbl} {a.marque or ''}".lower():
                    continue
                r = self._tbl_art.rowCount()
                self._tbl_art.insertRow(r)
                self._art_ids[r] = int(a.id)
                for ci, val in enumerate((
                    str(a.reference), str(a.designation), grp_lbl, str(a.type_article),
                    _fmt_dt(a.prix_vente_ht),
                    f"{stk['stock_reel']:g}", f"{stk['stock_reserve']:g}",
                    f"{stk['stock_en_commande']:g}", f"{stk['stock_virtuel']:g}",
                    _fmt_dt(stk["cump"]), _fmt_dt(stk["valeur_stock"]),
                )):
                    it = QTableWidgetItem(val)
                    if ci >= 4:
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl_art.setItem(r, ci, it)

            # 3. Ordres de Fabrication
            self._tbl_of.setRowCount(0)
            self._of_ids.clear()
            ofs: list[Any] = (
                session.query(OrdreFabrication)
                .filter_by(societe_id=self.societe_id)
                .order_by(OrdreFabrication.id.desc())
                .all()
            )
            nb_of_actifs = 0
            for o in ofs:
                if str(o.statut) not in ("TERMINE", "ANNULE"):
                    nb_of_actifs += 1
                pf = art_map.get(int(o.article_pf_id))
                pf_lbl = f"{pf.reference} — {pf.designation}" if pf else f"Article #{o.article_pf_id}"
                r = self._tbl_of.rowCount()
                self._tbl_of.insertRow(r)
                self._of_ids[r] = int(o.id)
                for ci, val in enumerate((
                    str(o.numero), str(o.date_lancement), pf_lbl, str(o.statut),
                    f"{float(o.quantite_prevue or 0.0):g}", f"{float(o.quantite_produite or 0.0):g}",
                    _fmt_dt(o.cout_matieres), _fmt_dt(o.cout_unitaire_revient),
                )):
                    it = QTableWidgetItem(val)
                    if ci >= 4:
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl_of.setItem(r, ci, it)

            # 3b. Demandes d'autorisation de modification BC (Commercial -> Production)
            self._tbl_dmbc.setRowCount(0)
            self._dmbc_ids.clear()
            from models import DemandeModificationBC
            dmbcs: list[Any] = (
                session.query(DemandeModificationBC)
                .filter_by(societe_id=self.societe_id)
                .order_by(DemandeModificationBC.id.desc())
                .all()
            )
            bc_ids_dm = {int(dm.bc_document_id) for dm in dmbcs}
            bc_num_map: dict[int, str] = (
                {
                    int(d.id): str(d.numero)
                    for d in session.query(DocumentCommercial)
                    .filter(DocumentCommercial.societe_id == self.societe_id, DocumentCommercial.id.in_(bc_ids_dm))
                    .all()
                }
                if bc_ids_dm
                else {}
            )
            nb_dmbc_attente = 0
            for dm in dmbcs:
                if str(dm.statut or "") == "EN_ATTENTE_PRODUCTION":
                    nb_dmbc_attente += 1
                r = self._tbl_dmbc.rowCount()
                self._tbl_dmbc.insertRow(r)
                self._dmbc_ids[r] = int(dm.id)
                bc_num = bc_num_map.get(int(dm.bc_document_id), f"BC #{dm.bc_document_id}")
                dec_txt = (
                    f"{dm.valide_par_production or ''} — {dm.commentaire_production or ''}".strip(" —")
                    if dm.date_decision
                    else "En attente"
                )
                for ci, val in enumerate((
                    f"DMBC-{int(dm.id):04d}",
                    str(dm.date_demande),
                    bc_num,
                    str(dm.demandeur_nom or ""),
                    str(dm.motif_modification or ""),
                    str(dm.statut or ""),
                    dec_txt,
                )):
                    self._tbl_dmbc.setItem(r, ci, QTableWidgetItem(val))

            # 3c. Dérogations Lancement Production (Acompte insuffisant — Double Visa Commercial + Financier)
            self._tbl_derog.setRowCount(0)
            self._derog_ids.clear()
            from models import DemandeDerogationProduction
            derogs: list[Any] = (
                session.query(DemandeDerogationProduction)
                .filter_by(societe_id=self.societe_id)
                .order_by(DemandeDerogationProduction.id.desc())
                .all()
            )
            bc_ids_dg = {int(dd.bc_document_id) for dd in derogs}
            bc_num_dg_map: dict[int, str] = (
                {
                    int(d.id): str(d.numero)
                    for d in session.query(DocumentCommercial)
                    .filter(DocumentCommercial.societe_id == self.societe_id, DocumentCommercial.id.in_(bc_ids_dg))
                    .all()
                }
                if bc_ids_dg
                else {}
            )
            nb_derog_attente = 0
            for dd in derogs:
                if str(dd.statut_global or "") == "EN_ATTENTE":
                    nb_derog_attente += 1
                r = self._tbl_derog.rowCount()
                self._tbl_derog.insertRow(r)
                self._derog_ids[r] = int(dd.id)
                bc_n = bc_num_dg_map.get(int(dd.bc_document_id), f"BC #{dd.bc_document_id}")
                v_comm = f"{dd.accord_commercial_statut}" + (f" ({dd.accord_commercial_par})" if dd.accord_commercial_par else "")
                v_fin = f"{dd.accord_financier_statut}" + (f" ({dd.accord_financier_par})" if dd.accord_financier_par else "")
                td_lbl = "🚚 Livr." if str(getattr(dd, "type_derogation", "") or "").upper() == "LIVRAISON_AVANT_PAIEMENT" else "🏭 Prod."
                for ci, val in enumerate((
                    f"DEROG-{int(dd.id):04d} · {td_lbl}",
                    bc_n,
                    f"{float(dd.pct_paye or 0.0):.1f}% / {float(dd.pct_requis or 0.0):.1f}%",
                    str(dd.demandeur_nom or ""),
                    str(dd.motif or ""),
                    v_comm,
                    v_fin,
                    str(dd.statut_global or ""),
                )):
                    self._tbl_derog.setItem(r, ci, QTableWidgetItem(val))

            # Badge de notification sur le bouton latéral Production & OF
            tot_prod_notif = nb_dmbc_attente + nb_derog_attente
            for _pidx, nav_b in getattr(self, "_nav_buttons", []):
                if "Production & OF" in nav_b.text():
                    nav_b.setText(
                        f"🏭 Production & OF ({tot_prod_notif})"
                        if tot_prod_notif > 0
                        else "🏭 Production & OF"
                    )
                    break

            # 4. Besoins MRP
            self._tbl_mrp.setRowCount(0)
            besoins = analyser_besoins_approvisionnement(session, self.societe_id)
            for p in besoins["a_produire"]:
                r = self._tbl_mrp.rowCount()
                self._tbl_mrp.insertRow(r)
                det = f"MP manquantes : {len(p['mp_manquantes'])}" if p["mp_manquantes"] else "MP disponibles"
                for ci, val in enumerate(("🏭 Lancer OF (Production)", p["reference"], p["designation"], f"{p['quantite_a_produire']:g} {p['unite']}", det)):
                    self._tbl_mrp.setItem(r, ci, QTableWidgetItem(val))
            for a in besoins["a_acheter"]:
                r = self._tbl_mrp.rowCount()
                self._tbl_mrp.insertRow(r)
                for ci, val in enumerate(("📥 Créer BC Fournisseur", a["reference"], a["designation"], f"{a['quantite_a_commander']:g} {a['unite']}", ", ".join(a["origines"]))):
                    self._tbl_mrp.setItem(r, ci, QTableWidgetItem(val))

            # 5. Règlements
            self._tbl_reg.setRowCount(0)
            regs: list[Any] = (
                session.query(ReglementCommercial)
                .filter_by(societe_id=self.societe_id)
                .order_by(ReglementCommercial.date_reglement.desc(), ReglementCommercial.id.desc())
                .all()
            )
            for rg in regs:
                r = self._tbl_reg.rowCount()
                self._tbl_reg.insertRow(r)
                for ci, val in enumerate((
                    str(rg.date_reglement), str(rg.sens), str(rg.tiers_nom or ""), str(rg.mode_paiement),
                    str(rg.reference or "—"), _fmt_dt(rg.montant_brut), _fmt_dt(rg.montant_rs), _fmt_dt(rg.montant_net),
                )):
                    it = QTableWidgetItem(val)
                    if ci >= 5:
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl_reg.setItem(r, ci, it)

            self._kpi_ca.setText(f"{_fmt_dt(ca_tot)} D")
            self._kpi_ach.setText(f"{_fmt_dt(ach_tot)} D")
            self._kpi_stk.setText(f"{_fmt_dt(tot_val_stk)} D")
            nb_rup = len(besoins["a_acheter"]) + len(besoins["a_produire"])
            self._kpi_of.setText(f"{nb_of_actifs} / {nb_rup}")

            # 6. Liquidité par magasin & File de validation Direction Financière
            from caisse_liquidite_engine import calculer_tableau_liquidite
            from models import CaissePoste, DepotStock, SessionCaisse

            liq = calculer_tableau_liquidite(session, self.societe_id)
            self._tbl_liq_mag.setRowCount(0)
            self._mag_dep_ids.clear()
            for m in liq["par_magasin"]:
                r = self._tbl_liq_mag.rowCount()
                self._tbl_liq_mag.insertRow(r)
                self._mag_dep_ids[r] = int(m["depot_id"])
                for ci, val in enumerate((
                    f"{m['depot_code']} — {m['depot_nom']}",
                    _fmt_dt(m["solde_caisse_principale"]),
                    str(m["nb_caisses_pos"]),
                    _fmt_dt(m["solde_caisses_pos"]),
                    f"{_fmt_dt(m['montant_attente_df'])} ({m['nb_sessions_attente_df']})",
                    _fmt_dt(m["liquidite_totale_magasin"]),
                )):
                    it = QTableWidgetItem(val)
                    if ci >= 1:
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl_liq_mag.setItem(r, ci, it)

            dep_names = {int(d.id): str(d.nom) for d in session.query(DepotStock).filter_by(societe_id=self.societe_id).all()}

            # Bons de Transfert Inter-Magasins
            from models import BonTransfert
            self._tbl_bt.setRowCount(0)
            self._bt_ids.clear()
            bons_tr: list[Any] = (
                session.query(BonTransfert)
                .options(joinedload(BonTransfert.lignes))
                .filter_by(societe_id=self.societe_id, exercice=self.exercice)
                .order_by(BonTransfert.date_transfert.desc(), BonTransfert.id.desc())
                .all()
            )
            for bt in bons_tr:
                r = self._tbl_bt.rowCount()
                self._tbl_bt.insertRow(r)
                self._bt_ids[r] = int(bt.id)
                tr_lbl = " · ".join(x for x in (bt.transporteur, bt.immatriculation) if x) or "—"
                for ci, val in enumerate((
                    str(bt.numero),
                    str(bt.date_transfert),
                    dep_names.get(int(bt.depot_source_id), f"Dépôt #{bt.depot_source_id}"),
                    dep_names.get(int(bt.depot_dest_id), f"Dépôt #{bt.depot_dest_id}"),
                    tr_lbl,
                    str(len(bt.lignes or [])),
                    _fmt_dt(bt.valeur_totale),
                    str(bt.statut),
                )):
                    it = QTableWidgetItem(val)
                    if ci in (5, 6):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl_bt.setItem(r, ci, it)

            # Listes de Prix & Promotions
            from models import ListePrix, PromotionCommerciale
            self._tbl_lp.setRowCount(0)
            self._lp_ids.clear()
            for lp in session.query(ListePrix).options(joinedload(ListePrix.lignes)).filter_by(societe_id=self.societe_id).order_by(ListePrix.priorite.desc(), ListePrix.id.desc()).all():
                r = self._tbl_lp.rowCount()
                self._tbl_lp.insertRow(r)
                self._lp_ids[r] = int(lp.id)
                val_p = f"{lp.date_debut or '∞'} → {lp.date_fin or '∞'}"
                for ci, val in enumerate((
                    str(lp.code), str(lp.nom), str(lp.type_tarif), str(lp.priorite),
                    val_p, f"{float(lp.remise_globale_pct or 0.0):g} %", str(len(lp.lignes or [])),
                    "✅ Oui" if lp.actif else "⛔ Non",
                )):
                    it = QTableWidgetItem(val)
                    if ci in (3, 5, 6):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl_lp.setItem(r, ci, it)

            self._tbl_pr.setRowCount(0)
            self._pr_ids.clear()
            today_s = date.today().isoformat()
            for pr in session.query(PromotionCommerciale).filter_by(societe_id=self.societe_id).order_by(PromotionCommerciale.date_fin.desc(), PromotionCommerciale.id.desc()).all():
                r = self._tbl_pr.rowCount()
                self._tbl_pr.insertRow(r)
                self._pr_ids[r] = int(pr.id)
                if not pr.actif:
                    st_p = "⛔ Inactive"
                elif today_s < str(pr.date_debut):
                    st_p = "🕒 Planifiée"
                elif today_s > str(pr.date_fin):
                    st_p = "❌ Expirée"
                else:
                    st_p = "✅ En cours"
                v_lbl = f"-{float(pr.valeur):g} %" if pr.type_promo == TYPE_PROMO_REMISE_PCT else (
                    f"-{_fmt_dt(pr.valeur)} DT" if pr.type_promo == TYPE_PROMO_REMISE_MONTANT else f"{_fmt_dt(pr.valeur)} DT"
                )
                for ci, val in enumerate((
                    str(pr.code), str(pr.nom), f"{pr.date_debut} → {pr.date_fin}", str(pr.type_promo),
                    v_lbl, f"{float(pr.quantite_min or 1.0):g}", "Oui" if pr.cumulable else "Non", st_p,
                )):
                    it = QTableWidgetItem(val)
                    if ci in (4, 5):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl_pr.setItem(r, ci, it)

            # Commerciaux & Commissions
            from models import CommercialVendeur
            self._tbl_cm.setRowCount(0)
            self._cm_ids.clear()
            d_cm_deb = self._dt_cm_deb.date().toString("yyyy-MM-dd")
            d_cm_fin = self._dt_cm_fin.date().toString("yyyy-MM-dd")
            comm_calc = calculer_commissions_periode(session, self.societe_id, d_cm_deb, d_cm_fin)
            cm_objs = {int(c.id): c for c in session.query(CommercialVendeur).filter_by(societe_id=self.societe_id).all()}
            for c_row in comm_calc["commerciaux"]:
                r = self._tbl_cm.rowCount()
                self._tbl_cm.insertRow(r)
                self._cm_ids[r] = int(c_row["commercial_id"])
                c_obj = cm_objs.get(int(c_row["commercial_id"]))
                tx_def = f"{float(c_obj.taux_commission_defaut or 0.0):g} %" if c_obj else "0 %"
                if c_obj and not c_obj.actif:
                    tx_def += " (Inactif)"
                mag_lbl = dep_names.get(int(c_obj.depot_id), "🌐 Tous") if (c_obj and c_obj.depot_id is not None) else "🌐 Tous"
                att_s = f"{c_row['atteinte_pct']:.1f} %" if c_row["objectif_ht"] > 0 else "—"
                for ci, val in enumerate((
                    c_row["code"], c_row["nom"], mag_lbl, f"{c_row['base_calcul']} / {c_row['declenchement']}",
                    tx_def, str(c_row["nb_docs"]), _fmt_dt(c_row["ca_ht"]),
                    _fmt_dt(c_row["marge_ht"]), att_s, _fmt_dt(c_row["commission_totale"]),
                )):
                    it = QTableWidgetItem(val)
                    if ci >= 5:
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl_cm.setItem(r, ci, it)

            # Remises en Banque (Bordereaux Chèques & Traites)
            from models import RemiseBanque
            self._tbl_rb.setRowCount(0)
            self._rb_ids.clear()
            rems_bq: list[Any] = (
                session.query(RemiseBanque)
                .options(joinedload(RemiseBanque.lignes))
                .filter_by(societe_id=self.societe_id, exercice=self.exercice)
                .order_by(RemiseBanque.date_remise.desc(), RemiseBanque.id.desc())
                .all()
            )
            for rb in rems_bq:
                r = self._tbl_rb.rowCount()
                self._tbl_rb.insertRow(r)
                self._rb_ids[r] = int(rb.id)
                frais_tot = float(rb.frais_bancaires or 0.0) + float(rb.agios_escompte or 0.0) + float(rb.tva_frais or 0.0)
                for ci, val in enumerate((
                    str(rb.numero), str(rb.date_remise), str(rb.type_remise), str(rb.banque_nom),
                    str(len(rb.lignes or [])), _fmt_dt(rb.montant_brut), _fmt_dt(frais_tot),
                    _fmt_dt(rb.montant_net), str(rb.statut),
                )):
                    it = QTableWidgetItem(val)
                    if ci in (4, 5, 6, 7):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl_rb.setItem(r, ci, it)

            caisse_names = {int(c.id): str(c.code) for c in session.query(CaissePoste).filter_by(societe_id=self.societe_id).all()}
            self._tbl_df.setRowCount(0)
            self._sc_ids.clear()
            sessions_c: list[Any] = (
                session.query(SessionCaisse)
                .filter_by(societe_id=self.societe_id)
                .order_by(SessionCaisse.id.desc())
                .all()
            )
            for sc in sessions_c:
                r = self._tbl_df.rowCount()
                self._tbl_df.insertRow(r)
                self._sc_ids[r] = int(sc.id)
                dest_lbl = "🏦 Banque directe" if str(sc.destination_versement) == "BANQUE_DIRECTE" else "🏢 Caisse Principale"
                if sc.banque_nom:
                    dest_lbl += f" ({sc.banque_nom})"
                for ci, val in enumerate((
                    str(sc.date_cloture_caissier or sc.date_ouverture)[:16],
                    dep_names.get(int(sc.depot_id), f"Dépôt #{sc.depot_id}"),
                    caisse_names.get(int(sc.caisse_id), f"Caisse #{sc.caisse_id}"),
                    str(sc.caissier or ""),
                    dest_lbl,
                    _fmt_dt(sc.solde_theorique_especes),
                    _fmt_dt(sc.montant_compte_especes),
                    _fmt_dt(sc.ecart_caisse),
                    str(sc.statut),
                )):
                    it = QTableWidgetItem(val)
                    if ci in (5, 6, 7):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl_df.setItem(r, ci, it)
        finally:
            session.close()

    def _fetch_tiers_and_articles(self) -> tuple[list[tuple[int, str, str]], list[dict[str, Any]]]:
        tiers_l: list[tuple[int, str, str]] = []
        arts_l: list[dict[str, Any]] = []
        if not self.societe_id or not self.db_manager:
            return tiers_l, arts_l
        session = self.db_manager.get_session()
        if not session:
            return tiers_l, arts_l
        try:
            from models import Article, Tiers

            for t in session.query(Tiers).order_by(Tiers.nom).all():
                tiers_l.append((int(t.id), str(getattr(t, "nom", None) or ""), str(getattr(t, "identifiant_fiscal", None) or "")))
            for a in session.query(Article).filter_by(societe_id=self.societe_id, actif=True).order_by(Article.reference).all():
                arts_l.append({
                    "id": int(a.id), "reference": str(a.reference), "designation": str(a.designation),
                    "unite": str(a.unite), "type_article": str(a.type_article),
                    "prix_achat_ht": float(a.prix_achat_ht or 0.0), "prix_vente_ht": float(a.prix_vente_ht or 0.0),
                    "taux_tva": float(a.taux_tva or 19.0), "soumis_fodec": bool(a.soumis_fodec),
                })
        finally:
            session.close()
        return tiers_l, arts_l

    def _selected_doc_id(self, sens: str) -> Optional[int]:
        tbl, id_map = (self._tbl_vte, self._vte_ids) if sens == "VENTE" else (self._tbl_ach, self._ach_ids)
        r = tbl.currentRow()
        return id_map.get(r) if r >= 0 else None

    @Slot()
    def _new_doc(self, sens: str):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        tiers_l, arts_l = self._fetch_tiers_and_articles()
        dlg = _DocumentEditDialog(self, sens, tiers_l, arts_l, db_manager=self.db_manager, societe_id=self.societe_id)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.payload:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            p = dlg.payload
            creer_document_commercial(
                session, self.societe_id, sens, p["type_doc"], p["date_doc"],
                p["tiers_id"], p["tiers_nom"], p["lignes"],
                depot_id=p.get("depot_id"),
                commercial_id=p.get("commercial_id"),
                date_livraison_souhaitee=p.get("date_livraison_souhaitee"),
                date_livraison_planifiee=p.get("date_livraison_planifiee"),
                date_livraison_effective=p.get("date_livraison_effective"),
                chauffeur_nom=p.get("chauffeur_nom", ""),
                camion_immatriculation=p.get("camion_immatriculation", ""),
                adresse_livraison=p.get("adresse_livraison", ""),
                regime_tva=p["regime_tva"], timbre=p["timbre"], tiers_mf=p["tiers_mf"],
                suspension_tiers_id=p.get("suspension_tiers_id"),
                num_autorisation_suspension=p.get("num_autorisation_suspension", ""),
                date_autorisation_suspension=p.get("date_autorisation_suspension", ""),
                date_expiration_suspension=p.get("date_expiration_suspension", ""),
                suspend_tva=p.get("suspend_tva"),
                suspend_fodec=p.get("suspend_fodec"),
            )
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Erreur création", err)
        else:
            self._refresh_all()

    @Slot()
    def _edit_doc(self, sens: str):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        did = self._selected_doc_id(sens)
        if did is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        init_d: Optional[dict[str, Any]] = None
        try:
            from models import DocumentCommercial
            d: Any = session.query(DocumentCommercial).options(joinedload(DocumentCommercial.lignes)).filter_by(id=did, societe_id=self.societe_id).first()
            if d is None:
                return
            if str(d.statut).upper() != "BROUILLON":
                styled_warning(self, "Document verrouillé", f"Le document « {d.numero} » est {d.statut} et ne peut plus être modifié. Créez un Avoir si c'est une facture.")
                return
            init_d = {
                "type_doc": str(d.type_doc), "date_doc": str(d.date_doc), "tiers_nom": str(d.tiers_nom),
                "depot_id": d.depot_id, "commercial_id": getattr(d, "commercial_id", None),
                "date_livraison_souhaitee": getattr(d, "date_livraison_souhaitee", None),
                "date_livraison_planifiee": getattr(d, "date_livraison_planifiee", None),
                "date_livraison_effective": getattr(d, "date_livraison_effective", None),
                "chauffeur_nom": getattr(d, "chauffeur_nom", None),
                "camion_immatriculation": getattr(d, "camion_immatriculation", None),
                "adresse_livraison": getattr(d, "adresse_livraison", None),
                "regime_tva": str(d.regime_tva), "timbre": float(d.timbre or 0.0),
                "lignes": [
                    {
                        "article_id": lg.article_id, "designation": str(lg.designation),
                        "quantite": float(lg.quantite), "prix_unitaire_ht": float(lg.prix_unitaire_ht),
                        "remise_pct": float(lg.remise_pct), "taux_tva": float(lg.taux_tva),
                        "pieces_jointes_json": getattr(lg, "pieces_jointes_json", None),
                    }
                    for lg in (d.lignes or [])
                ],
            }
        finally:
            session.close()
        if not init_d:
            return
        tiers_l, arts_l = self._fetch_tiers_and_articles()
        dlg = _DocumentEditDialog(self, sens, tiers_l, arts_l, initial=init_d, db_manager=self.db_manager, societe_id=self.societe_id)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.payload:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            p = dlg.payload
            modifier_document_brouillon(
                session, self.societe_id, did, p["lignes"],
                date_doc=p["date_doc"], tiers_id=p["tiers_id"], tiers_nom=p["tiers_nom"],
                depot_id=p.get("depot_id"), commercial_id=p.get("commercial_id"),
                date_livraison_souhaitee=p.get("date_livraison_souhaitee"),
                date_livraison_planifiee=p.get("date_livraison_planifiee"),
                date_livraison_effective=p.get("date_livraison_effective"),
                chauffeur_nom=p.get("chauffeur_nom"),
                camion_immatriculation=p.get("camion_immatriculation"),
                adresse_livraison=p.get("adresse_livraison"),
                regime_tva=p["regime_tva"], timbre=p["timbre"],
            )
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Modification refusée", err)
        else:
            self._refresh_all()

    @Slot()
    def _validate_doc(self, sens: str):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        did = self._selected_doc_id(sens)
        if did is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        num_val = ""
        try:
            from models import DocumentCommercial
            d0: Any = session.query(DocumentCommercial).filter_by(id=did, societe_id=self.societe_id).first()
            if d0 is not None and sens == "VENTE" and str(d0.type_doc) in ("BC", "BL"):
                enc = verifier_encours_et_recouvrement_client(session, self.societe_id, d0.tiers_id, str(d0.tiers_nom or ""))
                if enc["nb_dossiers_recouvrement"] > 0:
                    if not styled_question(
                        self, "⚠️ Alerte Recouvrement Client",
                        f"Ce client a {enc['nb_dossiers_recouvrement']} dossier(s) ouvert(s) en Recouvrement "
                        f"et {_fmt_dt(enc['encours_impaye'])} DT d'impayés.\nContinuer la validation ?",
                    ):
                        return
            d = valider_document_commercial(session, self.societe_id, did, allow_negative_stock=False)
            num_val = str(d.numero)
            sync_of_res = getattr(d, "_sync_of_result", None)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
            sync_of_res = None
        finally:
            session.close()
        if err:
            if sens == "VENTE" and "paiement intégral requis" in err.lower():
                if styled_question(
                    self,
                    "Paiement intégral requis — Dérogation Livraison 🔒",
                    f"{err}\n\nVoulez-vous créer une Demande de Dérogation Livraison (Double Visa Commercial + Direction Financière) maintenant ?",
                ):
                    self._demander_derogation_prod(force_type="LIVRAISON_AVANT_PAIEMENT")
            else:
                styled_warning(self, "Validation impossible", err)
        else:
            self._refresh_all()
            msg_val = f"Document « {num_val} » validé (stock & déclaration DGI mis à jour)."
            if isinstance(sync_of_res, dict):
                parts: list[str] = []
                if sync_of_res.get("ofs_mis_a_jour"):
                    parts.append(f"• OF mis à jour : {', '.join(sync_of_res['ofs_mis_a_jour'])}")
                if sync_of_res.get("ofs_crees"):
                    parts.append(f"• Nouveaux OF créés : {', '.join(sync_of_res['ofs_crees'])}")
                if sync_of_res.get("ofs_annules"):
                    parts.append(f"• OF annulés : {', '.join(sync_of_res['ofs_annules'])}")
                if sync_of_res.get("alertes"):
                    parts.append("⚠️ Alertes atelier :\n" + "\n".join(sync_of_res["alertes"]))
                if parts:
                    msg_val += "\n\n🏭 Synchronisation automatique des OF :\n" + "\n".join(parts)
            styled_info(self, "Document validé ✅", msg_val)

    @Slot()
    def _transform_doc(self, sens: str):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        did = self._selected_doc_id(sens)
        if did is None:
            return
        opts = ["BC", "BL", "RETOUR", "FACTURE", "AVOIR"] if sens == "VENTE" else ["BC", "BR", "FACTURE", "AVOIR"]
        tgt, ok = QInputDialog.getItem(self, "Transformer le document", "Créer un document de type :", opts, 0, False)
        if not ok or not tgt:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        new_num = ""
        try:
            nd = transformer_document(session, self.societe_id, did, tgt)
            new_num = str(nd.numero)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Transformation impossible", err)
        else:
            self._refresh_all()
            styled_info(self, "Document créé ✅", f"Nouveau document brouillon créé : {new_num}")

    @Slot()
    def _facturer_multi(self, sens: str):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        tbl, id_map = (self._tbl_vte, self._vte_ids) if sens == "VENTE" else (self._tbl_ach, self._ach_ids)
        rows = sorted({idx.row() for idx in tbl.selectedIndexes()})
        ids = [id_map[r] for r in rows if r in id_map]
        if len(ids) < 2:
            styled_warning(self, "Sélection multiple requise", "Sélectionnez au moins 2 BL (ou 2 BR) validés d'un même tiers.")
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        num_f = ""
        try:
            fac = facturer_multi_bons(session, self.societe_id, ids)
            num_f = str(fac.numero)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Facturation groupée impossible", err)
        else:
            self._refresh_all()
            styled_info(self, "Facture groupée créée ✅", f"Facture brouillon {num_f} créée sans double déstockage.")

    @Slot()
    def _regler_doc(self, sens: str):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        did = self._selected_doc_id(sens)
        if did is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        doc_info: Optional[tuple[float, Optional[int], str, str]] = None
        try:
            from models import DocumentCommercial
            d: Any = session.query(DocumentCommercial).filter_by(id=did, societe_id=self.societe_id).first()
            if d is None or str(d.type_doc) != "FACTURE" or str(d.statut) != "VALIDE":
                styled_warning(self, "Facture validée requise", "Sélectionnez une Facture validée à régler.")
                return
            reste = round(max(0.0, float(d.total_ttc or 0.0) - float(d.montant_paye or 0.0)), 3)
            doc_info = (reste, d.tiers_id, str(d.tiers_nom or ""), str(d.numero))
        finally:
            session.close()
        if not doc_info:
            return
        reste, tid, tnom, dnum = doc_info
        mnt, ok = QInputDialog.getDouble(self, f"Régler {dnum}", "Montant brut à régler (DT) :", reste, 0.001, 99_999_999.0, 3)
        if not ok:
            return
        mode, ok2 = QInputDialog.getItem(self, "Mode de paiement", "Mode :", ["Virement", "Chèque", "Traite", "Espèces"], 0, False)
        if not ok2:
            return
        tx_rs = 0.0
        if sens == "ACHAT":
            tx_rs, ok3 = QInputDialog.getDouble(self, "Retenue à la source (TEJ)", "Taux RS % (0 si aucune) :", 1.0 if mnt >= 1000.0 else 0.0, 0.0, 25.0, 2)
            if not ok3:
                return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            enregistrer_reglement_commercial(
                session, self.societe_id,
                sens="CLIENT" if sens == "VENTE" else "FOURNISSEUR",
                tiers_id=tid, tiers_nom=tnom,
                date_reglement=date.today().isoformat(),
                mode_paiement=mode,
                imputations=[{"document_id": did, "montant": mnt}],
                taux_rs=tx_rs,
                reference=f"REG-{dnum}",
            )
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Erreur règlement", err)
        else:
            self._refresh_all()
            styled_info(self, "Règlement enregistré ✅", "Règlement synchronisé avec Trésorerie, Factures DGI et TEJ.")

    @Slot()
    def _lancer_of_depuis_bc(self):
        if not self.societe_id or not self.db_manager:
            return
        did = self._selected_doc_id("VENTE")
        if did is None:
            styled_warning(self, "BC requis", "Sélectionnez un Bon de Commande Client (BC) validé.")
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        ofs_crees: list[tuple[int, str]] = []
        try:
            res_of = lancer_of_depuis_bon_commande(session, self.societe_id, did)
            session.commit()
            ofs_crees = [(int(o.id), str(o.numero)) for o in (res_of.get("ofs_crees") or [])]
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            if "acompte insuffisant" in err.lower():
                if styled_question(
                    self,
                    "Acompte insuffisant — Dérogation requise 🔒",
                    f"{err}\n\nVoulez-vous créer une Demande de Dérogation (Double Visa Commercial + Direction Financière) maintenant ?",
                ):
                    self._demander_derogation_prod()
            else:
                styled_critical(self, "Lancement OF impossible", err)
            return
        self._refresh_all()
        nums = ", ".join(n for _, n in ofs_crees)
        if styled_question(
            self,
            "Ordre(s) de Fabrication créé(s) 🏭",
            f"{len(ofs_crees)} Ordre(s) de Fabrication généré(s) depuis ce BC :\n{nums}\n\n"
            f"Voulez-vous imprimer la Fiche Atelier PDF maintenant ?",
        ):
            for oid, onum in ofs_crees:
                self._export_of_pdf_by_id(oid, onum)

    def _export_of_pdf_by_id(self, of_id: int, of_num: str):
        if not self.societe_id or not self.db_manager:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, f"Enregistrer Fiche Atelier {of_num}", f"OF_{of_num.replace('/', '-')}.pdf", "PDF (*.pdf)"
        )
        if not path:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            from models import Article, OrdreFabrication, Societe
            soc = session.get(Societe, self.societe_id)
            of: Any = (
                session.query(OrdreFabrication)
                .options(joinedload(OrdreFabrication.lignes))
                .filter_by(id=of_id, societe_id=self.societe_id)
                .first()
            )
            if soc and of:
                pf = session.get(Article, int(of.article_pf_id))
                mp_info = []
                for lgo in (of.lignes or []):
                    mp = session.get(Article, int(lgo.article_mp_id))
                    mp_info.append({
                        "reference": str(mp.reference) if mp else "",
                        "designation": str(mp.designation) if mp else "",
                        "quantite_theorique": lgo.quantite_theorique,
                        "quantite_consommee": lgo.quantite_consommee,
                        "cout_unitaire_cump": lgo.cout_unitaire_cump,
                    })
                generer_ordre_fabrication_pdf(path, soc, of, pf, mp_info)
        except Exception as e:
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Erreur PDF OF", err)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(path)))

    @Slot()
    def _config_seuil_acompte_prod(self):
        if not self.societe_id or not self.db_manager:
            return
        from permissions_manager import can_validate_caisse_direction_financiere
        if not can_validate_caisse_direction_financiere(self._get_current_user()):
            styled_warning(
                self,
                "Autorisation Financière requise (RBAC)",
                "Seul un Administrateur ou la Direction Financière peut modifier le pourcentage d'acompte minimum avant production.",
            )
            return
        session = self.db_manager.get_session()
        if not session:
            return
        cur_pct = 30.0
        cur_ex_liv = True
        try:
            from models import Societe
            soc: Any = session.query(Societe).filter_by(id=self.societe_id).first()
            if soc is not None:
                cur_pct = float(getattr(soc, "pct_acompte_min_production", 30.0) or 0.0)
                cur_ex_liv = bool(getattr(soc, "exiger_paiement_integral_livraison", True))
        finally:
            session.close()
        new_pct, ok = QInputDialog.getDouble(
            self,
            "Seuil Acompte Minimum Production",
            "Pourcentage minimum payé sur le BC avant lancement OF (0 = désactivé) :",
            cur_pct, 0.0, 100.0, 1,
        )
        if not ok:
            return
        choix_liv, ok2 = QInputDialog.getItem(
            self,
            "Règle de Livraison (BL Client)",
            "Bloquer la livraison (BL) avant paiement intégral à 100 % (sauf double accord Commercial + Financier) ?",
            ["Oui (100 % requis sauf dérogation)", "Non (livraison à crédit autorisée)"],
            0 if cur_ex_liv else 1,
            False,
        )
        if not ok2:
            return
        new_ex_liv = choix_liv.startswith("Oui")
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import Societe
            soc2: Any = session.query(Societe).filter_by(id=self.societe_id).first()
            if soc2 is not None:
                soc2.pct_acompte_min_production = float(new_pct)
                soc2.exiger_paiement_integral_livraison = new_ex_liv
                session.commit()
        finally:
            session.close()
        styled_info(
            self,
            "Règles mises à jour ✅",
            f"• Acompte minimum avant lancement production : {new_pct:.1f} %\n"
            f"• Paiement intégral avant livraison (BL) : {'Activé (100 % requis sauf double accord)' if new_ex_liv else 'Désactivé'}",
        )

    @Slot()
    def _demander_derogation_prod(self, force_type: Optional[str] = None):
        if not self.societe_id or not self.db_manager:
            return
        did = self._selected_doc_id("VENTE")
        if did is None:
            styled_warning(self, "Document requis", "Sélectionnez un Bon de Commande (BC) ou un Bon de Livraison (BL) Client.")
            return
        type_d = force_type
        if not type_d:
            session_chk = self.db_manager.get_session()
            tdoc_sel = "BC"
            if session_chk:
                try:
                    from models import DocumentCommercial
                    d_sel: Any = session_chk.query(DocumentCommercial).filter_by(id=did, societe_id=self.societe_id).first()
                    if d_sel is not None:
                        tdoc_sel = str(d_sel.type_doc or "BC").upper()
                finally:
                    session_chk.close()
            if tdoc_sel == "BL":
                type_d = "LIVRAISON_AVANT_PAIEMENT"
            else:
                ch, ok_t = QInputDialog.getItem(
                    self,
                    "Type de dérogation",
                    "Objet de la dérogation (Double Visa Commercial + Direction Financière) :",
                    ["🏭 Lancement Production (acompte insuffisant)", "🚚 Livraison avant paiement intégral (BL)"],
                    0, False,
                )
                if not ok_t:
                    return
                type_d = "LIVRAISON_AVANT_PAIEMENT" if ch.startswith("🚚") else "LANCEMENT_PRODUCTION"
        demandeur = self._get_current_user_label()
        if not demandeur:
            demandeur, ok1 = QInputDialog.getText(self, "Demande Dérogation", "Nom du demandeur :")
            if not ok1 or not demandeur.strip():
                return
        lbl_obj = "livrer avant paiement intégral" if type_d == "LIVRAISON_AVANT_PAIEMENT" else "lancer la fabrication avant encaissement de l'acompte"
        motif, ok2 = QInputDialog.getMultiLineText(
            self,
            f"Motif de dérogation ({demandeur})",
            f"Expliquez pourquoi {lbl_obj} :",
        )
        if not ok2 or not motif.strip():
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        dg_id: Optional[int] = None
        try:
            dg: Any = demander_derogation_lancement_production(
                session, self.societe_id, did,
                demandeur_nom=demandeur.strip(),
                motif=motif.strip(),
                type_derogation=type_d,
            )
            session.commit()
            dg_id = int(dg.id)
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Dérogation impossible", err)
            return
        self._refresh_all()
        if dg_id is not None and styled_question(
            self,
            "Demande de dérogation créée 🔓",
            f"Dérogation DEROG-{dg_id:04d} enregistrée.\n"
            f"Elle nécessite le DOUBLE VISA : Commercial + Direction Financière dans l'onglet 🏭 Production & OF.\n\n"
            f"Voulez-vous imprimer le formulaire PDF ?",
        ):
            self._export_derogation_prod_pdf_by_id(dg_id)

    @Slot()
    def _statuer_derogation_prod(self, role_signataire: str, approuver: bool):
        if not self.societe_id or not self.db_manager:
            return
        from permissions_manager import (
            can_approve_derogation_prod_commercial,
            can_approve_derogation_prod_financier,
        )
        cur_user = self._get_current_user()
        if role_signataire == "COMMERCIAL" and not can_approve_derogation_prod_commercial(cur_user):
            styled_warning(
                self,
                "Visa Commercial requis (RBAC)",
                "Seul un utilisateur disposant du droit « Commercial : Accord dérogation lancement production » "
                "(profil Commercial ou Administrateur) peut apposer le Visa Commercial.",
            )
            return
        if role_signataire == "FINANCIER" and not can_approve_derogation_prod_financier(cur_user):
            styled_warning(
                self,
                "Visa Direction Financière requis (RBAC)",
                "Seul un utilisateur disposant du droit « Direction Financière : Valider caisses & banque » "
                "(profil Direction Financière / Financier ou Administrateur) peut apposer le Visa Financier.",
            )
            return
        row = self._tbl_derog.currentRow()
        dg_id = self._derog_ids.get(row)
        if dg_id is None:
            styled_warning(self, "Sélection requise", "Sélectionnez une demande de dérogation dans le tableau.")
            return
        signataire = self._get_current_user_label() or ("Commercial" if role_signataire == "COMMERCIAL" else "Direction Financière")
        note, ok = QInputDialog.getText(
            self,
            f"Visa {role_signataire} ({signataire})",
            "Commentaire / Motif :",
        )
        if not ok:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        statut_g = ""
        try:
            dg: Any = statuer_derogation_lancement_production(
                session, self.societe_id, dg_id,
                role_signataire=role_signataire,
                approuver=approuver,
                signataire_nom=signataire,
                commentaire=note.strip(),
            )
            session.commit()
            statut_g = str(dg.statut_global or "")
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Erreur visa dérogation", err)
            return
        self._refresh_all()
        if statut_g == "APPROUVEE":
            msg = f"Dérogation DEROG-{dg_id:04d} APPROUVÉE ✅ (Double Visa Commercial + Financier complet).\nLe lancement de l'OF sur ce BC est maintenant débloqué !"
        elif statut_g == "REFUSEE":
            msg = f"Dérogation DEROG-{dg_id:04d} REFUSÉE ❌ ({role_signataire})."
        else:
            autre = "Direction Financière" if role_signataire == "COMMERCIAL" else "Commercial"
            msg = f"Visa {role_signataire} enregistré ✅.\nEn attente du second visa ({autre}) pour débloquer le lancement de l'OF."
        if styled_question(self, "Visa enregistré", f"{msg}\n\nImprimer le Bon de Dérogation PDF ?"):
            self._export_derogation_prod_pdf_by_id(dg_id)

    @Slot()
    def _refuser_derogation_prod(self):
        from permissions_manager import (
            can_approve_derogation_prod_commercial,
            can_approve_derogation_prod_financier,
        )
        u = self._get_current_user()
        if can_approve_derogation_prod_financier(u):
            self._statuer_derogation_prod("FINANCIER", False)
        elif can_approve_derogation_prod_commercial(u):
            self._statuer_derogation_prod("COMMERCIAL", False)
        else:
            styled_warning(self, "Accès refusé (RBAC)", "Seul le Commercial ou la Direction Financière peut refuser cette dérogation.")

    @Slot()
    def _export_derogation_prod_pdf(self):
        row = self._tbl_derog.currentRow()
        dg_id = self._derog_ids.get(row)
        if dg_id is None:
            styled_warning(self, "Sélection requise", "Sélectionnez une demande de dérogation.")
            return
        self._export_derogation_prod_pdf_by_id(dg_id)

    def _export_derogation_prod_pdf_by_id(self, dg_id: int):
        if not self.societe_id or not self.db_manager:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, f"Enregistrer Dérogation DEROG-{dg_id:04d}", f"Derogation_Prod_{dg_id:04d}.pdf", "PDF (*.pdf)"
        )
        if not path:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            generer_derogation_production_pdf(session, self.societe_id, dg_id, path)
        except Exception as e:
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Erreur PDF Dérogation", err)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(path)))

    def _get_current_user(self) -> Any:
        u = getattr(self, "current_user", None)
        if u is not None:
            return u
        p = self.parent()
        while p is not None:
            u = getattr(p, "current_user", None)
            if u is not None:
                return u
            p = p.parent() if callable(getattr(p, "parent", None)) else None
        try:
            from compat_bridge import get_current_user
            return get_current_user()
        except Exception:
            return None

    def _get_current_user_label(self) -> str:
        u = self._get_current_user()
        if u is None:
            return ""
        fn = str(getattr(u, "full_name", "") or "").strip()
        un = str(getattr(u, "username", "") or "").strip()
        return fn or un

    @Slot()
    def _demander_modif_bc_prod(self):
        if not self.societe_id or not self.db_manager:
            return
        did = self._selected_doc_id("VENTE")
        if did is None:
            styled_warning(self, "BC requis", "Sélectionnez un Bon de Commande Client (BC) ayant un OF actif.")
            return
        demandeur = self._get_current_user_label()
        if not demandeur:
            demandeur, ok1 = QInputDialog.getText(
                self, "Demande d'autorisation Production", "Nom du Commercial demandeur :"
            )
            if not ok1 or not demandeur.strip():
                return
        motif, ok2 = QInputDialog.getMultiLineText(
            self,
            f"Motif de modification du BC (Demandeur : {demandeur})",
            "Expliquez les modifications souhaitées (quantité, article, date de livraison, etc.) :",
        )
        if not ok2 or not motif.strip():
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        dm_id: Optional[int] = None
        dm_num = ""
        try:
            dm: Any = demander_autorisation_modif_bc(
                session, self.societe_id, did, demandeur_nom=demandeur.strip(), motif_modification=motif.strip()
            )
            session.commit()
            dm_id = int(dm.id)
            dm_num = f"DMBC-{dm_id:04d}"
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Demande impossible", err)
            return
        self._refresh_all()
        if dm_id is not None and styled_question(
            self,
            "Demande transmise au Responsable Production 📝",
            f"Demande {dm_num} créée par {demandeur} en attente d'autorisation du Responsable Production.\n\n"
            f"Voulez-vous imprimer le formulaire PDF de demande d'autorisation ?",
        ):
            self._export_demande_modif_bc_pdf_by_id(dm_id, dm_num)

    @Slot()
    def _statuer_demande_modif_bc(self, approuver: bool):
        if not self.societe_id or not self.db_manager:
            return
        from permissions_manager import can_authorize_modif_bc_production
        cur_user = self._get_current_user()
        if not can_authorize_modif_bc_production(cur_user):
            styled_warning(
                self,
                "Autorisation Production requise (RBAC)",
                "Seul un utilisateur disposant du droit « Production : Autoriser modif BC avec OF » "
                "(profil Responsable Production ou Administrateur) peut statuer sur cette demande.",
            )
            return
        row = self._tbl_dmbc.currentRow()
        dm_id = self._dmbc_ids.get(row)
        if dm_id is None:
            styled_warning(self, "Sélection requise", "Sélectionnez une demande de modification BC dans le tableau.")
            return
        decideur = self._get_current_user_label()
        if not decideur:
            decideur, ok1 = QInputDialog.getText(
                self,
                "Décision Responsable Production",
                "Nom du Responsable Production :",
            )
            if not ok1 or not decideur.strip():
                return
        commentaire, ok2 = QInputDialog.getText(
            self,
            f"Décision Production ({decideur})",
            "Commentaire / Consignes (ex. OF suspendu ou motif de refus) :",
        )
        if not ok2:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        dm_num = ""
        try:
            dm: Any = statuer_demande_modif_bc(
                session,
                self.societe_id,
                dm_id,
                approuver=approuver,
                responsable_production=decideur.strip(),
                commentaire=commentaire.strip(),
            )
            session.commit()
            dm_num = f"DMBC-{int(dm.id):04d}"
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Erreur décision Production", err)
            return
        self._refresh_all()
        msg = (
            f"Demande {dm_num} AUTORISÉE ✅.\nLe Bon de Commande est déverrouillé en BROUILLON pour modification par le commercial."
            if approuver
            else f"Demande {dm_num} REFUSÉE ❌.\nLe Bon de Commande reste verrouillé en production."
        )
        if styled_question(self, "Décision enregistrée", f"{msg}\n\nImprimer le document PDF signé ?"):
            self._export_demande_modif_bc_pdf_by_id(dm_id, dm_num)

    @Slot()
    def _export_demande_modif_bc_pdf(self):
        row = self._tbl_dmbc.currentRow()
        dm_id = self._dmbc_ids.get(row)
        if dm_id is None:
            styled_warning(self, "Sélection requise", "Sélectionnez une demande de modification BC.")
            return
        it = self._tbl_dmbc.item(row, 0)
        dm_num = it.text() if it else f"DM-{dm_id}"
        self._export_demande_modif_bc_pdf_by_id(dm_id, dm_num)

    def _export_demande_modif_bc_pdf_by_id(self, dm_id: int, dm_num: str):
        if not self.societe_id or not self.db_manager:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            f"Enregistrer Demande {dm_num}",
            f"Demande_Modif_BC_{dm_num.replace('/', '-')}.pdf",
            "PDF (*.pdf)",
        )
        if not path:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            generer_demande_modif_bc_pdf(session, self.societe_id, dm_id, path)
        except Exception as e:
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Erreur PDF Demande", err)
        else:
            try:
                os.startfile(path)
            except Exception:
                pass

    @Slot()
    def _show_doc_historique(self, sens: str):
        if not self.societe_id or not self.db_manager:
            return
        did = self._selected_doc_id(sens)
        if did is None:
            styled_warning(self, "Document requis", "Sélectionnez un document pour consulter l'historique de ses opérations.")
            return
        dlg = _DocumentHistoriqueDialog(self, self.db_manager, self.societe_id, did)
        dlg.exec()

    @Slot()
    def _show_doc_lies(self, sens: str):
        if not self.societe_id or not self.db_manager:
            return
        did = self._selected_doc_id(sens)
        if did is None:
            styled_warning(self, "Document requis", "Sélectionnez un document pour consulter sa chaîne de documents liés.")
            return
        dlg = _DocumentsLiesDialog(
            self, self.db_manager, self.societe_id, did,
            on_export_doc_pdf=self._export_doc_pdf_by_id,
            on_export_of_pdf=self._export_of_pdf_by_id,
        )
        dlg.exec()

    def _export_doc_pdf_by_id(self, doc_id: int):
        if not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DocumentCommercial, Societe
            soc = session.get(Societe, self.societe_id)
            doc: Any = (
                session.query(DocumentCommercial)
                .options(joinedload(DocumentCommercial.lignes))
                .filter_by(id=doc_id, societe_id=self.societe_id)
                .first()
            )
            if not soc or not doc:
                return
            chiffre = str(doc.type_doc or "").upper() not in ("BL", "BR", "RETOUR")
            out_p, _ = QFileDialog.getSaveFileName(
                self, f"Enregistrer {doc.numero}", f"{str(doc.numero).replace('/', '-')}.pdf", "PDF (*.pdf)"
            )
            if not out_p:
                return
            generer_document_commercial_pdf(out_p, soc, doc, chiffre=chiffre)
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_p)))
        except Exception as e:
            styled_critical(self, "Erreur PDF", str(e))
        finally:
            session.close()

    @Slot()
    def _show_doc_reglements(self, sens: str):
        if not self.societe_id or not self.db_manager:
            return
        did = self._selected_doc_id(sens)
        if did is None:
            styled_warning(self, "Document requis", "Sélectionnez un document pour consulter le détail de ses paiements.")
            return
        dlg = _DocumentReglementsDialog(
            self, self.db_manager, self.societe_id, did, sens,
            on_new_reglement=lambda: self._regler_doc(sens),
        )
        dlg.exec()

    @Slot()
    def _show_doc_pieces_jointes(self, sens: str):
        if not self.societe_id or not self.db_manager:
            return
        did = self._selected_doc_id(sens)
        if did is None:
            styled_warning(self, "Document requis", "Sélectionnez un document pour consulter les pièces jointes de ses lignes d'articles.")
            return
        session = self.db_manager.get_session()
        if not session:
            return
        doc_num = ""
        all_pj: list[dict[str, str]] = []
        try:
            from models import DocumentCommercial
            d: Any = (
                session.query(DocumentCommercial)
                .options(joinedload(DocumentCommercial.lignes))
                .filter_by(id=did, societe_id=self.societe_id)
                .first()
            )
            if d is None:
                return
            doc_num = f"{d.type_doc} {d.numero}"
            for lg in (d.lignes or []):
                pjs = parser_pieces_jointes_ligne(getattr(lg, "pieces_jointes_json", None))
                for p in pjs:
                    all_pj.append({
                        "nom": f"[{lg.designation}] {p['nom']}",
                        "chemin": p["chemin"],
                    })
        finally:
            session.close()
        if not all_pj:
            styled_info(self, f"Pièces jointes — {doc_num}", "Aucune pièce jointe n'est associée aux lignes d'articles de ce document.")
            return
        dlg = _LignePiecesJointesDialog(self, doc_num, all_pj, read_only=True)
        dlg.exec()

    @Slot()
    def _delete_doc(self, sens: str):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        did = self._selected_doc_id(sens)
        if did is None:
            return
        if not styled_question(self, "Supprimer document", "Supprimer définitivement ce brouillon ?"):
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            supprimer_document_brouillon(session, self.societe_id, did)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Suppression interdite", err)
        else:
            self._refresh_all()

    @Slot()
    def _export_doc_pdf(self, sens: str):
        if not self.societe_id or not self.db_manager:
            return
        did = self._selected_doc_id(sens)
        if did is None:
            return
        out_path, _ = QFileDialog.getSaveFileName(self, "Enregistrer le document PDF", f"document_{did}.pdf", "PDF (*.pdf)")
        if not out_path:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DocumentCommercial, Societe
            soc = session.get(Societe, self.societe_id)
            doc = session.query(DocumentCommercial).options(joinedload(DocumentCommercial.lignes)).filter_by(id=did, societe_id=self.societe_id).first()
            if soc and doc:
                generer_document_commercial_pdf(out_path, soc, doc, chiffre=True)
                styled_info(self, "PDF généré ✅", f"Enregistré :\n{out_path}")
                QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
        except Exception as e:
            styled_critical(self, "Erreur PDF", str(e))
        finally:
            session.close()

    def _fetch_familles_list(self) -> list[dict[str, Any]]:
        if not self.societe_id or not self.db_manager:
            return []
        session = self.db_manager.get_session()
        if not session:
            return []
        try:
            from models import FamilleArticle
            rows: list[Any] = (
                session.query(FamilleArticle)
                .filter_by(societe_id=self.societe_id, actif=True)
                .order_by(FamilleArticle.parent_id.asc(), FamilleArticle.nom.asc())
                .all()
            )
            return [
                {
                    "id": int(f.id),
                    "parent_id": int(f.parent_id) if f.parent_id is not None else None,
                    "code": str(f.code),
                    "nom": str(f.nom),
                    "taux_tva_defaut": float(f.taux_tva_defaut or 19.0),
                    "soumis_fodec_defaut": bool(f.soumis_fodec_defaut),
                    "methode_valorisation_defaut": str(getattr(f, "methode_valorisation_defaut", "CMUP") or "CMUP"),
                }
                for f in rows
            ]
        finally:
            session.close()

    @Slot()
    def _manage_familles(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        dlg = _FamillesManagerDialog(self, self.db_manager, self.societe_id)
        dlg.exec()
        self._refresh_all()

    @Slot()
    def _add_article(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        tiers_l, _ = self._fetch_tiers_and_articles()
        fams = self._fetch_familles_list()
        dlg = _ArticleEditDialog(self, [(t[0], t[1]) for t in tiers_l], fams)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.payload:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            from models import Article
            session.add(Article(societe_id=self.societe_id, **dlg.payload))
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Erreur article", err)
        else:
            self._refresh_all()

    @Slot()
    def _edit_article(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        r = self._tbl_art.currentRow()
        aid = self._art_ids.get(r) if r >= 0 else None
        if aid is None:
            return
        tiers_l, _ = self._fetch_tiers_and_articles()
        fams = self._fetch_familles_list()
        session = self.db_manager.get_session()
        if not session:
            return
        init_a: Optional[dict[str, Any]] = None
        try:
            from models import Article
            a: Any = session.query(Article).filter_by(id=aid, societe_id=self.societe_id).first()
            if a is not None:
                init_a = {
                    "reference": a.reference, "code_barres": a.code_barres, "designation": a.designation,
                    "description_detaillee": a.description_detaillee, "image_path": a.image_path,
                    "marque": a.marque, "emplacement_depot": a.emplacement_depot,
                    "poids_kg": a.poids_kg, "conditionnement_colis": a.conditionnement_colis,
                    "garantie_mois": a.garantie_mois, "famille_id": a.famille_id,
                    "sous_famille_id": a.sous_famille_id, "categorie": a.categorie,
                    "unite": a.unite, "type_article": a.type_article,
                    "methode_valorisation": getattr(a, "methode_valorisation", "CMUP"),
                    "prix_achat_ht": a.prix_achat_ht,
                    "prix_vente_ht": a.prix_vente_ht, "prix_vente_gros_ht": a.prix_vente_gros_ht,
                    "taux_tva": a.taux_tva, "soumis_fodec": a.soumis_fodec,
                    "stock_min": a.stock_min, "stock_max": a.stock_max,
                    "fournisseur_defaut_tiers_id": a.fournisseur_defaut_tiers_id,
                }
        finally:
            session.close()
        if not init_a:
            return
        dlg = _ArticleEditDialog(
            self,
            [(t[0], t[1]) for t in tiers_l],
            fams,
            initial=init_a,
            on_open_historique=lambda: self._open_article_historique_dialog(aid),
        )
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.payload:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            from models import Article
            a = session.query(Article).filter_by(id=aid, societe_id=self.societe_id).first()
            if a is not None:
                for k, v in dlg.payload.items():
                    setattr(a, k, v)
                session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Erreur", err)
        else:
            self._refresh_all()

    @Slot()
    def _add_depot(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        from depots_caisses_dialogs_qt import DepotEditDialogQt
        dlg = DepotEditDialogQt(self, self.db_manager, self.societe_id)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._refresh_all()

    @Slot()
    def _manage_depots(self):
        if not self.societe_id or not self.db_manager:
            return
        from depots_caisses_dialogs_qt import DepotsMagasinsManagerDialogQt
        dlg = DepotsMagasinsManagerDialogQt(self, self.db_manager, self.societe_id)
        dlg.exec()
        self._refresh_all()

    @Slot()
    def _show_article_stock_by_magasin(self):
        if not self.societe_id or not self.db_manager:
            return
        r = self._tbl_art.currentRow()
        aid = self._art_ids.get(r) if r >= 0 else None
        if aid is None:
            styled_warning(self, "Article requis", "Sélectionnez un article pour consulter son stock par magasin (Réel & Virtuel).")
            return
        session = self.db_manager.get_session()
        if not session:
            return
        msg_lines: list[str] = []
        art_lbl = ""
        try:
            from models import Article
            a: Any = session.query(Article).filter_by(id=aid, societe_id=self.societe_id).first()
            if a is None:
                return
            art_lbl = f"{a.reference} — {a.designation}"
            mat = calculer_stock_par_magasin_article(session, self.societe_id, aid)
            for m in mat["par_magasin"]:
                msg_lines.append(
                    f"• {m['depot_code']} ({m['depot_nom']}) : "
                    f"Réel={m['stock_reel']:g} | Réservé={m['stock_reserve']:g} | "
                    f"Attendu={m['stock_en_commande']:g} | Virtuel={m['stock_virtuel']:g}"
                )
            g = mat["global"]
            msg_lines.append("")
            msg_lines.append(
                f"🌐 GLOBAL TOUS MAGASINS : "
                f"Réel={g['stock_reel']:g} | Réservé={g['stock_reserve']:g} | "
                f"Attendu={g['stock_en_commande']:g} | Virtuel={g['stock_virtuel']:g}  "
                f"(Valeur réelle : {_fmt_dt(g['valeur_stock'])} DT)"
            )
        finally:
            session.close()
        styled_info(self, f"Stocks par Magasin — {art_lbl}", "\n".join(msg_lines))

    def _open_article_historique_dialog(self, article_id: int):
        if not self.societe_id or not self.db_manager:
            return
        dlg = _ArticleHistoriqueStockDialog(self, self.db_manager, self.societe_id, article_id)
        dlg.exec()

    @Slot()
    def _show_article_historique(self):
        if not self.societe_id or not self.db_manager:
            return
        r = self._tbl_art.currentRow()
        aid = self._art_ids.get(r) if r >= 0 else None
        if aid is None:
            styled_warning(self, "Article requis", "Sélectionnez un article pour consulter son historique des mouvements de stock.")
            return
        self._open_article_historique_dialog(aid)

    @Slot()
    def _transfer_stock(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        r = self._tbl_art.currentRow()
        aid = self._art_ids.get(r) if r >= 0 else None
        if aid is None:
            styled_warning(self, "Article requis", "Sélectionnez l'article à transférer entre dépôts.")
            return
        session = self.db_manager.get_session()
        if not session:
            return
        deps: list[tuple[int, str]] = []
        try:
            from models import DepotStock
            deps = [(int(d.id), f"{d.code} — {d.nom}") for d in session.query(DepotStock).filter_by(societe_id=self.societe_id, actif=True).order_by(DepotStock.id).all()]
        finally:
            session.close()
        if len(deps) < 2:
            styled_warning(self, "Multi-dépôts requis", "Créez d'abord au moins 2 dépôts (bouton « 🏢 Nouveau Dépôt »).")
            return
        lbls = [x[1] for x in deps]
        s_src, ok1 = QInputDialog.getItem(self, "Transfert inter-dépôts", "Dépôt source :", lbls, 0, False)
        if not ok1:
            return
        s_dst, ok2 = QInputDialog.getItem(self, "Transfert inter-dépôts", "Dépôt destination :", lbls, 1, False)
        if not ok2:
            return
        qte, ok3 = QInputDialog.getDouble(self, "Quantité à transférer", "Quantité :", 1.0, 0.01, 999_999.0, 2)
        if not ok3:
            return
        src_id = deps[lbls.index(s_src)][0]
        dst_id = deps[lbls.index(s_dst)][0]
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            transferer_stock_depots(session, self.societe_id, aid, src_id, dst_id, qte)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Transfert refusé", err)
        else:
            self._refresh_all()
            styled_info(self, "Transfert effectué ✅", f"{qte:g} unité(s) transférée(s) de {s_src} vers {s_dst}.")

    @Slot()
    def _manual_stock_mvt(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        r = self._tbl_art.currentRow()
        aid = self._art_ids.get(r) if r >= 0 else None
        if aid is None:
            styled_warning(self, "Article requis", "Sélectionnez un article dans la liste.")
            return
        qte, ok = QInputDialog.getDouble(self, "Mouvement de stock", "Quantité (+ entrée / - sortie) :", 10.0, -999_999.0, 999_999.0, 2)
        if not ok or abs(qte) < 0.0001:
            return
        cu, ok2 = QInputDialog.getDouble(self, "Valorisation", "Coût unitaire HT (DT) :", 0.0, 0.0, 99_999_999.0, 3)
        if not ok2:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            dep = ensure_default_depot(session, self.societe_id)
            enregistrer_mouvement_stock(
                session, self.societe_id, aid, int(dep.id),
                type_mvt="ENTREE_ACHAT" if qte > 0 else "SORTIE_VENTE",
                quantite=qte, cout_unitaire=cu if cu > 0 else None, commentaire="Mouvement manuel",
            )
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Mouvement refusé", err)
        else:
            self._refresh_all()

    @Slot()
    def _inventaire_depot(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        r = self._tbl_art.currentRow()
        aid = self._art_ids.get(r) if r >= 0 else None
        if aid is None:
            styled_warning(self, "Article requis", "Sélectionnez l'article compté pour saisir son inventaire physique.")
            return
        qte_c, ok = QInputDialog.getDouble(self, "Inventaire Physique", "Quantité réellement comptée en stock :", 0.0, 0.0, 999_999.0, 2)
        if not ok:
            return
        gen_od = styled_question(self, "Écriture comptable SCE", "Générer aussi l'OD comptable de variation de stock (Cl. 3 ↔ 603/713) ?")
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        res_inv: Optional[dict[str, Any]] = None
        try:
            dep = ensure_default_depot(session, self.societe_id)
            res_inv = enregistrer_inventaire_depot(
                session, self.societe_id, int(dep.id),
                [{"article_id": aid, "quantite_comptee": qte_c}],
                generer_od_comptable=gen_od, exercice=self.exercice,
            )
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Erreur inventaire", err)
        else:
            self._refresh_all()
            if res_inv:
                styled_info(self, "Inventaire enregistré ✅", f"Écart valorisé : {_fmt_dt(res_inv['valeur_ecart_net'])} DT.")

    @Slot()
    def _add_bom_line(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        _, arts_l = self._fetch_tiers_and_articles()
        pfs = [a for a in arts_l if a["type_article"] == TYPE_ARTICLE_PRODUCTION]
        if not pfs:
            styled_warning(self, "Aucun produit PRODUCTION", "Créez d'abord un article de type PRODUCTION dans l'onglet Articles & Stocks.")
            return
        pf_lbls = [f"{a['reference']} — {a['designation']}" for a in pfs]
        sel_pf, ok1 = QInputDialog.getItem(self, "Nomenclature (BOM)", "Produit Fini (PRODUCTION) :", pf_lbls, 0, False)
        if not ok1:
            return
        pf_id = int(pfs[pf_lbls.index(sel_pf)]["id"])
        comp_lbls = [f"{a['reference']} — {a['designation']}" for a in arts_l if int(a["id"]) != pf_id]
        sel_cp, ok2 = QInputDialog.getItem(self, "Composant BOM", "Matière première / Composant :", comp_lbls, 0, False)
        if not ok2:
            return
        comp_id = int([a for a in arts_l if int(a["id"]) != pf_id][comp_lbls.index(sel_cp)]["id"])
        q_req, ok3 = QInputDialog.getDouble(self, "Quantité par unité", "Quantité requise par 1 PF :", 1.0, 0.001, 999_999.0, 3)
        if not ok3:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        ct = 0.0
        try:
            ajouter_ligne_nomenclature(session, self.societe_id, pf_id, comp_id, q_req)
            ct = calculer_cout_theorique_bom(session, self.societe_id, pf_id)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Erreur BOM", err)
        else:
            self._refresh_all()
            styled_info(self, "Nomenclature mise à jour ✅", f"Coût matière théorique unitaire : {_fmt_dt(ct)} DT.")

    @Slot()
    def _new_of(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        _, arts_l = self._fetch_tiers_and_articles()
        pfs = [a for a in arts_l if a["type_article"] == TYPE_ARTICLE_PRODUCTION]
        if not pfs:
            styled_warning(self, "Aucun produit PRODUCTION", "Créez d'abord un article de type PRODUCTION.")
            return
        pf_lbls = [f"{a['reference']} — {a['designation']}" for a in pfs]
        sel_pf, ok1 = QInputDialog.getItem(self, "Nouvel Ordre de Fabrication", "Produit à fabriquer :", pf_lbls, 0, False)
        if not ok1:
            return
        pf_id = int(pfs[pf_lbls.index(sel_pf)]["id"])
        qte, ok2 = QInputDialog.getDouble(self, "Quantité à fabriquer", "Quantité prévue :", 10.0, 0.01, 999_999.0, 2)
        if not ok2:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        of_num = ""
        of_st = ""
        try:
            of = creer_ordre_fabrication(session, self.societe_id, pf_id, qte)
            of_num = str(of.numero)
            of_st = str(of.statut)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Erreur OF", err)
        else:
            self._refresh_all()
            styled_info(self, "OF créé ✅", f"Ordre de Fabrication {of_num} créé (Statut : {of_st}).")

    @Slot()
    def _close_of(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        r = self._tbl_of.currentRow()
        of_id = self._of_ids.get(r) if r >= 0 else None
        if of_id is None:
            return
        frais, ok = QInputDialog.getDouble(self, "Clôturer l'OF", "Frais atelier / MO à intégrer au coût de revient (DT) :", 0.0, 0.0, 99_999_999.0, 3)
        if not ok:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        cu = 0.0
        try:
            of = cloturer_ordre_fabrication(session, self.societe_id, of_id, frais_atelier=frais)
            cu = float(of.cout_unitaire_revient or 0.0)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Clôture OF impossible", err)
        else:
            self._refresh_all()
            styled_info(self, "OF clôturé ✅", f"Matières premières sorties et Produits Finis entrés en stock au coût unitaire de {_fmt_dt(cu)} DT.")

    @Slot()
    def _run_mrp_auto(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        nb_of = nb_bc = 0
        try:
            res = generer_approvisionnements_depuis_besoins(session, self.societe_id)
            nb_of = len(res["ordres_fabrication"])
            nb_bc = len(res["bcs_fournisseurs"])
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Erreur MRP", err)
        else:
            self._refresh_all()
            styled_info(self, "Approvisionnements générés ✅", f"• Ordres de Fabrication (OF) créés : {nb_of}\n• BC Fournisseurs créés (brouillon) : {nb_bc}")

    @Slot()
    def _export_stock_pdf(self):
        if not self.societe_id or not self.db_manager:
            return
        out_path, _ = QFileDialog.getSaveFileName(self, "État des Stocks PDF", f"etat_stocks_{self.exercice}.pdf", "PDF (*.pdf)")
        if not out_path:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import Article, Societe
            soc = session.get(Societe, self.societe_id)
            rows = []
            for a in session.query(Article).filter_by(societe_id=self.societe_id, actif=True).order_by(Article.reference).all():
                stk = get_stock_article_global(session, self.societe_id, int(a.id))
                rows.append({"reference": a.reference, "designation": a.designation, "type_article": a.type_article, **stk})
            if soc:
                generer_etat_stock_pdf(out_path, soc, rows)
                styled_info(self, "PDF généré ✅", f"Enregistré :\n{out_path}")
                QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
        except Exception as e:
            styled_critical(self, "Erreur PDF", str(e))
        finally:
            session.close()

    @Slot()
    def _export_of_pdf(self):
        if not self.societe_id or not self.db_manager:
            return
        r = self._tbl_of.currentRow()
        of_id = self._of_ids.get(r) if r >= 0 else None
        if of_id is None:
            return
        out_path, _ = QFileDialog.getSaveFileName(self, "Fiche Atelier OF PDF", f"ordre_fabrication_{of_id}.pdf", "PDF (*.pdf)")
        if not out_path:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import Article, OrdreFabrication, Societe
            soc = session.get(Societe, self.societe_id)
            of: Any = session.query(OrdreFabrication).options(joinedload(OrdreFabrication.lignes)).filter_by(id=of_id, societe_id=self.societe_id).first()
            if soc and of:
                pf = session.get(Article, int(of.article_pf_id))
                mp_info = []
                for lgo in (of.lignes or []):
                    mp = session.get(Article, int(lgo.article_mp_id))
                    mp_info.append({
                        "reference": str(mp.reference) if mp else "",
                        "designation": str(mp.designation) if mp else "",
                        "quantite_theorique": lgo.quantite_theorique,
                        "quantite_consommee": lgo.quantite_consommee,
                        "cout_unitaire_cump": lgo.cout_unitaire_cump,
                    })
                generer_ordre_fabrication_pdf(out_path, soc, of, pf, mp_info)
                styled_info(self, "PDF généré ✅", f"Enregistré :\n{out_path}")
                QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
        except Exception as e:
            styled_critical(self, "Erreur PDF", str(e))
        finally:
            session.close()

    @Slot()
    def _add_caisse_pos(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        from depots_caisses_dialogs_qt import CaisseEditDialogQt
        dlg = CaisseEditDialogQt(self, self.db_manager, self.societe_id)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._refresh_all()

    @Slot()
    def _valider_session_df(self):
        from permissions_manager import can_validate_caisse_direction_financiere
        if not self.societe_id or not self.db_manager:
            return
        u = self._get_current_user()
        if not can_validate_caisse_direction_financiere(u):
            styled_warning(
                self,
                "Autorisation Direction Financière requise (RBAC)",
                "Seul un utilisateur disposant du droit « Direction Financière : Valider caisses & banque » "
                "(profil Direction Financière / Financier ou Administrateur) peut valider une clôture de caisse.",
            )
            return
        r = self._tbl_df.currentRow()
        sc_id = self._sc_ids.get(r) if r >= 0 else None
        if sc_id is None:
            styled_warning(self, "Sélection requise", "Sélectionnez une clôture en statut EN_ATTENTE_VALIDATION_DF.")
            return
        valideur = self._get_current_user_label() or "Direction Financière"
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            from caisse_liquidite_engine import valider_cloture_direction_financiere
            valider_cloture_direction_financiere(session, self.societe_id, sc_id, valide_par_df=valideur)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Validation DF refusée", err)
        else:
            self._refresh_all()
            styled_info(self, "Recette validée & clôturée ✅", "La recette a été validée par la Direction Financière et imputée (Caisse Principale / Banque).")

    @Slot()
    def _rejeter_session_df(self):
        from permissions_manager import can_validate_caisse_direction_financiere
        if not self.societe_id or not self.db_manager:
            return
        u = self._get_current_user()
        if not can_validate_caisse_direction_financiere(u):
            styled_warning(
                self,
                "Autorisation Direction Financière requise (RBAC)",
                "Seul un utilisateur disposant du droit « Direction Financière : Valider caisses & banque » "
                "(profil Direction Financière / Financier ou Administrateur) peut rejeter une clôture de caisse.",
            )
            return
        r = self._tbl_df.currentRow()
        sc_id = self._sc_ids.get(r) if r >= 0 else None
        if sc_id is None:
            return
        motif, ok = QInputDialog.getText(self, "Rejeter la clôture (DF)", "Motif du rejet / recomptage :")
        if not ok or not motif.strip():
            return
        valideur = self._get_current_user_label() or "Direction Financière"
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            from caisse_liquidite_engine import rejeter_cloture_direction_financiere
            rejeter_cloture_direction_financiere(session, self.societe_id, sc_id, valide_par_df=valideur, motif=motif)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Rejet impossible", err)
        else:
            self._refresh_all()

    @Slot()
    def _verser_cp_banque(self):
        from permissions_manager import can_validate_caisse_direction_financiere
        if not self.societe_id or not self.db_manager:
            return
        u = self._get_current_user()
        if not can_validate_caisse_direction_financiere(u):
            styled_warning(
                self,
                "Autorisation Direction Financière requise (RBAC)",
                "Seul un utilisateur disposant du droit « Direction Financière : Valider caisses & banque » "
                "(profil Direction Financière / Financier ou Administrateur) peut verser la Caisse Principale en Banque.",
            )
            return
        r = self._tbl_liq_mag.currentRow()
        dep_id = self._mag_dep_ids.get(r) if r >= 0 else None
        if dep_id is None:
            styled_warning(self, "Magasin requis", "Sélectionnez un magasin dans le tableau de liquidité ci-dessus.")
            return
        mnt, ok1 = QInputDialog.getDouble(self, "Versement Caisse Principale → Banque", "Montant à verser en banque (DT) :", 0.0, 0.001, 99_999_999.0, 3)
        if not ok1:
            return
        bq, ok2 = QInputDialog.getText(self, "Banque", "Nom de la banque :")
        if not ok2 or not bq.strip():
            return
        ref, ok3 = QInputDialog.getText(self, "Bordereau", "N° bordereau de versement :")
        if not ok3:
            return
        valideur = self._get_current_user_label() or "Direction Financière"
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            from caisse_liquidite_engine import verser_caisse_principale_vers_banque
            verser_caisse_principale_vers_banque(session, self.societe_id, dep_id, mnt, bq, ref, valide_par_df=valideur)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Versement impossible", err)
        else:
            self._refresh_all()
            styled_info(self, "Versement banque enregistré ✅", "Caisse Principale débitée et écriture comptable SCE (532000 / 540000) générée.")

    @Slot()
    def _open_pos_caisse(self):
        if not self.societe_id or not self.db_manager:
            return
        soc_nom, soc_mf = "Société", ""
        session = self.db_manager.get_session()
        if session:
            try:
                from models import Societe
                soc: Any = session.get(Societe, self.societe_id)
                if soc is not None:
                    soc_nom = str(getattr(soc, "raison_sociale", None) or "Société")
                    soc_mf = str(getattr(soc, "identifiant_fiscal", None) or "")
            finally:
                session.close()
        from pos_caisse_dialog_qt import PosCaisseDialogQt
        dlg = PosCaisseDialogQt(self, self.db_manager, self.societe_id, societe_nom=soc_nom, societe_mf=soc_mf)
        dlg.exec()
        self._refresh_all()

    @Slot()
    def _open_stats_commerciales(self):
        if not self.societe_id or not self.db_manager:
            return
        from commercial_avance_dialogs_qt import StatistiquesCommercialesDialogQt
        dlg = StatistiquesCommercialesDialogQt(
            self, self.db_manager, self.societe_id, exercice=self.exercice
        )
        dlg.exec()

    @Slot()
    def _open_abonnements(self):
        if not self.societe_id or not self.db_manager:
            return
        from commercial_avance_dialogs_qt import AbonnementsCommerciauxDialogQt
        dlg = AbonnementsCommerciauxDialogQt(self, self.db_manager, self.societe_id)
        dlg.exec()
        self._refresh_all()

    @Slot()
    def _open_lots_series(self):
        if not self.societe_id or not self.db_manager:
            return
        from commercial_avance_dialogs_qt import LotsSeriesDialogQt
        dlg = LotsSeriesDialogQt(self, self.db_manager, self.societe_id)
        dlg.exec()
        self._refresh_all()

    @Slot()
    def _open_devises_import(self):
        if not self.societe_id or not self.db_manager:
            return
        from sage100_finitions_dialogs_qt import DevisesImportDialogQt
        dlg = DevisesImportDialogQt(self, self.db_manager, self.societe_id)
        dlg.exec()

    @Slot()
    def _open_kits_packs(self):
        if not self.societe_id or not self.db_manager:
            return
        from sage100_finitions_dialogs_qt import KitsPacksDialogQt
        dlg = KitsPacksDialogQt(self, self.db_manager, self.societe_id)
        dlg.exec()

    @Slot()
    def _open_packs_multi_societes(self):
        if not self.societe_id or not self.db_manager:
            return
        from packs_multi_societes_dialog_qt import PacksMultiSocietesDialogQt
        dlg = PacksMultiSocietesDialogQt(self, self.db_manager, self.societe_id)
        dlg.exec()

    @Slot()
    def _open_restauration(self):
        if not self.societe_id or not self.db_manager:
            return
        soc_nom, soc_mf = "Restaurant", ""
        s = self.db_manager.get_session()
        if s:
            try:
                from models import Societe
                soc: Any = s.get(Societe, self.societe_id)
                if soc is not None:
                    soc_nom = str(soc.raison_sociale or "Restaurant")
                    soc_mf = str(soc.identifiant_fiscal or "")
            finally:
                s.close()
        from restauration_dialog_qt import RestaurationDialogQt
        dlg = RestaurationDialogQt(self, self.db_manager, self.societe_id, societe_nom=soc_nom, societe_mf=soc_mf)
        dlg.exec()
        self._refresh_all()

    @Slot()
    def _open_gammes_variantes(self):
        """Génère et consulte les gammes / variantes (Taille × Couleur) d'un article."""
        if not self.societe_id or not self.db_manager:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import Article
            arts: list[Any] = s.query(Article).filter_by(societe_id=self.societe_id, actif=True).order_by(Article.designation).limit(300).all()
            choices = [(int(a.id), f"{a.reference} — {a.designation}") for a in arts]
        finally:
            s.close()
        if not choices:
            styled_warning(self, "Aucun article", "Créez d'abord un article.")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("🎨 Gammes & Variantes d'articles (Taille / Couleur)")
        dlg.resize(620, 440)
        vl = QVBoxLayout(dlg)
        fl = QFormLayout()
        cb_art = QComboBox()
        for aid, albl in choices:
            cb_art.addItem(albl, aid)
        ed_ax1 = QLineEdit("S, M, L, XL")
        ed_ax2 = QLineEdit("Noir, Blanc")
        sp_stk = QDoubleSpinBox()
        sp_stk.setRange(0.0, 999_999.0)
        sp_stk.setDecimals(2)
        fl.addRow("Article parent :", cb_art)
        fl.addRow("Axe 1 (ex: Tailles, virgules) :", ed_ax1)
        fl.addRow("Axe 2 (ex: Couleurs, optionnel) :", ed_ax2)
        fl.addRow("Stock initial / variante :", sp_stk)
        vl.addLayout(fl)

        tbl = QTableWidget(0, 5)
        tbl.setHorizontalHeaderLabels(["Code variante", "Axe 1", "Axe 2", "Prix HT (DT)", "Stock"])
        tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        apply_table_theme(tbl)
        vl.addWidget(tbl, 1)

        def _reload_vars():
            sv = self.db_manager.get_session()
            if not sv:
                return
            try:
                from commercial_gammes_engine import lister_variantes_article
                rows = lister_variantes_article(sv, self.societe_id, int(cb_art.currentData()))
                tbl.setRowCount(len(rows))
                for i, r in enumerate(rows):
                    tbl.setItem(i, 0, QTableWidgetItem(r["code_variante"]))
                    tbl.setItem(i, 1, QTableWidgetItem(r["attribut_1"]))
                    tbl.setItem(i, 2, QTableWidgetItem(r["attribut_2"]))
                    tbl.setItem(i, 3, QTableWidgetItem(_fmt_dt(r["prix_vente_ht"])))
                    tbl.setItem(i, 4, QTableWidgetItem(f"{r['stock_actuel']:g}"))
            finally:
                sv.close()

        def _gen_matrix():
            v1 = [x.strip() for x in ed_ax1.text().split(",") if x.strip()]
            v2 = [x.strip() for x in ed_ax2.text().split(",") if x.strip()]
            sg = self.db_manager.get_session()
            if not sg:
                return
            try:
                from commercial_gammes_engine import generer_matrice_gammes
                created = generer_matrice_gammes(
                    sg, self.societe_id, int(cb_art.currentData()), v1, v2,
                    stock_initial_par_variante=sp_stk.value(),
                )
                sg.commit()
                styled_info(dlg, "Matrice générée ✅", f"{len(created)} nouvelle(s) variante(s) créée(s).")
            except Exception as e:
                sg.rollback()
                styled_warning(dlg, "Erreur gammes", str(e))
            finally:
                sg.close()
            _reload_vars()

        cb_art.currentIndexChanged.connect(_reload_vars)
        hb = QHBoxLayout()
        b_gen = QPushButton("⚡ Générer la matrice de variantes")
        b_gen.setStyleSheet(btn_style(COLORS["primary"]))
        b_gen.clicked.connect(_gen_matrix)
        b_cl = QPushButton("Fermer")
        b_cl.clicked.connect(dlg.accept)
        hb.addWidget(b_gen)
        hb.addStretch()
        hb.addWidget(b_cl)
        vl.addLayout(hb)
        _reload_vars()
        dlg.exec()

    @Slot()
    def _creer_contremarque_depuis_selection(self):
        """Crée un BC Fournisseur lié (contremarque) à partir du BC Client sélectionné."""
        if not self.societe_id or not self.db_manager:
            return
        doc_id = self._selected_doc_id("VENTE")
        if doc_id is None:
            styled_warning(self, "BC Client requis", "Sélectionnez un Bon de Commande Client dans l'onglet Ventes.")
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from commercial_gammes_engine import creer_contremarque_bc_fournisseur
            bc_f = creer_contremarque_bc_fournisseur(s, self.societe_id, doc_id)
            s.commit()
            styled_info(self, "Contremarque créée ✅", f"BC Fournisseur {bc_f.numero} généré et lié au BC Client sélectionné.")
            self._tabs.setCurrentIndex(2)
        except Exception as e:
            s.rollback()
            styled_warning(self, "Contremarque impossible", str(e))
        finally:
            s.close()
        self._refresh_all()

    @Slot()
    def _send_doc_email(self):
        if not self.societe_id or not self.db_manager:
            return
        import tempfile
        pdf_path, rec_email, subj = "", "", "Document GestionERP Tunisie"
        sens = "ACHAT" if self._tabs.currentIndex() == 2 else "VENTE"
        doc_id = self._selected_doc_id(sens)
        if doc_id is not None:
            s = self.db_manager.get_session()
            if s:
                try:
                    from commercial_pdf_qt import generer_document_commercial_pdf
                    from models import DocumentCommercial, Societe, Tiers
                    doc_obj: Any = (
                        s.query(DocumentCommercial)
                        .options(joinedload(DocumentCommercial.lignes))
                        .filter_by(id=doc_id, societe_id=self.societe_id)
                        .first()
                    )
                    soc_obj: Any = s.get(Societe, self.societe_id)
                    if doc_obj is not None and soc_obj is not None:
                        subj = f"{doc_obj.type_doc} {doc_obj.numero} — {doc_obj.tiers_nom or ''}"
                        if doc_obj.tiers_id:
                            t_obj: Any = s.get(Tiers, doc_obj.tiers_id)
                            if t_obj is not None:
                                rec_email = str(getattr(t_obj, "email", None) or "")
                        tmp_pdf = os.path.join(tempfile.gettempdir(), f"{str(doc_obj.numero).replace('/', '_')}.pdf")
                        generer_document_commercial_pdf(tmp_pdf, soc_obj, doc_obj)
                        pdf_path = tmp_pdf
                except Exception:
                    pass
                finally:
                    s.close()
        from sage100_finitions_dialogs_qt import EnvoiEmailPdfDialogQt
        dlg = EnvoiEmailPdfDialogQt(self, pdf_path=pdf_path, recipient_email=rec_email, subject=subj)
        dlg.exec()

    @Slot()
    def _export_excel(self):
        if not self.societe_id or not self.db_manager:
            return
        out_path, _ = QFileDialog.getSaveFileName(self, "Export Commercial Excel", f"gestion_commerciale_{self.exercice}.xlsx", "Excel (*.xlsx)")
        if not out_path:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import Article, DocumentCommercial, OrdreFabrication, Societe
            soc: Any = session.get(Societe, self.societe_id)
            docs = session.query(DocumentCommercial).filter_by(societe_id=self.societe_id, exercice=self.exercice).all()
            stk_rows = []
            for a in session.query(Article).filter_by(societe_id=self.societe_id, actif=True).all():
                stk_rows.append({"reference": a.reference, "designation": a.designation, "type_article": a.type_article, **get_stock_article_global(session, self.societe_id, int(a.id))})
            ofs = session.query(OrdreFabrication).filter_by(societe_id=self.societe_id).all()
            exporter_commercial_excel(out_path, str(getattr(soc, "raison_sociale", "") or ""), docs, stk_rows, ofs)
            styled_info(self, "Export Excel ✅", f"Enregistré :\n{out_path}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
        except Exception as e:
            styled_critical(self, "Erreur Excel", str(e))
        finally:
            session.close()

    # ── Actions Bons de Transfert Inter-Magasins ──

    def _selected_bt_id(self) -> Optional[int]:
        r = self._tbl_bt.currentRow()
        return self._bt_ids.get(r) if r >= 0 else None

    @Slot()
    def _new_bon_transfert(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        deps: list[tuple[int, str]] = []
        try:
            from models import DepotStock
            deps = [(int(d.id), f"{d.code} — {d.nom}") for d in session.query(DepotStock).filter_by(societe_id=self.societe_id, actif=True).order_by(DepotStock.id).all()]
        finally:
            session.close()
        if len(deps) < 2:
            styled_warning(self, "Multi-magasins requis", "Créez d'abord au moins 2 magasins/dépôts dans « Articles & Stocks ».")
            return
        _, arts_l = self._fetch_tiers_and_articles()
        dlg = _BonTransfertEditDialog(self, deps, arts_l)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.payload:
            return
        p = dlg.payload
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        num = ""
        try:
            bt = creer_bon_transfert(
                session, self.societe_id, p["depot_source_id"], p["depot_dest_id"], p["lignes"],
                date_transfert=p["date_transfert"], transporteur=p["transporteur"],
                immatriculation=p["immatriculation"], motif=p["motif"],
            )
            num = str(bt.numero)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Erreur création", err)
        else:
            self._refresh_all()
            styled_info(self, "Bon de Transfert créé ✅", f"Bon {num} créé en Brouillon. Expédiez-le pour sortir le stock source.")

    @Slot()
    def _expedier_bon_transfert(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        bid = self._selected_bt_id()
        if bid is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            expedier_bon_transfert(session, self.societe_id, bid)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Expédition impossible", err)
        else:
            self._refresh_all()
            styled_info(self, "Bon expédié 🚚", "Stock sorti du magasin source et placé en transit vers le magasin destinataire.")

    @Slot()
    def _receptionner_bon_transfert(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        bid = self._selected_bt_id()
        if bid is None:
            return
        rec, ok = QInputDialog.getText(self, "Réception Bon de Transfert", "Nom du magasinier réceptionnaire :", text="Magasinier")
        if not ok:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            receptionner_bon_transfert(session, self.societe_id, bid, receptionnaire=rec)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Réception impossible", err)
        else:
            self._refresh_all()
            styled_info(self, "Bon réceptionné ✅", "Les articles sont entrés en stock dans le magasin destinataire.")

    @Slot()
    def _direct_bon_transfert(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        bid = self._selected_bt_id()
        if bid is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            transferer_bon_direct(session, self.societe_id, bid)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Transfert impossible", err)
        else:
            self._refresh_all()
            styled_info(self, "Transfert terminé ✅", "Bon expédié et réceptionné directement.")

    @Slot()
    def _annuler_bon_transfert(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        bid = self._selected_bt_id()
        if bid is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            annuler_bon_transfert(session, self.societe_id, bid)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Annulation impossible", err)
        else:
            self._refresh_all()

    @Slot()
    def _export_bon_transfert_pdf(self):
        if not self.societe_id or not self.db_manager:
            return
        bid = self._selected_bt_id()
        if bid is None:
            styled_warning(self, "Sélection requise", "Sélectionnez un Bon de Transfert à imprimer en PDF.")
            return
        valorise = styled_question(self, "Format PDF", "Afficher les coûts unitaires et la valorisation sur le Bon de Transfert ?")
        out_path, _ = QFileDialog.getSaveFileName(self, "Exporter Bon de Transfert PDF", f"Bon_Transfert_{bid}.pdf", "PDF (*.pdf)")
        if not out_path:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            generer_bon_transfert_pdf(session, self.societe_id, bid, out_path, valorise=valorise)
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
        except Exception as e:
            styled_critical(self, "Erreur PDF", str(e))
        finally:
            session.close()

    # ── Actions Bordereaux de Remise en Banque ──

    def _selected_rb_id(self) -> Optional[int]:
        r = self._tbl_rb.currentRow()
        return self._rb_ids.get(r) if r >= 0 else None

    @Slot()
    def _new_remise_banque(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        dlg = _RemiseBanqueEditDialog(self, self.db_manager, self.societe_id)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.payload:
            return
        p = dlg.payload
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        num = ""
        try:
            rb = creer_remise_banque(
                session, self.societe_id, p["type_remise"], p["banque_nom"], p["lignes"],
                date_remise=p["date_remise"], rib_compte=p["rib_compte"],
            )
            num = str(rb.numero)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_critical(self, "Erreur bordereau", err)
        else:
            self._refresh_all()
            styled_info(self, "Bordereau créé ✅", f"Bordereau de remise {num} créé. Cliquez sur « 📤 Déposer en Banque » pour valider.")

    @Slot()
    def _deposer_remise_banque(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        rid = self._selected_rb_id()
        if rid is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            deposer_remise_banque(session, self.societe_id, rid, generer_od=True)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Dépôt impossible", err)
        else:
            self._refresh_all()
            styled_info(self, "Bordereau déposé 📤", "Bordereau passé en DEPOSEE et écriture comptable SCE générée (531200/531300/531400).")

    @Slot()
    def _encaisser_remise_banque(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        rid = self._selected_rb_id()
        if rid is None:
            return
        frais, ok1 = QInputDialog.getDouble(self, "Avis de crédit bancaire", "Commissions / Frais bancaires HT (DT) :", 0.0, 0.0, 999_999.0, 3)
        if not ok1:
            return
        agios, ok2 = QInputDialog.getDouble(self, "Avis de crédit bancaire", "Agios d'escompte (DT, 0 si encaissement) :", 0.0, 0.0, 999_999.0, 3)
        if not ok2:
            return
        tva_f, ok3 = QInputDialog.getDouble(self, "Avis de crédit bancaire", "TVA sur frais bancaires (DT) :", round(frais * 0.19, 3), 0.0, 999_999.0, 3)
        if not ok3:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            encaisser_remise_banque(
                session, self.societe_id, rid,
                frais_bancaires=frais, agios_escompte=agios, tva_frais=tva_f, generer_od=True,
            )
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Encaissement impossible", err)
        else:
            self._refresh_all()
            styled_info(self, "Remise encaissée ✅", "Compte Banque (532000) crédité du montant net et écriture comptable SCE générée.")

    @Slot()
    def _declarer_impaye_remise(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        rid = self._selected_rb_id()
        if rid is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        lignes_lbl: list[tuple[int, str]] = []
        try:
            from models import LigneRemiseBanque
            for lg in session.query(LigneRemiseBanque).filter_by(remise_id=rid, societe_id=self.societe_id).all():
                if str(lg.statut_ligne) != "IMPAYE":
                    lignes_lbl.append((int(lg.id), f"{lg.type_effet} {lg.numero_effet} — {lg.tireur_nom or ''} ({_fmt_dt(lg.montant)} DT)"))
        finally:
            session.close()
        if not lignes_lbl:
            styled_warning(self, "Aucun effet actif", "Tous les effets de ce bordereau sont déjà impayés.")
            return
        lbls = [x[1] for x in lignes_lbl]
        sel, ok1 = QInputDialog.getItem(self, "Déclarer Effet Impayé", "Effet rejeté par la banque :", lbls, 0, False)
        if not ok1:
            return
        motif, ok2 = QInputDialog.getText(self, "Motif de rejet", "Motif :", text="Provision insuffisante")
        if not ok2:
            return
        frais_imp, ok3 = QInputDialog.getDouble(self, "Frais d'impayé", "Frais bancaires d'impayé (DT) :", 0.0, 0.0, 9999.0, 3)
        if not ok3:
            return
        lid = lignes_lbl[lbls.index(sel)][0]
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            declarer_effet_impaye(session, self.societe_id, lid, motif_rejet=motif, frais_impaye=frais_imp, generer_od=True)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Erreur impayé", err)
        else:
            self._refresh_all()
            styled_info(
                self, "Impayé transmis au Recouvrement ⚖️",
                "Effet marqué IMPAYE, écriture de contre-passation (416000) générée et dossier ouvert/enrichi dans Recouvrement & Contentieux.",
            )

    @Slot()
    def _open_recouvrement_from_remise(self):
        if not self.societe_id or not self.db_manager:
            return
        from recouvrement_dialog_qt import RecouvrementDialogQt
        dlg = RecouvrementDialogQt(self, self.db_manager, societe_id=self.societe_id)
        dlg.exec()
        self._refresh_all()

    @Slot()
    def _export_remise_banque_pdf(self):
        if not self.societe_id or not self.db_manager:
            return
        rid = self._selected_rb_id()
        if rid is None:
            styled_warning(self, "Sélection requise", "Sélectionnez un bordereau de remise en banque.")
            return
        out_path, _ = QFileDialog.getSaveFileName(self, "Exporter Bordereau Remise en Banque PDF", f"Bordereau_Remise_{rid}.pdf", "PDF (*.pdf)")
        if not out_path:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            generer_bordereau_remise_banque_pdf(session, self.societe_id, rid, out_path)
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
        except Exception as e:
            styled_critical(self, "Erreur PDF", str(e))
        finally:
            session.close()

    # ── Actions Listes de Prix & Promotions ──

    @Slot()
    def _add_liste_prix(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        code, ok1 = QInputDialog.getText(self, "Nouvelle Liste de Prix", "Code grille (ex. GROS, VIP, DETAIL) :")
        if not ok1 or not code.strip():
            return
        nom, ok2 = QInputDialog.getText(self, "Nouvelle Liste de Prix", "Nom de la grille :", text=f"Tarif {code.strip().title()}")
        if not ok2 or not nom.strip():
            return
        tt, ok3 = QInputDialog.getItem(self, "Type de tarif", "Type :", ["DETAIL", "GROS", "VIP", "EXPORT", "CLIENT"], 0, False)
        if not ok3:
            return
        rem_g, ok4 = QInputDialog.getDouble(self, "Remise globale par défaut", "Remise globale % (0 si tarifs par article) :", 0.0, 0.0, 100.0, 2)
        if not ok4:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            creer_liste_prix(session, self.societe_id, code, nom, type_tarif=tt, remise_globale_pct=rem_g)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Erreur liste de prix", err)
        else:
            self._refresh_all()

    @Slot()
    def _add_ligne_liste_prix(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        r = self._tbl_lp.currentRow()
        lpid = self._lp_ids.get(r) if r >= 0 else None
        if lpid is None:
            styled_warning(self, "Liste requise", "Sélectionnez d'abord une Liste de Prix.")
            return
        _, arts_l = self._fetch_tiers_and_articles()
        if not arts_l:
            styled_warning(self, "Aucun article", "Créez d'abord des articles.")
            return
        lbls = [f"{a['reference']} — {a['designation']} (Base {_fmt_dt(a['prix_vente_ht'])} DT)" for a in arts_l]
        sel, ok1 = QInputDialog.getItem(self, "Article", "Article à tarifer :", lbls, 0, False)
        if not ok1:
            return
        aid = int(arts_l[lbls.index(sel)]["id"])
        qmin, ok2 = QInputDialog.getDouble(self, "Palier quantité", "Quantité minimale (ex. 1, 10, 50) :", 1.0, 0.01, 999_999.0, 2)
        if not ok2:
            return
        pu, ok3 = QInputDialog.getDouble(self, "Prix fixe HT", "Prix unitaire HT (0 pour utiliser une remise %) :", float(arts_l[lbls.index(sel)]["prix_vente_ht"]), 0.0, 99_999_999.0, 3)
        if not ok3:
            return
        rem = 0.0
        if pu <= 0:
            rem, ok4 = QInputDialog.getDouble(self, "Remise %", "Remise % sur le prix de base :", 10.0, 0.1, 100.0, 2)
            if not ok4:
                return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            ajouter_ligne_liste_prix(
                session, self.societe_id, lpid, article_id=aid, quantite_min=qmin,
                prix_unitaire_ht=pu if pu > 0 else None, remise_pct=rem,
            )
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Erreur tarif", err)
        else:
            self._refresh_all()

    @Slot()
    def _toggle_liste_prix(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        r = self._tbl_lp.currentRow()
        lpid = self._lp_ids.get(r) if r >= 0 else None
        if lpid is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import ListePrix
            lp: Any = session.query(ListePrix).filter_by(id=lpid, societe_id=self.societe_id).first()
            if lp is not None:
                lp.actif = not bool(lp.actif)
                session.commit()
        finally:
            session.close()
        self._refresh_all()

    @Slot()
    def _delete_liste_prix(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        r = self._tbl_lp.currentRow()
        lpid = self._lp_ids.get(r) if r >= 0 else None
        if lpid is None or not styled_question(self, "Supprimer", "Supprimer cette liste de prix ?"):
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import ListePrix
            lp: Any = session.query(ListePrix).filter_by(id=lpid, societe_id=self.societe_id).first()
            if lp is not None:
                session.delete(lp)
                session.commit()
        finally:
            session.close()
        self._refresh_all()

    @Slot()
    def _add_promotion(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        code, ok1 = QInputDialog.getText(self, "Nouvelle Promotion", "Code promo (ex. SOLDES2026) :")
        if not ok1 or not code.strip():
            return
        nom, ok2 = QInputDialog.getText(self, "Nouvelle Promotion", "Intitulé :", text=f"Promo {code.strip()}")
        if not ok2 or not nom.strip():
            return
        tp, ok3 = QInputDialog.getItem(self, "Type de promotion", "Type :", [TYPE_PROMO_REMISE_PCT, TYPE_PROMO_REMISE_MONTANT, TYPE_PROMO_PRIX_FIXE], 0, False)
        if not ok3:
            return
        val, ok4 = QInputDialog.getDouble(self, "Valeur promotion", "Valeur (% ou DT) :", 15.0, 0.001, 99_999_999.0, 3)
        if not ok4:
            return
        d_deb, ok5 = QInputDialog.getText(self, "Date début", "Date début (AAAA-MM-JJ) :", text=date.today().isoformat())
        if not ok5:
            return
        d_fin, ok6 = QInputDialog.getText(self, "Date fin", "Date fin (AAAA-MM-JJ) :", text=f"{date.today().year}-12-31")
        if not ok6:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            creer_promotion(session, self.societe_id, code, nom, d_deb, d_fin, type_promo=tp, valeur=val)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Erreur promotion", err)
        else:
            self._refresh_all()

    @Slot()
    def _toggle_promotion(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        r = self._tbl_pr.currentRow()
        prid = self._pr_ids.get(r) if r >= 0 else None
        if prid is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import PromotionCommerciale
            pr: Any = session.query(PromotionCommerciale).filter_by(id=prid, societe_id=self.societe_id).first()
            if pr is not None:
                pr.actif = not bool(pr.actif)
                session.commit()
        finally:
            session.close()
        self._refresh_all()

    @Slot()
    def _delete_promotion(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        r = self._tbl_pr.currentRow()
        prid = self._pr_ids.get(r) if r >= 0 else None
        if prid is None or not styled_question(self, "Supprimer", "Supprimer cette promotion ?"):
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import PromotionCommerciale
            pr: Any = session.query(PromotionCommerciale).filter_by(id=prid, societe_id=self.societe_id).first()
            if pr is not None:
                session.delete(pr)
                session.commit()
        finally:
            session.close()
        self._refresh_all()

    @Slot()
    def _manage_modele_facture(self):
        if not self.societe_id or not self.db_manager:
            return
        dlg = _ModeleFactureDialogQt(self, self.db_manager, self.societe_id)
        dlg.exec()

    @Slot()
    def _manage_souches_numerotation(self):
        if not self.societe_id or not self.db_manager:
            return
        dlg = _SouchesNumerotationDialog(self, self.db_manager, self.societe_id)
        dlg.exec()

    # ── Actions Commerciaux & Commissions ──

    @Slot()
    def _add_commercial(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        code, ok1 = QInputDialog.getText(self, "Nouveau Commercial", "Code commercial (ex. COM01) :")
        if not ok1 or not code.strip():
            return
        nom, ok2 = QInputDialog.getText(self, "Nouveau Commercial", "Nom complet :")
        if not ok2 or not nom.strip():
            return
        tx, ok3 = QInputDialog.getDouble(self, "Taux par défaut", "Taux de commission par défaut (%) :", 3.0, 0.0, 100.0, 2)
        if not ok3:
            return
        bc, ok4 = QInputDialog.getItem(self, "Base de calcul", "Base :", [BASE_CA_HT, BASE_CA_TTC, BASE_MARGE_HT], 0, False)
        if not ok4:
            return
        decl, ok5 = QInputDialog.getItem(self, "Déclenchement", "Commission due à :", [DECL_FACTURE_VALIDEE, DECL_FACTURE_ENCAISSEE], 0, False)
        if not ok5:
            return
        obj, ok6 = QInputDialog.getDouble(self, "Objectif CA HT", "Objectif CA HT (DT, 0 = aucun) :", 0.0, 0.0, 99_999_999.0, 3)
        if not ok6:
            return
        dep_id_sel: Optional[int] = None
        session = self.db_manager.get_session()
        if not session:
            return
        deps_ch: list[tuple[Optional[int], str]] = [(None, "🌐 Tous les magasins")]
        try:
            from models import DepotStock
            for d in session.query(DepotStock).filter_by(societe_id=self.societe_id, actif=True).order_by(DepotStock.id).all():
                deps_ch.append((int(d.id), f"🏪 {d.code} — {d.nom}"))
        finally:
            session.close()
        dep_lbls = [x[1] for x in deps_ch]
        sel_d, ok7 = QInputDialog.getItem(self, "Magasin affecté", "Magasin / Dépôt du commercial :", dep_lbls, 0, False)
        if not ok7:
            return
        dep_id_sel = deps_ch[dep_lbls.index(sel_d)][0]
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            creer_commercial(
                session, self.societe_id, code, nom,
                taux_commission_defaut=tx, base_calcul=bc, declenchement=decl,
                objectif_mensuel_ht=obj, depot_id=dep_id_sel,
            )
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Erreur commercial", err)
        else:
            self._refresh_all()

    @Slot()
    def _add_regle_commission(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        r = self._tbl_cm.currentRow()
        cid = self._cm_ids.get(r) if r >= 0 else None
        fams = self._fetch_familles_list()
        if not fams:
            styled_warning(self, "Familles requises", "Créez d'abord des familles d'articles dans « Articles & Stocks ».")
            return
        lbls = [f"{f['nom']} ({f['code']})" for f in fams]
        sel_f, ok1 = QInputDialog.getItem(self, "Famille d'articles", "Famille / Sous-Famille ciblée :", lbls, 0, False)
        if not ok1:
            return
        fid = int(fams[lbls.index(sel_f)]["id"])
        tc, ok2 = QInputDialog.getItem(self, "Mode de commission", "Type :", [TYPE_COMM_POURCENTAGE, TYPE_COMM_FIXE_UNITE, TYPE_COMM_FIXE_LIGNE], 0, False)
        if not ok2:
            return
        val, ok3 = QInputDialog.getDouble(self, "Valeur commission", "Valeur (% ou DT) :", 5.0, 0.0, 999_999.0, 3)
        if not ok3:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            creer_regle_commission(session, self.societe_id, type_commission=tc, valeur=val, commercial_id=cid, famille_id=fid)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Erreur règle", err)
        else:
            self._refresh_all()
            styled_info(self, "Règle enregistrée ✅", f"Règle {tc} ({val:g}) ajoutée pour la famille sélectionnée.")

    @Slot()
    def _assign_clients_to_commercial(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        r = self._tbl_cm.currentRow()
        cid = self._cm_ids.get(r) if r >= 0 else None
        if cid is None:
            styled_warning(self, "Commercial requis", "Sélectionnez d'abord un commercial dans la liste.")
            return
        tiers_l, _ = self._fetch_tiers_and_articles()
        if not tiers_l:
            styled_warning(self, "Aucun client", "Aucun tiers disponible.")
            return
        lbls = [f"{t[1]} ({t[2] or '—'})" for t in tiers_l]
        sel_t, ok = QInputDialog.getItem(self, "Affecter un client au commercial", "Client à rattacher :", lbls, 0, False)
        if not ok:
            return
        tid = tiers_l[lbls.index(sel_t)][0]
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import Tiers
            t_obj: Any = session.get(Tiers, tid)
            if t_obj is not None:
                t_obj.commercial_id = cid
                session.commit()
        finally:
            session.close()
        styled_info(self, "Client rattaché ✅", f"Le client « {sel_t} » est désormais rattaché à ce commercial (pré-sélection automatique sur ses ventes).")

    @Slot()
    def _toggle_commercial(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="commercial") or not self.societe_id or not self.db_manager:
            return
        r = self._tbl_cm.currentRow()
        cid = self._cm_ids.get(r) if r >= 0 else None
        if cid is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import CommercialVendeur
            cm: Any = session.query(CommercialVendeur).filter_by(id=cid, societe_id=self.societe_id).first()
            if cm is not None:
                cm.actif = not bool(cm.actif)
                session.commit()
        finally:
            session.close()
        self._refresh_all()

    @Slot()
    def _export_commissions_pdf(self):
        if not self.societe_id or not self.db_manager:
            return
        d_deb = self._dt_cm_deb.date().toString("yyyy-MM-dd")
        d_fin = self._dt_cm_fin.date().toString("yyyy-MM-dd")
        out_path, _ = QFileDialog.getSaveFileName(self, "Exporter Relevé Commissions PDF", f"Releve_Commissions_{d_deb}_{d_fin}.pdf", "PDF (*.pdf)")
        if not out_path:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            generer_releve_commissions_pdf(session, self.societe_id, d_deb, d_fin, out_path)
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
        except Exception as e:
            styled_critical(self, "Erreur PDF", str(e))
        finally:
            session.close()


class _SouchesNumerotationDialog(QDialog):
    """Paramétrage des Souches & Préfixes de numérotation par Magasin, Caisse POS et Nature de document."""

    def __init__(self, parent, db_manager, societe_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self._ids: dict[int, int] = {}
        self.setWindowTitle("🔢 Souches & Préfixes de Numérotation (Magasin · Caisse · Nature)")
        self.setModal(True)
        self.resize(960, 520)
        self._build_ui()
        self._reload()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.addWidget(QLabel(
            "<b>Priorité automatique :</b> Caisse + Magasin + Nature  →  Magasin + Nature  →  Société + Nature  →  Préfixe standard."
        ))
        bar = QHBoxLayout()
        b_add = QPushButton("➕ Nouvelle Souche / Préfixe")
        b_add.setStyleSheet(btn_style(COLORS["success"]))
        b_add.clicked.connect(self._add_souche)
        b_del = QPushButton("🗑️ Supprimer")
        b_del.setStyleSheet(btn_style(COLORS["danger"]))
        b_del.clicked.connect(self._del_souche)
        bar.addWidget(b_add)
        bar.addWidget(b_del)
        bar.addStretch()
        vl.addLayout(bar)

        self._tbl = QTableWidget(0, 7)
        self._tbl.setHorizontalHeaderLabels([
            "Nature document", "Magasin / Dépôt", "Caisse POS", "Préfixe", "Format", "Compteur dép.", "Aperçu Prochain N°",
        ])
        self._tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._tbl.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        ft = QHBoxLayout()
        ft.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.setStyleSheet(btn_style("#64748B"))
        b_cl.clicked.connect(self.accept)
        ft.addWidget(b_cl)
        vl.addLayout(ft)

    def _reload(self):
        from models import CaissePoste, DepotStock, SoucheNumerotation
        from numerotation_engine import NATURES_DOCUMENTS, apercu_numero_souche

        nat_map = {c: l for c, l, _ in NATURES_DOCUMENTS}
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            dep_map = {int(d.id): f"{d.code} — {d.nom}" for d in session.query(DepotStock).filter_by(societe_id=self.societe_id).all()}
            cai_map = {int(c.id): f"{c.code} — {c.nom}" for c in session.query(CaissePoste).filter_by(societe_id=self.societe_id).all()}
            rows: list[Any] = (
                session.query(SoucheNumerotation)
                .filter_by(societe_id=self.societe_id)
                .order_by(SoucheNumerotation.nature_document, SoucheNumerotation.id)
                .all()
            )
            self._tbl.setRowCount(0)
            self._ids.clear()
            for sn in rows:
                r = self._tbl.rowCount()
                self._tbl.insertRow(r)
                self._ids[r] = int(sn.id)
                fmt_parts = [str(sn.prefixe)]
                if sn.inclure_exercice:
                    fmt_parts.append("AAAA")
                if sn.inclure_mois:
                    fmt_parts.append("MM")
                fmt_parts.append("0" * int(sn.longueur_seq or 5))
                fmt_s = str(sn.separateur or "-").join(fmt_parts)
                apercu = apercu_numero_souche({
                    "prefixe": sn.prefixe, "separateur": sn.separateur,
                    "inclure_exercice": sn.inclure_exercice, "inclure_mois": sn.inclure_mois,
                    "longueur_seq": sn.longueur_seq, "compteur_depart": sn.compteur_depart,
                })
                for ci, val in enumerate((
                    nat_map.get(str(sn.nature_document), str(sn.nature_document)),
                    dep_map.get(int(sn.depot_id), "🌐 Tous magasins") if sn.depot_id is not None else "🌐 Tous magasins",
                    cai_map.get(int(sn.caisse_id), "Toutes caisses") if sn.caisse_id is not None else "Toutes caisses",
                    str(sn.prefixe), fmt_s, str(sn.compteur_depart), apercu,
                )):
                    self._tbl.setItem(r, ci, QTableWidgetItem(val))
        finally:
            session.close()

    def _add_souche(self):
        from models import CaissePoste, DepotStock
        from numerotation_engine import NATURES_DOCUMENTS, apercu_numero_souche, creer_souche_numerotation

        session = self.db_manager.get_session()
        if not session:
            return
        deps: list[tuple[int, str]] = []
        caisses: list[tuple[int, str]] = []
        try:
            deps = [(int(d.id), f"{d.code} — {d.nom}") for d in session.query(DepotStock).filter_by(societe_id=self.societe_id, actif=True).order_by(DepotStock.id).all()]
            caisses = [(int(c.id), f"{c.code} — {c.nom}") for c in session.query(CaissePoste).filter_by(societe_id=self.societe_id, actif=True).order_by(CaissePoste.id).all()]
        finally:
            session.close()

        dlg = QDialog(self)
        dlg.setWindowTitle("➕ Nouvelle Souche / Préfixe")
        dlg.setModal(True)
        dlg.resize(480, 380)
        vl = QVBoxLayout(dlg)
        fl = QFormLayout()

        cb_nat = QComboBox()
        for code, lbl, pdef in NATURES_DOCUMENTS:
            cb_nat.addItem(f"{lbl} ({pdef})", userData=(code, pdef))
        cb_dep = QComboBox()
        cb_dep.addItem("🌐 Tous les magasins (Société)", userData=None)
        for did, dlbl in deps:
            cb_dep.addItem(dlbl, userData=did)
        cb_cai = QComboBox()
        cb_cai.addItem("Toutes les caisses", userData=None)
        for cid, clbl in caisses:
            cb_cai.addItem(clbl, userData=cid)

        ed_pref = QLineEdit("FV")
        ed_sep = QLineEdit("-")
        ed_sep.setMaxLength(3)
        chk_ex = QCheckBox("Inclure année (AAAA)")
        chk_ex.setChecked(True)
        chk_mo = QCheckBox("Inclure mois (MM)")
        sp_len = QSpinBox()
        sp_len.setRange(3, 8)
        sp_len.setValue(5)
        sp_dep = QSpinBox()
        sp_dep.setRange(1, 999_999)
        sp_dep.setValue(1)
        lbl_prev = QLabel("")
        lbl_prev.setStyleSheet("font-weight: 700; color: #2563EB;")

        def _upd_prev():
            lbl_prev.setText(apercu_numero_souche({
                "prefixe": ed_pref.text().strip().upper() or "DOC",
                "separateur": ed_sep.text(),
                "inclure_exercice": chk_ex.isChecked(),
                "inclure_mois": chk_mo.isChecked(),
                "longueur_seq": sp_len.value(),
                "compteur_depart": sp_dep.value(),
            }))

        def _on_nat_chg():
            nd = cb_nat.currentData()
            if isinstance(nd, tuple):
                ed_pref.setText(nd[1])
            _upd_prev()

        cb_nat.currentIndexChanged.connect(_on_nat_chg)
        ed_pref.textChanged.connect(_upd_prev)
        ed_sep.textChanged.connect(_upd_prev)
        chk_ex.stateChanged.connect(_upd_prev)
        chk_mo.stateChanged.connect(_upd_prev)
        sp_len.valueChanged.connect(_upd_prev)
        sp_dep.valueChanged.connect(_upd_prev)
        _on_nat_chg()

        fl.addRow("Nature document * :", cb_nat)
        fl.addRow("Magasin / Dépôt :", cb_dep)
        fl.addRow("Caisse POS :", cb_cai)
        fl.addRow("Préfixe * :", ed_pref)
        fl.addRow("Séparateur :", ed_sep)
        fl.addRow("", chk_ex)
        fl.addRow("", chk_mo)
        fl.addRow("Longueur séquence :", sp_len)
        fl.addRow("Compteur départ :", sp_dep)
        fl.addRow("Aperçu :", lbl_prev)
        vl.addLayout(fl)

        ft = QHBoxLayout()
        ft.addStretch()
        bc = QPushButton("Annuler")
        bc.setStyleSheet(btn_style("#64748B"))
        bc.clicked.connect(dlg.reject)
        bo = QPushButton("💾 Enregistrer")
        bo.setStyleSheet(btn_style(COLORS["success"]))
        bo.clicked.connect(dlg.accept)
        ft.addWidget(bc)
        ft.addWidget(bo)
        vl.addLayout(ft)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        nd = cb_nat.currentData()
        nat_c = nd[0] if isinstance(nd, tuple) else "FACTURE_V"
        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        try:
            creer_souche_numerotation(
                session, self.societe_id, nat_c, ed_pref.text().strip(),
                depot_id=cb_dep.currentData(), caisse_id=cb_cai.currentData(),
                separateur=ed_sep.text(), inclure_exercice=chk_ex.isChecked(),
                inclure_mois=chk_mo.isChecked(), longueur_seq=sp_len.value(),
                compteur_depart=sp_dep.value(),
            )
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Erreur souche", err)
        else:
            self._reload()

    def _del_souche(self):
        from models import SoucheNumerotation
        r = self._tbl.currentRow()
        sid = self._ids.get(r) if r >= 0 else None
        if sid is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            sn: Any = session.query(SoucheNumerotation).filter_by(id=sid, societe_id=self.societe_id).first()
            if sn is not None:
                session.delete(sn)
                session.commit()
        finally:
            session.close()
        self._reload()


def ouvrir_nouveau_document_commercial_pour_tiers(
    parent,
    db_manager,
    societe_id: int,
    tiers_id: int,
    sens: Optional[str] = None,
) -> Optional[int]:
    """Ouvre la saisie d'un nouveau document commercial pré-rempli pour un Tiers (appelé depuis la Fiche Tiers)."""
    from compat_bridge import require_write
    if not require_write(parent, feature_id="commercial") or not societe_id or not db_manager:
        return None
    session = db_manager.get_session()
    if not session:
        return None
    tiers_l: list[tuple[int, str, str]] = []
    arts_l: list[dict[str, Any]] = []
    t_nom = ""
    inferred_sens = sens
    try:
        from models import Article, Tiers, TypeTiers
        t_cur: Any = session.get(Tiers, tiers_id)
        if t_cur is None:
            styled_warning(parent, "Tiers introuvable", "Impossible de charger la fiche du tiers sélectionné.")
            return None
        t_nom = str(getattr(t_cur, "nom", None) or "")
        if inferred_sens is None:
            tt = getattr(t_cur, "type_tiers", None)
            if tt == TypeTiers.CLIENT:
                inferred_sens = "VENTE"
            elif tt == TypeTiers.FOURNISSEUR:
                inferred_sens = "ACHAT"
        for t in session.query(Tiers).order_by(Tiers.nom).all():
            tiers_l.append((int(t.id), str(getattr(t, "nom", None) or ""), str(getattr(t, "identifiant_fiscal", None) or "")))
        for a in session.query(Article).filter_by(societe_id=societe_id, actif=True).order_by(Article.reference).all():
            arts_l.append({
                "id": int(a.id), "reference": str(a.reference), "designation": str(a.designation),
                "unite": str(a.unite), "type_article": str(a.type_article),
                "prix_achat_ht": float(a.prix_achat_ht or 0.0), "prix_vente_ht": float(a.prix_vente_ht or 0.0),
                "taux_tva": float(a.taux_tva or 19.0), "soumis_fodec": bool(a.soumis_fodec),
            })
    finally:
        session.close()

    if not inferred_sens:
        ch, ok = QInputDialog.getItem(
            parent, f"Document Commercial — {t_nom}", "Sens du document à créer :",
            ["VENTE (Client)", "ACHAT (Fournisseur)"], 0, False,
        )
        if not ok:
            return None
        inferred_sens = "VENTE" if ch.startswith("VENTE") else "ACHAT"

    dlg = _DocumentEditDialog(
        parent, inferred_sens, tiers_l, arts_l,
        initial={"tiers_id": tiers_id, "tiers_nom": t_nom, "type_doc": "DEVIS"},
        db_manager=db_manager, societe_id=societe_id,
    )
    if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.payload:
        return None
    p = dlg.payload
    session = db_manager.get_session()
    if not session:
        return None
    err: Optional[str] = None
    doc_id: Optional[int] = None
    doc_num = ""
    try:
        dc = creer_document_commercial(
            session, societe_id, inferred_sens, p["type_doc"], p["date_doc"],
            p["tiers_id"], p["tiers_nom"], p["lignes"],
            regime_tva=p["regime_tva"], timbre=p["timbre"], tiers_mf=p["tiers_mf"],
            suspension_tiers_id=p.get("suspension_tiers_id"),
            num_autorisation_suspension=p.get("num_autorisation_suspension", ""),
            date_autorisation_suspension=p.get("date_autorisation_suspension", ""),
            date_expiration_suspension=p.get("date_expiration_suspension", ""),
            suspend_tva=p.get("suspend_tva"),
            suspend_fodec=p.get("suspend_fodec"),
        )
        doc_id = int(dc.id)
        doc_num = str(dc.numero)
        session.commit()
    except Exception as e:
        session.rollback()
        err = str(e)
    finally:
        session.close()
    if err:
        styled_critical(parent, "Erreur création document", err)
        return None
    styled_info(parent, "Document créé ✅", f"Document commercial « {doc_num} » créé en brouillon pour {t_nom}.")
    return doc_id
