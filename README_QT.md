# GestionERP Tunisie — Guide Technique Qt & Build (v1.9.0-beta.3)

> *Identifiant technique Velopack / AppData conservé : `GestionDeclarations` (rétrocompatibilité totale des bases `pgdata` et mises à jour).*

## Structure du projet

```
GestionDeclarations_Qt/
├── startup_fix_qt.py              ← Point d'entrée principal (Velopack + CLI --hub / --pos / --module=…)
├── app_qt.py                      ← Fenêtre principale complète (menus, barre latérale, aide F1)
├── module_launchers_qt.py         ← Hub de lancement & fenêtres autonomes dédiées par module (QMainWindow)
├── packs_manager.py               ← Système de Packs activables & profils métiers (Fiscalité, Paie, Compta, Commercial…)
├── constants.py                   ← Version (APP_VERSION), taux fiscaux, constantes globales
├── config_manager.py              ← Configuration persistante, calendrier paie, heures sup Art. 90
├── models.py / database_pg.py     ← Modèles SQLAlchemy & moteur PostgreSQL embarqué / SQLite
├── societe_backup_manager.py      ← Sauvegarde / restauration complète par société (.gdbackup)
├── compat_bridge.py               ← Signaux Qt, contrôle d'accès & wrapper DB
├── permissions_manager.py         ← Gestion des rôles, droits par module & accès sociétés
├── updater_qt.py                  ← Mises à jour automatiques Velopack (GitHub Releases)
├── feedback_dialog_qt.py          ← Dialogue « 💡 Envoyer une remarque / proposition » (mail)
│
├── # Pack Comptabilité Générale (SCE Tunisie)
├── comptabilite_engine.py         ← Moteur SCE (plan comptable, OD DGI/RS/Amort., lettrage, Bilan NCT 01, clôture)
├── comptabilite_pdf_qt.py         ← Journal Général PDF, Balance, Grand Livre, Bilan NCT 01 & Excel 4 feuilles
├── comptabilite_dialog_qt.py      ← Interface Comptabilité Générale (saisie guidée par journal, brouillard, états)
├── compta_avance_engine.py        ← Phase 2 Sage 100 : Rapprochement bancaire 532, Analytique, Modèles/Abonnements, Balance Âgée 411/401, Flux NCT 01 + PDF A4
├── compta_avance_dialogs_qt.py    ← 5 dialogues Qt Comptabilité SCE Avancée (avec ventilation analytique & exports PDF)
│
├── # Pack Paie & RH Avancée (Tunisie)
├── paie_avance_engine.py          ← Phase 3 Sage 100 : Avances/Prêts, STC & Attestations PDF, Virement masse CSV, OD Paie SCE, Contrats RH
├── paie_avance_dialogs_qt.py      ← Centre Paie & RH Avancé (4 onglets)
├── paie_pointeuse_engine.py       ← Import Pointeuse biométrique (CSV / ZKTeco) & Rappels de salaire rétroactifs
│
├── # Pack Gestion Commerciale, Stock, Production, POS & Restauration
├── commercial_engine.py           ← Cycle Achat/Vente (+ Bon de Retour Client BRV), immuabilité, suspensions TVA/FODEC, sync BC→OF, double visa Prod/Livraison, pont DGI/TEJ
├── commercial_avance_engine.py    ← Phase 1 Sage 100 : Plafond encours client, Lots/Séries FEFO, Statistiques & Palmarès N/N-1, Abonnements
├── commercial_avance_dialogs_qt.py← Dialogues Statistiques/Palmarès, Abonnements & Lots/Péremptions FEFO
├── commercial_gammes_engine.py    ← Gammes / Variantes d'articles (matrice Taille × Couleur) & Contremarque BC Client → BC Fournisseur
├── releve_compte_tiers.py         ← Relevé de compte chronologique Client / Fournisseur + export PDF A4
├── depots_caisses_dialogs_qt.py   ← Fiches enrichies Dépôts/Magasins (adresse, tél, email, horaires) & Caisses (caissier assigné, plafond espèces, compte SCE)
├── sage100_finitions_engine.py    ← Phase 4 Sage 100 : Multi-devises BCT, Frais d'approche Import, Kits/Packs BOM, Envoi PDF SMTP
├── sage100_finitions_dialogs_qt.py← Dialogues Devises/Import, Kits/Packs & Envoi E-mail PDF SMTP
├── stock_production_engine.py     ← Multi-dépôts (Réel/Virtuel), CMUP/FIFO/LIFO, Kardex, Bons de Transfert, BOM, OF & MRP
├── commercial_pdf_qt.py           ← Modèle de Facture personnalisable pleine page A4 (Logo, RIB, TVA par taux, détail règlements, filigrane), BL, BC, OF, Kardex, Dérogations PDF & Excel
├── commercial_dialog_qt.py        ← Interface Gestion Commerciale (panneau latéral + menus Articles/Tarifs/Administration, éditeur modèle facture, détail paiements, recherche/création tiers)
├── document_scanner_qt.py         ← Numérisation directe Windows WIA multi-pages PDF pour pièces jointes & attestations
├── tarifs_promotions_engine.py    ← Listes de Prix (paliers qté, VIP, famille) & Promotions commerciales
├── numerotation_engine.py         ← Souches & préfixes de numérotation par Magasin, Caisse et Nature de document
├── commissions_engine.py          ← Commerciaux, objectifs & calcul des commissions (% ou fixe / famille)
├── remise_banque_engine.py        ← Bordereaux de Remise en Banque (Chèques/Traites, Encaissement/Escompte, OD SCE & lien Recouvrement)
├── pos_offline_manager.py         ← Cache SQLite local & file de tickets offline-first + tickets 80 mm / multi-sociétés / Rapport Z filtré par caisse
├── pos_caisse_dialog_qt.py        ← Interface Caisse Tactile (POS) plein écran (client nominatif, tables/remises serveurs X−Y, synchro auto 30 s)
├── packs_multi_societes_dialog_qt.py ← Articles Intermédiaires / Packs répartis sur 2+ sociétés (2 tickets + récap 80 mm)
├── caisse_liquidite_engine.py     ← Liquidité multi-magasins/multi-caisses & validation obligatoire Direction Financière
├── restauration_engine.py         ← Pack Restauration : zones, tables, serveurs PIN, KDS, multi-cuisines/bars 80 mm/ESC-POS, remises serveurs X−Y
├── restauration_dialog_qt.py      ← Interface Pack Restauration (plan de salle, KDS, suivi remises serveurs, Split Bill UI, postes/imprimantes)
├── restauration_mobile_server.py  ← Mini-serveur HTTP Wi-Fi local (stdlib, jeton Bearer) pour terminaux mobiles serveurs
├── tresorerie_previsionnelle_engine.py    ← Prévisionnel de Trésorerie 30/60/90 j (caisses, banques 532, ventes, achats, loyers, paie, DGI & CNSS) + PDF A4
├── tresorerie_previsionnelle_dialog_qt.py ← Tableau de bord Qt Prévisionnel de Trésorerie (Cash-Flow)
│
├── # Pack Recouvrement & Contentieux (Débiteurs · Huissiers · Maîtres · Traites impayées)
├── recouvrement_juridique.py      ← Moteur contentieux Tunisie (relances, traites impayées, huissiers, avocats)
├── recouvrement_pdf_qt.py         ← Mises en demeure, bordereaux, dossiers huissier/avocat PDF A4
├── recouvrement_dialog_qt.py      ← Interface Recouvrement & Contentieux
├── recouvrement_p3_dialogs_qt.py  ← Sous-dialogues avancés (actions juridiques, remises en lot, exports)
│
├── # Fiscalité, Paie & Tiers
├── paie_dialog_qt.py              ← Module Paie (pointage, 48h/40h, CSS, IRPP cumulatif, 13e/14e mois)
├── import_paie_excel.py           ← Import des exports paie Excel (PolyPaye)
├── pdf_generator.py               ← Génération PDF officielle DGI (incl. Page 11 TCL)
├── achat_facture_dialog_qt.py     ← Factures d'achat (incl. Frais généraux)
├── vente_facture_dialog_qt.py     ← Factures de vente
├── reglement_groupe_dialog_qt.py  ← Règlements groupés & répartition FIFO
├── tiers_dialogs_qt.py            ← Fiches Tiers (Fiscalité, RIB, Suspensions TVA/FODEC, création document commercial)
├── settings_qt.py                 ← Paramètres fiscaux (TVA, TFP, TCL multi-municipalités, Paie)
│
├── build_all_versions.py          ← Build Nuitka standalone + packaging Velopack + Inno Setup
├── installer.iss                  ← Script Inno Setup (intègre la structure Velopack Update.exe)
├── .github/workflows/
│   └── release-velopack.yml       ← CI/CD Windows GitHub Actions (tags v*.*.*)
├── modules/
│   └── cheque_printer/            ← Impression Chèques, Traites (IORT) & Virements multi-lignes
├── tabs_qt/                       ← Onglets principaux (Sociétés, TVA, RS, TCL, Récapitulatif…)
├── tests/                         ← Suite de tests automatisés Pytest (Commercial, POS, Compta, Packs…)
├── templates/                     ← Formulaires PDF officiels DGI
├── resources/                     ← Fonds d'impression & ressources statiques
└── locales/                       ← Traductions FR / AR (RTL) / EN
```

