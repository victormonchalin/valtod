# -*- coding: utf-8 -*-
"""Tests automatiques des risques locaux (avalanches, mer, canicule, seismes,
cyclones, volcans), de l'outre-mer et de l'ajout d'un departement.

Quatre departements d'essai (tests/echantillons/departements) : Finistere,
Savoie, Martinique et Polynesie, en version reduite. Ils sont independants
des vrais dossiers, qui peuvent changer sans casser ces tests."""
import json
import os
import re
import shutil
import sys
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta, timezone
from io import StringIO
from unittest import mock

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(RACINE, "tests"), os.path.join(RACINE, "outils"), RACINE]
import monde_local  # noqa: E402
import test_bulletin as socle  # noqa: E402
import bulletin  # noqa: E402
import courriel  # noqa: E402
import mise_en_page  # noqa: E402
import preparer_departement as preparer  # noqa: E402
from sources import (avalanches, canicule, commun, cyclones, mer, observations, seismes, territoires, uv,  # noqa: E402
                     vigilance_outremer, volcans)
from sources.commun import GRIS, HORS_SAISON, JAUNE, ND, OK, ORANGE, SANS_OBJET, VERT, VIOLET, SourceIndisponible  # noqa: E402

FIXTURES = os.path.join(RACINE, "tests", "echantillons", "departements")
ESSAIS = ("29", "73", "972", "987")


def matin(numero, jour=16, heure=7, minute=1):
    return datetime(2026, 12, jour, heure, minute, tzinfo=commun.ZoneInfo(territoires.fuseau(numero)))


class Local(socle.Base):
    """Les quatre departements d'essai remplacent les vrais dossiers."""
    def setUp(self):
        super().setUp()
        for d in os.listdir(bulletin.DOSSIER):
            if d not in ("42", "63"):
                shutil.rmtree(os.path.join(bulletin.DOSSIER, d))
        for d in ESSAIS:
            shutil.copytree(os.path.join(FIXTURES, d), os.path.join(bulletin.DOSSIER, d), dirs_exist_ok=True)

    def choisir(self, numero):
        self.p, self.maintenant = bulletin.charger_parametres(numero), matin(numero)

    def lire(self, module, maintenant=None, **monde):
        return self.source(module, monde_local.MondeLocal(self.p, **monde), maintenant or self.maintenant)

    def bulletin(self, numero, simuler=False, maintenant=None, **monde):
        """(resultats, page de l'habillage, version texte) d'un departement d'essai."""
        self.choisir(numero)
        monde = monde_local.MondeLocal(self.p, **monde)
        with mock.patch.object(commun, "http", monde.http), redirect_stdout(StringIO()), \
                mock.patch.object(socle.urllib.request, "urlopen", socle.urlopen_du_monde(monde)):
            donnees = bulletin.rassembler(self.p, maintenant or self.maintenant, simuler)
            donnees["sante_vue_le"] = None
            html, texte, images = bulletin.habiller(donnees, True, simuler)
        self.monde = monde
        for m in re.findall(r'cid:([^@"]+)@', html):
            self.assertIn(m, images)
        self.assertNotIn("None", texte)
        self.assertNotRegex(html, r">None<|%\(|%s")
        self.assertLess(len(html.encode("utf-8")), 100 * 1024)
        return donnees["resultats"], html, texte


# -------------------------------------------------------------- avalanches

def bra(risque, demain, validite="2026-12-29T18:00:00"):
    """Bulletin reel de la Maurienne, avec d'autres niveaux de risque."""
    x = socle.echantillon("bra-9.xml").decode()
    x = re.sub(r'RISQUEMAXI="\d"', 'RISQUEMAXI="%d"' % risque, x)
    x = re.sub(r'RISQUEMAXIJ2="\d"', 'RISQUEMAXIJ2="%d"' % demain, x)
    return monde_local.decaler(x.encode(), -14)


