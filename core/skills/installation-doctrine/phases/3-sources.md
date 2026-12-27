# Étape 3 — Sources et droits

Avec la personne qui installe, les rôles qui ouvrent les accès · allume
les vraies données dans l'entrepôt, ce que chaque profil en lit.

## État à obtenir

Tous les outils du système d'information sont déclarés, en une fois.
Chacun est répliqué dans l'entrepôt à fréquence fixe, sa santé mesurée, ou
attendu au carnet — l'accès à créer, et le rôle qui l'ouvre. Pour chaque
source répliquée, ce que chaque profil lit est décidé avec la personne,
posé et relu sur la base. Ce que les données montrent est écrit dans la
doctrine, en base.

Deux temps, dans cet ordre : la liste entière d'abord, les accès ensuite,
à mesure. La personne dit tous ses outils d'un coup ; chacun avance dès
que son accès est là, et aucun n'attend les autres. Une source en attente
ne retient ni les droits des sources présentes, ni le premier tableau,
ni la fin de l'installation : elle reste au carnet, et cette page vaut
pour elle le jour où son accès arrive.

## Ce que tu dois obtenir

- **La liste de TOUS les outils qui composent son système d'information,
  en une fois** : chaque logiciel où vit l'activité — la vente et
  l'encaissement, la comptabilité, la banque, la paie, le planning, la
  relation client, la boutique en ligne, les fichiers tenus à la main —,
  ce que chacun porte, et comment on y accède : une base de données, une
  API, un compte (identifiant et mot de passe), des fichiers exportés. Tu
  ne les demandes pas un par un au fil de l'eau : la liste se dresse
  entière, puis les accès se fournissent.
- **Les accès, à mesure** : ceux que la personne détient déjà, collés par
  elle dans `.env` maintenant — jamais dans la conversation ; pour chaque
  autre, l'accès en lecture seule à créer, où il se crée dans l'outil, et
  le rôle qui l'ouvre. Dans l'ordre de préférence : une réplique
  existante, un export récent, un compte en lecture seule pour l'ETL (une
  clé d'API aux seuls droits de lecture pour un logiciel en ligne).
- **Pour chaque source qui arrive, qui doit la lire** : c'est au moment
  où une source entre que la personne sait ce qu'elle veut rendre
  accessible, et à qui. Tu lui montres ce que la source porte — ce qui
  est nominatif, ce qui est financier, ce qui est banal —, et elle décide
  les niveaux de droits : des niveaux, jamais des personnes.
- **L'explication de ce que les données montrent** : comptes de test ou
  internes, pics, ruptures, migrations, reprises, champs détournés de leur
  usage, le sens des statuts. Tu mesures d'abord ; tu demandes le sens de
  ce que tu as mesuré, à la personne qui le sait.
- **Les sources qui portent des données personnelles**, et le rôle qui
  tient le registre des traitements de l'entreprise, s'il existe.

## Ce que tu fais

1. **Tous les outils déclarés, en une commande**, chaque `--nature` rangée
   sous l'`--outil` qui la précède :

   ```bash
   python3 -m core.secret preparer --outil "<outil>" --nature api --outil "<autre outil>" --nature base --nature fichiers
   ```

   Les natures et les variables qu'elles posent : `base`, l'URL de sa
   base de données (`<OUTIL>_URL`) ; `api`, une clé ou un jeton
   (`<OUTIL>_TOKEN`) ; `identifiants`, un compte (`<OUTIL>_EMAIL` et
   `<OUTIL>_PASSWORD`) ; `fichiers`, le dossier du poste où se déposent
   ses exports (`<OUTIL>_DOSSIER`) ; `autre`, un accès à préciser
   (`<OUTIL>_ACCES`). Un outil peut en avoir plusieurs. Les variables
   s'écrivent, étiquetées et sans valeur, dans `.env.example`, et chacune
   attend, vide, dans `.env`. La commande se rejoue sans doublon quand un
   outil s'ajoute. Puis la liste va au carnet —
   `python3 -m core.installation_core noter "<n> outils déclarés : <noms des logiciels et natures d'accès>" --phase 3`
   — et dans la section « Les sources et l'entrepôt » du cadre, en base
   (`reference/ou-va-chaque-reponse.md`), comme « déclaré » : des noms de
   logiciels, jamais une valeur.
