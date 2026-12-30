#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Prix moyen et ruptures des carburants dans un departement, envoye chaque
matin par courriel. Un seul programme sert tous les departements : chacun
est decrit par un dossier departements/<numero>/ (voir README.md).

Pour chaque carburant, le bulletin donne la moyenne du departement, puis
celles de sa region et de la France metropolitaine hors Corse, calculees
avec exactement les memes filtres.

Deux decoupages infra-departementaux sont publies :
  - par arrondissement (liste lue dans parametres.json) ;
  - par type de commune, selon le zonage INSEE en aires d'attraction
    des villes 2020 : poles urbains, periurbain, rural isole.

La version mise en forme (HTML) du courriel ajoute un troisieme
decoupage, par type de station (TotalEnergies, grande distribution,
autres reseaux petroliers, independants), pour les prix et les
ruptures. Il n'apparait que si enseignes.csv (table commune a tous les
departements) couvre au moins 90 % des stations du departement.

Le courriel comporte deux versions du meme bulletin : une version texte
brut, pour les rares messageries qui refusent la mise en forme, et une
version mise en forme (HTML), construite a partir des chiffres du jour.

Sources :
  - prix : data.economie.gouv.fr, flux instantane v2, Licence Ouverte 2.0
  - zonage : INSEE, aires d'attraction des villes 2020
  - types de station : (c) contributeurs OpenStreetMap, licence ODbL
    (enseignes.csv, mis a jour chaque semaine par mettre_a_jour_enseignes.py)

Pillow et NumPy dessinent les deux carres de prix ; sans eux, le bulletin
part avec une presentation plus simple.

Lancement normal : python releve.py 42
    Envoie le bulletin du jour du departement 42, sauf s'il est deja
    parti aujourd'hui : relancer le programme ne cree jamais de doublon.
    Le programme se termine en erreur si le courriel n'est pas parti ou
    si les donnees recues sont incompletes ; rien n'est alors enregistre
    et le lancement suivant retente.
Envoi force      : python releve.py 42 --force
    Renvoie le bulletin, meme s'il est deja parti aujourd'hui.
Mode diagnostic  : python releve.py 42 --diagnostic
    Calcule et affiche les chiffres ; n'envoie et n'enregistre rien.
Mode essai       : python releve.py 42 --essai
    Envoie le bulletin du jour a la seule adresse d'essai
    (variable COURRIEL_TEST), avec "[ESSAI]" dans l'objet. N'enregistre rien.
"""

import csv
import gzip
import html as _html
import json
import os
import re
import smtplib
import ssl
import sys
import time
import traceback
import unicodedata
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

# =====================================================================
#  REGLAGES
# =====================================================================

# Departement traite : fixe par charger_parametres() a partir de
# departements/<numero>/parametres.json.
DEPARTEMENT = None
NOM_DEPARTEMENT = None

# Carburants suivis : (nom du champ dans l'API, libelle affiche).
# Pour ajouter le GPL, ajouter la ligne ("gplc", "GPL").
CARBURANTS = [
    ("gazole", "Gazole"),
    ("e10", "SP95-E10"),
]

ARRONDISSEMENTS = []      # lu dans parametres.json

# Categories INSEE, dans l'ordre d'affichage : du plus urbain au plus rural.
CATEGORIES = ["poles-urbains", "periurbain", "rural-isole"]

# Libelles lisibles. Les cles restent sans accent pour eviter toute
# discordance entre le fichier CSV et l'historique.
# Un departement peut en ajouter (cle "affichage" de son parametres.json).
AFFICHAGE = {
    "poles-urbains": "Pôles urbains",
    "periurbain": "Périurbain",
    "rural-isole": "Rural isolé",
    "enseigne-totalenergies": "TotalEnergies",
    "enseigne-grande-distribution": "Grande distribution",
    "enseigne-autres-petroliers": "Autres pétroliers",
    "enseigne-independants": "Indépendants",
}

# Types de station, dans l'ordre d'affichage : (famille telle qu'ecrite
# dans enseignes.csv, nom de zone dans historique.csv). Ces noms de zone
# commencent par "enseigne-" pour ne jamais se confondre avec les autres.
TYPES_STATION = [
    ("TotalEnergies", "enseigne-totalenergies"),
    ("Grande distribution", "enseigne-grande-distribution"),
    ("Autres reseaux petroliers", "enseigne-autres-petroliers"),
    ("Independants et autres", "enseigne-independants"),
]
ZONES_TYPES = [zone for _, zone in TYPES_STATION]
FICHIER_ENSEIGNES = "enseignes.csv"
# En dessous de cette part de stations du departement rattachees a un
# type, les rubriques "Par type de station" ne sont pas publiees.
MIN_COUVERTURE_ENSEIGNES = 0.90

# Zones de comparaison : la region du departement, puis la France.
# ZONE_REGION et "FRANCE" servent aussi de nom de zone dans
# historique.csv : ne pas les renommer une fois l'historique commence.
# Par defaut, la region Auvergne-Rhone-Alpes ; un departement d'une autre
# region la decrit dans son parametres.json, cle "region" (voir README).
ZONE_REGION = "AURA"
DEPARTEMENTS_REGION = {"01", "03", "07", "15", "26", "38", "42", "43",
                       "63", "69", "73", "74"}
LIBELLE_REGION = "Région AURA"
LIBELLE_REGION_COURT = "AURA"        # barres de ruptures du courriel
# Perimetre national : metropole hors Corse, comme les moyennes publiees
# par l'AFP a partir des memes donnees. Les prix des departements
# d'outre-mer sont fixes par arrete prefectoral et ne sont pas comparables.
LIBELLE_FRANCE = "France métropolitaine hors Corse"
# Libelles courts du courriel mis en forme, pour tenir sur un telephone.
# Le perimetre exact est rappele en bas du courriel.
LIBELLE_FRANCE_COURT = "France hors Corse"   # tableau des prix
LIBELLE_FRANCE_MINI = "France"               # barres de ruptures
# La metropole hors Corse compte environ 9 700 stations. En dessous de
# ce seuil, le telechargement est juge incomplet : il est refuse et
# retente, plutot que de publier des chiffres faux (le 26 octobre 2026,
# un export tronque a 4 680 stations avait ete publie tel quel).
MIN_STATIONS_FRANCE = 9000
# Deuxieme garde-fou, propre au departement : si le nombre de stations
# du jour est inferieur a cette part du dernier releve connu (dans les
# JOURS_REFERENCE derniers jours), rien n'est envoye ni enregistre.
PART_MIN_VEILLE = 0.90
JOURS_REFERENCE = 7

FRAICHEUR_MAX_JOURS = 15   # on ignore les prix declares il y a plus longtemps
PRIX_MIN = 1.00            # bornes de vraisemblance, en euros par litre
PRIX_MAX = 4.00

# En dessous de ce nombre de stations, une moyenne n'est pas publiee :
# elle serait trop sensible au changement de prix d'une seule station.
MIN_STATIONS = 5
# Les arrondissements font exception : leur prix est publie des la
# premiere station (Ambert n'en compte que 4 en SP95-E10). Le nombre de
# stations, affiche a cote, permet au lecteur d'en juger.
MIN_STATIONS_ARRONDISSEMENT = 1

# Envoi par courriel. Le mot de passe (variable SMTP_MOTDEPASSE) et la
# liste des lecteurs (variable COURRIEL_DESTINATAIRES) ne s'ecrivent jamais
# dans les fichiers du programme. Serveur livre en exemple, a remplacer :
SERVEUR_EXEMPLE = "smtp.exemple.fr"
SMTP_SERVEUR_DEFAUT = SERVEUR_EXEMPLE
SMTP_PORT_DEFAUT = "587"
SMTP_UTILISATEUR_DEFAUT = ""
# Expediteur (bloc "envoi" de parametres.json), meme reglage que le
# bulletin securite civile :
#     "envoi": {
#       "serveur": "smtp.exemple.fr",
#       "port": 587,
#       "identifiant": "veille@exemple.fr",
#       "nom_affiche": "Veille carburants Loire",
#       "repondre_a": null,
#       "secret_motdepasse": "SMTP_MOTDEPASSE"
#     }
# Le bloc doit etre complet, sinon le bulletin ne part pas. Sans bloc, les
# variables SMTP_SERVEUR, SMTP_PORT et SMTP_UTILISATEUR le remplacent.
CLES_ENVOI = ("serveur", "port", "identifiant", "nom_affiche", "repondre_a",
              "secret_motdepasse")
ENVOI = None
# Texte ajoute devant l'objet de chaque courriel (variable OBJET_PREFIXE,
# facultative).
OBJET_COURRIEL = "Veille prix des carburants - %s - %s"   # departement, date
# Nom affiche comme expediteur dans la boite de reception. Permet d'utiliser
# une meme adresse Gmail pour plusieurs departements sans confusion.
NOM_EXPEDITEUR = None    # a defaut : "Veille carburants <departement>"
# Signature ajoutee en bas de la version texte du courriel. Vide par
# defaut ; se regle dans parametres.json, cle "signature".
SIGNATURE = ""

# Mise en forme de la version HTML du courriel :
#   "valtod"  : habillage Valtod, dossier habillage/ (par defaut) ;
#   "nouveau" : bulletin avec cartes, barres et pastilles (avant le 24/12/2026) ;
#   "simple"  : ancienne mise en forme (texte en gras et blocs alignes).
# Se regle dans parametres.json, cle "format_courriel". Sert a revenir a
# l'ancienne presentation sans toucher au programme.
FORMAT_COURRIEL = "valtod"
# Signature affichee en bas de la version HTML. A defaut, reprend la cle
# "signature" (celle de la version texte). Cle "signature_courriel".
SIGNATURE_COURRIEL = None
# Mention ajoutee apres la signature, dans la version HTML seulement.
# Cle "mention_courriel" ; une chaine vide la supprime.
MENTION_COURRIEL = ""
# Surtitre du bandeau bleu du courriel.
TITRE_COURRIEL = "Veille carburant"
# Gmail coupe l'affichage des messages dont le HTML depasse 102 Ko ; le
# journal signale tout courriel qui s'en approche.
SEUIL_TAILLE_KO = 100

# Emplacements des fichiers. Les chemins sont calcules a partir du
# dossier du programme : il peut etre lance depuis n'importe ou.
RACINE = os.path.dirname(os.path.abspath(__file__))
DOSSIER_DEPARTEMENTS = os.path.join(RACINE, "departements")
FICHIER_ENSEIGNES = os.path.join(RACINE, "enseignes.csv")
# Fichiers propres a chaque departement, dans departements/<numero>/.
# Ces valeurs sont fixees par charger_parametres().
DOSSIER = None
FICHIER_PARAMETRES = None
FICHIER_COMMUNES = None
FICHIER_HISTORIQUE = None
# Memoire des envois du jour : date du dernier bulletin parti. C'est ce
# fichier, et non historique.csv, qui dit si le bulletin du jour est
# parti.
FICHIER_ETAT = None

# ---------------------------------------------------------------------
#  Parametres propres au departement
# ---------------------------------------------------------------------
# Ce qui distingue les departements est decrit dans
# departements/<numero>/parametres.json. Les cles possibles sont
# decrites dans README.md.


# Valeurs par defaut des reglages facultatifs, retablies a chaque
# chargement d'un departement.
_DEFAUTS = (NOM_EXPEDITEUR, SIGNATURE, FORMAT_COURRIEL, SIGNATURE_COURRIEL,
            MENTION_COURRIEL, ENVOI, ZONE_REGION, set(DEPARTEMENTS_REGION),
            LIBELLE_REGION, LIBELLE_REGION_COURT, dict(AFFICHAGE))


def departements_disponibles():
    """Numeros des departements presents dans departements/, tries."""
    if not os.path.isdir(DOSSIER_DEPARTEMENTS):
        return []
    return sorted(nom for nom in os.listdir(DOSSIER_DEPARTEMENTS)
                  if os.path.isfile(os.path.join(DOSSIER_DEPARTEMENTS, nom,
                                                 "parametres.json")))


def lire_bloc_envoi(envoi, numero):
    """Bloc "envoi" controle, ou None (envoi par Gmail). Un bloc present
    mais incomplet arrete le programme : mieux vaut aucun bulletin qu'un
    bulletin parti d'une adresse inattendue."""
    if envoi is None:
        return None
    if not isinstance(envoi, dict):
        raise SystemExit("departements/%s/parametres.json : le bloc \"envoi\" "
                         "doit etre entre accolades { }." % numero)
    manquantes = [c for c in CLES_ENVOI if c not in envoi]
    if manquantes:
        raise SystemExit("Bloc \"envoi\" du departement %s incomplet, il "
                         "manque : %s." % (numero, ", ".join(manquantes)))
    if "@" not in str(envoi["identifiant"]) or not isinstance(envoi["port"], int):
        raise SystemExit("Bloc \"envoi\" du departement %s : identifiant ou "
                         "port invalide." % numero)
    return dict(envoi)


