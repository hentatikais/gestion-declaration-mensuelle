# Inventaire UI/UX exhaustif — Phase 1 (Lecture seule)

> Généré par analyse AST statique sur les **75 fichiers Python** du dépôt et par capture offscreen (`tools/capture_ui.py`).

## 1. Métriques globales

| Indicateur | Valeur |
|---|---:|
| Fichiers Python analysés | **75** |
| Classes d'interface recensées | **75** (1 `QMainWindow`, 55 `QDialog`, 19 `QWidget`/onglets) |
| Captures PNG générées (`docs/audit_ui/captures/`) | **52** |
| Écrans non capturés (avec raison) | **8** |
| Fichiers `.ui` / `.qss` externes | **0** / **0** (100 % construit en Python + `theme_qt.py`) |
| Appels `setStyleSheet(...)` inline | **623** |
| Appels `QMessageBox.*` / `QFileDialog.*` | **42** / **35** |
| `QSpinBox` / `QDoubleSpinBox` / `QComboBox` | **86** / **61** (protections `wheelEvent` : **19**) |
| Fichiers utilisant `Decimal` / `QLocale` | **3** (0 dans l'UI) / **0** |
| Fichiers utilisant `QThread` / `QRunnable` | **2** (`performance_qt.py`, `startup_fix_qt.py`) |

## 2. Inventaire complet des 75 classes d'interface

| # | Classe | Fichier:Ligne | Base | Point(s) d'entrée | Onglets | Widgets clés | Accès BDD / Services | Styles inline | Capture |
|---:|---|---|---|---|---|---|---|---:|---|
| 1 | `AchatFactureDialogQt` | `achat_facture_dialog_qt.py:55` | `BaseDialogQt` | `factures_sans_tiers_dialog_qt.py:404`, `tiers_factures_widget_qt.py:344` | Général, Taux, 💳 Règlement | QFormLayout, QGridLayout, SpinBox(2), Nav Prev/Next | Oui (thread UI) | 18 | ✅ 3 PNG |
| 2 | `StatusChip` | `app_qt.py:158` | `QWidget` | `app_qt.py:2140`, `app_qt.py:2147` | — | Widgets simples | Non | 2 | ⏭️ Sous-composant / contexte parent |
| 3 | `MainWindowQt` | `app_qt.py:187` | `QMainWindow` | `startup_fix_qt.py:735` | — | QFormLayout, QTableWidget, QStackedWidget, Nav Prev/Next | Oui (thread UI) | 40 | ⏭️ Non capturée (Nécessite session utilisateur authentifiée + séquence s) |
| 4 | `BaseDialogQt` | `base_dialog_qt.py:25` | `QDialog` | — | — | Widgets simples | Oui (thread UI) | 2 | ⏭️ Sous-composant / contexte parent |
| 5 | `BeneficiairesSearchDialog` | `beneficiaires_qt.py:46` | `QDialog` | `app_qt.py:1372` | — | QTableWidget, SpinBox(1) | Oui (thread UI) | 4 | ⏭️ Sous-composant / contexte parent |
| 6 | `_DetailDialog` | `beneficiaires_qt.py:379` | `QDialog` | `beneficiaires_qt.py:329` | — | QTableWidget | Non | 3 | ⏭️ Sous-composant / contexte parent |
| 7 | `CalculatriceDialog` | `calculatrice_qt.py:85` | `QDialog` | `achat_facture_dialog_qt.py:619`, `calculatrice_qt.py:8` | — | QGridLayout | Non | 6 | ✅ 1 PNG |
| 8 | `_ChargeEditDialog` | `charges_diverses_dialog_qt.py:40` | `QDialog` | `charges_diverses_dialog_qt.py:312`, `charges_diverses_dialog_qt.py:344` | — | QFormLayout, SpinBox(1) | Non | 2 | ⏭️ Sous-composant / contexte parent |
| 9 | `ChargesDiversesDialogQt` | `charges_diverses_dialog_qt.py:141` | `QDialog` | `app_qt.py:1523`, `etat_resultat_dialog_qt.py:616` | — | QTableWidget, SpinBox(1) | Oui (thread UI) | 8 | ✅ 1 PNG |
| 10 | `ContratEditDialogQt` | `contrats_location_dialog_qt.py:356` | `QDialog` | `contrats_location_dialog_qt.py:2019`, `contrats_location_dialog_qt.py:2029` | 🏢 Local & Propriétaire, 💰 Conditions Financières & Augmentations | QFormLayout, QTableWidget, SpinBox(4) | Oui (thread UI) | 11 | ⏭️ Sous-composant / contexte parent |
| 11 | `AugmentationLoyerDialogQt` | `contrats_location_dialog_qt.py:1223` | `QDialog` | `contrats_location_dialog_qt.py:2039`, `tabs_qt/contrats_location_tab_qt.py:387` | — | QFormLayout, SpinBox(2) | Oui (thread UI) | 3 | ⏭️ Sous-composant / contexte parent |
| 12 | `AugmentationEditDialogQt` | `contrats_location_dialog_qt.py:1384` | `QDialog` | `contrats_location_dialog_qt.py:1672` | — | QFormLayout, SpinBox(3) | Oui (thread UI) | 2 | ⏭️ Sous-composant / contexte parent |
| 13 | `HistoriqueAugmentationsDialogQt` | `contrats_location_dialog_qt.py:1543` | `QDialog` | `contrats_location_dialog_qt.py:2049`, `tabs_qt/contrats_location_tab_qt.py:399` | — | QTableWidget | Oui (thread UI) | 5 | ⏭️ Sous-composant / contexte parent |
| 14 | `ContratsLocationDialogQt` | `contrats_location_dialog_qt.py:1816` | `QDialog` | `tabs_qt/retenue_source_tab_qt.py:656`, `tabs_qt/societes_tab_qt.py:540` | — | QTableWidget | Oui (thread UI) | 10 | ✅ 1 PNG |
| 15 | `_MonthlyBarChartWidget` | `dashboard_annuel_dialog_qt.py:32` | `QWidget` | `dashboard_annuel_dialog_qt.py:338` | — | Widgets simples | Non | 0 | ⏭️ Sous-composant / contexte parent |
| 16 | `DashboardAnnuelDialogQt` | `dashboard_annuel_dialog_qt.py:270` | `QDialog` | `app_qt.py:1482` | — | SpinBox(1) | Non | 8 | ✅ 1 PNG |
| 17 | `DatabaseSetupDialog` | `db_setup_qt.py:13` | `QDialog` | `startup_fix_qt.py:653` | — | Widgets simples | Non | 5 | ⏭️ Non capturée (Assistant de configuration initiale serveur BDD) |
| 18 | `EcheancesFiscalesDialogQt` | `echeances_fiscales_dialog_qt.py:63` | `QDialog` | `app_qt.py:1462` | — | QTableWidget, SpinBox(1) | Oui (thread UI) | 7 | ✅ 1 PNG |
| 19 | `EtatResultatDialogQt` | `etat_resultat_dialog_qt.py:241` | `QDialog` | `app_qt.py:1496`, `ui_studio_dialog_qt.py:938` | 📋 État de Résultat & Passage Fiscal, ✏️ Ajustements Stocks, Amortissements & Fiscal | QGridLayout, QTableWidget, SpinBox(2) | Oui (thread UI) | 10 | ✅ 2 PNG |
| 20 | `ExportReportsWidget` | `export_reports_qt.py:31` | `QWidget` | `app_qt.py:524` | — | QGridLayout | Oui (thread UI) | 5 | ⏭️ Sous-composant / contexte parent |
| 21 | `_AnnualReportDialog` | `export_reports_qt.py:490` | `QDialog` | `export_reports_qt.py:321` | — | SpinBox(1) | Non | 1 | ⏭️ Sous-composant / contexte parent |
| 22 | `TejExportDialog` | `export_tej.py:1243` | `QDialog` | `app_qt.py:545`, `tabs_qt/retenue_source_tab_qt.py:522` | 📑 Factures & Certificats TEJ, 📄 Code XML TEJ, ⚠️ Contrôles & Avertissements | QTableWidget, SpinBox(1) | Oui (thread UI) | 24 | ✅ 3 PNG |
| 23 | `TejDashboardDialog` | `export_tej.py:2612` | `QDialog` | `export_tej.py:1721`, `tabs_qt/retenue_source_tab_qt.py:536` | — | QTableWidget | Oui (thread UI) | 8 | ✅ 1 PNG |
| 24 | `FacturesSansTiersDialogQt` | `factures_sans_tiers_dialog_qt.py:30` | `BaseDialogQt` | `app_qt.py:1649`, `tiers_dialogs_qt.py:1191` | — | QTableWidget | Oui (thread UI) | 9 | ✅ 1 PNG |
| 25 | `_ImmobilisationEditDialog` | `immobilisations_dialog_qt.py:122` | `QDialog` | `immobilisations_dialog_qt.py:402`, `immobilisations_dialog_qt.py:434` | — | QFormLayout, SpinBox(2) | Non | 2 | ⏭️ Sous-composant / contexte parent |
| 26 | `ImmobilisationsDialogQt` | `immobilisations_dialog_qt.py:229` | `QDialog` | `app_qt.py:1510`, `etat_resultat_dialog_qt.py:607` | — | QTableWidget, SpinBox(1) | Oui (thread UI) | 9 | ✅ 1 PNG |
| 27 | `TejImportPreviewDialog` | `import_tej_qt.py:426` | `QDialog` | `tabs_qt/retenue_source_tab_qt.py:447` | — | QTableWidget | Non | 7 | ⏭️ Non capturée (Nécessite un payload XML TEJ parsé en entrée) |
| 28 | `IrppIsAcomptesDialogQt` | `irpp_is_acomptes_dialog_qt.py:328` | `QDialog` | `app_qt.py:1536`, `etat_resultat_dialog_qt.py:655` | 🧮 Calcul IRPP / IS, 💳 Acomptes & Liquidation | QFormLayout, QGridLayout, SpinBox(6) | Oui (thread UI) | 25 | ✅ 2 PNG |
| 29 | `LoginDialog` | `login_users_qt.py:100` | `QDialog` | `startup_fix_qt.py:712` | — | Widgets simples | Non | 10 | ✅ 1 PNG |
| 30 | `LogsViewerDialog` | `logs_about_qt.py:92` | `QDialog` | `app_qt.py:1835`, `app_qt.py:1838` | — | Widgets simples | Non | 6 | ✅ 1 PNG |
| 31 | `AboutDialog` | `logs_about_qt.py:245` | `QDialog` | `app_qt.py:1846` | — | QFormLayout | Non | 15 | ✅ 1 PNG |
| 32 | `DetailMargeDialogQt` | `marge_detail_dialog_qt.py:29` | `BaseDialogQt` | `tabs_qt/recap_tab_qt.py:442` | 📅 Synthèse Mensuelle (Année en cours), 🏢 Loyers & Déductions, 📋 Détail des Factures, 📊 Comparaison N vs N-1 | QTableWidget | Oui (thread UI) | 13 | ⏭️ Sous-composant / contexte parent |
| 33 | `_PaieLigneDialog` | `paie_dialog_qt.py:166` | `QDialog` | `paie_dialog_qt.py:1377`, `paie_dialog_qt.py:1417` | — | QFormLayout, QGridLayout, SpinBox(10) | Oui (thread UI) | 5 | ⏭️ Sous-composant / contexte parent |
| 34 | `PaieDialogQt` | `paie_dialog_qt.py:640` | `QDialog` | `app_qt.py:1549`, `ui_studio_dialog_qt.py:932` | — | QTableWidget | Oui (thread UI) | 13 | ✅ 1 PNG |
| 35 | `PDFCoordsEditorDialog` | `pdf_coords_editor_qt.py:438` | `QDialog` | `ui_studio_dialog_qt.py:468` | — | QGridLayout, QTableWidget, SpinBox(4) | Non | 33 | ⏭️ Sous-composant / contexte parent |
| 36 | `RechercheGlobaleFacturesDialogQt` | `recherche_globale_dialog_qt.py:117` | `QDialog` | `app_qt.py:1567` | — | QTableWidget | Oui (thread UI) | 3 | ⏭️ Sous-composant / contexte parent |
| 37 | `RetenuesEtatDialog` | `retenues_etat_dialog_qt.py:54` | `QDialog` | `app_qt.py:1399` | — | SpinBox(1) | Oui (thread UI) | 9 | ✅ 1 PNG |
| 38 | `SettingsDialog` | `settings_qt.py:32` | `QDialog` | `app_qt.py:1703`, `app_qt.py:1714` | 💰  Taux TVA, 📊  Taux TFP, 💼  Paie & CNSS, 👤  Retenues, 💾  Backup | QFormLayout, QTableWidget, SpinBox(3) | Oui (thread UI) | 11 | ✅ 5 PNG |
| 39 | `RestoreSocieteDialog` | `societe_backup_manager.py:764` | `QDialog` | `settings_qt.py:421`, `tabs_qt/societes_tab_qt.py:676` | — | Widgets simples | Non | 6 | ⏭️ Non capturée (Nécessite un fichier archive .gdbak valide sélectionné ) |
| 40 | `MaterialCard` | `theme_qt.py:539` | `QWidget` | `export_reports_qt.py:138`, `tabs_qt/recap_tab_qt.py:412` | — | Widgets simples | Non | 1 | ⏭️ Sous-composant / contexte parent |
| 41 | `TiersSearchDialogQt` | `tiers_dialogs_qt.py:383` | `QDialog` | `achat_facture_dialog_qt.py:837`, `app_qt.py:1441` | — | QTableWidget | Oui (thread UI) | 13 | ✅ 1 PNG |
| 42 | `TiersCreateDialogQt` | `tiers_dialogs_qt.py:1331` | `QDialog` | `achat_facture_dialog_qt.py:867`, `achat_facture_dialog_qt.py:896` | 👤 Identité, 📞 Coordonnées, ⚙️ Fiscalité, 💼 Paie & IRPP, 🏢 Disponibilité, 📄 Factures | QFormLayout, QGridLayout, SpinBox(6), Nav Prev/Next | Oui (thread UI) | 17 | ✅ 5 PNG |
| 43 | `TiersFacturesWidget` | `tiers_factures_widget_qt.py:29` | `QWidget` | `tiers_dialogs_qt.py:2078`, `tiers_factures_widget_qt.py:468` | — | QTableWidget | Oui (thread UI) | 1 | ⏭️ Sous-composant / contexte parent |
| 44 | `TiersFacturesDialogQt` | `tiers_factures_widget_qt.py:365` | `BaseDialogQt` | `tiers_dialogs_qt.py:973` | — | Widgets simples | Oui (thread UI) | 4 | ⏭️ Sous-composant / contexte parent |
| 45 | `UiStudioDialogQt` | `ui_studio_dialog_qt.py:376` | `QDialog` | `app_qt.py:1732` | 🎯 Coordonnées PDF, 📑 Barre latérale, ✨ Éditeur Visuel Onglets, 🪟 Éditeur Visuel Fenêtres | QFormLayout, QTableWidget, SpinBox(10) | Non | 22 | ⏭️ Non capturée (PermissionError: [WinError 5] Accès refusé: 'C:\\Users\) |
| 46 | `CustomTabWidgetQt` | `ui_studio_manager.py:662` | `QWidget` | `app_qt.py:1818`, `ui_studio_dialog_qt.py:1250` | — | QFormLayout, SpinBox(2) | Non | 8 | ⏭️ Sous-composant / contexte parent |
| 47 | `UserFormDialog` | `users_management_qt.py:28` | `QDialog` | `users_management_qt.py:331`, `users_management_qt.py:352` | — | QFormLayout | Oui (thread UI) | 6 | ⏭️ Sous-composant / contexte parent |
| 48 | `UsersManagementDialog` | `users_management_qt.py:174` | `QDialog` | `app_qt.py:1311` | — | QTableWidget | Oui (thread UI) | 9 | ✅ 1 PNG |
| 49 | `VenteFactureDialogQt` | `vente_facture_dialog_qt.py:55` | `BaseDialogQt` | `factures_sans_tiers_dialog_qt.py:415`, `tiers_factures_widget_qt.py:355` | Général, Taux TVA, 💳 Règlement | QFormLayout, QGridLayout, SpinBox(2), Nav Prev/Next | Oui (thread UI) | 12 | ✅ 3 PNG |
| 50 | `ValidationDialog` | `workflow_dialogs_qt.py:31` | `QDialog` | `app_qt.py:558`, `startup_fix_qt.py:804` | — | QFormLayout | Oui (thread UI) | 7 | ⏭️ Sous-composant / contexte parent |
| 51 | `PaiementDialog` | `workflow_dialogs_qt.py:160` | `QDialog` | `app_qt.py:570`, `startup_fix_qt.py:815` | — | QFormLayout, SpinBox(1) | Oui (thread UI) | 5 | ⏭️ Sous-composant / contexte parent |
| 52 | `RectificativeDialog` | `workflow_dialogs_qt.py:301` | `QDialog` | `app_qt.py:582`, `startup_fix_qt.py:826` | — | QFormLayout | Oui (thread UI) | 6 | ⏭️ Sous-composant / contexte parent |
| 53 | `AutresTaxesTabQt` | `tabs_qt/autres_taxes_tab_qt.py:40` | `QWidget` | `startup_fix_qt.py:293` | — | QTableWidget | Oui (thread UI) | 3 | ✅ 1 PNG |
| 54 | `AutreTaxeDialog` | `tabs_qt/autres_taxes_tab_qt.py:294` | `QDialog` | `tabs_qt/autres_taxes_tab_qt.py:214`, `tabs_qt/autres_taxes_tab_qt.py:237` | — | QFormLayout, SpinBox(3) | Oui (thread UI) | 1 | ⏭️ Sous-composant / contexte parent |
| 55 | `ContratsLocationTabQt` | `tabs_qt/contrats_location_tab_qt.py:37` | `QWidget` | `startup_fix_qt.py:263` | — | QTableWidget | Oui (thread UI) | 11 | ⏭️ Sous-composant / contexte parent |
| 56 | `DroitConsoTabQt` | `tabs_qt/droit_conso_tab_qt.py:38` | `QWidget` | `startup_fix_qt.py:288` | — | QGridLayout, SpinBox(1) | Oui (thread UI) | 4 | ✅ 1 PNG |
| 57 | `_Sage100ParamsDialog` | `tabs_qt/factures_tab_qt.py:431` | `QDialog` | `tabs_qt/factures_tab_qt.py:4432`, `tabs_qt/factures_tab_qt.py:4564` | — | QFormLayout | Non | 2 | ⏭️ Sous-composant / contexte parent |
| 58 | `_SelectCertificatDialog` | `tabs_qt/factures_tab_qt.py:498` | `QDialog` | `tabs_qt/factures_tab_qt.py:1112`, `tabs_qt/factures_tab_qt.py:1123` | — | QTableWidget | Non | 1 | ⏭️ Sous-composant / contexte parent |
| 59 | `_SelectFactureDialog` | `tabs_qt/factures_tab_qt.py:559` | `QDialog` | `tabs_qt/factures_tab_qt.py:1134` | — | QTableWidget | Non | 1 | ⏭️ Sous-composant / contexte parent |
| 60 | `_RapprochementTejDialog` | `tabs_qt/factures_tab_qt.py:620` | `QDialog` | `tabs_qt/factures_tab_qt.py:4749` | — | QTableWidget | Oui (thread UI) | 9 | ⏭️ Sous-composant / contexte parent |
| 61 | `FacturesTabQt` | `tabs_qt/factures_tab_qt.py:1536` | `QWidget` | `startup_fix_qt.py:268`, `tabs_qt/factures_tab_qt.py:1540` | — | QGridLayout, QTableWidget, SpinBox(4) | Oui (thread UI) | 24 | ✅ 4 PNG |
| 62 | `KPICard` | `tabs_qt/recap_tab_qt.py:22` | `QWidget` | `tabs_qt/recap_tab_qt.py:329` | — | Widgets simples | Non | 6 | ⏭️ Sous-composant / contexte parent |
| 63 | `AccordionRow` | `tabs_qt/recap_tab_qt.py:115` | `QWidget` | `tabs_qt/recap_tab_qt.py:360` | — | Widgets simples | Non | 9 | ⏭️ Sous-composant / contexte parent |
| 64 | `RecapTabQt` | `tabs_qt/recap_tab_qt.py:255` | `QWidget` | `startup_fix_qt.py:303` | — | QGridLayout, QTableWidget | Oui (thread UI) | 9 | ✅ 1 PNG |
| 65 | `RetenueSourceTabQt` | `tabs_qt/retenue_source_tab_qt.py:73` | `QWidget` | `startup_fix_qt.py:278` | — | QTableWidget | Oui (thread UI) | 2 | ✅ 1 PNG |
| 66 | `_Sage100RsParamsDialog` | `tabs_qt/retenue_source_tab_qt.py:830` | `QDialog` | `tabs_qt/retenue_source_tab_qt.py:555` | — | QFormLayout | Non | 4 | ⏭️ Sous-composant / contexte parent |
| 67 | `RetenueDialog` | `tabs_qt/retenue_source_tab_qt.py:910` | `QDialog` | `tabs_qt/retenue_source_tab_qt.py:326`, `tabs_qt/retenue_source_tab_qt.py:360` | — | QFormLayout, SpinBox(1) | Oui (thread UI) | 1 | ⏭️ Sous-composant / contexte parent |
| 68 | `RetenueDetailDialog` | `tabs_qt/retenue_source_tab_qt.py:1084` | `QDialog` | `tabs_qt/retenue_source_tab_qt.py:729` | — | QFormLayout, SpinBox(3) | Oui (thread UI) | 1 | ⏭️ Sous-composant / contexte parent |
| 69 | `SocietesTabQt` | `tabs_qt/societes_tab_qt.py:74` | `QWidget` | `startup_fix_qt.py:740` | — | QGridLayout, QTableWidget | Oui (thread UI) | 1 | ⏭️ Non capturée (TypeError: 'PySide6.QtWidgets.QWidget.__init__' called ) |
| 70 | `SocieteDialog` | `tabs_qt/societes_tab_qt.py:749` | `QDialog` | `settings_qt.py:421`, `societe_backup_manager.py:764` | — | QFormLayout, SpinBox(1) | Oui (thread UI) | 10 | ✅ 1 PNG |
| 71 | `NewDeclarationDialog` | `tabs_qt/societes_tab_qt.py:1296` | `QDialog` | `app_qt.py:2412`, `tabs_qt/societes_tab_qt.py:526` | — | QFormLayout | Oui (thread UI) | 2 | ✅ 1 PNG |
| 72 | `TaxesMunicipalesTabQt` | `tabs_qt/taxes_municipales_tab_qt.py:71` | `QWidget` | `startup_fix_qt.py:298` | 🏪  TCL, 🏨  Taxe hôtelière, 🍺  Droit de licence | QGridLayout, QTableWidget, SpinBox(2) | Oui (thread UI) | 11 | ✅ 1 PNG |
| 73 | `TFPFoprolosTabQt` | `tabs_qt/tfp_foprolos_tab_qt.py:25` | `QWidget` | `startup_fix_qt.py:283` | 📊 TFP, 🏠 FOPROLOS | QGridLayout, SpinBox(2) | Oui (thread UI) | 11 | ✅ 2 PNG |
| 74 | `TVATabQt` | `tabs_qt/tva_tab_qt.py:52` | `QWidget` | `startup_fix_qt.py:273`, `tabs_qt/tva_tab_qt.py:55` | — | QGridLayout, SpinBox(1) | Oui (thread UI) | 9 | ✅ 1 PNG |
| 75 | `WorkflowBarQt` | `tabs_qt/workflow_bar_qt.py:53` | `QWidget` | `startup_fix_qt.py:790`, `tabs_qt/workflow_bar_qt.py:8` | — | Widgets simples | Non | 7 | ⏭️ Sous-composant / contexte parent |

## 3. Écrans non capturés (détail des raisons)

| Écran | Raison |
|---|---|
| `25_ui_studio` (UiStudioDialogQt) | PermissionError: [WinError 5] Accès refusé: 'C:\\Users\\henta\\AppData\\Roaming\\GestionDeclarations\\ui_layout.json' |
| `30_tab_societes` (SocietesTabQt) | TypeError: 'PySide6.QtWidgets.QWidget.__init__' called with wrong argument types: |
| `MainWindowQt` (Fenêtre principale complète) | Nécessite session utilisateur authentifiée + séquence startup complète |
| `RestoreSocieteDialog` (RestoreSocieteDialog) | Nécessite un fichier archive .gdbak valide sélectionné par l'utilisateur |
| `TejImportPreviewDialog` (TejImportPreviewDialog) | Nécessite un payload XML TEJ parsé en entrée |
| `ValidationDialog / PaiementDialog / RectificativeDialog` (Dialogues workflow déclaration) | Déclenchés contextuellement depuis WorkflowBarQt selon statut de déclaration |
| `_PaieLigneDialog / _ChargeEditDialog / _ImmobilisationEditDialog` (Sous-dialogues d'édition ligne) | Instanciés depuis leurs dialogues parents avec une ligne sélectionnée |
| `DatabaseSetupDialog` (Configuration PostgreSQL) | Assistant de configuration initiale serveur BDD |