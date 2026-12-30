# Valtod

**Veille et alertes territoriales en open data.** Deux programmes qui fabriquent chaque matin, pour un département, un bulletin envoyé par courriel vers 7 h, à partir de données publiques ouvertes.

| Bulletin | Dossier | Contenu |
|---|---|---|
| **Carburants** | [`carburants/`](carburants/) | prix moyens et ruptures par arrondissement, type de commune et type de station, comparés à la région et à la France |
| **Sécurité civile** | [`securite-civile/`](securite-civile/) | vigilance météo, crues, routes, qualité de l'air, électricité, eau, feux de forêt, santé, antennes, carburants et risques locaux (avalanches, mer, canicule, séismes, cyclones, volcan) |

Exemples de bulletins et présentation : [valtod.fr](https://valtod.fr).

Initiative personnelle de Victor Monchalin, sans caractère officiel. Les bulletins ne remplacent pas les canaux officiels de vigilance et d'alerte.

## À quoi sert ce dépôt

Il permet à une administration d'installer Valtod **chez elle** : son serveur, sa messagerie, sa liste de destinataires. Une copie installée est indépendante : elle n'envoie rien à Valtod, et Valtod n'y a pas accès.

Pour recevoir le bulletin sans rien installer : [valtod.fr/demander.html](https://valtod.fr/demander.html).

## Installer

Il faut un serveur (Linux ou Windows), Python 3.11 ou plus récent et une boîte d'envoi.

```
git clone https://github.com/victormonchalin/valtod.git /opt/valtod
```

Sans git : bouton **Code**, puis **Download ZIP**, et décompresser dans `/opt/valtod` (sous Windows, `C:\valtod`).

Le guide complet, étape par étape, est sur **[valtod.fr/installer.html](https://valtod.fr/installer.html)**. Le résumé des commandes est dans le README de chaque dossier.

Aucun mot de passe et aucune adresse de destinataire ne s'écrivent dans les fichiers du programme : ils vont dans `reglages.env`, que git ignore. Un modèle est fourni dans chaque dossier (`reglages.env.exemple`).

## Mettre à jour

```
cd /opt/valtod
git checkout -- carburants/enseignes.csv
git pull
```

Vos dossiers de départements et vos fichiers `reglages.env` ne sont pas touchés. Après une mise à jour, refaites un essai (`--essai`) avant le lendemain matin.

## Questions, erreurs, idées

Écrivez à **[contact@valtod.fr](mailto:contact@valtod.fr)**, en précisant votre système et l'étape où vous en êtes. L'aide est apportée bénévolement, **sans garantie ni délai**. Les échanges publics de GitHub (« issues » et propositions de modification) ne sont pas utilisés.

Une faille de sécurité se signale à la même adresse, sans la rendre publique : voir [SECURITY.md](SECURITY.md).

## Licence

Code : © 2026 Victor Monchalin, sous [licence publique de l'Union européenne, version 1.2](LICENCE.fr.txt) (EUPL-1.2 ; le [texte anglais](LICENSE) a la même valeur). Vous pouvez l'utiliser, le modifier et le redistribuer, y compris une version modifiée, à condition de garder les mentions d'auteur et de rester sous la même licence (ou une licence compatible). Le programme est fourni en l'état, sans garantie.

Merci de citer, si vous le pouvez, « Valtod, par Victor Monchalin ». C'est un souhait, pas une condition de plus.

La licence ne donne pas de droit sur le nom et le logo Valtod, au-delà de la mention d'origine.

Les données, la police et les fichiers d'essai ont leurs propres licences : voir [DONNEES.md](DONNEES.md).
