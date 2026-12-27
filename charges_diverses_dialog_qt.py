# -*- coding: utf-8 -*-
# charges_diverses_dialog_qt.py
"""
Registre des Frais Généraux, Charges Financières & Autres Produits (Classes 61/62/63/65/75)
hors factures TVA, alimentant automatiquement l'État de Résultat Comptable & Fiscal.
"""
from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any, Optional, Callable

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QAbstractItemView, QHeaderView,
    QDoubleSpinBox, QSpinBox, QCheckBox, QLineEdit, QComboBox, QFrame,
    QFileDialog
)
from PySide6.QtCore import Qt

from theme_qt import COLORS, apply_table_theme
from msgbox_qt import styled_info, styled_warning, styled_critical, styled_question, _btn_style

logger = logging.getLogger(__name__)

# (Libellé catégorie, type_flux, non_deductible_defaut)
CATEGORIES_CHARGES = [
    ("61/62 — Assurances & Entretien",          "CHARGE_EXPLOITATION", False),
    ("62 — Déplacements, Missions & Carburant", "CHARGE_EXPLOITATION", False),
    ("62 — Télécom, Internet & Fournitures",    "CHARGE_EXPLOITATION", False),
    ("62 — Honoraires / Services hors TVA",     "CHARGE_EXPLOITATION", False),
    ("63 — Amendes & Pénalités (Non déd.)",     "CHARGE_EXPLOITATION", True),
    ("63 — Autres charges d'exploitation",      "CHARGE_EXPLOITATION", False),
    ("65 — Frais bancaires & Commissions",      "CHARGE_FINANCIERE",   False),
    ("65 — Intérêts d'emprunts & Agios",        "CHARGE_FINANCIERE",   False),
    ("74 — Subventions & Autres produits",      "PRODUIT",             False),
    ("75 — Produits financiers (intérêts)",     "PRODUIT_FINANCIER",   False),
]


class _ChargeEditDialog(QDialog):
    def __init__(self, parent, annee: int, charge: Any = None):
        super().__init__(parent)
        self.annee = annee
        self.charge = charge
        self.result_data: Optional[dict] = None
        self.setWindowTitle("🧾 Frais Généraux / Charge / Produit" + (" (Modifier)" if charge else " (Ajouter)"))
        self.setMinimumWidth(460)
        self._build_ui()
        if charge is not None:
            self._load()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        fl = QFormLayout()
        fl.setSpacing(8)

        self._cb_cat = QComboBox()
        for lbl, tflux, nd in CATEGORIES_CHARGES:
            self._cb_cat.addItem(lbl, userData=(lbl, tflux, nd))
        self._cb_cat.currentIndexChanged.connect(self._on_cat_changed)

        self._ed_date = QLineEdit(date(self.annee, date.today().month, min(date.today().day, 28)).strftime("%Y-%m-%d"))
        self._ed_date.setPlaceholderText("AAAA-MM-JJ")
        self._ed_lib = QLineEdit()
        self._ed_lib.setPlaceholderText("Ex: Assurance multirisque, Agios T1, Frais tenue compte…")
        self._sp_mt = QDoubleSpinBox()
        self._sp_mt.setRange(0.0, 999_999_999.0); self._sp_mt.setDecimals(3); self._sp_mt.setSuffix(" D")
        self._chk_nd = QCheckBox("Non déductible fiscalement (réintégration automatique IRPP/IS)")
        self._ed_ref = QLineEdit()
        self._ed_notes = QLineEdit()

        fl.addRow("Catégorie SCE :", self._cb_cat)
        fl.addRow("Date opération * :", self._ed_date)
        fl.addRow("Libellé * :", self._ed_lib)
        fl.addRow("Montant * :", self._sp_mt)
        fl.addRow("", self._chk_nd)
        fl.addRow("Référence / Pièce :", self._ed_ref)
        fl.addRow("Notes :", self._ed_notes)
        vl.addLayout(fl)

        btns = QHBoxLayout()
        btns.addStretch()
        b_ok = QPushButton("💾 Enregistrer")
        b_ok.setStyleSheet(_btn_style(COLORS.get("success", "#10B981"), "#FFFFFF"))
        b_ok.clicked.connect(self._accept)
        b_ca = QPushButton("Annuler")
        b_ca.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        b_ca.clicked.connect(self.reject)
        btns.addWidget(b_ok); btns.addWidget(b_ca)
        vl.addLayout(btns)

    def _on_cat_changed(self):
        data = self._cb_cat.currentData()
        if data:
            self._chk_nd.setChecked(bool(data[2]))

    def _load(self):
        c = self.charge
        if c is None:
            return
        for i in range(self._cb_cat.count()):
            if self._cb_cat.itemData(i)[0] == (c.categorie or ""):
                self._cb_cat.blockSignals(True)
                self._cb_cat.setCurrentIndex(i)
                self._cb_cat.blockSignals(False)
                break
        self._ed_date.setText(c.date_operation or "")
        self._ed_lib.setText(c.libelle or "")
        self._sp_mt.setValue(float(c.montant or 0.0))
        self._chk_nd.setChecked(bool(c.non_deductible_fiscal))
        self._ed_ref.setText(c.reference or "")
        self._ed_notes.setText(c.notes or "")

    def _accept(self):
        lib = self._ed_lib.text().strip()
        dt_txt = self._ed_date.text().strip()
        try:
            dt = datetime.strptime(dt_txt[:10], "%Y-%m-%d").date()
        except ValueError:
            styled_warning(self, "Attention", "Date invalide (format attendu : AAAA-MM-JJ).")
            return
        if not lib or self._sp_mt.value() <= 0:
            styled_warning(self, "Attention", "Libellé et montant (> 0) obligatoires.")
            return
        cat_data = self._cb_cat.currentData()
        self.result_data = {
            "annee": dt.year,
            "mois": dt.month,
            "date_operation": dt.strftime("%Y-%m-%d"),
            "categorie": cat_data[0] if cat_data else "Autres charges",
            "type_flux": cat_data[1] if cat_data else "CHARGE_EXPLOITATION",
            "libelle": lib,
            "montant": self._sp_mt.value(),
            "non_deductible_fiscal": self._chk_nd.isChecked(),
            "reference": self._ed_ref.text().strip() or None,
            "notes": self._ed_notes.text().strip() or None,
        }
        self.accept()


