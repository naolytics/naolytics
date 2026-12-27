"""Rapport de conformité mensuel — le châssis (MANAGED par doctrine-core).

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.

Le trou que ce moteur bouche : la garantie de méthode promet au client
que ses chiffres sont surveillés — rejeu de calibration chaque nuit, santé
de la synchro à chaque cycle, revue de code par le harnais. Mais une
surveillance dont personne ne voit jamais le compte-rendu vaut une
surveillance absente.

Le principe : une fois par mois (le 1er, par `core.cycle`), on relit ce
que les autres moteurs ont ÉCRIT en base méta pendant le mois écoulé —
`cycle_log` (santé de synchro), `calibration_log` (rejeu), et pour l'usage
`kpi_view`, `acces_log`, `mcp_log`, `doctrine_versions`, `kpi_sql`,
`tableaux` — plus le journal git et le marqueur du core, et on en fait UNE
page, en français, lisible par un DAF sans lexique : « Vos chiffres ce
mois-ci », « Ce qui a été surveillé », « L'usage ce mois-ci », « Version
et garantie ». Le rapport se génère CHEZ LE CLIENT, avec ses valeurs, se
range dans `conformite_reports` (la base méta survit aux redéploiements,
le disque du worker non) et se lit sur la carte « Conformité » du
dashboard.

Le résumé (`summary`) est la seule chose qui monte au control plane : des
statuts et des compteurs — jamais une valeur de KPI, jamais un nom de
table. C'est testé. L'usage n'y figure pas : il reste chez le client.

Le rapport est un CALCUL DU CORE : sous une licence suspendue (le juge,
`licence_core.droit`), il ne se produit pas — le cycle le saute, la CLI
`build` refuse. Le statut de licence qu'il porte est celui du juge, la fin
de période payée comprise.

Chassis pur : stdlib uniquement, aucune règle d'instance. Tout échoue
OUVERT : `build()` ne lève jamais — une table absente ou un `git`
injoignable devient une note dans le rapport, pas une exception.
"""
import argparse
import json
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import cli_core, db_core, periode_core

USAGE = """\
Le rapport de conformité d'un mois, construit chez le client et rangé dans
la base méta.

  .venv/bin/python -m core.conformite_core build [--month AAAA-MM] [--root DIR]
        [--no-git] [--no-push] [--json]
"""

EPILOG = """\
Sorties : 0 rapport construit (rangé ou non, transmis ou non : la sortie le
dit) · 1 refus : la licence suspend les calculs du core, rien n'est
construit, rangé ni envoyé · 2 erreur interne (mois mal formé, racine
introuvable).
"""

MARKER_FILE = ".doctrine-core.json"
TRAPS_DIR = "docs/method/traps"
CONFORMITE_PATH = "/v1/conformite"
SEUIL_ECHECS = 3   # en miroir de `sync_health_core.MAX_FAILURES`
# Le mois de grâce après la fin de la période payée : le core sert jusqu'au
# jour `fin + GRACE_JOURS` inclus — en miroir de `sync.licence.GRACE_JOURS`
# (ce moteur se charge seul, sans le lecteur de clés).
GRACE_JOURS = 30
# Un rapport rangé par une version antérieure à celle-ci se relit dans ses
# propres mots.
LICENCE_D_USAGE = (0, 50, 0)
# La doctrine locale, pour l'usage : les `.md` sous `docs/`, hors le miroir
# du core et les photos datées (les mêmes exclusions que la recherche du
# MCP, plus le miroir, que l'instance n'écrit pas).
DOCS_HORS_DOCTRINE = ("method", "analyses")
# Les outils du MCP qui LISENT la doctrine : l'instruction, la recherche,
# la lecture de la doctrine vivante.
OUTILS_DOCTRINE = ("brief", "search_docs", "doctrine_lire")
# Les outils du MCP qui interrogent l'entrepôt par une requête AD HOC : la
# requête libre, et l'essai d'un KPI en SQL (une requête qu'on essaie, rien
# ne s'écrit). Proposer et retirer un KPI en SQL se comptent à part, dans
# le registre `kpi_sql` lui-même (`_kpi_sql_usage`).
OUTILS_REQUETES = ("read_sql", "kpi_sql_essayer")

# Le REGISTRE DES RAPPORTS : une ligne par mois, le rapport complet en JSON.
# Les colonnes d'attestation des versions antérieures (`summary_sha`,
# `attested`, `attested_at`) restent sur une table déjà créée et ne sont
# plus ni écrites ni lues.
DDL_REPORTS = {
    "mysql": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          `month`        VARCHAR(7)   NOT NULL,
          `instance`     VARCHAR(64)  NULL,
          `generated_at` VARCHAR(32)  NULL,
          `level`        VARCHAR(16)  NULL,
          `report`       LONGTEXT     NOT NULL,
          `updated_at`   DATETIME     NOT NULL,
          PRIMARY KEY (`month`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
    ],
    "sqlite": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          month        TEXT    PRIMARY KEY,
          instance     TEXT    NULL,
          generated_at TEXT    NULL,
          level        TEXT    NULL,
          report       TEXT    NOT NULL,
          updated_at   TEXT    NOT NULL
        )
        """,
    ],
}

_MONTH_RX = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
         "août", "septembre", "octobre", "novembre", "décembre"]


# ── accès base ──────────────────────────────────────────────────────────────

def _table(nom, meta_db=None, dialect="mysql"):
    return db_core.meta_table(nom, dialect=dialect, meta_db=meta_db)


_ph = db_core.ph


_exec = db_core.executer


_table_absente = db_core.table_absente


def ensure_schema(conn_factory, meta_db=None, dialect="mysql"):
    for stmt in DDL_REPORTS[dialect]:
        _exec(conn_factory, stmt.format(t=_table("conformite_reports", meta_db, dialect)))


def _now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _dt_str(v):
    return v.strftime("%Y-%m-%d %H:%M") if isinstance(v, datetime) else \
        (str(v)[:16] if v else None)


# ── les mois ────────────────────────────────────────────────────────────────

def previous_month(today=None):
    """Le mois écoulé, `AAAA-MM` : le rapport du 1er parle du mois d'avant."""
    today = today or date.today()
    y, m = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    return f"{y:04d}-{m:02d}"


def month_bounds(month):
    """(début inclus, fin exclue) en chaînes `AAAA-MM-JJ HH:MM:SS` : une
    chaîne ISO se compare comme une date, en sqlite comme en mysql."""
    if not isinstance(month, str) or not _MONTH_RX.match(month):
        raise ValueError(f"mois attendu au format AAAA-MM, reçu {month!r}")
    y, m = int(month[:4]), int(month[5:7])
    ny, nm = (y, m + 1) if m < 12 else (y + 1, 1)
    return f"{y:04d}-{m:02d}-01 00:00:00", f"{ny:04d}-{nm:02d}-01 00:00:00"


def month_label(month):
    """« août 2026 » — sans dépendre de la locale du serveur."""
    try:
        return f"{_MOIS[int(month[5:7]) - 1]} {month[:4]}"
    except Exception:  # noqa: BLE001
        return str(month)


# ── les sources du rapport ──────────────────────────────────────────────────

def _read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _instance_id(marker):
    """L'identifiant d'instance : `instance_id` au premier niveau du
    marqueur, sinon celui du bloc `licence` (un marqueur qui ne le porte
    pas encore au premier niveau) — jamais vide, un rapport sans nom ne se
    classe pas."""
    bloc = marker.get("licence") if isinstance(marker.get("licence"), dict) else {}
    for v in (marker.get("instance_id"), bloc.get("instance_id")):
        if isinstance(v, str) and v.strip():
            return v.strip()
    return "instance"


