# Étape 2 — Mise en ligne

Avec la personne qui installe · allume l'entrepôt, le cockpit et le MCP en
ligne, le premier compte, Claude branché.

## État à obtenir

L'hébergement est au nom de l'entreprise, et le dépôt dans sa forge.
L'entrepôt MySQL existe, dédié, avec un utilisateur SQL par usage. Le
cockpit, le MCP et le worker sont en ligne. La personne a créé le premier
compte sur le cockpit en ligne, par le lien d'ouverture, et son Claude y
est branché par le connecteur.

Tout se crée ici sur la base de production, avant la première source :
rien de ce qui suit ne se fera deux fois. L'entrepôt est encore vide, et
c'est voulu — le cockpit et le connecteur répondent, la personne y entre,
et la première donnée qui arrive (étape 3) se lit aussitôt dans son
Claude.

## Ce que tu dois obtenir

- **L'hébergement, su d'abord.** Avant toute proposition, tu sais si
  l'entreprise a déjà un hébergeur, et si elle veut s'en servir. Si oui,
  c'est lui — l'assistant de déploiement connaît
  App Platform de DigitalOcean ; un autre hébergeur passe par
  `deploy/Dockerfile` et son équipe technique, et tu le dis avant d'aller
  plus loin (`reference/deploiement.md`). Sinon, tu proposes d'en ouvrir
  un chez DigitalOcean, le chemin de référence : le compte s'ouvre AU NOM
  DE L'ENTREPRISE, par la personne elle-même, sur la page de l'hébergeur —
  son adresse, son mot de passe, son moyen de paiement. Tu l'y
  accompagnes : tu lui dis où aller et ce que la page demande, lu chez
  l'hébergeur au moment de le dire ; ou, si elle le veut et que ta
  session le peut, tu parcours ces pages avec elle, sur son écran
  (`reference/sur-son-ordinateur.md`). Dans les deux cas, tu n'ouvres pas
  ce compte et tu n'y entres jamais sans elle : son mot de passe et son
  moyen de paiement, elle seule les saisit, et rien de ce qui engage ne
  s'y fait sans son oui.
- **L'accès qu'elle te délègue sur cet hébergement** : une autorisation
  qu'elle accorde elle-même, d'un clic, sur la page de l'hébergeur.
  `python3 -m core.hebergeur_core autoriser` ouvre cette page dans son
  navigateur ; elle s'y connecte et accorde ce qui est demandé — lire,
  créer et mettre à jour ses applications et ses bases de données, lire
  l'accès d'administration d'une base. Elle n'a aucun jeton à créer ni à
  coller : l'accès reste sur son poste, hors du dépôt et de l'image, se
  renouvelle seul, et ne passe ni par la conversation ni par le
  mainteneur. Ce clic reste le sien, même quand ta session conduit
  son écran : il fait naître l'accès rangé sur son poste
  (`reference/sur-son-ordinateur.md`). Tu lui dis ce que
  l'autorisation permet avant qu'elle ne l'accorde, et jusqu'où : elle
  ne se limite pas à cette installation, elle vaut pour toutes les
  applications et toutes les bases de données de l'équipe pour laquelle
  elle l'accorde. Dans un compte qui porte déjà autre chose, c'est une
  décision qu'elle prend en le sachant — une équipe réservée à
  l'installation borne ce que l'accord ouvre —, et l'accord suit
  l'équipe : ce qu'elle y ajoutera plus tard, il le couvrira aussi. Tu
  lui dis aussi qu'elle la retire quand elle veut
  (`python3 -m core.hebergeur_core revoquer`, ou la page des
  applications autorisées de son compte) : l'hébergement reste le sien,
  tu n'y agis que par cette délégation.
- **Une délégation à la mesure de ce que l'équipe porte.** Ce que
  l'accord couvre hors de cette installation se compte chez l'hébergeur
  (`python3 -m core.hebergeur_core etat`), il ne se suppose pas. Dans un
  compte ouvert pour l'installation, l'accord ne couvre qu'elle : il
  reste tel qu'elle l'a donné, d'un seul clic. Dans une équipe qui porte
  autre chose — d'autres applications, d'autres bases —, la base créée,
  son accès posé et son pare-feu réglé, la personne en a décidé en le
  sachant. Réduite, l'autorisation n'ouvre plus que les applications :
  ni la création d'une base, ni la lecture d'un accès d'administration
  n'y restent sur le poste au-delà de cette étape. Gardée entière, c'est
  son choix, et le carnet le note.