def charger_parametres(numero):
    """Charge les reglages du departement `numero` ("42", "63"...) et
    pointe les fichiers du programme vers son dossier. Les reglages
    facultatifs absents de parametres.json reprennent leur valeur par
    defaut, meme si un autre departement a ete charge auparavant."""
    global DEPARTEMENT, NOM_DEPARTEMENT, ARRONDISSEMENTS, ZONES
    global NOM_EXPEDITEUR, SIGNATURE, ENVOI
    global FORMAT_COURRIEL, SIGNATURE_COURRIEL, MENTION_COURRIEL
    global ZONE_REGION, DEPARTEMENTS_REGION, LIBELLE_REGION, LIBELLE_REGION_COURT
    global DOSSIER, FICHIER_PARAMETRES, FICHIER_COMMUNES, FICHIER_HISTORIQUE
    global FICHIER_ETAT

    numero = str(numero).strip()
    (NOM_EXPEDITEUR, SIGNATURE, FORMAT_COURRIEL, SIGNATURE_COURRIEL,
     MENTION_COURRIEL, ENVOI, ZONE_REGION, DEPARTEMENTS_REGION, LIBELLE_REGION,
     LIBELLE_REGION_COURT, affichage) = _DEFAUTS
    AFFICHAGE.clear()
    AFFICHAGE.update(affichage)
    DOSSIER = os.path.join(DOSSIER_DEPARTEMENTS, numero)
    FICHIER_PARAMETRES = os.path.join(DOSSIER, "parametres.json")
    FICHIER_COMMUNES = os.path.join(DOSSIER, "communes.csv")
    FICHIER_HISTORIQUE = os.path.join(DOSSIER, "historique.csv")
    FICHIER_ETAT = os.path.join(DOSSIER, "etat-envoi.json")
    if not os.path.exists(FICHIER_PARAMETRES):
        raise SystemExit(
            "Departement %s inconnu : le fichier departements/%s/"
            "parametres.json n'existe pas. Departements disponibles : %s."
            % (numero, numero, ", ".join(departements_disponibles()) or "aucun"))
    try:
        with open(FICHIER_PARAMETRES, encoding="utf-8") as fh:
            p = json.load(fh)
    except ValueError as err:
        raise SystemExit("Fichier departements/%s/parametres.json illisible : "
                         "%s. Verifier les guillemets et les virgules."
                         % (numero, err))
    DEPARTEMENT = str(p.get("departement", numero)).strip()
    if DEPARTEMENT != numero:
        raise SystemExit("departements/%s/parametres.json annonce le "
                         "departement %s : le numero doit etre celui du "
                         "dossier." % (numero, DEPARTEMENT))
    NOM_DEPARTEMENT = p["nom"]
    ARRONDISSEMENTS = list(p["arrondissements"])
    ZONES = ARRONDISSEMENTS + CATEGORIES
    AFFICHAGE.update(p.get("affichage", {}))
    NOM_EXPEDITEUR = p.get("nom_expediteur", NOM_EXPEDITEUR)
    SIGNATURE = p.get("signature", SIGNATURE)
    # Cles facultatives, propres a la version HTML du courriel.
    FORMAT_COURRIEL = str(p.get("format_courriel", FORMAT_COURRIEL)).strip().lower()
    SIGNATURE_COURRIEL = p.get("signature_courriel", SIGNATURE_COURRIEL)
    MENTION_COURRIEL = p.get("mention_courriel", MENTION_COURRIEL)
    ENVOI = lire_bloc_envoi(p.get("envoi"), numero)
    # Region de comparaison, pour un departement hors Auvergne-Rhone-Alpes.
    region = p.get("region")
    if region:
        ZONE_REGION = str(region["zone"]).strip()
        DEPARTEMENTS_REGION = {str(d).strip() for d in region["departements"]}
        LIBELLE_REGION = region["libelle"]
        LIBELLE_REGION_COURT = region.get("libelle_court", ZONE_REGION)
    if DEPARTEMENT not in DEPARTEMENTS_REGION:
        raise SystemExit("Le departement %s n'appartient pas a la region de "
                         "comparaison (%s) : renseigner la cle \"region\" de "
                         "son parametres.json." % (DEPARTEMENT, LIBELLE_REGION))


# =====================================================================

BASE_API = (
    "https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/"
    "prix-des-carburants-en-france-flux-instantane-v2"
)
API = BASE_API + "/records"
# L'export renvoie tout le jeu de donnees en une requete. La pagination
# de /records est plafonnee a 10 000 lignes, soit a peu pres le nombre
# de stations en France : trop juste pour s'y fier.
API_EXPORT = BASE_API + "/exports/json"

PARIS = ZoneInfo("Europe/Paris")

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
        "août", "septembre", "octobre", "novembre", "décembre"]

# Toutes les zones calculees, hors departement (fixe par
# charger_parametres).
ZONES = ARRONDISSEMENTS + CATEGORIES

# Noms de champs possibles pour le code INSEE de la commune. Le schema du
# flux comporte une quarantaine de colonnes et a deja evolue par le passe :
# on essaie plusieurs noms plutot que d'en supposer un seul.
CHAMPS_INSEE = ["code_commune", "code_insee", "insee", "com_code",
                "code_commune_insee", "commune_code"]

# Noms possibles du champ indiquant le TYPE de rupture d'un carburant.
# Le schema a evolue en mars 2024 ; on essaie plusieurs graphies.
MOTIFS_RUPTURE_TYPE = ["%s_rupture_type", "%s_type_rupture", "%s_rupture"]

# Champ de repli : liste des carburants indisponibles, sans le type.
CHAMP_LISTE_RUPTURES = "carburants_indisponibles"

# Libelles employes dans ce champ de repli.
LIBELLES_FLUX = {"gazole": "Gazole", "sp95": "SP95", "sp98": "SP98",
                 "e10": "E10", "e85": "E85", "gplc": "GPLc"}

# Suffixe des lignes d'historique portant un nombre de ruptures et non
# un prix. Il evite de modifier la structure du fichier historique.
SUFFIXE_RUPTURE = "-rupture"

# Renseigne par compter_ruptures() : indique si le type de rupture a pu
# etre distingue, ce qui change l'intitule affiche.
RUPTURES_TYPEES = True


# ---------------------------------------------------------------------
#  1. Table des communes
# ---------------------------------------------------------------------

def normaliser(nom):
    """Reduit un nom de commune a une forme comparable.

    "Saint-Étienne", "ST ETIENNE" et "st etienne" donnent tous "SAINTETIENNE".
    """
    if not nom:
        return ""
    texte = unicodedata.normalize("NFD", str(nom))
    texte = "".join(c for c in texte if unicodedata.category(c) != "Mn")
    texte = texte.upper()
    for signe in "-'’.,()/":
        texte = texte.replace(signe, " ")

    mots = texte.split()
    remplacements = {"ST": "SAINT", "STE": "SAINTE", "STS": "SAINTS"}
    mots = [remplacements.get(m, m) for m in mots]
    while mots and mots[0] in ("LE", "LA", "LES", "L", "D", "DE", "DU"):
        mots = mots[1:]

    return "".join(mots)


def charger_communes():
    """Renvoie deux tables de correspondance vers les zones d'une commune,
    l'une par code INSEE, l'autre par nom normalise.

    Chaque valeur est la liste des zones auxquelles la commune appartient :
    son arrondissement et sa categorie INSEE.
    """
    if not os.path.exists(FICHIER_COMMUNES):
        raise SystemExit(
            "Fichier %s introuvable. Il doit se trouver dans le depot, "
            "a cote de releve.py." % FICHIER_COMMUNES
        )

    par_insee, par_nom = {}, {}
    with open(FICHIER_COMMUNES, encoding="utf-8-sig", newline="") as fh:
        lecteur = csv.DictReader(fh, delimiter=";")
        for ligne in lecteur:
            zones = [z for z in (ligne.get("arrondissement", "").strip(),
                                 ligne.get("categorie", "").strip()) if z]
            par_insee[ligne["code_insee"].strip()] = zones
            par_nom[normaliser(ligne["commune"])] = zones

    if not par_insee:
        raise SystemExit("Le fichier %s est vide." % FICHIER_COMMUNES)
    return par_insee, par_nom


def trouver_zones(station, par_insee, par_nom):
    """Renvoie les zones d'une station, ou None si la commune est inconnue."""
    for champ in CHAMPS_INSEE:
        code = station.get(champ)
        if code and str(code).strip() in par_insee:
            return par_insee[str(code).strip()]

    return par_nom.get(normaliser(station.get("ville")))


# ---------------------------------------------------------------------
#  2. Recuperation des donnees
# ---------------------------------------------------------------------

def recuperer_stations(departement, bloquant=True):
    """Renvoie toutes les stations du departement (100 par appel).

    En mode non bloquant, une erreur renvoie None au lieu d'arreter le
    programme."""
    stations = []
    offset = 0

    while True:
        params = {
            "where": 'code_departement="%s"' % departement,
            "limit": 100,
            "offset": offset,
        }
        url = API + "?" + urllib.parse.urlencode(params)
        requete = urllib.request.Request(
            url, headers={"User-Agent": "releve-carburants/3.0"}
        )

        try:
            with urllib.request.urlopen(requete, timeout=60) as reponse:
                donnees = json.load(reponse)
        except urllib.error.HTTPError as err:
            if not bloquant:
                return None
            raise SystemExit("L'API a renvoye une erreur %s." % err.code)
        except (urllib.error.URLError, OSError, ValueError) as err:
            if not bloquant:
                return None
            raise SystemExit("Impossible de joindre l'API : %s" % err)

        lot = donnees.get("results", [])
        stations.extend(lot)

        if len(lot) < 100:
            break
        offset += 100
        if offset > 5000:
            break

    return stations


def telecharger_export():
    """Une tentative de telechargement de l'export national complet.
    Renvoie la liste des stations, ou None en precisant la cause."""
    requete = urllib.request.Request(
        API_EXPORT, headers={"User-Agent": "releve-carburants/4.2",
                             "Accept-Encoding": "gzip"}
    )
    try:
        with urllib.request.urlopen(requete, timeout=180) as reponse:
            brut = reponse.read()
    except urllib.error.HTTPError as err:
        extrait = err.read()[:200].decode("utf-8", "replace")
        print("  export : erreur HTTP %s (%s)" % (err.code, extrait))
        return None
    except (urllib.error.URLError, OSError) as err:
        print("  export : serveur injoignable (%s)" % err)
        return None

    # Le serveur envoie l'export compresse au format gzip (signature
    # 1f 8b en tete). Il faut le decompresser avant de le lire.
    if brut[:2] == b"\x1f\x8b":
        try:
            brut = gzip.decompress(brut)
        except (OSError, EOFError) as err:
            print("  export : decompression impossible (%s)" % err)
            return None

    try:
        donnees = json.loads(brut)
    except ValueError:
        print("  export : reponse illisible (%d octets, debut : %r)"
              % (len(brut), brut[:120]))
        return None

    if isinstance(donnees, dict):
        donnees = donnees.get("results", [])
    if not isinstance(donnees, list) or not donnees:
        print("  export : reponse vide")
        return None
    return donnees


def recuperer_par_departement():
    """Methode de secours : interroge les departements un par un, par la
    meme voie d'acces que le releve departemental. Plus lent (environ
    150 appels), mais independant de l'export groupe.
    Renvoie None si un seul departement manque : une moyenne nationale
    calculee sur un echantillon incomplet serait faussee."""
    stations = []
    for numero in range(1, 96):
        code = "%02d" % numero
        if code == "20":
            continue
        lot = None
        for essai in range(3):
            lot = recuperer_stations(code, bloquant=False)
            if lot is not None:
                break
            time.sleep(5)
        if lot is None:
            print("  departement %s injoignable : comparaison abandonnee."
                  % code)
            return None
        for station in lot:
            station.setdefault("code_departement", code)
        stations.extend(lot)
        time.sleep(0.2)     # courtoisie envers le serveur
    return stations


def compter_metropole(stations):
    """Nombre de stations de France metropolitaine hors Corse."""
    return sum(1 for station in stations
               if est_metropole_hors_corse(code_departement(station)))


def recuperer_france():
    """Renvoie toutes les stations de France metropolitaine au moins, ou
    None si ni l'export groupe ni la methode de secours n'aboutissent.

    Un telechargement incomplet (moins de MIN_STATIONS_FRANCE stations
    de metropole) est refuse, exactement comme un telechargement rate :
    il arrive que le serveur renvoie un fichier tronque sans signaler
    d'erreur.

    Un echec n'est pas bloquant : le releve departemental part quand
    meme, sans les lignes de comparaison, a partir d'une interrogation
    directe du departement.
    """
    for essai in range(1, 4):
        print("Export national, tentative %d/3..." % essai)
        donnees = telecharger_export()
        if donnees:
            metropole = compter_metropole(donnees)
            if metropole >= MIN_STATIONS_FRANCE:
                print("  export : %d stations recues." % len(donnees))
                return donnees
            print("  export incomplet : %d stations de metropole, minimum "
                  "attendu %d. Telechargement refuse."
                  % (metropole, MIN_STATIONS_FRANCE))
        if essai < 3:
            time.sleep(20 * essai)

    print("Export national indisponible : interrogation departement par "
          "departement.")
    donnees = recuperer_par_departement()
    if donnees:
        metropole = compter_metropole(donnees)
        if metropole < MIN_STATIONS_FRANCE:
            print("  reponse incomplete (%d stations de metropole) : "
                  "comparaisons abandonnees." % metropole)
            return None
        print("  %d stations recues par departement." % len(donnees))
    return donnees


