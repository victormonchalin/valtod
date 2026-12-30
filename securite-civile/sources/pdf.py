# -*- coding: utf-8 -*-
"""Texte d'un petit fichier PDF, sans bibliotheque. Limite aux bulletins de
suivi de vigilance que Meteo-France publie pour les Antilles et la Guyane
(PDF 1.4 ecrit par LibreOffice ou Ghostscript) : objets non regroupes, flux
compresses « Flate », polices simples d'un octet par lettre.

    lignes(octets) -> ["Situation actuelle", "Une depression...", ...]"""
import re
import zlib

# Lettres designees par leur nom dans les tables « Differences » d'une police.
GLYPHES = {
    "space": " ", "exclam": "!", "quotedbl": '"', "numbersign": "#", "dollar": "$", "percent": "%", "ampersand": "&",
    "quotesingle": "'", "quoteright": "’", "quoteleft": "‘", "parenleft": "(", "parenright": ")", "asterisk": "*",
    "plus": "+", "comma": ",", "hyphen": "-", "sfthyphen": "-", "minus": "−", "period": ".", "slash": "/", "colon": ":",
    "semicolon": ";", "less": "<", "equal": "=", "greater": ">", "question": "?", "at": "@", "underscore": "_",
    "degree": "°", "endash": "–", "emdash": "—", "bullet": "•", "ellipsis": "…", "guillemotleft": "«",
    "guillemotright": "»", "quotedblleft": "“", "quotedblright": "”", "Euro": "€", "nbspace": "\u00a0",
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
    "nine": "9", "agrave": "à", "aacute": "á", "acircumflex": "â", "adieresis": "ä", "ccedilla": "ç", "egrave": "è",
    "eacute": "é", "ecircumflex": "ê", "edieresis": "ë", "igrave": "ì", "icircumflex": "î", "idieresis": "ï",
    "ocircumflex": "ô", "odieresis": "ö", "ograve": "ò", "ugrave": "ù", "ucircumflex": "û", "udieresis": "ü",
    "oe": "œ", "ae": "æ", "Agrave": "À", "Acircumflex": "Â", "Ccedilla": "Ç", "Egrave": "È", "Eacute": "É",
    "Ecircumflex": "Ê", "Icircumflex": "Î", "Ocircumflex": "Ô", "Ugrave": "Ù", "Ucircumflex": "Û", "OE": "Œ",
    "ntilde": "ñ", "fi": "fi", "fl": "fl", "mu": "µ", "twosuperior": "²", "threesuperior": "³"}
JETON = re.compile(rb"\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\)|<[0-9A-Fa-f\s]*>|\[|\]|/[^\s/\[\]()<>]+|"
                   rb"[-+]?\d*\.?\d+|[A-Za-z'\"*]+", re.S)
ECHAPPES = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}


class Illisible(Exception):
    pass


def _objets(octets):
    return {int(m.group(1)): m.group(2) for m in re.finditer(rb"(?<!\d)(\d+)\s+0\s+obj\b(.*?)\bendobj", octets, re.S)}


def _flux(objet):
    """Contenu decompresse du flux d'un objet, ou b""."""
    m = re.search(rb"stream\r?\n", objet)
    if not m:
        return b""
    brut = objet[m.end():]
    if b"FlateDecode" not in objet[:m.start()]:
        return brut
    try:
        return zlib.decompressobj().decompress(brut)
    except zlib.error:
        return b""


def _entree(objets, contenu, cle):
    """Valeur d'une cle de dictionnaire : contenu entre << >>, ou objet designe."""
    m = re.search(rb"/" + cle + rb"\b\s*(?:(\d+)\s+0\s+R|<<)", contenu)
    if not m:
        return b""
    if m.group(1):
        return objets.get(int(m.group(1)), b"")
    profondeur, i = 1, m.end()
    while i < len(contenu) and profondeur:
        deux = contenu[i:i + 2]
        profondeur += (deux == b"<<") - (deux == b">>")
        i += 2 if deux in (b"<<", b">>") else 1
    return contenu[m.end():i]


def _alphabet(objets, police):
    """{octet: lettre} d'une police."""
    table = {i: bytes([i]).decode("cp1252", "replace") for i in range(32, 256)}
    differences = re.search(rb"/Differences\s*\[(.*?)\]", _entree(objets, police, b"Encoding"), re.S)
    if differences:
        rang = 0
        for jeton in re.findall(rb"/[^\s/\]]+|\d+", differences.group(1)):
            if jeton[:1] == b"/":
                nom = jeton[1:].decode("latin-1")
                table[rang] = GLYPHES.get(nom, nom if len(nom) == 1 else "")
                rang += 1
            else:
                rang = int(jeton)
    unicode_ = _flux(_entree(objets, police, b"ToUnicode"))

    def lettres(hexa):
        return bytes.fromhex(hexa.decode()).decode("utf-16-be", "replace")
    for bloc in re.findall(rb"beginbfchar(.*?)endbfchar", unicode_, re.S):
        for a, b in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", bloc):
            table[int(a, 16)] = lettres(b)
    for bloc in re.findall(rb"beginbfrange(.*?)endbfrange", unicode_, re.S):
        for a, b, c in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", bloc):
            for i in range(int(a, 16), min(int(b, 16), 255) + 1):
                table[i] = chr(int(c, 16) + i - int(a, 16))
    return table