class Avalanches(Local):
    def setUp(self):
        super().setUp()
        self.choisir("73")

    def test_lecture(self):
        r = self.lire(avalanches)
        self.assertEqual((r.statut, r.avertissements), (OK, []))
        # Bulletin de la veille, 16 h environ, encore en vigueur a 7 h.
        self.assertEqual((r.heure.day, r.heure.hour), (15, 16))
        maurienne = next(m for m in r.detail["massifs"] if m["nom"] == "Maurienne")
        self.assertEqual((maurienne["risque"], maurienne["demain"]), (2, 3))
        self.assertEqual(maurienne["neige"], (12, date(2026, 12, 17)))
        autre = next(m for m in r.detail["massifs"] if m["nom"] == "Vanoise")
        self.assertEqual(avalanches.decrire_altitudes(autre), "2 au-dessus de 2 000 m, 1 en dessous")
        self.assertEqual(avalanches.attention(r, self.p["avalanches"]), [])
        self.assertIsNone(r.niveau)                 # pas de couleur de vigilance

    def test_point_d_attention_a_partir_de_fort(self):
        for (risque, demain), attendu in (((3, 3), []),
                                          ((4, 4), ["avalanches : risque fort (4 sur 5), Maurienne, Vanoise, Bauges"]),
                                          ((5, 4), ["avalanches : risque très fort (5 sur 5), Maurienne, Vanoise, Bauges"]),
                                          ((3, 4), ["avalanches : risque fort prévu le 17/12, Maurienne, Vanoise, Bauges"])):
            r = self.lire(avalanches, bra=bra(risque, demain))
            self.assertEqual(avalanches.attention(r, self.p["avalanches"]), attendu, (risque, demain))

    def test_bulletin_absent_ou_perime(self):
        with self.assertRaises(SourceIndisponible):         # en saison : anomalie
            self.lire(avalanches, bra=None)
        with self.assertRaises(SourceIndisponible):         # valable jusqu'a 18 h
            self.lire(avalanches, maintenant=self.maintenant + timedelta(hours=12))
        ete = datetime(2026, 7, 1, 7, 1, tzinfo=commun.PARIS)
        self.assertEqual(self.lire(avalanches, maintenant=ete, bra=None).statut, HORS_SAISON)

    def test_dans_le_bulletin(self):
        r, html, texte = self.bulletin("73")
        self.assertEqual(r["avalanches"].statut, OK)
        self.assertIn("Avalanches", html)
        self.assertIn("- Maurienne : aujourd’hui 2 limité, demain 3 marqué ; neige fraîche prévue : 12 cm", texte)
        _, html, texte = self.bulletin("73", pannes=["avalanches"])
        self.assertIn("donnée non reçue ce matin", html)
        self.assertNotIn("Maurienne", texte)


# --------------------------------------------------------------------- mer

class Mer(Local):
    def setUp(self):
        super().setUp()
        self.choisir("29")

    def test_lecture(self):
        r = self.lire(mer, vents=lambda la, lo, h: 104.0 if h.hour == 18 and lo < -4.9 else 60.0)
        self.assertEqual((r.statut, r.avertissements), (OK, []))
        self.assertEqual(r.detail["colonnes"], ["vagues", "surcote", "rafale"])
        ouessant, penmarch, roscoff = r.detail["points"]
        # Au plus haut a 16 h UTC, 17 h a Paris, a l'ouest de l'ile.
        self.assertEqual((ouessant["vagues"]["valeur"], ouessant["vagues"]["heure"].hour), (7.5, 17))
        self.assertEqual((ouessant["vagues"]["direction"], ouessant["vagues"]["periode"]), (280.0, 13.5))
        self.assertEqual(roscoff["vagues"]["valeur"], 2.0)
        self.assertEqual((ouessant["rafale"]["valeur"], ouessant["rafale"]["heure"].hour), (104, 19))
        self.assertEqual((penmarch["rafale"]["valeur"], penmarch["surcote"]["port"]), (60, "Bénodet"))
        self.assertEqual(ouessant["surcote"]["port"], "Le Conquet")
        self.assertTrue(-100 < ouessant["surcote"]["valeur"] < 100)
        self.assertEqual(mer.attention(r, self.p, self.maintenant.date()),
                         ["mer : vagues de 7,5 m (Ouessant, 17 h)", "littoral : rafales de 104 km/h (Ouessant, 19 h)"])

    def test_seuils_du_departement_puis_du_point(self):
        r = self.lire(mer)
        self.p["mer"]["vagues_m"] = 8
        self.assertEqual(mer.attention(r, self.p), [])
        self.p["mer"]["points"][0]["vagues_m"] = 7
        self.assertEqual(mer.attention(r, self.p), ["mer : vagues de 7,5 m (Ouessant, 17 h)"])
        # La nuit prochaine : le jour est dit.
        r.detail["points"][0]["vagues"]["heure"] = self.maintenant + timedelta(hours=20)
        self.assertEqual(mer.attention(r, self.p, self.maintenant.date()), ["mer : vagues de 7,5 m (Ouessant, demain 3 h 01)"])

    def test_une_partie_en_panne(self):
        r, html, texte = self.bulletin("29", pannes=["surcote"])
        self.assertEqual((r["mer"].statut, r["mer"].detail["manques"]), (OK, ["surcote"]))
        self.assertIn("surcote", r["mer"].avertissements[0])
        self.assertIn("- Ouessant : vagues 7,5 m (17 h) ; surcote n.d. ; rafales 60 km/h", texte)
        r, html, _ = self.bulletin("29", pannes=["vagues", "surcote", "rafale"])
        self.assertEqual(r["mer"].statut, ND)
        self.assertIn("Vagues, surcote, rafales", html)

    def test_sans_point_sans_objet(self):
        self.p["mer"].pop("points")
        self.assertEqual(self.lire(mer).statut, SANS_OBJET)

    def test_port_le_plus_proche(self):
        connus = mer.ports()
        self.assertEqual(len({p["nom"] for p in connus}), len(connus))
        proche = lambda la, lo: (mer.port_du_point({"latitude": la, "longitude": lo}, connus) or {}).get("nom")
        self.assertEqual(proche(48.39, -4.49), "Brest")
        self.assertIsNone(proche(45.78, 3.08))              # Clermont-Ferrand : plus de 40 km
        self.assertIsNone(mer.port_du_point({"latitude": 48.4, "longitude": -4.5, "port": "Inconnu"}, connus))

    def test_outre_mer_sans_surcote(self):
        self.choisir("972")
        r = self.lire(mer)
        self.assertEqual((r.statut, r.detail["colonnes"]), (OK, ["vagues", "rafale"]))
        self.assertFalse([u for u in socle.FauxServeur.messages])
        # 15 h UTC : 11 h a Fort-de-France.
        self.assertEqual([(p["nom"], p["vagues"]["valeur"], p["vagues"]["heure"].hour) for p in r.detail["points"]],
                         [("Côte caraïbe", 7.5, 11), ("Côte atlantique", 7.5, 11)])


