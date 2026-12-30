# -*- coding: utf-8 -*-
"""Mise en page du bulletin : HTML (maquette v2 du 14/12/2026) et texte.

Regle des couleurs : vert, jaune, orange et rouge sont reserves aux
niveaux de vigilance et aux fleches d'evolution (rouge en hausse, vert en
baisse). Tout le reste est en bleu, lavande ou gris."""
import re
from datetime import timedelta

from sources import avalanches, canicule, cyclones, ecogaz, mer, observations, seismes, teleray, volcans
from sources.commun import GRAVITE, HORS_SAISON, ND, NOMS_NIVEAUX, SANS_OBJET, VIGILANCES, cardinal, nombre, pluriel

POLICE = "Marianne,Arial,Helvetica,sans-serif"
BLEU, BLEU_PALE, ENCRE, ARDOISE, GRIS = "#2B3AF5", "#DCE1FF", "#0F1547", "#555D82", "#8E95B5"
FILET, FOND, CARTE, LAVANDE, GRIS_PALE = "#DCE1F0", "#F3F5FB", "#EEF0FF", "#8792FF", "#B9BED6"
# niveau -> (pastille ronde et lisere, fond d'etiquette, texte d'etiquette)
COULEURS = [("#12C394", "#D3F5EA", "#087A57"), ("#FFD500", "#FFD500", "#3D3200"),
            ("#FF8A00", "#FF8A00", "#2E1800"), ("#D9291C", "#D9291C", "#FFFFFF"),
            ("#7E30AE", "#7E30AE", "#FFFFFF"), ("#7C8596", "#7C8596", "#FFFFFF")]
# fond des grands encadres (vigilance, points d'attention), par niveau
FONDS = ["#DFF8F0", "#FFF4BF", "#FFE6C9", "#FBDAD6", "#EFE3F7", "#E7EAEF"]
HAUSSE, BAISSE = "#D9291C", "#0A9A6C"
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]
SITE_VIGILANCE = "https://vigilance.meteofrance.fr"


# ---------------------------------------------------------------- outils

def ech(texte):
    return str(texte).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def insec(texte):
    """Espaces insecables devant les unites, pour eviter les coupures."""
    texte = re.sub(r"« | »| :(?= )| ;(?= )", lambda m: m.group(0).replace(" ", "&nbsp;"), texte)
    return re.sub(r"(?<=\d) (?=h\b|°|%|€|cm\b|mm\b|m\b|km\b|nSv\b)|(?<=h) (?=\d)", "&nbsp;", texte)


def jour_mois(d):
    return "%s %s" % ("1er" if d.day == 1 else d.day, MOIS[d.month - 1])


def date_longue(d):
    return "%s %s %d" % (JOURS[d.weekday()], jour_mois(d), d.year)


def heure(d):
    return "%d h" % d.hour if not d.minute else "%d h %02d" % (d.hour, d.minute)


def heure_source(d, jour):
    """« 6 h » si la donnee est du jour, « la veille a 14 h 06 », sinon la date."""
    if d.date() == jour:
        return heure(d)
    if d.date() == jour - timedelta(days=1):
        return "la veille à %s" % heure(d)
    return "le %s à %s" % (jour_mois(d), heure(d))


def periode_saison(periode):
    def lire(code):
        mois, j = (int(x) for x in code.split("-"))
        return "%s %s" % ("1er" if j == 1 else j, MOIS[mois - 1])
    return "du %s au %s" % (lire(periode[0]), lire(periode[1]))


def majuscule(texte):
    return texte[:1].upper() + texte[1:]


# ------------------------------------------------------------ briques HTML

def table(contenu, style=""):
    return ('<table role="presentation" width="100%%" cellpadding="0" cellspacing="0" border="0"%s>%s</table>'
            % (' style="%s"' % style if style else "", contenu))


def ligne(contenu, marge="8px 5px 0"):
    return '<tr><td style="padding:%s;">%s</td></tr>' % (marge, contenu)


def etiquette(texte, fond=CARTE, couleur=ARDOISE):
    return ('<span style="display:inline-block;background:%s;color:%s;font-family:%s;font-size:11px;'
            'font-weight:700;line-height:18px;padding:2px 8px;border-radius:10px;white-space:nowrap;">%s</span>'
            % (fond, couleur, POLICE, texte))


def etiquette_niveau(niveau):
    if niveau is None:
        return etiquette("n.d.", FILET, ARDOISE)
    return etiquette(majuscule(NOMS_NIVEAUX[niveau]), *COULEURS[niveau][1:])


def surtitre(texte):
    return ('<div style="font-family:%s;font-size:11px;line-height:16px;font-weight:700;letter-spacing:1.4px;'
            'text-transform:uppercase;color:%s;">%s</div>' % (POLICE, GRIS, texte))


def titre(texte, precision="", filet=True):
    """Titre de rubrique ; la precision vient dessous, sauf si elle est
    placee dans la ligne d'en-tete du tableau."""
    suite = ('<div style="font-size:12px;line-height:17px;color:%s;">%s</div>' % (GRIS, insec(ech(precision)))
             if precision else "")
    bord = "border-top:3px solid %s;padding-top:11px;" % ENCRE if filet else ""
    return ligne(table('<tr><td style="%sfont-family:%s;">'
                       '<div style="font-size:21px;line-height:26px;font-weight:700;color:%s;">%s</div>%s</td></tr>'
                       % (bord, POLICE, ENCRE, ech(texte), suite)), "24px 5px 0" if filet else "0 5px 0")


def fleche(sens):
    """Triangle rouge en hausse, vert en baisse ; « = » gris si stable."""
    if sens is None:
        return ""
    couleur, signe = {1: (HAUSSE, "▲"), -1: (BAISSE, "▼"), 0: (GRIS, "=")}[sens]
    return '<span style="color:%s;">%s</span>&nbsp;' % (couleur, signe)


def signe(actuel, avant):
    return None if actuel is None or avant is None else (actuel > avant) - (actuel < avant)


def note(html):
    return ('<tr><td style="padding:10px 5px 0;font-family:%s;font-size:12px;line-height:18px;color:%s;">%s</td></tr>'
            % (POLICE, ARDOISE, html))


def entetes_colonnes(*noms, gauche=""):
    """En-tete de tableau ; la precision de la rubrique occupe la gauche."""
    cellules = ('<td valign="bottom" style="padding:2px 8px 6px 0;font-family:%s;font-size:12px;line-height:16px;'
                'color:%s;">%s</td>' % (POLICE, GRIS, insec(ech(gauche)) or "&nbsp;")) + "".join(
        '<td align="right" valign="bottom" style="padding:2px 0 6px 8px;font-family:%s;font-size:11px;line-height:16px;'
        'font-weight:700;letter-spacing:1px;text-transform:uppercase;color:%s;">%s</td>' % (POLICE, GRIS, n) for n in noms)
    return "<tr>%s</tr>" % cellules


def rangee(libelle, precision, valeurs, point=LAVANDE, grise=False, largeur=90, etendre=1, gras=False,
           suite=""):
    """Une ligne de tableau : pastille ronde, libelle, precision, valeurs."""
    sous = ('<div style="padding-left:17px;color:%s;font-size:11px;line-height:15px;">%s</div>'
            % (GRIS, insec(ech(precision))) if precision else "")
    html = ('<td style="padding:7px 8px 7px 0;border-top:1px solid %s;font-family:%s;font-size:14px;'
            'line-height:18px;color:%s;"><span style="color:%s;font-size:13px;">●</span>&nbsp;%s%s</td>'
            % (FILET, POLICE, GRIS if grise else ENCRE, point, ech(libelle) + (
                ' <span style="font-size:12px;color:%s;">%s</span>' % (GRIS, insec(ech(suite))) if suite else ""), sous))
    for v in valeurs:
        html += ('<td align="right"%s%s style="padding:7px 0 7px 8px;border-top:1px solid %s;font-family:%s;'
                 'font-size:14px;font-weight:%d;color:%s;white-space:nowrap;">%s</td>'
                 % (' colspan="%d"' % etendre if etendre > 1 else ' width="%d"' % largeur, ' class="vc-valeur"',
                    FILET, POLICE, 700 if gras else 400, ENCRE, v))
    return "<tr>%s</tr>" % html


# -------------------------------------------------- contenus (HTML et texte)

class Page:
    """Accumule en parallele la version HTML et la version texte."""

    def __init__(self):
        self.html, self.texte = [], []

    def section(self, nom, precision="", entete=False, filet=True):
        """entete=True : la precision ira dans l'en-tete du tableau."""
        self.html.append(titre(nom, "" if entete else precision, filet))
        self.texte += ["", nom.upper() + (" (%s)" % precision if precision else "")]

    def h(self, *morceaux):
        self.html += morceaux

    def t(self, *lignes_texte):
        self.texte += lignes_texte


