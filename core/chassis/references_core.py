"""Les KPI en SQL validés — le châssis (MANAGED par doctrine-core).

Valider un KPI en SQL, c'est dire le chiffre qu'il doit donner sur des mois
finis, et d'où vient ce chiffre : la comptabilité, un logiciel. L'installation
le recalcule chaque jour. Tant qu'il tombe juste, le KPI est VALIDÉ sur ces
mois : il engage, et un tableau officiel peut le porter
(`tableaux_core.verifier`). Les autres mois ne sont pas vérifiés : qui dit
« validé » dit sur lesquels.

- **Qui** : le responsable de la BI (`comptes_core.tient_la_bi`), sur un KPI
  partagé que son profil lit (`kpi_sql_core.visible`).
- **Quoi** : un KPI qui suit la période (`:debut` et `:fin`) et qui donne UN
  chiffre : une valeur, ou le total de sa seule série. Sans période, son
  chiffre change chaque jour ; avec plusieurs séries, il y en a plusieurs. Un
  taux, une moyenne ou un solde ne s'additionnent pas : il faut une valeur.
- **Sur quoi** : des mois finis, et un chiffre qui n'est pas nul : un KPI faux
  donne souvent 0. L'écart permis est celui des calibrations du dépôt, 0,5 %
  (`TOLERANCE`) : aucun réglage.
- **Jusqu'à quand** : tout changement du KPI annule sa validation (`_change`) ;
  y revenir la rend. Son auteur n'est pas forcément responsable de la BI : ce
  qu'il change n'est plus validé.

Le calcul tourne sous le profil de l'AUTEUR du KPI, comme toujours
(`kpi_sql_core.calculer`), jamais sous le badge.

`kpi_references` est en ajout seul : une validation (et ce que le KPI donnait
alors) ou un retrait, signés ; la dernière ligne d'un KPI dit ce qu'il en est.
`kpi_references_etat` garde le dernier contrôle de chaque validation ; tant
qu'il n'y en a pas, la validation en tient lieu.

Le CONTRÔLE (`controler`, une étape de `core.cycle`) recalcule chaque KPI
validé une fois par jour ; celui qui ne tombe plus juste, toutes les
demi-heures au plus ; celui dont une table calculée vient de changer de
requête, au passage suivant. Une base qui ne répond pas ne dit rien du KPI :
son dernier contrôle vieillit, et ne confirme plus rien passé le délai des
calibrations (`calibration_core.peremption`). Essayé sans réponse, un KPI passe
derrière les autres (`tentee_le`) : le même ne les bloque pas à chaque passage.

Ce contrôle n'est PAS le rejeu de `calibration.json` : une dérive y fait
revenir en arrière une mise à jour du core, et un compte du cockpit ne doit
pas pouvoir la bloquer.

Une lecture ne crée jamais une table ; stdlib seulement.
"""
import math
import time
from datetime import datetime, timedelta

from . import (calibration_core, champs_core, comptes_core, db_core, doctrine_core, kpi_sql_core,
               periode_core, tables_calculees_core)

TOLERANCE = calibration_core.TOLERANCE_DEFAULT
ORIGINE_MAX = 190
VALIDATIONS_PAR_JOUR = 50      # par compte : un plafond, pas un verrou
# Un KPI qui ne tombe plus juste se recalcule au plus tôt après ce délai (secondes) : une
# table en cours de chargement donne un autre chiffre, puis le bon.
REPRISE_S = 1800
# Une unité s'écrit en 48 signes au plus ; dans une phrase, elle s'arrête ici : un agent lit
# cette phrase, et l'auteur du KPI y glisserait une consigne.
UNITE_DITE = 16
# Un passage du worker : au plus ce nombre de KPI, et aucun autre ne commence après ce temps.
PAR_PASSAGE, BUDGET_S = 40, 120
PORTES = ("web", "mcp")
# Ce qu'un refus nomme en tête (`server_core.champ_refuse`) : le journal ne garde que lui.
CHAMPS_REFUS = ("cle", "valeur", "debut", "fin", "origine", "porte")

