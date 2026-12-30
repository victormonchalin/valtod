# -*- coding: utf-8 -*-
"""Vigilance meteorologique (Meteo-France, API Bulletin Vigilance).

La carte donne, pour aujourd'hui et demain, la couleur de chaque
phenomene et ses horaires. Le texte n'existe que si Meteo-France a emis
un bulletin de suivi (toujours en orange et rouge, parfois en jaune) :
son absence n'est pas une panne.

Un departement du littoral occupe deux zones de la carte : la sienne
("29") et sa cote ("2910"), seule a porter les vagues-submersion."""
import json
import re
from datetime import datetime, time, timedelta

from . import commun, meteofrance
from .commun import Resultat, SourceIndisponible

URL = meteofrance.API + "DPVigilance/v1/"

# cle, identifiant Meteo-France, libelle, saison (parametres_communs.json)
PHENOMENES = [
    ("neige_verglas", "5", "Neige-verglas", None),
    ("grand_froid", "7", "Grand froid", "grand_froid"),
    ("vent", "1", "Vent violent", None),
    ("pluie_inondation", "2", "Pluie-inondation", None),
    ("orages", "3", "Orages", None),
    ("canicule", "6", "Canicule", "canicule"),
]
SUPPLEMENTAIRES = {
    "avalanches": ("avalanches", "8", "Avalanches", None),
    "vagues_submersion": ("vagues_submersion", "9", "Vagues-submersion", None),
}
CRUES = "4"     # compte dans le niveau du departement, detaille par Vigicrues


def heure_fr(d):
    return "%d h" % d.hour if not d.minute else "%d h %02d" % (d.hour, d.minute)


def decrire_plages(plages, jour, maintenant):
    """"toute la journee", "jusqu'a 22 h", "a partir de 14 h", "de 14 h a 22 h"."""
    if not plages:
        return ""
    debut, fin = min(p[0] for p in plages), max(p[1] for p in plages)
    minuit = datetime.combine(jour + timedelta(days=1), time(0), commun.fuseau())
    matin = datetime.combine(jour, time(7), commun.fuseau())
    commence = debut <= max(matin if jour != maintenant.date() else maintenant, matin)
    if commence and fin >= minuit:
        return "toute la journée"
    if commence:
        return "jusqu’à %s" % heure_fr(fin)
    if fin >= minuit:
        return "à partir de %s" % heure_fr(debut)
    return "de %s à %s" % (heure_fr(debut), heure_fr(fin))


def zones(departement):
    """Zones de la carte de vigilance : le departement et, s'il y en a une, sa cote."""
    return departement, departement + "10"


def lire_periode(produit, departement, jour, maintenant):
    """Phenomenes du departement (et de sa cote) pour un jour, ou None si la
    carte ne le couvre pas."""
    for periode in produit["periods"]:
        if commun.lire_date(periode["begin_validity_time"]).date() != jour:
            continue
        domaines = {d["domain_id"]: d for d in periode["timelaps"]["domain_ids"]
                    if d["domain_id"] in zones(departement)}
        if departement not in domaines:
            raise SourceIndisponible("departement %s absent de la carte" % departement)
        phenomenes = {}
        for zone in reversed(zones(departement)):      # le departement a le dernier mot
            for p in domaines.get(zone, {}).get("phenomenon_items", []):
                plages = [(commun.lire_date(t["begin_time"]), commun.lire_date(t["end_time"]))
                          for t in p.get("timelaps_items") or [] if int(t["color_id"]) >= 2]
                phenomenes[str(p["phenomenon_id"])] = {
                    "niveau": int(p["phenomenon_max_color_id"]) - 1,
                    "horaires": decrire_plages(plages, jour, maintenant)}
        niveaux = [p["niveau"] for p in phenomenes.values()]
        if any(n not in (0, 1, 2, 3) for n in niveaux) or not niveaux:
            raise SourceIndisponible("carte de vigilance incoherente")
        return {"niveau": max(niveaux), "phenomenes": phenomenes}
    return None