def libelles_vigilance(vigilance, periode):
    """« neige-verglas, vent violent » au niveau le plus eleve du jour, puis
    les horaires (metropole) ou les zones touchees (outre-mer)."""
    p = vigilance.detail[periode]
    noms = [(vigilance.detail["libelles"].get(i, "autre phénomène"), v.get("zones_principales") or v["horaires"])
            for i, v in p["phenomenes"].items() if v["niveau"] == p["niveau"]]
    return ", ".join(n for n, _ in noms), next((h for _, h in noms if h), "")


def outre_mer(b):
    v = b["resultats"]["vigilance"]
    return bool(b["parametres"].get("fuseau")) or bool(v.ok and v.detail.get("outre_mer"))


def tuiles_vigilance(b):
    """Les deux tuiles du haut : (titre, cle, texte si rien). La carte
    d'outre-mer decrit la situation en cours, sans lendemain."""
    if outre_mer(b):
        return [("À terre", "terre", "Aucune vigilance en cours"), ("Littoral", "littoral", "Aucune vigilance en cours")]
    return [("Aujourd’hui", "aujourdhui", "Aucune vigilance en cours"), ("Demain", "demain", "Aucune vigilance prévue")]


SENS_NIVEAUX = ["rien de particulier", "soyez attentif", "soyez très vigilant", "vigilance absolue",
                "confinement, restez à l’abri", "danger encore présent, restez prudent"]


def niveaux_expliques(b):
    """Legende : violet et gris seulement s'ils sont en cours."""
    v = b["resultats"]["vigilance"]
    presents = {p["niveau"] for p in (v.detail["aujourdhui"] or {"phenomenes": {}})["phenomenes"].values()} if v.ok else set()
    return [n for n in range(len(SENS_NIVEAUX)) if n < 4 or n in presents]


def points_attention(b):
    """[(niveau, texte)], du plus grave au moins grave. Niveau 0 : sujet
    sans echelle de couleur (routes, antennes), affiche en bleu."""
    r, points = b["resultats"], []
    v = r["vigilance"]
    if v.ok and v.detail.get("outre_mer"):
        for i, x in v.detail["aujourdhui"]["phenomenes"].items():
            if x["niveau"]:
                points.append((x["niveau"], "vigilance %s %s en cours%s" % (
                    VIGILANCES[x["niveau"]], v.detail["libelles"].get(i, "autre phénomène"),
                    " : " + x["zones_principales"] if x["zones_principales"] else "")))
    elif v.ok:
        for cle, quand in (("aujourdhui", "aujourd’hui"), ("demain", "demain")):
            p = v.detail[cle]
            if p and p["niveau"]:
                for n in range(3, 0, -1):
                    noms = [v.detail["libelles"].get(i, "autre phénomène") for i, x in p["phenomenes"].items()
                            if x["niveau"] == n and v.detail["libelles"].get(i) != "crues"]
                    if noms:
                        points.append((n, "vigilance %s %s %s" % (VIGILANCES[n], ", ".join(noms), quand)))
    crues = r["crues"]
    if crues.ok and crues.niveau:
        points.append((crues.niveau, "crues : " + (", ".join(
            "%s (%s)" % (nom, NOMS_NIVEAUX[n]) for n, nom in crues.detail["troncons"][:4])
            or "vigilance %s du département" % VIGILANCES[crues.niveau])))
    if r["routes"].ok:
        graves = [e for e in r["routes"].detail["evenements"] if e["categorie"] in ("Fermé", "Accident", "Hiver")]
        for e in graves[:3]:
            points.append((0, "%s %s : %s" % ("/".join(e["routes"]) or "route", e["lieu"], e["description"])))
        if len(graves) > 3:
            points.append((0, "%d autres perturbations sur les routes nationales" % (len(graves) - 3)
                           if len(graves) > 4 else "1 autre perturbation sur les routes nationales"))
    air = r["air"]
    if air.ok:
        if air.niveau:
            points.append((air.niveau, air.detail["etat"][1]))
        elif (air.detail.get("demain") or (0,))[0]:
            points.append((air.detail["demain"][0], "demain, " + air.detail["demain"][1]))
    elec = r["electricite"]
    if elec.ok and (elec.niveau or elec.detail.get("demain")):
        points.append((max(elec.niveau, elec.detail.get("demain") or 0),
                       "électricité : " + elec.texte.split(" · ", 1)[1].replace(" · ", ", ")))
    feux = r["forets"]
    if feux.ok and feux.niveau:
        points.append((feux.niveau, "feux de forêt : " + feux.texte.split(" · ", 1)[1]))
    eau = r["eau"]
    if eau.ok and eau.niveau:
        points.append((eau.niveau, "restrictions d’eau : " + eau.detail["libelle"]))
    antennes = r["antennes"]
    if antennes.ok and antennes.detail["total"] >= b["parametres"]["seuils"]["antennes_attention"]:
        points.append((0, "%d antennes mobiles hors service" % antennes.detail["total"]))
    # Ajouts de la version 2. Teleray et Ecogaz : « alarmes silencieuses »,
    # rien dans le corps du bulletin sous les seuils.
    points += teleray.attention(r["teleray"]) + ecogaz.attention(r["ecogaz"])
    points += [(0, t) for t in observations.attention(r["observations"], b["parametres"]["bilan_24h"])]
    points += [(0, t) for t in attention_locale(b)]
    ultra, seuil_uv = r["uv"], b["parametres"]["seuils_uv"]["attention_a_partir_de"]
    if ultra.ok and seuil_uv is not None and ultra.detail["maximum"] >= seuil_uv:
        points.append((0, "indice UV %s : %s" % (ultra.detail["categorie"], ", ".join(
            "%s %d" % (p["nom"], p["valeur"]) for p in ultra.detail["points"]))))
    return sorted(points, key=lambda p: -GRAVITE[p[0]])


def attention_locale(b):
    """Risques locaux (29/12/2026) : sans couleur, car leurs seuils ne sont
    pas ceux de la vigilance officielle."""
    r, p = b["resultats"], b["parametres"]
    return (avalanches.attention(r["avalanches"], p["avalanches"]) + mer.attention(r["mer"], p, b["jour"])
            + canicule.attention(r["canicule"]) + cyclones.attention(r["cyclones"], p.get("cyclones"))
            + volcans.attention(r["volcans"]) + seismes.attention(r["seismes"], p["seismes"]))


def bloc_essentiel(page, b):
    """Les deux grands encadres de vigilance, puis les points d'attention."""
    v = b["resultats"]["vigilance"]
    page.section("Vigilance météo du %s" % ("territoire" if outre_mer(b) else "département"), filet=False)

    def carte(nom, cle, vide):
        p = v.detail.get(cle) if v.ok else None
        if p is None:
            fond, couleur, mot, l1, l2 = CARTE, GRIS_PALE, "n.d.", "donnée non reçue", ""
        else:
            fond, couleur, mot = FONDS[p["niveau"]], COULEURS[p["niveau"]][0], majuscule(NOMS_NIVEAUX[p["niveau"]])
            l1, l2 = libelles_vigilance(v, cle) if p["niveau"] else (vide[:1].lower() + vide[1:], "")
        page.t("%s : %s - %s" % (nom.replace("’", "'"), mot, ", ".join(x for x in (l1, l2) if x)))
        return ('<td class="vc-boite" width="49%%" valign="top" bgcolor="%s" style="background:%s;border-radius:14px;'
                'padding:12px 16px 13px;font-family:%s;color:%s;">'
                '<div style="font-size:13px;line-height:18px;font-weight:700;">%s</div>'
                '<div class="vc-prix" style="font-size:30px;line-height:38px;font-weight:700;white-space:nowrap;">'
                '<span style="color:%s;">●</span> %s</div>'
                '<div style="font-size:13px;line-height:18px;"><b>%s</b>%s</div></td>'
                % (fond, fond, POLICE, ENCRE, nom, couleur, mot, ech(majuscule(l1)),
                   "<br>" + insec(ech(l2)) if l2 else ""))
    page.h(ligne(table('<tr>%s<td width="10" style="font-size:1px;">&nbsp;</td>%s</tr>'
                       % tuple(carte(*x) for x in tuiles_vigilance(b))), "9px 5px 0"))
    page.h(ligne('<div style="font-family:%s;font-size:11px;line-height:16px;color:%s;">%s</div>' % (
        POLICE, ARDOISE, " &nbsp; ".join(
            '<span style="white-space:nowrap;"><span style="color:%s;">●</span> <b>%s</b> : %s</span>'
            % (COULEURS[i][0], NOMS_NIVEAUX[i], SENS_NIVEAUX[i]) for i in niveaux_expliques(b))), "8px 5px 0"))

    points = points_attention(b)
    niveau = points[0][0] if points else 0
    absents = any(x.statut == ND for x in b["resultats"].values())
    if points:
        tete = pluriel(len(points), "point d’attention", "points d’attention")
        couleur, fond = (COULEURS[niveau][0], FONDS[niveau]) if niveau else (BLEU, CARTE)
    elif absents:
        tete, couleur, fond = "Aucun point d’attention dans les données reçues", GRIS_PALE, CARTE
    else:
        tete, couleur, fond = "Aucun point d’attention ce matin", COULEURS[0][0], FONDS[0]
    corps = "".join('<br><span style="color:%s;">●</span>&nbsp;%s' % (COULEURS[n][0] if n else BLEU,
                                                                      insec(ech(majuscule(t)))) for n, t in points)
    page.t("", tete, *["- " + t for _, t in points])
    page.h(ligne(table('<tr><td bgcolor="%s" style="background:%s;border-left:6px solid %s;border-radius:12px;'
                       'padding:10px 14px;font-family:%s;font-size:14px;line-height:21px;color:%s;"><b>%s</b>%s</td></tr>'
                       % (fond, fond, couleur, POLICE, ENCRE, tete, corps)), "12px 5px 0"))


