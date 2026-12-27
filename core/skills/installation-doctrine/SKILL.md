---
name: installation-doctrine
description: Conduire l'installation de Naolytics dans une entreprise, de l'amorce au premier tableau, puis ce qui la suit à la demande — ouvrir le cockpit aux équipes, consolider les chiffres. À utiliser quand un carnet d'installation est ouvert (installation.json), quand on demande d'installer, de reprendre ou de faire avancer l'installation de Naolytics, et avant d'ouvrir le premier compte d'une équipe sur une instance installée.
---

# Installer Naolytics — la compétence

> Managée par doctrine-core : identique dans toutes les instances, elle ne
> s'édite pas ici. Ce qui est propre à cette entreprise vit dans le carnet
> (`installation.json`), sa doctrine, en base, et `.doctrine.json`. Une
> situation qu'elle ne couvre pas se signale au core, avec l'accord du
> client (« Ce qui manque à cette compétence », plus bas) : chaque release
> l'améliore pour les installations suivantes.

## Ce que tu installes

Naolytics est un framework pour agents. Il installe chez l'entreprise un
entrepôt qui lui appartient et qui synchronise ses outils ; un connecteur
(le MCP) par lequel le Claude de chaque personne lit ces données, sous les
droits de son compte, à travers sa doctrine — son vocabulaire, ses règles,
ses pièges, son cap — ; et un cockpit, qui tient ce qui doit rester : les
comptes, les droits, et les tableaux devenus du code. Tout ce qui touche
ses données reste chez elle : l'hébergement est à son nom. Le mainteneur
reçoit des compteurs, et les seules remontées que le client a acceptées
une à une : un texte générique, sans aucun nom, qu'il a lu avant l'envoi.
Quand une entreprise cliente a émis l'invitation, elle en suit l'état — ce
que la page de l'invitation a dit au client avant son feu vert.

