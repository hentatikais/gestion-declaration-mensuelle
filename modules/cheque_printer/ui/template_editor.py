# -*- coding: utf-8 -*-
"""
Éditeur visuel de positionnement des champs (glisser-déposer) pour
les modèles de chèque / traite / virement.
"""

from PySide6.QtWidgets import (
    QGraphicsView, QGraphicsScene, QGraphicsRectItem, QGraphicsTextItem,
    QGraphicsItem, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QDoubleSpinBox, QSpinBox, QCheckBox, QComboBox, QFileDialog, QGroupBox,
    QFormLayout, QListWidget, QListWidgetItem, QSplitter, QScrollArea, QFrame
)
from PySide6.QtGui import QBrush, QColor, QPen, QFont, QPixmap
from PySide6.QtCore import Qt, QRectF, Signal
from modules.cheque_printer.database import DEFAULT_LARGEUR_PAR_CLE

PX_PER_MM = 4.0  # échelle d'affichage à l'écran


class FieldItem(QGraphicsTextItem):
    """Un champ déplaçable représentant une donnée du document (montant, nom, date, etc.)."""

    def __init__(self, key, label, x_mm, y_mm, size=10, bold=False, align="left", largeur=100,
                 options=None):
        super().__init__(f"[{label}]")
        # Options facultatives conservées à l'enregistrement (cases par chiffre,
        # réduction de police...) : voir champ_render.py
        self.options = dict(options or {})
        self.key = key
        self.label = label
        self.font_size = size
        self.bold = bold
        self.align = align
        self.largeur_mm = largeur
        self.guide_rect = None  # assigné par le canvas: rectangle indiquant la zone allouée
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setDefaultTextColor(QColor("#1a4d8f"))
        self._apply_font()
        self.setPos(x_mm * PX_PER_MM, y_mm * PX_PER_MM)

    def _apply_font(self):
        f = QFont("Arial", max(6, int(self.font_size)))
        f.setBold(self.bold)
        self.setFont(f)

    def set_style(self, size, bold):
        self.font_size = size
        self.bold = bold
        self._apply_font()
        self._sync_guide_rect()

    def set_largeur(self, largeur_mm):
        self.largeur_mm = largeur_mm
        self._sync_guide_rect()

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange:
            self._sync_guide_rect(value)
        return super().itemChange(change, value)

    def _sync_guide_rect(self, pos=None):
        if self.guide_rect is None:
            return
        p = pos if pos is not None else self.pos()
        # Hauteur indicative du repère (~3 lignes de texte à la taille de police courante)
        hauteur_guide_px = max(20, self.font_size * 3 * 1.1)
        self.guide_rect.setRect(p.x(), p.y(), self.largeur_mm * PX_PER_MM, hauteur_guide_px)

    def pos_mm(self):
        p = self.pos()
        return round(p.x() / PX_PER_MM, 1), round(p.y() / PX_PER_MM, 1)

    def to_dict(self):
        x, y = self.pos_mm()
        return {
            "key": self.key, "label": self.label, "x": x, "y": y,
            "size": self.font_size, "bold": self.bold, "align": self.align,
            "largeur": self.largeur_mm,
            **self.options,
        }