class ChargesDiversesDialogQt(QDialog):
    """Registre des Frais Généraux, Charges Financières et Autres Produits."""

    COLS = ["Date", "Type", "Catégorie", "Libellé", "Référence", "Montant (D)", "Fiscal"]

    def __init__(
        self,
        parent,
        db_manager,
        societe_id: Optional[int] = None,
        annee: Optional[int] = None,
        on_changed: Optional[Callable[[], None]] = None,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.annee = annee or date.today().year
        self.on_changed = on_changed
        self._soc_nom = ""
        self._row_ids: dict[int, int] = {}

        self.setWindowTitle("🧾 Frais Généraux, Charges Financières & Autres Produits")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setMinimumSize(920, 560)
        self.resize(1000, 620)
        self._build_ui()
        self._load_data()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(10)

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
        vl.addLayout(top)

        bar = QHBoxLayout()
        b_add = QPushButton("➕ Ajouter écriture")
        b_add.setStyleSheet(_btn_style(COLORS.get("success", "#10B981"), "#FFFFFF"))
        b_add.clicked.connect(self._add_charge)
        b_ed = QPushButton("✏️ Modifier")
        b_ed.setStyleSheet(_btn_style(COLORS.get("primary", "#2563EB"), "#FFFFFF"))
        b_ed.clicked.connect(self._edit_charge)
        b_del = QPushButton("🗑️ Supprimer")
        b_del.setStyleSheet(_btn_style("#DC2626", "#FFFFFF"))
        b_del.clicked.connect(self._del_charge)
        for b in (b_add, b_ed, b_del):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            bar.addWidget(b)
        bar.addStretch()
        vl.addLayout(bar)

        self._table = QTableWidget(0, len(self.COLS))
        self._table.setHorizontalHeaderLabels(self.COLS)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.verticalHeader().setVisible(False)
        self._table.doubleClicked.connect(self._edit_charge)
        apply_table_theme(self._table)
        h = self._table.horizontalHeader()
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for i in (0, 1, 2, 4, 5, 6):
            h.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        vl.addWidget(self._table, stretch=1)

        tot_fr = QFrame()
        tot_fr.setStyleSheet(
            f"background:{COLORS.get('surface', '#F8FAFC')}; "
            f"border:1px solid {COLORS.get('border', '#CBD5E1')}; border-radius:8px; padding:8px;"
        )
        tl = QHBoxLayout(tot_fr)
        self._lbl_tot = QLabel("Totaux : —")
        self._lbl_tot.setStyleSheet("font-weight:bold; font-size:9.5pt; border:none;")
        tl.addWidget(self._lbl_tot)
        vl.addWidget(tot_fr)

        foot = QHBoxLayout()
        b_exp = QPushButton("📊 Exporter Excel")
        b_exp.setStyleSheet(_btn_style(COLORS.get("primary", "#2563EB"), "#FFFFFF"))
        b_exp.clicked.connect(self._export_excel)
        foot.addWidget(b_exp)
        foot.addStretch()
        b_close = QPushButton("Fermer")
        b_close.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        b_close.clicked.connect(self.accept)
        foot.addWidget(b_close)
        vl.addLayout(foot)

    def _load_data(self):
        self.annee = self._spin_annee.value()
        self._row_ids.clear()
        self._table.setRowCount(0)
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import Societe, ChargeDiverse, DeclarationMensuelle, FactureAchat
            from utils_math import is_achat_frais_generaux, ratio_exercice_n
            from compat_bridge import get_current_user
            from permissions_manager import can_access_societe, filter_accessible_societes
            _u = get_current_user()
            if self.societe_id is None:
                socs = filter_accessible_societes(
                    _u, session.query(Societe).order_by(Societe.raison_sociale).all()
                )
                if socs:
                    self.societe_id = socs[0].id
            if self.societe_id is None or not can_access_societe(_u, self.societe_id):
                return
            soc = session.get(Societe, self.societe_id)
            self._soc_nom = soc.raison_sociale if soc else f"Société #{self.societe_id}"
            self._lbl_soc.setText(f"<b>Société :</b> {self._soc_nom}")

            rows = session.query(ChargeDiverse).filter_by(
                societe_id=self.societe_id, annee=self.annee
            ).order_by(ChargeDiverse.date_operation).all()

            # Factures d'achat typées "Frais généraux" sur l'exercice (1 déclaration active/mois : évite doublons rectificatives)
            from utils_fiscal import active_declarations_for_year
            decls_map = active_declarations_for_year(session, self.societe_id, self.annee)
            fg_factures = []
            if decls_map:
                for fa in session.query(FactureAchat).filter(
                    FactureAchat.declaration_id.in_(list(decls_map.keys()))
                ).order_by(FactureAchat.date_facture).all():
                    if not is_achat_frais_generaux(getattr(fa, "type_achat", None)):
                        continue
                    ratio_n = ratio_exercice_n(fa)
                    if ratio_n <= 0.0:
                        continue
                    sign = -1.0 if (getattr(fa, "type_facture", "Normal") or "").lower().startswith("avoir") else 1.0
                    mt_ht = round(sign * abs(float(fa.total_ht or 0.0)) * ratio_n, 3)
                    d_str = fa.date_facture.strftime("%Y-%m-%d") if getattr(fa, "date_facture", None) else f"{self.annee}-{decls_map.get(fa.declaration_id, 1):02d}-01"
                    mois_num = decls_map.get(fa.declaration_id, 0)
                    fourn = (fa.fournisseur or "Fournisseur").strip()
                    lib = f"{fourn} (Décl. {mois_num:02d}/{self.annee})" if mois_num else fourn
                    fg_factures.append((d_str, lib, fa.facture_numero or "—", mt_ht))

            # Reprises N+1 : factures de frais généraux déclarées en N+1 mais rattachées à l'exercice N (is_facture_n1=True)
            decls_next_map = active_declarations_for_year(session, self.societe_id, self.annee + 1)
            if decls_next_map:
                for fa in session.query(FactureAchat).filter(
                    FactureAchat.declaration_id.in_(list(decls_next_map.keys())),
                    FactureAchat.is_facture_n1 == True,
                ).order_by(FactureAchat.date_facture).all():
                    if not is_achat_frais_generaux(getattr(fa, "type_achat", None)):
                        continue
                    ratio_pour_n = round(1.0 - ratio_exercice_n(fa), 6)
                    if ratio_pour_n <= 0.0:
                        continue
                    sign = -1.0 if (getattr(fa, "type_facture", "Normal") or "").lower().startswith("avoir") else 1.0
                    mt_ht = round(sign * abs(float(fa.total_ht or 0.0)) * ratio_pour_n, 3)
                    d_str = fa.date_facture.strftime("%Y-%m-%d") if getattr(fa, "date_facture", None) else f"{self.annee}-12-31"
                    mois_next = decls_next_map.get(fa.declaration_id, 0)
                    fourn = (fa.fournisseur or "Fournisseur").strip()
                    lib = f"{fourn} (Reprise N+1 : {mois_next:02d}/{self.annee + 1})" if mois_next else fourn
                    fg_factures.append((d_str, lib, fa.facture_numero or "—", mt_ht))

            t_exp = t_fin = t_prod = t_nd = 0.0
            flux_lbl = {
                "CHARGE_EXPLOITATION": "📉 Exploitation",
                "CHARGE_FINANCIERE":   "🏦 Financière",
                "PRODUIT":             "📈 Produit",
                "PRODUIT_FINANCIER":   "💹 Produit fin.",
            }
            for c in rows:
                r = self._table.rowCount()
                self._table.insertRow(r)
                self._row_ids[r] = c.id
                mt = float(c.montant or 0.0)
                vals = [
                    c.date_operation or "",
                    flux_lbl.get(c.type_flux or "", c.type_flux or ""),
                    c.categorie or "",
                    c.libelle or "",
                    c.reference or "—",
                    f"{mt:,.3f}",
                    "⚠️ Non déd." if c.non_deductible_fiscal else "✅ Déd.",
                ]
                for col, v in enumerate(vals):
                    it = QTableWidgetItem(v)
                    if col == 5:
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    elif col in (0, 6):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self._table.setItem(r, col, it)
                if c.type_flux == "CHARGE_FINANCIERE":
                    t_fin += mt
                elif c.type_flux == "PRODUIT":
                    t_prod += mt
                else:
                    t_exp += mt
                if c.non_deductible_fiscal and c.type_flux != "PRODUIT":
                    t_nd += mt

            # Ajouter les factures d'achat "Frais généraux" (lecture seule ici, gérées dans Achats)
            for d_str, lib, ref, mt_ht in fg_factures:
                r = self._table.rowCount()
                self._table.insertRow(r)
                # self._row_ids[r] non renseigné -> identifié comme facture d'achat auto
                vals = [
                    d_str,
                    "🧾 Facture Achat",
                    "61/62 — Frais généraux (Facture TVA)",
                    lib,
                    ref,
                    f"{mt_ht:,.3f}",
                    "✅ Déd.",
                ]
                for col, v in enumerate(vals):
                    it = QTableWidgetItem(v)
                    if col == 5:
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    elif col in (0, 6):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self._table.setItem(r, col, it)
                t_exp += mt_ht

            total_lignes = len(rows) + len(fg_factures)
            self._lbl_tot.setText(
                f"Écritures : {total_lignes} (dont {len(fg_factures)} fact. achats)  |  "
                f"Exploitation : {t_exp:,.3f} D  |  Financières : {t_fin:,.3f} D  |  "
                f"Produits : {t_prod:,.3f} D  |  Réintégrations (Non déd.) : {t_nd:,.3f} D"
            )
        finally:
            session.close()

    def _add_charge(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        if self.societe_id is None:
            return
        dlg = _ChargeEditDialog(self, self.annee)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_data:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import ChargeDiverse
            session.add(ChargeDiverse(societe_id=self.societe_id, **dlg.result_data))
            session.commit()
            self._load_data()
            if self.on_changed:
                self.on_changed()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _edit_charge(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        r = self._table.currentRow()
        if r < 0:
            return
        cid = self._row_ids.get(r)
        if not cid:
            styled_info(
                self, "Facture d'achat",
                "Cette ligne provient automatiquement d'une Facture d'Achat (Frais généraux).\n"
                "Modifiez-la directement depuis l'onglet Achats de la déclaration concernée."
            )
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import ChargeDiverse
            c = session.get(ChargeDiverse, cid)
            if not c:
                return
            dlg = _ChargeEditDialog(self, self.annee, charge=c)
            if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_data:
                return
            for k, v in dlg.result_data.items():
                setattr(c, k, v)
            session.commit()
            self._load_data()
            if self.on_changed:
                self.on_changed()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _del_charge(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        r = self._table.currentRow()
        if r < 0:
            return
        cid = self._row_ids.get(r)
        if not cid:
            styled_info(
                self, "Facture d'achat",
                "Cette ligne provient automatiquement d'une Facture d'Achat (Frais généraux).\n"
                "Supprimez-la depuis l'onglet Achats de la déclaration concernée."
            )
            return
        if not styled_question(self, "Confirmation", "Supprimer cette écriture ?"):
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import ChargeDiverse
            c = session.get(ChargeDiverse, cid)
            if c:
                session.delete(c)
                session.commit()
            self._load_data()
            if self.on_changed:
                self.on_changed()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _export_excel(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter Frais Généraux",
            f"Frais_Generaux_{self._soc_nom.replace(' ', '_')}_{self.annee}.xlsx",
            "Excel (*.xlsx)"
        )
        if not path:
            return
        try:
            import openpyxl
            wb = openpyxl.Workbook()
            ws = wb.active
            if ws is None:
                return
            ws.title = f"Frais_{self.annee}"
            ws.append(self.COLS)
            for r in range(self._table.rowCount()):
                ws.append([
                    it.text() if (it := self._table.item(r, c)) is not None else ""
                    for c in range(len(self.COLS))
                ])
            wb.save(path)
            styled_info(self, "Export réussi", f"Frais généraux exportés :\n{path}")
        except Exception as e:
            styled_critical(self, "Erreur Export", str(e))
