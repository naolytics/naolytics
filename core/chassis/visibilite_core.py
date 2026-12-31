"""La visibilité des KPI par déclaration des sources — le châssis (MANAGED
par doctrine-core).

Le cache des KPI est calculé par UNE connexion (le badge de l'instance) et
servi à tous : c'est au SERVICE que la donnée se borne, pas au calcul. La
règle est celle de la méthode (§ 4) : la base est la seule source de
vérité des droits — un KPI se sert à un lecteur si son PROFIL peut LIRE ce
que le KPI lit. Trois rôles, jamais confondus : le badge calcule, le
profil lit, le compte présente un jeton et désigne un profil.

Deux déclarations, une par côté :

- le module KPI déclare ses SOURCES — ce qu'il interroge :

      SOURCES = ("dwh_ventes", "dwh_clients.commandes", "meta:kpi_view")
      SOURCES = {"ca": ("dwh_ventes",), "masse_sal": ("dwh_rh",)}   # par KPI
      SOURCES = ()     # une AFFIRMATION : ce module ne lit rien de borné

  `schema.table` est la forme recommandée ; `schema` vaut toutes les tables
  du schéma telles que le badge les voit, sauf les tables calculées
  (`tables_calculees_core`) ; `meta:<table>` est une table de
  métadonnées (`db_core.meta_table`). Le registre (`registry_core.charger`)
  pose la déclaration sur chaque KPI (`sources`) ; un KPI peut aussi la
  porter lui-même. Une déclaration difforme est une ERREUR de module, et
  ses KPI ne sont servis à personne.

- le profil est un utilisateur SQL ; ce qu'il peut lire se PROUVE sous sa
  connexion (`db_core.connexion_profil`) : `SELECT 1 FROM s.t LIMIT 0` sur
  chaque table que le badge voit. Pas de lecture de `SHOW GRANTS`, pas de
  table de droits à côté — la base répond elle-même. Un `GRANT` de plus,
  et la carte apparaît (au plus `ttl` secondes après).

Un KPI SANS déclaration n'est pas jugeable : il n'est servi qu'à un profil
qui COUVRE le badge (lit tout ce que le badge lit — il ne peut rien y
apprendre qu'il ne puisse déjà requêter). Un profil dont les droits ne se
mesurent pas (non déclaré, variable absente, base injoignable) ne voit
RIEN, et l'erreur se dit : on ne sert pas un chiffre à un profil dont on
ne sait pas mesurer les droits.

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.

Stdlib pure. La mesure par profil se garde `ttl` secondes ; un échec se
re-sonde au bout de 30 s, sans marteler une base en panne.

Les sources qu'un écrivain DÉCLARE (une entrée de la doctrine vivante)
ne passent pas par cette mesure gardée : elles se jugent par une SONDE
ÉPHÉMÈRE (`Sonde`, ouverte par `Visibilite.sonde`), sans rien garder.
"""
import re
import threading
import time

from . import cli_core, db_core

TTL_S = 300
RESONDE_S = 30
# Les schémas SYSTÈME : ni l'univers du badge, ni une source ne s'y
# prennent — ce qu'ils montrent change d'un profil à l'autre. La liste est
# commune : la doctrine vivante (`doctrine_core`) la refuse en source.
SYSTEMES = ("mysql", "information_schema", "performance_schema", "sys")
# Les tables que l'installation calcule (`tables_calculees_core`) : le début de
# leur nom, réservé, le commentaire qui les marque, et les fins sous lesquelles
# elles passent le temps d'une reconstruction. Une requête SQL peut montrer la
# marque : elle ne nomme pas le logiciel. L'ancienne est écrite dans des entrepôts
# en service : elle ne se retire pas d'ici, et ne se renomme pas.
PREFIXE_CALCULEE = "calc_"
MARQUE_CALCULEE = "core:table_calculee"
MARQUES_CALCULEES = (MARQUE_CALCULEE, "naolytics:table_calculee")
DE_PASSAGE = ("__new", "__old")
# Les lectures vides qu'une sonde éphémère fait au plus (`Sonde`) : autant
# que de sources qu'une entrée déclare au plus (`doctrine_core.SOURCES_MAX`).
SONDE_MAX = 64
_NOM = r"[A-Za-z0-9_$]+"
_SOURCE_RX = re.compile(r"^(?:%s(?:\.%s)?|meta:%s)$" % (_NOM, _NOM, _NOM))


# ── la déclaration ──────────────────────────────────────────────────────────

