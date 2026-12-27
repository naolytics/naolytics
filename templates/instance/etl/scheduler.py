"""Le worker — `python -m etl.scheduler` (le composant `worker` du déploiement).

En conteneur il n'y a ni cron ni launchd : le worker dort, se réveille à
l'heure pleine, joue le cycle, le journalise, et RECOMMENCE. Une étape en
erreur ne le tue pas — la première panne d'une API tierce arrêterait
sinon la synchro jusqu'au prochain déploiement.

    python -m etl.scheduler          # la boucle (production)
    python -m etl.scheduler --once   # un cycle, puis sortie (essai sur le poste)

Un cycle :

1. les étapes HORAIRES (`HORAIRES`), plus les QUOTIDIENNES à l'heure
   `SYNC_DAILY_HOUR_UTC` (UTC, défaut 4) — chaque étape dans son propre
   sous-processus, avec un délai : une fuite de mémoire ou un blocage ne
   survit pas à son étape ;
2. l'issue enregistrée dans la base méta (`sync_health_core.record_cycle`) :
   un échec d'une étape CRITIQUE (`CRITIQUES`) fait monter le compteur qui
   déclenche l'alerte ;
3. le rendez-vous du core (`core.cycle`) : la santé et son alerte au
   mainteneur, les tables calculées, le rejeu de calibration, le contrôle
   des KPI validés, la télémétrie, le rejeu des règles mesurées, le rapport
   du mois. Il ne lève jamais.

L'arrêt : la plateforme envoie SIGTERM à chaque redéploiement, puis SIGKILL
une trentaine de secondes plus tard. L'attente passe par un
`threading.Event`, jamais par `time.sleep` (un sommeil interrompu par un
signal REPREND pour le temps restant) : au repos, l'arrêt est immédiat ;
en cycle, il a lieu à la fin de l'étape en cours, et le cycle interrompu
n'est PAS enregistré — sinon chaque redéploiement compterait un échec et
l'alerte partirait pour un geste d'exploitation normal.

Les horloges : le conteneur reste en UTC (`TZ` absent ou `UTC`, jamais un
fuseau civil) — le worker horodate avec l'horloge du processus et la
fraîcheur se mesure avec celle du serveur de base, en UTC.

Ce que l'agent change à l'étape 3 : `HORAIRES` et `QUOTIDIENNES` (une étape
par source, `etl/sync_<source>.py` copié d'un modèle de `etl/modeles/`),
et `CRITIQUES` (l'étape de la source critique, celle de `freshness_source`).
"""
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# (libellé, arguments de `python`, délai en secondes) — ADAPTER à l'étape 3.
HORAIRES = [
    # ("synchro <source>", ["-m", "etl.sync_<source>", "--incremental"], 1800),
    ("précalcul kpi (tête)", ["-m", "bi.warm", "--hot"], 1800),
]
QUOTIDIENNES = [
    ("précalcul kpi (complet)", ["-m", "bi.warm", "--all"], 3600),
]
# Les étapes dont l'échec fait monter le compteur d'alerte — ADAPTER.
CRITIQUES = set()

TRANCHE_S = 300
_arret = threading.Event()


def _log(msg):
    print("[%s UTC] %s" % (datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), msg),
          flush=True)


def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _sur_signal(signum, _frame):
    _arret.set()
    _log("signal %s reçu — arrêt demandé (au repos : immédiat ; en cycle : à la fin de "
         "l'étape en cours)" % signum)


def _armer_signaux():
    signal.signal(signal.SIGTERM, _sur_signal)
    signal.signal(signal.SIGINT, _sur_signal)


def heure_quotidienne():
    brut = (os.environ.get("SYNC_DAILY_HOUR_UTC") or "4").strip()
    try:
        h = int(brut)
        if 0 <= h <= 23:
            return h
    except ValueError:
        pass
    _log("SYNC_DAILY_HOUR_UTC illisible (%r) — repli sur 4" % brut)
    return 4


