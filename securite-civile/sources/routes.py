# -*- coding: utf-8 -*-
"""Evenements routiers du reseau national non concede (Bison Fute, format
DATEX II). On retient les fermetures, accidents, conditions hivernales,
obstacles durables et chantiers importants situes dans une commune du
departement (communes.csv). Les pannes, limitations de vitesse, fauchages
et chantiers courts hors chaussee sont ignores.

Les cols fermes pour tout l'hiver sont mis a part : prevus et connus de
tous, ils sont rappeles sur une ligne, sans compter comme une alerte."""
import csv
import math
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, time, timedelta

from . import commun
from .commun import PARIS, Resultat, SourceIndisponible

URL = ("http://tipi.bison-fute.gouv.fr/bison-fute-ouvert/publicationsDIR/"
       "Evenementiel-DIR/grt/RRN/content.xml")
TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"
DISTANCE_MAX_KM = 20            # ecarte les communes homonymes d'ailleurs
DUREE_CHANTIER = timedelta(days=2)
GRAVITE = {"Fermé": 0, "Accident": 1, "Hiver": 2, "Obstacle": 3, "Travaux": 4}

HIVERNALE = "fermeture hivernale"
GESTIONS = {"roadClosed": ("Fermé", "route fermée"),
            "carriagewayClosures": ("Fermé", "chaussée fermée"),
            "closedPermanentlyForTheWinter": ("Fermé", HIVERNALE),
            "contraflow": ("Travaux", "circulation basculée sur l’autre chaussée"),
            "singleAlternateLineTraffic": ("Travaux", "circulation alternée"),
            "laneClosures": ("Travaux", "voie(s) neutralisée(s)"),
            "narrowLanes": ("Travaux", "voies rétrécies")}
METEO = {"snowOnTheRoad": "neige sur la chaussée", "freshSnow": "neige fraîche",
         "deepSnow": "neige épaisse", "packedSnow": "neige tassée", "ice": "verglas",
         "icyPatches": "plaques de verglas", "blackIce": "verglas",
         "slushOnRoad": "neige fondante", "iceBuildUp": "verglas en formation",
         "freezingRain": "pluie verglaçante"}
CONDUITE = {"impossible": "circulation impossible", "hazardous": "circulation dangereuse",
            "veryHazardous": "circulation très dangereuse", "difficult": "circulation difficile",
            "winterConditions": "conditions hivernales", "passableWithCare": "circulation délicate"}
OBSTACLES = {"rockfalls": "chute de pierres", "subsidence": "affaissement de chaussée",
             "landslips": "glissement de terrain", "flooding": "chaussée inondée",
             "flashFloods": "chaussée inondée", "fallenTrees": "chute d’arbres",
             "avalanches": "avalanche", "mudSlide": "coulée de boue",
             "damagedRoadSurface": "chaussée endommagée"}


def local(element):
    return element.tag.rsplit("}", 1)[-1]


def tous(element, nom):
    return [e for e in element.iter() if local(e) == nom]


def premier(element, nom):
    for e in element.iter():
        if local(e) == nom and (e.text or "").strip():
            return e.text.strip()
    return ""


def charger_communes(chemin):
    communes = {}
    with open(chemin, encoding="utf-8-sig", newline="") as fh:
        for ligne in csv.DictReader(fh, delimiter=";"):
            communes[commun.normaliser(ligne["commune"])] = (
                ligne["commune"], float(ligne["latitude"]), float(ligne["longitude"]))
    return communes


def distance_km(a, b, c, d):
    return math.hypot((a - c) * 111.2, (b - d) * 111.2 * math.cos(math.radians(a)))


def nom_route(code):
    m = re.fullmatch(r"([AND])0*(\d+\w*)", code.strip())
    return ({"A": "A", "N": "RN ", "D": "RD "}[m.group(1)] + m.group(2)) if m else code.strip()


def lieux(enregistrement, communes):
    """(routes, communes du departement) citees par un evenement."""
    routes, noms = [], []
    for point in enregistrement.iter():
        if local(point) not in ("from", "to", "point"):
            continue
        latitude, longitude = premier(point, "latitude"), premier(point, "longitude")
        commune = route = ""
        for nom in (e for e in point if local(e) == "name"):
            genre = premier(nom, "tpegOtherPointDescriptorType")
            if genre == "townName":
                commune = premier(nom, "value")
            elif genre == "linkName":
                route = premier(nom, "value")
        connue = communes.get(commun.normaliser(commune))
        if connue and (not latitude or distance_km(
                float(latitude), float(longitude), connue[1], connue[2]) <= DISTANCE_MAX_KM):
            if connue[0] not in noms:
                noms.append(connue[0])
        if route and nom_route(route) not in routes:
            routes.append(nom_route(route))
    return routes, noms


