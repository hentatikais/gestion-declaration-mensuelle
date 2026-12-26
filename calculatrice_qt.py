# -*- coding: utf-8 -*-
"""
CalculatriceDialog — PySide6
Mini-calculatrice réutilisable pour les champs de saisie HT des factures.

Usage :
    from calculatrice_qt import CalculatriceDialog
    dlg = CalculatriceDialog(parent, valeur_initiale=spin.value())
    if dlg.exec() == QDialog.DialogCode.Accepted:
        spin.setValue(dlg.result_value)
"""
from __future__ import annotations
import re
import logging
from typing import Optional

from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QLabel, QPushButton, QLineEdit, QSizePolicy, QApplication
)
from PySide6.QtCore import Qt, Slot, QRectF, QSize
from PySide6.QtGui import QFont, QIcon, QPixmap, QPainter, QColor, QKeyEvent, QKeySequence

try:
    from theme_qt import COLORS
except ImportError:
    COLORS = {
        "surface": "#ffffff", "text_primary": "#212529",
        "border": "#dee2e6", "primary": "#0d6efd",
        "text_on_primary": "#ffffff", "primary_dark": "#0b5ed7",
        "error": "#dc3545", "success": "#198754",
        "surface_hover": "#f8f9fa", "border_focus": "#86b7fe",
        "text_secondary": "#6c757d",
    }

logger = logging.getLogger(__name__)


def get_calculator_icon(size: int = 24) -> QIcon:
    """Retourne l'icône de calculatrice (QIcon).
    Tente de charger assets/calculator.svg ou assets/calculator.png.
    Génère un fallback vectoriel propre via QPainter si introuvable.
    """
    import os, sys

    base_dir = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(base_dir, "assets", "calculator.png"),
        os.path.join(base_dir, "assets", "calculator.svg"),
        os.path.abspath(os.path.join("assets", "calculator.png")),
        os.path.abspath(os.path.join("assets", "calculator.svg")),
    ]
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        candidates.insert(0, os.path.join(exe_dir, "assets", "calculator.png"))
        candidates.insert(1, os.path.join(exe_dir, "assets", "calculator.svg"))

    for path in candidates:
        if os.path.exists(path):
            ico = QIcon(path)
            if not ico.isNull():
                return ico

    # Fallback vectoriel dynamique
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#2563eb"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(1, 1, size - 2, size - 2), 4, 4)
    p.setBrush(QColor("#ffffff"))
    p.drawRoundedRect(QRectF(3, 3, size - 6, max(3.0, (size - 6) * 0.28)), 1.5, 1.5)
    btn_w = (size - 8) / 3.0
    btn_h = (size - 12) / 4.0
    for col in range(3):
        for row in range(3):
            bx = 3 + col * (btn_w + 1)
            by = size * 0.42 + row * (btn_h + 1)
            p.drawRoundedRect(QRectF(bx, by, btn_w, btn_h), 1, 1)
    p.end()
    return QIcon(pix)


