"""La lecture des chiffres — ce que les KPI de {{ENTREPRISE}} interrogent.

Deux sources, un seul code, choisies par `.doctrine.json` au démarrage :

- en DÉMONSTRATION (`"demo": true`, l'état d'une instance neuve jusqu'à
  l'étape 2 de l'installation, où rien ne se sert encore) : la base
  SQLite de `demo/`, construite par `demo/construire.py` avec des chiffres
  inventés, ouverte en lecture seule. Elle parle le MySQL de l'entrepôt
  (`core/demo_core.py`) : un KPI écrit contre elle tourne tel quel sur
  l'entrepôt, à ses tables près ;
- sinon : l'entrepôt MySQL de l'entreprise, par `BI_DATABASE_URL`, en
  session LECTURE SEULE (`core.db_core.open_conn` : TLS dès que l'URL porte
  `?ssl-mode=REQUIRED`, `transaction_read_only`, durée d'exécution bornée).
  Une connexion par fil, re-pingée à chaque emprunt : une connexion pymysql
  partagée entre deux fils corrompt le protocole et tue le processus sans
  trace.

Ce que l'agent change quand l'entrepôt existe (étape 2 de
l'installation) : `.doctrine.json` (`"demo": false`, `"meta_db"`), le `.env`
(`BI_DATABASE_URL`, que `.venv/bin/python -m core.base_core utilisateur`
écrit sans l'afficher), et ici `DWH_DB` si l'URL ne nomme pas le schéma par
défaut. La source se choisit au démarrage, pas à chaque requête : le
cockpit en ligne la prend à son déploiement.

`get_ctx()` est le contexte que chaque KPI reçoit. Il est PUREMENT
CALENDAIRE — il ne touche aucune base : `/api/meta` l'appelle à chaque
chargement de page, et une version qui interrogeait l'entrepôt rendait la
page entière indisponible quand la base ne répondait pas. Les bornes hautes
sont EXCLUSIVES (`jour < %(mois_plein_fin_excl)s`) : une colonne DATETIME
comparée `<=` à une date perd tout le dernier jour.

Stdlib à l'import : pymysql n'est chargé qu'à la première lecture de
l'entrepôt (le rejeu de calibration tourne aussi sous le Python du poste).
"""
import os
import re
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

from core import db_core, demo_core
from core.sync import config as _config

ROOT = Path(__file__).resolve().parent.parent
# Le `.env` du poste, s'il existe : une variable déjà posée dans
# l'environnement (le conteneur, un export) GAGNE toujours.
_config.charger_env(ROOT)

# ADAPTER à l'étape 3 : le schéma par défaut du lecteur (`dwh_<domaine>`),
# si `BI_DATABASE_URL` n'en nomme pas. None : celui de l'URL.
DWH_DB = None
# ADAPTER : le fuseau où se lisent les dates métier. Le conteneur reste en
# UTC (l'horloge du cluster managé) ; le calendrier se calcule ici.
FUSEAU = "Europe/Paris"

DEMO = demo_core.active(ROOT)
LECTURES = ("select", "with", "show", "describe", "explain")
_local = threading.local()


def get_conn():
    """La connexion de lecture de ce fil : la démonstration (lecture seule),
    ou l'entrepôt sous `BI_DATABASE_URL`."""
    if DEMO:
        return demo_core.connexion(ROOT, lecture_seule=True)
    c = getattr(_local, "conn", None)
    if c is not None:
        try:
            c.ping(reconnect=True)
            return c
        except Exception:  # noqa: BLE001 — connexion morte : on en rouvre une
            _local.conn = None
    url = os.environ.get("BI_DATABASE_URL", "").strip()
    if not url:
        # La ligne vient de `core.secret` (le `cd` vers la racine d'abord, le
        # venv quand il existe), importé ici seulement : stdlib à l'import.
        from core import secret
        raise RuntimeError(
            "BI_DATABASE_URL absent de l'environnement et du .env — à faire, dans le "
            "terminal du client : %s" % secret.commande("BI_DATABASE_URL", root=ROOT))
    c = db_core.open_conn(db_core.parse_any_url(url, forced_db=DWH_DB))
    _local.conn = c
    return c


