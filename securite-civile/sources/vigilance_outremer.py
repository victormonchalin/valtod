# -*- coding: utf-8 -*-
"""Vigilance meteorologique outre-mer (Meteo-France, API Bulletin Vigilance).

Differences avec la metropole (sources/vigilance.py) :
- la carte decrit la situation en cours, sans carte du lendemain. Le
  bulletin montre donc « A terre » et « Littoral » a la place de
  « Aujourd'hui » et « Demain » ;
- elle est decoupee en zones (cotes, archipels), citees sous chaque
  phenomene ;
- aux Antilles, la vigilance cyclone ajoute le violet et le gris.

Antilles, Guyane, La Reunion et Mayotte sont livrees ensemble, dans une
archive ZIP (vigilanceom/flux/dernier) : un fichier de couleurs par
territoire et, si un bulletin de suivi est en cours, son texte (en PDF aux
Antilles et en Guyane, en JSON a La Reunion et a Mayotte). La Polynesie a
ses propres adresses. Contenu constate le 29/12/2026.

Couleurs : -1 et 1 vert, 0 zone non concernee, 2 jaune, 3 orange, 4 rouge,
5 violet, 6 gris (descriptif technique de Meteo-France, version 5)."""
import io
import json
import re
import zipfile
from datetime import datetime, timedelta, timezone

from . import commun, meteofrance, pdf, territoires
from .commun import GRIS, JAUNE, ORANGE, ROUGE, VERT, VIOLET, Resultat, SourceIndisponible
from .vigilance import decrire_plages, raccourcir

URL = meteofrance.API + "DPVigilance/v1/"
FLUX = URL + "vigilanceom/flux/dernier"
POLYNESIE = URL + "polynesie/%s/encours"
AGE_MAX = timedelta(hours=30)           # au-dela, la carte n'est plus celle en cours
LITTORAL = "9"
NIVEAUX = {-1: VERT, 0: None, 1: VERT, 2: JAUNE, 3: ORANGE, 4: ROUGE, 5: VIOLET, 6: GRIS, 8: ORANGE, 9: ROUGE}
# identifiant : libelle (« 2 » reunit pluie et orages aux Antilles).
PHENOMENES = {"10": "Cyclone", "1": "Vent violent", "12": "Fortes pluies et orages", "2": "Fortes pluies et orages",
              "3": "Orages", "6": "Fortes chaleurs", "9": "Vagues-submersion"}
# Textes JSON des bulletins de suivi (La Reunion, Mayotte).
TEXTES_JSON = {"974": "CDPV96_FMEE", "976": "CDPV87_FMEE"}
ZONES = {
    "971": {"51": "Grand Cul-de-Sac", "52": "Nord-Est Grande-Terre", "53": "Sud Grande-Terre", "54": "Petit Cul-de-Sac",
            "55": "Basse-Terre, côte au vent", "56": "Basse-Terre, côte sous le vent", "57": "Nord Basse-Terre",
            "58": "Les Saintes", "59": "Marie-Galante Ouest", "60": "Marie-Galante Est", "61": "La Désirade"},
    "972": {"51": "Grand-Rivière au Marigot", "52": "Sainte-Marie à La Trinité", "53": "Le Robert au François",
            "54": "Le Vauclin à Sainte-Anne", "55": "Sainte-Anne au Diamant", "56": "Les Anses-d’Arlet",
            "57": "baie de Fort-de-France", "58": "Schœlcher au Carbet", "59": "Le Carbet au Prêcheur"},
    "977": {"54": "côte caraïbe", "55": "côte atlantique"},
    "978": {"51": "Terres Basses", "52": "Marigot et Grand-Case", "53": "côte orientale"},
    "973": {"1": "Nord-Ouest", "2": "Nord-Est", "3": "Centre", "4": "Sud", "51": "littoral est", "52": "littoral ouest"},
    "974": {"11": "Nord", "12": "Est", "13": "Sud-Est", "14": "Sud", "15": "Ouest", "51": "côte nord-est", "52": "côte est",
            "53": "côte sud-est", "54": "côte sud", "55": "côte sud-ouest", "56": "côte ouest", "57": "côte nord-ouest",
            "58": "côte nord"},
    "976": {"02": "côte nord", "03": "côte sud-est", "04": "côte ouest"},
    "987": {"01": "Marquises Nord", "02": "Marquises Sud", "03": "Tuamotu Nord-Est", "04": "Tuamotu Nord-Ouest",
            "05": "Tuamotu Centre Nord", "06": "Tuamotu Centre", "07": "Tuamotu Centre Sud", "08": "Tuamotu Est",
            "09": "Tuamotu Sud", "10": "Gambier", "11": "Tuamotu Ouest", "12": "Mopelia", "13": "Îles Sous-le-Vent",
            "14": "Îles du Vent", "15": "Australes", "16": "Australes", "17": "Australes"}}


