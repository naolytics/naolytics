"""Le registre — le châssis (MANAGED par doctrine-core).

Ce que fait ce module : charger les modules KPI d'une instance, assembler la
place que chacun donne à ses cartes (`PLACEMENT`), et vérifier que la
déclaration et le code disent la même chose : une carte sans place, une
place sans carte. Il est au socle pour que cela se fasse de la même façon
dans toutes les instances.

Ce que ce module ne fait PAS : il ne connaît aucun KPI, aucun onglet, aucune
question métier. Il ne connaît que la GRAMMAIRE de la déclaration — dont
`EXPLICATION`, le dictionnaire par lequel un module dit le sens de ses KPI
(`{clé: {"theorie": …, "interpretation": …}}`), que le socle sert au web et
au MCP, et `SOURCES`, ce que le module LIT (`("dwh_ventes",
"dwh_clients.commandes")`, ou `{clé: (...)}`), par quoi la visibilité d'un
KPI se déduit des droits SQL du profil (`visibilite_core`) — et la façon
dont une carte suit la période du cockpit (`k["periode"]` : "serveur" pour
un calcul `periode_core.periodique`, "mensuel" pour une carte qui porte ses
mois et se découpe dans le navigateur) — et sa largeur dans la grille
(`k["largeur"]` : 3, 4, 6, 8 ou 12 colonnes). Un onglet se déclare
`(clé, libellé)`, ou `(clé, libellé, question)` quand il a sa propre
question (`question_d_onglet`).

STDLIB uniquement.
"""
import importlib
import re
import sys
import time

from . import visibilite_core

# L'attribut posé sur un module KPI à son import : l'instant où ce processus
# l'a chargé. Le code d'une valeur (`cache_core.code_de`, qui lit le même nom :
# `cache_core.CHARGE_NS`) ne se fie au fichier que s'il n'a pas changé depuis
# — un serveur lancé avant une retouche calcule avec l'ancienne fonction.
CHARGE_NS = "__doctrine_charge_ns__"

# Pas de section : un groupe peut n'en porter aucune. `None` est un choix
# déclaré, pas une valeur manquante — l'écran n'affiche alors pas d'en-tête.
SANS_SECTION = None

# L'écart d'ordre entre deux cartes voisines. Dix, pour qu'on puisse
# intercaler sans tout renuméroter.
PAS_ORDRE = 10

# Le plafond d'entrées de premier niveau, par groupe du menu. Au-delà, une
# navigation cesse d'être un choix et devient une liste à lire — on regroupe
# (des unités sous leur direction, des questions par famille) au lieu
# d'ajouter une septième entrée.
MAX_PORTES = 6
# Une instance qui a plusieurs familles de portes les range sous des titres
# (`groupe`, le cinquième élément d'une porte). Quatre au plus : le menu tient
# à l'écran.
MAX_GROUPES = 4

# Le préfixe des KPI EN SQL (`kpi_sql_core.PREFIXE`) : `sql_<cle>` est la
# clé servie d'un KPI défini par une requête en base. Un module ne la prend
# jamais — à la casse près, car la base méta range le cache, l'historique
# et les notes sous une collation qui ne la distingue pas : un module
# ajouté après coup hériterait des notes et de l'historique d'un KPI en
# SQL. Recopié ici, pas importé : le registre ne dépend d'aucun moteur.
PREFIXE_RESERVE = "sql_"

# La forme d'une clé de module : des minuscules sans accent, des chiffres et
# `_`. La base méta range le cache, l'historique et les notes sous une
# collation (`utf8mb4_unicode_ci`) qui confond la casse, les accents et la
# pleine chasse : `ｓql_ca` ou `śql_ca` y seraient `sql_ca`, la clé d'un KPI
# en SQL — et `ca` et `CA` une seule clé. Une autre forme ne se charge pas :
# une erreur de chargement, dite.
CLE_MODULE_RX = r"[a-z0-9_]+"
_CLE_MODULE = re.compile(CLE_MODULE_RX)

