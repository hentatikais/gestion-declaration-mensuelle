# Feuille de route — Améliorations futures du module Recouvrement (`GestionDeclarations_Qt`)

Ce document recense les fonctionnalités à porter dans `recouvrement_dialog_qt.py` et `recouvrement_pdf_qt.py` en s'inspirant du projet **`C:\projets\cheques_impayes`** (v1.1+).

---

## Priorité 1 — Conformité juridique tunisienne & Chèques impayés (Loi n° 2024-41 / BCT)

- [x] **Support dédié des chèques impayés** (en complément des factures et traites) : N° chèque normalisé 7 chiffres, banque, date d'émission, date de présentation, motif de rejet, statut, attestation/CNP, ARP.
- [x] **Classification automatique `CNP (ANR)` vs `Papillon de rejet`** *(réf. `cheques_impayes/core/dao.py` → `classify_motif_rejet`)* :
  - `CNP (ANR)` (art. 410 ter C.com / BCT) : absence de provision, provision insuffisante/indisponible, compte clôturé, opposition du tireur.
  - `Papillon de rejet` (art. 410 bis C.com / SIBTEL) : signature non conforme, absence de signature, surcharge/rature, chèque barré/irrégulier, discordance chiffres/lettres, endossement irrégulier, décès du tireur, chèque prescrit.
  - **Avis de régularisation Papillon de rejet** (aperçu A4, strictement filtré sur les chèques en vice de forme).
- [x] **Règles Loi n° 2024-41** :
  - Seuil pénal > 5 000 DT (civil uniquement ≤ 5 000 DT) et plafond unitaire 30 000 DT post-02/02/2025.
  - Calcul automatique des **prescriptions** (6 mois cambiaire / 3 ans pénal art. 5 CPP / 15 ans civil art. 402 COC ; 3 ans / 1 an traites art. 335 C.com).
  - Suivi du **préavis de régularisation BCT (7 jours ouvrables)** après présentation avec alerte *« CNP à réclamer à la banque »*.
- [x] **Nouveaux courriers A4 manquants** *(réf. `cheques_impayes/reports/courriers_generator.py`)* :
  - **Banque** : Demande de délivrance de CNP (ANR) après expiration du préavis BCT + Suivi ARP / Restitution.
  - **Débiteur** : Protocole d'accord amiable / reconnaissance de dette + échéancier.
  - **Aperçu avant impression A4 direct** (`QPrintPreviewDialog`) avant tout export PDF.

---

## Priorité 2 — Workflow guidé, Relances & Paiements

- [x] **Barre de workflow de recouvrement guidé & cliquable** *(réf. `cheques_impayes/core/dao.py` → `get_workflow_recommendation`, `advance_workflow_step`)* :
  - Étapes cliquables (`Impayé → Relance → MDM → Amiable / SRC → Judiciaire → Réglé`) permettant de sauter librement des étapes.
  - Recommandation automatique selon les délais configurables (`3 / 15 / 30 / 45 / 90 j`), la nature du titre et l'état de l'accord.
- [x] **Calcul automatique des intérêts légaux BCT (8 %/an)** titre par titre + décompte complet (principal + intérêts + frais bancaires + frais de protêt/huissier).
- [x] **Gestion multi-paiements & échéanciers structurés** :
  - Paiements partiels, remises principal/intérêts, quittances PDF.
  - **Annulation de règlement titre par titre** (ajustant automatiquement le paiement groupé et le statut du dossier).
  - Détection automatique de **rupture d'accord** (échéance dépassée non réglée).
- [x] **Relance WhatsApp / SMS pré-remplie (FR / AR)** *(réf. `build_relance_message`)* depuis la fiche dossier.
- [x] **Attestations de paiement FR / AR / Bilingue** (multi-sociétés émettrices, montant en lettres FR/AR, aperçu A4).

---

## Priorité 3 — Pilotage, Suivi physique & Qualité des données

- [x] **Tableau de bord Recouvrement (KPI + Graphiques + Alertes)** :
  - Encours interne vs SRC, taux de recouvrement, graphique encaissements mensuels (6 derniers mois).
  - Cartes KPI cliquables + bandeau d'alertes proactives (prescriptions < 30 j, préavis BCT expiré, ARP non encaissées, sorties signature en retard).
- [x] **Suivi physique & Inventaire des titres** *(réf. `cheques_impayes/ui/tabs/inventaire_tab.py`)* :
  - Boîtes d'archive & emplacements physiques.
  - **Inventaire physique** par boîte/emplacement (pointage rapide 7 chiffres, détection manquants / mal classés / inconnus, correction d'emplacement en 1 clic, **PV d'inventaire A4**).
  - **Sortie / Retour pour signature certificat** (`mouvements_cheques`) avec alerte retard ≥ 3 jours.
- [x] **Suivi Trésorerie / Remises en caisse** : validation par agent, historique des remises et réimpression de bordereau PDF.
- [x] **Qualité & Audit** :
  - **Contrôle anti-doublon** strict sur `(N° titre + Banque + Débiteur)`.
  - **Recherche globale rapide (`Ctrl+K`)**.
  - **Outil d'audit de cohérence en 1 clic** (statuts dossiers ↔ titres, écarts paiements, intégrité DB) + journal d'audit dédié.
