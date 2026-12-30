# -*- coding: utf-8 -*-
"""Vigilance crues (Vigicrues), par troncon de cours d'eau. Les troncons
du departement sont listes dans son parametres.json.

Vigicrues ne repond pas a certains ordinateurs de GitHub (2 sur 12 le
27/12/2026), et un ordinateur bloque le reste. Le programme
.github/workflows/lire-vigicrues.yml le lit donc depuis un premier
ordinateur, puis depuis quatre autres s'il est bloque, et transmet les
niveaux dans la variable VIGICRUES_LU. Ici, on ne lit directement que si
cette variable est vide ou inutilisable :

    python -m sources.vigicrues     ecrit les niveaux sur une ligne"""
import json
import os
from datetime import timedelta

from . import commun
from .commun import NOMS_NIVEAUX, Resultat, SourceIndisponible

URL = "https://www.vigicrues.gouv.fr/services/1/InfoVigiCru.geojson"


def telecharger():
    """{"heure": ..., "troncons": {code: [nom, niveau de 1 a 4]}}

    Sans reponse deux fois de suite : ordinateur bloque, inutile d'insister.
    Reponse illisible ou erreur du site : passager, quatre essais."""
    muet = 0
    for essai in range(4):
        if essai:
            commun.time.sleep(5 * essai)
        try:
            flux = commun.lire_json(URL, delai=10, essais=1)
            return {"heure": flux["DtHrInfoVigiCru"],
                    "troncons": {t["properties"]["CdEntCru"]: [t["properties"]["LbEntCru"],
                                                               t["properties"]["NivInfViCr"]]
                                 for t in flux["features"]}}
        except SourceIndisponible as err:
            motif = str(err)
            muet = muet + 1 if "injoignable" in motif else 0
            if muet == 2:
                break
        except (KeyError, TypeError) as err:
            motif = "format inattendu de Vigicrues (%s)" % type(err).__name__
    raise SourceIndisponible(motif)


def transmis():
    """Releve lu par lire-vigicrues.yml, ou None s'il manque ou est abime."""
    try:
        releve = json.loads(os.environ.get("VIGICRUES_LU", ""))
        commun.lire_date(releve["heure"])
        return releve if releve["troncons"] else None
    except (ValueError, KeyError, TypeError):
        return None


def lire(parametres, maintenant):
    codes = parametres["troncons_vigicrues"]
    if not codes:
        return Resultat(niveau=None, texte="Vigicrues · aucun cours d’eau surveillé par l’État "
                                           "dans le département", detail={"troncons": []})
    releve = transmis() or telecharger()
    heure = commun.lire_date(releve["heure"])
    if maintenant - heure > timedelta(hours=48):
        raise SourceIndisponible("vigilance crues perimee (%s)" % heure.strftime("%d/%m %H:%M"))
    trouves = releve["troncons"]
    presents = [trouves[c] for c in codes if c in trouves]
    if not presents:
        raise SourceIndisponible("aucun troncon du departement dans le flux Vigicrues")
    resultat = Resultat(heure=heure)
    manquants = [c for c in codes if c not in trouves]
    if manquants:
        resultat.avertissements.append("troncons absents du flux Vigicrues : " + ", ".join(manquants))
    niveaux = [int(niveau) - 1 for _, niveau in presents]
    if any(n not in (0, 1, 2, 3) for n in niveaux):
        raise SourceIndisponible("niveau Vigicrues incoherent")
    resultat.niveau = max(niveaux)
    retenus = [c for c in codes if c in trouves]
    vigilants = sorted(((n, nom) for n, (nom, _) in zip(niveaux, presents) if n), reverse=True)
    resultat.detail["troncons"] = vigilants
    # Avec leur code, pour lire les hauteurs d'eau (sources/hauteurs.py).
    resultat.detail["vigilants"] = sorted(((n, c, nom) for n, c, (nom, _) in zip(niveaux, retenus, presents) if n),
                                          key=lambda x: (-x[0], x[2]))
    resultat.detail["noms"] = {c: trouves[c][0] for c in retenus}
    if vigilants:
        resultat.texte = "Vigicrues · " + ", ".join(
            "%s (%s)" % (nom, NOMS_NIVEAUX[n]) for n, nom in vigilants)
    else:
        resultat.texte = "Vigicrues · aucun tronçon du département en vigilance"
    return resultat


if __name__ == "__main__":
    try:
        print(json.dumps(telecharger(), ensure_ascii=True, separators=(",", ":")))
    except SourceIndisponible as err:
        raise SystemExit("Vigicrues non lu : %s" % err)
