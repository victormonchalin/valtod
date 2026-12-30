#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests automatiques : sans Internet, sans aucun envoi.

Ils rejouent des reponses reelles des sources (16/12/2026 ; carburants :
21/12/2026) et les pannes a craindre : source muette, hors saison, courriel
en panne, vigilance absente, flux des carburants tronque, rattrapage...
Le calcul carburants est compare a celui de releve.py (classe Identite).

Lancement : python -m unittest discover -s tests -v"""
import hashlib
import copy
import csv
import io
import json
import os
import re
import shutil
import smtplib
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta
from unittest import mock

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RACINE)
import bulletin  # noqa: E402
import courriel  # noqa: E402
import mise_en_page  # noqa: E402
from sources import (antennes, atmo, carburants, commun, ecogaz, ecowatt, forets, grib2, hauteurs,  # noqa: E402
                     meteofrance, observations, routes, sante, teleray, temperatures, uv, vigicrues, vigieau,
                     vigilance, wcs)
from sources import carburants_calcul as calcul  # noqa: E402
from sources.commun import HORS_SAISON, ND, OK, PARIS, SANS_OBJET, SourceIndisponible  # noqa: E402

# Les tests n'utilisent que leurs propres dossiers, jamais les votres.
bulletin.DOSSIER = os.path.join(RACINE, "tests", "echantillons", "departements")

MATIN = datetime(2026, 12, 16, 7, 1, tzinfo=PARIS)
SECRETS = {"METEOFRANCE_APPLICATION_ID": "SECRETMETEO", "RTE_ID_CLIENT": "SECRETCLIENT", "RTE_ID_SECRET": "SECRETRTE",
           "ATMO_IDENTIFIANT": "SECRETATMO", "ATMO_MOTDEPASSE": "SECRETMDPATMO",
           "JETON_LECTURE_CARBURANTS": "SECRETJETON", "SMTP_MOTDEPASSE": "secr etsm tpxx yyyy",
           "SMTP_MOTDEPASSE_SERVICE": "Mot de passe 9!", "COURRIEL_DESTINATAIRES": "lecteur@exemple.invalid",
           "COURRIEL_TEST": "essai@messagerie.invalid"}
CARBURANTS = os.path.join(os.path.dirname(RACINE), "carburants")
HOTES = {"vigilance": "DPVigilance", "temperatures": "arome", "crues": "vigicrues", "routes": "bison-fute",
         "air": "atmo-france", "electricite": "rte-france", "eau": "vigieau", "antennes": "data.gouv.fr/api",
         "sante": "odisse", "carburants": "data.economie.gouv.fr", "observations": "DPPaquetObs",
         "uv": "EURW1S40", "teleray": "teleray.asnr", "ecogaz": "odre.opendatasoft", "hauteurs": "hubeau",
         "seismes": "franceseisme"}
# Rubriques absentes du bulletin d'un departement sans montagne, sans mer ni volcan.
ABSENTES = {"avalanches", "mer", "cyclones", "volcans"}
ABSENTES_BLOCS = {"Avalanches", "Mer et littoral", "Canicule, suivi détaillé"}
# Sources sans ligne dans le bulletin en temps normal, ou hors saison le 16/12.
DISCRETES = {"uv", "hauteurs"}
SILENCIEUSES = {"teleray", "ecogaz", "seismes"}
RESEAU_UV = "2026-12-21T12:00:00Z"       # reseau de l'echantillon uv-auvergne.grib2
sys.path.insert(0, os.path.join(RACINE, "tests"))
import reference_releve  # noqa: E402
sys.path.insert(0, os.path.join(RACINE, "outils"))
import initialiser_historique_carburants as initialiser  # noqa: E402
import preparer_departement  # noqa: E402,F401

# Flux national des prix : 119 stations reelles du 63 et 9 000 stations sans
# prix ailleurs. L'heure du calcul est figee (fraicheur des prix).
FLUX = reference_releve.flux()
FLUX_BRUT = json.dumps(FLUX).encode()


def echantillon(nom):
    with open(os.path.join(RACINE, "tests", "echantillons", nom), "rb") as fh:
        return fh.read()


def situation(commune, genre, route="A75", debut="2026-12-16T05:20:00+01:00", fin="", plus="", textes=(),
              latitude=45.54, longitude=3.25, direction="bothWays"):
    """Une situation DATEX II, calquee sur le flux reel."""
    commentaires = "".join(
        "<n:generalPublicComment><n:comment><n:values><n:value>%s</n:value></n:values></n:comment>"
        "<n:commentType>%s</n:commentType></n:generalPublicComment>" % (t, g) for g, t in textes)
    noms = "".join("<n:name><n:descriptor><n:values><n:value>%s</n:value></n:values></n:descriptor>"
                   "<n:tpegOtherPointDescriptorType>%s</n:tpegOtherPointDescriptorType></n:name>" % x
                   for x in ((commune, "townName"), (route, "linkName")))
    return ("<n:situation id='x'><n:situationRecord x:type='n:%s' id='y'><n:validity><n:validityStatus>"
            "definedByValidityTimeSpec</n:validityStatus><n:validityTimeSpecification><n:overallStartTime>%s"
            "</n:overallStartTime>%s</n:validityTimeSpecification></n:validity>%s%s<n:groupOfLocations>"
            "<n:tpegPointLocation><n:tpegDirection>%s</n:tpegDirection><n:point><n:pointCoordinates><n:latitude>%s"
            "</n:latitude><n:longitude>%s</n:longitude></n:pointCoordinates>%s</n:point></n:tpegPointLocation>"
            "</n:groupOfLocations></n:situationRecord></n:situation>"
            % (genre, debut, "<n:overallEndTime>%s</n:overallEndTime>" % fin if fin else "", plus, commentaires,
               direction, latitude, longitude, noms))


AILLEURS = situation("Rennes", "Accident", "N24", latitude=48.1, longitude=-1.7)


def datex(*situations, publication="2026-12-16T06:45:00+01:00"):
    return ("<r xmlns:n='http://datex2.eu/schema/2/2_0' xmlns:x='http://www.w3.org/2001/XMLSchema-instance'>"
            "<n:publicationTime>%s</n:publicationTime>%s</r>" % (publication, "".join(situations))).encode()


def site(departement, operateur="Orange", commune="Manzat", voix="HS", data="HS", raison="INT"):
    return {"type": "Feature", "properties": {"departement": departement, "operateur": operateur, "commune": commune,
                                              "voix": voix, "data": data, "raison": raison}}


def historique(jour=MATIN.date(), jours=35, sans_jour=False):
    lignes = ["date,zone,carburant,prix,stations"]
    for recul in range(1 if sans_jour else 0, jours):
        d = (jour - timedelta(days=recul)).isoformat()
        gazole = 1.9742 if recul == 0 else 2.1613 if recul == 30 else 2.0
        lignes += ["%s,63,gazole,%.4f,108" % (d, gazole), "%s,63,gazole-rupture,%d,119" % (d, 5 if not recul else 4),
                   "%s,63,e10,1.9179,93" % d, "%s,63,e10-rupture,4,102" % d, "%s,AURA,gazole,1.9,1000" % d]
    return "\n".join(lignes).encode()


def decaler(echantillon_json, champ, fin, liste="features", sous=None):
    """Echantillon reel dont les dates sont decalees : la plus recente tombe a `fin`."""
    d = json.loads(echantillon(echantillon_json))
    elements = d[liste]
    lire = (lambda x: x[sous][champ]) if sous else (lambda x: x[champ])
    ecart = fin - max(commun.lire_date(lire(x)) for x in elements)
    for x in elements:
        cible = x[sous] if sous else x
        cible[champ] = (commun.lire_date(cible[champ]) + ecart).isoformat()
    return d


def flux_teleray(fin=MATIN - timedelta(minutes=11), pics=()):
    """Mesures reelles de Clermont-Ferrand (21/12/2026), decalees ; pics :
    [(rang depuis la fin, dose brute)] pour simuler une hausse."""
    d = decaler("teleray-1052.json", "measurementDate", fin, sous="properties")
    mesures = sorted(d["features"], key=lambda f: f["properties"]["measurementDate"])
    for rang, brute in pics:
        mesures[-rang]["properties"]["doseRateRaw"] = brute
    return json.dumps(d).encode()


def flux_ecogaz(jour=MATIN.date(), couleurs=(1, 1, 1, 1, 1)):
    return json.dumps({"total_count": 1523, "results": [
        {"gas_day": (jour + timedelta(days=i)).isoformat(), "indice_de_couleur": str(c)}
        for i, c in enumerate(couleurs)]}).encode()


class Monde:
    """Faux Internet : renvoie les echantillons, sauf pour les pannes."""

    def __init__(self, pannes=(), **remplacements):
        self.pannes, self.remplacements, self.appels = set(pannes), remplacements, []

    def http(self, url, donnees=None, entetes=None, delai=40, essais=3, acceptes=()):
        self.appels.append(url)
        for nom in self.pannes:
            if HOTES[nom] in url:
                raise SourceIndisponible("%s injoignable (test)" % HOTES[nom])
        r = self.remplacements
        if "cartevigilance" in url:
            return 200, r.get("carte") or echantillon("vigilance-carte.json")
        if "textesvigilance" in url:
            if "textes" in r:
                if isinstance(r["textes"], Exception):
                    raise r["textes"]
                return 200, r["textes"]
            return 404, b'{"detail":"no matching blob"}'
        if "DPMeteoForets" in url:
            return (200, r["forets"]) if "forets" in r else (404, b'{"detail":"no matching blob"}')
        if "GetCapabilities" in url:
            return 200, r.get("capacites") or b"TEMPERATURE__SPECIFIC_HEIGHT_LEVEL_ABOVE_GROUND___2026-12-16T03.00.00Z"
        if "GetCoverage" in url:
            return 200, echantillon("arome.tif")
        if "vigicrues" in url:
            return 200, r.get("vigicrues") or echantillon("vigicrues.json")
        if "bison-fute" in url:
            return 200, r.get("routes") or datex(AILLEURS)
        if "atmo-france" in url:
            if url.endswith("/login"):
                return 200, b'{"token":"JETONATMO"}'
            if "/112/" in url:
                return 200, r.get("indice") or echantillon("atmo-indice.json")
            return 200, r.get("episodes") or json.dumps({"features": [{"properties": {
                "date_ech": j, "etat": "PAS DE DEPASSEMENT", "lib_pol": "PM10", "code_zone": "2018",
                "date_maj": "2026-12-15T15:25:05+01:00"}} for j in ("2026-12-16", "2026-12-17")]}).encode()
        if "rte-france" in url:
            return 200, b'{"access_token":"JETONRTE"}' if "token" in url else echantillon("ecowatt.json")
        if "vigieau" in url:
            return 200, r.get("vigieau") or echantillon("vigieau.json")
        if "data.gouv.fr/api" in url:
            return 200, json.dumps({"data": [{"title": "%s.geojson" % j, "url": "https://arcep.test/%s" % j}
                                             for j in r.get("jours_arcep", ("2026-12-15", "2026-12-14"))]}).encode()
        if "arcep.test" in url:
            n = r.get("sites", 3) if url.endswith("15") else 5
            return 200, json.dumps({"features": [site("63 ", commune="Commune %d" % (i % 4)) for i in range(n)]
                                    + [site("59 ")] * 200}).encode()
        if "odisse" in url:
            jeu = re.search(r"datasets/(.+?)-passages", url).group(1)
            d = json.loads(echantillon("odisse-%s.json" % jeu))
            age = "0 an" if jeu == "bronchiolite" else "Tous âges"
            d["results"] = [x for x in d["results"] if x["sursaud_cl_age_gene"] == age][:10]
            return 200, json.dumps(d).encode()
        if "meteofrance.fr/token" in url:
            return 200, b'{"access_token":"JETONMETEO"}'
        if "DPPaquetObs" in url:
            if "liste-stations" in url:
                if "stations_obs" in r:
                    raise r["stations_obs"]
                return 200, echantillon("stations-obs.csv")
            return 200, r.get("observations") or echantillon("observations-63.json")
        if "EURW1S40" in url:
            if "DPPaquetENVIRONNEMENT" in url and "uv_api" in r:
                raise r["uv_api"]
            if RESEAU_UV.replace(":", "%3A") in url or RESEAU_UV in url:
                return 200, r.get("uv") or echantillon("uv-auvergne.grib2")
            return 404, b'{"detail":"no matching blob"}'
        if "teleray.asnr" in url:
            return 200, r.get("teleray") or flux_teleray()
        if "odre.opendatasoft" in url:
            return 200, r.get("ecogaz") or flux_ecogaz()
        if "franceseisme" in url:
            return (200, r["seismes"]) if "seismes" in r else (204, b"")
        if "hubeau" in url:
            return 200, r.get("hubeau") or json.dumps(decaler(
                "hubeau-al2.json", "date_obs", MATIN - timedelta(minutes=10), liste="data")).encode()
        raise AssertionError("adresse inattendue : " + url)


class Reponse(io.BytesIO):
    status = 200


def urlopen_du_monde(monde):
    """Faux urllib.request.urlopen, pour le calcul carburants (copie de
    releve.py, qui n'utilise pas commun.http)."""
    def urlopen(requete, timeout=None):
        url = getattr(requete, "full_url", requete)
        monde.appels.append(url)
        if "carburants" in monde.pannes and HOTES["carburants"] in url:
            raise urllib.error.URLError("flux injoignable (test)")
        r = monde.remplacements
        if "/exports/json" in url:
            return Reponse(json.dumps(r["flux"]).encode() if "flux" in r else FLUX_BRUT)
        if "flux-instantane-v2/records" in url:
            numero = re.search(r"code_departement%3D%22(\w+)%22", url).group(1)
            debut = int(re.search(r"offset=(\d+)", url).group(1))
            lot = [s for s in r.get("flux", FLUX) if s.get("code_departement") == numero][debut:debut + 100]
            return Reponse(json.dumps({"results": lot}).encode())
        raise AssertionError("adresse inattendue : " + url)
    return urlopen


class FauxServeur:
    """Remplace smtplib.SMTP (et SMTP_SSL) et garde les messages « envoyes »
    avec leur enveloppe : serveur, port, chiffrement, identifiant, mot de
    passe, expediteur et destinataires reellement remis."""
    messages, connexions, panne = [], [], None
    chiffrement = "starttls"

    def __init__(self, hote, port, **kwargs):
        if FauxServeur.panne == "connexion":
            raise OSError("reseau")
        self.trace = {"hote": hote, "port": port, "chiffrement": self.chiffrement}
        FauxServeur.connexions.append(self.trace)

    def __enter__(self): return self
    def __exit__(self, *args): return False
    def starttls(self, context=None): self.trace["starttls"] = True
    def ehlo(self): pass
    def auth_plain(self, challenge=None): return ""

    def auth(self, methode, fonction):
        self.trace.update(identifiant=self.user, motdepasse=self.password)
        if FauxServeur.panne == "motdepasse":
            raise smtplib.SMTPAuthenticationError(535, b"BadCredentials")

    def send_message(self, message, from_addr=None, to_addrs=None):
        if FauxServeur.panne == "expediteur":
            raise smtplib.SMTPSenderRefused(553, b"sender not allowed", from_addr)
        self.trace.update(enveloppe_de=from_addr, enveloppe_a=list(to_addrs))
        FauxServeur.messages.append(message)
        return {}


class FauxServeurSSL(FauxServeur):
    chiffrement = "ssl"


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp)
        dossier = os.path.join(self.temp, "departements")
        shutil.copytree(bulletin.DOSSIER, dossier)
        for d in os.listdir(dossier):
            etat = os.path.join(dossier, d, "etat-envoi.json")
            if os.path.exists(etat):
                os.remove(etat)
        FauxServeur.messages, FauxServeur.connexions, FauxServeur.panne = [], [], None
        meteofrance._jeton = None
        wcs.vider()
        commun.regler_fuseau()
        propres = {k: v for k, v in os.environ.items() if k not in SECRETS
                   and k not in ("ECOWATT_SIGNAUX", "VIGICRUES_LU")}
        for p in (mock.patch.object(bulletin, "DOSSIER", dossier), mock.patch.object(smtplib, "SMTP", FauxServeur),
                  mock.patch.object(smtplib, "SMTP_SSL", FauxServeurSSL),
                  mock.patch.dict(os.environ, {**propres, **SECRETS}, clear=True),
                  mock.patch.object(calcul, "datetime", reference_releve.Fige),
                  mock.patch.object(commun.time, "sleep", lambda s: None),
                  mock.patch.object(bulletin, "RACINE", self.temp)):
            p.start()
            self.addCleanup(p.stop)
        shutil.copy(os.path.join(RACINE, "parametres_communs.json"), self.temp)
        self.p = bulletin.charger_parametres("63")
        self.carnet = os.path.join(dossier, "63", "historique.csv")
        with open(self.carnet, "wb") as fh:
            fh.write(historique(sans_jour=True))

    def presentation_precedente(self):
        """Ces controles portent sur la presentation d'avant l'habillage
        Valtod, qui reste le secours : reglage "habillage": "precedent"."""
        chemin = os.path.join(self.temp, "parametres_communs.json")
        with open(chemin, encoding="utf-8") as fh:
            reglages = json.load(fh)
        reglages["habillage"] = "precedent"
        with open(chemin, "w", encoding="utf-8") as fh:
            json.dump(reglages, fh)

    def modifier_envoi_63(self, transformer):
        chemin = os.path.join(bulletin.DOSSIER, "63", "parametres.json")
        with open(chemin, encoding="utf-8") as fh:
            p = json.load(fh)
        transformer(p)
        with open(chemin, "w", encoding="utf-8") as fh:
            json.dump(p, fh, ensure_ascii=False)

    def lire_carnet(self):
        with open(self.carnet, encoding="utf-8") as fh:
            return fh.read()

    def lancer(self, *options, monde=None, maintenant=MATIN, numero="63"):
        """Execute le programme ; renvoie (journal, erreur ou None)."""
        sortie, erreur, monde = io.StringIO(), None, monde or Monde()
        with mock.patch.object(commun, "http", monde.http), \
                mock.patch.object(urllib.request, "urlopen", urlopen_du_monde(monde)), redirect_stdout(sortie):
            try:
                bulletin.main([numero, *options], maintenant)
            except SystemExit as err:
                erreur = str(err)
        return sortie.getvalue(), erreur

    def page(self, monde=None, maintenant=MATIN):
        monde = monde or Monde()
        with mock.patch.object(commun, "http", monde.http), \
                mock.patch.object(urllib.request, "urlopen", urlopen_du_monde(monde)), redirect_stdout(io.StringIO()):
            donnees = bulletin.rassembler(self.p, maintenant)
            html, texte = mise_en_page.construire(donnees, essai=True)
        return donnees["resultats"], html, texte

    def source(self, module, monde=None, maintenant=MATIN):
        monde = monde or Monde()
        with mock.patch.object(commun, "http", monde.http), \
                mock.patch.object(urllib.request, "urlopen", urlopen_du_monde(monde)), redirect_stdout(io.StringIO()):
            return module.lire(self.p, maintenant)


