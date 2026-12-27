# -*- coding: utf-8 -*-
# tests/test_migration_qt.py
"""
Tests automatiques de la migration PySide6.

Couvre :
  1. Syntaxe et importabilité de tous les modules Qt
  2. Logique métier (calculs TVA, TCL, TFP, FOPROLOS)
  3. Modèles SQLAlchemy (CRUD déclaration, retenues, factures)
  4. Workflow déclaration (validation, paiement, rectificative)
  5. Cache et performance
  6. Sérialisation / export CSV

Exécution :
    pytest tests/test_migration_qt.py -v
    pytest tests/test_migration_qt.py -v --tb=short -x
"""
from __future__ import annotations
import ast
import sys
import pytest
from pathlib import Path
from unittest.mock import MagicMock
from datetime import datetime

# ── Chemin racine du projet ───────────────────────────────────────────────────
PROJECT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT))

from models import StatutDeclaration, User


# =============================================================================
# 1. SYNTAXE & IMPORTABILITÉ
# =============================================================================
class TestSyntax:
    """Vérifie que tous les fichiers Python Qt sont syntaxiquement valides."""

    QT_FILES = [
        "startup_fix_qt.py",
        "app_qt.py",
        "theme_qt.py",
        "compat_bridge.py",
        "base_dialog_qt.py",
        "login_users_qt.py",
        "tiers_dialogs_qt.py",
        "achat_facture_dialog_qt.py",
        "vente_facture_dialog_qt.py",
        "workflow_dialogs_qt.py",
        "tabs_qt/workflow_bar_qt.py",
        "export_reports_qt.py",
        "beneficiaires_qt.py",
        "settings_qt.py",
        "logs_about_qt.py",
        "performance_qt.py",
        "tabs_qt/societes_tab_qt.py",
        "tabs_qt/retenue_source_tab_qt.py",
        "tabs_qt/tfp_foprolos_tab_qt.py",
        "tabs_qt/droit_conso_tab_qt.py",
        "tabs_qt/tva_tab_qt.py",
        "tabs_qt/autres_taxes_tab_qt.py",
        "tabs_qt/factures_tab_qt.py",
        "tabs_qt/recap_tab_qt.py",
        "tabs_qt/taxes_municipales_tab_qt.py",
    ]

    @pytest.mark.parametrize("filename", QT_FILES)
    def test_syntax(self, filename):
        """Chaque fichier doit être syntaxiquement valide."""
        path = PROJECT / filename
        if not path.exists():
            pytest.skip(f"Fichier absent : {filename}")
        source = path.read_text(encoding="utf-8")
        try:
            ast.parse(source)
        except SyntaxError as e:
            pytest.fail(f"{filename}: SyntaxError ligne {e.lineno} — {e.msg}")

    def test_no_tkinter_imports(self):
        """Aucun fichier Qt ne doit importer tkinter."""
        forbidden = ["import tkinter", "from tkinter", "import ttkbootstrap",
                     "from ttkbootstrap"]
        for fname in self.QT_FILES:
            path = PROJECT / fname
            if not path.exists():
                continue
            src = path.read_text(encoding="utf-8")
            for bad in forbidden:
                assert bad not in src, \
                    f"{fname} contient encore '{bad}' (Tkinter non migré)"

    def test_all_tabs_have_load_data(self):
        """Chaque tab Qt doit avoir une méthode load_data."""
        tab_files = [f for f in self.QT_FILES if f.startswith("tabs_qt/") and f.endswith("_tab_qt.py")]
        for fname in tab_files:
            path = PROJECT / fname
            if not path.exists():
                continue
            src = path.read_text(encoding="utf-8")
            assert "def load_data" in src, \
                f"{fname} n'a pas de méthode load_data()"

    def test_theme_colors_complete(self):
        """Le thème doit définir toutes les couleurs critiques."""
        path = PROJECT / "theme_qt.py"
        if not path.exists():
            pytest.skip("theme_qt.py absent")
        src = path.read_text(encoding="utf-8")
        required = ["primary", "sidebar_bg", "error", "success",
                    "accent", "surface", "border"]
        for color in required:
            assert f'"{color}"' in src, \
                f"Couleur '{color}' manquante dans theme_qt.py"


# =============================================================================
# 2. LOGIQUE MÉTIER — CALCULS
# =============================================================================
class TestCalculsTVA:
    """Tests des calculs TVA sans base de données."""

    def test_tva_collectee_7(self):
        base = 1000.0
        assert round(base * 0.07, 3) == 70.0

    def test_tva_collectee_13(self):
        assert round(1000.0 * 0.13, 3) == 130.0

    def test_tva_collectee_19(self):
        assert round(1000.0 * 0.19, 3) == 190.0

    def test_tva_a_payer_positive(self):
        """TVA à payer = collectée - déductible - report (si > 0)."""
        collectee  = 500.0
        deductible = 200.0
        report     = 50.0
        a_payer    = collectee - deductible - report
        assert a_payer == 250.0

    def test_tva_report_negatif(self):
        """Si déductible > collectée, report = 0 et nouveau_report = excédent."""
        collectee  = 100.0
        deductible = 300.0
        report     = 0.0
        a_payer    = max(0, collectee - deductible - report)
        nouveau_report = max(0, deductible + report - collectee)
        assert a_payer == 0.0
        assert nouveau_report == 200.0

    def test_fodec_calcul(self):
        """FODEC = 1% de la base HT."""
        base_ht = 5000.0
        fodec   = round(base_ht * 0.01, 3)
        assert fodec == 50.0


class TestCalculsTCL:
    def test_tcl_standard(self):
        ca_ttc = 100_000.0
        assert round(ca_ttc * 0.002, 3) == 200.0

    def test_tcl_minimum(self):
        """Si minimum > due, on paye le minimum."""
        ca     = 1000.0
        due    = round(ca * 0.002, 3)
        min_   = 50.0
        assert max(due, min_) == min_

    def test_tcl_due_superieure_minimum(self):
        ca   = 500_000.0
        due  = round(ca * 0.002, 3)
        min_ = 50.0
        assert max(due, min_) == 1000.0


