# Le cockpit de {{ENTREPRISE}}

Ce dépôt est le cockpit de {{ENTREPRISE}} : ses chiffres, lus dans un
entrepôt qui lui appartient, et sa doctrine — son vocabulaire, ses règles,
ses pièges, son cap —, écrite pour les agents de ses salariés. Le Claude de
chaque personne les lit par le connecteur du cockpit (le MCP), sous les
droits de son compte. Il est construit avec Naolytics (`core/`, managé, mis
à jour par `python3 -m core.sync sync`).

## L'installation

Elle est conduite par un agent (Claude Code), en une session, avec la
compétence `.claude/skills/installation-doctrine/` : l'amorce, la mise en
ligne, les sources et leurs droits, le premier tableau. Où elle en est, ce
qui reste, ce qui attend quelqu'un :

    python3 -m core.installation_core etat

Rien ne tourne sur ce poste pendant l'installation : l'entrepôt, le
cockpit et son connecteur naissent en ligne, sur un hébergement au nom de
{{ENTREPRISE}}, et tout s'y fait sur les vraies données. Personne n'entre
dans le cockpit sans compte : le premier, la personne qui installe le crée
elle-même, en ligne, par un lien d'ouverture à usage unique que l'agent
ouvre dans son navigateur — un email, un mot de passe choisi deux fois. Ce
compte administre les autres (« Comptes »).

Une fois le cockpit en ligne, le serveur se lance aussi sur ce poste, à la
demande — essayer un module avant de le pousser, régler un profil à la
main :

    .venv/bin/python -m bi.server        # puis http://127.0.0.1:8000

Il se relance seul quand un module, `.env` ou `.doctrine.json` change
(`BI_SANS_RECHARGE=1` pour l'éviter), et s'ouvre sous les mêmes comptes que
le cockpit en ligne : la base méta est la même.

Une démonstration — le cockpit sur des chiffres inventés, pour le montrer
à qui n'a encore rien branché — se construit à part (`demo/README.md`) :
elle n'est pas une étape de l'installation.

## Ce qui est à l'entreprise

L'entrepôt et ses données, la doctrine, les chiffres et les tableaux, les
comptes et leurs journaux, et chaque fichier qu'elle crée dans ce dépôt.
Elle modifie librement ceux qui lui ont été fournis au départ (`bi/`,
`web/`, `etl/`, `deploy/`…), pour ses besoins internes, et les garde si
elle arrête Naolytics.

Le moteur, lui, reste à son éditeur, Ysae France : `core/` et les autres
fichiers que les mises à jour remplacent. L'entreprise s'en sert sous le
contrat de licence (`core/LICENCE.md`), sans le modifier.

Les secrets vivent dans le `.env` de ce poste (jamais versionné) et dans
l'environnement du déploiement ; ils ne passent jamais par une
conversation. Ce qui part chez Naolytics : des compteurs (la version
installée, l'état de la synchro, le nombre de chiffres vérifiés, l'étape
de l'installation, le nombre de comptes — les personnes et les comptes
techniques, sans nom ni adresse), jamais une donnée de l'entreprise ; et
des remontées — des textes génériques (un piège, une demande
d'amélioration du core), relus avant l'envoi pour n'y laisser aucun
nom : ce que Naolytics en reprend dans son code devient public. Claude
n'en envoie aucune sans l'accord de l'entreprise, qui en lit le texte
avant. Quand elle en invite une autre, le nom de celle-ci et celui de la
personne qui invite partent aussi. Naolytics connaît enfin le nom donné
à l'instance et, si l'installation les a demandées, la version du
contrat acceptée et l'adresse e-mail de la personne responsable de la
licence.

## La licence

Naolytics s'utilise sous licence. Le contrat est dans
`core/LICENCE.md` ; ce que l'entreprise a convenu par écrit avec
Naolytics l'emporte sur lui. La clé de licence vit dans
`.doctrine-licence`, versionnée : ce n'est pas un secret de
l'entreprise, c'est l'identifiant de cette instance auprès de Naolytics,
et elle ne se recopie nulle part ailleurs. Elle se vérifie sur place,
sans réseau — le cockpit, le MCP, les tables calculées, le rejeu de
calibration, le contrôle des KPI validés, celui des règles mesurées et
le rapport de conformité tournent tant qu'elle court, puis un mois de
grâce (`python3 -m core.licence_core etat`). Sauf accord particulier,
elle se renouvelle d'elle-même dans les trente jours avant la fin de la
période, tant que Naolytics tient le paiement pour à jour, et la synchro
la rapporte et la commite. Sans clé valable, ils s'arrêtent et le disent ; l'ETL et le
pré-calcul des chiffres continuent. L'entreprise garde ses données, ses
fichiers et sa doctrine, lisibles et exportables, toujours.

Ce que l'entreprise paie se lit et se décide dans le cockpit
(Administration › Licence), par un superadmin : l'agent ne le fait jamais
à sa place.

À l'abonnement, l'instance commence par un essai gratuit. Ensuite, il
faut un abonnement pour continuer à utiliser Naolytics : le cockpit dit
comment. La clé se renouvelle d'elle-même, même sans abonnement : le
logiciel ne se coupe pas, mais le contrat ne permet plus de s'en servir.
Le cockpit le rappelle, et l'agent aussi. Quand le prix dépend du nombre
d'utilisateurs, est comptée chaque personne dont le compte est ouvert et
qui a choisi son mot de passe ; les comptes techniques, les agents et
les connecteurs ne comptent pas (Administration › Comptes).

## Où est quoi

- La doctrine de l'entreprise — le cadre (le métier, l'organisation, le
  cap, les sources, qui décide de quoi), le vocabulaire, les règles, les
  pièges, les décisions datées — vit dans la base méta, en versions
  signées, dès que le premier compte existe
  (`.venv/bin/python -m core.doctrine_core lire`, et sa copie Markdown par
  `exporter`). `docs/00-instance.md` n'en porte que ce qui n'y est pas
  encore passé : le cadre écrit avant le premier compte, que l'import
  (`.venv/bin/python -m core.doctrine_core importer`) passe en base en
  n'y laissant qu'un pointeur — et un piège que cite une détection de
  `bi/doctrine.py`, qui reste avec elle. Rien ne s'écrit dans
  `docs/00-journal.md` ; `docs/method/` — la méthode (managée).
- `bi/` — le serveur et les KPI (`bi/kpis/`) ; `web/` — l'habillage du
  cockpit ; `etl/` — la synchro des sources ; `deploy/` — le déploiement.
- `.doctrine.json` — le réglage de l'instance ; `calibration.json` — les
  chiffres de référence, rejoués chaque nuit ; `installation.json` — le
  carnet d'installation.
