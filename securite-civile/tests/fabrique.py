# -*- coding: utf-8 -*-
"""Fabrique de petits fichiers GRIB2 (compression CCSDS) et GeoTIFF pour les
tests : memes formats que ceux de Meteo-France, valeurs choisies par le test.
Les fichiers reels des vagues pesent de 5 a 93 Mo : impossible de les garder
dans le depot."""
import struct


class _Ecriture:
    def __init__(self):
        self.valeur, self.taille = 0, 0

    def bits(self, valeur, n):
        self.valeur, self.taille = (self.valeur << n) | valeur, self.taille + n

    def unaire(self, n):
        self.bits(1, n + 1)

    def octets(self):
        reste = -self.taille % 8
        return (self.valeur << reste).to_bytes((self.taille + reste) // 8, "big")


def _residus(valeurs, bits):
    """Pretraitement : ecarts a la valeur precedente, ramenes a des entiers positifs."""
    xmax, sortie, x = (1 << bits) - 1, [], None
    for v in valeurs:
        if x is None:
            sortie.append(v)
        else:
            theta, d = min(x, xmax - x), v - x
            sortie.append(2 * d if 0 <= d <= theta else -2 * d - 1 if -theta <= d < 0 else theta + abs(d))
        x = v
    return sortie


def ccsds(valeurs, bits=16, bloc=32, rsi=128):
    """Flux CCSDS 121.0-B (pretraitement seul), avec toutes les options."""
    longueur_id = 5 if bits > 16 else 4 if bits > 8 else 3
    non_compresse, morceaux = (1 << longueur_id) - 1, []
    valeurs = list(valeurs) + [valeurs[-1]] * (-len(valeurs) % bloc)
    f = _Ecriture()
    for debut in range(0, len(valeurs), rsi * bloc):
        res = _residus(valeurs[debut:debut + rsi * bloc], bits)
        blocs, b = [res[i:i + bloc] for i in range(0, len(res), bloc)], 0
        while b < len(blocs):
            ref, corps = b == 0, blocs[b][1:] if b == 0 else blocs[b]
            if not any(corps):                          # blocs de zeros
                n = 1
                while b + n < len(blocs) and (b + n) % 64 and not any(blocs[b + n]):
                    n += 1
                f.bits(0, longueur_id)
                f.bits(0, 1)
                if ref:
                    f.bits(blocs[b][0], bits)
                fin = (b + n) % 64 == 0 or b + n == len(blocs) == rsi
                f.unaire(4 if fin and n >= 5 else n - 1 if n < 5 else n)
                b += n
                continue
            couts = {k: sum((c >> k) + 1 + k for c in corps) for k in range(non_compresse - 1)}
            k = min(couts, key=couts.get)
            paires = [0] + corps if ref else corps
            seconde = [(x + y) * (x + y + 1) // 2 + y for x, y in zip(paires[::2], paires[1::2])]
            if max(seconde) < 60 and sum(seconde) + len(seconde) + 1 < couts[k]:
                f.bits(0, longueur_id)
                f.bits(1, 1)
                if ref:
                    f.bits(blocs[b][0], bits)
                for m in seconde:
                    f.unaire(m)
            elif couts[k] > bits * len(corps):
                f.bits(non_compresse, longueur_id)
                for v in blocs[b]:
                    f.bits(v, bits)
            else:
                f.bits(k + 1, longueur_id)
                if ref:
                    f.bits(blocs[b][0], bits)
                for c in corps:
                    f.unaire(c >> k)
                for c in corps:
                    f.bits(c & ((1 << k) - 1), k)
            b += 1
        morceaux.append(f)                              # un seul flux continu
    return f.octets()


def _signe(n, octets):
    return (abs(n) | (1 << (8 * octets - 1)) if n < 0 else n).to_bytes(octets, "big")


def grib2(valeur, nord, sud, ouest, est, pas, discipline=10, categorie=0, parametre=3,
          reseau=(2026, 12, 29, 0), bits=16, decimales=3, maximum_jusqua=None):
    """Message GRIB2 sur une grille reguliere, du nord au sud. valeur(lat,
    lon) renvoie un nombre, ou None sur les terres (masque). maximum_jusqua =
    (annee, mois, jour, heure) : maximum d'une periode, comme l'indice UV."""
    ni, nj = round((est - ouest) / pas) + 1, round((nord - sud) / pas) + 1
    champ = [valeur(nord - j * pas, ouest + i * pas) for j in range(nj) for i in range(ni)]
    presents = [v for v in champ if v is not None]
    reference = float(min(presents)) if presents else 0.0
    codes = [round((v - reference) * 10 ** decimales) for v in presents] or [0]
    masque = bytearray((len(champ) + 7) // 8)
    for k, v in enumerate(champ):
        if v is not None:
            masque[k >> 3] |= 0x80 >> (k & 7)

    def section(numero, corps):
        return struct.pack(">IB", len(corps) + 5, numero) + corps
    s1 = section(1, struct.pack(">HHBBBHBBBBBBB", 85, 0, 4, 0, 1, reseau[0], *reseau[1:4], 0, 0, 0, 1))
    s3 = section(3, struct.pack(">BIBBH", 0, ni * nj, 0, 0, 0) + bytes(16) + struct.pack(">II", ni, nj)
                 + bytes(8) + _signe(round(nord * 1e6), 4) + _signe(round(ouest * 1e6), 4) + bytes([48])
                 + _signe(round(sud * 1e6), 4) + _signe(round(est * 1e6), 4)
                 + struct.pack(">IIB", round(pas * 1e6), round(pas * 1e6), 0))
    s4 = section(4, struct.pack(">HHBB", 0, 8 if maximum_jusqua else 0, categorie, parametre) + bytes(23) + (
        struct.pack(">HBBBBB", *maximum_jusqua, 0, 0) + bytes([1, 0, 0, 0, 0, 2]) + bytes(11) if maximum_jusqua else b""))
    s5 = section(5, struct.pack(">IHf", len(codes), 42, reference * 10 ** decimales) + _signe(0, 2) + _signe(decimales, 2)
                 + struct.pack(">BBBBH", bits, 0, 8 | 4 | 2, 32, 128))
    s6 = section(6, b"\x00" + bytes(masque))
    s7 = section(7, ccsds(codes, bits))
    corps = s1 + s3 + s4 + s5 + s6 + s7 + b"7777"
    return b"GRIB\x00\x00" + bytes([discipline, 2]) + struct.pack(">Q", len(corps) + 16) + corps


def geotiff(valeur, sud, nord, ouest, est, pas=0.05, unite="m/s"):
    """GeoTIFF d'une bande de flottants, comme ceux du service WCS de
    Meteo-France ; valeur(latitude, longitude) dans l'unite indiquee."""
    largeur, hauteur = round((est - ouest) / pas) + 1, round((nord - sud) / pas) + 1
    donnees = b"".join(struct.pack("<f", valeur(nord - j * pas, ouest + i * pas))
                       for j in range(hauteur) for i in range(largeur))
    texte = ('<GDALMetadata><Item name="GRIB_UNIT" sample="0">[%s]</Item></GDALMetadata>' % unite).encode()
    plus, champs = b"", []
    place = 8 + 2 + 12 * 13 + 4

    def ajouter(etiquette, genre, valeurs, lettre):
        nonlocal plus
        brut = struct.pack("<%d%s" % (len(valeurs), lettre), *valeurs)
        if len(brut) > 4:
            decalage, plus = place + len(plus), plus + brut
            brut = struct.pack("<I", decalage)
        champs.append(struct.pack("<HHI", etiquette, genre, len(valeurs)) + brut.ljust(4, b"\0"))
    ajouter(256, 3, [largeur], "H")
    ajouter(257, 3, [hauteur], "H")
    ajouter(258, 3, [32], "H")
    ajouter(259, 3, [1], "H")
    ajouter(262, 3, [1], "H")
    rang_donnees = len(champs)
    ajouter(273, 4, [0], "I")
    ajouter(277, 3, [1], "H")
    ajouter(278, 3, [hauteur], "H")
    ajouter(279, 4, [len(donnees)], "I")
    ajouter(339, 3, [3], "H")
    ajouter(33550, 12, [pas, pas, 0.0], "d")
    ajouter(33922, 12, [0.0, 0.0, 0.0, ouest - pas / 2, nord + pas / 2, 0.0], "d")
    ajouter(34735, 3, [1, 1, 0, 1, 1025, 0, 1, 1], "H")
    plus += texte
    champs[rang_donnees] = struct.pack("<HHII", 273, 4, 1, place + len(plus))
    return (b"II*\0" + struct.pack("<I", 8) + struct.pack("<H", len(champs)) + b"".join(champs)
            + struct.pack("<I", 0) + plus + donnees)