def _licence(root, marker, conn_factory, meta_db, dialect):
    """`(statut, fin, abonnement)` de la licence, tels que le JUGE les rend
    (`licence_core.droit` : la clé vérifiée sur place, la base méta
    comprise) — pas le bloc du marqueur, que plus rien ne rafraîchit entre
    deux synchros. `abonnement` : `{"etat", "essai_fin"}` quand la clé est
    celle d'un abonnement (où il en est le jour du rapport), None sinon. Un
    prélèvement en échec s'y lit « actif » (`licence_core.pour_le_compte`) :
    le rapport se donne à un profil, et l'état d'un paiement ne se dit qu'aux
    superadmins.
    Sans juge chargé (une copie partielle du châssis) : le bloc du marqueur,
    à titre d'information, sans abonnement. Jamais d'exception."""
    juge = _voisin("licence_core")
    if juge is not None:
        try:
            d = juge.pour_le_compte(
                juge.droit(root=root, conn_factory=conn_factory, meta_db=meta_db,
                           dialect=dialect if conn_factory is not None else None), False)
            a = d.get("abonnement") if isinstance(d.get("abonnement"), dict) else None
            return (d.get("statut") or "unknown", d.get("fin"),
                    {"etat": a.get("etat"), "essai_fin": a.get("essai_fin")} if a else None)
        except Exception:  # noqa: BLE001 — le juge est total ; à défaut, le marqueur
            pass
    bloc = marker.get("licence") if isinstance(marker.get("licence"), dict) else {}
    return bloc.get("status") or "unknown", bloc.get("expires"), None


def _sync_section(conn_factory, month, meta_db, dialect, notes):
    """`cycle_log` sur le mois : cycles, cycles entièrement réussis, cycles
    avec une étape critique en échec, « alertes » = séries d'au moins
    `SEUIL_ECHECS` échecs critiques consécutifs."""
    sec = {"cycles_total": 0, "cycles_ok": 0, "critical_failures": 0, "alerts": 0,
           "level": "ok"}
    if conn_factory is None:
        notes.append("santé de la synchronisation non lue (pas de base du cockpit)")
        return sec
    t, ph = _table("cycle_log", meta_db, dialect), _ph(dialect)
    lo, hi = month_bounds(month)
    try:
        rows = _exec(conn_factory,
                     f"SELECT started_at, steps_total, steps_ok, critical_ok FROM {t} "
                     f"WHERE started_at >= {ph} AND started_at < {ph} "
                     f"ORDER BY started_at, id", (lo, hi), fetch="all")
    except Exception as e:  # noqa: BLE001
        notes.append(f"historique des synchronisations illisible ({type(e).__name__})")
        return sec
    streak = 0
    for r in rows:
        sec["cycles_total"] += 1
        total, ok = int(r.get("steps_total") or 0), int(r.get("steps_ok") or 0)
        if ok >= total:
            sec["cycles_ok"] += 1
        crit = r.get("critical_ok")
        if int(crit if crit is not None else 1):
            streak = 0
        else:
            sec["critical_failures"] += 1
            streak += 1
            if streak == SEUIL_ECHECS:
                sec["alerts"] += 1
    if sec["alerts"]:
        sec["level"] = "alert"
    if not rows:
        notes.append("aucune synchronisation enregistrée ce mois-ci")
    return sec


def _calibration_section(conn_factory, month, meta_db, dialect, notes):
    """`calibration_log` sur le mois : le DERNIER rejeu du mois fait le
    verdict ; `drifts` = les KPI en dérive de ce rejeu (la ligne du journal
    tient lieu de registre d'incidents)."""
    sec = {"kpis": 0, "ok": 0, "drift": 0, "error": 0, "last_replay": None,
           "level": "ok", "drifts": []}
    if conn_factory is None:
        notes.append("contrôle des chiffres de référence non lu (pas de base du cockpit)")
        return sec
    t, ph = _table("calibration_log", meta_db, dialect), _ph(dialect)
    lo, hi = month_bounds(month)
    try:
        row = _exec(conn_factory,
                    f"SELECT MAX(ran_at) AS last FROM {t} "
                    f"WHERE ran_at >= {ph} AND ran_at < {ph}", (lo, hi), fetch="one")
        last = (row or {}).get("last")
        if not last:
            notes.append("aucun contrôle des chiffres de référence enregistré ce mois-ci")
            return sec
        rows = _exec(conn_factory,
                     f"SELECT kpi_key, status, message FROM {t} WHERE ran_at = {ph}",
                     (last,), fetch="all")
    except Exception as e:  # noqa: BLE001
        notes.append(f"historique des chiffres de référence illisible ({type(e).__name__})")
        return sec
    sec["last_replay"] = _dt_str(last)
    for r in rows:
        s = r.get("status")
        if s in ("ok", "drift", "error"):
            sec[s] += 1
        sec["kpis"] += 1
        if s == "drift":
            sec["drifts"].append({"key": str(r.get("kpi_key") or "?"),
                                  "message": str(r.get("message") or "")[:300]})
    if sec["drift"] or sec["error"]:
        sec["level"] = "alert"
    return sec


def _gate_section(root, month, notes, git=True):
    """`git log` du mois : le nombre de commits passés par le harnais.
    Meilleur effort : pas de git → None (« non disponible »)."""
    sec = {"commits": None}
    if not git:
        return sec
    lo, hi = month_bounds(month)
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "log", f"--since={lo}", f"--until={hi}", "--format=%h"],
            capture_output=True, text=True, timeout=20, check=False)
        if out.returncode != 0:
            notes.append(SANS_HISTORIQUE)
            return sec
        sec["commits"] = len([l for l in out.stdout.splitlines() if l.strip()])
    except Exception as e:  # noqa: BLE001
        notes.append(f"{SANS_HISTORIQUE} ({type(e).__name__})")
    return sec


def _traps_families(root):
    """Les familles de pièges surveillées : les `.md` de `docs/method/traps/`
    hors `README.md`."""
    d = Path(root) / TRAPS_DIR
    try:
        return sum(1 for f in d.glob("*.md") if f.name.lower() != "readme.md")
    except Exception:  # noqa: BLE001
        return 0


# ── l'usage : on compte, on ne nomme pas ────────────────────────────────────

def _note_journal(notes, nom, exc):
    """Une table absente n'est pas une table illisible : la première dit que
    rien n'a jamais été journalisé ici, la seconde qu'il faut réparer."""
    if _table_absente(exc):
        notes.append(f"{nom} absent")
    else:
        notes.append(f"{nom} illisible ({type(exc).__name__})")


def _note_git(notes, texte):
    """La revue de code a déjà lu le même journal : son absence se dit une fois."""
    if not any(n.startswith(SANS_HISTORIQUE) for n in notes):
        notes.append(texte)


def _est_doctrine(chemin):
    parts = chemin.strip().strip('"').split("/")
    return (len(parts) >= 2 and parts[0] == "docs" and parts[-1].endswith(".md")
            and (len(parts) == 2 or parts[1] not in DOCS_HORS_DOCTRINE))