def normaliser(sources):
    """`("Dwh_Ventes", " dwh_clients.Commandes ")` → `("dwh_ventes",
    "dwh_clients.commandes")` : minuscules, sans blancs ni backticks,
    dédoublonné, dans l'ordre. Une chaîne seule vaut une liste d'un ; `None`
    vaut « rien déclaré » (None) ; une liste vide vaut l'affirmation « ne
    lit rien de borné » (`()`). Une entrée qui n'est ni `schema`, ni
    `schema.table`, ni `meta:table` lève : une déclaration fausse ne doit
    pas devenir une absence de déclaration."""
    if sources is None:
        return None
    if isinstance(sources, str):
        sources = (sources,)
    if not isinstance(sources, (list, tuple, set, frozenset)):
        raise ValueError("SOURCES : une liste de « schema », « schema.table » ou "
                         "« meta:table », reçu %r" % (sources,))
    out = []
    for s in sources:
        v = str(s if s is not None else "").strip().lower().replace("`", "")
        if not v:
            # Une entrée vide n'est pas « rien de borné » : c'est une faute.
            raise ValueError("SOURCES : une entrée vide (%r)" % (s,))
        if not _SOURCE_RX.match(v):
            raise ValueError("SOURCES : %r n'est ni « schema », ni « schema.table », ni "
                             "« meta:table »" % (s,))
        if v not in out:
            out.append(v)
    return tuple(out)


def sources_de(kpi):
    """La déclaration d'un KPI : None (rien déclaré), `()` (ne lit rien de
    borné), ou les sources normalisées. Une valeur illisible vaut une
    déclaration IMPOSSIBLE à prouver (`("!difforme",)`), jamais une absence."""
    if not isinstance(kpi, dict) or kpi.get("sources") is None:
        return None
    try:
        return normaliser(kpi.get("sources"))
    except ValueError:
        return ("!difforme",)


def attacher(kpis, declaration):
    """Pose `sources` sur chaque KPI d'un module depuis son `SOURCES` : une
    liste vaut pour tous, un dict vaut par clé ; un KPI qui porte déjà
    `sources` la garde (et elle se normalise). Rend les messages d'erreur ;
    un KPI dont la déclaration est difforme reçoit `("!difforme",)` — servi
    à personne, jamais rabattu sur « pas déclaré »."""
    erreurs = []
    par_cle = declaration if isinstance(declaration, dict) else None
    commun, faute = None, None
    if declaration is not None and par_cle is None:
        try:
            commun = normaliser(declaration)
        except ValueError as e:
            faute = str(e)
            erreurs.append(faute)
    for k in kpis:
        if "sources" in k:
            try:
                k["sources"] = normaliser(k["sources"]) or ()
            except ValueError as e:
                erreurs.append("%s : %s" % (k.get("key"), e))
                k["sources"] = ("!difforme",)
            continue
        if par_cle is not None:
            if k.get("key") not in par_cle:
                continue
            try:
                k["sources"] = normaliser(par_cle[k["key"]]) or ()
            except ValueError as e:
                erreurs.append("%s : %s" % (k.get("key"), e))
                k["sources"] = ("!difforme",)
        elif faute is not None:
            k["sources"] = ("!difforme",)
        elif declaration is not None:
            k["sources"] = commun
    return erreurs


# ── ce qu'un profil peut lire ───────────────────────────────────────────────

def _dialecte(conn, dialect=None):
    if dialect:
        return dialect
    return "sqlite" if (type(conn).__module__ or "").startswith("sqlite3") else "mysql"


def _curseur(conn):
    return conn.cursor()


def de_passage(table):
    """Une table calculée en cours de reconstruction : elle existe quelques
    secondes, et n'est la source de rien."""
    t = table.lower()
    return t.startswith(PREFIXE_CALCULEE) and t.endswith(DE_PASSAGE)


