# -*- coding: utf-8 -*-
"""
modules/cheque_printer/ui/cheque_printer_dialog.py
==================================================
Dialogue intégré d'impression de paiements (Chèques, Traites, Ordres de Virement)
branché sur la base de données unique SQLAlchemy (PostgreSQL / SQLite) de
GestionDeclarations, sur la société active et sur la table partagée `tiers`.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from PySide6.QtCore import QDate
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from modules.cheque_printer import database as db
from modules.cheque_printer import societe_context
from modules.cheque_printer.ui.echelonnement_view import EchelonnementView
from modules.cheque_printer.ui.emission_view import EmissionView
from modules.cheque_printer.ui.historique_view import HistoriqueView
from modules.cheque_printer.ui.modeles_view import ModelesView
from msgbox_qt import styled_info, styled_warning
from theme_qt import COLORS

logger = logging.getLogger(__name__)


def map_mode_to_print_type(mode_text: str) -> Optional[str]:
    """Convertit un libellé de mode de paiement en type imprimable (`cheque`, `traite`, `virement`) ou None."""
    s = (mode_text or "").strip().lower()
    if "chèque" in s or "cheque" in s:
        return "cheque"
    if "traite" in s or "effet" in s or "billet" in s:
        return "traite"
    if "virement" in s:
        return "virement"
    return None


def print_button_label_for_mode(mode_text: str) -> tuple[bool, str]:
    """Retourne `(actif, libellé)` pour le bouton d'impression selon le mode de paiement."""
    ptype = map_mode_to_print_type(mode_text)
    if ptype == "cheque":
        return True, "🖨️ Imprimer Chèque…"
    if ptype == "traite":
        return True, "🖨️ Imprimer Traite…"
    if ptype == "virement":
        return True, "🖨️ Imprimer Ordre de Virement…"
    return False, "🖨️ Impression (Chèque / Traite / Virement uniquement)"


