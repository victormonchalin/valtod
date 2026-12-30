# -*- coding: utf-8 -*-
"""Comparaison du calcul carburants de ce depot avec celui de releve.py.

Les memes donnees d'entree sont donnees aux deux programmes :
- le flux national des prix : les 119 stations reelles du Puy-de-Dome
  (export du 21/12/2026 a 14 h 55, champs utiles seulement,
  echantillons/flux-carburants-63.json.gz), completees par 9 000 stations
  sans prix dans les autres departements, pour franchir le seuil de
  9 000 stations de metropole ;
- un carnet historique.csv (scenarios ci-dessous) ;
- la meme heure, figee au 21/12/2026 a 14 h 55 (la fraicheur des prix,
  15 jours au plus, en depend).

Usage normal : les tests automatiques comparent ce depot aux resultats de
releve.py enregistres dans echantillons/attendu-releve.json, puis, si le
dossier carburants est present, a releve.py lui-meme.

Toute correction du calcul se fait dans les deux dossiers. Pour reecrire
ensuite attendu-releve.json, avec Python 3.11 :

    python3.11 tests/reference_releve.py ../carburants
"""
import contextlib
import csv
import gzip
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from unittest import mock

ICI = os.path.dirname(os.path.abspath(__file__))
RACINE = os.path.dirname(ICI)
ATTENDU = os.path.join(ICI, "echantillons", "attendu-releve.json")
NUMERO = "63"
JOUR = "2026-12-21"
FIGE = datetime(2026, 12, 21, 13, 55, tzinfo=timezone.utc)
CARBURANTS = ["gazole", "e10"]
RECULS = [1, 7, 30]


class Fige(datetime):
    """datetime dont l'heure courante est figee a FIGE."""

    @classmethod
    def now(cls, tz=None):
        moment = cls.fromtimestamp(FIGE.timestamp(), timezone.utc)
        return moment.astimezone(tz) if tz else moment.replace(tzinfo=None)


def flux():
    """Stations reelles du 63, puis 9 000 stations sans prix ailleurs."""
    with gzip.open(os.path.join(ICI, "echantillons", "flux-carburants-63.json.gz")) as fh:
        stations = json.load(fh)
    autres = ["%02d" % n for n in range(1, 96) if n not in (20, 63)]
    return stations + [{"id": 900000 + i, "code_departement": autres[i % len(autres)], "ville": "Ailleurs"}
                       for i in range(9000)]