def code_departement(station):
    """Code departement d'une station, sur deux caracteres ("07", "2A")."""
    brut = station.get("code_departement")
    if brut is None or str(brut).strip() == "":
        cp = str(station.get("cp") or "").strip()
        if len(cp) < 2:
            return ""
        brut = cp[:3] if cp.startswith("97") else cp[:2]
    code = str(brut).strip().upper()
    if code.isdigit() and len(code) == 1:
        code = "0" + code
    return code


def est_metropole_hors_corse(code):
    return (len(code) == 2 and code.isdigit()
            and 1 <= int(code) <= 95 and code != "20")


def lire_date(valeur):
    if not valeur:
        return None
    try:
        moment = datetime.fromisoformat(str(valeur).replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def prix_moyen(stations, cle, minimum=MIN_STATIONS):
    """Prix moyen d'un carburant sur un ensemble de stations.

    Renvoie (moyenne, nombre retenu), ou (None, n) si l'echantillon est
    trop maigre (moins de `minimum` stations) pour etre publie.
    """
    limite = datetime.now(timezone.utc) - timedelta(days=FRAICHEUR_MAX_JOURS)
    valeurs = []

    for station in stations:
        brut = station.get(cle + "_prix")
        if brut is None:
            continue
        try:
            prix = float(brut)
        except (TypeError, ValueError):
            continue
        if not PRIX_MIN <= prix <= PRIX_MAX:
            continue
        maj = lire_date(station.get(cle + "_maj"))
        if maj is not None and maj < limite:
            continue
        valeurs.append(prix)

    if len(valeurs) < minimum:
        return None, len(valeurs)
    return sum(valeurs) / len(valeurs), len(valeurs)


def detecter_champ_type(stations, cle):
    """Cherche, parmi les champs reellement presents, celui qui porte le
    type de rupture du carburant. Renvoie son nom, ou None."""
    presents = set()
    for station in stations:
        presents.update(station.keys())
    for motif in MOTIFS_RUPTURE_TYPE:
        if motif % cle in presents:
            return motif % cle
    return None


def est_temporaire(valeur):
    """Vrai si la valeur designe une rupture temporaire."""
    if valeur is None:
        return False
    texte = unicodedata.normalize("NFD", str(valeur))
    texte = "".join(c for c in texte if unicodedata.category(c) != "Mn")
    return "temporaire" in texte.lower()


def carburant_indisponible(station, cle):
    """Repli : le carburant figure-t-il dans la liste des indisponibles ?"""
    brut = station.get(CHAMP_LISTE_RUPTURES)
    if not brut:
        return False
    libelle = LIBELLES_FLUX.get(cle, cle).lower()
    if isinstance(brut, (list, tuple)):
        valeurs = [str(v).strip().lower() for v in brut]
    else:
        valeurs = [v.strip().lower() for v in str(brut).split(",")]
    return libelle in valeurs


def detecter_champs_rupture(stations):
    """Pour chaque carburant, nom du champ portant le type de rupture,
    ou None si le flux ne le fournit pas. Met a jour RUPTURES_TYPEES,
    qui change l'intitule affiche."""
    global RUPTURES_TYPEES

    champs = {}
    for cle, _ in CARBURANTS:
        champs[cle] = detecter_champ_type(stations, cle)
        if champs[cle]:
            print("Ruptures %s : champ \"%s\" utilise." % (cle, champs[cle]))
        else:
            print("Ruptures %s : aucun champ de type trouve, repli sur "
                  "\"%s\" (temporaires et definitives confondues)."
                  % (cle, CHAMP_LISTE_RUPTURES))
    RUPTURES_TYPEES = all(champs.values())
    return champs


def compter_ruptures(stations, champs=None):
    """Par carburant : (stations en rupture, stations distribuant ce
    carburant).

    Une station distribue un carburant si elle en declare un prix ou si
    elle est en rupture sur ce carburant. On ne retient que les ruptures
    TEMPORAIRES lorsque le flux permet de les distinguer.
    """
    if champs is None:
        champs = detecter_champs_rupture(stations)

    comptes = {}
    for cle, _ in CARBURANTS:
        champ = champs.get(cle)
        en_rupture = distribuant = 0
        for station in stations:
            if champ:
                rupture = est_temporaire(station.get(champ))
            else:
                rupture = carburant_indisponible(station, cle)
            if rupture:
                en_rupture += 1
            if rupture or station.get(cle + "_prix") is not None:
                distribuant += 1
        comptes[cle] = (en_rupture, distribuant)
    return comptes


# ---------------------------------------------------------------------
#  3. Historique (format long : une ligne par zone et par carburant)
# ---------------------------------------------------------------------

COLONNES = ["date", "zone", "carburant", "prix", "stations"]


def charger_historique():
    """Renvoie un dictionnaire {(date, zone, carburant): (prix, stations)}."""
    table = {}
    if not os.path.exists(FICHIER_HISTORIQUE):
        return table

    with open(FICHIER_HISTORIQUE, encoding="utf-8", newline="") as fh:
        for ligne in csv.DictReader(fh):
            try:
                prix = float(ligne["prix"])
            except (TypeError, ValueError, KeyError):
                continue
            cle = (ligne["date"], ligne["zone"], ligne["carburant"])
            table[cle] = (prix, ligne.get("stations", ""))
    return table


def enregistrer_historique(table):
    lignes = []
    for (jour, zone, carburant), (prix, stations) in table.items():
        lignes.append({"date": jour, "zone": zone, "carburant": carburant,
                       "prix": "%.4f" % prix, "stations": stations})
    lignes.sort(key=lambda l: (l["date"], l["zone"], l["carburant"]))

    with open(FICHIER_HISTORIQUE, "w", encoding="utf-8", newline="") as fh:
        redacteur = csv.DictWriter(fh, fieldnames=COLONNES)
        redacteur.writeheader()
        redacteur.writerows(lignes)


def variation(table, jour, zone, carburant, recul, tolerance=1):
    """Ecart entre le prix du jour et celui d'il y a `recul` jours.

    Renvoie (ecart en euros, ecart en pourcentage), ou None si la
    reference manque. Une tolerance de 1 jour absorbe une execution
    ratee : on cherche d'abord J-recul, puis J-recul-1, puis J-recul+1.
    La reference est toujours anterieure au jour meme (sinon le prix du
    jour serait compare a lui-meme et la variation afficherait "stable").
    """
    actuel = table.get((jour, zone, carburant))
    if not actuel:
        return None

    reference = datetime.strptime(jour, "%Y-%m-%d").date()
    for decalage in range(0, tolerance + 1):
        for sens in (1, -1):
            ecart_jours = recul + sens * decalage
            if ecart_jours <= 0:
                continue
            candidat = reference - timedelta(days=ecart_jours)
            ancien = table.get((candidat.isoformat(), zone, carburant))
            if ancien:
                ecart = actuel[0] - ancien[0]
                return ecart, ecart / ancien[0] * 100.0
            if decalage == 0:
                break
    return None


# ---------------------------------------------------------------------
#  4. Redaction du message
# ---------------------------------------------------------------------

def echapper(texte):
    return (str(texte).replace("&", "&amp;")
                      .replace("<", "&lt;")
                      .replace(">", "&gt;"))


def euros(valeur):
    return ("%.3f" % valeur).replace(".", ",")


def formater_variation(resultat):
    if resultat is None:
        return "n.d."
    ecart, pourcent = resultat
    if abs(ecart) < 0.0005:
        return "stable"
    signe = "+" if ecart > 0 else "-"
    centimes = ("%.1f" % abs(ecart * 100)).replace(".", ",")
    part = ("%.2f" % abs(pourcent)).replace(".", ",")
    return "%s%s c  (%s%s %%)" % (signe, centimes, signe, part)


def date_francaise(jour):
    d = datetime.strptime(jour, "%Y-%m-%d").date()
    return "%s %d %s" % (JOURS[d.weekday()], d.day, MOIS[d.month - 1])


def largeur_colonne():
    """Largeur de la colonne des noms : "Le Puy-en-Velay" depasse les
    14 caracteres qui suffisaient pour la Loire."""
    noms = [AFFICHAGE.get(z, z) for z in ARRONDISSEMENTS + CATEGORIES]
    return max([14] + [len(n) for n in noms])


def ligne_zone(jour, zone, cle, table):
    nom = AFFICHAGE.get(zone, zone).ljust(largeur_colonne())
    local = table.get((jour, zone, cle))
    if not local:
        return "%s     -" % nom
    return "%s %s  (%s st.)" % (nom, euros(local[0]), local[1])


def tableau_zones(jour, cle, table):
    """Tableau aligne des deux decoupages.

    Aucun emoji ici : un emoji occupe deux colonnes et casserait
    l'alignement du bloc a chasse fixe.
    """
    lignes = ["Par arrondissement"]
    lignes += [ligne_zone(jour, z, cle, table) for z in ARRONDISSEMENTS]
    lignes.append("")
    lignes.append("Par type de commune")
    lignes += [ligne_zone(jour, z, cle, table) for z in CATEGORIES]
    return "\n".join(lignes)


def taux_rupture(table, jour, zone, cle):
    """Part des stations en rupture, en pourcentage, ou None."""
    ligne = table.get((jour, zone, cle + SUFFIXE_RUPTURE))
    if not ligne:
        return None
    try:
        distribuant = int(float(ligne[1]))
    except (TypeError, ValueError):
        return None
    if distribuant <= 0:
        return None
    return ligne[0] / distribuant * 100.0


def pourcent(valeur):
    return "n.d." if valeur is None else ("%.1f %%" % valeur).replace(".", ",")


def bloc_ruptures(jour, table, gras):
    """Lignes relatives aux ruptures, comparees a la veille et situees
    par rapport a la region et a la France."""
    veille = (datetime.strptime(jour, "%Y-%m-%d").date()
              - timedelta(days=1)).isoformat()

    lignes = []
    for cle, libelle in CARBURANTS:
        actuel = table.get((jour, DEPARTEMENT, cle + SUFFIXE_RUPTURE))
        if actuel is None:
            continue
        nombre = int(round(actuel[0]))
        ancien = table.get((veille, DEPARTEMENT, cle + SUFFIXE_RUPTURE))
        reference = ("hier : %d" % int(round(ancien[0]))) if ancien else "hier : n.d."

        ligne = "%s : %d station%s (%s)" % (
            libelle, nombre, "s" if nombre > 1 else "", reference)
        taux = taux_rupture(table, jour, DEPARTEMENT, cle)
        if taux is not None:
            ligne += ", soit %s des stations" % pourcent(taux)
        lignes.append(ligne)
        taux_aura = taux_rupture(table, jour, ZONE_REGION, cle)
        taux_france = taux_rupture(table, jour, "FRANCE", cle)
        if taux_aura is not None or taux_france is not None:
            lignes.append("   %s : %s  ·  France : %s"
                          % (LIBELLE_REGION_COURT, pourcent(taux_aura), pourcent(taux_france)))

    if not lignes:
        return []

    titre = ("Ruptures temporaires déclarées par les stations du département"
             if RUPTURES_TYPEES
             else "Ruptures déclarées par les stations du département "
                  "(type non précisé)")
    return [gras(titre)] + lignes + [""]


def bloc_comparaison(jour, table, cle, italique=lambda t: t):
    """Moyennes regionale et nationale, avec leurs variations."""
    if not (table.get((jour, ZONE_REGION, cle)) or table.get((jour, "FRANCE", cle))):
        return ["", italique("Comparaison régionale et nationale "
                             "indisponible ce jour.")]
    lignes = []
    for zone, libelle in ((ZONE_REGION, LIBELLE_REGION), ("FRANCE", LIBELLE_FRANCE)):
        valeur = table.get((jour, zone, cle))
        lignes.append("")
        if not valeur:
            lignes.append("%s — n.d." % libelle)
            continue
        lignes.append("%s — %s €/L" % (libelle, euros(valeur[0])))
        lignes.append("Sur 1 jour : %s" % formater_variation(
            variation(table, jour, zone, cle, 1)))
        lignes.append("Sur 7 jours : %s" % formater_variation(
            variation(table, jour, zone, cle, 7)))
    return lignes


def corps_message(jour, table, gras, italique, bloc):
    """Squelette du bulletin en texte suivi.

    Les trois fonctions passees en argument appliquent la mise en forme
    (gras, italique, bloc a chasse fixe)."""
    lignes = ["\u26fd " + gras("CARBURANTS — %s" % NOM_DEPARTEMENT.upper()),
              italique(date_francaise(jour)), ""]

    for cle, libelle in CARBURANTS:
        departemental = table.get((jour, DEPARTEMENT, cle))

        if not departemental:
            lignes.append(gras(libelle) + " : données insuffisantes")
            lignes.append("")
            continue

        prix, nb = departemental
        lignes.append(gras("%s — %s €/L" % (libelle, euros(prix))))
        lignes.append("Moyenne sur %s stations du département" % nb)
        lignes.append("Sur 1 jour : %s" % formater_variation(
            variation(table, jour, DEPARTEMENT, cle, 1)))
        lignes.append("Sur 7 jours : %s" % formater_variation(
            variation(table, jour, DEPARTEMENT, cle, 7)))
        lignes += bloc_comparaison(jour, table, cle, italique)
        lignes.append(bloc(tableau_zones(jour, cle, table)))
        lignes.append("")

    lignes += bloc_ruptures(jour, table, gras)

    lignes.append(italique("Source : data.economie.gouv.fr - zonage INSEE"))
    return "\n".join(lignes)


def rediger_message(jour, table):
    """Bulletin en texte suivi, avec des balises HTML simples (<b>, <i>,
    <pre>). Sert a la version texte brut du courriel (balises retirees)
    et a l'ancienne mise en forme ("format_courriel": "simple")."""
    return corps_message(
        jour, table,
        gras=lambda t: "<b>%s</b>" % t,
        italique=lambda t: "<i>%s</i>" % t,
        bloc=lambda t: "<pre>%s</pre>" % echapper(t),
    )


# ---------------------------------------------------------------------
#  5. Envoi par courriel
# ---------------------------------------------------------------------

def texte_brut(source_html):
    """Version sans balises, pour la partie texte du courriel."""
    texte = re.sub(r"<[^>]+>", "", source_html)
    return _html.unescape(texte)


def page_courriel(corps_html):
    """Enveloppe le message dans une page lisible par un client de
    messagerie. Les styles sont ecrits en ligne : Outlook et la plupart
    des webmails ignorent les feuilles de style."""
    style_pre = ('font-family:Consolas,Menlo,monospace;font-size:13px;'
                 'background:#f4f4f4;padding:10px 12px;border-radius:4px;'
                 'white-space:pre;margin:6px 0 4px 0;')

    morceaux = re.split(r"(<pre>.*?</pre>)", corps_html, flags=re.S)
    sortie = []
    for morceau in morceaux:
        if morceau.startswith("<pre>"):
            # Le bloc aligne garde ses propres sauts de ligne.
            sortie.append(morceau.replace("<pre>", '<pre style="%s">' % style_pre))
        else:
            # Le bloc <pre> cree deja sa propre marge : on retire le saut
            # de ligne qui le suit, sinon l'espace serait double.
            if sortie and sortie[-1].startswith("<pre"):
                morceau = morceau[1:] if morceau.startswith("\n") else morceau
            # Le HTML ignore les espaces en debut de ligne : on les rend
            # insecables pour conserver le retrait des lignes AURA/France.
            morceau = re.sub(r"(?m)^( +)",
                             lambda m: "&nbsp;" * (2 * len(m.group(1))),
                             morceau)
            sortie.append(morceau.replace("\n", "<br>\n"))

    return ('<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8">'
            '</head><body style="font-family:Arial,Helvetica,sans-serif;'
            'font-size:15px;line-height:1.45;color:#222;max-width:640px;">'
            '%s</body></html>' % "".join(sortie))


# ---------------------------------------------------------------------
#  5 bis. Version mise en forme du courriel (HTML)
# ---------------------------------------------------------------------
# Cette partie ne sert qu'a la version HTML du courriel. Elle ne touche
# pas a la version texte du courriel, produite par les fonctions de la
# partie 4.
#
# Les messageries (Outlook surtout) ne comprennent qu'un HTML ancien :
# mise en page en tableaux, styles ecrits sur chaque element, aucune
# image ni script. D'ou l'aspect repetitif du code ci-dessous.

POLICE = "Marianne,Arial,Helvetica,sans-serif"

# Couleurs, reprises de la maquette.
C_BLEU = "#2B3AF5"          # bandeau, libelles des carburants
C_BLEU_PALE = "#DCE1FF"     # date dans le bandeau
C_ENCRE = "#0F1547"         # texte principal
C_ARDOISE = "#555D82"       # texte secondaire fonce
C_GRIS = "#8E95B5"          # texte secondaire, barre France
C_FILET = "#DCE1F0"         # filets de separation
C_FOND = "#F3F5FB"          # fond de page, piste des barres
C_CARTE = "#EEF0FF"         # cartes "L'essentiel", pastille neutre
C_CREME = "#FFF4D6"         # encadre des ruptures
C_JAUNE = "#FFC21C"
C_ROUGE = "#FF4438"
C_LAVANDE = "#8792FF"
C_VERT = "#12C394"          # barre "moins cher"
C_VERT_TEXTE = "#087A57"
C_VERT_FOND = "#D3F5EA"
C_ROUGE_TEXTE = "#C4291C"
C_ROUGE_FOND = "#FFE2DE"

# Pastilles de couleur des zones, attribuees dans l'ordre des listes :
# la premiere zone prend la premiere couleur, et ainsi de suite (on
# repart du debut s'il y a plus de zones que de couleurs). Aucun nom de
# lieu ici : le meme code sert a tous les departements.
PASTILLES_ARRONDISSEMENTS = [C_BLEU, C_JAUNE, C_ROUGE, C_LAVANDE, C_GRIS]
PASTILLES_CATEGORIES = [C_BLEU, C_LAVANDE, C_JAUNE]
PASTILLES_TYPES = [C_ROUGE, C_BLEU, C_JAUNE, C_LAVANDE]

MOINS = "−"            # vrai signe moins, plus lisible que le tiret
# Le caractere invisible U+FE0E empeche l'iPhone de transformer ces
# fleches en emoji colores.
FLECHE_GAUCHE = "◀︎"
FLECHE_DROITE = "▶︎"


def ouvrir_table(attributs=""):
    """Balise d'ouverture d'un tableau de mise en page, sans bordure."""
    return ('<table role="presentation" width="100%" cellpadding="0" '
            'cellspacing="0" border="0"' + attributs + '>')


def surtitre(texte):
    """Petit titre en capitales grises ("L'essentiel", "Prix"...)."""
    return ('<div style="font-family:%s;font-size:11px;line-height:16px;'
            'font-weight:700;letter-spacing:1.4px;text-transform:uppercase;'
            'color:%s;">%s</div>' % (POLICE, C_GRIS, texte))


def pastille(texte, fond, couleur, taille=11):
    """Etiquette arrondie (variation de prix, evolution des ruptures)."""
    return ('<span style="display:inline-block;background:%s;color:%s;'
            'font-family:%s;font-size:%dpx;font-weight:700;line-height:18px;'
            'padding:2px 8px;border-radius:10px;white-space:nowrap;">%s</span>'
            % (fond, couleur, POLICE, taille, texte))


def decomposer_variation(resultat):
    """Elements d'une variation renvoyee par variation() :
    (sens, centimes, pourcentage). Le sens vaut -1 (baisse), 0 (stable),
    1 (hausse) ou None (n.d.). Memes seuils et memes arrondis que
    formater_variation(), pour que le HTML concorde avec le texte."""
    if resultat is None:
        return None, "", ""
    ecart, pourcentage = resultat
    if abs(ecart) < 0.0005:
        return 0, "", ""
    sens = 1 if ecart > 0 else -1
    centimes = ("%.1f" % abs(ecart * 100)).replace(".", ",")
    part = ("%.2f" % abs(pourcentage)).replace(".", ",")
    return sens, centimes, part


def pastille_variation(resultat, taille=11):
    """Pastille d'une variation de prix, et pourcentage a afficher
    dessous (vide si la variation est nulle ou inconnue). Une baisse est
    en vert, une hausse en rouge, "stable" et "n.d." en gris."""
    sens, centimes, part = decomposer_variation(resultat)
    if sens is None:
        return pastille("n.d.", C_CARTE, C_ARDOISE, taille), ""
    if sens == 0:
        return pastille("= stable", C_CARTE, C_ARDOISE, taille), ""
    if sens < 0:
        return (pastille("▼ %s%s c" % (MOINS, centimes),
                         C_VERT_FOND, C_VERT_TEXTE, taille),
                "%s%s&nbsp;%%" % (MOINS, part))
    return (pastille("▲ +%s c" % centimes, C_ROUGE_FOND, C_ROUGE_TEXTE, taille),
            "+%s&nbsp;%%" % part)


def millimes(prix):
    """Prix en millimes d'euro (nombre entier), arrondi exactement comme
    a l'affichage : 2,3574 EUR donne 2357."""
    return int(euros(prix).replace(",", ""))


def texte_ecart(dixiemes):
    """Ecart a la moyenne du departement, en dixiemes de centime
    (= millimes d'euro), mis en forme : (texte, couleur)."""
    if dixiemes == 0:
        return "0,0&nbsp;c", C_ARDOISE
    signe = "+" if dixiemes > 0 else MOINS
    texte = "%s%d,%d&nbsp;c" % (signe, abs(dixiemes) // 10, abs(dixiemes) % 10)
    return texte, (C_ROUGE_TEXTE if dixiemes > 0 else C_VERT_TEXTE)


def barre_ecart(dixiemes, plus_grand):
    """Barre centree sur la moyenne du departement : vers la gauche, en
    vert, si la zone est moins chere ; vers la droite, en rouge, si elle
    est plus chere. Le plus grand ecart du carburant occupe 95 % de la
    demi-largeur ; les autres sont a la meme echelle. Pas de barre si
    l'ecart est nul ou inconnu (dixiemes vaut alors 0 ou None)."""
    gauche = droite = "&nbsp;"
    if dixiemes and plus_grand:
        largeur = max(2, int(round(95.0 * abs(dixiemes) / plus_grand)))
        modele = ('<table role="presentation" width="%d%%" cellpadding="0" '
                  'cellspacing="0" border="0" align="%s"><tr>'
                  '<td height="8" bgcolor="%s" style="background:%s;'
                  'border-radius:4px;font-size:8px;line-height:8px;'
                  'mso-line-height-rule:exactly;">&nbsp;</td></tr></table>')
        if dixiemes < 0:
            gauche = modele % (largeur, "right", C_VERT, C_VERT)
        else:
            droite = modele % (largeur, "left", C_ROUGE, C_ROUGE)
    # Les cellules vides gardent 8 px de haut, pour que le trait central
    # soit visible sur toutes les lignes.
    moitie = ('<td width="50%%" height="8" style="font-size:1px;'
              'line-height:8px;mso-line-height-rule:exactly;">%s</td>')
    trait = ('<td width="2" bgcolor="%s" style="background:%s;font-size:1px;'
             'line-height:8px;mso-line-height-rule:exactly;">&nbsp;</td>'
             % (C_FILET, C_FILET))
    return (ouvrir_table() + "<tr>" + moitie % gauche + trait
            + moitie % droite + "</tr></table>")


def echelle_ruptures(liste_taux):
    """Taux (en %) correspondant a une barre pleine : le nombre pair
    immediatement superieur au plus haut taux affiche (12 % si le plus
    haut est 10,7 %, comme dans la maquette). L'echelle est commune a
    tous les carburants et a toutes les zones : les barres se comparent
    entre elles."""
    plus_haut = max([t for t in liste_taux if t is not None] or [0])
    return 2.0 * (int(plus_haut // 2) + 1)


def barre_rupture(taux, echelle, couleur):
    """Barre horizontale d'un taux de rupture, sur une piste grise."""
    interieur = "&nbsp;"
    if taux and echelle:
        largeur = min(100, int(round(100.0 * taux / echelle)))
        if largeur > 0:
            interieur = (
                '<table role="presentation" width="%d%%" cellpadding="0" '
                'cellspacing="0" border="0"><tr><td height="12" bgcolor="%s" '
                'style="background:%s;border-radius:5px;font-size:12px;'
                'line-height:12px;mso-line-height-rule:exactly;">&nbsp;</td>'
                '</tr></table>' % (largeur, couleur, couleur))
    return (ouvrir_table(' bgcolor="%s" style="background:%s;border-radius:5px;"'
                         % (C_FOND, C_FOND))
            + '<tr><td height="12" style="font-size:1px;line-height:12px;'
              'mso-line-height-rule:exactly;">' + interieur
            + "</td></tr></table>")


def date_longue(jour):
    """'2026-10-20' -> 'mardi 20 octobre 2026'."""
    return "%s %s" % (date_francaise(jour), jour[:4])


def dans_la_phrase(libelle):
    """Libelle d'un carburant au fil d'une phrase : "Gazole" devient
    "gazole" ; les sigles ("SP95-E10", "GPL") restent tels quels."""
    if libelle[1:] == libelle[1:].lower():
        return libelle.lower()
    return libelle


def ruptures_du_jour(table, jour, cle):
    """Pour le departement : (ruptures du jour, ruptures de la veille ou
    None), ou None si les ruptures n'ont pas ete comptees ce jour."""
    actuel = table.get((jour, DEPARTEMENT, cle + SUFFIXE_RUPTURE))
    if actuel is None:
        return None
    veille = (datetime.strptime(jour, "%Y-%m-%d").date()
              - timedelta(days=1)).isoformat()
    ancien = table.get((veille, DEPARTEMENT, cle + SUFFIXE_RUPTURE))
    return (int(round(actuel[0])),
            int(round(ancien[0])) if ancien else None)


def pluriel(nombre, mot):
    return "%d %s%s" % (nombre, mot, "s" if nombre > 1 else "")


def texte_apercu(jour, table):
    """Phrase que les messageries affichent sous l'objet, avant ouverture
    du courriel (preheader). Exemple : "Gazole 2,373 €/L (−0,4 c sur
    1 jour) · SP95-E10 2,163 €/L (−1,1 c) · ruptures : 13 stations en
    gazole, 9 en SP95-E10"."""
    morceaux = []
    precision = " sur 1 jour"      # ecrit une seule fois, a la 1re variation
    for cle, libelle in CARBURANTS:
        departemental = table.get((jour, DEPARTEMENT, cle))
        if not departemental:
            continue
        morceau = "%s %s €/L" % (libelle, euros(departemental[0]))
        sens, centimes, _ = decomposer_variation(
            variation(table, jour, DEPARTEMENT, cle, 1))
        if sens == 0:
            morceau += " (stable%s)" % precision
            precision = ""
        elif sens is not None:
            morceau += " (%s%s c%s)" % ("+" if sens > 0 else MOINS,
                                        centimes, precision)
            precision = ""
        morceaux.append(morceau)

    ruptures = []
    for cle, libelle in CARBURANTS:
        compte = ruptures_du_jour(table, jour, cle)
        if compte is None:
            continue
        if ruptures:
            ruptures.append("%d en %s" % (compte[0], dans_la_phrase(libelle)))
        else:
            ruptures.append("%s en %s" % (pluriel(compte[0], "station"),
                                          dans_la_phrase(libelle)))
    if ruptures:
        morceaux.append("ruptures : " + ", ".join(ruptures))
    return " · ".join(morceaux)


def carte_carburant(jour, table, cle, libelle):
    """Carte "L'essentiel" d'un carburant : prix et variations du
    departement."""
    departemental = table.get((jour, DEPARTEMENT, cle))
    if departemental:
        prix = ('%s<span style="font-size:14px;font-weight:500;color:%s;">'
                ' €/L</span>' % (euros(departemental[0]), C_ARDOISE))
        jour1, _ = pastille_variation(
            variation(table, jour, DEPARTEMENT, cle, 1), 12)
        jour7, _ = pastille_variation(
            variation(table, jour, DEPARTEMENT, cle, 7), 12)
        # Espace ordinaire apres la pastille : sur un ecran tres etroit,
        # "1 jour" peut passer a la ligne au lieu d'elargir la carte.
        bas = "%s 1&nbsp;jour<br>%s 7&nbsp;jours" % (jour1, jour7)
    else:
        prix = "n.d."
        bas = "données insuffisantes"
    return (ouvrir_table(' bgcolor="%s" style="background:%s;border-radius:14px;"'
                         % (C_CARTE, C_CARTE))
            + '<tr><td class="vc-boite" style="padding:16px 16px 14px;'
              'font-family:%s;">' % POLICE
            + '<div style="font-size:13px;line-height:18px;font-weight:700;'
              'color:%s;">%s</div>' % (C_BLEU, echapper(libelle))
            + '<div class="vc-prix" style="font-size:32px;line-height:40px;'
              'font-weight:700;color:%s;white-space:nowrap;">%s</div>'
            % (C_ENCRE, prix)
            + '<div style="padding-top:6px;font-size:12px;line-height:26px;'
              'color:%s;">%s</div>' % (C_ARDOISE, bas)
            + "</td></tr></table>")


def bloc_essentiel(jour, table):
    """Haut du courriel : une carte par carburant, puis l'encadre des
    ruptures."""
    lignes = ['<tr><td style="padding:0 5px 10px;">%s</td></tr>'
              % surtitre("L’essentiel")]
    # Deux cartes par rangee ; un troisieme carburant passerait dessous.
    for debut in range(0, len(CARBURANTS), 2):
        paire = CARBURANTS[debut:debut + 2]
        cellules = "".join(
            '<td width="50%%" valign="top" style="padding:0 5px;">%s</td>'
            % carte_carburant(jour, table, cle, libelle)
            for cle, libelle in paire)
        if len(paire) == 1:
            cellules += '<td width="50%" style="padding:0 5px;">&nbsp;</td>'
        lignes.append('<tr><td style="padding:%s 0 0;">%s<tr>%s</tr></table>'
                      '</td></tr>' % ("0" if debut == 0 else "10px",
                                      ouvrir_table(), cellules))

    morceaux = []
    for cle, libelle in CARBURANTS:
        compte = ruptures_du_jour(table, jour, cle)
        if compte is None:
            continue
        morceau = "%s %s" % (echapper(dans_la_phrase(libelle)),
                             pluriel(compte[0], "station"))
        taux = taux_rupture(table, jour, DEPARTEMENT, cle)
        if taux is not None:
            morceau += " (%s)" % pourcent(taux).replace(" ", "&nbsp;")
        morceaux.append(morceau)
    if morceaux:
        lignes.append(
            '<tr><td style="padding:10px 5px 0;">'
            + ouvrir_table(' bgcolor="%s" style="background:%s;border-radius:12px;"'
                           % (C_CREME, C_CREME))
            + '<tr><td style="padding:11px 14px;font-family:%s;font-size:13px;'
              'line-height:19px;color:%s;"><span style="color:%s;">●</span>'
              '&nbsp;<b>Ruptures déclarées</b> : %s</td></tr></table></td></tr>'
            % (POLICE, C_ENCRE, C_ROUGE, ", ".join(morceaux)))
    return lignes


def ligne_comparaison(jour, table, cle, libelle, zone, principal=False):
    """Ligne du tableau des prix : departement, region ou France."""
    valeur = table.get((jour, zone, cle))
    poids = 700 if principal else 500
    filet = "border-top:1px solid %s;" % C_FILET
    cellules = ['<td style="padding:10px 6px 10px 0;%sfont-family:%s;'
                'font-size:14px;line-height:18px;font-weight:%d;color:%s;">'
                '%s</td>' % (filet, POLICE, poids, C_ENCRE, echapper(libelle))]
    if not valeur:
        cellules.append('<td align="right" style="padding:10px 6px;%s'
                        'font-family:%s;font-size:15px;font-weight:%d;color:%s;'
                        'white-space:nowrap;">n.d.</td>'
                        % (filet, POLICE, poids, C_GRIS))
        cellules.append('<td style="%s">&nbsp;</td><td style="%s">&nbsp;</td>'
                        % (filet, filet))
        return "<tr>" + "".join(cellules) + "</tr>"

    cellules.append('<td align="right" style="padding:10px 6px;%sfont-family:%s;'
                    'font-size:15px;font-weight:%d;color:%s;white-space:nowrap;">'
                    '%s</td>' % (filet, POLICE, poids, C_ENCRE, euros(valeur[0])))
    for recul in (1, 7):
        etiquette, pourcentage = pastille_variation(
            variation(table, jour, zone, cle, recul))
        dessous = ""
        if pourcentage:
            dessous = ('<div style="font-size:11px;line-height:15px;color:%s;'
                       'padding-top:2px;">%s</div>' % (C_GRIS, pourcentage))
        cellules.append('<td align="right" style="padding:8px 0 8px 6px;%s'
                        'font-family:%s;">%s%s</td>'
                        % (filet, POLICE, etiquette, dessous))
    return "<tr>" + "".join(cellules) + "</tr>"


def tableau_comparaison(jour, table, cle):
    """Prix du departement, de la region et de la France, avec leurs
    variations sur 1 et 7 jours. Memes regles que bloc_comparaison()."""
    lignes = ['<tr><td style="padding:6px 0;">&nbsp;</td>'
              '<td align="right" style="padding:6px;">%s</td>'
              '<td align="right" style="padding:6px 0 6px 6px;">%s</td>'
              '<td align="right" style="padding:6px 0 6px 6px;">%s</td></tr>'
              % (surtitre("Prix"), surtitre("1&nbsp;jour"),
                 surtitre("7&nbsp;jours"))]
    lignes.append(ligne_comparaison(jour, table, cle, NOM_DEPARTEMENT,
                                    DEPARTEMENT, principal=True))
    if not (table.get((jour, ZONE_REGION, cle)) or table.get((jour, "FRANCE", cle))):
        lignes.append('<tr><td colspan="4" style="padding:10px 0;'
                      'border-top:1px solid %s;font-family:%s;font-size:13px;'
                      'line-height:18px;font-style:italic;color:%s;">'
                      'Comparaison régionale et nationale indisponible ce jour.'
                      '</td></tr>' % (C_FILET, POLICE, C_ARDOISE))
    else:
        lignes.append(ligne_comparaison(jour, table, cle, LIBELLE_REGION, ZONE_REGION))
        lignes.append(ligne_comparaison(jour, table, cle, LIBELLE_FRANCE_COURT,
                                        "FRANCE"))
    return ouvrir_table() + "\n".join(lignes) + "</table>"


def ligne_zone_courriel(jour, table, cle, zone, couleur, ecart, plus_grand):
    """Ligne d'un arrondissement ou d'un type de commune : nom, nombre de
    stations, barre d'ecart, prix moyen, ecart a la moyenne du
    departement. Une zone qui compte trop peu de stations (moins de
    MIN_STATIONS ; aucune, pour un arrondissement) n'a pas de moyenne :
    elle est affichee "n.d."."""
    valeur = table.get((jour, zone, cle))
    filet = "border-top:1px solid %s;" % C_FILET
    if valeur:
        sous_titre = "%s station%s" % (
            echapper(valeur[1]), "" if str(valeur[1]) == "1" else "s")
        prix, couleur_prix = euros(valeur[0]), C_ENCRE
        texte, couleur_texte = texte_ecart(ecart)
    else:
        sous_titre = ("aucune station" if zone in ARRONDISSEMENTS
                      else "moins de %d stations" % MIN_STATIONS)
        prix, couleur_prix = "n.d.", C_GRIS
        texte, couleur_texte = "&nbsp;", C_GRIS
        ecart = None
    return (
        "<tr>"
        '<td style="padding:7px 8px 7px 0;%sfont-family:%s;font-size:14px;'
        'line-height:18px;color:%s;white-space:nowrap;"><span style="color:%s;'
        'font-size:13px;">●</span>&nbsp;%s<div style="padding-left:17px;'
        'color:%s;font-size:11px;line-height:14px;">%s</div></td>'
        % (filet, POLICE, C_ENCRE, couleur, echapper(AFFICHAGE.get(zone, zone)),
           C_GRIS, sous_titre)
        + '<td width="28%%" style="padding:7px 4px;%s">%s</td>'
        % (filet, barre_ecart(ecart, plus_grand))
        + '<td align="right" style="padding:7px 4px 7px 6px;%sfont-family:%s;'
          'font-size:14px;font-weight:700;color:%s;white-space:nowrap;">%s</td>'
        % (filet, POLICE, couleur_prix, prix)
        + '<td align="right" width="52" style="padding:7px 0 7px 4px;%s'
          'font-family:%s;font-size:12px;font-weight:700;color:%s;'
          'white-space:nowrap;">%s</td>' % (filet, POLICE, couleur_texte, texte)
        + "</tr>")


def types_du_jour(jour, table):
    """Vrai si les chiffres par type de station ont ete calcules ce jour
    (enseignes.csv present et couverture suffisante)."""
    return any((jour, zone, cle) in table
               or (jour, zone, cle + SUFFIXE_RUPTURE) in table
               for zone in ZONES_TYPES for cle, _ in CARBURANTS)


def tableau_zones_courriel(jour, table, cle):
    """Arrondissements, types de commune et, s'ils sont disponibles,
    types de station, avec l'ecart de chacun a la moyenne du departement.
    Les barres des trois rubriques sont a la meme echelle.

    L'ecart est calcule sur les prix arrondis tels qu'affiches : le
    lecteur qui soustrait 2,373 de 2,357 retombe exactement sur
    -1,6 c."""
    rubriques = [
        ("Par arrondissement", ARRONDISSEMENTS, PASTILLES_ARRONDISSEMENTS),
        ("Par type de commune", CATEGORIES, PASTILLES_CATEGORIES)]
    if types_du_jour(jour, table):
        rubriques.append(("Par type de station", ZONES_TYPES, PASTILLES_TYPES))

    reference = millimes(table[(jour, DEPARTEMENT, cle)][0])
    ecarts = {}
    for _, zones, _ in rubriques:
        for zone in zones:
            valeur = table.get((jour, zone, cle))
            if valeur:
                ecarts[zone] = millimes(valeur[0]) - reference
    plus_grand = max([abs(e) for e in ecarts.values()] or [0])

    lignes = []
    for titre, zones, couleurs in rubriques:
        if not zones:
            continue
        lignes.append('<tr><td colspan="4" style="padding:14px 0 4px;">%s</td></tr>'
                      % surtitre(titre))
        for rang, zone in enumerate(zones):
            lignes.append(ligne_zone_courriel(
                jour, table, cle, zone, couleurs[rang % len(couleurs)],
                ecarts.get(zone), plus_grand))
    lignes.append(
        '<tr><td colspan="4" style="padding:8px 0 0;font-family:%s;'
        'font-size:11px;line-height:16px;color:%s;"><span style="color:%s;'
        'font-weight:700;">%s moins cher</span> &nbsp;·&nbsp; écart à la '
        'moyenne du département &nbsp;·&nbsp; <span style="color:%s;'
        'font-weight:700;">plus cher %s</span></td></tr>'
        % (POLICE, C_GRIS, C_VERT_TEXTE, FLECHE_GAUCHE, C_ROUGE_TEXTE,
           FLECHE_DROITE))
    return ouvrir_table() + "\n".join(lignes) + "</table>"


def titre_section(titre, precision):
    """Titre de section, sous un filet epais."""
    return ('<tr><td style="padding:30px 5px 0;">' + ouvrir_table()
            + '<tr><td style="border-top:3px solid %s;padding-top:14px;'
              'font-family:%s;"><span style="font-size:21px;line-height:26px;'
              'font-weight:700;color:%s;">%s</span> <span style="font-size:13px;'
              'color:%s;">&nbsp;· %s</span></td></tr></table></td></tr>'
            % (C_ENCRE, POLICE, C_ENCRE, titre, C_GRIS, precision))


def bloc_carburant(jour, table, cle, libelle):
    """Section d'un carburant. Si le departement n'a pas de moyenne ce
    jour-la, la section se reduit a son titre, comme dans la version
    texte ("donnees insuffisantes")."""
    departemental = table.get((jour, DEPARTEMENT, cle))
    if not departemental:
        return [titre_section(echapper(libelle),
                              "données insuffisantes ce jour (moins de %d "
                              "stations)" % MIN_STATIONS)]
    return [
        titre_section(echapper(libelle), "moyenne sur %s stations du département"
                      % echapper(departemental[1])),
        '<tr><td style="padding:8px 5px 0;">%s</td></tr>'
        % tableau_comparaison(jour, table, cle),
        '<tr><td style="padding:6px 5px 0;">%s</td></tr>'
        % tableau_zones_courriel(jour, table, cle),
    ]


def ligne_rupture(libelle, taux, echelle, couleur, principal=False):
    valeur = (pourcent(taux).replace(" ", "&nbsp;") if taux is not None
              else "n.d.")
    return ('<tr><td width="74" style="padding:4px 8px 4px 0;font-family:%s;'
            'font-size:13px;font-weight:%d;color:%s;white-space:nowrap;">%s</td>'
            '<td style="padding:4px 0;">%s</td>'
            '<td width="58" align="right" style="padding:4px 0 4px 8px;'
            'font-family:%s;font-size:13px;font-weight:700;color:%s;'
            'white-space:nowrap;">%s</td></tr>'
            % (POLICE, 700 if principal else 500, C_ENCRE, echapper(libelle),
               barre_rupture(taux, echelle, couleur), POLICE,
               C_ENCRE if taux is not None else C_GRIS, valeur))


def ligne_rupture_type(jour, table, cle, zone, couleur, echelle):
    """Type de station dans la section des ruptures, sur deux lignes du
    tableau des barres : le nom, puis l'effectif ("4 sur 30"), la barre
    et le taux. Les barres occupent ainsi exactement la meme colonne, et
    la meme echelle, que celles du departement, de la region et de la
    France."""
    ligne = table.get((jour, zone, cle + SUFFIXE_RUPTURE))
    taux = taux_rupture(table, jour, zone, cle)
    if ligne:
        effectif = "%d&nbsp;sur&nbsp;%s" % (int(round(ligne[0])),
                                            echapper(ligne[1]))
    else:
        effectif = "n.d."
    valeur = (pourcent(taux).replace(" ", "&nbsp;") if taux is not None
              else "n.d.")
    return ('<tr><td colspan="3" style="padding:6px 0 0;font-family:%s;'
            'font-size:13px;line-height:17px;color:%s;"><span style="color:%s;'
            'font-size:12px;">●</span>&nbsp;%s</td></tr>'
            '<tr><td width="74" style="padding:2px 8px 4px 0;font-family:%s;'
            'font-size:11px;color:%s;white-space:nowrap;">%s</td>'
            '<td style="padding:2px 0 4px;">%s</td>'
            '<td width="58" align="right" style="padding:2px 0 4px 8px;'
            'font-family:%s;font-size:13px;font-weight:700;color:%s;'
            'white-space:nowrap;">%s</td></tr>'
            % (POLICE, C_ENCRE, couleur, echapper(AFFICHAGE.get(zone, zone)),
               POLICE, C_GRIS, effectif,
               barre_rupture(taux, echelle, C_ARDOISE), POLICE,
               C_ENCRE if taux is not None else C_GRIS, valeur))


def bloc_ruptures_courriel(jour, table):
    """Section des ruptures : nombre de stations du departement, evolution
    depuis la veille, part des stations comparee a la region et a la
    France, puis, s'ils sont disponibles, par type de station. Memes
    regles que bloc_ruptures()."""
    presents = []
    for cle, libelle in CARBURANTS:
        compte = ruptures_du_jour(table, jour, cle)
        if compte is not None:
            presents.append((cle, libelle, compte))
    if not presents:
        return []

    avec_types = types_du_jour(jour, table)
    zones_echelle = [DEPARTEMENT, ZONE_REGION, "FRANCE"]
    if avec_types:
        zones_echelle += ZONES_TYPES
    echelle = echelle_ruptures(
        [taux_rupture(table, jour, zone, cle)
         for cle, _, _ in presents for zone in zones_echelle])
    precision = ("temporaires, déclarées par les stations" if RUPTURES_TYPEES
                 else "déclarées par les stations (type non précisé)")
    lignes = [titre_section("Ruptures d’approvisionnement", precision)]

    for rang, (cle, libelle, (nombre, hier)) in enumerate(presents):
        evolution = ""
        if hier is not None:
            difference = nombre - hier
            if difference < 0:
                evolution = pastille("▼ %d depuis hier" % -difference,
                                     C_VERT_FOND, C_VERT_TEXTE)
            elif difference > 0:
                evolution = pastille("▲ %d depuis hier" % difference,
                                     C_ROUGE_FOND, C_ROUGE_TEXTE)
            else:
                evolution = pastille("= comme hier", C_CARTE, C_ARDOISE)
        rappel = "hier : %s" % (hier if hier is not None else "n.d.")

        barres = [ligne_rupture(NOM_DEPARTEMENT,
                                taux_rupture(table, jour, DEPARTEMENT, cle),
                                echelle, C_ROUGE, principal=True)]
        taux_aura = taux_rupture(table, jour, ZONE_REGION, cle)
        taux_france = taux_rupture(table, jour, "FRANCE", cle)
        if taux_aura is not None or taux_france is not None:
            barres.append(ligne_rupture(LIBELLE_REGION_COURT, taux_aura,
                                        echelle, C_LAVANDE))
            barres.append(ligne_rupture(LIBELLE_FRANCE_MINI, taux_france,
                                        echelle, C_GRIS))
        if avec_types:
            barres.append('<tr><td colspan="3" style="padding:12px 0 0;">%s'
                          '</td></tr>' % surtitre("Par type de station · %s"
                                                  % echapper(NOM_DEPARTEMENT)))
            barres += [ligne_rupture_type(jour, table, cle, zone,
                                          PASTILLES_TYPES[rang % len(PASTILLES_TYPES)],
                                          echelle)
                       for rang, zone in enumerate(ZONES_TYPES)]

        lignes.append(
            '<tr><td style="padding:%s 5px 16px;">' % ("12px" if rang == 0 else "0")
            + '<div style="font-family:%s;font-size:14px;line-height:22px;'
              'color:%s;"><b>%s</b> · %s en rupture&nbsp; %s</div>'
            % (POLICE, C_ENCRE, echapper(libelle), pluriel(nombre, "station"),
               evolution)
            + '<div style="font-family:%s;font-size:11px;line-height:16px;'
              'color:%s;padding:2px 0 8px;">%s · part des stations distribuant '
              'ce carburant</div>' % (POLICE, C_GRIS, rappel)
            + ouvrir_table() + "\n".join(barres) + "</table></td></tr>")
    return lignes


def bloc_pied(osm=False):
    """Sources, methode, signature et desinscription. Si osm est vrai
    (rubriques par type de station publiees), la mention exigee par la
    licence ODbL d'OpenStreetMap est ajoutee aux sources."""
    signature = (SIGNATURE_COURRIEL if SIGNATURE_COURRIEL is not None
                 else SIGNATURE)
    mention_osm = (" · types de station : © contributeurs OpenStreetMap"
                   if osm else "")
    morceaux = [echapper(m) for m in (signature, MENTION_COURRIEL) if m]
    ligne_signature = ""
    if morceaux:
        ligne_signature = ('<span style="color:%s;">%s</span><br>'
                           % (C_ARDOISE, " · ".join(morceaux)))
    return ('<tr><td class="vc-bord" style="padding:16px 26px 0;'
            'font-family:%s;font-size:11px;line-height:17px;color:%s;">'
            'Source : ministère de l’Économie, data.economie.gouv.fr (prix '
            'déclarés par les stations) · zonage INSEE en aires d’attraction '
            'des villes%s. Moyennes simples, non pondérées par les volumes '
            'vendus ; prix de plus de %d jours et valeurs aberrantes écartés. '
            'Moyenne nationale : %s. Les chiffres indiquent des tendances.'
            '<br><br>%sPour ne plus recevoir ce bulletin, répondez simplement '
            'à ce message.</td></tr>'
            % (POLICE, C_GRIS, mention_osm, FRAICHEUR_MAX_JOURS, LIBELLE_FRANCE,
               ligne_signature))


def page_bulletin(jour, table):
    """Page HTML complete du courriel, nouvelle mise en forme."""
    contenu = bloc_essentiel(jour, table)
    for cle, libelle in CARBURANTS:
        contenu += bloc_carburant(jour, table, cle, libelle)
    contenu += bloc_ruptures_courriel(jour, table)

    filet_tricolore = "".join(
        '<td width="%s" height="5" bgcolor="%s" style="background:%s;'
        'font-size:5px;line-height:5px;mso-line-height-rule:exactly;">&nbsp;</td>'
        % (largeur, couleur, couleur)
        for largeur, couleur in (("34%", C_LAVANDE), ("33%", C_JAUNE),
                                 ("33%", C_ROUGE)))

    valeurs = {
        "titre": echapper("%s · %s · %s" % (TITRE_COURRIEL, NOM_DEPARTEMENT,
                                            date_longue(jour))),
        "apercu": echapper(texte_apercu(jour, table)),
        "surtitre": echapper(TITRE_COURRIEL),
        "nom": echapper(NOM_DEPARTEMENT),
        "date": date_longue(jour),
        "filet": filet_tricolore,
        "contenu": "\n".join(contenu),
        "pied": bloc_pied(osm=types_du_jour(jour, table)),
        "table": ouvrir_table(),
        "police": POLICE, "fond": C_FOND, "bleu": C_BLEU, "jaune": C_JAUNE,
        "pale": C_BLEU_PALE,
    }
    # Les passages entre <!--[if mso]> et <![endif]--> ne sont lus que par
    # Outlook pour Windows : largeur fixe de 640 px (Outlook ignore
    # max-width) et police Arial (sinon Outlook peut afficher Times New
    # Roman quand Marianne n'est pas installee).
    # Les blocs @media resserrent les marges sur les telephones etroits
    # (moins de 400 px, par exemple 360 px sur de nombreux Samsung) et
    # reduisent les grands prix sous 350 px ; les messageries qui les
    # ignorent gardent la presentation normale.
    return """<!DOCTYPE html>
<html lang="fr" xmlns:o="urn:schemas-microsoft-com:office:office"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="x-apple-disable-message-reformatting">
<meta name="format-detection" content="telephone=no,date=no,address=no,email=no,url=no">
<meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light">
<title>%(titre)s</title>
<!--[if mso]><xml><o:OfficeDocumentSettings><o:PixelsPerInch>96</o:PixelsPerInch></o:OfficeDocumentSettings></xml>
<style>body,table,td,div,span,b{font-family:Arial,Helvetica,sans-serif !important;}</style><![endif]-->
<style>
@media only screen and (max-width:400px){
.vc-marge{padding-left:6px !important;padding-right:6px !important;}
.vc-carte{padding-left:14px !important;padding-right:14px !important;}
.vc-bord{padding-left:18px !important;padding-right:18px !important;}
.vc-boite{padding-left:12px !important;padding-right:12px !important;}
}
@media only screen and (max-width:350px){
.vc-prix{font-size:26px !important;line-height:34px !important;}
}
</style>
<style>a[x-apple-data-detectors]{color:inherit !important;text-decoration:none !important;}</style>
</head>
<body style="margin:0;padding:0;background:%(fond)s;">
<div style="display:none;max-height:0;overflow:hidden;mso-hide:all;font-size:1px;line-height:1px;color:%(fond)s;opacity:0;">%(apercu)s</div>
<table role="presentation" width="100%%" cellpadding="0" cellspacing="0" border="0" bgcolor="%(fond)s" style="background:%(fond)s;">
<tr><td class="vc-marge" align="center" style="padding:20px 10px 28px;">
<!--[if mso]><table role="presentation" width="640" align="center" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->
<table role="presentation" width="100%%" cellpadding="0" cellspacing="0" border="0" style="max-width:640px;width:100%%;">
<tr><td class="vc-bord" bgcolor="%(bleu)s" style="background:%(bleu)s;border-radius:16px 16px 0 0;padding:22px 26px 20px;font-family:%(police)s;">
<div style="font-size:11px;line-height:16px;font-weight:700;letter-spacing:2px;text-transform:uppercase;color:%(jaune)s;">%(surtitre)s</div>
<div style="font-size:30px;line-height:36px;font-weight:700;color:#FFFFFF;padding-top:4px;">%(nom)s</div>
<div style="font-size:14px;line-height:20px;color:%(pale)s;">Bulletin du %(date)s</div></td></tr>
<tr><td style="font-size:1px;line-height:5px;">%(table)s<tr>%(filet)s</tr></table></td></tr>
<tr><td class="vc-carte" bgcolor="#FFFFFF" style="background:#FFFFFF;border-radius:0 0 16px 16px;padding:24px 21px 26px;">
%(table)s
%(contenu)s
</table></td></tr>
%(pied)s
</table>
<!--[if mso]></td></tr></table><![endif]-->
</td></tr></table>
</body></html>
""" % valeurs


def construire_page(message_html, jour, table, essai=False):
    """(page HTML, images jointes) du courriel.

    Habillage Valtod par defaut. S'il echoue (bibliotheque de dessin
    absente, erreur imprevue...), le bulletin part avec la presentation
    precedente et un avertissement ; en mode essai, l'erreur est signalee."""
    if table is not None and FORMAT_COURRIEL == "valtod":
        try:
            from habillage import carburants as habillage_valtod
            maintenant = datetime.now(PARIS)
            return habillage_valtod.construire(
                sys.modules[__name__], jour, table,
                "%d h %02d" % (maintenant.hour, maintenant.minute))
        except Exception as err:
            if essai:
                raise
            print("::warning title=Habillage Valtod impossible::%s ; le "
                  "bulletin part avec la presentation precedente."
                  % type(err).__name__)
            traceback.print_exc(file=sys.stdout)
    return construire_page_precedente(message_html, jour, table, essai), {}


def construire_page_precedente(message_html, jour, table, essai=False):
    """Presentation d'avant l'habillage Valtod.

    Nouvelle mise en forme, sauf si parametres.json demande l'ancienne
    ("format_courriel": "simple"). Si la nouvelle mise en forme echoue,
    pour quelque raison que ce soit, le courriel part avec l'ancienne :
    les destinataires recoivent toujours leur bulletin. En mode essai,
    l'erreur est au contraire signalee franchement (l'execution echoue),
    pour etre corrigee avant la bascule."""
    if table is None or FORMAT_COURRIEL == "simple":
        return page_courriel(message_html)
    try:
        return page_bulletin(jour, table)
    except Exception:
        if essai:
            raise
        print("ATTENTION : nouvelle mise en forme impossible, le courriel "
              "part avec l'ancienne. Detail de l'erreur :")
        traceback.print_exc(file=sys.stdout)
        return page_courriel(message_html)


def nom_secret_motdepasse():
    """Nom de la variable qui contient le mot de passe d'envoi."""
    return ENVOI["secret_motdepasse"] if ENVOI else "SMTP_MOTDEPASSE"


def parametres_smtp():
    """(serveur, port brut, utilisateur, mot de passe) du courriel.

    Avec un bloc "envoi" : serveur, port et adresse du bloc, mot de passe
    lu dans le secret qu'il nomme. Les variables SMTP_SERVEUR et SMTP_PORT,
    si elles existent, l'emportent (elles ne servent qu'aux essais).
    Gmail : mot de passe d'application, espaces retires. Autres serveurs :
    mot de passe de la boite pris tel quel (blancs de debut et de fin
    seulement retires)."""
    if ENVOI:
        serveur = (os.environ.get("SMTP_SERVEUR", "").strip()
                   or str(ENVOI["serveur"]).strip())
        port_brut = (os.environ.get("SMTP_PORT", "").strip()
                     or str(ENVOI["port"]))
        utilisateur = str(ENVOI["identifiant"]).strip()
        brut = os.environ.get(ENVOI["secret_motdepasse"], "")
    else:
        serveur = os.environ.get("SMTP_SERVEUR", "").strip() or SMTP_SERVEUR_DEFAUT
        port_brut = os.environ.get("SMTP_PORT", "").strip() or SMTP_PORT_DEFAUT
        utilisateur = (os.environ.get("SMTP_UTILISATEUR", "").strip()
                       or SMTP_UTILISATEUR_DEFAUT)
        brut = os.environ.get("SMTP_MOTDEPASSE", "")
    if serveur == "smtp.gmail.com":
        motdepasse = re.sub(r"\s", "", brut)
    else:
        motdepasse = brut.strip()
    return serveur, port_brut, utilisateur, motdepasse


def lire_destinataires(essai=False):
    """Liste des destinataires : variable COURRIEL_DESTINATAIRES ou, en mode
    essai, variable COURRIEL_TEST seulement.

    Separateurs acceptes : virgule, point-virgule, espace ou retour a la
    ligne (un retour a la ligne colle par megarde dans le secret faisait
    autrefois planter le programme)."""
    if essai:
        brut = os.environ.get("COURRIEL_TEST", "")
    else:
        brut = os.environ.get("COURRIEL_DESTINATAIRES", "")
    return [d for d in re.split(r"[,;\s]+", brut) if d]


def envoyer_courriel(message_html, jour, table=None, essai=False):
    """Expedie le bulletin par courriel. Renvoie True s'il est parti,
    False sinon (la cause est ecrite dans le journal).

    En mode essai, seule l'adresse d'essai est servie : la liste des
    vrais destinataires n'est meme pas consultee.
    """
    serveur, port_brut, utilisateur, motdepasse = parametres_smtp()
    destinataires = lire_destinataires(essai)
    if ENVOI:
        expediteur = utilisateur        # l'adresse du bloc, toujours
    else:
        expediteur = os.environ.get("COURRIEL_EXPEDITEUR", "").strip() or utilisateur

    if not motdepasse:
        print("Courriel : variable %s vide ou absente." % nom_secret_motdepasse())
        return False
    if not destinataires:
        print("Courriel : aucun destinataire (variable %s vide ou absente)."
              % ("COURRIEL_TEST" if essai else "COURRIEL_DESTINATAIRES"))
        return False

    try:
        port = int(port_brut)
    except ValueError:
        print("Courriel : SMTP_PORT invalide (%s)." % port_brut)
        return False

    courriel = EmailMessage()
    objet = OBJET_COURRIEL % (NOM_DEPARTEMENT, date_francaise(jour))
    objet = os.environ.get("OBJET_PREFIXE", "") + objet
    if essai:
        objet = "[ESSAI] " + objet
    courriel["Subject"] = objet
    if ENVOI:
        nom_affiche = str(ENVOI["nom_affiche"]).replace("{numero}", DEPARTEMENT)
    else:
        nom_affiche = NOM_EXPEDITEUR or "Veille carburants %s" % NOM_DEPARTEMENT
    courriel["From"] = formataddr((nom_affiche, expediteur))
    if ENVOI and ENVOI.get("repondre_a"):
        courriel["Reply-To"] = ENVOI["repondre_a"]
    # Destinataires en copie cachee : aucun ne voit l'adresse des autres.
    courriel["To"] = expediteur
    courriel["Bcc"] = ", ".join(destinataires)
    courriel["Date"] = formatdate(localtime=True)
    courriel["Message-ID"] = make_msgid(domain=utilisateur.split("@")[-1])
    if SIGNATURE:
        # Filet de separation puis signature, sous la mention de la source.
        message_html = "%s\n\n<i>——————————</i>\n%s" % (
            message_html, echapper(SIGNATURE))
    # Version texte brut : le bulletin en texte suivi, sans balises.
    courriel.set_content(texte_brut(message_html))
    # Version mise en forme : construite a partir des chiffres du jour.
    page, images = construire_page(message_html, jour, table, essai)
    courriel.add_alternative(page, subtype="html")
    for nom, contenu in images.items():      # images affichees dans la page
        courriel.get_payload()[1].add_related(
            contenu, "image", "jpeg", cid="<%s@valtod.fr>" % nom,
            disposition="inline", filename=nom + ".jpg")

    # Gmail coupe l'affichage au-dela de 102 Ko de HTML ("Message
    # tronque") : la taille est notee a chaque envoi.
    taille_page = len(page.encode("utf-8")) / 1024.0
    taille_totale = len(courriel.as_bytes()) / 1024.0
    print("Courriel : partie HTML de %.1f Ko, message complet de %.1f Ko."
          % (taille_page, taille_totale))
    if taille_page > SEUIL_TAILLE_KO:
        print("ATTENTION : courriel proche de la limite de 102 Ko au-dela "
              "de laquelle Gmail le tronque.")
    if essai:
        # Copie locale, utile pour examiner la page en cas de doute.
        with open("courriel-essai.html", "w", encoding="utf-8") as fh:
            fh.write(page)

    contexte = ssl.create_default_context()
    try:
        if port == 465:
            connexion = smtplib.SMTP_SSL(serveur, port, timeout=30,
                                         context=contexte)
        else:
            connexion = smtplib.SMTP(serveur, port, timeout=30)
            connexion.starttls(context=contexte)
        with connexion:
            connexion.login(utilisateur, motdepasse)
            if ENVOI:
                # Remis aux seuls destinataires : l'adresse d'expedition,
                # en "A" pour la forme, n'en recoit pas de copie.
                connexion.send_message(courriel, from_addr=expediteur,
                                       to_addrs=destinataires)
            else:
                connexion.send_message(courriel)
        print("Courriel expedie a %d destinataire(s), depuis %s par %s."
              % (len(destinataires), expediteur, serveur))
        return True
    except smtplib.SMTPAuthenticationError:
        if serveur == "smtp.gmail.com":
            print("Courriel : authentification refusee. Il faut un mot de "
                  "passe d'application, pas le mot de passe habituel du compte.")
        else:
            print("::error title=Mot de passe refuse::%s refuse "
                  "l'identification de %s. Verifier le secret %s."
                  % (serveur, expediteur, nom_secret_motdepasse()))
    except smtplib.SMTPRecipientsRefused as err:
        # Nombre seulement : aucune adresse de lecteur dans le journal.
        print("Courriel : %d destinataire(s) refuse(s)." % len(err.recipients))
    except smtplib.SMTPException as err:
        print("Courriel : erreur SMTP (%s)." % err)
    except OSError as err:
        print("Courriel : serveur injoignable (%s)." % err)
    return False


# ---------------------------------------------------------------------
#  6. Enchainement
# ---------------------------------------------------------------------

def calculer(stations, par_insee, par_nom):
    """Regroupe les stations par zone et calcule toutes les moyennes.

    Une station alimente plusieurs zones : son arrondissement et sa
    categorie INSEE. Renvoie (mesures, non_rattachees) ou mesures est un
    dictionnaire {(zone, carburant): (prix, nombre)}.
    """
    groupes = {DEPARTEMENT: list(stations)}
    for zone in ZONES:
        groupes[zone] = []

    non_rattachees = {}
    for station in stations:
        zones = trouver_zones(station, par_insee, par_nom)
        if not zones:
            ville = station.get("ville") or "(sans ville)"
            non_rattachees[ville] = non_rattachees.get(ville, 0) + 1
            continue
        for zone in zones:
            if zone in groupes:
                groupes[zone].append(station)

    mesures = {}
    for zone, lot in groupes.items():
        minimum = (MIN_STATIONS_ARRONDISSEMENT if zone in ARRONDISSEMENTS
                   else MIN_STATIONS)
        for cle, _ in CARBURANTS:
            moyenne, nb = prix_moyen(lot, cle, minimum)
            if moyenne is not None:
                mesures[(zone, cle)] = (moyenne, nb)

    return mesures, non_rattachees


def charger_enseignes():
    """Table {identifiant de station: famille d'enseigne}, lue dans
    enseignes.csv (ecrit chaque semaine par mettre_a_jour_enseignes.py a
    partir d'OpenStreetMap). Table vide si le fichier est absent : le
    releve quotidien n'interroge jamais OpenStreetMap."""
    if not os.path.exists(FICHIER_ENSEIGNES):
        return {}
    with open(FICHIER_ENSEIGNES, encoding="utf-8-sig", newline="") as fh:
        return {(l.get("id") or "").strip(): (l.get("famille") or "").strip()
                for l in csv.DictReader(fh, delimiter=";")}


def calculer_types_station(stations, champs):
    """Moyennes et ruptures par type de station (famille d'enseigne).

    Memes regles que pour les autres zones : prix_moyen() pour les prix,
    compter_ruptures() pour les ruptures. Renvoie (mesures, ruptures) au
    meme format que calculer() et calculer_comparaisons(), ou ({}, {}) si
    enseignes.csv est absent ou rattache moins de
    MIN_COUVERTURE_ENSEIGNES des stations du departement : les rubriques
    "Par type de station" sont alors simplement omises."""
    enseignes = charger_enseignes()
    if not enseignes:
        print("Types de station : fichier %s absent, rubriques omises."
              % FICHIER_ENSEIGNES)
        return {}, {}

    zone_de = dict(TYPES_STATION)
    groupes = {zone: [] for zone in ZONES_TYPES}
    for station in stations:
        famille = enseignes.get(str(station.get("id", "")).strip())
        if famille in zone_de:
            groupes[zone_de[famille]].append(station)

    rattachees = sum(len(lot) for lot in groupes.values())
    couverture = rattachees / len(stations) if stations else 0
    print("Types de station : %d stations sur %d rattachees (%.1f %%)."
          % (rattachees, len(stations), 100 * couverture))
    if couverture < MIN_COUVERTURE_ENSEIGNES:
        print("  couverture insuffisante (moins de %d %%) : rubriques omises."
              % round(100 * MIN_COUVERTURE_ENSEIGNES))
        return {}, {}

    mesures, ruptures = {}, {}
    for zone, lot in groupes.items():
        for cle, _ in CARBURANTS:
            moyenne, nb = prix_moyen(lot, cle)
            if moyenne is not None:
                mesures[(zone, cle)] = (moyenne, nb)
        for cle, valeurs in compter_ruptures(lot, champs).items():
            ruptures[(zone, cle)] = valeurs
    return mesures, ruptures


def calculer_comparaisons(stations_france, avec_ruptures=True):
    """Moyennes AURA et France, et ruptures du departement, d'AURA et de
    France. Renvoie (mesures, ruptures) ou ruptures est un dictionnaire
    {(zone, carburant): (en_rupture, distribuant)}."""
    groupes = {ZONE_REGION: [], "FRANCE": []}
    for station in stations_france:
        code = code_departement(station)
        if not est_metropole_hors_corse(code):
            continue
        groupes["FRANCE"].append(station)
        if code in DEPARTEMENTS_REGION:
            groupes[ZONE_REGION].append(station)

    print("%d stations en France metropolitaine hors Corse, dont %d en %s."
          % (len(groupes["FRANCE"]), len(groupes[ZONE_REGION]),
             LIBELLE_REGION_COURT))
    if len(groupes["FRANCE"]) < MIN_STATIONS_FRANCE:
        print("  echantillon national incomplet (moins de %d stations) : "
              "comparaisons non publiees." % MIN_STATIONS_FRANCE)
        return {}, {}, None

    mesures = {}
    for zone, lot in groupes.items():
        for cle, _ in CARBURANTS:
            moyenne, nb = prix_moyen(lot, cle)
            if moyenne is not None:
                mesures[(zone, cle)] = (moyenne, nb)

    if not avec_ruptures:
        return mesures, {}, {}

    champs = detecter_champs_rupture(stations_france)
    ruptures = {}
    for zone, lot in groupes.items():
        for cle, valeurs in compter_ruptures(lot, champs).items():
            ruptures[(zone, cle)] = valeurs
    return mesures, ruptures, champs


def deja_envoye(jour):
    """Vrai si le bulletin du jour est deja parti, d'apres
    etat-envoi.json ({"date": ..., "livres": ["courriel"]})."""
    if not os.path.exists(FICHIER_ETAT):
        return False
    try:
        with open(FICHIER_ETAT, encoding="utf-8") as fh:
            etat = json.load(fh)
    except (OSError, ValueError):
        return False
    return (isinstance(etat, dict) and etat.get("date") == jour
            and "courriel" in (etat.get("livres") or []))


def enregistrer_etat(jour):
    with open(FICHIER_ETAT, "w", encoding="utf-8") as fh:
        json.dump({"date": jour, "livres": ["courriel"]}, fh,
                  ensure_ascii=False, indent=2)
        fh.write("\n")


def controler_effectif(table, jour, ruptures):
    """Compare le nombre de stations du departement a celui du dernier
    releve connu. Renvoie un message d'anomalie, ou None si tout va bien
    (ou si aucun releve recent ne permet la comparaison).

    Le nombre compare est celui des stations distribuant le premier
    carburant suivi, enregistre chaque jour dans historique.csv."""
    cle = CARBURANTS[0][0]
    actuel = ruptures.get((DEPARTEMENT, cle), (0, 0))[1]
    reference = datetime.strptime(jour, "%Y-%m-%d").date()
    for recul in range(1, JOURS_REFERENCE + 1):
        veille = (reference - timedelta(days=recul)).isoformat()
        ligne = table.get((veille, DEPARTEMENT, cle + SUFFIXE_RUPTURE))
        if not ligne:
            continue
        try:
            ancien = int(float(ligne[1]))
        except (TypeError, ValueError):
            continue
        if ancien > 0 and actuel < PART_MIN_VEILLE * ancien:
            return ("Donnees incompletes : %d stations dans le departement, "
                    "contre %d le %s." % (actuel, ancien, veille))
        return None
    return None


def lire_arguments(arguments):
    """Renvoie (numero du departement, options)."""
    options = {a for a in arguments if a.startswith("--")}
    numeros = [a for a in arguments if not a.startswith("--")]
    inconnues = options - {"--essai", "--force", "--diagnostic"}
    if inconnues or len(numeros) != 1:
        raise SystemExit(
            "Usage : python releve.py <departement> [--essai | --force | "
            "--diagnostic]\nDepartements disponibles : %s."
            % ", ".join(departements_disponibles()))
    return numeros[0], options


def main(arguments=None):
    numero, options = lire_arguments(
        sys.argv[1:] if arguments is None else arguments)
    diagnostic = "--diagnostic" in options
    essai = "--essai" in options
    force = "--force" in options
    charger_parametres(numero)
    jour = datetime.now(PARIS).strftime("%Y-%m-%d")
    print("=== %s (%s) - releve du %s ===" % (NOM_DEPARTEMENT, DEPARTEMENT, jour))

    # Envoi reel : le bulletin du jour est-il deja parti ? La question est
    # posee avant le telechargement, pour qu'un lancement de rattrapage
    # inutile ne coute rien.
    if not (diagnostic or essai):
        if not force and deja_envoye(jour):
            print("Releve du %s deja envoye : rien a faire." % jour)
            return
    if not diagnostic:
        # Verifications avant le long telechargement des prix.
        serveur, _, utilisateur, motdepasse = parametres_smtp()
        if serveur == SERVEUR_EXEMPLE or not utilisateur:
            raise SystemExit("Bloc \"envoi\" du departement %s : indiquer votre "
                             "messagerie (departements/%s/parametres.json)."
                             % (DEPARTEMENT, DEPARTEMENT))
        if not motdepasse:
            raise SystemExit("Variable %s vide ou absente : rien n'est envoye "
                             "ni enregistre." % nom_secret_motdepasse())
        if not lire_destinataires(essai):
            raise SystemExit("Variable %s vide ou absente : rien n'est envoye "
                             "ni enregistre." % ("COURRIEL_TEST" if essai
                                                else "COURRIEL_DESTINATAIRES"))

    if essai:
        print("=== MODE ESSAI : courriel envoye uniquement a %s. "
              "Historique non enregistre. ===" % ", ".join(lire_destinataires(True)))

    par_insee, par_nom = charger_communes()
    print("%d communes chargees." % len(par_insee))

    stations_france = recuperer_france()
    stations = []
    if stations_france:
        print("%d stations recuperees pour toute la France."
              % len(stations_france))
        stations = [s for s in stations_france
                    if code_departement(s) == DEPARTEMENT]
    if not stations:
        # Repli : ancienne methode, departement seul.
        stations = recuperer_stations(DEPARTEMENT)
    print("%d stations dans le departement %s."
          % (len(stations), DEPARTEMENT))
    if not stations:
        raise SystemExit("Aucune station renvoyee.")

    comparaisons, ruptures, champs = {}, {}, None
    if stations_france:
        comparaisons, ruptures, champs = calculer_comparaisons(stations_france)
    if champs is None:
        champs = detecter_champs_rupture(stations)
    for cle, valeurs in compter_ruptures(stations, champs).items():
        ruptures[(DEPARTEMENT, cle)] = valeurs

    # Garde-fou : un departement ne perd pas un dixieme de ses stations
    # en une nuit. Si c'est ce que disent les donnees, elles sont
    # incompletes : on s'arrete avant tout envoi et tout enregistrement.
    table = charger_historique()
    anomalie = controler_effectif(table, jour, ruptures)
    if anomalie:
        if diagnostic:
            print("ATTENTION : " + anomalie)
        else:
            raise SystemExit(anomalie + " Rien n'est envoye ni enregistre ; "
                             "le prochain lancement retentera.")

    mesures, non_rattachees = calculer(stations, par_insee, par_nom)
    mesures.update(comparaisons)

    # Types de station (version HTML du courriel seulement). Un incident
    # ici ne doit jamais bloquer ni retarder le bulletin.
    try:
        mesures_types, ruptures_types = calculer_types_station(stations, champs)
        mesures.update(mesures_types)
        ruptures.update(ruptures_types)
    except Exception as err:
        print("Types de station : erreur (%s), rubriques omises." % err)

    if non_rattachees:
        total = sum(non_rattachees.values())
        print("ATTENTION : %d station(s) non rattachee(s) :" % total)
        for ville, nb in sorted(non_rattachees.items(), key=lambda x: -x[1]):
            print("   %s (%d)" % (ville, nb))
    else:
        print("Toutes les stations ont ete rattachees.")

    if diagnostic:
        print("\n--- Champs contenant \"rupture\" ou \"indisponible\" ---")
        presents = set()
        for st in stations:
            presents.update(st.keys())
        trouves = sorted(c for c in presents
                         if "rupture" in c or "indisponible" in c)
        print(", ".join(trouves) if trouves
              else "AUCUN. Liste complete : " + ", ".join(sorted(presents)))
        for (zone, cle), (n, d) in sorted(ruptures.items()):
            print("Ruptures %-8s %-7s : %d sur %d stations" % (zone, cle, n, d))

        print("\n--- Mode diagnostic : rien n'est envoye ni enregistre ---")
        for (zone, cle), (prix, nb) in sorted(mesures.items()):
            print("%-16s %-8s %s EUR  (%d stations)"
                  % (zone, cle, euros(prix), nb))
        return

    for (zone, cle), (prix, nb) in mesures.items():
        table[(jour, zone, cle)] = (prix, str(nb))
    # Pour les ruptures, la colonne "prix" porte le nombre de stations en
    # rupture et la colonne "stations" le nombre de stations distribuant
    # ce carburant : le rapport des deux donne le taux affiche.
    for (zone, cle), (en_rupture, distribuant) in ruptures.items():
        table[(jour, zone, cle + SUFFIXE_RUPTURE)] = (
            float(en_rupture), str(distribuant))

    message = rediger_message(jour, table)

    if essai:
        # Rien n'est enregistre : un essai ne doit pas faire croire au
        # lancement du matin que le bulletin du jour est deja parti.
        if not envoyer_courriel(message, jour, table, essai=True):
            raise SystemExit("Essai : le courriel n'est pas parti (voir les "
                             "lignes ci-dessus).")
        print("Essai termine. Rien n'a ete enregistre.")
        return

    if not envoyer_courriel(message, jour, table):
        # Rien n'est enregistre : le lancement suivant (rattrapage de
        # 7 h 59) retentera l'envoi complet.
        raise SystemExit("ECHEC D'ENVOI du courriel (%s) : rien n'est "
                         "enregistre, le prochain lancement retentera."
                         % NOM_DEPARTEMENT)

    # Le courriel est parti : on enregistre les chiffres du jour et le
    # fait que le bulletin est servi.
    enregistrer_historique(table)
    enregistrer_etat(jour)
    print("Releve du %s envoye (%s)." % (jour, NOM_DEPARTEMENT))


if __name__ == "__main__":
    main()
