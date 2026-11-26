# -*- coding: utf-8 -*-
# pdf_coords_editor_qt.py
"""
Éditeur de coordonnées PDF — PySide6
=========================================
Supporte deux templates officiels :
  1. Déclaration Mensuelle (declaration_mensuelle_arabe.pdf)
  2. Déclaration Employeur  (DEC_EMPL_2022.pdf)

Fonctionnalités :
  - Sélecteur de template (menu déroulant)
  - Aperçu visuel du template PDF page par page
  - Marqueurs de champs cliquables
  - Panneau d'édition X/Y/taille/page avec nudge directionnel
  - Filtrage par section et recherche texte
  - Sauvegarde vers pdf_coords.json ou pdf_coords_employeur.json
  - Import / Export JSON
  - Restauration aux valeurs par défaut
"""
from __future__ import annotations
from msgbox_qt import styled_critical, styled_info

import json
import logging
import os
from pathlib import Path
from typing import Optional, Any

from PySide6.QtCore import Qt, Signal, Slot, QSize
from PySide6.QtGui import (
    QBrush, QColor, QCursor, QFont, QPainter, QPen, QPixmap
)
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QFileDialog, QFrame, QGraphicsItem, QGraphicsRectItem, QGraphicsScene,
    QGraphicsTextItem, QGraphicsView, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QSpinBox, QSplitter,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget, QGridLayout
)

from theme_qt import COLORS
from config_manager import APP_DIR

logger = logging.getLogger(__name__)

# ── Chemins ───────────────────────────────────────────────────────────────────
COORDS_FILE            = APP_DIR / "pdf_coords.json"
COORDS_FILE_EMPLOYEUR  = APP_DIR / "pdf_coords_employeur.json"
TEMPLATE_MENSUELLE     = Path(__file__).parent / "templates" / "declaration_mensuelle_arabe.pdf"
TEMPLATE_EMPLOYEUR     = Path(__file__).parent / "templates" / "DEC_EMPL_2022.pdf"

# ── Modes ─────────────────────────────────────────────────────────────────────
MODE_MENSUELLE  = "mensuelle"
MODE_EMPLOYEUR  = "employeur"

# ── Sections — Déclaration Mensuelle ─────────────────────────────────────────
SECTIONS_MENSUELLE = {
    "raison":       "Identification",
    "identifiant":  "Identification",
    "matricule":    "Identification",
    "adresse":      "Identification",
    "activite":     "Identification",
    "mois":         "Identification",
    "annee":        "Identification",
    "code":         "Identification",
    "retenue":      "Retenues",
    "total_ret":    "Retenues",
    "tva":          "TVA",
    "reste_tva":    "TVA",
    "tfp":          "TFP / FOPROLOS",
    "foprolos":     "TFP / FOPROLOS",
    "dc":           "Droit de consommation",
    "total_dc":     "Droit de consommation",
    "autre_taxe":   "Autres taxes CA",
    "total_aut":    "Autres taxes CA",
    "tcl":          "TCL / Licence",
    "licence":      "TCL / Licence",
    "timbre":       "Timbre",
    "total":        "Récapitulatif",
    "ville":        "Signature",
    "date":         "Signature",
    "signature":    "Signature",
    "nom":          "Signature",
    "qualite":      "Signature",
    "mei":          "Divers",
}

# ── Sections — Déclaration Employeur ─────────────────────────────────────────
SECTIONS_EMPLOYEUR = {
    "p1_nom":          "En-tête",
    "p1_adresse":      "En-tête",
    "p1_if":           "En-tête",
    "p1_cp":           "En-tête",
    "p1_annee":        "En-tête",
    "p1_mois":         "En-tête",
    "recap_base":      "Récap pages 2-3",
    "recap_montant":   "Récap pages 2-3",
    "annexe_nom":      "Annexes bénéficiaires",
    "annexe_cin":      "Annexes bénéficiaires",
    "annexe_code":     "Annexes bénéficiaires",
    "annexe_base":     "Annexes bénéficiaires",
    "annexe_montant":  "Annexes bénéficiaires",
    "p26":             "Signature",
}

SECTION_COLORS_MENSUELLE = {
    "Identification":         "#2563EB",
    "Retenues":               "#7C3AED",
    "TVA":                    "#059669",
    "TFP / FOPROLOS":         "#D97706",
    "Droit de consommation":  "#DC2626",
    "Autres taxes CA":        "#0891B2",
    "TCL / Licence":          "#9333EA",
    "Timbre":                 "#64748B",
    "Récapitulatif":          "#B45309",
    "Signature":              "#0F766E",
    "Divers":                 "#475569",
}

SECTION_COLORS_EMPLOYEUR = {
    "En-tête":                "#2563EB",
    "Récap pages 2-3":        "#7C3AED",
    "Annexes bénéficiaires":  "#059669",
    "Signature":              "#0F766E",
}

# Alias global (mis à jour selon le mode actif)
SECTIONS      = SECTIONS_MENSUELLE
SECTION_COLORS = SECTION_COLORS_MENSUELLE


def _section_of(key: str, sections: dict | None = None) -> str:
    if sections is None:
        sections = SECTIONS_MENSUELLE
    for prefix, section in sections.items():
        if key.startswith(prefix):
            return section
    return "Divers"


# ─────────────────────────────────────────────────────────────────────────────
# Pont vers pdf_generator.py (déclaration mensuelle)
# ─────────────────────────────────────────────────────────────────────────────

def load_coords_override() -> Optional[dict]:
    """
    Charge pdf_coords.json → coordonnées déclaration mensuelle.
    Retourne None si absent ou invalide.
    """
    if not COORDS_FILE.exists():
        return None
    try:
        data = json.loads(COORDS_FILE.read_text(encoding="utf-8"))
        result = {}
        for key, entry in data.items():
            result[key] = (
                float(entry.get("x", 0)),
                float(entry.get("y", 0)),
                int(entry.get("page", 1)),
                int(entry.get("font_size", 9)),
            )
        logger.info(f"Surcharge coordonnées depuis {COORDS_FILE} : {len(result)} champs")
        return result
    except Exception as e:
        logger.warning(f"load_coords_override: {e}")
        return None


