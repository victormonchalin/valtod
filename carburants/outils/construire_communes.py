#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Prepare le dossier d'un nouveau departement : departements/<numero>/
communes.csv et, s'il n'existe pas encore, parametres.json.

Pour chaque commune : son arrondissement et son type selon le zonage
INSEE en aires d'attraction des villes 2020 (poles urbains, periurbain,
rural isole).

Sources (telechargees a chaque lancement) :
  - liste des communes et arrondissements : paquet Etalab
    @etalab/decoupage-administratif (geographie officielle en vigueur) ;
  - zonage : colonne aav2020_typo du fichier CEREMA de l'observatoire de
    l'artificialisation (copie publiee sur GitHub, bheuse/ConsommationFonciere).

Avant d'ecrire quoi que ce soit, le programme reconstruit la table de la
Loire et la compare au fichier outils/reference/communes-42.csv, verifie a
la main en 2026 : au moindre ecart de type de commune, il s'arrete.

Le parametres.json ecrit reprend le nom du departement, ses
arrondissements (celui de la prefecture en premier), sa region de
comparaison si ce n'est pas Auvergne-Rhone-Alpes, et un modele de bloc
"envoi" a remplir avec votre messagerie. Un parametres.json deja present n'est jamais modifie.

Usage : python outils/construire_communes.py 63
"""

import csv
import io
import json
import os
import sys
import tarfile
import unicodedata
import urllib.request

ETALAB = ("https://registry.npmjs.org/@etalab/decoupage-administratif/-/"
          "decoupage-administratif-6.1.0.tgz")
CEREMA = ("https://raw.githubusercontent.com/bheuse/ConsommationFonciere/"
          "master/data/obs_artif_conso_com_2009_2024.csv")
# aav2020_typo : 11, 12, 13 = communes des poles ; 20 = couronne ;
# 30 = hors attraction des villes.
CATEGORIES = {"11": "poles-urbains", "12": "poles-urbains",
              "13": "poles-urbains", "20": "periurbain", "30": "rural-isole"}

# Libelles courts des regions metropolitaines (barres de ruptures du
# courriel), par code INSEE de region.
REGIONS_COURTES = {"11": "IDF", "24": "CVL", "27": "BFC", "28": "Normandie",
                   "32": "HDF", "44": "Grand Est", "52": "PDL",
                   "53": "Bretagne", "75": "NA", "76": "Occitanie",
                   "84": "AURA", "93": "PACA"}

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def telecharger(url):
    requete = urllib.request.Request(url, headers={"User-Agent": "veille-carburants"})
    with urllib.request.urlopen(requete, timeout=300) as reponse:
        return reponse.read()


def sans_accent(texte):
    texte = unicodedata.normalize("NFD", texte)
    return "".join(c for c in texte if unicodedata.category(c) != "Mn")


def charger_sources():
    with tarfile.open(fileobj=io.BytesIO(telecharger(ETALAB))) as paquet:
        def lire(nom):
            return json.load(paquet.extractfile("package/data/%s.json" % nom))
        communes = lire("communes")
        arrondissements = {a["code"]: a["nom"] for a in lire("arrondissements")}
        global DEPARTEMENTS, REGIONS
        DEPARTEMENTS = {d["code"]: d for d in lire("departements")}
        REGIONS = {r["code"]: r for r in lire("regions")}
    brut = telecharger(CEREMA).decode("utf-8")
    zonage = {l["idcom"]: l["aav2020_typo"]
              for l in csv.DictReader(io.StringIO(brut), delimiter=";")}
    return communes, arrondissements, zonage


DEPARTEMENTS, REGIONS = {}, {}


def ecrire_parametres(numero, lignes, communes, arrondissements):
    """Ecrit un parametres.json de depart, sauf s'il existe deja."""
    chemin = os.path.join(RACINE, "departements", numero, "parametres.json")
    if os.path.exists(chemin):
        print("parametres.json deja present : laisse tel quel.")
        return
    departement = DEPARTEMENTS[numero]
    chef_lieu = next(c for c in communes if c["code"] == departement["chefLieu"])
    prefecture = arrondissements[chef_lieu["arrondissement"]]
    noms = sorted({ligne[2] for ligne in lignes} - {prefecture})
    parametres = {
        "departement": numero,
        "nom": departement["nom"],
        "arrondissements": [prefecture] + noms,
        "nom_expediteur": "Veille carburants %s" % departement["nom"],
        "signature": "",
        "envoi": {
            "serveur": "smtp.exemple.fr",
            "port": 587,
            "identifiant": "veille@exemple.fr",
            "nom_affiche": "Veille carburants %s" % departement["nom"],
            "repondre_a": None,
            "secret_motdepasse": "SMTP_MOTDEPASSE",
        },
    }
    code_region = departement["region"]
    if code_region != "84":
        parametres["region"] = {
            "zone": "R" + code_region,
            "libelle": "Région %s" % REGIONS[code_region]["nom"],
            "libelle_court": REGIONS_COURTES.get(code_region, "Région"),
            "departements": sorted(d for d, v in DEPARTEMENTS.items()
                                   if v["region"] == code_region),
        }
    with open(chemin, "w", encoding="utf-8") as fh:
        json.dump(parametres, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print("parametres.json ecrit : remplir le bloc envoi, puis relire le nom "
          "d'expediteur, la signature et l'ordre des arrondissements.")




def construire(numero, communes, arrondissements, zonage):
    """Lignes (code_insee, commune, arrondissement, categorie) et liste
    des communes douteuses."""
    lignes, soucis = [], []
    for c in communes:
        if c.get("departement") != numero or c["type"] != "commune-actuelle":
            continue
        # Commune nouvelle : on regarde aussi ses anciennes communes.
        codes = [c["code"]] + c.get("anciensCodes", [])
        categories = {CATEGORIES[zonage[k]] for k in codes if k in zonage}
        if c["code"] in zonage:
            categorie = CATEGORIES[zonage[c["code"]]]
        elif categories:
            categorie = sorted(categories)[0]
        else:
            categorie = ""
        if len(categories) != 1:
            soucis.append("%s %s : %s" % (c["code"], c["nom"],
                                          ", ".join(sorted(categories)) or "aucune"))
        lignes.append((c["code"], c["nom"],
                       arrondissements[c["arrondissement"]], categorie))
    return sorted(lignes), soucis


def controler_loire(communes, arrondissements, zonage):
    calcul, _ = construire("42", communes, arrondissements, zonage)
    chemin = os.path.join(RACINE, "outils", "reference", "communes-42.csv")
    with open(chemin, encoding="utf-8-sig", newline="") as fh:
        reference = {l["code_insee"]: l for l in csv.DictReader(fh, delimiter=";")}
    ecarts = []
    for code, nom, arrondissement, categorie in calcul:
        ref = reference.get(code)
        if ref is None:
            ecarts.append("%s %s absente du fichier Loire" % (code, nom))
        elif (categorie != ref["categorie"]
              or sans_accent(arrondissement) != sans_accent(ref["arrondissement"])):
            ecarts.append("%s %s : %s/%s au lieu de %s/%s" % (
                code, nom, arrondissement, categorie,
                ref["arrondissement"], ref["categorie"]))
    ecarts += ["%s absente du calcul" % code
               for code in set(reference) - {l[0] for l in calcul}]
    print("Controle sur la Loire : %d communes calculees, %d dans le fichier, "
          "%d ecart(s)." % (len(calcul), len(reference), len(ecarts)))
    for ecart in ecarts:
        print("   " + ecart)
    if ecarts:
        raise SystemExit("Methode non conforme sur la Loire : rien n'est ecrit.")


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Usage : python outils/construire_communes.py <departement>")
    numero = sys.argv[1].strip()
    if not (len(numero) == 2 and numero.isdigit() and numero != "20"
            and 1 <= int(numero) <= 95):
        raise SystemExit("Departement %s refuse : seuls les departements de "
                         "metropole hors Corse sont pris en charge (deux "
                         "chiffres, de 01 a 95)." % numero)
    communes, arrondissements, zonage = charger_sources()
    controler_loire(communes, arrondissements, zonage)

    lignes, soucis = construire(numero, communes, arrondissements, zonage)
    if not lignes:
        raise SystemExit("Aucune commune trouvee pour le departement %s." % numero)
    dossier = os.path.join(RACINE, "departements", numero)
    os.makedirs(dossier, exist_ok=True)
    with open(os.path.join(dossier, "communes.csv"), "w", encoding="utf-8",
              newline="") as fh:
        redacteur = csv.writer(fh, delimiter=";", lineterminator="\n")
        redacteur.writerow(["code_insee", "commune", "arrondissement", "categorie"])
        redacteur.writerows(lignes)

    def compter(rang):
        effectifs = {}
        for ligne in lignes:
            effectifs[ligne[rang]] = effectifs.get(ligne[rang], 0) + 1
        return ", ".join("%s %d" % e for e in sorted(effectifs.items()))
    print("Departement %s : %d communes ecrites." % (numero, len(lignes)))
    print("  par arrondissement : " + compter(2))
    print("  par type de commune : " + compter(3))
    if soucis:
        print("A verifier (communes nouvelles a cheval sur deux types) :")
        for souci in soucis:
            print("   " + souci)
    ecrire_parametres(numero, lignes, communes, arrondissements)


if __name__ == "__main__":
    main()
