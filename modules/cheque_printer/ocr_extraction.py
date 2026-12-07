# -*- coding: utf-8 -*-
"""
Extraction automatique du plafond autorisé et de la date de péremption
imprimés sur un chèque vierge scanné (chéquiers plafonnés / avec date de
validité imprimée par certaines banques tunisiennes).

Deux sources sont utilisées, par ordre de priorité :
1. QR code (si présent sur le chèque) : décodé via OpenCV, plus fiable
   qu'une reconnaissance de texte car il n'y a pas d'ambiguïté de lecture.
   Le contenu décodé est analysé avec les mêmes règles que l'OCR (le
   format exact du QR code variant selon les banques, il n'est pas
   supposé connu à l'avance).
2. OCR (reconnaissance de texte) sur l'ensemble de l'image : utilisé en
   complément ou en repli si aucun QR code n'est détecté ou déchiffrable.

Le résultat reste indicatif : il doit toujours être vérifié/corrigé par
l'utilisateur avant d'être enregistré.
"""

import re

DATE_PATTERN = re.compile(r"\b(\d{1,2})[\/\-.](\d{1,2})[\/\-.](\d{2,4})\b")
DATE_ISO_PATTERN = re.compile(r"\b(\d{4})[\-\/](\d{1,2})[\-\/](\d{1,2})\b")
DATE_COMPACTE_PATTERN = re.compile(r"\b(\d{4})(\d{2})(\d{2})\b")
MONTANT_PATTERN = re.compile(r"(\d[\d\s]{1,}[.,]\d{2,3})")
MONTANT_PATTERN_DEVISE = re.compile(r"(\d[\d\s]{2,}[.,]\d{2,3})\s*(DT|TND|DINARS)", re.IGNORECASE)
MONTANT_PATTERN_ENTIER = re.compile(r"\b(\d{3,7})\b")

MOTS_CLES_DATE = r"valab|valid|p[ée]rim|expir|[ée]ch[ée]an|limite"
MOTS_CLES_PLAFOND = r"plaf|montant\s*max|\bmax\b|maxim|limit|autoris"


def ocr_disponible():
    """Indique si le module Python 'pytesseract' est importable (ne garantit
    pas que le programme Tesseract-OCR lui-même soit installé - voir
    moteur_tesseract_installe() pour cette vérification plus poussée)."""
    try:
        import pytesseract  # noqa: F401
        from PIL import Image  # noqa: F401
        return True
    except ImportError:
        return False


def moteur_tesseract_installe():
    """
    Vérifie que le programme Tesseract-OCR (le moteur lui-même, distinct
    du module Python 'pytesseract') est bien installé et accessible.
    Retourne (True, None) si oui, ou (False, message_explicatif) sinon.
    """
    if not ocr_disponible():
        return False, (
            "Le module Python 'pytesseract' n'est pas installé "
            "(pip install pytesseract Pillow)."
        )
    try:
        import pytesseract
        pytesseract.get_tesseract_version()
        return True, None
    except Exception:
        return False, (
            "Le programme Tesseract-OCR (le moteur de reconnaissance de texte) "
            "n'est pas installé ou introuvable sur cette machine. Ce n'est PAS "
            "un paquet Python (pip install pytesseract ne suffit pas) : il faut "
            "télécharger et exécuter l'installeur séparément :\n"
            "Windows : https://github.com/UB-Mannheim/tesseract/wiki\n"
            "Linux : sudo apt-get install tesseract-ocr tesseract-ocr-fra"
        )


def qr_disponible():
    try:
        import cv2  # noqa: F401
        return True
    except ImportError:
        return False


def _normaliser_annee(jj, mm, aa):
    aa = int(aa)
    if aa < 100:
        aa += 2000
    try:
        jj, mm = int(jj), int(mm)
        if not (1 <= jj <= 31 and 1 <= mm <= 12):
            return None
        return f"{aa:04d}-{mm:02d}-{jj:02d}"
    except ValueError:
        return None


