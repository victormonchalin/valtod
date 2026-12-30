#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests automatiques du releve quotidien et du remplissage de l'historique.

Ils rejouent, sans Internet et sans rien envoyer, les pannes deja
rencontrees ou identifiees lors de l'audit du 12 novembre 2026 :
telechargement tronque, courriel en panne, jours manquants dans
l'historique. Ils verifient aussi que chaque dossier de departements/
est complet et coherent, que le mode essai n'ecrit qu'a l'adresse
d'essai, et qu'une panne sur un departement n'en touche aucun autre.

Chaque test travaille sur une copie temporaire des dossiers de
departements : les fichiers du depot ne sont jamais modifies.

Lancement : python -m unittest discover -s tests -v
"""

import csv
import io
import os
import re
import shutil
import smtplib
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest import mock

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RACINE)
import initialiser_historique  # noqa: E402
import releve  # noqa: E402

# Les tests n'utilisent que leurs propres dossiers, jamais les votres.
DOSSIER_ESSAI = os.path.join(RACINE, "tests", "echantillons", "departements")
releve.DOSSIER_DEPARTEMENTS = DOSSIER_ESSAI
DEPARTEMENTS = releve.departements_disponibles()
SECRETS = ["SMTP_SERVEUR", "SMTP_PORT", "SMTP_UTILISATEUR", "SMTP_MOTDEPASSE",
           "SMTP_MOTDEPASSE_SERVICE", "OBJET_PREFIXE",
           "COURRIEL_DESTINATAIRES", "COURRIEL_EXPEDITEUR", "COURRIEL_TEST"]
COURRIEL = {"SMTP_MOTDEPASSE": "motdepasse",
            "SMTP_MOTDEPASSE_SERVICE": "motdepasse",
            "COURRIEL_TEST": "essai@messagerie.invalid",
            "COURRIEL_DESTINATAIRES": "lecteur@exemple.invalid"}


def lire_communes(numero):
    chemin = os.path.join(DOSSIER_ESSAI, numero, "communes.csv")
    with open(chemin, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh, delimiter=";"))


def identifiants_connus():
    """Identifiants de stations presents dans enseignes.csv, pour que les
    rubriques par type de station soient calculees."""
    with open(os.path.join(RACINE, "enseignes.csv"), encoding="utf-8-sig",
              newline="") as fh:
        return [l["id"] for l in csv.DictReader(fh, delimiter=";")]


IDENTIFIANTS = identifiants_connus()


def fausses_stations(numero, dans_le_departement, ailleurs):
    """Stations inventees, toutes avec un prix du jour :
    `dans_le_departement` stations reparties dans les communes du
    departement, `ailleurs` reparties dans le reste de la metropole."""
    maintenant = datetime.now(timezone.utc).isoformat()
    communes = lire_communes(numero)

    def station(rang, departement, **plus):
        base = {"id": rang, "code_departement": departement,
                "ville": "Ailleurs",
                "gazole_prix": 2.0 + (rang % 20) / 100.0,
                "gazole_maj": maintenant,
                "e10_prix": 1.9 + (rang % 20) / 100.0, "e10_maj": maintenant,
                "gazole_rupture_type": None, "e10_rupture_type": None}
        base.update(plus)
        return base

    autres = [d for d in ("%02d" % n for n in range(1, 96))
              if d not in ("20", numero)]
    stations = []
    for i in range(dans_le_departement):
        commune = communes[i * 7 % len(communes)]
        stations.append(station(i, numero, ville=commune["commune"],
                                code_commune=commune["code_insee"],
                                id=IDENTIFIANTS[i * 37 % len(IDENTIFIANTS)]))
    stations += [station(100000 + i, autres[i % len(autres)])
                 for i in range(ailleurs)]
    return stations


class FauxServeur:
    """Serveur de messagerie factice : garde les courriels au lieu de
    les envoyer."""
    recus = []
    remis_a = []
    identifications = []

    def __init__(self, *args, **kwargs):
        pass

    def starttls(self, **kwargs):
        pass

    def login(self, utilisateur, motdepasse):
        FauxServeur.identifications.append((utilisateur, motdepasse))

    def send_message(self, courriel, from_addr=None, to_addrs=None):
        FauxServeur.recus.append(courriel)
        FauxServeur.remis_a.append(to_addrs)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class Bac(unittest.TestCase):
    """Copie temporaire des dossiers de departements (sans historique ni
    etat d'envoi), secrets effaces."""

    def setUp(self):
        self.dossier = tempfile.mkdtemp()
        racine_bac = os.path.join(self.dossier, "departements")
        for numero in DEPARTEMENTS:
            cible = os.path.join(racine_bac, numero)
            os.makedirs(cible)
            for nom in ("parametres.json", "communes.csv"):
                shutil.copy(os.path.join(DOSSIER_ESSAI, numero, nom),
                            cible)
        self.correctifs = [
            mock.patch.object(releve, "DOSSIER_DEPARTEMENTS", racine_bac),
            mock.patch.dict(os.environ, {}, clear=False),
            mock.patch.object(releve.time, "sleep", lambda s: None),
        ]
        for correctif in self.correctifs:
            correctif.start()
        for nom in SECRETS:
            os.environ.pop(nom, None)
        self.jour = datetime.now(releve.PARIS).strftime("%Y-%m-%d")
        self.ancien_dossier = os.getcwd()
        os.chdir(self.dossier)      # courriel-essai.html s'ecrit ici

    def tearDown(self):
        os.chdir(self.ancien_dossier)
        for correctif in reversed(self.correctifs):
            correctif.stop()
        shutil.rmtree(self.dossier, ignore_errors=True)

    def fichier(self, numero, nom):
        return os.path.join(self.dossier, "departements", numero, nom)

    def jour_moins(self, n):
        return (datetime.now(releve.PARIS).date()
                - timedelta(days=n)).isoformat()

    def ecrire_historique(self, numero, jours_et_stations):
        """Historique contenant, pour chaque (recul en jours, nombre de
        stations), un releve du departement."""
        releve.charger_parametres(numero)
        table = {}
        for recul, stations in jours_et_stations:
            jour = self.jour_moins(recul)
            for cle, _ in releve.CARBURANTS:
                table[(jour, numero, cle)] = (2.0, str(stations))
                table[(jour, numero, cle + releve.SUFFIXE_RUPTURE)] = (
                    3.0, str(stations))
        releve.enregistrer_historique(table)

    def lancer(self, numero, stations_france, reussite=True, options=()):
        """Lance releve.main() avec de fausses donnees et un faux envoi.
        Renvoie (code de sortie, nombre d'envois tentes, journal).
        stations_france=None : tout telechargement est une erreur."""
        tentatives = []

        def donnees():
            if stations_france is None:
                raise AssertionError("aucun telechargement ne devait avoir lieu")
            return stations_france

        def faux_courriel(message, jour, table=None, essai=False):
            tentatives.append(message)
            return reussite

        journal = io.StringIO()
        code = 0
        with mock.patch.object(releve, "recuperer_france", donnees), \
                mock.patch.object(releve, "envoyer_courriel", faux_courriel), \
                redirect_stdout(journal):
            try:
                releve.main([numero] + list(options))
            except SystemExit as arret:
                code = arret.code
        return code, len(tentatives), journal.getvalue()

    def jours_en_historique(self, numero):
        releve.charger_parametres(numero)
        return {cle[0] for cle in releve.charger_historique()}

    def envoye_aujourdhui(self, numero):
        releve.charger_parametres(numero)
        return releve.deja_envoye(self.jour)


# ---------------------------------------------------------------------
#  Dossiers des departements
# ---------------------------------------------------------------------

class DossiersDepartements(unittest.TestCase):
    """Chaque dossier de departements/ doit etre complet et coherent :
    c'est ce test qui signale une erreur en ajoutant un departement."""

    def test_au_moins_un_departement(self):
        self.assertTrue(DEPARTEMENTS)

    def test_parametres_et_communes_coherents(self):
        for numero in DEPARTEMENTS:
            with self.subTest(departement=numero):
                releve.charger_parametres(numero)
                communes = lire_communes(numero)
                self.assertTrue(communes, "communes.csv vide")
                codes = [c["code_insee"] for c in communes]
                self.assertEqual(len(codes), len(set(codes)),
                                 "code INSEE en double")
                for code in codes:
                    self.assertTrue(code.startswith(numero),
                                    "commune %s hors du departement" % code)
                # Les noms d'arrondissement de communes.csv doivent etre
                # ecrits exactement comme dans parametres.json.
                self.assertEqual(
                    {c["arrondissement"] for c in communes},
                    set(releve.ARRONDISSEMENTS))
                self.assertLessEqual(
                    {c["categorie"] for c in communes},
                    set(releve.CATEGORIES))
                self.assertTrue(releve.NOM_EXPEDITEUR)
                self.assertTrue(releve.SIGNATURE)

    def test_departement_inconnu_refuse(self):
        with self.assertRaises(SystemExit):
            releve.charger_parametres("99")



# ---------------------------------------------------------------------
#  Jours manquants
# ---------------------------------------------------------------------

class Variation(unittest.TestCase):

    def test_jamais_comparee_au_jour_meme(self):
        """J-1 et J-2 manquants : la variation sur 1 jour est inconnue,
        et non "stable"."""
        table = {("2026-11-12", "X", "gazole"): (2.18, "120"),
                 ("2026-11-09", "X", "gazole"): (2.30, "120")}
        self.assertIsNone(
            releve.variation(table, "2026-11-12", "X", "gazole", 1))

    def test_veille_presente(self):
        table = {("2026-11-12", "X", "gazole"): (2.20, "120"),
                 ("2026-11-11", "X", "gazole"): (2.00, "120")}
        ecart, pourcentage = releve.variation(
            table, "2026-11-12", "X", "gazole", 1)
        self.assertAlmostEqual(ecart, 0.20)
        self.assertAlmostEqual(pourcentage, 10.0)

    def test_tolerance_un_jour(self):
        """J-7 manquant : J-8 sert de reference."""
        table = {("2026-11-12", "X", "gazole"): (2.20, "120"),
                 ("2026-11-04", "X", "gazole"): (2.00, "120")}
        self.assertIsNotNone(
            releve.variation(table, "2026-11-12", "X", "gazole", 7))


class PetitsEffectifs(Bac):

    def test_petit_arrondissement_publie(self):
        """Le prix d'un arrondissement est publie des la premiere station
        (Ambert, 4 stations en SP95-E10) ; les types de commune gardent
        le seuil de MIN_STATIONS."""
        for numero in DEPARTEMENTS:
            releve.charger_parametres(numero)
            par_insee, par_nom = releve.charger_communes()
            commune = lire_communes(numero)[0]
            arrondissement = commune["arrondissement"].strip()
            for nombre in (1, 4):
                with self.subTest(departement=numero, stations=nombre):
                    lot = [dict(s, ville=commune["commune"],
                                code_commune=commune["code_insee"])
                           for s in fausses_stations(numero, nombre, 0)]
                    mesures, _ = releve.calculer(lot, par_insee, par_nom)
                    self.assertEqual(mesures[(arrondissement, "e10")][1], nombre)
                    for categorie in releve.CATEGORIES:
                        self.assertNotIn((categorie, "e10"), mesures)
                    table = {(self.jour, z, c): (v[0], str(v[1]))
                             for (z, c), v in mesures.items()}
                    self.assertIn("(%d st.)" % nombre, releve.ligne_zone(
                        self.jour, arrondissement, "e10", table))


class JoursManquants(Bac):

    def test_bulletin_apres_deux_jours_manquants(self):
        """Releve de J-3 seulement : le bulletin part, avec "n.d." sur
        1 jour et non "stable"."""
        os.environ.update(COURRIEL)
        for numero in DEPARTEMENTS:
            with self.subTest(departement=numero):
                self.ecrire_historique(numero, [(3, 120)])
                messages = []
                with mock.patch.object(
                        releve, "envoyer_courriel",
                        lambda m, j, t=None, essai=False:
                        messages.append(m) or True), \
                        mock.patch.object(
                            releve, "recuperer_france",
                            lambda: fausses_stations(numero, 120, 9500)), \
                        redirect_stdout(io.StringIO()):
                    releve.main([numero])
                self.assertEqual(len(messages), 1)
                premiere = messages[0].split("Sur 1 jour : ")[1].split("\n")[0]
                self.assertEqual(premiere, "n.d.")


# ---------------------------------------------------------------------
#  Donnees incompletes
# ---------------------------------------------------------------------

class DonneesIncompletes(Bac):

    def test_export_tronque_refuse(self):
        """Le serveur renvoie 4 680 stations au lieu de 9 700 : le
        telechargement est refuse, puis retente."""
        tronque = fausses_stations(DEPARTEMENTS[0], 55, 4625)
        appels = []

        def export():
            appels.append(1)
            return tronque

        with mock.patch.object(releve, "telecharger_export", export), \
                mock.patch.object(releve, "recuperer_par_departement",
                                  lambda: None), \
                redirect_stdout(io.StringIO()):
            self.assertIsNone(releve.recuperer_france())
        self.assertEqual(len(appels), 3)

    def test_export_complet_accepte(self):
        complet = fausses_stations(DEPARTEMENTS[0], 120, 9500)
        with mock.patch.object(releve, "telecharger_export", lambda: complet), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(len(releve.recuperer_france()), 9620)

    def test_chute_des_stations_rien_ne_part(self):
        """128 stations hier, 55 aujourd'hui : erreur, aucun envoi, rien
        d'enregistre."""
        os.environ.update(COURRIEL)
        for numero in DEPARTEMENTS:
            with self.subTest(departement=numero):
                self.ecrire_historique(numero, [(1, 128)])
                code, envois, _ = self.lancer(
                    numero, fausses_stations(numero, 55, 9500))
                self.assertTrue(code)
                self.assertEqual(envois, 0)
                self.assertNotIn(self.jour, self.jours_en_historique(numero))
                self.assertFalse(self.envoye_aujourdhui(numero))

    def test_effectif_normal_accepte(self):
        os.environ.update(COURRIEL)
        for numero in DEPARTEMENTS:
            with self.subTest(departement=numero):
                self.ecrire_historique(numero, [(1, 128)])
                code, envois, _ = self.lancer(
                    numero, fausses_stations(numero, 126, 9500))
                self.assertFalse(code)
                self.assertEqual(envois, 1)
                self.assertIn(self.jour, self.jours_en_historique(numero))
                self.assertTrue(self.envoye_aujourdhui(numero))


# ---------------------------------------------------------------------
#  Envoi du courriel
# ---------------------------------------------------------------------

class Envois(Bac):

    def test_sans_destinataire_erreur_visible(self):
        os.environ["SMTP_MOTDEPASSE"] = "motdepasse"
        os.environ["SMTP_MOTDEPASSE_SERVICE"] = "motdepasse"
        code, envois, _ = self.lancer(
            DEPARTEMENTS[0], fausses_stations(DEPARTEMENTS[0], 120, 9500))
        self.assertTrue(code)
        self.assertEqual(envois, 0)
        self.assertNotIn(self.jour, self.jours_en_historique(DEPARTEMENTS[0]))

    def test_courriel_en_panne_rien_enregistre(self):
        """Le courriel echoue : le programme sort en erreur, l'historique
        n'est pas enregistre et le jour n'est pas marque comme envoye ;
        le lancement suivant reessaie et reussit."""
        os.environ.update(COURRIEL)
        numero = DEPARTEMENTS[0]
        stations = fausses_stations(numero, 120, 9500)
        code, envois, _ = self.lancer(numero, stations, reussite=False)
        self.assertTrue(code)
        self.assertEqual(envois, 1)
        self.assertNotIn(self.jour, self.jours_en_historique(numero))
        self.assertFalse(self.envoye_aujourdhui(numero))
        code, envois, _ = self.lancer(numero, stations)
        self.assertFalse(code)
        self.assertEqual(envois, 1)
        self.assertTrue(self.envoye_aujourdhui(numero))

    def test_vraie_panne_smtp(self):
        """Meme chose sans faux envoi : serveur de messagerie injoignable."""
        os.environ.update(COURRIEL, SMTP_SERVEUR="127.0.0.1", SMTP_PORT="9")
        numero = DEPARTEMENTS[0]
        code = 0
        with mock.patch.object(releve, "recuperer_france",
                               lambda: fausses_stations(numero, 120, 9500)), \
                redirect_stdout(io.StringIO()):
            try:
                releve.main([numero])
            except SystemExit as arret:
                code = arret.code
        self.assertTrue(code)
        self.assertNotIn(self.jour, self.jours_en_historique(numero))
        self.assertFalse(self.envoye_aujourdhui(numero))

    def test_rattrapage_ne_renvoie_pas(self):
        """Bulletin deja parti : le rattrapage ne telecharge ni n'envoie
        rien, et se termine sans erreur."""
        os.environ.update(COURRIEL)
        numero = DEPARTEMENTS[0]
        self.lancer(numero, fausses_stations(numero, 120, 9500))
        code, envois, journal = self.lancer(numero, None)
        self.assertFalse(code)
        self.assertEqual(envois, 0)
        self.assertIn("deja envoye", journal)

    def test_envoi_force(self):
        os.environ.update(COURRIEL)
        numero = DEPARTEMENTS[0]
        stations = fausses_stations(numero, 120, 9500)
        self.lancer(numero, stations)
        code, envois, _ = self.lancer(numero, stations, options=["--force"])
        self.assertFalse(code)
        self.assertEqual(envois, 1)

    def test_mode_essai_adresse_d_essai_seulement(self):
        """Le mode essai n'ecrit qu'a l'adresse COURRIEL_TEST, meme si
        des destinataires sont configures, et n'enregistre rien."""
        os.environ.update(COURRIEL)
        for numero in DEPARTEMENTS:
            with self.subTest(departement=numero):
                FauxServeur.recus = []
                with mock.patch.object(releve, "recuperer_france",
                                       lambda: fausses_stations(numero, 120, 9500)), \
                        mock.patch.object(smtplib, "SMTP", FauxServeur), \
                        mock.patch.object(smtplib, "SMTP_SSL", FauxServeur), \
                        redirect_stdout(io.StringIO()):
                    releve.main([numero, "--essai"])
                self.assertEqual(len(FauxServeur.recus), 1)
                courriel = FauxServeur.recus[0]
                self.assertEqual(courriel["Bcc"], "essai@messagerie.invalid")
                self.assertTrue(courriel["Subject"].startswith("[ESSAI] "))
                self.assertNotIn(self.jour, self.jours_en_historique(numero))
                self.assertFalse(self.envoye_aujourdhui(numero))

    def test_courriel_reel_complet(self):
        """Courriel construit de bout en bout : objet, expediteur, copie
        cachee, version texte et version mise en forme, taille."""
        os.environ.update(COURRIEL)
        for numero in DEPARTEMENTS:
            with self.subTest(departement=numero):
                FauxServeur.recus = []
                with mock.patch.object(releve, "recuperer_france",
                                       lambda: fausses_stations(numero, 120, 9500)), \
                        mock.patch.object(smtplib, "SMTP", FauxServeur), \
                        mock.patch.object(smtplib, "SMTP_SSL", FauxServeur), \
                        redirect_stdout(io.StringIO()):
                    releve.main([numero])
                courriel = FauxServeur.recus[0]
                self.assertIn(releve.NOM_DEPARTEMENT, courriel["Subject"])
                self.assertIn(releve.NOM_EXPEDITEUR, courriel["From"])
                self.assertEqual(courriel["Bcc"], "lecteur@exemple.invalid")
                html = courriel.get_body(("html",)).get_content()
                self.assertTrue("Par type de station" in html,
                                "rubrique par type de station absente")
                for arrondissement in releve.ARRONDISSEMENTS:
                    nom = releve.echapper(
                        releve.AFFICHAGE.get(arrondissement, arrondissement))
                    self.assertTrue(nom in html, "%s absent" % nom)
                # Gmail coupe d'apres le poids de la page, images non comprises.
                self.assertLess(len(html.encode("utf-8")), 100 * 1024)


# ---------------------------------------------------------------------
#  Independance des departements
# ---------------------------------------------------------------------

class Independance(Bac):

    @unittest.skipIf(len(DEPARTEMENTS) < 2, "un seul departement")
    def test_panne_d_un_departement_sans_effet_sur_les_autres(self):
        """Le premier departement est en panne (table des communes
        effacee) ; les autres partent normalement et chacun n'ecrit que
        dans son propre dossier."""
        os.environ.update(COURRIEL)
        en_panne, autres = DEPARTEMENTS[0], DEPARTEMENTS[1:]
        os.remove(self.fichier(en_panne, "communes.csv"))
        code, envois, _ = self.lancer(
            en_panne, fausses_stations(en_panne, 120, 9500))
        self.assertTrue(code)
        self.assertEqual(envois, 0)
        for numero in autres:
            code, envois, _ = self.lancer(
                numero, fausses_stations(numero, 120, 9500))
            self.assertFalse(code)
            self.assertEqual(envois, 1)
            self.assertTrue(os.path.exists(self.fichier(numero, "historique.csv")))
        self.assertFalse(os.path.exists(self.fichier(en_panne, "historique.csv")))
        self.assertFalse(os.path.exists(self.fichier(en_panne, "etat-envoi.json")))

    @unittest.skipIf(len(DEPARTEMENTS) < 2, "un seul departement")
    def test_historiques_separes(self):
        os.environ.update(COURRIEL)
        premier, second = DEPARTEMENTS[0], DEPARTEMENTS[1]
        self.lancer(premier, fausses_stations(premier, 120, 9500))
        self.assertTrue(self.envoye_aujourdhui(premier))
        self.assertFalse(self.envoye_aujourdhui(second))
        releve.charger_parametres(premier)
        zones = {cle[1] for cle in releve.charger_historique()}
        self.assertIn(premier, zones)
        self.assertNotIn(second, zones)


# ---------------------------------------------------------------------
#  Remplissage retroactif de l'historique
# ---------------------------------------------------------------------

class InitialiserHistorique(Bac):
    """L'archive du jour J decrit la fin de journee : elle est enregistree
    a J+1, date du releve de 7 h auquel elle correspond."""

    NUMERO = DEPARTEMENTS[0]

    def prix_de(self, jour_archive):
        """Prix invente, different pour chaque archive, pour reconnaitre
        de quelle archive vient une ligne."""
        return 1.5 + jour_archive.toordinal() % 100 / 100.0

    def archive(self, jour, age_des_prix=0):
        """Archive nationale factice du jour `jour` : 10 stations dans le
        departement et 9 100 ailleurs, toutes au meme prix."""
        ville = lire_communes(self.NUMERO)[0]["commune"]
        maj = (jour - timedelta(days=age_des_prix)).isoformat() + " 18:00:00"
        prix = "".join('<prix nom="%s" maj="%s" valeur="%.3f"/>'
                       % (nom, maj, self.prix_de(jour))
                       for nom in ("Gazole", "E10"))
        pdv = '<pdv cp="%s"><ville>%s</ville>' + prix + "</pdv>"
        autre = "69" if self.NUMERO != "69" else "01"
        return ("<pdv_liste>" + pdv % (self.NUMERO + "000", ville) * 10
                + pdv % (autre + "000", "Ailleurs") * 9100
                + "</pdv_liste>").encode("utf-8")

    def initialiser(self, jours, age_des_prix=0):
        """Lance le remplissage avec de fausses archives. Renvoie
        (historique obtenu, dates des archives demandees)."""
        demandees = []

        def telecharger(jour):
            demandees.append(jour)
            return self.archive(jour, age_des_prix)

        with mock.patch.object(initialiser_historique, "telecharger",
                               telecharger), \
                mock.patch.object(sys, "argv", ["initialiser_historique.py",
                                                self.NUMERO, str(jours)]), \
                redirect_stdout(io.StringIO()):
            initialiser_historique.main()
        return releve.charger_historique(), demandees

    def test_archive_enregistree_au_lendemain(self):
        table, demandees = self.initialiser(3)
        aujourdhui = datetime.now(releve.PARIS).date()
        self.assertEqual(demandees,
                         [aujourdhui - timedelta(days=n) for n in (4, 3, 2)])
        self.assertEqual({cle[0] for cle in table},
                         {self.jour_moins(n) for n in (3, 2, 1)})
        for archive in demandees:
            lendemain = (archive + timedelta(days=1)).isoformat()
            for zone in (self.NUMERO, releve.ZONE_REGION, "FRANCE"):
                for cle, _ in releve.CARBURANTS:
                    self.assertAlmostEqual(table[(lendemain, zone, cle)][0],
                                           self.prix_de(archive))

    def test_aucune_ligne_a_la_date_du_jour(self):
        """La date du jour est reservee au releve du matin : l'archive de
        la veille, qui lui correspondrait, n'est pas demandee."""
        for jours in (1, 30):
            with self.subTest(jours=jours):
                table, demandees = self.initialiser(jours)
                self.assertNotIn(self.jour, {cle[0] for cle in table})
                self.assertIn(self.jour_moins(1), {cle[0] for cle in table})
                self.assertNotIn(datetime.now(releve.PARIS).date()
                                 - timedelta(days=1), demandees)

    def test_valeur_presente_jamais_ecrasee(self):
        """Une journee incomplete est completee, mais la valeur relevee le
        matin meme reste en place."""
        releve.charger_parametres(self.NUMERO)
        cle = (self.jour_moins(1), self.NUMERO, "gazole")
        releve.enregistrer_historique({cle: (3.2109, "77")})
        table, _ = self.initialiser(2)
        self.assertEqual(table[cle], (3.2109, "77"))
        self.assertIn((self.jour_moins(1), "FRANCE", "gazole"), table)

    def test_fraicheur_jugee_a_la_date_de_l_archive(self):
        """Un prix vieux de FRAICHEUR_MAX_JOURS a la date de l'archive est
        garde ; un jour de plus, il est ecarte."""
        limite = releve.FRAICHEUR_MAX_JOURS
        table, _ = self.initialiser(1, age_des_prix=limite + 1)
        self.assertEqual(table, {})
        table, _ = self.initialiser(1, age_des_prix=limite)
        self.assertIn((self.jour_moins(1), self.NUMERO, "gazole"), table)



# ---------------------------------------------------------------------
#  Expediteur et reglages a remplir
# ---------------------------------------------------------------------

class Expediteur(Bac):

    def test_reglages_a_remplir(self):
        """Messagerie d'exemple, ou variable absente : arret avant tout telechargement."""
        numero = DEPARTEMENTS[0]
        for options, manque in (([], "COURRIEL_DESTINATAIRES"), (["--essai"], "COURRIEL_TEST"),
                                ([], "SMTP_MOTDEPASSE_SERVICE")):
            os.environ.update(COURRIEL)
            os.environ.pop(manque)
            code, envois, _ = self.lancer(numero, None, options=options)
            self.assertIn(manque, code)
            self.assertEqual(envois, 0)
        os.environ.update(COURRIEL, SMTP_SERVEUR=releve.SERVEUR_EXEMPLE)
        code, _, _ = self.lancer(numero, None, options=["--essai"])
        self.assertIn("indiquer votre messagerie", code)

    def test_courriel_du_service(self):
        """Expediteur et contact du service, objet prefixe, remis
        aux seuls destinataires, mot de passe pris tel quel."""
        os.environ.update(COURRIEL, OBJET_PREFIXE="[Prefixe] ",
                          SMTP_MOTDEPASSE_SERVICE=" mot de passe ")
        for numero in DEPARTEMENTS:
            with self.subTest(departement=numero):
                FauxServeur.recus, FauxServeur.remis_a = [], []
                FauxServeur.identifications = []
                with mock.patch.object(releve, "recuperer_france",
                                       lambda: fausses_stations(numero, 120, 9500)), \
                        mock.patch.object(smtplib, "SMTP_SSL", FauxServeur), \
                        redirect_stdout(io.StringIO()):
                    releve.main([numero])
                courriel = FauxServeur.recus[0]
                self.assertIn("<veille@messagerie.invalid>", courriel["From"])
                self.assertEqual(courriel["Reply-To"], "contact@messagerie.invalid")
                self.assertIn("mailto:contact@messagerie.invalid", courriel.get_body(("html",)).get_content())
                self.assertTrue(courriel["Subject"].startswith("[Prefixe] Veille prix"))
                self.assertEqual(FauxServeur.remis_a[0], ["lecteur@exemple.invalid"])
                self.assertEqual(FauxServeur.identifications[0],
                                 ("veille@messagerie.invalid", "mot de passe"))
                self.assertTrue(courriel["Message-ID"].rstrip(">").endswith("messagerie.invalid"))

    def test_bloc_envoi_incomplet_refuse(self):
        with self.assertRaises(SystemExit):
            releve.lire_bloc_envoi({"serveur": "smtp.messagerie.invalid"}, "42")
        with self.assertRaises(SystemExit):
            releve.lire_bloc_envoi(dict.fromkeys(releve.CLES_ENVOI, "x"), "42")
        self.assertIsNone(releve.lire_bloc_envoi(None, "42"))

    def test_gmail(self):
        """Gmail : espaces du mot de passe d'application retires."""
        os.environ.update(SMTP_MOTDEPASSE_SERVICE="abcd efgh ijkl mnop", SMTP_SERVEUR="smtp.gmail.com")
        releve.charger_parametres(DEPARTEMENTS[0])
        self.assertEqual(releve.parametres_smtp()[3], "abcdefghijklmnop")


class Habillage(Bac):
    """Presentation Valtod (dossier habillage/)."""

    def envoyer(self, numero, *options):
        os.environ.update(COURRIEL)
        FauxServeur.recus, sortie = [], io.StringIO()
        with mock.patch.object(releve, "recuperer_france",
                               lambda: fausses_stations(numero, 120, 9500)), \
                mock.patch.object(smtplib, "SMTP", FauxServeur), \
                mock.patch.object(smtplib, "SMTP_SSL", FauxServeur), \
                redirect_stdout(sortie):
            releve.main([numero, *options])
        return FauxServeur.recus[0], sortie.getvalue()

    def test_images_jointes_et_toutes_utilisees(self):
        for numero in DEPARTEMENTS:
            with self.subTest(departement=numero):
                courriel, journal = self.envoyer(numero)
                self.assertNotIn("Habillage Valtod impossible", journal)
                html = courriel.get_body(("html",)).get_content()
                jointes = {p["Content-ID"].strip("<>") for p in courriel.walk()
                           if p.get_content_type() == "image/jpeg"}
                self.assertEqual(set(re.findall(r'src="cid:([^"]+)"', html)), jointes)
                self.assertEqual(len(jointes), 5)
                self.assertNotRegex(html, r'src="https?:')
                self.assertLess(html.index("Prix moyens"), html.index("Écarts à la moyenne"))
                self.assertLess(html.index("Écarts à la moyenne"), html.index("Stations en rupture"))

    def test_nom_d_image_propre_a_son_contenu(self):
        """Mail (iPhone) garde les images en memoire par Content-ID : deux
        images differentes ne doivent jamais porter le meme."""
        vues = {}
        for numero in DEPARTEMENTS:
            courriel, _ = self.envoyer(numero)
            for p in courriel.walk():
                if p.get_content_type() == "image/jpeg":
                    contenu = p.get_content()
                    self.assertEqual(vues.setdefault(p["Content-ID"], contenu), contenu)
        self.assertEqual(len([n for n in vues if n.startswith("<bandeau-")]), len(DEPARTEMENTS))

    def test_sans_bibliotheque_de_dessin_le_bulletin_part(self):
        """Pillow ou numpy absents : presentation precedente, avertissement."""
        caches = {n: None for n in ("habillage.carburants", "numpy")}
        import habillage
        ancien = habillage.__dict__.pop("carburants", None)
        try:
            with mock.patch.dict(sys.modules, caches):
                courriel, journal = self.envoyer("42")
        finally:
            if ancien is not None:
                habillage.carburants = ancien
        self.assertIn("Habillage Valtod impossible", journal)
        self.assertIn(releve.TITRE_COURRIEL, courriel.get_body(("html",)).get_content())

    def test_retour_a_la_presentation_precedente(self):
        with mock.patch.object(releve, "_DEFAUTS", tuple(
                "nouveau" if v == "valtod" else v for v in releve._DEFAUTS)):
            courriel, journal = self.envoyer("42")
        self.assertNotIn("impossible", journal)
        self.assertEqual([p for p in courriel.walk() if p.get_content_maintype() == "image"], [])


if __name__ == "__main__":
    unittest.main()
