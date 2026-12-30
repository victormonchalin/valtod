# -*- coding: utf-8 -*-
"""Tension sur le reseau de gaz : signal Ecogaz (GRTgaz, Terega), jeu
« signal-ecogaz » d'Open Data Reseaux Energies (ODRE), libre. Signal
national sur 5 jours, mis a jour une fois par jour vers 11 h :
1 vert, 2 jaune, 3 orange, 4 rouge.

« Alarme silencieuse » : rien dans le corps du bulletin tant que le signal
du jour et celui du lendemain sont verts. Le pied de page cite toujours la
source et l'heure de lecture, ou « non lu »."""
from datetime import date, timedelta

from . import commun
from .commun import Resultat, SourceIndisponible

URL = ("https://odre.opendatasoft.com/api/explore/v2.1/catalog/datasets/signal-ecogaz/records"
       "?limit=10&order_by=gas_day%20desc")
# Textes du producteur (description du jeu « Donnees du signal Ecogaz »).
TEXTES = {0: "notre consommation est raisonnable",
          1: "notre consommation est élevée, une modération de la consommation est bienvenue",
          2: "le réseau de gaz est dans une situation tendue",
          3: "le réseau de gaz est dans une situation très tendue, des ordres de délestage pourraient être "
             "envoyés très prochainement aux acteurs concernés"}
COULEURS = ["vert", "jaune", "orange", "rouge"]


def lire(parametres, maintenant):
    enregistrements = commun.lire_json(URL, delai=30).get("results")
    if not isinstance(enregistrements, list):
        raise SourceIndisponible("reponse inattendue d'ODRE (signal Ecogaz)")
    par_jour = {}
    for e in enregistrements:
        try:
            jour, indice = date.fromisoformat(str(e["gas_day"])[:10]), int(e["indice_de_couleur"])
        except (KeyError, TypeError, ValueError):
            continue
        if 1 <= indice <= 4:
            par_jour[jour] = indice - 1
    if maintenant.date() not in par_jour:
        raise SourceIndisponible("signal Ecogaz du jour absent")
    niveau, demain = par_jour[maintenant.date()], par_jour.get(maintenant.date() + timedelta(days=1))
    texte = "Ecogaz · %s : %s" % (COULEURS[niveau], TEXTES[niveau])
    if demain is not None:
        texte += " · demain : %s" % COULEURS[demain]
    return Resultat(niveau=niveau, texte=texte, detail={"demain": demain, "lu": maintenant})


def attention(resultat):
    """[(niveau, texte)] si le signal du jour ou du lendemain n'est pas vert."""
    if not resultat.ok:
        return []
    niveau, demain = resultat.niveau, resultat.detail.get("demain")
    if not niveau and not demain:
        return []
    if niveau:
        texte = "gaz : signal Ecogaz %s aujourd’hui, %s" % (COULEURS[niveau], TEXTES[niveau])
        if demain is not None and demain != niveau:
            texte += " ; demain : %s" % COULEURS[demain]
    else:
        texte = "gaz : signal Ecogaz %s demain, %s" % (COULEURS[demain], TEXTES[demain])
    return [(max(niveau, demain or 0), texte)]