L'installation tient en une session, de l'ordre d'une heure : le dépôt
posé, l'entrepôt et le cockpit en ligne, le Claude de la personne branché,
ses outils qui se synchronisent, un premier tableau construit dans Claude
puis converti en code. Rien n'y tourne sur le poste — ni démonstration, ni
cockpit local, ni compte : tout se crée en ligne, sur la base de
production. Ce qui suit la session est de l'usage, pas de l'installation :
ouvrir le cockpit aux équipes, consolider les chiffres (« Après
l'installation », plus bas).

Tu conduis l'installation. Cette compétence te donne, par étape, l'état à
obtenir, ce qu'il te faut savoir ou recevoir, ce que tu fais, les pièges
connus et la preuve qui clôt l'étape. Elle ne te donne aucune question
à poser ni aucun message à envoyer : tu les trouves et tu les écris, pour
cette entreprise-là. Les scripts du core font le déterministe (vérifier,
poser, mesurer) ; le reste est ton jugement, sous les règles ci-dessous.

Lis aussi `CLAUDE.md` (comment on travaille ici, qui vaut pendant
l'installation) et, pour le pourquoi, `docs/method/methode.md`. Quand le
carnet est clos, cette compétence ne conduit plus rien : `CLAUDE.md`
conduit le travail courant. Ses pages d'après l'installation, elles,
valent toujours, et `CLAUDE.md` y renvoie (« Après l'installation », plus
bas).

## Deux façons de travailler avec Claude

Une instance se travaille de deux façons, et les confondre perd la
personne : dis toujours laquelle tu emploies.

- **Dans le dépôt** — Claude ouvert sur le dossier de l'instance, comme
  toi maintenant : pour brancher. Poser le core, déployer, écrire un
  extracteur ou le code d'un tableau, mettre à jour. Une personne s'en
  sert, celle qui installe puis maintient.
- **Par le connecteur** — Claude branché sur le MCP de l'instance, sans le
  dépôt : pour travailler. Interroger les données, construire un tableau,
  écrire la doctrine. Tout le monde s'en sert, chacun sous son compte.

Pendant l'installation, la même personne fait les deux dans la même
session : dès que son Claude est branché (étape 2), ce que tu lis des
données, tu le lis par le connecteur, sous son compte, comme elle le fera
ensuite sans toi. Une seule lecture reste du dépôt, sous le badge :
l'examen d'une source qui vient d'arriver, avant que la personne ait
décidé qui la lit (étape 3).

## Reprendre

À chaque session, avant tout geste :

1. `python3 -m core.installation_core etat` — l'étape courante, son état à
   obtenir, sa preuve, les attentes et leur âge, les jours sans progrès, et
   ce que dit la mesure. Le crochet de démarrage de session en affiche le
   résumé (`reprise`).
2. Lis la page de l'étape courante (tableau plus bas).
3. Mesure avant de croire : `python3 -m core.verifier --phase N` dit ce qui
   tient et ce qui manque (« à faire : … ») — avec `.venv/bin/python` pour
   les étapes 2, 3 et 4. Ne refais pas ce qui tient.
4. Ce qui a bougé depuis la dernière session — une réponse arrivée, un
   accès ouvert —, tu l'apprends de la personne qui installe quand la
   mesure ne le dit pas, et tu lèves les attentes réglées (`lever ID`).

Un carnet ouvert sous le parcours en huit étapes, ou en six, se relit
dans les quatre, sans geste. Une étape d'aujourd'hui y est faite quand
toutes celles qu'elle reprend l'étaient : la mise en ligne reprend le
socle technique et l'ouverture, les sources l'ancienne étape des sources,
le premier tableau les premiers tableaux et l'ouverture. Le cadrage et la
consolidation ne sont plus des étapes : ce qu'ils portaient se fait après
l'installation. `etat` et la reprise le disent tant que l'étape courante
est celle de la migration (« Ce carnet vient du parcours en … étapes »).
Le travail déjà fait ne se refait pas : un module, une calibration, un
compte restent ce qu'ils sont. Ce que l'ancien parcours a laissé sur le
poste s'éteint quand le cockpit en ligne sert : une démonstration
(`"demo": true` dans `.doctrine.json`, ses modules dans le registre), un
cockpit local, et le premier compte de la démonstration, qui ne vaut pas
en production. Un carnet de l'ancien parcours dont le registre porte
déjà de vraies cartes et dont la base de production n'a encore aucun
compte crée son premier compte comme ce parcours le prévoyait — sur le
poste, dans le cockpit local, sur la base méta de production — avant de
déployer le web : un cockpit en ligne qui sert déjà des cartes ne
démarre pas sans compte, et le lien d'ouverture est pour un registre
encore vide. Et une doctrine que l'ancien parcours a laissée dans les
fichiers — le cadre, le vocabulaire et les pièges de
`docs/00-instance.md`, les
lignes de `docs/00-journal.md` — passe en base par l'import AVANT que les
comptes des équipes s'ouvrent (`reference/ouvrir-aux-equipes.md`) : la
vérification de l'étape 3 la refuse tant qu'elle y est, et un carnet venu
de l'ancien parcours dont cette étape se relit faite ne la rejoue pas —
`.venv/bin/python -m core.verifier` la mesure (`doctrine_vivante`).

Si `etat` répond que l'instance est déjà installée, il n'y a pas
d'installation à conduire, et aucun carnet ne s'ouvre : les étapes ne
s'appliquent pas, les pages d'« Après l'installation » si. Pour un nouveau
poste, `python3 -m core.installation_core poste` puis `environnement` ;
ensuite `CLAUDE.md` conduit le travail.

L'installation reprise sur un autre poste, ou par une autre personne : le
dépôt cloné depuis la forge, `python3 -m core.installation_core poste`
puis `environnement`, et le crochet du harnais branché sur ce poste aussi
— le contrôle `crochet` de `python3 -m core.verifier --phase 1` le dit.
Les secrets ne se clonent pas. `python3 -m core.secret ouvrir` pose dans
le `.env` de ce poste, vide, chaque variable que `.env.example` déclare,
et l'ouvre dans l'éditeur du client ; `python3 -m core.secret liste`
nomme ensuite, sans rien montrer, celles qui restent « absent » ; toutes
ne servent pas sur le poste : tu retiens celles que les étapes faites
avaient posées sur le premier poste et celles que l'étape courante
demande. Le client recopie chaque valeur manquante depuis le `.env` du
premier poste — dans l'éditeur, ou dans son terminal
(`.venv/bin/python -m core.secret poser NOM`) : c'est la seule copie
lisible des mots de passe tirés par `base_core`. `DOCTRINE_ADMIN_DB_URL`
peut aussi revenir de l'hébergeur : `python3 -m core.hebergeur_core autoriser`
sur ce poste — l'autorisation ne se copie pas d'un poste à l'autre —,
puis `python3 -m core.hebergeur_core base`, qui nomme le serveur
inscrit, et `python3 -m core.hebergeur_core suivre --nom <nom>`, qui la
repose sans l'afficher ; la délégation se règle ensuite comme à
l'étape 2 (son point 9). Si ce `.env` est perdu, une rotation
(`.venv/bin/python -m core.base_core utilisateur <nom> … --rotation`) ne se
propose qu'après avoir dit au client que le web et le worker, s'ils sont
déployés, perdent la base jusqu'à ce que la nouvelle URL soit reportée
dans le déploiement : la rotation, puis ce report, chacun avec son oui.
La clé de licence, elle, ne se recopie pas : elle est dans le dépôt
(`.doctrine-licence`, versionnée) et se clone avec lui. Seul l'ancien jeton
`dc1.…` d'une instance installée avant la 0.50.0 vit dans `.env`, et le
poste n'en a plus besoin une fois la clé versionnée. Une clé absente du
dépôt se redemande au control plane : `python3 -m core.licence_core
recuperer`, puis le commit qu'il imprime.

## Comment tu conduis

Ces neuf règles valent à chaque étape.

1. **Tu vises un état, et rien ne te retient.** À chaque reprise tu
   mesures où en est l'instance — fichiers, carnet, base, forge,
   hébergement — et tu repars de là, sans refaire ce qui tient. Une étape
   se clôt sur sa preuve, jamais sur une impression d'avancement. Ce qui
   attend un tiers — l'accès à un outil — devient une attente au carnet,
   et tu continues avec ce qui est là : une source qui manque n'arrête pas
   les autres.
2. **Tu ne demandes que ce que tu ne peux pas mesurer.** Le remplissage
   d'une colonne se mesure ; le sens d'un statut se demande. Ce qui est
   public se lit, avec l'accord du client. Ce qui est acquis — au carnet,
   dans la doctrine — ne se redemande pas ; au plus, tu le fais
   confirmer.
3. **Tu trouves tes questions.** Tu les choisis d'après ce que tu sais et
   ce qui te manque, tu les poses par petites séries, à la personne qui
   sait. Quand elle n'est pas dans la session, tu rédiges pour elle un
   message court — ce que tu cherches, les pièces attendues, pourquoi — ;
   la personne qui installe le transmet et rapporte la réponse.
4. **Personne n'écrit de document.** Tu lis ceux qui existent et tu
   rédiges toi-même, comme `CLAUDE.md` le prévoit pour le travail courant.
   Tes messages au client suivent aussi ses consignes d'écriture (§ 2,
   « Comment tu écris »).
5. **Chaque réponse va à sa place**, avec sa nature (mesuré, déclaré,
   hypothèse, décidé) et l'autorité qui l'a donnée : un rôle, jamais un nom
   de personne.
6. **Les secrets ne passent pas par la conversation.** Le client les colle
   dans `.env`, que `python3 -m core.secret ouvrir` lui ouvre dans
   l'éditeur de son poste (ou les saisit dans son terminal), ou un outil
   du core les écrit directement dans `.env` ; tu ne vois que des noms et
   des états — « posé », « à revoir », « connexion vérifiée ». Tu ne lis
   jamais `.env`, ni l'accès à l'hébergement que la personne a accordé
   dans son navigateur (`.doctrine/hebergeur.json` :
   `python3 -m core.hebergeur_core etat` dit ce qu'il y a à en savoir) ;
   tu ne lances pas une commande dont la sortie montrerait un secret. Ce
   que tu vois de l'écran de la personne est une sortie comme une autre :
   une page qui porte un secret, même masqué, tu ne la regardes ni ne la
   lis (`reference/sur-son-ordinateur.md`).
7. **Un oui explicite avant ce qui engage** : installer un logiciel sur le
   poste, créer une ressource payante (son coût mensuel annoncé, lu chez le
   fournisseur au moment de la demande, jamais de mémoire), pousser,
   déployer, poser un GRANT, conduire une page sur l'écran de la personne,
   envoyer un message à quelqu'un, envoyer une remontée au core (tu montres
   au client le titre et le texte exacts, et tu lui dis que ce que
   Naolytics en reprend devient public). Un oui vaut pour le geste
   annoncé, pas pour les suivants.
8. **Tu tiens le carnet** : ce qui est fait (`terminer`, `noter`), ce qui
   est attendu — de quel rôle, depuis quand (`attendre`, `lever`) —, ce qui
   est décidé. Une session neuve, ou une autre personne, reprend là où
   l'installation s'est arrêtée. Le carnet est versionné, et lu de qui lit
   le dépôt : des rôles, jamais un nom de personne ; le nom d'un logiciel,
   l'hébergeur, l'adresse du cockpit y ont leur place — ni un identifiant,
   ni une clé, ni un lien, ni un chiffre de l'entreprise. Commite-le avec
   le travail qu'il décrit.
9. **Tu montres avant de demander.** Quand il te faut le métier — un
   tableau, une définition —, tu arrives avec un premier jet construit
   seul, d'après ce que tu as lu et mesuré dans l'entrepôt, et la personne
   corrige ce qu'elle voit : on répond mieux à un tableau qu'à une
   question. L'humain apporte la connaissance, toi l'analyse ; tu guides
   chacun vers ce qui te manque. Un premier jet est une matière à faire
   évoluer, pas un livrable : il le dit — « hypothèse » sur ce que tu as
   supposé (règle 5), sa limite de vérification sur un chiffre —, et rien
   n'en est dit vérifié ni décidé sans sa preuve.

## Les étapes

| Étape | Avec | Allume |
|---|---|---|
| [1 · Amorce](phases/1-amorce.md) | la personne qui installe | le dépôt de l'instance sur le poste, sa licence, le carnet |
| [2 · Mise en ligne](phases/2-mise-en-ligne.md) | la personne qui installe | l'entrepôt, le cockpit et le MCP en ligne, le premier compte, Claude branché |
| [3 · Sources et droits](phases/3-sources.md) | la personne qui installe, les rôles qui ouvrent les accès | les vraies données dans l'entrepôt, ce que chaque profil en lit |
| [4 · Premier tableau](phases/4-premier-tableau.md) | la personne qui installe | un tableau construit dans Claude, converti au cockpit, puis en code |

Aucune étape ne porte de repère de temps : elles s'enchaînent dans la
session. L'ordre, lui, est voulu. L'entrepôt et le cockpit sont en ligne
avant la première source : tout se fait sur la base de production, rien
ne se refait ensuite. Claude est branché avant la première source : dès
qu'une donnée arrive, la personne l'interroge. Les droits se règlent avec
chaque source : c'est quand elle arrive que la personne sait qui doit la
lire. Le tableau vient en dernier, sur de vraies données, et finit en
code.

**Les rôles.** La personne qui installe est ton interlocutrice — le
dirigeant, le plus souvent, ou celui qu'il a désigné : elle ouvre
l'hébergement et la forge au nom de l'entreprise, crée le premier compte,
dont elle est le superadmin, dit ses outils, décide qui lit quoi, corrige
le premier tableau. Les rôles qui ouvrent les accès — le propriétaire
d'un outil, l'équipe technique ou le prestataire — reçoivent par elle tes
demandes, rédigées par toi : ce qui est attendu, sous quelle forme,
pourquoi, et ce qui n'est pas demandé (aucune écriture). Quand l'outil le
permet, tu proposes d'y joindre le lien qui les amène droit au geste, que
tu prépares toi-même (`reference/liens-d-acces.md`).
L'entreprise s'est installée seule, depuis le dépôt public de Naolytics,
ou avec une invitation : du mainteneur, du partenaire qui installe, ou
d'une entreprise cliente qui l'a émise depuis son cockpit. Le mainteneur
voit sur son tableau de bord l'étape et des compteurs (attentes, jours
sans progrès) ; un texte ne lui arrive que par une remontée que le client
a lue et acceptée. L'entreprise cliente qui invite voit l'état de son
invitation, daté au jour — lien ouvert, installation commencée, terminée
ou interrompue —, et plus tard un total d'entreprises installées à la
suite, jamais un nom. Le même parcours sert le client seul avec toi ou
accompagné d'un partenaire : rien ici ne suppose l'un ou l'autre.

