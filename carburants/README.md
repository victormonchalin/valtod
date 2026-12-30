# Bulletin carburants

Guide pas à pas : [valtod.fr/installer.html](https://valtod.fr/installer.html), onglet « Carburants ». Métropole hors Corse. Exemple pour le Finistère (29) :

```
cp reglages.env.exemple reglages.env        # puis le remplir
python -m pip install -r requirements.txt
python outils/construire_communes.py 29     # crée departements/29
python initialiser_historique.py 29 30      # 30 jours de prix passés
```

Dans `departements/29/parametres.json`, remplir le bloc `envoi` avec votre messagerie et relire la signature. Puis :

```
. ./reglages.env
python releve.py 29 --diagnostic            # calcule, n'envoie rien
python releve.py 29 --essai                 # envoie à COURRIEL_TEST seulement
python releve.py 29                         # envoi réel, une fois par jour au plus
```

`--force` renvoie un bulletin déjà parti.

## Réglages (`departements/<numéro>/parametres.json`)

| Clé | Rôle |
|---|---|
| `departement`, `nom` | numéro (celui du dossier) et nom affiché |
| `arrondissements` | noms écrits comme dans `communes.csv`, dans l'ordre d'affichage |
| `affichage` | facultatif : autre libellé pour un nom |
| `signature`, `mention_courriel` | facultatifs : texte en bas du bulletin |
| `region` | région de comparaison (remplie par le programme) |
| `envoi` | votre messagerie. `repondre_a` : adresse de contact affichée et de réponse ; à défaut, l'expéditeur. `secret_motdepasse` : **nom** de la variable qui contient le mot de passe |

Port 465 : connexion chiffrée d'emblée. Port 587 : chiffrement demandé ensuite (STARTTLS).

## Fichiers

| Fichier | Rôle |
|---|---|
| `releve.py` | programme principal |
| `initialiser_historique.py` | remplit les jours passés depuis les archives officielles |
| `mettre_a_jour_enseignes.py` | types de station, depuis OpenStreetMap ; à lancer une fois par semaine |
| `outils/construire_communes.py` | prépare un département |
| `habillage/` | présentation du courriel |
| `tests/` | `python -m unittest discover -s tests` |

## Garde-fous

- Fichier national de moins de 9 000 stations, ou département en baisse de plus de 10 % sur la veille : rien n'est envoyé, le lancement suivant réessaie.
- Courriel non parti : rien n'est enregistré.
- Pas d'adresse de destinataire dans le journal, sauf l'adresse d'essai.