# ---------------------------------------------------------------- canicule

class Canicule(Local):
    def setUp(self):
        super().setUp()
        self.choisir("73")

    def test_hors_saison(self):
        r = self.lire(canicule)
        self.assertEqual(r.statut, HORS_SAISON)
        self.assertFalse([u for u in monde_local.MondeLocal(self.p).appels if "arpege" in u])
        _, html, texte = self.bulletin("73")
        self.assertNotIn("Canicule, suivi détaillé", html)
        self.assertIn("canicule, suivi détaillé (du 1er juin au 15 septembre)", html.replace("&nbsp;", " "))

    def test_lecture_en_saison(self):
        self.p["saisons"]["canicule"] = ["12-01", "12-31"]      # echantillon d'hiver, traite « en saison »
        r = self.lire(canicule)
        d = r.detail
        self.assertEqual((r.statut, d["lieu"], len(d["jours"])), (OK, canicule.reference("73")["lieu"], 3))
        self.assertAlmostEqual(d["moyenne_nuit"], 21.0, places=1)
        self.assertAlmostEqual(d["moyenne_jour"], 36.0, places=1)
        self.assertTrue(d["atteint"])
        self.assertEqual(len(canicule.attention(r)), 1)
        self.assertIn("moyennes prévues sur 3 jours au-dessus des repères du département", canicule.attention(r)[0])

    def test_les_deux_reperes_ensemble(self):
        point = {"lieu": "Ici", "nuit": 19, "jour": 34}
        jours = [date(2026, 7, 1) + timedelta(days=i) for i in range(3)]
        for nuits, maxima, attendu in (([19, 19, 19], [34, 34, 34], True), ([25, 25, 25], [33, 34, 34], False),
                                       ([18, 19, 19], [40, 40, 40], False), ([18.9, 19, 19.1], [33.9, 34, 34.1], True)):
            r = canicule.composer(point, jours, nuits, maxima, self.maintenant)
            self.assertEqual((r.detail["atteint"], bool(canicule.attention(r))), (attendu, attendu), (nuits, maxima))

    def test_tous_les_departements_de_metropole(self):
        numeros = ["%02d" % n for n in range(1, 96) if n != 20] + ["2A", "2B"]
        for n in numeros:
            p = canicule.reference(n)
            self.assertIsNotNone(p, n)
            self.assertTrue(16 <= p["nuit"] <= 25 and 29 <= p["jour"] <= 37 and p["jour"] - p["nuit"] >= 7, (n, p))
            self.assertTrue(41 < p["latitude"] < 51.2 and -5.2 < p["longitude"] < 9.7, (n, p))
        self.assertIsNone(canicule.reference("972"))


# ----------------------------------------------------------------- seismes

class Seismes(Local):
    def setUp(self):
        super().setUp()
        self.choisir("73")

    def liste(self, *evenements):
        return monde_local.catalogue(*(monde_local.seisme(m, la, lo, self.maintenant - timedelta(hours=h), **plus)
                                       for m, la, lo, h, plus in evenements))

    def test_rien_a_signaler_rubrique_discrete(self):
        r, html, texte = self.bulletin("73")
        self.assertEqual((r["seismes"].statut, r["seismes"].detail["seismes"]), (OK, []))
        self.assertNotIn("Séismes :", texte)
        self.assertIn("BCSF-Rénass, séismes", html)          # toujours cite en sources

    def test_distance_selon_la_magnitude(self):
        chambery = (45.5665, 5.9207)
        for magnitude, sud, attendu in ((1.9, 0.05, 0), (2.0, 0.05, 1), (2.9, 0.4, 0), (3.0, 0.4, 1), (4.0, 1.0, 1),
                                        (4.9, 2.0, 0), (5.0, 2.0, 1), (6.0, 4.0, 1), (6.9, 7.0, 0)):
            r = self.lire(seismes, seismes=self.liste((magnitude, chambery[0] - sud, chambery[1] - sud, 3, {})))
            self.assertEqual(len(r.detail["seismes"]), attendu, (magnitude, sud))

    def test_tirs_de_carriere_ecartes(self):
        r = self.lire(seismes, seismes=self.liste((3.5, 45.6, 5.9, 2, {"genre": "quarry blast"}),
                                                  (2.4, 45.6, 5.9, 5, {"genre": ""})))
        self.assertEqual([round(s["magnitude"], 1) for s in r.detail["seismes"]], [2.4])

    def test_phrase_et_seuil(self):
        r = self.lire(seismes, seismes=self.liste((3.9, 45.45, 5.92, 4, {}), (4.2, 45.30, 5.92, 2, {"profondeur": 7.6})))
        self.assertEqual(seismes.attention(r, self.p["seismes"]),
                         ["séisme : magnitude 4,2 à 30 km au sud de Chambéry, 16/12 à 05 h 01, profondeur 8 km"])
        r, html, texte = self.bulletin("73", seismes=self.liste((3.1, 45.45, 5.92, 4, {})))
        self.assertIn("- Séismes : 1 séisme (BCSF-Rénass · magnitude 3,1 à 13 km au sud de Chambéry", texte)
        self.assertEqual(seismes.attention(r["seismes"], self.p["seismes"]), [])

    def test_reponse_illisible(self):
        with self.assertRaises(SourceIndisponible):
            self.lire(seismes, seismes=b"<html>erreur</html>")

    def test_pacifique_seisme_lointain_et_fort(self):
        self.choisir("987")
        r = self.lire(seismes, usgs=self.liste((7.6, -20.0, -174.0, 6, {}), (5.2, -20.0, -174.0, 6, {})))
        self.assertEqual([s["magnitude"] for s in r.detail["seismes"]], [7.6])
        self.assertEqual(r.detail["source"], "USGS")
        self.assertIn("à 2 ", seismes.attention(r, self.p["seismes"])[0])


