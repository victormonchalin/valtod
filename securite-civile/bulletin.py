#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Veille securite civile : assemble et envoie le bulletin d'un departement.

    python bulletin.py 63            envoi reel, sauf s'il est deja parti
    python bulletin.py 63 --force    envoi reel, meme s'il est deja parti
    python bulletin.py 63 --essai    envoi a l'adresse d'essai seulement
    python bulletin.py 63 --essai --simulation
                                     essai avec des alarmes forcees (simulation.py)
    python bulletin.py 63 --apercu   aucun envoi, ecrit courriel-essai.html

Les sources sont interrogees en parallele. Une source en panne donne
« n.d. » sur sa ligne et un avertissement dans le journal : elle ne bloque
jamais le bulletin."""
import json
import os
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timezone

import courriel
import mise_en_page
import simulation
from sources import (antennes, atmo, avalanches, canicule, carburants, commun, cyclones, ecogaz, ecowatt, forets,
                     hauteurs, mer, observations, routes, sante, seismes, teleray, temperatures, territoires, uv,
                     vigicrues, vigieau, vigilance, vigilance_outremer, volcans)
from sources.commun import ND, SANS_OBJET, Resultat

RACINE = os.path.dirname(os.path.abspath(__file__))
DOSSIER = os.path.join(RACINE, "departements")
SOURCES = {"vigilance": vigilance, "temperatures": temperatures, "crues": vigicrues, "routes": routes,
           "air": atmo, "electricite": ecowatt, "eau": vigieau, "forets": forets, "antennes": antennes,
           "sante": sante, "carburants": carburants, "observations": observations, "uv": uv,
           "teleray": teleray, "ecogaz": ecogaz, "avalanches": avalanches, "mer": mer, "canicule": canicule,
           "seismes": seismes, "cyclones": cyclones, "volcans": volcans}
# Heures locales pendant lesquelles le declencheur automatique envoie le
# bulletin d'un territoire (7 h, avec rattrapage).
FENETRE = (time(6, 45), time(11, 0))


def departements():
    return sorted(d for d in os.listdir(DOSSIER)
                  if os.path.isfile(os.path.join(DOSSIER, d, "parametres.json")))


def completer(parametres, propres):
    """Ajoute (ou remplace) des reglages par d'autres, plus particuliers."""
    for cle, valeur in propres.items():
        # Le bloc "envoi" d'un departement remplace celui par defaut en
        # entier : un melange Gmail / autre serveur ne peut pas fonctionner.
        if cle != "envoi" and isinstance(valeur, dict) and isinstance(parametres.get(cle), dict):
            parametres[cle] = {**parametres[cle], **valeur}
        else:
            parametres[cle] = valeur


def charger_parametres(numero):
    """Reglages communs, completes (ou remplaces) par ceux du territoire
    (outre-mer, sources/territoires.py), puis par ceux du departement.
    L'heure locale du departement devient celle de tout le programme."""
    if numero not in departements():
        raise SystemExit("Departement %r inconnu. Disponibles : %s." % (numero, ", ".join(departements())))
    with open(os.path.join(RACINE, "parametres_communs.json"), encoding="utf-8") as fh:
        parametres = json.load(fh)
    with open(os.path.join(DOSSIER, numero, "parametres.json"), encoding="utf-8") as fh:
        propres = json.load(fh)
    completer(parametres, territoires.reglages(numero))
    completer(parametres, propres)
    if parametres.get("departement") != numero:
        raise SystemExit("departements/%s/parametres.json annonce le departement %r."
                         % (numero, parametres.get("departement")))
    parametres["dossier"] = os.path.join(DOSSIER, numero)
    commun.regler_fuseau(parametres.get("fuseau"))
    return parametres


def en_test(numero):
    with open(os.path.join(DOSSIER, numero, "parametres.json"), encoding="utf-8") as fh:
        return bool(json.load(fh).get("en_test"))


def ordre_de_passage():
    """Les bulletins partent l'un apres l'autre : d'abord ceux qui ont de
    vrais lecteurs, puis les departements encore en test."""
    return sorted(departements(), key=lambda n: (en_test(n), n))


