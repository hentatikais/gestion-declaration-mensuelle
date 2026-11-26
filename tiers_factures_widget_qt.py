# -*- coding: utf-8 -*-
# tiers_factures_widget_qt.py
"""
Widget et Dialogue affichant la liste des factures associées à un tiers avec filtres (Remarque 10).
Accessible depuis la fiche tiers (onglet) ou depuis le fichier des tiers.
"""

from __future__ import annotations
import logging
from typing import Optional, Any, List, Dict
from datetime import datetime

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QComboBox, QLineEdit,
    QHeaderView, QAbstractItemView, QFrame, QSizePolicy, QDialog
)
from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QColor, QFont

from base_dialog_qt import BaseDialogQt
from theme_qt import COLORS, apply_table_theme
from msgbox_qt import styled_critical
from models import FactureAchat, FactureVente, Tiers, Societe, DeclarationMensuelle, RetenueDetail

logger = logging.getLogger(__name__)


class TiersFacturesWidget(QWidget):
    """
    Widget affichant les factures associées à un tiers spécifique, avec filtres.
    """

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager: Any,
        tiers_id: int,
        tiers_nom: str = "",
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.tiers_id = tiers_id
        self.tiers_nom = tiers_nom
        self._all_invoices: List[Dict[str, Any]] = []

        self._build_ui()
        self.load_data()

    def _get_session(self):
        session = self.db_manager.get_session()
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB")
        return session

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(10, 10, 10, 10)
        vl.setSpacing(8)

        # ── Barre de filtres ──────────────────────────────────────────────────
        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(8)

        filter_bar.addWidget(QLabel("Sens :"))
        self._combo_sens = QComboBox()
        self._combo_sens.addItems(["Toutes les factures", "Achats (Fournisseur)", "Ventes (Client)"])
        self._combo_sens.currentIndexChanged.connect(self._apply_filters)
        filter_bar.addWidget(self._combo_sens)

        filter_bar.addWidget(QLabel("Dossier :"))
        self._combo_soc = QComboBox()
        self._combo_soc.addItem("Tous les dossiers", None)
        try:
            with self._get_session() as session:
                socs = session.query(Societe).order_by(Societe.raison_sociale).all()
                for s in socs:
                    self._combo_soc.addItem(f"📁 {s.raison_sociale}", s.id)
        except Exception as e:
            logger.debug(f"TiersFacturesWidget combo soc: {e}")
        self._combo_soc.currentIndexChanged.connect(self._apply_filters)
        filter_bar.addWidget(self._combo_soc)

        filter_bar.addWidget(QLabel("Recherche :"))
        self._txt_search = QLineEdit()
        self._txt_search.setPlaceholderText("N° facture...")
        self._txt_search.textChanged.connect(self._apply_filters)
        filter_bar.addWidget(self._txt_search, stretch=1)

        self._btn_refresh = QPushButton("🔄 Actualiser")
        self._btn_refresh.clicked.connect(self.load_data)
        filter_bar.addWidget(self._btn_refresh)

        vl.addLayout(filter_bar)

        # ── Tableau des factures ──────────────────────────────────────────────
        cols = [
            "Dossier", "Sens", "N° Facture", "Date",
            "Type", "Total HT (D)", "Total TVA (D)", "Total TTC (D)", "Période", "Retenue RS"
        ]
        self._table = QTableWidget()
        self._table.setColumnCount(len(cols))
        self._table.setHorizontalHeaderLabels(cols)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.verticalHeader().setVisible(False)
        self._table.doubleClicked.connect(self._open_selected_facture)
        self._table.itemSelectionChanged.connect(self._update_btn_state)
        apply_table_theme(self._table)

        h = self._table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(9, QHeaderView.ResizeMode.ResizeToContents)

        vl.addWidget(self._table, stretch=1)

        # ── Barre de résumé / totaux ──────────────────────────────────────────
        stat_bar = QHBoxLayout()
        self._lbl_totals = QLabel("0 facture(s) | Total HT : 0.000 D | Total TTC : 0.000 D")
        self._lbl_totals.setStyleSheet(f"font-weight:600; color:{COLORS['text_primary']};")
        stat_bar.addWidget(self._lbl_totals)
        stat_bar.addStretch()

        self._btn_open = QPushButton("✏️ Ouvrir la facture")
        self._btn_open.setEnabled(False)
        self._btn_open.clicked.connect(self._open_selected_facture)
        stat_bar.addWidget(self._btn_open)

        vl.addLayout(stat_bar)

    def set_tiers_id(self, tiers_id: int, tiers_nom: str = ""):
        self.tiers_id = tiers_id
        self.tiers_nom = tiers_nom
        self.load_data()

    def load_data(self):
        """Récupère toutes les factures liées à ce tiers (achats & ventes)."""
        if not self.tiers_id:
            self._all_invoices = []
            self._apply_filters()
            return

        self._all_invoices.clear()
        try:
            with self._get_session() as session:
                soc_dict = {s.id: s.raison_sociale for s in session.query(Societe).all()}

                # Factures d'achat
                achats = session.query(
                    FactureAchat, DeclarationMensuelle.mois, DeclarationMensuelle.annee
                ).outerjoin(
                    DeclarationMensuelle, FactureAchat.declaration_id == DeclarationMensuelle.id
                ).filter(
                    FactureAchat.fournisseur_tiers_id == self.tiers_id
                ).all()

                for fa, mois, annee in achats:
                    # Récupérer le détail de retenue associé à la facture
                    rd = None
                    if fa.retenue_detail_id:
                        rd = session.query(RetenueDetail).filter_by(id=fa.retenue_detail_id).first()
                    rs_taux = float(rd.taux_retenue or 0.0) if rd else None
                    rs_montant = float(rd.montant_retenue or 0.0) if rd else None
                    self._all_invoices.append({
                        "id": fa.id,
                        "sens": "Achat",
                        "societe_id": fa.societe_id,
                        "dossier": soc_dict.get(fa.societe_id, f"Société #{fa.societe_id}"),
                        "numero": fa.facture_numero or "—",
                        "date": fa.date_facture.strftime("%d/%m/%Y") if fa.date_facture else "—",
                        "type": getattr(fa, 'type_facture', 'Normal'),
                        "ht": float(fa.total_ht or 0.0),
                        "tva": float(fa.total_tva or 0.0),
                        "ttc": float(fa.total_ttc or 0.0),
                        "periode": f"{mois:02d}/{annee}" if mois and annee else "—",
                        "declaration_id": fa.declaration_id,
                        "rs_taux": rs_taux,
                        "rs_montant": rs_montant,
                        "montant_paye": float(getattr(fa, 'montant_paye', 0.0) or 0.0),
                    })

                # Factures de vente
                ventes = session.query(
                    FactureVente, DeclarationMensuelle.mois, DeclarationMensuelle.annee
                ).outerjoin(
                    DeclarationMensuelle, FactureVente.declaration_id == DeclarationMensuelle.id
                ).filter(
                    FactureVente.client_tiers_id == self.tiers_id
                ).all()

                for fv, mois, annee in ventes:
                    self._all_invoices.append({
                        "id": fv.id,
                        "sens": "Vente",
                        "societe_id": fv.societe_id,
                        "dossier": soc_dict.get(fv.societe_id, f"Société #{fv.societe_id}"),
                        "numero": fv.facture_numero or "—",
                        "date": fv.date_facture.strftime("%d/%m/%Y") if fv.date_facture else "—",
                        "type": getattr(fv, 'type_facture', 'Normal'),
                        "ht": float(fv.total_ht or 0.0),
                        "tva": float(fv.total_tva or 0.0),
                        "ttc": float(fv.total_ttc or 0.0),
                        "periode": f"{mois:02d}/{annee}" if mois and annee else "—",
                        "declaration_id": fv.declaration_id,
                        "rs_taux": None,
                        "rs_montant": None,
                        "montant_paye": float(getattr(fv, 'montant_paye', 0.0) or 0.0),
                    })

            self._apply_filters()
        except Exception as e:
            logger.error(f"Erreur chargement factures tiers {self.tiers_id}: {e}", exc_info=True)

    def _apply_filters(self):
        sens_idx = self._combo_sens.currentIndex() # 0: Tous, 1: Achats, 2: Ventes
        soc_id = self._combo_soc.currentData()
        q = self._txt_search.text().strip().lower()

        filtered = []
        for it in self._all_invoices:
            if sens_idx == 1 and it["sens"] != "Achat":
                continue
            if sens_idx == 2 and it["sens"] != "Vente":
                continue
            if soc_id is not None and it["societe_id"] != soc_id:
                continue
            if q and (q not in it["numero"].lower() and q not in it["dossier"].lower()):
                continue
            filtered.append(it)

        self._displayed_items = filtered
        self._table.setRowCount(0)

        tot_ht = 0.0
        tot_tva = 0.0
        tot_ttc = 0.0
        tot_rs = 0.0
        tot_paye = 0.0

        for it in filtered:
            row = self._table.rowCount()
            self._table.insertRow(row)

            sens_str = "📉 Achat" if it["sens"] == "Achat" else "📈 Vente"
            ht = it["ht"]
            tva = it["tva"]
            ttc = it["ttc"]
            tot_ht += ht
            tot_tva += tva
            tot_ttc += ttc
            tot_rs += float(it.get("rs_montant") or 0.0)
            tot_paye += float(it.get("montant_paye", 0.0) or 0.0)

            cells = [
                QTableWidgetItem(it["dossier"]),
                QTableWidgetItem(sens_str),
                QTableWidgetItem(it["numero"]),
                QTableWidgetItem(it["date"]),
                QTableWidgetItem(it["type"]),
                QTableWidgetItem(f"{ht:,.3f}".replace(",", " ")),
                QTableWidgetItem(f"{tva:,.3f}".replace(",", " ")),
                QTableWidgetItem(f"{ttc:,.3f}".replace(",", " ")),
                QTableWidgetItem(it["periode"]),
            ]

            # ── Colonne Retenue RS ───────────────────────────────────────
            rs_taux = it.get("rs_taux")
            rs_montant = it.get("rs_montant")
            if rs_taux is not None:
                rs_str = f"✅ {rs_taux * 100:.1f}% → {rs_montant:,.3f} D".replace(",", " ")
                rs_item = QTableWidgetItem(rs_str)
                rs_item.setForeground(QColor(COLORS.get("success", "#16a34a")))
            elif it["sens"] == "Achat":
                rs_str = "⬜ Non appliquée"
                rs_item = QTableWidgetItem(rs_str)
                rs_item.setForeground(QColor(COLORS.get("text_secondary", "#64748b")))
            else:
                rs_str = "—"
                rs_item = QTableWidgetItem(rs_str)
                rs_item.setForeground(QColor(COLORS.get("text_secondary", "#64748b")))
            rs_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cells.append(rs_item)

            cells[1].setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cells[2].setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cells[3].setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cells[4].setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cells[5].setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cells[6].setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cells[7].setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cells[8].setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            if it["sens"] == "Achat":
                cells[1].setForeground(QColor(COLORS.get('primary', '#2563EB')))
            else:
                cells[1].setForeground(QColor(COLORS['success']))

            if it["type"] == "Avoir":
                cells[4].setForeground(QColor(COLORS.get('danger', '#EF4444')))

            for c, cell in enumerate(cells):
                self._table.setItem(row, c, cell)

        solde_impaye = max(0.0, round(tot_ttc - tot_rs - tot_paye, 3))
        rs_part = f"RS : {tot_rs:,.3f} D   |   " if tot_rs > 0.0005 else ""
        self._lbl_totals.setText(
            f"{len(filtered)} facture(s)   |   "
            f"Total HT : {tot_ht:,.3f} D   |   "
            f"Total TVA : {tot_tva:,.3f} D   |   "
            f"Total TTC : {tot_ttc:,.3f} D   |   "
            f"{rs_part}"
            f"Payé : {tot_paye:,.3f} D   |   "
            f"Solde : {solde_impaye:,.3f} D".replace(",", " ")
        )
        self._update_btn_state()

    def _update_btn_state(self):
        has_sel = self._table.currentRow() >= 0
        self._btn_open.setEnabled(has_sel)

    def _open_selected_facture(self):
        row = self._table.currentRow()
        if row < 0 or row >= len(self._displayed_items):
            return

        it = self._displayed_items[row]
        try:
            if it["sens"] == "Achat":
                from achat_facture_dialog_qt import AchatFactureDialogQt
                with self._get_session() as session:
                    fac = session.query(FactureAchat).filter_by(id=it["id"]).first()
                    if not fac:
                        return
                    dlg = AchatFactureDialogQt(
                        self, self.db_manager, it["declaration_id"],
                        facture=fac, callback_save=lambda _: self.load_data()
                    )
                    dlg.exec()
            else:
                from vente_facture_dialog_qt import VenteFactureDialogQt
                with self._get_session() as session:
                    fac = session.query(FactureVente).filter_by(id=it["id"]).first()
                    if not fac:
                        return
                    dlg = VenteFactureDialogQt(
                        self, self.db_manager, it["declaration_id"],
                        facture=fac, callback_save=lambda _: self.load_data()
                    )
                    dlg.exec()
        except Exception as e:
            logger.error(f"Erreur ouverture facture: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'ouvrir la facture : {e}")


