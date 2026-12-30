# -*- coding: utf-8 -*-
"""Mode simulation : faire apparaitre chaque alarme dans un bulletin d'essai.

Le bulletin utilise les vraies donnees, sauf :
- un troncon Vigicrues force en jaune (le premier de la liste du
  departement), avec ses hauteurs Hub'Eau reelles si elles sont lues,
  fictives sinon ;
- Teleray force a +130 nSv/h au-dessus du bruit de fond a la premiere
  balise du departement (niveau orange) ;
- Ecogaz force a orange ;
- bilan des 24 h force au-dessus des trois seuils ;
- indice UV force « en saison », a 11 (la lecture reelle a lieu quand
  meme, quelle que soit la saison : elle est notee dans le journal) ;
- avalanches : un massif a 4 sur 5 ;
- mer : vagues, surcote et rafales au-dessus des seuils au premier point ;
- canicule : moyennes de trois jours au-dessus des reperes ;
- seisme proche, cyclone a 620 km, essaim de seismes sous le volcan.

Une rubrique qui n'existe pas dans le departement (la mer en Savoie, les
crues Vigicrues en Martinique) n'est jamais simulee.

Possible seulement avec --essai (bulletin.py le verifie) : bandeau rouge,
objet « [ESSAI][SIMULATION] », envoi a l'adresse d'essai seulement, rien
d'enregistre."""
from datetime import timedelta

from sources import canicule, cyclones, ecogaz, hauteurs, mer, volcans
from sources.commun import JAUNE, ORANGE, SANS_OBJET, Resultat

MENTION = "simulé"


def forcer(resultats, parametres, maintenant):
    """Modifie les resultats reels (sauf hauteurs, lues ensuite)."""
    for nom, fonction in (("crues", _crues), ("teleray", _teleray), ("ecogaz", _ecogaz), ("observations", _observations),
                          ("uv", _uv), ("avalanches", _avalanches), ("mer", _mer), ("canicule", _canicule),
                          ("seismes", _seismes), ("cyclones", _cyclones), ("volcans", _volcans)):
        if resultats[nom].statut != SANS_OBJET:
            fonction(resultats, parametres, maintenant)


def _ecogaz(resultats, parametres, maintenant):
    resultats["ecogaz"] = Resultat(
        niveau=ORANGE, texte="Ecogaz · orange : %s (%s)" % (ecogaz.TEXTES[ORANGE], MENTION),
        detail={"demain": resultats["ecogaz"].detail.get("demain") if resultats["ecogaz"].ok else None,
                "lu": maintenant, "simule": True})


def _crues(resultats, parametres, maintenant):
    codes = parametres.get("troncons_vigicrues") or []
    if not codes:
        return
    code = codes[0]
    reel = resultats["crues"]
    noms = (reel.detail.get("noms") or {}) if reel.ok else {}
    nom = noms.get(code) or "tronçon %s" % code
    vigilants = [v for v in (reel.detail.get("vigilants") or []) if v[1] != code] if reel.ok else []
    vigilants = sorted(vigilants + [(JAUNE, code, "%s [%s]" % (nom, MENTION))], key=lambda x: (-x[0], x[2]))
    resultats["crues"] = Resultat(
        niveau=max(JAUNE, reel.niveau or 0) if reel.ok else JAUNE, heure=reel.heure or maintenant,
        avertissements=reel.avertissements,
        texte="Vigicrues · " + ", ".join("%s (%s)" % (n, ["vert", "jaune", "orange", "rouge"][x])
                                         for x, _, n in vigilants),
        # Vigicrues non lu (niveau repris de la carte Meteo-France) : le pied de
        # page doit continuer d'afficher « Vigicrues : n.d. ».
        detail={"troncons": [(x, n) for x, _, n in vigilants], "vigilants": vigilants,
                "secours": bool(reel.detail.get("secours")) or not reel.ok})


def hauteurs_simulees(parametres, maintenant, crues):
    """Hauteurs reelles si Hub'Eau repond ; fictives sinon."""
    if not crues.detail.get("vigilants"):
        return None                     # pas de troncon Vigicrues (outre-mer)
    lues = hauteurs.lire(parametres, maintenant, crues)
    if lues is not None and lues.ok and any(s.get("hauteur_m") is not None
                                            for t in lues.detail["troncons"] for s in t["stations"]):
        return lues
    troncons = []
    for niveau, code, nom in crues.detail.get("vigilants") or []:
        stations = (parametres.get("stations_hauteurs") or {}).get(code) or [["X0000000", "Station fictive"]]
        troncons.append({"code": code, "nom": nom, "niveau": niveau, "stations": [
            {"code": c, "nom": "%s [%s]" % (n, MENTION), "hauteur_m": 1.20 + 0.15 * i,
             "heure": maintenant - timedelta(minutes=10), "ecart_cm": 18.0, "tendance": "en hausse"}
            for i, (c, n) in enumerate(stations[:3])]})
    return Resultat(heure=maintenant, texte="Hub’Eau · hauteurs fictives (Hub’Eau non lu)",
                    detail={"troncons": troncons, "fictives": True},
                    avertissements=(lues.avertissements if lues is not None else []))