def niveau_de(couleur):
    if couleur not in NIVEAUX:
        raise SourceIndisponible("couleur de vigilance inconnue (%s)" % couleur)
    return NIVEAUX[couleur]


def zones_touchees(domaines, territoire, numero, phenomene):
    """[(niveau, [noms des zones])], du plus grave au moins grave, pour les
    zones au moins en jaune. Vide si le territoire n'a qu'une zone."""
    noms, par_niveau = ZONES.get(numero, {}), {}
    for identifiant, phenomenes in domaines.items():
        suffixe = identifiant[len(territoire) + 1:]
        if identifiant == territoire or suffixe not in noms or phenomene not in phenomenes:
            continue
        niveau = niveau_de(phenomenes[phenomene]["couleur"])
        if niveau:
            par_niveau.setdefault(niveau, {})[suffixe] = noms[suffixe]
    return [(n, list(dict.fromkeys(par_niveau[n][s] for s in sorted(par_niveau[n]))))
            for n in sorted(par_niveau, key=commun.GRAVITE.get, reverse=True)]


def texte_des_zones(groupes):
    """« Grand-Rivière au Marigot, Sainte-Marie à La Trinité ; en jaune : ... »"""
    morceaux = []
    for i, (niveau, noms) in enumerate(groupes):
        liste = ", ".join(noms)
        morceaux.append(liste if not i else "en %s : %s" % (commun.NOMS_NIVEAUX[niveau], liste))
    return " ; ".join(morceaux)


def lire_carte(produit, territoire, numero, maintenant):
    """Phenomenes du territoire : {identifiant: {niveau, horaires, zones}}."""
    emission = commun.lire_date(produit["update_time"])
    if maintenant - emission > AGE_MAX:
        raise SourceIndisponible("carte de vigilance perimee (%s)" % emission.strftime("%d/%m %H:%M"))
    domaines = {d["domain_id"]: {str(p["phenomenon_id"]): {
        "couleur": int(p["phenomenon_max_color_id"]), "etapes": p.get("timelaps_items") or []}
        for p in d.get("phenomenon_items", [])} for d in produit["timelaps"]["domain_ids"]}
    if territoire not in domaines:
        raise SourceIndisponible("territoire %s absent de la carte de vigilance" % territoire)
    phenomenes, jour = {}, maintenant.date()
    for identifiant, p in domaines[territoire].items():
        niveau = niveau_de(p["couleur"])
        if niveau is None:
            continue
        plages = [(commun.lire_date(t["begin_time"]), commun.lire_date(t["end_time"])) for t in p["etapes"]
                  if t.get("end_time") and (niveau_de(int(t["color_id"])) or 0) >= JAUNE]
        horaires = decrire_plages(plages, jour, maintenant) if plages else ""
        groupes = zones_touchees(domaines, territoire, numero, identifiant) if niveau else []
        phenomenes[identifiant] = {"niveau": niveau, "horaires": "" if horaires == "toute la journée" else horaires,
                                   "zones": texte_des_zones(groupes),
                                   "zones_principales": texte_des_zones(groupes[:1])}
    if not phenomenes:
        raise SourceIndisponible("carte de vigilance vide pour %s" % territoire)
    return emission, phenomenes


def partie(phenomenes, garder):
    """Meme forme qu'une journee de la metropole, pour une des deux tuiles."""
    retenus = {i: dict(p, horaires=" ; ".join(x for x in (p["zones"], p["horaires"]) if x))
               for i, p in phenomenes.items() if garder(i)}
    if not retenus:
        return None
    return {"niveau": commun.pire(p["niveau"] for p in retenus.values()), "phenomenes": retenus}


def _publication(info):
    """Date d'un fichier de l'archive (heure UTC, constate le 29/12/2026)."""
    return datetime(*info.date_time, tzinfo=timezone.utc)


def texte_pdf(octets):
    """« Fin estimee », puis les previsions du bulletin de suivi."""
    lignes = pdf.lignes(octets)

    def section(titre, suivantes):
        corps, dedans = [], False
        for l in lignes:
            nue = commun.normaliser(l)
            if nue.startswith(suivantes) and dedans:
                break
            if dedans:
                corps.append(l)
            elif nue == titre:
                dedans = True
        return " ".join(corps)
    apres = ("donnees observees", "mesures individuelles", "situation actuelle", "previsions")
    previsions = section("previsions", apres) or section("situation actuelle", apres)
    fin = next((l.split(":", 1)[1].strip(" .") for l in lignes
                if re.match(r"fin d.*estim", commun.normaliser(l)) and ":" in l), "")
    if not previsions:
        return ""
    debut = "Fin estimée : %s. " % (fin[:1].lower() + fin[1:]) if fin and len(fin) < 90 else ""
    return debut + raccourcir(previsions)


