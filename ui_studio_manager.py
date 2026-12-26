# -*- coding: utf-8 -*-
# ui_studio_manager.py
"""
Gestionnaire de personnalisation d'interface (Studio Fenêtres & Onglets) — PySide6.
Stockage JSON dans %APPDATA%/GestionDeclarations/ :
  - ui_layout.json        : ordre/visibilité/libellés sidebar, onglets personnalisés, tailles/titres/colonnes des fenêtres
  - custom_tabs_data.json : données saisies dans les onglets personnalisés (par société, par déclaration ou global)
"""
from __future__ import annotations

import ast
import copy
import json
import logging
import operator
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import QDate, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDateEdit, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QScrollArea, QTableWidget, QTextEdit,
    QVBoxLayout, QWidget,
)

from config_manager import APP_DIR
from theme_qt import COLORS

logger = logging.getLogger(__name__)

UI_LAYOUT_FILE = APP_DIR / "ui_layout.json"
CUSTOM_TABS_DATA_FILE = APP_DIR / "custom_tabs_data.json"

DEFAULT_SIDEBAR_ITEMS: list[dict[str, Any]] = [
    {"id": "societes",    "icon": "🏢 ", "label": "Sociétés",        "visible": True},
    {"id": "retenues",    "icon": "👤 ", "label": "Retenues",        "visible": True},
    {"id": "tfp",         "icon": "📊 ", "label": "TFP / FOPROLOS",  "visible": True},
    {"id": "dc",          "icon": "🏭 ", "label": "Droit Conso.",    "visible": True},
    {"id": "tva",         "icon": "💰 ", "label": "TVA",             "visible": True},
    {"id": "autres",      "icon": "📋 ", "label": "Autres taxes CA", "visible": True},
    {"id": "factures",    "icon": "🧾 ", "label": "Factures",        "visible": True},
    {"id": "municipales", "icon": "🏛️ ", "label": "Taxes Munic.",   "visible": True},
    {"id": "recap",       "icon": "📈 ", "label": "Récapitulatif",   "visible": True},
]

CUSTOMIZABLE_WINDOWS: list[tuple[str, str]] = [
    ("SocieteDialog",          "Fiche Société (Création / Modification)"),
    ("TiersCreateDialogQt",    "Fiche Tiers (Création / Modification)"),
    ("AchatFactureDialogQt",   "Facture d'Achat"),
    ("VenteFactureDialogQt",   "Facture de Vente"),
    ("TejExportDialog",        "Export TEJ (XML & Certificats RS)"),
    ("PaieDialogQt",           "Journal de Paie Mensuelle"),
    ("IrppIsAcomptesDialogQt", "IRPP / IS & Acomptes Provisionnels"),
    ("EtatResultatDialogQt",   "État de Résultat Comptable & Fiscal"),
    ("MainWindow",             "Fenêtre principale (MainWindow)"),
]

DEFAULT_WINDOW_FIELDS: dict[str, list[dict[str, Any]]] = {
    "SocieteDialog": [
        {"key": "nature_dossier",       "label": "Nature du dossier (PM/PP)",    "type": "text",     "x": 20,  "y": 20,  "w": 310, "h": 50, "visible": True},
        {"key": "teledeclaration",      "label": "Télédéclaration",              "type": "checkbox", "x": 350, "y": 28,  "w": 260, "h": 34, "visible": True},
        {"key": "raison_sociale",       "label": "Raison sociale *",             "type": "text",     "x": 20,  "y": 80,  "w": 310, "h": 50, "visible": True},
        {"key": "identifiant_fiscal",   "label": "Identifiant fiscal (MF) *",    "type": "text",     "x": 350, "y": 80,  "w": 310, "h": 50, "visible": True},
        {"key": "registre_commerce",    "label": "Registre de commerce",         "type": "text",     "x": 20,  "y": 140, "w": 200, "h": 50, "visible": True},
        {"key": "affiliation_cnss",     "label": "Affiliation CNSS",             "type": "text",     "x": 230, "y": 140, "w": 200, "h": 50, "visible": True},
        {"key": "telephone",            "label": "Téléphone",                    "type": "text",     "x": 440, "y": 140, "w": 220, "h": 50, "visible": True},
        {"key": "email",                "label": "Email",                        "type": "text",     "x": 20,  "y": 200, "w": 310, "h": 50, "visible": True},
        {"key": "adresse",              "label": "Adresse",                      "type": "text",     "x": 350, "y": 200, "w": 310, "h": 50, "visible": True},
        {"key": "code_postal",          "label": "Code postal",                  "type": "text",     "x": 20,  "y": 260, "w": 150, "h": 50, "visible": True},
        {"key": "ville",                "label": "Ville",                        "type": "text",     "x": 180, "y": 260, "w": 150, "h": 50, "visible": True},
        {"key": "activite",             "label": "Activité",                     "type": "text",     "x": 350, "y": 260, "w": 310, "h": 50, "visible": True},
        {"key": "type_activite",        "label": "Type d'activité",              "type": "text",     "x": 20,  "y": 320, "w": 310, "h": 50, "visible": True},
        {"key": "taux_accident_travail","label": "Taux Accident du Travail (AT)","type": "number",   "x": 350, "y": 320, "w": 310, "h": 50, "visible": True},
        {"key": "is_active",            "label": "Société active",               "type": "checkbox", "x": 20,  "y": 385, "w": 200, "h": 34, "visible": True},
    ],
    "TiersCreateDialogQt": [
        {"key": "type_tiers",           "label": "Type principal",               "type": "text",     "x": 20,  "y": 20,  "w": 300, "h": 50, "visible": True},
        {"key": "roles_cumules",        "label": "Rôles cumulés (F/C/S/B)",      "type": "checkbox", "x": 340, "y": 28,  "w": 320, "h": 34, "visible": True},
        {"key": "nom",                  "label": "Nom / Raison Sociale *",       "type": "text",     "x": 20,  "y": 80,  "w": 300, "h": 50, "visible": True},
        {"key": "compte_tiers",         "label": "Compte tiers",                 "type": "text",     "x": 340, "y": 80,  "w": 320, "h": 50, "visible": True},
        {"key": "cin",                  "label": "CIN (8 chiffres)",             "type": "text",     "x": 20,  "y": 140, "w": 300, "h": 50, "visible": True},
        {"key": "date_naissance",       "label": "Date de naissance",            "type": "date",     "x": 340, "y": 140, "w": 320, "h": 50, "visible": True},
        {"key": "identifiant_fiscal",   "label": "Matricule Fiscal",             "type": "text",     "x": 20,  "y": 200, "w": 640, "h": 50, "visible": True},
        {"key": "telephone",            "label": "Téléphone",                    "type": "text",     "x": 20,  "y": 260, "w": 300, "h": 50, "visible": True},
        {"key": "email",                "label": "Email",                        "type": "text",     "x": 340, "y": 260, "w": 320, "h": 50, "visible": True},
        {"key": "banque_beneficiaire",  "label": "Banque bénéficiaire",          "type": "text",     "x": 20,  "y": 320, "w": 300, "h": 50, "visible": True},
        {"key": "rib",                  "label": "RIB bancaire (20 chiffres)",   "type": "text",     "x": 340, "y": 320, "w": 320, "h": 50, "visible": True},
        {"key": "adresse",              "label": "Adresse",                      "type": "text",     "x": 20,  "y": 380, "w": 300, "h": 50, "visible": True},
        {"key": "notes",                "label": "Notes",                        "type": "multiline","x": 340, "y": 380, "w": 320, "h": 80, "visible": True},
    ],
    "AchatFactureDialogQt": [
        {"key": "fournisseur",          "label": "Fournisseur *",                "type": "text",     "x": 20,  "y": 20,  "w": 640, "h": 50, "visible": True},
        {"key": "numero_facture",       "label": "N° Facture *",                 "type": "text",     "x": 20,  "y": 80,  "w": 300, "h": 50, "visible": True},
        {"key": "date_facture",         "label": "Date facture",                 "type": "date",     "x": 340, "y": 80,  "w": 320, "h": 50, "visible": True},
        {"key": "type_achat",           "label": "Type d'achat",                 "type": "text",     "x": 20,  "y": 140, "w": 300, "h": 50, "visible": True},
        {"key": "type_facture",         "label": "Nature (Facture / Avoir)",     "type": "text",     "x": 340, "y": 140, "w": 320, "h": 50, "visible": True},
        {"key": "timbre_fiscal",        "label": "Timbre fiscal",                "type": "number",   "x": 20,  "y": 200, "w": 300, "h": 50, "visible": True},
        {"key": "is_facture_n1",        "label": "Rattacher à la marge N-1 (%)", "type": "checkbox", "x": 340, "y": 208, "w": 320, "h": 34, "visible": True},
        {"key": "total_ht",             "label": "Total HT",                     "type": "number",   "x": 20,  "y": 270, "w": 200, "h": 50, "visible": True},
        {"key": "total_tva",            "label": "Total TVA",                    "type": "number",   "x": 240, "y": 270, "w": 200, "h": 50, "visible": True},
        {"key": "total_ttc",            "label": "Total TTC",                    "type": "number",   "x": 460, "y": 270, "w": 200, "h": 50, "visible": True},
    ],
    "VenteFactureDialogQt": [
        {"key": "client",               "label": "Client *",                     "type": "text",     "x": 20,  "y": 20,  "w": 640, "h": 50, "visible": True},
        {"key": "numero_facture",       "label": "N° Facture *",                 "type": "text",     "x": 20,  "y": 80,  "w": 300, "h": 50, "visible": True},
        {"key": "date_facture",         "label": "Date facture",                 "type": "date",     "x": 340, "y": 80,  "w": 320, "h": 50, "visible": True},
        {"key": "type_vente",           "label": "Type de vente",                "type": "text",     "x": 20,  "y": 140, "w": 300, "h": 50, "visible": True},
        {"key": "timbre_fiscal",        "label": "Timbre fiscal",                "type": "number",   "x": 340, "y": 140, "w": 320, "h": 50, "visible": True},
        {"key": "total_ht",             "label": "Total HT",                     "type": "number",   "x": 20,  "y": 210, "w": 200, "h": 50, "visible": True},
        {"key": "total_tva",            "label": "Total TVA",                    "type": "number",   "x": 240, "y": 210, "w": 200, "h": 50, "visible": True},
        {"key": "total_ttc",            "label": "Total TTC",                    "type": "number",   "x": 460, "y": 210, "w": 200, "h": 50, "visible": True},
    ],
    "PaieDialogQt": [
        {"key": "salarie_nom",          "label": "Col 0 : Salarié",              "type": "text",     "x": 20,  "y": 20,  "w": 300, "h": 48, "visible": True},
        {"key": "cin",                  "label": "Col 1 : CIN",                  "type": "text",     "x": 340, "y": 20,  "w": 150, "h": 48, "visible": True},
        {"key": "date_naissance",       "label": "Col 2 : Date Naiss.",          "type": "date",     "x": 500, "y": 20,  "w": 160, "h": 48, "visible": True},
        {"key": "salaire_brut",         "label": "Col 3 : Salaire Brut",         "type": "number",   "x": 20,  "y": 80,  "w": 200, "h": 48, "visible": True},
        {"key": "retenue_cnss",         "label": "Col 4 : CNSS Sal. (9.68%)",    "type": "number",   "x": 240, "y": 80,  "w": 200, "h": 48, "visible": True},
        {"key": "cnss_patronale",       "label": "Col 5 : CNSS Pat. (17.07%+AT)","type": "number",   "x": 460, "y": 80,  "w": 200, "h": 48, "visible": True},
        {"key": "salaire_imposable",    "label": "Col 6 : Imposable",            "type": "number",   "x": 20,  "y": 140, "w": 200, "h": 48, "visible": True},
        {"key": "rs_irpp",              "label": "Col 7 : RS / IRPP",            "type": "number",   "x": 240, "y": 140, "w": 200, "h": 48, "visible": True},
        {"key": "css_salarie",          "label": "Col 8 : CSS (0.5%)",           "type": "number",   "x": 460, "y": 140, "w": 200, "h": 48, "visible": True},
        {"key": "net_a_payer",          "label": "Col 9 : Net à payer",          "type": "number",   "x": 20,  "y": 200, "w": 300, "h": 48, "visible": True},
        {"key": "soumis_tfp",           "label": "Col 10 : TFP",                 "type": "checkbox", "x": 340, "y": 208, "w": 140, "h": 34, "visible": True},
        {"key": "soumis_foprolos",      "label": "Col 11 : FOPRO",               "type": "checkbox", "x": 500, "y": 208, "w": 160, "h": 34, "visible": True},
    ],
    "IrppIsAcomptesDialogQt": [
        {"key": "regime",               "label": "Régime (IS / IRPP)",           "type": "text",     "x": 20,  "y": 20,  "w": 300, "h": 50, "visible": True},
        {"key": "benefice_fiscal",      "label": "Bénéfice fiscal / Revenu net", "type": "number",   "x": 340, "y": 20,  "w": 320, "h": 50, "visible": True},
        {"key": "ca_ttc_local",         "label": "CA TTC Local (Min 0.2%)",      "type": "number",   "x": 20,  "y": 80,  "w": 300, "h": 50, "visible": True},
        {"key": "ca_ttc_export",        "label": "CA TTC Export (Min 0.1%)",     "type": "number",   "x": 340, "y": 80,  "w": 320, "h": 50, "visible": True},
        {"key": "impot_n_minus_1",      "label": "Impôt N-1 (Base 3×30%)",       "type": "number",   "x": 20,  "y": 140, "w": 300, "h": 50, "visible": True},
        {"key": "rs_subies",            "label": "RS Subies annuelles",          "type": "number",   "x": 340, "y": 140, "w": 320, "h": 50, "visible": True},
        {"key": "credit_reporte",       "label": "Crédit reporté N-1",           "type": "number",   "x": 20,  "y": 200, "w": 300, "h": 50, "visible": True},
    ],
    "EtatResultatDialogQt": [
        {"key": "ventes_ht",            "label": "Ventes HT",                    "type": "number",   "x": 20,  "y": 20,  "w": 300, "h": 50, "visible": True},
        {"key": "achats_ht",            "label": "Achats HT (hors Immo)",        "type": "number",   "x": 340, "y": 20,  "w": 320, "h": 50, "visible": True},
        {"key": "charges_personnel",    "label": "Charges de personnel",         "type": "number",   "x": 20,  "y": 80,  "w": 300, "h": 50, "visible": True},
        {"key": "dotations",            "label": "Dotations amortissements 681", "type": "number",   "x": 340, "y": 80,  "w": 320, "h": 50, "visible": True},
        {"key": "resultat_fiscal",      "label": "Résultat Fiscal Imposable",    "type": "number",   "x": 20,  "y": 140, "w": 640, "h": 50, "visible": True},
    ],
    "MainWindow": [
        {"key": "sidebar",              "label": "Barre latérale (Modules)",     "type": "label",    "x": 20,  "y": 20,  "w": 180, "h": 360, "visible": True},
        {"key": "header",               "label": "En-tête Société & Période",    "type": "text",     "x": 220, "y": 20,  "w": 440, "h": 54,  "visible": True},
        {"key": "workspace",            "label": "Zone principale des onglets",  "type": "multiline","x": 220, "y": 90,  "w": 440, "h": 240, "visible": True},
        {"key": "statusbar",            "label": "Barre d'état (Net à payer)",   "type": "text",     "x": 220, "y": 345, "w": 440, "h": 36,  "visible": True},
    ],
}

