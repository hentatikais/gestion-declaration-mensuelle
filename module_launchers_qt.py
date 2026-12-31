#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
module_launchers_qt.py — Interfaces dédiées par module métier + Hub sélecteur d'interfaces,
en complément de l'interface commune (`MainWindowQt`).

Usage CLI (via `startup_fix_qt.py`) :
  • `python startup_fix_qt.py`                     → Interface Commune Complète (par défaut)
  • `python startup_fix_qt.py --hub`               → Sélecteur visuel d'interfaces (Hub)
  • `python startup_fix_qt.py --module commercial` → Interface dédiée Gestion Commerciale & Stock
  • `python startup_fix_qt.py --module pos`        → Interface dédiée Caisse Tactile (PC distant / Hors-Ligne)
  • `python startup_fix_qt.py --module comptabilite` → Interface dédiée Comptabilité Générale SCE
  • `python startup_fix_qt.py --module paie`       → Interface dédiée Paie, CNSS & RH
  • `python startup_fix_qt.py --module recouvrement` → Interface dédiée Recouvrement & Contentieux
  • `python startup_fix_qt.py --module tresorerie` → Interface dédiée Trésorerie & Loyers
  • `python startup_fix_qt.py --module fiscalite`  → Interface dédiée Fiscalité & Déclarations DGI
"""

import logging
from datetime import date
from typing import Any, Callable, Optional, Sequence

from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from msgbox_qt import styled_critical, styled_info, styled_warning
from packs_manager import (
    PACK_COMMERCIAL,
    PACK_COMPTABILITE,
    PACK_FISCALITE,
    PACK_PAIE_RH,
    PACK_RECOUVREMENT,
    PACK_RESTAURATION,
    PACK_SOCLE,
    PACK_TRESORERIE,
    is_pack_enabled,
    is_pack_enabled_for_societe,
)
from theme_qt import COLORS, auto_fit_dialog, btn_style, make_kpi_card

logger = logging.getLogger(__name__)

MODULE_INTERFACES: list[dict[str, Any]] = [
    {
        "id": "complet",
        "titre": "Interface Commune Complète",
        "icone": "🏢",
        "couleur": "#1B365D",
        "description": "Application unifiée regroupant tous les packs activés dans une seule fenêtre.",
        "pack_id": PACK_SOCLE,
        "feature_id": None,
    },
    {
        "id": "fiscalite",
        "titre": "Fiscalité & Déclarations DGI",
        "icone": "📊",
        "couleur": "#2563EB",
        "description": "Déclarations mensuelles DGI (TVA, RS, TFP, FOPROLOS, DC, TCL, Timbre), TEJ XML, IRPP/IS.",
        "pack_id": PACK_FISCALITE,
        "feature_id": None,
    },
    {
        "id": "commercial",
        "titre": "Gestion Commerciale, Stock & Production",
        "icone": "🛒",
        "couleur": "#0D9488",
        "description": "Achats & Ventes (Devis, BC, BL/BR, Multi-BL → Facture, Avoirs), Stocks CUMP, BOM & OF.",
        "pack_id": PACK_COMMERCIAL,
        "feature_id": "commercial",
    },
    {
        "id": "pos",
        "titre": "Caisse Tactile (POS · Hors-Ligne)",
        "icone": "🖥️",
        "couleur": "#7C3AED",
        "description": "Caisse tactile plein écran pour PC distant avec enregistrement local SQLite si serveur coupé.",
        "pack_id": PACK_COMMERCIAL,
        "feature_id": "commercial",
    },
    {
        "id": "restauration",
        "titre": "Restauration (Tables, Serveurs & Cuisine)",
        "icone": "🍽️",
        "couleur": "#EA580C",
        "description": "Plan de salle & tables, serveurs PIN, multi-cuisines/bars avec imprimantes 80 mm, KDS et terminal Wi-Fi.",
        "pack_id": PACK_RESTAURATION,
        "feature_id": "commercial",
    },
    {
        "id": "comptabilite",
        "titre": "Comptabilité Générale (SCE Tunisie)",
        "icone": "📚",
        "couleur": "#4F46E5",
        "description": "Plan Comptable SCE, Journaux, Saisie OD, Grand Livre & Lettrage, Balance 6 col., Bilan NCT 01, Clôture AN.",
        "pack_id": PACK_COMPTABILITE,
        "feature_id": "comptabilite",
    },
    {
        "id": "paie",
        "titre": "Paie, CNSS & Ressources Humaines",
        "icone": "💼",
        "couleur": "#059669",
        "description": "Journal de Paie mensuelle, Déclaration Trimestrielle CNSS (DS/CD), Congés, Grilles & Imprimés.",
        "pack_id": PACK_PAIE_RH,
        "feature_id": "paie",
    },
    {
        "id": "recouvrement",
        "titre": "Recouvrement & Contentieux (Loi 2024-41)",
        "icone": "⚖️",
        "couleur": "#DC2626",
        "description": "Dossiers impayés, Chèques CNP/Papillon, Traites/Protêt, BCT 8 %, File d'appels & Bordereaux PDF.",
        "pack_id": PACK_RECOUVREMENT,
        "feature_id": "recouvrement",
    },
    {
        "id": "tresorerie",
        "titre": "Trésorerie, Paiements & Loyers",
        "icone": "💳",
        "couleur": "#D97706",
        "description": "Impression Chèques, Traites IORT, Virements, Espèces et Contrats / Échéanciers de Location.",
        "pack_id": PACK_TRESORERIE,
        "feature_id": "reglements",
    },
]

VALID_MODULE_IDS: tuple[str, ...] = tuple(m["id"] for m in MODULE_INTERFACES)
_MODULE_BY_ID: dict[str, dict[str, Any]] = {m["id"]: m for m in MODULE_INTERFACES}


def get_module_spec(module_id: str) -> Optional[dict[str, Any]]:
    return _MODULE_BY_ID.get((module_id or "").strip().lower())


def can_user_access_module(user: Any, module_id: str) -> tuple[bool, str]:
    """Vérifie les droits d'accès d'un utilisateur (pack activé + permission RBAC) pour un module donné.

    Retourne `(autorise, message_refus)`.
    """
    from permissions_manager import can_access_feature

    mid = (module_id or "complet").strip().lower()
    if mid == "hub":
        return True, ""
    spec = get_module_spec(mid)
    if spec is None:
        return False, f"Module inconnu : « {module_id} »."

    pack_id = spec.get("pack_id")
    if pack_id and not is_pack_enabled(str(pack_id)):
        return False, f"Le pack requis pour « {spec['titre']} » n'est pas activé sur ce poste."

    feat = spec.get("feature_id")
    if feat and not can_access_feature(user, str(feat)):
        return False, f"Votre compte ne dispose pas des droits d'accès au module « {spec['titre']} »."

    return True, ""


def get_accessible_modules_for_user(user: Any) -> list[dict[str, Any]]:
    """Retourne la liste des modules (`MODULE_INTERFACES`) accessibles à l'utilisateur."""
    return [m for m in MODULE_INTERFACES if can_user_access_module(user, m["id"])[0]]


def parse_cli_module_arg(argv: Sequence[str]) -> tuple[bool, Optional[str]]:
    """Analyse les arguments CLI et retourne `(open_hub, module_id)`."""
    open_hub = False
    mod_id: Optional[str] = None
    args = list(argv or [])
    i = 0
    while i < len(args):
        a = args[i].strip()
        low = a.lower()
        if low == "--hub":
            open_hub = True
        elif low == "--pos":
            mod_id = "pos"
        elif low.startswith("--module="):
            cand = low.split("=", 1)[1].strip()
            if cand in VALID_MODULE_IDS:
                mod_id = cand
        elif low == "--module" and i + 1 < len(args):
            cand = args[i + 1].strip().lower()
            if cand in VALID_MODULE_IDS:
                mod_id = cand
            i += 1
        i += 1
    return open_hub, mod_id