def _chaine(jeton):
    if jeton[:1] == b"<":
        hexa = re.sub(rb"\s", b"", jeton[1:-1])
        return bytes.fromhex((hexa + b"0" * (len(hexa) % 2)).decode())

    def echappe(m):
        x = m.group(1)
        if x[:1].isdigit():
            return bytes([int(x, 8) & 255])
        return ECHAPPES.get(x, b"" if x == b"\n" else x)
    return re.sub(rb"\\([0-7]{1,3}|.)", echappe, jeton[1:-1], flags=re.S)


def _morceaux(contenu, alphabets):
    """[(y, texte)] dans l'ordre du flux."""
    pile, tableau, police, y, interligne, sortie = [], None, {}, 0.0, 0.0, []

    def ecrire(chaine):
        sortie.append((y, "".join(police.get(o, "") for o in chaine)))
    for m in JETON.finditer(contenu):
        j = m.group(0)
        if j == b"[":
            tableau = []
        elif j == b"]":
            pile, tableau = [tableau], None
        elif j[:1] in b"(<":
            (tableau if tableau is not None else pile).append(_chaine(j))
        elif j[:1] == b"/":
            pile.append(j[1:])
        elif re.match(rb"[-+.\d]", j):
            (tableau if tableau is not None else pile).append(float(j))
        else:
            try:
                if j == b"Tf":
                    police = alphabets.get(pile[-2], {})
                elif j in (b"Td", b"TD"):
                    y += pile[-1]
                    interligne = -pile[-1] if j == b"TD" else interligne
                elif j == b"TL":
                    interligne = pile[-1]
                elif j == b"Tm":
                    y = pile[-1]
                elif j == b"T*":
                    y -= interligne
                elif j == b"BT":
                    y = 0.0
                elif j == b"Tj":
                    ecrire(pile[-1])
                elif j == b"'":
                    y -= interligne
                    ecrire(pile[-1])
                elif j == b"TJ":
                    for x in pile[-1]:
                        if isinstance(x, bytes):
                            ecrire(x)
                        elif x < -250:
                            sortie.append((y, " "))
            except (IndexError, TypeError):
                pass
            pile = []
    return sortie


def lignes(octets):
    """Lignes de texte du document, dans l'ordre de lecture."""
    objets = _objets(octets)
    if octets[:5] != b"%PDF-" or not objets:
        raise Illisible("ce n'est pas un PDF lisible")
    sommaire = next((o for o in objets.values() if re.search(rb"/Type\s*/Pages\b", o)), b"")
    pages = [int(n) for n in re.findall(rb"(\d+)\s+0\s+R", (re.search(rb"/Kids\s*\[(.*?)\]", sommaire, re.S)
                                                          or [b"", b""])[1])]
    resultat = []
    for numero in pages:
        page = objets.get(numero, b"")
        ressources = _entree(objets, page, b"Resources") or _entree(objets, sommaire, b"Resources")
        alphabets = {nom: _alphabet(objets, objets.get(int(n), b"")) for nom, n in
                     re.findall(rb"/([^\s/]+)\s+(\d+)\s+0\s+R", _entree(objets, ressources, b"Font"))}
        contenus = re.search(rb"/Contents\s*(?:\[(.*?)\]|(\d+)\s+0\s+R)", page, re.S)
        if not contenus:
            continue
        numeros = re.findall(rb"(\d+)\s+0\s+R", contenus.group(1)) if contenus.group(1) else [contenus.group(2)]
        contenu = b"\n".join(_flux(objets.get(int(n), b"")) for n in numeros)
        derniere, texte = None, ""
        for y, morceau in _morceaux(contenu, alphabets):
            if derniere is not None and abs(y - derniere) > 2:
                resultat.append(texte)
                texte = ""
            texte, derniere = texte + morceau, y
        resultat.append(texte)
    # Le trait d'union « conditionnel » de LibreOffice est un vrai trait d'union.
    propres = [re.sub(r"\s+", " ", t.replace("\u00ad", "-")).strip() for t in resultat]
    if not any(propres):
        raise Illisible("aucun texte dans le PDF")
    return [t for t in propres if t]
