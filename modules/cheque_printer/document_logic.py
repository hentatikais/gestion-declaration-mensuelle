# -*- coding: utf-8 -*-
"""
Logique partagée pour construire le dictionnaire de valeurs à imprimer
(donnees_json) d'un document (chèque, traite, virement), utilisée à la
fois lors de la création (émission) et lors de la modification ultérieure
d'un paiement déjà enregistré (correction d'une erreur de saisie).
"""

from modules.cheque_printer.num2words_fr import montant_en_lettres


def split_lettres(texte, max_len=70):
    """Coupe le montant en lettres en deux lignes si trop long pour la zone imprimée."""
    if len(texte) <= max_len:
        return texte, ""
    mots = texte.split(" ")
    l1, l2 = "", ""
    for m in mots:
        if len(l1) + len(m) + 1 <= max_len:
            l1 = f"{l1} {m}".strip()
        else:
            l2 = f"{l2} {m}".strip()
    return l1, l2


def construire_valeurs(type_doc, compte, tiers, numero, montant, lieu,
                        date_emission_str, date_echeance_str="", motif="",
                        agence="", adresse_tiers="", lignes=None):
    """
    Construit le dictionnaire {cle_champ: texte} à imprimer pour un document,
    ainsi que le montant en toutes lettres complet (non coupé).

    compte / tiers : lignes sqlite3.Row (ou None)
    date_emission_str / date_echeance_str : chaînes déjà formatées "dd/MM/yyyy"
    lignes : (virement multi-bénéficiaires) liste de dicts
        {"nom", "banque", "compte", "montant"} ; le montant du document est
        alors le total des lignes.
    """
    if type_doc == "virement" and lignes:
        montant = round(sum(float(l.get("montant") or 0) for l in lignes), 3)
    montant = float(montant)
    lettres = montant_en_lettres(montant) if montant > 0 else ""
    l1, l2 = split_lettres(lettres)
    montant_txt = f"{montant:,.3f}".replace(",", " ")

    valeurs = {
        "NUMERO": numero or "",
        "MONTANT_CHIFFRES": f"{montant_txt} DT",
        "MONTANT_CHIFFRES_2": f"{montant_txt} DT",
        "MONTANT_LETTRES": l1,
        "MONTANT_LETTRES_2": l2,
        "SIGNATURE": "",
    }

    if type_doc == "cheque":
        valeurs.update({
            "LIEU_DATE": f"{lieu}, le {date_emission_str}",
            "BENEFICIAIRE": tiers["nom"] if tiers else "",
            # PAYABLE_A n'est PAS rempli par défaut : sur la plupart des
            # chéquiers tunisiens, "Payable à" + l'agence sont pré-imprimés
            # et fixes pour tout le chéquier. Ce champ reste disponible
            # dans l'éditeur de modèle pour les cas où il serait vierge.
        })
    elif type_doc == "traite":
        rib_raw = (compte["rib"] if compte and compte.get("rib") else "") or ""
        rib_digits = "".join(ch for ch in str(rib_raw) if ch.isdigit())
        r_bq = rib_digits[0:2] if len(rib_digits) >= 2 else ""
        r_ag = rib_digits[2:5] if len(rib_digits) >= 5 else ""
        r_cp = rib_digits[5:18] if len(rib_digits) >= 18 else rib_digits[5:]
        r_cl = rib_digits[18:20] if len(rib_digits) >= 20 else ""
        domicil = (
            f"{compte['banque_nom']} {compte.get('agence') or ''}".strip()
            if compte else ""
        )
        valeurs.update({
            "AGENCE_EMETTRICE": agence,
            "LIEU_DATE_EMISSION": f"{lieu}, le {date_emission_str}",  # ancien champ combiné (compatibilité)
            "LIEU_EMISSION": lieu,
            "LIEU_EMISSION_2": lieu,
            "DATE_EMISSION": date_emission_str,
            "DATE_EMISSION_2": date_emission_str,
            "DATE_ECHEANCE": date_echeance_str or "",
            "DATE_ECHEANCE_2": date_echeance_str or "",
            "RIB_DOMICILIATION": rib_raw,
            "RIB_BANQUE": r_bq,
            "RIB_AGENCE": r_ag,
            "RIB_COMPTE": r_cp,
            "RIB_CLE": r_cl,
            "RIB_BANQUE_2": r_bq,
            "RIB_AGENCE_2": r_ag,
            "RIB_COMPTE_2": r_cp,
            "RIB_CLE_2": r_cl,
            "TIRE_NOM": compte["titulaire"] if compte else "",
            "TIRE_ADRESSE": (
                (adresse_tiers or "").strip()
                or ((compte.get("adresse") or "") if (compte and hasattr(compte, "get")) else "")
            ),
            "TIREUR_NOM": tiers["nom"] if tiers else "",
            "BENEFICIAIRE_NOM": tiers["nom"] if tiers else "",
            "DOMICILIATION": domicil or (f"{compte['banque_nom']} - {compte['numero']}" if compte else ""),
        })
    elif type_doc == "virement":
        valeurs.update({
            "TITRE": "ORDRE DE VIREMENT",
            "AGENCE_EMETTRICE": agence,
            "LOCALITE": lieu,
            "DATE": date_emission_str,
            "DONNEUR_ORDRE_NOM": compte["titulaire"] if compte else "",
            "DONNEUR_ORDRE_COMPTE": compte["numero"] if compte else "",
            "DONNEUR_ORDRE_BANQUE": compte["banque_nom"] if compte else "",
            "BENEFICIAIRE_NOM": tiers["nom"] if tiers else "",
            "BENEFICIAIRE_RIB": tiers["rib"] if tiers else "",
            "BENEFICIAIRE_BANQUE": tiers["banque_beneficiaire"] if tiers else "",
            "MOTIF": motif,
        })
        if lignes:
            # Une clé par ligne et par colonne du tableau : LIGNE1_NOM, LIGNE1_BANQUE,
            # LIGNE1_COMPTE, LIGNE1_MONTANT, LIGNE2_NOM... (+ TOTAL). Les lignes non
            # utilisées n'ont pas de clé : rien n'est imprimé à leur place.
            for i, l in enumerate(lignes, start=1):
                m = float(l.get("montant") or 0)
                valeurs[f"LIGNE{i}_NOM"] = l.get("nom", "")
                valeurs[f"LIGNE{i}_BANQUE"] = l.get("banque", "")
                valeurs[f"LIGNE{i}_COMPTE"] = l.get("compte", "")
                valeurs[f"LIGNE{i}_MONTANT"] = f"{m:,.3f}".replace(",", " ")
            valeurs["TOTAL"] = montant_txt
            # Compatibilité avec les modèles à un seul bénéficiaire : on y met la 1re ligne.
            premiere = lignes[0]
            valeurs["BENEFICIAIRE_NOM"] = premiere.get("nom", "")
            valeurs["BENEFICIAIRE_RIB"] = premiere.get("compte", "")
            valeurs["BENEFICIAIRE_BANQUE"] = premiere.get("banque", "")
    return valeurs, lettres
