# _pyinstaller_hooks/hook-PySide6.py
"""
Hook PyInstaller pour PySide6.
Force l'inclusion des plugins Qt nécessaires (styles, platforms, imageformats).
"""
from PyInstaller.utils.hooks import collect_data_files

# Plugins Qt essentiels
datas = collect_data_files(
    'PySide6',
    includes=[
        'plugins/platforms/*.dll',
        'plugins/styles/*.dll',
        'plugins/imageformats/*.dll',
        'plugins/iconengines/*.dll',
        'Qt6Core.dll',
        'Qt6Gui.dll',
        'Qt6Widgets.dll',
        'Qt6Network.dll',
    ]
)