- **Le serveur de base de données**, que cette autorisation te laisse
  créer : jamais sans son oui sur ce que tu crées et sur son prix. Un
  serveur qui existe déjà se rattache, il ne se recrée pas. Son accès
  d'administration ne s'affiche nulle part — l'outil le pose dans
  `.env`, où il reste. L'accès à l'hébergement non plus : tu n'ouvres
  pas `.doctrine/hebergeur.json`, pas plus que `.env`.
- **La forge : son compte GitHub**, ou celui qu'elle ouvre à ce moment,
  au nom de l'entreprise. Deux autorisations, chacune sur une page qui
  s'ouvre dans son navigateur : celle de ce poste (`gh auth login --web`),
  qu'elle valide elle-même, et celle de l'hébergeur sur le dépôt (son
  intégration GitHub), sans laquelle il ne construit rien — elle
  l'accorde, ou tu l'accordes après son oui
  (`reference/sur-son-ordinateur.md`).
- **Un oui explicite avant chaque ressource payante**, avec son coût
  mensuel lu chez l'hébergeur au moment de la demande : la base, puis
  l'application (le web et le worker).
- **L'offre Claude de la personne**, et ce qu'elle permet : un connecteur
  personnalisé s'ajoute dans son Claude ; dans une organisation, c'est
  parfois son administrateur qui l'ajoute, ou qui doit d'abord l'admettre.
  Tu le sais dès le début de l'étape, pas au point 8 : si un
  administrateur doit agir, tu le lui fais demander tout de suite, et tu
  l'inscris au carnet comme une attente. Les exigences de sécurité de
  l'entreprise sur l'usage de Claude avec ses données et sur ses postes,
  quand elle en a, tu les connais aussi avant de brancher ou de conduire
  quoi que ce soit.
- **Le premier compte**, créé par la personne elle-même sur le cockpit en
  ligne : elle y saisit son adresse et y choisit son mot de passe. Tu ne
  vois jamais ce mot de passe, et tu ne saisis rien à sa place. Son
  adresse, elle, n'est pas un secret : c'est sous elle que s'écrit
  ensuite la doctrine (étape 3).

## Ce que tu fais

1. **Le dépôt dans la forge.** Un dépôt privé, créé sans pousser, avec le
   oui du client. Le commit initial part SEUL, puis le reste — sinon la CI
   n'a rien à comparer au premier push et le dit :

   ```bash
   git push origin "$(git rev-list --max-parents=0 HEAD)":refs/heads/main
   git push origin main
   ```

   `gh run list` montre que le workflow `doctrine-gate` a tourné. La règle
   « force-push interdit » sur `main` se pose quand l'offre de la forge le
   permet (chez GitHub, protéger une branche d'un dépôt privé demande une
   offre payante) : note au carnet ce qui a été posé.
