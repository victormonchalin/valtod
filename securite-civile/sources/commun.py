# -*- coding: utf-8 -*-
"""Outils communs a toutes les sources : resultat normalise, appels
Internet avec nouvelles tentatives, saisons, dates."""
import csv
import json
import math
import os
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")
AGENT = "valtod-securite-civile/1.0"
# Sources ajoutees le 29/12/2026 : nom neutre, sans adresse.
NEUTRE = {"User-Agent": "Mozilla/5.0 (compatible; bulletin-quotidien/1.0)"}

OK = "ok"
ND = "n.d."
HORS_SAISON = "hors saison"
SANS_OBJET = "sans objet"       # le risque ou la source n'existe pas dans ce territoire

# Violet et gris n'existent que dans la vigilance cyclonique des Antilles.
VERT, JAUNE, ORANGE, ROUGE, VIOLET, GRIS = range(6)
NOMS_NIVEAUX = ["vert", "jaune", "orange", "rouge", "violet", "gris"]
VIGILANCES = ["verte", "jaune", "orange", "rouge", "violette", "grise"]       # « vigilance violette »
# Du moins au plus grave : le gris (danger encore present apres le passage
# d'un cyclone) se place entre l'orange et le rouge.
GRAVITE = {VERT: 0, JAUNE: 1, ORANGE: 2, GRIS: 3, ROUGE: 4, VIOLET: 5}

_fuseau = PARIS


def regler_fuseau(nom=None):
    """Heure locale du territoire (« America/Martinique »...). Sans nom :
    heure de Paris. Toutes les dates lues ensuite sont dans ce fuseau."""
    global _fuseau
    _fuseau = ZoneInfo(nom) if nom else PARIS
    return _fuseau


def fuseau():
    return _fuseau


def pire(niveaux):
    """Niveau le plus grave d'une liste (None ignores), ou None."""
    connus = [n for n in niveaux if n is not None]
    return max(connus, key=GRAVITE.get) if connus else None


class SourceIndisponible(Exception):
    """La donnee attendue n'a pas ete recue, ou elle est inutilisable."""


@dataclass
class Resultat:
    """Ce que renvoie chaque source, quelle qu'elle soit.

    niveau : 0 vert, 1 jaune, 2 orange, 3 rouge (4 violet et 5 gris aux
             Antilles), None si la source n'a pas d'echelle de couleur.
    statut : "ok", "n.d." (attendu, non recu), "hors saison" ou "sans
             objet" (rubrique absente du bulletin : pas de mer en Savoie).
    heure  : date et heure de la donnee (pour le pied de page).
    detail : elements propres a la source, pour la mise en page.
    avertissements : anomalies partielles, signalees dans GitHub.
    """
    statut: str = OK
    niveau: Optional[int] = None
    texte: str = ""
    heure: Optional[datetime] = None
    detail: dict = field(default_factory=dict)
    avertissements: list = field(default_factory=list)

    @property
    def ok(self):
        return self.statut == OK


def http(url, donnees=None, entetes=None, delai=40, essais=3, acceptes=()):
    """Renvoie (code, contenu). Retente en cas de panne passagere. Leve
    SourceIndisponible si le code n'est ni 200 ni dans `acceptes`. Les
    messages d'erreur ne contiennent jamais d'en-tete ni de jeton."""
    hote = urllib.parse.urlsplit(url).netloc
    motif, pause = "", 0
    for essai in range(essais):
        if essai:
            time.sleep(pause or 4 * essai)
        requete = urllib.request.Request(
            url, data=donnees, headers={"User-Agent": AGENT, **(entetes or {})})
        try:
            with urllib.request.urlopen(requete, timeout=delai) as reponse:
                return reponse.status, reponse.read()
        except urllib.error.HTTPError as err:
            if err.code in acceptes:
                return err.code, err.read()
            motif = "%s a repondu par l'erreur %d" % (hote, err.code)
            pause = 25 if err.code == 429 else 0    # trop d'appels par minute
            if err.code < 500 and err.code != 429:
                break
        except (urllib.error.URLError, OSError) as err:
            motif = "%s injoignable (%s)" % (
                hote, getattr(err, "reason", None) or type(err).__name__)
    raise SourceIndisponible(motif)


def lire_json(*args, **kwargs):
    contenu = http(*args, **kwargs)[1]
    try:
        return json.loads(contenu)
    except ValueError:
        raise SourceIndisponible("reponse illisible de %s"
                                 % urllib.parse.urlsplit(args[0]).netloc)


def lire_date(valeur):
    """Date ISO (avec ou sans fuseau, UTC par defaut) en heure locale du
    territoire (heure de Paris en metropole)."""
    d = datetime.fromisoformat(str(valeur).replace("Z", "+00:00"))
    if d.tzinfo is None:
        d = d.replace(tzinfo=ZoneInfo("UTC"))
    return d.astimezone(_fuseau)


def en_saison(jour, periode):
    """periode = ["MM-JJ", "MM-JJ"], bornes comprises ; peut passer l'an."""
    debut, fin = periode
    repere = jour.strftime("%m-%d")
    if debut <= fin:
        return debut <= repere <= fin
    return repere >= debut or repere <= fin


def normaliser(nom):
    """Nom de commune sans accent, tiret ni casse, pour les comparaisons."""
    texte = unicodedata.normalize("NFD", str(nom).lower().replace("œ", "oe"))
    texte = "".join(c if c.isalnum() else " " for c in texte
                    if unicodedata.category(c) != "Mn")
    return " ".join("saint" if m == "st" else "sainte" if m == "ste" else m
                    for m in texte.split())


def distance_km(latitude1, longitude1, latitude2, longitude2):
    """Distance a vol d'oiseau, en km."""
    a, b = math.radians(latitude1), math.radians(latitude2)
    h = (math.sin((b - a) / 2) ** 2
         + math.cos(a) * math.cos(b) * math.sin(math.radians(longitude2 - longitude1) / 2) ** 2)
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(h)))


POINTS_CARDINAUX = ["nord", "nord-est", "est", "sud-est", "sud", "sud-ouest", "ouest", "nord-ouest"]


def cardinal(degres):
    """Direction en toutes lettres : 315 -> « nord-ouest »."""
    return POINTS_CARDINAUX[int((degres % 360) / 45.0 + 0.5) % 8]


def cap(latitude1, longitude1, latitude2, longitude2):
    """Direction (degres) dans laquelle se trouve le second point, vu du premier."""
    a, b, d = math.radians(latitude1), math.radians(latitude2), math.radians(longitude2 - longitude1)
    return math.degrees(math.atan2(math.sin(d) * math.cos(b),
                                   math.cos(a) * math.sin(b) - math.sin(a) * math.cos(b) * math.cos(d))) % 360


def communes(dossier):
    """[(code INSEE, nom, latitude, longitude)] du departement (communes.csv)."""
    with open(os.path.join(dossier, "communes.csv"), encoding="utf-8-sig", newline="") as fh:
        return [(l["code_insee"], l["commune"], float(l["latitude"]), float(l["longitude"]))
                for l in csv.DictReader(fh, delimiter=";")]


def plus_proche(liste, latitude, longitude):
    """(distance en km, nom) de la commune la plus proche, ou None."""
    if not liste:
        return None
    return min((distance_km(latitude, longitude, la, lo), nom) for _, nom, la, lo in liste)


def nombre(valeur, decimales=1):
    return ("%.*f" % (decimales, valeur)).replace(".", ",").replace("-", "−")


def pluriel(n, mot, mots=None):
    return "%d %s" % (n, (mots or mot + "s") if n > 1 else mot)
