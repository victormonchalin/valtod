# -*- coding: utf-8 -*-
"""Calcul des prix moyens et des ruptures de carburant : COPIE A L'IDENTIQUE
des fonctions de calcul de releve.py (dossier carburants,
commit 9922a52 du 21/12/2026).

Ce fichier ne lit jamais l'autre depot : il telecharge lui-meme le flux
national des prix (data.economie.gouv.fr, flux instantane v2, Licence
Ouverte 2.0) et applique exactement les memes filtres et la meme methode.

REGLE DE MAINTENANCE. Toute correction du calcul faite dans releve.py doit
etre reportee ici, et inversement : sinon les chiffres des deux bulletins
divergeront. Le test « identique a releve.py » des tests automatiques le
verifie (voir README, rubrique Carburants).

Seuls changements par rapport a releve.py : les fonctions d'affichage, de
courriel et de decoupage par zone ne sont pas reprises (le bulletin securite
civile n'utilise que le departement) ; DEPARTEMENT et FICHIER_HISTORIQUE sont
fixes par regler() au lieu de charger_parametres(). Le corps de chaque
fonction reprise est inchange, au caractere pres."""

import gzip
import json
import os
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import csv
from datetime import datetime, timedelta, timezone

# Departement traite et carnet de ses chiffres (historique.csv) : fixes
# par regler(), comme charger_parametres() le fait dans releve.py.
DEPARTEMENT = None
FICHIER_HISTORIQUE = None


def regler(departement, fichier_historique):
    global DEPARTEMENT, FICHIER_HISTORIQUE
    DEPARTEMENT = str(departement).strip()
    FICHIER_HISTORIQUE = fichier_historique


# =====================================================================
#  Copie de releve.py (reglages, puis fonctions dans l'ordre du fichier)
# =====================================================================

CARBURANTS = [
    ("gazole", "Gazole"),
    ("e10", "SP95-E10"),
]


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


BASE_API = (
    "https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/"
    "prix-des-carburants-en-france-flux-instantane-v2"
)
API = BASE_API + "/records"
# L'export renvoie tout le jeu de donnees en une requete. La pagination
# de /records est plafonnee a 10 000 lignes, soit a peu pres le nombre
# de stations en France : trop juste pour s'y fier.
API_EXPORT = BASE_API + "/exports/json"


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