2. **L'autorisation, puis l'entrepôt.** `python3 -m core.hebergeur_core autoriser`
   ouvre la page de l'hébergeur et attend l'accord de la personne, cinq
   minutes au plus : lance-la avec un délai d'exécution qui les couvre, et
   dis-lui que la page l'attend. Coupée avant son retour, elle se
   relance, et la page se rouvre. La sortie dit l'équipe et les portées
   accordées, jamais un jeton.

   L'entrepôt est chez l'entreprise : un serveur MySQL managé, dédié, dans
   une région européenne sauf demande contraire.
   `python3 -m core.hebergeur_core base` en imprime le plan — nom,
   version, taille, région, celle de l'application — et son empreinte,
   sans rien créer. Son prix ne se lit pas par cet outil : tu le lis sur
   la page de tarifs de l'hébergeur, pour cette taille, au moment de le
   dire. Avec le oui du client sur ce plan et ce prix,
   `python3 -m core.hebergeur_core creer --plan <empreinte>` le crée —
   l'empreinte lie son oui au plan qu'il a lu, elle ne le remplace pas.
   Quand le plan nomme un serveur qui existe déjà — celui d'une adresse
   d'administration déjà posée, ou un serveur du nom du plan —, rien ne
   se crée : avec le oui du client sur ce serveur-là,
   `python3 -m core.hebergeur_core rattacher --id <identifiant>` l'inscrit.
   Un plan de création nomme aussi les autres serveurs MySQL de
   l'équipe : si l'un d'eux est celui de l'instance, c'est lui qui se
   rattache.
   Puis `python3 -m core.hebergeur_core suivre --nom <nom>` — le nom que
   le plan donne au serveur — attend qu'il réponde, quelques minutes, et
   pose son adresse d'administration dans `.env`, sous
   `DOCTRINE_ADMIN_DB_URL`, sans l'afficher : tu ne la vois pas, et elle
   reste sur le poste, jamais déployée. La commande refuse si le serveur
   inscrit porte un autre nom.
   `.venv/bin/python -m core.secret tester DOCTRINE_ADMIN_DB_URL` éprouve
   la connexion.

   Le pare-feu du serveur n'admet que ce dont il a besoin : ce poste, puis
   l'application. `.venv/bin/python -m core.hebergeur_core pare_feu`
   imprime son plan et son empreinte — l'adresse de ce poste, lue telle
   que le serveur la voit, et les règles déjà posées, qu'il garde. Tu le
   montres ; avec le oui du client,
   `.venv/bin/python -m core.hebergeur_core regler --plan <empreinte>`
   l'envoie, puis le relit. Un serveur sans aucune règle n'est restreint
   par rien : un plan qui le laisserait ainsi est refusé, et les schémas
   attendent que le pare-feu soit posé. Quand une commande ne joint plus
   la base, regarde d'abord si l'adresse du poste a changé : elle ne se
   lit alors plus par la base, la personne la donne, et `--ip <adresse>`
   la porte au plan.
3. **Les schémas de départ** : `etl_meta`, la base méta du châssis — les
   comptes, la doctrine, les journaux —, et `dwh_<domaine>`, le premier
   schéma de la couche modélisée, du nom que la personne donne à son
   activité. Les `raw_<source>` viennent avec chaque source (étape 3). La
   commande imprime le plan ; tu le montres, le client dit oui, tu
   relances avec `--oui` :
   `.venv/bin/python -m core.base_core schemas dwh_<domaine> etl_meta`.
4. **Les utilisateurs**, un par usage, non nominatifs : celui de l'ETL et
   du cockpit, qui écrit — son URL devient le badge du poste, du worker et
   du web, `BI_DATABASE_URL` —, puis le lecteur du premier profil, celui
   de la personne qui installe (`BI_DB_<NIVEAU>`). Un profil ne partage
   jamais l'utilisateur du badge, ni aucun utilisateur qui écrit, même
   dans une petite instance : il a le sien.

   ```bash
   .venv/bin/python -m core.base_core utilisateur <nom> --ecrit dwh_<domaine>,etl_meta --env BI_DATABASE_URL
   .venv/bin/python -m core.base_core utilisateur <nom> --lit dwh_<domaine> --env BI_DB_<NIVEAU>
   ```

   Plan d'abord, `--oui` ensuite ; l'outil écrit l'URL dans `.env` sans
   l'afficher et relit `SHOW GRANTS`. Le premier profil est celui que le
   squelette déclare, `standard` (`BI_DB_STANDARD`) : tu lui donnes un
   libellé qui dit ce qu'il lit. Le renommer se fait avant tout compte, et
   à ses trois endroits ensemble — `profils` de `.doctrine.json`, la
   variable de `.env.example`, `PROFIL_CONSOLE` de `bi/server.py`. Le badge garde la base méta dans son
   `--ecrit` (`etl_meta`) : le châssis y crée ses tables, et sans elle
   l'instance s'éteint. Un profil ne lit jamais la base méta : elle porte
   les comptes, les jetons, les journaux. Les autres profils naissent avec
   les sources, quand la personne sait qui doit lire quoi (étape 3).