def bloc_vigilance(page, b):
    v = b["resultats"]["vigilance"]
    precision = ("n.d." if not v.ok else "carte Météo-France de %s" % heure(v.heure) if v.heure.date() == b["jour"]
                 else "carte Météo-France, %s" % heure_source(v.heure, b["jour"]))
    page.section("Vigilance par phénomène", precision, entete=v.ok)
    if not v.ok:
        page.h(note("Carte de vigilance non reçue ce matin. À consulter sur <a href=\"%s\" style=\"color:%s;\">"
                    "vigilance.meteofrance.fr</a>." % (SITE_VIGILANCE, BLEU)))
        page.t("Carte de vigilance non recue ce matin : " + SITE_VIGILANCE)
    else:
        seul = outre_mer(b)
        rangees = [entetes_colonnes(*(["En cours"] if seul else ["Aujourd’hui", "Demain"]), gauche=precision)]
        for l in v.detail["lignes"]:
            if l["hors_saison"]:
                suivi = "suivi " + periode_saison(l["periode"])
                rangees.append(rangee(l["libelle"], suivi, [etiquette("Hors saison", CARTE, GRIS)],
                                      GRIS_PALE, grise=True, etendre=2))
                page.t("- %s : hors saison (%s)" % (l["libelle"], suivi))
                continue
            connus = [n for n in l["niveaux"] if n is not None]
            point = COULEURS[max(connus, key=GRAVITE.get)][0] if connus else GRIS_PALE
            rangees.append(rangee(l["libelle"], majuscule(l["horaires"]),
                                  [etiquette_niveau(n) for n in l["niveaux"]], point))
            if seul:
                page.t("- %s : %s%s" % (l["libelle"], NOMS_NIVEAUX[l["niveaux"][0]],
                                        " (%s)" % l["horaires"] if l["horaires"] else ""))
                continue
            page.t("- %s : aujourd'hui %s%s, demain %s" % (
                l["libelle"], *(x for x in (
                    "n.d." if l["niveaux"][0] is None else NOMS_NIVEAUX[l["niveaux"][0]],
                    " (%s)" % l["horaires"] if l["horaires"] else "",
                    "n.d." if l["niveaux"][1] is None else NOMS_NIVEAUX[l["niveaux"][1]]))))
        page.h(ligne(table("".join(rangees))))
        if v.detail["texte_statut"] == "ok":
            page.h(note("<i>Extrait du bulletin de Météo-France</i> : " + insec(ech(v.detail["texte"]))))
            page.t("Extrait du bulletin de Météo-France : " + v.detail["texte"])
        elif v.detail["texte_statut"] == "n.d.":
            page.h(note("<i>Bulletin de Météo-France</i> : n.d."))
            page.t("Bulletin de Météo-France : n.d.")
        elif max(p["niveau"] for p in (v.detail["aujourdhui"], v.detail["demain"]) if p):
            page.h(note("Météo-France n’a pas publié de bulletin de suivi pour le %s." % ("territoire" if seul else "département")))
            page.t("Pas de bulletin de suivi de Météo-France pour le %s." % ("territoire" if seul else "département"))

    t = b["resultats"]["temperatures"]
    demain = b["jour"] + timedelta(days=1)
    nuit = ("%s au %s" % (b["jour"].day if b["jour"].day != 1 else "1er", jour_mois(demain))
            if demain.month == b["jour"].month else "%s au %s" % (jour_mois(b["jour"]), jour_mois(demain)))
    intitule = ("Températures maximales prévues aujourd’hui" if t.ok and t.detail["maximales"]
                else "Températures minimales prévues cette nuit, du " + nuit if t.ok
                else "Températures prévues")
    page.h(ligne(surtitre(intitule), "16px 5px 4px"))
    page.t("", intitule)
    if t.ok:
        page.h(ligne(table("".join(rangee(p["nom"], "", [insec("%s °C" % nombre(p["valeur"], 0))], gras=True,
                                          suite=p["altitude"])
                                   for p in t.detail["points"])), "0 5px 0"))
        page.t(*["- %s%s : %s °C" % (p["nom"], " (%s)" % p["altitude"] if p["altitude"] else "", p["valeur"])
                 for p in t.detail["points"]])
    else:
        page.h(ligne(table(rangee("Températures", "Météo-France · donnée non reçue ce matin",
                                  [etiquette_niveau(None)], GRIS_PALE)), "0 5px 0"))
        page.t("- n.d.")
    bloc_dernieres_24h(page, b)


def neige_suivie(b):
    """La neige figure au bilan si des stations la mesurent, sauf sous les tropiques."""
    return (b["resultats"]["observations"].detail.get("neige_mesuree")
            and b["parametres"]["bilan_24h"].get("neige_fraiche_cm") is not None)


def bloc_dernieres_24h(page, b):
    """Pluie, rafale et neige fraiche maximales observees, avec la station."""
    o = b["resultats"]["observations"]
    intitule = "Observé ces dernières 24 h"
    page.h(ligne(surtitre(intitule), "16px 5px 4px"))
    page.t("", intitule)
    if not o.ok:
        page.h(ligne(table(rangee("Pluie, rafales, neige", "Météo-France, observations · donnée non reçue ce matin",
                                  [etiquette_niveau(None)], GRIS_PALE)), "0 5px 0"))
        page.t("- n.d.")
        return
    d, rangees = o.detail, []
    lignes = [("Pluie, cumul le plus fort", d.get("pluie"), lambda v: "%s mm" % nombre(v)),
              ("Rafale la plus forte", d.get("rafale"), lambda v: "%d km/h" % round(v))]
    if neige_suivie(b):
        lignes.append(("Neige fraîche, plus forte hausse", d.get("neige"),
                       lambda v: "%d cm" % round(v) if round(v) else "aucune"))
    for libelle, x, forme in lignes:
        if x is None:
            rangees.append(rangee(libelle, "", ["n.d."]))
            page.t("- %s : n.d." % libelle)
            continue
        rangees.append(rangee(libelle, "", [insec(forme(x["valeur"]))], gras=True, suite=x["station"]))
        page.t("- %s : %s (%s)" % (libelle, forme(x["valeur"]), x["station"]))
    page.h(ligne(table("".join(rangees)), "0 5px 0"))
    precision = "Météo-France, %s du %s, mesures jusqu’à %s" % (
        pluriel(d.get("stations") or 0, "station"), "territoire" if outre_mer(b) else "département", heure(o.heure))
    page.h(note(insec(ech(precision))))
    page.t(precision)


# ---------------------------------------------- risques locaux (29/12/2026)
# Contenu commun aux deux presentations : du texte, sans code HTML.

def jour_court(d, jour):
    """« aujourd’hui », « demain » ou « jeu. 31 »."""
    if d == jour:
        return "aujourd’hui"
    return "demain" if d == jour + timedelta(days=1) else "%s %d" % (JOURS[d.weekday()][:3] + ".", d.day)