# Comment une carte suit la période du cockpit (`periode_core`) : un calcul
# décoré `periodique` porte l'attribut `periodique` et vaut "serveur" (il se
# recalcule pour des bornes) ; une carte qui porte tous ses mois se déclare
# "mensuel" (le navigateur la découpe). Recopié ici, pas importé : le registre
# ne dépend d'aucun moteur.
PERIODE_MENSUELLE = "mensuel"
PERIODE_SERVEUR = "serveur"


def periode_du_kpi(k):
    """→ (mode, erreur) : le mode de période d'un KPI — "serveur", "mensuel"
    ou None — et la raison d'un refus (une déclaration illisible : la carte
    se charge, sans suivre la période)."""
    if getattr(k.get("compute"), "periodique", False):
        return PERIODE_SERVEUR, None
    declare = k.get("periode")
    if declare is None or declare is False:
        return None, None
    # `True` est la marque de la CHARGE d'une carte mensuelle ; recopiée dans
    # la déclaration, elle dit la même chose.
    if declare is True or declare == PERIODE_MENSUELLE:
        return PERIODE_MENSUELLE, None
    return None, ("periode illisible — à faire : \"%s\" pour une carte qui porte ses mois, "
                  "ou periode_core.periodique sur son calcul (la carte se charge sans suivre "
                  "la période)" % PERIODE_MENSUELLE)


# La place qu'une carte prend dans la grille de 12 colonnes du cockpit
# (`k["largeur"]`, servie par `/api/meta`) : celles que la grille partage sans
# reste — recopiées de core.js (LARGEURS_CARTE). Sans déclaration, la carte
# prend la largeur de son type (registerCard).
LARGEURS = (3, 4, 6, 8, 12)


def largeur_du_kpi(k):
    """→ (largeur, erreur) : la largeur déclarée d'un KPI — un entier de
    `LARGEURS`, ou None — et la raison d'un refus (une déclaration illisible :
    la carte se charge, à la largeur de son type)."""
    declaree = k.get("largeur")
    if declaree is None:
        return None, None
    if isinstance(declaree, int) and not isinstance(declaree, bool) and declaree in LARGEURS:
        return declaree, None
    return None, ("largeur illisible — à faire : 3, 4, 6, 8 ou 12 colonnes, un entier (la carte "
                  "se charge à la largeur de son type)")


def assembler(layout, fragments):
    """{tab: [(sous_onglet, section, [clés])]} — la table de placement,
    assemblée depuis les FRAGMENTS que chaque module déclare, et depuis un
    LAYOUT résiduel s'il en reste un.

    Un module déclare son emplacement lui-même, dans `PLACEMENT` :

        PLACEMENT = [
            ("ventes", "③ Analyses",
             "L'entonnoir — où la conversion baisse-t-elle ?",
             ["ventes_entonnoir"]),                      # rang 100 par défaut
            ("ventes", "② Pipeline", "La demande", ["ventes_demande"], 40),
        ]

    Un fragment est `(tab, sous_onglet, section, clés[, rang])`. Dans un
    onglet, les groupes se rangent par `rang` puis par ordre des modules ;
    deux fragments qui nomment le même (sous-onglet, section) FUSIONNENT,
    leurs clés se concaténant dans cet ordre. Ainsi personne n'édite de
    table partagée : un domaine déclare ses cartes dans ses modules, et le
    registre les assemble (docs/method/methode.md, § 6).

    Les groupes d'un LAYOUT résiduel gardent leur ordre de déclaration
    (rang 0, 10, 20…) et passent avant les fragments de même rang.
    """
    groupes = {}   # tab → [(rang, origine, sous_onglet, section, clés)]
    for tab, liste in (layout or {}).items():
        for i, groupe in enumerate(liste):
            if len(groupe) == 3:
                subtab, section, cles = groupe
            else:
                section, cles = groupe
                subtab = None
            groupes.setdefault(tab, []).append((i * PAS_ORDRE, (0, i), subtab, section, list(cles)))
    for i_mod, frag in fragments:
        tab, subtab, section, cles = frag[0], frag[1], frag[2], list(frag[3])
        rang = frag[4] if len(frag) > 4 else 100
        groupes.setdefault(tab, []).append((rang, (1, i_mod), subtab, section, cles))
    out = {}
    for tab, liste in groupes.items():
        fusion = []   # [(subtab, section, clés)] dans l'ordre, sections fusionnées
        index = {}
        for rang, origine, subtab, section, cles in sorted(liste, key=lambda g: (g[0], g[1])):
            nom = (subtab, section)
            if nom in index:
                fusion[index[nom]][2].extend(cles)
            else:
                index[nom] = len(fusion)
                fusion.append((subtab, section, list(cles)))
        out[tab] = fusion
    return out


