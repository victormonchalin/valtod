# -*- coding: utf-8 -*-
"""Faux Internet des risques locaux et de l'outre-mer : reponses reelles du
29/12/2026 (reduites), decalees au jour du bulletin d'essai (16/12/2026), et
petits fichiers fabriques pour les modeles de prevision."""
import io
import json
import math
import re
import urllib.parse
import zipfile
from datetime import date, datetime, timedelta, timezone

import fabrique
import test_bulletin as socle
from sources import commun, territoires

PANNES = {"avalanches": "DPBRA", "vagues": "MFWAM", "surcote": "HYCOM2D", "rafale": "WIND_SPEED_GUST",
          "seismes": "/fdsnws/event", "nhc": "nhc.noaa.gov", "gdacs": "gdacs.org", "vigilance": "DPVigilance"}
_fichiers = {}


def decaler(octets, jours):
    """Toutes les dates AAAA-MM-JJ d'un fichier, decalees."""
    def un(m):
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3))) + timedelta(days=jours)
        return d.isoformat().encode()
    return re.sub(rb"(20\d\d)-(\d\d)-(\d\d)", un, octets)


def archive(jours, texte=True):
    """Archive de la vigilance outre-mer, carte et bulletin de suivi decales."""
    sortie = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(socle.echantillon("vigilance-martinique.zip"))) as lue, \
            zipfile.ZipFile(sortie, "w", zipfile.ZIP_DEFLATED) as ecrite:
        for info in lue.infolist():
            if info.filename.endswith(".pdf") and not texte:
                continue
            quand = datetime(*info.date_time) + timedelta(days=jours)
            ecrite.writestr(zipfile.ZipInfo(info.filename, date_time=quand.timetuple()[:6]),
                            decaler(lue.read(info), jours))
    return sortie.getvalue()


def surcotes(modele, jours):
    """Fichier des surcotes : dates en colonnes (annee, mois, jour...)."""
    lignes = socle.echantillon("surcote-%s.txt" % modele).decode().splitlines()
    sortie = [lignes[0]]
    for l in lignes[1:]:
        if l.strip():
            d = date(int(l[:4]), int(l[4:8]), int(l[8:12])) + timedelta(days=jours)
            sortie.append("%4d%4d%4d%s" % (d.year, d.month, d.day, l[12:]))
    return "\n".join(sortie).encode()


def fdsn(url, contenu):
    """Filtre d'un service FDSN : dates, distance, magnitude."""
    q = {c: v[0] for c, v in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).items()}
    lignes = contenu.decode().splitlines()
    gardees = []
    for l in lignes[1:]:
        c = l.split("|")
        km = commun.distance_km(float(q["latitude"]), float(q["longitude"]), float(c[2]), float(c[3]))
        if q["starttime"] <= c[1][:19] <= q["endtime"] and km <= 111.2 * float(q["maxradius"]) \
                and float(c[10]) >= float(q.get("minmagnitude", -9)):
            gardees.append(l)
    return (200, "\n".join([lignes[0]] + gardees).encode()) if gardees else (204, b"")


def vagues(url, entetes, hauteur, zone, pas):
    """Morceau demande d'un fichier de vagues (18 grandeurs, ici 4)."""
    reseau, echeance = re.search(r"/pnt/([^/]+)/", url).group(1), int(re.search(r"__(\d{3})H__", url).group(1))
    cle = (reseau, echeance, zone, id(hauteur))
    if cle not in _fichiers:
        quand = datetime.strptime(reseau, "%Y-%m-%dT%H:%M:%SZ") + timedelta(hours=echeance)
        _fichiers[cle] = b"".join(
            fabrique.grib2(f, *zone, pas, parametre=p, decimales=2, bits=16)
            for p, f in ((14, lambda la, lo: 280.0), (15, lambda la, lo: 9.0),
                         (3, lambda la, lo: hauteur(la, lo, quand)), (34, lambda la, lo: 13.5)))
    debut, fin = (int(x) for x in entetes["Range"][6:].split("-"))
    return 206, _fichiers[cle][debut:fin + 1]


def cadre(points, pas):
    """Zone de la carte des vagues : autour des points du departement."""
    marge = 0.5
    las, los = [p["latitude"] for p in points], [p["longitude"] for p in points]
    return tuple(round(round(x / pas) * pas, 2) for x in (max(las) + marge, min(las) - marge, min(los) - marge, max(los) + marge))


def houle(la, lo, quand):
    """Vagues : 2 m, 7,5 m au large de l'ile d'Ouessant de 15 h a 16 h UTC."""
    ecart = max(0.0, abs((quand - datetime(2026, 12, 16, 15, 30)).total_seconds() / 3600) - 0.5)
    pic = math.exp(-(ecart / 6) ** 2)
    large = max(0.0, min(1.0, (-4.9 - lo) / 0.3))
    return round(2.0 + 5.5 * pic * large, 2)


