#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
packs_dialog_qt.py — Dialogue d'administration « 📦 Packs & Modules activés ».
Permet d'activer/désactiver les grands packs métier à chaud (sans redémarrage),
d'appliquer un préréglage commercial en 1 clic ou une clé d'activation signée (HMAC).
"""

from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from msgbox_qt import styled_info, styled_warning
from packs_manager import (
    ALL_PACKS,
    PACK_PRESETS,
    PACK_SOCLE,
    decode_pack_activation_key,
    generate_pack_activation_key,
    get_enabled_packs,
    set_enabled_packs,
)
from theme_qt import COLORS, auto_fit_dialog, btn_style


class PacksManagerDialogQt(QDialog):
    """Gestion des Packs activables et clés d'activation."""

    def __init__(self, parent=None, is_admin: bool = True):
        super().__init__(parent)
        self.is_admin = is_admin
        self.saved = False
        self._checks: dict[str, QCheckBox] = {}

        self.setWindowTitle("📦 Packs & Modules activés — Configuration modulaire")
        self.setModal(True)
        self.setMinimumWidth(680)
        self._build_ui()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(16, 16, 16, 16)

        hdr = QLabel(
            "<b>Activation modulaire par Packs</b> — Gardez une seule base de données unifiée "
            "tout en n'affichant que les modules nécessaires à ce poste / client."
        )
        hdr.setWordWrap(True)
        vl.addWidget(hdr)

        # ── Préréglages commerciaux en 1 clic ──
        pre_row = QHBoxLayout()
        pre_row.addWidget(QLabel("<b>Préréglage rapide :</b>"))
        self._cb_preset = QComboBox()
        self._cb_preset.addItem("— Choisir un profil commercial —", userData=None)
        for name, p_list in PACK_PRESETS.items():
            self._cb_preset.addItem(name, userData=p_list)
        btn_apply_pre = QPushButton("Appliquer ce profil")
        btn_apply_pre.setStyleSheet(btn_style(COLORS["info"]))
        btn_apply_pre.clicked.connect(self._apply_preset)
        pre_row.addWidget(self._cb_preset, 1)
        pre_row.addWidget(btn_apply_pre)
        vl.addLayout(pre_row)

        # ── Cartes de packs activables ──
        grp_packs = QGroupBox("Modules / Packs disponibles")
        vp = QVBoxLayout(grp_packs)
        vp.setSpacing(8)
        enabled = set(get_enabled_packs())

        for p in ALL_PACKS:
            pid = str(p["id"])
            card = QFrame()
            card.setStyleSheet(
                f"QFrame {{ background: {COLORS.get('card_bg', '#F8FAFC')}; "
                f"border: 1px solid {COLORS.get('border', '#CBD5E1')}; border-radius: 6px; padding: 6px; }}"
            )
            cl = QVBoxLayout(card)
            cl.setSpacing(3)
            chk = QCheckBox(str(p["label"]))
            chk.setStyleSheet("font-weight: 700; font-size: 9.5pt; border: none; background: transparent;")
            if p.get("required"):
                chk.setChecked(True)
                chk.setEnabled(False)
            else:
                chk.setChecked(pid in enabled)
            desc = QLabel(str(p["description"]))
            desc.setWordWrap(True)
            desc.setStyleSheet(
                f"color: {COLORS.get('text_secondary', '#475569')}; font-size: 8.5pt; "
                "margin-left: 22px; border: none; background: transparent;"
            )
            cl.addWidget(chk)
            cl.addWidget(desc)
            vp.addWidget(card)
            self._checks[pid] = chk
        vl.addWidget(grp_packs)

        # ── Clé d'activation signée (optionnel) ──
        grp_key = QGroupBox("🔑 Clé d'activation de packs (optionnel)")
        vk = QVBoxLayout(grp_key)
        kr = QHBoxLayout()
        self._ed_key = QLineEdit()
        self._ed_key.setPlaceholderText("Ex. GD-FISC-PAIE-XXXXXXXX")
        btn_decode = QPushButton("✅ Activer par clé")
        btn_decode.setStyleSheet(btn_style(COLORS["primary"]))
        btn_decode.clicked.connect(self._apply_activation_key)

        btn_gen = QPushButton("🔑 Générer clé")
        btn_gen.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_gen.setToolTip("Génère la clé signée correspondant aux packs cochés ci-dessus")
        btn_gen.clicked.connect(self._generate_key_for_selection)
        btn_gen.setVisible(self.is_admin)

        kr.addWidget(self._ed_key, 1)
        kr.addWidget(btn_decode)
        kr.addWidget(btn_gen)
        vk.addLayout(kr)
        vl.addWidget(grp_key)

        # ── Pied de fenêtre ──
        foot = QHBoxLayout()
        foot.addStretch()
        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("💾 Enregistrer et appliquer immédiatement")
        btn_save.setStyleSheet(btn_style(COLORS["success"]))
        btn_save.clicked.connect(self._on_save)
        foot.addWidget(btn_cancel)
        foot.addWidget(btn_save)
        vl.addLayout(foot)

    def _selected_pack_ids(self) -> list[str]:
        out = [PACK_SOCLE]
        for pid, chk in self._checks.items():
            if pid != PACK_SOCLE and chk.isChecked():
                out.append(pid)
        return out

    def _set_checked_packs(self, packs: list[str]) -> None:
        s = set(packs)
        for pid, chk in self._checks.items():
            if pid == PACK_SOCLE:
                chk.setChecked(True)
            else:
                chk.setChecked(pid in s)

    def _apply_preset(self):
        data = self._cb_preset.currentData()
        if isinstance(data, list):
            self._set_checked_packs(data)

    def _apply_activation_key(self):
        key = self._ed_key.text().strip()
        decoded = decode_pack_activation_key(key)
        if decoded is None:
            styled_warning(self, "Clé invalide", "La clé d'activation saisie n'est pas valide.")
            return
        self._set_checked_packs(decoded)
        styled_info(self, "Clé reconnue ✅", f"Packs sélectionnés : {', '.join(decoded)}.\nCliquez sur « Enregistrer » pour appliquer.")

    def _generate_key_for_selection(self):
        key = generate_pack_activation_key(self._selected_pack_ids())
        self._ed_key.setText(key)
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(key)
        styled_info(self, "Clé générée & copiée ✅", f"Clé d'activation signée :\n{key}")

    def _on_save(self):
        from compat_bridge import require_write
        if not self.is_admin or not require_write(self, feature_id="parametres"):
            styled_warning(self, "Accès refusé", "Seul un administrateur peut modifier les packs activés.")
            return
        set_enabled_packs(self._selected_pack_ids())
        self.saved = True
        self.accept()