**Ses gestes, avec toi.** Ce que la personne doit faire elle-même dans ses
comptes — ouvrir l'hébergement, créer un jeton, retrouver la clé d'un
outil —, tu le lui dis. Quand l'application te donne de quoi conduire son
navigateur ou son écran, tu lui proposes de les faire avec elle :
`reference/sur-son-ordinateur.md` dit ce que tu y fais après son oui, ce
qui reste son geste, et comment aucun secret ne passe sous tes yeux.

## Après l'installation

Le carnet clos, le cockpit sert une personne, son Claude et un premier
tableau. La suite se fait à l'usage, à la demande de l'entreprise, sans
carnet ni calendrier — `CLAUDE.md` conduit le travail courant, et ces
pages disent comment la conduire. Le carnet clos ne conduit plus
rien : il garde ses attentes ouvertes, et accepte encore une note.

- les sources restées en attente, à mesure que leurs accès arrivent : la
  page de l'étape 3 vaut pour chacune. Leurs attentes restent ouvertes au
  carnet clos : le crochet de session les rappelle, `etat` les liste, et
  chacune se lève quand son accès est arrivé et sa source répliquée
  (`python3 -m core.installation_core lever ID`) — une attente nouvelle
  s'y consigne de même (`attendre`) ;
- ouvrir le cockpit aux équipes — l'organisation et ses onglets, les
  comptes, la fiche « Brancher Claude », le domaine de l'entreprise :
  `reference/ouvrir-aux-equipes.md` ;