def _etape(libelle, args, delai):
    """Une étape dans son sous-processus → `ok`, `CODE n`, `DÉLAI`,
    `INTERROMPU` ou `ERREUR …`. Le signal d'arrêt est relayé à l'étape."""
    t0 = time.monotonic()
    try:
        p = subprocess.Popen([sys.executable] + list(args), cwd=str(ROOT))
    except Exception as e:  # noqa: BLE001
        return "ERREUR %s: %s" % (type(e).__name__, e)
    while True:
        try:
            code = p.wait(timeout=1)
            break
        except subprocess.TimeoutExpired:
            if _arret.is_set():
                p.terminate()
                try:
                    p.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    p.kill()
                return "INTERROMPU"
            if time.monotonic() - t0 > delai:
                p.kill()
                p.wait()
                return "DÉLAI"
    _log("  %s : code %d en %.0fs" % (libelle, code, time.monotonic() - t0))
    return "ok" if code == 0 else "CODE %d" % code


def _enregistrer(debut, etats):
    """L'issue du cycle dans la base méta — jamais bloquant."""
    try:
        from core import db_core, sync_health_core
        from bi.cache import _conn
        critique_ok = not any(st != "ok" for lib, st in etats if lib in CRITIQUES)
        sync_health_core.record_cycle(
            _conn, debut, _utcnow(), len(etats), sum(st == "ok" for _, st in etats),
            critique_ok, "; ".join("%s : %s" % (l, s) for l, s in etats if s != "ok") or None,
            meta_db=db_core.meta_db(ROOT))
    except Exception as e:  # noqa: BLE001
        _log("santé du cycle NON enregistrée — %s: %s" % (type(e).__name__, e))


def _rendez_vous():
    """Le cycle du core (`core.cycle.run`) : ne lève jamais."""
    try:
        from core import cycle as core_cycle
        out = core_cycle.run(ROOT, log=_log)
        _log("core.cycle : %s" % ", ".join("%s=%s" % (k, out[k]) for k in sorted(out)
                                            if k != "erreurs"))
        for e in out.get("erreurs") or ():
            _log("  core.cycle — %s" % e)
    except Exception as e:  # noqa: BLE001
        _log("core.cycle en erreur — %s: %s" % (type(e).__name__, e))


def cycle(heure):
    """Un cycle. → la liste `(libellé, état)` ; vide s'il a été interrompu
    avant la fin (et alors rien n'est enregistré)."""
    etapes = HORAIRES + (QUOTIDIENNES if datetime.now(timezone.utc).hour == heure else [])
    debut = _utcnow()
    _log("cycle — %d étape(s)" % len(etapes))
    etats = []
    for libelle, args, delai in etapes:
        if _arret.is_set():
            break
        etats.append((libelle, _etape(libelle, args, delai)))
    if _arret.is_set():
        _log("cycle INTERROMPU — non enregistré, rejoué au prochain créneau")
        return []
    _enregistrer(debut, etats)
    _rendez_vous()
    return etats


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    _armer_signaux()
    heure = heure_quotidienne()
    try:
        from bi.db import DEMO
        from etl.db_dwh import describe
        _log("worker démarré — cycle horaire, quotidien à %02d:00 UTC, %s"
             % (heure, "base de DÉMONSTRATION" if DEMO else "entrepôt %s" % describe()))
    except Exception as e:  # noqa: BLE001 — le démarrage se dit, il ne tombe pas
        _log("worker démarré — configuration illisible (%s: %s)" % (type(e).__name__, e))
    if "--once" in argv:
        etats = cycle(heure)
        return 0 if etats and all(st == "ok" for _, st in etats) else 1
    while not _arret.is_set():
        cycle(heure)
        prochain = 3600 - (time.time() % 3600) + 5
        while not _arret.is_set() and prochain > 0:
            pas = min(TRANCHE_S, prochain)
            _arret.wait(pas)
            prochain -= pas
    _log("worker arrêté")
    return 0


if __name__ == "__main__":
    sys.exit(main())
