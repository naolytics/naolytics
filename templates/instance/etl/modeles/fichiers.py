"""MODÈLE — une source qui est un dépôt de FICHIERS (des exports CSV qu'un
outil produit, un fichier tenu à la main par une équipe).

À copier en `etl/sync_<source>.py` (ce dossier n'est pas importé), puis à
adapter : `SOURCE`, `DOSSIER_ENV`, `MOTIF`, `CIBLE`, `TABLE`, `COLONNES`,
`DDL`, `CLE` et `_ligne` (la conversion d'une ligne du fichier). Stdlib
seulement (`csv`).

    python -m etl.sync_<source>

Les règles :

- Le dossier vient de l'environnement (`DOSSIER_ENV`) : sur le poste, un
  dossier HORS du dépôt ; en production, le conteneur n'a pas de disque
  persistant — les fichiers doivent venir d'un stockage que le worker
  atteint (un bucket, un partage), à brancher ici au moment du déploiement.
  Un dossier absent : run `skipped`, visible.
- Le rechargement est COMPLET et atomique : tout est chargé dans
  `<table>__new`, puis `RENAME TABLE` échange les deux tables d'un coup —
  jamais une table vide pendant le chargement.
- Un fichier illisible fait échouer le run (et le dit, avec son nom) : un
  chargement partiel silencieux donnerait des chiffres faux sans erreur.
  Le fichier traité et son nombre de lignes vont au journal.
- Les nombres et les dates se convertissent explicitement (séparateur
  décimal, format de date de l'outil) : une colonne DATE ne reçoit jamais
  une chaîne à interpréter.
"""
import csv
import os
import sys
from pathlib import Path

from core import db_core

from etl import meta
from etl.db_dwh import CHARSET, COLLATION, dwh_conn

SOURCE = "fichiers"                    # ADAPTER
DOSSIER_ENV = "SOURCE_FICHIERS_DIR"    # ADAPTER : <OUTIL>_DOSSIER, déclarée à l'étape 3 (core.secret preparer)
MOTIF = "*.csv"                        # ADAPTER
SEPARATEUR = ";"                       # ADAPTER : l'export de l'outil
CIBLE = "raw_fichiers"                 # ADAPTER : le schéma de réplique
TABLE = "lignes"                       # ADAPTER
CLE = ["fichier", "numero"]            # ADAPTER : la clé primaire de la réplique
COLONNES = ["fichier", "numero", "date", "libelle", "montant"]   # ADAPTER
DDL = ("`fichier` VARCHAR(190) NOT NULL, `numero` INT NOT NULL, `date` DATE NULL, "
       "`libelle` VARCHAR(255) NULL, `montant` DECIMAL(14,2) NULL")   # ADAPTER
LOT = 1000


def _nombre(texte):
    t = (texte or "").strip().replace(" ", "").replace(" ", "").replace(",", ".")
    return float(t) if t else None


def _date(texte):
    """ADAPTER : `JJ/MM/AAAA` → `AAAA-MM-JJ`."""
    t = (texte or "").strip()
    if not t:
        return None
    j, m, a = t.split("/")
    return "%04d-%02d-%02d" % (int(a), int(m), int(j))


def _ligne(fichier, numero, brut):
    """ADAPTER : une ligne du fichier (dict des en-têtes) → une ligne de la réplique."""
    return {"fichier": fichier, "numero": numero, "date": _date(brut.get("Date")),
            "libelle": (brut.get("Libellé") or "").strip()[:255] or None,
            "montant": _nombre(brut.get("Montant"))}


def _inserer(conn, lignes):
    if not lignes:
        return 0
    cols = ", ".join("`%s`" % c for c in COLONNES)
    marque = "(%s)" % ", ".join(["%s"] * len(COLONNES))
    with conn.cursor() as cur:
        cur.execute("INSERT INTO `%s`.`%s__new` (%s) VALUES %s"
                    % (CIBLE, TABLE, cols, ", ".join([marque] * len(lignes))),
                    [l[c] for l in lignes for c in COLONNES])
    return len(lignes)


def run():
    dossier = os.environ.get(DOSSIER_ENV, "").strip()
    meta.ensure_schema()
    rid = meta.start_run(SOURCE, TABLE, "full")
    if not dossier or not Path(dossier).is_dir():
        meta.end_run(rid, "skipped", error="%s absent ou introuvable — source non configurée"
                     % DOSSIER_ENV)
        print("  %s : sauté (%s absent)" % (SOURCE, DOSSIER_ENV))
        return None
    lues = ecrites = 0
    conn = dwh_conn(None)
    try:
        cle = ", ".join("`%s`" % c for c in CLE)
        with conn.cursor() as cur:
            cur.execute("DROP TABLE IF EXISTS `%s`.`%s__new`" % (CIBLE, TABLE))
        for suffixe in ("__new", ""):
            db_core.creer_table(
                lambda: conn, "CREATE TABLE IF NOT EXISTS `%s`.`%s%s` (%s, PRIMARY KEY (%s)) "
                              "ENGINE=InnoDB DEFAULT CHARSET=%s COLLATE=%s"
                              % (CIBLE, TABLE, suffixe, DDL, cle, CHARSET, COLLATION))
        for f in sorted(Path(dossier).glob(MOTIF)):
            try:
                with f.open(encoding="utf-8-sig", newline="") as flux:
                    lot = []
                    for numero, brut in enumerate(csv.DictReader(flux, delimiter=SEPARATEUR), 1):
                        lot.append(_ligne(f.name, numero, brut))
                        if len(lot) >= LOT:
                            ecrites += _inserer(conn, lot)
                            lues += len(lot)
                            lot = []
                    ecrites += _inserer(conn, lot)
                    lues += len(lot)
            except Exception as e:
                raise RuntimeError("%s illisible — %s: %s" % (f.name, type(e).__name__, e)) from None
            print("  %s : %s lu" % (SOURCE, f.name))
        with conn.cursor() as cur:
            cur.execute("DROP TABLE IF EXISTS `%s`.`%s__old`" % (CIBLE, TABLE))
            cur.execute("RENAME TABLE `%s`.`%s` TO `%s`.`%s__old`, `%s`.`%s__new` TO `%s`.`%s`"
                        % (CIBLE, TABLE, CIBLE, TABLE, CIBLE, TABLE, CIBLE, TABLE))
            cur.execute("DROP TABLE `%s`.`%s__old`" % (CIBLE, TABLE))
        meta.save_state(SOURCE, TABLE, strategy="full", last_run_at=meta.utcnow(),
                        last_status="ok", last_error=None, rows_synced=ecrites)
        meta.end_run(rid, "ok", lues, ecrites)
        print("  %s : %d lignes chargées" % (SOURCE, ecrites))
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
