# -*- coding: utf-8 -*-
"""Volcans surveilles : seismes localises sous l'edifice.

Le niveau d'alerte volcanique est fixe par le prefet et publie par les
observatoires de l'IPGP dans des bulletins ecrits, sans service de donnees :
le programme ne peut pas le lire et ne l'affiche donc jamais. Il montre ce
qui est mesure chaque jour, le nombre de petits seismes sous le volcan (la
premiere chose qui change quand un volcan se reveille), et renvoie au
bulletin de l'observatoire.

Reglages : "volcans" (sources/territoires.py). Ailleurs : sans objet."""
from datetime import datetime, timedelta

from . import commun, seismes
from .commun import SANS_OBJET, Resultat


def lire(parametres, maintenant):
    volcans = parametres.get("volcans") or []
    if not volcans:
        return Resultat(statut=SANS_OBJET)
    lignes = []
    for v in volcans:
        lus = seismes.interroger("renass", maintenant - timedelta(days=7), maintenant + timedelta(minutes=5),
                                 v["latitude"], v["longitude"], v["rayon_km"] / 111.0)
        lus = [s for s in lus if s["genre"] in seismes.NATURELS]
        jour = [s for s in lus if maintenant - s["date"] <= timedelta(hours=24)]
        lignes.append({"nom": v["nom"], "jour": len(jour), "semaine": len(lus),
                       "magnitude": max((s["magnitude"] for s in jour), default=None),
                       "observatoire": v["observatoire"], "lien": v["lien"],
                       "attention": len(jour) >= v["attention"]["seismes_24h"]
                       or any(s["magnitude"] >= v["attention"]["magnitude"] for s in jour)})
    return Resultat(heure=maintenant, detail={"volcans": lignes}, texte=" ; ".join(
        "%s (%s) · %s" % (l["nom"], l["observatoire"], decrire(l)) for l in lignes))


def decrire(ligne):
    """« 12 seismes en 24 h, magnitude 0,8 au plus (92 en 7 jours) »"""
    if not ligne["jour"]:
        return "aucun séisme localisé sous le volcan en 24 h (%d en 7 jours)" % ligne["semaine"]
    return "%s localisé%s sous le volcan en 24 h, magnitude %s au plus (%d en 7 jours)" % (
        commun.pluriel(ligne["jour"], "séisme"), "s" if ligne["jour"] > 1 else "", commun.nombre(ligne["magnitude"]),
        ligne["semaine"])


def attention(resultat):
    if not resultat.ok:
        return []
    return ["%s : %s" % (l["nom"], decrire(l)) for l in resultat.detail["volcans"] if l["attention"]]


if __name__ == "__main__":
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import bulletin
    r = lire(bulletin.charger_parametres(sys.argv[1] if len(sys.argv) > 1 else "972"), datetime.now(commun.fuseau()))
    print(r.statut, r.texte, attention(r))
