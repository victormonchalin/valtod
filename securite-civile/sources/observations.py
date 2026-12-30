# -*- coding: utf-8 -*-
"""Bilan des dernieres 24 h aux stations du departement (Meteo-France,
API « Package Observations » v2, paquet horaire par departement).

Pour chaque station, sur les 24 heures qui precedent la lecture :
- pluie : somme des cumuls horaires (rr1, mm) ;
- rafale : maximum des rafales horaires (fxi, m/s, converti en km/h) ;
- neige fraiche : plus forte hausse de la hauteur de neige au sol (sss, m),
  seulement si des stations la mesurent.
On retient, pour chacun, la station la plus forte. Pas de temperatures :
elles figurent deja dans les previsions AROME.

Le paquet horaire est mis a jour chaque heure (heure ronde + 10 min).
Des donnees de plus de 3 h (reglage bilan_24h.donnees_max_h) sont refusees.
Le fichier quotidien de data.gouv.fr n'est pas utilise : il a deux jours
de retard.

    python -m sources.observations 63     affiche le bilan et un extrait"""
import csv
import io
import json
import os
import re
from datetime import timedelta

from . import commun, meteofrance
from .commun import Resultat, SourceIndisponible

BASE = "https://public-api.meteofrance.fr/public/DPPaquetObs/v2/"
PAQUET = BASE + "paquet/horaire?id-departement=%d&format=json"
STATIONS = BASE + "liste-stations"


def releves(contenu):
    """Liste de dictionnaires, que l'API renvoie du JSON simple ou du GeoJSON."""
    try:
        donnees = json.loads(contenu)
    except ValueError:
        raise SourceIndisponible("reponse illisible de l'API Package Observations")
    if isinstance(donnees, dict):
        donnees = donnees.get("features") or donnees.get("data") or []
    lignes = []
    for x in donnees:
        if isinstance(x, dict) and isinstance(x.get("properties"), dict):
            ligne = dict(x["properties"])
            coordonnees = (x.get("geometry") or {}).get("coordinates") or [None, None]
            ligne.setdefault("lon", coordonnees[0])
            ligne.setdefault("lat", coordonnees[1])
            lignes.append(ligne)
        elif isinstance(x, dict):
            lignes.append(x)
    return lignes


def noms_des_stations(avertissements):
    """{numero de station: nom usuel}, d'apres la liste des stations (CSV)."""
    try:
        texte = meteofrance.http(STATIONS, delai=60)[1].decode("utf-8-sig", "replace")
        lecteur = csv.DictReader(io.StringIO(texte), delimiter=";" if ";" in texte.split("\n", 1)[0] else ",")
        colonnes = lecteur.fieldnames or []
        c_id = next((c for c in colonnes if "id" in c.lower() and "station" in c.lower()), None) \
            or next((c for c in colonnes if c.lower().startswith("id")), None)
        c_nom = next((c for c in colonnes if "nom" in c.lower()), None)
        if not (c_id and c_nom):
            raise SourceIndisponible("colonnes inattendues")
        return {l[c_id].strip().zfill(8): l[c_nom].strip() for l in lecteur if l.get(c_id)}
    except SourceIndisponible as err:
        avertissements.append("liste des stations non lue (%s) : noms des communes affiches" % err)
        return {}


def nom_propre(nom):
    """« ST-ANTHEME » -> « Saint-Antheme », « PLAUZAT_SAPC » -> « Plauzat ».
    Les noms de Meteo-France sont en capitales, sans accents, parfois
    abreges, et suivis d'un code de reseau apres un tiret bas."""
    if not nom or not nom.isupper():
        return nom
    nom = nom.split("_")[0].strip().lower()
    abreviations = {"st": "saint", "ste": "sainte"}
    petits_mots = ("de", "du", "des", "la", "le", "les", "sur", "sous", "en", "et", "l", "d")
    mots, premier = [], True
    for morceau in re.split(r"([ -])", nom):
        if morceau not in ("", " ", "-"):
            morceau = abreviations.get(morceau, morceau)
            morceau = morceau if morceau in petits_mots and not premier else morceau.capitalize()
            premier = False
        mots.append(morceau)
    return "".join(mots)


def communes_par_code(dossier):
    """{code INSEE: nom officiel}, d'apres communes.csv du departement."""
    try:
        with open(os.path.join(dossier, "communes.csv"), encoding="utf-8-sig", newline="") as fh:
            return {l["code_insee"]: l["commune"] for l in csv.DictReader(fh, delimiter=";")}
    except (OSError, KeyError):
        return {}


