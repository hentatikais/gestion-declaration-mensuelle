# ARCHITECTURE — GestionDeclarations Qt

## 1. Résumé & Stack
- **Objectif** : Application desktop Windows de gestion des déclarations fiscales mensuelles tunisiennes (DGI), retenues à la source & plateforme TEJ, TVA, TFP/FOPROLOS, TCL (350 municipalités), paie & CNSS trimestrielle, contrats de location, IRPP/IS, immobilisations, tiers et impression de moyens de paiement.
- **Version courante** : `1.0.0-beta.7` (`APP_ID = "GestionDeclarations"`, source unique dans `constants.py`).
- **Interface** : Python 3.12+ / **PySide6** (Qt 6), i18n FR/AR/EN (`i18n.py` + `locales/`), thèmes & Studio Interface (`theme_qt.py`, `ui_studio_manager.py`).
- **Base de données & ORM** : **SQLAlchemy 2** sur **PostgreSQL embarqué (`pgserver` + `psycopg2-binary`)** en modes local / serveur / client réseau (`database_pg.py`, `pg_service_manager.py`), avec prise en charge **SQLite** en mémoire/fichier pour les tests.
- **Documents & Exports** : `reportlab`, `pypdf`, `pymupdf` (PDF officiels & formulaires arabes), `openpyxl` / `pandas` (Excel/CSV), XML officiel TEJ (`DeclarationRS_v2.30.xsd`), fichiers CNSS DS & Déclaration Employeur (`.txt`), OD Sage 100.
- **Build, Distribution & Mises à jour** : **Nuitka** (standalone), **PyInstaller** (`gestion_declarations.spec`), **Inno Setup** (`installer.iss`), **Velopack** (`updater_qt.py`, `vpk`) et `cryptography` (chiffrement/licence).

