# -*- coding: utf-8 -*-
# dialogs_qt/logs_about_qt.py
"""
Visionneur de logs et dialog À propos — PySide6
  - LogsViewerDialog  : affiche les erreurs, logs récents, ouvre le dossier
  - AboutDialog       : version, infos application
"""
from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning
import logging
import os
import sys
from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QTextEdit, QFrame
)
from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QFont, QColor, QTextCharFormat, QTextCursor

from theme_qt import COLORS

logger = logging.getLogger(__name__)


def get_log_file() -> Path:
    """Retourne le chemin absolu et inscriptible du fichier app.log.
    - En mode compilé (PyInstaller/Nuitka) : %APPDATA%/GestionDeclarations/logs/app.log
    - En mode développement : <dossier_projet>/logs/app.log (repli sur APPDATA si lecture seule)
    """
    is_frozen = getattr(sys, "frozen", False) or ("__compiled__" in globals())
    candidates: list[Path] = []
    if not is_frozen:
        candidates.append(Path(os.path.dirname(os.path.abspath(__file__))) / "logs")
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(Path(appdata) / "GestionDeclarations" / "logs")
    candidates.append(Path.home() / ".gestion_declarations" / "logs")

    for folder in candidates:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            return folder / "app.log"
        except OSError:
            continue
    return Path("logs/app.log")