def texte_json(contenu):
    """Textes utiles d'un bulletin de suivi JSON (Polynesie, Reunion, Mayotte)."""
    morceaux = []
    for bloc in json.loads(contenu).get("text_bloc_items") or []:
        for element in bloc.get("text_items") or []:
            lignes = " ".join(l.strip() for l in element.get("text") or [] if l.strip())
            nue = commun.normaliser(lignes)
            if not lignes or nue.startswith(("pas de bulletin", "pas de vigilance", "sans objet", "neant")):
                continue
            titre = (element.get("title") or bloc.get("bloc_title") or "").strip(" :")
            morceaux.append("%s : %s" % (titre.capitalize(), lignes) if titre else lignes)
    return raccourcir(" ".join(morceaux)) if morceaux else ""


def lire_archive(fiche, numero, maintenant):
    """(carte, fonction qui donne le texte de suivi) depuis l'archive ZIP."""
    contenu = meteofrance.http(FLUX, delai=60)[1]
    try:
        archive = zipfile.ZipFile(io.BytesIO(contenu))
    except zipfile.BadZipFile:
        raise SourceIndisponible("archive de vigilance outre-mer illisible")

    def fichier(debut):
        trouves = [i for i in archive.infolist() if i.filename.split("/")[-1].startswith(debut)]
        return max(trouves, key=lambda i: i.date_time) if trouves else None
    carte = fichier(fiche["fichier"].split(".")[0].rstrip("_"))
    if carte is None:
        raise SourceIndisponible("carte de vigilance absente de l'archive (%s)" % fiche["fichier"])

    def texte():
        if numero in TEXTES_JSON:
            info = fichier(TEXTES_JSON[numero])
            return texte_json(archive.read(info).decode("utf-8", "replace")) if info else ""
        info = fichier("PBVB99_" + fiche["fichier"].split("_")[1])
        if info is None or maintenant - _publication(info) > AGE_MAX:
            return ""
        return texte_pdf(archive.read(info))
    return json.loads(archive.read(carte).decode("utf-8", "replace")), texte


def lire_polynesie():
    produit = json.loads(meteofrance.http(POLYNESIE % "cartevigilance")[1])

    def texte():
        code, contenu = meteofrance.http(POLYNESIE % "textesvigilance", acceptes=(404,))
        return texte_json(contenu) if code == 200 else ""
    return produit.get("product", produit), texte


def lire(parametres, maintenant):
    numero = parametres["departement"]
    fiche = territoires.OUTRE_MER[numero]["vigilance"]
    try:
        produit, texte = (lire_polynesie() if fiche["produit"] == "polynesie"
                          else lire_archive(fiche, numero, maintenant))
    except ValueError:
        raise SourceIndisponible("carte de vigilance illisible")
    emission, phenomenes = lire_carte(produit, fiche["territoire"], numero, maintenant)
    general = partie(phenomenes, lambda i: True)
    libelles = dict(PHENOMENES, **({"2": "Fortes pluies"} if "3" in phenomenes else {}))
    lignes = [{"cle": i, "libelle": libelles.get(i, "Autre phénomène"), "niveaux": [phenomenes[i]["niveau"]],
               "hors_saison": False, "periode": None, "horaires": general["phenomenes"][i]["horaires"]}
              for i in sorted(phenomenes, key=lambda i: (-commun.GRAVITE[phenomenes[i]["niveau"]],
                                                         list(PHENOMENES).index(i) if i in PHENOMENES else 99))]
    resultat = Resultat(niveau=general["niveau"], heure=emission, detail={
        "outre_mer": True, "aujourdhui": general, "demain": None, "lignes": lignes,
        "terre": partie(phenomenes, lambda i: i != LITTORAL), "littoral": partie(phenomenes, lambda i: i == LITTORAL),
        "libelles": {i: l.lower() for i, l in libelles.items()}, "texte": "", "texte_statut": "aucun"})
    if resultat.niveau:
        try:
            contenu = texte()
            if contenu:
                resultat.detail.update(texte=contenu, texte_statut="ok")
        except (SourceIndisponible, ValueError, KeyError, TypeError, pdf.Illisible) as err:
            resultat.detail["texte_statut"] = "n.d."
            resultat.avertissements.append("texte de vigilance illisible ou absent (%s)" % err)
    return resultat
