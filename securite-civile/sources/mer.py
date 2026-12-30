# -*- coding: utf-8 -*-
"""Mer et littoral : vagues, surcote et rafales prevues dans les 24 heures.

- vagues : modele MFWAM de Meteo-France, hauteur significative (moyenne du
  tiers des vagues les plus hautes), toutes les 3 heures, au plus haut dans
  un rayon de quelques kilometres au large de chaque point ;
- surcote : ecart de niveau de la mer du au vent et a la pression, en plus
  de la maree (modele HYCOM2D de Meteo-France, toutes les 10 minutes, par
  port ; metropole seulement) ;
- rafales : modele AROME, toutes les heures.

Les horaires et coefficients de maree appartiennent au SHOM et sont payants
pour un usage automatique : le bulletin renvoie a maree.shom.fr.

Les vagues sont lues sur l'espace public de Meteo-France, sans jeton. Chaque
fichier contient 18 grandeurs (5 Mo pour la France, 93 Mo pour le globe) :
seul le morceau utile est telecharge.

Points : parametres.json, "mer.points" ([{nom, latitude, longitude}], avec au
besoin "port" pour la surcote et "rayon_km" pour les vagues). Sans point :
rubrique sans objet."""
import csv
import os
import struct
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from . import commun, grib2, meteofrance, territoires, wcs
from .commun import SANS_OBJET, Resultat, SourceIndisponible

HEURES = 24
PAS_VAGUES = 3
# (grille, rayon de recherche au large, en km) : 0,025 degre en France, 0,1 ailleurs.
GRILLE_FRANCE, GRILLE_GLOBE = ("0025", 15), ("01", 25)
VAGUES = ("https://meteofrance-pnt.s3.rbx.io.cloud.ovh.net/pnt/{reseau}/vague-surcote/MFWAM/{grille}/SP1/"
          "vague-surcote-MFWAM__{grille}__SP1__{echeance:03d}H__{reseau}.grib2")
# Oceanographie (discipline 10), categorie « vagues » (0) : numeros OMM.
DIRECTION, PERIODE, HAUTEUR = (10, 0, 14), (10, 0, 34), (10, 0, 3)
SURCOTES = ("https://public-api.meteofrance.fr/previnum/DPPaquetWAVESMODELS/v1/models/HYCOM2D-{modele}/grids/0.04/"
            "packages/SP1/productH{modele}?referencetime={reseau}&time=000H999H&format=txt")
# Facade : modeles, du plus fin (AROME, 51 h) au plus long (ARPEGE, 102 h).
MODELES = {"atlantique": ("WARO", "WARP"), "mediterranee": ("MARO", "MARP")}
PORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "donnees", "ports_surcote.csv")
PORT_MAX_KM = 40


