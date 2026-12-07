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
from PySide6.QtGui import QFont, QColor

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
        self.resize(960, 680)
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
        self._tabs.addTab(self._tab_loyers, "🏢 Loyers & Déductions")

        # Onglet 3: Détail Factures
        self._tab_factures = QWidget()
        self._init_factures_tab()
        self._tabs.addTab(self._tab_factures, "📋 Détail des Factures")

        # Onglet 4: Comparaison N vs N-1 (Sprint 3 — #5)
        self._tab_comp = QWidget()
        self._init_comp_tab()
        self._tabs.addTab(self._tab_comp, "📊 Comparaison N vs N-1")

        root.addWidget(self._tabs, stretch=1)

        # ── Bouton Fermer ─────────────────────────────────────────────────────
        btn_lay = QHBoxLayout()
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
            "Frais Gén. (D)", "Paie (D)",
            "Marge Nette (D)", "% Marge N."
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

            # Récupérer les contrats de location actifs
            contrats = session.query(ContratLocation).filter(
                ContratLocation.societe_id == decl.societe_id,
                ContratLocation.is_actif.is_(True)
            ).all()

            # Récupérer les déclarations de l'année jusqu'au mois courant (Remarque 7)
            decls_annee = session.query(DeclarationMensuelle).filter(
                DeclarationMensuelle.societe_id == decl.societe_id,
                DeclarationMensuelle.annee == decl.annee,
                DeclarationMensuelle.mois <= decl.mois
            ).order_by(DeclarationMensuelle.mois.asc()).all()

            decls_dict = {d.id: d.mois for d in decls_annee}
            decl_ids = list(decls_dict.keys())

            # Récupérer toutes les factures de ces déclarations
            v_list = session.query(FactureVente).filter(FactureVente.declaration_id.in_(decl_ids)).all() if decl_ids else []
            a_list = session.query(FactureAchat).filter(FactureAchat.declaration_id.in_(decl_ids)).all() if decl_ids else []

            # Si mode N-1 par date réelle : si facture a une date en N-1, l'exclure du calcul de l'année N
            # ou l'isoler selon la règle
            self._all_factures_cache = []

            # Organiser par mois 1..decl.mois
            monthly_data: Dict[int, Dict[str, float]] = {
                m: {"ventes": 0.0, "achats": 0.0, "loyer": 0.0, "frais_generaux": 0.0, "paie": 0.0}
                for m in range(1, decl.mois + 1)
            }

            # Remplir les charges de personnel (Paie : Salaires bruts + CNSS patronale) par mois
            paies_list = session.query(PaieMensuelle).filter(
                PaieMensuelle.societe_id == decl.societe_id,
                PaieMensuelle.annee == decl.annee,
                PaieMensuelle.mois <= decl.mois,
            ).all()
            for p in paies_list:
                if p.mois in monthly_data:
                    b = float(p.salaire_brut or 0.0)
                    pat = getattr(p, "cnss_patronale", None)
                    if pat is None:
                        t_pat = float(getattr(p, "taux_cnss_patronale", 16.57) or 16.57)
                        pat = round(b * (t_pat / 100.0), 3)
                    monthly_data[p.mois]["paie"] = round(
                        monthly_data[p.mois]["paie"] + b + float(pat or 0.0), 3
                    )

            # Remplir les loyers contractuels par mois
            for m in range(1, decl.mois + 1):
                if contrats:
                    l_val = sum(c.get_loyer_mois(decl.annee, m) for c in contrats)
                else:
                    # Fallback retenues à la source
                    rs_q = session.query(RetenueSource).join(
                        DeclarationMensuelle, RetenueSource.declaration_id == DeclarationMensuelle.id
                    ).filter(
                        DeclarationMensuelle.societe_id == decl.societe_id,
                        DeclarationMensuelle.annee == decl.annee,
                        DeclarationMensuelle.mois == m,
                        (RetenueSource.code.in_(["4", "5"]) | RetenueSource.intitule.ilike("%loyer%"))
                    ).all()
                    l_val = sum(float(r.assiette or 0.0) for r in rs_q)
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
            cur_mn = cur_mb - cur_loy - cur_fg - cur_paie

            tot_v = sum(d["ventes"] for d in monthly_data.values())
            tot_a = sum(d["achats"] for d in monthly_data.values())
            tot_mb = tot_v - tot_a
            tot_loy = sum(d["loyer"] for d in monthly_data.values())
            tot_fg = sum(d["frais_generaux"] for d in monthly_data.values())
            tot_paie = sum(d["paie"] for d in monthly_data.values())
            tot_mn = tot_mb - tot_loy - tot_fg - tot_paie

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
                mn = mb - loy - fg - paie_m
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
            if contrats:
                for c in contrats:
                    row = self._table_loyers.rowCount()
                    self._table_loyers.insertRow(row)

                    loyer_m = c.get_loyer_mois(decl.annee, decl.mois)
                    _rs_base, _rs_taux, rs_m = c.calculer_retenue_mois(decl.annee, decl.mois)
                    loyer_cumul = sum(c.get_loyer_mois(decl.annee, m) for m in range(1, decl.mois + 1))

                    nom_local = getattr(c, 'designation_local', None) or getattr(c, 'nom_local', None) or f"Local #{c.id}"
                    it_nom = QTableWidgetItem(nom_local)
                    it_bail = QTableWidgetItem(c.bailleur_nom or "-")
                    it_lm = QTableWidgetItem(f"{loyer_m:,.3f} D".replace(",", " "))
                    it_rs = QTableWidgetItem(f"{rs_m:,.3f} D".replace(",", " "))
                    it_lc = QTableWidgetItem(f"{loyer_cumul:,.3f} D".replace(",", " "))

                    it_lm.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    it_rs.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    it_lc.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

                    self._table_loyers.setItem(row, 0, it_nom)
                    self._table_loyers.setItem(row, 1, it_bail)
                    self._table_loyers.setItem(row, 2, it_lm)
                    self._table_loyers.setItem(row, 3, it_rs)
                    self._table_loyers.setItem(row, 4, it_lc)
            else:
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

        # Charger les factures de l'année N-1 pour la même société
        decls_n1 = session.query(DeclarationMensuelle).filter(
            DeclarationMensuelle.societe_id == decl.societe_id,
            DeclarationMensuelle.annee == annee_n1
        ).all()
        decls_n1_map = {d.id: d.mois for d in decls_n1}
        n1_ids = list(decls_n1_map.keys())

        data_n1 = {m: {"ventes": 0.0, "achats": 0.0} for m in range(1, 13)}
        if n1_ids:
            for fv in session.query(FactureVente).filter(FactureVente.declaration_id.in_(n1_ids)).all():
                m = decls_n1_map.get(fv.declaration_id)
                if m in data_n1:
                    mult = -1.0 if getattr(fv, 'type_facture', 'Normal') == 'Avoir' else 1.0
                    data_n1[m]["ventes"] += mult * abs(float(fv.total_ht or 0.0))
            from utils_math import is_achat_hors_marge_brute
            for fa in session.query(FactureAchat).filter(FactureAchat.declaration_id.in_(n1_ids)).all():
                if is_achat_hors_marge_brute(getattr(fa, 'type_achat', None)):
                    continue
                m = decls_n1_map.get(fa.declaration_id)
                if m in data_n1:
                    mult = -1.0 if getattr(fa, 'type_facture', 'Normal') == 'Avoir' else 1.0
                    data_n1[m]["achats"] += mult * abs(float(fa.total_ht or 0.0))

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
