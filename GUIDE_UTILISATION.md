# 📖 Guide d'Utilisation Complet & Manuel de Référence — GestionDéclarations v1.0.0-rc.1 (Édition Qt)

> **Public cible :** Comptables, responsables financiers, cabinets d'expertise comptable et gérants d'entreprises en Tunisie.  
> **Périmètre :** Déclarations mensuelles DGI (TVA, Retenues à la source, TFP, FOPROLOS, TCL, Droit de consommation, Autres taxes CA, Timbre fiscal), Facturation Achats/Ventes, Règlements, Contrats de location, Plateforme TEJ (XML / Import / Rapprochement), Fichier Tiers multi-rôles, Paie (CNSS · IRPP · CSS), IRPP / IS & Acomptes provisionnels, Pilotage annuel et Exports comptables.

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
17. [Nouveautés de la Version 0.9.6](#17-nouveautés-de-la-version-096)
18. [Nouveautés de la Version 1.0.0-beta.1](#18-nouveautés-de-la-version-100-beta1)
19. [Nouveautés de la Version 1.0.0-beta.2](#19-nouveautés-de-la-version-100-beta2)
20. [Nouveautés de la Version 1.0.0-rc.1](#20-nouveautés-de-la-version-100-rc1)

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
1. **Barre de menus supérieure** : *Fichier*, *Déclaration* *(regroupé par nature : **📄 Déclaration Mensuelle**, **🏛️ IRPP / IS & Acomptes**, **💼 Paie & Déclaration Employeur**, **🏠 Contrats de Location & Loyers**, **📊 Pilotage & Suivi**, **💳 Impression Chèques · Traites · Virements**)*, *📁 Tiers & Bénéficiaires*, *Paramètres*, *Utilisateurs*, *Outils*, *Aide*.
2. **Barre latérale gauche (repliable)** : accès direct aux 9 modules (*Sociétés*, *Retenues*, *TFP / FOPROLOS*, *Droit Conso.*, *TVA*, *Autres taxes CA*, *Factures*, *Taxes Munic.*, *Récapitulatif*). Seules les taxes activées sur la déclaration courante s'affichent. *Les Contrats de location ne figurent plus dans la barre latérale : ils restent accessibles depuis l'onglet **🏢 Sociétés** (bouton **🏢 Contrats de location**), voir §8.*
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
   * **Taux Accident de Travail (AT %)** : propre à chaque dossier (variable selon le secteur d'activité). Il s'ajoute automatiquement au taux de CNSS patronale global défini dans *Paramètres → 💼 Paie & CNSS*.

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
* Menu **Déclaration → 📄 Déclaration Mensuelle → ⏭️ Préparer mois suivant…** :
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

Accessible via le menu unifié **📁 Tiers & Bénéficiaires → Tous les tiers (`Ctrl+T`)** (regroupant *Fournisseurs*, *Clients*, *Salariés*, *🔍 Recherche bénéficiaires RS* et *Fiches/États PDF de retenues*). Les salariés créés dans le module **💼 Paie** sont automatiquement créés et synchronisés dans **Tiers → Salariés**. *(La **📋 Déclaration Employeur** est désormais regroupée dans **Déclaration → 💼 Paie & Déclaration Employeur**.)*

### 7.1 Recherche, filtres et tri
* Recherche en direct par **Nom**, **CIN** ou **Matricule Fiscal**.
* Filtres par **Type de tiers** et par **Dossier société** (avec option *Inclure tiers globaux*).
* **Tri cliquable sur toutes les colonnes** (`ID` numérique, `Nom`, `Type`, `Dossier(s)`, `Compte`, `CIN`, `IF`, `Tél.`, `Taux RS` numérique).

### 7.2 Création / Modification d'un tiers
* **Rôles cumulés (multi-rôles sur une seule fiche)** : dans l'onglet *👤 Identité*, la ligne **Rôles cumulés** permet de cocher **☑ Fournisseur**, **☑ Client** et/ou **☑ Salarié** sur une même fiche (ex. *Client + Fournisseur*, *Salarié + Client*) — **sans créer de doublon** CIN / MF. Le *Type principal* reste sélectionnable dans la liste déroulante.
  * Le tiers apparaît automatiquement dans les recherches **Achats** (rôle Fournisseur), **Ventes** (rôle Client) et **Paie** (rôle Salarié). La colonne *Type* du fichier Tiers affiche les rôles cumulés (ex. `Fournisseur / Client`).
  * **Affichage des onglets selon les rôles** :
    | Combinaison | 💼 Paie & IRPP | ⚙️ Fiscalité | 📄 Factures | Matricule Fiscal |
    |---|:---:|:---:|:---:|:---:|
    | **Salarié uniquement** | ✅ | ❌ masqué | ❌ masqué | ❌ masqué |
    | **Salarié + Client / Fournisseur** | ✅ | ✅ | ✅ | ✅ optionnel |
    | **Client et/ou Fournisseur** | ❌ masqué | ✅ | ✅ | ✅ |
  * Tout tiers ayant le rôle **Salarié** est obligatoirement **PP** avec **CIN 8 chiffres + date de naissance**.
* **Onglet 💼 Paie & IRPP** *(visible dès que le rôle Salarié est coché)* :
  * **Contrat & CNSS** : *Matricule CNSS*, *Poste / Fonction*, *Salaire de base*, *Date d'entrée*.
  * **Statut** : case **Salarié actif** (cochée par défaut). En la décochant, le champ **Date de sortie** apparaît : le salarié n'est plus pré-chargé dans les mois de paie postérieurs à sa sortie (il reste présent le mois de sa sortie pour son dernier bulletin).
  * **Situation familiale & abattements IRPP** : *Chef de famille* (`300 D/an`), *Enfants à charge* (`100 D/an`, max 4), *Enfants étudiants non boursiers* (`1 000 D/an`), *Enfants handicapés / infirmes* (`2 000 D/an`), *Parents à charge* (`5 %` plafonné à `450 D/an` par parent, max 2), *Autres déductions IRPP* (assurance-vie, intérêts logement, CEA…) + résumé dynamique des abattements annuels. Ces données servent au **calcul automatique de l'IRPP et de la CSS** dans la paie (§12.3).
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

## 8. Contrats de Location (Charges & Produits), Échéancier & Augmentations

### 8.1 Création d'un contrat (Charge ou Produit)
1. Ouvrez **Déclaration → 🏠 Contrats de Location & Loyers → 🏠 Contrats de Location (Charges & Produits)…** (ou depuis *Sociétés* / *Retenues*) → **➕ Nouveau Contrat**.
2. Choisissez la **Nature du contrat** :
   * **📤 Loyer Payé — Charge (Locataire, Cpt 613)** : génère la retenue à la source sortante (Code 4/5) et les certificats TEJ ; déduit en charge dans la Marge et l'État de Résultat.
   * **📥 Loyer Perçu — Produit (Bailleur, Cpt 732)** : exclu de la RS sortante et du TEJ ; ajouté en produit foncier dans l'État de Résultat, la Marge et pré-rempli automatiquement dans **IS (`is_produits_fonciers`)** ou **IRPP (`rev_fonciers_brut`)**.
3. Cliquez sur **Choisir parmi les Tiers** pour sélectionner le bailleur ou le locataire, puis renseignez la désignation du local, les dates, le **Loyer HT**, le régime **TVA sur loyer** (0 % ou 19 %), le **Taux RS** et le **Code DGI**.
4. **Passage à l'état Inactif / Résilié** : décocher *Contrat actif* impose automatiquement une **Date de fin**. Le calcul du loyer reste actif jusqu'au mois de la date de fin inclus, puis passe à `0.000 DT` les mois suivants (préservant tout l'historique annuel).

### 8.2 Clause d'augmentation, historique & alertes
* **Périodicité** : Annuelle, Semestrielle (6 mois), Biennale (2 ans), Triennale (3 ans), Quinquennale (5 ans) ou Sans augmentation.
* **Bouton 🔄 Recalculer échéance** et génération automatique des paliers échus pour les anciens contrats.
* **Bannière d'alertes** : signale automatiquement les augmentations contractuelles échues et les contrats arrivant à expiration sous 30 jours.

### 8.3 Synchronisation RS, Facturation Produits & Échéancier des Règlements
* **⚡ Sync RS Loyers** : synchronise les retenues à la source des contrats **CHARGE** dans la déclaration mensuelle active (prêt pour TEJ).
* **🧾 Facturer Loyers Produits** : génère en 1 clic les **factures de vente mensuelles** (HT + TVA + Timbre 1 DT, idempotent sans doublon) pour tous les contrats **PRODUIT** actifs.
* **📅 Échéancier & Règlements** (*ou menu Déclaration → Contrats de Location & Loyers → Échéancier*) : suivi mensuel des paiements (`Payé`) et encaissements (`Encaissé` / `Impayé`) avec date, mode, référence et bouton **🖨️ Imprimer Chèque / Virement** directement relié au module d'impression.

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
   * **Grille façon Excel** : saisie directe dans les cellules, `Entrée` / `Tab` pour avancer, **`Ctrl+V`** pour coller plusieurs lignes depuis Excel ou un journal de paie.
   * Saisie par salarié **100 % synchronisée avec `📁 Tiers & Bénéficiaires → Salariés`** (tout nouveau salarié saisi dans la Paie crée automatiquement sa fiche Tiers). À l'ouverture d'un mois vide, **seuls les salariés actifs** (ou sortis durant le mois) sont pré-chargés.
   * **Taux CNSS globaux** (*Paramètres → 💼 Paie & CNSS*) : **CNSS salariale `9.68 %`** (`9.18 %` + `0.50 %` fonds perte d'emploi) et **CNSS patronale `17.07 %`** (`16.57 %` + `0.50 %`) **+ taux AT du dossier** (fiche société).
   * **Règles de calcul automatique** (toutes les cellules restent **modifiables manuellement**) :
     | Saisie | Recalcul automatique |
     |---|---|
     | **Salaire Brut** | CNSS Sal., CNSS Pat., Imposable, **IRPP**, **CSS**, Net |
     | **CNSS Sal.** modifiée (part non assujettie) | Imposable, IRPP, CSS, Net |
     | **Imposable** modifié | IRPP, CSS, Net |
     | **IRPP** ou **CSS** modifiés manuellement | valeur conservée → seul le **Net** est recalculé |
   * **IRPP & CSS** calculés selon la **fiche du salarié** (chef de famille, enfants, étudiants, handicapés, parents, autres déductions) et le **barème IRPP** des paramètres : `Imposable × 12` − frais pro `10 %` (plaf. `2 000 D`) − abattements → barème annuel ÷ 12 ; CSS `0.5 %` si revenu imposable annuel > `5 000 D`.
   * **Net à payer = Imposable − IRPP − CSS** *(la CNSS patronale est une charge employeur, elle n'est jamais déduite du net)*.
   * Exemple concret pour un salarié à `2 000.000 D` brut (célibataire) :
     * **CNSS salariale (9.68 %)** = `193.600 D` → **Imposable** = `1 806.400 D`
     * **CNSS patronale (17.07 % + AT)** = `341.400 D` (hors AT) → **Coût employeur** = `2 341.400 D`
     * **IRPP** = `264.100 D` · **CSS** = `8.199 D` → **Net à payer** = `1 534.101 D`
     * *Même salaire, chef de famille + 2 enfants + 1 étudiant + 1 000 D de déductions : IRPP `212.017 D`, CSS `7.157 D`, Net `1 587.226 D`.*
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
   * **📊 Importer Résultat Comptable** (IS & IRPP) : reprend en 1 clic le résultat avant impôt de l'État de Résultat de l'exercice.
   * **IS (Personne Morale)** : taux `10%` (agriculture/export), `15%` (PME/spécifique), `20%` (droit commun LF 2025), `25%` / `35%` (banques/télécoms), **minimum d'impôt** (`0.2%` CA TTC local min `500 D` / `0.1%` export min `300 D`), import auto du CA TTC depuis vos factures de vente, et **CSS** (`3%` / `4%`). Affichage distinct de l'**IS brut**, du **Minimum**, de l'**IS retenu** (`max(Brut, Minimum)`) et de la **CSS**.
   * **IRPP (Personne Physique)** : barème progressif tunisien (LF 2025/2026) :
     | Tranche annuelle (DT) | Taux | Tranche annuelle (DT) | Taux |
     |---|:---:|---|:---:|
     | `0` → `5 000` | `0%` | `30 000` → `40 000` | `33%` |
     | `5 000` → `10 000` | `15%` | `40 000` → `50 000` | `36%` |
     | `10 000` → `20 000` | `25%` | `50 000` → `70 000` | `38%` |
     | `20 000` → `30 000` | `30%` | `> 70 000` | `40%` |
     Le barème utilisé est celui des *Paramètres → 💼 Paie & CNSS* (modifiable). Le détail de l'impôt **tranche par tranche** est affiché sous le calcul.
     Déductions automatiques : frais professionnels (`10%` plafonnés à `2 000 D`), chef de famille (`300 D`), enfants à charge (`100 D`, max 4), enfants étudiants (`1 000 D`), enfants handicapés (`2 000 D`), parents à charge (`5%` plaf. `450 D`, max 2), autres déductions + CSS (`0.5%` si > `5 000 D`).
   * **💼 Revenus hors activité (IRPP uniquement)** : s'ajoutent au revenu d'activité pour former le **Revenu net global** soumis au barème :
     | Catégorie | Abattement légal |
     |---|---|
     | Traitements & Salaires | `10 %` plafonné à `2 000 D/an` *(pas de double abattement avec la case Frais professionnels)* |
     | Revenus fonciers (loyers perçus) | `20 %` forfaitaire |
     | Pensions & Rentes viagères | `25 %` |
     | Capitaux mobiliers (intérêts, obligations) | aucun (RS 20 % imputable dans les RS subies) |
     | Autres revenus nets (source étrangère, jetons…) | aucun |
     *Les dividendes soumis à la RS libératoire de 10 % ne sont pas à saisir.* Le net de chaque catégorie s'affiche en direct.
   * **3 Acomptes Provisionnels (Art. 51 — `3 × 30%` de l'impôt N-1 hors CSS)** :
     * Base **N-1 pré-remplie automatiquement** depuis l'exercice précédent (`max(IS brut, Minimum)` ou IRPP brut, hors CSS) ; bouton **⚡ Calculer 3 × 30%**.
     * Échéances dynamiques : **PM** `28/06`, `28/09`, `28/12` (liquidation IS au `25/03/N+1`) — **PP** `25/06`, `25/09`, `25/12`.
     * **Imputation en cascade** : chaque acompte impute d'abord le **crédit reporté N-1**, puis les **RS subies de la période** ; l'excédent éventuel est reporté sur l'acompte suivant, puis sur la liquidation → colonnes *Brut*, *RS période*, *Imputé*, *Net à payer*.
     * Suivi : *Date de paiement*, **N° de quittance**, case *Payé* et **statut coloré** (`✅ Payé`, `🟢 Couvert (Crédit/RS)`, `🟡 Échéance J-N`, `🔴 En retard (J+N)`, `⏳ À venir`).
     * Case **Dispense 1re année d'activité** : met les 3 acomptes à zéro.
     * Bouton **🔄 Somme RS acomptes** pour reporter le total des RS de période dans les RS annuelles.
   * **Liquidation** : `Impôt total − (Acomptes payés + RS subies + Crédit N-1)` → **Solde à payer** ou **Crédit à reporter** sur N+1.
   * **Exports** : **📊 Excel** mis en forme (synthèse + échéancier des 3 acomptes) et **📄 PDF** imprimable.

6. **🔍 Recherche globale factures (`Ctrl+F`)** :
   * Recherche instantanée dans tous les achats et ventes de la société (tous mois / toutes années) par N° facture, nom tiers, montant ou date ; double-clic pour ouvrir la déclaration correspondante.

---

## 13. Exports Comptables (Sage 100, CSV, Excel) & Impressions PDF Officielles

* **Déclaration Mensuelle PDF officielle (`Ctrl+P`)** : impression directe sur le formulaire DGI arabe/français.
* **Éditeur de coordonnées PDF** (*Outils → 🎯 Éditeur coordonnées PDF*) : ajustement visuel au millimètre de chaque zone d'impression.
* **Déclaration Employeur PDF** (*Déclaration → 💼 Paie & Déclaration Employeur → 📋 Déclaration Employeur*) et fiches individuelles / états annuels de retenues (*📁 Tiers & Bénéficiaires*).
* **Export Sage 100 (Ventes)** : fichier texte normalisé Windows-1252 avec mémorisation des comptes par société.
* **Export CSV comptable (`Ctrl+E`)** et **Rapport annuel consolidé Excel**.

---

## 14. Workflow Mensuel Type (Check-list Comptable)

1. **Préparation** : ouvrir la déclaration du mois précédent → *Déclaration → 📄 Déclaration Mensuelle → ⏭️ Préparer mois suivant…* (crée le mois, reporte le crédit TVA, synchronise les loyers).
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

**Paramètres de l'application → onglet 💼 Paie & CNSS** *(communs à tous les dossiers)* :
* Taux **CNSS salariale** (défaut `9.68 %`) et **CNSS patronale hors AT** (défaut `17.07 %`).
* **Barème IRPP** (tranches et taux) utilisé par la paie et par le module IRPP / IS.
* Le **taux AT** reste propre à chaque dossier (fiche société, §4.1).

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
| **Un tiers est à la fois client et fournisseur (ou salarié et client) : faut-il créer 2 fiches ?** | Non. Ouvrez sa fiche et cochez les rôles voulus dans **Rôles cumulés** (§7.2). La même fiche apparaît alors dans les Achats, les Ventes et/ou la Paie. |
| **Je ne vois pas les onglets Fiscalité et Factures sur une fiche salarié** | Normal pour un **salarié uniquement**. Cochez le rôle *Client* ou *Fournisseur* si ce salarié a aussi des factures. |
| **Un salarié parti continue d'apparaître dans la paie** | Dans sa fiche (*💼 Paie & IRPP*), décochez **Salarié actif** et renseignez la **Date de sortie** : il ne sera plus pré-chargé à partir du mois suivant. |
| **L'IRPP calculé dans la paie ne correspond pas à mon journal de paie** | Vérifiez la situation familiale et les abattements de la fiche salarié, ainsi que le barème des *Paramètres*. Vous pouvez toujours **saisir l'IRPP / la CSS manuellement** dans la grille : la valeur est conservée. |
| **Où sont passés les Contrats de location ?** | Ils ont été retirés de la barre latérale : accessibles directement depuis **🏢 Sociétés → 🏢 Contrats de location** ou **👤 Retenues → 🏢 Contrats Location**. La synchronisation des loyers vers les retenues reste automatique. |
| **Comment déclarer des revenus fonciers ou un salaire perçu par un exploitant PP ?** | Dans *IRPP / IS*, régime **IRPP**, section **💼 Revenus hors activité** : saisissez les montants bruts, les abattements légaux sont appliqués automatiquement. |

---

## 17. Nouveautés de la Version 0.9.6

### 17.1 Impression Chèques, Traites (IORT) & Ordres de Virement
* **Module intégré par dossier** : accessible depuis *Outils → 💳 Impression Chèques, Traites & Virements* ou directement depuis un règlement de facture (Achat / Vente / Règlement groupé / Fiche Tiers) avec **pré-remplissage automatique** (société, compte, bénéficiaire, RIB, montant, N° document, motif, dates).
* **Banques & Comptes** : dans *Sociétés → 🏦 Banques & Comptes*, les comptes bancaires sont isolés par dossier en haut de l'écran et le catalogue des banques est partagé entre tous les dossiers.
* **Affectation automatique aux factures ouvertes** :
  * Sur **Chèque**, **Traite** et **Ordre de Virement (ligne par ligne)**, le panneau droit affiche les factures d'achat impayées du fournisseur pour le dossier courant, répartit automatiquement le montant en FIFO (modifiable manuellement) et enregistre le règlement à l'impression.
  * Lorsque l'impression est lancée depuis un **règlement déjà affecté**, le panneau d'affectation est masqué et l'ajout de lignes de virement est verrouillé pour éviter tout doublon.
* **Traite officielle Tunisie (IORT — NT 112.23)** : modèle intégré et calibré au millimètre (`175 × 105 mm`), imprimé en **A4 Portrait centré horizontalement**, avec découpage automatique du RIB 20 chiffres en 4 blocs (haut et bas).
* **Ordres de virement multi-bénéficiaires** : sélection automatique d'un modèle multi-lignes (ex. *Amen Bank - 4 bénéficiaires*), possibilité d'ajouter des lignes supplémentaires dans l'éditeur de modèle (`+ Ajouter une ligne de bénéficiaire`) avec panneau latéral scrollable.
* **Import complet de l'ancien `cheque_printer.db`** : importe désormais les banques, comptes (rattachés automatiquement au bon dossier sans doublons), modèles, échelonnements et tout l'historique des documents.

### 17.2 Module Paie (Clôture, PDF Art. 143/144/145, Régimes 48h / 40h, CSS & Import PolyPaye)
* **Pointage & calcul automatique** : gestion des jours travaillés, jours fériés, congés et heures supplémentaires avec synchronisation détaillée sur la déclaration mensuelle (**RS Code 1 IRPP** et **Code 3 CSS** par salarié, TFP, FOPROLOS).
* **Clôture & réouverture séquentielle** : une paie clôturée verrouille la grille ; elle ne peut être rouverte que si aucun mois postérieur n'est clôturé, et toute modification recalcule automatiquement en cascade l'IRPP/CSS cumulatif des mois ouverts suivants.
* **Impressions PDF conformes au Code du Travail tunisien** avec **aperçu interactif** (Imprimer ou Enregistrer en PDF) :
  * **Livre / Journal de Paie (Art. 144)** en A4 Paysage avec colonne *Émargement*, totaux, récapitulatif des charges sociales/fiscales et pagination `Page X / Y`.
  * **Fiches de Paie (Art. 143 & 145)** en **A4 Paysage — 2 exemplaires côte à côte** sur la même page (*Exemplaire Salarié* à gauche, ligne de découpe verticale pointillée au centre, *Décharge Employeur* à droite).
* **Régimes de travail 48h et 40h (Art. 90 Code du Travail)** : configurable par dossier dans *Paramètres → Paie & Calendrier* — régime 48h (base 208h/mois, majoration +75 %) ou régime 40h (base 173,333h/mois, +25 % jusqu'à 34,667h puis +50 % au-delà).
* **Calendrier & jours fériés + Mois supplémentaires** : calcul automatique des jours ouvrables, prise en charge du 13ᵉ / 14ᵉ mois, taux CSS configurable et **IRPP cumulatif annuel**.
* **Import Excel PolyPaye** : import direct des exports paie Excel multi-mois avec création automatique des salariés, correspondance intelligente des noms et synchronisation des déclarations.

### 17.3 Export TEJ (Conformité DGI, Persistance & Ergonomie)
* **Conformité stricte schéma DGI TEJ** : référence certificat normalisée à **15 caractères max** (`Ref_certif_chez_declarant`), calcul exact en millimes entiers sans dérive flottante (`MontantTVA = (MontantHT × TauxTVA) // 100`, `MontantTTC = MontantHT + MontantTVA`).
* **Pré-remplissage automatique de la date de paiement** : si la facture d'achat (ou la retenue liée) possède déjà une date de paiement enregistrée, elle est automatiquement reprise dans la colonne *📅 Date Paiement*.
* **État de dépôt & persistance entre sessions** : l'enregistrement d'un fichier XML non encore versé sur la plateforme TEJ conserve l'acte en **`0 - Initial`** ; toutes les données saisies (sélections, dates de paiement, taux RS, N° déclarant, groupes) sont sauvegardées automatiquement et restaurées à la réouverture. Même si *« Étendre aux factures < 1 000 DT TTC »* est décoché, les factures `< 1 000 DT` sélectionnées lors d'une session précédente restent visibles.
* **Accès rapide fiche fournisseur** : double-cliquer sur le nom du fournisseur (ou toute colonne non éditable) ouvre directement sa fiche tiers pour compléter ou corriger son MF/CIN/téléphone/email.

### 17.4 Marges (Déduction de la Paie), Défalcation TCL & Frais Généraux
* **Marge Nette enrichie** : dans l'onglet *Récapitulatif* et la fenêtre *Détail des Marges*, la **Marge Nette** (mois et cumul annuel) déduit désormais la **paie** (*Salaires bruts + CNSS patronale*) en plus des loyers et des frais généraux (`Marge Nette = Marge Brute − Loyers − Frais généraux − Paie`).
* **Défalcation TCL multi-municipalités & Page 11 PDF** : clé de répartition par défaut (%) par municipalité configurable dans *Paramètres fiscaux → 🏛️ Défalcation TCL*, tableau éditable dans *Taxes Municipales* et impression officielle sur la **Page 11 (Section 2)** du formulaire PDF DGI.
* **Frais Généraux sur Factures d'Achat** : type d'achat par défaut configurable sur la fiche fournisseur (*Onglet Fiscalité*), ventilation TVA déductible (*Autres locaux*), exclusion de la marge brute et intégration automatique dans la marge nette et l'*État de Résultat*.

### 17.5 Retours Utilisateurs & Mises à Jour Automatiques (Velopack)
* **Menu Aide → 💡 Envoyer une remarque / proposition…** : dialogue intégré permettant d'envoyer des suggestions ou anomalies directement par email (envoi direct via Web3Forms / Formspree ou messagerie locale `mailto:`).
* **Installeur unifié Inno Setup + Velopack** : mises à jour différentielles automatiques depuis GitHub Releases (`Aide → 🔄 Vérifier les mises à jour…`).

---

## 18. Nouveautés de la Version 1.0.0-beta.1

### 18.1 Contrats de Location Charges & Produits + Échéancier
* **Double sens `CHARGE` (613) / `PRODUIT` (732)** avec filtres, badges visuels, double barre KPI (Charges, Produits, Solde net) et menu dédié *Déclaration → 🏠 Contrats de Location & Loyers*.
* **Date de fin liée au passage à l'état inactif** : un contrat résilié conserve le calcul de ses loyers jusqu'au mois de sa date de fin inclus, puis s'arrête à `0.000 DT` les mois suivants.
* **Facturation automatique des loyers Produits** : bouton **🧾 Facturer Loyers Produits** générant en 1 clic les factures de vente mensuelles (HT + TVA locative + Timbre 1 DT) sans doublon.
* **Échéancier & Règlements (`EcheancierLoyersDialogQt`)** : suivi mensuel *Payé / Encaissé / Impayé*, impression directe de chèque/virement via `ChequePrinterDialog`, et bannière d'alertes (augmentations échues, fins de contrat ≤ 30 jours).

### 18.2 Produits Fonciers & Financiers côté IS (Personnes Morales)
* Nouveau bloc **🏛️ Produits Fonciers & Financiers (IS)** dans *Déclaration → IRPP / IS & Acomptes* :
  * **Produits fonciers / loyers perçus** (imposables 100 % IS, RS 10 % estimée).
  * **Produits financiers / intérêts** (imposables 100 % IS, RS 20 % estimée).
  * **Dividendes reçus de sociétés tunisiennes** (déductibles 100 % — Art. 48-III Code IRPP/IS).
  * Case *« Déjà inclus dans le bénéfice fiscal »* (pré-cochée lors de l'import depuis l'État de Résultat pour éviter tout double comptage) et bouton **➕ Imputer RS estimées**.

### 18.3 Déclaration Trimestrielle CNSS (DS), Studio Interface & Fiabilisation
* **Déclaration Trimestrielle CNSS (DS)** (*Déclaration → Paie & Déclaration Employeur*) : calcul par trimestre et génération des supports officiels (Manuel & fichier CD).
* **Studio Interface (`Ctrl+Shift+E`)** : personnalisation visuelle des onglets, profils, redimensionnement et éditeur de coordonnées PDF.
* **Fiabilisation des calculs Paie & FODEC** :
  * Garde-fou dans l'import Excel PolyPaye contre les formules non cachées et les salariés horaires (reconstitution automatique du brut depuis la CNSS si incohérent).
  * Correction de la base FODEC (Code 1) en **HT hors FODEC** dans le calcul TVA et le recalcul FODEC.
* **Ouverture plein écran au premier plan** : la fenêtre principale s'ouvre maximisée et au premier plan immédiatement après la connexion.

### 18.4 Grilles de Salaires, Catégories, Échelons & Barème des Primes Daté
* **Grilles de salaires en matrice (`Catégories × Échelons`)** (*Déclarations → 💼 Paie & CNSS → 📊 Grilles de Salaires…*) :
  * Grilles **trans-dossier** (partagées entre tous les dossiers, sélectionnables dans la Fiche Dossier).
  * Génération automatique de la matrice selon le nombre de catégories et d'échelons saisis.
  * **Revalorisations datées multiples** : création de versions datées en pourcentage (`+ %`), montant fixe (`+ DT`) ou ressaisie manuelle intégrale.
  * **Avancement d'échelon par ancienneté** : suivi de l'ancienneté dans l'échelon précédent, détection automatique des salariés éligibles et passage en 1 clic (**⚡ Avancer tous les éligibles**).
* **Barème des primes commun & daté** :
  * Valeurs communes à toutes les catégories, indexées à une date d'effet, modifiables en `%`, `+ DT` ou manuellement.
  * Paramétrage individuel par prime : **Assujettie CNSS** (oui/non) et **Imposable IRPP** (oui/non), appliqué automatiquement dans le calcul de la paie (CNSS salariale/patronale, Salaire Imposable, IRPP/CSS et Net à payer).
* **Application automatique à la date d'effet** : lors du chargement ou recalcul d'un mois de paie, la version de grille et le barème des primes actifs à cette date s'appliquent automatiquement (sans modifier les mois antérieurs).

### 18.5 Congés Payés, Absences Exceptionnelles Payées & Paramétrage Paie par Dossier
* **Module Congés & Absences** (*Déclarations → 💼 Paie & CNSS → 🌴 Congés Payés & Absences Exceptionnelles…* ou depuis la barre d'outils du Journal de Paie) :
  * **Calcul automatique du solde de congés** par salarié : *Report initial + Acquis mensuel* (avec majoration d'ancienneté Art. 115 Code du Travail) *− Congés pris = Solde restant*.
  * **Saisie séparée** des congés annuels (déduits du solde) et des **absences exceptionnelles payées** (*Mariage 3 j, Naissance 2 j, Circoncision 1 j, Mariage enfant 1 j, Décès proche 3 j, Décès frère/sœur 2 j, Autre absence payée*) qui maintiennent le salaire **sans** déduire le solde, ainsi que des absences sans solde.
  * **Calcul automatique des jours travaillés** (`Base − Fériés − Congés − Abs. Payées − Abs. Non Payées`) et affichage des rubriques distinctes (*Indemnité Congés Payés*, *Absences Exceptionnelles Payées*, bandeau *Solde Congés*) sur le bulletin PDF.
* **Paramétrage Paie & CNSS par dossier** (Fiche Société) : choix individuel du **Régime horaire (48h / 40h)**, de la **Base jours / Calendrier**, de l'**IRPP cumulatif annuel** et de la **Grille de salaires** par défaut.

### 18.6 TCL (350 Municipalités), Rapprochement TEJ, Journal d'Audit & PDF Arabe
* **350 municipalités officielles tunisiennes** classées par 24 gouvernorats (avec code commune et gouvernorat), gestion **Établissement principal / secondaire**, et défalcation TCL officielle **Page 11 — Section 1 (Superficie m²)** & **Section 2 (CA Local 0,2 % + Export 0,1 %)**.
* **Rapprochement TEJ amélioré** : validation rapide par ligne en double-clic, contrôle strict même fournisseur et date retenue ≥ date facture, rapprochement des factures < 1 000 DT, et impression PDF du détail des bénéficiaires RS.
* **Journal des transactions utilisateurs** : suivi complet des actions avec accès aux transactions personnelles par défaut (ou vue globale selon droit accordé).
* **Sous-menus Studio Interface** (*Outils → Studio Interface*) et **support complet des caractères arabes** dans les exports PDF (contrats de location, retenues à la source, historiques).

---

## 19. Nouveautés de la Version 1.0.0-beta.2

### 19.1 Déclaration Rectificative Mixte TEJ (`Ajouter` + `Modifier` + `Supprimer`)
* **Mode `🔀 Mixte` dans l'export TEJ** (*Acte `1 - Rectificatif`*) : permet de combiner dans un **seul fichier XML TEJ** des certificats à ajouter (`<AjouterCertificats>`), à modifier (`<ModifierCertificats>`) et à supprimer (`<SupprimerCertificats>`), générés dans l'ordre strict imposé par le schéma XSD officiel TEJ.
* **Colonne `⚡ Action Rectif.`** : affichée automatiquement en mode Mixte pour choisir l'action ligne par ligne, avec pré-sélection intelligente (`Modifier` pour les certificats déjà déclarés, `Ajouter` pour les nouveaux), contrôles d'avertissement par ligne, sauvegarde dans l'état du dialogue et restauration automatique lors de la réouverture d'un XML multi-blocs.

### 19.2 Intégration TEJ depuis l'État Enregistré & Fiabilisation Import TEJ
* **Intégration sans fichier XML sur disque** : depuis le Tableau de bord TEJ (*Intégrer dans Retenues*), si le fichier XML n'est plus sur le disque, l'application peut reconstruire et intégrer automatiquement les certificats à partir de l'état enregistré (`tej_export_state.json`).
* **Double rôle Bailleur / Fournisseur & priorité XML** : une facture d'achat chez un tiers qui est aussi bailleur conserve son code et son taux d'achat (ex. `1 %` Case 29) sans basculer en loyer (`10 %` Case 5) ; lors d'un import XML en fusion, le code et le taux du XML sont appliqués prioritairement.
* **Prise en charge des certificats saisis manuellement sur le portail TEJ** : une fois importés (via XML/Excel TEJ), leurs références sont reconnues comme déjà déclarées pour éviter les doublons en rectificative.

### 19.3 Anti-Doublons Tiers Trans-Dossier
* **Détection unifiée avant création (`find_existing_tiers`)** : lors des imports TEJ, création/fusion de tiers, contrats de location et paie, tout tiers déjà présent sur un autre dossier est reconnu par **MF racine normalisé** (y compris zéros initiaux), **CIN** ou **nom normalisé**, puis **rattaché automatiquement** au dossier courant sans créer de doublon.

### 19.4 Primes par Convention Collective & Formules Tunisiennes Configurables
* **Barèmes de primes liés à la convention collective** : les barèmes de primes sont associés à la convention collective et restent indépendants des augmentations annuelles de la grille de salaires (ex. grille +5 %/an avec primes fixes).
* **Configuration complète des formules de calcul des primes** (*Paramètres → Paie & Calendrier → Primes*) : pour chaque prime (*Transport, Présence, Panier, Lait, Salissure, Outillage, Fonction, Rendement, Logement…*), choisissez :
  * le **mode de calcul** : *Prorata jours payés*, *Jours travaillés uniquement* (exclut congés et fériés), *Journalier travaillé* (montant × jours travaillés, ex. prime de lait / panier sans congés ni fériés) ou *Forfait fixe mensuel* ;
  * le régime **Assujettie CNSS** (oui/non) et **Imposable IRPP** (oui/non).

---

## 20. Nouveautés de la Version 1.0.0-rc.1

### 20.1 Barre de Menus Métier, Import Excel Simple Factures (FODEC & Contrôle d'Écarts) & Fiabilisation Paie RC1
* **Nouvelle barre de menus métier (8 menus)** : `Fichier`, `Fiscalité`, `Paie & RH`, `Trésorerie`, `Tiers`, `Pilotage`, `Administration` et `Aide` — accès direct en un clic aux modules quotidiens.
* **Import Excel Simple des Factures (Achats & Ventes) + Fichier exemple `.xlsx`** : en plus du modèle PolySoft (`Classeur1.xlsx`), import 1 ligne = 1 facture avec téléchargement d'un modèle exemple, gestion complète du **FODEC 1 %** (intégré à la base TVA 19 % / 13 % / 7 %), anti-doublon, création automatique des Tiers et **colonne Contrôle des écarts TVA/TTC** (tolérance d'arrondi ≤ 0,010 D, choix de conserver Excel ou recalculer auto).
* **Paie & Conventions Collectives finalisées (RC1)** : alerte d'avancement d'échelon dans le Journal de Paie avec rattrapage multi-échelons à la version datée exacte, revalorisation multi-grilles (convention ou toutes conventions), `Tiers.salaire_brut_mensuel` exact pour les salariés horaires/journaliers, et sauvegarde des heures réelles (8 h/jour).

---

### 20.2 Rappel — Version 1.0.0-beta.7

### 20.1 Paie Horaire & Journalière, Conventions Collectives (1 à 3 Grilles) & Primes sur Fiche Salarié
* **Paie Horaire (`DT/h`) et Journalière (`DT/j`) aux heures/jours réels** : prise en charge complète des 3 modes de rémunération (*Mensuel*, *Journalier*, *Horaire*) dans la fiche salarié, le journal de paie (base **8 h/jour réel** : 192 h à 216 h selon le calendrier du mois, avec saisie manuelle des heures travaillées) et le bulletin de paie PDF.
* **Conventions Collectives à 1, 2 ou 3 grilles + Primes intégrées** : gestion centralisée dans *Conventions Collectives, Grilles & Augmentations* regroupant jusqu'à 3 grilles (*Mensuelle*, *Journalière*, *Horaire*) et le barème daté des primes & indemnités partagé au sein de chaque convention, avec routage automatique par mode de paie et conversion d'unité en repli.
* **Lien Société → Convention Collective** : sélection directe de la convention collective dans la fiche société (avec aperçu des unités configurées).
* **Primes & Indemnités individuelles sur la Fiche Salarié** : bouton dédié `🎁 Primes & Indemnités…` dans l'onglet *Paie & IRPP* de chaque salarié (synchronisation bidirectionnelle avec les 5 rubriques et `primes_salarie`), tandis que *Paramètres → Paie & CNSS* conserve uniquement le *Catalogue Primes & Indemnités* global.

---

### 20.2 Rappel — Version 1.0.0-beta.6

### 20.1 Moyens de Paiement Unifiés, Brouillon TEJ en Base & Règlement Multi-Mois
* **Moyens de paiement (menu déroulant + Espèces)** : sélection du moyen (**Chèque**, **Espèces**, **Traite**, **Virement**) via un menu déroulant unique, affichage et imputation des avoirs dans *Factures ouvertes*, et annulation automatique du règlement sur les factures lorsqu'un paiement est supprimé de l'Historique.
* **Brouillon TEJ en base de données** : persistance directe dans `declarations_mensuelles.tej_draft_state_json` (partagé entre tous les postes réseau / Tailscale et sauvegardé avec la base).
* **Règlement groupé multi-mois** : nouvelle option *« Inclure factures impayées des mois précédents »* pour imputer un avoir courant sur des factures antérieures.
* **Dépôts TEJ importés** : reconstitution exacte des certificats confirmés au double-clic dans le Tableau de bord TEJ et protection stricte des loyers non déposés contre le backfill.

---

### 20.2 Rappel — Version 1.0.0-beta.5

### 20.1 Avoirs, Règlement Groupé, Historique Paiements & Tailscale IPv6
* **Avoirs dans Export TEJ** : détection automatique des avoirs fournisseurs avec fenêtre dédiée de déduction persistante (état de session + restitution XML), bascule Rectificative automatique (`Modifier` / `Supprimer` / `Mixte`) et distinction claire entre brouillon XML non déposé et dépôt TEJ confirmé.
* **Règlement groupé enrichi** : affichage et déduction complète des avoirs (net à payer, RS nette, impression Chèque/Traite/Virement), saisie manuelle de la RS sur factures `< 1 000,000 DT` (colonne éditable + bouton *Appliquer RS*).
* **Historique & Relevé Débit/Crédit** : affichage dans l'Historique des paiements de tous les règlements enregistrés (Espèces, Virement, Chèque, Traite, Carte) et modification/suppression d'un règlement par double-clic directement depuis le Relevé Débit/Crédit d'un tiers.
* **Réseau & Import Excel** : ajout de la plage **Tailscale IPv6 (`fd7a:115c:a1e0::/48`)** dans `pg_hba.conf` et correction des champs ORM TFP/FOPROLOS dans `import_excel.py`.

---

### 20.2 Rappel — Version 1.0.0-beta.4

### 20.1 Audit Logique & Sécurité (Passes 2 & 3 — 337 tests verts)
* **Sécurité & Verrouillage** : contrôle d'accès *fail-closed* en lecture seule, protection `require_write` sur le workflow de validation, les charges diverses et les paramètres de primes, verrouillage strict des déclarations `VALIDEE`/`PAYEE` sur la saisie/import de factures, la TVA, le timbre et le FODEC, masquage de `reset_code` dans le journal d'audit et détection automatique des mises à jour bêta Velopack.
* **Paiements, Sage 100 & Intégrité Base** : correction du bloc Tiré/Bénéficiaire sur Traites, écritures comptables tunisiennes SCE équilibrées (`4366619`/`4366613`/`4366607`, `665400`), export Sage 100 sans `DetachedInstanceError`, fusion/réindexation Tiers sur les 10 tables liées et restauration de sauvegarde dossier sans conflit de clés étrangères.
* **Bénéficiaires RS, Paie & États PDF** : correction de la recherche Bénéficiaires RS, filtrage anti-double-comptage rectificatif sur `etat_annuel` et `fiche_beneficiaire`, ajout du Timbre fiscal dans le PDF récapitulatif, fiabilisation du recalcul des paies suivantes et du 13e mois, et sauvegarde correcte du taux TVA `0%`.

---

### 20.2 Rappel — Version 1.0.0-beta.3 (TEJ & Fiabilisation)

### 20.1 Circuit de Validation TEJ & Exclusion Stricte des Salaires (Codes 1, 2, 3)
* **Propagation automatique de l'Accusé PDF TEJ** : l'import d'un Accusé de Dépôt PDF (ou la confirmation manuelle avec N° de confirmation) passe immédiatement les retenues éligibles en **`✅ Déposé sur TEJ`** (badge global + colonne **`Statut TEJ`** dans l'onglet *Retenues*), avec **rattrapage automatique au démarrage** pour tous les anciens dépôts déjà confirmés.
* **Retenues sur salaires strictement hors TEJ** : les Codes **1** (IRPP salaires), **2** (salaires étrangers) et **3** (CSS salaires) sont exclus de l'export XML TEJ et du marquage TEJ, et s'affichent **`📋 Décl. Employeur`** (déclarés uniquement dans la Déclaration Mensuelle et l'Annexe 1 de la Déclaration Employeur).

### 20.2 Audit & Fiabilisation Générale du Logiciel (337 tests 100 % verts)
* **Fiscalité mensuelle & Workflow** : fiabilisation de la sauvegarde manuelle TVA (format décimal français), de la validation (`VALIDEE`) et du paiement (`PAYEE`), du verrouillage en lecture seule après validation, de la TFP avec avance formation (couverture à 100 %), de la TCL exportateurs totaux, du Droit de consommation et de la cohérence du PDF DGI (Pages 5, 8 et 9).
* **RS, TEJ, Factures, Loyers & Tiers** : normalisation uniforme `%`/décimal des taux RS sur `Tiers` et `RetenueDetail`, correction de l'export TEJ Loyers (codes `RS1`), respect du mode « Retenues saisies », déduction exacte des avoirs dans le solde Tiers, exclusion des certificats annulés et nettoyage automatique des loyers résiliés.
* **Paie, CNSS DS, Congés, IRPP/IS & Déclaration Employeur** : anti-double-comptage des rectificatives sur tous les cumuls annuels (`active_declarations_for_year`), préservation des primes non imposables dans le Net à payer, liquidation IRPP décembre pour les salariés entrés en cours d'année, assiette CNSS trimestrielle hors primes exonérées, calcul mensuel exact du solde de congés (Art. 115), plafond légal 4 enfants combiné sur les étudiants (Art. 40), import Résultat Comptable vers IRPP/IS et suppression du double comptage de la masse salariale dans le RECAP Employeur.