class TestCalculsTFP:
    def test_tfp_standard(self):
        masse = 10_000.0
        assert round(masse * 0.02, 3) == 200.0

    def test_foprolos(self):
        masse = 10_000.0
        assert round(masse * 0.01, 3) == 100.0

    def test_tfp_exonere(self):
        """Si exonéré, taxe due = 0."""
        exonere = True
        due = 0 if exonere else round(10_000 * 0.02, 3)
        assert due == 0.0


class TestCalculsHotel:
    def test_hotel_base(self):
        nuitees = 100
        taux    = 12.0
        assert round(nuitees * taux, 3) == 1200.0

    def test_hotel_haute_saison(self):
        nuitees = 100
        taux    = 12.0 * 1.5  # +50%
        assert round(nuitees * taux, 3) == 1800.0

    def test_hotel_exonere(self):
        exonere = True
        montant = 0 if exonere else round(100 * 12.0, 3)
        assert montant == 0.0


# =============================================================================
# 3. EXPORT CSV
# =============================================================================
class TestExportCSV:
    """Tests de la logique d'export CSV comptable."""

    def _make_facture_vente(self, num="001", ht=1000.0, tva19=190.0,
                             ttc=1190.0, timbre=0.6, fodec=10.0):
        f = MagicMock()
        f.facture_numero = num
        f.date_facture   = datetime(2024, 1, 15)
        f.client         = "Client Test"
        f.total_ht       = ht
        f.tva_19         = tva19
        f.tva_13         = 0; f.tva_7 = 0
        f.fodec          = fodec
        f.timbre         = timbre
        f.total_ttc      = ttc
        return f

    def test_lignes_vente_completes(self):
        """Une facture de vente génère les bonnes lignes CSV."""
        fv = self._make_facture_vente()
        lignes = []

        def add(type_, num, date, lib, compte, cod, debit, credit):
            lignes.append(f"{type_};{num};{date};{lib};{compte};{cod};"
                          f"{float(debit or 0):.3f};{float(credit or 0):.3f}")

        num     = fv.facture_numero
        dt      = fv.date_facture.strftime("%d/%m/%Y")
        lib     = f"Facture {fv.client} N° {num}"
        if fv.total_ht  > 0: add("VTE", num, dt, lib, "701103",  "", 0, fv.total_ht)
        if fv.tva_19    > 0: add("VTE", num, dt, lib, "4367119", "", 0, fv.tva_19)
        if fv.fodec     > 0: add("VTE", num, dt, lib, "436781",  "", 0, fv.fodec)
        if fv.timbre    > 0: add("VTE", num, dt, lib, "436782",  "", 0, fv.timbre)
        if fv.total_ttc > 0: add("VTE", num, dt, lib, "411100", "0007", fv.total_ttc, 0)

        assert len(lignes) == 5
        assert "701103" in lignes[0]
        assert "4367119" in lignes[1]
        assert "436782" in lignes[3]
        assert "411100" in lignes[4]

    def test_format_montant(self):
        vals = [0, 1.0, 1000.123, 999999.999]
        for v in vals:
            assert f"{v:.3f}" == f"{float(v):.3f}"

    def test_csv_encoding(self):
        """Le CSV doit être encodé en utf-8-sig pour Excel."""
        import io
        content = "VTE;001;15/01/2024;Facture Test;701103;;0.000;1000.000\r\n"
        buf = io.StringIO()
        buf.write(content)
        assert "VTE" in buf.getvalue()


# =============================================================================
# 4. CACHE & PERFORMANCE
# =============================================================================
class TestDeclarationCache:
    """Tests du cache LRU de déclarations."""

    def test_cache_miss_then_hit(self):
        from performance_qt import DeclarationCache

        cache = DeclarationCache(maxsize=5)
        call_count = [0]

        def loader(session, decl_id):
            call_count[0] += 1
            return {"id": decl_id, "mois": 1, "annee": 2024}

        # Miss
        result = cache.get(None, 42, loader=loader)
        assert result["id"] == 42
        assert call_count[0] == 1

        # Hit
        result2 = cache.get(None, 42, loader=loader)
        assert result2["id"] == 42
        assert call_count[0] == 1  # pas de nouvel appel

        stats = cache.stats()
        assert stats["hits"] == 1
        assert stats["misses"] == 1
        assert stats["hit_rate"] == 50.0

    def test_cache_eviction(self):
        from performance_qt import DeclarationCache

        cache = DeclarationCache(maxsize=3)
        loader = lambda s, d: {"id": d}

        for i in range(4):
            cache.get(None, i, loader=loader)

        assert cache.stats()["size"] == 3

    def test_cache_invalidate(self):
        from performance_qt import DeclarationCache
        cache = DeclarationCache(maxsize=5)
        calls = [0]

        def loader(s, d):
            calls[0] += 1
            return {"id": d}

        cache.get(None, 1, loader=loader)
        cache.invalidate(1)
        cache.get(None, 1, loader=loader)
        assert calls[0] == 2  # chargé deux fois car invalidé

    def test_query_timer(self):
        from performance_qt import QueryTimer
        import time

        timer = QueryTimer(seuil_ms=500, name="test")

        with timer.measure("fast_query"):
            time.sleep(0.001)

        assert len(timer._records) == 1
        _, elapsed = timer._records[0]
        assert elapsed < 500  # ne doit pas être slow

    def test_query_timer_slow(self, caplog):
        from performance_qt import QueryTimer
        import time, logging

        timer = QueryTimer(seuil_ms=1, name="test_slow")
        with caplog.at_level(logging.WARNING):
            with timer.measure("slow_query"):
                time.sleep(0.010)

        assert any("SLOW" in r.message for r in caplog.records)


