# -*- coding: utf-8 -*-
"""Bulletin sécurité civile aux couleurs de Valtod. Reçoit le même objet `b` que mise_en_page.construire()."""
import re
from datetime import timedelta
import mise_en_page as A                      # ancienne mise en page : on réutilise ses fonctions de fond (points, sources, dates)
from . import commun as H
from . import images as I
from .commun import BLEU, FILET, GRIS, MARINE, NB, TEINTE, cellule, ech, gris, libelle, maj, police, tendance
from sources import avalanches
from sources.commun import GRAVITE, HORS_SAISON, ND, SANS_OBJET, VIGILANCES, nombre, pluriel
ins = lambda t: A.insec(ech(t))
fort = lambda t: '<span style="font-weight:600;">%s</span>' % t
TAILLE_MAX = 100 * 1024


def lieu(t): return re.sub(r", commune de (.+)$", r" (\1)", t)
def absente(nom): return H.table("<tr>%s%s</tr>" % (libelle(nom, "donnée non reçue ce matin"), cellule("n.d.", 60, couleur=GRIS)))


# ---------------------------------------------------------------- haut du bulletin
def bloc_tuiles(b, img, style="horizon"):
    v, blocs = b["resultats"]["vigilance"], []
    for nom, cle, vide in A.tuiles_vigilance(b):
        p = v.detail.get(cle) if v.ok else None
        if p is None: n, alt, t, fond, encre = None, "donnée non reçue", 'Donnée non reçue, voir <a href="%s" style="color:%s;">vigilance.meteofrance.fr</a>' % (A.SITE_VIGILANCE, BLEU), TEINTE, GRIS
        else:
            n = p["niveau"]; noms, horaires = A.libelles_vigilance(v, cle) if n else (vide, ""); alt = "vigilance " + VIGILANCES[n]
            t = ("<span class=\"ph\" style=\"font-size:%dpx;line-height:25px;font-weight:600;\">%s</span>" % (20 if n else 17, ins(maj(noms)))) + ((" %s" if A.outre_mer(b) else ' <span style="white-space:nowrap;">%s</span>') % ins(horaires) if horaires else ""); fond, encre = H.CASES[n]
        blocs.append((img.balise("vigilance-" + cle, lambda nom=nom, n=n, k=len(blocs): I.tuile_vigilance(nom, n, style=style, filet=not k, graine=11 + k), "%s : %s" % (nom, alt), 340, "vigilance-%s-%s" % (cle, "nd" if n is None else n)), H.legende(t, fond, encre, filet=not blocs, haut=9, nue=True)))
    return H.tuiles(*blocs, img)


def bloc_attention(b, points):
    """Points d'attention : panneau clair sous les tuiles, grand chiffre à gauche. Le carré donne le niveau ; bleu pour les sujets sans échelle."""
    manque = any(x.statut == ND for x in b["resultats"].values())
    chiffre = '<span class="nb" style="%s">%d</span><br class="x"> %s' % (police(46, 46, 600), len(points), "points d’attention" if len(points) > 1 else "point d’attention")
    if points:
        corps = H.table("".join('<tr><td width="20" valign="top" style="%spadding:3px 0;">%s</td><td style="%spadding:3px 0;">%s</td></tr>' % (
            police(16, 21), H.carre(H.CARRES[n] if n else BLEU), police(15, 21, 600 if n else 400), ins(maj(lieu(t)))) for n, t in points))
    else: chiffre = "Aucun point d’attention"; corps = '<div style="%s">%s</div>' % (police(15, 21), "Dans les données reçues ce matin." if manque else "Rien à signaler ce matin.")
    place = "top" if len(points) > 2 else "middle"
    return '<tr><td bgcolor="%s" style="background:%s;">%s</td></tr>\n' % (TEINTE, TEINTE, H.table(
        '<tr><td class="a" width="150" valign="%s" style="%spadding:14px 0 16px %dpx;">%s</td><td class="l" valign="%s" style="padding:14px %dpx 16px 20px;">%s</td></tr>' % (place, police(17, 22, 600), H.M, chiffre, place, H.M, corps)))