def lignes_avalanches(b):
    """(intitules des deux colonnes, [{nom, precision, risque, demain, neige}])"""
    massifs, jour = b["resultats"]["avalanches"].detail["massifs"], b["jour"]
    colonnes = [jour_court(massifs[0]["validite"].date(), jour), jour_court(massifs[0]["date_demain"], jour)]
    lignes = []
    for m in massifs:
        altitudes = avalanches.decrire_altitudes(m)
        # Les conseils detailles ne sont repris qu'a partir de « marque ».
        precision = " ".join(x for x in (altitudes + "." if altitudes else "", m["resume"] if m["risque"] >= 3 else "") if x)
        lignes.append({"nom": m["nom"], "precision": precision, "risque": m["risque"], "demain": m["demain"],
                       "neige": "%d cm" % m["neige"][0] if m["neige"] else "aucune",
                       "neige_jour": jour_court(m["neige"][1], jour) if m["neige"] else ""})
    return colonnes, lignes


def note_avalanches(b):
    d = b["resultats"]["avalanches"].detail
    altitude = next((m["altitude_neige"] for m in d["massifs"] if m["altitude_neige"]), None)
    morceaux = ["Échelle européenne, de 1 (faible) à 5 (très fort).",
                "Neige : plus forte chute prévue en 24 h%s." % (
                    ", à %s m" % "{:,}".format(altitude).replace(",", " ") if altitude else "")]
    if d["absents"]:
        morceaux.append("Bulletin non reçu : %s." % ", ".join(d["absents"]))
    return " ".join(morceaux)


COLONNES_MER = {"vagues": "vagues", "surcote": "surcote", "rafale": "rafales"}


def lignes_mer(b):
    """[(point, precision, [(valeur, heure, au-dela du seuil) par colonne])]"""
    r, jour = b["resultats"]["mer"], b["jour"]
    depassees = {(g, nom) for g, nom, _ in mer.depassements(r, b["parametres"])}
    lignes = []
    for l in r.detail["points"]:
        cases = []
        for c in r.detail["colonnes"]:
            m = l.get(c)
            if m is None:
                cases.append(("n.d.", "", False))
                continue
            quand = heure(m["heure"]) if m["heure"].date() == jour else "demain " + heure(m["heure"])
            cases.append((mer.ecrire(c, m["valeur"]), quand, (c, l["nom"]) in depassees))
        v, houle = l.get("vagues") or {}, []
        if v.get("direction") is not None:
            venant = cardinal(v["direction"])
            houle.append("houle %s%s" % ("d’" if venant[0] in "aeiou" else "de ", venant))
        if v.get("periode") is not None:
            houle.append("période %d s" % round(v["periode"]))
        lignes.append((l["nom"], ", ".join(houle), cases))
    return lignes


def note_mer(b):
    d = b["resultats"]["mer"].detail
    t = "Maximum prévu et son heure. Vagues : hauteur significative au large, à moins de %d km." % mer.rayon_vagues(b["parametres"])
    if "surcote" in d["colonnes"]:
        t += " Surcote : niveau de la mer en plus de la marée."
    return t + " Horaires des marées :"


MAREES = ("maree.shom.fr", "https://maree.shom.fr/")


def lignes_canicule(b):
    """(intitules, [(libelle, [temperatures], moyenne, repere, atteint)])"""
    d = b["resultats"]["canicule"].detail
    degres = lambda x: "%s °C" % nombre(x, 0)
    return ([jour_court(j["date"], b["jour"]) for j in d["jours"]],
            [("Nuit, minimale", [degres(j["nuit"]) for j in d["jours"]], "%s °C" % nombre(d["moyenne_nuit"]),
              "%d °C" % d["repere_nuit"], d["nuit_atteint"]),
             ("Jour, maximale", [degres(j["jour"]) for j in d["jours"]], "%s °C" % nombre(d["moyenne_jour"]),
              "%d °C" % d["repere_jour"], d["jour_atteint"])])


def note_canicule(b):
    d = b["resultats"]["canicule"].detail
    return ("Prévision du modèle ARPEGE à %s, estimation Valtod. Les moyennes sur trois jours sont comparées aux repères du "
            "département ; le risque sanitaire apparaît quand les deux sont atteints ensemble. La vigilance de Météo-France "
            "reste la référence." % d["lieu"])


def rubrique_visible(b, cle):
    """Faux si le risque n'existe pas ici, ou hors saison (cite plus bas)."""
    return b["resultats"][cle].statut not in (SANS_OBJET, HORS_SAISON)


def bloc_avalanches(page, b):
    r = b["resultats"]["avalanches"]
    if not rubrique_visible(b, "avalanches"):
        return
    page.section("Avalanches", "Météo-France, risque par massif, %s" % (heure_source(r.heure, b["jour"]) if r.ok else "n.d."))
    if not r.ok:
        page.h(ligne(table(rangee("Risque d’avalanche", "Météo-France · donnée non reçue ce matin", [etiquette_niveau(None)], GRIS_PALE))))
        page.t("- n.d.")
        return
    colonnes, lignes = lignes_avalanches(b)
    mot = lambda n: "n.d." if n is None else "%d %s" % (n, avalanches.NIVEAUX[n])
    rangees = [entetes_colonnes(*colonnes, "Neige")]
    for l in lignes:
        rangees.append(rangee(l["nom"], l["precision"], [etiquette(mot(l["risque"]), CARTE, ENCRE), etiquette(mot(l["demain"]), CARTE, ENCRE),
                                                         insec(l["neige"])]))
        page.t("- %s : %s %s, %s %s ; neige fraîche prévue : %s%s%s" % (
            l["nom"], colonnes[0], mot(l["risque"]), colonnes[1], mot(l["demain"]), l["neige"],
            " (%s)" % l["neige_jour"] if l["neige_jour"] else "", " - " + l["precision"] if l["precision"] else ""))
    page.h(ligne(table("".join(rangees))), note(insec(ech(note_avalanches(b)))))
    page.t(note_avalanches(b))


def bloc_mer(page, b):
    r = b["resultats"]["mer"]
    if not rubrique_visible(b, "mer"):
        return
    page.section("Mer et littoral", "Météo-France, prochaines 24 heures")
    if not r.ok:
        page.h(ligne(table(rangee("Vagues, surcote, rafales", "Météo-France · donnée non reçue ce matin", [etiquette_niveau(None)], GRIS_PALE))))
        page.t("- n.d.")
        return
    noms = [COLONNES_MER[c] for c in r.detail["colonnes"]]
    rangees = [entetes_colonnes(*noms)]
    for nom, precision, cases in lignes_mer(b):
        rangees.append(rangee(nom, precision, ['<b>%s</b><div style="font-size:11px;line-height:15px;color:%s;">%s</div>'
                                               % (insec(v), GRIS, insec(q)) for v, q, _ in cases]))
        page.t("- %s : %s%s" % (nom, " ; ".join("%s %s%s" % (n, v, " (%s)" % q if q else "") for n, (v, q, _) in zip(noms, cases)),
                                " - " + precision if precision else ""))
    page.h(ligne(table("".join(rangees))), note('%s <a href="%s" style="color:%s;">%s</a>.' % (insec(ech(note_mer(b))), MAREES[1], BLEU, MAREES[0])))
    page.t("%s %s" % (note_mer(b), MAREES[1]))


def bloc_canicule(page, b):
    r = b["resultats"]["canicule"]
    if not rubrique_visible(b, "canicule"):
        return
    page.section("Canicule, suivi détaillé", "Météo-France, modèle ARPEGE")
    if not r.ok:
        page.h(ligne(table(rangee("Températures sur trois jours", "Météo-France · donnée non reçue ce matin", [etiquette_niveau(None)], GRIS_PALE))))
        page.t("- n.d.")
        return
    colonnes, lignes = lignes_canicule(b)
    rangees = [entetes_colonnes("Moyenne", "Repère")]
    for nom, temperatures, moyenne, repere, atteint in lignes:
        suite = ", ".join("%s %s" % x for x in zip(colonnes, temperatures))
        rangees.append(rangee(nom, suite, ["<b>%s</b>" % insec(moyenne) if atteint else insec(moyenne), insec(repere)]))
        page.t("- %s : %s ; moyenne sur 3 jours %s, repère %s%s" % (nom, suite, moyenne, repere, " (atteint)" if atteint else ""))
    page.h(ligne(table("".join(rangees))), note(insec(ech(note_canicule(b)))))
    page.t(note_canicule(b))


def phrase_routes_calmes(detail):
    return ("Aucune %sfermeture, aucun accident ni chantier important signalé dans le département."
            % ("autre " if detail["cols_fermes"] else ""))