def load_coords_override_employeur() -> Optional[dict]:
    """
    Charge pdf_coords_employeur.json → coordonnées déclaration employeur.
    Retourne None si absent ou invalide.
    """
    if not COORDS_FILE_EMPLOYEUR.exists():
        return None
    try:
        data = json.loads(COORDS_FILE_EMPLOYEUR.read_text(encoding="utf-8"))
        result = {}
        for key, entry in data.items():
            result[key] = (
                float(entry.get("x", 0)),
                float(entry.get("y", 0)),
                int(entry.get("page", 1)),
                int(entry.get("font_size", 9)),
            )
        return result
    except Exception as e:
        logger.warning(f"load_coords_override_employeur: {e}")
        return None


def _load_generator_defaults() -> dict:
    """Coordonnées par défaut de pdf_generator (déclaration mensuelle)."""
    try:
        from pdf_generator import PDFGenerator
        gen = object.__new__(PDFGenerator)
        gen.db_manager = None
        gen.template_path = ""
        gen.use_template = False
        gen.arabic_font = None
        raw = gen._init_coordinates()
        result = {}
        for key, data in raw.items():
            result[key] = {
                "x":         float(data[0]),
                "y":         float(data[1]),
                "page":      int(data[2]) if len(data) >= 3 else 1,
                "font_size": int(data[3]) if len(data) >= 4 else 9,
                "label":     key.replace("_", " ").title(),
            }
        return result
    except Exception as e:
        logger.warning(f"_load_generator_defaults: {e}")
        return {}


def _load_employeur_defaults() -> dict:
    """
    Construit les coordonnées par défaut de la déclaration employeur
    à partir des constantes de dec_employeur_pdf.py.
    """
    try:
        import dec_employeur_pdf as emp

        result = {}

        # ── Page 1 : En-tête ──────────────────────────────────────────────
        result["p1_nom"]     = {"x": emp.P1_NOM_X,  "y": emp.P1_NOM_Y,
                                "page": 1, "font_size": 9,
                                "label": "Raison sociale"}
        result["p1_adresse"] = {"x": emp.P1_ADR_X,  "y": emp.P1_ADR_Y,
                                "page": 1, "font_size": 9,
                                "label": "Adresse"}
        result["p1_if"]      = {"x": emp.P1_IF_X,   "y": emp.P1_IF_Y,
                                "page": 1, "font_size": 9,
                                "label": "Identifiant fiscal"}
        result["p1_cp"]      = {"x": emp.P1_CP_X,   "y": emp.P1_CP_Y,
                                "page": 1, "font_size": 9,
                                "label": "Code postal"}

        for i, cx in enumerate(emp.P1_ANNEE_CX):
            result[f"p1_annee_{i+1}"] = {"x": cx, "y": emp.P1_ANNEE_TOP,
                                          "page": 1, "font_size": 10,
                                          "label": f"Année chiffre {i+1}"}
        for i, cx in enumerate(emp.P1_MOIS_CX):
            result[f"p1_mois_{i+1}"]  = {"x": cx, "y": emp.P1_MOIS_TOP,
                                          "page": 1, "font_size": 10,
                                          "label": f"Mois chiffre {i+1}"}

        # ── Pages 2-3 : Tableau récapitulatif ────────────────────────────
        for code, (page, y_mont, y_base) in emp.CODE_TO_ROW.items():
            x_mont = emp.P2_X_MONT if page == 2 else emp.P3_X_MONT
            x_base = emp.P2_X_BASE if page == 2 else emp.P3_X_BASE
            result[f"recap_montant_code{code}"] = {
                "x": x_mont, "y": y_mont, "page": page, "font_size": 8,
                "label": f"Code {code} — Montant retenu"
            }
            result[f"recap_base_code{code}"] = {
                "x": x_base, "y": y_base, "page": page, "font_size": 8,
                "label": f"Code {code} — Base imposable"
            }

        # ── Annexes : colonnes de chaque page de données ───────────────
        for pg, layout in emp.ANNEXE_PAGE_MAP.items():
            col_x = {
                "nom":     layout["nom"],
                "cin":     layout["cin"],
                "code":    layout["code"],
                "base":    layout["base"],
                "montant": layout["montant"],
            }
            # Utiliser la première ligne comme référence de position Y
            y_ref: float = 200.0
            if isinstance(layout, dict):
                rows_val: Any = layout.get("rows")
                if isinstance(rows_val, list) and rows_val:
                    for first_row in rows_val:
                        try:
                            y_ref = float(first_row)
                        except (ValueError, TypeError):
                            y_ref = 200.0
                        break
            for col, x in col_x.items():
                key = f"annexe_p{pg}_{col}"
                result[key] = {
                    "x": x, "y": y_ref, "page": pg, "font_size": 7,
                    "label": f"Annexe page {pg} — {col.capitalize()}"
                }

        # ── Page 26 : Signature ────────────────────────────────────────
        result["p26_lieu"]  = {"x": 150.0, "y": 720.0, "page": 26,
                               "font_size": 9, "label": "Lieu signature"}
        result["p26_date"]  = {"x": 300.0, "y": 720.0, "page": 26,
                               "font_size": 9, "label": "Date signature"}
        result["p26_nom"]   = {"x": 420.0, "y": 680.0, "page": 26,
                               "font_size": 9, "label": "Nom signataire"}

        return result

    except Exception as e:
        logger.warning(f"_load_employeur_defaults: {e}")
        return {}


# ─────────────────────────────────────────────────────────────────────────────
# Marqueur de champ sur l'aperçu PDF
# ─────────────────────────────────────────────────────────────────────────────

