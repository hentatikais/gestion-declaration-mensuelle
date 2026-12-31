# -*- coding: utf-8 -*-
# dialogs_qt/vente_facture_dialog_qt.py
"""
Dialog Facture de Vente — PySide6
Remplace dialogs/vente_facture_dialog.py (Tkinter)

Taux disponibles : 7%, 13%, 19%, 7.5%, 15%, 22.5%
Calculs auto : TVA, FODEC (1%), Timbre, Total HT/TTC
Ordre auto-incrémenté, lecture seule.
"""

from __future__ import annotations
from contextlib import contextmanager
import logging
from datetime import datetime
from typing import Optional, Callable, Any

from PySide6.QtWidgets import (
    QDialog,
    QWidget, QTabWidget, QVBoxLayout, QHBoxLayout,
    QFormLayout, QGridLayout, QGroupBox, QLabel, QLineEdit, QPushButton, QDoubleSpinBox, QDateEdit,
    QFrame, QComboBox, QCompleter, QMessageBox, QCheckBox
)
from PySide6.QtCore import Qt, Signal, Slot, QDate, QModelIndex, QSize
from PySide6.QtGui import QFont, QStandardItemModel, QStandardItem

from base_dialog_qt import BaseDialogQt
from theme_qt import apply_calendar_style, COLORS
logger = logging.getLogger(__name__)

# Taux TVA disponibles pour la vente
TVA_RATES = [
    ("7%",    "base_7",    "tva_7",    0.07),
    ("13%",   "base_13",   "tva_13",   0.13),
    ("19%",   "base_19",   "tva_19",   0.19),
    ("7.5%",  "base_7_5",  "tva_7_5",  0.075),
    ("15%",   "base_15",   "tva_15",   0.15),
    ("22.5%", "base_22_5", "tva_22_5", 0.225),
]

TYPE_FACTURE_CHOICES = [
    ("Normal", "Facture normale"),
    ("Avoir",  "Facture d'avoir (retour/annulation)"),
]

TYPE_VENTE_CHOICES = [
    ("normale",    "Vente normale (TVA collectée)"),
    ("export",     "Vente export (TVA calculée, non collectée)"),
    ("quai",       "Vente à quai (TVA calculée, non collectée)"),
    ("suspension", "Vente en suspension (TVA calculée, non collectée)"),
]



