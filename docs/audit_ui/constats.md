# Audit UI/UX — Constats transversaux & Plan de correction (Phase 1)

> Audit réalisé en **lecture seule** (aucun fichier source modifié) à partir de l'inventaire AST des 75 classes d'interface, de l'analyse transversale sur 10 axes et des **52 captures PNG** générées dans `docs/audit_ui/captures/`.

---

## Synthèse par gravité

| Gravité | Nombre | Description |
|---|---:|---|
| **P0 — Bloquant** | **3** | Risques d'altération silencieuse de données, corruption d'affichage arabe (`????`), calculs monétaires en `float` binaire |
| **P1 — Important** | **7** | Glyphes cassés, ambiguïté de boutons, code couleur rouge sur montants normaux, requêtes BDD bloquantes sur le thread UI, perte potentielle de saisie sans avertissement, contrôles métier manquants |
| **P2 — Confort** | **6** | Formatage montants sans `QLocale`/séparateur de milliers, alignement à gauche des spinboxes, mnemoniques `&` rendus en `_`, duplication massive Achat/Vente, ordre de tabulation/focus |
| **P3 — Cosmétique** | **4** | 623 `setStyleSheet` inline dispersés, contraste insuffisant cartes KPI en mode clair et sous-totaux État de Résultat en mode sombre, incohérences mineures de vocabulaire |
| **Total** | **20** | — |

---

## Détail des constats (10 axes d'analyse)

### Axe 1 — Rendu (glyphes, troncatures, DPI, thème)

#### [UI-01] Flèches des `QSpinBox` / `QDoubleSpinBox` invisibles (glyphes cassés)
- **Gravité** : **P1 — Important**
- **Écrans concernés** : Tous les écrans contenant un `QSpinBox` / `QDoubleSpinBox` (`Facture d'achat`, `Facture de vente`, `TVA`, `Taxes Municipales`, `Export TEJ`, `IRPP/IS`, `Paie`, `SocieteDialog`).
- **Preuve** : `theme_qt.py` (règles QSS `QSpinBox::up-button` / `down-button` sans icône SVG ni flèche Fusion conservée) ; visible sur `docs/audit_ui/captures/34_tab_tva.png`, `12_tej_export_tab0.png` et les captures utilisateur en mode clair.
- **Correction proposée** : Fournir des icônes vectorielles/PNG nettes (ou conserver le rendu natif `::up-arrow` / `::down-arrow`) dans la feuille QSS centralisée de `theme_qt.py`, compatibles mode clair et mode sombre.
- **Effort estimé** : S (1–2 h).

#### [UI-02] Caractère `&` interprété en raccourci mnémonique (`_`) dans les titres d'onglets et de groupes
- **Gravité** : **P2 — Confort**
- **Écrans concernés** : `TejExportDialog` (`Factures _Certificats TEJ`, `Référence de dépôt TEJ _Déclarant`, `Configuration _Peuplement`), `TiersCreateDialogQt` (`Paie _IRPP`), `IrppIsAcomptesDialogQt` (`Acomptes _Liquidation`), `EtatResultatDialogQt` (`État de Résultat _Passage Fiscal`).
- **Preuve** : `export_tej.py:1270+`, `tiers_dialogs_qt.py:1780+`, `irpp_is_acomptes_dialog_qt.py:390+`, `etat_resultat_dialog_qt.py:290+` ; visible sur `docs/audit_ui/captures/12_tej_export_tab0.png`, `04_tiers_create_tab3.png`, `09_irpp_is_acomptes_tab0.png`.
- **Correction proposée** : Échapper `&` en `&&` dans les titres `QGroupBox` / `addTab(...)` / `QCheckBox` ou utiliser le séparateur typographique `·` / `/`.
- **Effort estimé** : S (1 h).