class _FieldMarker(QGraphicsRectItem):
    SIZE = 12

    def __init__(self, key: str, color: str, editor: "PDFCoordsEditorDialog"):
        super().__init__(-self.SIZE / 2, -self.SIZE / 2, self.SIZE, self.SIZE)
        self.key = key
        self.editor = editor
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setBrush(QBrush(QColor(color)))
        self.setPen(QPen(QColor("#ffffff"), 1.2))
        self.setZValue(10)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setToolTip(key)
        lbl = QGraphicsTextItem(key[:10], self)
        lbl.setDefaultTextColor(QColor("#ffffff"))
        lbl.setFont(QFont("Segoe UI", 4))
        lbl.setPos(self.SIZE / 2 + 2, -5)

    def mousePressEvent(self, event):
        """Gestionnaire d'événement Qt."""
        super().mousePressEvent(event)
        self.editor._on_marker_clicked(self.key)

    def set_highlight(self, on: bool):
        """Définit highlight."""
        if on:
            self.setPen(QPen(QColor("#FACC15"), 2.5))
            self.setZValue(20)
        else:
            color = self.editor._section_colors.get(
                _section_of(self.key, self.editor._sections), "#475569")
            self.setBrush(QBrush(QColor(color)))
            self.setPen(QPen(QColor("#ffffff"), 1.2))
            self.setZValue(10)


# ─────────────────────────────────────────────────────────────────────────────
# Widget aperçu PDF
# ─────────────────────────────────────────────────────────────────────────────

class _PDFPreviewWidget(QGraphicsView):
    def __init__(self, editor: "PDFCoordsEditorDialog"):
        super().__init__()
        self.editor = editor
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setBackgroundBrush(QBrush(QColor("#1e293b")))
        self._scale = 2.0
        self._page_w = 595.0
        self._page_h = 842.0
        self._markers: dict[str, _FieldMarker] = {}

    def load_page(self, pdf_path: str, page_idx: int) -> bool:
        """Charge les données dans le widget."""
        self._scene.clear()
        self._markers.clear()
        try:
            from PySide6.QtPdf import QPdfDocument
            doc = QPdfDocument(self)
            doc.load(pdf_path)
            if doc.status() != QPdfDocument.Status.Ready:
                raise Exception("PDF non lisible")
            page_idx = max(0, min(page_idx, doc.pageCount() - 1))
            sz = doc.pagePointSize(page_idx)
            self._page_w = sz.width()
            self._page_h = sz.height()
            s = self._scale
            img = doc.render(page_idx, QSize(int(self._page_w * s), int(self._page_h * s)))
            pix = QPixmap.fromImage(img)
            self._scene.addPixmap(pix)
            self._scene.setSceneRect(0, 0, pix.width(), pix.height())
            return True
        except Exception as e:
            self._scene.setSceneRect(0, 0, 595 * 2, 842 * 2)
            txt = self._scene.addText(
                f"Aperçu indisponible\n{e}\n\nTemplate PDF requis dans :\ntemplates/declaration_mensuelle_arabe.pdf",
                QFont("Segoe UI", 11))
            txt.setDefaultTextColor(QColor("#94a3b8"))
            txt.setPos(80, 320)
            return False

    def add_markers(self, coords: dict, current_page: int, section_colors: dict | None = None, sections: dict | None = None):
        """Ajoute les marqueurs de coordonnées sur la page PDF."""
        if section_colors is None:
            section_colors = SECTION_COLORS_MENSUELLE
        if sections is None:
            sections = SECTIONS_MENSUELLE
        for key, data in coords.items():
            if int(data.get("page", 1)) != current_page:
                continue
            color = section_colors.get(_section_of(key, sections), "#475569")
            marker = _FieldMarker(key, color, self.editor)
            x_scene = float(data.get("x", 0)) * self._scale
            y_scene = (self._page_h - float(data.get("y", 0))) * self._scale
            marker.setPos(x_scene, y_scene)
            self._scene.addItem(marker)
            self._markers[key] = marker

    def update_marker(self, key: str, x: float, y: float):
        """Met à jour l'état du widget."""
        if key in self._markers:
            self._markers[key].setPos(
                x * self._scale,
                (self._page_h - y) * self._scale
            )

    def highlight(self, key: str):
        """Met en surbrillance le champ sélectionné."""
        for k, m in self._markers.items():
            m.set_highlight(k == key)

    def center_on_key(self, key: str, x: float, y: float):
        """Centre la vue sur le champ identifié par la clé."""
        self.centerOn(x * self._scale, (self._page_h - y) * self._scale)

    def wheelEvent(self, event):
        """Gestionnaire d'événement Qt."""
        f = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.scale(f, f)


# ─────────────────────────────────────────────────────────────────────────────
# Dialogue principal
# ─────────────────────────────────────────────────────────────────────────────

