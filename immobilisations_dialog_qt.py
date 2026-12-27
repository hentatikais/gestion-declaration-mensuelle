# -*- coding: utf-8 -*-
# immobilisations_dialog_qt.py
"""
Registre des Immobilisations & Tableau des Amortissements (Classe 2 / Compte 681) — Tunisie.
  - Calcul linéaire prorata temporis au jour exact
  - Détection amortissement non déductible (voitures de tourisme > 9 CV)
  - Import automatique depuis les factures d'achat (Immobilisations / Équipements)
  - Export Excel du tableau d'amortissement de l'exercice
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

# Catégories usuelles SCE Tunisie : (libellé, compte_sce, taux_linéaire_%)
IMMOB_CATEGORIES = [
    ("Matériel informatique",         "2282", 33.33),
    ("Logiciels & Licences",          "213",  33.33),
    ("Matériel de transport",         "224",  20.00),
    ("Matériel & outillage",          "223",  15.00),
    ("Mobilier & agencements",        "2281", 10.00),
    ("Constructions & Bâtiments",     "222",   5.00),
    ("Terrains (non amortissable)",   "221",   0.00),
    ("Autre immobilisation",          "228",  10.00),
]


def _parse_iso_date(s: Any) -> Optional[date]:
    if not s:
        return None
    if isinstance(s, datetime):
        return s.date()
    if isinstance(s, date):
        return s
    txt = str(s).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(txt, fmt).date()
        except ValueError:
            continue
    return None


def calculer_amortissement_exercice(immo: Any, annee: int) -> dict[str, float]:
    """Calcule l'amortissement linéaire prorata temporis (au jour près) pour l'exercice `annee`."""
    vo = max(0.0, float(getattr(immo, "valeur_origine", 0.0) or 0.0))
    taux = max(0.0, float(getattr(immo, "taux_amortissement", 0.0) or 0.0))
    d_acq = _parse_iso_date(getattr(immo, "date_acquisition", None))
    d_ces = _parse_iso_date(getattr(immo, "date_cession", None))
    non_ded = bool(getattr(immo, "est_voiture_sup_9cv", False))

    deb_ex = date(annee, 1, 1)
    fin_ex = date(annee, 12, 31)

    # Bien non encore acquis ou déjà cédé avant le début de l'exercice -> VNC nulle sur cet exercice
    if d_acq is not None and d_acq > fin_ex:
        return {
            "amort_anterieurs": 0.0,
            "dotation_exercice": 0.0,
            "amort_cumules": 0.0,
            "vnc_fin_exercice": 0.0,
            "dotation_non_deductible": 0.0,
        }
    if d_ces is not None and d_ces < deb_ex:
        return {
            "amort_anterieurs": 0.0,
            "dotation_exercice": 0.0,
            "amort_cumules": 0.0,
            "vnc_fin_exercice": 0.0,
            "dotation_non_deductible": 0.0,
        }

    if vo <= 0.0 or taux <= 0.0 or d_acq is None:
        return {
            "amort_anterieurs": 0.0,
            "dotation_exercice": 0.0,
            "amort_cumules": 0.0,
            "vnc_fin_exercice": round(vo, 3),
            "dotation_non_deductible": 0.0,
        }

    jours_an = (fin_ex - deb_ex).days + 1  # 365 ou 366

    annuite_pleine = vo * (taux / 100.0)

    # 1. Amortissements antérieurs (exercices < annee)
    amort_ant = 0.0
    if d_acq < deb_ex:
        fin_ant = min(d_ces, date(annee - 1, 12, 31)) if d_ces else date(annee - 1, 12, 31)
        if fin_ant >= d_acq:
            for y in range(d_acq.year, fin_ant.year + 1):
                y_deb = max(d_acq, date(y, 1, 1))
                y_fin = min(fin_ant, date(y, 12, 31))
                if y_fin >= y_deb:
                    j_y = (date(y, 12, 31) - date(y, 1, 1)).days + 1
                    amort_ant += annuite_pleine * (((y_fin - y_deb).days + 1) / j_y)
    amort_ant = min(vo, round(amort_ant, 3))

    # 2. Dotation de l'exercice `annee`
    dotation = 0.0
    if d_ces is None or d_ces >= deb_ex:
        ex_start = max(d_acq, deb_ex)
        ex_end = min(d_ces, fin_ex) if d_ces else fin_ex
        if ex_end >= ex_start:
            prorata = ((ex_end - ex_start).days + 1) / jours_an
            dot_brute = round(annuite_pleine * prorata, 3)
            reste = max(0.0, round(vo - amort_ant, 3))
            dotation = min(dot_brute, reste)

    cumul = min(vo, round(amort_ant + dotation, 3))
    vnc = max(0.0, round(vo - cumul, 3))
    return {
        "amort_anterieurs": amort_ant,
        "dotation_exercice": dotation,
        "amort_cumules": cumul,
        "vnc_fin_exercice": vnc,
        "dotation_non_deductible": dotation if non_ded else 0.0,
    }


def calculer_amortissements_mensuels(
    session,
    societe_id: int,
    annee: int,
    max_mois: int = 12,
) -> dict[int, float]:
    """Ventile les dotations aux amortissements (681) de l'exercice par mois (1..max_mois) au prorata des jours.

    Garantit que la somme des 12 mois est strictement égale à `dotation_exercice` (cohérence exacte
    avec l'État de Résultat annuel).
    """
    import calendar
    from models import Immobilisation

    by_month: dict[int, float] = {m: 0.0 for m in range(1, max_mois + 1)}
    immos = session.query(Immobilisation).filter_by(societe_id=societe_id, is_actif=True).all()
    if not immos:
        return by_month

    deb_ex = date(annee, 1, 1)
    fin_ex = date(annee, 12, 31)
    for im in immos:
        am = calculer_amortissement_exercice(im, annee)
        dot = round(float(am.get("dotation_exercice", 0.0) or 0.0), 3)
        if dot <= 0.0:
            continue
        d_acq = _parse_iso_date(getattr(im, "date_acquisition", None))
        d_ces = _parse_iso_date(getattr(im, "date_cession", None))
        if d_acq is None:
            continue
        ex_start = max(d_acq, deb_ex)
        ex_end = min(d_ces, fin_ex) if d_ces else fin_ex
        if ex_end < ex_start:
            continue

        active_days: list[tuple[int, int]] = []
        for m in range(1, 13):
            m_start = date(annee, m, 1)
            m_end = date(annee, m, calendar.monthrange(annee, m)[1])
            s_i = max(ex_start, m_start)
            e_i = min(ex_end, m_end)
            if e_i >= s_i:
                active_days.append((m, (e_i - s_i).days + 1))

        total_days = sum(d for _, d in active_days)
        if total_days <= 0:
            continue

        allocated = 0.0
        for idx, (m, j_m) in enumerate(active_days):
            if idx == len(active_days) - 1:
                part = round(dot - allocated, 3)
            else:
                part = round(dot * (j_m / total_days), 3)
                allocated = round(allocated + part, 3)
            if m <= max_mois:
                by_month[m] = round(by_month[m] + part, 3)

    return by_month


class _ImmobilisationEditDialog(QDialog):
    def __init__(self, parent, immo: Any = None):
        super().__init__(parent)
        self.immo = immo
        self.result_data: Optional[dict] = None
        self.setWindowTitle("🏗️ Fiche Immobilisation" + (" (Modifier)" if immo else " (Ajouter)"))
        self.setMinimumWidth(460)
        self._build_ui()
        if immo is not None:
            self._load()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        fl = QFormLayout()
        fl.setSpacing(8)

        self._ed_des = QLineEdit()
        self._ed_des.setPlaceholderText("Ex: PC Portable Dell, Camionnette Isuzu…")
        self._cb_cat = QComboBox()
        for lbl, cpt, taux in IMMOB_CATEGORIES:
            self._cb_cat.addItem(f"{lbl} ({taux:.2f}%)", userData=(lbl, cpt, taux))
        self._cb_cat.currentIndexChanged.connect(self._on_cat_changed)

        self._ed_cpt = QLineEdit("2282")
        self._ed_dt_acq = QLineEdit(date.today().strftime("%Y-%m-%d"))
        self._ed_dt_acq.setPlaceholderText("AAAA-MM-JJ")
        self._ed_dt_ces = QLineEdit()
        self._ed_dt_ces.setPlaceholderText("AAAA-MM-JJ (optionnel)")

        self._sp_vo = QDoubleSpinBox()
        self._sp_vo.setRange(0.0, 999_999_999.0); self._sp_vo.setDecimals(3); self._sp_vo.setSuffix(" D")
        self._sp_taux = QDoubleSpinBox()
        self._sp_taux.setRange(0.0, 100.0); self._sp_taux.setDecimals(2); self._sp_taux.setValue(33.33); self._sp_taux.setSuffix(" %")

        self._sp_px_ces = QDoubleSpinBox()
        self._sp_px_ces.setRange(0.0, 999_999_999.0)
        self._sp_px_ces.setDecimals(3)
        self._sp_px_ces.setSuffix(" D")
        self._sp_px_ces.setToolTip("Prix de cession HT (utilisé pour le calcul automatique des plus/moins-values)")

        self._chk_9cv = QCheckBox("Voiture de tourisme > 9 CV (amortissement non déductible fiscalement)")
        self._ed_notes = QLineEdit()

        fl.addRow("Désignation * :", self._ed_des)
        fl.addRow("Catégorie :", self._cb_cat)
        fl.addRow("Compte SCE :", self._ed_cpt)
        fl.addRow("Date d'acquisition * :", self._ed_dt_acq)
        fl.addRow("Date de cession :", self._ed_dt_ces)
        fl.addRow("Prix de cession HT :", self._sp_px_ces)
        fl.addRow("Valeur d'origine HT * :", self._sp_vo)
        fl.addRow("Taux amortissement annuel :", self._sp_taux)
        fl.addRow("", self._chk_9cv)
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
            _lbl, cpt, taux = data
            self._ed_cpt.setText(cpt)
            self._sp_taux.setValue(taux)

    def _load(self):
        im = self.immo
        if im is None:
            return
        self._ed_des.setText(im.designation or "")
        for i in range(self._cb_cat.count()):
            if self._cb_cat.itemData(i)[0] == (im.categorie or ""):
                self._cb_cat.blockSignals(True)
                self._cb_cat.setCurrentIndex(i)
                self._cb_cat.blockSignals(False)
                break
        self._ed_cpt.setText(im.compte_sce or "")
        self._ed_dt_acq.setText(im.date_acquisition or "")
        self._ed_dt_ces.setText(im.date_cession or "")
        self._sp_px_ces.setValue(float(getattr(im, "prix_cession", 0.0) or 0.0))
        self._sp_vo.setValue(float(im.valeur_origine or 0.0))
        self._sp_taux.setValue(float(im.taux_amortissement if im.taux_amortissement is not None else 15.0))
        self._chk_9cv.setChecked(bool(im.est_voiture_sup_9cv))
        self._ed_notes.setText(im.notes or "")

    def _accept(self):
        des = self._ed_des.text().strip()
        dt_acq = self._ed_dt_acq.text().strip()
        if not des or _parse_iso_date(dt_acq) is None:
            styled_warning(self, "Attention", "Désignation et date d'acquisition valide (AAAA-MM-JJ) obligatoires.")
            return
        cat_data = self._cb_cat.currentData()
        self.result_data = {
            "designation": des,
            "categorie": cat_data[0] if cat_data else "Autre immobilisation",
            "compte_sce": self._ed_cpt.text().strip() or "228",
            "date_acquisition": _parse_iso_date(dt_acq).strftime("%Y-%m-%d"),  # type: ignore[union-attr]
            "date_cession": (_parse_iso_date(self._ed_dt_ces.text().strip()).strftime("%Y-%m-%d")  # type: ignore[union-attr]
                             if _parse_iso_date(self._ed_dt_ces.text().strip()) else None),
            "prix_cession": self._sp_px_ces.value(),
            "valeur_origine": self._sp_vo.value(),
            "taux_amortissement": self._sp_taux.value(),
            "est_voiture_sup_9cv": self._chk_9cv.isChecked(),
            "notes": self._ed_notes.text().strip() or None,
        }
        self.accept()


class ImmobilisationsDialogQt(QDialog):
    """Tableau des Immobilisations & Amortissements de l'exercice."""

    COLS = [
        "Désignation", "Compte", "Date acq.", "Valeur origine",
        "Taux %", "Amort. antér.", "Dotation ex.", "Cumul amort.", "VNC fin ex.", "Fiscal"
    ]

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

        self.setWindowTitle("🏗️ Immobilisations & Tableau des Amortissements (Classe 2 / 681)")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setMinimumSize(960, 580)
        self.resize(1060, 640)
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
        top.addWidget(QLabel("Exercice d'amortissement :"))
        self._spin_annee = QSpinBox()
        self._spin_annee.setRange(2000, 2100)
        self._spin_annee.setValue(self.annee)
        self._spin_annee.setFixedWidth(80)
        self._spin_annee.valueChanged.connect(self._load_data)
        top.addWidget(self._spin_annee)
        vl.addLayout(top)

        bar = QHBoxLayout()
        b_add = QPushButton("➕ Ajouter immobilisation")
        b_add.setStyleSheet(_btn_style(COLORS.get("success", "#10B981"), "#FFFFFF"))
        b_add.clicked.connect(self._add_immo)
        b_ed = QPushButton("✏️ Modifier")
        b_ed.setStyleSheet(_btn_style(COLORS.get("primary", "#2563EB"), "#FFFFFF"))
        b_ed.clicked.connect(self._edit_immo)
        b_del = QPushButton("🗑️ Supprimer")
        b_del.setStyleSheet(_btn_style("#DC2626", "#FFFFFF"))
        b_del.clicked.connect(self._del_immo)
        b_imp = QPushButton("📥 Importer depuis factures d'achat (Immo/Équip.)")
        b_imp.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        b_imp.clicked.connect(self._import_from_factures)
        for b in (b_add, b_ed, b_del, b_imp):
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
        self._table.doubleClicked.connect(self._edit_immo)
        apply_table_theme(self._table)
        h = self._table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i in range(1, len(self.COLS)):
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
            from models import Societe, Immobilisation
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

            immos = session.query(Immobilisation).filter_by(
                societe_id=self.societe_id, is_actif=True
            ).order_by(Immobilisation.date_acquisition).all()

            t_vo = t_ant = t_dot = t_cum = t_vnc = t_nd = 0.0
            d_deb_ex = date(self.annee, 1, 1)
            d_fin_ex = date(self.annee, 12, 31)
            for im in immos:
                am = calculer_amortissement_exercice(im, self.annee)
                d_acq = _parse_iso_date(getattr(im, "date_acquisition", None))
                d_cess = _parse_iso_date(getattr(im, "date_cession", None))
                hors_ex = (
                    (d_acq is not None and d_acq > d_fin_ex)
                    or (d_cess is not None and d_cess < d_deb_ex)
                )
                cede_en_ex = d_cess is not None and d_deb_ex <= d_cess <= d_fin_ex
                vnc_cloture = 0.0 if (hors_ex or cede_en_ex) else am["vnc_fin_exercice"]
                r = self._table.rowCount()
                self._table.insertRow(r)
                self._row_ids[r] = im.id
                vals = [
                    im.designation or "",
                    im.compte_sce or "",
                    im.date_acquisition or "",
                    f"{im.valeur_origine or 0:,.3f}",
                    f"{im.taux_amortissement or 0:.2f}%",
                    f"{am['amort_anterieurs']:,.3f}",
                    f"{am['dotation_exercice']:,.3f}",
                    f"{am['amort_cumules']:,.3f}",
                    f"{vnc_cloture:,.3f}",
                    "⚠️ >9CV ND" if im.est_voiture_sup_9cv else "✅ Déd.",
                ]
                for c, v in enumerate(vals):
                    it = QTableWidgetItem(v)
                    if c in (3, 4, 5, 6, 7, 8):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    elif c in (1, 2, 9):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self._table.setItem(r, c, it)
                if not hors_ex:
                    t_vo += float(im.valeur_origine or 0.0)
                t_ant += am["amort_anterieurs"]
                t_dot += am["dotation_exercice"]
                t_cum += am["amort_cumules"]
                t_vnc += vnc_cloture
                t_nd += am["dotation_non_deductible"]

            self._lbl_tot.setText(
                f"Biens : {len(immos)}  |  Valeur Origine : {t_vo:,.3f} D  |  "
                f"Dotation {self.annee} (681) : {t_dot:,.3f} D  |  "
                f"Non déd. (>9CV) : {t_nd:,.3f} D  |  VNC : {t_vnc:,.3f} D"
            )
        finally:
            session.close()

    def _add_immo(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        if self.societe_id is None:
            return
        dlg = _ImmobilisationEditDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_data:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import Immobilisation
            session.add(Immobilisation(societe_id=self.societe_id, **dlg.result_data))
            session.commit()
            self._load_data()
            if self.on_changed:
                self.on_changed()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _edit_immo(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        r = self._table.currentRow()
        iid = self._row_ids.get(r)
        if not iid:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import Immobilisation
            im = session.get(Immobilisation, iid)
            if not im:
                return
            dlg = _ImmobilisationEditDialog(self, immo=im)
            if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_data:
                return
            for k, v in dlg.result_data.items():
                setattr(im, k, v)
            session.commit()
            self._load_data()
            if self.on_changed:
                self.on_changed()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _del_immo(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        r = self._table.currentRow()
        iid = self._row_ids.get(r)
        if not iid:
            return
        if not styled_question(self, "Confirmation", "Supprimer cette immobilisation ?"):
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import Immobilisation
            im = session.get(Immobilisation, iid)
            if im:
                session.delete(im)
                session.commit()
            self._load_data()
            if self.on_changed:
                self.on_changed()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _import_from_factures(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        if self.societe_id is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DeclarationMensuelle, FactureAchat, Immobilisation
            from utils_fiscal import active_declarations_for_year
            existing_fids = {
                r[0] for r in session.query(Immobilisation.facture_achat_id).filter_by(
                    societe_id=self.societe_id
                ).all() if r[0] is not None
            }
            annees_soc = [
                int(r[0]) for r in session.query(DeclarationMensuelle.annee).filter_by(
                    societe_id=self.societe_id
                ).distinct().all() if r[0] is not None
            ]
            active_decl_ids: set[int] = set()
            for an_i in annees_soc:
                active_decl_ids.update(active_declarations_for_year(session, self.societe_id, an_i).keys())
            q_fas = session.query(FactureAchat).filter_by(societe_id=self.societe_id)
            if active_decl_ids:
                q_fas = q_fas.filter(FactureAchat.declaration_id.in_(list(active_decl_ids)))
            fas = q_fas.all()
            added = 0
            for fa in fas:
                if (getattr(fa, "type_facture", "Normal") or "").strip().lower().startswith("avoir"):
                    continue
                ta = (getattr(fa, "type_achat", "") or "").lower()
                if not (("immob" in ta) or ("equip" in ta) or ("équip" in ta)):
                    continue
                if fa.id in existing_fids or float(fa.total_ht or 0.0) <= 0:
                    continue
                # NCT 05 : la TVA non déductible sur immobilisation s'intègre à sa valeur d'origine
                tva_nd_im = (
                    (float(fa.tva_19 or 0.0) if getattr(fa, "tva_19_non_ded", False) else 0.0)
                    + (float(fa.tva_13 or 0.0) if getattr(fa, "tva_13_non_ded", False) else 0.0)
                    + (float(fa.tva_7 or 0.0) if getattr(fa, "tva_7_non_ded", False) else 0.0)
                )
                dt = _parse_iso_date(str(fa.date_facture or "")) or date(self.annee, 1, 1)
                session.add(Immobilisation(
                    societe_id=self.societe_id,
                    facture_achat_id=fa.id,
                    designation=f"{fa.fournisseur or 'Équipement'} — Fact. {fa.facture_numero or fa.id}",
                    categorie="Matériel & outillage",
                    compte_sce="223",
                    date_acquisition=dt.strftime("%Y-%m-%d"),
                    valeur_origine=round(float(fa.total_ht or 0.0) + tva_nd_im, 3),
                    taux_amortissement=15.0,
                ))
                added += 1
            session.commit()
            self._load_data()
            if added and self.on_changed:
                self.on_changed()
            styled_info(self, "Import Immobilisations", f"{added} immobilisation(s) importée(s) depuis vos factures d'achat.")
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _export_excel(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter Tableau Amortissements",
            f"Amortissements_{self._soc_nom.replace(' ', '_')}_{self.annee}.xlsx",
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
            ws.title = f"Amort_{self.annee}"
            ws.append(self.COLS)
            for r in range(self._table.rowCount()):
                ws.append([
                    it.text() if (it := self._table.item(r, c)) is not None else ""
                    for c in range(len(self.COLS))
                ])
            wb.save(path)
            styled_info(self, "Export réussi", f"Tableau d'amortissements exporté :\n{path}")
        except Exception as e:
            styled_critical(self, "Erreur Export", str(e))