#### [UI-03] Espaces vides importants dans l'onglet TVA (`QGridLayout` 3 colonnes) et colonne tronquée sur `TejExportDialog`
- **Gravité** : **P2 — Confort**
- **Écrans concernés** : `TVATabQt`, `TejExportDialog`.
- **Preuve** : `tabs_qt/tva_tab_qt.py` (`34_tab_tva.png` : énorme espace vide entre `Taux`, `Base HT` et `TVA Collectée`) ; `export_tej.py` (`12_tej_export_tab0.png` : dernière colonne du tableau coupée à droite).
- **Correction proposée** : Resserrer les colonnes de la grille TVA (`setColumnStretch(3, 1)` + largeurs homogènes) et configurer `QHeaderView.ResizeToContents` + scroll horizontal propre sur le tableau TEJ.
- **Effort estimé** : S (1–2 h).

---

### Axe 2 — Encodage (textes arabes `????`, décodage)

#### [UI-04] Affichage de noms arabes corrompus en `????` sans détection ni alerte à la lecture
- **Gravité** : **P0 — Bloquant**
- **Écrans concernés** : `AchatFactureDialogQt`, `VenteFactureDialogQt`, `TiersSearchDialogQt`, `FacturesTabQt`, imports externes (Sage / CSV / Excel / TEJ).
- **Preuve** : Capture utilisateur `Facture d'achat (Modification)` affichant `ABDELMALEK MORCHED "???? ???? ????" (IF: 1563139F/A/C/000)`. Les imports texte/CSV/ODBC ne forcent pas systématiquement la détection/décodage `cp1256` / `utf-8-sig` avant insertion, et aucun connecteur Polysoft SQL Server n'est présent dans ce dépôt (les `????` proviennent de données importées en amont avec une mauvaise collation/page de code).
- **Correction proposée** : **Sans jamais réécrire automatiquement la base existante**, (1) ajouter un utilitaire de détection d'encodage (`utf-8-sig` → `cp1256` → `cp1252`) dans les flux d'import lecture seule, et (2) afficher un badge discret d'avertissement sur les fiches contenant `???` pour signaler à l'utilisateur une anomalie d'encodage source (important avant export XML TEJ).
- **Effort estimé** : M (3–4 h).

---

### Axe 3 — Montants (`float` vs `Decimal`, 3 décimales, séparateur de milliers, alignement, `QLocale`)

#### [UI-05] Calculs monétaires en `float` binaire dans 100 % des écrans UI (aucun usage de `Decimal`)
- **Gravité** : **P0 — Bloquant**
- **Écrans concernés** : Tous les écrans de saisie/calcul (`achat_facture_dialog_qt.py`, `vente_facture_dialog_qt.py`, `paie_dialog_qt.py`, `irpp_is_acomptes_dialog_qt.py`, `etat_resultat_dialog_qt.py`, `tabs_qt/tva_tab_qt.py`, `tabs_qt/taxes_municipales_tab_qt.py`, `tabs_qt/retenue_source_tab_qt.py`).
- **Preuve** : Inventaire AST : 3 fichiers seulement importent `Decimal` (`utils_math.py`, `societe_backup_manager.py`, script de démo), **0 classe UI** n'utilise `Decimal`. Les totaux utilisent `round(float_a + float_b, 3)` exposant aux erreurs d'arrondi cumulées sur des liasses de 100+ factures (millime tunisien = 0,001 D).
- **Correction proposée** : Introduire un composant `MoneySpinBox` + utilitaire `to_decimal(val, prec=3)` (`ROUND_HALF_UP`) s'appuyant sur `utils_math.py` pour l'affichage et les sous-totaux UI (sans modifier les formules fiscales ni le schéma BDD en Phase 2 sans accord explicite).
- **Effort estimé** : L (1–2 j, progressif par lot).