WINDOW_COLUMNS: dict[str, list[str]] = {
    "PaieDialogQt": [
        "Salarié", "CIN", "Date Naiss.", "Salaire Brut", "CNSS Sal.",
        "CNSS Pat.", "Imposable", "RS / IRPP", "CSS", "Net à payer", "TFP", "FOPRO",
    ],
    "TejExportDialog": [
        "Sélection", "N° Facture", "Date Fac.", "Fournisseur", "MF / CIN",
        "Total TTC", "Taux RS %", "Montant RS", "Date Paiement", "N° Déclarant",
        "Statut Seuil", "Base RS", "Groupe",
    ],
    "MainWindow": [],
    "IrppIsAcomptesDialogQt": [],
    "TiersCreateDialogQt": [],
    "AchatFactureDialogQt": [],
    "VenteFactureDialogQt": [],
    "EtatResultatDialogQt": ["Rubrique", "Montant (DT)"],
}

DEFAULT_BUILTIN_TAB_FIELDS: dict[str, list[dict[str, Any]]] = {
    "societes": [
        {"key": "header_soc",      "label": "🏢 Gestion des Sociétés & Déclarations", "type": "label",    "x": 20,  "y": 15,  "w": 660, "h": 34, "default": ""},
        {"key": "liste_societes",  "label": "Liste des dossiers (Sociétés)",          "type": "multiline","x": 20,  "y": 60,  "w": 320, "h": 190, "default": ""},
        {"key": "liste_decls",     "label": "Déclarations mensuelles du dossier",     "type": "multiline","x": 360, "y": 60,  "w": 320, "h": 190, "default": ""},
        {"key": "actions_soc",     "label": "Actions : Nouvelle / Modifier / Paie",   "type": "text",     "x": 20,  "y": 265, "w": 660, "h": 50, "default": ""},
    ],
    "retenues": [
        {"key": "header_rs",       "label": "👤 Retenues à la Source (Art. 52 CIRPPIS)", "type": "label",  "x": 20,  "y": 15,  "w": 660, "h": 34, "default": ""},
        {"key": "traite_sal",      "label": "Traitements & Salaires (IRPP / CSS)",     "type": "number",  "x": 20,  "y": 60,  "w": 320, "h": 54, "default": "0.000"},
        {"key": "honoraires_loy",  "label": "Honoraires & Loyers (5% / 10% / 15%)",    "type": "number",  "x": 360, "y": 60,  "w": 320, "h": 54, "default": "0.000"},
        {"key": "marches_1",       "label": "Marchés ≥ 1 000 DT (1% / 1.5%)",          "type": "number",  "x": 20,  "y": 128, "w": 320, "h": 54, "default": "0.000"},
        {"key": "tva_rs",          "label": "Retenue TVA (25% / 100%)",                "type": "number",  "x": 360, "y": 128, "w": 320, "h": 54, "default": "0.000"},
        {"key": "details_rs",      "label": "Tableau détaillé des retenues (TEJ)",     "type": "multiline","x": 20, "y": 196, "w": 660, "h": 130, "default": ""},
    ],
    "tfp": [
        {"key": "header_tfp",      "label": "📊 TFP & FOPROLOS",                       "type": "label",   "x": 20,  "y": 15,  "w": 660, "h": 34, "default": ""},
        {"key": "assiette_tfp",    "label": "Masse salariale brute imposable",         "type": "number",  "x": 20,  "y": 60,  "w": 320, "h": 54, "default": "0.000"},
        {"key": "taux_tfp",        "label": "Taux TFP (1% Industrie / 2% Autres)",     "type": "number",  "x": 360, "y": 60,  "w": 320, "h": 54, "default": "2.000"},
        {"key": "montant_tfp",     "label": "TFP due (après report / ristourne)",      "type": "number",  "x": 20,  "y": 128, "w": 320, "h": 54, "default": "0.000"},
        {"key": "montant_foprolos","label": "FOPROLOS (1%)",                           "type": "number",  "x": 360, "y": 128, "w": 320, "h": 54, "default": "0.000"},
    ],
    "dc": [
        {"key": "header_dc",       "label": "🏭 Droit de Consommation",                "type": "label",   "x": 20,  "y": 15,  "w": 660, "h": 34, "default": ""},
        {"key": "dc_base",         "label": "Base imposable / Quantités",              "type": "number",  "x": 20,  "y": 60,  "w": 320, "h": 54, "default": "0.000"},
        {"key": "dc_deductible",   "label": "Droit de consommation déductible",        "type": "number",  "x": 360, "y": 60,  "w": 320, "h": 54, "default": "0.000"},
        {"key": "dc_net",          "label": "Droit de consommation net à payer",       "type": "number",  "x": 20,  "y": 128, "w": 660, "h": 54, "default": "0.000"},
    ],
    "tva": [
        {"key": "header_tva",      "label": "💰 Taxe sur la Valeur Ajoutée (TVA)",     "type": "label",   "x": 20,  "y": 15,  "w": 660, "h": 34, "default": ""},
        {"key": "ca_7",            "label": "CA Imposable 7 %",                        "type": "number",  "x": 20,  "y": 60,  "w": 210, "h": 54, "default": "0.000"},
        {"key": "ca_13",           "label": "CA Imposable 13 %",                       "type": "number",  "x": 245, "y": 60,  "w": 210, "h": 54, "default": "0.000"},
        {"key": "ca_19",           "label": "CA Imposable 19 %",                       "type": "number",  "x": 470, "y": 60,  "w": 210, "h": 54, "default": "0.000"},
        {"key": "tva_collectee",   "label": "Total TVA Collectée",                     "type": "number",  "x": 20,  "y": 128, "w": 320, "h": 54, "default": "0.000"},
        {"key": "tva_deductible",  "label": "Total TVA Déductible (Imm. & Expl.)",     "type": "number",  "x": 360, "y": 128, "w": 320, "h": 54, "default": "0.000"},
        {"key": "report_tva",      "label": "Report crédit TVA mois précédent",        "type": "number",  "x": 20,  "y": 196, "w": 320, "h": 54, "default": "0.000"},
        {"key": "tva_nette",       "label": "TVA à payer / Crédit à reporter",         "type": "number",  "x": 360, "y": 196, "w": 320, "h": 54, "default": "0.000"},
    ],
    "autres": [
        {"key": "header_autres",   "label": "📋 Autres Taxes sur le CA & Timbre",      "type": "label",   "x": 20,  "y": 15,  "w": 660, "h": 34, "default": ""},
        {"key": "fodec",           "label": "FODEC (1 %)",                             "type": "number",  "x": 20,  "y": 60,  "w": 320, "h": 54, "default": "0.000"},
        {"key": "timbre_fiscal",   "label": "Droit de Timbre Fiscal",                  "type": "number",  "x": 360, "y": 60,  "w": 320, "h": 54, "default": "0.000"},
        {"key": "autres_taxes_ca", "label": "Autres contributions sectorielles",       "type": "multiline","x": 20, "y": 128, "w": 660, "h": 110, "default": ""},
    ],
    "factures": [
        {"key": "header_fact",     "label": "🧾 Journal des Factures (Achats & Ventes)", "type": "label", "x": 20,  "y": 15,  "w": 660, "h": 34, "default": ""},
        {"key": "factures_achats", "label": "Tableau des Factures d'Achat",            "type": "multiline","x": 20, "y": 60,  "w": 320, "h": 180, "default": ""},
        {"key": "factures_ventes", "label": "Tableau des Factures de Vente",           "type": "multiline","x": 360,"y": 60,  "w": 320, "h": 180, "default": ""},
        {"key": "sync_tva_rs",     "label": "Synchronisation automatique TVA / RS",    "type": "checkbox", "x": 20, "y": 255, "w": 340, "h": 34, "default": ""},
    ],
    "municipales": [
        {"key": "header_mun",      "label": "🏛️ Taxes Municipales (TCL / Hôtelière)",  "type": "label",   "x": 20,  "y": 15,  "w": 660, "h": 34, "default": ""},
        {"key": "tcl_ca_local",    "label": "CA Local brut (0.2 %)",                   "type": "number",  "x": 20,  "y": 60,  "w": 320, "h": 54, "default": "0.000"},
        {"key": "tcl_ca_export",   "label": "CA Export brut (0.1 %)",                  "type": "number",  "x": 360, "y": 60,  "w": 320, "h": 54, "default": "0.000"},
        {"key": "tcl_total",       "label": "Total TCL due",                           "type": "number",  "x": 20,  "y": 128, "w": 660, "h": 54, "default": "0.000"},
    ],
    "recap": [
        {"key": "header_recap",    "label": "📈 Récapitulatif Mensuel & Exports",      "type": "label",   "x": 20,  "y": 15,  "w": 660, "h": 34, "default": ""},
        {"key": "recap_table",     "label": "Tableau synthèse des impôts et taxes",    "type": "multiline","x": 20, "y": 60,  "w": 660, "h": 160, "default": ""},
        {"key": "total_a_payer",   "label": "Total général à payer (DT)",              "type": "number",  "x": 20,  "y": 235, "w": 320, "h": 54, "default": "0.000"},
        {"key": "exports_pdf",     "label": "Exports : PDF Officiel / TEJ / Excel",    "type": "text",    "x": 360, "y": 235, "w": 320, "h": 54, "default": ""},
    ],
}