# ---------------------------------------------------------------- météo
def bloc_phenomenes(b):
    v = b["resultats"]["vigilance"]
    if not v.ok: return H.sous_section("Vigilance par phénomène", "carte Météo-France non reçue") + H.note('À consulter sur <a href="%s" style="color:%s;">vigilance.meteofrance.fr</a>.' % (A.SITE_VIGILANCE, BLEU))
    quand = "carte Météo-France " + ("de %s" % A.heure(v.heure) if v.heure.date() == b["jour"] else A.heure_source(v.heure, b["jour"])); hors = []
    lignes = [H.entete([("", None, "left", 400)] + ([("en cours", 90, "center", 400)] if A.outre_mer(b) else [("aujourd’hui", 90, "center", 400), ("demain", 74, "center", 400)]))]
    for l in v.detail["lignes"]:
        if l["hors_saison"]: hors.append("%s (%s)" % (l["libelle"].lower(), A.periode_saison(l["periode"]))); continue
        lignes.append("<tr>%s%s</tr>" % (libelle(ech(l["libelle"]), ins(l["horaires"])), "".join(H.case_niveau(n, w) for n, w in zip(l["niveaux"], (88, 72)))))
    sens = "<br>".join("%s %s%s: %s" % (H.carre(H.CARRES[i]), H.NOMS[i], NB, A.SENS_NIVEAUX[i]) for i in A.niveaux_expliques(b))
    return H.sous_section("Vigilance par phénomène", ins(quand)) + H.table("".join(lignes)) + H.note(sens) + (H.note("Hors saison : %s." % ins(", ".join(hors)), 3) if hors else "")


def bloc_texte_meteo(b):
    """Extrait du bulletin de Météo-France : pleine largeur, seulement les jours de vigilance."""
    v = b["resultats"]["vigilance"]
    if not v.ok: return ""
    st, haut = v.detail["texte_statut"], max(p["niveau"] for p in (v.detail["aujourdhui"], v.detail["demain"]) if p)
    t = ins(v.detail["texte"]) if st == "ok" else "Non reçu ce matin." if st == "n.d." else "Aucun bulletin de suivi publié pour le %s." % ("territoire" if A.outre_mer(b) else "département") if haut else ""
    return H.rangee('<div style="%sbackground:%s;padding:10px 16px 11px;">%s %s</div>' % (police(15, 21), TEINTE, fort("Bulletin de Météo-France."), t), 16) if t else ""


def bloc_temperatures(b):
    t, j = b["resultats"]["temperatures"], b["jour"]; demain = j + timedelta(days=1); nuit = "%s au %s" % (("1er" if j.day == 1 else j.day) if demain.month == j.month else A.jour_mois(j), A.jour_mois(demain))
    if not t.ok: return H.sous_section("Températures prévues", "Météo-France") + absente("Températures")
    nom, precision = ("Températures maximales", "prévues aujourd’hui, Météo-France") if t.detail["maximales"] else ("Températures minimales", "prévues cette nuit, du %s" % nuit)
    return H.sous_section(nom, precision) + H.table("".join("<tr>%s%s</tr>" % (libelle(ech(p["nom"]) + (" " + gris(ins(p["altitude"])) if p["altitude"] else "")), cellule(ins("%s °C" % nombre(p["valeur"], 0)), 56, graisse=600)) for p in t.detail["points"]))


def bloc_24h(b):
    o = b["resultats"]["observations"]
    if not o.ok: return H.sous_section("Dernières 24 heures", "Météo-France, observations") + absente("Pluie, rafales, neige")
    d = o.detail; l = [("Pluie, cumul le plus fort", d.get("pluie"), lambda v: "%s mm" % nombre(v)), ("Rafale la plus forte", d.get("rafale"), lambda v: "%d km/h" % round(v))]
    if A.neige_suivie(b): l.append(("Neige fraîche, plus forte hausse", d.get("neige"), lambda v: "%d cm" % round(v) if round(v) else "aucune"))
    return H.sous_section("Dernières 24 heures", ins("Météo-France, %s, jusqu’à %s" % (pluriel(d.get("stations") or 0, "station"), A.heure(o.heure)))) + H.table(
        "".join("<tr>%s%s</tr>" % (libelle(n, ech(lieu(x["station"])) if x else ""), cellule(ins(f(x["valeur"])) if x else "n.d.", 66, graisse=600)) for n, x, f in l))


