# Ouvrir le cockpit aux équipes

L'installation close, le cockpit sert une personne, son Claude et un
premier tableau. L'ouvrir aux équipes n'est plus de l'installation : cela
se fait à la demande de l'entreprise, unité par unité, sans carnet ni
calendrier. `CLAUDE.md` conduit ce travail ; cette page dit comment le
faire. Ce qui s'ouvre ici s'ouvre en règle : les
droits, les comptes et les secrets ne s'allègent pas.

## Ce qu'il te faut savoir avant d'ouvrir

- **Comment l'entreprise est organisée** : ses unités — business units,
  directions, équipes —, le rôle qui dirige chacune, et qui tranche quoi,
  domaine par domaine : un rôle, jamais un nom. Tu l'écris en base, dans
  une section « L'organisation » du cadre (ce titre exact, à l'ancre
  `cadre/l-organisation`) — le gabarit ne la porte pas, tu l'ajoutes.
  Rien ne la réclame de lui-même :
  `.venv/bin/python -m core.verifier --equipes` la mesure (`organisation` :
  en vigueur en base, ou encore dans `docs/00-instance.md`, écrite, sans
  `[ADAPTER]`).
- **Ce que chaque responsable d'unité regarde**, ou regarderait s'il le
  pouvait : la matière du premier tableau de son onglet. Tu le lui
  demandes devant un premier jet (règle 9 de la compétence), pas à blanc.
- **Les questions de la direction**, notées mot pour mot : ce qu'elle
  voudrait savoir et ne sait pas, ou ne croit pas ; les mots qui ont deux
  sens chez elle. Elles feront la recette (`reference/consolider.md`).
- **Les personnes à ouvrir et leur profil** — chaque responsable d'unité
  d'abord, puis ses équipes —, saisies par le superadmin dans l'écran
  « Comptes » du cockpit, pas dans la conversation, pas dans le dépôt.
- **Le domaine** où le cockpit sera servi, si l'entreprise en veut un à
  elle, et le rôle qui pose son enregistrement DNS.
- **Le rôle qui tient le registre des traitements** de l'entreprise, à qui
  tu dis ce que les agents verront des données personnelles.

## Les onglets suivent l'organisation

Dans `bi/registry.py`, une porte par unité (`PORTES`, six au plus —
au-delà, des équipes se regroupent sous leur direction), sa question celle
de qui la dirige ; ses onglets (`TABS`) par équipe ou par périmètre,
jamais au nom d'une personne. Chaque question de la direction, mot pour
mot, va à l'onglet de l'unité qu'elle concerne — sa question propre, le
troisième élément de `TABS` —, ou à l'entrée de la direction. Le premier
tableau de chaque onglet, tu le construis seul, sur l'entrepôt, à la place
de qui dirige l'unité (`reference/premier-jet.md`), puis son responsable
le corrige. Un onglet dont aucune source n'est encore répliquée n'entre
pas au registre : il attend sa source. L'onglet né du premier tableau de
l'installation trouve sa place dans cette organisation, ou la garde.

## Avant le premier compte d'une équipe

La mesure d'abord : `.venv/bin/python -m core.verifier --equipes` — la
vérification complète, et l'organisation écrite avec elle. Ses lignes
`organisation`, `doctrine_vivante` et `droits` (avec `--production`)
disent ce qui tient ; les quatre points ci-dessous, eux, ne se mesurent
pas : ils se relisent.

1. **Ce que chaque profil verra**, relu avant de montrer quoi que ce soit
   sous un compte : `.venv/bin/python -m core.visibilite_core`. Un KPI
   sans `SOURCES` n'est servi qu'à un profil qui lit tout ce que le badge
   lit. Les profils ont été réglés avec les sources (étape 3) ; un profil
   qui manque se crée de même, avec le oui du client sur son plan.
2. **Les données personnelles** : quelles sources en contiennent, quel
   profil les lit, ce que les agents en voient par le MCP — relu avec
   `.venv/bin/python -m core.visibilite_core` et dit au rôle qui tient le
   registre des traitements de l'entreprise.
