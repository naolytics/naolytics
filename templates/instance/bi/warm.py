"""Le pré-calcul des KPI dans le cache — la fraîcheur du cockpit.

Exécuté par le worker (`etl/scheduler.py`) après la synchro, ou à la main :
le serveur SERT le cache et ne calcule à la visite que ce qui manque ou ce
qu'on lui demande de recalculer. Une valeur calculée par un autre code (un
module retouché, une nouvelle version du core) se sert telle quelle pendant
que le serveur la recalcule à part, une fois ; ce pré-calcul la reprend
aussi (`cache_core.perime`). C'est ce qui évite qu'une carte lourde fasse
attendre la page — et, derrière la passerelle de la plateforme, un délai
dépassé devient une erreur.

    python -m bi.warm --hot   # les cartes de la première porte, et toutes celles
                              # absentes du cache (premier déploiement, KPI ajouté)
    python -m bi.warm --all   # tout le registre

`run(stop=…)` accepte un drapeau d'arrêt (un `threading.Event` ou un
callable) : un SIGTERM reçu pendant le pré-calcul coupe entre deux KPI au
lieu d'attendre le dernier. Sortie 0 si les erreurs restent sous un
cinquième des cartes calculées : quelques KPI en erreur ne condamnent pas
le cycle, un échec massif si — il se voit au journal et dans la santé.
"""
import sys
import time

from bi import cache
from bi.db import get_ctx
from bi.registry import PORTES, load_kpis
from core import cache_core

# ADAPTER : les cartes qui n'ont de sens que fraîches, recalculées à chaque
# cycle même hors de la première porte.
HOT_KEYS = set()


def _arrete(stop):
    if stop is None:
        return False
    return stop.is_set() if hasattr(stop, "is_set") else bool(stop())


def selection(kpis, tout=False):
    """Les KPI à recalculer : tout, ou la tête (les onglets de la première
    porte, `HOT_KEYS`, ce que le cache n'a pas encore, et ce qu'un autre
    code a calculé — un module KPI modifié, une nouvelle version du core :
    `cache_core.perime`)."""
    if tout:
        return list(kpis)
    tete = set(PORTES[0][3]) if PORTES else set()
    presents = set(cache.keys())
    return [k for k in kpis
            if k.get("tab") in tete or k["key"] in HOT_KEYS or k["key"] not in presents
            or cache_core.perime(cache.get(k["key"]), k)]


def run(stop=None, tout=False, log=print):
    """→ (nombre calculé, nombre en erreur, interrompu)."""
    kpis, erreurs, _ = load_kpis()
    for e in erreurs:
        log("  registre : %s" % e)
    choix = selection(kpis, tout)
    ctx = get_ctx()
    log("pré-calcul %s : %d KPI (cutoff %s)" % ("complet" if tout else "de tête",
                                                 len(choix), ctx["cutoff"]))
    t0, n_err = time.time(), 0
    for rang, k in enumerate(choix):
        if _arrete(stop):
            log("  INTERROMPU — arrêt demandé après %d/%d KPI" % (rang, len(choix)))
            return rang, n_err, True
        t1 = time.time()
        res = cache.compute_and_store(k, ctx)
        if not res.get("ok"):
            n_err += 1
            log("  ERREUR %-34s %s" % (k["key"], str(res.get("error"))[:160]))
        elif time.time() - t1 > 20:
            log("  %-34s %5.0fs (lourd)" % (k["key"], time.time() - t1))
    log("terminé : %d KPI, %d erreur(s), %.0fs" % (len(choix), n_err, time.time() - t0))
    return len(choix), n_err, False


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    n, n_err, interrompu = run(tout="--all" in argv,
                               log=lambda m: print(m, flush=True))
    if interrompu:
        return 130
    return 0 if n_err < max(1, n // 5) else 1


if __name__ == "__main__":
    sys.exit(main())
