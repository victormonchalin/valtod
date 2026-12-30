# -*- coding: utf-8 -*-
"""Images des bulletins Valtod : bandeau Crépuscule, tuiles de prix, tuiles de vigilance.
Même calcul que fluide.js (en-tête du site) et fond.c (vidéo) : crête, couleurs OKLab, grain 0,065, ampleur 1,2.
Dépendances : numpy et Pillow seulement."""
import io, os
try:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
except ImportError:                                       # les images déjà prêtes suffisent alors
    np = None

ICI = os.path.dirname(os.path.abspath(__file__))
POLICES = os.path.join(ICI, "polices")
LOGO = os.path.join(ICI, "valtod-blanc.png")
ECH = 2                                                   # images dessinées au double, pour les écrans fins
CASSE, PALE, MARINE, NUIT = "#F7F4EF", "#B9C9F0", "#0A1B4D", "#02081C"
# Crépuscule, valeurs arrêtées le 23/12/2026
CREPUSCULE = [(-1.3, "#02081C"), (-.44, "#081540"), (-.19, "#0B37B5"), (-.05, "#87A5E8"), (0, "#F6F2ED"), (.028, "#F2A8A2"),
              (.088, "#DB0E1D"), (.235, "#5B030F"), (1, "#35020A")]
BLEUS = CREPUSCULE[:5]


# ---------------------------------------------------------------- couleurs
def _lab(h):
    c = np.array([int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]); c = np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)
    l = np.cbrt(np.array([[.4122214708, .5363325363, .0514459929], [.2119034982, .6806995451, .1073969566], [.0883024619, .2817188376, .6299787005]]) @ c)
    return np.array([[.2104542553, .793617785, -.0040720468], [1.9779984951, -2.428592205, .4505937099], [.0259040371, .7827717662, -.808675766]]) @ l


def _rvb(L):
    l = (np.array([[1, .3963377774, .2158037573], [1, -.1055613458, -.0638541728], [1, -.0894841775, -1.291485548]]) @ L) ** 3
    c = np.clip(np.array([[4.0767416621, -3.3077115913, .2309699292], [-1.2684380046, 2.6097574011, -.3413193965], [-.0041960863, -.7034186147, 1.707614701]]) @ l, 0, 1)
    return 255 * np.where(c <= .0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - .055)


_rampes = {}


def rampe(bandes):
    cle = tuple(bandes)
    if cle in _rampes: return _rampes[cle]
    N = 1024; pas = 3.2 / (N - 1); x = np.arange(N) * pas - 1.6; xs = [b[0] for b in bandes]; L = np.array([_lab(b[1]) for b in bandes])
    brut = np.stack([np.interp(x, xs, L[:, k]) for k in range(3)], 1); out = np.zeros((N, 3))
    for i in range(N):                                   # lissage croissant loin de la crête : aucune ligne visible
        d = x[i]; a = abs(d); lis = (.012 + (.38 if d < 0 else .24) * a * a / (a + .06)) / pas; R = int(np.ceil(3 * lis)); k = np.arange(-R, R + 1)
        g = np.exp(-k * k / (2 * lis * lis)); out[i] = _rvb((brut[np.clip(i + k, 0, N - 1)] * g[:, None]).sum(0) / g.sum())
    _rampes[cle] = out
    return out


# ---------------------------------------------------------------- champ : distance à la crête
def crete(y): return 1.74 - .30 * np.exp(-((y - .23) / .19) ** 2) - .86 / (1 + np.exp(-(y - .88) / .115))


def _brasser(X, Y, t, force):
    for k in (1, 2, 3):
        X, Y = (X + force * .060 / k * np.sin(k * 2.1 * Y + t * .31 * k + k * 1.7), Y + force * .045 / k * np.sin(k * 1.7 * X - t * .27 * k + k * 2.3))
    return X, Y


def champ(w, h, pts, cote, t=0., force=0., abri=0.):
    """pts : ligne de crête (x de 0 à 2, y de 0 à 1) ; cote(X, Y) > 0 du côté rouge."""
    X, Y = np.meshgrid((np.arange(w) + .5) / w * 2, (np.arange(h) + .5) / h); cx, cy = X, Y
    X, Y = _brasser(X, Y, t, force)
    m = .5 * (pts[1:] + pts[:-1]); l = np.hypot(*(pts[1:] - pts[:-1]).T)
    s = np.zeros_like(X)
    for (mx, my), lg in zip(m, l): s += lg * np.exp(-19. * np.hypot(X - mx, Y - my))
    v = -np.log(s * 9.5 + 1e-30) / 19.; c = cote(X, Y)
    d = .5 * (v + np.sqrt(v * v + .0006)) * c / np.sqrt(c * c + .0012)
    if abri: d -= abri * np.exp(-(((cx - .42) / 1.02) ** 2 + ((cy - .40) / .62) ** 2) ** 1.35)
    return d


