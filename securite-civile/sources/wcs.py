# -*- coding: utf-8 -*-
"""Champs prevus par les modeles de Meteo-France (AROME, ARPEGE), lus un par
un sur leur service WCS : une grandeur, une heure, un petit cadre autour des
points voulus. La reponse est une image GeoTIFF dont chaque pixel porte une
valeur.

Meteo-France accepte 50 appels par minute pour chaque modele : les appels
sont espaces (ESPACEMENT) pour rester sous cette limite."""
import re
import struct
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

from . import meteofrance
from .commun import SourceIndisponible

AROME_FRANCE = "arome/1.0/wcs/MF-NWP-HIGHRES-AROME-001-FRANCE-WCS/"
AROME_OUTRE_MER = "arome/1.0/wcs/MF-NWP-HIGHRES-AROME-OM-0025-%s-WCS/"
ARPEGE_EUROPE = "arpege/1.0/wcs/MF-NWP-GLOBAL-ARPEGE-01-EUROPE-WCS/"
SOL = "SPECIFIC_HEIGHT_LEVEL_ABOVE_GROUND"
MARGE = 0.03                    # degres autour des points demandes
ESPACEMENT = 1.25               # secondes entre deux appels au meme modele
# Bornes de vraisemblance, par unite lue dans le fichier.
UNITES = {b"[C]</Item>": ("°C", 0.0, -45.0, 50.0), b"[K]</Item>": ("°C", 273.15, -45.0, 50.0),
          b"[m/s]</Item>": ("m/s", 0.0, 0.0, 110.0)}

_verrou, _prochain, _capacites = threading.Lock(), {}, {}
_lectures = {}


def vider():
    """Oublie les listes deja lues (tests)."""
    _capacites.clear()
    _prochain.clear()


def appeler(modele, suite, delai=60):
    """Appel au service d'un modele, espace du precedent."""
    famille = modele.split("/")[0]
    with _verrou:
        attente = _prochain.get(famille, 0) - time.monotonic()
        _prochain[famille] = max(time.monotonic(), _prochain.get(famille, 0)) + ESPACEMENT
    if attente > 0:
        time.sleep(attente)
    return meteofrance.http(meteofrance.API + modele + suite, delai=delai)[1]


def emissions(modele, champ, maintenant, age_max_h=24):
    """Series disponibles pour un champ, de la plus ancienne a la plus
    recente : ["2026-12-29T06.00.00Z", ...]."""
    with _verrou:
        verrou = _lectures.setdefault(modele, threading.Lock())
    with verrou:                # deux rubriques peuvent la demander ensemble
        if modele not in _capacites:
            _capacites[modele] = appeler(modele, "GetCapabilities?service=WCS&version=2.0.1&language=fre",
                                         90).decode("utf-8", "replace")
    trouvees = set(re.findall(r"(?<![A-Z_])" + re.escape("%s__%s" % (champ, SOL)) + r"___(\d{4}-\d\d-\d\dT\d\d\.\d\d\.\d\dZ)(?![_\w])",
                              _capacites[modele]))
    recentes = [s for s in sorted(trouvees)
                if timedelta(0) <= maintenant - date_emission(s) < timedelta(hours=age_max_h)]
    if not recentes:
        raise SourceIndisponible("aucune prevision recente du modele %s" % modele.split("/")[0].upper())
    return recentes


def date_emission(serie):
    return datetime.strptime(serie, "%Y-%m-%dT%H.%M.%SZ").replace(tzinfo=timezone.utc)


def cadre(points, marge=MARGE):
    """Partie de la demande qui limite la carte aux points voulus."""
    return "&subset=lat(%.2f,%.2f)&subset=long(%.2f,%.2f)" % (
        min(p["latitude"] for p in points) - marge, max(p["latitude"] for p in points) + marge,
        min(p["longitude"] for p in points) - marge, max(p["longitude"] for p in points) + marge)


def carte(modele, champ, serie, heure, zone, hauteur):
    """Fonction (latitude, longitude) -> valeur, pour une heure (UTC)."""
    return lire_tiff(appeler(modele, "GetCoverage?service=WCS&version=2.0.1&coverageid=%s__%s___%s"
                             "&subset=time(%s)%s&subset=height(%d)&format=%s"
                             % (champ, SOL, serie, heure.strftime("%Y-%m-%dT%H:%M:%SZ"), zone, hauteur,
                                urllib.parse.quote("image/tiff", safe=""))))