def phrase_cols(detail):
    """Cols fermes tout l'hiver : un rappel, pas une alerte. '' s'il n'y en a pas."""
    return "Fermés pour l’hiver : %s." % ", ".join(detail["cols_fermes"]) if detail["cols_fermes"] else ""


def bloc_routes(page, b):
    r = b["resultats"]["routes"]
    if r.statut == SANS_OBJET:
        return
    page.section("Routes nationales", "Bison Futé, réseau national non concédé")
    if not r.ok:
        page.h(ligne(table(rangee("Événements routiers", "Bison Futé · donnée non reçue ce matin",
                                  [etiquette_niveau(None)], GRIS_PALE))))
        page.t("- n.d.")
    elif not r.detail["evenements"]:
        page.h(note(phrase_routes_calmes(r.detail)))
        page.t(phrase_routes_calmes(r.detail))
    else:
        maximum, evenements = b["parametres"]["seuils"]["evenements_routiers_affiches"], r.detail["evenements"]
        rangees = []
        for e in evenements[:maximum]:
            couleurs = (CARTE, ARDOISE) if e["categorie"] == "Travaux" else (BLEU_PALE, BLEU)
            route = " / ".join(e["routes"]) or "Route"
            lieu = e["lieu"] + (", " + e["sens"] if e["sens"] else "")
            detail = e["description"] + (" · " + e["precision"] if e["precision"] else "")
            rangees.append(
                '<tr><td width="78" valign="top" style="padding:9px 8px 9px 0;border-top:1px solid %s;">%s</td>'
                '<td style="padding:9px 0;border-top:1px solid %s;font-family:%s;font-size:14px;line-height:20px;'
                'color:%s;"><b>%s</b> %s : %s<div style="font-size:11px;line-height:15px;color:%s;">%s</div></td></tr>'
                % (FILET, etiquette(e["categorie"], *couleurs), FILET, POLICE, ENCRE, ech(route), ech(lieu),
                   insec(ech(detail)), GRIS, insec(ech(e["periode"]))))
            page.t("- [%s] %s %s : %s (%s)" % (e["categorie"], route, lieu, detail, e["periode"]))
        page.h(ligne(table("".join(rangees))))
        if len(evenements) > maximum:
            page.h(note("et %s." % pluriel(len(evenements) - maximum, "autre événement", "autres événements")))
            page.t("et %d autre(s)." % (len(evenements) - maximum))
    if r.ok and phrase_cols(r.detail):
        page.h(note(ech(phrase_cols(r.detail))))
        page.t(phrase_cols(r.detail))
    carte = b["parametres"].get("routes_departementales")
    if carte:
        page.h(note("Routes départementales : pas de données ouvertes. Conditions de circulation publiées par le "
                    "Département : <a href=\"%s\" style=\"color:%s;\">%s</a>"
                    % (ech(carte["adresse"]), BLEU, ech(carte["libelle"]))))
        page.t("Routes départementales : %s" % carte["adresse"])
    else:
        page.h(note("Routes départementales : pas de données ouvertes."))


AUTRES = [("crues", "Crues", "Vigicrues"), ("air", "Pollution de l’air", "Atmo"),
          ("electricite", "Électricité", "RTE Ecowatt"), ("eau", "Restrictions d’eau", "VigiEau"),
          ("forets", "Feux de forêt", "Météo des forêts"), ("uv", "Indice UV", "Météo-France, indice UV"),
          ("seismes", "Séismes", None), ("cyclones", "Cyclones", None), ("volcans", "Volcan", None)]
# Suivis detailles qui ont leur propre rubrique : cites ici hors saison.
SAISONNIERS = [("avalanches", "Avalanches", "Météo-France, avalanches"), ("canicule", "Canicule, suivi détaillé", "Météo-France")]


def autres_presents(b):
    """[(cle, nom, source)] : sans les risques inconnus ici, ni une absence
    de seisme la ou elle n'apprend rien."""
    r, presents = b["resultats"], []
    for cle, nom, source in AUTRES:
        x = r[cle]
        if x.statut == SANS_OBJET:
            continue
        if cle == "seismes":
            source = x.detail.get("source") or seismes.CATALOGUES[b["parametres"]["seismes"]["catalogue"]][1]
            if x.ok and not x.detail["seismes"] and not x.detail["afficher_si_rien"]:
                continue
        elif cle == "cyclones":
            source = b["parametres"]["cyclones"]["nom"]
        elif cle == "volcans":
            source = b["parametres"]["volcans"][0]["observatoire"]
        presents.append((cle, nom, source))
    return presents + [x for x in SAISONNIERS if r[x[0]].statut == HORS_SAISON]


def risque_neutre(b, cle):
    """(mot de la case, phrase) des risques sans echelle de couleur."""
    d = b["resultats"][cle].detail
    if cle == "seismes":
        if not d["seismes"]:
            return "Aucun", "aucun séisme à signaler en %d heures" % d["heures"]
        plus = len(d["seismes"]) - 3
        return pluriel(len(d["seismes"]), "séisme"), " ; ".join(seismes.decrire(s) for s in d["seismes"][:3]) + (
            " ; et %s" % pluriel(plus, "autre") if plus > 0 else "")
    if cle == "cyclones":
        if not d["systemes"]:
            return "Aucun", "aucun système tropical à moins de %s km" % "{:,}".format(d["rayon_km"]).replace(",", " ")
        return pluriel(len(d["systemes"]), "système"), " ; ".join(s["texte"] for s in d["systemes"])
    return "Suivi", " ; ".join("%s : %s" % (v["nom"], volcans.decrire(v)) for v in d["volcans"])


def a_signaler(b, cle):
    """Vrai si la ligne merite d'etre comptee « a signaler »."""
    x = b["resultats"][cle]
    if not x.ok:
        return False
    return bool(x.niveau) or (cle == "seismes" and bool(x.detail["seismes"])) or (
        cle == "cyclones" and bool(x.detail["systemes"])) or (cle == "volcans" and bool(volcans.attention(x)))


def bloc_autres(page, b):
    r = b["resultats"]
    presents = autres_presents(b)
    signales = sum(1 for k, _, _ in presents if a_signaler(b, k))
    absents = sum(1 for k, _, _ in presents if r[k].statut == ND)
    resume = ("%s à signaler" % pluriel(signales, "point") if signales
              else "rien à signaler ce matin" if not absents else "rien à signaler dans les données reçues")
    page.section("Autres risques suivis", resume, entete=True)
    rangees = [entetes_colonnes("Aujourd’hui", gauche=resume)]
    for cle, nom, source in presents:
        x, mot = r[cle], None
        if x.statut == HORS_SAISON:
            valeur, point, precision = etiquette("Hors saison", CARTE, GRIS), GRIS_PALE, x.texte
        elif not x.ok:
            valeur, point, precision = etiquette_niveau(None), GRIS_PALE, source + " · donnée non reçue ce matin"
        elif x.niveau is None and cle == "crues":
            valeur, point, precision = etiquette("Sans objet", CARTE, GRIS), GRIS_PALE, x.texte
        elif cle == "uv":       # pastille neutre : les couleurs sont reservees a la vigilance
            valeur, point = etiquette(majuscule(x.detail["categorie"]), CARTE, ENCRE), LAVANDE
            precision = "Météo-France · indice maximal du jour, " + ", ".join(
                "%s %d (%s)" % (p["nom"], p["valeur"], p["categorie"]) for p in x.detail["points"])
        elif cle in ("seismes", "cyclones", "volcans"):
            mot, phrase = risque_neutre(b, cle)
            valeur, point, precision = etiquette(mot, CARTE, ENCRE), LAVANDE, source + " · " + phrase
        else:
            valeur, precision = etiquette_niveau(x.niveau), x.texte
            point = GRIS_PALE if x.niveau is None else COULEURS[x.niveau][0]
        rangees.append(rangee(nom, precision, [valeur], point, grise=x.statut == HORS_SAISON))
        page.t("- %s : %s (%s)" % (nom, "hors saison" if x.statut == HORS_SAISON else mot.lower() if mot else x.detail["categorie"]
                                   if cle == "uv" and x.ok else "n.d." if not x.ok or x.niveau is None
                                   else NOMS_NIVEAUX[x.niveau], precision))
        if cle == "crues" and b.get("hauteurs") is not None:
            rangees += rangees_hauteurs(page, b["hauteurs"])
    page.h(ligne(table("".join(rangees))))
    lien = lien_volcan(b)
    if lien:
        page.h(note('%s <a href="%s" style="color:%s;">%s</a>.' % (lien[0], ech(lien[2]), BLEU, lien[1])))
        page.t("%s %s : %s" % (lien[0], lien[1], lien[2]))