def nom_affiche(numero, nom, communes):
    """Nom de la station tel qu'il figure dans le bulletin. Les cinq premiers
    chiffres du numero sont le code INSEE de la commune : si la station porte
    le nom de sa commune, meme abrege ou tronque, on ecrit le nom officiel,
    avec ses accents. Sinon (« Superbesse »), la commune est precisee
    apres une virgule."""
    commune = communes.get(numero[:5])
    propre = nom_propre(nom)
    if not commune:
        return propre or numero
    if not propre:
        return commune

    def premiers_mots(texte):
        mots = [m for m in commun.normaliser(texte).split() if m not in ("le", "la", "les", "l")]
        return mots[:2] if mots[:1] in (["saint"], ["sainte"]) else mots[:1]
    if premiers_mots(propre) == premiers_mots(commune):
        return commune
    return "%s, commune %s%s" % (propre, "d’" if commun.normaliser(commune)[:1] in "aeiouy" else "de ", commune)


def rafale_de(ligne):
    """Rafale maximale de l'heure, en m/s : « raf » dans la version 2 du
    paquet (constate le 21/12/2026), « fxi » dans la version 1."""
    for cle in ("raf", "fxi"):
        v = ligne.get(cle)
        if isinstance(v, (int, float)) and v >= 0:
            return v
    return None


def bilan(lignes, maintenant):
    """{"pluie": (mm, station), "rafale": (km/h, station), "neige": (cm, station)
    ou None, "neige_mesuree": bool, "stations": n, "derniere": date}."""
    debut = maintenant - timedelta(hours=24)
    par_station, derniere = {}, None
    for l in lignes:
        try:
            quand = commun.lire_date(l["validity_time"])
        except (KeyError, TypeError, ValueError):
            continue
        if not debut < quand <= maintenant + timedelta(minutes=10):
            continue
        derniere = quand if derniere is None or quand > derniere else derniere
        heures = par_station.setdefault(str(l.get("geo_id_insee", "")).zfill(8), {})
        # Une seule ligne par heure : la plus recente si l'heure est livree deux fois.
        if quand not in heures or str(l.get("insert_time")) > str(heures[quand].get("insert_time")):
            heures[quand] = l
    par_station = {station: list(heures.items()) for station, heures in par_station.items()}
    pluie = rafale = neige = None
    neige_mesuree = False
    for station, serie in par_station.items():
        serie.sort(key=lambda x: x[0])
        cumuls = [l["rr1"] for _, l in serie if isinstance(l.get("rr1"), (int, float)) and l["rr1"] >= 0]
        if cumuls:
            total = round(sum(cumuls), 1)
            if pluie is None or total > pluie[0]:
                pluie = (total, station)
        rafales = [rafale_de(l) for _, l in serie if rafale_de(l) is not None]
        if rafales:
            kmh = round(max(rafales) * 3.6, 1)
            if rafale is None or kmh > rafale[0]:
                rafale = (kmh, station)
        hauteurs = [l["sss"] for _, l in serie if isinstance(l.get("sss"), (int, float)) and l["sss"] >= 0]
        if len(hauteurs) >= 2:
            neige_mesuree = True
            plus_bas, hausse = hauteurs[0], 0.0
            for h in hauteurs[1:]:
                plus_bas = min(plus_bas, h)
                hausse = max(hausse, h - plus_bas)
            cm = round(hausse * 100, 1)
            if neige is None or cm > neige[0]:
                neige = (cm, station)
    return {"pluie": pluie, "rafale": rafale, "neige": neige if neige_mesuree else None,
            "neige_mesuree": neige_mesuree, "stations": len(par_station), "derniere": derniere}