# ---------------------------------------------------------------- risques locaux : chiffres sans couleur de vigilance
def sur_telephone(html, colonnes):
    """Rangée de tableau dont le nom passe au-dessus de ses chiffres sur téléphone."""
    return html.replace("<tr>", '<tr class="w w%d">' % colonnes).replace("<td", '<td class="f"', 1).replace('class="f" class="b"', 'class="f b"')


def intitules(cellules, colonnes):
    """Ligne d'intitulés des tableaux de risques locaux. Sur téléphone, un premier intitulé vide disparaît."""
    t = sur_telephone(H.entete(cellules).replace('</td><td class="b"', '</td><td class="k b"'), colonnes)
    return t if cellules[0][0] else t.replace('class="f b"', 'class="f b x"', 1)


def valeur(t, largeur, sous="", fort_=False, classe="k", align="right"):
    return cellule(t, largeur, align=align, graisse=600 if fort_ else 400, sous=sous).replace("<td", '<td class="%s"' % classe, 1)


def risque_avalanche(n, largeur):
    """Chiffre de l'échelle européenne ; fond marine à partir de 4 (fort)."""
    if n is None: c = H.case_niveau(None, largeur)
    else: c = H.case("%d %s" % (n, avalanches.NIVEAUX[n]), MARINE if n >= 4 else TEINTE, "#FFFFFF" if n >= 4 else MARINE, largeur, 600 if n >= 3 else 400)
    return c.replace("<td", '<td class="k v"', 1)


def bloc_avalanches(b):
    r = b["resultats"]["avalanches"]
    if not A.rubrique_visible(b, "avalanches"): return ""
    if not r.ok: return H.rangee(H.titre("Avalanches", "Météo-France, risque par massif") + absente("Risque d’avalanche"), 30)
    (c1, c2), lignes = A.lignes_avalanches(b)
    t = intitules([("massif", None, "left", 400), (c1, 92, "center", 400), (c2, 92, "center", 400), ("neige prévue", 124, "right", 400)], 3)
    for l in lignes:
        neige = ins(l["neige"]) + (" " + gris(ins(l["neige_jour"]), 14) if l["neige_jour"] else "")
        t += sur_telephone("<tr>%s%s%s%s</tr>" % (libelle(ech(l["nom"]), ins(l["precision"])), risque_avalanche(l["risque"], 90), risque_avalanche(l["demain"], 90), valeur(neige, 124)), 3)
    return H.rangee(H.titre("Avalanches", ins("Météo-France, risque par massif, %s" % A.heure_source(r.heure, b["jour"]))) + H.table(t) + H.note(ins(A.note_avalanches(b))), 30)


def bloc_mer(b):
    r = b["resultats"]["mer"]
    if not A.rubrique_visible(b, "mer"): return ""
    if not r.ok: return H.rangee(H.titre("Mer et littoral", "Météo-France, prochaines 24 heures") + absente("Vagues, surcote, rafales"), 30)
    noms = [A.COLONNES_MER[c] for c in r.detail["colonnes"]]; w = 106
    t = intitules([("", None, "left", 400)] + [(n, w, "right", 400) for n in noms], len(noms))
    for nom, precision, cases in A.lignes_mer(b):
        t += sur_telephone("<tr>%s%s</tr>" % (libelle(ech(nom), ins(precision)), "".join(valeur(H.carre(BLEU) + " " + fort(ins(v)) if haut else ins(v), w, ins(q), True) for v, q, haut in cases)), len(noms))
    return H.rangee(H.titre("Mer et littoral", "Météo-France, prochaines 24 heures") + H.table(t)
                    + H.note('%s <a href="%s" style="color:%s;">%s</a>.' % (ins(A.note_mer(b)), A.MAREES[1], BLEU, A.MAREES[0])), 30)