2. **Les accès déjà là, collés par la personne.**
   `python3 -m core.secret ouvrir` ouvre `.env` dans l'éditeur de texte du
   poste et nomme les variables à remplir. Tu lui dis, nom par nom, ce
   qu'elle y colle et où elle le trouve chez chaque outil — lu dans la
   documentation publique de l'outil au moment de le dire, jamais de
   mémoire —, un accès en lecture seule chaque fois que l'outil le permet.
   Une clé qu'elle peut créer elle-même se crée dans la session : ce
   n'est pas une attente. Si elle le veut et que ta session le peut, tu
   vas jusqu'à la page de la clé avec elle, sur son écran, `.env` refermé
   d'abord (`reference/sur-son-ordinateur.md`). Elle enregistre, ferme le
   fichier et te le dit : tu ne lis jamais `.env`.
   `python3 -m core.secret liste` dit pour chaque variable « posé »,
   « absent » ou « à revoir », avec sa raison ;
   `.venv/bin/python -m core.secret tester <NOM> --test mysql` éprouve une
   URL de base — une clé d'API, l'extracteur l'éprouvera.
3. **Les accès qui manquent, au carnet, sans attendre.** Pour chacun, tu
   rédiges la demande que la personne transmet — ce qui est attendu, sous
   quelle forme, pourquoi, et ce qui n'est pas demandé (aucune écriture) —
   et tu consignes l'attente :
   `python3 -m core.installation_core attendre --qui "<rôle>" --quoi "…" --phase 3`.
   Quand l'accès dépend de l'administrateur de l'outil, tu proposes à la
   personne de préparer toi-même le lien qui l'amène droit au geste — la
   page où l'accès s'autorise ou se crée, déjà réglée sur la lecture
   seule —, chaque fois que l'outil le permet, d'après sa documentation
   officielle ; elle le joint à la demande et l'envoie
   (`reference/liens-d-acces.md`). Le lien ne va pas au carnet.
   Un mot de passe ne revient jamais par message : il est remis à la
   personne, qui le colle dans `.env`. Puis tu continues avec les sources
   dont l'accès est là.
4. **Les droits effectifs de chaque compte source se relisent** —
   `SHOW GRANTS FOR CURRENT_USER()` sur MySQL, les privilèges du rôle et
   le mode de transaction par défaut sur PostgreSQL, les portées de la clé
   dans la console du logiciel. Tu ne tentes JAMAIS une écriture sur une
   production pour vérifier une lecture seule. Un compte qui peut écrire
   se signale à son propriétaire et ne sert pas.
5. **Un extracteur par source**, copié d'un modèle d'`etl/modeles/` (base
   SQL, API, fichiers déposés) en `etl/sync_<source>.py`, vers
   `raw_<source>` : d'abord complet, puis incrémental. Le schéma se crée
   d'abord (`.venv/bin/python -m core.base_core schemas raw_<source>`,
   le plan puis `--oui`), et la commande du badge se rejoue avec lui dans
   son `--ecrit` — rejouée, elle remet l'utilisateur à l'attendu : la
   liste est entière à chaque fois. Chaque exécution passe par
   `etl/meta.py` (`run_log`, `sync_state`). L'extracteur lit la variable
   que `preparer` a déclarée pour l'outil, sous ce nom (`URL_ENV`,
   `JETON_ENV`, `DOSSIER_ENV` du modèle) ; ses étiquettes, dans
   `.env.example`, disent au déploiement quel composant la reçoit.
