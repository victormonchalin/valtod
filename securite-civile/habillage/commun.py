# -*- coding: utf-8 -*-
"""Habillage commun des bulletins Valtod : en-tête, tuiles, titres, tableaux, pied. Même code pour les deux bulletins.
HTML de courriel : tableaux et styles en ligne. Contrôlé dans Chrome, Firefox et WebKit ; à confirmer par un envoi réel
(Thunderbird, Gmail, Mail). Des repères « mso » sont prévus pour Outlook, non testé."""
import base64, hashlib, os

FIXES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "images-fixes")
F = "V,Arial"                                    # V : Outfit embarquée (nom court : écrit des centaines de fois dans la page)
FN = "VN,V,Arial"                           # colonnes de chiffres
MARINE, GRIS, FILET, TEINTE, FOND = "#0A1B4D", "#59627F", "#DCE1EC", "#ECF0F8", "#E6EAF2"
HAUSSE, BAISSE, BLEU, PALE, SOMBRE = "#E2001A", "#00873C", "#1B47A8", "#B9C9F0", "#081540"
BANDE = "#050F33"                                                          # haut des tuiles et bandes de titre
L, M, COL, ECART = 680, 30, 298, 24                                        # largeur, marge, demi-colonne, intervalle
NB = "\u00a0"
NOMS = ["vert", "jaune", "orange", "rouge", "violet", "gris"]           # violet et gris : vigilance cyclone aux Antilles


def ech(t): return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
def maj(t): return t[:1].upper() + t[1:]
def uni(html): return html.replace("SP95-E10", '<span style="white-space:nowrap;">SP95-E10</span>')      # jamais coupé en fin de ligne


def police(taille, interligne, graisse=400, couleur=MARINE, chiffres=False):
    return "font:%d %spx/%spx %s;color:%s;" % (graisse, taille, interligne, FN if chiffres else F, couleur)


def table(contenu, attributs="", style=""):
    return ('<table role="presentation" width="100%%" cellpadding="0" cellspacing="0" border="0"%s%s>%s</table>'
            % (" " + attributs if attributs else "", ' style="%s"' % style if style else "", contenu))


def rangee(contenu, haut=0, bas=0):
    """Une bande pleine largeur du bulletin, avec les marges communes."""
    return '<tr><td class="m" style="padding:%dpx %dpx %dpx;">%s</td></tr>\n' % (haut, M, bas, contenu)


def gris(texte, taille=15): return '<span style="font-size:%spx;font-weight:400;color:%s;">%s</span>' % (taille, GRIS, texte)


# ---------------------------------------------------------------- évolutions : rouge en hausse, vert en baisse
def triangle(sens):
    if not sens: return ""
    return '<span class="tr" style="font:400 14px/14px %s;color:%s;">%s</span>%s' % ((F, HAUSSE, "▲", NB) if sens > 0 else (F, BAISSE, "▼", NB))


def tendance(sens=0):
    """Repère posé APRÈS un niveau (2,1 % ▲). Largeur fixe : les chiffres restent alignés, avec ou sans triangle.
    Règle commune : triangle avant un chiffre coloré = variation ; triangle après un chiffre marine = niveau et sa tendance."""
    return '<span class="p tr" style="display:inline-block;width:17px;text-align:right;font:400 14px/14px %s;color:%s;">%s</span>' % (F, HAUSSE if (sens or 0) > 0 else BAISSE, "▲" if (sens or 0) > 0 else "▼" if sens else NB)


def evolution(sens, texte=""):
    if sens is None: return '<span style="color:%s;">n.d.</span>' % GRIS
    if not sens: return '<span style="font-family:%s;color:%s;">stable</span>' % (F, GRIS)
    return '%s<span style="color:%s;">%s</span>' % (triangle(sens), HAUSSE if sens > 0 else BAISSE, texte)


