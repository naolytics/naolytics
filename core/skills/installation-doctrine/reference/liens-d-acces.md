# Les liens d'accès, pour les administrateurs des outils

La personne qui installe n'administre pas tous ses outils : la paie est
tenue ailleurs, la suite bureautique par un prestataire, la caisse par
un responsable de site. Pour chacun de ces outils, l'accès de l'ETL
dépend d'un geste que seul son administrateur peut faire. Tu proposes
alors de préparer toi-même le lien qui amène cet administrateur droit à
ce geste — la page où l'accès s'autorise ou se crée, déjà réglée sur la
lecture seule quand l'outil le permet — et le message qui l'accompagne.
La personne l'envoie ; l'administrateur ouvre, relit, accorde.

Ce lien ouvre à l'ETL l'accès d'une source. Ce n'est pas le lien d'un
compte du cockpit, que l'écran « Comptes » rend et que seul son
destinataire ouvre (`reference/ouvrir-aux-equipes.md`).

## Quand le proposer

- **Dès que la liste des outils est dressée** (étape 3), pour chaque
  outil dont l'accès n'est pas entre les mains de la personne. Elle te
  dit qui l'administre — un rôle au carnet, jamais un nom.
- **Proposé, jamais supposé.** Tu dis ce que le lien ouvrira, ce qu'il
  accordera et à qui il part ; elle choisit le lien, la demande écrite
  seule, ou d'attendre (règle 7).
- **Quand l'outil le permet.** Tous n'ont pas une telle adresse. Tu le
  sais en lisant la documentation officielle de l'outil, au moment de le
  proposer — jamais de mémoire, jamais deviné. Quand elle n'en donne
  aucune, tu le dis, et la demande écrite reste, avec le chemin des
  menus.
- **Après l'installation aussi**, pour une source qui se branche plus
  tard : cette page vaut pour elle.

## Ce qu'est un tel lien

Une adresse du domaine officiel de l'outil, et de lui seul : ni
raccourcisseur, ni adresse intermédiaire, ni adresse du mainteneur. Dans
l'ordre de préférence :

1. **Une autorisation donnée à une identité que l'entreprise tient
   déjà.** L'identité technique qui lira — un compte de service, une
   application déclarée, un utilisateur réservé à l'ETL — se crée par la
   personne qui installe, dans son propre espace ; le lien amène
   l'administrateur à la page où il lui accorde la lecture : un
   consentement d'administrateur, une délégation, une invitation en
   lecture seule. L'accord s'enregistre chez l'outil.
2. **La page de création d'une clé en lecture seule, déjà réglée** — son
   nom, ses portées —, quand la documentation de l'outil donne la forme
   de cette adresse. L'administrateur crée la clé et la remet à la
   personne qui installe, par le canal que l'entreprise réserve à ses
   secrets — jamais dans la réponse au message : une clé revenue ainsi
   est compromise, elle se révoque et se refait.
3. **À défaut, la page exacte de l'administration de l'outil** où l'accès
   se crée, et le chemin des menus qui y mène.

Le lien ne porte que ce qui n'est pas un secret : l'identifiant public
d'une application ou d'un compte de service, le nom donné à la clé, des
portées. Jamais une clé, un mot de passe, le secret d'une application ou
un jeton ; jamais une donnée de l'entreprise.

Un lien dont l'acceptation renvoie un code ou un jeton vers une adresse
de retour ne s'envoie pas : ce retour est un secret en route, et rien
dans l'instance ne le reçoit pour un outil. Tu ne montes rien pour le
recevoir, et tu ne demandes pas à l'administrateur de recopier l'adresse
sur laquelle il arrive. L'outil qui n'autorise qu'ainsi se branche par
une clé que son administrateur crée (2 ou 3).

## Comment tu le construis

- **Sur la forme que la documentation donne.** La forme de l'adresse,
  ses paramètres et le nom des portées changent : tu les recopies de la
  page lue, et tu gardes l'adresse de cette page — elle va dans le
  message, pour que l'administrateur vérifie. Une forme d'adresse qui
  n'est pas documentée ne s'invente pas : tu donnes la page exacte et le
  chemin des menus (3).
- **La lecture seule, et rien de plus large que ce que l'extracteur
  lira.** Une portée d'écriture, d'administration ou « tout » ne se
  demande jamais, même « pour être tranquille ». Le périmètre compte
  autant que la portée : un consentement d'administrateur vaut souvent
  pour toute l'organisation — chaque boîte, chaque espace, chaque
  utilisateur. Quand l'outil sait le restreindre (à une identité, un
  groupe, un espace), tu demandes le plus étroit. Un outil qui n'ouvre
  pas en lecture seule, ou pas plus étroit, ce qu'il faut, tu le dis à
  la personne avant de rien construire : c'est elle qui décide si la
  source vaut cet accès.
- **L'identité technique se crée chez la personne**, avec toi si sa
  session le permet (`reference/sur-son-ordinateur.md`) : son secret
  naît chez elle et va dans `.env` ; seul son identifiant public entre
  dans le lien.
- **Tu relis le lien avant de le montrer** : le domaine est celui de
  l'outil, tel que sa documentation l'écrit ; les portées sont celles
  que tu as annoncées ; il ne porte ni secret, ni donnée de l'entreprise,
  ni adresse de retour qui recevrait un code ou un jeton. Tu ne l'ouvres
  pas à la place de l'administrateur.

## Le message qui l'accompagne

Tu l'écris pour cet administrateur et cet outil : il n'y a pas de modèle
(règle 3). Il dit ce que le lien ouvre, et sur quel domaine ; ce qu'il
accorde, portée par portée, en mots simples, et sur quel périmètre — une
identité, ou toute l'organisation ; ce qu'il n'accorde pas — aucune
écriture — ; à quoi sert cet accès et qui le demande ; le chemin des
menus qui mène à la même page, pour qui préfère ne pas suivre un lien ;
où l'accès se retire ; et, quand une clé en naît, comment elle se remet.
Tu le montres à la personne, et c'est elle qui l'envoie, de sa
messagerie (règle 7) : un lien envoyé par quelqu'un que l'administrateur
connaît se suit ; un lien venu d'ailleurs se signale, et il aurait
raison.

## Ce qui va au carnet

L'attente : le rôle qui administre l'outil, et ce qui est attendu de lui
(`python3 -m core.installation_core attendre --qui "<rôle>" --quoi "…" --phase 3`).
Ni le lien, ni un identifiant, ni un nom de personne (règle 8) : le lien
reste dans la conversation et dans le message de la personne. Une
relance se rédige de même, quand l'âge de l'attente le demande ; elle
part encore par elle.

## Quand l'accès est accordé

Tu l'apprends de la personne, puis tu le mesures : la clé remise est
« posée » (`python3 -m core.secret liste`), l'extracteur lit. Les droits
effectifs se relisent comme pour tout compte source (étape 3, point 4) :
une case cochée plus large, chez l'administrateur, donne un accès qui
peut écrire — il se signale à son propriétaire et ne sert pas. Puis
l'attente se lève (`python3 -m core.installation_core lever ID`).

## Les pièges connus

- Un lien reconstitué de mémoire mène à une page qui n'existe plus, ou
  demande des portées renommées : l'administrateur, qui ne te connaît
  pas, ne clique pas deux fois.
- Demander large pour ne pas redemander : l'accès large est refusé, ou
  pire, accordé.
- Un message sans le chemin des menus laisse à l'administrateur prudent
  le choix entre suivre un lien qu'il n'attendait pas et ne rien faire.