#### [UI-06] Absence totale de `QLocale` français : montants sans séparateur de milliers et alignés à gauche
- **Gravité** : **P2 — Confort**
- **Écrans concernés** : Tous les `QDoubleSpinBox` (86 occurrences) et plusieurs labels de totaux.
- **Preuve** : Inventaire AST : **0 occurrence de `QLocale`** dans tout le dépôt. Sur la capture utilisateur `Facture de vente`, les montants s'affichent `12709.612`, `15239.644 D`, `15417.746 D` (sans espace de milliers, point au lieu de virgule FR) et les spinboxes sont alignés à gauche (`Qt.AlignLeft`).
- **Correction proposée** : Créer `MoneySpinBox` configuré avec `QLocale(QLocale.French, QLocale.Tunisia)`, `setGroupSeparatorShown(True)`, `setAlignment(Qt.AlignRight)` et `3` décimales par défaut ; harmoniser le formatage des labels via `format_tnd(val)`.
- **Effort estimé** : M (4–6 h).

---

### Axe 4 — Saisie (molette, validations, tabulation, focus, obligatoires, doublons)

#### [UI-07] Molette de souris non bloquée sur 67+ `QSpinBox` / `QDoubleSpinBox` (risque de modification accidentelle de montants)
- **Gravité** : **P0 — Bloquant**
- **Écrans concernés** : 13 fichiers UI sans aucune protection `wheelEvent`, dont `paie_dialog_qt.py` (10 spinboxes), `contrats_location_dialog_qt.py` (9), `irpp_is_acomptes_dialog_qt.py` (6), `tiers_dialogs_qt.py` (6), `ui_studio_dialog_qt.py` (10), `immobilisations_dialog_qt.py` (3), `settings_qt.py` (3), `tabs_qt/autres_taxes_tab_qt.py` (3), `tabs_qt/taxes_municipales_tab_qt.py` (2), `tabs_qt/tfp_foprolos_tab_qt.py` (2), `charges_diverses_dialog_qt.py` (2), `etat_resultat_dialog_qt.py` (2).
- **Preuve** : Inventaire AST : **86 spinboxes** et **61 combos** recensés contre seulement **19** protections `wheelEvent` (concentrées dans `achat_facture_dialog_qt.py`, `vente_facture_dialog_qt.py`, `import_tej_qt.py`, `retenue_source_tab_qt.py`). Dans les `QScrollArea`, un simple défilement modifie silencieusement un salaire, un CA ou un loyer.
- **Correction proposée** : Installer un filtre d'événement global dans `theme_qt.py` (`QEvent.Type.Wheel` sur tout `QAbstractSpinBox` et `QComboBox` sans focus strict, avec `FocusPolicy.StrongFocus`) afin de sécuriser **100 %** de l'application en une seule passe.
- **Effort estimé** : S (1 h).

#### [UI-08] Focus initial, ordre de tabulation et marqueurs visuels de champs obligatoires hétérogènes
- **Gravité** : **P2 — Confort**
- **Écrans concernés** : `AchatFactureDialogQt`, `VenteFactureDialogQt`, `SocieteDialog`, `TiersCreateDialogQt`, `ContratEditDialogQt`.
- **Preuve** : Absence de `setTabOrder` explicite après les regroupements horizontaux ; sur `LoginDialog` (`01_login.png`) le focus est bon, mais sur les dialogues à onglets le focus tombe souvent sur le premier bouton ou sur l'onglet au lieu du premier champ de saisie. Les champs obligatoires utilisent `*` en texte brut sans style distinctif.
- **Correction proposée** : Définir le focus initial explicite sur le premier champ métier à l'ouverture de chaque dialogue principal et harmoniser l'astérisque obligatoire coloré.
- **Effort estimé** : M (3–4 h).

---

### Axe 5 — Navigation (Précédent/Suivant, modifications non enregistrées, raccourcis, Échap)

