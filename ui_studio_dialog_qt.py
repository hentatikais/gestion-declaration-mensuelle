# -*- coding: utf-8 -*-
# ui_studio_dialog_qt.py
"""
🎨 Studio Visuel Interface & Coordonnées PDF — PySide6
Unifie dans une seule fenêtre à 4 onglets visuels :
  1. 🎯 Coordonnées PDF        : éditeur visuel X/Y/taille/page (Mensuelle & Employeur)
  2. 📑 Barre latérale         : ordre, icônes, libellés et visibilité des modules
  3. ✨ Éditeur Visuel Onglets : canevas Drag & Drop (QGraphicsView) + palette de widgets + inspecteur X/Y/L/H
  4. 🪟 Éditeur Visuel Fenêtres: aperçu miniature en direct (taille, titre, police, cases colonnes)
"""
from __future__ import annotations

import copy
import json
import logging
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QCompleter, QDialog, QFileDialog, QFormLayout,
    QFrame, QGraphicsItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView, QGridLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QPushButton, QScrollArea, QSlider, QSpinBox, QSplitter,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from msgbox_qt import _btn_style, styled_critical, styled_info, styled_question
from theme_qt import COLORS, apply_table_theme, clamp_dialog_to_screen
from ui_studio_manager import (
    CUSTOMIZABLE_WINDOWS,
    DEFAULT_BUILTIN_TAB_FIELDS,
    DEFAULT_WINDOW_FIELDS,
    WINDOW_COLUMNS,
    CustomTabWidgetQt,
    apply_theme_customization,
    apply_window_customization,
    get_ui_layout,
    load_layout_from_db,
    reset_ui_layout,
    save_ui_layout,
    sync_layout_to_db,
)

logger = logging.getLogger(__name__)

FIELD_TYPES = [
    ("text",      "📝 Texte court"),
    ("multiline", "📄 Texte long (Notes)"),
    ("number",    "💰 Montant / Nombre"),
    ("date",      "📅 Date"),
    ("combo",     "📋 Liste déroulante"),
    ("formula",   "🧮 Champ calculé"),
    ("checkbox",  "☑️ Case à cocher"),
    ("image",     "🖼️ Image / Logo"),
    ("link",      "🔗 Lien / Fichier"),
    ("card",      "📦 Cadre / Encadré"),
    ("section",   "── Section / Séparateur"),
    ("label",     "🏷️ Titre / Étiquette"),
]

SCOPES = [
    ("societe",     "📁 Par société"),
    ("declaration", "📅 Par déclaration"),
    ("global",      "🌐 Global"),
]

LABEL_POSITIONS = [
    ("top",    "⬆️ Au-dessus"),
    ("left",   "⬅️ À gauche"),
    ("right",  "➡️ À droite"),
    ("hidden", "🚫 Masqué"),
]


# ─────────────────────────────────────────────────────────────────────────────
# Canevas Visuel Drag & Drop (QGraphicsView) pour les Onglets Personnalisés
# ─────────────────────────────────────────────────────────────────────────────