def query(sql, params=None):
    """Une LECTURE, en lignes-dictionnaires. Refuse ce qui n'est pas une
    lecture : la session est déjà en lecture seule, ceci est la ceinture.
    Paramètres à la manière de pymysql : `%(nom)s` avec un dictionnaire
    (le contexte, typiquement), et `%%` pour un `%` littéral — TOUJOURS,
    avec ou sans paramètres : un `DATE_FORMAT(jour, '%%Y-%%m')`, un
    `LIKE 'a%%'`. Sans paramètres, la requête passe quand même par le
    formatage (des paramètres vides) : la même requête ne s'écrit pas de
    deux façons selon qu'elle en a, et un `%` seul lève au lieu de rendre
    un mois faux."""
    if not re.sub(r"^[\s(]+", "", sql or "").lower().startswith(LECTURES):
        raise ValueError("requête refusée (lecture seule) : %s" % (sql or "")[:80])
    cur = get_conn().cursor()
    try:
        cur.execute(sql, params if params is not None else ())
        return list(cur.fetchall())
    finally:
        cur.close()


def scalar(sql, params=None):
    """La première valeur de la première ligne, ou None."""
    lignes = query(sql, params)
    if not lignes:
        return None
    return next(iter(lignes[0].values()), None)


def base():
    """Le nom de la base lue, pour la ligne de contexte — jamais l'URL (elle
    porte le mot de passe)."""
    if DEMO:
        return "démonstration"
    if DWH_DB:
        return DWH_DB
    url = os.environ.get("BI_DATABASE_URL", "").strip()
    return (db_core.parse_any_url(url).get("database") or "?") if url else "?"


def _aujourdhui():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(FUSEAU)).date()
    except Exception:  # noqa: BLE001 — base de fuseaux absente : l'heure du processus
        return date.today()


def _mois(d, decalage=0):
    """Le premier jour du mois de `d`, décalé de `decalage` mois."""
    m = d.month - 1 + decalage
    return date(d.year + m // 12, m % 12 + 1, 1)


def get_ctx(force=False):
    """Le contexte de chaque KPI — des dates, calculées sans base :

        cutoff               le dernier jour PLEIN (hier)
        cutoff_excl          sa borne exclusive (aujourd'hui) : `jour < %(cutoff_excl)s`
        current_month        le mois du cutoff (AAAA-MM), partiel sauf s'il vient de finir
        current_week         la semaine ISO du cutoff (AAAA-Snn)
        last_full_month      le dernier mois PLEIN (AAAA-MM)
        mois_plein_debut     son premier jour
        mois_plein_fin_excl  le premier jour du mois suivant
        m12_debut            le début des 12 mois pleins qui finissent au
                             dernier mois plein : [m12_debut, mois_plein_fin_excl)
        ytd_debut            le 1er janvier de l'année du cutoff
        db_name, calcule_le  pour la ligne de contexte du cockpit

    `force` est accepté pour le recalcul global et sans effet : il n'y a rien
    à relire."""
    jour = _aujourdhui()
    cutoff = jour - timedelta(days=1)
    fin_excl = _mois(cutoff)
    if cutoff == _mois(cutoff, 1) - timedelta(days=1):
        fin_excl = _mois(cutoff, 1)       # hier était le dernier jour du mois : il est plein
    debut = _mois(fin_excl, -1)
    iso = cutoff.isocalendar()
    return {
        "cutoff": cutoff.isoformat(),
        "cutoff_excl": jour.isoformat(),
        "current_month": "%04d-%02d" % (cutoff.year, cutoff.month),
        "current_week": "%04d-S%02d" % (iso[0], iso[1]),
        "last_full_month": "%04d-%02d" % (debut.year, debut.month),
        "mois_plein_debut": debut.isoformat(),
        "mois_plein_fin_excl": fin_excl.isoformat(),
        "m12_debut": _mois(fin_excl, -12).isoformat(),
        "ytd_debut": date(cutoff.year, 1, 1).isoformat(),
        "db_name": base(),
        "calcule_le": datetime.now().isoformat(timespec="seconds"),
    }