def _normaliser_iso(aa, mm, jj):
    try:
        aa, mm, jj = int(aa), int(mm), int(jj)
        if not (1 <= jj <= 31 and 1 <= mm <= 12):
            return None
        return f"{aa:04d}-{mm:02d}-{jj:02d}"
    except ValueError:
        return None


def _chercher_date_dans_texte(texte):
    """
    Cherche une date dans le texte en testant, dans l'ordre, le format ISO
    (AAAA-MM-JJ, non ambigu grâce à l'année sur 4 chiffres en tête - le
    format le plus courant dans les données de QR code), puis le format
    français JJ/MM/AAAA, puis un format compact AAAAMMJJ sans séparateur.
    Les motifs sont ancrés (\\b) pour éviter qu'un format n'en "phagocyte"
    un autre par erreur (ex: confondre 2027-03-15 avec un format JJ-MM-AA).
    """
    m = DATE_ISO_PATTERN.search(texte)
    if m:
        d = _normaliser_iso(*m.groups())
        if d:
            return d
    m = DATE_PATTERN.search(texte)
    if m:
        d = _normaliser_annee(*m.groups())
        if d:
            return d
    m = DATE_COMPACTE_PATTERN.search(texte)
    if m:
        d = _normaliser_iso(*m.groups())
        if d:
            return d
    return None


def _extraire_date(texte):
    for line in texte.splitlines():
        if re.search(MOTS_CLES_DATE, line, re.IGNORECASE):
            d = _chercher_date_dans_texte(line)
            if d:
                return d
    # Repli : première date trouvée dans le texte, tous formats confondus
    return _chercher_date_dans_texte(texte)


def _parser_montant_plafond(valeur_brute):
    """
    Convertit une chaîne de montant détectée (plafond/"montant max") en
    nombre, en tenant compte d'une ambiguïté réelle observée sur les
    chèques tunisiens :
    - Si une virgule est présente (ex: "851,205.000"), elle sépare les
      milliers et le point sépare les millimes (convention observée sur
      les lettres de change) -> lecture directe classique.
    - Si aucune virgule n'est présente et que le nombre est de la forme
      "N.000" (un seul point suivi d'exactement 3 chiffres, ex: "20.000"),
      ce point sépare very probablement les MILLIERS et non les millimes :
      les plafonds de chèques tunisiens sont toujours des montants ronds
      en milliers de dinars (5.000 / 10.000 / 20.000 / 30.000...), jamais
      des valeurs avec millimes réels. On concatène donc les groupes de
      chiffres au lieu de les diviser.
    """
    valeur_brute = valeur_brute.strip().replace(" ", "")
    if "," in valeur_brute:
        return float(valeur_brute.replace(",", ""))
    m = re.fullmatch(r"(\d{1,3})\.(\d{3})", valeur_brute)
    if m:
        return float(m.group(1) + m.group(2))
    return float(valeur_brute)


def _extraire_plafond(texte):
    for line in texte.splitlines():
        if re.search(MOTS_CLES_PLAFOND, line, re.IGNORECASE):
            m = MONTANT_PATTERN.search(line)
            if m:
                try:
                    return round(_parser_montant_plafond(m.group(1)), 3)
                except ValueError:
                    pass
            # Repli : l'OCR a parfois du mal à lire un point/une virgule fins
            # (surtout sur un scan de qualité moyenne) ; si aucun montant
            # avec séparateur n'est trouvé, on cherche un simple nombre
            # entier sur la même ligne (ex: "20000" au lieu de "20.000").
            m2 = MONTANT_PATTERN_ENTIER.search(line)
            if m2:
                try:
                    return round(float(m2.group(1)), 3)
                except ValueError:
                    pass
    # Repli : un montant suivi de "DT"/"TND" quelque part sur le document
    m = MONTANT_PATTERN_DEVISE.search(texte)
    if m:
        try:
            return round(_parser_montant_plafond(m.group(1)), 3)
        except ValueError:
            pass
    return None