def _places(layout):
    """(clé, tab, sous_onglet, section) pour chaque clé que nomme une table
    de placement, dans l'ordre de la déclaration."""
    for tab, groupes in layout.items():
        for groupe in groupes:
            if len(groupe) == 3:
                subtab, section, cles = groupe
            else:
                section, cles = groupe
                subtab = None
            for cle in cles:
                yield cle, tab, subtab, section


def placement(layout):
    """{clé: (tab, order, section, subtab)} dérivé d'une table de placement
    ({tab: [(sous_onglet, section, clés)]} ou l'ancienne forme LAYOUT).

    Un groupe est `(section, [clés])`, ou `(sous_onglet, section, [clés])`
    pour les onglets qui en ont. L'ordre est celui de la déclaration : ce
    qu'on lit dans le fichier est ce qu'on voit à l'écran. Une clé nommée
    deux fois garde sa dernière place (`placements_doubles` le dit).
    """
    out = {}
    ordres = {}
    for cle, tab, subtab, section in _places(layout):
        ordres[tab] = ordres.get(tab, 0) + PAS_ORDRE
        out[cle] = (tab, ordres[tab], section, subtab)
    return out


def placements_doubles(layout):
    """[(clé, [(tab, sous_onglet, section), …])] : les clés qu'une table de
    placement nomme plus d'une fois, avec chacune de leurs places. La carte
    ne s'affiche qu'à la dernière : sans ce relevé, les autres se perdraient
    sans un mot (famille silent-failures)."""
    places = {}
    for cle, tab, subtab, section in _places(layout):
        places.setdefault(cle, []).append((tab, subtab, section))
    return [(cle, p) for cle, p in places.items() if len(p) > 1]


def controler_portes(portes, tabs, outils=()):
    """Les entrées de premier niveau se vérifient — un onglet oublié
    disparaît de la navigation SANS erreur, et c'est le mode de panne le
    plus probable d'un regroupement (famille silent-failures).

    Deux familles d'entrées, et la distinction n'est pas cosmétique :

    - les PORTES sont les domaines MÉTIER. Elles occupent la navigation, et
      leur nombre est plafonné : au-delà de six, une navigation cesse d'être
      un choix et devient une liste à lire. Rangées par groupes (`groupe_de`),
      elles se comptent groupe par groupe, et les groupes aussi.
    - les OUTILS décrivent l'instrument, pas l'activité — fiabilité des
      données, supervision de la synchronisation, monitoring. Ils vivent
      dans le menu de compte, avec le badge et les droits. Leur nombre n'est
      pas plafonné : ils ne disputent pas le menu aux chiffres.

    Un onglet doit appartenir à l'une OU l'autre, jamais aux deux, jamais à
    aucune.
    """
    erreurs = []
    if not portes and not outils:
        return erreurs
    par_groupe = {}
    for p in portes:
        par_groupe.setdefault(groupe_de(p), []).append(p)
        if len(p) > 4 and p[4] is not None and groupe_de(p) is None:
            erreurs.append(
                "l'entrée « %s » : son groupe (le cinquième élément de PORTES) n'est "
                "pas un titre — il est ignoré" % p[1])
    for groupe, siennes in par_groupe.items():
        if len(siennes) > MAX_PORTES:
            erreurs.append(
                "%d entrées de premier niveau déclarées%s, le maximum est %d : "
                "regroupe par famille de questions, ou range ce qui décrit "
                "l'outil dans OUTILS plutôt que dans PORTES."
                % (len(siennes), " dans le groupe « %s »" % groupe if groupe else "", MAX_PORTES))
    if len(par_groupe) > MAX_GROUPES:
        erreurs.append("%d groupes de portes déclarés, le maximum est %d : réunis-en."
                       % (len(par_groupe), MAX_GROUPES))
    connus = {t[0] for t in tabs}
    places, doublons = set(), []
    for entree in list(portes) + list(outils):
        for tab in entree[3]:
            if tab in places:
                doublons.append(tab)
            places.add(tab)
            if tab not in connus:
                erreurs.append("l'entrée « %s » cite l'onglet inconnu « %s »"
                               % (entree[1], tab))
    for tab in doublons:
        erreurs.append("l'onglet « %s » est cité par deux entrées" % tab)
    for tab in connus - places:
        erreurs.append(
            "l'onglet « %s » n'est ni dans une porte ni dans les outils : il "
            "serait INVISIBLE, sans erreur." % tab)
    return erreurs


