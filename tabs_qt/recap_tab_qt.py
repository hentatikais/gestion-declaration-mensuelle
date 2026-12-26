# -*- coding: utf-8 -*-
# tabs_qt/recap_tab_qt.py
"""
Onglet Récapitulatif — Material Design avec cartes KPI cliquables ouvrant le détail complet.
"""
from __future__ import annotations
from contextlib import contextmanager
import json
import logging
from typing import Callable, Optional

from PySide6.QtWidgets import (
    QWidget, QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QScrollArea,
    QLabel, QFrame, QPushButton, QTableWidget, QTableWidgetItem,
    QAbstractItemView, QSizePolicy, QHeaderView
)
from PySide6.QtCore import Qt, Signal
from theme_qt import COLORS, MaterialCard

logger = logging.getLogger(__name__)


def _fmt_dt(v) -> str:
    """Formate une valeur numérique en DT avec séparateur de milliers et 3 décimales."""
    if v is None:
        return "0.000 D"
    return f"{float(v):,.3f} D".replace(",", "\u202f")


class KPICard(QWidget):
    """Carte KPI Material Design cliquable avec montant et pourcentage/ratio."""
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
            KPICard:hover {{
                background: {COLORS.get('surface_hover', COLORS['surface'])};
                border: 1px solid {self._color};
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


class TaxDetailDialogQt(QDialog):
    """Fenêtre de détail d'une taxe ouverte au clic sur sa carte KPI dans le Récapitulatif."""

    def __init__(
        self,
        parent: Optional[QWidget],
        title: str,
        icon: str,
        color: str,
        montant: float,
        periode_lbl: str,
        detail: dict,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"{icon}  Détail — {title}")
        self.setModal(True)
        self.resize(780, 520)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # ── En-tête ──────────────────────────────────────────────────────────
        header = QFrame()
        header.setStyleSheet(
            f"background:{COLORS['surface']}; border:1px solid {COLORS['border']}; "
            f"border-left:5px solid {color}; border-radius:8px; padding:8px 14px;"
        )
        hl = QHBoxLayout(header)
        hl.setContentsMargins(6, 4, 6, 4)

        lbl_title = QLabel(f"{icon}  {title}")
        lbl_title.setStyleSheet(
            f"font-size:13.5pt; font-weight:700; color:{COLORS['text_primary']}; background:transparent;")
        hl.addWidget(lbl_title)

        hl.addStretch()

        if periode_lbl:
            lbl_per = QLabel(periode_lbl)
            lbl_per.setStyleSheet(
                f"font-size:9.5pt; color:{COLORS['text_secondary']}; background:transparent; margin-right:12px;")
            hl.addWidget(lbl_per)

        lbl_tot = QLabel(_fmt_dt(montant))
        lbl_tot.setStyleSheet(
            f"font-size:13.5pt; font-weight:700; color:{color}; background:transparent;")
        hl.addWidget(lbl_tot)
        root.addWidget(header)

        # ── Corps (scrollable) ───────────────────────────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(2, 2, 2, 2)
        bl.setSpacing(10)
        scroll.setWidget(body)
        root.addWidget(scroll, stretch=1)

        # 1. Lignes de résumé clé/valeur éventuelles
        kv_items = detail.get("kv") or []
        if kv_items:
            kv_frame = QFrame()
            kv_frame.setStyleSheet(
                f"background:{COLORS['surface']}; border:1px solid {COLORS['border']}; border-radius:8px;"
            )
            gl = QGridLayout(kv_frame)
            gl.setContentsMargins(14, 10, 14, 10)
            gl.setHorizontalSpacing(16)
            gl.setVerticalSpacing(6)
            for idx, (k_txt, v_txt, highlight) in enumerate(kv_items):
                lk = QLabel(k_txt)
                lk.setStyleSheet(
                    f"color:{COLORS['text_secondary']}; font-size:9.5pt; "
                    f"font-weight:{'700' if highlight else '500'}; background:transparent;"
                )
                lv = QLabel(v_txt)
                lv.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                lv.setStyleSheet(
                    f"color:{color if highlight else COLORS['text_primary']}; "
                    f"font-size:{'10.5pt' if highlight else '9.5pt'}; "
                    f"font-weight:{'700' if highlight else '600'}; background:transparent;"
                )
                gl.addWidget(lk, idx, 0)
                gl.addWidget(lv, idx, 1)
            bl.addWidget(kv_frame)

        # 2. Tableaux de détail éventuels
        tables = detail.get("tables") or []
        for tbl_def in tables:
            sec_lbl = tbl_def.get("title")
            if sec_lbl:
                lbl = QLabel(sec_lbl)
                lbl.setStyleSheet(
                    f"color:{COLORS['text_primary']}; font-size:10pt; font-weight:700; margin-top:4px;")
                bl.addWidget(lbl)
            cols = tbl_def.get("columns") or []
            rows = tbl_def.get("rows") or []
            aligns = tbl_def.get("aligns")
            if rows:
                t = self._build_table(cols, rows, aligns)
                bl.addWidget(t)
            else:
                empty_lbl = QLabel(tbl_def.get("empty_text", "Aucune ligne enregistrée."))
                empty_lbl.setStyleSheet(
                    f"color:{COLORS['text_secondary']}; font-style:italic; padding:6px 4px;")
                bl.addWidget(empty_lbl)

        # 3. Note / formule récapitulative éventuelle
        note = detail.get("note")
        if note:
            note_lbl = QLabel(note)
            note_lbl.setWordWrap(True)
            note_lbl.setStyleSheet(
                f"background:{COLORS['surface']}; border:1px solid {COLORS['border']}; "
                f"border-radius:6px; padding:8px 12px; color:{COLORS['text_secondary']}; font-size:9.5pt;"
            )
            bl.addWidget(note_lbl)

        bl.addStretch()

        # ── Pied de fenêtre ──────────────────────────────────────────────────
        footer = QHBoxLayout()
        footer.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(
            f"background:{COLORS['primary']}; color:white; border:none; "
            "border-radius:6px; padding:7px 22px; font-weight:600;"
        )
        btn_close.clicked.connect(self.accept)
        footer.addWidget(btn_close)
        root.addLayout(footer)

    @staticmethod
    def _build_table(columns: list[str], rows: list[list], aligns=None) -> QTableWidget:
        t = QTableWidget(len(rows), len(columns))
        t.setHorizontalHeaderLabels(columns)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setAlternatingRowColors(True)
        t.verticalHeader().setVisible(False)
        t.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        L = Qt.AlignmentFlag.AlignLeft
        R = Qt.AlignmentFlag.AlignRight
        C = Qt.AlignmentFlag.AlignCenter
        if aligns is None:
            aligns = [L] * len(columns)

        for r_idx, rd in enumerate(rows):
            for c_idx, val in enumerate(rd):
                it = QTableWidgetItem(str(val))
                al = aligns[c_idx] if c_idx < len(aligns) else L
                it.setTextAlignment(al | Qt.AlignmentFlag.AlignVCenter)
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                t.setItem(r_idx, c_idx, it)

        hdr = t.horizontalHeader()
        if len(columns) == 2:
            hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        elif len(columns) == 3:
            hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        elif len(columns) == 4:
            hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            for i in range(1, 4):
                hdr.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        elif len(columns) == 5:
            hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            for i in range(2, 5):
                hdr.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        elif len(columns) == 6:
            hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            for i in range(2, 6):
                hdr.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        else:
            hdr.setStretchLastSection(True)

        t.resizeRowsToContents()
        row_h = sum(t.rowHeight(i) for i in range(len(rows)))
        hdr_h = t.horizontalHeader().height() or 28
        t.setMinimumHeight(min(max(row_h + hdr_h + 10, 90), 280))
        return t


class RecapTabQt(QWidget):
    """Récapitulatif avec cartes KPI cliquables ouvrant le détail complet."""

    def __init__(self, db_manager, current_declaration_callback: Callable,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.get_current_declaration = current_declaration_callback
        self._detail_data: dict[str, dict] = {}
        self._periode_lbl: str = ""
        self._build_ui()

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
        title_bar = QHBoxLayout()
        self._title = QLabel("Récapitulatif de la déclaration")
        self._hint_lbl = QLabel("💡 Cliquez sur une carte pour afficher le détail")
        self._scroll = scroll
        self._inner = inner
        self._apply_theme_styles()

        title_bar.addWidget(self._title)
        title_bar.addStretch()
        title_bar.addWidget(self._hint_lbl)
        vl.addLayout(title_bar)

        # ── Grille KPI (12 cartes cliquables : 8 taxes + 4 marges) ────────
        kpi_grid = QGridLayout()
        kpi_grid.setSpacing(12)

        self._kpis: dict[str, KPICard] = {}
        self._tax_meta: dict[str, tuple[str, str, str]] = {
            "ret":    ("Retenues à la source",  "👤", COLORS['kpi_ret']),
            "tfp":    ("TFP",                   "📊", COLORS['kpi_tfp']),
            "fopro":  ("FOPROLOS",              "🏠", COLORS['primary']),
            "dc":     ("Droit de consommation", "🏭", COLORS['kpi_dc']),
            "tva":    ("TVA",                   "💰", COLORS['kpi_tva']),
            "autres": ("Autres taxes sur CA",   "📋", COLORS['info']),
            "timbre": ("Timbre fiscal",         "🔖", COLORS['kpi_timbre']),
            "mun":    ("Taxes municipales",     "🏛️", COLORS['kpi_mun']),
        }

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
            card.setToolTip("Cliquer pour afficher le détail complet")
            self._kpis[key] = card
            if key in ("marge_mois", "marge_annee", "marge_nette_mois", "marge_nette_annee"):
                card.clicked.connect(lambda k=key: self._open_detail_marge(k))
            else:
                card.clicked.connect(lambda k=key: self._open_detail_tax(k))
            kpi_grid.addWidget(card, i // 4, i % 4)
        vl.addLayout(kpi_grid)

        # ── Séparateur ────────────────────────────────────────────────────
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{COLORS['divider']};")
        vl.addWidget(sep)

        # ── Total général ─────────────────────────────────────────────────
        total_card = MaterialCard(elevation=3)
        vl.addWidget(total_card)
        tl = QHBoxLayout()
        total_card.layout().addLayout(tl)
        tl.setContentsMargins(16, 10, 16, 10)
        self._lbl_tot_title = QLabel("Total général à payer :")
        self._lbl_tot_title.setStyleSheet(
            f"color:{COLORS['text_primary']}; font-size:12pt; font-weight:700; background:transparent;")
        self._total_lbl = QLabel("0.000 D")
        self._total_lbl.setStyleSheet(
            f"color:{COLORS['primary']}; font-size:16pt; font-weight:700; background:transparent;")
        tl.addWidget(self._lbl_tot_title, stretch=0)
        tl.addStretch()
        tl.addWidget(self._total_lbl, stretch=0)

        vl.addStretch()
        logger.info("RecapTabQt: UI construite avec succès")

    def refresh_theme(self):
        self._apply_theme_styles()

    def _apply_theme_styles(self):
        from theme_qt import COLORS
        self._title.setStyleSheet(
            f"color:{COLORS['text_primary']}; font-size:18pt; "
            "font-weight:700; background:transparent;")
        if hasattr(self, "_hint_lbl"):
            self._hint_lbl.setStyleSheet(
                f"color:{COLORS['text_secondary']}; font-size:9pt; "
                "font-style:italic; background:transparent;")
        if hasattr(self, "_lbl_tot_title"):
            self._lbl_tot_title.setStyleSheet(
                f"color:{COLORS['text_primary']}; font-size:12pt; font-weight:700; background:transparent;")
        if hasattr(self, "_total_lbl"):
            self._total_lbl.setStyleSheet(
                f"color:{COLORS['primary']}; font-size:16pt; font-weight:700; background:transparent;")

    # ── Ouverture des fenêtres de détail ──────────────────────────────────────
    def _open_detail_marge(self, mode: str = "mois"):
        """Ouvre la fenêtre de décomposition complète de la marge."""
        decl = self.get_current_declaration()
        if not decl:
            return
        try:
            from marge_detail_dialog_qt import DetailMargeDialogQt
            dlg = DetailMargeDialogQt(self, self.db_manager, decl.id, initial_mode=mode)
            dlg.exec()
        except Exception as e:
            logger.error(f"Erreur ouverture DetailMargeDialogQt: {e}", exc_info=True)

    def _open_detail_tax(self, key: str):
        """Ouvre la fenêtre de détail complet pour la taxe cliquée."""
        if key not in self._tax_meta:
            return
        title, icon, color = self._tax_meta[key]
        detail = self._detail_data.get(key) or {"kv": [], "tables": [], "note": "Aucune donnée enregistrée."}
        montant = float(detail.get("montant", 0.0) or 0.0)
        dlg = TaxDetailDialogQt(
            self,
            title=title,
            icon=icon,
            color=color,
            montant=montant,
            periode_lbl=self._periode_lbl,
            detail=detail,
        )
        dlg.exec()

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
            from models import DeclarationMensuelle, FactureVente, FactureAchat, PaieMensuelle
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
                        selectinload(DeclarationMensuelle.timbre_fiscal),
                        selectinload(DeclarationMensuelle.factures_vente),
                        selectinload(DeclarationMensuelle.factures_achat),
                    )
                    .filter_by(id=declaration.id)
                    .first()
                )
                if not decl:
                    logger.warning(f"Déclaration {declaration.id} introuvable en base")
                    return

                # ── Calculs Marge Brute et Nette (1 seule déclaration active par mois : évite doublons rectificatives) ──
                from sqlalchemy import case
                from models import ContratLocation, RetenueSource
                from utils_fiscal import active_declarations_for_year

                decl_id_to_mois = active_declarations_for_year(
                    session, int(decl.societe_id), int(decl.annee), max_mois=int(decl.mois)
                )
                decl_ids_ytd = list(decl_id_to_mois.keys()) or [int(decl.id)]

                ventes_annee = (session.query(
                    func.coalesce(func.sum(
                        case(
                            (FactureVente.type_facture == 'Avoir', -func.abs(FactureVente.total_ht)),
                            else_=func.abs(FactureVente.total_ht)
                        )
                    ), 0.0)
                )
                    .filter(FactureVente.declaration_id.in_(decl_ids_ytd))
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
                    .filter(FactureAchat.declaration_id.in_(decl_ids_ytd),
                            ~_ta_lower.like('%immob%'),
                            ~_ta_lower.like('%equip%'),
                            ~_ta_lower.like('%équip%'),
                            ~_ta_lower.like('%frais%'))
                    .scalar() or 0.0)
                frais_generaux_annee = (session.query(
                    func.coalesce(func.sum(
                        case(
                            (FactureAchat.type_facture == 'Avoir', -func.abs(FactureAchat.total_ht)),
                            else_=func.abs(FactureAchat.total_ht)
                        )
                    ), 0.0)
                )
                    .filter(FactureAchat.declaration_id.in_(decl_ids_ytd),
                            _ta_lower.like('%frais%'))
                    .scalar() or 0.0)
                marge_annee = float(ventes_annee) - float(achats_annee)

                # ── Loyers contractuels CHARGE (613) pour la Marge Nette (inclut résiliés avec date_fin) ──
                contrats = [
                    c for c in session.query(ContratLocation).filter(
                        ContratLocation.societe_id == decl.societe_id,
                    ).all()
                    if not getattr(c, "is_produit", False)
                ]

                loyer_mois = float(sum(c.get_loyer_mois(decl.annee, decl.mois) for c in contrats)) if contrats else 0.0

                if loyer_mois == 0.0 and decl.retenue_source:
                    for r in decl.retenue_source:
                        intitule = (r.intitule or "").lower()
                        if str(r.code) in ("4", "5") or "loyer" in intitule or "location" in intitule:
                            loyer_mois += float(r.assiette or 0.0)

                mois_decls = sorted(set(decl_id_to_mois.values())) or [decl.mois]

                if contrats:
                    loyers_annee = float(sum(c.get_loyer_mois(decl.annee, m) for c in contrats for m in mois_decls))
                else:
                    rs_loyers = (session.query(func.coalesce(func.sum(RetenueSource.assiette), 0.0))
                        .filter(
                            RetenueSource.declaration_id.in_(decl_ids_ytd),
                            (RetenueSource.code.in_(["4", "5"]) | RetenueSource.intitule.ilike("%loyer%"))
                        )
                        .scalar() or 0.0)
                    loyers_annee = float(rs_loyers)

                # ── Charges de personnel (Paie : Salaires bruts + CNSS patronale) pour la Marge Nette ──
                q_paies_ytd = session.query(PaieMensuelle).filter(
                    PaieMensuelle.societe_id == decl.societe_id,
                    PaieMensuelle.annee == decl.annee,
                    PaieMensuelle.mois <= decl.mois,
                )
                if decl_ids_ytd:
                    q_paies_ytd = q_paies_ytd.filter(
                        (PaieMensuelle.declaration_id.is_(None))
                        | (PaieMensuelle.declaration_id.in_(decl_ids_ytd))
                    )
                paies_ytd = q_paies_ytd.all()
                paie_mois = 0.0
                paie_annee = 0.0
                for p in paies_ytd:
                    b = float(p.salaire_brut or 0.0)
                    pat = getattr(p, "cnss_patronale", None)
                    if pat is None:
                        t_pat = float(getattr(p, "taux_cnss_patronale", 17.07) or 17.07)
                        pat = round(b * (t_pat / 100.0), 3)
                    cout_p = b + float(pat or 0.0)
                    paie_annee += cout_p
                    if p.mois == decl.mois:
                        paie_mois += cout_p
                paie_mois = round(paie_mois, 3)
                paie_annee = round(paie_annee, 3)

                # ── Impôts & Taxes d'exploitation (Classe 66 : TFP due + FOPROLOS + TCL + Autres taxes CA + Timbres achats) ──
                from models import TFP, FOPROLOS, TaxesMunicipales, AutresTaxesCA
                impots_taxes_mois = 0.0
                impots_taxes_annee = 0.0
                if decl_ids_ytd:
                    for t_row in session.query(TFP).filter(TFP.declaration_id.in_(decl_ids_ytd)).all():
                        val_t = float(t_row.taxe_due or 0.0)
                        if val_t <= 0.0 and t_row.reste_a_payer is not None:
                            val_t = float(t_row.reste_a_payer or 0.0)
                        impots_taxes_annee += val_t
                        if decl_id_to_mois.get(int(t_row.declaration_id)) == decl.mois:
                            impots_taxes_mois += val_t
                    for f_row in session.query(FOPROLOS).filter(FOPROLOS.declaration_id.in_(decl_ids_ytd)).all():
                        val_f = float(f_row.contribution_due or 0.0)
                        impots_taxes_annee += val_f
                        if decl_id_to_mois.get(int(f_row.declaration_id)) == decl.mois:
                            impots_taxes_mois += val_f
                    for tm_row in session.query(TaxesMunicipales).filter(TaxesMunicipales.declaration_id.in_(decl_ids_ytd)).all():
                        val_tm = float(getattr(tm_row, "total_municipal", 0.0) or 0.0)
                        if val_tm <= 0.0:
                            val_tm = float(getattr(tm_row, "tcl_restant_du", 0.0) or getattr(tm_row, "tcl_taxe_due", 0.0) or 0.0) + float(getattr(tm_row, "hotel_montant", 0.0) or 0.0) + float(getattr(tm_row, "licence_montant", 0.0) or 0.0)
                        impots_taxes_annee += val_tm
                        if decl_id_to_mois.get(int(tm_row.declaration_id)) == decl.mois:
                            impots_taxes_mois += val_tm
                    for ax_row in session.query(AutresTaxesCA).filter(AutresTaxesCA.declaration_id.in_(decl_ids_ytd)).all():
                        if bool(getattr(ax_row, "charge_entreprise", False)):
                            val_ax = float(ax_row.montant or 0.0)
                            impots_taxes_annee += val_ax
                            if decl_id_to_mois.get(int(ax_row.declaration_id)) == decl.mois:
                                impots_taxes_mois += val_ax
                    for fa_tb in session.query(FactureAchat).filter(FactureAchat.declaration_id.in_(decl_ids_ytd)).all():
                        sign_tb = -1.0 if (getattr(fa_tb, "type_facture", "Normal") or "").lower().startswith("avoir") else 1.0
                        val_tb = round(sign_tb * float(getattr(fa_tb, "timbre", 0.0) or 0.0), 3)
                        impots_taxes_annee += val_tb
                        if decl_id_to_mois.get(int(fa_tb.declaration_id)) == decl.mois:
                            impots_taxes_mois += val_tb
                impots_taxes_mois = round(impots_taxes_mois, 3)
                impots_taxes_annee = round(impots_taxes_annee, 3)

                # ── Dotations aux amortissements (681) proratisées par mois ──
                from immobilisations_dialog_qt import calculer_amortissements_mensuels
                amort_by_m = calculer_amortissements_mensuels(
                    session, int(decl.societe_id), int(decl.annee), max_mois=int(decl.mois)
                )
                amort_mois = round(amort_by_m.get(int(decl.mois), 0.0), 3)
                amort_annee = round(sum(amort_by_m.values()), 3)

                logger.info(f"RecapTabQt: déclaration {decl.id} chargée avec succès")
                self._populate(
                    decl,
                    marge_annee=marge_annee,
                    loyer_mois=loyer_mois,
                    loyers_annee=loyers_annee,
                    ventes_annee=float(ventes_annee),
                    frais_generaux_annee=float(frais_generaux_annee),
                    paie_mois=paie_mois,
                    paie_annee=paie_annee,
                    impots_taxes_mois=impots_taxes_mois,
                    impots_taxes_annee=impots_taxes_annee,
                    amort_mois=amort_mois,
                    amort_annee=amort_annee,
                )
        except Exception as e:
            logger.error(f"RecapTabQt.load_data: {e}", exc_info=True)

    def save_data(self) -> bool:
        """Le récapitulatif est en lecture seule — pas de sauvegarde."""
        return True

    def _populate(self, d, marge_annee: float = 0.0, loyer_mois: float = 0.0,
                  loyers_annee: float = 0.0, ventes_annee: float = 0.0,
                  frais_generaux_annee: float = 0.0,
                  paie_mois: float = 0.0, paie_annee: float = 0.0,
                  impots_taxes_mois: float = 0.0, impots_taxes_annee: float = 0.0,
                  amort_mois: float = 0.0, amort_annee: float = 0.0):
        from theme_qt import COLORS

        fmt = _fmt_dt
        L = Qt.AlignmentFlag.AlignLeft
        R = Qt.AlignmentFlag.AlignRight
        C = Qt.AlignmentFlag.AlignCenter

        self._periode_lbl = f"Période : {d.mois:02d}/{d.annee}"
        self._detail_data = {}

        def kpi(key, val, subtext="", sub_color=None):
            if key in self._kpis:
                self._kpis[key].set_value(fmt(val), subtext, sub_color)

        # ── 1. Retenues à la source ──────────────────────────────────────────
        rb = sum(r.assiette or 0 for r in (d.retenue_source or []))
        rm = sum(r.montant  or 0 for r in (d.retenue_source or []))
        ret_rows = [
            [r.code, r.intitule or "", f"{r.assiette or 0:.3f}",
             f"{(r.taux or 0)*100:.1f}%", f"{r.montant or 0:.3f}"]
            for r in (d.retenue_source or [])
        ]
        self._detail_data["ret"] = {
            "montant": rm,
            "kv": [
                ("Total assiette soumise à retenue", fmt(rb), False),
                ("Nombre de lignes de retenue", str(len(ret_rows)), False),
                ("Total retenues à la source", fmt(rm), True),
            ],
            "tables": [{
                "title": "Détail par rubrique de retenue",
                "columns": ["Code", "Intitulé", "Assiette (D)", "Taux", "Montant (D)"],
                "rows": ret_rows,
                "aligns": [C, L, R, C, R],
                "empty_text": "Aucune retenue à la source saisie pour cette période.",
            }],
        }

        # ── 2. TFP ───────────────────────────────────────────────────────────
        tb = d.tfp.base_imposition if d.tfp else 0.0
        tm = d.tfp.taxe_due if d.tfp else 0.0
        tfp_avance = float(getattr(d.tfp, "avance_formation", 0.0) or 0.0) if d.tfp else 0.0
        _tfp_reste_raw = getattr(d.tfp, "reste_a_payer", None) if d.tfp else None
        tfp_reste = float(_tfp_reste_raw) if _tfp_reste_raw is not None else max(tm - tfp_avance, 0.0)
        tfp_taux = float(getattr(d.tfp, "taux", 0.02) or 0.02) if d.tfp else 0.02
        tfp_taux_pct = tfp_taux * 100.0 if tfp_taux <= 0.1 else tfp_taux
        self._detail_data["tfp"] = {
            "montant": tfp_reste,
            "kv": [
                ("Base d'imposition (Masse salariale)", fmt(tb), False),
                ("Taux TFP appliqué", f"{tfp_taux_pct:.2f} %", False),
                ("Taxe brute due", fmt(tm), False),
                ("Avance / Crédit formation", fmt(tfp_avance), False),
                ("Reste à payer TFP", fmt(tfp_reste), True),
            ] if d.tfp else [],
            "note": None if d.tfp else "Aucune donnée TFP enregistrée pour cette période.",
        }

        # ── 3. FOPROLOS ──────────────────────────────────────────────────────
        fb = d.foprolos.base_contribution if d.foprolos else 0.0
        fm = d.foprolos.contribution_due  if d.foprolos else 0.0
        self._detail_data["fopro"] = {
            "montant": fm,
            "kv": [
                ("Base de contribution (Masse salariale)", fmt(fb), False),
                ("Taux FOPROLOS", "1,00 %", False),
                ("Contribution due", fmt(fm), True),
            ] if d.foprolos else [],
            "note": None if d.foprolos else "Aucune donnée FOPROLOS enregistrée pour cette période.",
        }

        # ── 4. Droit de consommation ─────────────────────────────────────────
        dc_obj = d.droit_consommation
        dc = (dc_obj.dc_a_payer or 0.0) if dc_obj else 0.0
        self._detail_data["dc"] = {
            "montant": dc,
            "kv": [
                ("DC sur ventes", fmt(getattr(dc_obj, "total_ventes_dc", 0.0)), False),
                ("DC achats locaux", fmt(getattr(dc_obj, "achats_locaux_montant", None) or getattr(dc_obj, "achats_locaux_base", 0.0)), False),
                ("DC achats importés", fmt(getattr(dc_obj, "achats_importes_montant", None) or getattr(dc_obj, "achats_importes_base", 0.0)), False),
                ("DC déductible (achats)", fmt(getattr(dc_obj, "total_achats_dc", 0.0)), False),
                ("Report mois précédent", fmt(getattr(dc_obj, "report_mois_precedent", 0.0)), False),
                ("DC à payer", fmt(dc), True),
            ] if dc_obj else [],
            "note": None if dc_obj else "Aucune donnée de Droit de consommation pour cette période.",
        }

        # ── 5. TVA ───────────────────────────────────────────────────────────
        tva_b = tva_m = 0.0
        crows, drows = [], []
        tva_note = "Aucune donnée TVA enregistrée pour cette période."
        tva_kv = []
        if d.tva:
            tva = d.tva
            tva_b = ((tva.ca_taux_7_base or 0) + (tva.ca_taux_13_base or 0) +
                     (tva.ca_taux_19_base or 0) + (tva.ca_taux_autre_base or 0))
            tva_m = tva.tva_a_payer or 0.0
            for pct, ba, ta in [("7%", "ca_taux_7_base", "ca_taux_7_tva"),
                                ("13%", "ca_taux_13_base", "ca_taux_13_tva"),
                                ("19%", "ca_taux_19_base", "ca_taux_19_tva"),
                                ("Autres", "ca_taux_autre_base", "ca_taux_autre_tva")]:
                b = getattr(tva, ba, 0) or 0
                if b > 0:
                    crows.append([pct, f"{b:.3f}", f"{getattr(tva, ta, 0) or 0:.3f}"])
            for lbl, attr in [("Immobilisations", "achats_immobilisations_tva"),
                              ("Éqp. locaux", "achats_equipements_locaux_tva"),
                              ("Éqp. importés", "achats_equipements_importes_tva"),
                              ("Autres locaux", "achats_autres_locaux_tva"),
                              ("Autres importés", "achats_autres_importes_tva")]:
                v = getattr(tva, attr, 0) or 0
                if v > 0:
                    drows.append([lbl, f"{v:.3f}"])
            tva_kv = [
                ("Chiffre d'affaires soumis à TVA", fmt(tva_b), False),
                ("Total TVA collectée", fmt(tva.total_tva_collectee or 0), False),
                ("Total TVA déductible", fmt(tva.total_tva_deductible or 0), False),
                ("Report crédit mois précédent", fmt(tva.report_mois_precedent or 0), False),
                ("TVA nette à payer", fmt(tva_m), True),
                ("Nouveau crédit reportable", fmt(tva.montant_restituable or 0), False),
            ]
            tva_note = (
                f"Collectée : {tva.total_tva_collectee or 0:.3f} D  −  "
                f"(Déductible : {tva.total_tva_deductible or 0:.3f} D + "
                f"Report : {tva.report_mois_precedent or 0:.3f} D)  =  "
                f"À payer : {tva_m:.3f} D  |  Nouveau report : {tva.montant_restituable or 0:.3f} D"
            )
        self._detail_data["tva"] = {
            "montant": tva_m,
            "kv": tva_kv,
            "tables": [
                {
                    "title": "TVA Collectée",
                    "columns": ["Taux", "Base (D)", "TVA (D)"],
                    "rows": crows,
                    "aligns": [C, R, R],
                    "empty_text": "Aucune TVA collectée.",
                },
                {
                    "title": "TVA Déductible",
                    "columns": ["Catégorie", "Montant (D)"],
                    "rows": drows,
                    "aligns": [L, R],
                    "empty_text": "Aucune TVA déductible.",
                },
            ],
            "note": tva_note,
        }

        # ── 6. Autres taxes sur CA ───────────────────────────────────────────
        ab = sum(t.base or 0 for t in (d.autres_taxes_ca or []))
        am = sum(t.montant or 0 for t in (d.autres_taxes_ca or []))
        rows_ca = [
            [t.code, t.intitule, f"{t.base or 0:.3f}",
             str(t.taux or 0), t.unite or "%", f"{t.montant or 0:.3f}"]
            for t in (d.autres_taxes_ca or [])
        ]
        self._detail_data["autres"] = {
            "montant": am,
            "kv": [
                ("Total bases", fmt(ab), False),
                ("Total autres taxes sur CA", fmt(am), True),
            ],
            "tables": [{
                "title": "Détail des autres taxes sur le chiffre d'affaires",
                "columns": ["Code", "Taxe", "Base", "Taux", "Unité", "Montant (D)"],
                "rows": rows_ca,
                "aligns": [C, L, R, C, C, R],
                "empty_text": "Aucune autre taxe sur le CA saisie.",
            }],
        }

        # ── 7. Timbre fiscal (aligné sur DeclarationMensuelle.calculate_total : TimbreFiscal prioritaire) ──
        if d.timbre_fiscal:
            tm_m = round(sum(float(t.taxe_due or 0.0) for t in d.timbre_fiscal), 3)
        else:
            tm_m = round(sum(float(f.timbre or 0.0) for f in (d.factures_vente or [])), 3)
        rows_tmb = [
            [f.facture_numero or "-", f.client or "-", f"{f.timbre:.3f}"]
            for f in (d.factures_vente or []) if (f.timbre or 0) > 0
        ]
        self._detail_data["timbre"] = {
            "montant": tm_m,
            "kv": [
                ("Nombre de factures timbrées", str(len(rows_tmb)), False),
                ("Total timbre fiscal", fmt(tm_m), True),
            ],
            "tables": [{
                "title": "Factures soumises au timbre fiscal",
                "columns": ["N° Facture", "Client", "Timbre (D)"],
                "rows": rows_tmb,
                "aligns": [L, L, R],
                "empty_text": "Aucune facture timbrée pour cette période.",
            }],
        }

        # ── 8. Taxes municipales (TCL + Défalcation municipalités + Licence + Hôtel) ──
        mun_m = 0.0
        mun_rows = []
        tmun = d.taxes_municipales
        tcl_restant = (tmun.tcl_restant_du or 0) if tmun else 0
        tcl_base = (tmun.tcl_base or 0) if tmun else 0
        tcl_export = (getattr(tmun, "tcl_ca_export", 0) or 0) if tmun else 0

        if tcl_restant == 0 and tcl_base == 0 and tcl_export == 0 and d.factures_vente:
            ca_loc = 0.0
            ca_exp = 0.0
            for f in d.factures_vente:
                _s = -1.0 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1.0
                _tv = (getattr(f, 'type_vente', 'normale') or 'normale').strip().lower()
                if _tv == 'export':
                    _ve = float(getattr(f, 'ventes_export', 0.0) or 0.0) + float(getattr(f, 'base_vente_sp', 0.0) or 0.0)
                    if _ve <= 0.0:
                        _ve = float(getattr(f, 'total_ht', 0.0) or getattr(f, 'total_ttc', 0.0) or 0.0)
                    ca_exp += _s * abs(_ve)
                else:
                    ca_loc += _s * abs(float(f.total_ttc or 0.0))
            ca_loc = round(max(0.0, ca_loc), 3)
            ca_exp = round(max(0.0, ca_exp), 3)
            if ca_loc > 0.0 or ca_exp > 0.0:
                tcl_base = ca_loc
                tcl_export = ca_exp
                tcl_restant = round(ca_loc * 0.002 + ca_exp * 0.001, 3)

        if tcl_restant > 0:
            tcl_base_tot = tcl_base + tcl_export
            tcl_base_str = f"{tcl_base_tot:,.3f}".replace(",", " ")
            tcl_taux_lbl = "0.1% Exp." if (tcl_export > 0 and tcl_base == 0) else ("0.2%/0.1%" if tcl_export > 0 else "0.2%")
            mun_rows.append(["TCL", tcl_base_str, tcl_taux_lbl, f"{tcl_restant:.3f}"])
            mun_m += tcl_restant

        if tmun:
            if (tmun.licence_montant or 0) > 0:
                mun_rows.append(["Licence", "-", "Fixe", f"{tmun.licence_montant:.3f}"])
                mun_m += tmun.licence_montant
            if (tmun.hotel_montant or 0) > 0:
                mun_rows.append(["Hôtelier",
                                 str(tmun.hotel_base_nuitees or "-"),
                                 f"{tmun.hotel_taux:.3f} D/Nuit",
                                 f"{tmun.hotel_montant:.3f}"])
                mun_m += tmun.hotel_montant

        mun_tables = [{
            "title": "Détail des taxes municipales",
            "columns": ["Taxe", "Base / Qté", "Taux", "Montant (D)"],
            "rows": mun_rows,
            "aligns": [L, R, C, R],
            "empty_text": "Aucune taxe municipale due pour cette période.",
        }]

        # Ajouter la défalcation TCL par municipalité si renseignée (CA ou Superficie)
        if tmun and getattr(tmun, "tcl_repartition", None):
            try:
                from tunisia_municipalities import parse_tcl_repartition_json
                rep_meth, rep_parsed = parse_tcl_repartition_json(tmun.tcl_repartition)
                if rep_parsed:
                    if rep_meth == "superficie":
                        rep_rows = [
                            [
                                str(r.get("code_municipalite", "")),
                                str(r.get("gouvernorat", "")),
                                str(r.get("municipalite", "")),
                                f"{float(r.get('superficie', 0) or 0):.2f} m²",
                                f"{float(r.get('pourcentage', 0) or 0):.2f} %",
                                f"{float(r.get('part_tcl', 0) or 0):.3f}",
                            ]
                            for r in rep_parsed
                        ]
                        mun_tables.append({
                            "title": "🏛️  Défalcation TCL par superficie couverte (Page 11 — Section 1)",
                            "columns": ["Code", "Gouvernorat", "Municipalité", "Superficie (m²)", "Part (%)", "Quote-part TCL (D)"],
                            "rows": rep_rows,
                            "aligns": [C, L, L, R, R, R],
                        })
                    else:
                        rep_rows = [
                            [
                                str(r.get("code_municipalite", "")),
                                str(r.get("gouvernorat", "")),
                                str(r.get("municipalite", "")),
                                f"{float(r.get('ca', 0) or 0):.3f}",
                                f"{float(r.get('pourcentage', 0) or 0):.2f} %",
                                f"{float(r.get('part_tcl', 0) or 0):.3f}",
                            ]
                            for r in rep_parsed
                        ]
                        mun_tables.append({
                            "title": "🏛️  Défalcation TCL par chiffre d'affaires (Page 11 — Section 2)",
                            "columns": ["Code", "Gouvernorat", "Municipalité", "Chiffre d'affaires (D)", "Part (%)", "Quote-part TCL (D)"],
                            "rows": rep_rows,
                            "aligns": [C, L, L, R, R, R],
                        })
            except Exception as _e:
                logger.debug(f"RecapTabQt tcl_repartition parse: {_e}")

        self._detail_data["mun"] = {
            "montant": mun_m,
            "kv": [
                ("Assiette TCL (CA brut TTC)", fmt(tcl_base), False),
                ("Total taxes municipales", fmt(mun_m), True),
            ],
            "tables": mun_tables,
        }

        # ── Total Général ────────────────────────────────────────────────────
        total_gen = round(rm + tfp_reste + fm + dc + tva_m + am + tm_m + mun_m, 3)
        self._total_lbl.setText(f"{total_gen:.3f} D")
        logger.info(f"RecapTabQt: total calculé = {total_gen:.3f} D")

        # Synchroniser montant_total en mémoire, en base et dans la barre de statut (uniquement hors VALIDEE/PAYEE/ANNULEE)
        from models import StatutDeclaration
        _is_locked = getattr(d, "statut", None) in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE)
        if not _is_locked and abs((d.montant_total or 0.0) - total_gen) > 0.0001:
            d.montant_total = total_gen
            try:
                with self._db_session() as session:
                    from models import DeclarationMensuelle
                    dm = session.query(DeclarationMensuelle).filter_by(id=d.id).first()
                    if dm and dm.statut not in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
                        dm.montant_total = total_gen
            except Exception as e:
                logger.warning(f"RecapTabQt: mise à jour montant_total échouée: {e}")

            mw = self.window()
            if mw and hasattr(mw, "_update_status_bar"):
                mw._update_status_bar(d)

        # ── Pourcentages des Taxes par rapport au Total Général ──
        taxes_kpis = [
            ("ret", rm), ("tfp", tfp_reste), ("fopro", fm), ("dc", dc),
            ("tva", tva_m), ("autres", am), ("timbre", tm_m), ("mun", mun_m)
        ]
        for key, val in taxes_kpis:
            pct = (val / total_gen * 100.0) if total_gen > 0 else 0.0
            kpi(key, val, subtext=f"{pct:.1f}% du total")
            if key in self._kpis:
                t_name = self._tax_meta[key][0]
                self._kpis[key].setToolTip(
                    f"{t_name} : {fmt(val)} ({pct:.1f}% du total)\n(Cliquer pour le détail complet)"
                )

        # ── Marges Brute et Nette (Ventes HT - Achats HT hors immo/équip./frais généraux - Loyers - Frais généraux) ──
        from utils_math import is_achat_hors_marge_brute, is_achat_frais_generaux
        ventes_ht_mois = sum(
            (-1 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1) * abs(float(f.total_ht or 0))
            for f in (d.factures_vente or [])
        )
        achats_ht_mois = sum(
            (-1 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1) * abs(float(f.total_ht or 0))
            for f in (d.factures_achat or [])
            if not is_achat_hors_marge_brute(getattr(f, 'type_achat', None))
        )
        frais_generaux_mois = sum(
            (-1 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1) * abs(float(f.total_ht or 0))
            for f in (d.factures_achat or [])
            if is_achat_frais_generaux(getattr(f, 'type_achat', None))
        )
        marge_mois = ventes_ht_mois - achats_ht_mois
        marge_nette_mois = marge_mois - loyer_mois - frais_generaux_mois - paie_mois - impots_taxes_mois - amort_mois
        marge_nette_annee = marge_annee - loyers_annee - frais_generaux_annee - paie_annee - impots_taxes_annee - amort_annee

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
                f"Ventes HT : {fmt(ventes_ht_mois)}\nAchats HT (hors immo/équip./frais généraux) : {fmt(achats_ht_mois)}\nTaux marge brute : {sub_mb_mois}\n(Cliquer pour le détail complet)"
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

        # 3. Marge Nette Mois (Loyers, Frais généraux & Paie déduits)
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
                f"Marge brute mois : {fmt(marge_mois)}\n"
                f"Loyers déduits : {fmt(loyer_mois)}\n"
                f"Frais généraux déduits : {fmt(frais_generaux_mois)}\n"
                f"Paie déduite (Brut + CNSS pat.) : {fmt(paie_mois)}\n"
                f"Impôts & Taxes (TFP/FOPRO/TCL/CA/Timbres) : {fmt(impots_taxes_mois)}\n"
                f"Amortissements proratisés (681) : {fmt(amort_mois)}\n"
                f"Taux marge nette : {sub_mn_mois}\n"
                f"(Cliquer pour le détail complet)"
            )

        # 4. Marge Nette Année (Loyers, Frais généraux & Paie annuels déduits)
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
                f"Marge brute annuelle (Mois 1 à {d.mois}) : {fmt(marge_annee)}\n"
                f"Loyers annuels déduits : {fmt(loyers_annee)}\n"
                f"Frais généraux annuels déduits : {fmt(frais_generaux_annee)}\n"
                f"Paie annuelle déduite (Brut + CNSS pat.) : {fmt(paie_annee)}\n"
                f"Impôts & Taxes annuels (TFP/FOPRO/TCL/CA/Timbres) : {fmt(impots_taxes_annee)}\n"
                f"Amortissements annuels proratisés (681) : {fmt(amort_annee)}\n"
                f"Taux marge nette annuelle : {sub_mn_annee}\n"
                f"(Cliquer pour le détail complet)"
            )

        logger.info(
            f"RecapTabQt: marge brute mois = {marge_mois:.3f} D ({sub_mb_mois}) | "
            f"marge nette mois = {marge_nette_mois:.3f} D ({sub_mn_mois}) | "
            f"loyer mois = {loyer_mois:.3f} D"
        )
