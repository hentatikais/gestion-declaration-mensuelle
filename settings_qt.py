# -*- coding: utf-8 -*-
# dialogs_qt/settings_qt.py
"""
Dialog Paramètres — PySide6
  - Taux TVA (standard + majorés)
  - Taux TFP par activité
  - Retenues par défaut
  - Backup / Restore société JSON
"""
from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning, styled_info
from contextlib import contextmanager
import json
import logging
import os
from datetime import datetime
from typing import Optional

from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QTabWidget, QGroupBox, QLabel, QLineEdit, QPushButton,
    QDoubleSpinBox, QFileDialog, QFrame,
    QTableWidget, QTableWidgetItem
)
from PySide6.QtCore import Qt, Slot
from theme_qt import COLORS
from config_manager import APP_DIR

logger = logging.getLogger(__name__)


class SettingsDialog(QDialog):
    """Dialog paramètres de l'application (`mode`: 'fiscal', 'paie' ou 'all')."""

    def __init__(self, parent: Optional[QWidget], db_manager,
                 current_societe=None, mode: str = "all"):
        super().__init__(parent)
        self.db_manager      = db_manager
        self.current_societe = current_societe
        self.mode            = mode if mode in ("fiscal", "paie", "all") else "all"
        titles = {
            "fiscal": "⚖️  Paramétrage fiscal",
            "paie":   "💼  Paie & CNSS",
            "all":    "⚙️  Paramètres",
        }
        self.setWindowTitle(titles[self.mode])
        self.setModal(True)
        self.setMinimumSize(560, 460)
        self._build()
        self._load_config()
        if hasattr(self, "_dirty_tracker"):
            self._dirty_tracker.mark_clean()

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


    def _build(self):
        vl = QVBoxLayout(self)

        headers = {
            "fiscal": "⚖️  Paramétrage fiscal (TVA · TFP · Retenues)",
            "paie":   "💼  Paramétrage Paie, CNSS & Barème IRPP",
            "all":    "⚙️  Paramètres de l'application",
        }
        header = QLabel(headers[self.mode])
        header.setStyleSheet(
            f"color:{COLORS['primary_dark']}; font-size:13pt; font-weight:700;")
        vl.addWidget(header)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{COLORS['border']};")
        vl.addWidget(sep)

        if self.mode == "paie":
            vl.addWidget(self._build_paie_tab(), stretch=1)
        else:
            tabs = QTabWidget()
            tabs.addTab(self._build_tva_tab(),      "💰  Taux TVA")
            tabs.addTab(self._build_tfp_tab(),      "📊  Taux TFP")
            if self.mode == "all":
                tabs.addTab(self._build_paie_tab(), "💼  Paie && CNSS")
            tabs.addTab(self._build_retenues_tab(), "👤  Retenues")
            vl.addWidget(tabs, stretch=1)

        bar = QHBoxLayout()
        btn_save = QPushButton("💾  Sauvegarder")
        btn_save.setStyleSheet(
            f"background:{COLORS['success']};color:white;border-radius:6px;"
            "padding:7px 20px;font-weight:600;")
        btn_save.clicked.connect(self._save_all)

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(
            f"background:{COLORS['error']};color:white;border-radius:6px;"
            "padding:7px 16px;")
        btn_close.clicked.connect(self.reject)

        bar.addStretch()
        bar.addWidget(btn_save)
        bar.addWidget(btn_close)
        vl.addLayout(bar)
        from ui_components_qt import DirtyTracker
        self._dirty_tracker = DirtyTracker(self, save_callback=self._save_all)

    def reject(self):
        if hasattr(self, "_dirty_tracker") and not self._dirty_tracker.confirm_close():
            return
        super().reject()

    # ── Onglet TVA ────────────────────────────────────────────────────────────
    def _build_tva_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)

        info = QLabel(
            "ℹ️ Taux TVA séparés par des virgules (ex : 7, 13, 19)"
        )
        info.setStyleSheet(f"color:{COLORS['info']}; font-style:italic;")
        vl.addWidget(info)

        fl = QFormLayout(); fl.setSpacing(12)

        self._tva_std = QLineEdit("7, 13, 19")
        self._tva_std.setPlaceholderText("7, 13, 19")
        fl.addRow("Taux standards (%) :", self._tva_std)

        self._tva_maj = QLineEdit("7.5, 15, 22.5")
        self._tva_maj.setPlaceholderText("7.5, 15, 22.5")
        fl.addRow("Taux majorés (%) :", self._tva_maj)

        vl.addLayout(fl)
        vl.addStretch()
        return w

    # ── Onglet TFP ────────────────────────────────────────────────────────────
    def _build_tfp_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)

        info = QLabel("ℹ️ Taux TFP par type d'activité (ex : 0.02 = 2%)")
        info.setStyleSheet(f"color:{COLORS['info']}; font-style:italic;")
        vl.addWidget(info)

        fl = QFormLayout(); fl.setSpacing(12)

        self._tfp_spins: dict[str, QDoubleSpinBox] = {}
        defaults = {
            "industrielle": 0.01,
            "commerciale":  0.02,
            "service":      0.02,
            "autre":        0.02,
        }
        for act, default in defaults.items():
            spin = QDoubleSpinBox()
            spin.setMinimum(0); spin.setMaximum(1.0); spin.setDecimals(4)
            spin.setValue(default); spin.setFixedWidth(120)
            self._tfp_spins[act] = spin
            fl.addRow(f"{act.capitalize()} :", spin)

        vl.addLayout(fl)
        vl.addStretch()
        return w

    # ── Onglet Paie, CNSS & Tableau d'imposition IRPP ─────────────────────────
    def _build_paie_tab(self) -> QWidget:
        from config_manager import DEFAULT_CNSS_SALARIE, DEFAULT_CNSS_PATRONALE
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)
        vl.setSpacing(10)

        info = QLabel(
            "ℹ️ Taux CNSS nationaux (LF 2025/2026 : 9,68 % salarié = 9,18 % + 0,50 % perte d'emploi ; "
            "17,07 % patronal = 16,57 % + 0,50 %). Le taux Accident du Travail (AT) se règle dans chaque dossier."
        )
        info.setWordWrap(True)
        info.setStyleSheet(f"color:{COLORS['info']}; font-style:italic;")
        vl.addWidget(info)

        fl = QFormLayout()
        fl.setSpacing(8)
        self._spin_cnss_sal = QDoubleSpinBox()
        self._spin_cnss_sal.setRange(0.0, 50.0)
        self._spin_cnss_sal.setDecimals(2)
        self._spin_cnss_sal.setSuffix(" %")
        self._spin_cnss_sal.setValue(DEFAULT_CNSS_SALARIE)
        self._spin_cnss_sal.setMinimumWidth(110)
        fl.addRow("Taux CNSS salariale :", self._spin_cnss_sal)

        self._spin_cnss_pat = QDoubleSpinBox()
        self._spin_cnss_pat.setRange(0.0, 60.0)
        self._spin_cnss_pat.setDecimals(2)
        self._spin_cnss_pat.setSuffix(" %")
        self._spin_cnss_pat.setValue(DEFAULT_CNSS_PATRONALE)
        self._spin_cnss_pat.setMinimumWidth(110)
        fl.addRow("Taux CNSS patronale (hors AT) :", self._spin_cnss_pat)
        vl.addLayout(fl)

        lbl_bar = QLabel("<b>📊 Tableau d'imposition IRPP (tranches annuelles en DT)</b>")
        vl.addWidget(lbl_bar)

        self._bareme_table = QTableWidget(0, 2)
        self._bareme_table.setHorizontalHeaderLabels(["Plafond annuel (D) — vide = ∞", "Taux IRPP (%)"])
        self._bareme_table.horizontalHeader().setStretchLastSection(True)
        self._bareme_table.setAlternatingRowColors(True)
        self._bareme_table.setColumnWidth(0, 240)
        vl.addWidget(self._bareme_table, stretch=1)

        bbar = QHBoxLayout()
        b_add = self._small_btn("➕ Tranche", COLORS['success'], self._add_bareme_row)
        b_del = self._small_btn("🗑 Supprimer", COLORS['error'], self._del_bareme_row)
        b_rst = self._small_btn("↺ Barème légal LF 2025/2026", COLORS['primary'], self._reset_bareme_default)
        bbar.addWidget(b_add)
        bbar.addWidget(b_del)
        bbar.addStretch()
        bbar.addWidget(b_rst)
        vl.addLayout(bbar)

        self._reset_bareme_default()
        return w

    def _populate_bareme_table(self, tranches: list[dict]):
        self._bareme_table.setRowCount(0)
        for row in tranches:
            r = self._bareme_table.rowCount()
            self._bareme_table.insertRow(r)
            cap = row.get("plafond")
            cap_str = "" if (cap is None or str(cap).strip() == "") else f"{float(cap):.3f}"
            self._bareme_table.setItem(r, 0, QTableWidgetItem(cap_str))
            self._bareme_table.setItem(r, 1, QTableWidgetItem(f"{float(row.get('taux', 0.0)):.2f}"))

    def _reset_bareme_default(self):
        from config_manager import DEFAULT_BAREME_IRPP
        self._populate_bareme_table(DEFAULT_BAREME_IRPP)

    def _add_bareme_row(self):
        r = self._bareme_table.rowCount()
        self._bareme_table.insertRow(r)
        self._bareme_table.setItem(r, 0, QTableWidgetItem(""))
        self._bareme_table.setItem(r, 1, QTableWidgetItem("0.00"))

    def _del_bareme_row(self):
        r = self._bareme_table.currentRow()
        if r >= 0:
            self._bareme_table.removeRow(r)

    def _collect_bareme_rows(self) -> list[dict]:
        rows: list[dict] = []
        for r in range(self._bareme_table.rowCount()):
            it_cap = self._bareme_table.item(r, 0)
            it_rate = self._bareme_table.item(r, 1)
            cap_s = (it_cap.text() if it_cap else "").strip().replace(" ", "").replace(",", ".")
            rate_s = (it_rate.text() if it_rate else "").strip().replace("%", "").replace(" ", "").replace(",", ".")
            try:
                cap_v = None if (not cap_s or cap_s in ("∞", "inf", "Inf")) else float(cap_s)
            except ValueError:
                cap_v = None
            try:
                rate_v = float(rate_s) if rate_s else 0.0
            except ValueError:
                rate_v = 0.0
            rows.append({"plafond": cap_v, "taux": rate_v})
        return rows

    # ── Onglet Retenues ───────────────────────────────────────────────────────
    def _build_retenues_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)

        info = QLabel(
            "ℹ️ Codes de retenues initialisés par défaut pour chaque nouvelle déclaration."
        )
        info.setWordWrap(True)
        info.setStyleSheet(f"color:{COLORS['info']}; font-style:italic;")
        vl.addWidget(info)

        self._ret_table = QTableWidget(0, 3)
        self._ret_table.setHorizontalHeaderLabels(["Code", "Intitulé", "Taux (%)"])
        self._ret_table.horizontalHeader().setStretchLastSection(True)
        self._ret_table.setAlternatingRowColors(True)
        self._ret_table.verticalHeader().setVisible(False)
        self._ret_table.setColumnWidth(0, 60)
        self._ret_table.setColumnWidth(1, 250)
        vl.addWidget(self._ret_table, stretch=1)

        btn_bar = QHBoxLayout()
        btn_add = self._small_btn("➕", COLORS['success'], self._add_retenue)
        btn_del = self._small_btn("🗑", COLORS['error'],   self._del_retenue)
        btn_bar.addWidget(btn_add)
        btn_bar.addWidget(btn_del)
        btn_bar.addStretch()
        vl.addLayout(btn_bar)

        # Charger les défauts
        self._load_default_retenues()
        return w

    def _load_default_retenues(self):
        defaults = [
            (1,  "Honoraires",   10.0),
            (2,  "Loyers",       15.0),
            (5,  "Salaires",      0.0),
            (10, "Marchés",       1.5),
        ]
        t = self._ret_table
        t.setRowCount(0)
        for code, intitule, taux in defaults:
            r = t.rowCount(); t.insertRow(r)
            t.setItem(r, 0, QTableWidgetItem(str(code)))
            t.setItem(r, 1, QTableWidgetItem(intitule))
            t.setItem(r, 2, QTableWidgetItem(str(taux)))

    def _add_retenue(self):
        r = self._ret_table.rowCount()
        self._ret_table.insertRow(r)
        self._ret_table.setItem(r, 0, QTableWidgetItem("0"))
        self._ret_table.setItem(r, 1, QTableWidgetItem("Nouvelle retenue"))
        self._ret_table.setItem(r, 2, QTableWidgetItem("0.0"))

    def _del_retenue(self):
        row = self._ret_table.currentRow()
        if row >= 0:
            self._ret_table.removeRow(row)

    # ── Onglet Backup ─────────────────────────────────────────────────────────
    def _build_backup_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)
        vl.setSpacing(14)

        # Backup société
        bk_box = QGroupBox("Sauvegarder une société (JSON)")
        bl = QVBoxLayout(bk_box)
        bk_info = QLabel(
            "Exporte toutes les informations de la société courante dans un "
            "fichier JSON (sans les déclarations)."
        )
        bk_info.setWordWrap(True)
        bk_info.setStyleSheet(f"color:{COLORS['text_secondary']};")
        bl.addWidget(bk_info)
        btn_bk = self._small_btn("💾  Sauvegarder", COLORS['primary'],
                                  self._backup_societe)
        bl.addWidget(btn_bk, alignment=Qt.AlignmentFlag.AlignLeft)
        vl.addWidget(bk_box)

        # Restore société
        rs_box = QGroupBox("Restaurer une société (JSON)")
        rl = QVBoxLayout(rs_box)
        rs_info = QLabel(
            "Importe une société depuis un fichier JSON. "
            "Si l'identifiant fiscal existe déjà, les données sont mises à jour."
        )
        rs_info.setWordWrap(True)
        rs_info.setStyleSheet(f"color:{COLORS['text_secondary']};")
        rl.addWidget(rs_info)
        btn_rs = self._small_btn("📂  Restaurer", COLORS['success'],
                                  self._restore_societe)
        rl.addWidget(btn_rs, alignment=Qt.AlignmentFlag.AlignLeft)
        vl.addWidget(rs_box)

        vl.addStretch()
        return w

    @staticmethod
    def _small_btn(label, color, slot) -> QPushButton:
        b = QPushButton(label)
        b.setStyleSheet(f"""
            QPushButton{{background:{color};color:white;border:none;
                border-radius:6px;padding:6px 16px;font-weight:600;}}
            QPushButton:hover{{background:{color}DD;}}
        """)
        b.clicked.connect(slot)
        return b

    # ── Backup / Restore ──────────────────────────────────────────────────────
    @Slot()
    def _backup_societe(self):
        if not self.current_societe:
            styled_warning(self, "Attention", "Aucune société sélectionnée.")
            return
        s = self.current_societe
        nom = (s.raison_sociale or "societe").replace(" ", "_")[:40]
        ts  = datetime.now().strftime("%Y%m%d_%H%M%S")
        path, _ = QFileDialog.getSaveFileName(
            self, "Sauvegarde complète de la société",
            f"societe_{nom}_{ts}.gdbackup",
            "Sauvegarde Gestion Déclarations (*.gdbackup *.json);;JSON (*.json)")
        if not path:
            return
        try:
            from societe_backup_manager import export_societe_complete
            res = export_societe_complete(self.db_manager, s.id, path)
            stats = res.get("stats", {})
            msg = (
                f"✅ Sauvegarde complète réussie !\n\n"
                f"Société : {s.raison_sociale}\n"
                f"Déclarations : {stats.get('declarations', 0)}\n"
                f"Factures vente : {stats.get('factures_vente', 0)}\n"
                f"Factures achat : {stats.get('factures_achat', 0)}\n"
                f"Tiers : {stats.get('tiers', 0)}\n\n"
                f"Fichier sauvegardé avec succès :\n{path}"
            )
            styled_info(self, "Sauvegarde terminée", msg)
        except Exception as e:
            logger.error(f"Erreur export_societe_complete: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Échec de la sauvegarde : {e}")

    @Slot()
    def _restore_societe(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Restaurer une société complète", "",
            "Sauvegarde Gestion Déclarations (*.gdbackup *.json);;JSON (*.json);;Tous (*.*)")
        if not path:
            return
        try:
            from societe_backup_manager import (
                inspect_societe_backup,
                check_societe_exists,
                restore_societe_complete,
                RestoreSocieteDialog
            )
            info = inspect_societe_backup(path)
            mf = info.get("identifiant_fiscal")
            existing = check_societe_exists(self.db_manager, mf) if mf else None
            db_type = getattr(self.db_manager, "db_type", "sqlite")
            
            dlg = RestoreSocieteDialog(self, info, existing, target_db_type=db_type)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            
            res = restore_societe_complete(
                self.db_manager,
                info["raw_data"],
                mode=dlg.choice_mode,
                copy_mf=dlg.copy_mf,
                copy_nom=dlg.copy_nom
            )
            stats = res.get("stats", {})
            mode_lbl = "Création" if res.get("mode") == "new" else ("Remplacement" if res.get("mode") == "replace" else "Copie")
            msg = (
                f"✅ Restauration réussie ({mode_lbl}) !\n\n"
                f"Société : {res.get('raison_sociale')}\n"
                f"Matricule Fiscal : {res.get('identifiant_fiscal')}\n"
                f"Déclarations restaurées : {stats.get('declarations', 0)}\n"
                f"Factures vente : {stats.get('factures_vente', 0)}\n"
                f"Factures achat : {stats.get('factures_achat', 0)}\n"
                f"Tiers : {stats.get('tiers', 0)}"
            )
            styled_info(self, "Restauration terminée", msg)
            if hasattr(self, "societes_changed"):
                self.societes_changed.emit()
            parent_obj = self.parent()
            if parent_obj is not None:
                load_fn = getattr(parent_obj, "load_societes", None)
                if callable(load_fn):
                    load_fn()
        except Exception as e:
            logger.error(f"Erreur restauration société: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Échec de la restauration : {e}")

    # ── Chargement / Sauvegarde config ────────────────────────────────────────
    def _load_config(self):
        if self.mode in ("fiscal", "all"):
            for cfg_file, loader in [
                (APP_DIR / "tva_config.json",  self._load_tva_config),
                (APP_DIR / "tfp_config.json",  self._load_tfp_config),
            ]:
                if os.path.exists(cfg_file):
                    try:
                        with open(cfg_file) as f:
                            loader(json.load(f))
                    except Exception as e:
                        logger.warning(f"_load_config {cfg_file}: {e}")
        # Paie, CNSS & Barème IRPP
        if self.mode in ("paie", "all"):
            try:
                from config_manager import get_paie_config
                pcfg = get_paie_config()
                self._spin_cnss_sal.setValue(float(pcfg["taux_cnss_salarie"]))
                self._spin_cnss_pat.setValue(float(pcfg["taux_cnss_patronale"]))
                self._populate_bareme_table(pcfg["bareme_irpp"])
            except Exception as e:
                logger.warning(f"_load_config paie: {e}")

    def _load_tva_config(self, cfg):
        if "tva_standard" in cfg:
            self._tva_std.setText(", ".join(str(v) for v in cfg["tva_standard"]))
        if "tva_majores" in cfg:
            self._tva_maj.setText(", ".join(str(v) for v in cfg["tva_majores"]))

    def _load_tfp_config(self, cfg):
        taux = cfg.get("tfp_taux", {})
        for act, spin in self._tfp_spins.items():
            if act in taux:
                spin.setValue(float(taux[act]))

    @Slot()
    def _save_all(self):
        try:
            if self.mode in ("fiscal", "all"):
                # TVA
                tva_cfg = {
                    "tva_standard": [float(x.strip())
                                      for x in self._tva_std.text().split(",")
                                      if x.strip()],
                    "tva_majores":  [float(x.strip())
                                      for x in self._tva_maj.text().split(",")
                                      if x.strip()],
                }
                with open(APP_DIR / "tva_config.json", "w", encoding="utf-8") as f:
                    json.dump(tva_cfg, f, indent=2)

                # TFP
                tfp_cfg = {
                    "tfp_taux": {act: spin.value()
                                 for act, spin in self._tfp_spins.items()}
                }
                with open(APP_DIR / "tfp_config.json", "w", encoding="utf-8") as f:
                    json.dump(tfp_cfg, f, indent=2)

            if self.mode in ("paie", "all"):
                # Paie, CNSS & Barème IRPP
                from config_manager import save_paie_config
                save_paie_config({
                    "taux_cnss_salarie": round(self._spin_cnss_sal.value(), 2),
                    "taux_cnss_patronale": round(self._spin_cnss_pat.value(), 2),
                    "bareme_irpp": self._collect_bareme_rows(),
                })

            if hasattr(self, "_dirty_tracker"):
                self._dirty_tracker.mark_clean()
            styled_info(self, "✅ Succès", "Paramètres sauvegardés.")
        except Exception as e:
            styled_critical(self, "Erreur", str(e))