# ---------------------------------------------------------------- cyclones

class Cyclones(Local):
    def test_metropole_sans_objet(self):
        self.choisir("29")
        self.assertEqual(self.lire(cyclones).statut, SANS_OBJET)

    def test_atlantique(self):
        """Liste reelle du 22/08/2023 : Gert, Franklin et la depression neuf."""
        self.choisir("972")
        r = self.lire(cyclones, nhc=socle.echantillon("nhc.json"))
        self.assertEqual([s["nom"] for s in r.detail["systemes"]], ["Gert", "Franklin"])     # « Nine » : golfe du Mexique
        phrase = cyclones.attention(r, self.p["cyclones"])
        self.assertEqual(phrase[0], "cyclone : dépression tropicale Gert (vents de 45 km/h), à 380 km au nord-est de la Martinique")
        r = self.lire(cyclones)
        self.assertEqual((r.statut, r.detail["systemes"], cyclones.attention(r, self.p["cyclones"])), (OK, [], []))

    def test_pacifique(self):
        """GDACS : un systeme termine (Zita, 25/12/2026) n'est pas cite."""
        self.choisir("987")
        self.assertEqual(self.lire(cyclones).detail["systemes"], [])
        d = json.loads(socle.echantillon("gdacs.json"))
        for e in d["features"]:
            if e["properties"]["eventname"] == "ZITA-26":
                e["properties"].update(iscurrent="true", todate="2026-12-16T12:00:00")
        r = self.lire(cyclones, gdacs=json.dumps(d).encode())
        self.assertEqual(cyclones.attention(r, self.p["cyclones"]),
                         ["cyclone : système tropical Zita (vents jusqu’à 120 km/h), à 110 km à l’ouest de la Polynésie"])

    def test_categories(self):
        self.assertEqual([cyclones.categorie(v) for v in (60, 118, 119, 154, 178, 209, 252)], [0, 0, 1, 2, 3, 4, 5])

    def test_panne(self):
        self.choisir("972")
        with self.assertRaises(SourceIndisponible):
            self.lire(cyclones, pannes=["nhc"])


# ----------------------------------------------------------------- volcans

class Volcans(Local):
    def setUp(self):
        super().setUp()
        self.choisir("972")

    def test_montagne_pelee(self):
        r = self.lire(volcans)
        (v,) = r.detail["volcans"]
        self.assertEqual((v["jour"], v["semaine"], v["attention"]), (4, 15, False))
        self.assertEqual(volcans.attention(r), [])
        _, html, texte = self.bulletin("972")
        self.assertIn("4 séismes localisés sous le volcan en 24 h", texte)
        # Le niveau d'alerte n'est pas lisible : dit, jamais devine.
        self.assertIn("Niveau d’alerte volcanique : non lisible automatiquement", texte)
        self.assertIn('href="%s"' % territoires.IPGP, html)

    def test_seuils(self):
        def essaim(combien, magnitude=0.5):
            return monde_local.catalogue(*(monde_local.seisme(magnitude, 14.81, -61.165, self.maintenant
                                                              - timedelta(minutes=10 * i + 5)) for i in range(combien)))
        for combien, magnitude, attendu in ((49, 0.5, 0), (50, 0.5, 1), (1, 2.4, 0), (1, 2.5, 1), (0, 0, 0)):
            r = self.lire(volcans, seismes=essaim(combien, magnitude) if combien else b"")
            self.assertEqual(len(volcans.attention(r)), attendu, (combien, magnitude))

    def test_ailleurs_sans_objet(self):
        for numero in ("29", "987"):
            self.choisir(numero)
            self.assertEqual(self.lire(volcans).statut, SANS_OBJET)


# --------------------------------------------------------------- outre-mer

def couleurs(archive, territoire, nouvelles):
    """Archive de vigilance ou un phenomene du territoire change de couleur."""
    import io
    import zipfile
    sortie = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(archive)) as lue, zipfile.ZipFile(sortie, "w") as ecrite:
        for info in lue.infolist():
            contenu = lue.read(info)
            if info.filename.split("/")[-1].startswith("CDPV85"):
                d = json.loads(contenu)
                for domaine in d["timelaps"]["domain_ids"]:
                    for p in domaine["phenomenon_items"]:
                        if domaine["domain_id"].startswith(territoire) and str(p["phenomenon_id"]) in nouvelles:
                            p["phenomenon_max_color_id"] = nouvelles[str(p["phenomenon_id"])]
                contenu = json.dumps(d).encode()
            ecrite.writestr(info, contenu)
    return sortie.getvalue()


