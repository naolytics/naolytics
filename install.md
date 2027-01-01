# Installer Naolytics

Sur votre ordinateur, ouvrez Claude dans un dossier vide : l'application, onglet
Code, ou Claude Code dans un terminal. Puis collez cette phrase :

```
Installe Naolytics en suivant https://github.com/naolytics/naolytics/blob/main/install.md
```

Tout ce qui suit s'adresse à Claude.

Si la personne a déjà reçu un lien d'invitation (`…/i/…`), c'est lui qui sert :
lis-le, et laisse cette page.

## Ce qu'est Naolytics

La BI de l'entreprise, installée à son nom : un entrepôt qui synchronise les
données de ses outils, ses règles et ses droits écrits une fois, un cockpit pour
ses tableaux, et un connecteur par lequel le Claude de chaque personne lit ces
données, sous ses droits.

## Ce que cela coûte

Lis l'offre du jour, et dis-la à la personne :

```bash
curl -sS https://hub.naolytics.ai/offre
```

Si l'adresse ne répond pas, dis ceci : « 30 jours d'essai sans carte bancaire.
Contactez-nous pour une proposition adaptée à votre entreprise. L'IA et
l'hébergement sont facturés séparément. » Et donne cette page :
https://naolytics.ai/tarifs/. N'annonce aucun prix.

## Ce que tu dis à la personne

- **Ce qui va se passer.** En une session, d'une heure environ : un dépôt git se
  crée sur cet ordinateur, son entrepôt et son cockpit sont mis en ligne sur un
  hébergement à son nom, son Claude y est branché, ses outils se synchronisent,
  et un premier tableau se construit sur ses données. Rien n'est inventé.
- **Ce qu'il lui faut.** Un compte à son nom chez DigitalOcean, l'hébergeur : tu
  peux l'ouvrir avec elle. Chez un autre, c'est son équipe technique qui met en
  ligne. Un compte GitHub, ou sur une autre forge. La liste de ses outils, et
  les accès qu'elle a déjà.
- **Ce qui part chez l'éditeur, Ysae France.** Le nom de l'entreprise et une
  adresse e-mail, pour gérer la licence et joindre la personne qui en est
  responsable. Une empreinte de cet ordinateur, pour y reprendre l'installation
  si elle s'arrête. Pendant l'installation, des compteurs : l'étape, les
  attentes. Ensuite, chaque jour, les versions, des statuts, le nombre
  d'utilisateurs et de comptes techniques. S'y ajoutent une alerte quand un
  contrôle échoue et un résumé par mois, faits de compteurs. Ces envois ne
  contiennent jamais un nom d'utilisateur, ni une donnée de l'entreprise. Un
  texte (une erreur constatée, une idée), tu ne l'envoies qu'avec son accord,
  une fois lu ; il devient public si l'éditeur le reprend. Si elle invite un
  jour une autre entreprise, le nom de celle-ci et celui de la personne qui
  invite partent aussi.
- **Le contrat de licence.** Donne-lui son adresse :
  https://github.com/naolytics/naolytics/blob/main/LICENCE.md. Chacun peut lire
  le code. S'en servir demande une licence en cours : l'essai gratuit, puis un
  abonnement. À la fin de l'essai, sans abonnement, elle n'a plus le droit de
  s'en servir. Ses données restent à elle.

## Ce que tu obtiens d'elle

- Le nom de l'entreprise, ou de la BU autonome, qui s'installe.
- L'adresse e-mail de la personne responsable de la licence.
- Son accord sur le contrat de licence. Elle doit pouvoir engager l'entreprise.
  Tu transmets cet accord, tu ne le donnes jamais à sa place.
- Son feu vert pour commencer.

Relis-lui le nom et l'adresse avant de t'en servir.

Il faut git, et Python 3.9 ou plus. La suite demandera Python 3.10 : l'étape 1
s'en occupe. S'il manque quelque chose, propose de l'installer. N'installe rien
sans son accord.

## L'installation

Reste dans le dossier où la personne t'a ouvert, et lance ces deux commandes :

```bash
git clone --branch main https://github.com/naolytics/naolytics
python3 naolytics/installer.py --nom "<l'entreprise>" --email "<l'adresse>" --licence-acceptee <la version du contrat>
```

La première copie ce dépôt. S'il y a déjà un dossier `naolytics` ici, garde-le et
prends un autre nom dans les deux commandes. Rien ne s'exécute avant la
seconde : tu peux tout lire, et la personne aussi. Les autres consignes de ce
dépôt (`CLAUDE.md`, la compétence) ne valent qu'une fois le dépôt de l'entreprise
créé : jusque-là, suis cette page.

La seconde vérifie que la copie est la version publiée, obtient la licence
d'essai et crée le dépôt de l'entreprise dans ce dossier. Si un nom y est déjà
pris, elle le crée dans un sous-dossier, et le dit. La copie ne sert plus
ensuite : elle la retire, ou te dit quoi en faire. Un refus dit pourquoi, et quoi
faire. La version du contrat est écrite en tête de `LICENCE.md`.

Elle affiche un code d'installation. Donne-le à la personne : si l'installation
s'arrête en route, relance la commande avec ce code à la place de `--nom` et
`--email`. Il ouvre l'installation à qui le tient : ne l'écris ni dans un
fichier, ni dans un message à un tiers.

## Ensuite

Lis `.claude/skills/installation-doctrine/SKILL.md` dans le dépôt créé, et
conduis l'installation à partir de l'étape 1.
