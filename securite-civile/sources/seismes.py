# -*- coding: utf-8 -*-
"""Seismes des 24 dernieres heures, dans le departement et autour.

Sources (services FDSN, le format commun des observatoires sismologiques) :
- BCSF-Renass (CNRS, Universite de Strasbourg) pour la metropole et les
  Antilles, ou les seismes sont localises par l'OVSM et l'OVSG (IPGP) ;
- USGS (Etats-Unis) pour le Pacifique et les autres territoires.

Un petit seisme n'interesse que s'il est proche, un fort meme lointain :
"rayons_km" donne, pour chaque magnitude, la distance maximale (depuis la
commune la plus proche du departement). Tirs de carriere et autres
evenements non naturels sont ecartes. Une magnitude calculee dans l'heure
peut etre corrigee ensuite."""
import urllib.parse
from datetime import datetime, timedelta, timezone

from . import commun
from .commun import Resultat, SourceIndisponible

CATALOGUES = {
    "renass": ("https://api.franceseisme.fr/fdsnws/event/1/query?", "BCSF-Rénass", "https://renass.unistra.fr/"),
    "usgs": ("https://earthquake.usgs.gov/fdsnws/event/1/query?", "USGS", "https://earthquake.usgs.gov/"),
}
NATURELS = ("earthquake", "")           # type vide : pas encore classe


def interroger(catalogue, debut, fin, latitude, longitude, rayon_degres, magnitude=None):
    """[{date, latitude, longitude, profondeur, magnitude, lieu, genre}], du
    plus recent au plus ancien."""
    demande = {"format": "text", "starttime": debut.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
               "endtime": fin.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
               "latitude": "%.3f" % latitude, "longitude": "%.3f" % longitude,
               "maxradius": "%.2f" % min(180.0, rayon_degres), "orderby": "time"}
    if magnitude is not None:
        demande["minmagnitude"] = "%.1f" % magnitude
    code, contenu = commun.http(CATALOGUES[catalogue][0] + urllib.parse.urlencode(demande), None, commun.NEUTRE,
                                acceptes=(204, 404))
    if code != 200:                     # 204 : aucun seisme, c'est la norme FDSN
        return []
    return lire_texte(contenu.decode("utf-8", "replace"))


def lire_texte(texte):
    lignes = [l for l in texte.splitlines() if l.strip()]
    if not lignes or not lignes[0].startswith("#"):
        raise SourceIndisponible("liste de seismes illisible")
    seismes = []
    for ligne in lignes[1:]:
        c = [x.strip() for x in ligne.split("|")]
        if len(c) < 13:
            continue
        try:
            seismes.append({"date": commun.lire_date(c[1]), "latitude": float(c[2]), "longitude": float(c[3]),
                            "profondeur": float(c[4]) if c[4] else None, "magnitude": float(c[10]),
                            "auteur": c[7], "lieu": c[12], "genre": c[13].lower() if len(c) > 13 else ""})
        except ValueError:
            continue                    # magnitude pas encore calculee
    return seismes


def centre(communes):
    """(latitude, longitude, demi-etendue en degres) du territoire. Les
    longitudes ne franchissent jamais 180 degres dans les territoires suivis."""
    las, los = [c[2] for c in communes], [c[3] for c in communes]
    la, lo = (min(las) + max(las)) / 2, (min(los) + max(los)) / 2
    return la, lo, max(commun.distance_km(la, lo, c[2], c[3]) for c in communes) / 111.0


def garder(seisme, communes, rayons):
    """Seisme complete de sa distance s'il merite d'etre signale, sinon None."""
    if seisme["genre"] not in NATURELS:
        return None
    portees = [km for magnitude, km in rayons if round(seisme["magnitude"], 1) >= magnitude]
    if not portees:
        return None
    distance, nom, la, lo = min((commun.distance_km(seisme["latitude"], seisme["longitude"], c[2], c[3]), c[1], c[2], c[3])
                                for c in communes)
    if distance > max(portees):
        return None
    return dict(seisme, distance=distance, commune=nom,
                direction=commun.cardinal(commun.cap(la, lo, seisme["latitude"], seisme["longitude"])))


def situer(seisme):
    """« a 12 km au nord-ouest de Barcelonnette »."""
    if seisme["distance"] < 3:
        return "près de " + seisme["commune"]
    km = seisme["distance"]
    arrondi = int(round(km)) if km < 100 else int(round(km / 10.0)) * 10
    de = "à l’" if seisme["direction"][0] in "aeiou" else "au "
    return "à %s km %s%s de %s" % ("{:,}".format(arrondi).replace(",", " "), de, seisme["direction"], seisme["commune"])


def decrire(seisme):
    profondeur = "" if seisme["profondeur"] is None or seisme["profondeur"] < 0 else (
        ", profondeur %d km" % round(seisme["profondeur"]))
    return "magnitude %s %s, %s%s" % (commun.nombre(seisme["magnitude"]), situer(seisme),
                                      seisme["date"].strftime("%d/%m à %H h %M"), profondeur)


def lire(parametres, maintenant):
    reglages = parametres["seismes"]
    communes, rayons = commun.communes(parametres["dossier"]), reglages["rayons_km"]
    la, lo, etendue = centre(communes)
    portee = max(km for _, km in rayons) / 111.0 + etendue
    lus = interroger(reglages["catalogue"], maintenant - timedelta(hours=reglages["heures"]), maintenant + timedelta(minutes=5),
                     la, lo, portee, min(m for m, _ in rayons))
    retenus = [s for s in (garder(x, communes, rayons) for x in lus) if s]
    retenus.sort(key=lambda s: -s["magnitude"])
    source = CATALOGUES[reglages["catalogue"]][1]
    return Resultat(
        heure=maintenant, detail={"seismes": retenus, "source": source, "lien": CATALOGUES[reglages["catalogue"]][2],
                                  "heures": reglages["heures"], "afficher_si_rien": reglages["afficher_si_rien"]},
        texte="%s · %s" % (source, " ; ".join(decrire(s) for s in retenus[:4]) if retenus
                           else "aucun séisme à signaler en %d heures" % reglages["heures"]))


def attention(resultat, reglages):
    if not resultat.ok:
        return []
    forts = [s for s in resultat.detail["seismes"] if round(s["magnitude"], 1) >= reglages["attention_a_partir_de"]]
    return ["séisme : " + decrire(s) for s in forts[:2]]


if __name__ == "__main__":
    import json
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import bulletin
    reglages_ = bulletin.charger_parametres(sys.argv[1] if len(sys.argv) > 1 else "73")
    r = lire(reglages_, datetime.now(commun.fuseau()))
    print(json.dumps({"statut": r.statut, "texte": r.texte, "detail": r.detail, "attention": attention(r, reglages_["seismes"])},
                     ensure_ascii=False, default=str, indent=1))
