# -*- coding: utf-8 -*-
"""
Fenêtre « Journal des Transactions Utilisateurs » (Audit & Traçabilité).
Permet de consulter, filtrer, inspecter les diffs Avant/Après, exporter en CSV/PDF
et purger les anciennes entrées du journal d'audit.
"""
from __future__ import annotations

import csv
import json
import logging
from datetime import date, datetime, time, timedelta
from typing import Any, Optional

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from msgbox_qt import _btn_style, styled_critical, styled_info, styled_question, styled_warning
from theme_qt import COLORS, apply_table_theme, clamp_dialog_to_screen

logger = logging.getLogger(__name__)

_ACTION_COLORS: dict[str, tuple[str, str]] = {
    "CREATION": ("#DCFCE7", "#166534"),
    "MODIFICATION": ("#DBEAFE", "#1E40AF"),
    "SUPPRESSION": ("#FEE2E2", "#991B1B"),
    "CONNEXION": ("#F3E8FF", "#6B21A8"),
    "DECONNEXION": ("#F1F5F9", "#475569"),
    "EXPORT": ("#FEF3C7", "#92400E"),
    "IMPORT": ("#E0F2FE", "#075985"),
    "SAUVEGARDE": ("#CCFBF1", "#115E59"),
    "RESTAURATION": ("#FFEDD5", "#9A3412"),
}


