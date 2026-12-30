# -*- coding: utf-8 -*-
"""Ce qui change d'un territoire a l'autre : heure locale, modeles de
prevision, carte de vigilance, sources qui n'existent pas.

La metropole ne figure pas ici : ses reglages sont ceux par defaut. Pour
ajouter un territoire d'outre-mer, il suffit d'une entree dans OUTRE_MER ;
ses valeurs completent parametres_communs.json et peuvent etre remplacees
dans departements/<numero>/parametres.json."""
from . import wcs

# Sources reservees a la metropole (ou que l'outre-mer ne publie pas).
METROPOLE_SEULE = ["crues", "routes", "electricite", "ecogaz", "forets", "antennes", "carburants", "canicule",
                   "avalanches"]
TOUTE_L_ANNEE = ["01-01", "12-31"]
# Sous les tropiques, l'indice UV depasse 11 une grande partie de l'annee :
# il est affiche, mais ne compte pas comme un point d'attention.
TROPIQUES = {"saisons": {"temperatures_maximales": TOUTE_L_ANNEE, "uv": TOUTE_L_ANNEE},
             "seuils_uv": {"attention_a_partir_de": None},
             "bilan_24h": {"pluie_mm": 100, "rafale_kmh": 90, "neige_fraiche_cm": None}}
NHC = {"source": "nhc", "nom": "NHC", "libelle": "Centre national des ouragans des États-Unis (NHC)",
       "lien": "https://www.nhc.noaa.gov/", "rayon_km": 2500, "attention_km": 1000}
GDACS = {"source": "gdacs", "nom": "GDACS", "libelle": "GDACS, système d’alerte des Nations unies et de l’Union européenne",
         "lien": "https://www.gdacs.org/", "rayon_km": 2500, "attention_km": 1000}
# Bulletins ecrits des observatoires de l'IPGP (niveau d'alerte volcanique).
IPGP = "https://www.ipgp.fr/communiques-et-bulletins-de-lobservatoire/"
# Seuil d'attention provisoire : du 30/11 au 29/12/2026, volcan au niveau
# jaune, 33 seismes localises au plus en un jour et magnitude 1,7 au plus.
VOLCAN = {"rayon_km": 11, "lien": IPGP, "attention": {"seismes_24h": 50, "magnitude": 2.5}}
# Iles du Pacifique : un seisme lointain compte par le tsunami qu'il peut
# provoquer ; catalogue mondial de l'USGS.
PACIFIQUE = {"catalogue": "usgs", "rayons_km": [[4.5, 300], [6.0, 1000], [7.0, 10000]], "attention_a_partir_de": 6.0,
             "afficher_si_rien": True}


def _antilles(nom, du, fuseau, fichier, territoire, sans_objet=(), **reglages):
    return {"nom": nom, "du": du, "fuseau": fuseau, "arome": "ANTIL", "uv": "CARAIB0025",
            "vigilance": {"produit": "outre-mer", "fichier": fichier, "territoire": territoire},
            "sans_objet": METROPOLE_SEULE + list(sans_objet),
            "reglages": {**TROPIQUES, "cyclones": NHC, "seismes": {"afficher_si_rien": True}, **reglages}}


def _ocean_indien(nom, du, fuseau, fichier, territoire, **reglages):
    return {"nom": nom, "du": du, "fuseau": fuseau, "arome": "INDIEN", "uv": "INDIEN0025",
            "vigilance": {"produit": "outre-mer", "fichier": fichier, "territoire": territoire},
            "sans_objet": METROPOLE_SEULE, "reglages": {**TROPIQUES, "cyclones": GDACS, **reglages}}


