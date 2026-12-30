# Bulletin sécurité civile

Guide pas à pas : [valtod.fr/installer.html](https://valtod.fr/installer.html), onglet « Sécurité civile ». Il liste aussi les comptes gratuits à créer (Météo-France, Atmo Data, RTE). Exemple pour le Finistère (29) :

```
cp reglages.env.exemple reglages.env        # puis le remplir
. ./reglages.env
python -m pip install -r requirements.txt
python outils/preparer_departement.py 29    # crée departements/29
python -m habillage.images securite 29 Finistère
python outils/initialiser_historique_carburants.py 29 30
```

Dans `departements/29/parametres.json`, remplir le bloc `envoi` avec votre messagerie et relire le reste. Puis :

```
python bulletin.py 29 --apercu              # écrit courriel-essai.html, n'envoie rien
python bulletin.py 29 --essai               # envoie à COURRIEL_TEST seulement
python bulletin.py 29 --essai --simulation  # toutes les alarmes forcées
python bulletin.py 29                       # envoi réel, une fois par jour au plus
```

Tant que `"en_test": true` figure dans `parametres.json`, même l'envoi réel ne part qu'à `COURRIEL_TEST`. `--force` renvoie un bulletin déjà parti.

## Lire le résultat

- « n.d. » : donnée attendue, non reçue ou trop ancienne. Une source en panne ne bloque jamais le bulletin.
- « Hors saison » : la source ne publie pas à cette période.
- `::warning` et `::error` dans le journal : avertissement et erreur (cette écriture est celle de GitHub).

## Réglages

Ceux d'un département sont dans `departements/<numéro>/parametres.json` ; ils l'emportent sur `parametres_communs.json`, qui contient les saisons et les seuils, chacun avec sa source. Les seuils de mer, de séismes et d'avalanches sont des choix provisoires, **pas des seuils officiels**.

| Réglage | À vérifier après la préparation |
|---|---|
| `temperatures` | que ces lieux parlent aux lecteurs (4 au plus) |
| `troncons_vigicrues`, `stations_hauteurs` | cours d'eau et stations suivis |
| `air` | indice et zones d'épisodes de pollution |
| `routes_departementales` | ouvrir le lien une fois |
| `massifs`, `mer` | massifs et points du littoral |
| `signature`, `mention` | facultatifs : texte en bas du bulletin |
| `envoi` | votre messagerie. `repondre_a` : adresse de contact affichée et de réponse ; à défaut, l'expéditeur. `secret_motdepasse` : **nom** de la variable qui contient le mot de passe |

## À savoir

- **Un seul lancement à la fois** : Météo-France n'accepte qu'un jeton par compte. Pour plusieurs départements, les lancer l'un après l'autre.
- **RTE** refuse deux lectures rapprochées : attendre un quart d'heure entre deux essais.
- **Outre-mer** : heure locale du territoire ; rubriques sans source absentes. Martinique et Polynésie vérifiées ; ailleurs, relire le premier essai de près.
- **Volcan** : le niveau d'alerte officiel n'est pas lisible par un programme ; le bulletin donne le lien.
- **Surcote** : le modèle sous-estime d'environ 10 cm les pics de tempête.

## Fichiers

| Fichier | Rôle |
|---|---|
| `bulletin.py` | programme principal |
| `sources/` | un module par source ; `territoires.py` : particularités de l'outre-mer |
| `mise_en_page.py`, `habillage/`, `courriel.py` | présentation et envoi |
| `simulation.py` | alarmes forcées du mode simulation |
| `outils/` | préparation d'un département, historique des prix |
| `tests/` | `python -m unittest discover -s tests` |

Le calcul des carburants (`sources/carburants_calcul.py`) est copié de `../carburants/releve.py` : toute correction se fait dans les deux. Un test le vérifie.
