# -*- coding: utf-8 -*-
"""
document_scanner_qt.py
======================
Acquisition de documents depuis un scanner Windows (WIA — Windows Image Acquisition)
avec assemblage multi-pages en PDF A4 ou sauvegarde PNG pour les pièces jointes.
"""
from __future__ import annotations

from datetime import datetime
import os
from typing import Any, Optional

from msgbox_qt import styled_critical, styled_question, styled_warning

# Format PNG WIA standard (wiaFormatPNG)
_WIA_FORMAT_PNG = "{B96B3CAF-0728-11D3-9D7B-0000F81EF32E}"
_WIA_DEVICE_SCANNER = 1
_WIA_INTENT_UNSPECIFIED = 0
_WIA_BIAS_QUALITY = 65536


def get_scans_dir() -> str:
    """Retourne (et crée si nécessaire) le dossier local de stockage des documents scannés."""
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "GestionDeclarations", "scans")
    os.makedirs(path, exist_ok=True)
    return path


def images_vers_pdf(image_paths: list[str], output_pdf: str) -> str:
    """Assemble une ou plusieurs images scannées en un fichier PDF A4 (une page par image)."""
    if not image_paths:
        raise ValueError("Aucune image à convertir en PDF.")
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as rl_canvas

    page_w, page_h = A4
    margin = 18.0
    max_w = page_w - 2.0 * margin
    max_h = page_h - 2.0 * margin

    c = rl_canvas.Canvas(output_pdf, pagesize=A4)
    for img_path in image_paths:
        ir = ImageReader(img_path)
        iw, ih = ir.getSize()
        if iw <= 0 or ih <= 0:
            continue
        ratio = min(max_w / float(iw), max_h / float(ih))
        dw = float(iw) * ratio
        dh = float(ih) * ratio
        x = (page_w - dw) / 2.0
        y = (page_h - dh) / 2.0
        c.drawImage(ir, x, y, width=dw, height=dh, preserveAspectRatio=True)
        c.showPage()
    c.save()
    return output_pdf


def _acquire_single_page_wia(dest_png: str) -> bool:
    """Lance la fenêtre native Windows WIA pour numériser une page vers `dest_png`.
    Retourne True si une page a été acquise, False si l'utilisateur a annulé.
    Lève RuntimeError si WIA est indisponible ou aucun scanner n'est détecté."""
    try:
        import win32com.client  # type: ignore[import-untyped]
    except Exception as exc:
        raise RuntimeError(
            "Le module pywin32 (win32com) est requis pour piloter un scanner WIA sous Windows."
        ) from exc

    try:
        wia: Any = win32com.client.Dispatch("WIA.CommonDialog")
        img: Any = wia.ShowAcquireImage(
            _WIA_DEVICE_SCANNER,
            _WIA_INTENT_UNSPECIFIED,
            _WIA_BIAS_QUALITY,
            _WIA_FORMAT_PNG,
            False,  # AlwaysSelectDevice
            True,   # UseCommonUI
            False,  # CancelError
        )
    except Exception as exc:
        msg = str(exc)
        low = msg.lower()
        if "cancel" in low or "-2145320954" in low or "0x80210006" in low:
            return False
        if "-2145320939" in low or "0x80210015" in low or "no device" in low:
            raise RuntimeError(
                "Aucun scanner Windows (WIA) n'a été détecté.\n"
                "Vérifiez que le scanner est allumé, connecté et installé dans Windows."
            ) from exc
        raise RuntimeError(f"Erreur scanner WIA : {msg}") from exc

    if img is None:
        return False

    if os.path.exists(dest_png):
        try:
            os.remove(dest_png)
        except OSError:
            pass
    img.SaveFile(dest_png)
    return os.path.isfile(dest_png) and os.path.getsize(dest_png) > 0


def scanner_document_qt(
    parent: Any = None,
    prefix: str = "SCAN",
    as_pdf: bool = True,
    allow_multipage: bool = True,
) -> Optional[str]:
    """Workflow interactif Qt de numérisation via scanner Windows (WIA).
    Permet d'enchaîner plusieurs pages dans un même PDF A4 (ou une image PNG si `as_pdf=False`).
    Retourne le chemin absolu du fichier généré, ou None si annulé/échec."""
    scans_dir = get_scans_dir()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_prefix = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in (prefix or "SCAN"))[:30] or "SCAN"

    pages_png: list[str] = []
    page_idx = 1
    while True:
        tmp_png = os.path.join(scans_dir, f"{safe_prefix}_{stamp}_p{page_idx:02d}.png")
        try:
            ok = _acquire_single_page_wia(tmp_png)
        except RuntimeError as exc:
            # Nettoyage des pages temporaires si la 1re page échoue
            if not pages_png:
                styled_warning(parent, "Scanner indisponible", str(exc))
                return None
            styled_warning(parent, "Fin de numérisation", f"{exc}\nLes {len(pages_png)} page(s) déjà scannée(s) seront conservées.")
            break
        except Exception as exc:
            styled_critical(parent, "Erreur numérisation", str(exc))
            if not pages_png:
                return None
            break

        if not ok:
            break
        pages_png.append(tmp_png)
        page_idx += 1
        if not as_pdf or not allow_multipage:
            break
        if not styled_question(
            parent,
            f"Page {len(pages_png)} scannée ✅",
            f"{len(pages_png)} page(s) numérisée(s).\nVoulez-vous scanner une page supplémentaire dans le même PDF ?",
        ):
            break

    if not pages_png:
        return None

    if not as_pdf:
        return pages_png[0]

    out_pdf = os.path.join(scans_dir, f"{safe_prefix}_{stamp}.pdf")
    try:
        images_vers_pdf(pages_png, out_pdf)
    except Exception as exc:
        styled_critical(parent, "Erreur création PDF scanné", str(exc))
        return pages_png[0]

    # Supprimer les PNG intermédiaires une fois le PDF assemblé
    for p in pages_png:
        try:
            if os.path.isfile(p):
                os.remove(p)
        except OSError:
            pass
    return out_pdf
