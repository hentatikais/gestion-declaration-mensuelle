# 📋 GestionDéclarations v1.0.0-alpha.1 (Édition Qt)

> **Solution complète de gestion des déclarations fiscales mensuelles, facturation, paie, TEJ et impression des moyens de paiement pour les entreprises et cabinets comptables en Tunisie.**

---

## ✨ Fonctionnalités principales

### 🏛️ Déclarations fiscales mensuelles (DGI Tunisie)
- **TVA** : déductions (locaux, importations, immobilisations, frais généraux), régularisations, reports de crédit et ventilation automatique depuis les factures.
- **Retenues à la source (RS)** : 49 codes DGI, gestion du seuil 1 000 DT, ventilation par bénéficiaire et **Export / Import / Rapprochement TEJ (XML DGI)**.
- **TFP & FOPROLOS** : détection automatique du régime par secteur d'activité.
- **Taxes Municipales (TCL)** : base CA/marge, exonérations, **défalcation multi-municipalités (%)** par dossier avec rappel automatique et impression officielle sur la **Page 11 (Section 2)** du formulaire PDF.
- **Droit de consommation, Autres taxes sur le CA & Timbre fiscal**.
- **Impression PDF officielle DGI** (formulaire mensuel arabe + Déclaration Employeur) et **Récapitulatif interactif** (clic sur chaque carte KPI pour le détail, marges brute/nette, comparaison N vs N-1).

### 🧾 Facturation, Tiers & Pilotage
- **Factures Achats / Ventes / Avoirs / N-1** : type d'achat par défaut par fournisseur (dont **Frais généraux** exclus de la marge brute et repris dans l'État de Résultat et les Charges diverses), imports Excel, export **Sage 100**.
- **Fichier Tiers multi-rôles** : fiches complètes, détection/fusion de doublons, synchronisation TEJ, suivi des soldes.
- **Contrats de location (Charges & Produits)** : gestion unifiée des loyers payés (*Charge Cpt 613*, RS sortante & TEJ) et loyers perçus (*Produit Cpt 732*, facturation de vente en 1 clic, TVA locative), date de fin obligatoire au passage à l'état inactif (arrêt exact du calcul du loyer), **Échéancier & Règlements mensuels** avec impression directe de chèque/virement et alertes automatiques (augmentations échues & fins de contrat). Menu dédié *Déclaration → 🏠 Contrats de Location & Loyers*.
- **IRPP / IS, Acomptes provisionnels, État de Résultat & Tableau de bord annuel** : gestion complète des **produits fonciers et financiers côté IS** (loyers perçus 100 % IS, intérêts 100 % IS + RS 20 %, dividendes tunisiens exonérés Art. 48-III, imputation RS estimées) et côté IRPP (revenus hors activité).

### 💼 Module Paie (CNSS · IRPP · CSS)
- **Pointage mensuel & calcul automatique** : jours travaillés, jours fériés, congés, heures supplémentaires et rectification.
- **Régimes de travail 48h et 40h (Art. 90 Code du Travail)** : configurable par dossier (48h : base 208h, +75 % ; 40h : base 173,333h, +25 % puis +50 %).
- **Calendrier, jours fériés, mois supplémentaires (13ᵉ/14ᵉ mois)**, taux **CSS** configurable et **IRPP cumulatif annuel**.
- **Import Excel PolyPaye** multi-mois avec création automatique des salariés, gestion des ouvriers horaires et garde-fou contre les formules Excel non cachées (reconstitution automatique du brut depuis la CNSS) + synchronisation des déclarations mensuelles.
- **Déclaration Trimestrielle CNSS (DS)** : génération manuelle et export fichier CD conforme CNSS Tunisie (*Déclaration → Paie & Déclaration Employeur*).

### 💳 Impression Chèques, Traites (IORT) & Ordres de Virement
- **Banques & Comptes** : comptes bancaires isolés par dossier et catalogue de banques partagé (`Sociétés → Banques & Comptes`).
- **Affectation en direct aux factures fournisseur ouvertes (FIFO)** sur Chèque, Traite et **Ordre de Virement (ligne par ligne)** avec enregistrement automatique du règlement à l'impression.
- **Lancement pré-rempli depuis les factures / règlements** (masquage automatique du panneau d'affectation et verrouillage des lignes si le règlement est déjà affecté).
- **Modèles calibrés intégrés** :
  - **Traite officielle Tunisie (IORT — NT 112.23, `175 × 105 mm`)** imprimée en **A4 Portrait centré horizontalement**, avec découpage automatique du RIB 20 chiffres en 4 blocs.
  - **Amen Bank - Ordre de virement (4 bénéficiaires)** + éditeur visuel avec ajout rapide de lignes de bénéficiaires et scan/OCR (plafond & péremption chéquier).
- **Import complet de l'ancien `cheque_printer.db`** (banques, comptes sans doublons rattachés aux dossiers, modèles, échelonnements et historique).

### 🔒 Sécurité, Multilingue, Retours & Mises à jour
- **Multi-utilisateurs & permissions** par rôle et par dossier, journal d'audit, sauvegardes `.gdbackup`.
- **Multilingue** : Français, العربية (RTL automatique), English — thème clair / sombre.
- **Base de données** : PostgreSQL embarqué (`pgserver`, mode monoposte ou client/serveur réseau) ou SQLite local.
- **Mises à jour automatiques Velopack** via GitHub Releases (`Aide → 🔄 Vérifier les mises à jour…`).
- **Studio Interface & Coordonnées PDF** (`Ctrl+Shift+E`) : personnalisation visuelle des formulaires et calibrage des modèles PDF.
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
git tag -a v1.0.0-alpha.1 -m "GestionDeclarations v1.0.0-alpha.1"
git push origin main v1.0.0-alpha.1
```

---

## 📖 Documentation

- **Manuel complet** : [GUIDE_UTILISATION.md](GUIDE_UTILISATION.md) *(accessible aussi dans l'application via `F1` ou **Aide → Guide d'utilisation**)*.
- **Notes techniques Qt & Build** : [README_QT.md](README_QT.md).
