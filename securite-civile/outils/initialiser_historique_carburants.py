#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Remplissage retroactif du carnet carburants (departements/<numero>/historique.csv).

A lancer UNE SEULE FOIS par departement, a son arrivee. Le script telecharge les
archives quotidiennes officielles (30 jours glissants disponibles) et calcule,
pour chaque journee passee, la moyenne du departement avec le meme calcul que
le bulletin du matin. Sans ce remplissage, l'evolution sur 30 jours reste
« n.d. » pendant un mois.

Copie de initialiser_historique.py (dossier carburants,
commit 9922a52), reduite au seul departement : les zones infra-
departementales, la region et la France ne servent pas ici.

DATE DES LIGNES. L'archive du jour J decrit les prix en fin de journee :
elle correspond a ce que le releve de 7 h aurait lu le LENDEMAIN matin.
Elle est donc enregistree a la date J+1. La date du jour n'est jamais
remplie : elle est reservee au bulletin du matin.

Les valeurs deja presentes dans historique.csv ne sont jamais ecrasees.
Les ruptures ne sont pas reconstituees (trop volatiles pour une archive de
fin de journee).

Usage :
    python outils/initialiser_historique_carburants.py 42          # 7 jours
    python outils/initialiser_historique_carburants.py 42 30       # 30 jours (maximum)

Source : https://www.prix-carburants.gouv.fr/rubrique/opendata/
Licence Ouverte 2.0
"""

import csv
import io
import os
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RACINE)
from sources import carburants_calcul as calcul  # noqa: E402
from sources.commun import PARIS  # noqa: E402

DOSSIER_DEPARTEMENTS = os.path.join(RACINE, "departements")

ARCHIVE = "https://donnees.roulez-eco.fr/opendata/jour/%s"

# L'archive du jour J (fin de journee) vaut pour le releve du matin J+1.
DECALAGE_ARCHIVE = timedelta(days=1)

# Correspondance entre les libelles du fichier XML et les cles du programme
NOMS_XML = {
    "gazole": "gazole",
    "sp95": "sp95",
    "sp98": "sp98",
    "e10": "e10",
    "e85": "e85",
    "gplc": "gplc",
}


def telecharger(jour):
    """Telecharge l'archive d'une journee et renvoie le XML brut, ou None."""
    url = ARCHIVE % jour.strftime("%Y%m%d")
    requete = urllib.request.Request(
        url, headers={"User-Agent": "releve-carburants/2.0"}
    )
    try:
        with urllib.request.urlopen(requete, timeout=120) as reponse:
            brut = reponse.read()
    except urllib.error.HTTPError as err:
        print("  %s : archive indisponible (code %s)" % (jour, err.code))
        return None
    except urllib.error.URLError as err:
        print("  %s : telechargement impossible (%s)" % (jour, err.reason))
        return None

    try:
        with zipfile.ZipFile(io.BytesIO(brut)) as archive:
            interieur = archive.namelist()[0]
            return archive.read(interieur)
    except (zipfile.BadZipFile, IndexError):
        print("  %s : archive illisible" % jour)
        return None


def lire_prix(valeur):
    """Normalise un prix.

    Le format du fichier a change au fil des annees : certains millesimes
    expriment les prix en euros (1.859), d'autres en milliemes (1859).
    On tranche sur l'ordre de grandeur plutot que sur la date.
    """
    try:
        prix = float(str(valeur).replace(",", "."))
    except (TypeError, ValueError):
        return None
    if prix > 10:
        prix = prix / 1000.0
    return prix


def lire_maj(valeur):
    if not valeur:
        return None
    texte = str(valeur).strip().replace("T", " ")
    for motif in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(texte[:19], motif).date()
        except ValueError:
            continue
    return None


def extraire_stations(xml_brut, jour, par_insee, par_nom):
    """Transforme le XML en stations au format attendu par
    calcul.prix_moyen(). `jour` est la date reelle de l'archive, pas celle
    de la ligne d'historique : la fraicheur des prix en depend.
    Renvoie (stations du departement, stations de toute la France) :
    l'archive couvre tout le territoire."""
    racine = ET.fromstring(xml_brut)
    limite = jour - timedelta(days=calcul.FRAICHEUR_MAX_JOURS)

    departement, france = [], []
    for pdv in racine.iter("pdv"):
        code_postal = (pdv.get("cp") or "").strip()

        ville_noeud = pdv.find("ville")
        ville = ville_noeud.text if ville_noeud is not None else ""

        # Le departement est deduit du code postal : calcul.code_departement
        # s'en charge quand le champ code_departement est absent.
        station = {"ville": ville, "cp": code_postal}
        for prix_noeud in pdv.iter("prix"):
            nom = (prix_noeud.get("nom") or "").strip().lower()
            cle = NOMS_XML.get(nom)
            if not cle:
                continue

            prix = lire_prix(prix_noeud.get("valeur"))
            if prix is None:
                continue

            maj = lire_maj(prix_noeud.get("maj"))
            if maj is not None and maj < limite:
                continue      # prix perime a la date consideree

            # maj laisse a None : la fraicheur vient d'etre verifiee
            # par rapport au jour de l'archive, pas par rapport a aujourd'hui.
            station[cle + "_prix"] = prix
            station[cle + "_maj"] = None

        if len(station) <= 2:
            continue
        france.append(station)
        # Code postal du departement ET commune connue : quelques communes
        # voisines ont un code postal commencant par le meme numero.
        if (code_postal.startswith(calcul.DEPARTEMENT)
                and calcul.normaliser(ville) in par_nom):
            departement.append(station)

    return departement, france


