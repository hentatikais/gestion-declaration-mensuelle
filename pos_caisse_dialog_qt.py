#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
pos_caisse_dialog_qt.py — Interface Caisse Tactile (POS) plein écran pour PC distant,
avec mode Hors-Ligne SQLite automatique si le serveur principal est indisponible.
"""

import os
import tempfile
from typing import Any, Optional

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Slot
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from msgbox_qt import styled_critical, styled_info, styled_warning
from pos_offline_manager import (
    count_pending_tickets,
    enregistrer_ticket_caisse,
    generer_ticket_thermique_pdf,
    get_local_categories,
    get_pos_binding,
    get_rapport_z_jour,
    is_server_reachable,
    load_local_catalog,
    refresh_local_catalog,
    save_pos_binding,
    sync_pending_tickets,
)
from theme_qt import COLORS, apply_table_theme, btn_style


def _fmt_dt(val: Any) -> str:
    try:
        v = float(val or 0.0)
    except (ValueError, TypeError):
        v = 0.0
    return f"{v:,.3f}".replace(",", " ")


class PosCaisseDialogQt(QDialog):
    """Caisse Tactile (POS) optimisée écran tactile avec résilience Hors-Ligne SQLite."""

    def __init__(
        self,
        parent,
        db_manager: Any,
        societe_id: int,
        societe_nom: str = "Société",
        societe_mf: str = "",
        caissier: str = "Caissier",
        local_db_path: Optional[str] = None,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.societe_nom = societe_nom
        self.societe_mf = societe_mf
        self.caissier = caissier
        self.local_db_path = local_db_path

        self._selected_cat: str = "Toutes"
        self._panier: list[dict[str, Any]] = []
        self._montant_recu_str: str = ""
        self._last_ticket: Optional[dict[str, Any]] = None
        bind = get_pos_binding(self.societe_id, local_db_path=self.local_db_path)
        self._depot_id: Optional[int] = bind.get("depot_id")
        self._depot_nom: str = str(bind.get("depot_nom") or "Dépôt Principal")
        self._caisse_id: Optional[int] = bind.get("caisse_id")
        self._caisse_code: str = str(bind.get("caisse_code") or "POS-1")
        self._caisse_nom: str = str(bind.get("caisse_nom") or "Caisse 1")

        self.setWindowTitle(f"🖥️ Caisse Tactile (POS) — {self.societe_nom} [{self._depot_nom} · {self._caisse_nom}]")
        self.resize(1360, 840)
        self._build_ui()

        # Synchro initiale du catalogue du dépôt affecté si serveur joignable
        try:
            refresh_local_catalog(self.db_manager, self.societe_id, local_db_path=self.local_db_path, depot_id=self._depot_id)
        except Exception:
            pass
        self._reload_categories_and_tiles()
        self._refresh_network_status()

        # Auto-synchronisation silencieuse toutes les 30 secondes dès retour réseau
        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(30_000)
        self._sync_timer.timeout.connect(self._auto_sync_tick)
        self._sync_timer.start()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(12, 12, 12, 12)

        # ── Bandeau supérieur tactile (Statut réseau, Synchro, Catalogue, Rapport Z, Plein écran) ──
        top = QHBoxLayout()
        self._lbl_net = QLabel("⏳ Vérification serveur…")
        self._lbl_net.setStyleSheet(
            "font-weight: 700; font-size: 11pt; padding: 8px 14px; border-radius: 8px; background: #E2E8F0; color: #1E293B;"
        )
        top.addWidget(self._lbl_net)

        self._btn_sync = QPushButton("🔄 Synchroniser (0)")
        self._btn_sync.setMinimumHeight(44)
        self._btn_sync.setStyleSheet(btn_style(COLORS["primary"]))
        self._btn_sync.clicked.connect(self._manual_sync)
        top.addWidget(self._btn_sync)

        btn_cat = QPushButton("📦 Maj Catalogue")
        btn_cat.setMinimumHeight(44)
        btn_cat.setStyleSheet(btn_style(COLORS["info"]))
        btn_cat.clicked.connect(self._refresh_catalog)
        top.addWidget(btn_cat)

        btn_z = QPushButton("🧾 Rapport Z Jour")
        btn_z.setMinimumHeight(44)
        btn_z.setStyleSheet(btn_style(COLORS["warning"]))
        btn_z.clicked.connect(self._show_rapport_z)
        top.addWidget(btn_z)

        self._btn_bind = QPushButton(f"🏢 {self._depot_nom} · {self._caisse_code}")
        self._btn_bind.setMinimumHeight(44)
        self._btn_bind.setToolTip("Choisir le magasin (dépôt) et la caisse affectés à ce PC distant")
        self._btn_bind.setStyleSheet(btn_style("#0D9488"))
        self._btn_bind.clicked.connect(self._choose_depot_caisse)
        top.addWidget(self._btn_bind)

        btn_clot = QPushButton("🔒 Clôturer Recette")
        btn_clot.setMinimumHeight(44)
        btn_clot.setToolTip("Clôturer la caisse (versement vers Caisse Principale du dépôt ou Banque directe — en attente validation DF)")
        btn_clot.setStyleSheet(btn_style("#7C3AED"))
        btn_clot.clicked.connect(self._cloturer_recette_caisse)
        top.addWidget(btn_clot)

        btn_fs = QPushButton("⛶ Plein écran")
        btn_fs.setMinimumHeight(44)
        btn_fs.setStyleSheet(btn_style("#475569"))
        btn_fs.clicked.connect(self._toggle_fullscreen)
        top.addWidget(btn_fs)

        top.addStretch()
        btn_quit = QPushButton("✖ Fermer")
        btn_quit.setMinimumHeight(44)
        btn_quit.setStyleSheet(btn_style(COLORS["danger"]))
        btn_quit.clicked.connect(self.accept)
        top.addWidget(btn_quit)
        vl.addLayout(top)

        # ── Corps principal : Gauche (Catalogue tactile) | Droite (Panier + Pavé numérique + Encaissement) ──
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # === GAUCHE : Scanner + Catégories + Grille Produits Tactiles ===
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setSpacing(8)
        lv.setContentsMargins(0, 0, 6, 0)

        self._ed_scan = QLineEdit()
        self._ed_scan.setMinimumHeight(48)
        self._ed_scan.setStyleSheet("font-size: 13pt; padding: 6px 12px;")
        self._ed_scan.setPlaceholderText("🔍 Scanner un code-barres ou rechercher un article (Entrée pour ajouter)…")
        self._ed_scan.textChanged.connect(self._reload_tiles)
        self._ed_scan.returnPressed.connect(self._on_scan_enter)
        lv.addWidget(self._ed_scan)

        # Barre de catégories tactiles
        self._cat_bar_widget = QWidget()
        self._cat_bar = QHBoxLayout(self._cat_bar_widget)
        self._cat_bar.setSpacing(6)
        self._cat_bar.setContentsMargins(0, 0, 0, 0)
        sc_cat = QScrollArea()
        sc_cat.setWidgetResizable(True)
        sc_cat.setFixedHeight(56)
        sc_cat.setFrameShape(QFrame.Shape.NoFrame)
        sc_cat.setWidget(self._cat_bar_widget)
        lv.addWidget(sc_cat)

        # Grille de tuiles produits tactiles
        self._tiles_container = QWidget()
        self._tiles_grid = QGridLayout(self._tiles_container)
        self._tiles_grid.setSpacing(10)
        self._tiles_grid.setContentsMargins(2, 2, 2, 2)
        sc_tiles = QScrollArea()
        sc_tiles.setWidgetResizable(True)
        sc_tiles.setWidget(self._tiles_container)
        lv.addWidget(sc_tiles, 1)

        splitter.addWidget(left)

        # === DROITE : Panier + Total Géant + Pavé Tactile + Encaissement ===
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setSpacing(8)
        rv.setContentsMargins(6, 0, 0, 0)

        # Afficheur Total TTC géant
        tot_box = QFrame()
        tot_box.setStyleSheet("background: #0F172A; border-radius: 10px; padding: 10px;")
        tv = QVBoxLayout(tot_box)
        self._lbl_total_ttc = QLabel("0,000 DT")
        self._lbl_total_ttc.setAlignment(Qt.AlignmentFlag.AlignRight)
        self._lbl_total_ttc.setStyleSheet("color: #22C55E; font-size: 26pt; font-weight: 800; background: transparent;")
        self._lbl_recu_monnaie = QLabel("Reçu : 0,000 DT   |   Monnaie à rendre : 0,000 DT")
        self._lbl_recu_monnaie.setAlignment(Qt.AlignmentFlag.AlignRight)
        self._lbl_recu_monnaie.setStyleSheet("color: #E2E8F0; font-size: 10.5pt; font-weight: 600; background: transparent;")
        tv.addWidget(self._lbl_total_ttc)
        tv.addWidget(self._lbl_recu_monnaie)
        rv.addWidget(tot_box)

        # Table panier
        self._tbl_panier = QTableWidget(0, 4)
        self._tbl_panier.setHorizontalHeaderLabels(["Article", "Qté", "PU TTC", "Total TTC"])
        self._tbl_panier.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_panier.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_panier.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_panier.verticalHeader().setVisible(False)
        self._tbl_panier.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_panier)
        rv.addWidget(self._tbl_panier, 1)

        # Contrôles tactiles ligne panier
        p_bar = QHBoxLayout()
        for lbl, col, fn in (
            ("➕ +1", COLORS["success"], lambda: self._delta_qty(1.0)),
            ("➖ −1", COLORS["warning"], lambda: self._delta_qty(-1.0)),
            ("🗑️ Retirer", COLORS["danger"], self._remove_selected_line),
            ("🧹 Vider", "#64748B", self._clear_panier),
        ):
            b = QPushButton(lbl)
            b.setMinimumHeight(44)
            b.setStyleSheet(btn_style(col))
            b.clicked.connect(fn)
            p_bar.addWidget(b, 1)
        rv.addLayout(p_bar)

        # Pavé numérique tactile + billets rapides
        pad = QGridLayout()
        pad.setSpacing(6)
        keys = [
            ("7", 0, 0), ("8", 0, 1), ("9", 0, 2), ("10 D", 0, 3),
            ("4", 1, 0), ("5", 1, 1), ("6", 1, 2), ("20 D", 1, 3),
            ("1", 2, 0), ("2", 2, 1), ("3", 2, 2), ("50 D", 2, 3),
            ("0", 3, 0), (".", 3, 1), ("C", 3, 2), ("Exact", 3, 3),
        ]
        for k_lbl, r_i, c_i in keys:
            kb = QPushButton(k_lbl)
            kb.setMinimumHeight(46)
            is_quick = c_i == 3
            kb.setStyleSheet(
                f"font-size: 13pt; font-weight: 700; border-radius: 8px; "
                f"background: {'#1E40AF' if is_quick else '#F1F5F9'}; color: {'white' if is_quick else '#0F172A'}; "
                f"border: 1px solid #CBD5E1;"
            )
            kb.clicked.connect(lambda _=False, k=k_lbl: self._on_keypad(k))
            pad.addWidget(kb, r_i, c_i)
        rv.addLayout(pad)

        # Gros boutons d'encaissement tactile
        pay_bar = QHBoxLayout()
        for lbl, mode, col in (
            ("💵 ESPÈCES", "Espèces", "#16A34A"),
            ("💳 CARTE / TPE", "Carte bancaire", "#2563EB"),
            ("🏦 CHÈQUE", "Chèque", "#7C3AED"),
        ):
            bp = QPushButton(lbl)
            bp.setMinimumHeight(60)
            bp.setStyleSheet(f"font-size: 12pt; font-weight: 800; color: white; background: {col}; border-radius: 10px; border: none;")
            bp.clicked.connect(lambda _=False, m=mode: self._encaisser(m))
            pay_bar.addWidget(bp, 1)
        rv.addLayout(pay_bar)

        splitter.addWidget(right)
        splitter.setSizes([840, 500])
        vl.addWidget(splitter, 1)

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _refresh_network_status(self):
        online = is_server_reachable(self.db_manager)
        pending = count_pending_tickets(self.societe_id, local_db_path=self.local_db_path)
        if online:
            self._lbl_net.setText("🟢 Serveur Connecté (Temps réel)")
            self._lbl_net.setStyleSheet(
                "font-weight: 700; font-size: 11pt; padding: 8px 14px; border-radius: 8px; background: #DCFCE7; color: #166534;"
            )
        else:
            self._lbl_net.setText("🟠 MODE HORS-LIGNE (Enregistrement local SQLite)")
            self._lbl_net.setStyleSheet(
                "font-weight: 700; font-size: 11pt; padding: 8px 14px; border-radius: 8px; background: #FFEDD5; color: #9A3412;"
            )
        self._btn_sync.setText(f"🔄 Synchroniser ({pending})")

    @Slot()
    def _auto_sync_tick(self):
        pending = count_pending_tickets(self.societe_id, local_db_path=self.local_db_path)
        if pending > 0 and is_server_reachable(self.db_manager):
            sync_pending_tickets(self.db_manager, self.societe_id, local_db_path=self.local_db_path)
        self._refresh_network_status()

    @Slot()
    def _manual_sync(self):
        res = sync_pending_tickets(self.db_manager, self.societe_id, local_db_path=self.local_db_path)
        self._refresh_network_status()
        if res["synced"] > 0:
            refresh_local_catalog(self.db_manager, self.societe_id, local_db_path=self.local_db_path)
            self._reload_tiles()
            styled_info(self, "Synchronisation réussie ✅", f"{res['synced']} ticket(s) poussé(s) vers le serveur.\nEn attente : {res['pending']}.")
        elif res["pending"] == 0:
            styled_info(self, "À jour ✅", "Tous les tickets de caisse sont déjà synchronisés avec le serveur.")
        else:
            styled_warning(self, "Serveur indisponible", f"Le serveur ne répond pas encore.\n{res['pending']} ticket(s) restent sécurisés en local.")

    @Slot()
    def _refresh_catalog(self):
        n = refresh_local_catalog(self.db_manager, self.societe_id, local_db_path=self.local_db_path)
        self._reload_categories_and_tiles()
        self._refresh_network_status()
        if n > 0:
            styled_info(self, "Catalogue synchronisé ✅", f"{n} article(s) mis en cache local pour la caisse.")
        else:
            styled_warning(self, "Cache local conservé", "Serveur indisponible ou aucun article actif. Le cache local reste utilisable.")

    def _reload_categories_and_tiles(self):
        while self._cat_bar.count():
            it = self._cat_bar.takeAt(0)
            if it is not None and (w := it.widget()) is not None:
                w.deleteLater()
        cats = ["Toutes"] + get_local_categories(self.societe_id, local_db_path=self.local_db_path)
        for cat in cats:
            b = QPushButton(cat)
            b.setMinimumHeight(40)
            active = cat == self._selected_cat
            b.setStyleSheet(btn_style(COLORS["primary"] if active else "#475569"))
            b.clicked.connect(lambda _=False, c=cat: self._select_cat(c))
            self._cat_bar.addWidget(b)
        self._cat_bar.addStretch()
        self._reload_tiles()

    def _select_cat(self, cat: str):
        self._selected_cat = cat
        self._reload_categories_and_tiles()

    def _reload_tiles(self):
        while self._tiles_grid.count():
            it = self._tiles_grid.takeAt(0)
            if it is not None and (w := it.widget()) is not None:
                w.deleteLater()
        arts = load_local_catalog(
            self.societe_id, local_db_path=self.local_db_path,
            categorie=self._selected_cat, query=self._ed_scan.text().strip(),
        )
        palette = ("#0284C7", "#0D9488", "#4F46E5", "#D97706", "#059669", "#7C3AED")
        cols = 4
        for idx, a in enumerate(arts):
            bg = str(a.get("couleur_pos") or "").strip() or palette[idx % len(palette)]
            stk_txt = "Service" if a["type_article"] == "SERVICE" else f"Stk: {a['stock_disponible']:g}"
            txt = f"{a['designation'][:28]}\n{_fmt_dt(a['prix_vente_ttc'])} DT\n[{stk_txt}]"
            tile = QPushButton(txt)
            img_p = str(a.get("image_path") or "")
            if img_p and os.path.isfile(img_p):
                pix = QPixmap(img_p)
                if not pix.isNull():
                    tile.setIcon(QIcon(pix))
                    tile.setIconSize(QSize(40, 40))
            tile.setMinimumHeight(88)
            tile.setStyleSheet(
                f"QPushButton {{ background: {bg}; color: white; font-size: 10.5pt; font-weight: 700; "
                f"border-radius: 10px; padding: 6px; border: none; }}"
                f"QPushButton:pressed {{ background: #0F172A; }}"
            )
            tile.clicked.connect(lambda _=False, art=a: self._add_to_panier(art))
            self._tiles_grid.addWidget(tile, idx // cols, idx % cols)

    @Slot()
    def _on_scan_enter(self):
        q = self._ed_scan.text().strip()
        if not q:
            return
        arts = load_local_catalog(self.societe_id, local_db_path=self.local_db_path, query=q)
        if len(arts) >= 1:
            self._add_to_panier(arts[0])
            self._ed_scan.clear()

    def _apply_tarif_promo_item(self, item: dict[str, Any]) -> None:
        """Applique automatiquement la Liste de Prix / Promotion active (si serveur en ligne)."""
        if not self.db_manager or not self.societe_id or not item.get("article_id"):
            return
        try:
            session = self.db_manager.get_session()
            if not session:
                return
            try:
                from tarifs_promotions_engine import resoudre_tarif_article
                res = resoudre_tarif_article(
                    session, self.societe_id, int(item["article_id"]),
                    quantite=float(item.get("quantite") or 1.0),
                    depot_id=self._depot_id,
                )
                pu_net = float(res["prix_net_ht"])
                fod = 1.0 if item.get("soumis_fodec") else 0.0
                tva = float(item.get("taux_tva") or 0.0)
                item["prix_vente_ht"] = pu_net
                item["prix_vente_ttc"] = round(pu_net * (1.0 + fod / 100.0) * (1.0 + tva / 100.0), 3)
            finally:
                session.close()
        except Exception:
            pass

    def _add_to_panier(self, art: dict[str, Any]):
        for item in self._panier:
            if item["article_id"] == art["article_id"]:
                item["quantite"] = round(float(item["quantite"]) + 1.0, 3)
                self._apply_tarif_promo_item(item)
                self._refresh_panier_ui()
                return
        new_item = {
            "article_id": art["article_id"],
            "reference": art["reference"],
            "designation": art["designation"],
            "unite": art["unite"],
            "quantite": 1.0,
            "prix_vente_ht": art["prix_vente_ht"],
            "taux_tva": art["taux_tva"],
            "soumis_fodec": art["soumis_fodec"],
            "prix_vente_ttc": art["prix_vente_ttc"],
        }
        self._apply_tarif_promo_item(new_item)
        self._panier.append(new_item)
        self._refresh_panier_ui()

    def _delta_qty(self, delta: float):
        r = self._tbl_panier.currentRow()
        if 0 <= r < len(self._panier):
            nq = round(float(self._panier[r]["quantite"]) + delta, 3)
            if nq <= 0:
                self._panier.pop(r)
            else:
                self._panier[r]["quantite"] = nq
                self._apply_tarif_promo_item(self._panier[r])
            self._refresh_panier_ui()

    def _remove_selected_line(self):
        r = self._tbl_panier.currentRow()
        if 0 <= r < len(self._panier):
            self._panier.pop(r)
            self._refresh_panier_ui()

    def _clear_panier(self):
        self._panier.clear()
        self._montant_recu_str = ""
        self._refresh_panier_ui()

    def _current_total_ttc(self) -> float:
        return round(sum(float(x["quantite"]) * float(x["prix_vente_ttc"]) for x in self._panier), 3)

    def _on_keypad(self, k: str):
        if k == "C":
            self._montant_recu_str = ""
        elif k == "Exact":
            self._montant_recu_str = f"{self._current_total_ttc():.3f}"
        elif k.endswith(" D"):
            add_v = float(k.replace(" D", "").strip())
            cur_v = float(self._montant_recu_str) if self._montant_recu_str else 0.0
            self._montant_recu_str = f"{cur_v + add_v:.3f}"
        elif k == ".":
            if "." not in self._montant_recu_str:
                self._montant_recu_str = (self._montant_recu_str or "0") + "."
        else:
            self._montant_recu_str += k
        self._refresh_panier_ui()

    def _refresh_panier_ui(self):
        self._tbl_panier.setRowCount(0)
        tot = 0.0
        for item in self._panier:
            r = self._tbl_panier.rowCount()
            self._tbl_panier.insertRow(r)
            ltot = round(float(item["quantite"]) * float(item["prix_vente_ttc"]), 3)
            tot = round(tot + ltot, 3)
            for ci, v in enumerate((item["designation"], f"{float(item['quantite']):g}", _fmt_dt(item["prix_vente_ttc"]), _fmt_dt(ltot))):
                it = QTableWidgetItem(v)
                if ci >= 1:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._tbl_panier.setItem(r, ci, it)
        recu = float(self._montant_recu_str) if self._montant_recu_str else tot
        monnaie = round(max(0.0, recu - tot), 3)
        self._lbl_total_ttc.setText(f"{_fmt_dt(tot)} DT")
        self._lbl_recu_monnaie.setText(f"Reçu : {_fmt_dt(recu)} DT   |   Monnaie à rendre : {_fmt_dt(monnaie)} DT")

    def _encaisser(self, mode_paiement: str):
        if not self._panier:
            styled_warning(self, "Panier vide", "Ajoutez au moins un article avant d'encaisser.")
            return
        tot = self._current_total_ttc()
        recu = float(self._montant_recu_str) if self._montant_recu_str else tot
        if mode_paiement == "Espèces" and recu + 0.005 < tot:
            styled_warning(self, "Montant insuffisant", f"Le montant reçu ({_fmt_dt(recu)} DT) est inférieur au Total TTC ({_fmt_dt(tot)} DT).")
            return
        try:
            tck = enregistrer_ticket_caisse(
                self.db_manager,
                self.societe_id,
                self._panier,
                mode_paiement=mode_paiement,
                montant_recu=recu,
                caissier=self.caissier,
                local_db_path=self.local_db_path,
                depot_id=self._depot_id,
                caisse_id=self._caisse_id,
                caisse_code=self._caisse_code,
            )
            self._last_ticket = tck
            self._clear_panier()
            self._reload_tiles()
            self._refresh_network_status()

            out_pdf = os.path.join(tempfile.gettempdir(), f"{tck['numero_ticket']}.pdf")
            generer_ticket_thermique_pdf(out_pdf, self.societe_nom, self.societe_mf, tck)
            etat_txt = "Synchronisé avec le serveur ✅" if tck["synced_now"] else f"Enregistré en local 🟠 ({tck['pending_count']} en attente)"
            styled_info(
                self,
                f"Ticket {tck['numero_ticket']} encaissé",
                f"Total TTC : {_fmt_dt(tck['total_ttc'])} DT\n"
                f"Reçu ({mode_paiement}) : {_fmt_dt(tck['montant_recu'])} DT\n"
                f"Monnaie à rendre : {_fmt_dt(tck['monnaie_rendue'])} DT\n\n"
                f"Statut : {etat_txt}",
            )
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_pdf)))
        except Exception as e:
            styled_critical(self, "Erreur encaissement", str(e))

    @Slot()
    def _choose_depot_caisse(self):
        from PySide6.QtWidgets import QInputDialog
        if not is_server_reachable(self.db_manager):
            styled_warning(self, "Mode Hors-Ligne", "Connectez-vous au serveur pour modifier l'affectation Magasin / Caisse.")
            return
        session = self.db_manager.get_session()
        if not session:
            return
        choices: list[tuple[int, str, int, str, str]] = []
        try:
            from caisse_liquidite_engine import ensure_default_caisse_pos
            from models import CaissePoste, DepotStock
            from stock_production_engine import ensure_default_depot

            ensure_default_depot(session, self.societe_id)
            deps: list[Any] = session.query(DepotStock).filter_by(societe_id=self.societe_id, actif=True).order_by(DepotStock.id).all()
            for dep in deps:
                ensure_default_caisse_pos(session, self.societe_id, int(dep.id))
                cs: list[Any] = session.query(CaissePoste).filter_by(
                    societe_id=self.societe_id, depot_id=int(dep.id), est_caisse_principale=False, actif=True
                ).order_by(CaissePoste.id).all()
                for c in cs:
                    choices.append((int(dep.id), str(dep.nom), int(c.id), str(c.code), str(c.nom)))
            session.commit()
        finally:
            session.close()
        if not choices:
            return
        lbls = [f"{dnom} — {cnom} ({ccode})" for _did, dnom, _cid, ccode, cnom in choices]
        sel, ok = QInputDialog.getItem(self, "Affectation Magasin & Caisse", "Poste de caisse de ce PC :", lbls, 0, False)
        if not ok:
            return
        did, dnom, cid, ccode, cnom = choices[lbls.index(sel)]
        self._depot_id, self._depot_nom, self._caisse_id, self._caisse_code, self._caisse_nom = did, dnom, cid, ccode, cnom
        save_pos_binding(self.societe_id, did, dnom, cid, ccode, cnom, local_db_path=self.local_db_path)
        self._btn_bind.setText(f"🏢 {dnom} · {ccode}")
        self.setWindowTitle(f"🖥️ Caisse Tactile (POS) — {self.societe_nom} [{dnom} · {cnom}]")
        refresh_local_catalog(self.db_manager, self.societe_id, local_db_path=self.local_db_path, depot_id=did)
        self._reload_categories_and_tiles()

    @Slot()
    def _cloturer_recette_caisse(self):
        from PySide6.QtWidgets import QInputDialog
        if not is_server_reachable(self.db_manager):
            styled_warning(self, "Serveur requis pour clôture", "Synchronisez d'abord les tickets dès le retour réseau avant d'envoyer la clôture à la Direction Financière.")
            return
        z = get_rapport_z_jour(self.societe_id, local_db_path=self.local_db_path)
        esp_z = float(z["par_mode"].get("Espèces", 0.0))
        compte, ok1 = QInputDialog.getDouble(self, "Clôture Recette Caisse", f"Espèces comptées en tiroir (Théorique jour : {_fmt_dt(esp_z)} DT) :", esp_z, 0.0, 99_999_999.0, 3)
        if not ok1:
            return
        dest_lbl, ok2 = QInputDialog.getItem(
            self, "Destination du versement", "Verser la recette vers :",
            ["Caisse Principale du Dépôt (par défaut)", "Versement Direct en Banque"], 0, False,
        )
        if not ok2:
            return
        is_bq = "Banque" in dest_lbl
        bq_nom = ref_b = ""
        if is_bq:
            bq_nom, ok3 = QInputDialog.getText(self, "Versement Direct Banque", "Nom de la banque :")
            if not ok3 or not bq_nom.strip():
                return
            ref_b, ok4 = QInputDialog.getText(self, "Bordereau Banque", "N° de bordereau / référence :")
            if not ok4:
                return

        session = self.db_manager.get_session()
        if not session:
            return
        err: Optional[str] = None
        ecart = 0.0
        try:
            from caisse_liquidite_engine import (
                DEST_BANQUE_DIRECTE,
                DEST_CAISSE_PRINCIPALE,
                STATUT_OUVERTE,
                cloturer_session_caissier,
                enregistrer_mouvement_caisse,
                ensure_default_caisse_pos,
                ouvrir_session_caisse,
            )
            from models import SessionCaisse
            from stock_production_engine import ensure_default_depot

            dep_id = self._depot_id or int(ensure_default_depot(session, self.societe_id).id)
            cid = self._caisse_id or int(ensure_default_caisse_pos(session, self.societe_id, dep_id).id)
            sc: Any = session.query(SessionCaisse).filter_by(societe_id=self.societe_id, caisse_id=cid, statut=STATUT_OUVERTE).first()
            if sc is None:
                sc = ouvrir_session_caisse(session, self.societe_id, cid, fond_caisse_initial=0.0, caissier=self.caissier)
            if esp_z > 0.005 and float(sc.total_ventes_especes or 0.0) <= 0.005:
                enregistrer_mouvement_caisse(session, self.societe_id, int(sc.id), "VENTE_ESPECES", esp_z, f"Ventes espèces jour {z['date']}", utilisateur=self.caissier)
            sc = cloturer_session_caissier(
                session, self.societe_id, int(sc.id),
                montant_compte_especes=compte,
                destination_versement=DEST_BANQUE_DIRECTE if is_bq else DEST_CAISSE_PRINCIPALE,
                banque_nom=bq_nom, reference_bordereau=ref_b,
                total_ventes_carte=float(z["par_mode"].get("Carte bancaire", 0.0)),
                total_ventes_cheque=float(z["par_mode"].get("Chèque", 0.0)),
            )
            ecart = float(sc.ecart_caisse or 0.0)
            session.commit()
        except Exception as e:
            session.rollback()
            err = str(e)
        finally:
            session.close()
        if err:
            styled_warning(self, "Clôture impossible", err)
        else:
            styled_info(
                self, "Clôture envoyée à la Direction Financière ⏳",
                f"Montant compté : {_fmt_dt(compte)} DT  ·  Écart : {_fmt_dt(ecart)} DT\n"
                f"Destination : {dest_lbl}\n\n"
                "⚠️ La recette reste en attente de validation obligatoire par la Direction Financière.",
            )

    @Slot()
    def _show_rapport_z(self):
        z = get_rapport_z_jour(self.societe_id, local_db_path=self.local_db_path)
        lignes_m = "\n".join(f"  • {m} : {_fmt_dt(v)} DT" for m, v in z["par_mode"].items()) or "  • Aucune vente aujourd'hui"
        styled_info(
            self,
            f"Rapport Z — {z['date']}",
            f"Nombre de tickets : {z['nb_tickets']} (dont {z['nb_pending']} hors-ligne en attente)\n"
            f"Total HT : {_fmt_dt(z['total_ht'])} DT\n"
            f"Total TVA : {_fmt_dt(z['total_tva'])} DT\n"
            f"TOTAL TTC CAISSE : {_fmt_dt(z['total_ttc'])} DT\n\n"
            f"Ventilation par mode :\n{lignes_m}",
        )
