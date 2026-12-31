# Déployer — le chemin de référence et les pièges connus

Tout ce qui touche les données de l'entreprise est chez elle : son compte
cloud, son domaine, sa base. Le chemin de référence est App Platform de
DigitalOcean, décrit par `deploy/app.yaml` (et `deploy/app-worker.yaml`,
le worker seul) ; pour un autre hébergeur, `deploy/Dockerfile`. Lis `deploy/README.md` avant de toucher l'un ou
l'autre. Chaque ressource payante attend un oui explicite et son coût
mensuel, lu chez l'hébergeur au moment de la demande.

## L'hébergement est au nom de l'entreprise

- **Tu sais d'abord** si l'entreprise a déjà un hébergeur et si elle
  veut s'en servir. Un compte DigitalOcean existant : c'est lui. Un autre
  hébergeur : l'image `deploy/Dockerfile`, son équipe technique, et
  l'assistant ne déploie pas à sa place — dis-le avant d'aller plus loin,
  la mise en ligne y prend le temps de cette équipe.
- **Sinon, un compte chez DigitalOcean**, ouvert par la personne
  elle-même, au nom de l'entreprise : son adresse, son mot de passe, son
  moyen de paiement, sur la page de l'hébergeur. Tu lui dis où aller et
  ce que la page demande, lu chez l'hébergeur au moment de le dire — ou
  tu parcours ces pages avec elle (`reference/sur-son-ordinateur.md`). Tu
  n'ouvres pas ce compte et tu n'y entres pas sans elle, tu n'en connais
  pas le mot de passe.
- **Ce qu'elle te délègue** : une autorisation qu'elle accorde
  elle-même, d'un clic, dans son navigateur, sur la page de l'hébergeur
  (`python3 -m core.hebergeur_core autoriser`, plus bas) — lire, créer et
  mettre à jour ses applications et ses bases de données, lire l'accès
  d'administration d'une base. Cet accord ne se limite pas à
  l'installation : il vaut pour toutes les applications et toutes les
  bases de l'équipe pour laquelle elle l'accorde, et elle le sait avant
  d'accorder. Elle n'a aucun jeton à créer ni à coller.
  L'accès reste sur son poste, ne se versionne ni ne se déploie, ne passe
  ni par la conversation ni par le mainteneur ; dans une équipe qui porte
  autre chose que l'installation, tu lui proposes de le réduire aux
  applications, la mise en ligne faite, et elle le retire quand elle
  veut. L'entreprise reste
  propriétaire et payeur : la facture de l'hébergeur est à son nom, et le
  mainteneur n'héberge rien.
- **La forge** : son compte GitHub, ou celui qu'elle ouvre au nom de
  l'entreprise. Ce poste s'y autorise sur une page qui s'ouvre dans son
  navigateur (`gh auth login --web`), l'hébergeur par son intégration
  GitHub, une autorisation accordée sur le dépôt de l'instance, et sur
  lui seul — par elle, ou par toi après son oui.

## Ce qui tourne

- **Le web** : `uvicorn bi.server:app`, le cockpit et le MCP dans le même
  processus ; contrôle de santé sur `/healthz`, qui ne touche jamais la
  base. Python 3.11 dans l'image (le MCP exige 3.10 ou plus). Un seul
  processus uvicorn dans un conteneur de 512 Mo.
- **Le worker** : `python -m etl.scheduler`, en boucle, une étape par
  sous-processus, puis `record_cycle` et le cycle du core — qui
  reconstruit les tables calculées, et recalcule une fois par jour les KPI
  validés et les règles mesurées, sous le profil de leur auteur :
  il lui
  faut l'URL de lecture de chaque profil, que le worker lit au niveau de
  l'application quand il y tourne avec le web ; déployé à part, il la
  reçoit comme une variable de plus. À l'étape 2, le
  web et le worker se déploient ensemble (`plan --web`), avant la
  première source : le worker tourne à vide, et chaque extracteur poussé
  ensuite le redéploie. Si le worker est déployé seul
  (`deploy/app-worker.yaml`), le web s'ajoute
  à CETTE application, par l'assistant (plus bas), qui part de la
  spécification en service et y ajoute le service web et sa règle
  d'entrée.
- **Une spécification envoyée remplace celle en service**, et les
  variables posées dans la console (les secrets, chiffrés) n'existent que
  dans celle-ci : une mise à jour part de la spécification en service,
  jamais d'un fichier du dépôt envoyé tel quel. L'assistant le fait seul ;
  `doctl` reste un recours, son fichier de travail hors du dépôt.
