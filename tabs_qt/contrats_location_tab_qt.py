# -*- coding: utf-8 -*-
# tabs_qt/contrats_location_tab_qt.py
"""
Onglet Contrats de Location & Retenues à la source sur loyers (PySide6)
Permet :
  1. La gestion complète des contrats de location, des locaux et des bailleurs.
  2. Le suivi des loyers initiaux, loyers en cours et augmentations successives.
  3. La synchronisation automatique avec la déclaration active (Retenue Source & TEJ).
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Optional, Callable, Any

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QComboBox, QTableWidget, QTableWidgetItem,
    QAbstractItemView, QMessageBox, QHeaderView, QFrame
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QBrush

from theme_qt import COLORS
from msgbox_qt import styled_critical, styled_info, styled_warning
from models import ContratLocation, Societe, DeclarationMensuelle
from contrats_location_dialog_qt import (
    ContratEditDialogQt,
    AugmentationLoyerDialogQt,
    HistoriqueAugmentationsDialogQt,
    synchroniser_retenues_loyers
)

logger = logging.getLogger(__name__)


class ContratsLocationTabQt(QWidget):
    """Onglet de gestion des contrats de location."""

    contrats_updated = Signal()

    def __init__(self, db_manager, current_declaration_callback: Callable,
                 refresh_callback: Optional[Callable] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.current_declaration_callback = current_declaration_callback
        self.refresh_callback = refresh_callback
        self._current_declaration: Optional[DeclarationMensuelle] = None
        self._societe_id: Optional[int] = None

        self._build_ui()

    @contextmanager
    def _db_session(self):
        """Gestionnaire de session de base de données robuste."""
        if hasattr(self.db_manager, "get_session"):
            session = self.db_manager.get_session()
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()
        elif callable(self.db_manager):
            session = self.db_manager()
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()
        else:
            raise RuntimeError("Impossible d'obtenir une session DB : db_manager non disponible")

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(16, 16, 16, 16)
        vl.setSpacing(12)

        # ── 1. En-tête Récapitulatif / KPI ─────────────────────────────
        header_widget = QFrame()
        header_widget.setStyleSheet(f"""
            QFrame {{
                background-color: {COLORS['surface']};
                border: 1px solid {COLORS['border']};
                border-left: 5px solid {COLORS['primary']};
                border-radius: 8px;
                padding: 10px 14px;
            }}
        """)
        hl = QVBoxLayout(header_widget)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(4)

        self._lbl_soc_info = QLabel("🏢 Société : Non sélectionnée")
        self._lbl_soc_info.setWordWrap(True)
        self._lbl_soc_info.setStyleSheet(f"font-weight: 700; font-size: 10.5pt; color: {COLORS['text_primary']}; border: none; padding: 0;")
        hl.addWidget(self._lbl_soc_info)

        self._lbl_kpi = QLabel("0 contrat(s) | Loyers mensuels : 0.000 DT | Retenue mensuelle : 0.000 DT")
        self._lbl_kpi.setWordWrap(True)
        self._lbl_kpi.setStyleSheet(f"font-weight: 600; font-size: 9.5pt; color: {COLORS.get('kpi_timbre', '#0284c7')}; border: none; padding: 0;")
        hl.addWidget(self._lbl_kpi)
        vl.addWidget(header_widget)

        # ── 2. Barre d'outils et Filtres (2 lignes pour lisibilité 1366×768) ──
        bar = QHBoxLayout()
        bar.setSpacing(8)

        self._btn_add = QPushButton("➕ Nouveau Contrat")
        self._btn_add.setStyleSheet(f"background:{COLORS['success']}; color:white; font-weight:bold; padding:7px 14px; border-radius:5px;")
        self._btn_add.clicked.connect(self._on_add_contrat)

        self._btn_edit = QPushButton("✏️ Modifier")
        self._btn_edit.setStyleSheet(f"background:{COLORS['primary']}; color:white; padding:7px 14px; border-radius:5px;")
        self._btn_edit.clicked.connect(self._on_edit_contrat)

        self._btn_aug = QPushButton("📈 Appliquer Augmentation")
        self._btn_aug.setStyleSheet("background:#7c3aed; color:white; font-weight:600; padding:7px 14px; border-radius:5px;")
        self._btn_aug.clicked.connect(self._on_appliquer_augmentation)

        self._btn_hist = QPushButton("📜 Historique")
        self._btn_hist.setStyleSheet("background:#475569; color:white; padding:7px 12px; border-radius:5px;")
        self._btn_hist.clicked.connect(self._on_historique_augmentations)

        self._btn_del = QPushButton("🗑 Supprimer")
        self._btn_del.setStyleSheet(f"background:{COLORS.get('danger', '#dc3545')}; color:white; padding:7px 12px; border-radius:5px;")
        self._btn_del.clicked.connect(self._on_del_contrat)

        self._btn_sync = QPushButton("⚡ Mettre à jour Retenues Loyers dans Déclaration")
        self._btn_sync.setStyleSheet("background:#0284c7; color:white; font-weight:bold; padding:7px 14px; border-radius:5px;")
        self._btn_sync.setToolTip(
            "Génère et synchronise automatiquement les retenues à la source sur loyers (Code DGI 4/5/1)\n"
            "dans la déclaration mensuelle active pour l'export TEJ."
        )
        self._btn_sync.clicked.connect(self._on_sync_declaration)

        self._btn_refresh = QPushButton("🔄 Actualiser")
        self._btn_refresh.setStyleSheet("background:#334155; color:white; padding:7px 12px; border-radius:5px;")
        self._btn_refresh.clicked.connect(self._load_contrats)

        bar.addWidget(self._btn_add)
        bar.addWidget(self._btn_edit)
        bar.addWidget(self._btn_aug)
        bar.addWidget(self._btn_hist)
        bar.addWidget(self._btn_del)
        bar.addStretch()
        vl.addLayout(bar)

        bar_filter = QHBoxLayout()
        bar_filter.setSpacing(8)
        bar_filter.addWidget(self._btn_sync)
        bar_filter.addWidget(self._btn_refresh)
        bar_filter.addStretch()

        # Champ de recherche
        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("🔍 Rechercher local, bailleur...")
        self._search_input.setMinimumWidth(180)
        self._search_input.setMaximumWidth(280)
        self._search_input.textChanged.connect(self._apply_filter)
        bar_filter.addWidget(self._search_input)

        # Filtre statut
        self._filter_statut = QComboBox()
        self._filter_statut.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._filter_statut.addItems(["Tous les statuts", "Actifs uniquement", "Résiliés / Inactifs"])
        self._filter_statut.currentIndexChanged.connect(self._apply_filter)
        bar_filter.addWidget(self._filter_statut)

        vl.addLayout(bar_filter)

        # ── 3. Tableau des Contrats ───────────────────────────────────
        self._table = QTableWidget(0, 11)
        headers = [
            "Local / Désignation", "Bailleur (Propriétaire)", "Identifiant (CIN / MF)",
            "Date Début", "Date Fin", "Loyer Mensuel HT", "Taux RS", "Montant RS",
            "Prochaine Échéance Augm.", "Clause Augm.", "Statut"
        ]
        self._table.setHorizontalHeaderLabels(headers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        hh = self._table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setMinimumSectionSize(75)
        hh.setStretchLastSection(True)
        col_widths = [165, 175, 155, 100, 105, 135, 80, 115, 185, 125, 90]
        for idx, w in enumerate(col_widths):
            self._table.setColumnWidth(idx, w)
        self._table.doubleClicked.connect(self._on_edit_contrat)
        vl.addWidget(self._table, stretch=1)

        # ── 4. Barre d'information inférieure ─────────────────────────
        bar_bot = QHBoxLayout()
        lbl_hint = QLabel("💡 Astuce : Double-cliquez sur un contrat pour le modifier rapidement ou planifier sa révision.")
        lbl_hint.setStyleSheet(f"color:{COLORS['text_secondary']}; font-style:italic; font-size:9pt;")
        bar_bot.addWidget(lbl_hint)
        bar_bot.addStretch()
        vl.addLayout(bar_bot)

    def load_data(self, declaration: Optional[DeclarationMensuelle] = None):
        """Charge les contrats pour la société de la déclaration active."""
        if declaration is not None:
            self._current_declaration = declaration
            decl_any: Any = declaration
            self._societe_id = decl_any.societe_id
        elif self.current_declaration_callback:
            decl = self.current_declaration_callback()
            if decl:
                self._current_declaration = decl
                decl_any2: Any = decl
                self._societe_id = decl_any2.societe_id

        self._load_contrats()

    def save_data(self) -> bool:
        """Les modifications sont persistées immédiatement."""
        return True

    def _load_contrats(self):
        """Lit les contrats de la base de données et peuple le tableau."""
        if not self._societe_id:
            # Essayer de récupérer la société depuis la fenêtre principale
            mw = self.window()
            if mw and hasattr(mw, "current_societe") and mw.current_societe:
                soc_any: Any = mw.current_societe
                self._societe_id = soc_any.id

        if not self._societe_id:
            self._table.setRowCount(0)
            self._lbl_soc_info.setText("🏢 Aucune société sélectionnée")
            self._lbl_kpi.setText("Sélectionnez une société ou une déclaration pour gérer ses contrats.")
            return

        with self._db_session() as session:
            soc = session.query(Societe).filter_by(id=self._societe_id).first()
            if soc:
                self._lbl_soc_info.setText(f"🏢 Société : {soc.raison_sociale} (MF : {soc.identifiant_fiscal or '—'})")

            contrats = session.query(ContratLocation).filter_by(societe_id=self._societe_id)\
                              .order_by(ContratLocation.is_actif.desc(), ContratLocation.date_debut.desc()).all()

            self._table.setRowCount(len(contrats))
            tot_loyers = 0.0
            tot_rs = 0.0

            annee_decl = getattr(self._current_declaration, "annee", None)
            mois_decl = getattr(self._current_declaration, "mois", None)

            for r, c in enumerate(contrats):
                if annee_decl and mois_decl:
                    loyer = float(c.get_loyer_mois(annee_decl, mois_decl))
                else:
                    loyer = float(c.loyer_mensuel_ht or c.loyer_initial_ht or 0.0)

                taux = float(c.taux_retenue or 0.15)
                rs = round(loyer * taux, 3)

                if c.is_actif:
                    tot_loyers += loyer
                    tot_rs += rs

                it_local = QTableWidgetItem(c.designation_local or "")
                it_local.setData(Qt.ItemDataRole.UserRole, c.id)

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
                statut_str = "Actif" if c.is_actif else "Inactif / Résilié"

                self._table.setItem(r, 0, it_local)
                self._table.setItem(r, 1, QTableWidgetItem(c.bailleur_nom or ""))
                self._table.setItem(r, 2, QTableWidgetItem(ident))
                self._table.setItem(r, 3, QTableWidgetItem(d_deb))
                self._table.setItem(r, 4, QTableWidgetItem(d_fin))

                it_l = QTableWidgetItem(f"{loyer:,.3f} DT".replace(",", "\u202f"))
                it_l.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._table.setItem(r, 5, it_l)

                it_t = QTableWidgetItem(f"{taux * 100:.1f} %")
                it_t.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self._table.setItem(r, 6, it_t)

                it_rs = QTableWidgetItem(f"{rs:,.3f} DT".replace(",", "\u202f"))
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

            nb_actifs = sum(1 for c in contrats if c.is_actif)
            kpi_text = (
                f"{len(contrats)} contrat(s) ({nb_actifs} actif(s)) | "
                f"Loyers mensuels : {tot_loyers:,.3f} DT HT | Retenue mensuelle : {tot_rs:,.3f} DT"
            ).replace(",", " ")
            self._lbl_kpi.setText(kpi_text)

        self._apply_filter()

    def _apply_filter(self):
        """Filtre les lignes selon le texte de recherche et le statut."""
        search_txt = self._search_input.text().strip().lower()
        statut_idx = self._filter_statut.currentIndex()  # 0: Tous, 1: Actifs, 2: Résiliés

        for r in range(self._table.rowCount()):
            it_local = self._table.item(r, 0)
            it_bailleur = self._table.item(r, 1)
            it_statut = self._table.item(r, 10)

            local_txt = it_local.text().lower() if it_local else ""
            bailleur_txt = it_bailleur.text().lower() if it_bailleur else ""
            statut_txt = it_statut.text() if it_statut else ""

            match_search = (not search_txt) or (search_txt in local_txt) or (search_txt in bailleur_txt)

            if statut_idx == 1:
                match_statut = (statut_txt == "Actif")
            elif statut_idx == 2:
                match_statut = (statut_txt != "Actif")
            else:
                match_statut = True

            self._table.setRowHidden(r, not (match_search and match_statut))

    def _selected_contrat_id(self) -> Optional[int]:
        r = self._table.currentRow()
        if r < 0:
            return None
        it = self._table.item(r, 0)
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def _on_add_contrat(self):
        if not self._societe_id:
            styled_warning(self, "Société requise", "Veuillez d'abord sélectionner une société.")
            return
        dlg = ContratEditDialogQt(self, self._db_session, self._societe_id)
        if dlg.exec() == ContratEditDialogQt.DialogCode.Accepted:
            self._load_contrats()
            self.contrats_updated.emit()
            if self.refresh_callback:
                self.refresh_callback()

    def _on_edit_contrat(self):
        cid = self._selected_contrat_id()
        if not cid:
            styled_warning(self, "Sélection", "Veuillez sélectionner un contrat à modifier.")
            return
        if not self._societe_id:
            return
        dlg = ContratEditDialogQt(self, self._db_session, self._societe_id, contrat_id=cid)
        if dlg.exec() == ContratEditDialogQt.DialogCode.Accepted:
            self._load_contrats()
            self.contrats_updated.emit()
            if self.refresh_callback:
                self.refresh_callback()

    def _on_appliquer_augmentation(self):
        cid = self._selected_contrat_id()
        if not cid:
            styled_warning(self, "Sélection", "Veuillez sélectionner un contrat auquel appliquer une augmentation.")
            return
        dlg = AugmentationLoyerDialogQt(self, self._db_session, cid)
        if dlg.exec() == AugmentationLoyerDialogQt.DialogCode.Accepted:
            self._load_contrats()
            self.contrats_updated.emit()
            if self.refresh_callback:
                self.refresh_callback()

    def _on_historique_augmentations(self):
        cid = self._selected_contrat_id()
        if not cid:
            styled_warning(self, "Sélection", "Veuillez sélectionner un contrat pour consulter son historique.")
            return
        dlg = HistoriqueAugmentationsDialogQt(self, self._db_session, cid)
        dlg.exec()
        self._load_contrats()

    def _on_del_contrat(self):
        cid = self._selected_contrat_id()
        if not cid:
            styled_warning(self, "Sélection", "Veuillez sélectionner un contrat à supprimer.")
            return
        if QMessageBox.question(
            self, "Confirmation", "Voulez-vous vraiment supprimer ce contrat de location et ses augmentations associées ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) != QMessageBox.StandardButton.Yes:
            return

        with self._db_session() as session:
            c = session.query(ContratLocation).filter_by(id=cid).first()
            if c:
                session.delete(c)
                session.commit()
        self._load_contrats()
        self.contrats_updated.emit()
        if self.refresh_callback:
            self.refresh_callback()

    def _on_sync_declaration(self):
        decl_id = getattr(self._current_declaration, "id", None)
        if not decl_id and self.current_declaration_callback:
            decl = self.current_declaration_callback()
            decl_id = getattr(decl, "id", None)

        if not decl_id:
            styled_warning(self, "Déclaration requise", "Veuillez d'abord ouvrir ou charger une déclaration mensuelle.")
            return

        try:
            with self._db_session() as session:
                res = synchroniser_retenues_loyers(session, decl_id)

            if res["count"] == 0:
                styled_info(self, "Synchronisation Retenues", "Aucun contrat de location actif trouvé pour ce mois.")
            else:
                styled_info(
                    self, "Retenues sur Loyers Mises à Jour",
                    f"✅ {res['count']} contrat(s) de location synchronisé(s) dans la déclaration !\n\n"
                    f"• Total Loyers HT : {res['total_loyers']:,.3f} DT\n"
                    f"• Total Retenue Source : {res['total_rs']:,.3f} DT\n\n"
                    "Les retenues et certificats TEJ ont été mis à jour dans la déclaration mensuelle."
                )
            self.contrats_updated.emit()
            if self.refresh_callback:
                self.refresh_callback()
        except Exception as e:
            logger.error(f"Erreur synchronisation retenues loyers : {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Échec de la mise à jour des retenues : {e}")
