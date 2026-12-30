# -*- coding: utf-8 -*-
"""Bulletin carburants aux couleurs de Valtod. Les chiffres viennent des fonctions de releve.py, sans nouveau calcul."""
import re
from datetime import date, timedelta
import numpy as np
from . import images as I
from . import commun as H
from .commun import FILET, GRIS, MARINE, NB, TEINTE, cellule, ech, gris, libelle, police, triangle
R = None                                     # module releve, fourni par construire()
INTER = 8                                    # intervalle entre les deux carburants
MOINS = "−"


# --- échelle bleu, blanc, rouge du Crépuscule : écart à la moyenne, de -10 c à +10 c, la même tous les jours
def _echelle():
    pos, coul = [-100, -45, 0, 45, 100], ["#0B37B5", "#87A5E8", "#F3F1ED", "#F2A8A2", "#DB0E1D"]; labs = np.array([I._lab(c) for c in coul])
    return lambda e: "#%02X%02X%02X" % tuple(int(round(v)) for v in I._rvb(np.array([np.interp(max(-100, min(100, e)), pos, labs[:, k]) for k in range(3)])))
teinte = _echelle()


def _lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]; c = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in c]; return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]
def contraste(a, b): x, y = sorted((_lum(a), _lum(b)), reverse=True); return (x + .05) / (y + .05)


def court(nom):
    """« Région AURA » et « France hors Corse » : le mot en trop disparaît sur téléphone (le périmètre est rappelé en bas)."""
    return ech(nom).replace("Région ", '<span class="x">Région </span>').replace(" hors Corse", '<span class="x"> hors Corse</span>')
def vide(k=1):
    """Trait gris vertical devant chaque carburant (le premier disparaît sur téléphone, faute de place)."""
    return '<td class="%s" width="%d" style="border-bottom:1px solid %s;border-right:1px solid #C3CBDB;"></td>' % ("i" if k else "i x", INTER, FILET)
def intitules(colonnes):
    """colonnes(nom du carburant) -> ses intitulés ; un intervalle entre les carburants."""
    return "<tr>%s</tr>" % (H.entete([("", None, "left", 400)])[4:-5] + "".join(vide(i) + H.entete(colonnes(nom))[4:-5].replace("font:600 16px/20px", "white-space:nowrap;font:600 18px/22px").replace('class="b"', 'class="b bn"', 1) for i, (_, nom) in enumerate(R.CARBURANTS)))


def bloc_tuiles(table, jour, img):
    J = date.fromisoformat(jour); jours = [(J - timedelta(days=k)).isoformat() for k in range(30, -1, -1)]
    series = {c: [(table.get((j, R.DEPARTEMENT, c)) or [None])[0] for j in jours] for c, _ in R.CARBURANTS}
    amplitude = max([max(v for v in s if v) - min(v for v in s if v) for s in series.values() if any(s)] + [.10])     # même échelle pour les deux courbes
    p = date.fromisoformat(min([j for s in series.values() for j, v in zip(jours, s) if v] or [jour])); out = []
    for cle, nom in R.CARBURANTS:
        if not table.get((jour, R.DEPARTEMENT, cle)):
            out.append(("", H.legende("%s : données insuffisantes ce matin" % ech(nom), "#081540", "#FFFFFF", not out, nue=True))); continue
        ev, dit = [], []
        for k, m in ((1, "sur 1 jour"), (7, "sur 7 jours")):
            s, c, _ = R.decomposer_variation(R.variation(table, jour, R.DEPARTEMENT, cle, k)); t = "n.d." if s is None else "stable" if not s else ("+" if s > 0 else MOINS) + c + " c"
            ev.append((t, m)); dit.append("%s %s" % (t, m))
        prix = R.euros(table[(jour, R.DEPARTEMENT, cle)][0]); v0 = next(v for v in series[cle] if v)
        im = lambda nom=nom, prix=prix, ev=ev, cle=cle, v0=v0, k=len(out): I.tuile_prix(nom, prix, ev, series[cle], amplitude, "%s € le %d/%02d" % (R.euros(v0), p.day, p.month) if p < J else "", filet=not k, graine=11 + k); compte = R.ruptures_du_jour(table, jour, cle)
        if compte is None: sous = "Ruptures : n.d."
        else:
            n, hier = compte; s = 0 if hier is None else (n > hier) - (n < hier); taux = R.taux_rupture(table, jour, R.DEPARTEMENT, cle)
            sous = '<span style="font-weight:600;">%s en rupture</span>' % ("Aucune station" if not n else R.pluriel(n, "station")) + (" (%s)" % R.pourcent(taux).replace(" ", NB) if n and taux is not None else "") + ("" if hier is None else ", comme hier" if not s else " %shier%s: %d" % (triangle(s), NB, hier))
        out.append((img.balise("tuile-" + cle, im, "%s : %s € le litre, %s." % (nom, prix, ", ".join(dit)), 340), H.legende(sous, filet=not out, nue=True)))
    return H.tuiles(*out, img)


