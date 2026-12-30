# -*- coding: utf-8 -*-
"""Antennes mobiles indisponibles (Arcep, jeu « Sites indisponibles »).
Un fichier par jour, publie vers 11 h : a 7 h, le dernier est celui de la
veille. On le compare au fichier precedent."""
from collections import Counter
from datetime import datetime, timedelta

from . import commun
from .commun import Resultat, SourceIndisponible

LISTE = ("https://www.data.gouv.fr/api/2/datasets/5f7c7fae9cd6c79b58da3e20/resources/"
         "?page=1&page_size=10&type=main")
OPERATEURS = ["Orange", "SFR", "Bouygues Telecom", "Free"]


def hors_service(site, service):
    """Vrai si la voix (ou les donnees) est annoncee hors service."""
    if site.get(service):
        return site[service] == "HS"
    details = [v for k, v in site.items() if k.startswith(service) and k != service and v]
    return bool(details) and all(v == "HS" for v in details)


def lire_fichier(adresse, departement):
    sites = commun.lire_json(adresse, delai=60)["features"]
    if len(sites) < 100:
        raise SourceIndisponible("fichier Arcep incomplet (%d sites en France)" % len(sites))
    # Le numero de departement est complete par un espace (« 63 »).
    return [s["properties"] for s in sites
            if str(s["properties"].get("departement") or "").strip() == departement]


def lire(parametres, maintenant):
    fichiers = {}
    for ressource in commun.lire_json(LISTE)["data"]:
        try:
            jour = datetime.strptime(ressource["title"][:10], "%Y-%m-%d").date()
        except ValueError:
            continue
        fichiers[jour] = ressource["url"]
    jours = sorted((j for j in fichiers if j <= maintenant.date()), reverse=True)
    if not jours or maintenant.date() - jours[0] > timedelta(days=2):
        raise SourceIndisponible("aucun fichier Arcep de moins de deux jours")
    dernier = jours[0]
    sites = lire_fichier(fichiers[dernier], parametres["departement"])
    resultat = Resultat(heure=datetime.combine(dernier, datetime.min.time(), commun.PARIS).replace(hour=11))
    avant, veille = None, dernier - timedelta(days=1)
    if veille in fichiers:
        try:
            avant = lire_fichier(fichiers[veille], parametres["departement"])
        except SourceIndisponible as err:
            resultat.avertissements.append("comparaison avec la veille impossible : %s" % err)
    else:
        resultat.avertissements.append("fichier Arcep du %s absent" % veille)

    def par_operateur(liste):
        return Counter(s["operateur"] for s in liste)
    compte, ancien = par_operateur(sites), par_operateur(avant or [])
    noms = OPERATEURS + sorted((set(compte) | set(ancien)) - set(OPERATEURS))
    resultat.detail = {
        "date": dernier, "total": len(sites), "avant": None if avant is None else len(avant),
        "operateurs": [(n, compte[n], None if avant is None else ancien[n]) for n in noms],
        "voix": sum(hors_service(s, "voix") for s in sites),
        "data": sum(hors_service(s, "data") for s in sites),
        "incidents": sum(s.get("raison") == "INT" for s in sites),
        "maintenance": sum(s.get("raison") == "MAINT" for s in sites),
        "communes": Counter(s["commune"] for s in sites if s.get("commune")).most_common(5)
        if len(sites) >= parametres["seuils"]["antennes_communes"] else []}
    return resultat
