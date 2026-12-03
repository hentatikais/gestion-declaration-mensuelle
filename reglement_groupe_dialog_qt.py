# -*- coding: utf-8 -*-
"""
reglement_groupe_dialog_qt.py
=============================
Dialogue de règlement groupé (paiement de plusieurs factures en même temps)
avec saisie d'une référence commune (N° de chèque, référence virement, traite…)
et répartition automatique (FIFO) ou manuelle.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from PySide6.QtCore import Qt, QDate, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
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

from base_dialog_qt import BaseDialogQt
from theme_qt import COLORS, apply_calendar_style, apply_table_theme
from utils_math import flt

logger = logging.getLogger(__name__)

MODES_PAIEMENT = ("Virement", "Chèque", "Traite", "Espèces", "Carte")


# ─────────────────────────────────────────────────────────────────────────────
# Fonctions métier pures (testables indépendamment de l'UI)
# ─────────────────────────────────────────────────────────────────────────────

def calculer_reste_a_payer_factures(
    session,
    sens: str,
    facture_ids: list[int],
) -> list[dict]:
    """Charge les factures sélectionnées et calcule leur reste à payer.

    Pour les achats, tient compte de la retenue à la source uniquement si le
    certificat TEJ lié est confirmé (`confirmation_num` renseigné). Si un même
    certificat groupé couvre plusieurs factures, son montant est réparti au
    prorata de leur assiette HT/TTC sans jamais être déduit deux fois.
    """
    from models import FactureAchat, FactureVente, RetenueDetail

    if not facture_ids:
        return []

    is_achat = (sens or "").strip().lower().startswith("achat")
    model = FactureAchat if is_achat else FactureVente
    rows = (
        session.query(model)
        .filter(model.id.in_(facture_ids))
        .order_by(model.date_facture.asc(), model.id.asc())
        .all()
    )

    # Pré-calcul RS confirmée TEJ pour les achats (sans double comptage sur certificats groupés)
    rs_par_facture: dict[int, float] = {}
    if is_achat:
        from models import TejSubmissionLog
        confirmed_tej_decls: set[int] = set()
        try:
            for log in session.query(TejSubmissionLog).all():
                st = (getattr(log, "statut", "") or "").strip()
                cn = (getattr(log, "confirmation_num", "") or "").strip()
                if st in ("Déposé sur TEJ", "Confirmé") and cn and log.declaration_id:
                    confirmed_tej_decls.add(log.declaration_id)
        except Exception:
            pass

        rd_ids = {
            getattr(f, "retenue_detail_id", None)
            for f in rows
            if getattr(f, "retenue_detail_id", None)
        }
        rd_map: dict[int, float] = {}
        if rd_ids and confirmed_tej_decls:
            for rd in session.query(RetenueDetail).filter(RetenueDetail.id.in_(rd_ids)).all():
                if rd.declaration_id in confirmed_tej_decls:
                    rd_map[rd.id] = float(rd.montant_retenue or 0.0)

        # Grouper les factures par certificat pour répartir proportionnellement si groupé
        by_rd: dict[int, list] = {}
        for f in rows:
            rd_id = getattr(f, "retenue_detail_id", None)
            if rd_id and rd_id in rd_map:
                by_rd.setdefault(rd_id, []).append(f)

        for rd_id, group_facs in by_rd.items():
            rs_total = rd_map[rd_id]
            all_linked = (
                session.query(FactureAchat)
                .filter(FactureAchat.retenue_detail_id == rd_id)
                .all()
            )
            if len(all_linked) <= 1:
                rs_par_facture[group_facs[0].id] = flt(rs_total)
            else:
                bases = [
                    max(0.0, float(x.total_ttc or 0.0) - float(x.timbre or 0.0))
                    for x in all_linked
                ]
                tot_base = sum(bases)
                if tot_base > 0.001:
                    for f in group_facs:
                        b = max(0.0, float(f.total_ttc or 0.0) - float(f.timbre or 0.0))
                        rs_par_facture[f.id] = flt(rs_total * (b / tot_base))
                else:
                    part = flt(rs_total / max(1, len(all_linked)))
                    for f in group_facs:
                        rs_par_facture[f.id] = part

    result: list[dict] = []
    for f in rows:
        is_avoir = (getattr(f, "type_facture", "Normal") or "").strip().lower().startswith("avoir")
        if is_avoir:
            continue
        ttc = flt(abs(float(f.total_ttc or 0.0)))
        rs_tej = rs_par_facture.get(f.id, 0.0) if is_achat else 0.0
        net_du = flt(max(0.0, ttc - rs_tej))
        deja_paye = flt(float(getattr(f, "montant_paye", 0.0) or 0.0))
        reste = flt(max(0.0, net_du - deja_paye))
        d_fac = getattr(f, "date_facture", None)
        tiers_nom = getattr(f, "fournisseur", None) if is_achat else getattr(f, "client", None)
        result.append({
            "id": f.id,
            "numero": getattr(f, "facture_numero", None) or f"#{f.id}",
            "date": d_fac.strftime("%d/%m/%Y") if d_fac else "—",
            "tiers": tiers_nom or "—",
            "ttc": ttc,
            "rs_tej": rs_tej,
            "net_du": net_du,
            "deja_paye": deja_paye,
            "reste": reste,
            "mode_existant": getattr(f, "mode_paiement", None) or "",
            "ref_existante": getattr(f, "reference_paiement", None) or "",
        })
    return result


def repartir_montant_fifo(
    rows: list[dict],
    montant_global: float,
) -> dict[int, float]:
    """Répartit `montant_global` sur les factures dans l'ordre (FIFO)."""
    restant = flt(max(0.0, float(montant_global or 0.0)))
    alloc: dict[int, float] = {}
    for row in rows:
        fid = row["id"]
        du = flt(max(0.0, float(row.get("reste", 0.0))))
        if restant <= 0.0005 or du <= 0.0005:
            alloc[fid] = 0.0
            continue
        part = flt(min(du, restant))
        alloc[fid] = part
        restant = flt(max(0.0, restant - part))
    return alloc