class PDFCoordsEditorDialog(QDialog):
    """
    Éditeur visuel des coordonnées PDF.
    Supporte deux templates : Déclaration Mensuelle et Déclaration Employeur.
    """
    coords_saved = Signal(dict)

    def __init__(self, parent=None, mode: str = MODE_MENSUELLE):
        super().__init__(parent)
        self.setWindowTitle("🎯  Éditeur de coordonnées PDF")
        self.setModal(False)
        self.setMinimumSize(1100, 700)
        self.resize(1360, 840)

        self._mode           = mode
        self._defaults: dict = {}
        self._coords: dict   = {}
        self._current_page   = 1
        self._total_pages    = 10
        self._editing_key: Optional[str] = None
        self._block          = False

        # Propriétés dépendantes du mode (mises à jour par _apply_mode)
        self._sections:       dict = {}
        self._section_colors: dict = {}
        self._template_path:  str  = ""
        self._coords_file:    Path = COORDS_FILE

        self._load_all()
        self._build_ui()
        self._refresh_page()

    # ── Mode ───────────────────────────────────────────────────────────────────

    def _apply_mode(self, mode: str):
        """Configure le mode actif (mensuelle ou employeur)."""
        self._mode = mode
        if mode == MODE_EMPLOYEUR:
            self._sections       = SECTIONS_EMPLOYEUR
            self._section_colors = SECTION_COLORS_EMPLOYEUR
            self._template_path  = str(TEMPLATE_EMPLOYEUR)
            self._coords_file    = COORDS_FILE_EMPLOYEUR
            self._total_pages    = 26
        else:
            self._sections       = SECTIONS_MENSUELLE
            self._section_colors = SECTION_COLORS_MENSUELLE
            self._template_path  = str(TEMPLATE_MENSUELLE)
            self._coords_file    = COORDS_FILE
            self._total_pages    = 10

        # Mettre à jour le range de navigation
        if hasattr(self, '_page_jump'):
            self._page_jump.setRange(1, self._total_pages)
            self._page_spin.setRange(1, self._total_pages)

        # Mettre à jour la légende
        if hasattr(self, '_legend_box'):
            self._rebuild_legend()

        # Mettre à jour les sections du filtre
        if hasattr(self, '_sec_combo'):
            self._rebuild_section_combo()

    # ── Chargement ─────────────────────────────────────────────────────────────

    def _load_all(self):
        self._apply_mode(self._mode)
        if self._mode == MODE_EMPLOYEUR:
            self._defaults = _load_employeur_defaults()
        else:
            self._defaults = _load_generator_defaults()

        self._coords = {k: dict(v) for k, v in self._defaults.items()}

        if self._coords_file.exists():
            try:
                saved = json.loads(self._coords_file.read_text(encoding="utf-8"))
                for k, v in saved.items():
                    if k in self._coords:
                        self._coords[k].update(v)
                    else:
                        self._coords[k] = dict(v)
            except Exception as e:
                logger.warning(f"_load_all: {e}")

    def _switch_mode(self, mode: str):
        """Bascule vers un autre mode, recharge tout."""
        self._mode = mode
        self._editing_key = None
        self._current_page = 1
        self._load_all()
        self._apply_mode(mode)
        self._refresh_page()
        lbl = "Déclaration Mensuelle" if mode == MODE_MENSUELLE else "Déclaration Employeur"
        self._status.setText(f"Mode : {lbl} — {len(self._coords)} champs chargés")

    # ── UI ─────────────────────────────────────────────────────────────────────

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(0)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self._build_toolbar())
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_left())
        splitter.addWidget(self._build_center())
        splitter.addWidget(self._build_right())
        splitter.setSizes([300, 680, 280])
        splitter.setChildrenCollapsible(False)
        root.addWidget(splitter, stretch=1)
        root.addWidget(self._build_statusbar())

    def _btn(self, label, color, slot, shortcut="") -> QPushButton:
        b = QPushButton(label)
        b.setStyleSheet(f"""
            QPushButton {{
                background:{color}; color:#fff; border:none;
                border-radius:6px; padding:5px 13px; font-weight:600;
            }}
            QPushButton:hover {{ background:{color}CC; }}
        """)
        b.clicked.connect(slot)
        if shortcut:
            b.setShortcut(shortcut)
        return b

    def _build_toolbar(self) -> QWidget:
        bar = QWidget()
        bar.setFixedHeight(48)
        bar.setStyleSheet(
            f"background:{COLORS['surface']}; border-bottom:1px solid {COLORS['border']};")
        hl = QHBoxLayout(bar)
        hl.setContentsMargins(10, 4, 10, 4)
        hl.setSpacing(4)

        # Titre compact
        t = QLabel("🎯 Éditeur PDF")
        t.setStyleSheet(f"color:{COLORS['primary']}; font-size:11pt; font-weight:700;")
        t.setFixedWidth(120)
        hl.addWidget(t)

        # Séparateur
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet(f"color:{COLORS['border']};")
        hl.addWidget(sep)

        # Sélecteur de template
        lbl_tpl = QLabel("Template :")
        lbl_tpl.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:9pt;")
        hl.addWidget(lbl_tpl)

        self._mode_combo = QComboBox()
        self._mode_combo.setFixedWidth(200)
        self._mode_combo.setFixedHeight(30)
        self._mode_combo.setStyleSheet(
            f"background:{COLORS['surface_hover']}; color:{COLORS['text_primary']};"
            "border-radius:4px; padding:2px 6px; font-weight:600; font-size:9pt;")
        self._mode_combo.addItem("📋 Déclaration Mensuelle", userData=MODE_MENSUELLE)
        self._mode_combo.addItem("📄 Déclaration Employeur", userData=MODE_EMPLOYEUR)
        idx = 0 if self._mode == MODE_MENSUELLE else 1
        self._mode_combo.setCurrentIndex(idx)
        self._mode_combo.currentIndexChanged.connect(
            lambda _: self._switch_mode(self._mode_combo.currentData()))
        hl.addWidget(self._mode_combo)

        hl.addStretch()

        # Boutons compacts avec icône + label court
        BTN_H = 30
        for label, color, slot, shortcut in [
            ("💾 Sauvegarder",  COLORS["success"], self._save,        "Ctrl+S"),
            ("↩ Réinitialiser", COLORS["warning"], self._reset_all,   ""),
            ("🔍 Débogage",     COLORS["info"],    self._debug_pdf,   ""),
            ("📂 Importer",     COLORS["primary"], self._import_json, ""),
            ("📤 Exporter",     "#7C3AED",          self._export_json, ""),
            ("✖ Fermer",       COLORS["error"],   self.accept,        "Ctrl+W"),
        ]:
            b = self._btn(label, color, slot, shortcut)
            b.setFixedHeight(BTN_H)
            b.setStyleSheet(
                f"QPushButton {{background:{color}; color:#fff; border:none;"
                f"border-radius:5px; padding:0 10px; font-weight:600; font-size:9pt;}}"
                f"QPushButton:hover {{background:{color}CC;}}")
            hl.addWidget(b)
        return bar

    def _build_left(self) -> QWidget:
        w = QWidget()
        w.setMinimumWidth(300)
        vl = QVBoxLayout(w)
        vl.setContentsMargins(8, 8, 4, 8)
        vl.setSpacing(5)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Section :"))
        self._sec_combo = QComboBox()
        self._rebuild_section_combo()
        self._sec_combo.currentIndexChanged.connect(self._refresh_table)
        row1.addWidget(self._sec_combo, 1)
        vl.addLayout(row1)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Rechercher un champ…")
        self._search.textChanged.connect(self._refresh_table)
        vl.addWidget(self._search)

        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(["Champ", "Pg", "X", "Y", "Taille"])
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.setShowGrid(False)
        # Colonnes : Champ prend tout l'espace disponible
        header = self._table.horizontalHeader()
        from PySide6.QtWidgets import QHeaderView
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(1, 28)
        self._table.setColumnWidth(2, 48)
        self._table.setColumnWidth(3, 48)
        self._table.setColumnWidth(4, 42)
        self._table.setStyleSheet(
            "QTableWidget { font-size: 9pt; }"
            "QHeaderView::section { font-size: 8pt; padding: 2px; }")
        self._table.currentCellChanged.connect(lambda row, *_: self._on_row_changed(row))
        vl.addWidget(self._table, stretch=1)

        self._legend_box = QGroupBox("Légende")
        self._legend_box.setStyleSheet("QGroupBox { font-size: 8pt; }")
        vl.addWidget(self._legend_box)
        self._rebuild_legend()
        return w

    def _rebuild_section_combo(self):
        """Reconstruit le combo de sections selon le mode actif."""
        self._sec_combo.blockSignals(True)
        self._sec_combo.clear()
        self._sec_combo.addItem("Toutes", userData=None)
        sections_display = sorted(set(self._sections.values()))
        for s in sections_display:
            self._sec_combo.addItem(s, userData=s)
        self._sec_combo.blockSignals(False)

    def _rebuild_legend(self):
        """Reconstruit la légende des couleurs selon le mode actif."""
        # Vider le layout existant
        lay = self._legend_box.layout()
        if lay is not None:
            while lay.count():
                item = lay.takeAt(0)
                if item is not None:
                    w = item.widget()
                    if w is not None:
                        w.deleteLater()

        if isinstance(lay, QGridLayout):
            lg = lay
        else:
            lg = QGridLayout(self._legend_box)

        lg.setSpacing(2)
        for i, (section, color) in enumerate(self._section_colors.items()):
            dot = QLabel("●")
            dot.setStyleSheet(f"color:{color}; font-size:12pt;")
            lg.addWidget(dot, i // 2, (i % 2) * 2)
            lbl = QLabel(section)
            lbl.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:8pt;")
            lg.addWidget(lbl, i // 2, (i % 2) * 2 + 1)

    def _build_center(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(4, 8, 4, 8)
        vl.setSpacing(5)

        # ── Barre de navigation ───────────────────────────────────────────
        nav_bar = QWidget()
        nav_bar.setFixedHeight(36)
        nav_bar.setStyleSheet(
            f"background:{COLORS['surface_hover']}; border-radius:6px;")
        nav = QHBoxLayout(nav_bar)
        nav.setContentsMargins(6, 2, 6, 2)
        nav.setSpacing(4)

        NAV_BTN = "QPushButton {background:transparent; border:none; font-size:11pt; padding:2px 6px;}"                   "QPushButton:hover {background:" + COLORS['border'] + "; border-radius:4px;}"                   "QPushButton:disabled {color:" + COLORS['text_secondary'] + ";}"

        self._prev_btn = QPushButton("◀")
        self._prev_btn.setFixedSize(28, 28)
        self._prev_btn.setStyleSheet(NAV_BTN)
        self._prev_btn.clicked.connect(lambda: self._go_page(self._current_page - 1))
        nav.addWidget(self._prev_btn)

        self._page_lbl = QLabel("Page 1 / 10")
        self._page_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._page_lbl.setFixedWidth(80)
        self._page_lbl.setStyleSheet(
            f"color:{COLORS['text_primary']}; font-weight:600; font-size:9pt;")
        nav.addWidget(self._page_lbl)

        self._next_btn = QPushButton("▶")
        self._next_btn.setFixedSize(28, 28)
        self._next_btn.setStyleSheet(NAV_BTN)
        self._next_btn.clicked.connect(lambda: self._go_page(self._current_page + 1))
        nav.addWidget(self._next_btn)

        nav.addWidget(QLabel("|"))

        self._page_jump = QSpinBox()
        self._page_jump.setRange(1, 10)
        self._page_jump.setPrefix("p.")
        self._page_jump.setFixedSize(58, 28)
        self._page_jump.setStyleSheet("font-size:9pt;")
        self._page_jump.valueChanged.connect(lambda v: self._go_page(v))
        nav.addWidget(self._page_jump)

        nav.addStretch()

        # Zoom
        btn_fit = QPushButton("⊞ Ajuster")
        btn_fit.setFixedHeight(28)
        btn_fit.setStyleSheet(
            f"background:{COLORS['surface']}; border:1px solid {COLORS['border']};"
            "border-radius:4px; padding:0 8px; font-size:9pt;")
        btn_fit.clicked.connect(lambda: self._preview.fitInView(
            self._preview._scene.sceneRect(),
            Qt.AspectRatioMode.KeepAspectRatio))
        nav.addWidget(btn_fit)

        self._markers_cb = QCheckBox("Marqueurs")
        self._markers_cb.setChecked(True)
        self._markers_cb.setStyleSheet("font-size:9pt;")
        self._markers_cb.toggled.connect(lambda _: self._refresh_page())
        nav.addWidget(self._markers_cb)

        vl.addWidget(nav_bar)

        # ── Aperçu PDF ────────────────────────────────────────────────────
        self._preview = _PDFPreviewWidget(self)
        self._preview.setStyleSheet(
            f"border: 1px solid {COLORS['border']}; border-radius: 4px;")
        vl.addWidget(self._preview, stretch=1)

        # ── Aide courte ───────────────────────────────────────────────────
        hint = QLabel(
            "💡 Clic marqueur = sélection  •  Molette = zoom  •  Drag = défilement")
        hint.setStyleSheet(
            f"color:{COLORS['text_secondary']}; font-size:8pt; padding:2px 4px;")
        vl.addWidget(hint)
        return w

    def _build_right(self) -> QWidget:
        w = QWidget()
        w.setMinimumWidth(260)
        w.setMaximumWidth(320)
        vl = QVBoxLayout(w)
        vl.setContentsMargins(4, 6, 8, 6)
        vl.setSpacing(6)

        LABEL_STYLE = f"color:{COLORS['text_secondary']}; font-size:9pt;"
        SPIN_H = 26

        def lbl(text):
            """Crée et retourne un QLabel stylisé."""
            l = QLabel(text)
            l.setStyleSheet(LABEL_STYLE)
            return l

        # ── Champ sélectionné ─────────────────────────────────────────────
        sel_box = QGroupBox("Champ sélectionné")
        sel_box.setStyleSheet("QGroupBox {font-size:9pt; font-weight:600;}")
        gl = QGridLayout(sel_box)
        gl.setSpacing(5)
        gl.setContentsMargins(8, 12, 8, 8)

        # Nom du champ en surbrillance
        self._key_lbl = QLabel("—")
        self._key_lbl.setStyleSheet(
            f"color:{COLORS['primary']}; font-weight:700; font-size:10pt;"
            f"background:{COLORS['primary_50']}; border-radius:4px; padding:4px 6px;")
        self._key_lbl.setWordWrap(True)
        self._key_lbl.setMinimumHeight(32)
        gl.addWidget(self._key_lbl, 0, 0, 1, 2)

        # Label
        gl.addWidget(lbl("Label :"), 1, 0, Qt.AlignmentFlag.AlignRight)
        self._lbl_edit = QLineEdit()
        self._lbl_edit.setPlaceholderText("Libellé…")
        self._lbl_edit.setFixedHeight(SPIN_H)
        self._lbl_edit.textChanged.connect(self._on_label_changed)
        gl.addWidget(self._lbl_edit, 1, 1)

        # X / Y sur la même ligne
        xy_row = QHBoxLayout()
        xy_row.setSpacing(4)
        gl.addWidget(lbl("X :"), 2, 0, Qt.AlignmentFlag.AlignRight)
        self._x_spin = self._coord_spin(0, 600)
        self._x_spin.setFixedHeight(SPIN_H)
        self._x_spin.valueChanged.connect(self._on_coord_changed)
        gl.addWidget(self._x_spin, 2, 1)

        gl.addWidget(lbl("Y :"), 3, 0, Qt.AlignmentFlag.AlignRight)
        self._y_spin = self._coord_spin(0, 900)
        self._y_spin.setFixedHeight(SPIN_H)
        self._y_spin.valueChanged.connect(self._on_coord_changed)
        gl.addWidget(self._y_spin, 3, 1)

        # Page / Police sur la même ligne
        pg_pol = QHBoxLayout()
        pg_pol.setSpacing(4)
        self._page_spin = QSpinBox()
        self._page_spin.setRange(1, 10)
        self._page_spin.setPrefix("p.")
        self._page_spin.setFixedHeight(SPIN_H)
        self._page_spin.setFixedWidth(58)
        self._page_spin.valueChanged.connect(self._on_page_changed)
        self._size_spin = QSpinBox()
        self._size_spin.setRange(6, 24)
        self._size_spin.setSuffix(" pt")
        self._size_spin.setFixedHeight(SPIN_H)
        self._size_spin.setFixedWidth(58)
        self._size_spin.valueChanged.connect(self._on_coord_changed)
        pg_pol.addWidget(lbl("Page :"))
        pg_pol.addWidget(self._page_spin)
        pg_pol.addSpacing(6)
        pg_pol.addWidget(lbl("Police :"))
        pg_pol.addWidget(self._size_spin)
        pg_pol.addStretch()
        gl.addLayout(pg_pol, 4, 0, 1, 2)

        # Nudge compact
        nudge_row = QHBoxLayout()
        nudge_row.setSpacing(3)
        nudge_lbl = lbl("Nudge :")
        nudge_row.addWidget(nudge_lbl)
        for arrow, dx, dy in [("←", -1, 0), ("→", 1, 0), ("↑", 0, 1), ("↓", 0, -1)]:
            b = QPushButton(arrow)
            b.setFixedSize(24, 24)
            b.setStyleSheet(
                f"QPushButton {{background:{COLORS['surface_hover']}; border:1px solid {COLORS['border']};"
                f"border-radius:4px; font-weight:600;}}"
                f"QPushButton:hover {{background:{COLORS['border']};}}")
            b.clicked.connect(lambda _, dx=dx, dy=dy: self._nudge(dx, dy))
            nudge_row.addWidget(b)
        nudge_row.addStretch()
        gl.addLayout(nudge_row, 5, 0, 1, 2)

        # Bouton restaurer
        btn_restore = QPushButton("↩ Restaurer ce champ")
        btn_restore.setFixedHeight(28)
        btn_restore.setStyleSheet(
            f"QPushButton {{background:{COLORS['warning']}; color:#fff; border:none;"
            f"border-radius:5px; font-weight:600; font-size:9pt;}}"
            f"QPushButton:hover {{background:{COLORS['accent']};}}")
        btn_restore.clicked.connect(self._restore_field)
        gl.addWidget(btn_restore, 6, 0, 1, 2)

        vl.addWidget(sel_box)

        # ── Valeur par défaut ─────────────────────────────────────────────
        def_box = QGroupBox("Valeur par défaut")
        def_box.setStyleSheet("QGroupBox {font-size:9pt;}")
        dl = QVBoxLayout(def_box)
        dl.setContentsMargins(8, 10, 8, 8)
        self._def_lbl = QLabel("—")
        self._def_lbl.setStyleSheet(
            f"color:{COLORS['text_secondary']}; font-size:9pt; font-family:monospace;")
        self._def_lbl.setWordWrap(True)
        dl.addWidget(self._def_lbl)
        vl.addWidget(def_box)

        # ── Référence ReportLab (collapsible) ─────────────────────────────
        ref_box = QGroupBox("Référence ReportLab")
        ref_box.setStyleSheet("QGroupBox {font-size:9pt;}")
        rl = QGridLayout(ref_box)
        rl.setContentsMargins(8, 10, 8, 8)
        rl.setSpacing(2)
        REF_DATA = [
            ("A4 :", "595 × 842 pts"),
            ("1 pt =", "0.353 mm"),
            ("1 mm =", "2.835 pts"),
            ("Origine :", "bas-gauche"),
            ("Marge bas :", "~20–50 pts"),
            ("Marge haut :", "~800–820 pts"),
        ]
        for i, (k, v) in enumerate(REF_DATA):
            lk = QLabel(k)
            lk.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:8pt;")
            lv = QLabel(v)
            lv.setStyleSheet(
                f"color:{COLORS['text_primary']}; font-size:8pt; font-weight:600;")
            rl.addWidget(lk, i, 0)
            rl.addWidget(lv, i, 1)
        vl.addWidget(ref_box)
        vl.addStretch()
        return w

    def _build_statusbar(self) -> QWidget:
        bar = QWidget()
        bar.setFixedHeight(26)
        bar.setStyleSheet(
            f"background:{COLORS['surface']}; border-top:1px solid {COLORS['border']};")
        hl = QHBoxLayout(bar)
        hl.setContentsMargins(10, 2, 10, 2)
        self._status = QLabel("Prêt.")
        self._status.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:9pt;")
        hl.addWidget(self._status)
        hl.addStretch()
        self._count = QLabel("")
        self._count.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:9pt;")
        hl.addWidget(self._count)
        return bar

    @staticmethod
    def _coord_spin(mn, mx) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setMinimum(mn); s.setMaximum(mx)
        s.setDecimals(1); s.setSingleStep(1.0)
        s.setMinimumWidth(95)
        return s

    # ── Navigation ─────────────────────────────────────────────────────────────

    def _go_page(self, p: int):
        p = max(1, min(p, self._total_pages))
        if p == self._current_page:
            return
        self._current_page = p
        self._refresh_page()

    def _refresh_page(self):
        p = self._current_page
        self._page_lbl.setText(f"Page {p} / {self._total_pages}")
        self._prev_btn.setEnabled(p > 1)
        self._next_btn.setEnabled(p < self._total_pages)
        self._block = True
        self._page_jump.setValue(p)
        self._block = False

        ok = self._preview.load_page(self._template_path, p - 1)
        if self._markers_cb.isChecked():
            self._preview.add_markers(
                self._coords, p,
                section_colors=self._section_colors,
                sections=self._sections)
        if self._editing_key:
            d = self._coords.get(self._editing_key, {})
            if int(d.get("page", 1)) == p:
                self._preview.highlight(self._editing_key)

        self._refresh_table()
        n_page = sum(1 for d in self._coords.values() if int(d.get("page", 1)) == p)
        self._count.setText(f"{n_page} champs / page  |  {len(self._coords)} total")
        if ok:
            mode_lbl = "Employeur" if self._mode == MODE_EMPLOYEUR else "Mensuelle"
            self._status.setText(f"✅ Template {mode_lbl} chargé")
        else:
            self._status.setText(f"⚠️ Template absent : {Path(self._template_path).name}")

    # ── Table ──────────────────────────────────────────────────────────────────

    @Slot()
    def _refresh_table(self):
        sec_filter = self._sec_combo.currentData()
        search = self._search.text().lower().strip()
        t = self._table
        t.setRowCount(0)
        for key, data in sorted(self._coords.items()):
            sec = _section_of(key, self._sections)
            if sec_filter and sec != sec_filter:
                continue
            if search and search not in key.lower() and search not in data.get("label","").lower():
                continue
            r = t.rowCount(); t.insertRow(r)
            color = QColor(self._section_colors.get(sec, "#475569"))
            color.setAlpha(28)
            selected = (key == self._editing_key)
            for c, (val, align) in enumerate([
                (key,                                 Qt.AlignmentFlag.AlignLeft),
                (str(int(data.get("page", 1))),       Qt.AlignmentFlag.AlignCenter),
                (f"{data.get('x', 0):.1f}",          Qt.AlignmentFlag.AlignRight),
                (f"{data.get('y', 0):.1f}",          Qt.AlignmentFlag.AlignRight),
                (str(int(data.get("font_size", 9))), Qt.AlignmentFlag.AlignCenter),
            ]):
                item = QTableWidgetItem(str(val))
                item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if selected:
                    item.setBackground(QBrush(QColor(COLORS["primary_50"])))
                else:
                    item.setBackground(QBrush(color))
                if c == 0:
                    item.setData(Qt.ItemDataRole.UserRole, key)
                t.setItem(r, c, item)

    def _on_row_changed(self, row: int):
        if row < 0:
            return
        item = self._table.item(row, 0)
        if item is not None:
            k = item.data(Qt.ItemDataRole.UserRole)
            if k:
                self._select_field(str(k))

    # ── Sélection ─────────────────────────────────────────────────────────────

    def _select_field(self, key: str):
        if key not in self._coords:
            return
        self._editing_key = key
        data = self._coords[key]
        page = int(data.get("page", 1))

        if page != self._current_page:
            self._current_page = page
            self._refresh_page()

        self._block = True
        self._key_lbl.setText(key)
        self._lbl_edit.setText(data.get("label", key))
        self._x_spin.setValue(float(data.get("x", 0)))
        self._y_spin.setValue(float(data.get("y", 0)))
        self._page_spin.setValue(page)
        self._size_spin.setValue(int(data.get("font_size", 9)))
        self._block = False

        if key in self._defaults:
            d = self._defaults[key]
            self._def_lbl.setText(
                f"x={d['x']:.1f}  y={d['y']:.1f}  "
                f"page={d['page']}  taille={d['font_size']}")
        else:
            self._def_lbl.setText("(pas de valeur par défaut)")

        self._preview.highlight(key)
        self._preview.center_on_key(key, float(data.get("x", 0)), float(data.get("y", 0)))
        self._refresh_table()
        self._status.setText(f"Sélectionné : {key}")

    def _on_marker_clicked(self, key: str):
        """Sélectionne le champ cliqué dans l'éditeur et synchronise la table.

        Note : _select_field() → _refresh_table() supprime et recrée tous les
        QTableWidgetItem (setRowCount(0)). On ne capture donc aucun item
        avant le refresh — on le retrouve par UserRole data après.
        """
        self._select_field(key)
        # Après refresh, chercher la ligne correspondant à key via UserRole
        # (plus fiable que findItems qui peut retourner des wrappers stale)
        try:
            for row in range(self._table.rowCount()):
                cell = self._table.item(row, 0)
                if cell is not None and cell.data(Qt.ItemDataRole.UserRole) == key:
                    self._table.selectRow(row)
                    self._table.scrollToItem(cell)
                    break
        except RuntimeError:
            pass  # C++ object déjà supprimé — ignorer sans crash

    # ── Édition ───────────────────────────────────────────────────────────────

    @Slot()
    def _on_coord_changed(self):
        if self._block or not self._editing_key:
            return
        k = self._editing_key
        if k not in self._coords:
            return
        self._coords[k]["x"] = self._x_spin.value()
        self._coords[k]["y"] = self._y_spin.value()
        self._coords[k]["font_size"] = self._size_spin.value()
        self._preview.update_marker(k, self._coords[k]["x"], self._coords[k]["y"])
        self._refresh_table()

    @Slot()
    def _on_label_changed(self, text: str):
        if not self._block and self._editing_key in self._coords:
            self._coords[self._editing_key]["label"] = text

    @Slot()
    def _on_page_changed(self, value: int):
        if self._block or not self._editing_key:
            return
        if self._editing_key in self._coords:
            self._coords[self._editing_key]["page"] = value
            self._refresh_page()

    def _nudge(self, dx: float, dy: float):
        if not self._editing_key:
            return
        self._block = True
        self._x_spin.setValue(self._x_spin.value() + dx)
        self._y_spin.setValue(self._y_spin.value() + dy)
        self._block = False
        self._on_coord_changed()

    def _restore_field(self):
        k = self._editing_key
        if k and k in self._defaults:
            self._coords[k].update(self._defaults[k])
            self._select_field(k)

    # ── IO ────────────────────────────────────────────────────────────────────

    @Slot()
    def _save(self):
        try:
            self._coords_file.parent.mkdir(parents=True, exist_ok=True)
            self._coords_file.write_text(
                json.dumps(self._coords, indent=2, ensure_ascii=False),
                encoding="utf-8"
            )
            self.coords_saved.emit(self._coords)
            self._status.setText(f"✅ Sauvegardé dans {self._coords_file.name}")
            mode_lbl = "Employeur" if self._mode == MODE_EMPLOYEUR else "Mensuelle"
            styled_info(
                self, "Sauvegarde réussie",
                f"✅ {len(self._coords)} champs enregistrés ({mode_lbl}) :\n"
                f"{self._coords_file}\n\n"
                "Le générateur PDF utilisera ces coordonnées au prochain lancement."
            )
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    @Slot()
    def _reset_all(self):
        if QMessageBox.question(
            self, "Réinitialiser",
            "Réinitialiser TOUTES les coordonnées aux valeurs du générateur PDF ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) == QMessageBox.StandardButton.Yes:
            self._coords = {k: dict(v) for k, v in self._defaults.items()}
            self._editing_key = None
            self._refresh_page()
            self._status.setText("Toutes les coordonnées réinitialisées.")

    @Slot()
    def _debug_pdf(self):
        try:
            from pdf_generator import PDFGenerator
            gen = object.__new__(PDFGenerator)
            gen.db_manager = None
            gen.template_path = ""
            gen.use_template = False
            gen.arabic_font = None
            gen.coords = {
                k: (float(d.get("x", 0)), float(d.get("y", 0)),
                    int(d.get("page", 1)), int(d.get("font_size", 9)))
                for k, d in self._coords.items()
            }
            out = str(APP_DIR / "debug_coords.pdf")
            gen.generate_debug_pdf(out)
            self._status.setText(f"PDF débogage généré : {out}")
            if hasattr(os, "startfile"):
                os.startfile(out)
            else:
                styled_info(self, "PDF Débogage", f"Généré : {out}")
        except Exception as e:
            styled_critical(self, "Erreur débogage", str(e))

    @Slot()
    def _import_json(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Importer coordonnées", "", "JSON (*.json)")
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            count = 0
            for k, v in data.items():
                if k in self._coords:
                    self._coords[k].update(v)
                else:
                    self._coords[k] = dict(v)
                count += 1
            self._refresh_page()
            styled_info(self, "Import", f"{count} champ(s) importés.")
        except Exception as e:
            styled_critical(self, "Erreur import", str(e))

    @Slot()
    def _export_json(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter coordonnées", "pdf_coords_export.json", "JSON (*.json)")
        if not path:
            return
        try:
            Path(path).write_text(
                json.dumps(self._coords, indent=2, ensure_ascii=False),
                encoding="utf-8"
            )
            self._status.setText(f"✅ Exporté : {path}")
            styled_info(self, "Export", f"Exporté : {path}")
        except Exception as e:
            styled_critical(self, "Erreur export", str(e))