def a_lancer(maintenant):
    """Departements pour lesquels il est 7 h, heure locale (rattrapage
    jusqu'a 11 h), et dont le bulletin du jour n'est pas encore parti."""
    prets = []
    for numero in ordre_de_passage():
        ici = maintenant.astimezone(commun.ZoneInfo(territoires.fuseau(numero)))
        if FENETRE[0] <= ici.time() < FENETRE[1] and not deja_envoye(numero, ici.date()):
            prets.append(numero)
    return prets


def choisir(choix, automatique, maintenant):
    """Departements a traiter quand un seul lancement les sert tous.

    choix : « tous », ou un ou plusieurs numeros (« 42 », « 29 73 972 »).
    automatique (planificateur) avec « tous » : seulement les departements
    ou il est 7 h, heure locale, et pas encore servis aujourd'hui."""
    connus = ordre_de_passage()
    if choix.strip().lower() in ("", "tous"):
        return a_lancer(maintenant) if automatique else connus
    numeros = [n.upper() for n in choix.replace(",", " ").split()]
    inconnus = [n for n in numeros if n not in connus]
    if inconnus:
        raise SystemExit("Departement inconnu : %s. Disponibles : %s." % (", ".join(inconnus), ", ".join(connus)))
    return list(dict.fromkeys(numeros))


def avertir(nom, texte):
    """Ligne d'avertissement (« ::warning » : GitHub la met en valeur)."""
    propre = " ".join(str(texte).split()).replace("::", ":")
    print("::warning title=%s::%s" % (nom, propre[:300]), flush=True)


def interroger(nom, module, parametres, maintenant):
    """Resultat d'une source. Toute erreur, meme imprevue, devient « n.d. »."""
    if nom in parametres.get("sources_sans_objet", []):
        return Resultat(statut=SANS_OBJET)
    if nom == "vigilance" and territoires.est_outre_mer(parametres["departement"]):
        module = vigilance_outremer
    try:
        resultat = module.lire(parametres, maintenant)
        if not isinstance(resultat, Resultat):
            raise TypeError("resultat inattendu")
        return resultat
    except commun.SourceIndisponible as err:
        return Resultat(statut=ND, avertissements=[str(err)])
    except Exception as err:            # format change, champ disparu...
        trace = traceback.extract_tb(err.__traceback__)[-1]
        return Resultat(statut=ND, avertissements=["erreur imprevue %s (%s, ligne %d)" % (
            type(err).__name__, os.path.basename(trace.filename), trace.lineno)])


def crues_de_secours(crues, vigilance):
    """Vigicrues muet : la carte de Meteo-France porte aussi le niveau crues
    du departement (phenomene 4), sans le detail par cours d'eau."""
    aujourdhui = (vigilance.detail.get("aujourdhui") or {}) if vigilance.ok else {}
    carte = aujourdhui.get("phenomenes", {}).get("4")
    if crues.statut != ND or not carte:
        return crues
    return Resultat(niveau=carte["niveau"], heure=vigilance.heure, avertissements=crues.avertissements,
                    texte="Niveau du département, carte Météo-France · détail Vigicrues non reçu",
                    detail={"troncons": [], "secours": True})


