# -*- coding: utf-8 -*-
from __future__ import annotations
# config_manager.py
import json
import os
import platform
from pathlib import Path
from typing import Any, Dict, Optional

def _get_app_dir() -> Path:
    """Retourne le dossier de données persistant de l'application."""
    override = os.environ.get("GESTION_DECLARATIONS_APP_DIR")
    if override:
        d = Path(override)
        d.mkdir(parents=True, exist_ok=True)
        return d
    if "PYTEST_CURRENT_TEST" in os.environ:
        import tempfile
        d = Path(tempfile.gettempdir()) / "GestionDeclarations_pytest"
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        return d
    if platform.system() == "Windows":
        base = Path(os.environ.get("APPDATA", Path.home()))
    else:
        base = Path.home() / ".local" / "share"
    d = base / "GestionDeclarations"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return d

APP_DIR = _get_app_dir()
CONFIG_FILE = APP_DIR / "app_state.json"

def get_app_config() -> dict[str, Any]:
    """Retourne app config."""
    if not os.path.exists(CONFIG_FILE):
        return {"theme": "light"}
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                return data
            return {"theme": "light"}
    except (json.JSONDecodeError, OSError, KeyError):
        return {"theme": "light"}

def save_app_config(config: dict[str, Any]) -> None:
    """Sauvegarde les données courantes (gère l'attribut lecture seule éventuel sous Windows)."""
    import stat
    try:
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        if CONFIG_FILE.exists():
            try:
                os.chmod(CONFIG_FILE, stat.S_IWRITE | stat.S_IREAD)
            except OSError:
                pass
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=4)
    except OSError as e:
        import logging
        logging.getLogger(__name__).warning(f"save_app_config: {e}")

def get_theme():
    """Retourne theme (mode clair par défaut)."""
    return get_app_config().get("theme", "light")

def set_theme(theme_mode):
    """Définit theme."""
    config = get_app_config()
    config["theme"] = theme_mode
    save_app_config(config)

def get_language() -> str:
    """Retourne le code langue persisté ('fr', 'ar' ou 'en')."""
    return str(get_app_config().get("language", "fr") or "fr")

def set_language(lang: str) -> None:
    """Enregistre le code langue ('fr', 'ar' ou 'en')."""
    config = get_app_config()
    config["language"] = lang
    save_app_config(config)


# ── Paramètres globaux Paie, CNSS & Barème IRPP (Tunisie LF 2025/2026) ───────
# CNSS salariale : 9.18 % (base) + 0.50 % (Fonds perte d'emploi LF 2025) = 9.68 %
# CNSS patronale : 16.57 % (base) + 0.50 % (Fonds perte d'emploi LF 2025) = 17.07 % (+ AT par dossier)
DEFAULT_CNSS_SALARIE = 9.68
DEFAULT_CNSS_PATRONALE = 17.07
PAIE_CONFIG_FILE = APP_DIR / "paie_config.json"

DEFAULT_TAUX_CSS = 0.5
DEFAULT_NB_MOIS_PAIE = 12.0

# Jours fériés légaux tunisiens fixes (format "MM-DD" ; les fêtes religieuses mobiles s'ajoutent en "YYYY-MM-DD")
DEFAULT_JOURS_FERIES_TUNISIE = [
    {"date": "01-01", "libelle": "Jour de l'An"},
    {"date": "03-20", "libelle": "Fête de l'Indépendance"},
    {"date": "04-09", "libelle": "Journée des Martyrs"},
    {"date": "05-01", "libelle": "Fête du Travail"},
    {"date": "07-25", "libelle": "Fête de la République"},
    {"date": "08-13", "libelle": "Fête de la Femme"},
    {"date": "10-15", "libelle": "Fête de l'Évacuation"},
    {"date": "12-17", "libelle": "Fête de la Révolution"},
]

# Modes calendrier :
#   'forfait_26' : 26 jrs/mois (Régime 48h — standard PolyPaye)
#   'forfait_22' : 22 jrs/mois (Régime 40h — Lun–Ven)
#   'ouvrables'  : Jours ouvrables réels du mois (hors repos hebdomadaire)
#   'ouvres'     : Jours ouvrés réels du mois (Lun–Ven)
#   'calendaire' : Jours calendaires réels du mois (28/29/30/31)
DEFAULT_CALENDRIER_PAIE = {
    "regime_horaire": "48h",  # '48h' (208h/mois, H.Sup +75%) ou '40h' (173.333h/mois, H.Sup +25% <= 34.667h puis +50%)
    "mode": "ouvrables",
    "repos_hebdo": [6],  # 0=Lun .. 5=Sam, 6=Dim
    "jours_feries": [dict(f) for f in DEFAULT_JOURS_FERIES_TUNISIE],
}


# ── Catalogue des primes de paie & attribution par salarié ────────────────────
RUBRIQUES_PRIMES: list[tuple[str, str]] = [
    ("prime_transport",  "Prime de Transport"),
    ("prime_presence",   "Prime de Présence"),
    ("prime_rendement",  "Prime de Rendement"),
    ("prime_anciennete", "Prime d'Ancienneté"),
    ("autres_primes",    "Autres Primes / Indemnités"),
]