class TiersFacturesDialogQt(BaseDialogQt):
    """
    Dialogue modal affichant la liste des factures d'un tiers avec navigation par flèches.
    """

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager: Any,
        tiers_id: Any,
        tiers_nom: str = "",
        all_tiers_ids: Optional[Any] = None,
        current_index: Optional[int] = None,
    ):
        self.tiers_id = tiers_id
        self.tiers_nom = tiers_nom
        self._nav_ids: List[int] = [int(x) for x in all_tiers_ids if x is not None] if all_tiers_ids else []
        self._nav_index: int = current_index if current_index is not None else (-1)
        if self._nav_ids and self.tiers_id in self._nav_ids:
            self._nav_index = self._nav_ids.index(self.tiers_id)
        elif self.tiers_id and not self._nav_ids:
            self._nav_ids = [self.tiers_id]
            self._nav_index = 0

        title = f"📄 Factures associées — {tiers_nom}" if tiers_nom else "📄 Factures du tiers"
        super().__init__(parent, db_manager, title, modal=True)
        self.resize(980, 600)

        root = self._root_layout
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        # ── Barre de Navigation entre Fournisseurs par flèches ──
        if len(self._nav_ids) > 1:
            nav_bar = QHBoxLayout()
            nav_bar.setSpacing(8)

            self._btn_prev = QPushButton("◀ Fournisseur précédent")
            self._btn_prev.setToolTip("Fournisseur précédent (Alt+Gauche ou PageUp)")
            self._btn_prev.setStyleSheet(f"""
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
            self._btn_prev.clicked.connect(lambda: self._navigate(-1))

            self._lbl_nav = QLabel(f"📍 {self._nav_index + 1} / {len(self._nav_ids)} : {self.tiers_nom}")
            self._lbl_nav.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._lbl_nav.setStyleSheet(f"""
                QLabel {{
                    background-color: {COLORS.get('surface_alt', '#f1f5f9')};
                    border: 1px solid {COLORS['border']};
                    border-radius: 6px;
                    padding: 5px 14px;
                    font-weight: 600;
                    font-size: 10pt;
                    color: {COLORS['text_primary']};
                }}
            """)

            self._btn_next = QPushButton("Fournisseur suivant ▶")
            self._btn_next.setToolTip("Fournisseur suivant (Alt+Droite ou PageDown)")
            self._btn_next.setStyleSheet(f"""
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
            self._btn_next.clicked.connect(lambda: self._navigate(1))

            nav_bar.addWidget(self._btn_prev)
            nav_bar.addWidget(self._lbl_nav, stretch=1)
            nav_bar.addWidget(self._btn_next)
            root.addLayout(nav_bar)
            self._update_nav_state()

        self._widget = TiersFacturesWidget(self, db_manager, tiers_id, tiers_nom)
        root.addWidget(self._widget, stretch=1)

        btn_bar = QHBoxLayout()
        btn_bar.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setFixedWidth(100)
        btn_close.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['primary']};
                color: white;
                font-weight: 600;
                border-radius: 6px;
                padding: 6px 16px;
            }}
            QPushButton:hover {{ background-color: {COLORS.get('primary_hover', '#2563EB')}; }}
        """)
        btn_close.clicked.connect(self.accept)
        btn_bar.addWidget(btn_close)
        root.addLayout(btn_bar)

    def _navigate(self, step: int):
        new_idx = self._nav_index + step
        if not self._nav_ids or new_idx < 0 or new_idx >= len(self._nav_ids):
            return
        self._nav_index = new_idx
        self.tiers_id = self._nav_ids[new_idx]
        try:
            with self._get_session() as session:
                t = session.query(Tiers).filter_by(id=self.tiers_id).first()
                if t:
                    self.tiers_nom = t.nom or ""
        except Exception as e:
            logger.debug(f"TiersFacturesDialogQt nav: {e}")
        self._widget.set_tiers_id(self.tiers_id, self.tiers_nom)
        self.setWindowTitle(f"📄 Factures associées — {self.tiers_nom}")
        self._update_nav_state()

    def _update_nav_state(self):
        if hasattr(self, '_lbl_nav'):
            self._lbl_nav.setText(f"📍 {self._nav_index + 1} / {len(self._nav_ids)} : {self.tiers_nom}")
        if hasattr(self, '_btn_prev'):
            self._btn_prev.setEnabled(self._nav_index > 0)
        if hasattr(self, '_btn_next'):
            self._btn_next.setEnabled(self._nav_index < len(self._nav_ids) - 1)

    def keyPressEvent(self, event):
        if hasattr(self, '_nav_ids') and len(self._nav_ids) > 1:
            if event.modifiers() & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ControlModifier):
                if event.key() == Qt.Key.Key_Left:
                    self._navigate(-1)
                    event.accept()
                    return
                elif event.key() == Qt.Key.Key_Right:
                    self._navigate(1)
                    event.accept()
                    return
            elif event.key() == Qt.Key.Key_PageUp:
                self._navigate(-1)
                event.accept()
                return
            elif event.key() == Qt.Key.Key_PageDown:
                self._navigate(1)
                event.accept()
                return
        super().keyPressEvent(event)