- **L'image** porte `CLAUDE.md`, `AGENTS.md`, `docs/`, `.doctrine.json`,
  `calibration.json`, le marqueur `.doctrine-core.json` et la clé de
  licence `.doctrine-licence` : le brief du MCP sert `CLAUDE.md` et
  `docs/00-instance.md` — ce que le fichier porte encore : la doctrine,
  elle, se lit en base — ; sans eux, il répond « (absent) ». `.dockerignore`
  écarte `.env`, `.venv/`, `.git/`, la base de démonstration.
- **La licence voyage avec l'image**, sur la ligne `COPY` du marqueur, en
  motif (`.doctrine-licenc[e]`) : aucune variable de licence ne se pose
  sur l'application. Le motif ne fait pas échouer la construction quand le
  fichier manque — l'image se construit, le worker et son ETL se
  déploient, et le cockpit déployé dit la licence suspendue. Une ligne à
  part, `COPY .doctrine-licence ./`, vaut aussi une fois le fichier
  présent. Le web et le worker vérifient la clé sur place, sans réseau ;
  sans clé valable, le cockpit déployé répond par l'écran de la licence,
  chaque outil du MCP refuse, et le worker ne joue ni les tables
  calculées, ni le rejeu de calibration, ni le contrôle des KPI validés, ni
  celui des règles mesurées, ni
  le rapport — le serveur démarre quand même, et `/healthz`
  répond. Une clé renouvelée arrive par la synchro du poste, commitée,
  avec le déploiement qui suit le push — et avant lui par la télémétrie du
  worker, qui la range dans la base méta, où le web la lit. Le contrôle
  `licence` du vérificateur échoue tant que la clé n'est pas versionnée, ou
  que `deploy/Dockerfile` ne la copie pas.
- **Le déploiement suit chaque push sur `main`.** Le harnais en CI ne
  retient rien : un commit rouge est déjà déployé. Le geste est un commit
  qui répare, jamais un force-push.
- L'accès de l'hébergeur au dépôt se donne par son intégration GitHub :
  une autorisation que le client accorde lui-même, ou que tu accordes
  après son oui (`reference/sur-son-ordinateur.md`).

## L'assistant de déploiement — `core.deploy_core`

```bash
python3 -m core.deploy_core plan [--web] [--remplacer NOM] [--json]   # rien n'est appliqué
python3 -m core.deploy_core appliquer --plan EMPREINTE [--web]      # avec le oui du client sur ce plan
python3 -m core.deploy_core suivre [--commit SHA] [--delai S]        # jusqu'à ACTIVE ou ERROR
```

- **La délégation** : l'autorisation que la personne a accordée dans son
  navigateur (`core.hebergeur_core`, plus bas), dont le jeton d'accès
  vaut une heure et se renouvelle seul — un suivi plus long ne s'en
  aperçoit pas. Le repli d'un poste où elle n'est pas possible : un jeton
  d'API à portées limitées (lire, créer, mettre à jour les applications),
  que la personne crée sur la page de l'hébergeur et colle elle-même
  dans `.env`, sous `DO_API_TOKEN`
  (`.venv/bin/python -m core.secret poser DO_API_TOKEN --test aucun`) ;
  tant qu'il y est, c'est lui qui sert. Ce jeton-là ne couvre pas les
  bases : sous lui, la personne crée le serveur dans la console de
  l'hébergeur, pose son adresse d'administration dans `.env`
  (`.venv/bin/python -m core.secret poser DOCTRINE_ADMIN_DB_URL`) et
  règle ses sources de confiance — les commandes du serveur de base et
  du pare-feu, plus bas, refusent et le disent. S'il porte aussi les
  portées des bases (lire, créer, mettre à jour, voir l'accès), elles
  servent sous lui comme sous l'autorisation. L'un comme l'autre ne
  quitte que l'en-tête `Authorization` et ne se déploie jamais.
- **L'application visée** : `.doctrine.json`, clé `deploiement` —
  `{"plateforme": "digitalocean", "app_id": "…"}`. Sans `app_id`, `plan`
  décrit une CRÉATION (le worker seul ; `--web` y ajoute le web) depuis
  `nom` (le nom de la racine par défaut), `region` (celle du cluster de la
  base ; `fra` par défaut), `depot` (la forge, lue dans `git remote` à
  défaut), `branche` (`main`), `taille` ; `appliquer` crée l'application
  et écrit son `app_id` dans `.doctrine.json`. `domaine` : le domaine du
  cockpit, ajouté à l'application — celui de l'entreprise, jamais
  l'adresse par défaut de l'hébergeur, que `suivre` affiche quand le
  déploiement est actif.
- **`plan`** lit la spécification EN SERVICE (ses secrets chiffrés gardés
  tels quels), y ajoute au niveau de l'APP les variables que
  `.env.example` étiquette pour les composants présents — `{worker}`,
  `{web}`, `{les deux}`, jamais `{poste}` —, leur valeur lue dans le `.env`
  du poste ; une variable déjà posée sur l'application est GARDÉE (sa
  valeur a pu être posée dans la console) — `--remplacer NOM` envoie celle
  du poste, après une rotation ; une variable déclarée au niveau d'un
  composant (`SYNC_DAILY_HOUR_UTC`) y reste ; une variable vide sur le
  poste n'est pas envoyée, et le plan la nomme. `MCP_OAUTH_SECRET`
  manquante : `appliquer` la tire dans le `.env` sans l'afficher (`plan`
  n'écrit rien — il la nomme). Le plan dit aussi,
  composant par composant, le dépôt et la branche que l'hébergeur
  construira, et s'il redéploie à chaque push : c'est ce qui recevra les
  secrets. Puis l'hébergeur valide la spécification et dit son coût mensuel : c'est ce coût que le
  client accepte, ou non. Rien n'est APPLIQUÉ, et aucune valeur du poste
  ne part pour cette validation (`POST /apps/propose`) : des valeurs
  éphémères les remplacent. Les vraies partent avec `appliquer`, qui fait
  valider le plan réel avant de l'envoyer.
