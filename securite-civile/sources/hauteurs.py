# -*- coding: utf-8 -*-
"""Hauteurs d'eau mesurees (Hub'Eau, API Hydrometrie, temps reel, libre).

Lues seulement si un troncon Vigicrues du departement est en jaune ou
plus : hauteur actuelle aux stations de ce troncon (liste dans
parametres.json, "stations_hauteurs", tiree du referentiel Vigicrues) et
tendance sur 6 h (en hausse, stable, en baisse).

Ce module est appele apres Vigicrues (bulletin.py), pas en parallele des
autres sources. Hors vigilance : rien. Hub'Eau muet pendant une vigilance :
« hauteurs n.d. »."""
import json
import urllib.parse
from datetime import timedelta, timezone

from . import commun
from .commun import ND, Resultat, SourceIndisponible

URL = ("https://hubeau.eaufrance.fr/api/v2/hydrometrie/observations_tr?code_entite=%s&grandeur_hydro=H"
       "&date_debut_obs=%s&size=20000&fields=code_station,date_obs,resultat_obs")


def series(codes, maintenant, reglages):
    """{station: [(date, hauteur en mm)]}, triees par date."""
    debut = (maintenant - timedelta(hours=reglages["tendance_sur_h"] + 1)).astimezone(timezone.utc)
    adresse = URL % (",".join(codes), urllib.parse.quote(debut.strftime("%Y-%m-%dT%H:%M:%SZ")))
    code, contenu = commun.http(adresse, delai=40, acceptes=(206,))
    try:
        donnees = json.loads(contenu)["data"]
    except (ValueError, KeyError, TypeError):
        raise SourceIndisponible("reponse illisible de Hub'Eau")
    resultat = {}
    for d in donnees:
        try:
            resultat.setdefault(d["code_station"], []).append((commun.lire_date(d["date_obs"]),
                                                               float(d["resultat_obs"])))
        except (KeyError, TypeError, ValueError):
            continue
    for serie in resultat.values():
        serie.sort()
    return resultat


def mesure(serie, maintenant, reglages):
    """{"hauteur_m", "heure", "ecart_cm", "tendance"} ou None si trop ancienne."""
    if not serie:
        return None
    quand, hauteur = serie[-1]
    if maintenant - quand > timedelta(hours=reglages["mesure_max_h"]):
        return None
    cible = quand - timedelta(hours=reglages["tendance_sur_h"])
    proches = [m for m in serie if abs(m[0] - cible) <= timedelta(minutes=45)]
    ecart = tendance = None
    if proches:
        avant = min(proches, key=lambda m: abs(m[0] - cible))[1]
        ecart = (hauteur - avant) / 10.0
        tendance = ("en hausse" if ecart >= reglages["stable_en_dessous_de_cm"]
                    else "en baisse" if ecart <= -reglages["stable_en_dessous_de_cm"] else "stable")
    return {"hauteur_m": hauteur / 1000.0, "heure": quand, "ecart_cm": ecart, "tendance": tendance}


def choisir(lignes, maximum):
    """(stations affichees, nombre des autres). Un long cours d'eau en compte
    des dizaines : au-dela du maximum, celles ou l'eau monte le plus."""
    if len(lignes) <= maximum + 1:
        return lignes, 0
    par_hausse = sorted(lignes, key=lambda l: (l.get("hauteur_m") is None, -(l.get("ecart_cm") or 0)))
    return par_hausse[:maximum], len(lignes) - maximum


def lire(parametres, maintenant, crues):
    """None hors vigilance ; sinon un Resultat (ok ou n.d.)."""
    if not crues.ok or not crues.niveau:
        return None
    vigilants = crues.detail.get("vigilants")
    if not vigilants:
        return Resultat(statut=ND, avertissements=["troncons en vigilance inconnus (Vigicrues non lu)"],
                        texte="hauteurs n.d.")
    reglages = parametres["hauteurs"]
    stations = parametres.get("stations_hauteurs") or {}
    codes = sorted({s[0] for _, code, _ in vigilants for s in stations.get(code, [])})
    if not codes:
        return Resultat(statut=ND, texte="hauteurs n.d.",
                        avertissements=["aucune station enregistree pour les troncons en vigilance"])
    try:
        mesures = series(codes, maintenant, reglages)
    except SourceIndisponible as err:
        return Resultat(statut=ND, texte="hauteurs n.d.", avertissements=[str(err)])
    troncons, derniere = [], None
    for niveau, code, nom in vigilants:
        lignes = []
        for station, libelle in stations.get(code, []):
            m = mesure(mesures.get(station), maintenant, reglages)
            if m and m["hauteur_m"] > reglages["hauteur_max_m"]:
                continue                 # niveau d'une retenue, exprime en altitude
            lignes.append(dict(m or {}, nom=libelle, code=station))
            if m and (derniere is None or m["heure"] > derniere):
                derniere = m["heure"]
        lignes, autres = choisir(lignes, reglages["stations_max"])
        troncons.append({"code": code, "nom": nom, "niveau": niveau, "stations": lignes, "autres": autres})
    if derniere is None:
        return Resultat(statut=ND, texte="hauteurs n.d.", avertissements=["aucune hauteur recente"])
    return Resultat(heure=derniere, detail={"troncons": troncons},
                    texte="Hub’Eau · hauteurs aux stations des tronçons en vigilance")