def setup_file_logging(level: int = logging.INFO) -> Path:
    """Configure la journalisation rotative dans app.log (UTF-8, 2 Mo x 3 fichiers)."""
    from logging.handlers import RotatingFileHandler

    log_path = get_log_file()
    # Ne pas polluer logs/app.log pendant les exécutions pytest / outils isolés
    if "PYTEST_CURRENT_TEST" in os.environ or os.environ.get("GD_DISABLE_FILE_LOG") == "1":
        return log_path
    root = logging.getLogger()
    root.setLevel(level)

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Éviter d'attacher deux fois le même RotatingFileHandler
    # (normcase indispensable sous Windows : 'c:\...' vs 'C:\...')
    target_norm = os.path.normcase(os.path.abspath(str(log_path.resolve())))
    has_file_handler = any(
        isinstance(h, logging.FileHandler)
        and (
            getattr(h, "_gd_app_log", False)
            or os.path.normcase(os.path.abspath(getattr(h, "baseFilename", "") or "")) == target_norm
        )
        for h in root.handlers
    )
    if not has_file_handler:
        try:
            fh = RotatingFileHandler(
                log_path.resolve(), maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
            )
            fh._gd_app_log = True  # type: ignore[attr-defined]
            fh.setLevel(level)
            fh.setFormatter(fmt)
            root.addHandler(fh)
        except OSError as e:
            logger.warning(f"Impossible d'initialiser le fichier de log {log_path}: {e}")

    # Limiter le bruit des bibliothèques tierces
    for noisy in ("sqlalchemy.engine", "matplotlib", "PIL", "fontTools", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    return log_path


LOG_FILE = get_log_file()


class LogsViewerDialog(QDialog):
    """Visualiseur de logs avec coloration des niveaux."""

    def __init__(self, parent: Optional[QWidget] = None,
                 mode: str = "recent"):
        """
        mode : 'recent' | 'errors' | 'all'
        """
        super().__init__(parent)
        self.setWindowTitle("📋  Logs de l'application")
        self.setModal(False)
        self.setMinimumSize(820, 520)
        self._build()
        self._load(mode)

    def _build(self):
        vl = QVBoxLayout(self)

        header = QLabel("📋  Logs de l'application")
        header.setStyleSheet(
            f"color:{COLORS['primary']}; font-size:13pt; font-weight:700;")
        vl.addWidget(header)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{COLORS['border']};")
        vl.addWidget(sep)

        # Barre boutons filtres
        bar = QHBoxLayout()
        btn_errors  = self._btn("🔴  Erreurs",    COLORS['error'],   lambda: self._load("errors"))
        btn_recent  = self._btn("📖  Récents",    COLORS['primary'], lambda: self._load("recent"))
        btn_all     = self._btn("📂  Tous",       COLORS['info'],    lambda: self._load("all"))
        btn_refresh = self._btn("🔄  Rafraîchir", COLORS['success'], lambda: self._load(self._mode))
        btn_open    = self._btn("📁  Ouvrir dossier", COLORS['accent'], self._open_folder)
        for b in [btn_errors, btn_recent, btn_all, btn_refresh, btn_open]:
            bar.addWidget(b)
        bar.addStretch()
        vl.addLayout(bar)

        # Zone texte
        self._text = QTextEdit()
        self._text.setReadOnly(True)
        self._text.setFont(QFont("Courier New", 9))
        self._text.setStyleSheet(
            "background:#1A1A2E; color:#E0E0E0; border-radius:8px;"
            "border:none; padding:10px;")
        vl.addWidget(self._text, stretch=1)

        # Statut
        self._status = QLabel("")
        self._status.setStyleSheet(f"color:{COLORS['text_secondary']}; font-style:italic;")
        vl.addWidget(self._status)

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(
            f"background:{COLORS['primary']};color:white;border-radius:6px;"
            "padding:6px 18px;")
        btn_close.clicked.connect(self.accept)
        vl.addWidget(btn_close, alignment=Qt.AlignmentFlag.AlignRight)

    @staticmethod
    def _btn(label, color, slot) -> QPushButton:
        b = QPushButton(label)
        b.setStyleSheet(f"""
            QPushButton{{background:{color}22;color:{color};
                border:1px solid {color}66;border-radius:6px;
                padding:4px 10px;font-size:9pt;font-weight:600;}}
            QPushButton:hover{{background:{color}44;}}
        """)
        b.clicked.connect(slot)
        return b

    def _load(self, mode: str = "recent"):
        self._mode = mode
        self._text.clear()

        if not LOG_FILE.exists():
            self._text.setPlainText("Aucun fichier de logs trouvé.")
            self._status.setText(f"Fichier attendu : {LOG_FILE.absolute()}")
            return

        try:
            with open(LOG_FILE, encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
        except Exception as e:
            self._text.setPlainText(f"Impossible de lire le fichier : {e}")
            return

        if mode == "errors":
            lines = [l for l in lines if "ERROR" in l or "CRITICAL" in l]
        elif mode == "recent":
            lines = lines[-100:]

        if not lines:
            self._text.setPlainText("Aucune entrée correspondante.")
            self._status.setText(f"Mode : {mode} | 0 ligne(s)")
            return

        # Coloration par niveau
        cursor = self._text.textCursor()
        fmt_default = QTextCharFormat()
        fmt_default.setForeground(QColor("#E0E0E0"))

        level_colors = {
            "ERROR":    "#FF5252",
            "CRITICAL": "#FF1744",
            "WARNING":  "#FFD740",
            "INFO":     "#69F0AE",
            "DEBUG":    "#40C4FF",
        }

        for line in lines:
            fmt = QTextCharFormat()
            color = "#E0E0E0"
            for lvl, clr in level_colors.items():
                if lvl in line:
                    color = clr
                    break
            fmt.setForeground(QColor(color))
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.insertText(line, fmt)

        self._text.setTextCursor(cursor)
        self._text.ensureCursorVisible()

        # Scroll vers le bas
        sb = self._text.verticalScrollBar()
        sb.setValue(sb.maximum())

        self._status.setText(
            f"Mode : {mode} | {len(lines)} ligne(s) | "
            f"Fichier : {LOG_FILE}")

    @Slot()
    def _open_folder(self):
        folder = LOG_FILE.parent.absolute()
        if not folder.exists():
            styled_warning(self, "Attention", f"Dossier introuvable : {folder}")
            return
        try:
            if sys.platform == "win32":
                os.startfile(folder)
            elif sys.platform == "darwin":
                os.system(f"open '{folder}'")
            else:
                os.system(f"xdg-open '{folder}'")
        except Exception as e:
            styled_critical(self, "Erreur", str(e))


# ─────────────────────────────────────────────────────────────────────────────
# Dialog À propos
# ─────────────────────────────────────────────────────────────────────────────
class AboutDialog(QDialog):
    """Dialog À propos moderne avec logo, onglets Présentation / Nouveautés / Système et actions rapides."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        from i18n import tr, is_rtl
        self._tr = tr
        self.setWindowTitle(tr("À propos"))
        self.setModal(True)
        self.setMinimumSize(560, 480)
        self.resize(600, 520)
        if is_rtl():
            self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self._sys_info_text = ""
        self._build()

    @staticmethod
    def _find_logo_path() -> Optional[Path]:
        candidates = [
            Path(getattr(sys, "_MEIPASS", "")) / "assets" / "icon.png" if getattr(sys, "_MEIPASS", "") else None,
            Path(os.path.dirname(os.path.abspath(__file__))) / "assets" / "icon.png",
            Path.cwd() / "assets" / "icon.png",
        ]
        for c in candidates:
            if c is not None and c.exists():
                return c
        return None

    def _collect_system_info(self) -> list[tuple[str, str]]:
        import platform
        tr = self._tr

        try:
            from constants import APP_NAME, APP_VERSION
        except Exception:
            APP_NAME = "GestionERP Tunisie"
            APP_VERSION = "1.9.0-beta.1"
        try:
            import PySide6
            qt_ver = PySide6.__version__
        except Exception:
            qt_ver = "?"
        try:
            import sqlalchemy
            sa_ver = sqlalchemy.__version__
        except Exception:
            sa_ver = "?"

        py_ver = sys.version.split()[0]
        os_info = f"{platform.system()} {platform.release()} ({platform.machine()})"

        if "__compiled__" in globals():
            run_mode = tr("Exécutable compilé (Nuitka)")
        elif getattr(sys, "frozen", False):
            run_mode = tr("Exécutable compilé (PyInstaller)")
        else:
            run_mode = tr("Développement (Python)")

        # Détection réelle du moteur DB depuis la fenêtre parente
        db_info = tr("Non connecté")
        parent = self.parent()
        db_mgr = getattr(parent, "db_manager", None) if parent is not None else None
        if db_mgr is not None:
            db_type = str(getattr(db_mgr, "db_type", "") or "").lower()
            if "postgres" in db_type or "pg" in db_type:
                db_info = "PostgreSQL"
                if getattr(db_mgr, "is_embedded", False) or getattr(db_mgr, "pg_server", None):
                    db_info = tr("PostgreSQL embarqué (pgserver)")
            elif "sqlite" in db_type:
                db_path = getattr(db_mgr, "db_path", "") or ""
                db_info = f"SQLite ({db_path})" if db_path else "SQLite"
            else:
                db_info = db_type or "SQLAlchemy"

        log_path = str(get_log_file())

        try:
            from updater_qt import get_installed_version, is_velopack_installed
            upd_ver = get_installed_version()
            upd_status = (
                f"Velopack actif (v{upd_ver})"
                if is_velopack_installed()
                else f"Hors installation Velopack (v{upd_ver})"
            )
        except Exception:
            upd_status = f"v{APP_VERSION}"

        rows = [
            (tr("Version"), f"{APP_NAME} v{APP_VERSION}"),
            (tr("Mises à jour (Velopack)"), upd_status),
            (tr("Moteur base de données"), db_info),
            (tr("Mode d'exécution"), run_mode),
            ("Python", py_ver),
            ("PySide6 / Qt", qt_ver),
            ("SQLAlchemy", sa_ver),
            (tr("Système"), os_info),
            (tr("Fichier de logs"), log_path),
        ]
        self._sys_info_text = "\n".join(f"{k}: {v}" for k, v in rows)
        return rows

    def _build(self):
        from PySide6.QtWidgets import QTabWidget, QFormLayout, QTextBrowser, QApplication
        from PySide6.QtGui import QPixmap, QDesktopServices
        from PySide6.QtCore import QUrl, QTimer
        from msgbox_qt import _btn_style

        tr = self._tr
        try:
            from constants import APP_NAME, APP_VERSION
        except Exception:
            APP_NAME = "GestionERP Tunisie"
            APP_VERSION = "1.9.0-beta.1"

        vl = QVBoxLayout(self)
        vl.setSpacing(12)
        vl.setContentsMargins(20, 18, 20, 18)

        # ── En-tête : Logo + Titre + Badge version ────────────────────────
        header_frame = QFrame()
        header_frame.setStyleSheet(f"""
            QFrame {{
                background: {COLORS.get('surface', '#FFFFFF')};
                border: 1px solid {COLORS.get('border', '#CBD5E1')};
                border-radius: 10px;
            }}
        """)
        hl = QHBoxLayout(header_frame)
        hl.setContentsMargins(16, 12, 16, 12)
        hl.setSpacing(14)

        logo_lbl = QLabel()
        logo_lbl.setStyleSheet("background: transparent; border: none;")
        logo_lbl.setFixedSize(72, 72)
        logo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo_path = self._find_logo_path()
        if logo_path:
            pix = QPixmap(str(logo_path))
            if not pix.isNull():
                logo_lbl.setPixmap(
                    pix.scaled(68, 68, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
                )
            else:
                logo_lbl.setText("📋")
                logo_lbl.setStyleSheet("font-size: 36pt; background: transparent; border: none;")
        else:
            logo_lbl.setText("📋")
            logo_lbl.setStyleSheet("font-size: 36pt; background: transparent; border: none;")
        hl.addWidget(logo_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(4)
        lbl_title = QLabel("GestionDéclarations")
        lbl_title.setStyleSheet(
            f"color: {COLORS.get('primary', '#2563EB')}; font-size: 16pt; "
            "font-weight: 700; background: transparent; border: none;"
        )
        title_col.addWidget(lbl_title)

        lbl_sub = QLabel(tr("Gestion des déclarations fiscales mensuelles — Tunisie"))
        lbl_sub.setWordWrap(True)
        lbl_sub.setStyleSheet(
            f"color: {COLORS.get('text_secondary', '#475569')}; font-size: 9.5pt; "
            "background: transparent; border: none;"
        )
        title_col.addWidget(lbl_sub)

        badge_row = QHBoxLayout()
        _v_low = APP_VERSION.lower()
        _stage = "Alpha" if "alpha" in _v_low else ("Beta" if "beta" in _v_low else ("Release Candidate" if "rc" in _v_low else "Stable"))
        badge = QLabel(f"  v{APP_VERSION} · {_stage}  ")
        badge.setStyleSheet(
            f"background: {COLORS.get('primary', '#2563EB')}22; "
            f"color: {COLORS.get('primary', '#2563EB')}; "
            f"border: 1px solid {COLORS.get('primary', '#2563EB')}66; "
            "border-radius: 10px; padding: 2px 8px; font-size: 8.5pt; font-weight: 700;"
        )
        badge_row.addWidget(badge)
        badge_row.addStretch()
        title_col.addLayout(badge_row)
        hl.addLayout(title_col, stretch=1)
        vl.addWidget(header_frame)

        # ── Onglets : Présentation / Nouveautés / Système ─────────────────
        tabs = QTabWidget()

        # Onglet 1 : Présentation
        tab_pres = QWidget()
        pl = QVBoxLayout(tab_pres)
        pl.setContentsMargins(12, 12, 12, 12)
        pres_view = QTextBrowser()
        pres_view.setOpenExternalLinks(True)
        pres_view.setStyleSheet(
            f"background: {COLORS.get('surface', '#FFFFFF')}; "
            f"color: {COLORS.get('text_primary', '#0F172A')}; "
            "border: none; font-size: 9.5pt;"
        )
        pres_view.setHtml(
            f"<p><b>{APP_NAME} v{APP_VERSION}</b> — {tr('Suite ERP complète conforme à la réglementation tunisienne : Fiscalité DGI, Comptabilité Générale SCE, Gestion Commerciale, Stock & Production, Caisse Tactile POS hors-ligne, Paie & RH et Recouvrement.')}</p>"
            f"<p><b>{tr('Modules inclus :')}</b></p>"
            "<ul>"
            f"<li>{tr('Gestion Commerciale, Stock & Production : Devis → BC → BL/BR → Facture → Avoir & Bon de Retour Client, Stock multi-magasins (Réel/Virtuel), CMUP/FIFO/LIFO, Kardex, Transferts, BOM & OF, Tarifs/Promotions, Commerciaux/Commissions, Remises en Banque, Modèle de Facture personnalisable & Scan WIA')}</li>"
            f"<li>{tr('Caisse Tactile (POS) & Liquidité : fonctionnement hors-ligne SQLite, synchro auto, caisses POS → Caisse Principale → Validation Direction Financière')}</li>"
            f"<li>{tr('Comptabilité Générale (SCE Tunisie) : plan comptable NCT 01, OD automatiques DGI/RS/Amort., lettrage, Journal, Grand Livre, Balance 6 colonnes, Bilan SCE & clôture d’exercice')}</li>"
            f"<li>{tr('Déclarations mensuelles DGI & TEJ : TVA, Retenues à la source (49 codes), TFP, FOPROLOS, TCL (350 municipalités), DC, FODEC, Timbre, Export/Import XML TEJ')}</li>"
            f"<li>{tr('Paie & RH (CNSS · IRPP · CSS), Recouvrement & Contentieux (Loi n° 2024-41), Moyens de paiement (Chèques, Traites IORT, Virements) & Contrats de location')}</li>"
            f"<li>{tr('Interfaces dédiées par module + 4 rôles RBAC métier (Commercial, Responsable Production, Direction Financière, Comptable) & Sauvegarde intégrale (.gdbackup)')}</li>"
            "</ul>"
        )
        pl.addWidget(pres_view)
        tabs.addTab(tab_pres, tr("📌 Présentation"))

        # Onglet 2 : Nouveautés v1.9.0-beta.1
        tab_news = QWidget()
        nl = QVBoxLayout(tab_news)
        nl.setContentsMargins(12, 12, 12, 12)
        news_view = QTextBrowser()
        news_view.setStyleSheet(pres_view.styleSheet())
        news_view.setHtml(
            f"<p><b>{tr('Nouveautés principales de la version 1.9.0-beta.1 :')}</b></p>"
            "<ul>"
            f"<li><b>{tr('Pack Gestion Commerciale, Stock & Production complet')}</b> — {tr('Cycle Achat/Vente intégral (Devis → BC → BL/BR → Facture → Avoir + Bon de Retour Client BRV), CMUP/FIFO/LIFO, Kardex PDF, Transferts inter-magasins, Suspensions TVA/FODEC, Pièces jointes + Scan WIA multi-pages PDF, Listes de Prix & Promotions, Souches de numérotation, Commerciaux & Commissions, Bordereaux de Remise en Banque liés au Recouvrement.')}</li>"
            f"<li><b>{tr('Workflows Industriels & Contrôles RBAC (4 rôles métier)')}</b> — {tr('Lancement OF depuis BC, synchronisation auto BC → OF, demande d’autorisation Commercial → Production pour modifier un BC avec OF (protection du reliquat non livré), blocage lancement production (< 30 % payé) & livraison BL (< 100 % payé) sauf Double Visa Commercial + Direction Financière.')}</li>"
            f"<li><b>{tr('Modèle de Facture PDF personnalisable & Détail des Paiements')}</b> — {tr('Éditeur Logo/Couleur/Style (Moderne/Classique/Compact), pleine page A4, récapitulatif TVA par taux, RIB, filigrane, tableau du détail des règlements et bouton Détail Paiements depuis chaque document.')}</li>"
            f"<li><b>{tr('Caisse Tactile (POS) Hors-Ligne, Comptabilité Générale SCE & Interfaces par Module')}</b> — {tr('Caisse POS autonome SQLite, liquidité multi-magasins validée par la Direction Financière, Comptabilité SCE complète, accès direct par module dès l’écran de connexion et 418+ tests automatisés verts.')}</li>"
            "</ul>"
        )
        nl.addWidget(news_view)
        tabs.addTab(tab_news, tr("✨ Nouveautés"))

        # Onglet 3 : Informations système
        tab_sys = QWidget()
        sl = QVBoxLayout(tab_sys)
        sl.setContentsMargins(14, 14, 14, 14)
        sl.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(8)
        for key, val in self._collect_system_info():
            k_lbl = QLabel(f"<b>{key} :</b>")
            v_lbl = QLabel(val)
            v_lbl.setWordWrap(True)
            v_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            v_lbl.setStyleSheet(f"color: {COLORS.get('text_primary', '#0F172A')};")
            form.addRow(k_lbl, v_lbl)
        sl.addLayout(form)
        sl.addStretch()

        copy_row = QHBoxLayout()
        btn_copy = QPushButton(tr("📋 Copier les infos système"))
        btn_copy.setStyleSheet(_btn_style(COLORS.get("primary", "#2563EB"), "#FFFFFF"))
        btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)

        def _copy_sys():
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(self._sys_info_text)
            btn_copy.setText(tr("✅ Copié !"))
            QTimer.singleShot(1800, lambda: btn_copy.setText(tr("📋 Copier les infos système")))

        btn_copy.clicked.connect(_copy_sys)
        copy_row.addWidget(btn_copy)
        copy_row.addStretch()
        sl.addLayout(copy_row)
        tabs.addTab(tab_sys, tr("🖥️ Système"))

        vl.addWidget(tabs, stretch=1)

        # ── Pied de fenêtre : Actions rapides + Fermer ────────────────────
        foot = QHBoxLayout()
        foot.setSpacing(8)

        btn_guide = QPushButton(tr("📖 Guide (F1)"))
        btn_guide.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        btn_guide.setCursor(Qt.CursorShape.PointingHandCursor)

        def _open_guide():
            p = self.parent()
            self.accept()
            if p is not None and hasattr(p, "_show_help"):
                p._show_help()

        btn_guide.clicked.connect(_open_guide)
        foot.addWidget(btn_guide)

        btn_logs = QPushButton(tr("📋 Voir les logs"))
        btn_logs.setStyleSheet(_btn_style("#475569", "#FFFFFF"))
        btn_logs.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_logs.clicked.connect(lambda: LogsViewerDialog(self, "recent").exec())
        foot.addWidget(btn_logs)

        btn_upd = QPushButton(tr("🔄 Mises à jour"))
        btn_upd.setStyleSheet(_btn_style("#059669", "#FFFFFF"))
        btn_upd.setCursor(Qt.CursorShape.PointingHandCursor)

        def _open_updates():
            try:
                from updater_qt import UpdateDialogQt
                UpdateDialogQt(self).exec()
            except Exception as exc:
                styled_critical(self, "Erreur", str(exc))

        btn_upd.clicked.connect(_open_updates)
        foot.addWidget(btn_upd)

        btn_tej = QPushButton(tr("🌐 Portail TEJ"))
        btn_tej.setStyleSheet(_btn_style("#1D4ED8", "#FFFFFF"))
        btn_tej.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_tej.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://tej.finances.gov.tn")))
        foot.addWidget(btn_tej)

        foot.addStretch()

        btn_close = QPushButton(tr("Fermer"))
        btn_close.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)