class _DraggableFieldItem(QGraphicsRectItem):
    """Boîte visuelle déplaçable et redimensionnable à la souris (poignées bords/coin, grille magnétique)."""

    GRID = 10
    HANDLE_MARGIN = 8

    def __init__(
        self,
        field_idx: int,
        field_def: dict[str, Any],
        on_moved: Callable[[int, int, int], None],
        on_selected: Callable[[int], None],
        overlay_mode: bool = False,
        on_resized: Optional[Callable[[int, int, int], None]] = None,
    ):
        min_w = 24 if overlay_mode else 100
        min_h = 22 if overlay_mode else 32
        w = max(min_w, int(field_def.get("w", 280)))
        h = max(min_h, int(field_def.get("h", 54 if field_def.get("type") != "multiline" else 90)))
        super().__init__(0, 0, w, h)
        # Remplissage quasi-transparent pour que le clic/glisser fonctionne partout à l'intérieur du rectangle
        self.setBrush(QBrush(QColor(0, 0, 0, 1)))
        self.field_idx = field_idx
        self.field_def = field_def
        self._on_moved = on_moved
        self._on_selected = on_selected
        self._on_resized = on_resized
        self._overlay_mode = overlay_mode
        self._min_w = min_w
        self._min_h = min_h
        self._resize_mode: str = ""
        self._resize_start_scene = None
        self._resize_start_w: float = float(w)
        self._resize_start_h: float = float(h)
        self.setPos(int(field_def.get("x", 20)), int(field_def.get("y", 20 + field_idx * 65)))
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def _hit_resize_mode(self, pos) -> str:
        r = self.rect()
        m = self.HANDLE_MARGIN
        on_r = (r.right() - pos.x()) <= m
        on_b = (r.bottom() - pos.y()) <= m
        if on_r and on_b:
            return "rb"
        if on_r:
            return "r"
        if on_b:
            return "b"
        return ""

    def hoverMoveEvent(self, event) -> None:
        mode = self._hit_resize_mode(event.pos())
        if mode == "rb":
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif mode == "r":
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif mode == "b":
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        else:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().hoverMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            mode = self._hit_resize_mode(event.pos())
            if mode:
                self._resize_mode = mode
                self._resize_start_scene = event.scenePos()
                self._resize_start_w = self.rect().width()
                self._resize_start_h = self.rect().height()
                self.setSelected(True)
                event.accept()
                return
        self._resize_mode = ""
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._resize_mode and self._resize_start_scene is not None:
            views = self.scene().views() if self.scene() is not None else []
            canvas = views[0] if views else None
            step = getattr(canvas, "snap_step", 2 if self._overlay_mode else self.GRID)
            delta = event.scenePos() - self._resize_start_scene
            nw = self._resize_start_w
            nh = self._resize_start_h
            if "r" in self._resize_mode:
                nw = max(self._min_w, round((self._resize_start_w + delta.x()) / step) * step)
            if "b" in self._resize_mode:
                nh = max(self._min_h, round((self._resize_start_h + delta.y()) / step) * step)
            self.prepareGeometryChange()
            self.setRect(0, 0, nw, nh)
            self.field_def["w"] = int(nw)
            self.field_def["h"] = int(nh)
            if self._on_resized is not None:
                self._on_resized(self.field_idx, int(nw), int(nh))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._resize_mode:
            self._resize_mode = ""
            self._resize_start_scene = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange:
            views = self.scene().views() if self.scene() is not None else []
            canvas = views[0] if views else None
            step = getattr(canvas, "snap_step", 2 if self._overlay_mode else self.GRID)
            nx = max(0, round(value.x() / step) * step)
            ny = max(0, round(value.y() / step) * step)
            if canvas is not None and hasattr(canvas, "compute_smart_guides") and self.isSelected():
                nx, ny = canvas.compute_smart_guides(self, nx, ny)
            value.setX(nx)
            value.setY(ny)
            return value
        res = super().itemChange(change, value)
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            self._on_moved(self.field_idx, int(self.x()), int(self.y()))
        elif change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self.setZValue(10 if value else 1)
            if value:
                self._on_selected(self.field_idx)
        return res

    def paint(self, painter: QPainter, option, widget=None):
        rect = self.rect()
        selected = self.isSelected()
        ftype = self.field_def.get("type", "text")
        lbl = self.field_def.get("label", "Champ")
        is_vis = bool(self.field_def.get("visible", True))

        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # ── Mode calque transparent sur la VRAIE capture de la fenêtre / onglet ──
        if self._overlay_mode:
            if not is_vis:
                painter.setPen(QPen(QColor("#DC2626"), 1.8 if selected else 1.2, Qt.PenStyle.DashLine))
                painter.setBrush(QBrush(QColor(220, 38, 38, 60)))
                painter.drawRoundedRect(rect, 4, 4)
                painter.setPen(QColor("#991B1B"))
                painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                painter.drawText(rect.adjusted(4, 0, -4, 0), Qt.AlignmentFlag.AlignCenter, f"🚫 {lbl}")
                return
            if selected:
                painter.setPen(QPen(QColor("#2563EB"), 2.4))
                painter.setBrush(QBrush(QColor(37, 99, 235, 34)))
                painter.drawRoundedRect(rect, 4, 4)
                tag_w = min(max(90, len(lbl) * 6 + 14), max(90, int(rect.width())))
                tag_rect = QRectF(rect.x(), max(0.0, rect.y() - 16), tag_w, 16)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(QColor("#2563EB")))
                painter.drawRoundedRect(tag_rect, 3, 3)
                painter.setPen(QColor("#FFFFFF"))
                painter.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
                painter.drawText(tag_rect.adjusted(4, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter, lbl)
                self._paint_resize_handles(painter, rect)
            else:
                painter.setPen(QPen(QColor(37, 99, 235, 85), 1.0, Qt.PenStyle.DashLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(rect, 3, 3)
            return

        bg = QColor("#EFF6FF") if selected else QColor("#FFFFFF")
        border = QColor("#2563EB") if selected else QColor("#94A3B8")
        painter.setPen(QPen(border, 2.0 if selected else 1.2))
        painter.setBrush(QBrush(bg))
        painter.drawRoundedRect(rect, 6, 6)

        if ftype == "label":
            painter.setPen(QColor("#1E3A8A"))
            painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
            painter.drawText(rect.adjusted(8, 0, -8, 0), Qt.AlignmentFlag.AlignVCenter, lbl)
            if selected:
                self._paint_resize_handles(painter, rect)
            return

        if ftype == "section":
            painter.setPen(QColor("#2563EB"))
            painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            painter.drawText(rect.adjusted(8, 2, -8, -10), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, lbl)
            painter.setPen(QPen(QColor("#93C5FD"), 1.6))
            y_line = rect.bottom() - 6
            painter.drawLine(int(rect.left() + 8), int(y_line), int(rect.right() - 8), int(y_line))
            if selected:
                self._paint_resize_handles(painter, rect)
            return

        if ftype == "image":
            img_path = str(self.field_def.get("options") or self.field_def.get("default") or "").strip()
            pm = QPixmap(img_path) if img_path and Path(img_path).exists() else QPixmap()
            if not pm.isNull():
                scaled = pm.scaled(max(16, int(rect.width()) - 8), max(16, int(rect.height()) - 8), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                px = rect.x() + (rect.width() - scaled.width()) / 2.0
                py = rect.y() + (rect.height() - scaled.height()) / 2.0
                painter.drawPixmap(int(px), int(py), scaled)
            else:
                painter.setPen(QColor("#64748B"))
                painter.setFont(QFont("Segoe UI", 8))
                painter.drawText(rect.adjusted(6, 6, -6, -6), Qt.AlignmentFlag.AlignCenter, f"🖼️ {lbl}\n(Choisir image via 📁)")
            if selected:
                self._paint_resize_handles(painter, rect)
            return

        if ftype == "link":
            btn_r = rect.adjusted(6, 6, -6, -6)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor("#2563EB")))
            painter.drawRoundedRect(btn_r, 6, 6)
            painter.setPen(QColor("#FFFFFF"))
            painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            painter.drawText(btn_r, Qt.AlignmentFlag.AlignCenter, f"🔗 {lbl}")
            if selected:
                self._paint_resize_handles(painter, rect)
            return

        if ftype == "card":
            bg_c = str(self.field_def.get("options") or "").strip()
            if not (bg_c.startswith("#") and len(bg_c) == 7):
                bg_c = "#F8FAFC"
            painter.setPen(QPen(QColor("#2563EB" if selected else "#94A3B8"), 2.0 if selected else 1.2))
            painter.setBrush(QBrush(QColor(bg_c)))
            painter.drawRoundedRect(rect, 8, 8)
            painter.setPen(QColor("#1E3A8A"))
            painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            painter.drawText(rect.adjusted(10, 6, -10, -6), Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft, f"📦 {lbl}")
            if selected:
                self._paint_resize_handles(painter, rect)
            return

        if ftype == "checkbox":
            cb_rect = QRectF(rect.x() + 10, rect.center().y() - 7, 14, 14)
            painter.setPen(QPen(QColor("#2563EB"), 1.4))
            painter.setBrush(QBrush(QColor("#FFFFFF")))
            painter.drawRect(cb_rect)
            painter.setPen(QColor("#1E293B"))
            painter.setFont(QFont("Segoe UI", 9))
            painter.drawText(rect.adjusted(30, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter, lbl)
            return

        # Libellé + aperçu zone de saisie (selon label_pos : top / left / right / hidden)
        lbl_pos = self.field_def.get("label_pos", "top")
        painter.setPen(QColor("#334155"))
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        if lbl_pos == "left":
            lw = max(70.0, min(140.0, rect.width() * 0.36))
            painter.drawText(QRectF(rect.x() + 8, rect.y() + 4, lw - 10, rect.height() - 8), Qt.AlignmentFlag.AlignVCenter, f"{lbl} :")
            inp_rect = QRectF(rect.x() + lw + 2, rect.y() + 6, max(40.0, rect.width() - lw - 10), max(16.0, rect.height() - 12))
        elif lbl_pos == "right":
            lw = max(70.0, min(140.0, rect.width() * 0.36))
            inp_rect = QRectF(rect.x() + 8, rect.y() + 6, max(40.0, rect.width() - lw - 12), max(16.0, rect.height() - 12))
            painter.drawText(QRectF(inp_rect.right() + 6, rect.y() + 4, lw - 10, rect.height() - 8), Qt.AlignmentFlag.AlignVCenter, f": {lbl}")
        elif lbl_pos == "hidden":
            inp_rect = QRectF(rect.x() + 8, rect.y() + 6, rect.width() - 16, max(16.0, rect.height() - 12))
        else:
            painter.drawText(QRectF(rect.x() + 8, rect.y() + 3, rect.width() - 16, 16), Qt.AlignmentFlag.AlignVCenter, f"{lbl} :")
            inp_rect = QRectF(rect.x() + 8, rect.y() + 21, rect.width() - 16, max(16.0, rect.height() - 27))

        painter.setPen(QPen(QColor("#CBD5E1"), 1.0))
        painter.setBrush(QBrush(QColor("#F8FAFC")))
        painter.drawRoundedRect(inp_rect, 4, 4)

        sample_map = {
            "text": "Texte…",
            "multiline": "Notes / observations…",
            "number": "0.000 D",
            "date": "JJ/MM/AAAA",
            "combo": "Choisir… ▾",
            "formula": f"= {self.field_def.get('options') or 'formule'}",
        }
        painter.setPen(QColor("#94A3B8"))
        painter.setFont(QFont("Segoe UI", 8))
        painter.drawText(inp_rect.adjusted(6, 2, -6, -2), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, sample_map.get(ftype, ""))
        if selected:
            self._paint_resize_handles(painter, rect)

    def _paint_resize_handles(self, painter: QPainter, rect: QRectF) -> None:
        painter.setPen(QPen(QColor("#FFFFFF"), 1.0))
        painter.setBrush(QBrush(QColor("#2563EB")))
        hs = 6.0
        for cx, cy in (
            (rect.right() - hs * 0.5, rect.center().y()),
            (rect.center().x(), rect.bottom() - hs * 0.5),
            (rect.right() - hs * 0.5, rect.bottom() - hs * 0.5),
        ):
            painter.drawRect(QRectF(cx - hs * 0.5, cy - hs * 0.5, hs, hs))
        # Badge discret de dimensions/coordonnées en bas à gauche
        badge_txt = f"{int(self.x())},{int(self.y())} · {int(rect.width())}×{int(rect.height())}"
        bw = min(max(86.0, len(badge_txt) * 5.2 + 8.0), max(86.0, rect.width()))
        b_rect = QRectF(rect.x(), rect.bottom() + 2.0, bw, 14.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(15, 23, 42, 210)))
        painter.drawRoundedRect(b_rect, 3, 3)
        painter.setPen(QColor("#F8FAFC"))
        painter.setFont(QFont("Segoe UI", 7, QFont.Weight.DemiBold))
        painter.drawText(b_rect, Qt.AlignmentFlag.AlignCenter, badge_txt)


class _VisualFormCanvas(QGraphicsView):
    """Canevas visuel : affiche la vraie capture de la fenêtre/onglet en fond (ou grille vierge pour onglet perso)."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._scene = QGraphicsScene(0, 0, 740, 480, self)
        self.setScene(self._scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setBackgroundBrush(QBrush(QColor(COLORS["bg_secondary"])))
        self.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._items: list[_DraggableFieldItem] = []
        self._bg_pixmap: Optional[QPixmap] = None
        self._zoom: float = 1.0
        self.snap_step: int = 10
        self.smart_guides_enabled: bool = True
        self._guide_v: list[float] = []
        self._guide_h: list[float] = []
        self.on_drop: Optional[Callable[[], None]] = None
        self.on_before_change: Optional[Callable[[], None]] = None
        self.on_delete_selected: Optional[Callable[[], None]] = None
        self.on_duplicate_selected: Optional[Callable[[], None]] = None
        self.on_zoom_changed: Optional[Callable[[float], None]] = None
        self.on_context_menu: Optional[Callable[[QPoint], None]] = None

    def selected_indices(self) -> list[int]:
        return [it.field_idx for it in self._items if it.isSelected()]

    def compute_smart_guides(self, moved_item: _DraggableFieldItem, nx: int, ny: int) -> tuple[int, int]:
        """Calcule les guides magnétiques d'alignement (±5 px) par rapport aux autres champs."""
        if not self.smart_guides_enabled or len(self._items) < 2:
            self._guide_v.clear()
            self._guide_h.clear()
            return nx, ny
        tol = 5
        mw = int(moved_item.rect().width())
        mh = int(moved_item.rect().height())
        gv: list[float] = []
        gh: list[float] = []
        best_dx = tol + 1
        best_dy = tol + 1
        snap_x = nx
        snap_y = ny
        for other in self._items:
            if other is moved_item or other.isSelected():
                continue
            ox, oy = int(other.x()), int(other.y())
            ow, oh = int(other.rect().width()), int(other.rect().height())
            # Alignements horizontaux (X : gauche, droite, centre)
            for cand_x, guide_x in (
                (ox, ox),
                (ox + ow - mw, ox + ow),
                (ox + (ow - mw) // 2, ox + ow / 2.0),
            ):
                d = abs(nx - cand_x)
                if d <= tol and d < best_dx:
                    best_dx = d
                    snap_x = max(0, cand_x)
                    gv = [float(guide_x)]
            # Alignements verticaux (Y : haut, bas, centre)
            for cand_y, guide_y in (
                (oy, oy),
                (oy + oh - mh, oy + oh),
                (oy + (oh - mh) // 2, oy + oh / 2.0),
            ):
                d = abs(ny - cand_y)
                if d <= tol and d < best_dy:
                    best_dy = d
                    snap_y = max(0, cand_y)
                    gh = [float(guide_y)]
        self._guide_v = gv
        self._guide_h = gh
        self.viewport().update()
        return snap_x, snap_y

    def clear_guides(self) -> None:
        if self._guide_v or self._guide_h:
            self._guide_v.clear()
            self._guide_h.clear()
            self.viewport().update()

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            z = self.set_zoom(self._zoom + (0.10 if delta > 0 else -0.10))
            if self.on_zoom_changed is not None:
                self.on_zoom_changed(z)
            event.accept()
            return
        super().wheelEvent(event)

    def contextMenuEvent(self, event) -> None:
        it = self.itemAt(event.pos())
        if isinstance(it, _DraggableFieldItem) and not it.isSelected():
            self._scene.clearSelection()
            it.setSelected(True)
        if self.on_context_menu is not None:
            self.on_context_menu(event.globalPos())
            event.accept()
            return
        super().contextMenuEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.itemAt(event.pos()) is not None:
            cb_b = self.on_before_change
            if cb_b is not None:
                cb_b()
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        mods = event.modifiers()
        if key == Qt.Key.Key_A and (mods & Qt.KeyboardModifier.ControlModifier):
            for it in self._items:
                it.setSelected(True)
            event.accept()
            return
        if key == Qt.Key.Key_D and (mods & Qt.KeyboardModifier.ControlModifier):
            cb_dup = self.on_duplicate_selected
            if cb_dup is not None and self.selected_indices():
                cb_dup()
                event.accept()
                return
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            cb_del = self.on_delete_selected
            if cb_del is not None and self.selected_indices():
                cb_del()
                event.accept()
                return
        delta_map = {
            Qt.Key.Key_Left: (-1, 0),
            Qt.Key.Key_Right: (1, 0),
            Qt.Key.Key_Up: (0, -1),
            Qt.Key.Key_Down: (0, 1),
        }
        if key in delta_map:
            sel = [it for it in self._items if it.isSelected()]
            if sel:
                cb_b = self.on_before_change
                if cb_b is not None:
                    cb_b()
                step = 10 if (mods & Qt.KeyboardModifier.ShiftModifier) else 2
                dx, dy = delta_map[key]
                for it in sel:
                    nx = max(0, int(it.x()) + dx * step)
                    ny = max(0, int(it.y()) + dy * step)
                    it.setPos(nx, ny)
                self.clear_guides()
                cb_d = self.on_drop
                if cb_d is not None:
                    cb_d()
                event.accept()
                return
        super().keyPressEvent(event)

    def set_zoom(self, factor: float) -> float:
        self._zoom = max(0.35, min(2.0, round(factor, 2)))
        self.resetTransform()
        self.scale(self._zoom, self._zoom)
        return self._zoom

    def fit_to_view(self) -> float:
        sr = self._scene.sceneRect()
        vp = self.viewport().rect()
        if sr.width() > 10 and sr.height() > 10 and vp.width() > 40 and vp.height() > 40:
            fx = (vp.width() - 16) / sr.width()
            fy = (vp.height() - 16) / sr.height()
            return self.set_zoom(min(1.0, fx, fy))
        return self.set_zoom(1.0)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        self.clear_guides()
        cb = self.on_drop
        if cb is not None:
            cb()

    def set_background_pixmap(self, pm: Optional[QPixmap]) -> None:
        self._bg_pixmap = pm if (pm is not None and not pm.isNull()) else None
        if self._bg_pixmap is not None:
            self._scene.setSceneRect(0, 0, self._bg_pixmap.width() + 24, self._bg_pixmap.height() + 24)
        else:
            self._scene.setSceneRect(0, 0, 740, 480)
        self.viewport().update()

    def drawBackground(self, painter: QPainter, rect: QRect | QRectF, /) -> None:
        super().drawBackground(painter, rect)
        if self._bg_pixmap is not None:
            pm_rect = QRectF(0, 0, self._bg_pixmap.width(), self._bg_pixmap.height())
            painter.drawPixmap(0, 0, self._bg_pixmap)
            painter.setPen(QPen(QColor("#94A3B8"), 1.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(pm_rect)
            return
        # Feuille blanche + grille légère 20 px + graduations 100 px (onglets personnalisés)
        page = QRectF(0, 0, 720, 460)
        painter.setPen(QPen(QColor("#CBD5E1"), 1.2))
        painter.setBrush(QBrush(QColor("#FFFFFF")))
        painter.drawRect(page)
        painter.setPen(QPen(QColor("#E2E8F0"), 0.7, Qt.PenStyle.DotLine))
        for x in range(20, 720, 20):
            painter.drawLine(x, 0, x, 460)
        for y in range(20, 460, 20):
            painter.drawLine(0, y, 720, y)
        # Repères gradués discrets tous les 100 px
        painter.setPen(QColor("#94A3B8"))
        painter.setFont(QFont("Segoe UI", 7))
        for x in range(100, 720, 100):
            painter.drawText(x + 2, 10, str(x))
        for y in range(100, 460, 100):
            painter.drawText(3, y - 2, str(y))

    def drawForeground(self, painter: QPainter, rect: QRect | QRectF, /) -> None:
        super().drawForeground(painter, rect)
        if not self._guide_v and not self._guide_h:
            return
        sr = self._scene.sceneRect()
        painter.save()
        painter.setPen(QPen(QColor("#EC4899"), 1.2, Qt.PenStyle.DashLine))
        for gx in self._guide_v:
            painter.drawLine(int(gx), int(sr.top()), int(gx), int(sr.bottom()))
        for gy in self._guide_h:
            painter.drawLine(int(sr.left()), int(gy), int(sr.right()), int(gy))
        painter.restore()

    def load_fields(
        self,
        fields: list[dict[str, Any]],
        on_moved: Callable[[int, int, int], None],
        on_selected: Callable[[int], None],
        selected_idx: int = -1,
        overlay_mode: Optional[bool] = None,
        on_resized: Optional[Callable[[int, int, int], None]] = None,
    ) -> None:
        use_overlay = (self._bg_pixmap is not None) if overlay_mode is None else overlay_mode
        self._scene.clear()
        self._items.clear()
        for idx, f in enumerate(fields):
            if "x" not in f or "y" not in f:
                f["x"] = 20
                f["y"] = 20 + idx * 65
                f["w"] = int(f.get("w", 300))
                f["h"] = int(f.get("h", 54 if f.get("type") != "multiline" else 90))
            it = _DraggableFieldItem(
                idx,
                f,
                on_moved=on_moved,
                on_selected=on_selected,
                overlay_mode=use_overlay,
                on_resized=on_resized,
            )
            self._scene.addItem(it)
            self._items.append(it)
            if idx == selected_idx:
                it.setZValue(10)
                it.setSelected(True)

    def select_field_index(self, idx: int) -> None:
        self._scene.clearSelection()
        for i, it in enumerate(self._items):
            it.setZValue(10 if i == idx else 1)
        if 0 <= idx < len(self._items):
            it = self._items[idx]
            it.setSelected(True)
            self.ensureVisible(it, 40, 40)


def _capture_widget_snapshot(root: QWidget, min_size: Optional[QSize] = None) -> tuple[QPixmap, list[dict[str, Any]]]:
    """Capture la vraie image Qt (QPixmap) d'un widget/dialogue et extrait la géométrie réelle de ses champs."""
    if min_size is not None and (root.width() < 200 or root.height() < 150):
        hint = root.sizeHint()
        root.resize(max(hint.width(), min_size.width()), max(hint.height(), min_size.height()))
    root.ensurePolished()
    lay = root.layout()
    if lay is not None:
        lay.activate()
    pm = root.grab()

    extracted: list[dict[str, Any]] = []
    seen_rects: list[tuple[int, int, int, int]] = []

    def _add_rect(key: str, label: str, ftype: str, w_obj: QWidget) -> None:
        if not w_obj.isVisibleTo(root):
            return
        pos = w_obj.mapTo(root, QPoint(0, 0))
        rw, rh = w_obj.width(), w_obj.height()
        if rw < 16 or rh < 14:
            return
        tup = (pos.x(), pos.y(), rw, rh)
        if tup in seen_rects:
            return
        seen_rects.append(tup)
        extracted.append({
            "key": key,
            "label": label,
            "type": ftype,
            "x": pos.x(),
            "y": pos.y(),
            "w": rw,
            "h": rh,
            "visible": True,
            "default": "",
        })

    # 1. Champs nommés (_fields dict sur SocieteDialog, TiersCreateDialogQt, etc.)
    fields_dict = getattr(root, "_fields", None)
    if isinstance(fields_dict, dict) and fields_dict:
        # Cas spéciaux hors _fields (SocieteDialog, TiersCreateDialogQt)
        is_tiers_dlg = root.__class__.__name__ == "TiersCreateDialogQt"
        special_specs = [
            ("_rb_pm", "nature_dossier", "Nature du dossier (PM/PP)", "checkbox"),
            ("_teledecl_check", "teledeclaration", "Télédéclaration", "checkbox"),
            ("_mf_num", "identifiant_fiscal", "Matricule Fiscal (MF)", "text"),
            ("_type_combo", "type_tiers" if is_tiers_dlg else "type_activite", "Type principal" if is_tiers_dlg else "Type d'activité", "text"),
            ("_chk_role_fourn", "roles_cumules", "Rôles cumulés (F/C/S/B)", "checkbox"),
            ("_date_naissance_edit", "date_naissance", "Date de naissance", "date"),
            ("_spin_taux_at", "taux_accident_travail", "Taux AT (%)", "number"),
            ("_active_check", "is_active", "Société active", "checkbox"),
            ("_tva_taux_combo", "tva_defaut_taux", "TVA par défaut", "text"),
            ("_tva_regime_combo", "tva_defaut_regime", "Régime TVA", "text"),
            ("_type_achat_defaut_combo", "type_achat_defaut", "Type d'achat par défaut", "text"),
            ("_chk_rs_applicable", "rs_applicable", "Assujetti RS", "checkbox"),
            ("_rs_taux_combo", "rs_defaut_taux", "Taux RS par défaut", "text"),
            ("_chk_bailleur", "is_bailleur", "Bailleur (Loyers)", "checkbox"),
            ("_cb_sal_societe", "salarie_societe_id", "Société employeur", "text"),
            ("_ed_mat_cnss", "matricule_cnss", "N° Matricule CNSS", "text"),
            ("_ed_poste_sal", "poste_salarie", "Poste / Qualification", "text"),
            ("_date_entree_edit", "date_entree", "Date d'embauche", "date"),
            ("_chk_sal_actif", "salarie_actif", "Salarié actif", "checkbox"),
            ("_date_sortie_edit", "date_sortie", "Date de sortie", "date"),
            ("_sp_sal_base", "salaire_base", "Salaire de base", "number"),
            ("_sp_prime_transport", "prime_transport", "Prime de transport", "number"),
            ("_sp_prime_presence", "prime_presence", "Prime de présence", "number"),
            ("_sp_prime_rendement", "prime_rendement", "Prime de rendement", "number"),
            ("_sp_prime_anciennete", "prime_anciennete", "Prime d'ancienneté", "number"),
            ("_sp_autres_primes", "autres_primes", "Autres primes", "number"),
            ("_chk_chef_famille", "chef_famille", "Chef de famille", "checkbox"),
            ("_sp_enf_charge", "nb_enfants", "Enfants à charge", "number"),
            ("_sp_enf_etud", "nb_enfants_etudiants", "Enfants étudiants", "number"),
            ("_sp_enf_hand", "nb_enfants_handicapes", "Enfants handicapés", "number"),
            ("_sp_parents_charge", "nb_parents_charge", "Parents à charge", "number"),
            ("_sp_autres_ded_irpp", "autres_deductions_irpp", "Autres déductions IRPP", "number"),
        ]
        pretty_labels = {
            "nom": "Nom / Raison Sociale",
            "compte_tiers": "Compte tiers (dossier)",
            "cin": "CIN (8 chiffres)",
            "identifiant_fiscal": "Matricule Fiscal",
            "telephone": "Téléphone",
            "email": "Email",
            "adresse": "Adresse",
            "notes": "Notes",
            "banque_beneficiaire": "Banque bénéficiaire",
            "rib": "RIB bancaire (20 chiffres)",
            "raison_sociale": "Raison sociale",
            "registre_commerce": "Registre de commerce",
            "affiliation_cnss": "Affiliation CNSS",
            "representant_legal": "Représentant légal",
            "qualite_representant": "Qualité représentant",
            "code_postal": "Code postal",
            "ville": "Ville",
            "activite": "Activité",
        }
        seen_keys: set[str] = set()
        for attr_name, key_id, lbl_txt, ftype in special_specs:
            w_sp = getattr(root, attr_name, None)
            if isinstance(w_sp, QWidget) and key_id not in seen_keys:
                _add_rect(key_id, lbl_txt, ftype, w_sp)
                if extracted and extracted[-1]["key"] == key_id:
                    seen_keys.add(key_id)
        for k, w_f in fields_dict.items():
            ks = str(k)
            if isinstance(w_f, QWidget) and ks not in seen_keys:
                lbl_clean = pretty_labels.get(ks, ks.replace("_", " ").capitalize())
                _add_rect(ks, lbl_clean, "text", w_f)
                if extracted and extracted[-1]["key"] == ks:
                    seen_keys.add(ks)
        if extracted:
            extracted.sort(key=lambda d: (d["y"], d["x"]))
            return pm, extracted

    # 2. Introspection générique des vrais widgets visibles (GroupBox, TableWidget, entrées…)
    from PySide6.QtWidgets import QDoubleSpinBox, QTextEdit, QDateEdit
    # Index inverse id(widget) -> nom d'attribut sur `root` (pour des clés stables et résolvables)
    attr_by_id: dict[int, str] = {}
    for aname in dir(root):
        if aname.startswith("__"):
            continue
        try:
            aval = getattr(root, aname, None)
            if isinstance(aval, QWidget):
                attr_by_id.setdefault(id(aval), aname)
        except Exception:
            pass
    # Index libellés QFormLayout : id(widget) -> texte du QLabel associé
    form_labels_by_id: dict[int, str] = {}
    for fl in root.findChildren(QFormLayout):
        for r_i in range(fl.rowCount()):
            l_it = fl.itemAt(r_i, QFormLayout.ItemRole.LabelRole)
            f_it = fl.itemAt(r_i, QFormLayout.ItemRole.FieldRole)
            lw = l_it.widget() if l_it is not None else None
            if isinstance(lw, QLabel) and f_it is not None:
                ltxt = lw.text().replace(":", "").strip()
                if ltxt:
                    fw = f_it.widget()
                    if fw is not None:
                        form_labels_by_id[id(fw)] = ltxt
                    else:
                        lay_f = f_it.layout()
                        if lay_f is not None:
                            for j in range(lay_f.count()):
                                sub = lay_f.itemAt(j)
                                if sub is not None and sub.widget() is not None:
                                    form_labels_by_id.setdefault(id(sub.widget()), ltxt)

    for child in root.findChildren(QWidget):
        if not child.isVisibleTo(root):
            continue
        w_key = child.objectName() or attr_by_id.get(id(child)) or ""
        if isinstance(child, QTableWidget):
            _add_rect(w_key or f"table_{len(extracted)+1}", "Tableau principal", "multiline", child)
        elif isinstance(child, QGroupBox) and child.title().strip():
            _add_rect(w_key or f"grp_{len(extracted)+1}", child.title().strip(), "label", child)
        elif isinstance(child, (QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QCheckBox, QTextEdit, QDateEdit)):
            # Éviter les QLineEdit internes aux QSpinBox / QComboBox / QDateEdit
            if isinstance(child.parent(), (QSpinBox, QDoubleSpinBox, QComboBox, QDateEdit)):
                continue
            lbl_c = (
                form_labels_by_id.get(id(child), "")
                or (child.text().strip() if isinstance(child, QCheckBox) else "")
                or (child.placeholderText().strip() if isinstance(child, QLineEdit) else "")
                or (w_key.lstrip("_").replace("_", " ").capitalize() if w_key else "")
                or f"champ_{len(extracted)+1}"
            )
            ftype_c = (
                "checkbox" if isinstance(child, QCheckBox)
                else ("date" if isinstance(child, QDateEdit)
                else ("number" if isinstance(child, (QSpinBox, QDoubleSpinBox)) else "text"))
            )
            _add_rect(w_key or f"champ_{len(extracted)+1}", lbl_c[:40], ftype_c, child)
            if len(extracted) >= 32:
                break

    extracted.sort(key=lambda d: (d["y"], d["x"]))
    return pm, extracted


# ─────────────────────────────────────────────────────────────────────────────
# Dialogue Principal : Studio Visuel Interface & Coordonnées PDF
# ─────────────────────────────────────────────────────────────────────────────

class UiStudioDialogQt(QDialog):
    """Studio visuel de personnalisation des fenêtres, onglets et coordonnées PDF."""

    layout_applied = Signal()
    coords_saved = Signal(dict)

    _SECTION_META: dict[int, tuple[str, str]] = {
        0: ("🎯 Coordonnées PDF", "Calibrez les coordonnées X/Y, tailles de police et pages des formulaires PDF officiels."),
        1: ("📑 Barre latérale", "Organisez l'ordre, les icônes, les libellés et la visibilité des modules de la barre latérale."),
        2: ("✨ Éditeur Visuel Onglets", "Déplacez et redimensionnez vos champs à la souris pour personnaliser les onglets."),
        3: ("🪟 Éditeur Visuel Fenêtres", "Prévisualisez vos fenêtres en direct et personnalisez tailles, titres, polices et colonnes."),
        4: ("🎨 Profils & Thème", "Gérez les profils d'interface et personnalisez les couleurs et le thème de l'application."),
    }

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        layout_path: Optional[Path] = None,
        initial_tab: int = 0,
        initial_window: Optional[str] = None,
        single_tab: bool = True,
    ):
        super().__init__(parent)
        self._layout_path = layout_path
        self._initial_window = initial_window
        self._single_tab = single_tab
        self._layout_data: dict[str, Any] = get_ui_layout(layout_path)
        self._current_ct_idx: int = -1
        self._selected_field_idx: int = -1
        self._selected_win_field_idx: int = -1
        self._loading_ct: bool = False
        self._loading_field: bool = False
        self._loading_win: bool = False
        self._loading_win_field: bool = False
        self._win_col_checks: list[QCheckBox] = []
        self._win_col_rows: list[dict[str, Any]] = []
        self._current_win_subtab: int = 0
        self._win_subtabs_cache: dict[str, list[str]] = {}
        self._preview_cache: dict[str, tuple[Optional[QPixmap], list[dict[str, Any]]]] = {}
        self._active_win_fields: list[dict[str, Any]] = []
        self._tab3_loaded: bool = False
        self._tab4_loaded: bool = False
        self._undo_stack: list[dict[str, Any]] = []
        self._redo_stack: list[dict[str, Any]] = []

        self.setWindowTitle("🎨 Studio Visuel Interface & Coordonnées PDF — GestionDeclarations")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setMinimumSize(1060, 680)
        self.resize(1220, 760)

        self._build_ui()
        QShortcut(QKeySequence.StandardKey.Undo, self).activated.connect(self._undo)
        QShortcut(QKeySequence.StandardKey.Redo, self).activated.connect(self._redo)
        clamp_dialog_to_screen(self)
        self._populate_all()
        if initial_window:
            self.switch_to_section(3)
            idx_iw = self._cb_win_select.findData(initial_window)
            if idx_iw >= 0:
                self._cb_win_select.setCurrentIndex(idx_iw)
        elif 0 <= initial_tab < self._tabs.count():
            self.switch_to_section(initial_tab)
        else:
            self.switch_to_section(0)

    def switch_to_section(self, tab_idx: int) -> None:
        """Affiche la section demandée et met à jour le titre et l'en-tête de la fenêtre."""
        if not (0 <= tab_idx < self._tabs.count()):
            tab_idx = 0
        self._tabs.setCurrentIndex(tab_idx)
        title, subtitle = self._SECTION_META.get(
            tab_idx,
            ("🎨 Studio Visuel Interface", "Personnalisez l'interface et les formulaires PDF."),
        )
        self.setWindowTitle(f"{title} — Studio Interface")
        if hasattr(self, "_hdr_label"):
            self._hdr_label.setText(
                f"<b>{title}</b>  "
                f"<span style='color:#64748B; font-size:9.5pt;'>{subtitle}</span>"
            )
        self._on_main_tab_changed(tab_idx)

    # ── Construction UI ───────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setContentsMargins(12, 12, 12, 12)
        vl.setSpacing(10)

        self._hdr_label = QLabel(
            "<b>🎨 Studio Visuel Interface & Coordonnées PDF</b>  "
            "<span style='color:#64748B; font-size:9.5pt;'>"
            "Déplacez vos champs à la souris, prévisualisez vos fenêtres en direct et calibrez vos PDF officiels."
            "</span>"
        )
        self._hdr_label.setWordWrap(True)
        self._hdr_label.setStyleSheet("font-size:11pt;")
        vl.addWidget(self._hdr_label)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_tab_pdf(), "🎯 Coordonnées PDF")
        self._tabs.addTab(self._build_tab_sidebar(), "📑 Barre latérale")
        self._tabs.addTab(self._build_tab_custom_tabs(), "✨ Éditeur Visuel Onglets")
        self._tabs.addTab(self._build_tab_windows(), "🪟 Éditeur Visuel Fenêtres")
        self._tabs.addTab(self._build_tab_profiles_theme(), "🎨 Profils & Thème")
        self._tabs.currentChanged.connect(self._on_main_tab_changed)
        if self._single_tab:
            self._tabs.tabBar().setVisible(False)
            self._tabs.setDocumentMode(True)
        vl.addWidget(self._tabs, stretch=1)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        btn_apply = QPushButton("💾 Enregistrer & Appliquer l'interface")
        btn_apply.setStyleSheet(_btn_style(COLORS.get("success", "#10B981"), "#FFFFFF"))
        btn_apply.clicked.connect(self._save_and_apply)
        foot.addWidget(btn_apply)

        btn_exp = QPushButton("📤 Exporter JSON")
        btn_exp.setStyleSheet(_btn_style(COLORS.get("primary", "#2563EB"), "#FFFFFF"))
        btn_exp.clicked.connect(self._export_json)
        foot.addWidget(btn_exp)

        btn_imp = QPushButton("📥 Importer JSON")
        btn_imp.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        btn_imp.clicked.connect(self._import_json)
        foot.addWidget(btn_imp)

        btn_reset = QPushButton("🔄 Réinitialiser par défaut")
        btn_reset.setStyleSheet(_btn_style("#D97706", "#FFFFFF"))
        btn_reset.clicked.connect(self._reset_defaults)
        foot.addWidget(btn_reset)

        self._btn_undo = QPushButton("↩️ Annuler")
        self._btn_undo.setToolTip("Annuler la dernière modification (Ctrl+Z)")
        self._btn_undo.setStyleSheet(_btn_style("#475569", "#FFFFFF"))
        self._btn_undo.setEnabled(False)
        self._btn_undo.clicked.connect(self._undo)
        foot.addWidget(self._btn_undo)

        self._btn_redo = QPushButton("↪️ Rétablir")
        self._btn_redo.setToolTip("Rétablir la modification annulée (Ctrl+Y)")
        self._btn_redo.setStyleSheet(_btn_style("#475569", "#FFFFFF"))
        self._btn_redo.setEnabled(False)
        self._btn_redo.clicked.connect(self._redo)
        foot.addWidget(self._btn_redo)

        foot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        btn_close.clicked.connect(self.close)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    # ── Onglet 1 : Coordonnées PDF ───────────────────────────────────────────
    def _build_tab_pdf(self) -> QWidget:
        host = QWidget()
        vl = QVBoxLayout(host)
        vl.setContentsMargins(0, 0, 0, 0)
        try:
            from pdf_coords_editor_qt import PDFCoordsEditorDialog
            self._pdf_editor = PDFCoordsEditorDialog(host)
            self._pdf_editor.setWindowFlags(Qt.WindowType.Widget)
            self._pdf_editor.coords_saved.connect(self.coords_saved.emit)
            vl.addWidget(self._pdf_editor)
        except Exception as e:
            logger.error(f"UiStudioDialogQt._build_tab_pdf: {e}", exc_info=True)
            lbl = QLabel(f"Impossible de charger l'éditeur de coordonnées PDF : {e}")
            lbl.setWordWrap(True)
            vl.addWidget(lbl)
            self._pdf_editor = None
        return host

    # ── Onglet 2 : Barre latérale ────────────────────────────────────────────
    def _build_tab_sidebar(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(12, 12, 12, 12)
        vl.setSpacing(8)

        info = QLabel(
            "💡 Modifiez l'ordre, les icônes, les intitulés ou masquez les modules de la barre latérale "
            "(« Sociétés » reste toujours visible)."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color:#475569; font-style:italic;")
        vl.addWidget(info)

        bar = QHBoxLayout()
        btn_up = QPushButton("▲ Monter")
        btn_up.setStyleSheet(_btn_style("#2563EB", "#FFFFFF"))
        btn_up.clicked.connect(lambda: self._move_sidebar_row(-1))
        btn_dn = QPushButton("▼ Descendre")
        btn_dn.setStyleSheet(_btn_style("#2563EB", "#FFFFFF"))
        btn_dn.clicked.connect(lambda: self._move_sidebar_row(1))
        bar.addWidget(btn_up)
        bar.addWidget(btn_dn)
        bar.addStretch()
        vl.addLayout(bar)

        self._sb_table = QTableWidget(0, 4)
        self._sb_table.setHorizontalHeaderLabels(["Module (ID)", "Visible", "Icône", "Libellé affiché"])
        self._sb_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._sb_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._sb_table.verticalHeader().setVisible(False)
        apply_table_theme(self._sb_table)
        h = self._sb_table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        vl.addWidget(self._sb_table, stretch=1)
        return w

    # ── Onglet 3 : Éditeur Visuel Drag & Drop d'Onglets Personnalisés ────────
    def _build_tab_custom_tabs(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(10, 10, 10, 10)
        vl.setSpacing(8)

        # Barre supérieure : sélecteur d'onglet + propriétés rapides + palette de widgets
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(QLabel("<b>Onglet :</b>"))
        self._ct_list = QListWidget()
        self._ct_list.setMaximumHeight(92)
        self._ct_list.setMaximumWidth(230)
        self._ct_list.currentRowChanged.connect(self._on_ct_selected)
        top.addWidget(self._ct_list)

        v_ct_btns = QVBoxLayout()
        btn_add_ct = QPushButton("➕ Nouvel onglet")
        btn_add_ct.setStyleSheet(_btn_style("#10B981", "#FFFFFF"))
        btn_add_ct.clicked.connect(self._add_custom_tab)
        btn_dup_ct = QPushButton("📋 Dupliquer")
        btn_dup_ct.setStyleSheet(_btn_style("#2563EB", "#FFFFFF"))
        btn_dup_ct.clicked.connect(self._dup_custom_tab)
        btn_del_ct = QPushButton("🗑️ Supprimer")
        btn_del_ct.setStyleSheet(_btn_style("#DC2626", "#FFFFFF"))
        btn_del_ct.clicked.connect(self._del_custom_tab)
        self._btn_del_ct = btn_del_ct
        v_ct_btns.addWidget(btn_add_ct)
        v_ct_btns.addWidget(btn_dup_ct)
        v_ct_btns.addWidget(btn_del_ct)
        top.addLayout(v_ct_btns)

        grp_prop = QGroupBox("Propriétés onglet")
        gp = QHBoxLayout(grp_prop)
        gp.setSpacing(6)
        self._ed_ct_icon = QLineEdit()
        self._ed_ct_icon.setMaxLength(8)
        self._ed_ct_icon.setFixedWidth(48)
        self._ed_ct_icon.setPlaceholderText("📌 ")
        self._ed_ct_label = QLineEdit()
        self._ed_ct_label.setPlaceholderText("Nom de l'onglet")
        self._cb_ct_scope = QComboBox()
        for code, lbl in SCOPES:
            self._cb_ct_scope.addItem(lbl, userData=code)
        self._chk_ct_visible = QCheckBox("Visible")
        self._chk_ct_visible.setChecked(True)
        btn_prev = QPushButton("👁️ Tester")
        btn_prev.setStyleSheet(_btn_style("#7C3AED", "#FFFFFF"))
        btn_prev.clicked.connect(self._preview_current_ct)
        gp.addWidget(QLabel("Icône:"))
        gp.addWidget(self._ed_ct_icon)
        gp.addWidget(QLabel("Nom:"))
        gp.addWidget(self._ed_ct_label, stretch=1)
        gp.addWidget(self._cb_ct_scope)
        gp.addWidget(self._chk_ct_visible)
        gp.addWidget(btn_prev)
        top.addWidget(grp_prop, stretch=1)
        vl.addLayout(top)

        for sig in (
            self._ed_ct_icon.textChanged,
            self._ed_ct_label.textChanged,
            self._cb_ct_scope.currentIndexChanged,
            self._chk_ct_visible.toggled,
        ):
            sig.connect(self._sync_current_ct_meta)

        # Zone principale 3 colonnes : Palette | Canevas Drag & Drop | Inspecteur champ
        sp = QSplitter(Qt.Orientation.Horizontal)

        # 1. Palette de widgets (grille compacte 2 colonnes + scroll)
        pal = QGroupBox("🧰 Palette (cliquer pour ajouter)")
        pv = QVBoxLayout(pal)
        pv.setSpacing(6)
        pal_scroll = QScrollArea()
        pal_scroll.setWidgetResizable(True)
        pal_scroll.setFrameShape(QFrame.Shape.NoFrame)
        pal_inner = QWidget()
        pg = QGridLayout(pal_inner)
        pg.setContentsMargins(0, 0, 0, 0)
        pg.setSpacing(5)
        for fi_idx, (code, lbl) in enumerate(FIELD_TYPES):
            b = QPushButton(lbl)
            b.setToolTip(f"Ajouter un widget « {lbl} » sur le canevas")
            b.setStyleSheet(_btn_style("#2563EB", "#FFFFFF") + " QPushButton { text-align:left; padding:5px 7px; font-size:8.5pt; }")
            b.clicked.connect(lambda _c=False, ft=code: self._add_ct_field(ft))
            pg.addWidget(b, fi_idx // 2, fi_idx % 2)
        pal_scroll.setWidget(pal_inner)
        pv.addWidget(pal_scroll, stretch=1)

        btn_dup = QPushButton("📋 Dupliquer champ (Ctrl+D)")
        btn_dup.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        btn_dup.clicked.connect(self._dup_selected_field)
        pv.addWidget(btn_dup)
        btn_grid = QPushButton("📐 Grille 2 colonnes")
        btn_grid.setToolTip("Réorganise proprement tous les champs en 2 colonnes alignées")
        btn_grid.setStyleSheet(_btn_style("#475569", "#FFFFFF"))
        btn_grid.clicked.connect(self._auto_arrange_ct_fields)
        pv.addWidget(btn_grid)
        lbl_hint = QLabel("💡 Glissez · Redimensionnez · Clic droit · Ctrl+Molette zoom.")
        lbl_hint.setWordWrap(True)
        lbl_hint.setStyleSheet("color:#64748B; font-size:8pt; font-style:italic;")
        pv.addWidget(lbl_hint)
        sp.addWidget(pal)

        # 2. Canevas visuel Drag & Drop + barre de zoom / grille / alignement
        canvas_box = QWidget()
        cb_vl = QVBoxLayout(canvas_box)
        cb_vl.setContentsMargins(0, 0, 0, 0)
        cb_vl.setSpacing(4)
        z_bar_ct = QHBoxLayout()
        z_bar_ct.setSpacing(4)
        self._lbl_ct_zoom = QLabel("100%")
        self._lbl_ct_zoom.setStyleSheet(f"color:{COLORS['text_secondary']}; font-weight:600; font-size:8.5pt; padding:0 4px;")
        for txt_z, fn_z in [
            ("🔍 −", lambda: self._set_canvas_zoom(self._canvas, self._lbl_ct_zoom, self._canvas._zoom - 0.15)),
            ("100%", lambda: self._set_canvas_zoom(self._canvas, self._lbl_ct_zoom, 1.0)),
            ("🔍 +", lambda: self._set_canvas_zoom(self._canvas, self._lbl_ct_zoom, self._canvas._zoom + 0.15)),
            ("⊡ Ajuster", lambda: self._lbl_ct_zoom.setText(f"{int(self._canvas.fit_to_view() * 100)}%")),
        ]:
            bz = QPushButton(txt_z)
            bz.setStyleSheet(_btn_style(COLORS["bg_secondary"], COLORS["text_primary"]))
            bz.clicked.connect(fn_z)
            z_bar_ct.addWidget(bz)
        z_bar_ct.addWidget(self._lbl_ct_zoom)

        cb_snap_ct = QComboBox()
        cb_snap_ct.setToolTip("Pas de la grille magnétique (déplacement et redimensionnement)")
        for lbl_s, val_s in [("🧲 10px", 10), ("🧲 5px", 5), ("🧲 Libre", 1)]:
            cb_snap_ct.addItem(lbl_s, userData=val_s)
        cb_snap_ct.currentIndexChanged.connect(
            lambda _i, c=cb_snap_ct: setattr(self._canvas, "snap_step", int(c.currentData() or 10))
        )
        z_bar_ct.addWidget(cb_snap_ct)

        for txt_a, tip_a, mode_a in [
            ("⫷", "Aligner à gauche (multi-sélection)", "left"),
            ("⫸", "Aligner à droite (multi-sélection)", "right"),
            ("⫶", "Aligner en haut (multi-sélection)", "top"),
            ("⫯", "Centrer horizontalement", "center_h"),
            ("↔", "Égaliser la largeur", "same_w"),
            ("⇕", "Égaliser la hauteur", "same_h"),
            ("↕", "Répartir verticalement", "dist_v"),
            ("⇔", "Répartir horizontalement", "dist_h"),
        ]:
            ba = QPushButton(txt_a)
            ba.setToolTip(tip_a)
            ba.setStyleSheet(_btn_style(COLORS["bg_secondary"], COLORS["text_primary"]))
            ba.clicked.connect(lambda _c=False, m=mode_a: self._align_ct_fields(m))
            z_bar_ct.addWidget(ba)
        z_bar_ct.addStretch()
        cb_vl.addLayout(z_bar_ct)
        self._canvas = _VisualFormCanvas()
        self._canvas.snap_step = 10
        self._canvas.on_before_change = self._push_undo_snapshot
        self._canvas.on_delete_selected = self._del_selected_field
        self._canvas.on_duplicate_selected = self._dup_selected_field
        self._canvas.on_zoom_changed = lambda z: self._lbl_ct_zoom.setText(f"{int(z * 100)}%")
        self._canvas.on_context_menu = self._show_ct_canvas_context_menu
        cb_vl.addWidget(self._canvas, stretch=1)

        self._lbl_ct_status = QLabel("Flèches : ±2 px · Shift+Flèches : ±10 px · Ctrl+D : Dupliquer · Ctrl+Molette : Zoom · Clic droit : Actions")
        self._lbl_ct_status.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:8pt; padding:2px 4px; background:{COLORS['surface_alt']}; border-radius:4px;")
        cb_vl.addWidget(self._lbl_ct_status)
        sp.addWidget(canvas_box)

        # 3. Inspecteur de propriétés du champ sélectionné (scrollable)
        insp = QGroupBox("⚙️ Propriétés du champ sélectionné")
        insp_vl = QVBoxLayout(insp)
        insp_vl.setContentsMargins(6, 6, 6, 6)
        insp_scroll = QScrollArea()
        insp_scroll.setWidgetResizable(True)
        insp_scroll.setFrameShape(QFrame.Shape.NoFrame)
        insp_inner = QWidget()
        fi = QFormLayout(insp_inner)
        fi.setSpacing(7)
        insp_scroll.setWidget(insp_inner)
        insp_vl.addWidget(insp_scroll)
        self._ed_ct_field_search = QLineEdit()
        self._ed_ct_field_search.setPlaceholderText("🔍 Filtrer les champs…")
        self._ed_ct_field_search.setClearButtonEnabled(True)
        self._ed_ct_field_search.textChanged.connect(self._refresh_ct_field_combo)
        self._cb_ct_field_select = QComboBox()
        self._cb_ct_field_select.setToolTip("Sélectionner directement un champ de l'onglet")
        self._cb_ct_field_select.currentIndexChanged.connect(self._on_ct_field_combo_changed)
        self._ed_f_key = QLineEdit()
        self._ed_f_label = QLineEdit()
        self._cb_f_lbl_pos = QComboBox()
        for pcode, plbl in LABEL_POSITIONS:
            self._cb_f_lbl_pos.addItem(plbl, userData=pcode)
        self._cb_f_type = QComboBox()
        for code, lbl in FIELD_TYPES:
            self._cb_f_type.addItem(lbl, userData=code)
        self._sp_f_x = QSpinBox(); self._sp_f_x.setRange(0, 1200); self._sp_f_x.setSingleStep(10); self._sp_f_x.setSuffix(" px")
        self._sp_f_y = QSpinBox(); self._sp_f_y.setRange(0, 900); self._sp_f_y.setSingleStep(10); self._sp_f_y.setSuffix(" px")
        self._sp_f_w = QSpinBox(); self._sp_f_w.setRange(40, 1100); self._sp_f_w.setSingleStep(10); self._sp_f_w.setSuffix(" px")
        self._sp_f_h = QSpinBox(); self._sp_f_h.setRange(24, 400); self._sp_f_h.setSingleStep(10); self._sp_f_h.setSuffix(" px")
        self._ed_f_def = QLineEdit()
        h_opt = QHBoxLayout()
        h_opt.setSpacing(4)
        self._ed_f_options = QLineEdit()
        self._ed_f_options.setPlaceholderText("Choix1; Choix2 / formule / URL / image / #F8FAFC")
        btn_opt_browse = QPushButton("📁")
        btn_opt_browse.setFixedWidth(32)
        btn_opt_browse.setToolTip("Choisir une image (PNG/JPG/SVG) ou un fichier local")
        btn_opt_browse.setStyleSheet(_btn_style(COLORS["bg_secondary"], COLORS["text_primary"]))
        btn_opt_browse.clicked.connect(self._browse_field_option_file)
        h_opt.addWidget(self._ed_f_options, stretch=1)
        h_opt.addWidget(btn_opt_browse)
        self._ed_f_tooltip = QLineEdit()
        self._ed_f_tooltip.setPlaceholderText("Aide affichée au survol")
        self._chk_f_req = QCheckBox("Champ obligatoire (*)")
        btn_move_f = QPushButton("↪️ Déplacer vers onglet…")
        btn_move_f.setToolTip("Transférer ce champ vers un autre onglet personnalisé")
        btn_move_f.setStyleSheet(_btn_style("#0284C7", "#FFFFFF"))
        btn_move_f.clicked.connect(self._move_selected_field_to_tab)
        btn_del_f = QPushButton("🗑️ Supprimer ce champ")
        btn_del_f.setStyleSheet(_btn_style("#DC2626", "#FFFFFF"))
        btn_del_f.clicked.connect(self._del_selected_field)

        fi.addRow("Rechercher :", self._ed_ct_field_search)
        fi.addRow("Champ cible :", self._cb_ct_field_select)
        fi.addRow("Clé :", self._ed_f_key)
        fi.addRow("Libellé :", self._ed_f_label)
        fi.addRow("Pos. libellé :", self._cb_f_lbl_pos)
        fi.addRow("Type :", self._cb_f_type)
        fi.addRow("Position X :", self._sp_f_x)
        fi.addRow("Position Y :", self._sp_f_y)
        fi.addRow("Largeur :", self._sp_f_w)
        fi.addRow("Hauteur :", self._sp_f_h)
        fi.addRow("Défaut :", self._ed_f_def)
        fi.addRow("Options/Cible :", h_opt)
        fi.addRow("Info-bulle :", self._ed_f_tooltip)
        fi.addRow("", self._chk_f_req)
        fi.addRow("", btn_move_f)
        fi.addRow("", btn_del_f)
        sp.addWidget(insp)

        for sig in (
            self._ed_f_key.textChanged,
            self._ed_f_label.textChanged,
            self._cb_f_lbl_pos.currentIndexChanged,
            self._cb_f_type.currentIndexChanged,
            self._sp_f_x.valueChanged,
            self._sp_f_y.valueChanged,
            self._sp_f_w.valueChanged,
            self._sp_f_h.valueChanged,
            self._ed_f_def.textChanged,
            self._ed_f_options.textChanged,
            self._ed_f_tooltip.textChanged,
            self._chk_f_req.toggled,
        ):
            sig.connect(self._on_field_inspector_changed)

        sp.setSizes([190, 680, 270])
        vl.addWidget(sp, stretch=1)
        return w

    # ── Onglet 4 : Éditeur Visuel de Fenêtres & Colonnes ─────────────────────
    def _build_tab_windows(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(12, 12, 12, 12)
        vl.setSpacing(10)

        sp = QSplitter(Qt.Orientation.Horizontal)

        # Gauche : réglages interactifs
        left = QGroupBox("⚙️ Paramètres de la fenêtre")
        fl = QFormLayout(left)
        fl.setSpacing(10)

        self._cb_win_select = QComboBox()
        self._cb_win_select.setEditable(True)
        self._cb_win_select.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        for key, lbl in CUSTOMIZABLE_WINDOWS:
            self._cb_win_select.addItem(lbl, userData=key)
        le_ws = self._cb_win_select.lineEdit()
        if le_ws is not None:
            le_ws.setPlaceholderText("🔍 Rechercher une fenêtre…")
            le_ws.setClearButtonEnabled(True)
        comp_ws = QCompleter(self._cb_win_select.model(), self._cb_win_select)
        comp_ws.setFilterMode(Qt.MatchFlag.MatchContains)
        comp_ws.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp_ws.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        comp_ws.activated.connect(
            lambda txt: (
                self._cb_win_select.setCurrentIndex(idx_w)
                if (idx_w := self._cb_win_select.findText(txt, Qt.MatchFlag.MatchExactly)) >= 0
                else None
            )
        )
        self._cb_win_select.setCompleter(comp_ws)
        self._cb_win_select.currentIndexChanged.connect(self._on_win_combo_changed)

        self._ed_win_field_search = QLineEdit()
        self._ed_win_field_search.setPlaceholderText("🔍 Filtrer les champs…")
        self._ed_win_field_search.setClearButtonEnabled(True)
        self._ed_win_field_search.textChanged.connect(
            lambda: self._refresh_win_field_combo(self._active_win_fields)
        )
        self._cb_win_field_select = QComboBox()
        self._cb_win_field_select.setToolTip("Sélectionner directement un champ de la fenêtre cible")
        self._cb_win_field_select.currentIndexChanged.connect(self._on_win_field_combo_changed)

        self._ed_win_title = QLineEdit()
        self._ed_win_title.setPlaceholderText("Laisser vide pour le titre par défaut")

        h_w = QHBoxLayout()
        self._sl_win_w = QSlider(Qt.Orientation.Horizontal); self._sl_win_w.setRange(0, 1920); self._sl_win_w.setSingleStep(20)
        self._sp_win_w = QSpinBox(); self._sp_win_w.setRange(0, 3840); self._sp_win_w.setSuffix(" px")
        self._sl_win_w.valueChanged.connect(self._sp_win_w.setValue)
        self._sp_win_w.valueChanged.connect(lambda v: self._sl_win_w.setValue(min(v, 1920)))
        h_w.addWidget(self._sl_win_w, stretch=1); h_w.addWidget(self._sp_win_w)

        h_h = QHBoxLayout()
        self._sl_win_h = QSlider(Qt.Orientation.Horizontal); self._sl_win_h.setRange(0, 1200); self._sl_win_h.setSingleStep(20)
        self._sp_win_h = QSpinBox(); self._sp_win_h.setRange(0, 2160); self._sp_win_h.setSuffix(" px")
        self._sl_win_h.valueChanged.connect(self._sp_win_h.setValue)
        self._sp_win_h.valueChanged.connect(lambda v: self._sl_win_h.setValue(min(v, 1200)))
        h_h.addWidget(self._sl_win_h, stretch=1); h_h.addWidget(self._sp_win_h)

        self._sp_win_font = QSpinBox()
        self._sp_win_font.setRange(0, 18)
        self._sp_win_font.setSuffix(" pt (0 = défaut)")

        self._cols_box = QGroupBox("Colonnes visibles (cliquer pour afficher/masquer)")
        cols_box_vl = QVBoxLayout(self._cols_box)
        cols_box_vl.setContentsMargins(6, 6, 6, 6)
        cols_bar = QHBoxLayout()
        cols_bar.setSpacing(4)
        b_col_all = QPushButton("☑️ Tout afficher")
        b_col_all.setStyleSheet(_btn_style(COLORS["bg_secondary"], COLORS["text_primary"]))
        b_col_all.clicked.connect(lambda: self._set_all_win_cols_visible(True))
        b_col_none = QPushButton("⬜ Tout masquer")
        b_col_none.setStyleSheet(_btn_style(COLORS["bg_secondary"], COLORS["text_primary"]))
        b_col_none.clicked.connect(lambda: self._set_all_win_cols_visible(False))
        cols_bar.addWidget(b_col_all)
        cols_bar.addWidget(b_col_none)
        cols_bar.addStretch()
        cols_box_vl.addLayout(cols_bar)
        cols_scroll = QScrollArea()
        cols_scroll.setWidgetResizable(True)
        cols_scroll.setFrameShape(QFrame.Shape.NoFrame)
        cols_scroll.setMinimumHeight(140)
        cols_inner = QWidget()
        self._cols_layout = QVBoxLayout(cols_inner)
        self._cols_layout.setSpacing(4)
        self._cols_layout.setContentsMargins(2, 2, 2, 2)
        cols_scroll.setWidget(cols_inner)
        cols_box_vl.addWidget(cols_scroll)

        fl.addRow("Fenêtre cible :", self._cb_win_select)
        fl.addRow("Filtrer champ :", self._ed_win_field_search)
        fl.addRow("Champ cible :", self._cb_win_field_select)
        fl.addRow("Titre :", self._ed_win_title)
        fl.addRow("Largeur :", h_w)
        fl.addRow("Hauteur :", h_h)
        fl.addRow("Police :", self._sp_win_font)
        fl.addRow(self._cols_box)
        sp.addWidget(left)

        # Droite : canevas visuel chargé automatiquement avec la disposition par défaut des champs de la fenêtre
        right = QGroupBox("👁️ Disposition visuelle des champs (glisser-déposer + clic pour modifier)")
        rv = QVBoxLayout(right)
        rv.setSpacing(6)
        self._win_preview_title = QLabel("  Fenêtre")
        self._win_preview_title.setStyleSheet(
            "background:#1E3A8A; color:white; font-weight:bold; padding:6px 10px; border-radius:6px;"
        )
        rv.addWidget(self._win_preview_title)

        # Barre de navigation entre les sous-onglets internes de la fenêtre (si QTabWidget présent)
        self._win_subtabs_bar = QWidget()
        self._win_subtabs_layout = QHBoxLayout(self._win_subtabs_bar)
        self._win_subtabs_layout.setContentsMargins(0, 0, 0, 0)
        self._win_subtabs_layout.setSpacing(6)
        self._win_subtabs_bar.setVisible(False)
        rv.addWidget(self._win_subtabs_bar)

        z_bar_w = QHBoxLayout()
        z_bar_w.setSpacing(4)
        self._lbl_win_zoom = QLabel("100%")
        self._lbl_win_zoom.setStyleSheet("color:#475569; font-weight:600; font-size:8.5pt; padding:0 4px;")
        for txt_z, fn_z in [
            ("🔍 −", lambda: self._set_canvas_zoom(self._win_canvas, self._lbl_win_zoom, self._win_canvas._zoom - 0.15)),
            ("100%", lambda: self._set_canvas_zoom(self._win_canvas, self._lbl_win_zoom, 1.0)),
            ("🔍 +", lambda: self._set_canvas_zoom(self._win_canvas, self._lbl_win_zoom, self._win_canvas._zoom + 0.15)),
            ("⊡ Ajuster", lambda: self._lbl_win_zoom.setText(f"{int(self._win_canvas.fit_to_view() * 100)}%")),
            ("🔄 Recapturer", self._refresh_win_live_preview),
            ("👁️ Aperçu réel", self._preview_selected_window_live),
        ]:
            bz = QPushButton(txt_z)
            bz.setStyleSheet(_btn_style(COLORS["bg_secondary"], COLORS["text_primary"]))
            bz.clicked.connect(fn_z)
            z_bar_w.addWidget(bz)
        z_bar_w.addWidget(self._lbl_win_zoom)
        cb_snap_w = QComboBox()
        cb_snap_w.setToolTip("Pas de la grille magnétique (déplacement et redimensionnement)")
        for lbl_s, val_s in [("🧲 2px", 2), ("🧲 5px", 5), ("🧲 10px", 10), ("🧲 Libre", 1)]:
            cb_snap_w.addItem(lbl_s, userData=val_s)
        cb_snap_w.currentIndexChanged.connect(
            lambda _i, c=cb_snap_w: setattr(self._win_canvas, "snap_step", int(c.currentData() or 2))
        )
        z_bar_w.addWidget(cb_snap_w)

        for txt_a, tip_a, mode_a in [
            ("⫷", "Aligner à gauche (multi-sélection)", "left"),
            ("⫸", "Aligner à droite (multi-sélection)", "right"),
            ("⫶", "Aligner en haut (multi-sélection)", "top"),
            ("⫯", "Centrer horizontalement", "center_h"),
            ("↔", "Égaliser la largeur", "same_w"),
            ("⇕", "Égaliser la hauteur", "same_h"),
            ("↕", "Répartir verticalement", "dist_v"),
            ("⇔", "Répartir horizontalement", "dist_h"),
        ]:
            ba = QPushButton(txt_a)
            ba.setToolTip(tip_a)
            ba.setStyleSheet(_btn_style(COLORS["bg_secondary"], COLORS["text_primary"]))
            ba.clicked.connect(lambda _c=False, m=mode_a: self._align_win_fields(m))
            z_bar_w.addWidget(ba)
        z_bar_w.addStretch()
        rv.addLayout(z_bar_w)

        self._win_canvas = _VisualFormCanvas()
        self._win_canvas.snap_step = 2
        self._win_canvas.on_drop = self._on_win_canvas_drop
        self._win_canvas.on_before_change = self._push_undo_snapshot
        self._win_canvas.on_delete_selected = self._toggle_hide_selected_win_field
        self._win_canvas.on_zoom_changed = lambda z: self._lbl_win_zoom.setText(f"{int(z * 100)}%")
        self._win_canvas.on_context_menu = self._show_win_canvas_context_menu
        rv.addWidget(self._win_canvas, stretch=1)

        self._lbl_win_status = QLabel("Flèches : ±2 px · Shift+Flèches : ±10 px · Suppr : Masquer/Afficher · Ctrl+Molette : Zoom · Clic droit : Actions")
        self._lbl_win_status.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:8pt; padding:2px 4px; background:{COLORS['surface_alt']}; border-radius:4px;")
        rv.addWidget(self._lbl_win_status)

        # Mini-inspecteur du champ sélectionné sur la fenêtre
        w_insp = QHBoxLayout()
        w_insp.setSpacing(6)
        self._ed_wf_label = QLineEdit()
        self._ed_wf_label.setPlaceholderText("Libellé du champ")
        self._cb_wf_lbl_pos = QComboBox()
        for pcode, plbl in LABEL_POSITIONS:
            self._cb_wf_lbl_pos.addItem(plbl, userData=pcode)
        self._cb_wf_lbl_pos.setToolTip("Position du libellé du champ")
        self._chk_wf_vis = QCheckBox("Visible")
        self._chk_wf_vis.setChecked(True)
        self._sp_wf_x = QSpinBox(); self._sp_wf_x.setRange(0, 1400); self._sp_wf_x.setSingleStep(10); self._sp_wf_x.setPrefix("X:")
        self._sp_wf_y = QSpinBox(); self._sp_wf_y.setRange(0, 1000); self._sp_wf_y.setSingleStep(10); self._sp_wf_y.setPrefix("Y:")
        self._sp_wf_w = QSpinBox(); self._sp_wf_w.setRange(24, 1200); self._sp_wf_w.setSingleStep(10); self._sp_wf_w.setPrefix("L:")
        self._sp_wf_h = QSpinBox(); self._sp_wf_h.setRange(18, 800); self._sp_wf_h.setSingleStep(4); self._sp_wf_h.setPrefix("H:")
        self._cb_wf_target_tab = QComboBox()
        self._cb_wf_target_tab.setToolTip("Déplacer ce champ vers un autre onglet interne de la fenêtre")
        self._cb_wf_target_tab.setVisible(False)
        btn_wf_reset = QPushButton("🔄 Défaut")
        btn_wf_reset.setToolTip("Recharger la disposition par défaut des champs de cette fenêtre")
        btn_wf_reset.setStyleSheet(_btn_style("#D97706", "#FFFFFF"))
        btn_wf_reset.clicked.connect(self._reset_selected_window_fields)
        for widget_i in (self._ed_wf_label, self._cb_wf_lbl_pos, self._chk_wf_vis, self._sp_wf_x, self._sp_wf_y, self._sp_wf_w, self._sp_wf_h, self._cb_wf_target_tab, btn_wf_reset):
            w_insp.addWidget(widget_i)
        rv.addLayout(w_insp)

        for sig_wf in (
            self._ed_wf_label.textChanged,
            self._cb_wf_lbl_pos.currentIndexChanged,
            self._chk_wf_vis.toggled,
            self._sp_wf_x.valueChanged,
            self._sp_wf_y.valueChanged,
            self._sp_wf_w.valueChanged,
            self._sp_wf_h.valueChanged,
            self._cb_wf_target_tab.currentIndexChanged,
        ):
            sig_wf.connect(self._on_win_field_inspector_changed)
        self._ed_wf_label.editingFinished.connect(self._refresh_win_live_preview)
        self._cb_wf_lbl_pos.currentIndexChanged.connect(self._refresh_win_live_preview)
        self._chk_wf_vis.toggled.connect(self._refresh_win_live_preview)
        self._sp_wf_x.editingFinished.connect(self._refresh_win_live_preview)
        self._sp_wf_y.editingFinished.connect(self._refresh_win_live_preview)
        self._sp_wf_w.editingFinished.connect(self._refresh_win_live_preview)
        self._sp_wf_h.editingFinished.connect(self._refresh_win_live_preview)
        self._cb_wf_target_tab.currentIndexChanged.connect(self._refresh_win_live_preview)

        sp.addWidget(right)
        sp.setSizes([380, 740])
        vl.addWidget(sp, stretch=1)

        for sig in (
            self._ed_win_title.textChanged,
            self._sp_win_w.valueChanged,
            self._sp_win_h.valueChanged,
            self._sp_win_font.valueChanged,
        ):
            sig.connect(self._store_selected_window_cfg)
        return w

    # ── Onglet 5 : Profils par Rôle, Thème Cabinet & Sync Multi-postes ───────
    def _build_tab_profiles_theme(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(12)

        # 1. Profils par rôle
        grp_prof = QGroupBox("👥 Profils d'interface par rôle / poste")
        pv = QVBoxLayout(grp_prof)
        pv.setSpacing(8)
        lbl_p = QLabel(
            "Enregistrez plusieurs variantes de mise en page (ex. vue simplifiée « Saisie » vs vue complète « Comptable / Admin ») "
            "et basculez d'un clic."
        )
        lbl_p.setWordWrap(True)
        lbl_p.setStyleSheet("color:#475569; font-style:italic;")
        pv.addWidget(lbl_p)

        h_prof = QHBoxLayout()
        h_prof.setSpacing(6)
        self._cb_profile = QComboBox()
        self._cb_profile.setMinimumWidth(240)
        h_prof.addWidget(QLabel("<b>Profil :</b>"))
        h_prof.addWidget(self._cb_profile, stretch=1)
        for txt_b, col_b, fn_b in [
            ("➕ Nouveau", "#10B981", self._add_role_profile),
            ("💾 Sauver dedans", "#2563EB", self._save_into_role_profile),
            ("✅ Charger / Activer", "#7C3AED", self._load_role_profile),
            ("🗑️ Supprimer", "#DC2626", self._delete_role_profile),
        ]:
            bp = QPushButton(txt_b)
            bp.setStyleSheet(_btn_style(col_b, "#FFFFFF"))
            bp.clicked.connect(fn_b)
            h_prof.addWidget(bp)
        pv.addLayout(h_prof)
        vl.addWidget(grp_prof)

        # 2. Thème & Densité cabinet
        grp_th = QGroupBox("🎨 Thème visuel & Densité des formulaires")
        fl_th = QFormLayout(grp_th)
        fl_th.setSpacing(10)

        self._cb_density = QComboBox()
        self._cb_density.addItem("Compact (espacement réduit — idéal petits écrans)", userData="compact")
        self._cb_density.addItem("Normal (équilibré par défaut)", userData="normal")
        self._cb_density.addItem("Confort (espacement aéré)", userData="comfort")
        self._cb_density.currentIndexChanged.connect(self._store_theme_cfg)

        self._sp_global_font = QSpinBox()
        self._sp_global_font.setRange(0, 16)
        self._sp_global_font.setSpecialValueText("Défaut (système)")
        self._sp_global_font.setSuffix(" pt")
        self._sp_global_font.valueChanged.connect(self._store_theme_cfg)

        h_acc = QHBoxLayout()
        h_acc.setSpacing(6)
        self._ed_accent = QLineEdit()
        self._ed_accent.setPlaceholderText("#2563EB (vide = défaut)")
        self._ed_accent.setMaximumWidth(140)
        self._ed_accent.textChanged.connect(self._store_theme_cfg)
        h_acc.addWidget(self._ed_accent)
        for name_c, hex_c in [
            ("Bleu", "#2563EB"),
            ("Émeraude", "#059669"),
            ("Indigo", "#4F46E5"),
            ("Sarcelle", "#0F766E"),
            ("Bordeaux", "#BE123C"),
            ("Ardoise", "#334155"),
        ]:
            bc = QPushButton(name_c)
            bc.setStyleSheet(_btn_style(hex_c, "#FFFFFF"))
            bc.clicked.connect(lambda _c=False, hx=hex_c: self._ed_accent.setText(hx))
            h_acc.addWidget(bc)
        btn_pick = QPushButton("🎨 Choisir…")
        btn_pick.setStyleSheet(_btn_style(COLORS["bg_secondary"], COLORS["text_primary"]))
        btn_pick.clicked.connect(self._pick_accent_color)
        h_acc.addWidget(btn_pick)
        h_acc.addStretch()

        fl_th.addRow("Densité formulaires :", self._cb_density)
        fl_th.addRow("Police globale :", self._sp_global_font)
        fl_th.addRow("Couleur d'accent :", h_acc)
        vl.addWidget(grp_th)

        # 3. Partage & Synchronisation PostgreSQL cabinet
        grp_sync = QGroupBox("☁️ Partage multi-postes (Base de données du cabinet)")
        sv = QVBoxLayout(grp_sync)
        sv.setSpacing(8)
        lbl_s = QLabel(
            "Publiez votre configuration Studio Interface dans la base de données PostgreSQL/SQLite du cabinet "
            "afin que tous les postes puissent la charger en un clic."
        )
        lbl_s.setWordWrap(True)
        lbl_s.setStyleSheet("color:#475569; font-style:italic;")
        sv.addWidget(lbl_s)
        h_sync = QHBoxLayout()
        h_sync.setSpacing(8)
        btn_push_db = QPushButton("☁️ Publier vers la base cabinet")
        btn_push_db.setStyleSheet(_btn_style("#0284C7", "#FFFFFF"))
        btn_push_db.clicked.connect(self._sync_push_db)
        btn_pull_db = QPushButton("⬇️ Charger depuis la base cabinet")
        btn_pull_db.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        btn_pull_db.clicked.connect(self._sync_pull_db)
        h_sync.addWidget(btn_push_db)
        h_sync.addWidget(btn_pull_db)
        h_sync.addStretch()
        sv.addLayout(h_sync)
        vl.addWidget(grp_sync)
        vl.addStretch()
        return w

    def _populate_profiles_theme(self) -> None:
        if not hasattr(self, "_cb_profile"):
            return
        self._loading_theme = True
        try:
            self._cb_profile.blockSignals(True)
            self._cb_profile.clear()
            profs = self._layout_data.get("role_profiles") or {}
            preset_names = ["default", "saisie", "comptable", "admin"]
            all_names = list(preset_names)
            for k in profs:
                if k not in all_names:
                    all_names.append(str(k))
            pretty = {
                "default": "Défaut (Complet)",
                "saisie": "Saisie / Secrétaire",
                "comptable": "Comptable",
                "admin": "Administrateur",
            }
            for nm in all_names:
                mark = " ★" if nm in profs else ""
                self._cb_profile.addItem(f"{pretty.get(nm, nm)}{mark}", userData=nm)
            act = str(self._layout_data.get("active_profile") or "default")
            idx_a = self._cb_profile.findData(act)
            if idx_a >= 0:
                self._cb_profile.setCurrentIndex(idx_a)
            self._cb_profile.blockSignals(False)

            th = self._layout_data.get("theme") or {}
            idx_d = self._cb_density.findData(th.get("density", "normal"))
            self._cb_density.setCurrentIndex(idx_d if idx_d >= 0 else 1)
            self._sp_global_font.setValue(int(th.get("global_font_size", 0) or 0))
            self._ed_accent.setText(str(th.get("accent_color", "") or ""))
        finally:
            self._loading_theme = False

    def _store_theme_cfg(self, *_args) -> None:
        if getattr(self, "_loading_theme", False):
            return
        self._layout_data["theme"] = {
            "density": self._cb_density.currentData() or "normal",
            "global_font_size": self._sp_global_font.value(),
            "accent_color": self._ed_accent.text().strip(),
        }

    def _pick_accent_color(self) -> None:
        from PySide6.QtWidgets import QColorDialog
        cur = QColor(self._ed_accent.text().strip() or COLORS.get("primary", "#2563EB"))
        col = QColorDialog.getColor(cur, self, "Couleur d'accent du cabinet")
        if col.isValid():
            self._ed_accent.setText(col.name().upper())

    def _add_role_profile(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "Nouveau profil", "Nom du profil (ex: stagiaire, audit) :")
        if not ok or not name.strip():
            return
        pid = name.strip().lower().replace(" ", "_")
        self._collect_all()
        profs = self._layout_data.setdefault("role_profiles", {})
        profs[pid] = {
            "sidebar": copy.deepcopy(self._layout_data.get("sidebar", [])),
            "windows": copy.deepcopy(self._layout_data.get("windows", {})),
            "theme": copy.deepcopy(self._layout_data.get("theme", {})),
        }
        self._layout_data["active_profile"] = pid
        self._populate_profiles_theme()
        styled_info(self, "Profil créé", f"Le profil « {pid} » a été créé avec la disposition actuelle.")

    def _save_into_role_profile(self) -> None:
        pid = str(self._cb_profile.currentData() or "default")
        self._collect_all()
        profs = self._layout_data.setdefault("role_profiles", {})
        profs[pid] = {
            "sidebar": copy.deepcopy(self._layout_data.get("sidebar", [])),
            "windows": copy.deepcopy(self._layout_data.get("windows", {})),
            "theme": copy.deepcopy(self._layout_data.get("theme", {})),
        }
        self._layout_data["active_profile"] = pid
        self._populate_profiles_theme()
        styled_info(self, "Profil enregistré", f"La disposition courante a été sauvegardée dans le profil « {pid} ».")

    def _load_role_profile(self) -> None:
        pid = str(self._cb_profile.currentData() or "default")
        profs = self._layout_data.get("role_profiles") or {}
        if pid not in profs:
            styled_info(self, "Profil vide", f"Le profil « {pid} » n'a pas encore été enregistré. Cliquez d'abord sur « 💾 Sauver dedans ».")
            return
        self._push_undo_snapshot()
        snap = profs[pid]
        if snap.get("sidebar"):
            self._layout_data["sidebar"] = copy.deepcopy(snap["sidebar"])
        if snap.get("windows"):
            self._layout_data["windows"] = copy.deepcopy(snap["windows"])
        if snap.get("theme"):
            self._layout_data["theme"] = copy.deepcopy(snap["theme"])
        self._layout_data["active_profile"] = pid
        self._preview_cache.clear()
        self._populate_all()
        styled_info(self, "Profil activé", f"Le profil « {pid} » est chargé. Cliquez sur « 💾 Enregistrer & Appliquer » pour le valider.")

    def _delete_role_profile(self) -> None:
        pid = str(self._cb_profile.currentData() or "default")
        profs = self._layout_data.get("role_profiles") or {}
        if pid not in profs:
            return
        if not styled_question(self, "Supprimer le profil", f"Supprimer les réglages enregistrés du profil « {pid} » ?"):
            return
        profs.pop(pid, None)
        if self._layout_data.get("active_profile") == pid:
            self._layout_data["active_profile"] = "default"
        self._populate_profiles_theme()

    def _sync_push_db(self) -> None:
        mw = self.parent()
        db = getattr(mw, "db_manager", None) if mw is not None else None
        pid = str(self._cb_profile.currentData() or "default")
        if sync_layout_to_db(db, self._collect_all(), profile_name=pid):
            styled_info(self, "Synchronisation réussie ☁️", f"Le profil « {pid} » a été publié dans la base du cabinet.")
        else:
            styled_critical(self, "Base indisponible", "Aucune connexion base de données active pour synchroniser le profil.")

    def _sync_pull_db(self) -> None:
        mw = self.parent()
        db = getattr(mw, "db_manager", None) if mw is not None else None
        pid = str(self._cb_profile.currentData() or "default")
        loaded = load_layout_from_db(db, profile_name=pid)
        if loaded is None:
            styled_info(self, "Aucun profil en base", f"Aucun profil « {pid} » trouvé dans la base de données du cabinet.")
            return
        self._push_undo_snapshot()
        self._preview_cache.clear()
        self._layout_data = save_ui_layout(loaded, path=self._layout_path)
        self._populate_all()
        self.layout_applied.emit()
        styled_info(self, "Profil chargé ⬇️", f"Le profil « {pid} » a été récupéré depuis la base et appliqué.")

    def _set_canvas_zoom(self, canvas: _VisualFormCanvas, lbl: QLabel, factor: float) -> None:
        z = canvas.set_zoom(factor)
        lbl.setText(f"{int(z * 100)}%")

    # ── Historique Annuler / Rétablir (Ctrl+Z / Ctrl+Y) ──────────────────────
    def _refresh_undo_buttons(self) -> None:
        if hasattr(self, "_btn_undo"):
            self._btn_undo.setEnabled(bool(self._undo_stack))
        if hasattr(self, "_btn_redo"):
            self._btn_redo.setEnabled(bool(self._redo_stack))

    def _push_undo_snapshot(self) -> None:
        snap = copy.deepcopy(self._layout_data)
        if self._undo_stack and self._undo_stack[-1] == snap:
            return
        self._undo_stack.append(snap)
        if len(self._undo_stack) > 30:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._refresh_undo_buttons()

    def _restore_layout_snapshot(self, snap: dict[str, Any]) -> None:
        prev_ct_row = self._current_ct_idx
        prev_win_key = self._cb_win_select.currentData() if hasattr(self, "_cb_win_select") else None
        self._layout_data = snap
        self._preview_cache.clear()
        self._populate_all()
        if hasattr(self, "_ct_list") and 0 <= prev_ct_row < self._ct_list.count():
            self._ct_list.setCurrentRow(prev_ct_row)
            self._on_ct_selected(prev_ct_row)
        if prev_win_key and hasattr(self, "_cb_win_select"):
            idx_w = self._cb_win_select.findData(prev_win_key)
            if idx_w >= 0:
                self._cb_win_select.setCurrentIndex(idx_w)
        self._refresh_undo_buttons()

    def _undo(self) -> None:
        if not self._undo_stack:
            return
        self._redo_stack.append(copy.deepcopy(self._layout_data))
        self._restore_layout_snapshot(self._undo_stack.pop())

    def _redo(self) -> None:
        if not self._redo_stack:
            return
        self._undo_stack.append(copy.deepcopy(self._layout_data))
        self._restore_layout_snapshot(self._redo_stack.pop())

    def _apply_alignment(self, fields: list[dict[str, Any]], indices: list[int], mode: str) -> bool:
        valid = [i for i in indices if 0 <= i < len(fields)]
        if len(valid) < 2:
            return False
        self._push_undo_snapshot()
        sel_fields = [fields[i] for i in valid]
        if mode == "left":
            min_x = min(int(f.get("x", 0)) for f in sel_fields)
            for f in sel_fields:
                f["x"] = min_x
        elif mode == "right":
            max_r = max(int(f.get("x", 0)) + int(f.get("w", 280)) for f in sel_fields)
            for f in sel_fields:
                f["x"] = max(0, max_r - int(f.get("w", 280)))
        elif mode == "center_h":
            ref_cx = int(sel_fields[0].get("x", 0)) + int(sel_fields[0].get("w", 280)) // 2
            for f in sel_fields:
                f["x"] = max(0, ref_cx - int(f.get("w", 280)) // 2)
        elif mode == "top":
            min_y = min(int(f.get("y", 0)) for f in sel_fields)
            for f in sel_fields:
                f["y"] = min_y
        elif mode == "same_w":
            ref_w = int(sel_fields[0].get("w", 280))
            for f in sel_fields:
                f["w"] = ref_w
        elif mode == "same_h":
            ref_h = int(sel_fields[0].get("h", 54))
            for f in sel_fields:
                f["h"] = ref_h
        elif mode == "dist_v":
            ordered = sorted(sel_fields, key=lambda f: int(f.get("y", 0)))
            y_cur = int(ordered[0].get("y", 20))
            for f in ordered:
                f["y"] = y_cur
                y_cur += max(28, int(f.get("h", 54))) + 12
        elif mode == "dist_h":
            ordered = sorted(sel_fields, key=lambda f: int(f.get("x", 0)))
            x_cur = int(ordered[0].get("x", 20))
            for f in ordered:
                f["x"] = x_cur
                x_cur += max(40, int(f.get("w", 160))) + 12
        return True

    def _show_ct_canvas_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        sel = self._canvas.selected_indices()
        if sel:
            a_dup = menu.addAction("📋 Dupliquer le champ (Ctrl+D)")
            a_dup.triggered.connect(self._dup_selected_field)
            a_mv = menu.addAction("↪️ Déplacer vers un autre onglet…")
            a_mv.triggered.connect(self._move_selected_field_to_tab)
            if len(sel) >= 2:
                menu.addSeparator()
                m_al = menu.addMenu("📐 Aligner / Répartir")
                for lbl_a, mode_a in [
                    ("⫷ Aligner à gauche", "left"),
                    ("⫸ Aligner à droite", "right"),
                    ("⫶ Aligner en haut", "top"),
                    ("⫯ Centrer horizontalement", "center_h"),
                    ("↔ Égaliser la largeur", "same_w"),
                    ("⇕ Égaliser la hauteur", "same_h"),
                    ("↕ Répartir verticalement", "dist_v"),
                    ("⇔ Répartir horizontalement", "dist_h"),
                ]:
                    act_a = m_al.addAction(lbl_a)
                    act_a.triggered.connect(lambda _c=False, m=mode_a: self._align_ct_fields(m))
            menu.addSeparator()
            a_del = menu.addAction("🗑️ Supprimer le champ (Suppr)")
            a_del.triggered.connect(self._del_selected_field)
        else:
            a_arr = menu.addAction("📐 Réorganiser en grille 2 colonnes")
            a_arr.triggered.connect(self._auto_arrange_ct_fields)
            a_fit = menu.addAction("⊡ Ajuster le zoom")
            a_fit.triggered.connect(lambda: self._lbl_ct_zoom.setText(f"{int(self._canvas.fit_to_view() * 100)}%"))
        menu.exec(global_pos)

    def _show_win_canvas_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        sel = self._win_canvas.selected_indices()
        if sel:
            a_vis = menu.addAction("👁️ Masquer / Afficher le champ (Suppr)")
            a_vis.triggered.connect(self._toggle_hide_selected_win_field)
            if len(sel) >= 2:
                menu.addSeparator()
                m_al = menu.addMenu("📐 Aligner / Répartir")
                for lbl_a, mode_a in [
                    ("⫷ Aligner à gauche", "left"),
                    ("⫸ Aligner à droite", "right"),
                    ("⫶ Aligner en haut", "top"),
                    ("⫯ Centrer horizontalement", "center_h"),
                    ("↔ Égaliser la largeur", "same_w"),
                    ("⇕ Égaliser la hauteur", "same_h"),
                    ("↕ Répartir verticalement", "dist_v"),
                    ("⇔ Répartir horizontalement", "dist_h"),
                ]:
                    act_a = m_al.addAction(lbl_a)
                    act_a.triggered.connect(lambda _c=False, m=mode_a: self._align_win_fields(m))
            menu.addSeparator()
        a_rec = menu.addAction("🔄 Recapturer l'aperçu réel")
        a_rec.triggered.connect(self._refresh_win_live_preview)
        a_res = menu.addAction("↩️ Réinitialiser la disposition par défaut")
        a_res.triggered.connect(self._reset_selected_window_fields)
        menu.exec(global_pos)

    def _set_all_win_cols_visible(self, visible: bool) -> None:
        if not self._win_col_rows:
            return
        self._push_undo_snapshot()
        self._loading_win = True
        try:
            for r in self._win_col_rows:
                r["cb"].setChecked(visible)
        finally:
            self._loading_win = False
        self._store_selected_window_cfg()

    def _align_ct_fields(self, mode: str) -> None:
        fields = self._current_tab_fields()
        indices = self._canvas.selected_indices()
        if self._apply_alignment(fields, indices, mode):
            self._canvas.load_fields(
                fields, self._on_canvas_field_moved, self._on_canvas_field_selected,
                self._selected_field_idx, on_resized=self._on_canvas_field_resized,
            )
            self._load_field_inspector()

    def _align_win_fields(self, mode: str) -> None:
        key = self._cb_win_select.currentData()
        if not key:
            return
        fields = self._active_win_fields if self._active_win_fields else self._get_or_init_window_fields(key)
        indices = self._win_canvas.selected_indices()
        if self._apply_alignment(fields, indices, mode):
            self._win_canvas.load_fields(
                fields, self._on_win_canvas_field_moved, self._on_win_canvas_field_selected,
                self._selected_win_field_idx, on_resized=self._on_win_canvas_field_resized,
            )
            self._load_win_field_inspector()
            self._refresh_win_live_preview()

    def _toggle_hide_selected_win_field(self) -> None:
        key = self._cb_win_select.currentData()
        if not key:
            return
        fields = self._active_win_fields if self._active_win_fields else self._get_or_init_window_fields(key)
        indices = self._win_canvas.selected_indices() or ([self._selected_win_field_idx] if self._selected_win_field_idx >= 0 else [])
        valid = [i for i in indices if 0 <= i < len(fields)]
        if not valid:
            return
        self._push_undo_snapshot()
        for i in valid:
            fields[i]["visible"] = not bool(fields[i].get("visible", True))
        self._load_win_field_inspector()
        self._refresh_win_live_preview()

    def _on_canvas_field_resized(self, idx: int, w: int, h: int) -> None:
        fields = self._current_tab_fields()
        if 0 <= idx < len(fields):
            fields[idx]["w"] = w
            fields[idx]["h"] = h
            if idx == self._selected_field_idx:
                self._loading_field = True
                try:
                    self._sp_f_w.setValue(w)
                    self._sp_f_h.setValue(h)
                finally:
                    self._loading_field = False

    def _on_win_canvas_field_resized(self, idx: int, w: int, h: int) -> None:
        key = self._cb_win_select.currentData()
        if not key:
            return
        fields = self._active_win_fields if self._active_win_fields else self._get_or_init_window_fields(key)
        if 0 <= idx < len(fields):
            fields[idx]["w"] = w
            fields[idx]["h"] = h
            self._win_moved_pending = True
            if idx == self._selected_win_field_idx:
                self._loading_win_field = True
                try:
                    self._sp_wf_w.setValue(w)
                    self._sp_wf_h.setValue(h)
                    if hasattr(self, "_lbl_win_status"):
                        f = fields[idx]
                        self._lbl_win_status.setText(
                            f"Sélection : {f.get('label') or f.get('key')}  |  "
                            f"X={int(f.get('x', 0))}  Y={int(f.get('y', 0))}  "
                            f"L={w}  H={h}  |  "
                            "Flèches ±2px · Shift+Flèches ±10px · Ctrl+Molette Zoom · Clic droit Menu"
                        )
                finally:
                    self._loading_win_field = False

    def _on_main_tab_changed(self, idx: int) -> None:
        if idx == 2 and not self._tab3_loaded:
            self._tab3_loaded = True
            self._populate_ct_list()
        elif idx == 3 and not self._tab4_loaded:
            self._tab4_loaded = True
            self._load_selected_window_cfg()

    # ── Population & Synchronisation ─────────────────────────────────────────
    def _populate_all(self) -> None:
        self._populate_sidebar_table()
        self._populate_profiles_theme()
        self._tab3_loaded = False
        self._tab4_loaded = False
        cur_t = self._tabs.currentIndex() if hasattr(self, "_tabs") else 0
        if cur_t == 2:
            self._tab3_loaded = True
            self._populate_ct_list()
        elif cur_t == 3:
            self._tab4_loaded = True
            self._load_selected_window_cfg()

    def _populate_sidebar_table(self) -> None:
        t = self._sb_table
        t.setRowCount(0)
        for item in self._layout_data.get("sidebar", []):
            r = t.rowCount()
            t.insertRow(r)
            nid = item["id"]
            it_id = QTableWidgetItem(nid)
            it_id.setFlags(it_id.flags() & ~Qt.ItemFlag.ItemIsEditable)
            t.setItem(r, 0, it_id)

            it_vis = QTableWidgetItem("")
            flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
            if nid != "societes":
                flags |= Qt.ItemFlag.ItemIsUserCheckable
            it_vis.setFlags(flags)
            it_vis.setCheckState(Qt.CheckState.Checked if item.get("visible", True) else Qt.CheckState.Unchecked)
            t.setItem(r, 1, it_vis)
            t.setItem(r, 2, QTableWidgetItem(item.get("icon", "")))
            t.setItem(r, 3, QTableWidgetItem(item.get("label", nid)))

    def _move_sidebar_row(self, delta: int) -> None:
        t = self._sb_table
        r = t.currentRow()
        if r < 0:
            return
        nr = r + delta
        if nr < 0 or nr >= t.rowCount():
            return

        def _read_cell(row_i: int, col_i: int):
            it_x = t.item(row_i, col_i)
            if it_x is not None:
                return (it_x.text(), it_x.checkState(), it_x.flags())
            return ("", Qt.CheckState.Checked, Qt.ItemFlag.ItemIsEnabled)

        row_data = [_read_cell(r, c) for c in range(4)]
        other_data = [_read_cell(nr, c) for c in range(4)]
        for c in range(4):
            for row_i, src in ((r, other_data[c]), (nr, row_data[c])):
                it = QTableWidgetItem(src[0])
                it.setFlags(src[2])
                if c == 1:
                    it.setCheckState(src[1])
                t.setItem(row_i, c, it)
        t.selectRow(nr)

    def _collect_sidebar(self) -> list[dict[str, Any]]:
        res: list[dict[str, Any]] = []
        t = self._sb_table
        for r in range(t.rowCount()):
            it0, it1, it2, it3 = t.item(r, 0), t.item(r, 1), t.item(r, 2), t.item(r, 3)
            nid = it0.text().strip() if it0 is not None else ""
            if not nid:
                continue
            res.append({
                "id": nid,
                "visible": True if nid == "societes" else (it1.checkState() == Qt.CheckState.Checked if it1 is not None else True),
                "icon": it2.text() if it2 is not None else "",
                "label": (it3.text().strip() if it3 is not None else "") or nid,
            })
        return res

    # ── Capture fidèle des vraies fenêtres et onglets Qt ─────────────────────
    def _capture_real_tab_preview(self, tab_id: str) -> tuple[Optional[QPixmap], list[dict[str, Any]]]:
        ck = f"tab:{tab_id}"
        if ck in self._preview_cache:
            return self._preview_cache[ck]
        mw = self.parent()
        target_w: Optional[QWidget] = None
        if mw is not None:
            if tab_id == "societes" and isinstance(getattr(mw, "_societes_placeholder", None), QWidget):
                target_w = getattr(mw, "_societes_placeholder")
            elif isinstance(getattr(mw, "_decl_widgets", None), dict):
                id_to_tab = {
                    "retenues": "Retenues",
                    "tfp": "TFP / FOPROLOS",
                    "dc": "Droit Conso.",
                    "tva": "TVA",
                    "autres": "Autres taxes CA",
                    "factures": "Factures",
                    "municipales": "Taxes Munic.",
                    "recap": "Récapitulatif",
                }
                tname = id_to_tab.get(tab_id)
                decl_ws = getattr(mw, "_decl_widgets")
                if tname and tname in decl_ws and isinstance(decl_ws[tname], QWidget):
                    target_w = decl_ws[tname]
        if target_w is None:
            res: tuple[Optional[QPixmap], list[dict[str, Any]]] = (None, [])
            self._preview_cache[ck] = res
            return res
        try:
            pm, real_fields = _capture_widget_snapshot(target_w, QSize(900, 560))
            res = (pm, real_fields)
        except Exception as e:
            logger.debug(f"_capture_real_tab_preview({tab_id}): {e}")
            res = (None, [])
        self._preview_cache[ck] = res
        return res

    def _capture_real_window_preview(
        self, win_key: str, subtab_idx: int = 0
    ) -> tuple[Optional[QPixmap], list[dict[str, Any]]]:
        ck = f"win:{win_key}:tab:{subtab_idx}"
        if ck in self._preview_cache:
            return self._preview_cache[ck]
        mw = self.parent()
        db = getattr(mw, "db_manager", None) if mw is not None else None
        soc_id = (
            getattr(mw, "current_societe_id", None) or getattr(mw, "_current_societe_id", None)
            if mw is not None else None
        )
        decl_id = int(
            (getattr(mw, "current_declaration_id", None) or getattr(mw, "_current_declaration_id", None) or 0)
            if mw is not None else 0
        )

        if win_key == "MainWindow":
            self._win_subtabs_cache[win_key] = []
            if isinstance(mw, QWidget):
                try:
                    pm, real_fields = _capture_widget_snapshot(mw)
                    res: tuple[Optional[QPixmap], list[dict[str, Any]]] = (pm, real_fields)
                    self._preview_cache[ck] = res
                    return res
                except Exception as e:
                    logger.debug(f"_capture_real_window_preview(MainWindow): {e}")
            return (None, [])

        import ui_studio_manager as _mgr
        tmp_w: Optional[QWidget] = None
        _mgr._SUPPRESS_AUTO_CUSTOMIZE = True
        try:
            if win_key == "SocieteDialog":
                from tabs_qt.societes_tab_qt import SocieteDialog
                tmp_w = SocieteDialog(None, db)
            elif win_key == "TiersCreateDialogQt":
                from tiers_dialogs_qt import TiersCreateDialogQt
                tmp_w = TiersCreateDialogQt(None, db, societe_id=soc_id)
            elif win_key == "AchatFactureDialogQt":
                from achat_facture_dialog_qt import AchatFactureDialogQt
                tmp_w = AchatFactureDialogQt(None, db, decl_id)
            elif win_key == "VenteFactureDialogQt":
                from vente_facture_dialog_qt import VenteFactureDialogQt
                tmp_w = VenteFactureDialogQt(None, db, decl_id)
            elif win_key == "TejExportDialog":
                from export_tej import TejExportDialog
                tmp_w = TejExportDialog(None, db, decl_id)
            elif win_key == "PaieDialogQt":
                from paie_dialog_qt import PaieDialogQt
                tmp_w = PaieDialogQt(None, db, decl_id)
            elif win_key == "IrppIsAcomptesDialogQt":
                from irpp_is_acomptes_dialog_qt import IrppIsAcomptesDialogQt
                tmp_w = IrppIsAcomptesDialogQt(None, db, societe_id=soc_id)
            elif win_key == "EtatResultatDialogQt":
                from etat_resultat_dialog_qt import EtatResultatDialogQt
                tmp_w = EtatResultatDialogQt(None, db, societe_id=soc_id)

            if tmp_w is not None:
                # Appliquer la personnalisation EN COURS (non encore enregistrée) sur le dialogue propre
                try:
                    apply_window_customization(tmp_w, win_key, layout=self._layout_data)
                except Exception as e_ap:
                    logger.debug(f"apply_window_customization preview({win_key}): {e_ap}")
                tw = tmp_w.findChild(QTabWidget)
                if tw is not None and tw.count() > 1:
                    for i in range(tw.count()):
                        tw.setTabVisible(i, True)
                    self._win_subtabs_cache[win_key] = [tw.tabText(i) for i in range(tw.count())]
                    tw.setCurrentIndex(max(0, min(subtab_idx, tw.count() - 1)))
                else:
                    self._win_subtabs_cache[win_key] = []
                # Sur TiersCreateDialogQt (onglet Identité), afficher les 2 blocs PP (CIN/Date naiss.) et PM (MF)
                # pour que tous les champs soient visibles et personnalisables simultanément dans le Studio
                if win_key == "TiersCreateDialogQt" and subtab_idx == 0:
                    for _cname in ("_w_pp_container", "_w_mf_container"):
                        _cw = getattr(tmp_w, _cname, None)
                        if isinstance(_cw, QWidget):
                            _cw.setVisible(True)
                pm, real_fields = _capture_widget_snapshot(tmp_w, QSize(700, 500))
                res = (pm, real_fields)
            else:
                self._win_subtabs_cache[win_key] = []
                res = (None, [])
        except Exception as e:
            logger.debug(f"_capture_real_window_preview({win_key}): {e}")
            self._win_subtabs_cache.setdefault(win_key, [])
            res = (None, [])
        finally:
            _mgr._SUPPRESS_AUTO_CUSTOMIZE = False
            if tmp_w is not None:
                tmp_w.deleteLater()
        self._preview_cache[ck] = res
        return res

    # ── Onglets intégrés & personnalisés : Canevas + Inspecteur ──────────────
    def _get_or_init_builtin_fields(self, tab_id: str) -> list[dict[str, Any]]:
        bt = self._layout_data.setdefault("builtin_tabs", {}).setdefault(tab_id, {"fields": []})
        if not bt.get("fields"):
            _, real_fields = self._capture_real_tab_preview(tab_id)
            bt["fields"] = copy.deepcopy(real_fields) if real_fields else copy.deepcopy(DEFAULT_BUILTIN_TAB_FIELDS.get(tab_id, []))
        return bt["fields"]

    def _current_tab_entry(self) -> tuple[str, int] | None:
        entries = getattr(self, "_tab_entries", [])
        if 0 <= self._current_ct_idx < len(entries):
            return entries[self._current_ct_idx]
        return None

    def _current_tab_fields(self) -> list[dict[str, Any]]:
        entry = self._current_tab_entry()
        if entry is None:
            return []
        kind, idx = entry
        if kind == "builtin":
            sbs = self._layout_data.get("sidebar", [])
            if 0 <= idx < len(sbs):
                return self._get_or_init_builtin_fields(sbs[idx]["id"])
            return []
        cts = self._layout_data.get("custom_tabs", [])
        if 0 <= idx < len(cts):
            return cts[idx].setdefault("fields", [])
        return []

    def _populate_ct_list(self) -> None:
        self._tab_entries: list[tuple[str, int]] = []
        self._ct_list.blockSignals(True)
        self._ct_list.clear()
        for idx_sb, sb in enumerate(self._layout_data.get("sidebar", [])):
            self._tab_entries.append(("builtin", idx_sb))
            self._ct_list.addItem(QListWidgetItem(f"{sb.get('icon', '📌 ')}{sb.get('label', sb['id'])}  [Intégré]"))
        for idx_ct, ct in enumerate(self._layout_data.get("custom_tabs", [])):
            self._tab_entries.append(("custom", idx_ct))
            self._ct_list.addItem(QListWidgetItem(f"{ct.get('icon', '📌 ')}{ct.get('label', ct['id'])}  [Perso]"))
        self._ct_list.blockSignals(False)
        if self._ct_list.count() > 0:
            self._ct_list.setCurrentRow(0)
            self._on_ct_selected(0)
        else:
            self._current_ct_idx = -1
            self._selected_field_idx = -1
            self._canvas.load_fields([], self._on_canvas_field_moved, self._on_canvas_field_selected)

    def _on_ct_selected(self, row: int) -> None:
        entries = getattr(self, "_tab_entries", [])
        if row < 0 or row >= len(entries):
            self._current_ct_idx = -1
            self._selected_field_idx = -1
            self._canvas.load_fields([], self._on_canvas_field_moved, self._on_canvas_field_selected)
            return
        self._current_ct_idx = row
        kind, idx = entries[row]
        self._loading_ct = True
        try:
            if kind == "builtin":
                sb = self._layout_data["sidebar"][idx]
                self._ed_ct_icon.setText(sb.get("icon", "📌 "))
                self._ed_ct_label.setText(sb.get("label", ""))
                self._cb_ct_scope.setEnabled(False)
                self._chk_ct_visible.setChecked(bool(sb.get("visible", True)))
                self._chk_ct_visible.setEnabled(sb.get("id") != "societes")
                if hasattr(self, "_btn_del_ct"):
                    self._btn_del_ct.setText("🔄 Défaut")
                    self._btn_del_ct.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
            else:
                ct = self._layout_data["custom_tabs"][idx]
                self._ed_ct_icon.setText(ct.get("icon", "📌 "))
                self._ed_ct_label.setText(ct.get("label", ""))
                self._cb_ct_scope.setEnabled(True)
                idx_s = self._cb_ct_scope.findData(ct.get("scope", "societe"))
                if idx_s >= 0:
                    self._cb_ct_scope.setCurrentIndex(idx_s)
                self._chk_ct_visible.setEnabled(True)
                self._chk_ct_visible.setChecked(bool(ct.get("visible", True)))
                if hasattr(self, "_btn_del_ct"):
                    self._btn_del_ct.setText("🗑️ Supprimer")
                    self._btn_del_ct.setStyleSheet(_btn_style("#DC2626", "#FFFFFF"))
        finally:
            self._loading_ct = False
        if kind == "builtin":
            pm, _ = self._capture_real_tab_preview(self._layout_data["sidebar"][idx]["id"])
            self._canvas.set_background_pixmap(pm)
        else:
            self._canvas.set_background_pixmap(None)
        fields = self._current_tab_fields()
        self._selected_field_idx = 0 if fields else -1
        self._canvas.load_fields(
            fields, self._on_canvas_field_moved, self._on_canvas_field_selected,
            self._selected_field_idx, on_resized=self._on_canvas_field_resized,
        )
        self._load_field_inspector()

    def _sync_current_ct_meta(self, *_args) -> None:
        entry = self._current_tab_entry()
        if self._loading_ct or entry is None:
            return
        kind, idx = entry
        if kind == "builtin":
            sbs = self._layout_data.get("sidebar", [])
            if idx >= len(sbs):
                return
            sb = sbs[idx]
            sb["icon"] = self._ed_ct_icon.text() or "📌 "
            sb["label"] = self._ed_ct_label.text().strip() or sb["id"]
            sb["visible"] = True if sb["id"] == "societes" else self._chk_ct_visible.isChecked()
            it_list = self._ct_list.item(self._current_ct_idx)
            if it_list is not None:
                it_list.setText(f"{sb['icon']}{sb['label']}  [Intégré]")
            self._populate_sidebar_table()
            return
        cts = self._layout_data.get("custom_tabs", [])
        if idx >= len(cts):
            return
        ct = cts[idx]
        ct["icon"] = self._ed_ct_icon.text() or "📌 "
        ct["label"] = self._ed_ct_label.text().strip() or "Onglet personnalisé"
        ct["scope"] = self._cb_ct_scope.currentData() or "societe"
        ct["visible"] = self._chk_ct_visible.isChecked()
        it_list = self._ct_list.item(self._current_ct_idx)
        if it_list is not None:
            it_list.setText(f"{ct['icon']}{ct['label']}  [Perso]")

    def _add_custom_tab(self) -> None:
        cts = self._layout_data.setdefault("custom_tabs", [])
        n = len(cts) + 1
        existing_ids = {c["id"] for c in cts}
        while f"custom_{n}" in existing_ids:
            n += 1
        cts.append({
            "id": f"custom_{n}",
            "icon": "📌 ",
            "label": f"Onglet perso {n}",
            "scope": "societe",
            "visible": True,
            "fields": [
                {"key": "notes", "label": "Observations", "type": "multiline", "default": "", "x": 20, "y": 20, "w": 360, "h": 90},
            ],
        })
        self._populate_ct_list()
        self._ct_list.setCurrentRow(self._ct_list.count() - 1)

    def _dup_custom_tab(self) -> None:
        entry = self._current_tab_entry()
        if entry is None:
            return
        self._sync_current_ct_meta()
        cts = self._layout_data.setdefault("custom_tabs", [])
        n = len(cts) + 1
        existing_ids = {c["id"] for c in cts}
        while f"custom_{n}" in existing_ids:
            n += 1
        kind, idx = entry
        if kind == "builtin":
            sb = self._layout_data["sidebar"][idx]
            src_lbl = sb.get("label", sb["id"])
            src_icon = sb.get("icon", "📌 ")
            src_fields = copy.deepcopy(self._current_tab_fields())
            src_scope = "societe"
        else:
            ct = cts[idx]
            src_lbl = ct.get("label", ct["id"])
            src_icon = ct.get("icon", "📌 ")
            src_fields = copy.deepcopy(ct.get("fields") or [])
            src_scope = ct.get("scope", "societe")
        cts.append({
            "id": f"custom_{n}",
            "icon": src_icon,
            "label": f"{src_lbl} (copie)",
            "scope": src_scope,
            "visible": True,
            "fields": src_fields,
        })
        self._populate_ct_list()
        self._ct_list.setCurrentRow(self._ct_list.count() - 1)

    def _del_custom_tab(self) -> None:
        entry = self._current_tab_entry()
        if entry is None:
            return
        kind, idx = entry
        if kind == "builtin":
            # Réinitialiser la disposition visuelle de l'onglet intégré aux valeurs par défaut
            sbs = self._layout_data.get("sidebar", [])
            if 0 <= idx < len(sbs):
                tid = sbs[idx]["id"]
                self._layout_data.setdefault("builtin_tabs", {})[tid] = {
                    "fields": copy.deepcopy(DEFAULT_BUILTIN_TAB_FIELDS.get(tid, []))
                }
                self._on_ct_selected(self._current_ct_idx)
            return
        cts = self._layout_data.get("custom_tabs", [])
        if idx < len(cts):
            lbl = cts[idx].get("label", cts[idx].get("id", ""))
            if not styled_question(self, "Supprimer l'onglet", f"Supprimer définitivement l'onglet personnalisé « {lbl} » ?"):
                return
            cts.pop(idx)
            self._populate_ct_list()

    def _add_ct_field(self, ftype: str = "text") -> None:
        self._push_undo_snapshot()
        if self._current_tab_entry() is None:
            self._add_custom_tab()
        fields = self._current_tab_fields()
        n = len(fields) + 1
        y_pos = 20 + (len(fields) * 65) % 360
        fields.append({
            "key": f"champ_{n}",
            "label": "Image / Logo" if ftype == "image" else ("Ouvrir lien" if ftype == "link" else ("Section" if ftype == "card" else f"Champ {n}")),
            "type": ftype,
            "default": "",
            "options": "#EFF6FF" if ftype == "card" else ("https://tej.finances.gov.tn" if ftype == "link" else ""),
            "x": 20,
            "y": y_pos,
            "w": 220 if ftype == "image" else (340 if ftype == "card" else 300),
            "h": 140 if ftype in ("image", "card") else (90 if ftype == "multiline" else (36 if ftype in ("checkbox", "label", "link", "section") else 54)),
        })
        self._selected_field_idx = len(fields) - 1
        self._canvas.load_fields(
            fields, self._on_canvas_field_moved, self._on_canvas_field_selected,
            self._selected_field_idx, on_resized=self._on_canvas_field_resized,
        )
        self._load_field_inspector()

    def _dup_selected_field(self) -> None:
        if self._current_tab_entry() is None or self._selected_field_idx < 0:
            return
        fields = self._current_tab_fields()
        if 0 <= self._selected_field_idx < len(fields):
            self._push_undo_snapshot()
            dup = copy.deepcopy(fields[self._selected_field_idx])
            n = len(fields) + 1
            dup["key"] = f"{dup.get('key', 'champ')}_{n}"
            dup["label"] = f"{dup.get('label', 'Champ')} (copie)"
            dup["y"] = int(dup.get("y", 20)) + 60
            fields.append(dup)
            self._selected_field_idx = len(fields) - 1
            self._canvas.load_fields(
            fields, self._on_canvas_field_moved, self._on_canvas_field_selected,
            self._selected_field_idx, on_resized=self._on_canvas_field_resized,
        )
            self._load_field_inspector()

    def _auto_arrange_ct_fields(self) -> None:
        if self._current_tab_entry() is None:
            return
        fields = self._current_tab_fields()
        if not fields:
            return
        self._push_undo_snapshot()
        y_left, y_right = 20, 20
        for idx, f in enumerate(fields):
            h = max(36, int(f.get("h", 54)))
            if f.get("type") == "label":
                y_cur = max(y_left, y_right)
                f["x"], f["y"], f["w"] = 20, y_cur, 660
                y_left = y_right = y_cur + h + 14
            elif idx % 2 == 0:
                f["x"], f["y"], f["w"] = 20, y_left, 320
                y_left += h + 14
            else:
                f["x"], f["y"], f["w"] = 360, y_right, 320
                y_right += h + 14
        self._canvas.load_fields(
            fields, self._on_canvas_field_moved, self._on_canvas_field_selected,
            self._selected_field_idx, on_resized=self._on_canvas_field_resized,
        )
        self._load_field_inspector()

    def _browse_field_option_file(self) -> None:
        if self._current_tab_entry() is None or self._selected_field_idx < 0:
            return
        ftype = self._cb_f_type.currentData() or "text"
        filt = "Images (*.png *.jpg *.jpeg *.bmp *.svg *.webp);;Tous (*.*)" if ftype == "image" else "Tous (*.*)"
        path, _ = QFileDialog.getOpenFileName(self, "Choisir une image ou un fichier", "", filt)
        if not path:
            return
        final_path = path
        if ftype == "image":
            try:
                import shutil
                from config_manager import APP_DIR
                assets_dir = APP_DIR / "studio_assets"
                assets_dir.mkdir(parents=True, exist_ok=True)
                dest = assets_dir / Path(path).name
                if Path(path).resolve() != dest.resolve():
                    shutil.copy2(path, dest)
                final_path = str(dest)
            except Exception:
                final_path = path
        self._push_undo_snapshot()
        self._ed_f_options.setText(final_path)

    def _move_selected_field_to_tab(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        entry = self._current_tab_entry()
        if entry is None or self._selected_field_idx < 0:
            return
        fields = self._current_tab_fields()
        if not (0 <= self._selected_field_idx < len(fields)):
            return
        cts = self._layout_data.get("custom_tabs") or []
        cur_kind, cur_idx = entry
        choices: list[tuple[str, int]] = []
        for ci, ct in enumerate(cts):
            if cur_kind == "custom" and ci == cur_idx:
                continue
            choices.append((f"{ct.get('icon', '📌 ')}{ct.get('label', ct.get('id', ''))}", ci))
        if not choices:
            styled_info(self, "Aucun autre onglet", "Créez d'abord un autre onglet personnalisé (« ➕ Nouvel onglet ») pour y déplacer ce champ.")
            return
        labels = [c[0] for c in choices]
        chosen, ok = QInputDialog.getItem(self, "Déplacer le champ vers un onglet", "Onglet de destination :", labels, 0, False)
        if not ok or chosen not in labels:
            return
        dest_ci = choices[labels.index(chosen)][1]
        self._push_undo_snapshot()
        moved = fields.pop(self._selected_field_idx)
        cts[dest_ci].setdefault("fields", []).append(moved)
        self._selected_field_idx = min(self._selected_field_idx, len(fields) - 1)
        self._canvas.load_fields(
            fields, self._on_canvas_field_moved, self._on_canvas_field_selected,
            self._selected_field_idx, on_resized=self._on_canvas_field_resized,
        )
        self._load_field_inspector()
        styled_info(self, "Champ déplacé ✅", f"Le champ « {moved.get('label', moved.get('key'))} » a été transféré vers « {chosen} ».")

    def _del_selected_field(self) -> None:
        if self._current_tab_entry() is None or self._selected_field_idx < 0:
            return
        fields = self._current_tab_fields()
        if 0 <= self._selected_field_idx < len(fields):
            self._push_undo_snapshot()
            fields.pop(self._selected_field_idx)
            self._selected_field_idx = min(self._selected_field_idx, len(fields) - 1)
            self._canvas.load_fields(
            fields, self._on_canvas_field_moved, self._on_canvas_field_selected,
            self._selected_field_idx, on_resized=self._on_canvas_field_resized,
        )
            self._load_field_inspector()

    def _on_canvas_field_moved(self, idx: int, x: int, y: int) -> None:
        if self._current_tab_entry() is None:
            return
        fields = self._current_tab_fields()
        if 0 <= idx < len(fields):
            fields[idx]["x"] = x
            fields[idx]["y"] = y
            if idx == self._selected_field_idx:
                self._loading_field = True
                try:
                    self._sp_f_x.setValue(x)
                    self._sp_f_y.setValue(y)
                finally:
                    self._loading_field = False

    def _refresh_ct_field_combo(self, *_args) -> None:
        if not hasattr(self, "_cb_ct_field_select"):
            return
        fields = self._current_tab_fields()
        flt = self._ed_ct_field_search.text().strip().lower() if hasattr(self, "_ed_ct_field_search") else ""
        self._cb_ct_field_select.blockSignals(True)
        try:
            self._cb_ct_field_select.clear()
            sel_combo_pos = -1
            for idx, f in enumerate(fields):
                lbl = str(f.get("label") or f.get("key") or f"Champ {idx + 1}")
                key = str(f.get("key") or "")
                if flt and flt not in lbl.lower() and flt not in key.lower():
                    continue
                txt = f"{idx + 1}. {lbl}" + (f" ({key})" if key and key != lbl else "")
                if idx == self._selected_field_idx:
                    sel_combo_pos = self._cb_ct_field_select.count()
                self._cb_ct_field_select.addItem(txt, userData=idx)
            if sel_combo_pos >= 0:
                self._cb_ct_field_select.setCurrentIndex(sel_combo_pos)
        finally:
            self._cb_ct_field_select.blockSignals(False)

    def _on_ct_field_combo_changed(self, combo_idx: int) -> None:
        if self._loading_field or combo_idx < 0:
            return
        real_idx = self._cb_ct_field_select.itemData(combo_idx)
        if not isinstance(real_idx, int) or real_idx < 0:
            return
        self._selected_field_idx = real_idx
        self._canvas.select_field_index(real_idx)
        self._load_field_inspector()

    def _on_canvas_field_selected(self, idx: int) -> None:
        self._selected_field_idx = idx
        self._load_field_inspector()

    def _load_field_inspector(self) -> None:
        self._loading_field = True
        try:
            self._refresh_ct_field_combo()
            if self._current_tab_entry() is None or self._selected_field_idx < 0:
                self._ed_f_key.setText("")
                self._ed_f_label.setText("")
                self._ed_f_def.setText("")
                return
            fields = self._current_tab_fields()
            if self._selected_field_idx >= len(fields):
                return
            f = fields[self._selected_field_idx]
            self._ed_f_key.setText(str(f.get("key", "")))
            self._ed_f_label.setText(str(f.get("label", "")))
            if hasattr(self, "_lbl_ct_status"):
                self._lbl_ct_status.setText(
                    f"Sélection : {f.get('label') or f.get('key')}  |  "
                    f"X={int(f.get('x', 0))}  Y={int(f.get('y', 0))}  "
                    f"L={int(f.get('w', 0))}  H={int(f.get('h', 0))}  |  "
                    "Flèches ±2px · Shift+Flèches ±10px · Ctrl+D Dupliquer · Ctrl+Molette Zoom"
                )
            idx_lp = self._cb_f_lbl_pos.findData(f.get("label_pos", "top"))
            if idx_lp >= 0:
                self._cb_f_lbl_pos.setCurrentIndex(idx_lp)
            idx_t = self._cb_f_type.findData(f.get("type", "text"))
            if idx_t >= 0:
                self._cb_f_type.setCurrentIndex(idx_t)
            self._sp_f_x.setValue(int(f.get("x", 20)))
            self._sp_f_y.setValue(int(f.get("y", 20)))
            self._sp_f_w.setValue(int(f.get("w", 300)))
            self._sp_f_h.setValue(int(f.get("h", 54)))
            self._ed_f_def.setText(str(f.get("default", "")))
            self._ed_f_options.setText(str(f.get("options", "")))
            self._ed_f_tooltip.setText(str(f.get("tooltip", "")))
            self._chk_f_req.setChecked(bool(f.get("required", False)))
        finally:
            self._loading_field = False

    def _on_field_inspector_changed(self, *_args) -> None:
        if self._loading_field or self._current_tab_entry() is None or self._selected_field_idx < 0:
            return
        fields = self._current_tab_fields()
        if self._selected_field_idx >= len(fields):
            return
        f = fields[self._selected_field_idx]
        f["key"] = self._ed_f_key.text().strip() or f"champ_{self._selected_field_idx + 1}"
        f["label"] = self._ed_f_label.text().strip() or f["key"]
        f["label_pos"] = self._cb_f_lbl_pos.currentData() or "top"
        f["type"] = self._cb_f_type.currentData() or "text"
        f["x"] = self._sp_f_x.value()
        f["y"] = self._sp_f_y.value()
        f["w"] = self._sp_f_w.value()
        f["h"] = self._sp_f_h.value()
        f["default"] = self._ed_f_def.text()
        f["options"] = self._ed_f_options.text().strip()
        f["tooltip"] = self._ed_f_tooltip.text().strip()
        f["required"] = self._chk_f_req.isChecked()
        self._canvas.load_fields(
            fields, self._on_canvas_field_moved, self._on_canvas_field_selected,
            self._selected_field_idx, on_resized=self._on_canvas_field_resized,
        )

    def _preview_current_ct(self) -> None:
        entry = self._current_tab_entry()
        if entry is None:
            return
        self._sync_current_ct_meta()
        kind, idx = entry
        if kind == "builtin":
            sb = self._layout_data["sidebar"][idx]
            ct_preview = {
                "id": sb["id"],
                "icon": sb.get("icon", "📌 "),
                "label": sb.get("label", sb["id"]),
                "scope": "societe",
                "visible": True,
                "fields": copy.deepcopy(self._current_tab_fields()),
            }
        else:
            ct_preview = copy.deepcopy(self._layout_data["custom_tabs"][idx])
        dlg = QDialog(self)
        dlg.setWindowTitle(f"👁️ Aperçu — {ct_preview.get('label', '')}")
        dlg.resize(740, 480)
        v = QVBoxLayout(dlg)
        v.addWidget(CustomTabWidgetQt(ct_preview, parent=dlg))
        dlg.exec()

    # ── Fenêtres & Colonnes (Disposition visuelle par défaut des champs) ─────
    def _on_win_combo_changed(self) -> None:
        self._current_win_subtab = 0
        self._load_selected_window_cfg()

    def _rebuild_win_subtabs_bar(self, win_key: str) -> None:
        while self._win_subtabs_layout.count():
            it = self._win_subtabs_layout.takeAt(0)
            w_old = it.widget() if it is not None else None
            if w_old is not None:
                w_old.deleteLater()
        tab_names = self._win_subtabs_cache.get(win_key, [])
        if len(tab_names) <= 1:
            self._win_subtabs_bar.setVisible(False)
            return
        lbl_nav = QLabel("Onglets :")
        lbl_nav.setStyleSheet("color:#475569; font-weight:600; font-size:8.5pt;")
        self._win_subtabs_layout.addWidget(lbl_nav)
        win_cfg = self._layout_data.get("windows", {}).get(win_key, {})
        st_meta = win_cfg.get("subtabs_meta") if isinstance(win_cfg.get("subtabs_meta"), dict) else {}
        for idx_t, tname in enumerate(tab_names):
            meta_i = st_meta.get(str(idx_t), {}) if isinstance(st_meta, dict) else {}
            is_hidden = (idx_t > 0 and meta_i.get("visible") is False)
            btn_txt = f"🚫 {tname}" if is_hidden else tname
            b = QPushButton(btn_txt)
            is_cur = (idx_t == self._current_win_subtab)
            b.setStyleSheet(
                _btn_style("#2563EB", "#FFFFFF") if is_cur else _btn_style(COLORS["bg_secondary"], COLORS["text_primary"])
            )
            b.clicked.connect(lambda _c=False, i=idx_t: self._select_win_subtab(i))
            self._win_subtabs_layout.addWidget(b)
        self._win_subtabs_layout.addStretch()

        b_add = QPushButton("➕ Onglet")
        b_add.setToolTip("Créer un nouvel onglet personnalisé dans cette fenêtre")
        b_add.setStyleSheet(_btn_style("#10B981", "#FFFFFF"))
        b_add.clicked.connect(self._add_win_subtab)
        b_ren = QPushButton("✏️ Renommer")
        b_ren.setToolTip("Renommer l'onglet interne sélectionné")
        b_ren.setStyleSheet(_btn_style("#0284C7", "#FFFFFF"))
        b_ren.clicked.connect(self._rename_win_subtab)
        b_del = QPushButton("🗑️ Supprimer")
        b_del.setToolTip("Supprimer un onglet personnalisé (ou masquer/afficher un onglet intégré)")
        b_del.setStyleSheet(_btn_style("#DC2626", "#FFFFFF"))
        b_del.clicked.connect(self._delete_or_toggle_win_subtab)
        for bx in (b_add, b_ren, b_del):
            self._win_subtabs_layout.addWidget(bx)
        self._win_subtabs_bar.setVisible(True)

    def _add_win_subtab(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        key = self._cb_win_select.currentData()
        if not key:
            return
        title, ok = QInputDialog.getText(self, "Nouvel onglet interne", "Titre du nouvel onglet :", text="📌 Notes & Suivi")
        if not ok or not title.strip():
            return
        win_cfg = self._layout_data.setdefault("windows", {}).setdefault(key, {
            "title": "", "width": 0, "height": 0, "font_size": 0, "hidden_columns": [], "fields": [],
            "subtabs_meta": {}, "custom_subtabs": [],
        })
        cst = win_cfg.setdefault("custom_subtabs", [])
        n = len(cst) + 1
        used = {str(x.get("id", "")) for x in cst}
        while f"st_{n}" in used:
            n += 1
        cst.append({
            "id": f"st_{n}",
            "title": title.strip(),
            "fields": [
                {"key": "notes", "label": "Observations", "type": "multiline", "default": "", "x": 20, "y": 20, "w": 420, "h": 110},
            ],
        })
        for ck in [k for k in self._preview_cache if k.startswith(f"win:{key}:")]:
            self._preview_cache.pop(ck, None)
        tab_names = self._win_subtabs_cache.get(key, [])
        self._select_win_subtab(len(tab_names))

    def _rename_win_subtab(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        key = self._cb_win_select.currentData()
        if not key:
            return
        tab_names = self._win_subtabs_cache.get(key, [])
        idx = self._current_win_subtab
        cur_name = tab_names[idx] if 0 <= idx < len(tab_names) else ""
        new_name, ok = QInputDialog.getText(self, "Renommer l'onglet", "Nouveau titre :", text=cur_name)
        if not ok or not new_name.strip():
            return
        win_cfg = self._layout_data.setdefault("windows", {}).setdefault(key, {
            "title": "", "width": 0, "height": 0, "font_size": 0, "hidden_columns": [], "fields": [],
            "subtabs_meta": {}, "custom_subtabs": [],
        })
        cst = win_cfg.setdefault("custom_subtabs", [])
        nb_builtin = max(0, len(tab_names) - len(cst))
        if idx >= nb_builtin and (idx - nb_builtin) < len(cst):
            cst[idx - nb_builtin]["title"] = new_name.strip()
        else:
            meta = win_cfg.setdefault("subtabs_meta", {}).setdefault(str(idx), {"title": "", "visible": True})
            meta["title"] = new_name.strip()
        for ck in [k for k in self._preview_cache if k.startswith(f"win:{key}:")]:
            self._preview_cache.pop(ck, None)
        self._select_win_subtab(idx)

    def _delete_or_toggle_win_subtab(self) -> None:
        key = self._cb_win_select.currentData()
        if not key:
            return
        tab_names = self._win_subtabs_cache.get(key, [])
        idx = self._current_win_subtab
        if not (0 <= idx < len(tab_names)):
            return
        win_cfg = self._layout_data.setdefault("windows", {}).setdefault(key, {
            "title": "", "width": 0, "height": 0, "font_size": 0, "hidden_columns": [], "fields": [],
            "subtabs_meta": {}, "custom_subtabs": [],
        })
        cst = win_cfg.setdefault("custom_subtabs", [])
        nb_builtin = max(0, len(tab_names) - len(cst))
        if idx >= nb_builtin and (idx - nb_builtin) < len(cst):
            lbl = cst[idx - nb_builtin].get("title", "")
            if not styled_question(self, "Supprimer l'onglet", f"Supprimer l'onglet personnalisé « {lbl} » ?"):
                return
            cst.pop(idx - nb_builtin)
            next_idx = max(0, idx - 1)
        else:
            if idx == 0:
                styled_info(self, "Onglet principal", "Le premier onglet principal ne peut pas être supprimé ou masqué.")
                return
            meta = win_cfg.setdefault("subtabs_meta", {}).setdefault(str(idx), {"title": "", "visible": True})
            meta["visible"] = not bool(meta.get("visible", True))
            next_idx = idx
        for ck in [k for k in self._preview_cache if k.startswith(f"win:{key}:")]:
            self._preview_cache.pop(ck, None)
        self._select_win_subtab(next_idx)

    def _select_win_subtab(self, subtab_idx: int) -> None:
        self._current_win_subtab = subtab_idx
        key = self._cb_win_select.currentData()
        if not key:
            return
        pm, real_fields = self._capture_real_window_preview(key, subtab_idx)
        self._win_canvas.set_background_pixmap(pm)
        self._rebuild_win_subtabs_bar(key)
        fields = real_fields if subtab_idx > 0 else self._get_or_init_window_fields(key)
        self._active_win_fields = fields
        self._selected_win_field_idx = 0 if fields else -1
        self._win_canvas.load_fields(
            fields, self._on_win_canvas_field_moved, self._on_win_canvas_field_selected,
            self._selected_win_field_idx, on_resized=self._on_win_canvas_field_resized,
        )
        self._load_win_field_inspector()

    def _get_or_init_window_fields(self, key: str) -> list[dict[str, Any]]:
        win_cfg = self._layout_data.setdefault("windows", {}).setdefault(key, {
            "title": "", "width": 0, "height": 0, "font_size": 0, "hidden_columns": [], "fields": []
        })
        _, real_fields = self._capture_real_window_preview(key, 0)
        if not win_cfg.get("fields"):
            win_cfg["fields"] = copy.deepcopy(real_fields) if real_fields else copy.deepcopy(DEFAULT_WINDOW_FIELDS.get(key, []))
        elif real_fields:
            # Fusionner automatiquement les nouveaux champs détectés non encore présents dans ui_layout.json
            existing_keys = {str(f.get("key") or "") for f in win_cfg["fields"]}
            for rf in real_fields:
                rk = str(rf.get("key") or "")
                if rk and rk not in existing_keys:
                    win_cfg["fields"].append(copy.deepcopy(rf))
                    existing_keys.add(rk)
        return win_cfg["fields"]

    def _load_selected_window_cfg(self) -> None:
        key = self._cb_win_select.currentData()
        if not key:
            return
        self._loading_win = True
        try:
            pm, _ = self._capture_real_window_preview(key, self._current_win_subtab)
            self._win_canvas.set_background_pixmap(pm)
            self._rebuild_win_subtabs_bar(key)
            fields = self._get_or_init_window_fields(key)
            cfg = self._layout_data.get("windows", {}).get(key, {})
            self._ed_win_title.setText(str(cfg.get("title", "")))
            self._sp_win_w.setValue(int(cfg.get("width", 0) or 0))
            self._sp_win_h.setValue(int(cfg.get("height", 0) or 0))
            self._sp_win_font.setValue(int(cfg.get("font_size", 0) or 0))

            while self._cols_layout.count():
                item = self._cols_layout.takeAt(0)
                if item is not None:
                    w_old = item.widget()
                    if w_old is not None:
                        w_old.deleteLater()
            self._win_col_checks.clear()
            self._win_col_rows.clear()
            cols = WINDOW_COLUMNS.get(key, [])
            hidden_set = set(cfg.get("hidden_columns") or [])
            col_widths = cfg.get("column_widths") if isinstance(cfg.get("column_widths"), dict) else {}
            saved_order = cfg.get("column_order") if isinstance(cfg.get("column_order"), list) else []
            ordered_indices = [i for i in saved_order if isinstance(i, int) and 0 <= i < len(cols)]
            for i in range(len(cols)):
                if i not in ordered_indices:
                    ordered_indices.append(i)
            if not cols:
                lb = QLabel("Aucun tableau configurable pour cette fenêtre.")
                lb.setStyleSheet("color:#64748B; font-style:italic; font-size:8.5pt;")
                self._cols_layout.addWidget(lb)
            else:
                for pos_i, idx_c in enumerate(ordered_indices):
                    cname = cols[idx_c]
                    row_w = QWidget()
                    rh = QHBoxLayout(row_w)
                    rh.setContentsMargins(0, 0, 0, 0)
                    rh.setSpacing(4)
                    cb = QCheckBox(f"{idx_c}: {cname}")
                    cb.setChecked(idx_c not in hidden_set)
                    cb.toggled.connect(self._store_selected_window_cfg)
                    sp_cw = QSpinBox()
                    sp_cw.setRange(0, 600)
                    sp_cw.setSingleStep(10)
                    sp_cw.setSpecialValueText("Auto")
                    sp_cw.setSuffix(" px")
                    sp_cw.setFixedWidth(78)
                    sp_cw.setValue(int(col_widths.get(str(idx_c), 0) or 0))
                    sp_cw.valueChanged.connect(self._store_selected_window_cfg)
                    b_up = QPushButton("▲")
                    b_up.setFixedWidth(24)
                    b_up.clicked.connect(lambda _c=False, p=pos_i: self._move_win_col_row(p, -1))
                    b_dn = QPushButton("▼")
                    b_dn.setFixedWidth(24)
                    b_dn.clicked.connect(lambda _c=False, p=pos_i: self._move_win_col_row(p, 1))
                    rh.addWidget(cb, stretch=1)
                    rh.addWidget(sp_cw)
                    rh.addWidget(b_up)
                    rh.addWidget(b_dn)
                    self._cols_layout.addWidget(row_w)
                    self._win_col_checks.append(cb)
                    self._win_col_rows.append({"idx": idx_c, "cb": cb, "sp": sp_cw})

            self._active_win_fields = fields
            self._selected_win_field_idx = 0 if fields else -1
            self._win_canvas.load_fields(
                fields, self._on_win_canvas_field_moved, self._on_win_canvas_field_selected, self._selected_win_field_idx
            )
            self._load_win_field_inspector()
        finally:
            self._loading_win = False
        self._refresh_window_preview()

    def _on_win_canvas_field_moved(self, idx: int, x: int, y: int) -> None:
        key = self._cb_win_select.currentData()
        if not key:
            return
        fields = self._active_win_fields if self._active_win_fields else self._get_or_init_window_fields(key)
        if 0 <= idx < len(fields):
            fields[idx]["x"] = x
            fields[idx]["y"] = y
            self._win_moved_pending = True
            if idx == self._selected_win_field_idx:
                self._loading_win_field = True
                try:
                    self._sp_wf_x.setValue(x)
                    self._sp_wf_y.setValue(y)
                finally:
                    self._loading_win_field = False

    def _on_win_canvas_drop(self) -> None:
        """Au relâchement de la souris : réorganise la vraie fenêtre et rafraîchit l'aperçu réel."""
        if not getattr(self, "_win_moved_pending", False):
            return
        self._win_moved_pending = False
        self._refresh_win_live_preview()

    def _refresh_win_live_preview(self, *_args) -> None:
        """Recapture la vraie fenêtre avec la disposition en cours, puis recale les calques sur les vrais widgets."""
        if self._loading_win or self._loading_win_field:
            return
        key = self._cb_win_select.currentData()
        if not key or self._current_win_subtab != 0:
            return
        for ck in [k for k in self._preview_cache if k.startswith(f"win:{key}:")]:
            self._preview_cache.pop(ck, None)
        fields = self._get_or_init_window_fields(key)
        pm, real_fields = self._capture_real_window_preview(key, 0)
        by_key = {rf["key"]: rf for rf in real_fields}
        for f in fields:
            rf = by_key.get(f.get("key"))
            if rf is not None:
                f["x"], f["y"], f["w"], f["h"] = rf["x"], rf["y"], rf["w"], rf["h"]
        self._win_canvas.set_background_pixmap(pm)
        self._win_canvas.load_fields(
            fields, self._on_win_canvas_field_moved, self._on_win_canvas_field_selected,
            self._selected_win_field_idx, on_resized=self._on_win_canvas_field_resized,
        )
        self._load_win_field_inspector()

    def _preview_selected_window_live(self) -> None:
        """Ouvre la vraie fenêtre cible avec la personnalisation en cours (sans quitter le Studio)."""
        key = self._cb_win_select.currentData()
        if not key or key == "MainWindow":
            styled_info(self, "Aperçu réel", "Sélectionnez une boîte de dialogue (ex. Fiche Tiers, Société, Facture, TEJ…) pour la tester en direct.")
            return
        self._store_selected_window_cfg()
        mw = self.parent()
        db = getattr(mw, "db_manager", None) if mw is not None else None
        soc_id = (getattr(mw, "current_societe_id", None) or getattr(mw, "_current_societe_id", None)) if mw is not None else None
        decl_id = int((getattr(mw, "current_declaration_id", None) or getattr(mw, "_current_declaration_id", None) or 0) if mw is not None else 0)
        import ui_studio_manager as _mgr
        dlg: Optional[QDialog] = None
        _mgr._SUPPRESS_AUTO_CUSTOMIZE = True
        try:
            if key == "SocieteDialog":
                from tabs_qt.societes_tab_qt import SocieteDialog
                dlg = SocieteDialog(self, db)
            elif key == "TiersCreateDialogQt":
                from tiers_dialogs_qt import TiersCreateDialogQt
                dlg = TiersCreateDialogQt(self, db, societe_id=soc_id)
            elif key == "AchatFactureDialogQt":
                from achat_facture_dialog_qt import AchatFactureDialogQt
                dlg = AchatFactureDialogQt(self, db, decl_id)
            elif key == "VenteFactureDialogQt":
                from vente_facture_dialog_qt import VenteFactureDialogQt
                dlg = VenteFactureDialogQt(self, db, decl_id)
            elif key == "TejExportDialog":
                from export_tej import TejExportDialog
                dlg = TejExportDialog(self, db, decl_id)
            elif key == "PaieDialogQt":
                from paie_dialog_qt import PaieDialogQt
                dlg = PaieDialogQt(self, db, decl_id)
            elif key == "IrppIsAcomptesDialogQt":
                from irpp_is_acomptes_dialog_qt import IrppIsAcomptesDialogQt
                dlg = IrppIsAcomptesDialogQt(self, db, societe_id=soc_id)
            elif key == "EtatResultatDialogQt":
                from etat_resultat_dialog_qt import EtatResultatDialogQt
                dlg = EtatResultatDialogQt(self, db, societe_id=soc_id)
        except Exception as e:
            styled_critical(self, "Erreur Aperçu", f"Impossible d'ouvrir l'aperçu de {key} :\n{e}")
            return
        finally:
            _mgr._SUPPRESS_AUTO_CUSTOMIZE = False
        if dlg is not None:
            apply_window_customization(dlg, key, layout=self._layout_data)
            dlg.setWindowTitle(f"👁️ [APERÇU] {dlg.windowTitle()}")
            dlg.exec()

    def _refresh_win_field_combo(self, fields: list[dict[str, Any]]) -> None:
        if not hasattr(self, "_cb_win_field_select"):
            return
        flt = self._ed_win_field_search.text().strip().lower() if hasattr(self, "_ed_win_field_search") else ""
        self._cb_win_field_select.blockSignals(True)
        try:
            self._cb_win_field_select.clear()
            sel_combo_pos = -1
            for idx, f in enumerate(fields):
                lbl = str(f.get("label") or f.get("key") or f"Champ {idx + 1}")
                key = str(f.get("key") or "")
                if flt and flt not in lbl.lower() and flt not in key.lower():
                    continue
                prefix = "🚫 " if not bool(f.get("visible", True)) else ""
                txt = f"{prefix}{idx + 1}. {lbl}" + (f" ({key})" if key and key != lbl else "")
                if idx == self._selected_win_field_idx:
                    sel_combo_pos = self._cb_win_field_select.count()
                self._cb_win_field_select.addItem(txt, userData=idx)
            if sel_combo_pos >= 0:
                self._cb_win_field_select.setCurrentIndex(sel_combo_pos)
        finally:
            self._cb_win_field_select.blockSignals(False)

    def _on_win_field_combo_changed(self, combo_idx: int) -> None:
        if self._loading_win or self._loading_win_field or combo_idx < 0:
            return
        real_idx = self._cb_win_field_select.itemData(combo_idx)
        if not isinstance(real_idx, int) or real_idx < 0:
            return
        self._selected_win_field_idx = real_idx
        self._win_canvas.select_field_index(real_idx)
        self._load_win_field_inspector()

    def _on_win_canvas_field_selected(self, idx: int) -> None:
        self._selected_win_field_idx = idx
        self._load_win_field_inspector()

    def _load_win_field_inspector(self) -> None:
        self._loading_win_field = True
        try:
            key = self._cb_win_select.currentData()
            fields = self._active_win_fields if self._active_win_fields else (self._get_or_init_window_fields(key) if key else [])
            self._refresh_win_field_combo(fields)
            if not (0 <= self._selected_win_field_idx < len(fields)):
                self._ed_wf_label.setText("")
                return
            f = fields[self._selected_win_field_idx]
            self._ed_wf_label.setText(str(f.get("label", "")))
            idx_wlp = self._cb_wf_lbl_pos.findData(f.get("label_pos", "left"))
            if idx_wlp >= 0:
                self._cb_wf_lbl_pos.setCurrentIndex(idx_wlp)
            self._chk_wf_vis.setChecked(bool(f.get("visible", True)))
            self._sp_wf_x.setValue(int(f.get("x", 20)))
            self._sp_wf_y.setValue(int(f.get("y", 20)))
            self._sp_wf_w.setValue(int(f.get("w", 280)))
            self._sp_wf_h.setValue(int(f.get("h", 32)))
            if hasattr(self, "_lbl_win_status"):
                self._lbl_win_status.setText(
                    f"Sélection : {f.get('label') or f.get('key')}  |  "
                    f"X={int(f.get('x', 0))}  Y={int(f.get('y', 0))}  "
                    f"L={int(f.get('w', 0))}  H={int(f.get('h', 0))}  |  "
                    "Flèches ±2px · Shift+Flèches ±10px · Ctrl+Molette Zoom · Clic droit Menu"
                )
            tab_names = self._win_subtabs_cache.get(key, []) if key else []
            self._cb_wf_target_tab.blockSignals(True)
            self._cb_wf_target_tab.clear()
            if len(tab_names) > 1:
                self._cb_wf_target_tab.addItem("📑 Onglet d'origine", userData=None)
                for ti, tnm in enumerate(tab_names):
                    self._cb_wf_target_tab.addItem(f"→ {tnm}", userData=ti)
                t_sub = f.get("target_subtab")
                idx_tt = self._cb_wf_target_tab.findData(t_sub)
                self._cb_wf_target_tab.setCurrentIndex(idx_tt if idx_tt >= 0 else 0)
                self._cb_wf_target_tab.setVisible(True)
            else:
                self._cb_wf_target_tab.setVisible(False)
            self._cb_wf_target_tab.blockSignals(False)
        finally:
            self._loading_win_field = False

    def _on_win_field_inspector_changed(self, *_args) -> None:
        if self._loading_win_field:
            return
        key = self._cb_win_select.currentData()
        if not key:
            return
        fields = self._active_win_fields if self._active_win_fields else self._get_or_init_window_fields(key)
        if not (0 <= self._selected_win_field_idx < len(fields)):
            return
        f = fields[self._selected_win_field_idx]
        f["label"] = self._ed_wf_label.text().strip() or f["key"]
        f["label_pos"] = self._cb_wf_lbl_pos.currentData() or "left"
        f["visible"] = self._chk_wf_vis.isChecked()
        f["x"] = self._sp_wf_x.value()
        f["y"] = self._sp_wf_y.value()
        f["w"] = self._sp_wf_w.value()
        f["h"] = self._sp_wf_h.value()
        if self._cb_wf_target_tab.isVisible():
            t_sub = self._cb_wf_target_tab.currentData()
            if t_sub is None:
                f.pop("target_subtab", None)
            else:
                f["target_subtab"] = int(t_sub)
        self._win_canvas.load_fields(
            fields, self._on_win_canvas_field_moved, self._on_win_canvas_field_selected,
            self._selected_win_field_idx, on_resized=self._on_win_canvas_field_resized,
        )

    def _reset_selected_window_fields(self) -> None:
        key = self._cb_win_select.currentData()
        if not key:
            return
        for ck in [k for k in self._preview_cache if k.startswith(f"win:{key}:")]:
            self._preview_cache.pop(ck, None)
        self._layout_data.setdefault("windows", {}).setdefault(key, {})["fields"] = []
        self._load_selected_window_cfg()

    def _move_win_col_row(self, pos: int, delta: int) -> None:
        key = self._cb_win_select.currentData()
        if not key:
            return
        npos = pos + delta
        if not (0 <= pos < len(self._win_col_rows) and 0 <= npos < len(self._win_col_rows)):
            return
        self._push_undo_snapshot()
        order = [int(r["idx"]) for r in self._win_col_rows]
        order[pos], order[npos] = order[npos], order[pos]
        self._layout_data.setdefault("windows", {}).setdefault(key, {})["column_order"] = order
        self._load_selected_window_cfg()

    def _store_selected_window_cfg(self, *_args) -> None:
        if self._loading_win:
            return
        key = self._cb_win_select.currentData()
        if not key:
            return
        hcols = [int(r["idx"]) for r in self._win_col_rows if not r["cb"].isChecked()]
        col_widths = {str(r["idx"]): int(r["sp"].value()) for r in self._win_col_rows if int(r["sp"].value()) > 0}
        col_order = [int(r["idx"]) for r in self._win_col_rows]
        cur_fields = self._get_or_init_window_fields(key)
        prev_cfg = self._layout_data.get("windows", {}).get(key, {})
        self._layout_data.setdefault("windows", {})[key] = {
            "title": self._ed_win_title.text().strip(),
            "width": self._sp_win_w.value(),
            "height": self._sp_win_h.value(),
            "font_size": self._sp_win_font.value(),
            "hidden_columns": hcols,
            "column_widths": col_widths,
            "column_order": col_order,
            "fields": cur_fields,
            "subtabs_meta": prev_cfg.get("subtabs_meta") or {},
            "custom_subtabs": prev_cfg.get("custom_subtabs") or [],
        }
        self._refresh_window_preview()

    def _refresh_window_preview(self) -> None:
        lbl_default = self._cb_win_select.currentText()
        t_custom = self._ed_win_title.text().strip()
        w_val = self._sp_win_w.value()
        h_val = self._sp_win_h.value()
        dim_txt = f" ({w_val}×{h_val} px)" if (w_val and h_val) else " (taille par défaut)"
        self._win_preview_title.setText(f"  🪟 {t_custom or lbl_default}{dim_txt}")

    # ── Actions globales ─────────────────────────────────────────────────────
    def _collect_all(self) -> dict[str, Any]:
        if self._tab3_loaded:
            self._sync_current_ct_meta()
        if self._tab4_loaded:
            self._store_selected_window_cfg()
        self._layout_data["sidebar"] = self._collect_sidebar()
        return self._layout_data

    def _save_and_apply(self) -> None:
        try:
            self._layout_data = save_ui_layout(self._collect_all(), path=self._layout_path)
            mw = self.parent()
            if isinstance(mw, QWidget):
                apply_theme_customization(mw, layout=self._layout_data)
            self.layout_applied.emit()
            styled_info(self, "Interface appliquée ✅", "Vos personnalisations visuelles ont été enregistrées et appliquées.")
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    def _export_json(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Exporter la configuration d'interface", "ui_layout.json", "JSON (*.json)")
        if not path:
            return
        try:
            Path(path).write_text(json.dumps(self._collect_all(), indent=2, ensure_ascii=False), encoding="utf-8")
            styled_info(self, "Export réussi", f"Configuration exportée :\n{path}")
        except Exception as e:
            styled_critical(self, "Erreur Export", str(e))

    def _import_json(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Importer une configuration d'interface", "", "JSON (*.json)")
        if not path:
            return
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
            self._preview_cache.clear()
            self._layout_data = save_ui_layout(raw, path=self._layout_path)
            self._populate_all()
            self.layout_applied.emit()
            styled_info(self, "Import réussi", "Configuration importée et appliquée.")
        except Exception as e:
            styled_critical(self, "Erreur Import", str(e))

    def _reset_defaults(self) -> None:
        if not styled_question(
            self, "Réinitialiser l'interface",
            "Restaurer la barre latérale, supprimer les onglets personnalisés et remettre les fenêtres par défaut ?"
        ):
            return
        self._preview_cache.clear()
        self._layout_data = reset_ui_layout(path=self._layout_path)
        self._populate_all()
        self.layout_applied.emit()