class VigilanceOutreMer(Local):
    def test_martinique(self):
        self.choisir("972")
        r = self.lire(vigilance_outremer)
        self.assertEqual((r.statut, r.niveau, r.avertissements), (OK, ORANGE, []))
        self.assertEqual((r.detail["terre"]["niveau"], r.detail["littoral"]["niveau"]), (VERT, ORANGE))
        vagues = r.detail["lignes"][0]
        self.assertEqual((vagues["libelle"], vagues["niveaux"]), ("Vagues-submersion", [ORANGE]))
        self.assertIn("Grand-Rivière au Marigot, Sainte-Marie à La Trinité ; en jaune : ", vagues["horaires"])
        self.assertIn("La houle s'est renforcée durant la nuit", r.detail["texte"])      # lu dans le PDF
        _, html, texte = self.bulletin("972")
        self.assertIn("À terre : Vert - aucune vigilance en cours", texte)
        self.assertIn("Littoral : Orange - vagues-submersion", texte)
        self.assertNotIn("Demain", html[html.index("En un coup"):][:3000])

    def test_violet_et_gris(self):
        """Cyclone aux Antilles : deux couleurs de plus qu'en metropole."""
        base = monde_local.archive(-13)
        for couleur, niveau, nom in ((5, VIOLET, "violette"), (6, GRIS, "grise")):
            r, html, texte = self.bulletin("972", archive=couleurs(base, "VIGI972", {"10": couleur}))
            self.assertEqual(r["vigilance"].niveau, niveau)
            self.assertIn("vigilance %s cyclone en cours" % nom, texte)
            self.assertIn('alt="À terre : vigilance %s"' % nom, html)

    def test_carte_perimee_ou_absente(self):
        self.choisir("972")
        with self.assertRaises(SourceIndisponible):
            self.lire(vigilance_outremer, maintenant=self.maintenant + timedelta(days=2))
        with self.assertRaises(SourceIndisponible):
            self.lire(vigilance_outremer, archive=b"pas une archive")
        r, html, _ = self.bulletin("972", pannes=["vigilance"])
        self.assertEqual(r["vigilance"].statut, ND)

    def test_bulletin_de_suivi_absent(self):
        self.choisir("972")
        r = self.lire(vigilance_outremer, archive=monde_local.archive(-13, texte=False))
        self.assertEqual((r.niveau, r.detail["texte"], r.detail["texte_statut"]), (ORANGE, "", "aucun"))

    def test_polynesie(self):
        self.choisir("987")
        r = self.lire(vigilance_outremer)
        self.assertEqual((r.statut, r.niveau), (OK, JAUNE))
        self.assertEqual((r.detail["lignes"][0]["libelle"], r.detail["littoral"]["niveau"]), ("Orages", VERT))
        self.assertIn("Îles du Vent", r.detail["lignes"][0]["horaires"])
        self.assertEqual(r.detail["texte_statut"], "aucun")      # « Pas de bulletin de suivi »

    def test_tous_les_territoires_ont_leurs_reglages(self):
        for numero, fiche in territoires.OUTRE_MER.items():
            commun.ZoneInfo(fiche["fuseau"])
            self.assertTrue(set(fiche["sans_objet"]) < set(bulletin.SOURCES), numero)
            self.assertIn(numero, vigilance_outremer.ZONES)
            self.assertEqual(set(territoires.reglages(numero)["bilan_24h"]), {"pluie_mm", "rafale_kmh", "neige_fraiche_cm"})