def tables_de(conn, dialect=None, originaux=None):
    """`{schema: {tables}}` — ce que CETTE connexion voit dans
    `information_schema.tables` (MySQL) ou `sqlite_master` (sqlite, schéma
    `main`), en minuscules pour se comparer aux SOURCES. Les schémas
    système ne comptent pas, ni les tables calculées (leur préfixe et leur
    marque) : un schéma entier, ce sont les tables de l'ETL. `originaux`,
    s'il est donné, reçoit la casse réelle de chaque nom, celui des tables
    calculées compris : c'est elle que la preuve interroge — sur un serveur
    sensible à la casse, `Fact_Ventes` n'est pas `fact_ventes`."""
    cur = _curseur(conn)
    try:
        if _dialecte(conn, dialect) == "sqlite":
            cur.execute("SELECT 'main', name FROM sqlite_master WHERE type IN ('table','view')")
        else:
            cur.execute("SELECT table_schema, table_name, COALESCE(table_comment, '') IN (%s) "
                        "FROM information_schema.tables WHERE table_schema NOT IN (%s)"
                        % tuple(",".join("'%s'" % x for x in liste)
                                for liste in (MARQUES_CALCULEES, SYSTEMES)))
        rows = cur.fetchall()
    finally:
        try:
            cur.close()
        except Exception:  # noqa: BLE001
            pass
    out = {}
    for r in rows:
        vals = list(r.values()) if isinstance(r, dict) else list(r)
        schema, table = str(vals[0]), str(vals[1])
        calculee = len(vals) > 2 and vals[2] and table.lower().startswith(PREFIXE_CALCULEE)
        if not calculee:
            out.setdefault(schema.lower(), set()).add(table.lower())
        if originaux is not None and not (calculee and de_passage(table)):
            originaux[(schema.lower(), table.lower())] = (schema, table)
    return out


# Les erreurs qui DISENT « pas le droit » ou « n'existe pas » : 1044 (accès
# refusé à la base), 1142/1143 (commande ou colonne refusée), 1146 (table
# inconnue), 1356 (vue au DEFINER invalide), 1049 (base inconnue) — et les
# noms qu'aucune table ne porte : 1059 (identifiant trop long), 1102 et
# 1103 (nom de base, de table incorrect), 1109 (table inconnue d'un schéma
# système, `information_schema.x`). Une de ces réponses est un refus, jamais
# une panne : elle ne met pas en erreur la mesure d'un profil entier.
_REFUS_SQL = {1044, 1049, 1059, 1102, 1103, 1109, 1142, 1143, 1146, 1356}


class MesureInterrompue(Exception):
    """La base n'a pas répondu (délai, connexion perdue) : ce n'est pas un
    refus, et une mesure à moitié faite ne doit pas passer pour un verdict."""


def eprouver(conn, schema, table, dialect=None):
    """LA preuve : une lecture réelle, vide, sous la connexion du profil.
    Un droit refusé ou une table absente : non lisible. Une panne de
    transport lève `MesureInterrompue` — cacher des cartes 300 s parce que
    la connexion est tombée au milieu serait le mode de panne silencieux."""
    cur = _curseur(conn)
    try:
        if _dialecte(conn, dialect) == "sqlite":
            cur.execute('SELECT 1 FROM "%s" LIMIT 0' % table.replace('"', '""'))
        else:
            cur.execute("SELECT 1 FROM `%s`.`%s` LIMIT 0"
                        % (schema.replace("`", "``"), table.replace("`", "``")))
        try:
            cur.fetchall()
        except Exception:  # noqa: BLE001
            pass
        return True
    except Exception as e:  # noqa: BLE001
        code = e.args[0] if getattr(e, "args", None) else None
        texte = str(e).lower()
        if (isinstance(code, int) and code in _REFUS_SQL) or "no such table" in texte \
                or "denied" in texte or "doesn't exist" in texte or "does not exist" in texte:
            return False
        raise MesureInterrompue("%s: %s" % (type(e).__name__, e))
    finally:
        try:
            cur.close()
        except Exception:  # noqa: BLE001
            pass


def mesurer(conn, univers, dialect=None, originaux=None):
    """`{(schema, table): True|False}` — chaque table demandée (en
    minuscules), prouvée ou non sous la connexion du profil, interrogée
    sous son nom réel."""
    lues = {}
    for schema, tables in (univers or {}).items():
        for t in tables:
            s_reel, t_reel = (originaux or {}).get((schema, t), (schema, t))
            lues[(schema, t)] = eprouver(conn, s_reel, t_reel, dialect)
    return lues


class Mesure:
    """Ce qu'un profil a prouvé : `lues` {(schema, table): bool}, `univers`
    (ce que le badge voit), `couvre` (lit tout l'univers), `erreur`."""

    def __init__(self, profil, lues=None, univers=None, erreur=None, instant=0.0,
                 sans_badge=False):
        self.profil = profil
        self.lues = lues or {}
        self.univers = univers or {}
        self.erreur = erreur
        self.instant = instant
        self.besoin = None
        # Sans badge, l'univers est celui du profil lui-même : il ne dit pas
        # ce qu'un schéma contient, et ne prouve jamais « tout ».
        self.sans_badge = sans_badge
        self.couvre = (erreur is None and not sans_badge and bool(self.univers)
                       and all(self.lues.get((s, t)) for s, ts in self.univers.items() for t in ts))

    def lit(self, source):
        """`schema.table` : cette table est prouvée ; `schema` : toutes celles
        que le badge y voit, sauf les tables calculées — un schéma que le
        badge ne voit pas n'est lisible par personne, et sans badge un schéma
        entier ne se prouve pas."""
        if self.erreur or source.startswith("!"):
            return False
        schema, _, table = source.partition(".")
        if table:
            return bool(self.lues.get((schema, table)))
        if self.sans_badge:
            return False
        tables = self.univers.get(schema)
        return bool(tables) and all(self.lues.get((schema, t)) for t in tables)