def appliquer_reglement_groupe(
    session,
    sens: str,
    allocations: list[tuple[int, float]],
    mode_paiement: Optional[str],
    date_paiement: Optional[date],
    reference_paiement: Optional[str],
) -> tuple[int, float]:
    """Applique un règlement groupé (ou unitaire) en une transaction.

    Met à jour `montant_paye`, `mode_paiement`, `date_paiement` et
    `reference_paiement` sur chaque facture ayant un montant > 0.
    Retourne `(nb_factures_maj, total_regle)`.
    """
    from models import FactureAchat, FactureVente

    is_achat = (sens or "").strip().lower().startswith("achat")
    model = FactureAchat if is_achat else FactureVente
    ref_clean = (reference_paiement or "").strip()

    nb_maj = 0
    total_regle = 0.0
    for fid, montant in allocations:
        m_val = flt(float(montant or 0.0))
        if m_val <= 0.0005:
            continue
        f = session.query(model).filter_by(id=fid).first()
        if f is None:
            continue
        ancien = flt(float(getattr(f, "montant_paye", 0.0) or 0.0))
        f.montant_paye = flt(ancien + m_val)
        if mode_paiement:
            f.mode_paiement = mode_paiement
        if date_paiement is not None:
            f.date_paiement = date_paiement
        if ref_clean and hasattr(f, "reference_paiement"):
            old_ref = (getattr(f, "reference_paiement", None) or "").strip()
            if not old_ref or old_ref == ref_clean:
                f.reference_paiement = ref_clean[:100]
            elif ref_clean not in old_ref:
                combined = f"{old_ref} / {ref_clean}"
                f.reference_paiement = combined[:100]
        nb_maj += 1
        total_regle = flt(total_regle + m_val)

    return nb_maj, total_regle


# ─────────────────────────────────────────────────────────────────────────────
# Dialogue Qt
# ─────────────────────────────────────────────────────────────────────────────

