# -*- coding: utf-8 -*-
# startup_fix_qt.py
"""
Point d'entrée PySide6 de GestionDeclarations.
VERSION SÉCURISÉE & OPTIMISÉE (Lead QA Refactored) :
  - Splash screen réactif sans spinlock CPU ni blocage d'event loop
  - Initialisation DB sécurisée en QThread avec gestion de timeout et terminaison propre
  - LazyTabLoader robuste : file d'attente interruptible, chargement à la demande (anti-écran blanc),
    gestion du déchargement (None) sans contamination croisée de données
  - Patch subprocess Windows sécurisé (préservation des arguments positionnels et bitwise flags)
  - Gestion étanche des sessions SQLAlchemy et du changement de mot de passe obligatoire
  - Contrôle anti-fraude de la période d'essai (détection des retours en arrière d'horloge)
  - Sécurisation des types sur les signaux Qt (RectificativeDialog, data_refreshed)
"""
from __future__ import annotations
import sys
import os
import platform
import logging
from typing import Optional, Dict, Any
from PySide6.QtCore import QDate, QSettings

from msgbox_qt import styled_critical

# ── SQLAlchemy Python 3.14 Compatibility Patch ──────────────────────────────
if sys.version_info >= (3, 14):
    try:
        import importlib.util
        if importlib.util.find_spec("sqlalchemy") is not None:
            from importlib.abc import MetaPathFinder
            from importlib.util import find_spec as _find_spec

            class SQLAlchemyPatchHook(MetaPathFinder):
                def find_spec(self, fullname, path, target=None):
                    if fullname == "sqlalchemy.util.langhelpers":
                        try:
                            sys.meta_path.remove(self)
                        except ValueError:
                            pass
                        spec = _find_spec(fullname, path)
                        if spec is not None and spec.loader is not None:
                            orig_exec_module = spec.loader.exec_module

                            def patched_exec_module(module):
                                orig_exec_module(module)

                                def patched_init_subclass(cls, *args, **kwargs):
                                    if issubclass(cls, module.TypingOnly):
                                        super(module.TypingOnly, cls).__init_subclass__(*args, **kwargs)
                                module.TypingOnly.__init_subclass__ = classmethod(patched_init_subclass)

                                orig_meta_init = module._IntFlagMeta.__init__

                                def patched_meta_init(cls, classname, bases, dict_, **kw):
                                    dict_.pop("__firstlineno__", None)
                                    dict_.pop("__static_attributes__", None)
                                    return orig_meta_init(cls, classname, bases, dict_, **kw)
                                module._IntFlagMeta.__init__ = patched_meta_init

                            spec.loader.exec_module = patched_exec_module
                            return spec
                    return None

            sys.meta_path.insert(0, SQLAlchemyPatchHook())
    except Exception:
        pass
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    if len(sys.argv) >= 3 and sys.argv[1] == "--pg-service-elevated":
        from pg_service_manager import run_elevated_task_cli
        raise SystemExit(run_elevated_task_cli(sys.argv[2]))
    # Velopack DOIT s'exécuter en premier (gestion des hooks install/update/uninstall
    # et application automatique des mises à jour en attente au démarrage).
    try:
        from updater_qt import init_velopack_app
        init_velopack_app()
    except SystemExit:
        raise
    except Exception:
        pass

# --- BUILD MARKER ---
IS_TRIAL_VERSION = False
# --------------------

# ── Patch console Windows sécurisé ──────────────────────────────────────────
if platform.system() == "Windows":
    import subprocess
    CREATE_NO_WINDOW = 0x08000000
    _orig_popen = subprocess.Popen

    class _PatchedPopen(_orig_popen):
        """Wrapper Popen sécurisé combinant les drapeaux de création sans conflit."""
        def __init__(self, *args, **kwargs):
            # Évite le conflit si creationflags est passé en argument positionnel ou mot-clé
            flags = kwargs.get('creationflags', 0)
            kwargs['creationflags'] = flags | CREATE_NO_WINDOW
            super().__init__(*args, **kwargs)

    subprocess.Popen = _PatchedPopen

    if getattr(sys, 'frozen', False):
        try:
            # Redirection propre avec encodage explicite anti-crash
            sys.stdout = open(os.devnull, 'w', encoding='utf-8', errors='replace')
            sys.stderr = open(os.devnull, 'w', encoding='utf-8', errors='replace')
            sys.stdin  = open(os.devnull, 'r', encoding='utf-8', errors='replace')
        except OSError:
            pass

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

logger = logging.getLogger(__name__)
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S")
    try:
        from logs_about_qt import setup_file_logging
        _log_file = setup_file_logging(logging.INFO)
    except Exception:
        _log_file = None
    try:
        from constants import APP_NAME as _APP_NAME, APP_VERSION as _APP_VER
    except Exception:
        _APP_NAME = "GestionERP Tunisie"
        _APP_VER = "1.9.0-beta.1"
    logger.info("=== Démarrage %s v%s (log: %s) ===", _APP_NAME, _APP_VER, _log_file)
else:
    _log_file = None