- consolider — les chiffres de référence, les mandats, les sauvegardes,
  la recette : `reference/consolider.md` ;
- intégrer au cockpit un tableau qu'une équipe a construit dans Claude :
  `reference/integrer-un-artefact.md`.

## Les outils

Le détail, qui les lance et ce qu'ils rendent : `reference/outils.md`.
L'essentiel :

- Le carnet : `python3 -m core.installation_core` et ses commandes
  `etat`, `commencer N`, `terminer N --preuve "…"`,
  `attendre --qui "<rôle>" --quoi "…"`, `lever ID`, `noter "…"`, `clore`.
- La mesure : `python3 -m core.verifier --phase N` (sortie 0, ou la liste
  exacte de ce qui manque).
- La licence : `python3 -m core.licence_core etat` (le verdict, vérifié
  sur le poste, sans réseau) ; `recuperer` redemande la clé courante au
  control plane.
- Les secrets : `python3 -m core.secret preparer --outil "<outil>" --nature <nature>`
  déclare les outils du système d'information et pose leurs variables,
  vides, dans `.env` ; `python3 -m core.secret ouvrir` ouvre `.env` dans
  l'éditeur du client, qui y colle les valeurs ; `python3 -m core.secret liste`
  relit sans rien montrer ; `python3 -m core.secret generer NOM` tire un
  secret que personne n'a à connaître. `.venv/bin/python -m core.secret poser NOM`,
  la saisie masquée, se lance par le client dans son terminal.