def carte(**niveaux):
    """Carte de vigilance reelle, avec des niveaux modifies pour le 63.
    carte(aujourdhui={"5": 3}) : neige-verglas en orange."""
    d = json.loads(echantillon("vigilance-carte.json"))
    for periode, cle in zip(d["product"]["periods"], ("aujourdhui", "demain")):
        for domaine in periode["timelaps"]["domain_ids"]:
            if domaine["domain_id"] != "63":
                continue
            for identifiant, couleur in niveaux.get(cle, {}).items():
                item = next((p for p in domaine["phenomenon_items"] if p["phenomenon_id"] == identifiant), None)
                if item is None:
                    item = {"phenomenon_id": identifiant, "timelaps_items": []}
                    domaine["phenomenon_items"].append(item)
                item["phenomenon_max_color_id"] = couleur
                item["timelaps_items"] = [
                    {"begin_time": periode["begin_validity_time"], "end_time": "2026-12-16T21:00:00Z"
                     if cle == "aujourdhui" else periode["end_validity_time"], "color_id": couleur}]
    return json.dumps(d).encode()


class BulletinNormal(Base):
    def test_toutes_les_sources(self):
        resultats, html, texte = self.page()
        for nom, r in resultats.items():
            attendu = SANS_OBJET if nom in ABSENTES else HORS_SAISON if nom in ("forets", "uv", "canicule") else OK
            self.assertEqual(r.statut, attendu, (nom, r.avertissements))
            self.assertEqual(r.avertissements, [], nom)
        for attendu in ("Veille sécurité civile 63", "Mercredi 16 décembre 2026", "Neige-verglas", "Clermont-Ferrand",
                        "Hors saison", "1,938&nbsp;€", "Inforoute 63", "Service d’essai", "ODbL"):
            self.assertIn(attendu, html)
        self.assertNotIn(">n.d.<", html)
        self.assertNotIn("None", texte)
        self.assertNotIn("%(", html)

    def test_signature_et_contact_du_service(self):
        """Signature et contact viennent des reglages du service qui envoie."""
        _, erreur = self.lancer()
        self.assertIsNone(erreur)
        page = FauxServeur.messages[0].get_body(("html",)).get_content()
        self.assertIn("mailto:contact@messagerie.invalid", page)
        self.assertNotIn("contact@valtod.fr", page)

    def test_reglages_a_remplir(self):
        """Messagerie d'exemple, ou variable absente : rien ne part."""
        self.modifier_envoi_63(lambda e: e["envoi"].update(serveur=courriel.SERVEUR_EXEMPLE))
        _, erreur = self.lancer("--essai")
        self.assertIn("indiquer votre messagerie", erreur)
        self.modifier_envoi_63(lambda e: e["envoi"].update(serveur="smtp.messagerie.invalid"))
        with mock.patch.dict(os.environ, {"COURRIEL_TEST": ""}):
            _, erreur = self.lancer("--essai")
        self.assertIn("COURRIEL_TEST", erreur)
        self.assertEqual(FauxServeur.messages, [])

    def test_envoi_unique_et_rattrapage(self):
        journal, erreur = self.lancer()
        self.assertIsNone(erreur, journal)
        self.assertEqual(len(FauxServeur.messages), 1)
        message = FauxServeur.messages[0]
        self.assertEqual(message["Subject"], "Veille sécurité civile 63 - mercredi 16 décembre 2026")
        self.assertEqual(message["From"].addresses[0].display_name, "Veille sécurité civile 63")
        self.assertEqual(message["From"].addresses[0].addr_spec, "veille@messagerie.invalid")
        self.assertEqual(message["Reply-To"], "contact@messagerie.invalid")
        self.assertEqual(message["To"], "veille@messagerie.invalid")
        self.assertEqual(message["Bcc"], "lecteur@exemple.invalid")
        self.assertTrue(message["Message-ID"].endswith("@messagerie.invalid>"))
        # Remis au seul destinataire, connexion SSL/TLS d'emblee.
        self.assertEqual(FauxServeur.connexions[0], {
            "hote": "smtp.messagerie.invalid", "port": 465, "chiffrement": "ssl", "identifiant": "veille@messagerie.invalid",
            "motdepasse": "Mot de passe 9!", "enveloppe_de": "veille@messagerie.invalid",
            "enveloppe_a": ["lecteur@exemple.invalid"]})
        self.assertEqual([p.get_content_type() for p in message.iter_parts()], ["text/plain", "multipart/related"])
        self.assertLess(len(message.get_body(("html",)).get_content().encode("utf-8")), 100 * 1024)
        journal, erreur = self.lancer(maintenant=MATIN + timedelta(hours=1))
        self.assertIn("deja envoye", journal)
        self.assertEqual(len(FauxServeur.messages), 1)
        self.lancer("--force")
        self.assertEqual(len(FauxServeur.messages), 2)
        self.lancer(maintenant=MATIN + timedelta(days=1), monde=Monde(pannes=HOTES))
        self.assertEqual(len(FauxServeur.messages), 3)      # le lendemain, il repart

    def test_mode_essai(self):
        journal, erreur = self.lancer("--essai")
        self.assertIsNone(erreur, journal)
        message = FauxServeur.messages[0]
        self.assertEqual(message["Bcc"], "essai@messagerie.invalid")
        self.assertTrue(message["Subject"].startswith("[ESSAI] "))
        # Meme expediteur que l'envoi reel ; seule l'adresse d'essai recoit.
        self.assertEqual(message["From"].addresses[0].addr_spec, "veille@messagerie.invalid")
        self.assertEqual(message["Reply-To"], "contact@messagerie.invalid")
        self.assertEqual(FauxServeur.connexions[0]["hote"], "smtp.messagerie.invalid")
        self.assertEqual(FauxServeur.connexions[0]["enveloppe_a"], ["essai@messagerie.invalid"])
        self.assertFalse(bulletin.deja_envoye("63", MATIN.date()))

    def test_aucun_secret_dans_le_journal_ni_le_courriel(self):
        journal, _ = self.lancer(monde=Monde(pannes=["air", "electricite"]))
        contenu = journal + str(FauxServeur.messages[0].get_body(("html",)).get_content())
        for valeur in list(SECRETS.values())[:8] + ["JETONATMO", "JETONRTE", "JETONMETEO", "lecteur@exemple"]:
            self.assertNotIn(valeur, contenu)


