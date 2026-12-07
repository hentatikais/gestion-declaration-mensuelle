# -*- coding: utf-8 -*-
"""
Conversion d'un montant numérique en toutes lettres (français),
adapté au Dinar Tunisien (1 DT = 1000 millimes).
"""

UNITS = ["", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf"]
TEENS = ["dix", "onze", "douze", "treize", "quatorze", "quinze", "seize",
         "dix-sept", "dix-huit", "dix-neuf"]
TENS_WORD = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}


def _convert_0_99(n: int) -> str:
    if n < 10:
        return UNITS[n]
    if n < 20:
        return TEENS[n - 10]
    if n < 70:
        dizaine, unite = divmod(n, 10)
        mot = TENS_WORD[dizaine]
        if unite == 0:
            return mot
        if unite == 1:
            return f"{mot} et un"
        return f"{mot}-{UNITS[unite]}"
    if n < 80:
        # 70-79 : soixante-dix ...
        reste = n - 60
        if reste == 11:
            return "soixante et onze"
        return f"soixante-{TEENS[reste - 10]}"
    if n < 100:
        # 80-99 : quatre-vingt(s) ...
        reste = n - 80
        if reste == 0:
            return "quatre-vingts"
        if reste < 10:
            return f"quatre-vingt-{UNITS[reste]}"
        return f"quatre-vingt-{TEENS[reste - 10]}"
    return ""


def _convert_0_999(n: int) -> str:
    if n < 100:
        return _convert_0_99(n)
    centaine, reste = divmod(n, 100)
    if centaine == 1:
        mot = "cent"
    else:
        mot = f"{UNITS[centaine]} cent"
        if reste == 0:
            mot += "s"  # deux cents, trois cents...
    if reste == 0:
        return mot
    return f"{mot} {_convert_0_99(reste)}"


def _convert_entier(n: int) -> str:
    if n == 0:
        return "zéro"

    groupes = []
    temp = n
    while temp > 0:
        groupes.append(temp % 1000)
        temp //= 1000
    # groupes[0]=unités, [1]=milliers, [2]=millions, [3]=milliards

    noms = ["", "mille", "million", "milliard"]
    mots = []
    for i in range(len(groupes) - 1, -1, -1):
        val = groupes[i]
        if val == 0:
            continue
        if i == 1:  # mille
            if val == 1:
                mots.append("mille")
            else:
                mots.append(f"{_convert_0_999(val)} mille")
        elif i >= 2:
            base = _convert_0_999(val)
            suffixe = noms[i] + ("s" if val > 1 and i >= 2 else "")
            # million/milliard prennent un "s", mille jamais
            if i == 2:
                suffixe = "million" + ("s" if val > 1 else "")
            elif i == 3:
                suffixe = "milliard" + ("s" if val > 1 else "")
            mots.append(f"{base} {suffixe}")
        else:
            mots.append(_convert_0_999(val))
    return " ".join(mots)


def montant_en_lettres(montant, devise="dinars", sous_unite="millimes", decimales=3):
    """
    Convertit un montant (float) en toutes lettres.
    Par défaut adapté au Dinar Tunisien (3 décimales = millimes).
    Exemple: 1250.500 -> "un mille deux cent cinquante dinars et cinq cents millimes"
    """
    montant = round(float(montant), decimales)
    partie_entiere = int(montant)
    facteur = 10 ** decimales
    partie_frac = int(round((montant - partie_entiere) * facteur))

    mot_entier = _convert_entier(partie_entiere)
    devise_mot = devise[:-1] if partie_entiere <= 1 and devise.endswith("s") else devise
    if partie_entiere == 0:
        phrase = f"zéro {devise}"
    else:
        phrase = f"{mot_entier} {devise_mot if partie_entiere <= 1 else devise}"

    if partie_frac > 0:
        mot_frac = _convert_entier(partie_frac)
        sous_unite_mot = sous_unite[:-1] if partie_frac <= 1 else sous_unite
        phrase += f" et {mot_frac} {sous_unite_mot}"

    phrase = phrase[0:1].upper() + phrase[1:]
    return phrase


if __name__ == "__main__":
    tests = [0, 1, 15, 21, 71, 80, 81, 90, 99, 100, 101, 200, 250, 1000, 1001,
             1250.500, 2500, 1000000, 3400.750, 999999.999]
    for t in tests:
        print(t, "->", montant_en_lettres(t))