def bloc_canicule(b):
    r = b["resultats"]["canicule"]
    if not A.rubrique_visible(b, "canicule"): return ""
    if not r.ok: return H.rangee(H.titre("Canicule, suivi détaillé", "Météo-France, modèle ARPEGE") + absente("Températures sur trois jours"), 30)
    colonnes, lignes = A.lignes_canicule(b); w = 84
    t = intitules([("", None, "left", 400)] + [(ech(c), w, "right", 400) for c in colonnes] + [("moyenne", w, "right", 600), ("repère", 70, "right", 400)], 5)
    for nom, temperatures, moyenne, repere, atteint in lignes:
        t += sur_telephone("<tr>%s%s%s%s</tr>" % (libelle(ech(nom)), "".join(valeur(ins(x), w) for x in temperatures), valeur((H.carre(BLEU) + " " if atteint else "") + ins(moyenne), w, fort_=True), valeur('<span style="color:%s;">%s</span>' % (GRIS, ins(repere)), 70)), 5)
    return H.rangee(H.titre("Canicule, suivi détaillé", "Météo-France, modèle ARPEGE") + H.table(t) + H.note(ins(A.note_canicule(b))), 30)


def bloc_autres(b):
    r, lignes, hors = b["resultats"], [], []; phrases = lambda t: ". ".join(maj(x) for x in t.split(" · ")); suite = lambda t: t.split(" · ", 1)[1] if " · " in t else t
    presents = A.autres_presents(b)
    for cle, nom, source in presents:
        x = r[cle]; src = source.split(",")[0]
        if x.statut == HORS_SAISON: m = re.search(r"\bd[eu] .+", suite(x.texte)); hors.append("%s (%s)" % (nom if nom.startswith("Indice") is False else "indice UV", m.group(0) if m else "suspendu")); continue
        if not x.ok: c, detail = H.case_niveau(None, 72), "Donnée non reçue ce matin"
        elif x.niveau is None and cle == "crues": c, detail = H.case("Sans objet", TEINTE, GRIS, 72), phrases(suite(x.texte))
        elif cle in ("seismes", "cyclones", "volcans"): mot, detail = A.risque_neutre(b, cle); detail = maj(detail) + "."; c = H.case(ins(mot), MARINE if A.a_signaler(b, cle) else TEINTE, "#FFFFFF" if A.a_signaler(b, cle) else MARINE, 78)
        elif cle == "uv": c, detail = H.case(maj(x.detail["categorie"]), TEINTE, MARINE, 72), "Indice maximal du jour : " + ", ".join("%s %d (%s)" % (p["nom"], p["valeur"], p["categorie"]) for p in x.detail["points"])
        else: c, detail = H.case_niveau(x.niveau, 72), phrases(suite(x.texte))
        def poser(a, c, d): lignes.append('<tr class="y">%s%s<td class="z" valign="baseline" style="%spadding:6px 0 6px 14px;border-bottom:1px solid %s;">%s</td></tr>' % (libelle(a, largeur=196), c.replace('<td ', '<td class="v" ', 1), police(15, 19), FILET, ins(d)))
        poser("%s %s" % (nom, gris(src)), c, detail)
        if cle == "crues" and b.get("hauteurs") is not None:
            h = b["hauteurs"]
            if not h.ok: poser("Hauteurs d’eau " + gris("Hub’Eau"), H.case_niveau(None, 72), "Donnée non reçue ce matin")
            for t in (h.detail["troncons"] if h.ok else []):
                m = []
                for s in t["stations"]:
                    if s.get("hauteur_m") is None: m.append("%s n.d." % s["nom"]); continue
                    e = "" if s["ecart_cm"] is None else " (%s cm en 6 h)" % ("0" if round(s["ecart_cm"]) == 0 else ("+" if s["ecart_cm"] > 0 else "") + nombre(s["ecart_cm"], 0))
                    m.append("%s %s m, %s%s" % (s["nom"], nombre(s["hauteur_m"], 2), s["tendance"] or "tendance n.d.", e))
                poser("Hauteurs, %s %s" % (ech(t["nom"]), gris("Hub’Eau")), H.case_niveau(t["niveau"], 72), " ; ".join(m + A.autres_stations(t)))
    signales = sum(1 for k, _, _ in presents if A.a_signaler(b, k)); absents = any(r[k].statut == ND for k, _, _ in presents); lien = A.lien_volcan(b)
    resume = "%s à signaler" % pluriel(signales, "point") if signales else "rien à signaler" + (" dans les données reçues" if absents else "")
    volcan = H.note('%s <a href="%s" style="color:%s;">%s</a>.' % (ins(lien[0]), ech(lien[2]), BLEU, ech(lien[1]))) if lien else ""
    return H.rangee(H.titre("Autres risques suivis", resume) + H.table("".join(lignes)) + volcan + (H.note("Hors saison : %s." % ins(", ".join(h[:1].lower() + h[1:] for h in hors))) if hors else ""), 30)