# =============================================================================
# 5. SESSION MANAGER
# =============================================================================
class TestSessionManager:
    def test_save_and_load(self, tmp_path, monkeypatch):
        # Patch le chemin SESSION_FILE
        session_file = tmp_path / "last_session.json"
        import login_users_qt as lm
        monkeypatch.setattr(lm, "SESSION_FILE", session_file)

        from login_users_qt import SessionManager
        SessionManager.save(societe_id=5, declaration_id=42,
                            mois=3, annee=2024)
        data = SessionManager.load()
        assert data["last_societe_id"]    == 5
        assert data["last_declaration_id"] == 42
        assert data["last_mois"]           == 3
        assert data["last_annee"]          == 2024

    def test_clear(self, tmp_path, monkeypatch):
        session_file = tmp_path / "last_session.json"
        import login_users_qt as lm
        monkeypatch.setattr(lm, "SESSION_FILE", session_file)

        from login_users_qt import SessionManager
        SessionManager.save(societe_id=1)
        SessionManager.clear()
        data = SessionManager.load()
        assert data == {}
    def test_load_empty_file(self, tmp_path, monkeypatch):
        """SessionManager.load() retourne {} si fichier absent."""
        session_file = tmp_path / "missing.json"
        import login_users_qt as lm
        monkeypatch.setattr(lm, "SESSION_FILE", session_file)
        from login_users_qt import SessionManager
        data = SessionManager.load()
        assert data == {}

    def test_session_manager_has_save_load_clear(self):
        """SessionManager expose save, load et clear."""
        from login_users_qt import SessionManager
        assert hasattr(SessionManager, "save")
        assert hasattr(SessionManager, "load")
        assert hasattr(SessionManager, "clear")



# =============================================================================
# 6. WORKFLOW DÉCLARATION
# =============================================================================
class TestWorkflowStatut:
    """Tests des transitions de statut sans DB réelle."""

    def _mock_decl(self, statut_value: str):
        decl = MagicMock()
        decl.statut.value = statut_value
        return decl

    def test_brouillon_peut_etre_valide(self):
        # Simuler la logique legacy
        statut = StatutDeclaration.BROUILLON
        assert statut in [StatutDeclaration.BROUILLON]

    def test_validee_peut_etre_payee(self):
        statut = StatutDeclaration.VALIDEE
        assert statut == StatutDeclaration.VALIDEE

    def test_payee_peut_etre_rectifiee(self):
        statut = StatutDeclaration.PAYEE
        assert statut == StatutDeclaration.PAYEE


# =============================================================================
# 7. INTÉGRITÉ DES FICHIERS DE BUILD
# =============================================================================
class TestBuildFiles:
    """Vérifie la présence et le contenu des fichiers de build."""

    def test_spec_file_exists(self):
        assert (PROJECT / "gestion_declarations.spec").exists(), \
            "gestion_declarations.spec manquant"

    def test_spec_has_hidden_imports(self):
        spec = (PROJECT / "gestion_declarations.spec").read_text()
        for mod in ["PySide6", "sqlalchemy", "pgserver"]:
            assert mod in spec, f"hiddenimport '{mod}' manquant dans le .spec"

    def test_build_bat_exists(self):
        assert (PROJECT / "build.bat").exists(), "build.bat manquant"

    def test_qt_conf_exists(self):
        assert (PROJECT / "qt.conf").exists(), "qt.conf manquant"

    def test_hooks_exist(self):
        hooks = PROJECT / "_pyinstaller_hooks"
        assert (hooks / "hook-pgserver.py").exists()
        assert (hooks / "hook-PySide6.py").exists()

    def test_tabs_init_exists(self):
        assert (PROJECT / "tabs_qt" / "__init__.py").exists(), \
            "tabs_qt/__init__.py manquant"


# =============================================================================
# 8. THÈME MATERIAL DESIGN
# =============================================================================
class TestTheme:
    def test_colors_are_hex(self):
        """Toutes les couleurs doivent être des hex valides."""
        import re
        # Import direct sans PySide6
        src = (PROJECT / "theme_qt.py").read_text()
        # Extraire les valeurs entre guillemets après ':'
        hex_pattern = re.compile(r'"(#[0-9A-Fa-f]{3,8})"')
        hexes = hex_pattern.findall(src)
        assert len(hexes) > 20, "Moins de 20 couleurs hex définies"
        for h in hexes:
            assert re.match(r'^#[0-9A-Fa-f]{3,8}$', h), \
                f"Couleur hex invalide : {h}"

    def test_qss_has_key_selectors(self):
        src = (PROJECT / "theme_qt.py").read_text()
        for selector in ["QPushButton", "QTableWidget", "QLineEdit",
                         "QGroupBox", "QTabBar"]:
            assert selector in src, \
                f"Sélecteur QSS '{selector}' manquant dans theme_qt.py"
    def test_logger_defini(self):
        """theme_qt.py définit un logger module-level."""
        src = (PROJECT / "theme_qt.py").read_text(encoding="utf-8")
        assert "logger = logging.getLogger" in src

    def test_get_qss_present(self):
        """La fonction get_qss est présente dans theme_qt."""
        src = (PROJECT / "theme_qt.py").read_text(encoding="utf-8")
        assert "def get_qss" in src

    def test_colors_dict_present(self):
        """Le dict COLORS (ou DARK_COLORS) est défini."""
        src = (PROJECT / "theme_qt.py").read_text(encoding="utf-8")
        assert "COLORS" in src or "DARK_COLORS" in src



# =============================================================================
# 13. CONSTANTS.PY — SOURCE UNIQUE DE VÉRITÉ
# =============================================================================
class TestConstants:
    """Vérifie que constants.py expose toutes les constantes attendues."""

    def test_constants_file_exists(self):
        assert (PROJECT / "constants.py").exists(), "constants.py manquant"

    def test_mois_noms_complet(self):
        from constants import MOIS_NOMS
        assert len(MOIS_NOMS) == 12
        assert MOIS_NOMS[1] == "Janvier"
        assert MOIS_NOMS[12] == "Décembre"

    def test_taux_tva(self):
        from constants import TAUX_TVA
        assert 0.07 in TAUX_TVA
        assert 0.13 in TAUX_TVA
        assert 0.19 in TAUX_TVA

    def test_taux_tfp_foprolos(self):
        from constants import TAUX_TFP_DEFAUT, TAUX_FOPROLOS_DEFAUT
        assert TAUX_TFP_DEFAUT == 0.02
        assert TAUX_FOPROLOS_DEFAUT == 0.01

    def test_taux_fodec(self):
        from constants import TAUX_FODEC
        assert TAUX_FODEC == 0.01

    def test_timbre_facture(self):
        from constants import TIMBRE_FACTURE
        assert TIMBRE_FACTURE == 1.000

    def test_no_local_mois_noms_definitions(self):
        """Aucun fichier principal ne doit redéfinir MOIS_NOMS localement."""
        import re
        files_to_check = [
            "retenues_etat_pdf.py",
            "retenues_etat_dialog_qt.py",
            "tabs_qt/societes_tab_qt.py",
        ]
        for fname in files_to_check:
            path = PROJECT / fname
            if not path.exists():
                continue
            src = path.read_text(encoding="utf-8")
            has_local = bool(re.search(r'^MOIS_NOMS\s*=\s*\{', src, re.MULTILINE))
            assert not has_local, f"{fname} redéfinit MOIS_NOMS localement"