class CalculatriceDialog(QDialog):
    """
    Mini calculatrice avec pavé numérique.

    Attributs après accept() :
        result_value : float  valeur calculée à injecter dans le champ cible
    """

    def __init__(self, parent: Optional[QWidget] = None,
                 valeur_initiale: float = 0.0,
                 titre: str = "Calculatrice",
                 initial_value: Optional[float] = None):
        super().__init__(parent)
        self.setWindowTitle(titre)
        self.setWindowIcon(get_calculator_icon(32))
        self.setModal(True)
        self.setFixedSize(280, 380)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        val_init = initial_value if initial_value is not None else valeur_initiale
        self.result_value: float = val_init
        self._expr: str = str(round(val_init, 3)) if val_init else ""
        self._new_entry = True

        self._build()
        self._apply_theme()
        self._update_display()
        self.setFocus()

    def showEvent(self, event):
        super().showEvent(event)
        self.setFocus()

    # ------------------------------------------------------------------ #
    # UI
    # ------------------------------------------------------------------ #
    def _build(self):
        root = QVBoxLayout(self)
        root.setSpacing(6)
        root.setContentsMargins(12, 12, 12, 12)

        # Afficheur principal (NoFocus pour laisser le dialogue intercepter les touches)
        self._display = QLineEdit()
        self._display.setReadOnly(True)
        self._display.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._display.setAlignment(Qt.AlignmentFlag.AlignRight)
        font = QFont()
        font.setPointSize(16)
        font.setBold(True)
        self._display.setFont(font)
        self._display.setMinimumHeight(52)
        root.addWidget(self._display)

        # Expression secondaire
        self._expr_lbl = QLabel("")
        self._expr_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        root.addWidget(self._expr_lbl)

        # Pavé numérique (NoFocus sur chaque bouton pour ne pas voler le focus clavier)
        grid = QGridLayout()
        grid.setSpacing(5)
        buttons = [
            ("C",  0, 0), ("±", 0, 1), ("%", 0, 2), ("÷", 0, 3),
            ("7",  1, 0), ("8", 1, 1), ("9", 1, 2), ("×", 1, 3),
            ("4",  2, 0), ("5", 2, 1), ("6", 2, 2), ("−", 2, 3),
            ("1",  3, 0), ("2", 3, 1), ("3", 3, 2), ("+", 3, 3),
            ("0",  4, 0), (".", 4, 1), ("⌫", 4, 2), ("=", 4, 3),
        ]
        for txt, row, col in buttons:
            btn = QPushButton(txt)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            btn.setMinimumHeight(46)
            btn.clicked.connect(lambda checked, t=txt: self._on_btn(t))
            self._style_btn(btn, txt)
            grid.addWidget(btn, row, col)
        root.addLayout(grid)

        # Boutons OK / Annuler
        bar = QHBoxLayout()
        self._btn_ok = QPushButton("✔ Valider")
        self._btn_ok.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_ok.setMinimumHeight(36)
        self._btn_ok.clicked.connect(self._validate)
        self._btn_cancel = QPushButton("Annuler")
        self._btn_cancel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_cancel.setMinimumHeight(36)
        self._btn_cancel.clicked.connect(self.reject)
        bar.addWidget(self._btn_ok)
        bar.addWidget(self._btn_cancel)
        root.addLayout(bar)

    def _style_btn(self, btn: QPushButton, txt: str):
        if txt in ("÷", "×", "−", "+"):
            bg, fg, hover = COLORS.get("primary","#0d6efd"), COLORS.get("text_on_primary","#fff"), COLORS.get("primary_dark","#0b5ed7")
        elif txt == "=":
            bg, fg, hover = COLORS.get("success","#198754"), COLORS.get("text_on_primary","#fff"), "#157347"
        elif txt in ("C", "⌫"):
            bg, fg, hover = COLORS.get("error","#dc3545"), COLORS.get("text_on_primary","#fff"), "#bb2d3b"
        else:
            bg, fg, hover = COLORS.get("surface_hover","#f8f9fa"), COLORS.get("text_primary","#212529"), COLORS.get("border","#dee2e6")

        btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {bg}; color: {fg};
                border: 1px solid {COLORS.get("border","#dee2e6")};
                border-radius: 6px; font-size: 13pt; font-weight: 600;
            }}
            QPushButton:hover {{ background-color: {hover}; }}
            QPushButton:pressed {{ border: 2px solid {COLORS.get("border_focus","#86b7fe")}; }}
        """)

    def _apply_theme(self):
        self.setStyleSheet(f"QDialog {{ background-color: {COLORS.get('surface','#fff')}; color: {COLORS.get('text_primary','#212')}; }}")
        self._display.setStyleSheet(f"""
            QLineEdit {{
                background-color: {COLORS.get("surface","#fff")}; color: {COLORS.get("text_primary","#212")};
                border: 2px solid {COLORS.get("border","#dee2e6")}; border-radius: 6px; padding: 6px 10px;
            }}
        """)
        self._expr_lbl.setStyleSheet(f"color: {COLORS.get('text_secondary','#6c757d')}; font-size: 9pt;")
        self._btn_ok.setStyleSheet(f"""
            QPushButton {{ background-color: {COLORS.get("success","#198754")}; color: {COLORS.get("text_on_primary","#fff")};
                border: none; border-radius: 6px; font-weight: 600; font-size: 10pt; }}
            QPushButton:hover {{ background-color: #157347; }}
        """)
        self._btn_cancel.setStyleSheet(f"""
            QPushButton {{ background-color: {COLORS.get("error","#dc3545")}; color: {COLORS.get("text_on_primary","#fff")};
                border: none; border-radius: 6px; font-weight: 600; font-size: 10pt; }}
            QPushButton:hover {{ background-color: #bb2d3b; }}
        """)

    # ------------------------------------------------------------------ #
    # Gestion du clavier physique
    # ------------------------------------------------------------------ #
    def keyPressEvent(self, event: QKeyEvent):
        key = event.key()
        txt = event.text()

        # Raccourci Coller (Ctrl+V)
        if event.matches(QKeySequence.StandardKey.Paste) or (event.modifiers() & Qt.KeyboardModifier.ControlModifier and key == Qt.Key.Key_V):
            cb = QApplication.clipboard()
            clip_txt = cb.text().strip().replace(" ", "").replace(",", ".")
            if re.match(r"^[-+*/.\d]+$", clip_txt):
                self._expr = clip_txt
                self._new_entry = False
                self._update_display()
                event.accept()
                return

        # Touches Entrée / Pavé numérique Entrée
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            has_op = any(op in self._expr for op in ("+", "-", "*", "/"))
            if has_op and not self._new_entry:
                self._compute()
            else:
                self._validate()
            event.accept()
            return

        # Touche Échap -> Annuler
        if key == Qt.Key.Key_Escape:
            self.reject()
            event.accept()
            return

        # Touche Retour arrière (Backspace) -> Effacer
        if key == Qt.Key.Key_Backspace:
            self._on_btn("⌫")
            event.accept()
            return

        # Touche Suppr (Delete) ou C / c -> Réinitialiser
        if key == Qt.Key.Key_Delete or txt.lower() == "c":
            self._on_btn("C")
            event.accept()
            return

        # Chiffres 0 à 9 (pavé numérique ou ligne de chiffres)
        if txt in "0123456789":
            self._on_btn(txt)
            event.accept()
            return

        # Séparateurs décimaux (. ou ,)
        if txt in (".", ","):
            self._on_btn(".")
            event.accept()
            return

        # Addition
        if txt == "+":
            self._on_btn("+")
            event.accept()
            return

        # Soustraction
        if txt in ("-", "−"):
            self._on_btn("−")
            event.accept()
            return

        # Multiplication
        if txt in ("*", "×", "x", "X"):
            self._on_btn("×")
            event.accept()
            return

        # Division
        if txt in ("/", "÷", ":"):
            self._on_btn("÷")
            event.accept()
            return

        # Pourcentage
        if txt == "%":
            self._on_btn("%")
            event.accept()
            return

        # Égalité
        if txt == "=":
            self._on_btn("=")
            event.accept()
            return

        super().keyPressEvent(event)

    # ------------------------------------------------------------------ #
    # Logique
    # ------------------------------------------------------------------ #
    def _update_display(self):
        self._display.setText(self._expr if self._expr else "0")

    @Slot()
    def _on_btn(self, txt: str):
        operators = {"+", "−", "×", "÷"}
        try:
            if txt == "C":
                self._expr = ""
                self._new_entry = True
                self._expr_lbl.setText("")
                self._update_display()

            elif txt == "⌫":
                self._expr = self._expr[:-1]
                self._update_display()

            elif txt in operators:
                if self._expr:
                    if self._expr[-1] in "+-*/":
                        self._expr = self._expr[:-1]
                    op_map = {"−": "-", "×": "*", "÷": "/"}
                    self._expr += op_map.get(txt, txt)
                    self._new_entry = False
                    self._update_display()
                elif txt in ("−", "-"):
                    self._expr = "-"
                    self._new_entry = False
                    self._update_display()

            elif txt == "=":
                self._compute()

            elif txt == "±":
                if self._expr:
                    self._expr = self._expr[1:] if self._expr.startswith("-") else "-" + self._expr
                    self._update_display()

            elif txt == "%":
                if self._expr:
                    val = float(self._safe_eval(self._expr))
                    self._expr = self._fmt(val / 100)
                    self._update_display()

            elif txt == ".":
                tokens = re.split(r"[+\-*/]", self._expr)
                last = tokens[-1] if tokens else ""
                if "." not in last:
                    self._expr = self._expr + ("0." if not self._expr or self._expr[-1] in "+-*/" else ".")
                self._update_display()

            else:  # chiffre
                if self._new_entry and self._expr and not self._expr[-1] in "+-*/":
                    self._expr = txt
                else:
                    self._expr += txt
                self._new_entry = False
                self._update_display()

        except Exception as e:
            logger.debug(f"Calculatrice _on_btn({txt}): {e}")

    def _safe_eval(self, expr: str) -> float:
        """Évalue une expression arithmétique simple (chiffres + +-*/) via AST sans `eval()`."""
        import ast
        import operator

        clean = expr.replace("×", "*").replace("÷", "/").replace("−", "-")
        # Sécurité : uniquement chiffres, points, opérateurs, parenthèses, espaces
        if not re.match(r"^[-+*/().\d\s]+$", clean):
            raise ValueError(f"Expression non autorisée : {expr}")

        bin_ops = {
            ast.Add: operator.add,
            ast.Sub: operator.sub,
            ast.Mult: operator.mul,
            ast.Div: operator.truediv,
        }
        unary_ops = {
            ast.UAdd: operator.pos,
            ast.USub: operator.neg,
        }

        def _eval_node(node: ast.AST) -> float:
            if isinstance(node, ast.Expression):
                return _eval_node(node.body)
            if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return float(node.value)
            if isinstance(node, ast.UnaryOp):
                u_fn = unary_ops.get(type(node.op))
                if u_fn is not None:
                    return float(u_fn(_eval_node(node.operand)))
            if isinstance(node, ast.BinOp):
                b_fn = bin_ops.get(type(node.op))
                if b_fn is not None:
                    return float(b_fn(_eval_node(node.left), _eval_node(node.right)))
            raise ValueError(f"Opération non autorisée dans : {expr}")

        tree = ast.parse(clean, mode="eval")
        return _eval_node(tree)

    @staticmethod
    def _fmt(val: float) -> str:
        s = str(round(val, 6))
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        return s

    def _compute(self):
        try:
            if not self._expr:
                return
            result = round(self._safe_eval(self._expr), 6)
            self._expr_lbl.setText(self._expr + " =")
            self._expr = self._fmt(result)
            self._display.setText(self._expr)
            self._new_entry = True
        except ZeroDivisionError:
            self._display.setText("Division par zéro")
            self._expr = ""
        except Exception as e:
            logger.debug(f"Calculatrice _compute: {e}")
            self._display.setText("Erreur")
            self._expr = ""

    @Slot()
    def _validate(self):
        try:
            if self._expr and self._expr[-1] in "+-*/":
                self._expr = self._expr[:-1]
            if self._expr:
                self._compute()
            self.result_value = round(float(self._safe_eval(self._expr) if self._expr else 0.0), 3)
        except Exception:
            self.result_value = 0.0
        self.accept()
