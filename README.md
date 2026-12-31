# 🏢 GestionERP Tunisie v1.9.0-beta.3 (Édition Qt)

> **Suite ERP complète conforme à la réglementation tunisienne : Fiscalité DGI, Comptabilité Générale (SCE), Gestion Commerciale, Stock & Production, Caisse Tactile (POS) hors-ligne, Paie & RH, Moyens de paiement et Recouvrement.** *(Anciennement GestionDéclarations — identifiant technique `GestionDeclarations` conservé pour la compatibilité des bases et mises à jour Velopack.)*

---

## ✨ Fonctionnalités principales

### 🛒 Pack Gestion Commerciale, Stock & Production
- **Cycle complet Achat & Vente** : `Devis → Bon de Commande (BC) → Bon de Livraison / Réception (BL/BR) → Facture → Avoir` + **Bon de Retour Client (`BRV-`)** sur BL validé avant facturation (réintégration stock + libération du reliquat BC). Immuabilité absolue des factures validées/déclarées et pont automatique **DGI & Comptabilité SCE**.
- **Règlements & Traçabilité** : propagation bidirectionnelle des acomptes/règlements `BC ↔ BL/BR ↔ Facture ↔ DGI` (y compris multi-BL), fenêtre **💰 Détail Paiements** depuis chaque document, et **Bordereaux de Remise en Banque** (chèques/traites, encaissement & escompte, OD SCE et liaison bidirectionnelle **Recouvrement**).
- **Stock multi-magasins & Valorisation** : Familles & sous-familles avec héritage TVA, fiche article enrichie (image, marque, description), stock **Réel / Réservé / En commande / En transit / Virtuel** par magasin et global, valorisation **CMUP / FIFO / LIFO**, **Kardex PDF**, **Bons de Transfert inter-magasins**, **Pièces jointes par ligne d'article + Scan WIA multi-pages PDF**.
- **Production (BOM / OF) & Contrôles industriels** : lancement direct d'OF depuis un BC validé (+ Fiche Atelier PDF), **synchronisation automatique BC → OF** après modification, workflow d'autorisation **Commercial → Responsable Production** (avec protection du reliquat non livré sur BC `PARTIEL`), et **blocage lancement production** (< 30 % payé) & **livraison BL** (< 100 % payé) sauf **Double Visa Commercial + Direction Financière** (+ PDF officiel).
- **Tarifs, Commerciaux, Suspensions & Modèle de Facture** : Listes de prix (paliers quantité, VIP) & Promotions, Souches/préfixes par Magasin/Caisse/Nature, Commerciaux & Commissions, Suspensions TVA/FODEC avec contrôle de validité, recherche/création directe de Client depuis le document commercial, et **Éditeur de Modèle de Facture PDF** (Logo, couleur, styles Moderne/Classique/Compact, pleine page A4, récapitulatif TVA par taux, tableau du détail des règlements, RIB, filigrane).
- **Commercial Avancé (Parité Sage 100)** : **Plafond d'encours client bloquant** (avec dérogation Double Visa `DEPASSEMENT_ENCOURS`), **Traçabilité Lots & Numéros de série** (sortie FEFO & alertes péremption), **Statistiques Commerciales & Palmarès N/N-1 (+ PDF)**, **Abonnements & Facturation récurrente**, **Multi-devises (BCT → TND) & Calculateur Frais d'approche Import**, **Kits / Packs Commerciaux (BOM)**, **Gammes / Variantes d'articles** (matrice Taille × Couleur, stock individuel), **Contremarque commerciale (`BC Client → BC Fournisseur`)**, **Relevé de compte Tiers PDF** (solde progressif Débit/Crédit) et **Envoi direct de PDF par E-mail (SMTP)**.
- **Dépôts, Magasins & Caisses enrichis** : fiches magasins complètes (adresse, ville, CP, téléphone, e-mail, responsable, horaires, établissement MF), caisses avec **caissier assigné**, emplacement, imprimante ticket, compte SCE `540xxx`, plafond espèces, et ajout direct de caisses depuis la fiche magasin.