def charger_communes(fichier):
    """Communes du departement, par nom normalise (comme charger_communes()
    de releve.py ; ici, communes.csv n'a que code_insee et commune)."""
    with open(fichier, encoding="utf-8-sig", newline="") as fh:
        return {calcul.normaliser(l["commune"]): True
                for l in csv.DictReader(fh, delimiter=";")}


def main(arguments=None):
    arguments = sys.argv[1:] if arguments is None else arguments
    if not arguments:
        raise SystemExit("Usage : python outils/initialiser_historique_carburants.py "
                         "<departement> [jours]")
    numero = arguments[0].strip()
    dossier = os.path.join(DOSSIER_DEPARTEMENTS, numero)
    if not os.path.isfile(os.path.join(dossier, "parametres.json")):
        raise SystemExit("Departement %s inconnu : lancer d'abord « Ajouter un departement »." % numero)
    jours = 7
    if len(arguments) > 1:
        try:
            jours = max(1, min(30, int(arguments[1])))
        except ValueError:
            raise SystemExit("Argument invalide : indiquer un nombre de jours.")

    calcul.regler(numero, os.path.join(dossier, "historique.csv"))
    par_nom = charger_communes(os.path.join(dossier, "communes.csv"))
    table = calcul.charger_historique()
    print("%d communes chargees, %d lignes deja en historique.\n" % (len(par_nom), len(table)))

    aujourdhui = datetime.now(PARIS).date()
    ajoutees = 0

    # Dates a remplir : de J-jours a J-1, jamais la date du jour (recul 0),
    # reservee au bulletin du matin. Chacune est lue dans l'archive de la
    # veille. Si la plus ancienne n'est plus en ligne, elle est ignoree.
    for recul in range(jours, 0, -1):
        date_releve = aujourdhui - timedelta(days=recul)
        jour_archive = date_releve - DECALAGE_ARCHIVE
        etiquette = date_releve.isoformat()

        if all((etiquette, numero, cle) in table for cle, _ in calcul.CARBURANTS):
            print("  %s : deja complet, ignore" % etiquette)
            continue

        xml_brut = telecharger(jour_archive)
        if xml_brut is None:
            continue

        stations, _ = extraire_stations(xml_brut, jour_archive, {}, par_nom)
        if not stations:
            print("  %s : aucune station du departement trouvee" % etiquette)
            continue

        # Moyenne du departement, comme calculer() de releve.py.
        for cle, _ in calcul.CARBURANTS:
            prix, nb = calcul.prix_moyen(stations, cle, calcul.MIN_STATIONS)
            if prix is None:
                continue
            # setdefault : on complete sans jamais ecraser une valeur deja
            # calculee par le bulletin du matin, qui fait foi.
            if table.setdefault((etiquette, numero, cle), (prix, str(nb))) == (prix, str(nb)):
                ajoutees += 1

        gazole = table.get((etiquette, numero, "gazole"))
        print("  %s : %d stations, gazole departement %s"
              % (etiquette, len(stations), ("%.3f" % gazole[0]).replace(".", ",") if gazole else "n.d."))

    if ajoutees:
        calcul.enregistrer_historique(table)
        print("\n%d lignes ajoutees a historique.csv." % ajoutees)
    else:
        print("\nAucune ligne ajoutee.")


if __name__ == "__main__":
    main()