def _doctrine_usage(root, month, notes, git=True):
    """`git log` du mois, restreint à la doctrine locale : combien de
    modifications l'ont touchée, sur combien de fichiers. Meilleur effort,
    comme la revue de code : pas de git → None, jamais un faux zéro."""
    sec = {"commits": None, "files": None}
    if not git:
        return sec
    lo, hi = month_bounds(month)
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "-c", "core.quotePath=false", "log",
             f"--since={lo}", f"--until={hi}", "--relative", "--name-only",
             "--format=%x00%h", "--", "docs"],
            capture_output=True, text=True, timeout=20, check=False)
    except Exception as e:  # noqa: BLE001
        _note_git(notes, f"{SANS_HISTORIQUE} ({type(e).__name__})")
        return sec
    if out.returncode != 0:
        _note_git(notes, SANS_HISTORIQUE)
        return sec
    commits, fichiers = 0, set()
    for bloc in out.stdout.split("\x00")[1:]:
        touches = {l.strip().strip('"') for l in bloc.splitlines()[1:] if _est_doctrine(l)}
        if touches:
            commits += 1
            fichiers |= touches
    sec["commits"], sec["files"] = commits, len(fichiers)
    return sec


def _agents_usage(sec, conn_factory, lo, hi, meta_db, dialect, notes):
    """`mcp_log` sur le mois : les appels par outil, les identités
    distinctes. Rend les identifiants des COMPTES qui ont appelé (pour
    `people`), un ensemble vide si le journal n'existe pas, None s'il est
    illisible — ces identifiants ne quittent pas ce module."""
    t, ph = _table("mcp_log", meta_db, dialect), _ph(dialect)
    fenetre = f"called_at >= {ph} AND called_at < {ph}"
    try:
        par_outil = _exec(conn_factory, f"SELECT tool, COUNT(*) AS n FROM {t} "
                          f"WHERE {fenetre} GROUP BY tool", (lo, hi), fetch="all")
        ident = _exec(conn_factory, f"SELECT COUNT(DISTINCT who) AS n FROM {t} "
                      f"WHERE {fenetre}", (lo, hi), fetch="one")
        refs = _exec(conn_factory, f"SELECT DISTINCT token_ref FROM {t} "
                     f"WHERE {fenetre} AND token_ref LIKE {ph}", (lo, hi, "compte:%"),
                     fetch="all")
    except Exception as e:  # noqa: BLE001
        _note_journal(notes, "journal des appels d'agents", e)
        return set() if _table_absente(e) else None
    n = {str(r.get("tool")): _count(r.get("n")) for r in par_outil}
    sec.update(calls=sum(n.values()), identities=_count((ident or {}).get("n")),
               doctrine_reads=sum(n.get(o, 0) for o in OUTILS_DOCTRINE),
               sql_queries=sum(n.get(o, 0) for o in OUTILS_REQUETES))
    return {str(r.get("token_ref"))[len("compte:"):] for r in refs}


def _dashboard_usage(sec, conn_factory, lo, hi, meta_db, dialect, notes):
    """`kpi_view`, porte `web` : les consultations de cartes du mois et le
    nombre de cartes distinctes. Un compteur agrégé, sans identité ; les
    agents se comptent dans `mcp_log`, pas deux fois."""
    t, ph = _table("kpi_view", meta_db, dialect), _ph(dialect)
    try:
        row = _exec(conn_factory, f"SELECT SUM(n) AS vues, COUNT(DISTINCT kpi_key) AS cartes "
                    f"FROM {t} WHERE porte = {ph} AND jour >= {ph} AND jour < {ph}",
                    ("web", lo[:10], hi[:10]), fetch="one") or {}
    except Exception as e:  # noqa: BLE001
        _note_journal(notes, "journal des consultations", e)
        return
    sec.update(views=_count(row.get("vues")), kpis=_count(row.get("cartes")))


def _people_usage(sec, conn_factory, lo, hi, comptes_agents, meta_db, dialect, notes):
    """Les comptes ouverts à la date du rapport (créés avant la fin du
    mois), et combien d'ENTRE EUX ont servi dans le mois, sur le web
    (`acces_log`) ou par un agent (`mcp_log`) : « X des Y » est vrai tel
    quel. Pas de table `comptes` : les comptes ne sont pas activés, ce
    n'est pas une panne (le cycle raisonne de même pour la purge).

    Un compte EN ATTENTE — créé sans mot de passe, son lien d'activation
    pas encore suivi — n'est pas ouvert : personne n'y entre. Sa marque est
    celle du moteur des comptes (`MDP_EN_ATTENTE`), lue chez lui à l'appel
    (un rapport qui tourne sans lui compte comme avant)."""
    ph = _ph(dialect)
    sql = (f"SELECT id FROM {_table('comptes', meta_db, dialect)} "
           f"WHERE actif = 1 AND cree_le < {ph}")
    params = (hi,)
    attente = getattr(_voisin("comptes_core"), "MDP_EN_ATTENTE", None)
    if attente:
        sql += f" AND mdp <> {ph}"
        params += (attente,)
    try:
        rows = _exec(conn_factory, sql, params, fetch="all")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            sec["enabled"] = False
        else:
            notes.append(f"comptes illisibles ({type(e).__name__})")
        return
    ouverts = {str(r.get("id")) for r in rows}
    sec.update(enabled=True, accounts=len(ouverts))
    if comptes_agents is None:
        return        # le journal des agents est illisible : le compte serait faux
    try:
        rows = _exec(conn_factory,
                     f"SELECT DISTINCT compte_id FROM {_table('acces_log', meta_db, dialect)} "
                     f"WHERE ts >= {ph} AND ts < {ph} AND compte_id IS NOT NULL",
                     (lo, hi), fetch="all")
    except Exception as e:  # noqa: BLE001
        _note_journal(notes, "journal des accès", e)
        return
    actifs = {str(r.get("compte_id")) for r in rows} | comptes_agents
    sec["active"] = len(actifs & ouverts)


def _vivante_usage(sec, conn_factory, lo, hi, meta_db, dialect, notes):
    """`doctrine_versions` sur le mois : les versions de la doctrine vivante
    écrites (`cree_le` dans [lo, hi)) et les comptes distincts qui les ont
    signées — deux nombres ; la table porte l'e-mail de chaque auteur, il
    n'en sort rien d'autre. Le moteur compte (`doctrine_core.usage_versions`)
    et s'importe ICI, à l'appel : un rapport qui tourne sans lui le dit, il
    ne tombe pas. Table absente : rien n'a jamais été écrit en base — une
    note, jamais un zéro."""
    nom = "registre de la doctrine vivante"
    compter = getattr(_voisin("doctrine_core"), "usage_versions", None)
    if compter is None:
        notes.append("doctrine vivante non lue (une partie du core manque)")
        return
    try:
        lu = compter(conn_factory, lo, hi, meta_db=meta_db, dialect=dialect)
    except Exception as e:  # noqa: BLE001
        _note_journal(notes, nom, e)
        return
    if lu is None:
        notes.append(f"{nom} absent")
        return
    sec.update(versions=_count(lu.get("versions")), auteurs=_count(lu.get("auteurs")))