def validite(enregistrement):
    debut, fin = premier(enregistrement, "overallStartTime"), premier(enregistrement, "overallEndTime")
    return (commun.lire_date(debut) if debut else None, commun.lire_date(fin) if fin else None)


def commentaires(enregistrement):
    resultat = []
    for c in tous(enregistrement, "generalPublicComment"):
        resultat.append((premier(c, "commentType"),
                         re.sub(r"\s+", " ", premier(c, "value")).strip()))
    return resultat


def classer(enregistrement, debut, fin, textes, maintenant):
    """(categorie, description) ou None si l'evenement n'est pas retenu."""
    genre = (enregistrement.get(TYPE) or "").rsplit(":", 1)[-1]
    hors_voie = any("hors voie" in t.lower() for _, t in textes)
    bretelle = any("bretelle" in t.lower() for _, t in textes)
    gestion = premier(enregistrement, "roadOrCarriagewayOrLaneManagementType")
    if gestion in GESTIONS:
        categorie, texte = GESTIONS[gestion]
        if categorie == "Fermé":
            return categorie, "bretelle fermée" if bretelle or hors_voie else texte
        if hors_voie or (gestion in ("laneClosures", "narrowLanes")
                         and debut and (fin or maintenant) - debut < DUREE_CHANTIER):
            return None
        return categorie, texte
    if genre == "Accident":
        return "Accident", "accident"
    if genre in ("WeatherRelatedRoadConditions", "NonWeatherRelatedRoadConditions"):
        etats = [METEO[e.text.strip()] for e in tous(enregistrement, "weatherRelatedRoadConditionType")
                 if (e.text or "").strip() in METEO]
        conduite = CONDUITE.get(premier(enregistrement, "drivingConditionType"), "")
        if genre.startswith("Weather"):
            return "Hiver", ", ".join(dict.fromkeys(etats + ([conduite] if conduite else []))) \
                or "conditions de circulation dégradées"
        return None
    if genre in ("EnvironmentalObstruction", "InfrastructureDamageObstruction"):
        cause = (premier(enregistrement, "environmentalObstructionType")
                 or premier(enregistrement, "infrastructureDamageType"))
        return "Obstacle", OBSTACLES.get(cause, "obstacle sur la chaussée")
    if genre in ("ConstructionWorks", "MaintenanceWorks"):
        if hors_voie or premier(enregistrement, "roadMaintenanceType") == "grassCuttingWork":
            return None
        restreint = premier(enregistrement, "trafficConstrictionType") == "lanesBlocked"
        important = premier(enregistrement, "roadworksScale") == "major"
        if premier(enregistrement, "trafficConstrictionType") == "carriagewayBlocked":
            return "Fermé", "chaussée fermée"
        # Sans date de fin, un chantier compte s'il dure deja depuis 2 jours.
        longue = debut is not None and (fin or maintenant) - debut >= DUREE_CHANTIER
        if important or (restreint and longue):
            return "Travaux", "chantier, voie(s) neutralisée(s)" if restreint else "chantier important"
    return None


def sens(textes, directions):
    for _, texte in textes:
        m = re.fullmatch(r"De (.+?) vers (.+)", texte)
        if m:
            return "vers %s" % m.group(2)
    return "dans les deux sens" if "bothWays" in directions else ""


def jour_fr(d):
    mois = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
            "septembre", "octobre", "novembre", "décembre"][d.month - 1]
    return "%s %s" % ("1er" if d.day == 1 else d.day, mois)


def heure_fr(d):
    return "%d h" % d.hour if not d.minute else "%d h %02d" % (d.hour, d.minute)