class Pannes(Base):
    def test_une_source_en_panne_n_arrete_rien(self):
        self.presentation_precedente()
        for nom in set(HOTES) - DISCRETES:
            with self.subTest(source=nom):
                FauxServeur.messages = []
                journal, erreur = self.lancer("--force", monde=Monde(pannes=[nom]))
                self.assertIsNone(erreur, journal)
                self.assertEqual(len(FauxServeur.messages), 1)
                self.assertRegex(journal, r"::warning title=%s : n\.d\." % nom)
                html = FauxServeur.messages[0].get_body(("html",)).get_content()
                self.assertIn("non lu" if nom in SILENCIEUSES else "n.d.", html)
                self.assertEqual("Vigilance météo indisponible" in html, nom == "vigilance")

    def test_tout_en_panne_le_bulletin_part_quand_meme(self):
        self.presentation_precedente()
        journal, erreur = self.lancer(monde=Monde(pannes=HOTES))
        self.assertIsNone(erreur, journal)
        html = FauxServeur.messages[0].get_body(("html",)).get_content()
        self.assertLess(html.index("Vigilance météo indisponible"), html.index("Vigilance météo du département"))
        self.assertIn("https://vigilance.meteofrance.fr", html)
        self.assertIn("Aucun point d’attention dans les données reçues", html)

    def test_format_imprevu(self):
        """Une source qui change de format donne n.d., pas un plantage."""
        for nom in ("carte", "vigicrues", "vigieau", "historique", "episodes"):
            with self.subTest(source=nom):
                FauxServeur.messages = []
                _, erreur = self.lancer("--force", monde=Monde(**{nom: b'{"tout": "a change"}'}))
                self.assertIsNone(erreur)
                self.assertEqual(len(FauxServeur.messages), 1)

    def test_rubrique_defaillante(self):
        self.presentation_precedente()
        def casse(page, b):
            page.h("debut")
            raise KeyError("x")
        blocs = [(n, casse if n == "Santé" else f) for n, f in mise_en_page.BLOCS]
        with mock.patch.object(mise_en_page, "BLOCS", blocs):
            journal, erreur = self.lancer()
        self.assertIsNone(erreur)
        self.assertIn("::warning title=mise en page", journal)
        self.assertIn("Prix des carburants", FauxServeur.messages[0].get_body(("html",)).get_content())

    def test_courriel_en_panne(self):
        for panne in ("connexion", "motdepasse", "expediteur"):
            with self.subTest(panne=panne):
                FauxServeur.panne = panne
                journal, erreur = self.lancer()
                self.assertIn("ECHEC D'ENVOI", erreur)      # croix rouge
                self.assertIn("::error", journal)
                self.assertFalse(bulletin.deja_envoye("63", MATIN.date()))
        FauxServeur.panne = None                            # le rattrapage envoie
        _, erreur = self.lancer(maintenant=MATIN + timedelta(hours=1))
        self.assertIsNone(erreur)
        self.assertEqual(len(FauxServeur.messages), 1)

    def test_secrets_de_courriel_absents(self):
        for nom in ("COURRIEL_DESTINATAIRES", "SMTP_MOTDEPASSE_SERVICE"):
            with mock.patch.dict(os.environ, {nom: ""}):
                _, erreur = self.lancer()
            self.assertIn(nom, erreur)
        self.assertEqual(FauxServeur.messages, [])


class Vigilance(Base):
    def test_orange_avec_bulletin(self):
        monde = Monde(carte=carte(aujourdhui={"5": 3, "1": 2}, demain={"5": 2}),
                      textes=echantillon("vigilance-textes.json"))
        resultats, html, texte = self.page(monde)
        v = resultats["vigilance"]
        self.assertEqual(v.niveau, commun.ORANGE)
        self.assertEqual([l["cle"] for l in v.detail["lignes"][:2]], ["neige_verglas", "vent"])
        self.assertIn("perturbation neigeuse", html)
        self.assertNotIn("Passage en vigilance orange.", html)
        self.assertIn("vigilance orange neige-verglas aujourd’hui", texte)
        self.assertIn("vigilance jaune vent violent aujourd’hui", texte)
        self.assertIn("vigilance jaune neige-verglas demain", texte)
        self.assertIn("jusqu’à 22 h", texte)
        self.assertIn("border-left:6px solid #FF8A00", html)

    def test_jaune_sans_bulletin(self):
        _, html, texte = self.page(Monde(carte=carte(aujourdhui={"3": 2})))
        self.assertIn("Vigilance jaune aujourd’hui (orages)", html)
        self.assertIn("Pas de bulletin de suivi", texte)

    def test_texte_en_panne_sans_effet_sur_la_carte(self):
        resultats, html, _ = self.page(Monde(textes=SourceIndisponible("erreur 500")))
        self.assertEqual(resultats["vigilance"].statut, OK)
        self.assertEqual(len(resultats["vigilance"].avertissements), 1)
        self.assertIn("Bulletin de Météo-France</i> : n.d.", html)

    def test_carte_de_la_veille_au_soir(self):
        """Carte de 16 h non remplacee le lendemain : J+1 devient le jour."""
        r = self.source(vigilance, Monde(carte=carte(demain={"7": 2})), MATIN + timedelta(days=1))
        self.assertEqual(r.niveau, commun.JAUNE)
        self.assertIsNone(r.detail["demain"])
        with self.assertRaises(SourceIndisponible):
            self.source(vigilance, maintenant=MATIN + timedelta(days=2))

    def test_la_donnee_l_emporte_sur_le_calendrier(self):
        r = self.source(vigilance, Monde(carte=carte(aujourdhui={"6": 2})))
        canicule = next(l for l in r.detail["lignes"] if l["cle"] == "canicule")
        self.assertFalse(canicule["hors_saison"])
        self.assertEqual(canicule["niveaux"][0], commun.JAUNE)

    def test_phenomene_absent_en_pleine_saison(self):
        self.p["saisons"]["canicule"] = ["12-01", "12-31"]
        r = self.source(vigilance)
        canicule = next(l for l in r.detail["lignes"] if l["cle"] == "canicule")
        self.assertFalse(canicule["hors_saison"])
        self.assertIn("phenomene absent de la carte : canicule", r.avertissements)

    def test_avalanches_seulement_si_demandees(self):
        self.assertNotIn("avalanches", [l["cle"] for l in self.source(vigilance).detail["lignes"]])
        self.p["phenomenes_supplementaires"] = ["avalanches"]
        self.assertIn("avalanches", [l["cle"] for l in self.source(vigilance, Monde(
            carte=carte(aujourdhui={"8": 2}))).detail["lignes"]])


