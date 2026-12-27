# -*- coding: utf-8 -*-
"""
Import Excel Simple des Factures (Achats & Ventes) + Générateur de fichier exemple (.xlsx)
==========================================================================================
Complète le modèle PolySoft (`Classeur1.xlsx`) avec un format Excel simple, 1 ligne = 1 facture,
utilisable aussi bien pour les Factures d'Achat que pour les Factures de Vente.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from datetime import date, datetime
from typing import Any, Callable, Optional

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from msgbox_qt import styled_critical, styled_info, styled_warning
from theme_qt import COLORS

logger = logging.getLogger(__name__)


# ── Colonnes officielles du Modèle Excel Simple ──────────────────────────────

COLS_ACHAT = [
    "Date",
    "N° Facture",
    "Fournisseur",
    "Matricule Fiscal",
    "Type",
    "Type Achat",
    "HT 19%",
    "HT 13%",
    "HT 7%",
    "HT 0% / Exonéré",
    "FODEC",
    "Timbre",
    "TVA (auto si vide)",
    "TTC (auto si vide)",
]

COLS_VENTE = [
    "Date",
    "N° Facture",
    "Client",
    "Matricule Fiscal",
    "Type",
    "HT 19%",
    "HT 13%",
    "HT 7%",
    "HT 0% / Exonéré",
    "FODEC",
    "Timbre",
    "TVA (auto si vide)",
    "TTC (auto si vide)",
]


def _norm_header(val: Any) -> str:
    txt = str(val or "").strip().lower()
    txt = unicodedata.normalize("NFKD", txt).encode("ascii", "ignore").decode("ascii")
    txt = re.sub(r"[^a-z0-9%]+", " ", txt).strip()
    return txt


def _to_float(val: Any) -> float:
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        try:
            f = float(val)
            return 0.0 if f != f else round(f, 3)  # NaN guard
        except Exception:
            return 0.0
    s = str(val).strip().replace("\xa0", "").replace(" ", "").replace("DT", "").replace("D", "").replace(",", ".")
    if not s or s.lower() in ("nan", "none", "-", "—"):
        return 0.0
    try:
        return round(float(s), 3)
    except ValueError:
        return 0.0


def _to_date(val: Any) -> Optional[date]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "nat"):
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def _norm_type_facture(raw: Any, is_negative: bool = False) -> str:
    s = _norm_header(raw)
    if "avoir" in s or "credit" in s or is_negative:
        return "Avoir"
    if "susp" in s:
        return "Suspension"
    if "export" in s:
        return "Export"
    if "exon" in s:
        return "Exonéré"
    return "Normal"


def _norm_type_achat(raw: Any) -> str:
    s = _norm_header(raw)
    if "immo" in s:
        return "immobilisations"
    if "equip" in s:
        return "equipements_locaux"
    return "autres_locaux"


def generer_modele_excel_factures(filepath: str, mode: str = "achat") -> str:
    """Génère un fichier Excel (.xlsx) exemple prêt à remplir (Achats ou Ventes)."""
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    is_achat = (mode.strip().lower() == "achat")
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Factures Achats" if is_achat else "Factures Ventes"

    headers = COLS_ACHAT if is_achat else COLS_VENTE
    today_s = date.today().strftime("%d/%m/%Y")

    if is_achat:
        sample_rows = [
            [today_s, "FA-2026-001", "STE EXEMPLE FOURNISSEUR", "1234567/A/M/000", "Normal", "Exploitation", 1000.000, 0.0, 0.0, 0.0, 0.0, 1.000, "", ""],
            [today_s, "FA-2026-002", "ATELIER MATERIAUX", "7654321/B/M/000", "Normal", "Exploitation", 500.000, 0.0, 200.000, 0.0, 5.000, 1.000, "", ""],
            [today_s, "AV-2026-001", "STE EXEMPLE FOURNISSEUR", "1234567/A/M/000", "Avoir", "Exploitation", 150.000, 0.0, 0.0, 0.0, 0.0, 0.0, "", ""],
        ]
    else:
        sample_rows = [
            [today_s, "FV-2026-001", "STE CLIENT EXEMPLE", "1112223/C/M/000", "Normal", 1500.000, 0.0, 0.0, 0.0, 15.000, 1.000, "", ""],
            [today_s, "FV-2026-002", "CLIENT PASSAGER", "", "Normal", 0.0, 300.000, 250.000, 0.0, 0.0, 1.000, "", ""],
            [today_s, "AVV-2026-001", "STE CLIENT EXEMPLE", "1112223/C/M/000", "Avoir", 200.000, 0.0, 0.0, 0.0, 2.000, 0.0, "", ""],
        ]

    hdr_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    alt_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.append(headers)
    for col_i in range(1, len(headers) + 1):
        c = ws.cell(row=1, column=col_i)
        c.fill = hdr_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border
    ws.row_dimensions[1].height = 26

    for r_idx, row_vals in enumerate(sample_rows, start=2):
        ws.append(row_vals)
        for col_i, val in enumerate(row_vals, start=1):
            c = ws.cell(row=r_idx, column=col_i)
            c.border = border
            if r_idx % 2 == 1:
                c.fill = alt_fill
            if isinstance(val, (int, float)):
                c.number_format = "#,##0.000"
                c.alignment = Alignment(horizontal="right", vertical="center")
            elif col_i in (1, 2, 5, 6 if is_achat else 5):
                c.alignment = Alignment(horizontal="center", vertical="center")

    widths = [13, 16, 28, 20, 13, 15, 13, 13, 13, 16, 11, 11, 18, 18] if is_achat else [13, 16, 28, 20, 13, 13, 13, 13, 16, 11, 11, 18, 18]
    for col_i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(col_i)].width = w
    ws.freeze_panes = "A2"

    # Onglet Instructions
    ws_doc = wb.create_sheet("Instructions")
    notes = [
        ("Modèle Excel Simple — GestionDéclarations", ""),
        ("1. Format général", "1 ligne = 1 facture. Remplacez les 3 lignes d'exemple par vos propres factures."),
        ("2. Date", "Format JJ/MM/AAAA (ex. 24/12/2026) ou cellule date Excel."),
        ("3. Tiers & Matricule Fiscal", "Si le Fournisseur/Client n'existe pas encore, il est rattaché ou créé automatiquement."),
        ("4. Type", "Valeurs reconnues : Normal (défaut), Avoir, Suspension, Export, Exonéré."),
        ("5. Montants HT par taux", "Renseignez HT 19%, HT 13%, HT 7% et/ou HT 0% / Exonéré (en Dinars, 3 décimales)."),
        ("6. TVA & TTC automatiques", "Laissez TVA et TTC vides : ils sont calculés automatiquement (avec FODEC et Timbre)."),
        ("7. Avoirs", "Indiquez Type = Avoir (montants positifs ou négatifs : le logiciel normalise automatiquement le signe)."),
    ]
    for r_i, (k, v) in enumerate(notes, start=1):
        ws_doc.cell(row=r_i, column=1, value=k).font = Font(bold=True, size=11 if r_i == 1 else 10, color="1E3A8A" if r_i == 1 else "0F172A")
        ws_doc.cell(row=r_i, column=2, value=v).font = Font(size=10)
    ws_doc.column_dimensions["A"].width = 30
    ws_doc.column_dimensions["B"].width = 88

    wb.save(filepath)
    return filepath


def _map_columns(headers: list[Any], is_achat: bool) -> dict[str, int]:
    """Détecte automatiquement les index de colonnes du modèle simple (insensible à la casse/accents)."""
    mapping: dict[str, int] = {}
    for idx, raw in enumerate(headers):
        h = _norm_header(raw)
        if not h:
            continue
        if "date" in h and "date" not in mapping:
            mapping["date"] = idx
        elif any(k in h for k in ("n facture", "num facture", "numero", "facture", "piece", "ref")) and "numero" not in mapping:
            mapping["numero"] = idx
        elif (is_achat and any(k in h for k in ("fournisseur", "tiers", "nom", "raison"))) and "tiers" not in mapping:
            mapping["tiers"] = idx
        elif (not is_achat and any(k in h for k in ("client", "tiers", "nom", "raison"))) and "tiers" not in mapping:
            mapping["tiers"] = idx
        elif any(k in h for k in ("matricule", "mf", "identifiant fiscal", "if")) and "mf" not in mapping:
            mapping["mf"] = idx
        elif "type achat" in h or "nature achat" in h:
            mapping["type_achat"] = idx
        elif h == "type" or "type facture" in h:
            mapping["type_facture"] = idx
        elif "19" in h and "tva" not in h:
            mapping["ht_19"] = idx
        elif "13" in h and "tva" not in h:
            mapping["ht_13"] = idx
        elif "7" in h and "tva" not in h:
            mapping["ht_7"] = idx
        elif any(k in h for k in ("ht 0", "exon", "sans tva", "hors tva", "non soum")) and "ht_0" not in mapping:
            mapping["ht_0"] = idx
        elif h in ("ht", "total ht", "montant ht", "base ht") and "ht_generic" not in mapping:
            mapping["ht_generic"] = idx
        elif "fodec" in h:
            mapping["fodec"] = idx
        elif "timbre" in h:
            mapping["timbre"] = idx
        elif "tva" in h and "19" not in h and "13" not in h and "7" not in h and "tva_tot" not in mapping:
            mapping["tva_tot"] = idx
        elif "ttc" in h and "ttc" not in mapping:
            mapping["ttc"] = idx
    return mapping


def parser_excel_factures_simple(
    filepath: str,
    mode: str = "achat",
    auto_fodec_1pct: bool = False,
    prefer_excel_amounts: bool = True,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Lit un fichier Excel (.xlsx / .xls) au format simple et retourne `(rows, warnings)`.

    - `auto_fodec_1pct` : si True et colonne FODEC vide/0 sur une facture taxable (Normal/Avoir),
      calcule automatiquement FODEC = 1% du HT taxable.
    - `prefer_excel_amounts` : si True et qu'un montant TVA ou TTC saisi dans Excel diffère du calcul
      automatique, conserve le montant Excel tout en signalant l'écart dans `controle_msg`.
      Dans tous les cas, un écart d'arrondi <= 0.010 DT est aligné sur le fichier Excel sans alerte.
    """
    import openpyxl

    is_achat = (mode.strip().lower() == "achat")
    warnings: list[str] = []

    if filepath.lower().endswith(".xls"):
        import pandas as pd
        df = pd.read_excel(filepath, sheet_name=0, header=None)
        raw_rows = df.values.tolist()
    else:
        wb = openpyxl.load_workbook(filepath, data_only=True, read_only=True)
        ws = wb.active
        assert ws is not None
        raw_rows = [list(r) for r in ws.iter_rows(values_only=True)]
        wb.close()

    if not raw_rows:
        return [], ["Le fichier Excel est vide."]

    # Trouver la ligne d'en-tête dans les 10 premières lignes
    header_row_idx = 0
    col_map: dict[str, int] = {}
    for r_i, r_vals in enumerate(raw_rows[:10]):
        m = _map_columns(r_vals, is_achat=is_achat)
        if len(m) >= 3 and ("tiers" in m or "numero" in m):
            header_row_idx = r_i
            col_map = m
            break

    if not col_map:
        return [], [
            "Colonnes non reconnues. Téléchargez le fichier exemple pour voir le format attendu "
            "(Date, N° Facture, Fournisseur/Client, HT 19%, HT 13%, HT 7%, FODEC, Timbre)."
        ]

    parsed: list[dict[str, Any]] = []
    for line_no, r_vals in enumerate(raw_rows[header_row_idx + 1 :], start=header_row_idx + 2):
        def _get(key: str) -> Any:
            idx = col_map.get(key)
            if idx is None or idx >= len(r_vals):
                return None
            return r_vals[idx]

        # Ignorer lignes vides ou lignes de total
        tiers_raw = str(_get("tiers") or "").strip()
        num_raw = str(_get("numero") or "").strip()
        if tiers_raw.lower() in ("nan", "none"):
            tiers_raw = ""
        if num_raw.lower() in ("nan", "none"):
            num_raw = ""
        if not tiers_raw and not num_raw:
            continue
        if tiers_raw.upper().startswith("TOTAL") or num_raw.upper().startswith("TOTAL"):
            continue

        dt_val = _to_date(_get("date")) or date.today()
        mf_raw = str(_get("mf") or "").strip()
        if mf_raw.lower() in ("nan", "none"):
            mf_raw = ""

        ht_19 = _to_float(_get("ht_19"))
        ht_13 = _to_float(_get("ht_13"))
        ht_7 = _to_float(_get("ht_7"))
        ht_0 = _to_float(_get("ht_0"))
        if ht_19 == 0.0 and ht_13 == 0.0 and ht_7 == 0.0 and ht_0 == 0.0 and "ht_generic" in col_map:
            ht_19 = _to_float(_get("ht_generic"))

        fodec = _to_float(_get("fodec"))
        timbre = _to_float(_get("timbre"))
        tva_in = _to_float(_get("tva_tot"))
        ttc_in = _to_float(_get("ttc"))

        is_neg = (ht_19 + ht_13 + ht_7 + ht_0 + ttc_in) < 0.0
        type_f = _norm_type_facture(_get("type_facture"), is_negative=is_neg)
        sign = -1.0 if type_f == "Avoir" else 1.0

        # Normaliser les montants selon le signe (positif pour Normal, négatif pour Avoir)
        ht_19 = round(abs(ht_19) * sign, 3)
        ht_13 = round(abs(ht_13) * sign, 3)
        ht_7 = round(abs(ht_7) * sign, 3)
        ht_0 = round(abs(ht_0) * sign, 3)
        fodec = round(abs(fodec) * sign, 3)
        # Le droit de timbre fiscal n'est jamais remboursé sur un avoir
        timbre = round(abs(timbre), 3)

        # FODEC 1% automatique si demandé et non déjà saisi dans Excel (factures taxables uniquement)
        if auto_fodec_1pct and fodec == 0.0 and type_f not in ("Suspension", "Export", "Exonéré"):
            ht_taxable = round(ht_19 + ht_13 + ht_7, 3)
            if abs(ht_taxable) > 0.0:
                fodec = round(ht_taxable * 0.01, 3)

        # Calcul TVA par taux (en Tunisie le FODEC s'ajoute à la base TVA du taux applicable)
        fodec_target_rate = ""
        if type_f in ("Suspension", "Export", "Exonéré"):
            tva_19 = tva_13 = tva_7 = 0.0
        else:
            b19 = ht_19
            b13 = ht_13
            b7 = ht_7
            if abs(fodec) > 0.0:
                tot_ht_tax = abs(ht_19) + abs(ht_13) + abs(ht_7)
                if tot_ht_tax > 0.0:
                    f19 = round(fodec * (abs(ht_19) / tot_ht_tax), 3) if abs(ht_19) > 0.0 else 0.0
                    f13 = round(fodec * (abs(ht_13) / tot_ht_tax), 3) if abs(ht_13) > 0.0 else 0.0
                    f7 = round(fodec - f19 - f13, 3) if abs(ht_7) > 0.0 else 0.0
                    if abs(ht_7) == 0.0:
                        if abs(ht_13) > 0.0:
                            f13 = round(fodec - f19, 3)
                        else:
                            f19 = fodec
                    b19 = round(ht_19 + f19, 3)
                    b13 = round(ht_13 + f13, 3)
                    b7 = round(ht_7 + f7, 3)
                    fodec_target_rate = "19" if abs(f19) > 0.0 else ("13" if abs(f13) > 0.0 else "7")
                else:
                    b19 = fodec
                    fodec_target_rate = "19"
            tva_19 = round(b19 * 0.19, 3)
            tva_13 = round(b13 * 0.13, 3)
            tva_7 = round(b7 * 0.07, 3)

        total_ht = round(ht_19 + ht_13 + ht_7 + ht_0, 3)
        tva_calc = round(tva_19 + tva_13 + tva_7, 3)
        ttc_calc = round(total_ht + tva_calc + fodec + timbre, 3)

        total_tva = tva_calc
        total_ttc = ttc_calc
        ecart_tva = 0.0
        ecart_ttc = 0.0
        controle_parts: list[str] = []

        # Comparaison TVA saisie dans Excel vs TVA calculée automatiquement
        if abs(tva_in) > 0.0:
            tva_excel = round(abs(tva_in) * sign, 3)
            ecart_tva = round(tva_excel - tva_calc, 3)
            if abs(tva_calc) == 0.0:
                total_tva = tva_excel
                tva_19 = tva_excel
            elif abs(ecart_tva) <= 0.010:
                # Écart d'arrondi minime (<= 10 millimes) -> coller à la facture sans alerte
                total_tva = tva_excel
                if abs(tva_19) > 0.0:
                    tva_19 = round(tva_19 + ecart_tva, 3)
                elif abs(tva_13) > 0.0:
                    tva_13 = round(tva_13 + ecart_tva, 3)
                elif abs(tva_7) > 0.0:
                    tva_7 = round(tva_7 + ecart_tva, 3)
                ecart_tva = 0.0
            else:
                controle_parts.append(f"Écart TVA {ecart_tva:+.3f} D (Excel {tva_excel:.3f} vs Auto {tva_calc:.3f})")
                if prefer_excel_amounts:
                    total_tva = tva_excel
                    if abs(tva_19) > 0.0:
                        tva_19 = round(tva_19 + ecart_tva, 3)
                    elif abs(tva_13) > 0.0:
                        tva_13 = round(tva_13 + ecart_tva, 3)
                    elif abs(tva_7) > 0.0:
                        tva_7 = round(tva_7 + ecart_tva, 3)
                    else:
                        tva_19 = tva_excel

        # Recalculer TTC théorique avec la TVA retenue, puis comparer au TTC saisi dans Excel
        ttc_ref = round(total_ht + total_tva + fodec + timbre, 3)
        total_ttc = ttc_ref
        if abs(ttc_in) > 0.0:
            ttc_excel = round(abs(ttc_in) * sign, 3)
            if abs(total_ht) == 0.0:
                total_ttc = ttc_excel
                total_ht = round(total_ttc - total_tva - fodec - timbre, 3)
                ht_0 = total_ht
            else:
                ecart_ttc = round(ttc_excel - ttc_ref, 3)
                if abs(ecart_ttc) <= 0.010:
                    total_ttc = ttc_excel
                    ecart_ttc = 0.0
                else:
                    controle_parts.append(f"Écart TTC {ecart_ttc:+.3f} D (Excel {ttc_excel:.3f} vs Auto {ttc_ref:.3f})")
                    if prefer_excel_amounts:
                        total_ttc = ttc_excel

        has_ecart = bool(controle_parts)
        controle_msg = " · ".join(controle_parts) if controle_parts else "OK"
        if has_ecart:
            warnings.append(f"Ligne {line_no} ({num_raw or tiers_raw}) : {controle_msg}")

        if abs(total_ttc) == 0.0 and abs(total_ht) == 0.0:
            warnings.append(f"Ligne {line_no} ignorée : montants à 0 ({num_raw or tiers_raw}).")
            continue

        row_dict: dict[str, Any] = {
            "date_facture": dt_val,
            "facture_numero": num_raw or f"IMP-{line_no}",
            "tiers_nom": tiers_raw or ("Fournisseur divers" if is_achat else "Client divers"),
            "mf": mf_raw,
            "type_facture": type_f,
            "type_achat": _norm_type_achat(_get("type_achat")) if is_achat else "Exploitation",
            "ht_19": ht_19,
            "tva_19": tva_19,
            "ht_13": ht_13,
            "tva_13": tva_13,
            "ht_7": ht_7,
            "tva_7": tva_7,
            "ht_0": ht_0,
            "fodec": fodec,
            "fodec_target_rate": fodec_target_rate,
            "timbre": timbre,
            "total_ht": total_ht,
            "total_tva": total_tva,
            "total_ttc": total_ttc,
            "ecart_tva": ecart_tva,
            "ecart_ttc": ecart_ttc,
            "has_ecart": has_ecart,
            "controle_msg": controle_msg,
        }
        parsed.append(row_dict)

    return parsed, warnings