def _kpi_sql_usage(sec, conn_factory, lo, hi, meta_db, dialect, notes):
    """`kpi_sql` sur le mois : les versions de KPI en SQL proposées (écrites
    par le cockpit comme par un agent — `kpi_sql_proposer`), les KPI
    distincts qu'elles portent (leurs clés) et les retraits
    (`kpi_sql_retirer`, ou le cockpit) — trois nombres ; le registre porte
    l'auteur de chaque version, il n'en sort rien d'autre. Compté dans le
    registre, pas dans le journal des agents : un appel refusé n'a rien
    proposé. Le moteur compte (`kpi_sql_core.usage` : une table absente,
    aucun KPI en SQL jamais écrit, se compte zéro — c'est exact) et
    s'importe ICI, à l'appel : un rapport qui tourne sans lui le dit."""
    compter = getattr(_voisin("kpi_sql_core"), "usage", None)
    if compter is None:
        notes.append("KPI en SQL non lus (une partie du core manque)")
        return
    try:
        lu = compter(conn_factory, lo, hi, meta_db=meta_db, dialect=dialect) or {}
    except Exception as e:  # noqa: BLE001
        _note_journal(notes, "registre des KPI en SQL", e)
        return
    sec.update(proposes=_count(lu.get("proposes")), kpis=_count(lu.get("kpis")),
               retires=_count(lu.get("retires")))


def _tableaux_usage(sec, root, conn_factory, lo, hi, meta_db, dialect, notes, now=None):
    """`tableaux` sur le mois : les tableaux COMPOSÉS (créés dans le mois,
    supprimés compris) et ceux RENDUS OFFICIELS dans le mois — « Mon
    espace » à part (on y épingle, on ne le compose pas) —, et les officiels
    vivants SUSPENDUS au moment du rapport, `now` (ils n'engagent plus :
    leur propriétaire n'en a plus le droit, un dernier rejeu périmé, une
    carte qui n'est plus confirmée — `tableaux_core.officiels_suspendus`, sur
    la calibration de `root`) : trois nombres ; la table porte le titre et le
    propriétaire de chacun, il n'en sort rien d'autre. Le moteur compte
    (`tableaux_core.usage` : une table absente, aucun tableau jamais
    composé, se compte zéro — c'est exact) et s'importe ICI, à l'appel : un
    rapport qui tourne sans lui le dit. Une vérification qui ne se lit pas
    (les mandats, le journal du rejeu) laisse `suspendus` à None, avec une
    note : le rapport ne compte pas comme suspendu ce qu'il n'a pas pu
    vérifier."""
    moteur = _voisin("tableaux_core")
    compter = getattr(moteur, "usage", None)
    if compter is None:
        notes.append("tableaux non lus (une partie du core manque)")
        return
    try:
        lu = compter(conn_factory, lo, hi, meta_db=meta_db, dialect=dialect) or {}
    except Exception as e:  # noqa: BLE001
        _note_journal(notes, "registre des tableaux", e)
        return
    sec.update(composes=_count(lu.get("composes")), officiels=_count(lu.get("officiels")))
    try:
        sec["suspendus"] = _count(moteur.officiels_suspendus(conn_factory, root, meta_db=meta_db,
                                                             dialect=dialect, now=now))
    except Exception as e:  # noqa: BLE001
        notes.append(f"vérification des officiels illisible ({type(e).__name__})")


def _usage_section(root, conn_factory, month, meta_db, dialect, notes, git=True, now=None):
    """L'usage du mois, en COMPTEURS : les comptes qui ont servi, les
    consultations du tableau de bord, les appels des agents (dont les
    requêtes ad hoc sur l'entrepôt : `read_sql` et l'essai d'un KPI en SQL),
    les modifications de la doctrine locale (le dépôt), les versions de la
    doctrine vivante (la base), celles des KPI en SQL, proposées (et les
    KPI qu'elles portent) ou retirées, et les tableaux composés, rendus
    officiels, ou officiels suspendus. Cinq des tables lues sont
    nominatives (`acces_log`, `mcp_log`, `doctrine_versions`, `kpi_sql`,
    `tableaux`) : il n'en sort qu'un nombre. L'usage ne change pas le
    verdict (`level`) : un mois calme n'est pas une alerte."""
    sec = {"people": {"enabled": None, "accounts": None, "active": None},
           "dashboard": {"views": None, "kpis": None},
           "agents": {"calls": None, "identities": None, "doctrine_reads": None,
                      "sql_queries": None},
           "doctrine": dict(_doctrine_usage(root, month, notes, git=git),
                            versions=None, auteurs=None),
           "tableaux": {"composes": None, "officiels": None, "suspendus": None},
           "kpi_sql": {"proposes": None, "kpis": None, "retires": None}}
    if conn_factory is None:
        notes.append("usage non lu (pas de base du cockpit)")
        return sec
    lo, hi = month_bounds(month)
    comptes_agents = _agents_usage(sec["agents"], conn_factory, lo, hi, meta_db, dialect, notes)
    _dashboard_usage(sec["dashboard"], conn_factory, lo, hi, meta_db, dialect, notes)
    _people_usage(sec["people"], conn_factory, lo, hi, comptes_agents, meta_db, dialect, notes)
    _vivante_usage(sec["doctrine"], conn_factory, lo, hi, meta_db, dialect, notes)
    _kpi_sql_usage(sec["kpi_sql"], conn_factory, lo, hi, meta_db, dialect, notes)
    _tableaux_usage(sec["tableaux"], root, conn_factory, lo, hi, meta_db, dialect, notes, now)
    return sec


# ── le rapport ──────────────────────────────────────────────────────────────

def build(root=".", conn_factory=None, month=None, meta_db=None, dialect="mysql",
          git=True, now=None):
    """Le rapport pour `month` (défaut : le mois écoulé) :

        {"month", "instance", "generated_at",
         "core": {"version", "latest", "licence_status", "licence_expires" (la fin
                  de la période payée)},
         "sync": {"cycles_total", "cycles_ok", "critical_failures", "alerts", "level"},
         "calibration": {"kpis", "ok", "drift", "error", "last_replay", "level",
                         "drifts": [{"key", "message"}]},
         "gate": {"commits"}, "traps_families": n,
         "usage": {"people": {"enabled", "accounts", "active"},
                   "dashboard": {"views", "kpis"},
                   "agents": {"calls", "identities", "doctrine_reads", "sql_queries"},
                   "doctrine": {"commits", "files", "versions", "auteurs"},
                   "tableaux": {"composes", "officiels", "suspendus"},
                   "kpi_sql": {"proposes", "kpis", "retires"}},
         "notes": [...]}

    `notes` : ce qui n'a PAS pu être lu — le rapport le dit au DAF plutôt
    que d'afficher un zéro rassurant. Un compteur d'usage non lu vaut None,
    jamais 0. `sql_queries` : les requêtes ad hoc des agents sur l'entrepôt
    (`read_sql` et l'essai d'un KPI en SQL, `OUTILS_REQUETES`). `doctrine` :
    `commits`/`files` comptent la doctrine locale dans git,
    `versions`/`auteurs` la doctrine vivante en base (versions écrites dans
    le mois, comptes distincts qui les signent). `kpi_sql` : les versions de
    KPI en SQL proposées dans le mois, les KPI distincts qu'elles portent
    (`kpis`, leurs clés) et les retraits. `tableaux` : les tableaux composés
    dans le mois (supprimés compris, « Mon espace » à part), ceux rendus
    officiels dans le mois, et les officiels vivants suspendus au moment du
    rapport (`suspendus`). Ne lève que sur un `month` mal formé.
    """
    root = Path(root)
    month = month or previous_month()
    month_bounds(month)
    now = now or datetime.now(timezone.utc)
    marker = _read_json(root / MARKER_FILE)
    statut, fin, abonnement = _licence(root, marker, conn_factory, meta_db, dialect)
    notes = []
    return {
        "month": month,
        "instance": _instance_id(marker),
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        # `abonnement` n'y est que sous une clé d'abonnement : le rapport de
        # toute autre instance garde exactement sa forme.
        "core": dict({"version": marker.get("core_version"),
                      "latest": (marker.get("core_latest") or {}).get("version"),
                      "licence_status": statut, "licence_expires": fin},
                     **({"abonnement": abonnement} if abonnement else {})),
        "sync": _sync_section(conn_factory, month, meta_db, dialect, notes),
        "calibration": _calibration_section(conn_factory, month, meta_db, dialect, notes),
        "gate": _gate_section(root, month, notes, git=git),
        "traps_families": _traps_families(root),
        "usage": _usage_section(root, conn_factory, month, meta_db, dialect, notes, git=git,
                                now=now),
        "notes": notes,
    }


