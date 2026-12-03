# -*- coding: utf-8 -*-
# tabs_qt/recap_tab_qt.py
"""
Onglet Récapitulatif — Material Design avec cartes KPI + accordéon.
"""
from __future__ import annotations
from contextlib import contextmanager
import logging
from typing import Callable, Optional

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QScrollArea,
    QLabel, QFrame, QPushButton, QTableWidget, QTableWidgetItem,
    QAbstractItemView, QSizePolicy
)
from PySide6.QtCore import Qt, Signal
from theme_qt import COLORS, MaterialCard

logger = logging.getLogger(__name__)


class KPICard(QWidget):
    """Carte KPI Material Design avec montant et pourcentage/ratio."""
    clicked = Signal()
    double_clicked = Signal()

    def __init__(self, title: str, value: str = "0.000 D",
                 color: str = "#1976D2", icon: str = "💰",
                 parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(108)
        self.setMinimumWidth(160)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._color = color
        self._icon = icon
        self._title = title
        self._sub_color = None

        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 10, 14, 10)
        vl.setSpacing(2)

        # En-tête icône + titre
        hl = QHBoxLayout()
        from i18n import tr
        self._icon_lbl = QLabel(icon)
        self._title_lbl = QLabel(tr(title).upper())
        self._value_lbl = QLabel(value)
        self._sub_lbl = QLabel("")
        
        self._apply_theme_styles()
        
        hl.addWidget(self._icon_lbl)
        hl.addStretch()
        hl.addWidget(self._title_lbl)
        vl.addLayout(hl)
        vl.addWidget(self._value_lbl)
        vl.addWidget(self._sub_lbl)

    def _apply_theme_styles(self):
        from theme_qt import COLORS
        self.setStyleSheet(f"""
            KPICard {{
                background: {COLORS['surface']};
                border: 1px solid {COLORS['border']};
                border-radius: 10px;
                border-left: 5px solid {self._color};
            }}
        """)
        if hasattr(self, '_icon_lbl'):
            self._icon_lbl.setStyleSheet(
                f"color:{self._color}; font-size:16pt; background:transparent;")
        if hasattr(self, '_title_lbl'):
            self._title_lbl.setStyleSheet(
                f"color:{COLORS['text_secondary']}; font-size:8pt; "
                "font-weight:600; letter-spacing:1px; background:transparent;")
        if hasattr(self, '_value_lbl'):
            self._value_lbl.setStyleSheet(
                f"color:{self._color}; font-size:13pt; font-weight:700; "
                "background:transparent;")
        if hasattr(self, '_sub_lbl'):
            col = self._sub_color or COLORS.get('text_secondary', '#94A3B8')
            self._sub_lbl.setStyleSheet(
                f"color:{col}; font-size:8.5pt; font-weight:600; "
                "background:transparent;")

    def refresh_theme(self):
        """Rafraîchit l'affichage."""
        self._apply_theme_styles()

    def set_value(self, value: str, subtext: str = "", sub_color: Optional[str] = None):
        """Définit la valeur et le sous-texte (ex: pourcentage)."""
        from theme_qt import COLORS
        self._value_lbl.setText(value)
        self._sub_color = sub_color
        if hasattr(self, '_sub_lbl'):
            self._sub_lbl.setText(subtext)
            self._sub_lbl.setVisible(bool(subtext))
            col = sub_color or COLORS.get('text_secondary', '#94A3B8')
            self._sub_lbl.setStyleSheet(
                f"color:{col}; font-size:8.5pt; font-weight:600; "
                "background:transparent;")

    def mousePressEvent(self, event):
        """Gestionnaire de clic simple Qt."""
        self.clicked.emit()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        """Gestionnaire de double-clic Qt."""
        self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)


