# -*- coding: utf-8 -*-
# factures_sans_tiers_dialog_qt.py
"""
Dialogue affichant la liste des factures avec tiers non enregistré (Remarque 11).
Permet de visualiser les factures orphelines, de créer la fiche tiers en 1 clic
ou de les associer à un tiers existant.
"""

from __future__ import annotations
import logging
from typing import Optional, Any, List, Dict
from datetime import datetime

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QComboBox, QLineEdit,
    QHeaderView, QAbstractItemView, QMessageBox, QFrame, QSizePolicy
)
from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QColor, QFont

from base_dialog_qt import BaseDialogQt
from theme_qt import COLORS, apply_table_theme
from msgbox_qt import styled_info, styled_warning, styled_critical
from models import FactureAchat, FactureVente, Tiers, Societe, DeclarationMensuelle, TypeTiers

logger = logging.getLogger(__name__)


class FacturesSansTiersDialogQt(BaseDialogQt):
    """
    Fenêtre listant toutes les factures dont le fournisseur ou le client n'est pas lié à un tiers enregistré.
    """

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager: Any,
        societe_id: Optional[int] = None,
    ):
        super().__init__(parent, db_manager, "⚠️ Factures avec tiers non enregistré", modal=True)
        self.resize(1050, 640)
        self.initial_societe_id = societe_id
        self._items_cache: List[Dict[str, Any]] = []

        self._build_ui()
        self._load_data()

    def _build_ui(self):
        root = self._root_layout
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # ── Header ────────────────────────────────────────────────────────────
        header_frame = QFrame()
        header_frame.setStyleSheet(
            f"background:{COLORS['surface']}; border:1px solid {COLORS['border']}; "
            f"border-radius:8px; padding:8px 14px;"
        )
        hl = QHBoxLayout(header_frame)
        hl.setContentsMargins(4, 4, 4, 4)

        icon_lbl = QLabel("⚠️")
        icon_lbl.setStyleSheet("font-size: 20pt;")
        hl.addWidget(icon_lbl)

        txt_lay = QVBoxLayout()
        txt_lay.setSpacing(2)
        title_lbl = QLabel("Factures avec tiers non enregistré")
        title_lbl.setStyleSheet(f"font-size:13pt; font-weight:700; color:{COLORS['text_primary']};")
        sub_lbl = QLabel("Factures d'achat ou de vente dont le tiers n'est pas encore lié à une fiche dans le répertoire des tiers.")
        sub_lbl.setStyleSheet(f"font-size:9pt; color:{COLORS['text_secondary']};")
        txt_lay.addWidget(title_lbl)
        txt_lay.addWidget(sub_lbl)
        hl.addLayout(txt_lay, stretch=1)

        root.addWidget(header_frame)

        # ── Barre de filtres ──────────────────────────────────────────────────
        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(10)

        filter_bar.addWidget(QLabel("🏢 Dossier :"))
        self._combo_soc = QComboBox()
        self._combo_soc.addItem("🏢 Tous les dossiers", None)
        try:
            from compat_bridge import get_current_user
            from permissions_manager import filter_accessible_societes, can_access_societe
            user = get_current_user()
            if self.initial_societe_id is not None and not can_access_societe(user, self.initial_societe_id):
                self.initial_societe_id = None
            with self._get_session() as session:
                socs = session.query(Societe).order_by(Societe.raison_sociale).all()
                socs = filter_accessible_societes(user, socs)
                for s in socs:
                    self._combo_soc.addItem(f"📁 {s.raison_sociale}", s.id)
            if self.initial_societe_id:
                idx = self._combo_soc.findData(self.initial_societe_id)
                if idx >= 0:
                    self._combo_soc.setCurrentIndex(idx)
        except Exception as e:
            logger.debug(f"FacturesSansTiers combo soc: {e}")
        self._combo_soc.currentIndexChanged.connect(self._apply_filters)
        filter_bar.addWidget(self._combo_soc)

        filter_bar.addWidget(QLabel("Sens :"))
        self._combo_sens = QComboBox()
        self._combo_sens.addItems(["Tous les flux (Achats & Ventes)", "Achats (Fournisseurs)", "Ventes (Clients)"])
        self._combo_sens.currentIndexChanged.connect(self._apply_filters)
        filter_bar.addWidget(self._combo_sens)

        filter_bar.addWidget(QLabel("Recherche :"))
        self._txt_search = QLineEdit()
        self._txt_search.setPlaceholderText("Nom tiers, N° facture...")
        self._txt_search.textChanged.connect(self._apply_filters)
        filter_bar.addWidget(self._txt_search, stretch=1)

        self._btn_refresh = QPushButton("🔄 Actualiser")
        self._btn_refresh.clicked.connect(self._load_data)
        filter_bar.addWidget(self._btn_refresh)

        root.addLayout(filter_bar)

        # ── Tableau des factures orphelines ──────────────────────────────────
        cols = [
            "Dossier", "Sens", "N° Facture", "Date",
            "Nom tiers non enregistré", "Type", "Total HT (D)", "Total TTC (D)", "Période"
        ]
        self._table = QTableWidget()
        self._table.setColumnCount(len(cols))
        self._table.setHorizontalHeaderLabels(cols)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.verticalHeader().setVisible(False)
        self._table.doubleClicked.connect(self._on_table_double_clicked)
        self._table.itemSelectionChanged.connect(self._update_action_buttons)
        apply_table_theme(self._table)

        h = self._table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(8, QHeaderView.ResizeMode.ResizeToContents)

        root.addWidget(self._table, stretch=1)

        # ── Barre de statut & totaux ─────────────────────────────────────────
        stat_bar = QHBoxLayout()
        self._lbl_status = QLabel("0 facture(s) sans tiers enregistré")
        self._lbl_status.setStyleSheet(f"font-weight:600; color:{COLORS['text_primary']};")
        stat_bar.addWidget(self._lbl_status)
        stat_bar.addStretch()
        root.addLayout(stat_bar)

        # ── Barre d'actions en bas ───────────────────────────────────────────
        btn_bar = QHBoxLayout()
        btn_bar.setSpacing(10)

        self._btn_creer_tiers = QPushButton("➕ Créer fiche tiers")
        self._btn_creer_tiers.setToolTip("Créer la fiche tiers avec ce nom et l'associer à la facture")
        self._btn_creer_tiers.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['success']};
                color: white;
                font-weight: 600;
                border-radius: 6px;
                padding: 7px 16px;
            }}
            QPushButton:hover {{ background-color: {COLORS.get('success_hover', '#16A34A')}; }}
            QPushButton:disabled {{ background-color: #cbd5e1; color: #94a3b8; }}
        """)
        self._btn_creer_tiers.clicked.connect(self._creer_tiers_pour_facture)
        self._btn_creer_tiers.setEnabled(False)
        btn_bar.addWidget(self._btn_creer_tiers)

        self._btn_lier_tiers = QPushButton("🔗 Lier à un tiers existant")
        self._btn_lier_tiers.setToolTip("Sélectionner un tiers existant dans le fichier pour l'associer à cette facture")
        self._btn_lier_tiers.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['primary']};
                color: white;
                font-weight: 600;
                border-radius: 6px;
                padding: 7px 16px;
            }}
            QPushButton:hover {{ background-color: {COLORS.get('primary_hover', '#2563EB')}; }}
            QPushButton:disabled {{ background-color: #cbd5e1; color: #94a3b8; }}
        """)
        self._btn_lier_tiers.clicked.connect(self._lier_tiers_existant)
        self._btn_lier_tiers.setEnabled(False)
        btn_bar.addWidget(self._btn_lier_tiers)

        self._btn_open_facture = QPushButton("✏️ Ouvrir la facture")
        self._btn_open_facture.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS.get('surface_alt', '#f1f5f9')};
                color: {COLORS['text_primary']};
                border: 1px solid {COLORS['border']};
                font-weight: 600;
                border-radius: 6px;
                padding: 7px 14px;
            }}
            QPushButton:hover {{ background-color: {COLORS.get('surface_hover', '#e2e8f0')}; }}
            QPushButton:disabled {{ color: #94a3b8; }}
        """)
        self._btn_open_facture.clicked.connect(self._open_selected_facture)
        self._btn_open_facture.setEnabled(False)
        btn_bar.addWidget(self._btn_open_facture)

        btn_bar.addStretch()

        btn_close = QPushButton("Fermer")
        btn_close.setFixedWidth(100)
        btn_close.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS.get('surface_alt', '#f1f5f9')};
                color: {COLORS['text_primary']};
                border: 1px solid {COLORS['border']};
                border-radius: 6px;
                padding: 7px 16px;
            }}
            QPushButton:hover {{ background-color: {COLORS.get('surface_hover', '#e2e8f0')}; }}
        """)
        btn_close.clicked.connect(self.accept)
        btn_bar.addWidget(btn_close)

        root.addLayout(btn_bar)

    def _load_data(self):
        """Charge toutes les factures orphelines depuis la base de données."""
        self._items_cache.clear()
        try:
            from compat_bridge import get_current_user
            from permissions_manager import can_access_societe
            _cur_user = get_current_user()
            with self._get_session() as session:
                soc_dict = {s.id: s.raison_sociale for s in session.query(Societe).all()}
                existing_tiers_ids = set(row[0] for row in session.query(Tiers.id).all())

                # 1. Factures Achat sans tiers
                achats = session.query(
                    FactureAchat, DeclarationMensuelle.mois, DeclarationMensuelle.annee
                ).outerjoin(
                    DeclarationMensuelle, FactureAchat.declaration_id == DeclarationMensuelle.id
                ).all()

                for fa, mois, annee in achats:
                    if not can_access_societe(_cur_user, fa.societe_id):
                        continue
                    tiers_id = fa.fournisseur_tiers_id
                    if tiers_id is None or tiers_id not in existing_tiers_ids:
                        nom = fa.fournisseur or "—"
                        self._items_cache.append({
                            "id": fa.id,
                            "sens": "Achat",
                            "societe_id": fa.societe_id,
                            "dossier": soc_dict.get(fa.societe_id, f"Société #{fa.societe_id}"),
                            "numero": fa.facture_numero or "—",
                            "date": fa.date_facture.strftime("%d/%m/%Y") if fa.date_facture else "—",
                            "tiers_nom": nom,
                            "type_facture": getattr(fa, 'type_facture', 'Normal'),
                            "total_ht": float(fa.total_ht or 0.0),
                            "total_tva": float(fa.total_tva or 0.0),
                            "total_ttc": float(fa.total_ttc or 0.0),
                            "periode": f"{mois:02d}/{annee}" if mois and annee else "—",
                            "declaration_id": fa.declaration_id,
                            "obj": fa
                        })

                # 2. Factures Vente sans tiers
                ventes = session.query(
                    FactureVente, DeclarationMensuelle.mois, DeclarationMensuelle.annee
                ).outerjoin(
                    DeclarationMensuelle, FactureVente.declaration_id == DeclarationMensuelle.id
                ).all()

                for fv, mois, annee in ventes:
                    if not can_access_societe(_cur_user, fv.societe_id):
                        continue
                    tiers_id = fv.client_tiers_id
                    if tiers_id is None or tiers_id not in existing_tiers_ids:
                        nom = fv.client or "—"
                        self._items_cache.append({
                            "id": fv.id,
                            "sens": "Vente",
                            "societe_id": fv.societe_id,
                            "dossier": soc_dict.get(fv.societe_id, f"Société #{fv.societe_id}"),
                            "numero": fv.facture_numero or "—",
                            "date": fv.date_facture.strftime("%d/%m/%Y") if fv.date_facture else "—",
                            "tiers_nom": nom,
                            "type_facture": getattr(fv, 'type_facture', 'Normal'),
                            "total_ht": float(fv.total_ht or 0.0),
                            "total_tva": float(fv.total_tva or 0.0),
                            "total_ttc": float(fv.total_ttc or 0.0),
                            "periode": f"{mois:02d}/{annee}" if mois and annee else "—",
                            "declaration_id": fv.declaration_id,
                            "obj": fv
                        })

            self._apply_filters()
        except Exception as e:
            logger.error(f"Erreur chargement factures sans tiers: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible de charger les factures sans tiers : {e}")

    def _apply_filters(self):
        """Filtre les données en cache et met à jour l'affichage de la table."""
        soc_filter = self._combo_soc.currentData()
        sens_filter = self._combo_sens.currentIndex() # 0: Tous, 1: Achats, 2: Ventes
        query = self._txt_search.text().strip().lower()

        filtered = []
        for item in self._items_cache:
            if soc_filter is not None and item["societe_id"] != soc_filter:
                continue
            if sens_filter == 1 and item["sens"] != "Achat":
                continue
            if sens_filter == 2 and item["sens"] != "Vente":
                continue
            if query:
                nom_match = query in item["tiers_nom"].lower()
                num_match = query in item["numero"].lower()
                dossier_match = query in item["dossier"].lower()
                if not (nom_match or num_match or dossier_match):
                    continue
            filtered.append(item)

        self._displayed_items = filtered
        self._table.setRowCount(0)

        tot_ht = 0.0
        tot_ttc = 0.0

        for it in filtered:
            row = self._table.rowCount()
            self._table.insertRow(row)

            sens_str = "📉 Achat" if it["sens"] == "Achat" else "📈 Vente"
            ht = it["total_ht"]
            ttc = it["total_ttc"]
            tot_ht += ht
            tot_ttc += ttc

            cells = [
                QTableWidgetItem(it["dossier"]),
                QTableWidgetItem(sens_str),
                QTableWidgetItem(it["numero"]),
                QTableWidgetItem(it["date"]),
                QTableWidgetItem(it["tiers_nom"]),
                QTableWidgetItem(it["type_facture"]),
                QTableWidgetItem(f"{ht:,.3f}".replace(",", " ")),
                QTableWidgetItem(f"{ttc:,.3f}".replace(",", " ")),
                QTableWidgetItem(it["periode"])
            ]

            # Alignements
            cells[1].setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cells[2].setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cells[3].setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cells[5].setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cells[6].setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cells[7].setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cells[8].setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            # Couleurs
            if it["sens"] == "Achat":
                cells[1].setForeground(QColor(COLORS.get('primary', '#2563EB')))
            else:
                cells[1].setForeground(QColor(COLORS['success']))

            if it["type_facture"] == "Avoir":
                cells[5].setForeground(QColor(COLORS.get('danger', '#EF4444')))

            for c, cell in enumerate(cells):
                self._table.setItem(row, c, cell)

        self._lbl_status.setText(
            f"{len(filtered)} facture(s) sans tiers enregistré   |   "
            f"Total HT : {tot_ht:,.3f} D   |   Total TTC : {tot_ttc:,.3f} D".replace(",", " ")
        )
        self._update_action_buttons()

    def _get_selected_item(self) -> Optional[Dict[str, Any]]:
        row = self._table.currentRow()
        if 0 <= row < len(self._displayed_items):
            return self._displayed_items[row]
        return None

    def _update_action_buttons(self):
        item = self._get_selected_item()
        has_sel = item is not None
        self._btn_creer_tiers.setEnabled(has_sel)
        self._btn_lier_tiers.setEnabled(has_sel)
        self._btn_open_facture.setEnabled(has_sel)

    def _on_table_double_clicked(self):
        self._open_selected_facture()

    def _open_selected_facture(self):
        item = self._get_selected_item()
        if not item:
            return

        try:
            if item["sens"] == "Achat":
                from achat_facture_dialog_qt import AchatFactureDialogQt
                with self._get_session() as session:
                    fac = session.query(FactureAchat).filter_by(id=item["id"]).first()
                    if not fac:
                        return
                    dlg = AchatFactureDialogQt(
                        self, self.db_manager, item["declaration_id"],
                        facture=fac, callback_save=lambda _: self._load_data()
                    )
                    dlg.exec()
            else:
                from vente_facture_dialog_qt import VenteFactureDialogQt
                with self._get_session() as session:
                    fac = session.query(FactureVente).filter_by(id=item["id"]).first()
                    if not fac:
                        return
                    dlg = VenteFactureDialogQt(
                        self, self.db_manager, item["declaration_id"],
                        facture=fac, callback_save=lambda _: self._load_data()
                    )
                    dlg.exec()
        except Exception as e:
            logger.error(f"Erreur ouverture facture: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'ouvrir la facture : {e}")

    def _creer_tiers_pour_facture(self):
        """Ouvre le dialogue de création de tiers pré-rempli et associe la facture à la création."""
        item = self._get_selected_item()
        if not item:
            return

        nom_tiers = item["tiers_nom"]
        sens = item["sens"]
        soc_id = item["societe_id"]
        type_tt = TypeTiers.FOURNISSEUR if sens == "Achat" else TypeTiers.CLIENT

        try:
            from tiers_dialogs_qt import TiersCreateDialogQt
            dlg = TiersCreateDialogQt(
                self, self.db_manager,
                type_tiers=type_tt,
                societe_id=soc_id,
                default_nom=nom_tiers if nom_tiers != "—" else ""
            )
            if dlg.exec() == TiersCreateDialogQt.DialogCode.Accepted and dlg.created_tiers:
                created_id = dlg.created_tiers.id

                # Proposer de lier toutes les factures avec le même nom
                same_name_count = sum(
                    1 for it in self._items_cache
                    if it["sens"] == sens and it["tiers_nom"].strip().lower() == nom_tiers.strip().lower()
                )

                link_all = True
                if same_name_count > 1:
                    reply = QMessageBox.question(
                        self, "Associer en lot",
                        f"La fiche tiers '{dlg.created_tiers.nom}' a été créée avec succès.\n\n"
                        f"Il y a {same_name_count} factures au nom de '{nom_tiers}'.\n"
                        f"Voulez-vous associer l'ensemble de ces factures à ce tiers ?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                    )
                    link_all = (reply == QMessageBox.StandardButton.Yes)

                self._apply_tiers_link(
                    item["id"], sens, created_id,
                    nom_batch=nom_tiers if link_all else None
                )
        except Exception as e:
            logger.error(f"Erreur création tiers pour facture: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Erreur lors de la création du tiers : {e}")

    def _lier_tiers_existant(self):
        """Ouvre la recherche de tiers pour associer un tiers existant à cette facture."""
        item = self._get_selected_item()
        if not item:
            return

        sens = item["sens"]
        type_tt = TypeTiers.FOURNISSEUR if sens == "Achat" else TypeTiers.CLIENT

        try:
            from tiers_dialogs_qt import TiersSearchDialogQt
            dlg = TiersSearchDialogQt(
                self, self.db_manager,
                type_tiers=type_tt,
                societe_id=item["societe_id"],
                mode="select"
            )
            if dlg.exec() == TiersSearchDialogQt.DialogCode.Accepted and dlg.selected_tiers:
                tier_id = dlg.selected_tiers.id
                tier_nom = dlg.selected_tiers.nom
                nom_facture = item["tiers_nom"]

                same_name_count = sum(
                    1 for it in self._items_cache
                    if it["sens"] == sens and it["tiers_nom"].strip().lower() == nom_facture.strip().lower()
                )

                link_all = False
                if same_name_count > 1 and nom_facture != "—":
                    reply = QMessageBox.question(
                        self, "Associer en lot",
                        f"Associer à : {tier_nom} (ID: {tier_id})\n\n"
                        f"Il y a {same_name_count} factures portant le nom '{nom_facture}'.\n"
                        f"Voulez-vous associer l'ensemble de ces factures à ce tiers ?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                    )
                    link_all = (reply == QMessageBox.StandardButton.Yes)

                self._apply_tiers_link(
                    item["id"], sens, tier_id,
                    nom_batch=nom_facture if link_all else None
                )
        except Exception as e:
            logger.error(f"Erreur liaison tiers existant: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Erreur lors de la liaison du tiers : {e}")

    def _apply_tiers_link(self, fac_id: int, sens: str, tier_id: int, nom_batch: Optional[str] = None):
        """Met à jour en base les identifiants de tiers pour une ou plusieurs factures."""
        try:
            with self._get_session() as session:
                if sens == "Achat":
                    if nom_batch:
                        session.query(FactureAchat).filter(
                            FactureAchat.fournisseur == nom_batch
                        ).update({FactureAchat.fournisseur_tiers_id: tier_id}, synchronize_session=False)
                    else:
                        fa = session.query(FactureAchat).filter_by(id=fac_id).first()
                        if fa:
                            fa.fournisseur_tiers_id = tier_id
                else:
                    if nom_batch:
                        session.query(FactureVente).filter(
                            FactureVente.client == nom_batch
                        ).update({FactureVente.client_tiers_id: tier_id}, synchronize_session=False)
                    else:
                        fv = session.query(FactureVente).filter_by(id=fac_id).first()
                        if fv:
                            fv.client_tiers_id = tier_id

                session.commit()

            styled_info(self, "Succès", "Facture(s) associée(s) au tiers avec succès.")
            self._load_data()
        except Exception as e:
            logger.error(f"Erreur application liaison tiers: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Erreur lors de la mise à jour en base : {e}")