def importer_factures_simple_en_base(
    session: Any,
    declaration_id: int,
    societe_id: int,
    rows: list[dict[str, Any]],
    mode: str = "achat",
    remplacer: bool = False,
) -> dict[str, int]:
    """Insère les factures parsées dans `FactureAchat` ou `FactureVente` avec anti-doublon et rattachement Tiers."""
    from models import (
        DeclarationMensuelle,
        EcheanceLoyer,
        FactureAchat,
        FactureVente,
        Immobilisation,
        RetenueDetail,
        StatutDeclaration,
        Tiers,
        TypeTiers,
    )

    decl_chk = session.get(DeclarationMensuelle, declaration_id)
    if decl_chk is not None and decl_chk.statut in (
        StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE
    ):
        raise ValueError(
            f"Import impossible : la déclaration cible est déjà {decl_chk.statut.value}."
        )

    is_achat = (mode.strip().lower() == "achat")
    ModelCls = FactureAchat if is_achat else FactureVente

    if remplacer:
        old_ids = [
            row_id for (row_id,) in session.query(ModelCls.id).filter_by(declaration_id=declaration_id).all()
        ]
        if old_ids:
            if is_achat:
                session.query(RetenueDetail).filter(
                    RetenueDetail.facture_achat_id.in_(old_ids)
                ).update({RetenueDetail.facture_achat_id: None}, synchronize_session=False)
                session.query(Immobilisation).filter(
                    Immobilisation.facture_achat_id.in_(old_ids)
                ).update({Immobilisation.facture_achat_id: None}, synchronize_session=False)
            else:
                session.query(EcheanceLoyer).filter(
                    EcheanceLoyer.facture_vente_id.in_(old_ids)
                ).update({EcheanceLoyer.facture_vente_id: None}, synchronize_session=False)
        session.query(ModelCls).filter_by(declaration_id=declaration_id).delete(synchronize_session=False)
        session.flush()

    existing_keys: set[tuple[str, str]] = set()
    existing_rows = session.query(ModelCls).filter_by(declaration_id=declaration_id).all()
    for ex in existing_rows:
        t_lbl = (getattr(ex, "fournisseur", None) if is_achat else getattr(ex, "client", None)) or ""
        existing_keys.add(((ex.facture_numero or "").strip().lower(), t_lbl.strip().lower()))

    # Index Tiers existants de la société (ou globaux)
    all_tiers = session.query(Tiers).filter(
        (Tiers.societe_id == societe_id) | (Tiers.societe_id.is_(None))
    ).all()
    tiers_by_nom = {(t.nom or "").strip().lower(): t for t in all_tiers if (t.nom or "").strip()}
    tiers_by_mf = {
        re.sub(r"[^A-Z0-9]", "", (t.identifiant_fiscal or "").upper())[:8]: t
        for t in all_tiers if (t.identifiant_fiscal or "").strip()
    }

    ordre_start = len(existing_rows) + 1
    imported = 0
    skipped_dup = 0
    created_tiers = 0

    for idx, r in enumerate(rows):
        k = (r["facture_numero"].strip().lower(), r["tiers_nom"].strip().lower())
        if not remplacer and k in existing_keys:
            skipped_dup += 1
            continue
        existing_keys.add(k)

        # Résoudre ou créer le Tiers
        mf_key = re.sub(r"[^A-Z0-9]", "", (r["mf"] or "").upper())[:8]
        t_obj = (tiers_by_mf.get(mf_key) if len(mf_key) >= 7 else None) or tiers_by_nom.get(r["tiers_nom"].strip().lower())
        if t_obj is None and r["tiers_nom"].strip():
            t_obj = Tiers(
                societe_id=societe_id,
                nom=r["tiers_nom"].strip(),
                identifiant_fiscal=r["mf"].strip() or None,
                type_tiers=TypeTiers.FOURNISSEUR if is_achat else TypeTiers.CLIENT,
            )
            session.add(t_obj)
            session.flush()
            tiers_by_nom[r["tiers_nom"].strip().lower()] = t_obj
            if len(mf_key) >= 7:
                tiers_by_mf[mf_key] = t_obj
            created_tiers += 1

        if is_achat:
            # En achat, le FODEC éventuel s'intègre dans la base HT du taux TVA applicable (19% / 13% / 7% / 0%)
            f_rate = r.get("fodec_target_rate") or ("19" if abs(r["ht_19"]) > 0.0 else ("13" if abs(r["ht_13"]) > 0.0 else ("7" if abs(r["ht_7"]) > 0.0 else "0")))
            b19_a = round(r["ht_19"] + (r["fodec"] if f_rate == "19" else 0.0), 3)
            b13_a = round(r["ht_13"] + (r["fodec"] if f_rate == "13" else 0.0), 3)
            b7_a = round(r["ht_7"] + (r["fodec"] if f_rate == "7" else 0.0), 3)
            b0_a = round(r["ht_0"] + (r["fodec"] if f_rate == "0" else 0.0), 3)
            fa = FactureAchat(
                declaration_id=declaration_id,
                societe_id=societe_id,
                ordre=ordre_start + idx,
                date_facture=r["date_facture"],
                facture_numero=r["facture_numero"],
                fournisseur=r["tiers_nom"],
                fournisseur_tiers_id=t_obj.id if t_obj is not None else None,
                type_facture=r["type_facture"],
                type_achat=r["type_achat"],
                is_exonere=(r["type_facture"] == "Exonéré"),
                is_suspension=(r["type_facture"] == "Suspension"),
                is_non_assujetti=(r["type_facture"] not in ("Exonéré", "Suspension")),
                base_19=b19_a,
                tva_19=r["tva_19"],
                base_13=b13_a,
                tva_13=r["tva_13"],
                base_7=b7_a,
                tva_7=r["tva_7"],
                base_0=b0_a,
                timbre=r["timbre"],
                total_ht=round(b19_a + b13_a + b7_a + b0_a, 3),
                total_tva=r["total_tva"],
                total_ttc=r["total_ttc"],
            )
            session.add(fa)
        else:
            b_fod = 0.0
            if abs(r["fodec"]) > 0.0:
                b_fod = round(r["ht_19"] + r["ht_13"] + r["ht_7"], 3) or r["total_ht"]
            tv_import = (
                "export" if r["type_facture"] == "Export"
                else ("suspension" if r["type_facture"] == "Suspension"
                      else ("exoneree" if r["type_facture"] == "Exonéré" else "normale"))
            )
            tf_clean = "Avoir" if r["type_facture"] == "Avoir" else "Normal"
            fv = FactureVente(
                declaration_id=declaration_id,
                societe_id=societe_id,
                ordre=ordre_start + idx,
                date_facture=r["date_facture"],
                facture_numero=r["facture_numero"],
                client=r["tiers_nom"],
                client_tiers_id=t_obj.id if t_obj is not None else None,
                type_facture=tf_clean,
                type_vente=tv_import,
                base_19=r["ht_19"],
                tva_19=r["tva_19"],
                base_13=r["ht_13"],
                tva_13=r["tva_13"],
                base_7=r["ht_7"],
                tva_7=r["tva_7"],
                ventes_export=r["ht_0"] if tv_import in ("export", "normale", "exoneree") else 0.0,
                ventes_suspens=r["ht_0"] if tv_import == "suspension" else 0.0,
                base_fodec=b_fod,
                fodec=r["fodec"],
                timbre=r["timbre"],
                total_ht=r["total_ht"],
                total_tva=r["total_tva"],
                total_ttc=r["total_ttc"],
            )
            session.add(fv)
        imported += 1

    if imported > 0 or remplacer:
        session.flush()
        synchroniser_declaration_apres_import_factures(session, declaration_id, mode=mode)

    return {"imported": imported, "skipped_dup": skipped_dup, "created_tiers": created_tiers}