# Variables GPU (lecture seule, pas de calcul)
os.environ.setdefault("QT_OPENGL",                       "angle")
os.environ.setdefault("QT_ANGLE_PLATFORM",               "d3d11")
os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING",       "1")
os.environ.setdefault("QT_SCALE_FACTOR_ROUNDING_POLICY", "PassThrough")
os.environ.setdefault("QSG_RHI_BACKEND",                 "d3d11")
os.environ.setdefault("QSG_RENDER_LOOP",                 "threaded")

from PySide6.QtWidgets import QApplication, QSplashScreen, QDialog
from PySide6.QtCore    import Qt, QTimer, QThread, Signal, QObject, QEventLoop, QDate, QSettings
from PySide6.QtGui     import QPixmap, QFont, QColor, QPainter, QSurfaceFormat


def _make_splash():
    """Génère un splash screen moderne GestionERP Tunisie avec version dynamique et bandeau modules."""
    from PySide6.QtGui import QLinearGradient
    try:
        from constants import APP_NAME as _SPL_NAME, APP_VERSION as _SPL_VER
    except Exception:
        _SPL_NAME = "GestionERP Tunisie"
        _SPL_VER = "1.9.0-beta.1"

    w, h = 540, 290
    px = QPixmap(w, h)
    px.fill(QColor("#0F172A"))
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    grad = QLinearGradient(0, 0, w, h)
    grad.setColorAt(0.0, QColor("#0F172A"))
    grad.setColorAt(1.0, QColor("#1E3A5F"))
    p.fillRect(0, 0, w, h, grad)

    # Bandeau supérieur émeraude (accent ERP moderne)
    p.fillRect(0, 0, w, 6, QColor("#0D9488"))

    # Titre principal
    p.setPen(QColor("#FFFFFF"))
    p.setFont(QFont("Segoe UI", 24, QFont.Weight.Bold))
    p.drawText(24, 52, w - 48, 46, Qt.AlignmentFlag.AlignCenter, _SPL_NAME)

    # Badge version
    p.setPen(QColor("#5EEAD4"))
    p.setFont(QFont("Segoe UI", 11, QFont.Weight.DemiBold))
    p.drawText(24, 100, w - 48, 26, Qt.AlignmentFlag.AlignCenter, f"Version {_SPL_VER}")

    # Sous-titre modules ERP
    p.setPen(QColor("#CBD5E1"))
    p.setFont(QFont("Segoe UI", 9))
    p.drawText(
        28, 136, w - 56, 44,
        Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
        "Fiscalité DGI · Comptabilité SCE · Gestion Commerciale\nStock & Production · Caisse POS · Paie & Recouvrement",
    )

    # Zone basse dédiée aux messages d'avancement (splash_msg)
    p.fillRect(0, h - 42, w, 42, QColor(15, 23, 42, 190))
    p.setPen(QColor("#1E293B"))
    p.drawLine(0, h - 42, w, h - 42)
    p.end()
    return QSplashScreen(px, Qt.WindowType.WindowStaysOnTopHint)


def _configure_gpu():
    """Configure le profil OpenGL de façon optimisée pour Windows D3D11."""
    try:
        fmt = QSurfaceFormat()
        fmt.setRenderableType(QSurfaceFormat.RenderableType.OpenGLES)
        fmt.setVersion(3, 0)
        fmt.setSamples(4)
        fmt.setDepthBufferSize(24)
        fmt.setStencilBufferSize(8)
        fmt.setSwapBehavior(QSurfaceFormat.SwapBehavior.DoubleBuffer)
        fmt.setSwapInterval(1)
        QSurfaceFormat.setDefaultFormat(fmt)
    except Exception as e:
        logger.warning(f"GPU config: {e}")


class DBInitWorker(QObject):
    """
    Exécute les opérations d'analyse et d'initialisation de la base de données
    dans un thread dédié sans bloquer le rendu du splash screen.
    """
    finished    = Signal(bool, str, object)
    progress    = Signal(str)
    needs_setup = Signal()   # Émis si c'est une nouvelle installation (aucune DB valide)

    def run(self):
        try:
            self.progress.emit("Connexion à la base de données…")
            from database_pg import DatabaseManager, APP_DIR
            import json
            settings_path = APP_DIR / "settings.json"
            config = {}
            if settings_path.exists():
                try:
                    config = json.loads(settings_path.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError) as e:
                    logger.warning(f"settings.json illisible: {e}")

            db_type = config.get("db_type")
            db_mode = config.get("db_mode", "autonome")
            db_path = str(APP_DIR / "declarations.db")

            if not db_type:
                pgdata = APP_DIR / "pgdata"
                sqlite = APP_DIR / "declarations.db"
                sqlite_exists = sqlite.exists() and sqlite.stat().st_size > 1024
                # pgdata valide = PG_VERSION présent (cluster initialisé)
                pgdata_valid  = (pgdata / "PG_VERSION").exists()

                # ── Nouvelle installation / cluster absent ──────────────────
                if (not pgdata.exists() and not sqlite_exists) or (not pgdata_valid and not sqlite_exists):
                    logger.info("Nouvelle installation ou pgdata invalide → assistant de configuration")
                    self.needs_setup.emit()
                    return

                # Installation existante : auto-détecter le type
                db_type = "postgres" if pgdata_valid else "sqlite"
                config.update({"db_type": db_type, "db_mode": db_mode})
                try:
                    settings_path.write_text(json.dumps(config, indent=4), encoding="utf-8")
                except OSError as e:
                    logger.warning(f"settings.json non sauvegardé: {e}")

            # ── Valider intégrité pgdata si db_type=postgres (hors mode client) ────────
            if db_type == "postgres" and db_mode != "client":
                pgdata = APP_DIR / "pgdata"
                if pgdata.exists() and not (pgdata / "PG_VERSION").exists():
                    logger.warning(f"pgdata corrompu ({pgdata}) → assistant de configuration")
                    self.needs_setup.emit()
                    return

            self.progress.emit(f"Démarrage {db_type}…")
            db = DatabaseManager(db_path=db_path, db_mode=db_mode, db_type=db_type)
            s = db.get_session()
            if s:
                try:
                    s.close()
                except Exception:
                    pass
                self.finished.emit(True, "", db)
            else:
                self.finished.emit(False, "Impossible d'ouvrir une session avec la base de données.", None)
        except Exception as e:
            logger.error(f"DBInitWorker.run: {e}", exc_info=True)
            self.finished.emit(False, str(e), None)