DDL = {
    "mysql": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          `id`        BIGINT       NOT NULL AUTO_INCREMENT,
          `cree_le`   DATETIME     NOT NULL,
          `cle`       VARCHAR(64)  NOT NULL,
          `empreinte` CHAR(64)     NOT NULL,
          `mots`      CHAR(64)     NOT NULL,
          `etat`      VARCHAR(16)  NOT NULL,
          `debut`     CHAR(7)      NOT NULL,
          `fin`       CHAR(7)      NOT NULL,
          `valeur`    DOUBLE       NOT NULL,
          `obtenu`    DOUBLE       NOT NULL,
          `unite`     VARCHAR(96)  NOT NULL,
          `origine`   VARCHAR(190) NOT NULL,
          `auteur_id` INT          NOT NULL,
          `auteur`    VARCHAR(190) NOT NULL,
          `porte`     VARCHAR(16)  NOT NULL,
          PRIMARY KEY (`id`),
          KEY `par_cle` (`cle`, `id`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
    ],
    "sqlite": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          id INTEGER PRIMARY KEY AUTOINCREMENT, cree_le TEXT NOT NULL, cle TEXT NOT NULL,
          empreinte TEXT NOT NULL, mots TEXT NOT NULL, etat TEXT NOT NULL, debut TEXT NOT NULL,
          fin TEXT NOT NULL, valeur REAL NOT NULL, obtenu REAL NOT NULL, unite TEXT NOT NULL,
          origine TEXT NOT NULL, auteur_id INTEGER NOT NULL, auteur TEXT NOT NULL,
          porte TEXT NOT NULL
        )
        """,
    ],
}
DDL_ETAT = {
    "mysql": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          `reference_id` BIGINT      NOT NULL,
          `controle_le`  DATETIME    NOT NULL,
          `tentee_le`    DATETIME    NOT NULL,
          `etat`         VARCHAR(16) NOT NULL,
          `obtenu`       DOUBLE      NULL,
          `depuis`       DATETIME    NOT NULL,
          PRIMARY KEY (`reference_id`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
    ],
    "sqlite": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          reference_id INTEGER PRIMARY KEY, controle_le TEXT NOT NULL, tentee_le TEXT NOT NULL,
          etat TEXT NOT NULL, obtenu REAL NULL, depuis TEXT NOT NULL
        )
        """,
    ],
}
_COLONNES = ("cree_le", "cle", "empreinte", "mots", "etat", "debut", "fin", "valeur", "obtenu",
             "unite", "origine", "auteur_id", "auteur", "porte")
_COLONNES_ETAT = ("reference_id", "controle_le", "tentee_le", "etat", "obtenu", "depuis")
_exec, _ph, _dt = db_core.executer, db_core.ph, doctrine_core._dt


# ── la base ─────────────────────────────────────────────────────────────────

def _t(nom, meta_db=None, dialect="mysql"):
    return db_core.meta_table(nom, dialect=dialect, meta_db=meta_db)


def assurer_schema(conn_factory, meta_db=None, dialect="mysql"):
    """Crée les deux tables si elles manquent : la première validation, jamais
    une lecture."""
    for ordre in DDL[dialect]:
        db_core.creer_table(conn_factory, ordre.format(t=_t("kpi_references", meta_db, dialect)))
    for ordre in DDL_ETAT[dialect]:
        db_core.creer_table(conn_factory, ordre.format(t=_t("kpi_references_etat", meta_db, dialect)))


def _lire(conn_factory, sql, params=()):
    """Une lecture ; une table absente se lit vide."""
    try:
        return _exec(conn_factory, sql, params, fetch="all") or []
    except Exception as e:  # noqa: BLE001
        if db_core.table_absente(e):
            return []
        raise


def _dernieres(conn_factory, meta_db, dialect):
    """{clé : la dernière ligne de chaque KPI}, un retrait compris."""
    t = _t("kpi_references", meta_db, dialect)
    return {r["cle"]: dict(r, id=int(r["id"]), cree_le=_dt(r["cree_le"]),
                           valeur=float(r["valeur"]), obtenu=float(r["obtenu"]))
            for r in _lire(conn_factory, "SELECT r.* FROM %s r JOIN (SELECT MAX(`id`) AS `id` FROM "
                           "%s GROUP BY `cle`) d ON d.`id` = r.`id`" % (t, t))}