def level(report):
    """État des contrôles enregistrés : synchro et calibration. La licence
    ne change pas ce verdict : elle dit si le core sert, pas si les
    chiffres qu'il a servis étaient justes."""
    try:
        if (report.get("sync") or {}).get("level") == "alert":
            return "alert"
        if (report.get("calibration") or {}).get("level") == "alert":
            return "alert"
    except Exception:  # noqa: BLE001 — rapport difforme : on ne le déclare pas sain
        return "alert"
    return "ok"


def _count(v, none_ok=False):
    if v is None and none_ok:
        return None
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def summary(report):
    """Ce qui monte au control plane : statuts, compteurs, dates, versions,
    identifiants — et RIEN d'autre. Ni valeur de KPI, ni clé de KPI, ni
    note libre, ni nom de table. Testé récursivement. L'usage n'y entre
    pas : le compter chez le mainteneur serait une décision, pas un
    détail de forme."""
    core = report.get("core") or {}
    sync = report.get("sync") or {}
    cal = report.get("calibration") or {}
    gate = report.get("gate") or {}
    return {
        "month": report.get("month"),
        "instance": report.get("instance"),
        "generated_at": report.get("generated_at"),
        "level": level(report),
        "core": {"version": core.get("version"), "latest": core.get("latest"),
                 "licence_status": core.get("licence_status"),
                 "licence_expires": core.get("licence_expires")},
        "sync": {"cycles_total": _count(sync.get("cycles_total")),
                 "cycles_ok": _count(sync.get("cycles_ok")),
                 "critical_failures": _count(sync.get("critical_failures")),
                 "alerts": _count(sync.get("alerts")), "level": sync.get("level")},
        "calibration": {"kpis": _count(cal.get("kpis")), "ok": _count(cal.get("ok")),
                        "drift": _count(cal.get("drift")), "error": _count(cal.get("error")),
                        "last_replay": cal.get("last_replay"), "level": cal.get("level")},
        "gate": {"commits": _count(gate.get("commits"), none_ok=True)},
        "traps_families": _count(report.get("traps_families")),
    }


# ── le rendu, pour un DAF ───────────────────────────────────────────────────

_LICENCE_FR = {
    "ok": "valide", "expiring": "à renouveler (mois de grâce)", "expired": "expirée",
    "lapsed": "échue", "revoked": "révoquée", "unknown": "aucune clé valable"}
# Les mots d'un rapport rangé par un core antérieur à `LICENCE_D_USAGE`.
_LICENCE_FR_AVANT = {
    "ok": "valide", "expiring": "valide, arrive à échéance",
    "expired": "expirée (période de grâce)", "lapsed": "échue", "revoked": "révoquée",
    "unknown": "non renseignée"}
# Les statuts sous lesquels le core ne sert plus (`sync.licence.BLOQUANTS`,
# et `lapsed`, qu'un marqueur peut encore porter).
_LICENCE_SUSPENDUE = ("expired", "lapsed", "revoked", "unknown")
SECTIONS = ("Vos chiffres ce mois-ci", "Ce qui a été surveillé", "L'usage ce mois-ci",
            "Version et garantie")


# Ce que le rapport dit quand git ne répond pas : une note, une seule fois.
SANS_HISTORIQUE = "historique des fichiers de l'installation non disponible"


def _plural(n, un, des):
    return f"{n} {un if n in (0, 1) else des}"


def _core_version(value):
    match = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.(\d+))?(?:[-+][0-9A-Za-z.+-]{1,40})?",
                         str(value or "").strip())
    if not match:
        return None
    try:
        return tuple(int(part or 0) for part in match.groups())
    except ValueError:
        return None


def _normalise(report):
    """Un rapport complet quoi qu'on rende : les clés manquantes prennent
    leur valeur « inconnue » (un rapport relu d'une version antérieure se
    rend quand même)."""
    r = dict(report or {})
    r.setdefault("month", "0000-00")
    r.setdefault("instance", "instance")
    r.setdefault("generated_at", "")
    r["core"] = {"version": None, "latest": None, "licence_status": "unknown",
                 "licence_expires": None, **(r.get("core") or {})}
    r["sync"] = {"cycles_total": 0, "cycles_ok": 0, "critical_failures": 0, "alerts": 0,
                 "level": "ok", **(r.get("sync") or {})}
    r["calibration"] = {"kpis": 0, "ok": 0, "drift": 0, "error": 0, "last_replay": None,
                        "level": "ok", "drifts": [], **(r.get("calibration") or {})}
    r["gate"] = {"commits": None, **(r.get("gate") or {})}
    r.setdefault("traps_families", 0)
    # Un rapport sans `usage` (rangé par un core qui ne le comptait pas)
    # n'a pas cette section : elle ne se rend pas, plutôt que d'afficher
    # « non lu » sur ce qu'on ne lisait pas. Même règle pour
    # `versions`/`auteurs` de la doctrine et pour `kpi_sql` : une clé
    # absente ne prend pas de défaut (voir `_usage_lines`).
    u = r.get("usage")
    if isinstance(u, dict):
        d = lambda v: v if isinstance(v, dict) else {}  # noqa: E731
        r["usage"] = {
            "people": {"enabled": None, "accounts": None, "active": None,
                       **d(u.get("people"))},
            "dashboard": {"views": None, "kpis": None, **d(u.get("dashboard"))},
            "agents": {"calls": None, "identities": None, "doctrine_reads": None,
                       "sql_queries": None, **d(u.get("agents"))},
            "doctrine": {"commits": None, "files": None, **d(u.get("doctrine"))},
        }
        if "kpi_sql" in u:
            r["usage"]["kpi_sql"] = {"proposes": None, "kpis": None, "retires": None,
                                     **d(u.get("kpi_sql"))}
        # Même règle pour `tableaux` : pas de clé, pas de défaut — ni pour
        # `suspendus` dans une section qui ne le porterait pas.
        if "tableaux" in u:
            r["usage"]["tableaux"] = {"composes": None, "officiels": None,
                                      **d(u.get("tableaux"))}
    else:
        r["usage"] = None
    r.setdefault("notes", [])
    return r