def _resoudre_meta(source, root, dialect):
    """`meta:kpi_view` → `etl_meta.kpi_view` (MySQL) ou `main.kpi_view`
    (sqlite), avec le préfixe de `.doctrine.json`."""
    if not source.startswith("meta:"):
        return source
    nom = source[5:]
    try:
        prefixe = db_core.meta_prefix(root)
        base = "main" if dialect == "sqlite" else db_core.meta_db(root)
    except Exception:  # noqa: BLE001
        return "!" + source
    return "%s.%s%s" % (base.lower(), prefixe.lower(), nom)


def besoin(kpis, univers, root=None, dialect="mysql", sans_sources="couvre", extra=()):
    """Les tables à PROUVER pour juger ces KPI : les sources déclarées
    (un `schema` → toutes ses tables dans l'univers), les sources `extra`
    que l'appelant juge à côté (le rapport de conformité), et l'univers
    entier seulement s'il reste un KPI non déclaré à juger par « couvre ».
    La mesure ne coûte que ce qui est déclaré."""
    out = set()
    tout = False
    declarees = list(extra or ())
    for k in kpis:
        srcs = sources_de(k)
        if srcs is None:
            tout = tout or sans_sources == "couvre"
            continue
        declarees.extend(srcs)
    for src in declarees:
        src = _resoudre_meta(src, root, dialect)
        if src.startswith("!"):
            continue
        schema, _, table = src.partition(".")
        if table:
            out.add((schema, table))
        else:
            out.update((schema, t) for t in (univers or {}).get(schema, ()))
    if tout:
        out.update((s, t) for s, ts in (univers or {}).items() for t in ts)
    return out


def filtrer(kpis, mesure, root=None, dialect="mysql", sans_sources="couvre"):
    """→ `(visibles, masques, sans_sources)` — trois listes de KPI. Déclaré :
    visible si TOUTES ses sources sont prouvées. Non déclaré : visible si
    le profil couvre le badge (`couvre`), ou toujours (`montrer`). Sans mesure
    (None : droits non mesurables) : rien de déclaré n'est visible."""
    visibles, masques, non_declares = [], [], []
    for k in kpis:
        srcs = sources_de(k)
        if srcs is None:
            non_declares.append(k)
            ok = sans_sources == "montrer" or (mesure is not None and mesure.couvre)
        elif mesure is None or mesure.erreur:
            ok = False
        else:
            ok = all(mesure.lit(_resoudre_meta(s, root, dialect)) for s in srcs)
        (visibles if ok else masques).append(k)
    return visibles, masques, non_declares


def connexion_lecteur(conn_factory, root=None, **kw):
    """LA connexion sous laquelle une lecture directe (console SQL, schéma)
    doit s'exécuter : celle du profil du compte connecté ; sans compte lu,
    `conn_factory`, celle que l'instance passe (le squelette : la connexion
    du profil de la console). L'instance branche ses routes de
    lecture dessus — le filtre des cartes ne vaut rien si une requête
    libre passe par le badge."""
    from . import comptes_core
    compte = comptes_core.courant()
    if compte:
        return db_core.connexion_profil(compte["profil"], root, **kw)
    return conn_factory()