class AuditJournalDialogQt(QDialog):
    """Dialogue de consultation, filtrage et export du journal des transactions utilisateurs."""

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager: Any,
        is_admin: bool = True,
        current_username: Optional[str] = None,
        can_view_all: bool = True,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self._is_admin = is_admin
        self._current_username = (current_username or "").strip()
        self._can_view_all = can_view_all or is_admin
        self._rows_cache: list[dict[str, Any]] = []

        if self._can_view_all:
            self.setWindowTitle("📜 Journal des Transactions Utilisateurs")
        else:
            self.setWindowTitle(f"📜 Mes Transactions — {self._current_username or 'Utilisateur'}")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(1220, 740)
        self.setMinimumSize(940, 580)

        self._build_ui()
        clamp_dialog_to_screen(self)
        self._populate_filter_combos()
        self._load_entries()

    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setContentsMargins(12, 10, 12, 10)
        vl.setSpacing(8)

        # En-tête
        if self._can_view_all:
            hdr_sub = "Traçabilité complète des créations, modifications (Avant/Après), suppressions, connexions et exports."
        else:
            hdr_sub = (
                f"🔒 Accès personnel : affichage limité à vos propres transactions ({self._current_username or 'utilisateur connecté'})."
            )
        hdr = QLabel(
            "<b>📜 Journal des Transactions Utilisateurs</b>  "
            f"<span style='color:#64748B; font-size:9pt;'>{hdr_sub}</span>"
        )
        hdr.setWordWrap(True)
        hdr.setStyleSheet("font-size:11pt;")
        vl.addWidget(hdr)

        # Cartes KPI
        kpi_hl = QHBoxLayout()
        kpi_hl.setSpacing(8)
        self._kpi_labels: dict[str, QLabel] = {}
        for key, title, bg, fg in [
            ("total", "Total affiché", COLORS['surface_alt'], COLORS['text_primary']),
            ("CREATION", "Créations", COLORS['success_light'], COLORS['success']),
            ("MODIFICATION", "Modifications", COLORS['info_light'], COLORS['info']),
            ("SUPPRESSION", "Suppressions", COLORS['error_light'], COLORS['error']),
            ("CONNEXION", "Connexions", COLORS['surface_alt'], COLORS['kpi_ret']),
        ]:
            card = QFrame()
            card.setStyleSheet(
                f"QFrame {{ background:{bg}; border:1px solid {COLORS['border']}; border-radius:6px; padding:4px 10px; }}"
            )
            cl = QVBoxLayout(card)
            cl.setContentsMargins(6, 4, 6, 4)
            cl.setSpacing(1)
            l_t = QLabel(title)
            l_t.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:8pt; border:none; background:transparent;")
            l_v = QLabel("0")
            l_v.setStyleSheet(f"color:{fg}; font-size:13pt; font-weight:bold; border:none; background:transparent;")
            cl.addWidget(l_t)
            cl.addWidget(l_v)
            self._kpi_labels[key] = l_v
            kpi_hl.addWidget(card)
        vl.addLayout(kpi_hl)

        # Barre de filtres (ligne 1)
        f1 = QHBoxLayout()
        f1.setSpacing(6)
        self._ed_search = QLineEdit()
        self._ed_search.setPlaceholderText("🔍 Rechercher (utilisateur, société, N° facture, résumé, détail)…")
        self._ed_search.setClearButtonEnabled(True)
        self._ed_search.returnPressed.connect(self._load_entries)
        f1.addWidget(self._ed_search, stretch=2)

        f1.addWidget(QLabel("Utilisateur :"))
        self._cb_user = QComboBox()
        self._cb_user.setMinimumWidth(130)
        self._cb_user.currentIndexChanged.connect(self._load_entries)
        f1.addWidget(self._cb_user)

        f1.addWidget(QLabel("Action :"))
        self._cb_action = QComboBox()
        self._cb_action.addItem("Toutes", userData="")
        for a in ("CREATION", "MODIFICATION", "SUPPRESSION", "CONNEXION", "DECONNEXION", "EXPORT", "IMPORT", "SAUVEGARDE", "RESTAURATION"):
            self._cb_action.addItem(a, userData=a)
        self._cb_action.currentIndexChanged.connect(self._load_entries)
        f1.addWidget(self._cb_action)

        f1.addWidget(QLabel("Module :"))
        self._cb_module = QComboBox()
        self._cb_module.setMinimumWidth(145)
        self._cb_module.currentIndexChanged.connect(self._load_entries)
        f1.addWidget(self._cb_module)
        vl.addLayout(f1)

        # Barre de filtres (ligne 2)
        f2 = QHBoxLayout()
        f2.setSpacing(6)
        f2.addWidget(QLabel("Société :"))
        self._cb_soc = QComboBox()
        self._cb_soc.setMinimumWidth(190)
        self._cb_soc.currentIndexChanged.connect(self._load_entries)
        f2.addWidget(self._cb_soc)

        self._chk_all_dates = QCheckBox("Toute période")
        self._chk_all_dates.setChecked(False)
        self._chk_all_dates.toggled.connect(self._on_all_dates_toggled)
        f2.addWidget(self._chk_all_dates)

        f2.addWidget(QLabel("Du :"))
        self._dt_from = QDateEdit()
        self._dt_from.setCalendarPopup(True)
        self._dt_from.setDisplayFormat("dd/MM/yyyy")
        self._dt_from.setDate(QDate.currentDate().addDays(-30))
        self._dt_from.dateChanged.connect(self._load_entries)
        f2.addWidget(self._dt_from)

        f2.addWidget(QLabel("Au :"))
        self._dt_to = QDateEdit()
        self._dt_to.setCalendarPopup(True)
        self._dt_to.setDisplayFormat("dd/MM/yyyy")
        self._dt_to.setDate(QDate.currentDate())
        self._dt_to.dateChanged.connect(self._load_entries)
        f2.addWidget(self._dt_to)

        f2.addWidget(QLabel("Limite :"))
        self._cb_limit = QComboBox()
        for lim in (500, 2000, 5000):
            self._cb_limit.addItem(str(lim), userData=lim)
        self._cb_limit.currentIndexChanged.connect(self._load_entries)
        f2.addWidget(self._cb_limit)

        btn_refresh = QPushButton("🔄 Actualiser")
        btn_refresh.setStyleSheet(_btn_style("#2563EB", "#FFFFFF"))
        btn_refresh.clicked.connect(self._load_entries)
        f2.addWidget(btn_refresh)
        f2.addStretch()
        vl.addLayout(f2)

        # Splitter vertical : Tableau principal | Panneau de détail Avant / Après
        sp = QSplitter(Qt.Orientation.Vertical)

        self._table = QTableWidget(0, 7)
        self._table.setHorizontalHeaderLabels([
            "Date & Heure", "Utilisateur", "Action", "Module", "Société", "Résumé", "Poste",
        ])
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.setSortingEnabled(False)
        hh = self._table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        self._table.setColumnWidth(4, 180)
        self._table.itemSelectionChanged.connect(self._on_row_selected)
        apply_table_theme(self._table)
        sp.addWidget(self._table)

        # Panneau de détail
        det_box = QWidget()
        dl = QVBoxLayout(det_box)
        dl.setContentsMargins(0, 4, 0, 0)
        dl.setSpacing(4)
        self._lbl_detail = QLabel("Sélectionnez une transaction pour afficher le détail (Avant / Après).")
        self._lbl_detail.setStyleSheet(f"font-weight:bold; color:{COLORS['text_primary']}; padding:2px 4px;")
        dl.addWidget(self._lbl_detail)

        self._det_table = QTableWidget(0, 3)
        self._det_table.setHorizontalHeaderLabels(["Champ", "Avant", "Après / Valeur"])
        self._det_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._det_table.setAlternatingRowColors(True)
        dh = self._det_table.horizontalHeader()
        dh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        dh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        dh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._det_table)
        dl.addWidget(self._det_table)
        sp.addWidget(det_box)
        sp.setSizes([450, 190])
        vl.addWidget(sp, stretch=1)

        # Barre inférieure
        foot = QHBoxLayout()
        foot.setSpacing(8)
        btn_csv = QPushButton("📊 Exporter CSV")
        btn_csv.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        btn_csv.clicked.connect(self._export_csv)
        foot.addWidget(btn_csv)

        btn_xlsx = QPushButton("📗 Exporter Excel (.xlsx)")
        btn_xlsx.setStyleSheet(_btn_style("#047857", "#FFFFFF"))
        btn_xlsx.clicked.connect(self._export_excel)
        foot.addWidget(btn_xlsx)

        btn_pdf = QPushButton("📄 Exporter PDF")
        btn_pdf.setStyleSheet(_btn_style("#1E3A8A", "#FFFFFF"))
        btn_pdf.clicked.connect(self._export_pdf)
        foot.addWidget(btn_pdf)

        if self._is_admin:
            btn_purge = QPushButton("🗑️ Purger anciens logs…")
            btn_purge.setStyleSheet(_btn_style("#DC2626", "#FFFFFF"))
            btn_purge.clicked.connect(self._purge_old_entries)
            foot.addWidget(btn_purge)

        foot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    def _on_all_dates_toggled(self, checked: bool) -> None:
        self._dt_from.setEnabled(not checked)
        self._dt_to.setEnabled(not checked)
        self._load_entries()

    def _populate_filter_combos(self) -> None:
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if not session:
            return
        try:
            from models import AuditTransaction, Societe
            from sqlalchemy import func

            self._cb_user.blockSignals(True)
            self._cb_user.clear()
            if not self._can_view_all:
                uname = self._current_username or "utilisateur"
                self._cb_user.addItem(f"🔒 {uname} (Moi)", userData=uname)
                self._cb_user.setEnabled(False)
                self._cb_user.setToolTip("Droit limité à vos transactions personnelles")
            else:
                self._cb_user.setEnabled(True)
                self._cb_user.addItem("Tous", userData="")
                users = (
                    session.query(func.distinct(AuditTransaction.username))
                    .filter(AuditTransaction.username.isnot(None))
                    .order_by(AuditTransaction.username.asc())
                    .all()
                )
                for (u,) in users:
                    if u:
                        self._cb_user.addItem(str(u), userData=str(u))
            self._cb_user.blockSignals(False)

            self._cb_module.blockSignals(True)
            self._cb_module.clear()
            self._cb_module.addItem("Tous", userData="")
            mods = (
                session.query(func.distinct(AuditTransaction.module))
                .order_by(AuditTransaction.module.asc())
                .all()
            )
            for (m,) in mods:
                if m:
                    self._cb_module.addItem(str(m), userData=str(m))
            self._cb_module.blockSignals(False)

            self._cb_soc.blockSignals(True)
            self._cb_soc.clear()
            self._cb_soc.addItem("Toutes", userData=None)
            for soc in session.query(Societe).order_by(Societe.raison_sociale.asc()).all():
                self._cb_soc.addItem(soc.raison_sociale or f"Société #{soc.id}", userData=int(soc.id))
            self._cb_soc.blockSignals(False)
        except Exception as e:
            logger.debug(f"_populate_filter_combos: {e}")
        finally:
            session.close()

    def _load_entries(self) -> None:
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if not session:
            return
        try:
            from models import AuditTransaction
            from sqlalchemy import or_

            q = session.query(AuditTransaction)
            if not self._can_view_all:
                q = q.filter(AuditTransaction.username == self._current_username)
            else:
                u_val = self._cb_user.currentData()
                if u_val:
                    q = q.filter(AuditTransaction.username == u_val)
            a_val = self._cb_action.currentData()
            if a_val:
                q = q.filter(AuditTransaction.action == a_val)
            m_val = self._cb_module.currentData()
            if m_val:
                q = q.filter(AuditTransaction.module == m_val)
            s_val = self._cb_soc.currentData()
            if s_val is not None:
                q = q.filter(AuditTransaction.societe_id == s_val)
            if not self._chk_all_dates.isChecked():
                qd1 = self._dt_from.date()
                qd2 = self._dt_to.date()
                d1 = date(qd1.year(), qd1.month(), qd1.day())
                d2 = date(qd2.year(), qd2.month(), qd2.day())
                q = q.filter(
                    AuditTransaction.created_at >= datetime.combine(d1, time.min),
                    AuditTransaction.created_at <= datetime.combine(d2, time.max),
                )
            txt = self._ed_search.text().strip()
            if txt:
                like = f"%{txt}%"
                q = q.filter(
                    or_(
                        AuditTransaction.username.ilike(like),
                        AuditTransaction.user_full_name.ilike(like),
                        AuditTransaction.societe_nom.ilike(like),
                        AuditTransaction.summary.ilike(like),
                        AuditTransaction.details_json.ilike(like),
                        AuditTransaction.module.ilike(like),
                    )
                )

            lim = int(self._cb_limit.currentData() or 500)
            rows = q.order_by(AuditTransaction.created_at.desc(), AuditTransaction.id.desc()).limit(lim).all()

            self._rows_cache = []
            counts = {"total": len(rows), "CREATION": 0, "MODIFICATION": 0, "SUPPRESSION": 0, "CONNEXION": 0}
            self._table.setRowCount(0)
            for row in rows:
                act = str(row.action or "")
                if act in counts:
                    counts[act] += 1
                dt_str = row.created_at.strftime("%d/%m/%Y %H:%M:%S") if row.created_at else ""
                user_lbl = row.user_full_name or row.username or "—"
                if row.username and row.user_full_name and row.user_full_name != row.username:
                    user_lbl = f"{row.user_full_name} ({row.username})"
                rec = {
                    "id": row.id,
                    "created_at": dt_str,
                    "user": user_lbl,
                    "action": act,
                    "module": str(row.module or ""),
                    "societe": str(row.societe_nom or "—"),
                    "summary": str(row.summary or ""),
                    "machine": str(row.machine_name or ""),
                    "details_json": row.details_json,
                }
                self._rows_cache.append(rec)

                r = self._table.rowCount()
                self._table.insertRow(r)
                vals = [rec["created_at"], rec["user"], rec["action"], rec["module"], rec["societe"], rec["summary"], rec["machine"]]
                for c_i, v in enumerate(vals):
                    it = QTableWidgetItem(v)
                    if c_i == 2:
                        bg_hex, fg_hex = _ACTION_COLORS.get(act, ("#F1F5F9", "#334155"))
                        it.setBackground(QBrush(QColor(bg_hex)))
                        it.setForeground(QBrush(QColor(fg_hex)))
                        it.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self._table.setItem(r, c_i, it)

            for k, lbl in self._kpi_labels.items():
                lbl.setText(str(counts.get(k, 0)))
            self._det_table.setRowCount(0)
            self._lbl_detail.setText("Sélectionnez une transaction pour afficher le détail (Avant / Après).")
        except Exception as e:
            logger.error(f"AuditJournalDialogQt._load_entries: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible de charger le journal des transactions :\n{e}")
        finally:
            session.close()

    def _on_row_selected(self) -> None:
        r = self._table.currentRow()
        self._det_table.setRowCount(0)
        if not (0 <= r < len(self._rows_cache)):
            return
        rec = self._rows_cache[r]
        self._lbl_detail.setText(
            f"Détail #{rec['id']} — {rec['created_at']} · {rec['user']} · {rec['action']} · {rec['summary']}"
        )
        raw = rec.get("details_json")
        if not raw:
            return
        try:
            data = json.loads(str(raw))
        except Exception:
            self._det_table.insertRow(0)
            self._det_table.setItem(0, 0, QTableWidgetItem("Détails"))
            self._det_table.setItem(0, 1, QTableWidgetItem(""))
            self._det_table.setItem(0, 2, QTableWidgetItem(str(raw)))
            return
        if not isinstance(data, dict):
            return
        for k, v in sorted(data.items()):
            ri = self._det_table.rowCount()
            self._det_table.insertRow(ri)
            self._det_table.setItem(ri, 0, QTableWidgetItem(str(k)))
            if isinstance(v, dict) and ("avant" in v or "apres" in v):
                it_av = QTableWidgetItem("" if v.get("avant") is None else str(v.get("avant")))
                it_ap = QTableWidgetItem("" if v.get("apres") is None else str(v.get("apres")))
                it_av.setForeground(QBrush(QColor("#991B1B")))
                it_ap.setForeground(QBrush(QColor("#166534")))
                self._det_table.setItem(ri, 1, it_av)
                self._det_table.setItem(ri, 2, it_ap)
            else:
                self._det_table.setItem(ri, 1, QTableWidgetItem("—"))
                self._det_table.setItem(ri, 2, QTableWidgetItem("" if v is None else str(v)))

    def _export_csv(self) -> None:
        if not self._rows_cache:
            styled_warning(self, "Export CSV", "Aucune transaction à exporter.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter le journal en CSV", f"journal_transactions_{datetime.now().strftime('%Y%m%d')}.csv",
            "CSV Excel (*.csv)",
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow(["Date & Heure", "Utilisateur", "Action", "Module", "Société", "Résumé", "Poste", "Détails JSON"])
                for rec in self._rows_cache:
                    w.writerow([
                        rec["created_at"], rec["user"], rec["action"], rec["module"],
                        rec["societe"], rec["summary"], rec["machine"], rec.get("details_json") or "",
                    ])
            styled_info(self, "Export réussi ✅", f"{len(self._rows_cache)} transaction(s) exportée(s) :\n{path}")
        except Exception as e:
            styled_critical(self, "Erreur d'export", str(e))

    def _export_excel(self) -> None:
        if not self._rows_cache:
            styled_warning(self, "Export Excel", "Aucune transaction à exporter.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter le journal en Excel", f"journal_transactions_{datetime.now().strftime('%Y%m%d')}.xlsx",
            "Classeur Excel (*.xlsx)",
        )
        if not path:
            return
        try:
            import openpyxl
            from openpyxl.styles import Font, PatternFill

            wb = openpyxl.Workbook()
            ws = wb.active
            assert ws is not None
            ws.title = "Journal Audit"
            headers = ["Date & Heure", "Utilisateur", "Action", "Module", "Société", "Résumé", "Poste", "Détails JSON"]
            ws.append(headers)
            hdr_fill = PatternFill("solid", fgColor="1E3A8A")
            hdr_font = Font(bold=True, color="FFFFFF")
            for col_i in range(1, len(headers) + 1):
                c = ws.cell(row=1, column=col_i)
                c.fill = hdr_fill
                c.font = hdr_font
            for rec in self._rows_cache:
                ws.append([
                    rec["created_at"], rec["user"], rec["action"], rec["module"],
                    rec["societe"], rec["summary"], rec["machine"], rec.get("details_json") or "",
                ])
            for col_cells in ws.columns:
                max_len = max(len(str(c.value or "")) for c in col_cells[:200])
                col_letter = getattr(col_cells[0], "column_letter", None)
                if col_letter:
                    ws.column_dimensions[col_letter].width = min(max_len + 3, 55)
            wb.save(path)
            styled_info(self, "Export Excel réussi ✅", f"{len(self._rows_cache)} transaction(s) exportée(s) :\n{path}")
        except Exception as e:
            styled_critical(self, "Erreur d'export Excel", str(e))

    def _export_pdf(self) -> None:
        if not self._rows_cache:
            styled_warning(self, "Export PDF", "Aucune transaction à exporter.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter le journal en PDF", f"journal_transactions_{datetime.now().strftime('%Y%m%d')}.pdf",
            "Fichier PDF (*.pdf)",
        )
        if not path:
            return
        try:
            from reportlab.lib import colors
            from reportlab.lib.pagesizes import A4, landscape
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib.units import mm
            from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

            doc = SimpleDocTemplate(path, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm)
            styles = getSampleStyleSheet()
            st_cell = ParagraphStyle("cell", parent=styles["Normal"], fontSize=7.5, leading=9.5)
            st_hdr = ParagraphStyle("hdr", parent=styles["Normal"], fontSize=8, leading=10, textColor=colors.white)

            elems: list[Any] = [
                Paragraph(
                    f"<b>Journal des Transactions Utilisateurs</b> — Édité le {datetime.now().strftime('%d/%m/%Y à %H:%M')} "
                    f"({len(self._rows_cache)} entrée(s))",
                    styles["Heading3"],
                ),
                Spacer(1, 4 * mm),
            ]
            tbl_data = [[
                Paragraph("<b>Date & Heure</b>", st_hdr),
                Paragraph("<b>Utilisateur</b>", st_hdr),
                Paragraph("<b>Action</b>", st_hdr),
                Paragraph("<b>Module</b>", st_hdr),
                Paragraph("<b>Société</b>", st_hdr),
                Paragraph("<b>Résumé</b>", st_hdr),
            ]]
            for rec in self._rows_cache:
                tbl_data.append([
                    Paragraph(rec["created_at"], st_cell),
                    Paragraph(rec["user"], st_cell),
                    Paragraph(f"<b>{rec['action']}</b>", st_cell),
                    Paragraph(rec["module"], st_cell),
                    Paragraph(rec["societe"], st_cell),
                    Paragraph(rec["summary"].replace("&", "&amp;").replace("<", "&lt;"), st_cell),
                ])
            t = Table(tbl_data, colWidths=[30 * mm, 38 * mm, 26 * mm, 38 * mm, 44 * mm, 96 * mm], repeatRows=1)
            t.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]))
            elems.append(t)
            doc.build(elems)
            styled_info(self, "Export PDF réussi ✅", f"Rapport généré ({len(self._rows_cache)} ligne(s)) :\n{path}")
        except Exception as e:
            styled_critical(self, "Erreur PDF", str(e))

    def _purge_old_entries(self) -> None:
        days, ok = QInputDialog.getInt(
            self,
            "Purger les anciens journaux",
            "Supprimer les transactions antérieures à combien de jours ?",
            180,
            30,
            3650,
            30,
        )
        if not ok:
            return
        cutoff = datetime.now() - timedelta(days=days)
        if not styled_question(
            self,
            "Confirmer la purge",
            f"Voulez-vous supprimer définitivement toutes les entrées du journal antérieures au {cutoff.strftime('%d/%m/%Y')} ?",
        ):
            return
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if not session:
            return
        try:
            from models import AuditTransaction
            session.info["_audit_disabled"] = True
            cnt = session.query(AuditTransaction).filter(AuditTransaction.created_at < cutoff).delete(synchronize_session=False)
            session.commit()
            styled_info(self, "Purge terminée", f"{cnt} entrée(s) supprimée(s).")
            self._load_entries()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()