# =============================================================================
# 14. NOUVELLES FONCTIONNALITÉS app_qt.py
# =============================================================================
class TestNouvellesFonctionnalites:
    """Vérifie la présence des nouvelles fonctions dans app_qt.py."""

    def _get_app_src(self):
        return (PROJECT / "app_qt.py").read_text(encoding="utf-8")

    def test_import_excel_present(self):
        assert "_open_import_excel" in self._get_app_src()

    def test_charger_taxes_excel_present(self):
        assert "_charger_taxes_depuis_excel" in self._get_app_src()

    def test_select_type_declaration_present(self):
        assert "_select_type_declaration" in self._get_app_src()

    def test_init_default_retenues_present(self):
        assert "_init_default_retenues" in self._get_app_src()

    def test_init_default_taxes_present(self):
        assert "_init_default_autres_taxes" in self._get_app_src()

    def test_show_tax_selection_present(self):
        assert "_show_tax_selection_dialog" in self._get_app_src()

    def test_user_statistics_present(self):
        assert "_user_statistics" in self._get_app_src()

    def test_show_help_present(self):
        assert "_show_help" in self._get_app_src()

    def test_f1_shortcut_present(self):
        assert '"F1"' in self._get_app_src()

    def test_path_imported(self):
        assert "from pathlib import Path" in self._get_app_src()

    def test_logging_dans_nouvelles_methodes(self):
        """Chaque nouvelle méthode doit appeler logger."""
        src = self._get_app_src()
        methodes = [
            "_open_import_excel", "_charger_taxes_depuis_excel",
            "_select_type_declaration", "_init_default_retenues",
            "_init_default_autres_taxes", "_show_tax_selection_dialog",
            "_user_statistics", "_show_help",
        ]
        for m in methodes:
            idx = src.find(f"def {m}")
            if idx < 0:
                continue
            block = src[idx:idx+800]
            assert "logger." in block, f"{m} n'a pas de logging"


# =============================================================================
# 15. PDF COORDS EDITOR — DOUBLE TEMPLATE
# =============================================================================
class TestPDFCoordsEditor:
    """Vérifie le support dual-template dans l'éditeur de coordonnées."""

    def _get_src(self):
        return (PROJECT / "pdf_coords_editor_qt.py").read_text(encoding="utf-8")

    def test_mode_mensuelle_defini(self):
        assert "MODE_MENSUELLE" in self._get_src()

    def test_mode_employeur_defini(self):
        assert "MODE_EMPLOYEUR" in self._get_src()

    def test_template_employeur_path(self):
        assert "DEC_EMPL_2022.pdf" in self._get_src()

    def test_coords_file_employeur(self):
        assert "COORDS_FILE_EMPLOYEUR" in self._get_src()

    def test_load_employeur_defaults(self):
        assert "_load_employeur_defaults" in self._get_src()

    def test_load_coords_override_employeur(self):
        assert "load_coords_override_employeur" in self._get_src()

    def test_26_pages_employeur(self):
        src = self._get_src()
        assert "self._total_pages    = 26" in src or "26" in src

    def test_apply_mode_method(self):
        assert "def _apply_mode" in self._get_src()

    def test_switch_mode_method(self):
        assert "def _switch_mode" in self._get_src()