class ModuleHubDialogQt(QDialog):
    """Sélecteur visuel d'interfaces (Interface Commune + 7 interfaces dédiées par module)."""

    def __init__(self, parent=None, current_user: Any = None):
        super().__init__(parent)
        self.current_user = current_user
        self.selected_module_id: Optional[str] = None

        self.setWindowTitle("🪟 Sélecteur d'Interfaces — Choisir un module")
        self.setModal(True)
        self.resize(960, 560)
        self._build_ui()
        auto_fit_dialog(self)

    def _build_ui(self):
        from permissions_manager import can_access_feature

        vl = QVBoxLayout(self)
        vl.setSpacing(12)
        vl.setContentsMargins(18, 16, 18, 16)

        hdr = QLabel("<b>Choisissez l'interface à ouvrir</b>")
        hdr.setStyleSheet(f"font-size: 14pt; color: {COLORS['primary']};")
        sub = QLabel(
            "Vous pouvez travailler dans l'interface commune complète ou ouvrir directement "
            "l'interface dédiée d'un seul module (toutes partagent la même base de données)."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #475569; font-size: 9.5pt;")
        vl.addWidget(hdr)
        vl.addWidget(sub)

        grid = QGridLayout()
        grid.setSpacing(12)

        for idx, spec in enumerate(MODULE_INTERFACES):
            pack_ok = is_pack_enabled(str(spec["pack_id"]))
            feat = spec.get("feature_id")
            perm_ok = True if not feat else can_access_feature(self.current_user, str(feat))
            enabled = pack_ok and perm_ok

            card = QFrame()
            card.setStyleSheet(
                f"QFrame {{ background: {'#FFFFFF' if enabled else '#F1F5F9'}; "
                f"border: 1.5px solid {spec['couleur'] if enabled else '#CBD5E1'}; border-radius: 10px; }}"
            )
            cv = QVBoxLayout(card)
            cv.setContentsMargins(12, 10, 12, 10)
            cv.setSpacing(6)

            lbl_t = QLabel(f"{spec['icone']}  <b>{spec['titre']}</b>")
            lbl_t.setWordWrap(True)
            lbl_t.setStyleSheet(f"font-size: 10.5pt; color: {spec['couleur'] if enabled else '#94A3B8'}; border: none;")
            lbl_d = QLabel(str(spec["description"]))
            lbl_d.setWordWrap(True)
            lbl_d.setStyleSheet("font-size: 8.5pt; color: #475569; border: none;")
            cv.addWidget(lbl_t)
            cv.addWidget(lbl_d, 1)

            btn = QPushButton("Ouvrir cette interface" if enabled else "🔒 Pack / Droit inactif")
            btn.setEnabled(enabled)
            btn.setMinimumHeight(34)
            btn.setStyleSheet(btn_style(str(spec["couleur"]) if enabled else "#94A3B8"))
            btn.clicked.connect(lambda _=False, mid=str(spec["id"]): self._pick(mid))
            cv.addWidget(btn)

            grid.addWidget(card, idx // 2, idx % 2)

        vl.addLayout(grid, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        b_c = QPushButton("Annuler")
        b_c.setStyleSheet(btn_style("#64748B"))
        b_c.clicked.connect(self.reject)
        foot.addWidget(b_c)
        vl.addLayout(foot)

    def _pick(self, mod_id: str):
        self.selected_module_id = mod_id
        self.accept()


class _EmbeddedActionHubWidget(QWidget):
    """Vue centrale dédiée pour les modules multi-écrans (Paie & RH, Trésorerie & Loyers) avec KPIs en direct."""

    def __init__(
        self,
        parent,
        titre: str,
        sous_titre: str,
        actions: list[tuple[str, str, str, Callable[[], None]]],
        kpis: Optional[list[tuple[str, str, str]]] = None,
    ):
        super().__init__(parent)
        vl = QVBoxLayout(self)
        vl.setContentsMargins(24, 20, 24, 20)
        vl.setSpacing(14)

        lbl_h = QLabel(f"<b>{titre}</b>")
        lbl_h.setStyleSheet(f"font-size: 16pt; color: {COLORS['primary']};")
        lbl_s = QLabel(sous_titre)
        lbl_s.setStyleSheet("color: #475569; font-size: 10pt;")
        lbl_s.setWordWrap(True)
        vl.addWidget(lbl_h)
        vl.addWidget(lbl_s)

        if kpis:
            kl = QHBoxLayout()
            for k_lbl, k_val, k_col in kpis:
                card_k, _, _ = make_kpi_card(k_lbl, k_val, k_col)
                kl.addWidget(card_k, 1)
            vl.addLayout(kl)

        grid = QGridLayout()
        grid.setSpacing(14)
        for idx, (label, desc, color, cb) in enumerate(actions):
            card = QFrame()
            card.setStyleSheet(f"QFrame {{ background: #FFFFFF; border: 1.5px solid {color}; border-radius: 12px; }}")
            cv = QVBoxLayout(card)
            cv.setContentsMargins(16, 14, 16, 14)
            cv.setSpacing(8)
            lt = QLabel(f"<b>{label}</b>")
            lt.setStyleSheet(f"font-size: 11.5pt; color: {color}; border: none;")
            ld = QLabel(desc)
            ld.setWordWrap(True)
            ld.setStyleSheet("font-size: 9pt; color: #475569; border: none;")
            b = QPushButton("Ouvrir")
            b.setMinimumHeight(40)
            b.setStyleSheet(btn_style(color))
            b.clicked.connect(cb)
            cv.addWidget(lt)
            cv.addWidget(ld, 1)
            cv.addWidget(b)
            grid.addWidget(card, idx // 2, idx % 2)
        vl.addLayout(grid, 1)


class ModuleShellWindowQt(QMainWindow):
    """Fenêtre principale autonome dédiée à un seul module métier (Commercial, POS, Comptabilité, Recouvrement, Paie, Trésorerie)."""

    def __init__(
        self,
        module_id: str,
        db_manager: Any,
        current_user: Any = None,
        societe_id: Optional[int] = None,
        on_switch_module: Optional[Callable[[str], None]] = None,
    ):
        super().__init__()
        self.module_id = (module_id or "commercial").strip().lower()
        self.db_manager = db_manager
        self.current_user = current_user
        self.societe_id = societe_id
        self.on_switch_module = on_switch_module
        self._societes: list[tuple[int, str, str]] = []
        self._embedded_widget: Optional[QWidget] = None

        spec = get_module_spec(self.module_id) or MODULE_INTERFACES[0]
        self._spec = spec
        from constants import APP_NAME
        self.setWindowTitle(f"{spec['icone']} {spec['titre']} — {APP_NAME}")
        self.resize(1380, 860)

        self._build_menu_bar()
        self._build_shell()
        self._build_status_bar()
        self._load_societes()
        self._mount_module_view()

    def _build_menu_bar(self):
        mb = self.menuBar()
        mb.clear()
        mb.setNativeMenuBar(False)

        def _act(label: str, slot: Callable[[], Any], shortcut: str = "") -> QAction:
            a = QAction(label.replace("&", "&&"), self)
            if shortcut:
                a.setShortcut(shortcut)
            a.triggered.connect(slot)
            return a

        # ── 1. Fichier (commun à toutes les apps dédiées) ────────────────────
        m_f = mb.addMenu("Fichier")
        sm_soc = m_f.addMenu("🏢 Dossiers / Sociétés")
        sm_soc.addAction(_act("Gérer / Créer une société…", self._open_societes_manager))
        sm_soc.addAction(_act("Rafraîchir la liste des sociétés", self._reload_societes_and_view))

        sm_bk = m_f.addMenu("💾 Sauvegarde & Restauration")
        sm_bk.addAction(_act("Sauvegarder société (.gdbackup)…", self._backup_societe))
        sm_bk.addAction(_act("Restaurer société (.gdbackup)…", self._restore_societe))

        m_f.addSeparator()
        sm_if = m_f.addMenu("🪟 Interfaces & Modules")
        sm_if.addAction(_act("Sélecteur d'interfaces (Hub)…", self._open_hub))
        sm_if.addSeparator()
        for spec in MODULE_INTERFACES:
            mid_s = str(spec["id"])
            if mid_s in ("complet", "fiscalite") and self.on_switch_module is None:
                continue
            sm_if.addAction(_act(f"{spec['icone']} {spec['titre']}", lambda m=mid_s: self._switch_to(m)))
        sm_if.addSeparator()
        sm_if.addAction(_act("🔗 Créer raccourcis Bureau par module…", self._create_desktop_shortcuts))

        m_f.addSeparator()
        m_f.addAction(_act("🚪 Quitter cette fenêtre", self.close, "Ctrl+Q"))

        # ── 2. Menus métier normalisés façon Sage 100 (Structure · Traitement · État) ──
        mid = self.module_id
        if mid == "commercial":
            m_str = mb.addMenu("Structure")
            sm_art = m_str.addMenu("📦 Articles & Stocks")
            sm_art.addAction(_act("📦 Catalogue Articles & Stocks", lambda: self._set_embedded_tab(3)))
            sm_art.addSeparator()
            sm_art.addAction(_act("➕ Nouvel Article…", lambda: self._call_embedded("_add_article")))
            sm_art.addAction(_act("🏷️ Familles & Sous-Familles…", lambda: self._call_embedded("_manage_familles")))
            sm_art.addAction(_act("🏢 Dépôts, Magasins & Caisses…", lambda: self._call_embedded("_manage_depots")))
            sm_art.addAction(_act("➕ Nouveau Dépôt / Magasin…", lambda: self._call_embedded("_add_depot")))

            sm_tp = m_str.addMenu("🏷️ Tarifs & Promotions")
            sm_tp.addAction(_act("🏷️ Listes de Prix & Promotions", lambda: self._set_embedded_tab(5)))
            sm_tp.addSeparator()
            sm_tp.addAction(_act("➕ Nouvelle Liste de Prix…", lambda: self._call_embedded("_add_liste_prix")))
            sm_tp.addAction(_act("🔥 Nouvelle Promotion…", lambda: self._call_embedded("_add_promotion")))

            sm_t = m_str.addMenu("👥 Tiers (Clients & Fournisseurs)")
            sm_t.addAction(_act("👥 Tous les Tiers…", self._open_tiers))
            sm_t.addAction(_act("🛒 Clients…", lambda: self._open_tiers("client")))
            sm_t.addAction(_act("📥 Fournisseurs…", lambda: self._open_tiers("fournisseur")))

            sm_cm = m_str.addMenu("👔 Commerciaux & Commissions")
            sm_cm.addAction(_act("Vue Commerciaux & Commissions", lambda: self._set_embedded_tab(6)))
            sm_cm.addSeparator()
            sm_cm.addAction(_act("➕ Nouveau Commercial…", lambda: self._call_embedded("_add_commercial")))
            sm_cm.addAction(_act("📐 Nouvelle Règle Commission…", lambda: self._call_embedded("_add_regle_commission")))

            m_str.addSeparator()
            m_str.addAction(_act("🔢 Souches & Préfixes de numérotation…", lambda: self._call_embedded("_manage_souches_numerotation")))
            m_str.addAction(_act("🎨 Modèle de Facture (Logo · RIB · Style)…", lambda: self._call_embedded("_manage_modele_facture")))
            m_str.addAction(_act("💱 Multi-Devises & Frais d'approche Import…", lambda: self._call_embedded("_open_devises_import")))
            m_str.addAction(_act("🎁 Kits & Packs Commerciaux…", lambda: self._call_embedded("_open_kits_packs")))
            m_str.addAction(_act("🔀 Articles Intermédiaires Multi-Sociétés (POS)…", lambda: self._call_embedded("_open_packs_multi_societes")))

            m_trt = mb.addMenu("Traitement")
            sm_v = m_trt.addMenu("🛒 Documents des Ventes")
            sm_v.addAction(_act("Liste des Ventes (Devis · BC · BL · Retours · Factures)", lambda: self._set_embedded_tab(1)))
            sm_v.addSeparator()
            sm_v.addAction(_act("➕ Nouveau document de Vente…", lambda: self._call_embedded("_new_doc", "VENTE")))
            sm_v.addAction(_act("📑 Facturer Multi-BL…", lambda: self._call_embedded("_facturer_multi", "VENTE")))
            sm_v.addAction(_act("💳 Régler document sélectionné…", lambda: self._call_embedded("_regler_doc", "VENTE")))

            sm_a = m_trt.addMenu("📥 Documents des Achats")
            sm_a.addAction(_act("Liste des Achats (Devis · BC · BR · Factures)", lambda: self._set_embedded_tab(2)))
            sm_a.addSeparator()
            sm_a.addAction(_act("➕ Nouveau document d'Achat…", lambda: self._call_embedded("_new_doc", "ACHAT")))
            sm_a.addAction(_act("📑 Facturer Multi-BR…", lambda: self._call_embedded("_facturer_multi", "ACHAT")))
            sm_a.addAction(_act("💳 Régler fournisseur (RS / TEJ)…", lambda: self._call_embedded("_regler_doc", "ACHAT")))

            sm_stk = m_trt.addMenu("🔄 Mouvements & Transferts de Stock")
            sm_stk.addAction(_act("🔄 Transferts entre Magasins", lambda: self._set_embedded_tab(4)))
            sm_stk.addAction(_act("📥 Entrée / Sortie manuelle…", lambda: self._call_embedded("_manual_stock_mvt")))
            sm_stk.addAction(_act("🔄 Transfert direct…", lambda: self._call_embedded("_transfer_stock")))
            sm_stk.addAction(_act("📋 Inventaire Physique…", lambda: self._call_embedded("_inventaire_depot")))
            sm_stk.addSeparator()
            sm_stk.addAction(_act("🏷️ Lots, Séries & Péremptions FEFO…", lambda: self._call_embedded("_open_lots_series")))

            sm_prod = m_trt.addMenu("🏭 Production & Ordres de Fabrication (OF)")
            sm_prod.addAction(_act("🏭 Vue Production, OF & Dérogations", lambda: self._set_embedded_tab(7)))
            sm_prod.addSeparator()
            sm_prod.addAction(_act("🧩 Ajouter composant BOM…", lambda: self._call_embedded("_add_bom_line")))
            sm_prod.addAction(_act("➕ Nouvel Ordre de Fabrication…", lambda: self._call_embedded("_new_of")))
            sm_prod.addAction(_act("✅ Clôturer OF sélectionné…", lambda: self._call_embedded("_close_of")))
            sm_prod.addAction(_act("⚡ Lancer Besoins auto (MRP)", lambda: self._call_embedded("_run_mrp_auto")))

            m_trt.addSeparator()
            m_trt.addAction(_act("💳 Règlements & Échéances", lambda: self._set_embedded_tab(8)))
            m_trt.addAction(_act("🏛️ Remises en Banque (Chèques / Traites)", lambda: self._set_embedded_tab(9)))
            m_trt.addAction(_act("🏦 Caisses & Validation DF", lambda: self._set_embedded_tab(10)))
            m_trt.addSeparator()
            m_trt.addAction(_act("🔁 Abonnements & Facturation récurrente…", lambda: self._call_embedded("_open_abonnements")))
            m_trt.addAction(_act("📧 Envoyer document PDF par E-mail (SMTP)…", lambda: self._call_embedded("_send_doc_email")))
            m_trt.addAction(_act("🍽️ Restauration (Tables, Serveurs, Cuisine & Wi-Fi)…", lambda: self._switch_to("restauration")))
            m_trt.addAction(_act("🔀 Articles Intermédiaires Multi-Sociétés (POS)…", lambda: self._call_embedded("_open_packs_multi_societes")))
            m_trt.addAction(_act("🖥️ Ouvrir la Caisse Tactile (POS)…", lambda: self._switch_to("pos")))

            m_et = mb.addMenu("État")
            m_et.addAction(_act("📊 Tableau de bord & Besoins MRP", lambda: self._set_embedded_tab(0)))
            m_et.addAction(_act("🏆 Statistiques Commerciales & Palmarès (N/N-1)…", lambda: self._call_embedded("_open_stats_commerciales")))
            m_et.addSeparator()
            m_et.addAction(_act("📄 État des Stocks valorisé (PDF)…", lambda: self._call_embedded("_export_stock_pdf")))
            m_et.addAction(_act("📊 Export Excel Commercial (3 feuilles)…", lambda: self._call_embedded("_export_excel")))

        elif mid == "pos":
            m_c = mb.addMenu("Caisse (POS)")
            m_c.addAction(_act("🔄 Synchroniser les tickets hors-ligne", lambda: self._call_embedded("_manual_sync")))
            m_c.addAction(_act("📦 Mettre à jour le catalogue local", lambda: self._call_embedded("_refresh_catalog")))
            m_c.addAction(_act("🧾 Rapport Z du jour", lambda: self._call_embedded("_show_rapport_z")))
            m_c.addSeparator()
            m_c.addAction(_act("🧹 Vider le panier", lambda: self._call_embedded("_clear_panier")))
            m_c.addAction(_act("⛶ Plein écran", lambda: self._call_embedded("_toggle_fullscreen"), "F11"))

            m_p = mb.addMenu("Encaissement")
            m_p.addAction(_act("💵 Encaisser Espèces", lambda: self._call_embedded("_encaisser", "Espèces")))
            m_p.addAction(_act("💳 Encaisser Carte / TPE", lambda: self._call_embedded("_encaisser", "Carte bancaire")))
            m_p.addAction(_act("🏦 Encaisser Chèque", lambda: self._call_embedded("_encaisser", "Chèque")))

            m_b = mb.addMenu("Back-Office")
            m_b.addAction(_act("🛒 Basculer vers Gestion Commerciale", lambda: self._switch_to("commercial")))

        elif mid == "comptabilite":
            m_ec = mb.addMenu("Écritures & Journaux")
            m_ec.addAction(_act("📒 Vue Journaux & Écritures", lambda: self._set_embedded_tab(0)))
            m_ec.addSeparator()
            m_ec.addAction(_act("➕ Saisie OD / Écriture…", lambda: self._call_embedded("_add_od")))
            m_ec.addAction(_act("✏️ Modifier Brouillard sélectionné…", lambda: self._call_embedded("_edit_ecriture_brouillon")))
            m_ec.addAction(_act("✅ Valider écriture sélectionnée", lambda: self._call_embedded("_valider_ecriture")))
            m_ec.addAction(_act("↩️ Extourner écriture sélectionnée", lambda: self._call_embedded("_extourner_ecriture")))
            m_ec.addSeparator()
            m_ec.addAction(_act("🏦 Rapprochement Bancaire (532xxx)…", lambda: self._call_embedded("_open_rapprochement_bancaire")))
            m_ec.addAction(_act("🔁 Modèles d'Écritures & Abonnements…", lambda: self._call_embedded("_open_modeles_ecritures")))
            m_ec.addSeparator()
            m_ec.addAction(_act("🔄 Resynchroniser tout l'exercice", lambda: self._call_embedded("_sync_exercice", True)))
            m_ec.addAction(_act("🔒 Clôturer Exercice & À-Nouveaux N+1", lambda: self._call_embedded("_cloturer_exercice")))

            m_et = mb.addMenu("États & Livres SCE")
            m_et.addAction(_act("📖 Grand Livre & Lettrage", lambda: self._set_embedded_tab(1)))
            m_et.addAction(_act("⚖️ Balance Générale 6 colonnes", lambda: self._set_embedded_tab(2)))
            m_et.addAction(_act("⏳ Balance Âgée Comptable (411 / 401)…", lambda: self._call_embedded("_open_balance_agee")))
            m_et.addAction(_act("🏛️ Bilan SCE (Actif / Passif NCT 01)", lambda: self._set_embedded_tab(3)))
            m_et.addAction(_act("💧 Tableau des Flux de Trésorerie (NCT 01)…", lambda: self._call_embedded("_open_flux_tresorerie")))
            m_et.addAction(_act("🎯 Prévisionnel de Trésorerie (30/60/90 j)…", self._open_tresorerie_previsionnelle))
            m_et.addAction(_act("📊 Comptabilité Analytique & Budgets…", lambda: self._call_embedded("_open_analytique")))
            m_et.addAction(_act("🗂️ Plan Comptable SCE", lambda: self._set_embedded_tab(4)))
            m_et.addSeparator()
            m_et.addAction(_act("📑 État de Résultat & Immobilisations…", self._open_etat_resultat))

            m_ex = mb.addMenu("Exports Officiels")
            m_ex.addAction(_act("📄 Journal Général PDF…", lambda: self._call_embedded("_export_journal_pdf")))
            m_ex.addAction(_act("📄 Grand Livre PDF…", lambda: self._call_embedded("_export_gl_pdf")))
            m_ex.addAction(_act("📄 Balance 6 colonnes PDF…", lambda: self._call_embedded("_export_balance_pdf")))
            m_ex.addAction(_act("📄 Bilan SCE PDF…", lambda: self._call_embedded("_export_bilan_pdf")))
            m_ex.addSeparator()
            m_ex.addAction(_act("📊 Export Excel SCE (4 feuilles)…", lambda: self._call_embedded("_export_excel")))

        elif mid == "recouvrement":
            m_rc = mb.addMenu("Recouvrement & Contentieux")
            m_rc.addAction(_act("💳 Moyens de paiement (Chèques · Traites)…", self._open_cheques))
            m_rc.addAction(_act("🔄 Rafraîchir les dossiers", self._mount_module_view))

        elif mid == "paie":
            m_pa = mb.addMenu("Paie & Salaires")
            m_pa.addAction(_act("💼 Journal de Paie Mensuelle…", self._open_paie_mensuelle))
            m_pa.addAction(_act("📊 Conventions & Grilles Salaires…", self._open_grilles))
            m_pa.addSeparator()
            m_pa.addAction(_act("💳 Avances & Prêts au Personnel…", lambda: self._open_paie_rh_avance(0)))
            m_pa.addAction(_act("🏦 Virement Masse Salaires & OD Paie SCE…", lambda: self._open_paie_rh_avance(2)))
            m_cn = mb.addMenu("CNSS & RH")
            m_cn.addAction(_act("📋 Déclaration Trimestrielle CNSS (DS/CD)…", self._open_cnss_trim))
            m_cn.addAction(_act("🏖️ Congés & Absences…", self._open_conges))
            m_cn.addSeparator()
            m_cn.addAction(_act("📄 Solde de Tout Compte (STC) & Attestations PDF…", lambda: self._open_paie_rh_avance(1)))
            m_cn.addAction(_act("📑 Contrats RH (CDI/CDD/SIVP/Karama) & Alertes…", lambda: self._open_paie_rh_avance(3)))

        elif mid == "tresorerie":
            m_tr = mb.addMenu("Paiements")
            m_tr.addAction(_act("💳 Moyens de paiement (Chèques · Traites · Virements)…", self._open_cheques))
            m_tr.addAction(_act("⚖️ Règlement Groupé Fournisseurs (RS/TEJ)…", self._open_reglement_groupe))
            m_tr.addSeparator()
            m_tr.addAction(_act("🎯 Prévisionnel de Trésorerie (Cash-Flow 30/60/90 j)…", self._open_tresorerie_previsionnelle))
            m_lo = mb.addMenu("Locations & Loyers")
            m_lo.addAction(_act("🏠 Contrats de Location…", self._open_contrats_loyer))
            m_lo.addAction(_act("📅 Échéancier & Règlements des Loyers…", self._open_echeancier_loyer))

        # ── 3. Tiers (commun avec sous-menus filtrés) ────────────────────────
        m_t = mb.addMenu("Tiers")
        m_t.addAction(_act("👥 Tous les Tiers…", self._open_tiers))
        m_t.addSeparator()
        m_t.addAction(_act("🛒 Clients…", lambda: self._open_tiers("client")))
        m_t.addAction(_act("📥 Fournisseurs…", lambda: self._open_tiers("fournisseur")))
        m_t.addAction(_act("💼 Salariés…", lambda: self._open_tiers("salarie")))
        m_t.addAction(_act("🏠 Bailleurs / Locataires…", lambda: self._open_tiers("bailleur")))

        # ── 4. Administration & Aide ─────────────────────────────────────────
        m_o = mb.addMenu("Administration")
        if mid == "commercial":
            sm_cm = m_o.addMenu("👔 Commerciaux & Commissions")
            sm_cm.addAction(_act("Vue Commerciaux & Commissions", lambda: self._set_embedded_tab(6)))
            sm_cm.addSeparator()
            sm_cm.addAction(_act("➕ Nouveau Commercial…", lambda: self._call_embedded("_add_commercial")))
            sm_cm.addAction(_act("📐 Nouvelle Règle Commission…", lambda: self._call_embedded("_add_regle_commission")))
            m_o.addAction(_act("🔢 Souches & Préfixes de numérotation…", lambda: self._call_embedded("_manage_souches_numerotation")))
            m_o.addAction(_act("🎨 Modèle de Facture (Logo · RIB · Style)…", lambda: self._call_embedded("_manage_modele_facture")))
            m_o.addSeparator()
        m_o.addAction(_act("📦 Packs & Modules activables…", self._open_packs))
        m_o.addAction(_act("⚙️ Paramètres généraux…", self._open_settings))
        m_o.addSeparator()
        m_o.addAction(_act("🔄 Rafraîchir la vue", self._mount_module_view, "F5"))
        m_o.addAction(_act("⚡ Sélecteur rapide de module…", self._open_hub, "Ctrl+K"))

        m_h = mb.addMenu("Aide")
        m_h.addAction(_act("ℹ️ À propos de cette interface", self._show_about_module))

    def _set_embedded_tab(self, idx: int):
        w = self._embedded_widget
        tabs = getattr(w, "_tabs", None) if w is not None else None
        if tabs is not None and 0 <= idx < tabs.count():
            tabs.setCurrentIndex(idx)

    def _call_embedded(self, method_name: str, *args: Any):
        w = self._embedded_widget
        fn = getattr(w, method_name, None) if w is not None else None
        if callable(fn):
            fn(*args)

    def _reload_societes_and_view(self):
        self._load_societes()
        self._mount_module_view()

    def _open_societes_manager(self):
        try:
            from tabs_qt.societes_tab_qt import SocietesTabQt
            dlg = QDialog(self)
            dlg.setWindowTitle("🏢 Gestion des Sociétés / Dossiers")
            dlg.resize(1020, 620)
            vl = QVBoxLayout(dlg)
            vl.addWidget(SocietesTabQt(self.db_manager))
            dlg.exec()
            self._reload_societes_and_view()
        except Exception as e:
            styled_critical(self, "Erreur Sociétés", str(e))

    def _open_settings(self):
        try:
            from settings_qt import SettingsDialog
            dlg = SettingsDialog(self, self.db_manager)
            dlg.exec()
        except Exception as e:
            styled_critical(self, "Erreur Paramètres", str(e))

    def _show_about_module(self):
        styled_info(
            self,
            f"{self._spec['icone']} {self._spec['titre']}",
            f"{self._spec['description']}\n\n"
            f"Lancement direct sur un poste dédié :\n"
            f"  python startup_fix_qt.py --module {self.module_id}",
        )

    def _build_status_bar(self):
        sb = QStatusBar(self)
        sb.setStyleSheet(
            f"QStatusBar {{ background: {COLORS.get('surface_alt', '#F1F5F9')}; "
            f"border-top: 1px solid {COLORS.get('border', '#CBD5E1')}; "
            f"color: {COLORS.get('text_secondary', '#475569')}; font-size: 8.8pt; padding: 2px 6px; }}"
        )
        self.setStatusBar(sb)
        self._st_left = QLabel("")
        self._st_right = QLabel("")
        sb.addWidget(self._st_left, 1)
        sb.addPermanentWidget(self._st_right)

    def _update_status_bar(self):
        if not hasattr(self, "_st_left"):
            return
        _sid, soc_nom, soc_mf = self._current_soc_info()
        user_lbl = str(getattr(self.current_user, "username", None) or getattr(self.current_user, "nom", None) or "Utilisateur")
        role_lbl = "Administrateur" if getattr(self.current_user, "is_admin", False) else "Utilisateur"
        try:
            from permissions_manager import (
                can_authorize_modif_bc_production,
                can_validate_caisse_direction_financiere,
                can_write_feature,
                is_guest,
            )
            if self.current_user is not None and not getattr(self.current_user, "is_admin", False):
                if is_guest(self.current_user):
                    role_lbl = "Consultation"
                elif can_validate_caisse_direction_financiere(self.current_user):
                    role_lbl = "Direction Financière"
                elif can_authorize_modif_bc_production(self.current_user):
                    role_lbl = "Resp. Production"
                elif can_write_feature(self.current_user, "comptabilite"):
                    role_lbl = "Comptable"
                elif can_write_feature(self.current_user, "commercial"):
                    role_lbl = "Commercial"
        except Exception:
            pass
        self._st_left.setText(
            f"  {self._spec['icone']} {self._spec['titre']}  ·  Dossier : {soc_nom}"
            + (f" (MF : {soc_mf})" if soc_mf else "")
        )
        self._st_right.setText(f"👤 {user_lbl} ({role_lbl})  ·  📅 {date.today().strftime('%d/%m/%Y')}  ")

    def _build_shell(self):
        root = QWidget()
        self.setCentralWidget(root)
        vl = QVBoxLayout(root)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(0)

        # Bandeau supérieur dégradé moderne du module dédié
        self._header_bar = QFrame()
        self._header_bar.setStyleSheet(
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:0, "
            f"stop:0 #0F172A, stop:0.55 {self._spec['couleur']}, stop:1 #1E3A5F); "
            "padding: 6px 12px;"
        )
        hl = QHBoxLayout(self._header_bar)
        hl.setContentsMargins(14, 9, 14, 9)
        hl.setSpacing(10)

        from constants import APP_VERSION
        self._lbl_title = QLabel(f"{self._spec['icone']}  <b>{self._spec['titre']}</b>  <span style='font-size:8.5pt; color:#CBD5E1;'>v{APP_VERSION}</span>")
        self._lbl_title.setStyleSheet("color: white; font-size: 12.5pt; background: transparent;")
        hl.addWidget(self._lbl_title)

        hl.addSpacing(14)
        lbl_soc = QLabel("Dossier :")
        lbl_soc.setStyleSheet("color: #E2E8F0; font-weight: 700; background: transparent;")
        hl.addWidget(lbl_soc)

        self._cb_soc = QComboBox()
        self._cb_soc.setMinimumWidth(250)
        self._cb_soc.setStyleSheet("background: white; color: #0F172A; padding: 5px 10px; border-radius: 7px; font-weight: 600;")
        self._cb_soc.currentIndexChanged.connect(self._on_societe_changed)
        hl.addWidget(self._cb_soc)

        hl.addStretch()

        # Zone de boutons contextuels propres au module actif
        self._ctx_bar = QHBoxLayout()
        self._ctx_bar.setSpacing(8)
        hl.addLayout(self._ctx_bar)

        for lbl_b, cb_b, bg_b in (
            ("👥 Tiers", self._open_tiers, "rgba(255,255,255,0.18)"),
            ("💾 Sauvegarde", self._backup_societe, "rgba(255,255,255,0.18)"),
            ("🪟 Interfaces", self._open_hub, "rgba(255,255,255,0.24)"),
        ):
            bt = QPushButton(lbl_b)
            bt.setStyleSheet(f"background: {bg_b}; color: white; font-weight: 700; padding: 6px 12px; border-radius: 6px; border: none;")
            bt.clicked.connect(cb_b)
            hl.addWidget(bt)

        if self.on_switch_module is not None:
            btn_common = QPushButton("🏢 Interface Commune")
            btn_common.setStyleSheet("background: #0F172A; color: white; font-weight: 700; padding: 6px 12px; border-radius: 6px; border: none;")
            btn_common.clicked.connect(lambda: self._switch_to("complet"))
            hl.addWidget(btn_common)

        vl.addWidget(self._header_bar)

        self._host = QWidget()
        self._host_layout = QVBoxLayout(self._host)
        self._host_layout.setContentsMargins(0, 0, 0, 0)
        vl.addWidget(self._host, 1)

    def _load_societes(self):
        self._societes.clear()
        self._cb_soc.blockSignals(True)
        self._cb_soc.clear()
        if self.db_manager is not None:
            session = None
            try:
                session = self.db_manager.get_session()
                if session is not None:
                    from models import Societe
                    rows: list[Any] = session.query(Societe).filter_by(is_active=True).order_by(Societe.raison_sociale).all()
                    for soc in rows:
                        sid = int(soc.id)
                        nom = str(soc.raison_sociale or f"Société #{sid}")
                        mf = str(soc.identifiant_fiscal or "")
                        self._societes.append((sid, nom, mf))
                        self._cb_soc.addItem(f"{nom} ({mf})" if mf else nom, userData=sid)
            except Exception as e:
                logger.warning(f"ModuleShellWindowQt._load_societes (mode hors-ligne ?): {e}")
            finally:
                if session is not None:
                    try:
                        session.close()
                    except Exception:
                        pass

        if not self._societes and self.societe_id is not None:
            self._societes.append((self.societe_id, f"Société #{self.societe_id} (Hors-Ligne)", ""))
            self._cb_soc.addItem(f"Société #{self.societe_id} (Hors-Ligne)", userData=self.societe_id)

        if self.societe_id is not None:
            idx = self._cb_soc.findData(self.societe_id)
            if idx >= 0:
                self._cb_soc.setCurrentIndex(idx)
        elif self._societes:
            self.societe_id = self._societes[0][0]
            self._cb_soc.setCurrentIndex(0)
        self._cb_soc.blockSignals(False)

    def _current_soc_info(self) -> tuple[Optional[int], str, str]:
        sid = self._cb_soc.currentData()
        if sid is None:
            return self.societe_id, "Société", ""
        for s_id, nom, mf in self._societes:
            if s_id == int(sid):
                return s_id, nom, mf
        return int(sid), "Société", ""

    @Slot()
    def _on_societe_changed(self):
        sid = self._cb_soc.currentData()
        if sid is not None:
            self.societe_id = int(sid)
            self._mount_module_view()

    def _clear_host(self):
        while self._host_layout.count():
            it = self._host_layout.takeAt(0)
            if it is not None and (w := it.widget()) is not None:
                if hasattr(w, "_sync_timer"):
                    try:
                        w._sync_timer.stop()  # type: ignore[attr-defined]
                    except Exception:
                        pass
                w.setParent(None)
                w.deleteLater()
        self._embedded_widget = None

    def _embed_dialog_as_view(self, dlg: QDialog):
        """Transforme un QDialog métier en vue intégrée plein cadre et masque son bouton Fermer redondant."""
        dlg.setWindowFlags(Qt.WindowType.Widget)
        dlg.setModal(False)
        for btn in dlg.findChildren(QPushButton):
            txt = btn.text().strip().lower()
            if txt in ("fermer", "✖ fermer", "quitter"):
                btn.setVisible(False)
        self._host_layout.addWidget(dlg)
        dlg.show()
        self._embedded_widget = dlg

    def _rebuild_context_actions(self):
        while self._ctx_bar.count():
            it = self._ctx_bar.takeAt(0)
            if it is not None and (w := it.widget()) is not None:
                w.deleteLater()
        ctx_map: dict[str, list[tuple[str, Callable[[], None]]]] = {
            "commercial": [
                ("🖥️ Caisse Tactile", lambda: self._switch_to("pos")),
                ("🍽️ Restauration", lambda: self._switch_to("restauration")),
                ("🏆 Palmarès", lambda: self._call_embedded("_open_stats_commerciales")),
                ("📚 Compta SCE", lambda: self._switch_to("comptabilite")),
            ],
            "pos": [
                ("🛒 Commercial", lambda: self._switch_to("commercial")),
                ("🍽️ Restauration", lambda: self._switch_to("restauration")),
                ("🧾 Rapport Z", lambda: self._call_embedded("_show_rapport_z")),
            ],
            "restauration": [
                ("🖥️ Caisse Tactile POS", lambda: self._switch_to("pos")),
                ("🛒 Gestion Commerciale", lambda: self._switch_to("commercial")),
            ],
            "comptabilite": [
                ("➕ Saisie OD", lambda: self._call_embedded("_add_od")),
                ("🏦 Rapprochement", lambda: self._call_embedded("_open_rapprochement_bancaire")),
                ("⏳ Balance Âgée", lambda: self._call_embedded("_open_balance_agee")),
                ("📑 Résultat & Immos", self._open_etat_resultat),
            ],
            "paie": [
                ("💼 Paie Mensuelle", self._open_paie_mensuelle),
                ("💳 Avances & Prêts", lambda: self._open_paie_rh_avance(0)),
                ("📄 STC & Attestations", lambda: self._open_paie_rh_avance(1)),
                ("📋 CNSS Trimestrielle", self._open_cnss_trim),
            ],
            "recouvrement": [
                ("💳 Moyens de paiement", self._open_cheques),
                ("🛒 Commercial", lambda: self._switch_to("commercial")),
            ],
            "tresorerie": [
                ("💳 Moyens de paiement", self._open_cheques),
                ("🎯 Cash-Flow 30/60/90 j", self._open_tresorerie_previsionnelle),
                ("📅 Échéancier Loyers", self._open_echeancier_loyer),
            ],
        }
        for lbl_c, cb_c in ctx_map.get(self.module_id, []):
            b = QPushButton(lbl_c)
            b.setStyleSheet("background: rgba(15,23,42,0.35); color: white; font-weight: 700; padding: 6px 12px; border-radius: 6px; border: none;")
            b.clicked.connect(cb_c)
            self._ctx_bar.addWidget(b)

    def _fetch_paie_kpis(self, soc_id: Optional[int]) -> list[tuple[str, str, str]]:
        nb_sal = nb_paies = nb_cong = 0
        if soc_id and self.db_manager:
            session = None
            try:
                session = self.db_manager.get_session()
                if session:
                    from models import CongeAbsence, PaieMensuelle, Tiers
                    nb_sal = session.query(Tiers.id).filter_by(type_tiers="Salarié").count()
                    nb_paies = session.query(PaieMensuelle.id).filter_by(societe_id=soc_id, annee=date.today().year).count()
                    nb_cong = session.query(CongeAbsence.id).filter_by(societe_id=soc_id).count()
            except Exception:
                pass
            finally:
                if session:
                    session.close()
        return [
            ("👥 Salariés enregistrés", str(nb_sal), "#059669"),
            (f"💼 Bulletins {date.today().year}", str(nb_paies), "#0284C7"),
            ("🏖️ Congés & Absences", str(nb_cong), "#D97706"),
        ]

    def _fetch_treso_kpis(self, soc_id: Optional[int]) -> list[tuple[str, str, str]]:
        nb_ctr = nb_ech_imp = 0
        if soc_id and self.db_manager:
            session = None
            try:
                session = self.db_manager.get_session()
                if session:
                    from models import ContratLocation, EcheanceLoyer
                    nb_ctr = session.query(ContratLocation.id).filter_by(societe_id=soc_id).count()
                    nb_ech_imp = session.query(EcheanceLoyer.id).filter(
                        EcheanceLoyer.societe_id == soc_id,
                        EcheanceLoyer.statut.notin_(("Payé", "Paye", "Encaissé", "Encaisse")),
                    ).count()
            except Exception:
                pass
            finally:
                if session:
                    session.close()
        return [
            ("🏠 Contrats de Location", str(nb_ctr), "#0D9488"),
            ("📅 Échéances Loyers en cours", str(nb_ech_imp), "#D97706"),
        ]

    def _mount_module_view(self):
        self._clear_host()
        self._header_bar.setStyleSheet(
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:0, "
            f"stop:0 #0F172A, stop:0.55 {self._spec['couleur']}, stop:1 #1E3A5F); "
            "padding: 6px 12px;"
        )
        self._lbl_title.setText(f"{self._spec['icone']}  <b>{self._spec['titre']}</b>")
        self._rebuild_context_actions()
        self._update_status_bar()
        soc_id, soc_nom, soc_mf = self._current_soc_info()
        if soc_id is None and self.module_id != "pos":
            lbl = QLabel("Créez ou sélectionnez une société pour utiliser ce module.")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._host_layout.addWidget(lbl)
            return

        mid = self.module_id
        # Vérification d'activation du module sur la fiche dossier (Societe.modules_actifs_json)
        if soc_id is not None and self._spec.get("pack_id") and self._spec["pack_id"] != PACK_SOCLE:
            s_chk = self.db_manager.get_session() if self.db_manager else None
            if s_chk is not None:
                try:
                    from models import Societe
                    soc_obj = s_chk.get(Societe, soc_id)
                    if soc_obj is not None and not is_pack_enabled_for_societe(str(self._spec["pack_id"]), soc_obj):
                        lbl_off = QLabel(
                            f"🔒 Le module « {self._spec['titre']} » n'est pas activé pour le dossier « {soc_nom} ».\n\n"
                            "Ouvrez la Fiche Dossier → onglet « 🧩 Modules du dossier » pour l'activer."
                        )
                        lbl_off.setAlignment(Qt.AlignmentFlag.AlignCenter)
                        lbl_off.setWordWrap(True)
                        lbl_off.setStyleSheet("font-size: 11pt; color: #64748B; padding: 32px;")
                        self._host_layout.addWidget(lbl_off)
                        return
                finally:
                    s_chk.close()

        try:
            if mid == "commercial":
                from commercial_dialog_qt import CommercialDialogQt
                self._embed_dialog_as_view(CommercialDialogQt(self, self.db_manager, societe_id=soc_id))

            elif mid == "restauration":
                from restauration_dialog_qt import RestaurationDialogQt
                self._embed_dialog_as_view(
                    RestaurationDialogQt(
                        self, self.db_manager, societe_id=soc_id or 1,
                        societe_nom=soc_nom, societe_mf=soc_mf,
                    )
                )

            elif mid == "pos":
                from pos_caisse_dialog_qt import PosCaisseDialogQt
                caissier = str(getattr(self.current_user, "username", None) or getattr(self.current_user, "nom", None) or "Caissier")
                self._embed_dialog_as_view(
                    PosCaisseDialogQt(
                        self, self.db_manager, societe_id=soc_id or 1,
                        societe_nom=soc_nom, societe_mf=soc_mf, caissier=caissier,
                    )
                )

            elif mid == "comptabilite":
                from comptabilite_dialog_qt import ComptabiliteDialogQt
                self._embed_dialog_as_view(ComptabiliteDialogQt(self, self.db_manager, societe_id=soc_id))

            elif mid == "recouvrement":
                from recouvrement_dialog_qt import RecouvrementDialogQt
                self._embed_dialog_as_view(RecouvrementDialogQt(self, self.db_manager, societe_id=soc_id))

            elif mid == "paie":
                w = _EmbeddedActionHubWidget(
                    self,
                    "💼 Espace dédié Paie, CNSS & Ressources Humaines",
                    f"Société active : {soc_nom} — Accès direct à tous les écrans Paie, CNSS & RH.",
                    [
                        ("💼 Journal de Paie Mensuelle", "Calcul IRPP / CSS / CNSS, bulletins de paie PDF et récapitulatif mensuel.", "#059669", self._open_paie_mensuelle),
                        ("📋 Déclaration Trimestrielle CNSS", "Génération DS / CD trimestrielle CNSS et exports officiels.", "#0284C7", self._open_cnss_trim),
                        ("🏖️ Congés & Absences", "Suivi des soldes de congés payés, autorisations et absences.", "#D97706", self._open_conges),
                        ("📊 Conventions & Grilles Salaires", "Paramétrage des grilles salariales, échelons et barèmes de primes.", "#4F46E5", self._open_grilles),
                    ],
                    kpis=self._fetch_paie_kpis(soc_id),
                )
                self._host_layout.addWidget(w)
                self._embedded_widget = w

            elif mid == "tresorerie":
                w = _EmbeddedActionHubWidget(
                    self,
                    "💳 Espace dédié Trésorerie, Moyens de Paiement & Loyers",
                    f"Société active : {soc_nom} — Impression Chèques/Traites/Virements et Gestion des Loyers.",
                    [
                        ("💳 Moyens de Paiement (Chèques · Traites · Virements)", "Impression chèques calibrés, traites IORT, ordres de virement et reçus espèces.", "#D97706", self._open_cheques),
                        ("🏠 Contrats de Location (Charges & Produits)", "Gestion des baux commerciaux, indexations et retenues à la source loyers.", "#0D9488", self._open_contrats_loyer),
                        ("📅 Échéancier & Règlements des Loyers", "Suivi mensuel des loyers dus/encaissés et génération des quittances.", "#2563EB", self._open_echeancier_loyer),
                        ("⚖️ Règlement Groupé Fournisseurs (RS / TEJ)", "Régler plusieurs factures en 1 opération avec certificat RS automatique.", "#7C3AED", self._open_reglement_groupe),
                    ],
                    kpis=self._fetch_treso_kpis(soc_id),
                )
                self._host_layout.addWidget(w)
                self._embedded_widget = w
        except Exception as e:
            logger.error(f"ModuleShellWindowQt._mount_module_view({mid}): {e}", exc_info=True)
            lbl_err = QLabel(f"Impossible de charger le module {mid} :\n{e}")
            lbl_err.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._host_layout.addWidget(lbl_err)

    def _backup_societe(self):
        if not self.societe_id or not self.db_manager:
            styled_warning(self, "Société requise", "Sélectionnez une société avant de sauvegarder.")
            return
        _sid, soc_nom, _mf = self._current_soc_info()
        out_path, _ = QFileDialog.getSaveFileName(self, "Sauvegarder la société", f"{soc_nom.replace(' ', '_')}.gdbackup", "Sauvegarde (*.gdbackup)")
        if not out_path:
            return
        try:
            from societe_backup_manager import export_societe_complete
            export_societe_complete(self.db_manager, self.societe_id, out_path)
            styled_info(self, "Sauvegarde réussie ✅", f"Archive créée :\n{out_path}")
        except Exception as e:
            styled_critical(self, "Erreur sauvegarde", str(e))

    def _restore_societe(self):
        try:
            from settings_qt import SettingsDialog
            dlg = SettingsDialog(self, self.db_manager)
            dlg._restore_societe()
            self._load_societes()
            self._mount_module_view()
        except Exception as e:
            styled_critical(self, "Erreur restauration", str(e))

    def _open_packs(self):
        try:
            from packs_dialog_qt import PacksManagerDialogQt
            is_adm = bool(getattr(self.current_user, "is_admin", False)) if self.current_user else True
            dlg = PacksManagerDialogQt(self, is_admin=is_adm)
            dlg.exec()
        except Exception as e:
            styled_critical(self, "Erreur Packs", str(e))

    def _open_etat_resultat(self):
        try:
            from etat_resultat_dialog_qt import EtatResultatDialogQt
            dlg = EtatResultatDialogQt(self, self.db_manager, societe_id=self.societe_id)
            dlg.exec()
        except Exception as e:
            styled_critical(self, "Erreur État de résultat", str(e))

    def _open_reglement_groupe(self):
        if self.societe_id is None or not self.db_manager:
            styled_warning(self, "Société requise", "Sélectionnez une société.")
            return
        try:
            from models import FactureAchat
            from reglement_groupe_dialog_qt import ReglementGroupeDialogQt

            ids: list[int] = []
            session = self.db_manager.get_session()
            if session:
                try:
                    fas: list[Any] = (
                        session.query(FactureAchat)
                        .filter_by(societe_id=self.societe_id)
                        .all()
                    )
                    ids = [
                        int(f.id)
                        for f in fas
                        if float(f.total_ttc or 0.0) - float(f.montant_paye or 0.0) > 0.005
                    ]
                finally:
                    session.close()
            if not ids:
                styled_info(self, "Aucune facture impayée", "Toutes les factures d'achat de cette société sont déjà réglées.")
                return
            dlg = ReglementGroupeDialogQt(self, self.db_manager, sens="achat", facture_ids=ids)
            dlg.exec()
        except Exception as e:
            styled_critical(self, "Erreur Règlement groupé", str(e))

    def _open_tiers(self, type_filter: str = ""):
        try:
            from models import TypeTiers
            from tiers_dialogs_qt import TiersSearchDialogQt
            t_map = {
                "client": TypeTiers.CLIENT,
                "fournisseur": TypeTiers.FOURNISSEUR,
                "salarie": TypeTiers.SALARIE,
                "bailleur": TypeTiers.BAILLEUR,
            }
            tt = t_map.get((type_filter or "").strip().lower()) if isinstance(type_filter, str) else None
            dlg = TiersSearchDialogQt(self, self.db_manager, type_tiers=tt, societe_id=self.societe_id, mode="manage")
            dlg.exec()
        except Exception as e:
            styled_critical(self, "Erreur Tiers", str(e))

    def _open_paie_mensuelle(self):
        if self.societe_id is None or not self.db_manager:
            styled_warning(self, "Société requise", "Sélectionnez une société.")
            return
        try:
            from models import DeclarationMensuelle, StatutDeclaration
            from paie_dialog_qt import PaieDialogQt

            decl_id: Optional[int] = None
            session = self.db_manager.get_session()
            if session:
                try:
                    today = date.today()
                    decl: Any = (
                        session.query(DeclarationMensuelle)
                        .filter_by(societe_id=self.societe_id, annee=today.year, mois=today.month)
                        .first()
                    )
                    if decl is None:
                        decl = DeclarationMensuelle(
                            societe_id=self.societe_id, annee=today.year, mois=today.month,
                            statut=StatutDeclaration.BROUILLON,
                        )
                        session.add(decl)
                        session.commit()
                    decl_id = int(decl.id)
                finally:
                    session.close()
            if decl_id is None:
                return
            dlg = PaieDialogQt(self, self.db_manager, declaration_id=decl_id)
            dlg.exec()
            self._mount_module_view()
        except Exception as e:
            styled_critical(self, "Erreur Paie", str(e))

    def _open_cnss_trim(self):
        if self.societe_id is None:
            styled_warning(self, "Société requise", "Sélectionnez une société.")
            return
        try:
            from cnss_trimestrielle_dialog_qt import CnssAssistantGenerationDialogQt
            dlg = CnssAssistantGenerationDialogQt(self, self.db_manager, societe_id=self.societe_id)
            dlg.exec()
        except Exception as e:
            styled_critical(self, "Erreur CNSS", str(e))

    def _open_conges(self):
        if self.societe_id is None:
            styled_warning(self, "Société requise", "Sélectionnez une société.")
            return
        try:
            from conges_absences_dialog_qt import CongesAbsencesDialogQt
            dlg = CongesAbsencesDialogQt(self, self.db_manager, societe_id=self.societe_id)
            dlg.exec()
            self._mount_module_view()
        except Exception as e:
            styled_critical(self, "Erreur Congés", str(e))

    def _open_paie_rh_avance(self, tab_idx: int = 0):
        if self.societe_id is None:
            styled_warning(self, "Société requise", "Sélectionnez une société.")
            return
        try:
            from paie_avance_dialogs_qt import PaieRHAvanceDialogQt
            dlg = PaieRHAvanceDialogQt(self, self.db_manager, self.societe_id, initial_tab=tab_idx)
            dlg.exec()
            self._mount_module_view()
        except Exception as e:
            styled_critical(self, "Erreur Paie & RH Avancée", str(e))

    def _open_grilles(self):
        if self.societe_id is None:
            styled_warning(self, "Société requise", "Sélectionnez une société.")
            return
        try:
            from grilles_salaires_dialog_qt import GrillesSalairesDialogQt
            dlg = GrillesSalairesDialogQt(self, self.db_manager, societe_id=self.societe_id)
            dlg.exec()
        except Exception as e:
            styled_critical(self, "Erreur Grilles", str(e))

    def _open_cheques(self):
        try:
            from modules.cheque_printer.ui.cheque_printer_dialog import ChequePrinterDialog
            soc_obj: Any = None
            if self.societe_id is not None and self.db_manager:
                session = self.db_manager.get_session()
                if session:
                    try:
                        from models import Societe
                        soc_obj = session.get(Societe, self.societe_id)
                    finally:
                        session.close()
            dlg = ChequePrinterDialog(self, self.db_manager, societe=soc_obj)
            dlg.exec()
        except Exception as e:
            styled_critical(self, "Erreur Moyens de paiement", str(e))

    def _open_contrats_loyer(self):
        if self.societe_id is None:
            styled_warning(self, "Société requise", "Sélectionnez une société.")
            return
        try:
            from contrats_location_dialog_qt import ContratsLocationDialogQt, safe_db_session
            dlg = ContratsLocationDialogQt(self, lambda: safe_db_session(self.db_manager), self.societe_id)
            dlg.exec()
            self._mount_module_view()
        except Exception as e:
            styled_critical(self, "Erreur Contrats", str(e))

    def _open_echeancier_loyer(self):
        if self.societe_id is None:
            styled_warning(self, "Société requise", "Sélectionnez une société.")
            return
        try:
            from contrats_location_dialog_qt import EcheancierLoyersDialogQt, safe_db_session
            today = date.today()
            dlg = EcheancierLoyersDialogQt(
                self, lambda: safe_db_session(self.db_manager), self.societe_id,
                annee=today.year, mois=today.month,
            )
            dlg.exec()
            self._mount_module_view()
        except Exception as e:
            styled_critical(self, "Erreur Échéancier", str(e))

    def _open_tresorerie_previsionnelle(self):
        soc_id, soc_nom, _mf = self._current_soc_info()
        if soc_id is None:
            styled_warning(self, "Société requise", "Sélectionnez une société.")
            return
        try:
            from tresorerie_previsionnelle_dialog_qt import TresoreriePrevisionnelleDialogQt
            dlg = TresoreriePrevisionnelleDialogQt(self, self.db_manager, soc_id, soc_nom)
            dlg.exec()
        except Exception as e:
            styled_critical(self, "Erreur Prévisionnel Trésorerie", str(e))

    def _open_hub(self):
        dlg = ModuleHubDialogQt(self, current_user=self.current_user)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_module_id:
            self._switch_to(dlg.selected_module_id)

    def _create_desktop_shortcuts(self):
        import os
        try:
            from create_module_shortcuts import create_windows_module_shortcuts
            created = create_windows_module_shortcuts()
            styled_info(
                self,
                "Raccourcis Bureau créés ✅",
                f"{len(created)} raccourci(s) métier créé(s) sur votre Bureau :\n"
                + "\n".join(f"• {os.path.basename(p)}" for p in created),
            )
        except Exception as e:
            styled_warning(self, "Création raccourcis impossible", str(e))

    def _switch_to(self, target_module_id: str):
        try:
            from config_manager import set_last_opened_module
            set_last_opened_module(target_module_id, getattr(self.current_user, "username", None))
        except Exception:
            pass
        if target_module_id in ("complet", "fiscalite"):
            if self.on_switch_module is not None:
                self.close()
                self.on_switch_module(target_module_id)
            else:
                styled_info(self, "Interface Commune", "Fermez cette fenêtre pour revenir à l'interface commune.")
            return
        spec = get_module_spec(target_module_id)
        if spec is None:
            return
        self.module_id = target_module_id
        self._spec = spec
        from constants import APP_NAME
        self.setWindowTitle(f"{spec['icone']} {spec['titre']} — {APP_NAME}")
        self._build_menu_bar()
        self._mount_module_view()

    def closeEvent(self, event):
        try:
            from config_manager import set_last_opened_module
            set_last_opened_module(self.module_id, getattr(self.current_user, "username", None))
        except Exception:
            pass
        super().closeEvent(event)
