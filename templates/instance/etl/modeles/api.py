"""MODÈLE — une source qui est une API REST (un CRM, un outil de facturation,
un service de paiement…).

À copier en `etl/sync_<source>.py` (ce dossier n'est pas importé), puis à
adapter : `SOURCE`, `JETON_ENV`, `BASE_URL`, `CIBLE`, `TABLE`, `COLONNES`,
et `_lignes` (la forme des réponses de CETTE API). Stdlib seulement
(`urllib`) : aucune dépendance à épingler pour une API simple.

    python -m etl.sync_<source>          # l'incrémental depuis le dernier watermark

Les règles :

- `run()` rend `True` (fait), `None` (sauté : la source n'est pas
  configurée — son secret manque) ou `False` (échec). Un secret ABSENT
  donne un run `skipped`, visible dans `run_log` ; un secret présent mais
  REFUSÉ par l'API est un `error` — il ne se déguise pas en « pas
  configuré ».
- Le watermark vient des DONNÉES (la date de modification que l'API rend),
  jamais de l'horloge du worker ; l'incrémental relit une marge
  (`meta.WATERMARK_LOOKBACK`) et l'écriture est un upsert — relire ne coûte
  que du réseau.
- Les horodatages de l'API avec fuseau deviennent de l'UTC naïf avant
  d'être écrits (`_utc_naif`) : une colonne DATETIME ne garde pas le
  fuseau, et deux conventions dans la même table faussent tout tri.
- Les pages se suivent jusqu'à une page vide ou sans suivant, avec une
  pause sur 429 (limite de débit) et un délai sur chaque appel ; aucune
  redirection n'est suivie avec le jeton (il partirait vers l'hôte de
  destination).
- Le jeton ne s'imprime jamais, ni dans le journal ni dans l'erreur.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from core import db_core

from etl import meta
from etl.db_dwh import CHARSET, COLLATION, dwh_conn

SOURCE = "api"                           # ADAPTER
JETON_ENV = "SOURCE_API_TOKEN"           # ADAPTER : <OUTIL>_TOKEN, déclarée à l'étape 3 (core.secret preparer), remplie par le client dans .env
BASE_URL = "https://api.example.com/v1"  # ADAPTER
CIBLE = "raw_api"                        # ADAPTER : le schéma de réplique
TABLE = "objets"                         # ADAPTER
COLONNES = ["id", "statut", "montant", "cree_le", "modifie_le"]   # ADAPTER
DDL = ("`id` VARCHAR(64) NOT NULL, `statut` VARCHAR(32) NULL, `montant` DECIMAL(14,2) NULL, "
       "`cree_le` DATETIME NULL, `modifie_le` DATETIME NULL")     # ADAPTER
PAR_PAGE = 100
DELAI_S = 30


class _PasDeRedirection(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_OUVREUR = urllib.request.build_opener(_PasDeRedirection())


def _utc_naif(texte):
    """`2026-09-01T10:00:00+02:00` → datetime UTC naïf ; None si vide."""
    if not texte:
        return None
    dt = datetime.fromisoformat(str(texte).replace("Z", "+00:00"))
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _appel(chemin, params, jeton):
    url = "%s/%s?%s" % (BASE_URL.rstrip("/"), chemin.lstrip("/"), urllib.parse.urlencode(params))
    req = urllib.request.Request(url, headers={"Authorization": "Bearer %s" % jeton,
                                               "Accept": "application/json",
                                               "User-Agent": "doctrine-etl"})
    for tentative in range(5):
        try:
            with _OUVREUR.open(req, timeout=DELAI_S) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429 and tentative < 4:
                time.sleep(min(60, int(e.headers.get("Retry-After") or 5 * (tentative + 1))))
                continue
            raise RuntimeError("HTTP %d sur %s" % (e.code, chemin)) from None
    raise RuntimeError("limite de débit dépassée sur %s" % chemin)


def _lignes(reponse):
    """ADAPTER : la réponse d'une page → (lignes {colonne: valeur}, page suivante ?)."""
    objets = reponse.get("data") or []
    lignes = [{"id": str(o["id"]), "statut": o.get("status"), "montant": o.get("amount"),
               "cree_le": _utc_naif(o.get("created_at")),
               "modifie_le": _utc_naif(o.get("updated_at"))} for o in objets]
    return lignes, bool(reponse.get("has_more"))


def _ecrire(conn, lignes):
    if not lignes:
        return 0
    cols = ", ".join("`%s`" % c for c in COLONNES)
    marque = "(%s)" % ", ".join(["%s"] * len(COLONNES))
    maj = ", ".join("`%s`=VALUES(`%s`)" % (c, c) for c in COLONNES)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO `%s`.`%s` (%s) VALUES %s ON DUPLICATE KEY UPDATE %s"
                    % (CIBLE, TABLE, cols, ", ".join([marque] * len(lignes)), maj),
                    [l[c] for l in lignes for c in COLONNES])
    return len(lignes)


def run():
    jeton = os.environ.get(JETON_ENV, "").strip()
    meta.ensure_schema()
    rid = meta.start_run(SOURCE, TABLE, "incremental")
    if not jeton:
        meta.end_run(rid, "skipped", error="%s absent — source non configurée" % JETON_ENV)
        print("  %s : sauté (%s absent)" % (SOURCE, JETON_ENV))
        return None
    lues = ecrites = 0
    conn = dwh_conn(None)
    try:
        db_core.creer_table(
            lambda: conn, "CREATE TABLE IF NOT EXISTS `%s`.`%s` (%s, PRIMARY KEY (`id`)) "
                          "ENGINE=InnoDB DEFAULT CHARSET=%s COLLATE=%s"
                          % (CIBLE, TABLE, DDL, CHARSET, COLLATION))
        depuis = meta.effective_watermark(meta.get_state(SOURCE, TABLE))
        params = {"limit": PAR_PAGE, "page": 1}
        if depuis is not None:
            params["updated_since"] = depuis.strftime("%Y-%m-%dT%H:%M:%SZ")   # ADAPTER
        plus_recent = None
        while True:
            lignes, suite = _lignes(_appel(TABLE, params, jeton))
            lues += len(lignes)
            ecrites += _ecrire(conn, lignes)
            for l in lignes:
                if l.get("modifie_le") and (plus_recent is None or l["modifie_le"] > plus_recent):
                    plus_recent = l["modifie_le"]
            if not lignes or not suite:
                break
            params["page"] += 1
        champs = {"strategy": "incremental", "backfill_done": 1, "last_run_at": meta.utcnow(),
                  "last_status": "ok", "last_error": None}
        if plus_recent is not None:
            champs["watermark"] = plus_recent
        meta.save_state(SOURCE, TABLE, **champs)
        meta.end_run(rid, "ok", lues, ecrites)
        print("  %s : %d lues, %d écrites" % (SOURCE, lues, ecrites))
        return True
    except Exception as e:  # noqa: BLE001
        try:
            meta.end_run(rid, "error", lues, ecrites, "%s: %s" % (type(e).__name__, e))
        except Exception as e2:  # noqa: BLE001 — la vraie erreur passe d'abord
            print("  base méta injoignable pour rapporter l'erreur (%s)" % e2, file=sys.stderr)
        print("  %s : ERREUR %s: %s" % (SOURCE, type(e).__name__, e), file=sys.stderr)
        return False
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    fait = run()
    sys.exit(0 if fait is not False else 1)