class AccordionRow(QWidget):
    """Ligne accordéon pour une taxe."""

    def __init__(self, title: str, icon: str, color: str, parent=None):
        super().__init__(parent)
        self._expanded = False
        self._color = color

        vl = QVBoxLayout(self)
        vl.setContentsMargins(0, 0, 0, 4)
        vl.setSpacing(0)

        # Header
        self._header = QWidget()
        self._header.setFixedHeight(48)
        self._header.setCursor(Qt.CursorShape.PointingHandCursor)
        self._header.setObjectName("AccordionHeader")
        
        # Capture de clic sur tout le bandeau
        self._header.mousePressEvent = lambda e: self._do_toggle()
        
        # ⚠️ TEMPORAIRE: Désactiver shadow pour éviter erreurs QPainter
        # add_shadow(self._header, radius=6, color="#00000010", offset_y=1)

        hl = QHBoxLayout(self._header)
        hl.setContentsMargins(12, 0, 12, 0)

        self._toggle = QPushButton("▶")
        self._toggle.setFixedSize(26, 26)
        self._toggle.clicked.connect(self._do_toggle)
        # Empêcher le bouton de voler le focus pour que le clic sur le bandeau marche bien
        self._toggle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        
        self._icon_lbl = QLabel(icon)
        self._title_lbl = QLabel(title)
        self._base_hint = QLabel("Base :")
        self.base_lbl = QLabel("—")
        self._montant_hint = QLabel("Montant :")
        self.montant_lbl = QLabel("0.000 D")
        
        hl.addWidget(self._toggle)
        hl.addWidget(self._icon_lbl)
        hl.addWidget(self._title_lbl, stretch=1)
        hl.addWidget(self._base_hint)
        hl.addWidget(self.base_lbl)
        hl.addSpacing(16)
        hl.addWidget(self._montant_hint)
        hl.addWidget(self.montant_lbl)

        vl.addWidget(self._header)

        # Détail - IMPORTANT: layout doit être créé d'abord, avant _apply_theme_styles()
        self._detail = QWidget()
        self._detail.setVisible(False)
        self._detail_layout = QVBoxLayout(self._detail)
        self._detail_layout.setContentsMargins(20, 10, 12, 10)
        self._detail_layout.setSpacing(6)
        
        # MAINTENANT appliquer les styles (après creation de tous les composants)
        self._apply_theme_styles()
        
        vl.addWidget(self._detail)

    def _do_toggle(self):
        self._expanded = not self._expanded
        self._toggle_expanded(self._expanded)

    def set_expanded(self, expanded: bool):
        """Définit expanded."""
        if self._expanded != expanded:
            self._expanded = expanded
            self._toggle_expanded(expanded)

    def _toggle_expanded(self, expanded: bool):
        self._detail.setVisible(expanded)
        self._toggle.setText("▼" if expanded else "▶")
        if expanded:
            # ✅ FIX: Créer une animation opacity sans toucher au shadow
            # Ne pas utiliser fade_in() qui écrase tous les effets !
            self._animate_detail_opacity(expanded)
        self.refresh_theme()
    
    def _animate_detail_opacity(self, show: bool):
        """Animation désactivée — incompatible avec Fusion style sous Windows."""
        pass

    def detail_layout(self):
        """Retourne le layout de détail de la carte KPI."""
        return self._detail_layout

    def _apply_theme_styles(self):
        from theme_qt import COLORS
        self._header.setStyleSheet(f"""
            QWidget#AccordionHeader {{
                background: {COLORS['surface']};
                border: 1px solid {COLORS['border']};
                border-radius: 8px;
            }}
            QWidget#AccordionHeader:hover {{
                background: {COLORS['surface_hover']};
                border-color: {self._color}80;
            }}
        """)
        # Forcer un ID pour le sélecteur QSS
        self._header.setObjectName("AccordionHeader")

        self._toggle.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {self._color if self._expanded else COLORS['text_secondary']};
                border: none;
                font-size: 14pt;
                font-weight: bold;
            }}
        """)
        self._icon_lbl.setStyleSheet(f"color:{self._color}; font-size:16pt; background:transparent;")
        self._title_lbl.setStyleSheet(f"color:{COLORS['text_primary']}; font-weight:600; font-size:10pt; background:transparent;")
        
        hint_style = f"color:{COLORS['text_secondary']}; font-size:8pt; background:transparent;"
        self._base_hint.setStyleSheet(hint_style)
        self._montant_hint.setStyleSheet(hint_style)
        
        self.base_lbl.setStyleSheet(f"color:{COLORS['text_primary']}; font-weight:500; background:transparent;")
        self.montant_lbl.setStyleSheet(f"color:{self._color}; font-weight:700; background:transparent;")

        if hasattr(self, '_detail'):
            self._detail.setStyleSheet(f"""
                QWidget {{
                    background: {COLORS['bg']};
                    border: 1px solid {COLORS['border']};
                    border-top: none;
                    border-radius: 0 0 8px 8px;
                }}
            """)

    def refresh_theme(self):
        """Rafraîchit l'affichage."""
        self._apply_theme_styles()