def reseaux(maintenant, age_max_h=30):
    """Heures de calcul possibles (0, 6, 12, 18 h UTC), de la plus recente."""
    utc = maintenant.astimezone(timezone.utc)
    r = utc.replace(hour=utc.hour // 6 * 6, minute=0, second=0, microsecond=0)
    while utc - r < timedelta(hours=age_max_h):
        yield r
        r -= timedelta(hours=6)


def iso(date):
    return date.strftime("%Y-%m-%dT%H:%M:%SZ")


def morceau(url, debut, longueur):
    """Une partie d'un fichier, ou None s'il n'existe pas (encore)."""
    code, contenu = commun.http(url, None, {**commun.NEUTRE, "Range": "bytes=%d-%d" % (debut, debut + longueur - 1)},
                                delai=60, acceptes=(403, 404, 416))
    if code == 200:                 # serveur qui envoie tout le fichier
        return contenu[debut:debut + longueur]
    return contenu if code == 206 else None


def message(url, voulu):
    """Message GRIB2 (discipline, categorie, parametre) d'un gros fichier :
    les en-tetes sont lus un a un, seul le bon message est telecharge."""
    debut = 0
    for _ in range(40):
        tete = morceau(url, debut, 256)
        if not tete:
            return None
        try:
            longueur, *nature = grib2.entete(tete)
        except grib2.FormatInattendu as err:
            raise SourceIndisponible("fichier des vagues illisible (%s)" % err)
        if tuple(nature) == voulu:
            contenu = morceau(url, debut, longueur)
            if not contenu or len(contenu) != longueur:
                raise SourceIndisponible("fichier des vagues tronque")
            return grib2.messages(contenu)[0]
        debut += longueur
    raise SourceIndisponible("grandeur %s absente du fichier des vagues" % (voulu,))


def lire_vagues(points, maintenant, grille, rayon):
    """(date du calcul, [{valeur, heure, periode, direction} par point])."""
    utc = maintenant.astimezone(timezone.utc)
    depart = utc.replace(minute=0, second=0, microsecond=0) + timedelta(hours=0 if utc.minute == 0 else 1)
    heures = [depart + timedelta(hours=h) for h in range(0, HEURES + 1, PAS_VAGUES)]
    for reseau in reseaux(maintenant):
        def adresse(heure):
            return VAGUES.format(reseau=iso(reseau), grille=grille,
                                 echeance=int((heure - reseau).total_seconds() // 3600))
        if morceau(adresse(heures[-1]), 0, 16) is None:
            continue                # calcul pas encore entierement publie
        maxima, lieux = [None] * len(points), {}
        with ThreadPoolExecutor(max_workers=3) as equipe:
            champs = equipe.map(lambda h: (h, message(adresse(h), HAUTEUR)), heures)
            for heure, champ in champs:
                if champ is None:
                    raise SourceIndisponible("echeance manquante dans les previsions de vagues")
                for i, p in enumerate(points):
                    mailles = champ["mailles"](p["latitude"], p["longitude"], p.get("rayon_km", rayon))
                    valeurs = champ["valeurs"](mailles) if mailles else []
                    en_mer = [(v, m) for v, m in zip(valeurs, mailles) if v is not None]
                    if not en_mer:
                        continue
                    v, maille = max(en_mer)
                    if not 0 <= v < 25:
                        raise SourceIndisponible("hauteur de vagues invraisemblable (%.1f m)" % v)
                    if maxima[i] is None or v > maxima[i]["valeur"]:
                        maxima[i] = {"valeur": v, "heure": heure.astimezone(commun.fuseau())}
                        lieux[i] = (heure, maille)
        for heure in sorted({h for h, _ in lieux.values()}):
            for nom, voulu in (("direction", DIRECTION), ("periode", PERIODE)):
                champ = message(adresse(heure), voulu)
                for i, (h, maille) in lieux.items():
                    if h == heure and champ is not None:
                        maxima[i][nom] = champ["valeurs"]([maille])[0]
        return reseau.astimezone(commun.fuseau()), maxima
    raise SourceIndisponible("aucune prevision de vagues recente")


def ports():
    """[{nom, bassin, colonne, latitude, longitude}] des ports suivis par le modele."""
    with open(PORTS, encoding="utf-8", newline="") as fh:
        return [dict(l, colonne=int(l["colonne"]), latitude=float(l["latitude"]), longitude=float(l["longitude"]))
                for l in csv.DictReader(fh, delimiter=";")]


def port_du_point(point, connus):
    """Port nomme dans les reglages, sinon le plus proche (40 km au plus)."""
    if point.get("port"):
        return next((p for p in connus if p["nom"] == point["port"]), None)
    distance, port = min(((commun.distance_km(point["latitude"], point["longitude"], p["latitude"], p["longitude"]), i)
                          for i, p in enumerate(connus)))
    return connus[port] if distance <= PORT_MAX_KM else None


def lire_fichier_surcotes(contenu):
    """[(date UTC, [valeur en cm de chaque port])] du fichier texte."""
    lignes = contenu.decode("ascii", "replace").splitlines()
    tete = lignes[0].split()
    if len(tete) < 8 or tete[-1] != "cm":
        raise SourceIndisponible("fichier des surcotes illisible")
    combien, releves = int(tete[0]), []
    for ligne in lignes[1:]:
        champs = ligne.split()
        if len(champs) != combien + 6:
            continue
        releves.append((datetime(*(int(x) for x in champs[:5]), tzinfo=timezone.utc), [int(x) for x in champs[6:]]))
    if not releves:
        raise SourceIndisponible("fichier des surcotes vide")
    return releves


def lire_surcotes(points, maintenant):
    """(date du calcul, [{valeur, heure, port} ou None par point])."""
    connus = ports()
    choisis = [port_du_point(p, connus) for p in points]
    if not any(choisis):
        return None, [None] * len(points)
    lus, calcul, fin = {}, None, maintenant + timedelta(hours=HEURES)
    for bassin in sorted({p["bassin"] for p in choisis if p}):
        # Pour une meme heure de calcul, le modele le plus fin d'abord.
        for reseau, modele in ((r, m) for r in reseaux(maintenant) for m in MODELES[bassin]):
            code, contenu = meteofrance.http(SURCOTES.format(modele=modele, reseau=iso(reseau)), delai=60, acceptes=(404,))
            if code != 200:
                continue
            releves = [(d, v) for d, v in lire_fichier_surcotes(contenu) if maintenant <= d <= fin]
            if releves and releves[-1][0] >= fin - timedelta(hours=1):
                lus[bassin], calcul = releves, min(calcul or reseau, reseau)
                break
    if not lus:
        raise SourceIndisponible("aucune prevision de surcote recente")
    resultat = []
    for port in choisis:
        releves = lus.get(port["bassin"]) if port else None
        if not releves or len(releves[0][1]) < port["colonne"]:
            resultat.append(None)
            continue
        valeur, date = max((v[port["colonne"] - 1], -d.timestamp()) for d, v in releves)
        if abs(valeur) > 500:
            raise SourceIndisponible("surcote invraisemblable (%d cm)" % valeur)
        resultat.append({"valeur": valeur, "port": port["nom"],
                         "heure": datetime.fromtimestamp(-date, timezone.utc).astimezone(commun.fuseau())})
    return calcul.astimezone(commun.fuseau()), resultat


def lire_rafales(points, maintenant, modele):
    """(date du calcul, [{valeur (km/h), heure} par point])."""
    premiere = maintenant.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    heures = [premiere + timedelta(hours=h) for h in range(HEURES)]
    emission, releves = wcs.releves(modele, "WIND_SPEED_GUST", maintenant, heures, points, 10)
    resultat = []
    for i in range(len(points)):
        valeur, date = max((valeurs[i], -heure.timestamp()) for heure, valeurs in releves)
        resultat.append({"valeur": int(round(valeur * 3.6)),
                         "heure": datetime.fromtimestamp(-date, timezone.utc).astimezone(commun.fuseau())})
    return emission.astimezone(commun.fuseau()), resultat


def rayon_vagues(parametres):
    """Distance au large jusqu'ou les vagues sont cherchees (km)."""
    defaut = (GRILLE_GLOBE if territoires.est_outre_mer(parametres["departement"]) else GRILLE_FRANCE)[1]
    return max(p.get("rayon_km", defaut) for p in parametres["mer"]["points"])


def lire(parametres, maintenant):
    points = (parametres.get("mer") or {}).get("points") or []
    if not points:
        return Resultat(statut=SANS_OBJET)
    outre_mer = territoires.est_outre_mer(parametres["departement"])
    grille, rayon = GRILLE_GLOBE if outre_mer else GRILLE_FRANCE
    taches = {"vagues": lambda: lire_vagues(points, maintenant, grille, rayon),
              "rafale": lambda: lire_rafales(points, maintenant, territoires.arome(parametres["departement"]))}
    if not outre_mer:
        taches["surcote"] = lambda: lire_surcotes(points, maintenant)
    lignes, dates, avertissements = [{"nom": p["nom"]} for p in points], [], []

    def une(nom):
        try:
            return taches[nom]()
        except (SourceIndisponible, grib2.FormatInattendu, struct.error, ValueError, IndexError) as err:
            return err
    with ThreadPoolExecutor(max_workers=3) as equipe:
        lus = dict(zip(taches, equipe.map(une, taches)))
    for nom, lu in lus.items():
        if isinstance(lu, Exception):
            avertissements.append("%s : %s" % (nom, lu))
            continue
        date, valeurs = lu
        dates += [date] if date else []
        for ligne, valeur in zip(lignes, valeurs):
            ligne[nom] = valeur
    if not dates:
        raise SourceIndisponible(" ; ".join(avertissements) or "aucune prevision en mer")
    detail = {"points": lignes, "colonnes": [c for c in ("vagues", "surcote", "rafale") if c in taches],
              "manques": [n for n, lu in lus.items() if isinstance(lu, Exception)]}
    return Resultat(heure=min(dates), detail=detail, avertissements=avertissements, texte="Météo-France, mer · " + ", ".join(
        "%s %s" % (l["nom"], resume(l)) for l in lignes))


def resume(ligne):
    morceaux = []
    if ligne.get("vagues"):
        morceaux.append("vagues %s m" % commun.nombre(ligne["vagues"]["valeur"]))
    if ligne.get("surcote"):
        morceaux.append("surcote %+d cm" % ligne["surcote"]["valeur"])
    if ligne.get("rafale"):
        morceaux.append("rafales %d km/h" % ligne["rafale"]["valeur"])
    return " / ".join(morceaux) or "n.d."


def seuils(parametres, point):
    """Seuils communs, ceux du departement, puis ceux du point s'il en a."""
    commun_ = parametres["mer"]
    propre = next((p for p in commun_.get("points") or [] if p["nom"] == point), {})
    return {cle: propre.get(cle, commun_[cle]) for cle in ("vagues_m", "surcote_cm", "rafale_kmh")}


def depassements(resultat, parametres):
    """[(grandeur, nom du point, mesure)] au-dela des seuils."""
    trouves = []
    if not resultat.ok:
        return trouves
    for ligne in resultat.detail["points"]:
        s = seuils(parametres, ligne["nom"])
        for grandeur, seuil in (("vagues", s["vagues_m"]), ("surcote", s["surcote_cm"]), ("rafale", s["rafale_kmh"])):
            mesure = ligne.get(grandeur)
            if mesure and mesure["valeur"] >= seuil:
                trouves.append((grandeur, ligne["nom"], mesure))
    return trouves


def ecrire(grandeur, valeur):
    """« 5,2 m », « +45 cm », « 95 km/h »."""
    if grandeur == "vagues":
        return "%s m" % commun.nombre(valeur)
    if grandeur == "surcote":
        return "%s cm" % ("+%d" % valeur if valeur > 0 else commun.nombre(valeur, 0))
    return "%d km/h" % valeur


def attention(resultat, parametres, jour=None):
    """Points d'attention : une phrase par grandeur au-dela de son seuil,
    « mer : vagues de 7,4 m (Le Conquet, 18 h) »."""
    def quand(date):
        return ("demain " if jour and date.date() > jour else "") + heure_courte(date)
    noms = {"vagues": "mer : vagues de ", "surcote": "mer : surcote de ", "rafale": "littoral : rafales de "}
    points = []
    for grandeur in ("vagues", "surcote", "rafale"):
        lignes = sorted((x for x in depassements(resultat, parametres) if x[0] == grandeur),
                        key=lambda x: -x[2]["valeur"])
        if lignes:
            points.append(noms[grandeur] + ", ".join("%s (%s, %s)" % (
                ecrire(grandeur, m["valeur"]), nom, quand(m["heure"])) for _, nom, m in lignes))
    return points


def heure_courte(date):
    return "%d h" % date.hour if date.minute == 0 else "%d h %02d" % (date.hour, date.minute)


if __name__ == "__main__":
    import json
    import sys
    import time as chrono
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import bulletin
    reglages = bulletin.charger_parametres(sys.argv[1] if len(sys.argv) > 1 else "29")
    debut = chrono.time()
    r = lire(reglages, datetime.now(commun.fuseau()))
    print(json.dumps({"statut": r.statut, "texte": r.texte, "heure": str(r.heure), "detail": r.detail,
                      "avertissements": r.avertissements, "attention": attention(r, reglages),
                      "secondes": round(chrono.time() - debut)}, ensure_ascii=False, default=str, indent=1))