class Visibilite:
    """Les droits par profil, prouvés sous la connexion du profil et gardés
    `ttl` secondes — passé le TTL, la mesure se refait avant de servir :
    bornée au besoin, elle coûte quelques `LIMIT 0`, et un REVOKE se voit
    en cinq minutes au plus. `mesure(profil, besoin)` → `Mesure` (erreur
    posée si la mesure a échoué : profil non déclaré, variable absente,
    base injoignable, mesure interrompue). Un verrou par profil : deux
    pages qui expirent ensemble ne mesurent qu'une fois."""

    def __init__(self, root=None, ttl=TTL_S, ouvrir=None, badge=None, horloge=None,
                 dialect=None):
        self.root = root
        self.ttl = ttl
        self._ouvrir = ouvrir or (lambda profil: db_core.connexion_profil(
            profil, self.root, read_timeout=20, max_execution_ms=15000))
        self._badge = badge          # la fabrique du badge : l'univers des tables
        self._horloge = horloge or time.monotonic
        self._dialect = dialect
        self._cache = {}             # profil → Mesure
        self._univers = None         # (instant, {schema: {tables}})
        self._originaux = {}         # (schema, table) minuscules → noms réels
        self._verrou = threading.Lock()
        self._verrous = {}           # profil → Lock

    def dialecte(self):
        """Le dialecte déclaré (valeur ou callable), ou None : il se déduit
        alors de chaque connexion (`_dialecte`)."""
        return self._dialect() if callable(self._dialect) else self._dialect

    def _dialecte_effectif(self):
        """Le dialecte pour RÉSOUDRE une source `meta:` : déclaré, sinon
        celui du badge — jamais un défaut deviné qui composerait
        `etl_meta.x` sur une base sqlite."""
        d = self.dialecte()
        if d:
            return d
        if self._badge is not None:
            try:
                return _dialecte(self._badge())
            except Exception:  # noqa: BLE001
                pass
        return "mysql"

    def invalider(self, profil=None):
        with self._verrou:
            if profil is None:
                self._cache.clear()
                self._univers = None
            else:
                self._cache.pop(profil, None)

    def _verrou_de(self, profil):
        with self._verrou:
            if profil not in self._verrous:
                self._verrous[profil] = threading.Lock()
            return self._verrous[profil]

    def univers(self, conn_profil=None):
        """Ce que le badge voit — ou, sans badge, ce que le profil voit
        lui-même (un profil ne couvre alors jamais le badge)."""
        now = self._horloge()
        if self._badge is None:
            return tables_de(conn_profil, self.dialecte()) if conn_profil is not None else {}
        with self._verrou:
            if self._univers and now - self._univers[0] < self.ttl:
                return self._univers[1]
        # La fabrique du badge rend une connexion PARTAGÉE (une par fil,
        # réutilisée) : on la lit, on ne la ferme pas.
        originaux = {}
        u = tables_de(self._badge(), self.dialecte(), originaux)
        with self._verrou:
            self._univers = (now, u)
            self._originaux = originaux
        return u

    def _mesurer(self, profil, now, besoin=None):
        try:
            conn = self._ouvrir(profil)
        except Exception as e:  # noqa: BLE001
            return Mesure(profil, erreur="%s: %s" % (type(e).__name__, e), instant=now)
        try:
            originaux = {}
            univers = (self.univers(conn) if self._badge is not None
                       else tables_de(conn, self.dialecte(), originaux))
            if self._badge is not None:
                with self._verrou:
                    originaux = dict(self._originaux)
            a_prouver = {}
            for schema, table in (besoin if besoin is not None
                                  else {(s, t) for s, ts in univers.items() for t in ts}):
                a_prouver.setdefault(schema, set()).add(table)
            lues = mesurer(conn, a_prouver, self.dialecte(), originaux)
            m = Mesure(profil, lues, univers, instant=now, sans_badge=self._badge is None)
            m.besoin = set(besoin) if besoin is not None else None
            return m
        except Exception as e:  # noqa: BLE001
            return Mesure(profil, erreur="%s: %s" % (type(e).__name__, e), instant=now)
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    def _fraiche(self, m, now):
        return now - m.instant < (self.ttl if m.erreur is None else min(RESONDE_S, self.ttl))

    def _couvre_le_besoin(self, m, besoin):
        return besoin is None or m.erreur is not None or getattr(m, "besoin", None) is None \
            or besoin <= m.besoin

    def mesure(self, profil, besoin=None):
        now = self._horloge()
        with self._verrou:
            m = self._cache.get(profil)
        if m and self._fraiche(m, now) and self._couvre_le_besoin(m, besoin):
            return m
        with self._verrou_de(profil):
            with self._verrou:
                m = self._cache.get(profil)
            if m and self._fraiche(m, now) and self._couvre_le_besoin(m, besoin):
                return m           # mesuré par le fil qui tenait le verrou
            # Les besoins s'ACCUMULENT : une mesure neuve garde ce qu'une
            # précédente prouvait, sinon deux appels aux besoins différents
            # (les cartes, puis le rapport) se re-mesurent l'un l'autre sans
            # fin.
            if besoin is not None and m is not None and getattr(m, "besoin", None):
                besoin = set(besoin) | m.besoin
            m = self._mesurer(profil, self._horloge(), besoin)
            with self._verrou:
                self._cache[profil] = m
            return m

    def erreur(self, profil):
        with self._verrou:
            m = self._cache.get(profil)
        return m.erreur if m else self.mesure(profil).erreur

    def sonde(self, profil, max_preuves=SONDE_MAX):
        """La SONDE ÉPHÉMÈRE de ce profil (`Sonde`) : juger des sources
        déclarées sans rien ajouter à sa mesure gardée — ni au besoin, ni
        au cache. L'appelant la referme (`fermer`)."""
        return Sonde(self, profil, max_preuves)

    def filtrer(self, profil, kpis, sans_sources="couvre", extra=()):
        """→ `(visibles, masques, sans_sources)` pour ce profil ; sur une
        erreur de mesure, rien de déclaré n'est visible. `extra` : des
        sources à prouver en plus (le rapport de conformité), lisibles
        ensuite par `mesure(profil).lit(...)`."""
        return self.filtrer_mesure(profil, kpis, sans_sources, extra)[:3]

    def filtrer_mesure(self, profil, kpis, sans_sources="couvre", extra=()):
        """`filtrer`, et l'erreur de LA MÊME mesure → `(visibles, masques,
        sans_sources, erreur)`. Une seule lecture : `filtrer` puis
        `erreur(profil)` en font deux, et la mesure gardée peut changer
        entre elles (une autre requête la refait) — une liste vide tirée
        d'une mesure en panne, lue avec l'erreur None d'une mesure rétablie,
        ferait passer des cartes jamais jugées pour hors du profil."""
        dialect = self._dialecte_effectif()
        try:
            univers = self.univers() if self._badge is not None else None
        except Exception:  # noqa: BLE001 — le badge ne répond pas : tout se mesure
            univers = None
        b = (besoin(kpis, univers, self.root, dialect, sans_sources, extra)
             if univers is not None else None)
        m = self.mesure(profil, b)
        return filtrer(kpis, None if m.erreur else m, self.root, dialect,
                       sans_sources) + (m.erreur,)

    def incoherences(self, kpis):
        """Les sources déclarées que le BADGE lui-même ne voit pas — une
        faute de frappe, un schéma renommé : la carte ne s'affichera à
        personne, et ce n'est pas un droit qui manque."""
        return [(cle, s) for cle, s, vue in self._declarees(kpis) if not vue]

    def calculees(self, kpis):
        """Les sources déclarées qui sont des tables calculées
        (`tables_calculees_core`) : un module n'en lit aucune."""
        return [(cle, s) for cle, s, vue in self._declarees(kpis) if vue == "calculee"]

    def _declarees(self, kpis):
        """`[(clé, source, ce que le badge en voit)]` : "table", "calculee",
        ou None ; une base muette ne dit rien."""
        try:
            u = self.univers()
        except Exception:  # noqa: BLE001
            return []
        out = []
        for k in kpis:
            for s in sources_de(k) or ():
                s = _resoudre_meta(s, self.root, self._dialecte_effectif())
                schema, _, table = s.partition(".")
                vue = None
                if schema in u and (not table or table in u[schema]):
                    vue = "table"
                elif (schema, table) in self._originaux:
                    vue = "calculee"
                out.append((k.get("key"), s, vue))
        return out