- **`appliquer`** refait le plan et exige son empreinte (`--plan`, celle
  que `plan` a imprimée sous le plan montré au client : dépôts, branches,
  composants, noms de variables, coût — un plan changé depuis est refusé,
  rien ne part), relit la spécification en service juste avant l'envoi —
  modifiée entre-temps dans la console, rien ne part — et l'envoie. **`suivre`** suit le dernier déploiement : un déploiement
  annulé ou dépassé (une modification de la console, un push) passe la
  main au plus récent ; en erreur, il dit l'étape et la fin du journal du
  composant fautif, caviardés.
- **Le web ajouté à une application worker** : sans règle d'entrée
  (`ingress.rules`, `/ → web`), le service ne reçoit aucune requête —
  l'hébergeur ne lui envoie le domaine que si une règle le vise.
  `plan --web` pose le service (`/healthz`, port 8080, la forge, l'image
  et la taille du worker) et la règle, une seule fois.
- Aucune valeur n'est affichée : des noms, des états, le coût. Le plan en
  `--json` ne porte pas la spécification (elle porte les valeurs).

## Les secrets et la configuration

- Au niveau de l'APPLICATION, chiffrés. Jamais déclarés vides au niveau
  d'un composant : une valeur vide au niveau du composant écrase celle de
  l'application, et le service démarre sans son secret.
- Quelles variables vont où : les étiquettes de `.env.example` (`{web}`,
  `{worker}`, `{les deux}`). `DOCTRINE_ADMIN_DB_URL` ne quitte jamais le
  poste.
- L'assistant (`core.deploy_core`) les envoie depuis le `.env` du poste,
  sans les afficher ; à défaut, le client les saisit dans la console de
  l'hébergeur. Un secret à tirer — `MCP_OAUTH_SECRET` — s'écrit
  directement dans `.env`, sans passer par l'écran :

  ```bash
  python3 -m core.secret generer MCP_OAUTH_SECRET
  ```

- Aucun disque persistant : aucun secret n'est un chemin de fichier. Un
  certificat se passe par son contenu (`DB_SSL_CA_PEM`). Les clients OAuth
  enregistrés (`.doctrine/oauth.json`) se perdent à chaque redéploiement
  et se ré-enregistrent d'eux-mêmes : c'est attendu.

## L'heure

Une seule règle : le conteneur reste en UTC, jamais un fuseau civil ;
`SYNC_DAILY_HOUR_UTC` se donne en UTC ; les horodatages techniques
s'écrivent en UTC ; les dates métier s'agrègent par `CONVERT_TZ` ; une
heure de réveil civile se calcule par `zoneinfo`, nulle part ailleurs.

## Ce que l'hébergeur fait à ta place

- **Il remplace le corps des réponses 5xx** par sa propre page. Un message
  destiné à être lu se rend en 2xx avec `ok: false`, ou en 4xx.
- **SIGTERM à chaque redéploiement**, SIGKILL une trentaine de secondes
  plus tard : le worker s'arrête proprement entre deux étapes, et un cycle
  interrompu ne s'enregistre pas — sinon chaque déploiement lève une
  fausse alerte.
- **Un processus web qui sort avec le code 0** (un module lancé sans
  `__main__`) est un déploiement raté, annulé sans bruit : le web démarre
  par la commande uvicorn.
- **Le proxy termine HTTPS** : le serveur lit `X-Forwarded-Proto` (le
  cookie de session sort `Secure`) et `X-Forwarded-Host` (les URL de
  découverte OAuth). Vérifie que
  `https://<domaine>/.well-known/oauth-authorization-server` porte le
  domaine de l'entreprise.