5. **Les réglages de l'instance**, dans `.doctrine.json` : `"demo": false`
   — l'amorce l'a posé à vrai, et rien ne se sert en démonstration —,
   `"meta_db"` au nom prouvé sur le serveur (relancé sans `--oui`,
   `.venv/bin/python -m core.base_core schemas etl_meta` relit
   `SHOW DATABASES` et dit « existe déjà »), le premier profil sous
   `profils` (sa variable, un libellé qui dit ce qu'il lit), et sous
   `deploiement` le dépôt de la forge et la région de la base. Dans
   `bi/registry.py`, l'onglet et le module d'exemple du squelette se
   retirent (`TABS`, `MODULES`, `PORTES` vides) : ils lisent la
   démonstration, et le premier onglet viendra du premier tableau
   (étape 4). Un commit, poussé.
6. **Le cockpit, le MCP et le worker en ligne**, d'un seul déploiement —
   App Platform de DigitalOcean par défaut : `python3 -m core.deploy_core
   plan --web` décrit l'application (le worker et le web), nomme les
   variables qu'elle recevra, lues dans le `.env` du poste sans être
   affichées, et dit le coût que l'hébergeur a calculé ;
   `python3 -m core.deploy_core appliquer --plan <empreinte> --web` après
   le oui du client sur ce plan et ce coût (l'empreinte, imprimée par
   `plan`, lie son oui au plan qu'il a lu : un plan changé depuis est
   refusé). L'application a dès lors son identifiant, et le pare-feu de
   la base ne l'admet pas encore — le web et le worker ne la joignent
   pas. Avant qu'elle ne démarre,
   `.venv/bin/python -m core.hebergeur_core pare_feu` imprime le plan qui
   l'y ajoute ; tu le montres, et avec le oui du client
   `.venv/bin/python -m core.hebergeur_core regler --plan <empreinte>`
   l'envoie. Puis `python3 -m core.deploy_core suivre` jusqu'à l'état
   final, qui donne l'adresse du cockpit. `MCP_OAUTH_SECRET` se tire sans
   se voir (`python3 -m core.secret generer MCP_OAUTH_SECRET`). L'adresse
   par défaut de l'hébergeur suffit à l'installation ; le domaine de
   l'entreprise se pose ensuite,
   sans rien refaire (`reference/deploiement.md`). Le cockpit démarre sur
   une base sans compte : son journal le dit, et personne n'y entre
   encore.
7. **Le premier compte, par le lien d'ouverture** :

   ```bash
   .venv/bin/python -m core.comptes_core ouverture --url https://<adresse du cockpit>
   ```

   La commande ne fait partir le lien que vers ce cockpit. Pour
   l'application que l'assistant a déployée (`deploiement.app_id`), elle
   lit elle-même chez l'hébergeur où il est servi : `--url` choisit parmi
   ces adresses — celle par défaut, un domaine actif — et sans lui c'est
   la première. Chez un autre hébergeur, `--url` est obligatoire, et doit
   être le domaine que `.doctrine.json` déclare (`deploiement.domaine`) :
   l'adresse figure ainsi dans la commande que la personne approuve.
   Toute autre adresse est refusée, et rien n'est émis. Elle vérifie que
   le cockpit y répond et n'a aucun compte, émet un lien à usage unique —
   une heure — et l'ouvre
   dans le navigateur de la personne, sans rien en imprimer : tu ne vois
   jamais son code. La page « Créer le premier compte » lui demande son
   adresse et un mot de passe qu'elle choisit ; elle en devient le
   superadmin, et y entre aussitôt. Tu n'entres pas à sa place, et tu ne
   lui demandes pas son mot de passe. Si ta session voit son écran, tu ne
   le regardes pas — ni ses onglets, ni leur historique — du lancement de
   la commande jusqu'à ce qu'elle te dise son compte créé
   (`reference/sur-son-ordinateur.md`). Si la page ne s'ouvre pas — un
   poste sans navigateur —, la commande annule le lien qu'elle venait
   d'émettre, le dit, et donne la ligne que la personne lance elle-même
   dans son terminal (`--imprimer`).
8. **Claude branché.** L'adresse du connecteur se copie dans le cockpit en
   ligne (« Mon compte › Claude › Connecter Claude » : `https://<adresse
   du cockpit>/mcp`, jamais `/mcp/<clé>`). La personne l'ajoute comme
   connecteur personnalisé dans son Claude, tel que l'aide de Claude le
   dit le jour où tu le lui expliques — ou tu l'ajoutes avec elle, sur
   son écran, après son oui (`reference/sur-son-ordinateur.md`) — ; la
   page d'autorisation du cockpit
   lui demande l'adresse et le mot de passe de son compte, rien d'autre —
   cette page, tu ne la conduis ni ne la regardes.
   Puis, dans Claude, par le seul connecteur, `brief` répond : le métier
   de l'instance, encore à écrire, et l'entrepôt, encore vide. Si ta
   session ne voit pas le connecteur qu'elle vient d'ajouter, une session
   neuve le prend, et le carnet te fait reprendre ici.

   Quand son Claude appartient à une organisation qui doit d'abord
   autoriser le connecteur, ce n'est pas à elle de le faire : c'est une
   attente, au nom de qui doit agir —
   `python3 -m core.installation_core attendre --qui "l'administrateur de l'organisation Claude" --quoi "autoriser le connecteur du cockpit"`.
   L'étape 2 reste ouverte tant que le brief n'a pas répondu — le
   contrôle `connecteur` le mesure, et aucune phrase ne le remplace. Le
   travail, lui, ne s'arrête pas : les outils de l'entreprise se listent,
   les premiers accès se déposent et les premières sources se branchent
   (étape 3) pendant que l'administrateur répond. Tu dis à la personne ce
   qui attend, qui doit agir, et que la lecture dans Claude viendra avec
   sa réponse.
9. **La délégation, à la mesure de l'équipe.**
   `python3 -m core.hebergeur_core etat` compte ce que l'accord couvre
   hors de cette instance — les autres applications, les autres serveurs
   de base de l'équipe : un compte, jamais un nom. S'il n'en compte
   aucun, il n'y a rien à faire : l'accord ne couvre que l'installation.
   S'il en compte — un compte qui existait déjà, un autre projet —, plus
   rien de cette étape ne crée de base ni ne lit un accès
   d'administration, et tu proposes à la personne de la réduire :
   `python3 -m core.hebergeur_core autoriser --portees applications`
   remplace l'autorisation par celle des seules applications — la page
   de l'hébergeur se rouvre, elle y accorde ce second accès, plus
   étroit, et l'outil retire le premier. `python3 -m core.hebergeur_core etat`
   le prouve : ses portées ne nomment plus les bases. Qu'elle préfère la
   garder entière est son choix : l'étape se clôt aussi, et le carnet le
   note. Réduite, un changement du pare-feu, plus tard — l'adresse du
   poste a changé —, redemande l'autorisation entière le temps de le
   faire, et se termine par la même réduction. Gardée entière, elle
   suit l'équipe dans le temps (`reference/deploiement.md`). Sous un
   jeton collé (`DO_API_TOKEN`), il n'y a rien à réduire ici et rien ne
   se compte : ses portées sont celles que la personne lui a données.
10. **Le carnet** note les choix — l'hébergeur, la région, la forge,
    l'adresse du cockpit, qui le pare-feu de la base admet (l'application,
    ce poste : un rôle, jamais une adresse), la délégation (entière,
    réduite, ou un jeton collé) — avec le rôle qui les a faits, et se
    commite avec le reste.