def groupe_de(porte):
    """Le titre du menu sous lequel une porte se range : le cinquième élément,
    facultatif, de sa déclaration dans `PORTES` — `(clé, libellé, question,
    [onglets], groupe)` —, une phrase non vide ; sinon None. Servi par
    `/api/meta` (`portes[].groupe`) quand il est déclaré : le menu montre alors
    les titres de l'instance, dans l'ordre de ses portes, à la place de « Vos
    chiffres »."""
    g = porte[4] if isinstance(porte, (tuple, list)) and len(porte) > 4 else None
    return g.strip() if isinstance(g, str) and g.strip() else None


def question_d_onglet(t):
    """La question PROPRE d'un onglet : le troisième élément, facultatif,
    de sa déclaration dans `TABS` — `(clé, libellé, question)` —, une phrase
    non vide ; sinon None. `None` vaut l'absence ; toute autre valeur qui
    n'est pas une phrase — une chaîne vide ou blanche comprise — est une
    erreur de chargement (`charger`), comme ce qui suivrait la question, et
    l'onglet reste. Servie par `/api/meta` (`tabs[].question`),
    l'en-tête de page la montre sous le titre de l'onglet à la place de la
    question de sa porte : une porte qui mène à plusieurs onglets ne fait
    plus répéter la même question à chacun. Absente, rien ne change."""
    q = t[2] if isinstance(t, (tuple, list)) and len(t) > 2 else None
    return q.strip() if isinstance(q, str) and q.strip() else None