def carte_metropole(parametres, niveaux):
    """Carte de vigilance reelle (16/12/2026) ou le departement remplace le
    63 ; niveaux : {identifiant du phenomene: couleur} du jour."""
    d = json.loads(socle.carte(aujourdhui=niveaux))
    plus = [{"avalanches": "8", "vagues_submersion": "9"}[c] for c in parametres.get("phenomenes_supplementaires", [])]
    for periode in d["product"]["periods"]:
        domaine = next(x for x in periode["timelaps"]["domain_ids"] if x["domain_id"] == "63")
        domaine["domain_id"] = parametres["departement"]
        presents = {str(i["phenomenon_id"]) for i in domaine["phenomenon_items"]}
        domaine["phenomenon_items"] += [{"phenomenon_id": i, "phenomenon_max_color_id": 1, "timelaps_items": []}
                                        for i in plus if i not in presents]
        # Les vagues-submersion sont portees par une zone a part, la cote ("2910").
        cote = [i for i in domaine["phenomenon_items"] if str(i["phenomenon_id"]) == "9"]
        if cote:
            domaine["phenomenon_items"] = [i for i in domaine["phenomenon_items"] if i not in cote]
            periode["timelaps"]["domain_ids"].append(
                {"domain_id": parametres["departement"] + "10", "phenomenon_items": cote})
    return json.dumps(d).encode()


def vigicrues_du_departement(parametres):
    """Flux Vigicrues reel, ou les troncons du departement remplacent les premiers."""
    d = json.loads(socle.echantillon("vigicrues.json"))
    for troncon, code in zip(d["features"], parametres["troncons_vigicrues"]):
        troncon["properties"].update(CdEntCru=code, LbEntCru="Cours d’eau " + code)
    return json.dumps(d).encode()


