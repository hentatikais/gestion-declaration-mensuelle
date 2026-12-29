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
        self._select_on_mouse_release: bool = False
        if self.lineEdit() is not None:
            self.lineEdit().installEventFilter(self)
        if suffix:
            self.setSuffix(suffix)

    def _select_all_text(self) -> None:
        if self.hasFocus():
            self.selectAll()

    def eventFilter(self, watched, event) -> bool:
        from PySide6.QtCore import QEvent
        if watched is self.lineEdit() and event.type() == QEvent.Type.MouseButtonRelease:
            if self._select_on_mouse_release:
                self._select_on_mouse_release = False
                self.selectAll()
        return super().eventFilter(watched, event)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        from PySide6.QtCore import QTimer
        if event.reason() == Qt.FocusReason.MouseFocusReason:
            self._select_on_mouse_release = True
        QTimer.singleShot(0, self._select_all_text)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        if self._select_on_mouse_release:
            self._select_on_mouse_release = False
            self.selectAll()

    def decimal_value(self) -> Decimal:
        """Retourne la valeur courante en Decimal exactement quantifié."""
        return to_decimal(self.value(), decimals=self.decimals())

    def set_decimal_value(self, value: NumericLike) -> None:
        """Affecte une valeur Decimal/float/str de façon sûre."""
        self.setValue(float(to_decimal(value, decimals=self.decimals())))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        txt = event.text()
        # Si le champ affiche encore le zéro formaté par défaut (ex. "0,000") sans sélection,
        # le remplacer automatiquement dès la frappe d'un chiffre ou du signe '-'.
        if txt and (txt.isdigit() or txt == "-"):
            le = self.lineEdit()
            if le is not None and not le.hasSelectedText() and self.value() == 0.0:
                if self.cleanText().strip() == self.textFromValue(0.0).strip():
                    self.selectAll()
        # Permettre la saisie du point '.' au pavé numérique même avec QLocale français
        if txt == ".":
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


def has_corrupted_encoding(text: Optional[str]) -> bool:
    """Détecte les séquences typiques d'un encodage arabe/UTF-8 corrompu en lecture seule
    (ex. '???' ou caractère de remplacement Unicode U+FFFD). Ne modifie jamais les données."""
    if not text:
        return False
    return ("???" in text) or ("\ufffd" in text)


def decode_bytes_safe(raw: bytes) -> str:
    """Décode des octets (imports CSV/XML/texte) en lecture seule :
    essaie UTF-8 (avec/sans BOM), puis Windows-1256 (arabe), puis Windows-1252."""
    for enc in ("utf-8-sig", "utf-8", "cp1256", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


class ControlBadgeBar(QWidget):
    """Bandeau compact de badges de contrôle métier non bloquants (temps réel).
    Se masque automatiquement lorsqu'aucune alerte n'est active."""

    _STYLES = {
        "info":    ("background: rgba(37, 99, 235, 0.12); color: #1D4ED8; border: 1px solid rgba(37, 99, 235, 0.35);"),
        "warning": ("background: rgba(245, 158, 11, 0.14); color: #B45309; border: 1px solid rgba(245, 158, 11, 0.45);"),
        "error":   ("background: rgba(220, 38, 38, 0.12); color: #B91C1C; border: 1px solid rgba(220, 38, 38, 0.40);"),
        "success": ("background: rgba(16, 185, 129, 0.12); color: #047857; border: 1px solid rgba(16, 185, 129, 0.35);"),
    }

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setStyleSheet("ControlBadgeBar { background: transparent; border: none; }")
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(0, 2, 0, 2)
        self._lay.setSpacing(8)
        self._lay.addStretch()
        self.setVisible(False)
        self._current_badges: list[tuple[str, str, str]] = []

    @property
    def badges(self) -> list[tuple[str, str, str]]:
        return list(self._current_badges)

    def set_badges(self, items: list[tuple[str, str, str]]) -> None:
        """Remplace les badges affichés : items = [(level, text, tooltip), ...]."""
        if items == self._current_badges:
            return
        self._current_badges = list(items)
        while self._lay.count() > 0:
            it = self._lay.takeAt(0)
            if it is not None:
                w = it.widget()
                if w is not None:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
        from PySide6.QtWidgets import QSizePolicy
        for level, text, tip in items:
            lbl = QLabel(text, self)
            style = self._STYLES.get(level, self._STYLES["info"])
            lbl.setStyleSheet(
                f"QLabel {{ {style} border-radius: 10px; padding: 3px 10px; "
                f"font-size: 8.5pt; font-weight: 600; }}"
            )
            lbl.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            if tip:
                lbl.setToolTip(tip)
            self._lay.addWidget(lbl)
        self._lay.addStretch()
        self.setVisible(bool(items))


from contextlib import contextmanager as _contextmanager
from PySide6.QtCore import QObject as _QObject, QTimer as _QTimer
from PySide6.QtWidgets import QApplication as _QApplication


class Debouncer(_QObject):
    """Regroupe les appels rapprochés (frappe clavier, spinbox) sur une fenêtre de `delay_ms`."""

    def __init__(self, callback: Callable[[], None], delay_ms: int = 250, parent: Optional[_QObject] = None):
        super().__init__(parent)
        self._callback = callback
        self._timer = _QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(delay_ms)
        self._timer.timeout.connect(self._fire)

    def trigger(self, *_args) -> None:
        self._timer.start()

    def flush(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
            self._callback()

    def _fire(self) -> None:
        self._callback()


@_contextmanager
def wait_cursor():
    """Affiche le curseur d'attente Qt le temps d'une opération longue sur le thread UI."""
    app = _QApplication.instance()
    if app is not None:
        _QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        yield
    finally:
        if app is not None:
            _QApplication.restoreOverrideCursor()