def bloc_prix(table, jour):
    n = {c: (table.get((jour, R.DEPARTEMENT, c)) or (0, "n.d."))[1] for c, _ in R.CARBURANTS}; lignes = [intitules(lambda nom: [(nom.replace("SP95-", '<span class="x">SP95-</span>'), 90, "right", 600), ('7 j<span class="x">ours</span>', 72, "right", 400), ('30 j<span class="x">ours</span>', 72, "right", 400)])]
    for k, (nom, zone) in enumerate([(R.NOM_DEPARTEMENT, R.DEPARTEMENT), (R.LIBELLE_REGION, R.ZONE_REGION), (R.LIBELLE_FRANCE_COURT, "FRANCE")]):
        g = 400 if k else 600; cel = libelle(court(nom), "", g, plus="padding-right:0;")
        for i, (cle, _) in enumerate(R.CARBURANTS):
            v = table.get((jour, zone, cle)); cel += vide(i) + cellule(R.euros(v[0]) if v else "n.d.", 90, graisse=g)
            for recul in (7, 30):
                s, c, p = R.decomposer_variation(R.variation(table, jour, zone, cle, recul))
                cel += cellule(H.evolution(s, c + NB + "c"), 72, sous=("+" if s > 0 else MOINS) + p + NB + "%" if s else "")
        lignes.append("<tr>%s</tr>" % cel)
    return H.rangee(H.titre("Prix moyens", H.uni("en euros par litre, sur %s stations en gazole et %s en SP95-E10" % (n["gazole"], n["e10"]))) + H.table("".join(lignes), 'class="n pm"'), 30)


def barre(taux, echelle, couleur):
    l = 0 if not taux else max(3, int(round(100. * taux / echelle))); trait = '<td%s height="8" bgcolor="%s" style="background:%s;font-size:1px;line-height:8px;">&nbsp;</td>'
    return H.table("<tr>%s%s</tr>" % (trait % (' width="%d%%"' % l, couleur, couleur) if l else "", trait % ("", TEINTE, TEINTE) if l < 100 else ""))