def _controles(conn_factory, refs, meta_db, dialect):
    """{clé : le dernier contrôle de sa validation}. Pas encore recontrôlée, la
    validation est son propre contrôle : le KPI donnait le chiffre connu."""
    vus = {int(r["reference_id"]): r for r in _lire(conn_factory, "SELECT * FROM %s"
                                                    % _t("kpi_references_etat", meta_db, dialect))}
    return {c: dict(vus[r["id"]], **{k: _dt(vus[r["id"]][k])
                                     for k in ("controle_le", "tentee_le", "depuis")})
            if r["id"] in vus else
            {"reference_id": r["id"], "controle_le": r["cree_le"], "tentee_le": r["cree_le"],
             "etat": "juste", "obtenu": r["obtenu"], "depuis": r["cree_le"]}
            for c, r in refs.items()}


def _ecrire(conn_factory, ordre, colonnes, ligne, dialect):
    _exec(conn_factory, "%s (%s) VALUES (%s)" % (
        ordre, ", ".join("`%s`" % c for c in colonnes),
        ", ".join([_ph(dialect)] * len(colonnes))), [ligne[c] for c in colonnes])


def _ajouter(conn_factory, ligne, meta_db, dialect):
    _ecrire(conn_factory, "INSERT INTO %s" % _t("kpi_references", meta_db, dialect), _COLONNES,
            ligne, dialect)


def _noter(conn_factory, vu, meta_db, dialect):
    """Range le dernier contrôle d'une validation, à la place du précédent."""
    _ecrire(conn_factory, "REPLACE INTO %s" % _t("kpi_references_etat", meta_db, dialect),
            _COLONNES_ETAT, vu, dialect)


# ── le chiffre d'un KPI ─────────────────────────────────────────────────────

def chiffre(charge):
    """LE chiffre d'une charge (`kpi_sql_core.calculer`) : sa valeur, ou le
    total de sa seule série. None : rien sur cette période."""
    if "value" in charge:
        return charge["value"]
    valeurs = [v for v in charge["series"][0]["values"] if v is not None]
    return math.fsum(valeurs) if valeurs else None


def tombe_juste(attendu, obtenu):
    """L'écart tient-il dans `TOLERANCE` ?"""
    return obtenu is not None and abs(obtenu - attendu) <= TOLERANCE * abs(attendu)


def dit(valeur, unite=None):
    """Un chiffre pour un lecteur français : « 128 400,5 € », et « 0,324 » : un
    taux garde trois chiffres, l'écart permis est plus petit que le centième."""
    texte = ("%.3g" % valeur if 0 < abs(valeur) < 1
             else "{:,.2f}".format(valeur).rstrip("0").rstrip("."))
    texte = texte.replace(",", "\u202f").replace(".", ",")
    if not unite:
        return texte
    return "%s %s" % (texte, unite if len(unite) <= UNITE_DITE else unite[:UNITE_DITE - 1] + "…")


def _donne(obtenu, unite=None, total=False):
    """« donne 126 900 € », « donne 126 900 € au total » pour une courbe ou des
    barres, ou « ne donne rien » : aucune ligne sur ces mois."""
    return ("ne donne rien" if obtenu is None
            else "donne %s%s" % (dit(obtenu, unite), " au total" if total else ""))


def _calculer(defn, ouvrir, debut, fin):
    """Le chiffre du KPI sur ces mois, sous le profil de son auteur. ValueError
    « cle : … » quand il en donne plusieurs."""
    charge = kpi_sql_core.calculer(defn, ouvrir, periode_core.jours(debut, fin))
    if len(charge.get("series") or ("",)) > 1:
        raise ValueError("cle : ce KPI a plusieurs séries, donc plusieurs chiffres — à faire : "
                         "un KPI par série à valider")
    if charge.get("truncated"):
        raise ValueError("cle : ce KPI rend trop de données, son total serait faux — à faire : "
                         "une période plus courte")
    return chiffre(charge)


# ── valider ─────────────────────────────────────────────────────────────────