def synchroniser_declaration_apres_import_factures(
    session: Any,
    declaration_id: int,
    mode: str = "achat",
) -> None:
    """Recalcule TVA (collectée ou déductible), Timbre, FODEC et total de la déclaration après import."""
    from models import AutresTaxesCA, DeclarationMensuelle, FactureAchat, FactureVente, TVA, TimbreFiscal

    is_achat = (mode.strip().lower() == "achat")
    tva_rec = session.query(TVA).filter_by(declaration_id=declaration_id).first()
    if tva_rec is None:
        tva_rec = TVA(declaration_id=declaration_id)
        session.add(tva_rec)
        session.flush()

    if is_achat:
        achats = session.query(FactureAchat).filter_by(declaration_id=declaration_id).all()
        immo_b = immo_t = eq_loc_b = eq_loc_t = eq_imp_b = eq_imp_t = 0.0
        aut_loc_b = aut_loc_t = aut_imp_b = aut_imp_t = 0.0
        exo_b = susp_b = non_ass_b = nd_b = nd_t = 0.0
        for fa in achats:
            sign = -1.0 if (getattr(fa, "type_facture", "Normal") or "").strip().lower().startswith("avoir") else 1.0
            b_ded = t_ded = 0.0
            for b_val, t_val, is_nd in (
                (abs(float(fa.base_19 or 0.0)), abs(float(fa.tva_19 or 0.0)), bool(getattr(fa, "tva_19_non_ded", False))),
                (abs(float(fa.base_13 or 0.0)), abs(float(fa.tva_13 or 0.0)), bool(getattr(fa, "tva_13_non_ded", False))),
                (abs(float(fa.base_7 or 0.0)), abs(float(fa.tva_7 or 0.0)), bool(getattr(fa, "tva_7_non_ded", False))),
            ):
                if is_nd:
                    nd_b += sign * b_val
                    nd_t += sign * t_val
                else:
                    b_ded += sign * b_val
                    t_ded += sign * t_val
            ta = (fa.type_achat or "").strip().lower()
            if ta.startswith("immo"):
                immo_b += b_ded
                immo_t += t_ded
            elif ta == "equipements_locaux":
                eq_loc_b += b_ded
                eq_loc_t += t_ded
            elif ta == "equipements_importes":
                eq_imp_b += b_ded
                eq_imp_t += t_ded
            elif ta == "autres_importes":
                aut_imp_b += b_ded
                aut_imp_t += t_ded
            else:
                aut_loc_b += b_ded
                aut_loc_t += t_ded
            if fa.is_exonere:
                exo_b += sign * abs(float(fa.base_0 or 0.0))
            elif fa.is_suspension:
                susp_b += sign * abs(float(fa.base_0 or 0.0))
            elif getattr(fa, "is_non_assujetti", False):
                non_ass_b += sign * abs(float(fa.base_0 or 0.0))
        tva_rec.achats_immobilisations_base = round(immo_b, 3)
        tva_rec.achats_immobilisations_tva = round(immo_t, 3)
        tva_rec.achats_equipements_locaux_base = round(eq_loc_b, 3)
        tva_rec.achats_equipements_locaux_tva = round(eq_loc_t, 3)
        tva_rec.achats_equipements_importes_base = round(eq_imp_b, 3)
        tva_rec.achats_equipements_importes_tva = round(eq_imp_t, 3)
        tva_rec.achats_autres_locaux_base = round(aut_loc_b, 3)
        tva_rec.achats_autres_locaux_tva = round(aut_loc_t, 3)
        tva_rec.achats_autres_importes_base = round(aut_imp_b, 3)
        tva_rec.achats_autres_importes_tva = round(aut_imp_t, 3)
        tva_rec.achats_exoneres_base = round(exo_b, 3)
        tva_rec.achats_suspension_base = round(susp_b, 3)
        tva_rec.achats_non_assujetti_base = round(non_ass_b, 3)
        tva_rec.base_non_deductible_total = round(nd_b, 3)
        tva_rec.tva_non_deductible_total = round(nd_t, 3)
        tva_rec.total_tva_deductible = round(
            immo_t + eq_loc_t + eq_imp_t + aut_loc_t + aut_imp_t,
            3,
        )
    else:
        ventes = session.query(FactureVente).filter_by(declaration_id=declaration_id).all()
        b7 = t7 = b13 = t13 = b19 = t19 = baut = taut = exp_b = susp_b = quai_b = tot_timbre = tot_fodec = tot_base_fodec = 0.0
        for fv in ventes:
            sign = -1.0 if (getattr(fv, "type_facture", "Normal") or "").strip().lower().startswith("avoir") else 1.0
            b7 += sign * abs(float(fv.base_7 or 0.0))
            t7 += sign * abs(float(fv.tva_7 or 0.0))
            b13 += sign * abs(float(fv.base_13 or 0.0))
            t13 += sign * abs(float(fv.tva_13 or 0.0))
            b19 += sign * abs(float(fv.base_19 or 0.0))
            t19 += sign * abs(float(fv.tva_19 or 0.0))
            baut += sign * (
                abs(float(getattr(fv, "base_7_5", 0.0) or 0.0))
                + abs(float(getattr(fv, "base_15", 0.0) or 0.0))
                + abs(float(getattr(fv, "base_22_5", 0.0) or 0.0))
            )
            taut += sign * (
                abs(float(getattr(fv, "tva_7_5", 0.0) or 0.0))
                + abs(float(getattr(fv, "tva_15", 0.0) or 0.0))
                + abs(float(getattr(fv, "tva_22_5", 0.0) or 0.0))
            )
            tv_sp = (getattr(fv, "type_vente", None) or "").strip().lower()
            if tv_sp == "export":
                exp_b += sign * abs(float(fv.ventes_export or 0.0))
            if tv_sp == "suspension":
                susp_b += sign * abs(float(fv.ventes_suspens or 0.0))
            b_sp = abs(float(getattr(fv, "base_vente_sp", 0.0) or 0.0))
            if b_sp > 0.0:
                if "export" in tv_sp:
                    exp_b += sign * b_sp
                elif "quai" in tv_sp:
                    quai_b += sign * b_sp
                elif "susp" in tv_sp:
                    susp_b += sign * b_sp
            # Droit de timbre fiscal toujours positif (y compris sur un avoir)
            tot_timbre += abs(float(fv.timbre or 0.0))
            tot_fodec += sign * abs(float(fv.fodec or 0.0))
            tot_base_fodec += sign * abs(float(fv.base_fodec or 0.0))
        tva_rec.ca_taux_7_base = round(b7, 3)
        tva_rec.ca_taux_7_tva = round(t7, 3)
        tva_rec.ca_taux_13_base = round(b13, 3)
        tva_rec.ca_taux_13_tva = round(t13, 3)
        tva_rec.ca_taux_19_base = round(b19, 3)
        tva_rec.ca_taux_19_tva = round(t19, 3)
        tva_rec.ca_taux_autre_base = round(baut, 3)
        tva_rec.ca_taux_autre_tva = round(taut, 3)
        tva_rec.ventes_export_base = round(exp_b, 3)
        tva_rec.ventes_quai_base = round(quai_b, 3)
        tva_rec.ventes_suspension_base = round(susp_b, 3)
        tva_rec.total_tva_collectee = round(t7 + t13 + t19 + taut, 3)

        # Synchroniser TimbreFiscal
        timb_rec = session.query(TimbreFiscal).filter_by(declaration_id=declaration_id).first()
        if timb_rec is None and abs(tot_timbre) > 0.0:
            session.add(TimbreFiscal(declaration_id=declaration_id, nature_piece="Total timbres", taxe_due=round(tot_timbre, 3)))
        elif timb_rec is not None:
            timb_rec.taxe_due = round(tot_timbre, 3)

        # Synchroniser FODEC (AutresTaxesCA code=1 — borné à >= 0)
        tot_fodec_pos = max(0.0, round(tot_fodec, 3))
        tot_base_fodec_pos = max(0.0, round(tot_base_fodec, 3)) if tot_fodec_pos > 0.0 else 0.0
        fod_rec = session.query(AutresTaxesCA).filter_by(declaration_id=declaration_id, code=1).first()
        if tot_fodec_pos > 0.0:
            if fod_rec is None:
                session.add(AutresTaxesCA(
                    declaration_id=declaration_id, code=1, intitule="FODEC",
                    base=tot_base_fodec_pos, taux=0.01, unite="%", montant=tot_fodec_pos,
                ))
            else:
                fod_rec.base = tot_base_fodec_pos
                fod_rec.montant = tot_fodec_pos
        elif fod_rec is not None:
            fod_rec.base = 0.0
            fod_rec.montant = 0.0

    # Recalculer solde TVA (à payer vs crédit reportable)
    tot_c = float(tva_rec.total_tva_collectee or 0.0)
    tot_d = float(tva_rec.total_tva_deductible or 0.0)
    rep = float(tva_rec.report_mois_precedent or 0.0)
    if tot_c > (tot_d + rep):
        tva_rec.tva_a_payer = round(tot_c - (tot_d + rep), 3)
        tva_rec.reste_a_payer = tva_rec.tva_a_payer
        tva_rec.montant_restituable = 0.0
    else:
        tva_rec.tva_a_payer = 0.0
        tva_rec.reste_a_payer = 0.0
        tva_rec.montant_restituable = round((tot_d + rep) - tot_c, 3)

    session.flush()
    decl_obj = session.get(DeclarationMensuelle, declaration_id)
    if decl_obj is not None:
        session.expire(decl_obj, ["tva", "timbre_fiscal", "autres_taxes_ca"])
        decl_obj.calculate_total()


