# -*- coding: utf-8 -*-
"""Carburants : prix moyens et ruptures du departement, calcules ici meme.

Depuis le 21/12/2026, ce depot ne lit plus le depot veille-carburants-
departements. Il telecharge lui-meme le flux national des prix et applique
le meme calcul que le bulletin « Veille carburant » : les fonctions de
calcul sont copiees a l'identique dans carburants_calcul.py (regle de
maintenance : toute correction d'un cote doit etre reportee de l'autre).

Le carnet departements/<numero>/historique.csv garde, pour le departement,
les chiffres de chaque envoi reel. Il sert a l'evolution sur 30 jours et au
rappel des ruptures de la veille. Il n'est complete qu'apres le depart du
courriel (enregistrer(), appele par bulletin.py), comme dans releve.py."""
import os
import threading
from datetime import datetime, timedelta

from . import carburants_calcul as calcul
from .commun import Resultat, SourceIndisponible

CARBURANTS = calcul.CARBURANTS
# carburants_calcul garde le departement dans des variables communes, comme
# releve.py : un seul calcul a la fois.
_VERROU = threading.Lock()


def fichier_historique(parametres):
    return os.path.join(parametres["dossier"], "historique.csv")


def champs_nationaux(stations_france):
    """Champs portant le type de rupture, detectes sur toute la France :
    meme regle que calculer_comparaisons() de releve.py (aucun champ si
    l'echantillon national compte moins de MIN_STATIONS_FRANCE stations
    de metropole hors Corse ; le departement sert alors de repli)."""
    france = [s for s in stations_france
              if calcul.est_metropole_hors_corse(calcul.code_departement(s))]
    if len(france) < calcul.MIN_STATIONS_FRANCE:
        return None
    return calcul.detecter_champs_rupture(stations_france)


def calculer(departement, jour):
    """Meme enchainement que main() de releve.py, pour le seul departement.

    Renvoie (table, carnet) : table = historique du departement complete des
    chiffres du jour ; carnet = lignes du jour a ajouter a historique.csv
    apres l'envoi. Leve SourceIndisponible si les donnees manquent ou sont
    jugees incompletes (le bulletin part alors avec « n.d. »)."""
    stations_france = calcul.recuperer_france()
    stations = []
    if stations_france:
        stations = [s for s in stations_france
                    if calcul.code_departement(s) == departement]
    if not stations:
        # Repli de releve.py : interrogation du seul departement.
        stations = calcul.recuperer_stations(departement)
    print("%d stations dans le departement %s." % (len(stations), departement))
    if not stations:
        raise SourceIndisponible("Aucune station renvoyee par le flux national des prix.")

    champs = champs_nationaux(stations_france) if stations_france else None
    if champs is None:
        champs = calcul.detecter_champs_rupture(stations)
    ruptures = {}
    for cle, valeurs in calcul.compter_ruptures(stations, champs).items():
        ruptures[(departement, cle)] = valeurs

    # Garde-fou de releve.py : moins de 90 % des stations du dernier releve
    # connu (7 jours au plus) = donnees incompletes, rien n'est publie.
    table = calcul.charger_historique()
    anomalie = calcul.controler_effectif(table, jour, ruptures)
    if anomalie:
        raise SourceIndisponible(anomalie + " Rubrique carburants non publiee.")

    # Moyenne du departement : celle de calculer() dans releve.py (toutes
    # les stations du departement, MIN_STATIONS au minimum).
    carnet = {}
    for cle, _ in CARBURANTS:
        moyenne, nb = calcul.prix_moyen(stations, cle, calcul.MIN_STATIONS)
        if moyenne is not None:
            carnet[(jour, departement, cle)] = (moyenne, str(nb))
    for (zone, cle), (en_rupture, distribuant) in ruptures.items():
        carnet[(jour, zone, cle + calcul.SUFFIXE_RUPTURE)] = (float(en_rupture), str(distribuant))
    table.update(carnet)
    return table, carnet


def lire(parametres, maintenant):
    departement = parametres["departement"]
    jour = maintenant.date().isoformat()
    with _VERROU:
        calcul.regler(departement, fichier_historique(parametres))
        try:
            table, carnet = calculer(departement, jour)
        except SystemExit as arret:
            # releve.py s'arrete (SystemExit) si meme le repli echoue : ici,
            # seule la rubrique carburants passe en « n.d. ».
            raise SourceIndisponible("flux national des prix : %s" % arret)
        veille = datetime.strptime(jour, "%Y-%m-%d").date() - timedelta(days=1)
        lignes = []
        for cle, libelle in CARBURANTS:
            prix = table.get((jour, departement, cle))
            rupture = table.get((jour, departement, cle + calcul.SUFFIXE_RUPTURE))
            ancien = table.get((veille.isoformat(), departement, cle + calcul.SUFFIXE_RUPTURE))
            evolution = calcul.variation(table, jour, departement, cle, 30)
            stations = int(float(rupture[1])) if rupture else None
            lignes.append({
                "libelle": libelle, "prix": prix[0] if prix else None,
                "variation": evolution[1] if evolution else None,
                "ruptures": int(round(rupture[0])) if rupture else None,
                "stations": stations,
                "taux": rupture[0] / stations * 100.0 if rupture and stations else None,
                "ruptures_veille": int(round(ancien[0])) if ancien else None})
    if all(l["prix"] is None and l["ruptures"] is None for l in lignes):
        raise SourceIndisponible("aucun chiffre calculable pour le departement")
    # heure=None : le pied de page indique « consulté à » l'heure du bulletin.
    return Resultat(detail={"lignes": lignes, "carnet": carnet})


def enregistrer(parametres, resultat):
    """Ajoute au carnet historique.csv les chiffres du jour. A n'appeler
    qu'apres le depart du courriel d'un envoi reel (jamais en essai).
    Renvoie le nombre de lignes ecrites."""
    carnet = resultat.detail.get("carnet") if resultat.ok else None
    if not carnet:
        return 0
    with _VERROU:
        calcul.regler(parametres["departement"], fichier_historique(parametres))
        table = calcul.charger_historique()
        table.update(carnet)
        calcul.enregistrer_historique(table)
    return len(carnet)