def validable(defn):
    """Pourquoi ce KPI ne peut pas se valider, ou None : il le peut."""
    if defn.get("portee") != "partage":
        return "cle : ce KPI est privé — à faire : le partager, puis le valider"
    if defn.get("forme") == "table":
        return ("cle : une table ne donne pas un seul chiffre — à faire : un KPI qui donne une "
                "valeur, une série ou des barres")
    if not kpi_sql_core.periodique(defn):
        return ("cle : ce KPI ne suit pas la période, son chiffre change chaque jour — à faire : "
                "réécrire sa requête avec :debut et :fin, puis le valider")
    return None


def _entree(entree, quand):
    """La référence, vérifiée : (valeur, début, fin, origine)."""
    valeur = entree.get("valeur")
    try:
        nombre = (isinstance(valeur, (int, float)) and not isinstance(valeur, bool)
                  and math.isfinite(valeur))
    except OverflowError:       # un entier de plus de trois cents chiffres
        nombre = False
    if not nombre:
        raise ValueError("valeur : un nombre est attendu — à faire : le chiffre connu, dans "
                         "l'unité du KPI")
    if not valeur:
        raise ValueError("valeur : 0 ne prouve rien, un KPI faux peut le donner aussi — à faire : "
                         "des mois où ce chiffre n'est pas nul")
    debut = str(entree.get("debut") or "").strip()
    fin = str(entree.get("fin") or "").strip() or debut
    try:
        periode_core.valider_bornes(debut, fin)
    except ValueError:
        raise ValueError("debut : deux mois AAAA-MM sont attendus, le début avant la fin, %d mois "
                         "au plus ; un seul suffit pour un mois — à faire : la période du chiffre "
                         "connu" % periode_core.MAX_MOIS) from None
    if fin >= quand.strftime("%Y-%m"):
        raise ValueError("fin : ce mois n'est pas fini, son chiffre bougera encore — à faire : des "
                         "mois terminés")
    origine = champs_core._texte(entree.get("origine") or "", "origine", ORIGINE_MAX,
                                 "dire en une ligne d'où vient ce chiffre : la comptabilité, un "
                                 "logiciel")
    if not origine:
        raise ValueError("origine : vide — à faire : dire en une ligne d'où vient ce chiffre ; il "
                         "ne vient pas du KPI")
    return float(valeur), debut, fin, origine


def _a_ce_compte(conn_factory, cle, compte, preuves, meta_db, dialect):
    """La définition que ce compte peut valider : il tient la BI et lit le KPI.
    None : un KPI inconnu, ou qu'il ne lit pas — la même réponse."""
    champs_core._auteur(compte)
    if not comptes_core.tient_la_bi(conn_factory, compte, meta_db, dialect):
        raise champs_core.PasResponsable()
    defn = kpi_sql_core.definition(conn_factory, cle, meta_db=meta_db, dialect=dialect)
    if defn is None:
        return None
    lu = kpi_sql_core.visible(defn, compte, preuves)
    if lu is None:
        raise kpi_sql_core.PreuveImpossible(kpi_sql_core._erreur_de_preuve(preuves, compte, defn))
    return defn if lu else None