def bloc_ruptures(table, jour):
    zones = [(R.NOM_DEPARTEMENT, R.DEPARTEMENT), (R.LIBELLE_REGION, R.ZONE_REGION), (R.LIBELLE_FRANCE_COURT, "FRANCE")]
    types = [(R.AFFICHAGE[z], z) for z in R.ZONES_TYPES] if R.types_du_jour(jour, table) else []
    calme = types and not any((table.get((jour, z, c + R.SUFFIXE_RUPTURE)) or [0])[0] for c, _ in R.CARBURANTS for _, z in types)
    e_max = R.echelle_ruptures([R.taux_rupture(table, jour, z, c) for c, _ in R.CARBURANTS for _, z in zones + types])
    lignes = [intitules(lambda nom: [(nom, 88, "left", 600), ("", 62, "left", 400), ("part", 58, "right", 400)]).replace("font:400 16px/20px", "font:400 14px/20px").replace('<td class="b bn" width="88"', '<td class="b bn j" width="88"').replace("padding:6px 0px 5px 0;border", "padding:6px 0 5px;border").replace('<td class="b" width="62"', '<td class="x" width="62"')]

    lignes[0] = lignes[0].replace('class="b bn j" width="88" align="left" valign="bottom" style="', 'class="b bn j" width="88" align="left" valign="bottom" style="padding-left:9px;')      # aligné sur les nombres
    lignes[0] = re.sub(r'(class="b bn j"[^>]*?)padding-left:9px;([^>]*?)padding:6px 0 5px;', r'\1\2padding:6px 0 5px 9px;', lignes[0])

    def ligne(nom, zone, principal=False, compte=False):
        cel = libelle(court(nom), "", 600 if principal else 400)
        for i, (cle, _) in enumerate(R.CARBURANTS):
            v = table.get((jour, zone, cle + R.SUFFIXE_RUPTURE)); t = R.taux_rupture(table, jour, zone, cle)
            txt = '<span style="font-weight:600;">%d</span>%ssur%s%s' % (round(v[0]), NB, NB, v[1]) if v and (principal or compte) else "&nbsp;"
            cel += vide(i) + cellule(txt, 88, "left", chiffres=False, plus="padding-left:9px;").replace("<td", '<td class="j"', 1) + '<td class="x" width="62" valign="middle" style="padding:0 0 0 6px;border-bottom:1px solid %s;">%s</td>' % (FILET, barre(t, e_max, MARINE if principal else "#87A5E8"))
            cel += cellule("n.d." if t is None else R.pourcent(t).replace(" ", NB), 58, graisse=600 if principal else 400)
        return "<tr>%s</tr>" % cel
    lignes += [ligne(n, z, not k) for k, (n, z) in enumerate(zones)]
    if types and not calme: lignes += [H.sous_titre("%s, par type de station" % ech(R.NOM_DEPARTEMENT), 9)] + [ligne(n, z, compte=True) for n, z in types]
    return H.rangee(H.titre("Stations en rupture", "ruptures temporaires, déclarées par les stations") + H.table("".join(lignes), 'class="n"')
                    + (H.note("Par type de station : aucune rupture (%s)." % ", ".join(ech(n) if n[1:2].islower() and n.startswith("Total") else ech(n[:1].lower() + n[1:]) for n, _ in types)) if calme else ""), 30)


