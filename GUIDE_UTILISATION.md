# 📖 Guide d'Utilisation Complet & Manuel de Référence — GestionERP Tunisie v1.9.0-beta.3 (Édition Qt)

> **Public cible :** Directions générales, commerciaux, responsables production, directions financières, comptables et cabinets d'expertise comptable en Tunisie.  
> **Périmètre :** Suite ERP complète — **Gestion Commerciale, Stock & Production** (Devis, BC, BL/BR, Retours, Factures, Avoirs, CMUP/FIFO/LIFO, BOM/OF, Tarifs, Commissions, Remises en Banque), **Caisse Tactile (POS) Hors-Ligne & Liquidité Multi-Magasins**, **Comptabilité Générale (SCE Tunisie)**, **Déclarations Mensuelles DGI & TEJ**, **Paie & RH (CNSS · IRPP · CSS)**, **Moyens de paiement**, **Contrats de location** et **Recouvrement & Contentieux (Loi n° 2024-41)**. *(Anciennement GestionDéclarations.)*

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
17. [Notes de Version (v1.9.0-beta.3 & Historique)](#17-notes-de-version-v190-beta3--historique)
18. [Gestion Commerciale, Stock, Production, POS Tactile & Comptabilité SCE (Nouveautés v1.9.0-beta.1)](#18-gestion-commerciale-stock-production-pos-tactile--comptabilité-sce-nouveautés-v190-beta1)
19. [Nouveautés v1.9.0-beta.2 & v1.9.0-beta.3 (Sage 100 Lots 1–3, POS Multi-Sociétés & Pack Restauration)](#19-nouveautés-v190-beta2--v190-beta3-sage-100-lots-13-pos-multi-sociétés--pack-restauration)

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

### 1.4 Connexion réseau, Service PostgreSQL & Accès distant (Tailscale)
* **Mode Serveur / Client réseau** (*Administration → 🗄️ Connexion base de données & Service PG…*) : permet de partager la même base PostgreSQL sur le réseau local ou à distance.
* **Service Windows PostgreSQL** : démarre automatiquement la base au démarrage de Windows sans garder l'application ouverte sur le poste serveur.
* **Accès distant sécurisé via Tailscale (IPv4 + IPv6)** : le poste serveur autorise automatiquement les plages Tailscale (`100.64.0.0/10` et `fd7a:115c:a1e0::/48`) dans `pg_hba.conf` avec authentification `scram-sha-256` et mot de passe réseau chiffré (Fernet).

---

## 2. Interface, Navigation, Thèmes & Multilingue (FR / AR / EN)

### 2.1 Découpage de la fenêtre principale
1. **Barre de menus supérieure (8 menus métier)** : *Fichier* *(sauvegarde, PDF, exports, import Excel, sauvegarde/restauration société)*, *Fiscalité* *(déclaration mensuelle, TEJ, IRPP/IS, Déclaration Employeur, État de résultat, Immobilisations, Charges diverses)*, *Paie & RH* *(saisie paie, conventions/grilles, congés/absences, CNSS trimestrielle, imprimés salariés)*, *Trésorerie* *(moyens de paiement Chèques/Espèces/Traites/Virements, contrats & échéancier de loyers)*, *Tiers*, *Pilotage* *(tableau de bord annuel, échéances, recherche globale)*, *Administration* *(paramétrage fiscal, paie & CNSS, connexion DB, langue, utilisateurs, studio UI)* et *Aide*.
2. **Barre latérale gauche (repliable)** : accès direct aux 9 modules (*Sociétés*, *Retenues*, *TFP / FOPROLOS*, *Droit Conso.*, *TVA*, *Autres taxes CA*, *Factures*, *Taxes Munic.*, *Récapitulatif*). Seules les taxes activées sur la déclaration courante s'affichent. *Les Contrats de location sont accessibles depuis **Trésorerie → 🏠 Contrats de Location** ou depuis l'onglet **🏢 Sociétés**, voir §8.*
3. **Bandeau d'en-tête** : affiche le nom de la société active, la période (`MM/AAAA`), les boutons **◀ / ▶** (mois précédent / suivant) et le bouton **🌙 / ☀️** (bascule **Mode Clair par défaut** / Mode Sombre).
4. **Barre d'état inférieure** : affiche le **statut** de la déclaration, le **Net à payer total (D)** recalculé en direct, et le moteur DB actif.

### 2.2 Changement de langue (Français / العربية / English)
1. Ouvrez **Administration → 🌐 Langue / اللغة / Language**.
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

### 3.3 Permissions granulaires & Journal des Transactions Utilisateurs
* **Droits fins par dossier, onglet et module** (*Administration → 👤 Utilisateurs & Sécurité*) : choisissez un profil prédéfini (*Complet*, *Comptable / Saisie*, *Facturation uniquement*, *Paie & RH uniquement*, *Consultation seule*) ou ajustez chaque onglet/module en **Lecture/Écriture**, **Lecture seule** ou **Pas d'accès**. En lecture seule, tous les dialogues restent consultables tout en verrouillant les actions d'écriture.
* **Journal des Transactions Utilisateurs** (*Administration → 📜 Journal des transactions utilisateurs…*) : trace les créations, modifications (diffs **Avant / Après**), suppressions, connexions, exports et sauvegardes, avec filtres par utilisateur, module, société et période, et **export CSV, Excel (`.xlsx`) et PDF**.

---

## 4. Gestion des Sociétés, Notes & Sauvegarde/Restauration (`.gdbackup`)

### 4.1 Création et paramétrage d'une société
1. Ouvrez l'onglet **🏢 Sociétés** puis cliquez sur **➕ Nouvelle société**.
2. Remplissez les champs clés :
   * **Nature du dossier** : **🏢 Personne Morale (PM)** ou **👤 Personne Physique (PP)** + option **🌐 Télédéclaration** (détermine automatiquement le délai légal des échéances : **20** du mois suivant en télédéclaration PM, **28** en dépôt papier PM, **15** pour PP).
   * **Raison sociale**, **Matricule Fiscal** (`1234567A/A/M/000`), **Code TVA**, **Code catégorie**, **Registre de commerce**.
   * **Type d'activité** : *Industrie* (TFP `1%` + FODEC `1%` sur ventes) ou *Commerce / Services* (TFP `2%`, sans FODEC).
   * **Coordonnées** : adresse, ville, téléphone, email.
   * **Taux Accident de Travail (AT %)** : propre à chaque dossier (variable selon le secteur d'activité). Il s'ajoute automatiquement au taux de CNSS patronale global défini dans *Administration → 💼 Paie & CNSS*.

### 4.2 Notes libres sur chaque déclaration
* Dans le tableau **Déclarations** de l'onglet Sociétés, une colonne **📝** signale les déclarations comportant une note (survolez l'icône pour lire le texte en infobulle).
* Cliquez sur une déclaration puis sur le bouton **📝 Notes** pour saisir ou modifier vos observations internes (ex. *« Crédit TVA vérifié, attestation exonération N°124 »*).

### 4.3 Sauvegarde intégrale et transfert multi-postes (`.gdbackup` v2.1)
* **Exporter une société** : *Fichier → Sauvegarder société* (ou bouton Exporter). L'archive `.gdbackup` **v2.1** inclut l'intégralité du dossier : société, déclarations, taxes, factures d'achat/vente, retenues détaillées, tiers associés, contrats/augmentations/échéances de loyers, IRPP/IS, état de résultat, immobilisations, charges diverses, grilles salariales/primes/augmentations, congés & absences, ainsi que les comptes, banques, échelonnements et documents de paiement.
* **Restaurer une société** : *Fichier → Restaurer société*.
  * Si la société n'existe pas encore : restauration directe complète.
  * Si le matricule fiscal existe déjà : 3 choix sécurisés — **Remplacer** (purge propre en cascade + réimport), **Créer une copie** (nouveau MF et nom suffixé `(Copie)`), ou **Annuler**.

### 4.4 Sauvegarde automatique planifiée (`.gdbackup` v2.1)
* Ouvrez **Fichier → ⏱️ Sauvegarde automatique…** pour activer la sauvegarde automatique de tous vos dossiers à la fermeture de l'application vers un répertoire local, OneDrive ou réseau.
* Définissez le nombre d'archives à conserver par société (ex. `10 archives`) : la **rotation automatique** supprime les fichiers les plus anciens afin de maîtriser l'espace disque. Le bouton **▶ Sauvegarder maintenant** permet un déclenchement immédiat.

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

### 6.4 Import Excel Simple, Règlement groupé & Immobilisation en 1 clic
* **Import Excel Simple** (*Fichier → 📥 Importer depuis Excel…* ou depuis l'onglet *Factures*) : en plus du format PolySoft (`Classeur1.xlsx`), importez un tableau simple **1 ligne = 1 facture** (Achats ou Ventes) avec téléchargement d'un **fichier exemple `.xlsx`**, support complet du **FODEC 1 %**, anti-doublon, création automatique des tiers et **contrôle des écarts TVA/TTC**.
* **Règlement groupé multi-factures & RS partielle** : sélectionnez plusieurs factures (et avoirs) d'un fournisseur avec répartition FIFO automatique. En cas de **règlement partiel**, la retenue à la source globale est automatiquement **proratisée** au montant effectivement versé, et le suivi cumulé calcule la **RS résiduelle exacte** lors du paiement du solde.
* **Immobilisation en 1 clic** : à l'enregistrement d'une facture d'achat classée en *Immobilisation / Équipement*, l'application propose de créer automatiquement la fiche dans **Fiscalité → 🏗️ Immobilisations & Amortissements** (`HT + TVA non déductible`, liée à la facture) pour que les dotations 681 soient déduites du Résultat et de la Marge nette.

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

### 12.6 Conventions Collectives, Congés Payés & Check-list de Clôture Annuelle
* **Conventions Collectives, Grilles & Augmentations** (*Paie & RH → 📜 Conventions Collectives…*) : gérez jusqu'à **3 grilles** par convention (*Mensuelle*, *Journalière*, *Horaire*) + un barème daté des primes, appliquez des revalorisations collectives ou individuelles (régimes **48h / 40h**) et suivez l'**avancement d'échelon** directement dans le Journal de Paie.
* **Congés Payés & Absences Exceptionnelles (Art. 115)** (*Paie & RH → 🌴 Congés Payés…*) : calcul automatique des droits acquis selon l'ancienneté (arrêt automatique à la `date_sortie`), couplage *Payée / Déduit solde congés*, et report direct dans le pointage mensuel.
* **Check-list de Clôture Annuelle** (*Pilotage → ✅ Check-list de clôture annuelle…*) : synthèse en un coup d'œil de l'avancement de l'exercice (**12 déclarations mensuelles**, **dépôts TEJ**, **Paie & 4 trimestres CNSS**, **Immobilisations / dotations 681 + factures immo non inscrites**, **État de résultat** et **IRPP/IS**) avec boutons d'accès rapide **Ouvrir →**.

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

### 15.3 Studio Interface & Coordonnées PDF
* Accessible depuis **Administration → 🎨 Studio Interface & Coordonnées PDF** : permet de personnaliser les champs affichés dans les formulaires, d'ajuster visuellement les **coordonnées d'impression PDF** sur les templates officiels et de réorganiser la barre latérale.

---

## 16. FAQ & Dépannage Avancé

| Question / Problème | Explication & Solution |
|---|---|
| **Le net à payer d'une facture d'achat est inférieur au Total TTC** | Normal lorsqu'une **Retenue à la source** s'applique : `Net à payer = Total TTC − RS`. La RS est reversée au Trésor via la déclaration mensuelle. |
| **Un certificat TEJ n'est pas rapproché automatiquement** | Le rapprochement automatique exige désormais une correspondance entre `N° Facture` et `N° chez le déclarant (num_cert)`. Vérifiez le numéro ou utilisez **Lier manuellement**. |
| **Le CIN d'un tiers ne s'affiche pas sur 8 chiffres** | Ouvrez la fiche du tiers : le champ CIN complète automatiquement à gauche par des `0` sur 8 chiffres (`zfill(8)`). Pour un import massif, utilisez **📥 MAJ TEJ**. |
| **Certains champs d'une nouvelle version semblent manquer en base** | Redémarrez simplement l'application : `_migrate_new_columns()` ajoute automatiquement toutes les colonnes manquantes sur SQLite et PostgreSQL. |
| **Comment diagnostiquer une erreur technique ?** | Menu *Administration → Diagnostic & Logs → Voir les erreurs* ou *Ouvrir dossier logs* pour consulter la trace complète. |
| **Comment supprimer les trous dans les IDs des tiers ?** | Dans *Tiers → Tous les tiers (`Ctrl+T`)*, cliquez sur **🔢 Renuméroter IDs** (met à jour toutes les clés étrangères de façon atomique). |
| **Comment gérer 1 retenue à la source couvrant plusieurs factures ?** | Dans *🔍 Rapprochement TEJ*, sélectionnez les factures avec `Ctrl+Clic` + le certificat global puis cliquez **Lier manuellement**. Chaque facture calculera automatiquement sa **quote-part proportionnelle de RS** dans son onglet *💳 Règlement*. |
| **Pourquoi mes achats d'équipements n'apparaissent pas en charge directe dans l'État de Résultat ?** | En comptabilité (SCE), une immobilisation s'amortit sur sa durée de vie. Importez-la dans *🏗️ Immobilisations & Amortissements* : seule la **dotation annuelle (681)** est imputée en charge. |
| **Un tiers est à la fois client et fournisseur (ou salarié et client) : faut-il créer 2 fiches ?** | Non. Ouvrez sa fiche et cochez les rôles voulus dans **Rôles cumulés** (§7.2). La même fiche apparaît alors dans les Achats, les Ventes et/ou la Paie. |
| **Je ne vois pas les onglets Fiscalité et Factures sur une fiche salarié** | Normal pour un **salarié uniquement**. Cochez le rôle *Client* ou *Fournisseur* si ce salarié a aussi des factures. |
| **Un salarié parti continue d'apparaître dans la paie** | Dans sa fiche (*💼 Paie & IRPP*), décochez **Salarié actif** et renseignez la **Date de sortie** : il ne sera plus pré-chargé à partir du mois suivant. |
| **L'IRPP calculé dans la paie ne correspond pas à mon journal de paie** | Vérifiez la situation familiale et les abattements de la fiche salarié, ainsi que le barème des *Paramètres*. Vous pouvez toujours **saisir l'IRPP / la CSS manuellement** dans la grille : la valeur est conservée. |
| **Où sont passés les Contrats de location ?** | Ils ont été retirés de la barre latérale : accessibles directement depuis **🏢 Sociétés → 🏢 Contrats de location** ou **👤 Retenues → 🏢 Contrats Location**. La synchronisation des loyers vers les retenues reste automatique. |
| **Comment déclarer des revenus fonciers ou un salaire perçu par un exploitant PP ?** | Dans *IRPP / IS*, régime **IRPP**, section **💼 Revenus hors activité** : saisissez les montants bruts, les abattements légaux sont appliqués automatiquement. |

---

## 17. Notes de Version (v1.9.0-beta.1 & Historique)

### 17.0 Version 1.0.0-rc.6 (Release Candidate 6 — Module Recouvrement & Contentieux Complet, Palette Ctrl+K & UX)
* **Module Recouvrement & Contentieux (Trésorerie → ⚖️ Recouvrement & Contentieux…)** :
  * **Conformité juridique tunisienne (Loi n° 2024-41 / BCT / Code de Commerce)** : gestion dédiée des **Chèques impayés** (N° normalisé 7 chiffres, classification automatique `CNP / ANR` Art. 410 ter vs `Papillon de rejet` Art. 410 bis, seuil pénal > 5 000 DT & plafond 30 000 DT post-02/02/2025, suivi préavis BCT 7 jours ouvrables, prescriptions 6 mois / 3 ans / 15 ans) et des **Traites impayées** (Avis, Protêt Huissier, Injonction de payer, prescriptions 1 an / 3 ans).
  * **Workflow guidé cliquable (6 étapes)** (`Impayé → Relance → MDM → Amiable / SRC → Judiciaire → Réglé`), **intérêts légaux BCT (8 %/an)** titre par titre avec décompte complet, **multi-paiements & remises** avec annulation titre par titre, synchronisation automatique avec les factures de vente et `CpDocument`, **échéanciers structurés** avec détection automatique de **rupture d'accord**, **relances WhatsApp / SMS / E-mail (FR / AR / Bilingue)** et **15 modèles PDF A4 officiels** (dont Quittance et **Attestations de paiement FR / AR `شهادة خلاص` / Bilingue** multi-sociétés avec aperçu A4 natif).
  * **Pilotage, Inventaire physique & Qualité** : Tableau de bord KPI cliquable (Interne vs SRC vs Judiciaire + graphique encaissements 6 mois), **inventaire physique par boîte** (pointage 7 chiffres, correction 1 clic, **PV d'inventaire A4**), sorties/retours pour signature certificat (alerte ≥ 3 j), **remises en caisse** avec validation agent & bordereau PDF, **export Excel Balance âgée** (4 feuilles), paramètres configurables par société, anti-doublon strict `(N° titre + Banque + Débiteur)` et **audit de cohérence en 1 clic** avec journal dédié.
* **Productivité globale & Ergonomie** : **Palette globale rapide `Ctrl+K`** (Factures, Tiers, Salariés, Loyers, Recouvrement), badge proactif d'alertes Recouvrement dans la barre d'état principale, effacement automatique de `0,000` à la saisie dans les champs numériques (`MoneySpinBox`), compatibilité `pypdf 7.0.0` et **380+ tests automatisés verts**.

### 17.0 Version 1.9.0-beta.1 (Bêta 1 — Suite GestionERP Tunisie complète)
* **Nouveau nom officiel : `GestionERP Tunisie`** (l'identifiant technique `GestionDeclarations` est préservé pour la compatibilité transparente des bases `%APPDATA%\GestionDeclarations` et des mises à jour Velopack).
* **Pack Gestion Commerciale, Stock & Production** : cycle intégral Achat & Vente (`Devis → BC → BL/BR → Facture → Avoir` + **Bon de Retour Client `BRV-`**), immuabilité des factures validées/déclarées, pont DGI & Comptabilité SCE, règlements bidirectionnels `BC ↔ BL/BR ↔ Facture` + fenêtre **💰 Détail Paiements**, recherche & création directe de Client/Fournisseur depuis le document, suspensions TVA/FODEC avec contrôle d'expiration, pièces jointes par ligne d'article + **Scan Windows WIA multi-pages PDF**, valorisation **CMUP / FIFO / LIFO**, **Kardex PDF**, **Bons de Transfert inter-magasins**, **Listes de Prix & Promotions**, **Souches de numérotation**, **Commerciaux & Commissions**, et **Bordereaux de Remise en Banque** liés au **Recouvrement**.
* **Contrôles Industriels & 4 Rôles RBAC métier** : profils dédiés **Commercial**, **Responsable Production**, **Direction Financière / Financier** et **Comptable / Saisie** ; lancement OF depuis BC + synchronisation auto BC → OF ; demande d'autorisation **Commercial → Responsable Production** pour modifier un BC avec OF (protection du reliquat non livré sur BC `PARTIEL`) ; blocage du lancement production (< 30 % payé) et de la livraison BL (< 100 % payé) sauf **Double Visa Commercial + Direction Financière** (+ PDF).
* **Modèle de Facture PDF personnalisable** (*Administration → 🎨 Modèle de Facture*) : styles *Moderne / Classique / Compact*, logo, couleur, pleine page A4, récapitulatif TVA par taux (19 % / 13 % / 7 % / 0 %), tableau du détail des règlements effectués + reste à payer, RIB, conditions de paiement, pied de page légal et filigrane automatique.
* **Caisse Tactile (POS) Hors-Ligne, Liquidité Multi-Magasins & Comptabilité Générale SCE** : caisse POS autonome SQLite avec synchro auto, circuit Caisses POS → Caisse Principale → Validation Direction Financière, Comptabilité SCE complète (OD auto, lettrage, Journal, Grand Livre, Balance 6 colonnes, Bilan NCT 01, clôture) et accès par module dès la connexion (`--hub`, `--pos`, `--module=…`). **418+ tests automatisés verts.**

### 17.1 Version 1.0.0-rc.5 (Release Candidate 5 — Audit intégral des logiques métier : 47 correctifs)
* **Fiscalité mensuelle & Facturation** : conservation des bases d'avoirs achat importés en négatif, séparation `ventes_suspens`/`ventes_export` et synchronisation automatique du Timbre Fiscal et du Classeur1, TCL Export à `0,1 %` dans `calculate_total()`, plafond d'avance TFP basé sur **N-1** (Décret 2009-292), proratisation FODEC multi-taux et bornage `>= 0`, validation autorisant la TVA négative en cas d'avoirs majoritaires.
* **TEJ, Retenues à la Source & Paiements** : correction du taux **0,5 % (Code 30)** (seuil `>= 0.5`), cohérence complète **Code 33 (RS 25 % sur TVA)** + import XML `RSTVA25`, réalignement `DGI_TO_TEJ_OPERATION` ↔ `op_to_dgi`, proratisation Cas B et solde final exact sur règlements partiels multiples, seuil 1 000 DT évalué sur le paiement global, exclusion des certificats `Annulé` dans les PDF et déduplication historique `cheque_printer`.
* **Paie, CNSS, Congés & Comptabilité annuelle** : IRPP cumulatif Formule 2 au préchargement et en fiche ligne, conservation des heures sup et taux horaire Art. 90 invariant en mode `JOURNALIER`, préservation du sursalaire et primes individuelles, 13e/14e mois en 40h/en cours d'année, continuité du solde congés + jours ouvrables, déduction parents Art. 40-IV après frais pro, déduplication des loyers produits facturés, fusion Tiers atomique, catégorie Produits Financiers (75) et **374 tests verts (0 skipped)**.

### 17.2 Version 1.0.0-rc.4 (Release Candidate 4 — Audit intégral, Clôture Annuelle & Auto-Backup)
* **Audit complet & contre-audit (34 correctifs)** : déduction exacte des avoirs et suppression du double comptage TVA à l'import simple, rectificatives en chaîne (`MAX + 1`), préservation TVA FODEC & ventes Export/Suspension au recalcul TVA, anti-collision certificats TEJ entre fournisseurs, préservation du taux RS fournisseur et suivi cumulé des RS partielles, déliage FK avant suppression de factures, et cohérence `ANXEMP_1` / `RECAP_DEC_EMP` + Attestation CNSS P 02.
* **Nouvelles fonctionnalités métier** : **Check-list de Clôture Annuelle** (*Pilotage → ✅ Check-list de clôture annuelle…*), création automatique en 1 clic d'une fiche **Immobilisation** depuis une facture d'achat d'équipement, cohérence du timbre `1,000 DT` sur les échéances de loyers produits + anti-doublon ±15 jours sur augmentations automatiques, **Sauvegarde automatique `.gdbackup` v2.1** avec rotation (*Fichier → ⏱️ Sauvegarde automatique…*), et **Export Excel (`.xlsx`)** du Journal d'audit.
* **Sécurité, Mode Consultation & Packaging** : chiffrement Fernet du mot de passe réseau PG, réinitialisation mot de passe SMTP réparée, mode consultation (`require_write`) étendu à tous les dialogues, installateur Windows durci (`{autopf}` sans `users-modify`, arrêt ciblé de `postgres.exe`), CI GitHub Actions et **369 tests verts**.

### 17.2 Version 1.0.0-rc.3 (Release Candidate 3 — Thème clair, Sauvegarde v2.1 & Durcissement complet)
* **Mode Clair par défaut & Thème Clair/Sombre unifié** : passage en mode clair par défaut sur toute l'application, correction des palettes et contrastes sur plus de 40 écrans et dialogues, `refresh_theme()` sur les onglets fiscaux et helpers réutilisables (`btn_style`, `badge_style`, `make_kpi_card`).
* **Sauvegarde / Restauration Société v2.1 intégrale** : export et restauration complets incluant les 14 tables métier auparavant non couvertes (Contrats/Augmentations/Échéances de loyer, IRPP/IS, État de résultat, Immobilisations, Charges diverses, Grilles/Versions/Barèmes de primes/Augmentations, Congés & Absences, Comptes/Banques/Échelonnements/Documents de paiement) avec remappage complet des clés étrangères.
* **Fiabilisation fiscale, Paie & Paiements** : prorata automatique de la RS sur les règlements groupés partiels, propagation des modifications de chèques/traites/virements vers les factures d'achat liées, clonage générique complet des déclarations rectificatives, exclusion stricte des déclarations `ANNULEE` et des certificats TEJ `Annulé`, conversion unifiée Mensuel/Journalier/Horaire (`salaire_base_mensuel_equivalent`), et couplage cohérent des cases *Payée* / *Déduit solde congés*.
* **Sécurité, PostgreSQL & Architecture** : durabilité PostgreSQL restaurée (`fsync=on`, `synchronous_commit=on`, `full_page_writes=on`, `autovacuum=on`), verrouillage OTP anti-force brute, contrôle anti-suppression du dernier administrateur, permissions granulaires `require_feature(...)` par module, remplacement de `eval()` dans la calculatrice par un évaluateur AST, et découpage modulaire (`paie_engine.py`, `tej_dashboard_dialog_qt.py`, `tej_loyers_dialog_qt.py`). **366 tests automatisés verts**.

### 17.3 Version 1.0.0-rc.2 (Release Candidate 2 — Fiabilisation & Audit logique)
* **CNSS Trimestrielle (DS, PDF, TXT, Excel)** : correction du champ `total_brut` dans l'assistant rapide (montants complets dans le fichier DS et les états PDF/Excel), exclusion effective des primes exonérées de CNSS (`taux_cnss`), mode CD sur le bouton PDF et harmonisation LF 2025/2026 (`9,68 %` / `17,07 %`).
* **Synchronisation fiscale automatique (Factures & Import Excel Simple)** : recalcul automatique de `TVA`, `TimbreFiscal`, `AutresTaxesCA` (FODEC) et `DeclarationMensuelle.montant_total` après import Excel simple ou suppression de factures ; respect de la TVA non déductible et des ventes spéciales ; droit de timbre toujours positif sur un avoir.
* **Export TEJ** : calcul exact du **Code DGI 33** (RS 25 % sur la **TVA** avec `<TaxeAdditionnelle Code="RSTVA25">`), catégories `PP`/`PM` alignées sur `Societe.nature_dossier` et `Tiers.type_personne`, loyers basés sur `ContratLocation.soumis_tva`/`taux_tva`, exclusion des certificats `Annulé`, ventilation multi-taux en Cas B et `<AnneeFacturation>` issu de la date réelle de facture.
* **Déclarations, Rectificatives & Moyens de paiement** : copie complète des rectificatives (Timbre + bases TVA achats & ventes spéciales), pré-remplissage du `reste_a_payer` lors des paiements partiels avec tolérance millime, et blocage anti-dépassement si l'affectation aux factures dépasse le montant du chèque/traite/virement/espèces.
* **Paie, Bulletins PDF, Congés, Grilles & Fiche Tiers** : pondération exacte des primes mensuelles et journalières sur les bulletins PDF, préservation du `13E_MOIS`/`14E_MOIS` et des heures saisies au recalcul, cumul IRPP filtré sur les déclarations actives, solde de congés initial exact, priorité uniforme des barèmes de primes par convention, et réinitialisation MF/TVA/RS lors de la navigation Précédent/Suivant dans la Fiche Tiers.

### 17.4 Version 1.0.0-rc.1 (Release Candidate 1)
* **Nouvelle barre de menus métier (8 menus)** : Fichier, Fiscalité, Paie & RH, Trésorerie, Tiers, Pilotage, Administration et Aide — accès direct en un clic à la Paie, aux Moyens de paiement, aux Loyers et au Pilotage.
* **Import Excel Simple des Factures (Achats & Ventes) + Fichier exemple .xlsx** : en complément du modèle PolySoft (Classeur1.xlsx), import 1 ligne = 1 facture avec téléchargement d'un modèle exemple prêt à remplir, gestion complète du **FODEC 1 %** (intégré à la base TVA 19 % / 13 % / 7 %), anti-doublon, création automatique des Tiers et **colonne Contrôle des écarts TVA/TTC** (tolérance d'arrondi <= 0,010 D + option conserver Excel ou recalcul auto).
* **Assistant Déclaration Trimestrielle CNSS** (*Paie & RH → Déclaration Trimestrielle CNSS*) : choix de l'année et du trimestre, synthèse en direct des 3 mois de paie mensuelle, contrôle CNSS et sélection par cases à cocher des fichiers à générer (Fichier magnétique DS, Bordereau CD PDF, Déclaration Manuelle PDF, Fiche de contrôle TXT, Excel) + bouton *Ouvrir le tableau détaillé*.
* **Workflow Rectificative sécurisé** : la création d'une déclaration rectificative est strictement verrouillée tant que la déclaration n'est pas **Validée et Payée** (barre de workflow et menu *Fiscalité*).
* **Connexion distante Tailscale (IPv4 + IPv6)** : ajout automatique de la plage Tailscale IPv6 (`fd7a:115c:a1e0::/48`) dans `pg_hba.conf` dès que `100.64.0.0/10` est configuré.

### 17.5 Versions 1.0.0-beta.5 à 1.0.0-beta.7
* **Paie Horaire (DT/h) et Journalière (DT/j) aux heures/jours réels** : prise en charge des 3 modes (*Mensuel*, *Journalier*, *Horaire*) dans la fiche salarié, le journal de paie (**8 h/jour réel** : 192 h à 216 h selon le mois, avec saisie manuelle des heures) et le bulletin de paie PDF.
* **Conventions Collectives (1 à 3 grilles) & Avancements d'échelon** : gestion par Convention Collective regroupant jusqu'à 3 grilles (*Mensuelle*, *Journalière*, *Horaire*) + barème daté des primes partagé, routage automatique par mode de paie, revalorisation multi-grilles, et **alerte d'avancement d'échelon** dans le Journal de Paie avec rattrapage multi-échelons à la version datée exacte.
* **Primes & Indemnités individuelles sur la Fiche Salarié** : bouton 🎁 Primes & Indemnités… dans l'onglet *Paie & IRPP* de chaque salarié (synchronisé avec les 5 rubriques), tandis que *Administration → Paie & CNSS* conserve le *Catalogue Primes & Indemnités* global.
* **Moyens de paiement unifiés & Espèces** (*Trésorerie → Moyens de paiement*) : sélecteur déroulant unique (*Chèque*, *Espèces*, *Traite*, *Virement*), imputation des avoirs dans *Factures ouvertes*, historique unifié et annulation automatique du règlement lors de la suppression.
* **TEJ & Règlement groupé** : brouillon TEJ stocké en base (`declarations_mensuelles.tej_draft_state_json`, partagé réseau/Tailscale), gestion des avoirs fournisseurs dans TEJ et le règlement groupé multi-mois, et saisie manuelle de RS sur factures < 1 000 DT.

### 17.6 Versions 1.0.0-beta.1 à 1.0.0-beta.4
* **Audit complet Sécurité & Logique (356 tests verts)** : droits *fail-closed* en lecture seule, verrouillage strict VALIDEE/PAYEE, écritures SCE équilibrées, export Sage 100 fiabilisé, fusion Tiers sur les 10 tables liées et restauration .gdbackup sans conflit FK.
* **Circuit TEJ complet** : propagation automatique des Accusés PDF TEJ (✅ Déposé sur TEJ), exclusion stricte des salaires (Codes 1, 2, 3 → 📋 Décl. Employeur), et déclarations rectificatives mixtes (Ajouter + Modifier + Supprimer).
* **Loyers, Congés, TCL & IRPP/IS** : contrats de location *Charges / Produits* avec échéancier (*Trésorerie*), module *Congés Payés & Absences Exceptionnelles* (Art. 115), 350 municipalités TCL + Page 11 PDF, Produits Fonciers/Financiers IS et anti-doublons Tiers trans-dossier.

### 17.7 Version 0.9.6
* **Impression Chèques, Traites (IORT — NT 112.23) & Ordres de Virement** avec affectation FIFO aux factures ouvertes et gestion des Banques & Comptes par dossier.
* **Module Paie conforme Code du Travail (Art. 143/144/145)** : régimes 48h / 40h, clôture séquentielle, Livre de Paie & Fiches de Paie PDF, IRPP cumulatif annuel et import Excel PolyPaye.
* **Mises à jour automatiques Velopack** (*Aide → Vérifier les mises à jour…*) et support complet de l'arabe dans les PDF.

---

## 18. Gestion Commerciale, Stock, Production, POS Tactile & Comptabilité SCE (Nouveautés v1.9.0-beta.1)

### 18.1 Accès par module dès la connexion & 4 Rôles RBAC métier
Dès l'écran de connexion, l'utilisateur peut choisir son interface cible (**Application complète**, **Gestion Commerciale**, **Caisse Tactile POS**, **Comptabilité SCE**, **Paie & RH**, **Recouvrement**, **Trésorerie**, **Fiscalité**) sous réserve de ses droits RBAC :
* **Commercial** : Ventes, Clients, Tarifs, soumission de demandes de modification BC et **Visa Commercial** sur les dérogations.
* **Responsable Production** : Production, BOM, OF et **autorisation/refus des demandes de modification BC** avec OF actif.
* **Direction Financière / Financier** : Trésorerie, Recouvrement, Remises en Banque, **validation obligatoire des clôtures de caisse & versements Banque**, paramétrage des seuils d'acompte/livraison et **Visa Financier** sur les dérogations.
* **Comptable / Saisie** : Fiscalité DGI, TEJ, Comptabilité Générale SCE, Paie & États financiers.

### 18.2 Organisation de l'interface Gestion Commerciale
* **Panneau latéral (flux quotidiens)** : *Tableau de bord & Besoins*, *Ventes*, *Achats*, *Transferts Magasins*, *Production & OF* (avec badge de notifications), *Règlements & Échéances*, *Remises en Banque*, *Caisses & Validation DF*.
* **Barre de menus supérieure** : *Articles & Stocks* (catalogue, familles, dépôts, mouvements, inventaire), *Tarifs & Promotions* (listes de prix, promotions), *Administration* (**Commerciaux & Commissions**, **Souches & Préfixes de numérotation**, **🎨 Modèle de Facture PDF**).

### 18.3 Règles de contrôle Production, Livraison & Retours
* **Lancement OF depuis un BC** : bloqué si le `% payé` sur le BC est inférieur au seuil configuré (30 % par défaut), sauf **Double Visa Commercial + Direction Financière** (*🔓 Dérogation Prod./Liv.*).
* **Livraison (validation BL Vente)** : bloquée si le paiement n'atteint pas **100 %**, sauf **Double Visa Commercial + Direction Financière**.
* **Modification d'un BC ayant des OF actifs** : nécessite l'autorisation du **Responsable Production** ; sur un BC partiellement livré (`PARTIEL`), seul le **reliquat non livré** est modifiable et les OF liés se synchronisent automatiquement à la re-validation.
* **Correction d'un BL déjà validé** : un BL validé ne peut jamais être supprimé ; utilisez **➡️ Transformer → RETOUR** (*Bon de Retour Client `BRV-`*) pour réintégrer le stock, déduire les quantités retournées de la future facture et libérer le reliquat du BC.
* **Pièces jointes & Scan WIA** : depuis chaque ligne d'article ou attestation de suspension, cliquez sur **🖨️ Scanner un document** pour numériser une ou plusieurs pages en PDF A4 directement depuis un scanner Windows.

---

## 19. Nouveautés v1.9.0-beta.2 & v1.9.0-beta.3 (Sage 100 Lots 1–3, POS Multi-Sociétés & Pack Restauration)

### 19.1 Activation des modules par dossier
Depuis la **Fiche Société → onglet 🧩 Modules du dossier**, chaque dossier peut activer ou désactiver indépendamment ses modules (notamment le **Pack Restauration**).

### 19.2 Pack Restauration & Liaison bidirectionnelle Caisse Tactile (POS)
* **Plan de salle & Serveurs** (*`--module=restauration`* ou *Traitement → 🍽️ Restauration*) : zones, tables (`LIBRE`, `OCCUPEE`, `ADDITION`), serveurs avec code PIN rapide, taux de commission, transfert et fusion sécurisée de tables.
* **Multi-cuisines / Multi-bars & Impression 80 mm** : création de postes dédiés (*Cuisine Chaude, Pizzeria, Bar Salle, Bar Terrasse…*) avec routage automatique par catégorie/mots-clés et par zone, écran **KDS**, et impression de bons 80 mm séparés (imprimante Windows ou réseau **ESC/POS TCP `IP:9100`**).
* **Terminal mobile serveur Wi-Fi** : mini-serveur local intégré (port `8765`) sécurisé par jeton de session (`X-Serveur-Token`) permettant aux serveurs de saisir les commandes, envoyer en cuisine et déclarer l'encaissement à table depuis un smartphone ou une tablette.
* **Paiement partiel (Split Bill)** : bouton **✂️ Paiement partiel** pour cocher les articles réglés, choisir le mode de paiement et émettre un ticket 80 mm sans libérer la table tant qu'il reste un solde.
* **Tables payées chez le serveur (`ENCAISSE_SERVEUR`) & Remises en caisse** :
  * Cliquer sur **🧑‍🍽️ Encaissé Serveur** libère immédiatement la table (`LIBRE`) mais **ne crée aucun ticket/BL** tant que le serveur n'est pas passé à la caisse tactile.
  * L'onglet **Serveurs & Commissions** affiche pour chaque serveur (y compris inactif ayant encore un solde) le nombre de tables en attente et le **montant exact restant à remettre** (`total_ttc - montant_paye`), ainsi qu'un tableau d'historique filtrable.
  * Dans la **Caisse Tactile POS**, le bouton **🍽️ Tables & Serveurs** permet soit de charger une table ouverte dans le panier POS (clôture exacte des lignes encaissées uniquement), soit d'encaisser les remises serveurs **à l'unité, par sélection partielle (`X − Y` tables cochées) ou en lot de fin de service**.

### 19.3 POS Multi-Sociétés & Facturation nominative A4
* **Articles Intermédiaires / Packs Multi-Sociétés** (*Structure → 🔀 Articles Intermédiaires Multi-Sociétés*) : un pack regroupant des articles de 2+ sociétés émet **1 ticket séparé par société + 1 ticket récapitulatif 80 mm**, et ventile la synchronisation serveur dans chaque société.
* **Facturation nominative** : tout ticket POS correspond à un **BL validé + règlement** (Rapport Z filtré par caisse). La transformation `BL → FACTURE` A4 depuis le POS ou le Back-Office est strictement réservée au mode serveur connecté (bloquée hors-ligne).

### 19.4 Parité Sage 100 (Commercial, Comptabilité SCE, Trésorerie & Paie)
* **Commercial** : *Plafond d'encours client bloquant* (Double Visa `DEPASSEMENT_ENCOURS`), *Lots & Séries FEFO*, *Statistiques & Palmarès N/N-1 (+ PDF)*, *Abonnements récurrents*, *Multi-devises BCT & Frais d'approche Import*, *Kits/Packs*, *Envoi PDF par E-mail SMTP*, **Relevé de compte Tiers PDF** (depuis *Tiers → 📑 Relevé de compte PDF*), **Gammes / Variantes d'articles** (*Structure → 🎨 Gammes & Variantes*) et **Contremarque `BC Client → BC Fournisseur`** (*Traitement → 🔗 Contremarque*).
* **Comptabilité Générale SCE** : menus normalisés **`Structure · Traitement · État`**, panneau latéral sombre, recherche instantanée, *Rapprochement bancaire (`532xxx`)*, *Modèles d'écritures*, *Balance âgée `411`/`401`*, *Flux de trésorerie NCT 01*, et **Comptabilité Analytique** avec **Budgets annuels (Prévu / Réalisé / Dépassement)** et **règles d'éclatement automatique `6xx`/`7xx`**.
* **Prévisionnel de Trésorerie 30 / 60 / 90 j** (*Trésorerie → 🎯 Prévisionnel de Trésorerie* ou ruban rapide *Cash-Flow*) : consolide caisses, banques `532xxx`, ventes/achats impayés, loyers, masse salariale nette estimée, **échéances DGI** (`PP` le 15 / `PM` le 28 M+1) et **CNSS trimestrielles estimées** (15/01, 15/04, 15/07, 15/10), avec export **PDF A4**.
* **Paie & RH** : menus normalisés **`Structure · Traitement · État`** dans `PaieDialogQt`, *Avances & Prêts*, *STC & Attestations FR/AR*, *Virement de masse CSV & OD Paie SCE*, *Contrats RH (CDI/CDD/SIVP/Karama)*, **Import Pointeuse Biométrique (CSV / ZKTeco)** avec injection directe `Jrs Trav.` / `H. Sup` dans la grille, et **Calculateur de Rappel de salaire rétroactif** avec injection `[RAPPEL NM]`.
* **Sauvegarde / Restauration intégrale** : inclut les 6 tables du **Pack Restauration** et les **Budgets Analytiques** avec remapping complet des clés étrangères.
