# -*- coding: utf-8 -*-
# recherche_globale_dialog_qt.py
"""
Recherche Globale sur toutes les factures (Achats & Ventes) — PySide6 (Sprint 4 — #E)

Permet de rechercher instantanément une facture (par N°, fournisseur/client, montant TTC ou date)
sur l'ensemble des déclarations d'une société (tous exercices ou exercice filtré),
et d'ouvrir la déclaration correspondante par double-clic.
"""
from __future__ import annotations

import logging
from typing import Optional, Callable

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QComboBox,
    QPushButton, QTableWidget, QTableWidgetItem, QAbstractItemView, QHeaderView
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor

from theme_qt import COLORS, apply_table_theme
from msgbox_qt import _btn_style

logger = logging.getLogger(__name__)


def search_all_factures(
    db_manager,
    query: str = "",
    societe_id: Optional[int] = None,
    annee: Optional[int] = None,
    sens: str = "all",  # 'all' | 'achat' | 'vente'
    limit: int = 300,
) -> list[dict]:
    """Recherche dans toutes les factures d'achat et de vente."""
    from models import FactureAchat, FactureVente, DeclarationMensuelle
    from compat_bridge import get_current_user
    from permissions_manager import get_allowed_societe_ids

    q_norm = (query or "").strip().lower()
    results: list[dict] = []
    allowed_ids = get_allowed_societe_ids(get_current_user())
    if societe_id is not None:
        if allowed_ids is not None and societe_id not in allowed_ids:
            return results
    elif allowed_ids is not None and not allowed_ids:
        return results

    session = db_manager.get_session() if db_manager else None
    if not session:
        return results

    try:
        if sens in ("all", "achat"):
            qa = (
                session.query(FactureAchat, DeclarationMensuelle.mois, DeclarationMensuelle.annee)
                .outerjoin(DeclarationMensuelle, FactureAchat.declaration_id == DeclarationMensuelle.id)
            )
            if societe_id is not None:
                qa = qa.filter(FactureAchat.societe_id == societe_id)
            elif allowed_ids is not None:
                qa = qa.filter(FactureAchat.societe_id.in_(allowed_ids))
            if annee is not None:
                qa = qa.filter(DeclarationMensuelle.annee == annee)
            for fa, mois, an in qa.order_by(FactureAchat.date_facture.desc()).all():
                date_s = fa.date_facture.strftime("%d/%m/%Y") if fa.date_facture else ""
                num_s = fa.facture_numero or ""
                tiers_s = fa.fournisseur or ""
                ttc_s = f"{float(fa.total_ttc or 0.0):.3f}"
                if q_norm:
                    haystack = f"{num_s} {tiers_s} {date_s} {ttc_s}".lower()
                    if not all(tok in haystack for tok in q_norm.split()):
                        continue
                results.append({
                    "id": fa.id,
                    "declaration_id": fa.declaration_id,
                    "sens": "Achat",
                    "periode": f"{mois:02d}/{an}" if (mois and an) else "—",
                    "date": date_s or "—",
                    "numero": num_s or "—",
                    "tiers": tiers_s or "—",
                    "ht": float(fa.total_ht or 0.0),
                    "ttc": float(fa.total_ttc or 0.0),
                    "paye": float(getattr(fa, "montant_paye", 0.0) or 0.0),
                })
                if len(results) >= limit:
                    break

        if sens in ("all", "vente") and len(results) < limit:
            qv = (
                session.query(FactureVente, DeclarationMensuelle.mois, DeclarationMensuelle.annee)
                .outerjoin(DeclarationMensuelle, FactureVente.declaration_id == DeclarationMensuelle.id)
            )
            if societe_id is not None:
                qv = qv.filter(FactureVente.societe_id == societe_id)
            elif allowed_ids is not None:
                qv = qv.filter(FactureVente.societe_id.in_(allowed_ids))
            if annee is not None:
                qv = qv.filter(DeclarationMensuelle.annee == annee)
            for fv, mois, an in qv.order_by(FactureVente.date_facture.desc()).all():
                date_s = fv.date_facture.strftime("%d/%m/%Y") if fv.date_facture else ""
                num_s = fv.facture_numero or ""
                tiers_s = fv.client or ""
                ttc_s = f"{float(fv.total_ttc or 0.0):.3f}"
                if q_norm:
                    haystack = f"{num_s} {tiers_s} {date_s} {ttc_s}".lower()
                    if not all(tok in haystack for tok in q_norm.split()):
                        continue
                results.append({
                    "id": fv.id,
                    "declaration_id": fv.declaration_id,
                    "sens": "Vente",
                    "periode": f"{mois:02d}/{an}" if (mois and an) else "—",
                    "date": date_s or "—",
                    "numero": num_s or "—",
                    "tiers": tiers_s or "—",
                    "ht": float(fv.total_ht or 0.0),
                    "ttc": float(fv.total_ttc or 0.0),
                    "paye": float(getattr(fv, "montant_paye", 0.0) or 0.0),
                })
                if len(results) >= limit:
                    break
        return results
    finally:
        session.close()