def rassembler(parametres, maintenant, simuler=False):
    """simuler : mode simulation (essai seulement), voir simulation.py."""
    if simuler:
        parametres = dict(parametres, _simulation=True)
    with ThreadPoolExecutor(max_workers=len(SOURCES)) as equipe:
        taches = {nom: equipe.submit(interroger, nom, module, parametres, maintenant)
                  for nom, module in SOURCES.items()}
        resultats = {nom: tache.result() for nom, tache in taches.items()}
    for nom, r in resultats.items():
        niveau = "" if r.niveau is None else " (%s)" % commun.NOMS_NIVEAUX[r.niveau]
        print("%-13s %s%s%s" % (nom, r.statut, niveau, " - " + r.texte if r.texte else ""))
        for texte in r.avertissements:
            avertir("%s : %s" % (nom, "n.d." if r.statut == ND else "donnee partielle"), texte)
    resultats["crues"] = crues_de_secours(resultats["crues"], resultats["vigilance"])
    if simuler:
        simulation.forcer(resultats, parametres, maintenant)
        print("SIMULATION : alarmes forcees, voir simulation.py.")
    # Hauteurs d'eau : seulement si un troncon est en vigilance (apres Vigicrues).
    eau = (simulation.hauteurs_simulees(parametres, maintenant, resultats["crues"]) if simuler
           else hauteurs.lire(parametres, maintenant, resultats["crues"]))
    if eau is not None:
        print("%-13s %s%s" % ("hauteurs", eau.statut, " - " + eau.texte if eau.texte else ""))
        for texte in eau.avertissements:
            avertir("hauteurs : %s" % ("n.d." if eau.statut == ND else "donnee partielle"), texte)
    return {"parametres": parametres, "jour": maintenant.date(), "maintenant": maintenant,
            "resultats": resultats, "hauteurs": eau, "simulation": simuler}


def fichier_etat(numero):
    return os.path.join(DOSSIER, numero, "etat-envoi.json")


def lire_etat(numero):
    try:
        with open(fichier_etat(numero), encoding="utf-8") as fh:
            etat = json.load(fh)
        return etat if isinstance(etat, dict) else {}
    except (OSError, ValueError):
        return {}


def deja_envoye(numero, jour):
    return lire_etat(numero).get("date") == jour.isoformat()


def sante_vue_le(numero, resultat, jour):
    """Jour ou les chiffres de sante de cette semaine ont deja ete presentes,
    ou None s'ils sont nouveaux (ou presentes ce jour meme)."""
    vue = lire_etat(numero).get("sante") or {}
    try:
        if resultat.ok and vue["lundi"] == resultat.detail["lundi"].isoformat() and vue["vue_le"] != jour.isoformat():
            return date.fromisoformat(vue["vue_le"])
    except (KeyError, TypeError, ValueError):
        pass
    return None


