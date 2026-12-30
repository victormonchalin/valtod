# -*- coding: utf-8 -*-
"""Radioactivite ambiante : debit de dose gamma mesure toutes les 10 min
par les balises du reseau Teleray de l'ASNR (API temps reel, libre).

« Alarme silencieuse » : rien dans le corps du bulletin en temps normal.
Sur les 24 dernieres heures, pour chaque balise du departement
(parametres.json, "teleray"), dose nette = mesure moins bruit de fond.
Deux mesures consecutives au moins a partir du seuil donnent un point
d'attention (seuils dans parametres_communs.json, bloc "teleray").

Le pied de page cite toujours la source et l'heure de lecture, ou « non
lue » : une alarme silencieuse ne doit jamais tomber en panne sans que
cela se voie."""
from datetime import timedelta

from . import commun
from .commun import ORANGE, SANS_OBJET, Resultat, SourceIndisponible

URL = "https://api.teleray.asnr.fr/wfs/collections/measures/items?irsnId=%d&limit=1000"
STATIONS = "https://api.teleray.asnr.fr/wfs/collections/stations/items?limit=5000"
INFORMATION = 0          # bleu : sujet sans echelle de couleur
ECART_MAX = timedelta(minutes=25)   # deux mesures « consecutives » : 10 min d'ecart en principe


def mesures(balise, maintenant):
    """[(date, brute, bruit de fond, validation)] des 24 dernieres heures, triees."""
    flux = commun.lire_json(URL % int(balise["id"]), delai=40)
    debut, serie = maintenant - timedelta(hours=24), []
    for f in flux.get("features", []):
        p = f.get("properties") or {}
        try:
            quand = commun.lire_date(p["measurementDate"])
            brute = float(p["doseRateRaw"])
        except (KeyError, TypeError, ValueError):
            continue
        if not debut < quand <= maintenant + timedelta(minutes=10):
            continue
        fond = p.get("bruitdefond")
        fond = float(fond) if isinstance(fond, (int, float)) and fond > 0 else balise.get("bruit_de_fond")
        if fond is None:
            continue
        serie.append((quand, brute, float(fond), str(p.get("validation") or "inconnue")))
    return sorted(serie)


def depassement(serie, seuil, consecutives):
    """Plus forte mesure d'une suite d'au moins `consecutives` mesures dont la
    dose nette atteint le seuil, ou None."""
    meilleure, suite = None, []
    for m in serie:
        if suite and m[0] - suite[-1][0] > ECART_MAX:
            suite = []
        suite = suite + [m] if m[1] - m[2] >= seuil else []
        if len(suite) >= consecutives:
            pic = max(suite, key=lambda x: x[1] - x[2])
            if meilleure is None or pic[1] - pic[2] > meilleure[1] - meilleure[2]:
                meilleure = pic
    return meilleure


def lire(parametres, maintenant):
    reglages, balises = parametres["teleray"], parametres.get("balises_teleray") or []
    if not balises:
        return Resultat(statut=SANS_OBJET, texte="ASNR, Téléray · aucune balise dans le département",
                        detail={"balises": [], "alertes": [], "lue": maintenant})
    alertes, lues, avertissements, derniere = [], [], [], None
    for balise in balises:
        try:
            serie = mesures(balise, maintenant)
            if not serie:
                raise SourceIndisponible("aucune mesure des dernieres 24 h")
            if maintenant - serie[-1][0] > timedelta(hours=reglages["mesure_max_h"]):
                raise SourceIndisponible("mesures perimees (%s)" % serie[-1][0].strftime("%d/%m %H:%M"))
        except SourceIndisponible as err:
            avertissements.append("balise %s : %s" % (balise["nom"], err))
            continue
        lues.append({"nom": balise["nom"], "mesures": len(serie), "derniere": serie[-1][0],
                     "nette_max": max(m[1] - m[2] for m in serie)})
        derniere = serie[-1][0] if derniere is None or serie[-1][0] > derniere else derniere
        for niveau, seuil in ((ORANGE, reglages["orange_nsv_h"]), (INFORMATION, reglages["information_nsv_h"])):
            pic = depassement(serie, seuil, reglages["mesures_consecutives"])
            if pic:
                alertes.append({"nom": balise["nom"], "niveau": niveau, "nette": pic[1] - pic[2],
                                "brute": pic[1], "fond": pic[2], "heure": pic[0], "validation": pic[3]})
                break
    if not lues:
        raise SourceIndisponible("; ".join(avertissements) or "aucune balise lue")
    return Resultat(heure=derniere, avertissements=avertissements,
                    texte="ASNR, Téléray · " + ", ".join(
                        "%s : dose nette maximale %d nSv/h sur 24 h" % (b["nom"], round(b["nette_max"])) for b in lues),
                    detail={"balises": lues, "alertes": alertes, "lue": maintenant})


def attention(resultat):
    """[(niveau, texte)] pour l'encadre des points d'attention."""
    if not resultat.ok:
        return []
    points = []
    for a in resultat.detail["alertes"]:
        validation = "mesure validée" if a["validation"].lower().startswith("valid") else "mesure non validée"
        debut = ("radioactivité ambiante à %s : +%d nSv/h au-dessus du bruit de fond (%d nSv/h), mesure de %s, %s"
                 % (a["nom"], round(a["nette"]), round(a["fond"]), _heure(a["heure"]), validation))
        if a["niveau"] == ORANGE:
            suite = ("rythme qui, maintenu un an, atteindrait la limite de 1 mSv/an fixée pour le public ; "
                     "analysé par l’ASNR")
        else:
            suite = "le plus souvent d’origine naturelle (pluie, radon) ; analysé par l’ASNR"
        points.append((a["niveau"], "%s — %s" % (debut, suite)))
    return points


def _heure(d):
    return "%d h" % d.hour if not d.minute else "%d h %02d" % (d.hour, d.minute)

