# -- coding: utf-8 --
# dialogs_qt/achat_facture_dialog_qt.py
"""
Dialog Facture d'Achat — PySide6
Remplace dialogs/achat_facture_dialog.py (Tkinter)

Fonctionnalités :
  - Saisie fournisseur (recherche Tiers ou texte libre)
  - Taux 0% (exo/sus), 7%, 13%, 19% avec calcul auto TVA
  - Timbre, totaux HT/TVA/TTC en temps réel
  - Ordre auto-incrémenté, lecture seule
  - Validation complète avant sauvegarde

NOTE (Option 3 — évitement DetachedInstanceError) :
  Le tiers fournisseur n'est PAS conservé comme objet ORM attaché à une
  session fermée. À la place :
    • on stocke uniquement self._fournisseur_tiers_id (scalaire)
    • toute lecture d'attribut passe par _get_fournisseur_frais() qui
      recharge le tiers dans une session fraîche EN LECTURE SEULE
      (pas de commit → attributs non expirés après close()).
"""

from __future__ import annotations
from contextlib import contextmanager
import logging
from datetime import date, datetime
from typing import Optional, Callable, Any

from PySide6.QtWidgets import (
    QDialog, QWidget, QTabWidget, QVBoxLayout, QHBoxLayout,
    QFormLayout, QGridLayout, QGroupBox, QLabel, QLineEdit,
    QComboBox, QPushButton, QDoubleSpinBox, QDateEdit,
    QFrame, QCheckBox, QRadioButton, QButtonGroup,
    QCompleter, QMessageBox
)
from PySide6.QtCore import Qt, Signal, Slot, QDate, QModelIndex, QSize
from PySide6.QtGui import QFont, QStandardItemModel, QStandardItem

from base_dialog_qt import BaseDialogQt
from msgbox_qt import styled_warning
from theme_qt import apply_calendar_style, COLORS
from calculatrice_qt import get_calculator_icon

logger = logging.getLogger(__name__)


def creer_immobilisation_depuis_facture_achat(
    session: Any,
    fa: Any,
    categorie: str = "Matériel & outillage",
    compte_sce: str = "223",
    taux_amortissement: float = 15.0,
) -> Any:
    """Crée une `Immobilisation` pré-remplie à partir d'une `FactureAchat` d'immobilisation/équipement.
    Retourne l'objet existant si déjà liée, ou le nouvel objet créé (flushé)."""
    from models import Immobilisation

    existing = session.query(Immobilisation).filter_by(facture_achat_id=fa.id).first()
    if existing is not None:
        return existing

    tva_nd = 0.0
    if getattr(fa, "tva_19_non_ded", False):
        tva_nd += abs(float(getattr(fa, "tva_19", 0.0) or 0.0))
    if getattr(fa, "tva_13_non_ded", False):
        tva_nd += abs(float(getattr(fa, "tva_13", 0.0) or 0.0))
    if getattr(fa, "tva_7_non_ded", False):
        tva_nd += abs(float(getattr(fa, "tva_7", 0.0) or 0.0))
    vo = round(abs(float(getattr(fa, "total_ht", 0.0) or 0.0)) + tva_nd, 3)

    df = getattr(fa, "date_facture", None)
    dt_acq = df.date() if hasattr(df, "date") and callable(df.date) else (df or date.today())
    fourn = (getattr(fa, "fournisseur", None) or "").strip()
    num = (getattr(fa, "facture_numero", None) or "").strip()
    desig = f"Équipement / Immo — {fourn} ({num})" if (fourn or num) else f"Immobilisation #{fa.id}"

    dt_acq_str = dt_acq.strftime("%Y-%m-%d") if hasattr(dt_acq, "strftime") else str(dt_acq)[:10]
    im = Immobilisation(
        societe_id=fa.societe_id,
        designation=desig[:200],
        categorie=categorie,
        compte_sce=compte_sce,
        date_acquisition=dt_acq_str,
        valeur_origine=vo,
        taux_amortissement=taux_amortissement,
        facture_achat_id=fa.id,
        is_actif=True,
        notes=f"Créée depuis Facture Achat {num or f'#{fa.id}'} ({fourn or '—'})",
    )
    session.add(im)
    session.flush()
    return im

# ── Types d'achat ────────────────────────────────────────────────────────────
TYPE_ACHAT_CHOICES = [
    ("autres_locaux",        "Autres achats locaux"),
    ("frais_generaux",       "Frais généraux (Électricité, Eau, Télécom, Services…)"),
    ("autres_importes",      "Autres achats importés"),
    ("equipements_locaux",   "Équipements locaux"),
    ("equipements_importes", "Équipements importés"),
    ("immobilisations",      "Immobilisations"),
]


