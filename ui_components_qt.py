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
from typing import Optional, Union

from PySide6.QtCore import QLocale, Qt
from PySide6.QtGui import QKeyEvent, QWheelEvent
from PySide6.QtWidgets import QDoubleSpinBox, QWidget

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
