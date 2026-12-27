"""doctrine-gate — le harnais : le pre-check des repos d'instance.

Deux moments, un seul moteur :
  - le crochet `pre-commit` (`core/hooks/pre-commit`) : l'index est jugé
    AVANT que le commit n'existe (`check --staged`) ;
  - le gate CI : chaque push sur main est jugé après coup (`check --base
    --head`), et un refus rend le commit rouge.

Cinq refus, sans faux positif plausible : un secret (le seul jeton toléré
est la clé de licence de CETTE instance, vérifiée, dans `.doctrine-licence`
à la racine), un fichier d'environnement, un module KPI qui ne se parse
plus, la clé de licence retirée ou remplacée par autre chose que la clé de
l'instance (`licence-cle`, jugé sur l'état : un renommage se voit), et une
migration que le core déclare coupante tant qu'elle n'est pas confirmée
(`checks.MIGRATIONS_BLOQUANTES`, chacune avec son prédicat et sa raison).
Une licence suspendue, elle, se DIT sans refuser : la licence arrête le
core qui sert, jamais le code du client. Tout le reste conseille — un
refus doit ENSEIGNER : chaque constat porte le pourquoi et le geste
correct. Et le harnais échoue OUVERT : une erreur interne (sortie 2) ne
bloque jamais personne — un garde-fou cassé se signale, il ne punit pas.

STDLIB UNIQUEMENT, Python ≥ 3.9 : le pre-check doit tourner sur un clone nu,
sans venv. Un garde-fou qui exige une installation ne garde rien.
"""