## L'hébergement délégué — `core.hebergeur_core`

```bash
python3 -m core.hebergeur_core autoriser [--portees installation|applications] [--delai S] [--imprimer]
python3 -m core.hebergeur_core etat [--json]                       # quelle délégation sert, éprouvée
python3 -m core.hebergeur_core revoquer                            # chez l'hébergeur et sur le poste
python3 -m core.hebergeur_core base [--nom NOM] [--region R] [--taille T] [--json]   # le plan, rien n'est créé
python3 -m core.hebergeur_core creer --plan EMPREINTE [--nom NOM] [--region R] [--taille T]   # avec le oui du client sur ce plan et son prix
python3 -m core.hebergeur_core rattacher --id ID                   # un serveur qui existe déjà
python3 -m core.hebergeur_core suivre --nom NOM [--delai S] [--remplacer]   # jusqu'à ce que le serveur réponde
.venv/bin/python -m core.hebergeur_core pare_feu [--ip ADRESSE] [--retirer VALEUR]   # le plan, rien n'est envoyé
.venv/bin/python -m core.hebergeur_core regler --plan EMPREINTE [--ip ADRESSE] [--retirer VALEUR]
```

Ce qui lit a son verbe (`etat`, `base`, `pare_feu`), ce qui engage a le
sien (`autoriser`, `revoquer`, `creer`, `rattacher`, `suivre`, `regler`) :
les règles de permission de l'instance (`.claude/settings.json`) demandent
toujours l'accord de la personne pour les seconds, et te refusent la
lecture de l'accès rangé. L'empreinte d'un plan ne vaut pas son oui : tu
la lis dans la sortie du plan, lui seul le donne. `suivre`, ici, écrit —
l'accès d'administration, dans `.env` — quand celui de `core.deploy_core`
ne fait que lire.

- **`autoriser`** inscrit ce poste chez l'hébergeur comme une application
  sans secret, ouvre sa page d'autorisation dans le navigateur de la
  personne et attend son accord sur la boucle locale du poste, cinq
  minutes par défaut. Elle demande les portées de l'installation (les
  applications et les bases), ou celles des applications seules
  (`--portees applications`) ; leur étendue est dite plus haut. La
  sortie dit l'équipe et les portées accordées, et nomme celles que
  l'hébergeur n'a pas accordées. Une nouvelle autorisation remplace la
  précédente, que l'outil retire chez l'hébergeur : c'est ainsi que la
  délégation se réduit. Coupée avant le retour
  de la personne, la commande se relance, et la page se rouvre ; sur un
  poste dont le navigateur ne s'ouvre pas seul, `--imprimer` donne
  l'adresse à ouvrir, qui ne porte ni jeton ni mot de passe et ne sert
  que sur ce poste.
- **Où est l'accès** : `.doctrine/hebergeur.json`, lisible par elle
  seule, dans un dossier que git ignore et que l'image n'embarque pas —
  `autoriser` refuse si git ne l'ignore pas. Tu ne l'ouvres pas plus que
  `.env` : `etat` dit ce qu'il y a à en savoir. Il ne s'affiche jamais,
  ne se recopie pas d'un poste à l'autre — un autre poste redemande
  l'autorisation —, et se renouvelle seul. `revoquer`
  le retire chez l'hébergeur et sur le poste ; si l'hébergeur ne le
  confirme pas, la sortie le dit, et la personne le retire sur la page
  des applications autorisées de son compte.
- **`etat`** dit quelle délégation sert — le jeton collé l'emporte tant
  qu'il est dans `.env` —, l'éprouve chez l'hébergeur, et dit quand
  l'autorisation ouvre la création d'une base et la lecture d'un accès
  d'administration. Sous l'autorisation, il compte ce qu'elle couvre
  hors de cette instance — les autres applications et, quand elle ouvre
  les bases, les autres serveurs de base de l'équipe : un compte, jamais
  un nom ; un compte qui ne se fait pas se dit, il ne se devine pas.
  L'accord suit l'équipe : tant que l'autorisation ouvre les bases,
  `core.deploy_core plan` et `appliquer` le rappellent à chaque mise en
  ligne ; ce compte se relit alors, et la réduction se propose le jour
  où il n'est plus nul.
- **`base`** imprime le plan du serveur de base — nom, MySQL et sa
  version, taille, région, celle de l'application — validé contre ce que
  l'hébergeur propose ce jour-là, et son empreinte. Le prix ne se lit pas
  par l'API : il se lit sur la page de tarifs de l'hébergeur, pour cette
  taille, et se dit au client avant son oui. `creer --plan <empreinte>`
  crée le serveur du plan qu'il a lu, et écrit son identifiant dans
  `.doctrine.json` (`deploiement.base_id`) — jamais son adresse.