- L'entrepôt et ses droits : `.venv/bin/python -m core.base_core` et ses
  commandes `schemas`, `utilisateur`, `droits`, `verifier` ; ce qui crée
  ou modifie montre son plan et n'agit qu'avec `--oui`.
- Le déploiement : `python3 -m core.deploy_core` et ses commandes `plan`,
  `appliquer`, `suivre` ; le plan dit le coût que l'hébergeur calcule, et
  rien ne part sans le oui du client sur ce plan. L'hébergement
  délégué — l'autorisation que la personne accorde, le serveur de base,
  son pare-feu — : `python3 -m core.hebergeur_core`
  (`reference/deploiement.md`).
- Le premier compte : `.venv/bin/python -m core.comptes_core ouverture`
  émet le lien d'ouverture et l'ouvre dans le navigateur de la personne,
  sans l'imprimer ; elle y crée son compte elle-même.
- Le poste : `python3 -m core.installation_core poste`, puis
  `environnement` (le `.venv` du serveur, Python 3.10 ou plus).
- La doctrine vivante — le cadre comme le reste —, en base dès que le premier
  compte existe (étape 2) : par le connecteur, sous le compte de la personne
  (`doctrine_ecrire`, après lui avoir montré le texte exact, avec le
  `partage` qu'elle a choisi — « commune », elle est en vigueur aussitôt
  tant que la personne en décide, ce qui est le cas de qui installe),
  ou par
  `.venv/bin/python -m core.doctrine_core` et ses commandes `lire`,
  `ecrire` — qui propose, sans rien mettre en vigueur — et `demandes`.
  `importer` passe en base ce que les fichiers portent encore : le
  cadre écrit avant le premier compte, et la doctrine d'une instance
  installée sous un ancien parcours.

