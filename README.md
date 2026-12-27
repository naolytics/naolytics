# Naolytics

La BI de votre entreprise, installée et tenue à jour avec Claude. Vos données,
vos règles et vos tableaux sont hébergés à votre nom.

Ce dépôt contient le code que reçoit chaque entreprise. Il est public pour que
vous puissiez le lire avant de l'installer. Naolytics n'est ni libre ni open
source : s'en servir demande une licence.

## Installer

Sur votre ordinateur, ouvrez Claude dans un dossier vide : l'application, onglet
Code, ou Claude Code dans un terminal. Puis collez cette phrase :

```
Installe Naolytics en suivant https://github.com/naolytics/naolytics/blob/main/install.md
```

Si vous avez reçu un lien d'invitation, donnez plutôt ce lien à Claude.
N'installez pas Naolytics depuis un autre dépôt : son code peut avoir changé.

Claude vous dit ce qui va se passer et [ce que cela
coûte](https://hub.naolytics.ai/offre). Il vous demande le nom de l'entreprise,
une adresse e-mail et votre accord sur le contrat de licence. Puis il copie ce
dépôt sur votre ordinateur et lance `installer.py`. Ce script vérifie que la
copie est bien la version publiée, obtient votre licence, puis crée le dépôt de
votre entreprise. La copie ne sert plus ensuite.

## Ce que contient ce dépôt

| Élément | Ce que c'est |
|---|---|
| `install.md` | Ce que Claude suit pour installer. |
| `installer.py` | L'installation. C'est le seul script à lancer ici. |
| `LICENCE.md` | Le contrat de licence. |
| `core/chassis/` | Le moteur : le cockpit, le connecteur de Claude, les droits, les calculs, les mises à jour. |
| `core/docs/` | Les consignes de Claude et la méthode. |
| `core/doctrine/` | Les erreurs courantes quand on lit des données. |
| `core/skills/` | Les étapes de l'installation, que Claude suit une par une. |
| `core/workflows/` | Les contrôles que GitHub relance à chaque envoi. |
| `templates/` | Les fichiers de départ du dépôt de l'entreprise. Elle les adapte ensuite. |
| `manifest.json` | La liste de ce qui s'installe, et où. |
| `CHANGELOG.md` | Ce qu'une entreprise déjà installée doit faire à chaque mise à jour. |

## Les versions

Chaque version est un commit et une étiquette, comme `v0.68.0`. Pour voir ce
qu'une version change, comparez deux étiquettes.

Une entreprise déjà installée ne se met pas à jour d'ici. Elle reçoit chaque
version par une archive signée, avec sa licence.

## Signaler une faille

Onglet « Security », puis « Report a vulnerability ». Votre message reste privé.

Chaque version remplace tous les fichiers de ce dépôt : une modification
proposée ici ne serait pas gardée.

## La licence

Vous pouvez lire ce code et en garder une copie. Pour vous en servir, il faut une
licence en cours : un essai gratuit, puis un abonnement. Le contrat est dans
[LICENCE.md](LICENCE.md).