def colorer(d, W, H, bandes=CREPUSCULE, grain=.065, graine=7, fondu=None):
    """Champ (petit) -> image pleine taille, avec le grain. Le grain mêle un pas fin et un pas double,
    pour rester visible aussi bien sur un écran fin que sur un écran ordinaire."""
    D = np.asarray(Image.fromarray(d.astype(np.float32), "F").resize((W, H), Image.BICUBIC)); r = rampe(bandes)
    q = np.clip((D + 1.6) / 3.2 * 1023, 0, 1023); im = np.stack([np.interp(q, np.arange(1024), r[:, k]) for k in range(3)], 2)
    return Image.fromarray(np.clip(im + (0 if not grain else _grain(H, W, grain, graine, fondu)[..., None]) + .5, 0, 255).astype(np.uint8))


def _grain(H, W, grain=.065, graine=7, fondu=None):
    a = np.random.default_rng(graine); tri = lambda n, m: a.random((n, m)) + a.random((n, m)) - 1
    fin, gros = tri(H, W), np.kron(tri(H // 2 + 1, W // 2 + 1), np.ones((2, 2)))[:H, :W]
    g = (.80 * fin + .60 * gros) * grain * 255
    return g if fondu is None else g * fondu


def grainer(im, graine, fondu=None):
    a = np.asarray(im).astype(np.float32); return Image.fromarray(np.clip(a + _grain(a.shape[0], a.shape[1], graine=graine, fondu=fondu)[..., None] + .5, 0, 255).astype(np.uint8))


# ---------------------------------------------------------------- texte et logo
def police(taille, graisse): return ImageFont.truetype("%s/Outfit-%d.ttf" % (POLICES, graisse), int(round(taille * ECH)))


def ecrire(im, xy, texte, taille, graisse=400, couleur=CASSE, ancre="ls", approche=0., mots=0.):
    """Texte en Outfit, coordonnées en pixels du courriel. approche : en millièmes de cadratin ; mots : pixels ajoutés à chaque espace."""
    d = ImageDraw.Draw(im); f = police(taille, graisse); x, y = xy[0] * ECH, xy[1] * ECH
    if mots:
        x0 = xy[0]; esp = d.textlength(" ", font=f) / ECH + mots; larg = [d.textlength(m, font=f) / ECH for m in texte.split(" ")]
        if ancre[0] == "r": x0 -= sum(larg) + esp * (len(larg) - 1)
        for m, l in zip(texte.split(" "), larg): d.text((x0 * ECH, y), m, font=f, fill=couleur, anchor="ls"); x0 += l + esp
        return sum(larg) + esp * (len(larg) - 1)
    if not approche:
        d.text((x, y), texte, font=f, fill=couleur, anchor=ancre); return d.textlength(texte, font=f) / ECH
    pas = approche * taille * ECH / 1000; L = d.textlength(texte, font=f) + pas * (len(texte) - 1)
    if ancre[0] == "r": x -= L
    if ancre[0] == "m": x -= L / 2
    for i, c in enumerate(texte):
        d.text((x + d.textlength(texte[:i + 1], font=f) - d.textlength(c, font=f) + pas * i, y), c, font=f, fill=couleur, anchor="l" + ancre[1])
    return L / ECH


def poser_logo(im, x, y, largeur):
    logo = Image.open(LOGO).convert("RGBA"); bb = logo.getbbox(); logo = logo.crop(bb); h = largeur * logo.height / logo.width
    logo = logo.resize((int(largeur * ECH), int(round(h * ECH))), Image.LANCZOS); im.paste(logo, (int(x * ECH), int(y * ECH)), logo); return h


def octets(im, qualite=80):
    f = io.BytesIO(); im.convert("RGB").save(f, "JPEG", quality=qualite, optimize=True, progressive=True, subsampling=2); return f.getvalue()


# ---------------------------------------------------------------- fonds
def fond_bandeau(L, H, t=6., decal=.06, force=1.2):
    y = -.6 + np.arange(65) * .034; pts = np.stack([crete(y) + decal, y], 1)
    d = champ(L // 2, H // 2, pts, lambda X, Y: X - crete(Y) - decal, t, force, .02)
    return colorer(d, L * ECH, H * ECH)


def bandeau(titre, territoire, L=680, H=200):
    im = fond_bandeau(L, H, 0.)
    poser_logo(im, 30, 30, 96)
    ecrire(im, (29, 121), titre, 36, 600, approche=-14)
    ecrire(im, (29, 163), territoire, 36, 400, PALE, approche=-14)
    return im


# ---------------------------------------------------------------- tuiles
BANDE = "#050F33"                                         # couleur de la bande « En un coup d’œil », juste au-dessus


def _raccord(im, hauteur=120):
    """Le haut de la tuile part exactement de la couleur de la bande et rejoint peu à peu le dégradé :
    départ très lent, pour qu'aucune ligne n'apparaisse."""
    a = np.asarray(im).astype(np.float32); n = min(hauteur * ECH, a.shape[0]); k = np.ones(a.shape[0]); t = np.arange(n) / n; k[:n] = t ** 3 * (t * (6 * t - 15) + 10); k[:n] = k[:n] ** .8
    c = np.array([int(BANDE[i:i + 2], 16) for i in (1, 3, 5)], np.float32); return Image.fromarray((c + (a - c) * k[:, None, None] + .5).clip(0, 255).astype(np.uint8))


def bande(texte="", L=340, H=54, graine=21):
    """Une moitié de la bande posée sur les tuiles : même bleu nuit, même grain. Le titre est dans la moitié gauche."""
    im = grainer(Image.new("RGB", (L * ECH, H * ECH), BANDE), graine)
    if texte: ecrire(im, (29, 45), texte, 30, 600, "#FFFFFF")
    return im


def _lisse(xs, ys, x):
    """Interpolation cubique monotone (Fritsch-Carlson) : courbe douce, sans dépassement des valeurs réelles."""
    xs, ys = np.asarray(xs, float), np.asarray(ys, float); h = np.diff(xs); p = np.diff(ys) / h; m = np.empty_like(ys); m[0], m[-1] = p[0], p[-1]
    m[1:-1] = np.where(p[:-1] * p[1:] <= 0, 0, 2 / (1 / np.where(p[:-1] == 0, 1, p[:-1]) + 1 / np.where(p[1:] == 0, 1, p[1:])))
    k = np.clip(np.searchsorted(xs, x) - 1, 0, len(xs) - 2); t = (x - xs[k]) / h[k]
    return ((2 * t ** 3 - 3 * t ** 2 + 1) * ys[k] + (t ** 3 - 2 * t ** 2 + t) * h[k] * m[k] + (-2 * t ** 3 + 3 * t ** 2) * ys[k + 1] + (t ** 3 - t ** 2) * h[k] * m[k + 1])


def _tracer(im, points, epaisseur, couleur):
    """Trait lissé : dessiné quatre fois trop grand sur un masque, puis réduit."""
    Z = 4; m = Image.new("L", (im.width * Z, im.height * Z), 0); d = ImageDraw.Draw(m); P = [(x * ECH * Z, y * ECH * Z) for x, y in points]; e = int(epaisseur * ECH * Z)
    d.line(P, fill=255, width=e, joint="curve"); r = e / 2
    for x, y in (P[0], P[-1]): d.ellipse((x - r, y - r, x + r, y + r), fill=255)
    im.paste(Image.new("RGB", im.size, couleur), (0, 0), m.resize(im.size, Image.LANCZOS))


def _point(im, x, y, r, fond, bord, e):
    Z = 4; R = int((r + e) * ECH) + 2; m = Image.new("RGBA", (2 * R * Z, 2 * R * Z), (0, 0, 0, 0)); d = ImageDraw.Draw(m); c = R * Z
    for rr, cl in ((r + e, bord), (r, fond)): q = rr * ECH * Z; d.ellipse((c - q, c - q, c + q, c + q), fill=cl)
    m = m.resize((2 * R, 2 * R), Image.LANCZOS); im.paste(m, (int(round(x * ECH)) - R, int(round(y * ECH)) - R), m)


def _filet(im):
    """Trait clair entre les deux tuiles, sur la partie basse seulement."""
    a = np.asarray(im).astype(np.float32).copy(); k = np.clip(np.linspace(-.35, 1.2, a.shape[0]), 0, 1)[:, None]; c = np.array([201, 210, 230], np.float32)
    a[:, -ECH:] = a[:, -ECH:] * (1 - k)[:, None] + c * k[:, None]; return Image.fromarray(a.clip(0, 255).astype(np.uint8))


def tuile_prix(nom, prix, evolutions, serie, amplitude, debut, L=340, H=300, filet=False, graine=11):
    """serie : prix des 31 derniers jours, dans l'ordre (None si absent) ; amplitude : écart, en euros, que
    représente la hauteur de la zone de courbe (la même pour toutes les tuiles du bulletin).
    Textes assez gros pour rester lisibles sur téléphone, où la tuile est réduite à la moitié de l'écran."""
    haut, bas = 205., 250.
    connus = [(i, v) for i, v in enumerate(serie) if v is not None]
    if len(connus) == 1: connus = [(len(serie) - 2, connus[0][1]), (len(serie) - 1, connus[0][1])]       # premier jour : pas encore de courbe
    mini, maxi = min(v for _, v in connus), max(v for _, v in connus)
    milieu = (mini + maxi) / 2; ech = (bas - haut) / amplitude; Y = lambda v: (haut + bas) / 2 - (v - milieu) * ech
    X = lambda i: 30 + i * (L - 60.) / (len(serie) - 1)
    x = np.linspace(X(connus[0][0]), X(connus[-1][0]), 160); y = _lisse([X(i) for i, _ in connus], [Y(v) for _, v in connus], x)
    # crête : la courbe un peu adoucie, prolongée hors de la tuile
    g = np.exp(-np.linspace(-2, 2, 25) ** 2); yl = np.convolve(np.pad(y, 12, "edge"), g / g.sum(), "valid")
    pas = np.arange(4, 200, 4.)
    px = np.concatenate([x[0] - pas[::-1], x, x[-1] + pas]); py = np.concatenate([np.full(len(pas), yl[0]), yl, np.full(len(pas), yl[-1])])
    pts = np.stack([px / L * 2, py / H], 1)
    d = champ(L, H, pts, lambda A, B: B - np.interp(A, pts[:, 0], pts[:, 1]))
    grand = np.asarray(Image.fromarray(d.astype(np.float32), "F").resize((L * ECH, H * ECH), Image.BICUBIC)); calme = 1 - .8 * np.clip((grand + .05) / .08, 0, 1)      # grain presque éteint sur le blanc
    im = _raccord(colorer(d, L * ECH, H * ECH, BLEUS[:4] + [(0, "#F3F6FD"), (.05, "#FFFFFF"), (1, "#FFFFFF")], grain=0))
    im = grainer(im, graine, calme)                       # le grain court jusqu'en haut : même matière que la bande
    ecrire(im, (29, 40), nom, 24, 600, approche=-8)
    l = ecrire(im, (27, 99), prix, 60, 600, approche=-22)
    ecrire(im, (27 + l + 8, 99), "€ le litre", 21, 400, PALE)
    for k, (fort, suite) in enumerate(evolutions):       # une évolution par ligne
        u = 30 + ecrire(im, (30, 134 + 27 * k), fort, 21, 600, mots=.8) + 6; ecrire(im, (u, 134 + 27 * k), suite, 21, 400, "#E3EAFB", mots=1.4)
    _tracer(im, list(zip(x, y)), 2.2, MARINE); _point(im, x[-1], y[-1], 5., CASSE, MARINE, 2.2)
    ecrire(im, (30, 285), debut, 18, 400, "#000000", mots=1.); ecrire(im, (L - 26, 285), "aujourd’hui", 18, 400, "#000000", "rs")
    return _filet(im) if filet else im


# Les niveaux : bleus du Crépuscule d'un côté de la crête, couleur du niveau de l'autre. Violet et gris : vigilance cyclone aux Antilles.
NIVEAUX = [
    [(0, "#F6F2ED"), (.028, "#C4E8CA"), (.088, "#4DB866"), (.235, "#35A552"), (1, "#23883F")],
    [(0, "#FBF6E6"), (.028, "#FFF3B8"), (.088, "#FFE05A"), (.235, "#FFD53A"), (1, "#F2C21A")],
    [(0, "#F8F1E8"), (.028, "#FFE2C0"), (.088, "#FFB368"), (.235, "#FFA24A"), (1, "#F28C2E")],
    [(0, "#F6F2ED"), (.028, "#F2A8A2"), (.088, "#DB0E1D"), (.235, "#B80C1A"), (1, "#7A0612")],
    [(0, "#F4EEF8"), (.028, "#DDBFEE"), (.088, "#9A4BC7"), (.235, "#7E30AE"), (1, "#561C7C")],
    [(0, "#F2F3F5"), (.028, "#D5D9DF"), (.088, "#A3ABB7"), (.235, "#8B94A2"), (1, "#6A7380")]]
MOTS = ["Vert", "Jaune", "Orange", "Rouge", "Violet", "Gris"]
MONTEES = [.56, .64, .71, .78, .78, .71]
STYLES = ("colline", "horizon", "bandeau", "soleil", "lueur")


def tuile_vigilance(quand, niveau, L=340, H=None, style="horizon", filet=False, graine=11):
    """niveau : 0 vert, 1 jaune, 2 orange, 3 rouge, 4 violet, 5 gris, None si la carte n'a pas été reçue (pas de couleur)."""
    H = H or {"horizon": 200, "colline": 176}.get(style, 164); n = 0 if niveau is None else niveau; bandes = BLEUS[:4] + (NIVEAUX[n] if niveau is not None else [(0, "#C9D2E6"), (.1, "#AEB9D2"), (1, "#8E9BB8")])
    if style in ("colline", "horizon"):
        xs = np.linspace(-.6, 2.8, 140)
        ys = (1.10 - MONTEES[n] * np.exp(-((xs - 1.87) / (.47 + .045 * n)) ** 2) - .07 * np.exp(-((xs - .1) / .7) ** 2) if style == "colline"
              else .815 - .012 * min(n, 3) + .022 * np.sin(xs * 2.6 + .4))                                 # horizon : une ligne calme sur toute la largeur
        pts = np.stack([xs, ys], 1); d = champ(L, H, pts, lambda A, B: B - np.interp(A, xs, ys))
    elif style == "bandeau":                                                                     # la courbe en S de l'en-tête
        y = -.6 + np.arange(65) * .034; g = .06 - .05 * n; pts = np.stack([crete(y) + g, y], 1); d = champ(L, H, pts, lambda X, Y: X - crete(Y) - g, 0., 1.2, .02)
    else:
        X, Y = np.meshgrid((np.arange(L) + .5) / L * 2, (np.arange(H) + .5) / H)
        if style == "soleil":                                                                    # un disque qui se lève et grandit
            ray = .27 + .035 * n; d = (ray - np.hypot((X - 1.66) * .97, Y - (.66 - .04 * n))) * .62
        else:                                                                                    # lueur : la couleur n'est que la crête, bleu des deux côtés
            c = 1.02 - (.50 + .05 * n) * np.exp(-((X - 1.75) / .62) ** 2); e = np.abs(Y - c) * (1.0 - .1 * n); d = -e
            teinte = NIVEAUX[n][2][1]; clair = NIVEAUX[n][1][1]
            bandes = [(-1.3, "#02081C"), (-.50, "#081540"), (-.27, "#0B37B5"), (-.11, teinte), (-.03, clair), (0, "#FFFFFF"), (1, "#FFFFFF")]
    im = grainer(_raccord(colorer(d, L * ECH, H * ECH, bandes, grain=0), {"horizon": 110}.get(style, 62)), graine)
    ecrire(im, (30, 34), quand, 17, 400, "#D5DFF8"); ecrire(im, (29, 66), "Vigilance météo", 24, 600, approche=-8, mots=0)
    ecrire(im, (28, 124), "n.d." if niveau is None else MOTS[niveau], 44, 600, approche=-18)
    return _filet(im) if filet else im


# Images qui ne changent jamais : dessinées une fois, gardées dans images-fixes/.
#   python -m habillage.images carburants 42 Loire
#   python -m habillage.images securite 63 Puy-de-Dôme
def preparer(bulletin, numero, nom):
    d = os.path.join(ICI, "images-fixes"); os.makedirs(d, exist_ok=True)
    a_faire = {"coup-oeil": lambda: bande("En un coup d’œil"), "coup-oeil-suite": lambda: bande(graine=22),
               "bandeau-%s-%s" % (bulletin, numero): lambda: bandeau("Bulletin " + {"carburants": "carburants", "securite": "sécurité civile"}[bulletin], nom)}
    if bulletin == "securite":
        for k, cle, quand, niveaux in ((0, "aujourdhui", "Aujourd’hui", 4), (1, "demain", "Demain", 4), (0, "terre", "À terre", 6), (1, "littoral", "Littoral", 6)):
            for n in [*range(niveaux), None]: a_faire["vigilance-%s-%s" % (cle, "nd" if n is None else n)] = lambda quand=quand, n=n, k=k: tuile_vigilance(quand, n, filet=not k, graine=11 + k)
    faites = []
    for cle, dessin in a_faire.items():
        chemin = os.path.join(d, cle + ".jpg")
        if os.path.isfile(chemin) and not cle.startswith("bandeau-"): continue          # image commune, déjà dessinée
        with open(chemin, "wb") as f: f.write(octets(dessin()))
        faites.append(cle)
    return sorted(faites)


if __name__ == "__main__":
    import sys
    print("\n".join(preparer(*sys.argv[1:4])))
