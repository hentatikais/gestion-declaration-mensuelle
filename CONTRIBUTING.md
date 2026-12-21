# 🤝 Contribuer à GestionDéclarations Qt

Merci pour votre intérêt ! **GestionDéclarations** est une application desktop Windows (Python 3.12 / PySide6 / SQLAlchemy / PostgreSQL embarqué) dédiée à la gestion fiscale, sociale et TEJ en Tunisie.

Que vous soyez **développeur Python/Qt**, **expert-comptable / comptable** (retours métier & conformité DGI/CNSS/TEJ) ou **testeur QA**, toute contribution est la bienvenue.

---

## 1. Prérequis & Installation locale

- **OS** : Windows 10/11 (cible principale)
- **Python** : `3.12+`
- **Outils optionnels (build release)** : `nuitka`, `.NET SDK 8` + `vpk` (Velopack), `Inno Setup 6`

```powershell
git clone https://github.com/hentatikais/gestion-declaration-mensuelle.git
cd gestion-declaration-mensuelle
pip install -r requirements_qt.txt
python startup_fix_qt.py
```

Pour comprendre rapidement l'organisation du code avant de modifier un module, consultez [ARCHITECTURE.md](ARCHITECTURE.md).

---

## 2. Lancer les tests & vérifications

Les tests s'exécutent en mode offscreen Qt avec SQLite en mémoire (sans toucher à aucune base PostgreSQL réelle) :

```powershell
# Suite complète
pytest -q --tb=short

# Exemples ciblés
pytest tests/test_propositions_tej.py -v
pytest tests/test_dec_employeur.py tests/test_primes_calcul.py -v

# Pré-vérification syntaxe & ressources build
python build_all_versions.py --check-only --no-inno
```

> **Note Windows / PySide6** : en mode `offscreen`, le processus Python peut occasionnellement retourner un code de sortie non nul *après* la fin des tests lors du teardown Qt (voir `tests/conftest.py`). Fiez-vous au résumé `N passed, 0 failed` de `pytest`.

---

## 3. Conventions & Règles Critiques du Projet

1. **Unité des taux RS (`Tiers.rs_defaut_taux`)** : toujours stocker en **décimal** (ex. `0.015` pour `1,5 %`), tout en normalisant à la lecture (`v / 100.0 if v > 0.5 else v`) par compatibilité avec d'anciennes bases.
2. **Arrondis en millimes (TND)** : privilégier `utils_math.flt()` (`Decimal`, `ROUND_HALF_UP`, 3 décimales) et les calculs entiers en millimes pour le XML TEJ (`_compute_tej_operation_millimes`).
3. **Déclarations rectificatives** : tout cumul annuel (État de Résultat, Marge, Déclaration Employeur, CNSS DS, TFP, IRPP/IS, report TVA M-1) doit impérativement filtrer via `utils_fiscal.active_declarations_for_year()` pour éviter tout double comptage.
4. **Salaires strictement hors TEJ** : les codes RS `{1, 2, 3}` (`constants.RS_CODES_SALAIRES_HORS_TEJ`) sont réservés à la Déclaration Mensuelle et à la Déclaration Employeur (Annexe 1) et ne doivent jamais être exportés en XML TEJ ni marqués `Déposé sur TEJ`.
5. **Verrouillage des déclarations** : ne jamais muter silencieusement en base une `DeclarationMensuelle` au statut `VALIDEE` ou `PAYEE`.
6. **Compatibilité PostgreSQL & SQLite** : toute évolution de schéma dans `models.py` doit être accompagnée d'une migration DDL idempotente dans `database_pg.py` (`_migrate_new_columns`).
7. **Multilingue & PDF Arabe** : passer les nouveaux libellés UI par `i18n.tr(...)` et mettre à jour `locales/en.json` et `locales/ar.json`.

---

## 4. Workflow Git & Pull Requests

1. Créez une branche dédiée depuis `main` :
   ```powershell
   git checkout -b fix/ma-correction
   # ou
   git checkout -b feat/ma-fonctionnalite
   ```
2. Ajoutez ou mettez à jour les tests unitaires dans `tests/` pour couvrir votre changement.
3. Vérifiez que la compilation (`py_compile`) et `pytest` passent sans erreur.
4. Ouvrez une **Pull Request** claire décrivant :
   - le problème résolu ou le besoin métier (avec référence légale DGI / CNSS / Code du Travail si applicable) ;
   - les fichiers modifiés et les résultats de tests.

---

## 5. Signaler un bug ou proposer une évolution fiscale

Pas besoin de coder pour contribuer ! Ouvrez une **Issue GitHub** en précisant :
- la version utilisée (visible dans *Aide → À propos*) ;
- le module concerné (*TVA, TEJ, TCL, Paie, CNSS DS, IRPP/IS, Loyers…*) ;
- les étapes de reproduction ou le cas fiscal chiffré attendu (sans données nominatives confidentielles).