def charger(modules, layout=None, tabs=(), portes=(), outils=(),
            tab_notes=None):
    """→ (kpis, erreurs, tab_notes, portes, outils)

    L'interface que consomment `bi/server.py` et `core/mcp_core.py`. Un module
    cassé n'en cache aucun autre : il produit une erreur et les suivants se
    chargent quand même. Un KPI dont la clé commence par `sql_` (à la casse
    près : `PREFIXE_RESERVE`, celui des KPI en SQL), ou dont la clé ne
    s'écrit pas en minuscules sans accent, chiffres et `_` (`CLE_MODULE_RX`),
    ne se charge pas — une erreur de chargement, dite comme les autres : la
    clé réservée s'y nomme ; la clé difforme, jamais recopiée, s'y désigne
    par le rang du KPI dans son module. Les autres KPI de son module se
    chargent.

    Le placement s'ASSEMBLE : chaque module déclare le sien dans `PLACEMENT`
    (voir `assembler`), et un `layout` résiduel, s'il en reste un, passe
    devant. Sans aucune déclaration, le placement reste celui que chaque
    KPI porte lui-même — la forme héritée, tolérée pour une instance sans
    section ni sous-onglet. Dès qu'une déclaration existe, elle est la
    SEULE vérité et l'écart se dit dans les deux sens : une clé sans
    placement comme une clé placée qui ne correspond à aucun KPI. Une clé
    placée deux fois se dit aussi, chaque place nommée : la carte ne
    s'affiche qu'à la dernière.
    """
    kpis, erreurs = [], []
    notes = dict(tab_notes or {})
    fragments = []
    # Les clés écartées — réservées, ou d'une forme que la base méta
    # confondrait — sont déjà dites : leur placement ne fait pas une seconde
    # erreur.
    ecartees = set()
    for i_mod, nom in enumerate(modules):
        try:
            neuf, avant = nom not in sys.modules, time.time_ns()
            mod = importlib.import_module(nom)
            if neuf:
                vars(mod).setdefault(CHARGE_NS, avant)
            # L'explication d'un KPI vit dans SON module (`EXPLICATION =
            # {clé: {"theorie", "interpretation"}}`) : celui qui écrit le
            # calcul écrit le sens, au même endroit, dans le même commit.
            explications = getattr(mod, "EXPLICATION", None) or {}
            for k in mod.KPIS:
                exp = explications.get(k.get("key")) if isinstance(explications, dict) else None
                if isinstance(exp, dict) and exp and "explication" not in k:
                    k["explication"] = exp
            # Les SOURCES : ce que le module lit, posé sur chacun de ses KPI —
            # c'est ce qui borne qui le voit. Une déclaration illisible est
            # une erreur du module, comme un placement faux.
            for msg in visibilite_core.attacher(mod.KPIS, getattr(mod, "SOURCES", None)):
                erreurs.append("%s: SOURCES : %s" % (nom, msg))
            charges = []
            for rang, k in enumerate(mod.KPIS, 1):
                cle = k.get("key")
                if isinstance(cle, str) and cle.lower().startswith(PREFIXE_RESERVE):
                    ecartees.add(cle)
                    erreurs.append(
                        "%s: clé réservée : %s commence par %s, le préfixe des KPI en SQL — à "
                        "faire : renomme-la (ce KPI n'est pas chargé : son cache, son "
                        "historique et ses notes se mêleraient à ceux d'un KPI en SQL)"
                        % (nom, cle, PREFIXE_RESERVE))
                elif not isinstance(cle, str) or not _CLE_MODULE.fullmatch(cle):
                    if isinstance(cle, str):
                        ecartees.add(cle)
                    erreurs.append(
                        "%s: clé invalide : celle du KPI n° %d du module — à faire : écris-la en "
                        "minuscules sans accent, en chiffres et _ (%s) ; la base méta confond la "
                        "casse, les accents et la pleine chasse, et deux clés s'y mêleraient (ce "
                        "KPI n'est pas chargé)" % (nom, rang, CLE_MODULE_RX))
                else:
                    # La période : posée sur la carte, pour le socle et le MCP
                    # (`/api/meta` → `kpis[].periode`).
                    mode, refus = periode_du_kpi(k)
                    if refus:
                        erreurs.append("%s: KPI n° %d : %s" % (nom, rang, refus))
                    if mode:
                        k["periode"] = mode
                    else:
                        k.pop("periode", None)
                    # La largeur : posée sur la carte, servie par `/api/meta`
                    # (`kpis[].largeur`) ; illisible, elle se dit et se tait.
                    largeur, refus = largeur_du_kpi(k)
                    if refus:
                        erreurs.append("%s: KPI n° %d : %s" % (nom, rang, refus))
                    if largeur:
                        k["largeur"] = largeur
                    else:
                        k.pop("largeur", None)
                    charges.append(k)
            kpis.extend(charges)
            notes.update(getattr(mod, "TAB_NOTES", {}))
            for frag in getattr(mod, "PLACEMENT", ()) or ():
                fragments.append((i_mod, frag))
        except Exception as e:  # noqa: BLE001
            erreurs.append("%s: %s: %s" % (nom, type(e).__name__, e))

    vues = set()
    for k in kpis:
        if k["key"] in vues:
            erreurs.append("clé dupliquée : %s" % k["key"])
        vues.add(k["key"])

    if layout or fragments:
        table = assembler(layout, fragments)
        pos = placement(table)
        for k in kpis:
            p = pos.get(k["key"])
            if p:
                k["tab"], k["order"], k["section"], k["subtab"] = p
            else:
                erreurs.append("clé sans placement (ni PLACEMENT du module, "
                               "ni LAYOUT) : %s" % k["key"])
        for cle in pos:
            # Une clé écartée est déjà dite : pas une seconde erreur pour elle.
            if cle not in vues and cle not in ecartees:
                erreurs.append("clé placée mais sans KPI : %s" % cle)
        for cle, places in placements_doubles(table):
            if cle in ecartees:
                continue
            lieux = ["« %s »%s › « %s »" % (tab, " › « %s »" % subtab if subtab else "", section)
                     for tab, subtab, section in places]
            erreurs.append(
                "clé placée %d fois : %s — %s ; à faire : n'en garde qu'une place (la carte "
                "ne s'affiche qu'à la dernière)" % (len(places), cle, ", puis ".join(lieux)))
        for t in tabs:
            if t[0] not in table:
                erreurs.append(
                    "l'onglet « %s » n'a aucun groupe déclaré : il "
                    "s'afficherait VIDE." % t[0])

    erreurs.extend(controler_portes(portes, tabs, outils))
    # La question d'un onglet (le troisième élément de TABS) : une phrase non
    # vide ; `None` vaut l'absence. Toute autre valeur — une chaîne vide ou
    # blanche comprise — se dit, comme un élément de plus : sans ce mot, elle
    # serait ignorée sans bruit.
    for t in tabs:
        if len(t) > 2 and t[2] is not None and question_d_onglet(t) is None:
            erreurs.append(
                "l'onglet « %s » : sa question (le troisième élément de TABS) n'est "
                "pas une phrase — elle est ignorée" % t[0])
        if len(t) > 3:
            erreurs.append(
                "l'onglet « %s » : TABS déclare (clé, libellé) ou (clé, libellé, "
                "question) — ce qui suit la question est ignoré" % t[0])
    # L'ordre rendu suit celui de TABS, pas l'alphabet des clés d'onglets :
    # ce qu'on déclare comme navigation est ce qu'on obtient comme liste, à
    # l'écran, au MCP et au pré-calcul.
    rang = {t[0]: i for i, t in enumerate(tabs)}
    kpis.sort(key=lambda k: (rang.get(k.get("tab"), len(rang)),
                             k.get("order") or 0, k["key"]))
    return kpis, erreurs, notes, list(portes), list(outils)