### 🖥️ Caisse Tactile (POS) Hors-Ligne, Multi-Sociétés & 🍽️ Pack Restauration
- **Caisse Tactile plein écran (`--pos`)** pour PC distants avec cache SQLite local offline-first, pré-sélection automatique de la caisse assignée au caissier connecté, alerte dépassement plafond espèces, synchronisation automatique idempotente, ticket 80 mm et **Rapport Z filtré par caisse**.
- **Ticket POS = BL validé & Facturation nominative A4** : la facturation officielle `BL → FACTURE` (depuis le Back-Office ou le POS) est autorisée uniquement lorsque le serveur est connecté (strictement bloquée hors-ligne), avec sélecteur/création client nominatif et transmission de `tiers_id`.
- **Articles Intermédiaires / Packs Multi-Sociétés** : un pack regroupant 2+ articles de 2+ sociétés distinctes génère automatiquement **1 ticket séparé par société + 1 ticket récapitulatif 80 mm** et ventile la synchronisation (`BL` + sortie stock + règlement) dans chaque société concernée.
- **Pack Restauration (`--module=restauration`, activable par dossier)** : plan de salle & zones, serveurs avec code PIN rapide, écran cuisine/bar **KDS**, **multi-cuisines / multi-bars** avec routage automatique et bons thermiques 80 mm dédiés (Windows ou ESC/POS TCP `IP:9100`), **terminal mobile Wi-Fi** sécurisé par jeton (`/api/login`), **Paiement partiel (Split Bill UI)**, et **liaison bidirectionnelle POS ↔ Restauration** (*Tables ouvertes* encaissables depuis la caisse tactile + flux **`ENCAISSE_SERVEUR`** libérant la table tout en suivant le solde à remettre par serveur et permettant la remise partielle **X − Y tables** ou groupée en fin de service).
- **Liquidité multi-magasins / multi-caisses** : versement des caisses POS vers la **Caisse Principale du dépôt** ou la Banque, avec **validation obligatoire de la Direction Financière** pour clôturer chaque recette.

### 💧 Prévisionnel de Trésorerie (Cash-Flow 30 / 60 / 90 j)
- Tableau de bord consolidant le **solde initial** (caisses actives + banques SCE `532xxx`), les **encaissements prévus** (ventes impayées, loyers `PRODUIT`), les **décaissements prévus** (achats impayés, loyers `CHARGE`, masse salariale nette estimée), les **échéances DGI** (`PP` le 15 / `PM` le 28 M+1) et les **cotisations CNSS trimestrielles estimées** (15/01, 15/04, 15/07, 15/10), avec détection d'alerte négative et export **PDF A4**.

