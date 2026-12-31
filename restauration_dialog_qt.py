# -*- coding: utf-8 -*-
"""Dialogue Qt — Pack Restauration (Plan de Salle, Tables, Serveurs, Cuisine KDS & Terminal Wi-Fi)."""
from __future__ import annotations

import os
import tempfile
from typing import Any, Optional

from PySide6.QtCore import Qt, QUrl, Slot
from PySide6.QtGui import QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from msgbox_qt import styled_info, styled_warning
from theme_qt import COLORS, apply_table_theme, btn_style


def _fmt(v: Any) -> str:
    try:
        return f"{float(v or 0.0):,.3f}".replace(",", " ")
    except (TypeError, ValueError):
        return "0.000"


class RestaurationDialogQt(QDialog):
    """Interface tactile complète de gestion de Restaurant / Café (Plan de salle, Cuisine KDS, Serveurs)."""

    def __init__(self, parent, db_manager, societe_id: int, societe_nom: str = "Restaurant", societe_mf: str = ""):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.societe_nom = societe_nom
        self.societe_mf = societe_mf
        self._selected_table_id: Optional[int] = None
        self._selected_cmd_id: Optional[int] = None
        self._mobile_srv: Any = None

        self.setWindowTitle(f"🍽️ Pack Restauration — Plan de Salle, Tables & Cuisine ({societe_nom})")
        self.resize(1300, 780)
        self._ensure_defaults()
        self._build_ui()
        self._refresh_all()

    def _ensure_defaults(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from restauration_engine import ensure_default_salle_et_tables
            ensure_default_salle_et_tables(s, self.societe_id)
            s.commit()
        finally:
            s.close()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(12, 12, 12, 12)

        # Barre supérieure
        top = QHBoxLayout()
        top.addWidget(QLabel("<b>Serveur actif :</b>"))
        self._cb_srv = QComboBox()
        self._cb_srv.setMinimumWidth(180)
        top.addWidget(self._cb_srv)

        b_ref = QPushButton("🔄 Actualiser")
        b_ref.setStyleSheet(btn_style(COLORS["primary"]))
        b_ref.clicked.connect(self._refresh_all)
        top.addWidget(b_ref)

        self._btn_wifi = QPushButton("📱 Démarrer Terminal Serveur Wi-Fi")
        self._btn_wifi.setStyleSheet(btn_style("#7C3AED"))
        self._btn_wifi.clicked.connect(self._toggle_mobile_server)
        top.addWidget(self._btn_wifi)

        self._lbl_wifi = QLabel("")
        self._lbl_wifi.setStyleSheet("font-weight: 700; color: #059669;")
        top.addWidget(self._lbl_wifi)
        top.addStretch()
        vl.addLayout(top)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_tab_salle(), "🍽️ Plan de Salle & Tables")
        self._tabs.addTab(self._build_tab_cuisine(), "👨‍🍳 Écran Cuisine / Bar (KDS)")
        self._tabs.addTab(self._build_tab_serveurs(), "🧑‍🍽️ Serveurs & Commissions")
        self._tabs.addTab(self._build_tab_postes(), "🖨️ Cuisines / Bars & Imprimantes")
        vl.addWidget(self._tabs, 1)

        hb = QHBoxLayout()
        hb.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.clicked.connect(self.accept)
        hb.addWidget(b_cl)
        vl.addLayout(hb)

    # ── Onglet 1 : Plan de Salle & Note de Table ─────────────────────────────
    def _build_tab_salle(self) -> QWidget:
        w = QWidget()
        hl = QHBoxLayout(w)
        sp = QSplitter(Qt.Orientation.Horizontal)

        # Gauche : Grille des Tables par Zone
        w_l = QWidget()
        vl_l = QVBoxLayout(w_l)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        self._grid_host = QWidget()
        self._grid_tables = QGridLayout(self._grid_host)
        self._grid_tables.setSpacing(10)
        sc.setWidget(self._grid_host)
        vl_l.addWidget(sc)
        sp.addWidget(w_l)

        # Droite : Commande / Note de la table sélectionnée
        w_r = QWidget()
        vl_r = QVBoxLayout(w_r)
        self._lbl_tbl = QLabel("<b>Sélectionnez une table à gauche</b>")
        self._lbl_tbl.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        vl_r.addWidget(self._lbl_tbl)

        add_bar = QHBoxLayout()
        self._cb_art = QComboBox()
        self._cb_art.setMinimumWidth(220)
        self._ed_note = QLineEdit()
        self._ed_note.setPlaceholderText("Note cuisson (ex: bien cuit)")
        b_add = QPushButton("➕ Ajouter")
        b_add.setStyleSheet(btn_style("#0D9488"))
        b_add.clicked.connect(self._add_article_to_table)
        add_bar.addWidget(self._cb_art, 2)
        add_bar.addWidget(self._ed_note, 1)
        add_bar.addWidget(b_add)
        vl_r.addLayout(add_bar)

        self._tbl_lgs = QTableWidget(0, 5)
        self._tbl_lgs.setHorizontalHeaderLabels(["Article", "Qté", "Total TTC", "Poste", "Statut"])
        self._tbl_lgs.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._tbl_lgs.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._tbl_lgs.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl_lgs)
        vl_r.addWidget(self._tbl_lgs, 1)

        self._lbl_tot = QLabel("Total table : 0.000 DT")
        self._lbl_tot.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        vl_r.addWidget(self._lbl_tot)

        act1 = QHBoxLayout()
        b_send = QPushButton("🔥 Envoyer Cuisine / Bar")
        b_send.setStyleSheet(btn_style("#7C3AED"))
        b_send.clicked.connect(self._send_to_kitchen)
        b_trf = QPushButton("🔀 Transférer table")
        b_trf.setStyleSheet(btn_style("#475569"))
        b_trf.clicked.connect(self._transfer_table)
        b_add_req = QPushButton("🧾 Addition")
        b_add_req.setStyleSheet(btn_style("#0284C7"))
        b_add_req.clicked.connect(self._request_addition)
        for b in (b_send, b_trf, b_add_req):
            act1.addWidget(b)
        vl_r.addLayout(act1)

        act2 = QHBoxLayout()
        b_pay_esp = QPushButton("💵 Espèces")
        b_pay_esp.setStyleSheet(btn_style("#16A34A"))
        b_pay_esp.clicked.connect(lambda: self._pay_table("Espèces"))
        b_pay_cb = QPushButton("💳 Carte")
        b_pay_cb.setStyleSheet(btn_style("#2563EB"))
        b_pay_cb.clicked.connect(lambda: self._pay_table("Carte bancaire"))
        b_pay_part = QPushButton("✂️ Paiement partiel")
        b_pay_part.setToolTip("Split Bill : encaisser une partie des articles de la table (la table reste ouverte jusqu'au solde)")
        b_pay_part.setStyleSheet(btn_style("#7C3AED"))
        b_pay_part.clicked.connect(self._pay_table_partial)
        b_srv_enc = QPushButton("🧑‍🍽️ Encaissé Serveur")
        b_srv_enc.setToolTip("Le serveur a encaissé à table : libère la table et met la somme en attente d'encaissement sur la Caisse Tactile POS")
        b_srv_enc.setStyleSheet(btn_style("#EA580C"))
        b_srv_enc.clicked.connect(self._mark_paid_by_serveur)
        act2.addWidget(b_pay_esp)
        act2.addWidget(b_pay_cb)
        act2.addWidget(b_pay_part)
        act2.addWidget(b_srv_enc)
        vl_r.addLayout(act2)

        sp.addWidget(w_r)
        sp.setSizes([660, 600])
        hl.addWidget(sp)
        return w

    # ── Onglet 2 : Écran Cuisine / Bar (KDS) ─────────────────────────────────
    def _build_tab_cuisine(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        bar = QHBoxLayout()
        b_prep = QPushButton("🍳 Marquer EN PRÉPARATION")
        b_prep.setStyleSheet(btn_style("#D97706"))
        b_prep.clicked.connect(lambda: self._set_kds_status("EN_PREPARATION"))
        b_pret = QPushButton("✅ Marquer PRÊT")
        b_pret.setStyleSheet(btn_style("#16A34A"))
        b_pret.clicked.connect(lambda: self._set_kds_status("PRET"))
        b_srv = QPushButton("🍽️ Marquer SERVI")
        b_srv.setStyleSheet(btn_style("#0284C7"))
        b_srv.clicked.connect(lambda: self._set_kds_status("SERVI"))
        for b in (b_prep, b_pret, b_srv):
            bar.addWidget(b)
        bar.addStretch()
        vl.addLayout(bar)

        self._tbl_kds = QTableWidget(0, 6)
        self._tbl_kds.setHorizontalHeaderLabels(["Table", "Poste", "Article", "Qté", "Note cuisson", "Statut"])
        self._tbl_kds.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._tbl_kds.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._tbl_kds.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl_kds)
        vl.addWidget(self._tbl_kds, 1)
        return w

    # ── Onglet 3 : Serveurs & Commissions ────────────────────────────────────
    def _build_tab_serveurs(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        bar = QHBoxLayout()
        b_add = QPushButton("➕ Nouveau Serveur (PIN & Commission)…")
        b_add.setStyleSheet(btn_style(COLORS["primary"]))
        b_add.clicked.connect(self._new_serveur)
        bar.addWidget(b_add)
        bar.addStretch()
        self._lbl_suivi_total = QLabel("⏳ Total à remettre en caisse : 0,000 DT")
        self._lbl_suivi_total.setStyleSheet("font-weight:700; color:#EA580C; font-size:13px;")
        bar.addWidget(self._lbl_suivi_total)
        vl.addLayout(bar)

        self._tbl_srv = QTableWidget(0, 8)
        self._tbl_srv.setHorizontalHeaderLabels([
            "Serveur", "PIN", "Tables servies", "Couverts",
            "CA TTC (DT)", "Commission (DT)", "Tables en attente", "À remettre en caisse (DT)",
        ])
        self._tbl_srv.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._tbl_srv.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl_srv)
        vl.addWidget(self._tbl_srv, 1)

        # Suivi détaillé des tables encaissées chez les serveurs
        bar_suivi = QHBoxLayout()
        lbl_s = QLabel("📥 Suivi des tables payées chez les serveurs :")
        lbl_s.setStyleSheet("font-weight:700; font-size:13px;")
        bar_suivi.addWidget(lbl_s)
        self._cmb_suivi_srv = QComboBox()
        self._cmb_suivi_srv.addItem("Tous les serveurs", None)
        self._cmb_suivi_srv.currentIndexChanged.connect(self._refresh_suivi_remises)
        bar_suivi.addWidget(self._cmb_suivi_srv)
        self._cmb_suivi_statut = QComboBox()
        self._cmb_suivi_statut.addItem("⏳ En attente caisse", "ENCAISSE_SERVEUR")
        self._cmb_suivi_statut.addItem("✅ Encaissées en caisse", "PAYEE")
        self._cmb_suivi_statut.addItem("📋 Toutes", "TOUS")
        self._cmb_suivi_statut.currentIndexChanged.connect(self._refresh_suivi_remises)
        bar_suivi.addWidget(self._cmb_suivi_statut)
        bar_suivi.addStretch()
        vl.addLayout(bar_suivi)

        self._tbl_remises_srv = QTableWidget(0, 7)
        self._tbl_remises_srv.setHorizontalHeaderLabels([
            "Table", "Note", "Serveur", "Date / Heure", "Mode", "Montant TTC (DT)", "Statut / Caisse",
        ])
        self._tbl_remises_srv.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._tbl_remises_srv.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._tbl_remises_srv.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl_remises_srv)
        vl.addWidget(self._tbl_remises_srv, 1)
        return w

    # ── Onglet 4 : Postes Cuisine / Bar & Imprimantes dédiées ────────────────
    def _build_tab_postes(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        bar = QHBoxLayout()
        b_add = QPushButton("➕ Nouveau Poste (Cuisine / Bar / Pizzeria) & Imprimante…")
        b_add.setStyleSheet(btn_style(COLORS["primary"]))
        b_add.clicked.connect(self._new_poste)
        bar.addWidget(b_add)
        bar.addStretch()
        vl.addLayout(bar)

        self._tbl_postes = QTableWidget(0, 6)
        self._tbl_postes.setHorizontalHeaderLabels([
            "Code", "Nom du Poste", "Type", "Imprimante (Windows ou IP:9100)", "Zone restreinte", "Mots-clés catégories",
        ])
        self._tbl_postes.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._tbl_postes.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl_postes)
        vl.addWidget(self._tbl_postes, 1)
        return w

    @Slot()
    def _refresh_all(self):
        self._load_combos()
        self._refresh_tables_grid()
        self._refresh_selected_order()
        self._refresh_kds()
        self._refresh_serveurs_stats()
        self._refresh_postes()

    def _load_combos(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import Article, ServeurRestaurant
            cur_s = self._cb_srv.currentData()
            self._cb_srv.clear()
            self._cb_srv.addItem("— Serveur par défaut —", None)
            for srv in s.query(ServeurRestaurant).filter_by(societe_id=self.societe_id, actif=True).order_by(ServeurRestaurant.nom).all():
                self._cb_srv.addItem(f"👤 {srv.nom} ({srv.code})", int(srv.id))
            if cur_s is not None:
                idx = self._cb_srv.findData(cur_s)
                if idx >= 0:
                    self._cb_srv.setCurrentIndex(idx)

            self._cb_art.clear()
            for a in s.query(Article).filter_by(societe_id=self.societe_id, actif=True).order_by(Article.designation).limit(300).all():
                fod_mult = 1.01 if bool(getattr(a, "soumis_fodec", False)) else 1.0
                ttc = float(a.prix_vente_ht or 0.0) * fod_mult * (1.0 + float(a.taux_tva or 19.0) / 100.0)
                self._cb_art.addItem(f"{a.designation} ({ttc:.3f} DT)", int(a.id))
        finally:
            s.close()

    def _refresh_tables_grid(self):
        while self._grid_tables.count():
            it = self._grid_tables.takeAt(0)
            w_old = it.widget() if it is not None else None
            if w_old is not None:
                w_old.deleteLater()
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import CommandeTable, TableRestaurant
            tbls: list[Any] = s.query(TableRestaurant).filter_by(societe_id=self.societe_id, actif=True).order_by(TableRestaurant.zone_id, TableRestaurant.id).all()
            cmds_open = {
                int(c.table_id): c
                for c in s.query(CommandeTable)
                .filter(CommandeTable.societe_id == self.societe_id, CommandeTable.statut.in_(["OUVERTE", "ADDITION"]))
                .all()
            }
            for i, t in enumerate(tbls):
                c = cmds_open.get(int(t.id))
                col = "#16A34A" if t.statut == "LIBRE" else ("#0284C7" if t.statut == "ADDITION" else "#D97706")
                sub = f"{_fmt(c.total_ttc)} DT · {c.serveur_nom}" if c else f"Libre ({t.capacite} pl.)"
                btn = QPushButton(f"🍽️ {t.nom}\n{sub}")
                btn.setMinimumSize(145, 76)
                btn.setStyleSheet(f"background: {col}; color: white; font-weight: 700; border-radius: 10px; font-size: 9.5pt;")
                tid = int(t.id)
                btn.clicked.connect(lambda _=False, x=tid: self._select_table(x))
                self._grid_tables.addWidget(btn, i // 4, i % 4)
        finally:
            s.close()

    def _select_table(self, table_id: int):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from restauration_engine import ouvrir_table
            srv_id = self._cb_srv.currentData()
            cmd = ouvrir_table(s, self.societe_id, table_id, serveur_id=int(srv_id) if srv_id is not None else None)
            s.commit()
            self._selected_table_id = table_id
            self._selected_cmd_id = int(cmd.id)
        finally:
            s.close()
        self._refresh_tables_grid()
        self._refresh_selected_order()

    def _refresh_selected_order(self):
        if self._selected_cmd_id is None:
            self._tbl_lgs.setRowCount(0)
            self._lbl_tot.setText("Total table : 0.000 DT")
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import CommandeTable, LigneCommandeTable, TableRestaurant
            cmd: Any = s.get(CommandeTable, self._selected_cmd_id)
            if cmd is None or cmd.statut in ("PAYEE", "ANNULEE"):
                self._selected_cmd_id = None
                self._tbl_lgs.setRowCount(0)
                self._lbl_tbl.setText("<b>Table libérée ✅ — Sélectionnez une autre table</b>")
                self._lbl_tot.setText("Total table : 0.000 DT")
                return
            tbl: Any = s.get(TableRestaurant, cmd.table_id)
            self._lbl_tbl.setText(f"🍽️ {tbl.nom if tbl else ''} — {cmd.numero_note} ({cmd.serveur_nom} · {cmd.nb_couverts} couv.)")
            lgs: list[Any] = (
                s.query(LigneCommandeTable)
                .filter(LigneCommandeTable.commande_id == cmd.id, LigneCommandeTable.statut_preparation != "ANNULE")
                .order_by(LigneCommandeTable.id)
                .all()
            )
            self._tbl_lgs.setRowCount(len(lgs))
            for i, lg in enumerate(lgs):
                it0 = QTableWidgetItem(str(lg.designation) + (f" [{lg.note_cuisson}]" if lg.note_cuisson else ""))
                it0.setData(Qt.ItemDataRole.UserRole, int(lg.id))
                self._tbl_lgs.setItem(i, 0, it0)
                self._tbl_lgs.setItem(i, 1, QTableWidgetItem(f"{float(lg.quantite):g}"))
                self._tbl_lgs.setItem(i, 2, QTableWidgetItem(_fmt(lg.total_ttc)))
                self._tbl_lgs.setItem(i, 3, QTableWidgetItem(str(lg.poste_preparation)))
                st = "✅ Payé" if lg.est_payee else str(lg.statut_preparation)
                self._tbl_lgs.setItem(i, 4, QTableWidgetItem(st))
            reste = max(0.0, float(cmd.total_ttc or 0.0) - float(cmd.montant_paye or 0.0))
            self._lbl_tot.setText(f"Total table : {_fmt(cmd.total_ttc)} DT  ·  Reste à payer : {_fmt(reste)} DT")
        finally:
            s.close()

    @Slot()
    def _add_article_to_table(self):
        if self._selected_cmd_id is None:
            styled_warning(self, "Table requise", "Sélectionnez d'abord une table à gauche.")
            return
        aid = self._cb_art.currentData()
        if aid is None:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from restauration_engine import ajouter_article_commande_table
            ajouter_article_commande_table(s, self.societe_id, self._selected_cmd_id, int(aid), 1.0, note_cuisson=self._ed_note.text().strip())
            s.commit()
            self._ed_note.clear()
        finally:
            s.close()
        self._refresh_tables_grid()
        self._refresh_selected_order()
        self._refresh_kds()

    @Slot()
    def _send_to_kitchen(self):
        if self._selected_cmd_id is None:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from restauration_engine import imprimer_bons_preparation_par_poste
            bons_res = imprimer_bons_preparation_par_poste(s, self.societe_id, self._selected_cmd_id, auto_send_printer=True)
            s.commit()
            if bons_res:
                lines = []
                for b in bons_res:
                    imp = f" → 🖨️ {b['imprimante_nom']}" if b["imprimante_nom"] else " → 📄 PDF 80 mm"
                    lines.append(f"• {b['poste_nom']} ({b['nb_lignes']} article(s)){imp}")
                    if not b["printed"]:
                        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(b["pdf_path"])))
                styled_info(self, "Bons de préparation envoyés 🔥", "\n".join(lines))
            else:
                styled_info(self, "Aucun nouvel article", "Toutes les lignes ont déjà été envoyées en Cuisine/Bar.")
        finally:
            s.close()
        self._refresh_selected_order()
        self._refresh_kds()

    @Slot()
    def _transfer_table(self):
        if self._selected_cmd_id is None:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import TableRestaurant
            libres = [(int(t.id), f"{t.code} — {t.nom}") for t in s.query(TableRestaurant).filter_by(societe_id=self.societe_id, statut="LIBRE", actif=True).all()]
        finally:
            s.close()
        if not libres:
            styled_warning(self, "Aucune table libre", "Aucune autre table libre disponible.")
            return
        lbls = [x[1] for x in libres]
        sel, ok = QInputDialog.getItem(self, "Transférer la table", "Nouvelle table :", lbls, 0, False)
        if not ok:
            return
        new_tid = libres[lbls.index(sel)][0]
        s2 = self.db_manager.get_session()
        if not s2:
            return
        try:
            from restauration_engine import transferer_table
            transferer_table(s2, self.societe_id, self._selected_cmd_id, new_tid)
            s2.commit()
            self._selected_table_id = new_tid
        finally:
            s2.close()
        self._refresh_tables_grid()
        self._refresh_selected_order()

    @Slot()
    def _request_addition(self):
        if self._selected_cmd_id is None:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from restauration_engine import demander_addition_table
            demander_addition_table(s, self.societe_id, self._selected_cmd_id)
            s.commit()
        finally:
            s.close()
        self._refresh_tables_grid()

    def _pay_table(self, mode_paiement: str):
        if self._selected_cmd_id is None:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from pos_offline_manager import generer_ticket_thermique_pdf, get_pos_binding
            from restauration_engine import encaisser_commande_table
            bind = get_pos_binding(self.societe_id)
            res = encaisser_commande_table(
                self.db_manager, s, self.societe_id, self._selected_cmd_id,
                mode_paiement=mode_paiement,
                depot_id=bind.get("depot_id"),
                caisse_id=bind.get("caisse_id"),
                caisse_code=str(bind.get("caisse_code") or "POS-1"),
            )
            s.commit()
            tck = res["ticket"]
            out_p = os.path.join(tempfile.gettempdir(), f"{tck['numero_ticket']}.pdf")
            generer_ticket_thermique_pdf(out_p, self.societe_nom, self.societe_mf, tck)
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_p)))
            styled_info(
                self,
                "Table encaissée & Ticket créé ✅",
                f"Ticket {tck['numero_ticket']} — {_fmt(tck['total_ttc'])} DT ({mode_paiement})\n"
                f"{'Table libérée 🟢' if res['table_liberee'] else 'Paiement partiel enregistré.'}",
            )
        except Exception as e:
            s.rollback()
            styled_warning(self, "Encaissement impossible", str(e))
        finally:
            s.close()
        self._refresh_all()

    @Slot()
    def _pay_table_partial(self):
        """Split Bill : sélection d'un sous-ensemble d'articles impayés à encaisser séparément."""
        if self._selected_cmd_id is None:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import LigneCommandeTable
            lgs: list[Any] = (
                s.query(LigneCommandeTable)
                .filter(
                    LigneCommandeTable.commande_id == self._selected_cmd_id,
                    LigneCommandeTable.statut_preparation != "ANNULE",
                    LigneCommandeTable.est_payee.is_(False),
                )
                .order_by(LigneCommandeTable.id)
                .all()
            )
            items = [
                {
                    "id": int(lg.id),
                    "designation": str(lg.designation),
                    "quantite": float(lg.quantite),
                    "total_ttc": float(lg.total_ttc or 0.0),
                }
                for lg in lgs
            ]
        finally:
            s.close()

        if not items:
            styled_info(self, "Aucune ligne impayée", "Toutes les lignes de cette table sont déjà réglées.")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("✂️ Paiement partiel / Addition partagée (Split Bill)")
        dlg.resize(560, 440)
        vl = QVBoxLayout(dlg)

        lbl_info = QLabel("Cochez les articles réglés par ce client :")
        lbl_info.setStyleSheet("font-weight:700;")
        vl.addWidget(lbl_info)

        tbl = QTableWidget(len(items), 3)
        tbl.setHorizontalHeaderLabels(["☑ Article", "Qté", "Total TTC (DT)"])
        tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(tbl)
        for i, it_d in enumerate(items):
            c0 = QTableWidgetItem(it_d["designation"])
            c0.setData(Qt.ItemDataRole.UserRole, it_d)
            c0.setFlags(c0.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            c0.setCheckState(Qt.CheckState.Unchecked)
            tbl.setItem(i, 0, c0)
            tbl.setItem(i, 1, QTableWidgetItem(f"{it_d['quantite']:g}"))
            tbl.setItem(i, 2, QTableWidgetItem(_fmt(it_d["total_ttc"])))
        vl.addWidget(tbl, 1)

        lbl_tot = QLabel("Sélection : 0 article(s) — 0,000 DT")
        lbl_tot.setStyleSheet("font-weight:700; font-size:14px; color:#7C3AED;")
        vl.addWidget(lbl_tot)

        def _upd_tot():
            cnt = 0
            tot_sel = 0.0
            for i in range(tbl.rowCount()):
                c0 = tbl.item(i, 0)
                if c0 and c0.checkState() == Qt.CheckState.Checked:
                    cnt += 1
                    tot_sel += float(c0.data(Qt.ItemDataRole.UserRole)["total_ttc"])
            lbl_tot.setText(f"Sélection : {cnt}/{tbl.rowCount()} article(s) — {_fmt(tot_sel)} DT")

        tbl.itemChanged.connect(lambda _it: _upd_tot())

        hb = QHBoxLayout()
        hb.addWidget(QLabel("Mode de paiement :"))
        cmb_mode = QComboBox()
        cmb_mode.addItems(["Espèces", "Carte bancaire", "Tickets Restaurant", "Chèque"])
        hb.addWidget(cmb_mode)
        b_ok = QPushButton("💵 Encaisser la sélection")
        b_ok.setStyleSheet(btn_style("#16A34A"))
        b_ok.clicked.connect(dlg.accept)
        hb.addWidget(b_ok)
        vl.addLayout(hb)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        sel_ids = [
            int(c0.data(Qt.ItemDataRole.UserRole)["id"])
            for i in range(tbl.rowCount())
            if (c0 := tbl.item(i, 0)) is not None and c0.checkState() == Qt.CheckState.Checked
        ]
        if not sel_ids:
            styled_warning(self, "Aucune sélection", "Cochez au moins un article à encaisser.")
            return

        s2 = self.db_manager.get_session()
        if not s2:
            return
        try:
            from pos_offline_manager import generer_ticket_thermique_pdf, get_pos_binding
            from restauration_engine import encaisser_commande_table
            bind = get_pos_binding(self.societe_id)
            res = encaisser_commande_table(
                self.db_manager, s2, self.societe_id, self._selected_cmd_id,
                mode_paiement=cmb_mode.currentText(),
                ligne_ids_partiel=sel_ids,
                caisse_id=bind.get("caisse_id"),
                depot_id=bind.get("depot_id"),
                caisse_code=str(bind.get("caisse_code") or "POS-RESTO"),
            )
            s2.commit()
            tck = res["ticket"]
            out_p = os.path.join(tempfile.gettempdir(), f"{tck['numero_ticket']}.pdf")
            generer_ticket_thermique_pdf(out_p, self.societe_nom, self.societe_mf, tck)
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_p)))
            etat_msg = (
                "Table soldée et libérée 🟢"
                if res["table_liberee"]
                else f"Table ouverte — {res['lignes_restantes']} ligne(s) restante(s)."
            )
            styled_info(
                self,
                "Paiement partiel encaissé ✅",
                f"Ticket {tck['numero_ticket']} ({cmb_mode.currentText()}) — {_fmt(tck['total_ttc'])} DT\n"
                f"{etat_msg}",
            )
        except Exception as e:
            s2.rollback()
            styled_warning(self, "Encaissement partiel impossible", str(e))
        finally:
            s2.close()
        self._refresh_all()

    @Slot()
    def _mark_paid_by_serveur(self):
        if self._selected_cmd_id is None:
            return
        mode, ok = QInputDialog.getItem(
            self,
            "🧑‍🍽️ Encaissé par le Serveur",
            "Mode encaissé à table (à remettre à la Caisse POS) :",
            ["Espèces", "Carte bancaire", "Chèque", "Tickets Restaurant"], 0, False,
        )
        if not ok:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from restauration_engine import marquer_encaisse_par_serveur
            cmd = marquer_encaisse_par_serveur(s, self.societe_id, self._selected_cmd_id, mode_paiement=mode)
            s.commit()
            reste_srv = max(0.0, float(cmd.total_ttc or 0.0) - float(cmd.montant_paye or 0.0))
            styled_info(
                self,
                "Remise serveur enregistrée 📥",
                f"Table libérée 🟢.\nMontant {_fmt(reste_srv)} DT ({mode}) en attente d'encaissement "
                "sur la Caisse Tactile POS (bouton « 🍽️ Tables & Serveurs »).",
            )
        except Exception as e:
            s.rollback()
            styled_warning(self, "Opération impossible", str(e))
        finally:
            s.close()
        self._refresh_all()

    def _refresh_kds(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import CommandeTable, LigneCommandeTable, TableRestaurant
            rows: list[Any] = (
                s.query(LigneCommandeTable, CommandeTable, TableRestaurant)
                .join(CommandeTable, LigneCommandeTable.commande_id == CommandeTable.id)
                .join(TableRestaurant, CommandeTable.table_id == TableRestaurant.id)
                .filter(
                    LigneCommandeTable.societe_id == self.societe_id,
                    LigneCommandeTable.statut_preparation.in_(["EN_ATTENTE", "EN_PREPARATION", "PRET"]),
                )
                .order_by(LigneCommandeTable.id)
                .all()
            )
            self._tbl_kds.setRowCount(len(rows))
            for i, (lg, _c, t) in enumerate(rows):
                it0 = QTableWidgetItem(str(t.nom))
                it0.setData(Qt.ItemDataRole.UserRole, int(lg.id))
                self._tbl_kds.setItem(i, 0, it0)
                self._tbl_kds.setItem(i, 1, QTableWidgetItem(str(lg.poste_preparation)))
                self._tbl_kds.setItem(i, 2, QTableWidgetItem(str(lg.designation)))
                self._tbl_kds.setItem(i, 3, QTableWidgetItem(f"{float(lg.quantite):g}"))
                self._tbl_kds.setItem(i, 4, QTableWidgetItem(str(lg.note_cuisson or "")))
                st = QTableWidgetItem(str(lg.statut_preparation))
                st.setForeground(QColor("#16A34A" if lg.statut_preparation == "PRET" else "#D97706"))
                self._tbl_kds.setItem(i, 5, st)
        finally:
            s.close()

    def _set_kds_status(self, new_st: str):
        r = self._tbl_kds.currentRow()
        if r < 0:
            return
        it = self._tbl_kds.item(r, 0)
        if not it:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from restauration_engine import changer_statut_preparation_ligne
            changer_statut_preparation_ligne(s, self.societe_id, int(it.data(Qt.ItemDataRole.UserRole)), new_st)
            s.commit()
        finally:
            s.close()
        self._refresh_kds()
        self._refresh_selected_order()

    def _refresh_serveurs_stats(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import ServeurRestaurant
            from restauration_engine import calculer_statistiques_serveurs
            stats_list = calculer_statistiques_serveurs(s, self.societe_id)
            stats_map = {st["serveur_id"]: st for st in stats_list}
            srvs_all: list[Any] = s.query(ServeurRestaurant).filter_by(societe_id=self.societe_id).order_by(ServeurRestaurant.nom).all()
            srvs = [
                srv for srv in srvs_all
                if bool(srv.actif) or int(stats_map.get(int(srv.id), {}).get("nb_tables_en_attente", 0)) > 0
            ]
            self._tbl_srv.setRowCount(len(srvs))
            total_a_remettre = 0.0
            for i, srv in enumerate(srvs):
                st = stats_map.get(int(srv.id), {})
                nb_att = int(st.get("nb_tables_en_attente", 0))
                mnt_att = float(st.get("montant_a_remettre", 0.0))
                total_a_remettre += mnt_att
                tag_inactif = "" if bool(srv.actif) else " [inactif]"
                self._tbl_srv.setItem(i, 0, QTableWidgetItem(f"{srv.code} — {srv.nom}{tag_inactif}"))
                self._tbl_srv.setItem(i, 1, QTableWidgetItem("••••" if srv.pin_code else "—"))
                self._tbl_srv.setItem(i, 2, QTableWidgetItem(str(st.get("nb_tables", 0))))
                self._tbl_srv.setItem(i, 3, QTableWidgetItem(str(st.get("nb_couverts", 0))))
                self._tbl_srv.setItem(i, 4, QTableWidgetItem(_fmt(st.get("ca_ttc", 0.0))))
                self._tbl_srv.setItem(i, 5, QTableWidgetItem(_fmt(st.get("commission", 0.0))))
                it_att_nb = QTableWidgetItem(str(nb_att))
                it_att_m = QTableWidgetItem(_fmt(mnt_att))
                if mnt_att > 0.005:
                    it_att_nb.setForeground(QColor("#EA580C"))
                    it_att_m.setForeground(QColor("#DC2626"))
                self._tbl_srv.setItem(i, 6, it_att_nb)
                self._tbl_srv.setItem(i, 7, it_att_m)

            self._lbl_suivi_total.setText(f"⏳ Total à remettre en caisse : {_fmt(total_a_remettre)} DT")

            cur_srv_id = self._cmb_suivi_srv.currentData()
            self._cmb_suivi_srv.blockSignals(True)
            self._cmb_suivi_srv.clear()
            self._cmb_suivi_srv.addItem("Tous les serveurs", None)
            for srv in srvs:
                self._cmb_suivi_srv.addItem(f"{srv.code} — {srv.nom}", int(srv.id))
            if cur_srv_id is not None:
                idx = self._cmb_suivi_srv.findData(cur_srv_id)
                if idx >= 0:
                    self._cmb_suivi_srv.setCurrentIndex(idx)
            self._cmb_suivi_srv.blockSignals(False)
        finally:
            s.close()
        self._refresh_suivi_remises()

    @Slot()
    def _refresh_suivi_remises(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from restauration_engine import lister_suivi_remises_serveurs
            srv_id = self._cmb_suivi_srv.currentData()
            st_filtre = str(self._cmb_suivi_statut.currentData() or "ENCAISSE_SERVEUR")
            rows = lister_suivi_remises_serveurs(s, self.societe_id, serveur_id=srv_id, statut_filtre=st_filtre)
            self._tbl_remises_srv.setRowCount(len(rows))
            for i, r in enumerate(rows):
                dt_obj = r["closed_at"] or r["opened_at"]
                dt_str = dt_obj.strftime("%d/%m %H:%M") if dt_obj else "—"
                self._tbl_remises_srv.setItem(i, 0, QTableWidgetItem(r["table_nom"]))
                self._tbl_remises_srv.setItem(i, 1, QTableWidgetItem(r["numero_note"]))
                self._tbl_remises_srv.setItem(i, 2, QTableWidgetItem(r["serveur_nom"]))
                self._tbl_remises_srv.setItem(i, 3, QTableWidgetItem(dt_str))
                self._tbl_remises_srv.setItem(i, 4, QTableWidgetItem(r["mode_paiement"]))
                self._tbl_remises_srv.setItem(i, 5, QTableWidgetItem(_fmt(r["total_ttc"])))
                if r["statut"] == "ENCAISSE_SERVEUR":
                    it_st = QTableWidgetItem("⏳ En attente caisse")
                    it_st.setForeground(QColor("#EA580C"))
                else:
                    caisse_lbl = f" ({r['caisse_code']})" if r["caisse_code"] else ""
                    it_st = QTableWidgetItem(f"✅ Encaissée{caisse_lbl}")
                    it_st.setForeground(QColor("#16A34A"))
                self._tbl_remises_srv.setItem(i, 6, it_st)
        finally:
            s.close()

    @Slot()
    def _new_serveur(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Nouveau Serveur")
        fl = QFormLayout(dlg)
        ed_c = QLineEdit("SRV-1")
        ed_n = QLineEdit()
        ed_p = QLineEdit("1234")
        sp_cm = QDoubleSpinBox()
        sp_cm.setRange(0.0, 50.0)
        sp_cm.setSuffix(" %")
        fl.addRow("Code :", ed_c)
        fl.addRow("Nom serveur :", ed_n)
        fl.addRow("Code PIN mobile :", ed_p)
        fl.addRow("Commission % :", sp_cm)
        b = QPushButton("Enregistrer")
        b.setStyleSheet(btn_style(COLORS["primary"]))
        b.clicked.connect(dlg.accept)
        fl.addRow(b)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from restauration_engine import creer_serveur_restaurant
            creer_serveur_restaurant(s, self.societe_id, ed_c.text(), ed_n.text(), ed_p.text(), taux_commission_pct=sp_cm.value())
            s.commit()
        except Exception as e:
            s.rollback()
            styled_warning(self, "Erreur", str(e))
        finally:
            s.close()
        self._refresh_all()

    def _refresh_postes(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import PostePreparation, ZoneSalle
            zmap = {int(z.id): str(z.nom) for z in s.query(ZoneSalle).filter_by(societe_id=self.societe_id).all()}
            rows: list[Any] = s.query(PostePreparation).filter_by(societe_id=self.societe_id, actif=True).order_by(PostePreparation.id).all()
            self._tbl_postes.setRowCount(len(rows))
            for i, p in enumerate(rows):
                self._tbl_postes.setItem(i, 0, QTableWidgetItem(("⭐ " if p.est_defaut else "") + str(p.code)))
                self._tbl_postes.setItem(i, 1, QTableWidgetItem(str(p.nom)))
                self._tbl_postes.setItem(i, 2, QTableWidgetItem(str(p.type_poste)))
                self._tbl_postes.setItem(i, 3, QTableWidgetItem(str(p.imprimante_nom or "PDF 80 mm (défaut)")))
                self._tbl_postes.setItem(i, 4, QTableWidgetItem(zmap.get(int(p.zone_id), "Toutes zones") if p.zone_id else "Toutes zones"))
                self._tbl_postes.setItem(i, 5, QTableWidgetItem(str(p.categories_mots_cles or "—")))
        finally:
            s.close()

    @Slot()
    def _new_poste(self):
        s = self.db_manager.get_session()
        zones: list[tuple[Optional[int], str]] = [(None, "Toutes les zones")]
        if s:
            try:
                from models import ZoneSalle
                for z in s.query(ZoneSalle).filter_by(societe_id=self.societe_id, actif=True).order_by(ZoneSalle.ordre).all():
                    zones.append((int(z.id), str(z.nom)))
            finally:
                s.close()

        dlg = QDialog(self)
        dlg.setWindowTitle("Nouveau Poste Cuisine / Bar & Imprimante")
        fl = QFormLayout(dlg)
        ed_c = QLineEdit("CUISINE_1")
        ed_n = QLineEdit("Cuisine Chaude")
        cb_t = QComboBox()
        cb_t.addItems(["CUISINE", "BAR", "PIZZERIA", "GRILL", "PATISSERIE"])
        ed_imp = QLineEdit()
        ed_imp.setPlaceholderText("Nom imprimante Windows ou IP:9100 (ex: 192.168.1.50:9100)")
        cb_z = QComboBox()
        for zid, znom in zones:
            cb_z.addItem(znom, zid)
        ed_kw = QLineEdit()
        ed_kw.setPlaceholderText("Mots-clés séparés par virgule (ex: pizza,calzone ou boisson,café,jus)")
        fl.addRow("Code poste * :", ed_c)
        fl.addRow("Nom affiché * :", ed_n)
        fl.addRow("Type :", cb_t)
        fl.addRow("Imprimante dédiée :", ed_imp)
        fl.addRow("Zone salle :", cb_z)
        fl.addRow("Mots-clés routage :", ed_kw)
        b = QPushButton("Enregistrer")
        b.setStyleSheet(btn_style(COLORS["primary"]))
        b.clicked.connect(dlg.accept)
        fl.addRow(b)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        s2 = self.db_manager.get_session()
        if not s2:
            return
        try:
            from restauration_engine import creer_poste_preparation
            zid_sel = cb_z.currentData()
            creer_poste_preparation(
                s2, self.societe_id, ed_c.text(), ed_n.text(),
                type_poste=cb_t.currentText(), imprimante_nom=ed_imp.text(),
                zone_id=int(zid_sel) if zid_sel is not None else None,
                categories_mots_cles=ed_kw.text(),
            )
            s2.commit()
        except Exception as e:
            s2.rollback()
            styled_warning(self, "Erreur", str(e))
        finally:
            s2.close()
        self._refresh_postes()

    @Slot()
    def _toggle_mobile_server(self):
        if self._mobile_srv is not None and self._mobile_srv.is_running:
            self._mobile_srv.stop()
            self._mobile_srv = None
            self._btn_wifi.setText("📱 Démarrer Terminal Serveur Wi-Fi")
            self._lbl_wifi.setText("")
            return
        try:
            from restauration_mobile_server import RestaurationMobileServer
            self._mobile_srv = RestaurationMobileServer(self.db_manager, self.societe_id, port=8765)
            url = self._mobile_srv.start()
            self._btn_wifi.setText("⏹️ Arrêter Terminal Wi-Fi")
            self._lbl_wifi.setText(f"📱 Connectez les tablettes/téléphones sur : {url}")
        except Exception as e:
            styled_warning(self, "Erreur serveur Wi-Fi", str(e))

    def closeEvent(self, event):
        if self._mobile_srv is not None and self._mobile_srv.is_running:
            self._mobile_srv.stop()
        super().closeEvent(event)