class OutreMer(Local):
    def test_martinique_bulletin_complet(self):
        r, html, texte = self.bulletin("972")
        for nom, x in r.items():
            attendu = SANS_OBJET if nom in territoires.METROPOLE_SEULE else OK
            self.assertEqual((x.statut, x.avertissements), (attendu, []), nom)
        for absent in ("Vigicrues", "Bison Futé", "carburant", "Arcep", "Ecowatt", "Neige fraîche", "Météo des forêts",
                       "surcote", "Routes nationales"):
            self.assertNotIn(absent, texte + html, absent)
        self.assertIn("7 h 01", texte)                      # heure de Fort-de-France
        self.assertIn("Températures maximales", texte)      # toute l'annee
        # UV extreme : montre, mais pas un point d'attention sous les tropiques.
        self.assertIn("Indice UV : extrême", texte)
        self.assertNotIn("- indice UV", texte.split("VIGILANCE PAR PHÉNOMÈNE")[0])

    def test_polynesie_bulletin_complet(self):
        r, html, texte = self.bulletin("987")
        absentes = set(territoires.OUTRE_MER["987"]["sans_objet"]) | {"volcans"}
        for nom, x in r.items():
            self.assertEqual((x.statut, x.avertissements), (SANS_OBJET if nom in absentes else OK, []), nom)
        for lieu in ("Papeete", "Bora-Bora", "Rangiroa", "Tubuai"):
            self.assertIn(lieu, texte)
        self.assertIn("Aucun système tropical à moins de 2 500 km", texte + html.replace("&nbsp;", " "))

    def test_sept_heures_dans_chaque_territoire(self):
        """Le planificateur appelle a 5 h 59, 10 h 59 et 16 h 59 UTC en hiver,
        et une heure plus tot pour la metropole en ete."""
        metropole = ["29", "42", "63", "73"]
        for quand, attendu in (((2026, 12, 16, 4, 59), []), ((2026, 12, 16, 5, 59), metropole),
                               ((2026, 12, 16, 6, 59), metropole), ((2026, 12, 16, 10, 59), ["972"]),
                               ((2026, 12, 16, 11, 59), ["972"]), ((2026, 12, 16, 16, 59), ["987"]),
                               ((2026, 12, 16, 17, 59), ["987"]), ((2026, 12, 16, 21, 59), []),
                               ((2026, 7, 14, 4, 59), metropole), ((2026, 7, 14, 10, 59), ["972"]),
                               ((2026, 7, 14, 16, 59), ["987"])):
            instant = datetime(*quand, tzinfo=timezone.utc)
            self.assertEqual(sorted(bulletin.choisir("tous", True, instant)), attendu, quand)
        # Le rattrapage ne reprend que ce qui n'est pas parti (jour local).
        etat = os.path.join(bulletin.DOSSIER, "987", "etat-envoi.json")
        with open(etat, "w", encoding="utf-8") as fh:
            json.dump({"date": "2026-12-16"}, fh)
        self.assertEqual(bulletin.choisir("tous", True, datetime(2026, 12, 16, 17, 59, tzinfo=timezone.utc)), [])
        self.assertEqual(bulletin.choisir("tous", True, datetime(2026, 12, 17, 16, 59, tzinfo=timezone.utc)), ["987"])

    def test_vrais_lecteurs_d_abord(self):
        """Les bulletins partent l'un apres l'autre : les departements en test passent apres."""
        matinee = datetime(2026, 12, 16, 5, 59, tzinfo=timezone.utc)
        for numero, test in (("63", False), ("42", True)):
            chemin = os.path.join(bulletin.DOSSIER, numero, "parametres.json")
            with open(chemin, encoding="utf-8") as fh:
                p = json.load(fh)
            p["en_test"] = test
            with open(chemin, "w", encoding="utf-8") as fh:
                json.dump(p, fh)
        self.assertEqual(bulletin.choisir("tous", True, matinee), ["63", "29", "42", "73"])

    def test_choix_a_la_main(self):
        nuit = datetime(2026, 12, 16, 1, 0, tzinfo=timezone.utc)
        self.assertEqual(sorted(bulletin.choisir("tous", False, nuit)), ["29", "42", "63", "73", "972", "987"])
        self.assertEqual(bulletin.choisir("29, 972 29", False, nuit), ["29", "972"])
        self.assertEqual(bulletin.choisir("987", True, nuit), ["987"])
        with self.assertRaises(SystemExit):
            bulletin.choisir("29 98", False, nuit)


class Metropole(Local):
    def test_finistere_et_savoie_complets(self):
        for numero, rubrique in (("29", "mer"), ("73", "avalanches")):
            r, html, texte = self.bulletin(numero)
            for nom, x in r.items():
                if nom in ("uv", "forets", "canicule"):
                    self.assertEqual(x.statut, HORS_SAISON, (numero, nom))
                elif nom in ("cyclones", "volcans") or nom in ("mer", "avalanches") and nom != rubrique:
                    self.assertEqual(x.statut, SANS_OBJET, (numero, nom))
                elif nom != "carburants":           # flux d'essai : Puy-de-Dome seulement
                    self.assertEqual((x.statut, x.avertissements), (OK, []), (numero, nom))

    def test_phrase_des_observations(self):
        """Nombre de stations et heure des mesures."""
        self.assertRegex(self.bulletin("29")[2], r"Météo-France, \d+ stations du département, mesures jusqu’à ")
        self.assertRegex(self.bulletin("987")[2], r"Météo-France, \d+ stations du territoire, mesures jusqu’à ")

    def test_vigilance_vagues_submersion_et_avalanches(self):
        r, html, texte = self.bulletin("29", niveaux={"9": 3})
        self.assertIn("vigilance orange vagues-submersion", texte)
        r, html, texte = self.bulletin("73", niveaux={"8": 4})
        self.assertIn("vigilance rouge avalanches", texte)


class SimulationLocale(Local):
    def test_toutes_les_alarmes(self):
        attendus = {"73": ("avalanches : risque fort", "canicule : moyennes", "séisme : magnitude"),
                    "29": ("mer : vagues de", "mer : surcote de", "littoral : rafales de", "canicule : moyennes"),
                    "972": ("mer : vagues de", "cyclone : ouragan Exemple", "Montagne Pelée [simulé] : ", "séisme : magnitude"),
                    "987": ("mer : vagues de", "cyclone : ", "séisme : magnitude")}
        for numero, phrases in attendus.items():
            _, html, texte = self.bulletin(numero, simuler=True)
            self.assertIn("SIMULATION", texte)
            for phrase in phrases:
                self.assertIn(phrase, texte, (numero, phrase))
        self.assertNotIn("neige fraîche", texte)            # Polynesie


