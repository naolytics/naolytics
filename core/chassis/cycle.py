"""Le rendez-vous unique de l'exploitation — le châssis (MANAGED par doctrine-core).

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.

À appeler APRÈS chaque cycle d'ETL (le worker a déjà appelé
`sync_health_core.record_cycle` avec ses propres étapes). Un seul appel, et
le châssis décide de ce qui est dû :

1. la **santé de la synchro** : l'état consolidé, et l'alerte au control
   plane s'il y a une transition (entrée en alerte, rétablissement) ou un
   rappel quotidien à faire ;
2. les **tables calculées**, reconstruites à chaque cycle
   (`tables_calculees_core.reconstruire`), après l'alerte, qui n'attend pas
   un calcul : l'échec d'une table garde ses données d'avant, se dit, et
   n'arrête pas les autres ;
3. le **rejeu de calibration**, s'il n'a pas encore tourné aujourd'hui sous
   le core installé — ou si celui du jour est en erreur (un KPI non
   calculé : le DWH injoignable à 3 h), repris, `REJEUX_PAR_JOUR` fois par
   jour au plus ;
4. le **contrôle des KPI validés** : chacun se recalcule une fois par jour
   sur la période de son chiffre connu (`references_core.controler`, appelé
   à chaque cycle : il ne prend que ce qui est dû) ;
5. la **télémétrie**, si elle n'est pas encore partie aujourd'hui ;
6. le **rejeu des règles mesurées** : chaque règle « mesuré » en vigueur
   rejoue sa requête une fois par jour, sous le profil de son constat, et
   son contrôle dit si elle rend toujours ce qu'elle rendait
   (`controles_core.rejouer`, appelé à chaque cycle : il ne prend que ce
   qui est dû — une règle pas encore rejouée ce jour, une première
   anomalie à reprendre — et borne chaque passage) ; il constate, il
   n'écrit rien dans la doctrine ;
7. le **rapport de conformité** du mois écoulé, le 1er du mois — ou dès
   qu'il manque en base ;
8. la **purge du journal des comptes** (`acces_log`, 180 jours), quand
   l'instance a des comptes.

Jamais d'exception : un rendez-vous qui planterait le scheduler serait le
comble. Tout vient de `.doctrine.json` (fabrique de connexion, base méta,
source critique) : l'instance n'a rien à passer. Sans fabrique, seules la
télémétrie (sans compteurs de base) et la santé (non mesurée) jouent — et
ça se dit.

La LICENCE d'abord : le verdict du juge (`licence_core.droit`, à
l'horloge réelle), dans `licence`. En grâce ou suspendue, le cycle demande
une fois la clé courante au control plane (`licence_core.actualiser`, sans
écrire `.doctrine-licence` : le fichier est l'affaire de la synchro, qui
le commite) — une clé renouvelée entre-temps débloque dans le cycle même,
pas au lendemain —, puis relit le verdict. SUSPENDUE, elle arrête les CALCULS DU
CORE : les tables calculées, le rejeu de calibration, le contrôle des KPI
validés, le rejeu des règles mesurées et le rapport de conformité ne jouent
pas (« suspendue (licence expired) ») — un état du cycle, jamais une erreur.
La santé, la télémétrie (le canal par lequel la clé renouvelée et la
révocation arrivent) et la purge jouent toujours ; le code du client
(l'ETL, ses KPI, le pré-calcul) ne passe pas par ici.

En DÉMONSTRATION (`"demo": true` dans `.doctrine.json`, le temps que
l'entrepôt arrive) : la santé vaut « démonstration » et aucune alerte ne
monte — une base de chiffres inventés n'a pas de synchro à surveiller, et
une alerte de démonstration réveillerait le mainteneur pour rien ; le
rapport de conformité n'est pas produit (« démonstration ») — il attesterait
des chiffres qui n'existent pas ; aucune table ne se calcule
(« démonstration ») — il n'y a pas d'entrepôt où la ranger. Calibration,
contrôle des KPI validés, rejeu des règles mesurées, télémétrie et purge
jouent comme d'habitude : le mainteneur doit voir l'installation avancer. La
licence d'une démonstration se juge comme les autres.
"""
import argparse
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from . import (calibration_core, cli_core, comptes_core, conformite_core, controles_core,
               db_core, doctrine_core, licence_core, references_core, sync_health_core,
               tables_calculees_core, telemetry_core)