def _charger_image_orientee(image_path):
    """
    Charge une image en appliquant la rotation indiquée par ses métadonnées
    EXIF (essentiel pour les photos prises avec un téléphone, dont
    l'orientation "à l'écran" ne correspond pas toujours à l'orientation
    brute des pixels stockés). Retourne un objet PIL.Image, ou None en cas
    d'échec.
    """
    try:
        from PIL import Image, ImageOps
        img = Image.open(image_path)
        return ImageOps.exif_transpose(img)
    except Exception:
        return None


def lire_qr_code(image_path):
    """
    Tente de détecter et décoder un (ou plusieurs) QR code présent sur
    l'image. Retourne la liste des contenus décodés (chaînes), vide si
    aucun QR code n'est détecté ou si OpenCV n'est pas installé.
    """
    if not qr_disponible():
        return []
    try:
        import cv2
        import numpy as np
        pil_image = _charger_image_orientee(image_path)
        if pil_image is None:
            return []
        image = cv2.cvtColor(np.array(pil_image.convert("RGB")), cv2.COLOR_RGB2BGR)
        detector = cv2.QRCodeDetector()
        # Essaie d'abord la détection multiple (plusieurs QR codes sur l'image)
        try:
            ok, decoded_info, points, _ = detector.detectAndDecodeMulti(image)
            if ok:
                return [d for d in decoded_info if d]
        except Exception:
            pass
        # Repli : détection simple (un seul QR code)
        data, points, _ = detector.detectAndDecode(image)
        return [data] if data else []
    except Exception:
        return []


def extraire_plafond_et_peremption(image_path):
    """
    Retourne un dict {plafond, date_expiration, texte_brut, qr_contenu,
    source, erreur}.
    plafond: float ou None
    date_expiration: 'YYYY-MM-DD' ou None
    qr_contenu: contenu brut du QR code détecté (str) ou None
    source: 'qr', 'ocr', 'qr+ocr' ou None (indique d'où viennent les valeurs)
    """
    resultat = {
        "plafond": None, "date_expiration": None, "texte_brut": "",
        "qr_contenu": None, "source": None, "erreur": None,
    }

    # --- 1. Tentative de lecture du QR code (prioritaire, plus fiable) ---
    qr_contenus = lire_qr_code(image_path)
    if qr_contenus:
        resultat["qr_contenu"] = " | ".join(qr_contenus)
        texte_qr = "\n".join(qr_contenus)
        plafond_qr = _extraire_plafond(texte_qr)
        date_qr = _extraire_date(texte_qr)
        if plafond_qr is not None:
            resultat["plafond"] = plafond_qr
        if date_qr is not None:
            resultat["date_expiration"] = date_qr
        if plafond_qr is not None or date_qr is not None:
            resultat["source"] = "qr"

    # --- 2. OCR (complète les valeurs manquantes, ou seule source si pas de QR) ---
    moteur_ok, message_moteur = moteur_tesseract_installe()
    if not moteur_ok:
        if resultat["source"] is None:
            if "Aucun QR" not in (message_moteur or ""):
                resultat["erreur"] = (
                    "Aucun QR code exploitable détecté. La reconnaissance de texte "
                    "(OCR) n'est pas disponible non plus : " + message_moteur
                )
        return resultat

    try:
        import pytesseract
        image = _charger_image_orientee(image_path)
        if image is None:
            raise ValueError("Impossible de charger l'image")
        texte = pytesseract.image_to_string(image, lang="fra+eng")
        resultat["texte_brut"] = texte
    except Exception as exc:
        if resultat["source"] is None:
            resultat["erreur"] = f"Échec de la lecture OCR ({exc}). Saisissez les valeurs manuellement."
        return resultat

    if resultat["plafond"] is None:
        plafond_ocr = _extraire_plafond(texte)
        if plafond_ocr is not None:
            resultat["plafond"] = plafond_ocr
            resultat["source"] = "qr+ocr" if resultat["source"] == "qr" else "ocr"

    if resultat["date_expiration"] is None:
        date_ocr = _extraire_date(texte)
        if date_ocr is not None:
            resultat["date_expiration"] = date_ocr
            resultat["source"] = "qr+ocr" if resultat["source"] == "qr" else "ocr"

    return resultat
