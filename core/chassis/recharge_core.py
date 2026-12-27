"""Le serveur du poste qui se relance seul — le châssis (MANAGED par doctrine-core).

    .venv/bin/python -m bi.server        # le gabarit l'appelle (`superviser`)

Pendant l'installation, l'agent écrit des modules KPI, le client complète
son `.env`, `.doctrine.json` bouge : un serveur qu'il faut arrêter et
relancer à la main à chaque fois, c'est une console de plus pour le
client, et un écran qui montre le chiffre d'avant pour l'agent. Ce module
SURVEILLE la racine de l'instance et relance le serveur dès qu'un fichier
qui compte change.

Pourquoi pas le rechargement d'uvicorn : sans `watchfiles` (absent des
épingles de l'instance), il ne voit que les `*.py` — ni `.env` ni
`.doctrine.json` ; et le serveur relancé hériterait de l'environnement du
premier processus, qui a déjà chargé le `.env` (`config.charger_env` ne
remplace jamais une variable posée) : une valeur complétée par le client ne
serait jamais relue. Ici, l'enfant reçoit l'environnement du processus
MOINS ce qui venait du `.env` (`env_enfant` : chaque nom que
`config.charger_env` a posé depuis le fichier, quelle que soit sa valeur
d'aujourd'hui — une valeur corrigée ou vidée depuis le démarrage ne passe
pas) : il relit le fichier à chaque départ.

Ce qui se surveille (`fichiers_surveilles`) : `bi/`, `core/` et `etl/`
(`*.py`), `.env`, `.doctrine.json`, `calibration.json`, le marqueur du core
`.doctrine-core.json` — jamais `.venv/`,
`__pycache__/`, ni `web/` (les statiques se servent à chaque requête, sans
relance), ni la base de démonstration (elle bouge à chaque écriture).

Jamais sur la plateforme : le gabarit ne supervise que sur le poste (`PORT`
absent) ; l'image lance uvicorn directement. Un enfant qui meurt (une
erreur de syntaxe) n'est pas relancé en boucle : le superviseur attend le
changement suivant, et le dit une fois. Ctrl-C, ou un SIGTERM (l'agent qui
arrête sa tâche de fond), arrête l'enfant avec lui — sinon il garderait le
port.

Stdlib uniquement, Python 3.9.
"""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from .sync import config as _config

# L'enfant le sait : il sert, il ne supervise pas.
ENFANT_ENV = "DOCTRINE_RECHARGE_ENFANT"
# Une instance qui ne veut pas de relance (un poste lent, un débogueur).
SANS_RECHARGE_ENV = "BI_SANS_RECHARGE"
DOSSIERS = ("bi", "core", "etl")
# Le marqueur du core aussi : une synchro le réécrit APRÈS les fichiers de
# `core/` — l'enfant relancé au premier d'entre eux serait né avant lui, et le
# code de ses valeurs ne se connaîtrait pas (`cache_core.version_core`).
FICHIERS = (_config.ENV_FICHIER, _config.FICHIER, "calibration.json", ".doctrine-core.json")
_EXCLUS = {".venv", "venv", "__pycache__", "node_modules", ".git"}
INTERVALLE_S = 1.0
# Le temps laissé à l'enfant pour fermer proprement (il rend le port), avant
# de le tuer.
ARRET_S = 5.0


def actif(environ=None):
    """Vrai si ce processus doit SUPERVISER : sur le poste (`PORT` absent),
    pas déjà enfant, et sans `BI_SANS_RECHARGE`."""
    e = os.environ if environ is None else environ
    return not (e.get("PORT") or e.get(ENFANT_ENV) or e.get(SANS_RECHARGE_ENV))


def fichiers_surveilles(root):
    """Les chemins surveillés sous `root`, triés."""
    root = Path(root)
    out = []
    for d in DOSSIERS:
        base = root / d
        if not base.is_dir():
            continue
        for chemin, dossiers, fichiers in os.walk(str(base)):
            dossiers[:] = sorted(x for x in dossiers if x not in _EXCLUS)
            out += [Path(chemin) / f for f in fichiers if f.endswith(".py")]
    out += [root / f for f in FICHIERS if (root / f).is_file()]
    return sorted(out)


def empreinte(root):
    """{chemin: (date, taille)} de chaque fichier surveillé : un fichier
    ajouté, retiré ou modifié la change."""
    out = {}
    for f in fichiers_surveilles(root):
        try:
            st = f.stat()
        except OSError:
            continue
        out[str(f)] = (st.st_mtime_ns, st.st_size)
    return out