class ImportFacturesDialogQt(QDialog):
    """Dialogue unifié d'import Excel des Factures (Modèle Simple + Modèle PolySoft + Fichier exemple)."""

    def __init__(
        self,
        parent,
        db_manager: Any,
        declaration_id: int,
        societe_id: int,
        mode: str = "achat",
        polysoft_callback: Optional[Callable[[], None]] = None,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.declaration_id = declaration_id
        self.societe_id = societe_id
        self.mode = mode.strip().lower()
        self.is_achat = (self.mode == "achat")
        self._polysoft_cb = polysoft_callback
        self._parsed_rows: list[dict[str, Any]] = []
        self._selected_file: str = ""
        self.imported_count: int = 0

        lbl_m = "Factures d'Achat" if self.is_achat else "Factures de Vente"
        self.setWindowTitle(f"📥 Importer des {lbl_m} depuis Excel")
        self.resize(860, 560)
        self._build_ui()

    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 12, 14, 12)
        vl.setSpacing(10)

        # 1. Choix du modèle d'import
        grp_mod = QGroupBox("1. Choisir le modèle Excel d'import")
        gm = QVBoxLayout(grp_mod)
        gm.setSpacing(6)

        self._rb_simple = QRadioButton(
            "📄 Modèle Excel Simple (Standard GestionDéclarations — 1 ligne = 1 facture, TVA & TTC calculés automatiquement)"
        )
        self._rb_simple.setChecked(True)
        gm.addWidget(self._rb_simple)

        self._rb_polysoft = QRadioButton(
            "📊 Modèle PolySoft (Classeur1.xlsx — export multi-lignes / ventilation PolySoft)"
        )
        self._rb_polysoft.setVisible(self._polysoft_cb is not None)
        gm.addWidget(self._rb_polysoft)

        row_tpl = QHBoxLayout()
        btn_dl = QPushButton("⬇️ Télécharger le fichier exemple (.xlsx)…")
        btn_dl.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_dl.setStyleSheet(
            f"QPushButton{{background:{COLORS['info']};color:white;border:none;"
            f"border-radius:6px;padding:6px 14px;font-weight:600;}}"
        )
        btn_dl.clicked.connect(self._on_download_template)
        row_tpl.addWidget(btn_dl)

        btn_pick = QPushButton("📂 Sélectionner le fichier Excel à importer…")
        btn_pick.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_pick.setStyleSheet(
            f"QPushButton{{background:{COLORS['primary']};color:white;border:none;"
            f"border-radius:6px;padding:6px 14px;font-weight:600;}}"
        )
        btn_pick.clicked.connect(self._on_pick_file)
        row_tpl.addWidget(btn_pick)
        row_tpl.addStretch()
        gm.addLayout(row_tpl)

        self._lbl_file = QLabel("Aucun fichier sélectionné.")
        self._lbl_file.setStyleSheet(f"color:{COLORS['text_secondary']}; font-style:italic; font-size:8.8pt;")
        gm.addWidget(self._lbl_file)

        opt_row = QHBoxLayout()
        self._chk_prefer_excel = QCheckBox("Conserver les montants TVA/TTC saisis dans Excel en cas d'écart (sinon recalcul auto)")
        self._chk_prefer_excel.setChecked(True)
        self._chk_prefer_excel.toggled.connect(self._reparse_current_file)
        opt_row.addWidget(self._chk_prefer_excel)

        self._chk_auto_fodec = QCheckBox("Calculer FODEC 1 % auto (si colonne FODEC vide)")
        self._chk_auto_fodec.setChecked(False)
        self._chk_auto_fodec.toggled.connect(self._reparse_current_file)
        opt_row.addWidget(self._chk_auto_fodec)
        opt_row.addStretch()
        gm.addLayout(opt_row)
        vl.addWidget(grp_mod)

        # 2. Aperçu avant import
        self._tbl = QTableWidget(0, 9)
        self._tbl.setHorizontalHeaderLabels([
            "Date", "N° Facture",
            "Fournisseur" if self.is_achat else "Client",
            "Type", "Total HT", "Total TVA", "FODEC + Timbre", "Total TTC", "Contrôle",
        ])
        self._tbl.setAlternatingRowColors(True)
        self._tbl.verticalHeader().setVisible(False)
        hdr = self._tbl.horizontalHeader()
        if hdr is not None:
            hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for c, w in ((0, 82), (1, 110), (3, 76), (4, 88), (5, 84), (6, 98), (7, 94), (8, 130)):
            self._tbl.setColumnWidth(c, w)
        vl.addWidget(self._tbl, stretch=1)

        self._lbl_summary = QLabel("Sélectionnez un fichier Excel pour afficher l'aperçu avant import.")
        self._lbl_summary.setStyleSheet(
            f"background:{COLORS['info_light']}; border:1px solid {COLORS['border']}; border-radius:6px; "
            f"color:{COLORS['info']}; font-weight:700; font-size:9pt; padding:6px 10px;"
        )
        vl.addWidget(self._lbl_summary)

        # 3. Options & Boutons
        foot = QHBoxLayout()
        self._chk_replace = QCheckBox("Remplacer les factures existantes de ce mois (sinon ajout sans doublons)")
        self._chk_replace.setChecked(False)
        foot.addWidget(self._chk_replace)
        foot.addStretch()

        self._btn_import = QPushButton("✅ Importer les factures")
        self._btn_import.setEnabled(False)
        self._btn_import.setStyleSheet(
            f"QPushButton{{background:{COLORS['success']};color:white;border:none;"
            f"border-radius:6px;padding:7px 16px;font-weight:600;}}"
            f"QPushButton:disabled{{background:{COLORS['surface_alt']};color:{COLORS['text_disabled']};}}"
        )
        self._btn_import.clicked.connect(self._on_do_import)
        foot.addWidget(self._btn_import)

        btn_cancel = QPushButton("Fermer")
        btn_cancel.clicked.connect(self.reject)
        foot.addWidget(btn_cancel)
        vl.addLayout(foot)

    @Slot()
    def _on_download_template(self) -> None:
        default_name = "modele_factures_achats.xlsx" if self.is_achat else "modele_factures_ventes.xlsx"
        path, _ = QFileDialog.getSaveFileName(
            self, "Enregistrer le fichier exemple Excel", default_name, "Excel (*.xlsx)"
        )
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            generer_modele_excel_factures(path, mode=self.mode)
            styled_info(
                self, "Modèle enregistré ✅",
                f"Le fichier exemple a été créé :\n{path}\n\n"
                "Remplacez les 3 lignes d'exemple par vos factures puis importez-le ici.",
            )
        except Exception as e:
            styled_critical(self, "Erreur", f"Impossible de générer le modèle :\n{e}")

    @Slot()
    def _reparse_current_file(self) -> None:
        if self._selected_file:
            self._load_preview_from_path(self._selected_file)

    @Slot()
    def _on_pick_file(self) -> None:
        if self._rb_polysoft.isChecked() and self._polysoft_cb is not None:
            self.reject()
            self._polysoft_cb()
            return

        path, _ = QFileDialog.getOpenFileName(
            self, "Sélectionner le fichier Excel des factures", "", "Excel (*.xlsx *.xls);;Tous (*.*)"
        )
        if not path:
            return
        self._selected_file = path
        self._lbl_file.setText(f"Fichier sélectionné : {path}")
        self._load_preview_from_path(path)

    def _load_preview_from_path(self, path: str) -> None:
        from PySide6.QtGui import QBrush, QColor
        try:
            rows, warns = parser_excel_factures_simple(
                path,
                mode=self.mode,
                auto_fodec_1pct=self._chk_auto_fodec.isChecked(),
                prefer_excel_amounts=self._chk_prefer_excel.isChecked(),
            )
        except Exception as e:
            styled_critical(self, "Erreur lecture Excel", str(e))
            return

        self._parsed_rows = rows
        self._tbl.setRowCount(0)
        R = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        C = Qt.AlignmentFlag.AlignCenter
        nb_ecarts = 0
        for r_d in rows:
            idx = self._tbl.rowCount()
            self._tbl.insertRow(idx)
            has_ec = bool(r_d.get("has_ecart"))
            if has_ec:
                nb_ecarts += 1
            ctrl_txt = f"⚠️ {r_d['controle_msg']}" if has_ec else "✅ OK"
            vals = [
                (r_d["date_facture"].strftime("%d/%m/%Y"), C),
                (r_d["facture_numero"], C),
                (r_d["tiers_nom"], Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                (r_d["type_facture"], C),
                (f"{r_d['total_ht']:,.3f}", R),
                (f"{r_d['total_tva']:,.3f}", R),
                (f"{r_d['fodec'] + r_d['timbre']:,.3f}", R),
                (f"{r_d['total_ttc']:,.3f}", R),
                (ctrl_txt, C if not has_ec else (Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)),
            ]
            for ci, (txt, al) in enumerate(vals):
                it = QTableWidgetItem(txt)
                it.setTextAlignment(al)
                it.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
                if has_ec:
                    it.setToolTip(r_d["controle_msg"])
                    if ci == 8:
                        it.setBackground(QBrush(QColor("#FEF3C7")))
                        it.setForeground(QBrush(QColor("#B45309")))
                elif ci == 8:
                    it.setForeground(QBrush(QColor("#047857")))
                self._tbl.setItem(idx, ci, it)

        tot_ht = round(sum(x["total_ht"] for x in rows), 3)
        tot_tva = round(sum(x["total_tva"] for x in rows), 3)
        tot_ttc = round(sum(x["total_ttc"] for x in rows), 3)
        ec_txt = f"  ·  ⚠️ {nb_ecarts} écart(s) Excel/Auto détecté(s)" if nb_ecarts else "  ·  ✅ 0 écart"
        self._lbl_summary.setText(
            f"{len(rows)} facture(s) prête(s) à importer  |  HT : {tot_ht:,.3f} D  ·  "
            f"TVA : {tot_tva:,.3f} D  ·  TTC : {tot_ttc:,.3f} D{ec_txt}"
        )
        self._btn_import.setEnabled(len(rows) > 0)
        if not rows and warns:
            styled_warning(self, "Aucune facture détectée", "\n".join(warns[:6]))

    @Slot()
    def _on_do_import(self) -> None:
        if not self._parsed_rows:
            return
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            styled_critical(self, "Erreur", "Session base de données indisponible.")
            return
        try:
            res = importer_factures_simple_en_base(
                session,
                declaration_id=self.declaration_id,
                societe_id=self.societe_id,
                rows=self._parsed_rows,
                mode=self.mode,
                remplacer=self._chk_replace.isChecked(),
            )
            session.commit()
            self.imported_count = res["imported"]
            msg = f"✅ {res['imported']} facture(s) importée(s)."
            if res["skipped_dup"]:
                msg += f"\n• {res['skipped_dup']} doublon(s) ignoré(s)."
            if res["created_tiers"]:
                msg += f"\n• {res['created_tiers']} nouveau(x) tiers créé(s) automatiquement."
            styled_info(self, "Import réussi ✅", msg)
            self.accept()
        except Exception as e:
            session.rollback()
            logger.error(f"_on_do_import: {e}", exc_info=True)
            styled_critical(self, "Erreur d'import", str(e))
        finally:
            session.close()
