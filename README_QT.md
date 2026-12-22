# GestionDeclarations — Guide Technique Qt & Build (v1.0.0-beta.5)

## Structure du projet

```
GestionDeclarations_Qt/
├── startup_fix_qt.py              ← Point d'entrée principal (hooks Velopack + démarrage Qt)
├── app_qt.py                      ← Fenêtre principale, menus, barre latérale, aide (F1)
├── constants.py                   ← Version (APP_VERSION), taux fiscaux, constantes globales
├── config_manager.py              ← Configuration persistante, calendrier paie, heures sup Art. 90
├── models.py / database_pg.py     ← Modèles SQLAlchemy & moteur PostgreSQL embarqué / SQLite
├── compat_bridge.py               ← Signaux Qt, contrôle d'accès & wrapper DB
├── updater_qt.py                  ← Mises à jour automatiques Velopack (GitHub Releases)
├── feedback_dialog_qt.py          ← Dialogue « 💡 Envoyer une remarque / proposition » (mail)
├── paie_dialog_qt.py              ← Module Paie (pointage, 48h/40h, CSS, IRPP cumulatif, 13e/14e mois)
├── import_paie_excel.py           ← Import des exports paie Excel (PolyPaye)
├── pdf_generator.py               ← Génération PDF officielle DGI (incl. Page 11 TCL)
├── achat_facture_dialog_qt.py     ← Factures d'achat (incl. Frais généraux)
├── vente_facture_dialog_qt.py     ← Factures de vente
├── reglement_groupe_dialog_qt.py  ← Règlements groupés & répartition FIFO
├── tiers_dialogs_qt.py            ← Fiches Tiers (Fiscalité, type d'achat par défaut, RIB)
├── settings_qt.py                 ← Paramètres fiscaux (TVA, TFP, TCL multi-municipalités, Paie)
├── build_all_versions.py          ← Build Nuitka standalone + packaging Velopack + Inno Setup
├── installer.iss                  ← Script Inno Setup (intègre la structure Velopack Update.exe)
├── .github/workflows/
│   └── release-velopack.yml       ← CI/CD Windows GitHub Actions (tags v*.*.*)
├── modules/
│   └── cheque_printer/            ← Impression Chèques, Traites (IORT) & Virements multi-lignes
├── tabs_qt/                       ← Onglets principaux (Sociétés, TVA, RS, TCL, Récapitulatif…)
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

```powershell
python startup_fix_qt.py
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
git tag -a v1.0.0-beta.5 -m "GestionDeclarations v1.0.0-beta.5"
git push origin main v1.0.0-beta.5
```
Le workflow GitHub Actions **Release Velopack (Windows)** compile, pack et publie automatiquement la release sur GitHub.

---

## Dépannage courant

- **Emplacement des données utilisateur** : `%APPDATA%\GestionDeclarations\` (`pgdata/`, `config.json`, `app_state.json`, `logs/`, `cheque_printer/backgrounds/`).
- **Mode serveur PostgreSQL réseau** : configurable depuis *Fichier → Connexion base de données*.
- **Documentation utilisateur complète** : [GUIDE_UTILISATION.md](GUIDE_UTILISATION.md) (touche `F1` dans l'application).