# ---------------------------------------------------------------- images
class Images:
    """envoi=False : images écrites dans la page (fichier autonome). envoi=True : pièces jointes « cid: ».
    Le nom de chaque image se termine par une empreinte de son contenu : Mail (iPhone) garde les images en mémoire par
    nom, et montrait sinon dans un bulletin le bandeau ou le carré d'un autre bulletin, ou d'un autre jour."""
    def __init__(s, envoi=False): s.envoi, s.pieces = envoi, {}

    def balise(s, nom, dessin, alt, largeur, fixe=None):
        """dessin : fonction qui dessine l'image. fixe : nom d'une image déjà prête dans images-fixes/ (rien à dessiner)."""
        chemin = os.path.join(FIXES, fixe + ".jpg") if fixe else ""
        if chemin and os.path.isfile(chemin):
            with open(chemin, "rb") as f: octets = f.read()
        else:
            from . import images
            octets = images.octets(dessin())
        nom = "%s-%s" % (nom, hashlib.sha256(octets).hexdigest()[:12]); s.pieces[nom] = octets
        src = "cid:%s@valtod.fr" % nom if s.envoi else "data:image/jpeg;base64," + base64.b64encode(s.pieces[nom]).decode()
        return ('<img src="%s" alt="%s" width="%d" style="display:block;width:100%%;max-width:%dpx;height:auto;border:0;background:%s;%s">'
                % (src, ech(alt), largeur, largeur, BANDE, police(18, 26, 600, "#FFFFFF")))


# ---------------------------------------------------------------- blocs communs
def ouverture(image_bandeau, date, heure):
    """Bandeau et ligne de date, identiques dans les deux bulletins."""
    return ('<tr><td bgcolor="%s" style="font-size:0;line-height:0;">%s</td></tr>\n' % (SOMBRE, image_bandeau)
            + rangee(table('<tr><td valign="baseline" style="%s">%s</td><td align="right" valign="baseline" style="%s">établi à %s</td></tr>' % (police(16, 22, 600), date, police(14, 22, 400, GRIS), heure)), 13, 13))


def deux(a, b, largeur=COL, ecart=ECART, classe="c"):
    """Deux blocs côte à côte ; ils passent l'un sous l'autre sur téléphone, même sans feuille de style."""
    bloc = '<div class="%s" style="display:inline-block;width:100%%;max-width:%dpx;vertical-align:top;%s">%s</div>'
    return ('<div style="font-size:0;line-height:0;text-align:left;"><!--[if mso]><table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr><td width="%d" valign="top"><![endif]-->' % largeur
            + bloc % (classe, largeur, "margin-right:%dpx;" % ecart, a) + '<!--[if mso]></td><td width="%d"></td><td width="%d" valign="top"><![endif]-->' % (ecart, largeur)
            + bloc % (classe + " s", largeur, "", b) + '<!--[if mso]></td></tr></table><![endif]--></div>')


def legende(html, fond=TEINTE, encre=MARINE, filet=False, haut=8, nue=False):
    """Bandeau de texte collé sous une tuile : l'information reste lisible même sans les images."""
    c = ('<td class="k" valign="top" bgcolor="%s" style="background:%s;%spadding:%dpx 6px %dpx %dpx;">%s</td>' % (fond, fond, police(15, 20, 400, encre) + ("border-right:1px solid #C9D2E6;" if filet else ""), haut, haut + 1, M, html))
    return c if nue else table("<tr>%s</tr>" % c)