USAGE = """\
Ce qui se lance après chaque cycle d'ETL : le châssis fait ce qui est dû.

  .venv/bin/python -m core.cycle [--root DIR] [--json]
"""

EPILOG = """\
Sortie toujours 0, le journal sur la sortie d'erreur ; les erreurs se
nomment dans le résultat (erreurs).
"""

# Les rejeux de calibration d'un jour, au plus — le premier, et ses reprises
# quand il est en erreur : un DWH qui ne répond pas ne se martèle pas à
# chaque cycle d'ETL. Ils se comptent au journal (`calibration_log`).
REJEUX_PAR_JOUR = 3
# Ce que dit le compte rendu quand le rejeu du jour est encore en erreur et
# que ses reprises sont épuisées : demain, la nuit rejoue.
EN_ERREUR_EPUISE = "en erreur (%d rejeux aujourd'hui)"
# Ce que dit le compte rendu quand les règles mesurées ont déjà été rejouées
# ce jour-là : aucune n'est due (`controles_core.bilan_dit`).
REGLES_DEJA_REJOUEES = controles_core.DEJA_REJOUEES
# Ce que disent les tables calculées, la calibration, les KPI validés, le rejeu
# des règles mesurées et le rapport quand la licence arrête les calculs du core : un
# ÉTAT de l'étape, jamais une erreur — le worker n'a pas failli, c'est le
# droit d'usage qui manque, et le cycle le dit.
SUSPENDUE = "suspendue (licence %s)"


