# -*- coding: utf-8 -*-
"""Expedition du bulletin.

L'expediteur se regle par departement, bloc "envoi" de
departements/<numero>/parametres.json :

    "envoi": {
      "serveur": "smtp.exemple.fr",
      "port": 587,
      "identifiant": "veille@exemple.fr",
      "nom_affiche": "Veille sécurité civile 63",
      "repondre_a": null,
      "secret_motdepasse": "SMTP_MOTDEPASSE"
    }

Sans ce bloc, celui de parametres_communs.json sert a sa place : il est a
remplir aussi. Le bloc d'un departement remplace celui-ci en
entier : il doit donc etre complet. L'adresse d'expedition (From) est
toujours l'identifiant. Port 465 : connexion chiffree d'emblee (SSL/TLS) ;
autre port (587) : chiffrement demande ensuite (STARTTLS)."""
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

SERVEUR_EXEMPLE = "smtp.exemple.fr"          # livre dans les reglages, a remplacer
TAILLE_MAX_KO = 100
CLES = ("serveur", "port", "identifiant", "nom_affiche", "repondre_a", "secret_motdepasse")


def reglages(parametres):
    """Bloc "envoi" controle. {numero} dans le nom affiche devient le numero
    du departement."""
    envoi = parametres.get("envoi")
    if not isinstance(envoi, dict):
        raise SystemExit("Reglages d'envoi absents (bloc \"envoi\" de parametres_communs.json).")
    manquantes = [c for c in CLES if c not in envoi]
    if manquantes:
        raise SystemExit("Bloc \"envoi\" du departement %s incomplet, il manque : %s."
                         % (parametres.get("departement"), ", ".join(manquantes)))
    if "@" not in str(envoi["identifiant"]) or not isinstance(envoi["port"], int):
        raise SystemExit("Bloc \"envoi\" du departement %s : identifiant ou port invalide."
                         % parametres.get("departement"))
    if envoi["serveur"] == SERVEUR_EXEMPLE:
        raise SystemExit("Bloc \"envoi\" du departement %s : indiquer votre messagerie a la place de %s "
                         "(departements/<numero>/parametres.json)." % (parametres.get("departement"), SERVEUR_EXEMPLE))
    envoi = dict(envoi)
    envoi["nom_affiche"] = str(envoi["nom_affiche"]).replace("{numero}", str(parametres.get("departement", "")))
    return envoi


def motdepasse(envoi):
    """Gmail : mot de passe d'application de 16 lettres, souvent colle avec
    des espaces, que l'on retire. Autres serveurs : mot de passe de la boite,
    pris tel quel (seuls les blancs en debut et fin sont retires)."""
    valeur = os.environ.get(envoi["secret_motdepasse"], "")
    if envoi["serveur"] == "smtp.gmail.com":
        return re.sub(r"\s", "", valeur)
    return valeur.strip()


def destinataires(test=False):
    """En mode essai, ou pour un departement encore en test ("en_test" dans
    ses reglages), seule la variable COURRIEL_TEST est lue, jamais la liste des lecteurs."""
    nom = "COURRIEL_TEST" if test else "COURRIEL_DESTINATAIRES"
    return [d for d in re.split(r"[,;\s]+", os.environ.get(nom, "")) if d]


def composer(objet, envoi, html, texte, essai=False, simulation=False, images=None, en_test=False):
    """simulation : toujours un essai (adresse d'essai seulement).
    en_test : bulletin normal, mais remis a la seule adresse d'essai.
    images : {nom: JPEG} affichees dans la page (« cid:nom@valtod.fr »)."""
    essai = essai or simulation
    adresse = envoi["identifiant"]
    message = EmailMessage()
    message["Subject"] = ("[ESSAI][SIMULATION] " if simulation else "[ESSAI] " if essai else "") + objet
    message["From"] = formataddr((envoi["nom_affiche"], adresse))
    if envoi.get("repondre_a"):
        message["Reply-To"] = envoi["repondre_a"]
    # Destinataires en copie cachee : aucun ne voit l'adresse des autres.
    # L'adresse d'expedition figure en "A", pour la forme seulement : le
    # courriel n'est remis qu'aux destinataires (voir envoyer).
    message["To"] = adresse
    message["Bcc"] = ", ".join(destinataires(essai or en_test))
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid(domain=adresse.split("@")[-1])
    message.set_content(texte)
    message.add_alternative(html, subtype="html")
    for nom, contenu in (images or {}).items():
        message.get_payload()[1].add_related(contenu, "image", "jpeg", cid="<%s@valtod.fr>" % nom,
                                             disposition="inline", filename=nom + ".jpg")
    return message


def envoyer(message, envoi):
    """True si le courriel est parti. Les adresses des destinataires et le
    mot de passe n'apparaissent jamais dans le journal."""
    # Gmail coupe d'apres le poids de la page HTML, images non comprises.
    taille = len(message.get_body(("html",)).get_content().encode("utf-8")) / 1024.0
    print("Courriel : %.1f Ko, dont page HTML %.1f Ko." % (len(message.as_bytes()) / 1024.0, taille))
    if taille > TAILLE_MAX_KO:
        print("::warning title=Courriel trop lourd::%.0f Ko ; au-dela de 102 Ko de HTML, "
              "Gmail tronque l'affichage." % taille)
    serveur, port, adresse = envoi["serveur"], envoi["port"], envoi["identifiant"]
    remis_a = [d.strip() for d in message["Bcc"].split(",") if d.strip()]
    print("Expediteur : %s, par %s port %d." % (adresse, serveur, port))
    contexte = ssl.create_default_context()
    try:
        if port == 465:
            connexion = smtplib.SMTP_SSL(serveur, port, timeout=30, context=contexte)
        else:
            connexion = smtplib.SMTP(serveur, port, timeout=30)
        with connexion:
            if port != 465:
                connexion.starttls(context=contexte)
            connexion.ehlo()
            connexion.user, connexion.password = adresse, motdepasse(envoi)
            # Une seule methode d'identification : en cas de refus, la
            # reponse du serveur reste lisible.
            connexion.auth("PLAIN", connexion.auth_plain)
            # Remis aux seuls destinataires (pas de copie a l'expediteur).
            refuses = connexion.send_message(message, from_addr=adresse, to_addrs=remis_a)
        if refuses:
            print("::warning title=Destinataires refuses::%d adresse(s) refusee(s) par le serveur." % len(refuses))
        print("Courriel expedie a %d destinataire(s)." % len(remis_a))
        return True
    except smtplib.SMTPAuthenticationError as err:
        print("::error title=Mot de passe refuse::%s refuse l'identification de %s (code %s). Verifier le "
              "secret %s (voir README)." % (serveur, adresse, err.smtp_code, envoi["secret_motdepasse"]))
    except smtplib.SMTPSenderRefused as err:
        print("::error title=Expediteur refuse::%s refuse l'adresse d'expedition %s (code %s)."
              % (serveur, adresse, err.smtp_code))
    except smtplib.SMTPRecipientsRefused as err:
        print("::error title=Destinataires refuses::%d adresse(s) refusee(s)." % len(err.recipients))
    except smtplib.SMTPResponseException as err:
        print("::error title=Courriel non parti::%s, code %s." % (type(err).__name__, err.smtp_code))
    except (smtplib.SMTPException, OSError) as err:
        print("::error title=Courriel non parti::%s (serveur %s port %d)." % (type(err).__name__, serveur, port))
    return False