class AutresSources(Base):
    def test_temperatures(self):
        r = self.source(temperatures)
        self.assertFalse(r.detail["maximales"])
        self.assertEqual([p["valeur"] for p in r.detail["points"]], [6, 7, 5])    # 6,47 / 6,81 / 5,19 (GRIB)
        ete = datetime(2026, 7, 14, 7, 1, tzinfo=PARIS)
        wcs.vider()
        r = self.source(temperatures, Monde(
            capacites=b"TEMPERATURE__SPECIFIC_HEIGHT_LEVEL_ABOVE_GROUND___2026-07-14T03.00.00Z"), ete)
        self.assertTrue(r.detail["maximales"])
        wcs.vider()
        with self.assertRaises(SourceIndisponible):         # previsions perimees
            self.source(temperatures, maintenant=ete)

    def test_forets(self):
        self.assertEqual(self.source(forets).statut, HORS_SAISON)
        ete = datetime(2026, 7, 14, 7, 1, tzinfo=PARIS)
        with self.assertRaises(SourceIndisponible):         # muette en pleine saison
            self.source(forets, maintenant=ete)
        csv = "date;num_dep;niveau_j1;niveau_j2;nom_dep\n2026-07-13T14:50:07Z;63;3;2;Puy-de-Dôme\n".encode()
        r = self.source(forets, Monde(forets=csv), ete)
        self.assertEqual((r.statut, r.niveau), (OK, commun.ORANGE))
        self.assertIn("danger élevé, modéré demain", r.texte)
        csv = csv.replace(b"2026-07-13", b"2026-12-15")     # publiee hors calendrier
        self.assertEqual(self.source(forets, Monde(forets=csv)).niveau, commun.ORANGE)

    def test_crues(self):
        d = json.loads(echantillon("vigicrues.json"))
        for t in d["features"]:
            if t["properties"]["CdEntCru"] in ("AL12", "LC145"):    # LC145 : hors du departement
                t["properties"]["NivInfViCr"] = 3 if t["properties"]["CdEntCru"] == "AL12" else 4
        r = self.source(vigicrues, Monde(vigicrues=json.dumps(d).encode()))
        self.assertEqual((r.niveau, r.texte), (commun.ORANGE, "Vigicrues · Dore amont (orange)"))
        with self.assertRaises(SourceIndisponible):
            self.source(vigicrues, maintenant=MATIN + timedelta(days=4))

    def test_crues_lues_par_un_autre_ordinateur(self):
        """Vigicrues bloque certains ordinateurs de GitHub : lire-vigicrues.yml
        le lit ailleurs et transmet le releve dans VIGICRUES_LU."""
        with mock.patch.object(commun, "http", Monde().http):
            releve = vigicrues.telecharger()
        releve["troncons"]["AL13"][1] = 2
        panne = Monde(pannes=["crues"])
        with mock.patch.dict(os.environ, {"VIGICRUES_LU": json.dumps(releve)}):
            self.assertEqual(self.source(vigicrues, panne).texte, "Vigicrues · Dore aval (jaune)")
            self.assertEqual(panne.appels, [])                    # aucun appel de plus au site
            with self.assertRaises(SourceIndisponible):           # releve perime refuse
                self.source(vigicrues, panne, MATIN + timedelta(days=4))
        for abime in ("", "{}", "pas du json", '{"heure":"2026-12-16T08:55:00Z","troncons":{}}', "[]"):
            with mock.patch.dict(os.environ, {"VIGICRUES_LU": abime}):
                self.assertEqual(self.source(vigicrues).niveau, commun.VERT)       # lecture directe
                with self.assertRaises(SourceIndisponible):
                    self.source(vigicrues, panne)

    def test_crues_insister_seulement_si_c_est_utile(self):
        """Ordinateur bloque : deux essais. Reponse illisible (le 18/12) : passager."""
        panne = Monde(pannes=["crues"])
        with self.assertRaises(SourceIndisponible):
            self.source(vigicrues, panne)
        self.assertEqual(len(panne.appels), 2)
        reponses = iter([b"<html>maintenance</html>", b'{"features": []}', echantillon("vigicrues.json")])
        with mock.patch.object(commun, "http", lambda *a, **k: (200, next(reponses))):
            self.assertIn("AL12", vigicrues.telecharger()["troncons"])

    def test_crues_niveau_de_meteo_france_si_vigicrues_est_muet(self):
        for couleur, niveau in ((1, commun.VERT), (3, commun.ORANGE)):
            r, html, _ = self.page(Monde(pannes=["crues"], carte=carte(aujourdhui={"4": couleur})))
            self.assertEqual((r["crues"].statut, r["crues"].niveau), (OK, niveau))
            self.assertIn("détail Vigicrues non reçu", html)
            self.assertIn("Vigicrues&nbsp;: n.d.", html)
        self.assertIn("Crues&nbsp;: vigilance orange du département", html)
        r, _, _ = self.page(Monde(pannes=["crues", "vigilance"]))
        self.assertEqual(r["crues"].statut, ND)

    def test_routes(self):
        ferme = "<n:roadOrCarriagewayOrLaneManagementType>roadClosed</n:roadOrCarriagewayOrLaneManagementType>"
        voies = "<n:roadOrCarriagewayOrLaneManagementType>laneClosures</n:roadOrCarriagewayOrLaneManagementType>"
        neige = ("<n:drivingConditionType>hazardous</n:drivingConditionType>"
                 "<n:weatherRelatedRoadConditionType>snowOnTheRoad</n:weatherRelatedRoadConditionType>")
        gestion = "RoadOrCarriagewayOrLaneManagement"
        r = self.source(routes, Monde(routes=datex(
            AILLEURS,
            situation("Issoire", "WeatherRelatedRoadConditions", plus=neige),
            situation("Issoire", gestion, plus=ferme, fin="2026-12-18T18:00:00+01:00"),
            situation("Issoire", gestion, "N89", plus=voies, fin="2026-12-16T18:00:00+01:00"),    # court
            situation("Issoire", gestion, "N89", plus=voies, fin="2026-12-30T18:00:00+01:00",
                      textes=[("description", "Alternat de nuit")]),
            situation("Issoire", gestion, plus=ferme, fin="2026-12-16T06:00:00+01:00"),           # termine
            situation("Issoire", gestion, plus=ferme, debut="2026-12-19T06:00:00+01:00"),         # plus tard
            situation("Issoire", "VehicleObstruction"), situation("Issoire", "SpeedManagement"),
            situation("Saint-Germain-près-Herment", "Accident", latitude=48.0, longitude=2.0))))  # homonyme
        self.assertEqual([(e["categorie"], "/".join(e["routes"])) for e in r.detail["evenements"]],
                         [("Fermé", "A75"), ("Hiver", "A75"), ("Travaux", "RN 89")])
        self.assertEqual(r.detail["evenements"][0]["periode"], "jusqu’au 18 décembre")
        self.assertIn("neige sur la chaussée, circulation dangereuse", r.detail["evenements"][1]["description"])
        with self.assertRaises(SourceIndisponible):
            self.source(routes, Monde(routes=datex(AILLEURS, publication="2026-12-15T06:45:00+01:00")))

    def test_cols_fermes_pour_l_hiver(self):
        """Un rappel sur une ligne, pas une alerte (phrases reelles, Savoie, 29/12/2026)."""
        hiver = ("<n:roadOrCarriagewayOrLaneManagementType>closedPermanentlyForTheWinter"
                 "</n:roadOrCarriagewayOrLaneManagementType>")
        gestion = "RoadOrCarriagewayOrLaneManagement"
        flux = [AILLEURS] + [
            situation("Issoire", gestion, route, plus=hiver, fin="2027-05-28T18:00:00+02:00", textes=[("description", t)])
            for route, t in (("D902", "Fermeture du col de l'Iseran pour la période hivernale. Habituellement le col est fermé."),
                             ("D925", "Fermeture hivernale du Cormet de Roselend. Habituellement le col est fermé."),
                             ("D926", "Route barrée."))]
        r, html, texte = self.page(Monde(routes=datex(*flux)))
        self.assertEqual(r["routes"].detail["evenements"], [])
        self.assertIn("Fermés pour l’hiver : RD 902 (col de l'Iseran), RD 925 (Cormet de Roselend), RD 926 (à Issoire).", texte)
        self.assertIn("Aucune autre fermeture, aucun accident", texte)
        self.assertNotIn("RD 902 à Issoire", texte)               # pas un point d'attention
        self.assertIn("Cormet de Roselend", html)

    def test_air(self):
        r = self.source(atmo)
        self.assertEqual(r.niveau, commun.VERT)
        self.assertIn("indice Clermont-Ferrand moyen aujourd’hui et demain", r.texte)
        episode = json.dumps({"features": [{"properties": {
            "date_ech": "2026-12-16", "etat": e, "lib_pol": p, "date_maj": "2026-12-15T15:25:05+01:00"}}
            for e, p in (("ALERTE SUR PERSISTANCE", "PM10"), ("PAS DE DEPASSEMENT", "O3"))]}).encode()
        r = self.source(atmo, Monde(episodes=episode))
        self.assertEqual(r.niveau, commun.ORANGE)
        self.assertIn("alerte sur persistance (PM10)", r.texte)
        # Episodes absents mais indice connu : donnee partielle, signalee.
        r = self.source(atmo, Monde(episodes=b'{"features": []}'))
        self.assertIsNone(r.niveau)
        self.assertTrue(r.avertissements)

    def test_electricite_lue_une_seule_fois(self):
        signaux = json.dumps(json.loads(echantillon("ecowatt.json"))["signals"])
        monde = Monde(pannes=["electricite"])
        with mock.patch.dict(os.environ, {"ECOWATT_SIGNAUX": signaux}):
            self.assertEqual(self.source(ecowatt, monde).niveau, commun.VERT)
        self.assertEqual(monde.appels, [])
        tendu = json.loads(signaux)
        tendu[0]["dvalue"] = 3
        with mock.patch.dict(os.environ, {"ECOWATT_SIGNAUX": json.dumps(tendu)}):
            self.assertEqual(self.source(ecowatt).niveau, commun.ROUGE)

    def test_eau_couleurs_validees(self):
        for valeur, niveau in ((None, 0), ("vigilance", 1), ("alerte", 2), ("alerte_renforcee", 2), ("crise", 3)):
            fiche = json.dumps([{"code": "63", "niveauGraviteMax": valeur}]).encode()
            self.assertEqual(self.source(vigieau, Monde(vigieau=fiche)).niveau, niveau)
        # L'encadre des points d'attention prend la couleur du plus grave.
        _, html, _ = self.page(Monde(vigieau=json.dumps([{"code": "63", "niveauGraviteMax": "crise"}]).encode()))
        self.assertIn("border-left:6px solid #D9291C", html)
        self.assertIn("Restrictions d’eau&nbsp;: crise", html)
        _, html, _ = self.page(Monde(vigieau=json.dumps([{"code": "63", "niveauGraviteMax": None}]).encode()))
        self.assertNotIn("Restrictions d’eau&nbsp;:", html)

    def test_antennes(self):
        r = self.source(antennes)
        self.assertEqual((r.detail["total"], r.detail["avant"], r.detail["communes"]), (3, 5, []))
        self.assertEqual(r.detail["date"], date(2026, 12, 15))
        self.assertTrue(self.source(antennes, Monde(sites=12)).detail["communes"])
        _, html, _ = self.page(Monde(sites=40))
        self.assertIn("40 antennes mobiles hors service", html)
        with self.assertRaises(SourceIndisponible):
            self.source(antennes, Monde(jours_arcep=("2026-12-10",)))

    def test_sante(self):
        r = self.source(sante)
        self.assertEqual((r.detail["semaine"], r.detail["lundi"]), (50, date(2026, 12, 7)))
        grippe = r.detail["lignes"][0]
        self.assertAlmostEqual(grippe["urgences"], 0.746, places=3)
        self.assertAlmostEqual(grippe["urgences_avant"], 0.470, places=3)
        self.assertEqual(grippe["tendance_urgences"], 1)
        self.assertEqual([sante.tendance(*x) for x in ((1.0, 1.05), (2.0, 1.0), (1.0, 2.0), (None, 1.0), (0.0, 0.0))],
                         [0, 1, -1, None, 0])
        with self.assertRaises(SourceIndisponible):
            self.source(sante, maintenant=MATIN + timedelta(days=40))


    def test_sante_en_entier_le_jour_de_la_mise_a_jour_seulement(self):
        self.presentation_precedente()
        def corps(i):
            return FauxServeur.messages[i].get_body(("html",)).get_content()
        self.lancer()
        self.lancer("--force")                                  # renvoi le meme jour
        self.lancer(maintenant=MATIN + timedelta(days=1))       # le lendemain : rappel
        self.lancer(maintenant=MATIN + timedelta(days=2))
        self.assertIn("Mise à jour de la semaine", corps(0))
        self.assertIn("Mise à jour de la semaine", corps(1))
        for i in (2, 3):
            self.assertNotIn("Mise à jour de la semaine", corps(i))
            self.assertIn("bulletin du mercredi 16 décembre", corps(i))
            self.assertIn("jeudi 24 décembre", corps(i))

    def test_ordre_des_rubriques_et_fleches(self):
        _, html, _ = self.page()
        noms = [nom for nom, _ in mise_en_page.BLOCS if nom not in ABSENTES_BLOCS]
        self.assertEqual(len(noms), len(mise_en_page.BLOCS) - len(ABSENTES_BLOCS))
        rangs = [html.index(">%s<" % nom) for nom in noms]
        self.assertEqual(rangs, sorted(rangs))
        for nom in ABSENTES_BLOCS:                              # ni montagne, ni mer, ni ete
            self.assertNotIn(">%s<" % nom, html)
        self.assertIn("#D9291C", mise_en_page.fleche(1))        # hausse en rouge
        self.assertIn("#0A9A6C", mise_en_page.fleche(-1))       # baisse en vert