class RechercheGlobaleFacturesDialogQt(QDialog):
    """Dialogue de recherche globale multi-mois / multi-exercices sur toutes les factures (Ctrl+F)."""

    COLS = ["Période", "Sens", "Date", "N° Facture", "Fournisseur / Client", "Total HT (D)", "Total TTC (D)", "Payé (D)"]

    def __init__(
        self,
        parent,
        db_manager,
        societe_id: Optional[int] = None,
        on_open_declaration: Optional[Callable[[int], None]] = None,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.on_open_declaration = on_open_declaration
        self._results: list[dict] = []

        self.setWindowTitle("🔍 Recherche Globale — Factures (Achats & Ventes)")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(980, 560)
        self._build_ui()
        self._run_search()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(10)

        bar = QHBoxLayout()
        self._txt_query = QLineEdit()
        self._txt_query.setPlaceholderText("Rechercher par N° facture, nom tiers, montant ou date…")
        self._txt_query.setClearButtonEnabled(True)
        self._txt_query.textChanged.connect(self._run_search)
        bar.addWidget(self._txt_query, stretch=3)

        self._combo_sens = QComboBox()
        self._combo_sens.addItem("Tous (Achats & Ventes)", userData="all")
        self._combo_sens.addItem("📉 Achats uniquement", userData="achat")
        self._combo_sens.addItem("📈 Ventes uniquement", userData="vente")
        self._combo_sens.currentIndexChanged.connect(self._run_search)
        bar.addWidget(self._combo_sens)

        self._combo_annee = QComboBox()
        self._combo_annee.addItem("Toutes les années", userData=None)
        self._load_years()
        self._combo_annee.currentIndexChanged.connect(self._run_search)
        bar.addWidget(self._combo_annee)
        vl.addLayout(bar)

        self._table = QTableWidget(0, len(self.COLS))
        self._table.setHorizontalHeaderLabels(self.COLS)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.verticalHeader().setVisible(False)
        self._table.setSortingEnabled(True)
        self._table.doubleClicked.connect(self._open_selected)
        apply_table_theme(self._table)

        h = self._table.horizontalHeader()
        for c in range(len(self.COLS)):
            mode = QHeaderView.ResizeMode.Stretch if c == 4 else QHeaderView.ResizeMode.ResizeToContents
            h.setSectionResizeMode(c, mode)
        vl.addWidget(self._table, stretch=1)

        foot = QHBoxLayout()
        self._lbl_summary = QLabel("0 facture(s)")
        self._lbl_summary.setStyleSheet("font-weight: 600;")
        foot.addWidget(self._lbl_summary)
        foot.addStretch()

        btn_open = QPushButton("📂 Ouvrir la déclaration")
        btn_open.setStyleSheet(_btn_style(COLORS.get("primary", "#3B82F6"), "#FFFFFF"))
        btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_open.clicked.connect(self._open_selected)
        foot.addWidget(btn_open)

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

        self._txt_query.setFocus()

    def _load_years(self):
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import DeclarationMensuelle
            q = session.query(DeclarationMensuelle.annee).distinct()
            if self.societe_id is not None:
                q = q.filter(DeclarationMensuelle.societe_id == self.societe_id)
            years = sorted([r[0] for r in q.all() if r[0]], reverse=True)
            for y in years:
                self._combo_annee.addItem(str(y), userData=int(y))
        finally:
            session.close()

    def _run_search(self):
        self._results = search_all_factures(
            self.db_manager,
            query=self._txt_query.text(),
            societe_id=self.societe_id,
            annee=self._combo_annee.currentData(),
            sens=self._combo_sens.currentData() or "all",
        )
        t = self._table
        was_sort = t.isSortingEnabled()
        t.setSortingEnabled(False)
        try:
            t.setRowCount(0)
            tot_ttc = 0.0
            for it in self._results:
                row = t.rowCount()
                t.insertRow(row)
                tot_ttc += it["ttc"]
                vals = [
                    it["periode"],
                    "📉 Achat" if it["sens"] == "Achat" else "📈 Vente",
                    it["date"],
                    it["numero"],
                    it["tiers"],
                    f"{it['ht']:,.3f}".replace(",", " "),
                    f"{it['ttc']:,.3f}".replace(",", " "),
                    f"{it['paye']:,.3f}".replace(",", " "),
                ]
                for c, txt in enumerate(vals):
                    cell = QTableWidgetItem(txt)
                    if c == 0:
                        cell.setData(Qt.ItemDataRole.UserRole, it["declaration_id"])
                    if c in (0, 1, 2, 3):
                        cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    elif c >= 5:
                        cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    if c == 1:
                        cell.setForeground(QColor("#2563EB" if it["sens"] == "Achat" else "#059669"))
                    t.setItem(row, c, cell)
            self._lbl_summary.setText(
                f"{len(self._results)} facture(s) trouvée(s)   |   Total TTC : {tot_ttc:,.3f} D".replace(",", " ")
            )
        finally:
            t.setSortingEnabled(was_sort)

    def _open_selected(self):
        row = self._table.currentRow()
        if row < 0:
            return
        it0 = self._table.item(row, 0)
        decl_id = it0.data(Qt.ItemDataRole.UserRole) if it0 else None
        if decl_id and self.on_open_declaration:
            self.on_open_declaration(decl_id)
            self.accept()
