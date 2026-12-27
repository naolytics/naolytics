# Le déploiement

Le cockpit de {{ENTREPRISE}} se déploie en deux composants d'une même
image : `web` (le cockpit et le MCP) et `worker` (la synchro et le
rendez-vous du core). La spécification App Platform est `deploy/app.yaml`
(`deploy/app-worker.yaml` : le worker seul), l'image `deploy/Dockerfile`
(construite depuis la racine du dépôt), la liste des variables
`.env.example`. Le déploiement suit une poussée sur `main` de la forge de
l'entreprise.

L'image emporte la clé de licence (`.doctrine-licence`) et le marqueur
(`.doctrine-core.json`), tous deux versionnés, sur la même ligne `COPY` :
aucune variable de licence à poser sur l'application. La clé y est écrite
en motif (`.doctrine-licenc[e]`), pour que l'image se construise encore
sans elle — le worker et son ETL se déploient. Le web et le worker la
vérifient sur place, sans réseau ; sans clé valable, le cockpit, le MCP,
les tables calculées, le rejeu de calibration, le contrôle des KPI validés,
celui des règles mesurées et le rapport déployés
s'arrêtent et le disent (le
serveur démarre quand même, la sonde `/healthz` répond). Une clé
renouvelée arrive par la synchro, avec le prochain déploiement — et avant
lui par la télémétrie du worker, qui la range dans la base méta, où le web
la lit.

Un seul déploiement, à l'étape 2 de l'installation, avant la première
source :

1. **Le web et le worker ensemble** : `python3 -m core.deploy_core plan
   --web` (l'application, le worker, le service web et sa règle d'entrée),
   puis `appliquer --plan <l'empreinte que plan imprime> --web` avec le oui
   du client sur le coût que le plan a lu chez l'hébergeur, puis `suivre`,
   qui donne l'adresse du cockpit quand le déploiement est actif. Leurs
   secrets au niveau de l'app. Le worker tourne à vide jusqu'à la première
   source (étape 3) ; chaque extracteur poussé ensuite le redéploie.
2. **La porte du web : les comptes, toujours.** Le premier compte (un
   superadmin) se crée EN LIGNE, une fois le web actif, par le lien
   d'ouverture, émis depuis le poste — un seul usage, une heure — et
   ouvert dans le navigateur de la personne, sans s'imprimer :

       .venv/bin/python -m core.comptes_core ouverture --url https://<adresse du cockpit>

   Le lien ne part que vers ce cockpit : l'adresse que l'hébergeur donne
   à l'application, ou, chez un autre hébergeur, celle que `--url` nomme
   et que `.doctrine.json` déclare (`deploiement.domaine`). Le web
   déployé démarre donc sur une base sans aucun compte — son registre
   encore vide : un cockpit qui sert déjà des cartes ne démarre pas sans
   compte —, et son journal le dit : personne n'y entre encore, et rien
   ne s'y crée sans le code du lien. Aucune variable de porte :
   `appliquer` retire de l'app
   toute variable que plus rien ne lit (`secret.OBSOLETES`).

Le worker seul (`deploy/app-worker.yaml`, `plan` sans `--web`) reste un
recours, quand le web doit attendre : `plan --web` l'ajoute ensuite à
CETTE application.