class Carburants(Base):
    def test_chiffres_calcules_sur_le_flux_national(self):
        gazole, e10 = self.source(carburants).detail["lignes"]
        with open(reference_releve.ATTENDU, encoding="utf-8") as fh:
            attendu = json.load(fh)["scenarios"]["normal"]["jour"]
        self.assertAlmostEqual(gazole["prix"], attendu["gazole"][0], places=9)
        self.assertEqual((gazole["ruptures"], gazole["stations"], gazole["ruptures_veille"]), (4, 119, 4))
        self.assertEqual((e10["ruptures"], e10["stations"]), (1, 102))
        self.assertAlmostEqual(gazole["variation"], (attendu["gazole"][0] - 2.1613) / 2.1613 * 100, places=9)
        self.assertEqual(mise_en_page.nombre(gazole["taux"], 1), "3,4")

    def test_aucune_lecture_du_depot_carburants(self):
        """Ni GitHub, ni jeton, ni attente : seul le flux public est lu."""
        monde = Monde()
        self.source(carburants, monde)
        self.assertTrue(monde.appels)
        self.assertTrue(all("data.economie.gouv.fr" in url for url in monde.appels), monde.appels)
        for nom in ("carburants.py", "carburants_calcul.py"):
            with open(os.path.join(RACINE, "sources", nom), encoding="utf-8") as fh:
                code = fh.read()
            for interdit in ("api.github.com", "JETON_LECTURE_CARBURANTS", "time.sleep(PAS"):
                self.assertNotIn(interdit, code)

    def test_flux_injoignable(self):
        """Export, secours departement par departement et repli : tout echoue.
        Seule la rubrique carburants passe en « n.d. »."""
        self.presentation_precedente()
        journal, erreur = self.lancer(monde=Monde(pannes=["carburants"]))
        self.assertIsNone(erreur, journal)
        self.assertIn("flux national des prix", journal)
        html = FauxServeur.messages[0].get_body(("html",)).get_content()
        self.assertIn("relevé du jour non reçu", html)
        self.assertNotIn("2026-12-16,63,gazole,", self.lire_carnet())

    def test_export_tronque_refuse(self):
        """4 680 stations au lieu de 9 700 : l'export est refuse (3 essais),
        le departement est alors interroge seul, comme dans releve.py."""
        tronque = FLUX[:4680]
        monde = Monde(flux=tronque)
        with mock.patch.object(calcul, "recuperer_par_departement", lambda: None):
            gazole = self.source(carburants, monde).detail["lignes"][0]
        self.assertEqual(sum("/exports/json" in url for url in monde.appels), 3)
        self.assertTrue(any("/records" in url for url in monde.appels))
        self.assertIsNotNone(gazole["prix"])

    def test_chute_des_stations(self):
        """Moins de 90 % des stations de la veille : rubrique « n.d. », bulletin envoye."""
        with open(self.carnet, "a", encoding="utf-8") as fh:
            fh.write("\n2026-12-15,63,gazole-rupture,4,200\n")
        journal, erreur = self.lancer()
        self.assertIsNone(erreur, journal)
        self.assertIn("Donnees incompletes : 119 stations dans le departement, contre 200", journal)
        self.assertEqual(len(FauxServeur.messages), 1)

    def test_sans_historique(self):
        """Nouveau departement sans carnet : prix et ruptures publies, evolution et veille « n.d. »."""
        os.remove(self.carnet)
        gazole = self.source(carburants).detail["lignes"][0]
        self.assertIsNotNone(gazole["prix"])
        self.assertIsNone(gazole["variation"])
        self.assertIsNone(gazole["ruptures_veille"])


class CarnetCarburants(Base):
    def lignes_du_jour(self):
        return [l for l in self.lire_carnet().splitlines() if l.startswith("2026-12-16,")]

    def test_complete_apres_un_envoi_reel(self):
        journal, erreur = self.lancer()
        self.assertIsNone(erreur, journal)
        lignes = self.lignes_du_jour()
        self.assertEqual([l.split(",")[2] for l in lignes], ["e10", "e10-rupture", "gazole", "gazole-rupture"])
        self.assertIn("2026-12-16,63,gazole-rupture,4.0000,119", lignes)
        self.assertIn("2026-11-16,63,gazole,2.1613,108", self.lire_carnet())
        # Le lendemain, la veille est lue dans le carnet.
        demain = self.source(carburants, maintenant=MATIN + timedelta(days=1)).detail["lignes"][0]
        self.assertEqual(demain["ruptures_veille"], 4)

    def test_rien_en_essai_ni_sans_envoi(self):
        self.lancer("--essai")
        self.assertEqual(self.lignes_du_jour(), [])
        FauxServeur.panne = "connexion"
        self.lancer()
        self.assertEqual(self.lignes_du_jour(), [])

    def test_un_incident_du_carnet_ne_fait_pas_echouer_l_envoi(self):
        """Le courriel est parti : l'etat d'envoi doit etre enregistre, sinon le rattrapage renverrait."""
        with mock.patch.object(carburants, "enregistrer", mock.Mock(side_effect=OSError("disque plein"))):
            journal, erreur = self.lancer()
        self.assertIsNone(erreur, journal)
        self.assertIn("carnet non complete", journal)
        self.assertTrue(bulletin.deja_envoye("63", MATIN.date()))


class Identite(unittest.TestCase):
    """Memes donnees d'entree, meme resultat que releve.py (depot carburants)."""

    def test_identique_aux_resultats_de_releve_py(self):
        """Resultats de releve.py enregistres dans echantillons/attendu-releve.json."""
        with open(reference_releve.ATTENDU, encoding="utf-8") as fh:
            enregistre = json.load(fh)
        # Meme version de Python que releve.py sur GitHub (3.11) : identite au
        # dernier chiffre pres. Sinon, a 9 decimales (voir arrondir()).
        exact = enregistre["python"] == "%d.%d" % sys.version_info[:2]
        forme = (lambda x: x) if exact else reference_releve.arrondir
        for nom, contenu in reference_releve.scenarios().items():
            with self.subTest(scenario=nom, exact=exact):
                self.assertEqual(forme(reference_releve.resultats_securite_civile(contenu)),
                                 forme(enregistre["scenarios"][nom]))

    @unittest.skipUnless(os.path.isdir(CARBURANTS), "dossier carburants absent")
    def test_identique_a_releve_py_en_direct(self):
        """Lance le releve.py du moment (dossier carburants) : memes resultats,
        et fonctions copiees identiques au caractere pres."""
        import inspect
        depot = CARBURANTS
        for nom, contenu in reference_releve.scenarios().items():
            with self.subTest(scenario=nom):      # meme Python pour les deux : identite exacte
                self.assertEqual(reference_releve.resultats_securite_civile(contenu),
                                 reference_releve.resultats_releve(depot, contenu))
        releve = reference_releve.charger_releve(depot)
        for nom, objet in vars(calcul).items():
            if inspect.isfunction(objet) and objet.__module__ == calcul.__name__ and nom != "regler":
                with self.subTest(fonction=nom):
                    self.assertEqual(inspect.getsource(objet), inspect.getsource(getattr(releve, nom)))
            elif nom.isupper() and not nom.startswith("_") and nom not in ("DEPARTEMENT", "FICHIER_HISTORIQUE"):
                with self.subTest(reglage=nom):
                    self.assertEqual(objet, getattr(releve, nom))


class InitialiserHistorique(Base):
    """Copie des tests du depot carburants : l'archive du jour J decrit la fin
    de journee, elle est enregistree a J+1 ; jamais la date du jour ; jamais
    d'ecrasement ; fraicheur jugee a la date de l'archive."""

    def setUp(self):
        super().setUp()
        os.remove(self.carnet)
        p = mock.patch.object(initialiser, "DOSSIER_DEPARTEMENTS", bulletin.DOSSIER)
        p.start()
        self.addCleanup(p.stop)
        self.aujourdhui = datetime.now(PARIS).date()

    def prix_de(self, jour_archive):
        return 1.5 + jour_archive.toordinal() % 100 / 100.0

    def archive(self, jour, age_des_prix=0):
        """10 stations dans le departement, 9 100 ailleurs."""
        with open(os.path.join(bulletin.DOSSIER, "63", "communes.csv"), encoding="utf-8") as fh:
            ville = list(csv.DictReader(fh, delimiter=";"))[0]["commune"]
        maj = (jour - timedelta(days=age_des_prix)).isoformat() + " 18:00:00"
        prix = "".join('<prix nom="%s" maj="%s" valeur="%.3f"/>' % (nom, maj, self.prix_de(jour))
                       for nom in ("Gazole", "E10"))
        pdv = '<pdv cp="%s"><ville>%s</ville>' + prix + "</pdv>"
        return ("<pdv_liste>" + pdv % ("63000", ville) * 10 + pdv % ("69000", "Ailleurs") * 9100
                + "</pdv_liste>").encode("utf-8")

    def initialiser(self, jours, age_des_prix=0):
        demandees = []

        def telecharger(jour):
            demandees.append(jour)
            return self.archive(jour, age_des_prix)

        with mock.patch.object(initialiser, "telecharger", telecharger), redirect_stdout(io.StringIO()):
            initialiser.main(["63", str(jours)])
        calcul.regler("63", self.carnet)
        return calcul.charger_historique(), demandees

    def jour_moins(self, n):
        return (self.aujourdhui - timedelta(days=n)).isoformat()

    def test_archive_enregistree_au_lendemain(self):
        table, demandees = self.initialiser(3)
        self.assertEqual(demandees, [self.aujourdhui - timedelta(days=n) for n in (4, 3, 2)])
        self.assertEqual({cle[0] for cle in table}, {self.jour_moins(n) for n in (3, 2, 1)})
        for archive in demandees:
            lendemain = (archive + timedelta(days=1)).isoformat()
            for cle, _ in calcul.CARBURANTS:
                self.assertAlmostEqual(table[(lendemain, "63", cle)][0], self.prix_de(archive))

    def test_aucune_ligne_a_la_date_du_jour(self):
        for jours in (1, 30):
            with self.subTest(jours=jours):
                table, demandees = self.initialiser(jours)
                self.assertNotIn(self.aujourdhui.isoformat(), {cle[0] for cle in table})
                self.assertIn(self.jour_moins(1), {cle[0] for cle in table})
                self.assertNotIn(self.aujourdhui - timedelta(days=1), demandees)

    def test_valeur_presente_jamais_ecrasee(self):
        calcul.regler("63", self.carnet)
        cle = (self.jour_moins(1), "63", "gazole")
        calcul.enregistrer_historique({cle: (3.2109, "77")})
        table, _ = self.initialiser(2)
        self.assertEqual(table[cle], (3.2109, "77"))
        self.assertIn((self.jour_moins(1), "63", "e10"), table)

    def test_fraicheur_jugee_a_la_date_de_l_archive(self):
        limite = calcul.FRAICHEUR_MAX_JOURS
        table, _ = self.initialiser(1, age_des_prix=limite + 1)
        self.assertEqual(table, {})
        table, _ = self.initialiser(1, age_des_prix=limite)
        self.assertIn((self.jour_moins(1), "63", "gazole"), table)