def default_ui_layout() -> dict[str, Any]:
    return {
        "sidebar": copy.deepcopy(DEFAULT_SIDEBAR_ITEMS),
        "builtin_tabs": {},
        "custom_tabs": [],
        "windows": {},
    }


def _normalize_layout(raw: Any) -> dict[str, Any]:
    base = default_ui_layout()
    if not isinstance(raw, dict):
        return base

    # Sidebar : préserver l'ordre choisi et ajouter d'éventuels nouveaux items natifs
    raw_sb = raw.get("sidebar")
    if isinstance(raw_sb, list) and raw_sb:
        by_id_def = {it["id"]: it for it in DEFAULT_SIDEBAR_ITEMS}
        seen: set[str] = set()
        sb_clean: list[dict[str, Any]] = []
        for entry in raw_sb:
            if not isinstance(entry, dict):
                continue
            nid = str(entry.get("id", "")).strip()
            if nid not in by_id_def or nid in seen:
                continue
            seen.add(nid)
            d = by_id_def[nid]
            sb_clean.append({
                "id": nid,
                "icon": str(entry.get("icon", d["icon"])),
                "label": str(entry.get("label", d["label"])) or d["label"],
                "visible": True if nid == "societes" else bool(entry.get("visible", True)),
            })
        for d in DEFAULT_SIDEBAR_ITEMS:
            if d["id"] not in seen:
                sb_clean.append(copy.deepcopy(d))
        base["sidebar"] = sb_clean

    # Onglets intégrés (disposition visuelle personnalisée des champs)
    raw_bt = raw.get("builtin_tabs")
    if isinstance(raw_bt, dict):
        bt_clean: dict[str, dict[str, Any]] = {}
        for tid, v in raw_bt.items():
            if not isinstance(v, dict):
                continue
            raw_bf = v.get("fields")
            bf_clean: list[dict[str, Any]] = []
            if isinstance(raw_bf, list):
                for idx, bf in enumerate(raw_bf):
                    if not isinstance(bf, dict):
                        continue
                    fk = str(bf.get("key", "")).strip() or f"champ_{idx + 1}"
                    bf_clean.append({
                        "key": fk,
                        "label": str(bf.get("label", fk)),
                        "type": str(bf.get("type", "text")),
                        "label_pos": str(bf.get("label_pos", "top")) if bf.get("label_pos") in ("top", "left", "right", "hidden") else "top",
                        "default": str(bf.get("default", "")),
                        "x": int(bf.get("x", 20)),
                        "y": int(bf.get("y", 20 + idx * 60)),
                        "w": max(80, int(bf.get("w", 300) or 300)),
                        "h": max(28, int(bf.get("h", 50) or 50)),
                    })
            bt_clean[str(tid)] = {"fields": bf_clean}
        base["builtin_tabs"] = bt_clean

    # Onglets personnalisés
    raw_ct = raw.get("custom_tabs")
    if isinstance(raw_ct, list):
        ct_clean: list[dict[str, Any]] = []
        used_ids: set[str] = set()
        for t in raw_ct:
            if not isinstance(t, dict):
                continue
            tid = str(t.get("id", "")).strip()
            if not tid or tid in used_ids:
                continue
            used_ids.add(tid)
            fields_clean: list[dict[str, Any]] = []
            for f in (t.get("fields") or []):
                if not isinstance(f, dict):
                    continue
                fk = str(f.get("key", "")).strip()
                fl = str(f.get("label", "")).strip()
                ft = str(f.get("type", "text")).strip().lower()
                if ft not in ("text", "multiline", "number", "date", "combo", "formula", "checkbox", "section", "label", "image", "link", "card"):
                    ft = "text"
                if fk and fl:
                    f_item: dict[str, Any] = {
                        "key": fk,
                        "label": fl,
                        "type": ft,
                        "label_pos": str(f.get("label_pos", "top")) if f.get("label_pos") in ("top", "left", "right", "hidden") else "top",
                        "default": f.get("default", ""),
                        "options": str(f.get("options", "")),
                        "tooltip": str(f.get("tooltip", "")),
                        "required": bool(f.get("required", False)),
                    }
                    if f.get("x") is not None and f.get("y") is not None:
                        f_item["x"] = int(f.get("x", 20))
                        f_item["y"] = int(f.get("y", 20))
                        f_item["w"] = max(80, int(f.get("w", 280) or 280))
                        f_item["h"] = max(28, int(f.get("h", 48) or 48))
                    fields_clean.append(f_item)
            scope = str(t.get("scope", "societe")).strip().lower()
            if scope not in ("societe", "declaration", "global"):
                scope = "societe"
            ct_clean.append({
                "id": tid,
                "icon": str(t.get("icon", "📌 ")),
                "label": str(t.get("label", "Onglet personnalisé")).strip() or "Onglet personnalisé",
                "scope": scope,
                "visible": bool(t.get("visible", True)),
                "fields": fields_clean,
            })
        base["custom_tabs"] = ct_clean

    # Fenêtres
    raw_win = raw.get("windows")
    if isinstance(raw_win, dict):
        win_clean: dict[str, dict[str, Any]] = {}
        for k, v in raw_win.items():
            if not isinstance(v, dict):
                continue
            hc = v.get("hidden_columns", [])
            hc_clean = [int(x) for x in hc if isinstance(x, (int, float)) or (isinstance(x, str) and x.strip().isdigit())]
            raw_wf = v.get("fields")
            wf_clean: list[dict[str, Any]] = []
            if isinstance(raw_wf, list):
                for wf in raw_wf:
                    if not isinstance(wf, dict):
                        continue
                    wk = str(wf.get("key", "")).strip()
                    if not wk:
                        continue
                    wf_entry: dict[str, Any] = {
                        "key": wk,
                        "label": str(wf.get("label", wk)),
                        "type": str(wf.get("type", "text")),
                        "label_pos": str(wf.get("label_pos", "left")) if wf.get("label_pos") in ("top", "left", "right", "hidden") else "left",
                        "x": int(wf.get("x", 20)),
                        "y": int(wf.get("y", 20)),
                        "w": max(24, int(wf.get("w", 280) or 280)),
                        "h": max(18, int(wf.get("h", 48) or 48)),
                        "visible": bool(wf.get("visible", True)),
                    }
                    if isinstance(wf.get("target_subtab"), int):
                        wf_entry["target_subtab"] = wf["target_subtab"]
                    wf_clean.append(wf_entry)
            raw_st_meta = v.get("subtabs_meta")
            st_meta_clean: dict[str, dict[str, Any]] = {}
            if isinstance(raw_st_meta, dict):
                for sk, sv in raw_st_meta.items():
                    if isinstance(sv, dict):
                        st_meta_clean[str(sk)] = {
                            "title": str(sv.get("title", "")).strip(),
                            "visible": bool(sv.get("visible", True)),
                        }
            raw_cst = v.get("custom_subtabs")
            cst_clean: list[dict[str, Any]] = []
            if isinstance(raw_cst, list):
                used_st_ids: set[str] = set()
                for st_it in raw_cst:
                    if not isinstance(st_it, dict):
                        continue
                    stid = str(st_it.get("id", "")).strip()
                    if not stid or stid in used_st_ids:
                        continue
                    used_st_ids.add(stid)
                    st_flds = [dict(f) for f in (st_it.get("fields") or []) if isinstance(f, dict)]
                    cst_clean.append({
                        "id": stid,
                        "title": str(st_it.get("title", "Nouvel onglet")).strip() or "Nouvel onglet",
                        "fields": st_flds,
                    })
            raw_cw = v.get("column_widths")
            cw_clean: dict[str, int] = {}
            if isinstance(raw_cw, dict):
                for ck_i, cv_i in raw_cw.items():
                    if str(ck_i).isdigit() and isinstance(cv_i, (int, float)) and int(cv_i) > 0:
                        cw_clean[str(ck_i)] = int(cv_i)
            raw_co = v.get("column_order")
            co_clean = [x for x in raw_co if isinstance(x, int) and x >= 0] if isinstance(raw_co, list) else []
            win_clean[str(k)] = {
                "title": str(v.get("title", "")).strip(),
                "width": max(0, int(v.get("width", 0) or 0)),
                "height": max(0, int(v.get("height", 0) or 0)),
                "font_size": max(0, int(v.get("font_size", 0) or 0)),
                "hidden_columns": sorted(set(hc_clean)),
                "column_widths": cw_clean,
                "column_order": co_clean,
                "fields": wf_clean,
                "subtabs_meta": st_meta_clean,
                "custom_subtabs": cst_clean,
            }
        base["windows"] = win_clean

    # Thème & densité cabinet
    raw_theme = raw.get("theme")
    if isinstance(raw_theme, dict):
        dens = str(raw_theme.get("density", "normal")).strip().lower()
        if dens not in ("compact", "normal", "comfort"):
            dens = "normal"
        gfs = max(0, min(16, int(raw_theme.get("global_font_size", 0) or 0)))
        acc = str(raw_theme.get("accent_color", "")).strip()
        if acc and not (acc.startswith("#") and len(acc) == 7):
            acc = ""
        base["theme"] = {"density": dens, "global_font_size": gfs, "accent_color": acc}
    else:
        base.setdefault("theme", {"density": "normal", "global_font_size": 0, "accent_color": ""})

    # Profils par rôle
    base["active_profile"] = str(raw.get("active_profile", "default") or "default").strip()
    raw_profs = raw.get("role_profiles")
    if isinstance(raw_profs, dict):
        base["role_profiles"] = {str(pk): pv for pk, pv in raw_profs.items() if isinstance(pv, dict)}
    else:
        base.setdefault("role_profiles", {})

    return base