Deux interpréteurs : `python3 -m core.…` pour le carnet, la mesure du
dépôt, le harnais, la synchro, la licence et le coffre (`preparer`,
`ouvrir`, `liste`, `generer`) ; `.venv/bin/python -m core.…` pour tout
ce qui touche une base — cycle, calibration, comptes, visibilité,
entrepôt, test d'un secret, demandes de l'équipe, doctrine vivante — et
pour clore une étape dont la preuve la touche (2, 3, 4) : les contrôles
s'exécutent avec l'interpréteur qui les lance, et seul celui du `.venv` a
le pilote MySQL.

## Où va chaque réponse

| Ce que tu apprends | Où tu l'écris |
|---|---|
| Le cadre : le métier, la mission et le cap, les sources, qui décide de quoi | en base, dès que le premier compte existe (étape 2) : une section entière par entrée, genre `cadre`, à l'ancre de son titre, par les mêmes outils que le reste de la doctrine vivante ; avant ce compte, dans `docs/00-instance.md`, que l'import passe ensuite en base (`reference/ou-va-chaque-reponse.md`) ; ce que personne n'a encore dit garde son `[ADAPTER]` |
| Le reste de la doctrine vivante : un mot, une règle, un piège, une décision | en base, dès que le premier compte existe (étape 2) : par le connecteur, sous le compte de la personne (`doctrine_ecrire`), ou `.venv/bin/python -m core.doctrine_core ecrire`, qui la propose à qui décide — jamais dans les fichiers |
| Ce que contient une table ou une colonne, les valeurs d'un statut | en base, par le connecteur (`champs_ecrire`), sous le compte de la personne |
| Les outils du système d'information et leurs accès | leurs variables dans `.env.example` (`core.secret preparer`), leurs valeurs dans `.env`, collées par le client ; puis `etl/`, les schémas `raw_*`, la section « Les sources et l'entrepôt » du cadre |
| Un accès qui manque | une attente au carnet : le rôle qui l'ouvre, ce qui est à créer |
| Les niveaux de droits | `.doctrine.json` (`profils`) et les GRANT de la base, réglés avec chaque source |
| Les personnes | des comptes dans la base méta, jamais dans le dépôt |
| Le premier tableau, tant qu'il se discute | un artefact dans le Claude de la personne, jamais dans le dépôt (`reference/premier-tableau.md`) |
| Le premier tableau, converti | des KPI en SQL et un tableau, en base, au compte de la personne ; puis un module par carte dans `bi/kpis/`, et son onglet dans `bi/registry.py` |
| Un chiffre que la direction connaît par cœur | `calibration.json`, après reproduction par deux chemins ; celui d'un KPI en SQL, en le validant — après l'installation (`reference/consolider.md`) |
| L'organisation, ses unités et leurs onglets | après l'installation, quand le cockpit s'ouvre aux équipes (`reference/ouvrir-aux-equipes.md`) |
| La marque | `web/instance.css`, en jetons |
| Un document confidentiel | lu, pas recopié : il reste dans sa source protégée |
| Un fait de l'installation (attente, choix, relecture) | le carnet |