def lien_volcan(b):
    """(phrase, nom du lien, adresse) : le niveau d'alerte ne se lit que dans
    les bulletins ecrits de l'observatoire."""
    v = b["resultats"]["volcans"]
    if v.statut == SANS_OBJET:
        return None
    volcan = b["parametres"]["volcans"][0]
    return "Niveau d’alerte volcanique : non lisible automatiquement, voir les", "bulletins de l’%s" % volcan["observatoire"], volcan["lien"]


def autres_stations(t):
    """Mention des stations non affichees (hauteurs.choisir) : [] ou [phrase]."""
    return ["et %d autres stations, sans hausse plus forte" % t["autres"]] if t.get("autres") else []


def rangees_hauteurs(page, h):
    """Sous la ligne Crues, pendant une vigilance : hauteurs et tendance sur
    6 h aux stations de chaque troncon en vigilance (Hub'Eau)."""
    if not h.ok:
        page.t("  Hauteurs d'eau : n.d.")
        return [rangee("Hauteurs d’eau", "Hub’Eau · hauteurs n.d.", [etiquette_niveau(None)], GRIS_PALE)]
    rangees = []
    for t in h.detail["troncons"]:
        morceaux = []
        for s in t["stations"]:
            if s.get("hauteur_m") is None:
                morceaux.append("%s n.d." % s["nom"])
                continue
            tendance = s["tendance"] or "tendance n.d."
            ecart = "" if s["ecart_cm"] is None else " (%s cm en 6 h)" % (
                "0" if round(s["ecart_cm"]) == 0 else ("+" if s["ecart_cm"] > 0 else "") + nombre(s["ecart_cm"], 0))
            morceaux.append("%s %s m, %s%s, %s" % (s["nom"], nombre(s["hauteur_m"], 2), tendance, ecart,
                                                   heure(s["heure"])))
        morceaux += autres_stations(t)
        precision = "Hub’Eau · " + " · ".join(morceaux)
        rangees.append(rangee("Hauteurs d’eau, " + t["nom"], precision, [etiquette_niveau(t["niveau"])],
                              COULEURS[t["niveau"]][0]))
        page.t("  Hauteurs d'eau, %s (%s) : %s" % (t["nom"], NOMS_NIVEAUX[t["niveau"]], " ; ".join(morceaux)))
    return rangees


def evolution(actuel, avant, mention):
    """Etiquette grise, avec un triangle rouge en hausse, vert en baisse."""
    if avant is None:
        return etiquette("veille : n.d."), "veille : n.d."
    if actuel == avant:
        return etiquette("= " + mention[0]), "= " + mention[0]
    texte = "%d %s" % (abs(actuel - avant), mention[1])
    return (etiquette(fleche(signe(actuel, avant)) + texte, CARTE, ENCRE),
            ("▲ " if actuel > avant else "▼ ") + texte)


def bloc_antennes(page, b):
    r = b["resultats"]["antennes"]
    if r.statut == SANS_OBJET:
        return
    if not r.ok:
        page.section("Antennes mobiles", "Arcep")
        page.h(ligne(table(rangee("Sites hors service", "Arcep · donnée non reçue ce matin",
                                  [etiquette_niveau(None)], GRIS_PALE))))
        page.t("- n.d.")
        return
    d = r.detail
    quand = ("situation de la veille, 11 h" if d["date"] == b["jour"] - timedelta(days=1)
             else "situation du jour, 11 h" if d["date"] == b["jour"] else "situation du %s, 11 h" % jour_mois(d["date"]))
    page.section("Antennes mobiles", "Arcep, " + quand)
    pastille, texte_evolution = evolution(d["total"], d["avant"], ("comme le jour précédent", "en un jour"))
    total = pluriel(d["total"], "site hors service", "sites hors service") if d["total"] else "aucun site hors service"
    complement = []
    if d["total"]:
        complement = ["voix et SMS coupés : %d" % d["voix"], "données mobiles coupées : %d" % d["data"],
                      "pannes : %d, maintenance : %d" % (d["incidents"], d["maintenance"])]
    page.h('<tr><td style="padding:12px 5px 4px;font-family:%s;font-size:14px;line-height:22px;color:%s;">'
           '<b>%s</b> dans le département&nbsp; %s%s</td></tr>'
           % (POLICE, ENCRE, majuscule(total), pastille,
              '<div style="font-size:11px;line-height:16px;color:%s;">%s</div>' % (GRIS, " · ".join(complement))
              if complement else ""))
    page.t("%s dans le département (%s)" % (majuscule(total), texte_evolution), *(["  " + " ; ".join(complement)] if complement else []))
    if d["total"] or d["avant"]:
        rangees = [entetes_colonnes("Sites", "Jour préc.")]
        for nom, n, avant in d["operateurs"]:
            rangees.append(rangee(nom, "", [fleche(signe(n, avant) or None) + "<b>%d</b>" % n, "n.d." if avant is None else str(avant)], largeur=80))
            page.t("- %s : %d (jour précédent : %s)" % (nom, n, "n.d." if avant is None else avant))
        page.h(ligne(table("".join(rangees)), "0 5px 0"))
    if d["communes"]:
        liste = ", ".join("%s (%d)" % c for c in d["communes"])
        page.h(note("Communes les plus touchées : " + ech(liste)))
        page.t("Communes les plus touchées : " + liste)


def bloc_sante(page, b):
    r = b["resultats"]["sante"]
    if r.statut == SANS_OBJET:
        return
    if not r.ok:
        page.section("Santé", "Santé publique France, mise à jour hebdomadaire")
        page.h(ligne(table(rangee("Surveillance des épidémies", "Odissé · donnée non reçue ce matin",
                                  [etiquette_niveau(None)], GRIS_PALE))))
        page.t("- n.d.")
        return
    d = r.detail
    debut = (("1er" if d["lundi"].day == 1 else d["lundi"].day) if d["lundi"].month == d["dimanche"].month
             else jour_mois(d["lundi"]))
    semaine = "semaine %d, du %s au %s" % (d["semaine"], debut, jour_mois(d["dimanche"]))
    vue = b.get("sante_vue_le")
    if vue:         # deja presentee un autre jour : simple rappel
        # Donnees publiees le mercredi apres-midi, donc lues le jeudi matin.
        suivante = d["lundi"] + timedelta(days=17)
        rappel = "Pas de nouveaux chiffres ce matin. Les derniers (%s) figurent dans le bulletin du %s %s." % (
            semaine, JOURS[vue.weekday()], jour_mois(vue))
        rappel += (" Prochaine mise à jour attendue le %s %s." % (JOURS[suivante.weekday()], jour_mois(suivante))
                   if suivante > b["jour"] else " La mise à jour suivante est attendue.")
        page.section("Santé", "Santé publique France, mise à jour hebdomadaire")
        page.h(note(insec(ech(rappel))))
        page.t(rappel)
        return
    source = "Santé publique France"
    page.section("Santé", source, entete=True)
    page.h(ligne(table('<tr><td bgcolor="%s" style="background:%s;border-radius:10px;padding:8px 12px;font-family:%s;'
                       'font-size:13px;line-height:18px;color:#FFFFFF;"><b>Mise à jour de la semaine</b> · %s</td></tr>'
                       % (BLEU, BLEU, POLICE, insec(ech(semaine)))), "8px 5px 2px"))
    page.t("MISE A JOUR DE LA SEMAINE : " + semaine)

    def cellule(valeur, avant, sens):
        if valeur is None:
            return "n.d.", "n.d."
        symbole = {1: "▲ ", -1: "▼ ", 0: "= ", None: ""}[sens]
        # Sous 1 %, deux decimales : sinon l'evolution ne se lit plus.
        def part(x):
            return nombre(x, 2 if 0 < x < 1 else 1)
        ancien = "n.d." if avant is None else "%s %%" % part(avant)
        html = ('<b>%s&nbsp;%%</b><div style="font-size:11px;line-height:15px;color:%s;">%s%s</div>'
                % (part(valeur), GRIS, fleche(sens),
                   "préc. " + ancien.replace(" ", "&nbsp;")))
        return html, "%s %% (%ssemaine précédente %s)" % (part(valeur), symbole, ancien)
    colonnes = ["Urgences"] + (["SOS<br>Médecins"] if d["sos"] else [])
    rangees = [entetes_colonnes(*colonnes, gauche=source)]
    for l in d["lignes"]:
        urgences = cellule(l["urgences"], l["urgences_avant"], l["tendance_urgences"])
        sos = cellule(l["sos"], l["sos_avant"], l["tendance_sos"])
        rangees.append(rangee(l["libelle"], l["precision"], [urgences[0]] + ([sos[0]] if d["sos"] else []), largeur=96))
        page.t("- %s, %s : urgences %s%s" % (l["libelle"], l["precision"], urgences[1],
                                             " ; SOS Médecins %s" % sos[1] if d["sos"] else ""))
    page.h(ligne(table("".join(rangees))))
    lecture = ("Part des passages aux urgences%s ayant ce diagnostic, dans le département. « préc. » : semaine précédente ; « = » : moins de 10 %% "
               "d’écart." % (" et des actes SOS Médecins" if d["sos"] else ""))
    page.h(note(insec(lecture)))
    page.t(lecture)