#### [UI-09] Modifications non enregistrées non protégées sur la majorité des dialogues d'édition
- **Gravité** : **P1 — Important**
- **Écrans concernés** : 52 des 55 `QDialog` (seuls `AchatFactureDialogQt`, `VenteFactureDialogQt` et `TiersCreateDialogQt` implémentent un suivi `_dirty`). Notamment non protégés : `SocieteDialog`, `ContratEditDialogQt`, `PaieDialogQt`, `IrppIsAcomptesDialogQt`, `EtatResultatDialogQt`, `SettingsDialog`.
- **Preuve** : Inventaire AST : `has_dirty=True` sur seulement **3 classes** sur 75. Appuyer sur `Échap` ou `Annuler` ferme immédiatement `SocieteDialog`, `ContratEditDialogQt` ou `IrppIsAcomptesDialogQt` en perdant toutes les saisies sans confirmation.
- **Correction proposée** : Ajouter un mixin/helper `DirtyTrackingMixin` dans `BaseDialogQt` (écoute `textChanged` / `valueChanged` / `currentIndexChanged`, intercepte `reject()` et `closeEvent()` avec confirmation si modifié).
- **Effort estimé** : M (4–6 h).

#### [UI-10] Barre de navigation `Précédent / Suivant` dupliquée et raccourcis clavier non standardisés
- **Gravité** : **P2 — Confort**
- **Écrans concernés** : `AchatFactureDialogQt`, `VenteFactureDialogQt`, `TiersCreateDialogQt`.
- **Preuve** : Implémentation manuelle quasi identique dans 3 fichiers ; absence de raccourcis homogènes (`Ctrl+S` pour enregistrer, `Alt+Gauche` / `Alt+Droite` pour Précédent/Suivant) sur l'ensemble des formulaires.
- **Correction proposée** : Extraire un composant `RecordNavigationBar` réutilisable avec raccourcis `Alt+Left` / `Alt+Right` et gestion automatique de l'état `dirty` avant changement d'enregistrement.
- **Effort estimé** : M (3–4 h).

---

### Axe 6 — Libellés (boutons ambigus/en double, vocabulaire)

#### [UI-11] Deux boutons « ✏️ Modifier » simultanés et ambigus sur les factures d'achat et de vente
- **Gravité** : **P1 — Important**
- **Écrans concernés** : `AchatFactureDialogQt`, `VenteFactureDialogQt` (en mode modification).
- **Preuve** :
  - `achat_facture_dialog_qt.py:236` (`self._btn_edit_fourn = QPushButton("✏️ Modifier")`) et `:570` (`btn_label = "✏️ Modifier"`).
  - `vente_facture_dialog_qt.py:255` (`self._btn_edit_client = QPushButton("✏️ Modifier")`) et `:184` (`btn_label = "✏️ Modifier"`).
  - Visible directement sur les 2 captures utilisateur : un bouton orange `✏️ Modifier` (fiche tiers) et un bouton bleu `✏️ Modifier` (enregistrer la facture).
- **Correction proposée** : Renommer le bouton principal de validation en **`💾 Enregistrer`** (en mode modification) / **`➕ Créer la facture`** (en création), et les boutons tiers en **`✏️ Fiche tiers`** (ou `✏️ Modifier tiers`).
- **Effort estimé** : S (30 min).

#### [UI-12] Autres doublons de libellés et incohérences de vocabulaire
- **Gravité** : **P3 — Cosmétique**
- **Écrans concernés** : `FacturesTabQt` (`tabs_qt/factures_tab_qt.py:1536`, deux paires `Filtrer`/`Effacer`), `IrppIsAcomptesDialogQt` (`irpp_is_acomptes_dialog_qt.py:328`, deux boutons `Importer Résultat Comptable`), `ContratEditDialogQt` (`contrats_location_dialog_qt.py:356`), `LoginDialog` (`login_users_qt.py:100`).
- **Preuve** : Inventaire AST (`duplicate_btn_screens`). Également : alternance entre `D` et `DT` (`1000.000 DT` dans TEJ vs `0.000 D` ailleurs), `Enregistrer` vs `Sauvegarder TCL` vs `Modifier`.
- **Correction proposée** : Standardiser le vocabulaire (`💾 Enregistrer`, `Annuler`, `Fermer`, devise uniforme `DT` ou `D`).
- **Effort estimé** : S (1–2 h).

---

### Axe 7 — Couleurs (rouge sur valeurs normales, couleurs en dur, contraste)

