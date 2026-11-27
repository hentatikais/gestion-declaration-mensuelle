# 📖 Guide d'Utilisation Complet & Manuel de Référence — GestionDéclarations v0.9 (Édition Qt)

> **Public cible :** Comptables, responsables financiers, cabinets d'expertise comptable et gérants d'entreprises en Tunisie.  
> **Périmètre :** Déclarations mensuelles DGI (TVA, Retenues à la source, TFP, FOPROLOS, TCL, Droit de consommation, Autres taxes CA, Timbre fiscal), Facturation Achats/Ventes, Règlements, Contrats de location, Plateforme TEJ (XML / Import / Rapprochement), Fichier Tiers, Pilotage annuel et Exports comptables.

---

## 📑 Sommaire Détaillé

1. [Installation, Démarrage & Architecture des Données](#1-installation-démarrage--architecture-des-données)
2. [Interface, Navigation, Thèmes & Multilingue (FR / AR / EN)](#2-interface-navigation-thèmes--multilingue-fr--ar--en)
3. [Gestion des Utilisateurs, Droits & Sécurité](#3-gestion-des-utilisateurs-droits--sécurité)
4. [Gestion des Sociétés, Notes & Sauvegarde/Restauration (`.gdbackup`)](#4-gestion-des-sociétés-notes--sauvegarderestauration-gdbackup)
5. [Cycle de Vie d'une Déclaration & Préparation du Mois Suivant](#5-cycle-de-vie-dune-déclaration--préparation-du-mois-suivant)
6. [Gestion des Factures (Achats, Ventes, Avoirs, N-1 & Règlements avec RS)](#6-gestion-des-factures-achats-ventes-avoirs-n-1--règlements-avec-rs)
7. [Fichier Tiers : Fiche Complète, Tri, Export, MAJ TEJ, Doublons & Renumérotation](#7-fichier-tiers--fiche-complète-tri-export-maj-tej-doublons--renumérotation)
8. [Contrats de Location & Historique des Augmentations de Loyer](#8-contrats-de-location--historique-des-augmentations-de-loyer)
9. [Module TEJ (Export XML DGI, Import, Tableau de Bord & Rapprochement)](#9-module-tej-export-xml-import-tableau-de-bord--rapprochement)
10. [Rubriques Fiscales & Formules de Calcul Détaillées](#10-rubriques-fiscales--formules-de-calcul-détaillées)
11. [Récapitulatif, Marge Brute / Nette & Comparaison N vs N-1](#11-récapitulatif-marge-brute--nette--comparaison-n-vs-n-1)
12. [Outils de Pilotage : Tableau de Bord Annuel, Échéances Fiscales & Recherche Globale](#12-outils-de-pilotage--tableau-de-bord-annuel-échéances-fiscales--recherche-globale)
13. [Exports Comptables (Sage 100, CSV, Excel) & Impressions PDF Officielles](#13-exports-comptables-sage-100-csv-excel--impressions-pdf-officielles)
14. [Workflow Mensuel Type (Check-list Comptable)](#14-workflow-mensuel-type-check-list-comptable)
15. [Raccourcis Clavier & Paramètres](#15-raccourcis-clavier--paramètres)
16. [FAQ & Dépannage Avancé](#16-faq--dépannage-avancé)

---

## 1. Installation, Démarrage & Architecture des Données

### 1.1 Modes de fonctionnement de la base de données
L'application supporte deux moteurs de base de données de façon transparente :
* **PostgreSQL embarqué (`pgserver`)** *(recommandé en production / multi-postes)* : démarre automatiquement avec l'application ; les données sont stockées dans `%APPDATA%\GestionDeclarations\pgdata`.
* **SQLite local** *(mode léger monoposte / tests)* : fichier `.db` autonome sans serveur.

### 1.2 Migrations automatiques
À chaque démarrage, `DatabaseManager.create_tables()` vérifie automatiquement la structure de la base et applique les migrations DDL manquantes (ajout des nouvelles colonnes comme `is_facture_n1`, `notes`, `montant_paye`, `date_echeance`, etc.) **sans aucune perte de données**.

### 1.3 Emplacement des fichiers système
| Élément | Emplacement Windows |
|---|---|
| Données PostgreSQL | `%APPDATA%\GestionDeclarations\pgdata` |
| Préférences (thème, langue, options) | `%APPDATA%\GestionDeclarations\app_state.json` |
| Journaux d'erreurs (Logs) | Menu *Outils → Ouvrir dossier logs* |
| Modèles PDF officiels DGI | `<dossier_app>\templates\` (`declaration_mensuelle_arabe.pdf`, `DEC_EMPL_2022.pdf`) |
| Dictionnaires de langues | `<dossier_app>\locales\` (`ar.json`, `en.json`) |

---

## 2. Interface, Navigation, Thèmes & Multilingue (FR / AR / EN)

### 2.1 Découpage de la fenêtre principale
1. **Barre de menus supérieure** : *Fichier*, *Déclaration*, *Bénéficiaires*, *📁 Tiers*, *Paramètres*, *Utilisateurs*, *Outils*, *Aide*.
2. **Barre latérale gauche (repliable)** : accès direct aux 10 modules (*Sociétés*, *Contrats Location*, *Retenues*, *TFP / FOPROLOS*, *Droit Conso.*, *TVA*, *Autres taxes CA*, *Factures*, *Taxes Munic.*, *Récapitulatif*). Seules les taxes activées sur la déclaration courante s'affichent.
3. **Bandeau d'en-tête** : affiche le nom de la société active, la période (`MM/AAAA`), les boutons **◀ / ▶** (mois précédent / suivant) et le bouton **🌙 / ☀️** (bascule thème sombre / clair).
4. **Barre d'état inférieure** : affiche le **statut** de la déclaration, le **Net à payer total (D)** recalculé en direct, et le moteur DB actif.

### 2.2 Changement de langue (Français / العربية / English)
1. Ouvrez **Paramètres → 🌐 Langue / اللغة / Language**.
2. Choisissez :
   * **🇫🇷 Français** *(gauche à droite — LTR)*
   * **🇹🇳 العربية** *(droite à gauche — **RTL automatique** sur menus, formulaires et tableaux)*
   * **🇬🇧 English** *(gauche à droite — LTR)*
3. Les menus et la barre latérale se mettent à jour immédiatement ; redémarrez l'application pour actualiser les onglets déjà ouverts. La langue choisie est mémorisée dans `app_state.json`.

---

## 3. Gestion des Utilisateurs, Droits & Sécurité

### 3.1 Première connexion
Au premier lancement sur une base vierge, un compte `admin` est créé avec un mot de passe aléatoire (changement obligatoire à la 1re connexion).

### 3.2 Profils et protections
| Profil | Consultation | Saisie / Modification | Validation / Paiement | Gestion Utilisateurs |
|---|:---:|:---:|:---:|:---:|
| **Administrateur** | ✅ | ✅ | ✅ | ✅ |
| **Utilisateur** | ✅ | ✅ | ✅ | ❌ |
| **Invité (Lecture seule)** | ✅ | ❌ | ❌ | ❌ |

* **Verrouillage anti brute-force** : après plusieurs tentatives de connexion erronées, le compte est temporairement verrouillé.
* **Mode Invité** : une bannière orange permanente rappelle le mode lecture seule ; tous les boutons d'écriture sont neutralisés.

---

## 4. Gestion des Sociétés, Notes & Sauvegarde/Restauration (`.gdbackup`)

### 4.1 Création et paramétrage d'une société
1. Ouvrez l'onglet **🏢 Sociétés** puis cliquez sur **➕ Nouvelle société**.
2. Remplissez les champs clés :
   * **Nature du dossier** : **🏢 Personne Morale (PM)** ou **👤 Personne Physique (PP)** + option **🌐 Télédéclaration** (détermine automatiquement le délai légal des échéances : **20** du mois suivant en télédéclaration PM, **28** en dépôt papier PM, **15** pour PP).
   * **Raison sociale**, **Matricule Fiscal** (`1234567A/A/M/000`), **Code TVA**, **Code catégorie**, **Registre de commerce**.
   * **Type d'activité** : *Industrie* (TFP `1%` + FODEC `1%` sur ventes) ou *Commerce / Services* (TFP `2%`, sans FODEC).
   * **Coordonnées** : adresse, ville, téléphone, email.

### 4.2 Notes libres sur chaque déclaration
* Dans le tableau **Déclarations** de l'onglet Sociétés, une colonne **📝** signale les déclarations comportant une note (survolez l'icône pour lire le texte en infobulle).
* Cliquez sur une déclaration puis sur le bouton **📝 Notes** pour saisir ou modifier vos observations internes (ex. *« Crédit TVA vérifié, attestation exonération N°124 »*).

### 4.3 Sauvegarde intégrale et transfert multi-postes (`.gdbackup`)
* **Exporter une société** : *Paramètres → Sauvegarder société* (ou bouton Exporter). Le fichier `.gdbackup` inclut : la société, toutes ses déclarations, toutes ses taxes, toutes ses factures d'achat et de vente, ses retenues détaillées, ses contrats de location, son historique d'augmentations et ses tiers associés.
* **Restaurer une société** : *Paramètres → Restaurer société*.
  * Si la société n'existe pas encore : restauration directe complète.
  * Si le matricule fiscal existe déjà : 3 choix sécurisés — **Remplacer** (purge propre en cascade + réimport), **Créer une copie** (nouveau MF et nom suffixé `(Copie)`), ou **Annuler**.

---

## 5. Cycle de Vie d'une Déclaration & Préparation du Mois Suivant

### 5.1 Les 4 statuts d'une déclaration
```
[BROUILLON] ──(Valider)──► [VALIDEE] ──(Enregistrer paiement)──► [PAYEE]
                                │
                      (Créer rectificative)
                                ▼
                         [RECTIFICATIVE]
```
* **BROUILLON** : saisie et import libres.
* **VALIDEE** : verrouille la déclaration contre toute modification accidentelle.
* **PAYEE** : enregistre la date de paiement, le montant payé, le mode, la banque et la référence quittance.
* **RECTIFICATIVE** : *Déclaration → Créer rectificative* crée un dépôt rectificatif lié à la déclaration initiale tout en conservant l'historique.

### 5.2 Préparer le mois suivant en 1 clic
* Menu **Déclaration → ⏭️ Préparer mois suivant…** :
  1. Calcule automatiquement le mois suivant (ex. `12/2025` → `01/2026`).
  2. Vérifie s'il existe déjà (si oui, ouvre simplement la déclaration existante).
  3. Crée la nouvelle déclaration en reprenant `tax_selection`, `code_acte` et `numero_etablissement_secondaire`.
  4. **Reporte automatiquement le crédit de TVA** du mois courant dans `Report mois précédent`.
  5. **Synchronise les retenues loyers** depuis les contrats de location actifs pour le nouveau mois.
  6. Ouvre directement la nouvelle déclaration.

---

## 6. Gestion des Factures (Achats, Ventes, Avoirs, N-1 & Règlements avec RS)

### 6.1 Navigation et filtres avancés
Dans l'onglet **🧾 Factures** (sous-onglets *Achats*, *Ventes*, *Timbre fiscal*, *FODEC*) :
* **Double-clic** sur une ligne : ouvre la fiche facture (avec boutons **◀ Précédent / Suivant ▶** pour parcourir toute la liste sans fermer la fenêtre).
* **Filtres combinables** : recherche texte (insensible aux accents/casse), plage de **Dates**, plage de **Montants TTC**.
* **Tri multi-colonnes** :
  * *Clic sur un en-tête* : tri simple croissant/décroissant.
  * *Shift + Clic* : ajoute un 2e/3e critère de tri cumulé (`▲¹`, `▼²`).
  * *Ctrl + Clic* : revient au tri d'origine (colonne Ordre).

### 6.2 Factures d'Achat
Chaque fenêtre *Facture d'achat* comporte **3 onglets** :
1. **Général** :
   * Fournisseur (auto-complétion, boutons *Rechercher*, *Modifier*, *Créer* + bandeau bleu rappelant si le fournisseur est assujetti RS et son taux/code DGI).
   * N° Facture, Date, Type d'achat (*Autres achats locaux*, *Équipements locaux*, *Importations*…), Type facture (*Facture normale* / *Facture d'avoir*), Timbre fiscal.
   * **Exercice — 📅 Rattacher à la marge N-1 (exercice précédent)** : à cocher pour une facture datant de l'année N-1 mais déclarée dans l'année N. Elle est alors exclue de la marge brute de l'exercice N.
2. **Taux** :
   * Bases HT par taux (`0%` Exonéré / Suspension / Non assujetti, `7%`, `13%`, `19%`), cases **TVA non déductible** par taux, et calculatrice intégrée sur chaque champ.
3. **💳 Règlement (avec prise en compte de la RS)** :
   * Affiche automatiquement :
     * **Retenue à la source** : montant exact du certificat `RetenueDetail` lié en base (priorité 1 — avec **quote-part proportionnelle automatique** lorsqu'un certificat RS groupé couvre plusieurs factures), ou estimation selon le taux RS de la fiche fournisseur (priorité 2 : applicable si TTC ≥ 1 000 DT pour taux < 5%, ou dès le 1er dinar pour honoraires/loyers ≥ 5%).
     * Case optionnelle **« Déduire la RS même si le montant TTC est inférieur à 1 000 DT »** (ex. paiements regroupés ou honoraires) et bouton **« 📤 Reporter dans la déclaration »** pour créer et lier directement le certificat `RetenueDetail` dans l'onglet Retenues.
     * **Net à payer (TTC − RS)** en vert gras.
   * Exemple chiffré :
     > Facture d'achat TTC = `1 191.000 D` | RS (1%) = `11.910 D`  
     > **Net à payer au fournisseur = `1 179.090 D`**
   * Cocher **« Facture entièrement réglée »** pré-remplit automatiquement `Montant payé = 1 179.090 D` (le net après RS) et active la date de paiement à aujourd'hui.
   * Champs complémentaires : *Mode de paiement* (`Virement`, `Chèque`, `Espèces`, `Traite`, `Carte`), *Date d'échéance*, *Date de paiement*.

### 6.3 Factures de Vente
Comporte également **3 onglets** (*Général*, *Taux TVA*, *💳 Règlement*) :
* Taux TVA disponibles : `7%`, `13%`, `19%`, ainsi que les taux majorés `7.5%`, `15%`, `22.5%`.
* **Sociétés industrielles (FODEC 1%)** :
  $$\text{FODEC} = \text{Base HT} \times 1\% \quad;\quad \text{TVA} = (\text{Base HT} + \text{FODEC}) \times \text{Taux TVA}$$
* **Ventes spéciales** (*Export*, *Vente à quai*, *En suspension*) : la base HT et la TVA théorique sont isolées pour les états complémentaires sans être ajoutées à la TVA collectée.
* **Factures d'avoir** : automatiquement soustraites du CA, de la TVA collectée et de la marge.

---

## 7. Fichier Tiers : Fiche Complète, Tri, Export, MAJ TEJ, Doublons & Renumérotation

Accessible via le menu unifié **📁 Tiers & Bénéficiaires → Tous les tiers (`Ctrl+T`)** (regroupant *Fournisseurs*, *Clients*, *Salariés*, *🔍 Recherche bénéficiaires RS*, *Fiches/États PDF* et *📋 Déclaration Employeur*). Les salariés créés dans le module **💼 Paie** sont automatiquement créés et synchronisés dans **Tiers → Salariés**.

### 7.1 Recherche, filtres et tri
* Recherche en direct par **Nom**, **CIN** ou **Matricule Fiscal**.
* Filtres par **Type de tiers** et par **Dossier société** (avec option *Inclure tiers globaux*).
* **Tri cliquable sur toutes les colonnes** (`ID` numérique, `Nom`, `Type`, `Dossier(s)`, `Compte`, `CIN`, `IF`, `Tél.`, `Taux RS` numérique).

### 7.2 Création / Modification d'un tiers
* **Personne Physique (PP)** :
  * **CIN sur 8 chiffres** : n'accepte que des chiffres et **complète automatiquement à gauche par des `0`** dès la sortie du champ ou à l'enregistrement (ex. `28675` → `00028675`, `1234567` → `01234567`).
  * **Date de naissance** : placée **sur la même ligne que le CIN** (obligatoire pour les certificats TEJ sur CIN).
* **Personne Morale (PM)** :
  * Matricule Fiscal structuré : `7 chiffres` + **Clé (calcul automatique Modulo 23)** + `Code TVA` (`A, B, D, N, P`) + `Catégorie` (`M, P, C…`) + `Établissement` (`000`).
* **Paramètres fiscaux par défaut** :
  * Taux et régime TVA par défaut du fournisseur.
  * Assujettissement **RS** (`rs_applicable`), **taux RS par défaut** et **Code DGI** (rappelés automatiquement dans chaque facture d'achat et dans l'export TEJ).
* **Onglet Factures du tiers** :
  * Liste toutes les factures d'achat et de vente du tiers (multi-dossiers).
  * Colonne **Retenue RS** (`✅ 1.0% → 11.910 D` / `⬜ Non appliquée`).
  * Barre de synthèse en bas : **Total HT | Total TVA | Total TTC | RS | Payé | Solde (`TTC − RS − Payé`)**.

### 7.3 Export de la liste des tiers (`📊 Exporter`)
* Exporte les tiers actuellement affichés (en respectant les filtres et le tri actif) en :
  * **Excel (`.xlsx`)** : en-têtes bleu marine, filtre automatique, 1re ligne figée, largeurs ajustées.
  * **CSV (`.csv`)** : UTF-8 avec BOM, séparateur `;` (ouvrable directement dans Excel).

### 7.4 Mise à jour / Import depuis un fichier Bénéficiaires TEJ (`📥 MAJ TEJ`)
Permet de synchroniser votre base tiers à partir du fichier `.csv` ou `.xlsx` exporté directement depuis la plateforme **TEJ**.
* **Colonnes TEJ reconnues automatiquement** :
  `Identifiant`, `Type identifiant`, `Activité`, `Nom / Raison Social`, `Pays`, `Numéro de téléphone`, `Resident`, `Email`, `Adresse`, `Date de naissance`, `Date création`.
* **Règles intelligentes appliquées** :
  * Ignore les valeurs factices TEJ : téléphone `0`, email `neant@neant.tn` / `neant@neant.com`, date `--`.
  * Détecte automatiquement **PP** (`Carte d'identité nationale` + CIN 8 chiffres + date de naissance) vs **PM** (`Matricule fiscal`).
  * Ne raccourcit **jamais** un matricule fiscal complet déjà en base (`1709529Y/A/M/000` reste complet même si TEJ fournit `1709529Y`).
* **Options avant exécution** :
  * ☐ *Écraser aussi les champs déjà remplis* *(décochée par défaut = complète uniquement les champs vides)*.
  * ☐ *Créer aussi les nouveaux tiers absents de la base*.
  * ☐ *Mettre à jour la raison sociale / nom* *(uniquement si l'écrasement est actif)*.

### 7.5 Détection & Fusion des doublons (`⚡ Fusionner doublons auto` / `🔀 Fusionner`)
Le détecteur de doublons (`find_duplicate_tiers_clusters`) regroupe les fiches identiques selon 4 critères hiérarchisés :
1. **Même Matricule Fiscal racine** (8 premiers caractères).
2. **Même CIN** (8 chiffres normalisés, y compris si un CIN a été saisi par erreur dans le champ MF).
3. **Même Nom cœur normalisé** : insensible aux accents, à la casse, à la ponctuation et aux formes juridiques (`STE`, `SOCIETE`, `SARL`, `SUARL`, `SA`, `SNC`, `ETS`, `ENTREPRISE`), y compris entre un tiers **Global** et un tiers de société.
4. **Similarité forte (`≥ 90%`)** pour attraper les pluriels et fautes de frappe légères.
* **Sécurité anti faux-positifs** : deux tiers ayant deux MF différents ou deux CIN différents ne sont **jamais** fusionnés automatiquement.
* Lors de la fusion, toutes les factures d'achat, factures de vente, retenues et contrats sont réassignés au tiers conservé (le plus complet).

### 7.6 Renumérotation des IDs Tiers (`🔢 Renuméroter IDs`)
* Comble tous les creux d'IDs (`1..N`) après des suppressions/fusions de doublons.
* S'exécute dans une **transaction atomique** mettant à jour automatiquement les **5 tables liées** (`tiers_societes`, `retenue_details`, `contrats_location`, `factures_achat`, `factures_vente`) et réinitialisant la séquence auto-incrémentée (PostgreSQL `setval` / SQLite `sqlite_sequence`).

---

## 8. Contrats de Location & Augmentations de Loyer

### 8.1 Création d'un contrat
1. Ouvrez **📄 Contrats Location** → **➕ Nouveau contrat**.
2. Cliquez sur **Choisir parmi les tiers** : une fenêtre avec **recherche instantanée** (par nom, CIN, MF, type) et **tri** permet de sélectionner le bailleur et de pré-remplir automatiquement ses coordonnées et sa RS.
3. Renseignez la désignation du local, les dates de début/fin, le **Loyer initial HT**, le **Loyer mensuel en vigueur**, le **Taux RS** (`15%` ou `10%` ou personnalisé) et le **Code DGI**.

### 8.2 Clause d'augmentation et historique
* **Périodicité** : Annuelle, Semestrielle (6 mois), Biennale (2 ans), Triennale (3 ans), Quinquennale (5 ans) ou Sans augmentation.
* **Bouton 🔄 Recalculer échéance** : recalcule `Date prochaine augmentation = Date début augmentation + Périodicité`.
* **Ancien contrat saisi rétroactivement** : cocher l'option de génération automatique crée toutes les lignes d'augmentation échues entre la date de début et aujourd'hui.
* **Règle de calcul mensuel** : pour un mois `(M, A)` donné, le logiciel applique toujours le loyer correspondant à la **date d'effet** en vigueur à cette période (et non forcément le dernier loyer actuel).

### 8.3 Synchronisation avec les retenues à la source
* Un clic sur **Synchroniser loyers** (ou automatiquement via *Préparer mois suivant*) génère/met à jour les lignes de retenue à la source sur loyers dans la déclaration mensuelle du mois.

---

## 9. Module TEJ (Export XML, Import, Tableau de Bord & Rapprochement)

### 9.1 Export XML conforme DGI (`Fichier → 📤 Exporter TEJ XML`)
1. Choisissez la source (*Factures d'achat* ou *Retenues enregistrées*) et l'acte de dépôt (`0` Initial / `1` Rectificatif).
2. Cochez les factures à inclure (possibilité d'inclure des **factures de mois précédents** non encore retenues).
3. Vérifiez/ajustez le taux RS ou la date de paiement si nécessaire, puis cliquez sur **Générer XML**.
4. Le nom de fichier est formaté selon la norme TEJ (`<Matricule8>-<Annee>-<Mois>-<Acte>.xml`, ex. `1917557M-2026-10-0.xml`).
5. Le dépôt est automatiquement archivé dans le **Tableau de bord TEJ** avec le montant **Total RS (DT)** exact, et vous pouvez saisir le **🔑 N° Confirmation TEJ** dès réception sur https://tej.finances.gov.tn.

### 9.2 Import TEJ (XML / Excel)
* Importe les certificats déposés sur TEJ dans les retenues de la déclaration.
* Gère automatiquement les certificats **Annulés** (suppression) et **Rectifiés** (remplacement de l'ancien certificat).
* Met à jour les fiches tiers existantes sans créer de doublons (cache anti-doublon mis à jour en temps réel dans le même lot).

### 9.3 Rapprochement Achats ≥ 1 000 DT ↔ Certificats TEJ
* Accessible depuis l'onglet Factures → **🔍 Rapprochement TEJ**.
* **Règle stricte de rapprochement automatique** : une facture d'achat et un certificat TEJ ne sont rapprochés automatiquement **que s'il existe une correspondance entre le `N° Facture` et le `N° chez le déclarant` (`num_cert`)** (correspondance exacte prioritaire, puis partielle ≥ 4 caractères).
* Les factures avec écart de 1.000 D (timbre fiscal) sont reconnues **`✅ Conforme (Hors timbre 1 DT)`**.
* Les cas particuliers peuvent être associés manuellement via **Lier manuellement** (y compris la **liaison multi-factures `N factures ↔ 1 certificat`** : sélectionnez plusieurs factures avec `Ctrl+Clic` pour les lier à un certificat TEJ groupé, avec répartition proportionnelle automatique) ou dissociés via **Dissocier**, puis enregistrés en base (`is_rapproche_tej = True`).

---

## 10. Rubriques Fiscales & Formules de Calcul Détaillées

### 10.1 TVA (Taxe sur la Valeur Ajoutée)
$$\text{Base Déductible Totale} = \text{TVA Déductible du mois} + \text{Report mois précédent}$$
* Si $\text{TVA Collectée} > \text{Base Déductible Totale}$ :
  $$\text{TVA à payer} = \text{TVA Collectée} - \text{Base Déductible Totale} \quad;\quad \text{Nouveau report} = 0$$
* Sinon (**Situation créditrice**) :
  $$\text{TVA à payer} = 0 \quad;\quad \text{Crédit à reporter} = \text{Base Déductible Totale} - \text{TVA Collectée}$$
  ➜ **Alerte automatique** : une bannière ambre s'affiche en haut de l'onglet TVA et le sous-onglet affiche `🧮 Calcul & Report (Crédit : X.XXX D)`.

### 10.2 Retenues à la Source (RS)
* Nomenclature des **49 codes DGI** intégrée.
* Principaux taux courants : `1%` / `1.5%` (marchés et acquisitions ≥ 1 000 DT TTC), `3%` / `5%` / `10%` (honoraires selon régime), `10%` / `15%` (loyers).

### 10.3 TFP, FOPROLOS, TCL, Droit de Consommation, Timbre
| Taxe | Base | Taux usuels |
|---|---|---|
| **TFP** | Masse salariale brute | `1%` (Industrie) / `2%` (Commerce & Services), déduction *Avance formation* |
| **FOPROLOS** | Masse salariale brute | `1%` |
| **TCL** | CA HT local ou Marge brute (selon régime) | `0.2%` du CA local / `0.1%` Export / `25%` IR/IS minimum |
| **Timbre fiscal** | Nombre de factures de vente assujetties | `1.000 D` par facture |

---

## 11. Récapitulatif, Marge Brute / Nette & Comparaison N vs N-1

Dans l'onglet **📈 Récapitulatif** :
* **Formules** :
  $$\text{Marge Brute} = \text{Ventes HT} - \text{Achats HT (hors factures N-1)}$$
  $$\text{Marge Nette} = \text{Marge Brute} - \text{Loyers Bruts Mensuels}$$
  *(Note comptable : c'est bien le loyer brut qui constitue la charge de l'entreprise ; la RS sur loyer est un précompte pour le compte du bailleur et est affichée à titre informatif.)*
* **Fenêtre Détail de la Marge** (clic sur la carte *Marge Brute* ou *Marge Nette*) :
  1. **📅 Synthèse Mensuelle** : tableau 12 mois + cumul annuel.
  2. **🏢 Loyers & Déductions** : loyer brut mensuel, RS loyer et cumul annuel par contrat.
  3. **📋 Détail des Factures** : liste filtrable (Mois / Cumul, Ventes / Achats) avec badge sur les factures **N-1**.
  4. **📊 Comparaison N vs N-1** : tableau mensuel et total annuel comparant **CA N vs N-1**, **Écart CA (%)**, **Marge Brute N vs N-1**, **Écart Marge (D)** et **Écart Marge (%)** en vert/rouge.

---

## 12. Outils de Pilotage : Tableau de Bord Annuel, Échéances Fiscales & Recherche Globale

Accessibles depuis le menu **Déclaration** :

1. **📊 Tableau de bord annuel** :
   * 5 cartes KPI : CA Ventes HT (avec évolution % vs N-1), Achats HT, Marge Brute (+ taux % du CA), TVA Nette payée, Total RS.
   * Graphique en barres mensuel **Janvier → Décembre** (CA, Achats, Marge Brute).
   * **Alertes automatiques** : mois non déclarés, factures sans tiers, factures avec échéance de règlement dépassée (tenant compte de la RS).
   * Bouton **📊 Exporter Excel**.
2. **📅 Calendrier des échéances fiscales** :
   * Régime présélectionné automatiquement selon la fiche société :
     | Profil société | Jour limite (mois suivant) |
     |---|:---:|
     | **Personne Physique (PP)** | **15** |
     | **Personne Morale (PM) — Télédéclaration** | **20** |
     | **Personne Morale (PM) — Autres / Dépôt papier** | **28** |
   * Cartes KPI (`✅ À jour`, `🔴 En retard`, `⏳ Échéance proche`, `💰 Total déclaré`) + tableau 12 mois coloré (`J+N` retard, `J-N` proche).
   * Double-clic sur une ligne pour ouvrir la déclaration du mois + **📊 Exporter Excel**.

3. **💼 Saisie de la Paie Mensuelle (RS · TFP · FOPROLOS)** :
   * Saisie par salarié **100 % synchronisée avec `📁 Tiers & Bénéficiaires → Salariés`** (tout nouveau salarié saisi dans la Paie crée automatiquement sa fiche Tiers).
   * Exemple concret pour un salarié à `2 000.000 D` brut (services, TFP 2%) :
     * **CNSS salarié (9.18%)** = `183.600 D` → **Salaire imposable** = `1 816.400 D`
     * **CNSS patronale (16.57% + AT)** = `331.400 D` → **Coût total employeur** = `2 331.400 D`
     * **IRPP/RS Salaires + CSS (0.5%)** calculés automatiquement selon le barème tunisien (ou saisissables manuellement).
   * Bouton **📋 Reprendre mois précédent** pour reconduire la paie en 1 clic.
   * Bouton **🔗 Synchroniser vers RS (Salaires), TFP & FOPROLOS** : reporte automatiquement **RS Code 1**, **TFP** (`40.000 D`) et **FOPROLOS** (`20.000 D`) dans la déclaration courante (aussi accessible depuis l'onglet *TFP / FOPROLOS*).

4. **📈 État de Résultat Comptable (SCE), 🏗️ Immobilisations & 🧾 Frais Généraux** :
   * Agrège automatiquement sur tout l'exercice : Ventes HT, Achats HT (avec **exclusion des immobilisations Classe 2** et intégration de la **TVA non déductible**), Variation de stocks (`Stock initial − Stock final`), Loyers bruts, Personnel (`Brut + CNSS patronale`), Impôts & Taxes (`TFP + FOPROLOS + TCL`), **Dotations aux amortissements (681)** et **Frais généraux / Charges financières (61–65)**.
   * **🏗️ Immobilisations & Amortissements** : calcul linéaire **prorata temporis au jour exact**, import en 1 clic depuis vos factures d'achat *Immobilisations/Équipements*, et taux SCE usuels :
     | Catégorie SCE | Compte | Taux annuel |
     |---|:---:|:---:|
     | Matériel informatique / Logiciels | `2282` / `213` | `33.33%` |
     | Matériel de transport | `224` | `20.00%` |
     | Matériel & outillage | `223` | `15.00%` |
     | Mobilier & agencements | `2281` | `10.00%` |
     | Constructions & Bâtiments | `222` | `5.00%` |
     *⚠️ Règle fiscale tunisienne : cocher **Voiture de tourisme > 9 CV** réintègre automatiquement sa dotation dans le Résultat Fiscal.*
   * **🧾 Frais Généraux & Charges Diverses** : saisissez assurances, frais bancaires/agios, déplacements, amendes/pénalités (**réintégrées automatiquement** si marquées non déductibles) et subventions.
   * Bouton **🏛️ Transférer → IRPP / IS** : envoie directement le **Résultat Fiscal Imposable** dans le module IRPP / IS + **📊 Exporter Excel**.

5. **🏛️ IRPP / IS & 3 Acomptes Provisionnels** :
   * **IS (Personne Morale)** : taux `10%` (agriculture/export), `15%` (PME/spécifique), `20%` (droit commun LF 2025), `25%` / `35%` (banques/télécoms), **minimum d'impôt** (`0.2%` CA TTC local min `500 D` / `0.1%` export min `300 D`), import auto du CA TTC depuis vos factures de vente, et **CSS** (`3%` / `4%`).
   * **IRPP (Personne Physique)** : barème progressif tunisien (LF 2025/2026) :
     | Tranche annuelle (DT) | Taux | Tranche annuelle (DT) | Taux |
     |---|:---:|---|:---:|
     | `0` → `5 000` | `0%` | `30 000` → `40 000` | `33%` |
     | `5 000` → `10 000` | `15%` | `40 000` → `50 000` | `36%` |
     | `10 000` → `20 000` | `25%` | `50 000` → `70 000` | `38%` |
     | `20 000` → `30 000` | `30%` | `> 70 000` | `40%` |
     Déductions automatiques : frais professionnels (`10%` plafonnés à `2 000 D`), chef de famille (`300 D`), enfants à charge (`100 D × nb`), autres déductions + CSS (`0.5%` si > `5 000 D`).
   * **3 Acomptes Provisionnels (`3 × 30%` de l'impôt N-1)** : échéances **Juin / Septembre / Décembre** (`28` PM / `25` PP), suivi payé/date, imputation des RS subies et du crédit reporté N-1 → **Solde à payer** ou **Crédit à reporter** + **📊 Exporter Excel**.

6. **🔍 Recherche globale factures (`Ctrl+F`)** :
   * Recherche instantanée dans tous les achats et ventes de la société (tous mois / toutes années) par N° facture, nom tiers, montant ou date ; double-clic pour ouvrir la déclaration correspondante.

---

## 13. Exports Comptables (Sage 100, CSV, Excel) & Impressions PDF Officielles

* **Déclaration Mensuelle PDF officielle (`Ctrl+P`)** : impression directe sur le formulaire DGI arabe/français.
* **Éditeur de coordonnées PDF** (*Outils → 🎯 Éditeur coordonnées PDF*) : ajustement visuel au millimètre de chaque zone d'impression.
* **Déclaration Employeur PDF** (*Bénéficiaires → 📋 Déclaration Employeur*) et fiches individuelles / états annuels de retenues.
* **Export Sage 100 (Ventes)** : fichier texte normalisé Windows-1252 avec mémorisation des comptes par société.
* **Export CSV comptable (`Ctrl+E`)** et **Rapport annuel consolidé Excel**.

---

## 14. Workflow Mensuel Type (Check-list Comptable)

1. **Préparation** : ouvrir la déclaration du mois précédent → *Déclaration → ⏭️ Préparer mois suivant…* (crée le mois, reporte le crédit TVA, synchronise les loyers).
2. **Factures** : saisir ou importer les factures d'achat et de vente ; cocher *Facture N-1* si une facture appartient à l'exercice précédent ; renseigner les règlements dans l'onglet *💳 Règlement*.
3. **Contrôle Tiers** : cliquer sur *⚠️ Tiers manquants* pour lier d'éventuelles factures sans fiche tiers.
4. **Retenues & TEJ** : générer le fichier XML TEJ (*🌐 Export TEJ*), le déposer sur https://tej.finances.gov.tn, saisir le *🔑 N° Confirmation*, puis vérifier dans *🔍 Rapprochement TEJ*.
5. **TVA & Autres taxes** : dans l'onglet *TVA*, cliquer sur *🔄 Recalculer toute la TVA depuis les factures* ; vérifier TFP/FOPROLOS, TCL et Timbre.
6. **Vérification finale** : consulter *📈 Récapitulatif* (Net à payer + Marge + Comparaison N/N-1), imprimer le PDF officiel (`Ctrl+P`), puis **Valider** et **Enregistrer le paiement** après dépôt.
7. **Sauvegarde** : exporter périodiquement un `.gdbackup` via *Paramètres → Sauvegarder société*.

---

## 15. Raccourcis Clavier & Paramètres

| Raccourci | Action |
|---|---|
| `Ctrl + S` | Sauvegarder la déclaration courante |
| `Ctrl + P` | Imprimer la Déclaration Mensuelle PDF officielle |
| `Ctrl + F` | Recherche globale sur toutes les factures (Achats & Ventes) |
| `Ctrl + T` | Ouvrir le Fichier Tiers |
| `Ctrl + E` | Exporter les écritures au format CSV comptable |
| `F5` | Recalculer les totaux et rafraîchir l'affichage |
| `F1` | Ouvrir le guide d'utilisation intégré |
| `Ctrl + Q` | Quitter l'application |
| `Échap` | Désélectionner les lignes dans les tableaux |

---

## 16. FAQ & Dépannage Avancé

| Question / Problème | Explication & Solution |
|---|---|
| **Le net à payer d'une facture d'achat est inférieur au Total TTC** | Normal lorsqu'une **Retenue à la source** s'applique : `Net à payer = Total TTC − RS`. La RS est reversée au Trésor via la déclaration mensuelle. |
| **Un certificat TEJ n'est pas rapproché automatiquement** | Le rapprochement automatique exige désormais une correspondance entre `N° Facture` et `N° chez le déclarant (num_cert)`. Vérifiez le numéro ou utilisez **Lier manuellement**. |
| **Le CIN d'un tiers ne s'affiche pas sur 8 chiffres** | Ouvrez la fiche du tiers : le champ CIN complète automatiquement à gauche par des `0` sur 8 chiffres (`zfill(8)`). Pour un import massif, utilisez **📥 MAJ TEJ**. |
| **Certains champs d'une nouvelle version semblent manquer en base** | Redémarrez simplement l'application : `_migrate_new_columns()` ajoute automatiquement toutes les colonnes manquantes sur SQLite et PostgreSQL. |
| **Comment diagnostiquer une erreur technique ?** | Menu *Outils → Voir les erreurs* ou *Ouvrir dossier logs* pour consulter la trace complète. |
| **Comment supprimer les trous dans les IDs des tiers ?** | Dans *📁 Tiers & Bénéficiaires → Tous les tiers (`Ctrl+T`)*, cliquez sur **🔢 Renuméroter IDs** (met à jour toutes les clés étrangères de façon atomique). |
| **Comment gérer 1 retenue à la source couvrant plusieurs factures ?** | Dans *🔍 Rapprochement TEJ*, sélectionnez les factures avec `Ctrl+Clic` + le certificat global puis cliquez **Lier manuellement**. Chaque facture calculera automatiquement sa **quote-part proportionnelle de RS** dans son onglet *💳 Règlement*. |
| **Pourquoi mes achats d'équipements n'apparaissent pas en charge directe dans l'État de Résultat ?** | En comptabilité (SCE), une immobilisation s'amortit sur sa durée de vie. Importez-la dans *🏗️ Immobilisations & Amortissements* : seule la **dotation annuelle (681)** est imputée en charge. |
