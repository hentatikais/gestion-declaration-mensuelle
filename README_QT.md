# GestionDeclarations — Guide Migration Qt & Build

## Structure du projet Qt

```
decl_work QT/
├── startup_fix_qt.py          ← Point d'entrée principal
├── app_qt.py                  ← QMainWindow + QTabWidget
├── compat_bridge.py           ← Signaux Qt + wrapper DB
├── base_dialog_qt.py          ← Classe mère des dialogs
├── tiers_dialogs_qt.py        ← Recherche + création tiers
├── achat_facture_dialog_qt.py ← Dialog facture achat
├── vente_facture_dialog_qt.py ← Dialog facture vente
├── gestion_declarations.spec  ← Config PyInstaller
├── version_info.txt           ← Métadonnées EXE Windows
├── build.bat                  ← Script de build Windows
├── qt.conf                    ← Config plugins Qt
├── _pyinstaller_hooks/        ← Hooks personnalisés
│   ├── hook-pgserver.py
│   └── hook-PySide6.py
└── tabs_qt/
    ├── __init__.py            ← (fichier vide)
    ├── societes_tab_qt.py
    ├── retenue_source_tab_qt.py
    ├── tfp_foprolos_tab_qt.py
    ├── droit_conso_tab_qt.py
    ├── tva_tab_qt.py
    ├── autres_taxes_tab_qt.py
    ├── factures_tab_qt.py
    └── recap_tab_qt.py
```

---

## Installation

```bash
pip install PySide6 pyinstaller pgserver sqlalchemy psycopg2-binary \
            pandas openpyxl reportlab pypdf
```

---

## Lancer l'application en développement

```bash
python startup_fix_qt.py
```

---

## Build Windows (exécutable)

### Méthode simple (double-clic)
```
build.bat
```

### Méthode manuelle
```bash
pyinstaller gestion_declarations.spec --clean
```

Le résultat est dans `dist/GestionDeclarations/GestionDeclarations.exe`.

### Build debug (si problème)
```bash
build.bat --debug
# ou
pyinstaller gestion_declarations.spec --clean --log-level=DEBUG
```

---

## Dépannage build courant

### "Failed to execute script startup_fix_qt.py"
Lancer depuis un terminal pour voir l'erreur :
```bash
dist\GestionDeclarations\GestionDeclarations.exe
```
Ou rebuilder avec console activée temporairement (changer `console=False` → `console=True` dans le .spec).

### Plugins Qt manquants (fenêtre noire / crash)
S'assurer que `qt.conf` est dans le même dossier que l'EXE.
Vérifier que `dist\GestionDeclarations\plugins\platforms\qwindows.dll` existe.

### pgserver ne démarre pas
- Vérifier que `dist\GestionDeclarations\pgserver\` contient `pginstall\bin\postgres.exe`
- Données PostgreSQL stockées dans `%APPDATA%\GestionDeclarations\pgdata`

### Taille du build trop grande
Ajouter dans le `.spec` section `excludes` :
```python
excludes += ['numpy', 'scipy', 'matplotlib', 'PIL', 'cv2']
```

---

## Créer un installeur NSIS (optionnel)

Installer [NSIS](https://nsis.sourceforge.io/) puis :
```bash
makensis installer.nsi
```

Exemple `installer.nsi` minimal :
```nsis
!define APP_NAME "GestionDeclarations"
!define APP_VERSION "5.0"
OutFile "${APP_NAME}_Setup_v${APP_VERSION}.exe"
InstallDir "$PROGRAMFILES\${APP_NAME}"
Section
  SetOutPath "$INSTDIR"
  File /r "dist\GestionDeclarations\*.*"
  CreateShortcut "$DESKTOP\${APP_NAME}.lnk" "$INSTDIR\${APP_NAME}.exe"
SectionEnd
```

---

## Documentation utilisateur

Pour consulter la documentation utilisateur détaillée, reportez-vous au :
👉 **[GUIDE_UTILISATION.md](file:///c:/projets/Gestion/GestionDeclarations_Qt/GUIDE_UTILISATION.md)**
*(Accessible également directement dans l'application via la touche <kbd>F1</kbd> ou le menu **Aide → Guide d'utilisation**).*

---

## Progression & Fonctionnalités Récentes

| Composant / Fonctionnalité | Statut | Description |
|----------------------------|--------|-------------|
| Infrastructure Qt (Phase 1) | ✅ Complet | Point d'entrée, DB manager, auth, thèmes |
| Dialogs Factures (Phase 2) | ✅ Complet | Saisie Achats/Ventes, calcul TVA/timbre |
| Tab Factures (Phase 3) | ✅ Complet | Imports Excel, ventilation, Sage 100 DME |
| Tab TVA (Phase 4) | ✅ Complet | Déductions, régularisations, reports |
| Tab Retenues + TFP (Phase 5) | ✅ Complet | 49 codes DGI, ventilation bénéficiaires |
| Tabs DC / Autres / Recap (Phase 6) | ✅ Complet | Synthèse, net à payer dynamique, marge brute |
| Tab Sociétés + Tiers (Phase 7) | ✅ Complet | Gestion des fiches, fusion doublons tiers |
| Build PyInstaller (Phase 8) | ✅ Complet | Exécutable Windows autonome |
| Module Export TEJ DGI | ✅ Complet | XML certifié, seuil 1000 DT, factures mois précédents, filtres live |
| Sauvegarde / Restauration (.gdbackup) | ✅ Complet | Sauvegarde complète JSON, restauration avec détection conflits |
| Tab Taxes Municipales (TCL) | ✅ Complet | Base CA/Marge, exonérations, synchro récap en temps réel |
| Dialog Paramètres Qt | ✅ Complet | Taux TVA/TFP, gabarits retenues, backup |