class AchatFactureDialogQt(BaseDialogQt):
    """
    Dialog de création / modification d'une facture d'achat.

    Args:
        parent          : QWidget parent
        db_manager      : QtDBManager
        declaration_id  : int
        facture         : objet FactureAchat existant (None = création)
        callback_save   : appelé avec le dict résultat après sauvegarde
    """

    saved = Signal(dict)   # émis après sauvegarde réussie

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
        # ── Option 3 : on ne stocke plus l'objet ORM comme source de vérité,
        #    uniquement son identifiant. Toute lecture d'attribut passera par
        #    _get_fournisseur_frais() qui recharge dans une session fraîche.
        self._fournisseur_tiers      = None   # cache éphémère (ne pas s'y fier)
        self._fournisseur_tiers_id   = None   # ← source de vérité
        self._societe_id             = None
        self._is_dirty               = False
        self._loading                = False

        # Navigation ◄/► entre factures
        self._factures_list  = factures_list or []
        self._current_index  = current_index

        # Récupérer societe_id depuis la déclaration
        self._societe_id = self._fetch_societe_id(db_manager, declaration_id)

        title = "Facture d'achat" + (" (Modification)" if facture else " (Nouvelle)")
        super().__init__(parent, db_manager, title, modal=True)

        self.setMinimumSize(720, 540)
        self.resize(800, 620)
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
        if hasattr(self, "_fourn_display"):
            self._fourn_display.setFocus()

    # ── Sessions DB ──────────────────────────────────────────────────────────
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

    @contextmanager
    def _db_readonly_session(self):
        """
        Session de LECTURE SEULE (Option 3).

        On ne fait ni commit ni rollback : ainsi les objets chargés ne sont
        pas expirés et leurs attributs (colonnes) restent accessibles après
        la fermeture de la session. Les relations lazy NON chargées ne
        seront en revanche pas accessibles (c'est voulu : on ne s'en sert pas).
        """
        session = self.db_manager.get_session()
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session
        finally:
            session.close()

    # ── Récupération fraîche du tiers (Option 3) ─────────────────────────────
    def _get_fournisseur_frais(self):
        """
        Recharge le tiers fournisseur depuis la base dans une session fraîche.

        Retourne l'objet Tiers détaché (attributs chargés) ou None.
        À utiliser à CHAQUE fois qu'on a besoin de lire un attribut du tiers.
        """
        tiers_id = getattr(self, '_fournisseur_tiers_id', None)
        if not tiers_id:
            return None
        try:
            from models import Tiers
            with self._db_readonly_session() as session:
                return session.query(Tiers).filter_by(id=tiers_id).first()
        except Exception as e:
            logger.error(f"_get_fournisseur_frais (id={tiers_id}): {e}")
            return None

    # ── Construction UI ──────────────────────────────────────────────────────
    def build_ui(self):
        """Construit l'interface utilisateur du dialog."""
        self._tabs = QTabWidget()
        self._root_layout.addWidget(self._tabs, stretch=1)

        # ── Onglet Général ────────────────────────────────────────────────
        gen_widget = QWidget()
        gen_layout = QFormLayout(gen_widget)
        gen_layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        gen_layout.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        gen_layout.setContentsMargins(16, 12, 16, 12)
        gen_layout.setSpacing(10)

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
        gen_layout.addRow("Ordre :", ordre_row)

        self._lbl_n1_warning = QLabel("")
        self._lbl_n1_warning.setWordWrap(True)
        self._lbl_n1_warning.setStyleSheet("color: #f59e0b; font-size: 8.5pt;")
        self._lbl_n1_warning.setVisible(False)
        gen_layout.addRow("", self._lbl_n1_warning)

        # Fournisseur (champ pleine largeur + boutons sur ligne dédiée du QFormLayout)
        self._fourn_display = QLineEdit()
        self._fourn_display.setPlaceholderText("<Sélectionner ou saisir>")
        self._fourn_display.setMinimumWidth(260)
        gen_layout.addRow("Fournisseur * :", self._fourn_display)

        fourn_btns = QHBoxLayout()
        fourn_btns.setContentsMargins(0, 0, 0, 0)
        fourn_btns.setSpacing(6)
        self._btn_choose_fourn = QPushButton("🔍 Rechercher")
        self._btn_choose_fourn.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS['primary']}; color: {COLORS['text_on_primary']}; padding: 5px 12px; border-radius: 4px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {COLORS['primary_dark']}; }}"
        )
        self._btn_choose_fourn.setToolTip("Rechercher dans les tiers")
        self._btn_choose_fourn.clicked.connect(self._choose_fournisseur)

        self._btn_edit_fourn = QPushButton("✏️ Fiche tiers")
        self._btn_edit_fourn.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS['warning']}; color: #ffffff; padding: 5px 12px; border-radius: 4px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {COLORS.get('warning_hover', COLORS['warning'])}; }}"
            f"QPushButton:disabled {{ background-color: {COLORS['border']}; color: {COLORS['text_hint']}; }}"
        )
        self._btn_edit_fourn.setToolTip("Modifier le fournisseur sélectionné")
        self._btn_edit_fourn.clicked.connect(self._edit_fournisseur)
        self._btn_edit_fourn.setEnabled(False)  # Désactivé par défaut

        self._btn_new_fourn = QPushButton("➕ Créer")
        self._btn_new_fourn.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS['success']}; color: {COLORS['text_on_primary']}; padding: 5px 12px; border-radius: 4px; font-weight: 600; }}"
            f"QPushButton:hover {{ background-color: {COLORS.get('success_hover', COLORS['success'])}; }}"
        )
        self._btn_new_fourn.setToolTip("Créer un nouveau fournisseur")
        self._btn_new_fourn.clicked.connect(self._create_fournisseur)

        fourn_btns.addWidget(self._btn_choose_fourn)
        fourn_btns.addWidget(self._btn_edit_fourn)
        fourn_btns.addWidget(self._btn_new_fourn)
        fourn_btns.addStretch()
        gen_layout.addRow("", fourn_btns)

        self._fourn_rs_lbl = QLabel("")
        self._fourn_rs_lbl.setWordWrap(False)
        self._fourn_rs_lbl.setStyleSheet("color:#0284c7;font-size:8.5pt;font-weight:600;padding-left:2px;")
        self._fourn_rs_lbl.setVisible(False)
        gen_layout.addRow("", self._fourn_rs_lbl)

        self._setup_fourn_completer()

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
        gen_layout.addRow("N° Facture * :", row_num_date)

        # Type achat + Type facture sur la même ligne
        row_types = QHBoxLayout()
        row_types.setContentsMargins(0, 0, 0, 0)
        row_types.setSpacing(10)
        self._type_combo = QComboBox()
        for val, label in TYPE_ACHAT_CHOICES:
            self._type_combo.addItem(label, userData=val)
        row_types.addWidget(self._type_combo)

        row_types.addWidget(QLabel("Type facture :"))
        self._type_facture_combo = QComboBox()
        self._type_facture_combo.wheelEvent = lambda e: e.ignore()
        for val, label in [("Normal", "Facture normale"), ("Avoir", "Facture d'avoir")]:
            self._type_facture_combo.addItem(label, userData=val)
        row_types.addWidget(self._type_facture_combo)
        row_types.addStretch()
        gen_layout.addRow("Type d'achat :", row_types)

        # Timbre
        self._timbre_spin = self._make_spin(0, 9999, 3)
        self._timbre_spin.setValue(1.0)
        self._timbre_spin.setMinimumWidth(145)
        self._timbre_spin.valueChanged.connect(self._recalc)
        gen_layout.addRow("Timbre (D) :", self._timbre_spin)

        self._tabs.addTab(gen_widget, "Général")

        # ── Onglet Taux ───────────────────────────────────────────────────
        taux_widget = QWidget()
        taux_layout = QVBoxLayout(taux_widget)
        taux_layout.setContentsMargins(16, 12, 16, 12)

        taux_grid = QGridLayout()
        taux_grid.setColumnStretch(1, 1)
        taux_grid.setSpacing(10)

        for col, txt in enumerate(["Taux", "Base HT (D)", "TVA (D)"]):
            lbl = QLabel(txt)
            lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            taux_grid.addWidget(lbl, 0, col)

        self._base_0_spin  = self._make_spin(0, 999999999, 3)

        # Groupe exclusif : Non assujetti / Exonéré / Suspension
        self._grp_statut_tva = QButtonGroup(self)
        self._grp_statut_tva.setExclusive(True)

        self._rb_non_assujetti = QRadioButton("Non assujetti")
        self._rb_non_assujetti.setChecked(True)
        self._rb_non_assujetti.setToolTip(
            "Fournisseur non assujetti à la TVA (achat à 0%)\n"
            "→ totalisé dans les achats fournisseurs non assujettis (info. complémentaire page 6)"
        )
        self._rb_exonere = QRadioButton("Exonéré")
        self._chk_exonere = self._rb_exonere  # Alias rétro-compatible QCheckBox -> QRadioButton
        self._rb_exonere.setToolTip(
            "Achat exonéré de TVA (0%)\n"
            "→ totalisé dans les achats exonérés (info. complémentaire page 6)"
        )
        self._rb_suspension = QRadioButton("Suspension")
        self._rb_suspension.setToolTip(
            "Achat en suspension de TVA (0%)\n"
            "→ totalisé dans les achats en suspension (info. complémentaire page 6)"
        )
        self._grp_statut_tva.addButton(self._rb_non_assujetti, 0)
        self._grp_statut_tva.addButton(self._rb_exonere,       1)
        self._grp_statut_tva.addButton(self._rb_suspension,    2)

        self._base_7_spin  = self._make_spin(0, 999999999, 3)
        self._base_13_spin = self._make_spin(0, 999999999, 3)
        self._base_19_spin = self._make_spin(0, 999999999, 3)

        self._tva_7_lbl  = self._make_result_label()
        self._tva_13_lbl = self._make_result_label()
        self._tva_19_lbl = self._make_result_label()

        self._chk_tva_7_nd  = QCheckBox()
        self._chk_tva_7_nd.setToolTip("TVA 7% non déductible\n→ exclue du total TVA récupérable")
        self._chk_tva_13_nd = QCheckBox()
        self._chk_tva_13_nd.setToolTip("TVA 13% non déductible\n→ exclue du total TVA récupérable")
        self._chk_tva_19_nd = QCheckBox()
        self._chk_tva_19_nd.setToolTip("TVA 19% non déductible\n→ exclue du total TVA récupérable")

        rows = [
            ("0%  (Exo/Sus)", self._base_0_spin,  None,             None),
            ("7%",            self._base_7_spin,  self._tva_7_lbl,  self._chk_tva_7_nd),
            ("13%",           self._base_13_spin, self._tva_13_lbl, self._chk_tva_13_nd),
            ("19%",           self._base_19_spin, self._tva_19_lbl, self._chk_tva_19_nd),
        ]
        nd_label = QLabel("N.Déd.")
        nd_label.setToolTip("TVA non déductible")
        taux_grid.addWidget(nd_label, 0, 3, alignment=Qt.AlignmentFlag.AlignCenter)

        for r, (label, spin, tva_lbl, chk_nd) in enumerate(rows, start=1):
            taux_grid.addWidget(QLabel(label), r, 0,
                                alignment=Qt.AlignmentFlag.AlignRight)
            taux_grid.addWidget(spin, r, 1)
            if tva_lbl:
                taux_grid.addWidget(tva_lbl, r, 2)
            elif r == 1:
                _box = QWidget()
                _hbl = QHBoxLayout(_box)
                _hbl.setContentsMargins(0, 0, 0, 0)
                _hbl.setSpacing(6)
                _hbl.addWidget(self._rb_non_assujetti)
                _hbl.addWidget(self._rb_exonere)
                _hbl.addWidget(self._rb_suspension)
                taux_grid.addWidget(_box, r, 2)
            else:
                taux_grid.addWidget(QLabel("—"), r, 2,
                                    alignment=Qt.AlignmentFlag.AlignCenter)
            if chk_nd:
                taux_grid.addWidget(chk_nd, r, 3,
                                    alignment=Qt.AlignmentFlag.AlignCenter)
            elif r == 1:
                taux_grid.addWidget(QLabel(""), r, 3)
            spin.valueChanged.connect(self._recalc)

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
            btn_calc.clicked.connect(lambda checked, s=spin: self._open_calc(s))
            taux_grid.addWidget(btn_calc, r, 4,
                                alignment=Qt.AlignmentFlag.AlignCenter)

        taux_layout.addLayout(taux_grid)
        taux_layout.addStretch()
        self._tabs.addTab(taux_widget, "Taux")

        # ── Onglet Règlement (Sprint 2 — #4, avec prise en compte RS) ─────
        regl_widget = QWidget()
        regl_layout = QFormLayout(regl_widget)
        regl_layout.setContentsMargins(16, 14, 16, 14)
        regl_layout.setSpacing(10)

        self._chk_force_rs_under_1000 = QCheckBox("Déduire la RS même si le montant TTC est inférieur à 1 000 DT")
        self._chk_force_rs_under_1000.setToolTip(
            "Permet d'appliquer la retenue à la source sur une facture < 1 000 DT TTC\n"
            "(ex. : honoraires, acompte, ou factures regroupées dépassant 1 000 DT)."
        )
        self._chk_force_rs_under_1000.toggled.connect(self._on_force_rs_under_1000_toggled)
        regl_layout.addRow("Option RS :", self._chk_force_rs_under_1000)

        rs_row = QHBoxLayout()
        self._lbl_regl_rs = QLabel("0.000 D (Aucune RS)")
        self._lbl_regl_rs.setWordWrap(True)
        self._lbl_regl_rs.setStyleSheet("color: #D97706; font-weight: 600;")
        rs_row.addWidget(self._lbl_regl_rs, stretch=1)
        self._btn_declarer_rs = QPushButton("📤 Reporter dans la déclaration")
        self._btn_declarer_rs.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_declarer_rs.setToolTip(
            "Crée et lie directement le certificat de retenue à la source dans l'onglet Retenues de la déclaration."
        )
        self._btn_declarer_rs.setStyleSheet(
            "QPushButton { background: #2563EB; color: white; border: none; "
            "border-radius: 5px; padding: 4px 10px; font-weight: 600; font-size: 8.5pt; }"
            "QPushButton:hover { background: #1D4ED8; }"
            "QPushButton:disabled { background: #94A3B8; color: #F1F5F9; }"
        )
        self._btn_declarer_rs.clicked.connect(self._declarer_rs_dans_declaration)
        rs_row.addWidget(self._btn_declarer_rs)
        regl_layout.addRow("Retenue à la source :", rs_row)

        self._lbl_regl_rapprochement = QLabel("❌ Non rapprochée")
        self._lbl_regl_rapprochement.setWordWrap(True)
        self._lbl_regl_rapprochement.setStyleSheet(f"color: {COLORS['text_secondary']}; font-weight: 600;")
        regl_layout.addRow("Rapprochement RS / TEJ :", self._lbl_regl_rapprochement)

        self._lbl_regl_net = QLabel("0.000 D")
        self._lbl_regl_net.setStyleSheet("color: #059669; font-weight: 700; font-size: 11pt;")
        regl_layout.addRow("Net à payer (TTC − RS) :", self._lbl_regl_net)

        self._chk_reglee = QCheckBox("Facture entièrement réglée (remplit le montant payé = Net à payer)")
        self._chk_reglee.toggled.connect(self._on_reglee_toggled)
        regl_layout.addRow("Statut :", self._chk_reglee)

        self._montant_paye_spin = self._make_spin(0, 999_999_999, 3)
        self._montant_paye_spin.valueChanged.connect(self._mark_dirty)
        regl_layout.addRow("Montant payé (D) :", self._montant_paye_spin)

        self._mode_paiement_combo = QComboBox()
        self._mode_paiement_combo.wheelEvent = lambda e: e.ignore()
        self._mode_paiement_combo.addItem("— Non défini —", userData=None)
        for mp in ("Espèces", "Chèque", "Virement", "Traite", "Carte"):
            self._mode_paiement_combo.addItem(mp, userData=mp)
        self._mode_paiement_combo.setCurrentIndex(1)  # Espèces par défaut
        self._mode_paiement_combo.currentIndexChanged.connect(self._mark_dirty)
        regl_layout.addRow("Mode paiement :", self._mode_paiement_combo)

        self._ref_paiement_edit = QLineEdit()
        self._ref_paiement_edit.setPlaceholderText("Ex : CHQ-123456, VIR-2026-04...")
        self._ref_paiement_edit.setMaxLength(100)
        self._ref_paiement_edit.textChanged.connect(self._mark_dirty)
        regl_layout.addRow("Réf. / N° chèque ou virement :", self._ref_paiement_edit)

        ech_row = QHBoxLayout()
        self._chk_has_echeance = QCheckBox("Définir")
        self._date_echeance_edit = QDateEdit()
        self._date_echeance_edit.setCalendarPopup(True)
        self._date_echeance_edit.setDisplayFormat("dd/MM/yyyy")
        self._date_echeance_edit.setDate(QDate.currentDate())
        self._date_echeance_edit.setEnabled(False)
        apply_calendar_style(self._date_echeance_edit)
        self._chk_has_echeance.toggled.connect(self._date_echeance_edit.setEnabled)
        self._chk_has_echeance.toggled.connect(self._mark_dirty)
        self._date_echeance_edit.dateChanged.connect(self._mark_dirty)
        ech_row.addWidget(self._chk_has_echeance)
        ech_row.addWidget(self._date_echeance_edit)
        ech_row.addStretch()
        regl_layout.addRow("Date échéance :", ech_row)

        pay_row = QHBoxLayout()
        self._chk_has_paiement = QCheckBox("Définir")
        self._date_paiement_edit = QDateEdit()
        self._date_paiement_edit.setCalendarPopup(True)
        self._date_paiement_edit.setDisplayFormat("dd/MM/yyyy")
        self._date_paiement_edit.setDate(QDate.currentDate())
        self._date_paiement_edit.setEnabled(False)
        apply_calendar_style(self._date_paiement_edit)
        self._chk_has_paiement.toggled.connect(self._date_paiement_edit.setEnabled)
        self._chk_has_paiement.toggled.connect(self._mark_dirty)
        self._date_paiement_edit.dateChanged.connect(self._mark_dirty)
        pay_row.addWidget(self._chk_has_paiement)
        pay_row.addWidget(self._date_paiement_edit)
        pay_row.addStretch()
        regl_layout.addRow("Date paiement :", pay_row)

        from compat_bridge import QtSignalBridge
        from permissions_manager import can_write_feature
        self._can_edit_reglements = can_write_feature(QtSignalBridge.current_user, "reglements")
        if not self._can_edit_reglements:
            lbl_ro = QLabel("🔒 Droit « Règlements & Paiements » non accordé — consultation seule.")
            lbl_ro.setStyleSheet("color:#B45309; font-weight:600; background:#FFFBEB; padding:6px 10px; border-radius:4px;")
            regl_layout.addRow(lbl_ro)
            for _rw in (
                self._chk_reglee, self._montant_paye_spin, self._mode_paiement_combo,
                self._ref_paiement_edit, self._chk_has_echeance, self._date_echeance_edit,
                self._chk_has_paiement, self._date_paiement_edit, self._btn_declarer_rs,
                self._chk_force_rs_under_1000,
            ):
                _rw.setEnabled(False)

        self._btn_print_pay = QPushButton("🖨️ Imprimer Chèque…")
        self._btn_print_pay.setStyleSheet(
            f"QPushButton {{ background:{COLORS.get('primary', '#2563EB')}; color:white; border:none; "
            "border-radius:6px; padding:6px 14px; font-weight:600; } "
            "QPushButton:disabled { background:#CBD5E1; color:#64748B; }"
        )
        self._btn_print_pay.clicked.connect(self._open_print_payment)
        self._mode_paiement_combo.currentTextChanged.connect(lambda _t: self._update_print_payment_button())
        regl_layout.addRow("Impression paiement :", self._btn_print_pay)
        self._update_print_payment_button()

        self._tabs.addTab(regl_widget, "💳 Règlement")

        # ── Bandeau de contrôles métier temps réel (non bloquant) ─────────
        from ui_components_qt import ControlBadgeBar
        self._control_bar = ControlBadgeBar(self)
        self._root_layout.addWidget(self._control_bar)
        self._fourn_display.textChanged.connect(lambda _t: self._update_control_badges())
        self._facture_no.textChanged.connect(lambda _t: self._update_control_badges())

        # ── Zone totaux ───────────────────────────────────────────────────
        totaux_box = QGroupBox("Totaux")
        totaux_grid = QGridLayout(totaux_box)
        totaux_grid.setSpacing(8)

        self._total_ht_lbl  = self._make_result_label(big=True)
        self._total_tva_lbl = self._make_result_label(big=True)
        self._total_ttc_lbl = self._make_result_label(big=True, danger=False)
        self._total_ttc_lbl.setStyleSheet(
            f"font-size: 13pt; font-weight: bold; color: {COLORS['primary']}; background: transparent;"
        )

        for col, (lbl_txt, widget) in enumerate([
            ("Total HT :",  self._total_ht_lbl),
            ("Total TVA :", self._total_tva_lbl),
            ("Total TTC :", self._total_ttc_lbl),
        ]):
            totaux_grid.addWidget(QLabel(lbl_txt), 0, col * 2,
                                  alignment=Qt.AlignmentFlag.AlignRight)
            totaux_grid.addWidget(widget, 0, col * 2 + 1)

        self._root_layout.addWidget(totaux_box)

        # ── Bandeau résumé paiement (visible dès l'ouverture de la facture) ──
        self._pay_info_frame = QFrame()
        self._pay_info_frame.setObjectName("payInfoFrame")
        pay_info_lay = QHBoxLayout(self._pay_info_frame)
        pay_info_lay.setContentsMargins(10, 6, 10, 6)
        pay_info_lay.setSpacing(8)
        self._lbl_pay_info = QLabel("⏳ Non réglée")
        self._lbl_pay_info.setWordWrap(True)
        pay_info_lay.addWidget(self._lbl_pay_info, stretch=1)
        btn_go_regl = QPushButton("💳 Règlement")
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

        # ── Barre de navigation ◄ / ► ─────────────────────────────────────
        if self._factures_list:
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

        # ── Boutons principaux ───────────────────────────────────────────
        btn_label = "💾 Enregistrer" if self.facture else "➕ Créer"
        self._root_layout.addWidget(
            self.make_button_bar(btn_label, "Annuler",
                                 self._on_save, self.reject)
        )

        # ── Suivi des modifications ──────────────────────────────────────
        self._facture_no.textChanged.connect(self._mark_dirty)
        self._date_edit.dateChanged.connect(self._mark_dirty)
        self._type_combo.currentIndexChanged.connect(self._mark_dirty)
        self._type_facture_combo.currentIndexChanged.connect(self._mark_dirty)
        self._chk_tva_7_nd.toggled.connect(self._mark_dirty)
        self._chk_tva_13_nd.toggled.connect(self._mark_dirty)
        self._chk_tva_19_nd.toggled.connect(self._mark_dirty)
        self._rb_non_assujetti.toggled.connect(self._mark_dirty)
        self._rb_exonere.toggled.connect(self._mark_dirty)
        self._rb_suspension.toggled.connect(self._mark_dirty)

        self._recalc()

    # ── Helpers widgets ──────────────────────────────────────────────────────
    @staticmethod
    def _make_spin(minimum: float, maximum: float, decimals: int) -> QDoubleSpinBox:
        from ui_components_qt import MoneySpinBox
        s = MoneySpinBox(min_val=minimum, max_val=maximum, decimals=decimals)
        s.setValue(0.0)
        s.setMinimumWidth(140)
        return s

    @staticmethod
    def _make_result_label(big: bool = False, danger: bool = False) -> QLabel:
        lbl = QLabel("0.000 D")
        lbl.setFrameShape(QFrame.Shape.StyledPanel)
        lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lbl.setMinimumWidth(120)
        if big:
            f = QFont("Segoe UI", 10, QFont.Weight.Bold)
            lbl.setFont(f)
        if danger:
            lbl.setStyleSheet("color: #dc3545; font-weight: bold; font-size: 11pt;")
        return lbl

    # ── Calcul temps réel ────────────────────────────────────────────────────
    def _open_calc(self, spin):
        try:
            from calculatrice_qt import CalculatriceDialog
            dlg = CalculatriceDialog(self, valeur_initiale=spin.value())
            if dlg.exec() == QDialog.DialogCode.Accepted:
                spin.setValue(dlg.result_value)
        except Exception as e:
            logger.error(f"Erreur ouverture calculatrice : {e}")

    @Slot()
    def _recalc(self):
        from ui_components_qt import format_tnd, to_decimal
        if not getattr(self, '_loading', False):
            self._is_dirty = True
        b0  = to_decimal(self._base_0_spin.value())
        b7  = to_decimal(self._base_7_spin.value())
        b13 = to_decimal(self._base_13_spin.value())
        b19 = to_decimal(self._base_19_spin.value())

        t7  = to_decimal(b7  * to_decimal("0.07", 2))
        t13 = to_decimal(b13 * to_decimal("0.13", 2))
        t19 = to_decimal(b19 * to_decimal("0.19", 2))

        ht  = to_decimal(b0 + b7 + b13 + b19)
        tva = to_decimal(t7 + t13 + t19)
        timbre = to_decimal(self._timbre_spin.value())
        ttc = to_decimal(ht + tva + timbre)

        self._tva_7_lbl.setText(format_tnd(t7))
        self._tva_13_lbl.setText(format_tnd(t13))
        self._tva_19_lbl.setText(format_tnd(t19))
        self._update_reglement_rs_summary(float(ttc))

        self._total_ht_lbl.setText(format_tnd(ht))
        self._total_tva_lbl.setText(format_tnd(tva))
        self._total_ttc_lbl.setText(format_tnd(ttc))
        if hasattr(self, '_chk_n1') and self._chk_n1.isChecked():
            self._update_n1_warning_text(float(ht))
        self._update_control_badges(float(ht), float(timbre), float(ttc))
        self._update_payment_info_bar(float(ttc))

    def _update_payment_info_bar(self, ttc_override: Optional[float] = None) -> None:
        """Met à jour le bandeau récapitulatif de paiement visible dès l'ouverture de la facture."""
        if not hasattr(self, "_lbl_pay_info"):
            return
        from ui_components_qt import format_tnd
        net = float(getattr(self, "_net_a_payer_val", 0.0) or 0.0)
        if net <= 0.0:
            if ttc_override is not None:
                net = ttc_override
            else:
                try:
                    net = float(self._total_ttc_lbl.text().replace(" D", "").replace(" ", "").replace(",", "."))
                except ValueError:
                    net = 0.0
        paye = self._montant_paye_spin.value() if hasattr(self, "_montant_paye_spin") else 0.0
        reste = max(0.0, round(net - paye, 3))
        reglee = (self._chk_reglee.isChecked() if hasattr(self, "_chk_reglee") else False) or (net > 0 and reste <= 0.001)

        if reglee:
            badge, bg, fg, bd = "✅ Réglée", "#ECFDF5", "#047857", "#6EE7B7"
        elif paye > 0.001:
            badge, bg, fg, bd = "🟡 Partielle", "#FFFBEB", "#B45309", "#FCD34D"
        else:
            badge, bg, fg, bd = "⏳ Non réglée", "#FEF2F2", "#B91C1C", "#FCA5A5"

        parts = [f"<b>{badge}</b>", f"Payé : <b>{format_tnd(paye)}</b>", f"Reste : <b>{format_tnd(reste)}</b>"]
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
        ht: Optional[float] = None,
        timbre: Optional[float] = None,
        ttc: Optional[float] = None,
    ) -> None:
        """Met à jour les alertes visuelles non bloquantes (encodage, timbre, N° facture, seuil RS)."""
        if not hasattr(self, "_control_bar"):
            return
        import re
        from ui_components_qt import has_corrupted_encoding

        badges: list[tuple[str, str, str]] = []
        fourn_txt = self._fourn_display.text().strip() if hasattr(self, "_fourn_display") else ""
        if has_corrupted_encoding(fourn_txt):
            badges.append((
                "warning",
                "⚠️ Encodage nom (???)",
                "Le nom du fournisseur contient « ??? » (probable problème d'encodage arabe à l'import). "
                "Vérifiez la fiche tiers avant l'export TEJ.",
            ))

        num_txt = self._facture_no.text().strip() if hasattr(self, "_facture_no") else ""
        if num_txt and re.fullmatch(r"\d{2}/\d{2}/\d{4}", num_txt):
            badges.append((
                "warning",
                "⚠️ N° facture = date",
                f"Le numéro de facture « {num_txt} » ressemble à une date — vérifiez s'il s'agit bien du numéro officiel.",
            ))

        ht_v = ht if ht is not None else float(
            self._base_0_spin.value() + self._base_7_spin.value()
            + self._base_13_spin.value() + self._base_19_spin.value()
        )
        timb_v = timbre if timbre is not None else float(self._timbre_spin.value())
        tf = self._type_facture_combo.currentData() if hasattr(self, "_type_facture_combo") else "Normal"
        ta = str(self._type_combo.currentData() or "") if hasattr(self, "_type_combo") else ""
        if ht_v > 0 and timb_v == 0.0 and tf == "Normal" and "import" not in ta.lower():
            badges.append((
                "warning",
                "⚠️ Timbre = 0,000 D",
                "Facture d'achat locale normale avec droit de timbre à 0,000 D.",
            ))

        ttc_v = ttc if ttc is not None else (ht_v + timb_v)
        if ttc_v >= 1000.0 and getattr(self, "_fourn_rs_lbl", None) and self._fourn_rs_lbl.isVisible():
            badges.append((
                "info",
                "ℹ️ Seuil RS ≥ 1 000 DT",
                "Montant TTC ≥ 1 000 DT sur un fournisseur assujetti à la Retenue à la Source.",
            ))

        self._control_bar.set_badges(badges)

    # ── Fournisseur & Autocomplétion ─────────────────────────────────────────
    def _setup_fourn_completer(self):
        """Configure l'autocomplétion sur le champ fournisseur."""
        self._fourn_model = QStandardItemModel(self)
        self._fourn_completer = QCompleter(self._fourn_model, self)
        self._fourn_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._fourn_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self._fourn_completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)

        popup = self._fourn_completer.popup()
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

        self._fourn_display.setCompleter(self._fourn_completer)
        act_sig: Any = self._fourn_completer.activated
        act_sig[QModelIndex].connect(self._on_fourn_completer_activated)
        self._fourn_display.textEdited.connect(self._on_fourn_text_edited)
        self._fourn_display.returnPressed.connect(self._on_fourn_return_pressed)

        self._refresh_fourn_completer()

    def _refresh_fourn_completer(self):
        """Recharge les tiers fournisseurs depuis la base de données."""
        if not hasattr(self, '_fourn_model'):
            return
        self._fourn_model.clear()
        try:
            from models import Tiers, TypeTiers, Societe, tiers_role_filter
            from sqlalchemy import or_
            with self._db_readonly_session() as session:
                q = session.query(Tiers)
                q = q.filter(tiers_role_filter(TypeTiers.FOURNISSEUR))
                if self._societe_id is not None:
                    q = q.filter(or_(
                        Tiers.societe_id == self._societe_id,
                        Tiers.societe_id == None,
                        Tiers.societes_associees.any(Societe.id == self._societe_id)
                    ))
                tiers_list = q.order_by(Tiers.nom).all()

                # On extrait tout de suite les valeurs scalaires nécessaires :
                # aucune référence ORM n'est conservée au-delà du `with`.
                for t in tiers_list:
                    label = t.nom or ""
                    if t.identifiant_fiscal:
                        label += f" (IF: {t.identifiant_fiscal})"
                    elif t.cin:
                        label += f" (CIN: {t.cin})"
                    item = QStandardItem(label)
                    item.setData(t.id, Qt.ItemDataRole.UserRole)
                    item.setData(t.nom, Qt.ItemDataRole.UserRole + 1)
                    self._fourn_model.appendRow(item)
        except Exception as e:
            logger.debug(f"Erreur chargement auto-complétion fournisseurs: {e}")

    @Slot(QModelIndex)
    def _on_fourn_completer_activated(self, index: QModelIndex):
        tiers_id = index.data(Qt.ItemDataRole.UserRole)
        if tiers_id:
            # Option 3 : on mémorise l'ID puis on recharge frais
            self._fournisseur_tiers_id = tiers_id
            tiers = self._get_fournisseur_frais()
            if tiers:
                self._set_fourn_display(tiers)
            else:
                self._fournisseur_tiers_id = None

    @Slot(str)
    def _on_fourn_text_edited(self, text: str):
        # Option 3 : on recharge frais pour lire nom / IF sans risque de détachement
        tiers = self._get_fournisseur_frais()
        if not tiers:
            return
        nom_actuel = tiers.nom or ""
        info_actuelle = nom_actuel
        if getattr(tiers, 'identifiant_fiscal', None):
            info_actuelle += f" (IF: {tiers.identifiant_fiscal})"
        if text != nom_actuel and text != info_actuelle:
            self._fournisseur_tiers = None
            self._fournisseur_tiers_id = None
            if hasattr(self, '_btn_edit_fourn'):
                self._btn_edit_fourn.setEnabled(False)
            if hasattr(self, '_fourn_rs_lbl'):
                self._fourn_rs_lbl.setVisible(False)

    @Slot()
    def _on_fourn_return_pressed(self):
        self._check_or_prompt_fournisseur()

    def _check_or_prompt_fournisseur(self) -> bool:
        """
        Vérifie si le fournisseur saisi existe. S'il existe, l'associe.
        Sinon, propose à l'utilisateur de choisir entre créer un nouveau tiers et non.
        """
        raw_text = self._fourn_display.text().strip()
        if not raw_text:
            return False

        # Option 3 : on recharge frais pour lire nom
        tiers = self._get_fournisseur_frais()
        if tiers:
            nom = tiers.nom or ""
            if raw_text == nom or raw_text.startswith(nom):
                return True

        search_nom = raw_text.split(" (IF:")[0].split(" (CIN:")[0].strip()
        if not search_nom:
            return False

        try:
            from models import Tiers, TypeTiers, Societe, tiers_role_filter
            from sqlalchemy import or_, func
            with self._db_readonly_session() as session:
                q = session.query(Tiers).filter(
                    or_(
                        Tiers.societe_id == self._societe_id,
                        Tiers.societe_id == None,
                        Tiers.societes_associees.any(Societe.id == self._societe_id)
                    ),
                    func.lower(Tiers.nom) == search_nom.lower(),
                    tiers_role_filter(TypeTiers.FOURNISSEUR)
                )
                matching = q.first()
                if matching:
                    # On mémorise l'ID et on recharge frais (par cohérence d'option 3)
                    self._fournisseur_tiers_id = matching.id
                    fresh = self._get_fournisseur_frais()
                    if fresh:
                        self._set_fourn_display(fresh)
                    else:
                        self._fournisseur_tiers_id = None
                    return True
        except Exception as e:
            logger.error(f"Erreur recherche fournisseur auto: {e}")

        if hasattr(self, '_last_prompted_fourn') and self._last_prompted_fourn == raw_text:
            return False

        self._last_prompted_fourn = raw_text
        res = QMessageBox.question(
            self,
            "Fournisseur non trouvé",
            f"Le fournisseur « {search_nom} » n'existe pas dans la base de données.\n\n"
            "Voulez-vous créer une fiche pour ce tiers ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes
        )

        if res == QMessageBox.StandardButton.Yes:
            self._create_fournisseur(default_nom=search_nom)
            return self._fournisseur_tiers_id is not None

        return False

    def _choose_fournisseur(self):
        try:
            from models import TypeTiers
            from tiers_dialogs_qt import TiersSearchDialogQt
            dlg = TiersSearchDialogQt(self, self.db_manager,
                                      type_tiers=TypeTiers.FOURNISSEUR,
                                      title="Rechercher un fournisseur",
                                      societe_id=self._societe_id)
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_tiers:
                # Option 3 : on mémorise l'ID puis on recharge frais
                sel_id = getattr(dlg.selected_tiers, 'id', None)
                if sel_id:
                    self._fournisseur_tiers_id = sel_id
                    fresh = self._get_fournisseur_frais()
                    if fresh:
                        self._set_fourn_display(fresh)
                    else:
                        self._fournisseur_tiers_id = None
                        self.show_info("Impossible de recharger le tiers sélectionné.")
                        return
                self._refresh_fourn_completer()
        except Exception as e:
            logger.warning(f"TiersSearchDialogQt: {e}")
            self.show_info("Saisissez le nom du fournisseur directement.")

    def _create_fournisseur(self, default_nom: str = ""):
        try:
            from models import TypeTiers
            from tiers_dialogs_qt import TiersCreateDialogQt
            nom_init = default_nom or self._fourn_display.text().strip()
            if " (IF:" in nom_init:
                nom_init = nom_init.split(" (IF:")[0].strip()
            if " (CIN:" in nom_init:
                nom_init = nom_init.split(" (CIN:")[0].strip()
            dlg = TiersCreateDialogQt(self, self.db_manager,
                                      type_tiers=TypeTiers.FOURNISSEUR,
                                      title="Nouveau fournisseur",
                                      societe_id=self._societe_id,
                                      default_nom=nom_init)
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.created_tiers:
                # Option 3 : on mémorise l'ID puis on recharge frais
                new_id = getattr(dlg.created_tiers, 'id', None)
                if new_id:
                    self._fournisseur_tiers_id = new_id
                    fresh = self._get_fournisseur_frais()
                    if fresh:
                        self._set_fourn_display(fresh)
                    else:
                        self._fournisseur_tiers_id = None
                        return
                self._refresh_fourn_completer()
        except Exception as e:
            logger.warning(f"TiersCreateDialogQt: {e}")
            self.show_info("Saisissez le nom du fournisseur directement.")

    def _edit_fournisseur(self):
        # Option 3 : on lit l'ID depuis l'attribut scalaire, pas depuis l'objet ORM
        tiers_id = getattr(self, '_fournisseur_tiers_id', None)
        if not tiers_id:
            return
        try:
            from models import TypeTiers
            from tiers_dialogs_qt import TiersCreateDialogQt
            dlg = TiersCreateDialogQt(self, self.db_manager,
                                      type_tiers=TypeTiers.FOURNISSEUR,
                                      title="Modifier le fournisseur",
                                      tiers_id=tiers_id,
                                      societe_id=self._societe_id)
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.created_tiers:
                # On recharge frais pour être sûr
                self._fournisseur_tiers_id = getattr(dlg.created_tiers, 'id', tiers_id)
                fresh = self._get_fournisseur_frais()
                if fresh:
                    self._set_fourn_display(fresh)
                self._refresh_fourn_completer()
        except Exception as e:
            logger.warning(f"TiersCreateDialogQt (edit): {e}")

    def _set_fourn_display(self, tiers):
        """
        Renseigne l'affichage du fournisseur à partir d'un objet tiers
        (qui peut être détaché — ses attributs scalaires restent lisibles).

        Option 3 : on ne conserve PAS cet objet comme source de vérité ;
        seul self._fournisseur_tiers_id compte. `_get_fournisseur_frais()`
        rechargera l'objet à la demande.
        """
        # On mémorise l'ID (source de vérité)
        tiers_id = getattr(tiers, 'id', None)
        if tiers_id is not None:
            self._fournisseur_tiers_id = tiers_id

        self._fournisseur_tiers = tiers  # cache éphémère uniquement pour l'affichage

        # Lecture des attributs scalaires — sûre car la session n'a pas commité
        nom  = getattr(tiers, 'nom', '') or ''
        info = nom
        if getattr(tiers, 'identifiant_fiscal', None):
            info += f" (IF: {tiers.identifiant_fiscal})"
        self._fourn_display.setText(info)
        self._fourn_display.setCursorPosition(0)
        self._fourn_display.setToolTip(info)
        self._last_prompted_fourn = info
        if hasattr(self, '_btn_edit_fourn'):
            self._btn_edit_fourn.setEnabled(True)

        # Info RS
        if hasattr(self, '_fourn_rs_lbl'):
            if getattr(tiers, 'rs_applicable', False) and getattr(tiers, 'rs_defaut_taux', None) is not None:
                raw_rt = float(tiers.rs_defaut_taux)
                taux_pct = raw_rt if (raw_rt > 1.0 if getattr(tiers, 'rs_defaut_code', None) == 34 else raw_rt >= 0.5) else (raw_rt * 100.0)
                code_txt = f" (Case {tiers.rs_defaut_code})" if getattr(tiers, 'rs_defaut_code', None) else ""
                self._fourn_rs_lbl.setText(f"ℹ️ Fournisseur assujetti RS : {taux_pct:.1f}%{code_txt}")
                self._fourn_rs_lbl.setVisible(True)
            elif getattr(tiers, 'rs_applicable', False):
                self._fourn_rs_lbl.setText("ℹ️ Fournisseur assujetti à la Retenue à la Source")
                self._fourn_rs_lbl.setVisible(True)
            else:
                self._fourn_rs_lbl.setText("")
                self._fourn_rs_lbl.setVisible(False)

        # Appliquer type d'achat par défaut du fournisseur (ex : Frais généraux pour STEG / Télécom…)
        ta_def = getattr(tiers, 'type_achat_defaut', None)
        if ta_def and hasattr(self, '_type_combo') and not getattr(self, '_loading', False):
            idx_ta = self._type_combo.findData(ta_def)
            if idx_ta >= 0:
                self._type_combo.setCurrentIndex(idx_ta)

        # Appliquer TVA par défaut
        taux_def = getattr(tiers, 'tva_defaut_taux', None)
        regime_def = getattr(tiers, 'tva_defaut_regime', None)
        if taux_def is not None:
            if taux_def == 0.0:
                if regime_def == 'non_assujetti' and hasattr(self, '_rb_non_assujetti'):
                    self._rb_non_assujetti.setChecked(True)
                elif regime_def == 'exonere' and hasattr(self, '_rb_exonere'):
                    self._rb_exonere.setChecked(True)
                elif regime_def == 'suspension' and hasattr(self, '_rb_suspension'):
                    self._rb_suspension.setChecked(True)
            elif taux_def in (7.0, 13.0, 19.0):
                is_nd = (regime_def == 'non_deductible')
                if taux_def == 7.0 and hasattr(self, '_chk_tva_7_nd'):
                    self._chk_tva_7_nd.setChecked(is_nd)
                elif taux_def == 13.0 and hasattr(self, '_chk_tva_13_nd'):
                    self._chk_tva_13_nd.setChecked(is_nd)
                elif taux_def == 19.0 and hasattr(self, '_chk_tva_19_nd'):
                    self._chk_tva_19_nd.setChecked(is_nd)

        if not getattr(self, '_loading', False):
            self._is_dirty = True

    # ── Navigation ◄ / ► ─────────────────────────────────────────────────────
    def _update_nav_buttons(self):
        """Met à jour le compteur et l'état des boutons de navigation."""
        total = len(self._factures_list)
        if total == 0:
            return
        self._nav_lbl.setText(f"{self._current_index + 1} / {total}")
        self._btn_prev.setEnabled(self._current_index > 0)
        self._btn_next.setEnabled(self._current_index < total - 1)

    @staticmethod
    def compute_rs_quote_part(rd_montant: float, facture_ttc: float, group_ttc_list: list[float]) -> float:
        """Calcule la quote-part proportionnelle de RS d'une facture lorsque N factures
        partagent un même certificat RetenueDetail groupé."""
        if len(group_ttc_list) <= 1:
            return round(float(rd_montant or 0.0), 3)
        sum_ttc = sum(abs(float(x or 0.0)) for x in group_ttc_list)
        if sum_ttc <= 0.0:
            return round(float(rd_montant or 0.0) / len(group_ttc_list), 3)
        return round(float(rd_montant or 0.0) * (abs(float(facture_ttc or 0.0)) / sum_ttc), 3)

    def _compute_rs_and_net(self, ttc_val: float) -> tuple[float, float, str]:
        """Calcule (montant_rs, net_a_payer, libelle_rs) pour le règlement de la facture d'achat.
        Priorité 1 : certificat RetenueDetail lié en base (`retenue_detail_id`),
                     avec quote-part proportionnelle si plusieurs factures partagent le certificat.
        Priorité 2 : estimation depuis le taux RS par défaut du fournisseur (si applicable).
        """
        if hasattr(self, "_type_facture_combo") and self._type_facture_combo.currentData() == "Avoir":
            return (0.0, round(ttc_val, 3), "Aucune RS (Avoir)")

        rs_montant = 0.0
        rs_info = "Aucune RS"

        # 1. Certificat RS déjà lié en base (individuel ou groupé N factures -> 1 certificat)
        f_obj = getattr(self, "facture", None)
        rd_id = getattr(f_obj, "retenue_detail_id", None) if f_obj is not None else None
        if rd_id:
            try:
                from models import RetenueDetail, FactureAchat
                with self._db_readonly_session() as s:
                    rd = s.query(RetenueDetail).filter_by(id=rd_id).first()
                    if rd is not None:
                        linked = s.query(FactureAchat.total_ttc).filter_by(retenue_detail_id=rd_id).all()
                        ttc_list = [float(r[0] or 0.0) for r in linked]
                        rs_montant = self.compute_rs_quote_part(
                            float(rd.montant_retenue or 0.0), ttc_val, ttc_list
                        )
                        taux_raw = float(rd.taux_retenue or 0.0)
                        taux_pct = taux_raw if taux_raw >= 0.4 else taux_raw * 100.0
                        if len(ttc_list) > 1:
                            rs_info = f"Certificat RS groupé ({len(ttc_list)} fact. · {taux_pct:.2f}%)"
                        else:
                            rs_info = f"Certificat RS lié ({taux_pct:.2f}%)"
            except Exception:
                pass

        # 2. Fallback : estimation depuis la fiche fournisseur (ou taux standard si forcé < 1000 DT)
        # Note fiscale tunisienne : le droit de timbre fiscal n'entre PAS dans la base RS
        # (Assiette RS = Total TTC - Timbre = HT + TVA ; Net à payer = Total TTC - RS).
        timbre_val = float(self._timbre_spin.value()) if hasattr(self, "_timbre_spin") else 0.0
        base_rs = round(max(0.0, ttc_val - timbre_val), 3)
        force_under_1000 = (
            hasattr(self, "_chk_force_rs_under_1000") and self._chk_force_rs_under_1000.isChecked()
        )
        if rs_montant <= 0.0 and base_rs > 0.0:
            try:
                tiers = self._get_fournisseur_frais()
                taux_dec = 0.0
                if tiers is not None and (getattr(tiers, "rs_applicable", False) or force_under_1000):
                    taux_raw = float(getattr(tiers, "rs_defaut_taux", 0.0) or 0.0)
                    if taux_raw > 0.0:
                        taux_dec = taux_raw / 100.0 if taux_raw >= 0.4 else taux_raw
                if taux_dec > 0.0:
                    # Seuil légal 1000 DT pour taux < 5%, sauf si forcé par l'utilisateur
                    if force_under_1000 or ttc_val >= 1000.0 or taux_dec >= 0.05:
                        rs_montant = round(base_rs * taux_dec, 3)
                        suffix = " — forcée < 1000 DT" if (force_under_1000 and ttc_val < 1000.0) else ""
                        rs_info = f"Estimée fournisseur ({taux_dec * 100:.2f}% hors timbre{suffix})"
                elif force_under_1000:
                    # Aucun taux configuré sur le fournisseur : taux standard 1.0% par défaut
                    taux_dec = 0.01
                    rs_montant = round(base_rs * taux_dec, 3)
                    rs_info = "Forcée < 1000 DT (1.00% hors timbre)"
            except Exception:
                pass

        net_a_payer = round(max(0.0, ttc_val - rs_montant), 3)
        return (rs_montant, net_a_payer, rs_info)

    def _on_force_rs_under_1000_toggled(self, checked: bool):
        """Recalcule la RS et le Net à payer lorsqu'on active/désactive la déduction RS < 1000 DT."""
        try:
            ttc_val = float(self._total_ttc_lbl.text().replace(" D", "").replace(" ", "").replace(",", "."))
        except ValueError:
            ttc_val = 0.0
        self._update_reglement_rs_summary(ttc_val)
        if not getattr(self, "_loading", False) and hasattr(self, "_chk_reglee") and self._chk_reglee.isChecked():
            _rs_m, net_a_payer, _info = self._compute_rs_and_net(ttc_val)
            self._montant_paye_spin.setValue(net_a_payer)
            self._mark_dirty()

    def _update_reglement_rs_summary(self, ttc_val: float):
        """Met à jour l'affichage RS et Net à payer dans l'onglet Règlement."""
        if not hasattr(self, "_lbl_regl_rs") or not hasattr(self, "_lbl_regl_net"):
            return
        rs_montant, net_a_payer, rs_info = self._compute_rs_and_net(ttc_val)
        self._net_a_payer_val = net_a_payer
        self._lbl_regl_rs.setText(f"- {rs_montant:,.3f} D  ({rs_info})".replace(",", " "))
        self._lbl_regl_net.setText(f"{net_a_payer:,.3f} D".replace(",", " "))
        if hasattr(self, "_btn_declarer_rs"):
            f_obj = getattr(self, "facture", None)
            has_id = bool(f_obj is not None and getattr(f_obj, "id", None))
            rd_id = getattr(f_obj, "retenue_detail_id", None) if f_obj is not None else None
            already_linked = bool(rd_id)
            if already_linked:
                self._btn_declarer_rs.setText("✅ RS déclarée")
                self._btn_declarer_rs.setEnabled(False)
            else:
                self._btn_declarer_rs.setText("📤 Reporter dans la déclaration")
                self._btn_declarer_rs.setEnabled(has_id and rs_montant > 0.0)

        # Mise à jour de l'état de rapprochement RS / TEJ
        if hasattr(self, "_lbl_regl_rapprochement"):
            self._update_reglement_rapprochement_label()

    def _update_reglement_rapprochement_label(self) -> None:
        """Affiche clairement si la facture est rapprochée RS/TEJ et si la RS est déposée (N° confirmation)."""
        f_obj = getattr(self, "facture", None)
        rd_id = getattr(f_obj, "retenue_detail_id", None) if f_obj is not None else None
        is_rapp = bool(getattr(f_obj, "is_rapproche_tej", False)) if f_obj is not None else False
        if not rd_id and not is_rapp:
            self._lbl_regl_rapprochement.setText("❌ Non rapprochée (RS non encore déduite du solde fournisseur)")
            self._lbl_regl_rapprochement.setStyleSheet(f"color: {COLORS['text_secondary']}; font-weight: 600;")
            return

        tej_conf = ""
        grp_cnt = 1
        rd_montant = 0.0
        rd = None
        try:
            from models import FactureAchat, RetenueDetail, TejSubmissionLog
            with self._db_readonly_session() as s:
                decl_id_check = getattr(f_obj, "rapprochement_decl_id", None) or getattr(f_obj, "declaration_id", None)
                if rd_id:
                    rd = s.query(RetenueDetail).filter_by(id=rd_id).first()
                    if rd is not None:
                        rd_montant = float(rd.montant_retenue or 0.0)
                        decl_id_check = rd.declaration_id or decl_id_check
                    grp_cnt = s.query(FactureAchat).filter_by(retenue_detail_id=rd_id).count()
                if decl_id_check:
                    logs = s.query(TejSubmissionLog).filter_by(declaration_id=decl_id_check).all()
                    for lg in logs:
                        st = (getattr(lg, "statut", "") or "").strip()
                        cn = (getattr(lg, "confirmation_num", "") or "").strip()
                        if st in ("Déposé sur TEJ", "Confirmé") and cn:
                            tej_conf = cn
                            break
                if not tej_conf and rd is not None:
                    tej_conf = (getattr(rd, "ref_tej", None) or "").strip()
        except Exception:
            pass

        grp_txt = f" · certificat groupé ({grp_cnt} factures, déclaré : {rd_montant:,.3f} D)".replace(",", " ") if grp_cnt > 1 else ""
        if tej_conf:
            self._lbl_regl_rapprochement.setText(
                f"✅ Rapprochée · Déposée TEJ (N° {tej_conf}{grp_txt}) — déduite du solde fournisseur"
            )
            self._lbl_regl_rapprochement.setStyleSheet("color: #059669; font-weight: 700;")
        else:
            self._lbl_regl_rapprochement.setText(
                f"🔗 Rapprochée (certificat lié{grp_txt}) · En attente dépôt TEJ + N° confirmation"
            )
            self._lbl_regl_rapprochement.setStyleSheet("color: #D97706; font-weight: 600;")

    def _declarer_rs_dans_declaration(self):
        """Crée et lie directement un certificat RetenueDetail dans la déclaration courante
        depuis la RS calculée dans l'onglet Règlement."""
        from msgbox_qt import styled_info, styled_warning, styled_critical
        f_obj = getattr(self, "facture", None)
        if f_obj is None or not getattr(f_obj, "id", None):
            styled_warning(self, "Attention", "Veuillez d'abord enregistrer la facture avant de reporter la RS.")
            return
        if getattr(f_obj, "retenue_detail_id", None):
            styled_info(self, "Information", "Cette facture est déjà liée à un certificat RS déclaré.")
            return
        if (getattr(f_obj, "type_facture", "Normal") or "").strip().lower().startswith("avoir"):
            styled_warning(self, "Attention", "Une facture d'avoir ne génère pas de retenue à la source.")
            return
        try:
            ttc_val = float(self._total_ttc_lbl.text().replace(" D", "").replace(" ", "").replace(",", "."))
        except ValueError:
            ttc_val = float(getattr(f_obj, "total_ttc", 0.0) or 0.0)
        timbre_val = (
            float(self._timbre_spin.value())
            if hasattr(self, "_timbre_spin")
            else float(getattr(f_obj, "timbre", 0.0) or 0.0)
        )
        base_rs = round(max(0.0, ttc_val - timbre_val), 3)
        rs_montant, _net, _info = self._compute_rs_and_net(ttc_val)
        if rs_montant <= 0.0 or base_rs <= 0.0:
            styled_warning(self, "Attention", "Aucun montant de retenue à la source à reporter.")
            return

        taux_dec = round(rs_montant / base_rs, 4)
        tiers = self._get_fournisseur_frais()
        from export_tej import _infer_purchase_code_for_taux
        raw_code_t = getattr(tiers, "rs_defaut_code", None) if tiers is not None else None
        code_rs = _infer_purchase_code_for_taux(
            taux_dec, int(raw_code_t) if raw_code_t is not None else None, allow_loyer=False
        )
        nom_ben = (
            getattr(tiers, "nom", None)
            or getattr(f_obj, "fournisseur", None)
            or "Fournisseur"
        )
        if_ben = getattr(tiers, "identifiant_fiscal", None) if tiers is not None else None
        cin_ben = getattr(tiers, "cin", None) if tiers is not None else None
        tiers_id = getattr(tiers, "id", None) if tiers is not None else getattr(f_obj, "fournisseur_tiers_id", None)

        try:
            from models import DeclarationMensuelle, FactureAchat, RetenueSource, RetenueDetail, StatutDeclaration
            from constants import CODES_RETENUES
            intitule_map = CODES_RETENUES
            decl_id = getattr(f_obj, "declaration_id", None) or getattr(self, "declaration_id", None)
            if not decl_id:
                styled_warning(self, "Attention", "Déclaration introuvable pour cette facture.")
                return

            with self._db_session() as session:
                dm_obj = session.get(DeclarationMensuelle, decl_id)
                if dm_obj is not None and dm_obj.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
                    styled_warning(
                        self, "Déclaration verrouillée",
                        f"Impossible de reporter la RS : la déclaration est {dm_obj.statut.value}."
                    )
                    return
                intitule_rs = intitule_map.get(code_rs, f"Retenue à la source (Code {code_rs})")
                rs_row = session.query(RetenueSource).filter_by(declaration_id=decl_id, code=code_rs).first()
                if rs_row is None:
                    rs_row = RetenueSource(
                        declaration_id=decl_id,
                        code=code_rs,
                        intitule=intitule_rs,
                        assiette=0.0,
                        taux=taux_dec,
                        montant=0.0,
                    )
                    session.add(rs_row)
                    session.flush()

                dt_fac = getattr(f_obj, "date_facture", None)
                dt_pay = getattr(f_obj, "date_paiement", None)
                dt_crea_str = dt_fac.strftime("%d/%m/%Y") if hasattr(dt_fac, "strftime") else None
                dt_pay_str = dt_pay.strftime("%d/%m/%Y") if hasattr(dt_pay, "strftime") else dt_crea_str
                det = RetenueDetail(
                    retenue_id=rs_row.id,
                    declaration_id=decl_id,
                    tiers_id=tiers_id,
                    facture_achat_id=f_obj.id,
                    nom_beneficiaire=nom_ben,
                    identifiant_fiscal_beneficiaire=if_ben,
                    cin_beneficiaire=cin_ben,
                    num_cert=getattr(f_obj, "facture_numero", None),
                    code_retenue=code_rs,
                    intitule_retenue=intitule_rs,
                    date_creation=dt_crea_str,
                    date_paiement=dt_pay_str,
                    mois=getattr(dm_obj, "mois", None) if dm_obj is not None else None,
                    base_retenue=base_rs,
                    taux_retenue=taux_dec,
                    montant_retenue=round(rs_montant, 3),
                    statut_tej="Actif",
                )
                session.add(det)
                session.flush()

                fa_db = session.get(FactureAchat, f_obj.id)
                if fa_db is not None:
                    fa_db.retenue_detail_id = det.id
                    fa_db.is_rapproche_tej = True
                    fa_db.rapprochement_decl_id = decl_id

                # Recalculer le total de la rubrique RetenueSource et de la déclaration (hors Annulé)
                all_dets = [
                    d for d in session.query(RetenueDetail).filter_by(retenue_id=rs_row.id).all()
                    if (getattr(d, "statut_tej", "Actif") or "Actif") != "Annulé"
                ]
                rs_row.assiette = round(sum(float(d.base_retenue or 0.0) for d in all_dets), 3)
                rs_row.montant = round(sum(float(d.montant_retenue or 0.0) for d in all_dets), 3)
                if dm_obj is not None:
                    dm_obj.calculate_total()
                det_id_created = det.id

            f_obj.retenue_detail_id = det_id_created
            self._update_reglement_rs_summary(ttc_val)
            styled_info(
                self,
                "RS déclarée ✅",
                f"Certificat RS reporté dans la déclaration (Code {code_rs}) :\n"
                f"• Fournisseur : {nom_ben}\n"
                f"• Base (hors timbre) : {base_rs:,.3f} D | RS ({taux_dec * 100:.2f}%) : {rs_montant:,.3f} D",
            )
        except Exception as e:
            logger.error(f"_declarer_rs_dans_declaration: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    def _on_reglee_toggled(self, checked: bool):
        """Pré-remplit le montant payé (= Net à payer TTC - RS) et la date de paiement quand on coche 'Facture réglée'."""
        if getattr(self, '_loading', False):
            return
        if checked:
            try:
                ttc_val = float(self._total_ttc_lbl.text().replace(" D", "").replace(" ", "").replace(",", "."))
            except ValueError:
                ttc_val = 0.0
            _rs_m, net_a_payer, _info = self._compute_rs_and_net(ttc_val)
            self._montant_paye_spin.setValue(net_a_payer)
            if not self._chk_has_paiement.isChecked():
                self._chk_has_paiement.setChecked(True)
                self._date_paiement_edit.setDate(QDate.currentDate())
        else:
            self._montant_paye_spin.setValue(0.0)
        self._mark_dirty()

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
                self._base_0_spin.value() + self._base_7_spin.value()
                + self._base_13_spin.value() + self._base_19_spin.value(), 3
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
        self._mark_dirty()

    def _mark_dirty(self):
        """Marque le formulaire comme modifié si hors chargement."""
        if not getattr(self, '_loading', False):
            self._is_dirty = True

    def _navigate(self, direction: int):
        """Navigue vers la facture précédente (-1) ou suivante (+1)."""
        new_index = self._current_index + direction
        if not (0 <= new_index < len(self._factures_list)):
            return

        if getattr(self, '_is_dirty', False):
            box = QMessageBox(self)
            box.setWindowTitle("Modifications en attente")
            box.setText("Des modifications n'ont pas été enregistrées.\nVoulez-vous les enregistrer avant de continuer ?")
            btn_save   = box.addButton("Enregistrer", QMessageBox.ButtonRole.AcceptRole)
            btn_ignore = box.addButton("Ignorer",     QMessageBox.ButtonRole.DestructiveRole)
            btn_cancel = box.addButton("Annuler",     QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(btn_save)
            box.exec()
            clicked = box.clickedButton()
            if clicked == btn_cancel:
                return
            if clicked == btn_save:
                try:
                    self._on_save(silent=True)
                except Exception:
                    pass
        self._is_dirty = False

        self._current_index = new_index
        self.facture = self._factures_list[new_index]

        # Option 3 : on réinitialise complètement l'état fournisseur
        self._fournisseur_tiers = None
        self._fournisseur_tiers_id = None
        self._load_facture()
        self._update_nav_buttons()

        f = self.facture
        num = getattr(f, 'facture_numero', '') or ''
        self.setWindowTitle(f"Facture d'achat (Modification) — {num}" if num
                            else "Facture d'achat (Modification)")

    # ── Ordre auto ───────────────────────────────────────────────────────────
    def _set_next_ordre(self):
        try:
            from models import FactureAchat
            with self._db_readonly_session() as session:
                last = (session.query(FactureAchat)
                        .filter_by(declaration_id=self.declaration_id)
                        .order_by(FactureAchat.ordre.desc())
                        .first())
                ordre = (last.ordre or 0) + 1 if last else 1
        except (AttributeError, TypeError, Exception) as e:
            logger.debug(f"_set_next_ordre achat: {e}")
            ordre = 1
        self._ordre_lbl.setText(str(ordre))

    # ── societe_id ───────────────────────────────────────────────────────────
    def _fetch_societe_id(self, db_manager, declaration_id: int) -> Optional[int]:
        try:
            from models import DeclarationMensuelle
            session = db_manager.get_session()
            if not session:
                return None
            try:
                decl = session.query(DeclarationMensuelle).filter_by(id=declaration_id).first()
                return decl.societe_id if decl else None
            finally:
                session.close()
        except Exception as e:
            logger.error(f"_fetch_societe_id: {e}")
            return None

    def _load_facture(self):
        self._loading = True
        try:
            f = self.facture
            if not f:
                return
            self._ordre_lbl.setText(str(f.ordre or 1))

            # Option 3 : on mémorise l'ID puis on recharge frais
            loaded_tiers = False
            tiers_id = getattr(f, 'fournisseur_tiers_id', None)
            if tiers_id:
                self._fournisseur_tiers_id = tiers_id
                fresh = self._get_fournisseur_frais()
                if fresh is not None:
                    self._set_fourn_display(fresh)
                    loaded_tiers = True
                else:
                    self._fournisseur_tiers_id = None

            if not loaded_tiers:
                raw_f = f.fournisseur or ""
                self._fourn_display.setText(raw_f)
                self._fourn_display.setCursorPosition(0)
                self._fourn_display.setToolTip(raw_f)

            self._facture_no.setText(f.facture_numero or "")

            if f.date_facture:
                d = f.date_facture
                y = getattr(d, 'year', None)
                m = getattr(d, 'month', None)
                day_val = getattr(d, 'day', None)
                if y and m and day_val:
                    self._date_edit.setDate(QDate(y, m, day_val))

            for i in range(self._type_combo.count()):
                if self._type_combo.itemData(i) == (f.type_achat or "autres_locaux"):
                    self._type_combo.setCurrentIndex(i)
                    break

            tf = getattr(f, 'type_facture', 'Normal') or 'Normal'
            for i in range(self._type_facture_combo.count()):
                if self._type_facture_combo.itemData(i) == tf:
                    self._type_facture_combo.setCurrentIndex(i)
                    break

            self._chk_tva_7_nd.setChecked(bool(getattr(f, 'tva_7_non_ded',  False)))
            self._chk_tva_13_nd.setChecked(bool(getattr(f, 'tva_13_non_ded', False)))
            self._chk_tva_19_nd.setChecked(bool(getattr(f, 'tva_19_non_ded', False)))

            if getattr(f, 'is_exonere', False):
                self._rb_exonere.setChecked(True)
                self._chk_exonere.setChecked(True)
            elif getattr(f, 'is_suspension', False):
                self._rb_suspension.setChecked(True)
            else:
                self._rb_non_assujetti.setChecked(True)

            self._timbre_spin.setValue(abs(float(f.timbre or 0)))
            self._base_0_spin.setValue(abs(float(getattr(f, 'base_0', 0) or 0)))
            self._base_7_spin.setValue(abs(float(f.base_7 or 0)))
            self._base_13_spin.setValue(abs(float(f.base_13 or 0)))
            self._base_19_spin.setValue(abs(float(f.base_19 or 0)))
            self._recalc()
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
            # Charger suivi règlements (Sprint 2 — net à payer = TTC - RS)
            if hasattr(self, '_montant_paye_spin'):
                mp_val = float(getattr(f, 'montant_paye', 0.0) or 0.0)
                self._montant_paye_spin.setValue(mp_val)
                ttc_cur = float(getattr(f, 'total_ttc', 0.0) or 0.0)
                _rs_m, net_cur, _info = self._compute_rs_and_net(ttc_cur)
                self._update_reglement_rs_summary(ttc_cur)
                self._chk_reglee.setChecked(net_cur > 0 and mp_val >= net_cur - 0.005)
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
        finally:
            self._loading = False
            self._is_dirty = False

    # ── Validation ───────────────────────────────────────────────────────────
    def _validate(self) -> bool:
        fourn = self._fourn_display.text().strip()
        num = self._facture_no.text().strip()

        if not fourn:
            self.show_warning("Veuillez saisir le nom du fournisseur.")
            self._tabs.setCurrentIndex(0)
            self._fourn_display.setFocus()
            return False

        # Option 3 : si l'ID n'est pas défini, on tente de résoudre par nom
        if not self._fournisseur_tiers_id:
            self._check_or_prompt_fournisseur()

        if not num:
            self.show_warning("Veuillez saisir le numéro de facture.")
            self._tabs.setCurrentIndex(0)
            self._facture_no.setFocus()
            return False

        _DATE_SENTINEL = QDate(2000, 1, 1)
        if not self._date_edit.date().isValid() or self._date_edit.date() == _DATE_SENTINEL:
            self.show_warning("La date de la facture est obligatoire. Veuillez saisir une date valide.")
            self._tabs.setCurrentIndex(0)
            self._date_edit.setFocus()
            return False

        # Date ≤ fin du mois de déclaration
        try:
            from models import DeclarationMensuelle
            import calendar
            with self._db_readonly_session() as session:
                decl = session.query(DeclarationMensuelle).filter_by(id=self.declaration_id).first()
                if decl and decl.annee and decl.mois:
                    annee, mois = decl.annee, decl.mois
                    _, last_day = calendar.monthrange(annee, mois)
                    decl_last_date = QDate(annee, mois, last_day)
                    if self._date_edit.date() > decl_last_date:
                        self.show_warning(
                            f"La date de la facture ({self._date_edit.date().toString('dd/MM/yyyy')}) "
                            f"dépasse la fin du mois de déclaration ({last_day:02d}/{mois:02d}/{annee}).\n"
                            f"Seules les factures dont la date ne dépasse pas le {last_day:02d}/{mois:02d}/{annee} sont acceptées."
                        )
                        self._tabs.setCurrentIndex(0)
                        self._date_edit.setFocus()
                        return False
        except Exception as e:
            logger.error(f"Erreur lors de la vérification de la date : {e}")

        # Vérification des doublons
        clean_fourn = fourn
        if " (IF:" in clean_fourn:
            clean_fourn = clean_fourn.split(" (IF:")[0].strip()
        if " (CIN:" in clean_fourn:
            clean_fourn = clean_fourn.split(" (CIN:")[0].strip()

        try:
            from models import FactureAchat
            from sqlalchemy import or_, func
            fourn_conds = [func.upper(func.trim(FactureAchat.fournisseur)) == clean_fourn.upper()]
            if self._fournisseur_tiers_id:
                fourn_conds.append(FactureAchat.fournisseur_tiers_id == self._fournisseur_tiers_id)

            with self._db_readonly_session() as session:
                query = session.query(FactureAchat).filter(
                    FactureAchat.societe_id == self._societe_id,
                    func.upper(func.trim(FactureAchat.facture_numero)) == num.upper(),
                    or_(*fourn_conds)
                )
                if self.facture:
                    query = query.filter(FactureAchat.id != self.facture.id)

                duplicate = query.first()
                if duplicate:
                    date_str = duplicate.date_facture.strftime("%d/%m/%Y") if duplicate.date_facture else "Inconnue"
                    if not self.ask_confirmation(
                        "Facture possiblement en double",
                        f"Une facture identique existe déjà :\n"
                        f"• Fournisseur : {clean_fourn}\n"
                        f"• N° Facture : {num}\n"
                        f"• Date : {date_str}\n\n"
                        "Voulez-vous quand même enregistrer cette facture ?"
                    ):
                        return False
        except Exception as e:
            logger.error(f"Erreur lors de la vérification des doublons : {e}")

        b0  = self._base_0_spin.value()
        b7  = self._base_7_spin.value()
        b13 = self._base_13_spin.value()
        b19 = self._base_19_spin.value()
        if b0 == 0 and b7 == 0 and b13 == 0 and b19 == 0:
            if not self.ask_confirmation(
                "Confirmation",
                "Aucune base saisie. Enregistrer quand même ?"
            ):
                return False
        return True

    # ── Collecte données ─────────────────────────────────────────────────────
    def _collect_data(self) -> dict:
        from decimal import Decimal
        from ui_components_qt import to_decimal
        b0_d  = to_decimal(self._base_0_spin.value())
        b7_d  = to_decimal(self._base_7_spin.value())
        b13_d = to_decimal(self._base_13_spin.value())
        b19_d = to_decimal(self._base_19_spin.value())
        t7_d  = to_decimal(b7_d  * Decimal("0.07"))
        t13_d = to_decimal(b13_d * Decimal("0.13"))
        t19_d = to_decimal(b19_d * Decimal("0.19"))
        b0, b7, b13, b19 = float(b0_d), float(b7_d), float(b13_d), float(b19_d)
        t7, t13, t19 = float(t7_d), float(t13_d), float(t19_d)
        ht  = float(to_decimal(b0_d + b7_d + b13_d + b19_d))
        tva = float(to_decimal(t7_d + t13_d + t19_d))
        timbre = float(to_decimal(self._timbre_spin.value()))
        qd = self._date_edit.date()

        # Option 3 : recharger le tiers frais pour lire son nom, ou fallback texte
        tiers = self._get_fournisseur_frais()
        if tiers is not None:
            fourn_nom = tiers.nom or ""
            fournisseur_tiers_id = tiers.id
        else:
            fourn_nom = self._fourn_display.text().strip()
            fournisseur_tiers_id = None
        # Nettoyer les suffixes IF/CIN éventuels
        if " (IF:" in fourn_nom:
            fourn_nom = fourn_nom.split(" (IF:")[0].strip()
        if " (CIN:" in fourn_nom:
            fourn_nom = fourn_nom.split(" (CIN:")[0].strip()

        return {
            'ordre':              int(self._ordre_lbl.text()),
            'fournisseur':        fourn_nom,
            'fournisseur_tiers_id': fournisseur_tiers_id,
            'facture_numero':     self._facture_no.text().strip(),
            'date_facture':       datetime(qd.year(), qd.month(), qd.day()),
            'type_achat':         self._type_combo.currentData(),
            'type_facture':       self._type_facture_combo.currentData(),
            'is_facture_n1':      self._chk_n1.isChecked() if hasattr(self, '_chk_n1') else False,
            'pourcentage_n1':     (round(self._spin_pct_n1.value(), 2)
                                   if (hasattr(self, '_chk_n1') and self._chk_n1.isChecked() and hasattr(self, '_spin_pct_n1'))
                                   else 100.0),
            'montant_paye':       round(self._montant_paye_spin.value(), 3) if hasattr(self, '_montant_paye_spin') else 0.0,
            'mode_paiement':      self._mode_paiement_combo.currentData() if hasattr(self, '_mode_paiement_combo') else None,
            'reference_paiement': (self._ref_paiement_edit.text().strip() or None) if hasattr(self, '_ref_paiement_edit') else None,
            'date_echeance':      (self._date_echeance_edit.date().toPython()
                                   if hasattr(self, '_chk_has_echeance') and self._chk_has_echeance.isChecked() else None),
            'date_paiement':      (self._date_paiement_edit.date().toPython()
                                   if hasattr(self, '_chk_has_paiement') and self._chk_has_paiement.isChecked() else None),
            'is_exonere':         self._rb_exonere.isChecked(),
            'is_suspension':      self._rb_suspension.isChecked(),
            'is_non_assujetti':   self._rb_non_assujetti.isChecked(),
            'tva_7_non_ded':      self._chk_tva_7_nd.isChecked(),
            'tva_13_non_ded':     self._chk_tva_13_nd.isChecked(),
            'tva_19_non_ded':     self._chk_tva_19_nd.isChecked(),
            'timbre':             timbre,
            'base_0':             round(b0, 3),
            'base_7':             round(b7, 3),  'tva_7':  t7,
            'base_13':            round(b13, 3), 'tva_13': t13,
            'base_19':            round(b19, 3), 'tva_19': t19,
            'total_ht':           ht,
            'total_tva':          tva,
            'total_ttc':          round(ht + tva + timbre, 3),
            'societe_id':         self._societe_id,
        }

    # ── Sauvegarde ───────────────────────────────────────────────────────────
    @Slot()
    def _on_save(self, silent: bool = False):
        if not self._validate():
            return
        data = self._collect_data()
        try:
            with self._db_session() as session:
                from models import DeclarationMensuelle, FactureAchat, StatutDeclaration
                dm_chk = session.get(DeclarationMensuelle, self.declaration_id)
                if dm_chk is not None and dm_chk.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
                    if not silent:
                        styled_warning(
                            self, "Déclaration verrouillée",
                            f"Impossible d'enregistrer : la déclaration est {dm_chk.statut.value}."
                        )
                    return
                if self.facture:
                    f = session.query(FactureAchat).filter_by(id=self.facture.id).first()
                    if not f:
                        self.show_error("Facture introuvable en base.")
                        return
                    action = "modifiée"
                else:
                    f = FactureAchat(declaration_id=self.declaration_id)
                    session.add(f)
                    action = "ajoutée"

                f.ordre                = data['ordre']
                f.fournisseur          = data['fournisseur']
                f.fournisseur_tiers_id = data['fournisseur_tiers_id']
                f.facture_numero       = data['facture_numero']
                f.date_facture         = data['date_facture']
                f.type_achat           = data['type_achat']
                f.type_facture         = data.get('type_facture', 'Normal')
                f.is_exonere           = data.get('is_exonere', False)
                f.is_suspension        = data.get('is_suspension', False)
                f.is_non_assujetti     = data.get('is_non_assujetti', True)
                f.tva_7_non_ded        = data.get('tva_7_non_ded',   False)
                f.tva_13_non_ded       = data.get('tva_13_non_ded',  False)
                f.tva_19_non_ded       = data.get('tva_19_non_ded',  False)
                f.timbre               = data['timbre']
                f.base_7               = data['base_7'];  f.tva_7  = data['tva_7']
                f.base_13              = data['base_13']; f.tva_13 = data['tva_13']
                f.base_19              = data['base_19']; f.tva_19 = data['tva_19']
                f.total_ht             = data['total_ht']
                f.total_tva            = data['total_tva']
                f.total_ttc            = data['total_ttc']
                f.societe_id           = data['societe_id']
                if hasattr(f, 'base_0'):
                    f.base_0 = data['base_0']
                if hasattr(f, 'is_facture_n1'):
                    f.is_facture_n1 = data.get('is_facture_n1', False)
                if hasattr(f, 'pourcentage_n1'):
                    f.pourcentage_n1 = data.get('pourcentage_n1', 100.0)
                if getattr(self, '_can_edit_reglements', True):
                    for regl_attr in ('montant_paye', 'mode_paiement', 'reference_paiement', 'date_echeance', 'date_paiement'):
                        if hasattr(f, regl_attr):
                            setattr(f, regl_attr, data.get(regl_attr))
                session.flush()
                saved_fa_id = f.id

            # #1 : Proposer la création automatique dans le registre des Immobilisations & Amortissements
            if not silent and saved_fa_id and data.get('type_facture', 'Normal') != 'Avoir':
                from utils_math import is_achat_immobilisation
                if is_achat_immobilisation(data.get('type_achat')):
                    try:
                        with self._db_session() as s_chk:
                            from models import Immobilisation
                            exists_im = s_chk.query(Immobilisation).filter_by(facture_achat_id=saved_fa_id).first() is not None
                        if not exists_im:
                            from msgbox_qt import styled_question, styled_info
                            if styled_question(
                                self,
                                "🏗️ Créer la fiche d'Immobilisation ?",
                                f"Cette facture ({data.get('facture_numero') or '—'}) est classée en Immobilisation / Équipement.\n\n"
                                "Voulez-vous créer automatiquement la fiche dans le registre des Immobilisations & Amortissements\n"
                                "pour que ses dotations (681) soient déduites du Résultat et de la Marge nette ?",
                                yes_text="Créer l'immobilisation",
                                no_text="Plus tard",
                            ):
                                created_info = None
                                with self._db_session() as s_im:
                                    fa_fresh = s_im.get(FactureAchat, saved_fa_id)
                                    if fa_fresh is not None:
                                        im_obj = creer_immobilisation_depuis_facture_achat(s_im, fa_fresh)
                                        if im_obj is not None:
                                            created_info = (
                                                str(im_obj.designation or ""),
                                                float(im_obj.valeur_origine or 0.0),
                                                float(im_obj.taux_amortissement or 15.0),
                                            )
                                if created_info is not None:
                                    desig_c, vo_c, tx_c = created_info
                                    styled_info(
                                        self,
                                        "Immobilisation créée ✅",
                                        (
                                            f"Fiche « {desig_c} » créée (Valeur d'origine : "
                                            f"{vo_c:,.3f} DT — taux par défaut : {tx_c:.2f} %).\n"
                                            "Vous pouvez ajuster la catégorie et le taux dans Fiscalité → 🏗️ Immobilisations."
                                        ).replace(",", " "),
                                    )
                    except Exception as _im_e:
                        logger.warning(f"Auto-création immobilisation échouée : {_im_e}")

            result = {**data, 'action': action}
            self.saved.emit(result)
            if self._callback_save:
                self._callback_save(result)
            if not silent:
                self._is_dirty = False
                if action == "ajoutée":
                    box = QMessageBox(self)
                    box.setWindowTitle("Facture enregistrée")
                    box.setIcon(QMessageBox.Icon.Information)
                    box.setText("✔ Facture enregistrée avec succès !\n\nQue souhaitez-vous faire ?")

                    btn_new  = box.addButton("➕ Nouvelle facture", QMessageBox.ButtonRole.AcceptRole)
                    btn_done = box.addButton("✅ Terminer",          QMessageBox.ButtonRole.RejectRole)
                    box.setDefaultButton(btn_done)

                    box.setStyleSheet(f"""
                        QMessageBox {{
                            background-color: {COLORS['surface']};
                            color: {COLORS['text_primary']};
                        }}
                        QMessageBox QLabel {{
                            color: {COLORS['text_primary']};
                            font-size: 10pt;
                        }}
                        QMessageBox QPushButton {{
                            min-width: 150px;
                            min-height: 32px;
                            padding: 6px 16px;
                            border-radius: 4px;
                            font-weight: 600;
                            color: #ffffff;
                            background-color: {COLORS['primary']};
                        }}
                        QMessageBox QPushButton:last-child {{
                            background-color: {COLORS['success']};
                        }}
                    """)
                    # Garde les couleurs distinctes si les boutons sont valides
                    if btn_new is not None:
                        btn_new.setStyleSheet(
                            f"QPushButton {{ background-color: {COLORS['primary']}; color: #ffffff; "
                            f"padding: 6px 16px; border-radius: 4px; font-weight: 600; min-width: 150px; }}"
                            f"QPushButton:hover {{ background-color: {COLORS['primary_dark']}; }}"
                        )
                    if btn_done is not None:
                        btn_done.setStyleSheet(
                            f"QPushButton {{ background-color: {COLORS['success']}; color: #ffffff; "
                            f"padding: 6px 16px; border-radius: 4px; font-weight: 600; min-width: 150px; }}"
                            f"QPushButton:hover {{ background-color: {COLORS.get('success_hover', COLORS['success'])}; }}"
                        )

                    box.exec()
                    if box.clickedButton() == btn_new:
                        # Reset complet (Option 3 : on remet aussi _fournisseur_tiers_id à None)
                        self.facture = None
                        self._fournisseur_tiers = None
                        self._fournisseur_tiers_id = None
                        self._fourn_display.clear()
                        self._facture_no.clear()
                        self._date_edit.setDate(QDate.currentDate())
                        if hasattr(self, '_type_facture_combo'):
                            self._type_facture_combo.setCurrentIndex(0)
                        if hasattr(self, '_type_combo'):
                            self._type_combo.setCurrentIndex(0)
                        self._base_0_spin.setValue(0); self._base_7_spin.setValue(0)
                        self._base_13_spin.setValue(0); self._base_19_spin.setValue(0)
                        if hasattr(self, '_chk_tva_7_nd'):
                            self._chk_tva_7_nd.setChecked(False)
                            self._chk_tva_13_nd.setChecked(False)
                            self._chk_tva_19_nd.setChecked(False)
                        if hasattr(self, '_rb_non_assujetti'):
                            self._rb_non_assujetti.setChecked(True)
                        self._timbre_spin.setValue(1.0)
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
                        if hasattr(self, '_chk_force_rs_under_1000'):
                            self._chk_force_rs_under_1000.setChecked(False)
                        if hasattr(self, '_btn_edit_fourn'):
                            self._btn_edit_fourn.setEnabled(False)
                        if hasattr(self, '_fourn_rs_lbl'):
                            self._fourn_rs_lbl.setText("")
                            self._fourn_rs_lbl.setVisible(False)
                        self._last_prompted_fourn = ""
                        self._set_next_ordre()
                        self._recalc()
                        self._tabs.setCurrentIndex(0)
                        self._fourn_display.setFocus()
                        self._is_dirty = False
                        return
                    else:
                        self.accept()
                else:
                    self.accept()

        except Exception as e:
            logger.error(f"Sauvegarde facture achat : {e}")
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
        """Ouvre le module d'impression filtré sur la nature du moyen de paiement et pré-rempli depuis la facture."""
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
        if montant <= 0 and hasattr(self, "_net_a_payer_val"):
            montant = float(getattr(self, "_net_a_payer_val", 0.0) or 0.0)
        if montant <= 0 and hasattr(self, "_total_ttc_lbl"):
            try:
                montant = float(self._total_ttc_lbl.text().replace(" D", "").replace(" ", "").replace(",", "."))
            except ValueError:
                montant = 0.0

        tiers_nom = ""
        fourn_obj = getattr(self, "_fournisseur_tiers", None)
        if fourn_obj is not None and getattr(fourn_obj, "nom", None):
            tiers_nom = str(fourn_obj.nom).strip()
        elif hasattr(self, "_fourn_display"):
            raw_f = self._fourn_display.text().strip()
            tiers_nom = raw_f.split(" (IF:", 1)[0].strip() if " (IF:" in raw_f else raw_f

        deja_affecte = (
            (hasattr(self, "_montant_paye_spin") and self._montant_paye_spin.value() > 0.0005)
            or (hasattr(self, "_chk_reglee") and self._chk_reglee.isChecked())
        )
        prefill = {
            "type": ptype,
            "facture_id": getattr(getattr(self, "facture", None), "id", None),
            "deja_affecte": deja_affecte,
            "tiers_id": getattr(self, "_fournisseur_tiers_id", None),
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