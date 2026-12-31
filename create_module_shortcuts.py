# -*- coding: utf-8 -*-
"""Générateur de raccourcis Windows (.lnk) par module métier pour GestionERP Tunisie.

Pointe vers l'exécutable principal unique (`GestionDeclarations.exe` / `GestionERP.exe`)
ou vers `pythonw.exe startup_fix_qt.py` en mode développement, avec les arguments CLI :
  --hub | --module=commercial | --module=comptabilite | --module=paie | --pos | --module=recouvrement
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Optional

MODULE_SHORTCUTS: list[tuple[str, str, str]] = [
    ("hub",          "GestionERP — Hub Modules",        "--hub"),
    ("commercial",   "GestionERP — Commercial & Stock", "--module=commercial"),
    ("comptabilite", "GestionERP — Comptabilité SCE",   "--module=comptabilite"),
    ("paie",         "GestionERP — Paie & RH",          "--module=paie"),
    ("pos",          "GestionERP — Caisse POS",         "--pos"),
    ("recouvrement", "GestionERP — Recouvrement",       "--module=recouvrement"),
]


def _resolve_target_and_workdir() -> tuple[str, str, str]:
    """Retourne `(target_exe, base_args, workdir)` selon que l'app est compilée ou lancée via Python."""
    if getattr(sys, "frozen", False):
        exe = os.path.abspath(sys.executable)
        return exe, "", os.path.dirname(exe)
    proj_dir = os.path.dirname(os.path.abspath(__file__))
    py_exe = sys.executable
    pyw = os.path.join(os.path.dirname(py_exe), "pythonw.exe")
    target = pyw if os.path.isfile(pyw) else py_exe
    entry = os.path.join(proj_dir, "startup_fix_qt.py")
    return target, f'"{entry}"', proj_dir


def _escape_ps(s: str) -> str:
    return s.replace("'", "''")


def create_windows_module_shortcuts(
    module_ids: Optional[Iterable[str]] = None,
    dest_dir: Optional[str] = None,
) -> list[str]:
    """Crée les raccourcis `.lnk` Windows pour les modules demandés dans `dest_dir` (Bureau par défaut)."""
    selected = set(module_ids) if module_ids is not None else {m[0] for m in MODULE_SHORTCUTS}
    target, base_args, workdir = _resolve_target_and_workdir()
    icon_file = os.path.join(workdir, "assets", "icon.ico")

    if dest_dir is None:
        dest_dir = str(Path.home() / "Desktop")
    os.makedirs(dest_dir, exist_ok=True)

    created: list[str] = []
    ps_cmds: list[str] = ["$ws = New-Object -ComObject WScript.Shell"]
    for mid, title, flag in MODULE_SHORTCUTS:
        if mid not in selected:
            continue
        lnk_path = os.path.join(dest_dir, f"{title}.lnk")
        args = f"{base_args} {flag}".strip()
        ps_cmds.append(
            f"$sc = $ws.CreateShortcut('{_escape_ps(lnk_path)}');"
            f"$sc.TargetPath = '{_escape_ps(target)}';"
            f"$sc.Arguments = '{_escape_ps(args)}';"
            f"$sc.WorkingDirectory = '{_escape_ps(workdir)}';"
            f"$sc.Description = '{_escape_ps(title)}';"
            + (f"$sc.IconLocation = '{_escape_ps(icon_file)}';" if os.path.isfile(icon_file) else "")
            + "$sc.Save()"
        )
        created.append(lnk_path)

    if len(ps_cmds) > 1:
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "\n".join(ps_cmds)],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or "Échec création raccourcis Windows.")
    return created


if __name__ == "__main__":
    mods = None
    out_dir = None
    for a in sys.argv[1:]:
        if a.startswith("--modules="):
            mods = [x.strip() for x in a.split("=", 1)[1].split(",") if x.strip()]
        elif a.startswith("--dest="):
            out_dir = a.split("=", 1)[1].strip()
    paths = create_windows_module_shortcuts(mods, out_dir)
    print(f"{len(paths)} raccourci(s) créé(s) :")
    for p in paths:
        print(" -", p)