# Formules officielles de calcul des primes en paie tunisienne :
#  - PRORATA_PAYE               : Montant × (Jrs Trav. + Fériés + Congés + Abs. Payées) / Base
#  - JOURS_TRAVAILLES_SEULEMENT : Montant × (Jrs Trav. / Base) — sans congés ni jours fériés
#  - JOURNALIER_TRAVAILLE       : Tarif journalier × Jrs Trav. — sans congés ni jours fériés (Lait, Panier)
#  - FORFAIT_FIXE               : Montant mensuel fixe (dès qu'il y a au moins 1 jour payé)
MODES_CALCUL_PRIMES: list[tuple[str, str]] = [
    ("PRORATA_PAYE",               "Prorata jours payés (Trav.+Fér.+Cong.)"),
    ("JOURS_TRAVAILLES_SEULEMENT", "Prorata jours travaillés seuls (hors congé/férié)"),
    ("JOURNALIER_TRAVAILLE",       "Journalier × Jrs travaillés seuls (Lait/Panier)"),
    ("FORFAIT_FIXE",               "Forfait mensuel fixe"),
]

DEFAULT_MODE_BY_PRIME_CODE: dict[str, str] = {
    "prime_transport":  "JOURS_TRAVAILLES_SEULEMENT",
    "prime_presence":   "JOURS_TRAVAILLES_SEULEMENT",
    "prime_rendement":  "PRORATA_PAYE",
    "prime_anciennete": "PRORATA_PAYE",
    "prime_lait":       "JOURNALIER_TRAVAILLE",
    "prime_panier":     "JOURNALIER_TRAVAILLE",
    "prime_caisse":     "PRORATA_PAYE",
    "autres_primes":    "PRORATA_PAYE",
}

DEFAULT_PRIMES_CATALOGUE: list[dict[str, Any]] = [
    {"code": "prime_transport",  "libelle": "Prime de Transport",       "rubrique": "prime_transport",  "mode_calcul": "JOURS_TRAVAILLES_SEULEMENT", "montant": 0.0, "soumis_cnss": True, "imposable": True, "par_defaut": True},
    {"code": "prime_presence",   "libelle": "Prime de Présence",        "rubrique": "prime_presence",   "mode_calcul": "JOURS_TRAVAILLES_SEULEMENT", "montant": 0.0, "soumis_cnss": True, "imposable": True, "par_defaut": True},
    {"code": "prime_rendement",  "libelle": "Prime de Rendement",       "rubrique": "prime_rendement",  "mode_calcul": "PRORATA_PAYE",               "montant": 0.0, "soumis_cnss": True, "imposable": True, "par_defaut": False},
    {"code": "prime_anciennete", "libelle": "Prime d'Ancienneté",       "rubrique": "prime_anciennete", "mode_calcul": "PRORATA_PAYE",               "montant": 0.0, "soumis_cnss": True, "imposable": True, "par_defaut": False},
    {"code": "prime_lait",       "libelle": "Prime de Lait (ration)",   "rubrique": "autres_primes",    "mode_calcul": "JOURNALIER_TRAVAILLE",       "montant": 0.0, "soumis_cnss": False, "imposable": False, "par_defaut": False},
    {"code": "prime_panier",     "libelle": "Prime de Panier / Repas",  "rubrique": "autres_primes",    "mode_calcul": "JOURNALIER_TRAVAILLE",       "montant": 0.0, "soumis_cnss": False, "imposable": False, "par_defaut": False},
    {"code": "prime_caisse",     "libelle": "Prime de Caisse",          "rubrique": "autres_primes",    "mode_calcul": "PRORATA_PAYE",               "montant": 0.0, "soumis_cnss": True, "imposable": True, "par_defaut": False},
    {"code": "autres_primes",    "libelle": "Autres Primes / Indemnités", "rubrique": "autres_primes",  "mode_calcul": "PRORATA_PAYE",               "montant": 0.0, "soumis_cnss": True, "imposable": True, "par_defaut": True},
]

DEFAULT_BAREME_IRPP = [
    {"plafond": 5000.0,  "taux": 0.0},
    {"plafond": 10000.0, "taux": 15.0},
    {"plafond": 20000.0, "taux": 25.0},
    {"plafond": 30000.0, "taux": 30.0},
    {"plafond": 40000.0, "taux": 33.0},
    {"plafond": 50000.0, "taux": 36.0},
    {"plafond": 70000.0, "taux": 38.0},
    {"plafond": None,    "taux": 40.0},
]