def get_ui_layout(path: Optional[Path] = None) -> dict[str, Any]:
    target = path or UI_LAYOUT_FILE
    if not target.exists():
        return default_ui_layout()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        return _normalize_layout(raw)
    except Exception as e:
        logger.warning(f"get_ui_layout: lecture échouée ({e}), utilisation des valeurs par défaut.")
        return default_ui_layout()


def save_ui_layout(layout: dict[str, Any], path: Optional[Path] = None) -> dict[str, Any]:
    target = path or UI_LAYOUT_FILE
    clean = _normalize_layout(layout)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
    return clean


def reset_ui_layout(path: Optional[Path] = None) -> dict[str, Any]:
    return save_ui_layout(default_ui_layout(), path=path)


def apply_theme_customization(widget: QWidget, layout: Optional[dict[str, Any]] = None) -> None:
    """Applique la densité (compact/normal/comfort), la taille de police globale et la couleur d'accent."""
    try:
        th = (layout or get_ui_layout()).get("theme") or {}
        dens = str(th.get("density", "normal"))
        spacing_map = {"compact": 4, "normal": 8, "comfort": 13}
        sp_val = spacing_map.get(dens, 8)
        if dens != "normal":
            for fl in widget.findChildren(QFormLayout):
                fl.setVerticalSpacing(sp_val)
        gfs = int(th.get("global_font_size", 0) or 0)
        if 8 <= gfs <= 16:
            f = widget.font()
            f.setPointSize(gfs)
            widget.setFont(f)
        acc = str(th.get("accent_color", "")).strip()
        if acc.startswith("#") and len(acc) == 7:
            COLORS["primary"] = acc
    except Exception as e:
        logger.debug(f"apply_theme_customization: {e}")


def sync_layout_to_db(db_manager: Any, layout: dict[str, Any], profile_name: str = "default") -> bool:
    """Sauvegarde la configuration Studio Interface dans PostgreSQL/SQLite pour partage multi-postes."""
    if db_manager is None or getattr(db_manager, "engine", None) is None:
        return False
    try:
        from sqlalchemy import text
        payload = json.dumps(_normalize_layout(layout), ensure_ascii=False)
        with db_manager.engine.begin() as conn:
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS studio_ui_profiles ("
                "profile_name VARCHAR(80) PRIMARY KEY, "
                "layout_json TEXT NOT NULL, "
                "updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
            ))
            res = conn.execute(
                text("UPDATE studio_ui_profiles SET layout_json = :js, updated_at = CURRENT_TIMESTAMP WHERE profile_name = :pn"),
                {"js": payload, "pn": profile_name},
            )
            if res.rowcount == 0:
                conn.execute(
                    text("INSERT INTO studio_ui_profiles (profile_name, layout_json) VALUES (:pn, :js)"),
                    {"pn": profile_name, "js": payload},
                )
        return True
    except Exception as e:
        logger.warning(f"sync_layout_to_db: {e}")
        return False