# ----------------------------------------------------------------- en test

class EnTest(Local):
    def test_seule_l_adresse_d_essai(self):
        """"en_test" : bulletin normal, enregistre, mais remis a la seule adresse d'essai."""
        self.choisir("29")
        monde = monde_local.MondeLocal(self.p)
        with mock.patch.dict(os.environ, {"COURRIEL_DESTINATAIRES": "prefecture@exemple.invalid"}):
            journal, erreur = self.lancer(monde=monde, numero="29")
        self.assertIsNone(erreur, journal)
        message = socle.FauxServeur.messages[0]
        self.assertEqual(message["Subject"], "Veille sécurité civile 29 - mercredi 16 décembre 2026")
        self.assertEqual(message["Bcc"], "essai@messagerie.invalid")
        self.assertEqual(message["From"].addresses[0].addr_spec, "veille@messagerie.invalid")
        self.assertEqual(socle.FauxServeur.connexions[0]["enveloppe_a"], ["essai@messagerie.invalid"])
        self.assertTrue(bulletin.deja_envoye("29", date(2026, 12, 16)))

    def test_sans_secret_de_destinataires(self):
        self.choisir("29")
        with mock.patch.dict(os.environ, {"COURRIEL_DESTINATAIRES": ""}):
            _, erreur = self.lancer(monde=monde_local.MondeLocal(self.p), numero="29")
            self.assertIsNone(erreur)
            socle.FauxServeur.messages = []
            _, erreur = self.lancer(numero="63")            # le 63 n'est plus « en test » : son secret est exige
        self.assertIn("COURRIEL_DESTINATAIRES", erreur)
        self.assertEqual(socle.FauxServeur.messages, [])


# ----------------------------------------------- chaque dossier d'essai

class ChaqueDepartement(socle.Base):
    """Un bulletin entier, normal puis en simulation, pour chaque dossier d'essai."""
    bulletin = Local.bulletin

    def choisir(self, numero):
        self.p, self.maintenant = bulletin.charger_parametres(numero), matin(numero)

    def test_bulletin_de_chaque_departement(self):
        for numero in bulletin.departements():
            with self.subTest(departement=numero):
                for simuler in (False, True):
                    r, html, texte = self.bulletin(numero, simuler)
                    self.assertIn(self.p["nom"], html)
                    for nom, x in r.items():
                        if nom != "carburants":     # flux d'essai : Puy-de-Dome seulement
                            self.assertNotEqual(x.statut, ND, (nom, x.avertissements))
                    self.assertEqual(r["mer"].ok, bool((self.p.get("mer") or {}).get("points")))
                    self.assertEqual(r["avalanches"].ok, bool(self.p.get("massifs")))


# ----------------------------------------------------- ajouter un departement

class RayonDesVagues(unittest.TestCase):
    def test_distance_annoncee(self):
        point = {"nom": "A", "latitude": 14.6, "longitude": -61.2}
        for numero, reglage, attendu in (("972", {}, 25), ("972", {"rayon_km": 12}, 12), ("29", {}, 15)):
            self.assertEqual(mer.rayon_vagues({"departement": numero, "mer": {"points": [dict(point, **reglage)]}}), attendu)


