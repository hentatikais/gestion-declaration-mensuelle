# 📖 Guide d'Utilisation Complet — GestionDéclarations v5.0 (Édition Qt)

Ce guide détaille le fonctionnement, les fonctionnalités et les bonnes pratiques d'utilisation du progiciel **GestionDéclarations**, conçu pour la gestion intégrale des déclarations fiscales mensuelles tunisiennes, la gestion des factures d'achat et de vente, l'export comptable, et la génération des certificats de retenue à la source conformes à la plateforme officielle **TEJ** (DGI Tunisie).

---

## 📑 Sommaire
1. [Prise en main et Interface](#1-prise-en-main-et-interface)
2. [Gestion des Sociétés & Sauvegardes Complètes](#2-gestion-des-sociétés--sauvegardes-complètes)
3. [Cycle de Vie d'une Déclaration Fiscale](#3-cycle-de-vie-dune-déclaration-fiscale)
4. [Gestion des Factures (Achats & Ventes)](#4-gestion-des-factures-achats--ventes)
5. [Module TEJ & Certificats de Retenue à la Source](#5-module-tej--certificats-de-retenue-à-la-source)
6. [Rubriques Fiscales & Calculs Spécifiques](#6-rubriques-fiscales--calculs-spécifiques)
7. [Récapitulatif, Marge Brute & Contrôles](#7-récapitulatif-marge-brute--contrôles)
8. [Exports & Impressions Officielles](#8-exports--impressions-officielles)
9. [Paramètres de l'Application](#9-paramètres-de-lapplication)
10. [Raccourcis Clavier & Astuces](#10-raccourcis-clavier--astuces)
11. [Foire Aux Questions (FAQ) & Dépannage](#11-foire-aux-questions-faq--dépannage)

---

## 1. Prise en main et Interface

### 1.1 Architecture de l'écran principal
L'interface Qt moderne est découpée en quatre zones principales :
* **Barre d'en-tête** :
  * Affiche la **société active**, le **mois et l'année** en cours d'édition.
  * Flèches de navigation rapide **◀ ▶** pour changer de mois en un clic.
  * Bouton de bascule de thème **🌙/☀️** (Mode sombre ou Mode clair, mémorisé à la fermeture).
* **Barre latérale (Navigation)** :
  * Permet d'accéder aux onglets : **Sociétés**, **Factures**, puis aux rubriques fiscales actives pour la déclaration chargée (**TVA**, **Retenue à la source**, **TFP / FOPROLOS**, **TCL**, **Droit de consommation**, **Autres taxes**) et au **Récapitulatif**.
* **Zone de travail centrale** :
  * Affiche le contenu de l'onglet sélectionné avec tableaux interactifs, formulaires de saisie et totaux en temps réel.
* **Barre d'état inférieure** :
  * Affiche le statut actuel de la déclaration (**BROUILLON**, **VALIDEE**, **PAYEE**, **RECTIFICATIVE**).
  * Montant net total à payer calculé dynamiquement (**Net à payer : X.XXX D**).
  * Indicateur du moteur de base de données (SQLite local ou PostgreSQL).

### 1.2 Profils utilisateurs et Mode Invité
* **Administrateur** : accès complet à toutes les sociétés, déclarations, paramètres généraux et gestion des utilisateurs (*Menu Paramètres → Utilisateurs*).
* **Utilisateur standard** : saisie, modification, export et validation des déclarations.
* **Mode Invité (Lecture seule)** :
  * Activé lors d'une connexion sans droits d'écriture.
  * Une bannière orange permanente s'affiche en haut de l'écran.
  * Les boutons de modification, de suppression, de validation et de sauvegarde sont automatiquement désactivés pour protéger l'intégrité des données.

---

## 2. Gestion des Sociétés & Sauvegardes Complètes

### 2.1 Création et configuration d'une société
1. Rendez-vous dans l'onglet **Sociétés** de la barre latérale.
2. Cliquez sur **➕ Nouvelle société**.
3. Renseignez :
   * **Raison sociale** (nom officiel de l'entreprise).
   * **Matricule Fiscal** (identifiant fiscal, clé, code TVA, catégorie).
   * **Activité principale** (Industrielle, Commerciale, Service, etc. — influe sur le taux de TFP par défaut).
   * **Adresse, téléphone, email**.
   * **Régime fiscal** (Assujetti total, Assujetti partiel, Exonéré).

### 2.2 Sauvegarde Complète d'une Société (`.gdbackup`)
Le système propose un mécanisme de sauvegarde intégrale au format `.gdbackup` (contenant du JSON enrichi et chiffrable) qui capture **l'intégralité** du dossier de l'entreprise :
* Fiche signalétique de la société.
* Toutes les déclarations mensuelles historiques.
* L'ensemble des rubriques (TVA, Retenues à la source, TFP, FOPROLOS, TCL, etc.).
* L'historique complet des factures de vente et factures d'achat.
* Le répertoire des Tiers associés (fournisseurs et clients).

**Pour sauvegarder :**
* Dans l'onglet **Sociétés**, sélectionnez l'entreprise puis cliquez sur **💾 Exporter** (ou passez par *Menu ⚙️ Paramètres → Sauvegarder*).
* Choisissez l'emplacement du fichier (ex: `societe_STE_EXEMPLE_20261118.gdbackup`).

### 2.3 Restauration Intelligente multi-moteurs (SQLite & PostgreSQL)
Pour restaurer une société (sur la même machine ou lors d'un transfert vers un autre poste) :
1. Cliquez sur **📥 Importer** (ou *Menu ⚙️ Paramètres → Restaurer*).
2. Sélectionnez le fichier `.gdbackup` ou `.json`.
3. L'application inspecte le fichier et vérifie si le matricule fiscal existe déjà en base :
   * **Cas 1 : La société n'existe pas** ➔ Création directe avec restauration intégrale de toutes les factures et déclarations.
   * **Cas 2 : La société existe déjà** ➔ Une boîte de dialogue de sécurité s'ouvre et vous propose 3 options :
     * **Remplacer** : écrase les données existantes de cette société avec purge propre en cascade (sans orphelin ni conflit de clé étrangère).
     * **Créer une copie** : restaure la société sous un nouveau matricule fiscal et une raison sociale suffixée (ex: `STE EXEMPLE (Copie)`), préservant ainsi les données déjà en place.
     * **Annuler** : abandonne l'opération.

---

## 3. Cycle de Vie d'une Déclaration Fiscale

### 3.1 Création d'une nouvelle déclaration
1. Dans l'onglet **Sociétés**, sélectionnez la société voulue.
2. Cliquez sur **➕ Nouvelle déclaration**.
3. Choisissez le **mois** et **l'année** (ex: Octobre 2026).
4. Cochez les rubriques de taxes applicables à cette entreprise (TVA, Retenues, TFP, TCL...).
   > *Astuce : L'application pré-coche automatiquement les rubriques habituellement utilisées par cette société.*
5. Validez : la déclaration s'ouvre immédiatement et seuls les onglets sélectionnés apparaissent dans la barre latérale.

### 3.2 Navigation fluide mois par mois
Dans l'en-tête supérieur, utilisez les flèches **◀ (Mois précédent)** et **▶ (Mois suivant)** :
* Si la déclaration du mois visé existe déjà, elle est chargée instantanément.
* Si elle n'existe pas encore, le logiciel vous propose de la **créer immédiatement** en reprenant la même configuration de rubriques que le mois précédent.

### 3.3 Les 4 étapes du cycle de vie
1. **BROUILLON** : Déclaration en cours de saisie ou d'importation. Toutes les modifications sont permises.
2. **VALIDEE** : Déclaration figée et vérifiée. Le bouton de validation verrouille la saisie pour éviter toute modification accidentelle.
3. **PAYEE** : Après règlement au bureau de contrôle ou en ligne. Permet de renseigner la date de paiement, le moyen de règlement et la référence de la quittance.
4. **RECTIFICATIVE** : En cas d'erreur ou d'omission après validation, utilisez l'option *Menu Déclaration → Créer rectificative*. Une nouvelle déclaration liée est créée, conservant l'historique de la déclaration initiale.

---

## 4. Gestion des Factures (Achats & Ventes)

L'onglet **Factures** centralise toutes les pièces comptables du mois et alimente automatiquement les tableaux de TVA et les états de retenues.

### 4.1 Factures de Vente
* **Saisie unitaire** : N° de pièce, date, client (tiers), bases HT ventilées par taux de TVA (0%, 7%, 13%, 19%), TVA calculée, FODEC, timbre fiscal (1.000 D) et Total TTC.
* **Importation Excel / Classeur1** :
  * Cliquez sur **Importer Excel** pour charger un journal de ventes.
  * Détection automatique des colonnes (Date, N° Facture, Client, Montants HT, TVA, TTC).
  * Respect scrupuleux de l'ordre chronologique des factures.
* **Export Comptable Sage 100 (DME)** :
  * Cliquez sur le bouton **💾 Sage 100** dans la section Ventes.
  * Permet d'exporter les écritures au format texte normalisé Sage 100 (Journal des Ventes, N° pièce, comptes généraux et auxiliaires, débits/crédits).
  * **Paramétrage des comptes mémorisé par société** : La configuration des numéros de compte (Clients, Ventes 7%, 13%, 19%, TVA collectée, Timbre) est enregistrée spécifiquement pour chaque société et réutilisée automatiquement chaque mois.

### 4.2 Factures d'Achat
* Saisie et suivi des achats locaux, importations et biens d'équipement.
* Rattachement automatique ou création de tiers fournisseurs avec vérification de l'Identifiant Fiscal ou du CIN.
* Prise en compte des **Avoirs** (factures négatives déduites correctement).
* Liaison transparente avec le module **TEJ** pour le suivi de la retenue à la source.

### 4.3 Fichier des Tiers (Fournisseurs / Clients)
* Recherche rapide par nom, matricule fiscal ou CIN.
* Configuration des paramètres par défaut de retenue pour chaque fournisseur :
  * Case à cocher : **Assujetti à la retenue à la source**.
  * Taux par défaut (ex: 1.5% pour achats, 10% pour honoraires, 15% pour loyers).
  * Code retenue DGI par défaut (ex: Case 32, Case 01).
* Outil de **fusion de tiers** pour nettoyer les doublons éventuels.

---

## 5. Module TEJ & Certificats de Retenue à la Source

Le module TEJ est conforme aux normes de la Direction Générale des Impôts (DGI) de Tunisie pour la dématérialisation des certificats de retenue à la source via la plateforme officielle **TEJ**.

```
┌────────────────────────────────────────────────────────────────────────┐
│                   MODULE EXPORT TEJ (CERTIFICATS RS)                   │
├────────────────────────────────────────────────────────────────────────┤
│  [⏮️ Inclure factures mois précédents]   [Recherche: nom, IF, cin, n°] │
│  [✅ Tout sélect.]  [❌ Tout désélect.]   [⚡ ≥ 1 000 DT TTC]           │
├────────────────────────────────────────────────────────────────────────┤
│  Tableau interactif :                                                  │
│  [x] Facture | Période | Fournisseur | IF/CIN | Total TTC | Taux | RS  │
│  ...                                                                   │
├────────────────────────────────────────────────────────────────────────┤
│  [💾 Générer XML TEJ]       [🔄 Synchroniser Déclaration]   [Fermer]   │
└────────────────────────────────────────────────────────────────────────┘
```

### 5.1 Ouverture du module TEJ
Dans l'onglet **Factures** (section Achats) ou dans l'onglet **Retenue à la source**, cliquez sur le bouton **🌐 Export TEJ**.

### 5.2 Les fonctionnalités majeures du module TEJ
1. **Inclusion des factures des mois précédents** :
   * Cochez la case : `⏮️ Inclure les factures des mois précédents dont la retenue à la source n'a pas été faite`.
   * L'application recherche automatiquement toutes les factures d'achat antérieures de la même société qui n'ont jamais été associées à un certificat ni à une ligne de retenue.
   * Ces factures sont mises en valeur visuellement avec un badge `⏮️ Préc. (MM/AAAA)` et une teinte distinctive.
2. **Recherche et Filtrage Multicritère en Temps Réel** :
   * La barre de recherche instantanée filtre le tableau en direct à chaque frappe sur :
     * Le **Nom du fournisseur**.
     * Le **Matricule fiscal** ou le **CIN**.
     * Le **Numéro de facture**.
     * La **Date** ou la **Période**.
   * Un menu déroulant permet également d'isoler rapidement les factures du mois courant ou d'un mois antérieur spécifique.
3. **Application du Seuil Légal de 1 000 DT TTC** :
   * Conformément à la réglementation tunisienne (art. 52 de la LF), les paiements égaux ou supérieurs à 1 000 DT TTC sont soumis obligatoirement à la retenue à la source.
   * Utilisez le bouton rapide **⚡ ≥ 1 000 DT** pour cocher instantanément toutes les factures atteignant ce seuil (en respectant les filtres actifs).
4. **Assujettissement du Fournisseur et Taux Modifiables** :
   * Si le fournisseur a été configuré dans le répertoire des Tiers avec un taux particulier (ex: 10%), ce taux est chargé automatiquement.
   * La colonne **Taux (%)** est **éditable directement dans le tableau** : vous pouvez ajuster manuellement le taux d'une ligne avant l'export.
5. **Génération du Fichier XML TEJ** :
   * Cliquez sur **💾 Générer XML TEJ**.
   * Le fichier produit respecte la structure stricte du cahier des charges DGI (format UTF-8 sans BOM, balises normées `Certif_RS_...xml`).
6. **Synchronisation Automatique avec la Déclaration Mensuelle** :
   * Lors de la génération ou via le bouton dédié, les factures sélectionnées sont automatiquement intégrées dans l'onglet **Retenue à la source** de la déclaration du mois en cours :
     * Création des lignes de retenues correspondantes (`RetenueSource`).
     * Ventilation des montants par bénéficiaire avec IF/CIN (`RetenueDetail`).
     * Marquage de la facture d'achat (`facture.retenue_detail_id`) : la facture ne réapparaîtra plus jamais parmi les factures en attente.
7. **Numéro de Confirmation TEJ** :
   * Une fois le fichier déposé avec succès sur le portail officiel TEJ, vous pouvez enregistrer le **Numéro d'accusé / confirmation officiel** directement dans le dossier pour archivage légal.

---

## 6. Rubriques Fiscales & Calculs Spécifiques

### 6.1 TVA (Taxe sur la Valeur Ajoutée)
* **TVA Collectée** : alimentée par les factures de vente ou saisie manuellement par taux (7%, 13%, 19%).
* **TVA Déductible** :
  * Déductions sur achats locaux de biens et services.
  * Déductions sur importations.
  * Déductions sur biens d'équipement.
* **Régularisations & Reports** :
  * Prise en compte du crédit de TVA reporté du mois précédent (saisie manuelle ou reprise automatique).
  * Calcul automatique du montant net dû ou du nouveau crédit de TVA à reporter.

### 6.2 Retenues à la Source
* Intègre la nomenclature complète des **49 codes officiels DGI**.
* Tableau récapitulatif par code (Base globale, Taux, Montant dû).
* Ventilation détaillée par bénéficiaire accessible par double-clic (Nom, Identifiant Fiscal / CIN, Montant de base, Retenue opérée).

### 6.3 TFP & FOPROLOS
* Déclaration de l'assiette mensuelle des salaires bruts.
* Application automatique du taux selon l'activité déclarée de la société :
  * **TFP industrielle** : 1% (0.0100).
  * **TFP commerciale / prestations de services** : 2% (0.0200).
* **FOPROLOS** : calcul automatique au taux standard de 1%.

### 6.4 TCL (Taxe sur les Établissements)
* Prise en charge de la nature de la base d'imposition :
  * Chiffre d'affaires local brut HT.
  * Marge brute pour les activités concernées.
* Taux standard (0.2%) ou taux spécifique selon exonérations.
* **Synchronisation temps réel** : toute modification dans la base TCL répercute instantanément le montant dans l'onglet Récapitulatif et dans la barre d'état.

### 6.5 Droit de Consommation & Autres Taxes
* Prise en charge du Droit de Consommation (par codes et taux spécifiques).
* Autres taxes sur le chiffre d'affaires (FODEC, Redevances de compensation, etc.).

---

## 7. Récapitulatif, Marge Brute & Contrôles

L'onglet **Récapitulatif** offre une vue de synthèse avant validation finale :
* **Tableau récapitulatif de toutes les rubriques** :
  * Affiche pour chaque taxe la base, le taux et le montant net dû.
  * Calcul de la somme globale à payer.
* **Contrôle et Concordance Absolue** :
  * Le montant affiché dans le Récapitulatif correspond au millime près au montant affiché dans la barre d'état inférieure.
* **Indicateurs de Marge Brute** :
  * **Marge Brute du Mois** : Calculée comme `Ventes HT − Achats HT`.
  * **Marge Brute Cumulée Annuelle** : Analyse la rentabilité cumulée depuis le début de l'année fiscale en cours.

---

## 8. Exports & Impressions Officielles

### 8.1 Impression PDF sur Formulaire Officiel DGI (<kbd>Ctrl+P</kbd>)
* Génère le formulaire Cerfa / DGI officiel de la Déclaration Mensuelle (recto-verso en arabe/français).
* Impression conforme avec cases cochées et montants positionnés au millimètre près.
* **Outil Éditeur de Coordonnées PDF** (*Menu Outils → Éditeur coordonnées PDF*) : permet d'ajuster visuellement et au millimètre près la position de chaque champ sur le gabarit officiel.

### 8.2 Déclaration Employeur & Fiches Annuelles de Retenue
* Génération automatique de la Déclaration Employeur annuelle.
* Impression des fiches individuelles de retenue à la source pour chaque fournisseur ou bénéficiaire.

### 8.3 Exports Comptables & Excel
* **Export CSV Comptable (<kbd>Ctrl+E</kbd>)** : génère les écritures prêtes pour l'intégration dans n'importe quel logiciel comptable.
* **Rapport Annuel Excel** : consolidation de l'ensemble des déclarations mensuelles de l'année sous forme de tableau de bord Excel.
* **Export Factures Achat / Vente** : extraction vers Excel (.xlsx) ou PDF.

---

## 9. Paramètres de l'Application

Le menu **⚙️ Paramètres** permet d'administrer les éléments globaux :
* **Taux TVA** : configuration des taux standards et majorés par défaut.
* **Taux TFP** : définition des taux applicables par nature d'activité.
* **Retenues par défaut** : modèles de lignes de retenues insérées automatiquement lors de la création d'une nouvelle déclaration.
* **Sauvegarde / Restauration** : gestionnaire de sauvegarde complète de société au format `.gdbackup`.

> [!NOTE]
> Les modifications apportées dans les Paramètres généraux s'appliquent aux futures déclarations. Elles n'altèrent pas rétroactivement les déclarations et factures déjà enregistrées.

---

## 10. Raccourcis Clavier & Astuces

| Raccourci | Action |
|:---|:---|
| <kbd>F1</kbd> | Ouvrir le Guide d'utilisation intégré |
| <kbd>Ctrl + S</kbd> | Sauvegarder la déclaration en cours |
| <kbd>Ctrl + P</kbd> | Imprimer le formulaire PDF officiel |
| <kbd>Ctrl + E</kbd> | Exporter les écritures au format CSV comptable |
| <kbd>F5</kbd> | Recalculer tous les totaux et rafraîchir l'affichage |
| <kbd>Ctrl + Q</kbd> | Quitter l'application |
| <kbd>Échap</kbd> | Annuler la sélection dans un tableau |
| **◀** / **▶** | Naviguer vers la déclaration du mois précédent / suivant |
| **🌙 / ☀️** | Basculer entre le thème sombre et le thème clair |

---

## 11. Foire Aux Questions (FAQ) & Dépannage

### Pourquoi une facture d'achat des mois précédents n'apparaît-elle pas dans le module TEJ ?
Vérifiez les points suivants :
1. Avez-vous bien coché la case `⏮️ Inclure les factures des mois précédents...` ?
2. La facture a-t-elle déjà fait l'objet d'une retenue ou d'un certificat certifié lors d'un mois passé ? Si elle est déjà liée à une retenue, elle est automatiquement protégée contre les doublons.
3. Est-ce un avoir ? Les avoirs ne font pas l'objet d'une retenue à la source.

### Comment modifier le taux de retenue d'un fournisseur ponctuellement ?
Dans la fenêtre du module TEJ, double-cliquez directement sur la cellule de la colonne **Taux (%)** de la facture concernée et saisissez le taux voulu (ex: `10.0` ou `1.5`). Le montant de retenue se recalcule immédiatement.

### Que faire en cas de décalage d'un millimètre à l'impression PDF ?
Ouvrez le menu *Outils → Éditeur coordonnées PDF*. Sélectionnez le formulaire souhaité et déplacez visuellement les repères ou modifiez les coordonnées X / Y pour adapter l'impression à votre imprimante physique.

### Comment transférer les données d'une société sur un autre ordinateur ?
1. Sur le premier PC : allez dans l'onglet **Sociétés**, sélectionnez l'entreprise et cliquez sur **💾 Exporter**.
2. Copiez le fichier `.gdbackup` sur une clé USB ou par email.
3. Sur le second PC : ouvrez l'application, allez dans l'onglet **Sociétés** et cliquez sur **📥 Importer**. Toutes les factures, déclarations et tiers seront fidèlement restaurés.
