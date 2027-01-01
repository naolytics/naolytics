# Étape 1 — Amorce

Avec la personne qui installe · allume le dépôt de l'instance sur le
poste, sa licence, le carnet.

## État à obtenir

Naolytics est installé dans un dépôt git local, avec la licence de
l'instance. Le harnais juge chaque commit. Le poste a ce que la suite
demande : git, un Python 3.10 ou plus, l'environnement du serveur. Le
carnet d'installation est ouvert. Rien ne tourne sur le poste : ni
démonstration, ni cockpit local, ni compte — la suite se passe en ligne.

## Ce que tu dois obtenir

- **Le feu vert du client**, après un résumé en quelques lignes de ce
  qui va se passer et de ce qui sort du poste. D'ordinaire il a été
  donné avant l'amorce, sur la page qui dit comment installer ; si
  l'amorce a été lancée sans toi ou si tu reprends une session,
  assure-toi qu'il l'a été avant d'aller plus loin. Ce qui sort à ce
  stade, dit exactement : le nom de l'entreprise, ou le code de son
  invitation ; l'adresse de la personne responsable de la licence ; la
  version du contrat acceptée ; une empreinte de cet ordinateur, qui
  permet d'y reprendre l'installation ; le téléchargement du code de
  Naolytics (un dépôt public) et des dépendances Python ; et des
  compteurs d'installation envoyés au mainteneur à chaque pas du carnet —
  l'étape, le nombre d'étapes faites et d'attentes, les jours sans
  progrès, le nombre d'étapes du parcours, et si l'installation est
  close : des entiers et
  un booléen, jamais un texte (`python3 -m core.telemetry_core push
  --dry-run --json` montre tout ce qui monterait). Une fois le cockpit
  en ligne s'y ajoute, chaque jour, le nombre de ses comptes : deux
  entiers — les personnes, les comptes techniques —, jamais un nom ni
  une adresse. Rien de l'entreprise. Si
  une entreprise cliente a émis l'invitation, elle en voit l'état, daté
  au jour — lien ouvert, installation commencée, terminée ou interrompue
  —, comme la page de l'invitation l'a dit ; le nom de qui l'invite — la
  personne, son entreprise — ne se recopie dans aucun fichier du dépôt
  ni aucune remontée. Plus tard, un texte ne sortirait que par une
  remontée au core — générique, sans aucun nom —, dont le client lirait
  le texte exact et qui ne partirait qu'avec son oui. Ce que Naolytics
  reprend d'une remontée devient public. Et si l'entreprise en invite une
  autre, le nom de celle-ci et celui de la personne qui invite partent
  aussi.
- **Son accord sur le contrat de licence** (`core/LICENCE.md`). L'amorce
  n'installe rien sans lui, et le carnet en dit la version. Tu transmets
  cet accord, tu ne le donnes jamais à la place du client. S'il n'a pas lu
  le contrat, donne-lui le fichier.
- **Son accord pour installer ce qui manque au poste**, logiciel par
  logiciel.
- **Ce que la suite demandera, sous la main** — la page qui dit comment
  installer l'a annoncé, tu le fais confirmer maintenant plutôt que de
  le découvrir au milieu : l'hébergement de l'entreprise, ou de quoi en
  ouvrir un à son nom (étape 2) ; son compte sur la forge, ou l'accord
  pour en ouvrir un ; la liste de ses outils et les accès qu'elle
  détient déjà (étape 3). Ce qui manque ne retient pas l'amorce : tu le
  notes au carnet.

## Ce que tu fais