# ---------------------------------------------------------------- réseaux
def bloc_routes(b):
    if b["resultats"]["routes"].statut == SANS_OBJET: return ""
    r, c = b["resultats"]["routes"], b["parametres"].get("routes_departementales"); html = H.titre("Routes nationales", "Bison Futé, réseau national non concédé")
    if not r.ok: html += absente("Événements routiers")
    elif not r.detail["evenements"]: html += H.texte(A.phrase_routes_calmes(r.detail))
    else:
        maxi, ev, l = b["parametres"]["seuils"]["evenements_routiers_affiches"], r.detail["evenements"], []
        for e in ev[:maxi]:
            grave = e["categorie"] != "Travaux"; detail = ech(e["description"]) + (", " + ech(e["precision"]) if e["precision"] else "") + (", " + ins(e["periode"]) if e["periode"] else "")
            l.append("<tr>%s%s</tr>" % (H.case(ech(e["categorie"]), MARINE if grave else TEINTE, "#FFFFFF" if grave else MARINE, 78, 600 if grave else 400).replace("border-left:2px solid #FFFFFF;", ""),
                                        '<td valign="baseline" style="%spadding:6px 0 6px 14px;border-bottom:1px solid %s;">%s %s%s : %s</td>' % (police(15, 20), FILET, fort(ech(" / ".join(e["routes"]) or "Route")), ech(e["lieu"]), ", " + ech(e["sens"]) if e["sens"] else "", detail)))
        html += H.table("".join(l)) + (H.note("Et %s." % pluriel(len(ev) - maxi, "autre événement", "autres événements")) if len(ev) > maxi else "")
    if r.ok and A.phrase_cols(r.detail): html += H.note(ins(A.phrase_cols(r.detail)))
    return H.rangee(html + H.note("Routes départementales : pas de données ouvertes." + (' Voir <a href="%s" style="color:%s;">%s</a>, publié par le Département.' % (ech(c["adresse"]), BLEU, ech(c["libelle"])) if c else ""), 6), 30)


def bloc_antennes(b):
    r = b["resultats"]["antennes"]
    if r.statut == SANS_OBJET: return ""
    if not r.ok: return H.rangee(H.titre("Antennes mobiles hors service", "Arcep") + absente("Sites hors service"), 30)
    d = r.detail; ops = d["operateurs"]; quand = "de la veille" if d["date"] == b["jour"] - timedelta(days=1) else "du jour" if d["date"] == b["jour"] else "du %s" % A.jour_mois(d["date"])
    largeurs = [70] + [max(74, int(len(n) * 8.8) + 17) for n, _, _ in ops]; nd = lambda x: "n.d." if x is None else str(x); val = lambda n, a: str(n) + tendance(A.signe(n, a))
    t = H.entete([("", None, "left", 400), ("total", largeurs[0], "right", 600, 17)] + [(ech(n), w, "right", 400, 17) for (n, _, _), w in zip(ops, largeurs[1:])])
    t += "<tr>%s%s</tr>" % (libelle('Sites<span class="x"> hors service</span>'), "".join(cellule(val(n, a), w, graisse=600) for (n, a), w in zip([(d["total"], d["avant"])] + [(n, a) for _, n, a in ops], largeurs)))
    t += "<tr>%s%s</tr>" % (libelle(gris("Jour précédent")), "".join(cellule(nd(a) + tendance(), w, couleur=GRIS) for a, w in zip([d["avant"]] + [a for _, _, a in ops], largeurs)))
    bas = "Voix et SMS coupés : %d. Données mobiles coupées : %d. Pannes : %d, maintenance : %d." % (d["voix"], d["data"], d["incidents"], d["maintenance"]) if d["total"] else ""
    if d["communes"]: bas += " Communes les plus touchées : %s." % ", ".join("%s (%d)" % c for c in d["communes"])
    return H.rangee(H.titre("Antennes mobiles hors service", ins("Arcep, situation %s à 11 h" % quand)) + H.table(t, 'class="n"') + (H.note(ins(bas)) if bas else ""), 30)


