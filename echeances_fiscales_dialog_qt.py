# -*- coding: utf-8 -*-
# echeances_fiscales_dialog_qt.py
"""
Calendrier des Échéances Fiscales Tunisiennes — PySide6 (Sprint 2 — #2)

Affiche pour une société et un exercice donnés les 12 déclarations mensuelles,
leurs dates limites légales de dépôt (J+28 mois suivant pour PM, J+15 pour PP),
le statut réel en base, les alertes de retard et permet d'exporter le calendrier en Excel.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional, Callable

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QAbstractItemView, QHeaderView,
    QSpinBox, QComboBox, QFrame, QFileDialog
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont

from constants import MOIS_NOMS
from theme_qt import COLORS, apply_table_theme
from msgbox_qt import styled_info, styled_warning, styled_critical, _btn_style

logger = logging.getLogger(__name__)


def compute_deadline(annee: int, mois: int, jour_limite: int = 28) -> date:
    """Calcule la date limite légale de dépôt pour la déclaration (mois, annee) :
    mois suivant au jour `jour_limite` (28 pour PM, 15 pour PP)."""
    if mois == 12:
        next_y, next_m = annee + 1, 1
    else:
        next_y, next_m = annee, mois + 1
    # Sécurité pour février (28 toujours valide)
    return date(next_y, next_m, min(jour_limite, 28))


def evaluate_echeance_status(
    decl_statut: Optional[str],
    deadline: date,
    today: Optional[date] = None,
) -> tuple[str, str]:
    """Retourne (code_alerte, libelle_alerte) pour une déclaration mensuelle.
    code_alerte ∈ {'ok', 'retard', 'proche', 'avenir'}.
    """
    ref = today or date.today()
    st_norm = (decl_statut or "").strip().lower()
    if st_norm in ("payee", "payée", "validee", "validée"):
        return ("ok", "✅ À jour")

    delta = (deadline - ref).days
    if delta < 0:
        return ("retard", f"🔴 En retard (J+{abs(delta)})")
    if delta <= 5:
        return ("proche", f"⏳ Échéance proche (J-{delta})")
    return ("avenir", f"📅 Dans {delta} j")


class EcheancesFiscalesDialogQt(QDialog):
    """Dialogue Calendrier des Échéances Fiscales pour une société."""

    COLS = [
        "Mois", "Date limite légale", "Statut déclaration",
        "Alerte échéance", "Montant déclaré (D)", "Date paiement", "Notes"
    ]

    def __init__(
        self,
        parent,
        db_manager,
        societe_id: Optional[int] = None,
        annee: Optional[int] = None,
        on_open_declaration: Optional[Callable[[int], None]] = None,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.annee = annee or date.today().year
        self.on_open_declaration = on_open_declaration
        self._row_decl_ids: dict[int, Optional[int]] = {}
        self._soc_nom = ""
        self._regime_initialized = False

        self.setWindowTitle("📅 Calendrier des Échéances Fiscales")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(980, 620)
        self._build_ui()
        self._load_data()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(12)

        # ── Barre supérieure (Société + Année + Régime) ───────────────────
        top = QHBoxLayout()
        self._lbl_soc = QLabel("<b>Société :</b> —")
        self._lbl_soc.setStyleSheet("font-size: 10.5pt;")
        top.addWidget(self._lbl_soc)
        top.addStretch()

        top.addWidget(QLabel("Exercice :"))
        self._spin_annee = QSpinBox()
        self._spin_annee.setRange(2000, 2100)
        self._spin_annee.setValue(self.annee)
        self._spin_annee.setFixedWidth(80)
        self._spin_annee.valueChanged.connect(self._load_data)
        top.addWidget(self._spin_annee)

        top.addSpacing(10)
        top.addWidget(QLabel("Délai légal :"))
        self._combo_regime = QComboBox()
        self._combo_regime.addItem("Personne Morale — Télédéclaration (20 du mois suivant)", userData=20)
        self._combo_regime.addItem("Personne Morale — Autres / Papier (28 du mois suivant)", userData=28)
        self._combo_regime.addItem("Personne Physique (15 du mois suivant)", userData=15)
        self._combo_regime.currentIndexChanged.connect(self._load_data)
        top.addWidget(self._combo_regime)
        vl.addLayout(top)

        # ── Cartes KPI ────────────────────────────────────────────────────
        cards = QHBoxLayout()
        cards.setSpacing(10)

        def _make_card(title: str, bg: str, fg: str):
            fr = QFrame()
            fr.setStyleSheet(f"background:{bg}; border-radius:8px; border:1px solid {COLORS['border']}; padding:8px;")
            fl = QVBoxLayout(fr)
            fl.setContentsMargins(8, 6, 8, 6)
            fl.setSpacing(2)
            lt = QLabel(title)
            lt.setStyleSheet(f"font-size:8.5pt; font-weight:600; color:{COLORS['text_secondary']}; border:none; background:transparent;")
            lv = QLabel("0")
            lv.setStyleSheet(f"font-size:14pt; font-weight:bold; color:{fg}; border:none; background:transparent;")
            fl.addWidget(lt)
            fl.addWidget(lv)
            return fr, lv

        c1, self._kpi_ok = _make_card("✅ Déclarations à jour", COLORS['success_light'], COLORS['success'])
        c2, self._kpi_retard = _make_card("🔴 En retard", COLORS['error_light'], COLORS['error'])
        c3, self._kpi_proche = _make_card("⏳ Échéance proche", COLORS['warning_light'], COLORS['warning'])
        c4, self._kpi_total = _make_card("💰 Total déclaré (exercice)", COLORS['info_light'], COLORS['info'])
        for c in (c1, c2, c3, c4):
            cards.addWidget(c)
        vl.addLayout(cards)

        # ── Tableau 12 mois ───────────────────────────────────────────────
        self._table = QTableWidget(0, len(self.COLS))
        self._table.setHorizontalHeaderLabels(self.COLS)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.verticalHeader().setVisible(False)
        self._table.doubleClicked.connect(self._on_double_click)
        apply_table_theme(self._table)

        h = self._table.horizontalHeader()
        for idx in range(len(self.COLS) - 1):
            h.setSectionResizeMode(idx, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(len(self.COLS) - 1, QHeaderView.ResizeMode.Stretch)
        vl.addWidget(self._table, stretch=1)

        # ── Pied de fenêtre ───────────────────────────────────────────────
        foot = QHBoxLayout()
        lbl_hint = QLabel("💡 Double-cliquez sur un mois déclaré pour ouvrir directement sa déclaration.")
        lbl_hint.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 8.5pt; font-style: italic;")
        foot.addWidget(lbl_hint)
        foot.addStretch()

        btn_exp = QPushButton("📊 Exporter Excel")
        btn_exp.setStyleSheet(_btn_style(COLORS.get("success", "#10B981"), "#FFFFFF"))
        btn_exp.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_exp.clicked.connect(self._export_excel)
        foot.addWidget(btn_exp)

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    def _load_data(self):
        self.annee = self._spin_annee.value()
        jour_limite = int(self._combo_regime.currentData() or 28)
        self._row_decl_ids.clear()
        self._table.setRowCount(0)

        decls_by_month = {}
        session = self.db_manager.get_session() if self.db_manager else None
        if session:
            try:
                from models import DeclarationMensuelle, Societe
                from compat_bridge import get_current_user
                from permissions_manager import can_access_societe, filter_accessible_societes
                _u = get_current_user()
                if self.societe_id is None:
                    socs = filter_accessible_societes(
                        _u, session.query(Societe).order_by(Societe.raison_sociale).all()
                    )
                    if socs:
                        self.societe_id = socs[0].id
                if self.societe_id is not None and not can_access_societe(_u, self.societe_id):
                    self.societe_id = None
                if self.societe_id is not None:
                    soc = session.get(Societe, self.societe_id)
                    self._soc_nom = soc.raison_sociale if soc else f"Société #{self.societe_id}"
                    nat = (getattr(soc, "nature_dossier", None) or "PM").strip().upper() if soc else "PM"
                    td_raw = getattr(soc, "teledeclaration", True) if soc else True
                    is_teledecl = True if td_raw is None else bool(td_raw)
                    if not self._regime_initialized:
                        self._regime_initialized = True
                        if nat == "PP":
                            target_day = 15
                        else:
                            target_day = 20 if is_teledecl else 28
                        r_idx = self._combo_regime.findData(target_day)
                        if r_idx >= 0 and r_idx != self._combo_regime.currentIndex():
                            self._combo_regime.blockSignals(True)
                            self._combo_regime.setCurrentIndex(r_idx)
                            self._combo_regime.blockSignals(False)
                            jour_limite = target_day
                    if nat == "PP":
                        nat_badge = "👤 PP"
                    else:
                        nat_badge = "🏢 PM · 🌐 Télédécl." if is_teledecl else "🏢 PM · 📄 Papier"
                    self._lbl_soc.setText(f"<b>Société :</b> {self._soc_nom}  <span style='color:#64748B;'>({nat_badge})</span>")
                    from models import TypeDeclaration
                    decls = (
                        session.query(DeclarationMensuelle)
                        .filter_by(societe_id=self.societe_id, annee=self.annee)
                        .all()
                    )
                    def _decl_rank(x):
                        return (
                            1 if x.type_declaration == TypeDeclaration.RECTIFICATIVE else 0,
                            int(x.numero_rectification or 0),
                            int(x.id or 0),
                        )
                    for d in decls:
                        prev = decls_by_month.get(d.mois)
                        if prev is None or _decl_rank(d) > _decl_rank(prev):
                            decls_by_month[d.mois] = d
            finally:
                session.close()

        today = date.today()
        n_ok = n_retard = n_proche = 0
        tot_montant = 0.0

        for mois in range(1, 13):
            row = self._table.rowCount()
            self._table.insertRow(row)

            d = decls_by_month.get(mois)
            self._row_decl_ids[row] = d.id if d else None
            deadline = compute_deadline(self.annee, mois, jour_limite)

            statut_str = getattr(d.statut, "value", str(d.statut)) if (d and d.statut) else "Non créée"
            code, alerte_txt = evaluate_echeance_status(
                getattr(d.statut, "name", statut_str) if d else None,
                deadline,
                today=today,
            )

            if code == "ok":
                n_ok += 1
            elif code == "retard":
                n_retard += 1
            elif code == "proche":
                n_proche += 1

            montant = float(d.montant_total or 0.0) if d else 0.0
            tot_montant += montant
            date_pay_str = d.date_paiement.strftime("%d/%m/%Y") if (d and d.date_paiement) else "—"
            note_str = (getattr(d, "notes", None) or "").strip() if d else ""

            vals = [
                f"{mois:02d} — {MOIS_NOMS.get(mois, str(mois))}",
                deadline.strftime("%d/%m/%Y"),
                statut_str,
                alerte_txt,
                f"{montant:,.3f} D".replace(",", " ") if d else "—",
                date_pay_str,
                note_str,
            ]
            for c, txt in enumerate(vals):
                it = QTableWidgetItem(txt)
                if c in (1, 2, 3, 5):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                elif c == 4:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 3:
                    f = QFont()
                    f.setBold(True)
                    it.setFont(f)
                    if code == "ok":
                        it.setForeground(QColor("#059669"))
                    elif code == "retard":
                        it.setForeground(QColor("#DC2626"))
                    elif code == "proche":
                        it.setForeground(QColor("#D97706"))
                    else:
                        it.setForeground(QColor("#64748B"))
                self._table.setItem(row, c, it)

        self._kpi_ok.setText(f"{n_ok} / 12")
        self._kpi_retard.setText(str(n_retard))
        self._kpi_proche.setText(str(n_proche))
        self._kpi_total.setText(f"{tot_montant:,.3f} D".replace(",", " "))

    def _on_double_click(self):
        row = self._table.currentRow()
        decl_id = self._row_decl_ids.get(row)
        if decl_id and self.on_open_declaration:
            self.on_open_declaration(decl_id)
            self.accept()
        elif decl_id is None:
            styled_info(self, "Déclaration non créée", "Aucune déclaration enregistrée pour ce mois.")

    def _export_excel(self):
        default_name = f"Calendrier_Fiscal_{self.annee}.xlsx"
        filepath, _ = QFileDialog.getSaveFileName(
            self, "Exporter le calendrier fiscal", default_name, "Fichier Excel (*.xlsx)"
        )
        if not filepath:
            return
        if not filepath.lower().endswith(".xlsx"):
            filepath += ".xlsx"
        try:
            import openpyxl
            from openpyxl.styles import Font, PatternFill, Alignment
            from openpyxl.utils import get_column_letter
            wb = openpyxl.Workbook()
            ws = wb.active
            assert ws is not None
            ws.title = f"Echeances {self.annee}"
            ws.append([f"Calendrier des Échéances Fiscales — {self._soc_nom} — Exercice {self.annee}"])
            ws["A1"].font = Font(bold=True, size=12, color="1E3A8A")
            ws.append([])
            ws.append(self.COLS)
            fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
            for col_idx in range(1, len(self.COLS) + 1):
                cell = ws.cell(row=3, column=col_idx)
                cell.fill = fill
                cell.font = Font(bold=True, color="FFFFFF")
                cell.alignment = Alignment(horizontal="center")
            for r in range(self._table.rowCount()):
                ws.append([
                    it.text() if (it := self._table.item(r, c)) is not None else ""
                    for c in range(len(self.COLS))
                ])
            for col_idx, col_cells in enumerate(ws.columns, start=1):
                max_len = max((len(str(cell.value or "")) for cell in col_cells), default=12)
                ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 3, 12), 42)
            wb.save(filepath)
            styled_info(self, "Export réussi", f"✅ Calendrier fiscal exporté :\n\n{filepath}")
        except Exception as e:
            logger.error(f"Export calendrier fiscal: {e}", exc_info=True)
            styled_critical(self, "Erreur d'export", f"Impossible d'exporter le calendrier :\n{e}")