- **Un serveur qui existe déjà ne se recrée pas.** `base` le reconnaît :
  celui que désigne l'adresse d'administration déjà posée dans `.env`
  (une base créée dans la console avant cet outil), ou celui qui porte
  le nom du plan (une création dont la réponse s'est perdue). Il le
  nomme, `creer` refuse, et `rattacher --id <identifiant>` l'inscrit,
  avec le oui de la personne sur ce serveur-là. Une adresse posée
  qu'aucun serveur de l'équipe autorisée ne porte arrête le plan : le
  serveur est ailleurs, et rien n'est proposé à la création. Un plan de
  création nomme les autres serveurs MySQL de l'équipe, et son empreinte
  les porte : un serveur apparu depuis le plan montré la change.
- **`suivre --nom <nom>`** attend que le serveur réponde, puis pose son
  adresse d'administration dans `.env` (`DOCTRINE_ADMIN_DB_URL`) sans
  l'afficher. La commande nomme le serveur — le nom que `base` donne —
  et refuse si celui que `.doctrine.json` désigne en porte un autre : la
  personne lit, dans ce qu'elle approuve, sur quel serveur la suite
  agira. Une autre adresse déjà posée n'est remplacée qu'avec
  `--remplacer`. Sur un second poste, c'est aussi ainsi que l'adresse
  revient : `base` d'abord, qui nomme le serveur inscrit.
- **`pare_feu`** imprime son plan et son empreinte ; `regler --plan
  <empreinte>` l'envoie après le oui du client, et le relit. Les
  règles en service sont gardées ; l'application (`deploiement.app_id`)
  et ce poste s'y ajoutent. L'adresse du poste est celle que le serveur
  voit, lue par la connexion d'administration ; quand elle ne se lit pas
  — le poste n'est plus admis, son adresse a changé —, la personne la
  donne (`--ip`). `--retirer` ôte une règle — l'adresse d'un poste qui ne
  travaille plus sur l'instance — ; un plan qui les ôterait toutes, ou
  qui laisserait le serveur sans aucune règle, est refusé. La première
  règle posée sur un serveur qui n'en avait pas coupe tout autre client
  qui s'y connectait : le plan le dit.

## La base managée

- Une clé primaire sur chaque table (erreur 3750), le `sql_mode` ANSI du
  serveur (les chaînes entre apostrophes), la collation déclarée à chaque
  création.
- `ssl-mode=REQUIRED` sur le port 25060 ; un mode `VERIFY_*` exige
  `DB_SSL_CA_PEM`.
- Le pare-feu du serveur : l'application comme source de confiance, le
  poste d'où l'instance se travaille tant qu'il en a besoin
  (`core.hebergeur_core pare_feu`, puis `regler`). Sans aucune règle, rien
  ne restreint qui peut tenter de s'y connecter.
- **Les adresses de sortie** : une source qui filtre par adresse IP ne
  voit l'application que par l'option d'adresse de sortie dédiée, payante,
  qui en donne DEUX — chaque liste d'autorisation reçoit les deux.
- **Les sauvegardes** : quotidiennes chez l'hébergeur, rétention selon
  l'offre, entrepôt et base méta. La restauration d'essai se fait dans un
  serveur neuf (payant le temps de l'essai), se compare à l'original,
  puis ce serveur se supprime avec l'accord du client.

## Le domaine

L'installation se fait sur l'adresse par défaut de l'hébergeur
(`<app>.ondigitalocean.app`) : le domaine de l'entreprise n'est pas sur
son chemin, il se pose ensuite, sans rien refaire. Le connecteur de
chacun suit l'adresse : quand elle change, chacun le rebranche, et la
fiche « Brancher Claude » le dit.

- Le rôle qui tient le DNS ajoute un **CNAME** du domaine du cockpit vers
  l'adresse par défaut de l'application (`<app>.ondigitalocean.app`, que
  `plan` affiche) ; le domaine se déclare sur l'application
  (`deploiement.domaine`, que l'assistant ajoute). L'hébergeur émet le
  certificat quand le nom résout vers lui. `https://<domaine>/healthz` le
  prouve.
- **Derrière Cloudflare** : l'enregistrement reste en « DNS seulement »
  (nuage gris) jusqu'à ce que l'hébergeur dise le domaine actif et son
  certificat émis — un proxy posé avant l'empêche de le vérifier. Ensuite
  seulement, si le client veut le proxy : chiffrement SSL/TLS en
  « Full (strict) », jamais « Flexible » (Cloudflare parlerait en clair à
  l'application, qui redirige vers https : une boucle) ; aucune page de
  défi (protection anti-robots, règle de pare-feu) sur `/mcp`,
  `/.well-known/` et `/oauth/` — le connecteur Claude ne la franchit pas.
- **Une erreur 530 de Cloudflare** (souvent 1016, « Origin DNS error ») :
  Cloudflare ne résout pas la cible — le CNAME manque, vise une autre
  adresse, ou l'application n'existe plus. Le CNAME se corrige vers
  l'adresse que `plan` affiche.
- Vérifie que `https://<domaine>/.well-known/oauth-authorization-server`
  porte le domaine de l'entreprise (le proxy transmet
  `X-Forwarded-Host`). Les écrans de Cloudflare et de l'hébergeur changent :
  relis leur documentation au moment du geste.

## Les synchros du poste — `core.poste_core`

Une source que le worker ne joint pas — un dossier où quelqu'un dépose des
exports, une base dont l'hébergeur filtre les adresses sans adresse de
sortie dédiée — se synchronise depuis le poste, à intervalle, par une
tâche planifiée de l'utilisateur (launchd sur macOS, `systemd --user` sous
Linux). Ses étapes se déclarent dans `.doctrine.json` :
`"poste": {"etapes": [["<nom>", "etl.<module>", 600]], "intervalle_s": 3600}` ;
ses variables portent `{poste}` dans `.env.example`, jamais déployées. Elle
écrit les répliques brutes ; la couche modélisée reste au worker.

```bash
.venv/bin/python -m core.poste_core passage        # un passage, pour voir
.venv/bin/python -m core.poste_core installer      # la tâche — un geste persistant : le oui du client
.venv/bin/python -m core.poste_core etat           # chargée, ses étapes, la fin du journal
.venv/bin/python -m core.poste_core desinstaller
```

Le poste éteint, la synchro vieillit, et la fraîcheur du cockpit le
montre : c'est attendu, et c'est dit au client avant le oui.

## Les comptes et le MCP

- Les comptes d'abord : ils sont la porte du cockpit et du MCP, toujours —
  le socle les monte, aucune variable ne les arme ni ne les désarme. Le
  premier compte, un superadmin, se crée EN LIGNE, sur le cockpit
  déployé, par le lien d'ouverture
  (`.venv/bin/python -m core.comptes_core ouverture --url https://<adresse du cockpit>`) :
  un code à usage unique, valable une heure, dont la base ne garde que
  l'empreinte, émis depuis le poste par qui tient la base, et ouvert dans
  le navigateur de la personne sans jamais s'imprimer. Il ne part que
  vers le cockpit de l'instance : l'adresse que l'hébergeur donne à
  l'application déclarée (`deploiement.app_id`) — `--url` choisit alors
  parmi elles — ou, chez un autre hébergeur, celle que `--url` nomme,
  obligatoire, et que `deploiement.domaine` déclare. Le web déployé
  démarre donc sur une base sans aucun compte, tant que son registre est
  vide — ce qu'une installation met en ligne —, et son journal le dit :
  tant que le lien n'est pas suivi, personne n'entre, et rien ne se crée
  sans son code — la route est publique, c'est le code qui y fait foi,
  comme pour l'activation. Un cockpit qui sert déjà des cartes, lui, ne
  démarre pas sans compte : c'est une instance en service qui lit une
  base méta mal nommée. Sur des comptes dont aucun superadmin n'entre
  (un superadmin dont le lien d'activation n'a pas été suivi, ou fermé,
  des comptes sans le rôle), le web refuse toujours de démarrer : le lien
  d'ouverture n'y vaut plus, et son journal dit la commande qui en sort ;
  sur App Platform, le précédent déploiement reste en service — ailleurs,
  une image `deploy/Dockerfile` relancée en boucle n'a pas de précédent
  gardé. Un cockpit lancé sur le poste, SANS `PORT`, garde l'ancienne
  voie, sans code : la création n'y est acceptée que d'une requête du
  poste (la boucle locale, un `Host` du poste, aucun en-tête de
  mandataire). Un serveur lancé SANS `PORT` est réservé au poste : jamais
  de mandataire ni de tunnel devant lui. Un tiers y passerait pour le
  poste, et créerait le premier compte s'il n'y en a pas. Un hébergement
  hors de la plateforme pose `PORT`, comme l'image. Sans navigateur sur le
  poste : `ouverture --imprimer`, que le
  client lance lui-même dans son terminal ; à défaut, la voie de secours,
  saisie masquée, dans son terminal aussi :
  `.venv/bin/python -m core.comptes_core creer --email <email> --profil <profil> --superadmin`.
  Une variable que plus rien ne lit (`secret.OBSOLETES`), restée au niveau
  de l'application, se retire (`appliquer` le fait).
- Un lien d'ouverture que la personne trouve déjà utilisé sans l'avoir
  suivi : quelqu'un d'autre a créé le premier compte. Rien n'avance tant
  que ce n'est pas repris, depuis le poste, par elle, dans son terminal :
  son propre compte, superadmin
  (`.venv/bin/python -m core.comptes_core creer --email <son adresse> --profil <profil> --superadmin`),
  puis le compte de l'intrus fermé
  (`.venv/bin/python -m core.comptes_core desactiver --email <l'adresse de l'intrus>`,
  que `lister` montre) : ses sessions, ses clés d'API et son mot de passe
  tombent avec lui. Puis tu regardes ce qu'il a pu lire — à l'étape 2,
  l'entrepôt est vide —, et tu le dis à la personne.
- Les personnes s'ouvrent dans « Comptes », sans mot de passe — le socle
  refuse d'en poser un pour autrui : l'écran rend pour chacune un lien
  d'activation (`https://<domaine>/#activer=…`, un seul usage, sept jours
  pour un premier mot de passe, un jour pour le « Nouveau lien » d'un mot
  de passe oublié), que le superadmin lui remet lui-même ; le code voyage
  après le `#`, que ni le serveur ni un proxy ne voient. Suivi, un lien
  ferme toutes les sessions, les connexions Claude et les clés d'API du
  compte. Fermer un compte coupe tout, son mot de passe compris : rouvert,
  il est en attente, et son prochain lien est un premier lien (sept
  jours) — c'est la réparation d'un lien détourné, que
  `reference/ouvrir-aux-equipes.md` décrit.
  `/api/activation` et `/api/activation/etat` répondent sans
  connexion, comme `/api/session`, `/api/premier-compte` et
  `/api/premier-compte/ouverture` : c'est le code qui y fait foi (le lien
  d'ouverture, ou le poste, pour le premier compte), et leur corps se
  borne à 8 Kio.
- Une variable déclarée au niveau d'un composant l'emporte sur celle de
  l'application, et la retirer de l'application n'y change rien : une
  spécification qui porterait encore `BI_AUTH_USER` ou `BI_AUTH_PASS` sur
  le web se corrige avant le déploiement.
- `/.well-known/` et `/oauth/` restent hors de toute authentification : un
  `401` y fait échouer l'enregistrement du connecteur Claude. Publics, ils
  bornent leur corps à 16 Kio (`413` au-delà) ; `/mcp` et `/mcp/<…>`, à
  1 Mio.
- `MCP_OAUTH_SECRET` posé : sans lui, un secret est tiré à chaque
  démarrage, et chaque redéploiement invalide les accès en cours — un
  connecteur qui se rafraîchit se reconnecte seul, les autres redemandent
  l'autorisation. La page Administration › MCP du cockpit déployé dit
  « Accès gardés au redémarrage » ; sur le poste, elle l'enregistre dans
  `.env` (jamais la valeur montrée), mais la variable de l'application
  reste à poser au déploiement.
- Les réglages du MCP — le serveur ouvert ou fermé, les outils fermés —
  vivent en base méta (`mcp_reglages`), réglés dans Administration › MCP
  par un superadmin, ou en recours par
  `.venv/bin/python -m core.mcp_admin_core etat|ouvrir|fermer|outil <nom>
  --fermer|--ouvrir` : rien à reporter au déploiement.
- Le MCP voit ce que le profil voit : les `SOURCES` des KPI, les sources
  des entrées de la doctrine vivante, et les GRANT du profil. Une requête
  sans jeton sur `/mcp` répond `401`. Il n'écrit que dans la base méta et,
  dans l'entrepôt, que les tables calculées,
  et seulement ce qu'un compte y signe (`reference/outils.md` en donne la
  liste) : une règle de la doctrine vivante (`doctrine_ecrire` : gardée
  pour son compte, ou proposée à qui décide de son périmètre, en vigueur
  une fois acceptée), une demande à qui peut y répondre
  (`demander` : un chiffre qui manque ou qui paraît faux, un accès), la
  réponse d'un compte à une demande ou à une règle proposée
  (`demande_repondre`), un
  KPI en SQL, un tableau, « Mon espace », et,
  pour le responsable de la BI, ce que contiennent les champs
  (`champs_ecrire`), les tables calculées (`table_calculee`) et la
  validation d'un KPI en SQL (`kpi_sql_valider`).
  Une seule écriture y est celle de l'agent, et non de la personne :
  l'avis de sa relecture d'une règle que ce compte a à décider
  (`doctrine_relire`), rangé sous ce compte et dit partout « l'avis de
  son agent ». Tout s'écrit
  sous le compte de la connexion — OAuth ouvert
  avec l'email et le mot de passe du compte, ou clé d'API du compte dans
  l'en-tête `Authorization: Bearer` ; passée dans l'URL (`/mcp/<clé>`), la
  clé lit, elle n'écrit pas. Chaque connecteur passe par un compte : aucune
  variable n'ouvre le MCP. Sans `log_conn_factory` dans le branchement du
  MCP de l'instance — la base de ses comptes —, aucun compte ne s'y
  identifie (hors du MCP monté dans l'application du socle), il n'a pas de
  doctrine vivante — le brief le dit — et refuse d'écrire.
- Ne masque jamais une erreur du socle derrière un `except` qui rend une
  valeur plausible : la panne ne se verrait pas.
- Un `COPY` du `Dockerfile` vers un fichier qui n'existe plus casse la
  construction de l'image : relis-le quand une migration du core renomme
  un fichier.

## La fiche « Brancher Claude »

Une page, écrite par toi pour cette entreprise, dans
`docs/brancher-claude.md` — rien de nominatif, aucun secret. Elle porte :
l'adresse du connecteur (`https://<domaine>/mcp`, jamais `/mcp/<clé>` :
une URL se lit dans les journaux des proxys) ; où ajouter un connecteur
personnalisé dans Claude, tel que l'aide de Claude le dit le jour où tu
l'écris, et ce que l'offre Claude et l'administrateur de l'organisation
Claude doivent permettre ; la connexion (par OAuth : la page demande
l'email et le mot de passe du compte du cockpit — le premier mot de passe,
la personne le choisit par le lien d'activation que le superadmin lui a
remis ; oublié, elle lui en demande un nouveau, qui vaut un jour et, une
fois suivi, ferme ses sessions, ses connexions Claude et ses clés d'API ;
un lien qu'elle trouve déjà utilisé, elle le signale tout de suite) ; ce
que le Claude du salarié voit (son profil) et ce qu'il peut faire : lire ;
écrire dans la doctrine vivante, sous le compte du salarié, ce qu'il a
dit ou confirmé — un mot, une règle, un piège, signé par son compte :
gardé pour lui, il ne sert qu'à son Claude ; proposé à tous, il attend
la décision d'un responsable de son périmètre, et n'entre en vigueur
qu'une fois accepté ; une décision, seulement si son compte décide du
domaine, et sur un sujet que « Qui décide de quoi » donne à ce domaine — ;
répondre, sur sa décision, aux demandes qui l'attendent, et aux règles
proposées dans le périmètre dont son compte est responsable — son Claude
relit d'abord chaque règle, et lui montre son avis avant qu'il décide : cet
avis, celui de son agent, se garde sous son compte, et ceux qui décident
de la même règle voient qu'il existe, sans ses motifs — ;
envoyer une demande, avec son accord, à qui peut y répondre — un
chiffre qui manque ou qui paraît faux, une donnée, un accès : la réponse
se lit au cockpit, dans « Demandes », et son Claude la lui dit — ;
garder, à sa demande,
un chiffre qu'aucun KPI ne donne en KPI en SQL — proposé, non officiel,
mais servi aussitôt à qui prouve lire sa requête : il n'attend personne ;
signé par son compte, calculé sous son profil ; et, à sa demande aussi,
réunir des cartes en un tableau, personnel ou partagé, ou les épingler à
« Mon espace » — un tableau ne donne aucune donnée : chacun y lit ses
cartes sous son profil ; et, si son compte est responsable de la BI,
nommer et décrire les tables et leurs champs, une fois le texte
confirmé, créer des tables calculées, une fois l'essai confirmé, et valider
un KPI en SQL avec un chiffre que la personne connaît. Écrire par le
MCP exige cette connexion OAuth, ou une clé d'API du compte dans l'en-tête
`Authorization: Bearer` ; une clé passée dans une URL lit seulement, et se
révoque dans « Mon compte › Clés d'API » pour en créer une autre ; comment
fermer une connexion (« Mon compte › Claude », dans le menu de compte) ;
où trouver l'adresse à coller (« Mon compte › Claude › Connecter
Claude ») ; le rôle à qui
s'adresser ; une première question à essayer — une des questions de la
direction — et ce que la réponse doit porter (`reference/preuve-mcp.md`).
Elle est datée, et testée de bout en bout avec un compte réel avant
d'être diffusée.

## La vérification

```bash
.venv/bin/python -m core.verifier --production --url https://<domaine> [--cle-env <VARIABLE>]
```

Le contrôle ouvre `/api/meta` avec une clé d'API de compte que
`--cle-env` nomme — plus de Basic : les comptes sont la seule porte.
Cette clé ne part que vers le poste local ou `deploiement.domaine`, qui
se déclare avant la vérification. Un
lien suivi par ce compte la révoque : le client en crée alors une autre et
la repose. Sortie 0, puis l'écran avec le
client : chaque onglet, la marque sur les graphes, le panneau d'un chiffre, la
carte « Conformité » du menu de compte.
