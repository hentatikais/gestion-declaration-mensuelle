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
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QFrame, QGraphicsItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QPushButton, QSlider, QSpinBox, QSplitter, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from msgbox_qt import _btn_style, styled_critical, styled_info, styled_question
from theme_qt import COLORS, apply_table_theme, clamp_dialog_to_screen
from ui_studio_manager import (
    CUSTOMIZABLE_WINDOWS,
    DEFAULT_BUILTIN_TAB_FIELDS,
    DEFAULT_WINDOW_FIELDS,
    WINDOW_COLUMNS,
    CustomTabWidgetQt,
    apply_window_customization,
    get_ui_layout,
    reset_ui_layout,
    save_ui_layout,
)

logger = logging.getLogger(__name__)

FIELD_TYPES = [
    ("text",      "📝 Texte court"),
    ("multiline", "📄 Texte long (Notes)"),
    ("number",    "💰 Montant / Nombre"),
    ("date",      "📅 Date"),
    ("checkbox",  "☑️ Case à cocher"),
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
    """Boîte visuelle déplaçable à la souris sur le canevas (grille magnétique 10 px)."""

    GRID = 10

    def __init__(
        self,
        field_idx: int,
        field_def: dict[str, Any],
        on_moved: Callable[[int, int, int], None],
        on_selected: Callable[[int], None],
        overlay_mode: bool = False,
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
        self._overlay_mode = overlay_mode
        self.setPos(int(field_def.get("x", 20)), int(field_def.get("y", 20 + field_idx * 65)))
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange:
            step = 2 if self._overlay_mode else self.GRID
            nx = max(0, round(value.x() / step) * step)
            ny = max(0, round(value.y() / step) * step)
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
        }
        painter.setPen(QColor("#94A3B8"))
        painter.setFont(QFont("Segoe UI", 8))
        painter.drawText(inp_rect.adjusted(6, 2, -6, -2), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, sample_map.get(ftype, ""))


class _VisualFormCanvas(QGraphicsView):
    """Canevas visuel : affiche la vraie capture de la fenêtre/onglet en fond (ou grille vierge pour onglet perso)."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._scene = QGraphicsScene(0, 0, 740, 480, self)
        self.setScene(self._scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setBackgroundBrush(QBrush(QColor("#E2E8F0")))
        self.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self._items: list[_DraggableFieldItem] = []
        self._bg_pixmap: Optional[QPixmap] = None
        self._zoom: float = 1.0
        self.on_drop: Optional[Callable[[], None]] = None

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
        # Feuille blanche + grille légère 20 px (onglets personnalisés)
        page = QRectF(0, 0, 720, 460)
        painter.setPen(QPen(QColor("#CBD5E1"), 1.2))
        painter.setBrush(QBrush(QColor("#FFFFFF")))
        painter.drawRect(page)
        painter.setPen(QPen(QColor("#E2E8F0"), 0.7, Qt.PenStyle.DotLine))
        for x in range(20, 720, 20):
            painter.drawLine(x, 0, x, 460)
        for y in range(20, 460, 20):
            painter.drawLine(0, y, 720, y)

    def load_fields(
        self,
        fields: list[dict[str, Any]],
        on_moved: Callable[[int, int, int], None],
        on_selected: Callable[[int], None],
        selected_idx: int = -1,
        overlay_mode: Optional[bool] = None,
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
            it = _DraggableFieldItem(idx, f, on_moved=on_moved, on_selected=on_selected, overlay_mode=use_overlay)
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

    def __init__(self, parent: Optional[QWidget] = None, layout_path: Optional[Path] = None, initial_tab: int = 0):
        super().__init__(parent)
        self._layout_path = layout_path
        self._layout_data: dict[str, Any] = get_ui_layout(layout_path)
        self._current_ct_idx: int = -1
        self._selected_field_idx: int = -1
        self._selected_win_field_idx: int = -1
        self._loading_ct: bool = False
        self._loading_field: bool = False
        self._loading_win: bool = False
        self._loading_win_field: bool = False
        self._win_col_checks: list[QCheckBox] = []
        self._current_win_subtab: int = 0
        self._win_subtabs_cache: dict[str, list[str]] = {}
        self._preview_cache: dict[str, tuple[Optional[QPixmap], list[dict[str, Any]]]] = {}
        self._active_win_fields: list[dict[str, Any]] = []
        self._tab3_loaded: bool = False
        self._tab4_loaded: bool = False

        self.setWindowTitle("🎨 Studio Visuel Interface & Coordonnées PDF — GestionDeclarations")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setMinimumSize(1060, 680)
        self.resize(1220, 760)

        self._build_ui()
        clamp_dialog_to_screen(self)
        self._populate_all()
        if 0 <= initial_tab < self._tabs.count():
            self._tabs.setCurrentIndex(initial_tab)

    # ── Construction UI ───────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setContentsMargins(12, 12, 12, 12)
        vl.setSpacing(10)

        hdr = QLabel(
            "<b>🎨 Studio Visuel Interface & Coordonnées PDF</b>  "
            "<span style='color:#64748B; font-size:9.5pt;'>"
            "Déplacez vos champs à la souris, prévisualisez vos fenêtres en direct et calibrez vos PDF officiels."
            "</span>"
        )
        hdr.setWordWrap(True)
        hdr.setStyleSheet("font-size:11pt;")
        vl.addWidget(hdr)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_tab_pdf(), "🎯 Coordonnées PDF")
        self._tabs.addTab(self._build_tab_sidebar(), "📑 Barre latérale")
        self._tabs.addTab(self._build_tab_custom_tabs(), "✨ Éditeur Visuel Onglets")
        self._tabs.addTab(self._build_tab_windows(), "🪟 Éditeur Visuel Fenêtres")
        self._tabs.currentChanged.connect(self._on_main_tab_changed)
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

        # 1. Palette de widgets
        pal = QGroupBox("🧰 Palette (cliquer pour ajouter)")
        pv = QVBoxLayout(pal)
        pv.setSpacing(6)
        for code, lbl in FIELD_TYPES:
            b = QPushButton(f"➕ {lbl}")
            b.setStyleSheet(_btn_style("#2563EB", "#FFFFFF"))
            b.clicked.connect(lambda _c=False, ft=code: self._add_ct_field(ft))
            pv.addWidget(b)
        btn_dup = QPushButton("📋 Dupliquer champ")
        btn_dup.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        btn_dup.clicked.connect(self._dup_selected_field)
        pv.addWidget(btn_dup)
        btn_grid = QPushButton("📐 Grille 2 colonnes")
        btn_grid.setToolTip("Réorganise proprement tous les champs en 2 colonnes alignées")
        btn_grid.setStyleSheet(_btn_style("#475569", "#FFFFFF"))
        btn_grid.clicked.connect(self._auto_arrange_ct_fields)
        pv.addWidget(btn_grid)
        pv.addStretch()
        lbl_hint = QLabel("💡 Glissez les boîtes sur le canevas pour les positionner.")
        lbl_hint.setWordWrap(True)
        lbl_hint.setStyleSheet("color:#64748B; font-size:8.5pt; font-style:italic;")
        pv.addWidget(lbl_hint)
        sp.addWidget(pal)

        # 2. Canevas visuel Drag & Drop + barre de zoom
        canvas_box = QWidget()
        cb_vl = QVBoxLayout(canvas_box)
        cb_vl.setContentsMargins(0, 0, 0, 0)
        cb_vl.setSpacing(4)
        z_bar_ct = QHBoxLayout()
        z_bar_ct.setSpacing(4)
        self._lbl_ct_zoom = QLabel("100%")
        self._lbl_ct_zoom.setStyleSheet("color:#475569; font-weight:600; font-size:8.5pt; padding:0 4px;")
        for txt_z, fn_z in [
            ("🔍 −", lambda: self._set_canvas_zoom(self._canvas, self._lbl_ct_zoom, self._canvas._zoom - 0.15)),
            ("100%", lambda: self._set_canvas_zoom(self._canvas, self._lbl_ct_zoom, 1.0)),
            ("🔍 +", lambda: self._set_canvas_zoom(self._canvas, self._lbl_ct_zoom, self._canvas._zoom + 0.15)),
            ("⊡ Ajuster", lambda: self._lbl_ct_zoom.setText(f"{int(self._canvas.fit_to_view() * 100)}%")),
        ]:
            bz = QPushButton(txt_z)
            bz.setStyleSheet(_btn_style("#E2E8F0", "#1E293B"))
            bz.clicked.connect(fn_z)
            z_bar_ct.addWidget(bz)
        z_bar_ct.addWidget(self._lbl_ct_zoom)
        z_bar_ct.addStretch()
        cb_vl.addLayout(z_bar_ct)
        self._canvas = _VisualFormCanvas()
        cb_vl.addWidget(self._canvas, stretch=1)
        sp.addWidget(canvas_box)

        # 3. Inspecteur de propriétés du champ sélectionné
        insp = QGroupBox("⚙️ Propriétés du champ sélectionné")
        fi = QFormLayout(insp)
        fi.setSpacing(8)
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
        btn_del_f = QPushButton("🗑️ Supprimer ce champ")
        btn_del_f.setStyleSheet(_btn_style("#DC2626", "#FFFFFF"))
        btn_del_f.clicked.connect(self._del_selected_field)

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
        for key, lbl in CUSTOMIZABLE_WINDOWS:
            self._cb_win_select.addItem(lbl, userData=key)
        self._cb_win_select.currentIndexChanged.connect(self._on_win_combo_changed)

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

        from PySide6.QtWidgets import QScrollArea
        self._cols_box = QGroupBox("Colonnes visibles (cliquer pour afficher/masquer)")
        cols_box_vl = QVBoxLayout(self._cols_box)
        cols_box_vl.setContentsMargins(6, 6, 6, 6)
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
        ]:
            bz = QPushButton(txt_z)
            bz.setStyleSheet(_btn_style("#E2E8F0", "#1E293B"))
            bz.clicked.connect(fn_z)
            z_bar_w.addWidget(bz)
        z_bar_w.addWidget(self._lbl_win_zoom)
        z_bar_w.addStretch()
        rv.addLayout(z_bar_w)

        self._win_canvas = _VisualFormCanvas()
        self._win_canvas.on_drop = self._on_win_canvas_drop
        rv.addWidget(self._win_canvas, stretch=1)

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
        btn_wf_reset = QPushButton("🔄 Défaut")
        btn_wf_reset.setToolTip("Recharger la disposition par défaut des champs de cette fenêtre")
        btn_wf_reset.setStyleSheet(_btn_style("#D97706", "#FFFFFF"))
        btn_wf_reset.clicked.connect(self._reset_selected_window_fields)
        for widget_i in (self._ed_wf_label, self._cb_wf_lbl_pos, self._chk_wf_vis, self._sp_wf_x, self._sp_wf_y, self._sp_wf_w, btn_wf_reset):
            w_insp.addWidget(widget_i)
        rv.addLayout(w_insp)

        for sig_wf in (
            self._ed_wf_label.textChanged,
            self._cb_wf_lbl_pos.currentIndexChanged,
            self._chk_wf_vis.toggled,
            self._sp_wf_x.valueChanged,
            self._sp_wf_y.valueChanged,
            self._sp_wf_w.valueChanged,
        ):
            sig_wf.connect(self._on_win_field_inspector_changed)
        self._ed_wf_label.editingFinished.connect(self._refresh_win_live_preview)
        self._cb_wf_lbl_pos.currentIndexChanged.connect(self._refresh_win_live_preview)
        self._chk_wf_vis.toggled.connect(self._refresh_win_live_preview)
        self._sp_wf_x.editingFinished.connect(self._refresh_win_live_preview)
        self._sp_wf_y.editingFinished.connect(self._refresh_win_live_preview)
        self._sp_wf_w.editingFinished.connect(self._refresh_win_live_preview)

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

    def _set_canvas_zoom(self, canvas: _VisualFormCanvas, lbl: QLabel, factor: float) -> None:
        z = canvas.set_zoom(factor)
        lbl.setText(f"{int(z * 100)}%")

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
        self._canvas.load_fields(fields, self._on_canvas_field_moved, self._on_canvas_field_selected, self._selected_field_idx)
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
        if self._current_tab_entry() is None:
            self._add_custom_tab()
        fields = self._current_tab_fields()
        n = len(fields) + 1
        y_pos = 20 + (len(fields) * 65) % 360
        fields.append({
            "key": f"champ_{n}",
            "label": f"Champ {n}",
            "type": ftype,
            "default": "",
            "x": 20,
            "y": y_pos,
            "w": 300,
            "h": 90 if ftype == "multiline" else (36 if ftype in ("checkbox", "label") else 54),
        })
        self._selected_field_idx = len(fields) - 1
        self._canvas.load_fields(fields, self._on_canvas_field_moved, self._on_canvas_field_selected, self._selected_field_idx)
        self._load_field_inspector()

    def _dup_selected_field(self) -> None:
        if self._current_tab_entry() is None or self._selected_field_idx < 0:
            return
        fields = self._current_tab_fields()
        if 0 <= self._selected_field_idx < len(fields):
            dup = copy.deepcopy(fields[self._selected_field_idx])
            n = len(fields) + 1
            dup["key"] = f"{dup.get('key', 'champ')}_{n}"
            dup["label"] = f"{dup.get('label', 'Champ')} (copie)"
            dup["y"] = int(dup.get("y", 20)) + 60
            fields.append(dup)
            self._selected_field_idx = len(fields) - 1
            self._canvas.load_fields(fields, self._on_canvas_field_moved, self._on_canvas_field_selected, self._selected_field_idx)
            self._load_field_inspector()

    def _auto_arrange_ct_fields(self) -> None:
        if self._current_tab_entry() is None:
            return
        fields = self._current_tab_fields()
        if not fields:
            return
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
        self._canvas.load_fields(fields, self._on_canvas_field_moved, self._on_canvas_field_selected, self._selected_field_idx)
        self._load_field_inspector()

    def _del_selected_field(self) -> None:
        if self._current_tab_entry() is None or self._selected_field_idx < 0:
            return
        fields = self._current_tab_fields()
        if 0 <= self._selected_field_idx < len(fields):
            fields.pop(self._selected_field_idx)
            self._selected_field_idx = min(self._selected_field_idx, len(fields) - 1)
            self._canvas.load_fields(fields, self._on_canvas_field_moved, self._on_canvas_field_selected, self._selected_field_idx)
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

    def _refresh_ct_field_combo(self) -> None:
        if not hasattr(self, "_cb_ct_field_select"):
            return
        fields = self._current_tab_fields()
        self._cb_ct_field_select.blockSignals(True)
        try:
            self._cb_ct_field_select.clear()
            for idx, f in enumerate(fields):
                lbl = str(f.get("label") or f.get("key") or f"Champ {idx + 1}")
                key = str(f.get("key") or "")
                txt = f"{idx + 1}. {lbl}" + (f" ({key})" if key and key != lbl else "")
                self._cb_ct_field_select.addItem(txt, userData=idx)
            if 0 <= self._selected_field_idx < len(fields):
                self._cb_ct_field_select.setCurrentIndex(self._selected_field_idx)
        finally:
            self._cb_ct_field_select.blockSignals(False)

    def _on_ct_field_combo_changed(self, idx: int) -> None:
        if self._loading_field or idx < 0:
            return
        self._selected_field_idx = idx
        self._canvas.select_field_index(idx)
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
        self._canvas.load_fields(fields, self._on_canvas_field_moved, self._on_canvas_field_selected, self._selected_field_idx)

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
                _btn_style("#2563EB", "#FFFFFF") if is_cur else _btn_style("#E2E8F0", "#1E293B")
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
            fields, self._on_win_canvas_field_moved, self._on_win_canvas_field_selected, self._selected_win_field_idx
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
                w_old = item.widget() if item is not None else None
                if w_old is not None:
                    w_old.deleteLater()
            self._win_col_checks.clear()
            cols = WINDOW_COLUMNS.get(key, [])
            hidden_set = set(cfg.get("hidden_columns") or [])
            if not cols:
                lb = QLabel("Aucun tableau configurable pour cette fenêtre.")
                lb.setStyleSheet("color:#64748B; font-style:italic; font-size:8.5pt;")
                self._cols_layout.addWidget(lb)
            else:
                for idx_c, cname in enumerate(cols):
                    cb = QCheckBox(f"Colonne {idx_c} : {cname}")
                    cb.setChecked(idx_c not in hidden_set)
                    cb.toggled.connect(self._store_selected_window_cfg)
                    self._cols_layout.addWidget(cb)
                    self._win_col_checks.append(cb)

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
            fields, self._on_win_canvas_field_moved, self._on_win_canvas_field_selected, self._selected_win_field_idx
        )
        self._load_win_field_inspector()

    def _refresh_win_field_combo(self, fields: list[dict[str, Any]]) -> None:
        if not hasattr(self, "_cb_win_field_select"):
            return
        self._cb_win_field_select.blockSignals(True)
        try:
            self._cb_win_field_select.clear()
            for idx, f in enumerate(fields):
                lbl = str(f.get("label") or f.get("key") or f"Champ {idx + 1}")
                key = str(f.get("key") or "")
                prefix = "🚫 " if not bool(f.get("visible", True)) else ""
                txt = f"{prefix}{idx + 1}. {lbl}" + (f" ({key})" if key and key != lbl else "")
                self._cb_win_field_select.addItem(txt, userData=idx)
            if 0 <= self._selected_win_field_idx < len(fields):
                self._cb_win_field_select.setCurrentIndex(self._selected_win_field_idx)
        finally:
            self._cb_win_field_select.blockSignals(False)

    def _on_win_field_combo_changed(self, idx: int) -> None:
        if self._loading_win or self._loading_win_field or idx < 0:
            return
        self._selected_win_field_idx = idx
        self._win_canvas.select_field_index(idx)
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
        self._win_canvas.load_fields(
            fields, self._on_win_canvas_field_moved, self._on_win_canvas_field_selected, self._selected_win_field_idx
        )

    def _reset_selected_window_fields(self) -> None:
        key = self._cb_win_select.currentData()
        if not key:
            return
        for ck in [k for k in self._preview_cache if k.startswith(f"win:{key}:")]:
            self._preview_cache.pop(ck, None)
        self._layout_data.setdefault("windows", {}).setdefault(key, {})["fields"] = []
        self._load_selected_window_cfg()

    def _store_selected_window_cfg(self, *_args) -> None:
        if self._loading_win:
            return
        key = self._cb_win_select.currentData()
        if not key:
            return
        hcols = [i for i, cb in enumerate(self._win_col_checks) if not cb.isChecked()]
        cur_fields = self._get_or_init_window_fields(key)
        prev_cfg = self._layout_data.get("windows", {}).get(key, {})
        self._layout_data.setdefault("windows", {})[key] = {
            "title": self._ed_win_title.text().strip(),
            "width": self._sp_win_w.value(),
            "height": self._sp_win_h.value(),
            "font_size": self._sp_win_font.value(),
            "hidden_columns": hcols,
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