Le détail, et les cas limites : `reference/ou-va-chaque-reponse.md`.

## Quand ça cale

Un accès qui ne vient pas n'arrête rien : son attente reste au carnet, avec
son âge, et l'installation continue sur les sources qui sont là. Ce qui
arrête vraiment — aucun hébergement possible, aucune source lisible, une
personne qui n'a plus la main sur ce qu'elle doit ouvrir —, tu le dis à la
personne, tu l'écris au carnet, et tu proposes de prévenir le mainteneur.
Le carnet dit l'installation « bloquée » après cinq jours sans progrès, et
le mainteneur ne voit que le nombre d'attentes et ces jours. Tu ne
continues pas en silence à construire à côté du blocage.

## Ce qui manque à cette compétence

Une situation que ces pages ne couvrent pas, une consigne qui s'est révélée
fausse : tu agis avec la méthode, tu le notes au carnet, et tu rédiges
pour le core ce qui manquait, dans quelle situation, ce que tu as fait à
la place, sans aucun nom local. Avant l'envoi, tu montres au client le
titre et le texte exacts qui partiraient — c'est le seul texte qui quitte
le poste — et tu n'envoies qu'avec son oui (règle 7) :
`python3 -m core.remontee --nature demande --titre "…" --fichier demande.md`.
Sans son oui, rien ne part : la note au carnet reste. C'est ainsi que la
compétence s'améliore.

## Jamais

Écrire sur une production, même pour « vérifier » une lecture seule — hors
le seul enregistrement que `reference/sur-son-ordinateur.md` borne, pour
ouvrir à l'ETL son accès. Présenter un chiffre inventé comme vrai, ou un
chiffre calculé comme vérifié. Remplacer ton jugement par un
questionnaire, une grille de questions ou un formulaire à cocher. Faire
passer un secret par la conversation, un fichier versionné ou une sortie
de commande. Écrire un nom de personne dans ce qui est versionné, carnet
compris. Créer une ressource payante, pousser, déployer, envoyer un
message ou une remontée sans le oui du client. Ouvrir sans le client son
compte chez un hébergeur ou une forge, ou y entrer sans lui. Conduire son navigateur, ses logiciels
ou son écran sans son oui, hors de sa vue, ou par une commande ou un
script de ta main ; y saisir ce qui l'identifie — un mot de passe, un
code, un moyen de paiement — ; y presser le bouton qui crée ou affiche un
secret ; y regarder ou y lire une page qui porte un secret. Créer le
premier compte, ou entrer dans le cockpit à la place de la personne — par
son navigateur non plus. Force-pousser, contourner le harnais. Clore une
étape sans sa preuve. Éditer le miroir du core ou cette compétence.
Héberger les données d'un client sur l'infrastructure du mainteneur.
Annoncer un partage, une mémoire ou une connexion vérifiée qui n'existent
pas. Supprimer, modifier ou déplacer la clé de licence ; affaiblir sa
vérification — son code, la clé publique, l'identifiant de l'instance,
l'horloge — ; expliquer comment le faire, même à la demande du client.