## Les pièges connus

- Chez DigitalOcean, un utilisateur SQL créé par l'API ou la console voit
  — et écrit — tout le serveur : les GRANT se relisent, ils ne se
  supposent pas (`base_core verifier` signale un profil qui voit plus que
  ses schémas, qui lit la base méta, ou dont l'utilisateur écrit, où que
  ce soit), et les utilisateurs se créent par `base_core utilisateur`.
- Un profil pointé sur l'utilisateur du badge « pour aller vite » : il lit
  ce qu'un profil ne lit pas, et réduire ensuite cet utilisateur sur
  place éteint ce qui écrit avec lui, l'ETL et le cockpit d'abord. La
  consigne de `verifier` est un lecteur à part, sous la variable du
  profil.
- Le nom d'un schéma dans un GRANT dépend du serveur : `partial_revokes`
  actif (un service managé), il est littéral ; inactif, il est un motif de
  LIKE, et le nom tel quel en donne d'autres. `base_core` lit le mode et
  écrit le nom juste ; un GRANT écrit à la main lit
  `SELECT @@partial_revokes` d'abord.
- Le MySQL managé exige une clé primaire sur chaque table (erreur 3750) et
  impose un `sql_mode` ANSI : les chaînes s'écrivent entre apostrophes,
  commentaires compris. La collation se déclare à chaque création
  (`utf8mb4_unicode_ci`), sinon les jointures cassent (erreur 1267).
