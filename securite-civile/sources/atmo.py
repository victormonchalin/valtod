# -*- coding: utf-8 -*-
"""Qualite de l'air (Atmo Data, licence ODbL) : episodes de pollution et
indice ATMO. Publication quotidienne vers 14 h : a 7 h, on lit celle de la
veille, qui couvre aujourd'hui et demain."""
import json
import os
import urllib.parse
from datetime import timedelta

from . import commun
from .commun import JAUNE, ORANGE, ROUGE, VERT, Resultat, SourceIndisponible

BASE = "https://admindata.atmo-france.org/api/"
INDICE, EPISODES = "112", "114"
ETATS = {"PAS DE DEPASSEMENT": (VERT, "pas d’épisode de pollution"),
         "INFORMATION ET RECOMMANDATION": (JAUNE, "épisode de pollution : information et recommandations"),
         "ALERTE SUR PERSISTANCE": (ORANGE, "épisode de pollution : alerte sur persistance"),
         "ALERTE": (ROUGE, "épisode de pollution : alerte")}


def connexion():
    """En-tetes d'appel, avec un jeton Atmo Data du jour."""
    identifiant = os.environ.get("ATMO_IDENTIFIANT", "").strip()
    motdepasse = os.environ.get("ATMO_MOTDEPASSE", "").strip()
    if not identifiant or not motdepasse:
        raise SourceIndisponible("secrets ATMO_IDENTIFIANT et ATMO_MOTDEPASSE absents")
    jeton = commun.lire_json(
        BASE + "login", json.dumps({"username": identifiant, "password": motdepasse}).encode(),
        {"Content-Type": "application/json"})["token"]
    return {"Authorization": "Bearer " + jeton, "Accept": "application/json"}


def interroger(flux, filtres, entetes, contours=False):
    """Lignes du flux ; avec contours : objets complets (properties, geometry)."""
    adresse = "%sdata/%s/%s?withGeom=%s" % (
        BASE, flux, urllib.parse.quote(json.dumps(filtres), safe=""), "true" if contours else "false")
    objets = commun.lire_json(adresse, None, entetes, delai=60).get("features") or []
    return objets if contours else [f["properties"] for f in objets]


def episodes(lignes, jour):
    """(niveau, texte, polluants) du jour, ou None si rien n'est publie."""
    du_jour = [l for l in lignes if l["date_ech"] == jour.isoformat()]
    connus = [l for l in du_jour if l["etat"] in ETATS]
    if not connus or len(connus) != len(du_jour):
        return None
    pire = max(connus, key=lambda l: ETATS[l["etat"]][0])
    niveau, texte = ETATS[pire["etat"]]
    polluants = sorted({l["lib_pol"] for l in connus if l["etat"] == pire["etat"]}) if niveau else []
    return niveau, texte + (" (%s)" % ", ".join(polluants) if polluants else "")


def indice(lignes, jour):
    du_jour = [l for l in lignes if l["date_ech"] == jour.isoformat() and l.get("lib_qual")]
    return max(du_jour, key=lambda l: l["date_dif"])["lib_qual"].lower() if du_jour else None


def lire(parametres, maintenant):
    entetes = connexion()
    jour, demain = maintenant.date(), maintenant.date() + timedelta(days=1)
    depuis = {"date_ech": {"operator": ">=", "value": jour.isoformat()}}
    reglages, avertissements, maj = parametres["air"], [], []

    lignes_indice, lignes_episodes = [], []
    try:
        lignes_indice = interroger(INDICE, {
            "code_zone": {"operator": "=", "value": reglages["commune"]["code"]}, **depuis}, entetes)
    except SourceIndisponible as err:
        avertissements.append("indice ATMO : %s" % err)
    try:
        for zone in reglages["zones_episodes"]:
            lignes_episodes += interroger(EPISODES, {
                "code_zone": {"operator": "=", "value": zone}, **depuis}, entetes)
    except SourceIndisponible as err:
        lignes_episodes = []
        avertissements.append("episodes de pollution : %s" % err)

    etat, etat_demain = episodes(lignes_episodes, jour), episodes(lignes_episodes, demain)
    ind, ind_demain = indice(lignes_indice, jour), indice(lignes_indice, demain)
    if etat is None and ind is None:
        raise SourceIndisponible("aucune donnee Atmo pour aujourd'hui"
                                 + (" (%s)" % "; ".join(avertissements) if avertissements else ""))
    if etat is None and not avertissements:
        avertissements.append("episodes de pollution du jour absents (zones %s)"
                              % ", ".join(reglages["zones_episodes"]))
    morceaux = [etat[1] if etat else "épisodes de pollution : n.d."]
    if etat_demain and etat_demain[0] > (etat[0] if etat else 0):
        morceaux.append("demain, " + etat_demain[1])
    nom = reglages["commune"]["nom"]
    if ind:
        suite = ("" if not ind_demain else " aujourd’hui et demain" if ind_demain == ind
                 else ", %s demain" % ind_demain)
        morceaux.append("indice %s %s%s" % (nom, ind, suite))
    else:
        morceaux.append("indice %s : n.d." % nom)
    maj = [l["date_maj"] for l in lignes_indice + lignes_episodes if l.get("date_maj")]
    return Resultat(niveau=etat[0] if etat else None, texte="Atmo · " + " · ".join(morceaux),
                    heure=commun.lire_date(max(maj, key=commun.lire_date)) if maj else None,
                    detail={"etat": etat, "demain": etat_demain, "indice": ind,
                            "indice_demain": ind_demain},
                    avertissements=avertissements)