def load_layout_from_db(db_manager: Any, profile_name: str = "default") -> Optional[dict[str, Any]]:
    """Charge la configuration Studio Interface depuis PostgreSQL/SQLite."""
    if db_manager is None or getattr(db_manager, "engine", None) is None:
        return None
    try:
        from sqlalchemy import text
        with db_manager.engine.connect() as conn:
            row = conn.execute(
                text("SELECT layout_json FROM studio_ui_profiles WHERE profile_name = :pn"),
                {"pn": profile_name},
            ).fetchone()
            if row and row[0]:
                return _normalize_layout(json.loads(str(row[0])))
    except Exception as e:
        logger.debug(f"load_layout_from_db: {e}")
    return None


def _load_custom_data_store(path: Optional[Path] = None) -> dict[str, Any]:
    target = path or CUSTOM_TABS_DATA_FILE
    try:
        if not target.exists():
            return {}
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_custom_data_store(store: dict[str, Any], path: Optional[Path] = None) -> None:
    target = path or CUSTOM_TABS_DATA_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(store, indent=2, ensure_ascii=False), encoding="utf-8")


def get_custom_tab_values(tab_id: str, scope_key: str, path: Optional[Path] = None) -> dict[str, Any]:
    store = _load_custom_data_store(path)
    tab_bucket = store.get(tab_id, {})
    vals = tab_bucket.get(scope_key, {}) if isinstance(tab_bucket, dict) else {}
    return vals if isinstance(vals, dict) else {}


def save_custom_tab_values(tab_id: str, scope_key: str, values: dict[str, Any], path: Optional[Path] = None) -> None:
    store = _load_custom_data_store(path)
    if tab_id not in store or not isinstance(store[tab_id], dict):
        store[tab_id] = {}
    store[tab_id][scope_key] = values
    _save_custom_data_store(store, path)


# Widgets réels hors dictionnaire `_fields` (clé Studio → attribut de la fenêtre)
SPECIAL_FIELD_ATTRS: dict[str, str] = {
    "nature_dossier": "_rb_pm",
    "teledeclaration": "_teledecl_check",
    "identifiant_fiscal": "_mf_num",
    "type_activite": "_type_combo",
    "type_tiers": "_type_combo",
    "roles_cumules": "_chk_role_fourn",
    "date_naissance": "_date_naissance_edit",
    "taux_accident_travail": "_spin_taux_at",
    "is_active": "_active_check",
    "tva_defaut_taux": "_tva_taux_combo",
    "tva_defaut_regime": "_tva_regime_combo",
    "type_achat_defaut": "_type_achat_defaut_combo",
    "rs_applicable": "_chk_rs_applicable",
    "rs_defaut_taux": "_rs_taux_combo",
    "is_bailleur": "_chk_bailleur",
    "salarie_societe_id": "_cb_sal_societe",
    "matricule_cnss": "_ed_mat_cnss",
    "poste_salarie": "_ed_poste_sal",
    "date_entree": "_date_entree_edit",
    "salarie_actif": "_chk_sal_actif",
    "date_sortie": "_date_sortie_edit",
    "salaire_base": "_sp_sal_base",
    "prime_transport": "_sp_prime_transport",
    "prime_presence": "_sp_prime_presence",
    "prime_rendement": "_sp_prime_rendement",
    "prime_anciennete": "_sp_prime_anciennete",
    "autres_primes": "_sp_autres_primes",
    "chef_famille": "_chk_chef_famille",
    "nb_enfants": "_sp_enf_charge",
    "nb_enfants_etudiants": "_sp_enf_etud",
    "nb_enfants_handicapes": "_sp_enf_hand",
    "nb_parents_charge": "_sp_parents_charge",
    "autres_deductions_irpp": "_sp_autres_ded_irpp",
}


def resolve_field_widget(root: QWidget, key: str) -> Optional[QWidget]:
    """Retourne le vrai widget Qt correspondant à une clé de champ du Studio."""
    attr = SPECIAL_FIELD_ATTRS.get(key)
    if attr:
        w_sp = getattr(root, attr, None)
        if isinstance(w_sp, QWidget):
            return w_sp
    fd = getattr(root, "_fields", None)
    if isinstance(fd, dict):
        w_f = fd.get(key)
        if isinstance(w_f, QWidget):
            return w_f
    # Fallback générique : attribut direct sur la fenêtre ou objectName Qt
    if key:
        w_direct = getattr(root, key, None)
        if isinstance(w_direct, QWidget):
            return w_direct
        w_named = root.findChild(QWidget, key)
        if isinstance(w_named, QWidget):
            return w_named
    return None


def _layout_contains(lay: Any, w: QWidget) -> bool:
    for i in range(lay.count()):
        it = lay.itemAt(i)
        if it is None:
            continue
        iw = it.widget()
        if iw is not None and (iw is w or iw.isAncestorOf(w)):
            return True
        il = it.layout()
        if il is not None and _layout_contains(il, w):
            return True
    return False


def _item_contains(item: Any, w: QWidget) -> bool:
    if item is None:
        return False
    iw = item.widget()
    if iw is not None:
        return iw is w or iw.isAncestorOf(w)
    il = item.layout()
    return il is not None and _layout_contains(il, w)


_SUPPRESS_AUTO_CUSTOMIZE: bool = False


def _reorder_form_rows(root: QWidget, cfg_fields: list[dict[str, Any]]) -> None:
    """Réordonne les lignes des QFormLayout selon Y, et fusionne sur la même ligne
    deux champs placés au même Y (±16 px) côte à côte (X2 > X1 + 30)."""
    targets: list[tuple[QWidget, int, int]] = []
    for wf in cfg_fields:
        w_t = resolve_field_widget(root, str(wf.get("key", "")))
        if w_t is not None:
            targets.append((w_t, int(wf.get("y", 0)), int(wf.get("x", 0))))
    if not targets:
        return
    role_lbl = QFormLayout.ItemRole.LabelRole
    role_fld = QFormLayout.ItemRole.FieldRole
    role_span = QFormLayout.ItemRole.SpanningRole
    for fl in root.findChildren(QFormLayout):
        n = fl.rowCount()
        if n < 2:
            continue
        rows: list[tuple[tuple[float, float], int]] = []
        last_key: tuple[float, float] = (-1e9, 0.0)
        for r in range(n):
            l_it = fl.itemAt(r, role_lbl)
            f_it = fl.itemAt(r, role_fld) or fl.itemAt(r, role_span)
            hits = [(float(y), float(x)) for (w_t, y, x) in targets if _item_contains(f_it, w_t) or _item_contains(l_it, w_t)]
            if hits:
                k = min(hits)
                last_key = k
            else:
                k = (last_key[0], last_key[1] + 0.001 * (r + 1))
            rows.append((k, r))

        sorted_rows = sorted(rows, key=lambda t: (t[0][0], t[0][1], t[1]))
        order = [r for _, r in sorted_rows]

        # Grouper les lignes qui partagent le même Y (±16 px) avec X croissant (fusion sur la même ligne)
        groups: list[list[int]] = []
        group_ys: list[float] = []
        group_xs: list[float] = []
        has_merge = False
        for (ry, rx), r in sorted_rows:
            if (
                groups
                and ry > -1e8
                and abs(ry - group_ys[-1]) <= 16.0
                and rx > group_xs[-1] + 30.0
            ):
                groups[-1].append(r)
                group_xs[-1] = rx
                has_merge = True
            else:
                groups.append([r])
                group_ys.append(ry)
                group_xs.append(rx)

        if order == list(range(n)) and not has_merge:
            continue

        spanning = [fl.itemAt(r, role_span) is not None for r in range(n)]
        taken: list[tuple[Any, Any]] = []
        for _ in range(n):
            res = fl.takeRow(0)
            taken.append((res.labelItem, res.fieldItem))

        def _append_to_hbox(hb: QHBoxLayout, lab_obj: Any, fld_obj: Any) -> None:
            # Retirer un éventuel stretch final avant d'ajouter à droite
            if hb.count() > 0:
                last_i = hb.itemAt(hb.count() - 1)
                if last_i is not None and last_i.spacerItem() is not None:
                    hb.takeAt(hb.count() - 1)
            hb.addSpacing(10)
            if isinstance(lab_obj, QWidget):
                hb.addWidget(lab_obj)
            elif lab_obj is not None:
                hb.addLayout(lab_obj)
            if isinstance(fld_obj, QWidget):
                hb.addWidget(fld_obj)
            elif fld_obj is not None:
                hb.addLayout(fld_obj)
            hb.addStretch()

        for grp in groups:
            r0 = grp[0]
            l0, f0 = taken[r0]
            lab0 = (l0.widget() or l0.layout()) if l0 is not None else None
            fld0 = (f0.widget() or f0.layout()) if f0 is not None else None

            if len(grp) > 1:
                if isinstance(fld0, QHBoxLayout):
                    hb = fld0
                else:
                    hb = QHBoxLayout()
                    hb.setSpacing(8)
                    if isinstance(fld0, QWidget):
                        hb.addWidget(fld0, stretch=1)
                    elif fld0 is not None:
                        hb.addLayout(fld0)
                for r_extra in grp[1:]:
                    le, fe = taken[r_extra]
                    labe = (le.widget() or le.layout()) if le is not None else None
                    flde = (fe.widget() or fe.layout()) if fe is not None else None
                    _append_to_hbox(hb, labe, flde)
                fld0 = hb

            if lab0 is not None and fld0 is not None:
                fl.addRow(lab0, fld0)
            elif fld0 is not None:
                if spanning[r0] and len(grp) == 1:
                    fl.addRow(fld0)
                else:
                    fl.addRow("", fld0)
            elif lab0 is not None:
                fl.addRow(lab0)