def bloc_ecarts(table, jour):
    groupes = [("Par arrondissement", R.ARRONDISSEMENTS), ("Par type de commune", R.CATEGORIES)] + ([("Par type de station", R.ZONES_TYPES)] if R.types_du_jour(jour, table) else [])
    lignes = [intitules(lambda nom: [(nom, 116, "right", 600), ("écart, en c", 84, "center", 400, 0)]).replace("font:400 16px/20px", "font:400 14px/20px").replace('class="b r" width="84"', 'class="b" width="84"').replace('<td class="b bn" width="116"', '<td class="b bn" colspan="2" width="116"').replace('<td class="b" width="116"', '<td class="b" colspan="2" width="116"')]
    for nom_g, zones in groupes:
        lignes.append(H.sous_titre(nom_g, 9))
        for z in zones:
            cel = libelle(ech(R.AFFICHAGE.get(z, z)))
            for i, (cle, _) in enumerate(R.CARBURANTS):
                v = table.get((jour, z, cle)); cel += vide(i)
                if not v or not table.get((jour, R.DEPARTEMENT, cle)): cel += cellule("&nbsp;", 54) + cellule("n.d.", 62, couleur=GRIS) + cellule("&nbsp;", 98); continue
                e = R.millimes(v[0]) - R.millimes(table[(jour, R.DEPARTEMENT, cle)][0]); fond = teinte(e); encre = max((MARINE, "#FFFFFF"), key=lambda c: contraste(c, fond))
                cel += cellule(gris(v[1] + NB + "st."), 54) + cellule(R.euros(v[0]), 62)
                cel += '<td width="84" align="center" valign="baseline" bgcolor="%s" class="h" style="background:%s;%spadding:6px 0 5px;border-bottom:2px solid #FFFFFF;border-left:14px solid #FFFFFF;white-space:nowrap;">%s%d,%d</td>' % (
                    fond, fond, police(15, 19, 600 if abs(e) >= 20 else 400, encre, True), "" if not e else "+" if e > 0 else MOINS, abs(e) // 10, abs(e) % 10)
            lignes.append("<tr>%s</tr>" % cel)
    pas = "".join('<td width="11" height="10" bgcolor="%s" style="background:%s;font-size:1px;line-height:10px;">&nbsp;</td>' % (teinte(e), teinte(e)) for e in range(-100, 101, 20))
    mot = '<td style="%spadding:0 8px;white-space:nowrap;">%s</td>'; echelle = '<table role="presentation" cellpadding="0" cellspacing="0" border="0" align="right" class="e"><tr>%s%s%s</tr></table>' % (mot.replace("0 8px", "0 8px 0 0") % (police(14, 18, 400, GRIS), "moins cher"), pas, mot.replace("0 8px", "0 0 0 8px") % (police(14, 18, 400, GRIS), "plus cher"))
    return H.rangee(H.titre("Écarts à la moyenne", echelle) + H.table("".join(lignes), 'class="n"'), 30)


def bloc_sources(osm, heure):
    l = [("Prix et ruptures", "ministère de l’Économie, data.economie.gouv.fr, prix déclarés par les stations, consultés à %s" % heure), ("Types de commune", "INSEE, zonage en aires d’attraction des villes")] + ([("Types de station", "© contributeurs OpenStreetMap")] if osm else [])
    return H.table("".join('<tr><td width="122" valign="top" style="%spadding:4px 10px 4px 0;border-bottom:1px solid %s;">%s</td><td style="%spadding:4px 0;border-bottom:1px solid %s;">%s</td></tr>' % (police(13, 17), FILET, a, police(13, 17, 400, GRIS), FILET, b) for a, b in l))


def construire(releve, jour, table, heure):
    """Renvoie (html, {nom de l'image : JPEG}). releve : le module releve.py, réglages du département déjà chargés."""
    global R
    R = releve; envoi, polices = True, H.police_embarquee()
    d = date.fromisoformat(jour); en_clair = "%s %d %s %d" % (H.maj(R.JOURS[d.weekday()]), d.day, R.MOIS[d.month - 1], d.year); img = H.Images(envoi); osm = R.types_du_jour(jour, table); heure = heure.replace(" ", NB)
    bandeau = img.balise("bandeau", lambda: I.bandeau("Bulletin carburants", R.NOM_DEPARTEMENT), "valtod. Bulletin carburants, %s" % R.NOM_DEPARTEMENT, 680, "bandeau-carburants-%s" % R.DEPARTEMENT)
    corps = (H.ouverture(bandeau, en_clair, heure) + bloc_tuiles(table, jour, img) + bloc_prix(table, jour) + bloc_ecarts(table, jour) + bloc_ruptures(table, jour)
             + H.pied(bloc_sources(osm, heure), ["Moyennes simples, non pondérées par les volumes vendus ; prix de plus de %d jours et valeurs aberrantes écartés. Moyenne nationale : %s. Écarts à la moyenne du département. Ruptures en part de toutes les stations distribuant le carburant. Les chiffres indiquent des tendances." % (R.FRAICHEUR_MAX_JOURS, R.LIBELLE_FRANCE),
                                                 "Document d’information établi automatiquement à partir de données publiques ouvertes."], R.SIGNATURE_COURRIEL or R.SIGNATURE, R.MENTION_COURRIEL,
                      (R.ENVOI or {}).get("repondre_a") or R.parametres_smtp()[2]))
    return H.page("Bulletin carburants, %s, %s" % (R.NOM_DEPARTEMENT, en_clair.lower()), R.texte_apercu(jour, table).replace(" · ", ", "), corps, polices), img.pieces