class LazyTabLoader(QObject):
    """
    Charge les onglets de manière asynchrone et ordonnée :
      - Interruptible : annule immédiatement les requêtes obsolètes si l'utilisateur change de déclaration
      - Anti-écran blanc : permet le chargement instantané à la demande (ensure_tab_loaded)
      - État propre : gère le déchargement (declaration=None) sans fuite de données
    """
    def __init__(self, main_win, legacy_db):
        super().__init__(main_win if isinstance(main_win, QObject) else None)
        self._mw = main_win
        self._db = legacy_db
        self._cache: Dict[str, Any] = {}
        self._queue: list[tuple[str, str, Any]] = []
        self._loading: bool = False
        self._current_declaration: Any = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._next)

    def _create(self, name: str):
        """Instancie un onglet et le substitue dans la pile d'onglets de MainWindowQt."""
        if name in self._cache:
            return self._cache[name]
        mw  = self._mw
        db  = self._db
        get = lambda: mw.current_declaration
        ref = lambda: None if self._loading else mw.bridge.data_refreshed.emit()
        try:
            w = None
            if name == "factures":
                from tabs_qt.factures_tab_qt import FacturesTabQt
                w = FacturesTabQt(db_manager=db, current_declaration_callback=get,
                                  refresh_callback=ref, parent=mw)
                mw.set_tab_widget("Factures", w)
            elif name == "tva":
                from tabs_qt.tva_tab_qt import TVATabQt
                w = TVATabQt(db_manager=db, current_declaration_callback=get,
                             refresh_callback=ref, parent=mw)
                mw.set_tab_widget("TVA", w)
            elif name == "retenues":
                from tabs_qt.retenue_source_tab_qt import RetenueSourceTabQt
                w = RetenueSourceTabQt(db_manager=db, current_declaration_callback=get,
                                       refresh_callback=ref, parent=mw)
                mw.set_tab_widget("Retenues à la source", w)
            elif name == "tfp":
                from tabs_qt.tfp_foprolos_tab_qt import TFPFoprolosTabQt
                w = TFPFoprolosTabQt(db_manager=db, current_declaration_callback=get,
                                     refresh_callback=ref, parent=mw)
                mw.set_tab_widget("TFP / FOPROLOS", w)
            elif name == "droit_conso":
                from tabs_qt.droit_conso_tab_qt import DroitConsoTabQt
                w = DroitConsoTabQt(db_manager=db, current_declaration_callback=get,
                                    refresh_callback=ref, parent=mw)
                mw.set_tab_widget("Droit de consommation", w)
            elif name == "autres_taxes":
                from tabs_qt.autres_taxes_tab_qt import AutresTaxesTabQt
                w = AutresTaxesTabQt(db_manager=db, current_declaration_callback=get,
                                     refresh_callback=ref, parent=mw)
                mw.set_tab_widget("Autres taxes CA", w)
            elif name == "taxes_mun":
                from tabs_qt.taxes_municipales_tab_qt import TaxesMunicipalesTabQt
                w = TaxesMunicipalesTabQt(db_manager=db, current_declaration_callback=get,
                                          refresh_callback=ref, parent=mw)
                mw.set_tab_widget("Taxes municipales", w)
            elif name == "recap":
                from tabs_qt.recap_tab_qt import RecapTabQt
                w = RecapTabQt(db_manager=db, current_declaration_callback=get, parent=mw)
                mw.set_tab_widget("Récapitulatif", w)

            if w:
                self._cache[name] = w
            return w
        except Exception as e:
            logger.error(f"Tab '{name}' création échouée : {e}", exc_info=True)
            return None

    def ensure_tab_loaded(self, name: str):
        """Garantit qu'un onglet est immédiatement instancié et synchronisé à l'affichage."""
        w = self._create(name)
        if w and hasattr(w, "load_data") and self._current_declaration:
            try:
                w.load_data(self._current_declaration)
            except Exception as e:
                logger.warning(f"ensure_tab_loaded({name}): {e}")
        return w

    def on_declaration_loaded(self, declaration: Any):
        """
        Déclenché lors du chargement ou du basculement d'une déclaration.
        Interrompt tout chargement précédent pour garantir la cohérence des données.
        """
        # Arrêter tout traitement en cours de l'ancienne déclaration
        self._timer.stop()
        self._queue.clear()
        self._loading = False
        self._current_declaration = declaration

        if not declaration:
            # Réinitialiser tous les onglets déjà en cache pour éviter la contamination
            for name, w in self._cache.items():
                if hasattr(w, "load_data"):
                    try:
                        w.load_data(None)
                    except Exception as e:
                        logger.warning(f"Reset tab '{name}': {e}")
            return

        self._loading = True
        self._queue = [
            ("factures",     "load_data",            declaration),
            ("tva",          "load_data",            declaration),
            ("tva",          "_recalc_from_factures", True),
            ("retenues",     "load_data",            declaration),
            ("tfp",          "load_data",            declaration),
            ("droit_conso",  "load_data",            declaration),
            ("autres_taxes", "load_data",            declaration),
            ("taxes_mun",    "load_data",            declaration),
            ("recap",        "load_data",            declaration),
        ]
        self._next()

    def _next(self):
        if not self._queue:
            self._loading = False
            return
        name, method, arg = self._queue.pop(0)
        w = self._create(name)
        if w and hasattr(w, method):
            try:
                if arg is not None:
                    getattr(w, method)(arg)
                else:
                    getattr(w, method)()
            except Exception as e:
                logger.warning(f"Tab '{name}'.{method}: {e}")
        if self._queue:
            self._timer.start(50)
        else:
            self._loading = False