class MondeLocal(socle.Monde):
    """Complete le faux Internet des tests par les nouvelles sources.
    parametres : reglages du departement, pour adapter les reponses reelles
    du Puy-de-Dome ; niveaux : vigilance du jour (metropole) ; vents :
    rafales prevues (km/h) ; houle : hauteur des vagues (m)."""

    def __init__(self, parametres=None, pannes=(), niveaux=None, vents=None, houle=houle, **remplacements):
        super().__init__([p for p in pannes if p not in PANNES or p in socle.HOTES], **remplacements)
        self.coupes = {PANNES[p] for p in pannes if p in PANNES}
        numero = parametres["departement"] if parametres else "63"
        self.outre_mer = numero in territoires.OUTRE_MER
        # Bulletins d'avalanche et surcotes de la veille ; vigilance outre-mer du jour.
        self.jours = -13 if self.outre_mer else -14
        self.vents, self.houle = vents or (lambda la, lo, h: 60.0), houle
        self.points = ((parametres or {}).get("mer") or {}).get("points") or []
        if parametres and not self.outre_mer and numero != "63":
            self.remplacements.setdefault("carte", carte_metropole(parametres, niveaux or {}))
            self.remplacements.setdefault("vigicrues", vigicrues_du_departement(parametres))
            self.remplacements.setdefault("vigieau", socle.echantillon("vigieau.json").replace(
                b'"code": "63"', b'"code": "%s"' % numero.encode()))
        elif numero == "972":
            self.remplacements.setdefault("vigieau", socle.echantillon("vigieau.json").replace(b'"code": "63"', b'"code": "972"'))
        self.numero = numero
        if self.outre_mer:              # mesures decalees au matin local
            matin = datetime(2026, 12, 16, 7, 1, tzinfo=commun.ZoneInfo(territoires.fuseau(numero)))
            ecart = matin - socle.MATIN
            self.remplacements.setdefault("teleray", socle.flux_teleray(fin=matin - timedelta(minutes=11)))
            mesures = json.loads(socle.echantillon("observations-63.json"))
            for l in mesures:
                quand = datetime.fromisoformat(l["validity_time"].replace("Z", "+00:00")) + ecart
                l["validity_time"] = quand.strftime("%Y-%m-%dT%H:%M:%SZ")
            self.remplacements.setdefault("observations", json.dumps(mesures).encode())

    def http(self, url, donnees=None, entetes=None, delai=40, essais=3, acceptes=()):
        if any(hote in url for hote in self.coupes):
            self.appels.append(url)
            raise commun.SourceIndisponible("%s injoignable (test)" % urllib.parse.urlsplit(url).netloc)
        reponse = self.locale(url, entetes or {})
        if reponse is None:
            return super().http(url, donnees, entetes, delai, essais, acceptes)
        self.appels.append(url)
        if reponse[0] != 200 and reponse[0] != 206 and reponse[0] not in acceptes:
            raise commun.SourceIndisponible("erreur %d (test)" % reponse[0])
        return reponse

    def locale(self, url, entetes):
        r, e = self.remplacements, socle.echantillon
        if "DPBRA" in url:
            if "liste-massifs" in url:
                return 200, e("massifs.json")
            if "bra" in r:
                return (404, b"") if r["bra"] is None else (200, r["bra"])
            return 200, decaler(e("bra-9.xml" if "id-massif=9&" in url else "bra-21.xml"), self.jours)
        if "vigilanceom" in url:
            return 200, r.get("archive") or archive(self.jours)
        if "polynesie/" in url:
            if "textesvigilance" in url:
                return 200, r.get("textes_polynesie") or e("vigilance-polynesie-textes.json")
            return 200, r.get("carte_polynesie") or decaler(e("vigilance-polynesie.json"), self.jours)
        if "MFWAM" in url:
            if "2026-12-16T00:00:00Z" not in url:           # calcul de la nuit : le seul publie
                return 404, b""
            pas = 0.05 if "/0025/" in url else 0.1
            return vagues(url, entetes, self.houle, cadre(self.points, pas), pas)
        if "HYCOM2D" in url:
            modele = re.search(r"HYCOM2D-(\w+)/", url).group(1)
            if "2026-12-15T06:00:00Z" in url and modele in ("WARO", "MARO"):
                return 200, surcotes(modele, self.jours)
            return 404, b""
        if "/wcs/" in url and (self.numero != "63" or "arpege" in url or "GetCapabilities" in url):
            return self.previsions(url)
        if "0025/packages/UVQ" in url or "/phealth/" in url and "EURW1S40" not in url:
            if "2026-12-16T00:00:00Z" not in url:
                return 404, b""
            return 200, b"".join(fabrique.grib2(lambda la, lo: 11.4, *zone, 0.25, discipline=0, categorie=4, parametre=51,
                                                maximum_jusqua=(2026, 12, 17, 0))
                                 for zone in [(16, 13, -62, -60) if "CARAIB" in url else (-13, -25, -153, -147)])
        if "fdsnws/event" in url:
            if "earthquake.usgs.gov" in url:
                return (200, r["usgs"]) if "usgs" in r else (204, b"")
            if "seismes" in r:
                return (200, r["seismes"]) if r["seismes"] else (204, b"")
            return fdsn(url, decaler(e("seismes-pelee.txt" if "latitude=14.8" in url else "seismes-france.txt"), self.jours))
        if "nhc.noaa.gov" in url:
            return 200, r.get("nhc") or b'{"activeStorms": []}'
        if "gdacs.org" in url:
            return 200, r.get("gdacs") or e("gdacs.json")
        return None

    def previsions(self, url):
        """Services WCS : AROME (France et outre-mer) et ARPEGE."""
        if "GetCapabilities" in url:
            serie = "2026-12-16T%s" % ("00.00.00Z" if "arpege" in url or self.outre_mer else "03.00.00Z")
            return 200, self.remplacements.get("capacites") or " ".join(
                "%s__SPECIFIC_HEIGHT_LEVEL_ABOVE_GROUND___%s" % (c, serie) for c in
                ("TEMPERATURE", "WIND_SPEED_GUST", "MINIMUM_TEMPERATURE", "MAXIMUM_TEMPERATURE")).encode()
        champ = re.search(r"coverageid=([A-Z_]+?)__", url).group(1)
        heure = datetime.strptime(re.search(r"time\((.*?)\)", url).group(1), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        la, lo = ([float(x) for x in re.search(r"%s\((.*?)\)" % c, url).group(1).split(",")] for c in ("lat", "long"))
        valeur = {"WIND_SPEED_GUST": lambda a, b: self.vents(a, b, heure) / 3.6,
                  "MINIMUM_TEMPERATURE": lambda a, b: 21.0, "MAXIMUM_TEMPERATURE": lambda a, b: 36.0,
                  "TEMPERATURE": lambda a, b: 28.0 if abs(a) < 25 else 4.0}[champ]
        pas = 0.02 if la[1] - la[0] < 3 else 0.1
        return 200, fabrique.geotiff(valeur, la[0], la[1], lo[0], lo[1], pas, "m/s" if "WIND" in champ else "C")


def seisme(magnitude, latitude, longitude, quand, genre="earthquake", profondeur=10.0):
    """Ligne d'un catalogue FDSN."""
    return ("id|%s|%s|%s|%s|auteur|cat|contrib|id|ML|%s|auteur|quelque part|%s"
            % (quand.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"), latitude, longitude, profondeur, magnitude, genre))


ENTETE = ("#EventID|Time|Latitude|Longitude|Depth/km|Author|Catalog|Contributor|ContributorID|MagType|Magnitude|MagAuthor|"
          "EventLocationName|EventType")


def catalogue(*lignes):
    return "\n".join((ENTETE,) + lignes).encode()


def json_octets(objet):
    return json.dumps(objet).encode()