def apply_window_customization(widget: QWidget, window_key: str, layout: Optional[dict[str, Any]] = None) -> None:
    """Applique la personnalisation (titre, taille, taille police, colonnes masquées, ordre/fusion champs) à une fenêtre Qt."""
    if layout is None and _SUPPRESS_AUTO_CUSTOMIZE:
        return
    try:
        cfg = (layout or get_ui_layout()).get("windows", {}).get(window_key)
        if not cfg:
            from theme_qt import auto_fit_dialog
            auto_fit_dialog(widget)
            return
        title = cfg.get("title", "")
        if title:
            widget.setWindowTitle(title)
        w = int(cfg.get("width", 0) or 0)
        h = int(cfg.get("height", 0) or 0)
        if w >= 400 and h >= 300:
            widget.resize(w, h)
        fs = int(cfg.get("font_size", 0) or 0)
        if 7 <= fs <= 18:
            f = widget.font()
            f.setPointSize(fs)
            widget.setFont(f)
        hidden_cols = set(cfg.get("hidden_columns") or [])
        col_widths = cfg.get("column_widths") if isinstance(cfg.get("column_widths"), dict) else {}
        col_order = cfg.get("column_order") if isinstance(cfg.get("column_order"), list) else []
        known_cols = WINDOW_COLUMNS.get(window_key) or []
        if hidden_cols or known_cols or col_widths or col_order:
            for tbl in widget.findChildren(QTableWidget):
                for col_i in range(tbl.columnCount()):
                    tbl.setColumnHidden(col_i, col_i in hidden_cols)
                    cw_val = int(col_widths.get(str(col_i), 0) or 0)
                    if cw_val >= 24:
                        tbl.setColumnWidth(col_i, cw_val)
                if col_order:
                    hdr_h = tbl.horizontalHeader()
                    if hdr_h is not None:
                        for visual_pos, logical_idx in enumerate(col_order):
                            if isinstance(logical_idx, int) and 0 <= logical_idx < tbl.columnCount():
                                cur_vis = hdr_h.visualIndex(logical_idx)
                                if cur_vis >= 0 and cur_vis != visual_pos:
                                    hdr_h.moveSection(cur_vis, visual_pos)
        # Appliquer visibilité et libellé sur tous les champs résolus (_fields + SPECIAL_FIELD_ATTRS)
        for wf in (cfg.get("fields") or []):
            fk = str(wf.get("key") or "")
            if not fk:
                continue
            ed = resolve_field_widget(widget, fk)
            if ed is None:
                continue
            is_vis = bool(wf.get("visible", True))
            lbl_pos = wf.get("label_pos", "left")
            if hasattr(ed, "setVisible"):
                ed.setVisible(is_vis)
            for fl in widget.findChildren(QFormLayout):
                lbl_w = fl.labelForField(ed)
                hit_row = -1
                if lbl_w is not None:
                    for r_i in range(fl.rowCount()):
                        l_it0 = fl.itemAt(r_i, QFormLayout.ItemRole.LabelRole)
                        if l_it0 is not None and l_it0.widget() is lbl_w:
                            hit_row = r_i
                            break
                else:
                    # Rechercher aussi si `ed` est imbriqué dans un QHBoxLayout/QWidget de la ligne
                    for r_i in range(fl.rowCount()):
                        f_item = fl.itemAt(r_i, QFormLayout.ItemRole.FieldRole)
                        if _item_contains(f_item, ed):
                            l_item = fl.itemAt(r_i, QFormLayout.ItemRole.LabelRole)
                            lbl_w = l_item.widget() if l_item is not None else None
                            hit_row = r_i
                            break
                if lbl_w is None:
                    det = ed.property("_studio_detached_label")
                    if isinstance(det, QWidget):
                        lbl_w = det
                if lbl_w is not None:
                    if not is_vis or lbl_pos == "hidden":
                        lbl_w.setVisible(False)
                    else:
                        lbl_w.setVisible(True)
                        if isinstance(lbl_w, QLabel) and wf.get("label"):
                            txt_l = str(wf["label"]).strip()
                            lbl_w.setText(txt_l if txt_l.endswith(":") else f"{txt_l} :")
                        # Déplacer physiquement le libellé au-dessus (top) ou à droite (right) dans le QFormLayout
                        if hit_row >= 0 and lbl_pos in ("top", "right") and not ed.property("_studio_detached_label"):
                            taken_l = fl.takeRow(hit_row)
                            l_it_x: Any = taken_l.labelItem
                            f_it_x: Any = taken_l.fieldItem
                            lab_w = l_it_x.widget() if l_it_x is not None else None
                            fld_o = (f_it_x.widget() or f_it_x.layout()) if f_it_x is not None else None
                            if lab_w is not None and fld_o is not None:
                                ed.setProperty("_studio_detached_label", lab_w)
                                if lbl_pos == "top":
                                    box_l: Any = QVBoxLayout()
                                    box_l.setContentsMargins(0, 0, 0, 0)
                                    box_l.setSpacing(2)
                                    box_l.addWidget(lab_w)
                                    if isinstance(fld_o, QWidget):
                                        box_l.addWidget(fld_o)
                                    else:
                                        box_l.addLayout(fld_o)
                                else:
                                    box_l = QHBoxLayout()
                                    box_l.setContentsMargins(0, 0, 0, 0)
                                    box_l.setSpacing(6)
                                    if isinstance(fld_o, QWidget):
                                        box_l.addWidget(fld_o, stretch=1)
                                    else:
                                        box_l.addLayout(fld_o)
                                    box_l.addWidget(lab_w)
                                fl.insertRow(hit_row, box_l)
                                break
        # Appliquer les personnalisations d'onglets internes (renommage, visibilité, sous-onglets personnalisés)
        from PySide6.QtWidgets import QTabWidget as _QTabWidget
        tw_win = widget.findChild(_QTabWidget)
        if tw_win is not None:
            st_meta = cfg.get("subtabs_meta") or {}
            if isinstance(st_meta, dict):
                for sk, sv in st_meta.items():
                    if not isinstance(sv, dict) or not str(sk).isdigit():
                        continue
                    idx_st = int(sk)
                    if 0 <= idx_st < tw_win.count():
                        if sv.get("title"):
                            tw_win.setTabText(idx_st, str(sv["title"]))
                        if idx_st > 0 and "visible" in sv:
                            tw_win.setTabVisible(idx_st, bool(sv["visible"]))
            cst_list = cfg.get("custom_subtabs") or []
            if isinstance(cst_list, list) and cst_list:
                existing_st_ids: set[Any] = set()
                for i in range(tw_win.count()):
                    w_i = tw_win.widget(i)
                    if w_i is not None:
                        existing_st_ids.add(w_i.property("_studio_subtab_id"))
                for st_def in cst_list:
                    if not isinstance(st_def, dict):
                        continue
                    st_id = str(st_def.get("id", "")).strip()
                    if not st_id or st_id in existing_st_ids:
                        continue
                    tab_payload = {
                        "id": f"win_{window_key}_{st_id}",
                        "icon": "",
                        "label": str(st_def.get("title", "Onglet perso")),
                        "scope": "societe",
                        "visible": True,
                        "fields": st_def.get("fields") or [
                            {"key": "notes", "label": "Observations", "type": "multiline", "default": "", "x": 20, "y": 20, "w": 420, "h": 110}
                        ],
                    }
                    soc_ref = getattr(widget, "societe_id", None)
                    cw = CustomTabWidgetQt(
                        tab_payload,
                        get_context_cb=(lambda s=soc_ref: (s, None)),
                        parent=tw_win,
                    )
                    cw.setProperty("_studio_subtab_id", st_id)
                    tw_win.addTab(cw, str(st_def.get("title", "Onglet perso")))
                    existing_st_ids.add(st_id)
            # Déplacer un champ vers un autre sous-onglet interne si `target_subtab` est défini
            for wf in (cfg.get("fields") or []):
                t_sub = wf.get("target_subtab")
                if t_sub is None or not isinstance(t_sub, int) or not (0 <= t_sub < tw_win.count()):
                    continue
                fk = str(wf.get("key") or "")
                ed = resolve_field_widget(widget, fk) if fk else None
                dest_page = tw_win.widget(t_sub)
                if ed is None or dest_page is None or dest_page.isAncestorOf(ed):
                    continue
                # Trouver le QFormLayout source contenant `ed`
                src_fl: Optional[QFormLayout] = None
                src_row = -1
                for fl in widget.findChildren(QFormLayout):
                    for r_i in range(fl.rowCount()):
                        f_item = fl.itemAt(r_i, QFormLayout.ItemRole.FieldRole) or fl.itemAt(r_i, QFormLayout.ItemRole.SpanningRole)
                        if _item_contains(f_item, ed):
                            src_fl = fl
                            src_row = r_i
                            break
                    if src_fl is not None:
                        break
                if src_fl is None or src_row < 0:
                    continue
                dest_fl = dest_page.findChild(QFormLayout)
                if dest_fl is None:
                    dest_lay = dest_page.layout()
                    if isinstance(dest_lay, (QVBoxLayout, QHBoxLayout)):
                        dest_fl = QFormLayout()
                        dest_lay.addLayout(dest_fl)
                if dest_fl is None:
                    continue
                taken_row = src_fl.takeRow(src_row)
                l_item_t: Any = taken_row.labelItem
                f_item_t: Any = taken_row.fieldItem
                lab_o = (l_item_t.widget() or l_item_t.layout()) if l_item_t is not None else None
                fld_o = (f_item_t.widget() or f_item_t.layout()) if f_item_t is not None else None
                if lab_o is not None and fld_o is not None:
                    dest_fl.addRow(lab_o, fld_o)
                elif fld_o is not None:
                    dest_fl.addRow(fld_o)
        # Appliquer l'ordre / la position verticale et fusion horizontale des champs déplacés dans le Studio
        if cfg.get("fields"):
            _reorder_form_rows(widget, cfg.get("fields") or [])
        apply_theme_customization(widget, layout=layout)
        # Adaptation automatique si aucune taille manuelle n'a été forcée dans le Studio
        if not (w >= 400 and h >= 300):
            from theme_qt import auto_fit_dialog
            auto_fit_dialog(widget)
        else:
            from theme_qt import clamp_dialog_to_screen
            clamp_dialog_to_screen(widget)
        install_studio_shortcut(widget, window_key)
    except Exception as e:
        logger.debug(f"apply_window_customization({window_key}): {e}")