class Depot(Base):
    def test_dossiers_des_departements(self):
        self.assertIn("63", bulletin.departements())
        for numero in bulletin.departements():
            with self.subTest(departement=numero):
                p = bulletin.charger_parametres(numero)
                self.assertTrue(1 <= len(p["temperatures"]) <= 4)
                communes = routes.charger_communes(os.path.join(p["dossier"], "communes.csv"))
                self.assertGreater(len(communes), 10)
                for point in p["temperatures"]:
                    proche = min(routes.distance_km(point["latitude"], point["longitude"], c[1], c[2])
                                 for c in communes.values())
                    # Polynesie : la mairie d'un atoll peut etre loin de sa station.
                    self.assertLess(proche, 40 if numero == "987" else 10, point["nom"])
                for cle in p["phenomenes_supplementaires"]:
                    self.assertIn(cle, vigilance.SUPPLEMENTAIRES)
                for periode in p["saisons"].values():
                    self.assertTrue(all(re.fullmatch(r"\d\d-\d\d", x) for x in periode))
                envoi = courriel.reglages(p)              # bloc "envoi" complet
                self.assertIn(envoi["secret_motdepasse"], SECRETS)

    def test_loire_envoi_complet(self):
        """Le 42 part comme le 63 : meme expediteur, son nom, son bandeau."""
        journal, erreur = self.lancer(numero="42")
        self.assertIsNone(erreur)
        message = FauxServeur.messages[0]
        self.assertIn("Veille sécurité civile 42", message["Subject"])
        self.assertEqual(message["From"].addresses[0].display_name, "Veille sécurité civile 42")
        self.assertEqual(message["From"].addresses[0].addr_spec, "veille@messagerie.invalid")
        texte = message.get_body(("plain",)).get_content()
        for lieu in ("Saint-Étienne", "Roanne", "inforoute42.fr"):
            self.assertIn(lieu, texte)
        for lieu in ("Clermont-Ferrand", "Puy-de-Dôme", "inforoute-63"):
            self.assertNotIn(lieu, texte)
        self.assertFalse(bulletin.deja_envoye("63", MATIN.date()))

    def test_deuxieme_departement(self):
        """Ajouter un departement = ajouter un dossier."""
        dossier = os.path.join(bulletin.DOSSIER, "99")        # numero fictif
        shutil.copytree(os.path.join(bulletin.DOSSIER, "63"), dossier)
        chemin = os.path.join(dossier, "parametres.json")
        with open(chemin, encoding="utf-8") as fh:
            p = json.load(fh)
        p.update(departement="99", nom="Essai")
        with open(chemin, "w", encoding="utf-8") as fh:
            json.dump(p, fh)
        _, erreur = self.lancer(numero="99")
        self.assertIsNone(erreur)
        message = FauxServeur.messages[0]
        self.assertIn("Veille sécurité civile 99", message["Subject"])
        self.assertFalse(bulletin.deja_envoye("63", MATIN.date()))

    def test_gmail(self):
        """Gmail : port 587 (STARTTLS), espaces du mot de passe d'application retires."""
        self.modifier_envoi_63(lambda p: p["envoi"].update(serveur="smtp.gmail.com", port=587, secret_motdepasse="SMTP_MOTDEPASSE"))
        _, erreur = self.lancer()
        self.assertIsNone(erreur)
        connexion = FauxServeur.connexions[0]
        self.assertEqual((connexion["hote"], connexion["chiffrement"], connexion["motdepasse"]),
                         ("smtp.gmail.com", "starttls", "secretsmtpxxyyyy"))

    def test_bloc_envoi_incomplet(self):
        """Un bloc incomplet arrete tout, sans envoi."""
        self.modifier_envoi_63(lambda p: p["envoi"].pop("secret_motdepasse"))
        _, erreur = self.lancer()
        self.assertIn("incomplet", erreur)
        self.assertIn("secret_motdepasse", erreur)
        self.assertEqual(FauxServeur.messages, [])

    def test_saisons(self):
        hiver = ["11-01", "03-31"]
        self.assertTrue(commun.en_saison(date(2026, 12, 16), hiver))
        self.assertTrue(commun.en_saison(date(2027, 3, 31), hiver))
        self.assertFalse(commun.en_saison(date(2027, 4, 1), hiver))
        self.assertFalse(commun.en_saison(date(2026, 12, 16), ["06-01", "09-15"]))


# ------------------------------------------------------------ version 2

def page_html(i=0):
    return FauxServeur.messages[i].get_body(("html",)).get_content()


def messages_grib(octets):
    """Messages GRIB2 bruts d'un fichier (pour composer des echantillons)."""
    morceaux, pos = [], 0
    while True:
        pos = octets.find(b"GRIB", pos)
        if pos < 0:
            return morceaux
        total = int.from_bytes(octets[pos + 8:pos + 16], "big")
        morceaux.append(octets[pos:pos + total])
        pos += total


def observation(code, heure, **valeurs):
    ligne = {"geo_id_insee": code, "validity_time": heure.strftime("%Y-%m-%dT%H:%M:%SZ"),
             "rr1": None, "fxi": None, "sss": None}
    ligne.update(valeurs)
    return ligne


def paquet(*lignes):
    return json.dumps(list(lignes)).encode()


HEURE_OBS = datetime(2026, 12, 16, 5, 0, tzinfo=commun.ZoneInfo("UTC"))      # 6 h a Paris


class Observations(Base):
    def test_lecture(self):
        r = self.source(observations)
        self.assertEqual(r.statut, OK)
        d = r.detail
        # La ligne de plus de 24 h (40 mm, 144 km/h) est ignoree.
        self.assertEqual((d["pluie"]["valeur"], d["pluie"]["station"]), (26.0, "Superbesse, commune de Besse-et-Saint-Anastaise"))
        self.assertEqual((round(d["rafale"]["valeur"]), d["rafale"]["station"]), (78, "Superbesse, commune de Besse-et-Saint-Anastaise"))
        self.assertEqual((round(d["neige"]["valeur"]), d["neige"]["station"]), (4, "Superbesse, commune de Besse-et-Saint-Anastaise"))
        self.assertEqual((d["stations"], r.heure.hour), (4, 6))
        self.assertEqual(observations.attention(r, self.p["bilan_24h"]), [])
        _, html, texte = self.page()
        self.assertLess(html.index("Températures minimales"), html.index("Observé ces dernières 24 h"))
        self.assertLess(html.index("Observé ces dernières 24 h"), html.index("Autres risques suivis"))
        self.assertIn("Pluie, cumul le plus fort : 26,0 mm (Superbesse, commune de Besse-et-Saint-Anastaise)", texte)
        self.assertIn("Rafale la plus forte : 78 km/h (Superbesse, commune de Besse-et-Saint-Anastaise)", texte)
        self.assertIn("Neige fraîche, plus forte hausse : 4 cm (Superbesse, commune de Besse-et-Saint-Anastaise)", texte)
        self.assertIn("Météo-France, observations des dernières 24&nbsp;h&nbsp;: 6&nbsp;h", html)
        self.assertNotIn("°C (Superbesse)", texte)          # pas de temperatures

    def test_seuils(self):
        def avec(pluie, rafale_ms, neige_m):
            return Monde(observations=paquet(
                observation("63113001", HEURE_OBS - timedelta(hours=1), rr1=pluie, fxi=rafale_ms, sss=0.0),
                observation("63113001", HEURE_OBS, rr1=0.0, fxi=1.0, sss=neige_m)))
        r = self.source(observations, avec(49.9, 33.2, 0.099))       # 119,5 km/h, 9,9 cm
        self.assertEqual(observations.attention(r, self.p["bilan_24h"]), [])
        r = self.source(observations, avec(50.0, 33.4, 0.10))        # 120,2 km/h, 10 cm
        points = observations.attention(r, self.p["bilan_24h"])
        self.assertEqual(points, ["50,0 mm de pluie en 24 h à Clermont-Ferrand",
                                  "rafale de 120 km/h en 24 h à Clermont-Ferrand",
                                  "10 cm de neige fraîche en 24 h à Clermont-Ferrand"])
        _, html, _ = self.page(avec(62.0, 20.0, 0.0))
        self.assertIn("62,0&nbsp;mm de pluie en 24&nbsp;h à Clermont-Ferrand", html)
        # Sujet sans echelle de couleur : pastille bleue.
        self.assertIn('<span style="color:%s;">●</span>&nbsp;62,0' % mise_en_page.BLEU, html)

    def test_neige_non_mesuree(self):
        r = self.source(observations, Monde(observations=paquet(
            observation("63113001", HEURE_OBS, rr1=1.0, fxi=10.0))))
        self.assertFalse(r.detail["neige_mesuree"])
        self.assertIsNone(r.detail["neige"])
        _, html, texte = self.page(Monde(observations=paquet(observation("63113001", HEURE_OBS, rr1=1.0, fxi=10.0))))
        self.assertNotIn("Neige fraîche", texte)

    def test_donnees_perimees(self):
        with self.assertRaises(SourceIndisponible):
            self.source(observations, maintenant=MATIN + timedelta(hours=3))
        self.assertEqual(self.source(observations, maintenant=MATIN + timedelta(hours=1, minutes=55)).statut, OK)
        with self.assertRaises(SourceIndisponible):           # paquet vide
            self.source(observations, Monde(observations=b"[]"))

    def test_liste_des_stations_en_panne(self):
        r = self.source(observations, Monde(stations_obs=SourceIndisponible("erreur 500")))
        self.assertEqual(r.statut, OK)
        self.assertEqual(r.detail["pluie"]["station"], "Besse-et-Saint-Anastaise")
        self.assertTrue(r.avertissements)

    def test_noms_des_stations(self):
        communes = observations.communes_par_code(self.p["dossier"])
        for numero, nom, attendu in (
                ("63236003", "LE MONT-DORE_SAPC", "Mont-Dore"),
                ("63319002", "ST-ANTHEME", "Saint-Anthème"),
                ("63345002", "ST-GENES-CHPLLE-INRAE", "Saint-Genès-Champanelle"),
                ("63113001", "CLERMONT-FD", "Clermont-Ferrand"),
                ("63298001", "LA RENAUDIE", "La Renaudie"),
                ("63263005", "FONTAINE-DU-BER_SAPC", "Fontaine-du-Ber, commune d’Orcines"),
                ("63236003", None, "Mont-Dore"),
                ("99999001", "ST-JEAN-SUR-MER_SAPC", "Saint-Jean-sur-Mer"),      # commune inconnue
                ("99999001", None, "99999001")):
            self.assertEqual(observations.nom_affiche(numero, nom, communes), attendu)

    def test_panne(self):
        resultats, html, _ = self.page(Monde(pannes=["observations"]))
        self.assertEqual(resultats["observations"].statut, ND)
        self.assertIn("Météo-France, observations · donnée non reçue ce matin", html)


class IndiceUV(Base):
    ETE = datetime(2026, 12, 22, 7, 1, tzinfo=PARIS)        # date de l'echantillon

    def setUp(self):
        super().setUp()
        self.p["saisons"]["uv"] = ["12-01", "12-31"]        # echantillon d'hiver, traite « en saison »

    def test_hors_saison(self):
        self.p["saisons"]["uv"] = ["04-01", "09-30"]
        monde = Monde()
        r = self.source(uv, monde)
        self.assertEqual(r.statut, HORS_SAISON)
        self.assertFalse([u for u in monde.appels if "EURW1S40" in u])
        _, html, texte = self.page()
        self.assertIn("Indice UV : hors saison (Météo-France · indice UV suivi du 1er avril au 30 septembre)", texte)
        self.assertIn("Météo-France, indice UV&nbsp;: hors saison", html)

    def test_lecture_et_categories(self):
        monde = Monde()
        r = self.source(uv, monde, self.ETE)
        self.assertEqual(r.statut, OK)
        # Journee du 22/12 : message dont la periode se termine le 23/12 a 0 h UTC.
        self.assertEqual([(p["nom"], p["valeur"], p["categorie"]) for p in r.detail["points"]],
                         [("Clermont-Ferrand", 0, "faible"), ("Besse-et-Saint-Anastaise", 1, "faible")])
        self.assertEqual(r.detail["ciel"], "nuageux")
        self.assertEqual((r.heure.day, r.heure.hour), (21, 13))        # reseau de 12 h UTC, la veille
        self.assertEqual(r.avertissements, [])
        # Valeurs brutes identiques a celles d'ecCodes (bibliotheque de reference).
        self.assertAlmostEqual(r.detail["points"][0]["brut"], 0.4755859375, places=6)
        self.assertAlmostEqual(r.detail["points"][1]["brut"], 0.7705078125, places=6)
        # La veille, c'est l'autre message du meme fichier qui sert.
        veille = self.source(uv, maintenant=self.ETE - timedelta(days=1, hours=-14))     # 21/12 a 21 h
        self.assertAlmostEqual(veille.detail["points"][0]["brut"], 0.69140625, places=6)
        categories = self.p["seuils_uv"]["categories"]
        self.assertEqual([uv.categorie(i, categories) for i in (0, 2, 3, 5, 6, 7, 8, 10, 11, 14)],
                         ["faible", "faible", "modéré", "modéré", "élevé", "élevé", "très élevé", "très élevé",
                          "extrême", "extrême"])
        # Le reseau de 0 h du jour (pas encore publie a 7 h) a ete essaye d'abord.
        self.assertIn("referencetime=2026-12-22T00:00:00Z", monde.appels[1])

    def test_affichage_neutre_et_seuil(self):
        monde = Monde()
        with mock.patch.object(commun, "http", monde.http), \
                mock.patch.object(urllib.request, "urlopen", urlopen_du_monde(monde)), redirect_stdout(io.StringIO()):
            donnees = bulletin.rassembler(self.p, self.ETE)
        html, texte = mise_en_page.construire(donnees, essai=True)
        self.assertIn("Indice UV : faible (Météo-France · indice maximal du jour, Clermont-Ferrand 0 (faible)", texte)
        ligne_uv = html[html.index("Indice UV"):][:900]
        for couleur in ("#12C394", "#FFD500", "#FF8A00", "#D9291C"):      # couleurs de vigilance absentes
            self.assertNotIn(couleur, ligne_uv)
        for valeur, attendu in ((10, False), (11, True)):
            donnees["resultats"]["uv"].detail.update(maximum=valeur, categorie=uv.categorie(
                valeur, self.p["seuils_uv"]["categories"]))
            points = [t for _, t in mise_en_page.points_attention(donnees)]
            self.assertEqual(any(t.startswith("indice UV") for t in points), attendu, valeur)

    def test_api_en_panne_fichier_public(self):
        monde = Monde(uv_api=SourceIndisponible("public-api.meteofrance.fr a repondu par l'erreur 403"))
        r = self.source(uv, monde, self.ETE)
        self.assertEqual(r.statut, OK)
        self.assertIn("fichier public", r.avertissements[0])
        self.assertTrue([u for u in monde.appels if "meteofrance-pnt.s3" in u])

    def test_ciel_clair_si_ciel_nuageux_absent(self):
        clair = b"".join(m for m in messages_grib(echantillon("uv-auvergne.grib2"))
                         if grib2.messages(m)[0]["parametre"] == 50)
        r = self.source(uv, Monde(uv=clair), self.ETE)
        self.assertEqual(r.detail["ciel"], "clair")

    def test_donnees_perimees_et_fichier_illisible(self):
        with self.assertRaises(SourceIndisponible):          # aucun reseau couvrant le 26/12
            self.source(uv, maintenant=datetime(2026, 12, 26, 7, 1, tzinfo=PARIS))
        with self.assertRaises(SourceIndisponible):
            self.source(uv, Monde(uv=b"GRIB" + b"\0" * 40), self.ETE)

    def test_decodeur_ccsds(self):
        """Fichier reel complet (2 Mo) non conserve : le decodeur a ete compare
        a ecCodes sur 1 200 points le 21/12/2026. Ici, l'echantillon reduit."""
        valeurs = [m["valeurs"]([(45.7797, 3.0865), (46.5, 2.0)]) for m in grib2.messages(echantillon("uv-auvergne.grib2"))]
        self.assertAlmostEqual(valeurs[2][0], 0.7357919216, places=6)
        self.assertIsNone(valeurs[0][1])                     # point masque (section 6)
        with self.assertRaises(grib2.FormatInattendu):
            grib2.messages(b"rien")