def tuiles(a, b, img):
    """a et b : (image, cellule de légende). Toujours côte à côte, téléphone compris, légendes de même hauteur.
    La bande « En un coup d’œil » est une image, pour porter le même grain que les tuiles ; sur téléphone, son titre a la taille des titres de rubrique."""
    from . import images as I
    g = img.balise("coup-oeil", lambda: I.bande("En un coup d’œil"), "En un coup d’œil", 340, "coup-oeil"); d = img.balise("coup-oeil-suite", lambda: I.bande(graine=22), "", 340, "coup-oeil-suite")
    tete = deux(g, d, 340, 0, "t").replace('class="t s"', 'class="t"').replace("<div ", '<div class="tt" ', 1)
    corps = table('<tr><td width="50%%" valign="top" style="font-size:0;line-height:0;">%s</td><td width="50%%" valign="top" style="font-size:0;line-height:0;">%s</td></tr><tr>%s%s</tr>' % (a[0], b[0], a[1], b[1]), 'class="u"', "table-layout:fixed;")
    return '<tr><td bgcolor="%s" style="background:%s;">%s%s</td></tr>\n' % (BANDE, BANDE, tete, corps)


def sous_section(texte, precision):
    """Partie d'une rubrique : titre plus petit, filet gris."""
    return table('<tr><td style="%spadding-bottom:6px;border-bottom:1px solid #A9B4CC;">%s<div style="%s">%s</div></td></tr>' % (police(17, 22, 600), texte, police(14, 18, 400, GRIS), precision))


def titre(texte, droite="", dessous=False):
    """Titre de rubrique posé sur un filet marine ; précision à droite, ou dessous dans une demi-colonne."""
    filet = '<tr><td colspan="2" height="2" bgcolor="%s" style="background:%s;font-size:1px;line-height:2px;">&nbsp;</td></tr>' % (MARINE, MARINE)
    if dessous: return table('<tr><td colspan="2" style="%spadding-bottom:6px;">%s<div style="%s">%s</div></td></tr>%s' % (police(22, 27, 600), texte, police(14, 18, 400, GRIS), droite, filet))
    if not droite: return table('<tr><td colspan="2" style="%spadding-bottom:6px;">%s</td></tr>%s' % (police(22, 27, 600), texte, filet))
    return table('<tr><td class="d" valign="bottom" style="%spadding-bottom:6px;">%s</td><td class="d g" align="right" valign="bottom" style="%spadding:0 0 7px 12px;">%s</td></tr>%s'
                 % (police(22, 27, 600), texte, police(14, 18, 400, GRIS), droite, filet))


def note(html, haut=8): return '<div style="%spadding-top:%dpx;">%s</div>' % (police(13, 18, 400, GRIS), haut, html)
def texte(html, haut=9): return '<div style="%spadding-top:%dpx;">%s</div>' % (police(15, 21), haut, html)


def entete(cellules):
    """Ligne d'intitulés : [(texte, largeur, alignement, graisse, retrait à droite éventuel)]."""
    return "<tr>%s</tr>" % "".join('<td%s%s align="%s" valign="bottom" style="%spadding:6px %dpx 5px 0;border-bottom:1px solid %s;">%s</td>'
                                   % (' class="b r"' if r else ' class="b"', ' width="%s"' % (l - (r[0] if r else 0)) if l else "", a, police(16, 20, g, MARINE if g == 600 else GRIS, t[:1].isdigit()), r[0] if r else 0, FILET, t or "&nbsp;") for t, l, a, g, *r in cellules)


def sous_titre(t, colonnes): return '<tr><td colspan="%d" class="b" bgcolor="%s" style="background:%s;%spadding:5px 0 5px 8px;">%s</td></tr>' % (colonnes, TEINTE, TEINTE, police(16, 20, 600), t)


def libelle(t, sous="", graisse=400, largeur=None, plus=""):
    return '<td%s valign="baseline" style="%spadding:6px 8px 6px 0;border-bottom:1px solid %s;%s">%s%s</td>' % (' width="%d"' % largeur if largeur else "", police(15, 19, graisse), FILET, plus, t, '<div style="%s">%s</div>' % (police(12.5, 17, 400, GRIS), sous) if sous else "")