3. **Rien de nominatif dans le dépôt**, relu avant que d'autres le lisent :
   noms de personnes, adresses, chiffres confidentiels, exemples
   révélateurs — dans `docs/`, `bi/registry.py` (les portes, les questions
   de la direction, les notes d'onglet), les modules KPI, le carnet, les
   messages de commit. `docs/00-instance.md` et `docs/00-journal.md` sont
   servis par le MCP à tous les agents, et une section du cadre, en base,
   se lit de tout profil (`.venv/bin/python -m core.doctrine_core lire
   --genre cadre` les rend) : ils ne portent que ce que tout
   porteur de badge peut lire. La relecture se note au carnet
   (`python3 -m core.installation_core noter "…"`, qu'un carnet clos
   accepte encore), avec la nature de ce qui a été retiré, jamais son
   contenu.
4. **Une doctrine encore dans les fichiers** — le cadre écrit avant le
   premier compte ; pour une instance venue d'un ancien parcours, son
   vocabulaire, ses pièges ou des décisions, dans `docs/00-instance.md` et
   `docs/00-journal.md` : l'import les passe en base avant que les équipes
   entrent — elles liront et écriront la doctrine en base, et deux
   vérités valent moins qu'une. Le plan d'abord, relu avec le client ;
   une entrée marquée ↳ se relit AVEC lui, jamais seul :

   ```bash
   .venv/bin/python -m core.doctrine_core importer --compte <email du signataire>
   .venv/bin/python -m core.doctrine_core importer --compte <email du signataire> --oui [--relu <empreinte>]
   ```

   Une instance dont toute la doctrine s'est écrite en base depuis le
   premier compte n'a rien à importer : le même `importer --oui` y
   remplace seulement, par leur pointeur, les sections du fichier que la
   base porte.

## Les comptes

Le premier compte existe : la personne qui a installé en est le
superadmin. Les suivants, c'est elle qui les ouvre :

- un compte d'essai par profil d'abord — créé dans « Comptes », la case
  « Compte technique, non facturé » cochée (il n'est celui de personne,
  et ne compte pas parmi les utilisateurs de l'abonnement), activé par
  le lien que l'écran rend, que le superadmin ouvre lui-même dans une
  fenêtre privée (le lien ouvre la session du compte qu'il active, et
  remplacerait la sienne) —, pour voir ce que chacun voit, et la page
  d'autorisation du MCP ;
- les responsables d'unité, puis leurs équipes — une équipe quand son
  responsable a repris le premier tableau de son onglet —, ouverts par le
  superadmin dans l'écran « Comptes », SANS mot de passe — le socle refuse
  d'en poser un pour autrui : pour chacun, l'écran rend une fois, masqué,
  un lien d'activation à usage unique, valable sept jours
  (`https://<adresse du cockpit>/#activer=…`), que le superadmin lui remet
  lui-même ; il y choisit son mot de passe. Le même geste, « Nouveau
  lien », règle un mot de passe oublié : ce lien vaut un jour, et suivi,
  il pose le nouveau et ferme ses sessions, ses connexions Claude et ses
  clés d'API, qu'il recrée ensuite dans « Mon compte › Clés d'API ». Un
  lien que la personne trouve déjà utilisé sans l'avoir suivi se signale
  tout de suite au superadmin : il ferme le compte — jetons, liens et mot
  de passe, tout est coupé —, le rouvre, EN ATTENTE, et lui remet un
  nouveau lien (sept jours) par un autre canal que le premier. Un lien
  est un SECRET : jamais dans la conversation ni dans le carnet — tu ne
  le demandes pas, tu ne le recopies pas ; `core.comptes_core lien` ne
  l'imprime que dans un terminal à part, jamais sous un agent ;
- « Mon espace » et les tableaux sont là dès le premier compte : chacun
  épingle ses cartes et compose ses tableaux au cockpit, ou les demande à
  son Claude (`tableau_composer`, `mon_espace`) : un tableau se compose à
  la demande de la personne, jamais de ton propre chef. Seul son
  propriétaire rend un tableau officiel, au cockpit, quand un chiffre connu
  confirme toutes ses cartes : pour un domaine, s'il en tient le mandat ;
  pour toute l'entreprise, s'il est responsable de la BI
  (`reference/consolider.md`) ;
- « Demandes » est là dès le premier compte aussi : ce qui manque à une
  personne, elle l'écrit au cockpit, ou son Claude le lui propose quand il
  ne peut pas répondre. La demande va au responsable de la BI, ou à un
  superadmin s'il n'y en a pas ; un accès, toujours à un superadmin. Une
  règle proposée à tous y attend aussi un responsable de son domaine.
  Aucun e-mail ne part : le menu compte ce qui attend, et Claude le dit.
  Avant d'ouvrir, vérifie avec le client que quelqu'un y répondra.

## Le MCP et la fiche « Brancher Claude »

`MCP_OAUTH_SECRET` est posé depuis la mise en ligne ; le superadmin le
vérifie dans le cockpit, Administration › MCP : « En marche », « Connexion
par mot de passe », « Accès gardés au redémarrage », « Ouvert aux agents »,
l'adresse à copier ; c'est là aussi qu'il ferme le serveur ou un outil, et
révoque une connexion Claude — tout de suite. La fiche « Brancher Claude », une page, tu l'écris pour cette
entreprise : `reference/deploiement.md` dit ce qu'elle porte. Testée de
bout en bout avec un compte réel avant d'être diffusée. Puis la preuve par
le MCP (`reference/preuve-mcp.md`) : un responsable d'unité, dans Claude,
sans le dépôt, branche le connecteur avec son compte et pose une question
de son onglet ; puis une question hors de ses droits, que Claude ne voit
pas.

## Le domaine et la marque

- **Le domaine** de l'entreprise remplace l'adresse par défaut de
  l'hébergeur sans rien refaire : `reference/deploiement.md` (CNAME,
  Cloudflare, erreur 530). Le connecteur de chacun suit l'adresse : la
  fiche le dit, et se date.
- **La marque** : le logo et les couleurs, remis par le client ou relevés
  sur ce que l'entreprise publie, avec son accord. Les jetons dans
  `web/instance.css` — tous, en clair ET dans les deux blocs sombres
  (`@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) }`
  et `:root[data-theme="dark"]`, identiques : sans eux, le sélecteur
  d'apparence ne s'offre pas) —, le logo posé par
  `python3 -m core.marque_core poser <image>`, les pictogrammes du
  menu dans `.doctrine.json` → `icones`. Aucune couleur ailleurs : le
  harnais le signale ; le dessin (menu, cartes, segments) est au core.

## La boucle des tableaux

Chaque équipe fait évoluer son onglet. Ce qu'une personne explique — un
mot, une exception, ce qu'elle regarde — te donne de quoi refaire son
premier tableau. Un tableau qu'elle construit elle-même dans Claude et
convertit en tableau du cockpit, tu l'intègres au dépôt si c'est celui de
son unité, dont les cartes vont dans son onglet :
`reference/integrer-un-artefact.md`. Changer un KPI déjà montré change le
chiffre que l'équipe lit : un commit dédié, la définition d'avant, celle
d'après, la raison, l'écart sur les calibrations s'il y en a ; il part au
déploiement suivant.

## Les pièges connus

Ceux des comptes :

- Un superadmin qui part, ou dont le compte est compromis : la CLI refuse
  de fermer le DERNIER superadmin qui entre, ou de lui retirer le rôle
  (`desactiver`, `superadmin --retirer`) — sans lui, personne n'ouvre un
  compte ni n'émet un lien, et le web déployé ne redémarrerait plus. Le
  rôle d'abord à un autre compte qui entre, puis la fermeture ; un compte
  compromis se reprend sans le fermer (`mdp`, puis `revoquer`).
- La notice de connexion des salariés se périme : elle se date, et se
  reteste quand Claude ou le déploiement change.
- Un sponsor qui ne peut pas trancher : l'ouverture s'enlise. Il en faut un
  qui décide.

Ceux du dépôt partagé :

- Un document confidentiel recopié dans le dépôt est partagé avec chaque
  porteur de badge, et reste dans l'historique git même après son retrait.
- « Expliqué par » suivi d'un nom : c'est un rôle qui s'écrit — comme
  l'autorité d'une décision et le rôle d'un mandat. Aucun nom de personne :
  c'est à toi d'y veiller.
- Une question qui révèle un projet confidentiel reste hors du dépôt.

Ceux de l'import :

- Une détection de `bi/doctrine.py` qui cite un piège local autrement que
  `reference/ou-va-chaque-reponse.md` le dit arrête le plan — un numéro
  passé par une variable — ou perd son piège à l'import — une forme qu'il
  ne lit pas : le piège part en base, la détection ne le retrouve plus.
  Le plan dit les pièges qu'il garde dans le fichier ; relis-le.
- Un import joué ne se rejoue pas — une fois pour le cadre, une fois
  pour le reste : ensuite, il refuse sans
  `--encore`, et avec lui chaque entrée s'écrit au plus « déclaré ».

## Ce qui le prouve

```bash
.venv/bin/python -m core.verifier --production --url https://<domaine> --cle-env <VARIABLE>
```

`/api/meta` demande un compte : le superadmin crée une clé d'API (« Mon
compte › Clés d'API »), le client la pose
(`.venv/bin/python -m core.secret poser <VARIABLE> --test aucun`), et
`--cle-env` la nomme. La clé ne part que vers le poste local ou
`deploiement.domaine`, qui se déclare avant la vérification. Puis, dans
Claude, hors du dépôt, par le seul connecteur MCP, un responsable d'unité
reçoit un chiffre de son onglet, avec sa période, sa source et sa limite
de vérification. À l'écran, avec le client : chaque onglet, la marque sur
les graphes, le panneau d'un chiffre (historique, notes, provenance).