class Hauteurs(Base):
    def vigilance_al2(self, niveau=2):
        d = json.loads(echantillon("vigicrues.json"))
        for t in d["features"]:
            if t["properties"]["CdEntCru"] == "AL2":
                t["properties"]["NivInfViCr"] = niveau
        return json.dumps(d).encode()

    def test_rien_hors_vigilance(self):
        monde = Monde()
        with mock.patch.object(commun, "http", monde.http), \
                mock.patch.object(urllib.request, "urlopen", urlopen_du_monde(monde)), redirect_stdout(io.StringIO()):
            donnees = bulletin.rassembler(self.p, MATIN)
        self.assertIsNone(donnees["hauteurs"])
        self.assertFalse([u for u in monde.appels if "hubeau" in u])
        html, _ = mise_en_page.construire(donnees, essai=True)
        self.assertNotIn("Hauteurs d’eau", html)
        self.assertNotIn("Hub’Eau", html)

    def test_vigilance_jaune(self):
        self.presentation_precedente()
        journal, erreur = self.lancer("--essai", monde=Monde(vigicrues=self.vigilance_al2()))
        self.assertIsNone(erreur, journal)
        html = page_html()
        self.assertIn("Hauteurs d’eau, Alagnon", html)
        self.assertIn("Bousselorgues 0,4", html)
        self.assertIn("en 6&nbsp;h", html)
        self.assertIn("Hub’Eau, hydrométrie&nbsp;:", html)
        self.assertLess(html.index("&nbsp;Crues<"), html.index("Hauteurs d’eau, Alagnon"))
        self.assertLess(html.index("Hauteurs d’eau, Alagnon"), html.index("Pollution de l’air"))

    def test_hub_eau_muet_pendant_une_vigilance(self):
        self.presentation_precedente()
        journal, _ = self.lancer("--essai", monde=Monde(vigicrues=self.vigilance_al2(), pannes=["hauteurs"]))
        self.assertIn("Hub’Eau · hauteurs n.d.", page_html())
        self.assertIn("::warning title=hauteurs : n.d.", journal)

    def test_tendance_et_anciennete(self):
        reglages = self.p["hauteurs"]
        fin = MATIN - timedelta(minutes=5)

        def serie(ecart_mm):
            return [(fin - timedelta(hours=6), 1000.0), (fin, 1000.0 + ecart_mm)]
        self.assertEqual(hauteurs.mesure(serie(50), MATIN, reglages)["tendance"], "en hausse")
        self.assertEqual(hauteurs.mesure(serie(-50), MATIN, reglages)["tendance"], "en baisse")
        self.assertEqual(hauteurs.mesure(serie(10), MATIN, reglages)["tendance"], "stable")
        m = hauteurs.mesure([(fin, 1234.0)], MATIN, reglages)
        self.assertEqual((m["hauteur_m"], m["tendance"]), (1.234, None))            # tendance n.d.
        self.assertIsNone(hauteurs.mesure(serie(0), MATIN + timedelta(hours=4), reglages))   # trop ancienne

    def test_long_cours_d_eau(self):
        """Douze stations au plus, celles ou l'eau monte le plus, et jamais le
        niveau d'une retenue, exprime en altitude."""
        from habillage import securite
        fin = MATIN - timedelta(minutes=5)
        mesures = {"S%02d" % i: [(fin - timedelta(hours=6), 1000.0), (fin, 1000.0 + 50 * i)] for i in range(20)}
        mesures["S00"] = [(fin, 398200.0)]                     # 398,2 m : une altitude
        self.p["stations_hauteurs"]["AL2"] = [[c, "Station %s." % c] for c in sorted(mesures)]
        monde = Monde(vigicrues=self.vigilance_al2())
        with mock.patch.object(commun, "http", monde.http), \
                mock.patch.object(urllib.request, "urlopen", urlopen_du_monde(monde)), \
                mock.patch.object(hauteurs, "series", return_value=mesures), redirect_stdout(io.StringIO()):
            donnees = bulletin.rassembler(self.p, MATIN)
        troncon = donnees["hauteurs"].detail["troncons"][0]
        self.assertEqual([s["code"] for s in troncon["stations"]], ["S%02d" % i for i in range(19, 7, -1)])
        self.assertEqual(troncon["autres"], 7)
        pages = list(mise_en_page.construire(donnees, essai=True)) + [securite.construire(donnees)[0]]
        for page in pages:
            self.assertIn("Station S19.", page)
            self.assertNotIn("Station S07.", page)
            self.assertNotIn("Station S00.", page)
            self.assertIn("et 7 autres stations, sans hausse plus forte", page.replace("&nbsp;", " "))

    def test_toutes_les_stations_d_un_cours_d_eau_ordinaire(self):
        lignes = [{"nom": "A", "hauteur_m": 1.0, "ecart_cm": 3.0}, {"nom": "B"}] + [{"nom": "C"}] * 11
        self.assertEqual(hauteurs.choisir(lignes, 12), (lignes, 0))

    def test_crues_de_secours_sans_troncons(self):
        monde = Monde(pannes=["crues"], carte=carte(aujourdhui={"4": 2}))
        with mock.patch.object(commun, "http", monde.http), \
                mock.patch.object(urllib.request, "urlopen", urlopen_du_monde(monde)), redirect_stdout(io.StringIO()):
            donnees = bulletin.rassembler(self.p, MATIN)
        self.assertEqual(donnees["hauteurs"].statut, ND)


class Teleray(Base):
    def test_temps_normal_rien_sauf_le_pied_de_page(self):
        r = self.source(teleray)
        self.assertEqual((r.statut, r.detail["alertes"]), (OK, []))
        self.assertEqual(teleray.attention(r), [])
        _, html, _ = self.page()
        self.assertNotIn("radioactivité", html.lower())
        self.assertIn("ASNR, réseau Téléray (Clermont-Ferrand)&nbsp;: lu à 7&nbsp;h&nbsp;01, dernière mesure 6&nbsp;h&nbsp;50",
                      html)

    def test_information_en_bleu(self):
        fond = 112                                      # bruit de fond de l'echantillon
        r = self.source(teleray, Monde(teleray=flux_teleray(pics=[(3, fond + 46), (2, fond + 42)])))
        (niveau, texte), = teleray.attention(r)
        self.assertEqual(niveau, 0)
        self.assertRegex(texte, r"\+4[56] nSv/h au-dessus du bruit de fond \(11[23] nSv/h\), mesure de 6 h 30")
        self.assertIn("le plus souvent d’origine naturelle (pluie, radon) ; analysé par l’ASNR", texte)
        self.assertIn("mesure validée", texte)

    def test_mesure_isolee_ignoree(self):
        r = self.source(teleray, Monde(teleray=flux_teleray(pics=[(3, 300)])))
        self.assertEqual(teleray.attention(r), [])

    def test_orange(self):
        fond = 112
        monde = Monde(teleray=flux_teleray(pics=[(5, fond + 130), (4, fond + 120)]))
        r = self.source(teleray, monde)
        (niveau, texte), = teleray.attention(r)
        self.assertEqual(niveau, commun.ORANGE)
        self.assertIn("limite de 1 mSv/an", texte)
        _, html, _ = self.page(monde)
        self.assertIn("border-left:6px solid #FF8A00", html)

    def test_donnees_perimees(self):
        with self.assertRaises(SourceIndisponible):
            self.source(teleray, maintenant=MATIN + timedelta(hours=4))

    def test_panne_visible_au_pied_de_page(self):
        r, html, _ = self.page(Monde(pannes=["teleray"]))
        self.assertEqual(r["teleray"].statut, ND)
        self.assertIn("ASNR, réseau Téléray (Clermont-Ferrand)&nbsp;: non lu", html)

    def test_sans_balise(self):
        self.p["balises_teleray"] = []
        self.assertEqual(self.source(teleray).statut, SANS_OBJET)


class Ecogaz(Base):
    def test_vert_rien_sauf_le_pied_de_page(self):
        r = self.source(ecogaz)
        self.assertEqual((r.statut, r.niveau, r.detail["demain"]), (OK, commun.VERT, commun.VERT))
        _, html, _ = self.page()
        self.assertNotIn("signal Ecogaz", html)
        self.assertIn("Ecogaz (GRTgaz, Teréga, via ODRÉ)&nbsp;: lu à 7&nbsp;h&nbsp;01", html)

    def test_couleurs(self):
        for couleurs, niveau, extrait in (((1, 2), 1, "signal Ecogaz jaune demain"),
                                          ((3, 1), 2, "signal Ecogaz orange aujourd’hui, le réseau de gaz est dans "
                                                      "une situation tendue ; demain : vert"),
                                          ((4, 4), 3, "très tendue, des ordres de délestage")):
            r = self.source(ecogaz, Monde(ecogaz=flux_ecogaz(couleurs=couleurs)))
            (n, texte), = ecogaz.attention(r)
            self.assertEqual(n, niveau)
            self.assertIn(extrait, texte)

    def test_signal_du_jour_absent(self):
        with self.assertRaises(SourceIndisponible):
            self.source(ecogaz, Monde(ecogaz=flux_ecogaz(jour=MATIN.date() + timedelta(days=1))))

    def test_panne_visible_au_pied_de_page(self):
        _, html, _ = self.page(Monde(pannes=["ecogaz"]))
        self.assertIn("Ecogaz (GRTgaz, Teréga, via ODRÉ)&nbsp;: non lu", html)