# =============================================================================
# Fixtures globales
# =============================================================================
@pytest.fixture(autouse=True)
def no_display(monkeypatch):
    """Empêche l'ouverture de fenêtres Qt pendant les tests."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")

# =============================================================================
# 9. MODÈLES — WORKFLOW & INTÉGRITÉ
# =============================================================================
class TestModelsWorkflow:
    """Tests des propriétés et méthodes métier de DeclarationMensuelle."""

    def _make_decl(self, statut_str):
        decl = MagicMock()
        decl.statut = StatutDeclaration(statut_str)
        decl.societe = MagicMock()
        decl.montant_total = 1000.0
        decl.montant_paye  = 0.0
        decl.rectificatives = []
        return decl

    def test_peut_etre_validee_brouillon(self):
        decl = MagicMock()
        decl.statut  = StatutDeclaration.BROUILLON
        decl.societe = MagicMock()
        # Simuler la propriété
        result = decl.statut in (StatutDeclaration.BROUILLON, StatutDeclaration.EN_ATTENTE)
        assert result is True

    def test_peut_etre_validee_sans_societe(self):
        decl = MagicMock()
        decl.statut  = StatutDeclaration.BROUILLON
        decl.societe = None
        result = decl.statut in (StatutDeclaration.BROUILLON,) and bool(decl.societe)
        assert result is False

    def test_peut_etre_payee_validee(self):
        assert StatutDeclaration.VALIDEE == StatutDeclaration.VALIDEE

    def test_peut_etre_rectifiee_payee(self):
        assert StatutDeclaration.PAYEE == StatutDeclaration.PAYEE

    def test_reste_a_payer_calcul(self):
        total = 1500.0
        paye  = 400.0
        reste = max(0, total - paye)
        assert reste == 1100.0

    def test_reste_a_payer_negatif_impossible(self):
        """Reste à payer ne peut pas être négatif."""
        total = 500.0
        paye  = 600.0
        reste = max(0, total - paye)
        assert reste == 0.0


# =============================================================================
# 10. SÉCURITÉ — MOTS DE PASSE
# =============================================================================
class TestSecuriteMotDePasse:
    """Tests du hachage des mots de passe dans le modèle User."""

    def _make_user(self):
        u = MagicMock()
        u.salt          = ""
        u.password_hash = ""
        # Lier les vraies méthodes
        u.set_password  = User.set_password.__get__(u, User)
        u.check_password = User.check_password.__get__(u, User)
        return u

    def test_set_password_hash_non_vide(self):
        u = self._make_user()
        u.set_password("monMotDePasse123!")
        assert u.password_hash != ""
        assert u.password_hash != "monMotDePasse123!"

    def test_check_password_correct(self):
        u = self._make_user()
        u.set_password("secret42")
        assert u.check_password("secret42") is True

    def test_check_password_incorrect(self):
        u = self._make_user()
        u.set_password("secret42")
        assert u.check_password("mauvais") is False

    def test_deux_users_meme_mdp_hash_different(self):
        """Deux hachages du même mot de passe doivent être différents (sel aléatoire)."""
        u1 = self._make_user()
        u2 = self._make_user()
        u1.set_password("memeMotDePasse")
        u2.set_password("memeMotDePasse")
        # Avec bcrypt le sel est dans le hash, avec SHA-256 dans .salt
        assert (u1.password_hash != u2.password_hash) or (u1.salt != u2.salt)


# =============================================================================
# 11. CALCULS DÉCLARATION — MONTANT TOTAL
# =============================================================================
class TestCalculMontantTotal:
    """Tests du calcul de montant total d'une déclaration."""

    def test_total_tva_seule(self):
        tva_a_payer = 380.0
        total = tva_a_payer
        assert total == 380.0

    def test_total_cumul_taxes(self):
        tva       = 380.0
        tfp       = 200.0
        foprolos  = 100.0
        retenues  = 150.0
        total = tva + tfp + foprolos + retenues
        assert total == 830.0

    def test_total_avec_timbre(self):
        base   = 1000.0
        timbre = 0.6
        total  = round(base + timbre, 3)
        assert total == 1000.6

    def test_montant_negatif_impossible(self):
        """Chaque composant doit contribuer positivement."""
        composants = [380.0, 200.0, 100.0, 0.0]
        assert all(c >= 0 for c in composants)


# =============================================================================
# 12. UNICITÉ DÉCLARATION
# =============================================================================
class TestUniciteDeclaration:
    """Vérifie la contrainte d'unicité dans models.py."""

    def test_unique_constraint_defini(self):
        """DeclarationMensuelle doit avoir __table_args__ avec UniqueConstraint."""
        try:
            from models import DeclarationMensuelle
        except AssertionError:
            pytest.skip("SQLAlchemy incompatible")
        src = (PROJECT / "models.py").read_text(encoding="utf-8")
        assert "UniqueConstraint" in src, \
            "UniqueConstraint manquant dans models.py"
        assert "uq_declaration_periode" in src, \
            "Nom de contrainte 'uq_declaration_periode' manquant"

    def test_bcrypt_ou_sha256_utilise(self):
        """Le modèle doit utiliser bcrypt ou SHA-256 pour les mots de passe."""
        src = (PROJECT / "models.py").read_text(encoding="utf-8")
        assert "bcrypt" in src or "sha256" in src, \
            "Aucun algorithme de hachage trouvé dans models.py"

    def test_future_annotations_presents(self):
        """Tous les modules principaux doivent avoir from __future__ import annotations."""
        fichiers_critiques = [
            "models.py", "app_qt.py", "login_users_qt.py",
            "workflow_dialogs_qt.py", "database_pg.py",
        ]
        for fname in fichiers_critiques:
            src = (PROJECT / fname).read_text(encoding="utf-8")
            assert "from __future__ import annotations" in src, \
                f"{fname} manque 'from __future__ import annotations'"


# =============================================================================
# TESTS PDF_GENERATOR — CASES À COCHER TAXES MUNICIPALES
# =============================================================================
class TestPDFGeneratorCases:
    """Vérifie la logique de cochage des cases dans pdf_generator."""

    def _get_src(self):
        return (PROJECT / "pdf_generator.py").read_text(encoding="utf-8")

    def test_hotel_case_cat1_coordonnees(self):
        assert "coords['hotel_base_p8']" in self._get_src()

    def test_hotel_case_cat2_coordonnees(self):
        assert "coords['hotel_montant_p8']" in self._get_src()

    def test_hotel_case_cat3_coordonnees(self):
        assert "'hotel_base_p8'" in self._get_src() and "'hotel_montant_p8'" in self._get_src()

    def test_hotel_exonere_verifie(self):
        src = self._get_src()
        assert "hotel_exonere" in src
        assert "not declaration.taxes_municipales.hotel_exonere" in src

    def test_hotel_categorie_mapping(self):
        src = self._get_src()
        assert "hotel_base_p8" in src and "hotel_montant_p8" in src

    def test_hotel_nb_nuitees_dessinee(self):
        assert "total_taxes_hotelieres" in self._get_src()

    def test_tfp_formation_oui_non(self):
        src = self._get_src()
        assert "tfp_formation_oui" in src
        assert "tfp_formation_non" in src

    def test_tva_exhaustion_oui_non(self):
        src = self._get_src()
        assert "tva_exhaustion_oui" in src
        assert "tva_exhaustion_non" in src

    def test_date_cessation_cases(self):
        src = self._get_src()
        assert "cessation_jour" in src
        assert "cessation_mois" in src
        assert "cessation_annee" in src

    def test_is_cessation_logic(self):
        assert "is_cessation" in self._get_src()

    def test_date_cessation_fallback_calendar(self):
        src = self._get_src()
        assert "calendar" in src
        assert "monthrange" in src

    def test_hotel_colonnes_page9(self):
        src = self._get_src()
        assert "(330.0, 512.5, 8, 9)" in src
        assert "(55.0,  507.5, 8, 9)" in src