#### [UI-13] Couleur rouge (`danger`/`error`) utilisée pour des montants normaux (Total TTC, TVA, Timbre, FODEC, TCL)
- **Gravité** : **P1 — Important**
- **Écrans concernés** : `AchatFactureDialogQt`, `VenteFactureDialogQt`, `TVATabQt`, `TaxesMunicipalesTabQt`, `FacturesTabQt`, `DashboardAnnuelDialogQt`.
- **Preuve** :
  - `achat_facture_dialog_qt.py:522` : `self._total_ttc_lbl = self._make_result_label(big=True, danger=True)` → `392.000 D` en rouge !
  - `vente_facture_dialog_qt.py:133` : `self._tot_ttc_lbl = self._result_lbl(big=True, danger=True)` → `15417.746 D` en rouge !
  - `tabs_qt/factures_tab_qt.py:2066, 2069` : `COLORS['error']` sur total Timbre et FODEC.
  - `tabs_qt/tva_tab_qt.py` (`34_tab_tva.png`) et `tabs_qt/taxes_municipales_tab_qt.py` (`37_tab_municipales.png`) : `Total : 0.000 D` / `TCL À PAYER : 0.000 D` en rouge.
  - `dashboard_annuel_dialog_qt.py:329` : carte TVA Nette en rouge `#B91C1C`.
- **Correction proposée** : Réserver le rouge exclusivement aux erreurs, anomalies, déficits ou retards. Utiliser la couleur primaire (`COLORS['primary']` / `COLORS['text_primary']` en gras) pour les totaux normaux (TTC, TVA, TCL).
- **Effort estimé** : S (1–2 h).

#### [UI-14] Contraste insuffisant : cartes KPI sans bordure en mode clair (`RecapTabQt`) et sous-totaux blancs sur fond bleu pâle en mode sombre (`EtatResultatDialogQt`)
- **Gravité** : **P3 — Cosmétique**
- **Écrans concernés** : `RecapTabQt`, `EtatResultatDialogQt`.
- **Preuve** :
  - `docs/audit_ui/captures/38_tab_recap.png` : les 12 cartes KPI en haut se fondent dans le fond blanc en mode clair (bordure quasi invisible).
  - Capture sombre `EtatResultatDialogQt` : les lignes `MARGE BRUTE COMPTABLE`, `RÉSULTAT D'EXPLOITATION`, `RÉSULTAT COMPTABLE AVANT IMPÔT` ont une police blanche sur fond `#EFF6FF` (illisible en mode sombre).
- **Correction proposée** : Utiliser les tokens dynamiques `COLORS['surface']`, `COLORS['border']` et `COLORS['primary_50']` (au lieu de `#EFF6FF` en dur) pour les sous-totaux et les cartes KPI.
- **Effort estimé** : S (1–2 h).

#### [UI-15] 623 appels `setStyleSheet(...)` inline dispersés avec couleurs en dur
- **Gravité** : **P3 — Cosmétique**
- **Écrans concernés** : L'ensemble du dépôt (top : `app_qt.py` 40, `irpp_is_acomptes_dialog_qt.py` 25, `export_tej.py` 24, `factures_tab_qt.py` 24, `ui_studio_dialog_qt.py` 22, `achat_facture_dialog_qt.py` 18, `tiers_dialogs_qt.py` 17).
- **Preuve** : Inventaire AST : **623** `setStyleSheet` inline, **0** fichier `.qss`. Rend le basculement clair/sombre fragile et crée des incohérences de padding/rayons/couleurs.
- **Correction proposée** : Centraliser des classes QSS (`property("variant", "primary" | "danger" | "badge-info" | "kpi-card")`) dans `theme_qt.py` et supprimer progressivement les styles inline.
- **Effort estimé** : L (2–3 j, étalé sur les lots).

---

### Axe 8 — Contrôles métier visibles

