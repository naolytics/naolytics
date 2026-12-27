"""doctrine-sync — la descente du core vers l'instance (MANAGED).

Le moteur vit dans l'instance (`core/sync/`, miroir du core) ; l'agent
le lance avant chaque push sur `main`. Le déroulé de `sync`, chaque
arrêt et son statut : la docstring de `__main__.py`. Les trois classes
de fichiers : `applier` ; les sections Migration : `migrations` ; la
convention 0.x : `semver` ; la première installation : `amorcage`, que
`installer.py`, à la racine du dépôt public, appelle.

Ce que le moteur garantit, et pourquoi :
  - il ne prend RIEN sur parole : `latest.json`, le bundle et la clé de
    licence se vérifient par signature Ed25519 (pur Python,
    `ed25519.py`) sous la clé publique embarquée (`licence.CORE_PUBKEYS`)
    — un faux serveur ou un proxy menteur ne peut pousser dans
    l'instance ni du code ni une clé : il n'a pas la clé privée ;
  - il ne casse jamais l'instance : jamais hors de `main`, jamais
    par-dessus une modif locale d'un managé (hold), un retour arrière
    exact sur une application interrompue ou une dérive de calibration,
    des commits qui n'emportent que ce qu'il a écrit, jamais de push ;
  - il échoue OUVERT : réseau injoignable, erreur interne — l'agent le
    dit et n'est pas bloqué. La licence ne l'arrête jamais : il est le
    chemin par lequel une clé revient.

STDLIB UNIQUEMENT (Python ≥ 3.9) : le moteur tourne sur un clone nu, sans
venv, dans un crochet git ou une session d'agent. Les imports internes sont
RELATIFS uniquement : le paquet s'importe sous deux noms (`core.sync` dans
l'instance ; `sync` pour `installer.py`, depuis le dépôt public cloné, et
pour apply.py et la publication, depuis le dépôt du core).
"""
