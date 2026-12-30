# -*- coding: utf-8 -*-
"""Connexion au portail API de Meteo-France (vigilance, AROME, forets).

Le secret METEOFRANCE_APPLICATION_ID sert a demander un jeton valable une
heure. Un seul jeton est demande par execution.

Meteo-France n'accepte qu'un jeton a la fois : en demander un nouveau annule
le precedent (panne du 28/12/2026, reproduite le meme jour : les bulletins 63
et 42 tournaient ensemble). Une erreur 401 fait donc demander un autre jeton,
puis refaire l'appel."""
import os
import re
import threading
import time

from . import commun

API = "https://public-api.meteofrance.fr/public/"
_verrou = threading.Lock()
_jeton = None
RENOUVELLEMENTS = 3              # par appel, si le jeton est refuse (401)


def entetes():
    global _jeton
    with _verrou:
        if _jeton is None:
            identifiant = os.environ.get("METEOFRANCE_APPLICATION_ID", "").strip()
            identifiant = re.sub(r'^Basic\s+|"', "", identifiant)
            if not identifiant:
                raise commun.SourceIndisponible("secret METEOFRANCE_APPLICATION_ID absent")
            reponse = commun.lire_json(
                "https://portail-api.meteofrance.fr/token",
                b"grant_type=client_credentials",
                {"Authorization": "Basic " + identifiant,
                 "Content-Type": "application/x-www-form-urlencoded"})
            _jeton = reponse["access_token"]
        return {"Authorization": "Bearer " + _jeton, "Accept": "*/*"}


def http(url, delai=40, essais=3, acceptes=()):
    """commun.http avec le jeton Meteo-France, renouvele s'il est refuse."""
    global _jeton
    for tour in range(RENOUVELLEMENTS + 1):
        utilises = entetes()
        code, contenu = commun.http(url, None, utilises, delai=delai, essais=essais,
                                    acceptes=tuple(acceptes) + (401,))
        if code != 401:
            return code, contenu
        with _verrou:
            # Une autre rubrique l'a peut-etre deja renouvele entre-temps.
            if _jeton and utilises["Authorization"] == "Bearer " + _jeton:
                _jeton = None
        if tour:
            time.sleep(2 * tour)
    raise commun.SourceIndisponible("jeton Meteo-France refuse (erreur 401) malgre %d renouvellements"
                                    % RENOUVELLEMENTS)