def _usage_lines(u):
    """La section « L'usage ce mois-ci ». Un compteur non lu se dit « non
    lu » (la raison est dans « Ce qui n'a pas pu être vérifié »), jamais 0."""
    pe, da, ag, do = u["people"], u["dashboard"], u["agents"], u["doctrine"]
    p = []
    if pe["enabled"] is False:
        p.append("Personnes : ce cockpit n'a pas de comptes ; l'usage par personne n'est pas "
                 "mesuré.")
    elif pe["accounts"] is None:
        p.append("Personnes : non lu.")
    elif not pe["accounts"]:
        p.append("Personnes : aucun compte ouvert.")
    else:
        ouverts = _plural(pe["accounts"], "compte ouvert", "comptes ouverts")
        if pe["active"] is None:
            p.append(f"Personnes : {ouverts} ; leur usage n'a pas pu être compté.")
        else:
            dont = ("aucun utilisé" if not pe["active"] else
                    _plural(pe["active"], "utilisé", "utilisés"))
            p.append(f"Personnes : {ouverts}, dont {dont} ce mois-ci, sur le tableau "
                     "de bord ou par un agent.")
    if da["views"] is None:
        p.append("Tableau de bord : non lu.")
    elif not da["views"]:
        p.append("Tableau de bord : aucune consultation.")
    else:
        p.append(f"Tableau de bord : {_plural(da['views'], 'consultation', 'consultations')}, "
                 f"portant sur {_plural(da['kpis'], 'indicateur', 'indicateurs')}.")
    if ag["calls"] is None:
        p.append("Claude et autres agents : non lu.")
    elif not ag["calls"]:
        p.append("Claude et autres agents : aucun appel.")
    else:
        p.append(f"Claude et autres agents : {_plural(ag['calls'], 'appel', 'appels')} par "
                 f"{_plural(ag['identities'], 'compte', 'comptes différents')}, "
                 f"dont {_plural(ag['doctrine_reads'], 'lecture', 'lectures')} de vos règles "
                 f"et {_plural(ag['sql_queries'], 'requête', 'requêtes')} sur vos données.")
    docs = "Règles et notes écrites dans les fichiers de l'installation"
    if do["commits"] is None:
        p.append(f"{docs} : historique non disponible.")
    elif not do["commits"]:
        p.append(f"{docs} : aucune modification ce mois-ci.")
    else:
        p.append(f"{docs} : {_plural(do['commits'], 'modification', 'modifications')}, "
                 f"sur {_plural(do['files'], 'fichier', 'fichiers')}.")
    # Un rapport qui ne comptait pas la doctrine vivante (sans `versions`) :
    # rien ne se rend, plutôt que « non lue » sur ce qu'on ne lisait pas.
    if "versions" in do:
        if do["versions"] is None:
            p.append("Doctrine vivante : non lue.")
        elif not do["versions"]:
            p.append("Doctrine vivante : aucune version écrite ce mois-ci.")
        else:
            p.append(f"Doctrine vivante : "
                     f"{_plural(do['versions'], 'version écrite', 'versions écrites')} par "
                     f"{_plural(_count(do.get('auteurs')), 'personne', 'personnes')}.")
    # Les KPI en SQL : les versions proposées, les KPI qu'elles portent, les
    # retraits — à part des agents ; un rapport sans cette clé n'en disait
    # rien, rien ne se rend.
    ks = u.get("kpi_sql")
    if isinstance(ks, dict):
        if any(ks.get(c) is None for c in ("proposes", "kpis", "retires")):
            p.append("KPI en SQL : non lus.")
        else:
            n, retires = _count(ks["proposes"]), _count(ks["retires"])
            p.append("KPI en SQL : aucun proposé ni retiré ce mois-ci." if not n and not retires
                     else f"KPI en SQL : {_plural(n, 'version', 'versions')} "
                     f"({_count(ks['kpis'])} KPI) {'proposée' if n in (0, 1) else 'proposées'}, "
                     f"{_plural(retires, 'retirée', 'retirées')} ce mois-ci.")
    # Les tableaux : composés et rendus officiels — un rapport sans cette clé
    # n'en disait rien, rien ne se rend. Les officiels suspendus au
    # moment du rapport ne se disent que s'il y en a — ou qu'ils n'ont pas pu
    # se compter (la raison est dans les notes), jamais comme un zéro ; la
    # ligne dit que c'est un état À CE MOMENT, pas un compte du mois.
    tb = u.get("tableaux")
    if isinstance(tb, dict):
        if tb.get("composes") is None or tb.get("officiels") is None:
            p.append("Tableaux : non lus.")
        else:
            n, officiels = _count(tb["composes"]), _count(tb["officiels"])
            ligne = ("Tableaux : aucun composé ni rendu officiel ce mois-ci" if not n
                     and not officiels else f"Tableaux : {_plural(n, 'composé', 'composés')}, "
                     f"{_plural(officiels, 'rendu officiel', 'rendus officiels')} ce mois-ci")
            if "suspendus" in tb:
                suspendus = _count(tb["suspendus"], none_ok=True)
                if suspendus is None:
                    ligne += " ; les officiels suspendus n'ont pas pu être comptés"
                elif suspendus:
                    ligne += (" ; " + _plural(suspendus, "officiel suspendu", "officiels suspendus")
                              + " au moment du rapport")
            p.append(ligne + ".")
    p.append("Ces nombres montrent que l'outil est utilisé et que les règles évoluent. Ils ne "
             "prouvent ni que ces règles sont justes, ni qu'elles sont bien appliquées.")
    return p


def _lines(report):
    """Le texte du rapport, section par section — (titre, paragraphes). Un
    paragraphe qui est une liste se rend en puces."""
    report = _normalise(report)
    core, sync, cal, gate = report["core"], report["sync"], report["calibration"], report["gate"]
    lv = level(report)
    out = []

    p = []
    if cal["kpis"]:
        un = cal["kpis"] == 1
        combien = _plural(cal["kpis"], "indicateur a été recalculé",
                          "indicateurs ont été recalculés")
        p.append(f"{combien} sur une période passée, puis comparé{'' if un else 's'} à "
                 f"{'son' if un else 'leur'} chiffre de référence (dernier contrôle le "
                 f"{periode_core.date_dite(cal['last_replay'])}).")
        p.append(f"Résultat : {_plural(cal['ok'], 'conforme', 'conformes')}, "
                 f"{_plural(cal['drift'], 'en écart', 'en écart')}, "
                 f"{_plural(cal['error'], 'non vérifié', 'non vérifiés')}.")
        if cal["drift"]:
            p.append("Un écart veut dire que le chiffre affiché aujourd'hui n'est plus celui qui "
                     "avait été vérifié. L'erreur se cherche d'abord dans la requête.")
            if cal.get("drifts"):
                p.append([f"{d.get('key')} — {d.get('message')}" for d in cal["drifts"]])
        if cal["error"]:
            p.append("Un indicateur non vérifié n'est ni confirmé ni contredit : son calcul n'a "
                     "pas abouti (une source injoignable, un réglage manquant).")
        if cal["level"] == "ok":
            p.append("Les chiffres recalculés tombent juste, à la tolérance fixée près. Ce "
                     "contrôle porte sur ces chiffres seulement, pas sur tous les autres ni sur "
                     "toutes les règles métier.")
    else:
        p.append("Aucun contrôle des chiffres de référence n'a été enregistré ce mois-ci : vos "
                 "chiffres n'ont pas été vérifiés à nouveau. Ils ne sont pas faux pour autant, "
                 "mais rien ne prouve qu'ils sont justes. À régler avec la personne qui maintient "
                 "l'installation.")
    out.append((SECTIONS[0], p))

    p = []
    if sync["cycles_total"]:
        echecs = sync["critical_failures"]
        p.append(f"Synchronisation des données : {sync['cycles_total']} fois ce mois-ci, dont "
                 f"{sync['cycles_ok']} sans erreur. "
                 + ("Aucune étape essentielle n'a échoué." if not echecs else
                    f"{'Une' if echecs == 1 else echecs} fois, une étape essentielle a échoué."))
        if sync["alerts"]:
            p.append(f"{_plural(sync['alerts'], 'alerte a été déclenchée', 'alertes ont été déclenchées')} "
                     "(plusieurs échecs de suite : pendant ce temps, vos chiffres n'étaient plus "
                     "mis à jour).")
        else:
            p.append("Aucune alerte : la synchronisation n'a jamais échoué %d fois de suite."
                     % SEUIL_ECHECS)
    else:
        p.append("Synchronisation des données : aucune enregistrée ce mois-ci.")
    if gate["commits"] is None:
        p.append("Fichiers de l'installation : historique non disponible.")
    else:
        p.append("Fichiers de l'installation : "
                 f"{_plural(gate['commits'], 'modification', 'modifications')}, "
                 "chacune contrôlée automatiquement.")
    p.append("Pièges de données déjà connus : "
             f"{_plural(report['traps_families'], 'famille', 'familles')} (la liste commune à "
             "toutes les entreprises, mise à jour avec Naolytics). Ce nombre ne dit pas si elles "
             "ont servi, ni ce que l'installation a appris de votre métier.")
    out.append((SECTIONS[1], p))

    if report["usage"] is not None:
        out.append((SECTIONS[2], _usage_lines(report["usage"])))

    p = []
    v, latest = core["version"] or "inconnue", core["latest"]
    installed_version, latest_version = _core_version(core["version"]), _core_version(latest)
    comparable = installed_version is not None and latest_version is not None
    if comparable and latest_version > installed_version:
        p.append(f"Version de Naolytics installée : {v} — version disponible : {latest}.")
    else:
        p.append(f"Version de Naolytics installée : {v}{' (à jour)' if comparable else ''}.")
    p += _licence_lines(core, installed_version)
    p.append("Ce rapport porte sur les contrôles et les compteurs enregistrés ce mois-ci. Il ne "
             "vérifie pas toutes vos données, et ne prouve pas que tout votre métier a été "
             "compris.")
    out.append((SECTIONS[3], p))

    if report.get("notes"):
        out.append(("Ce qui n'a pas pu être vérifié", [list(report["notes"])]))
    return lv, out