def _teleray(resultats, parametres, maintenant):
    balises = parametres.get("balises_teleray") or [{"id": 0, "nom": "balise fictive", "bruit_de_fond": 100}]
    balise, reel = balises[0], resultats["teleray"]
    fond = balise.get("bruit_de_fond") or 100
    alerte = {"nom": "%s [%s]" % (balise["nom"], MENTION), "niveau": ORANGE, "nette": 130.0, "brute": fond + 130.0,
              "fond": float(fond), "heure": maintenant - timedelta(minutes=20), "validation": "non valide"}
    detail = dict(reel.detail) if reel.ok else {"balises": [], "lue": maintenant}
    detail["alertes"] = [alerte]
    resultats["teleray"] = Resultat(heure=reel.heure or maintenant, texte=reel.texte or "ASNR, Téléray",
                                    detail=detail, avertissements=reel.avertissements)


def _observations(resultats, parametres, maintenant):
    reglages, reel = parametres["bilan_24h"], resultats["observations"]
    d = dict(reel.detail) if reel.ok else {"stations": 0, "derniere": maintenant, "neige_mesuree": True}

    def station(cle, defaut):
        x = d.get(cle)
        return "%s [%s]" % ((x or {}).get("station") or defaut, MENTION)
    d["pluie"] = {"valeur": reglages["pluie_mm"] + 12.4, "station": station("pluie", "station fictive")}
    d["rafale"] = {"valeur": reglages["rafale_kmh"] + 11.0, "station": station("rafale", "station fictive")}
    if reglages["neige_fraiche_cm"] is not None:        # pas de neige sous les tropiques
        d["neige"] = {"valeur": reglages["neige_fraiche_cm"] + 4.0, "station": station("neige", "station fictive")}
        d["neige_mesuree"] = True
    resultats["observations"] = Resultat(heure=reel.heure or maintenant, detail=d, avertissements=reel.avertissements,
                                         texte="Météo-France, observations · valeurs forcées (%s)" % MENTION)


def _uv(resultats, parametres, maintenant):
    reel = resultats["uv"]
    if reel.ok:
        print("UV reel (avant forcage) : " + reel.texte)
    lieux = [p for p in parametres["temperatures"] if p["nom"] in (parametres.get("uv") or [])] \
        or parametres["temperatures"][:2]
    categorie = parametres["seuils_uv"]["categories"][-1][1]
    resultats["uv"] = Resultat(
        heure=reel.heure or maintenant, avertissements=reel.avertissements,
        texte="Météo-France · indice forcé à 11 (%s)" % MENTION,
        detail={"points": [{"nom": "%s [%s]" % (p["nom"], MENTION), "valeur": 11, "categorie": categorie}
                           for p in lieux],
                "maximum": 11, "categorie": categorie, "ciel": "nuageux", "simule": True})


def _avalanches(resultats, parametres, maintenant):
    reel = resultats["avalanches"]
    massifs = [dict(m) for m in reel.detail["massifs"]] if reel.ok else []
    nom = massifs[0]["nom"] if massifs else parametres["massifs"][0]["nom"]
    fictif = {"nom": "%s [%s]" % (nom, MENTION), "risque": 4, "bas": 3, "haut": 4, "altitude": 2000, "demain": 4,
              "date_demain": maintenant.date() + timedelta(days=1), "validite": maintenant + timedelta(hours=11),
              "resume": "Départs spontanés nombreux. Déclenchement skieur très facile.", "emission": maintenant,
              "neige": (45, maintenant.date()), "altitude_neige": 1800}
    resultats["avalanches"] = Resultat(
        heure=reel.heure or maintenant, avertissements=reel.avertissements,
        texte="Météo-France, avalanches · %s 4 (valeur forcée)" % fictif["nom"],
        detail={"massifs": [fictif] + massifs[1:], "maximum": 4, "absents": reel.detail.get("absents", []) if reel.ok else []})


