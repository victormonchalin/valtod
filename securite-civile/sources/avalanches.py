# -*- coding: utf-8 -*-
"""Risque d'avalanche par massif (Meteo-France, API Bulletin Avalanche).

Le bulletin d'estimation du risque d'avalanche (BRA) parait chaque jour
vers 16 h, de la mi-decembre a la fin avril environ, et vaut jusqu'au
lendemain 18 h : a 7 h, celui de la veille est en vigueur. L'echelle
europeenne va de 1 (faible) a 5 (tres fort). Ce ne sont pas les couleurs
de la vigilance : le bulletin l'affiche donc en chiffres, sans couleur.

Les massifs du departement figurent dans parametres.json, "massifs"
(numeros de l'API, trouves par outils/preparer_departement.py). Sans
massif : rubrique sans objet."""
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from . import commun, meteofrance
from .commun import HORS_SAISON, SANS_OBJET, Resultat, SourceIndisponible

URL = meteofrance.API + "DPBRA/v1/massif/BRA?id-massif=%d&format=xml"
LISTE = meteofrance.API + "DPBRA/v1/liste-massifs"
NIVEAUX = {1: "faible", 2: "limité", 3: "marqué", 4: "fort", 5: "très fort"}


def date_locale(valeur):
    """Dates du bulletin : heure de Paris, sans fuseau indique."""
    return datetime.fromisoformat(valeur).replace(tzinfo=commun.PARIS)


def entier(valeur):
    try:
        return int(str(valeur).strip())
    except ValueError:
        return None


def texte_de(racine, chemin):
    """Texte d'un element, une phrase par ligne d'origine."""
    element = racine.find(chemin)
    lignes = [re.sub(r"\s+", " ", l).strip(" .") for l in ((element.text or "") if element is not None else "").splitlines()]
    return " ".join(l + "." for l in lignes if l)


def decrire_altitudes(massif):
    """« 3 au-dessus de 2 000 m, 2 en dessous », ou "" si le risque est uniforme."""
    bas, haut, altitude = massif["bas"], massif["haut"], massif["altitude"]
    if haut is None or bas is None or haut == bas or not altitude:
        return ""
    return "%d au-dessus de %s m, %d en dessous" % (haut, "{:,}".format(altitude).replace(",", " "), bas)


def lire_bulletin(contenu, nom):
    """Bulletin d'un massif, sous forme de dictionnaire."""
    try:
        racine = ET.fromstring(contenu)
    except ET.ParseError:
        raise SourceIndisponible("bulletin d'avalanche illisible (%s)" % nom)
    risque = racine.find("CARTOUCHERISQUE/RISQUE")
    if risque is None:
        raise SourceIndisponible("bulletin d'avalanche sans risque (%s)" % nom)
    maximum = entier(risque.get("RISQUEMAXI"))
    if maximum not in NIVEAUX:
        raise SourceIndisponible("risque d'avalanche non estime (%s)" % nom)
    validite = date_locale(racine.get("DATEVALIDITE") or racine.get("DATEECHEANCE"))
    demain = entier(risque.get("RISQUEMAXIJ2"))
    neige = []
    for n in racine.findall("NEIGEFRAICHE/NEIGE24H"):
        quand, cm = date_locale(n.get("DATE")).date(), entier(n.get("SS24Max"))
        if quand >= validite.date() and cm and cm > 0:
            neige.append((cm, quand))
    niveau_neige = racine.find("NEIGEFRAICHE")
    return {"nom": nom, "risque": maximum, "bas": entier(risque.get("RISQUE1")), "haut": entier(risque.get("RISQUE2")),
            "altitude": entier(risque.get("ALTITUDE")), "demain": demain if demain in NIVEAUX else None,
            "date_demain": date_locale(risque.get("DATE_RISQUE_J2")).date() if risque.get("DATE_RISQUE_J2")
            else validite.date() + timedelta(days=1),
            "resume": texte_de(racine, "CARTOUCHERISQUE/RESUME"), "validite": validite,
            "emission": date_locale(racine.get("DATEDIFFUSION") or racine.get("DATEBULLETIN")),
            "neige": max(neige) if neige else None,
            "altitude_neige": entier(niveau_neige.get("ALTITUDESS")) if niveau_neige is not None else None}


def lire(parametres, maintenant):
    massifs = parametres.get("massifs") or []
    if not massifs:
        return Resultat(statut=SANS_OBJET)
    saison = parametres["saisons"]["avalanches"]

    def un(massif):
        try:
            code, contenu = meteofrance.http(URL % massif["id"], acceptes=(404,))
            if code == 404:
                return massif["nom"], "aucun bulletin publie"
            b = lire_bulletin(contenu, massif["nom"])
            if b["validite"] < maintenant:
                return massif["nom"], "bulletin perime (%s)" % b["validite"].strftime("%d/%m %H:%M")
            return massif["nom"], b
        except SourceIndisponible as err:
            return massif["nom"], str(err)
    with ThreadPoolExecutor(max_workers=3) as equipe:
        lus = list(equipe.map(un, massifs))
    bulletins = [b for _, b in lus if isinstance(b, dict)]
    manques = ["%s : %s" % (nom, b) for nom, b in lus if not isinstance(b, dict)]
    if not bulletins:
        if commun.en_saison(maintenant.date(), saison):
            raise SourceIndisponible("aucun bulletin d'avalanche en vigueur (%s)" % " ; ".join(manques[:3]))
        return Resultat(statut=HORS_SAISON, texte="Météo-France · bulletins publiés de la mi-décembre à la fin avril")
    bulletins.sort(key=lambda b: (-b["risque"], -(b["demain"] or 0)))
    maximum = bulletins[0]["risque"]
    return Resultat(heure=max(b["emission"] for b in bulletins), avertissements=manques,
                    texte="Météo-France, avalanches · " + ", ".join(
                        "%s %d" % (b["nom"], b["risque"]) for b in bulletins),
                    detail={"massifs": bulletins, "maximum": maximum, "absents": [n for n, b in lus
                                                                                 if not isinstance(b, dict)]})


def attention(resultat, reglages):
    """Points d'attention : un par niveau de risque, a partir du seuil."""
    if not resultat.ok:
        return []
    points = []
    for n in (5, 4, 3, 2, 1):
        noms = [b["nom"] for b in resultat.detail["massifs"] if b["risque"] == n]
        if n >= reglages["attention_a_partir_de"] and noms:
            points.append("avalanches : risque %s (%d sur 5), %s" % (NIVEAUX[n], n, ", ".join(noms)))
    hausse = [b for b in resultat.detail["massifs"]
              if (b["demain"] or 0) >= reglages["attention_a_partir_de"] > b["risque"]]
    if hausse:
        points.append("avalanches : risque %s prévu le %s, %s" % (
            NIVEAUX[max(b["demain"] for b in hausse)], hausse[0]["date_demain"].strftime("%d/%m"),
            ", ".join(b["nom"] for b in hausse)))
    return points


if __name__ == "__main__":
    # Diagnostic : numeros et noms des massifs, puis bulletins du departement.
    import json
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import bulletin
    reglages = bulletin.charger_parametres(sys.argv[1] if len(sys.argv) > 1 else "73")
    r = lire(reglages, datetime.now(commun.fuseau()))
    print(json.dumps({"statut": r.statut, "texte": r.texte, "heure": str(r.heure), "detail": r.detail,
                      "avertissements": r.avertissements}, ensure_ascii=False, default=str, indent=1))
