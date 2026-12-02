# -*- coding: utf-8 -*-
# ui_components_qt.py
"""
Composants UI réutilisables pour GestionDeclarations (PySide6).

Lot 2 — Montants & Formatage FR/TN :
- to_decimal(val, decimals=3) : conversion exacte Decimal (ROUND_HALF_UP)
- format_tnd(val, decimals=3, suffix=" D") : formatage français avec séparateur de milliers
- MoneySpinBox : QDoubleSpinBox comptable (aligné à droite, séparateur de milliers,
  QLocale français, acceptation du point '.' au pavé numérique, molette sécurisée,
  accès Decimal natif).
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Callable, Optional, Union

from PySide6.QtCore import QLocale, Qt, Signal
from PySide6.QtGui import QKeyEvent, QKeySequence, QShortcut, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractSpinBox, QCheckBox, QComboBox, QDialog,
    QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QRadioButton, QTextEdit, QWidget,
)

NumericLike = Union[Decimal, float, int, str, None]

FR_TN_LOCALE = QLocale(QLocale.Language.French, QLocale.Country.Tunisia)


def to_decimal(value: NumericLike, decimals: int = 3) -> Decimal:
    """Convertit une valeur numérique en Decimal arrondi (ROUND_HALF_UP)."""
    quant = Decimal("1") if decimals <= 0 else Decimal(f"1.{'0' * decimals}")
    if value is None:
        return Decimal("0").quantize(quant, rounding=ROUND_HALF_UP)
    if isinstance(value, Decimal):
        return value.quantize(quant, rounding=ROUND_HALF_UP)
    try:
        cleaned = str(value).strip().replace("\u202f", "").replace("\u00a0", "").replace(" ", "").replace(",", ".")
        if not cleaned:
            return Decimal("0").quantize(quant, rounding=ROUND_HALF_UP)
        return Decimal(cleaned).quantize(quant, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return Decimal("0").quantize(quant, rounding=ROUND_HALF_UP)


def format_tnd(value: NumericLike, decimals: int = 3, suffix: str = " D") -> str:
    """Formate un montant en dinars tunisiens avec séparateur de milliers (espace)
    et virgule décimale française : ex. 15 417,746 D."""
    dec = to_decimal(value, decimals=decimals)
    formatted = f"{dec:,.{decimals}f}".replace(",", " ").replace(".", ",")
    return f"{formatted}{suffix}"


class MoneySpinBox(QDoubleSpinBox):
    """QDoubleSpinBox comptable tunisien :
    - 3 décimales par défaut (millimes)
    - Aligné à droite (Qt.AlignRight)
    - Séparateur de milliers activé via QLocale français (ex. 12 709,612)
    - Pavé numérique : convertit automatiquement '.' en ',' à la frappe
    - Molette bloquée tant que le champ n'a pas le focus actif
    - Méthode decimal_value() -> Decimal exact
    """

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        *,
        min_val: float = 0.0,
        max_val: float = 999_999_999.999,
        decimals: int = 3,
        suffix: str = "",
        step: float = 1.0,
    ):
        super().__init__(parent)
        self.setLocale(FR_TN_LOCALE)
        self.setRange(min_val, max_val)
        self.setDecimals(decimals)
        self.setSingleStep(step)
        self.setGroupSeparatorShown(True)
        self.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if suffix:
            self.setSuffix(suffix)

    def decimal_value(self) -> Decimal:
        """Retourne la valeur courante en Decimal exactement quantifié."""
        return to_decimal(self.value(), decimals=self.decimals())

    def set_decimal_value(self, value: NumericLike) -> None:
        """Affecte une valeur Decimal/float/str de façon sûre."""
        self.setValue(float(to_decimal(value, decimals=self.decimals())))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        # Permettre la saisie du point '.' au pavé numérique même avec QLocale français
        if event.text() == ".":
            dec_sep = self.locale().decimalPoint()
            if dec_sep and dec_sep != ".":
                mapped = QKeyEvent(
                    event.type(),
                    Qt.Key.Key_Comma,
                    event.modifiers(),
                    dec_sep,
                    event.isAutoRepeat(),
                    event.count(),
                )
                super().keyPressEvent(mapped)
                return
        super().keyPressEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if not self.hasFocus():
            event.ignore()
            return
        super().wheelEvent(event)


class DirtyTracker:
    """Suivi générique des modifications non enregistrées pour tout QDialog.

    Évite toute perte de saisie lors d'un clic sur « Annuler », de la touche Échap
    ou de la croix de fermeture, et ajoute le raccourci Ctrl+S si `save_callback`
    est fourni.
    """

    def __init__(
        self,
        dialog: QDialog,
        save_callback: Optional[Callable[[], None]] = None,
    ):
        self._dialog = dialog
        self._save_callback = save_callback
        self._dirty = False
        self._armed = False
        self._connect_widgets()
        if save_callback is not None:
            sc = QShortcut(QKeySequence("Ctrl+S"), dialog)
            sc.activated.connect(save_callback)
            self._shortcut_save = sc

    @property
    def is_dirty(self) -> bool:
        return self._dirty

    def mark_dirty(self, *_args) -> None:
        if self._armed:
            self._dirty = True

    def mark_clean(self) -> None:
        self._dirty = False
        self._armed = True

    def _connect_widgets(self) -> None:
        for w in self._dialog.findChildren(QWidget):
            if isinstance(w, QLineEdit):
                if isinstance(w.parentWidget(), (QAbstractSpinBox, QComboBox)):
                    continue
                w.textEdited.connect(self.mark_dirty)
            elif isinstance(w, QTextEdit):
                w.textChanged.connect(self.mark_dirty)
            elif isinstance(w, QAbstractSpinBox):
                if hasattr(w, "valueChanged"):
                    w.valueChanged.connect(self.mark_dirty)  # type: ignore[attr-defined]
                elif hasattr(w, "dateChanged"):
                    w.dateChanged.connect(self.mark_dirty)  # type: ignore[attr-defined]
            elif isinstance(w, QComboBox):
                w.currentIndexChanged.connect(self.mark_dirty)
            elif isinstance(w, (QCheckBox, QRadioButton)):
                w.toggled.connect(self.mark_dirty)

    def confirm_close(self) -> bool:
        """Retourne True si la fermeture peut continuer, False pour rester dans le dialogue."""
        if not self._dirty:
            return True
        if self._save_callback is not None:
            res = QMessageBox.question(
                self._dialog,
                "Modifications non enregistrées",
                "Des modifications n'ont pas été enregistrées.\n\n"
                "Voulez-vous les enregistrer avant de fermer ?",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save,
            )
            if res == QMessageBox.StandardButton.Save:
                self._save_callback()
                return not self._dirty
            return res == QMessageBox.StandardButton.Discard

        res = QMessageBox.question(
            self._dialog,
            "Modifications non enregistrées",
            "Des modifications n'ont pas été enregistrées.\n\n"
            "Voulez-vous fermer sans enregistrer ?",
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return res == QMessageBox.StandardButton.Discard


class RecordNavigationBar(QWidget):
    """Barre réutilisable ◀ Précédent | X / N | Suivant ▶ avec raccourcis Alt+← / Alt+→."""

    previousRequested = Signal()
    nextRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(12)

        self._btn_prev = QPushButton("◀ Précédent")
        self._btn_prev.setToolTip("Enregistrement précédent (Alt+Gauche)")
        self._btn_prev.clicked.connect(self.previousRequested.emit)

        self._lbl_pos = QLabel("—")
        self._lbl_pos.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_pos.setStyleSheet("font-weight: 700; font-size: 9.5pt;")

        self._btn_next = QPushButton("Suivant ▶")
        self._btn_next.setToolTip("Enregistrement suivant (Alt+Droite)")
        self._btn_next.clicked.connect(self.nextRequested.emit)

        lay.addWidget(self._btn_prev)
        lay.addStretch()
        lay.addWidget(self._lbl_pos)
        lay.addStretch()
        lay.addWidget(self._btn_next)

        target = parent if parent is not None else self
        self._sc_prev = QShortcut(QKeySequence("Alt+Left"), target)
        self._sc_prev.activated.connect(self._on_prev_shortcut)
        self._sc_next = QShortcut(QKeySequence("Alt+Right"), target)
        self._sc_next.activated.connect(self._on_next_shortcut)

    def _on_prev_shortcut(self) -> None:
        if self._btn_prev.isEnabled():
            self.previousRequested.emit()

    def _on_next_shortcut(self) -> None:
        if self._btn_next.isEnabled():
            self.nextRequested.emit()

    def set_position(self, index: int, total: int) -> None:
        """Met à jour l'indicateur 1-based (index=0..total-1) et l'état des boutons."""
        if total <= 0:
            self._lbl_pos.setText("0 / 0")
            self._btn_prev.setEnabled(False)
            self._btn_next.setEnabled(False)
            return
        self._lbl_pos.setText(f"{index + 1} / {total}")
        self._btn_prev.setEnabled(index > 0)
        self._btn_next.setEnabled(index < total - 1)