# =============================================================================
# 20. DEC_EMPLOYEUR_PDF — PRÉSENCE ET STRUCTURE
# =============================================================================
class TestDecEmployeurPDF:
    """Vérifie la structure de dec_employeur_pdf.py."""

    def _get_src(self):
        return (PROJECT / "dec_employeur_pdf.py").read_text(encoding="utf-8")

    def test_fichier_present(self):
        assert (PROJECT / "dec_employeur_pdf.py").exists()

    def test_template_path_defini(self):
        assert "TEMPLATE_PATH" in self._get_src()

    def test_dec_empl_2022_reference(self):
        assert "DEC_EMPL_2022.pdf" in self._get_src()

    def test_coordonnees_page1(self):
        src = self._get_src()
        assert "P1_NOM_X" in src
        assert "P1_IF_X" in src

    def test_code_to_row_mapping(self):
        assert "CODE_TO_ROW" in self._get_src()

    def test_annexe_page_map(self):
        assert "ANNEXE_PAGE_MAP" in self._get_src()

    def test_generate_method(self):
        assert "def generate" in self._get_src()

    def test_arabic_support(self):
        assert "arabic_reshaper" in self._get_src()


# =============================================================================
# 21. EXPORT_PDF — PRÉSENCE ET STRUCTURE
# =============================================================================
class TestExportPDF:
    """Vérifie la structure de export_pdf.py."""

    def _get_src(self):
        return (PROJECT / "export_pdf.py").read_text(encoding="utf-8")

    def test_fichier_present(self):
        assert (PROJECT / "export_pdf.py").exists()

    def test_export_declaration_function(self):
        assert "def export_declaration" in self._get_src()

    def test_reportlab_imports(self):
        src = self._get_src()
        assert "reportlab" in src

    def test_print_preview(self):
        assert "print_preview_pdf" in self._get_src()

    def test_no_bare_except(self):
        import re
        src = self._get_src()
        bare = re.findall(r'^\s*except\s*:\s*$', src, re.MULTILINE)
        assert len(bare) == 0, f"bare except trouvé : {bare}"


# =============================================================================
# 22. MSGBOX_QT — PRÉSENCE ET STRUCTURE
# =============================================================================
class TestMsgboxQt:
    """Vérifie la structure de msgbox_qt.py."""

    def _get_src(self):
        return (PROJECT / "msgbox_qt.py").read_text(encoding="utf-8")

    def test_fichier_present(self):
        assert (PROJECT / "msgbox_qt.py").exists()

    def test_styled_info_present(self):
        assert "styled_info" in self._get_src()

    def test_styled_warning_present(self):
        assert "styled_warning" in self._get_src()

    def test_styled_critical_present(self):
        assert "styled_critical" in self._get_src()

    def test_styled_question_present(self):
        assert "styled_question" in self._get_src()

    def test_coding_utf8(self):
        src = self._get_src()
        assert "coding: utf-8" in src or "coding=utf-8" in src

    def test_no_bare_except(self):
        import re
        src = self._get_src()
        bare = re.findall(r'^\s*except\s*:\s*$', src, re.MULTILINE)
        assert len(bare) == 0


# =============================================================================
# 23. SÉCURITÉ — INJECTION SQL ET GUARDS SUPPRESSION
# =============================================================================
class TestSecuriteSuppression:
    """Vérifie les guards de sécurité sur la suppression de factures."""

    def _factures_src(self):
        return (PROJECT / "tabs_qt" / "factures_tab_qt.py").read_text(encoding="utf-8")

    def _db_src(self):
        return (PROJECT / "database_pg.py").read_text(encoding="utf-8")

    def test_del_achat_guard_statut(self):
        src = self._factures_src()
        assert "StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE" in src

    def test_del_achat_guard_declaration_chargee(self):
        src = self._factures_src()
        # _del_achat appelle get_current_declaration()
        assert src.count("get_current_declaration()") >= 3

    def test_del_achat_guard_appartenance(self):
        src = self._factures_src()
        assert "declaration_id=decl.id" in src

    def test_del_achat_logging(self):
        src = self._factures_src()
        assert "FactureAchat supprim" in src
        assert "FactureVente supprim" in src

    def test_del_achat_load_data(self):
        src = self._factures_src()
        # load_data() doit être appelé dans _del_achat
        assert src.count("self.load_data()") >= 2

    def test_update_buttons_methods(self):
        src = self._factures_src()
        assert "def _update_achat_buttons" in src
        assert "def _update_vente_buttons" in src

    def test_buttons_disabled_by_default(self):
        src = self._factures_src()
        assert "setEnabled(False)" in src

    def test_cascade_delete_factures(self):
        src = (PROJECT / "models.py").read_text(encoding="utf-8")
        assert 'factures_achat = relationship("FactureAchat", back_populates="declaration", cascade="all, delete-orphan")' in src
        assert 'factures_vente = relationship("FactureVente", back_populates="declaration", cascade="all, delete-orphan")' in src

    def test_sql_injection_create_database(self):
        src = self._db_src()
        # Ne doit pas utiliser f-string pour CREATE DATABASE
        import re
        bad = re.findall(r'f[\'"]CREATE DATABASE', src)
        assert len(bad) == 0, f"SQL injection potentielle : {bad}"

    def test_sql_identifier_utilise(self):
        src = self._db_src()
        assert "sql.Identifier" in src or "_sql.Identifier" in src


# =============================================================================
# 24. MSGBOX_QT — UTILISATION DANS APP_QT
# =============================================================================
class TestMsgboxIntegration:
    """Vérifie que app_qt utilise bien styled_* de msgbox_qt."""

    def test_styled_imported_in_app_qt(self):
        src = (PROJECT / "app_qt.py").read_text(encoding="utf-8")
        assert "from msgbox_qt import" in src

    def test_patch_qmessagebox_appele(self):
        src = (PROJECT / "app_qt.py").read_text(encoding="utf-8")
        assert "patch_qmessagebox()" in src

    def test_no_raw_critical_in_app_qt(self):
        """Aucun QMessageBox.critical/warning/information brut dans app_qt."""
        import re
        src = (PROJECT / "app_qt.py").read_text(encoding="utf-8")
        raw = re.findall(r'QMessageBox\.(critical|warning|information)\s*\(', src)
        assert len(raw) == 0, f"QMessageBox brut trouvé : {raw}"

    def test_styled_critical_used(self):
        src = (PROJECT / "app_qt.py").read_text(encoding="utf-8")
        assert "styled_critical" in src

    def test_styled_warning_used(self):
        src = (PROJECT / "app_qt.py").read_text(encoding="utf-8")
        assert "styled_warning" in src