OUTRE_MER = {
    "971": _antilles("Guadeloupe", "de la Guadeloupe", "America/Guadeloupe", "CDPV85_TFFR_.txt", "VIGI971",
                     volcans=[{**VOLCAN, "nom": "La Soufrière", "observatoire": "OVSG-IPGP", "latitude": 16.044,
                               "longitude": -61.664}]),
    "972": _antilles("Martinique", "de la Martinique", "America/Martinique", "CDPV85_TFFF_.txt", "VIGI972",
                     volcans=[{**VOLCAN, "nom": "Montagne Pelée", "observatoire": "OVSM-IPGP", "latitude": 14.81,
                               "longitude": -61.165}]),
    "977": _antilles("Saint-Barthélemy", "de Saint-Barthélemy", "America/St_Barthelemy", "CDPV85_TFFJ_.txt",
                     "VIGI978-977", sans_objet=["eau", "sante", "air"]),
    "978": _antilles("Saint-Martin", "de Saint-Martin", "America/Marigot", "CDPV85_TFFJ_.txt", "VIGI978-977",
                     sans_objet=["eau", "sante", "air"]),
    "973": {"nom": "Guyane", "du": "de la Guyane", "fuseau": "America/Cayenne", "arome": "GUYANE", "uv": "GUYANE0025",
            "vigilance": {"produit": "outre-mer", "fichier": "CDPV85_SOCA_.txt", "territoire": "VIGI973"},
            "sans_objet": METROPOLE_SEULE + ["cyclones"], "reglages": TROPIQUES},
    "974": _ocean_indien("La Réunion", "de La Réunion", "Indian/Reunion", "CDPV95_FMEE_.txt", "VIGI974",
                         volcans=[{**VOLCAN, "nom": "Piton de la Fournaise", "observatoire": "OVPF-IPGP",
                                   "latitude": -21.244, "longitude": 55.708}]),
    "976": _ocean_indien("Mayotte", "de Mayotte", "Indian/Mayotte", "CDPV84_FMEE_.txt", "VIGI976"),
    "987": {"nom": "Polynésie française", "du": "de la Polynésie", "fuseau": "Pacific/Tahiti", "arome": "POLYN",
            "uv": "POLYN0025", "vigilance": {"produit": "polynesie", "territoire": "VIGI987"},
            "sans_objet": METROPOLE_SEULE + ["eau", "sante", "air"],
            # Une ville par archipel (positions des stations de Meteo-France).
            # Les Marquises et les Gambier sont hors de la carte du modele
            # AROME (12,6 a 25,2 S, 157,5 a 144,5 O).
            "villes": [["Papeete", -17.5373, -149.5667], ["Bora-Bora", -16.4452, -151.752],
                       ["Rangiroa", -14.9557, -147.6595], ["Tubuai", -23.3707, -149.5293]],
            "reglages": {**TROPIQUES, "cyclones": GDACS, "seismes": PACIFIQUE}},
}
# Territoires dont toutes les sources ont ete lues en vrai (29/12/2026). Les
# autres sont prets d'apres la documentation et les fichiers recus ce
# jour-la : leur premier essai est a relire de pres.
EPROUVES = {"972", "987"}


def est_outre_mer(numero):
    return numero in OUTRE_MER


def fuseau(numero):
    """Nom du fuseau horaire (« Europe/Paris » en metropole)."""
    return OUTRE_MER[numero]["fuseau"] if numero in OUTRE_MER else "Europe/Paris"


def reglages(numero):
    """Valeurs propres au territoire, placees entre les reglages communs et
    ceux du departement."""
    fiche = OUTRE_MER.get(numero)
    if not fiche:
        return {}
    propres = {**fiche["reglages"], "fuseau": fiche["fuseau"], "sources_sans_objet": fiche["sans_objet"]}
    if "cyclones" in propres:
        propres["cyclones"] = {**propres["cyclones"], "du_territoire": fiche["du"]}
    return propres


def arome(numero):
    """Modele AROME a lire : France metropolitaine, ou domaine d'outre-mer."""
    fiche = OUTRE_MER.get(numero)
    return wcs.AROME_OUTRE_MER % fiche["arome"] if fiche else wcs.AROME_FRANCE