## 2. Points d'entrée & Commandes
- **Lancement dev** : `python startup_fix_qt.py` ou `start.bat` (initialise Velopack, splash screen, DB en `QThread`, contrôle période d'essai, authentification, puis ouvre `app_qt.py`).
- **Service PostgreSQL élevé (CLI interne)** : `python startup_fix_qt.py --pg-service-elevated <task_json>`.
- **Build complet (Complet + Essai 60j, Nuitka + Inno Setup + Velopack)** :
  - `python build_all_versions.py` (options : `--full-only`, `--trial-only`, `--velopack-only`, `--no-inno`, `--no-velopack`, `--check-only`).
  - Alternatives batch : `build_nuitka.bat`, `build_velopack.bat`, `build_installer.bat`.
- **Tests unitaires & UI (offscreen Qt)** :
  - `pytest` ou `pytest tests/<fichier>.py -v` (`tests/conftest.py` force `QT_QPA_PLATFORM=offscreen` et une `QApplication` unique par session).
  - Vérification syntaxique rapide : `python -m py_compile <fichiers.py>`.

## 3. Carte des modules (Où trouver quoi)

### Noyau, Configuration & Données
- `startup_fix_qt.py` : Point d'entrée principal, splash, init DB asynchrone, `LazyTabLoader`, patch SQLAlchemy/Python 3.14, hooks Velopack.
- `app_qt.py` : Fenêtre principale (`MainWindow`), barre latérale, menus, navigation mensuelle, propagation des données vers les onglets.
- `models.py` : Modèles ORM SQLAlchemy (`Societe`, `DeclarationMensuelle`, `RetenueSource`, `RetenueDetail`, `FactureAchat`, `FactureVente`, `Tiers`, `TejSubmissionLog`, `ContratLocation`, `PaieMensuelle`, `GrilleSalaire*`, `BaremePrimes`, `AugmentationSalariale`, `CongeAbsence`, `DeclarationIrppIs`, `EtatResultatAnnuel`, `Immobilisation`, `ChargeDiverse`, `Cp*`, `AuditTransaction`) + helpers `find_existing_tiers`, `associate_tiers_to_societe`, `tiers_role_filter`.
- `database_pg.py` : `DatabaseManager` (démarrage `pgserver`, sessions, migrations incrémentales `_MIGRATION_COLS`, détection/fusion doublons tiers `find_duplicate_tiers_clusters` / `merge_tiers`).
- `config_manager.py` : Stockage persistant dans `%APPDATA%\GestionDeclarations\` (`app_state.json`, paramètres Sage 100, primes, override `GESTION_DECLARATIONS_APP_DIR` et isolement `PYTEST_CURRENT_TEST`).
- `constants.py` : Version app, 49 codes/taux DGI (`CODES_RETENUES`, `TAUX_RETENUES`), taux TVA/TFP/TCL/FODEC, mois, statuts.
- `compat_bridge.py` / `permissions_manager.py` / `login_users_qt.py` / `users_management_qt.py` : Bus de signaux (`QtSignalBridge`), authentification, droits granulaires par dossier/onglet/module (`require_write`, `can_access_societe`).
- `audit_journal.py` / `audit_journal_dialog_qt.py` : Journalisation et consultation des transactions utilisateurs.
- `utils_math.py` / `utils_fiscal.py` / `tunisia_municipalities.py` : Arrondis/millimes (`near_zero`, `format_matricule_cnss`), calculs fiscaux, référentiel des 350 municipalités par gouvernorat.

### Onglets de déclaration (`tabs_qt/`)
- `tabs_qt/societes_tab_qt.py` : Gestion des dossiers sociétés et liste des déclarations mensuelles.
- `tabs_qt/factures_tab_qt.py` : Factures d'achat/vente, import Excel/Classeur1, rapprochement achats ↔ certificats TEJ (`_RapprochementTejDialog`).
- `tabs_qt/retenue_source_tab_qt.py` : Lignes de retenues (49 codes DGI), détails bénéficiaires, imports/exports TEJ, OD Sage 100, synchro loyers & paie.
- `tabs_qt/tva_tab_qt.py`, `tfp_foprolos_tab_qt.py`, `taxes_municipales_tab_qt.py`, `droit_conso_tab_qt.py`, `autres_taxes_tab_qt.py` : Calcul et saisie de chaque taxe mensuelle (dont défalcation TCL).
- `tabs_qt/recap_tab_qt.py` & `workflow_bar_qt.py` : Synthèse mensuelle, KPIs, changement de statut (Brouillon → Validée → Payée) et rectificatives.

### Modules métier & Dialogues clés
- `export_tej.py` : Générateur XML TEJ (`TejXmlExporter`, `DGI_TO_TEJ_OPERATION`, millimes), dialogue d'export (`TejExportDialog`), persistance d'état (`tej_export_state.json` + `reconstruct_xml_from_saved_state`) et historique/accusés PDF (`TejDashboardDialog`).
- `import_tej_qt.py` : Lecture Excel/CSV/XML TEJ (`read_tej_certificates`, `read_tej_xml_string`), aperçu (`TejImportPreviewDialog`), intégration anti-doublon en base (`apply_tej_import_to_db`).
- `tiers_dialogs_qt.py`, `tiers_factures_widget_qt.py`, `affectation_rs_tiers_dialog_qt.py` : Gestion multi-rôles des tiers (Fournisseur/Client/Salarié/Bailleur), import TEJ tiers (`importer_tiers_tej`), fusion doublons, relevé Débit/Crédit.
- `achat_facture_dialog_qt.py`, `vente_facture_dialog_qt.py`, `reglement_groupe_dialog_qt.py`, `factures_sans_tiers_dialog_qt.py` : Saisie factures, règlements simples/groupés avec RS hors timbre.
- `paie_dialog_qt.py`, `import_paie_excel.py`, `paie_pdf_qt.py`, `cnss_trimestrielle_dialog_qt.py`, `documents_salaries_pdf.py` : Paie mensuelle, calcul IRPP/CSS/CNSS, bulletins/états PDF, déclarations CNSS trimestrielles (I3/I16 + fichier DS), imprimés officiels salariés (N45/AT18/P02).
- `grilles_salaires_dialog_qt.py`, `conges_absences_dialog_qt.py` : Grilles matricielles datées (trans-dossier), barèmes de primes liés à la convention collective (indépendants des grilles), avancement d'échelon à l'ancienneté, congés et absences payées/non payées.
- `contrats_location_dialog_qt.py` : Contrats de location (charge/produit), augmentations, échéancier, synchro RS loyers (codes 4/5/11).
- `irpp_is_acomptes_dialog_qt.py`, `etat_resultat_dialog_qt.py`, `immobilisations_dialog_qt.py`, `charges_diverses_dialog_qt.py`, `marge_detail_dialog_qt.py` : Clôture annuelle, IS/IRPP, amortissements et marges.
- `pdf_generator.py`, `dec_employeur_pdf.py`, `retenues_etat_pdf.py`, `export_pdf.py`, `export_reports_qt.py`, `pdf_coords_editor_qt.py` : Génération des formulaires DGI officiels (avec `templates/`), Déclaration Employeur annuelle (Annexes I–VII), éditeur de coordonnées PDF.
- `modules/cheque_printer/` : Sous-module autonome d'impression/OCR de chèques, traites et ordres de virement.
- `settings_qt.py`, `societe_backup_manager.py`, `ui_studio_dialog_qt.py`, `ui_studio_manager.py`, `updater_qt.py` : Paramétrage fiscal/app, sauvegarde/restauration par dossier, Studio Interface, mises à jour Velopack.

## 4. Flux principaux
1. **Cycle Déclaration Mensuelle** : `SocietesTabQt` / `MainWindow` sélectionne `(societe_id, mois, annee)` → `LazyTabLoader` charge les onglets `tabs_qt/*` via `DatabaseManager.get_session()` → chaque onglet calcule/persiste ses tables (`FactureAchat`, `TVA`, `RetenueSource`, etc.) → `DeclarationMensuelle.calculate_total()` agrège → `RecapTabQt` & `pdf_generator.py` produisent le récapitulatif et le PDF DGI.
2. **Cycle Retenues & TEJ** : `FactureAchat` / `ContratLocation` → `TejXmlExporter` (`export_tej.py`) génère le XML officiel en millimes, mémorise l'état dans `tej_export_state.json` et journalise dans `TejSubmissionLog` → import de l'Accusé PDF ou du XML/Excel portail via `TejDashboardDialog` / `import_tej_qt.py` (`apply_tej_import_to_db`, mode fusion anti-doublon) → met à jour `RetenueSource`, `RetenueDetail` et `Tiers` → rapprochement dans `tabs_qt/factures_tab_qt.py`.
3. **Cycle Paie, Grilles & Déclarations Sociales** : `GrilleSalaireVersion` (salaires de base datés) + `BaremePrimes` (lié à la convention collective, indépendant) + `CongeAbsence` → `resoudre_remuneration_a_date()` alimente `PaieMensuelle` (`paie_dialog_qt.py`) → `synchroniser_paie_vers_declaration()` alimente `RetenueSource` / `RetenueDetail` (Codes 1 IRPP & 3 CSS) → exports `cnss_trimestrielle_dialog_qt.py` et `dec_employeur_pdf.py`.

## 5. Règles critiques & Pièges
- **Montants & Arrondis** : Toujours 3 décimales (millimes tunisiens) ; le XML TEJ encode en **millimes entiers** (`_compute_tej_operation_millimes`) et impose `Ref_certif_chez_declarant` ≤ 15 caractères (`sanitize_tej_ref`). Base RS sur achats = **TTC hors timbre fiscal (1 DT)**.
- **Unités de taux mixtes** : Plusieurs colonnes historiques (`rs_defaut_taux`, `taux_retenue`) peuvent contenir un taux en décimal (`0.01`, `0.1`) ou en pourcentage (`1.0`, `10.0`). Toujours normaliser (`v / 100.0 if v > 0.5 else v`).
- **Anti-doublons Tiers (inter-dossiers)** : Les fiches `Tiers` sont partagées via `societes_associees` (M2M). Toujours passer par `find_existing_tiers()` + `associate_tiers_to_societe()` (`models.py`) et normaliser les MF via `_norm_tiers_mf_root` (zéro-padding 7 chiffres + clé, ex. `716676T` → `0716676T`) et CIN sur 8 chiffres.
- **Tiers multi-rôles & Code DGI** : Un tiers peut cumuler Bailleur (Code 4/5 à 10 %) et Fournisseur (Code 29/32 à 1 %/1,5 %). Ne jamais hériter un code loyer `(1, 4, 5, 11)` sur une `FactureAchat` (`_infer_purchase_code_for_taux`), et toujours donner priorité au code du XML TEJ.
- **Primes vs Grilles de salaires** : Les grilles (`GrilleSalaire`) et leurs barèmes de primes (`BaremePrimes.grille_salaire_id`) sont trans-dossiers et suivent des **chronologies de dates d'effet indépendantes**.
- **Migrations DB & SQLAlchemy** : Toute nouvelle colonne ajoutée dans `models.py` **doit** avoir son entrée `("table", "colonne", "TYPE")` dans `_MIGRATION_COLS` de `database_pg.py` (PostgreSQL existant ne recrée pas les tables).
- **Packaging Nuitka/Velopack & `pgserver`** : Ne pas déplacer `init_velopack_app()` en tête de `startup_fix_qt.py` ni casser `_setup_pgserver_nuitka()` dans `database_pg.py`.
- **Tests Qt sous Windows** : `QT_QPA_PLATFORM=offscreen` est requis avant l'import de PySide6 (`tests/conftest.py`). Un code de retour non nul (`0xC0000005` / `-1073740791`) peut survenir au teardown C++ de Qt après le bilan `passed` de pytest.
- **Données & Environnement** : Ne jamais toucher aux données live dans `%APPDATA%\GestionDeclarations\pgdata` depuis les tests (isolés via `PYTEST_CURRENT_TEST` et SQLite en mémoire). Ne pas committer les artefacts générés à la racine (`ANXEMP_*.txt`, `RECAP_DEC_EMP_*.txt`, `*.pdf`, `*.xlsx`).