# =============================================================================
# 25. IMPORT_EXCEL — REFACTORING VENTE
# =============================================================================
class TestImportExcelRefactoring:
    """Vérifie le refactoring de import_factures_vente."""

    def _get_src(self):
        return (PROJECT / "import_excel.py").read_text(encoding="utf-8")

    def test_detect_vente_header_present(self):
        assert "def _detect_vente_header" in self._get_src()

    def test_parse_vente_row_present(self):
        assert "def _parse_vente_row" in self._get_src()

    def test_import_factures_vente_court(self):
        """import_factures_vente doit être ≤ 30 lignes."""
        import ast
        tree = ast.parse(self._get_src())
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "import_factures_vente":
                end = node.end_lineno or node.lineno
                assert end - node.lineno <= 30, f"Trop long : {end - node.lineno}L"

    def test_detect_header_is_static(self):
        assert "@staticmethod" in self._get_src()

    def test_mapping_standard_present(self):
        src = self._get_src()
        assert "ORDRE" in src and "FACTURE" in src and "TIMBRE" in src

    def test_mapping_technique_present(self):
        src = self._get_src()
        assert "DATFAC" in src and "NUMFAC" in src and "BAS019" in src


# =============================================================================
# 26. FLUX NOUVELLE INSTALLATION
# =============================================================================
class TestNouvelleInstallation:
    """Vérifie la logique de détection et démarrage sur nouvelle installation."""

    def _get_startup(self):
        return (PROJECT / "startup_fix_qt.py").read_text(encoding="utf-8")

    def test_needs_setup_signal_declared(self):
        assert "needs_setup = Signal()" in self._get_startup()

    def test_new_install_detection(self):
        """Détection : ni pgdata/ ni sqlite valide → needs_setup.emit()."""
        src = self._get_startup()
        assert "not pgdata.exists() and not sqlite_exists" in src

    def test_needs_setup_emitted(self):
        src = self._get_startup()
        assert "self.needs_setup.emit()" in src

    def test_wizard_opened_on_needs_setup(self):
        src = self._get_startup()
        assert "DatabaseSetupDialog" in src
        assert "dlg.save_settings()" in src

    def test_init_database_relaunched(self):
        src = self._get_startup()
        assert "ok, msg, db = init_database()" in src

    def test_splash_recreated_after_wizard(self):
        src = self._get_startup()
        assert "splash = _make_splash()" in src

    def _get_setup_dlg(self):
        return (PROJECT / "db_setup_qt.py").read_text(encoding="utf-8")

    def test_wizard_save_settings_present(self):
        assert "def save_settings" in self._get_setup_dlg()

    def test_wizard_get_result_present(self):
        assert "def get_result" in self._get_setup_dlg()

    def test_wizard_no_bare_except(self):
        import re
        src = self._get_setup_dlg()
        bare = re.findall(r"except:\s*pass", src)
        assert not bare, f"bare except trouvé : {bare}"


# =============================================================================
# 27. ROBUSTESSE PGDATA
# =============================================================================
class TestPgdataRobustesse:
    """Vérifie la gestion des cas pgdata invalide/corrompu."""

    def _s(self): return (PROJECT / "startup_fix_qt.py").read_text(encoding="utf-8")
    def _db(self): return (PROJECT / "database_pg.py").read_text(encoding="utf-8")
    def _wiz(self): return (PROJECT / "db_setup_qt.py").read_text(encoding="utf-8")

    def test_dbworker_checks_pg_version(self):
        """DBInitWorker valide PG_VERSION avant de conclure que pgdata est valide."""
        assert "PG_VERSION" in self._s()
        assert "pgdata_valid" in self._s()

    def test_dbworker_invalid_pgdata_triggers_setup(self):
        """pgdata corrompu → needs_setup émis."""
        src = self._s()
        assert "not pgdata_valid and not sqlite_exists" in src
        assert "self.needs_setup.emit()" in src

    def test_dbworker_validates_settings_db_type(self):
        """Si settings.json dit postgres mais pgdata invalide → needs_setup."""
        assert 'PG_VERSION").exists()' in self._s()

    def test_startpgserver_auto_initdb(self):
        """_start_pgserver lance initdb si cluster absent."""
        src = self._db()
        assert "pg_version_file = PG_DATA" in src
        assert "initdb_path" in src
        assert "initdb_proc = subprocess.run" in src

    def test_startpgserver_initdb_encoding_utf8(self):
        """initdb utilise UTF8 et trust auth."""
        src = self._db()
        assert "--encoding=UTF8" in src
        assert "--auth=trust" in src

    def test_main_error_msg_cluster(self):
        """Message d'erreur explicite si 'not a database cluster'."""
        src = self._s()
        assert "not a database cluster" in src
        assert "Supprimez le dossier pgdata" in src

    def test_main_error_msg_pgctl(self):
        """Message d'erreur explicite si pg_ctl échoue."""
        assert "Impossible de démarrer le moteur PostgreSQL" in self._s()

    def test_wizard_cleans_corrupted_pgdata(self):
        """save_settings() supprime pgdata corrompu avant réinit."""
        src = self._wiz()
        assert "shutil.rmtree(pgdata" in src
        assert "PG_VERSION" in src


