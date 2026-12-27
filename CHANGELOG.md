# Migrations du core

Généré à chaque descente depuis le CHANGELOG du core : les sections
« Migration » des versions depuis 0.68.0, de la plus récente à la plus ancienne.
Après `python3 -m core.sync sync`, l'agent exécute celles qui séparent
l'ancienne version de la nouvelle, puis confirme : `python3 -m core.sync
migrated`. Ce fichier ne s'édite pas ici.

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