#### [UI-16] Absence de badges de contrôle métier visibles en temps réel sur les écrans Factures
- **Gravité** : **P1 — Important**
- **Écrans concernés** : `AchatFactureDialogQt`, `VenteFactureDialogQt`.
- **Preuve** :
  - Sur la capture utilisateur `Facture de vente (Modification)` : `CLIENT PASSAGER (CHORFECH)` avec `Vente 0% / Exonéré = 12709.612 D` — aucun avertissement visuel ne signale qu'une vente exonérée/suspension sur un client passager sans attestation/IF mérite vérification !
  - Sur `Facture d'achat (Modification)` : `N° Facture = 08/10/2026` (identique à la date !) et `Timbre = 0.000 D` sur une facture normale locale sans aucune alerte non bloquante.
  - Absence d'indicateur visuel si la date de facture sort du mois/année de la déclaration courante (hors case `N-1`), ou si la cohérence `HT + TVA + FODEC + Timbre == TTC` diverge.
- **Correction proposée** : Créer un composant `ControlBadge` affichant des alertes non bloquantes en temps réel (date hors période, timbre = 0 sur facture locale normale, vente exonérée sur client passager sans MF, fournisseur assujetti RS ≥ 1 000 DT TTC, encodage `???`).
- **Effort estimé** : M (4–6 h).

---

### Axe 9 — Performance (thread UI, chargements bloquants, recalculs)

#### [UI-17] Requêtes SQL exécutées directement sur le thread UI dans 42 écrans sans indicateur de chargement
- **Gravité** : **P1 — Important**
- **Écrans concernés** : `FacturesTabQt`, `RecapTabQt`, `TejExportDialog`, `PaieDialogQt`, `DashboardAnnuelDialogQt`, `EtatResultatDialogQt`, `IrppIsAcomptesDialogQt`, `TiersSearchDialogQt`, `RetenueSourceTabQt`.
- **Preuve** : Inventaire AST : sur **42 classes UI** qui interrogent la base (`session.query` / `get_session`), seulement **2 modules** (`performance_qt.py`, `startup_fix_qt.py`) utilisent `QThread` / `QRunnable`. Aucun spinner ni curseur d'attente (`QApplication.setOverrideCursor(Qt.WaitCursor)`) lors du chargement de périodes chargées ou de la génération TEJ/Dashboard annuel.
- **Correction proposée** : (1) À court terme, encapsuler les chargements lourds (`DashboardAnnuel`, `RecapTab`, `TejExport`, `FacturesTab`) avec un indicateur d'attente + debounce sur les champs de recherche (`QTimer` 250 ms) ; (2) à moyen terme, déporter les agrégations annuelles dans un `QRunnable` via `performance_qt.py`.
- **Effort estimé** : M à L (1 j).

#### [UI-18] Recalculs complets en cascade à chaque frappe/changement de spinbox
- **Gravité** : **P2 — Confort**
- **Écrans concernés** : `AchatFactureDialogQt`, `VenteFactureDialogQt`, `TaxesMunicipalesTabQt`, `IrppIsAcomptesDialogQt`.
- **Preuve** : Chaque `valueChanged` déclenche immédiatement `_recalc()` (et parfois `_auto_save_tcl()` avec ouverture de session BDD dans `taxes_municipales_tab_qt.py` !).
- **Correction proposée** : Débouncer les sauvegardes automatiques (300 ms) et grouper les mises à jour de chargement via `blockSignals(True)` systématique.
- **Effort estimé** : S (2 h).

---

### Axe 10 — Code dupliqué

#### [UI-19] Forte duplication structurelle entre `AchatFactureDialogQt` (1 717 lignes) et `VenteFactureDialogQt` (1 241 lignes)
- **Gravité** : **P2 — Confort**
- **Écrans concernés** : `achat_facture_dialog_qt.py`, `vente_facture_dialog_qt.py`.
- **Preuve** : Les deux fichiers totalisent **2 958 lignes** et dupliquent quasi à l'identique : le sélecteur Tiers + autocomplétion + 3 boutons (`Rechercher`/`Modifier`/`Créer`), la ligne `Ordre + Rattacher à la marge N-1 + %`, l'onglet `💳 Règlement` complet, la barre `Totaux`, la barre de navigation `Précédent / Suivant` et le suivi `_dirty`.
- **Correction proposée** : Extraire les sous-composants communs (`TiersPickerWidget`, `RecordNavigationBar`, `ReglementTabWidget`, `TotalsBarWidget`) dans un module `ui_components_qt.py` (voir `composants_communs.md`), sans casser les comportements spécifiques achat/vente.
- **Effort estimé** : L (1,5–2 j).