def install_studio_shortcut(widget: QWidget, window_key: str) -> None:
    """Installe le raccourci Ctrl+Shift+E sur toute fenêtre personnalisable pour ouvrir le Studio dessus."""
    if _SUPPRESS_AUTO_CUSTOMIZE or widget.property("_studio_shortcut_installed"):
        return
    try:
        from PySide6.QtGui import QKeySequence, QShortcut
        sc = QShortcut(QKeySequence("Ctrl+Shift+E"), widget)

        def _open_studio_here() -> None:
            try:
                from ui_studio_dialog_qt import UiStudioDialogQt
                dlg = UiStudioDialogQt(parent=widget, initial_tab=3, initial_window=window_key)
                dlg.layout_applied.connect(lambda: apply_window_customization(widget, window_key))
                dlg.exec()
            except Exception as exc:
                logger.debug(f"install_studio_shortcut({window_key}): {exc}")

        sc.activated.connect(_open_studio_here)
        widget.setProperty("_studio_shortcut_installed", True)
        widget.setProperty("_studio_shortcut_ref", sc)
    except Exception:
        pass


def _safe_eval_formula(expr: str, env: dict[str, float]) -> float:
    """Évalue une formule arithmétique simple (+, -, *, /, parenthèses, variables) sans eval()."""
    expr = (expr or "").strip().lstrip("=").strip()
    if not expr:
        return 0.0
    ops_bin: dict[type[ast.operator], Callable[[float, float], float]] = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: lambda a, b: a / b if abs(b) > 1e-12 else 0.0,
    }
    ops_un: dict[type[ast.unaryop], Callable[[float], float]] = {
        ast.UAdd: operator.pos,
        ast.USub: operator.neg,
    }

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.Name):
            return float(env.get(node.id, 0.0))
        if isinstance(node, ast.BinOp):
            fn_b = ops_bin.get(type(node.op))
            if fn_b is not None:
                return float(fn_b(_eval(node.left), _eval(node.right)))
        if isinstance(node, ast.UnaryOp):
            fn_u = ops_un.get(type(node.op))
            if fn_u is not None:
                return float(fn_u(_eval(node.operand)))
        raise ValueError("Expression non supportée")

    try:
        tree = ast.parse(expr, mode="eval")
        return round(_eval(tree), 3)
    except Exception:
        return 0.0


