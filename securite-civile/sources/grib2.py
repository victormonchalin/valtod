# -*- coding: utf-8 -*-
"""Lecture d'un fichier GRIB2 sans bibliotheque, limitee a ce que publie
Meteo-France pour l'indice UV et les vagues : grille reguliere
latitude-longitude (gabarit 3.0), valeur a une heure donnee ou produit
statistique sur une periode (gabarit 4.8), compression CCSDS (gabarit 5.42,
norme CCSDS 121.0-B, celle de libaec), avec ou sans masque de points
(section 6 : les terres, pour les vagues).

Seule la partie du champ necessaire est decompressee : la lecture s'arrete
au dernier point demande, et les paquets de valeurs sans point demande sont
sautes (indispensable pour la carte mondiale des vagues, 6 millions de
points)."""
import math
import struct
from datetime import datetime, timezone


class FormatInattendu(Exception):
    pass


def _signe(octets):
    """Entier GRIB2 « signe-grandeur » (bit de tete = signe)."""
    n = int.from_bytes(octets, "big")
    bit = 1 << (8 * len(octets) - 1)
    return -(n & (bit - 1)) if n & bit else n


class _Bits:
    """Lecture bit a bit, poids fort en tete."""

    def __init__(self, octets):
        self.octets, self.pos = octets, 0
        self.total = 8 * len(octets)

    def lire(self, n):
        if n == 0:
            return 0
        if self.pos + n > self.total:
            raise FormatInattendu("donnees CCSDS tronquees")
        debut, fin = self.pos >> 3, (self.pos + n + 7) >> 3
        valeur = int.from_bytes(self.octets[debut:fin], "big")
        decalage = (fin << 3) - self.pos - n
        self.pos += n
        return (valeur >> decalage) & ((1 << n) - 1)

    def zeros(self):
        """Sequence fondamentale : nombre de 0 avant le prochain 1."""
        n = 0
        while True:
            if self.pos >= self.total:
                raise FormatInattendu("donnees CCSDS tronquees")
            octet = self.octets[self.pos >> 3]
            reste = octet & (0xFF >> (self.pos & 7))
            if reste:
                saut = (8 - (self.pos & 7)) - reste.bit_length()
                self.pos += saut + 1
                return n + saut
            saut = 8 - (self.pos & 7)
            n += saut
            self.pos += saut

    def sauter_uns(self, n):
        """Avance jusqu'apres le n-ieme bit a 1 (n codes unaires sautes)."""
        i = self.pos >> 3
        try:
            octet = self.octets[i] & (0xFF >> (self.pos & 7))
            while len(_UNS[octet]) < n:
                n -= len(_UNS[octet])
                i += 1
                octet = self.octets[i]
        except IndexError:
            raise FormatInattendu("donnees CCSDS tronquees")
        self.pos = (i << 3) + _UNS[octet][n - 1]


# Pour chaque octet, position qui suit chacun de ses bits a 1.
_UNS = [tuple(p + 1 for p in range(8) if o & (0x80 >> p)) for o in range(256)]

# Table de la « seconde extension » (CCSDS 121.0-B, 3.4.2.4).
_SE = []
for _i in range(64):
    for _j in range(_i + 1):
        _SE.append((_i, len(_SE) - _j))