def releves(modele, champ, maintenant, heures, points, hauteur, age_max_h=24, tolerer=False):
    """(date d'emission, [(heure, [valeur de chaque point])]) de la
    serie la plus recente qui couvre toutes les heures demandees.

    La derniere serie peut etre encore en cours de publication : on commence
    par la derniere heure voulue, et on recule d'une serie au besoin.
    tolerer : les heures deja passees a l'emission de la serie sont omises,
    au lieu de faire choisir une serie plus ancienne."""
    zone, erreur = cadre(points), None
    for serie in reversed(emissions(modele, champ, maintenant, age_max_h)[-4:]):
        lues = []
        try:
            for heure in sorted(heures, reverse=True):
                if heure <= date_emission(serie) and tolerer:
                    break
                if heure < date_emission(serie):
                    raise SourceIndisponible("prevision trop recente pour les heures voulues")
                grille = carte(modele, champ, serie, heure, zone, hauteur)
                lues.append((heure, [grille(p["latitude"], p["longitude"]) for p in points]))
        except SourceIndisponible as err:
            erreur = err
            continue
        if lues:
            return date_emission(serie), lues[::-1]
    raise erreur or SourceIndisponible("aucune heure a venir dans les previsions")


def lire_tiff(octets):
    """Lecture d'un GeoTIFF simple (une bande, flottants, non compresse),
    tel que le fournit Meteo-France. Renvoie une fonction (lat, lon) ->
    valeur au point de grille le plus proche (degres Celsius ou m/s ;
    l'unite est lue dans le fichier)."""
    ordre = {b"II": "<", b"MM": ">"}.get(octets[:2])
    if ordre is None:
        raise SourceIndisponible("fichier de prevision illisible")
    tailles = {1: ("B", 1), 2: ("s", 1), 3: ("H", 2), 4: ("I", 4), 11: ("f", 4), 12: ("d", 8)}
    debut = struct.unpack(ordre + "I", octets[4:8])[0]
    champs = {}
    for i in range(struct.unpack(ordre + "H", octets[debut:debut + 2])[0]):
        p = debut + 2 + 12 * i
        etiquette, genre, compte = struct.unpack(ordre + "HHI", octets[p:p + 8])
        if genre not in tailles or genre == 2:
            continue
        lettre, taille = tailles[genre]
        place = (p + 8 if compte * taille <= 4
                 else struct.unpack(ordre + "I", octets[p + 8:p + 12])[0])
        champs[etiquette] = struct.unpack(
            "%s%d%s" % (ordre, compte, lettre), octets[place:place + compte * taille])
    unite = next((u for motif, u in UNITES.items() if motif in octets), None)
    if unite is None:
        raise SourceIndisponible("unite inconnue dans le fichier de prevision")
    _, zero, mini, maxi = unite
    largeur, hauteur, bits = champs[256][0], champs[257][0], champs[258][0]
    if champs.get(259, (1,))[0] != 1 or champs.get(339, (3,))[0] != 3 or bits not in (32, 64):
        raise SourceIndisponible("format de prevision inattendu")
    donnees = b"".join(octets[o:o + n] for o, n in zip(champs[273], champs[279]))
    valeurs = struct.unpack("%s%d%s" % (ordre, largeur * hauteur, "f" if bits == 32 else "d"),
                            donnees[:largeur * hauteur * bits // 8])
    pas_x, pas_y = champs[33550][:2]
    i0, j0, _, x0, y0, _ = champs[33922][:6]
    # 1 = le point d'ancrage est un coin de maille ; 2 = son centre.
    cles = champs.get(34735, ())
    coin = 0.5
    for k in range(4, len(cles) - 3, 4):
        if cles[k] == 1025 and cles[k + 3] == 2:
            coin = 0.0

    def valeur(latitude, longitude):
        colonne = round((longitude - x0) / pas_x + i0 - coin)
        ligne = round((y0 - latitude) / pas_y + j0 - coin)
        if not (0 <= colonne < largeur and 0 <= ligne < hauteur):
            raise SourceIndisponible("point hors de la zone de prevision demandee")
        v = valeurs[ligne * largeur + colonne] - zero
        if not mini <= v <= maxi:
            raise SourceIndisponible("prevision invraisemblable (%.1f %s)" % (v, unite[0]))
        return v
    return valeur