def historique_reel():
    """Lignes du departement dans le carnet du depot carburants, du 12/11 au
    20/12/2026 (la veille du jour fige), figees dans les echantillons."""
    with open(os.path.join(ICI, "echantillons", "historique-63-reference.csv"), encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def en_csv(lignes):
    sortie = io.StringIO()
    redacteur = csv.DictWriter(sortie, fieldnames=["date", "zone", "carburant", "prix", "stations"],
                               lineterminator="\n")
    redacteur.writeheader()
    redacteur.writerows(lignes)
    return sortie.getvalue()


def scenarios():
    """{nom: contenu de historique.csv}."""
    reel = historique_reel()
    # La veille, 200 stations distribuaient du gazole : en voir 119 aujourd'hui
    # signifie des donnees incompletes (garde-fou des 90 %).
    chute = [dict(l, stations="200") if (l["date"] == "2026-12-20" and l["carburant"] == "gazole-rupture")
             else l for l in reel]
    return {"normal": en_csv(reel), "chute_des_stations": en_csv(chute), "sans_historique": en_csv([])}


def resume(table, anomalie=None, variation=None):
    """Ce qui est publie et enregistre pour le jour fige, et les evolutions."""
    if anomalie:
        return {"anomalie": anomalie}
    jour = {"%s" % cle[2]: [valeur[0], str(valeur[1])] for cle, valeur in sorted(table.items())
            if cle[0] == JOUR and cle[1] == NUMERO}
    evolutions = {}
    for cle in CARBURANTS:
        for recul in RECULS:
            v = variation(table, JOUR, NUMERO, cle, recul)
            evolutions["%s/%d" % (cle, recul)] = list(v) if v else None
    return {"jour": jour, "evolutions": evolutions}


def charger_releve(depot):
    spec = importlib.util.spec_from_file_location("releve_reference", os.path.join(depot, "releve.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def resultats_releve(depot, historique_csv):
    """Ce que publierait releve.py (envoi reel simule) avec ces donnees."""
    releve = charger_releve(depot)
    temp = tempfile.mkdtemp()
    try:
        dossier = os.path.join(temp, "departements", NUMERO)
        os.makedirs(dossier)
        for nom in ("parametres.json", "communes.csv"):
            shutil.copy(os.path.join(depot, "tests", "echantillons", "departements", NUMERO, nom), dossier)
        with open(os.path.join(dossier, "historique.csv"), "w", encoding="utf-8") as fh:
            fh.write(historique_csv)
        capture = {}
        stations = flux()
        with mock.patch.object(releve, "DOSSIER_DEPARTEMENTS", os.path.join(temp, "departements")), \
                mock.patch.object(releve, "datetime", Fige), \
                mock.patch.object(releve, "recuperer_france", lambda: stations), \
                mock.patch.object(releve, "envoyer_courriel", lambda *a, **k: True), \
                mock.patch.object(releve, "enregistrer_historique", lambda t: capture.update(t)), \
                mock.patch.object(releve, "enregistrer_etat", lambda jour: None), \
                mock.patch.dict(os.environ, {"SMTP_MOTDEPASSE_SERVICE": "x", "COURRIEL_DESTINATAIRES": "x@exemple.invalid"}), \
                contextlib.redirect_stdout(io.StringIO()):
            try:
                releve.main([NUMERO])
            except SystemExit as arret:
                return resume({}, anomalie=str(arret).split(" Rien n'est envoye")[0])
        return resume(capture, variation=releve.variation)
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def resultats_securite_civile(historique_csv):
    """Ce que calcule ce depot avec les memes donnees."""
    sys.path.insert(0, RACINE)
    from sources import carburants, carburants_calcul as calcul
    from sources.commun import SourceIndisponible
    temp = tempfile.mkdtemp()
    try:
        fichier = os.path.join(temp, "historique.csv")
        with open(fichier, "w", encoding="utf-8") as fh:
            fh.write(historique_csv)
        stations = flux()
        with mock.patch.object(calcul, "datetime", Fige), \
                mock.patch.object(calcul, "recuperer_france", lambda: stations), \
                contextlib.redirect_stdout(io.StringIO()):
            calcul.regler(NUMERO, fichier)
            try:
                table, _ = carburants.calculer(NUMERO, JOUR)
            except SourceIndisponible as err:
                return resume({}, anomalie=str(err).split(" Rubrique carburants")[0])
        return resume(table, variation=calcul.variation)
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def arrondir(objet, decimales=9):
    """Meme objet, nombres arrondis. Depuis Python 3.12, sum() additionne
    autrement : le dernier chiffre d'une moyenne (16e decimale) peut changer
    d'une version de Python a l'autre. Les bulletins tournent tous deux en
    Python 3.11 ; la comparaison exacte n'a de sens qu'a version egale."""
    if isinstance(objet, float):
        return round(objet, decimales)
    if isinstance(objet, dict):
        return {k: arrondir(v, decimales) for k, v in objet.items()}
    if isinstance(objet, list):
        return [arrondir(v, decimales) for v in objet]
    return objet


def ecrire_attendu(depot):
    try:
        import subprocess
        version = subprocess.run(["git", "-C", depot, "log", "-1", "--format=%h du %cd", "--date=short", "--",
                                  "releve.py"], capture_output=True, text=True).stdout.strip()
    except OSError:
        version = ""
    attendu = {"releve_py": "carburants/releve.py, commit %s" % (version or "inconnu"),
               "python": "%d.%d" % sys.version_info[:2],
               "scenarios": {nom: resultats_releve(depot, contenu) for nom, contenu in scenarios().items()}}
    with open(ATTENDU, "w", encoding="utf-8") as fh:
        json.dump(attendu, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.write("\n")
    return attendu


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage : python tests/reference_releve.py ../carburants")
    print(json.dumps(ecrire_attendu(sys.argv[1]), ensure_ascii=False, indent=1)[:3000])