def bornees(entrees, onglets):
    """Des portes ou des outils à la forme servie (`declarations_meta`),
    bornés aux `onglets` qu'un lecteur voit : chaque entrée ne garde que ses
    onglets vus, et une entrée qui n'en garde aucun tombe — un onglet que le
    lecteur ne voit pas y trahirait son existence. Une liste
    d'onglets illisible ne garde rien. Rend des copies : les déclarations ne
    changent pas. `/api/meta` les sert."""
    servies = []
    for e in entrees or ():
        tabs = e.get("tabs") if isinstance(e, dict) else None
        tabs = [t for t in tabs if isinstance(t, str) and t in onglets] \
            if isinstance(tabs, (list, tuple)) else []
        if tabs:
            servies.append(dict(e, tabs=tabs))
    return servies


def variantes_vues(variantes, cles):
    """Des variantes à la forme servie, bornées aux KPI (`cles`) qu'un lecteur
    voit : une option dont il ne voit aucune carte lui dirait qu'elle existe.
    Un motif illisible ne garde rien. Rend des copies, comme `bornees`."""
    servies = []
    for v in variantes or ():
        try:
            trouvees = [re.search(v["pattern"], c) for c in cles]
            vues = {m.group(1) for m in trouvees if m}
            options = [o for o in v.get("options") or () if o[0] in vues]
        except (re.error, LookupError, TypeError, AttributeError):
            continue
        if options:
            servies.append(dict(v, options=options))
    return servies


def declarations_meta(portes=(), outils=(), variantes=(), couloirs=None):
    """Les déclarations du registre, à la forme que le châssis consomme.

    Chaque serveur les sérialise de la même façon (docs/method/methode.md,
    § 6). L'instance écrit :
        **registry_core.declarations_meta(PORTES, OUTILS, VARIANTES, COULOIRS)
    """
    return {
        "portes": [dict({"key": p[0], "label": p[1], "question": p[2], "tabs": p[3]},
                        **({"groupe": groupe_de(p)} if groupe_de(p) else {}))
                   for p in portes],
        "outils": [{"key": o[0], "label": o[1], "question": o[2], "tabs": o[3]}
                   for o in outils],
        "variantes": list(variantes or []),
        "couloirs": dict(couloirs or {}),
    }