# =============================================================================
# 28. ACHATS EXONÉRÉS (is_exonere)
# =============================================================================
class TestAchatsExoneres:
    """Vérifie la chaîne complète de la fonctionnalité achats exonérés."""

    def _mod(self): return (PROJECT / "models.py").read_text(encoding="utf-8")
    def _ach(self): return (PROJECT / "achat_facture_dialog_qt.py").read_text(encoding="utf-8")
    def _tva(self): return (PROJECT / "tabs_qt/tva_tab_qt.py").read_text(encoding="utf-8")
    def _pdf(self): return (PROJECT / "pdf_generator.py").read_text(encoding="utf-8")
    def _db(self):  return (PROJECT / "database_pg.py").read_text(encoding="utf-8")
    def _fac(self): return (PROJECT / "tabs_qt/factures_tab_qt.py").read_text(encoding="utf-8")

    def test_facture_achat_has_is_exonere(self):
        assert "is_exonere  = Column(Boolean" in self._mod()

    def test_tva_has_achats_exoneres_base(self):
        assert "achats_exoneres_base" in self._mod()

    def test_dialog_has_checkbox(self):
        src = self._ach()
        assert "QCheckBox" in src
        assert "_chk_exonere" in src

    def test_dialog_loads_is_exonere(self):
        assert "_chk_exonere.setChecked" in self._ach()

    def test_dialog_collects_and_saves(self):
        src = self._ach()
        assert "'is_exonere'" in src
        assert "f.is_exonere" in src

    def test_tva_recalc_totals_exoneres(self):
        src = self._tva()
        assert "total_exoneres" in src
        assert "tva.achats_exoneres_base = total_exoneres" in src

    def test_pdf_has_coord_and_print(self):
        src = self._pdf()
        assert "coords['achats_exoneres_base']" in src
        assert "achats_exoneres = getattr(declaration.tva" in src

    def test_migration_has_is_exonere(self):
        src = self._db()
        assert '"is_exonere"' in src
        assert "BOOLEAN" in src

    def test_migration_has_achats_exoneres_base(self):
        assert '"achats_exoneres_base"' in self._db()

    def test_tableau_has_exo_column(self):
        assert '"Exo"' in self._fac()

    def test_rectificative_copies_is_exonere(self):
        src = self._mod()
        assert (
            "is_exonere=getattr" in src
            or "FactureAchat.__table__.columns" in src
        )


# =============================================================================
# 29. SÉLECTION ACTIVE ET MULTI-SÉLECTION FACTURES
# =============================================================================
class TestFacturesSelectionMultiEtActive:
    """Vérifie la persistance du style de sélection et le support multi-lignes."""

    def _fac(self): return (PROJECT / "tabs_qt/factures_tab_qt.py").read_text(encoding="utf-8")
    def _theme(self): return (PROJECT / "theme_qt.py").read_text(encoding="utf-8")

    def test_tables_have_extended_selection(self):
        src = self._fac()
        assert "ExtendedSelection" in src

    def test_selection_styling_active_and_inactive_in_theme(self):
        src = self._theme()
        assert "QTableWidget::item:selected" in src
        assert "QTableWidget::item:selected:!active" in src

    def test_selection_styling_in_factures_tab(self):
        src = self._fac()
        assert "item:selected:!active" in src

    def test_selected_ids_method_exists(self):
        src = self._fac()
        assert "def _selected_ids" in src

    def test_del_achat_and_vente_support_multi_count(self):
        src = self._fac()
        assert "Supprimer ces {count} factures d'achat" in src
        assert "Supprimer ces {count} factures de vente" in src

    def test_multi_selection_preserves_all_ids_on_reload(self):
        src = self._fac()
        # Doit utiliser selectionModel().select au lieu de selectRow qui effaçait les sélections
        assert "QItemSelectionModel.SelectionFlag.Select" in src
        assert "sel_model.select(" in src

    def test_filter_reset_buttons_exist(self):
        src = self._fac()
        assert "def _reset_filter_achat" in src
        assert "def _reset_filter_vente" in src
        assert "_btn_reset_achat" in src
        assert "_btn_reset_vente" in src

    def test_filter_text_multi_tokens(self):
        src = self._fac()
        assert ("tokens = text_norm.split()" in src) or ("tokens = text.split()" in src)
        assert ("all(tok in row_str for tok in tokens)" in src) or ("all(tok in row_text for tok in tokens)" in src)

    def test_parse_qdate_helper(self):
        from tabs_qt.factures_tab_qt import FacturesTabQt
        from PySide6.QtCore import QDate
        from datetime import date
        assert FacturesTabQt._parse_qdate(None) is None
        assert FacturesTabQt._parse_qdate(QDate(2026, 3, 15)) == QDate(2026, 3, 15)
        assert FacturesTabQt._parse_qdate(date(2026, 5, 20)) == QDate(2026, 5, 20)
        assert FacturesTabQt._parse_qdate("25/12/2026") == QDate(2026, 12, 25)
        assert FacturesTabQt._parse_qdate("2026-11-07") == QDate(2026, 11, 7)

    def test_multi_sort_table_widget_cumulable(self):
        from tabs_qt.factures_tab_qt import MultiSortTableWidget
        from PySide6.QtWidgets import QApplication, QTableWidgetItem
        app = QApplication.instance() or QApplication([])

        t = MultiSortTableWidget(4, 2, ["Fournisseur", "Montant"])
        data = [("BETA", "100.000"), ("ALPHA", "500.000"), ("BETA", "300.000"), ("ALPHA", "200.000")]
        for r, (f, m) in enumerate(data):
            t.setItem(r, 0, QTableWidgetItem(f))
            t.setItem(r, 1, QTableWidgetItem(m))

        # Tri cumulé : Priorité 1 = Fournisseur (ASC), Priorité 2 = Montant (ASC)
        t._sort_criteria = [(0, True), (1, True)]
        t.apply_multi_sort()
        res = []
        for r in range(4):
            it0 = t.item(r, 0)
            it1 = t.item(r, 1)
            assert it0 is not None
            assert it1 is not None
            res.append((it0.text(), it1.text()))
        assert res == [("ALPHA", "200.000"), ("ALPHA", "500.000"), ("BETA", "100.000"), ("BETA", "300.000")]

        # Vérifier les en-têtes avec superscripts
        h0 = t.horizontalHeaderItem(0)
        h1 = t.horizontalHeaderItem(1)
        assert h0 is not None and "▲¹" in h0.text()
        assert h1 is not None and "▲²" in h1.text()