def cellule(t, largeur=None, align="right", graisse=400, taille=15, couleur=MARINE, sous="", plus="", chiffres=True):
    return '<td%s align="%s" valign="baseline" style="%spadding:6px 0;border-bottom:1px solid %s;white-space:nowrap;%s">%s%s</td>' % (
        ' width="%d"' % largeur if largeur else "", align, police(taille, 19, graisse, couleur, chiffres), FILET, plus, t, '<div style="%s">%s</div>' % (police(15, 18, 400, GRIS, True), sous) if sous else "")


# ---------------------------------------------------------------- niveaux de vigilance : le vert reste discret, le reste se voit
CASES = [("#D9F0DF", "#125C2B"), ("#FFF1AB", "#5C4800"), ("#FFDDB9", "#7A3B00"), ("#D3101E", "#FFFFFF"), ("#7E30AE", "#FFFFFF"), ("#6F7888", "#FFFFFF")]
CARRES = ["#33AB4E", "#F2C21A", "#FF9E3D", "#D3101E", "#7E30AE", "#6F7888"]


def case(mot, fond, encre, largeur, graisse=400):
    return ('<td width="%d" align="center" valign="baseline" bgcolor="%s" style="background:%s;%spadding:6px 0 5px;border-bottom:2px solid #FFFFFF;border-left:2px solid #FFFFFF;">%s</td>'
            % (largeur, fond, fond, police(15, 19, graisse, encre), mot))
def case_niveau(niveau, largeur=66): return case("n.d.", TEINTE, GRIS, largeur) if niveau is None else case(maj(NOMS[niveau]), *CASES[niveau], largeur, 600 if niveau else 400)
def carre(couleur): return '<span style="color:%s;">■</span>' % couleur


def pied(sources, notes, signature, mention, contact):
    """Sources et méthode, puis signature : identiques dans les deux bulletins."""
    lignes = [ech(x) for x in (signature.replace("'", "’").replace(" - ", ", "), mention) if x]
    return (rangee(titre("Sources et méthode") + sources + "".join(note(n) for n in notes), 26, 24)
            + '<tr><td bgcolor="%s" class="m" style="background:%s;padding:18px %dpx 20px;">' % (SOMBRE, SOMBRE, M)
            + '<div style="%s">Valtod, Veille et Alertes Territoriales en Open Data</div>' % police(15, 22, 600, "#FFFFFF")
            + '<div style="%spadding-top:2px;">Une question, une remarque : <a href="mailto:%s" style="color:#FFFFFF;">%s</a><br>Programme libre : <a href="https://valtod.fr" style="color:#FFFFFF;">valtod.fr</a></div>' % (police(13.5, 21, 400, PALE), ech(contact), ech(contact))
            + '<div style="%spadding-top:12px;">%sPour ne plus recevoir ce bulletin, répondez simplement à ce message.</div></td></tr>\n' % (police(13.5, 21, 400, PALE), "".join(x + "<br>" for x in lignes)))


