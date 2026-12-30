# -*- coding: utf-8 -*-
"""Surveillance sanitaire hebdomadaire (Sante publique France, Odisse) :
part des passages aux urgences et des actes SOS Medecins, en %. Mise a
jour le mercredi, entre 12 h et 15 h. Les taux d'un departement ne
s'additionnent pas avec ceux d'un autre."""
import urllib.parse
from datetime import date, timedelta

from . import commun
from .commun import Resultat, SourceIndisponible

URL = ("https://odisse.santepubliquefrance.fr/api/explore/v2.1/catalog/datasets/"
       "%s-passages-aux-urgences-et-actes-sos-medecins-departement/records?limit=10&order_by=%s&where=%s")
# jeu, suffixe des colonnes, libelle, classe d'age, precision
INDICATEURS = [
    ("grippe", "grippe", "Grippe et syndrome grippal", "Tous âges", "tous âges"),
    ("infections-respiratoires-aigues-ira", "ira", "Infections respiratoires aiguës", "Tous âges", "tous âges"),
    ("bronchiolite", "bronchio", "Bronchiolite", "0 an", "moins de 1 an · faibles effectifs"),
    ("gastro-enterite-aigue", "gastro", "Gastro-entérite aiguë", "Tous âges", "tous âges"),
]
STABLE_RELATIF, STABLE_POINTS = 0.10, 0.05
ANCIENNETE_MAX = timedelta(days=28)


def tendance(actuel, ancien):
    """1 hausse, -1 baisse, 0 stable (moins de 10 % d'ecart, ou moins de
    0,05 point), None si la comparaison est impossible."""
    if actuel is None or ancien is None:
        return None
    ecart = actuel - ancien
    if abs(ecart) < STABLE_POINTS or (ancien and abs(ecart) / ancien < STABLE_RELATIF):
        return 0
    return 1 if ecart > 0 else -1


def lire_indicateur(departement, jeu, suffixe, age):
    """{lundi de la semaine: (urgences %, sos %)}"""
    filtre = 'dep="%s" and sursaud_cl_age_gene="%s"' % (departement, age)
    reponse = commun.lire_json(URL % (jeu, urllib.parse.quote("date_complet desc"),
                                      urllib.parse.quote(filtre)))
    semaines = {}
    for ligne in reponse.get("results", []):
        valeurs = [ligne.get("taux_%s_%s_%s" % (genre, suffixe, lieu))
                   for genre, lieu in (("passages", "sau"), ("actes", "sos"))]
        semaines[date.fromisoformat(ligne["date_complet"][:10])] = tuple(
            None if v is None else float(v) / 1000.0 for v in valeurs)
    return semaines


def lire(parametres, maintenant):
    resultat, series = Resultat(), []
    for jeu, suffixe, libelle, age, precision in INDICATEURS:
        try:
            semaines = lire_indicateur(parametres["departement"], jeu, suffixe, age)
        except SourceIndisponible as err:
            semaines = {}
            resultat.avertissements.append("%s : %s" % (libelle, err))
        series.append((libelle, precision, semaines))
    lundis = [max(s) for _, _, s in series if s]
    if not lundis:
        raise SourceIndisponible("aucune donnee Odisse pour le departement")
    lundi = max(lundis)
    if maintenant.date() - lundi > ANCIENNETE_MAX:
        raise SourceIndisponible("donnees Odisse trop anciennes (semaine du %s)" % lundi)
    lignes = []
    for libelle, precision, semaines in series:
        actuel = semaines.get(lundi)
        ancien = semaines.get(lundi - timedelta(days=7), (None, None))
        if actuel is None and semaines:
            resultat.avertissements.append("%s : semaine du %s absente" % (libelle, lundi))
        actuel = actuel or (None, None)
        lignes.append({"libelle": libelle, "precision": precision,
                       "urgences": actuel[0], "urgences_avant": ancien[0],
                       "sos": actuel[1], "sos_avant": ancien[1],
                       "tendance_urgences": tendance(actuel[0], ancien[0]),
                       "tendance_sos": tendance(actuel[1], ancien[1])})
    resultat.detail = {"lundi": lundi, "dimanche": lundi + timedelta(days=6),
                       "semaine": lundi.isocalendar()[1], "lignes": lignes,
                       "sos": any(l["sos"] is not None for l in lignes)}
    return resultat
