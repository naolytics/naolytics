# Migrations du core

Généré à chaque descente depuis le CHANGELOG du core : les sections
« Migration » des versions depuis 0.68.0, de la plus récente à la plus ancienne.
Après `python3 -m core.sync sync`, l'agent exécute celles qui séparent
l'ancienne version de la nouvelle, puis confirme : `python3 -m core.sync
migrated`. Ce fichier ne s'édite pas ici.

## 0.75.0

### Migration

La base ne change pas.

- [ ] **Si `grep "paie par utilisateur et par mois" README.md` trouve une ligne**
      (un fichier du squelette, local) : dans « La licence », « Ensuite, il faut
      souscrire l'abonnement pour continuer à utiliser Naolytics. Il se paie par
      utilisateur et par mois, et se souscrit dans le cockpit (Administration ›
      Licence), qui dit le prix et le nombre d'utilisateurs comptés. » devient
      « Ensuite, il faut un abonnement pour continuer à utiliser Naolytics : le
      cockpit dit comment (Administration › Licence). »

## 0.74.0

### Migration

La base ne change pas.

- [ ] **Regarder chaque page de la BI**, sur un ordinateur, puis à la largeur d'un
      téléphone. À corriger dans le code de l'instance :
      - une carte de `web/cartes/` qui garde ses petits textes ou ses cadres : la
        redessiner avec les pièces du core, `chiffresEnLigneHtml` (`cards.js`),
        `renderTable`, `renderChart`, `detailEtSourceHtml` et `phraseHtml`
        (`core.js`). Leur commentaire, dans `core/web/`, dit comment les appeler ;
      - un titre de carte trop long : ce qui le précise va après un tiret, la page
        le montre à côté, en petit ;
      - une explication (`EXPLICATION`, `theorie`) qui commence par un détail : le
        panneau n'en montre d'abord que les premières phrases, 280 caractères
        environ. L'essentiel va devant.
- [ ] **Si `web/app.js` ou `web/cartes/` déclare un nom que le core déclare aussi**,
      le renommer : sinon une carte s'affiche mal, sans erreur. Cette commande ne
      doit rien trouver :
      `cat web/app.js web/cartes/*.js core/web/core.js core/web/cards.js | grep -oE "^(async )?(function|const|let|class) +[A-Za-z_$][A-Za-z0-9_$]*" | awk '{print $NF}' | sort | uniq -d`
- [ ] **Si le menu a beaucoup d'entrées** : les ranger sous un titre, le cinquième
      élément de chaque porte dans `bi/registry.py`
      (`("ventes", "Ventes", "Combien vend-on ?", ["ventes"], "Activités")`).

## 0.73.0

### Migration

La base ne change pas, et aucune règle déjà écrite ne change.

- [ ] **Faire raccourcir les règles les plus longues** (facultatif). Demander à
      l'IA : « Quelles règles dépassent 800 caractères ? Propose-moi une version
      courte de chacune, à côté de l'ancienne. »
      `.venv/bin/python -m core.doctrine_core lire --json` les donne toutes.
      - Lire avant de dire oui : la version courte garde les conditions, les
        exceptions, les dates, les tables et les sources. Si vous décidez du
        sujet, elle s'applique aussitôt ; sinon, elle attend dans « Demandes ».
        L'ancien texte reste dans l'historique.
      - Une règle qui se coupe en deux : écrire la nouvelle d'abord, avec les
        sources et les dates de l'ancienne, puis raccourcir l'ancienne.
      - 50 règles au plus par jour et par compte.

## 0.72.1

### Migration

La base ne change pas. Une entreprise qui a eu la 0.67.6 a déjà fait ce qui suit.

- [ ] **Si l'instance crée elle-même des tables**
      (`grep -rn "CREATE TABLE IF NOT EXISTS" etl/ bi/`) : remplacer
      `cur.execute("CREATE TABLE IF NOT EXISTS …")` par
      `db_core.creer_table(lambda: conn, "CREATE TABLE IF NOT EXISTS …")`, avec
      `from core import db_core`. Dans `etl/meta.py`, `ensure_schema` devient
      `for stmt in ddl(): db_core.creer_table(_c, stmt)`.
      - Une étape qui supprime puis recrée une table à chaque passage échoue
        encore pendant une sauvegarde. Si elle échoue chaque jour à la même
        heure, la lancer à une autre.

## 0.72.0

### Migration

La base ne change pas.

- [ ] **Regarder chaque page de la BI**, sur un ordinateur, puis à la largeur d'un
      téléphone. À corriger dans le code de l'instance :
      - un cadre ou un fond posé autour d'une carte (`web/`) : le retirer ;
      - un chiffre sans sa date, ou sans ce à quoi il se compare : son `subtitle`
        se lit en morceaux séparés par « · ». La date d'abord
        (« janv. → nov. 2026 »), puis « comparé à 2025 ».
- [ ] **Si `web/instance.css` donne une couleur au menu** (`--rail-fond`) : la
      déclarer sous `--menu-fond`, en clair et en sombre. `--rail-fond` n'est plus
      lu. Sans elle, le menu prend `--bg` et la page `--panel`.
- [ ] **Si le code de l'instance cite un nom retiré** : le remplacer ou l'enlever.
      `grep -rnE "nav-portes|menu-barre|btn-icone|periode-(chip|perso|lab|resume)|remonterDelta|ck-delta-hote|periodeSaisir" web/`
      ne doit rien trouver.

## 0.69.1

### Migration

La base ne change pas. Si la mise en ligne échoue ou revient en arrière, les
tables calculées déjà reconstruites restent telles quelles : elles repartent avec
cette version, sans rien renommer ni supprimer.

- [ ] **Si l'instance a écrit « Naolytics » dans ce que l'équipe lit**, dire
      « le cockpit » ou « la BI » à la place :
      - dans ses pages et ses documents
        (`grep -rniI naolytics bi/ web/ docs/ --exclude-dir=method --exclude-dir=analyses`) ;
      - dans la doctrine vivante (`.venv/bin/python -m core.doctrine_core
        exporter` l'affiche en entier) : proposer la même entrée sans ce nom
        (`ecrire … --relation remplace`). Elle change quand la personne qui en
        décide l'accepte. Une entrée « décidé » se réécrit au cockpit ou dans
        Claude, par qui décide de son domaine.

## 0.69.0

### Migration

La base ne change pas.

- [ ] **Si un domaine a deux personnes à sa tête** : dire au superadmin
      qu'il peut maintenant cocher les deux (Administration › Groupes).
      C'est à lui de le faire, au cockpit : tu ne le fais pas. Chacune lira
      aussi les réponses déjà données aux règles de ce domaine que son profil
      lit, même si l'une cite une règle qu'il ne lit pas.

## 0.68.0

### Migration

La base ne change pas.

- [ ] **Si `grep "Tout ce dépôt" README.md` trouve une ligne** (un fichier du
      squelette, local) : elle dit que tout est à l'entreprise, et le moteur n'en
      est pas. La phrase devient : « L'entrepôt et ses données, la doctrine, les
      chiffres et les tableaux, les comptes et leurs journaux, et chaque fichier
      que l'entreprise crée dans ce dépôt. Elle modifie librement ceux qui lui ont
      été fournis au départ, pour ses besoins internes, et les garde si elle
      arrête Naolytics. Le moteur (`core/` et les fichiers que les mises à jour
      remplacent) reste à son éditeur, Ysae France : elle s'en sert sous le
      contrat de licence (`core/LICENCE.md`), sans le modifier. »
      Dans « La licence », « Les données, ce dépôt et la doctrine restent à
      l'entreprise » devient « L'entreprise garde ses données, ses fichiers et sa
      doctrine ». Si elle y est, « ni la fin de l'essai ni un prélèvement en échec
      n'arrêtent quoi que ce soit » devient « le logiciel ne se coupe pas, mais
      après l'essai, sans abonnement, le contrat ne permet plus de s'en servir ».
      Lui dire ce que cela change.
- [ ] **Le contrat de licence** arrive avec cette version (`core/LICENCE.md`).
      Le donner à lire à la personne responsable de la licence. Ce qu'elle a
      convenu par écrit avec Naolytics l'emporte sur ce contrat (article 16.1).
- [ ] **Si le réseau n'ouvre que certaines adresses**, au bureau ou chez
      l'hébergeur : y ajouter `hub.naolytics.ai`. L'instance y prend ses mises à
      jour et sa clé. `python3 -m core.installation_core poste` dit si cet
      ordinateur la joint.
