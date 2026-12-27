# -*- coding: utf-8 -*-
# marge_detail_dialog_qt.py
"""
Fenêtre de détail des marges brute et nette (mensuelle et annuelle jusqu'au mois courant).
Intègre l'option de rattachement des factures d'exercices antérieurs (N-1).
"""

from __future__ import annotations
import logging
from typing import Optional, Any, List, Dict
from datetime import datetime

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QTabWidget,
    QComboBox, QRadioButton, QButtonGroup, QFrame, QHeaderView,
    QAbstractItemView, QSizePolicy
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QColor, QBrush

from base_dialog_qt import BaseDialogQt
from theme_qt import COLORS, apply_table_theme
from models import DeclarationMensuelle, FactureVente, FactureAchat, ContratLocation, RetenueSource, Societe, PaieMensuelle

logger = logging.getLogger(__name__)


class DetailMargeDialogQt(BaseDialogQt):
    """
    Dialogue affichant la décomposition complète de la marge brute et de la marge nette.
    Permet également de basculer la méthode de prise en compte des factures N-1.
    """

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager: Any,
        declaration_id: int,
        initial_mode: str = "mois" # "mois", "annee", "nette_mois", "nette_annee"
    ):
        super().__init__(parent, db_manager, "Détail de la Marge Brute et Nette", modal=True)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(1060, 680)
        self.declaration_id = declaration_id
        self.initial_mode = initial_mode
        self._decl_mois = 1
        self._decl_annee = datetime.now().year
        self._soc_id = 0
        self._soc_nom = ""

        # Option N-1 : "decl" (selon déclaration N) ou "date" (selon date de facture N / N-1)
        self._mode_n_minus_1 = "decl"

        self._build_ui()
        self._load_and_refresh()

    def _build_ui(self):
        root = self._root_layout
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # ── Header ────────────────────────────────────────────────────────────
        header_frame = QFrame()
        header_frame.setStyleSheet(
            f"background:{COLORS['surface']}; border:1px solid {COLORS['border']}; "
            f"border-radius:8px; padding:8px 14px;"
        )
        hl = QHBoxLayout(header_frame)
        hl.setContentsMargins(4, 4, 4, 4)

        self._lbl_title = QLabel("Détail de la Marge")
        self._lbl_title.setStyleSheet(f"font-size:14pt; font-weight:700; color:{COLORS['text_primary']};")
        hl.addWidget(self._lbl_title)

        hl.addStretch()

        self._lbl_subtitle = QLabel("Période : —")
        self._lbl_subtitle.setStyleSheet(f"font-size:10.5pt; color:{COLORS['text_secondary']};")
        hl.addWidget(self._lbl_subtitle)

        root.addWidget(header_frame)

        # ── Barre d'options (Remarque 9 : Prise en compte N-1) ───────────────
        opt_box = QFrame()
        opt_box.setStyleSheet(
            f"background:{COLORS.get('hover_bg', '#F1F5F9')}; border-radius:6px; padding:6px 12px;"
        )
        opt_lay = QHBoxLayout(opt_box)
        opt_lay.setContentsMargins(6, 2, 6, 2)
        opt_lay.setSpacing(12)

        lbl_opt = QLabel("Rattachement factures antérieures (N-1) :")
        lbl_opt.setStyleSheet(f"font-weight:600; font-size:9.5pt; color:{COLORS['text_primary']};")
        opt_lay.addWidget(lbl_opt)

        self._rb_decl = QRadioButton("Dans la déclaration de l'année N (Défaut)")
        self._rb_decl.setChecked(True)
        self._rb_date = QRadioButton("Selon l'année réelle de la facture (N-1)")

        self._bg_n1 = QButtonGroup(self)
        self._bg_n1.addButton(self._rb_decl, 0)
        self._bg_n1.addButton(self._rb_date, 1)
        self._bg_n1.idToggled.connect(self._on_n1_option_changed)

        opt_lay.addWidget(self._rb_decl)
        opt_lay.addWidget(self._rb_date)
        opt_lay.addStretch()

        root.addWidget(opt_box)

        # ── Cartes KPI Récapitulatives ───────────────────────────────────────
        cards_lay = QHBoxLayout()
        cards_lay.setSpacing(10)

        self._card_mb_m = self._create_kpi_card("Marge Brute (Mois)", COLORS['success'])
        self._card_mb_a = self._create_kpi_card("Marge Brute (Année)", COLORS['success'])
        self._card_mn_m = self._create_kpi_card("Marge Nette (Mois)", COLORS.get('kpi_timbre', '#14B8A6'))
        self._card_mn_a = self._create_kpi_card("Marge Nette (Année)", COLORS.get('kpi_timbre', '#14B8A6'))

        cards_lay.addWidget(self._card_mb_m['widget'])
        cards_lay.addWidget(self._card_mb_a['widget'])
        cards_lay.addWidget(self._card_mn_m['widget'])
        cards_lay.addWidget(self._card_mn_a['widget'])
        root.addLayout(cards_lay)

        # ── Onglets de détail ────────────────────────────────────────────────
        self._tabs = QTabWidget()
        self._tabs.setStyleSheet(f"""
            QTabWidget::pane {{
                border: 1px solid {COLORS['border']};
                background: {COLORS['surface']};
                border-radius: 6px;
            }}
            QTabBar::tab {{
                background: {COLORS['bg']};
                color: {COLORS['text_secondary']};
                padding: 7px 18px;
                font-weight: 600;
                font-size: 9.5pt;
                border: 1px solid {COLORS['border']};
                border-bottom: none;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
                margin-right: 2px;
            }}
            QTabBar::tab:selected {{
                background: {COLORS['surface']};
                color: {COLORS['primary']};
                font-weight: 700;
            }}
        """)

        # Onglet 1: Synthèse Mensuelle
        self._tab_synth = QWidget()
        self._init_synth_tab()
        self._tabs.addTab(self._tab_synth, "📅 Synthèse Mensuelle (Année en cours)")

        # Onglet 2: Détail Loyers
        self._tab_loyers = QWidget()
        self._init_loyers_tab()
        self._tabs.addTab(self._tab_loyers, "🏢 Loyers && Déductions")

        # Onglet 3: Détail Factures
        self._tab_factures = QWidget()
        self._init_factures_tab()
        self._tabs.addTab(self._tab_factures, "📋 Détail des Factures")

        # Onglet 4: Comparaison N vs N-1 (Sprint 3 — #5)
        self._tab_comp = QWidget()
        self._init_comp_tab()
        self._tabs.addTab(self._tab_comp, "📊 Comparaison N vs N-1")

        root.addWidget(self._tabs, stretch=1)

        # ── Barre de pied : Exports Excel / PDF + Fermer ──────────────────────
        btn_lay = QHBoxLayout()
        btn_lay.setSpacing(8)

        btn_excel = QPushButton("📊 Exporter Excel")
        btn_excel.setFixedHeight(34)
        btn_excel.setStyleSheet(
            "QPushButton { background-color: #059669; color: white; font-weight: 600; "
            "border-radius: 6px; padding: 6px 14px; }"
            "QPushButton:hover { background-color: #047857; }"
        )
        btn_excel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_excel.clicked.connect(self._export_excel)
        btn_lay.addWidget(btn_excel)

        btn_pdf = QPushButton("🖨️ Exporter PDF")
        btn_pdf.setFixedHeight(34)
        btn_pdf.setStyleSheet(
            "QPushButton { background-color: #0369A1; color: white; font-weight: 600; "
            "border-radius: 6px; padding: 6px 14px; }"
            "QPushButton:hover { background-color: #075985; }"
        )
        btn_pdf.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_pdf.clicked.connect(self._export_pdf)
        btn_lay.addWidget(btn_pdf)

        btn_lay.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setFixedHeight(34)
        btn_close.setFixedWidth(110)
        btn_close.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['primary']};
                color: white;
                font-weight: 600;
                border-radius: 6px;
                padding: 6px 16px;
            }}
            QPushButton:hover {{
                background-color: {COLORS.get('primary_hover', '#2563EB')};
            }}
        """)
        btn_close.clicked.connect(self.accept)
        btn_lay.addWidget(btn_close)
        root.addLayout(btn_lay)

    def _create_kpi_card(self, title: str, accent_color: str) -> dict:
        w = QFrame()
        w.setStyleSheet(f"""
            QFrame {{
                background: {COLORS['surface']};
                border: 1px solid {COLORS['border']};
                border-left: 4px solid {accent_color};
                border-radius: 6px;
                padding: 6px 10px;
            }}
        """)
        l = QVBoxLayout(w)
        l.setContentsMargins(6, 4, 6, 4)
        l.setSpacing(2)

        lbl_t = QLabel(title)
        lbl_t.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:8pt; font-weight:600;")
        lbl_v = QLabel("0.000 D")
        lbl_v.setStyleSheet(f"color:{accent_color}; font-size:12pt; font-weight:700;")
        lbl_sub = QLabel("—")
        lbl_sub.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:8pt; font-weight:500;")

        l.addWidget(lbl_t)
        l.addWidget(lbl_v)
        l.addWidget(lbl_sub)
        return {'widget': w, 'val': lbl_v, 'sub': lbl_sub}

    def _init_synth_tab(self):
        vl = QVBoxLayout(self._tab_synth)
        vl.setContentsMargins(10, 10, 10, 10)
        vl.setSpacing(8)

        cols = [
            "Mois", "Ventes HT (D)", "Achats HT (D)",
            "Marge Brute (D)", "% Marge B.", "Loyers (D)",
            "Frais Gén. (D)", "Paie (D)", "Impôts & Taxes (D)",
            "Amort. (D)", "Marge Nette (D)", "% Marge N."
        ]
        self._table_synth = QTableWidget()
        self._table_synth.setColumnCount(len(cols))
        self._table_synth.setHorizontalHeaderLabels(cols)
        self._table_synth.setAlternatingRowColors(True)
        self._table_synth.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table_synth.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table_synth.verticalHeader().setVisible(False)
        apply_table_theme(self._table_synth)

        h = self._table_synth.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for i in range(1, len(cols)):
            h.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)

        vl.addWidget(self._table_synth)

    def _init_loyers_tab(self):
        vl = QVBoxLayout(self._tab_loyers)
        vl.setContentsMargins(10, 10, 10, 10)
        vl.setSpacing(8)

        lbl_info = QLabel("Loyers contractuels et déductions applicables pour la période :")
        lbl_info.setStyleSheet(f"font-weight:600; color:{COLORS['text_primary']};")
        vl.addWidget(lbl_info)

        cols = ["Contrat / Local", "Bailleur", "Loyer Mensuel Brut", "RS Loyer", "Loyer Cumulé Annuel"]
        self._table_loyers = QTableWidget()
        self._table_loyers.setColumnCount(len(cols))
        self._table_loyers.setHorizontalHeaderLabels(cols)
        self._table_loyers.setAlternatingRowColors(True)
        self._table_loyers.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table_loyers.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table_loyers.verticalHeader().setVisible(False)
        apply_table_theme(self._table_loyers)

        h = self._table_loyers.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)

        vl.addWidget(self._table_loyers)

    def _init_factures_tab(self):
        vl = QVBoxLayout(self._tab_factures)
        vl.setContentsMargins(10, 10, 10, 10)
        vl.setSpacing(8)

        fl = QHBoxLayout()
        fl.addWidget(QLabel("Filtrer :"))
        self._cb_fact_type = QComboBox()
        self._cb_fact_type.addItems(["Toutes les factures", "Ventes uniquement", "Achats uniquement"])
        self._cb_fact_type.currentIndexChanged.connect(self._refresh_factures_table)
        fl.addWidget(self._cb_fact_type)

        self._cb_fact_period = QComboBox()
        self._cb_fact_period.addItems(["Mois courant uniquement", "Cumul Année jusqu'au mois courant"])
        self._cb_fact_period.currentIndexChanged.connect(self._refresh_factures_table)
        fl.addWidget(self._cb_fact_period)

        fl.addStretch()
        vl.addLayout(fl)

        cols = ["Mois", "Type", "Sens", "N° Facture", "Date", "Tiers", "Total HT (D)", "Total TTC (D)"]
        self._table_factures = QTableWidget()
        self._table_factures.setColumnCount(len(cols))
        self._table_factures.setHorizontalHeaderLabels(cols)
        self._table_factures.setAlternatingRowColors(True)
        self._table_factures.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table_factures.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table_factures.verticalHeader().setVisible(False)
        apply_table_theme(self._table_factures)

        h = self._table_factures.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)

        vl.addWidget(self._table_factures)

    def _on_n1_option_changed(self, button_id: int, checked: bool):
        if not checked:
            return
        self._mode_n_minus_1 = "decl" if button_id == 0 else "date"
        self._load_and_refresh()

    def _fmt(self, val: Optional[float]) -> str:
        if val is None:
            return "0.000 D"
        return f"{val:,.3f} D".replace(",", "\u202f")

    def _load_and_refresh(self):
        """Récupère les données en base et calcule la synthèse."""
        with self._get_session() as session:
            decl = session.query(DeclarationMensuelle).filter_by(id=self.declaration_id).first()
            if not decl:
                return

            self._decl_mois = decl.mois
            self._decl_annee = decl.annee
            self._soc_id = decl.societe_id

            soc = session.query(Societe).filter_by(id=decl.societe_id).first()
            self._soc_nom = soc.raison_sociale if soc else "Société inconnue"

            MOIS_NOMS = [
                "", "Janvier", "Février", "Mars", "Avril", "Mai", "Juin",
                "Juillet", "Août", "Septembre", "Octobre", "Novembre", "Décembre"
            ]
            nom_m = MOIS_NOMS[decl.mois] if 1 <= decl.mois <= 12 else str(decl.mois)
            self._lbl_title.setText(f"Détail de la Marge — {self._soc_nom}")
            self._lbl_subtitle.setText(f"Mois : {nom_m} {decl.annee}   |   Cumul : Janvier à {nom_m} {decl.annee}")

            # Récupérer les contrats de location de la société (get_loyer_mois gère is_actif et date_fin)
            contrats = session.query(ContratLocation).filter(
                ContratLocation.societe_id == decl.societe_id,
            ).all()

            # Récupérer la seule déclaration active par mois jusqu'au mois courant (évite doublons rectificatives)
            from utils_fiscal import active_declarations_for_year
            decls_dict = active_declarations_for_year(session, int(decl.societe_id), int(decl.annee), max_mois=int(decl.mois))
            decl_ids = list(decls_dict.keys())

            # Récupérer toutes les factures de ces déclarations
            v_list = session.query(FactureVente).filter(FactureVente.declaration_id.in_(decl_ids)).all() if decl_ids else []
            a_list = session.query(FactureAchat).filter(FactureAchat.declaration_id.in_(decl_ids)).all() if decl_ids else []

            # Si mode N-1 par date réelle : si facture a une date en N-1, l'exclure du calcul de l'année N
            # ou l'isoler selon la règle
            self._all_factures_cache = []

            # Organiser par mois 1..decl.mois
            monthly_data: Dict[int, Dict[str, float]] = {
                m: {"ventes": 0.0, "achats": 0.0, "loyer": 0.0, "frais_generaux": 0.0, "paie": 0.0, "impots_taxes": 0.0, "amort": 0.0}
                for m in range(1, decl.mois + 1)
            }
            from immobilisations_dialog_qt import calculer_amortissements_mensuels
            amort_by_m = calculer_amortissements_mensuels(
                session, int(decl.societe_id), int(decl.annee), max_mois=int(decl.mois)
            )
            for m_am, v_am in amort_by_m.items():
                if m_am in monthly_data:
                    monthly_data[m_am]["amort"] = v_am

            # Remplir les impôts & taxes d'exploitation (TFP + FOPROLOS + TCL + Autres taxes CA à charge) par mois
            if decl_ids:
                from models import TFP, FOPROLOS, TaxesMunicipales, AutresTaxesCA
                for t_row in session.query(TFP).filter(TFP.declaration_id.in_(decl_ids)).all():
                    m_t = decls_dict.get(t_row.declaration_id)
                    if m_t in monthly_data:
                        t_val = float(t_row.taxe_due or 0.0)
                        if t_val <= 0.0 and t_row.reste_a_payer is not None:
                            t_val = float(t_row.reste_a_payer or 0.0)
                        monthly_data[m_t]["impots_taxes"] += t_val
                for f_row in session.query(FOPROLOS).filter(FOPROLOS.declaration_id.in_(decl_ids)).all():
                    m_f = decls_dict.get(f_row.declaration_id)
                    if m_f in monthly_data:
                        monthly_data[m_f]["impots_taxes"] += float(f_row.contribution_due or 0.0)
                for tm_row in session.query(TaxesMunicipales).filter(TaxesMunicipales.declaration_id.in_(decl_ids)).all():
                    m_tm = decls_dict.get(tm_row.declaration_id)
                    if m_tm in monthly_data:
                        val_tm = float(getattr(tm_row, "total_municipal", 0.0) or 0.0)
                        if val_tm <= 0.0:
                            val_tm = float(getattr(tm_row, "tcl_restant_du", 0.0) or getattr(tm_row, "tcl_taxe_due", 0.0) or 0.0) + float(getattr(tm_row, "hotel_montant", 0.0) or 0.0) + float(getattr(tm_row, "licence_montant", 0.0) or 0.0)
                        monthly_data[m_tm]["impots_taxes"] += val_tm
                for ax_row in session.query(AutresTaxesCA).filter(AutresTaxesCA.declaration_id.in_(decl_ids)).all():
                    if bool(getattr(ax_row, "charge_entreprise", False)):
                        m_ax = decls_dict.get(ax_row.declaration_id)
                        if m_ax in monthly_data:
                            monthly_data[m_ax]["impots_taxes"] += float(ax_row.montant or 0.0)
                from utils_math import ratio_exercice_n as _ratio_n_tb
                for fa_tb in a_list:
                    m_tb = decls_dict.get(fa_tb.declaration_id)
                    if m_tb in monthly_data:
                        f_dt_tb = getattr(fa_tb, "date_facture", None)
                        date_n1_tb = bool(f_dt_tb and f_dt_tb.year < decl.annee)
                        is_n1_tb = date_n1_tb or bool(getattr(fa_tb, "is_facture_n1", False))
                        ratio_tb = _ratio_n_tb(fa_tb, force_n1=date_n1_tb) if (is_n1_tb and self._mode_n_minus_1 == "date") else 1.0
                        if ratio_tb > 0.0:
                            monthly_data[m_tb]["impots_taxes"] += round(
                                abs(float(getattr(fa_tb, "timbre", 0.0) or 0.0)) * ratio_tb, 3
                            )

            # Remplir les charges de personnel (Paie : Salaires bruts + CNSS patronale — sans double comptage rectificatives)
            q_paies_m = session.query(PaieMensuelle).filter(
                PaieMensuelle.societe_id == decl.societe_id,
                PaieMensuelle.annee == decl.annee,
                PaieMensuelle.mois <= decl.mois,
            )
            if decl_ids:
                q_paies_m = q_paies_m.filter(
                    (PaieMensuelle.declaration_id.is_(None))
                    | (PaieMensuelle.declaration_id.in_(decl_ids))
                )
            paies_list = q_paies_m.all()
            for p in paies_list:
                if p.mois in monthly_data:
                    b = float(p.salaire_brut or 0.0)
                    pat = getattr(p, "cnss_patronale", None)
                    if pat is None:
                        t_pat = float(getattr(p, "taux_cnss_patronale", 17.07) or 17.07)
                        pat = round(b * (t_pat / 100.0), 3)
                    monthly_data[p.mois]["paie"] = round(
                        monthly_data[p.mois]["paie"] + b + float(pat or 0.0), 3
                    )

            # Remplir les loyers contractuels par mois (Charges - Produits locatifs non déjà facturés en vente)
            from models import EcheanceLoyer
            invoiced_produit_pairs: set[tuple[int, int]] = set()
            if contrats:
                try:
                    for _ec in (
                        session.query(EcheanceLoyer.contrat_id, EcheanceLoyer.mois)
                        .filter(
                            EcheanceLoyer.societe_id == decl.societe_id,
                            EcheanceLoyer.annee == decl.annee,
                            EcheanceLoyer.facture_vente_id.isnot(None),
                        )
                        .all()
                    ):
                        invoiced_produit_pairs.add((int(_ec[0]), int(_ec[1])))
                except Exception:
                    pass
            for m in range(1, decl.mois + 1):
                if contrats:
                    l_ch = sum(c.get_loyer_mois(decl.annee, m) for c in contrats if not getattr(c, "is_produit", False))
                    l_pr = sum(
                        c.get_loyer_mois(decl.annee, m)
                        for c in contrats
                        if getattr(c, "is_produit", False) and (int(c.id), m) not in invoiced_produit_pairs
                    )
                    l_val = round(l_ch - l_pr, 3)
                else:
                    # Fallback retenues à la source (uniquement sur les déclarations actives)
                    rs_q = (
                        session.query(RetenueSource)
                        .filter(
                            RetenueSource.declaration_id.in_(decl_ids),
                            (RetenueSource.code.in_([4, 5]) | RetenueSource.intitule.ilike("%loyer%")),
                        )
                        .all()
                        if decl_ids else []
                    )
                    l_val = sum(
                        float(r.assiette or 0.0)
                        for r in rs_q
                        if decls_dict.get(r.declaration_id) == m
                    )
                monthly_data[m]["loyer"] = float(l_val)

            # Factures Ventes
            from utils_math import ratio_exercice_n, is_achat_immobilisation, is_achat_frais_generaux
            for f in v_list:
                m_decl = decls_dict.get(f.declaration_id, decl.mois)
                f_date = f.date_facture
                # Gestion N-1 (totale ou partielle en %)
                date_n1 = bool(f_date and f_date.year < decl.annee)
                flag_n1 = bool(getattr(f, 'is_facture_n1', False))
                is_n1 = date_n1 or flag_n1

                multiplier = -1.0 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1.0
                ht = multiplier * abs(float(f.total_ht or 0.0))
                ttc = multiplier * abs(float(f.total_ttc or 0.0))

                # Si option date réelle et facture N-1, seule la part N (1 - %N-1) compte dans N
                ratio_n = ratio_exercice_n(f, force_n1=date_n1) if (is_n1 and self._mode_n_minus_1 == "date") else 1.0
                if ratio_n > 0.0 and m_decl in monthly_data:
                    monthly_data[m_decl]["ventes"] += round(ht * ratio_n, 3)

                self._all_factures_cache.append({
                    "mois": m_decl,
                    "sens": "Vente",
                    "type": getattr(f, 'type_facture', 'Normal'),
                    "numero": f.facture_numero or "-",
                    "date": f_date.strftime("%d/%m/%Y") if f_date else "-",
                    "tiers": f.client or "-",
                    "ht": ht,
                    "ttc": ttc,
                    "is_n1": is_n1,
                    "pct_n1": round((1.0 - ratio_n) * 100.0, 1) if is_n1 else 0.0,
                })

            # Factures Achats
            for f in a_list:
                m_decl = decls_dict.get(f.declaration_id, decl.mois)
                f_date = f.date_facture
                date_n1 = bool(f_date and f_date.year < decl.annee)
                flag_n1 = bool(getattr(f, 'is_facture_n1', False))
                is_n1 = date_n1 or flag_n1

                multiplier = -1.0 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1.0
                ht = multiplier * abs(float(f.total_ht or 0.0))
                ttc = multiplier * abs(float(f.total_ttc or 0.0))

                ta_val = getattr(f, 'type_achat', None)
                is_immo = is_achat_immobilisation(ta_val)
                is_frais = is_achat_frais_generaux(ta_val)
                ratio_n = ratio_exercice_n(f, force_n1=date_n1) if (is_n1 and self._mode_n_minus_1 == "date") else 1.0
                if ratio_n > 0.0 and m_decl in monthly_data:
                    if is_frais:
                        monthly_data[m_decl]["frais_generaux"] += round(ht * ratio_n, 3)
                    elif not is_immo:
                        monthly_data[m_decl]["achats"] += round(ht * ratio_n, 3)

                self._all_factures_cache.append({
                    "mois": m_decl,
                    "sens": "Achat",
                    "type": getattr(f, 'type_facture', 'Normal'),
                    "numero": f.facture_numero or "-",
                    "date": f_date.strftime("%d/%m/%Y") if f_date else "-",
                    "tiers": f.fournisseur or "-",
                    "ht": ht,
                    "ttc": ttc,
                    "is_n1": is_n1,
                    "is_immo": is_immo,
                    "is_frais": is_frais,
                    "pct_n1": round((1.0 - ratio_n) * 100.0, 1) if is_n1 else 0.0,
                })

            # ── Totaux Mois & Cumul Année (Remarque 7) ────────────────────────
            m_cur = decl.mois
            cur_v = monthly_data[m_cur]["ventes"]
            cur_a = monthly_data[m_cur]["achats"]
            cur_mb = cur_v - cur_a
            cur_loy = monthly_data[m_cur]["loyer"]
            cur_fg = monthly_data[m_cur]["frais_generaux"]
            cur_paie = monthly_data[m_cur]["paie"]
            cur_imp = monthly_data[m_cur]["impots_taxes"]
            cur_am = monthly_data[m_cur]["amort"]
            cur_mn = cur_mb - cur_loy - cur_fg - cur_paie - cur_imp - cur_am

            tot_v = sum(d["ventes"] for d in monthly_data.values())
            tot_a = sum(d["achats"] for d in monthly_data.values())
            tot_mb = tot_v - tot_a
            tot_loy = sum(d["loyer"] for d in monthly_data.values())
            tot_fg = sum(d["frais_generaux"] for d in monthly_data.values())
            tot_paie = sum(d["paie"] for d in monthly_data.values())
            tot_imp = sum(d["impots_taxes"] for d in monthly_data.values())
            tot_am = sum(d["amort"] for d in monthly_data.values())
            tot_mn = tot_mb - tot_loy - tot_fg - tot_paie - tot_imp - tot_am

            # KPI Cards
            def pct_str(val, base):
                if base > 0:
                    return f"{(val / base) * 100.0:+.1f}% du CA"
                return "0.0% du CA"

            self._card_mb_m['val'].setText(self._fmt(cur_mb))
            self._card_mb_m['sub'].setText(pct_str(cur_mb, cur_v))
            self._card_mb_a['val'].setText(self._fmt(tot_mb))
            self._card_mb_a['sub'].setText(pct_str(tot_mb, tot_v))

            self._card_mn_m['val'].setText(self._fmt(cur_mn))
            self._card_mn_m['sub'].setText(pct_str(cur_mn, cur_v))
            self._card_mn_a['val'].setText(self._fmt(tot_mn))
            self._card_mn_a['sub'].setText(pct_str(tot_mn, tot_v))

            # ── Remplir Tableau Synthèse ─────────────────────────────────────
            self._table_synth.setRowCount(0)
            for m in range(1, decl.mois + 1):
                d = monthly_data[m]
                v = d["ventes"]
                a = d["achats"]
                mb = v - a
                pct_b = f"{(mb / v)*100.0:+.1f}%" if v > 0 else "0.0%"
                loy = d["loyer"]
                fg = d["frais_generaux"]
                paie_m = d["paie"]
                imp_m = d["impots_taxes"]
                am_m = d["amort"]
                mn = mb - loy - fg - paie_m - imp_m - am_m
                pct_n = f"{(mn / v)*100.0:+.1f}%" if v > 0 else "0.0%"

                row = self._table_synth.rowCount()
                self._table_synth.insertRow(row)
                m_nom = MOIS_NOMS[m] if 1 <= m <= 12 else str(m)
                is_active = (m == decl.mois)
                if is_active:
                    m_nom = f"👉 {m_nom} (Actuel)"

                items = [
                    QTableWidgetItem(m_nom),
                    QTableWidgetItem(f"{v:,.3f}".replace(",", " ")),
                    QTableWidgetItem(f"{a:,.3f}".replace(",", " ")),
                    QTableWidgetItem(f"{mb:,.3f}".replace(",", " ")),
                    QTableWidgetItem(pct_b),
                    QTableWidgetItem(f"{loy:,.3f}".replace(",", " ")),
                    QTableWidgetItem(f"{fg:,.3f}".replace(",", " ")),
                    QTableWidgetItem(f"{paie_m:,.3f}".replace(",", " ")),
                    QTableWidgetItem(f"{imp_m:,.3f}".replace(",", " ")),
                    QTableWidgetItem(f"{am_m:,.3f}".replace(",", " ")),
                    QTableWidgetItem(f"{mn:,.3f}".replace(",", " ")),
                    QTableWidgetItem(pct_n)
                ]

                # Alignements
                items[0].setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                for it in items[1:]:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

                if is_active:
                    font = items[0].font()
                    font.setBold(True)
                    for it in items:
                        it.setFont(font)
                        it.setBackground(QColor(COLORS.get('hover_bg', '#F1F5F9')))

                for c, it in enumerate(items):
                    self._table_synth.setItem(row, c, it)

            # Ligne de Total Cumulé
            tot_row = self._table_synth.rowCount()
            self._table_synth.insertRow(tot_row)
            tot_pct_b = f"{(tot_mb / tot_v)*100.0:+.1f}%" if tot_v > 0 else "0.0%"
            tot_pct_n = f"{(tot_mn / tot_v)*100.0:+.1f}%" if tot_v > 0 else "0.0%"
            tot_items = [
                QTableWidgetItem(f"TOTAL CUMULÉ (1 à {decl.mois})"),
                QTableWidgetItem(f"{tot_v:,.3f}".replace(",", " ")),
                QTableWidgetItem(f"{tot_a:,.3f}".replace(",", " ")),
                QTableWidgetItem(f"{tot_mb:,.3f}".replace(",", " ")),
                QTableWidgetItem(tot_pct_b),
                QTableWidgetItem(f"{tot_loy:,.3f}".replace(",", " ")),
                QTableWidgetItem(f"{tot_fg:,.3f}".replace(",", " ")),
                QTableWidgetItem(f"{tot_paie:,.3f}".replace(",", " ")),
                QTableWidgetItem(f"{tot_imp:,.3f}".replace(",", " ")),
                QTableWidgetItem(f"{tot_am:,.3f}".replace(",", " ")),
                QTableWidgetItem(f"{tot_mn:,.3f}".replace(",", " ")),
                QTableWidgetItem(tot_pct_n)
            ]
            f_bold = QFont()
            f_bold.setBold(True)
            for c, it in enumerate(tot_items):
                it.setFont(f_bold)
                it.setBackground(QColor(COLORS.get('selected_bg', '#E2E8F0')))
                if c == 0:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                else:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._table_synth.setItem(tot_row, c, it)

            # ── Remplir Tableau Loyers ────────────────────────────────────────
            self._table_loyers.setRowCount(0)
            contrats_affiches = 0
            if contrats:
                for c in contrats:
                    loyer_m = c.get_loyer_mois(decl.annee, decl.mois)
                    _rs_base, _rs_taux, rs_m = c.calculer_retenue_mois(decl.annee, decl.mois)
                    loyer_cumul = sum(c.get_loyer_mois(decl.annee, m) for m in range(1, decl.mois + 1))

                    if not c.is_actif and loyer_m <= 0 and loyer_cumul <= 0:
                        continue

                    row = self._table_loyers.rowCount()
                    self._table_loyers.insertRow(row)
                    contrats_affiches += 1

                    nom_local = getattr(c, 'designation_local', None) or getattr(c, 'nom_local', None) or f"Local #{c.id}"
                    is_prod = getattr(c, "is_produit", False)
                    nom_local = f"{'📥 [Produit] ' if is_prod else '📤 [Charge] '}{nom_local}"
                    if not c.is_actif and c.date_fin:
                        nom_local = f"{nom_local} (fin {c.date_fin})"
                    it_nom = QTableWidgetItem(nom_local)
                    it_bail = QTableWidgetItem(c.bailleur_nom or "-")
                    sign_prefix = "+" if is_prod else ""
                    it_lm = QTableWidgetItem(f"{sign_prefix}{loyer_m:,.3f} D".replace(",", " "))
                    it_rs = QTableWidgetItem(f"{rs_m:,.3f} D".replace(",", " "))
                    it_lc = QTableWidgetItem(f"{sign_prefix}{loyer_cumul:,.3f} D".replace(",", " "))
                    if is_prod:
                        it_nom.setForeground(QBrush(QColor("#0F766E")))
                        it_lm.setForeground(QBrush(QColor("#0F766E")))
                        it_lc.setForeground(QBrush(QColor("#0F766E")))

                    it_lm.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    it_rs.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    it_lc.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

                    self._table_loyers.setItem(row, 0, it_nom)
                    self._table_loyers.setItem(row, 1, it_bail)
                    self._table_loyers.setItem(row, 2, it_lm)
                    self._table_loyers.setItem(row, 3, it_rs)
                    self._table_loyers.setItem(row, 4, it_lc)
            if contrats_affiches == 0:
                row = self._table_loyers.rowCount()
                self._table_loyers.insertRow(row)
                it_info = QTableWidgetItem("Aucun contrat de location enregistré. Déduction basée sur retenues à la source.")
                self._table_loyers.setItem(row, 0, it_info)

            # ── Rafraîchir Tableau Factures ───────────────────────────────────
            self._refresh_factures_table()

            # ── Remplir Onglet Comparaison N vs N-1 (Sprint 3 — #5) ───────────
            self._fill_comp_n_vs_n1(session, decl, monthly_data)

    def _init_comp_tab(self):
        """Construit l'onglet Comparaison N vs N-1."""
        vl = QVBoxLayout(self._tab_comp)
        vl.setContentsMargins(12, 12, 12, 12)
        self._lbl_comp_title = QLabel("Comparaison mensuelle de l'exercice N par rapport à N-1 :")
        self._lbl_comp_title.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 9.5pt; margin-bottom: 6px;")
        vl.addWidget(self._lbl_comp_title)

        cols = [
            "Mois", "CA N (D)", "CA N-1 (D)", "Écart CA (%)",
            "Marge Brute N (D)", "Marge Brute N-1 (D)", "Écart Marge (D)", "Écart Marge (%)"
        ]
        self._table_comp = QTableWidget(0, len(cols))
        self._table_comp.setHorizontalHeaderLabels(cols)
        self._table_comp.setAlternatingRowColors(True)
        self._table_comp.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table_comp.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table_comp.verticalHeader().setVisible(False)
        apply_table_theme(self._table_comp)

        h = self._table_comp.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for c in range(1, len(cols)):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch)
        vl.addWidget(self._table_comp)

    def _fill_comp_n_vs_n1(self, session, decl, monthly_data_n: dict):
        """Calcule les données mensuelles de l'année N-1 et remplit l'onglet Comparaison."""
        if not hasattr(self, '_table_comp'):
            return
        from constants import MOIS_NOMS
        annee_n = decl.annee
        annee_n1 = annee_n - 1
        self._lbl_comp_title.setText(
            f"Comparaison mensuelle : Exercice {annee_n} vs Exercice {annee_n1} (HT)"
        )

        # Charger les factures de l'année N-1 pour la même société (1 déclaration active / mois)
        from utils_fiscal import active_declarations_for_year
        from utils_math import is_achat_hors_marge_brute, ratio_exercice_n
        max_m_comp = int(decl.mois or 12)
        decls_n1_map = active_declarations_for_year(session, int(decl.societe_id), int(annee_n1))
        n1_ids = list(decls_n1_map.keys())

        data_n1 = {m: {"ventes": 0.0, "achats": 0.0} for m in range(1, 13)}
        use_date_mode = (self._mode_n_minus_1 == "date")
        if n1_ids:
            for fv in session.query(FactureVente).filter(FactureVente.declaration_id.in_(n1_ids)).all():
                m = decls_n1_map.get(fv.declaration_id)
                if m in data_n1:
                    mult = -1.0 if (getattr(fv, 'type_facture', 'Normal') or '').strip().lower().startswith('avoir') else 1.0
                    f_d = getattr(fv, 'date_facture', None)
                    d_n2 = bool(f_d and f_d.year < annee_n1)
                    is_n2 = d_n2 or bool(getattr(fv, 'is_facture_n1', False))
                    r_n1 = ratio_exercice_n(fv, force_n1=d_n2) if (is_n2 and use_date_mode) else 1.0
                    data_n1[m]["ventes"] += mult * abs(float(fv.total_ht or 0.0)) * r_n1
            for fa in session.query(FactureAchat).filter(FactureAchat.declaration_id.in_(n1_ids)).all():
                if is_achat_hors_marge_brute(getattr(fa, 'type_achat', None)):
                    continue
                m = decls_n1_map.get(fa.declaration_id)
                if m in data_n1:
                    mult = -1.0 if (getattr(fa, 'type_facture', 'Normal') or '').strip().lower().startswith('avoir') else 1.0
                    f_d = getattr(fa, 'date_facture', None)
                    d_n2 = bool(f_d and f_d.year < annee_n1)
                    is_n2 = d_n2 or bool(getattr(fa, 'is_facture_n1', False))
                    r_n1 = ratio_exercice_n(fa, force_n1=d_n2) if (is_n2 and use_date_mode) else 1.0
                    data_n1[m]["achats"] += mult * abs(float(fa.total_ht or 0.0)) * r_n1

        def _pct_evo(cur: float, prev: float) -> str:
            if abs(prev) < 0.001:
                return "—" if abs(cur) < 0.001 else "+100.0%" if cur > 0 else "-100.0%"
            evo = ((cur - prev) / abs(prev)) * 100.0
            return f"{evo:+.1f}%"

        self._table_comp.setRowCount(0)
        tot_ca_n = tot_ca_n1 = tot_mb_n = tot_mb_n1 = 0.0

        for m in range(1, 13):
            row_n = monthly_data_n.get(m, {"ventes": 0.0, "achats": 0.0})
            ca_n = row_n["ventes"]
            mb_n = ca_n - row_n["achats"]
            ca_n1 = data_n1[m]["ventes"]
            mb_n1 = ca_n1 - data_n1[m]["achats"]
            ecart_mb = mb_n - mb_n1

            # Cumul TOTAL calculé à période comparable (Jan..decl.mois) pour éviter une chute fictive
            if m <= max_m_comp:
                tot_ca_n += ca_n
                tot_ca_n1 += ca_n1
                tot_mb_n += mb_n
                tot_mb_n1 += mb_n1

            row = self._table_comp.rowCount()
            self._table_comp.insertRow(row)
            vals = [
                f"{m:02d} — {MOIS_NOMS.get(m, str(m))}",
                f"{ca_n:,.3f}".replace(",", " "),
                f"{ca_n1:,.3f}".replace(",", " "),
                _pct_evo(ca_n, ca_n1),
                f"{mb_n:,.3f}".replace(",", " "),
                f"{mb_n1:,.3f}".replace(",", " "),
                f"{ecart_mb:+,.3f}".replace(",", " "),
                _pct_evo(mb_n, mb_n1),
            ]
            for c, txt in enumerate(vals):
                it = QTableWidgetItem(txt)
                it.setTextAlignment(
                    (Qt.AlignmentFlag.AlignLeft if c == 0 else Qt.AlignmentFlag.AlignRight)
                    | Qt.AlignmentFlag.AlignVCenter
                )
                if c in (3, 6, 7) and txt != "—":
                    is_pos = txt.startswith("+")
                    it.setForeground(QColor("#059669" if is_pos else "#DC2626"))
                self._table_comp.setItem(row, c, it)

        # Ligne TOTAL
        tot_row = self._table_comp.rowCount()
        self._table_comp.insertRow(tot_row)
        ecart_tot = tot_mb_n - tot_mb_n1
        tot_vals = [
            f"TOTAL {annee_n} vs {annee_n1}",
            f"{tot_ca_n:,.3f}".replace(",", " "),
            f"{tot_ca_n1:,.3f}".replace(",", " "),
            _pct_evo(tot_ca_n, tot_ca_n1),
            f"{tot_mb_n:,.3f}".replace(",", " "),
            f"{tot_mb_n1:,.3f}".replace(",", " "),
            f"{ecart_tot:+,.3f}".replace(",", " "),
            _pct_evo(tot_mb_n, tot_mb_n1),
        ]
        f_bold = QFont()
        f_bold.setBold(True)
        for c, txt in enumerate(tot_vals):
            it = QTableWidgetItem(txt)
            it.setFont(f_bold)
            it.setBackground(QColor(COLORS.get('selected_bg', '#E2E8F0')))
            it.setTextAlignment(
                (Qt.AlignmentFlag.AlignLeft if c == 0 else Qt.AlignmentFlag.AlignRight)
                | Qt.AlignmentFlag.AlignVCenter
            )
            if c in (3, 6, 7) and txt != "—":
                it.setForeground(QColor("#059669" if txt.startswith("+") else "#DC2626"))
            self._table_comp.setItem(tot_row, c, it)

    def _refresh_factures_table(self):
        """Met à jour l'onglet des factures selon les filtres sélectionnés."""
        if not hasattr(self, '_all_factures_cache'):
            return

        type_filter = self._cb_fact_type.currentIndex() # 0: Tous, 1: Ventes, 2: Achats
        period_filter = self._cb_fact_period.currentIndex() # 0: Mois courant, 1: Cumul

        self._table_factures.setRowCount(0)
        for f in self._all_factures_cache:
            if period_filter == 0 and f["mois"] != self._decl_mois:
                continue
            if type_filter == 1 and f["sens"] != "Vente":
                continue
            if type_filter == 2 and f["sens"] != "Achat":
                continue

            row = self._table_factures.rowCount()
            self._table_factures.insertRow(row)

            m_str = f"Mois {f['mois']:02d}"
            sens_str = f"📈 {f['sens']}" if f['sens'] == "Vente" else f"📉 {f['sens']}"
            type_str = f['type']
            if f.get('is_n1'):
                type_str += " (N-1)"
            if f.get('is_immo'):
                type_str += " (Immo/Équip. — hors marge)"

            it_m = QTableWidgetItem(m_str)
            it_sens = QTableWidgetItem(sens_str)
            it_type = QTableWidgetItem(type_str)
            it_num = QTableWidgetItem(f['numero'])
            it_dt = QTableWidgetItem(f['date'])
            it_trs = QTableWidgetItem(f['tiers'])
            it_ht = QTableWidgetItem(f"{f['ht']:,.3f}".replace(",", " "))
            it_ttc = QTableWidgetItem(f"{f['ttc']:,.3f}".replace(",", " "))

            it_ht.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_ttc.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            # Couleur selon vente / achat / avoir / immo hors marge
            if f.get('is_immo'):
                muted = QColor(COLORS.get('text_secondary', '#64748B'))
                for _it in (it_m, it_sens, it_type, it_num, it_dt, it_trs, it_ht, it_ttc):
                    _it.setForeground(muted)
            elif f['type'] == 'Avoir':
                it_type.setForeground(QColor(COLORS.get('danger', '#EF4444')))
            elif f['sens'] == 'Vente':
                it_sens.setForeground(QColor(COLORS['success']))
            else:
                it_sens.setForeground(QColor(COLORS.get('primary', '#2563EB')))

            self._table_factures.setItem(row, 0, it_m)
            self._table_factures.setItem(row, 1, it_sens)
            self._table_factures.setItem(row, 2, it_type)
            self._table_factures.setItem(row, 3, it_num)
            self._table_factures.setItem(row, 4, it_dt)
            self._table_factures.setItem(row, 5, it_trs)
            self._table_factures.setItem(row, 6, it_ht)
            self._table_factures.setItem(row, 7, it_ttc)

    @staticmethod
    def _extract_table_data(tbl: QTableWidget) -> tuple[list[str], list[list[str]]]:
        cols = tbl.columnCount()
        headers = [
            (it.text() if (it := tbl.horizontalHeaderItem(c)) is not None else "")
            for c in range(cols)
        ]
        rows: list[list[str]] = []
        for r in range(tbl.rowCount()):
            rows.append([
                (it.text() if (it := tbl.item(r, c)) is not None else "")
                for c in range(cols)
            ])
        return headers, rows

    def _export_excel(self):
        from PySide6.QtWidgets import QFileDialog
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from msgbox_qt import styled_info, styled_critical

        slug = "".join(c if c.isalnum() else "_" for c in (self._soc_nom or "Societe"))[:32]
        default_name = f"Detail_Marge_{slug}_{self._decl_annee}_M{self._decl_mois:02d}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "Exporter Détail de la Marge (Excel)", default_name, "Excel (*.xlsx)")
        if not path:
            return
        try:
            import openpyxl
            from openpyxl.styles import Alignment, Font, PatternFill
            from openpyxl.utils import get_column_letter

            wb = openpyxl.Workbook()
            hdr_fill = PatternFill("solid", fgColor="1E3A8A")
            hdr_font = Font(bold=True, color="FFFFFF", size=10)
            bold_font = Font(bold=True)

            sheets = [
                ("Synthèse Mensuelle", self._table_synth),
                ("Loyers & Déductions", self._table_loyers),
                ("Détail Factures", self._table_factures),
                ("Comparaison N vs N-1", self._table_comp),
            ]
            for idx_s, (title, tbl) in enumerate(sheets):
                ws = wb.active if idx_s == 0 else wb.create_sheet(title)
                if ws is None:
                    ws = wb.create_sheet(title)
                else:
                    ws.title = title

                if idx_s == 0:
                    ws.append([f"DÉTAIL DE LA MARGE — {self._soc_nom}", self._lbl_subtitle.text()])
                    ws["A1"].font = Font(bold=True, size=12, color="1E3A8A")
                    ws.append([
                        "Marge Brute (Mois)", self._card_mb_m["val"].text(),
                        "Marge Brute (Année)", self._card_mb_a["val"].text(),
                        "Marge Nette (Mois)", self._card_mn_m["val"].text(),
                        "Marge Nette (Année)", self._card_mn_a["val"].text(),
                    ])
                    for col_i in (1, 3, 5, 7):
                        ws.cell(row=2, column=col_i).font = bold_font
                    ws.append([])

                headers, rows = self._extract_table_data(tbl)
                ws.append(headers)
                hdr_row = ws.max_row
                for c_i in range(1, len(headers) + 1):
                    cell = ws.cell(row=hdr_row, column=c_i)
                    cell.fill = hdr_fill
                    cell.font = hdr_font
                    cell.alignment = Alignment(horizontal="center")

                for r_vals in rows:
                    ws.append(r_vals)
                    if r_vals and r_vals[0].strip().upper().startswith("TOTAL"):
                        r_num = ws.max_row
                        for c_i in range(1, len(r_vals) + 1):
                            ws.cell(row=r_num, column=c_i).font = bold_font

                for c_i in range(1, len(headers) + 1):
                    col_letter = get_column_letter(c_i)
                    max_len = max(
                        [len(headers[c_i - 1])]
                        + [len(rv[c_i - 1]) for rv in rows[:200] if c_i - 1 < len(rv)]
                    )
                    ws.column_dimensions[col_letter].width = min(40, max(12, max_len + 3))

            wb.save(path)
            styled_info(self, "Export Excel réussi", f"Détail de la Marge exporté :\n{path}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        except Exception as e:
            logger.error(f"_export_excel DetailMarge: {e}", exc_info=True)
            styled_critical(self, "Erreur Export Excel", str(e))

    def _export_pdf(self):
        from PySide6.QtWidgets import QFileDialog
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from msgbox_qt import styled_info, styled_critical

        slug = "".join(c if c.isalnum() else "_" for c in (self._soc_nom or "Societe"))[:32]
        default_name = f"Detail_Marge_{slug}_{self._decl_annee}_M{self._decl_mois:02d}.pdf"
        path, _ = QFileDialog.getSaveFileName(self, "Exporter Détail de la Marge (PDF)", default_name, "PDF (*.pdf)")
        if not path:
            return
        try:
            from reportlab.lib import colors
            from reportlab.lib.enums import TA_CENTER, TA_RIGHT
            from reportlab.lib.pagesizes import A4, landscape
            from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
            from reportlab.lib.units import mm
            from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
            from paie_pdf_qt import _NumberedCanvas

            styles = getSampleStyleSheet()
            st_title = ParagraphStyle(
                "MgTitle", parent=styles["Normal"], fontName="Helvetica-Bold",
                fontSize=13, leading=16, alignment=TA_CENTER, textColor=colors.HexColor("#0F172A"),
            )
            st_sub = ParagraphStyle(
                "MgSub", parent=styles["Normal"], fontName="Helvetica",
                fontSize=9, leading=12, alignment=TA_CENTER, textColor=colors.HexColor("#475569"),
            )
            st_sec = ParagraphStyle(
                "MgSec", parent=styles["Normal"], fontName="Helvetica-Bold",
                fontSize=10, leading=13, textColor=colors.HexColor("#1E3A8A"), spaceBefore=5, spaceAfter=3,
            )
            st_c = ParagraphStyle("MgC", parent=styles["Normal"], fontName="Helvetica", fontSize=7.4, leading=9.5)
            st_cb = ParagraphStyle("MgCB", parent=st_c, fontName="Helvetica-Bold")
            st_cr = ParagraphStyle("MgCR", parent=st_c, alignment=TA_RIGHT)
            st_crb = ParagraphStyle("MgCRB", parent=st_cb, alignment=TA_RIGHT)

            doc = SimpleDocTemplate(
                path,
                pagesize=landscape(A4),
                leftMargin=10 * mm,
                rightMargin=10 * mm,
                topMargin=11 * mm,
                bottomMargin=13 * mm,
                title=f"Détail de la Marge — {self._soc_nom}",
            )

            story: list[Any] = [
                Paragraph(f"<b>DÉTAIL DE LA MARGE BRUTE & NETTE — {self._soc_nom}</b>", st_title),
                Paragraph(
                    f"{self._lbl_subtitle.text()}  |  Édité le {datetime.now().strftime('%d/%m/%Y %H:%M')}",
                    st_sub,
                ),
                Spacer(1, 3.5 * mm),
            ]

            kpi_tbl = Table(
                [
                    [
                        Paragraph("<b>Marge Brute (Mois)</b>", st_cb),
                        Paragraph("<b>Marge Brute (Année)</b>", st_cb),
                        Paragraph("<b>Marge Nette (Mois)</b>", st_cb),
                        Paragraph("<b>Marge Nette (Année)</b>", st_cb),
                    ],
                    [
                        Paragraph(f"<b>{self._card_mb_m['val'].text()}</b> ({self._card_mb_m['sub'].text()})", st_crb),
                        Paragraph(f"<b>{self._card_mb_a['val'].text()}</b> ({self._card_mb_a['sub'].text()})", st_crb),
                        Paragraph(f"<b>{self._card_mn_m['val'].text()}</b> ({self._card_mn_m['sub'].text()})", st_crb),
                        Paragraph(f"<b>{self._card_mn_a['val'].text()}</b> ({self._card_mn_a['sub'].text()})", st_crb),
                    ],
                ],
                colWidths=[69 * mm] * 4,
            )
            kpi_tbl.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1F5F9")),
                ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#EFF6FF")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            story.append(kpi_tbl)
            story.append(Spacer(1, 3.5 * mm))

            def _add_section_table(sec_title: str, tbl: QTableWidget, page_break: bool = False) -> None:
                headers, rows = self._extract_table_data(tbl)
                if not headers or not rows:
                    return
                if page_break:
                    story.append(PageBreak())
                story.append(Paragraph(sec_title, st_sec))
                data: list[list[Any]] = [[Paragraph(f"<b>{h}</b>", st_cb) for h in headers]]
                style_cmds: list[Any] = [
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
                ]
                for r_idx, rv in enumerate(rows, start=1):
                    is_tot = bool(rv and rv[0].strip().upper().startswith("TOTAL"))
                    row_cells = []
                    for c_idx, cell_txt in enumerate(rv):
                        st_use = (st_crb if c_idx > 0 else st_cb) if is_tot else (st_cr if c_idx > 0 else st_c)
                        row_cells.append(Paragraph(f"<b>{cell_txt}</b>" if is_tot else cell_txt, st_use))
                    data.append(row_cells)
                    if is_tot:
                        style_cmds.append(("BACKGROUND", (0, r_idx), (-1, r_idx), colors.HexColor("#EFF6FF")))
                    elif r_idx % 2 == 0:
                        style_cmds.append(("BACKGROUND", (0, r_idx), (-1, r_idx), colors.HexColor("#F8FAFC")))

                usable_w = 277.0 * mm
                col_w = usable_w / max(1, len(headers))
                rl_tbl = Table(data, colWidths=[col_w] * len(headers), repeatRows=1)
                rl_tbl.setStyle(TableStyle(style_cmds))
                story.append(rl_tbl)
                story.append(Spacer(1, 3 * mm))

            _add_section_table("1. Synthèse Mensuelle (Année en cours)", self._table_synth, page_break=False)
            _add_section_table("2. Loyers & Déductions", self._table_loyers, page_break=False)
            _add_section_table("3. Comparaison N vs N-1", self._table_comp, page_break=True)

            footer_txt = f"Détail de la Marge — {self._soc_nom} ({self._decl_annee})"

            def _make_canvas(*args: Any, **kw: Any) -> Any:
                kw.pop("draw_center_cut", None)
                return _NumberedCanvas(*args, footer_left=footer_txt, draw_center_cut=False, **kw)

            doc.build(story, canvasmaker=_make_canvas)
            styled_info(self, "Export PDF réussi", f"Détail de la Marge enregistré :\n{path}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        except Exception as e:
            logger.error(f"_export_pdf DetailMarge: {e}", exc_info=True)
            styled_critical(self, "Erreur Export PDF", str(e))