def _mer(resultats, parametres, maintenant):
    reel, points = resultats["mer"], parametres["mer"]["points"]
    lignes = [dict(l) for l in reel.detail["points"]] if reel.ok else [{"nom": p["nom"]} for p in points]
    colonnes = reel.detail["colonnes"] if reel.ok else ["vagues", "surcote", "rafale"]
    s = mer.seuils(parametres, points[0]["nom"])
    soir = maintenant.replace(minute=0, second=0, microsecond=0) + timedelta(hours=11)
    lignes[0] = {"nom": "%s [%s]" % (points[0]["nom"], MENTION),
                 "vagues": {"valeur": s["vagues_m"] + 1.4, "heure": soir, "direction": 270.0, "periode": 14.0},
                 "rafale": {"valeur": s["rafale_kmh"] + 18, "heure": soir + timedelta(hours=1)}}
    if "surcote" in colonnes:
        lignes[0]["surcote"] = {"valeur": s["surcote_cm"] + 22, "port": points[0].get("port") or points[0]["nom"],
                                "heure": soir + timedelta(minutes=40)}
    resultats["mer"] = Resultat(
        heure=reel.heure or maintenant, avertissements=reel.avertissements,
        texte="Météo-France, mer · valeurs forcées (%s)" % MENTION,
        detail={"points": lignes, "colonnes": colonnes, "manques": reel.detail["manques"] if reel.ok else []})


def _canicule(resultats, parametres, maintenant):
    point = canicule.reference(parametres["departement"])
    point["lieu"] = "%s [%s]" % (point["lieu"], MENTION)
    jours = [maintenant.date() + timedelta(days=i) for i in range(3)]
    resultats["canicule"] = canicule.composer(point, jours, [point["nuit"] + x for x in (0.6, 1.8, 2.1)],
                                              [point["jour"] + x for x in (0.4, 1.9, 2.6)], maintenant)


def _seismes(resultats, parametres, maintenant):
    reglages, ville, reel = parametres["seismes"], parametres["temperatures"][0], resultats["seismes"]
    detail = dict(reel.detail) if reel.ok else {"seismes": [], "source": "BCSF-Rénass", "lien": "https://renass.unistra.fr/",
                                                "heures": reglages["heures"], "afficher_si_rien": reglages["afficher_si_rien"]}
    detail["seismes"] = [{"date": maintenant - timedelta(hours=3, minutes=20), "latitude": ville["latitude"],
                          "longitude": ville["longitude"], "profondeur": 8.0, "auteur": MENTION, "lieu": "", "genre": "",
                          "magnitude": reglages["attention_a_partir_de"] + 0.6, "distance": 12.0, "direction": "nord-est",
                          "commune": "%s [%s]" % (ville["nom"], MENTION)}] + detail["seismes"]
    resultats["seismes"] = Resultat(heure=reel.heure or maintenant, detail=detail, avertissements=reel.avertissements,
                                    texte="%s · séisme fictif (%s)" % (detail["source"], MENTION))


def _cyclones(resultats, parametres, maintenant):
    reglages, reel = parametres["cyclones"], resultats["cyclones"]
    fictif = {"nom": "Exemple [%s]" % MENTION, "genre": "ouragan", "vent": 185.0, "distance": 620.0, "direction": "est",
              "latitude": 0.0, "longitude": 0.0, "cap": 280, "date": maintenant, "maximum": False}
    fictif["texte"] = cyclones.decrire(fictif, reglages["du_territoire"])
    resultats["cyclones"] = Resultat(
        heure=maintenant, texte="%s · %s" % (reglages["nom"], fictif["texte"]), avertissements=reel.avertissements,
        detail={"systemes": [fictif] + (reel.detail["systemes"] if reel.ok else []), "source": reglages["nom"],
                "lien": reglages["lien"], "rayon_km": reglages["rayon_km"]})


def _volcans(resultats, parametres, maintenant):
    volcan, reel = parametres["volcans"][0], resultats["volcans"]
    fictif = {"nom": "%s [%s]" % (volcan["nom"], MENTION), "jour": volcan["attention"]["seismes_24h"] + 24, "semaine": 210,
              "magnitude": volcan["attention"]["magnitude"] + 0.2, "observatoire": volcan["observatoire"],
              "lien": volcan["lien"], "attention": True}
    resultats["volcans"] = Resultat(
        heure=maintenant, texte="%s (%s) · %s" % (fictif["nom"], fictif["observatoire"], volcans.decrire(fictif)),
        detail={"volcans": [fictif] + (reel.detail["volcans"][1:] if reel.ok else [])}, avertissements=reel.avertissements)
