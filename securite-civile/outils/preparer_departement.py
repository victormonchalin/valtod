#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Prepare le dossier d'un nouveau departement, reglages compris.

    python outils/preparer_departement.py 42          un departement
    python outils/preparer_departement.py 29 73 972   plusieurs, a la suite
    (--remplacer : refait un dossier existant ; sinon, il n'est jamais touche)

Cree departements/<numero>/ avec :
- communes.csv : communes et position de leur mairie (geo.api.gouv.fr) ;
- parametres.json : tous les reglages, choisis par le programme puis A RELIRE.

Ce que le programme choisit, et comment :
- villes (temperatures) : la prefecture, la plus grande ville a plus de
  20 km, puis un village d'altitude ou, sans montagne, une troisieme ville ;
- crues : les troncons Vigicrues qui passent dans le departement, et leurs
  stations de hauteur d'eau situees dans le departement ou a ses abords ;
- radioactivite : les balises Teleray du departement encore en service ;
- air : l'indice de la prefecture et les zones Atmo du departement ;
- avalanches : les massifs de Meteo-France situes dans le departement ;
- mer : jusqu'a trois ports suivis par le modele de surcote ;
- routes : le site d'information du departement (sources/donnees/inforoutes.csv) ;
- envoi : un modele a remplir avec votre messagerie, et "en_test" : tant que
  cette mention y est, seule l'adresse de test (COURRIEL_TEST) recoit le bulletin.

Une source muette n'arrete rien : le reglage reste vide et le journal le
dit (« A COMPLETER »). Aucun courriel n'est envoye."""
import csv
import json
import math
import os
import sys
import urllib.parse
from datetime import datetime

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RACINE)
from sources import atmo, avalanches, commun, mer, meteofrance, territoires  # noqa: E402

GEO = "https://geo.api.gouv.fr"
ALTITUDES = ("https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json?lon=%s&lat=%s"
             "&resource=ign_rge_alti_wld&zonly=true&delimiter=|")
DONNEES = os.path.join(RACINE, "sources", "donnees")
# Village d'altitude : de preference a plus de 1 000 m, sinon a plus de 800 m.
ALTITUDES_VILLAGE, HABITANTS_VILLAGE = (1000, 800), 500
STATIONS = ("https://hubeau.eaufrance.fr/api/v2/hydrometrie/referentiel/stations?code_station=%s&size=500"
            "&fields=code_station,longitude_station,latitude_station")
# Part d'un massif, ou du trace d'un cours d'eau, situee dans le departement
# pour qu'il soit retenu.
PART_MASSIF, PART_TRONCON = 0.15, 0.02
# Stations de hauteur d'eau : jusqu'a 15 km d'une mairie du departement.
STATION_KM = 15
# Port retenu s'il est a moins de 6 km d'une mairie ; trois au plus, les plus
# eloignes les uns des autres, jamais a moins de 10 km.
PORT_KM, ECART_PORTS_KM, PORTS_MAX = 6, 10, 3
ENVOI = {"serveur": "smtp.exemple.fr", "port": 587, "identifiant": "veille@exemple.fr",
         "nom_affiche": "Veille sécurité civile %s", "repondre_a": None,
         "secret_motdepasse": "SMTP_MOTDEPASSE"}
A_COMPLETER = []


def lire(url):
    return json.loads(commun.http(url)[1])


def a_completer(texte):
    """Reglage que le programme n'a pas su choisir : dit a la fin du journal."""
    print("  A COMPLETER : " + texte)
    A_COMPLETER.append(texte)


def table(nom):
    """Fichier de sources/donnees : {departement: ligne}."""
    with open(os.path.join(DONNEES, nom), encoding="utf-8", newline="") as fh:
        return {l["departement"]: l for l in csv.DictReader(fh, delimiter=";")}


# ---------------------------------------------------------------- geometrie