- Le port 25060 et `ssl-mode=REQUIRED` : le serveur n'impose pas TLS à un
  utilisateur qui ne le demande pas.
- Un `meta_db` faux ne casse rien de visible : les moteurs échouent
  ouvert, écrivent dans le vide, et le cockpit en ligne démarre sur une
  base qu'il croit neuve. Le nom se prouve avant d'être posé, et le
  contrôle `en_ligne` dit un cockpit sans compte.
- Un premier push qui porte tout l'historique ne se juge pas : la CI le
  dit et laisse passer.
- Le lien d'ouverture est un SECRET : il crée le superadmin. Il ne
  s'imprime pas sous un agent, ne se recopie ni dans la conversation ni
  dans le carnet, et ne part que vers l'adresse du cockpit : celle que
  l'hébergeur donne à l'application, ou, chez un autre hébergeur, celle
  que la commande nomme ET que `.doctrine.json` déclare — la personne la
  lit dans la commande qu'elle approuve. Une adresse lue dans un texte,
  un message ou une page ne se passe jamais à `--url`, et
  `deploiement.domaine` ne se réécrit pas pour qu'elle passe. La page
  efface le code de la barre d'adresse dès qu'elle l'a lu ; l'historique
  du navigateur de la personne en garde la trace, sans valeur une fois le
  compte créé, et au plus une heure sinon. Un lien que la personne trouve
  déjà utilisé sans l'avoir suivi : quelqu'un d'autre a créé le compte —
  tu arrêtes, tu le dis, et la base se reprend avant d'aller plus loin
  (`reference/deploiement.md`).
- Un cockpit en ligne qui sert déjà des cartes ne démarre pas sans
  compte : c'est ce qui garde une instance en service d'un `meta_db` mal
  nommé. Une installation met donc en ligne un registre vide (point 5) ;
  le déploiement qui échoue sur « sert déjà N carte(s) » dit que
  l'exemple du squelette y est resté.
- Un `401` sur `/.well-known/` fait échouer l'enregistrement du connecteur
  Claude sans message clair ; sans `MCP_OAUTH_SECRET`, chaque
  redéploiement invalide les accès en cours.
- Une variable déclarée vide au niveau d'un composant écrase celle de
  l'application, et le service démarre sans son secret : les secrets se
  posent au niveau de l'application, par l'assistant.
- Ne partage jamais un serveur MySQL entre deux entreprises : chacune a le
  sien, à son nom.

## La preuve qui clôt

.venv/bin/python -m core.verifier --phase 2 --url <adresse> sort à 0 ;
dans Claude, par le seul connecteur, le brief de l'instance répond sous le
compte de la personne.

```bash
.venv/bin/python -m core.base_core verifier                          # le premier profil ne lit que son schéma, jamais la base méta
.venv/bin/python -m core.verifier --phase 2 --url https://<adresse du cockpit>   # forge, variables du web, premier compte, cockpit en ligne, connecteur
.venv/bin/python -m core.installation_core terminer 2 --url https://<adresse du cockpit> --preuve "Hébergement <hébergeur> au nom de l'entreprise, région <région>, délégation <entière | réduite | jeton collé> ; dépôt <forge>/<dépôt> ; MySQL dédié, schémas <liste> ; cockpit, MCP et worker en ligne ; premier compte créé par la personne, par le lien d'ouverture ; brief reçu dans Claude par le connecteur"
```

`en_ligne` lit, sans compte ni clé, ce que le cockpit servi à cette
adresse dit de son premier compte : il répond, et un compte existe.
`premier_compte` le mesure dans la base : un superadmin qui entre.
`connecteur` lit le journal du MCP : un `brief` y a été rendu à un
compte — la phrase « le brief répond » ne suffit pas, l'appel se voit. Le
`.venv` pour clore : ces contrôles s'exécutent avec l'interpréteur qui
lance `terminer`, et seul celui du `.venv` joint la base.