class Sonde:
    """Des sources DÉCLARÉES — celles d'une entrée de la doctrine vivante
    qu'un compte écrit —, jugées sous la connexion de son profil, sans rien
    garder : la mesure du profil (`Visibilite.mesure`) n'en sait rien, ni
    son besoin, ni son cache. Une source refusée ne se re-sonde donc pas à
    chaque TTL, et une source qui ferait tomber une lecture ne met pas en
    panne la mesure de tout le profil.

    `lit(source)` → le verdict d'une carte (`Mesure.lit`) : `schema.table`
    prouvée ; `schema`, toutes les tables que le badge y voit, sauf les
    tables calculées (sans badge, jamais) ; `meta:table`, la table de la
    base méta. Chaque table se
    prouve une fois, sous son nom réel (la casse que l'univers donne), par
    une lecture vide (`eprouver`) — `max_preuves` au plus : au-delà, rien
    ne se prouve plus, et la source qui le demanderait n'est pas lisible
    (le même non). La connexion s'ouvre à la première table à prouver ;
    `fermer()` la referme. Une sonde qui ne se fait pas — la connexion du
    profil ne s'ouvre pas, le badge ne rend pas son univers, une lecture
    interrompue (`MesureInterrompue`) — LÈVE : ce n'est pas un refus."""

    def __init__(self, visibilite, profil, max_preuves=SONDE_MAX):
        self._vis = visibilite
        self.profil = profil
        self.max_preuves = max_preuves
        self.preuves = 0             # les lectures vides faites
        self._conn = None
        self._vu = None              # (univers, noms réels), lu une fois
        self._verdicts = {}          # (schema, table) → bool

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.fermer()
        return False

    def _connexion(self):
        if self._conn is None:
            self._conn = self._vis._ouvrir(self.profil)
        return self._conn

    def _univers(self):
        """(univers, noms réels) : ceux du badge — ou, sans badge, ce que la
        connexion du profil voit elle-même, pour les noms réels seuls."""
        if self._vu is None:
            vis = self._vis
            if vis._badge is not None:
                univers = vis.univers()
                with vis._verrou:
                    originaux = dict(vis._originaux)
            else:
                originaux = {}
                univers = tables_de(self._connexion(), vis.dialecte(), originaux)
            self._vu = (univers, originaux)
        return self._vu

    def _prouver(self, schema, table):
        cle = (schema, table)
        if cle in self._verdicts:
            return self._verdicts[cle]
        if self.preuves >= self.max_preuves:
            return False
        s_reel, t_reel = self._univers()[1].get(cle, cle)
        conn = self._connexion()
        self.preuves += 1
        self._verdicts[cle] = eprouver(conn, s_reel, t_reel, self._vis.dialecte())
        return self._verdicts[cle]

    def lit(self, source):
        src = str(source or "")
        if src.startswith("!"):
            return False
        src = _resoudre_meta(src, self._vis.root, self._vis._dialecte_effectif())
        if src.startswith("!"):
            return False
        schema, _, table = src.partition(".")
        if table:
            return self._prouver(schema, table)
        if self._vis._badge is None:
            return False
        tables = sorted(self._univers()[0].get(schema) or ())
        # La première table refusée arrête la preuve : rien de plus ne se lit.
        return bool(tables) and all(self._prouver(schema, t) for t in tables)

    def fermer(self):
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass


# ── CLI : ce que chaque profil verrait ──────────────────────────────────────

def modules_kpi(root, kpi_glob="bi/kpis/"):
    """Les modules KPI de l'instance, en noms pointés (`bi.kpis.ventes`),
    depuis le dossier `kpi_glob` de `.doctrine.json` — les `_privés` exclus."""
    from pathlib import Path
    dossier = Path(root) / kpi_glob.strip("/")
    if not dossier.is_dir():
        return []
    prefixe = ".".join(p for p in kpi_glob.strip("/").split("/") if p)
    return sorted("%s.%s" % (prefixe, f.stem) for f in dossier.glob("*.py")
                  if not f.name.startswith("_"))


def rapport(root=None, profils=None, kpis=None, ouvrir=None, badge=None, dialect=None,
            sans_base=False):
    """→ `{"kpis": n, "sans_sources": [clés], "difformes": [clés],
    "incoherences": [[clé, source]], "calculees": [[clé, source]],
    "modules_en_erreur": [modules],
    "profils": {nom: {"visibles": n, "masques": [clés], "couvre": bool,
    "erreur": …}}}` — ce que la visibilité ferait, profil par profil.

    Sans `kpis`, les modules de `kpi_glob` se chargent par le registre ;
    chaque erreur de chargement s'imprime sur stderr (« module : … »), et
    les modules qu'elle nomme vont dans `modules_en_erreur` : le module ne
    s'importe pas, ou l'un de ses KPI est écarté (clé refusée), ou chargé
    malgré une déclaration refusée (SOURCES, période, largeur). Un KPI
    écarté échappe au décompte ; un KPI chargé y reste."""
    import sys
    from pathlib import Path
    from . import registry_core
    root = Path(root or db_core.racine()).resolve()
    en_erreur = []
    if kpis is None:
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        reglages = db_core.reglages(root)
        modules = modules_kpi(root, reglages.get("kpi_glob") or "bi/kpis/")
        kpis, erreurs, *_ = registry_core.charger(modules)
        if erreurs:
            print("\n".join("  module : %s" % e for e in erreurs), file=sys.stderr)
        # Le registre préfixe l'erreur d'un module par son nom ; les autres
        # (placement, doublons) ne retirent aucun KPI du décompte.
        en_erreur = sorted({e.split(": ", 1)[0] for e in erreurs} & set(modules))
    out = {"kpis": len(kpis),
           "sans_sources": [k["key"] for k in kpis if sources_de(k) is None],
           "difformes": [k["key"] for k in kpis if sources_de(k) == ("!difforme",)],
           "incoherences": [], "calculees": [], "modules_en_erreur": en_erreur, "profils": {}}
    if sans_base:
        # La partie statique seule : sur le poste de l'agent, en CI, sans
        # aucune URL de profil.
        return out
    if badge is None:
        try:
            badge = db_core.conn_factory(root)
        except Exception:  # noqa: BLE001
            badge = None
    noms = list(profils) if profils else sorted(db_core.profils(root))
    vis = Visibilite(root, ouvrir=ouvrir, badge=badge, dialect=dialect)
    if badge:
        out["incoherences"] = [list(x) for x in vis.incoherences(kpis)]
        out["calculees"] = [list(x) for x in vis.calculees(kpis)]
    for nom in noms:
        v, m, _ = vis.filtrer(nom, kpis)
        mes = vis.mesure(nom)
        out["profils"][nom] = {"visibles": len(v), "masques": [k["key"] for k in m],
                               "couvre": bool(mes.couvre), "erreur": mes.erreur}
    return out