def enregistrer_envoi(numero, maintenant, donnees):
    etat = {"date": maintenant.date().isoformat(), "heure": maintenant.strftime("%H:%M")}
    sante_lue = donnees["resultats"]["sante"]
    precedente = lire_etat(numero).get("sante")
    if precedente:
        etat["sante"] = precedente
    # Un indicateur manquant : rien n'est note, la rubrique entiere revient demain.
    if sante_lue.ok and not sante_lue.avertissements and not donnees["sante_vue_le"]:
        etat["sante"] = {"lundi": sante_lue.detail["lundi"].isoformat(), "vue_le": etat["date"]}
    with open(fichier_etat(numero), "w", encoding="utf-8") as fh:
        json.dump(etat, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def enregistrer_carnet_carburants(parametres, donnees):
    """Ajoute les chiffres carburants publies au carnet historique.csv du
    departement. Le courriel est deja parti : un incident ici est signale,
    mais ne doit jamais faire echouer l'envoi (le rattrapage renverrait)."""
    try:
        lignes = carburants.enregistrer(parametres, donnees["resultats"]["carburants"])
        print("Carnet carburants : %d ligne(s) ajoutee(s) a historique.csv." % lignes)
    except Exception as err:
        avertir("carburants : carnet non complete", "%s (%s)" % (type(err).__name__, err))


def habiller(donnees, essai, simuler):
    """(html, texte, images). Habillage Valtod, sauf si les reglages disent
    "habillage": "precedent". S'il echoue, le bulletin part avec la
    presentation precedente et un avertissement ; en essai, l'erreur est
    signalee. La version texte est la meme dans les deux cas."""
    html, texte = mise_en_page.construire(donnees, essai=essai, simulation=simuler)
    if donnees["parametres"].get("habillage", "valtod") != "valtod":
        return html, texte, {}
    precedents = list(donnees.get("incidents", []))
    try:
        donnees["incidents"] = []
        from habillage import securite
        page, images = securite.construire(donnees, simulation=simuler)
        if essai and donnees["incidents"]:
            raise RuntimeError("rubrique en panne : " + ", ".join(donnees["incidents"]))
        return page, texte, images
    except Exception as err:
        if essai:
            raise
        donnees["incidents"] = precedents
        avertir("habillage Valtod impossible", "%s ; bulletin parti avec la presentation precedente" % type(err).__name__)
        return html, texte, {}


def main(arguments=None, maintenant=None):
    arguments = sys.argv[1:] if arguments is None else arguments
    options = {a for a in arguments if a.startswith("--")}
    numeros = [a for a in arguments if not a.startswith("--")]
    if len(numeros) != 1 or options - {"--essai", "--force", "--apercu", "--simulation"}:
        raise SystemExit("Usage : python bulletin.py <departement> [--essai [--simulation] | --force | --apercu]")
    numero, essai, sans_envoi = numeros[0], "--essai" in options, "--apercu" in options
    simuler = "--simulation" in options
    # Des alarmes fictives ne doivent jamais partir aux vrais destinataires.
    if simuler and not (essai or sans_envoi):
        raise SystemExit("--simulation n'est possible qu'avec --essai (ou --apercu) : rien n'est envoye.")
    parametres = charger_parametres(numero)
    essai_seul = essai or parametres.get("en_test", False)
    envoi = None if sans_envoi else courriel.reglages(parametres)      # un apercu ne demande aucune messagerie
    maintenant = (maintenant or datetime.now(timezone.utc)).astimezone(commun.fuseau())
    print("=== Veille securite civile %s - %s ===" % (numero, maintenant.strftime("%d/%m/%Y %H:%M")))

    if not (essai or sans_envoi):
        if "--force" not in options and deja_envoye(numero, maintenant.date()):
            print("Bulletin du jour deja envoye : rien a faire.")
            return
    if not sans_envoi and not courriel.destinataires(essai_seul):
        raise SystemExit("Variable %s absente ou vide : rien n'est envoye."
                         % ("COURRIEL_TEST" if essai_seul else "COURRIEL_DESTINATAIRES"))
    if not sans_envoi and not courriel.motdepasse(envoi):
        raise SystemExit("Variable %s absente ou vide (envoi par %s) : rien n'est envoye."
                         % (envoi["secret_motdepasse"], envoi["identifiant"]))

    donnees = rassembler(parametres, maintenant, simuler)
    donnees["sante_vue_le"] = sante_vue_le(numero, donnees["resultats"]["sante"], maintenant.date())
    html, texte, images = habiller(donnees, essai or sans_envoi, simuler)
    for incident in donnees.get("incidents", []):
        avertir("mise en page", incident)
    print("Page HTML : %.1f Ko." % (len(html.encode("utf-8")) / 1024.0))
    if essai or sans_envoi:
        for nom, contenu in (("courriel-essai.html", html), ("courriel-essai.txt", texte)):
            with open(os.path.join(RACINE, nom), "w", encoding="utf-8") as fh:
                fh.write(contenu)
    if sans_envoi:
        print("Apercu ecrit. Aucun courriel envoye.")
        return

    message = courriel.composer(
        "Veille sécurité civile %s - %s" % (numero, mise_en_page.date_longue(maintenant.date())),
        envoi, html, texte, essai, simulation=simuler, images=images, en_test=essai_seul)
    if not courriel.envoyer(message, envoi):
        raise SystemExit("ECHEC D'ENVOI : le bulletin %s n'est pas parti. Rien n'est enregistre, le prochain "
                         "lancement retentera." % numero)
    if essai or simuler:
        print("%s termine. Rien n'a ete enregistre." % ("Simulation" if simuler else "Essai"))
        return
    enregistrer_envoi(numero, maintenant, donnees)
    enregistrer_carnet_carburants(parametres, donnees)
    print("Bulletin %s du %s envoye." % (numero, maintenant.date()))


if __name__ == "__main__":
    main()