---

## Installation (environnement de développement)

```powershell
pip install -r requirements_qt.txt
```

Pour la compilation Windows :
```powershell
pip install nuitka zstandard ordered-set
dotnet tool install -g vpk
```

---

## Lancer l'application en développement

### Interface complète (tous les packs activés)
```powershell
python startup_fix_qt.py
```

### Hub & Interfaces dédiées par module (CLI)
Chaque module peut être lancé comme une application autonome complète (avec ses propres menus, barre d'état et sélecteur de société) :
```powershell
python startup_fix_qt.py --hub                    # Hub visuel de choix de module
python startup_fix_qt.py --pos                    # Caisse Tactile (POS) directe (mode offline-first)
python startup_fix_qt.py --module=restauration    # Pack Restauration (Tables, Serveurs PIN, KDS, multi-cuisines/bars & Wi-Fi)
python startup_fix_qt.py --module=commercial      # Gestion Commerciale, Stock, Production & Transferts
python startup_fix_qt.py --module=comptabilite    # Comptabilité Générale (SCE Tunisie)
python startup_fix_qt.py --module=paie            # Paie, CNSS & RH
python startup_fix_qt.py --module=recouvrement    # Recouvrement & Contentieux
python startup_fix_qt.py --module=tresorerie      # Trésorerie, Moyens de paiement & Loyers
python startup_fix_qt.py --module=fiscalite       # Déclarations Fiscales Mensuelles & TEJ
```
Le Hub est aussi accessible depuis l'interface complète via **Fichier → 🪟 Interfaces dédiées par module (Hub)…**.

---

## Tests automatisés

```powershell
pytest tests/ -q
```

---

## Build Windows (Nuitka + Velopack + Inno Setup)

### 1. Pré-vérification des fichiers et de la syntaxe
```powershell
python build_all_versions.py --check-only
```

### 2. Compilation complète locale
```powershell
python build_all_versions.py --full-only
```
Étapes exécutées automatiquement :
1. Compilation **Nuitka standalone** (`dist_nuitka/GestionDeclarations.dist/`).
2. Packaging **Velopack** (`vpk pack`) → `Releases/GestionDeclarations-win-Setup.exe` + `.nupkg` + `RELEASES`.
3. Préparation du stage Velopack (`Update.exe` + `current/` sans `.portable`) et compilation **Inno Setup** (`installer.iss`) pour que même les installations via Inno Setup bénéficient des mises à jour automatiques Velopack.

### 3. Compilation & Release automatique sur GitHub
```powershell
git tag -a v1.9.0-beta.1 -m "GestionERP Tunisie v1.9.0-beta.1"
git push origin main v1.9.0-beta.1
```
Le workflow GitHub Actions **Release Velopack (Windows)** compile, pack et publie automatiquement la release sur GitHub.

---

## Dépannage courant

- **Emplacement des données utilisateur** : `%APPDATA%\GestionDeclarations\` (`pgdata/`, `config.json`, `app_state.json`, `logs/`, `cheque_printer/backgrounds/`).
- **Cache local Caisse Tactile (POS) hors-ligne** : `%USERPROFILE%\.gestion_declarations_pos\pos_local_cache.db` (repli automatique vers `%LOCALAPPDATA%` si protégé).
- **Mode serveur PostgreSQL réseau** : configurable depuis *Fichier → Connexion base de données*.
- **Documentation utilisateur complète** : [GUIDE_UTILISATION.md](GUIDE_UTILISATION.md) (touche `F1` dans l'application).