class VenteFactureDialogQt(BaseDialogQt):
    """
    Dialog de création / modification d'une facture de vente.
    """

    saved = Signal(dict)

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager,
        declaration_id: int,
        facture=None,
        callback_save: Optional[Callable] = None,
        factures_list: Optional[list] = None,
        current_index: int = 0,
    ):
        self.declaration_id   = declaration_id
        self.facture          = facture
        self._callback_save   = callback_save
        self._client_tiers    = None
        self._societe_id, self._type_activite = self._fetch_societe_info(db_manager, declaration_id)
        self._is_dirty        = False
        self._loading         = False

        # Navigation ◄/► entre factures
        self._factures_list = factures_list or []
        self._current_index = current_index

        title = "Facture de vente" + (" (Modification)" if facture else " (Nouvelle)")
        super().__init__(parent, db_manager, title, modal=True)

        self.setMinimumSize(700, 560)
        self.resize(780, 640)
        from theme_qt import clamp_dialog_to_screen
        clamp_dialog_to_screen(self)
        self._center_on_parent()

        if facture:
            self._load_facture()
        else:
            self._set_next_ordre()
        self._is_dirty = False

        # Raccourcis clavier (Ctrl+S, Alt+←/→) et focus initial
        from PySide6.QtGui import QKeySequence, QShortcut
        self._sc_save = QShortcut(QKeySequence("Ctrl+S"), self)
        self._sc_save.activated.connect(self._on_save)
        if hasattr(self, "_btn_prev") and hasattr(self, "_btn_next"):
            self._sc_prev = QShortcut(QKeySequence("Alt+Left"), self)
            self._sc_prev.activated.connect(lambda: self._btn_prev.isEnabled() and self._btn_prev.click())
            self._sc_next = QShortcut(QKeySequence("Alt+Right"), self)
            self._sc_next.activated.connect(lambda: self._btn_next.isEnabled() and self._btn_next.click())
        if hasattr(self, "_client_display"):
            self._client_display.setFocus()

    @contextmanager
    def _db_session(self):
        """Context manager DB : commit auto, rollback si exception."""
        session = self.db_manager.get_session()
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


    # ── Build UI ─────────────────────────────────────────────────────────────
    def build_ui(self):
        """Construit l'interface utilisateur du dialog."""
        self._tabs = QTabWidget()
        self._root_layout.addWidget(self._tabs, stretch=1)

        self._build_general_tab()
        self._build_taux_tab()

        # Bandeau de contrôles métier temps réel (non bloquant)
        from ui_components_qt import ControlBadgeBar
        self._control_bar = ControlBadgeBar(self)
        self._root_layout.addWidget(self._control_bar)
        self._client_display.textChanged.connect(lambda _t: self._update_control_badges())

        # Totaux
        totaux_box = QGroupBox("Totaux")
        tg = QGridLayout(totaux_box)
        tg.setSpacing(8)

        self._tot_ht_lbl    = self._result_lbl(big=True)
        self._tot_fodec_lbl = self._result_lbl()
        self._tot_timbre_lbl= self._result_lbl()
        self._tot_tva_lbl   = self._result_lbl(big=True)
        self._tot_ttc_lbl   = self._result_lbl(big=True, danger=False)
        self._tot_ttc_lbl.setStyleSheet(
            f"font-size: 13pt; font-weight: bold; color: {COLORS['primary']}; background: transparent;"
        )

        fields = [
            ("Total HT :", self._tot_ht_lbl, 0, 0),
            ("FODEC :",    self._tot_fodec_lbl, 0, 2),
            ("Timbre :",   self._tot_timbre_lbl, 0, 4),
            ("Total TVA :",self._tot_tva_lbl, 1, 0),
            ("Total TTC :",self._tot_ttc_lbl, 1, 2),
        ]
        for label, widget, row, col in fields:
            tg.addWidget(QLabel(label), row, col,
                         alignment=Qt.AlignmentFlag.AlignRight)
            tg.addWidget(widget, row, col + 1)

        self._root_layout.addWidget(totaux_box)

        # ── Bandeau résumé paiement (visible dès l'ouverture de la facture) ──
        from PySide6.QtWidgets import QPushButton as _QPB
        self._pay_info_frame = QFrame()
        self._pay_info_frame.setObjectName("payInfoFrame")
        pay_info_lay = QHBoxLayout(self._pay_info_frame)
        pay_info_lay.setContentsMargins(10, 6, 10, 6)
        pay_info_lay.setSpacing(8)
        self._lbl_pay_info = QLabel("⏳ Non réglée")
        self._lbl_pay_info.setWordWrap(True)
        pay_info_lay.addWidget(self._lbl_pay_info, stretch=1)
        btn_go_regl = _QPB("💳 Règlement")
        btn_go_regl.setFixedHeight(26)
        btn_go_regl.setStyleSheet(
            f"background:{COLORS.get('primary', '#2563EB')}; color:white; border:none; "
            "border-radius:4px; padding:2px 10px; font-weight:600;"
        )
        btn_go_regl.clicked.connect(lambda: self._tabs.setCurrentIndex(self._tabs.count() - 1))
        pay_info_lay.addWidget(btn_go_regl)
        self._root_layout.addWidget(self._pay_info_frame)

        for _sig in (
            self._chk_reglee.toggled,
            self._montant_paye_spin.valueChanged,
            self._mode_paiement_combo.currentTextChanged,
            self._ref_paiement_edit.textChanged,
            self._chk_has_paiement.toggled,
            self._date_paiement_edit.dateChanged,
            self._chk_has_echeance.toggled,
            self._date_echeance_edit.dateChanged,
        ):
            _sig.connect(lambda *_a: self._update_payment_info_bar())
        
        # ── Barre de navigation ◄ / ► (visible seulement en mode modification) ──
        if self._factures_list:
            from PySide6.QtWidgets import QPushButton
            nav_bar = QHBoxLayout()
            self._btn_prev = QPushButton("◄ Précédent")
            self._btn_prev.setMinimumWidth(110)
            self._btn_prev.setStyleSheet(
                "QPushButton { background:#6c757d; color:white; border-radius:4px; padding:5px 14px; }"
                "QPushButton:hover { background:#5a6268; }"
                "QPushButton:disabled { background:#ced4da; color:#6c757d; }")
            self._btn_prev.clicked.connect(lambda: self._navigate(-1))

            self._nav_lbl = QLabel()
            self._nav_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._nav_lbl.setStyleSheet(f"color:{COLORS['text_primary']}; font-weight:bold; min-width:90px;")

            self._btn_next = QPushButton("Suivant ►")
            self._btn_next.setMinimumWidth(110)
            self._btn_next.setStyleSheet(
                "QPushButton { background:#6c757d; color:white; border-radius:4px; padding:5px 14px; }"
                "QPushButton:hover { background:#5a6268; }"
                "QPushButton:disabled { background:#ced4da; color:#6c757d; }")
            self._btn_next.clicked.connect(lambda: self._navigate(+1))

            nav_bar.addWidget(self._btn_prev)
            nav_bar.addStretch()
            nav_bar.addWidget(self._nav_lbl)
            nav_bar.addStretch()
            nav_bar.addWidget(self._btn_next)

            nav_widget = QWidget()
            nav_widget.setLayout(nav_bar)
            self._root_layout.addWidget(nav_widget)
            self._update_nav_buttons()

        btn_label = "💾 Enregistrer" if self.facture else "➕ Créer"
        self._root_layout.addWidget(
            self.make_button_bar(btn_label, "Annuler",
                                 self._on_save, self.reject)
        )

        self._recalc()

    def _build_general_tab(self):
        w = QWidget()
        layout = QFormLayout(w)
        layout.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(10)

        # Ordre + Rattachement marge N-1 (total ou partiel en %) sur la même ligne
        ordre_row = QHBoxLayout()
        ordre_row.setContentsMargins(0, 0, 0, 0)
        ordre_row.setSpacing(12)

        self._ordre_lbl = QLabel("1")
        self._ordre_lbl.setFrameShape(QFrame.Shape.StyledPanel)
        self._ordre_lbl.setFixedWidth(60)
        ordre_row.addWidget(self._ordre_lbl)

        self._chk_n1 = QCheckBox("📅 Rattacher à la marge N-1")
        self._chk_n1.setToolTip(
            "Cochez si tout ou partie de cette facture concerne l'exercice précédent (N-1).\n"
            "Ajustez le pourcentage (100% = total, ou partiel ex. 40% N-1 / 60% N)."
        )
        self._chk_n1.setStyleSheet("color: #f59e0b; font-weight: 600;")
        self._chk_n1.stateChanged.connect(self._on_n1_changed)
        ordre_row.addWidget(self._chk_n1)

        self._spin_pct_n1 = QDoubleSpinBox()
        self._spin_pct_n1.setRange(1.0, 100.0)
        self._spin_pct_n1.setDecimals(1)
        self._spin_pct_n1.setSingleStep(5.0)
        self._spin_pct_n1.setSuffix(" %")
        self._spin_pct_n1.setValue(100.0)
        self._spin_pct_n1.setMinimumWidth(85)
        self._spin_pct_n1.setToolTip("Pourcentage du montant HT rattaché à l'exercice N-1 (100 % = intégralement N-1)")
        self._spin_pct_n1.setVisible(False)
        self._spin_pct_n1.valueChanged.connect(lambda _v: self._on_n1_changed(self._chk_n1.isChecked()))
        ordre_row.addWidget(self._spin_pct_n1)
        ordre_row.addStretch()
        layout.addRow("Ordre :", ordre_row)

        self._lbl_n1_warning = QLabel("")
        self._lbl_n1_warning.setWordWrap(True)
        self._lbl_n1_warning.setStyleSheet("color: #f59e0b; font-size: 8.5pt;")
        self._lbl_n1_warning.setVisible(False)
        layout.addRow("", self._lbl_n1_warning)

        # Client (champ pleine largeur + boutons sur ligne dédiée du QFormLayout)
        self._client_display = QLineEdit()
        self._client_display.setPlaceholderText("<Sélectionner ou saisir>")
        self._client_display.setMinimumWidth(260)
        layout.addRow("Client * :", self._client_display)

        cl = QHBoxLayout()
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(6)
        self._btn_choose_client = QPushButton("🔍 Rechercher")
        self._btn_choose_client.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS['primary']}; color: {COLORS['text_on_primary']}; padding: 5px 12px; border-radius: 4px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {COLORS['primary_dark']}; }}"
        )
        self._btn_choose_client.setToolTip("Rechercher dans les tiers")
        self._btn_choose_client.clicked.connect(self._choose_client)
        
        self._btn_edit_client = QPushButton("✏️ Fiche tiers")
        self._btn_edit_client.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS['warning']}; color: #ffffff; padding: 5px 12px; border-radius: 4px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {COLORS.get('warning_hover', COLORS['warning'])}; }}"
            f"QPushButton:disabled {{ background-color: {COLORS['border']}; color: {COLORS['text_hint']}; }}"
        )
        self._btn_edit_client.setToolTip("Modifier le client sélectionné")
        self._btn_edit_client.clicked.connect(self._edit_client)
        self._btn_edit_client.setEnabled(False)
        
        self._btn_new_client = QPushButton("➕ Créer")
        self._btn_new_client.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS['success']}; color: {COLORS['text_on_primary']}; padding: 5px 12px; border-radius: 4px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {COLORS.get('success_hover', COLORS['success'])}; }}"
        )
        self._btn_new_client.setToolTip("Créer un nouveau client")
        self._btn_new_client.clicked.connect(self._create_client)
        
        cl.addWidget(self._btn_choose_client)
        cl.addWidget(self._btn_edit_client)
        cl.addWidget(self._btn_new_client)
        cl.addStretch()
        layout.addRow("", cl)

        self._setup_client_completer()

        # N° Facture + Date sur la même ligne
        row_num_date = QHBoxLayout()
        row_num_date.setContentsMargins(0, 0, 0, 0)
        row_num_date.setSpacing(10)
        self._facture_no = QLineEdit()
        self._facture_no.setPlaceholderText("Ex : FAC-2024-001")
        self._facture_no.setFixedWidth(210)
        row_num_date.addWidget(self._facture_no)

        row_num_date.addWidget(QLabel("Date * :"))
        _DATE_SENTINEL = QDate(2000, 1, 1)
        self._date_edit = QDateEdit(QDate.currentDate())
        self._date_edit.setDisplayFormat("dd/MM/yyyy")
        self._date_edit.setCalendarPopup(True)
        self._date_edit.setMinimumDate(_DATE_SENTINEL)
        self._date_edit.setSpecialValueText("(date vide — obligatoire)")
        self._date_edit.setFixedWidth(145)
        apply_calendar_style(self._date_edit)
        row_num_date.addWidget(self._date_edit)
        row_num_date.addStretch()
        layout.addRow("N° Facture * :", row_num_date)

        # Type facture + Type de vente sur la même ligne
        row_types = QHBoxLayout()
        row_types.setContentsMargins(0, 0, 0, 0)
        row_types.setSpacing(10)
        self._type_facture_combo = QComboBox()
        self._type_facture_combo.wheelEvent = lambda e: e.ignore()
        for val, label in [("Normal","Facture normale"),("Avoir","Facture d'avoir")]:
            self._type_facture_combo.addItem(label, userData=val)
        row_types.addWidget(self._type_facture_combo)

        row_types.addWidget(QLabel("Type de vente :"))
        self._type_vente_combo = QComboBox()
        self._type_vente_combo.wheelEvent = lambda e: e.ignore()
        for val, label in TYPE_VENTE_CHOICES:
            self._type_vente_combo.addItem(label, userData=val)
        self._type_vente_combo.currentIndexChanged.connect(self._on_type_vente_changed)
        row_types.addWidget(self._type_vente_combo)
        row_types.addStretch()
        layout.addRow("Type facture :", row_types)

        # Base HT vente spéciale (export / quai / suspension)
        self._base_vente_sp_spin = self._make_spin()
        self._base_vente_sp_spin.setMinimumWidth(145)
        self._base_vente_sp_spin.valueChanged.connect(self._recalc)
        self._base_vente_sp_lbl = QLabel("Base HT spéciale (D) :")
        layout.addRow(self._base_vente_sp_lbl, self._base_vente_sp_spin)

        # TVA calculée vente spéciale (affichée, non collectée)
        self._tva_vente_sp_lbl_val = QLabel("0.000")
        self._tva_vente_sp_lbl_val.setStyleSheet("color: #e67e22; font-weight: bold;")
        self._tva_vente_sp_lbl_nm  = QLabel("TVA calculée (non collectée) :")
        layout.addRow(self._tva_vente_sp_lbl_nm, self._tva_vente_sp_lbl_val)

        self._on_type_vente_changed()  # Init visibilité

        # Timbre
        self._timbre_spin = self._make_spin()
        self._timbre_spin.setValue(1.0)
        self._timbre_spin.setMinimumWidth(145)
        self._timbre_spin.valueChanged.connect(self._recalc)
        layout.addRow("Timbre (D) :", self._timbre_spin)

        # Vente Exonéré / 0% HT + case à cocher Vente Export (TCL 0,1 % auto)
        row_exo = QHBoxLayout()
        row_exo.setSpacing(10)
        self._export_spin = self._make_spin()
        self._export_spin.setMinimumWidth(145)
        self._export_spin.valueChanged.connect(self._recalc)
        self._chk_vente_export = QCheckBox("🌍 Vente Export (0% HT · TCL 0,1%)")
        self._chk_vente_export.setToolTip(
            "Cocher pour qualifier cette vente 0% hors taxe en Vente Export :\n"
            "• Exonérée de TVA (0%) et de timbre fiscal (0.000 D)\n"
            "• Totalisée automatiquement dans le CA Export (TCL 0,1% — Art. 37 CFL)"
        )
        self._chk_vente_export.toggled.connect(self._on_vente_export_toggled)
        row_exo.addWidget(self._export_spin)
        row_exo.addWidget(self._chk_vente_export)
        row_exo.addStretch()
        layout.addRow("Vente 0% / Exonéré (D) :", row_exo)

        self._tabs.addTab(w, "Général")

    def _open_calc(self, spin):
        """Ouvre la calculatrice et injecte le résultat dans le QDoubleSpinBox `spin`."""
        try:
            from calculatrice_qt import CalculatriceDialog
            dlg = CalculatriceDialog(self, initial_value=spin.value())
            if dlg.exec() == QDialog.DialogCode.Accepted:
                spin.setValue(dlg.result_value)
        except Exception as e:
            logger.warning(f"Calculatrice: {e}")

    def _build_taux_tab(self):
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(16, 12, 16, 12)

        grid = QGridLayout()
        grid.setSpacing(10)

        for col, txt in enumerate(["Taux", "Base HT (D)", "TVA (D)"]):
            lbl = QLabel(txt)
            lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(lbl, 0, col)

        self._base_spins = {}
        self._tva_labels = {}

        for r, (rate_label, base_attr, tva_attr, rate) in enumerate(TVA_RATES, start=1):
            spin = self._make_spin()
            spin.valueChanged.connect(self._recalc)
            tva_lbl = self._result_lbl()

            self._base_spins[base_attr] = spin
            self._tva_labels[tva_attr]  = tva_lbl

            grid.addWidget(QLabel(rate_label), r, 0,
                           alignment=Qt.AlignmentFlag.AlignRight)
            grid.addWidget(spin, r, 1)
            grid.addWidget(tva_lbl, r, 2)

            from calculatrice_qt import get_calculator_icon
            btn_calc = QPushButton()
            btn_calc.setIcon(get_calculator_icon(20))
            btn_calc.setIconSize(QSize(18, 18))
            btn_calc.setFixedSize(28, 28)
            btn_calc.setToolTip("Ouvrir la calculatrice")
            btn_calc.setStyleSheet(
                f"QPushButton {{ border: 1px solid {COLORS['border']}; border-radius: 4px; "
                "background: transparent; padding: 2px; }"
                f"QPushButton:hover {{ background: {COLORS['hover_bg']}; border-color: {COLORS['primary']}; }}"
            )
            btn_calc.clicked.connect(lambda checked=False, s=spin: self._open_calc(s))
            grid.addWidget(btn_calc, r, 3)

        outer.addLayout(grid)
        outer.addStretch()
        self._tabs.addTab(w, "Taux TVA")

        # ── Onglet Règlement (Sprint 2 — #4) ──────────────────────────────
        regl_w = QWidget()
        regl_l = QFormLayout(regl_w)
        regl_l.setContentsMargins(16, 14, 16, 14)
        regl_l.setSpacing(10)

        self._chk_reglee = QCheckBox("Facture entièrement réglée (remplit le montant payé = Total TTC)")
        self._chk_reglee.toggled.connect(self._on_reglee_toggled)
        regl_l.addRow("Statut :", self._chk_reglee)

        self._montant_paye_spin = self._make_spin()
        regl_l.addRow("Montant payé (D) :", self._montant_paye_spin)

        self._mode_paiement_combo = QComboBox()
        self._mode_paiement_combo.wheelEvent = lambda e: e.ignore()
        self._mode_paiement_combo.addItem("— Non défini —", userData=None)
        for mp in ("Espèces", "Chèque", "Virement", "Traite", "Carte"):
            self._mode_paiement_combo.addItem(mp, userData=mp)
        self._mode_paiement_combo.setCurrentIndex(1)  # Espèces par défaut
        regl_l.addRow("Mode paiement :", self._mode_paiement_combo)

        self._ref_paiement_edit = QLineEdit()
        self._ref_paiement_edit.setPlaceholderText("Ex : CHQ-123456, VIR-2026-04...")
        self._ref_paiement_edit.setMaxLength(100)
        regl_l.addRow("Réf. / N° chèque ou virement :", self._ref_paiement_edit)

        ech_row = QHBoxLayout()
        self._chk_has_echeance = QCheckBox("Définir")
        self._date_echeance_edit = QDateEdit()
        self._date_echeance_edit.setCalendarPopup(True)
        self._date_echeance_edit.setDisplayFormat("dd/MM/yyyy")
        self._date_echeance_edit.setDate(QDate.currentDate())
        self._date_echeance_edit.setEnabled(False)
        apply_calendar_style(self._date_echeance_edit)
        self._chk_has_echeance.toggled.connect(self._date_echeance_edit.setEnabled)
        ech_row.addWidget(self._chk_has_echeance)
        ech_row.addWidget(self._date_echeance_edit)
        ech_row.addStretch()
        regl_l.addRow("Date échéance :", ech_row)

        pay_row = QHBoxLayout()
        self._chk_has_paiement = QCheckBox("Définir")
        self._date_paiement_edit = QDateEdit()
        self._date_paiement_edit.setCalendarPopup(True)
        self._date_paiement_edit.setDisplayFormat("dd/MM/yyyy")
        self._date_paiement_edit.setDate(QDate.currentDate())
        self._date_paiement_edit.setEnabled(False)
        apply_calendar_style(self._date_paiement_edit)
        self._chk_has_paiement.toggled.connect(self._date_paiement_edit.setEnabled)
        pay_row.addWidget(self._chk_has_paiement)
        pay_row.addWidget(self._date_paiement_edit)
        pay_row.addStretch()
        regl_l.addRow("Date paiement :", pay_row)

        from compat_bridge import QtSignalBridge
        from permissions_manager import can_write_feature
        self._can_edit_reglements = can_write_feature(QtSignalBridge.current_user, "reglements")
        if not self._can_edit_reglements:
            lbl_ro = QLabel("🔒 Droit « Règlements & Paiements » non accordé — consultation seule.")
            lbl_ro.setStyleSheet("color:#B45309; font-weight:600; background:#FFFBEB; padding:6px 10px; border-radius:4px;")
            regl_l.addRow(lbl_ro)
            for _rw in (
                self._chk_reglee, self._montant_paye_spin, self._mode_paiement_combo,
                self._ref_paiement_edit, self._chk_has_echeance, self._date_echeance_edit,
                self._chk_has_paiement, self._date_paiement_edit,
            ):
                _rw.setEnabled(False)

        from PySide6.QtWidgets import QPushButton as _QPB2
        self._btn_print_pay = _QPB2("🖨️ Imprimer Chèque…")
        self._btn_print_pay.setStyleSheet(
            f"QPushButton {{ background:{COLORS.get('primary', '#2563EB')}; color:white; border:none; "
            "border-radius:6px; padding:6px 14px; font-weight:600; } "
            "QPushButton:disabled { background:#CBD5E1; color:#64748B; }"
        )
        self._btn_print_pay.clicked.connect(self._open_print_payment)
        self._mode_paiement_combo.currentTextChanged.connect(lambda _t: self._update_print_payment_button())
        regl_l.addRow("Impression paiement :", self._btn_print_pay)
        self._update_print_payment_button()

        self._tabs.addTab(regl_w, "💳 Règlement")

    # ── Helpers ──────────────────────────────────────────────────────────────
    @staticmethod
    def _make_spin() -> QDoubleSpinBox:
        from ui_components_qt import MoneySpinBox
        s = MoneySpinBox(min_val=0.0, max_val=999_999_999.0, decimals=3)
        s.setValue(0.0)
        s.setMinimumWidth(140)
        return s

    @staticmethod
    def _result_lbl(big: bool = False, danger: bool = False) -> QLabel:
        lbl = QLabel("0.000 D")
        lbl.setFrameShape(QFrame.Shape.StyledPanel)
        lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lbl.setMinimumWidth(120)
        if big:
            lbl.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        if danger:
            lbl.setStyleSheet("color: #dc3545; font-weight: bold; font-size: 11pt;")
        return lbl

    def _on_reglee_toggled(self, checked: bool):
        """Pré-remplit le montant payé (= Total TTC) et la date de paiement quand on coche 'Facture réglée'."""
        if checked:
            try:
                ttc_val = float(self._tot_ttc_lbl.text().replace(" D", "").replace(" ", "").replace(",", "."))
            except ValueError:
                ttc_val = 0.0
            self._montant_paye_spin.setValue(ttc_val)
            if not self._chk_has_paiement.isChecked():
                self._chk_has_paiement.setChecked(True)
                self._date_paiement_edit.setDate(QDate.currentDate())
        else:
            self._montant_paye_spin.setValue(0.0)

    # ── Flag N-1 (total ou partiel en %) ─────────────────────────────────────
    def _update_n1_warning_text(self, ht_override: Optional[float] = None):
        """Met à jour le texte informatif de rattachement N-1 (total ou partiel en %)."""
        if not hasattr(self, '_lbl_n1_warning'):
            return
        is_n1 = self._chk_n1.isChecked()
        if not is_n1:
            self._lbl_n1_warning.setText("")
            self._lbl_n1_warning.setVisible(False)
            return
        pct = self._spin_pct_n1.value() if hasattr(self, '_spin_pct_n1') else 100.0
        if ht_override is not None:
            ht = ht_override
        else:
            ht = round(
                sum(sp.value() for sp in getattr(self, '_base_spins', {}).values())
                + self._export_spin.value(), 3
            )
        if pct >= 99.95:
            msg = "⚠ 100 % rattaché à la marge N-1 (exclu de la marge de l'exercice N)."
        else:
            part_n1 = round(ht * pct / 100.0, 3)
            part_n = round(ht - part_n1, 3)
            msg = (
                f"⚠ Affectation partielle : {pct:.1f} % → N-1 ({part_n1:,.3f} D HT) "
                f"| {100.0 - pct:.1f} % → N ({part_n:,.3f} D HT)"
            ).replace(",", " ")
        self._lbl_n1_warning.setText(msg)
        self._lbl_n1_warning.setVisible(True)

    def _on_n1_changed(self, state):
        """Affiche/masque le pourcentage d'affectation N-1 et l'avertissement."""
        is_n1 = bool(state)
        if hasattr(self, '_spin_pct_n1'):
            self._spin_pct_n1.setVisible(is_n1)
        self._update_n1_warning_text()

    # ── Visibilité vente spéciale & synchronisation case Vente Export ────────
    def _on_vente_export_toggled(self, checked: bool):
        """Synchronise la case 🌍 Vente Export (0% HT) avec Type de vente et Timbre (0.000 D)."""
        if hasattr(self, '_type_vente_combo'):
            self._type_vente_combo.blockSignals(True)
            try:
                target_tv = "export" if checked else "normale"
                if checked or self._type_vente_combo.currentData() == "export":
                    idx = self._type_vente_combo.findData(target_tv)
                    if idx >= 0:
                        self._type_vente_combo.setCurrentIndex(idx)
            finally:
                self._type_vente_combo.blockSignals(False)
        if hasattr(self, '_timbre_spin') and not getattr(self, '_loading_facture', False):
            if checked:
                # En Tunisie, les factures d'exportation sont exonérées de droit de timbre
                self._timbre_spin.setValue(0.0)
            elif self._timbre_spin.value() == 0.0:
                tf = self._type_facture_combo.currentData() if hasattr(self, '_type_facture_combo') else "Normal"
                if tf != "Avoir":
                    self._timbre_spin.setValue(1.0)
        self._on_type_vente_changed(from_chk=True)

    def _on_type_vente_changed(self, _idx=None, from_chk: bool = False):
        """Affiche/masque les champs base + TVA spéciale selon le type de vente."""
        tv = self._type_vente_combo.currentData()
        is_sp = tv != "normale"
        if not from_chk and hasattr(self, '_chk_vente_export'):
            self._chk_vente_export.blockSignals(True)
            self._chk_vente_export.setChecked(tv == "export")
            self._chk_vente_export.blockSignals(False)
            if tv == "export" and hasattr(self, '_timbre_spin') and not getattr(self, '_loading_facture', False):
                self._timbre_spin.setValue(0.0)
        if hasattr(self, '_base_vente_sp_lbl'):
            self._base_vente_sp_lbl.setVisible(is_sp)
            self._base_vente_sp_spin.setVisible(is_sp)
            self._tva_vente_sp_lbl_nm.setVisible(is_sp)
            self._tva_vente_sp_lbl_val.setVisible(is_sp)
        self._recalc()

    # ── Calcul ───────────────────────────────────────────────────────────────
    @Slot()
    def _recalc(self):
        """Recalcule les totaux en Decimal exact. Pour une société assujettie au FODEC (Industrie),
        Base TVA = Base HT + FODEC (1%), et TVA = Base TVA * Taux TVA.
        La TVA spéciale (export/quai/suspension) est calculée mais NON ajoutée au total TVA collectée."""
        if not hasattr(self, '_base_spins'):
            return  # UI pas encore complète (appel depuis _build_general_tab)
        from decimal import Decimal
        from ui_components_qt import format_tnd, to_decimal

        is_industrie = "industr" in getattr(self, '_type_activite', "").strip().lower()
        total_base = Decimal("0.000")
        total_tva  = Decimal("0.000")
        total_fodec = Decimal("0.000")

        for rate_label, base_attr, tva_attr, rate in TVA_RATES:
            b = to_decimal(self._base_spins[base_attr].value())
            fod_b = to_decimal(b * Decimal("0.01")) if is_industrie else Decimal("0.000")
            base_tva_b = to_decimal(b + fod_b)
            t = to_decimal(base_tva_b * Decimal(str(rate)))
            self._tva_labels[tva_attr].setText(format_tnd(t))
            if is_industrie and b > 0:
                self._tva_labels[tva_attr].setToolTip(
                    f"Base TVA = {format_tnd(base_tva_b)} (HT {format_tnd(b)} + FODEC {format_tnd(fod_b)})"
                )
            else:
                self._tva_labels[tva_attr].setToolTip("")
            total_base  += b
            total_tva   += t
            total_fodec += fod_b

        total_base = to_decimal(total_base)
        export_val = to_decimal(self._export_spin.value())
        fodec      = to_decimal(total_fodec) if is_industrie else Decimal("0.000")
        timbre     = to_decimal(self._timbre_spin.value())

        # TVA vente spéciale : calculée (taux 19% par défaut) mais NON collectée
        type_v = self._type_vente_combo.currentData() if hasattr(self, '_type_vente_combo') else "normale"
        base_sp = to_decimal(self._base_vente_sp_spin.value()) if type_v != "normale" else Decimal("0.000")
        total_ht = to_decimal(total_base + export_val + base_sp)
        tva_sp  = to_decimal(base_sp * Decimal("0.19"))  # Taux standard — ajustable
        if hasattr(self, '_tva_vente_sp_lbl_val') and type_v != "normale":
            self._tva_vente_sp_lbl_val.setText(format_tnd(tva_sp))

        # La TVA spéciale NE s'ajoute PAS à total_tva collectée
        total_ttc = to_decimal(total_ht + total_tva + fodec + timbre)

        self._tot_ht_lbl.setText(format_tnd(total_ht))
        self._tot_tva_lbl.setText(format_tnd(total_tva))
        self._tot_fodec_lbl.setText(format_tnd(fodec))
        self._tot_timbre_lbl.setText(format_tnd(timbre))
        self._tot_ttc_lbl.setText(format_tnd(total_ttc))
        if hasattr(self, '_chk_n1') and self._chk_n1.isChecked():
            self._update_n1_warning_text(float(total_ht))
        self._update_control_badges(float(total_ht), float(export_val), float(timbre))
        self._update_payment_info_bar(float(total_ttc))

    def _update_payment_info_bar(self, ttc_override: Optional[float] = None) -> None:
        """Met à jour le bandeau récapitulatif de paiement visible dès l'ouverture de la facture."""
        if not hasattr(self, "_lbl_pay_info"):
            return
        from ui_components_qt import format_tnd
        if ttc_override is not None:
            ttc = ttc_override
        else:
            try:
                ttc = float(self._tot_ttc_lbl.text().replace(" D", "").replace(" ", "").replace(",", "."))
            except ValueError:
                ttc = 0.0
        paye = self._montant_paye_spin.value() if hasattr(self, "_montant_paye_spin") else 0.0
        reste = max(0.0, round(ttc - paye, 3))
        reglee = (self._chk_reglee.isChecked() if hasattr(self, "_chk_reglee") else False) or (ttc > 0 and reste <= 0.001)

        if reglee:
            badge, bg, fg, bd = "✅ Réglée", "#ECFDF5", "#047857", "#6EE7B7"
        elif paye > 0.001:
            badge, bg, fg, bd = "🟡 Partielle", "#FFFBEB", "#B45309", "#FCD34D"
        else:
            badge, bg, fg, bd = "⏳ Non réglée", "#FEF2F2", "#B91C1C", "#FCA5A5"

        parts = [f"<b>{badge}</b>", f"Encaissé : <b>{format_tnd(paye)}</b>", f"Reste : <b>{format_tnd(reste)}</b>"]
        mode = self._mode_paiement_combo.currentText().strip() if hasattr(self, "_mode_paiement_combo") else ""
        if mode and (paye > 0 or reglee):
            parts.append(f"Mode : <b>{mode}</b>")
        ref = self._ref_paiement_edit.text().strip() if hasattr(self, "_ref_paiement_edit") else ""
        if ref:
            parts.append(f"Réf : <b>{ref}</b>")
        if hasattr(self, "_chk_has_paiement") and self._chk_has_paiement.isChecked():
            parts.append(f"Le : <b>{self._date_paiement_edit.date().toString('dd/MM/yyyy')}</b>")
        if hasattr(self, "_chk_has_echeance") and self._chk_has_echeance.isChecked():
            parts.append(f"Échéance : <b>{self._date_echeance_edit.date().toString('dd/MM/yyyy')}</b>")

        self._lbl_pay_info.setText("  ·  ".join(parts))
        self._pay_info_frame.setStyleSheet(
            f"QFrame#payInfoFrame {{ background:{bg}; border:1px solid {bd}; border-radius:6px; }}"
            f"QFrame#payInfoFrame QLabel {{ color:{fg}; background:transparent; font-size:9pt; }}"
        )

    def _update_control_badges(
        self,
        total_ht: Optional[float] = None,
        export_val: Optional[float] = None,
        timbre: Optional[float] = None,
    ) -> None:
        """Met à jour les alertes visuelles non bloquantes sur la facture de vente."""
        if not hasattr(self, "_control_bar"):
            return
        from ui_components_qt import has_corrupted_encoding

        badges: list[tuple[str, str, str]] = []
        cli_txt = self._client_display.text().strip() if hasattr(self, "_client_display") else ""
        if has_corrupted_encoding(cli_txt):
            badges.append((
                "warning",
                "⚠️ Encodage client (???)",
                "Le nom du client contient « ??? » (probable problème d'encodage arabe à l'import).",
            ))

        exp_v = export_val if export_val is not None else float(self._export_spin.value())
        tv = self._type_vente_combo.currentData() if hasattr(self, "_type_vente_combo") else "normale"
        if exp_v > 0 and tv != "export" and ("passager" in cli_txt.lower() or "(if:" not in cli_txt.lower()):
            badges.append((
                "warning",
                "⚠️ Exonéré 0% sur client sans MF / passager",
                "Vente exonérée (0%) saisie sur un client passager ou sans Matricule Fiscal : "
                "vérifiez l'attestation d'exonération/suspension ou cochez « Vente Export » s'il s'agit d'exportation.",
            ))

        ht_v = total_ht if total_ht is not None else exp_v
        timb_v = timbre if timbre is not None else float(self._timbre_spin.value())
        tf = self._type_facture_combo.currentData() if hasattr(self, "_type_facture_combo") else "Normal"
        if ht_v > 0 and timb_v == 0.0 and tf == "Normal" and tv == "normale":
            badges.append((
                "warning",
                "⚠️ Timbre = 0,000 D",
                "Facture de vente locale normale avec droit de timbre à 0,000 D.",
            ))

        self._control_bar.set_badges(badges)

    # ── Client & Autocomplétion ──────────────────────────────────────────────
    def _setup_client_completer(self):
        """Configure l'autocomplétion sur le champ client."""
        self._client_model = QStandardItemModel(self)
        self._client_completer = QCompleter(self._client_model, self)
        self._client_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._client_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self._client_completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        
        popup = self._client_completer.popup()
        if popup:
            popup.setMinimumWidth(360)
            popup.setStyleSheet(f"""
                QListView {{
                    background-color: {COLORS['surface']};
                    color: {COLORS['text_primary']};
                    border: 2px solid {COLORS['border_focus']};
                    border-radius: 8px;
                    padding: 4px;
                    font-size: 10pt;
                }}
                QListView::item {{
                    padding: 8px 12px;
                    min-height: 28px;
                    color: {COLORS['text_primary']};
                    border-radius: 4px;
                }}
                QListView::item:hover {{
                    background-color: {COLORS['surface_hover']};
                    color: {COLORS['text_primary']};
                }}
                QListView::item:selected {{
                    background-color: {COLORS['primary']};
                    color: {COLORS['text_on_primary']};
                    font-weight: bold;
                }}
            """)
            
        self._client_display.setCompleter(self._client_completer)
        act_sig: Any = self._client_completer.activated
        act_sig[QModelIndex].connect(self._on_client_completer_activated)
        self._client_display.textEdited.connect(self._on_client_text_edited)
        self._client_display.returnPressed.connect(self._on_client_return_pressed)
        
        self._refresh_client_completer()

    def _refresh_client_completer(self):
        """Recharge les tiers clients depuis la base de données."""
        if not hasattr(self, '_client_model'):
            return
        self._client_model.clear()
        try:
            from models import Tiers, TypeTiers, Societe, tiers_role_filter
            from sqlalchemy import or_
            with self._db_session() as session:
                q = session.query(Tiers)
                q = q.filter(tiers_role_filter(TypeTiers.CLIENT))
                if self._societe_id is not None:
                    q = q.filter(or_(
                        Tiers.societe_id == self._societe_id,
                        Tiers.societe_id == None,
                        Tiers.societes_associees.any(Societe.id == self._societe_id)
                    ))
                tiers_list = q.order_by(Tiers.nom).all()
                
                for t in tiers_list:
                    label = t.nom
                    if t.identifiant_fiscal:
                        label += f" (IF: {t.identifiant_fiscal})"
                    elif t.cin:
                        label += f" (CIN: {t.cin})"
                    item = QStandardItem(label)
                    item.setData(t.id, Qt.ItemDataRole.UserRole)
                    item.setData(t.nom, Qt.ItemDataRole.UserRole + 1)
                    self._client_model.appendRow(item)
        except Exception as e:
            logger.debug(f"Erreur chargement auto-complétion clients: {e}")

    @Slot(QModelIndex)
    def _on_client_completer_activated(self, index: QModelIndex):
        tiers_id = index.data(Qt.ItemDataRole.UserRole)
        if tiers_id:
            try:
                from models import Tiers
                with self._db_session() as session:
                    tiers = session.query(Tiers).filter_by(id=tiers_id).first()
                    if tiers:
                        self._set_client_display(tiers)
            except Exception as e:
                logger.error(f"Erreur sélection client completer: {e}")

    @Slot(str)
    def _on_client_text_edited(self, text: str):
        if self._client_tiers:
            nom_actuel = self._client_tiers.nom or ""
            info_actuelle = nom_actuel
            if getattr(self._client_tiers, 'identifiant_fiscal', None):
                info_actuelle += f" (IF: {self._client_tiers.identifiant_fiscal})"
            if text != nom_actuel and text != info_actuelle:
                self._client_tiers = None
                if hasattr(self, '_btn_edit_client'):
                    self._btn_edit_client.setEnabled(False)

    @Slot()
    def _on_client_return_pressed(self):
        self._check_or_prompt_client()

    def _check_or_prompt_client(self) -> bool:
        """
        Vérifie si le client saisi existe. S'il existe, l'associe.
        Sinon, propose à l'utilisateur de choisir entre créer un nouveau tiers et non.
        """
        raw_text = self._client_display.text().strip()
        if not raw_text:
            return False
            
        if self._client_tiers:
            nom = self._client_tiers.nom or ""
            if raw_text == nom or raw_text.startswith(nom):
                return True

        search_nom = raw_text.split(" (IF:")[0].split(" (CIN:")[0].strip()
        if not search_nom:
            return False

        try:
            from models import Tiers, TypeTiers, Societe, tiers_role_filter
            from sqlalchemy import or_, func
            with self._db_session() as session:
                q = session.query(Tiers).filter(
                    or_(
                        Tiers.societe_id == self._societe_id,
                        Tiers.societe_id == None,
                        Tiers.societes_associees.any(Societe.id == self._societe_id)
                    ),
                    func.lower(Tiers.nom) == search_nom.lower(),
                    tiers_role_filter(TypeTiers.CLIENT)
                )
                matching = q.first()
                if matching:
                    self._set_client_display(matching)
                    return True
        except Exception as e:
            logger.error(f"Erreur recherche client auto: {e}")

        if hasattr(self, '_last_prompted_client') and self._last_prompted_client == raw_text:
            return False

        self._last_prompted_client = raw_text
        res = QMessageBox.question(
            self,
            "Client non trouvé",
            f"Le client « {search_nom} » n'existe pas dans la base de données.\n\n"
            "Voulez-vous créer une fiche pour ce tiers ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes
        )
        
        if res == QMessageBox.StandardButton.Yes:
            self._create_client(default_nom=search_nom)
            return self._client_tiers is not None
        
        return False

    def _choose_client(self):
        try:
            from models import TypeTiers
            from tiers_dialogs_qt import TiersSearchDialogQt
            dlg = TiersSearchDialogQt(self, self.db_manager,
                                      type_tiers=TypeTiers.CLIENT,
                                      title="Rechercher un client",
                                      societe_id=self._societe_id)
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_tiers:
                self._set_client_display(dlg.selected_tiers)
                self._refresh_client_completer()
        except Exception as e:
            logger.warning(f"TiersSearchDialogQt: {e}")
            self.show_info("Saisissez le nom du client directement.")

    def _create_client(self, default_nom: str = ""):
        try:
            from models import TypeTiers
            from tiers_dialogs_qt import TiersCreateDialogQt
            nom_init = default_nom or self._client_display.text().strip()
            if " (IF:" in nom_init:
                nom_init = nom_init.split(" (IF:")[0].strip()
            if " (CIN:" in nom_init:
                nom_init = nom_init.split(" (CIN:")[0].strip()
            dlg = TiersCreateDialogQt(self, self.db_manager,
                                      type_tiers=TypeTiers.CLIENT,
                                      title="Nouveau client",
                                      societe_id=self._societe_id,
                                      default_nom=nom_init)
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.created_tiers:
                self._set_client_display(dlg.created_tiers)
                self._refresh_client_completer()
        except Exception as e:
            logger.warning(f"TiersCreateDialogQt: {e}")
            self.show_info("Saisissez le nom du client directement.")

    def _edit_client(self):
        if hasattr(self, '_client_tiers') and self._client_tiers:
            try:
                from models import TypeTiers
                from tiers_dialogs_qt import TiersCreateDialogQt
                dlg = TiersCreateDialogQt(self, self.db_manager,
                                          type_tiers=TypeTiers.CLIENT,
                                          title="Modifier le client",
                                          tiers_id=self._client_tiers.id,
                                          societe_id=self._societe_id)
                if dlg.exec() == QDialog.DialogCode.Accepted and dlg.created_tiers:
                    self._set_client_display(dlg.created_tiers)
                    self._refresh_client_completer()
            except Exception as e:
                logger.warning(f"TiersCreateDialogQt (edit): {e}")

    def _set_client_display(self, tiers):
        self._client_tiers = tiers
        info = tiers.nom
        if getattr(tiers, 'identifiant_fiscal', None):
            info += f" (IF: {tiers.identifiant_fiscal})"
        self._client_display.setText(info)
        self._client_display.setCursorPosition(0)
        self._client_display.setToolTip(info)
        self._last_prompted_client = info
        if hasattr(self, '_btn_edit_client'):
            self._btn_edit_client.setEnabled(True)

    # ── Navigation ◄ / ► ───────────────────────────────────────────────────────
    def _update_nav_buttons(self):
        """Met à jour le compteur et l'état des boutons de navigation."""
        total = len(self._factures_list)
        if total == 0:
            return
        self._nav_lbl.setText(f"{self._current_index + 1} / {total}")
        self._btn_prev.setEnabled(self._current_index > 0)
        self._btn_next.setEnabled(self._current_index < total - 1)

    def _navigate(self, direction: int):
        """Sauvegarde la facture courante et charge la précédente (-1) ou suivante (+1)."""
        new_index = self._current_index + direction
        if not (0 <= new_index < len(self._factures_list)):
            return

        # Sauvegarder silencieusement avant de naviguer
        try:
            self._on_save(silent=True)
        except Exception:
            pass  # En cas d'erreur de validation, on navigue quand même

        # Charger la nouvelle facture
        self._current_index = new_index
        self.facture = self._factures_list[new_index]

        # Réinitialiser et recharger les champs
        self._client_tiers = None
        self._load_facture()
        self._update_nav_buttons()

        # Mettre à jour le titre
        f = self.facture
        num = getattr(f, 'facture_numero', '') or ''
        self.setWindowTitle(f"Facture de vente (Modification) — {num}" if num
                            else "Facture de vente (Modification)")

    def _set_next_ordre(self):
        try:
            from models import FactureVente
            with self._db_session() as session:
                last = (session.query(FactureVente)
                        .filter_by(declaration_id=self.declaration_id)
                        .order_by(FactureVente.ordre.desc()).first())
                ordre = (last.ordre or 0) + 1 if last else 1
        except (AttributeError, TypeError, Exception) as e:
            logger.debug(f"_fetch_ordre vente: {e}")
            ordre = 1
        self._ordre_lbl.setText(str(ordre))

    def _fetch_societe_info(self, db_manager, declaration_id: int):
        try:
            from models import DeclarationMensuelle
            session = db_manager.get_session()
            if not session:
                return None, ""
            try:
                decl = session.query(DeclarationMensuelle).filter_by(id=declaration_id).first()
                if decl and decl.societe:
                    return decl.societe_id, (decl.societe.type_activite or "")
                return None, ""
            finally:
                session.close()
        except Exception as e:
            logger.error(f"_fetch_societe_info: {e}")
            return None, ""

    def _load_facture(self):
        f = self.facture
        if not f:
            return
        self._loading_facture = True
        try:
            self._ordre_lbl.setText(str(getattr(f, 'ordre', 1) or 1))
            
            loaded_tiers = False
            client_tiers_id = getattr(f, 'client_tiers_id', None)
            if client_tiers_id:
                try:
                    from models import Tiers
                    with self._db_session() as session:
                        tiers = session.query(Tiers).filter_by(id=client_tiers_id).first()
                        if tiers:
                            self._set_client_display(tiers)
                            loaded_tiers = True
                except Exception as e:
                    logger.error(f"Erreur chargement tiers facture vente: {e}")
                    
            if not loaded_tiers:
                raw_c = str(getattr(f, 'client', '') or "")
                self._client_display.setText(raw_c)
                self._client_display.setCursorPosition(0)
                self._client_display.setToolTip(raw_c)

            self._facture_no.setText(str(getattr(f, 'facture_numero', '') or ""))
            df = getattr(f, 'date_facture', None)
            if df is not None:
                try:
                    y = int(getattr(df, 'year', 2026))
                    m = int(getattr(df, 'month', 1))
                    d = int(getattr(df, 'day', 1))
                    self._date_edit.setDate(QDate(y, m, d))
                except Exception:
                    pass
            # Charger type_facture
            tf = getattr(f, 'type_facture', 'Normal') or 'Normal'
            for i in range(self._type_facture_combo.count()):
                if self._type_facture_combo.itemData(i) == tf:
                    self._type_facture_combo.setCurrentIndex(i)
                    break
            # Type vente spéciale
            tv = getattr(f, 'type_vente', 'normale') or 'normale'
            for i in range(self._type_vente_combo.count()):
                if self._type_vente_combo.itemData(i) == tv:
                    self._type_vente_combo.setCurrentIndex(i)
                    break
            b_sp_val = abs(float(getattr(f, 'base_vente_sp', 0) or 0))
            v_susp_val = abs(float(getattr(f, 'ventes_suspens', 0) or 0))
            v_exp_val = abs(float(getattr(f, 'ventes_export', 0) or 0))
            if b_sp_val <= 0.0 and v_susp_val > 0.0:
                if tv == 'suspension':
                    b_sp_val = v_susp_val
                else:
                    v_exp_val = round(v_exp_val + v_susp_val, 3)
            self._base_vente_sp_spin.setValue(b_sp_val)
            self._on_type_vente_changed()
            self._timbre_spin.setValue(abs(float(getattr(f, 'timbre', 0) or 0)))
            self._export_spin.setValue(v_exp_val)
            for _, base_attr, _, _ in TVA_RATES:
                self._base_spins[base_attr].setValue(abs(float(getattr(f, base_attr, 0) or 0)))
            self._recalc()
        finally:
            self._loading_facture = False
        # Charger flag N-1 + pourcentage partiel
        if hasattr(self, '_chk_n1'):
            is_n1 = bool(getattr(f, 'is_facture_n1', False))
            pct_n1 = getattr(f, 'pourcentage_n1', None)
            if hasattr(self, '_spin_pct_n1'):
                self._spin_pct_n1.blockSignals(True)
                self._spin_pct_n1.setValue(float(pct_n1) if (pct_n1 is not None and float(pct_n1) > 0) else 100.0)
                self._spin_pct_n1.setVisible(is_n1)
                self._spin_pct_n1.blockSignals(False)
            self._chk_n1.blockSignals(True)
            self._chk_n1.setChecked(is_n1)
            self._chk_n1.blockSignals(False)
            self._update_n1_warning_text()
        # Charger suivi règlements (Sprint 2)
        if hasattr(self, '_montant_paye_spin'):
            mp_val = float(getattr(f, 'montant_paye', 0.0) or 0.0)
            self._montant_paye_spin.setValue(mp_val)
            ttc_cur = float(getattr(f, 'total_ttc', 0.0) or 0.0)
            self._chk_reglee.blockSignals(True)
            self._chk_reglee.setChecked(ttc_cur > 0 and mp_val >= ttc_cur - 0.005)
            self._chk_reglee.blockSignals(False)
            mode_p = getattr(f, 'mode_paiement', None)
            idx_mp = self._mode_paiement_combo.findData(mode_p)
            self._mode_paiement_combo.setCurrentIndex(idx_mp if idx_mp >= 0 else 0)
            if hasattr(self, '_ref_paiement_edit'):
                self._ref_paiement_edit.setText(getattr(f, 'reference_paiement', None) or "")
            d_ech = getattr(f, 'date_echeance', None)
            self._chk_has_echeance.setChecked(d_ech is not None)
            if d_ech is not None:
                self._date_echeance_edit.setDate(QDate(d_ech.year, d_ech.month, d_ech.day))
            d_pay = getattr(f, 'date_paiement', None)
            self._chk_has_paiement.setChecked(d_pay is not None)
            if d_pay is not None:
                self._date_paiement_edit.setDate(QDate(d_pay.year, d_pay.month, d_pay.day))

    # ── Validation ───────────────────────────────────────────────────────────
    def _validate(self) -> bool:
        client = self._client_display.text().strip()
        num = self._facture_no.text().strip()
        
        if not client:
            self.show_warning("Veuillez saisir le nom du client.")
            self._tabs.setCurrentIndex(0)
            self._client_display.setFocus()
            return False

        if not self._client_tiers:
            self._check_or_prompt_client()
            
        if not num:
            self.show_warning("Veuillez saisir le numéro de facture.")
            self._tabs.setCurrentIndex(0)
            self._facture_no.setFocus()
            return False

        # --- Vérification : date obligatoire ---
        _DATE_SENTINEL = QDate(2000, 1, 1)
        if not self._date_edit.date().isValid() or self._date_edit.date() == _DATE_SENTINEL:
            self.show_warning("La date de la facture est obligatoire. Veuillez saisir une date valide.")
            self._tabs.setCurrentIndex(0)
            self._date_edit.setFocus()
            return False

        # --- Vérification : date ≤ fin du mois de déclaration ---
        try:
            from models import DeclarationMensuelle
            import calendar
            with self._db_session() as session:
                decl = session.query(DeclarationMensuelle).filter_by(id=self.declaration_id).first()
                if decl and decl.annee and decl.mois:
                    _, last_day = calendar.monthrange(decl.annee, decl.mois)
                    decl_last_date = QDate(decl.annee, decl.mois, last_day)
                    if self._date_edit.date() > decl_last_date:
                        self.show_warning(
                            f"La date de la facture ({self._date_edit.date().toString('dd/MM/yyyy')}) "
                            f"dépasse la fin du mois de déclaration ({last_day:02d}/{decl.mois:02d}/{decl.annee}).\n"
                            f"Seules les factures dont la date ne dépasse pas le {last_day:02d}/{decl.mois:02d}/{decl.annee} sont acceptées."
                        )
                        self._tabs.setCurrentIndex(0)
                        self._date_edit.setFocus()
                        return False
        except Exception as e:
            logger.error(f"Erreur lors de la vérification de la date : {e}")

        # Vérification des doublons
        clean_client = self._client_tiers.nom if self._client_tiers else client
        if " (IF:" in clean_client:
            clean_client = clean_client.split(" (IF:")[0].strip()
        if " (CIN:" in clean_client:
            clean_client = clean_client.split(" (CIN:")[0].strip()

        try:
            from models import FactureVente
            from sqlalchemy import or_, func
            client_conds = [func.upper(func.trim(FactureVente.client)) == clean_client.upper()]
            if self._client_tiers and getattr(self._client_tiers, 'id', None):
                client_conds.append(FactureVente.client_tiers_id == self._client_tiers.id)

            with self.db_session() as session:
                query = session.query(FactureVente).filter(
                    FactureVente.societe_id == self._societe_id,
                    func.upper(func.trim(FactureVente.facture_numero)) == num.upper(),
                    or_(*client_conds)
                )
                fac_id = getattr(self.facture, 'id', None)
                if fac_id:
                    query = query.filter(FactureVente.id != fac_id)
                
                duplicate = query.first()
                if duplicate:
                    date_str = duplicate.date_facture.strftime("%d/%m/%Y") if duplicate.date_facture else "Inconnue"
                    if not self.ask_confirmation(
                        "Facture possiblement en double",
                        f"Une facture identique existe déjà :\n"
                        f"• Client : {clean_client}\n"
                        f"• N° Facture : {num}\n"
                        f"• Date : {date_str}\n\n"
                        "Voulez-vous quand même enregistrer cette facture ?"
                    ):
                        return False
        except Exception as e:
            logger.error(f"Erreur lors de la vérification des doublons : {e}")

        return True

    # ── Collecte ─────────────────────────────────────────────────────────────
    def _collect_data(self) -> dict:
        client_nom = self._client_tiers.nom if self._client_tiers else self._client_display.text().strip()
        if " (IF:" in client_nom:
            client_nom = client_nom.split(" (IF:")[0].strip()
        if " (CIN:" in client_nom:
            client_nom = client_nom.split(" (CIN:")[0].strip()

        data = {
            'ordre':          int(self._ordre_lbl.text()),
            'client':         client_nom,
            'client_tiers_id': self._client_tiers.id if self._client_tiers else None,
            'facture_numero': self._facture_no.text().strip(),
            'timbre':         round(self._timbre_spin.value(), 3),
            'ventes_export':  round(self._export_spin.value(), 3),
            'type_facture':   self._type_facture_combo.currentData(),
            'is_facture_n1':  self._chk_n1.isChecked() if hasattr(self, '_chk_n1') else False,
            'pourcentage_n1': (round(self._spin_pct_n1.value(), 2)
                               if (hasattr(self, '_chk_n1') and self._chk_n1.isChecked() and hasattr(self, '_spin_pct_n1'))
                               else 100.0),
            'montant_paye':       round(self._montant_paye_spin.value(), 3) if hasattr(self, '_montant_paye_spin') else 0.0,
            'mode_paiement':      self._mode_paiement_combo.currentData() if hasattr(self, '_mode_paiement_combo') else None,
            'reference_paiement': (self._ref_paiement_edit.text().strip() or None) if hasattr(self, '_ref_paiement_edit') else None,
            'date_echeance':  (self._date_echeance_edit.date().toPython()
                               if hasattr(self, '_chk_has_echeance') and self._chk_has_echeance.isChecked() else None),
            'date_paiement':  (self._date_paiement_edit.date().toPython()
                               if hasattr(self, '_chk_has_paiement') and self._chk_has_paiement.isChecked() else None),
            'type_vente':     self._type_vente_combo.currentData(),
            'base_vente_sp':  round(self._base_vente_sp_spin.value(), 3) if self._type_vente_combo.currentData() != "normale" else 0.0,
            'societe_id':     self._societe_id,
        }
        qd = self._date_edit.date()
        data['date_facture'] = datetime(qd.year(), qd.month(), qd.day())

        from decimal import Decimal
        from ui_components_qt import to_decimal
        is_industrie = "industr" in getattr(self, '_type_activite', "").strip().lower()
        total_base_d  = Decimal("0.000")
        total_tva_d   = Decimal("0.000")
        total_fodec_d = Decimal("0.000")

        for _, base_attr, tva_attr, rate in TVA_RATES:
            b_d = to_decimal(self._base_spins[base_attr].value())
            fod_b_d = to_decimal(b_d * Decimal("0.01")) if is_industrie else Decimal("0.000")
            base_tva_b_d = to_decimal(b_d + fod_b_d)
            t_d = to_decimal(base_tva_b_d * Decimal(str(rate)))
            data[base_attr] = float(b_d)
            data[tva_attr]  = float(t_d)
            total_base_d  += b_d
            total_tva_d   += t_d
            total_fodec_d += fod_b_d

        total_base_d = to_decimal(total_base_d)
        export_d = to_decimal(data['ventes_export'])
        base_sp_d = to_decimal(data['base_vente_sp'])
        tva_sp_d = to_decimal(base_sp_d * Decimal("0.19"))  # TVA calculée (non collectée)
        data['tva_vente_sp'] = float(tva_sp_d)
        ht_d    = to_decimal(total_base_d + export_d + base_sp_d)
        fodec_d = to_decimal(total_fodec_d) if is_industrie else Decimal("0.000")
        timbre_d = to_decimal(data['timbre'])

        data.update({
            'base_fodec':  float(total_base_d) if is_industrie else 0.0,
            'total_ht':    float(ht_d),
            'total_tva':   float(to_decimal(total_tva_d)),  # TVA collectée uniquement
            'fodec':       float(fodec_d),
            'total_ttc':   float(to_decimal(ht_d + total_tva_d + fodec_d + timbre_d)),
        })
        return data

    # ── Sauvegarde ───────────────────────────────────────────────────────────
    @Slot()
    def _on_save(self, silent: bool = False):
        if not self._validate():
            return
        data = self._collect_data()
        try:
            with self.db_session() as session:
                from models import DeclarationMensuelle, FactureVente, StatutDeclaration
                dm_chk = session.get(DeclarationMensuelle, self.declaration_id)
                if dm_chk is not None and dm_chk.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
                    if not silent:
                        self.show_warning(f"Impossible d'enregistrer : la déclaration est {dm_chk.statut.value}.")
                    return
                fac_id = getattr(self.facture, 'id', None)
                if fac_id:
                    f = session.query(FactureVente).filter_by(id=fac_id).first()
                    if not f:
                        self.show_error("Facture introuvable en base.")
                        return
                    action = "modifiée"
                else:
                    f = FactureVente(declaration_id=self.declaration_id)
                    session.add(f)
                    action = "ajoutée"

                _regl_keys = {'montant_paye', 'mode_paiement', 'reference_paiement', 'date_echeance', 'date_paiement'}
                for key, val in data.items():
                    if not getattr(self, '_can_edit_reglements', True) and key in _regl_keys:
                        continue
                    if hasattr(f, key):
                        setattr(f, key, val)
                if hasattr(f, 'ventes_suspens'):
                    setattr(f, 'ventes_suspens', 0.0)
                # Resynchroniser TimbreFiscal si déjà présent pour éviter un timbre figé
                session.flush()
                from models import TimbreFiscal
                timb_rec = session.query(TimbreFiscal).filter_by(declaration_id=self.declaration_id).first()
                if timb_rec is not None:
                    all_fvs = session.query(FactureVente).filter_by(declaration_id=self.declaration_id).all()
                    timb_rec.taxe_due = round(sum(abs(float(fv_x.timbre or 0.0)) for fv_x in all_fvs), 3)
                    session.flush()
                    if dm_chk is not None:
                        session.expire(dm_chk, ["timbre_fiscal"])
                        dm_chk.calculate_total()

            result = {**data, 'action': action}
            self.saved.emit(result)
            if self._callback_save:
                self._callback_save(result)
            if not silent:
                if action == "ajoutée":
                    from PySide6.QtWidgets import QMessageBox
                    box = QMessageBox(self)
                    box.setWindowTitle("Facture enregistrée")
                    box.setText("✔ Facture enregistrée avec succès !\n\nQue souhaitez-vous faire ?")
                    btn_new  = box.addButton("➕ Nouvelle facture", QMessageBox.ButtonRole.AcceptRole)
                    btn_done = box.addButton("✅ Terminer",          QMessageBox.ButtonRole.RejectRole)
                    box.setDefaultButton(btn_done)
                    box.exec()
                    if box.clickedButton() == btn_new:
                        self.facture = None
                        self._client_tiers = None
                        self._client_display.clear()
                        self._facture_no.clear()
                        self._date_edit.setDate(QDate.currentDate())
                        for sp in self._base_spins.values():
                            sp.setValue(0.0)
                        self._timbre_spin.setValue(1.0)
                        self._export_spin.setValue(0.0)
                        self._base_vente_sp_spin.setValue(0.0)
                        if hasattr(self, '_type_facture_combo'):
                            self._type_facture_combo.setCurrentIndex(0)
                        if hasattr(self, '_type_vente_combo'):
                            self._type_vente_combo.setCurrentIndex(0)
                        if hasattr(self, '_chk_vente_export'):
                            self._chk_vente_export.setChecked(False)
                        if hasattr(self, '_chk_n1'):
                            self._chk_n1.setChecked(False)
                        if hasattr(self, '_spin_pct_n1'):
                            self._spin_pct_n1.setValue(100.0)
                        if hasattr(self, '_chk_reglee'):
                            self._chk_reglee.setChecked(False)
                        if hasattr(self, '_montant_paye_spin'):
                            self._montant_paye_spin.setValue(0.0)
                        if hasattr(self, '_mode_paiement_combo'):
                            self._mode_paiement_combo.setCurrentIndex(0)
                        if hasattr(self, '_ref_paiement_edit'):
                            self._ref_paiement_edit.clear()
                        if hasattr(self, '_chk_has_echeance'):
                            self._chk_has_echeance.setChecked(False)
                        if hasattr(self, '_chk_has_paiement'):
                            self._chk_has_paiement.setChecked(False)
                        if hasattr(self, '_btn_edit_client'):
                            self._btn_edit_client.setEnabled(False)
                        self._set_next_ordre()
                        self._recalc()
                        if hasattr(self, '_tabs'):
                            self._tabs.setCurrentIndex(0)
                        self._client_display.setFocus()
                        self._is_dirty = False
                        return
                    else:
                        self.accept()
                else:
                    self.accept()

        except Exception as e:
            logger.error(f"Sauvegarde facture vente : {e}")
            self.show_error(f"Erreur lors de la sauvegarde :\n{e}")

    def _update_print_payment_button(self):
        """Adapte/filtre le bouton d'impression selon le mode de paiement choisi (Chèque, Traite ou Virement)."""
        if not hasattr(self, "_btn_print_pay"):
            return
        from modules.cheque_printer.ui.cheque_printer_dialog import print_button_label_for_mode
        mode_txt = self._mode_paiement_combo.currentText() if hasattr(self, "_mode_paiement_combo") else ""
        enabled, label = print_button_label_for_mode(mode_txt)
        self._btn_print_pay.setText(label)
        self._btn_print_pay.setEnabled(enabled)

    def _open_print_payment(self):
        """Ouvre le module d'impression filtré sur la nature du moyen de paiement et pré-rempli depuis la facture vente."""
        from compat_bridge import QtSignalBridge, require_feature
        if not require_feature("impression_paiement", self):
            return
        from permissions_manager import can_write_feature
        from modules.cheque_printer.ui.cheque_printer_dialog import ChequePrinterDialog, map_mode_to_print_type
        from models import Societe

        mode_txt = self._mode_paiement_combo.currentText() if hasattr(self, "_mode_paiement_combo") else ""
        ptype = map_mode_to_print_type(mode_txt)
        if not ptype:
            from msgbox_qt import styled_warning
            styled_warning(self, "Mode non imprimable", "L'impression de paiement est disponible pour Chèque, Traite ou Virement.")
            return

        soc = None
        soc_id = getattr(self, "_societe_id", None) or getattr(self, "societe_id", None)
        if soc_id:
            try:
                with self._db_session() as s:
                    soc = s.query(Societe).filter_by(id=soc_id).first()
                    if soc is not None:
                        s.expunge(soc)
            except Exception:
                soc = None

        montant = self._montant_paye_spin.value() if hasattr(self, "_montant_paye_spin") else 0.0
        if montant <= 0:
            try:
                montant = float(self._tot_ttc_lbl.text().replace(" D", "").replace(" ", "").replace(",", "."))
            except ValueError:
                montant = 0.0
        cli_tiers = getattr(self, "_client_tiers", None)
        tiers_nom = str(getattr(cli_tiers, "nom", "") or "").strip() if cli_tiers is not None else ""
        if not tiers_nom and hasattr(self, "_client_display"):
            raw_c = self._client_display.text().strip()
            tiers_nom = raw_c.split(" (IF:", 1)[0].strip() if " (IF:" in raw_c else raw_c
        prefill = {
            "type": ptype,
            "deja_affecte": True,
            "tiers_id": getattr(cli_tiers, "id", None) if cli_tiers is not None else getattr(self, "_client_tiers_id", None),
            "tiers_nom": tiers_nom,
            "montant": montant,
            "numero": self._ref_paiement_edit.text().strip() if hasattr(self, "_ref_paiement_edit") else "",
            "motif": f"Règlement Facture {self._facture_no.text().strip()}" if self._facture_no.text().strip() else "",
            "date_emission": self._date_paiement_edit.date().toString("yyyy-MM-dd") if self._chk_has_paiement.isChecked() else "",
            "date_echeance": self._date_echeance_edit.date().toString("yyyy-MM-dd") if self._chk_has_echeance.isChecked() else "",
        }
        can_w = can_write_feature(QtSignalBridge.current_user, "impression_paiement")
        dlg = ChequePrinterDialog(
            self, self.db_manager, societe=soc,
            initial_tab=ptype, prefill=prefill, read_only=not can_w,
            payment_type_filter=ptype,
        )
        dlg.exec()