def dans_polygone(x, y, anneau):
    dedans, j = False, len(anneau) - 1
    for i in range(len(anneau)):
        xi, yi = anneau[i][0], anneau[i][1]
        xj, yj = anneau[j][0], anneau[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            dedans = not dedans
        j = i
    return dedans


def anneaux(contour):
    """Contours exterieurs d'une forme (les enclaves sont ignorees)."""
    if contour["type"] == "Polygon":
        return [contour["coordinates"][0]]
    return [p[0] for p in contour["coordinates"]]


def formes(contours):
    """[(xmin, xmax, ymin, ymax, anneau)] : le cadre evite des calculs inutiles."""
    resultat = []
    for contour in contours:
        for anneau in anneaux(contour):
            xs, ys = [p[0] for p in anneau], [p[1] for p in anneau]
            resultat.append((min(xs), max(xs), min(ys), max(ys), anneau))
    return resultat


def formes_des_communes(communes):
    return formes([c["contour"] for c in communes if c.get("contour")])


def dans_le_departement(x, y, formes):
    return any(f[0] <= x <= f[1] and f[2] <= y <= f[3] and dans_polygone(x, y, f[4]) for f in formes)


def part_commune(formes_a, formes_b, pas=0.02):
    """Part de la surface de A situee dans B (points de grille)."""
    x0, x1 = min(f[0] for f in formes_a), max(f[1] for f in formes_a)
    y0, y1 = min(f[2] for f in formes_a), max(f[3] for f in formes_a)
    if x1 < min(f[0] for f in formes_b) or x0 > max(f[1] for f in formes_b) \
            or y1 < min(f[2] for f in formes_b) or y0 > max(f[3] for f in formes_b):
        return 0.0
    total = dedans = 0
    y = y0 + pas / 2
    while y < y1:
        x = x0 + pas / 2
        while x < x1:
            if dans_le_departement(x, y, formes_a):
                total += 1
                dedans += dans_le_departement(x, y, formes_b)
            x += pas
        y += pas
    return dedans / total if total else 0.0


# ------------------------------------------------------------------- villes

def position(commune):
    """(latitude, longitude) de la mairie, a defaut du centre."""
    lieu = (commune.get("mairie") or commune["centre"])["coordinates"]
    return round(lieu[1], 4), round(lieu[0], 4)


def altitudes(communes):
    """{code: altitude en m} (IGN) ; communes absentes si l'altitude est inconnue."""
    resultat = {}
    for debut in range(0, len(communes), 100):
        lot = communes[debut:debut + 100]
        lieux = [position(c) for c in lot]
        try:
            valeurs = lire(ALTITUDES % ("|".join(str(x) for _, x in lieux), "|".join(str(y) for y, _ in lieux)))["elevations"]
        except (commun.SourceIndisponible, KeyError, ValueError) as err:
            print("  altitudes non lues : %s" % err)
            return resultat
        resultat.update({c["code"]: v for c, v in zip(lot, valeurs) if -10 < v < 5000})
    return resultat


def ecrire_altitude(metres):
    if metres is None:
        return ""
    return "{:,} m".format(int(round(metres / 10.0)) * 10 if metres >= 15 else int(round(metres))).replace(",", " ")


def eloignee(commune, choisies, km):
    ici = position(commune)
    return all(commun.distance_km(*ici, *position(c)) >= km for c in choisies)


def choisir_villes(numero, communes, hauteurs):
    """Prefecture, autre grande ville, puis village d'altitude ou troisieme ville."""
    imposees = territoires.OUTRE_MER.get(numero, {}).get("villes")
    if imposees:            # territoire disperse : une ville par archipel
        par_nom = {c["nom"]: c for c in communes}
        return [dict(par_nom[nom], mairie={"coordinates": [longitude, latitude]})
                for nom, latitude, longitude in imposees if nom in par_nom]
    taille = {c["code"]: c.get("population") or 0 for c in communes}
    grandes = sorted(communes, key=lambda c: -taille[c["code"]])
    code = table("prefectures.csv").get(numero, {}).get("commune")
    villes = [next((c for c in communes if c["code"] == code), grandes[0])]
    villes += [c for c in grandes if eloignee(c, villes, 20)][:1]
    for altitude in ALTITUDES_VILLAGE:
        village = [c for c in grandes if hauteurs.get(c["code"], 0) >= altitude
                   and taille[c["code"]] >= HABITANTS_VILLAGE and eloignee(c, villes, 10)][:1]
        if village and not any(hauteurs.get(c["code"], 0) >= altitude for c in villes):
            return villes + village
    for km in (30, 20, 12):
        troisieme = [c for c in grandes if eloignee(c, villes, km)][:1]
        if troisieme:
            return villes + troisieme
    return villes


def autres_lieux(communes, villes, hauteurs):
    """Pour le journal : les plus grandes communes non retenues, puis les plus
    hautes (de quoi changer un lieu ; positions dans communes.csv)."""
    reste = [c for c in communes if c not in villes and c["code"] in hauteurs]
    grandes = sorted(reste, key=lambda c: -(c.get("population") or 0))[:10]
    hautes = sorted((c for c in reste if hauteurs[c["code"]] >= ALTITUDES_VILLAGE[1] and c not in grandes),
                    key=lambda c: -hauteurs[c["code"]])[:8]
    return ", ".join("%s (%s)" % (c["nom"], ecrire_altitude(hauteurs[c["code"]])) for c in grandes + hautes)


# ------------------------------------------------------------ crues, balises

def stations_des_troncons(codes):
    """{troncon: [[code station, nom]]} d'apres le referentiel Vigicrues
    (stations de hauteur d'eau rattachees a chaque troncon)."""
    resultat = {}
    for code in codes:
        try:
            fiche = lire("https://www.vigicrues.gouv.fr/services/TronEntVigiCru.json/?CdEntVigiCru=%s"
                         "&TypEntVigiCru=8" % urllib.parse.quote(code))
            entite = fiche["ListEntVigiCru"][0]
            resultat[code] = [[s["CdEntVigiCruInferieur"], s["LbEntVigiCruInferieur"]]
                              for s in entite.get("aNMoinsUn") or [] if str(s.get("TypEntVigiCruInferieur")) == "7"]
        except (commun.SourceIndisponible, KeyError, IndexError, TypeError, ValueError) as err:
            a_completer("stations du troncon %s non lues (%s)" % (code, err))
            resultat[code] = []
    return resultat


def stations_voisines(par_troncon, communes):
    """Garde les stations du departement et de ses abords : un long cours
    d'eau en compte des dizaines, parfois a 100 km. Aucune a proximite : la
    plus proche. Station inconnue de Hub'Eau, donc sans mesure : retiree.
    Hub'Eau muet : toutes sont gardees."""
    codes = [s[0] for stations in par_troncon.values() for s in stations]
    distances = {}
    try:
        for debut in range(0, len(codes), 50):
            for s in lire(STATIONS % ",".join(codes[debut:debut + 50]))["data"]:
                lieu = s["latitude_station"], s["longitude_station"]
                if None not in lieu:
                    distances[s["code_station"]] = min(commun.distance_km(*lieu, *position(c)) for c in communes)
    except (commun.SourceIndisponible, KeyError, TypeError, ValueError) as err:
        distances = {}
        a_completer("position des stations de hauteur d'eau non lue (%s) : toutes gardees" % err)
    if not distances:
        return par_troncon
    resultat = {}
    for troncon, stations in par_troncon.items():
        connues = sorted((s for s in stations if s[0] in distances), key=lambda s: distances[s[0]])
        gardees = [s[0] for s in connues if distances[s[0]] <= STATION_KM] or [s[0] for s in connues[:1]]
        resultat[troncon] = [s for s in stations if s[0] in gardees]
        print("  stations %-6s %d gardees sur %d" % (troncon, len(gardees), len(stations)))
    return resultat


def troncons_du_departement(formes):
    flux = lire("https://www.vigicrues.gouv.fr/services/1/InfoVigiCru.geojson")
    trouves = []
    for troncon in flux["features"]:
        geometrie = troncon["geometry"]
        lignes = (geometrie["coordinates"] if geometrie["type"] == "MultiLineString"
                  else [geometrie["coordinates"]])
        points = [p for ligne in lignes for p in ligne]
        dedans = sum(1 for p in points if dans_le_departement(p[0], p[1], formes))
        if dedans:
            infos = troncon["properties"]
            trouves.append((infos["CdEntCru"], infos["LbEntCru"], dedans, len(points)))
    return trouves


PETITS_MOTS = {"de", "du", "des", "la", "le", "les", "en", "sur", "sous", "au", "aux", "d", "l", "et"}
TERRITOIRES = {"martinique", "guadeloupe", "guyane", "reunion", "mayotte", "tahiti"}


def nom_de_balise(nom, communes=()):
    """« FORT-DE-FRANCE-MARTINIQUE » -> « Fort-de-France » ; « ETRETAT » ->
    « Étretat » (nom officiel de la commune, avec ses accents)."""
    mots = commun.normaliser(nom).split()
    if len(mots) > 1 and mots[-1] in TERRITOIRES:
        mots.pop()

    def ecrire(liste):
        return "-".join(m if i and m in PETITS_MOTS else m.capitalize() for i, m in enumerate(liste))
    noms = {tuple(commun.normaliser(c["nom"]).split()): c["nom"] for c in communes}
    for n in range(len(mots), 0, -1):           # « Nice stade Riviera » : Nice, puis le reste
        if tuple(mots[:n]) in noms:
            reste = mots[n:]
            return noms[tuple(mots[:n])] + (", " + ecrire(reste) if reste else "")
    suites = [v for c, v in noms.items() if list(c[:len(mots)]) == mots]
    return suites[0] if len(suites) == 1 else ecrire(mots)


def balises_du_departement(formes, communes=()):
    """Balises Teleray (ASNR) situees dans le departement, avec le bruit de
    fond de leur derniere mesure. Sans contour (Polynesie) : a moins de
    15 km d'une mairie. Une balise sans mesure depuis 24 h est a l'arret."""
    flux = lire("https://api.teleray.asnr.fr/wfs/collections/stations/items?limit=5000")
    balises = []
    for f in flux.get("features", []):
        x, y = f["geometry"]["coordinates"][:2]
        if not (dans_le_departement(x, y, formes) if formes else
                any(commun.distance_km(y, x, *position(c)) <= 15 for c in communes)):
            continue
        numero, nom = f["properties"]["irsnId"], f["properties"]["publicName"]
        fond = None
        try:
            mesures = lire("https://api.teleray.asnr.fr/wfs/collections/measures/items?irsnId=%d&limit=1000"
                           % numero).get("features", [])
            if mesures:
                fond = max(mesures, key=lambda m: m["properties"]["measurementDate"])["properties"].get("bruitdefond")
        except (commun.SourceIndisponible, KeyError, TypeError, ValueError):
            pass
        balises.append({"id": numero, "nom": nom_de_balise(nom, communes), "bruit_de_fond": fond})
    return balises


# ---------------------------------------------------------------------- air

def en_degres(x, y):
    """Longitude et latitude, meme si la carte est en metres (Web Mercator)."""
    if abs(x) <= 180 and abs(y) <= 90:
        return x, y
    return (math.degrees(x / 6378137.0),
            math.degrees(2 * math.atan(math.exp(y / 6378137.0)) - math.pi / 2))


def reglages_air(numero, region, chef_lieu, contours):
    """Zones d'episodes de pollution et commune (ou agglomeration) de l'indice."""
    defaut = {"commune": {"code": chef_lieu["code"], "nom": chef_lieu["nom"]}, "zones_episodes": [numero]}
    try:
        entetes = atmo.connexion()
    except commun.SourceIndisponible as err:
        a_completer("qualite de l'air non verifiee (%s)" % err)
        return defaut
    jour = datetime.now(commun.PARIS).date().isoformat()
    filtre_jour = {"date_ech": {"operator": "=", "value": jour}}
    zones = {}
    try:
        for f in atmo.interroger(atmo.EPISODES, {"aasqa": {"operator": "=", "value": region}, **filtre_jour},
                                 entetes, contours=True):
            zones[str(f["properties"]["code_zone"])] = (f["properties"].get("lib_zone"), f.get("geometry"))
    except commun.SourceIndisponible as err:
        print("  zones Atmo non lues : %s" % err)
    if zones and numero not in zones:
        retenues = []
        for code, (nom, contour) in sorted(zones.items()):
            if not contour or not contours:
                continue
            zone = formes([{"type": "MultiPolygon", "coordinates": [[[en_degres(p[0], p[1]) for p in a]]
                                                                    for a in anneaux(contour)]}])
            part = part_commune(contours, zone, 0.03)
            if part >= 0.05:
                print("  zone Atmo %s (%s) : %d %% du departement" % (code, nom, round(100 * part)))
                retenues.append(code)
        defaut["zones_episodes"] = retenues or [numero]
    if not zones or defaut["zones_episodes"] == [numero] and numero not in zones:
        a_completer("zones d'episodes de pollution non trouvees")
    # Indice : par commune, ou par agglomeration (Bretagne...).
    for code in (chef_lieu["code"], chef_lieu.get("codeEpci")):
        if not code:
            continue
        try:
            lignes = atmo.interroger(atmo.INDICE, {"code_zone": {"operator": "=", "value": code}, **filtre_jour}, entetes)
        except commun.SourceIndisponible as err:
            print("  indice ATMO %s non lu : %s" % (code, err))
            continue
        if lignes:
            defaut["commune"] = {"code": code, "nom": chef_lieu["nom"]}
            print("  indice ATMO : %s (%s)" % (lignes[0].get("lib_zone"), code))
            return defaut
    a_completer("indice ATMO de %s introuvable" % chef_lieu["nom"])
    return defaut


# ----------------------------------------------------------- montagne et mer

def massifs_du_departement(contours):
    """Massifs du bulletin d'avalanche dont une part suffisante est dans le departement."""
    liste = json.loads(meteofrance.http(avalanches.LISTE)[1])
    trouves = []
    for f in liste["features"]:
        part = part_commune(formes([f["geometry"]]), contours)
        if part:
            print("  massif %-3s %-28s %3d %% dans le departement%s" % (
                f["properties"]["code"], f["properties"]["title"], round(100 * part), "" if part >= PART_MASSIF else " (ecarte)"))
        if part >= PART_MASSIF:
            trouves.append({"id": f["properties"]["code"], "nom": f["properties"]["title"]})
    return sorted(trouves, key=lambda m: m["id"])


def ports_eloignes(ports):
    """Trois ports au plus, repartis sur toute la cote : les deux plus
    eloignes, puis celui qui reste le plus loin des precedents."""
    def km(p, q):
        return commun.distance_km(p["latitude"], p["longitude"], q["latitude"], q["longitude"])
    if len(ports) < 2:
        return ports
    choisis = list(max(((p, q) for i, p in enumerate(ports) for q in ports[i + 1:]), key=lambda x: km(*x)))
    if km(*choisis) < ECART_PORTS_KM:
        return choisis[:1]
    while len(choisis) < PORTS_MAX:
        suivant = max((p for p in ports if p not in choisis), key=lambda p: min(km(p, q) for q in choisis), default=None)
        if suivant is None or min(km(suivant, q) for q in choisis) < ECART_PORTS_KM:
            break
        choisis.append(suivant)
    return [p for p in ports if p in choisis]          # dans l'ordre de la cote


def reglages_mer(numero, communes, villes):
    """Points du littoral : ports du modele de surcote, ou villes outre-mer."""
    if territoires.est_outre_mer(numero):
        points = [{"nom": v["nom"], "latitude": position(v)[0], "longitude": position(v)[1]} for v in villes]
        return {"points": points, "vagues_m": 4}
    lieux = [position(c) for c in communes]
    proches = []
    for p in mer.ports():
        km = min(commun.distance_km(p["latitude"], p["longitude"], *l) for l in lieux)
        if km <= PORT_KM:
            proches.append(p)
    choisis = ports_eloignes(proches)
    if not choisis:
        return None
    print("  ports suivis : %s ; retenus : %s" % (", ".join(p["nom"] for p in proches), ", ".join(p["nom"] for p in choisis)))
    reglages = {"points": [{"nom": p["nom"], "latitude": p["latitude"], "longitude": p["longitude"], "port": p["nom"]}
                           for p in choisis]}
    # Mediterranee et Manche orientale : mers fermees, vagues moins hautes.
    if all(p["bassin"] == "mediterranee" or (p["latitude"] > 49 and p["longitude"] > -1.3) for p in choisis):
        reglages["vagues_m"] = 4
    return reglages


# ------------------------------------------------------------------- routes

def routes(numero):
    """Site d'information routiere du departement, si son adresse existe."""
    ligne = table("inforoutes.csv").get(numero)
    if not ligne:
        a_completer("site d'information routiere du departement inconnu")
        return None
    fiche = {"libelle": ligne["libelle"], "adresse": ligne["adresse"]}
    try:
        commun.http(ligne["adresse"], None, commun.NEUTRE, delai=20, essais=2)
        print("  routes : %s repond" % ligne["adresse"])
    except commun.SourceIndisponible as err:
        if "erreur 404" in str(err) or "erreur 410" in str(err):
            a_completer("le site %s n'existe plus" % ligne["adresse"])
            return None
        print("  routes : %s non verifie (%s) ; a ouvrir une fois a la main" % (ligne["adresse"], err))
    return fiche


# ------------------------------------------------------------------ dossier

def mise_en_forme(valeur, marge=""):
    """JSON lisible : ce qui est court tient sur une ligne."""
    court = json.dumps(valeur, ensure_ascii=False)
    if not isinstance(valeur, (dict, list)) or not valeur or (marge and len(marge) + len(court) <= 118):
        return court
    dedans = marge + "  "
    if isinstance(valeur, dict):
        lignes = ["%s%s: %s" % (dedans, json.dumps(c, ensure_ascii=False), mise_en_forme(v, dedans))
                  for c, v in valeur.items()]
        return "{\n%s\n%s}" % (",\n".join(lignes), marge)
    return "[\n%s\n%s]" % (",\n".join(dedans + mise_en_forme(v, dedans) for v in valeur), marge)


def lire_communes(numero):
    """(nom, code region, communes) d'un departement ou d'un territoire."""
    champs = "fields=nom,code,centre,mairie,contour,population,codeEpci,codeRegion"
    n = urllib.parse.quote(numero)
    communes = lire("%s/departements/%s/communes?%s" % (GEO, n, champs))
    nom = territoires.OUTRE_MER.get(numero, {}).get("nom")
    if not nom:
        nom = lire("%s/departements/%s" % (GEO, n))["nom"]
    if not communes:
        raise SystemExit("Aucune commune trouvee pour le departement %s." % numero)
    return nom, communes[0].get("codeRegion"), communes


def essayer(quoi, fonction, sinon):
    """Une source muette laisse le reglage vide, sans arreter la preparation."""
    try:
        return fonction()
    except (commun.SourceIndisponible, KeyError, IndexError, TypeError, ValueError) as err:
        a_completer("%s : %s %s" % (quoi, type(err).__name__, err))
        return sinon


def preparer(numero):
    """Tous les reglages d'un departement : (parametres, communes)."""
    nom, region, communes = lire_communes(numero)
    outre_mer = territoires.est_outre_mer(numero)
    absentes = territoires.OUTRE_MER.get(numero, {}).get("sans_objet", [])
    print("%s : %d communes." % (nom, len(communes)))
    contours = formes_des_communes(communes)
    assez_grandes = [c for c in communes if (c.get("population") or 0) >= HABITANTS_VILLAGE] or communes
    hauteurs = altitudes(assez_grandes)
    villes = choisir_villes(numero, communes, hauteurs)
    points = []
    for v in villes:
        latitude, longitude = position(v)
        altitude = ecrire_altitude(hauteurs.get(v["code"], altitudes([v]).get(v["code"])))
        points.append({"nom": v["nom"], "altitude": altitude, "latitude": latitude, "longitude": longitude})
        print("  ville : %s, %s, %s habitants" % (v["nom"], altitude or "altitude inconnue", v.get("population")))
    print("  autres lieux possibles : " + autres_lieux(communes, villes, hauteurs))
    # Indice UV : la prefecture et le point le plus haut (ou le deuxieme).
    haut = max(villes[1:] or villes, key=lambda v: hauteurs.get(v["code"], 0))
    uv = [villes[0]["nom"]] + ([haut["nom"]] if haut is not villes[0] else [])

    parametres = {"departement": numero, "nom": nom, "en_test": True, "temperatures": points}
    troncons = [] if outre_mer else essayer("troncons Vigicrues", lambda: troncons_du_departement(contours), [])
    for code, libelle, dedans, total in troncons:
        print("  troncon %-6s %-40s %d points sur %d dans le departement%s"
              % (code, libelle, dedans, total, "" if dedans >= PART_TRONCON * total else " (ecarte)"))
    parametres["troncons_vigicrues"] = [code for code, _, dedans, total in troncons if dedans >= PART_TRONCON * total]
    parametres["uv"] = [p["nom"] for p in points] if outre_mer else uv
    parametres["stations_hauteurs"] = stations_voisines(
        stations_des_troncons(parametres["troncons_vigicrues"]), communes)
    balises = essayer("balises Teleray", lambda: balises_du_departement(contours, communes), [])
    for b in balises:
        print("  balise Teleray %s (n° %s), %s" % (b["nom"], b["id"], "bruit de fond %s nSv/h" % b["bruit_de_fond"]
              if b["bruit_de_fond"] else "aucune mesure depuis 24 h : a l'arret, ecartee"))
    parametres["balises_teleray"] = [b for b in balises if b["bruit_de_fond"]]
    if "air" not in absentes:
        parametres["air"] = reglages_air(numero, region, villes[0], contours)
    parametres["routes_departementales"] = None if outre_mer else routes(numero)
    massifs = [] if outre_mer else essayer("massifs", lambda: massifs_du_departement(contours), [])
    if massifs:
        parametres["massifs"] = massifs
    littoral = reglages_mer(numero, communes, villes)
    if littoral:
        parametres["mer"] = littoral
    parametres["phenomenes_supplementaires"] = (
        [] if outre_mer else (["avalanches"] if massifs else []) + (["vagues_submersion"] if littoral else []))
    parametres["signature"] = ""
    parametres["envoi"] = {**ENVOI, "nom_affiche": ENVOI["nom_affiche"] % numero}
    return parametres, communes


def ecrire(parametres, communes):
    dossier = os.path.join(RACINE, "departements", parametres["departement"])
    os.makedirs(dossier, exist_ok=True)
    with open(os.path.join(dossier, "communes.csv"), "w", encoding="utf-8", newline="") as fh:
        ecrivain = csv.writer(fh, delimiter=";", lineterminator="\n")
        ecrivain.writerow(["code_insee", "commune", "latitude", "longitude"])
        for commune in sorted(communes, key=lambda c: c["code"]):
            ecrivain.writerow([commune["code"], commune["nom"], *position(commune)])
    with open(os.path.join(dossier, "parametres.json"), "w", encoding="utf-8") as fh:
        fh.write(mise_en_forme(parametres) + "\n")


def main():
    options = [a for a in sys.argv[1:] if a.startswith("--")]
    numeros = [n.upper() for a in sys.argv[1:] if not a.startswith("--") for n in a.replace(",", " ").split()]
    if not numeros or set(options) - {"--remplacer"}:
        raise SystemExit("Usage : python outils/preparer_departement.py <numero> [<numero>...] [--remplacer]")
    for numero in numeros:
        if os.path.exists(os.path.join(RACINE, "departements", numero, "parametres.json")) and "--remplacer" not in options:
            raise SystemExit("Le dossier departements/%s existe deja : rien n'est modifie." % numero)
    for numero in numeros:
        A_COMPLETER.clear()
        print("\n=== %s ===" % numero)
        try:
            parametres, communes = preparer(numero)
        except commun.SourceIndisponible as err:
            raise SystemExit("%s : rien n'est cree (%s). Panne sans doute passagere, relancer." % (numero, err))
        ecrire(parametres, communes)
        print("Dossier departements/%s cree. Relire parametres.json (voir README)." % numero)
        for texte in A_COMPLETER:
            print("::warning title=%s : a completer::%s" % (numero, " ".join(texte.split())[:300]))


if __name__ == "__main__":
    main()