L'assistant (`core.deploy_core`, sous l'autorisation que la personne a
accordée à l'hébergeur dans son navigateur — `core.hebergeur_core
autoriser` —, ou sous le jeton `DO_API_TOKEN` du `.env` du poste, jamais
déployé) part de la spec EN SERVICE : une spec envoyée
REMPLACE celle en service, et les variables posées dans la console (les
secrets, chiffrés) n'existent que dans celle-ci. Il y ajoute, au niveau de
l'app, les variables que `.env.example` étiquette pour les composants
présents (valeurs lues dans le `.env` du poste, jamais affichées), fait
valider la spec et dire son coût par l'hébergeur avant tout envoi, relit la
spec en service juste avant d'envoyer, puis `suivre` suit le déploiement
jusqu'à son état final. Une variable déjà posée sur l'app est gardée :
`--remplacer NOM` envoie celle du poste (une rotation de mot de passe).

## Le domaine

L'installation se fait sur l'adresse par défaut de l'hébergeur ; le domaine
de l'entreprise se pose ensuite, sans rien refaire.

Un CNAME du domaine du cockpit vers l'adresse par défaut de l'application
(`<app>.ondigitalocean.app`, que `plan` affiche), puis le domaine déclaré
sur l'application (`deploiement.domaine` dans `.doctrine.json`, que
l'assistant ajoute). Derrière Cloudflare : l'enregistrement en « DNS
seulement » jusqu'à ce que l'hébergeur dise le domaine actif et son
certificat émis ; ensuite seulement, le proxy si on le veut, en chiffrement
« Full (strict) ». Une erreur 530 de Cloudflare : le CNAME manque ou vise
une autre adresse. `core/skills/installation-doctrine/reference/deploiement.md`
dit le détail.

Pendant l'installation, `.venv/bin/python -m core.verifier --phase 2 --url
https://<adresse du cockpit>` dit ce qui manque à la mise en ligne — la
forge, les variables du web, le premier compte — et lit, sans compte ni
clé, que le cockpit répond à cette adresse. Ensuite,
`.venv/bin/python -m core.verifier --production --url <adresse>` vérifie
l'instance en service, avec une clé d'API de compte (« Mon compte › Clés
d'API » dans le cockpit) que `--cle-env` nomme ; la clé ne part que vers le
poste local ou `deploiement.domaine`, qui se déclare avant la
vérification.

## Les pièges à connaître

Ils valent pour la plateforme décrite ici, et leur principe pour toute
autre.

- **Une règle d'entrée pour le web.** Sans `ingress.rules` qui le vise, un
  service web ajouté à une application worker ne reçoit aucune requête :
  la plateforme ne lui envoie le domaine que si une règle le dit.
  L'assistant la pose (`plan --web`).
- **Les secrets au niveau de l'APP, jamais d'un composant.** Une variable
  déclarée sans valeur dans un composant est créée vide et écrase celle de
  l'app : le cockpit démarre sans badge et le dit mal. Aucun secret dans
  `app.yaml`, aucun `.env` dans l'image.
- **Un secret n'est jamais un chemin de fichier.** Le conteneur n'a pas de
  disque persistant : un certificat, un compte de service se donnent par
  leur CONTENU dans une variable (`DB_SSL_CA_PEM`, `…_JSON`).
- **La plateforme remplace le corps des réponses 5xx** par sa propre page.
  Un message destiné à être lu part en 2xx (`ok: false`) ou en 4xx ; une
  erreur 5xx ne dit rien à personne.
- **Un processus web qui sort en 0 est un déploiement « terminé »** : la
  plateforme revient en arrière sans bruit. Le web tourne par `uvicorn` ou
  `python -m bi.server`, jamais par un module sans point d'entrée.
- **Une clé primaire sur chaque table.** Le cluster MySQL managé refuse une
  table qui n'en a pas (erreur 3750) — y compris les tables de travail
  d'un rechargement.
- **`?ssl-mode=REQUIRED` sur chaque URL de base**, port 25060 : le code
  chiffre d'après l'URL (`etl/db_dwh.py`).
- **Le dialecte du cluster** : `ANSI_QUOTES` (une chaîne s'écrit entre
  apostrophes, y compris dans un `COMMENT`), `ONLY_FULL_GROUP_BY`, et
  `information_schema` qui rend ses colonnes en MAJUSCULES — chaque colonne
  lue se nomme par un alias.
- **Une seule heure, UTC.** Le conteneur reste en UTC (`TZ` absent ou `UTC`,
  jamais un fuseau civil), comme le cluster : le worker horodate avec
  l'horloge du processus et la fraîcheur se mesure contre celle du
  serveur. Un décalage de deux heures rend la fraîcheur fausse et l'alerte
  muette. Le calendrier métier se calcule dans le code (`bi/db.py`,
  `FUSEAU`), les agrégats par `CONVERT_TZ`.
- **SIGTERM à chaque redéploiement, SIGKILL trente secondes plus tard.** Le
  worker attend par un `threading.Event`, coupe à la fin de l'étape en
  cours et n'enregistre pas un cycle interrompu (sinon chaque
  redéploiement compterait un échec).
- **Deux adresses de sortie.** L'option d'IP de sortie dédiée en donne
  DEUX : chaque liste d'autorisation (base, sources, API) les porte toutes
  les deux, sinon la synchro échoue une fois sur deux.
- **Une porte, toujours.** Les comptes sont la porte du cockpit et du MCP,
  sur toute plateforme ; le premier compte se crée en ligne, par le lien
  d'ouverture, sur un web qui démarre sans aucun compte. Des comptes dont
  aucun superadmin n'entre — un superadmin qui attend son lien
  d'activation, ou fermé — : le web refuse de démarrer (le déploiement
  échoue ; sur App Platform, un nouveau déploiement laisse le précédent en
  service, mais le redémarrage de celui qui sert, comme une image relancée
  ailleurs, reste coupé jusqu'au remède, que son journal dit).
  `MCP_OAUTH_SECRET` posé, sinon les connexions des Claude de l'équipe
  meurent à chaque redéploiement.
- **Le mode démonstration ne se déploie pas** : `.doctrine.json` porte
  `"demo": false` et la base méta de l'entrepôt avant le premier
  déploiement (étape 2).