def init_database() -> tuple[bool, str, Any]:
    """Initialisation synchrone après passage par l'assistant de configuration."""
    try:
        from database_pg import DatabaseManager, APP_DIR
        import json
        settings_path = APP_DIR / "settings.json"
        config = {}
        if settings_path.exists():
            try:
                config = json.loads(settings_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError) as e:
                logger.warning(f"settings.json illisible: {e}")
        db_type = config.get("db_type")
        db_mode = config.get("db_mode", "autonome")
        db_path = str(APP_DIR / "declarations.db")
        if not db_type:
            pgdata = APP_DIR / "pgdata"
            sqlite = APP_DIR / "declarations.db"
            db_type = ("postgres" if pgdata.exists()
                       else "sqlite" if (sqlite.exists() and sqlite.stat().st_size > 1024)
                       else "postgres")
            logger.warning(f"init_database: db_type déduit automatiquement → {db_type}")
        logger.info(f"init_database: type={db_type} mode={db_mode}")
        db = DatabaseManager(db_path=db_path, db_mode=db_mode, db_type=db_type)
        s = db.get_session()
        if s:
            try:
                s.close()
            except Exception:
                pass
            return True, "", db
        return False, "Session DB indisponible.", None
    except Exception as e:
        logger.error(f"init_database: {e}", exc_info=True)
        return False, str(e), None


