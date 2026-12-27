# -*- coding: utf-8 -*-
# tabs_qt/tfp_foprolos_tab_qt.py
"""Onglet TFP / FOPROLOS — PySide6"""

from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning, styled_info
import sys, os, logging
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from contextlib import contextmanager
from typing import Optional, Callable

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QTabWidget,
    QGroupBox, QLabel, QFrame, QPushButton, QDoubleSpinBox,
    QCheckBox, QSpinBox, QComboBox
)
from PySide6.QtCore import Qt, Signal, Slot
from compat_bridge import require_write
from theme_qt import COLORS

logger = logging.getLogger(__name__)

from constants import TFP_SECTEURS, detect_tfp_regime


class TFPFoprolosTabQt(QWidget):
    data_changed = Signal()

    def __init__(self, db_manager, current_declaration_callback: Callable,
                 refresh_callback: Callable, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.get_current_declaration = current_declaration_callback
        self.refresh_callback = refresh_callback
        self._annuel_tfp_total = 0.0
        self._annuel_avance_autres_mois = 0.0
        self._build_ui()

    def refresh_theme(self) -> None:
        from theme_qt import COLORS
        if hasattr(self, "_avance_box"):
            self._avance_box.setStyleSheet(
                f"QGroupBox {{ font-weight: bold; border: 1px solid {COLORS['success']}; "
                f"border-radius: 6px; margin-top: 10px; background-color: {COLORS['success_light']}; "
                f"color: {COLORS['text_primary']}; }}"
                f"QGroupBox::title {{ subcontrol-origin: margin; left: 10px; "
                f"padding: 0 5px; color: {COLORS['success']}; }}"
            )

    def _open_paie(self):
        """Ouvre le module de saisie de la paie et recharge TFP/FOPROLOS après synchro."""
        decl = self.get_current_declaration() if callable(self.get_current_declaration) else None
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        try:
            from paie_dialog_qt import PaieDialogQt
            def _after_sync():
                if hasattr(self, "load_data"):
                    self.load_data()
                if callable(self.refresh_callback):
                    self.refresh_callback()
                self.data_changed.emit()
            dlg = PaieDialogQt(self, self.db_manager, declaration_id=decl.id, on_synced=_after_sync)
            dlg.exec()
        except Exception as e:
            logger.error(f"_open_paie: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(16, 12, 16, 12)
        vl.setSpacing(16)

        tabs = QTabWidget()
        tabs.addTab(self._build_tfp_tab(),      "📊 TFP")
        tabs.addTab(self._build_foprolos_tab(), "🏠 FOPROLOS")
        vl.addWidget(tabs)

        bar = QHBoxLayout()
        btn_save = self._btn("💾 Sauvegarder", "success", self._save_all)
        btn_save.setFixedWidth(160)
        bar.addWidget(btn_save)
        btn_paie = self._btn("💼 Saisie Paie (Sync RS / TFP / FOPROLOS)", "primary", self._open_paie)
        bar.addWidget(btn_paie)
        bar.addStretch()
        vl.addLayout(bar)
        vl.addStretch()

    def _build_tfp_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)
        vl.setSpacing(12)

        info = QLabel(
            "ℹ️ TFP : 2% (services), 1% (industrie), 1,6% (agriculture).\n"
            "Avance formation : jusqu'à 60% de la TFP annuelle si ≥ 1 000 D."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color:#0d6efd; font-style:italic;")
        vl.addWidget(info)

        form_box = QGroupBox("Paramètres TFP")
        gl = QGridLayout(form_box)
        gl.setSpacing(12)
        row = 0

        self._tfp_exonere = QCheckBox("Société exonérée de TFP")
        self._tfp_exonere.toggled.connect(self._on_tfp_exonere_toggled)
        gl.addWidget(self._tfp_exonere, row, 0, 1, 2); row += 1

        gl.addWidget(QLabel("Base (masse salariale D) :"), row, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tfp_base_spin = self._spin()
        self._tfp_base_spin.valueChanged.connect(self._recalc_tfp)
        self._tfp_base_spin.valueChanged.connect(self._sync_base_to_foprolos)
        gl.addWidget(self._tfp_base_spin, row, 1); row += 1

        gl.addWidget(QLabel("Secteur d'activité :"), row, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tfp_secteur_combo = QComboBox()
        for label, _taux, _exo in TFP_SECTEURS:
            self._tfp_secteur_combo.addItem(label, (_taux, _exo))
        self._tfp_secteur_combo.currentIndexChanged.connect(self._on_sector_changed)
        self._tfp_secteur_combo.setMinimumWidth(260)
        gl.addWidget(self._tfp_secteur_combo, row, 1); row += 1

        self._tfp_regime_info_lbl = QLabel("")
        self._tfp_regime_info_lbl.setStyleSheet("color:#0d6efd; font-size:9pt; font-style:italic;")
        gl.addWidget(self._tfp_regime_info_lbl, row, 0, 1, 2); row += 1

        gl.addWidget(QLabel("Taux TFP :"), row, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tfp_taux_lbl = QLabel("2.00 %")
        self._tfp_taux_lbl.setFrameShape(QFrame.Shape.StyledPanel)
        self._tfp_taux_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._tfp_taux_lbl.setMinimumWidth(100)
        self._tfp_taux_lbl.setStyleSheet("font-weight:bold; color:#0d6efd;")
        gl.addWidget(self._tfp_taux_lbl, row, 1); row += 1

        gl.addWidget(QLabel("Nombre de bénéficiaires :"), row, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tfp_nb_ben = QSpinBox()
        self._tfp_nb_ben.setMinimum(0); self._tfp_nb_ben.setMaximum(99999)
        self._tfp_nb_ben.setFixedWidth(100)
        gl.addWidget(self._tfp_nb_ben, row, 1)

        vl.addWidget(form_box)

        # Avance sur TFP
        avance_box = QGroupBox("📚 Avance sur TFP — Crédit Formation")
        self._avance_box = avance_box
        self.refresh_theme()
        al = QGridLayout(avance_box)
        al.setSpacing(10)

        al.addWidget(QLabel("Avance formation (D) :"), 0, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tfp_avance_spin = self._spin()
        self._tfp_avance_spin.valueChanged.connect(self._recalc_tfp)
        self._tfp_avance_spin.setFixedWidth(160)
        al.addWidget(self._tfp_avance_spin, 0, 1)

        al.addWidget(QLabel("TFP annuelle cumulée :"), 1, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tfp_annuel_lbl = QLabel("0.000 D")
        self._tfp_annuel_lbl.setFrameShape(QFrame.Shape.StyledPanel)
        self._tfp_annuel_lbl.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._tfp_annuel_lbl.setMinimumWidth(140)
        self._tfp_annuel_lbl.setStyleSheet("color:#6c757d; font-weight:bold;")
        al.addWidget(self._tfp_annuel_lbl, 1, 1)

        al.addWidget(QLabel("Disponible ce mois :"), 2, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tfp_max_avance_lbl = QLabel("0.000 D")
        self._tfp_max_avance_lbl.setFrameShape(QFrame.Shape.StyledPanel)
        self._tfp_max_avance_lbl.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._tfp_max_avance_lbl.setMinimumWidth(140)
        self._tfp_max_avance_lbl.setStyleSheet("color:#198754; font-weight:bold;")
        al.addWidget(self._tfp_max_avance_lbl, 2, 1)

        vl.addWidget(avance_box)

        # Résultat
        res_box = QGroupBox("Résultat TFP")
        rl = QGridLayout(res_box)
        rl.setSpacing(10)

        rl.addWidget(QLabel("Taxe due :"), 0, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tfp_due_lbl = self._result_lbl()
        rl.addWidget(self._tfp_due_lbl, 0, 1)

        rl.addWidget(QLabel("Avance formation :"), 1, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tfp_avance_lbl = QLabel("0.000 D")
        self._tfp_avance_lbl.setFrameShape(QFrame.Shape.StyledPanel)
        self._tfp_avance_lbl.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._tfp_avance_lbl.setMinimumWidth(160)
        self._tfp_avance_lbl.setStyleSheet("color:#198754; font-weight:bold;")
        rl.addWidget(self._tfp_avance_lbl, 1, 1)

        rl.addWidget(QLabel("TFP À PAYER :"), 2, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tfp_a_payer_lbl = QLabel("0.000 D")
        self._tfp_a_payer_lbl.setStyleSheet(
            "color:#dc3545; font-weight:bold; font-size:14pt;")
        self._tfp_a_payer_lbl.setFrameShape(QFrame.Shape.StyledPanel)
        self._tfp_a_payer_lbl.setMinimumWidth(160)
        rl.addWidget(self._tfp_a_payer_lbl, 2, 1)

        vl.addWidget(res_box)
        vl.addStretch()
        return w

    def _build_foprolos_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)
        vl.setSpacing(12)

        info = QLabel("ℹ️ FOPROLOS : 1% de la masse salariale brute.")
        info.setStyleSheet("color:#0d6efd; font-style:italic;")
        vl.addWidget(info)

        form_box = QGroupBox("Paramètres FOPROLOS")
        gl = QGridLayout(form_box)
        gl.setSpacing(12)
        row = 0

        gl.addWidget(QLabel("Base contribution (masse salariale D) :"), row, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._fopro_base_spin = self._spin()
        self._fopro_base_spin.valueChanged.connect(self._recalc_foprolos)
        self._fopro_base_spin.valueChanged.connect(self._sync_base_to_tfp)
        gl.addWidget(self._fopro_base_spin, row, 1); row += 1

        gl.addWidget(QLabel("Taux FOPROLOS :"), row, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._fopro_taux_spin = self._spin(max_val=1.0, dec=4)
        self._fopro_taux_spin.setValue(0.01)
        self._fopro_taux_spin.valueChanged.connect(self._recalc_foprolos)
        gl.addWidget(self._fopro_taux_spin, row, 1)
        vl.addWidget(form_box)

        res_box = QGroupBox("Résultat FOPROLOS")
        rl = QGridLayout(res_box)
        rl.setSpacing(10)

        rl.addWidget(QLabel("Contribution due :"), 0, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._fopro_due_lbl = self._result_lbl()
        rl.addWidget(self._fopro_due_lbl, 0, 1)

        rl.addWidget(QLabel("FOPROLOS À PAYER :"), 1, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._fopro_a_payer_lbl = QLabel("0.000 D")
        self._fopro_a_payer_lbl.setStyleSheet(
            "color:#dc3545; font-weight:bold; font-size:14pt;")
        self._fopro_a_payer_lbl.setFrameShape(QFrame.Shape.StyledPanel)
        self._fopro_a_payer_lbl.setMinimumWidth(160)
        rl.addWidget(self._fopro_a_payer_lbl, 1, 1)

        vl.addWidget(res_box)
        vl.addStretch()
        return w

    @staticmethod
    def _spin(max_val=999_999_999, dec=3) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setMinimum(0); s.setMaximum(max_val); s.setDecimals(dec)
        s.setValue(0.0); s.setMinimumWidth(160)
        return s

    @staticmethod
    def _result_lbl() -> QLabel:
        lbl = QLabel("0.000 D")
        lbl.setFrameShape(QFrame.Shape.StyledPanel)
        lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lbl.setMinimumWidth(160)
        return lbl

    @staticmethod
    def _btn(label, style, slot):
        colors = {"primary":("#0d6efd","#0b5ed7"), "success":("#198754","#157347"),
                  "danger": ("#dc3545","#b02a37")}
        bg, hv = colors.get(style, ("#6c757d","#5a6268"))
        b = QPushButton(label)
        b.setStyleSheet(f"QPushButton{{background:{bg};color:white;border-radius:4px;"
                        f"padding:5px 12px;}}QPushButton:hover{{background:{hv};}}")
        b.clicked.connect(slot)
        return b

    def _get_tfp_taux(self) -> float:
        data = self._tfp_secteur_combo.currentData()
        if isinstance(data, (tuple, list)):
            return float(data[0])
        return float(data or 0.02)

    @Slot()
    def _on_sector_changed(self):
        data = self._tfp_secteur_combo.currentData()
        if isinstance(data, (tuple, list)):
            taux, exo = data
            if exo and not self._tfp_exonere.isChecked():
                self._tfp_exonere.setChecked(True)
            elif not exo and self._tfp_exonere.isChecked():
                self._tfp_exonere.setChecked(False)
        taux = self._get_tfp_taux()
        if self._tfp_exonere.isChecked():
            self._tfp_taux_lbl.setText("0.00 % (Exonéré)")
        else:
            self._tfp_taux_lbl.setText(f"{taux * 100:.2f} %")
        self._recalc_tfp()

    @Slot()
    def _on_tfp_exonere_toggled(self, checked):
        self._tfp_base_spin.setEnabled(not checked)
        self._tfp_avance_spin.setEnabled(not checked)
        if checked:
            self._tfp_taux_lbl.setText("0.00 % (Exonéré)")
            self._tfp_due_lbl.setText("0.000 D")
            self._tfp_avance_lbl.setText("0.000 D")
            self._tfp_a_payer_lbl.setText("0.000 D")
            self._tfp_max_avance_lbl.setText("0.000 D")
            self._tfp_annuel_lbl.setText("0.000 D")
        else:
            taux = self._get_tfp_taux()
            self._tfp_taux_lbl.setText(f"{taux * 100:.2f} %")
            self._recalc_tfp()

    @Slot()
    def _recalc_tfp(self):
        if self._tfp_exonere.isChecked():
            return
        due = round(self._tfp_base_spin.value() * self._get_tfp_taux(), 3)
        tfp_annuelle = (
            self._annuel_tfp_total
            if getattr(self, "_tfp_has_n1_ref", False)
            else (self._annuel_tfp_total + due)
        )
        max_annuel = round(tfp_annuelle * 0.60, 3) if tfp_annuelle >= 1000 else 0
        disponible = round(max(max_annuel - self._annuel_avance_autres_mois, 0), 3)
        avance = min(self._tfp_avance_spin.value(), disponible, due)
        reste = round(max(due - avance, 0), 3)

        self._tfp_due_lbl.setText(f"{due:.3f} D")
        self._tfp_annuel_lbl.setText(f"{tfp_annuelle:.3f} D")
        self._tfp_max_avance_lbl.setText(f"{disponible:.3f} D")
        self._tfp_avance_lbl.setText(f"{avance:.3f} D")
        self._tfp_a_payer_lbl.setText(f"{reste:.3f} D")

    @Slot()
    def _recalc_foprolos(self):
        due = round(self._fopro_base_spin.value() * self._fopro_taux_spin.value(), 3)
        self._fopro_due_lbl.setText(f"{due:.3f} D")
        self._fopro_a_payer_lbl.setText(f"{due:.3f} D")

    @Slot()
    def _sync_base_to_foprolos(self):
        val = self._tfp_base_spin.value()
        if self._fopro_base_spin.value() != val:
            self._fopro_base_spin.blockSignals(True)
            self._fopro_base_spin.setValue(val)
            self._fopro_base_spin.blockSignals(False)
            self._recalc_foprolos()

    @Slot()
    def _sync_base_to_tfp(self):
        val = self._fopro_base_spin.value()
        if self._tfp_base_spin.value() != val:
            self._tfp_base_spin.blockSignals(True)
            self._tfp_base_spin.setValue(val)
            self._tfp_base_spin.blockSignals(False)
            self._recalc_tfp()

    def _compute_annual_tfp(self, session, decl):
        """TFP de référence (N-1 selon Décret 2009-292, ou fallback N si aucune déclaration N-1)
        et avance déjà consommée sur l'exercice N (autres mois actifs)."""
        from models import DeclarationMensuelle
        from sqlalchemy.orm import joinedload
        from utils_fiscal import active_declarations_for_year

        active_map_n = active_declarations_for_year(session, decl.societe_id, decl.annee)
        other_ids = [did for did, m in active_map_n.items() if did != decl.id and m != decl.mois]
        tfp_n_autres = 0.0
        avance_total = 0.0
        if other_ids:
            autres = (
                session.query(DeclarationMensuelle)
                .options(joinedload(DeclarationMensuelle.tfp))
                .filter(DeclarationMensuelle.id.in_(other_ids))
                .all()
            )
            tfp_n_autres = sum(d.tfp.taxe_due or 0 for d in autres if d.tfp)
            avance_total = sum(
                getattr(d.tfp, 'avance_formation', 0) or 0
                for d in autres if d.tfp
            )

        # Base légale d'avance TFP : TFP due au titre de l'année précédente N-1 (Décret n°2009-292)
        tfp_n1 = 0.0
        active_map_n1 = active_declarations_for_year(session, decl.societe_id, decl.annee - 1)
        if active_map_n1:
            decls_n1 = (
                session.query(DeclarationMensuelle)
                .options(joinedload(DeclarationMensuelle.tfp))
                .filter(DeclarationMensuelle.id.in_(list(active_map_n1.keys())))
                .all()
            )
            tfp_n1 = sum(d.tfp.taxe_due or 0 for d in decls_n1 if d.tfp)

        self._tfp_has_n1_ref = tfp_n1 > 0.0
        return (tfp_n1 if tfp_n1 > 0.0 else tfp_n_autres), avance_total

    def load_data(self, declaration=None):
        if declaration is None:
            declaration = self.get_current_declaration()
        if not declaration:
            return
        self._annuel_tfp_total = 0.0
        self._annuel_avance_autres_mois = 0.0
        try:
            from models import DeclarationMensuelle
            from sqlalchemy.orm import joinedload
            with self._db_session() as session:
                decl = (session.query(DeclarationMensuelle)
                        .options(joinedload(DeclarationMensuelle.tfp),
                                 joinedload(DeclarationMensuelle.foprolos),
                                 joinedload(DeclarationMensuelle.societe))
                        .filter_by(id=declaration.id).first())
                if decl:
                    t, a = self._compute_annual_tfp(session, decl)
                    self._annuel_tfp_total = t
                    self._annuel_avance_autres_mois = a
                    self._populate(decl)
        except Exception as e:
            logger.error(f"TFPFoprolosTabQt.load_data: {e}")

    def _populate(self, decl):
        tfp = decl.tfp
        soc = getattr(decl, 'societe', None)
        auto_taux, auto_exo, auto_secteur = detect_tfp_regime(soc)
        if hasattr(self, '_tfp_regime_info_lbl'):
            soc_nom = getattr(soc, 'raison_sociale', '') or ''
            self._tfp_regime_info_lbl.setText(
                f"🏢 Régime société détecté ({soc_nom}) : <b>{auto_secteur}</b>"
            )
        if tfp:
            is_exo = bool(getattr(tfp, 'societe_exoneree', False))
            taux_db = tfp.taux if tfp.taux is not None else auto_taux
            # Auto-alignement affichage uniquement (sans muter la base en lecture) si déclaration vierge
            if (tfp.base_imposition or 0) == 0 and (tfp.taxe_due or 0) == 0:
                is_exo = auto_exo
                taux_db = auto_taux
            self._tfp_exonere.blockSignals(True)
            self._tfp_exonere.setChecked(is_exo)
            self._tfp_exonere.blockSignals(False)
            self._tfp_base_spin.setEnabled(not is_exo)
            self._tfp_avance_spin.setEnabled(not is_exo)

            self._tfp_base_spin.blockSignals(True)
            self._tfp_base_spin.setValue(tfp.base_imposition or 0)
            self._tfp_base_spin.blockSignals(False)

            best_idx = 0
            for i, (label, t, exo) in enumerate(TFP_SECTEURS):
                if is_exo and exo:
                    best_idx = i
                    break
                elif not is_exo and not exo and abs(t - taux_db) < 0.0001:
                    best_idx = i
                    break

            self._tfp_secteur_combo.blockSignals(True)
            self._tfp_secteur_combo.setCurrentIndex(best_idx)
            self._tfp_secteur_combo.blockSignals(False)

            if is_exo:
                self._tfp_taux_lbl.setText("0.00 % (Exonéré)")
            else:
                self._tfp_taux_lbl.setText(f"{taux_db * 100:.2f} %")
            self._tfp_nb_ben.setValue(tfp.nombre_beneficiaires or 0)

            avance = getattr(tfp, 'avance_formation', 0) or 0
            self._tfp_avance_spin.blockSignals(True)
            self._tfp_avance_spin.setValue(avance)
            self._tfp_avance_spin.blockSignals(False)

            due = tfp.taxe_due or 0
            tfp_annuelle = self._annuel_tfp_total + due
            max_annuel = round(tfp_annuelle * 0.60, 3) if tfp_annuelle >= 1000 else 0
            disponible = round(max(max_annuel - self._annuel_avance_autres_mois, 0), 3)
            avance_eff = min(avance, disponible, due)
            reste = round(max(due - avance_eff, 0), 3)

            self._tfp_due_lbl.setText(f"{due:.3f} D")
            self._tfp_annuel_lbl.setText(f"{tfp_annuelle:.3f} D")
            self._tfp_max_avance_lbl.setText(f"{disponible:.3f} D")
            self._tfp_avance_lbl.setText(f"{avance_eff:.3f} D")
            self._tfp_a_payer_lbl.setText(f"{reste:.3f} D")
        else:
            best_idx = 0
            for i, (_lbl, t, exo) in enumerate(TFP_SECTEURS):
                if auto_exo and exo:
                    best_idx = i
                    break
                elif not auto_exo and not exo and abs(t - auto_taux) < 0.0001:
                    best_idx = i
                    break
            self._tfp_secteur_combo.blockSignals(True)
            self._tfp_secteur_combo.setCurrentIndex(best_idx)
            self._tfp_secteur_combo.blockSignals(False)
            self._tfp_exonere.blockSignals(True)
            self._tfp_exonere.setChecked(auto_exo)
            self._tfp_exonere.blockSignals(False)
            self._tfp_base_spin.setEnabled(not auto_exo)
            self._tfp_avance_spin.setEnabled(not auto_exo)
            self._tfp_base_spin.blockSignals(True)
            self._tfp_base_spin.setValue(0.0)
            self._tfp_base_spin.blockSignals(False)
            self._tfp_avance_spin.blockSignals(True)
            self._tfp_avance_spin.setValue(0.0)
            self._tfp_avance_spin.blockSignals(False)
            self._tfp_nb_ben.setValue(0)
            self._tfp_taux_lbl.setText("0.00 % (Exonéré)" if auto_exo else f"{auto_taux * 100:.2f} %")
            self._tfp_due_lbl.setText("0.000 D")
            self._tfp_annuel_lbl.setText(f"{self._annuel_tfp_total:.3f} D")
            self._tfp_max_avance_lbl.setText("0.000 D")
            self._tfp_avance_lbl.setText("0.000 D")
            self._tfp_a_payer_lbl.setText("0.000 D")

        fopro = decl.foprolos
        if fopro:
            self._fopro_base_spin.blockSignals(True)
            self._fopro_base_spin.setValue(fopro.base_contribution or 0)
            self._fopro_base_spin.blockSignals(False)
            self._fopro_taux_spin.blockSignals(True)
            self._fopro_taux_spin.setValue(fopro.taux or 0.01)
            self._fopro_taux_spin.blockSignals(False)
            due = fopro.contribution_due or 0
            self._fopro_due_lbl.setText(f"{due:.3f} D")
            self._fopro_a_payer_lbl.setText(f"{due:.3f} D")
        else:
            self._fopro_base_spin.blockSignals(True)
            self._fopro_base_spin.setValue(0.0)
            self._fopro_base_spin.blockSignals(False)
            self._fopro_taux_spin.blockSignals(True)
            self._fopro_taux_spin.setValue(0.01)
            self._fopro_taux_spin.blockSignals(False)
            self._fopro_due_lbl.setText("0.000 D")
            self._fopro_a_payer_lbl.setText("0.000 D")

    def save_data(self) -> bool:
        try:
            return self._perform_save()
        except Exception as e:
            logger.error(f"TFPFoprolosTabQt.save_data: {e}")
            return False

    @Slot()
    def _save_all(self):
        if not require_write(self):
            return
        if not self.get_current_declaration():
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        if self._perform_save():
            styled_info(self, "Succès", "TFP et FOPROLOS sauvegardés avec succès.")

    def _perform_save(self) -> bool:
        decl = self.get_current_declaration()
        if not decl:
            return False
        try:
            from models import TFP, FOPROLOS, DeclarationMensuelle, StatutDeclaration
            with self._db_session() as session:
                decl_obj = session.query(DeclarationMensuelle).filter_by(
                    id=decl.id).first()
                if not decl_obj:
                    return False
                if decl_obj.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
                    return False

                tfp = decl_obj.tfp
                if tfp is None:
                    tfp = TFP(declaration_id=decl.id)
                    session.add(tfp)
                    decl_obj.tfp = tfp
                exo = self._tfp_exonere.isChecked()
                tfp.societe_exoneree = exo
                tfp.base_imposition  = 0 if exo else self._tfp_base_spin.value()
                tfp.taux             = 0.0 if exo else self._get_tfp_taux()
                tfp.taxe_due         = 0 if exo else round(
                    tfp.base_imposition * tfp.taux, 3)

                tfp_autres, avance_autres = self._compute_annual_tfp(session, decl_obj)
                tfp_annuelle = tfp_autres if getattr(self, "_tfp_has_n1_ref", False) else (tfp_autres + tfp.taxe_due)
                max_annuel = round(tfp_annuelle * 0.60, 3) if tfp_annuelle >= 1000 else 0
                disponible = max(max_annuel - avance_autres, 0)
                avance_saisie = self._tfp_avance_spin.value() if not exo else 0
                tfp.avance_formation = round(min(avance_saisie, disponible, tfp.taxe_due), 3)
                tfp.reste_a_payer = round(max(tfp.taxe_due - tfp.avance_formation, 0), 3)
                tfp.nombre_beneficiaires = self._tfp_nb_ben.value()

                fopro = decl_obj.foprolos
                if fopro is None:
                    fopro = FOPROLOS(declaration_id=decl.id)
                    session.add(fopro)
                    decl_obj.foprolos = fopro
                fopro.base_contribution = self._fopro_base_spin.value()
                fopro.taux              = self._fopro_taux_spin.value()
                fopro.contribution_due  = round(
                    fopro.base_contribution * fopro.taux, 3)
                session.flush()
                decl_obj.calculate_total()

            self.refresh_callback()
            return True
        except Exception as e:
            logger.error(f"TFPFoprolosTabQt._perform_save: {e}")
            raise e

    @contextmanager
    def _db_session(self):
        session = self.db_manager.get_session()
        if not session:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