def _dernier_jour(fin):
    """Le dernier jour servi d'une période payée jusqu'au jour `fin`
    (AAAA-MM-JJ) : `fin + GRACE_JOURS`, tel qu'on le lit. None si `fin` ne
    se lit pas."""
    try:
        return periode_core.date_dite(
            date.fromisoformat(str(fin)[:10]) + timedelta(days=GRACE_JOURS))
    except (TypeError, ValueError):
        return None


def _abonnement_dit(abonnement):
    """Où en est l'abonnement, tel que le rapport l'a relevé
    (`core["abonnement"]` : `{"etat", "essai_fin"}`), en quelques mots — ou
    None sans abonnement : pendant un essai, aucune période n'est payée, et
    le rapport ne le dit pas. Rien, ici, n'annonce un arrêt."""
    if not isinstance(abonnement, dict):
        return None
    etat, fin = abonnement.get("etat"), periode_core.date_dite(abonnement.get("essai_fin"))
    if etat == "essai":
        return f"essai gratuit jusqu'au {fin}" if fin else "essai gratuit"
    if etat == "a_souscrire":
        return f"essai gratuit terminé le {fin} ; l'abonnement reste à souscrire pour continuer"
    if etat == "actif":
        return "abonnement en cours"
    return None


def _licence_lines(core, version):
    """Les phrases de la licence, un DROIT D'USAGE : à renouveler, elle dit le
    dernier jour servi ; suspendue, ce qui s'arrête (le cockpit, l'accès de
    Claude, les calculs) et ce qui reste au client (ses données). Un
    rapport rangé par un core antérieur à `LICENCE_D_USAGE` se relit dans
    ses propres mots (`_LICENCE_FR_AVANT`) : l'écrire autrement
    réécrirait ce mois-là."""
    st = core["licence_status"] or "unknown"
    fin = periode_core.date_dite(core["licence_expires"])
    if version is not None and version < LICENCE_D_USAGE:
        lic = _LICENCE_FR_AVANT.get(st, st) + (f", échéance le {fin}" if fin else "")
        p = [f"Licence (garantie de méthode) : {lic}."]
        if st in ("expired", "lapsed", "revoked"):
            p.append("La garantie de méthode était suspendue. Avant la version 0.50.0, la licence "
                     "limitait le support et les mises à jour, pas l'usage : le cockpit a continué "
                     "de fonctionner. Cela ne veut pas dire que vos chiffres étaient faux.")
        return p
    abonnement = _abonnement_dit(core.get("abonnement")) if st in ("ok", "expiring") else None
    if abonnement and st == "ok" and core["abonnement"].get("etat") == "a_souscrire":
        lic = abonnement                       # l'essai terminé : plus « valide »
    elif abonnement:
        lic = _LICENCE_FR.get(st, st) + ", " + abonnement
    else:
        lic = _LICENCE_FR.get(st, st) + (f", période payée jusqu'au {fin}" if fin else "")
    p = [f"Licence d'utilisation : {lic}."]
    if st == "expiring":
        dernier = _dernier_jour(core["licence_expires"])
        p.append(("La clé de licence n'a pas été renouvelée" if abonnement
                  else "La période payée est terminée")
                 + " : sans nouvelle clé de licence, le cockpit, "
                 "l'accès de Claude et les calculs s'arrêtent après le "
                 f"{dernier or 'mois de grâce'}. Vos données restent les vôtres.")
    elif st in _LICENCE_SUSPENDUE:
        p.append("La licence d'utilisation est SUSPENDUE : le cockpit, l'accès de Claude et les "
                 "calculs, ce rapport compris, sont arrêtés jusqu'à ce qu'une nouvelle clé de "
                 "licence soit enregistrée. Vos données, vos fichiers et vos règles restent les "
                 "vôtres, lisibles et exportables. Cela ne veut pas dire que vos chiffres sont "
                 "faux.")
    return p


def _title(report):
    return (f"Rapport de conformité — {report.get('instance') or 'instance'} — "
            f"{month_label(report.get('month') or '')}")


def render_markdown(report):
    """Une page Markdown, en français, sans jargon : ce que la carte
    « Conformité » du dashboard affiche."""
    lv, sections = _lines(report)
    jour = periode_core.date_dite(str(report.get("generated_at") or "")[:10])
    md = [f"# {_title(report)}", "",
          f"**Contrôles du mois : {'à surveiller' if lv == 'alert' else 'aucune alerte signalée'}.** "
          f"Rapport généré le {jour}, chez vous, avec vos chiffres.", ""]
    for titre, paras in sections:
        md += [f"## {titre}", ""]
        for p in paras:
            if isinstance(p, list):
                md += [f"- {item}" for item in p]
                md.append("")
            else:
                md += [p, ""]
    return "\n".join(md).rstrip() + "\n"


# ── rangement et lecture ────────────────────────────────────────────────────