def changes(avant, apres, root):
    """Les fichiers qui ont changé entre deux empreintes, relatifs à `root`."""
    noms = {k for k in set(avant) | set(apres) if avant.get(k) != apres.get(k)}
    out = []
    for n in sorted(noms):
        try:
            out.append(str(Path(n).relative_to(Path(root))))
        except ValueError:
            out.append(n)
    return out


def env_enfant(environ, root, venus=None):
    """L'environnement de l'enfant : celui du processus, moins chaque
    variable venue du `.env` — celles que `config.charger_env` y a posées au
    démarrage (`venus`, défaut `config.VENUS_DU_FICHIER`), QUELLE QUE SOIT
    la valeur du fichier aujourd'hui, et celles dont la valeur est encore
    celle du fichier —, plus le marqueur d'enfant. L'enfant relit le fichier
    à jour : une valeur corrigée y est lue, une valeur vidée n'est plus
    posée. Une variable que le processus a reçue AUTREMENT (un export du
    shell) reste : l'environnement explicite gagne toujours sur le fichier."""
    env = dict(environ)
    for nom in (_config.VENUS_DU_FICHIER if venus is None else venus):
        env.pop(nom, None)
    for nom, valeur in _config.lire_env(root).items():
        if valeur != "" and env.get(nom) == valeur:
            del env[nom]
    env[ENFANT_ENV] = "1"
    return env


def arreter(enfant, delai=ARRET_S):
    """Arrête l'enfant : SIGTERM, puis SIGKILL après `delai` secondes."""
    if enfant is None or enfant.poll() is not None:
        return
    try:
        enfant.terminate()
        enfant.wait(timeout=delai)
    except subprocess.TimeoutExpired:
        enfant.kill()
        enfant.wait()
    except OSError:
        pass


class _Arret(Exception):
    """Un signal d'arrêt reçu par le superviseur."""


def superviser(root, commande, intervalle=INTERVALLE_S, log=None, lancer=None,
               dormir=time.sleep, tours=None, signaux=True):
    """Lance `commande` dans `root`, la relance à chaque changement d'un
    fichier surveillé, jusqu'à Ctrl-C ou SIGTERM → 0.

    `lancer(commande, cwd, env)` (défaut `subprocess.Popen`), `dormir` et
    `tours` (le nombre de sondes avant de rendre la main) sont là pour les
    tests ; `signaux=False` n'installe aucun gestionnaire (hors du fil
    principal)."""
    root = Path(root).resolve()
    log = log or (lambda m: print(m, file=sys.stderr, flush=True))
    lancer = lancer or (lambda cmd, cwd, env: subprocess.Popen(cmd, cwd=cwd, env=env))
    if signaux:
        def _sur_signal(signum, frame):
            raise _Arret()
        for nom in ("SIGTERM", "SIGHUP"):
            if hasattr(signal, nom):
                signal.signal(getattr(signal, nom), _sur_signal)

    def partir():
        return lancer(list(commande), str(root), env_enfant(os.environ, root))

    vue = empreinte(root)
    enfant = partir()
    log("[recharge] serveur lancé ; il repart seul quand bi/, core/, etl/, .env ou "
        ".doctrine.json changent (BI_SANS_RECHARGE=1 pour l'éviter)")
    mort_dite = False
    n = 0
    try:
        while tours is None or n < tours:
            n += 1
            dormir(intervalle)
            nouvelle = empreinte(root)
            if nouvelle != vue:
                # Un enregistrement en plusieurs écritures (un éditeur, un
                # `git checkout`) : on laisse retomber avant de relancer.
                dormir(min(intervalle, 0.3))
                nouvelle = empreinte(root)
                quoi = changes(vue, nouvelle, root)
                vue = nouvelle
                log("[recharge] %s — le serveur repart" % ", ".join(quoi[:5])
                    + (" (+%d)" % (len(quoi) - 5) if len(quoi) > 5 else ""))
                arreter(enfant)
                enfant = partir()
                mort_dite = False
            elif enfant.poll() is not None and not mort_dite:
                mort_dite = True
                log("[recharge] le serveur s'est arrêté (code %s) — il repart au prochain "
                    "changement d'un fichier" % enfant.returncode)
    except (KeyboardInterrupt, _Arret):
        pass
    finally:
        arreter(enfant)
    return 0
