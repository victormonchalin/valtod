#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Table des enseignes des stations-service (enseignes.csv).

Le fichier public du ministere n'indique pas l'enseigne des stations.
OpenStreetMap, base cartographique collaborative, associe a chaque station
son identifiant officiel prix-carburants.gouv.fr (cle ref:FR:prix-carburants)
et son enseigne (cles brand, name, operator). Ce script recupere ces
informations et ecrit, pour chaque identifiant, la famille d'enseigne :
TotalEnergies, Grande distribution, Autres reseaux petroliers,
Independants et autres.

A lancer une fois par semaine. Le releve quotidien lit
enseignes.csv sans interroger OpenStreetMap : un serveur OpenStreetMap
indisponible n'empeche jamais l'envoi du bulletin.

Donnees : (c) contributeurs OpenStreetMap, licence ODbL. L'attribution
est obligatoire dans tout message qui publie des chiffres qui en sont tires.
"""

import csv
import json
import os
import time
import urllib.parse
import urllib.request

FICHIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "enseignes.csv")
SERVEURS = ["https://overpass-api.de/api/interpreter",
            "https://overpass.private.coffee/api/interpreter"]
# La cle n'existe qu'en France : inutile de calculer une zone geographique.
REQUETE = '[out:json][timeout:900];nwr["ref:FR:prix-carburants"];out tags;'
# En dessous, la reponse est jugee incomplete et l'ancien fichier conserve.
MIN_STATIONS = 8000

TOTAL = ("total", "elan")          # TotalEnergies, Total, Total Access, Elan...
GRANDE_DISTRIBUTION = (
    "leclerc", "carrefour", "intermarch", "auchan", "super u", "hyper u",
    "u express", "station u", "systeme u", "système u", "casino", "geant",
    "géant", "cora", "netto", "lidl", "match", "spar", "colruyt")
PETROLIERS = ("esso", "avia", "shell", "dyneff", "agip", "eni")


def famille(tags):
    marque = tags.get("brand", "").strip().lower()
    texte = " ".join(tags.get(k, "") for k in ("brand", "name", "operator")).lower()
    if any(k in texte for k in TOTAL):
        return "TotalEnergies"
    if marque in ("u", "la station u") or any(k in texte for k in GRANDE_DISTRIBUTION):
        return "Grande distribution"
    if marque == "bp" or any(k in texte for k in PETROLIERS) \
            or texte.startswith("bp ") or " bp " in texte:
        return "Autres reseaux petroliers"
    return "Independants et autres"


def interroger():
    for essai in range(4):
        for url in SERVEURS:
            try:
                corps = urllib.parse.urlencode({"data": REQUETE}).encode()
                req = urllib.request.Request(url, data=corps, headers={
                    "User-Agent": "valtod-carburants/1.0"})
                with urllib.request.urlopen(req, timeout=900) as rep:
                    elements = json.load(rep)["elements"]
                print("OpenStreetMap : %s, %d objets." % (url, len(elements)))
                return elements
            except Exception as err:
                print("  %s : %s" % (url, err))
        time.sleep(60)
    return None


def main():
    elements = interroger()
    if elements is None:
        raise SystemExit("OpenStreetMap injoignable : enseignes.csv inchange.")

    table = {}
    for el in elements:
        tags = el.get("tags", {})
        if tags.get("amenity") != "fuel":
            continue
        for ref in tags.get("ref:FR:prix-carburants", "").replace(" ", "").split(";"):
            if ref and (ref not in table or (tags.get("brand") and not table[ref][1])):
                table[ref] = (famille(tags), tags.get("brand", "") or tags.get("name", ""))

    if len(table) < MIN_STATIONS:
        raise SystemExit("Seulement %d stations : enseignes.csv inchange." % len(table))

    with open(FICHIER, "w", encoding="utf-8", newline="") as fh:
        ecrivain = csv.writer(fh, delimiter=";")
        ecrivain.writerow(["id", "famille", "enseigne_osm"])
        for ref in sorted(table):
            ecrivain.writerow([ref, table[ref][0], table[ref][1]])
    familles = {}
    for f, _ in table.values():
        familles[f] = familles.get(f, 0) + 1
    print("%d stations ecrites : %s" % (len(table), familles))


if __name__ == "__main__":
    main()
