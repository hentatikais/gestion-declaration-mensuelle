# -*- coding: utf-8 -*-
# tej_dashboard_dialog_qt.py
"""
Tableau de bord centralisé des dépôts TEJ d'une société.
Extrait de export_tej.py pour alléger le module principal.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import webbrowser
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, Dict, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import msgbox_qt
from constants import MOIS_NOMS
from theme_qt import COLORS

def styled_info(*args, **kwargs):
    return msgbox_qt.styled_info(*args, **kwargs)

def styled_warning(*args, **kwargs):
    return msgbox_qt.styled_warning(*args, **kwargs)

def styled_critical(*args, **kwargs):
    return msgbox_qt.styled_critical(*args, **kwargs)

def styled_question(*args, **kwargs):
    return msgbox_qt.styled_question(*args, **kwargs)

from export_tej import (
    TejExportDialog,
    TejXmlExporter,
    marquer_retenues_deposees_tej,
    parse_matricule_fiscal,
    reconstruct_xml_from_saved_state,
)

logger = logging.getLogger(__name__)


# ==================== DIALOGUE TABLEAU DE BORD TEJ ====================

class TejDashboardDialog(QDialog):
    """Tableau de bord centralisé de tous les dépôts TEJ d'une société.

    Affiche l'historique des fichiers XML générés avec leur statut,
    permet de marquer un dépôt comme 'Déposé sur TEJ' et de saisir
    manuellement un numéro de confirmation.
    """

    COL_ID       = 0
    COL_PERIODE  = 1
    COL_ACTE     = 2
    COL_DATE     = 3
    COL_FICHIER  = 4
    COL_STATUT   = 5
    COL_CONFIRM  = 6
    COL_NB_CERT  = 7
    COL_TOTAL_RS = 8
    COL_NOTES    = 9

    HEADERS = ["ID", "Période", "Acte", "Date dépôt", "Fichier", "Statut", "N° Confirmation", "Nb Certs", "Total RS (DT)", "Notes"]
    TEJ_URL = "https://tej.finances.gov.tn"

    def __init__(self, parent: Optional[QWidget], db_manager, societe_id: Optional[int] = None, declaration_id: Optional[int] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.declaration_id = declaration_id  # Filtre optionnel par déclaration
        self._retenues_modified: bool = False

        self.setWindowTitle("📊 Tableau de bord TEJ — Historique des dépôts")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(1180, 600)
        self.setModal(True)
        self._build_ui()
        self._load_data()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(14, 14, 14, 14)

        # En-tête
        lbl_title = QLabel("📊 Historique des dépôts TEJ")
        lbl_title.setStyleSheet("font-size: 13pt; font-weight: bold;")
        vl.addWidget(lbl_title)

        lbl_info = QLabel(
            "Suivi de tous les fichiers XML générés pour la plateforme TEJ. "
            "Mettez à jour le statut après dépôt sur la plateforme. "
            "Double-cliquez sur une ligne pour la rouvrir dans la fenêtre Export TEJ avec son état correspondant."
        )
        lbl_info.setWordWrap(True)
        vl.addWidget(lbl_info)

        # Tableau
        self._table = QTableWidget()
        self._table.setColumnCount(len(self.HEADERS))
        self._table.setHorizontalHeaderLabels(self.HEADERS)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setAlternatingRowColors(True)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.setColumnHidden(self.COL_ID, True)  # ID caché
        self._table.verticalHeader().setVisible(False)
        self._table.cellDoubleClicked.connect(self._on_row_double_clicked)
        vl.addWidget(self._table, stretch=1)

        # Barre d'actions (2 lignes compactes pour rester 100 % visible sur tous les écrans)
        bar1 = QHBoxLayout()
        bar1.setSpacing(6)
        bar2 = QHBoxLayout()
        bar2.setSpacing(6)

        def _make_btn(label: str, bg: str, hover: str, slot, tooltip: str = "", bold: bool = True) -> QPushButton:
            btn = QPushButton(label)
            if tooltip:
                btn.setToolTip(tooltip)
            w = "bold" if bold else "600"
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {bg};
                    color: #ffffff;
                    font-weight: {w};
                    font-size: 9pt;
                    padding: 6px 10px;
                    border-radius: 5px;
                    border: 1px solid rgba(0, 0, 0, 0.15);
                }}
                QPushButton:hover {{
                    background-color: {hover};
                }}
                QPushButton:pressed {{
                    background-color: {hover};
                    padding-top: 7px;
                    padding-bottom: 5px;
                }}
            """)
            if slot:
                btn.clicked.connect(slot)
            return btn

        self._btn_refresh = _make_btn("🔄 Actualiser", "#0284c7", "#0369a1", self._load_data, "Recharger la liste des dépôts TEJ")
        bar1.addWidget(self._btn_refresh)

        self._btn_mark_depose = _make_btn(
            "✅ Déposé sur TEJ && N° Confirmation",
            "#16a34a",
            "#15803d",
            self._mark_depose_and_confirm,
            "Marquer le dépôt comme « Déposé sur TEJ » et saisir obligatoirement son N° de confirmation en même temps",
        )
        bar1.addWidget(self._btn_mark_depose)
        self._btn_confirm_num = self._btn_mark_depose

        self._btn_import_accuse = _make_btn(
            "📄 Importer Accusé PDF",
            "#7c3aed",
            "#6d28d9",
            self._import_accuse_pdf,
            "Lire automatiquement un Accusé de Dépôt TEJ (PDF) pour marquer le dépôt comme « Déposé sur TEJ » avec sa Référence officielle",
        )
        bar1.addWidget(self._btn_import_accuse)

        self._btn_integrate_xml = _make_btn(
            "📥 Intégrer XML (Historique)",
            "#0f766e",
            "#0d9488",
            self._integrate_xml_to_history,
            "Intégrer un fichier XML TEJ existant dans l'historique des dépôts",
        )
        bar1.addWidget(self._btn_integrate_xml)

        self._btn_open_tej = _make_btn("🌐 Portail TEJ", "#2563eb", "#1d4ed8", lambda: webbrowser.open(self.TEJ_URL), f"Ouvrir la plateforme TEJ : {self.TEJ_URL}")
        bar1.addWidget(self._btn_open_tej)
        bar1.addStretch()

        self._btn_open_file = _make_btn("📄 Ouvrir XML", "#475569", "#334155", self._open_selected_file, "Ouvrir le fichier XML sélectionné")
        bar2.addWidget(self._btn_open_file)

        self._btn_open_folder = _make_btn("📂 Dossier", "#0d9488", "#0f766e", self._open_selected_folder, "Ouvrir le dossier contenant le fichier sélectionné")
        bar2.addWidget(self._btn_open_folder)

        self._btn_integrate_ret = _make_btn(
            "📑 Intégrer dans Retenues",
            "#0284c7",
            "#0369a1",
            self._integrate_selected_to_retenues,
            "Importer/intégrer les certificats du dépôt XML sélectionné (ou d'un fichier TEJ XML/Excel/CSV) dans l'onglet Retenues de la déclaration",
        )
        bar2.addWidget(self._btn_integrate_ret)

        bar2.addStretch()

        self._btn_delete = _make_btn("🗑️ Supprimer", "#dc2626", "#b91c1c", self._delete_selected, "Supprimer cette entrée de l'historique (le fichier sur disque est conservé)")
        bar2.addWidget(self._btn_delete)

        btn_close = _make_btn("Fermer", "#64748b", "#475569", self.reject, bold=False)
        bar2.addWidget(btn_close)

        vl.addLayout(bar1)
        vl.addLayout(bar2)

    def _load_data(self):
        """Charge les données desde tej_submission_log."""
        try:
            from models import TejSubmissionLog
            session = self.db_manager.get_session() if self.db_manager is not None else None
            if not session:
                return
            try:
                q = session.query(TejSubmissionLog)
                if self.declaration_id:
                    q = q.filter(TejSubmissionLog.declaration_id == self.declaration_id)
                elif self.societe_id:
                    q = q.filter(TejSubmissionLog.societe_id == self.societe_id)
                logs = q.order_by(TejSubmissionLog.date_soumission.desc()).all()

                self._table.clearSpans()
                if not logs:
                    self._table.setRowCount(1)
                    item = QTableWidgetItem("Aucun dépôt TEJ enregistré pour le moment. Cliquez sur 'Actualiser' ou effectuez un export XML.")
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    item.setForeground(QColor("#64748b"))
                    self._table.setItem(0, self.COL_PERIODE, item)
                    self._table.setSpan(0, self.COL_PERIODE, 1, len(self.HEADERS) - 1)
                    return

                self._table.setRowCount(len(logs))
                STATUT_COLORS = {
                    'Généré':          '#1e40af',
                    'Déposé sur TEJ':  '#15803d',
                    'Confirmé':        '#166534',
                    'Rejeté':          '#dc2626',
                }
                ACTE_LABELS = {0: '0 – Initial', 1: '1 – Rectificatif'}

                for row, log in enumerate(logs):
                    periode = ""
                    if log.annee and log.mois:
                        mois_nom = MOIS_NOMS.get(log.mois, f"M{log.mois}")
                        periode = f"{mois_nom} {log.annee}"

                    acte_label = ACTE_LABELS.get(log.acte_depot, str(log.acte_depot))
                    date_str = log.date_soumission.strftime("%d/%m/%Y %H:%M") if log.date_soumission else ""
                    total_str = f"{log.total_rs:.3f}" if log.total_rs else "0.000"

                    values = [
                        str(log.id),
                        periode,
                        acte_label,
                        date_str,
                        log.filename or "",
                        log.statut or "Généré",
                        log.confirmation_num or "",
                        str(log.nb_certificats or 0),
                        total_str,
                        log.notes or "",
                    ]
                    for col, val in enumerate(values):
                        item = QTableWidgetItem(val)
                        item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                        # Stocker le chemin complet dans col FICHIER (tooltip)
                        if col == self.COL_FICHIER:
                            item.setToolTip(log.filepath or "")
                        # Colorer la colonne Statut
                        if col == self.COL_STATUT:
                            color = STATUT_COLORS.get(val, '#374151')
                            item.setForeground(QColor(color))
                            f = item.font()
                            f.setBold(True)
                            item.setFont(f)
                        else:
                            item.setForeground(QColor("#0f172a"))
                        self._table.setItem(row, col, item)

                # Stocker les métadonnées de la ligne (COL_ID)
                for row, log in enumerate(logs):
                    id_item = self._table.item(row, self.COL_ID)
                    if id_item:
                        id_item.setData(Qt.ItemDataRole.UserRole, log.id)
                        id_item.setData(Qt.ItemDataRole.UserRole + 1, log.filepath)
                        id_item.setData(Qt.ItemDataRole.UserRole + 2, log.declaration_id)
                        id_item.setData(Qt.ItemDataRole.UserRole + 3, log.acte_depot)
                        id_item.setData(Qt.ItemDataRole.UserRole + 4, log.statut or "Généré")

                self._table.resizeColumnsToContents()
            finally:
                session.close()
        except Exception as e:
            logger.error(f"Erreur chargement dashboard TEJ : {e}", exc_info=True)

    def _load_log_xml_content(self, log_id: Optional[int]) -> Tuple[Optional[str], str]:
        """Charge (xml_content, filename) archivés en base pour un TejSubmissionLog."""
        if log_id is None:
            return None, ""
        try:
            from models import TejSubmissionLog
            session = self.db_manager.get_session() if self.db_manager is not None else None
            if not session:
                return None, ""
            try:
                lg = session.query(TejSubmissionLog).filter_by(id=log_id).first()
                if lg is not None:
                    return getattr(lg, "xml_content", None), str(lg.filename or "")
            finally:
                session.close()
        except Exception as e:
            logger.debug(f"_load_log_xml_content({log_id}): {e}")
        return None, ""

    def _on_row_double_clicked(self, row: int, _col: int) -> None:
        """Rouvre la déclaration sélectionnée dans la fenêtre Export TEJ avec l'état correspondant."""
        id_item = self._table.item(row, self.COL_ID)
        if not id_item:
            return
        log_id = id_item.data(Qt.ItemDataRole.UserRole)
        decl_id = id_item.data(Qt.ItemDataRole.UserRole + 2)
        if decl_id is None:
            return
        acte_raw = id_item.data(Qt.ItemDataRole.UserRole + 3)
        statut = str(id_item.data(Qt.ItemDataRole.UserRole + 4) or "").strip()
        xml_fp = id_item.data(Qt.ItemDataRole.UserRole + 1)
        xml_path = str(xml_fp).strip() if xml_fp else None
        xml_content_db, xml_db_name = self._load_log_xml_content(log_id)
        display_name = xml_db_name or (os.path.basename(xml_path) if xml_path else "Dépôt TEJ")

        # Si le dépôt a été importé directement depuis la plateforme TEJ (sans xml_content ni fichier disque),
        # reconstruire le XML des certificats effectivement déclarés depuis RetenueDetail afin d'afficher
        # le contenu déclaré exact (et non les factures non déclarées du mois / mois suivant).
        if not xml_content_db and not (xml_path and os.path.exists(xml_path)) and statut in ("Déposé sur TEJ", "Confirmé"):
            try:
                xml_rebuilt, _w = TejXmlExporter(self.db_manager).generate_xml(
                    int(decl_id),
                    acte_depot=int(acte_raw) if acte_raw is not None else 0,
                    force_retenues=True,
                    only_confirmed_tej=True,
                )
                if xml_rebuilt and xml_rebuilt.strip():
                    xml_content_db = xml_rebuilt
                    it_per = self._table.item(row, self.COL_PERIODE)
                    per_lbl = it_per.text().strip() if it_per else f"Décl #{decl_id}"
                    display_name = f"Dépôt TEJ confirmé — {per_lbl}"
            except Exception as _re_e:
                logger.debug(f"_on_row_double_clicked rebuild xml from retenues: {_re_e}")

        # Si le dépôt est déjà déposé/confirmé sur TEJ, passer en 1 - Rectificatif (un Initial confirmé ne peut plus être redéposé en Initial)
        if statut in ("Déposé sur TEJ", "Confirmé"):
            target_acte: Optional[int] = 1
        else:
            target_acte = int(acte_raw) if acte_raw is not None else 0

        parent_w = self.parent()
        if isinstance(parent_w, TejExportDialog) and parent_w.declaration_id == int(decl_id):
            parent_w._forced_acte_depot = target_acte
            self.accept()
            if target_acte == 1:
                parent_w._rb_rectif.setChecked(True)
            else:
                parent_w._rb_initial.setChecked(True)
            if xml_content_db:
                parent_w._restore_from_xml_content(xml_content_db, display_name=display_name)
                parent_w._populate_table()
            elif xml_path and os.path.exists(xml_path):
                parent_w._restore_from_xml_file(xml_path)
                parent_w._populate_table()
            parent_w._regenerate_preview()
            return

        try:
            dlg = TejExportDialog(
                self,
                self.db_manager,
                int(decl_id),
                initial_acte_depot=target_acte,
                initial_xml_path=xml_path,
                initial_xml_content=xml_content_db,
                initial_xml_name=display_name,
            )
            dlg.exec()
            self._load_data()
            self._notify_parent_export_dialog()
        except Exception as e:
            logger.error(f"TejDashboardDialog._on_row_double_clicked: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible de rouvrir la déclaration dans Export TEJ :\n{e}")

    def _selected_log_id(self) -> Optional[int]:
        """Retourne l'ID de la ligne sélectionnée, ou None."""
        rows = self._table.selectionModel().selectedRows()
        if not rows:
            styled_warning(self, "Sélection", "Veuillez sélectionner une ligne.")
            return None
        row = rows[0].row()
        item = self._table.item(row, self.COL_ID)
        if not item:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _selected_filepath(self) -> Optional[str]:
        """Retourne le filepath de la ligne sélectionnée."""
        rows = self._table.selectionModel().selectedRows()
        if not rows:
            return None
        row = rows[0].row()
        item = self._table.item(row, self.COL_ID)
        if not item:
            return None
        return item.data(Qt.ItemDataRole.UserRole + 1)

    def _update_log_field(self, log_id: int, **kwargs):
        """Met à jour des champs d'un TejSubmissionLog en base."""
        from models import TejSubmissionLog
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if not session:
            return
        try:
            log = session.query(TejSubmissionLog).filter_by(id=log_id).first()
            if log:
                for k, v in kwargs.items():
                    setattr(log, k, v)
                session.commit()
        finally:
            session.close()

    def _mark_as_depose(self):
        """Alias vers la saisie conjointe Déposé sur TEJ + N° de confirmation."""
        self._mark_depose_and_confirm()

    def _enter_confirmation_num(self):
        """Alias vers la saisie conjointe Déposé sur TEJ + N° de confirmation."""
        self._mark_depose_and_confirm()

    def _mark_depose_and_confirm(self):
        """Ouvre un dialogue unique imposant la saisie conjointe de « Déposé sur TEJ »
        et du « N° de confirmation TEJ » (condition requise pour passer les exports suivants en Rectificatif)."""
        from compat_bridge import require_write
        if not require_write(self):
            return
        log_id = self._selected_log_id()
        if log_id is None:
            return

        current_num = ""
        current_statut = ""
        current_acte = ""
        current_periode = ""
        row = self._table.currentRow()
        if row >= 0:
            it_per = self._table.item(row, self.COL_PERIODE)
            it_acte = self._table.item(row, self.COL_ACTE)
            it_st = self._table.item(row, self.COL_STATUT)
            it_conf = self._table.item(row, self.COL_CONFIRM)
            if it_per:
                current_periode = it_per.text().strip()
            if it_acte:
                current_acte = it_acte.text().strip()
            if it_st:
                current_statut = it_st.text().strip()
            if it_conf:
                current_num = it_conf.text().strip()

        from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QCheckBox
        from msgbox_qt import _get_colors, _btn_style
        colors = _get_colors()
        bg_surface = colors.get("surface", "#FFFFFF")
        txt_primary = colors.get("text_primary", "#0F172A")
        border_col = colors.get("border", "#CBD5E1")
        primary_col = colors.get("primary", "#3B82F6")

        dlg = QDialog(self)
        acte_title = f" — {current_acte}" if current_acte else ""
        dlg.setWindowTitle(f"Déposé sur TEJ & N° Confirmation{acte_title}")
        dlg.setMinimumWidth(470)
        dlg.setStyleSheet(f"""
            QDialog {{
                background-color: {bg_surface};
            }}
            QLabel, QCheckBox {{
                color: {txt_primary};
                background: transparent;
                font-size: 10pt;
            }}
            QLineEdit {{
                background-color: #FFFFFF;
                color: #0F172A;
                border: 1.5px solid {border_col};
                border-radius: 6px;
                padding: 7px 10px;
                font-size: 10.5pt;
            }}
            QLineEdit:focus {{
                border: 2px solid {primary_col};
            }}
        """)

        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)

        if current_acte or current_periode:
            lbl_ctx = QLabel(f"📋 <b>{current_acte or 'Dépôt TEJ'}</b>" + (f" · {current_periode}" if current_periode else ""))
            lbl_ctx.setStyleSheet(f"color: {COLORS['primary']}; font-size: 10pt;")
            lay.addWidget(lbl_ctx)

        chk_depose = QCheckBox("✅ Déposé sur la plateforme TEJ")
        chk_depose.setChecked(True if not current_statut or current_statut in ("Généré", "Déposé sur TEJ", "Confirmé") else False)
        chk_depose.setStyleSheet("font-weight: 600;")
        lay.addWidget(chk_depose)

        lbl = QLabel("🔑 N° de confirmation reçu depuis la plateforme TEJ * :")
        lbl.setWordWrap(True)
        lay.addWidget(lbl)

        edit = QLineEdit()
        edit.setText(current_num)
        edit.setPlaceholderText("Ex : TEJ-2026-XXXXXX (obligatoire si déposé)")
        edit.selectAll()
        lay.addWidget(edit)

        lbl_info = QLabel(
            "ℹ️ Valable aussi bien pour le dépôt Initial (0) que pour chaque note Rectificative (1). "
            "Le passage en « 1 - Rectificatif » ne s'active qu'après confirmation avec N°."
        )
        lbl_info.setWordWrap(True)
        lbl_info.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 8.8pt;")
        lay.addWidget(lbl_info)

        chk_depose.toggled.connect(edit.setEnabled)
        edit.setEnabled(chk_depose.isChecked())

        def _validate_and_accept():
            if chk_depose.isChecked() and not edit.text().strip():
                styled_warning(
                    dlg,
                    "N° de confirmation obligatoire",
                    "Veuillez saisir le N° de confirmation TEJ en même temps que le statut « Déposé sur TEJ ».",
                )
                edit.setFocus()
                return
            dlg.accept()

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_ok = QPushButton("💾 Enregistrer")
        btn_ok.setStyleSheet(_btn_style("#16a34a", "#FFFFFF"))
        btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(_validate_and_accept)

        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.clicked.connect(dlg.reject)

        btn_row.addWidget(btn_ok)
        btn_row.addWidget(btn_cancel)
        lay.addLayout(btn_row)

        edit.returnPressed.connect(_validate_and_accept)
        edit.setFocus()

        if dlg.exec() == QDialog.DialogCode.Accepted:
            if chk_depose.isChecked():
                num = edit.text().strip()
                self._update_log_field(log_id, confirmation_num=num, statut="Déposé sur TEJ")
                # Marquer également les RetenueDetail de cette déclaration comme déposées sur TEJ
                try:
                    from models import TejSubmissionLog
                    s_rd = self.db_manager.get_session() if self.db_manager is not None else None
                    if s_rd:
                        try:
                            lg_cur = s_rd.query(TejSubmissionLog).filter_by(id=log_id).first()
                            if lg_cur and lg_cur.declaration_id:
                                marquer_retenues_deposees_tej(
                                    s_rd,
                                    lg_cur.declaration_id,
                                    num,
                                    xml_content=getattr(lg_cur, "xml_content", None) or "",
                                    filepath=lg_cur.filepath or "",
                                )
                                s_rd.commit()
                        finally:
                            s_rd.close()
                except Exception as e_rd:
                    logger.warning(f"_mark_depose_and_confirm marquer_retenues_deposees_tej: {e_rd}")
                try:
                    from compat_bridge import QtSignalBridge
                    QtSignalBridge.instance().data_refreshed.emit()
                except Exception:
                    pass
                self._load_data()
                self._notify_parent_export_dialog()
                styled_info(
                    self,
                    "Dépôt TEJ confirmé",
                    f"Statut : Déposé sur TEJ\nN° de confirmation : {num}\n\n"
                    "Les retenues correspondantes ont été marquées « Déposé sur TEJ » et "
                    "les prochains exports TEJ de cette déclaration passeront automatiquement en « 1 - Rectificatif ».",
                )
            else:
                self._update_log_field(log_id, confirmation_num=None, statut="Généré")
                self._load_data()
                self._notify_parent_export_dialog()
                styled_info(
                    self,
                    "Statut réinitialisé",
                    "Le dépôt a été remis en statut « Généré » (sans N° de confirmation).",
                )

    def _notify_parent_export_dialog(self) -> None:
        """Rafraîchit immédiatement la fenêtre Export TEJ parente (passage Initial ↔ Rectificatif)."""
        parent_w = self.parent()
        if isinstance(parent_w, TejExportDialog) and hasattr(parent_w, "_refresh_after_dashboard_change"):
            try:
                parent_w._refresh_after_dashboard_change()
            except Exception as e:
                logger.warning(f"_notify_parent_export_dialog: {e}")

    def _open_selected_file(self):
        """Ouvre le fichier XML sélectionné (depuis le disque ou depuis l'archive en base de données)."""
        log_id = self._selected_log_id()
        if log_id is None:
            return
        filepath = self._selected_filepath()
        if not filepath or not os.path.exists(filepath):
            xml_db, fname_db = self._load_log_xml_content(log_id)
            if xml_db:
                import tempfile
                tmp_path = os.path.join(tempfile.gettempdir(), fname_db or f"tej_depot_{log_id}.xml")
                with open(tmp_path, "w", encoding="utf-8") as f_tmp:
                    f_tmp.write(xml_db)
                filepath = tmp_path
            else:
                styled_warning(self, "Fichier introuvable", f"Le fichier n'existe plus sur disque et n'est pas archivé en base :\n{filepath or '—'}")
                return
        if sys.platform == "win32":
            os.startfile(filepath)
        else:
            subprocess.Popen(["xdg-open", filepath])

    def _open_selected_folder(self):
        """Ouvre le dossier contenant le fichier sélectionné."""
        filepath = self._selected_filepath()
        if not filepath:
            styled_warning(self, "Sélection", "Veuillez sélectionner une ligne.")
            return
        folder = os.path.dirname(os.path.abspath(filepath))
        if sys.platform == "win32":
            subprocess.Popen(["explorer", folder])
        else:
            subprocess.Popen(["xdg-open", folder])

    @staticmethod
    def _parse_accuse_pdf(pdf_path: str) -> Dict[str, Any]:
        """Extrait les métadonnées d'un Accusé de Dépôt officiel DGI TEJ (PDF)."""
        full_text = ""
        try:
            from pypdf import PdfReader
            reader = PdfReader(pdf_path)
            full_text = "\n".join((page.extract_text() or "") for page in reader.pages)
        except Exception:
            try:
                import fitz  # type: ignore[import-not-found]
                doc = fitz.open(pdf_path)
                try:
                    full_text = "\n".join(page.get_text("text") for page in doc)
                finally:
                    doc.close()
            except Exception as exc:
                raise RuntimeError(f"Aucune bibliothèque PDF disponible (pypdf/fitz) : {exc}") from exc

        res: Dict[str, Any] = {}
        m_ref = re.search(r"R[ée]f[ée]rence\s*:\s*([A-Za-z0-9_-]{8,64})", full_text, re.IGNORECASE)
        if m_ref:
            res["reference"] = m_ref.group(1).strip()

        m_file = re.search(r"Fichier\s+d[ée]pos[ée]\s+sous\s+le\s+nom\s+([A-Za-z0-9_-]+)", full_text, re.IGNORECASE)
        if m_file:
            fname = m_file.group(1).strip()
            res["filename"] = fname if fname.lower().endswith(".xml") else f"{fname}.xml"
            m_parts = re.search(r"(\d{7}[A-Z])-(\d{4})-(\d{1,2})-(\d+)", fname, re.IGNORECASE)
            if m_parts:
                res["mf"] = m_parts.group(1).upper()
                res["annee"] = int(m_parts.group(2))
                res["mois"] = int(m_parts.group(3))
                res["acte_depot"] = int(m_parts.group(4))

        if "mf" not in res:
            m_mf = re.search(r"Matricule\s+fiscal\s+du\s+d[ée]clarant\s*:\s*([A-Za-z0-9/]+)", full_text, re.IGNORECASE)
            if m_mf:
                mf_c, _ = parse_matricule_fiscal(m_mf.group(1))
                if mf_c:
                    res["mf"] = mf_c
        if "acte_depot" not in res:
            m_acte = re.search(r"Code\s+acte\s*:\s*(\d+)", full_text, re.IGNORECASE)
            if m_acte:
                res["acte_depot"] = int(m_acte.group(1))
        if "annee" not in res:
            m_ex = re.search(r"Exercice\s*:\s*(\d{4})", full_text, re.IGNORECASE)
            if m_ex:
                res["annee"] = int(m_ex.group(1))

        m_dt = re.search(r"Date\s+de\s+d[ée]p[ôo]t\s*:\s*(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})", full_text, re.IGNORECASE)
        if m_dt:
            try:
                res["date_depot"] = datetime.strptime(m_dt.group(1).strip(), "%Y-%m-%d %H:%M:%S")
            except ValueError:
                pass

        m_nb = re.search(r"Nombre\s+de\s+Certificats.*?:\s*(\d+)", full_text, re.IGNORECASE | re.DOTALL)
        if m_nb:
            res["nb_certificats"] = int(m_nb.group(1))

        m_rs = re.search(r"Montant\s+total\s+des\s+retenues.*?:\s*([\d\s.,]+)", full_text, re.IGNORECASE | re.DOTALL)
        if m_rs:
            raw_rs = m_rs.group(1).replace("\xa0", "").replace(" ", "").replace(",", ".").strip()
            try:
                res["total_rs"] = round(float(raw_rs), 3)
            except ValueError:
                pass

        return res

    def _import_accuse_pdf(self) -> None:
        """Importe un Accusé de Dépôt PDF officiel DGI TEJ et met à jour l'historique."""
        fp, _ = QFileDialog.getOpenFileName(
            self, "Sélectionner l'Accusé de Dépôt TEJ (PDF)", "", "Fichiers PDF (*.pdf)"
        )
        if not fp:
            return
        try:
            info = self._parse_accuse_pdf(fp)
        except Exception as e:
            styled_critical(self, "Erreur lecture PDF", f"Impossible de lire le PDF :\n{e}")
            return

        ref_conf = str(info.get("reference") or "").strip()
        if not ref_conf:
            styled_warning(
                self, "Accusé non reconnu",
                "Aucune « Référence » d'accusé de dépôt TEJ n'a été détectée dans ce PDF."
            )
            return

        from models import DeclarationMensuelle, Societe, TejSubmissionLog
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if not session:
            return
        try:
            decl_id = self.declaration_id
            soc_id = self.societe_id
            annee = info.get("annee")
            mois = info.get("mois")
            acte = int(info.get("acte_depot", 0))

            # Retrouver strictement la société et la déclaration cible par MF + année + mois du fichier
            if info.get("mf"):
                matched_soc = None
                for soc in session.query(Societe).all():
                    mf_s, _ = parse_matricule_fiscal(soc.identifiant_fiscal)
                    if mf_s == info["mf"]:
                        matched_soc = soc
                        break
                if matched_soc is None:
                    styled_warning(
                        self,
                        "Société introuvable",
                        f"Aucune société enregistrée ne correspond au Matricule Fiscal « {info['mf']} » "
                        "indiqué dans l'accusé de dépôt TEJ.",
                    )
                    return
                soc_id = matched_soc.id
                if annee and mois:
                    dm = session.query(DeclarationMensuelle).filter_by(
                        societe_id=soc_id, annee=annee, mois=mois
                    ).first()
                    decl_id = dm.id if dm else None
            elif soc_id and annee and mois:
                dm = session.query(DeclarationMensuelle).filter_by(
                    societe_id=soc_id, annee=annee, mois=mois
                ).first()
                decl_id = dm.id if dm else None

            # Rechercher une ligne existante (par référence, ou par déclaration+acte non déposée)
            target_log = (
                session.query(TejSubmissionLog)
                .filter_by(confirmation_num=ref_conf)
                .first()
            )
            if target_log is None and decl_id is not None:
                pending = (
                    session.query(TejSubmissionLog)
                    .filter(
                        TejSubmissionLog.declaration_id == decl_id,
                        TejSubmissionLog.acte_depot == acte,
                        TejSubmissionLog.statut.notin_(["Déposé sur TEJ", "Confirmé"]),
                    )
                    .order_by(TejSubmissionLog.date_soumission.desc(), TejSubmissionLog.id.desc())
                    .all()
                )
                if pending:
                    target_log = pending[0]
                    for dup in pending[1:]:
                        session.delete(dup)

            if target_log is None:
                target_log = TejSubmissionLog(
                    declaration_id=decl_id,
                    societe_id=soc_id,
                    acte_depot=acte,
                    annee=annee,
                    mois=mois,
                )
                session.add(target_log)

            target_log.statut = "Déposé sur TEJ"
            target_log.confirmation_num = ref_conf
            if info.get("date_depot"):
                target_log.date_soumission = info["date_depot"]
            if info.get("filename"):
                target_log.filename = info["filename"]
            if info.get("nb_certificats") is not None:
                target_log.nb_certificats = int(info["nb_certificats"])
            if info.get("total_rs") is not None:
                target_log.total_rs = float(info["total_rs"])
            target_log.notes = f"Accusé PDF importé ({os.path.basename(fp)})"
            session.flush()
            nb_ret_maj = marquer_retenues_deposees_tej(
                session,
                target_log.declaration_id,
                ref_conf,
                xml_content=getattr(target_log, "xml_content", None) or "",
                filepath=target_log.filepath or "",
            )
            session.commit()
        except Exception as e:
            session.rollback()
            logger.error(f"_import_accuse_pdf: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'enregistrer l'accusé de dépôt :\n{e}")
            return
        finally:
            session.close()

        try:
            from compat_bridge import QtSignalBridge
            QtSignalBridge.instance().data_refreshed.emit()
        except Exception:
            pass
        self._load_data()
        self._notify_parent_export_dialog()
        styled_info(
            self,
            "Accusé de dépôt TEJ importé ✅",
            f"Statut mis à jour : Déposé sur TEJ\n"
            f"Référence : {ref_conf}\n"
            f"Fichier : {info.get('filename', '—')}\n"
            f"Certificats : {info.get('nb_certificats', '—')}  |  Total RS : {info.get('total_rs', 0.0):.3f} DT\n"
            f"Retenues marquées « Déposé sur TEJ » : {nb_ret_maj}",
        )

    @staticmethod
    def _parse_tej_xml_root_metadata(root: ET.Element, filename: str = "") -> Dict[str, Any]:
        """Extrait les métadonnées d'un élément racine XML TEJ (<DeclarationsRS>)."""
        for elem in root.iter():
            if isinstance(elem.tag, str) and "}" in elem.tag:
                elem.tag = elem.tag.split("}", 1)[1]
        mf_raw = (root.findtext("./Declarant/Identifiant") or "").strip()
        mf_c, _ = parse_matricule_fiscal(mf_raw)
        acte_txt = (root.findtext("./ReferenceDeclaration/ActeDepot") or "").strip()
        annee_txt = (root.findtext("./ReferenceDeclaration/AnneeDepot") or "").strip()
        mois_txt = (root.findtext("./ReferenceDeclaration/MoisDepot") or "").strip()

        # Repli sur le nom de fichier standard TEJ (ex: 1917557M-2026-04-0.xml)
        if filename:
            m_fn = re.match(r"^([0-9A-Za-z]{7,8})[-_](\d{4})[-_](\d{1,2})[-_](\d+)", os.path.basename(filename))
            if m_fn:
                if not mf_c and not mf_raw:
                    mf_c, _ = parse_matricule_fiscal(m_fn.group(1))
                if not annee_txt:
                    annee_txt = m_fn.group(2)
                if not mois_txt:
                    mois_txt = m_fn.group(3)
                if not acte_txt:
                    acte_txt = m_fn.group(4)

        certs = root.findall(".//Certificat")
        tot_rs_mm = 0
        for c_el in certs:
            val_txt = (c_el.findtext("./TotalPayement/TotalMontantRS") or "").strip()
            if val_txt and val_txt.lstrip("-").isdigit():
                tot_rs_mm += int(val_txt)
        return {
            "mf": mf_c or mf_raw.upper(),
            "acte_depot": int(acte_txt) if acte_txt.isdigit() else 0,
            "annee": int(annee_txt) if annee_txt.isdigit() else None,
            "mois": int(mois_txt) if mois_txt.isdigit() else None,
            "nb_certificats": len(certs),
            "total_rs": round(tot_rs_mm / 1000.0, 3),
        }

    @classmethod
    def _parse_tej_xml_metadata(cls, xml_path: str) -> Dict[str, Any]:
        """Extrait les métadonnées d'un fichier XML TEJ (<DeclarationsRS>)."""
        tree = ET.parse(xml_path)
        return cls._parse_tej_xml_root_metadata(tree.getroot(), filename=xml_path)

    @classmethod
    def _parse_tej_xml_metadata_str(cls, xml_str: str, filename: str = "") -> Dict[str, Any]:
        """Extrait les métadonnées d'une chaîne XML TEJ (<DeclarationsRS>)."""
        root = ET.fromstring((xml_str or "").lstrip("\ufeff").encode("utf-8") if isinstance(xml_str, str) else xml_str)
        return cls._parse_tej_xml_root_metadata(root, filename=filename)

    def _integrate_xml_to_history(self) -> None:
        from compat_bridge import require_write
        if not require_write(self):
            return
        """Intègre un fichier XML TEJ existant dans l'historique des dépôts selon société/année/mois du fichier."""
        fp, _ = QFileDialog.getOpenFileName(
            self, "Sélectionner un fichier XML TEJ à intégrer", "", "Fichiers XML (*.xml)"
        )
        if not fp:
            return
        try:
            meta = self._parse_tej_xml_metadata(fp)
        except Exception as e:
            styled_critical(self, "Erreur lecture XML", f"Impossible de lire le fichier XML TEJ :\n{e}")
            return

        from models import DeclarationMensuelle, Societe, TejSubmissionLog
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if not session:
            return
        try:
            annee = meta.get("annee")
            mois = meta.get("mois")
            acte = int(meta.get("acte_depot", 0))
            soc_id = self.societe_id
            soc_nom = ""
            decl_id: Optional[int] = None

            if meta.get("mf"):
                matched_soc = None
                for soc in session.query(Societe).all():
                    mf_s, _ = parse_matricule_fiscal(soc.identifiant_fiscal)
                    if mf_s == meta["mf"]:
                        matched_soc = soc
                        break
                if matched_soc is None:
                    styled_warning(
                        self,
                        "Société introuvable",
                        f"Aucune société enregistrée ne correspond au Matricule Fiscal « {meta['mf']} » "
                        "indiqué dans le fichier XML TEJ.",
                    )
                    return
                soc_id = matched_soc.id
                soc_nom = matched_soc.raison_sociale or ""
            elif soc_id is not None:
                soc_obj = session.query(Societe).filter_by(id=soc_id).first()
                soc_nom = (soc_obj.raison_sociale or "") if soc_obj else ""

            if soc_id is not None and annee and mois:
                dm = session.query(DeclarationMensuelle).filter_by(
                    societe_id=soc_id, annee=annee, mois=mois
                ).first()
                decl_id = dm.id if dm else None

            fname = os.path.basename(fp)
            existing = (
                session.query(TejSubmissionLog)
                .filter(
                    TejSubmissionLog.societe_id == soc_id,
                    TejSubmissionLog.annee == annee,
                    TejSubmissionLog.mois == mois,
                    TejSubmissionLog.acte_depot == acte,
                    TejSubmissionLog.filename == fname,
                )
                .first()
            )
            if existing is None:
                existing = TejSubmissionLog(
                    declaration_id=decl_id,
                    societe_id=soc_id,
                    acte_depot=acte,
                    annee=annee,
                    mois=mois,
                    date_soumission=datetime.fromtimestamp(os.path.getmtime(fp)),
                    statut="Généré",
                )
                session.add(existing)
            else:
                existing.declaration_id = decl_id

            existing.filepath = fp
            existing.filename = fname
            existing.nb_certificats = int(meta.get("nb_certificats", 0))
            existing.total_rs = float(meta.get("total_rs", 0.0))
            try:
                with open(fp, "r", encoding="utf-8", errors="replace") as f_in:
                    existing.xml_content = f_in.read()
            except Exception as _e:
                logger.debug(f"Lecture XML TEJ ignorée ({fp}): {_e}")
            if not (existing.notes or "").strip():
                existing.notes = "XML intégré manuellement"
            session.commit()
        except Exception as e:
            session.rollback()
            logger.error(f"_integrate_xml_to_history: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'intégrer le fichier XML dans l'historique :\n{e}")
            return
        finally:
            session.close()

        self._load_data()
        self._notify_parent_export_dialog()
        per_str = f"{MOIS_NOMS.get(int(mois), str(mois))} {annee}" if (mois and annee) else "—"
        styled_info(
            self,
            "XML intégré dans l'historique ✅",
            f"Société : {soc_nom or '—'}  |  Période : {per_str}\n"
            f"Fichier : {os.path.basename(fp)}\n"
            f"Acte : {acte}  |  Certificats : {meta.get('nb_certificats', 0)}  |  "
            f"Total RS : {meta.get('total_rs', 0.0):.3f} DT",
        )

    def _integrate_selected_to_retenues(self) -> None:
        from compat_bridge import require_write
        if not require_write(self):
            return
        """Intègre les certificats du dépôt sélectionné dans les Retenues selon la société, l'année et le mois du fichier."""
        fp: Optional[str] = None
        xml_db: Optional[str] = None
        log_id: Optional[int] = None
        log_decl_id: Optional[int] = None
        log_acte: int = 0
        log_soc_id: Optional[int] = None
        log_annee: Optional[int] = None
        log_mois: Optional[int] = None
        log_fname: str = ""
        cand_fp_raw: str = ""
        from_saved_state: bool = False

        rows = self._table.selectionModel().selectedRows()
        if rows:
            r = rows[0].row()
            it0 = self._table.item(r, self.COL_ID)
            if it0 is not None:
                raw_lid = it0.data(Qt.ItemDataRole.UserRole)
                log_id = int(raw_lid) if raw_lid is not None else None
                xml_db, log_fname = self._load_log_xml_content(log_id)
                cand_fp = it0.data(Qt.ItemDataRole.UserRole + 1)
                raw_did = it0.data(Qt.ItemDataRole.UserRole + 2)
                log_decl_id = int(raw_did) if raw_did is not None else None
                raw_acte = it0.data(Qt.ItemDataRole.UserRole + 3)
                log_acte = int(raw_acte) if raw_acte is not None else 0
                cand_fp_raw = str(cand_fp or "").strip()
                if cand_fp_raw and os.path.exists(cand_fp_raw):
                    fp = cand_fp_raw
                # Récupérer société/année/mois mémorisés sur la ligne de log
                s_meta = self.db_manager.get_session() if self.db_manager is not None else None
                if s_meta:
                    try:
                        from models import DeclarationMensuelle as _DM, TejSubmissionLog
                        lg = s_meta.query(TejSubmissionLog).filter_by(id=log_id).first()
                        if lg:
                            log_soc_id = int(lg.societe_id) if lg.societe_id is not None else None
                            log_annee = int(lg.annee) if lg.annee is not None else None
                            log_mois = int(lg.mois) if lg.mois is not None else None
                            if log_decl_id is None and lg.declaration_id is not None:
                                log_decl_id = int(lg.declaration_id)
                            if lg.acte_depot is not None:
                                log_acte = int(lg.acte_depot)
                            if not log_fname and lg.filename:
                                log_fname = str(lg.filename)
                        if log_decl_id is None and log_soc_id is not None and log_annee and log_mois:
                            dm_row = s_meta.query(_DM).filter_by(
                                societe_id=log_soc_id, annee=log_annee, mois=log_mois
                            ).first()
                            if dm_row is not None:
                                log_decl_id = int(dm_row.id)
                    finally:
                        s_meta.close()

        # Si le XML n'est pas encore archivé en base et le chemin d'origine est introuvable,
        # rechercher le fichier par son nom dans les dossiers courants avant de solliciter l'utilisateur.
        if not xml_db and not fp and log_fname:
            home_d = os.path.expanduser("~")
            cand_dirs = [
                os.path.dirname(cand_fp_raw) if cand_fp_raw else "",
                os.getcwd(),
                os.path.join(home_d, "Desktop"),
                os.path.join(home_d, "OneDrive", "Desktop"),
                os.path.join(home_d, "OneDrive", "Bureau"),
                os.path.join(home_d, "Documents"),
                os.path.join(home_d, "Downloads"),
                os.path.join(home_d, "Téléchargements"),
            ]
            for d_cand in cand_dirs:
                if not d_cand:
                    continue
                p_try = os.path.join(d_cand, log_fname)
                if os.path.isfile(p_try):
                    fp = p_try
                    break

        # Si aucun XML n'est disponible (ni en base ni sur disque), tenter la reconstruction depuis l'état enregistré
        if not xml_db and not fp:
            state_decl_id = log_decl_id if log_decl_id is not None else self.declaration_id
            if state_decl_id is not None and self.db_manager is not None:
                try:
                    xml_state = reconstruct_xml_from_saved_state(
                        self.db_manager, state_decl_id, acte_depot=log_acte
                    )
                    if xml_state:
                        xml_db = xml_state
                        from_saved_state = True
                except Exception as e_st:
                    logger.debug(f"_integrate_selected_to_retenues saved_state fallback: {e_st}")

        if not xml_db and not fp:
            start_dir = ""
            if cand_fp_raw and os.path.isdir(os.path.dirname(cand_fp_raw)):
                start_dir = os.path.dirname(cand_fp_raw)
            dlg_title = (
                f"Fichier XML introuvable sur disque — Sélectionner {log_fname}"
                if log_fname
                else "Sélectionner le fichier TEJ à intégrer aux Retenues"
            )
            fp, _ = QFileDialog.getOpenFileName(
                self,
                dlg_title,
                start_dir,
                "Fichiers TEJ (*.xml *.xlsx *.xls *.csv);;XML TEJ (*.xml);;Excel (*.xlsx *.xls);;CSV (*.csv)",
            )
            if not fp:
                return

        try:
            from import_tej_qt import TejImportPreviewDialog, apply_tej_import_to_db, read_tej_certificates, read_tej_xml_string
            from msgbox_qt import styled_question

            is_xml_source = bool(xml_db or (fp and fp.lower().endswith(".xml")))
            certs = read_tej_xml_string(xml_db) if xml_db else read_tej_certificates(fp or "")
            if not certs:
                styled_warning(self, "Aucun certificat", "Aucun certificat valide trouvé dans le fichier sélectionné.")
                return

            # 1. Extraire MF, année et mois depuis le fichier de dépôt (ou depuis la ligne d'historique pour Excel/CSV)
            file_meta: Dict[str, Any] = {}
            try:
                if xml_db:
                    file_meta = self._parse_tej_xml_metadata_str(xml_db, filename=log_fname)
                elif fp and fp.lower().endswith(".xml"):
                    file_meta = self._parse_tej_xml_metadata(fp)
            except Exception:
                file_meta = {}

            raw_decl_mf = (file_meta.get("mf") or str(certs[0].get("declarant") or "")).strip()
            file_mf, _ = parse_matricule_fiscal(raw_decl_mf) if raw_decl_mf else ("", "")
            if not file_mf and file_meta.get("mf"):
                file_mf = str(file_meta.get("mf")).strip()
            if is_xml_source:
                file_annee = file_meta.get("annee") or (int(certs[0]["annee"]) if certs[0].get("annee") else None) or log_annee
                file_mois = file_meta.get("mois") or (int(certs[0]["mois"]) if certs[0].get("mois") else None) or log_mois
            else:
                file_annee = file_meta.get("annee") or log_annee or (int(certs[0]["annee"]) if certs[0].get("annee") else None)
                file_mois = file_meta.get("mois") or log_mois or (int(certs[0]["mois"]) if certs[0].get("mois") else None)

            from models import DeclarationMensuelle, Societe, TejSubmissionLog
            session = self.db_manager.get_session() if self.db_manager is not None else None
            if not session:
                return
            try:
                # 2. Résoudre la société cible strictement depuis le MF du fichier (ou log)
                target_soc = None
                if file_mf:
                    for soc in session.query(Societe).all():
                        mf_s, _ = parse_matricule_fiscal(soc.identifiant_fiscal)
                        if mf_s == file_mf:
                            target_soc = soc
                            break
                    if target_soc is None:
                        styled_warning(
                            self,
                            "Société introuvable",
                            f"Aucune société enregistrée ne correspond au Matricule Fiscal « {file_mf} » "
                            "contenu dans le fichier de dépôt TEJ.\n\n"
                            "Import annulé pour éviter d'affecter les retenues au mauvais dossier.",
                        )
                        return
                elif log_soc_id is not None:
                    target_soc = session.query(Societe).filter_by(id=log_soc_id).first()
                elif self.societe_id is not None:
                    target_soc = session.query(Societe).filter_by(id=self.societe_id).first()

                if target_soc is None or not file_annee or not file_mois:
                    styled_warning(
                        self,
                        "Informations de dépôt incomplètes",
                        "Impossible de déterminer avec certitude la société, l'année et le mois du fichier de dépôt TEJ.",
                    )
                    return

                target_soc_id = int(target_soc.id)
                soc_nom = target_soc.raison_sociale or ""
                mois_nom = MOIS_NOMS.get(int(file_mois), f"Mois {file_mois}")

                # Archiver le XML sur l'entrée d'historique sélectionnée si elle n'en avait pas encore
                if log_id is not None and fp and fp.lower().endswith(".xml") and not from_saved_state and not (xml_db and not fp):
                    try:
                        lg_upd = session.query(TejSubmissionLog).filter_by(id=log_id).first()
                        if lg_upd is not None and (lg_upd.societe_id in (None, target_soc_id)):
                            with open(fp, "r", encoding="utf-8", errors="replace") as f_arch:
                                lg_upd.xml_content = f_arch.read()
                            lg_upd.filepath = fp
                            if not lg_upd.filename:
                                lg_upd.filename = os.path.basename(fp)
                    except Exception as _e:
                        logger.debug(f"Mise à jour archive XML TEJ ({fp}): {_e}")
                elif log_id is not None and from_saved_state and xml_db:
                    try:
                        lg_upd = session.query(TejSubmissionLog).filter_by(id=log_id).first()
                        if lg_upd is not None and not lg_upd.xml_content and (lg_upd.societe_id in (None, target_soc_id)):
                            lg_upd.xml_content = xml_db
                    except Exception as _e:
                        logger.debug(f"Restauration xml_content TEJ (log_id={log_id}): {_e}")

                # 3. Résoudre la déclaration active par (société, année, mois) — privilégie la rectificative active
                from utils_fiscal import active_declarations_for_year
                active_map = active_declarations_for_year(
                    session, target_soc_id, int(file_annee), max_mois=int(file_mois)
                )
                active_decl_id = next(
                    (did for did, m_v in active_map.items() if m_v == int(file_mois)), None
                )
                decl: Any = (
                    session.get(DeclarationMensuelle, active_decl_id)
                    if active_decl_id is not None
                    else None
                )
                if decl is None:
                    if not styled_question(
                        self,
                        "Créer la déclaration mensuelle ?",
                        f"Le fichier de dépôt TEJ concerne :\n"
                        f"  • Société : {soc_nom}\n"
                        f"  • Période : {mois_nom} {file_annee}\n\n"
                        "Cette déclaration mensuelle n'existe pas encore.\n"
                        "Voulez-vous la créer en brouillon pour y intégrer ces retenues ?",
                    ):
                        session.rollback()
                        return
                    decl = DeclarationMensuelle(
                        societe_id=target_soc_id,
                        mois=int(file_mois),
                        annee=int(file_annee),
                    )
                    session.add(decl)
                    session.flush()

                dlg = TejImportPreviewDialog(
                    self, certs, default_mois=int(decl.mois), default_annee=int(decl.annee), societe_nom=soc_nom
                )
                if from_saved_state:
                    dlg.setWindowTitle(f"{dlg.windowTitle()} — depuis l'état enregistré")
                # Si un export portail (ex. Excel daté du mois de dépôt) n'a aucun certificat filtré sur default_mois,
                # afficher automatiquement tous les certificats du fichier sélectionné au lieu d'un tableau vide.
                if not dlg.filtered_certificates and certs and hasattr(dlg, "_chk_all_periods"):
                    dlg._chk_all_periods.setChecked(True)
                # L'import depuis l'historique des dépôts TEJ n'écrase jamais les retenues déjà importées :
                # mode fusion anti-doublon imposé.
                if hasattr(dlg, "_rad_merge") and hasattr(dlg, "_rad_replace"):
                    dlg._rad_merge.setChecked(True)
                    dlg._rad_merge.setText("Fusion anti-doublon (conserve les retenues déjà importées)")
                    dlg._rad_replace.setVisible(False)
                if dlg.exec() != QDialog.DialogCode.Accepted:
                    session.rollback()
                    return
                sel_certs = dlg.selected_certificates
                canc_certs = dlg.cancelled_certificates
                if not sel_certs and not canc_certs:
                    session.rollback()
                    styled_warning(
                        self,
                        "Aucun certificat sélectionné",
                        "Aucun certificat actif ne correspond à la période sélectionnée dans la fenêtre d'aperçu.\n"
                        "Cochez « Tous les mois du fichier » si la date des certificats diffère du mois de déclaration.",
                    )
                    return
                # Ne marquer la déclaration comme "Déposé sur TEJ" que si l'entrée d'historique
                # sélectionnée est effectivement déposée/confirmée (pas un brouillon local "Généré")
                _lg_sel = session.query(TejSubmissionLog).filter_by(id=log_id).first() if log_id is not None else None
                _mark_dep = (
                    _lg_sel is None
                    or (getattr(_lg_sel, "statut", "") or "") in ("Déposé sur TEJ", "Confirmé")
                    or bool((getattr(_lg_sel, "confirmation_num", "") or "").strip())
                )
                summary = apply_tej_import_to_db(
                    session=session,
                    declaration_id=int(decl.id),
                    societe_id=target_soc_id,
                    certificates=sel_certs,
                    replace_existing=False,
                    cancelled_certificates=canc_certs,
                    mark_as_deposited=_mark_dep,
                )
                session.commit()
                self._retenues_modified = True
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

            self._load_data()
            self._notify_parent_export_dialog()

            nb_tot = int(summary.get("total_certs", 0))
            nb_dup = int(summary.get("deja_existants_maj", 0))
            nb_new = max(0, nb_tot - nb_dup)
            styled_info(
                self,
                "Intégration TEJ terminée ✅",
                f"Société : {soc_nom}\n"
                f"Période cible : {mois_nom} {file_annee}\n"
                f"Nouvelles retenues ajoutées : {nb_new}\n"
                f"Doublons ignorés (déjà présents) : {nb_dup}\n"
                f"Annulés supprimés : {summary.get('annules_supprimes', 0)}  |  "
                f"Rectifiés remplacés : {summary.get('rectifies_remplaces', 0)}",
            )
        except Exception as e:
            logger.error(f"_integrate_selected_to_retenues: {e}", exc_info=True)
            styled_critical(self, "Erreur d'intégration", f"Impossible d'intégrer les retenues :\n{e}")

    def _delete_selected(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        """Supprime l'entrée de log sélectionnée (après confirmation)."""
        log_id = self._selected_log_id()
        if log_id is None:
            return
        from msgbox_qt import styled_question
        if not styled_question(
            self, "Confirmer la suppression",
            "Supprimer cette entrée de l'historique TEJ ?\n(Le fichier XML sur le disque ne sera pas supprimé.)",
            yes_text="Supprimer", no_text="Annuler"
        ):
            return
        try:
            from models import TejSubmissionLog
            session = self.db_manager.get_session() if self.db_manager is not None else None
            if session:
                try:
                    log = session.query(TejSubmissionLog).filter_by(id=log_id).first()
                    if log:
                        session.delete(log)
                        session.commit()
                finally:
                    session.close()
            self._load_data()
            self._notify_parent_export_dialog()
        except Exception as e:
            styled_critical(self, "Erreur", f"Impossible de supprimer l'entrée :\n{e}")


