# -*- coding: utf-8 -*-
"""Systemes tropicaux en cours autour d'un territoire d'outre-mer.

Antilles et Guyane : liste du Centre national des ouragans des Etats-Unis
(NHC, centre officiel de l'Organisation meteorologique mondiale pour
l'Atlantique nord). Pacifique et ocean Indien : GDACS, qui rassemble les
bulletins des centres specialises ; donnees indicatives.

La vigilance de Meteo-France reste la reference : cette ligne dit seulement
ce qui circule au large, plusieurs jours avant une eventuelle vigilance.
Reglages : "cyclones" (sources/territoires.py). Metropole : sans objet."""
import json
import urllib.parse
from datetime import datetime, timedelta

from . import commun
from .commun import SANS_OBJET, Resultat, SourceIndisponible

NHC = "https://www.nhc.noaa.gov/CurrentStorms.json"
GDACS = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH?"
KMH = 1.852                             # un noeud
CLASSES = {"TD": "dépression tropicale", "STD": "dépression subtropicale", "TS": "tempête tropicale",
           "STS": "tempête subtropicale", "HU": "ouragan", "MH": "ouragan majeur", "PTC": "cyclone post-tropical ou potentiel",
           "PT": "cyclone post-tropical", "PC": "perturbation surveillée"}
SAFFIR_SIMPSON = [(252, 5), (209, 4), (178, 3), (154, 2), (119, 1)]     # km/h


def categorie(vent_kmh):
    return next((c for seuil, c in SAFFIR_SIMPSON if vent_kmh >= seuil), 0)


def lire_nhc():
    """[{nom, genre, vent (km/h), latitude, longitude, cap, date}]"""
    systemes = commun.lire_json(NHC, None, commun.NEUTRE).get("activeStorms")
    if systemes is None:
        raise SourceIndisponible("liste du NHC illisible")
    lus = []
    for s in systemes:
        vent = float(s.get("intensity") or 0) * KMH
        lus.append({"nom": s["name"], "genre": CLASSES.get(s.get("classification"), "système tropical"), "vent": vent,
                    "latitude": float(s["latitudeNumeric"]), "longitude": float(s["longitudeNumeric"]),
                    "cap": s.get("movementDir"), "date": commun.lire_date(s["lastUpdate"]), "maximum": False})
    return lus


def lire_gdacs(maintenant):
    jours = [(maintenant + timedelta(days=d)).strftime("%Y-%m-%d") for d in (-20, 1)]
    demande = urllib.parse.urlencode({"eventlist": "TC", "fromDate": jours[0], "toDate": jours[1],
                                      "alertlevel": "green;orange;red"}, safe=";")
    code, contenu = commun.http(GDACS + demande, None, commun.NEUTRE, acceptes=(204, 404))
    if code != 200 or not contenu.strip():      # aucun evenement sur la periode
        return []
    try:
        elements = json.loads(contenu)["features"]
    except (ValueError, KeyError):
        raise SourceIndisponible("liste de GDACS illisible")
    lus = []
    for e in elements:
        p = e["properties"]
        fin = commun.lire_date(p["todate"])
        if p.get("eventtype") != "TC" or str(p.get("iscurrent")).lower() != "true" or maintenant - fin > timedelta(hours=48):
            continue
        # GDACS donne le vent maximal depuis la naissance du systeme.
        nom = p.get("eventname") or p["name"].replace("Tropical Cyclone ", "")
        lus.append({"nom": nom.rsplit("-", 1)[0].capitalize(), "genre": "système tropical",
                    "vent": float((p.get("severitydata") or {}).get("severity") or 0),
                    "latitude": float(e["geometry"]["coordinates"][1]), "longitude": float(e["geometry"]["coordinates"][0]),
                    "cap": None, "date": fin, "maximum": True})
    return lus


def decrire(s, territoire):
    """« ouragan Beryl (categorie 4, vents de 230 km/h), a 640 km a l'est de la Martinique »"""
    c = categorie(s["vent"])
    vent = "vents %s %d km/h" % ("jusqu’à" if s["maximum"] else "de", int(round(s["vent"] / 5.0)) * 5) if s["vent"] else ""
    details = ", ".join(x for x in ("catégorie %d" % c if c and not s["maximum"] else "", vent) if x)
    if s["distance"] < 50:
        place = "sur le territoire"
    else:
        de = "à l’" if s["direction"][0] in "aeiou" else "au "
        place = "à %s km %s%s %s" % ("{:,}".format(int(round(s["distance"] / 10.0)) * 10).replace(",", " "), de,
                                     s["direction"], territoire)
    return "%s %s%s, %s" % (s["genre"], s["nom"], " (%s)" % details if details else "", place)


def lire(parametres, maintenant):
    reglages = parametres.get("cyclones")
    if not reglages:
        return Resultat(statut=SANS_OBJET)
    systemes = lire_nhc() if reglages["source"] == "nhc" else lire_gdacs(maintenant)
    communes, proches = commun.communes(parametres["dossier"]), []
    for s in systemes:
        distance, la, lo = min((commun.distance_km(s["latitude"], s["longitude"], c[2], c[3]), c[2], c[3]) for c in communes)
        if distance > reglages["rayon_km"]:
            continue
        s.update(distance=distance, direction=commun.cardinal(commun.cap(la, lo, s["latitude"], s["longitude"])))
        proches.append(s)
    proches.sort(key=lambda s: s["distance"])
    for s in proches:
        s["texte"] = decrire(s, reglages["du_territoire"])
    return Resultat(
        heure=max((s["date"] for s in proches), default=maintenant),
        detail={"systemes": proches, "source": reglages["nom"], "lien": reglages["lien"], "rayon_km": reglages["rayon_km"]},
        texte="%s · %s" % (reglages["nom"], " ; ".join(s["texte"] for s in proches) if proches else
                           "aucun système à moins de %s km" % "{:,}".format(reglages["rayon_km"]).replace(",", " ")))


def attention(resultat, reglages):
    if not resultat.ok or not reglages:
        return []
    return ["cyclone : " + s["texte"] for s in resultat.detail["systemes"] if s["distance"] <= reglages["attention_km"]]


if __name__ == "__main__":
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import bulletin
    reglages_ = bulletin.charger_parametres(sys.argv[1] if len(sys.argv) > 1 else "972")
    r = lire(reglages_, datetime.now(commun.fuseau()))
    print(r.statut, r.texte, r.heure, attention(r, reglages_.get("cyclones")))