def police_embarquee():
    """Outfit allégée, écrite dans le courriel. Absente : le texte passe en Arial, rien d'autre ne change."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "outfit.css"), encoding="ascii") as f: return f.read()
    except OSError: return ""


def page(titre_page, apercu, corps, css_polices=""):
    return PAGE % {"titre": ech(titre_page), "apercu": ech(apercu), "corps": corps, "polices": "<style>\n%s</style>\n" % css_polices if css_polices else "", "fond": FOND, "l": L}


PAGE = """<!DOCTYPE html>
<html lang="fr" xmlns:o="urn:schemas-microsoft-com:office:office"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="x-apple-disable-message-reformatting">
<meta name="format-detection" content="telephone=no,date=no,address=no,email=no,url=no">
<meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light">
<title>%(titre)s</title>
<!--[if mso]><xml><o:OfficeDocumentSettings><o:PixelsPerInch>96</o:PixelsPerInch></o:OfficeDocumentSettings></xml>
<style>body,table,td,div,span,b,a{font-family:Arial,Helvetica,sans-serif !important;}</style><![endif]-->
<style>
@media only screen and (max-width:620px){
.m{padding-left:16px !important;padding-right:16px !important;}
.c{max-width:100%% !important;margin-right:0 !important;}
.s{padding-top:24px !important;}
.tt{width:0 !important;min-width:100%% !important;white-space:nowrap !important;overflow:hidden !important;}
.t{width:250px !important;max-width:250px !important;}
.tt .t:first-child{margin-left:-5px !important;}
.u img{max-width:100%% !important;}
.ph{font-size:16px !important;line-height:20px !important;}
.u .k{font-size:12.5px !important;line-height:16px !important;padding:5px 6px 6px 16px !important;}
.d{display:block !important;width:auto !important;}
.g{text-align:left !important;padding:0 0 7px !important;}
.e{float:none !important;}
.x{display:none !important;}
.n td,.n td div{font-size:13px !important;}
.n .b{font-size:14px !important;}
.n .bn{font-size:15px !important;}
.nb{font-size:30px !important;line-height:32px !important;}
.n td span{font-size:inherit !important;}
.i{width:5px !important;}
.p{width:15px !important;}
.r{padding-right:12px !important;}
.n .p{width:12px !important;}
.w .b{font-size:14px !important;}
.j{padding-left:5px !important;}
.n td .tr{font-size:10px !important;}
.pm td,.pm td div{font-size:12.5px !important;letter-spacing:-.1px;}
.h{border-left-width:4px !important;}
.a,.l{display:block !important;width:auto !important;padding:9px 16px 10px !important;}
.y,.w{display:block !important;overflow:hidden !important;border-bottom:1px solid #DCE1EC !important;}
.y td,.w td{display:block !important;float:left !important;border:0 !important;}
.y td{width:auto !important;padding:7px 0 3px !important;}
.y .v{float:right !important;width:72px !important;margin-top:6px !important;padding:3px 0 !important;}
.y .z{float:none !important;clear:both !important;padding:0 0 9px !important;}
.w .j1{width:26%% !important;}
.w .j2{width:19%% !important;}
.w .j3{width:35%% !important;}
.w .j4{width:20%% !important;}
.w td{padding:2px 0 7px !important;-webkit-box-sizing:border-box;box-sizing:border-box;}
.w .f{float:none !important;width:auto !important;padding:7px 0 0 !important;}
.w .v{padding:3px 0 !important;margin-bottom:7px !important;}
.w .x{display:none !important;}
.w1 .k{width:100%% !important;}
.w2 .k{width:50%% !important;}
.w3 .k{width:33.3%% !important;}
.w5 .k{width:20%% !important;}
.o .f{padding-left:10px !important;}
.o .q{width:55%% !important;padding:2px 10px 8px 0 !important;}
.o .q1{width:45%% !important;padding-right:0 !important;}
}
@media only screen and (max-width:359px){
.n td,.n td div{font-size:12px !important;}
.pm td,.pm td div{font-size:11.5px !important;}
.n .b{font-size:12.5px !important;}
}
</style>
<style>a[x-apple-data-detectors]{color:inherit !important;text-decoration:none !important;}</style>
%(polices)s</head>
<body style="margin:0;padding:0;background:%(fond)s;">
<div style="display:none;max-height:0;overflow:hidden;mso-hide:all;font-size:1px;line-height:1px;color:%(fond)s;opacity:0;">%(apercu)s</div>
<table role="presentation" width="100%%" cellpadding="0" cellspacing="0" border="0" bgcolor="%(fond)s" style="background:%(fond)s;">
<tr><td align="center">
<!--[if mso]><table role="presentation" width="%(l)d" align="center" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->
<table role="presentation" width="100%%" cellpadding="0" cellspacing="0" border="0" bgcolor="#FFFFFF" style="max-width:%(l)dpx;width:100%%;background:#FFFFFF;">
%(corps)s</table>
<!--[if mso]></td></tr></table><![endif]-->
</td></tr></table>
</body></html>
"""