### 📚 Comptabilité Générale (SCE Tunisie — NCT 01)
- Plan comptable SCE tunisien, journaux auxiliaires, génération automatique des OD (Achats, Ventes, Règlements, RS/TEJ, Paie, Amortissements, Remises en Banque), brouillard, extourne, lettrage/délettrage, **Journal Général**, **Grand Livre**, **Balance 6 colonnes**, **Bilan SCE (Actif / Passif)**, clôture d'exercice & à-nouveaux, exports PDF & Excel 4 feuilles.
- **Comptabilité SCE Avancée (Parité Sage 100)** : menus normalisés **`Structure · Traitement · État`**, panneau latéral sombre & recherche instantanée, **Rapprochement Bancaire (532xxx)** (import CSV, pointage auto/manuel, État PDF), **Comptabilité Analytique** (Axes, Sections, **Budgets annuels Prévu / Réalisé / Écart & alerte dépassement**, **règles d'éclatement automatique `6xx`/`7xx`**), **Modèles d'Écritures & Abonnements Comptables**, **Balance Âgée Comptable (411/401 + PDF)** et **Tableau des Flux de Trésorerie (NCT 01 + PDF)**.

### 💼 Paie & RH Avancée (Tunisie)
- Menus normalisés **`Structure · Traitement · État`** dans `PaieDialogQt`, **Avances & Prêts au personnel** avec échéancier mensuel automatique, **Solde de Tout Compte (STC) & Attestations RH PDF** (Travail, Salaire, Reçu STC), **Virement de Masse Salaires (CSV bancaire RIB)**, **OD Comptable Automatique de Paie (Journal `PAIE`)**, **Suivi Contrats RH (CDI/CDD/SIVP/Karama)** avec alertes fin de contrat et période d'essai, **Import Pointeuse Biométrique (CSV / ZKTeco)** avec injection directe `Jrs Trav.` / `H. Sup` dans la grille, et **Calculateur de Rappel de salaire rétroactif** avec injection `[RAPPEL NM]`.

### ⚖️ Module Recouvrement & Contentieux (Tunisie — Loi n° 2024-41)
- Suivi des créances, chèques impayés (CNP/ANR, préavis BCT 7 j, prescriptions), traites impayées (Protêt, Injonction), workflow guidé 6 étapes, intérêts légaux BCT, échéanciers, relances FR/AR, remises huissier/avocat et Balance âgée Excel.

### 🏛️ Déclarations fiscales mensuelles (DGI Tunisie)
- **TVA** : déductions (locaux, importations, immobilisations, frais généraux), régularisations, reports de crédit et ventilation automatique depuis les factures.
- **Retenues à la source (RS)** : 49 codes DGI, gestion du seuil 1 000 DT, impression du détail par bénéficiaire (support complet de l'arabe), et **Export / Import / Rapprochement TEJ (XML DGI)** avec **déclarations rectificatives mixtes (`Ajouter` + `Modifier` + `Supprimer` dans un même XML)**, intégration depuis l'état enregistré, priorité code/taux XML, validation par ligne et rapprochement des factures < 1 000 DT.
- **TFP & FOPROLOS** : détection automatique du régime par secteur d'activité.
- **Taxes Municipales (TCL)** : référentiel officiel des **350 municipalités tunisiennes** classées par 24 gouvernorats (code commune + gouvernorat), gestion **Établissement principal / secondaire**, et défalcation officielle sur la **Page 11** selon la **Section 1 (Superficie couverte m²)** ou la **Section 2 (CA Local 0,2 % + Export 0,1 %)**.
- **Droit de consommation, Autres taxes sur le CA & Timbre fiscal**.
- **Impression PDF officielle DGI** (formulaire mensuel arabe + Déclaration Employeur) et **Récapitulatif interactif** (clic sur chaque carte KPI pour le détail, marges brute/nette, comparaison N vs N-1).

### 🧾 Facturation, Tiers & Pilotage
- **Factures Achats / Ventes / Avoirs / N-1** : type d'achat par défaut par fournisseur (dont **Frais généraux** exclus de la marge brute et repris dans l'État de Résultat et les Charges diverses), imports Excel, export **Sage 100**.
- **Fichier Tiers multi-rôles** : fiches complètes, **anti-doublon trans-dossier automatique** (MF racine normalisé / CIN / nom), détection/fusion de doublons, synchronisation TEJ, suivi des soldes.
- **Contrats de location (Charges & Produits)** : gestion unifiée des loyers payés (*Charge Cpt 613*, RS sortante & TEJ) et loyers perçus (*Produit Cpt 732*, facturation de vente en 1 clic, TVA locative), date de fin obligatoire au passage à l'état inactif (arrêt exact du calcul du loyer), **Échéancier & Règlements mensuels** avec impression directe de chèque/virement et alertes automatiques (augmentations échues & fins de contrat). Menu dédié *Déclaration → 🏠 Contrats de Location & Loyers*.
- **IRPP / IS, Acomptes provisionnels, État de Résultat & Tableau de bord annuel** : gestion complète des **produits fonciers et financiers côté IS** (loyers perçus 100 % IS, intérêts 100 % IS + RS 20 %, dividendes tunisiens exonérés Art. 48-III, imputation RS estimées) et côté IRPP (revenus hors activité).

### 💼 Module Paie (CNSS · IRPP · CSS · Grilles & Congés)
- **Grilles de salaires (Matrice Catégories × Échelons) & Primes configurables** : grilles **trans-dossier** avec génération automatique (`Nb catégories × Nb échelons`), revalorisations datées multiples (`%`, `+DT` ou ressaisie manuelle), avancement d'échelon automatique par **ancienneté dans l'échelon précédent**, **Barèmes des primes par convention collective** indépendants des hausses de grille, **formules tunisiennes configurables par prime** (*Prorata payé*, *Jours travaillés uniquement*, *Journalier travaillé* ex. Lait/Panier sans congés/fériés, *Forfait fixe*, **Assujettie CNSS / Imposable IRPP**), et **application automatique selon la date d'effet** lors du calcul de chaque mois de paie.
- **Congés Payés & Absences Exceptionnelles Payées** : saisie séparée des congés annuels et des absences payées (*mariage, circoncision, naissance, décès…*) ou sans solde, **calcul automatique du solde de congés** (report + acquis mensuel avec majoration d'ancienneté Art. 115 − pris), recalcul automatique des **jours travaillés**, et rubriques dédiées (*Indemnité Congés Payés*, *Absences Exceptionnelles Payées*, bandeau *Solde Congés*) sur le bulletin PDF.
- **Paramétrage Paie & CNSS par dossier** (Fiche Société) : choix propre à chaque dossier du **Régime horaire (48h / 40h)**, de la **Base jours / Calendrier**, de l'**IRPP cumulatif annuel** et de la **Grille de salaires** par défaut.
- **Pointage mensuel, heures supplémentaires (Art. 90)**, mois supplémentaires (13ᵉ/14ᵉ mois), **Import Excel PolyPaye** multi-mois et **Déclaration Trimestrielle CNSS (DS — Manuel & CD)**.

### 💳 Impression Chèques, Traites (IORT) & Ordres de Virement
- **Banques & Comptes** : comptes bancaires isolés par dossier et catalogue de banques partagé (`Sociétés → Banques & Comptes`).
- **Affectation en direct aux factures fournisseur ouvertes (FIFO)** sur Chèque, Traite et **Ordre de Virement (ligne par ligne)** avec enregistrement automatique du règlement à l'impression.
- **Lancement pré-rempli depuis les factures / règlements** (masquage automatique du panneau d'affectation et verrouillage des lignes si le règlement est déjà affecté).
- **Modèles calibrés intégrés** :
  - **Traite officielle Tunisie (IORT — NT 112.23, `175 × 105 mm`)** imprimée en **A4 Portrait centré horizontalement**, avec découpage automatique du RIB 20 chiffres en 4 blocs.
  - **Amen Bank - Ordre de virement (4 bénéficiaires)** + éditeur visuel avec ajout rapide de lignes de bénéficiaires et scan/OCR (plafond & péremption chéquier).
- **Import complet de l'ancien `cheque_printer.db`** (banques, comptes sans doublons rattachés aux dossiers, modèles, échelonnements et historique).

### 🔒 Sécurité, RBAC, Interfaces par Module & Mises à jour
- **4 Profils RBAC métier & Multi-utilisateurs** : **Commercial**, **Responsable Production**, **Direction Financière / Financier**, **Comptable / Saisie** (+ Admin / Invité) avec séparation stricte des tâches (visas Production, visas Direction Financière, accès par dossier et par module dès l'écran de connexion), journal d'audit des transactions, sauvegardes `.gdbackup` couvrant 100 % des 71 tables métier.
- **Interfaces dédiées par module (`--hub`, `--pos`, `--module=commercial|restauration|comptabilite|paie|recouvrement|tresorerie|fiscalite`)** en plus de l'interface globale unifiée, avec activation configurable **par dossier** (onglet **🧩 Modules du dossier** dans la fiche société).
- **Multilingue & PDF Arabe** : Français, العربية (RTL automatique), English — thème clair / sombre, **prise en charge complète des caractères arabes** dans tous les exports PDF (contrats, retenues, bulletins, déclarations).
- **Base de données** : PostgreSQL embarqué (`pgserver`, mode monoposte ou client/serveur réseau) ou SQLite local.
- **Mises à jour automatiques Velopack** via GitHub Releases (`Aide → 🔄 Vérifier les mises à jour…`).
- **Studio Interface (sous-menus dédiés)** : accès direct depuis *Outils → Studio Interface* vers *Coordonnées PDF*, *Barre latérale*, *Éditeur Visuel Onglets*, *Éditeur Visuel Fenêtres* et *Profils & Thème*.
- **Ouverture plein écran au premier plan** : fenêtre principale automatiquement maximisée et ramenée au premier plan après connexion.

---

## 🚀 Démarrage en développement

```powershell
pip install -r requirements_qt.txt
python startup_fix_qt.py
```

---

## 📦 Compilation & Release Windows (Nuitka + Velopack + Inno Setup)

### Pré-vérification locale
```powershell
python build_all_versions.py --check-only
```

### Compilation locale complète (Nuitka + Velopack + Inno Setup)
```powershell
python build_all_versions.py --full-only
```
- L'installeur **Velopack** est généré dans `Releases/GestionDeclarations-win-Setup.exe`.
- L'installeur **Inno Setup** (embarquant `Update.exe` + `current/` pour les mises à jour automatiques Velopack) est généré dans `dist_nuitka/installer/`.

### Publication automatique sur GitHub Actions
Pousser un tag SemVer `vX.Y.Z` déclenche automatiquement le workflow [release-velopack.yml](.github/workflows/release-velopack.yml) :
```powershell
git tag -a v1.9.0-beta.3 -m "GestionERP Tunisie v1.9.0-beta.3"
git push origin main v1.9.0-beta.3
```

---

## 📖 Documentation

- **Manuel complet** : [GUIDE_UTILISATION.md](GUIDE_UTILISATION.md) *(accessible aussi dans l'application via `F1` ou **Aide → Guide d'utilisation**)*.
- **Notes techniques Qt & Build** : [README_QT.md](README_QT.md).