def extraire_texte(contenu, departement, maintenant):
    """Passage utile du bulletin de suivi departemental, ou ''."""
    produit = json.loads(contenu)["product"]
    if maintenant - commun.lire_date(produit["update_time"]) > timedelta(hours=36):
        return ""
    morceaux = {}
    for bloc in produit.get("text_bloc_items", []):
        if (bloc.get("domain_id") not in zones(departement)
                or bloc.get("bloc_id") != "BULLETIN_DEPARTEMENTAL"):
            continue
        for rubrique in bloc.get("bloc_items") or []:
            groupe = rubrique.get("type_group") or rubrique.get("id") or ""
            for texte in rubrique.get("text_items") or []:
                for terme in texte.get("term_items") or []:
                    for sous in terme.get("subdivision_text") or []:
                        titre = (sous.get("bold_text") or "").strip(" :").lower()
                        lignes = " ".join(l.strip() for l in sous.get("text") or [] if l.strip())
                        if lignes:
                            morceaux.setdefault(groupe, []).append((titre, lignes))
    for groupe in ("QUALIFICATION", "SITUATION", "EVOLUTION"):
        for cle, paires in morceaux.items():
            if groupe in cle.upper():
                utiles = [l for t, l in paires if "faits nouveaux" not in t] or [l for _, l in paires]
                return raccourcir(" ".join(utiles))
    return raccourcir(" ".join(l for paires in morceaux.values() for _, l in paires))


def raccourcir(texte, limite=520):
    """Coupe a la fin d'une phrase, jamais au milieu d'un mot."""
    texte = re.sub(r"\s+", " ", texte).strip()
    if len(texte) <= limite:
        return texte
    coupe = texte[:limite]
    fin = max(coupe.rfind(". "), coupe.rfind("! "))
    if fin > limite // 3:
        return coupe[:fin + 1] + " […]"
    return coupe[:coupe.rfind(" ")] + " […]"


def lire(parametres, maintenant):
    departement = parametres["departement"]
    try:
        produit = json.loads(meteofrance.http(URL + "cartevigilance/encours")[1])["product"]
    except ValueError:
        raise SourceIndisponible("carte de vigilance illisible")
    jour = maintenant.date()
    aujourdhui = lire_periode(produit, departement, jour, maintenant)
    if aujourdhui is None:
        raise SourceIndisponible("la carte de vigilance ne couvre pas le %s" % jour)
    demain = lire_periode(produit, departement, jour + timedelta(days=1), maintenant)

    resultat = Resultat(niveau=aujourdhui["niveau"],
                        heure=commun.lire_date(produit["update_time"]),
                        detail={"aujourdhui": aujourdhui, "demain": demain})
    if demain is None:
        resultat.avertissements.append("vigilance de demain absente de la carte")

    suivis = PHENOMENES + [SUPPLEMENTAIRES[p] for p in parametres["phenomenes_supplementaires"]]
    lignes = []
    for cle, identifiant, libelle, saison in suivis:
        valeurs = []
        for periode in (aujourdhui, demain):
            p = (periode or {"phenomenes": {}})["phenomenes"].get(identifiant)
            valeurs.append(p["niveau"] if p else None)
        # La donnee l'emporte sur le calendrier : hors saison seulement
        # si Meteo-France ne publie pas le phenomene.
        hors_saison = False
        if valeurs == [None, None]:
            periode = parametres["saisons"].get(saison) if saison else None
            if periode and not commun.en_saison(jour, periode):
                hors_saison = True
            else:
                resultat.avertissements.append("phenomene absent de la carte : " + cle)
        lignes.append({"cle": cle, "libelle": libelle, "niveaux": valeurs,
                       "hors_saison": hors_saison,
                       "periode": parametres["saisons"].get(saison) if saison else None,
                       "horaires": aujourdhui["phenomenes"].get(identifiant, {}).get("horaires", "")})
    ordre = {l["cle"]: i for i, l in enumerate(lignes)}
    lignes.sort(key=lambda l: (l["hors_saison"],
                               -max([n for n in l["niveaux"] if n is not None] or [0]),
                               ordre[l["cle"]]))
    resultat.detail["lignes"] = lignes
    resultat.detail["libelles"] = {p[1]: p[2].lower() for p in
                                   PHENOMENES + list(SUPPLEMENTAIRES.values())}
    resultat.detail["libelles"][CRUES] = "crues"

    # Texte : 404 = aucun bulletin de suivi en cours.
    resultat.detail["texte"], resultat.detail["texte_statut"] = "", "aucun"
    try:
        code, contenu = meteofrance.http(URL + "textesvigilance/encours", acceptes=(404,))
        if code == 200:
            texte = extraire_texte(contenu, departement, maintenant)
            if texte:
                resultat.detail.update(texte=texte, texte_statut="ok")
    except (SourceIndisponible, ValueError, KeyError, TypeError) as err:
        resultat.detail["texte_statut"] = "n.d."
        resultat.avertissements.append("texte de vigilance illisible ou absent (%s)" % err)
    return resultat
