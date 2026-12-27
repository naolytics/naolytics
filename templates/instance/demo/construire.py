"""La démonstration de {{ENTREPRISE}} — un point de départ GÉNÉRIQUE, à RÉÉCRIRE.

Ce script construit `demo/demo.sqlite`, la base que le cockpit lit en
démonstration (`"demo": true` dans `.doctrine.json`). La démonstration
n'est pas une étape de l'installation, qui se fait en ligne, sur les vraies
données : elle se construit à part, pour montrer le cockpit à qui n'a
encore rien branché. Tel
qu'il est posé par l'amorce, il ne sait rien de l'entreprise : une seule
table, `activite(jour, nombre)`, vingt-cinq mois de valeurs inventées avec
un rythme de semaine, une tendance et deux creux saisonniers — de quoi
faire tourner la question d'exemple (`bi/kpis/exemple.py`), rien de plus.

Pour une démonstration, l'agent le RÉÉCRIT pour l'entreprise, après
l'échange sur son activité : les tables que ses questions demandent,
à son échelle, dans son vocabulaire, avec ses saisons. Les règles
(`demo/README.md`) : tout y est inventé et le reste — aucune donnée réelle
n'entre ici, même « pour que ce soit plus parlant » ; les chiffres sont
plausibles, jamais présentés comme vrais (le cockpit marque chaque carte
« Exemple ») ; la démonstration disparaît quand l'entrepôt existe
(étape 2 de l'installation : `"demo": false`).

Ce que le script garantit, et qu'une réécriture doit garder :

- DÉTERMINISTE : la valeur d'un jour ne dépend que du jour et de la
  graine — reconstruire rend les mêmes chiffres, et un chiffre montré
  hier se retrouve demain ;
- ATOMIQUE et EN PLACE : les tables de démonstration sont remplacées dans
  une seule transaction ; les tables du châssis (historique, notes,
  comptes…) restent, et le cache des KPI est vidé pour que chaque carte se
  recalcule sur les valeurs reconstruites ;
- une clé primaire sur chaque table (l'entrepôt managé l'exigera), des
  dates au format `AAAA-MM-JJ` dans des colonnes déclarées `DATE` ;
- une ligne dans `run_log` (source `demo`) : la date de construction est
  la « synchro » de la démonstration ;
- stdlib seulement : il tourne avec le `python3` du poste.

    python3 demo/construire.py
"""
import random
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
FICHIER = RACINE / "demo" / "demo.sqlite"
# Vingt-cinq mois : « 12 mois » et sa comparaison (les douze d'avant) sont
# pleins, plus le mois en cours, partiel.
MOIS = 25
GRAINE = 2026


def jours(aujourdhui=None):
    """Du premier jour du mois, vingt-quatre mois avant le mois d'hier,
    jusqu'à hier inclus : vingt-cinq mois, le dernier partiel — comme un
    entrepôt synchronisé cette nuit."""
    fin = (aujourdhui or date.today()) - timedelta(days=1)
    m = fin.month - 1 - (MOIS - 1)
    d = date(fin.year + m // 12, m % 12 + 1, 1)
    while d <= fin:
        yield d
        d += timedelta(days=1)


def nombre(jour):
    """L'activité inventée d'un jour : un rythme de semaine, une tendance
    lente, un creux d'été et un creux de fin d'année, un bruit fixé par la
    date."""
    alea = random.Random(GRAINE * 1000003 + jour.toordinal())
    base = 120.0 if jour.weekday() < 5 else 35.0
    mois = (jour.year - 2024) * 12 + jour.month
    tendance = max(0.6, 1.0 + 0.012 * mois)
    saison = 1.0
    if jour.month == 8:
        saison = 0.85
    elif (jour.month == 12 and jour.day >= 20) or (jour.month == 1 and jour.day <= 3):
        saison = 0.55
    return int(round(base * tendance * saison * (1.0 + alea.uniform(-0.12, 0.12))))


def construire(fichier=FICHIER, aujourdhui=None):
    """(Re)construit la base de démonstration. → le nombre de jours écrits."""
    fichier = Path(fichier)
    fichier.parent.mkdir(parents=True, exist_ok=True)
    lignes = [(j.isoformat(), nombre(j)) for j in jours(aujourdhui)]
    debut = datetime.now()
    conn = sqlite3.connect(str(fichier), timeout=30, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("DROP TABLE IF EXISTS activite")
            conn.execute("CREATE TABLE activite ("
                         "jour DATE NOT NULL PRIMARY KEY, "
                         "nombre INTEGER NOT NULL)")
            conn.executemany("INSERT INTO activite (jour, nombre) VALUES (?, ?)", lignes)
            conn.execute("CREATE TABLE IF NOT EXISTS run_log ("
                         "id INTEGER PRIMARY KEY, source TEXT NOT NULL, "
                         "table_name TEXT NOT NULL, mode TEXT NOT NULL, "
                         "started_at DATETIME NOT NULL, ended_at DATETIME NULL, "
                         "rows_read INTEGER NOT NULL DEFAULT 0, "
                         "rows_written INTEGER NOT NULL DEFAULT 0, "
                         "status TEXT NOT NULL, error TEXT NULL)")
            conn.execute("INSERT INTO run_log (source, table_name, mode, started_at, ended_at, "
                         "rows_read, rows_written, status) VALUES ('demo', 'activite', 'full', "
                         "?, ?, 0, ?, 'ok')",
                         (debut.strftime("%Y-%m-%d %H:%M:%S"),
                          datetime.now().strftime("%Y-%m-%d %H:%M:%S"), len(lignes)))
            existe = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' "
                                  "AND name = 'kpi_cache'").fetchone()
            if existe:
                conn.execute("DELETE FROM kpi_cache")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()
    return len(lignes)


def main():
    try:
        n = construire()
    except Exception as e:  # noqa: BLE001 — dit, jamais une trace seule
        print("✗ démonstration non construite (%s: %s) — à faire : corriger "
              "demo/construire.py, puis le relancer" % (type(e).__name__, e), file=sys.stderr)
        return 1
    tous = list(jours())
    print("✓ %s : activite, %d jours (du %s au %s) — chiffres inventés"
          % (FICHIER.relative_to(RACINE), n, tous[0], tous[-1]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