def carburants_absents(page, nom, libelle):
    page.section(nom)
    page.h(ligne(table(rangee(libelle, "prix-carburants.gouv.fr · relevé du jour non reçu",
                              [etiquette_niveau(None)], GRIS_PALE))))
    page.t("- n.d.")


def bloc_prix(page, b):
    r = b["resultats"]["carburants"]
    if r.statut == SANS_OBJET:
        return None
    if not r.ok:
        return carburants_absents(page, "Prix des carburants", "Prix moyens")
    source = "prix-carburants.gouv.fr · relevé du jour"
    page.section("Prix des carburants", source, entete=True)
    rangees = [entetes_colonnes("Prix moyen", "Sur 30 jours", gauche=source)]
    for l in r.detail["lignes"]:
        prix, ecart = "n.d." if l["prix"] is None else "%s €" % nombre(l["prix"], 3), l["variation"]
        sens = None if ecart is None else 0 if abs(ecart) < 0.05 else 1 if ecart > 0 else -1
        sur30 = "n.d." if sens is None else "stable" if not sens else "%s%s %%" % ("+" if sens > 0 else "", nombre(ecart, 1))
        rangees.append(rangee(l["libelle"], "", ["<b>%s</b>" % insec(prix), fleche(sens or None) + insec(sur30)], largeur=96))
        page.t("- %s : %s ; sur 30 jours : %s" % (l["libelle"], prix, sur30))
    page.h(ligne(table("".join(rangees))))


def bloc_ruptures(page, b):
    r = b["resultats"]["carburants"]
    if r.statut == SANS_OBJET:
        return None
    if not r.ok:
        return carburants_absents(page, "Ruptures de carburant", "Stations en rupture")
    source = "prix-carburants.gouv.fr · relevé du jour"
    page.section("Ruptures de carburant", source, entete=True)
    rangees = [entetes_colonnes("Stations", "Part", gauche=source)]
    for l in r.detail["lignes"]:
        n, veille = l["ruptures"], l["ruptures_veille"]
        if n is None:
            stations, part, texte = "n.d.", "n.d.", "n.d."
        else:
            part = "%s %%" % nombre(l["taux"] or 0, 1)
            hier = "hier : n.d." if veille is None else "hier : %d" % veille
            stations = '<b>%d</b> sur %d<div style="font-size:11px;line-height:15px;color:%s;">%s%s</div>' % (
                n, l["stations"], GRIS, fleche(signe(n, veille)), insec(hier))
            texte = "%d sur %d (%s), %s" % (n, l["stations"], part, hier)
        rangees.append(rangee(l["libelle"], "stations en rupture", [stations, "<b>%s</b>" % insec(part)], largeur=96))
        page.t("- %s, stations en rupture : %s" % (l["libelle"], texte))
    page.h(ligne(table("".join(rangees))))


NOMS_SOURCES = {"vigilance": "vigilance météo", "temperatures": "températures", "crues": "crues",
                "routes": "routes nationales", "air": "pollution de l’air", "electricite": "électricité",
                "eau": "restrictions d’eau", "forets": "feux de forêt", "antennes": "antennes mobiles",
                "sante": "santé", "carburants": "carburants", "observations": "dernières 24 h",
                "uv": "indice UV", "teleray": "radioactivité ambiante", "ecogaz": "gaz", "avalanches": "avalanches",
                "mer": "mer et littoral", "canicule": "canicule", "seismes": "séismes", "cyclones": "cyclones",
                "volcans": "volcans"}


def sources_et_heures(b):
    r, jour = b["resultats"], b["jour"]
    modele = [("vigilance", "Météo-France, vigilance : %s"), ("temperatures", "Météo-France, modèle AROME : %s"),
              ("crues", "Vigicrues : %s"), ("routes", "Bison Futé : %s"),
              ("air", "Atmo France et les Associations agréées de surveillance de la qualité de l’air (licence ODbL) : %s"),
              ("electricite", "RTE Ecowatt : %s"), ("eau", "VigiEau : %s"), ("forets", "Météo des forêts : %s"),
              ("antennes", "Arcep : %s"), ("sante", "Santé publique France, Odissé (OSCOUR, SOS Médecins) : %s"),
              ("carburants", "prix-carburants.gouv.fr, flux national des prix : %s"),
              ("observations", "Météo-France, observations des dernières 24 h : %s"),
              ("uv", "Météo-France, indice UV : %s"), ("avalanches", "Météo-France, risque d’avalanche : %s"),
              ("mer", "Météo-France, vagues%s et rafales : %%s" % ("" if outre_mer(b) else ", surcotes")), ("canicule", "Météo-France, modèle ARPEGE : %s")]
    morceaux = []
    for cle, texte in modele:
        x = r[cle]
        if x.statut == SANS_OBJET:
            continue
        if cle == "uv" and x.ok:
            morceaux.append(texte % ("prévision du réseau de %s" % heure_source(x.heure, jour)))
            continue
        if x.statut == HORS_SAISON:
            quand = "hors saison"
        elif not x.ok or x.detail.get("secours"):
            quand = "n.d."
        elif cle == "sante":
            quand = "semaine %d" % x.detail["semaine"]
        elif x.heure is None:
            quand = "consulté à %s" % heure(b["maintenant"])
        else:
            quand = heure_source(x.heure, jour)
        morceaux.append(texte % quand)
        if cle == "crues" and b.get("hauteurs") is not None:
            h = b["hauteurs"]
            morceaux.append("Hub’Eau, hydrométrie : %s" % (heure_source(h.heure, jour) if h.ok else "n.d."))
    # Alarmes silencieuses : toujours citees, avec l'heure de lecture ou
    # « non lu », pour qu'une panne se voie.
    lecture = "lu à %s" % heure(b["maintenant"])
    t = r["teleray"]
    balises = [x["nom"] for x in b["parametres"].get("balises_teleray") or []]
    balises = ", ".join(balises) if len(balises) <= 8 else "%d balises" % len(balises)
    if t.statut != SANS_OBJET:
        morceaux.append("ASNR, réseau Téléray%s : %s" % (
            " (%s)" % balises if balises else "",
            ("%s, dernière mesure %s" % (lecture, heure_source(t.heure, jour)) if t.heure else lecture)
            if t.ok else "non lu"))
    if r["ecogaz"].statut != SANS_OBJET:
        morceaux.append("Ecogaz (GRTgaz, Teréga, via ODRÉ) : %s" % (lecture if r["ecogaz"].ok else "non lu"))
    # Seismes, cyclones, volcans : listes consultees au moment du bulletin.
    for cle, nom in (("seismes", "%s, séismes" % seismes.CATALOGUES[b["parametres"]["seismes"]["catalogue"]][1]),
                     ("cyclones", "%s, cyclones" % (b["parametres"].get("cyclones") or {}).get("nom")),
                     ("volcans", ", ".join(v["observatoire"] for v in b["parametres"].get("volcans") or []) + ", volcan")):
        if r[cle].statut != SANS_OBJET:
            morceaux.append("%s : %s" % (nom, lecture if r[cle].ok else "non lu"))
    return " · ".join(morceaux)


def pied(page, b):
    p = b["parametres"]
    blocs = [
        "Sources et heure des données : %s." % sources_et_heures(b),
        "Tous les risques suivis figurent chaque jour. « Hors saison » : la source ne publie pas à cette période de "
        "l’année ; la rubrique reprend d’elle-même à sa réouverture. « n.d. » : donnée attendue mais non reçue ce matin.",
        "Document d’information établi automatiquement à partir de données publiques ouvertes. Il ne remplace pas les "
        "canaux officiels de vigilance et d’alerte : une vigilance émise après %s n’y figure que le lendemain."
        % heure(b["maintenant"].replace(minute=0))]
    fin = "Pour ne plus recevoir ce bulletin, répondez simplement à ce message."
    signature = " · ".join(x for x in (p["signature"].replace("'", "’"), p["mention"]) if x)
    page.t("", "-" * 40, *[x for bloc in blocs for x in (bloc, "")], signature, fin)
    return ('<tr><td class="vc-bord" style="padding:16px 26px 0;font-family:%s;font-size:11px;line-height:17px;color:%s;">'
            '%s<br><br><span style="color:%s;">%s</span><br>%s</td></tr>'
            % (POLICE, GRIS, "<br><br>".join(insec(ech(x)) for x in blocs), ARDOISE, ech(signature), fin))