def bloc_carburants(b):
    r, src = b["resultats"]["carburants"], "prix-carburants.gouv.fr, relevé du jour"
    if r.statut == SANS_OBJET: return ""
    if not r.ok: return H.rangee(H.deux(H.titre("Prix des carburants", src, True) + absente("Prix moyens"), H.titre("Ruptures de carburant", src, True) + absente("Stations en rupture")), 30)
    p, q = [H.entete([("", None, "left", 400), ("prix moyen", 86, "right", 400), ("30 jours", 86, "right", 400)])], [H.entete([("", None, "left", 400), ("stations" + tendance(), 90, "right", 400), ("part", 60, "right", 400), ("hier", 44, "right", 400)])]
    for l in r.detail["lignes"]:
        v = l["variation"]; s = None if v is None else 0 if abs(v) < .05 else 1 if v > 0 else -1; n, h = l["ruptures"], l["ruptures_veille"]
        p.append("<tr>%s%s%s</tr>" % (libelle(l["libelle"]), cellule("n.d." if l["prix"] is None else ins("%s €" % nombre(l["prix"], 3)), 86, graisse=600), cellule(H.evolution(s, ins("%s %%" % nombre(abs(v or 0), 1))), 86)))
        q.append("<tr>%s%s%s%s</tr>" % (libelle(l["libelle"]), cellule("n.d." if n is None else "%s sur %d%s" % (fort(n), l["stations"], tendance(A.signe(n, h))), 90, chiffres=False), cellule("n.d." if n is None else ins("%s %%" % nombre(l["taux"] or 0, 1)), 58), cellule("n.d." if h is None else str(h), 44, couleur=GRIS)))
    return H.rangee(H.deux(H.titre("Prix des carburants", src, True) + H.table("".join(p)), H.titre("Ruptures de carburant", src, True) + H.table("".join(q))), 30)


def bloc_sante(b):
    r, src = b["resultats"]["sante"], "Santé publique France, mise à jour hebdomadaire"
    if r.statut == SANS_OBJET: return ""
    if not r.ok: return H.rangee(H.titre("Santé", src) + absente("Surveillance des épidémies"), 30)
    d, vue = r.detail, b.get("sante_vue_le"); jours = "du %s au %s" % (("1er" if d["lundi"].day == 1 else d["lundi"].day) if d["lundi"].month == d["dimanche"].month else A.jour_mois(d["lundi"]), A.jour_mois(d["dimanche"]))
    if vue:
        suiv = d["lundi"] + timedelta(days=17)
        t = "Pas de nouveaux chiffres ce matin. Les derniers (semaine %d, %s) figurent dans le bulletin du %s %s." % (d["semaine"], jours, A.JOURS[vue.weekday()], A.jour_mois(vue)) + (" Prochaine mise à jour attendue le %s %s." % (A.JOURS[suiv.weekday()], A.jour_mois(suiv)) if suiv > b["jour"] else " La mise à jour suivante est attendue.")
        return H.rangee(H.titre("Santé", src) + H.texte(ins(t)), 30)
    part = lambda x: "n.d." if x is None else ("%s %%" % nombre(x, 2 if 0 < x < 1 else 1)).replace(" ", NB); s1, s0 = d["semaine"], (d["lundi"] - timedelta(days=7)).isocalendar()[1]
    bleu = '<td%s align="%s" valign="baseline" bgcolor="%s" style="background:%s;%spadding:7px %dpx 8px;">%s</td>'
    t = '<tr class="w o" bgcolor="%s" style="background:%s;">%%s%%s%%s</tr>' % (BLEU, BLEU) % (bleu % (' class="f"', "left", BLEU, BLEU, police(16, 20, 600, "#FFFFFF"), 8, ins("Nouveaux chiffres %s" % jours)), bleu % (' class="q q1" colspan="2"', "right", BLEU, BLEU, police(16, 20, 600, "#FFFFFF"), 0, "Urgences"),
                             bleu % (' class="q" colspan="2"', "right", BLEU, BLEU, police(16, 20, 600, "#FFFFFF"), 8, "SOS Médecins") if d["sos"] else "")
    sem = lambda n, w, t=False: ("sem.%s%d" % (NB, n) + (tendance() if t else ""), w, "right", 400)
    def quatre(html): html = html.replace('class="f" class="b"', 'class="f b"'); return re.sub(r'<td(?! class="f)( class="b")?', lambda m, k=iter("1234"): '<td class="%sj%s"' % ("b " if m.group(1) else "", next(k)), html)      # une classe par colonne
    t += H.entete([("diagnostic", None, "left", 400), sem(s1, 76, True), sem(s0, 62)] + ([sem(s1, 94, True), sem(s0, 62)] if d["sos"] else [])).replace("<tr>", '<tr class="w">').replace("<td", '<td class="f"', 1)
    t = t[:t.rindex('<tr class="w">')] + quatre(t[t.rindex('<tr class="w">'):])
    for l in d["lignes"]:
        precis = "" if l["precision"] == "tous âges" else " " + gris(ech(l["precision"].replace(" · ", ", "))); c = ""
        for v, a, s, w in ([(l["urgences"], l["urgences_avant"], l["tendance_urgences"], 76)] + ([(l["sos"], l["sos_avant"], l["tendance_sos"], 94)] if d["sos"] else [])): c += cellule(part(v) + tendance(s), w, graisse=600) + cellule(part(a), 62, couleur=GRIS)
        t += '<tr class="w">%s%s</tr>' % (libelle(ech(l["libelle"]) + precis).replace("<td", '<td class="f"', 1), quatre(c))
    return H.rangee(H.titre("Santé", src) + H.table(t) + H.note(ins("Part des passages aux urgences et des actes SOS Médecins ayant ce diagnostic, dans le département ; tous âges sauf mention contraire. Triangle : au moins 10 % d’écart en une semaine.")), 30)