1. **Le dépôt.** L'amorce (`installer.py`) le crée dans le dossier courant
   quand rien n'y porte le nom d'un de ses fichiers ; ce que ce dossier
   contenait — des notes, des documents — y reste, hors du dépôt : exclu
   localement, `git status` ne le montre pas, aucun commit ne l'emporte. Si
   un nom était
   pris (un `README.md`, un dossier `bi/`…), l'amorce a créé le dépôt dans
   un sous-dossier : le client relance Claude dans ce dossier, c'est là
   que cette compétence et le crochet de session se chargent. Relis le
   résumé de l'amorce : il dit aussi ce que devient la copie `naolytics/`.
   `git log --oneline` montre ses deux commits — « Le dépôt de … » puis celui
   du core, qui porte aussi la clé de licence de l'instance
   (`.doctrine-licence`). Si le second manque, le harnais l'a
   refusé et l'amorce l'a dit : tu corriges la cause, puis tu commites,
   sans rien forcer. Si le carnet ne s'est pas ouvert, `python3 -m
   core.installation_core ouvrir` le fait.
2. **La licence.** `python3 -m core.sync status` doit dire la version
   installée et une licence valide ; `python3 -m core.licence_core etat`
   en dit le verdict, vérifié sur le poste sans réseau : l'instance, la
   fin de la période, le dernier jour servi. Tu dis au client ce qu'est
   cette clé : la licence de son instance, liée à elle auprès de
   Naolytics ; versionnée dans son dépôt, elle ne se retire pas et ne se
   recopie nulle part ailleurs. Tu dis au client la date que `etat` donne :
   la fin de l'essai gratuit, ou celle de la période. La suite se lit et se
   décide dans le cockpit, une fois en ligne (Administration › Licence) :
   c'est à lui de le faire, et tu ne conseilles aucun montant. Tant que
   Naolytics tient la licence pour à jour, la clé se renouvelle d'elle-même
   avant la fin de sa période ; la synchro la rapporte et la commite. Sans clé
   valable, le cockpit,
   le MCP, les tables calculées, le rejeu de calibration, le contrôle des
   KPI validés, celui des règles mesurées et le rapport de conformité
   s'arrêtent ; ses données, ses fichiers et sa doctrine restent les
   siens.
3. **Le poste.** `python3 -m core.installation_core poste` vérifie git,
   un Python 3.10 ou plus, `gh`, l'accès au control plane, et dit ce qui
   manque. L'amorce se contente de Python 3.9 ; le serveur et le MCP
   exigent 3.10. Pour chaque manque, tu proposes l'installation (la voie
   ordinaire du système du client), tu obtiens son oui, puis tu relances
   `poste`. Puis `python3 -m core.installation_core environnement` crée
   le `.venv` : c'est lui qui parle à l'entrepôt dès l'étape 2. Aucun
   serveur ne se lance sur le poste : le cockpit naît en ligne.
4. **Le coffre du poste.** `.env` porte déjà, vides, les variables que
   `.env.example` déclare : celles du core, que l'installation posera à
   mesure. `python3 -m core.secret liste` les nomme sans rien montrer. Tu
   ne lis jamais `.env`.
5. **Le carnet** dit ce qui a été confirmé et ce qui manque pour la
   suite — un rôle, jamais un nom :
   `python3 -m core.installation_core noter "…" --phase 1`, et pour ce
   qui est attendu d'un tiers,
   `python3 -m core.installation_core attendre --qui "<rôle>" --quoi "…" --phase N`.
6. **Un commit** de ce qui a changé, s'il y a lieu : le crochet le juge.
   Rien n'est poussé — la forge vient à l'étape 2.

Puis tu enchaînes sur la mise en ligne, dans la même session.

## Les pièges connus

- Sans le crochet du harnais, aucun commit n'est jugé. L'amorce le
  branche ; le contrôle `crochet` du vérificateur le prouve
  (`git config core.hooksPath` vaut `core/hooks`).
- Le Python livré avec les outils de développement d'un Mac est souvent un
  3.9 : l'amorce tourne, le serveur non. `environnement` choisit le
  meilleur Python disponible et le dit ; sans 3.10, rien ne s'installe
  sans l'accord du client.
- Rien ne se construit sur le poste, pas même une démonstration : la
  personne y perdrait du temps et y créerait un compte pour rien. Le
  premier écran qu'elle voit est son cockpit en ligne. `"demo": true`,
  dans `.doctrine.json`, n'est que le réglage de départ : l'étape 2 le
  change.
- `.env` est le coffre du poste dès l'amorce : il ne se lit pas, ne
  s'affiche pas, ne se commite pas — le harnais refuse un fichier
  d'environnement, et `.gitignore` l'écarte. La clé de licence n'y est
  pas : elle est dans `.doctrine-licence`, à la racine, versionnée par le
  commit du core, et seuls les moteurs l'écrivent (l'amorce, la synchro,
  le cockpit). Le harnais refuse un commit qui la retire ou qui y met
  autre chose que la clé de cette instance.
- Une valeur collée dans la conversation ou lue à l'écran, même par
  erreur, est compromise : elle ne sert pas, le client la fait remplacer
  chez l'outil et colle la nouvelle dans `.env`.

## La preuve qui clôt

Licence valide et version installée ; aucun refus du harnais ; le .env du
poste porte chaque variable déclarée ; l'environnement du serveur est
créé.

```bash
python3 -m core.sync status                  # version installée, licence ok
python3 -m core.licence_core etat            # le verdict : instance, fin de période, dernier jour servi
python3 -m core.gate check                   # rien de bloquant
python3 -m core.secret liste                 # le coffre : chaque variable déclarée, aucune « à revoir »
python3 -m core.verifier --phase 1           # sortie 0
python3 -m core.installation_core terminer 1 --preuve "Licence ok, core <version> ; harnais sans refus ; .env préparé ; environnement du serveur créé (Python <version>)"
```

`terminer` relance les contrôles de l'étape et refuse tant que l'un
échoue ; il passe l'étape 2 en cours.
