# AUDIT MIGRATION Qt — GestionDeclarations
# Comparaison fonctionnalités legacy (Tkinter) vs Qt migré

## ✅ PRÉSENT ET FONCTIONNEL EN Qt

### Tabs de saisie (déclaration)
- ✅ Retenues à la source (saisie, bénéficiaires, totaux)
- ✅ TFP / FOPROLOS (calcul, exonération, sauvegarde)
- ✅ Droit de consommation (produits, achats, report)
- ✅ TVA (collectée, déductible, calcul, report mois précédent)
- ✅ Autres taxes CA (FODEC, codes 1-30, protection code 1)
- ✅ Factures achat (CRUD, Base 0%, export Excel, tri)
- ✅ Factures vente (CRUD, tous taux, FODEC, export)
- ✅ Taxes municipales (TCL, hôtelière, licence — version Tkinter améliorée)
- ✅ Récapitulatif (cartes KPI + accordéon par taxe)

### Sociétés
- ✅ Liste avec recherche + tri
- ✅ Ajouter / Modifier / Supprimer société
- ✅ Détail complet (IF, TVA, RC, adresse, activité)
- ✅ Liste déclarations par société
- ✅ Créer nouvelle déclaration (mois/année)
- ✅ Charger déclaration (double-clic → signal bridge)

### Tiers
- ✅ Recherche fournisseur/client (TiersSearchDialogQt)
- ✅ Création nouveau tiers (TiersCreateDialogQt)
- ✅ Branché dans factures achat et vente

### Calculs automatiques
- ✅ Recalcul TVA depuis factures
- ✅ Recalcul timbre depuis factures vente
- ✅ Recalcul FODEC depuis factures vente
- ✅ Report TVA mois précédent
- ✅ Ordre factures auto-incrémenté

---

## ❌ ABSENT — À MIGRER (Phase 9)

### PDF — Haute priorité
- ❌ `print_current_declaration()` — Impression déclaration en PDF
- ❌ `generate_etats_retenues()` — État global retenues PDF
- ❌ `generate_fiche_beneficiaire()` — Fiche bénéficiaire PDF
- ❌ `generate_all_fiches_beneficiaires()` — Toutes les fiches PDF
- ❌ `generate_declaration_employeur_annuelle()` — Déclaration employeur PDF
- ❌ `generate_declaration_employeur_rapide()` — Version rapide PDF
- ❌ `generate_declaration_employeur_template()` — Template PDF

### Export / Import — Haute priorité
- ❌ `exporter_csv_comptable()` — Export CSV comptable vente+achat
- ❌ `export_annual_report()` — Export rapport annuel Excel
- ❌ `show_annual_report()` — Affichage rapport annuel
- ❌ `import_excel_files()` — Import fichiers Excel
- ❌ `importer_classeur1_ventes()` — Import Classeur1 ventes (présent dans factures_tab legacy mais pas Qt)
- ❌ `charger_taxes_depuis_excel()` — Import taxes depuis Excel

### Workflow déclaration — Haute priorité
- ❌ `validate_declaration()` — Validation déclaration (changement statut)
- ❌ `record_payment()` — Enregistrer paiement
- ❌ `create_rectificative()` — Créer déclaration rectificative
- ❌ `select_type_declaration()` — Choisir type (spontanée/rectificative)
- ❌ `save_declaration()` / `save_all_declaration_data()` — Sauvegarde globale
- ❌ `check_unsaved_changes()` — Alerte modifications non sauvegardées
- ❌ `update_workflow_buttons()` — Boutons statut (brouillon/validé/payé)

### Bénéficiaires — Moyenne priorité
- ❌ `list_beneficiaires()` — Liste tous bénéficiaires
- ❌ `search_beneficiaire()` — Recherche avancée bénéficiaires
- ❌ `_show_beneficiaire_details()` — Détails bénéficiaire

### Paramètres — Moyenne priorité
- ❌ `open_settings_dialog()` — Dialog paramètres application
- ❌ `edit_tva_rates()` — Modifier taux TVA
- ❌ `edit_tfp_rates()` — Modifier taux TFP
- ❌ `edit_default_retenues()` — Retenues par défaut
- ❌ `edit_default_taxes()` — Taxes par défaut
- ❌ `reset_all_settings()` — Réinitialiser paramètres
- ❌ `_relaunch_wizard()` — Reconfigurer connexion DB

### Utilisateurs — Moyenne priorité
- ❌ `manage_users()` — Gestion utilisateurs
- ❌ `user_statistics()` — Statistiques utilisateurs
- ❌ `show_login_dialog()` — Dialog connexion

### Outils / Divers — Basse priorité
- ❌ `backup_societe()` / `restore_societe()` — Backup JSON société
- ❌ `show_about()` — À propos
- ❌ `show_help()` — Guide utilisation
- ❌ `show_errors()` / `show_recent_logs()` / `open_logs()` — Logs
- ❌ `open_pdf_coords_editor()` — Éditeur coordonnées PDF
- ❌ `open_layout_editor()` — Éditeur layout
- ❌ `_save_session()` / `_restore_session()` — Session persistante
- ❌ `init_default_retenues()` — Init retenues par défaut
- ❌ `init_default_autres_taxes()` — Init taxes par défaut
- ❌ `calculate_tva_report()` — Calcul report TVA dédié
- ❌ `show_tax_selection_dialog()` — Sélection taxes applicables
- ❌ Raccourcis clavier (Ctrl+S, Ctrl+P, F5, Escape)

---

## RÉSUMÉ PAR PRIORITÉ

| Priorité | Fonctionnalités | Nb |
|---|---|---|
| 🔴 Haute | PDF, Export CSV, Workflow déclaration, Sauvegarde | ~15 |
| 🟠 Moyenne | Bénéficiaires, Paramètres, Utilisateurs | ~12 |
| 🟡 Basse | Logs, Backup, Aide, Outils | ~10 |
| ✅ Migré | Tous les tabs, Sociétés, Tiers, Factures, Recap | ~30 |

**Couverture actuelle : ~37 fonctionnalités sur ~67 = 55%**
