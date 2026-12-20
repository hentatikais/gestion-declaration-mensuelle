# 📋 GestionDéclarations v1.0.0-beta.2 (Édition Qt)

> **Solution complète de gestion des déclarations fiscales mensuelles, facturation, paie, TEJ et impression des moyens de paiement pour les entreprises et cabinets comptables en Tunisie.**

---

## ✨ Fonctionnalités principales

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

### 🔒 Sécurité, Multilingue, Retours & Mises à jour
- **Multi-utilisateurs & Journal des transactions** : permissions granulaires par rôle et par dossier, **journal d'audit des transactions utilisateurs** (transactions personnelles par défaut ou vue globale selon droit accordé), sauvegardes `.gdbackup`.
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
git tag -a v1.0.0-beta.2 -m "GestionDeclarations v1.0.0-beta.2"
git push origin main v1.0.0-beta.2
```

---

## 📖 Documentation

- **Manuel complet** : [GUIDE_UTILISATION.md](GUIDE_UTILISATION.md) *(accessible aussi dans l'application via `F1` ou **Aide → Guide d'utilisation**)*.
- **Notes techniques Qt & Build** : [README_QT.md](README_QT.md).