def _sauter_rsi(flux, bits, bloc, rsi, longueur_id, pretraitement):
    """Traverse un intervalle entier (rsi blocs) sans calculer ses valeurs."""
    non_compresse, b = (1 << longueur_id) - 1, 0
    while b < rsi:
        ref = pretraitement and b == 0
        ident = flux.lire(longueur_id)
        if ident == non_compresse:
            flux.pos += bits * bloc
        elif ident:
            taille = bloc - 1 if ref else bloc
            if ref:
                flux.pos += bits
            flux.sauter_uns(taille)
            flux.pos += (ident - 1) * taille
        else:
            seconde = flux.lire(1)
            if ref:
                flux.pos += bits
            if seconde:
                flux.sauter_uns(bloc // 2)
            else:
                n = flux.zeros() + 1
                b += min(rsi - b, 64 - b % 64) if n == 5 else n - 1 if n > 5 else n
                continue
        b += 1


def ccsds(octets, bits, bloc, rsi, drapeaux, combien, utiles=None):
    """Les `combien` premiers echantillons (entiers non signes) d'un flux
    CCSDS. drapeaux : 8 = pretraitement, 1 = signe, 32 = RSI cale sur un
    octet, 16 = codage restreint. utiles : rangs voulus ; les intervalles
    qui n'en contiennent aucun sont sautes (leurs valeurs restent a None)."""
    if drapeaux & 1:
        raise FormatInattendu("donnees CCSDS signees non prises en charge")
    pretraitement = bool(drapeaux & 8)
    if bits > 16:
        longueur_id = 5
    elif bits > 8:
        longueur_id = 4
    elif drapeaux & 16 and bits <= 4:
        longueur_id = 1 if bits <= 2 else 2
    else:
        longueur_id = 3
    non_compresse = (1 << longueur_id) - 1
    xmax = (1 << bits) - 1
    flux, sortie, taille_rsi = _Bits(octets), [], rsi * bloc
    voulus = None if utiles is None else {r // taille_rsi for r in utiles}
    while len(sortie) < combien:
        # Un intervalle d'echantillons de reference (RSI) : rsi blocs.
        if drapeaux & 32:
            flux.pos = (flux.pos + 7) & ~7
        if voulus is not None and len(sortie) // taille_rsi not in voulus:
            _sauter_rsi(flux, bits, bloc, rsi, longueur_id, pretraitement)
            sortie.extend([None] * taille_rsi)
            continue
        residus, b = [], 0
        while b < rsi and len(sortie) + len(residus) < combien:
            ref = pretraitement and b == 0
            ident = flux.lire(longueur_id)
            if ident == 0:                      # faible entropie
                seconde = flux.lire(1)
                if ref:
                    residus.append(flux.lire(bits))
                if seconde:                     # seconde extension
                    i = 1 if ref else 0
                    while i < bloc:
                        m = flux.zeros()
                        if m >= len(_SE):
                            raise FormatInattendu("code CCSDS invalide")
                        beta, ms = _SE[m]
                        d1 = m - ms
                        if not i & 1:
                            residus.append(beta - d1)
                            i += 1
                        residus.append(d1)
                        i += 1
                    b += 1
                else:                           # blocs de zeros
                    n = flux.zeros() + 1
                    if n == 5:                  # « reste du segment »
                        n = min(rsi - b, 64 - b % 64)
                    elif n > 5:
                        n -= 1
                    residus.extend([0] * (n * bloc - (1 if ref else 0)))
                    b += n
            elif ident == non_compresse:
                residus.extend(flux.lire(bits) for _ in range(bloc))
                b += 1
            else:                               # option « split », k = ident - 1
                k = ident - 1
                if ref:
                    residus.append(flux.lire(bits))
                taille = bloc - (1 if ref else 0)
                hauts = [flux.zeros() for _ in range(taille)]
                if k:
                    residus.extend((h << k) | flux.lire(k) for h in hauts)
                else:
                    residus.extend(hauts)
                b += 1
        if not pretraitement:
            sortie.extend(residus)
            continue
        # Post-traitement : prediction par l'echantillon precedent.
        x = residus[0]
        sortie.append(x)
        for d in residus[1:]:
            theta = x if x < xmax - x else xmax - x
            if d <= 2 * theta:
                x += (d >> 1) if not d & 1 else -((d + 1) >> 1)
            elif theta == x:
                x += d - theta
            else:
                x -= d - theta
            sortie.append(x)
    return sortie[:combien]


def messages(octets):
    """Decoupe le fichier en messages ; renvoie pour chacun un dictionnaire
    de description et une fonction valeurs(points) -> [valeur ou None]."""
    pos, resultat = 0, []
    while True:
        pos = octets.find(b"GRIB", pos)
        if pos < 0:
            break
        if octets[pos + 7] != 2:
            raise FormatInattendu("fichier GRIB de version %d" % octets[pos + 7])
        total = struct.unpack(">Q", octets[pos + 8:pos + 16])[0]
        resultat.append(_message(octets[pos:pos + total]))
        pos += total
    if not resultat:
        raise FormatInattendu("aucun message GRIB2")
    return resultat


def entete(debut):
    """(longueur, discipline, categorie, parametre) d'un message, d'apres ses
    premiers octets (256 suffisent) : permet de choisir un message dans un
    gros fichier sans le telecharger."""
    if debut[:4] != b"GRIB" or debut[7] != 2:
        raise FormatInattendu("en-tete GRIB2 introuvable")
    p = 16
    while p + 11 <= len(debut):
        if debut[p + 4] == 4:
            return struct.unpack(">Q", debut[8:16])[0], debut[6], debut[p + 9], debut[p + 10]
        p += struct.unpack(">I", debut[p:p + 4])[0] or len(debut)
    raise FormatInattendu("en-tete GRIB2 incomplet")


def _message(m):
    sections, p = {}, 16
    while p < len(m) - 4:
        longueur = struct.unpack(">I", m[p:p + 4])[0]
        sections[m[p + 4]] = m[p:p + longueur]
        p += longueur
    s1, s3, s4, s5, s6, s7 = (sections.get(i) for i in (1, 3, 4, 5, 6, 7))
    if s3 is None or s4 is None or s5 is None or s7 is None:
        raise FormatInattendu("message GRIB2 incomplet")
    if struct.unpack(">H", s3[12:14])[0] != 0:
        raise FormatInattendu("grille GRIB2 non prise en charge")
    ni, nj = struct.unpack(">II", s3[30:38])
    la1, lo1 = (_signe(s3[46:50]) / 1e6, _signe(s3[50:54]) / 1e6)
    di, dj = struct.unpack(">II", s3[63:71])
    balayage = s3[71]
    if balayage & 0b11100000 not in (0, 0b01000000):
        raise FormatInattendu("sens de balayage GRIB2 non pris en charge")
    vers_nord = bool(balayage & 0b01000000)
    if lo1 > 180:
        lo1 -= 360
    gabarit4 = struct.unpack(">H", s4[7:9])[0]
    description = {"discipline": m[6], "categorie": s4[9], "parametre": s4[10], "gabarit": gabarit4,
                   "reseau": datetime(struct.unpack(">H", s1[12:14])[0], *s1[14:19], tzinfo=timezone.utc)}
    if gabarit4 == 8:
        description["fin"] = datetime(struct.unpack(">H", s4[34:36])[0], *s4[36:41], tzinfo=timezone.utc)
        description["statistique"] = s4[46]
        unite, duree = s4[48], struct.unpack(">I", s4[49:53])[0]
        description["duree_h"] = duree * {0: 1 / 60, 1: 1, 2: 24}.get(unite, 0)
    nombre = struct.unpack(">I", s5[5:9])[0]
    gabarit5 = struct.unpack(">H", s5[9:11])[0]
    if gabarit5 != 42:
        raise FormatInattendu("compression GRIB2 %d non prise en charge" % gabarit5)
    reference = struct.unpack(">f", s5[11:15])[0]
    e, d, bits = _signe(s5[15:17]), _signe(s5[17:19]), s5[19]
    drapeaux, bloc, rsi = s5[21], s5[22], struct.unpack(">H", s5[23:25])[0]
    masque = None
    if s6 is not None and s6[5] == 0:
        masque = s6[6:]
    elif s6 is not None and s6[5] != 255:
        raise FormatInattendu("masque GRIB2 non pris en charge")
    donnees = s7[5:]

    def indice(latitude, longitude):
        ecart = longitude - lo1
        if ecart < -di / 2e6:           # carte mondiale : longitudes de 0 a 360
            ecart += 360
        i = round(ecart / (di / 1e6))
        j = round(((latitude - la1) if vers_nord else (la1 - latitude)) / (dj / 1e6))
        if not (0 <= i < ni and 0 <= j < nj):
            raise FormatInattendu("point hors de la grille")
        return j * ni + i

    def valeurs(points):
        """[(latitude, longitude)] -> [valeur, ou None hors masque]."""
        indices = [indice(*p) for p in points]
        rangs = []
        for k in indices:
            if masque is None:
                rangs.append(k)
            elif masque[k >> 3] & (0x80 >> (k & 7)):
                rangs.append(int.from_bytes(masque[:k >> 3], "big").bit_count()
                             + (masque[k >> 3] >> (8 - (k & 7))).bit_count())
            else:
                rangs.append(None)
        utiles = [r for r in rangs if r is not None]
        if not utiles:
            return [None] * len(points)
        if bits == 0:
            brut = [0] * (max(utiles) + 1)
        else:
            brut = ccsds(donnees, bits, bloc, rsi, drapeaux, min(max(utiles) + 1, nombre), utiles)
        return [None if r is None else (reference + brut[r] * 2.0 ** e) / 10.0 ** d for r in rangs]

    def mailles(latitude, longitude, rayon_km):
        """Points de la grille a moins de rayon_km : [(latitude, longitude)]."""
        pas_lon, pas_lat = di / 1e6, dj / 1e6
        cote = max(0.05, math.cos(math.radians(latitude)))
        n_lat, n_lon = int(rayon_km / (111.2 * pas_lat)) + 1, int(rayon_km / (111.2 * cote * pas_lon)) + 1
        la0 = la1 + round((latitude - la1) / pas_lat) * pas_lat
        lo0 = lo1 + round((longitude - lo1) / pas_lon) * pas_lon
        trouvees = []
        for i in range(-n_lat, n_lat + 1):
            for j in range(-n_lon, n_lon + 1):
                la, lo = la0 + i * pas_lat, lo0 + j * pas_lon
                if math.hypot((la - latitude) * 111.2, (lo - longitude) * 111.2 * cote) <= rayon_km:
                    try:
                        indice(la, lo)
                    except FormatInattendu:
                        continue
                    trouvees.append((la, lo))
        return trouvees

    description["valeurs"] = valeurs
    description["mailles"] = mailles
    description["nombre"] = nombre
    return description