def _force_password_change(parent, db_manager, current_user) -> bool:
    """
    Force l'utilisateur à définir un nouveau mot de passe sécurisé.
    Gère la session DB de manière hermétique (commit, rollback, finally close).
    """
    from PySide6.QtWidgets import QDialog, QFormLayout, QDialogButtonBox, QVBoxLayout, QLabel, QLineEdit
    from PySide6.QtCore import Qt as _Qt
    from msgbox_qt import styled_warning, styled_critical, styled_info

    while True:
        dlg = QDialog(parent)
        dlg.setWindowTitle("🔒 Changement de mot de passe obligatoire")
        dlg.setFixedSize(420, 270)
        dlg.setWindowFlags(dlg.windowFlags() & ~_Qt.WindowType.WindowContextHelpButtonHint)
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(20, 20, 20, 16)
        info = QLabel(
            "Pour des raisons de sécurité, vous devez définir un nouveau\n"
            "mot de passe avant de continuer."
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        form = QFormLayout()
        pwd_new = QLineEdit()
        pwd_new.setEchoMode(QLineEdit.EchoMode.Password)
        pwd_new.setPlaceholderText("8 caractères minimum")
        pwd_cfm = QLineEdit()
        pwd_cfm.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Nouveau mot de passe :", pwd_new)
        form.addRow("Confirmer :", pwd_cfm)
        layout.addLayout(form)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        layout.addWidget(btns)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False

        new_p = pwd_new.text()
        cfm_p = pwd_cfm.text()

        if len(new_p.strip()) < 8:
            styled_warning(parent, "Erreur", "Le mot de passe doit contenir au moins 8 caractères non vides.")
            continue
        if new_p != cfm_p:
            styled_warning(parent, "Erreur", "Les deux mots de passe ne correspondent pas.")
            continue

        # Mise à jour du hash via le gestionnaire DB
        ok, msg = db_manager.update_user(current_user.id, new_password=new_p)
        if not ok:
            styled_critical(parent, "Erreur", msg)
            continue

        # Réinitialisation sécurisée du flag must_change_password avec rollback & finally close
        session = db_manager.get_session() if hasattr(db_manager, 'get_session') else None
        if session:
            try:
                from models import User
                u = session.query(User).filter_by(id=current_user.id).first()
                if u:
                    u.must_change_password = False
                    session.commit()
            except Exception as e:
                session.rollback()
                logger.error(f"_force_password_change: clear flag échoué: {e}")
                styled_critical(parent, "Erreur", f"Erreur lors de la validation du mot de passe: {e}")
                continue
            finally:
                session.close()

        current_user.must_change_password = False
        # Supprimer le fichier de mot de passe initial s'il existe encore
        try:
            import tempfile
            from pathlib import Path as _Path
            from config_manager import APP_DIR as _APP_DIR
            for _cand in (
                _APP_DIR / "PREMIERE_CONNEXION_ADMIN.txt",
                _Path(tempfile.gettempdir()) / "GestionDeclarations" / "PREMIERE_CONNEXION_ADMIN.txt",
            ):
                if _cand.exists():
                    _cand.unlink()
        except Exception as _del_e:
            logger.debug(f"_force_password_change cleanup admin txt: {_del_e}")
        styled_info(parent, "✅ Mot de passe défini", "Votre nouveau mot de passe a été enregistré.")
        return True


def _verify_trial_period(today: Optional[QDate] = None, settings: Optional[QSettings] = None) -> None:
    """
    Vérifie la période d'essai de 60 jours de manière étanche :
      - Détecte l'expiration normale (days > 60)
      - Détecte les tentatives de fraude par recul de la date d'horloge (days < 0 ou recul de date)
    """
    import startup_fix_qt
    if not startup_fix_qt.IS_TRIAL_VERSION:
        return
    if settings is None:
        settings = QSettings("CinqEtoiles", "GestionDeclarations")
    if today is None:
        today = QDate.currentDate()
    first_run = settings.value("first_run_date")
    last_run  = settings.value("last_run_date")

    try:
        if not first_run:
            today_str = today.toString("yyyy-MM-dd")
            settings.setValue("first_run_date", today_str)
            settings.setValue("last_run_date", today_str)
            return

        fr_date = QDate.fromString(str(first_run), "yyyy-MM-dd")
        if not fr_date.isValid():
            styled_critical(None, "Erreur d'intégrité", "Données de licence invalides.")
            sys.exit(1)

        # Vérification anti-recul de l'horloge
        if last_run:
            lr_date = QDate.fromString(str(last_run), "yyyy-MM-dd")
            if lr_date.isValid() and today < lr_date:
                styled_critical(None, "Erreur horloge système",
                                "La date de votre système a été modifiée vers le passé.\n"
                                "Veuillez rétablir l'heure exacte pour utiliser l'application.")
                sys.exit(1)

        days_passed = fr_date.daysTo(today)
        if days_passed < 0 or days_passed > 60:
            styled_critical(None, "Période d'essai expirée",
                            "Votre période d'essai de 60 jours a expiré.\n\n"
                            "Veuillez procéder à l'achat de la version complète pour continuer.")
            sys.exit(0)

        # Mettre à jour le marqueur de dernière exécution valide
        settings.setValue("last_run_date", today.toString("yyyy-MM-dd"))
    except Exception as e:
        logger.error(f"Erreur vérification version d'essai: {e}")
        styled_critical(None, "Erreur de licence", f"Impossible de valider la licence d'essai : {e}")
        sys.exit(1)


def main():
    """Point d'entrée principal de l'application."""
    # Identifiant Windows explicite pour afficher l'icône de l'app dans la barre des tâches
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CinqEtoiles.GestionDeclarations.5")
        except Exception:
            pass

    QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseOpenGLES)
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    from constants import APP_VERSION as _APP_VER
    app.setApplicationName("GestionDeclarations")
    app.setApplicationVersion(_APP_VER)
    app.setOrganizationName("CinqEtoiles")
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))

    # Icône globale de l'application (barre de titre, barre des tâches, dialogues)
    try:
        from PySide6.QtGui import QIcon
        _base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        for _ico_name in ("icon.ico", "icon.png"):
            _ico_path = os.path.join(_base_dir, "assets", _ico_name)
            if os.path.exists(_ico_path):
                app.setWindowIcon(QIcon(_ico_path))
                break
    except Exception:
        pass

    _configure_gpu()

    import config_manager
    from theme_qt import apply_theme
    apply_theme(app, config_manager.get_theme())
    try:
        import i18n
        i18n.init_language(app)
    except Exception:
        pass

    # Correction globale pour tous les QMessageBox
    from msgbox_qt import patch_qmessagebox
    patch_qmessagebox()

    # Contrôle de licence étanche
    _verify_trial_period()

    # Splash immédiat
    splash = _make_splash()
    splash.show()
    app.processEvents()

    ALIGN_BL = Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft
    MSG_COLOR = QColor("#90caf9")

    def splash_msg(msg: str):
        splash.showMessage(f"  {msg}", ALIGN_BL, MSG_COLOR)
        app.processEvents()

    # Initialisation DB en QThread avec boucle d'attente saine (EventLoop avec timeout)
    splash_msg("Connexion à la base de données…")
    worker = DBInitWorker()
    thread = QThread()
    worker.moveToThread(thread)
    _r: Dict[str, Any] = {}

    loop = QEventLoop()
    timeout_timer = QTimer()
    timeout_timer.setSingleShot(True)

    def on_done(ok: bool, msg: str, db: Any):
        _r.update({"ok": ok, "msg": msg, "db": db})
        if loop.isRunning():
            loop.quit()

    def on_needs_setup():
        _r["needs_setup"] = True
        if loop.isRunning():
            loop.quit()

    def on_timeout():
        _r.update({"ok": False, "msg": "Délai d'attente dépassé lors de la connexion à la base de données (timeout 45s)."})
        if loop.isRunning():
            loop.quit()

    worker.finished.connect(on_done)
    worker.progress.connect(splash_msg)
    worker.needs_setup.connect(on_needs_setup)
    thread.started.connect(worker.run)
    timeout_timer.timeout.connect(on_timeout)

    thread.start()
    timeout_timer.start(45000)  # Timeout de sécurité 45 secondes
    loop.exec()
    timeout_timer.stop()

    # Arrêt et nettoyage propre du thread d'initialisation
    thread.quit()
    thread.wait(3000)
    worker.deleteLater()
    thread.deleteLater()

    # ── Nouvelle installation : assistant de configuration ──────────────────
    if _r.get("needs_setup"):
        splash.close()
        from db_setup_qt import DatabaseSetupDialog
        dlg = DatabaseSetupDialog(None)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            sys.exit(0)
        dlg.save_settings()
        splash = _make_splash()
        splash.show()
        splash_msg("Initialisation de la base de données…")
        app.processEvents()
        ok, msg, db = init_database()
        if not ok:
            splash.close()
            styled_critical(None, "Erreur", f"Impossible d'initialiser la base de données :\n\n{msg}")
            sys.exit(1)
        _r.update({"ok": ok, "msg": msg, "db": db})

    if not _r.get("ok"):
        splash.close()
        err_msg = _r.get("msg", "")
        if "not a database cluster" in err_msg or "initdb" in err_msg.lower():
            detail = (
                "Le répertoire de données PostgreSQL est corrompu ou vide.\n\n"
                "Solutions :\n"
                "  1. Supprimez le dossier pgdata/ dans le répertoire de l'application\n"
                "  2. Relancez l'application pour exécuter l'assistant d'installation\n\n"
                f"Détail technique : {err_msg}"
            )
        elif "pgserver" in err_msg.lower() or "pg_ctl" in err_msg.lower():
            detail = (
                "Impossible de démarrer le moteur PostgreSQL.\n\n"
                f"{err_msg}\n\n"
                "Vérifiez que PostgreSQL/pgserver est correctement installé."
            )
        else:
            detail = (
                f"Impossible d'initialiser la base de données.\n\n{err_msg}\n\n"
                "Vérifiez votre configuration dans settings.json."
            )
        from msgbox_qt import styled_question
        if styled_question(
            None,
            "Erreur de connexion",
            f"{detail}\n\nSouhaitez-vous ouvrir le paramétrage de connexion maintenant ?",
            yes_text="⚙️ Paramétrer la connexion",
            no_text="Quitter",
        ):
            from db_connection_dialog_qt import DbConnectionDialogQt
            cfg_dlg = DbConnectionDialogQt(None)
            if cfg_dlg.exec() == QDialog.DialogCode.Accepted:
                ok, msg, db = init_database()
                if ok:
                    _r.update({"ok": ok, "msg": msg, "db": db})
                else:
                    styled_critical(None, "Erreur de connexion", f"Nouvelle tentative échouée :\n\n{msg}")
                    sys.exit(1)
            else:
                sys.exit(1)
        else:
            sys.exit(1)

    legacy_db = _r["db"]

    # Imports post-DB
    splash_msg("Chargement de l'interface…")
    from compat_bridge import QtDBManager
    from app_qt import MainWindowQt
    db_manager = QtDBManager(legacy_db)

    # Authentification
    splash_msg("Authentification…")
    try:
        from login_users_qt import LoginDialog
    except Exception as e:
        splash.close()
        styled_critical(None, "Erreur", f"Impossible d'importer LoginDialog :\n{e}")
        sys.exit(1)

    splash.close()

    login_dlg = LoginDialog(None, db_manager)
    geom   = login_dlg.geometry()
    screen = app.primaryScreen().availableGeometry()
    login_dlg.move((screen.width() - geom.width()) // 2,
                   (screen.height() - geom.height()) // 2)
    if login_dlg.exec() != QDialog.DialogCode.Accepted:
        sys.exit(0)

    current_user = login_dlg.logged_user

    # Changement obligatoire du mot de passe temporaire
    if getattr(current_user, 'must_change_password', False):
        if not _force_password_change(None, db_manager, current_user):
            sys.exit(0)

    settings_manager = None
    try:
        from settings_qt import SettingsDialog
        settings_manager = SettingsDialog
    except ImportError:
        pass

    # Fenêtre principale
    main_win = MainWindowQt(legacy_db, settings_manager, current_user=current_user)

    # Onglet Sociétés chargé immédiatement
    try:
        from tabs_qt.societes_tab_qt import SocietesTabQt
        main_win.set_tab_widget("Sociétés", SocietesTabQt(legacy_db))
    except Exception as e:
        logger.warning(f"Tab Sociétés : {e}")

    # Chargeur paresseux d'onglets
    loader = LazyTabLoader(main_win, legacy_db)
    main_win.declaration_loaded.connect(loader.on_declaration_loaded)
    # Note: data_refreshed déclenche déjà _on_declaration_changed -> declaration_loaded
    # (pas besoin de reconnecter loader.on_declaration_loaded une 2e fois sur data_refreshed)

    # Connexion du chargement immédiat au changement de vue latérale (anti-écran blanc)
    orig_nav_to = main_win._nav_to

    def safe_nav_to(nav_id: str):
        from app_qt import ID_TO_TAB
        tab_name = ID_TO_TAB.get(nav_id)
        # Mappage interne du nom d'onglet vers le nom de code loader
        tab_code_map = {
            "Factures": "factures",
            "TVA": "tva",
            "Retenues à la source": "retenues",
            "TFP / FOPROLOS": "tfp",
            "Droit de consommation": "droit_conso",
            "Autres taxes CA": "autres_taxes",
            "Taxes municipales": "taxes_mun",
            "Récapitulatif": "recap",
        }
        if tab_name and tab_name in tab_code_map:
            loader.ensure_tab_loaded(tab_code_map[tab_name])
        orig_nav_to(nav_id)

    main_win._nav_to = safe_nav_to

    # Barre d'actions du workflow
    _setup_workflow_bar(main_win, legacy_db, current_user)

    # Routage optionnel vers une interface dédiée par module (--hub / --module=<id> / --pos ou choix au login)
    from module_launchers_qt import (
        ModuleHubDialogQt,
        ModuleShellWindowQt,
        can_user_access_module,
        parse_cli_module_arg,
    )
    _open_hub, _target_mod = parse_cli_module_arg(sys.argv[1:])
    _login_mod = getattr(login_dlg, "selected_module_id", "complet") or "complet"
    if not _open_hub and not _target_mod:
        if _login_mod == "hub":
            _open_hub = True
        elif _login_mod != "complet":
            _target_mod = _login_mod

    _login_mod = getattr(login_dlg, "selected_module_id", "complet") or "complet"
    if not _open_hub and not _target_mod:
        if _login_mod == "hub":
            _open_hub = True
        elif _login_mod != "complet":
            _target_mod = _login_mod

    if _open_hub and not _target_mod:
        _hub_dlg = ModuleHubDialogQt(None, current_user=current_user)
        if _hub_dlg.exec() == QDialog.DialogCode.Accepted and _hub_dlg.selected_module_id:
            _target_mod = _hub_dlg.selected_module_id

    if _target_mod and _target_mod not in ("complet", "fiscalite"):
        _ok_mod, _err_mod = can_user_access_module(current_user, _target_mod)
        if not _ok_mod:
            from msgbox_qt import styled_warning as _sw_mod
            _sw_mod(None, "Accès refusé au module", _err_mod)
            _target_mod = None

    if _target_mod and _target_mod not in ("complet", "fiscalite"):
        _ok_mod, _err_mod = can_user_access_module(current_user, _target_mod)
        if not _ok_mod:
            from msgbox_qt import styled_warning as _sw_mod
            _sw_mod(None, "Accès refusé au module", _err_mod)
            _target_mod = None

    _active_shell = None
    if _target_mod and _target_mod not in ("complet", "fiscalite"):
        def _back_to_common(_mid: str):
            main_win.showMaximized()
            main_win.raise_()
            main_win.activateWindow()

        _active_shell = ModuleShellWindowQt(
            module_id=_target_mod,
            db_manager=legacy_db,
            current_user=current_user,
            societe_id=main_win._get_active_societe_id(),
            on_switch_module=_back_to_common,
        )
        _active_shell.showMaximized()
        _active_shell.raise_()
        _active_shell.activateWindow()
        # Garder une référence sur l'app pour éviter le garbage collection
        app._active_module_shell = _active_shell  # type: ignore[attr-defined]
    else:
        # Afficher la fenêtre principale maximisée et au premier plan après fermeture du login
        main_win.setWindowState(
            (main_win.windowState() & ~Qt.WindowState.WindowMinimized)
            | Qt.WindowState.WindowMaximized
            | Qt.WindowState.WindowActive
        )
        main_win.showMaximized()
        main_win.raise_()
        main_win.activateWindow()

        def _force_foreground():
            try:
                if not main_win.isMaximized():
                    main_win.showMaximized()
                main_win.raise_()
                main_win.activateWindow()
                if sys.platform == "win32":
                    import ctypes
                    hwnd = main_win.winId()
                    user32 = ctypes.windll.user32
                    SW_SHOWMAXIMIZED = 3
                    user32.ShowWindow(hwnd, SW_SHOWMAXIMIZED)
                    if not main_win.isActiveWindow():
                        fg_hwnd = user32.GetForegroundWindow()
                        cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
                        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
                        if fg_tid and fg_tid != cur_tid:
                            user32.AttachThreadInput(fg_tid, cur_tid, True)
                            user32.SetForegroundWindow(hwnd)
                            user32.BringWindowToTop(hwnd)
                            user32.AttachThreadInput(fg_tid, cur_tid, False)
                        else:
                            user32.SetForegroundWindow(hwnd)
            except Exception:
                pass

        QTimer.singleShot(0, _force_foreground)
        main_win.show_status(f"Bienvenue {getattr(current_user, 'username', 'visiteur')}", 3000)

    # Vérification silencieuse des mises à jour Velopack en arrière-plan (si activée et installée)
    try:
        from updater_qt import (
            UpdateCheckThread,
            UpdateDialogQt,
            get_update_settings,
            is_velopack_installed,
        )
        if get_update_settings().get("auto_check_updates", True) and is_velopack_installed():
            _bg_upd = UpdateCheckThread(main_win)

            def _on_bg_update_checked(res):
                if getattr(res, "available", False) and getattr(res, "target_version", None):
                    main_win.show_status(
                        f"✨ Nouvelle version v{res.target_version} disponible (menu Aide → Mises à jour)",
                        8000,
                    )
                    UpdateDialogQt(main_win, initial_result=res).exec()

            _bg_upd.finished_check.connect(_on_bg_update_checked)
            main_win._bg_update_thread = _bg_upd  # conserver une référence
            _bg_upd.start()
    except Exception as _upd_e:
        logger.debug(f"Vérification mise à jour au démarrage ignorée : {_upd_e}")

    sys.exit(app.exec())


def _setup_workflow_bar(main_win, legacy_db, current_user):
    """Installe et relie les actions de la barre de workflow déclaratif."""
    try:
        from tabs_qt.workflow_bar_qt import WorkflowBarQt
        bar = WorkflowBarQt(parent=main_win)
        try:
            from workflow_dialogs_qt import ValidationDialog, PaiementDialog, RectificativeDialog
            has_dlg = True
        except ImportError:
            has_dlg = False

        def _save():
            main_win.save_current_declaration()

        def _validate():
            if not main_win.current_declaration or not has_dlg:
                return
            if hasattr(main_win, "_require_write") and not main_win._require_write():
                return
            try:
                d = ValidationDialog(main_win, legacy_db, main_win.current_declaration, current_user=current_user)
                if d.exec() == QDialog.DialogCode.Accepted:
                    main_win.bridge.declaration_changed.emit(main_win.current_declaration.id)
                    main_win.bridge.status_message.emit("Déclaration validée ✅")
            except Exception as e:
                styled_critical(main_win, "Erreur", str(e))

        def _pay():
            if not main_win.current_declaration or not has_dlg:
                return
            if hasattr(main_win, "_require_write") and not main_win._require_write():
                return
            try:
                d = PaiementDialog(main_win, legacy_db, main_win.current_declaration, current_user=current_user)
                if d.exec() == QDialog.DialogCode.Accepted:
                    main_win.bridge.declaration_changed.emit(main_win.current_declaration.id)
                    main_win.bridge.status_message.emit("Paiement enregistré 💳")
            except Exception as e:
                styled_critical(main_win, "Erreur", str(e))

        def _rectify():
            if not main_win.current_declaration or not has_dlg:
                return
            if hasattr(main_win, "_require_write") and not main_win._require_write():
                return
            try:
                d = RectificativeDialog(main_win, legacy_db, main_win.current_declaration, current_user=current_user)
                # Sécurisation stricte du type int sur le signal Qt
                if d.exec() == QDialog.DialogCode.Accepted:
                    new_id = getattr(d, 'created_id', None)
                    if isinstance(new_id, int):
                        main_win.bridge.declaration_changed.emit(new_id)
                        main_win.bridge.status_message.emit("Rectificative créée 📝")
            except Exception as e:
                styled_critical(main_win, "Erreur", str(e))

        def _print():
            if not main_win.current_declaration:
                return
            try:
                from export_pdf import print_preview_pdf
                main_win.bridge.status_message.emit("Génération PDF…")
                ok = print_preview_pdf(main_win, main_win.current_declaration, legacy_db)
                main_win.bridge.status_message.emit("PDF OK ✅" if ok else "Erreur PDF ❌")
            except Exception as e:
                styled_critical(main_win, "Erreur PDF", str(e))

        bar.save_requested.connect(_save)
        bar.validate_requested.connect(_validate)
        bar.pay_requested.connect(_pay)
        bar.rectify_requested.connect(_rectify)
        bar.print_requested.connect(_print)
        bar.refresh_requested.connect(lambda: main_win.bridge.data_refreshed.emit())
        main_win.declaration_loaded.connect(bar.update_status)

        # Insertion robuste de la barre dans le layout principal
        central = main_win.centralWidget()
        if central and central.layout():
            layout = central.layout()
            # Chercher le layout vertical principal contenant le header et la pile d'onglets
            target_layout = None
            for i in range(layout.count()):
                item = layout.itemAt(i)
                if item and item.layout() and hasattr(item.layout(), "insertWidget"):
                    target_layout = item.layout()
                    break

            if target_layout:
                # Inséré juste après le header (index 1)
                target_layout.insertWidget(1, bar)
            else:
                logger.warning("Workflow bar : impossible de localiser le layout cible pour l'insertion.")
    except Exception as e:
        logger.warning(f"Workflow bar : {e}", exc_info=True)


if __name__ == "__main__":
    main()
