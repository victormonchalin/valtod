# -*- coding: utf-8 -*-
"""Tension sur le reseau electrique (RTE, API Ecowatt v5). Signal
national : 1 pas d'alerte, 2 tendu, 3 tres tendu.

RTE refuse les lectures rapprochees (erreur 429 pendant environ un quart
d'heure). Le signal est donc lu une seule fois par execution GitHub, par
la tache « liste », puis transmis a tous les departements dans la variable
ECOWATT_SIGNAUX (donnee publique, sans secret) :

    python -m sources.ecowatt       ecrit les signaux sur une ligne"""
import base64
import json
import os
from datetime import timedelta

from . import commun
from .commun import ORANGE, ROUGE, VERT, Resultat, SourceIndisponible

BASE = "https://digital.iservices.rte-france.com/"
NIVEAUX = {1: VERT, 2: ORANGE, 3: ROUGE}
TEXTES = {VERT: "pas de tension sur le réseau", ORANGE: "réseau tendu",
          ROUGE: "réseau très tendu, coupures possibles"}


def telecharger():
    client = os.environ.get("RTE_ID_CLIENT", "").strip()
    secret = os.environ.get("RTE_ID_SECRET", "").strip()
    if not client or not secret:
        raise SourceIndisponible("secrets RTE_ID_CLIENT et RTE_ID_SECRET absents")
    identifiants = base64.b64encode(("%s:%s" % (client, secret)).encode()).decode()
    jeton = commun.lire_json(BASE + "token/oauth/", b"", {
        "Authorization": "Basic " + identifiants,
        "Content-Type": "application/x-www-form-urlencoded"})["access_token"]
    return commun.lire_json(BASE + "open_api/ecowatt/v5/signals", None,
                            {"Authorization": "Bearer " + jeton}, essais=1)["signals"]


def lire(parametres, maintenant):
    transmis = os.environ.get("ECOWATT_SIGNAUX", "").strip()
    signaux = json.loads(transmis) if transmis else telecharger()
    par_jour = {commun.lire_date(s["jour"]).date(): s for s in signaux}
    signal = par_jour.get(maintenant.date())
    if not signal or signal.get("dvalue") not in NIVEAUX:
        raise SourceIndisponible("signal Ecowatt du jour absent")
    niveau = NIVEAUX[signal["dvalue"]]
    texte = "RTE Ecowatt · " + TEXTES[niveau]
    if niveau:
        heures = [v["pas"] for v in signal.get("values", []) if v.get("hvalue") == signal["dvalue"]]
        if heures:
            texte += " (%d h - %d h)" % (min(heures), max(heures) + 1)
    demain = par_jour.get(maintenant.date() + timedelta(days=1))
    niveau_demain = NIVEAUX.get((demain or {}).get("dvalue"))
    if niveau_demain:
        texte += " · demain : " + TEXTES[niveau_demain]
    return Resultat(niveau=niveau, texte=texte, heure=commun.lire_date(signal["GenerationFichier"]),
                    detail={"demain": niveau_demain})


if __name__ == "__main__":
    print(json.dumps(telecharger(), ensure_ascii=True, separators=(",", ":")))