def apercu(b):
    """Ligne affichee dans la boite de reception, sous l'objet."""
    v = b["resultats"]["vigilance"]
    if not v.ok:
        return "Vigilance météo non reçue ce matin : consulter vigilance.meteofrance.fr"
    points = points_attention(b)
    debut = ("Vigilance %s %s" % (VIGILANCES[v.niveau or 0],
                                  "en cours" if outre_mer(b) else "aujourd’hui")) + (
        " (%s)" % libelles_vigilance(v, "aujourdhui")[0] if v.niveau else "")
    autres = [t for _, t in points if not t.startswith("vigilance ")]
    return " · ".join([debut] + autres[:2]) if autres else debut + " · autres risques : RAS"


def construire(b, essai=False, simulation=False):
    """Renvoie (html, texte). simulation : bandeau rouge en tete."""
    p, page = b["parametres"], Page()
    titre_bulletin = "Veille sécurité civile %s" % p["departement"]
    if simulation:
        page.t(SIMULATION.upper(), "")
    page.t(titre_bulletin.upper(), "%s - point de situation quotidien" % p["nom"],
           "%s, %s" % (majuscule(date_longue(b["jour"])), heure(b["maintenant"])))
    if not b["resultats"]["vigilance"].ok:
        alerte = ("Vigilance météo indisponible : la carte de Météo-France n’a pas été reçue ce matin. "
                  "Consultez directement ")
        page.h(ligne(table('<tr><td bgcolor="%s" style="background:%s;border-radius:12px;padding:12px 14px;font-family:%s;'
                           'font-size:14px;line-height:20px;color:#FFFFFF;"><b>%s<a href="%s" style="color:#FFFFFF;">'
                           'vigilance.meteofrance.fr</a>.</b></td></tr>' % (ENCRE, ENCRE, POLICE, alerte, SITE_VIGILANCE)),
                     "0 5px 18px"))
        page.t("", "ATTENTION : " + alerte + SITE_VIGILANCE)
    for nom, bloc in BLOCS:
        repere = len(page.html), len(page.texte)
        try:
            bloc(page, b)
        except Exception as err:        # une rubrique ne bloque jamais les autres
            if essai:
                raise
            b.setdefault("incidents", []).append("%s : %s" % (nom, type(err).__name__))
            del page.html[repere[0]:], page.texte[repere[1]:]
            page.section(nom, "n.d.")
            page.h(note("Rubrique non disponible ce matin."))
            page.t("- n.d.")
    bas = pied(page, b)
    bandeau = ('<tr><td style="border:2px dashed %s;border-radius:12px;padding:8px 14px;font-family:%s;font-size:12px;'
               'line-height:18px;font-weight:700;letter-spacing:1px;color:%s;text-align:center;text-transform:uppercase;">'
               'Essai · données réelles</td></tr><tr><td style="font-size:1px;line-height:10px;">&nbsp;</td></tr>'
               % (GRIS, POLICE, ARDOISE)) if essai and not simulation else ""
    if simulation:
        bandeau = ('<tr><td bgcolor="%s" style="background:%s;border-radius:12px;padding:12px 14px;font-family:%s;'
                   'font-size:15px;line-height:21px;font-weight:700;letter-spacing:1px;color:#FFFFFF;text-align:center;'
                   'text-transform:uppercase;">%s</td></tr><tr><td style="font-size:1px;line-height:10px;">&nbsp;</td></tr>'
                   % (COULEURS[3][0], COULEURS[3][0], POLICE, ech(SIMULATION)))
    html = GABARIT % {
        "titre": ech("%s · %s" % (titre_bulletin, date_longue(b["jour"]))), "apercu": ech(apercu(b)),
        "bandeau": bandeau, "surtitre": ech("%s · point de situation quotidien" % p["nom"]),
        "nom": ech(titre_bulletin), "date": "%s · %s" % (majuscule(date_longue(b["jour"])), insec(heure(b["maintenant"]))),
        "contenu": "\n".join(page.html), "pied": bas, "fond": FOND, "bleu": BLEU, "pale": BLEU_PALE,
        "lavande": LAVANDE, "police": POLICE}
    return html, "\n".join(page.texte).strip() + "\n"


SIMULATION = "Simulation – données fictives, ne pas diffuser"

BLOCS = [("Vigilance météo du département", bloc_essentiel), ("Vigilance par phénomène", bloc_vigilance),
         ("Avalanches", bloc_avalanches), ("Mer et littoral", bloc_mer), ("Canicule, suivi détaillé", bloc_canicule),
         ("Autres risques suivis", bloc_autres), ("Routes nationales", bloc_routes),
         ("Antennes mobiles", bloc_antennes), ("Prix des carburants", bloc_prix),
         ("Ruptures de carburant", bloc_ruptures), ("Santé", bloc_sante)]

GABARIT = """<!DOCTYPE html>
<html lang="fr" xmlns:o="urn:schemas-microsoft-com:office:office"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="x-apple-disable-message-reformatting">
<meta name="format-detection" content="telephone=no,date=no,address=no,email=no,url=no">
<meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light">
<title>%(titre)s</title>
<!--[if mso]><xml><o:OfficeDocumentSettings><o:PixelsPerInch>96</o:PixelsPerInch></o:OfficeDocumentSettings></xml>
<style>body,table,td,div,span,b{font-family:Arial,Helvetica,sans-serif !important;}</style><![endif]-->
<style>
@media only screen and (max-width:400px){
.vc-marge{padding-left:6px !important;padding-right:6px !important;}
.vc-carte{padding-left:14px !important;padding-right:14px !important;}
.vc-bord{padding-left:18px !important;padding-right:18px !important;}
.vc-boite{padding-left:12px !important;padding-right:12px !important;}
.vc-titre{font-size:25px !important;line-height:31px !important;}
}
@media only screen and (max-width:350px){
.vc-prix{font-size:26px !important;line-height:34px !important;}
.vc-valeur{font-size:13px !important;padding-left:5px !important;}
}
</style>
<style>a[x-apple-data-detectors]{color:inherit !important;text-decoration:none !important;}</style>
</head>
<body style="margin:0;padding:0;background:%(fond)s;">
<div style="display:none;max-height:0;overflow:hidden;mso-hide:all;font-size:1px;line-height:1px;color:%(fond)s;opacity:0;">%(apercu)s</div>
<table role="presentation" width="100%%" cellpadding="0" cellspacing="0" border="0" bgcolor="%(fond)s" style="background:%(fond)s;">
<tr><td class="vc-marge" align="center" style="padding:20px 10px 28px;">
<!--[if mso]><table role="presentation" width="640" align="center" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->
<table role="presentation" width="100%%" cellpadding="0" cellspacing="0" border="0" style="max-width:640px;width:100%%;">
%(bandeau)s
<tr><td class="vc-bord" bgcolor="%(bleu)s" style="background:%(bleu)s;border-radius:16px 16px 0 0;padding:22px 26px 20px;font-family:%(police)s;">
<div style="font-size:11px;line-height:16px;font-weight:700;letter-spacing:2px;text-transform:uppercase;color:%(pale)s;">%(surtitre)s</div>
<div class="vc-titre" style="font-size:30px;line-height:36px;font-weight:700;color:#FFFFFF;padding-top:4px;">%(nom)s</div>
<div style="font-size:14px;line-height:20px;color:%(pale)s;">%(date)s</div></td></tr>
<tr><td height="5" bgcolor="%(lavande)s" style="background:%(lavande)s;font-size:5px;line-height:5px;mso-line-height-rule:exactly;">&nbsp;</td></tr>
<tr><td class="vc-carte" bgcolor="#FFFFFF" style="background:#FFFFFF;border-radius:0 0 16px 16px;padding:24px 21px 26px;">
<table role="presentation" width="100%%" cellpadding="0" cellspacing="0" border="0">
%(contenu)s
</table></td></tr>
%(pied)s
</table>
<!--[if mso]></td></tr></table><![endif]-->
</td></tr></table>
</body></html>
"""
