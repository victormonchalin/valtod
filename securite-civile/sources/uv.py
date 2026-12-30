# -*- coding: utf-8 -*-
"""Indice UV maximal du jour (Meteo-France, API Environnement, produit
PHEALTH, paquet UVQ ; grille EURW1S40 de 0,025 degre en metropole, grilles
propres a chaque bassin outre-mer, voir territoires.py).

Le fichier est au format GRIB2 compresse (CCSDS) : il est lu par
sources/grib2.py, sans bibliotheque a installer. Chaque fichier contient,
pour deux journees, le maximum sur 24 h de l'indice UV « ciel clair »
(parametre 50) et « ciel nuageux » (parametre 51, retenu s'il existe).

Reseaux : 0 h et 12 h UTC. Celui de 0 h n'est publie que vers 7 h 40
(heure de Paris) : a 7 h, c'est celui de la veille a 12 h UTC qui sert.
Si l'API ne repond pas, le meme fichier est lu sur l'espace public de
Meteo-France (jeu « Produits d'Indices Biometeorologiques - UV » de
data.gouv.fr, Licence Ouverte).

Hors saison (parametres_communs.json, saisons.uv), rien n'est lu. En
simulation, la lecture a lieu quelle que soit la saison.

    python -m sources.uv            lit l'indice du jour (test hors saison)"""
from datetime import datetime, time, timedelta, timezone

from . import commun, grib2, meteofrance, territoires
from .commun import HORS_SAISON, Resultat, SourceIndisponible

GRILLE, PAQUET, ECHEANCES = "EURW1S40", "UVQ", "001H051H"
ECHEANCES_OUTRE_MER = "001H048H"            # grilles CARAIB0025, POLYN0025...
API = ("https://public-api.meteofrance.fr/previnum/DPPaquetENVIRONNEMENT/v1/models/PHEALTH/grids/{grille}/packages/{paquet}/"
       "productPHEALTH?referencetime={reseau}&time={echeances}&format=grib2")
PUBLIC = ("https://meteofrance-pnt.s3.rbx.io.cloud.ovh.net/pnt/{reseau}/phealth/{grille}/{paquet}/"
          "phealth__{grille}__{paquet}__{echeances}__{reseau}.grib2")
NUAGEUX, CLAIR = 51, 50


def categorie(indice, categories):
    """categories : [[0, "faible"], [3, "modéré"], ...] (seuils croissants)."""
    nom = categories[0][1]
    for seuil, libelle in categories:
        if indice >= seuil:
            nom = libelle
    return nom


def points(parametres):
    """Coordonnees des lieux retenus, prises dans la liste des temperatures."""
    par_nom = {p["nom"]: p for p in parametres["temperatures"]}
    lieux = [par_nom[n] for n in parametres.get("uv", []) if n in par_nom]
    if not lieux:
        raise SourceIndisponible("aucun lieu de la liste des temperatures retenu pour l'indice UV")
    return lieux


def reseaux(maintenant):
    """Reseaux candidats, du plus recent au plus ancien."""
    jour = datetime.combine(maintenant.date(), time(0), timezone.utc)
    return [r for r in (jour + timedelta(hours=12), jour, jour - timedelta(hours=12), jour - timedelta(hours=24))
            if r <= maintenant.astimezone(timezone.utc)]


def telecharger(reseau, avertissements, numero=""):
    """Octets du fichier GRIB2 d'un reseau, ou None s'il n'existe pas (encore)."""
    outre_mer = territoires.OUTRE_MER.get(numero)
    fichier = {"reseau": reseau.strftime("%Y-%m-%dT%H:%M:%SZ"), "paquet": PAQUET,
               "grille": outre_mer["uv"] if outre_mer else GRILLE,
               "echeances": ECHEANCES_OUTRE_MER if outre_mer else ECHEANCES}
    try:
        code, contenu = meteofrance.http(API.format(**fichier), delai=60, essais=2, acceptes=(404,))
        if code == 200 and contenu[:4] == b"GRIB":
            return contenu
        if code == 404:
            return None
        raise SourceIndisponible("reponse inattendue de l'API Environnement")
    except SourceIndisponible as err:
        motif = "API Environnement : %s ; fichier public de Meteo-France utilise" % err
        if motif not in avertissements:
            avertissements.append(motif)
    code, contenu = commun.http(PUBLIC.format(**fichier), delai=60, essais=2, acceptes=(403, 404))
    return contenu if code == 200 and contenu[:4] == b"GRIB" else None


def lire(parametres, maintenant):
    saison = parametres["saisons"]["uv"]
    simulation = parametres.get("_simulation", False)
    if not commun.en_saison(maintenant.date(), saison) and not simulation:
        return Resultat(statut=HORS_SAISON, texte="Météo-France · indice UV suivi " + _periode(saison))
    lieux = points(parametres)
    fin_voulue = datetime.combine(maintenant.date() + timedelta(days=1), time(0), timezone.utc)
    avertissements = []
    for reseau in reseaux(maintenant):
        octets = telecharger(reseau, avertissements, parametres["departement"])
        if octets is None:
            continue
        try:
            messages = grib2.messages(octets)
        except grib2.FormatInattendu as err:
            raise SourceIndisponible("fichier UV illisible (%s)" % err)
        du_jour = {m["parametre"]: m for m in messages
                   if m.get("fin") == fin_voulue and m.get("statistique") == 2 and m.get("categorie") == 4}
        message = du_jour.get(NUAGEUX) or du_jour.get(CLAIR)
        if message is None:
            continue
        try:
            valeurs = message["valeurs"]([(p["latitude"], p["longitude"]) for p in lieux])
        except grib2.FormatInattendu as err:
            raise SourceIndisponible("fichier UV illisible (%s)" % err)
        lignes = []
        for p, v in zip(lieux, valeurs):
            if v is None or not -0.5 < v < 25:
                raise SourceIndisponible("indice UV absent ou invraisemblable a %s" % p["nom"])
            indice = int(v + 0.5)
            lignes.append({"nom": p["nom"], "valeur": indice, "brut": v,
                           "categorie": categorie(indice, parametres["seuils_uv"]["categories"])})
        maximum = max(l["valeur"] for l in lignes)
        ciel = "nuageux" if message["parametre"] == NUAGEUX else "clair"
        return Resultat(
            heure=reseau.astimezone(commun.fuseau()), avertissements=avertissements,
            texte="Météo-France · indice maximal du jour, " + ", ".join(
                "%s %d (%s)" % (l["nom"], l["valeur"], l["categorie"]) for l in lignes),
            detail={"points": lignes, "maximum": maximum, "ciel": ciel,
                    "categorie": categorie(maximum, parametres["seuils_uv"]["categories"])})
    raise SourceIndisponible("aucune prevision d'indice UV pour aujourd'hui")


def _periode(periode):
    mois = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
            "octobre", "novembre", "décembre"]

    def lire_date(code):
        m, j = (int(x) for x in code.split("-"))
        return "%s %s" % ("1er" if j == 1 else j, mois[m - 1])
    return "du %s au %s" % (lire_date(periode[0]), lire_date(periode[1]))


if __name__ == "__main__":
    import json
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import bulletin
    reglages = bulletin.charger_parametres(sys.argv[1] if len(sys.argv) > 1 else "63")
    reglages["_simulation"] = True
    r = lire(reglages, datetime.now(commun.fuseau()))
    print(json.dumps({"statut": r.statut, "texte": r.texte, "heure": str(r.heure),
                      "points": r.detail.get("points"), "ciel": r.detail.get("ciel"),
                      "avertissements": r.avertissements}, ensure_ascii=False, default=str))