#### [UI-20] Style et logique de tableaux / dialogues de recherche dupliqués
- **Gravité** : **P3 — Cosmétique**
- **Écrans concernés** : `TiersSearchDialogQt`, `BeneficiairesSearchDialog`, `_SelectFactureDialog`, `_SelectCertificatDialog`, `FacturesSansTiersDialogQt`.
- **Preuve** : Chaque dialogue recrée manuellement sa barre de recherche, sa configuration `QTableWidget` et ses boutons `Fermer`/`Sélectionner` avec des styles légèrement différents.
- **Correction proposée** : Harmoniser via des helpers dans `ui_components_qt.py` et la feuille QSS centralisée.
- **Effort estimé** : M (4 h).

---

## Plan de correction ordonné en lots (Phase 2 — en attente de validation)

| Lot | Périmètre | Constats traités | Risque de régression | Effort |
|---|---|---|---|---|
| **Lot 1 — Sécurité saisie & Rendu critique** | Filtre global anti-molette sur tous les SpinBox/ComboBox ; correction des flèches de SpinBox dans `theme_qt.py` ; échappement `&` → `&&` ; suppression du rouge sur les totaux normaux ; renommage des boutons `Modifier` ambigus | UI-01, UI-02, UI-07, UI-11, UI-13 | **Faible** (CSS + filtres + libellés, aucune logique métier touchée) | 0,5 j |
| **Lot 2 — Composants Montants & Formatage FR (`QLocale`)** | Création de `MoneySpinBox` (3 décimales, séparateur de milliers FR, alignement à droite, `Decimal` interne) + `format_tnd()`, déploiement sur Factures Achat/Vente, TVA, Taxes Municipales | UI-05, UI-06 | **Moyen** (attention au parsing/sérialisation virgule vs point dans les tests existants) | 1 j |
| **Lot 3 — Protection des saisies & Navigation** | `DirtyTrackingMixin` dans `BaseDialogQt` (confirmation sur `Annuler`/`Échap`) + `RecordNavigationBar` (`Alt+←/→`, `Ctrl+S`) + focus initial | UI-08, UI-09, UI-10 | **Faible à Moyen** (bien gérer `blockSignals` au chargement pour éviter de faux positifs `dirty`) | 1 j |
| **Lot 4 — Contrôles métier visibles & Détection encodage** | `ControlBadge` temps réel sur Factures Achat/Vente (date hors période, timbre=0, exonéré sur passager, alerte encodage `???`) + utilitaire de décodage lecture seule à l'import | UI-04, UI-16 | **Faible** (alertes purement visuelles non bloquantes, aucune écriture en base) | 0,5–1 j |
| **Lot 5 — Contraste, Thème unifié & Finition écrans** | Correction contraste `RecapTabQt` (mode clair) et `EtatResultatDialogQt` (mode sombre), resserrage grille `TVATabQt`, harmonisation vocabulaire et premières classes QSS centralisées | UI-03, UI-12, UI-14, UI-15 | **Faible** (visuel uniquement, vérifiable par `tools/capture_ui.py` en clair + sombre) | 1 j |
| **Lot 6 — Factorisation Achat/Vente & Performance UI** | Extraction `TiersPickerWidget` / `ReglementTabWidget` / `TotalsBarWidget`, debounce recherche & auto-save, indicateur d'attente sur chargements lourds | UI-17, UI-18, UI-19, UI-20 | **Moyen** (refactoring structurel → nécessite la suite pytest complète + tests manuels) | 1,5–2 j |
