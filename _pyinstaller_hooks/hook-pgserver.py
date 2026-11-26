# _pyinstaller_hooks/hook-pgserver.py
"""
Hook PyInstaller pour pgserver.
S'assure que tous les binaires PostgreSQL embarqués sont inclus.
Placer dans le dossier _pyinstaller_hooks/ du projet.
"""
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

# Inclure tous les fichiers de données pgserver (binaires pg_ctl, postgres, etc.)
datas = collect_data_files('pgserver', includes=['**/*'])

# Inclure les librairies dynamiques
try:
    binaries = collect_dynamic_libs('pgserver')
except Exception:
    binaries = []