def valider(conn_factory, cle, entree, compte, *, porte, preuves, ouvrir, meta_db=None,
            dialect="mysql", now=None):
    """Recalcule le KPI sur les mois du chiffre connu ; si les deux tombent
    juste, range une ligne signée → `{"key", "unite", "total", "debut", "fin",
    "attendu", "obtenu", "origine"}` (`total` : la somme d'une série), ou None :
    ce KPI est inconnu, ou ce compte ne le lit pas.

    `entree` : `{"valeur", "debut", "fin"?, "origine"}`, des mois AAAA-MM.
    S'ils diffèrent, rien ne s'écrit : ValueError, avec les deux chiffres. Tout
    refus nomme son champ (ValueError) ; sans le droit,
    `champs_core.PasResponsable` ; une preuve qui ne se fait pas,
    `kpi_sql_core.PreuveImpossible`. Le KPI ne se calcule qu'une fois le
    chiffre connu donné : rien ici ne le propose à sa place."""
    if porte not in PORTES:
        raise ValueError("porte : inconnue — à faire : une de %s, que l'appelant pose"
                         % ", ".join(PORTES))
    quand = now or datetime.now()
    defn = _a_ce_compte(conn_factory, cle, compte, preuves, meta_db, dialect)
    if defn is None:
        return None
    refus = validable(defn)
    if refus:
        raise ValueError(refus)
    attendu, debut, fin, origine = _entree(entree, quand)
    auteur_id, auteur, _ = champs_core._auteur(compte)
    _plafond(conn_factory, auteur_id, quand, meta_db, dialect)      # avant le calcul
    try:
        obtenu = _calculer(defn, ouvrir, debut, fin)
    except ValueError:
        raise
    except Exception as e:  # noqa: BLE001 — l'entrepôt ; le détail reste sur le serveur
        raise ValueError("cle : ce KPI ne se calcule pas pour l'instant — à faire : ouvrir sa "
                         "carte, qui dit pourquoi, puis recommencer") from e
    res = {"key": kpi_sql_core.PREFIXE + defn["cle"], "unite": defn.get("unite"),
           "total": defn.get("forme") != "valeur", "debut": debut, "fin": fin, "attendu": attendu,
           "obtenu": obtenu, "origine": origine}
    if not tombe_juste(attendu, obtenu):
        raise ValueError("valeur : %s — à faire : chercher l'écart d'abord dans le KPI (une "
                         "exclusion oubliée, un mois incomplet), puis dans le chiffre connu"
                         % ecart_dit(res))
    assurer_schema(conn_factory, meta_db, dialect)
    _ajouter(conn_factory, {
        "cree_le": _dt(quand), "cle": defn["cle"], "empreinte": _empreinte(defn),
        "mots": _mots(defn), "etat": "validee", "debut": debut, "fin": fin,
        "valeur": attendu, "obtenu": obtenu, "unite": defn.get("unite") or "", "origine": origine,
        "auteur_id": auteur_id, "auteur": auteur, "porte": porte}, meta_db, dialect)
    return res


def retirer(conn_factory, cle, compte, *, porte, preuves, meta_db=None, dialect="mysql",
            now=None):
    """Retire la validation d'un KPI : une ligne de plus, signée → `{"key"}`,
    ou None : ce KPI n'est pas validé, ou ce compte ne le lit pas. Les droits
    et leurs refus sont ceux de `valider`."""
    defn = _a_ce_compte(conn_factory, cle, compte, preuves, meta_db, dialect)
    r = _dernieres(conn_factory, meta_db, dialect).get(defn["cle"]) if defn else None
    if r is None or r["etat"] != "validee":
        return None
    auteur_id, auteur, _ = champs_core._auteur(compte)
    _ajouter(conn_factory, dict(r, cree_le=_dt(now or datetime.now()), etat="retiree",
                                auteur_id=auteur_id, auteur=auteur, porte=porte), meta_db, dialect)
    return {"key": kpi_sql_core.PREFIXE + defn["cle"]}


def _empreinte(defn):
    """Celle de son calcul, ENTIÈRE, comme `_mots` : une validation ne vaut que pour le calcul
    exact qui a été validé."""
    return kpi_sql_core.empreinte(defn.get("requete"), defn.get("forme"), signes=64)


def _mots(defn):
    return kpi_sql_core.empreinte(defn.get("titre"), defn.get("description"), signes=64)


def _plafond(conn_factory, auteur_id, quand, meta_db, dialect):
    ph, debut = _ph(dialect), quand.replace(hour=0, minute=0, second=0, microsecond=0)
    rows = _lire(conn_factory, "SELECT `id` FROM %s WHERE `etat`='validee' AND `auteur_id`=%s AND "
                 "`cree_le`>=%s AND `cree_le`<%s"
                 % (_t("kpi_references", meta_db, dialect), ph, ph, ph),
                 (auteur_id, _dt(debut), _dt(debut + timedelta(days=1))))
    if len(rows) >= VALIDATIONS_PAR_JOUR:
        raise ValueError("cle : %d validations aujourd'hui, c'est le plafond — à faire : reprendre "
                         "demain" % VALIDATIONS_PAR_JOUR)


# ── ce qui est validé ───────────────────────────────────────────────────────

def _change(reference, defn):
    """Ce qui a changé dans le KPI depuis cette validation, pour le dire ; None :
    rien, elle vaut encore."""
    if reference["empreinte"] != _empreinte(defn):
        return "son calcul a changé"
    if reference["mots"] != _mots(defn):
        return "son titre ou sa description a changé"
    if reference["unite"] != (defn.get("unite") or ""):
        return "son unité a changé"
    return None if defn.get("portee") == "partage" else "il n'est plus partagé"


