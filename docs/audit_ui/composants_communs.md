# Composants UI communs recommandés — Phase 1

Ce document décrit les composants réutilisables à introduire dans un nouveau module `ui_components_qt.py` (et dans `theme_qt.py`) lors de la Phase 2 pour supprimer la duplication, fiabiliser la saisie monétaire et unifier l'expérience utilisateur sur les 75 écrans.

---

## 1. `MoneySpinBox` & `format_tnd()` (Champ montant tunisien)

### Objectif
Remplacer les configurations répétées de `QDoubleSpinBox` (86 occurrences) et corriger les constats **UI-05**, **UI-06**, **UI-07**.

### Spécification
- Hérite de `QDoubleSpinBox`.
- **Locale** : `QLocale(QLocale.Language.French, QLocale.Country.Tunisia)` + `setGroupSeparatorShown(True)` (ex. `15 417,746`).
- **Décimales** : `3` par défaut (paramétrable : `2` pour les taux `%`, `0` pour les entiers).
- **Alignement** : `Qt.AlignmentFlag.AlignRight` systématique.
- **Sécurité molette** : `setFocusPolicy(Qt.FocusPolicy.StrongFocus)` et `wheelEvent` ignoré si le widget n'a pas le focus actif.
- **Précision** : méthode `decimal_value() -> Decimal` utilisant `Decimal(str(self.value())).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)` et `set_decimal_value(val: Decimal | float)`.
- **Largeur** : compacte par défaut (`145–165 px` pour les montants, `95–115 px` pour les taux).

```python
# Exemple d'API cible (Phase 2)
spin = MoneySpinBox(decimals=3, suffix=" DT", max_val=999_999_999)
montant: Decimal = spin.decimal_value()
```

---

## 2. `RecordNavigationBar` (Barre de navigation d'enregistrement)

### Objectif
Factoriser la navigation `◀ Précédent | 4 / 48 | Suivant ▶` dupliquée entre `AchatFactureDialogQt`, `VenteFactureDialogQt` et `TiersCreateDialogQt` (**UI-09**, **UI-10**).

### Spécification
- Signaux : `previousRequested()`, `nextRequested()`.
- Affichage central : `4 / 48` (avec désactivation automatique aux bornes).
- Raccourcis clavier intégrés : `Alt+Left` (Précédent), `Alt+Right` (Suivant).
- Hook optionnel `can_navigate_callback` : vérifie `_dirty` et propose « Enregistrer / Ignorer / Annuler » avant de quitter l'enregistrement courant.

---

## 3. `ControlBadge` & `ControlBadgeBar` (Badges de contrôle métier temps réel)

### Objectif
Afficher des contrôles métier lisibles, cohérents et non bloquants sur les écrans de saisie (**UI-04**, **UI-16**).

### Spécification
- Variantes sémantiques :
  - `info` (bleu) : ex. `ℹ️ Fournisseur assujetti RS : 1,5 % (Case 32)`.
  - `warning` (ambre) : ex. `⚠️ Date hors période (03/2026)`, `⚠️ Timbre = 0,000 DT sur facture locale`, `⚠️ Vente exonérée sur client passager sans MF`, `⚠️ Caractères « ??? » détectés (encodage source)`.
  - `error` (rouge) : ex. `⛔ Écart HT + TVA + Timbre ≠ TTC`, `⛔ Doublon de N° facture détecté`.
  - `success` (vert) : ex. `✅ Contrôles OK`.
- Rendu en pilule compacte sur **une seule ligne** (plus de wrapping sur 3 lignes étroites), avec tooltip détaillé.

---

## 4. `TiersPickerWidget` (Sélecteur Tiers unifié)

### Objectif
Factoriser le bloc « Champ Tiers + autocomplétion + boutons `🔍 Rechercher` / `✏️ Fiche tiers` / `➕ Nouveau` » dupliqué entre `AchatFactureDialogQt` et `VenteFactureDialogQt` (**UI-11**, **UI-19**).

### Spécification
- Paramétrable par `TypeTiers` (`FOURNISSEUR`, `CLIENT`, `BAILLEUR`).
- Boutons aux libellés non ambigus (`🔍 Rechercher`, `✏️ Fiche tiers`, `➕ Nouveau`) pour éviter le doublon avec le bouton principal `💾 Enregistrer` du dialogue.
- Émet `tiersSelected(tiers)` et gère automatiquement la détection `???` sur le nom du tiers sélectionné.

---

## 5. `DirtyTrackingMixin` (Protection contre la perte de saisie)

### Objectif
Protéger tous les `QDialog` d'édition contre la fermeture accidentelle par `Échap`, `Annuler` ou croix `✕` (**UI-09**).

### Spécification
- Intégré à `BaseDialogQt` (ou mixin léger).
- `bind_dirty_tracking(root)` connecte automatiquement tous les `QLineEdit`, `QAbstractSpinBox`, `QComboBox`, `QCheckBox`, `QTextEdit`, `QDateEdit`.
- `mark_clean()` appelé après chargement des données ; intercepte `reject()` et `closeEvent()` avec dialogue de confirmation clair si `is_dirty`.

---

## 6. Feuille QSS centralisée à variantes (dans `theme_qt.py`)

### Objectif
Réduire progressivement les **623 appels `setStyleSheet(...)` inline** (**UI-01**, **UI-13**, **UI-14**, **UI-15**) et garantir une cohérence parfaite entre les modes Clair et Sombre.

### Spécification
- **Flèches `QSpinBox` / `QComboBox`** : styles `::up-arrow`, `::down-arrow`, `::drop-down` garantis visibles en mode clair et sombre (icônes SVG embarquées ou rendu natif Fusion préservé).
- **Propriétés QSS déclaratives** (`widget.setProperty("variant", ...)`):
  - Boutons : `primary`, `success`, `warning`, `danger`, `secondary`, `ghost`.
  - Labels totaux : `total-primary` (gras, couleur primaire/texte — jamais rouge pour un montant normal), `total-muted`, `total-danger` (réservé aux déficits/erreurs).
  - Cartes & bandeaux : `kpi-card` (bordure contrastée en mode clair ET sombre), `subtotal-row` (adaptée aux deux thèmes).
- Remplacement progressif par lot, sans casser les widgets existants qui conservent leur style tant qu'ils ne sont pas migrés.
