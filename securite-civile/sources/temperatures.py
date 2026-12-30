# -*- coding: utf-8 -*-
"""Temperatures prevues en quelques points du departement (modele AROME
de Meteo-France, maille d'environ 1 km en metropole et 2,5 km outre-mer,
temperature a 2 m).

En saison froide : minimale de la nuit prochaine (18 h - 9 h).
En saison chaude, et toute l'annee outre-mer : maximale du jour (10 h -
21 h). Heures locales du territoire."""
from datetime import datetime, time, timedelta, timezone

from . import commun, territoires, wcs
from .commun import Resultat

CHAMP = "TEMPERATURE"


def echeances(maintenant, maximales):
    jour, ici = maintenant.date(), commun.fuseau()
    if maximales:
        debut = datetime.combine(jour, time(10), ici)
        fin = datetime.combine(jour, time(21), ici)
    else:
        debut = datetime.combine(jour, time(18), ici)
        fin = datetime.combine(jour + timedelta(days=1), time(9), ici)
    heures, h = [], debut.astimezone(timezone.utc)
    while h <= fin:
        heures.append(h)
        h += timedelta(hours=1)
    return heures


def lire(parametres, maintenant):
    points = parametres["temperatures"]
    maximales = commun.en_saison(maintenant.date(), parametres["saisons"]["temperatures_maximales"])
    emission, releves = wcs.releves(territoires.arome(parametres["departement"]), CHAMP, maintenant,
                                    echeances(maintenant, maximales), points, 2)
    choisir = max if maximales else min
    lignes = [{"nom": p["nom"], "altitude": p.get("altitude", ""),
               "valeur": int(round(choisir(valeurs[i] for _, valeurs in releves)))}
              for i, p in enumerate(points)]
    return Resultat(heure=emission.astimezone(commun.fuseau()), detail={"maximales": maximales, "points": lignes})