def validations(conn_factory, defns, *, root=None, meta_db=None, dialect="mysql", now=None):
    """{clé : sa validation} parmi ces définitions COURANTES, celles que le
    lecteur lit → `{"etat", "raison", "debut", "fin", "periode", "total",
    "attendu", "obtenu", "unite", "origine", "par", "le", "controle_le",
    "depuis"}`.

    `etat` : `valide` ; `derive` (il ne tombe plus juste) ; `erreur` (il ne se
    calcule plus) ; `perime` (son dernier contrôle est trop vieux) ; `change`
    (il n'est plus celui qu'on a validé : `raison` dit en quoi, `_change`).
    `valide` seul engage. `depuis` : le premier contrôle de l'état `derive` ou
    `erreur`. `unite` : celle du chiffre connu. `total` : la somme d'une courbe
    ou de barres, dont le détail n'est pas vérifié.

    Sous une AUTRE requête, `debut`, `fin`, `periode`, `total`, `attendu`,
    `obtenu`, `unite` et `origine` valent None : qui lit la nouvelle ne lisait
    peut-être pas les tables de l'ancienne."""
    defns = list(defns)
    refs = _dernieres(conn_factory, meta_db, dialect) if defns else {}
    if not refs:
        return {}
    vus, out = _controles(conn_factory, refs, meta_db, dialect), {}
    jours = calibration_core.rejeu_valable_jours(root if root is not None else db_core.racine())
    for d in defns:
        r = refs.get(d["cle"])
        if r is None or r["etat"] != "validee":
            continue
        vu, raison = vus[d["cle"]], _change(r, d)
        if raison:
            etat = "change"
        elif calibration_core.peremption(vu["controle_le"], jours, now):
            etat = "perime"
        else:
            etat = "valide" if vu["etat"] == "juste" else vu["etat"]
        connu = {"debut": r["debut"], "fin": r["fin"],
                 "periode": periode_core.libelle(r["debut"], r["fin"]),
                 "total": d.get("forme") != "valeur", "attendu": r["valeur"],
                 "obtenu": vu["obtenu"], "unite": r["unite"] or None, "origine": r["origine"]}
        out[d["cle"]] = dict(
            connu if r["empreinte"] == _empreinte(d) else dict.fromkeys(connu),
            etat=etat, raison=raison, par=doctrine_core.libelle_auteur(r), le=r["cree_le"],
            controle_le=vu["controle_le"],
            depuis=vu["depuis"] if etat in ("derive", "erreur") else None)
    return out


def _toutes(conn_factory, root, meta_db, dialect, now):
    """`validations` de tous les KPI en SQL. Une base qui ne répond pas lève."""
    return validations(conn_factory, kpi_sql_core.courants(
        conn_factory, meta_db=meta_db, dialect=dialect, au_mieux=False),
        root=root, meta_db=meta_db, dialect=dialect, now=now)


def a_surveiller(conn_factory, *, root=None, meta_db=None, dialect="mysql", now=None):
    """Combien de KPI validés ne donnent plus leur chiffre connu : un nombre, sans
    un nom."""
    return sum(1 for v in _toutes(conn_factory, root, meta_db, dialect, now).values()
               if v["etat"] in ("derive", "erreur"))


def confirmes(conn_factory, *, root=None, meta_db=None, dialect="mysql", now=None):
    """Ce qu'un tableau officiel peut porter → `({clé servie : la date de son
    dernier contrôle}, {clés qui ne tombent plus juste})`. Une base qui ne
    répond pas lève : qui s'en sert pour affirmer ferme dessus."""
    vues, p = _toutes(conn_factory, root, meta_db, dialect, now), kpi_sql_core.PREFIXE
    return ({p + c: v["controle_le"] for c, v in vues.items() if v["etat"] == "valide"},
            frozenset(p + c for c, v in vues.items() if v["etat"] == "derive"))


# ── le contrôle du jour ─────────────────────────────────────────────────────

class _Muet(Exception):
    """La connexion d'un profil ne s'ouvre pas : rien ne se juge sous lui."""


