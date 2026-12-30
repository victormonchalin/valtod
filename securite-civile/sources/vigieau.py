# -*- coding: utf-8 -*-
"""Restrictions d'eau (VigiEau) : niveau le plus eleve en vigueur dans le
departement. Correspondance des couleurs validee le 16/12/2026."""
from . import commun
from .commun import JAUNE, ORANGE, ROUGE, VERT, Resultat, SourceIndisponible

URL = "https://api.vigieau.beta.gouv.fr/api/departements"
NIVEAUX = {None: (VERT, "aucune restriction en vigueur"), "vigilance": (JAUNE, "vigilance"),
           "alerte": (ORANGE, "alerte"), "alerte_renforcee": (ORANGE, "alerte renforcée"),
           "crise": (ROUGE, "crise")}
RESSOURCES = [("niveauGraviteSupMax", "eaux superficielles"),
              ("niveauGraviteSouMax", "eaux souterraines"),
              ("niveauGraviteAepMax", "eau potable")]


def lire(parametres, maintenant):
    fiche = next((d for d in commun.lire_json(URL) if d["code"] == parametres["departement"]), None)
    if fiche is None or "niveauGraviteMax" not in fiche:
        raise SourceIndisponible("departement absent de VigiEau")
    valeur = fiche["niveauGraviteMax"]
    if valeur not in NIVEAUX:
        raise SourceIndisponible("niveau VigiEau inconnu")
    niveau, libelle = NIVEAUX[valeur]
    texte = "VigiEau · " + libelle
    if niveau:
        concernees = [nom for cle, nom in RESSOURCES if fiche.get(cle) == valeur]
        texte = "VigiEau · niveau maximal en vigueur : %s%s" % (
            libelle, " (%s)" % ", ".join(concernees) if concernees else "")
    releve = ((fiche.get("availability") or {}).get("AEP") or {}).get("asOf")
    # La date n'est donnee que lorsque des donnees sont disponibles.
    return Resultat(niveau=niveau, texte=texte, heure=commun.lire_date(releve) if niveau and releve else None,
                    detail={"libelle": libelle, "valeur": valeur})
