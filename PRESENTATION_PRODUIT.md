# 📋 GestionDéclarations — Fiche de Présentation Produit

> **La solution desktop tout-en-un pour la gestion fiscale, sociale, TEJ et de trésorerie des entreprises et cabinets comptables en Tunisie.**  
> **Version actuelle :** `v1.0.0-beta.3` (Windows · Français / العربية RTL / English)

---

## 🎯 Problème résolu

Les PME et cabinets comptables tunisiens jonglent au quotidien entre plusieurs outils isolés (tableurs Excel, portail TEJ, formulaires DGI, fichiers CNSS, impressions de chèques/traites et logiciels comptables), générant des ressaisies multiples, des écarts de rapprochement et des risques de rejet sur TEJ ou la DGI.

**GestionDéclarations** centralise l'ensemble du cycle mensuel, trimestriel et annuel dans une seule application Windows rapide, autonome et conforme à la réglementation tunisienne.

---

## ✨ Modules & Points Forts Clés

### 1. 🏛️ Déclarations Fiscales Mensuelles (DGI Tunisie)
- **TVA** (collectée, déductible, non déductible, reports de crédit, ventes export/suspension), **FODEC**, **TFP** (avance formation & plafond 60 %), **FOPROLOS**, **Droit de consommation**, **Autres taxes CA** et **Timbre fiscal**.
- **TCL (Page 11 officielle)** : référentiel complet des **350 municipalités tunisiennes** classées par **24 gouvernorats**, gestion Établissement principal/secondaire, défalcation **Section 1 (Superficie m²)** & **Section 2 (CA Local 0,2 % + Export 0,1 %)**.
- **Impression PDF officielle DGI** (formulaire mensuel arabe complet) + **Récapitulatif interactif** (marges brute/nette, comparaison N vs N-1) + **Export OD Sage 100**.

### 2. 📤 Plateforme TEJ & Retenues à la Source (49 codes DGI)
- **Export XML conforme XSD TEJ** : dépôts Initiaux (`0`) et **Rectificatifs (`1` : Ajouter, Modifier, Supprimer et Rectificatif Mixte multi-blocs dans un seul fichier XML)**, arrondis stricts en millimes.
- **Tableau de bord & Accusés PDF TEJ** : import automatique des Accusés de Dépôt PDF DGI → passage automatique des retenues en **`Déposé sur TEJ`**, bascule automatique en mode Rectificatif.
- **Import XML/Excel & Rapprochement TEJ ↔ Factures** : rapprochement rapide (y compris certificats groupés et factures < 1 000 DT) et déduction automatique du solde fournisseur (`TTC − RS − Payé`).
- **Exclusion stricte des salaires (Codes 1, 2, 3)** du circuit TEJ (déclarés uniquement en Déclaration Mensuelle et Déclaration Employeur Annexe 1).

### 3. 💼 Paie, CNSS Trimestrielle (DS) & Déclaration Employeur
- **Paie conforme LF 2025/2026 & Code du Travail** : régimes **48h / 40h (Art. 90)**, **IRPP cumulatif annuel**, CSS, **Grilles de salaires trans-dossier (Matrice Catégories × Échelons)** avec revalorisations datées, **Primes par convention collective** avec formules tunisiennes configurables (*Prorata payé, Jours travaillés uniquement, Journalier travaillé Lait/Panier, Forfait fixe*, CNSS/IRPP).
- **Congés Payés & Absences Exceptionnelles Payées** (solde automatique avec majoration d'ancienneté Art. 115) + **Bulletins PDF (Art. 143/145)** & **Livre de Paie (Art. 144)**.
- **Déclaration Trimestrielle CNSS (DS)** : fichier magnétique officiel (`122` car.) & états I3/I16.
- **Déclaration Employeur Annuelle** : génération des fichiers officiels **`ANXEMP_1..7` + `RECAP`** et PDF.

### 4. 🧾 Facturation, Tiers, Contrats de Location, IRPP/IS & Paiements
- **Factures Achats / Ventes / Avoirs / N-1** & **Fichier Tiers multi-rôles** avec **anti-doublon trans-dossier automatique** (MF racine, CIN 8 chiffres, nom).
- **Contrats de location (Charges 613 & Produits 732)** : échéancier mensuel, facturation 1 clic des loyers perçus, alertes d'augmentation et fin de contrat.
- **État de Résultat SCE, Immobilisations (681) & IRPP / IS + Acomptes provisionnels** (produits fonciers/financiers, dividendes exonérés Art. 48-III, reports déficitaires FIFO 5 ans + ARD).
- **Impression Chèques, Traites officielles IORT (NT 112.23) & Ordres de Virement multi-bénéficiaires** avec affectation FIFO aux factures.

---

## 🖥️ Architecture & Déploiement

- **Application Desktop Windows native** compilée (Nuitka + Python 3.12 / PySide6 Qt 6).
- **Base de données PostgreSQL embarquée (`pgserver`)** : zéro configuration en mode monoposte, et mode **Client / Serveur réseau** pour cabinets multi-postes.
- **Sécurité & Audit** : gestion multi-utilisateurs avec droits granulaires par dossier/onglet, journal d'audit des transactions, sauvegardes complètes `.gdbackup`.
- **Mises à jour automatiques Velopack** via GitHub Releases (mises à jour différentielles silencieuses).
- **Qualité vérifiée** : `337` tests automatisés (`pytest`) couvrant les calculs fiscaux, TEJ, paie, CNSS et l'interface.

---

## 🤝 Opportunités de Collaboration

Nous recherchons des partenaires pour accompagner le passage en **v1.0 stable** et le déploiement auprès des PME et cabinets tunisiens :
1. **Cabinets comptables & Experts-comptables (bêta-testeurs / partenaires métiers)** : accès gratuit à la bêta, validation de cas terrain et co-construction des évolutions réglementaires (Lois de Finances).
2. **Distributeurs / Intégrateurs comptables (Sage 100, ERP, informatique)** : partenariat commercial et intégration chez vos clients PME.
3. **Contributeurs techniques (Python / PySide6 / PostgreSQL / QA)** : contribution open-source ou collaboration technique sur le dépôt GitHub.

---

## 📬 Contact & Dépôt

- **Dépôt GitHub & Releases** : https://github.com/hentatikais/gestion-declaration-mensuelle
- **Documentation complète** : [GUIDE_UTILISATION.md](GUIDE_UTILISATION.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [CONTRIBUTING.md](CONTRIBUTING.md)