def periode(debut, fin, maintenant):
    if debut and debut > maintenant:
        texte = "à partir de %s" % heure_fr(debut)
        if fin and fin - debut < timedelta(hours=24):
            return "de %s à %s" % (heure_fr(debut), heure_fr(fin))
        return texte + (", jusqu’au %s" % jour_fr(fin) if fin else "")
    if fin and fin.date() > maintenant.date():
        return "jusqu’au %s" % jour_fr(fin) + (" %d" % fin.year if fin.year != maintenant.year else "")
    if fin:
        return "jusqu’à %s" % heure_fr(fin)
    if debut and debut.date() == maintenant.date():
        return "depuis %s" % heure_fr(debut)
    return "depuis le %s%s" % (jour_fr(debut), " %d" % debut.year if debut.year != maintenant.year else "") \
        if debut else ""


def nom_du_col(texte):
    """"Fermeture du col de l'Iseran pour la periode hivernale." : "col de l'Iseran"."""
    m = re.match(r"fermeture (?:hivernale )?(?:du |de la |de l['’]|des )(.{3,50}?)(?: pour | en raison |[.,(…]|$)",
                 texte, re.IGNORECASE)
    return m.group(1).strip() if m else ""


def lire(parametres, maintenant):
    communes = charger_communes(os.path.join(parametres["dossier"], "communes.csv"))
    try:
        racine = ET.fromstring(commun.http(URL, delai=90)[1])
    except ET.ParseError:
        raise SourceIndisponible("flux Bison Fute illisible")
    publication = premier(racine, "publicationTime")
    if not publication:
        raise SourceIndisponible("flux Bison Fute sans date")
    heure = commun.lire_date(publication)
    if maintenant - heure > timedelta(hours=6):
        raise SourceIndisponible("flux Bison Fute perime (%s)" % heure.strftime("%d/%m %H:%M"))
    situations = tous(racine, "situation")
    if not situations:
        raise SourceIndisponible("flux Bison Fute vide")
    # Le bulletin couvre la journee et la nuit qui suit.
    limite = datetime.combine(maintenant.date() + timedelta(days=1), time(7), PARIS)
    evenements = []
    for situation in situations:
        candidats = []
        for e in (x for x in situation if local(x) == "situationRecord"):
            if premier(e, "validityStatus") == "suspended":
                continue
            debut, fin = validite(e)
            if (debut and debut >= limite) or (fin and fin <= maintenant):
                continue
            routes, noms = lieux(e, communes)
            if not noms:
                continue
            textes = commentaires(e)
            classement = classer(e, debut, fin, textes, maintenant)
            if not classement:
                continue
            candidats.append({"categorie": classement[0], "description": classement[1],
                              "routes": routes, "communes": noms, "debut": debut, "fin": fin,
                              "sens": sens(textes, [d.text for d in tous(e, "tpegDirection")]),
                              "libres": [t for g, t in textes if g == "description"
                                         and "mesure est obligatoire" not in t.lower()]})
        if not candidats:
            continue
        # Une situation = une ligne : l'evenement le plus grave l'emporte.
        candidats.sort(key=lambda c: GRAVITE[c["categorie"]])
        retenu = candidats[0]
        for autre in candidats[1:]:
            if autre["categorie"] == "Accident" and "accident" not in retenu["description"]:
                retenu["description"] += " (accident)"
        retenu["periode"] = periode(retenu["debut"], retenu["fin"], maintenant)
        libre = next((t for c in candidats for t in c["libres"] if 5 < len(t)), "")
        if len(libre) > 160:
            libre = libre[:160].rsplit(" ", 1)[0] + "…"
        retenu["precision"] = libre
        evenements.append(retenu)

    # Deux enregistrements identiques (un par sens) ne font qu'une ligne.
    uniques = {}
    for e in evenements:
        cle = (tuple(e["routes"]), tuple(sorted(e["communes"])), e["categorie"], e["description"], e["periode"])
        if cle in uniques and uniques[cle]["sens"] != e["sens"]:
            uniques[cle]["sens"] = "dans les deux sens"
        uniques.setdefault(cle, e)
    evenements = sorted(uniques.values(), key=lambda e: (GRAVITE[e["categorie"]], e["routes"]))
    for e in evenements:
        lieu = " et ".join(e["communes"][:2])
        e["lieu"] = ("entre %s" % lieu if len(e["communes"]) > 1 else "à %s" % lieu)
    cols = [e for e in evenements if e["description"] == HIVERNALE]
    return Resultat(heure=heure, detail={
        "evenements": [e for e in evenements if e not in cols],
        "cols_fermes": ["%s (%s)" % (" / ".join(e["routes"]) or "route", nom_du_col(e["precision"]) or e["lieu"])
                        for e in cols]})