# ---------------------------------------------------------------- pied
COURTS = [("Météo-France, observations des dernières 24 h", "Météo-France, observations"), (r"Atmo France et .*", "Atmo France et AASQA"), (r"Santé publique France.*", "Santé publique France, Odissé"), (r"prix-carburants\.gouv\.fr.*", "prix-carburants.gouv.fr"),
          (r"ASNR, réseau Téléray \((.*)\)", r"ASNR, Téléray (\1)"), (r"Ecogaz .*", "Ecogaz, via ODRÉ")]


def bloc_sources(b):
    """Sources et heures : les données de l'ancien pied, présentées en deux colonnes ; attributions complètes en note."""
    paires = []
    for x in A.sources_et_heures(b).split(" · "):
        nom, h = x.rsplit(" : ", 1)
        for motif, court in COURTS: nom = re.sub("^%s$" % motif, court, nom)
        h = re.sub(r"^prévision du réseau de ", "", h); h = re.sub(r"^(lu|consulté) à .*dernière mesure (.*)$", r"\2", h); h = re.sub(r"^(lu|consulté) à ", "", h); paires.append((nom, h.replace("la veille à", "veille,")))
    ordre = ["Météo-France", "Météo des forêts", "Vigicrues", "Hub", "VigiEau", "Bison", "Atmo", "RTE", "Ecogaz", "ASNR", "BCSF", "USGS", "NHC", "GDACS", "OVS", "OVPF", "Arcep", "Santé", "prix"]
    paires.sort(key=lambda p: next((i for i, o in enumerate(ordre) if p[0].startswith(o)), 99)); m = (len(paires) + 1) // 2; c = "%spadding:3px 0 4px;border-bottom:1px solid %s;"
    col = lambda l: H.table("".join('<tr><td style="%s">%s</td><td align="right" style="%swhite-space:nowrap;">%s</td></tr>' % (c % (police(13, 17), FILET), ins(a), c % (police(13, 17, 400, GRIS), FILET), ins(h)) for a, h in l))
    return H.deux(col(paires[:m]), col(paires[m:])).replace('class="c s"', 'class="c"')


