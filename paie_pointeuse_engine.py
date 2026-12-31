# -*- coding: utf-8 -*-
"""Moteur Paie Lot 4 — Import Pointeuse biométrique (CSV / ZKTeco) & Rappels de salaire rétroactifs.

Permet :
  1. D'importer des fichiers de pointage CSV (`matricule;date;entree;sortie`) ou ZKTeco (`.dat`/`.txt` tabulés)
     et de synthétiser par salarié : `jours_travailles`, `heures_total`, `heures_sup`, `retards_min`.
  2. De calculer un rappel de salaire rétroactif sur `nb_mois` (écart brut -> CNSS salarié/patronale,
     base imposable, écart IRPP marginal/estimé, CSS et net à payer) prêt à injecter en paie.
"""
from __future__ import annotations

import csv
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any


def _d(v: Any) -> Decimal:
    try:
        return Decimal(str(v if v is not None else 0))
    except Exception:
        return Decimal("0")


def _r3(v: Decimal) -> float:
    return float(v.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def _r2(v: Decimal) -> float:
    return float(v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _parse_hhmm(raw: str) -> int:
    s = (raw or "").strip()[:5]
    hh, mm = s.split(":")
    return int(hh) * 60 + int(mm)


def importer_pointage_pointeuse(
    file_path: str,
    heures_jour_normales: float = 8.0,
    heure_debut_ref: str = "08:00",
) -> list[dict[str, Any]]:
    """Lit un export de pointeuse biométrique (CSV `matricule;date;entree;sortie` ou ZKTeco tabulé)
    et retourne une synthèse mensuelle par matricule / badge."""
    norm_min = max(60, int(round(float(heures_jour_normales or 8.0) * 60)))
    ref_start = _parse_hhmm(heure_debut_ref)

    # Stockage brut : {(matricule, date_str): [timestamps_minutes]}
    punches: dict[tuple[str, str], list[int]] = {}
    with open(file_path, encoding="utf-8-sig", errors="replace") as fh:
        sample = fh.read(2048)
        fh.seek(0)
        # Format ZKTeco brut : "101\t2026-03-01 08:05:12\t0\t1..."
        if "\t" in sample and ";" not in sample and "," not in sample:
            for line in fh:
                parts = [p.strip() for p in line.split("\t") if p.strip()]
                if len(parts) < 2:
                    continue
                mat = parts[0]
                dt_raw = parts[1]
                try:
                    dt_obj = datetime.strptime(dt_raw[:19], "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    continue
                key = (mat, dt_obj.strftime("%Y-%m-%d"))
                punches.setdefault(key, []).append(dt_obj.hour * 60 + dt_obj.minute)
        else:
            delim = ";" if sample.count(";") >= sample.count(",") else ","
            reader = csv.reader(fh, delimiter=delim)
            for row in reader:
                if len(row) < 4:
                    continue
                mat = row[0].strip()
                dt_s = row[1].strip()[:10]
                if not mat or mat.lower() in ("matricule", "badge", "id", "pin"):
                    continue
                try:
                    m_in = _parse_hhmm(row[2])
                    m_out = _parse_hhmm(row[3])
                except (ValueError, IndexError):
                    continue
                punches.setdefault((mat, dt_s), []).extend([m_in, m_out])

    by_mat: dict[str, dict[str, Any]] = {}
    for (mat, _dt_s), mins in sorted(punches.items()):
        if len(mins) < 2:
            continue
        m_in, m_out = min(mins), max(mins)
        worked_min = max(0, m_out - m_in)
        sup_min = max(0, worked_min - norm_min)
        retard_min = max(0, m_in - ref_start)
        agg = by_mat.setdefault(mat, {
            "matricule": mat,
            "jours_travailles": 0,
            "heures_total": 0.0,
            "heures_sup": 0.0,
            "retards_min": 0,
        })
        agg["jours_travailles"] += 1
        agg["heures_total"] = _r2(_d(agg["heures_total"]) + _d(worked_min) / Decimal("60"))
        agg["heures_sup"] = _r2(_d(agg["heures_sup"]) + _d(sup_min) / Decimal("60"))
        agg["retards_min"] += retard_min

    return sorted(by_mat.values(), key=lambda x: x["matricule"])


def calculer_rappel_salaire(
    ancien_brut_mensuel: float,
    nouveau_brut_mensuel: float,
    nb_mois: int,
    taux_cnss_salarie: float = 9.68,
    taux_cnss_patronale: float = 17.07,
    taux_irpp_marginal: float = 26.0,
    taux_css: float = 0.5,
) -> dict[str, float]:
    """Calcule le rappel de salaire rétroactif (Tunisie) entre un ancien et un nouveau brut sur `nb_mois`."""
    ecart_mensuel_d = max(Decimal("0"), _d(nouveau_brut_mensuel) - _d(ancien_brut_mensuel))
    rappel_brut_d = ecart_mensuel_d * Decimal(max(1, nb_mois))
    cnss_sal_d = rappel_brut_d * _d(taux_cnss_salarie) / Decimal("100")
    cnss_pat_d = rappel_brut_d * _d(taux_cnss_patronale) / Decimal("100")
    base_imp_d = max(Decimal("0"), rappel_brut_d - cnss_sal_d)
    irpp_d = base_imp_d * _d(taux_irpp_marginal) / Decimal("100")
    css_d = base_imp_d * _d(taux_css) / Decimal("100")
    net_rappel_d = max(Decimal("0"), base_imp_d - irpp_d - css_d)
    return {
        "nb_mois": float(max(1, nb_mois)),
        "ecart_brut_mensuel": _r3(ecart_mensuel_d),
        "rappel_brut_total": _r3(rappel_brut_d),
        "cnss_salarie": _r3(cnss_sal_d),
        "cnss_patronale": _r3(cnss_pat_d),
        "base_imposable": _r3(base_imp_d),
        "irpp_estime": _r3(irpp_d),
        "css": _r3(css_d),
        "net_a_payer": _r3(net_rappel_d),
        "cout_total_employeur": _r3(rappel_brut_d + cnss_pat_d),
    }