class ChequePrinterDialog(QDialog):
    """Fenêtre modale intégrant tous les onglets d'impression de paiements."""

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager: Any,
        societe: Any = None,
        initial_tab: str = "cheque",
        prefill: Optional[dict[str, Any]] = None,
        read_only: bool = False,
        payment_type_filter: Optional[str] = None,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe = societe
        self.read_only = read_only
        self.payment_type_filter = (
            payment_type_filter if payment_type_filter in ("cheque", "especes", "traite", "virement") else None
        )

        db.set_db_manager(db_manager)
        db.init_db()

        # Résolution automatique du dossier courant si non fourni explicitement
        if societe is None and parent is not None:
            for cand in (parent, parent.window() if hasattr(parent, "window") else None):
                if cand is not None and getattr(cand, "current_societe", None) is not None:
                    societe = cand.current_societe
                    break
        self.societe = societe

        soc_id = getattr(societe, "id", None) if societe is not None else None
        soc_nom = getattr(societe, "raison_sociale", "") if societe is not None else ""
        societe_context.definir(soc_id, soc_nom)

        title_soc = f"{soc_nom} — " if soc_nom else ""
        self.setWindowTitle(f"💳 {title_soc}Impression Chèques, Traites & Virements")
        self.resize(1240, 720)
        self.setMinimumSize(960, 580)
        # Style explicite des boutons pour éviter le texte blanc sur fond blanc
        # lorsque la fenêtre est ouverte comme enfant d'un dialogue (ex. Facture Achat/Vente).
        self.setStyleSheet(
            "QDialog { background: #F8FAFC; color: #0F172A; }"
            "QPushButton {"
            "  background-color: #2563EB; color: #FFFFFF; border: none;"
            "  border-radius: 6px; padding: 6px 14px; font-weight: 600;"
            "}"
            "QPushButton:hover { background-color: #1D4ED8; }"
            "QPushButton:pressed { background-color: #1E40AF; }"
            "QPushButton:disabled { background-color: #E2E8F0; color: #64748B; }"
            "QToolButton {"
            "  background-color: #EFF6FF; color: #1E3A8A; border: 1px solid #BFDBFE;"
            "  border-radius: 4px; padding: 3px 6px;"
            "}"
            "QToolButton:hover { background-color: #DBEAFE; }"
        )

        self._build_ui()
        if prefill and not read_only:
            self.apply_prefill(prefill)
        else:
            self._select_tab_by_key(initial_tab)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # Barre supérieure : société active + import éventuel ancien cheque_printer.db
        top = QHBoxLayout()
        soc_nom = societe_context.courante_nom() or "Toutes les sociétés"
        lbl_hdr = QLabel(f"<b>💳 Moyens de paiement</b>  —  Dossier : <b>{soc_nom}</b>")
        lbl_hdr.setStyleSheet(f"font-size: 11.5pt; color: {COLORS.get('primary_dark', '#1E3A8A')};")
        top.addWidget(lbl_hdr)
        top.addStretch()

        if self.read_only:
            lbl_ro = QLabel("👁️ Mode lecture seule (consultation & export PDF)")
            lbl_ro.setStyleSheet(
                "background:#FFFBEB; color:#B45309; border:1px solid #FCD34D; "
                "border-radius:4px; padding:4px 10px; font-weight:600;"
            )
            top.addWidget(lbl_ro)
        else:
            btn_imp = QPushButton("📥 Importer ancien cheque_printer.db…")
            btn_imp.setToolTip(
                "Importer vos banques, comptes, modèles, échelonnements et historique "
                "depuis un ancien fichier SQLite cheque_printer.db"
            )
            btn_imp.clicked.connect(self._import_legacy_db)
            top.addWidget(btn_imp)

        btn_close = QPushButton("Fermer")
        btn_close.clicked.connect(self.accept)
        top.addWidget(btn_close)
        root.addLayout(top)

        self._tabs = QTabWidget()
        self._tab_map: dict[str, QWidget] = {}
        self._emission_views: dict[str, EmissionView] = {}
        self.combo_moyen: Optional[QComboBox] = None
        self._emission_stack: Optional[QStackedWidget] = None

        if self.read_only:
            self.historique_view = HistoriqueView()
            self._tabs.addTab(self.historique_view, "📜 Historique")
            self._tab_map["historique"] = self.historique_view
        else:
            self.emission_cheque = EmissionView("cheque")
            self.emission_especes = EmissionView("especes")
            self.emission_traite = EmissionView("traite")
            self.emission_virement = EmissionView("virement")
            self.echelonnement_view = EchelonnementView()
            self.modeles_view = ModelesView()
            self.historique_view = HistoriqueView()

            # Onglet unique d'émission / règlement avec sélecteur déroulant du moyen de paiement
            emission_tab = QWidget()
            em_vl = QVBoxLayout(emission_tab)
            em_vl.setContentsMargins(6, 6, 6, 6)
            em_vl.setSpacing(6)

            bar_moyen = QHBoxLayout()
            bar_moyen.setSpacing(10)
            lbl_m = QLabel("<b>Moyen de paiement :</b>")
            lbl_m.setStyleSheet("font-size: 10pt; color: #1E293B;")
            bar_moyen.addWidget(lbl_m)

            self.combo_moyen = QComboBox()
            self.combo_moyen.setMinimumWidth(220)
            self.combo_moyen.setStyleSheet(
                "QComboBox { padding: 5px 10px; font-size: 10pt; font-weight: 600; "
                "border: 1.5px solid #2563EB; border-radius: 6px; background: #FFFFFF; color: #0F172A; }"
            )
            self._emission_stack = QStackedWidget()

            moyens = [
                ("cheque",   "💳 Chèque",   self.emission_cheque),
                ("especes",  "💵 Espèces",  self.emission_especes),
                ("traite",   "📄 Traite",   self.emission_traite),
                ("virement", "🏦 Virement", self.emission_virement),
            ]
            for key, lbl_opt, view_w in moyens:
                if self.payment_type_filter and key != self.payment_type_filter:
                    continue
                self.combo_moyen.addItem(lbl_opt, key)
                self._emission_stack.addWidget(view_w)
                self._emission_views[key] = view_w
                self._tab_map[key] = view_w

            self.combo_moyen.currentIndexChanged.connect(self._on_moyen_changed)
            bar_moyen.addWidget(self.combo_moyen)
            bar_moyen.addStretch()
            em_vl.addLayout(bar_moyen)
            em_vl.addWidget(self._emission_stack, stretch=1)

            self._tabs.addTab(emission_tab, "💳 Émission / Règlement")
            self._tab_map["emission"] = emission_tab

            for key, widget, label in (
                ("echelonnement", self.echelonnement_view, "📅 Paiement échelonné"),
                ("modeles",       self.modeles_view,       "📐 Modèles d'impression"),
                ("historique",    self.historique_view,    "📜 Historique"),
            ):
                self._tabs.addTab(widget, label)
                self._tab_map[key] = widget

        self._tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self._tabs, stretch=1)

    def _on_moyen_changed(self, index: int) -> None:
        if self._emission_stack is None or self.combo_moyen is None or index < 0:
            return
        self._emission_stack.setCurrentIndex(index)
        w = self._emission_stack.currentWidget()
        if isinstance(w, EmissionView):
            w.refresh_lists()

    def _select_tab_by_key(self, key: str) -> None:
        if key in self._emission_views and self.combo_moyen is not None and "emission" in self._tab_map:
            self._tabs.setCurrentWidget(self._tab_map["emission"])
            idx = self.combo_moyen.findData(key)
            if idx >= 0:
                self.combo_moyen.setCurrentIndex(idx)
            return
        w = self._tab_map.get(key)
        if w is not None:
            self._tabs.setCurrentWidget(w)

    def _on_tab_changed(self, index: int) -> None:
        w = self._tabs.widget(index)
        if w is self._tab_map.get("emission") and self._emission_stack is not None:
            cur_em = self._emission_stack.currentWidget()
            if isinstance(cur_em, EmissionView):
                cur_em.refresh_lists()
        elif isinstance(w, EmissionView):
            w.refresh_lists()
        elif hasattr(w, "refresh"):
            w.refresh()  # type: ignore[attr-defined]
        elif hasattr(w, "refresh_lists"):
            w.refresh_lists()  # type: ignore[attr-defined]

    def apply_prefill(self, prefill: dict[str, Any]) -> None:
        """Pré-remplit le moyen de paiement (chèque/espèces/traite/virement) depuis une facture ou un règlement."""
        raw_type = str(prefill.get("type") or "cheque").strip().lower()
        if "virement" in raw_type:
            tab_key = "virement"
        elif "traite" in raw_type or "effet" in raw_type:
            tab_key = "traite"
        elif "esp" in raw_type:
            tab_key = "especes"
        else:
            tab_key = "cheque"

        self._select_tab_by_key(tab_key)
        view = self._tab_map.get(tab_key)
        if not isinstance(view, EmissionView):
            return

        view.refresh_lists()

        # Si ouvert depuis une facture / un règlement déjà affecté, masquer le panneau d'affectation
        # et décocher l'enregistrement automatique pour éviter toute confusion ou doublon de règlement.
        deja_affecte = bool(prefill.get("deja_affecte", False))
        _chk_aff = getattr(view, "chk_affecter_reglement", None)
        if _chk_aff is not None:
            _chk_aff.setChecked(False)
        _aff_box = getattr(view, "affectation_box", None)
        if _aff_box is not None:
            _aff_box.setVisible(not deja_affecte)

        # Auto-sélectionner le compte bancaire si le dossier n'en possède qu'un seul
        if view.combo_compte.count() == 1 and view.combo_compte.currentIndex() < 0:
            view.combo_compte.setCurrentIndex(0)
        # Pour un virement, privilégier un modèle multi-bénéficiaires afin de pouvoir ajouter d'autres lignes
        if tab_key == "virement":
            view._selectionner_modele_virement_adapte()

        facture_id = prefill.get("facture_id")
        tiers_id = prefill.get("tiers_id")
        tiers_nom = str(prefill.get("tiers_nom") or "").strip()
        montant = float(prefill.get("montant") or 0.0)
        numero = str(prefill.get("numero") or "").strip()
        motif = str(prefill.get("motif") or "").strip()
        lieu = str(prefill.get("lieu") or getattr(self.societe, "ville", "") or "").strip()

        t_info: Optional[dict[str, Any]] = None
        if tiers_id is not None:
            try:
                t_info = db.get_tiers(int(tiers_id))
            except Exception:
                t_info = None
        if not tiers_nom and t_info:
            tiers_nom = str(t_info.get("nom") or "").strip()

        if tab_key == "virement" and view.lignes_widget is not None:
            if tiers_nom or montant > 0:
                view.lignes_widget.definir_lignes([{
                    "tiers_id": tiers_id,
                    "nom": tiers_nom,
                    "banque": str((t_info or {}).get("banque_beneficiaire") or "").strip(),
                    "compte": str((t_info or {}).get("rib") or "").strip(),
                    "montant": montant,
                }])
                view._update_preview_lettres()
                if not deja_affecte:
                    view._on_virement_lignes_changed()
            # Verrouiller l'ajout/suppression de ligne lorsqu'on imprime depuis un règlement de facture
            if deja_affecte or facture_id is not None:
                view.lignes_widget.verrouiller_ajout_lignes(True)
        elif view.combo_tiers is not None:
            matched = False
            if tiers_id is not None:
                for i in range(view.combo_tiers.count()):
                    data = view.combo_tiers.itemData(i)
                    if data == tiers_id or (isinstance(data, dict) and data.get("id") == tiers_id):
                        view.combo_tiers.setCurrentIndex(i)
                        matched = True
                        break
            if not matched and tiers_nom:
                nom_low = tiers_nom.lower()
                for i in range(view.combo_tiers.count()):
                    txt = view.combo_tiers.itemText(i).strip().lower()
                    # Format "[fournisseur] NOM" ou "NOM"
                    txt_clean = txt.split("] ", 1)[-1] if "] " in txt else txt
                    if txt_clean == nom_low or nom_low == txt:
                        view.combo_tiers.setCurrentIndex(i)
                        matched = True
                        break
            if not matched and t_info is not None:
                lbl_t = f"[{t_info.get('type', 'tiers')}] {t_info.get('nom', tiers_nom)}"
                view.combo_tiers.addItem(lbl_t, t_info["id"])
                view.combo_tiers.setCurrentIndex(view.combo_tiers.count() - 1)
                matched = True
            if not matched and tiers_nom:
                view.combo_tiers.setCurrentIndex(-1)
                view.combo_tiers.setEditText(tiers_nom)

        if tab_key != "virement" and montant > 0:
            view.spin_montant.setValue(montant)
            view._update_preview_lettres()

        # Si ouvert depuis une facture d'achat NON encore réglée, affecter automatiquement
        # le montant sur cette facture précise.
        if not deja_affecte and facture_id is not None and montant > 0:
            if view.affecter_facture_cible(int(facture_id), montant) and _chk_aff is not None:
                _chk_aff.setChecked(True)

        if numero:
            view.edit_numero.setText(numero)
        if motif:
            view.edit_motif.setText(motif)
        if lieu:
            view.edit_lieu.setText(lieu)

        def _parse_qdate(raw_val: Any) -> Optional[QDate]:
            if not raw_val:
                return None
            if isinstance(raw_val, QDate):
                return raw_val if raw_val.isValid() else None
            s = str(raw_val).strip()[:10]
            for fmt in ("yyyy-MM-dd", "dd/MM/yyyy", "dd-MM-yyyy"):
                qd = QDate.fromString(s, fmt)
                if qd.isValid():
                    return qd
            return None

        qd_em = _parse_qdate(prefill.get("date_emission"))
        if qd_em is not None:
            view.date_emission.setDate(qd_em)
        qd_ech = _parse_qdate(prefill.get("date_echeance"))
        if qd_ech is not None and tab_key == "traite":
            view.date_echeance.setDate(qd_ech)

    def _import_legacy_db(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Sélectionner l'ancienne base cheque_printer.db",
            "",
            "Base SQLite (*.db);;Tous (*.*)",
        )
        if not path:
            return
        try:
            sid = getattr(self.societe, "id", None) if self.societe is not None else None
            stats = db.import_from_legacy_sqlite(path, societe_id=sid)
            # Étendre le filtre de date de l'historique si des documents plus anciens ont été importés
            date_min = stats.get("date_min")
            if date_min and hasattr(self, "historique_view") and self.historique_view is not None:
                qd_min = QDate.fromString(str(date_min)[:10], "yyyy-MM-dd")
                if qd_min.isValid() and qd_min < self.historique_view.date_debut.date():
                    self.historique_view.date_debut.setDate(qd_min)
            # Rafraîchir tous les onglets ouverts
            for w in self._tab_map.values():
                if isinstance(w, EmissionView):
                    w.refresh_lists()
                elif hasattr(w, "refresh"):
                    w.refresh()  # type: ignore[attr-defined]
                elif hasattr(w, "refresh_lists"):
                    w.refresh_lists()  # type: ignore[attr-defined]
            styled_info(
                self,
                "Import terminé",
                f"Import vers la base unifiée réussi :\n"
                f"• Banques ajoutées : {stats.get('banques', 0)}\n"
                f"• Comptes ajoutés : {stats.get('comptes', 0)}\n"
                f"• Modèles ajoutés : {stats.get('modeles', 0)}\n"
                f"• Échelonnements ajoutés : {stats.get('echelonnements', 0)}\n"
                f"• Documents (historique) ajoutés : {stats.get('documents', 0)}",
            )
        except Exception as e:
            logger.error(f"_import_legacy_db: {e}", exc_info=True)
            styled_warning(self, "Erreur d'import", str(e))