def attributions(b):
    """Mentions dues aux producteurs, pour les seules sources lues dans ce territoire."""
    la = lambda cle: b["resultats"][cle].statut != SANS_OBJET; t = []
    if la("air"): t.append("Qualité de l’air : Atmo France et les Associations agréées de surveillance de la qualité de l’air (AASQA), licence ODbL.")
    if la("sante"): t.append("Santé : réseaux OSCOUR et SOS Médecins.")
    if la("seismes"): t.append("Séismes : " + ("BCSF-Rénass (CNRS, Université de Strasbourg), licence CC BY 4.0%s." % (", avec l’IPGP pour les Antilles" if A.outre_mer(b) else "") if b["parametres"]["seismes"]["catalogue"] == "renass" else "USGS, service géologique des États-Unis."))
    if la("cyclones"): t.append("Cyclones : %s ; à titre indicatif, la vigilance de Météo-France reste la référence." % b["parametres"]["cyclones"]["libelle"])
    discrets = [n for c, n in (("teleray", "Téléray (radioactivité)"), ("ecogaz", "Ecogaz (GRTgaz, Teréga)")) if la(c)]
    if la("seismes") and not b["parametres"]["seismes"]["afficher_si_rien"]: discrets.append("les séismes")
    if discrets: t.append("%s %s chaque matin et %s plus haut qu’en cas d’anomalie." % (maj(" et ".join([", ".join(discrets[:-1]), discrets[-1]] if len(discrets) > 1 else discrets)), "sont lus" if len(discrets) > 1 else "est lu", "n’apparaissent" if len(discrets) > 1 else "n’apparaît"))
    return " ".join(t)


def construire(b, simulation=False, envoi=True, style="horizon"):
    """Renvoie (html, {nom de l'image : JPEG})."""
    polices = H.police_embarquee()
    p = b["parametres"]; points = A.points_attention(b); img = H.Images(envoi); date = maj(A.date_longue(b["jour"])); h = A.heure(b["maintenant"]).replace(" ", NB)
    bandeau = img.balise("bandeau", lambda: I.bandeau("Bulletin sécurité civile", p["nom"]), "valtod. Bulletin sécurité civile, %s" % p["nom"], 680, "bandeau-securite-%s" % p["departement"])
    alarme = '<tr><td align="center" bgcolor="#D3101E" style="background:#D3101E;%spadding:9px 16px 10px;">%s</td></tr>\n' % (police(15, 21, 600, "#FFFFFF"), ech(A.SIMULATION)) if simulation else ""
    def sur(nom, bloc, pleine=False):
        """Une rubrique en panne ne bloque jamais les autres."""
        try: return bloc(b)
        except Exception as err:
            b.setdefault("incidents", []).append("%s : %s" % (nom, type(err).__name__)); c = H.titre(nom) + H.note("Rubrique non disponible ce matin.")
            return H.rangee(c, 30) if pleine else c
    corps = (alarme + H.ouverture(bandeau, date, h) + bloc_tuiles(b, img, style) + bloc_attention(b, points)
             + H.rangee(H.titre("Phénomènes météorologiques", "Météo-France"), 28) + H.rangee(H.deux(sur("Vigilance par phénomène", bloc_phenomenes), sur("Températures", bloc_temperatures) + '<div style="height:18px;line-height:18px;font-size:1px;">&nbsp;</div>' + sur("Dernières 24 heures", bloc_24h)), 14)
             + "".join(sur(n, f, True) for n, f in (("Bulletin de Météo-France", bloc_texte_meteo), ("Avalanches", bloc_avalanches), ("Mer et littoral", bloc_mer), ("Canicule, suivi détaillé", bloc_canicule), ("Autres risques suivis", bloc_autres), ("Routes nationales", bloc_routes), ("Antennes mobiles hors service", bloc_antennes), ("Prix des carburants", bloc_carburants), ("Santé", bloc_sante)))
             + H.pied(bloc_sources(b), [ins(attributions(b)),
                                        ins("« Hors saison » : la source ne publie pas à cette période de l’année. « n.d. » : donnée attendue mais non reçue ce matin."),
                                        ins("Document d’information établi automatiquement à partir de données publiques ouvertes. Il ne remplace pas les canaux officiels de vigilance et d’alerte : une vigilance émise après %s n’y figure que le lendemain." % A.heure(b["maintenant"].replace(minute=0)))],
                      p["signature"], p["mention"], p["envoi"].get("repondre_a") or p["envoi"]["identifiant"]))
    contenu = ("Bulletin sécurité civile, %s, %s" % (p["nom"], date.lower()), A.apercu(b).replace(" · ", ", "), corps)
    page = H.page(*contenu, polices)
    # Gmail coupe les courriels de plus de 102 Ko. Un jour très chargé, la page part sans sa police (Arial la remplace) : le texte passe avant l'habillage.
    if len(page.encode("utf-8")) > TAILLE_MAX: page = H.page(*contenu)
    return page, img.pieces