def _du(vu, defn, publiees, quand):
    """Ce KPI est-il à recalculer ? Une table calculée qu'il lit a changé depuis ;
    juste, il l'est une fois par jour ; en faute ou resté sans réponse, une fois
    par `REPRISE_S`."""
    if any(publiees.get(s, "") >= vu["tentee_le"] for s in defn["sources"]):
        return True
    if vu["etat"] == "juste" and vu["tentee_le"] == vu["controle_le"]:
        return vu["controle_le"][:10] != quand.strftime("%Y-%m-%d")
    return vu["tentee_le"] <= _dt(quand - timedelta(seconds=REPRISE_S))


def controler(conn_factory, ouvrir, *, meta_db=None, dialect="mysql", now=None, log=None,
              horloge=time.monotonic):
    """Recalcule les KPI validés qui sont dus, le plus ancien essai d'abord →
    `{"valides", "justes", "derivent", "en_erreur", "muets", "restent"}` :
    `valides`, tous ; `muets`, ceux qu'une base muette n'a pas laissé juger. Un
    profil dont la connexion ne s'ouvre pas ne s'essaie qu'une fois : les KPI des
    autres profils passent."""
    quand = now or datetime.now()
    le = _dt(quand)
    bilan = dict.fromkeys(("valides", "justes", "derivent", "en_erreur", "muets", "restent"), 0)
    refs = {c: r for c, r in _dernieres(conn_factory, meta_db, dialect).items()
            if r["etat"] == "validee"}
    if not refs:
        return bilan
    vus = _controles(conn_factory, refs, meta_db, dialect)
    publiees = {"%s.%s" % (v["base"].lower(), v["table"].lower()): v["cree_le"] for v in
                tables_calculees_core.en_vigueur(conn_factory, meta_db, dialect).values()}
    dus = []
    for d in kpi_sql_core.courants(conn_factory, meta_db=meta_db, dialect=dialect, au_mieux=False):
        r = refs.get(d["cle"])
        if r is None or _change(r, d):
            continue
        bilan["valides"] += 1
        vu = vus[d["cle"]]
        if _du(vu, d, publiees, quand):
            dus.append((vu["tentee_le"], d["cle"], r, d, vu))
    depart, profils_muets, essayes = horloge(), set(), 0

    def ouvrir_ou_taire(profil):
        try:
            return ouvrir(profil)
        except Exception as e:  # noqa: BLE001 — la cause au journal, le KPI n'est pas jugé
            raise _Muet() from e

    for _, cle, r, d, vu in sorted(dus, key=lambda x: x[:2]):
        if d["profil"] in profils_muets:
            bilan["muets"] += 1
            continue
        if essayes >= PAR_PASSAGE or horloge() - depart > BUDGET_S:
            bilan["restent"] += 1
            continue
        essayes += 1
        try:
            obtenu = _calculer(d, ouvrir_ou_taire, r["debut"], r["fin"])
            etat = "juste" if tombe_juste(r["valeur"], obtenu) else "derive"
        except Exception as e:  # noqa: BLE001 — jugée ici, une par une
            if not (isinstance(e, ValueError) or kpi_sql_core._verdict(e) is False
                    or kpi_sql_core._delai_depasse(e)):
                if isinstance(e, _Muet):
                    profils_muets.add(d["profil"])
                bilan["muets"] += 1
                if log:
                    log("KPI validé sql_%s : pas de réponse (%s), pas jugé"
                        % (cle, type(e.__cause__ or e).__name__))
                _noter(conn_factory, dict(vu, tentee_le=le), meta_db, dialect)
                continue
            obtenu, etat = None, "erreur"
        _noter(conn_factory, dict(vu, controle_le=le, tentee_le=le, etat=etat, obtenu=obtenu,
                                  depuis=vu["depuis"] if vu["etat"] == etat else le),
               meta_db, dialect)
        bilan[{"juste": "justes", "derive": "derivent", "erreur": "en_erreur"}[etat]] += 1
        if etat != "juste" and log:
            log("KPI validé sql_%s : %s" % (cle, "ne tombe plus juste" if etat == "derive"
                                            else "ne se calcule plus"))
    return bilan


