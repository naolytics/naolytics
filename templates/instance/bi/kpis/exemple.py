"""Une question d'exemple — GÉNÉRIQUE, à remplacer.

« Comment évolue l'activité, mois après mois ? », sur la table de
démonstration `activite(jour, nombre)` que construit `demo/construire.py`.
Ce module montre la forme d'un module KPI du cockpit, rien de plus :

- `KPIS` : chaque carte, `{"key", "title", "type", "compute",
  "description"}` — `compute(ctx)` reçoit le contexte (`bi.db.get_ctx`) et
  rend la charge que le front affiche (`scalar` : `value`, `unit`,
  `delta_pct`, `good_direction`, `subtitle` ; `bar`/`line` : `labels`,
  `series`) ou `{"error": "…"}` quand il n'y a pas de quoi répondre ;
- `SOURCES` : ce que le module LIT (`schema.table`) — c'est ce qui borne
  qui voit la carte, sous un compte (les comptes sont toujours la porte) ;
- `PLACEMENT` : où les cartes s'affichent, `(onglet, sous-onglet, section,
  [clés], rang)` ;
- `EXPLICATION` : le sens de chaque chiffre (« Comment on le calcule », dans
  son panneau).

LA PÉRIODE. Chaque carte suit le sélecteur de période du cockpit
(`core/periode_core.py`, docs/method/methode.md § 9), par l'un de deux
mécanismes :

- `activite_mois` est PÉRIODIQUE (`@P.periodique`) : son calcul lit ses
  bornes (`P.bornes(ctx)`, mois AAAA-MM inclus) et se refait pour chaque
  raccourci du sélecteur. Sans bornes, il rend sa valeur CANONIQUE — le
  dernier mois plein, comparé au mois d'avant —, celle de l'historique et
  des calibrations : rendre une carte périodique ne change pas ce chiffre ;
- `activite_serie` est MENSUELLE (`"periode": "mensuel"`) : sa charge porte
  TOUS ses mois (`"periode": True`, `mois` aligné sur `labels`), et le
  navigateur la découpe — rien ne se recalcule.

Les règles : un FLUX se somme sur les mois de la période (ici, l'activité) ;
un RATIO se calcule sur les sommes, jamais en moyenne de ratios ; un SOLDE
se lit à la fin (`@P.periodique(solde=True)`) ; une LISTE se borne aux
jours de la période (`P.jours`) ; la pastille compare à la période
PRÉCÉDENTE de même longueur (`P.precedente`, `P.evolution`) ; un mois sans
réel n'entre pas — la carte le dit (`P.reels`, `P.portee`, `P.sans_reel`),
ou prend une prévision marquée dans `prevus` —, mais un mois que la source a
entamé (ouverte en cours de mois) a du réel, et il entre dans la valeur ; la
pastille ne se montre que si la période précédente est entièrement couverte
par des mois PLEINS de données (`P.comparable`) — contre une année à moitié
remplie, la hausse affichée serait fausse. Une carte lourde ne
précalcule pas ses raccourcis (`raccourcis=False`), une lecture de tous les
mois se fait une fois pour toutes les périodes (`P.memo`).

Le SQL est celui de l'entrepôt (MySQL) : la démonstration le traduit. Les
bornes sont EXCLUSIVES (`jour < %(fin)s`), les périodes PLEINES (le mois en
cours n'est jamais comparé à un mois clos), un `%` littéral s'écrit `%%`
TOUJOURS — `bi/db.query` formate même une requête sans paramètres —, et un
nombre lu se convertit (`int`, `float`) : MySQL rend un `Decimal` pour une
somme.

Ce que l'agent change : à l'étape 2 de l'installation, ce module et son
onglet sortent du registre (`MODULES`, `TABS`, `PORTES` de
`bi/registry.py`, vides) — il lit la démonstration, et le cockpit naît en
ligne, sur l'entrepôt. Il reste le MODÈLE d'un module : à l'étape 4, chaque
carte du premier tableau — construit dans Claude, converti, puis écrit en
code — devient un module de cette forme, dont les `SOURCES` (et donc
`TABLE`) désignent les vraies tables de l'entrepôt
(`dwh_<domaine>.<table>`). Ce fichier d'exemple peut alors disparaître,
avec son entrée dans `MESURES` de `bi/kpis/__init__.py`, qui l'importe.
Pour une démonstration, construite à part (`demo/README.md`), il se
remplace par les tableaux de la démonstration, onglet par onglet.
"""
from bi.db import query, scalar
from core import periode_core as P

# ADAPTER à l'étape 4 : la table de l'entrepôt qui porte l'activité
# (`dwh_<domaine>.<table>`). Une liste littérale : le harnais la lit.
SOURCES = ("main.activite",)
TABLE = SOURCES[0]

PLACEMENT = [
    ("activite", None, "Le rythme de l'activité", ["activite_mois", "activite_serie"], 10),
]

# Les mois que porte la carte mensuelle : le sélecteur n'en montre jamais
# plus que la charge n'en a — deux ans couvrent « 12 mois », « l'année » et
# leur comparaison.
PROFONDEUR_MOIS = 24


def total(debut, fin):
    """Le total de l'activité de `debut` à `fin` (mois AAAA-MM inclus, pleins)
    — LA définition du flux, que la carte et la calibration partagent."""
    jour_debut, jour_fin = P.jours(debut, fin)
    n = scalar(f"SELECT SUM(nombre) AS n FROM {TABLE} WHERE jour >= %(debut)s AND jour < %(fin)s",
               {"debut": jour_debut, "fin": jour_fin})
    return int(n or 0)


