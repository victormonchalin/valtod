# -*- coding: utf-8 -*-
"""Canicule, suivi detaille : temperatures de la nuit et du jour prevues
aujourd'hui, demain et apres-demain, et leurs moyennes sur trois jours.

Ce sont ces moyennes (« indices biometeorologiques ») que Meteo-France et
Sante publique France comparent aux seuils de chaque departement. Le risque
sanitaire apparait quand la moyenne des nuits ET celle des jours atteignent
ensemble leur seuil. La decision reste celle de la vigilance officielle,
qui tient aussi compte de l'humidite, de la pollution ou de la duree.

Le calcul est refait ici avec le modele ARPEGE de Meteo-France (maille
d'environ 10 km), pour le lieu de reference du departement
(donnees/canicule.csv). C'est une estimation, a presenter comme telle.

Active du 1er juin au 15 septembre, en metropole seulement."""
import csv
import os
from datetime import datetime, time, timedelta, timezone

from . import commun, wcs
from .commun import HORS_SAISON, SANS_OBJET, Resultat, SourceIndisponible

TABLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "donnees", "canicule.csv")
NUITS, JOURS = "MINIMUM_TEMPERATURE", "MAXIMUM_TEMPERATURE"
# Heures UTC de fin des tranches de 3 h utiles (minimum au petit matin,
# maximum l'apres-midi).
FIN_NUIT, FIN_JOUR = (0, 3, 6), (12, 15, 18)


def reference(numero):
    """{jour, nuit, lieu, latitude, longitude} du departement, ou None."""
    with open(TABLE, encoding="utf-8", newline="") as fh:
        for l in csv.DictReader(fh, delimiter=";"):
            if l["departement"] == numero:
                return {"jour": int(l["jour"]), "nuit": int(l["nuit"]), "lieu": l["lieu"],
                        "latitude": float(l["latitude"]), "longitude": float(l["longitude"])}
    return None


def lire_extremes(champ, heures_utc, choisir, jours, point, maintenant):
    """(date du calcul, [temperature extreme de chaque jour])."""
    heures = [datetime.combine(j, time(h), timezone.utc) for j in jours for h in heures_utc]
    emission, releves = wcs.releves(wcs.ARPEGE_EUROPE, champ, maintenant, heures, [point], 2, age_max_h=30, tolerer=True)
    resultat = []
    for j in jours:
        valeurs = [v[0] for h, v in releves if h.date() == j]
        if not valeurs:
            raise SourceIndisponible("prevision ARPEGE incomplete pour le %s" % j.strftime("%d/%m"))
        resultat.append(choisir(valeurs))
    return emission, resultat


def composer(point, jours, nuits, maxima, emission):
    moyenne_nuit, moyenne_jour = sum(nuits) / len(nuits), sum(maxima) / len(maxima)
    # Les seuils sont des degres entiers : la moyenne est arrondie au dixieme.
    nuit_atteint = round(moyenne_nuit, 1) >= point["nuit"]
    jour_atteint = round(moyenne_jour, 1) >= point["jour"]
    return Resultat(
        heure=emission.astimezone(commun.fuseau()),
        texte="Météo-France, modèle ARPEGE, %s · moyennes sur 3 jours : nuit %s °C (repère %d), jour %s °C (repère %d)" % (
            point["lieu"], commun.nombre(moyenne_nuit), point["nuit"], commun.nombre(moyenne_jour), point["jour"]),
        detail={"lieu": point["lieu"], "jours": [{"date": d, "nuit": n, "jour": x}
                                                 for d, n, x in zip(jours, nuits, maxima)],
                "moyenne_nuit": moyenne_nuit, "moyenne_jour": moyenne_jour,
                "repere_nuit": point["nuit"], "repere_jour": point["jour"],
                "nuit_atteint": nuit_atteint, "jour_atteint": jour_atteint, "atteint": nuit_atteint and jour_atteint})


def lire(parametres, maintenant):
    point = reference(parametres["departement"])
    if point is None:
        return Resultat(statut=SANS_OBJET)
    point.update((parametres.get("canicule") or {}).get("lieu") or {})
    if not commun.en_saison(maintenant.date(), parametres["saisons"]["canicule"]):
        return Resultat(statut=HORS_SAISON, texte="Météo-France, ARPEGE · suivi détaillé du 1er juin au 15 septembre")
    jours = [maintenant.date() + timedelta(days=i) for i in range(3)]
    emission_n, nuits = lire_extremes(NUITS, FIN_NUIT, min, jours, point, maintenant)
    emission_j, maxima = lire_extremes(JOURS, FIN_JOUR, max, jours, point, maintenant)
    return composer(point, jours, nuits, maxima, min(emission_n, emission_j))


def attention(resultat):
    if not resultat.ok or not resultat.detail["atteint"]:
        return []
    d = resultat.detail
    return ["canicule : moyennes prévues sur 3 jours au-dessus des repères du département (nuits %s °C pour %d, "
            "jours %s °C pour %d)" % (commun.nombre(d["moyenne_nuit"]), d["repere_nuit"],
                                      commun.nombre(d["moyenne_jour"]), d["repere_jour"])]


if __name__ == "__main__":
    # Diagnostic : lecture hors saison comprise.
    import json
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import bulletin
    reglages = bulletin.charger_parametres(sys.argv[1] if len(sys.argv) > 1 else "63")
    reglages["saisons"]["canicule"] = ["01-01", "12-31"]
    r = lire(reglages, datetime.now(commun.fuseau()))
    print(json.dumps({"statut": r.statut, "texte": r.texte, "heure": str(r.heure), "detail": r.detail,
                      "avertissements": r.avertissements}, ensure_ascii=False, default=str, indent=1))