6. **Le cycle, à fréquence fixe** : les étapes de l'extracteur dans
   `etl/scheduler.py` (la source critique dans les étapes critiques),
   `record_cycle` puis le cycle du core, que le modèle appelle déjà.
   `freshness_source` dans `.doctrine.json` et `MAIN_SYNC_KEY` dans
   `web/app.js` portent le nom de la source critique tel qu'il s'écrit
   dans `run_log.source`. Le worker tourne depuis l'étape 2 : un commit
   poussé le redéploie avec l'extracteur, et ses nouvelles variables
   partent par l'assistant — `python3 -m core.deploy_core plan`, puis
   `appliquer` avec le oui du client, puis `suivre`. D'ici là, un passage
   lancé depuis le poste (`.venv/bin/python -m etl.scheduler --once`)
   prouve la chaîne et écrit dans `run_log` la synchro dont la fraîcheur
   se mesure. Une source que le worker ne joint pas (un dossier du poste,
   une base qui filtre les adresses) se déclare dans `.doctrine.json` →
   `poste` et s'installe par `.venv/bin/python -m core.poste_core
   installer`, avec le oui du client (`reference/deploiement.md`).
7. **L'examen de ce qui est arrivé**, table par table — sous le badge,
   depuis le dépôt (`bi/db.py`, ta façon de brancher) : la source vient
   d'arriver, aucun profil ne la lit encore, et c'est cet examen qui dira
   à la personne ce qu'elle porte avant qu'elle décide qui la lit
   (point 10). Par le connecteur, sous son compte, tu ne lis que ce que
   son profil a reçu — après ce point. Dans cet ordre :
   volumétrie et clés ; couverture dans le temps, mois par mois (un pic
   est une hypothèse, pas une cause) ; remplissage de chaque colonne, et
   depuis quand ; drapeaux, statuts et énumérations (chaque valeur a un
   sens établi ou une incertitude écrite) ; jointures et orphelins ;
   comptes de test et internes ; pics et imports (datés, sourcés ; une
   cause inconnue reste inconnue). `docs/method/traps/` donne les familles
   de pièges et leurs tests. L'examen ne retient pas la session : tu
   mesures ce qui se mesure vite, tu demandes à la personne le sens de ce
   que tu as trouvé, et ce qui reste à creuser se note.
8. **Ce que les données montrent, dans la doctrine, en base** : un mot,
   un piège, une règle. Tu montres à la personne le texte exact, et tu ne
   l'écris qu'avec son oui — par le connecteur, sous son compte
   (`doctrine_ecrire`, avec le `partage` qu'elle a choisi) : « commune »,
   la règle est signée d'elle et en vigueur aussitôt — elle a installé,
   c'est elle qui décide tant qu'aucun groupe n'a son responsable — ;
   dans les deux cas, son Claude la lit dès la question suivante.
   Sans le connecteur,
   `.venv/bin/python -m core.doctrine_core ecrire --compte <son adresse>`,
   l'adresse de son compte, qu'elle te donne — elle n'est pas un secret,
   son mot de passe si — : la règle est alors proposée, et n'entre en
   vigueur qu'une fois acceptée par elle, au cockpit (« Demandes »). Le
   cadre — le métier, les sources — s'écrit de même, en base, une
   section entière par entrée (`reference/ou-va-chaque-reponse.md`).
   Plus rien ne s'écrit dans les fichiers ; ce que `docs/00-instance.md`
   portait déjà du cadre passe en base par l'import, son plan relu avec
   la personne (`.venv/bin/python -m core.doctrine_core importer`, puis
   `--oui`) : la vérification de l'étape le mesure (`doctrine_vivante`).
9. **La couche `dwh_<domaine>`** et le périmètre standard — les
   exclusions (comptes de test, internes, annulés…) factorisées une fois,
   dans une table que tous les KPI lisent, jamais recopiées. Une table,
   pas une vue : la requête d'un KPI en SQL ou d'une mesure de la doctrine
   vivante qui lit une vue ne se prouve sous aucun profil, et n'entre pas
   (`reference/outils.md`). Pour la première source, le strict nécessaire
   au premier tableau : la couche s'étoffe à l'usage.
10. **Les droits, avec chaque source.** Tu montres à la personne ce que
    la source a apporté et ce qui y est sensible, et elle dit qui doit le
    lire. Chaque niveau qu'elle nomme est un profil : dans
    `.doctrine.json` (`profils` : sa variable `BI_DB_<NIVEAU>`, un libellé
    qui dit ce qu'il lit), un lecteur SQL à lui, ses schémas et rien
    d'autre :

    ```bash
    .venv/bin/python -m core.base_core utilisateur <nom> --lit dwh_<domaine> --env BI_DB_<NIVEAU>
    .venv/bin/python -m core.base_core verifier
    .venv/bin/python -m core.visibilite_core
    ```

    Le plan d'abord, que tu lui montres : c'est son oui qui pose le
    GRANT. Le profil de la personne se rejoue avec les nouveaux schémas ;
    un profil qui ne doit pas lire le brut ne reçoit que la couche
    modélisée. `verifier` relit les droits sous chaque profil,
    `visibilite_core` dit ce que chacun verra. La variable d'un nouveau
    profil part au web par l'assistant (`python3 -m core.deploy_core
    plan`, puis `appliquer` avec son oui). Une source qui porte des
    données personnelles : tu dis quel profil les lit et ce que les
    agents en voient par le MCP, et la personne le dit au rôle qui tient
    le registre des traitements. Aucun compte ne s'ouvre ici : les
    profils attendent les personnes (`reference/ouvrir-aux-equipes.md`).
11. **La donnée, lue dans Claude.** Par le connecteur, sous le compte de
    la personne : `schema` montre les tables arrivées, et une question
    qu'elle pose reçoit un chiffre lu dans l'entrepôt (`read_sql`), avec
    sa période et sa source, dit calculé, pas vérifié — aucune
    calibration ne le confirme encore. C'est elle qui pose la question,
    dans ses mots (`reference/preuve-mcp.md`). Ce qu'elle explique en
    chemin d'une table ou d'une colonne, tu lui proposes de l'enregistrer
    (`champs_ecrire`) : `schema` le sert ensuite à chacun, et personne
    n'a à le redire. Si son connecteur attend
    encore l'administrateur de son organisation (étape 2 ouverte), cette
    lecture attend avec lui : tout le reste de l'étape se fait, et elle se
    clôt le jour où la question a reçu son chiffre.

## Les pièges connus

- Demander les outils un par un, au fil de la session : la personne
  découvre à chaque fois qu'il en manque un, et l'installation attend le
  dernier. La liste se dresse entière d'abord ; les accès suivent, chacun
  à son rythme.
- Une liste d'outils à cocher, ou une grille de questions prédéfinies :
  refusée, parce qu'elle remplace ton jugement par une grille, et qu'une
  entreprise n'a pas les outils d'une liste. L'échange reste une
  conversation — les familles nommées plus haut disent où regarder, pas
  quoi cocher.
- Régler les droits après coup, quand les comptes s'ouvrent : la personne
  ne sait plus ce que chaque source portait. Un profil qui lit tout le
  brut « en attendant » lit les données nominatives de chaque source
  arrivée depuis.
- Une demande d'accès qui part plus tard coûte son délai entier : elle se
  rédige et part dans la session.
- Une demande qui laisse à l'administrateur de l'outil le soin de trouver
  la page et de deviner les droits revient avec une question, ou avec un
  accès trop large : le lien, quand l'outil en a un, lui épargne les deux
  (`reference/liens-d-acces.md`).
- La pagination par `OFFSET` saute ou double des lignes quand la source
  bouge : clé par clé (`WHERE (k) > (dernier) ORDER BY k LIMIT n`).
- Une copie complète commence par photographier l'horloge de la source
  (`SELECT NOW(6)`), et l'incrémental relit un quart d'heure en arrière :
  une ligne validée en retard serait perdue.
- Un rechargement complet se fait dans une table neuve, puis un
  `RENAME TABLE` atomique ; un `TRUNCATE` suivi d'un `INSERT` montre une
  table vide à qui lit entre les deux.
- L'upsert s'écrit `ON DUPLICATE KEY UPDATE c=VALUES(c)`. La forme `AS new`
  n'existe pas sur MariaDB, et fait retomber `executemany` en une requête
  par ligne, sans le dire.
- Une connexion pymysql par fil : partagée entre fils, elle finit en
  plantage du processus.
- Un secret absent donne un passage `skipped`, visible ; un secret
  illisible est une erreur, pas un saut. Jamais de silence.
- `run_log.source`, `run_log.status` et `run_log.ended_at` ne se
  renomment pas : la santé de la synchro les lit.
- Une seule règle d'heure : le processus reste en UTC, les horodatages
  techniques s'écrivent en UTC ; les dates métier s'agrègent par
  `CONVERT_TZ`. La fraîcheur se mesure contre l'horloge UTC du serveur, et
  un horodatage en heure civile la fausse d'une ou deux heures.
- Les bornes hautes s'écrivent `<` sur la borne exclue, jamais `<=` sur
  une date : une colonne DATETIME perd tout le dernier jour.
- Le `sql_mode` des sources anciennes admet des dates invalides : la
  session d'extraction le dit explicitement, et la session de lecture de
  l'entrepôt épingle le même mode sur le poste et en production.
- `--retire-ecriture` retire à un utilisateur une écriture qu'il a
  aujourd'hui et que `--ecrit` ne garde pas : seulement en connaissance de
  cause, quand il n'écrit pour personne. Au badge, rien ne se retire.
- L'ordre qui tient : le GRANT avant le REVOKE, une ligne par hôte, pas de
  FLUSH. `base_core` le fait ; un ordre écrit à la main le refait.

## La preuve qui clôt

Le cycle sort sans erreur, la santé est « ok », la fraîcheur de la source
critique est mesurée ; les droits relus (SHOW GRANTS) sont ceux de chaque
profil ; la personne qui tient le registre des traitements sait quelles
données personnelles contient chaque source ; dans Claude, par le connecteur,
une question reçoit un chiffre lu dans l'entrepôt, dit calculé, pas vérifié.

```bash
.venv/bin/python -m etl.scheduler --once     # un passage du worker, s'il n'a pas encore tourné
.venv/bin/python -m core.cycle --json        # erreurs vides, sante "ok", fraicheur_h : un nombre
.venv/bin/python -m core.base_core verifier  # chaque profil ne lit que ses schémas
.venv/bin/python -m core.verifier --phase 3  # cycle, droits, doctrine_vivante, donnee_lue
.venv/bin/python -m core.installation_core terminer 3 --preuve "<n> outils déclarés ; répliqués toutes les <fréquence> : <liste> ; en attente : <liste> ; cycle sans erreur, santé ok, fraîcheur de <source critique> : <n> h ; profils <liste>, droits relus ; données personnelles : <sources>, dites au rôle qui tient le registre, ou aucune ; une question posée dans Claude par le connecteur a reçu sa réponse"
```

`fraicheur_h` est l'âge, en heures, de la dernière synchro réussie de
`freshness_source` : il reste nul tant que `freshness_source` n'est pas
déclarée ou que le worker n'a jamais réussi un passage, et le contrôle du
cycle refuse alors l'étape — une santé « ok » sans rien de répliqué ne
prouve rien. `droits` rejoue `base_core verifier`. `donnee_lue` lit le
journal du MCP : un outil qui lit l'entrepôt (`schema`, `read_sql`,
`kpi_sql_essayer`, `kpi`) y a répondu sous un compte — la lecture dans
Claude se voit, elle ne se déclare pas. L'étape se clôt dès qu'une source
est répliquée, ses droits réglés et une donnée lue dans Claude : les
autres sources restent des attentes, et ne retiennent pas le premier
tableau.