USAGE = """\
Ce que chaque profil verra des KPI — avant d'ouvrir un compte avec un profil,
ou de changer une déclaration.

  .venv/bin/python -m core.visibilite_core [--root .] [--sans-base] [--profil NOM…] [--json]
"""

EPILOG = """\
La commande se lance avec l'interpréteur de l'instance, qui a le pilote
de la base et ce que les modules KPI importent. --sans-base n'ouvre
aucune connexion, mais charge les modules : sous python3, un module qui
importe une dépendance du venv ne se charge pas, et la sortie est 1.

Ne retirer la base méta à un profil qui couvre le badge que si --sans-base
sort à 0 : sinon, les cartes sans SOURCES disparaissent pour tous les
comptes, et pour le MCP.

Sorties : 0 rien à reprendre · 1 une erreur au chargement d'un module
KPI (le module, ou l'un de ses KPI, à reprendre), un KPI sans SOURCES,
une déclaration illisible, une source que le badge ne voit pas, une table
calculée lue par un module ou un profil non mesurable · 2 erreur interne.
"""


def main(argv=None):
    import argparse
    import json
    import sys
    p = cli_core.Analyseur(prog="core.visibilite_core", description=USAGE, epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", default=None)
    p.add_argument("--profil", action="append", default=None, help="un profil (répétable)")
    p.add_argument("--sans-base", action="store_true",
                   help="la partie statique seule (sans SOURCES, déclarations difformes) — "
                        "sur un poste sans les URL des profils, ou en CI")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    try:
        with db_core.dans_la_racine(args.root):
            out = rapport(args.root, args.profil, sans_base=args.sans_base)
    except Exception as e:  # noqa: BLE001
        print("visibilité : %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("%d KPI, %d sans SOURCES%s" % (
            out["kpis"], len(out["sans_sources"]),
            " : " + ", ".join(out["sans_sources"]) if out["sans_sources"] else ""))
        for cle in out["difformes"]:
            print("  ! %s : SOURCES illisible — affiché à personne" % cle)
        for cle, s in out["incoherences"]:
            print("  ! %s déclare %s, que la connexion de l'instance elle-même ne voit pas"
                  % (cle, s))
        for cle, s in out["calculees"]:
            print("  ! %s déclare %s, une table calculée, qui peut être retirée : un module lit les "
                  "tables de l'ETL" % (cle, s))
        for nom in out["modules_en_erreur"]:
            print("  ! %s : erreur de chargement (détail sur stderr) — le module, ou l'un "
                  "de ses KPI, est à reprendre" % nom)
        if out["modules_en_erreur"]:
            print("  à faire : chaque module KPI se charge sans erreur, sous .venv/bin/python "
                  "(sous python3, un module qui importe une dépendance du venv ne se charge pas)")
        for nom, r in out["profils"].items():
            if r["erreur"]:
                print("  %s : droits impossibles à vérifier — %s" % (nom, r["erreur"]))
            else:
                print("  %s : %d visibles, %d masqués%s%s" % (
                    nom, r["visibles"], len(r["masques"]),
                    " (" + ", ".join(r["masques"][:12])
                    + (", …" if len(r["masques"]) > 12 else "") + ")" if r["masques"] else "",
                    " — voit tout ce que voit la connexion de l'instance" if r["couvre"] else ""))
        if not out["profils"] and not args.sans_base:
            print("  aucun profil déclaré dans %s" % db_core.FICHIER)
    return 1 if (out["sans_sources"] or out["difformes"] or out["incoherences"]
                 or out["calculees"] or out["modules_en_erreur"]
                 or any(r["erreur"] for r in out["profils"].values())) else 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