class CustomTabWidgetQt(QWidget):
    """Onglet dynamique généré depuis une définition d'onglet personnalisé (`ui_layout.json`)."""

    def __init__(
        self,
        tab_def: dict[str, Any],
        get_context_cb: Optional[Callable[[], tuple[Optional[int], Optional[int]]]] = None,
        data_path: Optional[Path] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.tab_def = tab_def
        self._get_context = get_context_cb
        self._data_path = data_path
        self._editors: dict[str, tuple[str, QWidget]] = {}
        self._formulas: list[tuple[str, str, QLineEdit]] = []
        self._required_keys: dict[str, str] = {}
        self._build_ui()
        self.load_data()

    def _scope_key(self) -> str:
        scope = self.tab_def.get("scope", "societe")
        if scope == "global":
            return "global"
        soc_id, decl_id = (None, None)
        if self._get_context:
            try:
                soc_id, decl_id = self._get_context()
            except Exception:
                soc_id, decl_id = (None, None)
        if scope == "declaration":
            return f"decl_{decl_id}" if decl_id is not None else (f"soc_{soc_id}" if soc_id is not None else "global")
        return f"soc_{soc_id}" if soc_id is not None else "global"

    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setContentsMargins(16, 14, 16, 14)
        vl.setSpacing(10)

        hdr = QHBoxLayout()
        title = f"{self.tab_def.get('icon', '📌 ')}{self.tab_def.get('label', 'Onglet personnalisé')}"
        lbl_t = QLabel(f"<b>{title}</b>")
        lbl_t.setStyleSheet(f"font-size: 12.5pt; color: {COLORS.get('primary', '#2563EB')};")
        hdr.addWidget(lbl_t)
        hdr.addStretch()

        scope_lbl_map = {
            "societe": "📁 Données par société",
            "declaration": "📅 Données par déclaration",
            "global": "🌐 Données globales",
        }
        self._lbl_scope = QLabel(scope_lbl_map.get(self.tab_def.get("scope", "societe"), ""))
        self._lbl_scope.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:9pt; font-style:italic;")
        hdr.addWidget(self._lbl_scope)
        vl.addLayout(hdr)

        form_host = QWidget()
        fields = self.tab_def.get("fields") or []
        use_canvas = bool(fields) and any("x" in f and "y" in f for f in fields)

        if not fields:
            fl = QFormLayout(form_host)
            empty = QLabel("Aucun champ configuré pour cet onglet. Ajoutez des champs dans Outils → 🎨 Studio Interface.")
            empty.setWordWrap(True)
            empty.setStyleSheet(f"color:{COLORS['text_secondary']}; font-style:italic; padding:12px;")
            fl.addRow(empty)
        elif use_canvas:
            max_x, max_y = 640, 420
            for idx_f, f in enumerate(fields):
                key = f["key"]
                lbl = f["label"]
                ftype = f.get("type", "text")
                fx = int(f.get("x", 20))
                fy = int(f.get("y", 20 + idx_f * 64))
                fw = max(100, int(f.get("w", 300)))
                fh = max(32, int(f.get("h", 54 if ftype != "multiline" else 95)))
                max_x = max(max_x, fx + fw + 30)
                max_y = max(max_y, fy + fh + 30)

                box = QWidget(form_host)
                box.setGeometry(fx, fy, fw, fh)
                lbl_pos = f.get("label_pos", "top")
                if ftype == "label":
                    bv = QVBoxLayout(box)
                    bv.setContentsMargins(2, 2, 2, 2)
                    ed: QWidget = QLabel(f"<b>{lbl}</b>")
                    ed.setStyleSheet(f"color:{COLORS.get('primary', '#2563EB')}; font-size:11pt;")
                    bv.addWidget(ed)
                elif ftype == "section":
                    bv = QVBoxLayout(box)
                    bv.setContentsMargins(2, 2, 2, 2)
                    bv.setSpacing(3)
                    sec_lbl = QLabel(f"<b>{lbl}</b>")
                    sec_lbl.setStyleSheet(f"color:{COLORS.get('primary', '#2563EB')}; font-size:10pt;")
                    line = QFrame()
                    line.setFrameShape(QFrame.Shape.HLine)
                    line.setStyleSheet(f"color:{COLORS['border']};")
                    bv.addWidget(sec_lbl)
                    bv.addWidget(line)
                elif ftype == "image":
                    bv = QVBoxLayout(box)
                    bv.setContentsMargins(2, 2, 2, 2)
                    img_lbl = QLabel()
                    img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    img_path = str(f.get("options") or f.get("default") or "").strip()
                    pm = QPixmap(img_path) if img_path and Path(img_path).exists() else QPixmap()
                    if not pm.isNull():
                        img_lbl.setPixmap(pm.scaled(max(24, fw - 8), max(24, fh - 8), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                    else:
                        img_lbl.setText(f"🖼️ {lbl}\n(Image introuvable)")
                        img_lbl.setStyleSheet(f"border:1px dashed {COLORS['text_muted']}; border-radius:6px; color:{COLORS['text_secondary']}; background:{COLORS['surface_alt']};")
                    if f.get("tooltip"):
                        img_lbl.setToolTip(str(f["tooltip"]))
                    bv.addWidget(img_lbl)
                elif ftype == "link":
                    bv = QVBoxLayout(box)
                    bv.setContentsMargins(2, 2, 2, 2)
                    target_url = str(f.get("options") or f.get("default") or "").strip()
                    btn_lnk = QPushButton(f"🔗 {lbl}")
                    btn_lnk.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_lnk.setStyleSheet(
                        f"QPushButton{{background:{COLORS.get('primary', '#2563EB')}; color:white; "
                        f"border-radius:6px; padding:6px 12px; font-weight:600;}}"
                    )
                    if target_url:
                        btn_lnk.setToolTip(str(f.get("tooltip") or target_url))
                        def _open_lnk(_checked: bool = False, u: str = target_url) -> None:
                            qurl = QUrl(u) if ("://" in u or u.startswith("mailto:")) else QUrl.fromLocalFile(u)
                            QDesktopServices.openUrl(qurl)
                        btn_lnk.clicked.connect(_open_lnk)
                    bv.addWidget(btn_lnk)
                elif ftype == "card":
                    bv = QVBoxLayout(box)
                    bv.setContentsMargins(0, 0, 0, 0)
                    bg_c = str(f.get("options") or "").strip()
                    if not (bg_c.startswith("#") and len(bg_c) == 7):
                        bg_c = COLORS['surface_alt']
                    card_fr = QFrame()
                    card_fr.setStyleSheet(f"QFrame{{background:{bg_c}; border:1.5px solid {COLORS['border']}; border-radius:8px;}}")
                    cv = QVBoxLayout(card_fr)
                    cv.setContentsMargins(10, 8, 10, 8)
                    c_hdr = QLabel(f"<b>{lbl}</b>")
                    c_hdr.setStyleSheet(f"color:{COLORS.get('primary', '#2563EB')}; border:none; background:transparent;")
                    cv.addWidget(c_hdr)
                    cv.addStretch()
                    bv.addWidget(card_fr)
                    box.lower()
                elif ftype == "checkbox":
                    bv = QVBoxLayout(box)
                    bv.setContentsMargins(2, 2, 2, 2)
                    ed = QCheckBox(lbl)
                    if f.get("tooltip"):
                        ed.setToolTip(str(f["tooltip"]))
                    bv.addWidget(ed)
                    self._editors[key] = (ftype, ed)
                else:
                    if ftype == "multiline":
                        ed = QTextEdit()
                    elif ftype == "number":
                        ed = QDoubleSpinBox()
                        ed.setRange(-999_999_999.0, 999_999_999.0)
                        ed.setDecimals(3)
                        ed.valueChanged.connect(self._recalc_formulas)
                    elif ftype == "date":
                        ed = QDateEdit()
                        ed.setDisplayFormat("dd/MM/yyyy")
                        ed.setCalendarPopup(True)
                        ed.setDate(QDate.currentDate())
                    elif ftype == "combo":
                        ed = QComboBox()
                        opts = [o.strip() for o in str(f.get("options") or "").split(";") if o.strip()]
                        ed.addItems(opts or ["Option 1", "Option 2"])
                    elif ftype == "formula":
                        ed = QLineEdit()
                        ed.setReadOnly(True)
                        ed.setStyleSheet(f"background:{COLORS['surface_alt']}; font-weight:bold; color:{COLORS['success']};")
                        self._formulas.append((key, str(f.get("options") or f.get("default") or ""), ed))
                    else:
                        ed = QLineEdit()

                    if f.get("tooltip"):
                        ed.setToolTip(str(f["tooltip"]))
                    is_req = bool(f.get("required", False))
                    if is_req and ftype != "formula":
                        self._required_keys[key] = lbl
                    lbl_txt = f"{lbl} <span style='color:#DC2626;'>*</span> :" if is_req else f"{lbl} :"
                    lb = QLabel(lbl_txt)
                    lb.setStyleSheet(f"font-weight:600; font-size:9pt; color:{COLORS['text_primary']};")
                    if lbl_pos in ("left", "right"):
                        bh = QHBoxLayout(box)
                        bh.setContentsMargins(2, 2, 2, 2)
                        bh.setSpacing(6)
                        if lbl_pos == "left":
                            bh.addWidget(lb)
                            bh.addWidget(ed, stretch=1)
                        else:
                            bh.addWidget(ed, stretch=1)
                            bh.addWidget(lb)
                    else:
                        bv = QVBoxLayout(box)
                        bv.setContentsMargins(2, 2, 2, 2)
                        bv.setSpacing(2)
                        if lbl_pos != "hidden":
                            bv.addWidget(lb)
                        bv.addWidget(ed)
                    self._editors[key] = (ftype, ed)
            form_host.setMinimumSize(max_x, max_y)
        else:
            fl = QFormLayout(form_host)
            fl.setSpacing(10)
            fl.setContentsMargins(6, 6, 6, 6)
            for f in fields:
                key = f["key"]
                lbl = f["label"]
                ftype = f.get("type", "text")
                if ftype == "label":
                    lb = QLabel(f"<b>{lbl}</b>")
                    lb.setStyleSheet(f"color:{COLORS.get('primary', '#2563EB')}; font-size:11pt;")
                    fl.addRow(lb)
                    continue
                if ftype == "multiline":
                    ed = QTextEdit()
                    ed.setMaximumHeight(95)
                elif ftype == "number":
                    ed = QDoubleSpinBox()
                    ed.setRange(-999_999_999.0, 999_999_999.0)
                    ed.setDecimals(3)
                elif ftype == "date":
                    ed = QDateEdit()
                    ed.setDisplayFormat("dd/MM/yyyy")
                    ed.setCalendarPopup(True)
                    ed.setDate(QDate.currentDate())
                elif ftype == "checkbox":
                    ed = QCheckBox(lbl)
                else:
                    ed = QLineEdit()
                self._editors[key] = (ftype, ed)
                fl.addRow("" if ftype == "checkbox" else f"{lbl} :", ed)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(form_host)
        vl.addWidget(scroll, stretch=1)

        foot = QHBoxLayout()
        self._lbl_status = QLabel("")
        self._lbl_status.setStyleSheet(f"color:{COLORS['success']}; font-weight:600; font-size:9pt;")
        foot.addWidget(self._lbl_status)
        foot.addStretch()
        btn_save = QPushButton("💾 Enregistrer")
        btn_save.setStyleSheet(
            f"QPushButton{{background:{COLORS.get('success', '#10B981')}; color:white; "
            f"border-radius:6px; padding:6px 16px; font-weight:bold;}}"
        )
        btn_save.clicked.connect(self.save_data)
        foot.addWidget(btn_save)
        vl.addLayout(foot)

    def _recalc_formulas(self, *_args) -> None:
        if not self._formulas:
            return
        env: dict[str, float] = {}
        for k, (ft, ed) in self._editors.items():
            if ft == "number" and isinstance(ed, QDoubleSpinBox):
                env[k] = float(ed.value())
        for _fk, expr, ed_f in self._formulas:
            val = _safe_eval_formula(expr, env)
            ed_f.setText(f"{val:.3f}")
            env[_fk] = val

    def load_data(self) -> None:
        sk = self._scope_key()
        vals = get_custom_tab_values(self.tab_def["id"], sk, path=self._data_path)
        defaults = {f["key"]: f.get("default", "") for f in (self.tab_def.get("fields") or [])}
        for key, (ftype, ed) in self._editors.items():
            v = vals.get(key, defaults.get(key, ""))
            if ftype == "multiline" and isinstance(ed, QTextEdit):
                ed.setPlainText(str(v or ""))
            elif ftype == "number" and isinstance(ed, QDoubleSpinBox):
                try:
                    ed.setValue(float(v or 0.0))
                except (TypeError, ValueError):
                    ed.setValue(0.0)
            elif ftype == "date" and isinstance(ed, QDateEdit):
                qd = QDate.fromString(str(v or ""), "yyyy-MM-dd")
                ed.setDate(qd if qd.isValid() else QDate.currentDate())
            elif ftype == "checkbox" and isinstance(ed, QCheckBox):
                ed.setChecked(v if isinstance(v, bool) else str(v).lower() in ("1", "true", "oui"))
            elif ftype == "combo" and isinstance(ed, QComboBox):
                idx_c = ed.findText(str(v or ""))
                if idx_c >= 0:
                    ed.setCurrentIndex(idx_c)
            elif isinstance(ed, QLineEdit):
                ed.setText(str(v or ""))
        self._recalc_formulas()
        self._lbl_status.setText("")

    def save_data(self) -> None:
        self._recalc_formulas()
        vals: dict[str, Any] = {}
        missing_req: list[str] = []
        for key, (ftype, ed) in self._editors.items():
            if ftype == "multiline" and isinstance(ed, QTextEdit):
                txt = ed.toPlainText()
                vals[key] = txt
                if key in self._required_keys and not txt.strip():
                    missing_req.append(self._required_keys[key])
            elif ftype == "number" and isinstance(ed, QDoubleSpinBox):
                vals[key] = round(ed.value(), 3)
            elif ftype == "date" and isinstance(ed, QDateEdit):
                vals[key] = ed.date().toString("yyyy-MM-dd")
            elif ftype == "checkbox" and isinstance(ed, QCheckBox):
                vals[key] = ed.isChecked()
            elif ftype == "combo" and isinstance(ed, QComboBox):
                vals[key] = ed.currentText()
            elif isinstance(ed, QLineEdit):
                txt = ed.text()
                vals[key] = txt
                if key in self._required_keys and not txt.strip():
                    missing_req.append(self._required_keys[key])
        if missing_req:
            self._lbl_status.setStyleSheet("color:#DC2626; font-weight:600; font-size:9pt;")
            self._lbl_status.setText(f"⚠️ Champs obligatoires manquants : {', '.join(missing_req)}")
            return
        save_custom_tab_values(self.tab_def["id"], self._scope_key(), vals, path=self._data_path)
        self._lbl_status.setStyleSheet(f"color:{COLORS['success']}; font-weight:600; font-size:9pt;")
        self._lbl_status.setText("✅ Données enregistrées.")