class Simulation(Base):
    def test_simulation_en_essai(self):
        self.presentation_precedente()
        journal, erreur = self.lancer("--essai", "--simulation")
        self.assertIsNone(erreur, journal)
        message = FauxServeur.messages[0]
        self.assertTrue(message["Subject"].startswith("[ESSAI][SIMULATION] Veille sécurité civile 63"))
        self.assertEqual(FauxServeur.connexions[0]["enveloppe_a"], ["essai@messagerie.invalid"])
        html = page_html()
        self.assertIn("Simulation – données fictives, ne pas diffuser", html)
        self.assertLess(html.index("Simulation – données fictives"), html.index("Veille sécurité civile 63</div>"))
        texte = message.get_body(("plain",)).get_content()
        for attendu in ("SIMULATION – DONNÉES FICTIVES, NE PAS DIFFUSER",
                        "crues : Alagnon [simulé] (jaune)", "Hauteurs d'eau, Alagnon [simulé] (jaune) : Bousselorgues",
                        "radioactivité ambiante à Clermont-Ferrand [simulé] : +130 nSv/h",
                        "gaz : signal Ecogaz orange aujourd’hui", "62,4 mm de pluie en 24 h",
                        "rafale de 131 km/h", "14 cm de neige fraîche",
                        "indice UV extrême : Clermont-Ferrand [simulé] 11"):
            self.assertIn(attendu, texte)
        self.assertIn("border-left:6px solid #FF8A00", html)
        self.assertIn("SIMULATION : alarmes forcees", journal)
        # Rien d'enregistre : ni etat-envoi.json ni carnet des carburants.
        self.assertFalse(os.path.exists(bulletin.fichier_etat("63")))
        self.assertNotIn("2026-12-16,63,", self.lire_carnet())

    def test_vigicrues_muet_reste_n_d_au_pied_de_page(self):
        self.presentation_precedente()
        self.lancer("--essai", "--simulation", monde=Monde(pannes=["crues"]))
        html = page_html()
        self.assertIn("tronçon AL2 [simulé]", html)
        self.assertIn("Vigicrues&nbsp;: n.d.", html)

    def test_hauteurs_fictives_si_hub_eau_muet(self):
        journal, _ = self.lancer("--essai", "--simulation", monde=Monde(pannes=["hauteurs"]))
        self.assertIn("Bousselorgues [simulé] 1,20&nbsp;m, en hausse", page_html())

    def test_impossible_en_envoi_reel(self):
        for options in (("--simulation",), ("--force", "--simulation")):
            _, erreur = self.lancer(*options)
            self.assertIn("--essai", erreur)
        self.assertEqual(FauxServeur.messages, [])
        self.assertFalse(bulletin.deja_envoye("63", MATIN.date()))


class AjouterUnDepartement(unittest.TestCase):
    """Stations de hauteur d'eau et balises Teleray trouvees par le programme
    « Ajouter un departement » (outils/preparer_departement.py)."""

    def test_stations_et_balises(self):
        import preparer_departement as preparer
        carre = {"type": "Polygon", "coordinates": [[[3.0, 45.0], [4.0, 45.0], [4.0, 46.0], [3.0, 46.0], [3.0, 45.0]]]}
        formes = preparer.formes_des_communes([{"contour": carre}])

        def lire(url):
            if "TronEntVigiCru" in url:
                return {"ListEntVigiCru": [{"aNMoinsUn": [
                    {"CdEntVigiCruInferieur": "K0000001", "TypEntVigiCruInferieur": "7", "LbEntVigiCruInferieur": "Ici"},
                    {"CdEntVigiCruInferieur": "XX", "TypEntVigiCruInferieur": "8", "LbEntVigiCruInferieur": "Autre"}]}]}
            if "stations/items" in url:
                return {"features": [
                    {"geometry": {"coordinates": [3.084, 45.777]}, "properties": {"irsnId": 1052, "publicName": "CLERMONT-FERRAND"}},
                    {"geometry": {"coordinates": [139.7, 35.6]}, "properties": {"irsnId": 1000, "publicName": "TOKYO-JAPON"}}]}
            if "measures/items" in url:
                return {"features": [{"properties": {"measurementDate": "2026-12-21T18:00:00+00:00", "bruitdefond": 110}},
                                     {"properties": {"measurementDate": "2026-12-21T19:00:00+00:00", "bruitdefond": 112}}]}
            raise AssertionError(url)
        with mock.patch.object(preparer, "lire", lire):
            self.assertEqual(preparer.stations_des_troncons(["AL5"]), {"AL5": [["K0000001", "Ici"]]})
            self.assertEqual(preparer.balises_du_departement(formes),
                             [{"id": 1052, "nom": "Clermont-Ferrand", "bruit_de_fond": 112}])


class Habillage(Base):
    """Presentation Valtod (dossier habillage/)."""

    def html(self, i=0):
        page = FauxServeur.messages[i].get_body(("html",)).get_content()
        net = re.sub(r"<!--.*?-->|<style.*?</style>|<head.*?</head>", "", page, flags=re.S)
        return page, " ".join(re.sub(r"<[^>]+>", " ", net).replace("\u00a0", " ").replace("&nbsp;", " ").split())

    def test_images_jointes_et_toutes_utilisees(self):
        journal, erreur = self.lancer()
        self.assertIsNone(erreur, journal)
        self.assertNotIn("habillage Valtod impossible", journal)
        page, _ = self.html()
        jointes = {p["Content-ID"].strip("<>"): p for p in FauxServeur.messages[0].walk()
                   if p.get_content_type() == "image/jpeg"}
        self.assertEqual(set(re.findall(r'src="cid:([^"]+)"', page)), set(jointes))
        self.assertEqual(len(jointes), 5)
        self.assertNotRegex(page, r'src="https?:')              # rien a telecharger a l'ouverture
        for nom, piece in jointes.items():                      # nom propre au contenu (memoire d'images de Mail, iPhone)
            self.assertIn(hashlib.sha256(piece.get_content()).hexdigest()[:12], nom)
        for piece in jointes.values():
            self.assertEqual(piece.get_content_disposition(), "inline")
            self.assertTrue(piece.get_content().startswith(b"\xff\xd8"))

    def test_images_fixes_presentes_pour_chaque_departement(self):
        """Aucune bibliotheque de dessin n'est installee pour l'envoi."""
        dossier = os.path.join(RACINE, "habillage", "images-fixes")
        attendues = ["coup-oeil", "coup-oeil-suite"] + ["bandeau-securite-%s" % d for d in bulletin.departements()] + [
            "vigilance-%s-%s" % (j, n) for j in ("aujourdhui", "demain") for n in (0, 1, 2, 3, "nd")]
        for nom in attendues:
            self.assertTrue(os.path.isfile(os.path.join(dossier, nom + ".jpg")), nom)

    def test_echec_presentation_precedente(self):
        from habillage import securite
        with mock.patch.object(securite, "construire", side_effect=KeyError("x")):
            journal, erreur = self.lancer()
            self.assertIsNone(erreur, journal)
            self.assertIn("::warning title=habillage Valtod impossible", journal)
            self.assertIn("Vigilance météo du département", self.html()[0])
            with self.assertRaises(KeyError):                   # en essai, l'erreur est signalee
                self.lancer("--essai")

    def test_rubrique_en_panne_isolee(self):
        from habillage import securite
        with mock.patch.object(securite, "bloc_routes", side_effect=KeyError("x")):
            journal, erreur = self.lancer()
        self.assertIsNone(erreur, journal)
        self.assertIn("::warning title=mise en page::Routes nationales", journal)
        texte = self.html()[1]
        self.assertIn("Rubrique non disponible ce matin", texte)
        self.assertIn("Antennes mobiles hors service", texte)

    def test_tout_en_panne(self):
        journal, erreur = self.lancer(monde=Monde(pannes=HOTES))
        self.assertIsNone(erreur, journal)
        texte = self.html()[1]
        for attendu in ("voir vigilance.meteofrance.fr", "Aucun point d’attention Dans les données reçues ce matin",
                        "Crues Vigicrues n.d.", "Prix moyens donnée non reçue ce matin n.d."):
            self.assertIn(attendu, texte)

    def test_vigilance_et_points_d_attention(self):
        self.lancer(monde=Monde(carte=carte(aujourdhui={"3": 3}), pannes=["crues"]))
        page, texte = self.html()
        self.assertIn('alt="Aujourd’hui : vigilance orange"', page)
        self.assertRegex(texte, r"Vigilance orange orages aujourd’hui")
        self.assertIn("Vigicrues n.d.", texte)                  # pied de page

    def test_simulation(self):
        journal, erreur = self.lancer("--essai", "--simulation")
        self.assertIsNone(erreur, journal)
        texte = self.html()[1]
        self.assertLess(texte.index("Simulation – données fictives, ne pas diffuser"), texte.index("établi à"))
        for attendu in ("Hauteurs, Alagnon [simulé]", "Radioactivité ambiante à Clermont-Ferrand [simulé]", "10 points d’attention",
                        "Séisme : magnitude 4,6 à 12 km au nord-est de Clermont-Ferrand [simulé]",
                        "Canicule : moyennes prévues sur 3 jours au-dessus des repères du département"):
            self.assertIn(attendu, texte)


class JetonMeteoFrance(Base):
    """Panne du 28/12/2026 : Meteo-France annule le jeton d'un bulletin des
    qu'un autre programme en demande un."""

    class JetonUnique(Monde):
        """Un seul jeton valable a la fois. `vols` : numeros des appels a
        Meteo-France juste avant lesquels un autre programme prend le sien."""

        def __init__(self, vols=(), **r):
            super().__init__(**r)
            self.vols, self.compte, self.serie, self.demandes, self.refus = set(vols), 0, 0, 0, 0
            self.garde = threading.Lock()

        def http(self, url, donnees=None, entetes=None, delai=40, essais=3, acceptes=()):
            with self.garde:
                if "meteofrance.fr/token" in url:
                    self.serie += 1
                    self.demandes += 1
                    return 200, b'{"access_token":"J%d"}' % self.serie
                if "public-api.meteofrance.fr" in url:
                    self.compte += 1
                    if self.vols == {"toujours"} or self.compte in self.vols:
                        self.serie += 1
                    if entetes["Authorization"] != "Bearer J%d" % self.serie:
                        self.refus += 1
                        if 401 in acceptes:
                            return 401, b'{"description":"Invalid JWT token"}'
                        raise SourceIndisponible("public-api.meteofrance.fr a repondu par l'erreur 401")
            return super().http(url, donnees, entetes, delai, essais, acceptes)

    def test_jeton_annule_en_cours_de_lecture(self):
        for vols in ((2,), (3, 9), (1, 4, 12)):
            meteofrance._jeton = None
            shutil.rmtree(os.path.join(self.temp, "departements", "63", "etat-envoi.json"), ignore_errors=True)
            monde = self.JetonUnique(vols)
            journal, erreur = self.lancer("--force", monde=monde)
            self.assertIsNone(erreur)
            self.assertGreater(monde.refus, 0)
            for nom in ("vigilance", "temperatures", "observations"):
                self.assertRegex(journal, r"(?m)^%s +ok" % nom)
            self.assertNotIn("401", journal)

    def test_sans_concurrent_un_seul_jeton(self):
        monde = self.JetonUnique()
        self.lancer(monde=monde)
        self.assertEqual((monde.demandes, monde.refus), (1, 0))

    def test_refus_permanent_le_bulletin_part_quand_meme(self):
        journal, erreur = self.lancer(monde=self.JetonUnique({"toujours"}))
        self.assertIsNone(erreur)
        self.assertEqual(len(FauxServeur.messages), 1)
        self.assertRegex(journal, r"(?m)^temperatures +n\.d\.")
        self.assertRegex(journal, r"(?m)^forets +hors saison")      # rien n'est attendu en decembre


if __name__ == "__main__":
    unittest.main()