class OutilDepartement(unittest.TestCase):
    def test_noms_des_balises(self):
        communes = [{"nom": n} for n in ("Fort-de-France", "Étretat", "Nice", "Le Conquet", "Saint-Étienne", "Papeete")]
        for brut, attendu in (("FORT-DE-FRANCE-MARTINIQUE", "Fort-de-France"), ("ETRETAT", "Étretat"),
                              ("NICE STADE RIVIERA", "Nice, Stade-Riviera"), ("LE CONQUET", "Le Conquet"),
                              ("PAPEETE-TAHITI", "Papeete"), ("CENTRE DE RECHERCHE", "Centre-de-Recherche")):
            self.assertEqual(preparer.nom_de_balise(brut, communes), attendu)

    def test_ports_repartis_sur_la_cote(self):
        def port(nom, latitude, longitude):
            return {"nom": nom, "latitude": latitude, "longitude": longitude}
        cote = [port("A", 48.0, -4.0), port("B", 48.05, -4.0), port("C", 48.4, -4.0), port("D", 48.9, -4.0)]
        self.assertEqual([p["nom"] for p in preparer.ports_eloignes(cote)], ["A", "C", "D"])
        self.assertEqual([p["nom"] for p in preparer.ports_eloignes(cote[:2])], ["A"])      # trop proches
        self.assertEqual(preparer.ports_eloignes([]), [])

    def commune(self, code, nom, latitude, longitude, population):
        return {"code": code, "nom": nom, "population": population,
                "mairie": {"type": "Point", "coordinates": [longitude, latitude]}}

    def test_choix_des_villes(self):
        communes = [self.commune("73065", "Chambéry", 45.5665, 5.9207, 60000), self.commune("73008", "Aix", 45.69, 5.91, 32000),
                    self.commune("73011", "Albertville", 45.6756, 6.3926, 20000),
                    self.commune("73054", "Village haut", 45.45, 6.98, 1600), self.commune("73304", "Hameau", 45.46, 6.99, 120)]
        villes = lambda h: [v["nom"] for v in preparer.choisir_villes("73", communes, h)]
        self.assertEqual(villes({"73054": 1850, "73304": 2000, "73065": 270}), ["Chambéry", "Albertville", "Village haut"])
        self.assertEqual(villes({"73065": 270}), ["Chambéry", "Albertville", "Village haut"])       # troisieme ville
        # Territoire disperse : villes imposees, a la position de la station.
        papeete = preparer.choisir_villes("987", [self.commune("98735", "Papeete", -17.6, -149.5, 26000)], {})
        self.assertEqual(preparer.position(papeete[0]), (-17.5373, -149.5667))

    def test_autres_lieux_proposes(self):
        communes = [self.commune("1", "Chef-lieu", 45.5, 6.0, 60000), self.commune("2", "Ville", 45.6, 6.0, 9000),
                    self.commune("3", "Station", 45.4, 6.9, 1600), self.commune("4", "Hameau", 45.4, 6.9, 80)]
        self.assertEqual(preparer.autres_lieux(communes, communes[:1], {"1": 270, "2": 344, "3": 1846}),
                         "Ville (340 m), Station (1 850 m)")

    def test_stations_du_departement_et_de_ses_abords(self):
        communes = [self.commune("61001", "Alençon", 48.4302, 0.082, 25000)]
        stations = {"ML4": [["A", "Alençon"], ["B", "Le Mans"], ["C", "Inconnue de Hub'Eau"]],
                    "NO40": [["E", "Plus loin"], ["D", "Loin"]]}
        lieux = {"A": (48.43, 0.09), "B": (48.0, 0.2), "C": (None, None), "D": (49.2, 0.2), "E": (49.4, 0.2)}

        def lire(url):
            return {"data": [{"code_station": c, "latitude_station": a, "longitude_station": o}
                             for c, (a, o) in lieux.items()]}
        with mock.patch.object(preparer, "lire", lire), redirect_stdout(StringIO()):
            self.assertEqual(preparer.stations_voisines(stations, communes),
                             {"ML4": [["A", "Alençon"]], "NO40": [["D", "Loin"]]})        # a defaut, la plus proche
        with mock.patch.object(preparer, "lire", side_effect=SourceIndisponible("muet")), \
                mock.patch.object(preparer, "A_COMPLETER", []) as manques, redirect_stdout(StringIO()):
            self.assertEqual(preparer.stations_voisines(stations, communes), stations)
            self.assertEqual(preparer.stations_voisines({}, communes), {})
        self.assertEqual(len(manques), 1)

    def test_prefectures_et_sites_routiers(self):
        prefectures = preparer.table("prefectures.csv")
        for numero in ["%02d" % n for n in range(1, 96) if n != 20] + ["2A", "2B"] + sorted(territoires.OUTRE_MER):
            self.assertTrue(prefectures[numero]["commune"].startswith(numero[:2]), numero)
        for ligne in preparer.table("inforoutes.csv").values():
            self.assertRegex(ligne["adresse"], r"^https?://")

    def test_fichier_lisible(self):
        with open(os.path.join(FIXTURES, "972", "parametres.json"), encoding="utf-8") as fh:
            brut = fh.read()
        self.assertEqual(preparer.mise_en_forme(json.loads(brut)) + "\n", brut)

    def test_altitudes(self):
        self.assertEqual([preparer.ecrire_altitude(x) for x in (None, 2.4, 14, 268, 1846)],
                         ["", "2 m", "14 m", "270 m", "1 850 m"])

    def test_reglages_complets_sans_internet(self):
        """Une source muette laisse un reglage a completer, sans rien arreter."""
        carre = {"type": "Polygon", "coordinates": [[[5.8, 45.3], [7.1, 45.3], [7.1, 45.9], [5.8, 45.9], [5.8, 45.3]]]}
        communes = [dict(self.commune("73065", "Chambéry", 45.5665, 5.9207, 60000), contour=carre, codeRegion="84"),
                    dict(self.commune("73011", "Albertville", 45.6756, 6.3926, 20000), contour=carre, codeRegion="84")]

        def lire(url):
            if "/communes?" in url:
                return communes
            if url.endswith("/departements/73"):
                return {"nom": "Savoie"}
            raise SourceIndisponible("muet (test)")

        def muet(*a, **k):
            raise SourceIndisponible("muet (test)")
        with mock.patch.object(preparer, "lire", lire), mock.patch.object(preparer.atmo, "connexion", muet), \
                mock.patch.object(preparer.meteofrance, "http", muet), mock.patch.object(preparer.commun, "http", muet), \
                mock.patch.object(preparer, "A_COMPLETER", []) as manques, redirect_stdout(StringIO()):
            p, _ = preparer.preparer("73")
        self.assertEqual((p["nom"], p["en_test"], p["envoi"]["serveur"]), ("Savoie", True, courriel.SERVEUR_EXEMPLE))
        self.assertEqual([t["nom"] for t in p["temperatures"]], ["Chambéry", "Albertville"])
        self.assertEqual((p["troncons_vigicrues"], p["balises_teleray"], "mer" in p), ([], [], False))
        self.assertGreaterEqual(len(manques), 4)


if __name__ == "__main__":
    unittest.main()
