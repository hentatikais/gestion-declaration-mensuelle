# -*- coding: utf-8 -*-
"""
Script de capture automatique UI (offscreen, base SQLite temporaire factice).
Usage :
    python tools/capture_ui.py

Génère les captures PNG de toutes les fenêtres et onglets instanciables dans
`docs/audit_ui/captures/` ainsi qu'un manifeste `capture_manifest.json`.
Ne se connecte JAMAIS à la base de production ni à l'ERP.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

# Forcer le rendu offscreen + polices Windows avant d'importer Qt
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32" and Path(r"C:\Windows\Fonts").exists():
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT_DIR = ROOT / "docs" / "audit_ui" / "captures"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _seed_mock_db(db):
    """Peuple une base SQLite temporaire isolée avec des données factices cohérentes."""
    from models import (
        Societe, DeclarationMensuelle, FactureAchat, FactureVente,
        Tiers, TypeTiers, RetenueSource,
    )
    s = db.get_session()
    try:
        soc = Societe(
            raison_sociale="STE DEMO AUDIT SARL",
            identifiant_fiscal="1234567A/M/000",
            nature_dossier="PM",
            registre_commerce="B01234562020",
            affiliation_cnss="123456-78",
            adresse="12 Avenue Habib Bourguiba",
            code_postal="1000",
            ville="Tunis",
            telephone="71 123 456",
            email="contact@demo-audit.tn",
            activite="Commerce & Services",
            type_activite="Commerce",
            taux_accident_travail=0.80,
        )
        s.add(soc)
        s.commit()

        decl = DeclarationMensuelle(societe_id=soc.id, annee=2026, mois=3)
        s.add(decl)
        s.commit()

        t_fourn = Tiers(
            societe_id=soc.id,
            type_tiers=TypeTiers.FOURNISSEUR,
            nom="FOURNISSEUR DEMO SARL",
            identifiant_fiscal="7654321B/A/M/000",
            telephone="71 222 333",
            email="fourn@demo.tn",
        )
        t_cli = Tiers(
            societe_id=soc.id,
            type_tiers=TypeTiers.CLIENT,
            nom="CLIENT PASSAGER DEMO",
            telephone="71 444 555",
        )
        t_sal = Tiers(
            societe_id=soc.id,
            salarie_societe_id=soc.id,
            type_tiers=TypeTiers.SALARIE,
            nom="BEN ALI MOHAMED",
            cin="01234567",
            salaire_base=1800.0,
            prime_transport=100.0,
            prime_presence=50.0,
            salarie_actif=True,
        )
        s.add_all([t_fourn, t_cli, t_sal])
        s.commit()

        fa = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=t_fourn.id,
            ordre=1,
            fournisseur=t_fourn.nom,
            facture_numero="FAC-2026-001",
            date_facture=date(2026, 3, 5),
            type_facture="Normal",
            base_19=1000.0,
            tva_19=190.0,
            timbre=1.0,
            total_ht=1000.0,
            total_tva=190.0,
            total_ttc=1191.0,
        )
        fv = FactureVente(
            declaration_id=decl.id,
            societe_id=soc.id,
            client_tiers_id=t_cli.id,
            ordre=1,
            client=t_cli.nom,
            facture_numero="V-2026-001",
            date_facture=date(2026, 3, 10),
            type_facture="Normal",
            type_vente="normale",
            base_19=2000.0,
            tva_19=380.0,
            timbre=1.0,
            total_ht=2000.0,
            total_tva=380.0,
            total_ttc=2381.0,
        )
        s.add_all([fa, fv])
        s.commit()

        return {
            "soc_id": soc.id,
            "decl_id": decl.id,
            "fa_id": fa.id,
            "fv_id": fv.id,
            "fourn_id": t_fourn.id,
            "sal_id": t_sal.id,
        }
    finally:
        s.close()


def main():
    from PySide6.QtWidgets import QApplication, QTabWidget
    from theme_qt import apply_theme, optimize_form_fields
    from database_pg import DatabaseManager

    app = QApplication(sys.argv)
    apply_theme(app, "light")

    fd, db_path = tempfile.mkstemp(suffix="_audit_ui.db")
    os.close(fd)
    db = DatabaseManager(db_path=db_path, db_type="sqlite")
    ids = _seed_mock_db(db)

    manifest = {"captured": [], "skipped": []}

    def capture_widget(widget, key: str, title: str, capture_tabs: bool = False, size=None):
        try:
            if size is not None:
                widget.resize(*size)
            optimize_form_fields(widget)
            widget.show()
            app.processEvents()
            tabs = widget.findChildren(QTabWidget) if capture_tabs else []
            if tabs and tabs[0].count() > 1:
                tw = tabs[0]
                for idx in range(tw.count()):
                    tw.setCurrentIndex(idx)
                    app.processEvents()
                    fname = f"{key}_tab{idx}.png"
                    widget.grab().save(str(OUT_DIR / fname))
                    manifest["captured"].append({
                        "key": f"{key}_tab{idx}",
                        "title": f"{title} — Onglet {idx} ({tw.tabText(idx)})",
                        "file": f"captures/{fname}",
                        "size": f"{widget.width()}x{widget.height()}",
                    })
            else:
                fname = f"{key}.png"
                widget.grab().save(str(OUT_DIR / fname))
                manifest["captured"].append({
                    "key": key,
                    "title": title,
                    "file": f"captures/{fname}",
                    "size": f"{widget.width()}x{widget.height()}",
                })
        except Exception as e:
            manifest["skipped"].append({"key": key, "title": title, "reason": f"{type(e).__name__}: {e}"})
        finally:
            try:
                widget.close()
                widget.deleteLater()
                app.processEvents()
            except Exception:
                pass

    def try_capture(key: str, title: str, factory, capture_tabs: bool = False, size=None):
        try:
            w = factory()
            capture_widget(w, key, title, capture_tabs=capture_tabs, size=size)
        except Exception as e:
            manifest["skipped"].append({
                "key": key,
                "title": title,
                "reason": f"{type(e).__name__}: {e}",
            })

    decl_ref = SimpleNamespace(
        id=ids["decl_id"],
        societe_id=ids["soc_id"],
        annee=2026,
        mois=3,
    )
    get_decl = lambda: decl_ref
    noop = lambda *a, **k: None

    # ── 1. Dialogues principaux ──────────────────────────────────────────────
    try_capture("01_login", "LoginDialog", lambda: __import__("login_users_qt").LoginDialog(None, db))
    try_capture("02_societe_dialog", "SocieteDialog", lambda: __import__("tabs_qt.societes_tab_qt", fromlist=["SocieteDialog"]).SocieteDialog(None, db))
    try_capture("03_new_declaration", "NewDeclarationDialog", lambda: __import__("tabs_qt.societes_tab_qt", fromlist=["NewDeclarationDialog"]).NewDeclarationDialog(None, db, ids["soc_id"]))
    try_capture("04_tiers_create", "TiersCreateDialogQt", lambda: __import__("tiers_dialogs_qt").TiersCreateDialogQt(None, db, societe_id=ids["soc_id"]), capture_tabs=True)
    try_capture("05_tiers_search", "TiersSearchDialogQt", lambda: __import__("tiers_dialogs_qt").TiersSearchDialogQt(None, db, societe_id=ids["soc_id"]))
    try_capture("06_achat_facture", "AchatFactureDialogQt", lambda: __import__("achat_facture_dialog_qt").AchatFactureDialogQt(None, db, ids["decl_id"]), capture_tabs=True)
    try_capture("07_vente_facture", "VenteFactureDialogQt", lambda: __import__("vente_facture_dialog_qt").VenteFactureDialogQt(None, db, ids["decl_id"]), capture_tabs=True)
    try_capture("08_paie_dialog", "PaieDialogQt", lambda: __import__("paie_dialog_qt").PaieDialogQt(None, db, ids["decl_id"]))
    try_capture("09_irpp_is_acomptes", "IrppIsAcomptesDialogQt", lambda: __import__("irpp_is_acomptes_dialog_qt").IrppIsAcomptesDialogQt(None, db, ids["soc_id"], 2026), capture_tabs=True)
    try_capture("10_etat_resultat", "EtatResultatDialogQt", lambda: __import__("etat_resultat_dialog_qt").EtatResultatDialogQt(None, db, ids["soc_id"], 2026), capture_tabs=True)
    try_capture("11_settings", "SettingsDialog", lambda: __import__("settings_qt").SettingsDialog(None, db), capture_tabs=True)
    try_capture("12_tej_export", "TejExportDialog", lambda: __import__("export_tej").TejExportDialog(None, db, ids["decl_id"]), capture_tabs=True)
    try_capture("13_tej_dashboard", "TejDashboardDialog", lambda: __import__("export_tej").TejDashboardDialog(None, db, ids["soc_id"]))
    try_capture("14_dashboard_annuel", "DashboardAnnuelDialogQt", lambda: __import__("dashboard_annuel_dialog_qt").DashboardAnnuelDialogQt(None, db, ids["soc_id"], 2026))
    try_capture("15_echeances_fiscales", "EcheancesFiscalesDialogQt", lambda: __import__("echeances_fiscales_dialog_qt").EcheancesFiscalesDialogQt(None, db, ids["soc_id"]))
    try_capture("16_contrats_location", "ContratsLocationDialogQt", lambda: __import__("contrats_location_dialog_qt").ContratsLocationDialogQt(None, db, ids["soc_id"]))
    try_capture("17_charges_diverses", "ChargesDiversesDialogQt", lambda: __import__("charges_diverses_dialog_qt").ChargesDiversesDialogQt(None, db, ids["soc_id"], 2026))
    try_capture("18_immobilisations", "ImmobilisationsDialogQt", lambda: __import__("immobilisations_dialog_qt").ImmobilisationsDialogQt(None, db, ids["soc_id"], 2026))
    try_capture("19_retenues_etat", "RetenuesEtatDialog", lambda: __import__("retenues_etat_dialog_qt").RetenuesEtatDialog(None, db, ids["soc_id"]))
    try_capture("20_factures_sans_tiers", "FacturesSansTiersDialogQt", lambda: __import__("factures_sans_tiers_dialog_qt").FacturesSansTiersDialogQt(None, db, ids["soc_id"]))
    try_capture("21_users_management", "UsersManagementDialog", lambda: __import__("users_management_qt").UsersManagementDialog(None, db))
    try_capture("22_calculatrice", "CalculatriceDialog", lambda: __import__("calculatrice_qt").CalculatriceDialog(None))
    try_capture("23_logs_viewer", "LogsViewerDialog", lambda: __import__("logs_about_qt").LogsViewerDialog(None))
    try_capture("24_about", "AboutDialog", lambda: __import__("logs_about_qt").AboutDialog(None))
    try_capture("25_ui_studio", "UiStudioDialogQt", lambda: __import__("ui_studio_dialog_qt").UiStudioDialogQt(None), capture_tabs=True)

    # ── 2. Onglets principaux (tabs_qt/) ─────────────────────────────────────
    try_capture("30_tab_societes", "SocietesTabQt", lambda: __import__("tabs_qt.societes_tab_qt", fromlist=["SocietesTabQt"]).SocietesTabQt(db, noop), size=(1100, 700))
    try_capture("31_tab_retenues", "RetenueSourceTabQt", lambda: __import__("tabs_qt.retenue_source_tab_qt", fromlist=["RetenueSourceTabQt"]).RetenueSourceTabQt(db, get_decl, noop), size=(1100, 700))
    try_capture("32_tab_tfp", "TFPFoprolosTabQt", lambda: __import__("tabs_qt.tfp_foprolos_tab_qt", fromlist=["TFPFoprolosTabQt"]).TFPFoprolosTabQt(db, get_decl, noop), capture_tabs=True, size=(1050, 680))
    try_capture("33_tab_dc", "DroitConsoTabQt", lambda: __import__("tabs_qt.droit_conso_tab_qt", fromlist=["DroitConsoTabQt"]).DroitConsoTabQt(db, get_decl, noop), size=(1050, 680))
    try_capture("34_tab_tva", "TVATabQt", lambda: __import__("tabs_qt.tva_tab_qt", fromlist=["TVATabQt"]).TVATabQt(db, get_decl, noop), size=(1100, 720))
    try_capture("35_tab_autres_taxes", "AutresTaxesTabQt", lambda: __import__("tabs_qt.autres_taxes_tab_qt", fromlist=["AutresTaxesTabQt"]).AutresTaxesTabQt(db, get_decl, noop), size=(1050, 680))
    try_capture("36_tab_factures", "FacturesTabQt", lambda: __import__("tabs_qt.factures_tab_qt", fromlist=["FacturesTabQt"]).FacturesTabQt(db, get_decl, noop), capture_tabs=True, size=(1150, 720))
    try_capture("37_tab_municipales", "TaxesMunicipalesTabQt", lambda: __import__("tabs_qt.taxes_municipales_tab_qt", fromlist=["TaxesMunicipalesTabQt"]).TaxesMunicipalesTabQt(db, get_decl, noop), size=(1050, 680))
    try_capture("38_tab_recap", "RecapTabQt", lambda: __import__("tabs_qt.recap_tab_qt", fromlist=["RecapTabQt"]).RecapTabQt(db, get_decl), size=(1100, 720))

    # ── 3. Écrans non capturés (nécessitent un contexte runtime spécifique) ──
    for key, title, reason in [
        ("MainWindowQt", "Fenêtre principale complète", "Nécessite session utilisateur authentifiée + séquence startup complète"),
        ("RestoreSocieteDialog", "RestoreSocieteDialog", "Nécessite un fichier archive .gdbak valide sélectionné par l'utilisateur"),
        ("TejImportPreviewDialog", "TejImportPreviewDialog", "Nécessite un payload XML TEJ parsé en entrée"),
        ("ValidationDialog / PaiementDialog / RectificativeDialog", "Dialogues workflow déclaration", "Déclenchés contextuellement depuis WorkflowBarQt selon statut de déclaration"),
        ("_PaieLigneDialog / _ChargeEditDialog / _ImmobilisationEditDialog", "Sous-dialogues d'édition ligne", "Instanciés depuis leurs dialogues parents avec une ligne sélectionnée"),
        ("DatabaseSetupDialog", "Configuration PostgreSQL", "Assistant de configuration initiale serveur BDD"),
    ]:
        manifest["skipped"].append({"key": key, "title": title, "reason": reason})

    (OUT_DIR / "capture_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    try:
        db.engine.dispose()
        os.remove(db_path)
    except Exception:
        pass

    print(f"Captures réussies : {len(manifest['captured'])}")
    print(f"Écrans ignorés/non capturés : {len(manifest['skipped'])}")
    for sk in manifest["skipped"]:
        print(f"  - SKIP {sk['key']}: {sk['reason']}")


if __name__ == "__main__":
    main()