def premiers_mois():
    """(premier mois de données, premier mois PLEIN de données), en
    « AAAA-MM » — (None, None) sans données. Deux notions, deux usages :

    - le premier mois où la source a des données borne ce que la carte LIT
      et SOMME : un mois entamé (une source ouverte le 10) porte de vraies
      données, il entre dans la valeur — l'écarter ferait un total « depuis
      l'ouverture » trop bas, et dirait « aucune activité » d'un mois qui en
      a ;
    - le premier mois PLEIN — celui du premier jour lu s'il tombe le 1er,
      sinon le suivant — dit seulement si la période précédente est couverte
      (`P.comparable`) : contre une précédente qui commence par un mois à
      moitié lu, la pastille serait gonflée — pas de pastille plutôt qu'une
      fausse."""
    j = scalar(f"SELECT MIN(jour) AS j FROM {TABLE}")
    if not j:
        return None, None
    jour = str(j)[:10]
    return jour[:7], (jour[:7] if jour.endswith("-01") else P.plus(jour[:7], 1))


@P.periodique
def activite_mois(ctx):
    debut, fin = P.bornes(ctx)
    pleins = P.reels(ctx, debut, fin)        # les mois PLEINS de la période
    if not pleins:
        return {"error": P.sans_reel(ctx, debut, fin, "les totaux d'activité")}
    # Le premier mois de données et le premier mois PLEIN, lus une fois pour
    # toutes les variantes (`P.memo`). Ce que la carte a LU, ce sont les mois
    # pleins de la période où la source a des données — son premier mois,
    # même entamé, compris : une période qui commence avant elles
    # (« Choisir les mois », « Depuis le début de l'activité ») le dit par
    # `P.portee` (« … mois de la période sans chiffre réel »), au lieu d'annoncer
    # toute la période.
    premier, premier_plein = P.memo(ctx, "premiers_mois", premiers_mois)
    pris = P.reels(ctx, debut, fin, premier) if premier else []
    n = total(pris[0], pris[-1]) if pris else 0
    if not n:
        return {"error": "aucune activité enregistrée sur %s" % P.libelle(debut, fin)}
    # La comparaison, seulement contre une période précédente que des mois
    # PLEINS de données couvrent en entier.
    avant = P.comparable(ctx, pris[0], pris[-1], premier_plein)
    out = {"value": n, "unit": "", "good_direction": "up"}
    if avant:
        out["delta_pct"] = P.evolution(n, total(*avant))
        out["subtitle"] = "%s, comparé à %s" % (P.portee(debut, fin, pris), P.libelle(*avant))
    else:
        out["delta_pct"] = None
        out["subtitle"] = "%s — pas de période précédente complète à comparer" % P.portee(
            debut, fin, pris)
    return out


def activite_serie(ctx):
    fin = ctx["last_full_month"]
    debut = P.plus(fin, -(PROFONDEUR_MOIS - 1))
    jour_debut, jour_fin = P.jours(debut, fin)
    lignes = query(
        f"SELECT DATE_FORMAT(jour, '%%Y-%%m') AS mois, SUM(nombre) AS n FROM {TABLE} "
        "WHERE jour >= %(debut)s AND jour < %(fin)s "
        "GROUP BY DATE_FORMAT(jour, '%%Y-%%m') ORDER BY mois",
        {"debut": jour_debut, "fin": jour_fin})
    if not lignes:
        return {"error": "aucune activité enregistrée sur les %d derniers mois complets"
                         % PROFONDEUR_MOIS}
    mois = [str(r["mois"]) for r in lignes]
    return {
        # Carte MENSUELLE : tous ses mois, alignés sur `labels` — le
        # navigateur montre ceux de la période choisie.
        "periode": True,
        "mois": mois,
        "labels": mois,
        "series": [{"name": "activité", "values": [int(r["n"] or 0) for r in lignes]}],
        "subtitle": "mois complets, jusqu'à %s" % P.libelle_mois(fin),
    }


KPI_ACTIVITE = {
    "key": "activite_mois", "title": "L'activité de la période", "type": "scalar",
    "compute": activite_mois,
    "description": "Le total de l'activité sur les mois complets de la période choisie, comparé "
                   "à la période précédente, de même durée, quand toutes ses données existent. "
                   "Sans période choisie : le dernier mois complet. Le mois en cours n'est jamais "
                   "compté : il ferait croire à une baisse.",
}

KPIS = [
    KPI_ACTIVITE,
    {"key": "activite_serie", "title": "L'activité, mois par mois", "type": "bar",
     "compute": activite_serie, "periode": "mensuel",
     "description": "L'activité de chaque mois complet de la période choisie."},
]

EXPLICATION = {
    "activite_mois": {
        "theorie": "On additionne l'activité des mois complets de la période choisie. La pastille "
                   "compare ce total à celui de la période précédente, de même durée.",
        "interpretation": "L'activité change avec les saisons. Comparez un mois d'été ou de fêtes "
                          "au même mois de l'année précédente, avant d'y voir une tendance.",
    },
    "activite_serie": {
        "theorie": "L'activité de chaque mois complet de la période choisie, sans le mois en "
                   "cours.",
        "interpretation": "Regardez la forme de la courbe plus que le dernier point. Une rupture "
                          "nette vient souvent d'un changement de saisie ou de source : "
                          "vérifiez-le avant d'y voir un changement d'activité.",
    },
}
