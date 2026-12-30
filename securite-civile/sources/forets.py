# -*- coding: utf-8 -*-
"""Feux de foret : Meteo des forets (Meteo-France), niveau 1 a 4 par
departement, publiee vers 17 h pour le lendemain (J1) et le surlendemain
(J2). A 7 h, J1 est donc la journee en cours."""
import csv
import io
import re
from datetime import timedelta

from . import commun, meteofrance
from .commun import HORS_SAISON, Resultat, SourceIndisponible

URL = (meteofrance.API + "DPMeteoForets/v1/carte/departement/encours"
       "?format=csv&echeance=J1J2&id-departement=%s")
TEXTE_HORS_SAISON = "Météo des forêts · publiée de juin à septembre"
DANGERS = ["faible", "modéré", "élevé", "très élevé"]


def colonne(entetes, *motifs):
    for nom in entetes:
        if all(m in nom.lower() for m in motifs):
            return nom
    return None


def lire(parametres, maintenant):
    numero = parametres["departement"]
    try:
        code, contenu = meteofrance.http(URL % re.sub(r"^0", "", numero), acceptes=(404,))
    except SourceIndisponible as err:
        # Hors saison, rien n'est attendu : une panne n'est pas une donnee manquante.
        if commun.en_saison(maintenant.date(), parametres["saisons"]["forets"]):
            raise
        return Resultat(statut=HORS_SAISON, texte=TEXTE_HORS_SAISON, avertissements=[str(err)])
    texte = contenu.decode("utf-8-sig", "replace") if code == 200 else ""
    lignes = list(csv.DictReader(io.StringIO(texte), delimiter=";")) if ";" in texte else []
    if lignes:
        noms = list(lignes[0])
        c_date = colonne(noms, "date") or colonne(noms, "time")
        c_dep = colonne(noms, "dep", "code") or colonne(noms, "num", "dep")
        c_j1, c_j2 = colonne(noms, "niveau", "j1"), colonne(noms, "niveau", "j2")
        if not (c_date and c_dep and c_j1):
            raise SourceIndisponible("format de la Meteo des forets inattendu")
        lignes = [l for l in lignes if l[c_dep].strip().zfill(2) == numero.zfill(2)]
    if lignes:
        derniere = max(lignes, key=lambda l: l[c_date])
        emission = commun.lire_date(derniere[c_date])
        ecart = (maintenant.date() - emission.date()).days
        # Publication de la veille : J1 = aujourd'hui. Publication du jour
        # (bulletin lance le soir) : J1 = demain.
        if ecart == 1:
            niveaux = [int(derniere[c_j1]), int(derniere[c_j2]) if c_j2 else None]
        elif ecart == 2 and c_j2:
            niveaux = [int(derniere[c_j2]), None]
        elif ecart == 0:
            veille = [l for l in lignes
                      if commun.lire_date(l[c_date]).date() == maintenant.date() - timedelta(days=1)]
            niveaux = [int(veille[-1][c_j1]) if veille else int(derniere[c_j1]),
                       int(derniere[c_j1])]
        else:
            niveaux = None
        if niveaux:
            if not all(n is None or 1 <= n <= 4 for n in niveaux):
                raise SourceIndisponible("niveau de danger de feu incoherent")
            suite = ("" if niveaux[1] is None else ", %s demain" % DANGERS[niveaux[1] - 1]
                     if niveaux[1] != niveaux[0] else ", identique demain")
            return Resultat(niveau=niveaux[0] - 1, heure=emission,
                            texte="Météo des forêts · danger %s%s" % (DANGERS[niveaux[0] - 1], suite))
    if commun.en_saison(maintenant.date(), parametres["saisons"]["forets"]):
        raise SourceIndisponible("aucune Meteo des forets recente en pleine saison")
    return Resultat(statut=HORS_SAISON, texte=TEXTE_HORS_SAISON)