def get_paie_config() -> dict[str, Any]:
    """Retourne les paramètres globaux CNSS & barème IRPP de l'application."""
    defaults: dict[str, Any] = {
        "taux_cnss_salarie": DEFAULT_CNSS_SALARIE,
        "taux_cnss_patronale": DEFAULT_CNSS_PATRONALE,
        "taux_css": DEFAULT_TAUX_CSS,
        "irpp_cumulatif": False,
        "nb_mois_paie": DEFAULT_NB_MOIS_PAIE,
        "calendrier_paie": {
            "regime_horaire": DEFAULT_CALENDRIER_PAIE["regime_horaire"],
            "mode": DEFAULT_CALENDRIER_PAIE["mode"],
            "repos_hebdo": list(DEFAULT_CALENDRIER_PAIE["repos_hebdo"]),
            "jours_feries": [dict(f) for f in DEFAULT_JOURS_FERIES_TUNISIE],
        },
        "bareme_irpp": [dict(r) for r in DEFAULT_BAREME_IRPP],
        "primes_catalogue": [dict(p) for p in DEFAULT_PRIMES_CATALOGUE],
        "primes_salaries": {},
    }
    if not os.path.exists(PAIE_CONFIG_FILE):
        return defaults
    try:
        with open(PAIE_CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            defaults["taux_cnss_salarie"] = float(data.get("taux_cnss_salarie", DEFAULT_CNSS_SALARIE))
            defaults["taux_cnss_patronale"] = float(data.get("taux_cnss_patronale", DEFAULT_CNSS_PATRONALE))
            defaults["taux_css"] = float(data.get("taux_css", DEFAULT_TAUX_CSS))
            defaults["irpp_cumulatif"] = bool(data.get("irpp_cumulatif", False))
            defaults["nb_mois_paie"] = float(data.get("nb_mois_paie", DEFAULT_NB_MOIS_PAIE))
            cal = data.get("calendrier_paie")
            if isinstance(cal, dict):
                defaults["calendrier_paie"] = {
                    "regime_horaire": str(cal.get("regime_horaire", "48h")),
                    "mode": str(cal.get("mode", "ouvrables")),
                    "repos_hebdo": [int(x) for x in cal.get("repos_hebdo", [6]) if 0 <= int(x) <= 6],
                    "jours_feries": cal.get("jours_feries") if isinstance(cal.get("jours_feries"), list) else [dict(f) for f in DEFAULT_JOURS_FERIES_TUNISIE],
                }
            if isinstance(data.get("bareme_irpp"), list) and data["bareme_irpp"]:
                defaults["bareme_irpp"] = data["bareme_irpp"]
            if isinstance(data.get("primes_catalogue"), list):
                defaults["primes_catalogue"] = data["primes_catalogue"]
            if isinstance(data.get("primes_salaries"), dict):
                defaults["primes_salaries"] = data["primes_salaries"]
    except (json.JSONDecodeError, OSError, ValueError, TypeError):
        pass
    return defaults


def calculer_calendrier_mois(annee: int, mois: int, cal_cfg: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Calcule les jours calendaires, ouvrables/ouvrés, jours fériés payés et la base de pointage d'un mois."""
    import calendar
    from datetime import date as _date

    if cal_cfg is None:
        cal_cfg = get_paie_config().get("calendrier_paie", DEFAULT_CALENDRIER_PAIE)
    mode = str(cal_cfg.get("mode", "ouvrables"))
    repos = set(int(x) for x in cal_cfg.get("repos_hebdo", [6]))
    if mode in ("forfait_22", "ouvres"):
        repos_effectif = {5, 6}
    elif mode == "calendaire":
        repos_effectif = set()
    else:
        repos_effectif = repos

    nb_cal = calendar.monthrange(annee, mois)[1]
    jours_ouv = sum(1 for d in range(1, nb_cal + 1) if _date(annee, mois, d).weekday() not in repos_effectif)

    # Recenser les jours fériés tombant dans (annee, mois)
    feries_cfg = cal_cfg.get("jours_feries") or []
    feries_mois: list[dict[str, Any]] = []
    feries_payes = 0
    seen_days: set[int] = set()
    for f in feries_cfg:
        if not isinstance(f, dict):
            continue
        d_str = str(f.get("date", "")).strip()
        lib = str(f.get("libelle", "")).strip()
        day_num = None
        if len(d_str) == 5 and d_str[2] == "-":
            # Format "MM-DD" (fixe chaque année)
            try:
                mm, dd = int(d_str[:2]), int(d_str[3:5])
                if mm == mois and 1 <= dd <= nb_cal:
                    day_num = dd
            except ValueError:
                pass
        elif len(d_str) == 10 and d_str[4] == "-" and d_str[7] == "-":
            # Format "YYYY-MM-DD" (fête mobile)
            try:
                yy, mm, dd = int(d_str[:4]), int(d_str[5:7]), int(d_str[8:10])
                if yy == annee and mm == mois and 1 <= dd <= nb_cal:
                    day_num = dd
            except ValueError:
                pass
        if day_num is not None and day_num not in seen_days:
            seen_days.add(day_num)
            wd = _date(annee, mois, day_num).weekday()
            is_repos = wd in repos_effectif
            feries_mois.append({
                "date": f"{day_num:02d}/{mois:02d}",
                "day": day_num,
                "libelle": lib,
                "sur_repos": "1" if is_repos else "0",
            })
            if not is_repos:
                feries_payes += 1

    if mode == "forfait_26":
        base_jours = 26.0
    elif mode == "forfait_22":
        base_jours = 22.0
    elif mode == "calendaire":
        base_jours = float(nb_cal)
    else:
        base_jours = float(jours_ouv)

    jrs_trav_def = round(max(0.0, base_jours - float(feries_payes)), 1)
    return {
        "regime_horaire": str(cal_cfg.get("regime_horaire", "48h")),
        "mode": mode,
        "repos_effectif": sorted(repos_effectif),
        "jours_calendaires": nb_cal,
        "jours_ouvrables": jours_ouv,
        "jours_feries_payes": feries_payes,
        "base_jours": base_jours,
        "jours_travailles_defaut": jrs_trav_def,
        "liste_feries": sorted(feries_mois, key=lambda x: x["date"]),
    }


def calculer_heures_sup(
    salaire_base_ref: float,
    heures_sup: float,
    regime_horaire: str = "48h",
) -> dict[str, float]:
    """Calcule la rémunération des heures supplémentaires selon le Code du Travail tunisien (Art. 90) :
      - Régime 48 h/semaine (208 h/mois)     : majoration +75 % (× 1,75) sur toutes les heures sup.
      - Régime 40 h/semaine (173,333 h/mois) : majoration +25 % (× 1,25) jusqu'à 34,667 h/mois (40→48 h/sem),
                                               puis +50 % (× 1,50) au-delà.
    """
    base = max(0.0, float(salaire_base_ref or 0.0))
    h = max(0.0, float(heures_sup or 0.0))
    reg = (regime_horaire or "48h").strip().lower()

    if reg.startswith("40"):
        heures_mois = 173.333333  # 40h × 52 / 12
        seuil_25 = 34.666667      # (48 - 40) × 52 / 12
        taux_h = (base / heures_mois) if base > 0.0 else 0.0
        h_25 = min(h, seuil_25)
        h_50 = max(0.0, h - seuil_25)
        montant = round(h_25 * taux_h * 1.25 + h_50 * taux_h * 1.50, 3)
        return {
            "heures_mois": round(heures_mois, 3),
            "taux_horaire": round(taux_h, 4),
            "h_25": round(h_25, 2),
            "h_50": round(h_50, 2),
            "h_75": 0.0,
            "montant": montant,
        }

    # Régime 48 h/semaine (défaut)
    heures_mois = 208.0  # 48h × 52 / 12
    taux_h = (base / heures_mois) if base > 0.0 else 0.0
    montant = round(h * taux_h * 1.75, 3)
    return {
        "heures_mois": heures_mois,
        "taux_horaire": round(taux_h, 4),
        "h_25": 0.0,
        "h_50": 0.0,
        "h_75": round(h, 2),
        "montant": montant,
    }


def save_paie_config(cfg: dict[str, Any]) -> None:
    """Enregistre les paramètres globaux CNSS, barème IRPP & primes dans paie_config.json
    (préserve les clés existantes non fournies dans `cfg`)."""
    merged = get_paie_config()
    if isinstance(cfg, dict):
        for k, v in cfg.items():
            if v is not None:
                merged[k] = v
    try:
        with open(PAIE_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(merged, f, ensure_ascii=False, indent=2)
    except OSError as e:
        import logging
        logging.getLogger(__name__).warning(f"save_paie_config: {e}")


def slugify_prime_code(libelle: str) -> str:
    """Génère un identifiant technique stable à partir du libellé d'une prime."""
    import re
    import unicodedata
    s = unicodedata.normalize("NFKD", (libelle or "").strip().lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s or "prime"


def infer_mode_calcul_prime(code: str = "", libelle: str = "", mode_calcul: str = "") -> str:
    """Retourne le mode de calcul normalisé d'une prime (ou le déduit de son code/libellé)."""
    valid_modes = {k for k, _ in MODES_CALCUL_PRIMES}
    mc = (mode_calcul or "").strip().upper()
    if mc in valid_modes:
        return mc
    c = (code or "").strip().lower()
    if c in DEFAULT_MODE_BY_PRIME_CODE:
        return DEFAULT_MODE_BY_PRIME_CODE[c]
    lbl = (libelle or "").strip().lower()
    if any(w in lbl or w in c for w in ("lait", "panier", "repas", "casse-croute", "casse croute")):
        return "JOURNALIER_TRAVAILLE"
    if any(w in lbl or w in c for w in ("transport", "presence", "présence", "assiduite", "assiduité", "salissure")):
        return "JOURS_TRAVAILLES_SEULEMENT"
    return "PRORATA_PAYE"


def get_primes_catalogue() -> list[dict[str, Any]]:
    """Retourne la liste des primes configurées dans Paramétrage Paie & CNSS."""
    raw = get_paie_config().get("primes_catalogue")
    if not isinstance(raw, list):
        return [dict(p) for p in DEFAULT_PRIMES_CATALOGUE]
    valid_rubs = {k for k, _ in RUBRIQUES_PRIMES}
    out: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        lib = str(item.get("libelle", "")).strip()
        if not lib:
            continue
        rub = str(item.get("rubrique", "autres_primes")).strip()
        if rub not in valid_rubs:
            rub = "autres_primes"
        code = str(item.get("code", "")).strip() or slugify_prime_code(lib)
        base_code = code
        n = 2
        while code in seen_codes:
            code = f"{base_code}_{n}"
            n += 1
        seen_codes.add(code)
        try:
            mnt = round(max(0.0, float(item.get("montant", 0.0) or 0.0)), 3)
        except (TypeError, ValueError):
            mnt = 0.0
        mode_c = infer_mode_calcul_prime(code, lib, str(item.get("mode_calcul", "") or ""))
        out.append({
            "code": code,
            "libelle": lib,
            "rubrique": rub,
            "mode_calcul": mode_c,
            "montant": mnt,
            "soumis_cnss": bool(item.get("soumis_cnss", True)),
            "imposable": bool(item.get("imposable", True)),
            "par_defaut": bool(item.get("par_defaut", False)),
        })
    return out


def save_primes_catalogue(catalogue: list[dict[str, Any]]) -> None:
    """Enregistre le catalogue global des primes dans paie_config.json."""
    cfg = get_paie_config()
    cfg["primes_catalogue"] = catalogue
    save_paie_config(cfg)


def get_primes_salarie(tiers_id: int) -> list[dict[str, Any]]:
    """Retourne les primes spécifiquement attribuées à un salarié (liste de dicts)."""
    all_map = get_paie_config().get("primes_salaries")
    if not isinstance(all_map, dict):
        return []
    lst = all_map.get(str(tiers_id))
    return [dict(x) for x in lst if isinstance(x, dict)] if isinstance(lst, list) else []


def save_primes_salarie(tiers_id: int, primes_list: list[dict[str, Any]]) -> None:
    """Enregistre les primes attribuées (et leurs montants personnalisés) pour un salarié."""
    cfg = get_paie_config()
    all_map = cfg.get("primes_salaries")
    if not isinstance(all_map, dict):
        all_map = {}
    all_map[str(tiers_id)] = [dict(x) for x in primes_list if isinstance(x, dict)]
    cfg["primes_salaries"] = all_map
    save_paie_config(cfg)


def agreger_primes_par_rubrique(primes_list: list[dict[str, Any]]) -> dict[str, float]:
    """Agrège une liste de primes attribuées dans les 5 rubriques paie (Transport, Présence, Rendement, Ancienneté, Autres)."""
    tot: dict[str, float] = {k: 0.0 for k, _ in RUBRIQUES_PRIMES}
    for p in primes_list or []:
        if not isinstance(p, dict):
            continue
        rub = str(p.get("rubrique", "autres_primes")).strip()
        if rub not in tot:
            rub = "autres_primes"
        try:
            mnt = max(0.0, float(p.get("montant", 0.0) or 0.0))
        except (TypeError, ValueError):
            mnt = 0.0
        tot[rub] = round(tot[rub] + mnt, 3)
    tot["total"] = round(sum(tot[k] for k, _ in RUBRIQUES_PRIMES), 3)
    return tot


def calculer_prime_individuelle(
    montant_ref: float,
    mode_calcul: str,
    jours_travailles: float = 26.0,
    jours_feries: float = 0.0,
    jours_conges: float = 0.0,
    jours_absences_payees: float = 0.0,
    base_jours: float = 26.0,
) -> float:
    """Calcule le montant mensuel d'une prime selon sa formule réglementaire :
      - `PRORATA_PAYE`               : montant × (Jrs Trav. + Fériés + Congés + Abs. Payées) / base_jours
      - `JOURS_TRAVAILLES_SEULEMENT` : montant × (Jrs Trav. / base_jours) — hors congés et jours fériés
      - `JOURNALIER_TRAVAILLE`       : montant_journalier × Jrs Trav. — hors congés et jours fériés (Lait, Panier)
      - `FORFAIT_FIXE`               : montant fixe si total jours payés > 0, sinon 0.0
    """
    m_ref = max(0.0, float(montant_ref or 0.0))
    if m_ref <= 0.0:
        return 0.0
    b_jrs = float(base_jours or 26.0)
    if b_jrs <= 0.0:
        b_jrs = 26.0
    j_t = max(0.0, float(jours_travailles or 0.0))
    j_f = max(0.0, float(jours_feries or 0.0))
    j_c = max(0.0, float(jours_conges or 0.0))
    j_ap = max(0.0, float(jours_absences_payees or 0.0))
    tot_payes = j_t + j_f + j_c + j_ap

    mode = (mode_calcul or "PRORATA_PAYE").strip().upper()
    if mode == "JOURNALIER_TRAVAILLE":
        return round(m_ref * j_t, 3)
    if mode == "JOURS_TRAVAILLES_SEULEMENT":
        return round(m_ref * (j_t / b_jrs), 3)
    if mode == "FORFAIT_FIXE":
        return round(m_ref, 3) if tot_payes > 0.0 else 0.0
    return round(m_ref * (tot_payes / b_jrs), 3)


def calculer_primes_selon_pointage(
    primes_detail: Optional[list[dict[str, Any]]] = None,
    primes_rubriques: Optional[dict[str, float]] = None,
    jours_travailles: float = 26.0,
    jours_feries: float = 0.0,
    jours_conges: float = 0.0,
    jours_absences_payees: float = 0.0,
    base_jours: float = 26.0,
    catalogue: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Calcule les primes ventilées par rubrique et leur total selon la formule de chaque prime."""
    cat = catalogue if catalogue is not None else get_primes_catalogue()
    cat_by_code = {str(p.get("code", "")): p for p in cat}
    cat_mode_by_code = {k: str(v.get("mode_calcul", "")) for k, v in cat_by_code.items()}
    cat_mode_by_rub: dict[str, str] = {}
    cat_item_by_rub: dict[str, dict[str, Any]] = {}
    for p in cat:
        r_k = str(p.get("rubrique", ""))
        if r_k and r_k not in cat_mode_by_rub and str(p.get("code", "")) == r_k:
            cat_mode_by_rub[r_k] = str(p.get("mode_calcul", ""))
            cat_item_by_rub[r_k] = p

    tot: dict[str, float] = {k: 0.0 for k, _ in RUBRIQUES_PRIMES}
    details_out: list[dict[str, Any]] = []
    cnss_yes = 0.0
    cnss_no = 0.0
    imp_yes = 0.0
    imp_no = 0.0

    if primes_detail:
        for p in primes_detail:
            if not isinstance(p, dict):
                continue
            code = str(p.get("code", "") or "")
            lib = str(p.get("libelle", "") or code)
            rub = str(p.get("rubrique", "autres_primes") or "autres_primes")
            if rub not in tot:
                rub = "autres_primes"
            m_ref = max(0.0, float(p.get("montant", 0.0) or 0.0))
            cat_ref = cat_by_code.get(code, {})
            mc = infer_mode_calcul_prime(
                code, lib, str(p.get("mode_calcul", "") or cat_mode_by_code.get(code, ""))
            )
            soumis_c = bool(p.get("soumis_cnss", cat_ref.get("soumis_cnss", True)))
            imp_c = bool(p.get("imposable", cat_ref.get("imposable", True)))
            m_calc = calculer_prime_individuelle(
                m_ref, mc, jours_travailles, jours_feries, jours_conges, jours_absences_payees, base_jours
            )
            tot[rub] = round(tot[rub] + m_calc, 3)
            if soumis_c:
                cnss_yes += m_calc
            else:
                cnss_no += m_calc
            if imp_c:
                imp_yes += m_calc
            else:
                imp_no += m_calc
            details_out.append({
                "code": code,
                "libelle": lib,
                "rubrique": rub,
                "mode_calcul": mc,
                "soumis_cnss": soumis_c,
                "imposable": imp_c,
                "montant_ref": round(m_ref, 3),
                "montant_calcule": m_calc,
            })
    elif primes_rubriques:
        for rub, _lbl in RUBRIQUES_PRIMES:
            m_ref = max(0.0, float(primes_rubriques.get(rub, 0.0) or 0.0))
            if m_ref <= 0.0:
                continue
            cat_r = cat_item_by_rub.get(rub, {})
            mc = infer_mode_calcul_prime(rub, _lbl, cat_mode_by_rub.get(rub, ""))
            soumis_c = bool(cat_r.get("soumis_cnss", True))
            imp_c = bool(cat_r.get("imposable", True))
            m_calc = calculer_prime_individuelle(
                m_ref, mc, jours_travailles, jours_feries, jours_conges, jours_absences_payees, base_jours
            )
            tot[rub] = m_calc
            if soumis_c:
                cnss_yes += m_calc
            else:
                cnss_no += m_calc
            if imp_c:
                imp_yes += m_calc
            else:
                imp_no += m_calc
            details_out.append({
                "code": rub,
                "libelle": _lbl,
                "rubrique": rub,
                "mode_calcul": mc,
                "soumis_cnss": soumis_c,
                "imposable": imp_c,
                "montant_ref": round(m_ref, 3),
                "montant_calcule": m_calc,
            })

    total_all = round(sum(tot[k] for k, _ in RUBRIQUES_PRIMES), 3)
    return {
        **tot,
        "total": total_all,
        "primes_cnss": round(cnss_yes, 3),
        "primes_non_cnss": round(cnss_no, 3),
        "primes_imposables": round(imp_yes, 3),
        "primes_non_imposables": round(imp_no, 3),
        "details": details_out,
    }

def get_auto_backup_config() -> dict:
    """Retourne la configuration de sauvegarde automatique `.gdbackup`."""
    cfg = get_app_config()
    ab = cfg.get("auto_backup")
    if not isinstance(ab, dict):
        ab = {}
    return {
        "enabled": bool(ab.get("enabled", False)),
        "folder": str(ab.get("folder", "") or ""),
        "keep_last": max(1, int(ab.get("keep_last", 10) or 10)),
        "on_close": bool(ab.get("on_close", True)),
    }


def save_auto_backup_config(enabled: bool, folder: str, keep_last: int = 10, on_close: bool = True) -> None:
    """Enregistre la configuration de sauvegarde automatique dans app_state.json."""
    cfg = get_app_config()
    cfg["auto_backup"] = {
        "enabled": enabled,
        "folder": (folder or "").strip(),
        "keep_last": max(1, keep_last or 10),
        "on_close": on_close,
    }
    save_app_config(cfg)


def get_last_opened_module(username: Optional[str] = None) -> str:
    """Retourne l'identifiant de la dernière interface utilisée/fermée (par utilisateur si connu, sinon global)."""
    cfg = get_app_config()
    uname = (username or "").strip().lower()
    if uname:
        by_u = cfg.get("last_module_by_user")
        if isinstance(by_u, dict) and by_u.get(uname):
            return str(by_u[uname]).strip().lower()
    return str(cfg.get("last_module") or "complet").strip().lower()


def set_last_opened_module(module_id: str, username: Optional[str] = None) -> None:
    """Mémorise la dernière interface ouverte/fermée dans app_state.json (globalement et par utilisateur)."""
    mid = (module_id or "complet").strip().lower()
    if not mid or mid == "hub":
        return
    cfg = get_app_config()
    cfg["last_module"] = mid
    uname = (username or "").strip().lower()
    if uname:
        by_u = cfg.get("last_module_by_user")
        if not isinstance(by_u, dict):
            by_u = {}
        by_u[uname] = mid
        cfg["last_module_by_user"] = by_u
    save_app_config(cfg)


def get_smtp_config() -> dict:
    """Retourne la configuration SMTP enregistrée dans app_state.json (mot de passe déchiffré si protégé)."""
    cfg = get_app_config()
    sm = cfg.get("smtp")
    if not isinstance(sm, dict):
        sm = {}
    raw_pwd = str(sm.get("password", "") or "")
    try:
        pwd = decrypt_secret(raw_pwd) if raw_pwd.startswith("enc:") else raw_pwd
    except Exception:
        pwd = raw_pwd
    return {
        "host": str(sm.get("host", "") or ""),
        "port": int(sm.get("port", 587) or 587),
        "user": str(sm.get("user", "") or ""),
        "password": pwd,
        "sender": str(sm.get("sender", "") or ""),
        "use_tls": bool(sm.get("use_tls", True)),
    }


def save_smtp_config(
    host: str,
    port: int,
    user: str,
    password: str,
    sender: str = "",
    use_tls: bool = True,
) -> None:
    """Enregistre la configuration SMTP dans app_state.json (mot de passe chiffré si possible)."""
    cfg = get_app_config()
    enc_pwd = password
    if password:
        try:
            enc_pwd = encrypt_secret(password)
        except Exception:
            enc_pwd = password
    cfg["smtp"] = {
        "host": (host or "").strip(),
        "port": port or 587,
        "user": (user or "").strip(),
        "password": enc_pwd,
        "sender": (sender or user or "").strip(),
        "use_tls": use_tls,
    }
    save_app_config(cfg)


# ── Sécurité réseau PostgreSQL (mode serveur) ─────────────────────────────────
import secrets as _secrets

def get_or_create_pg_network_password() -> str:
    """Retourne le mot de passe réseau du rôle 'postgres', en le générant et
    en le mémorisant chiffré (`enc:...`) s'il n'existe pas encore."""
    cfg = get_app_config()
    raw = cfg.get("pg_network_password")
    if not raw:
        pw = _secrets.token_urlsafe(18)
        cfg["pg_network_password"] = encrypt_secret(pw)
        save_app_config(cfg)
        return pw
    pw = decrypt_secret(str(raw))
    # Migration transparente : chiffrer un ancien mot de passe encore en clair
    if isinstance(raw, str) and not raw.startswith("enc:"):
        cfg["pg_network_password"] = encrypt_secret(pw)
        save_app_config(cfg)
    return pw


# ── 🔒 Chiffrement local des secrets (mot de passe SMTP, mot de passe réseau
# pour le mode client distant, etc.) ────────────────────────────────────────────────────
# La clé de chiffrement est générée une seule fois et stockée dans un fichier
# séparé (.secret_key) du dossier de données de l'application, protégé par les
# permissions NTFS du profil utilisateur Windows courant. Ce n'est pas aussi
# robuste qu'un coffre système (DPAPI/keyring, non disponibles ici), mais
# c'est largement préférable au stockage en clair pur.
_SECRET_KEY_FILE = APP_DIR / ".secret_key"
_ENC_PREFIX = "enc:"  # marqueur pour distinguer une valeur chiffrée d'une valeur en clair (rétro-compat)

def _get_or_create_fernet_key() -> bytes:
    if _SECRET_KEY_FILE.exists():
        return _SECRET_KEY_FILE.read_bytes()
    from cryptography.fernet import Fernet
    key = Fernet.generate_key()
    try:
        _SECRET_KEY_FILE.write_bytes(key)
        _restrict_file_to_owner(_SECRET_KEY_FILE)
    except Exception:
        pass
    return key

def _restrict_file_to_owner(path: Path):
    """Restreint l'accès à un fichier au seul utilisateur Windows courant
    (icacls), en supprimant l'héritage des permissions du dossier parent.
    Best-effort : un échec n'empêche pas l'application de fonctionner, mais
    affaiblit la protection (fichier alors lisible par tout compte ayant
    accès au profil, comme un administrateur local)."""
    if platform.system() != "Windows":
        try:
            os.chmod(path, 0o600)
        except Exception:
            pass
        return
    try:
        import subprocess
        user = f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}"
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
            capture_output=True, timeout=5, check=False
        )
    except Exception:
        pass

def encrypt_secret(plain: str) -> str:
    """Chiffre une chaîne (ex: mot de passe SMTP) pour stockage dans
    settings.json. Retourne une chaîne préfixée 'enc:' à stocker telle
    quelle. Retourne la chaîne vide inchangée."""
    if not plain:
        return plain
    from cryptography.fernet import Fernet
    f = Fernet(_get_or_create_fernet_key())
    return _ENC_PREFIX + f.encrypt(plain.encode("utf-8")).decode("utf-8")

def decrypt_secret(value: str) -> str:
    """Déchiffre une valeur produite par encrypt_secret(). Si la valeur ne
    porte pas le préfixe 'enc:' (ancien format en clair, ou saisie manuelle
    non chiffrée dans settings.json), elle est retournée TELLE QUELLE pour
    rester rétrocompatible. En cas d'échec de déchiffrement (clé perdue/
    corrompue), retourne une chaîne vide plutôt que de lever une exception."""
    if not value:
        return value
    if not value.startswith(_ENC_PREFIX):
        return value  # valeur en clair (rétrocompatibilité / saisie manuelle)
    try:
        from cryptography.fernet import Fernet
        f = Fernet(_get_or_create_fernet_key())
        return f.decrypt(value[len(_ENC_PREFIX):].encode("utf-8")).decode("utf-8")
    except Exception:
        return ""

# ── Paramètres Export Sage 100 (DME) ───────────────────────────────────────────
SAGE100_VENTE_DEFAULTS = {
    "journal":        "VTE",
    "compte_client":  "411100",
    "compte_tiers":   "0007",
    "compte_vente":   "701103",
    "compte_tva19":   "4367119",
    "compte_tva13":   "4367113",
    "compte_tva7":    "4367107",
    "compte_tva7_5":  "4367108",
    "compte_tva15":   "4367115",
    "compte_tva22_5": "4367122",
    "compte_fodec":   "436781",
    "compte_timbre":  "436782",
}

def get_sage100_vente_params(societe_id=None):
    """Retourne les comptes comptables paramétrables pour l'export Sage 100
    (factures de vente), avec valeurs par défaut si jamais configurés.
    La configuration est mémorisée PAR SOCIÉTÉ (persiste de mois en mois
    pour une même société, sans écraser celle des autres sociétés).
    Si societe_id est None, retourne les valeurs par défaut globales
    (rétro-compatibilité)."""
    cfg = get_app_config()
    all_saved = cfg.get("sage100_vente_params", {})
    if not isinstance(all_saved, dict):
        all_saved = {}
    params = dict(SAGE100_VENTE_DEFAULTS)
    if societe_id is not None:
        raw_saved = all_saved.get(str(societe_id), {})
        saved = raw_saved if isinstance(raw_saved, dict) else {}
    else:
        # Ancien format (clés directement à plat, avant le passage par société)
        saved = {k: v for k, v in all_saved.items() if k in SAGE100_VENTE_DEFAULTS}
    params.update({k: v for k, v in saved.items() if k in SAGE100_VENTE_DEFAULTS})
    return params

def set_sage100_vente_params(societe_id, params: dict):
    """Sauvegarde les comptes comptables paramétrables pour l'export Sage 100,
    propres à une société donnée (conservés d'un mois à l'autre)."""
    cfg = get_app_config()
    all_saved = cfg.get("sage100_vente_params", {})
    if not isinstance(all_saved, dict) or any(k in SAGE100_VENTE_DEFAULTS for k in all_saved):
        all_saved = {}
    all_saved[str(societe_id)] = {k: v for k, v in params.items() if k in SAGE100_VENTE_DEFAULTS}
    cfg["sage100_vente_params"] = all_saved
    save_app_config(cfg)


# ── Paramètres Export Sage 100 — Factures d'Achat ──────────────────────────────
SAGE100_ACHAT_DEFAULTS = {
    "journal":            "ACH",
    "compte_fournisseur": "401100",
    "compte_tiers":       "0001",
    "compte_achat":       "607000",
    "compte_tva19":       "4366619",
    "compte_tva13":       "4366613",
    "compte_tva7":        "4366607",
    "compte_timbre":      "665400",
}

def get_sage100_achat_params(societe_id=None):
    """Retourne les comptes comptables pour l'export Sage 100 des factures d'achat."""
    cfg = get_app_config()
    all_saved = cfg.get("sage100_achat_params", {})
    if not isinstance(all_saved, dict):
        all_saved = {}
    params = dict(SAGE100_ACHAT_DEFAULTS)
    if societe_id is not None:
        raw_saved = all_saved.get(str(societe_id), {})
        saved = raw_saved if isinstance(raw_saved, dict) else {}
    else:
        saved = {k: v for k, v in all_saved.items() if k in SAGE100_ACHAT_DEFAULTS}
    params.update({k: v for k, v in saved.items() if k in SAGE100_ACHAT_DEFAULTS})
    return params

def set_sage100_achat_params(societe_id, params: dict):
    """Sauvegarde les comptes comptables pour l'export Sage 100 achats pour une société."""
    cfg = get_app_config()
    all_saved = cfg.get("sage100_achat_params", {})
    if not isinstance(all_saved, dict):
        all_saved = {}
    all_saved[str(societe_id)] = {k: v for k, v in params.items() if k in SAGE100_ACHAT_DEFAULTS}
    cfg["sage100_achat_params"] = all_saved
    save_app_config(cfg)


# ── Paramètres Export Sage 100 — Retenues à la source (OD) ─────────────────────
# Comptes DGI par case (Point 7 : chaque case a son propre compte comptable Sage)
# Valeurs tunisiennes standard — l'utilisateur peut les personnaliser dans le dialogue.
SAGE100_RS_CASE_ACCOUNTS = {
    # Case : (compte_etat par défaut, libellé court)
    9:  ("432009",  "Honor./Comm. PM/PP réel"),
    10: ("432010",  "Loyers immeubles/hôtels"),
    11: ("432011",  "Redevances/Autres"),
    12: ("432012",  "Jetons présence/Tantièmes"),
    29: ("432029",  "Achats IS 15% — Case 29"),
    30: ("432030",  "Achats IS 10% — Case 30"),
    32: ("432032",  "Achats PP — Case 32"),
}

SAGE100_RS_DEFAULTS = {
    "journal":            "OD",
    "compte_fournisseur": "401100",
    "compte_etat_rs":     "432000",  # compte générique si la case n'a pas de compte spécifique
}
# Injecter les comptes par case dans les defaults
for _c, (_acc, _lbl) in SAGE100_RS_CASE_ACCOUNTS.items():
    SAGE100_RS_DEFAULTS[f"compte_case_{_c}"] = _acc

def get_sage100_rs_params(societe_id=None):
    """Retourne les comptes comptables pour l'export Sage 100 des retenues à la source (OD).
    
    Inclut un compte par case DGI (compte_case_9, compte_case_29, etc.).
    """
    cfg = get_app_config()
    all_saved = cfg.get("sage100_rs_params", {})
    if not isinstance(all_saved, dict):
        all_saved = {}
    params = dict(SAGE100_RS_DEFAULTS)
    if societe_id is not None:
        raw_saved = all_saved.get(str(societe_id), {})
        saved = raw_saved if isinstance(raw_saved, dict) else {}
    else:
        saved = {k: v for k, v in all_saved.items() if k in SAGE100_RS_DEFAULTS}
    params.update({k: v for k, v in saved.items() if k in SAGE100_RS_DEFAULTS})
    return params

def set_sage100_rs_params(societe_id, params: dict):
    """Sauvegarde les comptes comptables pour l'export Sage 100 retenues pour une société."""
    cfg = get_app_config()
    all_saved = cfg.get("sage100_rs_params", {})
    if not isinstance(all_saved, dict):
        all_saved = {}
    all_saved[str(societe_id)] = {k: v for k, v in params.items() if k in SAGE100_RS_DEFAULTS}
    cfg["sage100_rs_params"] = all_saved
    save_app_config(cfg)