class RecapTabQt(QWidget):
    """Récapitulatif avec cartes KPI + accordéon Material Design."""

    def __init__(self, db_manager, current_declaration_callback: Callable,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.get_current_declaration = current_declaration_callback
        self._build_ui()

    @contextmanager
    def _db_session(self):
        """Context manager DB : commit auto, rollback si exception.
        Usage: with self._db_session() as session: ...
        """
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


    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet(f"background:{COLORS['bg']}; border:none;")
        outer.addWidget(scroll)

        inner = QWidget()
        inner.setStyleSheet(f"background:{COLORS['bg']};")
        vl = QVBoxLayout(inner)
        vl.setContentsMargins(20, 16, 20, 20)
        vl.setSpacing(16)
        scroll.setWidget(inner)

        # ── Titre ─────────────────────────────────────────────────────────
        self._title = QLabel("Récapitulatif de la déclaration")
        
        # Le reste du UI sera stylisé via _apply_theme_styles()
        self._scroll = scroll
        self._inner = inner
        self._apply_theme_styles()
        
        vl.addWidget(self._title)

        # ── Grille KPI ─────────────────────────────────────────────────────
        kpi_grid = QGridLayout()
        kpi_grid.setSpacing(12)

        self._kpis: dict[str, KPICard] = {}
        kpi_defs = [
            ("ret",    "Retenues",    COLORS['kpi_ret'],   "👤"),
            ("tfp",    "TFP",         COLORS['kpi_tfp'],   "📊"),
            ("fopro",  "FOPROLOS",    COLORS['primary'],   "🏠"),
            ("dc",     "Droit Conso.",COLORS['kpi_dc'],    "🏭"),
            ("tva",    "TVA",         COLORS['kpi_tva'],   "💰"),
            ("autres", "Autres CA",   COLORS['info'],      "📋"),
            ("timbre", "Timbre",      COLORS['kpi_timbre'],"🔖"),
            ("mun",    "Municipal",   COLORS['kpi_mun'],   "🏛️"),
            ("marge_mois",        "Marge Brute (Mois)",  COLORS['success'], "📈"),
            ("marge_annee",       "Marge Brute (Année)", COLORS['success'], "📆"),
            ("marge_nette_mois",  "Marge Nette (Mois)",  COLORS.get('kpi_timbre', '#14B8A6'), "💵"),
            ("marge_nette_annee", "Marge Nette (Année)", COLORS.get('kpi_timbre', '#14B8A6'), "📊"),
        ]
        for i, (key, lbl, color, icon) in enumerate(kpi_defs):
            card = KPICard(lbl, "0.000 D", color, icon)
            self._kpis[key] = card
            # Connect double click to section jump
            card.double_clicked.connect(
                lambda k=key: self._jump_to_section(k)
            )
            # Pour les cartes marges, un simple clic ouvre la fenêtre de détail (Remarque 8)
            if key in ("marge_mois", "marge_annee", "marge_nette_mois", "marge_nette_annee"):
                card.clicked.connect(lambda k=key: self._open_detail_marge(k))
            kpi_grid.addWidget(card, i // 4, i % 4)
        vl.addLayout(kpi_grid)

        # ── Séparateur ────────────────────────────────────────────────────
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{COLORS['divider']};")
        vl.addWidget(sep)

        # ── Accordéon par taxe ────────────────────────────────────────────
        sections_def = [
            ("ret",    "Retenues à la source",      "👤", COLORS['kpi_ret']),
            ("tfp",    "TFP",                        "📊", COLORS['kpi_tfp']),
            ("fopro",  "FOPROLOS",                   "🏠", COLORS['primary']),
            ("dc",     "Droit de consommation",      "🏭", COLORS['kpi_dc']),
            ("tva",    "TVA",                         "💰", COLORS['kpi_tva']),
            ("autres", "Autres taxes sur CA",         "📋", COLORS['info']),
            ("timbre", "Timbre fiscal",               "🔖", COLORS['kpi_timbre']),
            ("mun",    "Taxes municipales",           "🏛️", COLORS['kpi_mun']),
        ]
        self._secs: dict[str, AccordionRow] = {}
        for key, title_s, icon, color in sections_def:
            row = AccordionRow(title_s, icon, color)
            self._secs[key] = row
            vl.addWidget(row)

        # Détail TVA
        self._tva_coll  = self._mini_table(["Taux","Base (D)","TVA (D)"])
        self._tva_ded   = self._mini_table(["Catégorie","Montant (D)"])
        self._tva_calc  = QLabel()
        self._tva_calc.setWordWrap(True)
        self._tva_calc.setStyleSheet(
            f"color:{COLORS['text_secondary']}; font-size:9pt; "
            "background:transparent;")
        for w in [QLabel("TVA Collectée :"), self._tva_coll,
                  QLabel("TVA Déductible :"), self._tva_ded,
                  self._tva_calc]:
            self._secs["tva"].detail_layout().addWidget(w)

        # Détail Retenues
        self._ret_table = self._mini_table(
            ["Code","Intitulé","Assiette (D)","Taux","Montant (D)"])
        self._secs["ret"].detail_layout().addWidget(self._ret_table)

        # Détail Autres CA
        self._ca_table = self._mini_table(
            ["Code","Taxe","Base","Taux","Unité","Montant (D)"])
        self._secs["autres"].detail_layout().addWidget(self._ca_table)

        # Détail Timbre
        self._tmb_table = self._mini_table(["N° Facture","Client","Timbre (D)"])
        self._secs["timbre"].detail_layout().addWidget(self._tmb_table)

        # Détail Mun
        self._mun_table = self._mini_table(
            ["Taxe","Base/Qté","Taux","Montant (D)"])
        self._secs["mun"].detail_layout().addWidget(self._mun_table)

        # Détail TFP (facultatif - ajout d'un label simple)
        self._tfp_label = QLabel("Aucun détail disponible pour le TFP.")
        self._tfp_label.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:9pt;")
        self._secs["tfp"].detail_layout().addWidget(self._tfp_label)

        # Détail FOPROLOS
        self._fopro_label = QLabel("Aucun détail disponible pour le FOPROLOS.")
        self._fopro_label.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:9pt;")
        self._secs["fopro"].detail_layout().addWidget(self._fopro_label)

        # Détail Droit de consommation
        self._dc_label = QLabel("Aucun détail disponible pour le droit de consommation.")
        self._dc_label.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:9pt;")
        self._secs["dc"].detail_layout().addWidget(self._dc_label)

        # ── Total général ─────────────────────────────────────────────────
        total_card = MaterialCard(elevation=3)
        vl.addWidget(total_card)
        tl = QHBoxLayout()
        total_card.layout().addLayout(tl)
        tl.setContentsMargins(16, 8, 16, 8)
        self._total_lbl = QLabel("0.000 D")
        self._total_lbl.setStyleSheet(
            f"color:{COLORS['primary']}; font-size:16pt; font-weight:700;")
        tl.addWidget(QLabel("Total général :"), stretch=0)
        tl.addStretch()
        tl.addWidget(self._total_lbl, stretch=0)

        vl.addStretch()

        logger.info("RecapTabQt: UI construite avec succès")

    def _apply_theme_styles(self):
        from theme_qt import COLORS
        self._title.setStyleSheet(
            f"color:{COLORS['text_primary']}; font-size:18pt; "
            "font-weight:700; background:transparent;")

    # ── Utils ────────────────────────────────────────────────────────────────
    def _open_detail_marge(self, mode: str = "mois"):
        """Ouvre la fenêtre de décomposition complète de la marge (Remarque 8)."""
        decl = self.get_current_declaration()
        if not decl:
            return
        try:
            from marge_detail_dialog_qt import DetailMargeDialogQt
            dlg = DetailMargeDialogQt(self, self.db_manager, decl.id, initial_mode=mode)
            dlg.exec()
        except Exception as e:
            logger.error(f"Erreur ouverture DetailMargeDialogQt: {e}", exc_info=True)

    def _jump_to_section(self, key: str):
        """Scroll vers la section et l'ouvre, ou bascule vers l'onglet associé."""
        if key in self._secs:
            sec = self._secs[key]
            sec.set_expanded(True)
            self._scroll.ensureWidgetVisible(sec)
        elif key in ("marge_mois", "marge_annee", "marge_nette_mois", "marge_nette_annee"):
            self._open_detail_marge(key)

    @staticmethod
    def _mini_table(columns: list[str]) -> QTableWidget:
        """Crée une mini-table pour détail de taxe."""
        t = QTableWidget()
        t.setColumnCount(len(columns))
        t.setHorizontalHeaderLabels(columns)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setAlternatingRowColors(True)
        t.verticalHeader().setVisible(False)
        t.horizontalHeader().setStretchLastSection(True)
        t.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        
        # ✅ Configurer les largeurs de colonnes selon le nombre de colonnes
        header = t.horizontalHeader()
        if len(columns) == 5:
            # Table Retenues: Code, Intitulé, Assiette, Taux, Montant
            header.setSectionResizeMode(0, header.ResizeMode.ResizeToContents)  # Code (narrow)
            header.setSectionResizeMode(1, header.ResizeMode.Stretch)            # Intitulé (stretch!)
            header.setSectionResizeMode(2, header.ResizeMode.ResizeToContents)  # Assiette
            header.setSectionResizeMode(3, header.ResizeMode.ResizeToContents)  # Taux
            header.setSectionResizeMode(4, header.ResizeMode.ResizeToContents)  # Montant
        elif len(columns) == 6:
            # Table Autres CA: Code, Taxe, Base, Taux, Unité, Montant
            header.setSectionResizeMode(0, header.ResizeMode.ResizeToContents)  # Code
            header.setSectionResizeMode(1, header.ResizeMode.Stretch)            # Taxe (stretch!)
            header.setSectionResizeMode(2, header.ResizeMode.ResizeToContents)  # Base
            header.setSectionResizeMode(3, header.ResizeMode.ResizeToContents)  # Taux
            header.setSectionResizeMode(4, header.ResizeMode.ResizeToContents)  # Unité
            header.setSectionResizeMode(5, header.ResizeMode.ResizeToContents)  # Montant
        elif len(columns) == 3:
            # Table Timbre: N° Facture, Client, Timbre
            header.setSectionResizeMode(0, header.ResizeMode.ResizeToContents)  # N° Facture
            header.setSectionResizeMode(1, header.ResizeMode.Stretch)            # Client (stretch!)
            header.setSectionResizeMode(2, header.ResizeMode.ResizeToContents)  # Timbre
        elif len(columns) == 4:
            # Table Mun: Taxe, Base/Qté, Taux, Montant
            header.setSectionResizeMode(0, header.ResizeMode.ResizeToContents)  # Taxe
            header.setSectionResizeMode(1, header.ResizeMode.Stretch)            # Base/Qté (stretch!)
            header.setSectionResizeMode(2, header.ResizeMode.ResizeToContents)  # Taux
            header.setSectionResizeMode(3, header.ResizeMode.ResizeToContents)  # Montant
        
        return t

    @staticmethod
    def _item(text, align=Qt.AlignmentFlag.AlignLeft):
        item = QTableWidgetItem(str(text))
        item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        return item

    def _fill(self, table, rows, aligns=None):
        """Remplit une table avec des lignes de données."""
        table.setRowCount(0)
        R = Qt.AlignmentFlag.AlignRight
        C = Qt.AlignmentFlag.AlignCenter
        L = Qt.AlignmentFlag.AlignLeft
        if aligns is None:
            aligns = [L, L, R, C, C, R]  # correspond aux colonnes par défaut
        for rd in rows:
            r = table.rowCount()
            table.insertRow(r)
            for c, v in enumerate(rd):
                a = aligns[c] if c < len(aligns) else L
                table.setItem(r, c, self._item(str(v), a))
        # Ajuster la hauteur après remplissage
        table.resizeRowsToContents()
        # Forcer le rafraîchissement
        table.update()

    # ── Chargement ────────────────────────────────────────────────────────────
    def load_data(self, declaration=None):
        """Charge les données dans le widget."""
        if declaration is None:
            declaration = self.get_current_declaration()
        if not declaration:
            logger.warning("RecapTabQt.load_data: aucune déclaration chargée")
            return

        logger.info(f"RecapTabQt: chargement pour déclaration {declaration.id}")
        try:
            from models import DeclarationMensuelle, FactureVente, FactureAchat
            from sqlalchemy import func
            from sqlalchemy.orm import joinedload, selectinload
            with self._db_session() as session:
                decl = (session.query(DeclarationMensuelle)
                    .options(
                        joinedload(DeclarationMensuelle.tfp),
                        joinedload(DeclarationMensuelle.foprolos),
                        joinedload(DeclarationMensuelle.tva),
                        joinedload(DeclarationMensuelle.droit_consommation),
                        joinedload(DeclarationMensuelle.taxes_municipales),
                        selectinload(DeclarationMensuelle.retenue_source),
                        selectinload(DeclarationMensuelle.autres_taxes_ca),
                        selectinload(DeclarationMensuelle.factures_vente),
                        selectinload(DeclarationMensuelle.factures_achat),
                    )
                    .filter_by(id=declaration.id)
                    .first()
                )
                if not decl:
                    logger.warning(f"Déclaration {declaration.id} introuvable en base")
                    return

                # ── Calculs Marge Brute et Nette ──
                # Remarque 7 : la marge annuelle est calculée jusqu'au mois courant (mois <= decl.mois)
                from sqlalchemy import case
                from models import ContratLocation, RetenueSource

                ventes_annee = (session.query(
                    func.coalesce(func.sum(
                        case(
                            (FactureVente.type_facture == 'Avoir', -func.abs(FactureVente.total_ht)),
                            else_=func.abs(FactureVente.total_ht)
                        )
                    ), 0.0)
                )
                    .join(DeclarationMensuelle, FactureVente.declaration_id == DeclarationMensuelle.id)
                    .filter(DeclarationMensuelle.societe_id == decl.societe_id,
                            DeclarationMensuelle.annee == decl.annee,
                            DeclarationMensuelle.mois <= decl.mois)
                    .scalar() or 0.0)
                _ta_lower = func.lower(func.coalesce(FactureAchat.type_achat, ''))
                achats_annee = (session.query(
                    func.coalesce(func.sum(
                        case(
                            (FactureAchat.type_facture == 'Avoir', -func.abs(FactureAchat.total_ht)),
                            else_=func.abs(FactureAchat.total_ht)
                        )
                    ), 0.0)
                )
                    .join(DeclarationMensuelle, FactureAchat.declaration_id == DeclarationMensuelle.id)
                    .filter(DeclarationMensuelle.societe_id == decl.societe_id,
                            DeclarationMensuelle.annee == decl.annee,
                            DeclarationMensuelle.mois <= decl.mois,
                            ~_ta_lower.like('%immob%'),
                            ~_ta_lower.like('%equip%'),
                            ~_ta_lower.like('%équip%'))
                    .scalar() or 0.0)
                marge_annee = float(ventes_annee) - float(achats_annee)

                # ── Loyers contractuels pour la Marge Nette ──
                contrats = session.query(ContratLocation).filter(
                    ContratLocation.societe_id == decl.societe_id,
                    ContratLocation.is_actif.is_(True)
                ).all()

                loyer_mois = float(sum(c.get_loyer_mois(decl.annee, decl.mois) for c in contrats)) if contrats else 0.0

                # Fallback : si aucun contrat de location actif, chercher les retenues loyer de la déclaration
                if loyer_mois == 0.0 and decl.retenue_source:
                    for r in decl.retenue_source:
                        intitule = (r.intitule or "").lower()
                        if str(r.code) in ("4", "5") or "loyer" in intitule or "location" in intitule:
                            loyer_mois += float(r.assiette or 0.0)

                # Loyers cumulés annuels jusqu'au mois courant (Remarque 7)
                mois_decls = [row[0] for row in session.query(DeclarationMensuelle.mois).filter(
                    DeclarationMensuelle.societe_id == decl.societe_id,
                    DeclarationMensuelle.annee == decl.annee,
                    DeclarationMensuelle.mois <= decl.mois
                ).all()]
                if not mois_decls:
                    mois_decls = [decl.mois]

                if contrats:
                    loyers_annee = float(sum(c.get_loyer_mois(decl.annee, m) for c in contrats for m in mois_decls))
                else:
                    rs_loyers = (session.query(func.coalesce(func.sum(RetenueSource.assiette), 0.0))
                        .join(DeclarationMensuelle, RetenueSource.declaration_id == DeclarationMensuelle.id)
                        .filter(
                            DeclarationMensuelle.societe_id == decl.societe_id,
                            DeclarationMensuelle.annee == decl.annee,
                            DeclarationMensuelle.mois <= decl.mois,
                            (RetenueSource.code.in_(["4", "5"]) | RetenueSource.intitule.ilike("%loyer%"))
                        )
                        .scalar() or 0.0)
                    loyers_annee = float(rs_loyers)

                logger.info(f"RecapTabQt: déclaration {decl.id} chargée avec succès")
                self._populate(
                    decl,
                    marge_annee=marge_annee,
                    loyer_mois=loyer_mois,
                    loyers_annee=loyers_annee,
                    ventes_annee=float(ventes_annee)
                )
        except Exception as e:
            logger.error(f"RecapTabQt.load_data: {e}", exc_info=True)

    def save_data(self) -> bool:
        """Le récapitulatif est en lecture seule — pas de sauvegarde.
        Retourne True pour ne pas bloquer la sauvegarde globale."""
        return True


    def _populate(self, d, marge_annee: float = 0.0, loyer_mois: float = 0.0,
                  loyers_annee: float = 0.0, ventes_annee: float = 0.0):
        from theme_qt import COLORS

        def fmt(v):
            """Formate une valeur numérique en string avec 3 décimales et séparateurs de milliers."""
            if v is None:
                return "0.000 D"
            # Séparateur de milliers (espace), 3 décimales
            return f"{v:,.3f} D".replace(",", "\u202f")  # espace fine insécable

        def kpi(key, val, subtext="", sub_color=None):
            """Met à jour une carte KPI avec valeur et sous-texte/pourcentage."""
            if key in self._kpis:
                self._kpis[key].set_value(fmt(val), subtext, sub_color)

        def sec(key, base, mont):
            """Met à jour une section d'accordéon."""
            if key in self._secs:
                self._secs[key].base_lbl.setText(fmt(base) if base is not None else "—")
                self._secs[key].montant_lbl.setText(fmt(mont))

        # Retenues
        rb = sum(r.assiette or 0 for r in (d.retenue_source or []))
        rm = sum(r.montant  or 0 for r in (d.retenue_source or []))
        kpi("ret", rm); sec("ret", rb, rm)
        rows = [
            [r.code, r.intitule or "", f"{r.assiette or 0:.3f}",
             f"{(r.taux or 0)*100:.1f}%", f"{r.montant or 0:.3f}"]
            for r in (d.retenue_source or [])
        ]
        self._fill(self._ret_table, rows)

        # TFP
        tb = d.tfp.base_imposition if d.tfp else 0
        tm = d.tfp.taxe_due if d.tfp else 0
        kpi("tfp", tm); sec("tfp", tb, tm)
        self._tfp_label.setText(
            f"Base d'imposition : {fmt(tb)}   |   Taxe due : {fmt(tm)}"
            if d.tfp else "Aucune donnée TFP"
        )

        # FOPROLOS
        fb = d.foprolos.base_contribution if d.foprolos else 0
        fm = d.foprolos.contribution_due  if d.foprolos else 0
        kpi("fopro", fm); sec("fopro", fb, fm)
        self._fopro_label.setText(
            f"Base de contribution : {fmt(fb)}   |   Contribution due : {fmt(fm)}"
            if d.foprolos else "Aucune donnée FOPROLOS"
        )

        # DC
        dc = d.droit_consommation.dc_a_payer if d.droit_consommation else 0
        kpi("dc", dc); sec("dc", None, dc)
        self._dc_label.setText(
            f"DC à payer : {fmt(dc)}" if d.droit_consommation else "Aucune donnée Droit de consommation"
        )

        # TVA
        tva_b = tva_m = 0.0
        if d.tva:
            tva = d.tva
            tva_b = ((tva.ca_taux_7_base or 0)+(tva.ca_taux_13_base or 0)+
                     (tva.ca_taux_19_base or 0)+(tva.ca_taux_autre_base or 0))
            tva_m = tva.tva_a_payer or 0
            crows = []
            for pct, ba, ta in [("7%","ca_taux_7_base","ca_taux_7_tva"),
                                ("13%","ca_taux_13_base","ca_taux_13_tva"),
                                ("19%","ca_taux_19_base","ca_taux_19_tva"),
                                ("Autres","ca_taux_autre_base","ca_taux_autre_tva")]:
                b = getattr(tva, ba, 0) or 0
                if b > 0:
                    crows.append([pct, f"{b:.3f}", f"{getattr(tva, ta, 0) or 0:.3f}"])
            self._fill(self._tva_coll, crows)
            drows = []
            for lbl, attr in [("Immobilisations","achats_immobilisations_tva"),
                              ("Éqp. locaux","achats_equipements_locaux_tva"),
                              ("Éqp. importés","achats_equipements_importes_tva"),
                              ("Autres locaux","achats_autres_locaux_tva"),
                              ("Autres importés","achats_autres_importes_tva")]:
                v = getattr(tva, attr, 0) or 0
                if v > 0: drows.append([lbl, f"{v:.3f}"])
            self._fill(self._tva_ded, drows)
            self._tva_calc.setText(
                f"Collectée: {tva.total_tva_collectee or 0:.3f} D  —  "
                f"(Déductible: {tva.total_tva_deductible or 0:.3f} D + "
                f"Report: {tva.report_mois_precedent or 0:.3f} D)  =  "
                f"À payer: {tva_m:.3f} D  |  Report: {tva.montant_restituable or 0:.3f} D")
        kpi("tva", tva_m); sec("tva", tva_b, tva_m)

        # Autres CA
        ab = sum(t.base or 0 for t in (d.autres_taxes_ca or []))
        am = sum(t.montant or 0 for t in (d.autres_taxes_ca or []))
        kpi("autres", am); sec("autres", ab, am)
        rows_ca = [
            [t.code, t.intitule, f"{t.base or 0:.3f}",
             str(t.taux or 0), t.unite or "%", f"{t.montant or 0:.3f}"]
            for t in (d.autres_taxes_ca or [])
        ]
        self._fill(self._ca_table, rows_ca)

        # Timbre
        tm_m = sum(f.timbre or 0 for f in (d.factures_vente or []))
        kpi("timbre", tm_m); sec("timbre", tm_m, tm_m)
        rows_tmb = [
            [f.facture_numero or "-", f.client or "-", f"{f.timbre:.3f}"]
            for f in (d.factures_vente or []) if (f.timbre or 0) > 0
        ]
        self._fill(self._tmb_table, rows_tmb)

        # Mun
        mun_m = 0.0
        mun_rows = []
        tmun = d.taxes_municipales
        tcl_restant = (tmun.tcl_restant_du or 0) if tmun else 0
        tcl_base = (tmun.tcl_base or 0) if tmun else 0

        # Si pas encore enregistré ou nul en base, calculer dynamiquement depuis les factures de vente
        if (tcl_restant == 0 or tcl_base == 0) and (d.factures_vente):
            ca_ventes = sum(
                (-1 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1) * abs(float(f.total_ttc or 0))
                for f in d.factures_vente
            )
            if ca_ventes > 0:
                if tcl_base == 0:
                    tcl_base = ca_ventes
                if tcl_restant == 0:
                    tcl_restant = round(ca_ventes * 0.002, 3)

        if tcl_restant > 0:
            # Formatage base CA avec séparateur de milliers pour lisibilité
            tcl_base_str = f"{tcl_base:,.3f}".replace(",", " ")
            mun_rows.append(["TCL", tcl_base_str, "0.2%", f"{tcl_restant:.3f}"])
            mun_m += tcl_restant

        if tmun:
            if (tmun.licence_montant or 0) > 0:
                mun_rows.append(["Licence", "-", "Fixe",
                                 f"{tmun.licence_montant:.3f}"])
                mun_m += tmun.licence_montant
            if (tmun.hotel_montant or 0) > 0:
                mun_rows.append(["Hôtelier",
                                 str(tmun.hotel_base_nuitees or "-"),
                                 f"{tmun.hotel_taux:.3f} D/Nuit",
                                 f"{tmun.hotel_montant:.3f}"])
                mun_m += tmun.hotel_montant
        self._fill(self._mun_table, mun_rows, [Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignCenter, Qt.AlignmentFlag.AlignRight])
        # Passer tcl_base comme base de la section (au lieu de None)
        mun_base = tcl_base if tcl_base > 0 else None
        sec("mun", mun_base, mun_m)

        # Total Général
        total_gen = round(rm + tm + fm + dc + tva_m + am + tm_m + mun_m, 3)
        self._total_lbl.setText(f"{total_gen:.3f} D")
        logger.info(f"RecapTabQt: total calculé = {total_gen:.3f} D")

        # Synchroniser montant_total en mémoire, en base et dans la barre de statut
        if abs((d.montant_total or 0.0) - total_gen) > 0.0001:
            d.montant_total = total_gen
            try:
                with self._db_session() as session:
                    from models import DeclarationMensuelle
                    dm = session.query(DeclarationMensuelle).filter_by(id=d.id).first()
                    if dm:
                        dm.montant_total = total_gen
            except Exception as e:
                logger.warning(f"RecapTabQt: mise à jour montant_total échouée: {e}")

            mw = self.window()
            if mw and hasattr(mw, "_update_status_bar"):
                mw._update_status_bar(d)

        # ── Pourcentages des Taxes par rapport au Total Général ──
        taxes_kpis = [
            ("ret", rm), ("tfp", tm), ("fopro", fm), ("dc", dc),
            ("tva", tva_m), ("autres", am), ("timbre", tm_m), ("mun", mun_m)
        ]
        for key, val in taxes_kpis:
            pct = (val / total_gen * 100.0) if total_gen > 0 else 0.0
            kpi(key, val, subtext=f"{pct:.1f}% du total")

        # ── Marges Brute et Nette (Ventes HT - Achats HT hors immo/équip. - Loyers) ──
        from utils_math import is_achat_immobilisation
        ventes_ht_mois = sum(
            (-1 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1) * abs(float(f.total_ht or 0))
            for f in (d.factures_vente or [])
        )
        achats_ht_mois = sum(
            (-1 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1) * abs(float(f.total_ht or 0))
            for f in (d.factures_achat or [])
            if not is_achat_immobilisation(getattr(f, 'type_achat', None))
        )
        marge_mois = ventes_ht_mois - achats_ht_mois
        marge_nette_mois = marge_mois - loyer_mois
        marge_nette_annee = marge_annee - loyers_annee

        # 1. Marge Brute Mois
        if ventes_ht_mois > 0:
            taux_mb_mois = (marge_mois / ventes_ht_mois) * 100.0
            sub_mb_mois = f"{taux_mb_mois:+.1f}% du CA"
            col_mb_mois = COLORS['success'] if marge_mois >= 0 else COLORS.get('danger', '#EF4444')
        else:
            sub_mb_mois = "0.0% du CA"
            col_mb_mois = COLORS.get('text_secondary', '#94A3B8')
        kpi("marge_mois", marge_mois, sub_mb_mois, col_mb_mois)
        if "marge_mois" in self._kpis:
            self._kpis["marge_mois"].setToolTip(
                f"Ventes HT : {fmt(ventes_ht_mois)}\nAchats HT (hors immo/équip.) : {fmt(achats_ht_mois)}\nTaux marge brute : {sub_mb_mois}\n(Cliquer pour le détail complet)"
            )

        # 2. Marge Brute Année
        if ventes_annee > 0:
            taux_mb_annee = (marge_annee / ventes_annee) * 100.0
            sub_mb_annee = f"{taux_mb_annee:+.1f}% du CA"
            col_mb_annee = COLORS['success'] if marge_annee >= 0 else COLORS.get('danger', '#EF4444')
        else:
            sub_mb_annee = "0.0% du CA"
            col_mb_annee = COLORS.get('text_secondary', '#94A3B8')
        kpi("marge_annee", marge_annee, sub_mb_annee, col_mb_annee)
        if "marge_annee" in self._kpis:
            self._kpis["marge_annee"].setToolTip(
                f"Ventes HT annuelles (Mois 1 à {d.mois}) : {fmt(ventes_annee)}\nTaux marge brute annuelle : {sub_mb_annee}\n(Cliquer pour le détail complet)"
            )

        # 3. Marge Nette Mois (Loyers déduits)
        if ventes_ht_mois > 0:
            taux_mn_mois = (marge_nette_mois / ventes_ht_mois) * 100.0
            sub_mn_mois = f"{taux_mn_mois:+.1f}% du CA"
            col_mn_mois = COLORS.get('kpi_timbre', '#14B8A6') if marge_nette_mois >= 0 else COLORS.get('danger', '#EF4444')
        else:
            sub_mn_mois = "0.0% du CA"
            col_mn_mois = COLORS.get('text_secondary', '#94A3B8')
        kpi("marge_nette_mois", marge_nette_mois, sub_mn_mois, col_mn_mois)
        if "marge_nette_mois" in self._kpis:
            self._kpis["marge_nette_mois"].setToolTip(
                f"Marge brute mois : {fmt(marge_mois)}\nLoyers déduits : {fmt(loyer_mois)}\nTaux marge nette : {sub_mn_mois}\n(Cliquer pour le détail complet)"
            )

        # 4. Marge Nette Année (Loyers annuels déduits)
        if ventes_annee > 0:
            taux_mn_annee = (marge_nette_annee / ventes_annee) * 100.0
            sub_mn_annee = f"{taux_mn_annee:+.1f}% du CA"
            col_mn_annee = COLORS.get('kpi_timbre', '#14B8A6') if marge_nette_annee >= 0 else COLORS.get('danger', '#EF4444')
        else:
            sub_mn_annee = "0.0% du CA"
            col_mn_annee = COLORS.get('text_secondary', '#94A3B8')
        kpi("marge_nette_annee", marge_nette_annee, sub_mn_annee, col_mn_annee)
        if "marge_nette_annee" in self._kpis:
            self._kpis["marge_nette_annee"].setToolTip(
                f"Marge brute annuelle (Mois 1 à {d.mois}) : {fmt(marge_annee)}\nLoyers annuels déduits : {fmt(loyers_annee)}\nTaux marge nette annuelle : {sub_mn_annee}\n(Cliquer pour le détail complet)"
            )

        logger.info(
            f"RecapTabQt: marge brute mois = {marge_mois:.3f} D ({sub_mb_mois}) | "
            f"marge nette mois = {marge_nette_mois:.3f} D ({sub_mn_mois}) | "
            f"loyer mois = {loyer_mois:.3f} D"
        )