def lire(parametres, maintenant):
    reglages = parametres["bilan_24h"]
    numero = parametres["departement"]
    if not numero.isdigit():
        raise SourceIndisponible("departement %s absent du paquet d'observations" % numero)
    lignes = releves(meteofrance.http(PAQUET % int(numero), delai=60)[1])
    if not lignes:
        raise SourceIndisponible("paquet d'observations vide")
    resultat = bilan(lignes, maintenant)
    if resultat["derniere"] is None:
        raise SourceIndisponible("aucune observation des dernieres 24 h")
    if maintenant - resultat["derniere"] > timedelta(hours=reglages["donnees_max_h"]):
        raise SourceIndisponible("observations perimees (%s)" % resultat["derniere"].strftime("%d/%m %H:%M"))
    if resultat["pluie"] is None and resultat["rafale"] is None:
        raise SourceIndisponible("ni pluie ni rafale dans le paquet d'observations")
    avertissements = []
    noms = noms_des_stations(avertissements)
    communes = communes_par_code(parametres.get("dossier", ""))
    for cle in ("pluie", "rafale", "neige"):
        if resultat[cle]:
            valeur, station = resultat[cle]
            resultat[cle] = {"valeur": valeur, "station": nom_affiche(station, noms.get(station), communes)}
    morceaux = []
    if resultat["pluie"]:
        morceaux.append("pluie %s mm (%s)" % (commun.nombre(resultat["pluie"]["valeur"]), resultat["pluie"]["station"]))
    if resultat["rafale"]:
        morceaux.append("rafale %d km/h (%s)" % (round(resultat["rafale"]["valeur"]), resultat["rafale"]["station"]))
    if resultat["neige"]:
        morceaux.append("neige fraîche %d cm (%s)" % (round(resultat["neige"]["valeur"]), resultat["neige"]["station"]))
    return Resultat(heure=resultat["derniere"], texte="Météo-France, observations · " + ", ".join(morceaux),
                    detail=resultat, avertissements=avertissements)


def attention(resultat, reglages):
    """Depassements des seuils : [(texte)]."""
    if not resultat.ok:
        return []
    d, points = resultat.detail, []
    for cle, seuil, gabarit in (
            ("pluie", "pluie_mm", "%s mm de pluie en 24 h à %s"),
            ("rafale", "rafale_kmh", "rafale de %s km/h en 24 h à %s"),
            ("neige", "neige_fraiche_cm", "%s cm de neige fraîche en 24 h à %s")):
        x = d.get(cle)
        if x and reglages[seuil] is not None and x["valeur"] >= reglages[seuil]:
            valeur = commun.nombre(x["valeur"]) if cle == "pluie" else "%d" % round(x["valeur"])
            points.append(gabarit % (valeur, x["station"]))
    return points


if __name__ == "__main__":
    # Diagnostic (programme « Diagnostic des sources ») : aucun secret affiche.
    import sys
    from datetime import datetime
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import bulletin
    reglages = bulletin.charger_parametres(sys.argv[1] if len(sys.argv) > 1 else "63")
    brut = meteofrance.http(PAQUET % int(reglages["departement"]), delai=60)[1]
    lignes = releves(brut)
    print("Debut de la reponse :", brut[:200].decode("utf-8", "replace"))
    print("Champs :", sorted(lignes[0]) if lignes else "aucun")
    noms = noms_des_stations([])
    print("Liste des stations :", len(noms), "noms")
    heures = sorted({l.get("validity_time") for l in lignes if l.get("validity_time")})
    print("Heures couvertes : %s a %s (%d heures distinctes, %d lignes)" % (heures[0], heures[-1], len(heures),
                                                                           len(lignes)))
    maintenant = datetime.now(commun.fuseau())
    for code in sorted({str(l.get("geo_id_insee")).zfill(8) for l in lignes}):
        serie = sorted((l["validity_time"], l.get("sss"), l.get("rr1"), rafale_de(l)) for l in lignes
                       if str(l.get("geo_id_insee")).zfill(8) == code
                       and maintenant - commun.lire_date(l["validity_time"]) < timedelta(hours=24))
        neige = [x[1] for x in serie if isinstance(x[1], (int, float))]
        if neige and max(neige) > 0:
            print("Neige %s %s : %s" % (code, noms.get(code, "?"), " ".join("%s=%s" % (x[0][11:13], x[1]) for x in serie)))
    par_station = {}
    for l in lignes:
        par_station.setdefault(str(l.get("geo_id_insee")).zfill(8), []).append(l)
    for code, serie in sorted(par_station.items()):
        serie.sort(key=lambda l: l.get("validity_time") or "")

        def valeurs(cle):
            return [l.get(cle) for l in serie if isinstance(l.get(cle), (int, float))]
        print("%s %-22s %3d lignes  raf max %s  fxy max %s  sss mesuree %s" % (
            code, noms.get(code, "?")[:22], len(serie), max(valeurs("raf"), default="-"),
            max(valeurs("fxy"), default="-"), "oui" if valeurs("sss") else "non"))
    r = lire(reglages, datetime.now(commun.fuseau()))
    print(json.dumps({"statut": r.statut, "texte": r.texte, "heure": str(r.heure), "detail": r.detail,
                      "avertissements": r.avertissements}, ensure_ascii=False, default=str))