def bilan_dit(bilan):
    """Le compte rendu d'un passage, en une ligne : des nombres, aucun nom."""
    if not bilan["valides"]:
        return "aucun"
    faits = bilan["justes"] + bilan["derivent"] + bilan["en_erreur"]
    morceaux = ["%d recalculé%s sur %d" % (faits, "s" if faits > 1 else "", bilan["valides"])]
    for cle, texte in (("derivent", "%d ne tombe%s plus juste"),
                       ("en_erreur", "%d ne se calcule%s plus"),
                       ("muets", "%d sans réponse"), ("restent", "%d au passage suivant")):
        if bilan[cle]:
            morceaux.append(texte % ((bilan[cle], "nt" if bilan[cle] > 1 else "")
                                     if texte.count("%") == 2 else bilan[cle]))
    return ", ".join(morceaux)


# ── les mots ────────────────────────────────────────────────────────────────

def ecart_dit(res):
    """« sur mars 2026, ce KPI donne 126 900 € et le chiffre connu est
    128 400 € (1,2 % d'écart, 0,5 % au plus) »."""
    texte = "sur %s, ce KPI %s et le chiffre connu est %s" % (
        periode_core.libelle(res["debut"], res["fin"]),
        _donne(res["obtenu"], res.get("unite"), res.get("total")),
        dit(res["attendu"], res.get("unite")))
    if res["obtenu"] is None:
        return texte
    ecart = abs(res["obtenu"] - res["attendu"]) / abs(res["attendu"]) * 100
    return "%s (%s %% d'écart, %s %% au plus)" % (
        texte, dit(math.ceil(ecart * 10) / 10), dit(TOLERANCE * 100))


def _reserve(total):
    """Ce qu'une validation ne dit pas."""
    return ("Ni les autres mois ni le détail ne sont vérifiés" if total
            else "Les autres mois ne sont pas vérifiés")


def texte_valide(res):
    """Ce que l'outil rend à l'agent une fois le KPI validé."""
    u = res.get("unite")
    return "\n".join(
        ["Validé : %s %s sur %s. Le chiffre connu est %s, d'après :"
         % (res["key"], _donne(res["obtenu"], u, res.get("total")),
            periode_core.libelle(res["debut"], res["fin"]), dit(res["attendu"], u))]
        + doctrine_core.en_donnee(res["origine"], "    ").split("\n")
        + ["%s. L'installation le recalcule chaque jour, et dit s'il ne tombe plus juste. Un "
           "tableau officiel peut maintenant le montrer ; c'est au cockpit que son propriétaire "
           "rend un tableau officiel. Tout changement du KPI annulerait cette validation."
           % _reserve(res.get("total"))])


def validation_dite(v):
    """Une validation pour l'agent, en une phrase, l'origine à part (une
    donnée). `v` : une entrée de `validations`."""
    if v["attendu"] is None:
        return "Plus validé : %s depuis sa validation du %s." % (v["raison"], v["le"][:10])
    unite = v["unite"]
    connu = "%s sur %s" % (dit(v["attendu"], unite), v["periode"])
    if v["etat"] == "valide":
        return ("VALIDÉ par %s le %s : %s donne le chiffre connu, %s. Recalculé le %s. %s : "
                "présente-les comme calculés." % (
                    v["par"], v["le"][:10], "son total" if v["total"] else "il", connu,
                    v["controle_le"][:10], _reserve(v["total"])))
    if v["etat"] == "derive":
        return ("NE TOMBE PLUS JUSTE depuis le %s : il %s, et le chiffre connu est %s. Dis-le "
                "avec le chiffre." % (v["depuis"][:10], _donne(v["obtenu"], unite, v["total"]),
                                      connu))
    if v["etat"] == "erreur":
        return ("NE SE CALCULE PLUS depuis le %s sur la période de son chiffre connu, %s."
                % (v["depuis"][:10], connu))
    if v["etat"] == "change":
        return ("Plus validé : %s depuis sa validation du %s (%s)."
                % (v["raison"], v["le"][:10], connu))
    return ("Plus validé : son dernier contrôle date du %s (%s). Dis à l'utilisateur de prévenir "
            "qui maintient l'installation." % (v["controle_le"][:10], connu))