def save_report(conn_factory, report, meta_db=None, dialect="mysql", log=None):
    """Range le rapport du mois dans `conformite_reports` — remplacement pur
    (une ligne par mois). Vrai si la ligne est écrite. Ne lève JAMAIS, mais
    un refus se DIT dans `log` : un fail-open ne doit pas devenir un
    fail-silent."""
    if conn_factory is None or not isinstance(report, dict):
        return False
    month = report.get("month") or previous_month()
    t, ph = _table("conformite_reports", meta_db, dialect), _ph(dialect)
    valeurs = (month, report.get("instance"), report.get("generated_at"), level(report),
               json.dumps(report, ensure_ascii=False), _now_str())
    try:
        ensure_schema(conn_factory, meta_db, dialect)
        colonnes = ("month", "instance", "generated_at", "level", "report", "updated_at")
        noms = ", ".join(("`%s`" % c) if dialect != "sqlite" else c for c in colonnes)
        verbe = "INSERT OR REPLACE INTO" if dialect == "sqlite" else "REPLACE INTO"
        _exec(conn_factory, "%s %s (%s) VALUES (%s)" % (verbe, t, noms, ", ".join([ph] * 6)),
              valeurs)
        return True
    except Exception as e:  # noqa: BLE001
        if log:
            log(f"  conformité : rapport {month} non enregistré en base "
                f"({type(e).__name__}: {e})")
        return False


def load_report(conn_factory, month=None, meta_db=None, dialect="mysql", log=None):
    """Le rapport d'un mois, relu depuis `conformite_reports` — ou None
    (table absente, mois inconnu, base muette). `log` n'est appelé que
    quand la LIGNE EXISTE et ne se lit pas : ce cas-là n'est pas « aucun
    rapport pour ce mois »."""
    if conn_factory is None:
        return None
    month = month or previous_month()
    t, ph = _table("conformite_reports", meta_db, dialect), _ph(dialect)
    try:
        row = _exec(conn_factory, f"SELECT report FROM {t} WHERE month = {ph}",
                    (month,), fetch="one")
    except Exception:  # noqa: BLE001
        return None
    if row is None:
        return None
    brut = row.get("report")
    if not brut:
        if log:
            log(f"  conformité : rapport {month} illisible en base (colonne `report` vide)")
        return None
    try:
        data = json.loads(brut)
    except Exception:  # noqa: BLE001
        if log:
            log(f"  conformité : rapport {month} illisible en base (JSON difforme)")
        return None
    if not isinstance(data, dict):
        if log:
            log(f"  conformité : rapport {month} illisible en base (pas un objet JSON)")
        return None
    return data


def list_reports(conn_factory, limite=24, meta_db=None, dialect="mysql", log=None):
    """Les mois rangés, du plus récent au plus ancien :
    `([{month, generated_at, level}], lisible)`. Le COUPLE, parce qu'une
    liste vide veut dire deux choses opposées — « aucun rapport encore »
    (table jamais créée) et « la base a REFUSÉ de répondre » — et le DAF
    ne doit pas lire « aucun rapport » sur une base en panne."""
    if conn_factory is None:
        return [], False
    try:
        limite = 24 if limite is None else max(1, min(int(limite), 240))
    except (TypeError, ValueError):
        limite = 24
    t = _table("conformite_reports", meta_db, dialect)
    try:
        rows = _exec(conn_factory,
                     f"SELECT month, generated_at, level FROM {t} "
                     f"ORDER BY month DESC LIMIT {limite}", fetch="all")
    except Exception as e:  # noqa: BLE001
        absente = _table_absente(e)
        if log and not absente:
            log(f"  conformité : liste des rapports non lue ({type(e).__name__}: {e})")
        return [], absente
    return [{"month": r.get("month"), "generated_at": r.get("generated_at"),
             "level": r.get("level")} for r in rows], True


# ── ce qui monte ────────────────────────────────────────────────────────────

def push_summary(report, root=".", log=None, cfg=None):
    """Fait monter au control plane le résumé SANS VALEURS du rapport :
    `POST /v1/conformite` `{"month", "summary"}`. Rend la réponse ou None.
    Le corps ne porte pas d'`instance_id` : le jeton `Bearer` dit à qui
    appartient la ligne. Ne lève jamais."""
    log = log or (lambda m: print(m, file=sys.stderr))
    mod = _voisin("telemetry_core")
    if mod is None or not hasattr(mod, "post_json"):
        log("  conformité : moteur de télémétrie absent, résumé non poussé")
        return None
    try:
        payload = {"month": report.get("month"), "summary": summary(report)}
        return mod.post_json(CONFORMITE_PATH, payload, cfg if cfg is not None else mod.transport(root),
                             log=log, label="conformité")
    except Exception as e:  # noqa: BLE001
        log(f"  conformité : envoi du résumé impossible ({type(e).__name__}: {e})")
        return None


_voisin = db_core.voisin


def _licence_core():
    """Le juge de la licence, chargé à l'appel de la CLI seulement : ce moteur
    se lit aussi seul (la télémétrie, le cockpit), sans lui. Absent : une
    erreur, jamais un feu vert."""
    from . import licence_core
    return licence_core


def produire(root, conn_factory=None, month=None, meta_db=None, dialect="mysql",
             git=True, log=None, push=True):
    """Le geste du 1er du mois (`core.cycle`) : construire, ranger en base,
    faire monter le résumé. Rend `(rapport, rangé, réponse)`. Ne lève que
    sur un mois mal formé."""
    report = build(root, conn_factory=conn_factory, month=month, meta_db=meta_db,
                   dialect=dialect, git=git)
    range_ok = save_report(conn_factory, report, meta_db, dialect, log=log)
    pushed = push_summary(report, root=root, log=log) if push else None
    return report, range_ok, pushed


# ── CLI ─────────────────────────────────────────────────────────────────────

def main(argv=None):
    """La fabrique de connexion vient de `.doctrine.json`."""
    p = cli_core.Analyseur(prog="core.conformite_core", description=USAGE,
                           epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")
    b = sub.add_parser("build", help="construire le rapport du mois, l'enregistrer, envoyer le "
                                     "résumé")
    b.add_argument("--month", default=None, help="AAAA-MM (défaut : le mois écoulé)")
    b.add_argument("--root", default=None)
    b.add_argument("--no-git", action="store_true", help="ne pas lire le journal git")
    b.add_argument("--no-push", action="store_true", help="ne pas envoyer le résumé")
    b.add_argument("--json", action="store_true", help="afficher le rapport en JSON")
    args = p.parse_args(argv)
    if args.cmd != "build":
        p.print_help()
        return 0
    log = lambda m: print(m, file=sys.stderr)  # noqa: E731
    try:
        root = Path(args.root or db_core.racine()).resolve()
        if not root.is_dir():
            raise FileNotFoundError(f"racine introuvable : {root}")
        with db_core.dans_la_racine(root):
            conn_factory = db_core.conn_factory(root)
            dialect = db_core.dialecte(conn_factory) if conn_factory else "mysql"
            # Le rapport est un calcul du core : sous une licence suspendue,
            # rien ne se construit, ne se range ni ne monte.
            refus = _licence_core().exiger(root, conn_factory, None,
                                           dialect if conn_factory else None)
            if refus:
                print(f"conformité : {refus}", file=sys.stderr)
                return 1
            report, range_ok, pushed = produire(root, conn_factory, month=args.month,
                                                dialect=dialect, git=not args.no_git,
                                                log=log, push=not args.no_push)
        if args.json:
            print(json.dumps({"report": report, "saved": range_ok, "pushed": pushed},
                             ensure_ascii=False, indent=2))
        else:
            print(f"conformité {report['month']} ({report['instance']}) : contrôles "
                  f"{'à surveiller' if level(report) == 'alert' else 'sans alerte signalée'}"
                  + (" — enregistré en base" if range_ok else " — NON enregistré en base")
                  + ("" if args.no_push else
                     (" — résumé transmis" if pushed else " — résumé non transmis")))
        return 0
    except Exception as e:  # noqa: BLE001
        print(f"conformité : erreur interne — {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