class TemplateCanvas(QGraphicsView):
    """Zone graphique représentant le document (chèque/traite/virement) avec ses champs déplaçables."""

    selection_changed = Signal(object)

    def __init__(self, largeur_mm=175, hauteur_mm=80, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHint(self.renderHints())
        self.setBackgroundBrush(QBrush(QColor("#e8e8e8")))
        self.field_items = []
        self.background_item = None
        self.set_document_size(largeur_mm, hauteur_mm)
        self._scene.selectionChanged.connect(self._on_selection_changed)

    def _on_selection_changed(self):
        items = self._scene.selectedItems()
        self.selection_changed.emit(items[0] if items else None)

    def set_document_size(self, largeur_mm, hauteur_mm):
        self.largeur_mm = largeur_mm
        self.hauteur_mm = hauteur_mm
        w, h = largeur_mm * PX_PER_MM, hauteur_mm * PX_PER_MM
        self._scene.setSceneRect(-10, -10, w + 20, h + 20)
        # Rectangle représentant le document
        if hasattr(self, "doc_rect") and self.doc_rect in self._scene.items():
            self._scene.removeItem(self.doc_rect)
        self.doc_rect = QGraphicsRectItem(0, 0, w, h)
        self.doc_rect.setBrush(QBrush(QColor("#ffffff")))
        self.doc_rect.setPen(QPen(QColor("#888888"), 1, Qt.PenStyle.DashLine))
        self.doc_rect.setZValue(-10)
        self._scene.addItem(self.doc_rect)
        self._draw_grid(w, h)
        self.fitInView(self._scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def _draw_grid(self, w, h):
        pen = QPen(QColor("#dddddd"))
        step = 10 * PX_PER_MM  # grille tous les 10mm
        x = 0
        while x <= w:
            line = self._scene.addLine(x, 0, x, h, pen)
            line.setZValue(-9)
            x += step
        y = 0
        while y <= h:
            line = self._scene.addLine(0, y, w, y, pen)
            line.setZValue(-9)
            y += step

    def set_background_image(self, path):
        # Charge l'image via PIL (avec correction EXIF fiable), plutôt que
        # de dépendre du support EXIF de Qt qui varie selon la plateforme.
        from modules.cheque_printer.image_utils import charger_pixmap_oriente
        pix = charger_pixmap_oriente(path)
        if pix.isNull():
            return
        if self.background_item:
            self._scene.removeItem(self.background_item)
        w, h = self.largeur_mm * PX_PER_MM, self.hauteur_mm * PX_PER_MM
        scaled = pix.scaled(
            int(w), int(h),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        from PySide6.QtWidgets import QGraphicsPixmapItem
        self.background_item = QGraphicsPixmapItem(scaled)
        self.background_item.setZValue(-5)
        self.background_item.setOpacity(0.85)
        self._scene.addItem(self.background_item)

    def load_champs(self, champs):
        for item in self.field_items:
            if item.guide_rect is not None:
                self._scene.removeItem(item.guide_rect)
            self._scene.removeItem(item)
        self.field_items = []
        for c in champs:
            item = FieldItem(c["key"], c["label"], c["x"], c["y"],
                              c.get("size", 10), c.get("bold", False), c.get("align", "left"),
                              c.get("largeur", 100),
                              options={k: c[k] for k in ("cases_x_mm", "reduire_pour_tenir", "taille_min")
                                       if k in c})
            self._scene.addItem(item)
            self._creer_guide(item)
            self.field_items.append(item)

    def add_champ(self, key, label, x_mm=10, y_mm=10, size=10, bold=False, largeur=100, options=None):
        item = FieldItem(key, label, x_mm, y_mm, size, bold, largeur=largeur, options=options)
        self._scene.addItem(item)
        self._creer_guide(item)
        self.field_items.append(item)
        return item

    def _creer_guide(self, item):
        """Crée le rectangle pointillé indiquant la largeur allouée au champ
        (zone de retour à la ligne automatique à l'impression)."""
        guide = QGraphicsRectItem()
        guide.setPen(QPen(QColor("#f0a500"), 1, Qt.PenStyle.DashLine))
        guide.setBrush(QBrush(Qt.BrushStyle.NoBrush))
        guide.setZValue(item.zValue() - 0.5)
        self._scene.addItem(guide)
        item.guide_rect = guide
        item._sync_guide_rect()

    def remove_selected(self):
        for item in self._scene.selectedItems():
            if isinstance(item, FieldItem) and item in self.field_items:
                if item.guide_rect is not None:
                    self._scene.removeItem(item.guide_rect)
                self.field_items.remove(item)
                self._scene.removeItem(item)

    def export_champs(self):
        return [item.to_dict() for item in self.field_items]

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fitInView(self._scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)


class TemplateEditorWidget(QWidget):
    """
    Widget complet: canevas de positionnement + panneau de propriétés
    + liste des champs disponibles à ajouter selon le type de document.
    """

    CHAMPS_DISPONIBLES = {
        "cheque": [
            ("LIEU_DATE", "Lieu et date"),
            ("BENEFICIAIRE", "Bénéficiaire"),
            ("MONTANT_LETTRES", "Montant en lettres"),
            ("MONTANT_LETTRES_2", "Montant en lettres (suite)"),
            ("MONTANT_CHIFFRES", "Montant en chiffres"),
            ("MONTANT_CHIFFRES_2", "Montant en chiffres (case dupliquée)"),
            ("PAYABLE_A", "Payable à (si non pré-imprimé)"),
            ("SIGNATURE", "Signature"),
            ("NUMERO", "N° du chèque"),
        ],
        "traite": [
            ("NUMERO", "N° traite"),
            ("AGENCE_EMETTRICE", "Agence émettrice"),
            ("LIEU_EMISSION", "Lieu d'émission (haut)"),
            ("LIEU_EMISSION_2", "Lieu d'émission (bas)"),
            ("DATE_EMISSION", "Date d'émission (haut)"),
            ("DATE_EMISSION_2", "Date d'émission (bas)"),
            ("LIEU_DATE_EMISSION", "Lieu et date d'émission (ancien champ combiné)"),
            ("DATE_ECHEANCE", "Date d'échéance (haut)"),
            ("DATE_ECHEANCE_2", "Date d'échéance (bas)"),
            ("RIB_DOMICILIATION", "RIB / domiciliation bancaire (20 chiffres)"),
            ("RIB_BANQUE", "RIB - Code banque (haut)"),
            ("RIB_AGENCE", "RIB - Code agence (haut)"),
            ("RIB_COMPTE", "RIB - N° compte (haut)"),
            ("RIB_CLE", "RIB - Clé (haut)"),
            ("RIB_BANQUE_2", "RIB - Code banque (bas)"),
            ("RIB_AGENCE_2", "RIB - Code agence (bas)"),
            ("RIB_COMPTE_2", "RIB - N° compte (bas)"),
            ("RIB_CLE_2", "RIB - Clé (bas)"),
            ("MONTANT_CHIFFRES", "Montant en chiffres (haut)"),
            ("MONTANT_CHIFFRES_2", "Montant en chiffres (milieu)"),
            ("MONTANT_LETTRES", "Montant en lettres"),
            ("MONTANT_LETTRES_2", "Montant en lettres (suite)"),
            ("TIRE_NOM", "Nom du tiré (celui qui doit payer)"),
            ("TIRE_ADRESSE", "Adresse du tiré"),
            ("TIREUR_NOM", "Nom du tireur"),
            ("BENEFICIAIRE_NOM", "Bénéficiaire (à l'ordre de qui payer)"),
            ("DOMICILIATION", "Domiciliation bancaire (texte)"),
            ("SIGNATURE", "Signature du tireur"),
        ],
        "virement": [
            ("TITRE", "Titre du document"),
            ("AGENCE_EMETTRICE", "Agence émettrice"),
            ("LOCALITE", "Localité"),
            ("DATE", "Date"),
            ("DONNEUR_ORDRE_NOM", "Nom donneur d'ordre"),
            ("DONNEUR_ORDRE_COMPTE", "N° compte donneur d'ordre"),
            ("DONNEUR_ORDRE_BANQUE", "Banque du donneur d'ordre"),
            ("BENEFICIAIRE_NOM", "Nom bénéficiaire"),
            ("BENEFICIAIRE_RIB", "RIB bénéficiaire"),
            ("BENEFICIAIRE_BANQUE", "Banque bénéficiaire"),
            ("MONTANT_CHIFFRES", "Montant en chiffres"),
            ("MONTANT_LETTRES", "Montant en lettres"),
            ("MONTANT_LETTRES_2", "Montant en lettres (suite)"),
            ("MOTIF", "Motif du virement"),
            ("TOTAL", "Total des virements"),
            ("CACHET", "Cachet de la société"),
            ("SIGNATURE", "Signature autorisée"),
            *[
                entry
                for _n in range(1, 11)
                for entry in (
                    (f"LIGNE{_n}_NOM", f"Bénéficiaire {_n} - nom et prénom"),
                    (f"LIGNE{_n}_BANQUE", f"Bénéficiaire {_n} - banque"),
                    (f"LIGNE{_n}_COMPTE", f"Bénéficiaire {_n} - n° de compte"),
                    (f"LIGNE{_n}_MONTANT", f"Bénéficiaire {_n} - montant"),
                )
            ],
        ],
    }

    def __init__(self, type_doc="cheque", parent=None):
        super().__init__(parent)
        self.type_doc = type_doc
        self._build_ui()

    def _build_ui(self):
        layout = QHBoxLayout(self)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(splitter)

        # --- Canevas central ---
        self.canvas = TemplateCanvas()
        self.canvas.selection_changed.connect(self._on_field_selected)
        splitter.addWidget(self.canvas)

        # --- Panneau latéral ---
        side = QWidget()
        side_layout = QVBoxLayout(side)

        # Dimensions du document
        dim_box = QGroupBox("Dimensions du document (mm)")
        dim_form = QFormLayout(dim_box)
        self.spin_largeur = QDoubleSpinBox()
        self.spin_largeur.setRange(50, 400)
        self.spin_largeur.setValue(175)
        self.spin_largeur.valueChanged.connect(self._on_size_changed)
        self.spin_hauteur = QDoubleSpinBox()
        self.spin_hauteur.setRange(50, 400)
        self.spin_hauteur.setValue(80)
        self.spin_hauteur.valueChanged.connect(self._on_size_changed)
        dim_form.addRow("Largeur:", self.spin_largeur)
        dim_form.addRow("Hauteur:", self.spin_hauteur)
        btn_bg = QPushButton("Charger une image de fond (scan)")
        btn_bg.clicked.connect(self._choose_background)
        dim_form.addRow(btn_bg)
        side_layout.addWidget(dim_box)

        # Ajout de champs
        add_box = QGroupBox("Ajouter un champ")
        add_layout = QVBoxLayout(add_box)
        self.combo_champs = QComboBox()
        self._refresh_available_fields()
        add_layout.addWidget(self.combo_champs)
        btn_add = QPushButton("+ Ajouter au document")
        btn_add.clicked.connect(self._add_field)
        add_layout.addWidget(btn_add)
        self.btn_add_virement_row = QPushButton("+ Ajouter une ligne de bénéficiaire")
        self.btn_add_virement_row.setToolTip(
            "Ajoute automatiquement les 4 champs (Nom, Banque, N° compte, Montant) "
            "d'une ligne de bénéficiaire supplémentaire sur le modèle de virement."
        )
        self.btn_add_virement_row.clicked.connect(self._add_virement_beneficiary_row)
        self.btn_add_virement_row.setVisible(self.type_doc == "virement")
        add_layout.addWidget(self.btn_add_virement_row)
        side_layout.addWidget(add_box)

        # Liste des champs placés
        list_box = QGroupBox("Champs placés (glisser sur le document)")
        list_layout = QVBoxLayout(list_box)
        self.list_champs = QListWidget()
        self.list_champs.itemClicked.connect(self._select_from_list)
        list_layout.addWidget(self.list_champs)
        btn_del = QPushButton("Supprimer le champ sélectionné")
        btn_del.clicked.connect(self._delete_field)
        list_layout.addWidget(btn_del)
        side_layout.addWidget(list_box)

        # Propriétés du champ sélectionné
        prop_box = QGroupBox("Propriétés du champ sélectionné")
        prop_form = QFormLayout(prop_box)
        self.spin_x = QDoubleSpinBox()
        self.spin_x.setRange(0, 400)
        self.spin_x.setSuffix(" mm")
        self.spin_x.valueChanged.connect(self._apply_position_from_spin)
        self.spin_y = QDoubleSpinBox()
        self.spin_y.setRange(0, 400)
        self.spin_y.setSuffix(" mm")
        self.spin_y.valueChanged.connect(self._apply_position_from_spin)
        self.spin_size = QSpinBox()
        self.spin_size.setRange(6, 40)
        self.spin_size.valueChanged.connect(self._apply_style_from_spin)
        self.check_bold = QCheckBox("Gras")
        self.check_bold.stateChanged.connect(self._apply_style_from_spin)
        self.spin_largeur_champ = QDoubleSpinBox()
        self.spin_largeur_champ.setRange(10, 400)
        self.spin_largeur_champ.setSuffix(" mm")
        self.spin_largeur_champ.setToolTip(
            "Largeur allouée au champ : le texte revient automatiquement à la "
            "ligne s'il dépasse cette largeur (utile pour un nom de société, "
            "un RIB ou une adresse trop longs)."
        )
        self.spin_largeur_champ.valueChanged.connect(self._apply_largeur_from_spin)
        prop_form.addRow("Position X:", self.spin_x)
        prop_form.addRow("Position Y:", self.spin_y)
        prop_form.addRow("Taille police:", self.spin_size)
        prop_form.addRow(self.check_bold)
        prop_form.addRow("Largeur du champ (retour à la ligne):", self.spin_largeur_champ)
        from PySide6.QtWidgets import QLineEdit
        self.check_reduire = QCheckBox("Réduire la police pour tenir sur une ligne")
        self.check_reduire.setToolTip(
            "La taille de police est réduite automatiquement (jusqu'à 6 pt) pour que le "
            "texte tienne sur UNE ligne dans la largeur du champ (ex : RIB de 20 chiffres)."
        )
        self.check_reduire.stateChanged.connect(self._apply_reduire_from_check)
        prop_form.addRow(self.check_reduire)
        self.edit_cases = QLineEdit()
        self.edit_cases.setPlaceholderText("ex : 25.9, 30.95, 40.95")
        self.edit_cases.setToolTip(
            "Centres (en mm) des petites cases du formulaire, séparés par des virgules : "
            "un caractère est centré dans chaque case (n° de compte). Vide = texte normal."
        )
        self.edit_cases.editingFinished.connect(self._apply_cases_from_edit)
        prop_form.addRow("Cases (centres, mm) :", self.edit_cases)
        side_layout.addWidget(prop_box)

        side_layout.addStretch()
        side_scroll = QScrollArea()
        side_scroll.setWidgetResizable(True)
        side_scroll.setFrameShape(QFrame.Shape.NoFrame)
        side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side_scroll.setMinimumWidth(290)
        side_scroll.setMaximumWidth(360)
        side_scroll.setWidget(side)
        splitter.addWidget(side_scroll)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 1)

        self._current_item = None
        self._updating = False

    def set_type_doc(self, type_doc):
        self.type_doc = type_doc
        if hasattr(self, "btn_add_virement_row"):
            self.btn_add_virement_row.setVisible(self.type_doc == "virement")
        self._refresh_available_fields()

    def _refresh_available_fields(self):
        self.combo_champs.clear()
        for key, label in self.CHAMPS_DISPONIBLES.get(self.type_doc, []):
            self.combo_champs.addItem(label, key)

    def _choose_background(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choisir une image de fond", "",
                                               "Images (*.png *.jpg *.jpeg *.bmp)")
        if path:
            self.canvas.set_background_image(path)

    def _on_size_changed(self):
        self.canvas.set_document_size(self.spin_largeur.value(), self.spin_hauteur.value())

    def _add_field(self):
        idx = self.combo_champs.currentIndex()
        if idx < 0:
            return
        key = self.combo_champs.itemData(idx)
        label = self.combo_champs.currentText()
        # éviter les doublons de clé
        if any(f.key == key for f in self.canvas.field_items):
            label = f"{label} (2)"
            key = f"{key}_2"
        largeur = DEFAULT_LARGEUR_PAR_CLE.get(key, 100)
        self.canvas.add_champ(key, label, 10, 10, largeur=largeur)
        self._refresh_list()

    def _add_virement_beneficiary_row(self):
        """Ajoute les 4 champs d'une nouvelle ligne de bénéficiaire (LIGNE{k}_NOM/BANQUE/COMPTE/MONTANT)."""
        import re as _re
        existing_indices: set[int] = set()
        by_key = {f.key: f for f in self.canvas.field_items}
        for k in by_key:
            m = _re.fullmatch(r"LIGNE(\d+)_(NOM|BANQUE|COMPTE|MONTANT)", k)
            if m:
                existing_indices.add(int(m.group(1)))

        next_idx = (max(existing_indices) + 1) if existing_indices else 1
        prev_idx = max(existing_indices) if existing_indices else None

        # Estimer l'espacement vertical entre les deux dernières lignes si disponibles
        dy = 10.0
        if prev_idx is not None and (prev_idx - 1) in existing_indices:
            p_last = by_key.get(f"LIGNE{prev_idx}_NOM")
            p_prev = by_key.get(f"LIGNE{prev_idx - 1}_NOM")
            if p_last is not None and p_prev is not None:
                delta = p_last.pos_mm()[1] - p_prev.pos_mm()[1]
                if 2.0 <= delta <= 40.0:
                    dy = round(delta, 2)

        defaults = {
            "NOM": (f"Bénéficiaire {next_idx} - nom et prénom", 9.5, 62.0, 9, 92.0, {}),
            "BANQUE": (f"Bénéficiaire {next_idx} - banque", 107.5, 62.0, 9, 27.0, {"reduire_pour_tenir": True, "taille_min": 6}),
            "COMPTE": (f"Bénéficiaire {next_idx} - n° de compte", 136.5, 62.0, 9, 31.0, {"reduire_pour_tenir": True, "taille_min": 6}),
            "MONTANT": (f"Bénéficiaire {next_idx} - montant", 169.0, 62.0, 9, 30.0, {"reduire_pour_tenir": True, "taille_min": 6}),
        }
        max_y = max(10.0, self.canvas.hauteur_mm - 6.0)
        for col in ("NOM", "BANQUE", "COMPTE", "MONTANT"):
            lbl, x_d, y_d, sz_d, w_d, opts_d = defaults[col]
            ref = by_key.get(f"LIGNE{prev_idx}_{col}") if prev_idx is not None else None
            if ref is not None:
                ref_x, ref_y = ref.pos_mm()
                x_mm = ref_x
                y_mm = min(max_y, round(ref_y + dy, 2))
                sz = ref.font_size
                bold = ref.bold
                larg = ref.largeur_mm
                opts = dict(ref.options) if getattr(ref, "options", None) else dict(opts_d)
            else:
                x_mm, y_mm, sz, bold, larg, opts = x_d, min(max_y, y_d), sz_d, False, w_d, dict(opts_d)
            self.canvas.add_champ(
                f"LIGNE{next_idx}_{col}", lbl, x_mm, y_mm,
                size=sz, bold=bold, largeur=larg, options=opts,
            )
        self._refresh_list()

    def _delete_field(self):
        self.canvas.remove_selected()
        self._refresh_list()

    def _refresh_list(self):
        self.list_champs.clear()
        for item in self.canvas.field_items:
            li = QListWidgetItem(item.label)
            li.setData(Qt.ItemDataRole.UserRole, item)
            self.list_champs.addItem(li)

    def _select_from_list(self, li_item):
        item = li_item.data(Qt.ItemDataRole.UserRole)
        self.canvas._scene.clearSelection()
        item.setSelected(True)

    def _on_field_selected(self, item):
        self._current_item = item
        self._updating = True
        if item is not None:
            x, y = item.pos_mm()
            self.spin_x.setValue(x)
            self.spin_y.setValue(y)
            self.spin_size.setValue(item.font_size)
            self.check_bold.setChecked(item.bold)
            self.spin_largeur_champ.setValue(item.largeur_mm)
            self.check_reduire.setChecked(bool(item.options.get("reduire_pour_tenir")))
            self.edit_cases.setText(", ".join(str(v) for v in item.options.get("cases_x_mm", [])))
        self._updating = False

    def _apply_position_from_spin(self):
        if self._updating or not self._current_item:
            return
        self._current_item.setPos(self.spin_x.value() * PX_PER_MM, self.spin_y.value() * PX_PER_MM)

    def _apply_style_from_spin(self):
        if self._updating or not self._current_item:
            return
        self._current_item.set_style(self.spin_size.value(), self.check_bold.isChecked())

    def _apply_reduire_from_check(self):
        if self._updating or not self._current_item:
            return
        if self.check_reduire.isChecked():
            self._current_item.options["reduire_pour_tenir"] = True
            self._current_item.options.setdefault("taille_min", 6)
        else:
            self._current_item.options.pop("reduire_pour_tenir", None)
            self._current_item.options.pop("taille_min", None)

    def _apply_cases_from_edit(self):
        if self._updating or not self._current_item:
            return
        texte = self.edit_cases.text().replace(";", ",")
        try:
            valeurs = [float(v) for v in texte.split(",") if v.strip()]
        except ValueError:
            self.edit_cases.setText(", ".join(str(v) for v in self._current_item.options.get("cases_x_mm", [])))
            return
        if valeurs:
            self._current_item.options["cases_x_mm"] = valeurs
        else:
            self._current_item.options.pop("cases_x_mm", None)

    def _apply_largeur_from_spin(self):
        if self._updating or not self._current_item:
            return
        self._current_item.set_largeur(self.spin_largeur_champ.value())

    # -------- API publique --------
    def load_modele(self, largeur_mm, hauteur_mm, champs):
        self._updating = True
        self.spin_largeur.setValue(largeur_mm)
        self.spin_hauteur.setValue(hauteur_mm)
        self._updating = False
        self.canvas.set_document_size(largeur_mm, hauteur_mm)
        self.canvas.load_champs(champs)
        self._refresh_list()

    def get_modele_data(self):
        return {
            "largeur_mm": self.spin_largeur.value(),
            "hauteur_mm": self.spin_hauteur.value(),
            "champs": self.canvas.export_champs(),
        }