def _aujourdhui(v):
    """Vrai si l'horodatage `v` (chaîne ISO, datetime, ou None) est
    d'aujourd'hui — en heure locale, celle où la base écrit. Un horodatage
    ISO suffixé `Z` (celui de la télémétrie, `pushed_at`) est en UTC : il se
    ramène d'abord à l'heure locale — sinon, entre minuit et le décalage
    horaire, la télémétrie du jour passait pour celle de la veille et
    partait deux fois."""
    if not v:
        return False
    if isinstance(v, datetime):
        s = v.strftime("%Y-%m-%d")
    else:
        s = str(v)
        if s.endswith("Z") and len(s) >= 19:
            try:
                utc = datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")
                s = utc.replace(tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d")
            except ValueError:
                pass
        s = s[:10]
    return s == date.today().isoformat()


def _rejeux_du_jour(conn_factory, root, meta_db, dialect):
    """`calibration_core.rejeux_du_jour` : `(n, en_erreur)` pour le core
    installé — un journal qui ne se lit pas vaut « rien aujourd'hui » : le
    rejeu joue, et dit lui-même s'il n'a pas pu s'écrire."""
    try:
        return calibration_core.rejeux_du_jour(conn_factory, root, meta_db=meta_db,
                                               dialect=dialect)
    except Exception:  # noqa: BLE001
        return 0, False


def _verdict(root, conn_factory, meta_db, dialect):
    """Le verdict du juge pour cette racine et cette base — à l'horloge
    RÉELLE, jamais `today` (la date du scénario, qui ne sert qu'au mois du
    rapport) : une clé s'arrête à l'instant qu'elle porte."""
    return licence_core.droit(root=root, conn_factory=conn_factory, meta_db=meta_db,
                              dialect=dialect if conn_factory is not None else None)


def _derniere_telemetrie(conn_factory, meta_db, dialect):
    try:
        return telemetry_core.state(conn_factory, meta_db=meta_db,
                                    dialect=dialect).get("pushed_at")
    except Exception:  # noqa: BLE001
        return None


def run(root=None, log=None, today=None):
    """Joue ce qui est dû et rend le compte rendu :

        {"licence": "ok|expiring|expired|revoked|unknown",
         "sante": "ok|alert|unknown|non mesurée|démonstration", "alerte": bool,
         "fraicheur_h": float|None,
         "tables": "N reconstruite(s) sur N[, …] (`tables_calculees_core.bilan_dit`)|aucune"
                   "|sans base|démonstration|suspendue (licence expired)",
         "calibration": "ok|drift|error|déjà faite|en erreur (3 rejeux aujourd'hui)|sans base"
                        "|suspendue (licence expired)",
         "kpis_valides": "N recalculé(s) sur N[, …] (`references_core.bilan_dit`)|aucun"
                         "|sans base|suspendue (licence expired)",
         "telemetrie": "envoyée|non envoyée|déjà envoyée",
         "regles": "N rejouée(s) : … (`controles_core.bilan_dit`)|aucune règle mesurée à "
                   "rejouer|déjà rejouées|sans base|suspendue (licence expired)",
         "conformite": "AAAA-MM rangé|AAAA-MM non rangé|rien à faire|sans base|démonstration"
                       "|suspendue (licence expired)",
         "journal": "N ligne(s) purgée(s)|aucun compte encore|sans base",
         "erreurs": [...]}

    `licence` : le statut du juge (`licence_core.droit`) — relu après la
    télémétrie, qui peut ranger une clé renouvelée ou apprendre une
    révocation. Suspendue (`expired`, `revoked`, `unknown`), les tables
    calculées, la calibration, les KPI validés, le rejeu des règles et le
    rapport valent « suspendue (licence <statut>) » — sauf « sans base » et
    « démonstration », qui disent avant elle qu'il n'y avait rien à
    calculer — et RIEN n'entre dans `erreurs`.

    `fraicheur_h` est l'âge, en heures, de la dernière synchro réussie de
    la source critique (`freshness_source`, lu dans `run_log` par
    `sync_health_core.status`) ; None quand elle n'est pas mesurée — pas de
    source critique déclarée, aucune synchro réussie encore, démonstration.
    Une santé `ok` sans elle ne prouve pas qu'une source est répliquée :
    une table absente ne compte pas, le worker n'est peut-être jamais passé
    (c'est ce que `verifier` exige à l'étape 3).

    `calibration` : « déjà faite » quand le dernier rejeu du jour, sous le
    core INSTALLÉ, est sans `error` (une dérive est un verdict : il est
    fait) ; en erreur, le rejeu se REPREND — les modules d'un tableau
    officiel n'engagent que sur un rejeu récent —, `REJEUX_PAR_JOUR` fois par jour au
    plus, puis « en erreur (3 rejeux aujourd'hui) » jusqu'au lendemain. Un
    rejeu sous un core candidat que la synchro a défait ne compte pas.
    """
    log = log or (lambda m: print(m, file=sys.stderr))
    today = today or date.today()
    root = Path(root or db_core.racine()).resolve()
    with db_core.dans_la_racine(root):
        return _run(root, log, today)


def _run(root, log, today):
    out = {"licence": None, "sante": None, "alerte": False, "fraicheur_h": None, "tables": None,
           "calibration": None, "kpis_valides": None, "regles": None, "telemetrie": None,
           "conformite": None, "journal": None, "erreurs": []}

    def note(etape, e):
        out["erreurs"].append("%s : %s: %s" % (etape, type(e).__name__, e))
        log("  cycle — %s : %s: %s" % (etape, type(e).__name__, e))

    try:
        reglages = db_core.reglages(root)
        conn_factory = db_core.conn_factory(root)
    except Exception as e:  # noqa: BLE001 — .doctrine.json illisible, fabrique introuvable
        note("réglages", e)
        reglages, conn_factory = {}, None
    meta_db = reglages.get("meta_db")
    dialect = db_core.dialecte(conn_factory) if conn_factory else "mysql"
    # Seul `true` JSON vaut vrai : une démonstration qui s'allumerait sur une
    # chaîne « false » éteindrait l'alerte d'une instance réelle.
    demo = reglages.get("demo") is True

    # 0. la licence : le verdict, et — en grâce ou suspendue — la clé
    # courante demandée une fois au control plane, puis le verdict relu. Le
    # juge est total ; s'il levait quand même, le cycle le consigne (une
    # fois) et s'arrête de calculer plutôt que de calculer sans savoir.
    juge_en_panne = []

    def juger(actualiser=False):
        if juge_en_panne:
            return True
        try:
            d = _verdict(root, conn_factory, meta_db, dialect)
            if actualiser and (d.get("bloque") or d.get("statut") == "expiring"):
                r = licence_core.actualiser(root=root, conn_factory=conn_factory,
                                            meta_db=meta_db,
                                            dialect=dialect if conn_factory is not None else None,
                                            log=log)
                log("  licence : clé demandée au control plane — %s%s"
                    % (r.get("etat"), " (%s)" % r["detail"] if r.get("detail") else ""))
                d = _verdict(root, conn_factory, meta_db, dialect)
        except Exception as e:  # noqa: BLE001 — un juge qui lèverait n'autorise aucun calcul
            note("licence", e)
            juge_en_panne.append(e)
            d = {"statut": "unknown", "bloque": True}
        out["licence"] = d.get("statut") or "unknown"
        return d.get("bloque") is not False

    bloque = juger(actualiser=True)

    # 1. la santé, et l'alerte si elle est due — jamais en démonstration
    if demo:
        out["sante"] = "démonstration"
    elif conn_factory is None:
        out["sante"] = "non mesurée"
    else:
        try:
            st = sync_health_core.status(conn_factory, reglages.get("freshness_source"),
                                         meta_db=meta_db)
            out["sante"] = st["level"]
            out["fraicheur_h"] = st.get("freshness_h")
            # `alerte` est une AFFIRMATION (« alerte poussée ») : vrai seulement
            # si le control plane a ACCEPTÉ un envoi — pas sur une ligne de journal.
            out["alerte"] = bool(sync_health_core.notify_if_needed(
                conn_factory, st, root=str(root), meta_db=meta_db, log=log))
        except Exception as e:  # noqa: BLE001
            note("santé", e)

    # 2. les tables calculées ; jamais sous une licence suspendue — c'est un
    # calcul du core
    if demo:
        out["tables"] = "démonstration"
    elif conn_factory is None:
        out["tables"] = "sans base"
    elif bloque:
        out["tables"] = SUSPENDUE % out["licence"]
    else:
        try:
            out["tables"] = tables_calculees_core.bilan_dit(tables_calculees_core.reconstruire(
                conn_factory, root=root, meta_db=meta_db, dialect=dialect,
                log=lambda m: log("  " + m)))
        except Exception as e:  # noqa: BLE001
            note("tables calculées", e)

    # 3. le rejeu de calibration, une fois par jour — repris quand celui du
    # jour est en erreur, `REJEUX_PAR_JOUR` fois au plus ; jamais sous une
    # licence suspendue : c'est un calcul du core
    if conn_factory is None:
        out["calibration"] = "sans base"
    elif bloque:
        out["calibration"] = SUSPENDUE % out["licence"]
    else:
        try:
            n, en_erreur = _rejeux_du_jour(conn_factory, root, meta_db, dialect)
            if n and not en_erreur:
                out["calibration"] = "déjà faite"
            elif n >= REJEUX_PAR_JOUR:
                out["calibration"] = EN_ERREUR_EPUISE % n
            else:
                res = calibration_core.replay(root, conn_factory=conn_factory,
                                              meta_db=meta_db, dialect=dialect, log=log)
                out["calibration"] = res["status"]
        except Exception as e:  # noqa: BLE001
            note("calibration", e)

    # 4. les KPI validés : chacun recalculé une fois par jour, après les tables
    # calculées, qu'il peut lire ; jamais sous une licence suspendue. Leur
    # écart se range, il n'est pas une erreur du cycle.
    if conn_factory is None:
        out["kpis_valides"] = "sans base"
    elif bloque:
        out["kpis_valides"] = SUSPENDUE % out["licence"]
    else:
        try:
            out["kpis_valides"] = references_core.bilan_dit(references_core.controler(
                conn_factory, doctrine_core.ouvreur_de_profil(root), meta_db=meta_db,
                dialect=dialect, log=lambda m: log("  " + m)))
        except Exception as e:  # noqa: BLE001
            note("KPI validés", e)

    # 5. la télémétrie, une fois par jour
    try:
        if conn_factory is not None and _aujourdhui(
                _derniere_telemetrie(conn_factory, meta_db, dialect)):
            out["telemetrie"] = "déjà envoyée"
        else:
            _, reponse, _ = telemetry_core.envoyer(root, conn_factory, meta_db=meta_db,
                                                    dialect=dialect, log=log)
            out["telemetrie"] = "envoyée" if reponse else "non envoyée"
    except Exception as e:  # noqa: BLE001
        note("télémétrie", e)
    # La réponse a pu ranger une clé renouvelée (un déblocage dans le même
    # cycle) ou apprendre une révocation (un arrêt avant le rapport).
    if out["telemetrie"] == "envoyée":
        bloque = juger()

    # 6. le rejeu des règles mesurées : chacune une fois par jour, sous le
    # profil de son constat ; jamais sous une licence suspendue — c'est un
    # calcul du core, jugé APRÈS la télémétrie, qui peut apprendre une
    # révocation ou ranger une clé renouvelée. Appelé à chaque cycle : il
    # ne prend que ce qui est dû, et se borne (`controles_core.rejouer`).
    # Il constate, il n'écrit rien dans la doctrine. L'erreur d'UNE règle
    # ne remonte pas (elle se range par sa classe) : celle qui se note ici
    # est celle de la base méta, comme aux autres étapes.
    if conn_factory is None:
        out["regles"] = "sans base"
    elif bloque:
        out["regles"] = SUSPENDUE % out["licence"]
    else:
        try:
            out["regles"] = controles_core.bilan_dit(controles_core.rejouer(
                conn_factory, doctrine_core.ouvreur_de_profil(root), meta_db=meta_db,
                dialect=dialect, log=lambda m: log("  " + m)))
        except Exception as e:  # noqa: BLE001
            note("règles", e)

    # 7. le rapport du mois écoulé : le 1er, ou dès qu'il manque — jamais sur
    # des chiffres inventés, jamais sous une licence suspendue
    if demo:
        out["conformite"] = "démonstration"
    elif conn_factory is None:
        out["conformite"] = "sans base"
    elif bloque:
        out["conformite"] = SUSPENDUE % out["licence"]
    else:
        try:
            mois = conformite_core.previous_month(today)
            deja = conformite_core.load_report(conn_factory, mois, meta_db=meta_db,
                                               dialect=dialect)
            if deja and today.day != 1:
                out["conformite"] = "rien à faire"
            elif deja and _aujourdhui(deja.get("generated_at")):
                out["conformite"] = "rien à faire"
            else:
                _, range_ok, _ = conformite_core.produire(
                    root, conn_factory, month=mois, meta_db=meta_db, dialect=dialect, log=log)
                out["conformite"] = "%s %s" % (mois, "rangé" if range_ok else "non rangé")
        except Exception as e:  # noqa: BLE001
            note("conformité", e)

    # 8. le journal des comptes se borne (180 jours). Le worker n'est pas
    # une porte : il calcule sous le badge de la base, il purge seulement.
    # Les tables des comptes naissent au premier montage du cockpit : un
    # worker passé avant lui (une instance neuve) ne les trouve pas encore,
    # et ce silence-là est normal.
    if conn_factory is None:
        out["journal"] = "sans base"
    else:
        try:
            n = comptes_core.purger_journal(conn_factory, meta_db=meta_db, dialect=dialect)
            out["journal"] = "%d ligne(s) purgée(s)" % n
        except Exception as e:  # noqa: BLE001
            # « aucun compte encore » ne se dit que si la TABLE manque : un
            # DELETE refusé ou une base injoignable est une erreur.
            if db_core.table_absente(e):
                out["journal"] = "aucun compte encore"
            else:
                note("journal", e)
    return out


def main(argv=None):
    p = cli_core.Analyseur(prog="core.cycle", description=USAGE, epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", default=None)
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    try:
        out = run(args.root)
    except Exception as e:  # noqa: BLE001 — jamais une trace, jamais une sortie non nulle
        print("cycle : erreur interne — %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 0
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("cycle : santé %s%s · tables calculées %s · calibration %s · KPI validés %s"
              " · règles %s · télémétrie %s · conformité %s · journal %s · licence %s%s"
              % (out["sante"], " (alerte poussée)" if out["alerte"] else "",
                 out["tables"], out["calibration"], out["kpis_valides"], out["regles"],
                 out["telemetrie"], out["conformite"], out["journal"], out["licence"],
                 " · %d erreur(s), voir stderr" % len(out["erreurs"]) if out["erreurs"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