class ReglementGroupeDialogQt(BaseDialogQt):
    """Dialogue permettant de régler plusieurs factures en une seule opération."""

    reglement_saved = Signal(int, float)  # (nb_factures, total_regle)

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager,
        sens: str,
        facture_ids: list[int],
        tiers_nom: str = "",
    ):
        self._sens = "Achat" if (sens or "").strip().lower().startswith("achat") else "Vente"
        self._facture_ids = list(dict.fromkeys(facture_ids))
        self._tiers_nom = tiers_nom
        self._rows: list[dict] = []
        self._row_checks: list[QCheckBox] = []
        self._row_spins: list[QDoubleSpinBox] = []
        self._updating_ui = False

        titre = (
            f"Règlement groupé ({self._sens}s"
            + (f" — {tiers_nom}" if tiers_nom else "")
            + ")"
        )
        super().__init__(parent, db_manager, titre, modal=True)
        self.resize(980, 620)
        self._build_ui()
        self._load_factures()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # ── En-tête ──────────────────────────────────────────────────────────
        hdr = QLabel(
            f"<b>💳 Règlement groupé — {self._sens}s</b>"
            + (f" &nbsp;|&nbsp; Tiers : <b>{self._tiers_nom}</b>" if self._tiers_nom else "")
        )
        hdr.setStyleSheet(f"font-size: 11.5pt; color: {COLORS['text_primary']};")
        root.addWidget(hdr)

        # ── Paramètres communs du règlement ──────────────────────────────────
        grp = QGroupBox("Informations communes du paiement")
        form = QFormLayout(grp)
        form.setContentsMargins(12, 10, 12, 10)
        form.setSpacing(8)

        row1 = QHBoxLayout()
        row1.setSpacing(12)

        self._mode_combo = QComboBox()
        self._mode_combo.wheelEvent = lambda e: e.ignore()
        for mp in MODES_PAIEMENT:
            self._mode_combo.addItem(mp, userData=mp)
        row1.addWidget(self._mode_combo, stretch=1)

        row1.addWidget(QLabel("Date :"))
        self._date_edit = QDateEdit()
        self._date_edit.setCalendarPopup(True)
        self._date_edit.setDisplayFormat("dd/MM/yyyy")
        self._date_edit.setDate(QDate.currentDate())
        apply_calendar_style(self._date_edit)
        row1.addWidget(self._date_edit)

        row1.addWidget(QLabel("Réf. / N° chèque ou virement :"))
        self._ref_edit = QLineEdit()
        self._ref_edit.setPlaceholderText("Ex : CHQ-123456, VIR-2026-04...")
        self._ref_edit.setMaxLength(100)
        row1.addWidget(self._ref_edit, stretch=2)
        form.addRow("Mode de paiement :", row1)

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        self._spin_global = QDoubleSpinBox()
        self._spin_global.setDecimals(3)
        self._spin_global.setRange(0.0, 999_999_999.0)
        self._spin_global.setSuffix(" D")
        self._spin_global.setAlignment(Qt.AlignmentFlag.AlignRight)
        self._spin_global.wheelEvent = lambda e: e.ignore()
        row2.addWidget(self._spin_global)

        self._btn_fifo = QPushButton("🔄 Répartir (FIFO)")
        self._btn_fifo.setToolTip(
            "Ventile le montant global saisi sur les factures cochées par ordre chronologique"
        )
        self._btn_fifo.clicked.connect(self._on_repartir_fifo)
        row2.addWidget(self._btn_fifo)

        self._btn_solder = QPushButton("⚡ Tout solder")
        self._btn_solder.setToolTip("Met « À régler » égal au reste dû pour toutes les factures cochées")
        self._btn_solder.clicked.connect(self._on_tout_solder)
        row2.addWidget(self._btn_solder)

        row2.addStretch()
        form.addRow("Montant global (D) :", row2)

        root.addWidget(grp)

        # ── Tableau des factures ─────────────────────────────────────────────
        is_achat = self._sens == "Achat"
        cols = (
            ["✓", "N° Facture", "Date", "Fournisseur", "TTC (D)", "RS TEJ (D)", "Déjà payé (D)", "Reste dû (D)", "À régler (D)", "Réf. existante"]
            if is_achat else
            ["✓", "N° Facture", "Date", "Client", "TTC (D)", "Déjà payé (D)", "Reste dû (D)", "À régler (D)", "Réf. existante"]
        )
        self._is_achat = is_achat
        self._table = QTableWidget(0, len(cols))
        self._table.setHorizontalHeaderLabels(cols)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        apply_table_theme(self._table)

        h = self._table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for c in range(4, len(cols)):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        root.addWidget(self._table, stretch=1)

        # ── Résumé & boutons ─────────────────────────────────────────────────
        foot = QHBoxLayout()
        self._lbl_summary = QLabel("0 facture(s) sélectionnée(s) | Total à régler : 0.000 D")
        self._lbl_summary.setStyleSheet(f"font-weight: 700; color: {COLORS['text_primary']};")
        foot.addWidget(self._lbl_summary, stretch=1)

        btn_cancel = QPushButton("Annuler")
        btn_cancel.clicked.connect(self.reject)
        foot.addWidget(btn_cancel)

        self._btn_save = QPushButton("💾 Enregistrer le règlement groupé")
        self._btn_save.setProperty("variant", "primary")
        self._btn_save.clicked.connect(self._on_save)
        foot.addWidget(self._btn_save)
        root.addLayout(foot)

    @staticmethod
    def _fmt(v: float) -> str:
        return f"{v:,.3f}".replace(",", "\u202f")

    def _load_factures(self) -> None:
        with self._get_session() as session:
            self._rows = calculer_reste_a_payer_factures(
                session, self._sens, self._facture_ids
            )

        self._table.setRowCount(0)
        self._row_checks.clear()
        self._row_spins.clear()

        self._updating_ui = True
        try:
            for idx, r in enumerate(self._rows):
                self._table.insertRow(idx)

                chk_w = QWidget()
                chk_l = QHBoxLayout(chk_w)
                chk_l.setContentsMargins(0, 0, 0, 0)
                chk_l.setAlignment(Qt.AlignmentFlag.AlignCenter)
                chk = QCheckBox()
                chk.setChecked(r["reste"] > 0.005)
                chk.toggled.connect(lambda checked, i=idx: self._on_row_toggled(i, checked))
                chk_l.addWidget(chk)
                self._table.setCellWidget(idx, 0, chk_w)
                self._row_checks.append(chk)

                col = 1
                self._table.setItem(idx, col, QTableWidgetItem(r["numero"])); col += 1
                self._table.setItem(idx, col, QTableWidgetItem(r["date"])); col += 1
                self._table.setItem(idx, col, QTableWidgetItem(r["tiers"])); col += 1

                it_ttc = QTableWidgetItem(self._fmt(r["ttc"]))
                it_ttc.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._table.setItem(idx, col, it_ttc); col += 1

                if self._is_achat:
                    it_rs = QTableWidgetItem(self._fmt(r["rs_tej"]) if r["rs_tej"] > 0.001 else "—")
                    it_rs.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._table.setItem(idx, col, it_rs); col += 1

                it_paye = QTableWidgetItem(self._fmt(r["deja_paye"]))
                it_paye.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._table.setItem(idx, col, it_paye); col += 1

                it_reste = QTableWidgetItem(self._fmt(r["reste"]))
                it_reste.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                f_bold = QFont()
                f_bold.setBold(True)
                it_reste.setFont(f_bold)
                if r["reste"] <= 0.005:
                    it_reste.setForeground(QColor("#059669"))
                self._table.setItem(idx, col, it_reste); col += 1

                spin = QDoubleSpinBox()
                spin.setDecimals(3)
                spin.setRange(0.0, max(999_999_999.0, r["ttc"]))
                spin.setValue(r["reste"] if r["reste"] > 0.005 else 0.0)
                spin.setAlignment(Qt.AlignmentFlag.AlignRight)
                spin.setMinimumWidth(115)
                spin.wheelEvent = lambda e: e.ignore()
                spin.valueChanged.connect(lambda _v, i=idx: self._on_spin_changed(i))
                self._table.setCellWidget(idx, col, spin)
                self._row_spins.append(spin)
                col += 1

                self._table.setItem(idx, col, QTableWidgetItem(r["ref_existante"] or "—"))

            tot_initial = flt(sum(sp.value() for sp in self._row_spins))
            self._spin_global.setValue(tot_initial)
        finally:
            self._updating_ui = False

        self._update_summary()

    def _on_row_toggled(self, idx: int, checked: bool) -> None:
        if self._updating_ui:
            return
        self._updating_ui = True
        try:
            self._row_spins[idx].setValue(self._rows[idx]["reste"] if checked else 0.0)
            self._spin_global.setValue(flt(sum(sp.value() for sp in self._row_spins)))
        finally:
            self._updating_ui = False
        self._update_summary()

    def _on_spin_changed(self, idx: int) -> None:
        if self._updating_ui:
            return
        self._updating_ui = True
        try:
            val = self._row_spins[idx].value()
            self._row_checks[idx].setChecked(val > 0.0005)
            self._spin_global.setValue(flt(sum(sp.value() for sp in self._row_spins)))
        finally:
            self._updating_ui = False
        self._update_summary()

    def _on_repartir_fifo(self) -> None:
        checked_rows = [
            self._rows[i]
            for i, chk in enumerate(self._row_checks)
            if chk.isChecked()
        ]
        if not checked_rows:
            self.show_warning("Cochez au moins une facture à régler.")
            return
        alloc = repartir_montant_fifo(checked_rows, self._spin_global.value())
        self._updating_ui = True
        try:
            for i, r in enumerate(self._rows):
                if self._row_checks[i].isChecked():
                    self._row_spins[i].setValue(alloc.get(r["id"], 0.0))
                else:
                    self._row_spins[i].setValue(0.0)
        finally:
            self._updating_ui = False
        self._update_summary()

    def _on_tout_solder(self) -> None:
        self._updating_ui = True
        try:
            for i, r in enumerate(self._rows):
                if self._row_checks[i].isChecked():
                    self._row_spins[i].setValue(r["reste"])
                else:
                    self._row_spins[i].setValue(0.0)
            self._spin_global.setValue(flt(sum(sp.value() for sp in self._row_spins)))
        finally:
            self._updating_ui = False
        self._update_summary()

    def _update_summary(self) -> None:
        nb = sum(1 for sp in self._row_spins if sp.value() > 0.0005)
        tot_regl = flt(sum(sp.value() for sp in self._row_spins))
        tot_reste_avant = flt(
            sum(self._rows[i]["reste"] for i, chk in enumerate(self._row_checks) if chk.isChecked())
        )
        tot_reste_apres = flt(max(0.0, tot_reste_avant - tot_regl))
        self._lbl_summary.setText(
            f"{nb} facture(s) à régler  |  Total versé : {self._fmt(tot_regl)} D  "
            f"|  Reste après règlement : {self._fmt(tot_reste_apres)} D"
        )
        self._btn_save.setEnabled(nb > 0)

    def _on_save(self) -> None:
        allocations = [
            (self._rows[i]["id"], flt(sp.value()))
            for i, sp in enumerate(self._row_spins)
            if sp.value() > 0.0005
        ]
        if not allocations:
            self.show_warning("Aucune facture avec un montant à régler > 0.")
            return

        mode = self._mode_combo.currentData()
        qd = self._date_edit.date()
        dt_pay = date(qd.year(), qd.month(), qd.day())
        ref = self._ref_edit.text().strip()

        try:
            with self._get_session() as session:
                nb_maj, total_regle = appliquer_reglement_groupe(
                    session,
                    self._sens,
                    allocations,
                    mode_paiement=mode,
                    date_paiement=dt_pay,
                    reference_paiement=ref,
                )
            self.reglement_saved.emit(nb_maj, total_regle)
            self.show_info(
                f"Règlement groupé enregistré sur {nb_maj} facture(s) "
                f"pour un total de {self._fmt(total_regle)} D"
                + (f" (Réf. : {ref})." if ref else ".")
            )
            self.accept()
        except Exception as e:
            logger.error(f"ReglementGroupeDialogQt._on_save: {e}", exc_info=True)
            self.show_error(f"Erreur lors de l'enregistrement du règlement groupé :\n{e}")
