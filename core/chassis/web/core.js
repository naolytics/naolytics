/* Mécanisme générique du dashboard — piloté par /api/meta. Ce fichier ne
   connaît aucune carte métier : les cartes s'enregistrent depuis app.js via
   registerCard(), et les points de couture (filtres de cartes, branchements
   d'init, message d'échec de démarrage) se règlent par les hooks déclarés
   plus bas. Chargé AVANT app.js — tout est en script global. */
/* ── LES JETONS — le châssis ne connaît AUCUNE couleur ───────────────────
   Des couleurs en constantes peindraient toutes les instances aux couleurs
   d'une seule, et rendraient les axes illisibles en thème SOMBRE. Le moteur
   LIT donc les jetons calculés du CSS ; il n'en définit aucun.

   La résolution est PARESSEUSE et mémoïsée : au chargement du script, la
   feuille de style peut ne pas être appliquée. Les valeurs de repli ne sont
   pas une marque — ce sont des neutres, pour qu'une instance qui n'a rien
   déclaré reste lisible au lieu d'emprunter l'identité d'une autre. */
const JETONS_REPLI = {
  texte: '#09090B', muted: '#71717A', grille: '#E4E4E7',
  panel: '#FFFFFF', panel2: '#F4F4F5', bg: '#FAFAFA', border: '#E4E4E7',
  accent: '#18181B', good: '#16A34A', warn: '#D97706', bad: '#DC2626',
  series: ['#3B82F6', '#F97316', '#8B5CF6', '#14B8A6',
           '#EC4899', '#EF4444', '#EAB308', '#22C55E'],
};
let _jetons = null;
/* La police des graphiques, faute de `--police` : la pile du système (un
   canvas ne lit pas la feuille de style, il faut la lui dire). */
const POLICE_REPLI = 'ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif';

function jetons() {
  if (_jetons) return _jetons;
  const cs = getComputedStyle(document.documentElement);
  // Un jeton dérivé par color-mix() n'est pas résolu par getComputedStyle, et
  // Chart.js ne le lirait pas : il prend le repli (un alias pur, var(--x), l'est).
  const lire = (nom, repli) => {
    const v = cs.getPropertyValue(nom).trim();
    return v && !/^color-mix\(/i.test(v) ? v : repli;
  };
  const series = [];
  for (let i = 1; i <= 8; i++) {
    const v = cs.getPropertyValue(`--serie-${i}`).trim();
    if (v) series.push(v);
  }
  _jetons = {
    texte: lire('--text', JETONS_REPLI.texte),
    muted: lire('--muted', JETONS_REPLI.muted),
    grille: lire('--grille', lire('--border', JETONS_REPLI.grille)),
    panel: lire('--panel', JETONS_REPLI.panel),
    panel2: lire('--panel2', JETONS_REPLI.panel2),
    bg: lire('--bg', JETONS_REPLI.bg),
    border: lire('--border', JETONS_REPLI.border),
    accent: lire('--accent', JETONS_REPLI.accent),
    good: lire('--good', JETONS_REPLI.good),
    warn: lire('--warn', JETONS_REPLI.warn),
    bad: lire('--bad', JETONS_REPLI.bad),
    series: series.length ? series : JETONS_REPLI.series,
    texte2: lire('--texte-2', lire('--text', JETONS_REPLI.texte)),
    police: lire('--police', POLICE_REPLI),
  };
  return _jetons;
}

/* Le thème peut changer sans rechargement (l'apparence choisie dans le
   menu du compte, le système qui passe en sombre le soir) : on oublie la
   mémoïsation, et les graphes se redessinent (voir L'APPARENCE). */
function oublierJetons() { _jetons = null; }
if (window.matchMedia) {
  try {
    window.matchMedia('(prefers-color-scheme: dark)')
      .addEventListener('change', () => quandLeSystemeChange());
  } catch (_e) { /* navigateur ancien : le repli suffit */ }
}

function serie(i) {
  const s = jetons().series;
  return s[i % s.length];
}
let META = null;
let currentTab = null;
let currentSubtab = null;
const charts = {};
// Onglets « vivants » (temps quasi réel) : chargés en ?refresh=1 — une fenêtre
// glissante servie depuis le cache afficherait des heures périmées — puis
// auto-rafraîchis tant que l'onglet reste ouvert.
let LIVE_TABS = [];   // onglets « vivants » — configurés par app.js (configureLive)
const LIVE_REFRESH_MS = 120000;
let liveTimer = null;

/* Cartes qui ne DOIVENT jamais être servies depuis le cache, où qu'elles soient.
   La carte du voyant dit justement quelles charges sont périmées : la servir
   depuis le cache serait le bug qu'elle dénonce. */
let LIVE_KPIS = [];   // KPI toujours recalculés — configurés par app.js
function configureLive(tabs, kpis) { LIVE_TABS = tabs || []; LIVE_KPIS = kpis || []; }

/* Le voyant « le code a bougé, l'écran non » lit la carte que l'instance
   désigne (configureVoyant, depuis app.js) : le châssis ne connaît aucune clé.
   Sans déclaration, pas de voyant. */
let VOYANT_KPI = null;
function configureVoyant(cle) { VOYANT_KPI = cle || null; }

/* Voyant « le code a bougé, l'écran non ». Rempli par `chargerVoyant()` au
   démarrage puis après chaque recalcul ; consommé par le bandeau, par la carte
   du voyant, et par le marquage des cartes concernées. */
const PERIMEES = new Set();

/* ─── Points de couture avec l'application ──────────────────────────────────
   Le mécanisme ne connaît aucune carte métier ; l'application fournit ici ce
   qui lui appartient :
   · registerCard(type, fn, options) — le renderer d'un type de carte. fn
     reçoit (el, d, key, grand) ; `key` est la clé du GRAPHE (`kpi_…` dans
     le panneau, `pres_…` en présentation), pas celle du KPI. Le
     châssis n'échappe pas ce que fn pose : un texte lu en base y passe
     par `escHtml`.
     Prioritaire sur les types génériques intégrés, comme l'était la chaîne
     de dispatch d'origine (voir renderPar). `options` (facultatif) :
       largeur — 3 | 4 | 6 | 8 | 12 colonnes de la grille : la place que le
         type prend par défaut (poserCartes la pose en `data-largeur`) ;
       depliee — 'rendu' : le panneau du chiffre rend le type en entier même
         quand la charge porte une `value` (un compte, une cascade) ; sans
         elle, une charge à `value` monte en chiffre seul dans l'en-tête.
     Un ré-enregistrement sans options garde celles connues : une instance
     qui remplace le rendu d'un type du core en garde la place.
     Un gestionnaire écrit dans le HTML (`onclick="…"`) ne tourne pas : passer
     par `addEventListener`. Un script d'une autre adresse se déclare dans
     `web/index.html`.
   · registerKpiFilter(fn) — un filtre de la liste des cartes d'un onglet.
     fn reçoit (kpis, conteneur, tabKey), peut poser sa barre de contrôles
     dans le conteneur, et renvoie la liste retenue.
   · registerInitHook(fn) — un branchement exécuté à la fin d'init(), une
     fois META chargé (boutons d'en-tête propres à l'application).
   · bootErrorHtml(e) — le message affiché quand /api/meta échoue ; une
     application qui a ses propres liens de secours pose le sien. Une note
     `.tab-note` (un bandeau flex) : son texte dans UN bloc
     `.tab-note-texte`, l'icône `.tab-note-ic` facultative avant.
   · MAIN_SYNC_KEY — la clé, dans META.syncs, de la synchro affichée en
     « synchro prod » dans la ligne de contexte.
   · configureVoyant(cle) — la carte qui dit quelles charges sont périmées
     (poste de développement) ; sans elle, pas de voyant. */
const CARD_RENDERERS = {};
const CARD_OPTIONS = {};
function registerCard(type, fn, options) {
  CARD_RENDERERS[type] = fn;
  if (options && typeof options === 'object') {
    CARD_OPTIONS[type] = Object.assign({}, CARD_OPTIONS[type], options);
  }
}
/* Les largeurs permises : celles que la grille de 12 colonnes partage sans
   reste (un quart, un tiers, une moitié, deux tiers, tout). Une autre
   valeur se tait — la carte garde la largeur de son type. */
const LARGEURS_CARTE = [3, 4, 6, 8, 12];
/* Les types intégrés à renderPar n'ont pas d'enregistrement qui porterait
   leur largeur : elle se déclare ici, comme celle d'un type enregistré. */
const LARGEURS_DES_TYPES = { scalar: 3, table: 12, onglets: 12, fraicheur_cache: 12 };
function largeurCarte(k) {
  const declaree = Number(k && k.largeur);
  if (LARGEURS_CARTE.includes(declaree)) return declaree;
  const parType = Number(((k && CARD_OPTIONS[k.type]) || {}).largeur || (k && LARGEURS_DES_TYPES[k.type]));
  return LARGEURS_CARTE.includes(parType) ? parType : null;
}
const KPI_FILTERS = [];
function registerKpiFilter(fn) { KPI_FILTERS.push(fn); }
const INIT_HOOKS = [];
function registerInitHook(fn) { INIT_HOOKS.push(fn); }
/* La note est un bandeau flex (`.tab-note`) : son texte vit dans UN bloc,
   `.tab-note-texte` — posé directement dans le bandeau, chaque élément et
   chaque morceau de texte en devenait une colonne. Quoi faire d'abord ; la
   cause et les commandes du poste sont repliées, pour l'agent. Le texte de
   l'erreur s'échappe : il cite une URL et un statut, jamais du HTML. */
let bootErrorHtml = (e) => `<div class="tab-note" style="grid-column: span 12">
  <span class="tab-note-ic" aria-hidden="true">${svgIcone('alerte')}</span>
  <div class="tab-note-texte"><strong>Le cockpit n’a pas pu démarrer.</strong> Rechargez la page dans quelques minutes.
    Si cela dure, prévenez la personne qui maintient l’installation.
    <details class="detail-technique"><summary>Voir le détail</summary>
      <p><code>${escHtml((e && e.message) || e)}</code></p>
      <p>Sur l’ordinateur de l’installation : <code>.venv/bin/python -m bi.server</code> lance le cockpit,
        <code>python3 demo/construire.py</code> reconstruit la base de démonstration, et
        <code>.venv/bin/python -m core.secret tester BI_DATABASE_URL</code> essaie la connexion à la base.</p>
    </details></div></div>`;
let MAIN_SYNC_KEY = null;

/* ── LES VUES DU COCKPIT — des pages du châssis, pas des onglets ─────────
   Le menu montre l'entreprise : ses entrées sont celles de l'instance,
   à l'image de son organisation. Le châssis n'y ajoute que « Règles et
   cap » (la doctrine de l'instance, lisible), « Demandes » et, dès qu'il porte
   une carte, « Mon espace ». Le serveur dit lesquelles existent (`/api/meta`
   → `vues`) ; chaque page se nourrit seule de sa route. Leur rendu vit
   dans cards.js (`registerVue`) : ce fichier ne fait que l'aiguillage,
   comme pour les cartes.

   Les clés sont RÉSERVÉES dans le hash (`#doctrine`, `#demandes`, `#espace`,
   et trois clés sans page) — mais un onglet d'instance qui porterait déjà l'une
   d'elles garde sa place : une instance en production doit se lire comme
   avant, la page du châssis s'efface et le dit en console. Sans `vues` (un
   serveur qui ne le sert pas), aucune entrée n'apparaît.

   « Mon espace » (`#espace`) : les cartes qu'un compte épingle, rendues
   comme celles d'un onglet (poserCartes, brancherCartes, chargerKpis). Le
   serveur l'annonce pour tout compte connecté (`vues.espace`) — le geste
   d'épingler en a besoin, Mon espace vide compris ; le menu ne le montre
   qu'une fois qu'il porte une carte (majEntreeEspace), et il devient alors
   la page d'arrivée (pageDeDepart).

   « Mon compte » (`#compte`, tout compte), « Données » (`#donnees`, qui fait
   évoluer la BI) et l'administration (`#admin`, un superadmin) sont des
   pages HORS DU MENU (`horsNav`) : le menu du compte les ouvre.
   L'administration
   porte des onglets, « Données » une sous-page par table, « Demandes » une par
   demande (`onglets`) : ce qui est ouvert vit dans le hash, `#admin/<onglet>`,
   `#donnees/<table>`, `#demandes/<numéro>` (decouperHash). Leur rendu vit dans
   ce fichier (« MON COMPTE », « L'ADMINISTRATION », « LES DONNÉES »,
   « LES DEMANDES »). */
const VUES_RESERVEES = [
  { cle: 'espace', label: 'Mon espace' },
  { cle: 'doctrine', label: 'Règles et cap' },
  { cle: 'demandes', label: 'Demandes', onglets: true },
  // Trois clés réservées sans page (`retiree`), jamais servies : un lien
  // qui les vise retombe sur la page de départ, et l'adresse le dit, au lieu
  // d'ouvrir un plateau vide. Un onglet d'instance peut en prendre une,
  // comme toute autre.
  { cle: 'accueil', retiree: true, horsNav: true },
  { cle: 'capot', retiree: true, horsNav: true },
  { cle: 'installation', retiree: true, horsNav: true },
  { cle: 'compte', label: 'Mon compte', horsNav: true },
  { cle: 'donnees', label: 'Données', horsNav: true, onglets: true },
  { cle: 'admin', label: 'Administration', horsNav: true, onglets: true },
];
const RENDUS_VUES = {};
function registerVue(cle, fn) { RENDUS_VUES[cle] = fn; }

/* Un hash → la page et son onglet : `admin/journal` → {cle: 'admin', sous:
   'journal'} pour une page réservée qui porte des onglets ; tout autre hash
   reste entier ({cle: hash, sous: null}) — un onglet d'instance garde sa
   clé telle quelle, même si elle contient une barre oblique. */
function decouperHash(h) {
  const brut = typeof h === 'string' ? h : '';
  const i = brut.indexOf('/');
  if (i > 0) {
    const cle = brut.slice(0, i);
    if (VUES_RESERVEES.some((v) => v.cle === cle && v.onglets) && !ongletDInstance(cle)) {
      return { cle, sous: brut.slice(i + 1) || null };
    }
  }
  return { cle: brut, sous: null };
}

function ongletDInstance(cle) {
  return !!(META && (META.tabs || []).some((t) => t.key === cle));
}

/* Une clé réservée que l'instance n'a pas prise pour un de ses onglets. */
function estVueReservee(cle) {
  return VUES_RESERVEES.some((v) => v.cle === cle) && !ongletDInstance(cle);
}

/* La page existe : sa clé en a une (pas `retiree`), le serveur l'annonce,
   un rendu est enregistré, et aucun onglet d'instance ne porte sa clé. */
function vueActive(cle) {
  const vues = (META && META.vues && typeof META.vues === 'object') ? META.vues : {};
  const v = VUES_RESERVEES.find((x) => x.cle === cle);
  return !!v && !v.retiree && estVueReservee(cle) && vues[cle] === true
    && typeof RENDUS_VUES[cle] === 'function';
}

/* Aller à une page ou à un onglet depuis un lien DANS une page : même geste
   que la navigation (le hash suit, la page se rend), sans recharger. */
function allerVers(cle) {
  if (!cle) return;
  fermerPopovers();
  location.hash = cle;
  showTab(cle);
  if (typeof window.scrollTo === 'function') window.scrollTo(0, 0);
}

/* L'atterrissage : le hash s'il désigne une page active, un tableau
   (`#tdb-<id>`, même sans onglet : sa page dit s'il n'est pas lisible) ou un
   onglet (même inconnu : un onglet vide ne casse rien) ; sinon « Mon
   espace » quand il porte une carte — la page que le compte s'est
   composée —, sinon le premier onglet. `null` : ni
   page ni onglet — le profil ne voit rien, init() le dit. Une clé réservée
   dont la page n'est pas servie ne mène nulle part : on retombe sur le
   départ par défaut plutôt que sur une page vide — et l'adresse le dit. */
function pageDeDepart() {
  const voulu = (typeof location !== 'undefined' && location.hash) ? location.hash.slice(1) : '';
  const onglets = (META && META.tabs) || [];
  // `#admin/journal` : la page et son onglet (showTab les découpe).
  const page = voulu ? decouperHash(voulu).cle : '';
  if (voulu && vueActive(page)) return voulu;
  if (voulu && estTableau(voulu)) return voulu;
  if (voulu && !estVueReservee(page) && onglets.length) return voulu;
  const depart = (vueActive('espace') && cartesEspace().length && 'espace')
    || (onglets.length ? onglets[0].key : null);
  /* `#admin/comptes` d'un compte qui n'est pas superadmin : la page n'est
     pas servie, on retombe au départ — et l'adresse dit la page servie
     (sans entrée d'historique, sans hashchange), comme un onglet inconnu
     de l'administration : sinon un retour arrière y ramenait l'adresse
     réservée sous une autre page, et le lien se recopiait tel quel. */
  if (voulu && estVueReservee(page) && depart && typeof history !== 'undefined' && history
      && typeof history.replaceState === 'function') {
    history.replaceState(history.state, '', `#${depart}`);
  }
  return depart;
}

/* Précédent / suivant du navigateur : le hash change, la page suit. Les
   liens du châssis posent le hash PUIS rendent — à l'arrivée de
   l'événement, la page est déjà la bonne et rien ne se refait. Un hash
   vide, c'est l'entrée d'atterrissage (init() rend le départ sans écrire
   de hash) : on y revient, sinon « précédent » jusqu'à `/` laisserait
   l'ancienne page sous une adresse qui ne la nomme plus. Un hash qui ne
   désigne ni une page servie ni un onglet connu ne déplace rien. */
function suivreLeHash() {
  const cle = (typeof location !== 'undefined' && location.hash) ? location.hash.slice(1) : '';
  if (!META) return;
  const cible = cle || pageDeDepart();
  const d = decouperHash(cible || '');
  // D'une table, d'une demande à la liste (`#donnees/<table>`, puis `#donnees`), la clé ne change pas : la page, si.
  const retour = ['donnees', 'demandes'].includes(d.cle) && d.sous === null && !!currentSubtab && vueActive(d.cle);
  if (!cible || (cible === currentTab && !retour)) return;
  // Une page à onglets : déjà ouverte sur cet onglet (le geste qui a posé le
  // hash l'a rendue), rien à refaire.
  if (d.sous !== null && d.cle === currentTab && d.sous === currentSubtab) return;
  if (vueActive(d.cle) || estTableau(cible)
      || (!estVueReservee(cible) && (META.tabs || []).some((t) => t.key === cible))) showTab(cible);
}

/* ── LES TABLEAUX ET « MON ESPACE » — les clés et l'état ─────────────────
   Un TABLEAU nomme des cartes existantes (des clés de KPI), dans un ordre,
   sous un titre ; il vit dans la base méta, à son propriétaire. Trois
   portées : personnel (son propriétaire seul), partagé (tout compte),
   officiel (tout compte ; il engage toute l'entreprise, ou un domaine, et
   toutes ses cartes sont validées — le serveur le vérifie à chaque lecture :
   `engage`, ou « Officiel · suspendu » et ses raisons). « Mon espace » est le tableau
   personnel où un compte épingle ses cartes. Le serveur ne sert jamais que
   les cartes que le LECTEUR voit, et COMPTE les autres : la page ne nomme
   rien de plus ; le tableau d'un autre dont il ne voit aucune carte ne lui
   est pas servi du tout.

   Un tableau s'ouvre sous `#tdb-<id>` — un préfixe distinct : `board` est
   déjà un type de carte, `tableau` une vue du panneau d'un chiffre. `/api/meta`
   en donne la liste (`tableaux` : id, titre, portée, et `engage` d'un
   officiel) et les cartes de Mon espace (`espace.cartes`) ; la page d'un
   tableau relit `/api/tableaux`. Chaque écriture renvoie la `version` lue :
   le serveur n'écrit pas par-dessus ce que la page n'a pas vu (409). */
const PREFIXE_TABLEAU = 'tdb-';
// Les libellés du moteur (tableaux_core.LIBELLES_PORTEES), et l'ordre de sa liste.
const LIBELLES_PORTEES = { personnel: 'Personnel', partage: 'Partagé', officiel: 'Officiel' };
const RANG_PORTEE = { officiel: 0, partage: 1, personnel: 2 };
// Ce qu'un titre montre : il se lit de tout compte qui voit UNE carte du tableau, et de tout superadmin (il modère).
const TITRE_LU_DE_TOUS = 'Toute personne qui voit une de ses cartes peut lire ce titre, et tout superadmin '
  + 'aussi : n’y mettez ni chiffre ni nom.';
// Pourquoi des cartes ne se jugent pas : le serveur ne sait pas les montrer, ni les dire hors du profil.
const SANS_VERDICT = 'vos droits n’ont pas pu être vérifiés, ou une table calculée attend la décision d’un superadmin';
// Ce qu'on fait alors, après la phrase qui le dit.
const FAIRE_SANS_VERDICT = 'Réessayez dans quelques minutes. Si cela dure, demandez à un superadmin.';
/* Des tableaux d'autres comptes retenus faute de verdict (`tableaux_mesure` de
   /api/meta, `mesure` de /api/tableaux) : la liste le dit — un booléen, jamais un
   nombre ni un titre. */
const TABLEAUX_RETENUS = `Certains tableaux ne s’affichent pas pour l’instant : ${SANS_VERDICT}. ${FAIRE_SANS_VERDICT}`;

/* Le numéro d'un tableau dans sa clé de hash, ou null. Seize chiffres au
   plus, et un entier SÛR : Number.MAX_SAFE_INTEGER (9007199254740991) en a
   seize — au-delà, un numéro ne se représente plus exactement, et deux
   hashs différents désigneraient le même tableau. */
function idDeTableau(cle) {
  const m = /^tdb-([1-9]\d{0,15})$/.exec(typeof cle === 'string' ? cle : '');
  const n = m ? Number(m[1]) : NaN;
  return Number.isSafeInteger(n) ? n : null;
}

function cleDeTableau(id) { return `${PREFIXE_TABLEAU}${id}`; }

/* Une clé de tableau que l'instance n'a pas prise pour un de ses onglets
   (comme une clé réservée : l'onglet d'instance garde sa place). */
function estTableau(cle) {
  return idDeTableau(cle) !== null && !ongletDInstance(cle);
}

/* Un tableau tel que le menu le connaît : {id, titre, portee}, et pour un
   officiel `engage` — vrai seulement quand le serveur le dit (sa lecture
   l'a vérifié) : sinon il est suspendu. La forme se relit telle quelle
   (META.tableaux la garde : retenirTableau, synchroniserTableaux) — ou
   null pour une entrée illisible. La portée inconnue vaut personnel. */
function tableauDeMeta(t) {
  if (!t || typeof t !== 'object' || Array.isArray(t)) return null;
  const id = typeof t.id === 'number' || typeof t.id === 'string' ? Number(t.id) : NaN;
  if (!Number.isSafeInteger(id) || id < 1) return null;
  const titre = typeof t.titre === 'string' ? t.titre.trim() : '';
  const portee = Object.prototype.hasOwnProperty.call(LIBELLES_PORTEES, t.portee) ? t.portee : 'personnel';
  return portee === 'officiel' ? { id, titre, portee, engage: t.engage === true } : { id, titre, portee };
}

// Officiels, puis partagés, puis personnels ; par titre dans chaque portée (l'ordre du moteur).
function trierTableaux(liste) {
  return liste.slice().sort((a, b) => RANG_PORTEE[a.portee] - RANG_PORTEE[b.portee]
    || a.titre.localeCompare(b.titre, 'fr', { sensitivity: 'base' }) || a.id - b.id);
}

// Les tableaux que `/api/meta` annonce au lecteur (sans `tableaux` : aucun).
function tableauxDeMeta() {
  const liste = META && Array.isArray(META.tableaux) ? META.tableaux : [];
  const vus = [];
  for (const brut of liste) {
    const t = tableauDeMeta(brut);
    if (t && !vus.some((x) => x.id === t.id)) vus.push(t);
  }
  return vus;
}

// Les cartes de Mon espace que le lecteur voit, dans leur ordre.
function cartesEspace() {
  const E = META && META.espace && typeof META.espace === 'object' ? META.espace : null;
  return E && Array.isArray(E.cartes) ? E.cartes.filter((c) => typeof c === 'string' && c) : [];
}

// Mon espace existe pour ce lecteur : un compte connecté, et la page servie.
function espaceServi() { return vueActive('espace'); }

function dansEspace(cle) { return cartesEspace().includes(cle); }

function libelleEspace(cle) { return dansEspace(cle) ? 'Retirer de Mon espace' : 'Ajouter à Mon espace'; }

/* En démonstration, CHAQUE chiffre porte sa marque : une carte copiée dans
   une diapositive ou projetée en réunion ne doit jamais passer pour un
   chiffre réel. Hors démonstration, rien. */
function badgeExemple() {
  return META && META.demo === true
    ? '<span class="badge-etat badge-exemple" title="Chiffre inventé pour la démonstration : '
      + 'le vrai s’affiche quand les sources sont branchées">Exemple</span>'
    : '';
}

// Quoi faire quand une page ne vient pas : la même phrase partout.
const RECHARGER = 'Rechargez la page dans quelques minutes. Si cela dure, prévenez la personne qui maintient '
  + 'l’installation.';

/* Un message technique (de la base, du serveur, du navigateur), replié : il
   sert à qui répare, pas à qui lit. C'est du TEXTE, échappé ici. */
function detailTechnique(brut) {
  return brut ? `<details class="detail-technique"><summary>Voir le détail</summary><p>${escHtml(brut)}</p></details>` : '';
}

/* Une page qui n'a pas pu se rendre le DIT, avec quoi faire et sa cause
   repliée — et seulement si l'on est encore dessus : une réponse tardive
   n'écrase pas la page qu'on a ouverte entre-temps. */
function vueEnPanne(board, cle, e) {
  console.warn(`page ${cle} :`, e);
  if (currentTab !== cle || !board) return;
  board.innerHTML = `<div class="tab-note" style="grid-column: span 12"><div class="tab-note-texte">
    <strong>Cette page n’a pas pu s’afficher.</strong> ${RECHARGER}${
  detailTechnique((e && e.message) || e)}</div></div>`;
}

const $ = (sel) => document.querySelector(sel);

async function jget(url, opts) {
  const r = await fetch(url, opts);
  if (!r.ok) {
    const e = new Error(`${r.status} ${url}`);
    e.status = r.status;   // 401 : les comptes sont la porte, et personne n'est entré
    // Ce que le serveur dit du refus (`error`, ou `detail`) : du TEXTE, que
    // l'appelant échappe s'il l'affiche — un 503 « calcul en cours » ne se
    // lit pas comme un 503 « base muette ».
    // La version d'un KPI en SQL dont le refus ne porte pas de charge (un 503
    // « calcul en cours ») : `empreinte`, que lit canonEnEchec.
    try {
      const corps = await r.json();
      const dit = corps && (corps.error || corps.detail);
      if (typeof dit === 'string') e.erreur = dit;
      if (corps && typeof corps.empreinte === 'string') e.empreinte = corps.empreinte;
      // 402 : la licence arrête le cockpit — l'écran de licence, une fois (signalerLicenceBloquee).
      if (refusDeLicence(r.status, corps)) {
        e.licence = corps.licence;
        signalerLicenceBloquee(corps.licence);
      }
    } catch (_x) { /* pas de JSON : le statut suffit */ }
    throw e;
  }
  return r.json();
}

/* ── La connexion — les comptes sont la porte, toujours ─────────────────
   /api/meta répond 401 : la page reste nue derrière un écran plein
   (#connexion). Lequel ? GET /api/premier-compte le dit (route publique) :
   · `possible` — la page est ouverte sur le poste de l'installation et
     aucun compte n'existe : « Créer le premier compte » ;
   · `aucun_compte` sans `possible` — aucun compte, mais la page est
     ouverte ailleurs (le cockpit en ligne) : la phrase du serveur, qui dit
     que le lien d'ouverture y mène (afficherOuverture, quand l'adresse en
     porte le code) ;
   · sinon — des comptes existent, ou l'état ne se lit pas : la connexion ;
     une base méta muette (`aucun_compte` null) y pose la phrase du serveur,
     qui dit la panne avant qu'on tape un mot de passe ;
   · au-delà de CONNEXION_ATTENTE_MS sans réponse, la connexion aussi, avec
     cette même phrase : /api/meta vient de répondre, seule la base manque.
   Un email, un mot de passe, POST /api/session pose le cookie de session ;
   la page se recharge et repart avec un compte. Le message d'échec est
   celui du serveur — il ne dit pas lequel des deux manque. */
const CONNEXION_ATTENTE_MS = 5000;
const BASE_MUETTE = 'La base du cockpit ne répond pas. Réessayez dans quelques minutes.';

async function afficherConnexion() {
  let etat = null;
  let delai;
  const tropLong = new Promise((ok) => {
    delai = setTimeout(() => ok({ ok: true, data: { aucun_compte: null, raison: BASE_MUETTE } }), CONNEXION_ATTENTE_MS);
  });
  try {
    const r = await Promise.race([jfetch('/api/premier-compte'), tropLong]);
    if (r.ok && r.data && typeof r.data === 'object') etat = r.data;
  } catch (_e) { /* le serveur ne répond pas : la connexion le dira à l'envoi */ }
  clearTimeout(delai);
  if (etat && etat.possible === true) { afficherPremierCompte(etat); return; }
  if (etat && etat.aucun_compte === true) { afficherPremierCompteAilleurs(etat); return; }
  afficherFormulaireConnexion(etat && etat.aucun_compte === null && typeof etat.raison === 'string'
    ? etat.raison : undefined);
}

/* L'écran plein, vide, à la place de celui d'avant. La marque de
   l'instance (son logo, ou le monogramme et le nom de la coquille) n'est
   pas écrite ici : poserMarque l'a posée en propriétés de <body>, et la
   feuille la dessine en tête de #connexion (::before / ::after) — les
   trois écrans (connexion, premier compte, activation) la portent ainsi
   une seule fois, sans connaître aucune adresse de logo. */
function ecranConnexion() {
  const ancien = document.getElementById('connexion');
  if (ancien) ancien.remove();
  const bloc = document.createElement('div');
  bloc.id = 'connexion';
  document.body.appendChild(bloc);
  return bloc;
}

/* Aucun compte, et la page n'est ouverte ni sur le poste ni par le lien
   d'ouverture : rien ne se crée d'ici. La phrase est celle du serveur
   (escHtml), elle dit quoi demander. */
function afficherPremierCompteAilleurs(etat) {
  const bloc = ecranConnexion();
  bloc.innerHTML = `<form>
    <h1>Aucun compte pour l’instant</h1>
    <p class="premier-ailleurs">${escHtml(etat.raison
      || 'le premier compte se crée avec le lien d’ouverture, que la personne qui installe obtient sur son ordinateur')}</p>
    <button type="button" class="premier-reessayer">Réessayer</button></form>`;
  const b = bloc.querySelector('.premier-reessayer');
  if (b) b.onclick = () => location.reload();
}

/* « Créer le premier compte » — tant qu'aucun compte n'existe : sur le
   cockpit en ligne par le lien d'ouverture (`code`, gardé en mémoire par
   init()), ou sur le poste, sans code. La personne choisit SON mot de
   passe (deux saisies), et le profil quand l'instance en déclare
   plusieurs ; POST /api/premier-compte ouvre sa session, la page se
   recharge. Un compte né entre-temps (409) : la connexion, avec la phrase
   du serveur. Un lien qui ne vaut plus (404, 410) : la phrase du serveur,
   seule. */
function afficherPremierCompte(etat, code) {
  const bloc = ecranConnexion();
  const attente = document.querySelector('.pilule-attente span');
  if (attente) attente.textContent = 'premier compte';
  const profils = Array.isArray(etat.profils) ? etat.profils.map(String) : [];
  const libelles = (etat.libelles && typeof etat.libelles === 'object') ? etat.libelles : {};
  const choix = profils.length > 1
    ? `<label>Profil<select name="profil">${profils.map((p) => `<option value="${escHtml(p)}">${
      escHtml(libelles[p] && libelles[p] !== p ? `${p} — ${libelles[p]}` : p)}</option>`).join('')}</select></label>`
    : '';
  bloc.innerHTML = `<form autocomplete="on">
    <h1>Créer le premier compte</h1>
    <p>Ce cockpit n’a encore aucun compte. Avec le premier, vous l’administrez : vous créez les autres comptes,
      vous leur donnez un lien pour choisir leur mot de passe, et vous réglez leurs droits. ${code
    ? 'Ce lien sert une seule fois, pendant une heure.'
    : 'Ce compte se crée une seule fois, ici, sur cet ordinateur.'}</p>
    <label>Email<input type="email" name="email" required autocomplete="username" autofocus></label>
    <label>Mot de passe<input type="password" name="mot_de_passe" minlength="12" required
      autocomplete="new-password" placeholder="12 caractères au moins"></label>
    <label>Confirmation<input type="password" name="confirmation" minlength="12" required
      autocomplete="new-password"></label>
    ${choix}
    <div class="erreur" aria-live="polite"></div>
    <button type="submit">Créer le compte et entrer</button></form>`;
  const form = bloc.querySelector('form');
  const erreur = bloc.querySelector('.erreur');
  try { form.email.focus(); } catch (_e) { /* un confort */ }
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const mdp = form.mot_de_passe.value;
    if (mdp.length < 12) { erreur.textContent = 'mot de passe trop court : 12 caractères au moins'; return; }
    if (mdp !== form.confirmation.value) {
      erreur.textContent = 'les deux mots de passe sont différents : retapez la confirmation';
      return;
    }
    const corps = { email: form.email.value.trim(), mot_de_passe: mdp };
    if (form.profil) corps.profil = form.profil.value;
    if (code) corps.code = code;
    const bouton = form.querySelector('button');
    bouton.disabled = true;
    erreur.textContent = '';
    let r;
    try {
      r = await jfetch('/api/premier-compte', { method: 'POST', body: JSON.stringify(corps) });
    } catch (_e) {
      erreur.textContent = SERVEUR_MUET;
      bouton.disabled = false;
      return;
    }
    if (r.ok) { _codeOuverture = null; location.reload(); return; }
    if (r.status === 409) { _codeOuverture = null; afficherFormulaireConnexion(erreurDe(r)); return; }
    if (code && (r.status === 404 || r.status === 410)) { refusOuverture(erreurDe(r)); return; }
    erreur.textContent = erreurDe(r, SERVEUR_MUET);
    bouton.disabled = false;
  };
}

/* ── L'ouverture — le lien du PREMIER compte, sur le cockpit en ligne ────
   La personne qui installe émet le lien depuis son poste ; il porte son
   code dans le FRAGMENT (`/#ouverture=<code>`), que ni le serveur ni un
   proxy ne voient passer. init() le lit AVANT /api/meta, l'efface de
   l'adresse et ne le garde qu'en mémoire (_codeOuverture), comme un lien
   d'activation. `ouverture=` sans dièse : certains navigateurs pilotés
   rendent le hash ainsi. */
function codeOuverture() {
  try {
    const h = (typeof location !== 'undefined' && location && typeof location.hash === 'string')
      ? location.hash : '';
    const m = h.match(/^#?ouverture=(.*)$/);
    if (!m) return null;
    try { return decodeURIComponent(m[1]); } catch (_e) { return m[1]; }
  } catch (_e) {
    return null;
  }
}

let _codeOuverture = null;

/* Un lien d'ouverture qui ne vaut plus : la phrase du serveur, SEULE —
   elle dit pourquoi et quoi faire. */
function refusOuverture(raison) {
  _codeOuverture = null;
  const bloc = ecranConnexion();
  bloc.innerHTML = `<form><h1>Créer le premier compte</h1>
    <p class="activation-raison">${escHtml(raison)}</p>
    <button type="button" class="activation-connexion">Aller à la connexion</button></form>`;
  const b = bloc.querySelector('.activation-connexion');
  if (b) b.onclick = () => location.reload();
}

/* L'écran du lien d'ouverture : POST /api/premier-compte/ouverture dit
   si le lien vaut — et les profils à offrir —, puis le formulaire « Créer
   le premier compte », qui envoie le code avec l'email et le mot de
   passe. */
async function afficherOuverture() {
  const code = _codeOuverture;
  const bloc = ecranConnexion();
  bloc.innerHTML = `<form><h1>Créer le premier compte</h1>
    <p class="activation-qui">Vérification du lien…</p></form>`;
  let etat;
  try {
    etat = await jfetch('/api/premier-compte/ouverture', { method: 'POST', body: JSON.stringify({ code }) });
  } catch (_e) {
    etat = { ok: false, status: 0, data: { error: REESSAYEZ } };
  }
  if (!etat.ok) {
    if (etat.status === 404 || etat.status === 410 || etat.status === 409) { refusOuverture(erreurDe(etat)); return; }
    bloc.innerHTML = `<form><h1>Créer le premier compte</h1>
      <p class="activation-qui">Le lien n’a pas pu être vérifié. ${escHtml(phraseCapitale(erreurDe(etat, REESSAYEZ)))}</p>
      <button type="button" class="activation-reessayer">Réessayer</button></form>`;
    const b = bloc.querySelector('.activation-reessayer');
    if (b) b.onclick = () => afficherOuverture();
    return;
  }
  afficherPremierCompte(etat.data || {}, code);
}

// Avant d'entrer, le serveur ne répond pas : ni statut HTTP, ni mot technique.
const SERVEUR_MUET = 'Le serveur ne répond pas. Réessayez dans quelques minutes.';
// La même, à la suite d'une autre phrase (« Le lien n'a pas pu être vérifié : … »).
const REESSAYEZ = 'le serveur ne répond pas — réessayez dans un instant';
// Une écriture restée sans réponse a pu avoir lieu : la page rechargée le montre, réessayer la ferait peut-être deux fois.
const ECRITURE_MUETTE = 'Le serveur n’a pas répondu. Rechargez la page pour voir si c’est fait.';
// La même quand un texte vient d'être tapé : recharger l'effacerait.
const TEXTE_MUET = 'Le serveur n’a pas répondu. Copiez votre texte, puis rechargez la page pour voir s’il a été enregistré.';
// La même pour un mot de passe : la page rechargée ne dit pas lequel vaut, et réessayer avec l'ancien serait refusé.
const MOT_DE_PASSE_MUET = 'Le serveur n’a pas répondu. Votre mot de passe a peut-être changé : si l’ancien est refusé, '
  + 'utilisez le nouveau.';

/* La connexion habituelle. `avis` : une phrase du serveur à dire d'abord
   (un premier compte né entre-temps), échappée. */
function afficherFormulaireConnexion(avis) {
  const bloc = ecranConnexion();
  bloc.innerHTML = `<form autocomplete="on">
    <h1>Se connecter</h1>
    <p>Ce tableau de bord est réservé aux personnes qui ont un compte.</p>
    ${avis ? `<p class="connexion-avis">${escHtml(avis)}</p>` : ''}
    <label>Email<input type="email" name="email" required autocomplete="username" autofocus></label>
    <label>Mot de passe<input type="password" name="mot_de_passe" required
      autocomplete="current-password"></label>
    <div class="erreur" aria-live="polite"></div>
    <button type="submit">Entrer</button></form>`;
  const form = bloc.querySelector('form');
  const erreur = bloc.querySelector('.erreur');
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const bouton = form.querySelector('button');
    bouton.disabled = true;
    erreur.textContent = '';
    try {
      const r = await fetch('/api/session', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: form.email.value.trim(), mot_de_passe: form.mot_de_passe.value }),
      });
      if (r.ok) { location.reload(); return; }
      let msg = SERVEUR_MUET;
      try { msg = (await r.json()).error || msg; } catch (e) { /* pas de JSON : un relais répond à sa place */ }
      erreur.textContent = msg;
    } catch (e) {
      erreur.textContent = SERVEUR_MUET;
    }
    bouton.disabled = false;
  };
}

async function seDeconnecter() {
  try { await fetch('/api/session', { method: 'DELETE' }); } catch (e) { /* la page repart quand même */ }
  location.reload();
}

/* ═══ LA LICENCE — l'écran d'arrêt ══════════════════════════════════════
   La licence est un droit d'usage payant, vérifié par le SERVEUR sur la
   clé que l'instance porte (licence_core.droit) : sans clé valable, il
   cesse de servir les données du cockpit et répond 402 à chaque route de
   données, en portant son verdict (`licence.bloque`). Le front ne juge
   rien : il lit `META.licence.bloque === true` — et seulement lui ; le
   statut et les dates ne servent qu'aux mots. Sans `bloque` (un serveur
   qui ne l'envoie pas), rien ne s'arrête.

   Bloqué, l'écran de licence REMPLACE le cockpit, plein comme la connexion
   (#connexion, la marque de l'instance en tête) : la navigation ne se pose
   pas, les fenêtres ouvertes se ferment, ⌘K se tait — elles appelleraient
   des routes refusées. Il dit le verdict du serveur tel quel ; un
   superadmin y colle la nouvelle clé (POST /api/licence) ; tout compte
   peut « Vérifier de nouveau » et « Se déconnecter » — le menu du compte
   est dessous. « Vérifier de nouveau » d'un superadmin demande la clé
   courante à Naolytics (POST /api/licence/actualiser, qui rend le verdict
   relu ; s'il bloque encore, /api/meta relu — une clé posée ailleurs
   entre-temps) ; celui d'un autre compte relit SEULEMENT /api/meta : la
   demande à Naolytics est au superadmin (le serveur la refuse aux autres,
   403), chacune use le quota du jour de l'instance auprès de Naolytics, que
   le cycle et la synchronisation partagent — un écran ouvert chez chaque
   lecteur ne l'épuise pas. Les données du client ne sont jamais en cause :
   elles restent chez lui, le serveur le dit.

   Il naît à la lecture de /api/meta (init), ou au premier refus 402 qui
   porte le verdict (jget, jfetch) : UNE fois — un second refus, ou le tour
   de /api/meta, ne le refait pas (un refus de clé collée s'effacerait). */
let _licenceArret = false;
let _tourLicence = null;

// Le verdict de /api/meta, ou un objet vide.
function licenceDeMeta() {
  return (META && META.licence && typeof META.licence === 'object') ? META.licence : {};
}

/* L'abonnement que porte le verdict de la licence (`abonnement`, posé par
   le juge quand la clé est celle d'un abonnement), ou null : l'essai court
   (`essai`), il est terminé et rien n'est souscrit (`a_souscrire`),
   l'abonnement est en cours (`actif`), son dernier prélèvement a échoué
   (`en_echec`). Un rappel, jamais un arrêt : l'arrêt vient de `bloque`. */
function abonnementDe(L) {
  const a = L && L.abonnement;
  return (a && typeof a === 'object' && typeof a.etat === 'string') ? a : null;
}

/* La contribution mensuelle que porte le verdict (`contribution`), ou null :
   seule la clé d'une licence particulière en porte une. `etat` : la
   question viendra (`a_venir`), elle est posée (`a_choisir`), un montant se
   reconduit (`actif`), son dernier prélèvement a échoué (`en_echec`). Le
   serveur ne la donne qu'à un superadmin (`licence_core.pour_le_compte`). */
function contributionDe(L) {
  const k = L && L.contribution;
  return (k && typeof k === 'object' && typeof k.etat === 'string') ? k : null;
}

/* L'état de l'abonnement que CE compte lit dans le bandeau — '' quand il
   n'y a rien à lui en dire. L'essai terminé : un superadmin
   tout de suite (c'est lui qui souscrit), tout compte passé
   `ABONNEMENT_BANDEAU_JOURS`. Un prélèvement en échec : le superadmin seul ;
   les autres lisent un abonnement en cours — le serveur ne leur dit
   d'ailleurs rien d'autre (`licence_core.pour_le_compte`). */
function etatAbonnementPour(A, superadmin) {
  if (!A) return '';
  if (A.etat === 'en_echec') return superadmin ? 'en_echec' : 'actif';
  if (A.etat === 'a_souscrire') {
    const depuis = typeof A.jours_depuis === 'number' ? A.jours_depuis : null;
    return superadmin || (depuis !== null && depuis >= ABONNEMENT_BANDEAU_JOURS) ? 'a_souscrire' : '';
  }
  return A.etat;
}

// `1200` → « 12 € », `1250` → « 12,50 € », `120000` → « 1 200 € » ; '' si le montant ne se lit pas.
function eurosRonds(centimes) {
  if (!Number.isInteger(centimes) || centimes < 0) return '';
  const entiers = String(Math.floor(centimes / 100)).replace(/\B(?=(\d{3})+$)/g, '\u202f');
  const reste = centimes % 100;
  return `${entiers}${reste ? `,${String(reste).padStart(2, '0')}` : ''}\u00a0€`;
}

// Le serveur dit que la licence arrête le cockpit — lui seul en décide.
function licenceBloquee() {
  return _licenceArret || licenceDeMeta().bloque === true;
}

// Le statut, sous le nom du marqueur (`status`) comme sous celui du juge (`statut`).
function statutLicence(L) {
  const st = L && (L.status || L.statut);
  return typeof st === 'string' ? st : '';
}

// Un refus 402 qui porte le verdict bloquant : l'écran de licence. Un autre refus garde son sens.
function refusDeLicence(statut, corps) {
  return statut === 402 && !!(corps && corps.licence && typeof corps.licence === 'object'
    && corps.licence.bloque === true);
}

/* Un verdict bloquant appris en cours de route (un refus 402, le tour de
   /api/meta, un geste de l'onglet Licence) : META le prend, l'écran se pose
   s'il n'y est pas déjà. Jamais d'exception : il est appelé depuis le
   chemin d'erreur de jget et jfetch, qui doivent lever ce qu'ils lèvent. */
function signalerLicenceBloquee(L) {
  try {
    if (!L || typeof L !== 'object' || L.bloque !== true) return;
    if (META && typeof META === 'object') {
      META.licence = Object.assign({}, licenceDeMeta(), L, { status: statutLicence(L) || statutLicence(META.licence) });
    }
    if (_licenceArret) return;
    afficherLicenceBloquee(L);
  } catch (e) { console.warn('licence :', e); }
}

// Ce que l'écran ferme d'abord : tout ce qui, ouvert, appellerait encore une route refusée.
function fermerPourLicence() {
  if (liveTimer) { clearInterval(liveTimer); liveTimer = null; }
  try { fermerPopovers(); } catch (_e) { /* un menu de moins à fermer */ }
  try { fermerRecherche(); } catch (_e) { /* idem */ }
  try { fermerFenetreKpi(false); } catch (_e) { /* idem */ }
  for (const sel of ['#info-overlay', '#sql-overlay']) {
    const ov = document.querySelector(sel);
    if (ov && ov.style) ov.style.display = 'none';
  }
  try { if (document.querySelector('#pres-overlay')) closePresentation(); } catch (_e) { /* la projection est cachée */ }
  const board = document.querySelector('#board');
  if (board) board.innerHTML = '';
}

function afficherLicenceBloquee(L) {
  _licenceArret = true;
  fermerPourLicence();
  const V = Object.assign({}, L && typeof L === 'object' ? L : {}, licenceDeMeta());
  const C = (META && META.compte) || null;
  const superadmin = !!(C && C.superadmin === true);
  // La vérification elle-même a échoué : une clé n'y ferait rien, la phrase dit quoi faire.
  const nonVerifiee = /\(vérification impossible/.test(V.message || '');
  // Une licence à la contribution : le choix relance le cockpit, sans clé à coller.
  const choix = superadmin && V.revoquee !== true && statutLicence(V) !== 'revoked' ? contributionDe(V) : null;
  const attente = document.querySelector('.pilule-attente span');
  if (attente) attente.textContent = 'licence suspendue';
  const bloc = ecranConnexion();
  bloc.className = 'licence-arret';
  /* Le message est celui du juge (escHtml, `phraseLicence`) : depuis quand,
     ce qui s'arrête et que les données restent accessibles. Le champ se
     nomme `cle` — jamais un mot de passe : un test parcourt le front et
     n'en laisse partir qu'aux routes des comptes. */
  const phrase = (v) => (choix && v.statut === 'expired' && v.arret
    ? `Le cockpit, l’accès de Claude et les calculs sont arrêtés depuis le ${jourLicence(String(v.arret).slice(0, 10))}. `
      + 'Vos données restent accessibles.'
    : phraseCapitale(v.message
      || 'le cockpit, l’accès de Claude et les calculs sont suspendus ; vos données restent accessibles'));
  const tete = `<h1 tabindex="-1">Licence suspendue</h1>
    <p class="licence-arret-message">${escHtml(phrase(V))}</p>`;
  const champ = `<label>Coller la nouvelle clé de licence<textarea name="cle" rows="4" required spellcheck="false"
      autocomplete="off" autocapitalize="off"></textarea></label>`;
  const aide = '<p class="licence-arret-qui">Naolytics vous envoie cette clé. « Vérifier de nouveau » la demande '
    + 'tout de suite.</p>';
  const poser = '<button type="submit" class="licence-arret-poser">Enregistrer la clé</button>';
  /* Une licence à la contribution : la question d'abord, dans sa carte ; la clé, repliée, dessous. */
  bloc.innerHTML = `${choix ? `<section class="licence-arret-carte">${tete}${contributionBlocHtml(true)}</section>` : ''}
    <form class="licence-arret-form" autocomplete="off">
    ${choix ? `<details class="licence-arret-cle"><summary>J’ai reçu une clé de licence</summary>${champ}${aide}${poser}</details>`
    : `${tete}${superadmin ? `${champ}${aide}` : nonVerifiee ? ''
      : '<p class="licence-arret-qui">Un superadmin de l’entreprise rétablit la licence depuis cet écran.</p>'}`}
    <div class="erreur" aria-live="polite"></div>
    ${superadmin && !choix ? poser : ''}
    <button type="button" class="licence-arret-relire">Vérifier de nouveau</button>
    ${C ? '<button type="button" class="licence-arret-sortir">Se déconnecter</button>' : ''}</form>`;
  const form = bloc.querySelector('.licence-arret-form');
  const erreur = form.querySelector('.erreur');
  const message = bloc.querySelector('.licence-arret-message');
  const boutons = () => form.querySelectorAll('button');
  const occupe = (oui) => { for (const b of boutons()) b.disabled = !!oui; };
  // Le verdict relu : sa phrase remplace celle de l'écran.
  const redire = (v) => {
    if (v && typeof v.message === 'string' && v.message && message) message.textContent = phrase(v);
  };
  form.onsubmit = async (ev) => {
    if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
    if (!superadmin) return;
    const r = await poserCleLicence(texteDuChamp(form, 'cle'), erreur, occupe);
    if (!r) return;
    if (!r.v || r.v.bloque !== true) { location.reload(); return; }
    // Acceptée, mais la licence reste suspendue — une clé moins récente que celle en place, ou
    // expirée elle aussi : le juge le dit.
    redire(r.v);
    erreur.textContent = phraseLicence(`${r.posee === false ? 'Cette clé n’est pas plus récente que celle en place'
      : 'La clé est enregistrée'}, mais la licence reste suspendue${r.v.message ? ` : ${r.v.message}` : ''}`);
  };
  const relire = bloc.querySelector('.licence-arret-relire');
  relire.onclick = async () => {
    occupe(true);
    erreur.textContent = '';
    // Un superadmin demande la clé à Naolytics ; un autre compte ne relit que /api/meta (r reste null).
    const r = superadmin ? await jfetchSur('/api/licence/actualiser', { method: 'POST', body: '{}' }) : null;
    if (r && r.status === 401) { location.reload(); return; }
    let v = r && r.ok ? verdictDe(r.data) : null;
    let m = null;
    if (!v || v.bloque === true) {
      // Le verdict de l'actualisation, sinon celui de /api/meta : la page repart dès qu'il ne bloque plus.
      m = await jfetchSur('/api/meta', { method: 'GET' });
      if (m.status === 401) { location.reload(); return; }
      if (m.ok && m.data && m.data.licence && typeof m.data.licence === 'object') v = m.data.licence;
    }
    if (v && v.bloque !== true) { location.reload(); return; }
    occupe(false);
    redire(v);
    /* Ce qui se dit : l'actualisation (ou son refus) pour un superadmin ;
       pour un autre compte, rien de plus que l'arrêt — sauf une relecture
       qui n'a pas abouti, dite telle quelle. */
    const dit = r ? (r.ok ? texteActualisation(r.data && r.data.actualisation) : erreurDe(r))
      : (m && !m.ok ? erreurDe(m) : '');
    erreur.textContent = phraseServeur(`La licence reste suspendue${dit ? ` : ${dit}` : ''}`);
    rendreLeFocus(relire);
  };
  const sortir = bloc.querySelector('.licence-arret-sortir');
  if (sortir) sortir.onclick = () => seDeconnecter();
  suivreLicenceArretee();
  if (choix) {
    const carte = bloc.querySelector('.licence-arret-carte');
    const dit = carte.querySelector('[data-msg="contribution"]');
    const hote = { v: V, arretee: true, dire: (texte, etat) => direEtat(dit, texte, etat),
      // La clé relue ne bloque plus : la page repart. Sinon la licence reste suspendue, et l'écran le dit.
      apres: (texte, v) => {
        if (!v || v.bloque !== true) { location.reload(); return; }
        redire(v);
        rendreContribution(carte, hote, { dit: `${texte} La licence reste suspendue pour l’instant.` });
      } };
    rendreContribution(carte, hote);
  }
  // La question se lit du début : le focus attend au titre, l'écran ne descend pas.
  try { focaliser(choix ? bloc.querySelector('h1') : (bloc.querySelector('textarea') || relire)); } catch (_e) { /* un confort */ }
}

/* L'écran posé, /api/meta se relit au rythme du bandeau de santé : une clé
   posée ailleurs (un autre superadmin, la synchro du poste, la télémétrie
   du cycle) rouvre le cockpit sans geste. Un seul tour à la fois. */
function suivreLicenceArretee() {
  if (_tourLicence || typeof setInterval !== 'function') return;
  _tourLicence = setInterval(async () => {
    const m = await jfetchSur('/api/meta', { method: 'GET' });
    if (m.status === 401) { location.reload(); return; }
    if (m.ok && m.data && m.data.licence && typeof m.data.licence === 'object' && m.data.licence.bloque !== true) {
      location.reload();
    }
  }, SANTE_RECHECK_MS);
}

// Le verdict que rend une route de la licence : le verdict lui-même, ou rangé sous `licence`.
function verdictDe(data) {
  if (!data || typeof data !== 'object') return null;
  if (data.licence && typeof data.licence === 'object') return data.licence;
  return ('statut' in data || 'status' in data || 'bloque' in data) ? data : null;
}

/* Enregistrer une clé collée — l'écran d'arrêt et l'onglet Licence, le même
   geste : la clé sans ses blancs (un copier-coller la coupe en lignes),
   POST /api/licence, le refus du serveur tel quel dans `msg`. → {r, v}
   (la réponse, le verdict qu'elle porte), ou null quand rien n'est posé —
   la phrase est dite. `posee` : false quand le serveur l'a jugée moins
   récente que celle en place (rien n'a changé). Un 401 recharge. La clé
   n'est jamais affichée. */
async function poserCleLicence(saisie, msg, occupe) {
  const cle = String(saisie || '').replace(/\s+/g, '');
  const dire = (t) => { if (msg) direMessage(msg, t); };
  if (!cle) { dire('collez la clé de licence reçue de Naolytics'); return null; }
  if (occupe) occupe(true);
  dire('');
  const r = await jfetchSur('/api/licence', { method: 'POST', body: JSON.stringify({ cle }) });
  if (r.status === 401) { location.reload(); return null; }
  if (occupe) occupe(false);
  if (!r.ok) { dire(erreurDe(r)); return null; }
  const v = verdictDe(r.data);
  const posee = [r.data && r.data.posee, v && v.posee].find((x) => typeof x === 'boolean');
  return { r, v, posee };
}

/* Ce que dit une actualisation (`{etat, detail}`, licence_core.actualiser) :
   l'état en mots, puis le détail du serveur tel quel. */
const ETATS_ACTUALISATION = {
  renouvelee: 'nouvelle clé reçue de Naolytics', a_jour: 'aucune clé plus récente chez Naolytics',
  injoignable: 'Naolytics n’a pas pu être joint', refusee: 'Naolytics a refusé la demande',
  revoquee: 'licence révoquée par Naolytics', sans_cle: 'aucune clé à présenter à Naolytics',
  desactive: 'ce cockpit n’est relié à aucun service Naolytics',
};

function texteActualisation(a) {
  if (!a || typeof a !== 'object') return '';
  const etat = ETATS_ACTUALISATION[a.etat] || (typeof a.etat === 'string' ? a.etat : '');
  const detail = typeof a.detail === 'string' ? a.detail.trim() : '';
  return phraseLicence([etat, detail].filter(Boolean).join(' — '));
}

/* ── L'activation — le lien d'un compte créé sans mot de passe ──────────
   Le lien porte son code dans le FRAGMENT (`/#activer=<code>`) : ni le
   serveur ni un proxy ne le voient passer. init() le lit AVANT
   /api/meta — la personne n'a pas encore de mot de passe, et le navigateur
   qui ouvre le lien peut porter la session d'un autre. Le code, lu dans
   init() (et quand le fragment change), jamais au chargement du module,
   ou null. `activer=` sans dièse : certains navigateurs pilotés rendent le
   hash ainsi. */
function codeActivation() {
  try {
    const h = (typeof location !== 'undefined' && location && typeof location.hash === 'string')
      ? location.hash : '';
    const m = h.match(/^#?activer=(.*)$/);
    if (!m) return null;
    try { return decodeURIComponent(m[1]); } catch (_e) { return m[1]; }
  } catch (_e) {
    return null;
  }
}

/* Le fragment s'efface DÈS le début d'init(), avant toute requête : un
   code, consommé ou non, ne reste ni dans la barre d'adresse ni dans
   l'historique (replaceState remplace l'entrée, il n'en ajoute pas). */
function effacerFragment() {
  try {
    if (typeof history !== 'undefined' && history && typeof history.replaceState === 'function') {
      history.replaceState(null, '', (location.pathname || '/') + (location.search || ''));
      return;
    }
  } catch (_e) { /* on retombe sur le hash vide */ }
  try { location.hash = ''; } catch (_e) { /* rien de plus à faire */ }
}

/* Le code, une fois le fragment effacé : en MÉMOIRE seulement, le temps
   de l'écran — jamais dans l'adresse ni dans le stockage du navigateur.
   « Réessayer » le relit ici : recharger la page le perdrait. Il s'oublie
   quand le lien a servi ou ne vaut plus. */
let _codeActivation = null;

/* Un lien d'activation collé dans un onglet DÉJÀ ouvert (le cockpit, ou
   sa connexion) : seul le fragment change, le navigateur ne recharge pas
   et init() ne le verrait jamais — le code resterait dans la barre
   d'adresse, sans écran. On recharge : init() l'efface et pose l'écran. */
function suivreUnLienDActivation() {
  if (codeActivation() !== null || codeOuverture() !== null) location.reload();
}

/* L'écran « Choisir votre mot de passe », plein comme la connexion
   (#connexion) : POST /api/activation/etat dit à qui est le lien — ou
   pourquoi il ne vaut plus —, puis deux champs et POST /api/activation,
   qui pose le mot de passe et ouvre la session. Le code est celui
   qu'init() a gardé en mémoire. Tout ce qui vient du serveur passe par
   escHtml ; les phrases de l'écran vouvoient, comme celles du serveur. */
async function afficherActivation() {
  const code = _codeActivation;
  const ancien = document.getElementById('connexion');
  if (ancien) ancien.remove();
  const bloc = document.createElement('div');
  bloc.id = 'connexion';
  document.body.appendChild(bloc);
  const titre = '<h1>Choisir votre mot de passe</h1>';
  // Le fragment est effacé depuis le début d'init() : il ne reste qu'à oublier le code.
  const repartir = () => { _codeActivation = null; location.reload(); };
  /* Un lien qui ne vaut plus : la phrase du serveur, SEULE. Elle dit
     pourquoi et quoi faire (« — à faire : … ») ; l'écran n'y ajoute aucun
     conseil qui la répète ou la contredise — un lien déjà utilisé ne se
     « redemande » pas, il se suit d'une connexion. */
  const refus = (raison) => {
    _codeActivation = null;
    bloc.innerHTML = `<form>${titre}
      <p class="activation-raison">${escHtml(raison)}</p>
      <button type="button" class="activation-connexion">Aller à la connexion</button></form>`;
    const b = bloc.querySelector('.activation-connexion');
    if (b) b.onclick = repartir;
  };
  bloc.innerHTML = `<form>${titre}
    <p class="activation-qui">Vérification du lien…</p></form>`;
  let etat;
  try {
    etat = await jfetch('/api/activation/etat', { method: 'POST', body: JSON.stringify({ code }) });
  } catch (_e) {
    etat = { ok: false, status: 0, data: { error: REESSAYEZ } };
  }
  if (!etat.ok) {
    if (etat.status === 404 || etat.status === 410) { refus(erreurDe(etat)); return; }
    bloc.innerHTML = `<form>${titre}
      <p class="activation-qui">Le lien n’a pas pu être vérifié. ${escHtml(phraseCapitale(erreurDe(etat, REESSAYEZ)))}</p>
      <button type="button" class="activation-reessayer">Réessayer</button></form>`;
    const b = bloc.querySelector('.activation-reessayer');
    if (b) b.onclick = () => afficherActivation();
    return;
  }
  const email = String(etat.data.email || '');
  bloc.innerHTML = `<form autocomplete="on">
    ${titre}
    <p class="activation-qui">Pour le compte <b>${escHtml(email)}</b> — ce lien sert une fois,
      jusqu’au ${escHtml(dateCompte(String(etat.data.expire_le || ''), true))}.</p>
    <input type="email" name="username" autocomplete="username" value="${escHtml(email)}" hidden readonly>
    <label>Mot de passe<input type="password" name="mot_de_passe" minlength="12" required
      autocomplete="new-password" autofocus placeholder="12 caractères au moins"></label>
    <label>Confirmation<input type="password" name="confirmation" minlength="12" required
      autocomplete="new-password"></label>
    <div class="erreur" aria-live="polite"></div>
    <button type="submit">Choisir ce mot de passe</button></form>`;
  const form = bloc.querySelector('form');
  const erreur = bloc.querySelector('.erreur');
  try { form.mot_de_passe.focus(); } catch (_e) { /* un confort */ }
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const mdp = form.mot_de_passe.value;
    if (mdp !== form.confirmation.value) {
      erreur.textContent = 'les deux mots de passe sont différents : retapez la confirmation';
      return;
    }
    const bouton = form.querySelector('button');
    bouton.disabled = true;
    erreur.textContent = '';
    let r;
    try {
      r = await jfetch('/api/activation', { method: 'POST', body: JSON.stringify({ code, mot_de_passe: mdp }) });
    } catch (_e) {
      erreur.textContent = SERVEUR_MUET;
      bouton.disabled = false;
      return;
    }
    if (r.ok) { repartir(); return; }
    if (r.status === 404 || r.status === 410) { refus(erreurDe(r)); return; }
    erreur.textContent = erreurDe(r, SERVEUR_MUET);
    bouton.disabled = false;
  };
}

function fmt(v) {
  if (typeof v === 'number') {
    const abs = Math.abs(v);
    if (Number.isInteger(v) && abs < 100000) return (v || 0).toLocaleString('fr-FR');
    if (abs >= 1000) return v.toLocaleString('fr-FR', { maximumFractionDigits: 0 });
    return v.toLocaleString('fr-FR', { maximumFractionDigits: 2 }).replace(/^-0$/, '0');
  }
  return v === null || v === undefined ? '—' : String(v);
}

/* LE TEXTE D'UNE CHARGE, posé dans la page (un tableau, un chiffre) : jamais
   du HTML — un nom lu en base n'y devient pas une balise. Il suffit pour
   cela qu'un chevron n'en ouvre aucune : `<` et `>` s'échappent, et rien
   d'autre. Le reste se pose tel quel, comme avant : un texte sans chevron
   arrive donc à la page à l'identique, références de caractère comprises
   (`&amp;`, `&#x27;`, `&nbsp;`, `&eacute;` — la page les lit comme elle les
   lisait, et ce qu'elle en lit est du texte, jamais une balise). Un module
   qui échappait déjà ses données (`html.escape`) n'a rien à retirer.

   Pour le CONTENU d'un élément seulement : dans un attribut, où un
   guillemet ferme la valeur, c'est `escHtml`. */
function texteHtml(v) { return String(v).replace(/</g, '&lt;').replace(/>/g, '&gt;'); }

/* `fmt` rend du TEXTE : pour un canevas, une infobulle, le presse-papiers.
   Posée dans une page, une valeur de la charge passe par ici. */
function fmtHtml(v) { return texteHtml(fmt(v)); }

/* Un nombre que la charge a déjà écrit en texte, à l'anglaise : « -27.5 % »,
   « 48300 € ». À l'écran il se lit comme les autres : « −27,5 % »,
   « 48 300 € ». Seulement un nombre suivi de son unité, ou de sa part dans une
   cellule (« 254300 (41.5 %) ») ; un grand nombre aussi quand une phrase le
   compte (« 185200 clients », « N-1 : 176400 »), jamais une année ni le numéro
   d'une chose (« le compte 52417 ») ; et ce qui multiplie (« × 3.6 »). Une date
   de base de données se lit en français (« 2026-12-31 » : « 31/12/2026 », « 2026-11 » : « nov. 2026 »).
   PURE : du texte → du texte. */
const NOMBRE_ECRIT = /(^|[^\w.,/])([+\-−]?)(\d+)(?:[.,](\d+))?(?=\s?(?:%|‰|pts?(?!\p{L})|[kM]?€|[jh](?!\p{L})|×))/gu;
const PART_EN_CELLULE = /^(\d{4,})(?=\s\([\d.,]+\s?%\)$)/;
const DATE_DE_BASE = /(?<![\w./-])((?:19|20)\d\d)-(0[1-9]|1[0-2])(?:-(0[1-9]|[12]\d|3[01]))?(?![\w/-]|\.\d)/g;
const GRAND_NOMBRE = /(?<![\w.,/-])(?!(?:19|20)\d\d(?!\d))(?:(?<=(?:N-\d\s?:|contre|vs|sur|soit)\s)\d{4,9}(?![\w-])|\d{4,9}(?=\s\p{Ll}{3,}))/gu;
const MULTIPLIE = /(×\s?\d+)\.(\d+)(?![\w.])/g;
// « 41.2 → 43,7 M€ » : le premier des deux porte la même unité que le second.
const JUSQU_A = /(?<![\w.,/])(\d+)\.(\d+)(?=\s(?:→|–|à)\s[+\-−]?\d[\d\s]*(?:[.,]\d+)?\s?(?:%|[kM]?€|pts?(?!\p{L})))/gu;
// Un nombre négatif aux milliers déjà séparés : « -5 300 € », « -1 240 (−18,6 %) ».
const MOINS_ECRIT = /(^|[\s(])-(?=\d{1,3}(?:\s\d{3})+(?:,\d+)?(?:\s?(?:%|[kM]?€)|\s\(|$))/g;
const ZERO_SIGNE = /(?<![\w.,/)])[-−](0(?:,0+)?)(?![\w.,])/g;
const NUMERO_DE = /(?:n°|#|(?:^|[^\p{L}])(?:id|réf\.?|facture|commande|devis|ticket|dossier|compte|client|adhérent|contrat))\s*$/iu;
function nombresDits(texte) {
  const milliers = (n) => (n.length > 3 ? Number(n).toLocaleString('fr-FR') : n);
  return String(texte).replace(DATE_DE_BASE, (_t, an, mois, jour) => (jour ? `${jour}/${mois}/${an}` : `${MOIS_COURTS[mois - 1]} ${an}`))
    .replace(PART_EN_CELLULE, milliers).replace(NOMBRE_ECRIT, (_t, avant, signe, entier, dec) =>
      `${avant}${signe === '-' ? '−' : signe}${milliers(entier)}${dec ? `,${dec}` : ''}`)
    .replace(GRAND_NOMBRE, (n, i, tout) => (NUMERO_DE.test(tout.slice(0, i)) ? n : milliers(n)))
    .replace(MULTIPLIE, '$1,$2').replace(JUSQU_A, '$1,$2').replace(ZERO_SIGNE, '$1')
    .replace(MOINS_ECRIT, '$1−').replace(/^-(?=\d[\d\s]*(?:,\d+)?(?:$|\s\())/, '−');
}
/* Ce qui ne se coupe pas en bout de ligne : un nombre (« 1 350 »), une valeur
   et son unité, une date (« 3 déc. 2026 »), ce que montre une flèche ou un
   « vs », un mot entre guillemets et ses guillemets, « (€ HT) ». */
const DATE_LIEE = /(?<![\p{L}\d])(?:(?:1er|[12]?\d|3[01]) )?(?:janv\.|févr\.|mars|avr\.|mai|juin|juil\.|août|sept\.|oct\.|nov\.|déc\.|janvier|février|avril|juillet|septembre|octobre|novembre|décembre)(?: (?:19|20)\d\d)?(?![\p{L}\d])/gu;
function espacesLiees(texte) {
  return String(texte)
    .replace(DATE_LIEE, (d) => d.replace(/ /g, '\u00a0'))
    .replace(/(?<!\d)\d{1,3}(?: \d{3})+(?!\d)/g, (n) => n.replace(/ /g, '\u202f'))
    .replace(/« /g, '«\u00a0')
    .replace(/ (?=»|[%‰]|[kM]?€|[;:!?](?:\s|$))|(?<=\d) (?=(?:pts?|j|h|min)(?!\p{L}))|(?<=\d[ \u00a0]h) (?=\d\d(?!\d))|(?<=[≈≥≤±→]) (?=\S)|(?<=(?<!\p{L})vs) (?=[≈−+]?\s?\d)/gu, '\u00a0')
    .replace(/\([^()]{1,8}\)/g, (p) => p.replace(/ /g, '\u00a0'));
}
/* Une phrase de la charge, posée dans la page : ses nombres dits, ses
   chevrons échappés, les marques du Markdown qui l'a écrite ôtées. */
function phraseDite(v) {
  return espacesLiees(nombresDits(String(v).replace(/`([^`\n]+)`/g, '$1').replace(/\*\*([^*\n]+)\*\*/g, '$1')
    .replace(/(^|\s)<=(?=\s)/g, '$1≤').replace(/(^|\s)>=(?=\s)/g, '$1≥')));
}
function phraseHtml(v) { return texteHtml(phraseDite(v)).replace(/N-\d(?!\d)/g, '<span class="lie">$&</span>'); }
// La même lecture dans le HTML d'un module : hors de ses balises.
function htmlChiffre(html) {
  return String(html).replace(/<[^>]*>|[^<]+/g, (x) => (x[0] === '<' ? x : espacesLiees(nombresDits(x))));
}

/* L'évolution d'un chiffre (`delta_pct`), en bien ou en mal selon le sens
   que la charge déclare (`good_direction`). → du HTML, ou '' sans évolution. */
function evolutionHtml(d) {
  const v = d ? d.delta_pct : null;
  if (v === null || v === undefined || v === '') return '';
  return `<span class="delta${sensDuChangement(v, d)}">${signeHtml(v)} %</span>`;
}
// Bien, mal, ou rien : un chiffre qui n'a pas bougé n'est ni l'un ni l'autre.
function sensDuChangement(v, d) {
  if (Number(v) === 0) return '';
  return (v >= 0) === (((d && d.good_direction) || 'up') === 'up') ? ' good' : ' bad';
}
// Un écart porte son signe, le vrai signe moins : « +1,2 », « −1,5 ».
function signeHtml(v) {
  return typeof v === 'number' && v < 0 ? `−${fmtHtml(-v)}` : `${v > 0 ? '+' : ''}${fmtHtml(v)}`;
}
// Un chiffre, avec le vrai signe moins : « −120 ». Ce qu'on copie garde le trait d'union, qu'un tableur sait lire.
function chiffreDit(v) { return fmt(v).replace(/^-(?=\d)/, '−'); }
// Ce qu'un chiffre a fait : en pour cent (`pourcent`, s'il est déjà écrit), puis en valeur.
function changementHtml(d, pourcent = evolutionHtml(d), poser = texteHtml) {
  return [pourcent, ecartEnValeurHtml(d, poser)].filter(Boolean).join(' ');
}

/* ── CE QUI SE LIT SOUS UN CHIFFRE ───────────────────────────────────────
   Le sous-titre d'un calcul dit tout : la date, la population, la
   comparaison, la source. Sur la carte, deux choses suffisent — l'évolution
   et la date ; le panneau et la projection montrent la phrase entière.

   `sousLeChiffre` les y trouve, PURE : les morceaux d'un sous-titre se
   séparent par « · ». Celui qui compare (« comparé à… », « vs 2025 »)
   accompagne l'évolution. La date : la période (« déc. 25 → nov. 26 »)
   d'abord, sinon le morceau qui commence par une date, puis celui qui en
   porte une ; ce qui la précède dans sa phrase (« 1 200 factures, ») reste au
   panneau. Un avertissement (« ⚠ ») se lit toujours, une réserve aussi :
   une règle personnelle, un provisoire, une estimation, des données
   partielles. Sans date reconnue, le premier morceau : ce que le module a
   jugé bon de dire d'abord.
   → {alerte, comparaison, date}, du texte. */
// « 3/5 agences » n'est pas une date, « Sept commerciaux » non plus : un mois s'écrit à deux chiffres, ou avec son année.
const UNE_DATE = '(?:(?:janv(?:ier)?|f[ée]vr(?:ier)?|mars|avr(?:il)?|mai|juin|juil(?:let)?|ao[ûu]t|septembre'
  + '|sept(?=\\.|\\s*(?:\\d|→|$))|oct(?:obre)?|nov(?:embre)?|d[ée]c(?:embre)?)(?!\\p{L})'
  + '|\\d{1,2}/(?:(?:0[1-9]|1[0-2])(?!\\d)|(?:19|20)\\d{2}(?!\\d))|(?:19|20)\\d{2}(?!\\d))';
const DATE_DITE = new RegExp(`(?:^|[^\\p{L}\\d])${UNE_DATE}`, 'iu');
const DATE_EN_TETE = new RegExp(`^(?:(?:au|en|du|de|depuis|fin|à|moyenne)\\s+)*(?:\\d{1,2}(?:er)?\\s+)?${UNE_DATE}`, 'iu');
const DUREE_DITE = /(?:^|[^\p{L}])(?:jours?|semaines?|mois|trimestres?|semestres?|ans?|années?|exercices?|période|aujourd[’']hui|hier|depuis)(?!\p{L})/iu;
const COMPARE_DIT = /^(?:comparée?s?|contre|vs\.?|face)\s/i;
const ANNEE_DITE = /(?:^|\D)(?:19|20)\d{2}(?!\d)/;
// Ce qui empêche de prendre le chiffre pour celui de l'entreprise, ou pour un chiffre définitif.
const RESERVE_DITE = new RegExp('(?:^|[^\\p{L}])(?:règles?\\s+(?:personnelles?|proposées?)|provisoires?|estim(?:ée?s?|ations?|atifs?|atives?)'
  + '|partiel(?:le)?s?|incomplet(?:s|e|es)?|incomplètes?|hypothèses?|non\\s+validée?s?|à\\s+(?:confirmer|vérifier))(?!\\p{L})', 'iu');
// « (5,9 M€, hypothèse) », en incise : la réserve porte sur cet autre montant, pas sur le chiffre de la carte.
const MONTANT_EN_INCISE = /\([^()]*\d\s*(?:%|[kM]?€)[^()]*\)/g;
const ditReserve = (p) => RESERVE_DITE.test(p.replace(MONTANT_EN_INCISE, ''));

// « le même mois » → « comparé au même mois » ; « 28/09/2025 » → « comparé au 28/09/2025 » ;
// « 12 mois précédents » → « comparé aux 12 mois précédents » ; « moyenne de 2025 » → « comparé à la moyenne de 2025 ».
const JOUR_DIT = new RegExp(`^(?:\\d{1,2}/\\d|\\d{1,2}(?:er)?\\s+(?=\\p{L})${UNE_DATE})[^→]*$`, 'iu');
const PLUSIEURS_DITS = new RegExp('^(?:mêmes|(?!1\\s)\\d+\\s+(?:(?:derni|premi)[eè]re?s'
  + '|(?:jours|semaines|mois|trimestres|ans|années|exercices)\\s+(?:d[’\']avant|(?:précédent|plein|passé|écoulé)e?s)))(?!\\p{L})', 'iu');
function comparaisonDite(texte) {
  const t = String(texte || '').trim().replace(/[,;\s]+$/, '').replace(/\s*\(\d+ mois\)$/, '');
  if (!t || /^comparée?s?\s/i.test(t)) return t.charAt(0).toLowerCase() + t.slice(1);
  if (/^le\s/i.test(t)) return `comparé au ${t.slice(3)}`;
  if (/^les\s/i.test(t)) return `comparé aux ${t.slice(4)}`;
  if (PLUSIEURS_DITS.test(t)) return `comparé aux ${t}`;
  if (/^(?:moyenne|médiane|même\s+(?:période|semaine|date|année|journée|heure))(?!\p{L})/iu.test(t)) return `comparé à la ${t}`;
  return `comparé ${JOUR_DIT.test(t) || /^même\s/i.test(t) ? 'au' : 'à'} ${t}`;
}

// Les phrases d'un texte libre : un point suivi d'une majuscule en finit une (« nov. 2026 » reste entier).
function phrasesDe(texte) {
  const out = [];
  let reste = String(texte || '');
  for (;;) {
    const i = reste.search(/[.!?]\s+(?=[A-ZÀ-ÝŒ«])/);
    if (i < 0) break;
    out.push(reste.slice(0, i + 1));
    reste = reste.slice(i + 1).trimStart();
  }
  return reste ? [...out, reste] : out;
}

function sousLeChiffre(texte) {
  const R = { alerte: '', comparaison: '', date: '' };
  let parts = String(texte ?? '').split(/\s+·\s+/).map((p) => p.trim()).filter(Boolean);
  const alerte = parts.find((p) => p.startsWith('⚠')) || '';
  const reserves = parts.filter((p) => !p.startsWith('⚠')).flatMap(phrasesDe).filter(ditReserve);
  parts = parts.filter((p) => !p.startsWith('⚠') && !/^sources?\s*:/i.test(p));
  const compare = parts.find((p) => COMPARE_DIT.test(p));
  if (compare) {
    R.comparaison = comparaisonDite(compare.replace(/^(?:contre|vs\.?|face\s+(?:à|au|aux))\s+/i, ''));
    parts = parts.filter((p) => p !== compare);
  }
  const plage = (p) => p.includes('→') && DATE_DITE.test(p);
  const enTete = parts.filter((p) => DATE_EN_TETE.test(p));
  let date = parts.find(plage) || enTete.find((p) => ANNEE_DITE.test(p)) || enTete[0] || parts.find((p) => DATE_DITE.test(p))
    || parts.find((p) => DUREE_DITE.test(p)) || parts[0] || '';
  // « 61,00 € sur déc. 24 → nov. 25 », après la période du chiffre : ce qu'il valait sur celle d'avant.
  const avant = plage(date) && !R.comparaison
    && parts.slice(parts.indexOf(date) + 1).find((p) => plage(p) && /\d\D*\ssur\s/.test(p));
  if (avant) R.comparaison = comparaisonDite(avant.replace(/^.*?\ssur\s+/i, ''));
  const phrases = phrasesDe(date);
  if (phrases.length > 1) date = phrases.find((p) => DATE_DITE.test(p)) || phrases[0];
  const bouts = date.split(/,\s+/);
  date = bouts.slice(Math.max(0, bouts.findIndex((b) => DATE_DITE.test(b)))).join(', ');
  // « nov. 2026 — pas de période précédente à comparer » : la date seule.
  date = date.replace(/\s+[—–]\s+(?:pas|aucun|sans)\s.*$/iu, '');
  // La comparaison dans le même morceau : « janv. → nov. 2026, comparé à 2025 », « 2026 vs 2025, provisoire ».
  const m = /^(.+?),?\s+(comparée?s?\s+(?:à|au|aux)\s+.+)$/iu.exec(date) || /^(.+?),?\s+(?:vs\.?|contre)\s+(.+)$/iu.exec(date);
  if (m) {
    const reserve = /^(.*?)((?:\s*(?:,\s*provisoires?|\((?:repli|provisoire)\)))+)$/iu.exec(m[2]);
    date = m[1] + (reserve ? reserve[2] : '');
    if (!R.comparaison) R.comparaison = comparaisonDite(reserve ? reserve[1] : m[2]);
  }
  const enPhrase = (t) => t.charAt(0).toUpperCase() + t.slice(1);
  R.date = date ? enPhrase(date) : '';
  // Une réserve que la ligne de la date ne dit pas. Prise dans la phrase de la date, elle se lit sans elle.
  const dites = reserves.map((p) => (DATE_DITE.test(p) ? p.split(/,\s+(?![^()]*\))/).filter(ditReserve).join(', ') : p))
    .filter((p) => !R.date.toLowerCase().includes(p.toLowerCase()));
  R.alerte = [alerte, ...dites].filter(Boolean).map(enPhrase).join(' · ');
  return R;
}

/* Le bas d'une carte : l'évolution et ce à quoi elle se compare, la date,
   puis la phrase entière, que la feuille montre hors d'une carte. `poser`
   échappe un texte de la charge comme le rendu l'entend. */
function sousLeChiffreHtml(d, pourcent, poser) {
  const S = sousLeChiffre(d.subtitle);
  const evolution = changementHtml(d, pourcent, poser);
  const lignes = (S.alerte ? `<p class="chiffre-alerte">${poser(S.alerte)}</p>` : '')
    + (evolution ? `<p class="chiffre-evolution">${evolution}${
      S.comparaison ? `<span class="chiffre-mots"> ${poser(S.comparaison)}</span>` : ''}</p>` : '')
    + (S.date ? `<p class="chiffre-date">${poser(S.date)}</p>` : '');
  return (lignes ? `<div class="chiffre-sous">${lignes}</div>` : '')
    + (d.subtitle ? `<div class="subtitle">${poser(d.subtitle)}</div>` : '');
}

/* La largeur d'un chiffre, en cadratins, posée en `--large` : la feuille en
   tire la taille qui le garde sur une ligne, dans sa colonne. Un chiffre
   fait deux tiers de cadratin, une espace ou une virgule un tiers. */
function largeurDuChiffre(texte) {
  let em = 0;
  for (const c of String(texte)) em += /\d/.test(c) ? .65 : (/[\s.,:;'’|!()\-]/.test(c) ? .32 : .72);
  return Math.max(1, em).toFixed(2);
}

/* ── LE CHIFFRE POSÉ SUR SA CARTE ────────────────────────────────────────
   Le chiffre et son unité ; à côté, ce qu'il a fait (« −1,5 % ») ; sa courbe
   dessous ; puis l'écart en valeur et ce à quoi il se compare, son repère,
   sa date. La phrase entière et sa source attendent derrière « Détail et
   source ». Hors d'une carte (la projection), tout se lit d'un coup :
   sousLeChiffreHtml. */

// La carte où un rendu se pose, ou null.
function carteDe(el) {
  return el && typeof el.closest === 'function' ? el.closest('.card') : null;
}

// L'écart en valeur (`delta_abs`), dans l'unité du chiffre : des points pour un taux. → du HTML, ou ''.
function ecartEnValeurHtml(d, poser) {
  const v = typeof d.delta_abs === 'number' && Number.isFinite(d.delta_abs) ? d.delta_abs : null;
  if (v === null || (v === 0 && !d.delta_pct)) return '';
  const propre = uniteDeLEcart(d.unit);
  const unite = typeof d.delta_abs_unite === 'string' ? d.delta_abs_unite : (propre === '%' ? 'pt' : propre);
  return `<span class="delta${sensDuChangement(v, d)}">${signeHtml(v)}${unite ? ` ${poser(unite)}` : ''}</span>`;
}

// « comparé à 2025 » → « vs 2025 » : une date, un exercice se comparent en deux lettres ; le reste garde ses mots.
// Une longue garde ses premiers mots : la suite, une incise ou un second membre, se lit dans la phrase entière.
function comparaisonCourte(texte) {
  const entier = String(texte || '');
  const court = entier.length > 64 ? entier.split(/\s*[(:;]|\s[—–]\s|,\s/)[0].trim() : entier;
  const m = /^comparée?s?\s+(?:à|au)\s+(.+)$/iu.exec(court);
  return m && (DATE_EN_TETE.test(m[1]) || /^(?:l[’']année\s+)?N-1(?!\d)/i.test(m[1])) ? `vs ${m[1]}` : court;
}

// « fourchette 84,2 à 86,1 M€, rejouée… » → « Entre 84,2 et 86,1 M€ », ou ''.
function fourchetteDite(texte) {
  for (const p of String(texte ?? '').split(/\s+·\s+/)) {
    const m = /^fourchette\s*:?\s+(?:de\s+)?(\S.*?)\s+à\s+((?:[^,(]|,(?=\d))+)/i.exec(p.trim());
    if (m) return `Entre ${m[1]} et ${m[2].trim()}`;
  }
  return '';
}

/* Une unité qui fait une phrase : son signe se lit à côté du chiffre, ses
   mots sur la ligne d'après. « € HT par commande » → [« € HT », « par
   commande »] ; « tickets livrés en novembre » → ['', la phrase]. */
const SIGNE_D_UNITE = /^((?:[%‰×€]|[kM]€|Md€|pts?|bps)(?:\s+(?:HT|TTC))?(?:\/(?:an|mois|semaine|jour|j|h))?)(?:\s+(\S.*))?$/u;
function uniteDecoupee(unite) {
  const u = String(unite ?? '').trim();
  const m = SIGNE_D_UNITE.exec(u);
  if (m) return [m[1], m[2] || ''];
  return u.length > 14 && /\s/.test(u) ? ['', u] : [u, ''];
}
// Ce que porte un écart : le signe, ou le premier mot (« +12 tickets »). « × » n'est pas l'unité d'un écart.
function uniteDeLEcart(unite) {
  const [signe, mots] = uniteDecoupee(unite);
  if (signe) return signe === '×' ? '' : signe;
  return (/^\p{L}[\p{L}’'-]*/u.exec(mots) || [''])[0];
}

/* L'unité d'un chiffre. Un signe (M€, %) se lit à côté ; un mot, plus petit ;
   un mot que le nom de la carte dit déjà (« Clients actifs », 2 350
   clients) ne se redit qu'à l'oreille, et dans ce qu'on copie. */
function uniteDuChiffreHtml(carte, unite, poser) {
  const u = uniteDecoupee(unite)[0];
  if (!u) return '';
  const nu = (t) => String(t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  const racines = (t) => (nu(t).match(/[a-z]{3,}/g) || []).map((m) => m.replace(/(?:s|x)$/, ''));
  if (!/^\p{L}{3,}/u.test(u)) return `<span class="unit">${poser(u)}</span>`;
  const nom = carte && typeof carte.querySelector === 'function' ? carte.querySelector('.ck-label') : null;
  const dits = new Set(racines(nom && nom.textContent));
  const deja = racines(u).length > 0 && racines(u).every((m) => dits.has(m));
  return deja ? `<span class="unit lecteur-seul"> ${poser(u)}</span>` : `<span class="unit" data-mot> ${poser(u)}</span>`;
}

// « Détail et source » : ce qu'une carte ne montre pas d'emblée. Rien à ajouter : rien.
function detailEtSourceHtml(contenu, nom) {
  return contenu ? `<details class="ck-plus"><summary>${escHtml(nom || 'Détail et source')}</summary>${contenu}</details>` : '';
}

/* La phrase d'un tableau, d'un graphique (`subtitle` : ses dates, sa source),
   sous lui et à la demande. Sur une carte seulement ; un tableau que son
   filtre réécrit la repose (drawTable, sans `textes`). */
const PHRASES = new WeakMap();
const COLONNES = new WeakMap();   // les titres de colonnes que le tableau montre en court
const plusDe = (el) => Array.from((el && el.children) || []).find((c) => c.classList && c.classList.contains('ck-plus')) || null;
// Celui qu'une carte composée a écrit elle-même, dans la vue qui se lit.
const plusOuvrable = (el) => plusDe(el) || (typeof el.querySelectorAll !== 'function' ? null
  : Array.from(el.querySelectorAll('.ck-plus')).filter((p) => !p.closest('[hidden]')).pop() || null);
function poserLaPhrase(el, textes, colonnes) {
  if (!el || typeof el !== 'object') return;
  if (textes) PHRASES.set(el, textes.filter((t) => typeof t === 'string' && t.trim()));
  if (colonnes) COLONNES.set(el, colonnes);
  const dites = PHRASES.get(el) || [];
  const entieres = COLONNES.get(el) || [];
  const avant = plusDe(el);
  const ouvert = !!(avant && avant.open);
  if (avant) avant.remove();
  if (!(dites.length || entieres.length) || !carteDe(el)) return;
  el.insertAdjacentHTML('beforeend', detailEtSourceHtml(dites.map((t) => `<div class="subtitle">${phraseHtml(t)}</div>`).join('')
    + (entieres.length ? `<div class="ck-colonnes"><p>Les colonnes, en entier</p><ul>${
      entieres.map((t) => `<li>${texteHtml(t)}</li>`).join('')}</ul></div>` : '')));
  if (ouvert) plusDe(el).open = true;
}

/* Une valeur écrite avec son unité (« +6,7 % », « 9,0 M€ ») : l'unité se lit
   à part, en léger, et ne se dit pas deux fois. → [valeur, unité]. */
function valeurEtUnite(valeur, unite) {
  const v = String(valeur ?? '').trim();
  const u = String(unite ?? '').trim();
  if (u && v.length > u.length && v.endsWith(u) && /\d\s*$/.test(v.slice(0, -u.length))) return [v.slice(0, -u.length).trim(), unite];
  const m = u ? null : /^([+\-−–≈~<>≤≥]?\s?\d[\d\s.,]*)\s*(\D.*)$/u.exec(v);
  return m && SIGNE_D_UNITE.test(m[2]) ? [m[1].trim(), m[2]] : [valeur, unite];
}

/* `p` : {valeur, poser, evolution, courbe, piste, repere, note} — `poser`
   échappe un texte de la charge comme son rendu l'entend, le reste est du
   HTML déjà fait. Une carte large montre aussi les autres morceaux de sa
   phrase : elle en a la place. */
function chiffreDeCarteHtml(carte, d, p) {
  const { poser } = p;
  const [valeur, unite] = valeurEtUnite(p.valeur, d.unit);
  const S = sousLeChiffre(d.subtitle);
  const ecart = ecartEnValeurHtml(d, poser);
  const mots = comparaisonCourte(S.comparaison);
  const fourchette = fourchetteDite(d.subtitle);
  const morceaux = String(d.subtitle ?? '').split(/\s+·\s+/).map((x) => x.trim()).filter(Boolean);
  const largeur = Number(carte && carte.getAttribute('data-largeur')) || 0;
  const suite = largeur < 6 ? [] : morceaux.filter((x) => !x.startsWith('⚠') && !/^sources?\s*:/i.test(x)
    && !/^fourchette\s/i.test(x) && !COMPARE_DIT.test(x) && !x.toLowerCase().includes(S.date.toLowerCase().split(',')[0]));
  const situe = [fourchette || S.date, ...suite].filter(Boolean);
  const change = ecart || p.evolution;
  const lignes = (change ? `<p class="chiffre-evolution">${change}${
    mots ? `<span class="chiffre-mots"> ${poser(mots)}</span>` : ''}</p>` : '')
    + (p.repere || '')
    + (situe.length ? `<p class="chiffre-date">${situe.map((x) => poser(x)).join('<span class="chiffre-entre"> · </span>')}</p>` : '')
    + (S.alerte ? `<p class="chiffre-alerte">${poser(S.alerte)}</p>` : '');
  // Une phrase que la carte dit déjà toute ne se cache pas une seconde fois.
  const reste = morceaux.length > 1 || !!p.note || (morceaux.length === 1 && morceaux[0].toLowerCase() !== S.date.toLowerCase());
  const tout = reste ? `${d.subtitle ? `<div class="subtitle">${poser(d.subtitle)}</div>` : ''}${p.note || ''}` : '';
  const mesure = uniteDecoupee(unite)[1];
  return `<div class="chiffre-tete"><div class="big" style="--large:${largeurDuChiffre(valeur)}">${poser(valeur)}${
    uniteDuChiffreHtml(carte, unite, poser)}</div>${ecart ? p.evolution : ''}</div>${
    mesure ? `<p class="chiffre-unite">${poser(mesure)}</p>` : ''}${p.courbe || ''}${p.piste || ''}${
    lignes ? `<div class="chiffre-sous">${lignes}</div>` : ''}${detailEtSourceHtml(tout)}`;
}

/* Le chiffre. Sa valeur, son unité et son sous-titre sont du TEXTE : ce
   rendu en échappe les chevrons, et le module n'y pose pas de balise. */
function renderScalar(el, d) {
  const carte = carteDe(el);
  if (carte) {
    el.innerHTML = chiffreDeCarteHtml(carte, d, { valeur: chiffreDit(d.value), poser: phraseHtml, evolution: evolutionHtml(d) });
    return;
  }
  el.innerHTML = `<div class="big" style="--large:${largeurDuChiffre(fmt(d.value))}">${fmtHtml(d.value)}<span class="unit">${
    texteHtml(d.unit || '')}</span></div>${sousLeChiffreHtml(d, evolutionHtml(d), texteHtml)}`;
}

/* Total d'une colonne empilée, datasets MASQUÉS exclus : sinon décocher une
   catégorie dans la légende laisserait des parts qui n'additionnent plus 100. */
function totalEmpile(chart, i) {
  return chart.data.datasets.reduce(
    (s, ds, j) => s + (chart.isDatasetVisible(j) ? Number(ds.data[i]) || 0 : 0), 0);
}

/* ── LES COULEURS ET LES NOMBRES DES RENDUS ──────────────────────────────
   Chart.js peint sur un canevas : il ne lit pas `var(--…)`. Une couleur
   qu'un payload donne par NOM — `serie-3`, `good`, `bleu`, un état `bon`,
   `moyen`… — se résout donc ici en couleur calculée depuis les jetons ; une
   couleur littérale (un code hexadécimal, une fonction de couleur) passe
   telle quelle. Le HTML des cartes, lui, garde le nom en `var(--…)`
   (varEtat) : il suit le thème sans être redessiné.

   La transparence se CALCULE (alpha), elle ne se concatène plus : `c +
   'cc'` ne valait que pour un jeton écrit en hexadécimal à six chiffres —
   trois chiffres, une fonction de couleur, oklch ou color-mix donnaient une
   couleur invalide, et le graphe se peignait en noir sans un mot. */

/* Les états d'un payload → les jetons de leur couleur, du préféré au repli.
   `warn-vif` et `bleu` sont facultatifs au contrat : sans eux, l'état prend
   `warn` et `accent`. Un nom inconnu se lit en neutre. */
const COULEURS_DES_ETATS = {
  bon: ['good'], fait: ['good'], atteint: ['good'],
  moyen: ['warn-vif', 'warn'], attention: ['warn-vif', 'warn'], en_cours: ['warn-vif', 'warn'],
  progres: ['warn-vif', 'warn'],
  mauvais: ['bad'], retard: ['bad'], bloque: ['bad'],
  neutre: ['muted'], a_faire: ['muted'],
  info: ['bleu', 'accent'], decide: ['bleu', 'accent'],
};

/* Un état ou un nom de jeton → sa couleur en CSS, `var(--…)` avec ses
   replis. Le nom vient du payload et finit dans un attribut `style` : seul
   un nom simple passe, le reste se lit en neutre. */
function varEtat(etat) {
  const noms = COULEURS_DES_ETATS[etat]
    || (typeof etat === 'string' && /^[a-z][a-z0-9-]*$/i.test(etat) ? [etat] : ['muted']);
  return noms.reduceRight((repli, n) => (repli ? `var(--${n}, ${repli})` : `var(--${n})`), '');
}

/* Les jetons lus un à un, mémoïsés avec jetons() : `oublierJetons()` (un
   changement de thème) les oublie du même coup. */
const _jetonsLus = new WeakMap();
function lireJeton(nom) {
  const J = jetons();
  let lus = _jetonsLus.get(J);
  if (!lus) { lus = {}; _jetonsLus.set(J, lus); }
  if (!(nom in lus)) {
    let v = '';
    try { v = getComputedStyle(document.documentElement).getPropertyValue(`--${nom}`).trim(); } catch (_e) { v = ''; }
    lus[nom] = v;
  }
  return lus[nom];
}

/* Une couleur concrète pour le canevas, depuis ce qu'un payload écrit :
   `serie-N`, un état (`bon`, `moyen`…), un nom de jeton (`good`, `muted`,
   `text`, `bleu`, `--violet`, `var(--corail)`), ou une couleur littérale
   (rendue telle quelle). `repli` : la couleur d'un nom que l'instance ne
   déclare pas (par défaut l'accent). */
function couleurJeton(nom, repli) {
  const J = jetons();
  const defaut = repli === undefined || repli === null ? J.accent : repli;
  if (nom === null || nom === undefined || nom === '') return defaut;
  const s = String(nom).trim();
  const rang = /^serie-(\d+)$/.exec(s);
  if (rang) return serie(Math.max(0, parseInt(rang[1], 10) - 1));
  const enVar = /^var\(\s*--([\w-]+)/.exec(s);
  const noms = COULEURS_DES_ETATS[s]
    || (enVar ? [enVar[1]] : (/^-{0,2}[a-z][\w-]*$/i.test(s) ? [s.replace(/^-+/, '')] : null));
  if (!noms) return s;
  for (const n of noms) {
    const v = lireJeton(n);
    if (v) return v;
  }
  // Les jetons du contrat ont leur repli neutre (jetons()) : une instance
  // qui n'a rien déclaré reste lisible.
  const connus = { text: J.texte, texte: J.texte, muted: J.muted, grille: J.grille, panel: J.panel,
    panel2: J.panel2, bg: J.bg, border: J.border, accent: J.accent, good: J.good, warn: J.warn, bad: J.bad };
  for (const n of noms) if (connus[n]) return connus[n];
  // Un mot que le navigateur comprend seul (une couleur nommée CSS) passe ;
  // un jeton que l'instance ne déclare pas prend le repli.
  return !COULEURS_DES_ETATS[s] && !enVar && rgbDe(s) ? s : defaut;
}

/* Une couleur → [r, g, b, a] (a de 0 à 1), ou null si illisible.
   L'écriture hexadécimale et la fonction rgb se lisent ici ; toute autre
   (oklch, hsl, color-mix, couleur nommée) passe par un canevas d'un pixel,
   qui la lit comme le navigateur la peindrait. Sans canevas (les tests),
   null. */
const _rgbLus = new Map();
let _sondeCouleur = null;
function rgbDe(c) {
  const s = String(c === null || c === undefined ? '' : c).trim();
  if (!s) return null;
  if (_rgbLus.has(s)) return _rgbLus.get(s);
  let rgb = null;
  const hexa = /^#([0-9a-f]+)$/i.exec(s);
  const fonc = /^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)(?:\s*[,/]\s*([\d.]+)(%?))?\s*\)$/i.exec(s);
  if (hexa && [3, 4, 6, 8].includes(hexa[1].length)) {
    const x = hexa[1].length <= 4 ? hexa[1].split('').map((ch) => ch + ch).join('') : hexa[1];
    rgb = [0, 2, 4].map((i) => parseInt(x.slice(i, i + 2), 16))
      .concat(x.length === 8 ? parseInt(x.slice(6, 8), 16) / 255 : 1);
  } else if (fonc) {
    const a = fonc[4] === undefined ? 1 : Number(fonc[4]) / (fonc[5] ? 100 : 1);
    rgb = [Number(fonc[1]), Number(fonc[2]), Number(fonc[3]), Math.max(0, Math.min(1, a))];
  } else if (!hexa) {
    rgb = rgbParLeCanevas(s);
  }
  if (_rgbLus.size > 256) _rgbLus.clear();
  _rgbLus.set(s, rgb);
  return rgb;
}

function rgbParLeCanevas(s) {
  try {
    if (_sondeCouleur === null) {
      const cv = typeof document !== 'undefined' && document && typeof document.createElement === 'function'
        ? document.createElement('canvas') : null;
      const cx = cv && typeof cv.getContext === 'function' ? cv.getContext('2d', { willReadFrequently: true }) : null;
      if (cx) { cv.width = 1; cv.height = 1; }
      _sondeCouleur = cx || false;
    }
    if (!_sondeCouleur) return null;
    const cx = _sondeCouleur;
    // Une couleur que le canevas refuse laisse `fillStyle` inchangé : on
    // part d'une valeur connue pour le voir.
    cx.fillStyle = 'transparent';
    const avant = cx.fillStyle;
    cx.fillStyle = s;
    if (cx.fillStyle === avant && !/^transparent$/i.test(s)) return null;
    cx.clearRect(0, 0, 1, 1);
    cx.fillRect(0, 0, 1, 1);
    const p = cx.getImageData(0, 0, 1, 1).data;
    return [p[0], p[1], p[2], p[3] / 255];
  } catch (_e) {
    return null;
  }
}

/* `c` à l'opacité `a` (0 à 1, multipliée par la sienne). Une couleur que
   rien ne sait lire passe par color-mix, que le navigateur résout. */
function alpha(c, a) {
  const n = Number(a);
  const k = Number.isFinite(n) ? Math.max(0, Math.min(1, n)) : 1;
  const rgb = rgbDe(c);
  if (!rgb) return `color-mix(in srgb, ${c} ${Math.round(k * 100)}%, transparent)`;
  const octet = (x) => Math.max(0, Math.min(255, Math.round(x))).toString(16).padStart(2, '0');
  return '#' + [rgb[0], rgb[1], rgb[2], rgb[3] * k * 255].map(octet).join('');
}

/* Le remplissage d'une courbe : sa couleur, qui s'efface vers l'axe. Avant la
   première mise en page, l'aire du graphique n'est pas connue : une teinte. */
function degrade(c) {
  return (contexte) => {
    const { ctx, chartArea } = (contexte && contexte.chart) || {};
    if (!chartArea || !ctx || typeof ctx.createLinearGradient !== 'function') return alpha(c, 0.1);
    const g = ctx.createLinearGradient(0, chartArea.top, 0, chartArea.bottom);
    g.addColorStop(0, alpha(c, 0.24));
    g.addColorStop(1, alpha(c, 0.02));
    return g;
  };
}

/* Le même remplissage, d'un seul tenant : une courbe dont la fin est prévue se
   trace en deux morceaux (plein, puis pointillé), et Chart.js remplirait
   chacun à part, avec un filet blanc entre les deux. */
function remplirLaCourbe(chart, j, teinte) {
  if (!chart.isDatasetVisible(j)) return;
  const c2 = chart.ctx;
  const bas = chart.chartArea.bottom;
  let avant = null;
  const fermer = () => { if (avant) { c2.lineTo(avant.x, bas); c2.closePath(); c2.fill(); } avant = null; };
  c2.save();
  c2.fillStyle = teinte({ chart });
  chart.getDatasetMeta(j).data.forEach((p, i) => {
    const v = chart.data.datasets[j].data[i];
    if (v === null || v === undefined) { fermer(); return; }
    if (!avant) { c2.beginPath(); c2.moveTo(p.x, bas); c2.lineTo(p.x, p.y); } else {
      c2.bezierCurveTo(avant.cp2x ?? avant.x, avant.cp2y ?? avant.y, p.cp1x ?? p.x, p.cp1y ?? p.y, p.x, p.y);
    }
    avant = p;
  });
  fermer();
  c2.restore();
}

// Encre ou panneau selon la luminance du fond — une part écrite en clair
// sur une teinte claire serait illisible en projection. Une couleur qu'on ne
// sait pas lire prend le panneau : plus de blanc posé en dur.
function encreSur(couleur) {
  const rgb = rgbDe(couleur);
  if (!rgb) return jetons().panel;
  const l = (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]) / 255;
  return l > 0.6 ? jetons().texte : jetons().panel;
}

/* La police des graphes est celle de la page (`--police`) : Chart.js
   dessinait en Helvetica à côté d'un texte en Inter. Lue au rendu, pas au
   chargement — la feuille, et la police, n'y sont pas encore. Les défauts
   de Chart.js n'ont qu'un seul poseur, appliquerDefautsGraphes (voir
   L'APPARENCE) : on le rappelle ici, puis la police rendue se pose aussi
   dans chaque objet `font` de la configuration. */
function policeDesGraphes() {
  appliquerDefautsGraphes();
  let p = lireJeton('police');
  if (!p) { try { p = getComputedStyle(document.body).fontFamily || ''; } catch (_e) { p = ''; } }
  return p;
}

/* Un nombre à la française selon le format que le payload déclare :
   `eur` (euros entiers), `eur_k` (compact : k€, M€ — les axes, les
   étiquettes), `pct`, sinon le format général. `decimales` fixe la
   précision. Une valeur absente se dit « — », jamais 0. */
function fmtValeur(v, format, decimales) {
  if (v === null || v === undefined || v === '') return '—';
  if (typeof v !== 'number') return String(v);
  if (!Number.isFinite(v)) return '—';
  const dec = Number.isInteger(decimales) && decimales >= 0
    ? { minimumFractionDigits: decimales, maximumFractionDigits: decimales } : null;
  const nombre = (x, defaut) => x.toLocaleString('fr-FR', dec || defaut);
  if (format === 'eur') return `${nombre(v, { maximumFractionDigits: 0 })} €`;
  if (format === 'eur_k') {
    const a = Math.abs(v);
    if (a >= 1e6) return `${(v / 1e6).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} M€`;
    if (a >= 1e4) return `${(v / 1e3).toLocaleString('fr-FR', { maximumFractionDigits: 0 })} k€`;
    if (a >= 1e3) return `${(v / 1e3).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} k€`;
    return `${Math.round(v).toLocaleString('fr-FR')} €`;
  }
  if (format === 'pct') return `${nombre(v, { maximumFractionDigits: 1 })} %`;
  return dec ? nombre(v) : fmt(v);
}

/* ── Réel et prévu ───────────────────────────────────────────────────────
   Une convention pour toutes les cartes : un point est PRÉVU quand son mois
   (`mois[i]`, à défaut `labels[i]`) est dans `prevus` [AAAA-MM] ou que
   `phases[mois]` vaut « prevision ». `prevus` peut aussi être une liste de
   booléens alignée sur les points. Un mois « preparation » — un mois réel
   hors de l'activité courante (amorçage, mise en route, arrêt) — est du
   réel : il se dit, il ne se hachure pas. */
function indicesPrevus(d, n) {
  const ix = new Set();
  if (!d || typeof d !== 'object') return ix;
  const cles = Array.isArray(d.mois) && d.mois.length === n ? d.mois
    : (Array.isArray(d.labels) ? d.labels : []);
  if (Array.isArray(d.prevus)) {
    if (d.prevus.length === n && d.prevus.every((x) => typeof x === 'boolean')) {
      d.prevus.forEach((x, i) => { if (x) ix.add(i); });
    } else {
      const liste = new Set(d.prevus.map(String));
      cles.forEach((m, i) => { if (liste.has(String(m))) ix.add(i); });
    }
  }
  if (d.phases && typeof d.phases === 'object') {
    cles.forEach((m, i) => { if (d.phases[m] === 'prevision') ix.add(i); });
  }
  return ix;
}

/* Les points d'un mois « preparation » (`phases`) : du réel, dessiné comme
   tel, mais hors de l'activité courante — l'infobulle le dit, pour qu'il ne
   passe pas pour un mois représentatif. Un point prévu n'en est pas. */
function indicesPreparation(d, n, prevus) {
  const ix = new Set();
  if (!d || typeof d !== 'object' || !d.phases || typeof d.phases !== 'object') return ix;
  const cles = Array.isArray(d.mois) && d.mois.length === n ? d.mois
    : (Array.isArray(d.labels) ? d.labels : []);
  cles.forEach((m, i) => {
    if (d.phases[m] === 'preparation' && !(prevus && prevus.has(i))) ix.add(i);
  });
  return ix;
}

/* Le remplissage d'une barre prévue : des hachures de sa couleur, sur un
   motif de canevas ; sans canevas, la couleur éclaircie. */
const OPACITE_PREVU = 0.38;
function hachures(c) {
  try {
    const cv = document.createElement('canvas');
    const cx = cv && typeof cv.getContext === 'function' ? cv.getContext('2d') : null;
    if (!cx || typeof cx.createPattern !== 'function') return alpha(c, OPACITE_PREVU);
    cv.width = 8;
    cv.height = 8;
    cx.fillStyle = alpha(c, 0.16);
    cx.fillRect(0, 0, 8, 8);
    cx.strokeStyle = alpha(c, 0.75);
    cx.lineWidth = 1.6;
    cx.beginPath();
    cx.moveTo(-2, 10); cx.lineTo(10, -2);
    cx.moveTo(-2, 2); cx.lineTo(2, -2);
    cx.moveTo(6, 10); cx.lineTo(10, 6);
    cx.stroke();
    return cx.createPattern(cv, 'repeat') || alpha(c, OPACITE_PREVU);
  } catch (_e) {
    return alpha(c, OPACITE_PREVU);
  }
}

/* Une ligne d'infobulle par point : un texte, ou une liste de lignes. */
function lignesInfobulle(v) {
  if (v === null || v === undefined || v === '') return [];
  return (Array.isArray(v) ? v : [v]).map((x) => String(x));
}

/* ── L'année d'avant ─────────────────────────────────────────────────────
   Une série « N-1 » n'est là que pour comparer : elle se dessine derrière,
   pâle, en pointillé pour une courbe. Seule de son espèce, elle est grise ;
   à plusieurs, chacune prend la teinte de la série qu'elle compare. Une
   couleur que la charge donne prime. « … vs N-1 » n'en est pas une : c'est
   un écart, une série comme une autre. `noms` : ceux du graphique — quand ils
   disent deux années qui se suivent (« 2026 » et « 2025 », « Ventes 2026 » et
   « Ventes 2025 »), la plus ancienne compare. */
const anDeSerie = (nom) => Number((/\b(20\d\d)\b/.exec(String(nom ?? '').replace(/\([^)]*\)/g, ' ')) || [])[1]) || 0;
function serieDAvant(nom, noms) {
  const s = String(nom === null || nom === undefined ? '' : nom);
  if (/\bun an plus tôt\b/i.test(s)) return true;
  if (/\bN-1\b/.test(s)) return !/\b(?:vs|contre|sur)\.?\s+N-1\b/i.test(s);
  const an = anDeSerie(s);
  if (!an || !Array.isArray(noms) || new Set(noms.map(anDeSerie).filter(Boolean)).size !== 2) return false;
  return noms.some((n) => anDeSerie(n) === an + 1 && mesureDeSerie(n) === mesureDeSerie(s));
}

// Ce que mesure une série, sans son année : « Ventes 2026 », « Ventes N-1 (2025) », « Ventes, un an plus tôt » → « ventes ».
function mesureDeSerie(nom) {
  return String(nom === null || nom === undefined ? '' : nom).replace(/\([^)]*\)/g, ' ')
    .replace(/,?\s*\bun an plus tôt\b/i, ' ').replace(/\s[—–:].*$/, ' ').replace(/\b(?:20\d\d|N-1|N)\b/g, ' ')
    .replace(/\s+/g, ' ').trim().toLowerCase();
}

/* La légende, en HTML au-dessus du graphique : une entrée par série, un trait
   pour une courbe, un carré pour une barre. Un clic masque la série, un
   second la remet. `items` : ceux que décrit la légende du graphique. */
function legendeDuGraphe(hote, items, basculer) {
  if (!hote || typeof hote.querySelectorAll !== 'function') return;
  hote.innerHTML = items.map((x, i) => {
    const forme = x.pointStyle === 'line' ? (x.lineDash && x.lineDash.length ? 'pointille' : 'trait') : 'carre';
    const part = (j) => `${Math.round((100 * j) / x.peintes.length)}%`;
    const peint = x.peintes ? `;background:linear-gradient(90deg, ${x.peintes.map((c, j) => `${c} ${part(j)} ${part(j + 1)}`).join(', ')})` : '';
    const dit = `<i data-forme="${x.datasetIndex === undefined && forme === 'carre' ? 'prevu' : forme}" style="${
      escHtml(`--c:${x.couleur || ''}${peint}`)}"></i>${escHtml(phraseDite(x.text))}`;
    return x.datasetIndex === undefined ? `<span class="graphe-serie">${dit}</span>`
      : `<button type="button" class="graphe-serie" data-serie="${i}" aria-pressed="true" title="Masquer ou remettre cette série">${dit}</button>`;
  }).join('');
  hote.querySelectorAll('button[data-serie]').forEach((b) => {
    b.onclick = () => b.setAttribute('aria-pressed', String(basculer(items[Number(b.dataset.serie)].datasetIndex)));
  });
}

/* La bulle d'un point, en HTML : son nom, une ligne par série, la valeur à
   droite. Rien n'y est du HTML de la charge : tout s'échappe. */
function bulleDuGraphe(hote, contexte, contenu) {
  const { chart, tooltip } = contexte;
  let b = hote.querySelector('.graphe-bulle');
  if (!b) {
    b = document.createElement('div');
    b.className = 'graphe-bulle';
    hote.appendChild(b);
  }
  if (!tooltip || tooltip.opacity === 0 || !(tooltip.dataPoints || []).length) { b.hidden = true; return; }
  const c = contenu(tooltip.dataPoints);
  b.innerHTML = `<p class="graphe-bulle-titre">${escHtml(c.titre)}</p>${c.lignes.map((l) => `<p class="graphe-bulle-ligne"${
    l.etat ? ` data-etat="${l.etat}"` : ''}>${l.couleur ? `<i style="--c:${escHtml(l.couleur)}"></i>` : ''}<span>${
    escHtml(l.nom)}</span><b>${escHtml(l.valeur)}</b></p>`).join('')}${
    c.suite.map((t) => `<p class="graphe-bulle-suite">${escHtml(t)}</p>`).join('')}`;
  b.hidden = false;
  // À droite du point, ou à gauche s'il n'y a plus la place ; jamais hors du graphique.
  const large = b.offsetWidth || 0;
  const haut = b.offsetHeight || 0;
  const x = tooltip.caretX + 14 + large <= chart.width ? tooltip.caretX + 14 : Math.max(0, tooltip.caretX - 14 - large);
  const y = Math.max(0, Math.min(tooltip.caretY - haut / 2, chart.height - haut));
  b.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
}

/* Le chiffre en tête d'un graphique (`tete`, facultatif) : ce que la courbe
   raconte, en un nombre. `valeurs` et `contre`, un nombre par point : la page
   les somme sur les points montrés, elle suit donc la période ; l'évolution
   compare les points que les deux portent. `diviseur`, `unite`, `decimales`
   disent comment l'écrire (48,25 M€), `precision` ce qui suit la
   comparaison (« en 2025, aux mêmes dates »), `good_direction` son sens. */
function teteDuGrapheHtml(t) {
  if (!t || typeof t !== 'object' || !Array.isArray(t.valeurs)) return '';
  const plein = (v) => typeof v === 'number' && Number.isFinite(v);
  const contre = Array.isArray(t.contre) ? t.contre : [];
  const somme = (l, garder) => l.reduce((s, v, i) => (plein(v) && garder(i) ? s + v : s), 0);
  if (!t.valeurs.some(plein)) return '';
  const dire = (v) => {
    const n = Number(t.decimales) >= 0 ? Number(t.decimales) : 0;
    return (v / (Number(t.diviseur) || 1)).toLocaleString('fr-FR', { minimumFractionDigits: n, maximumFractionDigits: n });
  };
  const unite = t.unite ? String(t.unite) : '';
  const deux = (i) => plein(t.valeurs[i]) && plein(contre[i]);
  const avant = somme(contre, deux);
  const evolution = avant ? evolutionHtml({ good_direction: t.good_direction,
    delta_pct: Math.round((1000 * (somme(t.valeurs, deux) - avant)) / Math.abs(avant)) / 10 }) : '';
  return `<div class="graphe-tete"><div class="big">${escHtml(dire(somme(t.valeurs, () => true)))}${
    unite ? `<span class="unit"> ${escHtml(unite)}</span>` : ''}</div>${evolution
    ? `<p>${evolution} vs ${escHtml(`${dire(avant)}${unite ? ` ${unite}` : ''}${t.precision ? ` ${t.precision}` : ''}`)}</p>` : ''}</div>`;
}

/* ── Le graphique (line, bar, et tout type qui n'a pas son rendu) ────────
   Le contrat de la charge : `labels`, `series` [{name,
   values, kind: bar|line, dash, axis: y|y2, couleur, etats, empile,
   remplir, points}], et, tous facultatifs : `colors` (un nom par série),
   `y2` (le nom de la série qui a l'autre échelle : moitiesDuGraphe),
   `format`/`format2` ∈ {eur, eur_k, pct}, `titre_y`/`titre_y2`
   (`y_format`/`y2_format` et `y_title`/`y2_title` restent lus, et priment
   quand une charge porte les deux),
   `min`/`max`/`min2`/`max2`, `stacked` (tout empilé, avec la part dans
   chaque segment) ou `empile`, `horizontal` (sans lui, des barres aux noms
   longs se couchent seules : barresCouchees), `x_title` (ce que comptent les
   libellés du bas), `etiquettes` ('ratio', true,
   ou le nom d'une série), `references` [{valeur, libelle, couleur, axis,
   plein}], `infobulles` (par point : un texte ou des lignes, dessinés sur
   le canevas, jamais du HTML), `mois` + `prevus` ou `phases` ({mois:
   reel|prevision|preparation} : un mois prévu se hachure ou se pointille,
   son infobulle porte `libelle_prevu` — « (prév.) » par défaut — et la
   légende une entrée `legende_prevu` — « prévu » ; un mois
   « preparation » est du réel, dessiné comme tel, que l'infobulle dit
   hors de l'activité courante par `libelles.preparation` — « hors
   activité courante » par défaut), `unit`, `hauteur`, `vide_txt` (défaut
   « Aucune donnée à tracer. »). Une couleur (`colors`, `couleur`,
   `etats`, `references[].couleur`) se donne par son nom, que
   `couleurJeton` résout ; une couleur littérale (un code hexadécimal, une
   fonction de couleur) passe telle quelle. `tete` : le chiffre que la
   courbe raconte (teteDuGrapheHtml). Les valeurs se lisent à droite, le nom
   de leur axe à plat, au-dessus. `axis: 'y2'` et ce qui finit en 2 (`y2`,
   `format2`, `titre_y2`, `unit2`, `min2`, `max2`) : une seconde mesure, dans
   son propre dessin (moitiesDuGraphe).
   Une courbe colorée point par point (`etats`) garde dans la légende sa
   couleur de BASE, celle de sa ligne ; des barres toutes peintes par leur
   état y montrent ces couleurs-là. */
/* Un moment, tel qu'un axe l'écrit : court et à plat. « 2026-12 (partiel) »
   → « déc. 26 », « décembre (au 30/12) » → « déc. », « 2026-S28 » → « S28 ».
   L'infobulle garde le libellé entier (momentLong). → '' : pas un moment. */
const SANS_SA_NOTE = /\s*\([^()]*\)$/;
const UN_MOIS_DIT = /^(janv|f[ée]vr|mars|avr|mai|juin|juil|ao[ûu]t|sept|oct|nov|d[ée]c)(?:ier|il|let|embre|obre|\.)?(?:\s+(?:20)?(\d{2}))?$/i;
function momentCourt(libelle) {
  if (typeof libelle !== 'string') return '';
  const l = libelle.trim().replace(SANS_SA_NOTE, '');
  if (PERIODE_MOIS_RX.test(l)) return periodeMoisCourt(l);
  if (/^[≤≥<>]?\s?(?:19|20)\d{2}$/.test(l)) return l;
  const trimestre = /^20(\d{2})[\s-]?[TQ]([1-4])$/.exec(l) || null;
  if (trimestre) return `T${trimestre[2]} ${trimestre[1]}`;
  const semaine = /^\d{4}-[SW](\d{1,2})$/.exec(l) || /^sem\.\s+du\s+(\d{1,2}\/\d{2})$/.exec(l);
  if (semaine) return l.startsWith('sem') ? semaine[1] : `S${Number(semaine[1])}`;
  const m = UN_MOIS_DIT.exec(l);
  if (!m) return '';
  const nu = (t) => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace('.', '');
  const mois = MOIS_COURTS.find((c) => nu(c).startsWith(nu(m[1])) || nu(m[1]).startsWith(nu(c)));
  return mois ? `${mois}${m[2] ? ` ${m[2]}` : ''}` : '';
}
// « 2026-12 (au 30/12) » → « déc. 2026 (au 30/12) » ; les autres libellés passent tels quels.
function momentLong(libelle) {
  const m = /^(\d{4}-\d{2})(\s*\([^()]*\))?$/.exec(String(libelle ?? '').trim());
  return m && PERIODE_MOIS_RX.test(m[1]) ? `${periodeLibelle({ debut: m[1], fin: m[1] })}${m[2] || ''}` : libelle;
}

/* Un nom trop long pour sa ligne, coupé entre ses mots, jamais dans un
   nombre (« 1 480 ») ; une valeur ne quitte son unité que faute de place.
   Au plus `max` lignes, la dernière finit par « … » s'il en reste. */
function enLignes(texte, large, max = 3) {
  const lignes = [''];
  const mots = espacesLiees(texte).split(/[ \t\r\n]+/).flatMap((m) => (m.length > large ? m.split('\u00a0') : [m]));
  for (const mot of mots) {
    const fin = lignes[lignes.length - 1];
    if (!fin) lignes[lignes.length - 1] = mot;
    else if (`${fin} ${mot}`.length <= large) lignes[lignes.length - 1] = `${fin} ${mot}`;
    else lignes.push(mot);
  }
  if (lignes.length <= max) return lignes;
  const fin = lignes.slice(max - 1).join(' ').slice(0, Math.max(1, large - 1)).replace(/[\s,;:([]+$/, '');
  return [...lignes.slice(0, max - 1), `${fin}…`];
}

/* Des barres aux noms longs se lisent couchées, un nom par ligne : à plat
   sous des colonnes, ils se pencheraient. Seulement des barres, sur un seul
   axe, et sans ordre du temps ; `horizontal` écrit dans la charge décide. */
function barresCouchees(D, kind, labels, series, large) {
  if (typeof D.horizontal === 'boolean') return D.horizontal;
  if (kind !== 'bar' || D.y2 || D.stacked || D.etiquettes === 'ratio' || labels.length < 2 || labels.length > 40) return false;
  if (series.some((s) => s.axis === 'y2' || (s.kind && s.kind !== 'bar'))) return false;
  if (labels.some((l) => Array.isArray(l) || momentCourt(l))) return false;
  const plusLong = Math.max(...labels.map((l) => String(l ?? '').length));
  return plusLong > 9 && plusLong * 7 + 14 > ((large || 560) - 70) / labels.length;
}

/* DEUX MESURES, DEUX DESSINS. Deux échelles sur un même graphique font croire
   à un croisement que seuls les axes fabriquent. Une série qui a l'autre
   échelle (`axis: 'y2'`, ou `y2` et son nom) se dessine donc dessous, sur les
   mêmes mois, avec ses nombres, sa légende et sa couleur. → [[charge, forme]…],
   ou null : une seule mesure, ou des barres couchées. PURE. */
function moitiesDuGraphe(D, kind, series) {
  const dessous = series.map((s) => s.axis === 'y2' || (!!D.y2 && s.name === D.y2));
  if (D.horizontal === true || !dessous.includes(true)) return null;
  const noms = series.map((s) => s.name);
  const rangs = noms.map((_n, i) => i).filter((i) => !serieDAvant(noms[i], noms));
  // La couleur suit la série : son rang est celui du graphique entier.
  const couleur = (i) => (Array.isArray(D.colors) ? D.colors[i] : null)
    || (rangs.includes(i) ? `serie-${rangs.indexOf(i) + 1}` : null);
  const forme = (i) => (/^(?:line|bar)$/.test(series[i].kind || '') ? series[i].kind : kind);
  const [unite, unite2] = unitesDesMoities(D, series.filter((_s, i) => dessous[i]));
  const moitie = (bas) => {
    const ici = noms.map((_n, i) => i).filter((i) => dessous[i] === bas);
    const formes = Array.from(new Set(ici.map(forme)));
    const seule = ici.length === 1;
    return [{ ...D, periode: false, horizontal: false, y2: null, colors: ici.map(couleur),
      series: ici.map((i) => ({ ...series[i], axis: null, kind: formes.length > 1 ? forme(i) : null,
        dash: seule && series[i].dash === true ? null : series[i].dash })),
      references: (Array.isArray(D.references) ? D.references : []).filter((r) => r && (r.axis === 'y2') === bas),
      // Seule dans sa moitié, une série dit déjà dans la légende ce que l'axe redirait.
      ...(seule ? { y_title: null, titre_y: null } : {}),
      ...(bas ? { tete: null, stacked: false, empile: null, unit: unite2, format: null,
        etiquettes: D.etiquettes === 'ratio' ? null : D.etiquettes,
        y_format: D.y2_format || D.format2, min: D.min2, max: D.max2,
        ...(seule ? {} : { y_title: D.y2_title || D.titre_y2, titre_y: null }) }
        : { unit: unite, x_title: null, titre_x: null }) }, formes.length === 1 ? formes[0] : kind];
  };
  return [moitie(false), moitie(true)].filter(([charge]) => charge.series.length);
}

/* L'unité de chaque moitié. « clics / impressions » en dit deux. Sinon celle
   du bas est `unit2`, ou ce que dit le nom de sa série (« Panier (€) »). */
function unitesDesMoities(D, bas) {
  const unite = String(D.unit || '');
  const dites = unite.split(' / ').map((u) => u.replace(/\s*\([^()]*\)/g, '').trim());
  if (dites.length === 2 && !D.unit2) return dites;
  const dansLeNom = /\((%|€|[kM]€|pts?)[^()]*\)/.exec(bas.map((s) => String(s.name || '')).join(' '));
  return [unite, String(D.unit2 || (dansLeNom ? dansLeNom[1] : (/^%/.test(unite) ? unite : '')))];
}

// `moitie` : ce dessin est l'une des deux moitiés d'un graphique, 'haut' ou 'bas' (moitiesDuGraphe).
function renderChart(el, d, kind, key, big = false, moitie = '') {
  // Une carte mensuelle (`periode: true`) : les mois de la période choisie,
  // découpés AVANT tout le reste — `mois`, `prevus` et les séries qui suivent
  // sont ceux de la période.
  d = periodeDecouper(d);
  for (const k of [key, `${key}~bas`]) if (charts[k]) { charts[k].destroy(); delete charts[k]; }
  if (periodeVide(el, d)) return;
  const D = d && typeof d === 'object' ? d : {};
  const labels = Array.isArray(D.labels) ? D.labels : [];
  const series = (Array.isArray(D.series) ? D.series : []).map((s) => (s && typeof s === 'object' ? s : {}));
  if (!labels.length || !series.length) {
    el.innerHTML = `<div class="rendu-vide">${escHtml(D.vide_txt || 'Aucune donnée à tracer.')}</div>`;
    return;
  }
  const moities = moitiesDuGraphe(D, kind, series);
  if (moities) {
    const cadre = document.createElement('div');
    cadre.className = 'graphe-moities';
    // Les deux places d'abord : chaque dessin trouve sa hauteur.
    const hotes = moities.map(() => cadre.appendChild(document.createElement('div')));
    for (const h of hotes) h.className = 'graphe-moitie';
    el.innerHTML = '';
    el.appendChild(cadre);
    periodeNoterCouverture(el, periodeCouverture(d));
    const seule = moities.length === 1;
    moities.forEach(([charge, forme], i) => {
      const h = Number(D.hauteur) > 0 && !seule ? Math.round(D.hauteur * (i ? 0.45 : 0.6)) : D.hauteur;
      renderChart(hotes[i], { ...charge, hauteur: h }, forme, i ? `${key}~bas` : key, big,
        seule ? '' : (i ? 'bas' : 'haut'));
    });
    return;
  }
  // Une période d'un mois : un libellé seul (son point, son axe : ci-dessous).
  const seul = labels.length === 1;
  /* Des moments — des mois « AAAA-MM », « janvier », « 2026-S28 » : l'axe
     les dit courts (« oct. 25 »), à plat — Chart.js en saute plutôt que de
     les pivoter à 45° ; l'infobulle les dit entiers. Les libellés de la
     charge, eux, ne changent pas. */
  const moments = labels.map(momentCourt);
  const dansLeTemps = moments.every(Boolean);
  const etiquette = (l) => (dansLeTemps ? momentCourt(l) || l : l);
  const etiquetteLongue = momentLong;
  const couche = barresCouchees(D, kind, labels, series, el.clientWidth);
  const courts = dansLeTemps || labels.every((l) => !Array.isArray(l) && String(l ?? '').length <= 9);
  // `hauteur` : un empilement qui porte des étiquettes a besoin de place, sinon
  // les segments minces restent muets. Optionnel — les autres gardent 300 px ;
  // des barres que ce rendu couche prennent la place de leurs noms.
  const hauteur = Number(D.hauteur) > 0 ? Number(D.hauteur)
    : (couche && D.horizontal !== true ? 46 + labels.length * (labels.length > 12 ? 30 : 38) : 0);
  el.innerHTML = `<div class="graphe-haut">${teteDuGrapheHtml(D.tete)}<div class="graphe-legende"></div></div><div class="graphe-axes"></div>
    <div class="chart-wrap"${hauteur > 0 && !big ? ` style="height:${hauteur}px"` : ''}><canvas></canvas></div>`;
  periodeNoterCouverture(el, periodeCouverture(d));
  const ctx = el.querySelector('canvas');
  const J = jetons();
  const police = policeDesGraphes();
  const fs = (n) => ({ size: big ? n + 3 : n, ...(police ? { family: police } : {}) });
  const fonte = (poids, n) => `${poids} ${big ? n + 3 : n}px ${police || 'sans-serif'}`;
  const horizontal = couche;
  // Des barres couchées : un nom prend la hauteur de sa barre, pas une ligne de plus.
  const parBarre = ((big ? 420 : (hauteur || 300)) - 46) / Math.max(1, labels.length);
  const rangsDuNom = Math.max(1, Math.min(3, Math.floor(parBarre / 16)));
  const largeDuNom = Math.max(18, Math.min(rangsDuNom > 1 ? 30 : 44, Math.floor(((el.clientWidth || 700) * 0.4) / 7)));
  // Des barres debout : leurs noms se coupent entre leurs mots et restent à plat, tant que chacun a sa place.
  const motsDe = (l) => (Array.isArray(l) ? l : [l]).flatMap((x) => espacesLiees(x ?? '').split(/[ \t\r\n\u00a0]+/));
  const signes = Math.floor((((el.clientWidth || 0) - 60) / Math.max(1, labels.length) - 8) / 7);
  const aPlat = !horizontal && !courts && signes >= Math.max(7, ...labels.flatMap(motsDe).map((m) => m.length));
  const axeV = horizontal ? 'x' : 'y';
  const valeurDe = (c) => (horizontal ? c.parsed.x : c.parsed.y);
  const dAvant = series.map((s) => series.length > 1 && serieDAvant(s.name, series.map((x) => x.name)));
  const principales = series.map((_s, i) => i).filter((i) => !dAvant[i]);
  const prevus = indicesPrevus(D, labels.length);
  const libellePrevu = D.libelle_prevu || '(prév.)';
  const preparation = indicesPreparation(D, labels.length, prevus);
  const libellePreparation = (D.libelles && typeof D.libelles === 'object' && D.libelles.preparation)
    || 'hors activité courante';
  const fmtY = D.y_format || D.format;
  /* L'empilement : `stacked` empile tout, et écrit la part dans
     chaque segment ; `empile` (true, ou un nom de pile par série) empile
     les barres sans y toucher — une courbe ne s'empile que si elle le dit. */
  const pileNommee = !D.stacked && (!!D.empile || series.some((sr) => sr.empile));
  const empile = !!D.stacked || pileNommee;
  const estLigne = (ds) => (ds.type ? ds.type === 'line' : kind !== 'bar');
  /* Sur un empilement, la PART s'écrit dans le segment : en réunion on ne
     survole pas un graphique projeté. L'axe garde le volume — les deux
     lectures cohabitent. Rien n'est écrit dans un segment trop mince : une
     étiquette qui déborde coûte plus qu'elle n'apporte. */
  const partsDansLesSegments = {
    id: 'parts-empilees',
    afterDatasetsDraw(chart) {
      if (!D.stacked || D.unit === '%' || horizontal) return;
      const c2 = chart.ctx;
      c2.save();
      const corps = big ? 13 : 10;
      c2.font = `700 ${corps}px ${police || 'sans-serif'}`;
      c2.textAlign = 'center';
      c2.textBaseline = 'middle';
      labels.forEach((_l, i) => {
        const tot = totalEmpile(chart, i);
        if (!tot) return;
        chart.data.datasets.forEach((ds, j) => {
          if (!chart.isDatasetVisible(j)) return;
          const seg = chart.getDatasetMeta(j).data[i];
          if (!seg) return;
          const haut = Math.abs((seg.base ?? seg.y) - seg.y);
          const pct = Math.round(100 * (Number(ds.data[i]) || 0) / tot);
          if (haut < corps + 3 || !pct || c2.measureText(`${pct} %`).width > seg.width - 2) return;
          c2.fillStyle = encreSur(ds.couleurBase);
          c2.fillText(`${pct} %`, seg.x, (seg.y + (seg.base ?? seg.y)) / 2);
        });
      });
      c2.restore();
    },
  };
  /* « ×1,4 » ou « −12 % » au-dessus des deux dernières barres, la dernière
     contre la précédente (N et N-1 d'un même mois, par exemple) : la hausse se
     lit sans survol. Sur demande du payload (`etiquettes: 'ratio'`). */
  const ratioSurLesBarres = {
    id: 'ratio-barres',
    afterDatasetsDraw(chart) {
      if (D.etiquettes !== 'ratio' || chart.data.datasets.length < 2 || horizontal) return;
      const j = chart.data.datasets.length - 1;
      const prec = chart.data.datasets[j - 1].data;
      const cur = chart.data.datasets[j].data;
      const c2 = chart.ctx;
      c2.save();
      c2.font = fonte(500, 11.5);
      c2.fillStyle = J.muted;
      c2.textAlign = 'center';
      const avant = chart.getDatasetMeta(j - 1).data;
      chart.getDatasetMeta(j).data.forEach((barre, i) => {
        if (!prec[i] || cur[i] === null || cur[i] === undefined) return;
        const r = cur[i] / prec[i];
        const deux = [barre, ...(avant && avant[i] ? [avant[i]] : [])];
        c2.fillText(r >= 1 ? `×${r.toLocaleString('fr-FR', { maximumFractionDigits: 1 })}`
          : `−${Math.round(100 * (1 - r))} %`, deux.reduce((s, b) => s + b.x, 0) / deux.length, Math.min(...deux.map((b) => b.y)) - 5);
      });
      c2.restore();
    },
  };
  /* La valeur au bout de chaque barre (`etiquettes: true`, ou le nom d'une
     série) : en réunion, on ne survole pas. */
  const valeursSurLesBarres = {
    id: 'valeurs-barres',
    afterDatasetsDraw(chart) {
      if (!D.etiquettes || D.etiquettes === 'ratio') return;
      const c2 = chart.ctx;
      c2.save();
      c2.font = fonte(600, 10);
      c2.fillStyle = J.muted;
      chart.data.datasets.forEach((ds, j) => {
        if (estLigne(ds) || !chart.isDatasetVisible(j)) return;
        if (D.etiquettes !== true && D.etiquettes !== ds.label) return;
        chart.getDatasetMeta(j).data.forEach((b, i) => {
          const v = ds.data[i];
          if (v === null || v === undefined || !Number.isFinite(Number(v))) return;
          const txt = fmtValeur(Number(v), fmtY === 'eur' ? 'eur_k' : fmtY);
          if (horizontal) {
            c2.textAlign = 'left';
            c2.textBaseline = 'middle';
            c2.fillText(txt, b.x + 4, b.y);
          } else {
            c2.textAlign = 'center';
            c2.textBaseline = v >= 0 ? 'bottom' : 'top';
            c2.fillText(txt, b.x, v >= 0 ? b.y - 3 : b.y + 3);
          }
        });
      });
      c2.restore();
    },
  };
  /* Les lignes de référence (l'objectif, l'équilibre, la moyenne), tracées
     sur toute l'aire après les données, l'étiquette au bout : l'objectif se
     lit sans légende. Pointillé par défaut, plein sur demande. */
  const references = (Array.isArray(D.references) ? D.references : [])
    .filter((r) => r && Number.isFinite(Number(r.valeur)));
  const lignesDeReference = {
    id: 'references',
    afterDatasetsDraw(chart) {
      if (!references.length) return;
      const c2 = chart.ctx;
      const aire = chart.chartArea;
      c2.save();
      c2.font = fonte(600, 12);
      references.forEach((r) => {
        const echelle = chart.scales[axeV];
        if (!echelle) return;
        const p = echelle.getPixelForValue(Number(r.valeur));
        const bornes = horizontal ? [aire.left, aire.right] : [aire.top, aire.bottom];
        if (!(p >= bornes[0] - 0.5 && p <= bornes[1] + 0.5)) return;
        const coul = couleurJeton(r.couleur || 'muted', J.muted);
        c2.strokeStyle = coul;
        c2.fillStyle = coul;
        c2.lineWidth = 1.4;
        c2.setLineDash(r.plein ? [] : [5, 4]);
        c2.beginPath();
        if (horizontal) { c2.moveTo(p, aire.top); c2.lineTo(p, aire.bottom); } else {
          c2.moveTo(aire.left, p); c2.lineTo(aire.right, p);
        }
        c2.stroke();
        c2.setLineDash([]);
        if (r.libelle) {
          /* L'étiquette se pose sur une plaque aux couleurs du panneau : au
             bout de l'aire, elle tombe souvent sur la dernière barre, et un
             texte sans fond s'y lit mal. */
          const texte = String(r.libelle);
          const larg = c2.measureText(texte).width;
          const haut = 15;
          const [x, y] = horizontal ? [p + 4, aire.top + 2] : [aire.right - 2, p - 4];
          const gauche = horizontal ? x : x - larg;
          const dessus = horizontal ? y : y - haut + 2;
          c2.fillStyle = J.panel;
          c2.globalAlpha = 0.88;
          c2.fillRect(gauche - 3, dessus - 1, larg + 6, haut);
          c2.globalAlpha = 1;
          c2.fillStyle = coul;
          c2.textAlign = horizontal ? 'left' : 'right';
          c2.textBaseline = horizontal ? 'top' : 'bottom';
          c2.fillText(texte, x, y);
        }
      });
      c2.restore();
    },
  };
  /* Chaque série peut déclarer sa FORME (`kind` : bar | line — un graphe
     mixte) et son POINTILLÉ (`dash` : true ou un motif). Sans `dash` à `true`
     ni motif, une série de l'année d'avant (serieDAvant) est pointillée. */
  const nomDeCouleur = (i) => series[i].couleur || (Array.isArray(D.colors) ? D.colors[i] : null);
  const couleurDite = (i, repli) => (nomDeCouleur(i) ? couleurJeton(nomDeCouleur(i), repli) : repli);
  const estCourbe = (s) => (s.kind === 'line' || s.kind === 'bar' ? s.kind : kind) !== 'bar';
  const couleurDeSerie = (i) => {
    // Le rang se compte sur les séries de la période : l'année d'avant n'en prend pas un.
    if (!dAvant[i]) return couleurDite(i, serie(principales.indexOf(i)));
    const pale = estCourbe(series[i]) ? 0.62 : 0.32;
    const paire = principales.length > 1
      ? principales.find((j) => mesureDeSerie(series[j].name) === mesureDeSerie(series[i].name)) : undefined;
    const teinte = paire === undefined ? null : couleurDite(paire, serie(principales.indexOf(paire)));
    // Un gris ne dit rien de plus que « l'année d'avant » : elle garde sa teinte pâle.
    const dite = nomDeCouleur(i) && !/^(?:neutre|muted|var\(--muted\))$/.test(nomDeCouleur(i)) ? couleurJeton(nomDeCouleur(i), J.muted) : null;
    if (dite && dite !== teinte) return dite;
    return alpha(teinte || J.muted, pale);
  };
  const courbes = principales.filter((i) => estCourbe(series[i]));
  const aRemplir = [];     // les courbes dont la fin est prévue : remplirLaCourbe
  const datasets = series.map((s, i) => {
    const base = couleurDeSerie(i);
    const forme = estCourbe(s) ? 'line' : 'bar';
    const dash = s.dash === true ? [6, 4]
      : Array.isArray(s.dash) ? s.dash : (dAvant[i] ? [5, 4] : []);
    const parPoint = Array.isArray(s.etats)
      ? labels.map((_l, j) => (s.etats[j] ? couleurJeton(s.etats[j], base) : base)) : null;
    const couleurDe = (j) => (parPoint ? parPoint[j] : base);
    const ds = {
      label: s.name,
      data: Array.isArray(s.values) ? s.values : [],
      ...(s.kind ? { type: s.kind === 'bar' ? 'bar' : 'line' } : {}),
      borderDash: dash,
      couleurBase: base,
      ...(pileNommee ? { stack: s.empile ? String(s.empile) : (D.empile && forme === 'bar' ? 'pile' : `s${i}`) } : {}),
    };
    if (forme === 'bar') {
      const pleine = (j) => alpha(couleurDe(j), dAvant[i] ? 1 : 0.9);
      const vues = parPoint ? [...new Set(parPoint.filter((_c, j) => ds.data[j] !== null && ds.data[j] !== undefined))] : [];
      if (vues.length && !vues.includes(base)) ds.peintes = vues.slice(0, 3);
      return Object.assign(ds, {
        backgroundColor: parPoint || prevus.size
          ? labels.map((_l, j) => (prevus.has(j) ? hachures(couleurDe(j)) : pleine(j))) : pleine(0),
        hoverBackgroundColor: parPoint || prevus.size
          ? labels.map((_l, j) => (prevus.has(j) ? hachures(couleurDe(j)) : couleurDe(j))) : base,
        borderColor: prevus.size ? labels.map((_l, j) => alpha(couleurDe(j), 0.8)) : (parPoint || base),
        borderWidth: prevus.size ? labels.map((_l, j) => (prevus.has(j) ? 1.2 : 0)) : 0,
        borderRadius: big ? 8 : 4,
        borderSkipped: 'start',
        maxBarThickness: big ? 64 : (!horizontal && (el.clientWidth || 0) > 110 * labels.length ? 44 : 28),
        categoryPercentage: 0.72,
        barPercentage: 0.88,
      });
    }
    // Un seul libellé (une période d'un mois) : une ligne sans point ne se
    // dessine pas — les axes et la légende sans rien dedans. Le point,
    // toujours, et assez gros pour se voir seul (l'axe le centre : axeLibelles).
    const points = seul || (s.points !== false && (parPoint || s.points === true));
    const rayon = seul ? (big ? 6 : 5) : (big ? 4 : 3);
    // La courbe de la période, seule de son espèce, se remplit d'un dégradé.
    const remplie = s.remplir !== undefined ? !!s.remplir : (!s.kind && !dAvant[i] && courbes.length === 1);
    if (remplie && prevus.size) aRemplir.push([i, degrade(base)]);
    return Object.assign(ds, {
      borderColor: base,
      backgroundColor: remplie ? degrade(base) : alpha(base, 0.12),
      fill: remplie && !prevus.size ? 'origin' : false,
      borderWidth: dAvant[i] ? 1.75 : (big ? 3.5 : 2.5),
      // Lissée sans jamais dépasser ses points : la courbe ne montre pas un creux qui n'existe pas.
      cubicInterpolationMode: 'monotone',
      ...(dAvant[i] ? { order: 1 } : {}),
      borderCapStyle: dash.length ? 'butt' : 'round',
      borderJoinStyle: 'round',
      pointRadius: points ? rayon : 0,
      pointHoverRadius: seul ? rayon + 1 : (dAvant[i] ? 3.5 : 5),
      pointBorderWidth: 0,
      pointHoverBorderWidth: 2,
      pointHoverBorderColor: J.panel,
      pointBackgroundColor: parPoint || prevus.size
        ? labels.map((_l, j) => (prevus.has(j) ? alpha(couleurDe(j), 0.45) : couleurDe(j))) : base,
      ...(prevus.size ? { segment: { borderDash: (c) => (prevus.has(c.p1DataIndex) ? [5, 4] : undefined) } } : {}),
    });
  });
  /* Titres, formats et bornes d'axes, déclarés par le payload. Les axes
     s'écrivent en compact (k€, M€) ; l'infobulle donne le nombre entier. */
  const formatAxe = (f) => (f === 'eur' || f === 'eur_k' ? (v) => fmtValeur(v, 'eur_k')
    : f === 'pct' ? (v) => fmtValeur(v, 'pct') : null);
  // Le nom d'un axe se lit à plat, au-dessus du graphique (`.graphe-axes`) : le canevas ne le pivote plus.
  const titreAxe = (t) => (t ? { title: { display: horizontal, text: String(t), color: J.muted, font: fs(13) } } : {});
  const borne = (v) => (v !== null && v !== undefined && Number.isFinite(Number(v)) ? Number(v) : undefined);
  // Sans format ni nom d'axe, le signe de l'unité (« % », « M€ ») suit chaque graduation.
  const signeAxe = !D.y_title && !D.titre_y && /^(?:%|€|[kM]€|pts?)$/.test(String(D.unit || '').trim()) ? String(D.unit).trim() : '';
  const cbY = formatAxe(fmtY) || (signeAxe ? (v) => `${fmt(v)} ${signeAxe}` : null);
  // Une référence hors des données reste dans le cadre : l'axe s'étend jusqu'à elle.
  const visees = references.map((r) => Number(r.valeur));
  // Des parts empilées font 100 : un arrondi (100,1) n'ouvre pas une graduation de plus.
  const piles = empile && (fmtY === 'pct' || signeAxe === '%')
    ? labels.map((_l, j) => series.reduce((s, x) => s + (Number((x.values || [])[j]) || 0), 0)) : [];
  const cent = piles.some((t) => t > 99) && piles.every((t) => t <= 101);
  const axeValeurs = {
    stacked: empile,
    ...(horizontal ? {} : { position: 'right' }),
    ticks: { color: J.muted, font: fs(13), padding: 12, maxTicksLimit: moitie || (horizontal && el.clientWidth < 560) ? 5 : 7,
      ...(horizontal ? { maxRotation: 0, autoSkipPadding: 14 } : {}), ...(cbY ? { callback: cbY } : {}) },
    grid: { color: J.grille, drawTicks: false },
    border: { display: false, dash: [3, 4] },
    // Deux moitiés : la même place à droite pour les nombres, et les mois tombent les uns sous les autres.
    ...(moitie ? { afterFit(axe) { axe.width = Math.max(axe.width, big ? 96 : 76); } } : {}),
    ...(visees.length ? { suggestedMin: Math.min(...visees), suggestedMax: Math.max(...visees) } : {}),
    ...(borne(D.min) !== undefined ? { min: borne(D.min) } : {}),
    ...(borne(D.max) !== undefined ? { max: borne(D.max) } : cent ? { max: 100 } : {}),
    ...titreAxe(D.y_title || D.titre_y),
  };
  /* Un seul libellé : l'axe se décale d'une demi-case de chaque côté, comme
     pour une barre — le point d'une courbe se pose au milieu, au-dessus de
     son libellé, pas dans le coin des deux axes. */
  const axeLibelles = {
    stacked: empile,
    ticks: { color: J.muted, font: fs(13), padding: 6, maxRotation: horizontal || courts || aPlat || kind === 'line' ? 0 : 45, autoSkip: !horizontal && !aPlat,
      autoSkipPadding: 12, ...(moitie === 'haut' ? { display: false } : {}),
      ...(dansLeTemps ? { callback(v) { return etiquette(this.getLabelForValue(v)); } } : {}),
      ...(aPlat ? { callback(v) {
        const l = this.getLabelForValue(v);
        return (Array.isArray(l) ? l : [l]).flatMap((x) => enLignes(String(x), signes)).slice(0, 4);
      } } : {}),
      ...(horizontal ? { callback(v) { const l = this.getLabelForValue(v); return Array.isArray(l) ? l : enLignes(l, largeDuNom, rangsDuNom); } } : {}) },
    grid: { display: false },
    border: { color: J.grille },
    ...(seul || moitie ? { offset: true } : {}),
    ...(moitie ? { afterFit(axe) { axe.paddingLeft = 16; axe.paddingRight = 0; } } : {}),
  };
  /* La légende, sur la couleur de BASE de chaque série ; une entrée « prévu »
     quand des points le sont (elle explique les hachures, elle ne masque
     rien). Elle s'écrit en HTML au-dessus du graphique (legendeDuGraphe) :
     le canevas garde toute sa hauteur, sur un téléphone aussi. */
  const avecLegende = datasets.length > 1 || prevus.size > 0 || !!moitie;
  const legende = {
    display: false,
    align: 'start',
    labels: {
      color: J.muted, font: fs(14), usePointStyle: true, boxWidth: 10, boxHeight: 10, padding: 18,
      generateLabels: (chart) => {
        const items = chart.data.datasets.map((ds, i) => ({
          text: ds.label, fillStyle: ds.couleurBase, strokeStyle: ds.couleurBase, couleur: ds.couleurBase, fontColor: J.muted,
          lineWidth: estLigne(ds) ? 2 : 0, lineDash: ds.borderDash, hidden: !chart.isDatasetVisible(i),
          datasetIndex: i, pointStyle: estLigne(ds) ? 'line' : 'rectRounded', peintes: ds.peintes,
        }));
        if (prevus.size) {
          const barres = chart.data.datasets.some((ds) => !estLigne(ds));
          items.push({ text: D.legende_prevu || 'prévu', fontColor: J.muted, hidden: false,
            couleur: !barres && courbes.length === 1 ? datasets[courbes[0]].couleurBase : J.muted,
            fillStyle: barres ? hachures(J.muted) : J.muted, strokeStyle: J.muted,
            lineWidth: barres ? 1 : 2, lineDash: barres ? [] : [3, 2], pointStyle: barres ? 'rectRounded' : 'line' });
        }
        return items;
      },
    },
    onClick: (_e, item, leg) => {
      if (item.datasetIndex === undefined) return;   // l'entrée « prévu » n'est pas une série
      const ch = leg.chart;
      if (ch.isDatasetVisible(item.datasetIndex)) { ch.hide(item.datasetIndex); item.hidden = true; } else {
        ch.show(item.datasetIndex); item.hidden = false;
      }
    },
  };
  /* La bulle d'un point, sur le panneau : le mois prévu le dit dans son
     titre, le mois hors activité courante (`phases` : preparation) aussi ;
     les lignes propres à un point (`infobulles`) suivent les valeurs. Elle
     s'écrit en HTML (bulleDuGraphe), les valeurs calées à droite. */
  const infobulles = Array.isArray(D.infobulles) ? D.infobulles : null;
  const lignesPropres = (i) => (infobulles ? lignesInfobulle(infobulles[i]) : []);
  const valeurTexte = (v, f) => {
    if (v === null || v === undefined || Number.isNaN(v)) return '—';
    return f ? fmtValeur(v, f === 'eur_k' ? 'eur' : f) : `${fmt(v)} ${D.unit || ''}`.trim();
  };
  /* L'écart d'un point à l'année d'avant : quand la charge n'en dit rien, et
     qu'une seule série se compare à une seule. En points pour un taux. */
  const ecartDuPoint = (points) => {
    if (principales.length !== 1 || dAvant.filter(Boolean).length !== 1) return null;
    if (points[0] && /écart|N-1|%/i.test(lignesPropres(points[0].dataIndex).join(' '))) return null;
    const lire = (avant) => {
      const c = points.find((x) => dAvant[x.datasetIndex] === avant);
      return c ? valeurDe(c) : null;
    };
    const [n, n1] = [lire(false), lire(true)];
    if (!Number.isFinite(n) || !Number.isFinite(n1) || n === null || n1 === null) return null;
    const taux = String(D.unit || '').trim().startsWith('%') || fmtY === 'pct';
    if (!taux && !n1) return null;
    const v = taux ? n - n1 : (100 * (n - n1)) / Math.abs(n1);
    const dit = v.toLocaleString('fr-FR', { minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: 'exceptZero' });
    const sens = D.good_direction === 'down' ? -1 : 1;
    return { nom: 'Écart', valeur: `${dit}${taux ? ' pt' : ' %'}`,
      etat: Math.abs(v) < 0.05 ? 'neutre' : (v * sens > 0 ? 'bon' : 'mauvais') };
  };
  const contenuDeLaBulle = (points) => {
    const cb = infobulle.callbacks;
    const pied = cb.footer ? cb.footer(points) : '';
    const lignes = points.filter((c) => valeurDe(c) !== null && valeurDe(c) !== undefined).map((c) => {
      const dit = String(cb.label(c)).trim();
      const nom = String(c.dataset.label === undefined || c.dataset.label === null ? '' : c.dataset.label);
      return { couleur: c.dataset.couleurBase, nom, valeur: dit.startsWith(`${nom} : `) ? dit.slice(nom.length + 3) : dit };
    });
    const ecart = ecartDuPoint(points);
    return { titre: cb.title(points), lignes: ecart ? [...lignes, ecart] : lignes,
      suite: [...(pied ? [pied] : []), ...(cb.afterBody ? cb.afterBody(points) : [])] };
  };
  const infobulle = {
    enabled: false,
    external: (contexte) => bulleDuGraphe(el.querySelector('.chart-wrap'), contexte, contenuDeLaBulle),
    backgroundColor: J.panel, titleColor: J.texte, bodyColor: J.texte, footerColor: J.muted,
    borderColor: J.border, borderWidth: 1, padding: 12, cornerRadius: 10, boxPadding: 5, caretSize: 6,
    usePointStyle: true, bodySpacing: 4,
    titleFont: { ...fs(12), weight: '600' }, bodyFont: fs(12), footerFont: fs(11),
    callbacks: {
      title: (items) => (items.length
        ? `${etiquetteLongue(items[0].label)}${prevus.has(items[0].dataIndex) ? ` ${libellePrevu}` : ''}${
          preparation.has(items[0].dataIndex) ? ` · ${libellePreparation}` : ''}` : ''),
      // Sur un empilement, un segment ne se lit pas à l'œil : on donne sa
      // valeur ET sa part de la colonne, plus le total en pied. Pas de part
      // quand les valeurs SONT déjà des pourcentages — elle vaudrait la
      // valeur elle-même.
      label: (c) => {
        const v = valeurTexte(valeurDe(c), fmtY);
        if (!D.stacked) return ` ${c.dataset.label} : ${v}`;
        const tot = totalEmpile(c.chart, c.dataIndex);
        return D.unit === '%' || !tot
          ? ` ${c.dataset.label} : ${v}`
          : ` ${c.dataset.label} : ${v} · ${Math.round(100 * valeurDe(c) / tot)} %`;
      },
      ...(D.stacked ? { footer: (items) => {
        if (!items.length || D.unit === '%') return '';
        const tot = totalEmpile(items[0].chart, items[0].dataIndex);
        return `total : ${valeurTexte(tot, fmtY)}`;
      } } : {}),
      ...(infobulles ? { afterBody: (items) => (items.length ? lignesInfobulle(infobulles[items[0].dataIndex]) : []) } : {}),
    },
  };
  /* Sous le pointeur : un trait vertical pour des courbes, une bande pâle
     pour des barres. Au repos, le dernier point de la courbe de la période
     se voit : c'est celui que le chiffre raconte. */
  const reperes = {
    id: 'reperes',
    beforeDatasetsDraw(chart) {
      aRemplir.forEach(([j, teinte]) => remplirLaCourbe(chart, j, teinte));
      const actif = horizontal || typeof chart.getActiveElements !== 'function' ? null : chart.getActiveElements()[0];
      if (!actif) return;
      const { top, bottom } = chart.chartArea;
      const c2 = chart.ctx;
      c2.save();
      if (chart.data.datasets.every(estLigne)) {
        c2.strokeStyle = alpha(J.muted, 0.55);
        c2.lineWidth = 1;
        c2.setLineDash([3, 3]);
        c2.beginPath();
        c2.moveTo(actif.element.x, top);
        c2.lineTo(actif.element.x, bottom);
        c2.stroke();
      } else {
        const pas = (chart.chartArea.right - chart.chartArea.left) / Math.max(1, labels.length);
        c2.fillStyle = alpha(J.muted, 0.08);
        c2.fillRect(chart.chartArea.left + pas * actif.index, top, pas, bottom - top);
      }
      c2.restore();
    },
    afterDatasetsDraw(chart) {
      if (seul || horizontal || courbes.length !== 1 || series.some((s) => s.kind || s.points)) return;
      const j = courbes[0];
      if (!chart.isDatasetVisible(j)) return;
      const valeurs = chart.data.datasets[j].data;
      let i = valeurs.length - 1;
      while (i >= 0 && (valeurs[i] === null || valeurs[i] === undefined)) i -= 1;
      const pt = i >= 0 ? chart.getDatasetMeta(j).data[i] : null;
      if (!pt) return;
      const c2 = chart.ctx;
      const base = chart.data.datasets[j].couleurBase;
      const rond = (r, teinte) => { c2.fillStyle = teinte; c2.beginPath(); c2.arc(pt.x, pt.y, r, 0, 2 * Math.PI); c2.fill(); };
      c2.save();
      rond(big ? 13 : 10, alpha(base, 0.16));
      rond(big ? 8 : 6, J.panel);
      rond(big ? 6 : 4.5, base);
      c2.restore();
    },
  };
  // Le nom de l'axe, à plat, au-dessus de ses nombres.
  const nomY = D.y_title || D.titre_y;
  const axes = el.querySelector('.graphe-axes');
  if (axes) axes.innerHTML = horizontal || !nomY ? '' : `<span>${escHtml(String(nomY))}</span>`;
  // Celui du bas (`x_title`), sous le graphique : ce que comptent ses libellés.
  const nomX = horizontal ? '' : D.x_title || D.titre_x;
  if (nomX) el.querySelector('.chart-wrap').insertAdjacentHTML('afterend', `<p class="graphe-axe-x">${escHtml(String(nomX))}</p>`);
  charts[key] = new Chart(ctx, {
    type: kind === 'bar' ? 'bar' : 'line',
    data: { labels, datasets },
    plugins: [partsDansLesSegments, ratioSurLesBarres, valeursSurLesBarres, lignesDeReference, reperes],
    options: {
      ...(horizontal ? { indexAxis: 'y' } : {}),
      responsive: true, maintainAspectRatio: false, animation: false, locale: 'fr-FR',
      interaction: { mode: 'index', intersect: false, ...(horizontal ? { axis: 'y' } : {}) },
      layout: { padding: { top: D.etiquettes && !horizontal ? 16 : 10, right: D.etiquettes && horizontal ? 48 : 0 } },
      plugins: { legend: legende, tooltip: infobulle },
      scales: horizontal
        ? { x: axeValeurs, y: axeLibelles }
        : { x: axeLibelles, y: axeValeurs },
    },
  });
  if (avecLegende) {
    const graphe = charts[key];
    const visibles = new Set(datasets.map((_ds, i) => i));
    legendeDuGraphe(el.querySelector('.graphe-legende'),
      legende.labels.generateLabels({ data: { datasets }, isDatasetVisible: (i) => visibles.has(i) }),
      (i) => {
        if (visibles.has(i)) { visibles.delete(i); graphe.hide(i); } else { visibles.add(i); graphe.show(i); }
        return visibles.has(i);
      });
  }
}

/* LE TEXTE D'UN TABLEAU. Ce qu'une charge y pose — un en-tête, une cellule,
   une ligne de groupe — est du TEXTE, dont le rendu échappe les chevrons
   (texteHtml) : ce qui vient de la base (un nom de client, un libellé) n'y
   est jamais du HTML, que le module y ait pensé ou non. Deux formes disent
   autre chose, et elles se DÉCLARENT :

     {"html": "…"}           du HTML, posé tel quel : une cellule, un en-tête,
                             une ligne de groupe ({"groupe": {"html": "…"}}).
                             Le module le compose, et y échappe lui-même la
                             donnée qu'il y met ;
     {"text": …, "href": …}  un lien (une cellule). Son texte s'échappe ; son
                             adresse ne s'ouvre que sûre (lienSur) — sinon le
                             texte reste, sans lien.

   Un objet dans une cellule est donc une DÉCLARATION du module : une valeur
   lue en base qui en serait un (une colonne JSON) se change en texte avant
   d'y entrer. */

/* Une référence de caractère, lue comme son caractère, une seule fois :
   celles qu'écrit un échappement (`&amp;`, `&lt;`, `&gt;`, `&quot;`,
   `&apos;`, `&#39;`, `&#x27;`… — toute référence numérique) et `&nbsp;`.
   Pour JUGER une adresse (lienSur) et COMPARER un texte (texteLu), jamais
   pour afficher : à l'affichage, c'est la page qui les lit. */
const REFERENCES_DE_CARACTERE = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: '\u00a0' };
function sansReferences(t) {
  return String(t).replace(/&(?:#(\d{1,7})|#[xX]([0-9a-fA-F]{1,6})|(amp|lt|gt|quot|apos|nbsp));/g, (tout, dec, hex, nom) => {
    if (nom) return REFERENCES_DE_CARACTERE[nom];
    const n = dec ? parseInt(dec, 10) : parseInt(hex, 16);
    return n > 0 && n <= 0x10ffff && !(n >= 0xd800 && n <= 0xdfff) ? String.fromCodePoint(n) : tout;
  });
}

/* L'adresse d'un lien de la charge, ou '' quand elle ne s'ouvre pas. Passent
   http, https, mailto, tel et une adresse relative ; tout autre schéma
   (`javascript:`, `data:`…) ferait exécuter ou afficher ce que la base
   contient. Elle se juge telle que le navigateur la lira : ses références
   de caractère lues (`&amp;` d'une adresse déjà échappée, `&#58;` pour un
   deux-points), puis sans les blancs ni les caractères de contrôle qu'il
   retire avant d'y lire le schéma. */
const SCHEMAS_DE_LIEN = ['http', 'https', 'mailto', 'tel'];
function lienSur(u) {
  if (typeof u !== 'string') return '';
  const adresse = sansReferences(u).trim();
  const schema = /^([a-z][a-z0-9+.-]*):/i.exec(adresse.replace(/[\u0000-\u0020\u007f-\u009f]/g, ''));
  if (!adresse || (schema && !SCHEMAS_DE_LIEN.includes(schema[1].toLowerCase()))) return '';
  return adresse;
}

function cellHtml(v) {
  if (v && typeof v === 'object') {
    if (v.html !== undefined && v.html !== null) return htmlChiffre(v.html);
    const texte = v.text ?? v.href;
    if (texte !== undefined && texte !== null) {
      const href = lienSur(v.href);
      return href ? `<a href="${escHtml(href)}" target="_blank" rel="noopener">${texteHtml(texte)}</a>`
        : phraseHtml(texte);
    }
  }
  return typeof v === 'string' ? phraseHtml(v) : texteHtml(chiffreDit(v));
}

/* Un en-tête, une ligne de groupe : `{html}` tel quel, sinon son texte,
   échappé — sans le format des nombres d'une cellule (« 2026 » y reste
   « 2026 »). */
function texteOuHtml(v) {
  if (v && typeof v === 'object' && v.html !== undefined && v.html !== null) return String(v.html);
  return texteHtml(v);
}

/* Ce que le FILTRE d'un anneau lit d'une cellule, d'un en-tête ou de la clé
   d'une part : d'une forme déclarée, son `text`, sinon son HTML tel que le
   module l'a écrit — une cellule passée en `{html}` se lit comme la chaîne
   qu'elle était. Ses références de caractère sont lues (sansReferences) :
   une donnée que le module échappe (`L&#x27;Atelier`) se compare à la clé
   de la part (`L'Atelier`), échappée ou non. */
function texteLu(v) {
  return sansReferences(v && typeof v === 'object' ? (v.text ?? v.html ?? v.href ?? v) : (v ?? ''));
}

/* Ce à quoi se reconnaît une ligne TOTAL, lu de sa première cellule : la
   chaîne qu'elle est, ou la cellule en HTML déclaré qu'elle est devenue —
   son `text`, sinon son HTML. Un lien (`{text, href}`) n'en est jamais une.
   L'épinglage (drawTable) et la découpe de période la lisent ici ; le
   serveur, dans son miroir (`periode_core._tete_de_ligne`). */
function teteDeLigne(v) {
  if (v && typeof v === 'object') return v.html === undefined || v.html === null ? '' : String(v.text ?? v.html);
  return v === null || v === undefined ? '' : String(v);
}

/* Sans `page_size`, un tableau montre dix lignes, et le reste se demande ;
   s'il n'en a que quelques-unes de plus, il se lit d'un coup. */
const TABLE_PAGE_SIZE = 10;
const TABLE_D_UN_COUP = 14;
const tableState = {};

function renderTable(el, d, key) {
  d = periodeDecouper(d);
  if (periodeVide(el, d)) return;
  // Ce que la charge mensuelle porte de la période : dit sous le tableau à
  // chaque dessin (un filtre, une page le réécrivent).
  tableState[key] = { el, d, filter: null, page: 0, couverture: periodeCouverture(d) };
  drawTable(key);
}

/* Les colonnes de nombres d'un tableau, calées à droite : leurs cellules
   pleines sont un nombre, seul ou suivi de son unité (« 12 % », « 3,4 k€ »),
   ou deux nombres comparés (« 61 / 60 »). Quelques mots courts n'y changent
   rien (« en cours », « à venir ») tant que deux cellules sur trois comptent.
   La première colonne nomme la ligne : jamais elle. */
const CELLULE_NOMBRE = /^[+\-−–≈~<>≤≥]?\s*\d[\d\s.,]*(?:\s?\/\s?\d[\d\s.,]*)?(?:\s?[^\d\s]{1,8})?$/u;
const CELLULE_SANS_VALEUR = /^[—–\-]?$/;
function colonnesDeNombres(d) {
  const lignes = d.rows.filter((r) => Array.isArray(r)).slice(0, 300);
  return d.columns.map((_c, i) => {
    if (i === 0) return false;
    const pleines = lignes.map((r) => String(texteLu(r[i])).replace(/<[^>]*>/g, '').trim()).filter((t) => !CELLULE_SANS_VALEUR.test(t));
    const mots = pleines.filter((t) => !CELLULE_NOMBRE.test(t));
    return pleines.length > 0 && mots.length <= pleines.length / 3 && mots.every((t) => t.length <= 14 && !/\d/.test(t));
  });
}

/* Les colonnes dont un entier est un nom, pas un compte : la première, qui
   nomme la ligne (une année, un département, un numéro), et une colonne
   d'années. Il s'y lit sans séparateur : « 2026 », jamais « 2 026 ». */
const COLONNE_D_ANNEES = /(?:^|[^\p{L}])(?:ann[ée]es?|exercice|cohorte|millésime)(?!\p{L})/iu;
function colonnesDeNoms(d) {
  const lignes = d.rows.filter((r) => Array.isArray(r)).slice(0, 300);
  return d.columns.map((c, i) => i === 0 || (COLONNE_D_ANNEES.test(String(texteLu(c)))
    && lignes.every((r) => typeof r[i] !== 'number' || (Number.isInteger(r[i]) && r[i] >= 1900 && r[i] <= 2100))));
}

/* Les colonnes de textes longs : elles passent à la ligne. Les autres
   tiennent sur une seule, le tableau défile s'il est plus large que sa carte. */
function colonnesDeTextes(d, nombres) {
  const lignes = d.rows.filter((r) => Array.isArray(r)).slice(0, 300);
  return d.columns.map((_c, i) => !nombres[i]
    && lignes.some((r) => String(texteLu(r[i])).replace(/<[^>]*>/g, '').trim().length > (i ? 42 : 34)));
}

/* Un titre de colonne court : la parenthèse qui le précise, puis ce qui suit
   sa virgule, se lisent dans son infobulle et sous « Détail et source ».
   L'unité reste. « Dépense 01/01 → 27/12, arrêtée (€ HT, hors marque) » →
   « Dépense 01/01 → 27/12 (€ HT) ». Deux titres qui deviendraient les mêmes
   restent entiers. */
const UNITE_DITE = /^((?:€|[kM]€|%|pts?|bps|jours?|j|h|n)(?:\s+(?:HT|TTC))?)(?=\s*[,;:—–=<]|\s*$)/;
function titreDeColonne(texte) {
  let t = String(texte).trim();
  if (t.length <= 26) return t;
  const unites = [];
  const sansNote = t.replace(/\s*\(([^()]{9,})\)/g, (tout, dedans, ou) => {
    if (ou < 3) return tout;
    const u = UNITE_DITE.exec(dedans.trim());
    if (u) unites.push(u[1]);
    return '';
  }).trim();
  t = sansNote;
  if (t.length > 40) {
    const [debut, ...suite] = t.split(/,\s+/);
    if (suite.length && debut.length >= 8) {
      for (const s of suite) {
        const u = UNITE_DITE.exec(s) || /\(((?:€|[kM]€|%)(?:\s+(?:HT|TTC))?)\)/.exec(s);
        if (u) unites.push(u[1]);
      }
      t = debut;
    }
  }
  return unites.length && !t.includes(unites[0]) ? `${t} (${unites[0]})` : t;
}
function titresDeColonnes(colonnes) {
  const entiers = colonnes.map((c) => (c && typeof c === 'object' ? null : String(c ?? '')));
  const courts = entiers.map((t) => (t === null ? null : titreDeColonne(t)));
  return courts.map((t, i) => (t !== null && courts.some((x, j) => j !== i && x === t) ? entiers[i] : t));
}

/* Trier : un clic sur un titre de colonne range du plus grand au plus petit
   (un texte, de A à Z), un deuxième à l'envers, un troisième rend l'ordre du
   calcul. La ligne du total ne bouge pas ; un tableau en groupes, dont
   l'ordre dit quelque chose, ne se trie pas. */
const MULTIPLES = { k: 1e3, M: 1e6, Md: 1e9 };
function cleDeTri(v, nombre) {
  if (typeof v === 'number') return Number.isFinite(v) ? v : null;
  const t = String(texteLu(v)).replace(/<[^>]*>/g, '').trim();
  if (CELLULE_SANS_VALEUR.test(t)) return null;
  if (!nombre) {
    const jour = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(t);
    return jour ? `${jour[3]}-${jour[2].padStart(2, '0')}-${jour[1].padStart(2, '0')}` : t;
  }
  const m = /([+\-−–]?)\s*(\d[\d\s.,]*)(?:(k|Md|M)(?=€|\s|$))?/u.exec(t);
  if (!m) return null;
  const n = parseFloat(m[2].replace(/\s/g, '').replace(',', '.'));
  return Number.isFinite(n) ? (/[\-−–]/.test(m[1]) ? -1 : 1) * n * (MULTIPLES[m[3]] || 1) : null;
}
function trierLesLignes(lignes, tri, nombre) {
  const cles = new Map(lignes.map((r) => [r, cleDeTri(r[tri.col], nombre)]));
  const ordre = (a, b) => (typeof a === 'number' && typeof b === 'number' ? a - b
    : String(a).localeCompare(String(b), 'fr', { numeric: true, sensitivity: 'base' }));
  return lignes.slice().sort((x, y) => {
    const [a, b] = [cles.get(x), cles.get(y)];
    if (a === null || b === null) return (a === null) - (b === null);   // sans valeur : à la fin, dans les deux sens
    return tri.sens * ordre(a, b);
  });
}

/* La place minimale d'une colonne : un titre long tient sur trois lignes, un
   texte long sur trois ou quatre. Le tableau défile de côté s'il le faut,
   il ne s'étire pas en hauteur. → une largeur CSS, ou ''. */
function placeDeColonne(titre, plusLong) {
  const t = String(titre ?? '');
  const mot = Math.max(0, ...t.split(/\s+/).map((m) => m.length));
  const texte = plusLong > 200 ? 430 : (plusLong > 100 ? 320 : 0);
  if (texte) return `${texte}px`;
  return t.length > 22 ? `${Math.min(19, Math.max(mot + 1, Math.ceil(t.length / 3) + 2))}ch` : '';
}

/* Sur un téléphone, un tableau qui défile de côté ne serre plus ses titres :
   la largeur, en lettres, où celui-ci tient sur trois lignes (style.css,
   `.ample`), ou 0 s'il y tient déjà. */
function titreSurTroisLignes(titre) {
  const mots = String(titre ?? '').split(/\s+/).filter(Boolean);
  if (mots.length < 4) return 0;
  const lignes = (large) => mots.reduce(([n, reste], m) => (reste >= m.length + 1 ? [n, reste - m.length - 1] : [n + 1, large - m.length]), [0, 0])[0];
  let large = Math.max(...mots.map((m) => m.length));
  while (lignes(large) > 3) large += 1;
  return large;
}

function drawTable(key) {
  const st = tableState[key];
  const { el, d } = st;
  const nombres = colonnesDeNombres(d);
  const noms = colonnesDeNoms(d);
  const textes = colonnesDeTextes(d, nombres);
  const plusLongs = d.columns.map((_c, i) => (textes[i] ? Math.max(0, ...d.rows.filter((r) => Array.isArray(r)).slice(0, 300)
    .map((r) => String(texteLu(r[i])).replace(/<[^>]*>/g, '').trim().length)) : 0));
  const num = (i) => (nombres[i] ? ' class="num"' : (textes[i] ? ' class="long"' : ''));
  const titres = titresDeColonnes(d.columns);
  const triable = d.rows.length > 2 && d.rows.every((r) => Array.isArray(r));
  const head = d.columns.map((c, i) => {
    const dit = titres[i] === null ? texteOuHtml(c) : phraseHtml(titres[i]);
    const entier = titres[i] !== null && titres[i] !== String(c) ? ` title="${escHtml(c)}"` : '';
    const sens = st.tri && st.tri.col === i ? ` aria-sort="${st.tri.sens > 0 ? 'ascending' : 'descending'}"` : '';
    const place = titres[i] === null ? '' : placeDeColonne(titres[i], plusLongs[i]);
    const lettres = titres[i] === null ? 0 : titreSurTroisLignes(titres[i]);
    const style = [place && `--place:${place}`, lettres && `--titre:${lettres}`].filter(Boolean).join(';');
    return `<th${num(i)}${entier}${sens}${style ? ` style="${style}"` : ''}>${triable && dit.trim() ? `<button type="button" class="th-tri" data-tri="${i}"><span>${dit}</span></button>` : dit}</th>`;
  }).join('');
  st.colonnes = d.columns.filter((c, i) => titres[i] !== null && titres[i] !== String(c)).map(String);
  // Ligne TOTAL épinglée : reste visible en tête de chaque page. Elle se
  // déclare (`total_epingle: true`, la première ligne) ou commence par
  // « TOTAL », quelle que soit la clé. Un total écrit en dernière ligne
  // reste en pied : un tri ne le mêle pas aux lignes qu'il résume.
  const hasTotal = d.rows.length && (d.total_epingle === true
    || teteDeLigne(d.rows[0][0]).startsWith('TOTAL'));
  const fin = d.rows[d.rows.length - 1];
  const enPied = !hasTotal && triable && /^total(?!\p{L})/iu.test(teteDeLigne(fin[0]).replace(/<[^>]*>/g, '').trim());
  const pinned = hasTotal ? [d.rows[0]] : [];
  const pied = enPied ? [fin] : [];
  let body = d.rows.slice(pinned.length, d.rows.length - pied.length);
  if (triable && st.tri) body = trierLesLignes(body, st.tri, nombres[st.tri.col]);
  let chip = '';
  if (st.filter) {
    // La colonne se trouve par son texte, la ligne par le début du sien (texteLu).
    const colonne = st.filter.col === undefined || st.filter.col === null ? null : texteLu(st.filter.col);
    const ci = colonne === null ? -1 : d.columns.findIndex((c) => texteLu(c) === colonne);
    if (ci >= 0) {
      const valeur = texteLu(st.filter.value);
      body = body.filter((r) => r.groupe || texteLu(r[ci]).startsWith(valeur));
    }
    chip = `<div class="filter-chip">filtré : <strong>${texteHtml(st.filter.value)}</strong>
            <button class="chip-x" title="retirer le filtre">✕</button></div>`;
  }
  // `page_size: 0` = tout sur une page : certains tableaux se lisent d'un
  // bout à l'autre. Déployé, ou long d'un seul tenant, il défile dans son cadre.
  const pas = d.page_size === 0 || (!d.page_size && body.length <= TABLE_D_UN_COUP) ? Infinity : (d.page_size || TABLE_PAGE_SIZE);
  const taille = st.tout ? Infinity : pas;
  const pages = Math.max(1, Math.ceil(body.length / taille));
  st.page = Math.min(st.page, pages - 1);
  const nombre = body.filter((r) => !(r && r.groupe)).length;
  el.innerHTML = chip
    + `<div class="table-scroll tableau-carte${d.columns.length > 8 ? ' serre' : ''}${Math.min(taille, body.length) > 26 ? ' haut' : ''}"${
      ''}><table><thead><tr>${head}</tr></thead><tbody></tbody></table></div>`
    + (pages > 1 || st.tout
      ? `<div class="pager"><button type="button" class="pg-tout">${st.tout ? 'Réduire' : 'Tout afficher'}</button>
         <span class="pg-info"></span>${pages > 1 ? `<button type="button" class="pg-prev" aria-label="Lignes précédentes"></button>
         <button type="button" class="pg-next" aria-label="Lignes suivantes"></button>` : ''}</div>`
      : '');
  const tbody = el.querySelector('tbody');
  const info = el.querySelector('.pg-info');
  const cadre = el.querySelector('.table-scroll');
  const draw = () => {
    const slice = body.slice(st.page * taille, (st.page + 1) * taille);
    // Une ligne peut être un SÉPARATEUR de groupe ({groupe: "son texte"}, ou
    // {groupe: {html: "…"}}) et non un tableau de cellules : un tableau
    // porte ainsi les mêmes en-têtes de catégorie que la frise.
    const ligne = (r, classe) => (r && r.groupe
      ? `<tr class="grp"><td colspan="${d.columns.length}"><div>${texteOuHtml(r.groupe)}</div></td></tr>`
      : `<tr${classe ? ` class="${classe}"` : ''}>${r.map((v, i) => `<td${num(i)}>${
        noms[i] && Number.isInteger(v) ? String(v) : cellHtml(v)}</td>`).join('')}</tr>`);
    tbody.innerHTML = pinned.map((r) => ligne(r, 'ligne-total')).join('')
      + slice.map((r) => ligne(r)).join('') + pied.map((r) => ligne(r, 'ligne-total')).join('');
    if (info) {
      const n = (x) => x.toLocaleString('fr-FR');
      info.textContent = pages > 1 ? `${n(st.page * taille + 1)}–${n(Math.min(body.length, (st.page + 1) * taille))} sur ${n(body.length)}`
        : `${n(nombre)} lignes`;
    }
    cadre.scrollTop = 0;
    suivreLeBord(cadre);
  };
  el.querySelectorAll('[data-tri]').forEach((b) => b.addEventListener('click', () => {
    const col = Number(b.dataset.tri);
    const premier = nombres[col] ? -1 : 1;
    const avant = st.tri && st.tri.col === col ? st.tri.sens : 0;
    st.tri = !avant ? { col, sens: premier } : (avant === premier ? { col, sens: -premier } : null);
    st.page = 0;
    drawTable(key);
    // Redessiné, le tableau rend la main au titre qu'on vient de choisir.
    const la = st.el.querySelector(`[data-tri="${col}"]`);
    if (la && typeof la.focus === 'function') la.focus({ preventScroll: true });
  }));
  el.querySelector('.pg-tout')?.addEventListener('click', () => { st.tout = !st.tout; st.page = 0; drawTable(key); });
  el.querySelector('.pg-prev')?.addEventListener('click', () => { st.page = (st.page - 1 + pages) % pages; draw(); });
  el.querySelector('.pg-next')?.addEventListener('click', () => { st.page = (st.page + 1) % pages; draw(); });
  el.querySelector('.chip-x')?.addEventListener('click', () => { st.filter = null; st.page = 0; drawTable(key); });
  draw();
  // Dans une vue, ses colonnes entières se lisent avec la phrase de la carte (renderOnglets).
  if (el.classList && el.classList.contains('rm-vue-corps')) COLONNES.set(el, st.colonnes);
  else poserLaPhrase(el, null, st.colonnes);
  // Un filtre posé ou retiré réécrit tout le tableau : la mention d'une
  // table qui ne suit pas la période revient avec lui, comme celle des mois
  // qui manquent à une table qui la suit.
  periodeNoterHors(el);
  periodeNoterCouverture(el, st.couverture);
}

/* Un tableau plus large que sa carte défile de côté : son bord droit
   s'estompe tant qu'il reste des colonnes à voir (style.css, `.deborde`), et
   sur un téléphone ses titres tiennent sur trois lignes (`.ample`). */
function suivreLeBord(cadre) {
  if (!cadre || typeof cadre.scrollWidth !== 'number' || !cadre.classList) return;
  const voir = () => cadre.classList.toggle('deborde', cadre.scrollWidth - cadre.clientWidth - cadre.scrollLeft > 4);
  const mesurer = () => {
    cadre._large = cadre.clientWidth;
    cadre.classList.remove('ample');
    cadre.classList.toggle('ample', cadre.scrollWidth - cadre.clientWidth > 4);
    voir();
  };
  cadre.onscroll = voir;
  mesurer();
  if (typeof ResizeObserver === 'function' && !cadre._suivi) {
    cadre._suivi = new ResizeObserver(() => requestAnimationFrame(() => (cadre.clientWidth === cadre._large ? voir() : mesurer())));
    cadre._suivi.observe(cadre);
  }
}

function toggleTableFilter(key, col, value) {
  const st = tableState[key];
  if (!st) return;
  st.filter = (st.filter && st.filter.value === value) ? null : { col, value };
  st.page = 0;
  drawTable(key);
  st.el.closest('.card')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

/* L'anneau : `labels`, `values`, `colors` (une couleur ou un nom de jeton
   par part, sinon les séries), `unit` ; `click` + `keys` filtrent un
   tableau de l'onglet. Sa légende s'écrit en HTML à côté de lui, ou dessous
   dans une carte étroite (style.css, `.anneau`) : le nom entier, la valeur,
   la part. Un libellé qui les porte déjà (« Entretien — 140 j · 20 % ») se coupe
   à son tiret. Au-delà de huit parts, un gris : une couleur ne sert pas
   deux fois. */
function legendeDeLAnneau(D, valeurs, couleurs) {
  const total = valeurs.reduce((s, v) => s + (Number(v) || 0), 0);
  const unite = String(D.unit || '').trim();
  const signe = uniteDecoupee(unite)[0];
  return valeurs.map((v, i) => {
    const brut = String((Array.isArray(D.labels) ? D.labels[i] : '') ?? '');
    const m = /^(\S.*?)\s+[—–]\s+(.*\d.*)$/.exec(brut);
    const dit = m ? m[2] : `${fmt(Number(v))}${SIGNE_D_UNITE.test(signe) ? ` ${signe}` : ''}${
      unite === '%' || !total ? '' : ` · ${Math.round((100 * (Number(v) || 0)) / total)} %`}`;
    return { nom: m ? m[1] : brut, dit, couleur: couleurs[i] };
  });
}

function renderPie(el, d, key, big = false) {
  d = periodeDecouper(d);
  if (charts[key]) { charts[key].destroy(); delete charts[key]; }
  if (periodeVide(el, d)) return;
  const D = d && typeof d === 'object' ? d : {};
  const valeurs = Array.isArray(D.values) ? D.values : [];
  if (!valeurs.length) {
    el.innerHTML = `<div class="rendu-vide">${escHtml(D.vide_txt || 'Aucune donnée à tracer.')}</div>`;
    return;
  }
  const J = jetons();
  const couleurs = valeurs.map((_v, i) => (Array.isArray(D.colors) && D.colors.length
    ? couleurJeton(D.colors[i % D.colors.length], serie(i)) : (i < 8 ? serie(i) : alpha(J.muted, Math.max(0.25, 0.6 - 0.12 * (i - 8))))));
  el.innerHTML = `<div class="anneau${big ? ' grand' : ''}"><div class="chart-wrap"><canvas></canvas></div><ul class="anneau-legende">${
    legendeDeLAnneau(D, valeurs, couleurs).map((x) => `<li><i style="--c:${escHtml(x.couleur)}"></i><span>${escHtml(phraseDite(x.nom))}</span><b>${
      escHtml(phraseDite(x.dit))}</b></li>`).join('')}</ul></div>`;
  periodeNoterCouverture(el, periodeCouverture(d));
  const ctx = el.querySelector('canvas');
  const police = policeDesGraphes();
  const fs = (n) => ({ size: n, ...(police ? { family: police } : {}) });
  charts[key] = new Chart(ctx, {
    type: 'doughnut',
    data: {
      labels: D.labels,
      datasets: [{
        data: valeurs,
        backgroundColor: couleurs,
        borderColor: J.panel, borderWidth: 2, borderRadius: 4, hoverOffset: 6,
      }],
    },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false, cutout: '66%', locale: 'fr-FR',
      plugins: {
        legend: { display: false },
        // La part est l'information d'un camembert : on la donne toujours,
        // sauf quand les valeurs SONT déjà des pourcentages.
        tooltip: {
          backgroundColor: J.panel, titleColor: J.texte, bodyColor: J.texte, borderColor: J.border,
          borderWidth: 1, padding: 12, cornerRadius: 10, boxPadding: 5, usePointStyle: true,
          titleFont: { ...fs(12), weight: '600' }, bodyFont: fs(12),
          callbacks: { label: (c) => {
            const tot = c.dataset.data.reduce((s, v) => s + (Number(v) || 0), 0);
            const v = `${fmt(c.parsed)} ${D.unit || ''}`.trim();
            return D.unit === '%' || !tot
              ? ` ${v}`
              : ` ${v} · ${Math.round(100 * c.parsed / tot)} %`;
          } },
        },
      },
      onClick: (evt, els) => {
        if (!els.length || !D.click || !D.keys) return;
        // En présentation, la table cible n'est pas à l'écran : pas de filtre
        if (String(key).startsWith('pres_')) return;
        toggleTableFilter(D.click.target, D.click.col, D.keys[els[0].index]);
      },
    },
  });
}

// Carte flottante partagée par plusieurs cartes (survol riche).
// Survol = aperçu ; CLIC = épinglé, sur l'élément comme dans la carte.
// L'épinglage est indispensable : sans lui la carte disparaît dès que la
// souris la quitte, donc impossible de suivre un lien.
// L'aperçu tient tant que le pointeur va de l'élément à la carte, et retour
// (on la lit, on la fait défiler) ; il se ferme quand le pointeur quitte les
// deux, après une grâce qui laisse franchir l'écart. La carte se pose du côté
// qui a le plus de place dans la zone visible (`calculerPlacement`,
// `zoneVisible`) et défile au-delà : elle ne recouvre l'élément qu'en dernier
// recours (ni dessous, ni dessus, ni à côté), et l'aperçu tient alors — avant,
// l'élément recouvert perdait le pointeur, et la carte clignotait.
const ECART_CARTE = 8;
const GRACE_CARTE_MS = 200;
const PLACE_MIN_CARTE = 120;

/* La zone où la carte se lit en entier, en coordonnées de la fenêtre : la
   fenêtre, rognée par chaque ancêtre de `el` (lui compris) qui coupe ce qui
   déborde — la présentation et le panneau d'un chiffre défilent. Le débordement de
   `body` et de `html` revient à la fenêtre : ils ne rognent rien de plus
   (`body.pres-open` le cache). Vide (l'élément hors de vue) : la fenêtre. */
function zoneVisible(el) {
  const fenetre = { top: 0, left: 0, right: window.innerWidth, bottom: window.innerHeight };
  let z = fenetre;
  for (let n = el; n && n.nodeType === 1 && n !== document.body && n !== document.documentElement;
    n = n.parentNode) {
    let st = null;
    try { st = getComputedStyle(n); } catch (_e) { st = null; }
    if (!st || !/auto|scroll|hidden|clip/.test(`${st.overflowX || ''} ${st.overflowY || ''}`)) continue;
    const r = n.getBoundingClientRect();
    z = { top: Math.max(z.top, r.top), left: Math.max(z.left, r.left),
      right: Math.min(z.right, r.right), bottom: Math.min(z.bottom, r.bottom) };
  }
  return z.right > z.left && z.bottom > z.top ? z : fenetre;
}

function installerCarteFlottante(el, carte, sources) {
  let epingle = false;
  let ouverte = null;       // l'élément dont la carte montre le détail
  let fermeture = null;     // la grâce en cours avant de fermer l'aperçu

  const annulerFermeture = () => {
    if (fermeture !== null) { clearTimeout(fermeture); fermeture = null; }
  };
  const place = (cible, html) => {
    // Le contenu défile DANS un conteneur intérieur, pas dans la carte : un
    // détail peut être long, et le ✕ doit rester au coin.
    carte.innerHTML = `<div class="rm-carte-in">${html}</div>`
      + '<button class="rm-carte-x" title="Fermer" aria-label="Fermer">✕</button>';
    carte.hidden = false;
    ouverte = cible;
    // Mesurée sans la borne de la pose précédente. Le calcul parle en
    // coordonnées de la fenêtre ; la carte se pose en absolu dans `el`, et
    // `--carte-place` la borne à ce qui tient du côté choisi.
    carte.style.removeProperty('--carte-place');
    const host = el.getBoundingClientRect();
    const r = carte.getBoundingClientRect();
    const c = cible.getBoundingClientRect();
    const z = zoneVisible(el);
    const cr = { top: c.top - z.top, bottom: c.bottom - z.top, left: c.left - z.left, right: c.right - z.left };
    const taille = { largeur: r.width, hauteur: r.height };
    const vue = { largeur: z.right - z.left, hauteur: z.bottom - z.top, marge: MARGE_POPOVER };
    let pl = calculerPlacement(cr, taille, vue, { cote: 'bas', aligne: 'debut', ecart: ECART_CARTE });
    // Ni dessous ni dessus n'offrent une place lisible (un élément presque
    // aussi haut que la zone) : la carte se pose à côté, sur toute la hauteur
    // de la zone, quitte à recouvrir l'élément — l'aperçu le tolère.
    if (pl.maxHauteur < Math.min(r.height, PLACE_MIN_CARTE)) {
      pl = calculerPlacement(cr, taille, vue, { cote: 'droite', aligne: 'debut', ecart: ECART_CARTE });
    }
    carte.style.left = `${pl.left + z.left - host.left}px`;
    carte.style.top = `${pl.top + z.top - host.top}px`;
    carte.style.setProperty('--carte-place', `${pl.maxHauteur}px`);
    carte.querySelector('.rm-carte-x').onclick = (e) => {
      e.stopPropagation(); fermer();
    };
  };
  const fermer = () => {
    annulerFermeture();
    epingle = false;
    ouverte = null;
    carte.hidden = true;
    carte.classList.remove('epingle');
    el.querySelectorAll('.surv-actif').forEach((n) => n.classList.remove('surv-actif'));
  };
  const epingler = (cible) => {
    annulerFermeture();
    epingle = true;
    carte.classList.add('epingle');
    cible.classList.add('surv-actif');
  };
  // Le pointeur quitte l'élément ou la carte : vers l'autre, l'aperçu reste ;
  // ailleurs, il se ferme après la grâce.
  const quitter = (e) => {
    if (epingle) return;
    const vers = e && e.relatedTarget && typeof e.relatedTarget.nodeType === 'number'
      ? e.relatedTarget : null;
    if (vers && (carte.contains(vers) || (ouverte && ouverte.contains(vers)))) return;
    annulerFermeture();
    fermeture = setTimeout(() => {
      fermeture = null;
      if (!epingle) { carte.hidden = true; ouverte = null; }
    }, GRACE_CARTE_MS);
  };

  for (const [sel, lire] of sources) {
    el.querySelectorAll(sel).forEach((c) => {
      c.onmouseenter = () => {
        annulerFermeture();
        // Revenu de la carte sur le même élément : rien ne se refait, la
        // carte garde son défilement.
        if (!epingle && !(ouverte === c && !carte.hidden)) place(c, lire(c));
      };
      c.onmouseleave = quitter;
      c.onclick = (e) => {
        // Un clic sur un lien DANS la cible garde son comportement.
        if (e.target.closest('a')) return;
        e.stopPropagation();
        const deja = epingle && c.classList.contains('surv-actif');
        fermer();
        if (deja) return;               // re-cliquer sur le même élément referme
        place(c, lire(c));
        epingler(c);
      };
    });
  }
  carte.onmouseenter = annulerFermeture;
  carte.onmouseleave = quitter;
  // Un clic dans l'aperçu l'épingle, sans le refaire ; épinglée, la carte
  // reste tant qu'on ne clique pas ailleurs ni Échap. Un lien garde son
  // comportement. Un lien [data-gokpi] doit atteindre le délégué du
  // document : on le laisse remonter, et on ferme la carte puisqu'une
  // fenêtre s'ouvre.
  carte.onclick = (e) => {
    if (e.target.closest('[data-gokpi]')) { fermer(); return; }
    e.stopPropagation();
    if (!epingle && ouverte && !e.target.closest('a')) epingler(ouverte);
  };
  document.addEventListener('click', () => { if (epingle) fermer(); });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && epingle) fermer();
  });
}

const MOIS_COURTS = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin',
  'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.'];

function fmtMois(m) {
  return `${MOIS_COURTS[parseInt(m.slice(5), 10) - 1]}<br><span class="an">${texteHtml(m.slice(2, 4))}</span>`;
}

/* ═══════════════════════════════════════════════════════════════════════
   LA PÉRIODE — le filtre natif du cockpit

   Un bouton en tête de toute page qui porte une carte qui suit la période
   (`/api/meta` → `kpis[].periode`) : des raccourcis (« 12 mois », « Année
   en cours », « L'exercice »…) et « Choisir les mois ». Leurs bornes viennent
   du serveur (`META.periodes`, `periode_core.pour_meta`) : le navigateur
   et le calcul ont les mêmes, au mois près. Le choix se garde dans le
   navigateur (`doctrine.periode`) — un confort de lecteur, rien de partagé.

   Deux sortes de cartes la suivent, et le châssis les sert toutes deux :
   · une carte MENSUELLE (`periode: true` et `mois` dans sa charge) se
     DÉCOUPE ici, sans serveur — renderChart, renderTable et renderPie le
     font eux-mêmes (`periodeDecouper`), le type `mensuel` (cards.js) agrège
     sa ligne TOTAL sur les mois retenus ;
   · une carte PÉRIODIQUE (`periode: "serveur"`, ses `bornes` et ses
     `variantes["début:fin"]`) porte sa valeur pour chaque raccourci : le
     changement est immédiat ; une autre période se demande UNE fois à
     `/api/periode/kpi/{clé}` et se garde dans la page (`PERIODES_LUES`).
   Une carte qui la suit s'abonne (`periodeAbonner`) : changer de période
   la redessine. Une carte d'instance (registerCard) reçoit la charge
   ENTIÈRE ; elle s'abonne de même, lit les bornes (`periodeBornes`), juge
   un mois (`periodeDans`) et découpe une charge mensuelle
   (`periodeDecouper`).

   La valeur canonique (sans bornes : le dernier mois plein) reste celle de
   l'historique, des couloirs et des calibrations : un couloir ne se juge
   que sur elle. Rien ici ne touche au DOM au chargement du script.
   ═══════════════════════════════════════════════════════════════════════ */
const PERIODE_CLE = 'doctrine.periode';
const PERIODE_RACCOURCIS = [['mois', 'Dernier mois'], ['3m', '3 mois'], ['6m', '6 mois'],
  ['12m', '12 mois'], ['annee', 'Année en cours'], ['exercice', 'L’exercice'],
  ['ouverture', 'Depuis le début de l’activité'], ['prochains', '3 prochains mois'],
  ['perso', 'Choisir les mois']];
const PERIODE_DEFAUT = '12m';
const PERIODE_MAX_MOIS = 120;             // periode_core.MAX_MOIS : la route refuse au-delà
const PERIODES_LUES_MAX = 200;            // les périodes demandées au serveur, gardées dans la page
const PERIODE_MOIS_RX = /^\d{4}-(0[1-9]|1[0-2])$/;
const PERIODE_ABONNES = new Map();        // élément → rendu à rejouer quand la période change
const PERIODES_LUES = new Map();          // « clé|début:fin » → charge
const PERIODES_EN_VOL = new Map();        // « clé|début:fin » → promesse (une requête à la fois)
const PERIODE_A_RAFRAICHIR = new Set();   // clés recalculées : leur prochaine demande force le serveur
const PERIODES_VERSIONS = new Map();      // KPI en SQL : clé → empreinte de la requête dont viennent ses périodes lues
const PERIODES_CALCULS = new WeakMap();   // charge reçue de la route → { computed_at, duration_ms } de son calcul
let PERIODE = null;                       // { preset } | { preset: 'perso', debut, fin } — lu à la 1re utilisation

function periodeMoisPlus(m, n) {
  const [a, mm] = String(m).split('-').map(Number);
  const x = a * 12 + (mm - 1) + n;
  return `${String(Math.floor(x / 12)).padStart(4, '0')}-${String((x % 12) + 1).padStart(2, '0')}`;
}

function periodeLongueur(debut, fin) {
  const [a1, m1] = String(debut).split('-').map(Number);
  const [a2, m2] = String(fin).split('-').map(Number);
  return (a2 - a1) * 12 + (m2 - m1) + 1;
}

// « sept. 26 »
function periodeMoisCourt(m) {
  return PERIODE_MOIS_RX.test(m || '') ? `${MOIS_COURTS[Number(m.slice(5)) - 1]} ${m.slice(2, 4)}` : String(m || '');
}

/* Ce que dit le bouton : « déc. 2025 → nov. 2026 », « janv. → déc. 2026 »
   dans une même année, « nov. 2026 » pour un seul mois. */
function periodeDates(b) {
  if (!b || !PERIODE_MOIS_RX.test(b.debut || '') || !PERIODE_MOIS_RX.test(b.fin || '')) return '';
  const mois = (m) => MOIS_COURTS[Number(m.slice(5)) - 1];
  const an = (m) => m.slice(0, 4);
  if (b.debut === b.fin) return `${mois(b.fin)} ${an(b.fin)}`;
  return `${mois(b.debut)}${an(b.debut) === an(b.fin) ? '' : ` ${an(b.debut)}`} → ${mois(b.fin)} ${an(b.fin)}`;
}

// « sept. 2026 », ou « janv. 26 → sept. 26 · 9 mois »
function periodeLibelle(b) {
  if (!b || !b.debut || !b.fin) return '';
  if (b.debut === b.fin) return PERIODE_MOIS_RX.test(b.debut) ? `${MOIS_COURTS[Number(b.debut.slice(5)) - 1]} ${b.debut.slice(0, 4)}` : b.debut;
  return `${periodeMoisCourt(b.debut)} → ${periodeMoisCourt(b.fin)} · ${periodeLongueur(b.debut, b.fin)} mois`;
}

/* Le calendrier servi : `META.periodes` (raccourcis et bornes), et le
   contexte (dernier mois plein, mois en cours) pour un serveur qui ne le
   sert pas encore. */
function periodeCalendrier() {
  const P = (typeof META !== 'undefined' && META && META.periodes && typeof META.periodes === 'object') ? META.periodes : null;
  const ctx = (typeof META !== 'undefined' && META && META.ctx) || {};
  let dernier = PERIODE_MOIS_RX.test(ctx.last_full_month || '') ? ctx.last_full_month : null;
  let courant = PERIODE_MOIS_RX.test(ctx.current_month || '') ? ctx.current_month : null;
  if (!dernier || !courant) {
    const auj = new Date();
    const ici = `${auj.getFullYear()}-${String(auj.getMonth() + 1).padStart(2, '0')}`;
    courant = courant || ici;
    dernier = dernier || periodeMoisPlus(courant, -1);
  }
  return {
    presets: (P && P.presets && typeof P.presets === 'object') ? P.presets : null,
    libelles: (P && P.libelles) || {},
    ordre: (P && Array.isArray(P.ordre)) ? P.ordre : null,
    defaut: (P && P.defaut) || PERIODE_DEFAUT,
    max: (P && Number(P.max_mois)) || PERIODE_MAX_MOIS,
    // La fenêtre que la route accepte (periode_core.fenetre) : « Choisir les
    // mois » ne propose rien au-delà.
    fenetre: (P && Array.isArray(P.fenetre) && P.fenetre.length === 2
      && P.fenetre.every((m) => PERIODE_MOIS_RX.test(m || ''))) ? P.fenetre : null,
    dernier, courant,
  };
}

/* Le calendrier relu par le tour périodique de /api/meta (`periodes`, et le
   contexte : dernier mois plein, mois en cours). Une page restée ouverte au
   changement de mois — un écran mural — garderait sinon les bornes de la
   veille pour « 12 mois » : le nouveau mois manquerait aux cartes
   mensuelles, et chaque carte périodique rechargée passerait par la route,
   faute de variante à ces bornes. Changé, le choix du lecteur (le
   raccourci) se réapplique sur les bornes neuves : le bouton et les cartes
   se redessinent. → vrai s'il a changé. */
function majPeriodes(m) {
  if (!m || typeof m !== 'object' || typeof META === 'undefined' || !META) return false;
  const lire = () => JSON.stringify([META.periodes || null, (META.ctx || {}).last_full_month || null,
    (META.ctx || {}).current_month || null]);
  const avant = lire();
  if (m.periodes !== undefined) META.periodes = m.periodes;
  if (m.ctx && typeof m.ctx === 'object') META.ctx = m.ctx;
  if (lire() === avant) return false;
  const choix = periodeChoisie();
  PERIODE = null;
  periodeChanger(choix);
  return true;
}

/* Les raccourcis offerts, dans l'ordre : ceux du serveur, sinon ceux qui se
   calculent sans calendrier (ni ouverture ni exercice) — puis « Choisir les
   mois ». Un exercice qui est l'année civile ne s'offre pas deux fois :
   « Année en cours » le dit déjà. */
function periodeRaccourcis() {
  const cal = periodeCalendrier();
  const libelle = (nom) => cal.libelles[nom] || (PERIODE_RACCOURCIS.find(([n]) => n === nom) || [nom, nom])[1];
  const noms = cal.presets
    ? (cal.ordre || Object.keys(cal.presets)).filter((n) => Array.isArray(cal.presets[n])
      && !(n === 'exercice' && String(cal.presets.annee) === String(cal.presets.exercice)))
    : ['mois', '3m', '6m', '12m', 'annee', 'prochains'];
  return [...noms.map((n) => [n, libelle(n)]), PERIODE_RACCOURCIS[PERIODE_RACCOURCIS.length - 1]];
}

/* Le raccourci dont les bornes sont affichées : un choix retombé sur le
   défaut (raccourci disparu) se lit tel qu'il s'applique. */
function periodeActif() {
  const { preset } = periodeChoisie();
  const offerts = periodeRaccourcis().map(([n]) => n);
  if (offerts.includes(preset)) return preset;
  const cal = periodeCalendrier();
  return preset === 'exercice' && cal.presets && Array.isArray(cal.presets.exercice) ? 'annee' : cal.defaut;
}

function periodeNormaliser(p) {
  const cal = periodeCalendrier();
  if (!p || typeof p !== 'object' || typeof p.preset !== 'string') return { preset: cal.defaut };
  if (p.preset !== 'perso') return { preset: p.preset };
  let debut = PERIODE_MOIS_RX.test(p.debut || '') ? p.debut : cal.dernier;
  let fin = PERIODE_MOIS_RX.test(p.fin || '') ? p.fin : cal.dernier;
  if (debut > fin) [debut, fin] = [fin, debut];
  if (cal.fenetre) {
    const borner = (m) => (m < cal.fenetre[0] ? cal.fenetre[0] : (m > cal.fenetre[1] ? cal.fenetre[1] : m));
    debut = borner(debut);
    fin = borner(fin);
  }
  if (periodeLongueur(debut, fin) > cal.max) debut = periodeMoisPlus(fin, -(cal.max - 1));
  return { preset: 'perso', debut, fin };
}

/* Le choix du lecteur : gardé dans ce navigateur, lu à la première
   utilisation (jamais au chargement du script). Un stockage absent ou qui
   lève (navigation privée) laisse le défaut du calendrier. */
function periodeChoisie() {
  if (PERIODE) return PERIODE;
  let lu = null;
  try {
    if (typeof localStorage !== 'undefined') lu = JSON.parse(localStorage.getItem(PERIODE_CLE) || 'null');
  } catch (_e) { lu = null; }
  const choix = periodeNormaliser(lu);
  // Avant /api/meta, le défaut du calendrier n'est pas encore connu : rien ne se fige.
  if (typeof META !== 'undefined' && META) PERIODE = choix;
  return choix;
}

/* Les bornes de la période choisie : {debut, fin}, mois AAAA-MM inclus. Un
   raccourci que le serveur ne sert pas (une ouverture qui n'est plus
   déclarée) retombe sur le défaut du calendrier. */
function periodeBornes(p) {
  const choix = p ? periodeNormaliser(p) : periodeChoisie();
  const cal = periodeCalendrier();
  if (choix.preset === 'perso') return { debut: choix.debut, fin: choix.fin };
  const servi = (nom) => (cal.presets && Array.isArray(cal.presets[nom]) ? { debut: cal.presets[nom][0], fin: cal.presets[nom][1] } : null);
  const local = (nom) => {
    const d = cal.dernier;
    switch (nom) {
      case 'mois': return { debut: d, fin: d };
      case '3m': return { debut: periodeMoisPlus(d, -2), fin: d };
      case '6m': return { debut: periodeMoisPlus(d, -5), fin: d };
      case '12m': return { debut: periodeMoisPlus(d, -11), fin: d };
      case 'prochains': return { debut: cal.courant, fin: periodeMoisPlus(cal.courant, 2) };
      case 'annee': return { debut: `${cal.courant.slice(0, 4)}-01`, fin: `${cal.courant.slice(0, 4)}-12` };
      default: return null;
    }
  };
  const lire = (nom) => (cal.presets ? servi(nom) : local(nom));
  return lire(choix.preset) || lire(cal.defaut) || lire(PERIODE_DEFAUT) || local(PERIODE_DEFAUT);
}

function periodeDans(m, b) {
  const B = b || periodeBornes();
  return typeof m === 'string' && m >= B.debut && m <= B.fin;
}

/* S'abonner : `rendre()` se rejoue quand la période change. Un élément n'a
   qu'un abonnement, et un élément sorti de la page s'oublie (purgé à chaque
   abonnement : une page laissée ouverte toute la journée ne garde pas les
   cartes des onglets quittés). L'abonnement de la CARTE (`carte` vrai :
   rendreKpi, qui redessine tout — découpe, variante, `dataset.periode` que
   lit « Copier ») prime : un rendu qui s'abonne lui-même dans un élément que
   sa carte tient déjà (un compte de résultat, des onglets) ne le remplace
   pas — la carte le redessine déjà. */
function periodeAbonner(el, rendre, carte = false) {
  if (!el || typeof rendre !== 'function') return;
  for (const x of [...PERIODE_ABONNES.keys()]) if (x.isConnected === false) PERIODE_ABONNES.delete(x);
  const deja = PERIODE_ABONNES.get(el);
  if (!carte && deja && deja.carte) return;
  if (carte) rendre.carte = true;
  PERIODE_ABONNES.set(el, rendre);
}

function periodeDesabonner(el) {
  if (el) PERIODE_ABONNES.delete(el);
}

function periodeChanger(p) {
  PERIODE = periodeNormaliser(p);
  try {
    if (typeof localStorage !== 'undefined') localStorage.setItem(PERIODE_CLE, JSON.stringify(PERIODE));
  } catch (_e) { /* navigation privée : le choix vaut pour la page */ }
  document.querySelectorAll('.periode-barre').forEach(periodeDessinerBarre);
  for (const [el, rendre] of [...PERIODE_ABONNES]) {
    if (el.isConnected === false) { PERIODE_ABONNES.delete(el); continue; }
    try { rendre(); } catch (e) { console.warn('période :', e); }
  }
  const board = $('#board');
  if (board) periodeNoterLesCartes(board);
}

/* Une charge MENSUELLE réduite aux mois de la période : `labels`, `mois`,
   `infobulles`, `values` (un camembert), `tete` (le chiffre d'un
   graphique, un nombre par point), `rows` (un tableau dont `mois`
   suit les lignes — une ligne sans mois reste), les `values`, `etats` et
   `infobulles` des séries, les `valeurs` d'un tableau mensuel, et `prevus`
   (les mois sans réel, lus dans une prévision) bornés. Une autre charge
   revient telle quelle. Le miroir de `periode_core.decouper`. */
function periodeDecouper(d, b) {
  if (!d || typeof d !== 'object' || d.periode !== true || !Array.isArray(d.mois)) return d;
  const B = b || periodeBornes();
  let idx = d.mois.map((m, i) => (!m || periodeDans(m, B) ? i : -1)).filter((i) => i >= 0);
  // Une ligne TOTAL sans mois (précalculée sur TOUS les mois) ne survit pas
  // à une découpe qui retire des mois, ni à une période qui commence avant
  // le premier mois de la charge (« Depuis le début de l'activité »,
  // « Choisir les mois ») : elle mentirait sur la période — elle ne somme que
  // les mois portés. Le type `mensuel` recalcule la sienne, et la nomme.
  const premier = d.mois.filter((m) => typeof m === 'string' && m).sort()[0];
  if (Array.isArray(d.rows) && (d.mois.some((m, i) => m && !idx.includes(i)) || (premier && B.debut < premier))) {
    idx = idx.filter((i) => d.mois[i] || !(Array.isArray(d.rows[i])
      && /^\s*TOTAL\b/i.test(teteDeLigne(d.rows[i][0]))));
  }
  const pick = (a) => idx.filter((i) => i < a.length).map((i) => a[i]);
  const out = { ...d };
  for (const cle of ['labels', 'mois', 'infobulles', 'values', 'rows']) {
    if (Array.isArray(d[cle])) out[cle] = pick(d[cle]);
  }
  if (d.tete && typeof d.tete === 'object') {
    out.tete = { ...d.tete };
    for (const cle of ['valeurs', 'contre']) if (Array.isArray(d.tete[cle])) out.tete[cle] = pick(d.tete[cle]);
  }
  if (Array.isArray(d.series)) {
    out.series = d.series.map((s) => {
      if (!s || typeof s !== 'object') return s;
      const t = { ...s };
      for (const cle of ['values', 'etats', 'infobulles']) if (Array.isArray(s[cle])) t[cle] = pick(s[cle]);
      return t;
    });
  }
  if (d.valeurs && typeof d.valeurs === 'object') {
    out.valeurs = {};
    for (const [cle, v] of Object.entries(d.valeurs)) out.valeurs[cle] = Array.isArray(v) ? pick(v) : v;
  }
  // `prevus` : une liste de mois (bornée à la période) ou, à la manière des
  // graphiques (indicesPrevus), un booléen par point (découpé comme eux).
  if (Array.isArray(d.prevus)) {
    out.prevus = d.prevus.some((m) => typeof m === 'boolean')
      ? pick(d.prevus) : d.prevus.filter((m) => periodeDans(m, B));
  }
  return out;
}

/* Une charge découpée qui n'a plus aucun mois : la carte le dit, au lieu
   d'un graphique vide. → vrai si c'est le cas (le rendu s'arrête là). */
function periodeVide(el, d) {
  if (!d || d.periode !== true || !Array.isArray(d.mois) || d.mois.length) return false;
  el.innerHTML = '<div class="periode-vide">Aucun mois de cette carte dans la période choisie.</div>';
  return true;
}

/* Ce qu'une charge MENSUELLE porte de la période (découpée ou non) : null
   quand elle la couvre de bout en bout — ou n'en porte aucun mois
   (periodeVide le dit) —, sinon `{n, N, premier, dernier, passe}` : les n
   mois de la période qu'elle couvre, de son premier mois porté à son
   dernier, sur les N de la période, et `passe` vrai quand un mois PLEIN de
   la période (jusqu'au dernier mois plein) tombe AVANT son premier mois ou
   APRÈS son dernier — un historique plus court que la période (« Depuis le
   début de l'activité », « Choisir les mois »), une source arrêtée avant la
   fin. Faux quand ne manquent que des mois encore à venir. Un mois sans
   ligne ENTRE deux mois portés compte : un tableau d'événements n'a pas de
   ligne pour un mois sans événement, et ce mois n'est pas une donnée
   manquante. La note sous un rendu, le TOTAL du type `mensuel` et le MCP
   (`periode_core.couverture`) comptent tous ainsi — un seul nombre pour la
   même charge. Le core propose lui-même des périodes plus longues qu'une
   charge : sans ce compte, la somme de ses mois passerait pour celle de
   toute la période. */
function periodeCouverture(d, b) {
  if (!d || typeof d !== 'object' || d.periode !== true || !Array.isArray(d.mois)) return null;
  const B = b || periodeBornes();
  if (!B || !PERIODE_MOIS_RX.test(B.debut || '') || !PERIODE_MOIS_RX.test(B.fin || '') || B.debut > B.fin) return null;
  const portes = [...new Set(d.mois.filter((m) => typeof m === 'string' && PERIODE_MOIS_RX.test(m)
    && periodeDans(m, B)))].sort();
  const N = periodeLongueur(B.debut, B.fin);
  if (!portes.length) return null;
  const premier = portes[0];
  const dernier = portes[portes.length - 1];
  const n = periodeLongueur(premier, dernier);
  if (n >= N) return null;
  const plein = periodeCalendrier().dernier;
  const borne = B.fin < plein ? B.fin : plein;
  const passe = (B.debut < premier && B.debut <= plein) || dernier < borne;
  return { n, N, premier, dernier, passe };
}

// « janv. 25 → déc. 25 », ou « déc. 25 » : les mois qu'une charge porte.
function periodePlage(c) {
  return c.premier === c.dernier ? periodeMoisCourt(c.premier)
    : `${periodeMoisCourt(c.premier)} → ${periodeMoisCourt(c.dernier)}`;
}

/* Un graphique, un camembert ou un tableau mensuel à qui il manque des mois
   PLEINS au début ou à la fin de la période le dit sous son rendu — sinon le
   lecteur prendrait les mois absents pour une activité nulle, ou le premier
   mois de la carte pour le début de la période. Des mois seulement à venir
   ne se disent pas : l'axe s'arrête où les données s'arrêtent. Elle compte
   les mois de son premier à son dernier (`periodeCouverture`) : un mois
   sans ligne entre les deux n'en retire pas. Posée DANS le rendu
   (renderChart, renderPie, drawTable) : un redessin — l'apparence, un
   filtre — la repose. */
function periodeNoterCouverture(el, c) {
  if (!c || !c.passe || !el || typeof el.insertAdjacentHTML !== 'function') return;
  el.insertAdjacentHTML('beforeend', `<div class="periode-couverture">${escHtml(
    `Cette carte couvre ${c.n} des ${c.N} mois de la période : ${periodePlage(c)}.`)}</div>`);
}

/* ── LE BOUTON DE LA PÉRIODE ─────────────────────────────────────────────
   Il dit la période choisie et ses dates, et ouvre un panneau : les
   raccourcis, chacun avec ses dates, puis « Choisir les mois » — un clic sur
   le premier, un clic sur le dernier. Sur un téléphone, la feuille pose ce
   panneau en bas de l'écran, sur un voile. */
const REQUETE_TELEPHONE = '(max-width: 760px)';

/* Un bouton pour ces cartes ? Oui si l'une suit la période, d'après ce que
   le registre DÉCLARE (periodeDeclaree : un KPI en SQL seulement en
   'serveur', sa charge ne portant jamais ses mois). */
function periodeUtile(kpis) {
  return (kpis || []).some((k) => !!periodeDeclaree(k));
}

/* Il se CONSTRUIT une fois (et de nouveau seulement si les raccourcis ou la
   fenêtre servis changent), puis se met à jour EN PLACE : reconstruire
   détruirait l'élément qui a le focus, et le clavier retomberait sur la
   page. */
function periodeSignature() {
  return JSON.stringify([periodeRaccourcis(), periodeFenetre()]);
}

/* La fenêtre des mois offerts : celle du serveur (`periode_core.fenetre`),
   sinon dix ans avant le mois en cours et deux après. */
function periodeFenetre() {
  const cal = periodeCalendrier();
  return cal.fenetre || [periodeMoisPlus(cal.courant, -cal.max), periodeMoisPlus(cal.courant, 24)];
}

function periodeDessinerBarre(barre) {
  if (!barre) return;
  const signature = periodeSignature();
  if (barre.dataset.signature !== signature || !barre.querySelector('.periode-btn')) {
    if (barre.classList.contains('pop-ouvert')) fermerPopovers();
    periodeConstruireBarre(barre);
    barre.dataset.signature = signature;
  }
  periodeMajBarre(barre);
}

function periodeConstruireBarre(barre) {
  for (const c of Array.from(barre.children || [])) c.remove();
  const poser = (parent, balise, classe, texte) => {
    const e = document.createElement(balise);
    if (balise === 'button') e.type = 'button';
    if (classe) e.className = classe;
    if (texte) e.textContent = texte;
    parent.appendChild(e);
    return e;
  };
  const dessin = (parent, classe, svg) => { poser(parent, 'span', classe).innerHTML = svg; };

  const bouton = poser(barre, 'button', 'periode-btn');
  bouton.setAttribute('aria-haspopup', 'dialog');
  bouton.setAttribute('aria-expanded', 'false');
  dessin(bouton, 'periode-ic', svgIcone('calendrier'));
  poser(bouton, 'span', 'lecteur-seul', 'Période : ');
  poser(bouton, 'span', 'periode-nom');
  poser(bouton, 'span', 'periode-dates');
  dessin(bouton, 'periode-bas', svgChassis('bas'));
  poser(barre, 'div', 'periode-voile').onclick = () => fermerPopovers();
  const volet = poser(barre, 'div', 'periode-volet');
  volet.setAttribute('role', 'dialog');
  volet.setAttribute('aria-label', 'Choisir la période');

  const liste = poser(volet, 'div', 'periode-liste');
  poser(liste, 'p', 'periode-titre', 'Période');
  for (const [nom, libelle] of periodeRaccourcis()) {
    if (nom === 'perso') poser(liste, 'hr');
    const choix = poser(liste, 'button', 'periode-choix');
    choix.dataset.preset = nom;
    dessin(choix, 'periode-coche', svgChassis('coche'));
    poser(choix, 'span', 'periode-choix-nom', libelle);
    poser(choix, 'span', 'periode-choix-dates');
    if (nom === 'perso') dessin(choix, 'periode-suite', svgChassis('droite'));
    choix.onclick = nom === 'perso' ? () => periodeOuvrirMois(barre) : () => periodeChoisir(barre, { preset: nom });
  }

  const mois = poser(volet, 'div', 'periode-mois');
  mois.hidden = true;
  const tete = poser(mois, 'div', 'periode-mois-tete');
  tete.appendChild(boutonIcone('periode-rond', 'gauche', 'Revenir aux périodes', () => {
    periodeMontrerListe(barre, true);
    periodeFocus(barre, '[data-preset="perso"]');
  }));
  poser(tete, 'p', '', 'Choisir les mois');
  const annee = poser(mois, 'div', 'periode-annee');
  annee.appendChild(boutonIcone('periode-rond periode-avant', 'gauche', 'Année précédente', () => periodeTourner(barre, -1)));
  poser(annee, 'strong', 'periode-an').setAttribute('aria-live', 'polite');
  annee.appendChild(boutonIcone('periode-rond periode-apres', 'droite', 'Année suivante', () => periodeTourner(barre, 1)));
  const grille = poser(mois, 'div', 'periode-grille');
  for (const nom of MOIS_COURTS) {
    const c = poser(grille, 'button', 'periode-case', nom);
    c.onclick = () => periodePrendre(barre, c.dataset.mois);
  }
  poser(mois, 'p', 'periode-consigne').setAttribute('role', 'status');
  poser(mois, 'button', 'periode-voir').onclick = () => {
    const S = barre.periodeMois;
    if (S) periodeChoisir(barre, { preset: 'perso', debut: S.debut, fin: S.fin || S.debut });
  };

  bouton.onclick = () => {
    periodeMontrerListe(barre, true);
    basculerPopover(barre, bouton, volet, periodePlaceDuVolet);
    if (barre.classList.contains('pop-ouvert')) periodeFocus(barre, '.periode-choix.active');
  };
  // Le clavier sort du panneau : il se ferme, au lieu de couvrir ce qu'on lit.
  barre.addEventListener('focusout', (e) => {
    if (e.relatedTarget && !barre.contains(e.relatedTarget) && barre.classList.contains('pop-ouvert')) fermerPopovers();
  });
}

// Sous le bouton, bord droit contre bord droit ; sur un téléphone, la feuille le pose en bas de l'écran.
function periodePlaceDuVolet() {
  try {
    if (window.matchMedia(REQUETE_TELEPHONE).matches) return null;
  } catch (_e) { /* pas de requête de média : sous le bouton */ }
  return { cote: 'bas', aligne: 'fin', ecart: 8 };
}

function periodeFocus(barre, selecteur) {
  const e = barre.querySelector(selecteur);
  if (e && typeof e.focus === 'function') e.focus({ preventScroll: true });
}

function periodeMontrerListe(barre, oui) {
  barre.querySelector('.periode-liste').hidden = !oui;
  barre.querySelector('.periode-mois').hidden = oui;
  replacerPopover();
}

function periodeChoisir(barre, choix) {
  fermerPopovers();
  periodeFocus(barre, '.periode-btn');
  periodeChanger(choix);
}

function periodeMajBarre(barre) {
  const actif = periodeActif();
  const b = periodeBornes();
  const ecrire = (hote, selecteur, texte) => { const e = hote.querySelector(selecteur); if (e) e.textContent = texte; };
  const n = periodeLongueur(b.debut, b.fin);
  ecrire(barre, '.periode-nom', actif !== 'perso' ? (periodeRaccourcis().find(([x]) => x === actif) || ['', ''])[1]
    : (n === 1 ? 'Un mois' : `${n} mois`));
  ecrire(barre, '.periode-dates', periodeDates(b));
  for (const c of barre.querySelectorAll('.periode-choix')) {
    const nom = c.dataset.preset;
    c.classList.toggle('active', nom === actif);
    if (nom !== 'perso') c.setAttribute('aria-pressed', String(nom === actif));
    ecrire(c, '.periode-choix-dates', nom !== 'perso' ? periodeDates(periodeBornes({ preset: nom }))
      : (actif === 'perso' ? periodeDates(b) : ''));
  }
}

/* ── « Choisir les mois » : un clic choisit le premier, un second le dernier.
   `barre.periodeMois` : l'année montrée, le premier mois, le dernier (null
   tant qu'il n'est pas choisi). */
function periodeOuvrirMois(barre) {
  const b = periodeBornes();
  barre.periodeMois = { an: Number(b.fin.slice(0, 4)), debut: b.debut, fin: b.fin };
  periodeMajMois(barre);
  periodeMontrerListe(barre, false);
  periodeFocus(barre, '.periode-rond');
}

function periodePrendre(barre, m) {
  const S = barre.periodeMois;
  if (!S) return;
  if (S.fin) [S.debut, S.fin] = [m, null];
  else [S.debut, S.fin] = m < S.debut ? [m, S.debut] : [S.debut, m];
  periodeMajMois(barre);
}

function periodeTourner(barre, n) {
  const S = barre.periodeMois;
  const [premier, dernier] = periodeFenetre().map((m) => Number(m.slice(0, 4)));
  if (!S || S.an + n < premier || S.an + n > dernier) return;
  S.an += n;
  periodeMajMois(barre);
}

function periodeMajMois(barre) {
  const S = barre.periodeMois;
  const fen = periodeFenetre();
  const { max } = periodeCalendrier();
  const fin = S.fin || S.debut;
  const trop = periodeLongueur(S.debut, fin) > max;
  barre.querySelector('.periode-an').textContent = String(S.an);
  // Au bout de la fenêtre, la flèche s'éteint sans perdre le focus.
  barre.querySelector('.periode-avant').setAttribute('aria-disabled', String(`${S.an}-01` <= fen[0]));
  barre.querySelector('.periode-apres').setAttribute('aria-disabled', String(`${S.an}-12` >= fen[1]));
  barre.querySelectorAll('.periode-case').forEach((c, i) => {
    const m = `${S.an}-${String(i + 1).padStart(2, '0')}`;
    const pris = m >= S.debut && m <= fin;
    c.dataset.mois = m;
    c.disabled = m < fen[0] || m > fen[1];
    c.className = `periode-case${pris ? ' pris' : ''}${m === S.debut ? ' debut' : ''}${m === fin ? ' fin' : ''}`;
    c.setAttribute('aria-pressed', String(pris));
    c.setAttribute('aria-label', `${MOIS_LONGS[i]} ${S.an}`);
  });
  barre.querySelector('.periode-consigne').textContent = trop ? `Choisissez au plus ${max} mois.`
    : (S.fin ? 'Un premier clic choisit le début, un second la fin.' : 'Cliquez maintenant sur le dernier mois.');
  const voir = barre.querySelector('.periode-voir');
  voir.textContent = `Voir ${periodeDates({ debut: S.debut, fin })}`;
  voir.disabled = trop;
}

function periodeCreerBarre() {
  const barre = document.createElement('div');
  barre.className = 'periode-barre a-pop';
  periodeDessinerBarre(barre);
  return barre;
}

/* Le bouton qui commande ces cartes, s'il est posé : en tête de la page, ou
   dans ce qui les porte. `plateau` : par défaut, celui de la page. */
function periodeDuPlateau(plateau) {
  const B = plateau || $('#board');
  const tete = B && B.id === 'board' ? $('#page-tete') : null;
  return (tete && tete.querySelector('.periode-barre')) || (B && B.querySelector('.periode-barre')) || null;
}

/* Un seul bouton par page : en face de son titre, dans l'en-tête de Mon
   espace ou d'un tableau ; ailleurs (la réponse d'une demande), avant la
   première carte. */
function periodePoserBarre(plateau) {
  if (!plateau || periodeDuPlateau(plateau)) return null;
  const barre = periodeCreerBarre();
  const tete = plateau.id === 'board' ? $('#page-tete') : null;
  const outils = tete && !tete.hidden ? tete.querySelector('.page-outils') : null;
  const entete = outils ? null : plateau.querySelector('.tdb-entete');
  if (outils) outils.appendChild(barre);
  else if (entete) entete.insertBefore(barre, entete.querySelector('.tdb-msg'));
  else {
    plateau.insertBefore(barre, Array.from(plateau.children || [])
      .find((c) => c.classList && (c.classList.contains('card') || c.classList.contains('section-head'))) || null);
  }
  return barre;
}

/* Mon espace ou un tableau dont AUCUNE carte ne suit la période : pas de
   bouton — il n'y changerait rien —, mais une phrase douce : le lecteur le
   cherche, elle dit pourquoi il n'y est pas. Elle part dès qu'une charge qui
   la suit pose le bouton (periodeAssurerBarre). Un onglet, dont les cartes
   sont celles que l'instance y a mises, n'a ni bouton ni phrase. */
function periodeNoterAucune(board, cle) {
  if (!board || typeof board.querySelector !== 'function') return null;
  if (periodeDuPlateau(board) || board.querySelector('.periode-aucune')) return null;
  const note = document.createElement('p');
  note.className = 'periode-aucune';
  note.textContent = `Aucune carte ${cle === 'espace' ? 'de Mon espace' : 'de ce tableau'} ne suit la période : `
    + 'chacune garde la sienne, indiquée sur la carte.';
  board.appendChild(note);
  return note;
}

/* Une charge qui suit la période arrive sur un plateau sans bouton (une
   carte que le registre ne déclarait pas) : il se pose, pour que la découpe
   ne se fasse jamais en silence — et la phrase « aucune carte ne suit », si
   elle était là, ne vaut plus. */
function periodeAssurerBarre(el) {
  const board = el && typeof el.closest === 'function' ? el.closest('#board') : null;
  if (!board || !periodePoserBarre(board)) return;
  const aucune = board.querySelector('.periode-aucune');
  if (aucune) aucune.remove();
  // Les cartes déjà posées qui ne la suivent pas le disent désormais.
  periodeNoterLesCartes(board);
}

/* ── Les cartes périodiques ── */
function periodeRetenir(id, data) {
  PERIODES_LUES.delete(id);
  PERIODES_LUES.set(id, data);
  while (PERIODES_LUES.size > PERIODES_LUES_MAX) PERIODES_LUES.delete(PERIODES_LUES.keys().next().value);
}

/* Une carte recalculée (« Recalculer ») : ses périodes lues ne valent plus,
   et sa prochaine demande passe le mémo du serveur (`refresh=1`). */
function periodeOublier(cle) {
  for (const id of [...PERIODES_LUES.keys()]) if (id.startsWith(`${cle}|`)) PERIODES_LUES.delete(id);
  PERIODE_A_RAFRAICHIR.add(cle);
}

/* Un KPI en SQL change de VERSION sans déploiement (sa requête réécrite par
   le MCP, la page restée ouverte) : ses périodes lues dans la page sont
   celles de l'ancienne requête. Sa charge canonique porte l'empreinte de
   la requête dont elle vient : quand elle change, ses périodes lues
   s'oublient — sans forcer le serveur, dont le mémo est déjà clé par
   version (ce n'est pas « Recalculer ») —, et ses périodes encore EN VOL
   aussi : demandées sous l'ancienne, elles ne se partagent plus avec une
   demande de la nouvelle, et leur réponse ne se range pas (periodeDemander). */
function periodeSuivreVersion(cle, d) {
  const empreinte = d && typeof d.empreinte === 'string' ? d.empreinte : null;
  if (!empreinte || !estKpiSql(kpiParCle(cle))) return;
  const avant = PERIODES_VERSIONS.get(cle);
  PERIODES_VERSIONS.set(cle, empreinte);
  if (avant === undefined || avant === empreinte) return;
  periodeOublierVersion(cle);
}

function periodeOublierVersion(cle) {
  for (const memo of [PERIODES_LUES, PERIODES_EN_VOL]) {
    for (const id of [...memo.keys()]) if (id.startsWith(`${cle}|`)) memo.delete(id);
  }
}

/* La valeur canonique d'un KPI en SQL en échec SANS version dite (un
   serveur qui ne la porte pas) : rien ne prouve plus que ses périodes lues
   viennent de la requête en vigueur — elles s'oublient, celles en vol ne
   se rangeront pas (une version neuve, propre à cette lecture, que rien ne
   porte), et la période se redemande, sans `refresh=1`. */
function periodeVersionInconnue(cle) {
  if (!estKpiSql(kpiParCle(cle))) return;
  PERIODES_VERSIONS.set(cle, {});
  periodeOublierVersion(cle);
}

/* La charge d'une carte périodique pour `b`, sans requête : la valeur
   canonique si ce sont ses bornes, sa variante, ou une période déjà lue —
   de la version de `d` pour un KPI en SQL (periodeSuivreVersion) ; null
   s'il faut la demander. */
function periodeCharge(cle, d, b) {
  const id = `${b.debut}:${b.fin}`;
  periodeSuivreVersion(cle, d);
  if (Array.isArray(d.bornes) && `${d.bornes[0]}:${d.bornes[1]}` === id) return d;
  if (d.variantes && d.variantes[id] && typeof d.variantes[id] === 'object') return d.variantes[id];
  return PERIODES_LUES.get(`${cle}|${id}`) || null;
}

/* Le serveur ne fait jamais attendre une demande de période : sans place
   (quatre calculs en cours, deux pour ce compte) ou quand le même calcul
   tourne déjà, il répond aussitôt 503 « calcul en cours ». La page
   redemande alors toutes les `PERIODE_REESSAI_MS` (un peu de hasard en plus,
   pour que vingt cartes ne reviennent pas ensemble), une minute au plus, et
   seulement tant que cette période reste celle qui est choisie. */
const PERIODE_REESSAI_MS = 2000;
const PERIODE_REESSAIS = 30;

async function periodeLire(url, b) {
  const choisie = () => { const c = periodeBornes(); return c.debut === b.debut && c.fin === b.fin; };
  for (let essai = 0; ; essai += 1) {
    try {
      return await jget(url);
    } catch (e) {
      if (!calculEnCours(e) || essai >= PERIODE_REESSAIS || !choisie()) throw e;
      await new Promise((ok) => { setTimeout(ok, PERIODE_REESSAI_MS + Math.floor(Math.random() * 500)); });
      if (!choisie()) throw e;
    }
  }
}

/* Une période demandée au serveur, une fois par (carte, bornes) : deux
   rendus du même chiffre (la carte et son panneau) partagent la
   requête, et la réponse se garde dans la page. Un KPI en SQL dont la
   version a changé pendant le calcul (periodeSuivreVersion) : la réponse
   ne se range que si elle porte l'empreinte de la version lue depuis —
   celle de l'ancienne ne se sert jamais pour la nouvelle. */
function periodeDemander(cle, b) {
  const id = `${cle}|${b.debut}:${b.fin}`;
  if (PERIODES_LUES.has(id)) return Promise.resolve(PERIODES_LUES.get(id));
  if (PERIODES_EN_VOL.has(id)) return PERIODES_EN_VOL.get(id);
  const forcer = PERIODE_A_RAFRAICHIR.delete(cle);
  const version = PERIODES_VERSIONS.get(cle);
  const p = periodeLire(`/api/periode/kpi/${encodeURIComponent(cle)}?debut=${b.debut}&fin=${b.fin}${forcer ? '&refresh=1' : ''}`, b)
    .then((res) => {
      const data = (res && res.data && typeof res.data === 'object') ? res.data
        : { error: 'le serveur n’a rien renvoyé pour cette période' };
      // Le calcul de CETTE période (sa date, sa durée) : « D'où ça vient »,
      // dans le panneau, date le chiffre montré, pas la valeur canonique.
      if (res && typeof res === 'object') {
        PERIODES_CALCULS.set(data, { computed_at: res.computed_at, duration_ms: res.duration_ms });
      }
      const courante = PERIODES_VERSIONS.get(cle);
      if (courante === version || data.empreinte === courante) periodeRetenir(id, data);
      return data;
    })
    .finally(() => { if (PERIODES_EN_VOL.get(id) === p) PERIODES_EN_VOL.delete(id); });
  PERIODES_EN_VOL.set(id, p);
  return p;
}

/* Une route de période qui REFUSE (une exception de jget, pas la charge
   d'un KPI qui dit ne pas savoir) : la phrase de la carte. Un KPI en SQL
   le dit en clair, comme le refus de sa valeur (refusSql) — sa requête
   récrite sans :debut ni :fin pendant que la page était ouverte a sa
   propre phrase : il ne suit plus la période, il est toujours servi. Sans
   phrase traduite ni phrase du serveur (un 500 sans corps JSON, le réseau
   coupé), une phrase en clair — jamais « 500 /api/periode/… » ni « Failed
   to fetch ». La phrase du serveur est du TEXTE : l'appelant l'échappe. */
const PERIODE_SQL_QUITTEE = 'Ce KPI ne suit plus la période : rechargez la page.';
const PERIODE_ECHEC = 'Le calcul de cette période a échoué : réessayez dans un instant.';
function refusDePeriode(k, e) {
  const statut = e && e.status;
  const erreur = e && typeof e.erreur === 'string' ? e.erreur : '';
  if (estKpiSql(k)) {
    if (statut === 404 && erreur.startsWith('ce KPI en SQL ne se calcule pas par période')) return PERIODE_SQL_QUITTEE;
    const clair = refusSql(statut, erreur);
    if (clair) return clair;
  }
  return erreur || PERIODE_ECHEC;
}

/* La charge à montrer pour la période choisie (le panneau) : sans
   requête quand elle est connue, sinon demandée. Un refus de la route
   revient marqué (`refus`) : le panneau le dit comme une erreur, jamais
   comme un « Pas de chiffre à afficher ». */
async function periodeResoudre(cle, d) {
  const k = kpiParCle(cle);
  if (!d || (d.periode !== 'serveur' && !periodeAttendueServeur(k, d))) return d;
  const b = periodeBornes();
  const v = periodeCharge(cle, d, b);
  if (v) return v;
  try { return await periodeDemander(cle, b); } catch (e) {
    if (e && e.status === 401) { location.reload(); return null; }
    return { error: refusDePeriode(k, e), refus: true };
  }
}

/* La date du chiffre montré (« calculé le … »), que « Copier » emporte. La
   durée d'un calcul reste au serveur. */
function ligneDeCalcul(calc) {
  const C = calc && typeof calc === 'object' ? calc : {};
  return `calculé le ${dateCompte(texteKpi(C.computed_at), true)}`;
}

/* Poser la charge d'une période : « rien » et « je ne sais pas » se disent
   pour CETTE période ; le couloir (calibré sur la valeur canonique) ne se
   juge que sur elle. `base` : la charge canonique de la carte. */
function periodePoser(k, el, v, key, grand, base, b) {
  el.classList.remove('periode-calcul');
  // La période affichée, posée AVANT toute sortie : une variante vide ou en
  // erreur se dit pour CETTE période.
  if (b && b.debut && b.fin) el.dataset.periode = `${b.debut}:${b.fin}`;
  else if (v && Array.isArray(v.bornes)) el.dataset.periode = `${v.bornes[0]}:${v.bornes[1]}`;
  const carte = typeof el.closest === 'function' ? el.closest('.card') : null;
  const canonique = v === base;
  const couloir = carte && carte.querySelector('.ck-couloir');
  if (couloir && !canonique) couloir.remove();
  if (!v || v.hidden) {
    el.innerHTML = '<div class="periode-vide">Rien sur cette période.</div>';
    return;
  }
  const erreur = v.error || (canonique ? v.erreur_periode : null);
  if (erreur) { el.innerHTML = sansReponse(erreur); return; }
  const charge = { ...v };
  delete charge.variantes;
  // Un KPI en SQL : par les rendus génériques, sur sa charge assainie.
  if (estKpiSql(k)) rendreChargeSql(k, el, charge, key, grand);
  else renderPar(k.type, el, charge, key, grand);
  if (carte && canonique) { try { majCouloir(k, v, carte); } catch (_e) { /* habillage */ } }
}

/* Le jeton qui écarte une réponse de période devenue sans objet : seule la
   réponse de la DERNIÈRE période posée sur cet élément s'écrit. Tout
   passage qui pose la carte le renouvelle — une période à demander, mais
   aussi un raccourci dont la valeur est déjà connue, un rechargement, une
   panneau rouvert sur un autre KPI : sinon la réponse tardive d'une
   période abandonnée, ou l'échec de son dernier réessai (un 503 « calcul
   en cours » relancé tant qu'elle restait choisie), écraserait la valeur
   juste. Une carte QUITTÉE (un autre onglet) n'est plus abonnée, et rien
   ne renouvelle plus son jeton : la réponse ne s'écrit pas non plus dans
   un élément sorti de la page (`periodeEcartee`). → le jeton neuf. */
function periodeNouveauJeton(el) {
  if (!el || !el.dataset) return '';
  const jeton = String(Number(el.dataset.periodeJeton || 0) + 1);
  el.dataset.periodeJeton = jeton;
  return jeton;
}

/* Une réponse de période arrivée pour `el` est-elle sans objet ? Une autre
   période posée depuis (le jeton), ou l'élément sorti de la page : la
   carte reposée au retour sur son onglet est un AUTRE élément, et ses
   rendus s'enregistrent sous la même clé (`charts`, `tableState`) — dessinée
   dans l'élément quitté, la réponse détruirait le graphique visible, et le
   filtre d'un tableau viserait un tableau invisible. */
function periodeEcartee(el, jeton) {
  return !el || !el.dataset || el.dataset.periodeJeton !== jeton || el.isConnected === false;
}

/* Le rendu d'une carte qui suit la période, rejoué quand elle change. */
function rendreSurPeriode(k, el, d, key, grand) {
  const jeton = periodeNouveauJeton(el);
  if (d.periode === true) {
    // Mensuelle : le rendu découpe lui-même (renderChart, renderTable,
    // renderPie, le type `mensuel`) ; une carte d'instance lit periodeBornes().
    const b = periodeBornes();
    renderPar(k.type, el, d, key, grand);
    el.dataset.periode = `${b.debut}:${b.fin}`;
    return;
  }
  const b = periodeBornes();
  const v = periodeCharge(k.key, d, b);
  if (v) { periodePoser(k, el, v, key, grand, d, b); return; }
  // Une période à demander : la carte garde son dernier rendu, estompé, et
  // seule la réponse de la DERNIÈRE période choisie s'écrit (le jeton) —
  // dans une carte encore à l'écran (periodeEcartee).
  el.classList.add('periode-calcul');
  if (!el.innerHTML || /class="loading"/.test(el.innerHTML)) el.innerHTML = '<div class="loading">calcul de la période…</div>';
  periodeDemander(k.key, b).then((data) => {
    if (periodeEcartee(el, jeton)) return;
    periodePoser(k, el, data, key, grand, d, b);
  }).catch((e) => {
    if (periodeEcartee(el, jeton)) return;
    if (e && e.status === 401) { location.reload(); return; }
    el.classList.remove('periode-calcul');
    // L'échec se dit pour CETTE période : la carte ne garde pas la précédente.
    el.dataset.periode = `${b.debut}:${b.fin}`;
    el.innerHTML = `<div class="error">${escHtml(refusDePeriode(k, e))}</div>`;
  });
}

/* ═══════════════════════════════════════════════════════════════════════
   LES KPI EN SQL — proposés ou validés

   Un compte définit un KPI par une requête de LECTURE rangée en base
   (`kpi_sql`) : elle s'exécute sous le profil de son AUTEUR, et le chiffre
   ne se sert qu'à un lecteur dont le profil prouve qu'il la lit. Le
   serveur les annonce à part des modules (`/api/meta` → `kpis_sql` : ceux
   que le lecteur voit, sans onglet) ; un serveur qui ne sert pas
   `kpis_sql`, ou sans base, n'en annonce aucun, et rien ne change.

   Partout où l'un d'eux s'affiche — ⌘K, son panneau, le chiffre
   copié —, il porte sa marque et son auteur : « proposé, non officiel »,
   tant que le responsable de la BI ne l'a pas validé. Tout ce qu'il porte
   vient de la base (titre, description, auteur, requête, chaque cellule
   de son résultat) : tout s'échappe, et sa charge ne passe que par les
   rendus génériques du châssis, qui l'échappent — jamais par une carte
   d'instance (`registerCard`).
   ═══════════════════════════════════════════════════════════════════════ */
function texteKpi(v) { return typeof v === 'string' || typeof v === 'number' ? String(v) : ''; }

function kpisSql() {
  const liste = META && Array.isArray(META.kpis_sql) ? META.kpis_sql : [];
  return liste.filter((k) => k && typeof k === 'object' && typeof k.key === 'string' && k.key);
}

/* Un KPI par sa clé : les modules d'abord — un module gagne toujours, le
   serveur le garantit aussi —, puis les KPI en SQL. */
function kpiParCle(cle) {
  if (!META || !cle) return null;
  const modules = Array.isArray(META.kpis) ? META.kpis : [];
  return modules.find((x) => x && x.key === cle) || kpisSql().find((x) => x.key === cle) || null;
}

function estKpiSql(k) {
  return !!k && (k.sql === true || kpisSql().includes(k));
}

/* Un KPI en SQL VALIDÉ : le responsable de la BI a dit le chiffre qu'il doit
   donner sur des mois finis, et l'installation le recalcule chaque jour
   (`references_core`). `k.validation` est ce que le serveur en dit. */
function validationSql(k) {
  const v = k && k.validation;
  return v && typeof v === 'object' && !Array.isArray(v) ? v : null;
}

/* Ce que vaut un KPI en SQL : sa marque, le mot du chiffre copié, et ce que
   cela veut dire. « Validé » dit toujours sur quels mois : la carte en
   montre d'autres, que rien ne vérifie. */
function etatSql(k) {
  const v = validationSql(k) || {};
  const mois = texteKpi(v.periode);
  const etat = (marque, classe, dit) => ({ marque: marque[0].toUpperCase() + marque.slice(1), copie: marque, classe, dit });
  if (v.etat === 'valide') {
    return etat(`${v.total ? 'total validé' : 'validé'} sur ${mois}`, ' badge-valide',
      `Sur ${mois}, ${v.total ? 'son total' : 'il'} donne un chiffre connu : le responsable de la BI l’a validé, et `
      + `l’installation le recalcule chaque jour. ${v.total ? 'Ni les autres mois ni le détail ne sont vérifiés.'
        : 'Les autres mois ne sont pas vérifiés.'}`);
  }
  if (v.etat === 'derive') {
    return etat(`ne tombe plus juste sur ${mois}`, ' badge-refus',
      `Le responsable de la BI l’avait validé. Sur ${mois}, il ne donne plus le chiffre connu.`);
  }
  return { marque: 'SQL · proposé, non officiel', copie: 'proposé, non officiel', classe: '',
    dit: 'Proposé, non officiel : il n’est pas validé par le responsable de la BI.' };
}

function badgeSql(k) {
  const e = etatSql(k);
  return `<span class="badge-etat badge-sql${e.classe}" title="${escHtml(e.dit)}">${escHtml(e.marque)}</span>`;
}

/* La seconde marque d'un KPI en SQL qui SUIT la période (sa requête porte
   `:debut` et `:fin`) : sur la carte et dans son panneau, à côté de la
   première — le lecteur sait que le chiffre est celui de la période
   choisie, pas d'une fenêtre écrite dans la requête. */
// Pour un lecteur qui n'écrit pas de SQL : ni :debut ni :fin ici (la
// provenance, qui montre la requête, les nomme), ni « en haut de la page »
// (le panneau s'ouvre aussi, par ⌘K, d'une page sans barre de
// période). Le `title` ne se lit qu'au survol de la souris : sur la carte,
// l'explication est aussi DANS la marque, en texte que seul un lecteur
// d'écran restitue (`.badge-explique`) ; le panneau la dit en clair sous
// « Comment on le calcule », avec la période qu'il montre — pas dans son titre
// (`explique` faux), que la navigation par titres lirait en entier.
const BADGE_PERIODE_SQL_TITRE = 'Ce chiffre se recalcule pour la période choisie, avec les droits de son auteur.';
function badgePeriodeSql(explique = true) {
  const t = escHtml(BADGE_PERIODE_SQL_TITRE);
  return `<span class="badge-etat badge-periode" title="${t}">suit la période${
    explique ? `<span class="badge-explique"> — ${t}</span>` : ''}</span>`;
}

/* La table calculée qu'il lit ne se reconstruit plus : le jour dont datent ses
   données (`donnees_du`), sur la carte et dans le chiffre copié. */
const BADGE_ARRET_TITRE = 'La table que lit ce chiffre ne se reconstruit plus. Le responsable de la BI en voit la '
  + 'cause dans « Données ».';
function donneesDu(k) {
  const le = texteKpi(k && k.donnees_du);
  return le ? `données du ${dateCompte(le)}` : '';
}
function badgeArretSql(k, explique = true) {
  const t = escHtml(BADGE_ARRET_TITRE);
  return `<span class="badge-etat badge-refus" title="${t}">${escHtml(donneesDu(k))}${
    explique ? `<span class="badge-explique"> — ${t}</span>` : ''}</span>`;
}

// Les marques d'un KPI en SQL : ce qu'il vaut, « suit la période » s'il la suit, la date de ses données arrêtées.
function marquesSql(k, explique = true) {
  return badgeSql(k) + (periodeDeclaree(k) === 'serveur' ? ` ${badgePeriodeSql(explique)}` : '')
    + (donneesDu(k) ? ` ${badgeArretSql(k, explique)}` : '');
}

// L'explication, sous « Comment on le calcule » : la période MONTRÉE nommée.
function comprendrePeriodeSql(bornes) {
  const libelle = bornes ? periodeLibelle(bornes) : '';
  return libelle ? `Ce chiffre se recalcule pour la période choisie (ici : ${libelle}), avec les droits de son `
    + 'auteur.'
    : BADGE_PERIODE_SQL_TITRE;
}

// Son titre et son auteur (le libellé servi) : du TEXTE, que l'appelant échappe.
function titreSql(k) { return texteKpi(k && k.title) || (k && k.key) || ''; }
function auteurSql(k) { return texteKpi(k && k.auteur).trim(); }

/* La charge d'un KPI en SQL, prête pour le rendu générique de son type —
   jamais celle du serveur telle quelle. Tout y devient un nombre ou du
   TEXTE : une valeur qui serait un objet se lit en JSON, si bien qu'aucune
   cellule d'une requête ne peut se déclarer `{html}` ni porter un lien. Ce
   texte, les rendus l'échappent (renderScalar, drawTable, le tableau
   jumeau) ; une série va au canevas, du texte dessiné. Une charge difforme
   donne une carte vide, jamais cassée. */
function chargeSql(type, d) {
  const D = d && typeof d === 'object' && !Array.isArray(d) ? d : {};
  const liste = (v) => (Array.isArray(v) ? v : []);
  const texte = (v) => (v === null || v === undefined ? '' : (typeof v === 'object' ? JSON.stringify(v) : String(v)));
  const nombre = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : null);
  const cellule = (v) => (typeof v === 'number' || v === null || v === undefined ? nombre(v) : texte(v));
  if (type === 'scalar') return { value: cellule(D.value), unit: texte(D.unit) };
  if (type === 'table') {
    return { columns: liste(D.columns).map(texte),
      rows: liste(D.rows).filter(Array.isArray).map((r) => r.map(cellule)) };
  }
  return { labels: liste(D.labels).map(texte), series: liste(D.series)
    .filter((s) => s && typeof s === 'object').map((s) => ({ name: texte(s.name), values: liste(s.values).map(nombre) })) };
}

/* Comment une carte suit la période, d'après ce que le REGISTRE déclare
   (`/api/meta` → `kpis[].periode`) : 'serveur' (un calcul décoré
   `periodique`), 'mensuel' (une charge découpée dans le navigateur), ou
   null. Un KPI en SQL la suit quand sa requête porte `:debut` et `:fin`
   (`kpis_sql[].periode` : 'serveur', la seule valeur qui compte pour lui :
   sa charge ne porte jamais ses mois) ; sinon, jamais. */
function periodeDeclaree(k) {
  if (!k) return null;
  if (estKpiSql(k)) return k.periode === 'serveur' ? 'serveur' : null;
  if (k.periode === 'serveur') return 'serveur';
  if (k.periode === 'mensuel' || k.periode === true) return 'mensuel';
  return null;
}

/* La charge suit-elle la période ? La sienne (`periode`), ou celle d'une de
   ses vues (des onglets, qui s'abonnent eux-mêmes). */
function chargeSuitPeriode(d) {
  if (!d || typeof d !== 'object') return false;
  if (d.periode === true || d.periode === 'serveur') return true;
  return Array.isArray(d.vues) && d.vues.some((v) => v && v.data && typeof v.data === 'object'
    && (v.data.periode === true || v.data.periode === 'serveur'));
}

/* Une carte PÉRIODIQUE pour le registre, dont la charge servie ne l'est pas :
   une valeur rangée par un autre code (`perime` — le module vient d'être
   décoré, le serveur ne l'a pas encore recalculée). Sa valeur canonique est
   celle d'avant, sans bornes ni variantes : montrée sous le bouton de la période, elle
   passerait pour la période choisie. La page demande alors la période à
   la route, qui calcule avec le code en service. */
function periodeAttendueServeur(k, d) {
  return periodeDeclaree(k) === 'serveur' && !!d && typeof d === 'object' && !chargeSuitPeriode(d);
}

/* La page de la carte porte-t-elle la période ? Un onglet, Mon espace, un
   tableau (son bouton), ou la présentation d'un onglet qui la suit. */
function sousLaPeriode(el) {
  if (!el || typeof el.closest !== 'function') return false;
  const plateau = el.closest('#board');
  if (plateau) return !!periodeDuPlateau(plateau);
  return !!el.closest('#pres-left') && presState.avecPeriode === true;
}

/* La mention d'une carte qui ne suit pas la période, posée DANS son rendu —
   rejouée à chaque redessin (un changement d'apparence réécrit le rendu :
   une mention posée une fois s'y perdait, et le lecteur prenait de nouveau
   le graphique pour celui de la période choisie). Un bouton posé après
   coup (periodeAssurerBarre) la pose aussi sur les cartes déjà là. */
const HORS_PERIODE = new Map();

// Un chiffre seul dont le nom ou la ligne du dessous dit la date, ou la durée : la carte n'a rien à ajouter, son panneau le dit.
function chiffreDate(el) {
  const carte = typeof el.closest === 'function' ? el.closest('.card.scalar, .card.jauge') : null;
  if (!carte || typeof carte.querySelector !== 'function') return false;
  return ['.chiffre-date', '.ck-label', '.ck-plus .subtitle'].some((sel) => {
    const t = (carte.querySelector(sel) || {}).textContent || '';
    return DATE_DITE.test(t) || DUREE_DITE.test(t);
  });
}

// La page montre-t-elle la période sur laquelle elle s'ouvre ? « L'exercice » et « Année en cours » : les mêmes mois.
function periodeHabituelle() {
  const [a, b] = [periodeBornes(), periodeBornes({ preset: periodeCalendrier().defaut })];
  return a.debut === b.debut && a.fin === b.fin;
}

/* Un tableau, un graphique portent leurs dates : sous la période habituelle
   de la page, la mention attend avec leur détail. Un chiffre seul ne les
   porte pas ; et dès que le lecteur choisit une période, elle se lit partout. */
function periodeNoterHors(el) {
  const texte = HORS_PERIODE.get(el);
  if (!texte || !sousLaPeriode(el) || typeof el.insertAdjacentHTML !== 'function') return;
  if (texte !== HORS_PERIODE_PERIME && chiffreDate(el)) return;
  const deja = typeof el.querySelector === 'function' ? el.querySelector('.periode-hors') : null;
  if (deja) (deja.closest('.ck-plus[data-seul]') || deja).remove();
  const carte = carteDe(el);
  const dite = `<div class="periode-hors">${escHtml(texte)}</div>`;
  const discret = carte && texte !== HORS_PERIODE_PERIME && !['scalar', 'jauge'].some((c) => carte.classList.contains(c))
    && periodeHabituelle();
  const plus = discret ? plusOuvrable(el) : null;
  if (plus) plus.insertAdjacentHTML('beforeend', dite);
  else el.insertAdjacentHTML('beforeend', discret ? detailEtSourceHtml(dite).replace('"ck-plus"', '"ck-plus" data-seul') : dite);
}

function periodeNoterLesCartes(board) {
  for (const el of [...HORS_PERIODE.keys()]) {
    if (el.isConnected === false) { HORS_PERIODE.delete(el); continue; }
    if (typeof board.contains !== 'function' || board.contains(el)) periodeNoterHors(el);
  }
}

const HORS_PERIODE_SQL = 'Ce KPI ne suit pas la période choisie : sa requête a la sienne.';
const HORS_PERIODE_MODULE = 'Cette carte ne suit pas la période choisie : elle a la sienne.';
const HORS_PERIODE_PERIME = 'Cette carte ne suit pas encore la période choisie : son chiffre date d’avant la '
  + 'dernière version de son code. Cliquez sur son titre, puis sur « Recalculer ».';
// Des cartes qui ne mesurent rien sur une période : rien à en dire.
const TYPES_SANS_PERIODE = new Set(['fraicheur_cache']);

/* Le rendu d'une carte : un KPI en SQL par les rendus génériques, sur sa
   charge assainie ; un module par l'aiguillage de toujours (renderPar) —
   et, quand sa charge suit la période (`periode: true` ou "serveur"), sur
   la période choisie, rejoué quand elle change (rendreSurPeriode). Une
   carte que le registre dit périodique mais servie avec la charge d'un
   autre code se demande à la route (periodeAttendueServeur). Toute autre
   carte posée sur une page qui a une période le DIT (« ne suit pas la période choisie ») : une
   carte qui en montre une autre ment par omission. Un KPI en SQL qui suit
   la période (`:debut` et `:fin`) la suit comme une carte périodique —
   sa valeur canonique, puis la route de période pour toute autre —, rendu
   toujours par les rendus génériques, sur sa charge assainie
   (rendreChargeSql). `key` est la clé du GRAPHE (`kpi_x` dans le
   panneau, `pres_x` en présentation) ; la période se demande sous la clé du
   KPI, `k.key`. */
function rendreKpi(k, el, d, key, grand = false) {
  periodeDesabonner(el);
  // Une période encore en vol pour le rendu d'avant ne s'écrit plus ici.
  periodeNouveauJeton(el);
  HORS_PERIODE.delete(el);
  if (el.dataset) delete el.dataset.periode;
  const sql = estKpiSql(k);
  // Un KPI en SQL ne suit la période que déclaré tel, et jamais en mensuel.
  const suit = sql ? periodeDeclaree(k) === 'serveur' && d && typeof d === 'object'
      && (d.periode === 'serveur' || periodeAttendueServeur(k, d))
    : d && typeof d === 'object'
      && (d.periode === true || d.periode === 'serveur' || periodeAttendueServeur(k, d));
  if (suit) {
    periodeAssurerBarre(el);
    const dessiner = () => rendreSurPeriode(k, el, d, key, grand);
    periodeAbonner(el, dessiner, true);
    dessiner();
    return;
  }
  let texte = '';
  if (sql) texte = HORS_PERIODE_SQL;
  else if (periodeDeclaree(k) === 'mensuel' && !chargeSuitPeriode(d)) texte = HORS_PERIODE_PERIME;
  else if (!periodeDeclaree(k) && !chargeSuitPeriode(d) && !TYPES_SANS_PERIODE.has(k.type)) texte = HORS_PERIODE_MODULE;
  if (texte) {
    HORS_PERIODE.set(el, texte);
    // Les cartes des onglets quittés s'oublient : une page ouverte toute la
    // journée ne garde pas leurs éléments.
    if (HORS_PERIODE.size > 200) for (const x of [...HORS_PERIODE.keys()]) if (x.isConnected === false) HORS_PERIODE.delete(x);
  }
  if (!sql) {
    if (!texte) { renderPar(k.type, el, d, key, grand); return; }
    // Le rendu retenu est celui-ci (la mention comprise) : renderPar se
    // retient lui-même à chaque appel, il se re-retient donc après lui.
    const dessinerModule = () => {
      renderPar(k.type, el, d, key, grand);
      periodeNoterHors(el);
      retenirRendu(el, dessinerModule);
    };
    dessinerModule();
    return;
  }
  // Un KPI en SQL qui ne porte ni :debut ni :fin ne reçoit pas les bornes :
  // sa requête porte sa fenêtre (kpi_sql_proposer). Sur une page qui porte le
  // bouton, il le DIT — sinon le lecteur le croirait sur la période choisie.
  rendreChargeSql(k, el, d, key, grand);
}

/* La charge d'un KPI en SQL, rendue — TOUJOURS par les rendus génériques,
   sur sa charge assainie (chargeSql), jamais par une carte d'instance. Un
   graphique se retient comme un module : changer d'apparence le redessine
   (redessinerGraphes), sa mention « ne suit pas la période choisie » comprise
   s'il en a une (periodeNoterHors ne pose rien pour une carte qui suit la période). */
function rendreChargeSql(k, el, d, key, grand = false) {
  const c = chargeSql(k.type, d);
  if (k.type === 'scalar') renderScalar(el, c);
  // Une table qui suit la période, sans ligne sur celle-ci : la phrase de
  // la période vide (periodePoser), pas des en-têtes sur rien.
  else if (k.type === 'table' && !c.rows.length && periodeDeclaree(k) === 'serveur') {
    el.innerHTML = '<div class="periode-vide">Rien sur cette période.</div>';
  } else if (k.type === 'table') renderTable(el, c, key);
  else {
    const dessinerSql = () => {
      renderChart(el, c, k.type === 'bar' ? 'bar' : 'line', key, grand);
      periodeNoterHors(el);
    };
    retenirRendu(el, dessinerSql);
    dessinerSql();
    return;
  }
  periodeNoterHors(el);
}

/* Une cellule de TEXTE qui commence comme une formule (= + - @, pleine
   chasse comprise, une tabulation, une fin de ligne) s'exporte précédée
   d'une apostrophe : un tableur l'affiche, il ne l'exécute pas. Un nombre
   reste un nombre, et un nombre signé avec son unité (« -12 % »,
   « +3,5 pts ») se laisse tel quel. */
const NOMBRE_SIGNE = /^[+-](?: ?\d[\d \u00a0\u202f.,]*[\p{L}%€$£]*)?$/u;
function sansFormule(v) {
  return typeof v === 'string' && /^[=+\-@＝＋－＠\t\r\n]/.test(v) && !NOMBRE_SIGNE.test(v) ? `'${v}` : v;
}

/* La valeur d'un KPI que la page n'a pas pu LIRE (`/api/kpi/<clé>` : une
   exception de jget, ou le réseau) : un KPI en SQL refusé se dit en clair
   (refusSql) ; sinon la phrase du serveur — du TEXTE, que l'appelant
   échappe — ; sans elle (un 500 sans corps JSON, le réseau coupé), une
   phrase en clair : jamais « 500 /api/kpi/… » ni « Failed to fetch »,
   comme la route de période (refusDePeriode). */
const KPI_ECHEC = 'Le calcul de ce chiffre a échoué : réessayez dans un instant.';
const CALCUL_LONG = 'Ce calcul est long : il continue sur le serveur. Rechargez la page dans quelques minutes pour voir '
  + 'le nouveau chiffre.';
function echecDeLecture(k, e) {
  const erreur = e && typeof e.erreur === 'string' ? e.erreur : '';
  return (estKpiSql(k) && refusSql(e && e.status, erreur)) || erreur || KPI_ECHEC;
}

/* Un calcul qui a échoué, tel que le cache le range (`error` de la valeur).
   D'un KPI en SQL, une phrase écrite pour son lecteur (`server_core.
   erreur_de_calcul`), habillée par le cache : « ErreurKpiSql: … (définition
   1a2b…) » → la phrase seule. D'un module, le type de l'erreur et où lire son
   message → '' : cela ne sert qu'à qui répare, et se replie.
   `ou` : la phrase se lit sur la carte, dans son panneau (« Recalculer » y est déjà) ou à la projection. */
const calculRate = (ou) => `Ce chiffre n’a pas pu être calculé. ${{ panneau: 'Cliquez sur « Recalculer ».',
  projection: 'Quittez la présentation pour le recalculer.' }[ou] || 'Cliquez sur son titre, puis sur « Recalculer ».'
} Si cela ne suffit pas, prévenez la personne qui maintient l’installation.`;
function phraseDeCalcul(erreur) {
  const m = /^ErreurKpiSql: ([\s\S]+?)(?: \(définition [0-9a-f]+\))?$/.exec(String(erreur));
  return m ? m[1] : '';
}
function calculRateHtml(erreur, ou = 'carte') {
  const dite = phraseDeCalcul(erreur);
  return `<div class="error">${dite ? escHtml(dite) : calculRate(ou) + detailTechnique(erreur)}</div>`;
}

/* Un KPI en SQL refusé à l'ouverture : la page le dit en clair, sans rien
   nommer de plus que ce que le lecteur voit déjà — un 404 ne dit pas
   pourquoi (retiré, devenu privé, repris par un module). `erreur` : ce que
   le serveur a dit (jget) — un 503 « calcul en cours » (un calcul de la
   même clé tourne, et aucune valeur de cette définition n'est connue),
   déjà redemandé une fois (lireKpiSql), n'est pas une base qui ne répond
   pas. Un 403 dit « Le cockpit n'a pas pu confirmer… », sauf celui d'une
   requête qui lit une vue (REFUS_SQL_VUE) : sa lecture ne se prouve sous
   aucun profil, et la phrase du serveur dit la cause et le geste sans
   nommer ni la vue ni ses tables — la page la montre telle quelle, du
   TEXTE que l'appelant échappe. De même pour le 503 d'un KPI dont la table
   calculée attend un accord (REFUS_SQL_TABLE). */
const REFUS_SQL_VUE = 'KPI indisponible : sa requête lit une vue';
const REFUS_SQL_TABLE = 'KPI indisponible : sa table calculée attend';
function refusSql(statut, erreur) {
  if (typeof erreur === 'string' && erreur.startsWith(statut === 403 ? REFUS_SQL_VUE : REFUS_SQL_TABLE)) return erreur;
  if (statut === 403) return 'Le cockpit n’a pas pu confirmer que votre profil a accès aux données de ce chiffre. '
    + 'Demandez l’accès à un superadmin.';
  if (statut === 404) return 'Vous n’avez plus accès à ce KPI.';
  if (calculEnCours({ status: statut, erreur })) {
    return 'Ce chiffre est en cours de calcul : réessayez dans un instant.';
  }
  if (statut === 503) return 'La base ne répond pas : impossible de vérifier que vous avez accès à ce chiffre. '
    + 'Réessayez dans un instant.';
  return '';
}

/* Le 503 « calcul en cours » d'un KPI en SQL : un calcul de la même clé
   tourne sur le serveur, et aucune valeur de cette définition n'est encore
   connue. La page attend `REESSAI_CALCUL_MS` et redemande, UNE fois ; au
   second refus, elle le dit (refusSql). `vivante()` (facultatif) : faux
   quand la page a changé entre-temps — le panneau rouvert sur un autre
   KPI — : rien ne se redemande. */
const REESSAI_CALCUL_MS = 3000;

function calculEnCours(e) {
  return !!e && e.status === 503 && typeof e.erreur === 'string' && e.erreur.startsWith('calcul en cours');
}

async function lireKpiSql(url, vivante) {
  try {
    return await jget(url);
  } catch (e) {
    if (!calculEnCours(e) || (vivante && !vivante())) throw e;
    await new Promise((ok) => { setTimeout(ok, REESSAI_CALCUL_MS); });
    if (vivante && !vivante()) throw e;
    return jget(url);
  }
}

/* La valeur CANONIQUE d'un KPI en SQL qui suit la période (`:debut` et
   `:fin`), en échec : une erreur rangée par le serveur (`{data: null,
   error}` — le calcul de ses bornes canoniques a échoué, un délai dépassé
   sur douze mois par exemple), ou un 503 « calcul en cours » qui persiste
   après le réessai (`e`). Elle ne dit rien des AUTRES périodes : la carte
   reste périodique, sur une charge `{error}` SANS bornes — chaque période,
   la canonique comprise, se demande alors à la route de période, qui
   recalcule ; l'échec ne se lit que pour ses bornes. Un module range cet
   échec dans sa charge (`erreur_periode`) ; un KPI en SQL le reçoit hors
   d'elle (sans quoi la carte montrait l'échec des douze mois sous
   « Dernier mois », et ne demandait aucune période). La charge
   porte la VERSION que le serveur dit de toute réponse de la clé
   (`empreinte`, celle du 503 comprise) : juste après une réécriture par le
   MCP, aucune valeur de la nouvelle requête n'existe encore, et c'est elle
   qui fait oublier les périodes lues sous l'ancienne (periodeSuivreVersion
   — sans quoi la carte servait le chiffre de l'ancienne requête comme à
   jour) ; sans version dite, elles s'oublient
   (periodeVersionInconnue). → `{data: {error, empreinte?}, error,
   computed_at?, enEchec}` (la forme d'une réponse ; la passer de nouveau
   la rend telle quelle), ou null : tout autre échec — un refus (403, 404,
   une preuve impossible), qui vaut pour toute période — reste celui de la
   carte. */
function canonEnEchec(k, res, e) {
  if (!estKpiSql(k) || periodeDeclaree(k) !== 'serveur') return null;
  if (e === undefined && res && res.enEchec === true) return res;
  let error;
  let version;
  let calcul = {};
  if (e !== undefined) {
    if (!calculEnCours(e)) return null;
    error = refusSql(e.status, e.erreur);
    version = e.empreinte;
  } else {
    if (!res || typeof res !== 'object' || !res.error) return null;
    error = String(res.error);
    version = res.empreinte;
    calcul = { computed_at: res.computed_at, duration_ms: res.duration_ms };
  }
  const data = { error };
  if (typeof version === 'string' && version) data.empreinte = version;
  else periodeVersionInconnue(k.key);
  return { data, error, ...calcul, enEchec: true };
}

/* Une valeur de module calculée par un AUTRE code que celui que ce serveur
   exécute (`perime` : le module retouché, une autre version du core — plus
   ancienne ou plus récente, le serveur ne le sait pas) : servie telle quelle.
   Sur la plateforme, le serveur la recalcule à part (`calcul_en_cours`) ; sur
   le poste d'une instance réelle, il ne la recalcule pas de lui-même (la base
   méta est celle du déploiement) : « Recalculer » la met à jour. Un KPI en
   SQL n'a pas de code : `calcul_en_cours` y dit un calcul de la même clé. */
function etatDuCode(k, res) {
  if (!res) return '';
  if (estKpiSql(k)) return res.calcul_en_cours === true ? ' · un calcul est en cours' : '';
  if (res.calcul_en_cours === true) return ' · calculé avec une autre version du code, recalcul en cours';
  if (res.perime === true) return ' · calculé avec une autre version du code : « Recalculer » le met à jour';
  return '';
}

/* Servie PENDANT un calcul de la même clé (`calcul_en_cours`) : la dernière
   valeur de sa définition, avec son âge — la page dit de quand elle date. */
function ageSql(res) {
  if (!res || res.calcul_en_cours !== true) return '';
  return `Un calcul est en cours : valeur du ${dateCompte(texteKpi(res.computed_at), true)}.`;
}

// « Doit faire bouger : … » — ouvre l'onglet du KPI visé et le met en évidence.
function allerAuKpi(cle) {
  const k = kpiParCle(cle);
  if (!k) return;
  // Sans onglet (un KPI en SQL), pas de page où aller : son panneau s'ouvre.
  if (!k.tab) { ouvrirKpi(cle); return; }
  location.hash = k.tab;
  showTab(k.tab, k.subtab);
  setTimeout(() => {
    const card = document.querySelector(`#body-${cle}`)?.closest('.card');
    if (!card) return;
    card.scrollIntoView({ behavior: 'smooth', block: 'center' });
    card.classList.add('flash');
    setTimeout(() => card.classList.remove('flash'), 1600);
  }, 120);
}

/* ═══════════════════════════════════════════════════════════════════════
   LE PANNEAU D'UN CHIFFRE

   Un clic sur un chiffre ouvre, à droite de la page, tout ce qu'on en sait :
   ce qu'il vaut, comment on le calcule, les règles qui en parlent, d'où il
   vient ; le reste se déplie sous « Tout le détail ». La page reste là, un
   ton plus sombre : un clic sur un autre chiffre le remplace, un clic à côté,
   la croix ou Échap le ferme. Sur un téléphone, il prend tout l'écran.

   Une règle ou un formulaire s'ouvre dans le même panneau (`#kpi-vue`), à la
   place du chiffre, qui attend dessous ; « ← » y revient. Un texte commencé
   se garde jusqu'à son envoi (`_textesKpi`).

   Chaque partie est sous garde : ce qui ne se lit pas ne casse pas le reste.
   L'ouverture COMPTE une consultation (agrégée, sans identité) : c'est
   l'ouverture volontaire qui dit l'usage, pas l'affichage en grille.
   ═══════════════════════════════════════════════════════════════════════ */

const traitKpi = (d) => '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
  + `stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${d}</svg>`;
const CROIX_KPI = traitKpi('<path d="m6 6 12 12"/><path d="m18 6-12 12"/>');
const RETOUR_KPI = traitKpi('<path d="M19 12H5"/><path d="m11 18-6-6 6-6"/>');
const CHEVRON_KPI = traitKpi('<path d="m9 6 6 6-6 6"/>');

// Le titre d'une partie du panneau ; `reglage` : ce qui se choisit sur la même ligne.
const titreKpi = (texte, reglage = '') => `<div class="d-lab"><h3>${texte}</h3>${reglage}</div>`;
const togKpi = (id) => `<div class="tog"${id ? ` id="${id}"` : ''}>
    <button type="button" data-vue="graphe" aria-selected="true">Graphe</button>
    <button type="button" data-vue="tableau" aria-selected="false">Tableau</button></div>`;

/* Le panneau ouvert : `cle` et `k`, son chiffre ; `periode`, celle qu'il montre, en mots ; `calc`, le calcul du chiffre
   montré ; `W` et `tables`, les règles qui en parlent et les tables qu'il lit, une fois lues. null : fermé. */
let _panneauKpi = null;
// Les textes commencés dans ses formulaires : fermer le panneau ne les perd pas.
const _textesKpi = new Map();

function construireFenetreKpi() {
  const ov = document.createElement('aside');
  ov.id = 'kpi-overlay';
  ov.className = 'carte-depliee';
  ov.setAttribute('aria-labelledby', 'kpi-titre');
  ov.innerHTML = `
    <header class="pk-tete">
      <h2 id="kpi-titre"></h2>
      <button type="button" class="pk-lien" id="kpi-retour" hidden></button>
      <button type="button" class="x" id="kpi-close" title="Fermer (Échap)" aria-label="Fermer">${CROIX_KPI}</button>
    </header>
    <p class="lecteur-seul" id="kpi-annonce" role="status" aria-live="polite"></p>
    <div class="pk-corps" id="kpi-corps">
      <div class="pk-chiffre">
        <p class="pk-doux" id="kpi-auteur" hidden></p>
        <div class="pk-valeur"><div class="d-num" id="kpi-num"></div>
          <button type="button" class="btn" id="kpi-copier">Copier</button></div>
        <div class="pk-quand"><span id="kpi-variation"></span><span class="pk-doux" id="kpi-periode"></span></div>
        <p class="pk-doux" id="kpi-hors" hidden>La période choisie en haut ne change pas ce chiffre.</p>
      </div>
      <div id="bloc-detail">
        <div class="tog" id="kpi-tog" hidden>
          <button type="button" data-vue="graphe" aria-selected="true">Graphe</button>
          <button type="button" data-vue="tableau" aria-selected="false">Tableau</button>
        </div>
        <div class="d-vue" id="kpi-body"></div>
        <div class="d-vue" id="kpi-jumeau" hidden></div>
        <p class="chart-note" id="kpi-coupe" hidden></p>
      </div>
      <div id="bloc-courbe" hidden></div>
      <section class="d-block" id="kpi-pied" hidden></section>
      <section class="d-block" id="bloc-reference" hidden></section>
      <section class="d-block" id="bloc-regles" hidden></section>
      <div class="pk-suites">
      <section id="bloc-source" hidden></section>
      <details id="kpi-details">
        <summary><span>Tout le détail</span><small id="kpi-details-dit"></small>${CHEVRON_KPI}</summary>
        <div id="bloc-lecture" hidden></div>
        <div id="bloc-hist" hidden></div>
        <div id="bloc-notes" hidden></div>
        <div id="bloc-prov" hidden></div>
        <div id="bloc-place" hidden></div>
        <div class="pk-actions">
          <button type="button" class="btn" id="kpi-csv" hidden>Exporter en CSV</button>
          <button type="button" class="btn btn-retirer" id="kpi-retirer-tableau" hidden>Retirer de ce tableau</button>
          <button type="button" class="btn btn-retirer" id="kpi-retirer" hidden>Retirer ce KPI</button>
          <span class="kpi-retrait-msg" id="kpi-retrait-msg" role="status" hidden></span>
        </div>
        <p class="chart-note" id="kpi-def-cap"></p>
      </details>
      <button type="button" class="pk-suite" id="kpi-onglet" hidden></button>
      </div>
    </div>
    <footer class="pk-pied" id="kpi-actions">
      <button type="button" class="btn" id="kpi-epingler" hidden>Ajouter à Mon espace</button>
      <button type="button" class="btn" id="kpi-faux" hidden>Ce chiffre me paraît faux</button>
      <span class="kpi-epingle-msg" id="kpi-epingle-msg" role="status" hidden></span>
    </footer>
    <div class="pk-corps" id="kpi-vue" hidden></div>
    <footer class="pk-pied" id="kpi-vue-pied" hidden></footer>`;
  document.body.appendChild(ov);
  ov.querySelector('#kpi-close').onclick = () => fermerFenetreKpi();
  document.addEventListener('click', (e) => { if (clicACote(ov, e.target)) fermerFenetreKpi(); });
  // À la capture : au moment où l'on juge, la fenêtre ou le menu qu'Échap va fermer est encore là.
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && ov.style.display === 'flex' && !echapEstPris()) fermerFenetreKpi();
  }, true);
  return ov;
}

// Du texte est-il choisi ? Le clic qui finit une sélection n'ouvre et ne ferme rien.
function texteChoisi() {
  const s = typeof window !== 'undefined' && typeof window.getSelection === 'function' ? window.getSelection() : null;
  return !!s && s.isCollapsed === false && !!String(s).trim();
}

/* Un clic À CÔTÉ du panneau : dans un blanc de la page, pas sur ce qui s'actionne ni sur ce qu'on lit (un tableau, un
   graphique). Un autre chiffre remplace le panneau, il ne le ferme pas. */
const PAS_A_COTE = 'a, button, input, select, textarea, label, summary, table, canvas, svg, .card.scalar, .card.jauge, '
  + '[data-gokpi], '
  + '#info-overlay, #sql-overlay, #rech-overlay, #pres-overlay';
function clicACote(ov, cible) {
  if (ov.style.display !== 'flex' || !cible || typeof cible.closest !== 'function') return false;
  // Ce que le clic vient de remplacer n'est plus dans la page : il n'était pas à côté.
  return cible.isConnected !== false && !ov.contains(cible) && !cible.closest(PAS_A_COTE) && !texteChoisi();
}

// Ce qu'Échap ferme d'abord : une fenêtre, la recherche, un menu, une carte qu'on déplace.
function echapEstPris() {
  const ouverte = (sel) => { const el = $(sel); return !!(el && el.style && el.style.display === 'flex'); };
  return ['#info-overlay', '#sql-overlay', '#rech-overlay', '#pres-overlay'].some(ouverte) || !!_popOuvert
    || !!(_ordreEtat && (_ordreEtat.saisie || _ordreEtat.glisse));
}

/* Le focus du clavier et le panneau. Ouvert, il le prend (sur son titre) ;
   fermé, il le rend à ce qui l'avait, s'il est encore dans la page. */
let _focusAvantKpi = null;

function entrerDansFenetreKpi(ov) {
  const actif = typeof document !== 'undefined' ? document.activeElement : null;
  const dedans = !!(actif && typeof ov.contains === 'function' && ov.contains(actif));
  // Le champ de ⌘K, caché, ne reprendrait pas le focus : ce qui l'avait
  // avant ⌘K, s'il est connu (fermerRecherche l'y a rendu, sinon le voici).
  const rech = $('#rech-overlay');
  const dansRecherche = !!(actif && rech && typeof rech.contains === 'function' && rech.contains(actif));
  const retenu = dansRecherche ? _focusAvantRecherche : actif;
  // D'un chiffre à l'autre sans quitter le panneau, le focus revient toujours à la page.
  if (!dedans) _focusAvantKpi = retenu && retenu !== document.body ? retenu : null;
  try { focaliser(ov.querySelector('#kpi-titre')); } catch (_e) { /* un confort */ }
}

// Fermé, il ne se redessine plus quand la période change. `rendre` faux : la page change, le focus la suit.
function fermerFenetreKpi(rendre = true) {
  const ov = $('#kpi-overlay');
  if (!ov || ov.style.display !== 'flex') return;
  const cle = _panneauKpi ? _panneauKpi.cle : '';
  ov.style.display = 'none';
  _panneauKpi = null;
  for (const id of ['#kpi-body', '#kpi-vue']) periodeDesabonner(ov.querySelector(id));
  marquerCarteOuverte('');
  if (rendre) rendreFocusFenetreKpi(cle);
  else _focusAvantKpi = null;
}

function rendreFocusFenetreKpi(cle) {
  let avant = _focusAvantKpi;
  _focusAvantKpi = null;
  // La page s'est reposée entre-temps : le libellé de la même carte.
  if (avant && avant.isConnected === false) avant = $(`[data-ouvrir="${cle}"]`);
  if (!avant || typeof avant.focus !== 'function') return;
  try { avant.focus({ preventScroll: true }); } catch (_e) { /* un confort */ }
}

// La carte du chiffre ouvert se voit dans la page.
function marquerCarteOuverte(cle) {
  document.querySelectorAll('#board .card').forEach((c) => {
    if (c.classList) c.classList.toggle('ouverte', !!cle && c.getAttribute('data-cle') === cle);
  });
}

// Pose `html` dans une partie du panneau et la montre ; rien à dire, elle se cache. → l'élément, ou null.
function poserPartieKpi(id, html) {
  const el = $(`#${id}`);
  if (!el) return null;
  el.innerHTML = html || '';
  el.hidden = !html;
  return el;
}

/* Une règle ou un formulaire, à la place du chiffre. `pied` : ses boutons.
   Le chiffre reste dessous tel quel : « ← », son nom, y revient. */
function montrerVueKpi(html, pied) {
  const P = _panneauKpi;
  const vue = $('#kpi-vue');
  if (!P || !vue) return null;
  $('#kpi-corps').hidden = true;
  $('#kpi-actions').hidden = true;
  $('#kpi-titre').hidden = true;
  periodeDesabonner(vue);
  vue.innerHTML = html;
  vue.hidden = false;
  vue.scrollTop = 0;
  const bas = poserPartieKpi('kpi-vue-pied', pied);
  const retour = $('#kpi-retour');
  retour.innerHTML = `${RETOUR_KPI}<span>${escHtml(titreOrdre(P.cle))}</span>`;
  retour.hidden = false;
  retour.onclick = () => revenirAuChiffre();
  // Ce qu'on écrit, sinon ce qui vient de se passer, sinon le titre.
  focaliser(vue.querySelector('textarea, input, .pk-fait, .vue-alerte') || vue.querySelector('h2'));
  return { vue, bas };
}

// `vers` : ce qui reprend le focus, à défaut le titre du chiffre.
function revenirAuChiffre(vers) {
  const vue = $('#kpi-vue');
  if (!vue || vue.hidden) return;
  periodeDesabonner(vue);
  poserPartieKpi('kpi-vue', '');
  poserPartieKpi('kpi-vue-pied', '');
  $('#kpi-retour').hidden = true;
  $('#kpi-titre').hidden = false;
  $('#kpi-corps').hidden = false;
  $('#kpi-actions').hidden = false;
  if (_panneauKpi) poserOngletKpi(_panneauKpi);
  // Une règle de la liste repliée : la liste se rouvre dessus.
  const liste = vers && vers.closest('details:not([open])');
  if (liste) liste.open = true;
  if (vers !== false) focaliser(vers || $('#kpi-titre'));
}

// La page du chiffre, au bas du panneau : une ligne qui y mène, sauf quand on y est.
function poserOngletKpi(P) {
  const { cle, k } = P;
  const T = k.tab ? ((META && META.tabs) || []).find((t) => t && t.key === k.tab) : null;
  const surPlace = !!k.tab && currentTab === k.tab && (!k.subtab || !currentSubtab || currentSubtab === k.subtab);
  const nom = T ? String(T.label || '') : '';
  const onglet = $('#kpi-onglet');
  onglet.innerHTML = `<span>${nom ? `Voir dans « ${escHtml(nom)} »` : 'Voir dans son onglet'}</span>${CHEVRON_KPI}`;
  // Sans onglet — un KPI en SQL —, pas de page où l'ouvrir : pas de lien.
  onglet.hidden = !k.tab || surPlace;
  onglet.onclick = () => { fermerFenetreKpi(false); allerAuKpi(cle); };
}

/* Une bascule à deux vues : les vues existent toutes, on n'en montre
   qu'une — on ne reconstruit rien (reconstruire empilerait les écouteurs). */
function brancherTog(tog, montrer) {
  tog.querySelectorAll('button').forEach((b) => {
    b.onclick = () => {
      tog.querySelectorAll('button').forEach((x) =>
        x.setAttribute('aria-selected', x === b ? 'true' : 'false'));
      montrer(b.dataset.vue);
    };
  });
}

function initialesBadge(nom) {
  const n = (nom || '').replace(/[^0-9A-Za-zÀ-ÿ]/g, '');
  return (n.slice(0, 2) || '?').toUpperCase();
}

/* CSV : séparateur « ; » (l'Excel français) et BOM UTF-8, sinon les
   accents arrivent cassés. Le presse-papier a la période ; le CSV aussi.
   Un texte lu en base ne s'y ouvre pas en formule (`sansFormule`), ni ne se
   coupe en deux cellules dans un tableur qui sépare à la virgule. */
function exporterCsv(nom, lignes) {
  const cellule = (v) => {
    const t = v === null || v === undefined ? '' : String(sansFormule(v));
    return /[;,"\t\r\n]/.test(t) ? '"' + t.replace(/"/g, '""') + '"' : t;
  };
  const txt = '\ufeff' + lignes.map((l) => l.map(cellule).join(';')).join('\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([txt], { type: 'text/csv;charset=utf-8' }));
  a.download = nom + '.csv';
  a.click();
  URL.revokeObjectURL(a.href);
}

/* Une réponse tardive n'écrit pas dans le panneau rouvert entre-temps sur
   un autre KPI : sans ce numéro, le chiffre, les notes ou la requête d'un
   KPI s'afficheraient sous le titre du suivant. */
let _seqKpiOuvert = 0;

/* La consultation (`POST /api/kpi/<clé>/vu`) se compte une fois par
   ouverture VOLONTAIRE : c'est elle qui dit l'usage. Le panneau resté
   ouvert se rouvre à chaque changement de période (`rouverte`) — ces
   réouvertures ne comptent pas ; une ouverture sans chiffre (erreur,
   « Rien sur cette période ») compte à sa première réouverture qui en
   montre un. */
let _vuKpiOuvert = false;

/* Ce que le panneau ANNONCE à un lecteur d'écran (`#kpi-annonce`,
   role="status") : pourquoi il ne montre pas de chiffre — un refus, un
   échec, une période sans données —, à l'ouverture comme quand il se
   rouvre sur une autre période (le corps remplacé, lui, ne s'annonce pas).
   La zone est PRÉSENTE avant le message (une zone posée avec son texte ne
   s'annonce pas) et hors du corps (ses graphiques ne s'annoncent pas) ;
   vide (''), rien à dire : un chiffre se montre. Un panneau sans elle
   n'annonce rien. */
function annoncerFenetreKpi(texte, bornes) {
  const zone = $('#kpi-annonce');
  if (!zone) return;
  zone.textContent = texte
    ? [bornes ? `Période : ${periodeLibelle(bornes)}` : '', texte].filter(Boolean).join(' — ') : '';
}

/* La charge que montre le panneau est-elle SANS données ? Un graphique
   sans libellé (« Aucune donnée à tracer. »), une table sans ligne (« Rien
   sur cette période. » pour un KPI en SQL qui suit la période). `vue` : ce
   que le panneau montre (chargeSql pour un KPI en SQL, la période découpée
   pour un module). Une carte d'instance (registerCard) se juge elle-même :
   ce qu'elle dessine ne se lit pas dans sa charge ; un KPI en SQL passe
   toujours par les rendus génériques. */
function chargeSansDonnees(k, vue) {
  if (!k || !vue || typeof vue !== 'object') return false;
  if (!estKpiSql(k) && CARD_RENDERERS[k.type]) return false;
  if (k.type === 'scalar') return false;
  if (k.type === 'table') return Array.isArray(vue.rows) && !vue.rows.length;
  return Array.isArray(vue.labels) && !vue.labels.length;
}

/* Un type qui se dessine lui-même, des onglets, un tableau de plus de cinq colonnes : trop serrés dans la largeur
   d'un chiffre. `vue` : la charge, une fois lue. */
function kpiEnLarge(k, vue) {
  if (k.type === 'scalar' || k.type === 'jauge') return false;
  return k.type === 'onglets' || (CARD_OPTIONS[k.type] || {}).depliee === 'rendu'
    || (!estKpiSql(k) && !!CARD_RENDERERS[k.type])
    || !!(vue && ((Array.isArray(vue.columns) && vue.columns.length > 5)));
}

/* Ouvre le panneau sur un chiffre. `rouverte` : le même, après une autre
   période, un recalcul ou une validation — les règles déjà lues, la règle
   ouverte et les textes commencés y restent. `tableau` : celui d'où il est
   ouvert, quand on peut l'en retirer. */
async function ouvrirKpi(cle, opts) {
  const k = kpiParCle(cle);
  if (!k) return;
  const O = opts || {};
  const sql = estKpiSql(k);
  const seq = ++_seqKpiOuvert;
  const ov = $('#kpi-overlay') || construireFenetreKpi();
  const meme = O.rouverte === true && !!_panneauKpi && _panneauKpi.cle === cle;
  if (!meme) {
    _vuKpiOuvert = false;
    revenirAuChiffre(false);
    _panneauKpi = { cle, tableau: O.tableau || null, W: null, tables: [] };
    if ($('#kpi-details')) $('#kpi-details').open = false;
    if ($('#kpi-corps')) $('#kpi-corps').scrollTop = 0;
  }
  const P = Object.assign(_panneauKpi, { k, calc: null, code: '', periode: '', echec: '', courbe: false, note: '', source: '' });
  poserTitreDecoupe($('#kpi-titre'), sql ? titreSql(k) : k.title);
  if (META.demo === true) $('#kpi-titre').insertAdjacentHTML('beforeend', ' ' + badgeExemple());
  // Les marques, sans l'explication de « suit la période » : « Comment on le calcule »
  // la dit (comprendrePeriodeSql) — pas le titre, lu en entier.
  if (sql) $('#kpi-titre').insertAdjacentHTML('beforeend', ' ' + marquesSql(k, false));
  // Sous le titre d'un KPI en SQL : qui l'a écrit, et s'il est privé.
  const auteur = $('#kpi-auteur');
  if (auteur) {
    auteur.textContent = sql ? [auteurSql(k) ? `Écrit par ${auteurSql(k)}` : '',
      k.portee === 'prive' ? 'privé : vous seul le voyez' : ''].filter(Boolean).join(' · ') : '';
    auteur.hidden = !auteur.textContent;
  }
  const coupe = $('#kpi-coupe');
  if (coupe) { coupe.hidden = true; coupe.textContent = ''; }
  $('#kpi-periode').textContent = '';
  annoncerFenetreKpi('');
  $('#kpi-num').innerHTML = '';
  if ($('#kpi-variation')) $('#kpi-variation').innerHTML = '';
  if ($('#kpi-hors')) $('#kpi-hors').hidden = true;
  /* « Copier » reste inerte tant qu'aucun chiffre n'est montré : un refus,
     une erreur, « Rien sur cette période » ne copient pas le KPI ouvert
     juste avant. Inerte (aria-disabled), pas caché : le focus du clavier
     posé sur lui ne se perd pas quand le panneau se rouvre sur une autre
     période. Un graphique, un tableau n'ont pas UN chiffre à copier. */
  const copier = $('#kpi-copier');
  if (copier) {
    copier.onclick = null;
    copier.setAttribute('aria-disabled', 'true');
    if (!meme) copier.hidden = k.type !== 'scalar';
  }
  // Le panneau rouvert sur un autre KPI : le rendu d'avant ne se rejoue plus,
  // et une période encore en vol pour lui ne s'écrit pas sur le chargement.
  periodeDesabonner($('#kpi-body'));
  periodeNouveauJeton($('#kpi-body'));
  $('#kpi-body').innerHTML = '<div class="loading">calcul…</div>';
  $('#kpi-body').hidden = false;
  $('#kpi-jumeau').hidden = true;
  $('#kpi-jumeau').innerHTML = '';
  $('#kpi-tog').hidden = true;
  $('#bloc-detail').hidden = false;
  ['bloc-courbe', 'bloc-hist', 'bloc-prov', 'kpi-pied'].forEach((id) => poserPartieKpi(id, ''));
  if (!meme) {
    ['bloc-regles', 'bloc-source', 'bloc-lecture', 'bloc-notes', 'bloc-place'].forEach((id) => poserPartieKpi(id, ''));
  }
  if (!meme && $('#kpi-details-dit')) $('#kpi-details-dit').textContent = '';
  $('#kpi-csv').hidden = true;
  $('#kpi-def-cap').textContent = '';
  if (!($('#kpi-vue') && !$('#kpi-vue').hidden)) poserOngletKpi(P);
  // Le retrait se juge à côté du calcul : un KPI dont la requête ne tourne
  // plus se retire quand même.
  poserRetraitSql(sql ? cle : null, k, seq);
  poserReferenceSql(sql ? k : null);
  // Épingler à Mon espace : depuis ⌘K aussi, le panneau porte ce choix.
  poserEpingle(cle);
  poserRetraitTableau(P);
  poserPlace(cle);
  const faux = $('#kpi-faux');
  if (faux) { faux.hidden = !demandesServies(); faux.onclick = () => ouvrirSignalement(); }
  // Les règles et l'explication ne dépendent pas de la valeur : elles se lisent pendant qu'elle se calcule.
  poserCalculKpi(cle, k, seq);
  if (!meme && typeof poserReglesKpi === 'function') poserReglesKpi(cle);
  if (ov.classList) ov.classList.toggle('large', kpiEnLarge(k));
  ov.style.display = 'flex';
  marquerCarteOuverte(cle);
  // Ouvert (pas rouvert par un changement de période) : le focus du
  // clavier entre dans le panneau, et la fermeture le rend où il était.
  if (!meme) entrerDansFenetreKpi(ov);
  /* Le panneau reste ouvert quand la période change : il se rouvre sur la
     nouvelle (seq+1 : la suite d'avant s'arrête sur son numéro, seule la
     DERNIÈRE période choisie s'écrit). Il s'abonne DÈS l'ouverture, avant
     toute attente : un changement pendant que sa charge ou la période
     demandée à la route sont en vol, ou après une sortie « erreur » ou
     « Rien sur cette période », ne se perd plus. Un KPI déclaré périodique
     s'abonne ici ; tout autre, une fois sa charge lue (`suit`). */
  const body = $('#kpi-body');
  const suivrePeriode = () => periodeAbonner(body, () => {
    periodeDesabonner(body);
    if (seq === _seqKpiOuvert && ov.style.display !== 'none') ouvrirKpi(cle, { rouverte: true });
  }, true);
  if (periodeDeclaree(k)) suivrePeriode();
  /* Pas de chiffre à montrer : `html` le dit à sa place, `dit` à un lecteur d'écran. Le reste du panneau se lit
     quand même : ce qu'il valait, d'où il vient, comment le recalculer. */
  const sansChiffre = (html, dit, bornes) => {
    body.innerHTML = html;
    annoncerFenetreKpi(dit, bornes);
    poserSourceKpi();
    chargerMagasin(cle, k, null, null, seq);
  };
  let res;
  try {
    // Un KPI en SQL « en cours de calcul » se redemande une fois (lireKpiSql).
    res = sql ? await lireKpiSql(`/api/kpi/${cle}`, () => seq === _seqKpiOuvert)
      : await jget(`/api/kpi/${cle}`);
  } catch (e) {
    if (seq !== _seqKpiOuvert) return;
    if (e && e.status === 401) { location.reload(); return; }
    // Celui de la valeur canonique d'un KPI en SQL qui suit la période ne
    // dit rien des autres périodes (canonEnEchec) : le panneau la suit.
    res = canonEnEchec(k, null, e);
    if (!res) {
      const echec = echecDeLecture(k, e);
      const html = `<div class="error">${escHtml(echec)}${offreDAcces(e, cle)}</div>`;
      if (e && (e.status === 403 || e.status === 404)) {
        // Refusé, ou disparu : le reste ne se lit pas non plus.
        body.innerHTML = html;
        annoncerFenetreKpi(echec);
      } else sansChiffre(html, echec);
      brancherAcces(body);
      return;
    }
  }
  if (seq !== _seqKpiOuvert) return;
  /* La période : une carte qui la suit se montre sur la période choisie —
     la variante d'une carte périodique (demandée au serveur si elle n'est
     pas précalculée), les mois retenus d'une carte mensuelle. Sa valeur
     canonique (`base`) reste ce que rendreKpi reçoit, pour suivre un
     changement de période ; l'en-tête, le tableau jumeau et « Copier » lisent
     la période montrée. */
  // La valeur canonique d'un KPI en SQL qui suit la période en échec : une
  // charge `{error}` sans bornes — la période choisie, la canonique
  // comprise, se demande à la route ; l'échec ne se lit que pour ses bornes.
  const enEchec = canonEnEchec(k, res);
  const base = enEchec ? enEchec.data : res.data;
  // Une carte périodique servie avec la charge d'un autre code (sans bornes
  // ni variantes) suit quand même : sa période se demande à la route. Un KPI
  // en SQL la suit quand sa requête porte :debut et :fin — jamais en mensuel.
  const attendue = periodeAttendueServeur(k, base);
  const suit = (!sql || periodeDeclaree(k) === 'serveur') && !!base && typeof base === 'object'
    && (base.periode === 'serveur' || (!sql && base.periode === true) || attendue);
  // Une charge qui suit la période s'abonne avant d'attendre la période
  // demandée (déclarée ou non) ; une charge qui ne la suit pas — déclarée
  // mensuelle mais servie sans ses mois — ne se rouvre pas pour rien.
  if (suit) suivrePeriode();
  else periodeDesabonner(body);
  const bornesVues = suit ? periodeBornes() : null;
  let dVue = base;
  if (suit && (base.periode === 'serveur' || attendue)) {
    dVue = await periodeResoudre(cle, base);
    if (seq !== _seqKpiOuvert) return;
    if (dVue === base && base.erreur_periode && !base.error) dVue = { ...base, error: base.erreur_periode };
  }
  // La période montrée, nommée AVANT toute sortie : « Rien sur cette
  // période » ou une erreur se disent pour CETTE période (comme la grille).
  if (bornesVues) {
    P.periode = periodeLibelle(bornesVues);
    $('#kpi-periode').textContent = `Période : ${P.periode}`;
  } else poserHorsPeriode(k, base);
  // La route qui refuse (`refus`) n'est pas un KPI qui dit ne pas savoir.
  if (dVue?.error) {
    sansChiffre(dVue.refus === true ? `<div class="error">${escHtml(dVue.error)}</div>` : sansReponse(dVue.error),
      dVue.refus === true ? dVue.error : `Pas de chiffre à afficher. ${dVue.error}`, bornesVues);
    return;
  }
  if (res.error && !enEchec) {
    sansChiffre(calculRateHtml(res.error, 'panneau'), phraseDeCalcul(res.error) || calculRate('panneau'), bornesVues);
    return;
  }
  if (!dVue || dVue.hidden) {
    const rien = suit ? 'Rien sur cette période.' : 'Ce chiffre ne s’applique pas en ce moment.';
    sansChiffre(`<div class="dim">${escHtml(rien)}</div>`, rien, bornesVues);
    return;
  }
  const d = dVue;
  // Le calcul du chiffre MONTRÉ : une période reçue de la route a le sien
  // (sa date) ; la valeur canonique et une variante, celui de la charge.
  // « D'où ça vient » et la provenance le lisent.
  const calc = (d !== base && PERIODES_CALCULS.get(d)) || res;
  P.calc = calc;
  P.code = calc === res ? etatDuCode(k, res) : '';
  // Ce que le panneau montre : la charge d'un module telle quelle (sur la
  // période choisie), celle d'un KPI en SQL assainie (chargeSql) — son
  // en-tête et son tableau jumeau la lisent aussi.
  const vue = sql ? chargeSql(k.type, d) : periodeDecouper(d);
  if (ov.classList) ov.classList.toggle('large', kpiEnLarge(k, vue));
  // Un KPI en SQL servi pendant un calcul : de quand date sa valeur (texte). La source que la phrase nomme a sa
  // ligne plus bas ; ses propres dates disent la période mieux que la barre.
  const morceaux = String((d && d.subtitle) || '').split(/\s+·\s+/).map((x) => x.trim()).filter(Boolean);
  P.source = morceaux.filter((x) => SOURCE_DITE.test(x)).map((x) => x.replace(SOURCE_DITE, '')).join(' · ');
  const phrase = (sql && ageSql(calc)) || morceaux.filter((x) => !SOURCE_DITE.test(x)).join(' · ');
  $('#kpi-periode').textContent = majuscule([P.periode && !PERIODE_DITE.test(phrase) ? `Période : ${P.periode}` : '',
    phraseDite(phrase)].filter(Boolean).join(' · '));
  // Un chiffre SEUL monte dans l'en-tête : le corps n'aurait que lui à
  // répéter — il s'efface, ses valeurs passées prennent la place. Un type
  // qui se déclare `depliee: 'rendu'` (un compte, une cascade) porte sa
  // valeur canonique sans s'y réduire : il se rend en entier.
  const scalaire = d && d.value !== undefined && !Array.isArray(d.labels)
    && (CARD_OPTIONS[k.type] || {}).depliee !== 'rendu';
  // Une charge MONTRÉE sans données (un graphique sans libellé, une table
  // sans ligne : le raccourci « 3 prochains mois » d'un KPI tiré de faits
  // passés) n'a pas de chiffre, comme « Rien sur cette période » : « Copier »
  // reste inerte, et chargerMagasin ne pose ni bascule ni tableau jumeau.
  const sansDonnees = !scalaire && chargeSansDonnees(k, vue);
  if (scalaire) {
    if ($('#kpi-variation')) $('#kpi-variation').innerHTML = changementHtml(vue);
    const [unite, mots] = uniteDecoupee(vue.unit);
    $('#kpi-num').innerHTML = `<b>${fmtHtml(vue.value)}<span class="unit"> ${texteHtml(unite)}</span></b>${
      mots ? ` <p class="chiffre-unite">${phraseHtml(mots)}</p>` : ''}`;
    $('#bloc-detail').hidden = true;
    // Une tuile montre sa courbe sans légende : le panneau la reprend en grand, avec la note qui la dit.
    const courbe = Array.isArray(vue.serie) && typeof etincelle === 'function'
      ? etincelle(vue.serie, { objectif: vue.objectif, etat: vue.etat, largeur: 464, hauteur: 88 }) : '';
    P.courbe = !!courbe;
    P.note = vue.note ? `<p class="chart-note">${phraseHtml(majuscule(String(vue.note)))}</p>` : '';
    if (courbe || P.note) poserPartieKpi('bloc-courbe', courbe + P.note);
  } else {
    // `kpi_${cle}` et non `cle` : sans préfixe, le graphique du panneau
    // écraserait celui de la carte du même KPI restée à côté. La charge
    // canonique (`base`) : rendreKpi y choisit lui-même la période.
    rendreKpi(k, body, suit ? base : d, `kpi_${cle}`);
    /* Un rendu d'instance qui s'ouvre sur son chiffre (`.chiffre-tete`) : il monte en tête, comme celui d'un
       chiffre seul ; la bascule et le dessin le suivent. */
    const sien = k.type !== 'onglets' && body.querySelector('.chiffre-tete');
    if (sien) Array.from(sien.parentNode.children).filter((x) => ['chiffre-tete', 'chiffre-unite', 'chiffre-sous']
      .some((c) => x.classList.contains(c))).forEach((x) => $('#kpi-num').appendChild(x));
  }
  /* rendreKpi vient d'abonner son propre redessin : le panneau reprend
     l'abonnement — il se ROUVRE sur la nouvelle période, son en-tête,
     son tableau jumeau et « Copier » lisent les bornes qu'il montre (le
     graphique seul ne les suivrait pas). */
  if (suit) suivrePeriode();
  // Sans données : la phrase que le rendu pose, annoncée.
  if (sansDonnees) {
    annoncerFenetreKpi(body.querySelector('.periode-vide, .rendu-vide')?.textContent.trim()
      || 'Aucune donnée à montrer.', bornesVues);
  }
  // Coupée, la charge MONTRÉE le dit : le panneau aussi — la coupure de la
  // valeur canonique ne vaut pas pour une période de la route.
  if (sql && coupe && ((d === base && res.truncated === true) || (d && d.truncated === true))) {
    coupe.textContent = `${(d?.rows || d?.labels || []).length} premières lignes : la requête en `
      + 'rend davantage, le détail s’arrête là.';
    coupe.hidden = false;
  }
  // Ce que « Copier » emporte est ce que le PANNEAU montre : son chiffre —
  // en tête, ou dans son rendu pour un type rendu en entier —, sa période et
  // la date de son calcul, jamais ceux de la carte de la grille.
  const texteDuRendu = (sel) => [body, $('#kpi-num')].map((x) => (typeof x.querySelector === 'function' ? x.querySelector(sel) : null))
    .find(Boolean)?.textContent.trim() || '';
  const chiffre = scalaire ? fmt(d.value) + (d.unit ? ' ' + d.unit : '')
    : [texteDuRendu('.big'), texteDuRendu('.big') && texteDuRendu('.chiffre-unite')].filter(Boolean).join(' ');
  if (copier) copier.hidden = !chiffre;
  if (copier && chiffre && !sansDonnees) {
    copier.onclick = () => copierChiffre(cle, copier, {
      val: chiffre,
      sous: (d && d.subtitle) || (scalaire ? '' : texteDuRendu('.subtitle')),
      periode: bornesVues,
      meta: ligneDeCalcul(calc) + P.code,
    });
    copier.removeAttribute('aria-disabled');
  }
  poserSourceKpi();
  if (!_vuKpiOuvert) {
    _vuKpiOuvert = true;
    try { fetch(`/api/kpi/${cle}/vu`, { method: 'POST' }); } catch (_e) { /* agrégat */ }
  }
  chargerMagasin(cle, k, vue, calc, seq);
}

/* Sur une page qui a une période, un chiffre qui ne la suit pas le dit. */
function poserHorsPeriode(k, d) {
  const p = $('#kpi-hors');
  if (!p) return;
  p.hidden = !periodeDuPlateau() || TYPES_SANS_PERIODE.has(k.type);
  p.textContent = !estKpiSql(k) && periodeDeclaree(k) === 'mensuel' && !chargeSuitPeriode(d)
    ? 'Ce chiffre ne suit pas encore la période choisie en haut. Cliquez sur « Recalculer ».'
    : 'La période choisie en haut ne change pas ce chiffre.';
}

/* Un long texte se lit par ses premières phrases, et le reste se déplie :
   quinze lignes repousseraient les règles hors de l'écran. Rien ne se coupe
   dans une phrase ni dans un passage en gras, ni pour cacher une ligne. */
const DEBUT_DU_TEXTE = 280;
const TEXTE_COURT = 400;
const FIN_DE_PHRASE = /(?<=[.!?…](?:\s?[»)])?)\s+(?=[\p{Lu}«(<*`])/u;
const passageOuvert = (t) => /<(strong|em|b|i)>(?![^]*<\/\1>)/.test(t) || (t.match(/\*\*|`/g) || []).length % 2 === 1;
function couperTexte(texte) {
  if (texte.length <= TEXTE_COURT) return [texte, ''];
  const phrases = texte.split(FIN_DE_PHRASE);
  let debut = phrases.shift();
  while (phrases.length && (debut.length + phrases[0].length < DEBUT_DU_TEXTE || passageOuvert(debut))) {
    debut += ` ${phrases.shift()}`;
  }
  const suite = phrases.join(' ');
  return suite.length < TEXTE_COURT - DEBUT_DU_TEXTE ? [texte, ''] : [debut, suite];
}

/* « Comment on le calcule » : l'explication rédigée du module s'il en a une
   (`/api/explication/<clé>`), puis sa description. D'un KPI en SQL, sa
   description, ce qu'il vaut et la période qu'il montre. Une explication qui
   ne se lit pas le dit : elle existe, « Personne ne l'a encore écrit »
   mentirait. */
async function poserCalculKpi(cle, k, seq) {
  const P = _panneauKpi;
  const sql = estKpiSql(k);
  const description = [texteKpi(k.description), sql ? phraseHtml : texteEnrichi];
  const doux = sql ? [etatSql(k).dit, periodeDeclaree(k) === 'serveur' ? comprendrePeriodeSql(periodeBornes()) : '']
    .filter(Boolean).join(' ') : '';
  const poser = (exp) => {
    const E = exp && typeof exp === 'object' ? exp : {};
    const dits = [[texteKpi(E.theorie), phraseHtml], description].filter(([t]) => t.trim());
    const paragraphe = ([t, dire]) => `<p>${dire(t)}</p>`;
    const rien = E.echec ? '' : E.attente ? '<p class="loading">chargement…</p>'
      : '<p class="pk-doux">Personne ne l’a encore écrit. Le code du calcul est dans « Tout le détail ».</p>';
    const enTout = dits.reduce((n, [t]) => n + t.length, 0);
    const [debut, suite] = enTout > TEXTE_COURT ? couperTexte(dits[0][0]) : ['', ''];
    const plies = debut ? [[suite, dits[0][1]], ...dits.slice(1)].filter(([t]) => t) : [];
    poserPartieKpi('kpi-pied', titreKpi('Comment on le calcule')
      + (plies.length ? `${paragraphe([debut, dits[0][1]])}<details class="pk-autres"><summary>Lire la suite</summary>${
        plies.map(paragraphe).join('')}</details>` : dits.map(paragraphe).join('') || rien)
      + (E.echec ? `<p class="pk-doux">L’explication n’a pas pu être lue. ${escHtml(E.echec)}</p>` : '')
      + (doux ? `<p class="pk-doux">${escHtml(doux)}</p>` : ''));
    poserPartieKpi('bloc-lecture', texteKpi(E.interpretation) ? titreKpi('Ce que disent les chiffres')
      + `<p>${phraseHtml(E.interpretation)}</p>${E.date ? `<p class="chart-note">Écrit le ${escHtml(dateCompte(E.date))}.</p>`
        : ''}` : '');
  };
  poser({ attente: k.explique === true });
  if (!k.explique) return;
  if (!P.explication) {
    P.explication = jget(`/api/explication/${cle}`).catch((e) => {
      // Un échec se redemande à la prochaine lecture ; un 404 : il n'y en a pas.
      P.explication = null;
      return e && e.status === 404 ? null : { echec: e && e.erreur ? phraseCapitale(e.erreur) : SERVEUR_MUET };
    });
  }
  const exp = await P.explication;
  if (seq === _seqKpiOuvert) poser(exp);
}

/* « D'où ça vient » : les tables que lit le chiffre, par le nom que
   l'entreprise leur a donné dans « Données » — à défaut, la source que nomme
   sa phrase —, et la date de son calcul. Une table sans nom ne se cite pas
   ici : son nom technique est dans « Code du calcul ». */
const SOURCE_DITE = /^sources?\s*:\s*/i;
const PERIODE_DITE = new RegExp(`(?:\\d|(?:^|[^\\p{L}])(?:${MOIS_COURTS.map((m) => m.replace('.', '\\.')).join('|')}))\\s*→`, 'u');
function poserSourceKpi() {
  const P = _panneauKpi;
  if (!P) return;
  const noms = [...new Set(P.tables.map((t) => texteKpi(t.nom)).filter(Boolean))];
  const quand = P.calc && P.calc.computed_at ? quandDit(texteKpi(P.calc.computed_at)) : '';
  const code = P.code ? `${majuscule(P.code.replace(/^ · /, ''))}.` : '';
  const ligne = (nom, html) => `<div><dt>${nom}</dt> <dd>${html}</dd></div>`;
  const bloc = poserPartieKpi('bloc-source', `<h3 class="lecteur-seul">D’où ça vient</h3><dl class="pk-fiches">${
    noms.length || P.source ? ligne(noms.length > 1 ? 'Sources' : 'Source',
      `<span>${escHtml(espacesLiees(majuscule(noms.join(', ') || texteKpi(P.source))))}</span>`) : ''}${
    ligne(quand ? 'Calculé' : 'Calcul', `${quand ? `<span>${escHtml(quand)}</span>` : ''}
      <button type="button" class="pk-lien" data-kpi="recalculer">Recalculer</button>${
  code ? `<small>${escHtml(code)}</small>` : ''}`)}</dl>
    <p class="form-msg" role="status" aria-live="polite">${escHtml(P.echec)}</p>`);
  const b = bloc && bloc.querySelector('[data-kpi="recalculer"]');
  if (b) b.onclick = () => recalculerKpi(b);
}

/* « Recalculer » : la carte de la page, quand elle y est (elle se met à jour
   avec lui), sinon le chiffre seul. Le panneau se rouvre ensuite sur la
   nouvelle valeur ; un échec se dit dessous, et l'ancienne reste. */
async function recalculerKpi(b) {
  const P = _panneauKpi;
  if (!P || b.disabled) return;
  const { cle, k } = P;
  b.disabled = true;
  b.textContent = 'Calcul en cours…';
  let echec = '';
  if ($(`#body-${cle}`)) echec = await loadKpi(k, true);
  else {
    periodeOublier(cle);
    try {
      await (estKpiSql(k) ? lireKpiSql(`/api/kpi/${cle}?refresh=1`) : jget(`/api/kpi/${cle}?refresh=1`));
    } catch (e) {
      if (e && e.status === 401) { location.reload(); return; }
      echec = echecDuRecalcul(k, e);
    }
  }
  if (_panneauKpi !== P) return;
  await ouvrirKpi(cle, { rouverte: true });
  if (_panneauKpi !== P) return;
  P.echec = echec || '';
  if (P.echec) poserSourceKpi();
  rendreLeFocus($('#bloc-source [data-kpi="recalculer"]'));
}

// La valeur d'un chiffre seul, en texte, sur la période choisie ; '' : pas de valeur à dire.
async function valeurCourte(cle) {
  const k = kpiParCle(cle);
  if (!k) return '';
  try {
    const res = await (estKpiSql(k) ? lireKpiSql(`/api/kpi/${cle}`) : jget(`/api/kpi/${cle}`));
    const base = res && !res.error ? res.data : null;
    if (!base || typeof base !== 'object') return '';
    const d = base.periode === 'serveur' || periodeAttendueServeur(k, base) ? await periodeResoudre(cle, base)
      : periodeDecouper(base);
    if (!d || d.error || d.hidden || d.value === undefined || d.value === null) return '';
    return `${fmt(d.value)}${texteKpi(d.unit) ? ` ${texteKpi(d.unit)}` : ''}`;
  } catch (_e) { return ''; }
}

// La passerelle n'a pas attendu la fin (504, 524) : le calcul, lui, continue sur le serveur.
function echecDuRecalcul(k, e) {
  return e && typeof e.erreur !== 'string' && (e.status === 504 || e.status === 524) ? CALCUL_LONG : echecDeLecture(k, e);
}

/* « Ce chiffre me paraît faux » : ce qui ne va pas, avec les mots de la
   personne. Le chiffre et la période qu'elle a sous les yeux partent avec. */
function ouvrirSignalement() {
  const P = _panneauKpi;
  if (!P) return;
  const garde = `faux:${P.cle}`;
  const V = montrerVueKpi(`<form id="kpi-form" class="pk-form" autocomplete="off">
      <h2>Ce chiffre me paraît faux</h2>
      <label>Que se passe-t-il ?<textarea name="texte" rows="6" maxlength="4000">${
  escHtml(_textesKpi.get(garde) || '')}</textarea></label>
      <p class="pk-doux">Votre demande part à la personne qui peut vous répondre.</p>
      <p class="form-msg" role="status" aria-live="polite"></p></form>`,
  `<button type="submit" form="kpi-form" class="btn solid">Envoyer</button>
      <button type="button" class="btn" data-kpi="annuler">Annuler</button>`);
  const form = V.vue.querySelector('form');
  const champ = form.querySelector('textarea');
  const envoyer = V.bas.querySelector('[type="submit"]');
  const msg = form.querySelector('.form-msg');
  champ.oninput = () => _textesKpi.set(garde, champ.value);
  V.bas.querySelector('[data-kpi="annuler"]').onclick = () => { _textesKpi.delete(garde); revenirAuChiffre($('#kpi-faux')); };
  form.onsubmit = async (ev) => {
    if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
    const texte = texteDuChamp(form, 'texte').trim();
    if (!texte) { direMessage(msg, 'Écrivez ce qui ne va pas.'); focaliser(champ); return; }
    envoyer.disabled = true;
    direMessage(msg, '');
    const d = await deposerDemande({ sujet: P.cle, periode: P.periode }, texte);
    envoyer.disabled = false;
    if (d === null) return;
    if (typeof d === 'string') { direMessage(msg, d); rendreLeFocus(envoyer); return; }
    _textesKpi.delete(garde);
    // Le panneau a pu être fermé, ou rouvert sur un autre chiffre, pendant l'envoi.
    if (_panneauKpi === P && form.parentNode) {
      montrerVueKpi(htmlDemandePartie(d), '');
      brancherDemandePartie($('#kpi-vue'));
    }
  };
}

// La demande est partie : ce qui se passe ensuite, et où la suivre. Qui y répond lui-même la retrouve dans « Demandes ».
function htmlDemandePartie(d) {
  return `<div class="pk-fait" role="status">${typeof iconeVue === 'function' ? iconeVue('coche') : ''}<div>${
    d.etat === 'acceptee' ? 'C’est noté. La demande vous attend dans « Demandes ».'
      : `Demande envoyée. ${escHtml(d.aQui ? `${d.aQui} va vous répondre. ` : '')}Vous suivez la réponse dans « Demandes ».`}
      <button type="button" class="pk-lien" data-demande="${d.id}">Voir ma demande</button></div></div>`;
}

function brancherDemandePartie(racine) {
  racine.querySelectorAll('[data-demande]').forEach((b) => {
    b.onclick = () => { fermerFenetreKpi(false); ouvrirDemande(b.getAttribute('data-demande')); };
  });
}

/* Le reste, dans « Tout le détail » : les valeurs passées, les notes de
   l'équipe, le code, l'export. `data` : la charge montrée ; null, il n'y en a
   pas. `seq` : le numéro du panneau (ouvrirKpi) — une partie qui arrive
   après qu'il s'est rouvert sur un autre KPI ne s'écrit pas. */
async function chargerMagasin(cle, k, data, calc, seq) {
  const perimee = () => seq !== undefined && seq !== _seqKpiOuvert;
  // ── Graphe | Tableau : le tableau jumeau de tout graphe ──
  // Un graphe sans libellé (« Aucune donnée à tracer ») n'en a pas : ni
  // bascule au-dessus d'un tableau vide, ni CSV réduit à son en-tête.
  let lignesCsv = null;
  if (data && Array.isArray(data.labels) && data.labels.length > 0 && Array.isArray(data.series)) {
    const tetes = ['', ...data.series.map((sr) => sr.name || '')];
    const lignes = data.labels.map((l, i) => [String(l),
      ...data.series.map((sr) => (sr.values ? sr.values[i] : (sr.data || [])[i]))]);
    lignesCsv = [tetes, ...lignes];
    $('#kpi-jumeau').innerHTML = `<div class="table-scroll"><table class="tbl">
      <thead><tr>${tetes.map((t) => `<th>${escHtml(t)}</th>`).join('')}</tr></thead>
      <tbody>${lignes.map((lg) => `<tr><td>${escHtml(lg[0])}</td>${lg.slice(1)
    .map((v) => `<td class="n">${fmtHtml(v)}</td>`).join('')}</tr>`).join('')}</tbody>
      </table></div>`;
    const tog = $('#kpi-tog');
    tog.hidden = false;
    brancherTog(tog, (vue) => {
      $('#kpi-body').hidden = vue !== 'graphe';
      $('#kpi-jumeau').hidden = vue !== 'tableau';
    });
  } else if (data && Array.isArray(data.columns) && Array.isArray(data.rows) && data.rows.length) {
    // Un tableau s'exporte en entier, toutes ses pages, une ligne de groupe par son nom.
    lignesCsv = [data.columns.map(texteLu), ...data.rows.map((r) => (Array.isArray(r)
      ? r.map((v) => (typeof v === 'number' ? v : texteLu(v))) : [texteLu(r && r.groupe)]))];
  }

  // ── Les valeurs passées : l'historique des changements ──
  try {
    const r = await fetch(`/api/kpi/${cle}/historique`);
    if (r.ok) {
      const tout = (await r.json()).historique || [];   // du plus récent au plus ancien
      if (perimee()) return;
      // Un KPI en SQL : les lignes de SA définition courante seules — le
      // serveur n'en sert pas d'autre, et le front ne relie jamais deux
      // définitions (une clé qui a changé de requête n'a pas d'« écart »
      // entre l'ancienne et la nouvelle).
      const h = estKpiSql(k) && tout.length
        ? tout.filter((x) => x && x.definition === tout[0].definition) : tout;
      if (h.length) {
        // La VERSION de la définition se compte depuis la plus ancienne
        // ligne : à chaque changement d'empreinte, v s'incrémente.
        let v = 1;
        for (let i = h.length - 1; i >= 0; i--) {
          const plusVieille = h[i + 1];
          h[i].defChange = !!(plusVieille && plusVieille.definition !== h[i].definition);
          if (h[i].defChange) v += 1;
          h[i].version = v;
        }
        const numeriques = h.filter((x) => typeof x.valeur === 'number');
        const lignes = h.map((x, i) => {
          const plusVieille = h[i + 1];
          const quoi = typeof x.valeur === 'number'
            ? `${fmt(x.valeur)}${x.unite ? ' ' + escHtml(x.unite) : ''}`
            : escHtml(resumeHistorique(x.resume) || '—');
          let ecart = '—';
          if (typeof x.valeur === 'number' && plusVieille
              && typeof plusVieille.valeur === 'number' && plusVieille.valeur !== 0) {
            const pc = 100 * (x.valeur - plusVieille.valeur) / Math.abs(plusVieille.valeur);
            ecart = `${pc > 0 ? '+' : ''}${pc.toLocaleString('fr-FR',
              { maximumFractionDigits: 2 })} %`;
          }
          return `<tr${x.defChange ? ' class="def-change"' : ''}>
            <td class="n">${escHtml(dateCompte(x.vu_le, true))}</td>
            <td class="n">${quoi}</td><td class="n">${ecart}</td>
            <td class="n">v${x.version}${x.defChange ? ' ←' : ''}</td></tr>`;
        }).join('');
        // Le calcul a changé, et le chiffre avec lui. Un tableau n'a pas de valeur : son résumé en tient lieu.
        const dit = (x) => (typeof x.valeur === 'number' ? x.valeur : x.resume);
        const datesDef = h.filter((x, i) => x.defChange && dit(x) !== dit(h[i + 1])).map((x) => escHtml(dateCompte(x.vu_le)));
        const sauts = datesDef.length ? ` Le calcul a changé le ${datesDef.join(', le ')} : le saut à ${
          datesDef.length > 1 ? 'ces dates' : 'cette date'} vient de là.` : '';
        const grapheable = numeriques.length >= 3 && new Set(numeriques.map((x) => x.valeur)).size > 1;
        // Un chiffre seul, que la période ne change pas : sa courbe se voit d'emblée, le tableau reste dans le détail.
        const enTete = grapheable && !!$('#bloc-courbe') && !!data && $('#bloc-detail').hidden === true
          && !(_panneauKpi && (_panneauKpi.periode || _panneauKpi.courbe));
        const bloc = $('#bloc-hist');
        bloc.innerHTML = `${titreKpi('Valeurs passées', grapheable && !enTete ? togKpi('hist-tog') : '')}
          <div class="d-vue" id="hist-graphe"${grapheable && !enTete ? '' : ' hidden'}></div>
          <div class="d-vue table-scroll" id="hist-table"${grapheable && !enTete ? ' hidden' : ''}>
          <table class="tbl"><thead><tr><th>Calculé le</th><th>Valeur</th>
          <th>Écart</th><th>Calcul</th></tr></thead>
          <tbody>${lignes}</tbody></table></div>
          <p class="chart-note">Seuls les changements sont notés.${h.some((x) => x.defChange) ? ' Une ligne marquée « ← » : '
            + 'c’est le calcul qui a changé, pas l’activité.' : ''}${enTete ? '' : sauts}${k && k.periode === 'serveur'
  ? ' La liste suit le chiffre du dernier mois complet, sauf mention contraire. Elle ne dépend pas de la période choisie.' : ''}</p>`;
        bloc.hidden = false;
        if (grapheable) {
          const serieHist = h.slice().reverse();
          let hoteHist = $('#hist-graphe');
          if (enTete) {
            poserPartieKpi('bloc-courbe', `<div class="d-vue" id="courbe-graphe"></div>
              <p class="chart-note">Ses valeurs depuis le ${escHtml(dateCompte(serieHist[0].vu_le))}.${sauts}</p>${
  (_panneauKpi && _panneauKpi.note) || ''}`);
            hoteHist = $('#courbe-graphe');
          }
          const chargeHist = {
            labels: serieHist.map((x) => dateCompte(x.vu_le)),
            series: [{ name: 'valeur affichée',
              values: serieHist.map((x) => (typeof x.valeur === 'number' ? x.valeur : null)) }],
          };
          // Retenu : changer d'apparence le redessine aussi (redessinerGraphes).
          const dessinerHist = () => renderChart(hoteHist, chargeHist, 'line', `hist_${cle}`);
          retenirRendu(hoteHist, dessinerHist);
          dessinerHist();
          if (!enTete) {
            brancherTog($('#hist-tog'), (vue) => {
              $('#hist-graphe').hidden = vue !== 'graphe';
              $('#hist-table').hidden = vue !== 'tableau';
            });
          }
        }
        // La version courante, en pied : « définition v3 · depuis le … » —
        // pour un KPI en SQL, la seule que la page connaît : la courante.
        const depuis = (h.find((x) => x.defChange) || h[h.length - 1] || {});
        $('#kpi-def-cap').textContent = estKpiSql(k)
          ? `Même calcul depuis le ${dateCompte(depuis.vu_le)}.`
          : `Calcul v${h[0].version}, depuis le ${dateCompte(depuis.vu_le)}.`;
        if (!lignesCsv) {
          lignesCsv = [['Calculé le', 'Valeur', 'Écart', 'Calcul'],
            ...h.map((x) => [(x.vu_le || '').slice(0, 16),
              typeof x.valeur === 'number' ? x.valeur : resumeHistorique(x.resume),
              '', `v${x.version}`])];
        }
      }
    }
  } catch (_e) { /* le magasin est un confort */ }
  if (perimee()) return;

  if (lignesCsv) {
    const b = $('#kpi-csv');
    b.hidden = false;
    b.onclick = () => exporterCsv(cle, lignesCsv);
  }

  // ── Les notes signées de l'équipe ──
  try {
    const r = await fetch(`/api/kpi/${cle}/notes`);
    if (r.ok) {
      const notes = (await r.json()).notes || [];
      if (perimee()) return;
      const bloc = $('#bloc-notes');
      bloc.hidden = false;
      rendreNotes(bloc, cle, notes);
    }
  } catch (_e) { /* idem */ }
  if (perimee()) return;

  // ── Le code du calcul ──
  const prov = $('#bloc-prov');
  if (estKpiSql(k)) { await provenanceSql(prov, cle, k, calc, perimee); return; }
  prov.innerHTML = `${titreKpi('Code du calcul')}
    <dl class="meta-kv"><dt>Nom technique</dt><dd>${escHtml(cle)}</dd>${calc && calc.computed_at ? `
      <dt>Calculé le</dt><dd>${escHtml(dateCompte(calc.computed_at, true))}</dd>` : ''}</dl>
    <details class="prov"><summary>Voir le code</summary>
      <div class="in"><div class="loading">chargement…</div></div></details>
    <p class="chart-note">C’est la définition exacte du chiffre : ce qu’il compte, et ce qu’il écarte. Elle s’affiche
    selon vos droits.</p>`;
  prov.hidden = false;
  const det = prov.querySelector('details');
  det.addEventListener('toggle', async () => {
    if (!det.open || det.dataset.ok) return;
    det.dataset.ok = '1';  // posé AVANT l'attente : deux toggles rapprochés ne doublent pas les lignes
    try {
      const r = await fetch(`/api/kpi/${cle}/source`);
      if (!r.ok) throw new Error(r.status);
      const src = await r.json();
      const tables = _panneauKpi && _panneauKpi.cle === cle ? _panneauKpi.tables.map((t) => texteKpi(t.table)).filter(Boolean) : [];
      prov.querySelector('.meta-kv').insertAdjacentHTML('beforeend',
        `<dt>Module</dt><dd>${escHtml(src.module || '—')}</dd>
         <dt>Version du code</dt><dd>${escHtml(src.empreinte || '—')}</dd>${tables.length ? `
         <dt>Tables lues</dt><dd>${escHtml(tables.join(', '))}</dd>` : ''}`);
      det.querySelector('.in').innerHTML = `<pre>${escHtml(src.source)}</pre>`;
    } catch (_e) {
      det.dataset.ok = '';
      det.querySelector('.in').textContent = 'Le code n’a pas pu être lu.';
    }
  }, { once: false });
}

/* La provenance d'un KPI en SQL : sa requête — c'est toute sa définition —,
   montrée d'emblée, en texte brut échappé (`/source` la rend telle qu'elle
   est rangée). La page dit ce qui la garde : le profil de son auteur pour
   la calculer, celui du lecteur pour la servir. */
const PROVENANCE_SQL = 'Cette requête est la définition du chiffre. Elle tourne telle quelle, avec les droits '
  + 'de son auteur. Vous la voyez parce que vous avez accès aux mêmes tables.';

/* La période d'un KPI en SQL qui la suit, dite dans sa provenance — le
   raccourci par défaut NOMMÉ par ses bornes (celles de sa valeur
   canonique : la carte d'une page sans période, l'essai). */
const PROVENANCE_PERIODE_SQL = 'suit la période choisie. « :debut » est son premier jour, inclus. « :fin » est '
  + 'le premier jour du mois qui la suit, exclu, même s’il est à venir : la requête compte donc aussi les jours '
  + 'du mois en cours, et ceux qui sont à venir, sauf si elle les écarte. Un KPI écrit dans le code, lui, ne compte que les mois complets '
  + 'et les jours terminés';
function provenancePeriodeSql() {
  const defaut = periodeLibelle(periodeBornes({ preset: periodeCalendrier().defaut }));
  return `${PROVENANCE_PERIODE_SQL} ; sans période choisie, la période par défaut${defaut ? ` : ${defaut}` : ''}.`;
}

async function provenanceSql(prov, cle, k, calc, perimee) {
  const auteur = auteurSql(k);
  const C = calc && typeof calc === 'object' ? calc : {};
  const poser = (empreinte, corps) => {
    prov.innerHTML = `${titreKpi('Code du calcul')}
      <dl class="meta-kv"><dt>Nom technique</dt><dd>${escHtml(cle)}</dd>
        <dt>Auteur</dt><dd>${escHtml(auteur || '—')}</dd>
        <dt>Portée</dt><dd>${k.portee === 'prive' ? 'privé : seul son auteur le voit'
    : 'partagé : visible de ceux qui ont accès aux mêmes tables'}</dd>${periodeDeclaree(k) === 'serveur' ? `
        <dt>Période</dt><dd>${escHtml(provenancePeriodeSql())}</dd>` : ''}${C.computed_at ? `
        <dt>Calculé le</dt><dd>${escHtml(dateCompte(C.computed_at, true))}</dd>` : ''}${empreinte ? `
        <dt>Version du code</dt><dd>${escHtml(empreinte)}</dd>` : ''}</dl>
      <div class="prov prov-sql"><div class="in">${corps}</div></div>
      <p class="chart-note">${escHtml(PROVENANCE_SQL)}</p>`;
  };
  poser('', '<div class="loading">chargement de la requête…</div>');
  prov.hidden = false;
  let src = null;
  try {
    const r = await fetch(`/api/kpi/${cle}/source`);
    if (r.ok) src = await r.json();
  } catch (_e) { /* dite ci-dessous */ }
  if (perimee && perimee()) return;
  const S = src && typeof src === 'object' ? src : {};
  const requete = typeof S.requete === 'string' ? S.requete : (typeof S.source === 'string' ? S.source : null);
  poser(typeof S.empreinte === 'string' ? S.empreinte : '', requete !== null
    ? `<pre>${escHtml(requete)}</pre>` : '<p class="dim">requête indisponible</p>');
}

/* Le bloc « Validation » d'un KPI en SQL. Tout lecteur y voit ce que sa
   validation a comparé ; le responsable de la BI (`META.tient_la_bi`) y valide
   le chiffre, ou retire sa validation. Le serveur juge : s'il refuse, sa
   phrase s'affiche telle quelle, avec les deux chiffres. */
function phraseValidation(v, tient) {
  if (v.etat === 'derive') {
    return `Il ne tombe plus juste depuis le ${dateCompte(v.depuis)}. Demandez à votre IA pourquoi.${
      tient ? ' Si le chiffre connu a été corrigé depuis, donnez le nouveau.' : ''}`;
  }
  if (v.etat === 'erreur') {
    return `Il ne se calcule plus sur ces mois depuis le ${dateCompte(v.depuis)}. Demandez à votre IA pourquoi.`;
  }
  if (v.etat === 'perime') {
    return 'Sa dernière vérification est trop ancienne : elle ne confirme plus rien. Prévenez la '
      + 'personne qui maintient l’installation.';
  }
  return v.etat === 'change' ? `Plus validé : ${texteKpi(v.raison)}.` : '';
}

// Pourquoi ce KPI ne peut pas se valider, ou '' : ce que la page en sait (`references_core.validable`).
function nonValidable(k) {
  if (k.portee === 'prive') return 'Ce KPI est privé : il se validera une fois partagé.';
  if (k.type === 'table') return 'Une table ne se valide pas : il faut un chiffre, une courbe ou des barres.';
  if (periodeDeclaree(k) === 'serveur') return '';
  return 'Ce KPI ne suit pas la période : son chiffre change chaque jour. Demandez à votre IA de lui faire suivre la '
    + 'période, puis validez-le.';
}

// Écrit comme dans un refus (`references_core.dit`) : au centime, et un taux avec trois chiffres.
const chiffreConnu = (n) => n.toLocaleString('fr-FR', n && Math.abs(n) < 1 ? { maximumSignificantDigits: 3 }
  : { maximumFractionDigits: 2 });

function htmlReferenceSql(k) {
  const v = validationSql(k);
  const tient = !!META && META.tient_la_bi === true;
  if (!v && !tient) return '';
  const lignes = [];
  if (v) {
    const unite = texteKpi(v.unite);
    const chiffre = (n) => (typeof n === 'number' ? chiffreConnu(n) + (unite ? ` ${unite}` : '') : 'rien');
    if (typeof v.attendu === 'number') {
      lignes.push(['Chiffre connu', `${chiffre(v.attendu)} sur ${texteKpi(v.periode)}`], ['D’après', texteKpi(v.origine)]);
    }
    if (v.etat === 'valide' || v.etat === 'derive') lignes.push(['Ce KPI donne', chiffre(v.obtenu) + (v.total ? ' au total' : '')]);
    lignes.push(['Validé', `le ${dateCompte(v.le)} par ${texteKpi(v.par)}`]);
    if (v.controle_le && v.etat !== 'change') lignes.push(['Recalculé', `le ${dateCompte(v.controle_le, true)}`]);
  }
  const dit = v ? phraseValidation(v, tient) : '';
  const aValider = tient && !(v && v.etat === 'valide');
  const refus = aValider ? nonValidable(k) : '';
  const aide = refus || (tient && !v ? 'Vous connaissez ce chiffre sur un mois passé, par votre comptabilité par exemple ? '
    + 'Si ce KPI donne le même, il est validé, puis recalculé chaque jour.' : '');
  const boutons = (tient && !refus ? `<button type="button" class="btn" data-ref="valider">${
    aValider ? 'Valider ce chiffre' : 'Donner un chiffre plus récent'}</button>` : '')
    + (tient && v ? '<button type="button" class="btn btn-retirer" data-ref="retirer">Retirer la validation</button>' : '');
  return `${titreKpi('Validation')}
    ${lignes.length ? `<dl class="meta-kv">${lignes.map(([nom, texte]) => `<dt>${nom}</dt><dd>${escHtml(texte)}</dd>`)
    .join('')}</dl>` : ''}
    ${dit ? `<p class="ref-dit">${escHtml(dit)}</p>` : ''}
    ${aide ? `<p class="chart-note">${escHtml(aide)}</p>` : ''}
    ${boutons ? `<div class="ref-actions">${boutons}</div>` : ''}
    <p class="form-msg" role="status" aria-live="polite"></p>`;
}

/* Le formulaire : un chiffre venu d'ailleurs, ses mois, son origine. Une
   validation qui ne tient plus s'y reprend ; celle qui tient attend un
   chiffre plus récent, et rien n'en est repris. Les mois se choisissent : le
   dernier est rarement arrêté. Il ne propose jamais le chiffre du KPI. */
function htmlFormValider(k) {
  const avant = validationSql(k) || {};
  const v = avant.etat === 'valide' ? {} : avant;
  const unite = texteKpi(k.unite);
  const dernier = periodeCalendrier().dernier;
  const total = k.type === 'scalar' ? '' : '<p class="chart-note">C’est le total de ces mois qui se compare. Un taux, une '
    + 'moyenne ou un solde ne s’additionnent pas : validez plutôt un KPI qui donne une seule valeur.</p>';
  const mois = (nom, libelle) => `<label>${libelle}<input type="month" name="${nom}" required placeholder="AAAA-MM"
      pattern="\\d{4}-(0[1-9]|1[0-2])" max="${escHtml(dernier)}" value="${escHtml(texteKpi(v[nom]))}"></label>`;
  return `<form class="dv-form ref-form">
      <p class="chart-note">Donnez un chiffre que vous connaissez par ailleurs, pas celui de la carte. Prenez un mois dont
        les comptes sont arrêtés.</p>
      <div class="dv-deux">${mois('debut', 'Premier mois')}${mois('fin', 'Dernier mois')}</div>
      <label>Chiffre connu sur cette période${unite ? `, en ${escHtml(unite)}` : ''}<input type="text" name="valeur" inputmode="decimal" autocomplete="off" required
        placeholder="128 400" value="${typeof v.attendu === 'number' ? String(v.attendu).replace('.', ',') : ''}"></label>
      ${total}
      <label>D’où vient-il ?<input type="text" name="origine" maxlength="190" autocomplete="off" required
        placeholder="La comptabilité, un logiciel…" value="${escHtml(texteKpi(v.origine))}"></label>
      <div class="dv-form-pied"><button type="submit" class="btn solid" data-ref="envoyer">Valider</button>
        <button type="button" class="btn" data-ref="annuler">Annuler</button></div>
      <p class="form-msg" role="status" aria-live="polite"></p>
    </form>`;
}

// « 128 400,50 € » → 128400.5 ; null : ce n'est pas un nombre.
function nombreSaisi(texte) {
  const t = String(texte || '').replace(/[\s€%]/g, '').replace(',', '.');
  return /^-?\d+(\.\d+)?$/.test(t) ? Number(t) : null;
}

/* `action` : `valider`, ou `validation/retirer`. Fait, le panneau se rouvre
   sur ce qui a changé, et la page à côté se relit : un tableau peut devenir
   officiel, ou ne plus l'être. Fermé entre-temps, il le reste. */
async function ecrireValidation(k, bouton, action, corps) {
  const P = _panneauKpi;
  const ouverte = () => !!P && _panneauKpi === P;
  const libelle = bouton.textContent;
  bouton.disabled = true;
  if (action === 'valider') bouton.textContent = 'Calcul…';
  const r = await jfetchSur(`/api/kpisql/${encodeURIComponent(k.key.replace(/^sql_/, ''))}/${action}`,
    { method: 'POST', body: JSON.stringify(corps) });
  bouton.disabled = false;
  bouton.textContent = libelle;
  if (r.status === 401) { location.reload(); return false; }
  if (!r.ok) {
    if (ouverte()) { direMessage($('#bloc-reference .form-msg'), texteKpi(erreurDe(r))); rendreLeFocus(bouton); }
    return false;
  }
  k.validation = r.data.validation || null;
  rafraichirPage();
  if (ouverte()) {
    $('#bloc-reference').innerHTML = '';
    await ouvrirKpi(k.key, { rouverte: true });
    annoncerFenetreKpi(k.validation ? 'Ce KPI est validé.' : 'Sa validation est retirée.');
    rendreLeFocus($('#bloc-reference .d-lab'));
  }
  return true;
}

function poserReferenceSql(k) {
  const bloc = $('#bloc-reference');
  // Un chiffre connu en cours de saisie ne se perd pas quand la période change.
  if (!bloc || (k && !bloc.hidden && _panneauKpi && _panneauKpi.saisie === k.key && bloc.querySelector('form'))) return;
  bloc.innerHTML = k ? htmlReferenceSql(k) : '';
  bloc.hidden = !bloc.innerHTML;
  const valider = bloc.querySelector('[data-ref="valider"]');
  const retirer = bloc.querySelector('[data-ref="retirer"]');
  if (valider) valider.onclick = () => saisirReference(k, bloc);
  if (retirer) {
    retirer.onclick = () => (demander(`Retirer la validation de « ${titreSql(k)} » ? Il redevient « proposé, non `
      + 'officiel », et un tableau officiel qui l’affiche n’engage plus.')
      ? ecrireValidation(k, retirer, 'validation/retirer', {}) : null);
  }
}

function saisirReference(k, bloc) {
  bloc.innerHTML = `${titreKpi('Validation')}${htmlFormValider(k)}`;
  if (_panneauKpi) _panneauKpi.saisie = k.key;
  const form = bloc.querySelector('form');
  const [debut, fin] = ['debut', 'fin'].map((nom) => form.querySelector(`[name="${nom}"]`));
  // Un seul mois le plus souvent : le dernier suit le premier.
  debut.onchange = () => { if (!fin.value || fin.value < debut.value) fin.value = debut.value; };
  form.onsubmit = (ev) => {
    if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
    if (bloc.querySelector('[data-ref="envoyer"]').disabled) return null;    // le calcul est en cours
    const valeur = nombreSaisi(valeurChamp(form, 'valeur'));
    if (valeur === null) {
      direMessage(bloc.querySelector('.form-msg'), 'Écrivez le chiffre seul, par exemple 128 400,50.');
      return null;
    }
    return ecrireValidation(k, bloc.querySelector('[data-ref="envoyer"]'), 'valider', { valeur,
      debut: valeurChamp(form, 'debut').trim(), fin: valeurChamp(form, 'fin').trim(),
      origine: valeurChamp(form, 'origine').trim() });
  };
  bloc.querySelector('[data-ref="annuler"]').onclick = () => {
    if (_panneauKpi) _panneauKpi.saisie = '';
    poserReferenceSql(k);
    focaliser(bloc.querySelector('button'));
  };
  focaliser(bloc.querySelector('input'));
}

/* « Retirer ce KPI » (on les écrit par le MCP ou l'API). Il ne se pose que là où le
   serveur le dit permis : l'entrée du KPI porte `modifiable: true` (son
   auteur, ou un superadmin) — dans `/api/meta`, sinon dans `/api/kpisql`.
   Rien de dit, rien de posé : un champ absent n'ouvre aucun geste, et
   sans compte connecté on ne demande rien. Le retrait se confirme, puis
   c'est le serveur qui juge : son refus s'écrit tel quel. Retiré, le KPI
   quitte ⌘K ; sa définition reste dans l'historique de la base (ajout
   seul). `poserRetraitSql(null)` remet le pied à zéro. */
async function poserRetraitSql(cle, k, seq) {
  const b = $('#kpi-retirer');
  const msg = $('#kpi-retrait-msg');
  if (msg) { msg.hidden = true; msg.textContent = ''; msg.className = 'kpi-retrait-msg'; }
  if (!b) return false;
  b.hidden = true;
  b.disabled = false;
  b.textContent = 'Retirer ce KPI';
  b.onclick = null;
  if (!cle || !estKpiSql(k) || k.modifiable === false || !(META && META.compte)) return false;
  let permis = k.modifiable === true;
  if (!permis) {
    try {
      const r = await jfetch('/api/kpisql', { method: 'GET' });
      const D = r.ok && r.data && typeof r.data === 'object' ? r.data : {};
      const e = D.lisible === false || !Array.isArray(D.kpis) ? null
        : D.kpis.find((x) => x && (x.key === cle || (typeof x.cle === 'string' && `sql_${x.cle}` === cle)));
      permis = !!(e && e.modifiable === true);
    } catch (_e) { permis = false; }
  }
  if (!permis || seq !== _seqKpiOuvert) return false;
  b.hidden = false;
  b.onclick = () => retirerKpiSql(cle, k, b, msg);
  return true;
}

async function retirerKpiSql(cle, k, b, msg) {
  const dire = (texte, refus) => {
    if (!msg) return;
    msg.textContent = texte;
    msg.hidden = !texte;
    msg.className = `kpi-retrait-msg${refus ? ' refus' : ''}`;
  };
  const valide = k.validation && k.validation.etat === 'valide';
  if (!window.confirm(`Retirer « ${titreSql(k)} » pour tout le monde ? Il ne s’affichera plus ; sa définition `
    + `reste dans l’historique de la base.${valide ? ' Un tableau officiel qui l’affiche n’engagera plus.' : ''}`)) {
    return false;
  }
  b.disabled = true;
  dire('');
  let r;
  try {
    r = await jfetch(`/api/kpisql/${encodeURIComponent(cle.replace(/^sql_/, ''))}/retirer`,
      { method: 'POST', body: '{}' });
  } catch (_e) {
    b.disabled = false;
    dire(ECRITURE_MUETTE, true);
    return false;
  }
  if (r.status === 401) { location.reload(); return false; }
  if (!r.ok) { b.disabled = false; dire(texteKpi(erreurDe(r)), true); return false; }
  if (META && Array.isArray(META.kpis_sql)) META.kpis_sql = META.kpis_sql.filter((x) => !(x && x.key === cle));
  _indexRech = null;
  b.textContent = 'Retiré';
  dire('Retiré : ce KPI ne s’affiche plus, pour personne. Sa définition reste dans l’historique de la base.');
  return true;
}

/* ✎ ne se pose que sur une note que le serveur dit `modifiable`, ✕ que
   sur une note qu'il dit `supprimable` — deux droits distincts : seul
   l'auteur modifie sa note ; l'auteur OU un superadmin la
   retire (suppression douce, kpi_store_core). Le front ne décide rien —
   il ne montre pas un geste que le serveur refuserait ; un champ que le
   socle ne sert pas garde son bouton. S'il refuse quand même (des droits
   changés depuis l'affichage, une note effacée entre-temps), le refus
   s'écrit sous la note, tel que le serveur le dit. */
function rendreNotes(bloc, cle, notes) {
  // Une carte qui suit la période : la note porte d'office celle qui est
  // affichée — « un chiffre sans sa période est un bug » vaut pour sa note.
  const kp = kpiParCle(cle);
  const periodeNote = kp && kp.periode ? periodeLibelle(periodeBornes()) : '';
  const lignes = notes.map((n) => `<div class="ann" data-id="${escHtml(n.id)}">
      <div class="av">${escHtml(initialesBadge(n.auteur))}</div>
      <div class="ann-b"><div class="hd"><b>${escHtml(n.auteur)}</b>
        · ${escHtml(dateCompte(n.ecrit_le))}${n.modifie_le ? ' · modifiée' : ''}${
  n.periode ? ` · sur <u>${escHtml(n.periode)}</u>` : ''}${n.modifiable !== false ? `
        <button class="note-btn" data-edit="${escHtml(n.id)}" title="Modifier">✎</button>` : ''}${
  n.supprimable !== false ? `
        <button class="note-btn" data-del="${escHtml(n.id)}" title="Retirer">✕</button>` : ''}</div>
      <p>${escHtml(n.texte)}</p></div></div>`).join('');
  const compte = $('#kpi-details-dit');
  if (compte) compte.textContent = notes.length ? `${notes.length} note${notes.length > 1 ? 's' : ''}` : '';
  const garde = `note:${cle}`;
  bloc.innerHTML = `${titreKpi('Notes de l’équipe')}
    ${lignes || '<p class="chart-note">Aucune note pour l’instant.</p>'}
    <div class="ann-new">
      <textarea id="note-texte" rows="2" aria-label="Votre note"
        placeholder="Ajouter une note sur ce chiffre…">${escHtml(_textesKpi.get(garde) || '')}</textarea>
      <div class="ann-new-pied">
        <input id="note-periode" maxlength="64"${periodeNote ? ` value="${escHtml(periodeNote)}"` : ''}
          placeholder="période (ex. août 2026) — facultatif">
        <button class="btn" id="note-ajouter">Noter</button></div></div>
    <p class="chart-note">Tous ceux qui voient ce chiffre lisent votre note.</p>`;
  const champ = bloc.querySelector('#note-texte');
  if (champ) champ.oninput = () => _textesKpi.set(garde, champ.value);
  bloc.querySelector('#note-ajouter').onclick = async () => {
    const texte = bloc.querySelector('#note-texte').value.trim();
    if (!texte) return;
    const refus = await envoyerNote(`/api/kpi/${cle}/notes`, { method: 'POST',
      body: JSON.stringify({ texte, periode: bloc.querySelector('#note-periode').value.trim() || null }) });
    // Refusée : le texte reste dans le champ, le refus dessous.
    if (refus) { direRefusNote(bloc.querySelector('.ann-new'), refus); return; }
    _textesKpi.delete(garde);
    rafraichirNotes(bloc, cle);
  };
  bloc.querySelectorAll('[data-del]').forEach((b) => {
    b.onclick = async () => {
      /* Suppression DOUCE côté base : la ligne reste lisible. On demande
         quand même — retirer la note d'un autre est un acte qui se pèse. */
      if (!window.confirm('Retirer cette note pour tout le monde ?')) return;
      const refus = await envoyerNote(`/api/notes/${encodeURIComponent(b.dataset.del)}`, { method: 'DELETE' });
      if (refus) { direRefusNote(b.closest('.ann'), refus); return; }
      rafraichirNotes(bloc, cle);
    };
  });
  bloc.querySelectorAll('[data-edit]').forEach((b) => {
    b.onclick = () => {
      const item = b.closest('.ann');
      const texte = item.querySelector('p').textContent;
      item.innerHTML = `<div class="ann-b"><textarea rows="3">${escHtml(texte)}</textarea>
        <button class="btn" data-save="${escHtml(b.dataset.edit)}">Enregistrer</button></div>`;
      item.querySelector('[data-save]').onclick = async () => {
        const t = item.querySelector('textarea').value.trim();
        if (!t) return;
        const refus = await envoyerNote(`/api/notes/${encodeURIComponent(b.dataset.edit)}`, {
          method: 'PUT', body: JSON.stringify({ texte: t }) });
        // Refusé : le texte en cours reste dans le champ, le refus dessous.
        if (refus) { direRefusNote(item, refus); return; }
        rafraichirNotes(bloc, cle);
      };
    };
  });
}

/* Un geste sur une note (l'ajouter, la modifier, la retirer), par jfetch :
   → null quand il a réussi, sinon le refus du serveur tel quel — 403 la
   note d'un autre compte, 404 une note qui n'existe pas ou plus, 422 une
   note vide. Un 401 recharge : la session s'est fermée pendant que la carte
   était ouverte, et init() posera la connexion. */
async function envoyerNote(url, opts) {
  const muet = opts.body ? TEXTE_MUET : ECRITURE_MUETTE;
  try {
    const res = await jfetch(url, opts);
    if (res.ok) return null;
    if (res.status === 401) { location.reload(); return 'connexion requise'; }
    return erreurDe(res, muet);
  } catch (e) {
    return muet;
  }
}

/* Le refus s'écrit dans le corps de la note, sous elle — un seul à la fois. */
function direRefusNote(item, message) {
  const cible = item && (item.querySelector('.ann-b') || item);
  if (!cible) return;
  const ancien = cible.querySelector('.note-refus');
  if (ancien) ancien.remove();
  cible.insertAdjacentHTML('beforeend',
    `<div class="error note-refus" role="alert">${escHtml(message)}</div>`);
}

/* Une série ou une table n'a pas UN chiffre : l'historique range le compte de
   ses parts ({"labels": 23, "series": 1}). Dit en mots ; une phrase passe. */
function resumeHistorique(brut) {
  const t = texteKpi(brut);
  if (!t.startsWith('{')) return t.replace(/^je ne sais pas : /, 'pas de chiffre : ');
  const m = /"(rows|labels)": (\d+)/.exec(t);
  return m ? `${m[1] === 'rows' ? 'tableau' : 'graphique'} de ${m[2]} ${m[1] === 'rows' ? 'ligne' : 'point'}${
    Number(m[2]) > 1 ? 's' : ''}` : '';
}

async function rafraichirNotes(bloc, cle) {
  try {
    const r = await fetch(`/api/kpi/${cle}/notes`);
    if (r.ok) rendreNotes(bloc, cle, (await r.json()).notes || []);
  } catch (_e) { /* confort */ }
}

/* Le visage du « je ne sais pas » : un KPI qui
   répond `{error: "…"}` a MESURÉ qu'il lui manque quelque chose et le dit.
   Ce n'est pas l'alarme rouge d'un calcul en échec — c'est une réponse,
   donc un visage sobre, et la phrase du module dit déjà le geste correct
   (« … est absent de .env »). Une période dont le calcul a échoué
   (`periode_core.calcul_rate`) passe aussi par ici : le titre vaut pour
   les deux. Le châssis pose la classe, l'instance l'habille : sans feuille
   de style, le texte reste lisible. */
function sansReponse(message) {
  return `<div class="sans-reponse"><strong>Pas de chiffre à afficher.</strong>
    ${escHtml(message)}</div>`;
}

// Masque la carte d'un KPI sans objet, et l'en-tête de sa section si toutes
// les cartes de la section sont masquées. Réversible au recalcul suivant.
function masquerCarte(body) {
  const card = body.closest('.card');
  if (!card) return;
  card.style.display = 'none';
  alignerLesChiffres(card.parentNode);
  let head = card.previousElementSibling;
  while (head && !head.classList.contains('section-head')) head = head.previousElementSibling;
  if (!head) return;
  let n = head.nextElementSibling;
  let visible = false;
  while (n && !n.classList.contains('section-head')) {
    if (n.classList.contains('card') && n.style.display !== 'none') visible = true;
    n = n.nextElementSibling;
  }
  head.style.display = visible ? '' : 'none';
}

function afficherCarte(body) {
  const card = body.closest('.card');
  if (!card || card.style.display !== 'none') return;
  card.style.display = '';
  alignerLesChiffres(card.parentNode);
  let head = card.previousElementSibling;
  while (head && !head.classList.contains('section-head')) head = head.previousElementSibling;
  if (head) head.style.display = '';
}

/* Un seul aiguillage type → renderer, partagé par la page, le mode
   présentation et les vues en onglets. Un `else if` de plus se déclarait
   jusqu'ici à trois endroits — le troisième s'oubliait. Les cartes
   enregistrées par l'application (registerCard) passent en premier, puis les
   types génériques intégrés, puis le graphique par défaut : chaque type
   n'ayant qu'un seul renderer, la résolution est la même que celle de
   l'ancienne chaîne de `else if`.
   Chaque rendu se RETIENT (retenirRendu) : un changement d'apparence
   redessine les graphiques depuis leur charge, sans requête ni page
   rechargée (redessinerGraphes). */
function renderPar(type, el, d, key, grand = false) {
  // Tous les arguments, tels quels : un argument ajouté demain se rejoue aussi.
  retenirRendu(el, Array.prototype.slice.call(arguments));
  const carte = CARD_RENDERERS[type];
  if (carte) carte(el, d, key, grand);
  else if (type === 'scalar') renderScalar(el, d);
  else if (type === 'table') renderTable(el, d, key);
  else if (type === 'pie') renderPie(el, d, key, grand);
  else if (type === 'onglets') renderOnglets(el, d, key, grand);
  else if (type === 'fraicheur_cache') renderFraicheurCache(el, d, key);
  else renderChart(el, d, type === 'bar' ? 'bar' : 'line', key, grand);
  // La phrase d'une vue se lit avec celle de sa carte (renderOnglets).
  if (!carte && !['scalar', 'onglets', 'fraicheur_cache'].includes(type) && d && typeof d === 'object'
      && !(el.classList && el.classList.contains('rm-vue-corps'))) poserLaPhrase(el, [d.subtitle]);
}

/* Plusieurs vues d'UNE MÊME donnée dans une seule carte.
   Rendu paresseux : une vue n'est construite qu'à sa
   première ouverture, donc toujours pendant qu'elle est VISIBLE — un rendu
   dans un conteneur masqué mesure des largeurs nulles. Ensuite on bascule
   l'affichage, sans reconstruire (ce qui empilerait les écouteurs de survol). */
/* Une vue qui suit la période — `periode: true` et ses `mois` (découpée par
   son rendu), ou `periode: "serveur"` et ses `variantes` — se redessine
   quand la période change : la vue ouverte tout de suite, les autres à leur
   prochaine ouverture (un rendu dans un conteneur masqué mesure des largeurs
   nulles). La vue ouverte se garde (`dataset.vue`) d'un rendu à l'autre. */
function renderOnglets(el, d, key, grand = false) {
  el.innerHTML = '<div class="rm-vues"></div>';
  const barre = el.querySelector('.rm-vues');
  const suit = (v) => !!(v && v.data && typeof v.data === 'object'
    && (v.data.periode === true || v.data.periode === 'serveur'));
  const corps = d.vues.map((v) => {
    const b = document.createElement('button');
    b.className = 'rm-vue';
    b.textContent = v.label;
    barre.appendChild(b);
    const c = document.createElement('div');
    c.className = `rm-vue-corps rm-vue-${v.cle}`;
    c.hidden = true;
    el.appendChild(c);
    b.onclick = () => activer(v.cle);
    return { v, b, c, rendu: false };
  });
  const rendreVue = (o) => {
    const cle = `${key}_${o.v.cle}`;
    // Le panneau dit en tête la phrase de la carte : une vue qui a la même ne la répète pas.
    const sansRedite = (x) => (x && x.subtitle && x.subtitle === d.subtitle && typeof el.closest === 'function' && el.closest('#kpi-overlay')
      ? { ...x, subtitle: '' } : x);
    // Un rendu de l'instance pose lui-même sa phrase ; celle d'un tableau ou d'un graphique rejoint celle de la carte.
    const phrase = (x) => (CARD_RENDERERS[o.v.type] || o.v.type === 'scalar' || !x ? '' : x.subtitle);
    o.phrase = phrase(o.v.data);
    if (suit(o.v) && o.v.data.periode === 'serveur') {
      // Une vue périodique porte ses variantes : celle de la période — une
      // vue ne se demande pas à la route, qui sert la carte entière. Sans
      // variante pour cette période (« Choisir les mois »), la vue le DIT : « rien
      // sur cette période » affirmerait un vide qui n'a pas été calculé.
      const v = periodeCharge('', o.v.data, periodeBornes());
      if (!v) {
        o.c.innerHTML = '<div class="periode-vide">Cette vue n’existe que pour les raccourcis de période : '
          + 'choisissez-en un.</div>';
        return;
      }
      // La valeur canonique range son erreur sous `erreur_periode` (l'historique
      // et le couloir ne la prennent pas pour une panne de la carte) : lue ici
      // pour sa période, c'est une erreur, pas une charge à dessiner.
      const erreur = v.error || (v === o.v.data ? v.erreur_periode : null);
      if (erreur) { o.c.innerHTML = sansReponse(erreur); return; }
      if (v.hidden) { o.c.innerHTML = '<div class="periode-vide">Rien sur cette période.</div>'; return; }
      const charge = { ...v };
      delete charge.variantes;
      o.phrase = phrase(charge);
      renderPar(o.v.type, o.c, sansRedite(charge), cle, grand);
      return;
    }
    renderPar(o.v.type, o.c, sansRedite(o.v.data), cle, grand);
  };
  /* Une vue a son « Détail et source » : la phrase de la carte l'y rejoint,
     un seul s'écrit sous elle. */
  const phraser = (o) => {
    const sien = plusDe(o.c);
    poserLaPhrase(el, sien ? [] : [o.phrase, d.subtitle], sien ? [] : COLONNES.get(o.c) || []);
    if (sien && typeof d.subtitle === 'string' && d.subtitle.trim() && !texteLu(sien.textContent).includes(texteLu(d.subtitle))) {
      sien.insertAdjacentHTML('beforeend', `<div class="subtitle">${phraseHtml(d.subtitle)}</div>`);
    }
    periodeNoterHors(el);
  };
  const activer = (cle) => {
    if (el.dataset) el.dataset.vue = cle;
    for (const o of corps) {
      const actif = o.v.cle === cle;
      o.b.classList.toggle('active', actif);
      o.c.hidden = !actif;
      if (actif && !o.rendu) {
        rendreVue(o);
        o.rendu = true;
      }
      if (actif) phraser(o);
    }
  };
  if (corps.some((o) => suit(o.v))) {
    periodeAssurerBarre(el);
    periodeAbonner(el, () => {
      for (const o of corps) if (suit(o.v)) o.rendu = false;
      const ouverte = corps.find((o) => !o.c.hidden);
      if (ouverte) { rendreVue(ouverte); ouverte.rendu = true; phraser(ouverte); }
    });
  }
  const gardee = el.dataset && corps.find((o) => o.v.cle === el.dataset.vue);
  if (corps.length) activer((gardee || corps[0]).v.cle);
}

/* Une valeur de module servie PENDANT son recalcul de fond
   (`calcul_en_cours` : celle d'un autre code, que le serveur recalcule à
   part) : la carte se redemande toutes les `REDEMANDE_RECALCUL_MS`, six
   fois au plus, tant qu'elle reste à l'écran et qu'aucun autre chargement
   ne l'a reprise — la valeur du code en service remplace celle d'avant
   sans que le lecteur recharge la page. */
const REDEMANDE_RECALCUL_MS = 20000;
const REDEMANDES_RECALCUL = 6;

// → '' ; ou la phrase de l'échec, déjà posée sur la carte.
async function loadKpi(k, force = false) {
  const body = $(`#body-${k.key}`);
  const jeton = String(Number(body.dataset.chargement || 0) + 1);
  body.dataset.chargement = jeton;
  // Le rendu d'avant ne se rejoue plus sur un changement de période : la
  // carte se recharge (rendreKpi la réabonne si sa charge suit la période),
  // et une période encore en vol n'écrase pas le chargement.
  periodeDesabonner(body);
  periodeNouveauJeton(body);
  body.innerHTML = '<div class="loading">calcul…</div>';
  const vif = force || LIVE_KPIS.includes(k.key);
  // « Recalculer » : les périodes lues de cette carte datent du calcul d'avant.
  if (force) periodeOublier(k.key);
  const url = `/api/kpi/${k.key}${vif ? '?refresh=1' : ''}`;
  try {
    // Un KPI en SQL « en cours de calcul » se redemande une fois (lireKpiSql).
    // Un échec de LECTURE se marque : il se dit en clair (echecDeLecture), un
    // rendu qui casse plus bas garde son message. Celui d'un KPI en SQL qui
    // suit la période reste périodique (canonEnEchec).
    const res = await (estKpiSql(k) ? lireKpiSql(url) : jget(url)).catch((e) => {
      const enEchec = canonEnEchec(k, null, e);
      if (enEchec) return enEchec;
      if (e && typeof e === 'object') e.lecture = true;
      throw e;
    });
    // La carte quittée entre-temps (un autre onglet, la page reposée) : la
    // réponse ne s'y dessine plus — la carte reposée est un autre élément,
    // dont le graphique s'enregistre sous la même clé (`charts`, `tableState`) :
    // dessinée ici, la réponse tardive le détruirait. Un recalcul demandé, lui,
    // a eu lieu : la carte sort du voyant.
    if (body.isConnected === false) {
      if (vif && PERIMEES.delete(k.key)) { marquerPerimees(); majBandeau(); }
      return '';
    }
    const enEchec = canonEnEchec(k, res);
    if (res.error && !enEchec) { body.innerHTML = calculRateHtml(res.error); return ''; }
    const d = enEchec ? enEchec.data : res.data;
    // Une carte PÉRIODIQUE porte toutes ses périodes : sa valeur canonique
    // sans objet ou en erreur ne dit rien des autres — elle se juge pour la
    // période choisie (rendreSurPeriode), jamais masquée d'office.
    const periodique = !!d && (d.periode === 'serveur' || periodeAttendueServeur(k, d));
    // Un KPI peut se déclarer sans objet ce mois-ci ({hidden: true}) : sa
    // carte disparaît, et l'en-tête de section avec elle si elle était seule.
    // Un bloc vide qui s'affiche quand même, c'est du bruit de présentation.
    if (d.hidden && !periodique) { masquerCarte(body); return ''; }
    afficherCarte(body);
    /* Un KPI peut RÉPONDRE qu'il ne sait pas ({error: "…"}) : la donnée lui
       manque et il DIT laquelle. C'est un résultat (loi n° 7), pas une
       panne — la carte affiche la phrase au lieu de laisser le rendu casser
       sur un payload qui n'a ni colonnes ni points. Le reste du bloc se
       déroule quand même : la carte a bel et bien été calculée. */
    if (d.error && !periodique) body.innerHTML = sansReponse(d.error);
    else rendreKpi(k, body, d, k.key);
    try {
      const carte = body.closest('.card');
      // Le couloir est calibré sur la valeur canonique : une carte
      // périodique le juge elle-même, quand c'est elle qui s'affiche.
      if (!periodique) majCouloir(k, d, carte);
    } catch (_e) { /* habillage */ }
    if (!estKpiSql(k) && res.calcul_en_cours === true) {
      const n = Number(body.dataset.redemandes || 0) + 1;
      if (n <= REDEMANDES_RECALCUL) {
        body.dataset.redemandes = String(n);
        setTimeout(() => {
          if (body.isConnected === false || body.dataset.chargement !== jeton) return;
          loadKpi(k);
        }, REDEMANDE_RECALCUL_MS);
      }
    } else delete body.dataset.redemandes;
    // Un recalcul explicite REMET la carte à jour : elle sort du voyant, et le
    // bandeau se recompte. Sans ça, la couleur d'alerte survivrait au remède.
    if (vif && PERIMEES.delete(k.key)) { marquerPerimees(); majBandeau(); }
    return '';
  } catch (e) {
    if (e && e.status === 401) { location.reload(); return ''; }
    if (body.isConnected === false) return '';
    // Un KPI en SQL refusé se dit en clair (refusSql), comme dans son panneau ;
    // une lecture qui échoue, par la phrase du serveur ou en clair
    // (echecDeLecture) ; un rendu qui casse replie son message (un défaut à
    // corriger, pas une panne de lecture).
    if (!e || e.lecture !== true) {
      body.innerHTML = `<div class="error">Cette carte n’a pas pu s’afficher. Prévenez la personne qui maintient
        l’installation.${detailTechnique(String((e && e.message) || e))}</div>`;
      return '';
    }
    const echec = force ? echecDuRecalcul(k, e) : echecDeLecture(k, e);
    body.innerHTML = `<div class="error">${escHtml(echec)}${offreDAcces(e, k.key)}</div>`;
    brancherAcces(body);
    return echec;
  }
}

// La santé qu'on n'a pas pu lire : au bandeau, et dans la bulle de la fraîcheur.
const SANTE_INCONNUE = 'On ne sait pas si vos données sont à jour : la vérification a échoué';

/* ─── Bandeau « données périmées » ──────────────────────────────────────────
   Nourri par META.sante (/api/meta) : l'état consolidé de la synchro, calculé
   côté serveur depuis la base méta (sync_health_core). Le pire mensonge d'un
   dashboard est de servir des KPI figés avec l'aplomb d'un écran à jour :
   sans bandeau, une synchro en échec ne se verrait que dans les journaux du
   serveur. Le bandeau est prioritaire, vit HORS de
   #board (il survit à la navigation), se re-vérifie périodiquement (un écran
   ouvert en continu doit VOIR l'alerte arriver) et s'affiche sans aucune
   config d'instance. Style par défaut injecté ici : une instance sans CSS
   dédié reste alertée ; #bandeau-sante (plus spécifique) permet d'affiner. */
let HEALTH_DETAIL_TAB = null;  // onglet « détail » du bandeau (couture app.js)
const SANTE_RECHECK_MS = 600000;


function majBandeauSante() {
  const el = $('#bandeau-sante');
  if (!el) return;
  const s = META && META.sante;
  /* TROIS niveaux, pas deux. `unknown` = aucun détecteur n'a pu mesurer (la
     base de métadonnées ne répond pas). Le taire reviendrait à afficher le
     vert d'une mesure qui n'a pas eu lieu — exactement ce que ce bandeau
     existe pour empêcher. Il ne dit pas la même chose qu'une alerte : on ne
     sait pas si les chiffres sont à jour, et c'est cela qu'on annonce. */
  const niveau = (s && s.level) || 'ok';
  /* En démonstration, il n'y a pas de synchronisation à surveiller : la
     base est inventée, posée sur le poste. Annoncer « état inconnu » y
     serait un faux signal — et apprendrait à ignorer le vrai, le jour où
     l'entrepôt arrive. La pilule de démonstration dit déjà l'essentiel. */
  const aDire = (niveau === 'alert' || niveau === 'unknown') && !(META && META.demo === true);
  el.hidden = !aDire;
  if (!aDire) { el.innerHTML = ''; return; }
  /* Échappés : les motifs citent le nom d'une source, et le détail est le
     message BRUT du serveur SQL du client (`last_error`, servi aux superadmins
     seulement), replié. Un message d'erreur n'est pas du HTML de confiance. */
  const motifs = (s.reasons || []).map((r) => `<li>${escHtml(r)}</li>`).join('');
  const brut = niveau === 'alert' && typeof s.last_error === 'string' && s.last_error.trim()
    ? detailTechnique(s.last_error) : '';
  const fige = META.ctx?.cutoff
    ? `Les chiffres affichés s’arrêtent au
       <strong>${escHtml(dateCompte(META.ctx.cutoff))}</strong>.` : '';
  el.innerHTML = `<div class="bs-titre"><span class="bs-point"></span>
      ${niveau === 'unknown'
    ? SANTE_INCONNUE
    : 'Données périmées — la synchronisation est en échec'}</div>
    <ul class="bs-motifs">${motifs}</ul>
    <div>${fige} Prévenez la personne qui maintient l’installation.${HEALTH_DETAIL_TAB
    ? ` <a href="#${HEALTH_DETAIL_TAB}" class="bs-lien">→ détail</a>` : ''}</div>${brut}`;
  el.querySelector('.bs-lien')?.addEventListener('click', (e) => {
    e.preventDefault();
    location.hash = HEALTH_DETAIL_TAB;
    showTab(HEALTH_DETAIL_TAB);
  });
}

/* ─── Bandeau « licence à renouveler » ───────────────────────────────────
   Le mois de grâce (`expiring`) : la période de la clé a pris fin, le cockpit
   sert encore jusqu'à son dernier jour, puis s'arrête. Le BANDEAU le dit, sur
   toutes les pages, et lui seul. Un superadmin le lit pendant toute
   la grâce (c'est lui qui pose la clé : le bandeau mène à Administration ›
   Licence) ; tout compte, dans les sept derniers jours. Le jour et le
   compte des jours sont ceux du serveur ; rien ne se calcule ici. Hors de
   #board comme celui de la santé, il survit à la navigation, et il parle
   en démonstration aussi : une instance de démonstration est jugée comme
   les autres.

   Le même bandeau porte le PAIEMENT d'une licence à l'abonnement, quand
   rien n'annonce un arrêt : l'essai gratuit est terminé et rien n'est
   souscrit (`a_souscrire`), ou le dernier prélèvement a échoué
   (`en_echec`). Il n'arrête rien : la licence demande de souscrire pour
   continuer, et il le dit. Un superadmin le lit dès la
   fin de l'essai — c'est lui qui souscrit, dans Administration › Licence — ;
   tout compte, passé `ABONNEMENT_BANDEAU_JOURS` jours sans abonnement. Un
   prélèvement en échec ne regarde que le superadmin.

   Et la QUESTION d'une licence à la contribution
   (`contributionDe`) : posée, elle se lit dans ce même bandeau, pour le
   superadmin seul. « Plus tard » la range dans ce navigateur, sans aucun
   autre effet : rien ne se choisit, ni ne se prélève. Elle revient à la
   question suivante ; d'ici là, la page Licence et le relevé la gardent. Le
   mois de grâce passe devant elle, et ne se range pas. */
const LICENCE_BANDEAU_JOURS = 7;
const ABONNEMENT_BANDEAU_JOURS = 7;
const CONTRIBUTION_PLUS_TARD = 'doctrine.contribution-plus-tard';

// Un jour du serveur (`AAAA-MM-JJ`), dit en français ; un texte illisible tel quel.
function jourLicence(iso) {
  return typeof iso === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(iso) ? dateCompte(iso) : String(iso || '—');
}

function majBandeauLicence() {
  const el = $('#bandeau-licence');
  if (!el) return;
  const L = licenceDeMeta();
  const C = (META && META.compte) || null;
  const superadmin = !!(C && C.superadmin === true);
  const jours = typeof L.jours_restants === 'number' ? L.jours_restants : null;
  const aDire = statutLicence(L) === 'expiring' && L.bloque !== true
    && (superadmin || (jours !== null && jours < LICENCE_BANDEAU_JOURS));
  el.classList.remove('bandeau-contribution', 'bandeau-question');
  if (!aDire && (majBandeauAbonnement(el, L, superadmin) || majBandeauContribution(el, L, superadmin))) return;
  el.hidden = !aDire;
  if (!aDire) { el.innerHTML = ''; return; }
  const quand = L.dernier_jour ? ` après le ${escHtml(jourLicence(L.dernier_jour))}` : '';
  const contribution = contributionDe(L);
  const geste = superadmin && typeof rendreAdminLicence === 'function'
    ? `<button type="button" class="bl-geste">${!contribution ? 'Administration › Licence'
      : contribution.etat === 'a_choisir' ? 'Choisir ma contribution' : 'Voir ma contribution'}</button>`
    : (superadmin ? '' : '<span class="bl-qui">Un superadmin de l’entreprise renouvelle la licence '
      + '(Administration › Licence).</span>');
  el.innerHTML = '<p class="bl-texte"><b>Licence à renouveler</b> : le cockpit, l’accès de Claude et les calculs '
    + `s’arrêtent${quand}.</p>${geste}`;
  const b = el.querySelector('.bl-geste');
  if (b) b.onclick = () => ouvrirAdministration('licence');
}

/* Le bandeau de paiement d'une licence à l'abonnement → vrai s'il est posé.
   Les dates, les jours et le prix sont ceux du serveur ; rien ne se calcule
   ici. Une licence qui bloque a son écran : le bandeau se tait. */
function majBandeauAbonnement(el, L, superadmin) {
  const A = L.bloque === true ? null : abonnementDe(L);
  if (!A) return false;
  const vu = etatAbonnementPour(A, superadmin);
  const aSouscrire = vu === 'a_souscrire';
  const enEchec = vu === 'en_echec';
  if (!aSouscrire && !enEchec) return false;
  const peutOuvrir = superadmin && typeof rendreAdminLicence === 'function';
  let texte;
  let geste;
  if (enEchec) {
    texte = '<b>Le dernier prélèvement a échoué</b> : mettez à jour le moyen de paiement.';
    geste = peutOuvrir ? '<button type="button" class="bl-geste">Administration › Licence</button>' : '';
  } else {
    const quand = A.essai_fin ? ` depuis le ${escHtml(jourLicence(A.essai_fin))}` : '';
    const prix = eurosRonds(A.prix);
    // Sans prix dans la clé, l'abonnement se prépare avec l'éditeur : rien ne se souscrit d'ici.
    const quoi = prix ? `souscrivez l’abonnement — ${escHtml(prix)} HT par utilisateur et par mois`
      : 'contactez-nous';
    texte = superadmin
      ? `<b>Essai gratuit terminé</b>${quand} : pour continuer à utiliser Naolytics, ${quoi}.`
      : `<b>Essai gratuit terminé</b>${quand}.`;
    geste = peutOuvrir ? `<button type="button" class="bl-geste">${prix ? 'Souscrire l’abonnement'
      : 'Administration › Licence'}</button>`
      : (superadmin ? '' : `<span class="bl-qui">Un superadmin de l’entreprise ${prix ? 'souscrit l’abonnement'
        : 'trouve la marche à suivre'} (Administration › Licence).</span>`);
  }
  el.hidden = false;
  el.innerHTML = `<p class="bl-texte">${texte}</p>${geste}`;
  const b = el.querySelector('.bl-geste');
  if (b) b.onclick = () => ouvrirAdministration('licence');
  return true;
}

// La question du jour `demande` a-t-elle été remise à plus tard dans ce navigateur ?
function contributionRemise(demande) {
  try { return !!demande && localStorage.getItem(CONTRIBUTION_PLUS_TARD) === demande; } catch (_e) { return false; }
}

/* La question d'une licence à la contribution, ou son
   prélèvement en échec → vrai si le bandeau est posé. Rien ne bloque : la
   question se range (« Plus tard »), l'échec reste dit. */
function majBandeauContribution(el, L, superadmin) {
  const k = superadmin && L.bloque !== true ? contributionDe(L) : null;
  const question = !!k && k.etat === 'a_choisir';
  if (!k || (!question && k.etat !== 'en_echec') || typeof rendreAdminLicence !== 'function') return false;
  if (question && contributionRemise(k.demande)) return false;
  el.hidden = false;
  el.classList.add('bandeau-contribution');
  if (question) el.classList.add('bandeau-question');
  el.innerHTML = question
    ? `<p class="bl-texte"><b>${QUESTION_CONTRIBUTION}</b> Choisissez votre contribution mensuelle.</p>
      <button type="button" class="bl-geste">Choisir ma contribution</button>
      <button type="button" class="bl-geste bl-plus-tard">Plus tard</button>`
    : `<p class="bl-texte"><b>Le dernier prélèvement a échoué</b> : reprenez le paiement, ou changez de montant.</p>
      <button type="button" class="bl-geste">Voir ma contribution</button>`;
  el.querySelector('.bl-geste').onclick = () => ouvrirAdministration('licence');
  const plusTard = el.querySelector('.bl-plus-tard');
  if (plusTard) {
    plusTard.onclick = () => {
      try { localStorage.setItem(CONTRIBUTION_PLUS_TARD, k.demande); } catch (_e) { /* elle reviendra au rechargement */ }
      el.hidden = true;
      el.innerHTML = '';
    };
  }
  return true;
}

/* ─── Voyant « à recalculer » ───────────────────────────────────────────────
   Le web sert le cache et ne recalcule qu'à la demande : après une modification
   de module KPI, l'écran affiche l'ancienne charge SANS RIEN DIRE. Le voyant
   comble ce trou à trois endroits, du plus global au plus précis : un bandeau
   sous les onglets, une couleur + un badge sur les cartes concernées, et la
   carte du voyant qui détaille et recalcule. Poste de développement
   uniquement — le serveur renvoie `local: false` en déploiement, et tout se
   tait. */

function marquerPerimees() {
  document.querySelectorAll('#board .card').forEach((c) => {
    const cle = c.getAttribute('data-cle');
    const perime = !!cle && PERIMEES.has(cle);
    c.classList.toggle('perime', perime);
    let badge = c.querySelector('.perime-badge');
    if (perime && !badge) {
      badge = document.createElement('span');
      badge.className = 'perime-badge';
      badge.textContent = 'code modifié depuis le calcul';
      badge.title = 'Le code de cette carte a changé depuis le dernier calcul : le chiffre affiché est '
        + 'l’ancien. Cliquez sur son titre, puis sur « Recalculer ».';
      c.querySelector('.ck-actions')?.prepend(badge);
    } else if (!perime && badge) {
      badge.remove();
    }
  });
}

function majBandeau() {
  const el = $('#voyant-cache');
  if (!el) return;
  const n = PERIMEES.size;
  el.hidden = !n;
  if (!n) return;
  el.innerHTML = `<span class="vc-point"></span>
    <span><strong>${n} carte${n > 1 ? 's' : ''}</strong>
    affiche${n > 1 ? 'nt' : ''} encore l’ancien chiffre : ${n > 1 ? 'leur' : 'son'} code a changé depuis le dernier
    calcul.</span>
    <button class="vc-btn" id="vc-tout">↻ Recalculer ${n > 1 ? 'les ' + n : ''}</button>
    <a href="#quality" class="vc-lien">détail</a>`;
  $('#vc-tout').onclick = async (e) => {
    const b = e.currentTarget;
    const cles = [...PERIMEES];
    b.disabled = true;
    for (let i = 0; i < cles.length; i++) {
      b.textContent = `↻ ${i + 1}/${cles.length}…`;
      try {
        await jget(`/api/kpi/${cles[i]}?refresh=1`);
        PERIMEES.delete(cles[i]);
      } catch (_e) { /* une carte lourde peut expirer : on continue */ }
    }
    majBandeau();
    marquerPerimees();
    if (currentTab) showTab(currentTab, currentSubtab);
  };
}

async function chargerVoyant() {
  try {
    if (!VOYANT_KPI) return;
    const res = await jget(`/api/kpi/${VOYANT_KPI}?refresh=1`);
    const d = res.data || {};
    PERIMEES.clear();
    if (d.local) (d.perimees || []).forEach((p) => PERIMEES.add(p.key));
    majBandeau();
    marquerPerimees();
  } catch (_e) {
    /* Le voyant est un confort : s'il tombe, le dashboard ne bronche pas. */
  }
}

/* La carte du voyant : le détail de ce que le bandeau résume. */
function renderFraicheurCache(el, d, key) {
  /* Hors du poste, la carte le dit sans en donner la raison : les comptes
     sont la porte partout, aucune « auth Basic » ne distingue plus un
     déploiement d'un poste. */
  if (!d.local) {
    el.innerHTML = `<div class="dim">Ce contrôle ne tourne que sur l’ordinateur de développement.</div>
      ${d.note ? `<div class="lf-note">${texteEnrichi(d.note)}</div>` : ''}`;
    return;
  }
  const per = d.perimees || [];
  const abs = d.absentes || [];
  const ligne = (p) => `<tr><td><a href="#" data-gokpi="${escHtml(p.key)}">${escHtml(p.key)}</a></td>
    <td>${escHtml(p.module)}</td><td>${escHtml(p.calcule || '—')}</td><td>${escHtml(p.modifie || '—')}</td>
    <td><button class="ghost urgent" data-recalc="${escHtml(p.key)}">↻</button></td></tr>`;
  el.innerHTML = `
    <div class="fc-tete">
      <div class="fc-chiffre ${per.length ? 'alerte' : 'ok'}">${per.length}</div>
      <div>
        <div class="fc-lab">carte${per.length > 1 ? 's' : ''} à recalculer</div>
        <div class="fc-sub">${escHtml(d.total)} KPI en tout · ${abs.length} jamais
          calculé${abs.length > 1 ? 's' : ''}${d.recent ? ` · dernier module touché : <strong>${escHtml(d.recent.module)}</strong>
          (${escHtml(d.recent.modifie)})` : ''}</div>
      </div>
      ${per.length ? '<button class="vc-btn" data-recalc-tout>↻ Tout recalculer</button>' : ''}
    </div>
    ${per.length ? `<div class="table-scroll"><table><thead><tr>
        <th>KPI</th><th>Module</th><th>Calculé</th><th>Code modifié</th><th></th>
      </tr></thead><tbody>${per.map(ligne).join('')}</tbody></table></div>`
    : '<div class="dim">Tout est à jour : chaque carte reflète son code. ✓</div>'}
    ${abs.length ? `<div class="lf-flag">jamais calculées :
      ${escHtml(abs.map((a) => a.key).join(', '))}</div>` : ''}
    ${d.note ? `<div class="lf-note">${texteEnrichi(d.note)}</div>` : ''}`;

  const recalc = async (cles, bouton) => {
    bouton.disabled = true;
    for (let i = 0; i < cles.length; i++) {
      bouton.textContent = `↻ ${i + 1}/${cles.length}…`;
      try { await jget(`/api/kpi/${cles[i]}?refresh=1`); PERIMEES.delete(cles[i]); }
      catch (_e) { /* on continue */ }
    }
    majBandeau();
    loadKpi(META.kpis.find((k) => k.key === key), true);
  };
  el.querySelectorAll('[data-recalc]').forEach((b) => {
    b.onclick = () => recalc([b.dataset.recalc], b);
  });
  el.querySelector('[data-recalc-tout]')?.addEventListener('click',
    (e) => recalc(per.map((p) => p.key), e.currentTarget));
}

/* Le rendu d'une page du châssis, sous garde : une page qui casse laisse
   une phrase, pas un plateau vide. `sous` : l'onglet demandé d'une page qui
   en porte (l'administration) — la page pose elle-même `currentSubtab`. */
function rendrePageReservee(board, cle, sous) {
  currentSubtab = null;
  try {
    const rendu = RENDUS_VUES[cle](board, cle, sous || null);
    if (rendu && typeof rendu.catch === 'function') {
      rendu.catch((e) => vueEnPanne(board, cle, e));
    }
  } catch (e) { vueEnPanne(board, cle, e); }
}

/* Une note écrite sur plusieurs lignes se lit comme telle : une ligne qui
   commence par « - » est un point de liste. Une note en HTML passe telle quelle. */
function noteEnLignes(texte) {
  if (!/\n/.test(texte) || /<(?:ul|ol|li|p|div|table)\b/i.test(texte)) return texte;
  let html = '';
  let liste = false;
  for (const ligne of texte.split('\n').map((l) => l.trim())) {
    if (!ligne) continue;
    const point = /^[-•]\s+(.*)$/.exec(ligne);
    if (liste && !point) { html += '</ul>'; liste = false; }
    if (point && !liste) { html += '<ul>'; liste = true; }
    html += point ? `<li>${point[1]}</li>` : `${html ? '<br>' : ''}${ligne}`;
  }
  return html + (liste ? '</ul>' : '');
}

/* « Guide de lecture », sous le titre de la page : il déplie la note de
   l'onglet, repliée par défaut — la page commence par ses chiffres. Un
   avertissement (« ⚠ ») ne se replie pas. Une instance peut y ranger une
   note de plus (celle d'un sous-onglet) : le même bouton les ouvre toutes. */
function poserGuide(note, texte) {
  const bouton = document.querySelector('#page-tete .page-guide');
  if (!bouton || /^\s*⚠/.test(texte)) return;
  const notes = [...(bouton.hidden ? [] : bouton._notes || []), note];
  bouton._notes = notes;
  note.setAttribute('id', notes.length > 1 ? `guide-de-lecture-${notes.length}` : 'guide-de-lecture');
  note.hidden = true;
  bouton.hidden = false;
  bouton.setAttribute('aria-controls', notes.map((n) => n.getAttribute('id')).join(' '));
  bouton.setAttribute('aria-expanded', 'false');
  bouton.onclick = () => {
    const ouvrir = note.hidden;
    for (const n of notes) n.hidden = !ouvrir;
    bouton.setAttribute('aria-expanded', String(ouvrir));
  };
}

function showTab(tabKey, subtabWanted) {
  // L'écran de licence posé, aucune page ne se rend derrière lui : elle appellerait des routes refusées (402).
  if (_licenceArret) return;
  // Le rangement de la page qu'on quitte : une saisie au clavier se pose, un glisser s'annule.
  quitterOrdre();
  /* `admin/<onglet>` : la page réservée, et l'onglet demandé. */
  const decoupe = decouperHash(tabKey);
  if (decoupe.sous !== null) {
    tabKey = decoupe.cle;
    subtabWanted = decoupe.sous;
  }
  if (tabKey !== currentTab || (subtabWanted || null) !== currentSubtab) fermerFenetreKpi(false);
  currentTab = tabKey;
  if (liveTimer) { clearInterval(liveTimer); liveTimer = null; }
  /* Une boîte de dialogue, le panneau d'un chiffre appartiennent à la page
     qu'on quitte : restée ouverte, « Proposer une modification » recouvrait
     la page suivante. La même page reposée garde le panneau. */
  const ovOuvert = document.querySelector('#info-overlay');
  if (ovOuvert && ovOuvert.style) ovOuvert.style.display = 'none';
  marquerLiensNav(tabKey);
  marquerPorteActive();
  suivrePortes(tabKey);
  majEnTetePage(tabKey);
  const board = $('#board');
  board.innerHTML = '';
  /* Une page du châssis : elle se rend seule, depuis sa route. Sous garde —
     une page qui casse laisse une phrase, pas un plateau vide. */
  if (vueActive(tabKey)) {
    rendrePageReservee(board, tabKey, subtabWanted);
    return;
  }
  /* Un tableau (`#tdb-<id>`) : sa page relit /api/tableaux, pose son
     en-tête, puis ses cartes par les mêmes fonctions qu'un onglet — sans
     sous-onglets, variantes ni filtres d'application : ils appartiennent
     aux onglets. Sous la même garde qu'une page du châssis. */
  if (estTableau(tabKey)) {
    currentSubtab = null;
    try {
      if (typeof rendreTableau !== 'function') throw new Error('le rendu des tableaux n’est pas chargé (cards.js)');
      const rendu = rendreTableau(board, tabKey);
      if (rendu && typeof rendu.catch === 'function') rendu.catch((e) => vueEnPanne(board, tabKey, e));
    } catch (e) { vueEnPanne(board, tabKey, e); }
    return;
  }
  const tab = META.tabs.find((t) => t.key === tabKey);
  if (tab && tab.note) {
    const note = document.createElement('div');
    note.className = 'tab-note';
    const sep = tab.note.indexOf(' : ');
    // Un bandeau : le pictogramme de la cible, puis la phrase de l'onglet.
    note.innerHTML = `<span class="tab-note-ic" aria-hidden="true">${svgIcone('cible')}</span>`
      + `<div class="tab-note-texte">${sep > 0
        ? `<strong>${tab.note.slice(0, sep)}</strong> : ${noteEnLignes(tab.note.slice(sep + 3))}`
        : noteEnLignes(tab.note)}</div>`;
    board.appendChild(note);
    poserGuide(note, tab.note);
  }
  const allKpis = META.kpis.filter((k) => k.tab === tabKey);
  currentSubtab = null;
  // Sous-onglets : liste ordonnée des valeurs subtab distinctes
  const subtabs = [];
  for (const k of allKpis) if (k.subtab && !subtabs.includes(k.subtab)) subtabs.push(k.subtab);
  let kpis = allKpis;
  if (subtabs.length) {
    const active = subtabs.includes(subtabWanted) ? subtabWanted : subtabs[0];
    currentSubtab = active;
    const nav = document.createElement('div');
    nav.className = 'subtab-nav';
    for (const st of subtabs) {
      const b = document.createElement('button');
      b.className = 'subtab' + (st === active ? ' active' : '');
      b.textContent = st;
      b.onclick = () => showTab(tabKey, st);
      nav.appendChild(b);
    }
    board.appendChild(nav);
    kpis = allKpis.filter((k) => k.subtab === active);
  }
  /* La période : un bouton en tête de l'onglet (de son sous-onglet) dès
     qu'une de ses cartes la suit (`kpis[].periode`). */
  if (periodeUtile(kpis)) periodePoserBarre(board);
  /* Point de couture : l'application peut filtrer les cartes de l'onglet —
     et poser sa barre de contrôles — avant leur construction (voir
     registerKpiFilter, dans app.js). */
  kpis = filtreVariantes(kpis, board, tabKey);
  for (const filtre of KPI_FILTERS) kpis = filtre(kpis, board, tabKey);
  poserCartes(board, kpis);
  /* Une page sans carte (aucune servie à ce profil, ou une variante qui
     n'en garde aucune) le DIT, au lieu d'un plateau blanc. */
  if (!kpis.length) {
    const vide = document.createElement('div');
    vide.className = 'etat-vide';
    vide.innerHTML = '<strong>Rien à afficher ici pour l’instant</strong>'
      + '<span>Vous n’avez accès à aucune carte de cette page, ou elle n’en a pas encore.</span>';
    board.appendChild(vide);
  }
  brancherCartes(board);
  // Les cartes existent dès maintenant dans le DOM (leur charge arrive après) :
  // le marquage « à recalculer » s'applique donc tout de suite, sans attendre.
  marquerPerimees();
  // Le pavé méthodologique descend en pied et se replie. Sous garde : si
  // l'habillage échoue, les cartes du mécanisme restent en place.
  try {
    poserSurtitres(board, tab);
    poserAregarder(board);
    if (tabKey === (META.tabs[0] && META.tabs[0].key)) poserDomaines(board);
  } catch (e) { console.warn('habillage du cockpit :', e); }
  // Les onglets vivants forcent le recalcul (?refresh=1) de toutes leurs cartes.
  chargerKpis(kpis, tabKey, LIVE_TABS.includes(tabKey));
}

/* ── Les cartes d'une page : les poser, les brancher, les charger ───────
   Trois gestes que les onglets, « Mon espace » et les tableaux partagent :
   une carte se construit, se branche et se charge de la même façon où
   qu'elle s'affiche. Déclarés `function` : les tests les remplacent. */

/* L'ANATOMIE DE LA CARTE
   Ligne du haut : le LIBELLÉ (pas un titre : 12,5 px, gris), qui est un
   bouton, et, poussé à droite, ce qui n'est pas la donnée — le delta, une
   marque. Le delta y est déplacé après rendu (il sort du corps, où le
   renderer le pose). Sous la ligne : le chiffre, puis la phrase de lecture.
   Tout le reste — comment on le calcule, ses règles, d'où il vient,
   copier, recalculer, l'épingler, dire qu'il paraît faux — est dans le
   panneau que le libellé ouvre (« LE PANNEAU D'UN CHIFFRE ») ; d'un chiffre
   seul, un clic n'importe où sur la carte l'ouvre.

   Un KPI en SQL (dans Mon espace ou un tableau : il n'a pas d'onglet) porte
   sa marque SUR la carte, sur sa ligne sous le libellé — une capture
   d'écran ne la perd pas, une carte étroite la replie sans la couper — et
   son titre, venu de la base, s'échappe. Sur un plateau qui se range
   (`opts.ordre`, voir « ranger les cartes »), la carte porte sa poignée en
   tête. */
function gabaritCarte(k, opts) {
  const O = opts && typeof opts === 'object' ? opts : {};
  const sql = estKpiSql(k);
  const titre = sql ? escHtml(titreSql(k)) : espacesLiees(k.title);
  // Ranger (Mon espace, un tableau modifiable : `O.ordre`) — la poignée ; la même chose est dans le panneau.
  const poignee = O.ordre === true ? `
        <button class="ck-poignee" type="button" data-deplacer="${escHtml(k.key)}" aria-pressed="false"
          aria-label="Déplacer « ${escHtml(titreOrdre(k.key))} »" aria-describedby="ordre-aide"
          title="Glisser pour déplacer la carte">${ICONE_POIGNEE}</button>` : '';
  return `<div class="ck-tete">${poignee}
        <button class="ck-label ck-ouvrir" type="button" data-ouvrir="${escHtml(k.key)}">${titre}</button>
        <span class="ck-actions">
          ${badgeExemple()}
        </span>
      </div>${sql ? `
      <div class="ck-marque">${marquesSql(k)}</div>` : ''}
      <div id="body-${k.key}"></div>`;
}

/* Pose les cartes, dans l'ordre donné : un en-tête par section (sauf
   `opts.sections === false` — un tableau mêle des cartes de plusieurs
   onglets, le surtitre les situe), puis une `.card` par KPI. */
function poserCartes(board, kpis, opts) {
  const O = opts && typeof opts === 'object' ? opts : {};
  let lastSection = null;
  for (const k of kpis) {
    if (O.sections !== false && k.section && k.section !== lastSection) {
      const h = document.createElement('div');
      h.className = 'section-head';
      poserTitreDePartie(h, k.section);
      board.appendChild(h);
      lastSection = k.section;
    }
    const card = document.createElement('div');
    /* `carte-<type>` : la classe du type, préfixée. Le type nu servait de
       classe, et un type nommé comme un composant du core (`actions`,
       `segment`, `vue`…) en prenait le style. Le nu reste une version, le
       temps que les feuilles d'instance passent au préfixe (Migration). */
    card.className = `card carte-${k.type} ${k.type}`;
    // Sa clé, sur la carte : la retrouver, la ranger (setAttribute : le dataset n'est pas partout).
    card.setAttribute('data-cle', k.key);
    if (O.ordre === true) card.classList.add('ordonnable');
    const largeur = largeurCarte(k);
    if (largeur) card.setAttribute('data-largeur', String(largeur));
    card.innerHTML = gabaritCarte(k, O);
    // Du même nom que sa partie, qu'elle ouvre : son nom ne se redit pas.
    if (O.sections !== false && redondante(k, kpis, largeur)) card.classList.add('nom-dit');
    board.appendChild(card);
  }
  alignerLesChiffres(board);
}

/* « Où finira l'année — une estimation », « Les retards (livraisons et
   factures) », « La semaine en cours : ventes, marge et retards de livraison » :
   le titre, puis, en petit, ce qui le précise. Un tiret entre parenthèses ne coupe rien, deux points ne coupent qu'un long
   titre ; le numéro cerclé ne se lit pas, l'ordre de la page le dit. */
function titreDecoupe(texte) {
  const t = String(texte).replace(/^[\u2460-\u2473\u2776-\u277f]\s*/, '');
  const m = (t.length > 56 && /^(\S[^():—–]{4,40}?)\s+:\s+(\S.*)$/.exec(t))
    || /^(\S[^()]{2,}?)\s+[—–]\s+(\S.*)$/.exec(t) || /^(\S[^()]{2,}?)\s+\(([^()]{12,})\)$/.exec(t);
  return m ? [m[1], m[2]] : [t, ''];
}
function poserTitreDePartie(h, texte) {
  h.setAttribute('data-partie', String(texte));   // le nom entier : ce que lit poserSurtitres
  poserTitreDecoupe(h, texte);
}
function poserTitreDecoupe(h, texte) {
  const [titre, suite] = titreDecoupe(texte).map(espacesLiees);
  h.textContent = titre;
  if (!suite) return;
  for (const [classe, mots] of [['lecteur-seul', ' — '], ['section-suite', suite]]) {
    const el = document.createElement('span');
    el.className = classe;
    el.textContent = mots;
    h.appendChild(el);
  }
}

// La seule carte d'une partie, dont le nom commence par le titre de cette partie ; ou la première, sur toute la ligne, au même nom.
function redondante(k, kpis, largeur) {
  const siennes = k.section ? kpis.filter((x) => x.section === k.section) : [];
  if (siennes[0] !== k) return false;
  const nu = (t) => String(t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ').trim();
  const partie = nu(titreDecoupe(k.section)[0]);
  return partie.length > 2 && (siennes.length === 1 ? `${nu(k.title)} `.startsWith(`${partie} `) : largeur === 12 && nu(k.title) === partie);
}

/* UNE LIGNE DE CARTES VA D'UN BORD À L'AUTRE. PURE : `cartes` =
   [{large, chiffre}], dans leur ordre → leurs largeurs, en douzièmes.
   — à côté d'un graphique ou d'un tableau, c'est lui qui prend le blanc ;
   — des chiffres seuls se partagent la ligne : un, deux, trois ou quatre ;
   — à partir de cinq, ils se rangent par quatre ou par trois, selon ce qui
     laisse le moins de blanc, et gardent les mêmes colonnes ;
   — un chiffre resté seul sous deux autres les rejoint. */
function lignesPleines(cartes) {
  const larges = cartes.map((c) => c.large);
  const lignes = [];
  let place = 0;
  larges.forEach((l, i) => {
    if (!lignes.length || place + l > 12) { lignes.push([]); place = 0; }
    lignes[lignes.length - 1].push(i);
    place += l;
  });
  const chiffres = (ligne) => ligne.every((i) => cartes[i].chiffre);
  lignes.forEach((ligne, r) => {
    const reste = 12 - ligne.reduce((s, i) => s + cartes[i].large, 0);
    if (reste <= 0) return;
    if (!chiffres(ligne)) {
      const autres = ligne.filter((i) => !cartes[i].chiffre);
      autres.forEach((i, n) => { larges[i] += Math.floor(reste / autres.length) + (n < reste % autres.length ? 1 : 0); });
      return;
    }
    let debut = r;
    while (debut > 0 && chiffres(lignes[debut - 1])) debut -= 1;
    const suite = lignes.slice(debut, r + 1).flat();
    if (debut === r) {
      if (12 % ligne.length === 0) ligne.forEach((i) => { larges[i] = 12 / ligne.length; });
    } else if (suite.every((i) => cartes[i].large === 3)) {
      const blanc = (c) => (c - (suite.length % c)) % c;
      if (blanc(3) < blanc(4)) suite.forEach((i) => { larges[i] = 4; });
    } else if (ligne.length === 1 && lignes[r - 1].length === 2) {
      [...lignes[r - 1], ...ligne].forEach((i) => { larges[i] = 4; });
    } else if (12 % ligne.length === 0) ligne.forEach((i) => { larges[i] = 12 / ligne.length; });
  });
  return larges;
}

// Pose ces largeurs (`--etendue`, style.css) sur les cartes d'une page, partie par partie.
function remplirLesLignes(board) {
  const enfants = Array.from(board.children || []);
  const cartes = enfants.filter((c) => c.classList && c.classList.contains('card') && c.style);
  for (const c of cartes) { c.removeAttribute('data-etendue'); if (c.style.removeProperty) c.style.removeProperty('--etendue'); }
  if (typeof getComputedStyle !== 'function' || !window.matchMedia || !window.matchMedia('(min-width: 761px)').matches) return;
  const large = (c) => {
    const st = getComputedStyle(c);
    const m = /span\s+(\d+)/.exec(`${(st && st.gridColumnStart) || ''} ${(st && st.gridColumnEnd) || ''}`);
    return m ? Number(m[1]) : 0;
  };
  let partie = [];
  const finir = () => {
    const lues = partie.map((c) => ({ large: large(c), chiffre: EST_UN_CHIFFRE(c) }));
    if (lues.length && lues.every((x) => x.large > 0 && x.large <= 12)) {
      lignesPleines(lues).forEach((l, i) => {
        if (l === lues[i].large) return;
        partie[i].setAttribute('data-etendue', String(l));
        partie[i].style.setProperty('--etendue', String(l));
      });
    }
    partie = [];
  };
  for (const c of enfants) {
    if (!cartes.includes(c)) finir();
    else if (c.style.display !== 'none') partie.push(c);
  }
  finir();
}

/* Dans une rangée faite seulement de chiffres, les valeurs s'alignent, que
   leur nom tienne sur une ligne ou sur trois : la carte partage ses étages
   avec ses voisines (style.css, `.card.aligne`) — le nom et le chiffre, et,
   si l'une d'elles les porte, le nom de sa partie et ses pastilles. Une
   rangée qui mêle un tableau ou un graphique garde les siens. Les rangées se
   lisent sur la page posée, et se relisent quand la fenêtre change de grille. */
const EST_UN_CHIFFRE = (c) => c.classList.contains('scalar') || c.classList.contains('jauge');
const ETAGES = ['surtitre', 'ck-tete', 'ck-marque'];   // le dernier, sans nom, est le corps
function etageDe(el) {
  const i = ETAGES.findIndex((nom) => el.classList && el.classList.contains(nom));
  return i < 0 ? ETAGES.length : i;
}
function partagerLesEtages(rangee) {
  const morceaux = rangee.flatMap((c) => Array.from(c.children || []));
  const etages = [...new Set(morceaux.map(etageDe))].sort((a, b) => a - b);
  for (const m of morceaux) if (m.style) m.style.gridRow = String(etages.indexOf(etageDe(m)) + 1);
  for (const c of rangee) {
    if (c.style && c.style.setProperty) c.style.setProperty('--etages', String(etages.length));
    c.classList.add('aligne');
  }
}
function alignerLesChiffres(board) {
  if (!board || typeof board.querySelectorAll !== 'function') return;
  remplirLesLignes(board);
  const cartes = Array.from(board.querySelectorAll('.card')).filter((c) => c.parentNode === board);
  for (const c of cartes) c.classList.remove('aligne');
  const rangees = new Map();
  for (const c of cartes) {
    if (typeof c.offsetTop !== 'number' || !c.offsetParent) continue;
    if (!rangees.has(c.offsetTop)) rangees.set(c.offsetTop, []);
    rangees.get(c.offsetTop).push(c);
  }
  for (const r of rangees.values()) if (r.length > 1 && r.every(EST_UN_CHIFFRE)) partagerLesEtages(r);
}
if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
  for (const requete of ['(min-width: 1280px)', '(min-width: 1101px)', '(min-width: 761px)', '(min-width: 641px)']) {
    const large = window.matchMedia(requete);
    if (large && typeof large.addEventListener === 'function') {
      large.addEventListener('change', () => alignerLesChiffres(document.querySelector('#board')));
    }
  }
}

/* Branche les cartes posées : le libellé ouvre le panneau du chiffre, et
   d'un chiffre seul (une jauge en est un) la carte entière — sauf sur ce qui
   a déjà un effet, ou quand on y choisit du texte. `opts.tableau` : le tableau d'où elles
   viennent (« Retirer de ce tableau »). */
const PAS_LA_CARTE = 'a, button, input, select, textarea, label, details, [data-gokpi]';
function brancherCartes(board, opts) {
  const O = opts && typeof opts === 'object' ? opts : {};
  const ouvrir = (b) => ouvrirKpi(b.getAttribute('data-ouvrir'), { tableau: O.tableau });
  board.querySelectorAll('[data-ouvrir]').forEach((b) => { b.onclick = () => ouvrir(b); });
  board.querySelectorAll('.card.scalar, .card.jauge').forEach((carte) => {
    const titre = carte.querySelector('[data-ouvrir]');
    if (!titre) return;
    carte.onclick = (e) => {
      const sur = e && e.target;
      if (texteChoisi() || (sur && typeof sur.closest === 'function' && sur.closest(PAS_LA_CARTE))) return null;
      // Le focus part du libellé : fermé, le panneau l'y rend.
      if (typeof titre.focus === 'function') titre.focus({ preventScroll: true });
      return ouvrir(titre);
    };
  });
  // Le panneau resté ouvert suit la page reposée : sa carte, son tableau.
  if (!_panneauKpi) return;
  marquerCarteOuverte(_panneauKpi.cle);
  _panneauKpi.tableau = O.tableau || null;
  poserRetraitTableau(_panneauKpi);
}

/* Charge les cartes, séquencées par 3 pour ménager la base, tant que la
   page `cle` reste ouverte. `live` : vrai pour un onglet vivant (toutes ses
   cartes en ?refresh=1 — leur fenêtre glissante rendrait le cache
   trompeur), ou une fonction qui le dit carte par carte (dans un tableau,
   une carte garde la nature de son onglet). Les cartes vivantes se
   rejouent toutes les deux minutes tant que la page reste à l'écran.
   Chaque appel est une nouvelle pose : celle d'avant — la même page
   re-posée après un geste, sans showTab — s'arrête, minuteur compris. */
let _seqChargement = 0;

function chargerKpis(kpis, cle, live) {
  const seq = ++_seqChargement;
  if (liveTimer) { clearInterval(liveTimer); liveTimer = null; }
  const vif = typeof live === 'function' ? live : () => !!live;
  const charger = (liste) => (async () => {
    const queue = [...liste];
    const workers = Array.from({ length: 3 }, async () => {
      while (queue.length && currentTab === cle && seq === _seqChargement) {
        const k = queue.shift();
        await loadKpi(k, !!vif(k));
      }
    });
    await Promise.all(workers);
  })();
  const premier = charger(kpis);
  const vivants = kpis.filter((k) => vif(k));
  if (vivants.length) {
    liveTimer = setInterval(() => {
      if (currentTab !== cle) { clearInterval(liveTimer); liveTimer = null; return; }
      charger(vivants);
    }, LIVE_REFRESH_MS);
  }
  return premier;
}

/* Les KPI des cartes d'un tableau : dédoublonnées (les identifiants d'une
   carte — #body-KEY — sont globaux), dans l'ordre, celles que la page
   connaît (un module, puis un KPI en SQL). Une clé que la page ne connaît
   pas — un KPI écrit depuis son chargement — ne se pose pas. */
function kpisDesCartes(cartes) {
  const kpis = [];
  for (const cle of Array.isArray(cartes) ? cartes : []) {
    if (typeof cle !== 'string' || kpis.some((k) => k.key === cle)) continue;
    const k = kpiParCle(cle);
    if (k) kpis.push(k);
  }
  return kpis;
}

/* Le plateau d'un tableau ou de Mon espace, sous un en-tête déjà posé : la
   bouton de période, les cartes, leurs gestes, le marquage « à recalculer »,
   le surtitre de section et « À regarder » (sous garde : un confort), puis
   le chargement. `opts` : `{tableau}` sur un tableau, `{ordre}` ce que la
   page a lu de Mon espace ou du tableau, pour le ranger. → les KPI posés. */
function poserPlateau(board, cle, cartes, opts) {
  const kpis = kpisDesCartes(cartes);
  /* La période : un bouton seulement si une carte de la page la SUIT (un
     module périodique ou mensuel, un KPI en SQL qui la suit), comme sur un
     onglet ; sinon, une phrase le dit (periodeNoterAucune). Une carte que
     le registre ne déclarait pas et dont la charge la suit le pose encore à
     son arrivée (periodeAssurerBarre). */
  if (periodeUtile(kpis)) periodePoserBarre(board);
  else if (kpis.length) periodeNoterAucune(board, cle);
  // Ranger les cartes : `opts.ordre`, ce que la page a lu de Mon espace ou du tableau (ordreOffert).
  const ordre = ordreOffert(cle, opts && opts.ordre, kpis);
  poserCartes(board, kpis, Object.assign({}, opts, { sections: false, ordre: !!ordre }));
  // Une clé servie que la page ne connaît pas (un KPI écrit depuis son chargement) se compte.
  const inconnues = new Set((Array.isArray(cartes) ? cartes : []).filter((c) => typeof c === 'string')).size - kpis.length;
  if (inconnues > 0) {
    const note = document.createElement('p');
    note.className = 'vue-doux tdb-plein tdb-inconnues';
    note.textContent = inconnues > 1
      ? `${inconnues} cartes viennent d’être ajoutées : rechargez la page pour les voir.`
      : '1 carte vient d’être ajoutée : rechargez la page pour la voir.';
    board.appendChild(note);
  }
  brancherCartes(board, opts);
  if (ordre) brancherOrdre(board, ordre);
  marquerPerimees();
  try {
    poserSurtitres(board);
    poserAregarder(board);
  } catch (e) { console.warn('habillage du cockpit :', e); }
  chargerKpis(kpis, cle, (k) => LIVE_TABS.includes(k.tab));
  return kpis;
}

async function pollRefresh() {
  const st = await jget('/api/refresh/status');
  const el = $('#refresh-status');
  if (st.running) {
    el.textContent = `recalcul : ${st.done} sur ${st.total}…`;
    setTimeout(pollRefresh, 1500);
  } else if (st.total > 0) {
    el.textContent = st.errors.length ? `terminé, ${st.errors.length} erreur${st.errors.length > 1 ? 's' : ''}` : 'à jour ✓';
    if (currentTab) showTab(currentTab);
    setTimeout(() => { el.textContent = ''; }, 6000);
  }
}

function fmtDt(iso) {
  if (!iso) return '—';
  return `${iso.slice(8, 10)}/${iso.slice(5, 7)} ${iso.slice(11, 16)}`;
}

/* Les cartes MÉTIER de l'instance vivent dans web/cartes/, un fichier par
   domaine (docs/method/methode.md, § 6), avec les feuilles qui les habillent :
   le core ne style que ce qu'il rend. Le serveur les liste, le châssis les
   charge ici, dans l'ordre, AVANT le premier rendu — chaque script s'enregistre
   lui-même par registerCard, chaque feuille arrive après celle du core et après
   instance.css. Un fichier cassé se dit en console et ne prive pas les autres
   domaines de leurs cartes. */
function chargerCartes(fichiers) {
  return (fichiers || []).reduce((suite, f) => suite.then(() => new Promise((ok) => {
    const feuille = /\.css$/.test(f);
    const el = document.createElement(feuille ? 'link' : 'script');
    if (feuille) { el.rel = 'stylesheet'; el.href = `/static/cartes/${f}`; }
    else el.src = `/static/cartes/${f}`;
    el.onload = ok;
    el.onerror = () => { console.warn(`cartes/${f} : chargement en échec`); ok(); };
    document.head.appendChild(el);
  })), Promise.resolve());
}

async function init() {
  /* Un lien d'activation (`/#activer=<code>`) : le code quitte l'adresse
     AVANT tout le reste — le menu, la moindre requête — et ne vit plus
     qu'en mémoire (_codeActivation). Un lien collé plus tard dans cet
     onglet recharge la page, pour repasser ici. */
  const activation = codeActivation();
  if (activation !== null) {
    _codeActivation = activation;
    effacerFragment();
  }
  /* Le lien d'ouverture (`/#ouverture=<code>`), de même : le code du
     premier compte quitte l'adresse avant toute requête. */
  const ouverture = activation === null ? codeOuverture() : null;
  if (ouverture !== null) {
    _codeOuverture = ouverture;
    effacerFragment();
  }
  if (typeof window.addEventListener === 'function') window.addEventListener('hashchange', suivreUnLienDActivation);
  // L'apparence choisie, si le <head> ne l'a pas posée (theme.js) : avant tout
  // rendu. Sans choix rangé (« Auto »), rien ne s'efface : un `data-theme`
  // posé par le script de tête d'une instance (sa propre clé) reste.
  if (apparenceLue() !== 'auto') appliquerApparence(apparenceLue());
  // Un menu ouvert suit son déclencheur quand la page défile ou que la fenêtre change.
  if (typeof window.addEventListener === 'function') {
    window.addEventListener('resize', replacerPopover);
    window.addEventListener('scroll', replacerPopover, true);
  }
  // Le menu AVANT la première requête : sans lui, la page resterait nue
  // pendant l'attente de /api/meta (et, avant, montrait l'en-tête d'instance).
  try { poserBarreProvisoire(); } catch (e) { console.warn('barre :', e); }
  /* L'écran pour choisir son mot de passe, AVANT /api/meta — qui
     répondrait 401, ou ouvrirait le cockpit de celui dont le navigateur
     porte déjà la session. */
  if (activation !== null) {
    const attente = document.querySelector('.pilule-attente span');
    if (attente) attente.textContent = 'activation du compte';
    await afficherActivation();
    return;
  }
  /* L'écran du premier compte, par le lien d'ouverture : AVANT /api/meta,
     qui répondrait 401. */
  if (ouverture !== null) {
    const attente = document.querySelector('.pilule-attente span');
    if (attente) attente.textContent = 'premier compte';
    await afficherOuverture();
    return;
  }
  try {
    META = await jget('/api/meta');
  } catch (e) {
    /* 401 : les comptes sont la porte et personne n'est entré — le
       formulaire de connexion, pas un message d'échec. */
    if (e.status === 401) {
      const attente = document.querySelector('.pilule-attente span');
      if (attente) attente.textContent = 'connexion requise';
      await afficherConnexion();
      return;
    }
    // Un refus de licence a déjà posé son écran (jget) : rien d'autre à dire.
    if (e.licence) return;
    /* Le message d'échec est celui de `bootErrorHtml` (une application peut
       poser le sien). Le menu, lui, cesse de dire « chargement… » — un état d'attente qui
       ne bouge plus est un mensonge. */
    const attente = document.querySelector('.pilule-attente span');
    if (attente) attente.textContent = 'démarrage impossible';
    montrerBarre();
    $('#board').innerHTML = bootErrorHtml(e);
    return;
  }
  /* La licence arrête le cockpit : l'écran de licence, et rien
     d'autre — ni navigation, ni bandeaux, ni crochets d'instance, ni page
     d'arrivée : chacun appellerait une route que le serveur refuse (402).
     L'écran ne lit que META.licence, META.compte et META.demo. */
  if (licenceBloquee()) {
    afficherLicenceBloquee(META.licence);
    return;
  }
  await chargerCartes(META.cartes);
  // Les graphiques prennent la police et l'encre de la page — puis se repeignent une fois les polices là.
  appliquerDefautsGraphes();
  quandLesPolicesSontLa();
  const line = $('#ctx-line');
  // Le badge s'affiche : un droit invisible se contourne, un droit affiché
  // s'assume. Ce que vous voyez est borné par les GRANTS de ce badge — ou,
  // avec un compte, par ceux du profil du compte.
  const R = META.badge || {};
  const identite = META.compte?.email || R.identite;
  line.textContent =
    `base : ${META.ctx.db_name} · synchro prod : ${fmtDt(META.syncs?.[MAIN_SYNC_KEY])}`
    + ` · cache : ${fmtDt(META.ctx.calcule_le)}`
    + ` · données fiables jusqu'au ${META.ctx.cutoff}`
    + (identite ? ` · ${identite}` : '')
    + (R.incoherences?.length ? ' ⚠' : '')
    + (META.load_errors.length ? ` · ⚠ ${erreursDuRegistre(META.load_errors.length)}` : '');
  line.title = 'Dernière synchronisation réussie, par source :\n'
    + Object.entries(META.syncs || {}).map(([s, d]) => `  ${s} : ${fmtDt(d)}`).join('\n')
    + '\nPour savoir de quand date un chiffre, cliquez sur son titre.'
    + (R.badge ? `\n\nVous voyez ce que votre profil a le droit de voir (utilisateur de la base : ${R.badge}).`
        + (R.incoherences?.length ? '\n⚠ ' + R.incoherences.join('\n⚠ ') : '') : '');
  if (META.load_errors.length) console.warn('Erreurs au chargement du registre :', META.load_errors);
  // Un lien [data-gokpi] mène au KPI cité, où qu'il soit — carte flottante,
  // cellule de tableau, texte de constat. Délégué une fois plutôt que rebranché
  // à chaque rendu : sinon un libellé de KPI dans un tableau reste inerte.
  document.addEventListener('click', (e) => {
    const a = e.target.closest('[data-gokpi]');
    if (!a) return;
    e.preventDefault();
    ouvrirKpi(a.dataset.gokpi);
  });
  // Le bandeau vit HORS de #board : showTab() vide le board à chaque navigation,
  // et un voyant qui disparaît quand on change d'onglet ne prévient personne.
  const nav = $('#tabs');
  if (!$('#voyant-cache')) {
    const v = document.createElement('div');
    v.id = 'voyant-cache';
    v.className = 'voyant-cache';
    v.hidden = true;
    nav.insertAdjacentElement('afterend', v);
  }
  // Le bandeau de licence : après la santé, avant le voyant — la
  // date d'arrêt du cockpit passe avant le confort de développement.
  if (!$('#bandeau-licence')) {
    const l = document.createElement('div');
    l.id = 'bandeau-licence';
    l.className = 'bandeau-licence';
    l.hidden = true;
    nav.insertAdjacentElement('afterend', l);
  }
  // Le bandeau de santé passe DEVANT le voyant de cache : données périmées
  // d'abord, confort de développement ensuite.
  if (!$('#bandeau-sante')) {
    const b = document.createElement('div');
    b.id = 'bandeau-sante';
    b.className = 'bandeau-sante';
    b.hidden = true;
    nav.insertAdjacentElement('afterend', b);
  }
  majBandeauSante();
  try { majBandeauLicence(); } catch (_e) { /* le bandeau n'est pas vital : l'arrêt a son écran */ }
  try { majCarteInvitations(); } catch (_e) { /* la carte n'est qu'une proposition : le relevé la reprend */ }
  setInterval(async () => {
    // L'écran de licence posé, son propre tour relit /api/meta (suivreLicenceArretee).
    if (_licenceArret) return;
    try {
      const m = await jget('/api/meta');
      /* La licence d'abord : une clé arrivée à son terme, ou révoquée,
         pendant que l'écran reste ouvert arrête le cockpit à ce tour — pas
         au rechargement (le serveur refuse déjà ses données) ; le mois de
         grâce qui commence se dit dans le bandeau. */
      if (m && m.licence && m.licence.bloque === true) { signalerLicenceBloquee(m.licence); return; }
      META.sante = m.sante;
      majBandeauSante();
      META.licence = m.licence;
      try { majBandeauLicence(); } catch (_e) { /* le bandeau n'est pas vital */ }
      // Les KPI en SQL aussi : écrit par le MCP, retiré, ou plus prouvé sous
      // ce profil, un KPI entre dans ⌘K (ou en sort) sans rechargement.
      META.kpis_sql = m.kpis_sql;
      _indexRech = null;
      // Les tableaux et Mon espace aussi : un tableau partagé ailleurs entre
      // dans le menu, un supprimé en sort ; une carte épinglée par l'agent
      // change le libellé de son menu.
      META.tableaux = m.tableaux;
      META.espace = m.espace;
      try { majEntreeTableaux(); majEntreeEspace(); majBoutonsEspace(); } catch (_e) { /* un confort */ }
      try { majNombreDemandes(m.demandes); } catch (_e) { /* un confort */ }
      // Le calendrier aussi : au changement de mois, les raccourcis glissent.
      try { majPeriodes(m); } catch (_e) { /* la période se relira au rechargement */ }
    } catch (e) {
      /* La session a été fermée pendant que la page était ouverte (compte
         désactivé, mot de passe changé ailleurs, jeton révoqué) : on
         recharge, et init() pose le formulaire de connexion. Le reste des
         échecs est une re-vérification silencieuse. */
      if (e && e.status === 401) location.reload();
    }
  }, SANTE_RECHECK_MS);
  chargerVoyant();
  construireNavigation(nav);
  /* Le recalcul complet : un refus (403 — il est réservé aux superadmins) comme un refroidissement (200 {status}) se DISENT dans
     #refresh-status, jamais une promesse rejetée sans un mot. */
  $('#refresh-all').onclick = async () => {
    const statut = $('#refresh-status');
    const dire = (texte) => { if (statut) statut.textContent = texte; };
    try {
      const res = await jfetch('/api/refresh', { method: 'POST' });
      if (res.status === 401) { location.reload(); return; }
      if (!res.ok) { dire(erreurDe(res)); return; }
      const etat = String((res.data && res.data.status) || '');
      if (etat && etat !== 'lancé' && etat !== 'déjà en cours') { dire(etat); return; }
      await pollRefresh();
    } catch (e) {
      if (e && e.status === 401) { location.reload(); return; }
      dire((e && e.erreur) || SERVEUR_MUET);
    }
  };
  $('#sql-console').onclick = openSqlConsole;
  $('#pres-mode').onclick = openPresentation;
  /* Branchements propres à l'application (boutons d'en-tête, etc.) : comme
     les lignes ci-dessus, ils ne s'exécutent qu'une fois META chargé. */
  try { construireBarre(); } catch (e) { console.warn('barre de confiance :', e); }
  for (const hook of INIT_HOOKS) hook();
  /* L'atterrissage : Mon espace quand il porte une carte, sinon le premier
     onglet — le hash, s'il est posé, prime (pageDeDepart). */
  if (typeof window.addEventListener === 'function') window.addEventListener('hashchange', suivreLeHash);
  const depart = pageDeDepart();
  if (depart === null) {
    /* Aucune carte à montrer : la page le DIT, elle ne se vide pas en
       silence — et elle ne plante pas sur un onglet absent. Trois cas, que
       la mesure des droits distingue : elle a échoué, et personne ne sait
       ce que ce profil lit ; le cockpit n'a encore AUCUNE carte (rien de
       masqué, rien sans sources) — une instance qui vient d'être mise en
       ligne, avant son premier tableau — ; ou des cartes existent, que ce
       profil ne lit pas. */
    const V = META.visibilite || {};
    const aucune = !V.erreur && !(Number(V.masques) > 0) && !(Number(V.sans_sources) > 0);
    $('#board').innerHTML = aucune
      ? `<div class="tab-note" style="grid-column: span 12"><div class="tab-note-texte">
      <strong>Ce cockpit n’a pas encore de tableau.</strong>
      Construisez le premier avec votre IA, sur vos données. Quand il est prêt, demandez-lui de le mettre dans le
      cockpit : il s’affichera ici. Pour connecter Claude, ouvrez le menu de votre compte, puis « Mon compte » et
      « Claude ».</div></div>`
      : `<div class="tab-note" style="grid-column: span 12"><div class="tab-note-texte">
      ${V.erreur
        ? `<strong>Vos cartes ne s’affichent pas pour l’instant.</strong> Vos droits n’ont pas pu être vérifiés. ${RECHARGER}`
        : `<strong>Votre profil n’a accès à aucune carte${V.profil ? ` (${escHtml(V.profil)})` : ''}.</strong>
      Vous voyez ce que permettent les droits de votre profil. Un superadmin peut les élargir.${offreDAcces({ status: 403 }, '')}`
      }</div></div>`;
    brancherAcces($('#board'));
  } else {
    showTab(depart);
  }
}

/* ═══════════════════════════════════════════════════════════════════════
   LA NAVIGATION — des questions, pas des codes

   Six entrées au maximum, nommées par la QUESTION à laquelle elles
   répondent. Une entrée qui regroupe plusieurs onglets ouvre un sous-menu ;
   une entrée qui n'en porte qu'un est un lien direct.

   L'instance déclare le regroupement (`/api/meta` → `portes`) ; le châssis
   ne décide de rien — nommer une entrée décide de ce que le BI répond, ce
   n'est pas au moteur de le faire. Sans `portes`, on retombe sur la liste
   plate des onglets : une instance qui n'a pas encore regroupé continue de
   fonctionner exactement comme avant.

   Contrainte tenue : `showTab` surligne l'onglet courant via
   `nav a[data-tab]`. Les liens gardent donc cet attribut, y compris dans un
   sous-menu, et l'entrée parente se surligne avec eux.
   ═══════════════════════════════════════════════════════════════════════ */



/* ── LES MENUS — ouverts au clic, placés contre les bords ────────────────
   Un menu (le compte, la période) et une bulle se PLACENT : position fixe
   calculée depuis leur déclencheur, du côté où ils tiennent — sous, sinon
   au-dessus ; à droite, sinon à gauche — puis bornés à la fenêtre. Placés
   en CSS seulement, ils seraient coupés au bord de l'écran, et par le menu
   qui défile. Sans mesure possible (un navigateur sans
   getBoundingClientRect, les tests), la position de la feuille de style
   reste le repli.

   La même requête que la feuille (style.css, « LE MENU ») dit si le menu
   est posé à gauche de la page ; ailleurs, un bouton l'ouvre. */
const REQUETE_RAIL = '(min-width: 1024px) and (min-height: 600px)';
const MARGE_POPOVER = 8;
let _popOuvert = null;
let _replacement = 0;

function enRail() {
  try {
    return !!(typeof window !== 'undefined' && window.matchMedia && window.matchMedia(REQUETE_RAIL).matches);
  } catch (_e) { return false; }
}

/* Le calcul, PUR : où poser un panneau de `taille` {largeur, hauteur} près
   d'une `cible` (le rectangle de son déclencheur), dans une `vue`
   {largeur, hauteur, marge}. `prefs` : `cote` 'bas' | 'haut' | 'droite' |
   'gauche' (le côté voulu), `aligne` 'debut' | 'fin' (le bord du
   déclencheur suivi), `ecart` (px entre les deux). Le côté voulu cède
   s'il manque de place ET que l'autre en offre plus ; le panneau est
   ensuite borné à la fenêtre, et `maxHauteur` / `maxLargeur` disent ce
   qui tient (il défile au-delà). → {top, left, cote, maxHauteur, maxLargeur} */
function calculerPlacement(cible, taille, vue, prefs) {
  const P = prefs || {};
  const marge = typeof vue.marge === 'number' ? vue.marge : MARGE_POPOVER;
  const ecart = typeof P.ecart === 'number' ? P.ecart : 6;
  const W = vue.largeur;
  const H = vue.hauteur;
  const maxLargeur = Math.max(0, W - 2 * marge);
  const w = Math.min(taille.largeur, maxLargeur);
  const borne = (v, min, max) => Math.max(min, Math.min(v, Math.max(min, max)));
  let cote = ['bas', 'haut', 'droite', 'gauche'].includes(P.cote) ? P.cote : 'bas';
  let top;
  let left;
  let maxHauteur = Math.max(0, H - 2 * marge);
  if (cote === 'bas' || cote === 'haut') {
    const dessous = H - marge - (cible.bottom + ecart);
    const dessus = cible.top - ecart - marge;
    if (cote === 'bas' && taille.hauteur > dessous && dessus > dessous) cote = 'haut';
    else if (cote === 'haut' && taille.hauteur > dessus && dessous > dessus) cote = 'bas';
    maxHauteur = Math.max(0, Math.min(maxHauteur, cote === 'bas' ? dessous : dessus));
    const h = Math.min(taille.hauteur, maxHauteur);
    top = cote === 'bas' ? cible.bottom + ecart : cible.top - ecart - h;
    left = borne(P.aligne === 'debut' ? cible.left : cible.right - w, marge, W - marge - w);
  } else {
    const aDroite = W - marge - (cible.right + ecart);
    const aGauche = cible.left - ecart - marge;
    if (cote === 'droite' && w > aDroite && aGauche > aDroite) cote = 'gauche';
    else if (cote === 'gauche' && w > aGauche && aDroite > aGauche) cote = 'droite';
    left = borne(cote === 'droite' ? cible.right + ecart : cible.left - ecart - w, marge, W - marge - w);
    const h = Math.min(taille.hauteur, maxHauteur);
    top = borne(P.aligne === 'fin' ? cible.bottom - h : cible.top, marge, H - marge - h);
  }
  return { top: Math.round(top), left: Math.round(left), cote,
    maxHauteur: Math.round(maxHauteur), maxLargeur: Math.round(maxLargeur) };
}

function libererPopover(panneau) {
  if (!panneau || !panneau.classList) return;
  panneau.classList.remove('pop-place');
  if (panneau.style) for (const p of ['top', 'left', 'maxHeight', 'maxWidth']) panneau.style[p] = '';
  if (typeof panneau.removeAttribute === 'function') panneau.removeAttribute('data-cote');
}

/* Pose `panneau` (déjà affiché) près de `declencheur`. `prefs` : un objet,
   ou une fonction qui le rend (le côté dépend de la fenêtre) ; null : la
   feuille le place seule (la période, au bas d'un téléphone). Un panneau
   dans le flux ne se place pas. → le placement, ou null. */
function placerPopover(declencheur, panneau, prefs) {
  if (!declencheur || !panneau || typeof declencheur.getBoundingClientRect !== 'function'
      || typeof panneau.getBoundingClientRect !== 'function' || typeof window === 'undefined'
      || typeof window.innerWidth !== 'number' || typeof getComputedStyle !== 'function') return null;
  libererPopover(panneau);
  const P = typeof prefs === 'function' ? prefs() : prefs;
  if (P === null) return null;
  try {
    if (getComputedStyle(panneau).position === 'static') return null;
  } catch (_e) { return null; }
  panneau.classList.add('pop-place');
  panneau.style.top = '0px';
  panneau.style.left = '0px';
  const r = panneau.getBoundingClientRect();
  const pl = calculerPlacement(declencheur.getBoundingClientRect(),
    { largeur: r.width, hauteur: Math.max(r.height, panneau.scrollHeight || 0) },
    { largeur: window.innerWidth, hauteur: window.innerHeight, marge: MARGE_POPOVER }, P);
  panneau.style.top = `${pl.top}px`;
  panneau.style.left = `${pl.left}px`;
  panneau.style.maxHeight = `${pl.maxHauteur}px`;
  panneau.style.maxWidth = `${pl.maxLargeur}px`;
  panneau.setAttribute('data-cote', pl.cote);
  return pl;
}

/* Ouvre ou ferme le menu d'un hôte `.a-pop` : un seul ouvert à la fois. */
function basculerPopover(hote, bouton, panneau, prefs) {
  const deja = hote.classList.contains('pop-ouvert');
  fermerPopovers();
  if (!deja) {
    hote.classList.add('pop-ouvert');
    _popOuvert = { hote, bouton, panneau, prefs };
    placerPopover(bouton, panneau, prefs);
  }
  bouton.setAttribute('aria-expanded', String(!deja));
}

function fermerPopovers() {
  document.querySelectorAll('.pop-ouvert').forEach((e) => e.classList.remove('pop-ouvert'));
  document.querySelectorAll('.pop-place').forEach(libererPopover);
  if (_popOuvert && _popOuvert.bouton && typeof _popOuvert.bouton.setAttribute === 'function') {
    _popOuvert.bouton.setAttribute('aria-expanded', 'false');
  }
  _popOuvert = null;
}
document.addEventListener('click', (e) => {
  if (!e.target.closest('.a-pop')) fermerPopovers();
});
/* Échap ferme le menu ouvert et, si le focus était dedans, le rend à son
   déclencheur : laissé sur un bouton du menu, désormais caché, le focus
   repartait d'un élément invisible au Tab suivant. Rien d'ouvert : le menu
   d'une petite fenêtre se referme. */
document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape') return;
  const O = _popOuvert;
  const actif = typeof document !== 'undefined' ? document.activeElement : null;
  const dedans = !!(O && O.panneau && actif && typeof O.panneau.contains === 'function'
    && O.panneau.contains(actif));
  fermerPopovers();
  if (dedans && O.bouton && typeof O.bouton.focus === 'function') O.bouton.focus();
  if (!O) fermerMenu();
});

/* La page défile, la fenêtre change de taille : le menu ouvert suit son
   déclencheur (au plus une fois par image) — et se ferme quand celui-ci
   sort de l'écran. Un défilement DANS le menu ne le déplace pas. Branché
   par init(), jamais au chargement. */
function replacerPopover(ev) {
  const O = _popOuvert;
  if (!O || _replacement) return;
  const cible = ev && ev.target;
  // Seul un élément peut être DANS le menu : la cible d'un `resize` est la
  // fenêtre, celle d'un défilement de page le document — `contains(window)`
  // lèverait, et le menu ne suivrait plus son bouton.
  if (cible && cible.nodeType === 1 && O.panneau && typeof O.panneau.contains === 'function'
      && O.panneau.contains(cible)) return;
  const suivre = () => {
    _replacement = 0;
    if (_popOuvert !== O || !O.panneau || typeof O.bouton.getBoundingClientRect !== 'function') return;
    const r = O.bouton.getBoundingClientRect();
    if (r.bottom < 0 || r.top > window.innerHeight || (r.width === 0 && r.height === 0)) { fermerPopovers(); return; }
    placerPopover(O.bouton, O.panneau, O.prefs);
  };
  if (typeof requestAnimationFrame === 'function') _replacement = requestAnimationFrame(suivre);
  else suivre();
}

/* La bulle de la fraîcheur : la feuille l'affiche au survol et au focus, le
   script la place au-dessus de sa ligne. */
function brancherBulle(hote) {
  if (!hote || typeof hote.addEventListener !== 'function') return;
  const placer = () => {
    const bulle = typeof hote.querySelector === 'function' ? hote.querySelector('.bulle') : null;
    if (bulle) placerPopover(hote, bulle, { cote: 'haut', aligne: 'debut', ecart: 8 });
  };
  hote.addEventListener('mouseenter', placer);
  hote.addEventListener('focusin', placer);
}

/* ── LES ICÔNES DE LA NAVIGATION ──────────────────────────────────────────
   Un jeu de pictogrammes au trait, en `currentColor` (la couleur vient de
   l'encre du lien, donc des jetons), aux noms GÉNÉRIQUES : aucun ne dit
   un métier, quelques-uns disent un secteur. Dessins d'après Lucide
   (`LICENCES.md`). L'instance les choisit dans `.doctrine.json`, clé
   `icones` : {clé d'onglet ou de porte : nom} ; une entrée sans icône
   déclarée — ou d'un nom inconnu — prend le pictogramme neutre. Une
   instance qui veut un dessin à elle l'enregistre : registerIcone(nom,
   '<path …/>'), depuis web/app.js. */
const ICONES_NAV = {
  defaut: '<rect width="14" height="14" x="5" y="5" rx="4"/>',
  tendance: '<path d="M22 7 13.5 15.5 8.5 10.5 2 17"/><path d="M16 7h6v6"/>',
  barres: '<path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="M18 17V9"/><path d="M13 17V5"/><path d="M8 17v-3"/>',
  camembert: '<path d="M21.21 15.89A10 10 0 1 1 8 2.83"/><path d="M22 12A10 10 0 0 0 12 2v10z"/>',
  equipe: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/>'
    + '<path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
  personne: '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
  paquet: '<path d="m7.5 4.27 9 5.15"/><path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8'
    + 'a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/>',
  portefeuille: '<path d="M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2'
    + 'a1 1 0 0 0-1-1"/><path d="M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4"/>',
  euro: '<path d="M4 10h12"/><path d="M4 14h9"/><path d="M19 6a7.7 7.7 0 0 0-5.2-2A7.9 7.9 0 0 0 6 12c0 4.4 3.5 8 7.8 8'
    + ' 2 0 3.8-.8 5.2-2"/>',
  banque: '<path d="M3 22h18"/><path d="M6 18v-7"/><path d="M10 18v-7"/><path d="M14 18v-7"/><path d="M18 18v-7"/>'
    + '<path d="M12 2 20 7H4z"/>',
  panier: '<circle cx="8" cy="21" r="1"/><circle cx="19" cy="21" r="1"/><path d="M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2'
    + ' 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12"/>',
  calendrier: '<path d="M8 2v4"/><path d="M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/>',
  horloge: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  cible: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  boussole: '<circle cx="12" cy="12" r="10"/><path d="m16.24 7.76-2.12 6.36-6.36 2.12 2.12-6.36z"/>',
  drapeau: '<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><path d="M4 22v-7"/>',
  entrepot: '<path d="M22 8.35V20a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V8.35A2 2 0 0 1 3.26 6.5l8-3.2a2 2 0 0 1 1.48 0l8 3.2'
    + 'A2 2 0 0 1 22 8.35Z"/><path d="M6 18h12"/><path d="M6 14h12"/><path d="M6 10h12v12H6z"/>',
  document: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/>'
    + '<path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>',
  liste: '<path d="M8 6h13"/><path d="M8 12h13"/><path d="M8 18h13"/><path d="M3 6h.01"/><path d="M3 12h.01"/>'
    + '<path d="M3 18h.01"/>',
  etapes: '<path d="m3 17 2 2 4-4"/><path d="m3 7 2 2 4-4"/><path d="M13 6h8"/><path d="M13 12h8"/><path d="M13 18h8"/>',
  grille: '<rect width="7" height="7" x="3" y="3" rx="1"/><rect width="7" height="7" x="14" y="3" rx="1"/>'
    + '<rect width="7" height="7" x="14" y="14" rx="1"/><rect width="7" height="7" x="3" y="14" rx="1"/>',
  base: '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14a9 3 0 0 0 18 0V5"/><path d="M3 12a9 3 0 0 0 18 0"/>',
  alerte: '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4"/>'
    + '<path d="M12 17h.01"/>',
  bouclier: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
  etoile: '<path d="M12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26z"/>',
  epingle: '<path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12'
    + 'a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8'
    + 'a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/>',
  maison: '<path d="M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8"/><path d="M3 10a2 2 0 0 1 .71-1.53l7-6a2 2 0 0 1 2.58 0'
    + 'l7 6A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  reglages: '<path d="M21 4h-7"/><path d="M10 4H3"/><path d="M21 12h-9"/><path d="M8 12H3"/><path d="M21 20h-5"/>'
    + '<path d="M12 20H3"/><path d="M14 2v4"/><path d="M8 10v4"/><path d="M16 18v4"/>',
  carte: '<path d="M14.1 5.55a2 2 0 0 0 1.79 0l3.66-1.83A1 1 0 0 1 21 4.62v12.76a1 1 0 0 1-.55.9l-4.55 2.27'
    + 'a2 2 0 0 1-1.79 0l-4.21-2.1a2 2 0 0 0-1.79 0l-3.66 1.83A1 1 0 0 1 3 19.38V6.62a1 1 0 0 1 .55-.9l4.55-2.27'
    + 'a2 2 0 0 1 1.79 0z"/><path d="M15 5.76v15"/><path d="M9 3.24v15"/>',
  ustensiles: '<path d="M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2"/><path d="M7 2v20"/>'
    + '<path d="M21 15V2a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2h3Zm0 0v7"/>',
  outil: '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91'
    + 'a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94z"/>',
  camion: '<path d="M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2"/><path d="M15 18H9"/>'
    + '<path d="M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.62l-3.48-4.35A1 1 0 0 0 17.52 8H14"/>'
    + '<circle cx="17" cy="18" r="2"/><circle cx="7" cy="18" r="2"/>',
  magasin: '<path d="M3 9 4.5 4h15L21 9"/><path d="M3 9h18v1.5a3 3 0 0 1-6 0 3 3 0 0 1-6 0 3 3 0 0 1-6 0z"/>'
    + '<path d="M5 13.5V21h14v-7.5"/><path d="M10 21v-5h4v5"/>',
  usine: '<path d="M2 20a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8l-7 5V8l-7 5V4a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z"/>'
    + '<path d="M17 18h1"/><path d="M12 18h1"/><path d="M7 18h1"/>',
  sante: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
  ecole: '<path d="M22 10 12 5 2 10l10 5z"/><path d="M6 12v5c3 3 9 3 12 0v-5"/>',
  batiment: '<rect width="16" height="20" x="4" y="2" rx="2"/><path d="M9 22v-4h6v4"/><path d="M8 6h.01"/>'
    + '<path d="M16 6h.01"/><path d="M12 6h.01"/><path d="M12 10h.01"/><path d="M12 14h.01"/><path d="M16 10h.01"/>'
    + '<path d="M16 14h.01"/><path d="M8 10h.01"/><path d="M8 14h.01"/>',
  telephone: '<rect width="14" height="20" x="5" y="2" rx="2"/><path d="M12 18h.01"/>',
  message: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  eclair: '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>',
  feuille: '<path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.48 19 2c1 2 2 4.18 2 8 0 5.5-4.78 10-10 10Z"/>'
    + '<path d="M2 21c0-3 1.85-5.36 5.08-6C9.5 14.52 12 13 13 12"/>',
};
// Les pages du châssis ont leur dessin.
const ICONES_VUES = { espace: 'etoile', doctrine: 'boussole', demandes: 'message' };
const NOM_ICONE = /^[a-z0-9_-]{1,32}$/;

function registerIcone(nom, dessin) {
  if (typeof nom === 'string' && NOM_ICONE.test(nom) && typeof dessin === 'string' && dessin.trim()) {
    ICONES_NAV[nom] = dessin;
  }
}

// Le pictogramme `nom` en SVG ; un nom inconnu prend le pictogramme neutre.
function svgIcone(nom) {
  const dessin = Object.prototype.hasOwnProperty.call(ICONES_NAV, nom) ? ICONES_NAV[nom] : ICONES_NAV.defaut;
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"'
    + ` stroke-linejoin="round" aria-hidden="true" focusable="false">${dessin}</svg>`;
}

// Les pictogrammes du châssis lui-même (le menu, la période) : au même trait, hors du jeu proposé à l'instance.
const ICONES_CHASSIS = {
  chercher: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
  menu: '<path d="M4 6h16"/><path d="M4 12h16"/><path d="M4 18h16"/>',
  fermer: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  points: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  coche: '<path d="M20 6 9 17l-5-5"/>',
  gauche: '<path d="m15 18-6-6 6-6"/>',
  droite: '<path d="m9 18 6-6-6-6"/>',
  bas: '<path d="m6 9 6 6 6-6"/>',
};

function svgChassis(nom) {
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"'
    + ` stroke-linejoin="round" aria-hidden="true" focusable="false">${ICONES_CHASSIS[nom] || ''}</svg>`;
}

// Un bouton d'une seule icône : `nom` se lit à l'écran, `libelle` à l'oreille.
function boutonIcone(classe, nom, libelle, geste) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = classe;
  b.innerHTML = svgChassis(nom);
  b.setAttribute('aria-label', libelle);
  b.onclick = geste;
  return b;
}

// L'icône déclarée pour une clé d'onglet ou de porte (`/api/meta` → `icones`), ou null.
function iconeDe(cle) {
  const I = META && META.icones && typeof META.icones === 'object' ? META.icones : {};
  return typeof I[cle] === 'string' && NOM_ICONE.test(I[cle]) ? I[cle] : null;
}

/* Pose l'icône dans une entrée du menu : un <span> APRÈS le libellé
   (le texte de l'entrée reste son libellé, l'en-tête de page et les
   lecteurs d'écran le lisent tel quel), que la feuille remet en tête. */
function avecIcone(el, nom) {
  if (!el || typeof el.appendChild !== 'function') return el;
  const ic = document.createElement('span');
  ic.className = 'ic-nav';
  ic.setAttribute('aria-hidden', 'true');
  ic.innerHTML = svgIcone(nom || 'defaut');
  el.appendChild(ic);
  return el;
}

/* ── L'EN-TÊTE DE PAGE — le nom de l'onglet et sa question ───────────────
   Au-dessus du plateau, hors de #board (le plateau ne porte que des
   cartes). Calculé depuis META, pas lu dans le menu : le titre est celui
   que le menu AFFICHE — la porte quand elle mène seule à l'onglet,
   l'onglet sinon, sa porte en fil d'Ariane —, la question celle de
   l'onglet s'il en déclare une, sinon celle de sa porte. Une page du
   châssis et un tableau portent leur propre titre : l'en-tête s'efface. */
function enTeteDePage(cle) {
  if (!META || vueActive(cle) || estTableau(cle)) return null;
  const tab = (META.tabs || []).find((t) => t.key === cle);
  if (!tab) return null;
  const connus = new Set((META.tabs || []).map((t) => t.key));
  const porte = (META.portes || []).find((p) => Array.isArray(p.tabs) && p.tabs.includes(cle));
  const seule = porte && porte.tabs.filter((k) => connus.has(k)).length === 1;
  const texte = (v) => (typeof v === 'string' ? v : '');
  return {
    titre: texte(seule ? (porte.label || tab.label) : tab.label),
    fil: porte && !seule ? texte(porte.label) : '',
    question: texte(tab.question) || (porte ? texte(porte.question) : ''),
  };
}

// Pose l'en-tête (vide et caché) juste avant le plateau ; idempotent.
function poserEnTetePage() {
  const deja = $('#page-tete');
  if (deja) return deja;
  const board = $('#board');
  if (!board || !board.parentNode) return null;
  const tete = document.createElement('div');
  tete.setAttribute('id', 'page-tete');
  tete.className = 'page-tete';
  tete.hidden = true;
  const texte = document.createElement('div');
  texte.className = 'page-tete-texte';
  // Le titre d'un onglet est le h1 de sa page, comme celui de Mon espace ou de l'Administration.
  // Sous lui, une ligne : la question de la page, puis « Guide de lecture » (poserGuide).
  const sous = document.createElement('div');
  sous.className = 'page-sous';
  for (const [balise, classe, ou] of [['p', 'page-fil', texte], ['h1', 'page-titre', texte], ['p', 'page-question', sous]]) {
    const el = document.createElement(balise);
    el.className = classe;
    ou.appendChild(el);
  }
  const guide = document.createElement('button');
  guide.type = 'button';
  guide.className = 'page-guide';
  guide.textContent = 'Guide de lecture';
  guide.hidden = true;
  sous.appendChild(guide);
  texte.appendChild(sous);
  const outils = document.createElement('div');
  outils.className = 'page-outils';
  tete.appendChild(texte);
  tete.appendChild(outils);
  board.parentNode.insertBefore(tete, board);
  return tete;
}

function majEnTetePage(cle) {
  const tete = $('#page-tete');
  if (!tete) return;
  const E = enTeteDePage(cle);
  tete.hidden = !E;
  // Ce qui commandait la page d'avant (sa période) part avec elle.
  const outils = tete.querySelector('.page-outils');
  for (const x of Array.from(outils ? outils.children : [])) x.remove();
  const guide = tete.querySelector('.page-guide');
  if (guide) guide.hidden = true;
  if (!E) return;
  for (const [classe, valeur] of [['page-fil', E.fil], ['page-titre', E.titre], ['page-question', E.question]]) {
    const el = tete.querySelector(`.${classe}`);
    if (el) el.textContent = valeur;
  }
}

/* ── LA MARQUE — le sous-titre du menu, le logo de la connexion ──────────
   La coquille (index.html) porte la marque : son logo (une image, ou le
   monogramme), son nom. Le menu lui ajoute un sous-titre (« Cockpit de
   pilotage »), sauf si la coquille en porte déjà un — même vide : c'est
   son choix. Les écrans plein cadre (connexion, activation, premier
   compte) la portent aussi : le logo et le nom passent en propriétés de
   <body>, que la feuille lit (#connexion::before / ::after) — aucun de
   ces écrans n'a à la connaître, et aucune adresse de logo ne s'écrit
   dans le core. */
const SOUS_TITRE_MARQUE = 'Cockpit de pilotage';

function poserMarque(marque) {
  if (!marque || typeof marque.querySelector !== 'function') return;
  const h1 = marque.querySelector('h1');
  if (h1 && !marque.querySelector('.marque-sous-titre') && typeof h1.insertAdjacentElement === 'function') {
    const st = document.createElement('p');
    st.className = 'marque-sous-titre';
    st.textContent = SOUS_TITRE_MARQUE;
    h1.insertAdjacentElement('afterend', st);
  }
  const corps = document.body;
  if (!corps || !corps.style || typeof corps.style.setProperty !== 'function') return;
  // Une chaîne CSS : guillemets et barres obliques échappés, aucun retour à la ligne.
  const chaine = (t) => `"${String(t).replace(/[\\"]/g, '\\$&').replace(/[\n\r\f]+/g, ' ')}"`;
  const logo = marque.querySelector('.logo');
  if (logo && String(logo.tagName || '').toLowerCase() === 'img') {
    const src = logo.currentSrc || logo.src || logo.getAttribute('src');
    if (src) {
      corps.style.setProperty('--marque-logo', `url(${chaine(src)})`);
      corps.classList.add('marque-image');
    }
  } else if (logo) {
    const mono = String(logo.textContent || '').trim().slice(0, 2);
    if (mono) {
      corps.style.setProperty('--marque-mono', chaine(mono));
      corps.classList.add('marque-mono');
    }
  }
  const nom = h1 ? String(h1.textContent || '').replace(/\s+/g, ' ').trim() : '';
  if (nom) {
    corps.style.setProperty('--marque-nom', chaine(nom));
    corps.classList.add('marque-nom');
  }
}

/* ── L'APPARENCE — Auto (le système), Clair, Sombre ───────────────────────
   Un confort du lecteur, par navigateur : `doctrine.theme` dans le
   stockage local ('light' ou 'dark' ; rien = le système). core/web/theme.js
   le pose sur <html data-theme> dans le <head>, avant le premier rendu —
   le serveur l'ajoute à une coquille qui ne le charge pas —, et init()
   le repose ici (filet). Le choix se fait dans le menu du compte ; il
   oublie les jetons et redessine les graphiques depuis leur charge
   (redessinerGraphes : ni requête, ni page rechargée, la position et les
   menus restent). Le sélecteur ne s'offre que si l'instance déclare son
   sombre sous `[data-theme="dark"]` (instance.css migré) : sans quoi
   « Sombre » ne ferait rien. */
const THEME_CLE = 'doctrine.theme';
const APPARENCES = [
  ['auto', 'Auto', 'Suivre le réglage du système'],
  ['light', 'Clair', 'Toujours clair'],
  ['dark', 'Sombre', 'Toujours sombre'],
];

function apparenceLue() {
  try {
    const t = typeof localStorage !== 'undefined' && localStorage ? localStorage.getItem(THEME_CLE) : null;
    return t === 'light' || t === 'dark' ? t : 'auto';
  } catch (_e) { return 'auto'; }
}

function appliquerApparence(choix) {
  const racine = typeof document !== 'undefined' ? document.documentElement : null;
  if (!racine || typeof racine.setAttribute !== 'function') return;
  if (choix === 'light' || choix === 'dark') racine.setAttribute('data-theme', choix);
  else if (typeof racine.removeAttribute === 'function') racine.removeAttribute('data-theme');
}

function poserApparence(choix) {
  const c = APPARENCES.some(([k]) => k === choix) ? choix : 'auto';
  try {
    if (c === 'auto') localStorage.removeItem(THEME_CLE);
    else localStorage.setItem(THEME_CLE, c);
  } catch (_e) { /* stockage refusé (navigation privée) : le choix vaut pour cette page */ }
  appliquerApparence(c);
  majBoutonsApparence(c);
  rafraichirTheme();
}

// Les couleurs des graphiques sont figées à leur rendu : on relit les jetons, puis on redessine.
function rafraichirTheme() {
  oublierJetons();
  appliquerDefautsGraphes();
  redessinerGraphes();
}

/* Le système change (le soir, le sombre) : en Auto, la page suit ; sous
   un choix explicite, rien ne bouge — on oublie seulement les jetons. */
function quandLeSystemeChange() {
  if (apparenceLue() === 'auto') rafraichirTheme();
  else oublierJetons();
}

/* L'instance déclare-t-elle son sombre FORCÉ sous `[data-theme="dark"]` ?
   Ses feuilles le disent — pas celle du core, dont les règles sombres ne
   touchent que l'encre des ombres. Un sélecteur qui ne nomme que
   `data-theme="light"` (le bloc du système, `:root:not(…)`, ou la ligne
   `color-scheme: light`) ne suffit pas : « Sombre » n'y changerait rien.
   Une feuille d'une autre origine (une police) ne se lit pas : on la
   passe. Sans feuilles à lire, on ne sait pas : on propose. */
const SOMBRE_FORCE_RX = /\[data-theme=(["']?)dark\1\]/;

function apparenceSupportee() {
  const feuilles = typeof document !== 'undefined' ? document.styleSheets : null;
  if (!feuilles || typeof feuilles.length !== 'number') return true;
  const porte = (regles, n = 0) => {
    if (!regles || n > 4) return false;
    for (let i = 0; i < regles.length; i++) {
      const r = regles[i];
      if (r && typeof r.selectorText === 'string' && SOMBRE_FORCE_RX.test(r.selectorText)) return true;
      if (r && r.cssRules && porte(r.cssRules, n + 1)) return true;
    }
    return false;
  };
  for (let i = 0; i < feuilles.length; i++) {
    const f = feuilles[i];
    if (!f || (typeof f.href === 'string' && f.href.includes('/static/core/'))) continue;
    let regles = null;
    try { regles = f.cssRules; } catch (_e) { continue; }
    if (porte(regles)) return true;
  }
  return false;
}

/* Le segment Auto · Clair · Sombre, pour le menu du compte : un libellé
   sur sa ligne, puis le segment sur toute la largeur — chaque bouton une
   part égale, le mot seul : un dessin de plus le couperait. */
function blocApparence() {
  const bloc = document.createElement('div');
  bloc.className = 'apparence';
  bloc.setAttribute('role', 'group');
  bloc.setAttribute('aria-label', 'Apparence');
  const lab = document.createElement('span');
  lab.className = 'apparence-lab';
  lab.textContent = 'Apparence';
  const seg = document.createElement('span');
  seg.className = 'apparence-seg';
  const choix = apparenceLue();
  for (const [k, libelle, titre] of APPARENCES) {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = libelle;
    b.title = titre;
    b.setAttribute('data-apparence', k);
    b.setAttribute('aria-pressed', String(k === choix));
    // Le menu reste ouvert : on voit le changement, on peut en essayer un autre.
    b.onclick = (ev) => { if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation(); poserApparence(k); };
    seg.appendChild(b);
  }
  bloc.appendChild(lab);
  bloc.appendChild(seg);
  return bloc;
}

function majBoutonsApparence(choix) {
  document.querySelectorAll('.apparence-seg button').forEach((b) => {
    b.setAttribute('aria-pressed', String(b.getAttribute('data-apparence') === choix));
  });
}

/* Les défauts des graphiques : la police de la page (un canvas ne lit pas
   la feuille de style) et l'encre discrète des axes. Posés par init() et
   à chaque changement d'apparence ; un Chart sans `defaults` (un
   navigateur ancien, les tests) les ignore. */
function appliquerDefautsGraphes() {
  if (typeof Chart === 'undefined' || !Chart || !Chart.defaults) return;
  try {
    const J = jetons();
    if (Chart.defaults.font) Chart.defaults.font.family = J.police;
    Chart.defaults.color = J.muted;
    Chart.defaults.borderColor = J.grille;
  } catch (_e) { /* un confort : le graphe garde ses défauts */ }
}

/* Les rendus posés, retenus par renderPar : l'élément → ses arguments.
   Borné : au-delà, les éléments sortis de la page s'oublient, puis les
   plus anciens. */
const RENDUS_POSES = new Map();
const RENDUS_POSES_MAX = 400;

function retenirRendu(el, args) {
  if (!el || typeof el !== 'object') return;
  RENDUS_POSES.delete(el);
  RENDUS_POSES.set(el, args);
  // Les rendus sortis de la page (les onglets quittés) s'oublient dès la
  // centaine : une page ouverte toute la journée ne garde pas leurs charges.
  if (RENDUS_POSES.size <= 100) return;
  for (const cle of RENDUS_POSES.keys()) if (cle.isConnected === false) RENDUS_POSES.delete(cle);
  while (RENDUS_POSES.size > RENDUS_POSES_MAX) RENDUS_POSES.delete(RENDUS_POSES.keys().next().value);
}

/* Redessine, depuis leur charge, les rendus encore à l'écran qui portent
   un graphique (le reste suit la feuille de style tout seul). Un rendu qui
   en contient un autre — les vues d'une carte — cède au plus intérieur :
   rejouer l'enveloppe rouvrirait sa première vue. */
function redessinerGraphes() {
  const vivants = [];
  for (const [el, args] of RENDUS_POSES) {
    if (el.isConnected === false) { RENDUS_POSES.delete(el); continue; }
    if (typeof el.querySelector === 'function' && el.querySelector('canvas')) vivants.push([el, args]);
  }
  for (const [el, args] of vivants) {
    if (vivants.some(([autre]) => autre !== el && typeof el.contains === 'function' && el.contains(autre))) continue;
    try {
      // Les arguments de renderPar, ou le rendu lui-même (un graphique en
      // SQL, les valeurs passées du panneau).
      if (typeof args === 'function') args();
      else renderPar.apply(null, args);
    } catch (e) { console.warn('redessin :', e); }
  }
}

/* Les polices arrivent après le premier dessin : les graphiques déjà
   posés se repeignent une fois, dans la police de la page. */
function quandLesPolicesSontLa() {
  try {
    const F = typeof document !== 'undefined' ? document.fonts : null;
    if (!F || !F.ready || typeof F.ready.then !== 'function') return;
    F.ready.then(() => {
      appliquerDefautsGraphes();
      for (const c of Object.values(charts)) {
        if (c && c.canvas && c.canvas.isConnected !== false && typeof c.update === 'function') {
          try { c.update('none'); } catch (_e) { /* un graphe détruit entre-temps */ }
        }
      }
    });
  } catch (_e) { /* un confort */ }
}

function lienOnglet(t) {
  const a = document.createElement('a');
  a.href = '#' + t.key;
  a.dataset.tab = t.key;
  a.textContent = t.label;
  a.onclick = (ev) => {
    ev.preventDefault();
    fermerPopovers();
    location.hash = t.key;
    showTab(t.key);
  };
  return a;
}

/* Les pages du châssis, dans leur groupe : Mon espace quand il porte une
   carte (espaceEnBarre), « Règles et cap », « Demandes ». Une clé réservée
   prise par un onglet d'instance cède sa place (voir VUES_RESERVEES) — et
   le dit. */
function entreesReservees() {
  const out = [];
  for (const v of VUES_RESERVEES) {
    // Une clé sans page n'a ni entrée ni page à céder : rien à dire.
    if (v.retiree) continue;
    if (META && META.vues && META.vues[v.cle] === true && ongletDInstance(v.cle)) {
      console.warn(`page « ${v.label} » : l’onglet d’instance « ${v.cle} » garde la clé #${v.cle}`);
    }
    // « Mon compte » et l'administration : le menu du compte les ouvre.
    if (v.horsNav) continue;
    if (v.cle === 'espace' ? espaceEnBarre() : vueActive(v.cle)) out.push(entreeReservee(v));
  }
  return out;
}

/* L'entrée d'une page du châssis dans le menu : son lien et son
   pictogramme, marqués comme posés par le châssis — un onglet d'instance de
   même clé n'est jamais elle. */
function entreeReservee(v) {
  const e = avecIcone(lienOnglet({ key: v.cle, label: v.label }), ICONES_VUES[v.cle]);
  if (e && e.dataset) e.dataset.chassis = '1';
  return v.cle === 'demandes' ? poserNombreDemandes(e) : e;
}

/* Mon espace se montre dans le menu quand il est servi ET porte une carte :
   vide, il n'est qu'une promesse — le geste d'épingler, sur chaque carte, y
   mène. */
function espaceEnBarre() {
  return espaceServi() && cartesEspace().length > 0;
}

/* Après un geste sur Mon espace, ou le tour de /api/meta : son entrée se
   pose en tête de « Votre BI » quand il gagne sa première carte, et s'en va
   quand il perd la dernière. construireNavigation ne tourne qu'une fois. */
function majEntreeEspace() {
  // Le menu pas encore construit : construireNavigation posera l'entrée.
  const groupe = META ? groupeNav('bi') : null;
  if (!groupe) return;
  // L'entrée que le châssis a posée, jamais l'onglet d'une instance qui
  // porterait la clé `espace` (celui-là garde sa place).
  const ancienne = Array.from(groupe.children).find((c) => c.dataset && c.dataset.chassis === '1'
    && c.dataset.tab === 'espace') || null;
  const voulue = espaceEnBarre();
  if (voulue && !ancienne) {
    const v = VUES_RESERVEES.find((x) => x.cle === 'espace');
    groupe.insertBefore(entreeReservee(v), groupe.querySelector('a'));
    marquerNavActive();
  } else if (!voulue && ancienne) {
    ancienne.remove();
  }
  majGroupesNav();
}

/* LE MENU EN GROUPES — « Vos chiffres » : les portes ou les onglets de
   l'instance, puis ses tableaux ; « Votre BI » : les pages du châssis. Une
   instance qui range ses portes (`groupe`) donne ses propres titres, dans
   l'ordre de ses portes ; ses tableaux ferment le dernier. Un groupe sans
   entrée ne montre pas son titre. */
const GROUPES_NAV = [['chiffres', 'Vos chiffres'], ['bi', 'Votre BI']];
const nomDuGroupe = (p) => (p && typeof p.groupe === 'string' ? p.groupe.trim() : '');
function groupesDuMenu(portes) {
  const noms = Array.from(new Set(portes.map(nomDuGroupe)));
  return [...(noms.length ? noms.map((nom, i) => (nom ? [`portes-${i + 1}`, nom] : GROUPES_NAV[0])) : [GROUPES_NAV[0]]),
    GROUPES_NAV[1]];
}

function groupeNav(cle) {
  return typeof document !== 'undefined' ? document.querySelector(`#tabs .nav-groupe[data-groupe="${cle}"]`) : null;
}

function majGroupesNav() {
  document.querySelectorAll('#tabs .nav-groupe').forEach((g) => { g.hidden = g.children.length < 2; });
}
// Le groupe qui porte « Tableaux » : le dernier de l'instance.
function groupeDesTableaux() {
  return typeof document !== 'undefined' ? document.querySelector('#tabs .nav-groupe[data-tableaux]') : null;
}

/* Les entrées vivent dans UNE liste (`.nav-entrees`), entre la marque et le
   compte : elle seule défile quand elle dépasse. */
function construireNavigation(nav) {
  const portes = META.portes || [];
  const parCle = {};
  for (const t of META.tabs) parCle[t.key] = t;
  const liste = document.createElement('div');
  liste.className = 'nav-entrees';
  const groupes = {};
  const titres = groupesDuMenu(portes);
  for (const [cle, titre] of titres) {
    const g = document.createElement('div');
    g.className = 'nav-groupe';
    g.setAttribute('data-groupe', cle);
    g.setAttribute('role', 'group');
    g.setAttribute('aria-labelledby', `nav-groupe-${cle}`);
    const t = document.createElement('p');
    t.className = 'nav-groupe-titre';
    t.setAttribute('id', `nav-groupe-${cle}`);
    t.textContent = titre;
    g.appendChild(t);
    liste.appendChild(g);
    groupes[cle] = g;
  }
  const dernier = groupes[titres[titres.length - 2][0]];
  dernier.setAttribute('data-tableaux', '');
  nav.appendChild(liste);

  if (!portes.length) {                       // repli : la liste plate
    // Les onglets d'un outil vivent au menu du compte, jamais ici —
    // même quand le lecteur ne voit aucune porte (/api/meta ne la sert pas).
    const outils = new Set((META.outils || []).flatMap((o) => (Array.isArray(o.tabs) ? o.tabs : [])));
    META.tabs.filter((t) => !outils.has(t.key))
      .forEach((t) => groupes.chiffres.appendChild(avecIcone(lienOnglet(t), iconeDe(t.key))));
  } else {
    const parNom = new Map(titres.slice(0, -1).map(([cle, nom]) => [cle === 'chiffres' ? '' : nom, groupes[cle]]));
    construirePortes((p) => parNom.get(nomDuGroupe(p)), portes, parCle);
  }
  const tableaux = entreeTableaux();
  if (tableaux) dernier.appendChild(tableaux);
  entreesReservees().forEach((a) => groupes.bi.appendChild(a));
  majGroupesNav();
  // Avant la première page : les portes que le lecteur a dépliées (showTab ajoute celle de la page).
  _portesDepliees = new Set(portesRetenues());
  majPortes();
}

/* « Tableaux » — une porte de plus, qui se déplie comme les autres : les
   tableaux que le lecteur lit (officiels, partagés, les siens), chacun avec
   sa portée. Chaque lien est un `<a data-tab="tdb-<id>">` (lienOnglet : son
   titre, venu de la base, passe par textContent). Aucun tableau : aucune
   entrée — Mon espace dit comment en composer un —, sauf quand la mesure
   des droits en a retenu (`tableaux_mesure`) : la porte le dit alors
   (TABLEAUX_RETENUS), jamais « rien » sans réserve. */
const PORTE_TABLEAUX = '@tableaux';
const QUESTION_TABLEAUX = 'Des cartes réunies sous un titre : les tableaux officiels, les partagés, les vôtres';

// Des tableaux retenus faute de verdict, selon la liste que la page connaît.
function tableauxRetenus() { return !!(META && META.tableaux_mesure === 'indisponible'); }

function entreeTableaux() {
  const liste = tableauxDeMeta();
  const retenus = tableauxRetenus();
  if (!liste.length && !retenus) return null;
  const P = porteDepliable(PORTE_TABLEAUX, 'nav-porte-tableaux', 'Tableaux', 'grille', QUESTION_TABLEAUX);
  P.enveloppe.classList.add('porte-tableaux');
  for (const t of liste) {
    const cle = cleDeTableau(t.id);
    const a = lienOnglet({ key: cle, label: t.titre || `Tableau n° ${t.id}` });
    const badge = document.createElement('span');
    // Un officiel suspendu le reste — il n'engage pas, son badge le dit.
    const suspendu = t.portee === 'officiel' && !t.engage;
    badge.className = `badge-etat badge-portee badge-portee-${suspendu ? 'suspendu' : t.portee}`;
    badge.textContent = suspendu ? 'Officiel · suspendu' : LIBELLES_PORTEES[t.portee];
    a.appendChild(badge);
    P.menu.appendChild(a);
    // Le tableau de la page ouverte, composé à l'instant : sa porte se déplie sur lui.
    if (cle === currentTab && !_porteDesOnglets.has(cle)) _portesDepliees.add(PORTE_TABLEAUX);
    _porteDesOnglets.set(cle, PORTE_TABLEAUX);
  }
  if (retenus) {
    const note = document.createElement('p');
    note.className = 'porte-note';
    note.textContent = TABLEAUX_RETENUS;
    P.menu.appendChild(note);
  }
  return P.enveloppe;
}

/* Après init (un tableau composé, renommé, supprimé ; le tour de
   /api/meta) : l'entrée se refait EN PLACE, en fin de groupe.
   construireNavigation ne tourne qu'une fois. */
function majEntreeTableaux() {
  const groupe = META ? groupeDesTableaux() : null;
  if (!groupe) return;
  const ancienne = groupe.querySelector('.porte-tableaux');
  const neuve = entreeTableaux();
  if (neuve) groupe.insertBefore(neuve, ancienne);
  if (ancienne) ancienne.remove();
  majGroupesNav();
  majPortes();
  marquerNavActive();
}

// La page ouverte se surligne dans le menu (et sa porte avec elle).
/* L'entrée de la page ouverte : la classe pour l'œil, `aria-current` pour
   un lecteur d'écran — sans lui, rien ne dit quelle page est ouverte. */
function marquerLiensNav(tabKey) {
  document.querySelectorAll('nav a').forEach((a) => {
    const actif = a.dataset.tab === tabKey;
    a.classList.toggle('active', actif);
    if (actif) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });
}

function marquerNavActive() {
  marquerLiensNav(currentTab);
  marquerPorteActive();
}

/* ── LES PORTES QUI SE DÉPLIENT ───────────────────────────────────────────
   Une porte qui regroupe porte un BOUTON — `aria-expanded`, `aria-controls`
   vers le groupe de ses onglets — : un clic, Entrée ou Espace la déplie ou
   la replie. Toutes dépliées, les portes feraient un menu plus haut que
   l'écran.

   La porte de la page ouverte est dépliée ; les autres sont repliées — leur
   nom et leur icône —, sauf celles que le lecteur a dépliées lui-même : ce
   choix se retient dans le navigateur (`doctrine.portes` : les portes
   dépliées à la main ; une porte repliée à la main en sort), lu et écrit
   sous garde — sans stockage, la page marche et le choix vaut pour elle.
   Changer de page déplie toujours la porte de la nouvelle page ; repliée à
   la main, la porte de la page ouverte le reste jusque-là. L'état se lit
   dans `aria-expanded` — la feuille ne lit que lui. */
const PORTES_CLE = 'doctrine.portes';
const PORTES_RETENUES_MAX = 24;
let _portesRetenues = null;          // les portes dépliées à la main, lues une fois
let _portesDepliees = new Set();     // les portes dépliées maintenant
let _pagePortes;                     // la page pour laquelle l'état s'est posé
const _porteDesOnglets = new Map();  // un onglet → la porte qui le regroupe

function portesRetenues() {
  if (_portesRetenues) return _portesRetenues;
  _portesRetenues = new Set();
  try {
    const brut = typeof localStorage !== 'undefined' && localStorage ? localStorage.getItem(PORTES_CLE) : null;
    const lu = brut ? JSON.parse(brut) : null;
    if (Array.isArray(lu)) {
      for (const k of lu.slice(0, PORTES_RETENUES_MAX)) {
        if (typeof k === 'string' && k && k.length <= 64) _portesRetenues.add(k);
      }
    }
  } catch (_e) { /* stockage refusé ou illisible : aucune porte retenue */ }
  return _portesRetenues;
}

function retenirPortes() {
  try {
    localStorage.setItem(PORTES_CLE, JSON.stringify(Array.from(portesRetenues()).slice(0, PORTES_RETENUES_MAX)));
  } catch (_e) { /* stockage refusé (navigation privée) : le choix vaut pour cette page */ }
}

// L'état des portes posé sur leurs boutons.
function majPortes() {
  document.querySelectorAll('#tabs .porte[data-porte]').forEach((p) => {
    const b = p.querySelector('.porte-btn');
    if (b) b.setAttribute('aria-expanded', String(_portesDepliees.has(p.getAttribute('data-porte'))));
  });
}

// Le geste du lecteur : la porte se déplie ou se replie, et le navigateur le retient.
function basculerPorte(cle) {
  if (_portesDepliees.has(cle)) { _portesDepliees.delete(cle); portesRetenues().delete(cle); }
  else { _portesDepliees.add(cle); portesRetenues().add(cle); }
  retenirPortes();
  majPortes();
}

/* Une page s'ouvre (showTab, une page du menu) : la porte de la nouvelle
   page se déplie, les autres reprennent le choix du lecteur. La même page
   rouverte (un sous-onglet) ne défait rien. */
function suivrePortes(cle) {
  if (cle !== _pagePortes) {
    _pagePortes = cle;
    const porte = _porteDesOnglets.get(cle) || null;
    _portesDepliees = new Set(portesRetenues());
    if (porte) _portesDepliees.add(porte);
  }
  majPortes();
  montrerEntree();
}

/* L'entrée de la page ouverte se montre quand la liste défile — la liste
   seule bouge, jamais la page. */
function montrerEntree() {
  const liste = typeof document !== 'undefined' ? document.querySelector('#tabs .nav-entrees') : null;
  const a = liste ? liste.querySelector('a.active') : null;
  if (!a || typeof a.getBoundingClientRect !== 'function') return;
  const r = a.getBoundingClientRect();
  const b = liste.getBoundingClientRect();
  if (!r.height || !b.height) return;
  if (r.top < b.top) liste.scrollTop -= Math.ceil(b.top - r.top) + 8;
  else if (r.bottom > b.bottom) liste.scrollTop += Math.ceil(r.bottom - b.bottom) + 8;
}

/* Une porte qui regroupe : le bouton qui la déplie — son nom, son icône, son
   chevron — et le groupe de ses liens (`role="group"`), qui porte le nom de
   la porte lui-même. → {enveloppe, menu}. */
function porteDepliable(cle, id, nom, icone, question) {
  const enveloppe = document.createElement('span');
  enveloppe.className = 'porte';
  enveloppe.setAttribute('data-porte', cle);
  const bouton = document.createElement('button');
  bouton.type = 'button';
  bouton.className = 'porte-btn';
  bouton.textContent = nom;
  const chevron = document.createElement('span');
  chevron.className = 'porte-chev';
  chevron.setAttribute('aria-hidden', 'true');
  bouton.appendChild(chevron);
  avecIcone(bouton, icone);
  if (question) bouton.title = question;
  bouton.setAttribute('aria-controls', id);
  bouton.setAttribute('aria-expanded', 'false');
  bouton.onclick = () => basculerPorte(cle);
  const menu = document.createElement('div');
  menu.className = 'porte-menu';
  menu.setAttribute('id', id);
  menu.setAttribute('role', 'group');
  menu.setAttribute('aria-label', nom);
  enveloppe.appendChild(bouton);
  enveloppe.appendChild(menu);
  return { enveloppe, menu };
}

// `groupeDe` : une porte → le groupe du menu où elle se pose.
function construirePortes(groupeDe, portes, parCle) {
  portes.forEach((p, i) => {
    const onglets = (p.tabs || []).map((k) => parCle[k]).filter(Boolean);
    if (!onglets.length) return;

    if (onglets.length === 1) {               // une porte, un onglet : lien direct
      const a = lienOnglet(onglets[0]);
      a.textContent = p.label || onglets[0].label;
      avecIcone(a, iconeDe(p.key) || iconeDe(onglets[0].key));
      if (p.question) a.title = p.question;
      groupeDe(p).appendChild(a);
      return;
    }

    const cle = String(p.key || `porte-${i}`);
    const P = porteDepliable(cle, `nav-porte-${i}`, String(p.label || ''), iconeDe(p.key), p.question);
    onglets.forEach((t) => {
      P.menu.appendChild(lienOnglet(t));
      _porteDesOnglets.set(t.key, cle);
    });
    groupeDe(p).appendChild(P.enveloppe);
  });
}

/* L'entrée parente se surligne quand un de ses onglets est ouvert : sans
   ça, un onglet atteint par un sous-menu n'a plus de repère visible dans la
   navigation — on ne sait plus où on est. */
function marquerPorteActive() {
  document.querySelectorAll('.porte').forEach((p) => {
    p.classList.toggle('active', !!p.querySelector('a.active'));
  });
}



function ilYA(iso) {
  if (!iso) return null;
  const d = new Date(String(iso).replace(' ', 'T'));
  if (Number.isNaN(+d)) return null;
  const min = Math.round((Date.now() - d) / 60000);
  if (min < 1) return 'à l\u2019instant';
  if (min < 60) return `il y a ${min} min`;
  const h = Math.round(min / 60);
  if (h < 48) return `il y a ${h} h`;
  return `il y a ${Math.round(h / 24)} j`;
}

const SVG_FRAICHEUR = `<svg viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <path d="M14 8a6 6 0 1 1-1.76-4.24M14 2v4h-4" stroke="currentColor"
        stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`;

/* Ce que dit la fraîcheur, au bas du menu : `texte` (la date de la synchro,
   ou la démonstration) et `bulle` (son explication, en HTML), `alerte`,
   `demo`. `unknown` compte comme une raison de ne pas rassurer : la ligne
   dit la fraîcheur, et on ne sait pas si elle est fraîche. */
function fraicheurDite() {
  if (META.demo === true) {
    return { demo: true, alerte: false, texte: 'Démonstration, chiffres inventés',
      bulle: `Les chiffres de ce cockpit sont <b>inventés</b>, à l’échelle de
        l’entreprise, pour montrer ce qu’il contiendra. Chacun est
        marqué « Exemple ». Les vrais les remplacent dès que vos outils sont connectés.` };
  }
  const S = META.syncs || {};
  const brut = S[MAIN_SYNC_KEY];
  const relatif = ilYA(brut);
  const alerte = !!(META.sante && META.sante.level !== 'ok' && META.sante.level !== undefined);
  const cause = alerte && META.sante.level === 'unknown' ? SANTE_INCONNUE
    : 'La synchronisation est en échec : les chiffres ne bougent plus';
  return { demo: false, alerte,
    texte: brut ? `Mis à jour le ${fmtDt(brut).replace(' ', ' à ')}` : 'Date de mise à jour inconnue',
    bulle: `${relatif ? `Dernière synchronisation <b>${relatif}</b>. ` : ''}
        Données jusqu’au <b>${escHtml(dateCompte(META.ctx?.cutoff))}</b>.
        ${alerte ? `<br>⚠ ${cause}.` : ''}` };
}

/* Le menu se pose AVANT la première donnée.

   L'en-tête d'instance n'est pas une interface : c'est une RÉSERVE DE
   PIÈCES (la marque, les boutons propres à l'application) que le châssis
   déménage dans son menu. La feuille du core le masque dès le premier
   rendu, et cette fonction pose immédiatement la vraie barre : la marque,
   et une ligne d'attente à la place de la fraîcheur. Rien ici ne lit META —
   c'est la condition pour que ça tourne avant elle.

   Idempotente : `construireBarre()` la rappelle et reprend ce qu'elle a
   posé, elle ne recrée rien. */
function poserBarreProvisoire() {
  const nav = $('#tabs');
  if (!nav || !nav.parentNode || document.body.classList.contains('barre-cockpit')) return;
  const tete = document.createElement('div');
  tete.className = 'nav-tete';
  const rangee = document.createElement('div');
  rangee.className = 'nav-marque';
  const entete = document.querySelector('header');
  let nom = '';
  if (entete) {
    const marque = entete.querySelector('.brand') || entete.querySelector('h1');
    const h1 = entete.querySelector('h1');
    nom = h1 ? String(h1.textContent || '').trim() : '';
    if (marque) {
      const m = document.createElement('span');
      m.className = 'cockpit-marque';
      m.appendChild(marque);
      rangee.appendChild(m);
      try { poserMarque(marque); } catch (e) { console.warn('marque :', e); }
    }
    entete.hidden = true;
  }
  rangee.appendChild(boutonIcone('btn-fermer-menu', 'fermer', 'Fermer le menu', () => fermerMenu()));
  tete.appendChild(rangee);
  nav.insertBefore(tete, nav.firstChild);
  nav.setAttribute('aria-label', 'Pages');
  poserBarreHaut(nav, nom);
  poserEnTetePage();
  const zone = document.createElement('div');
  zone.className = 'cockpit-actions';
  const attente = document.createElement('span');
  attente.className = 'pilule-fraicheur pilule-attente';
  attente.innerHTML = `${SVG_FRAICHEUR}<span>chargement…</span>`;
  zone.appendChild(attente);
  nav.appendChild(zone);
  document.body.classList.add('barre-cockpit');
  /* Provisoire, le menu se tait un instant (`barre-provisoire`, la feuille
     le cache) : sans session, /api/meta répond 401 en quelques dizaines de
     millisecondes et l'écran de connexion le couvre — il ne doit pas
     paraître le temps d'un éclair avant lui. Une réponse plus lente le laisse
     paraître (la page n'est jamais nue plus de BARRE_DELAI_MS) ; le cockpit
     qui s'ouvre le montre aussitôt (construireBarre). Un minuteur, pas une
     animation : la feuille éteint les animations sous prefers-reduced-motion,
     et l'éclair reviendrait pour qui les a coupées. */
  document.body.classList.add('barre-provisoire');
  if (typeof setTimeout === 'function') setTimeout(montrerBarre, BARRE_DELAI_MS);
}

/* ── LA BARRE DU HAUT — une fenêtre étroite ou basse ──────────────────────
   Le menu y est rangé : un bouton l'ouvre en grand, la loupe cherche un
   chiffre, le nom de la BI se lit au milieu. Ouvert, le menu prend le focus,
   le garde (un Tab qui en sort y revient) et le rend au bouton en se
   fermant : par sa croix, par Échap, par le voile, ou parce qu'on a choisi
   une page. À côté de la page (enRail), rien de tout cela ne joue. */
function poserBarreHaut(nav, nom) {
  const barre = document.createElement('div');
  barre.className = 'barre-haut';
  const ouvrir = boutonIcone('btn-menu', 'menu', 'Ouvrir le menu', () => ouvrirMenu());
  ouvrir.setAttribute('aria-controls', 'tabs');
  ouvrir.setAttribute('aria-expanded', 'false');
  const titre = document.createElement('span');
  titre.className = 'barre-haut-nom';
  titre.textContent = nom;
  barre.appendChild(ouvrir);
  barre.appendChild(titre);
  barre.appendChild(boutonIcone('btn-chercher', 'chercher', 'Rechercher', () => ouvrirRecherche()));
  const voile = document.createElement('div');
  voile.className = 'nav-voile';
  voile.onclick = () => fermerMenu();
  nav.parentNode.insertBefore(barre, nav);
  nav.parentNode.insertBefore(voile, nav);
  if (typeof nav.addEventListener === 'function') {
    /* Une page choisie, un geste du menu du compte : les menus se ferment
       AVANT que le geste ne parte (`capture`) — ce qu'il ouvre rendra le
       focus à un bouton qui se voit encore. Le recalcul reste : son statut
       se lit dessous. */
    nav.addEventListener('click', (ev) => {
      const el = ev && ev.target && typeof ev.target.closest === 'function' ? ev.target.closest('a, .item') : null;
      if (!el || el.id === 'refresh-all') return;
      const O = _popOuvert;
      if (O && O.panneau && O.panneau.contains(el) && typeof O.bouton.focus === 'function') O.bouton.focus();
      fermerPopovers();
      fermerMenu();
    }, true);
  }
  document.addEventListener('focusin', (ev) => {
    if (!menuOuvert() || !ev || !ev.target || ev.target.nodeType !== 1 || nav.contains(ev.target)) return;
    const croix = nav.querySelector('.btn-fermer-menu');
    if (croix && typeof croix.focus === 'function') croix.focus();
  });
  // La fenêtre s'élargit : le menu reprend sa place, à gauche de la page.
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
  try {
    const mq = window.matchMedia(REQUETE_RAIL);
    const changer = () => { fermerPopovers(); fermerMenu(); };
    if (mq && typeof mq.addEventListener === 'function') mq.addEventListener('change', changer);
    else if (mq && typeof mq.addListener === 'function') mq.addListener(changer);
  } catch (_e) { /* un confort : le menu se refermera par sa croix */ }
}

function menuOuvert() {
  return typeof document !== 'undefined' && !!document.body && !!document.body.classList
    && document.body.classList.contains('menu-ouvert');
}

function ouvrirMenu() {
  const nav = $('#tabs');
  if (!nav || enRail() || menuOuvert()) return;
  document.body.classList.add('menu-ouvert');
  const bouton = document.querySelector('.btn-menu');
  if (bouton) bouton.setAttribute('aria-expanded', 'true');
  montrerEntree();
  const croix = nav.querySelector('.btn-fermer-menu');
  if (croix && typeof croix.focus === 'function') croix.focus();
}

function fermerMenu() {
  if (!menuOuvert()) return;
  document.body.classList.remove('menu-ouvert');
  const bouton = document.querySelector('.btn-menu');
  if (!bouton) return;
  bouton.setAttribute('aria-expanded', 'false');
  if (typeof bouton.focus === 'function') bouton.focus();
}

// Le temps que le menu provisoire se tait : au-delà, une réponse lente de
// /api/meta laisserait la page nue ; en deçà, un 401 ne le montre jamais.
const BARRE_DELAI_MS = 400;

/* Le menu provisoire se montre — au bout du délai, ou dès que le cockpit
   s'ouvre (ou ne peut pas s'ouvrir : la page d'échec garde le sien). */
function montrerBarre() {
  if (document.body && document.body.classList) document.body.classList.remove('barre-provisoire');
}

// Les statuts d'une licence qui n'ouvre plus le cockpit (`lapsed`, d'un ancien marqueur, vaut `expired`).
const LICENCE_ARRET = new Set(['expired', 'lapsed', 'revoked', 'unknown']);
// Rien ne s'arrête, mais la licence n'est plus « valide » : les mêmes mots dans la puce et le statut.
const ABONNEMENT_A_REGLER = { a_souscrire: 'Abonnement à souscrire', en_echec: 'Paiement à mettre à jour' };

function corePlusRecent(installee, candidate) {
  // Même ordre numérique que la synchro (le core ne distribue pas de préversions).
  const lire = (v) => {
    const m = String(v || '').trim().match(/^v?(\d+)\.(\d+)(?:\.(\d+))?(?:[-+][0-9A-Za-z.+-]{1,40})?$/);
    if (!m) return null;
    const parts = m.slice(1, 4).map((p) => Number(p || 0));
    return parts.every(Number.isSafeInteger) ? parts : null;
  };
  const a = lire(installee), b = lire(candidate);
  if (!a || !b) return false;
  for (let i = 0; i < 3; i++) {
    if (a[i] !== b[i]) return b[i] > a[i];
  }
  return false;
}

/* Où en est l'abonnement, en une proposition (sans majuscule ni point) :
   l'essai et son dernier jour, l'essai terminé, l'abonnement en cours, le
   prélèvement en échec. Les dates sont celles du serveur. */
function phraseAbonnement(A) {
  if (A.etat === 'essai') {
    if (!A.essai_fin) return 'essai gratuit';
    const n = typeof A.jours_essai === 'number' ? A.jours_essai : null;
    return `essai gratuit jusqu’au ${jourLicence(A.essai_fin)}${n !== null
      ? ` (${n} jour${n > 1 ? 's' : ''} restant${n > 1 ? 's' : ''})` : ''}`;
  }
  if (A.etat === 'a_souscrire') {
    const fini = `essai gratuit terminé${A.essai_fin ? ` le ${jourLicence(A.essai_fin)}` : ''}`;
    // Sans prix dans la clé : l'abonnement se prépare avec l'éditeur, la section dit comment.
    return eurosRonds(A.prix) ? `${fini} — pour continuer, un superadmin souscrit l’abonnement dans Administration › `
      + 'Licence' : fini;
  }
  if (A.etat === 'en_echec') {
    return 'le dernier prélèvement de l’abonnement a échoué — mettez à jour le moyen de paiement dans '
      + 'Administration › Licence';
  }
  return 'abonnement en cours';
}

/* Deux boutons de l'en-tête, rangés dans le menu du compte. Ils DÉMÉNAGENT,
   ils ne se recopient pas : ce sont ceux d'origine, avec les identifiants et
   les gestionnaires que l'init vient de leur poser. */
const OUTILS_DU_MENU = [
  ['#sql-console', 'console', 'Console SQL', 'Lancer vos requêtes de lecture et exporter le résultat'],
  ['#pres-mode', 'projeter', 'Projeter', 'En plein écran pour vos réunions, un chiffre à la fois, avec son explication'],
];

function construireBarre() {
  const nav = $('#tabs');
  if (!nav || !nav.parentNode) return;
  /* UN SEUL MENU. Les instances ont un <header> (marque + actions) PUIS une
     <nav> : la marque monte en tête du menu, les boutons d'instance restés
     dans l'en-tête rejoignent le menu du compte, et l'en-tête disparaît.
     Rien n'est recréé : tout est déplacé, donc tout garde ses branchements. */
  poserBarreProvisoire();
  montrerBarre();
  const entete = document.querySelector('header');

  // ── La recherche, sous la marque ──
  const tete = nav.querySelector('.nav-tete');
  if (tete && !tete.querySelector('.nav-chercher')) {
    const chercher = document.createElement('button');
    chercher.type = 'button';
    chercher.className = 'nav-chercher';
    chercher.innerHTML = `${svgChassis('chercher')}<span>Rechercher</span>`
      + '<span class="raccourci-clavier" aria-hidden="true">⌘K</span>';
    // Le menu d'une petite fenêtre se ferme d'abord : la recherche rendra le focus à son bouton.
    chercher.onclick = () => { fermerMenu(); ouvrirRecherche(); };
    tete.appendChild(chercher);
  }

  // La zone du bas existe déjà (barre provisoire) : on la REPREND, et on la
  // vide de son attente.
  const zone = nav.querySelector('.cockpit-actions');
  zone.querySelector('.pilule-attente')?.remove();

  // ── La fraîcheur — permanente ──
  const F = fraicheurDite();
  const pilule = document.createElement('span');
  pilule.tabIndex = 0;
  // La page imprimée n'a pas de menu : la feuille d'impression porte la
  // marque de la démonstration sur le corps (`body.mode-demo`).
  const classes = document.body && document.body.classList;
  if (classes) classes[META.demo === true ? 'add' : 'remove']('mode-demo');
  if (F.demo) {
    /* LA DÉMONSTRATION prend la place de la fraîcheur : il n'y a pas de
       synchronisation à dater, il y a des chiffres inventés à signaler.
       Même emplacement, même classe de base. */
    pilule.className = 'pilule-fraicheur pilule-demo';
    pilule.innerHTML = `<span class="point" aria-hidden="true"></span>
      <span>${escHtml(F.texte)}</span>
      <span class="bulle">${F.bulle}</span>`;
  } else {
    pilule.className = 'pilule-fraicheur' + (F.alerte ? ' alerte' : '');
    pilule.innerHTML = `
      ${SVG_FRAICHEUR}
      <span>${escHtml(F.texte)}</span>
      <span class="bulle">${F.bulle}</span>`;
    pilule.title = $('#ctx-line') ? $('#ctx-line').title : '';
  }
  zone.appendChild(pilule);
  brancherBulle(pilule);

  // ── Le compte — tout le reste ──
  /* Le bouton et son panneau se posent UNE fois ; leur contenu se
     reconstruit à la demande (remplirMenuCompte, majMenuCompte) : un nom
     changé dans « Mon compte » se voit sans recharger. */
  const compte = document.createElement('span');
  compte.className = 'compte a-pop';
  const bouton = document.createElement('button');
  bouton.type = 'button';
  bouton.className = 'btn-compte';
  // Un panneau qui se déplie (aria-expanded), pas un `role="menu"` : il
  // porte du texte, des boutons et un segment, sans navigation aux flèches.
  bouton.setAttribute('aria-expanded', 'false');
  const menu = document.createElement('div');
  menu.className = 'menu-compte';
  compte.appendChild(bouton);
  compte.appendChild(menu);
  bouton.onclick = (ev) => {
    ev.stopPropagation();
    basculerPopover(compte, bouton, menu, { cote: 'haut', aligne: 'debut' });
  };

  const outils = [];
  for (const [sel, icone, libelle, titre] of OUTILS_DU_MENU) {
    const el = $(sel);
    if (!el) continue;
    el.className = 'item';
    el.textContent = libelle;
    el.title = titre;
    poserIconeMenu(el, icone);
    outils.push(el);
  }
  /* « Tout recalculer » : le recalcul complet est réservé aux superadmins
     (POST /api/refresh répond 403 aux autres). Pour un autre compte, le
     bouton n'est ni déplacé dans le menu ni affiché : il quitte la page —
     la boucle des boutons d'en-tête, plus bas, ne le retrouve donc pas.
     « Recalculer » sur une carte reste à tous. */
  const C = META.compte || null;
  const recalcOuvert = !!(C && C.superadmin);
  const recalc = $('#refresh-all');
  if (recalc && !recalcOuvert) recalc.remove();
  if (recalc && recalcOuvert) {
    recalc.className = 'item';
    recalc.textContent = 'Tout recalculer';
    poserIconeMenu(recalc, 'recalcul');
  }
  const statut = recalcOuvert ? $('#refresh-status') : null;
  /* Les boutons d'instance restés dans l'en-tête (exports, actions maison)
     rejoignent le menu plutôt que de disparaître avec lui. DÉPLACÉS, donc
     ils gardent leurs gestionnaires. */
  const boutons = [];
  if (entete) {
    entete.querySelectorAll('button').forEach((el) => {
      if (el === recalc || outils.includes(el) || el.closest('.menu-compte') || el.closest('.cockpit-actions')) return;
      const libelle = (el.textContent || '').trim();
      if (!libelle) return;
      el.className = 'item';
      el.textContent = libelle.replace(/^[^\p{L}\p{Nd}]+/u, '').trim() || libelle;
      boutons.push(el);
    });
  }
  _menuCompte = { compte, bouton, menu,
    deplaces: { recalc: recalcOuvert ? recalc : null, statut, outils, boutons } };
  remplirMenuCompte(_menuCompte);
  zone.appendChild(compte);
  // En fin de menu : appendChild la DÉPLACE après les entrées ajoutées entre-temps.
  nav.appendChild(zone);
}

/* ═══ LE MENU DU COMPTE — l'identité, l'apparence, les gestes ════════════
   Son bouton, au bas du menu, porte l'avatar aux initiales et le nom. Il
   ouvre un panneau en GROUPES séparés d'un filet, toujours dans cet ordre :

   1. l'identité (`.qui`) : l'email quand il diffère du nom, et deux
      ÉTIQUETTES (le libellé du profil, sa clé au survol ; « superadmin ») :
      des faits, pas des boutons ;
   2. l'apparence, pleine largeur : le libellé, puis le segment
      Auto · Clair · Sombre qui prend toute la ligne ;
   3. les avertissements du profil (incohérences du badge, modules en
      erreur, cartes hors du profil) ;
   4. « Mon compte », « Données » (qui fait évoluer la BI), les outils de
      l'instance, la conformité, ses boutons déplacés ;
   5. la console SQL et la projection ;
   6. pour un superadmin, « Administration » — ses rubriques se choisissent
      dans la page — et le geste « Tout recalculer » ;
   7. « Se déconnecter », TOUJOURS la dernière entrée ;
   8. pour un superadmin, une ligne de texte : le nom du logiciel et sa
      version. Aucun autre compte ne lit ce nom, nulle part.
   Chaque entrée est un enfant DIRECT du panneau (les tests du menu et
   du recalcul les lisent ainsi). */
let _menuCompte = null;

const ICONES_MENU = {
  chercher: '<circle cx="7" cy="7" r="4.4"/><path d="M10.4 10.4L14 14"/>',
  outil: '<circle cx="8" cy="8" r="6"/><circle cx="8" cy="8" r="2" fill="currentColor" stroke="none"/>',
  conformite: '<path d="M4 1.8h5.2L12.4 5v9.2H4V1.8z"/><path d="M9 2v3.2h3.2M6.2 9.2l1.4 1.4 2.6-2.8"/>',
  compte: '<circle cx="8" cy="5.4" r="2.8"/><path d="M2.8 14c.5-2.8 2.6-4.4 5.2-4.4s4.7 1.6 5.2 4.4"/>',
  donnees: '<rect x="2" y="2.8" width="12" height="10.4" rx="1.2"/><path d="M2 6.4h12M6.4 6.4v6.8"/>',
  message: '<path d="M2.5 4A1.5 1.5 0 0 1 4 2.5h8A1.5 1.5 0 0 1 13.5 4v5.5A1.5 1.5 0 0 1 12 11H8l-3.2 2.6V11H4a1.5 1.5 0 '
    + '0 1-1.5-1.5z"/>',
  comptes: '<circle cx="5.5" cy="5.2" r="2.3"/><circle cx="11" cy="6" r="1.9"/><path d="M1.8 13.2c0-2.3 1.7-3.8 '
    + '3.7-3.8s3.7 1.5 3.7 3.8M9.6 12.6c.3-1.6 1.2-2.6 2.6-2.6 1.1 0 2 .7 2.3 2"/>',
  profils: '<path d="M8 1.8l5 1.9v4c0 3.2-2.2 5.4-5 6.5-2.8-1.1-5-3.3-5-6.5v-4z"/><path d="M5.8 8l1.5 1.5 3-3"/>',
  mcp: '<path d="M6 1.8v3M10 1.8v3M4.2 4.8h7.6v2.6a3.8 3.8 0 0 1-7.6 0z"/><path d="M8 11.2v3"/>',
  recalcul: '<path d="M13.2 6.4A5.4 5.4 0 0 0 3.4 4.6M2.8 9.6a5.4 5.4 0 0 0 9.8 1.8"/><path d="M3 1.8v3h3M13 14.2v-3h-3"/>',
  journal: '<path d="M3.5 1.8h9v12.4h-9z"/><path d="M6 5h4M6 8h4M6 11h2.5"/>',
  sortie: '<path d="M6 2.5H3.2v11H6M10 4.8L13.2 8 10 11.2M13 8H6.4"/>',
  cle: '<circle cx="5.5" cy="8" r="3"/><path d="M8.5 8h5.5M12 8v2.5M14 8v1.8"/>',
  invitation: '<path d="M2 3.8h12v8.4H2z"/><path d="M2.4 4.2L8 8.8l5.6-4.6"/>',
  ecran: '<rect x="1.8" y="2.6" width="12.4" height="8.4" rx="1.4"/><path d="M5.6 14h4.8M8 11v3"/>',
  console: '<ellipse cx="8" cy="3.6" rx="5.2" ry="2.1"/><path d="M2.8 3.6v8.8c0 1.16 2.33 2.1 5.2 2.1s5.2-.94 '
    + '5.2-2.1V3.6M2.8 8c0 1.16 2.33 2.1 5.2 2.1s5.2-.94 5.2-2.1"/>',
  projeter: '<rect x="1.5" y="2.5" width="13" height="9" rx="1.4"/><path d="M8 11.5v2M5.5 13.5h5M6.6 5.6l3.2 1.9-3.2 '
    + '1.9z"/>',
};

// Un pictogramme du menu (et de « Mon compte »), au trait, en `currentColor`.
function svgMenu(nom) {
  return '<svg class="ic" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"'
    + ' stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">'
    + `${ICONES_MENU[nom] || ICONES_MENU.outil}</svg>`;
}

// Pose le pictogramme EN TÊTE d'un bouton déjà nommé (son texte reste son libellé).
function poserIconeMenu(el, nom) {
  if (!el || typeof el.insertBefore !== 'function') return;
  const ic = document.createElement('span');
  ic.className = 'ic';
  ic.setAttribute('aria-hidden', 'true');
  ic.innerHTML = svgMenu(nom);
  el.insertBefore(ic, el.firstChild || null);
}

/* Les initiales d'un compte : la première lettre du prénom et du nom ; un
   seul des deux, ses deux premières ; aucun, les deux premiers signes de
   l'email (`ana@…` → AN). Lues par points de code : une lettre accentuée
   ou un idéogramme ne se coupe pas en deux. `repli` : l'identité du badge,
   pour une page sans compte. */
function initialesCompte(C, repli) {
  const texte = (v) => (typeof v === 'string' ? v.trim() : '');
  const prenom = texte(C && C.prenom);
  const nom = texte(C && C.nom);
  const lettres = (s, n) => Array.from(s).slice(0, n).join('');
  if (prenom && nom) return (lettres(prenom, 1) + lettres(nom, 1)).toUpperCase();
  if (prenom || nom) return lettres(prenom || nom, 2).toUpperCase();
  return String((C && C.email) || repli || '').slice(0, 2).toUpperCase();
}

// Le nom que le cockpit écrit pour un compte : « Prénom Nom », sinon son email.
function nomAfficheCompte(C) {
  if (!C) return '';
  if (typeof C.nom_affiche === 'string' && C.nom_affiche.trim()) return C.nom_affiche;
  const nom = [C.prenom, C.nom].filter((x) => typeof x === 'string' && x.trim()).join(' ');
  return nom || String(C.email || '');
}

// L'en-tête du menu : son adresse et à quel titre il est là (le nom se lit sur le bouton). Rien que du texte échappé.
function htmlQuiMenu(C, R) {
  if (C) {
    const email = String(C.email || '');
    const label = String(C.profil_label || C.profil || '');
    return `<div class="qui">${email && email !== nomAfficheCompte(C)
      ? `<span class="qui-email">${escHtml(email)}</span>` : ''}
      <div class="etiquettes">${label ? `<span class="etq" title="${escHtml(String(C.profil || ''))}">${
  escHtml(label)}</span>` : ''}${C.superadmin ? '<span class="etq etq-admin">superadmin</span>' : ''}</div>
    </div>`;
  }
  // Sans compte (la suite du core seule) : le badge de l'instance, qui n'identifie personne.
  return `<div class="qui">${R.badge
    ? `<span class="qui-email">${escHtml(`Utilisateur de la base : ${R.badge}`)}</span>` : ''}</div>`;
}

// Une entrée du menu : un pictogramme, un libellé, un geste — qui ferme le menu d'abord.
function itemMenu(classes, icone, libelle, titre, geste) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = classes ? `item ${classes}` : 'item';
  b.innerHTML = `${svgMenu(icone)}${escHtml(libelle)}`;
  if (titre) b.title = titre;
  b.onclick = () => { fermerPopovers(); geste(); };
  return b;
}

// Le nom du logiciel et sa version : un superadmin les lit au bas du menu, et personne d'autre.
function versionDuMenu() {
  const { core_version: installee, core_latest: publiee } = licenceDeMeta();
  if (!installee) return '';
  return `Naolytics ${installee}${corePlusRecent(installee, publiee) ? ` · ${publiee} disponible` : ''}`;
}

/* Le contenu du menu, depuis META — rejouable : `majMenuCompte()` le refait
   quand l'identité change. Les éléments déplacés de l'en-tête (le recalcul,
   son statut, les boutons d'instance) gardent leurs gestionnaires : ils
   quittent le panneau puis y reviennent. */
function remplirMenuCompte(M) {
  if (!M || !M.menu) return;
  const { bouton, menu, deplaces } = M;
  const C = META.compte || null;
  const R = META.badge || {};
  /* Ce que le profil ne voit pas se COMPTE, il ne se nomme pas : une carte
     masquée n'a pas à trahir son titre. */
  const V = META.visibilite || {};
  const nom = C ? nomAfficheCompte(C) : String(R.identite || '');
  bouton.innerHTML = `<span class="avatar-compte" aria-hidden="true">${escHtml(initialesCompte(C, R.identite))}</span>`
    + `<span class="btn-compte-nom">${escHtml(nom)}</span>${svgChassis('points')}`;
  bouton.setAttribute('aria-label', nom ? `Votre compte : ${nom}` : 'Votre compte');
  for (const c of Array.from(menu.children || [])) {
    if (c && typeof c.remove === 'function') c.remove();
  }
  /* L'email vient de la base : il s'ÉCHAPPE. Le badge d'instance aussi —
     ce que /api/meta rend n'est jamais du HTML. */
  menu.innerHTML = `${htmlQuiMenu(C, R)}
    ${R.incoherences?.length
    ? `<hr><div class="avert">${R.incoherences.map((i) => `<span class="pastille">!</span>${escHtml(i)}`).join('<br>')}</div>` : ''}
    ${META.load_errors?.length
    ? `<hr><div class="avert"><span class="pastille">!</span>${erreursDuRegistre(META.load_errors.length)}</div>` : ''}
    ${V.erreur
    ? `<hr><div class="avert"><span class="pastille">!</span>Vos droits n’ont pas pu être vérifiés : aucune `
      + 'carte n’est affichée. Réessayez dans quelques minutes.</div>'
    : (V.masques
      ? `<hr><div class="avert">${V.masques} carte${V.masques > 1 ? 's' : ''} réservée${
        V.masques > 1 ? 's' : ''} à d’autres profils</div>` : '')}`;
  /* L'APPARENCE — juste sous l'identité : un réglage du lecteur, propre à
     son navigateur. Seulement si l'instance déclare son sombre sous
     `data-theme` (voir apparenceSupportee). */
  if (apparenceSupportee()) {
    const bloc = blocApparence();
    const qui = menu.querySelector('.qui');
    if (qui && qui.parentNode === menu && typeof qui.insertAdjacentElement === 'function') {
      qui.insertAdjacentElement('afterend', bloc);
    } else {
      menu.insertBefore(bloc, menu.firstChild);
    }
  }
  const filet = () => menu.appendChild(document.createElement('hr'));

  // ── Mon compte, les données, les outils, la conformité, les boutons de l'instance.
  filet();
  if (C) {
    menu.appendChild(itemMenu('mon-compte', 'compte', 'Mon compte',
      'Votre nom, votre mot de passe, vos sessions, vos clés d’API et vos connexions Claude',
      ouvrirMonCompte));
  }
  // Un onglet de l'instance porte déjà cette clé : la page s'ouvre d'ici, au lieu du menu des pages.
  if (demandesServies() && !vueActive('demandes')) {
    menu.appendChild(itemMenu('menu-demandes', 'message', 'Demandes', '', () => ouvrirDemande(0)));
  }
  if (pageDuMenuServie('donnees')) {
    menu.appendChild(itemMenu('menu-donnees', 'donnees', 'Données',
      'Ce que contiennent vos tables', () => ouvrirPageReservee('donnees')));
  }
  /* LES OUTILS — les onglets qui décrivent l'instrument et non l'activité.
     Ils ont leur place ICI, avec le badge et les droits, et non dans la
     barre : la fiabilité de la donnée n'est pas un domaine métier, elle ne
     dispute pas sa place aux chiffres. Le libellé vient du code de
     l'instance (registry_core) : il est posé tel quel. */
  for (const o of (META.outils || [])) {
    const cibles = (o.tabs || []).filter((k) => META.tabs.some((t) => t.key === k));
    if (!cibles.length) continue;
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'item';
    b.innerHTML = `${svgMenu('outil')}${o.label}`;
    if (o.question) b.title = o.question;
    b.onclick = () => {
      fermerPopovers();
      location.hash = cibles[0];
      showTab(cibles[0]);
    };
    menu.appendChild(b);
  }
  /* LA CONFORMITÉ — ici, avec les outils, et pour la même raison : le rapport
     mensuel décrit l'INSTRUMENT (ce qui a été surveillé, la version, la
     garantie), pas l'activité. Il n'apparaît que si le serveur sait le lire
     (`META.rapports`, posé par /api/meta) : sans stockage en base, la carte
     sonderait une route absente à chaque chargement de page. */
  if (META.rapports && typeof ouvrirConformite === 'function') {
    menu.appendChild(itemMenu('', 'conformite', 'Conformité', 'Les rapports mensuels : vos chiffres '
      + 're-vérifiés, ce qui a été surveillé, les incidents, la version et la garantie',
    () => ouvrirConformite()));
  }
  for (const el of (deplaces && deplaces.boutons) || []) menu.appendChild(el);
  if (deplaces && deplaces.outils && deplaces.outils.length) {
    filet();
    for (const el of deplaces.outils) menu.appendChild(el);
  }

  /* ── L'ADMINISTRATION — un superadmin seulement : une entrée, puis le
     recalcul complet. Chaque route refuse elle-même un autre compte (403) :
     le menu ne fait que ne pas proposer. */
  if (C && C.superadmin) {
    filet();
    menu.appendChild(itemMenu('menu-admin', 'profils', 'Administration',
      'Les comptes, les profils, les groupes, l’accès de Claude, la licence, les invitations, le journal',
      () => ouvrirAdministration('comptes')));
    if (deplaces && deplaces.recalc) {
      menu.appendChild(deplaces.recalc);
      if (deplaces.statut) menu.appendChild(deplaces.statut);
    }
  }

  /* Avec un compte : se déconnecter — la dernière entrée. Un badge de `.env`
     ne se ferme pas, il se retire. */
  if (C) {
    filet();
    menu.appendChild(itemMenu('deconnexion', 'sortie', 'Se déconnecter', '', () => seDeconnecter()));
  }
  const version = C && C.superadmin ? versionDuMenu() : '';
  if (version) {
    const ligne = document.createElement('p');
    ligne.className = 'menu-version';
    ligne.textContent = version;
    menu.appendChild(ligne);
  }
}

/* Le menu refait depuis META — après un nom changé dans « Mon compte ».
   Sans barre construite (une page de connexion, les tests), rien. */
function majMenuCompte() {
  if (_menuCompte) remplirMenuCompte(_menuCompte);
}

/* ── Le surtitre, « à regarder » et les domaines ───────────────────────
   Trois habillages du CAP et de la carte, tous sous garde. */

/* Le surtitre SITUE la carte dans l'onglet. Il ne redit ni le nom de
   l'onglet ni l'en-tête de section juste au-dessus : une étiquette qui
   répète ce qui est déjà écrit se lit comme une information et n'en est
   pas une. */
function poserSurtitres(racine, tab) {
  let poses = 0;
  racine.querySelectorAll('.card').forEach((carte) => {
    if (carte.querySelector('.surtitre')) return;
    const cle = carte.getAttribute('data-cle');
    const k = cle && META.kpis.find((x) => x.key === cle);
    /* La SECTION, et rien d'autre. Retomber sur le sous-onglet répétait un
       libellé déjà affiché dans sa propre barre juste au-dessus — le
       surtitre situe la carte, il ne redit pas où l'on est. */
    const texte = (k && k.section) || '';
    if (!texte) return;
    /* On remonte jusqu'à l'EN-TÊTE DE SECTION, en traversant les cartes.
       S'arrêter à la carte précédente ne dédupliquait que la première d'une
       section : les suivantes répétaient le titre affiché juste au-dessus,
       autant de fois qu'il y avait de cartes. */
    let prec = carte.previousElementSibling;
    while (prec && !prec.classList.contains('section-head')) {
      prec = prec.previousElementSibling;
    }
    if (prec && (prec.getAttribute('data-partie') || prec.textContent).trim() === texte.trim()) return;
    const chip = document.createElement('span');
    chip.className = 'surtitre';
    chip.textContent = titreDecoupe(texte)[0];
    carte.prepend(chip);
    poses += 1;
  });
  // Un étage de plus au-dessus des noms : les rangées de chiffres se recalent.
  if (poses) alignerLesChiffres(racine);
}

/* LES DOMAINES, en pied du cap. Le premier écran doit répondre « où en
   est-on ? » puis dire où aller — sans obliger à relire le menu. Chaque
   domaine porte SA QUESTION, pas son numéro. */
function poserDomaines(board) {
  if (board.querySelector('.domaines')) return;
  const portes = (META.portes || []).filter((p) => p.key !== 'cap'
    && !(p.tabs || []).includes(currentTab));
  if (!portes.length) return;
  const titre = document.createElement('h2');
  titre.className = 'domaines-titre';
  titre.textContent = 'Les domaines';
  const grille = document.createElement('div');
  grille.className = 'domaines';
  for (const p of portes) {
    const cible = (p.tabs || []).find((k) => META.tabs.some((t) => t.key === k));
    if (!cible) continue;
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'domaine';
    b.innerHTML = `<span class="do-t">${p.label}</span>
      <span class="do-q">${p.question || ''}</span>
      <span class="do-f" aria-hidden="true">→</span>`;
    b.onclick = () => { location.hash = cible; showTab(cible); };
    grille.appendChild(b);
  }
  board.appendChild(titre);
  board.appendChild(grille);
}

/* Les erreurs de chargement du registre (`load_errors`, servies aux
   superadmins) : un module de calcul qui ne s'importe
   pas, mais aussi une déclaration illisible — une porte, la largeur d'une
   carte, la question d'un onglet — qui ne retire aucune carte. La page les
   COMPTE, sans annoncer de cartes perdues qu'elle ne connaît pas (« N
   module(s) de calcul en erreur : les cartes qu'ils portent ne
   s'afficheront pas » disait faux pour une question d'onglet blanche) ;
   leur texte va à la console, pour l'agent — la page n'y envoie personne. */
function erreursDuRegistre(n) {
  return n > 1 ? `${n} éléments du cockpit n’ont pas pu se charger` : 'Un élément du cockpit n’a pas pu se charger';
}

/* « À REGARDER » — n'existe QUE s'il y a quelque chose à regarder. Le calme
   est le visage du bien : quand tout va, rien ne s'affiche. Un bandeau vert
   permanent a déjà épuisé son alarme le jour où il devient rouge. */
function poserAregarder(board) {
  if (board.querySelector('.a-regarder')) return;
  const motifs = [];
  const s = META.sante || {};
  // En démonstration, la santé de la synchro se tait (voir majBandeauSante).
  if ((s.level === 'alert' || s.level === 'unknown') && META.demo !== true) {
    for (const r of (s.reasons || [])) {
      motifs.push({ quoi: r, ou: HEALTH_DETAIL_TAB });
    }
  }
  if (META.load_errors?.length) {
    motifs.push({
      quoi: `${erreursDuRegistre(META.load_errors.length)}. Dites-le à la personne qui maintient l’installation.`,
      ou: null,
    });
  }
  if (!motifs.length) return;
  const bloc = document.createElement('section');
  bloc.className = 'a-regarder';
  bloc.innerHTML = `<h2>À regarder</h2>` + motifs.map((m) => `
    <div class="ar-ligne"><span class="ar-point"></span>
      <p>${escHtml(m.quoi)}${m.ou ? ` <a href="#${m.ou}" data-va="${m.ou}">Voir →</a>` : ''}</p>
    </div>`).join('');
  bloc.querySelectorAll('[data-va]').forEach((a) => {
    a.onclick = (e) => { e.preventDefault(); location.hash = a.dataset.va; showTab(a.dataset.va); };
  });
  placerAregarder(board, bloc);
}

/* « À regarder » ouvre le plateau — mais SOUS le titre de la page quand le
   plateau porte le sien (Mon espace, un tableau : `.tdb-entete`) : posé en
   tête, il passait AVANT le titre. Un onglet a son titre hors du plateau
   (#page-tete) : le bloc y reste en tête. */
function placerAregarder(board, bloc) {
  const titre = Array.from(board.children || [])
    .find((c) => c.classList && c.classList.contains('tdb-entete'));
  if (titre && typeof titre.insertAdjacentElement === 'function') titre.insertAdjacentElement('afterend', bloc);
  else board.prepend(bloc);
}

/* ── « Rechercher » ────────────────────────────────────────────────────
   Quand les cartes sont trop nombreuses pour être parcourues : aucune
   navigation ne remplace alors la frappe directe. Indexe titres,
   définitions, sections et sous-onglets ; Entrée ouvre la carte dans sa
   fenêtre, sans faire perdre sa place. Les KPI en SQL s'y trouvent aussi,
   marqués, avec leur auteur — et par le mot « sql ». Les pages du menu et
   les tableaux passent avant les chiffres, les règles que le lecteur a le
   droit de lire, après. Tout ce qui s'affiche s'échappe. */
let _indexRech = null;
let _reglesRech = [];
let _selRech = 0;

/* Les règles, lues à chaque ouverture (`/api/doctrine`, déjà filtrée au
   profil du lecteur) : celles d'avant servent en attendant. Un échec se tait :
   la recherche garde les chiffres. */
async function lireReglesRecherche() {
  if (!vueActive('doctrine') || typeof lireDoctrine !== 'function' || typeof voirDansLeCerveau !== 'function') return;
  let r;
  try { r = await jfetch('/api/doctrine', { method: 'GET' }); } catch (_e) { return; }
  if (!r || !r.ok) return;
  const label = (VUES_RESERVEES.find((v) => v.cle === 'doctrine') || {}).label;
  _reglesRech = lireDoctrine(r.data).vivante.entrees.filter((e) => e.titre).map((e) => ({
    regle: e.id, nom: e.titre, titre: e.titre.toLowerCase(), texte: `${e.titre} ${e.texte}`.toLowerCase(), ou: label }));
  // Un mot tapé avant la réponse : ses résultats se refont, tant que le lecteur n'en a pas choisi un.
  const ov = $('#rech-overlay');
  const input = ov && ov.style.display === 'flex' ? ov.querySelector('#rech-input') : null;
  if (input && input.value.trim() && !_selRech) rendreResultats(input.value);
}

function indexRecherche() {
  if (!_indexRech) {
    const sansHtml = (h) => {
      const d = document.createElement('div');
      d.innerHTML = h || '';
      return d.textContent || '';
    };
    _indexRech = META.kpis.map((k) => {
      const t = META.tabs.find((x) => x.key === k.tab);
      return {
        k,
        nom: k.title,
        titre: (k.title || '').toLowerCase(),
        texte: `${k.title} ${sansHtml(k.description)} ${k.section || ''} ${k.subtab || ''}`
          .toLowerCase(),
        ou: [t ? t.label : k.tab, k.subtab, k.section].filter(Boolean).join(' · '),
      };
    }).concat(kpisSql().map((k) => {
      /* Sa description est un TEXTE de la base : elle ne passe jamais par
         innerHTML — une image piégée s'y chargerait, même hors de la page. */
      const titre = titreSql(k);
      const auteur = auteurSql(k);
      return {
        k,
        sql: true,
        nom: titre,
        titre: titre.toLowerCase(),
        texte: `${titre} ${texteKpi(k.description)} ${auteur} sql`.toLowerCase(),
        ou: [auteur ? `par ${auteur}` : '', k.portee === 'prive' ? 'privé' : ''].filter(Boolean).join(' · '),
      };
    }));
  }
  return _indexRech;
}

/* Les pages, sous le nom que le menu leur donne : les onglets (leur porte à
   côté, leur icône ou la sienne), les tableaux que le lecteur lit, les pages
   du châssis. Relues à chaque frappe : un tableau naît ou s'en va. */
function pagesRecherche() {
  const page = (cle, nom, ou, icone) => ({ page: cle, nom, titre: String(nom || '').toLowerCase(),
    texte: `${nom} ${ou}`.toLowerCase(), ou, icone });
  return (META.tabs || []).map((t) => {
    const E = enTeteDePage(t.key) || { titre: t.label, fil: '' };
    const porte = (META.portes || []).find((p) => Array.isArray(p.tabs) && p.tabs.includes(t.key));
    return page(t.key, E.titre || t.label, ['Page', E.fil].filter(Boolean).join(' · '),
      iconeDe(t.key) || (porte && iconeDe(porte.key)) || 'document');
  }).concat(tableauxDeMeta().map((t) => page(cleDeTableau(t.id), t.titre || `Tableau n° ${t.id}`, 'Tableau', 'grille')),
    VUES_RESERVEES.filter((v) => !v.horsNav && vueActive(v.cle)).map((v) => page(v.cle, v.label, 'Page', ICONES_VUES[v.cle])));
}

function phraseRecherche() { return vueActive('doctrine') ? 'Un chiffre, une page, une règle' : 'Un chiffre, une page'; }

function rendreResultats(q) {
  const res = $('#rech-res');
  _selRech = 0;
  const query = (q || '').trim().toLowerCase();
  if (!query) {
    res.innerHTML = '<div class="rech-vide">Tapez un mot.</div>';
    return;
  }
  const scores = [];
  // « Les membres » commence aussi par « membres ».
  const commence = (titre) => titre.startsWith(query) || titre.replace(/^(?:les? |la |l['’])/, '').startsWith(query);
  for (const e of pagesRecherche().concat(indexRecherche(), _reglesRech)) {
    let sc = 0;
    if (commence(e.titre)) sc = 3;
    else if (e.titre.includes(query)) sc = 2;
    else if (e.texte.includes(query)) sc = 1;
    if (sc) scores.push([sc, e]);
  }
  const rang = (e) => (e.page ? 0 : e.regle ? 2 : 1);
  scores.sort((a, b) => b[0] - a[0] || rang(a[1]) - rang(b[1]) || a[1].titre.localeCompare(b[1].titre));
  const top = scores.slice(0, 12);
  const vers = (e) => (e.page ? `data-page="${escHtml(e.page)}"`
    : e.regle ? `data-regle="${e.regle}"` : `data-cle="${escHtml(e.k.key)}"`);
  // Le nom d'abord, l'icône en dernier : un lecteur d'écran entend le nom ; la feuille met l'icône à gauche.
  res.innerHTML = top.length
    ? top.map(([, e], i) => `<button type="button" class="rech-ligne${i === 0 ? ' actif' : ''}"
        ${vers(e)}><span>${
  escHtml(e.nom || e.k.key)}</span>${e.sql ? badgeSql(e.k) : ''}
        <span class="rech-ou">${escHtml(e.ou)}</span><span class="rech-ic" aria-hidden="true">${
  svgIcone(e.icone || (e.regle ? ICONES_VUES.doctrine : 'barres'))}</span></button>`).join('')
    : `<div class="rech-vide">Aucun chiffre ne correspond. Demandez-le à votre IA.${demandesServies()
      ? '<p><button type="button" class="vue-btn petit second" data-demande-neuve>Faire une demande</button></p>' : ''}</div>`;
  res.querySelectorAll('[data-page]').forEach((b) => {
    b.onclick = () => { fermerRecherche(); allerVers(b.getAttribute('data-page')); };
  });
  res.querySelectorAll('[data-cle]').forEach((b) => {
    b.onclick = () => { fermerRecherche(); ouvrirKpi(b.dataset.cle); };
  });
  res.querySelectorAll('[data-regle]').forEach((b) => {
    b.onclick = () => { fermerRecherche(); voirDansLeCerveau(Number(b.getAttribute('data-regle'))); };
  });
  const demande = res.querySelector('[data-demande-neuve]');
  if (demande) {
    demande.onclick = () => {
      fermerRecherche();
      ouvrirNouvelleDemande({ texte: `Je ne trouve pas : « ${String(q).trim()} ». ` });
    };
  }
}

function construireRecherche() {
  const ov = document.createElement('div');
  ov.id = 'rech-overlay';
  ov.innerHTML = `<div class="rech-boite" role="dialog" aria-label="Rechercher">
      <div class="rech-tete"><h2>Rechercher</h2><button type="button" class="x" id="rech-close"
        title="Fermer (Échap)" aria-label="Fermer">${svgChassis('fermer')}</button></div>
      <label class="rech-champ">${svgChassis('chercher')}<input type="search" id="rech-input" autocomplete="off"
        aria-label="Rechercher" placeholder="${escHtml(phraseRecherche())}"></label>
      <div class="rech-res" id="rech-res"></div>
      <div class="rech-pied">↑↓ naviguer · Entrée ouvrir · Échap fermer</div>
    </div>`;
  document.body.appendChild(ov);
  ov.addEventListener('click', (e) => { if (e.target === ov) fermerRecherche(); });
  ov.querySelector('#rech-close').onclick = () => fermerRecherche();
  const input = ov.querySelector('#rech-input');
  input.addEventListener('input', () => rendreResultats(input.value));
  input.addEventListener('keydown', (e) => {
    const btns = [...ov.querySelectorAll('.rech-res button')];
    if (e.key === 'ArrowDown') { e.preventDefault(); _selRech = Math.min(_selRech + 1, btns.length - 1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); _selRech = Math.max(_selRech - 1, 0); }
    else if (e.key === 'Enter') { e.preventDefault(); btns[_selRech]?.click(); return; }
    else if (e.key === 'Escape') { fermerRecherche(); return; }
    else return;
    btns.forEach((b, i) => b.classList.toggle('actif', i === _selRech));
    btns[_selRech]?.scrollIntoView({ block: 'nearest' });
  });
  return ov;
}

/* ⌘K rend le focus du clavier à ce qui l'avait avant elle — fermée par
   Échap, par le voile, ou par le choix d'un résultat : le panneau qui
   s'ouvre alors retient cet élément (entrerDansFenetreKpi), pas le champ de
   recherche caché, sur lequel le focus ne revient pas (il retombait sur la
   page à la fermeture du panneau). */
let _focusAvantRecherche = null;

function ouvrirRecherche() {
  // ⌘K se tait sous l'écran de licence : la recherche s'ouvrirait AU-DESSUS de lui (z-index 140 contre 130).
  if (!META || licenceBloquee()) return;
  // Le menu ouvert d'une petite fenêtre garde le focus : fermé d'abord, il le laisse au champ.
  fermerMenu();
  const ov = $('#rech-overlay') || construireRecherche();
  if (ov.style.display !== 'flex') {
    const actif = document.activeElement;
    const dedans = !!(actif && typeof ov.contains === 'function' && ov.contains(actif));
    _focusAvantRecherche = actif && actif !== document.body && !dedans ? actif : null;
  }
  ov.style.display = 'flex';
  const input = ov.querySelector('#rech-input');
  input.value = '';
  rendreResultats('');
  input.focus();
  lireReglesRecherche();
}
function fermerRecherche() {
  const ov = $('#rech-overlay');
  if (!ov) return;
  ov.style.display = 'none';
  // Gardé après la fermeture : si le focus ne peut y revenir (un élément
  // caché entre-temps), le panneau ouvert d'un résultat le relit.
  const avant = _focusAvantRecherche;
  const actif = document.activeElement;
  if (!actif || typeof ov.contains !== 'function' || !ov.contains(actif)) return;
  try {
    if (avant && avant.isConnected !== false && typeof avant.focus === 'function') avant.focus();
    else if (typeof actif.blur === 'function') actif.blur();
  } catch (_e) { /* un confort */ }
}
document.addEventListener('keydown', (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    ouvrirRecherche();
  }
});





/* ── Le sélecteur de VARIANTES ──────────────────────────────────────────
   Plusieurs jeux de cartes bâtis sur le MÊME gabarit (des clés `prefixe_X_*`)
   se comparent mieux au même endroit de la page qu'en sous-onglets séparés :
   un sélecteur échange le jeu affiché, la position ne bouge pas.

   Le châssis ne connaît AUCUN libellé métier : l'instance déclare tout dans
   son registre (`/api/meta` → `variantes` : motif à un groupe capturant,
   libellé de barre, options ordonnées [clé, libellé]). Le filtre s'applique
   AVANT la construction des cartes : charger toutes les variantes pour n'en
   montrer qu'une multiplierait le travail à chaque visite. Les cartes dont
   la clé ne matche pas le motif portent toutes les variantes : elles
   restent. */
const _varianteActive = {};

function filtreVariantes(kpis, board, tabKey) {
  for (const [i, v] of (META.variantes || []).entries()) {
    let re;
    try { re = new RegExp(v.pattern); } catch (_e) { continue; }
    const presentes = [...new Set(kpis.map((k) => (k.key.match(re) || [])[1])
      .filter(Boolean))];
    if (presentes.length < 2) continue;
    const options = (v.options || []).filter(([cle]) => presentes.includes(cle));
    if (!options.length) continue;
    if (!options.some(([cle]) => cle === _varianteActive[i])) {
      _varianteActive[i] = options[0][0];
    }
    const barre = document.createElement('div');
    barre.className = 'vert-nav';
    barre.innerHTML = `<span class="vert-lab">${texteEnrichi(v.label)}</span>`
      + options.map(([cle, lib]) => `<button class="vert-chip${cle === _varianteActive[i] ? ' active' : ''
      }" data-vert="${escHtml(cle)}">${texteEnrichi(lib)}</button>`).join('');
    board.appendChild(barre);
    barre.querySelectorAll('[data-vert]').forEach((b) => {
      b.onclick = () => { _varianteActive[i] = b.dataset.vert; showTab(tabKey, currentSubtab); };
    });
    kpis = kpis.filter((k) => {
      const m = k.key.match(re);
      return !m || m[1] === _varianteActive[i];
    });
  }
  return kpis;
}

/* ── Les COULOIRS — une bande attendue, déclarée au registre ────────────
   L'instance déclare `couloirs` dans /api/meta : {clé: {min, max, source}}.
   Le seuil se fixe À L'AVANCE, pas après coup en regardant le résultat.
   Quand la valeur sort de sa bande : un badge sur la carte, et une ligne
   dans « à regarder » — c'est lui qui donne des CHIFFRES à cette section,
   qui ne savait parler que de la synchronisation. */
function majCouloir(k, d, carte) {
  const c = (META.couloirs || {})[k.key];
  if (!c || !carte || !d || typeof d.value !== 'number') return;
  const hors = (c.min !== undefined && d.value < c.min)
            || (c.max !== undefined && d.value > c.max);
  carte.querySelector('.ck-couloir')?.remove();
  if (!hors) return;
  const badge = document.createElement('span');
  badge.className = 'ck-couloir';
  badge.textContent = 'hors de la fourchette';
  const bornes = c.min === undefined ? `${c.max} au plus` : (c.max === undefined ? `${c.min} au moins`
    : `entre ${c.min} et ${c.max}`);
  badge.title = `attendu : ${bornes}${c.source ? ` — ${c.source}` : ''}`;
  carte.querySelector('.ck-actions')?.prepend(badge);
  // Le titre, comme sur la carte (gabaritCarte) : celui d'un module est un
  // texte de son registre, celui d'un KPI en SQL une saisie, échappée. La
  // valeur et l'unité viennent de la charge : du texte.
  const titre = estKpiSql(k) ? escHtml(titreSql(k)) : k.title;
  signalerAregarder(k.key,
    `<b>${titre}</b> est hors de la fourchette attendue : ${fmtHtml(d.value)}${d.unit ? ' ' + texteHtml(d.unit) : ''},`
    + ` attendu ${c.min ?? '…'} – ${c.max ?? '…'}.`
    + (c.source ? `<br><span class="magasin-note">${texteEnrichi(c.source)}</span>` : ''));
}

/* Une entrée « à regarder » idempotente : la section n'existe que s'il y a
   quelque chose à regarder, et une carte rechargée ne se répète pas. */
function signalerAregarder(cle, html) {
  const board = $('#board');
  if (!board) return;
  let bloc = board.querySelector('.a-regarder');
  if (!bloc) {
    bloc = document.createElement('section');
    bloc.className = 'a-regarder';
    bloc.innerHTML = '<h2>À regarder</h2>';
    placerAregarder(board, bloc);
  }
  bloc.querySelector(`[data-motif="${cle}"]`)?.remove();
  const ligne = document.createElement('div');
  ligne.className = 'ar-ligne';
  ligne.dataset.motif = cle;
  ligne.innerHTML = `<span class="ar-point"></span><p>${html}</p>`;
  bloc.appendChild(ligne);
}

/* « Copier », dans le panneau — la période part AVEC le chiffre.
   « Un chiffre sans sa période est un bug » ne tient que si la période le
   suit quand il QUITTE l'outil : collé seul dans une diapositive, un montant
   perdrait sa fenêtre, sa méthode et sa date de calcul. */
async function copierChiffre(cle, bouton, montre) {
  const k = kpiParCle(cle);
  if (!k) return;
  /* `montre` : ce que le PANNEAU montre — son chiffre, sa période, la date de
     son calcul. La carte de la grille peut montrer autre chose (une autre
     période, un échec, une valeur plus ancienne) : elle ne s'en mêle pas. */
  const M = montre || {};
  const [val, sous, meta] = [texteKpi(M.val), texteKpi(M.sous), texteKpi(M.meta)];
  const periode = M.periode || null;
  const sql = estKpiSql(k);
  const texte = [
    ((sql ? titreSql(k) : k.title) + (val ? ' — ' + val : '')).trim(),
    periode ? `Période : ${periodeLibelle(periode)}` : '',
    sous,
    // Hors de l'outil aussi, un KPI en SQL garde sa marque : collé dans une
    // diapositive, un chiffre proposé ne passe pas pour un chiffre validé.
    sql ? `KPI en SQL · ${etatSql(k).copie}${auteurSql(k) ? ` · écrit par ${auteurSql(k)}` : ''}` : '',
    sql && donneesDu(k) ? `Attention : ${donneesDu(k)}, sa table ne se reconstruit plus` : '',
    'Source : ' + document.title + (meta ? ' · ' + meta : ''),
  ].filter(Boolean).join('\n');
  const dire = (m) => {
    if (!bouton) return;
    const avant = bouton.dataset.libelle || bouton.textContent;
    bouton.dataset.libelle = avant;
    bouton.textContent = m;
    setTimeout(() => { bouton.textContent = avant; }, 1800);
  };
  try {
    await navigator.clipboard.writeText(texte);
    dire('Copié');
  } catch (_e) {
    /* Le presse-papier peut être refusé (page non sécurisée, permission
       manquante) : on ne fait pas semblant d'avoir copié. */
    dire('La copie n’a pas marché');
  }
}

function buildInfoDialog() {
  const ov = document.createElement('div');
  ov.id = 'info-overlay';
  ov.innerHTML = `
    <div class="info-dialog">
      <div class="info-head">
        <h2 id="info-title"></h2>
        <button type="button" class="x" id="info-close" title="Fermer (Échap)" aria-label="Fermer">${svgChassis('fermer')}</button>
      </div>
      <div class="info-body" id="info-body"></div>
    </div>`;
  document.body.appendChild(ov);
  ov.querySelector('#info-close').onclick = () => { ov.style.display = 'none'; };
  ov.addEventListener('click', (e) => { if (e.target === ov) ov.style.display = 'none'; });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') ov.style.display = 'none';
  });
  return ov;
}

/* ========================= Mode présentation ============================== */
/* Plein écran : le KPI à gauche (rendu en grand), l'explication ⓘ à droite,
   flèches ← → pour naviguer. Les scalaires consécutifs d'une même section
   sont regroupés sur une slide (max 4) — les graphiques/tables sont solo. */

const presState = { slides: [], idx: 0, seq: 0, cache: {}, exp: {}, avecPeriode: false };

function buildSlides() {
  let kpis = META.kpis.filter((k) => k.tab === currentTab);
  if (currentSubtab) kpis = kpis.filter((k) => k.subtab === currentSubtab);
  const slides = [];
  let run = null;
  const flush = () => { if (run) { slides.push(run); run = null; } };
  for (const k of kpis) {
    if (k.type === 'scalar') {
      if (run && run.section === (k.section || '') && run.kpis.length < 4) run.kpis.push(k);
      else { flush(); run = { section: k.section || '', kpis: [k] }; }
    } else { flush(); slides.push({ section: k.section || '', kpis: [k] }); }
  }
  flush();
  return slides;
}

function buildPresOverlay() {
  const ov = document.createElement('div');
  ov.id = 'pres-overlay';
  ov.innerHTML = `
    <div class="pres-top">
      <div class="pres-context" id="pres-context"></div>
      <div class="pres-pas"><button type="button" class="pres-arrow" id="pres-prev" title="Précédent (←)"
        aria-label="Précédent">${svgChassis('gauche')}</button><span class="pres-counter" id="pres-counter"></span><button
        type="button" class="pres-arrow" id="pres-next" title="Suivant (→)" aria-label="Suivant">${svgChassis('droite')}</button></div>
      <button type="button" class="x" id="pres-close" title="Quitter (Échap)" aria-label="Quitter">${svgChassis('fermer')}</button>
    </div>
    <div class="pres-stage">
      <div class="pres-left" id="pres-left"></div>
      <div class="pres-right" id="pres-right"></div>
    </div>`;
  document.body.appendChild(ov);
  $('#pres-close').onclick = closePresentation;
  $('#pres-prev').onclick = () => movePres(-1);
  $('#pres-next').onclick = () => movePres(1);
  document.addEventListener('keydown', (e) => {
    if (ov.style.display !== 'flex') return;
    if (e.key === 'ArrowRight' || e.key === 'PageDown' || e.key === ' ') { e.preventDefault(); movePres(1); }
    else if (e.key === 'ArrowLeft' || e.key === 'PageUp') { e.preventDefault(); movePres(-1); }
    else if (e.key === 'Escape') closePresentation();
  });
  return ov;
}

function openPresentation() {
  if (!META || !currentTab) return;
  presState.slides = buildSlides();
  if (!presState.slides.length) return;
  let ov = $('#pres-overlay');
  if (!ov) ov = buildPresOverlay();
  // La période part avec les chiffres projetés, quand une carte la suit —
  // déclarée au registre, ou seulement par sa charge : la page porte alors
  // le bouton (periodeAssurerBarre), et la présentation ne découpe jamais
  // en silence.
  presState.avecPeriode = periodeUtile(presState.slides.flatMap((sl) => sl.kpis))
    || !!periodeDuPlateau();
  presContexte();
  // Le nom de la période suit un changement fait pendant la projection.
  periodeAbonner($('#pres-context'), presContexte);
  ov.style.display = 'flex';
  document.body.classList.add('pres-open');
  showSlide(0);
}

/* L'en-tête de la projection : l'onglet, la vue, la période montrée. */
function presContexte() {
  const ctx = $('#pres-context');
  if (!ctx) return;
  const tab = META && META.tabs ? META.tabs.find((t) => t.key === currentTab) : null;
  ctx.textContent = (tab ? tab.label : '')
    + (currentSubtab ? ` — ${currentSubtab}` : '')
    + (presState.avecPeriode ? ` · ${periodeLibelle(periodeBornes())}` : '');
}

function closePresentation() {
  const ov = $('#pres-overlay');
  if (ov) ov.style.display = 'none';
  document.body.classList.remove('pres-open');
  // Fermée, la projection ne suit plus la période : ses rendus cachés ne se
  // redessinent plus, et ne redemandent plus la route.
  periodeDesabonner($('#pres-context'));
  document.querySelectorAll('.pres-kpi-body').forEach(periodeDesabonner);
  for (const k of Object.keys(charts)) {
    if (k.startsWith('pres_')) { charts[k].destroy(); delete charts[k]; }
  }
}

function movePres(delta) {
  const n = presState.slides.length;
  if (!n) return;
  showSlide((presState.idx + delta + n) % n);
}

function presData(key) {
  if (!presState.cache[key]) {
    presState.cache[key] = jget(`/api/kpi/${key}`);
    presState.cache[key].catch(() => { delete presState.cache[key]; });
  }
  return presState.cache[key];
}

async function showSlide(i) {
  const seq = ++presState.seq;
  const slide = presState.slides[i];
  presState.idx = i;
  $('#pres-counter').textContent = `${i + 1} / ${presState.slides.length}`;
  const left = $('#pres-left');
  const right = $('#pres-right');
  for (const k of Object.keys(charts)) {
    if (k.startsWith('pres_')) { charts[k].destroy(); delete charts[k]; }
  }
  const solo = slide.kpis.length === 1;
  left.classList.toggle('grid', !solo);
  left.innerHTML = (slide.section
    ? `<div class="pres-section">${escHtml(slide.section)}</div>` : '')
    + slide.kpis.map((k) => `
      <div class="pres-kpi ${solo ? 'solo' : ''} ${k.type}">
        <h3>${escHtml(k.title)} ${badgeExemple()}</h3>
        <div class="pres-kpi-body" id="pres-body-${k.key}">
          <div class="loading">chargement…</div></div>
      </div>`).join('');
  // Aucune explication rédigée sur toute la slide : pas de panneau droit du
  // tout — en réunion, un demi-écran qui dit « pas encore rédigé » coûte plus
  // cher que l'absence de commentaire. Le KPI prend alors toute la largeur.
  const explique = slide.kpis.some((k) => k.explique);
  right.hidden = !explique;
  right.innerHTML = explique ? '<div class="loading">chargement…</div>' : '';

  // Panneau gauche : les KPI rendus en grand
  slide.kpis.forEach(async (k) => {
    let res;
    try { res = await presData(k.key); } catch (e) { res = { refus: echecDeLecture(k, e) }; }
    if (seq !== presState.seq) return;
    const el = $(`#pres-body-${k.key}`);
    if (!el) return;
    if (res.refus) { el.innerHTML = `<div class="error">${escHtml(res.refus)}</div>`; return; }
    if (res.error) { el.innerHTML = calculRateHtml(res.error, 'projection'); return; }
    const d = res.data;
    // Une carte périodique se juge sur la période choisie, pas sur sa valeur canonique.
    if (d?.error && d.periode !== 'serveur' && !periodeAttendueServeur(k, d)) {
      el.innerHTML = sansReponse(d.error);
      return;
    }
    // rendreKpi : la période (la clé du KPI pour la demander, celle du graphe pour le dessin).
    rendreKpi(k, el, d, `pres_${k.key}`, true);
    // Une charge qui suit la période sans que rien ne l'ait annoncé : l'en-tête
    // la nomme aussitôt.
    if (!presState.avecPeriode && d && typeof d === 'object'
        && (d.periode === true || d.periode === 'serveur' || periodeAttendueServeur(k, d))) {
      presState.avecPeriode = true;
      presContexte();
    }
  });

  // Panneau droit : le contenu du ⓘ (théorie + lecture des chiffres)
  const blocks = !explique ? [] : await Promise.all(slide.kpis.map(async (k) => {
    if (!(k.key in presState.exp)) {
      try {
        const r = await fetch(`/api/explication/${k.key}`);
        presState.exp[k.key] = r.ok ? await r.json() : null;
      } catch { presState.exp[k.key] = null; }
    }
    const exp = presState.exp[k.key];
    if (!exp || !exp.theorie) {
      return `<div class="pres-exp">${solo ? '' : `<h3>${escHtml(k.title)}</h3>`}
        <p class="dim">Pas d’explication à afficher pour ce chiffre.</p></div>`;
    }
    return `<div class="pres-exp">
      ${solo ? '' : `<h3>${escHtml(k.title)}</h3>`}
      <h4>Comment on le calcule</h4><p>${escHtml(exp.theorie)}</p>${
  texteKpi(exp.interpretation) ? `<h4>Ce que disent les chiffres</h4><p>${escHtml(exp.interpretation)}</p>` : ''}
    </div>`;
  }));
  if (seq !== presState.seq) return;
  const anyExp = slide.kpis.map((k) => presState.exp[k.key]).find((e) => e && e.date);
  right.innerHTML = blocks.join('')
    + (anyExp ? `<p class="info-date">Texte écrit le ${escHtml(dateCompte(anyExp.date))} d’après les
        chiffres de ce jour-là. Le graphique, lui, reste à jour.</p>` : '');

  // Préchargement de la slide suivante
  const next = presState.slides[(i + 1) % presState.slides.length];
  next.kpis.forEach((k) => { presData(k.key).catch(() => {}); });
}

/* ============================ Console SQL ================================= */

let SCHEMA = null;
let lastSqlResult = null;
const escHtml = (s) => String(s).replace(/[&<>"]/g, (c) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

function openSqlConsole() {
  let ov = $('#sql-overlay');
  if (!ov) ov = buildSqlConsole();
  ov.style.display = 'flex';
  $('#sql-input').focus();
  if (!SCHEMA) loadSchema();
}

function buildSqlConsole() {
  const ov = document.createElement('div');
  ov.id = 'sql-overlay';
  ov.innerHTML = `
    <div class="sql-dialog">
      <div class="sql-head">
        <div><strong>Console SQL</strong>
          <span class="sql-hint">Lecture seule · 10 000 lignes au plus · Ctrl/Cmd + Entrée pour lancer</span></div>
        <button type="button" class="x" id="sql-close" title="Fermer" aria-label="Fermer">${svgChassis('fermer')}</button>
      </div>
      <div class="sql-body">
        <button type="button" class="ghost sql-arbre-bascule" id="sql-arbre-bascule"
          aria-controls="sql-tree" aria-expanded="false">Les tables<span class="sql-arbre-chev"
          aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
          stroke-linecap="round" stroke-linejoin="round" focusable="false"><path d="m6 9 6 6 6-6"/></svg></span></button>
        <div class="sql-tree" id="sql-tree"><div class="loading">chargement du schéma…</div></div>
        <div class="sql-main">
          <textarea id="sql-input" spellcheck="false"
            placeholder="SELECT …  (le bouton ▸ d'une table insère une requête d'exemple ; cliquer une colonne insère son nom)"></textarea>
          <div class="sql-actions">
            <button type="button" class="vue-btn petit" id="sql-run">Exécuter</button>
            <button type="button" class="vue-btn second petit" id="sql-csv" disabled>Télécharger le CSV</button>
            <span id="sql-info" class="sql-info"></span>
          </div>
          <div class="sql-result" id="sql-result"></div>
        </div>
      </div>
    </div>`;
  document.body.appendChild(ov);
  $('#sql-close').onclick = () => { ov.style.display = 'none'; };
  ov.addEventListener('click', (e) => { if (e.target === ov) ov.style.display = 'none'; });
  $('#sql-run').onclick = runSql;
  $('#sql-csv').onclick = downloadSqlCsv;
  /* Sur un téléphone, l'arbre des tables se replie au-dessus de la saisie
     (la feuille ne montre la bascule que là) ; ailleurs, il reste à côté. */
  const bascule = $('#sql-arbre-bascule');
  bascule.onclick = () => {
    const ouvert = ov.querySelector('.sql-body').classList.toggle('sql-arbre-ouvert');
    bascule.setAttribute('aria-expanded', String(ouvert));
  };
  $('#sql-input').addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); runSql(); }
  });
  return ov;
}

/* Sur un téléphone, l'arbre ouvert prend la place des résultats : il se
   replie quand une table insère sa requête d'exemple et quand la requête
   s'exécute — la réponse se lit alors en entier. Un nom de colonne inséré
   le laisse ouvert : on en insère souvent plusieurs. Ailleurs, la classe ne
   change rien (la feuille ne la lit que sous 760 px). */
function replierArbreSql() {
  const corps = document.querySelector('#sql-overlay .sql-body');
  if (corps) corps.classList.remove('sql-arbre-ouvert');
  const bascule = $('#sql-arbre-bascule');
  if (bascule) bascule.setAttribute('aria-expanded', 'false');
}

function insertAtCursor(text) {
  const ta = $('#sql-input');
  const [a, b] = [ta.selectionStart, ta.selectionEnd];
  ta.value = ta.value.slice(0, a) + text + ta.value.slice(b);
  ta.selectionStart = ta.selectionEnd = a + text.length;
  ta.focus();
}

async function loadSchema() {
  try {
    SCHEMA = await jget('/api/sql/schema');
  } catch (e) {
    $('#sql-tree').innerHTML = `<div class="error">${escHtml((e && e.erreur) || SERVEUR_MUET)}</div>`;
    return;
  }
  const tree = $('#sql-tree');
  tree.innerHTML = '';
  for (const db of SCHEMA.databases) {
    const d = document.createElement('details');
    d.innerHTML = `<summary title="${escHtml(db.description)}">
      <strong>${escHtml(db.name)}</strong> <span class="dim">${db.tables.length} tables</span></summary>`;
    for (const t of db.tables) {
      const td = document.createElement('details');
      td.className = 'sql-table';
      td.innerHTML = `<summary>${escHtml(t.name)}
          <button class="sql-insert" title="insérer un SELECT d'exemple">▸</button>
          <span class="dim">${t.columns.length}</span></summary>
        <div class="sql-cols">${t.columns.map((c) => `<div class="sql-col" title="cliquer pour insérer">
          ${escHtml(c.name)} <span class="dim">${escHtml(c.type)}</span></div>`).join('')}</div>`;
      td.querySelector('.sql-insert').onclick = (e) => {
        e.preventDefault(); e.stopPropagation();
        $('#sql-input').value = `SELECT *\nFROM ${db.name}.${t.name}\nLIMIT 100`;
        replierArbreSql();
        $('#sql-input').focus();
      };
      td.querySelectorAll('.sql-col').forEach((el, i) => {
        el.onclick = () => insertAtCursor(t.columns[i].name);
      });
      d.appendChild(td);
    }
    tree.appendChild(d);
  }
}

const SQL_MAX_SHOW = 500;

async function runSql() {
  const sql = $('#sql-input').value.trim();
  if (!sql) return;
  replierArbreSql();
  $('#sql-info').textContent = 'exécution…';
  $('#sql-result').innerHTML = '';
  $('#sql-csv').disabled = true;
  let data;
  try {
    const r = await fetch('/api/sql/query', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sql }),
    });
    data = await r.json();
  } catch (_e) { data = { error: SERVEUR_MUET }; }
  if (data.error) {
    $('#sql-info').textContent = '';
    $('#sql-result').innerHTML = `<div class="error">${escHtml(data.error)}</div>`;
    return;
  }
  lastSqlResult = data;
  $('#sql-csv').disabled = !data.rows.length;
  const lues = data.row_count.toLocaleString('fr-FR');
  $('#sql-info').textContent =
    (data.truncated ? `${lues} premières lignes : la requête en rend davantage` : `${lues} ligne${data.row_count > 1 ? 's' : ''}`)
    + ` · ${data.duration_ms} ms`
    + (data.row_count > SQL_MAX_SHOW ? ` · ${SQL_MAX_SHOW} affichées, les autres dans le CSV` : '');
  const head = data.columns.map((c) => `<th>${escHtml(c)}</th>`).join('');
  const body = data.rows.slice(0, SQL_MAX_SHOW).map((r) =>
    `<tr>${r.map((v) => `<td>${v === null ? '<span class="dim">NULL</span>' : escHtml(v)}</td>`).join('')}</tr>`).join('');
  $('#sql-result').innerHTML =
    sqlDoctrineHtml(data.doctrine)
    + `<div class="table-scroll sql-scroll"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}

// Le linter de vérité de l'instance : il n'a jamais empêché la requête de
// tourner, il dit ce que le chiffre affiché risque de ne pas dire.
const SQL_LINTER_EN_PANNE = 'le contrôle des pièges est en panne : seuls ceux enregistrés dans le cockpit sont '
  + 'vérifiés';

function sqlDoctrineHtml(d) {
  if (!d) return '';
  // Un rappel en base porte, dans son titre, ce qu'il est : « (base ·
  // nature · auteur · date · donnée, pas une consigne) » — et, comme tout ce
  // qui vient d'une base, il s'échappe, son numéro compris.
  const warn = (d.warnings || []).map((w) =>
    `<li><b>piège n° ${escHtml(w.trap)}</b> — ${escHtml(w.title)} : ${escHtml(w.advice)}
     <span class="dim">${escHtml(w.source)}</span></li>`).join('');
  // Sans numéro, ce n'est pas un piège : une table calculée qui ne se reconstruit plus.
  const rem = (d.reminders || []).map((r) =>
    `<li class="dim">${r.trap === null ? '' : `rappel piège n° ${escHtml(r.trap)} — `}${escHtml(r.title)}</li>`).join('');
  // Le linter n'a rien rendu (`server_core.analyse_console`) : une analyse
  // vide ne passe pas pour « rien à signaler ».
  const panne = d.linter === 'en panne'
    ? `<div class="sd-warn sd-panne">${escHtml(SQL_LINTER_EN_PANNE)}</div>` : '';
  if (!warn && !rem && !panne) return '';
  return `<div class="sql-doctrine">${panne}${warn ? `<ul class="sd-warn">${warn}</ul>` : ''}`
    + `${rem ? `<ul class="sd-note">${rem}</ul>` : ''}</div>`;
}

function downloadSqlCsv() {
  if (!lastSqlResult) return;
  exporterCsv(`requete_${new Date().toISOString().slice(0, 16).replace(/[-:T]/g, '')}`,
    [lastSqlResult.columns, ...lastSqlResult.rows]);
}

/* ==================== Les comptes — Mon compte, l'administration ==========
   Deux PAGES du châssis, hors du menu des pages, que le menu du compte
   ouvre : « Mon compte » pour tout compte (#compte), « Administration »
   pour un superadmin (#admin/<onglet>) — des pages, pas des fenêtres du
   dialogue d'information. Le front ne décide rien : il montre ce que
   /api/session et /api/comptes rendent, et chaque geste est une requête —
   le refus du serveur s'affiche tel quel (les routes : `_monter_comptes`,
   core/server_core.py). */

async function jfetch(url, opts) {
  const o = Object.assign({ headers: { 'Content-Type': 'application/json' } }, opts || {});
  const r = await fetch(url, o);
  let data = {};
  try { data = await r.json(); } catch (e) { /* pas de JSON */ }
  /* 402 : la licence arrête le cockpit — l'écran de licence se
     pose, une fois ; l'appelant reçoit le refus comme les autres. Les
     routes de la licence ne répondent jamais 402 : un refus de clé collée
     ne refait pas l'écran qui l'affiche. */
  if (refusDeLicence(r.status, data)) signalerLicenceBloquee(data.licence);
  return { ok: r.ok, status: r.status, data: data || {} };
}

// Une réponse sans phrase (une passerelle, un serveur qui redémarre) : ce qui s'est passé, et quoi faire. « Recharger »
// vaut aussi après une écriture : la page montre alors si elle a eu lieu. « Réessayer » pourrait la faire deux fois.
function sansPhrase(statut) {
  return `le serveur n’a pas répondu comme prévu (erreur ${statut}) — à faire : recharger la page`;
}

// La phrase du serveur. « Not Found » (une route qu'il n'a pas) et une liste d'erreurs n'en sont pas. `sinon` : celle de
// l'appelant quand recharger la page perdrait quelque chose (le code d'un lien, un texte tapé).
function erreurDe(res, sinon) {
  const D = res.data || {};
  return [D.error, D.detail].find((x) => typeof x === 'string' && x.trim() && x !== 'Not Found')
    || sinon || sansPhrase(res.status);
}

/* ── Un secret montré une fois : la clé d'API neuve, le lien d'activation ──
   Un seul bloc pour les deux, rendu dans `el` (un emplacement vide que
   l'appelant pose dans sa page). La valeur n'est PAS affichée en clair :
   un écran se partage en réunion. Elle n'entre même pas dans la page tant
   qu'on ne la demande pas — elle vit dans la fermeture des deux boutons :
   · « Copier » passe par navigator.clipboard, qui n'existe qu'en contexte
     sûr (https, ou localhost) ; son échec se DIT, et renvoie à « Afficher » ;
   · « Afficher » la révèle sur demande (et « Masquer » la recouvre) : c'est
     le recours quand le presse-papiers manque — une instance en http sur un
     réseau local.
   Puis UNE ligne de conseil, propre au secret. `titre` et `conseil` sont
   du texte (escHtml) ; dans le conseil, un passage entre accents graves
   est du CODE (une commande à recopier, un en-tête) : il se lit et se
   sélectionne comme tel. La valeur passe par textContent. */
const SECRET_MASQUE = '••••••••••••••••';

// Un texte dont les passages entre accents graves sont du code — tout échappé.
function texteAvecCode(t) {
  return String(t || '').split('`').map((x, i) => (i % 2 ? `<code class="secret-code">${escHtml(x)}</code>`
    : escHtml(x))).join('');
}

// Une date de la table des comptes : le jour, puis l'heure — chacun d'un bloc, la coupure entre les deux.
function dateDeuxLignes(iso) {
  const t = dateCompte(iso, true);
  const i = t.lastIndexOf(' à ');
  return i > 0 ? `<span class="admin-acces-date"><span class="admin-acces-jour">${escHtml(t.slice(0, i))}</span> <span
    class="admin-acces-heure">${escHtml(t.slice(i + 1))}</span></span>` : escHtml(t);
}

function rendreSecret(el, { titre, valeur, conseil }) {
  if (!el) return;
  el.innerHTML = `<b>${escHtml(titre)}</b>
    <div class="secret-ligne"><code class="secret-valeur">${SECRET_MASQUE}</code>
      <button type="button" class="vue-btn second petit secret-copier">Copier</button>
      <button type="button" class="vue-btn second petit secret-afficher">Afficher</button></div>
    <p class="dim">${texteAvecCode(conseil)}</p>
    <p class="secret-etat" role="status" aria-live="polite"></p>`;
  const code = el.querySelector('.secret-valeur');
  const etat = el.querySelector('.secret-etat');
  const afficher = el.querySelector('.secret-afficher');
  let montre = false;
  afficher.onclick = () => {
    montre = !montre;
    code.textContent = montre ? valeur : SECRET_MASQUE;
    afficher.textContent = montre ? 'Masquer' : 'Afficher';
  };
  el.querySelector('.secret-copier').onclick = async () => {
    try {
      await navigator.clipboard.writeText(valeur);
      etat.textContent = 'Copié dans le presse-papiers.';
    } catch (_e) {
      etat.textContent = 'La copie n’a pas marché. Cliquez sur « Afficher », puis copiez le texte vous-même.';
    }
  };
}

function ouvrirDialogue(titre) {
  const ov = $('#info-overlay') || buildInfoDialog();
  $('#info-title').textContent = titre;
  $('#info-body').innerHTML = '<div class="loading">chargement…</div>';
  ov.style.display = 'flex';
  return $('#info-body');
}

// Le presse-papiers ne s'ouvre qu'en https ou sur localhost : la personne copie elle-même.
const COPIE_IMPOSSIBLE = 'La copie n’a pas marché. Sélectionnez l’adresse et copiez-la vous-même.';

const NATURES_JETONS = { session: 'session de navigateur', cle: 'clé d’API', oauth: 'connexion Claude' };

/* Le lien d'activation d'un compte, tel que le serveur vient de le rendre
   (`{email, code, expire_le}`) : l'adresse de CE cockpit, le code dans le
   fragment. Il ne se montre qu'une fois (rendreSecret) — le re-rendu
   suivant ne l'a plus. L'échéance est celle du serveur : un premier lien
   vaut sept jours, un lien de réinitialisation un jour. */
function lienActivation(lien) {
  const origine = (typeof location !== 'undefined' && location && location.origin) || '';
  return `${origine}/#activer=${lien.code}`;
}

/* Le cockpit ouvert sur le poste (une boucle locale) : un lien d'activation
   émis ici pointe vers le poste lui-même — la personne qui le recevrait n'y
   trouverait rien. Le conseil le dit, et dit d'où vient le bon lien. */
function cockpitDuPoste() {
  const h = (typeof location !== 'undefined' && location && location.hostname) || '';
  return ['127.0.0.1', 'localhost', '::1', '[::1]'].includes(String(h).toLowerCase());
}

function conseilLien(lien) {
  const qui = lien.email || 'cette personne';
  if (cockpitDuPoste()) {
    return `Ce lien ne s’ouvre que sur cet ordinateur : ne l’envoyez pas. Une fois le cockpit en ligne, créez-y `
      + `un « Nouveau lien » pour ${qui}, ou préparez-le dans votre terminal : `
      + `\`.venv/bin/python -m core.comptes_core lien --email ${lien.email || '<email>'} --url https://<domaine>\`.`;
  }
  return `Envoyez-le à ${qui}, et à personne d’autre. Il sert une seule fois, jusqu’au ${
    dateCompte(String(lien.expire_le || ''), true)}.`;
}

/* ── Les pièces communes aux deux pages ─────────────────────────────────── */

// jfetch, mais une requête qui n'aboutit pas devient un refus lisible — jamais une promesse rejetée. Une lecture se
// réessaie ; une écriture a pu avoir lieu (réessayer créerait peut-être une seconde clé, une seconde invitation).
async function jfetchSur(url, opts) {
  try {
    return await jfetch(url, opts);
  } catch (_e) {
    const lecture = !opts || !opts.method || opts.method === 'GET';
    return { ok: false, status: 0, data: { error: lecture ? REESSAYEZ : ECRITURE_MUETTE } };
  }
}

// Le texte d'un champ nommé : sa valeur si le navigateur la tient, sinon son attribut.
function texteDuChamp(racine, nom) {
  const el = racine && typeof racine.querySelector === 'function' ? racine.querySelector(`[name="${nom}"]`) : null;
  if (!el) return '';
  if (typeof el.value === 'string') return el.value;
  return (typeof el.getAttribute === 'function' && el.getAttribute('value')) || '';
}

/* Le focus après un geste. Un bouton désactivé le temps d'une
   requête perd le focus (le navigateur le rend au <body>), un re-rendu
   détruit l'élément focalisé : le clavier repartait du haut de la page, et
   un message posé dans une zone tout juste insérée n'était souvent pas
   annoncé. Le focus PERDU revient au geste, ou va à ce qui dit son effet
   (le message, la clé neuve) — un élément focalisé se lit. Un focus que la
   personne a posé ailleurs entre-temps ne se vole pas. */
function focusPerdu() {
  if (typeof document === 'undefined') return false;
  const a = document.activeElement;
  return !a || a === document.body || a === document.documentElement || a.isConnected === false;
}

function focaliser(el) {
  if (!el || typeof el.focus !== 'function') return;
  // Un message, un titre : focalisable par le script seul.
  if (typeof el.hasAttribute === 'function' && !el.hasAttribute('tabindex')
      && !/^(BUTTON|A|INPUT|SELECT|TEXTAREA|SUMMARY)$/.test(String(el.tagName || '').toUpperCase())) {
    el.setAttribute('tabindex', '-1');
  }
  el.focus();
}

// Après un geste : le focus perdu va à `el`.
function rendreLeFocus(el) { if (focusPerdu()) focaliser(el); }

/* Un refus posé sans déplacer le focus (le geste le garde) : qu'il soit au
   moins à l'écran — sous une longue liste (les sessions d'un compte), il
   tombait plus bas que la fenêtre. `nearest` : rien ne bouge s'il s'y
   voit déjà. */
function montrerMessage(el) {
  if (el && typeof el.scrollIntoView === 'function') el.scrollIntoView({ block: 'nearest' });
}

// La clé, le lien montrés une fois : leur titre prend le focus perdu — il se lit, puis « Copier ».
function focaliserSecret(bloc) { rendreLeFocus(bloc && bloc.querySelector('b')); }

// Un message de formulaire : un succès dans la couleur du succès (`.ok`), un refus dans celle du refus.
function direMessage(el, texte, ok) {
  if (!el) return;
  el.textContent = texte || '';
  if (!el.classList) return;
  if (ok && texte) el.classList.add('ok');
  else el.classList.remove('ok');
}

/* Une heure que le SERVEUR a écrite — les jetons, le journal des accès, les
   comptes et leurs liens, le MCP : son heure murale, sans fuseau
   (« AAAA-MM-JJ HH:MM[:SS] »). `META.horloge.decalage` (minutes à l'est
   d'UTC) dit son fuseau quand il est FIXE — UTC dans le conteneur de la
   plateforme — : elle se dit alors à l'heure du NAVIGATEUR, sa date
   comprise (le journal d'un lecteur à Paris ne dit plus « 22:01 » pour
   minuit). Sans écart connu (null : un fuseau à heure d'été — le poste, où
   c'est déjà l'heure du navigateur —, ou un serveur qui ne sert pas
   `horloge`), telle quelle.
   → « AAAA-MM-JJ HH:MM », ou la valeur reçue quand ce n'en est pas une. */
function heureServeur(s) {
  const horloge = typeof META !== 'undefined' && META && META.horloge;
  const decalage = horloge && typeof horloge === 'object' ? horloge.decalage : null;
  const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/.exec(typeof s === 'string' ? s : '');
  if (!m || typeof decalage !== 'number' || !Number.isFinite(decalage)) return s;
  const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]) - decalage * 60000);
  if (Number.isNaN(+d)) return s;
  const deux = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${deux(d.getMonth() + 1)}-${deux(d.getDate())} ${deux(d.getHours())}:${
    deux(d.getMinutes())}`;
}

/* « 4 oct. 2026 », « 1er oct. 2026 » (et l'heure avec `heure`) depuis « AAAA-MM-JJ HH:MM » — une
   heure du serveur, dite à celle du navigateur quand on le peut
   (`heureServeur`) ; un texte illisible tel quel. */
function dateCompte(iso, heure) {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}))?/.exec(String(heureServeur(iso) || ''));
  if (!m || Number(m[2]) < 1 || Number(m[2]) > 12) return iso ? String(iso) : '—';
  const jour = `${m[3] === '01' ? '1er' : Number(m[3])} ${MOIS_COURTS[Number(m[2]) - 1]} ${m[1]}`;
  return heure && m[4] ? `${jour} à ${m[4]}:${m[5]}` : jour;
}

/* Le client d'une session, lisible : « Chrome · macOS » plutôt que
   l'en-tête User-Agent brut que le serveur a rangé (120 signes). Rien de
   reconnu : le texte tel quel, borné. */
function clientLisible(ua) {
  const t = typeof ua === 'string' ? ua.trim() : '';
  if (!t) return '';
  const nav = [[/Edg(?:e|A|iOS)?\//, 'Edge'], [/OPR\/|Opera/, 'Opera'], [/Firefox\/|FxiOS\//, 'Firefox'],
    [/Chrome\/|CriOS\//, 'Chrome'], [/Version\/[\d.]+.*Safari\//, 'Safari'], [/^curl\//i, 'curl'],
    [/python|httpx|aiohttp/i, 'Python']].find(([rx]) => rx.test(t));
  const os = [[/iPhone/, 'iPhone'], [/iPad/, 'iPad'], [/Android/, 'Android'], [/CrOS/, 'ChromeOS'],
    [/Mac OS X|Macintosh/, 'macOS'], [/Windows/, 'Windows'], [/Linux/, 'Linux']].find(([rx]) => rx.test(t));
  if (!nav && !os) return t.length > 60 ? `${t.slice(0, 59)}…` : t;
  return [nav && nav[1], os && os[1]].filter(Boolean).join(' · ');
}

// Une section d'une page de réglages : son titre et sa phrase à gauche, son contenu à droite.
function blocReglage(id, titre, intro, corps) {
  return `<section class="compte-bloc" id="${id}" aria-labelledby="${id}-titre">
      <div class="compte-bloc-tete"><h2 id="${id}-titre" tabindex="-1">${escHtml(titre)}</h2>${
  intro ? `<p class="vue-doux">${intro}</p>` : ''}</div>
      <div class="compte-bloc-corps">${corps}</div></section>`;
}

/* Copier un texte qui n'est PAS un secret (l'adresse du MCP) : il est déjà
   à l'écran ; l'échec du presse-papiers (http hors de localhost) se dit. */
function brancherCopie(bouton, valeur, etat) {
  if (!bouton) return;
  bouton.onclick = async () => {
    try {
      await navigator.clipboard.writeText(valeur);
      if (etat) etat.textContent = 'Adresse copiée dans le presse-papiers.';
    } catch (_e) {
      if (etat) {
        etat.textContent = COPIE_IMPOSSIBLE;
      }
    }
  };
}

/* ═══════════════════════════════════════════════════════════════════════
   « MON COMPTE » — la page de chaque compte

   Une PAGE du châssis (`#compte`), hors du menu des pages : le menu du compte
   l'ouvre (« Mon compte » ; `ouvrirMesJetons()` y mène aussi). Tout ce
   qu'un compte règle pour lui-même, au même endroit :

   1. l'identité — le prénom et le nom (PUT /api/session/identite) ;
      l'email, le profil et le rôle se lisent ici et se changent en
      Administration ;
   2. le mot de passe — l'actuel, le nouveau et sa confirmation (PUT
      /api/session, les règles de l'activation : 12 caractères au moins) ;
   3. les sessions — les vivantes, « Cette session » marquée, les autres
      révocables une à une ou toutes ensemble ;
   4. les clés d'API — créer (la clé montrée UNE fois, rendreSecret),
      lister, révoquer ;
   5. Claude — les connexions ouvertes, révocables, et « Connecter Claude » :
      l'adresse du MCP de ce cockpit (`META.mcp`) et les étapes.
   Le front ne décide rien : chaque geste est une requête, le refus du
   serveur s'affiche tel quel sous le geste qui l'a demandé, un 401
   recharge (la session est fermée : la connexion s'affiche).
   ═══════════════════════════════════════════════════════════════════════ */
const SECTIONS_COMPTE = [
  ['compte-identite', 'Identité'], ['compte-mdp', 'Mot de passe'], ['compte-sessions', 'Sessions'],
  ['compte-cles', 'Clés d’API'], ['compte-claude', 'Claude'],
];
let _seqCompte = 0;

/* Un email en titre se coupe à son arobase sur un écran étroit (un `<wbr>`
   après « @ ») : coupé par la feuille, il laissait « m » seul sur la
   seconde ligne de « …@example.com ». */
function titreCoupable(nom) {
  const t = String(nom || '');
  const i = t.indexOf('@');
  return i > 0 ? `${escHtml(t.slice(0, i + 1))}<wbr>${escHtml(t.slice(i + 1))}` : escHtml(t);
}

function htmlTeteCompte(C) {
  const nom = nomAfficheCompte(C);
  const email = String(C.email || '');
  const label = String(C.profil_label || C.profil || '');
  return `<div class="compte-tete">
      <span class="avatar-compte grand" aria-hidden="true">${escHtml(initialesCompte(C))}</span>
      <div class="compte-tete-texte">
        <p class="vue-surtitre">Mon compte</p>
        <h1 class="vue-titre compte-nom">${titreCoupable(nom)}</h1>
        ${email && email !== nom ? `<p class="compte-email">${escHtml(email)}</p>` : ''}
        <div class="vue-puces">${label ? `<span class="puce" title="${escHtml(String(C.profil || ''))}">Profil · ${
  escHtml(label)}</span>` : ''}${C.superadmin ? '<span class="puce puce-confirmer">Superadmin</span>' : ''}</div>
      </div></div>`;
}

function htmlIdentite(C) {
  const label = String(C.profil_label || C.profil || '');
  return `<form class="vue-carte dv-form compte-form" id="identite-form">
      <div class="dv-deux">
        <label>Prénom<input name="prenom" maxlength="80" autocomplete="given-name" value="${escHtml(C.prenom || '')}"></label>
        <label>Nom<input name="nom" maxlength="80" autocomplete="family-name" value="${escHtml(C.nom || '')}"></label>
      </div>
      <dl class="compte-faits">
        <div><dt>Email</dt><dd>${escHtml(String(C.email || ''))}</dd></div>
        <div><dt>Profil</dt><dd>${escHtml(label)}${C.profil && label !== C.profil
  ? ` <code class="compte-cle">${escHtml(String(C.profil))}</code>` : ''}</dd></div>
        <div><dt>Superadmin</dt><dd>${C.superadmin ? 'Oui, vous administrez les comptes' : 'Non'}</dd></div>
      </dl>
      <p class="dv-aide">Seul un superadmin peut changer l’email, le profil et le rôle, dans Administration › Comptes.</p>
      <div class="dv-form-pied"><button type="submit" class="vue-btn petit">Enregistrer</button>
        <span class="form-msg" role="status" aria-live="polite"></span></div>
    </form>`;
}

function htmlMotDePasse(C) {
  return `<form class="vue-carte dv-form compte-form" id="mdp-form">
      <input type="email" name="identifiant" autocomplete="username" value="${escHtml(String(C.email || ''))}" hidden>
      <label>Mot de passe actuel<input type="password" name="actuel" autocomplete="current-password" required></label>
      <div class="dv-deux">
        <label>Nouveau mot de passe<input type="password" name="nouveau" autocomplete="new-password" minlength="12"
          required aria-describedby="mdp-aide"></label>
        <label>Confirmation<input type="password" name="confirmation" autocomplete="new-password" minlength="12"
          required></label>
      </div>
      <p class="dv-aide" id="mdp-aide">12 caractères au moins. Si vous le changez, vos autres sessions et vos connexions
        Claude se ferment. Cette session et vos clés d’API restent ouvertes.</p>
      <div class="dv-form-pied"><button type="submit" class="vue-btn petit">Changer mon mot de passe</button>
        <span class="form-msg" role="status" aria-live="polite"></span></div>
    </form>`;
}

function htmlMonCompte(C) {
  const sommaire = SECTIONS_COMPTE.map(([id, t]) => `<button type="button" class="compte-ancre" data-ancre="${id}">${
    escHtml(t)}</button>`).join('');
  return `<div class="vue vue-compte">
    <header class="vue-entete compte-entete" id="compte-tete">${htmlTeteCompte(C)}</header>
    <nav class="compte-sommaire" aria-label="Sections de Mon compte">${sommaire}</nav>
    ${blocReglage('compte-identite', 'Identité', 'Votre nom dans le menu et la liste des comptes. Sans lui, '
      + 'votre email s’affiche.', htmlIdentite(C))}
    ${blocReglage('compte-mdp', 'Mot de passe', 'Vous seul le connaissez. Même un superadmin ne peut pas le voir.',
    htmlMotDePasse(C))}
    <div class="compte-jetons-hote" id="compte-jetons-hote"><p class="loading">chargement…</p></div>
  </div>`;
}

// Le sommaire : aller à une section, le focus sur son titre (un lecteur d'écran l'annonce).
function brancherAncres(racine) {
  racine.querySelectorAll('[data-ancre]').forEach((b) => {
    b.onclick = () => {
      const id = b.getAttribute('data-ancre');
      const cible = typeof document.getElementById === 'function' ? document.getElementById(id) : null;
      if (!cible) return;
      const calme = typeof window.matchMedia === 'function'
        && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      if (typeof cible.scrollIntoView === 'function') {
        cible.scrollIntoView({ behavior: calme ? 'auto' : 'smooth', block: 'start' });
      }
      const titre = cible.querySelector('h2');
      if (titre && typeof titre.focus === 'function') titre.focus({ preventScroll: true });
    };
  });
}

// L'en-tête de la page suit l'identité posée : le nom, l'avatar.
function majTeteCompte(racine) {
  const tete = racine && racine.querySelector('#compte-tete');
  if (tete && META && META.compte) tete.innerHTML = htmlTeteCompte(META.compte);
}

function brancherIdentite(racine) {
  const f = racine.querySelector('#identite-form');
  if (!f) return;
  const msg = f.querySelector('.form-msg');
  f.onsubmit = async (ev) => {
    if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
    const C = (META && META.compte) || {};
    // L'apostrophe droite d'un nom devient la typographique : le serveur refuse la droite.
    const lu = (nom) => texteDuChamp(f, nom).replace(/'/g, '’').trim();
    const corps = { prenom: lu('prenom'), nom: lu('nom') };
    if (corps.prenom === (C.prenom || '') && corps.nom === (C.nom || '')) {
      direMessage(msg, 'Rien n’a changé.', true);
      return;
    }
    const bouton = f.querySelector('button[type="submit"]');
    if (bouton) bouton.disabled = true;
    direMessage(msg, '');
    const r = await jfetchSur('/api/session/identite', { method: 'PUT', body: JSON.stringify(corps) });
    if (bouton) bouton.disabled = false;
    rendreLeFocus(bouton);
    if (r.status === 401) { location.reload(); return; }
    if (!r.ok) { direMessage(msg, erreurDe(r)); return; }
    const neuf = (r.data && r.data.compte) || null;
    if (neuf && META) META.compte = Object.assign({}, META.compte || {}, neuf);
    majMenuCompte();
    majTeteCompte(racine);
    for (const nom of ['prenom', 'nom']) {
      const champ = f.querySelector(`[name="${nom}"]`);
      if (champ && neuf) champ.value = neuf[nom] || '';
    }
    const nomme = neuf && (neuf.prenom || neuf.nom);
    direMessage(msg, nomme ? `Enregistré : le cockpit vous nomme « ${nomAfficheCompte(neuf)} ».`
      : 'Enregistré : le cockpit vous nomme par votre email.', true);
  };
}

function brancherMotDePasse(racine) {
  const f = racine.querySelector('#mdp-form');
  if (!f) return;
  const msg = f.querySelector('.form-msg');
  f.onsubmit = async (ev) => {
    if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
    const actuel = texteDuChamp(f, 'actuel');
    const nouveau = texteDuChamp(f, 'nouveau');
    // Les règles de l'activation, comptées comme le serveur compte (par caractère).
    if (Array.from(nouveau).length < 12) { direMessage(msg, 'mot de passe trop court : 12 caractères au moins'); return; }
    if (nouveau !== texteDuChamp(f, 'confirmation')) {
      direMessage(msg, 'les deux mots de passe sont différents : retapez la confirmation');
      return;
    }
    const bouton = f.querySelector('button[type="submit"]');
    if (bouton) bouton.disabled = true;
    direMessage(msg, '');
    /* L'appel reste écrit en toutes lettres : un test parcourt le front et
       exige qu'un mot de passe n'aille qu'à /api/session (le sien), à
       /api/activation ou à /api/premier-compte. */
    let r;
    try {
      r = await jfetch('/api/session', { method: 'PUT', body: JSON.stringify({
        mot_de_passe_actuel: actuel, mot_de_passe: nouveau }) });
    } catch (_e) {
      r = { ok: false, status: 0, data: { error: MOT_DE_PASSE_MUET } };
    }
    if (bouton) bouton.disabled = false;
    rendreLeFocus(bouton);
    // 401 « connexion requise » : la session est fermée. Un autre 401 dit le mot de passe actuel refusé.
    if (r.status === 401 && erreurDe(r) === 'connexion requise') { location.reload(); return; }
    if (!r.ok) { direMessage(msg, erreurDe(r, r.status >= 500 ? MOT_DE_PASSE_MUET : '')); return; }
    if (typeof f.reset === 'function') f.reset();
    direMessage(msg, 'Mot de passe changé — vos autres sessions et vos connexions Claude sont fermées.', true);
    // Les sessions fermées quittent la liste.
    await rendreMesJetons(racine.querySelector('#compte-jetons-hote'));
  };
}

/* Mon compte : la page entière. Le compte se relit (GET /api/session) —
   son nom a pu changer ailleurs —, les jetons ensuite. Une réponse tardive
   (on a changé de page entre-temps) ne s'écrit pas. */
async function rendreMonCompte(board) {
  const seq = ++_seqCompte;
  board.innerHTML = '<div class="vue vue-compte"><p class="loading">chargement…</p></div>';
  const lu = await jfetchSur('/api/session', { method: 'GET' });
  if (seq !== _seqCompte || currentTab !== 'compte') return false;
  if (lu.status === 401 || (lu.ok && !(lu.data && lu.data.compte))) { location.reload(); return false; }
  const frais = lu.ok ? lu.data.compte : null;
  if (frais && META) {
    META.compte = Object.assign({}, META.compte || {}, frais);
    majMenuCompte();
  }
  const C = frais || (META && META.compte);
  if (!C) { location.reload(); return false; }
  board.innerHTML = htmlMonCompte(C);
  const racine = board.querySelector('.vue-compte') || board;
  brancherAncres(racine);
  brancherIdentite(racine);
  brancherMotDePasse(racine);
  await rendreMesJetons(racine.querySelector('#compte-jetons-hote'));
  return true;
}

/* ── Mes jetons : les sessions, les clés d'API, les connexions Claude ──────
   Trois sections de Mon compte, d'une seule lecture (GET
   /api/session/jetons : les vivants, `courant` sur celui de cette page).
   `hote` : leur emplacement dans la page ; `neuve` : la clé que le serveur
   vient de rendre, montrée une fois (le rendu suivant ne l'a plus — sauf
   un « Réessayer », voir rendreMesJetons). */
// Le nom d'un jeton : le navigateur lisible d'une session, le nom donné à une clé, le client d'une connexion Claude.
function nomJeton(j) {
  if (j.nature === 'session') return clientLisible(j.client) || 'Navigateur';
  if (j.nature === 'oauth') return j.client || 'Claude';
  return j.client || 'Clé sans nom';
}

/* Un jeton qui n'ouvre plus : révoqué, ou échu — le SERVEUR en juge
   (`vivant`, à son heure). `expire_le` est une heure murale naïve, celle du
   serveur (UTC dans un conteneur) : comparée à l'horloge du navigateur, un
   jeton vivant passait pour échu à l'est d'UTC, et perdait « Révoquer ».
   Un serveur qui ne le dit pas : seul `revoque` compte. */
function jetonEteint(j) {
  return !!j.revoque || j.vivant === false;
}

/* Ce que la ligne d'un jeton dit de son usage — jamais une minute précise
   mais fausse : le serveur n'écrit `dernier_usage` qu'au premier usage
   puis au plus une fois par heure (le glissement). La session de cette
   page est « utilisée en ce moment » ; une clé qui n'a pas servi depuis sa
   création (`utilise: false`, jugé par le serveur à la seconde ; sans
   `utilise` : les deux dates à la même minute) « jamais utilisée » ;
   sinon le JOUR du dernier usage. Une connexion Claude se rafraîchit à son
   rythme (son usage passe par des jetons d'accès qui ne s'écrivent pas) :
   seulement le jour de son dernier rafraîchissement, s'il y en a eu un.
   → le morceau de la ligne, ou ''. */
function usageJeton(j) {
  if (j.courant) return 'utilisée en ce moment';
  const neuf = typeof j.utilise === 'boolean' ? !j.utilise
    : String(j.dernier_usage || '').slice(0, 16) === String(j.cree_le || '').slice(0, 16);
  if (neuf) return j.nature === 'cle' ? 'jamais utilisée' : '';
  return j.dernier_usage ? `dernier usage le ${dateCompte(j.dernier_usage)}` : '';
}

/* Une ligne de jeton — Mon compte et les jetons d'un compte dans
   l'administration : le pictogramme de sa nature, son nom, puis « Ouverte
   le … · dernier usage le … · expire le … » (dates lisibles), et son geste.
   `o.zone` : la section de Mon compte ; `o.attr` : l'attribut qui porte l'id
   du geste (`data-revoquer` par défaut) ; `o.nature` : la nature en tête de
   la ligne (une liste qui les mêle) ; `o.qui` : la personne, nommée dans le
   nom accessible du geste (une liste de plusieurs comptes). Une ligne qui
   porte un geste porte aussi la zone de son refus (`data-msg-jeton`) : il
   se lit sur la ligne du jeton, pas au pied d'une longue liste. */
function ligneJeton(j, nom, o = {}) {
  const premiere = (t) => t.charAt(0).toUpperCase() + t.slice(1);
  const morceaux = [];
  if (o.nature) morceaux.push(NATURES_JETONS[j.nature] || String(j.nature || ''));
  morceaux.push(`${j.nature === 'session' ? 'ouverte' : 'créée'} le ${dateCompte(j.cree_le, true)}`);
  const usage = usageJeton(j);
  if (usage) morceaux.push(usage);
  if (j.revoque) morceaux.push('révoquée');
  else morceaux.push(`${jetonEteint(j) ? 'expirée' : 'expire'} le ${dateCompte(j.expire_le)}`);
  const cible = o.qui ? `${nom} (${o.qui})` : nom;
  const geste = o.revocable && !j.revoque
    ? `<button type="button" class="vue-btn second petit" ${o.attr || 'data-revoquer'}="${escHtml(String(j.id))}"${
      o.zone ? ` data-zone="${o.zone}"` : ''} aria-label="${escHtml(`Révoquer : ${cible}`)}">Révoquer</button>` : '';
  return `<li class="compte-jeton${j.courant ? ' courant' : ''}${jetonEteint(j) ? ' eteint' : ''}">
      <span class="compte-jeton-ic" aria-hidden="true">${svgMenu(j.nature === 'session' ? 'ecran'
    : (j.nature === 'oauth' ? 'mcp' : 'cle'))}</span>
      <div class="compte-jeton-texte"><span class="compte-jeton-nom">${escHtml(nom)}${j.courant
    ? ' <span class="badge-etat badge-confirmer">Cette session</span>' : ''}</span>
        <span class="compte-jeton-meta">${escHtml(premiere(morceaux.join(' · ')))}</span>${geste
    ? '<p class="form-msg" role="status" aria-live="polite" tabindex="-1" data-msg-jeton></p>' : ''}</div>
      ${geste}
    </li>`;
}

/* `jetons` : la liste lue, ou `null` quand la lecture a échoué (`erreur`
   dit pourquoi). Les trois sections restent alors — leurs titres, leurs
   ancres, le formulaire d'une clé, « Connecter Claude » (l'adresse du MCP
   ne dépend pas des jetons) —, chacune avec le refus et « Réessayer » ; et
   la zone de message de chaque section : un geste qui a abouti avant une
   relecture en échec (une révocation) y dit son effet. `essai` : l'heure
   (« 14:05 ») d'un « Réessayer » qui a encore échoué — la page le dit,
   plutôt qu'un rendu identique qui laisserait croire que rien n'est parti. */
function htmlJetonsDuCompte(jetons, neuve, erreur, essai) {
  const lu = Array.isArray(jetons);
  const zoneMsg = (zone) => `<p class="form-msg" role="status" aria-live="polite" data-msg="${zone}" tabindex="-1"></p>`;
  // Le refus, dans chaque section ; seule la première l'annonce (une alerte, pas trois). Chaque
  // « Réessayer » nomme sa section (trois boutons du même nom ne se distinguaient pas).
  const panne = (quoi, annonce, zone) => `<div class="vue-alerte compte-panne"${annonce ? ' role="alert"' : ''}><p>${quoi}
      n’ont ${essai ? `toujours pas pu être lues (nouvel essai à ${escHtml(essai)})` : 'pas pu être lues'} : ${
  escHtml(erreur || 'le serveur ne répond pas')}.</p><button type="button" class="vue-btn second petit" data-reessayer
      aria-label="${escHtml(`Réessayer : ${quoi.charAt(0).toLowerCase()}${quoi.slice(1)}`)}">Réessayer</button></div>${
  zone ? zoneMsg(zone) : ''}`;
  const vivants = (lu ? jetons : []).filter((j) => !j.revoque);
  const sessions = vivants.filter((j) => j.nature === 'session')
    .sort((a, b) => Number(!!b.courant) - Number(!!a.courant));
  const cles = vivants.filter((j) => j.nature === 'cle');
  const claude = vivants.filter((j) => j.nature === 'oauth');
  const autres = sessions.filter((j) => !j.courant).length;
  const liste = (items, vide) => (items.length
    ? `<ul class="compte-jetons">${items.join('')}</ul>` : `<p class="compte-vide">${vide}</p>`);

  const blocSessions = lu ? `<div class="vue-carte compte-liste">
      ${liste(sessions.map((j) => ligneJeton(j, nomJeton(j), { zone: 'sessions', revocable: !j.courant })),
    'Aucune session ouverte.')}
      <div class="compte-liste-pied"><p class="vue-doux">Ce que vous révoquez cesse de marcher à sa
        prochaine utilisation.</p>${autres ? `<button type="button" class="vue-btn second petit" data-fermer-autres>Fermer
        toutes mes autres sessions</button>` : ''}</div>
      ${zoneMsg('sessions')}</div>`
    : panne('Vos sessions', true, 'sessions');

  /* Les clés : UNE carte — créer en tête, la liste dessous. L'état vide ne
     répète pas la phrase de la colonne de gauche. */
  const blocCles = `${neuve ? '<div class="secret-une-fois"></div>' : ''}
      <div class="vue-carte compte-liste compte-cles-carte">
        <form class="dv-form compte-form compte-cle-form" id="jeton-form">
          <label>Nouvelle clé d’API<input name="client" maxlength="120" required
            placeholder="à quoi elle sert : un script, un ordinateur…"></label>
          <div class="dv-form-pied"><button type="submit" class="vue-btn petit">Créer la clé</button>
            <span class="form-msg" role="status" aria-live="polite"></span></div></form>
        ${lu ? `${liste(cles.map((j) => ligneJeton(j, nomJeton(j), { zone: 'cles', revocable: true })),
    'Aucune clé d’API pour l’instant.')}
        ${zoneMsg('cles')}` : panne('Vos clés d’API', false, 'cles')}</div>`;

  const M = (typeof META !== 'undefined' && META && META.mcp && typeof META.mcp === 'object') ? META.mcp : null;
  const chemin = M && typeof M.chemin === 'string' && M.chemin.startsWith('/') ? M.chemin : '/mcp';
  const origine = (typeof location !== 'undefined' && location && location.origin) || '';
  const connecter = M && M.monte === true
    ? `<p class="vue-doux">L’adresse à donner à Claude :</p>
      <div class="compte-url"><code class="compte-url-valeur">${escHtml(origine + chemin)}</code>
        <button type="button" class="vue-btn second petit" data-copier-url>Copier</button></div>
      <p class="compte-url-etat" role="status" aria-live="polite"></p>
      <ol class="compte-etapes">
        <li>Dans Claude, ouvrez <b>Réglages</b>, puis <b>Connecteurs</b>.</li>
        <li>Choisissez <b>Ajouter un connecteur personnalisé</b>.</li>
        <li>Collez l’adresse ci-dessus, puis validez.</li>
        <li>Claude ouvre la page de connexion de ce cockpit : entrez avec votre email et votre mot de passe. La
          connexion apparaît alors dans la liste.</li></ol>
      ${cockpitDuPoste() ? `<p class="vue-alerte">Ce cockpit tourne sur votre ordinateur : Claude sur le web ne
        peut pas s’y connecter. Connectez-le au cockpit en ligne, à son adresse publique.</p>` : ''}`
    : `<p class="compte-vide">Claude ne peut pas se connecter à ce cockpit : son accès n’est pas en marche.
      ${(typeof META !== 'undefined' && META && META.compte && META.compte.superadmin
    && typeof ouvrirAdministration === 'function')
    ? 'La cause et la solution sont dans <button type="button" class="vue-lien compte-vers-mcp" '
      + 'data-vers-mcp>Administration › MCP</button>.'
    : 'Un superadmin peut le mettre en marche.'}</p>`;
  const blocClaude = `<div class="vue-carte compte-liste">
        <h3 class="compte-sous-titre">Connexions ouvertes</h3>
        ${lu ? liste(claude.map((j) => ligneJeton(j, nomJeton(j), { zone: 'claude', revocable: true })),
    'Aucune connexion Claude ouverte.') : panne('Vos connexions Claude')}
        <p class="vue-doux">Révoquer une connexion la ferme : Claude devra se reconnecter avec votre compte.</p>
        ${zoneMsg('claude')}</div>
      <div class="vue-carte compte-connecter"><h3 class="compte-sous-titre">Connecter Claude</h3>${connecter}</div>`;

  return blocReglage('compte-sessions', 'Sessions', 'Les navigateurs où vous êtes connecté. « Cette session » est celle '
    + 'de cette page.', blocSessions)
    + blocReglage('compte-cles', 'Clés d’API', 'Pour un script ou un connecteur. La clé s’envoie dans l’en-tête '
    + '<code>Authorization: Bearer</code>, et donne les mêmes droits que votre compte.', blocCles)
    + blocReglage('compte-claude', 'Claude', 'Votre Claude lit le cockpit à votre nom, avec vos droits.',
      blocClaude);
}

/* L'état de chaque zone de jetons (`hote`) : le numéro du dernier rendu
   demandé, la clé montrée une fois — `montree` dès qu'un rendu l'a
   écrite —, et `creation` tant qu'une clé se crée (sa requête, puis le
   rendu qui la montre). Une zone neuve (la page redessinée, quittée) n'a
   plus de clé. */
const _etatsJetons = new WeakMap();
function etatJetons(hote) {
  let e = _etatsJetons.get(hote);
  if (!e) { e = { seq: 0, cle: null, montree: false, creation: false }; _etatsJetons.set(hote, e); }
  return e;
}

/* Seul le DERNIER rendu demandé écrit la zone :
   un « Réessayer » qui traîne, dépassé par la création d'une clé,
   réécrivait la zone sans elle — le secret perdu pour de bon. La clé vit
   dans l'état de la zone, pas dans l'appel : le rendu qui écrit la montre
   si elle ne l'a pas encore été (et lui donne le focus), la garde pour un
   nouvel essai (`essai` : « Réessayer », juste sous elle, que le refus
   invite à presser) ; le rendu d'un autre geste ne l'a plus. */
async function rendreMesJetons(hote, neuve, essai) {
  if (!hote) return;
  const etat = etatJetons(hote);
  const seq = ++etat.seq;
  if (neuve) { etat.cle = neuve; etat.montree = false; }
  const res = await jfetchSur('/api/session/jetons');
  /* 401 sur la LISTE : la session vient d'être révoquée (souvent la sienne,
     depuis cette page même). On recharge — le serveur, lui, répond 200 au
     DELETE : il était encore authentifié quand il l'a reçu. */
  if (res.status === 401) { location.reload(); return; }
  if (seq !== etat.seq) return;
  if (etat.montree && !essai) etat.cle = null;
  const cle = etat.cle;
  // Illisible : les sections restent (le sommaire y mène), chacune dit le refus et propose « Réessayer ».
  const jetons = res.ok ? (Array.isArray(res.data && res.data.jetons) ? res.data.jetons : []) : null;
  const deux = (n) => String(n).padStart(2, '0');
  const maintenant = new Date();
  hote.innerHTML = htmlJetonsDuCompte(jetons, cle, res.ok ? '' : erreurDe(res),
    essai && !res.ok ? `${deux(maintenant.getHours())}:${deux(maintenant.getMinutes())}` : '');
  hote.querySelectorAll('[data-reessayer]').forEach((b) => {
    // Relue, la page rend le focus au titre de la section d'où l'on a réessayé.
    const section = b.closest('section');
    b.onclick = async () => {
      /* Une relecture à la fois : les trois « Réessayer » se désactivent et
         le disent, la zone se déclare occupée (aria-busy) — un second clic
         ne part plus en seconde requête. */
      if (hote.getAttribute('aria-busy') === 'true') return;
      hote.setAttribute('aria-busy', 'true');
      for (const x of hote.querySelectorAll('[data-reessayer]')) {
        x.disabled = true;
        x.removeAttribute('aria-label');
        x.textContent = 'Nouvel essai…';
      }
      try {
        await rendreMesJetons(hote, undefined, true);
      } finally {
        hote.removeAttribute('aria-busy');
      }
      rendreLeFocus(section && hote.querySelector(`#${section.id}-titre`));
    };
  });
  // La clé que le serveur vient de rendre : montrée une fois, et le focus à son titre la première fois.
  if (cle) {
    rendreSecret(hote.querySelector('.secret-une-fois'), {
      titre: 'Votre nouvelle clé d’API — elle ne sera plus jamais affichée.',
      valeur: cle,
      conseil: 'Votre script l’envoie dans l’en-tête `Authorization: Bearer …`, au cockpit comme à l’accès de Claude.',
    });
    if (!etat.montree) {
      focaliserSecret(hote.querySelector('.secret-une-fois'));
      /* La clé créée est montrée : la porte d'une autre se rouvre ICI, dans
         le rendu qui la montre — quel qu'il soit (celui de la création, ou un
         rendu venu entre-temps, une révocation) — et AVANT le formulaire
         ci-dessous, qui naît donc libre. */
      etat.creation = false;
    }
    etat.montree = true;
  }
  const msgDe = (zone) => hote.querySelector(`[data-msg="${zone}"]`);
  /* Re-rend dans l'état du SERVEUR, puis pose le message : APRÈS, sinon il
     part avec l'ancien DOM. La relecture en échec garde la zone (sous la
     panne) : le geste abouti s'y dit quand même, et prend le focus perdu. */
  const redireApres = async (zone, texte, ok) => {
    await rendreMesJetons(hote);
    direMessage(msgDe(zone), texte, ok);
    rendreLeFocus(msgDe(zone));
  };
  const form = hote.querySelector('#jeton-form');
  if (form) {
    /* Une clé à la fois : deux Entrée rapprochées
       créaient deux clés — la première vivante, listée, son secret jamais
       montré (seule la clé du dernier rendu l'est). Le bouton se désactive,
       la carte se dit occupée, et une seconde soumission ne part pas, de la
       requête JUSQU'AU rendu qui montre la clé : relâchée à la réponse du
       POST, la garde rouvrait la porte pendant la relecture de la liste, le
       formulaire encore là. Elle vit dans l'état de la zone :
       un formulaire redessiné entre-temps (une révocation) l'hérite. Elle ne
       se relâche qu'une fois la clé MONTRÉE : le rendu de
       la création, dépassé par celui d'une révocation, sortait sans rien
       écrire et relâchait quand même — la seconde Entrée créait une seconde
       clé, et la première ne se montrait jamais. Un refus la relâche
       aussitôt, et s'écrit dans le formulaire EN PLACE (celui d'un rendu
       venu pendant la requête, l'ancien étant détaché) ; le focus perdu
       revient à son bouton, ou va à la clé montrée une fois. */
    const occuper = (f, oui) => {
      const b = f.querySelector('button[type="submit"]');
      if (b) b.disabled = oui;
      if (oui) f.setAttribute('aria-busy', 'true');
      else f.removeAttribute('aria-busy');
    };
    if (etat.creation) occuper(form, true);
    form.onsubmit = async (ev) => {
      if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
      if (etat.creation) return;
      etat.creation = true;
      const msg = form.querySelector('.form-msg');
      const bouton = form.querySelector('button[type="submit"]');
      occuper(form, true);
      direMessage(msg, '');
      // Relâchée sur le formulaire EN PLACE (celui-ci, ou celui d'un rendu venu entre-temps).
      const relacher = () => {
        etat.creation = false;
        const ici = hote.querySelector('#jeton-form');
        if (ici) occuper(ici, false);
      };
      let r;
      try {
        r = await jfetchSur('/api/session/jetons', { method: 'POST',
          body: JSON.stringify({ client: texteDuChamp(form, 'client').trim() }) });
      } catch (e) { relacher(); throw e; }
      if (r.status === 401) { relacher(); location.reload(); return; }
      if (!r.ok) {
        relacher();
        const ici = hote.querySelector('#jeton-form') || form;
        rendreLeFocus(ici.querySelector('button[type="submit"]') || bouton);
        direMessage(ici.querySelector('.form-msg') || msg, erreurDe(r));
        return;
      }
      try {
        await rendreMesJetons(hote, r.data.jeton);
      } finally {
        // Dépassé, ce rendu n'a rien écrit : la clé attend le suivant, la garde aussi.
        if (etat.cle !== r.data.jeton || etat.montree) relacher();
      }
    };
  }
  hote.querySelectorAll('[data-revoquer]').forEach((b) => {
    b.onclick = async () => {
      const zone = b.getAttribute('data-zone') || 'sessions';
      b.disabled = true;
      direMessage(msgDe(zone), '');           // le message d'un geste d'avant ne se mêle pas à celui-ci
      const r = await jfetchSur(`/api/session/jetons/${b.getAttribute('data-revoquer')}`, { method: 'DELETE' });
      if (r.status === 401) { location.reload(); return; }
      if (!r.ok) {
        // Le refus, sur la ligne du jeton ; le geste réactivé reprend le focus perdu.
        const ligne = b.closest('li');
        const m = (ligne && ligne.querySelector('[data-msg-jeton]')) || msgDe(zone);
        b.disabled = false;
        rendreLeFocus(b);
        direMessage(m, erreurDe(r));
        montrerMessage(m);
        return;
      }
      await redireApres(zone, 'Accès révoqué.', true);
    };
  });
  const toutes = hote.querySelector('[data-fermer-autres]');
  if (toutes) {
    toutes.onclick = async () => {
      toutes.disabled = true;
      const autres = (jetons || []).filter((j) => j.nature === 'session' && !j.revoque && !j.courant);
      let refus = '';
      for (const j of autres) {
        const r = await jfetchSur(`/api/session/jetons/${j.id}`, { method: 'DELETE' });
        if (r.status === 401) { location.reload(); return; }
        if (!r.ok && r.status !== 404) refus = erreurDe(r);
      }
      await redireApres('sessions', refus || (autres.length > 1 ? `Vos ${autres.length} autres sessions sont fermées.`
        : 'Votre autre session est fermée.'), !refus);
    };
  }
  const copier = hote.querySelector('[data-copier-url]');
  const url = hote.querySelector('.compte-url-valeur');
  if (copier && url) brancherCopie(copier, url.textContent, hote.querySelector('.compte-url-etat'));
  const versMcp = hote.querySelector('[data-vers-mcp]');
  if (versMcp) versMcp.onclick = () => ouvrirAdministration('mcp');
}

/* `ouvrirMesJetons` — un nom qu'un code d'instance a pu appeler — mène à
   la page, comme l'entrée « Mon compte » du menu. */
function ouvrirMonCompte() { ouvrirPageReservee('compte'); }
async function ouvrirMesJetons() { ouvrirMonCompte(); }

/* Une page que le menu du compte propose est-elle servie ? `vues[cle] ===
   true`, dit par le serveur — ou, pour « Mon compte » et l'administration,
   une clé ABSENTE de `vues` et le compte qui les ouvre : le socle les repose après le `meta_extra` d'une instance
   qui remplace ses `vues`, mais un menu qui propose une page ne doit
   jamais se taire au clic. Un `false` dit par le serveur reste un refus ;
   chaque route de ces pages refuse elle-même un autre compte. */
function pageDuMenuServie(cle) {
  const vues = (META && META.vues && typeof META.vues === 'object') ? META.vues : {};
  if (vues[cle] === true) return true;
  if (Object.prototype.hasOwnProperty.call(vues, cle)) return false;
  const C = META && META.compte;
  if (cle === 'compte') return !!C;
  if (cle === 'admin') return !!(C && C.superadmin);
  return false;
}

/* Ouvrir une page réservée depuis le menu : son adresse (#compte,
   #admin/<onglet>) quand elle l'a. Un onglet de l'instance qui porte déjà
   la clé GARDE son adresse (VUES_RESERVEES) ; la page s'ouvre alors quand
   même, rendue en place, sans adresse — personne ne perd l'accès à son
   compte pour un nom d'onglet. */
function ouvrirPageReservee(cle, sous) {
  fermerPopovers();
  if (_licenceArret) return;
  if (vueActive(cle)) {
    allerVers(sous ? `${cle}/${sous}` : cle);
    return;
  }
  const board = $('#board');
  if (!pageDuMenuServie(cle) || typeof RENDUS_VUES[cle] !== 'function' || !board) return;
  fermerFenetreKpi(false);
  currentTab = cle;
  if (liveTimer) { clearInterval(liveTimer); liveTimer = null; }
  const ov = document.querySelector('#info-overlay');
  if (ov && ov.style) ov.style.display = 'none';
  marquerLiensNav('');
  marquerPorteActive();
  suivrePortes(cle);
  const tete = $('#page-tete');
  if (tete) tete.hidden = true;
  board.innerHTML = '';
  rendrePageReservee(board, cle, sous);
  if (typeof window.scrollTo === 'function') window.scrollTo(0, 0);
}

/* ═══════════════════════════════════════════════════════════════════════
   L'ADMINISTRATION — la coquille

   Une PAGE du châssis (`#admin`), hors du menu des pages, servie aux seuls
   superadmins (`vues.admin`) ; chaque route qu'elle appelle refuse
   elle-même un autre compte (403). Un SEGMENT d'onglets (role="tablist",
   flèches, Origine, Fin) ; l'onglet ouvert vit dans le hash
   (`#admin/comptes`, `#admin/profils`, `#admin/mcp`, `#admin/licence`,
   `#admin/journal`).

   Les onglets se listent À L'APPEL — pas de registre rempli au chargement :
   une déclaration de fonction est hissée, une `const` ne l'est pas. Un
   onglet dont la fonction n'existe pas n'apparaît pas (ni dans la page, ni
   dans le menu). Le contrat d'un rendu d'onglet :

     async function rendreAdminX(body, page)

   `body` : l'élément à remplir, NEUF à chaque rendu et vidé par la
   coquille (vide, il dit « chargement… » par la feuille) — une réponse
   tardive qui l'écrirait après un changement d'onglet écrit dans le vide ;
   `page.rafraichir()` rejoue le rendu de l'onglet ; `page.redemarrage()`
   affiche « Le cockpit redémarre… », sonde /api/meta jusqu'à son retour,
   puis rejoue le rendu (les gestes du poste qui écrivent .env ou
   .doctrine.json) ; `page.onglet` : la clé de l'onglet.
   ═══════════════════════════════════════════════════════════════════════ */
function ongletsAdmin() {
  return [
    { cle: 'comptes', label: 'Comptes', rendre: rendreAdminComptes },
    { cle: 'profils', label: 'Profils',
      rendre: typeof rendreAdminProfils === 'function' ? rendreAdminProfils : null },
    { cle: 'groupes', label: 'Groupes',
      rendre: typeof rendreAdminGroupes === 'function' ? rendreAdminGroupes : null },
    { cle: 'mcp', label: 'MCP',
      rendre: typeof rendreAdminMcp === 'function' ? rendreAdminMcp : null },
    { cle: 'licence', label: 'Licence',
      rendre: typeof rendreAdminLicence === 'function' ? rendreAdminLicence : null },
    { cle: 'invitations', label: 'Invitations',
      rendre: typeof rendreAdminInvitations === 'function' ? rendreAdminInvitations : null },
    { cle: 'journal', label: 'Journal', rendre: rendreAdminJournal },
  ].filter((o) => o.rendre);
}

function ouvrirAdministration(onglet) {
  const cle = ongletsAdmin().some((o) => o.cle === onglet) ? onglet : 'comptes';
  ouvrirPageReservee('admin', cle);
}

// L'ancien nom : « Comptes » ouvre l'onglet des comptes (ou du journal).
async function ouvrirComptes(onglet) { ouvrirAdministration(onglet === 'journal' ? 'journal' : 'comptes'); }

let _seqAdmin = 0;
// La sonde d'un redémarrage : toutes les `sondeMs` ; un retour qui ne suit aucune
// absence ne compte qu'après `surMs` (l'ancien serveur répond encore un instant) ;
// au-delà de `maxMs`, la page le dit.
const REDEMARRAGE = { sondeMs: 1500, surMs: 8000, maxMs: 120000 };

function htmlAdministration(onglets, actif) {
  return `<div class="vue vue-admin">
    <header class="vue-entete"><div>
      <h1 class="vue-titre">Administration</h1>
      <p class="vue-chapo">Réservé aux superadmins. Ce rôle ne montre aucune donnée de plus : c’est le profil qui en décide.</p>
    </div></header>
    <div class="subtab-nav admin-onglets" role="tablist" aria-label="Rubriques de l’administration">${onglets.map((o) => {
    const oui = o === actif;
    return `<button type="button" role="tab" class="subtab${oui ? ' active' : ''}" id="admin-onglet-${o.cle}"
        data-admin-onglet="${o.cle}" aria-selected="${oui}" aria-controls="admin-corps" tabindex="${oui ? 0 : -1}">${
  escHtml(o.label)}</button>`;
  }).join('')}</div>
    <div class="admin-corps" id="admin-corps" role="tabpanel" aria-labelledby="admin-onglet-${actif.cle}"></div>
  </div>`;
}

/* La page : l'en-tête, le segment, puis l'onglet demandé (le premier si
   la clé est inconnue, ou si sa page n'est pas chargée). */
function rendreAdministration(board, _cle, sous) {
  const onglets = ongletsAdmin();
  const actif = onglets.find((o) => o.cle === sous) || onglets[0];
  /* Un onglet inconnu, ou dont la page n'est pas chargée (#admin/profils
     sans rendreAdminProfils) : l'adresse dit l'onglet servi — sans entrée
     d'historique, et sans événement hashchange (rien ne se refait). */
  if (sous && sous !== actif.cle && vueActive('admin') && typeof history !== 'undefined' && history
      && typeof history.replaceState === 'function') {
    history.replaceState(history.state, '', `#admin/${actif.cle}`);
  }
  board.innerHTML = htmlAdministration(onglets, actif);
  const racine = board.querySelector('.vue-admin') || board;
  const corps = racine.querySelector('#admin-corps');
  const nav = racine.querySelector('.admin-onglets');
  const boutons = () => racine.querySelectorAll('[data-admin-onglet]');
  let courant = actif;
  const choisir = (o, focus) => {
    for (const b of boutons()) {
      const oui = b.getAttribute('data-admin-onglet') === o.cle;
      b.setAttribute('aria-selected', String(oui));
      b.setAttribute('tabindex', oui ? '0' : '-1');
      if (oui) b.classList.add('active'); else b.classList.remove('active');
      if (oui && focus && typeof b.focus === 'function') b.focus();
    }
    if (o === courant) return;
    courant = o;
    // Le hash suit l'onglet ; suivreLeHash le trouve déjà ouvert (currentSubtab).
    currentSubtab = o.cle;
    if (vueActive('admin') && typeof location !== 'undefined') location.hash = `admin/${o.cle}`;
    rendreOngletAdmin(corps, o);
  };
  for (const b of boutons()) {
    b.onclick = () => {
      const o = onglets.find((x) => x.cle === b.getAttribute('data-admin-onglet'));
      if (o) choisir(o, false);
    };
  }
  // Le clavier d'un segment d'onglets : ← → passent à l'onglet voisin, Origine et Fin aux bouts.
  if (nav) {
    nav.onkeydown = (ev) => {
      const i = onglets.indexOf(courant);
      const n = onglets.length;
      const cible = { ArrowRight: (i + 1) % n, ArrowLeft: (i - 1 + n) % n, Home: 0, End: n - 1 }[ev && ev.key];
      if (cible === undefined) return;
      if (typeof ev.preventDefault === 'function') ev.preventDefault();
      choisir(onglets[cible], true);
    };
  }
  return rendreOngletAdmin(corps, actif);
}

async function rendreOngletAdmin(corps, onglet) {
  const seq = ++_seqAdmin;
  currentSubtab = onglet.cle;
  if (!corps) return false;
  corps.setAttribute('aria-labelledby', `admin-onglet-${onglet.cle}`);
  for (const c of Array.from(corps.children || [])) if (c && typeof c.remove === 'function') c.remove();
  corps.innerHTML = '';
  const body = document.createElement('div');
  body.className = `admin-onglet admin-onglet-${onglet.cle}`;
  corps.appendChild(body);
  const vivant = () => seq === _seqAdmin && body.parentNode === corps && currentTab === 'admin';
  const page = {
    onglet: onglet.cle,
    rafraichir: () => (vivant() ? rendreOngletAdmin(corps, onglet) : Promise.resolve(false)),
    redemarrage: () => attendreRedemarrage(body, page, vivant),
  };
  try {
    await onglet.rendre(body, page);
  } catch (e) {
    console.warn(`administration, onglet ${onglet.cle} :`, e);
    if (vivant()) {
      body.innerHTML = `<div class="vue-alerte" role="alert">Cet onglet n’a pas pu s’afficher. ${RECHARGER}${
        detailTechnique((e && e.message) || String(e))}</div>`;
    }
  }
  return true;
}

/* « Le cockpit redémarre… » : un geste du poste a écrit .env ou
   .doctrine.json, le serveur se relance (il a répondu d'abord). La page
   sonde /api/meta ; au retour, elle relit ce qui a pu changer (le compte,
   le MCP, les pages) puis rejoue le rendu de l'onglet. Trop long : elle le
   dit, et propose de recharger. Quitter l'onglet arrête la sonde. */
async function attendreRedemarrage(body, page, vivant) {
  body.innerHTML = `<div class="admin-redemarre" role="status" aria-live="polite">
      <span class="admin-roue" aria-hidden="true"></span>
      <div><b>Le cockpit redémarre…</b><p class="vue-doux">Il relit ses réglages. La page revient dès qu’il
        répond.</p></div></div>`;
  const debut = Date.now();
  let tombe = false;
  for (;;) {
    await new Promise((ok) => setTimeout(ok, REDEMARRAGE.sondeMs));
    if (!vivant()) return false;
    let r = null;
    try { r = await fetch('/api/meta', { cache: 'no-store' }); } catch (_e) { r = null; }
    if (!vivant()) return false;
    if (r && r.status === 401) { location.reload(); return false; }
    if (r && r.ok && (tombe || Date.now() - debut >= REDEMARRAGE.surMs)) {
      try {
        const m = await r.json();
        for (const k of ['compte', 'mcp', 'vues', 'visibilite']) if (m && k in m) META[k] = m[k];
        majMenuCompte();
      } catch (_e) { /* la page se redessine quand même */ }
      break;
    }
    if (!r || !r.ok) tombe = true;
    if (Date.now() - debut >= REDEMARRAGE.maxMs) {
      body.innerHTML = `<div class="admin-redemarre" role="alert"><div><b>Le cockpit ne répond toujours pas.</b>
          <p class="vue-doux">Il peut encore démarrer : rechargez la page dans un instant. S’il ne revient pas,
          demandez à votre IA de le relancer.</p>
          <button type="button" class="vue-btn second petit" data-recharger>Recharger la page</button></div></div>`;
      const b = body.querySelector('[data-recharger]');
      if (b) b.onclick = () => location.reload();
      return false;
    }
  }
  return vivant() ? page.rafraichir() : false;
}

/* ── L'onglet « Comptes » : la liste, un compte neuf, le profil, les rôles, les jetons ──
   Un compte naît SANS mot de passe : la personne choisit le sien par son
   lien d'activation, que la réponse porte une fois — celle qui crée le
   compte ne le connaît jamais. Le profil se montre par son LIBELLÉ (sa clé
   au survol de la liste), la personne par son nom quand elle l'a posé.
   `lien` : le lien que le serveur vient de rendre, montré une fois. */
/* Les jetons d'un compte, dépliés sous sa ligne : les lignes de Mon
   compte (ligneJeton — sa nature, ses dates lisibles), pas une table dans
   la table — sur un téléphone, une table imbriquée perdait ses libellés.
   Les jetons qui n'ouvrent plus (révoqués, échus) se replient à part :
   chaque connexion crée une session, la liste d'un compte s'allonge de
   toutes celles d'avant. `qui` : l'email, nommé par chaque geste. Le
   message d'un geste (refus, effet) s'écrit DANS la cellule, sous ses
   gestes — pas sous toute la table, hors de vue. */
function htmlJetonsAdmin(jetons, id, qui) {
  const ouverts = jetons.filter((j) => !jetonEteint(j));
  const eteints = jetons.filter((j) => jetonEteint(j));
  const ligne = (j) => ligneJeton(j, nomJeton(j), { attr: 'data-revoquer-de', revocable: !jetonEteint(j), nature: true,
    qui });
  const s = eteints.length > 1 ? 's' : '';
  return `<div class="admin-jetons">
      ${ouverts.length ? `<ul class="compte-jetons">${ouverts.map(ligne).join('')}</ul>`
    : '<p class="compte-vide">Aucun accès ouvert : ni session, ni clé d’API, ni connexion Claude.</p>'}
      ${eteints.length ? `<details class="admin-jetons-eteints"><summary>${eteints.length} accès révoqué${s} ou
        expiré${s}</summary><ul class="compte-jetons">${eteints.map(ligne).join('')}</ul></details>` : ''}
      ${ouverts.length ? `<div class="admin-jetons-pied"><button type="button" class="vue-btn second petit"
        data-tout="${escHtml(String(id))}" aria-label="${escHtml(`Tout révoquer : ${qui}`)}">Tout
        révoquer</button></div>` : ''}
      <p class="form-msg" role="status" aria-live="polite" tabindex="-1" data-msg-jetons></p>
    </div>`;
}

// Un prénom ou un nom saisi : sans blancs autour, l'apostrophe droite devenue la typographique (le serveur refuse la droite).
function nomSaisi(form, champ) {
  return texteDuChamp(form, champ).replace(/'/g, '’').trim();
}

/* « Renommer » : le prénom et le nom d'un compte, posés par un superadmin
   (`PUT /api/comptes/{id}`, jugés comme ceux que la personne pose dans
   « Mon compte »). Un petit formulaire déplié sous la ligne, comme ses
   jetons : vider un champ l'efface — la personne est alors nommée par son
   email. Tout ce qui vient de la base passe par `escHtml`, en attributs
   entre guillemets doubles. */
function htmlRenommerCompte(c) {
  const id = escHtml(String(c.id));
  const qui = escHtml(String(c.email || ''));
  return `<form class="admin-renommer" data-renommer-form="${id}" aria-label="Renommer ${qui}">
      <label>Prénom<input type="text" name="prenom" maxlength="80" autocomplete="off" spellcheck="false"
        value="${escHtml(c.prenom || '')}"></label>
      <label>Nom<input type="text" name="nom" maxlength="80" autocomplete="off" spellcheck="false"
        value="${escHtml(c.nom || '')}"></label>
      <div class="admin-renommer-gestes"><button type="submit" class="vue-btn petit">Enregistrer</button>
        <button type="button" class="vue-btn second petit" data-renommer-annuler>Annuler</button></div>
      <p class="form-msg" role="status" aria-live="polite" tabindex="-1"></p>
      <p class="vue-doux admin-renommer-aide">Sans prénom ni nom, le cockpit affiche l’email de la personne.</p>
    </form>`;
}

/* Les gestes de « Renommer » sur la table des comptes : déplier (le focus
   au prénom), replier (Annuler : les valeurs d'avant, le focus au bouton),
   enregistrer — rien de changé ne part ; accepté, la table se relit et le
   message se dit sous la ligne (le focus y va) ; refusé, le refus du
   serveur tel quel dans le formulaire, qui reste ouvert ; son propre nom :
   le menu suit. */
function brancherRenommer(body, comptes, moi, direSousLaLigne, redireApres) {
  body.querySelectorAll('[data-renommer]').forEach((b) => {
    const id = b.getAttribute('data-renommer');
    const ligne = body.querySelector(`.renommer-de[data-renommer-pour="${id}"]`);
    const form = ligne && ligne.querySelector('form');
    if (!form) return;
    const c = comptes.find((x) => String(x.id) === String(id)) || {};
    const msg = form.querySelector('.form-msg');
    const ouvrir = (oui) => {
      ligne.hidden = !oui;
      b.setAttribute('aria-expanded', oui ? 'true' : 'false');
    };
    b.onclick = () => {
      if (!ligne.hidden) { ouvrir(false); return; }
      direMessage(msg, '');
      ouvrir(true);
      focaliser(form.querySelector('[name="prenom"]'));
    };
    const annuler = form.querySelector('[data-renommer-annuler]');
    if (annuler) {
      annuler.onclick = () => {
        for (const champ of ['prenom', 'nom']) {
          const el = form.querySelector(`[name="${champ}"]`);
          if (el) el.value = c[champ] || '';
        }
        direMessage(msg, '');
        ouvrir(false);
        focaliser(b);
      };
    }
    form.onsubmit = async (ev) => {
      if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
      const corps = { prenom: nomSaisi(form, 'prenom'), nom: nomSaisi(form, 'nom') };
      if (corps.prenom === (c.prenom || '') && corps.nom === (c.nom || '')) {
        direMessage(msg, 'Rien n’a changé.', true);
        return;
      }
      const bouton = form.querySelector('button[type="submit"]');
      if (bouton) bouton.disabled = true;
      direMessage(msg, '');
      const rr = await jfetchSur(`/api/comptes/${id}`, { method: 'PUT', body: JSON.stringify(corps) });
      if (bouton) bouton.disabled = false;
      if (rr.status === 401) { location.reload(); return; }
      if (!rr.ok) {
        rendreLeFocus(bouton);
        direMessage(msg, erreurDe(rr));
        montrerMessage(msg);
        return;
      }
      const neuf = Object.assign({ email: c.email }, (rr.data && rr.data.compte) || {});
      const nom = [neuf.prenom, neuf.nom].filter((x) => typeof x === 'string' && x.trim()).join(' ');
      // Son propre nom : le menu du compte le dit aussitôt.
      if (String(id) === String(moi) && typeof META !== 'undefined' && META && META.compte) {
        META.compte = Object.assign({}, META.compte, { prenom: neuf.prenom || null, nom: neuf.nom || null,
          nom_affiche: nom || META.compte.email });
        majMenuCompte();
      }
      await redireApres(id, nom ? `Enregistré : le cockpit nomme ${c.email || 'ce compte'} « ${nom} ».`
        : `Enregistré : le cockpit nomme ce compte par son email, ${c.email || ''}.`, true);
    };
  });
}

async function rendreAdminComptes(body, page, lien) {
  /* La zone qui ANNONCE le message d'un geste de ligne, posée une fois pour
     toutes hors de la table : la table se redessine sous elle (seul
     `.admin-comptes-contenu` se réécrit, comme `.mcp-contenu`). Une zone
     vivante par compte doublait les lignes de la table pour un lecteur
     d'écran — une ligne vide après chaque compte, rendue pour rester dans
     l'arbre ; une zone posée avec la table
     redessinée y entrerait avec son texte, et ne s'annoncerait pas. La
     première lecture dit qu'elle charge (`.loading`, comme `.mcp-contenu`) :
     la racine posée, l'onglet n'est plus `:empty`, et sa règle « chargement… »
     ne joue plus. */
  let contenu = body.querySelector('.admin-comptes-contenu');
  if (!contenu) {
    body.innerHTML = `<div class="admin-comptes-racine"><p class="lecteur-seul" data-comptes-annonce role="status"
        aria-live="polite"></p><div class="admin-comptes-contenu"><p class="loading">Chargement des comptes…</p></div>
      </div>`;
    contenu = body.querySelector('.admin-comptes-contenu');
  }
  const r = await jfetchSur('/api/comptes');
  if (r.status === 401) { location.reload(); return; }
  if (!r.ok) {
    contenu.innerHTML = `<p class="vue-alerte" role="alert">Les comptes n’ont pas pu être lus : ${escHtml(erreurDe(r))}</p>`;
    return;
  }
  const profils = (r.data.profils && typeof r.data.profils === 'object') ? r.data.profils : {};
  const libelle = (p) => (typeof profils[p] === 'string' && profils[p].trim() ? profils[p] : p);
  /* Au survol du choix : le libellé ENTIER (la table compacte borne le
     choix, un libellé long s'y coupe), puis la clé. */
  const titreProfil = (p) => (libelle(p) !== p ? `${libelle(p)} (${p})` : String(p || ''));
  const options = (courant) => {
    const cles = Object.keys(profils);
    // Un profil retiré de la déclaration reste choisi, sous sa clé : la liste ne ment pas.
    if (courant && !cles.includes(courant)) cles.push(courant);
    return cles.map((p) => `<option value="${escHtml(p)}"${p === courant ? ' selected' : ''}>${escHtml(libelle(p))}</option>`)
      .join('');
  };
  const moi = ((typeof META !== 'undefined' && META && META.compte) || {}).id;
  const comptes = Array.isArray(r.data.comptes) ? r.data.comptes : [];
  const enAttente = comptes.filter((c) => c.en_attente).length;
  const fermes = comptes.filter((c) => !c.actif).length;
  const techniques = comptes.filter((c) => c.technique).length;
  const compteur = [`${comptes.length} compte${comptes.length > 1 ? 's' : ''}`]
    .concat(enAttente ? [`${enAttente} en attente`] : [], fermes ? [`${fermes} fermé${fermes > 1 ? 's' : ''}`] : [],
      techniques ? [`${techniques} technique${techniques > 1 ? 's' : ''}`] : [])
    .join(' · ');
  /* Ce que l'abonnement compte, tel que le serveur le rend (les deux
     entiers qui montent à l'éditeur) : jamais recompté ici. */
  const decompte = (r.data.decompte && typeof r.data.decompte === 'object') ? r.data.decompte : null;
  const personnes = decompte && Number.isInteger(decompte.personnes) ? decompte.personnes : null;
  const comptees = personnes === null ? ''
    : ` Aujourd’hui : ${personnes} utilisateur${personnes > 1 ? 's' : ''} compté${personnes > 1 ? 's' : ''}.`;
  const attente = (c) => (c.en_attente
    ? ` <span class="badge-etat badge-confirmer">en attente d’activation</span>
        <span class="admin-lien-etat">${c.lien_expire_le
    ? `lien valable jusqu’au ${escHtml(dateCompte(String(c.lien_expire_le), true))}`
    : 'aucun lien valable : « Nouveau lien »'}</span>` : '');
  const ligne = (c) => {
    const nom = nomAfficheCompte(c);
    const email = String(c.email || '');
    const qui = escHtml(email);
    return `<tr data-id="${escHtml(String(c.id))}" class="${c.actif ? '' : 'compte-ferme'}">
        <td data-libelle="Personne"><div class="admin-personne">
          <span class="avatar-compte petit" aria-hidden="true">${escHtml(initialesCompte(c))}</span>
          <div class="admin-personne-texte"><span class="admin-nom">${titreCoupable(nom)}${c.id === moi
  ? ' <span class="dim">(moi)</span>' : ''}</span>${nom !== email ? `<span class="admin-email" title="${qui}">${qui}</span>`
    : ''}${
  attente(c)}</div></div></td>
        <td data-libelle="Profil"><select data-profil="${escHtml(String(c.id))}" aria-label="Profil de ${qui}"
          title="${escHtml(titreProfil(c.profil))}">${options(c.profil)}</select></td>
        <td data-libelle="Superadmin"><input type="checkbox" data-superadmin="${escHtml(String(c.id))}"
          aria-label="Superadmin : ${qui}"${c.superadmin ? ' checked' : ''}${c.id === moi ? ' disabled' : ''}></td>
        <td data-libelle="Actif"><input type="checkbox" data-actif="${escHtml(String(c.id))}"
          aria-label="Compte ouvert : ${qui}"${c.actif ? ' checked' : ''}${c.id === moi ? ' disabled' : ''}></td>
        <td data-libelle="Responsable de la BI"><input type="checkbox" data-responsable="${escHtml(String(c.id))}"
          aria-label="Responsable de la BI : ${qui}"${c.responsable_bi ? ' checked' : ''}></td>
        <td data-libelle="Technique"><input type="checkbox" data-technique="${escHtml(String(c.id))}"
          aria-label="Compte technique, non facturé : ${qui}"${c.technique ? ' checked' : ''}></td>
        <td data-libelle="Dernier accès" class="admin-acces">${c.dernier_acces ? dateDeuxLignes(c.dernier_acces)
  : '<span class="admin-jamais">jamais</span>'}</td>
        <td class="admin-actions"><div class="admin-gestes"><button type="button" class="vue-btn second petit"
          data-lien="${escHtml(String(c.id))}" aria-label="Nouveau lien : ${qui}">Nouveau lien</button>
          <button type="button" class="vue-btn second petit" data-jetons="${escHtml(String(c.id))}" aria-expanded="false"
          aria-label="Accès de ${qui}">Accès</button>
          <button type="button" class="vue-btn second petit" data-renommer="${escHtml(String(c.id))}"
          aria-expanded="false" aria-label="Renommer : ${qui}">Renommer</button></div></td></tr>
      <tr class="ligne-msg" data-msg-pour="${escHtml(String(c.id))}" hidden><td colspan="8"><p class="form-msg"
        tabindex="-1"></p></td></tr>
      <tr class="renommer-de" data-renommer-pour="${escHtml(String(c.id))}" hidden><td colspan="8">${
  htmlRenommerCompte(c)}</td></tr>
      <tr class="jetons-de" data-pour="${escHtml(String(c.id))}" hidden><td colspan="8"></td></tr>`;
  };
  contenu.innerHTML = `<div class="admin-comptes">
      ${lien ? '<div class="secret-une-fois"></div>' : ''}
      <section class="vue-carte admin-creer" aria-labelledby="admin-creer-titre">
        <div class="vue-carte-tete"><h2 id="admin-creer-titre">Inviter une personne</h2></div>
        <p class="vue-doux">Le compte est créé sans mot de passe : la personne choisit le sien avec son lien
          d’activation, qui sert une seule fois. Le prénom et le nom sont facultatifs : elle peut aussi les écrire
          elle-même, dans « Mon compte ».</p>
        <form class="admin-creer-form" id="compte-form">
          <label>Email<input type="email" name="email" required autocomplete="off" placeholder="prenom@exemple.fr"></label>
          <label class="admin-champ-nom">Prénom<input type="text" name="prenom" maxlength="80" autocomplete="off"
            spellcheck="false"></label>
          <label class="admin-champ-nom">Nom<input type="text" name="nom" maxlength="80" autocomplete="off"
            spellcheck="false"></label>
          <label class="admin-champ-profil">Profil<select name="profil">${options()}</select></label>
          <div class="admin-creer-pied">
            <label class="case"><input type="checkbox" name="superadmin"> Superadmin</label>
            <label class="case"><input type="checkbox" name="technique"> Compte technique, non facturé</label>
            <button type="submit" class="vue-btn petit">Créer le compte</button>
            <span class="form-msg" role="status" aria-live="polite"></span></div></form>
      </section>
      <section class="vue-carte admin-liste" aria-labelledby="admin-liste-titre">
        <div class="vue-carte-tete"><h2 id="admin-liste-titre">Les comptes</h2><span class="vue-doux">${compteur}</span></div>
        <div class="table-scroll admin-table-scroll"><table class="comptes-table admin-table"><thead><tr>
          <th>Personne</th><th>Profil</th><th class="admin-th-court">Superadmin</th><th class="admin-th-court">Actif</th>
          <th class="admin-th-court" title="Responsable de la BI">BI</th>
          <th class="admin-th-court" title="Compte technique, non facturé">Technique</th>
          <th class="admin-th-court">Dernier accès</th><th></th></tr></thead>
        <tbody>${comptes.map(ligne).join('') || '<tr><td colspan="8" class="dim">aucun compte</td></tr>'}</tbody></table></div>
        <p class="form-msg" id="comptes-msg" tabindex="-1"></p>
      </section>
      <ul class="admin-aide">
        <li>Le profil décide des données que la personne voit (ses droits SQL). Un superadmin a accès à cette page. Il
          peut aussi retirer une note, supprimer un tableau partagé ou officiel (jamais le modifier), lire toutes les
          demandes et y répondre, et tout recalculer. Il ne voit aucune donnée de plus.</li>
        <li>« Nouveau lien » sert aussi en cas de mot de passe oublié. Il annule le lien précédent ; le mot de passe
          actuel marche tant que la personne n’a pas utilisé le nouveau lien. Ce lien est valable un jour (le premier,
          sept jours). Quand la personne l’utilise, ses sessions, ses connexions Claude et ses clés d’API se ferment.</li>
        <li>Fermer un compte supprime ses accès, ses liens et son mot de passe. Pour le rouvrir, cochez « Actif »,
          puis envoyez un nouveau lien. Un superadmin ne peut ni fermer son compte, ni se retirer ce rôle lui-même.</li>
        <li>« BI » : cochez cette case pour le responsable de la BI. Cette personne répond aux demandes de l’équipe, décrit
          les données, crée des tables calculées, valide des KPI et rend des tableaux officiels pour toute l’entreprise. Elle
          ne voit aucune donnée de plus, et n’a pas les clés techniques. Tant que personne n’est coché, un superadmin tient ce rôle.</li>
        <li>« Technique » : cochez cette case pour un compte que personne n’utilise pour son travail, comme le compte
          d’essai d’un profil ou un compte de service. Il n’est pas compté parmi les utilisateurs. Sont comptés les
          comptes ouverts dont la personne a choisi son mot de passe, pas les comptes en attente ou fermés, ni les clés
          d’API, ni les connexions Claude.${comptees}</li>
      </ul>
    </div>`;
  if (lien) {
    rendreSecret(body.querySelector('.secret-une-fois'), {
      titre: `Le lien d’activation de ${lien.email || ''}. Copiez-le maintenant : il ne s’affichera plus.`,
      valeur: lienActivation(lien),
      conseil: conseilLien(lien),
    });
    focaliserSecret(body.querySelector('.secret-une-fois'));
  }
  /* Le message d'un geste s'écrit SOUS LA LIGNE de son compte : sous toute
     la table, il tombait hors de vue dès que la liste
     dépassait la fenêtre — et rien ne bougeait quand le geste gardait le
     focus. Il se VOIT là — la ligne cachée (`hidden`) tant qu'elle est
     vide : hors de l'arbre d'accessibilité, elle ne double pas les lignes
     de la table — et se LIT À VOIX HAUTE par la zone d'annonce
     (`[data-comptes-annonce]`), présente avant lui. Une ligne absente (le compte a quitté la liste) : la zone sous la
     table. → l'élément du message. */
  const direSousLaLigne = (id, texte, ok) => {
    const tr = body.querySelector(`.ligne-msg[data-msg-pour="${id}"]`);
    const m = (tr && tr.querySelector('.form-msg')) || body.querySelector('#comptes-msg');
    direMessage(m, texte, ok);
    if (tr) tr.hidden = !texte;
    const annonce = body.querySelector('[data-comptes-annonce]');
    if (annonce) annonce.textContent = texte || '';
    return m;
  };
  /* Re-rend la table dans l'état du SERVEUR, puis pose le message : APRÈS,
     sinon il part avec l'ancien DOM et devient invisible. */
  const redireApres = async (id, texte, ok) => {
    await rendreAdminComptes(body, page);
    rendreLeFocus(direSousLaLigne(id, texte, ok));
  };
  const modifier = async (id, corps) => {
    const rr = await jfetchSur(`/api/comptes/${id}`, { method: 'PUT', body: JSON.stringify(corps) });
    if (rr.status === 401) { location.reload(); return false; }
    /* Rouvert, un compte fermé est en attente (sa fermeture lui a retiré
       son mot de passe) : la ligne le montre, le message dit quoi faire —
       tels que le serveur les rend. */
    if (rr.ok && rr.data.en_attente) {
      await redireApres(id, `${rr.data.detail || ''} — à faire : ${rr.data.a_faire || ''}`, false);
      return true;
    }
    if (rr.ok) { direSousLaLigne(id, ''); return true; }
    // Refusé : le contrôle revient à sa valeur, le refus se lit sous sa ligne.
    await redireApres(id, erreurDe(rr), false);
    return false;
  };
  /* Le lien que la réponse porte, montré une fois : le compte créé (ou
     celui de la ligne) donne l'email, la réponse le code et l'échéance. */
  const montrerLien = async (email, activation) => {
    await rendreAdminComptes(body, page, activation && activation.code
      ? { email, code: activation.code, expire_le: activation.expire_le } : null);
  };
  const form = body.querySelector('#compte-form');
  form.onsubmit = async (ev) => {
    if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
    const sa = form.querySelector('[name="superadmin"]');
    const corps = { email: texteDuChamp(form, 'email').trim() };
    // Le prénom et le nom, s'ils sont saisis (l'apostrophe droite devient la typographique, que le serveur accepte).
    for (const champ of ['prenom', 'nom']) {
      const v = nomSaisi(form, champ);
      if (v) corps[champ] = v;
    }
    Object.assign(corps, { profil: texteDuChamp(form, 'profil'), superadmin: !!(sa && sa.checked) });
    // Coché seulement : un compte naît celui d'une personne, sans que le corps ait à le dire.
    const tech = form.querySelector('[name="technique"]');
    if (tech && tech.checked) corps.technique = true;
    const rr = await jfetchSur('/api/comptes', { method: 'POST', body: JSON.stringify(corps) });
    if (rr.status === 401) { location.reload(); return; }
    if (!rr.ok) { direMessage(form.querySelector('.form-msg'), erreurDe(rr)); return; }
    await montrerLien((rr.data.compte || {}).email, rr.data.activation);
    // Le compte et son lien sont faits, mais pas son nom (son écriture a échoué) : la page le dit, tel quel.
    if (rr.data.detail) direMessage(body.querySelector('#compte-form .form-msg'), String(rr.data.detail));
  };
  brancherRenommer(body, comptes, moi, direSousLaLigne, redireApres);
  body.querySelectorAll('[data-profil]').forEach((s) => {
    s.onchange = () => {
      s.setAttribute('title', titreProfil(s.value));
      return modifier(s.getAttribute('data-profil'), { profil: s.value });
    };
  });
  /* Un droit repris suspend des tableaux officiels : la ligne le dit, sans savoir s'il y en a
     (`tableaux_core.verifier` : un propriétaire fermé, ou qui n'engage plus toute l'entreprise,
     ce qu'un superadmin fait encore, `comptes_core.tenaient_la_bi`). */
  const compteDe = (id) => comptes.find((x) => String(x.id) === id) || {};
  body.querySelectorAll('[data-superadmin]').forEach((c) => {
    c.onchange = async () => {
      const id = c.getAttribute('data-superadmin');
      const coche = !!c.checked;
      if (!(await modifier(id, { superadmin: coche }))) return;
      compteDe(id).superadmin = coche;    // la table ne se relit pas : la case « BI » en dépend
      if (!coche && compteDe(id).responsable_bi !== true) {
        direSousLaLigne(id, 'Ce compte n’est plus superadmin. S’il a des tableaux officiels pour toute l’entreprise, '
          + 'ils n’engagent plus.', true);
      }
    };
  });
  body.querySelectorAll('[data-actif]').forEach((c) => {
    c.onchange = async () => {
      const id = c.getAttribute('data-actif');
      const coche = !!c.checked;
      if (await modifier(id, { actif: coche }) && !coche) {
        direSousLaLigne(id, 'Ce compte est fermé. S’il a des tableaux officiels, ils n’engagent plus.', true);
      }
    };
  });
  body.querySelectorAll('[data-responsable]').forEach((c) => {
    c.onchange = async () => {
      const id = c.getAttribute('data-responsable');
      const coche = !!c.checked;
      if (await modifier(id, { responsable_bi: coche })) {
        await redireApres(id, coche ? 'Ce compte est responsable de la BI. « Données » est dans son menu.'
          : `Ce compte n’est plus responsable de la BI. Ce qu’il a écrit reste.${
            compteDe(id).superadmin === true ? '' : ' Ses tableaux officiels pour toute l’entreprise n’engagent plus.'}`, true);
      }
    };
  });
  body.querySelectorAll('[data-technique]').forEach((c) => {
    /* Le décompte change avec la case : la table se relit dans l'état du
       serveur (le compteur, la phrase « utilisateurs comptés »), et la
       ligne dit ce que le geste a changé. */
    c.onchange = async () => {
      const id = c.getAttribute('data-technique');
      const coche = !!c.checked;
      if (await modifier(id, { technique: coche })) {
        await redireApres(id, coche ? 'Compte technique : il n’est plus compté parmi les utilisateurs.'
          : 'Compte d’une personne : il est compté parmi les utilisateurs dès qu’elle a choisi son mot de passe.',
        true);
      }
    };
  });
  body.querySelectorAll('[data-lien]').forEach((b) => {
    /* Un nouveau lien d'activation — premier mot de passe, ou oublié : le
       superadmin ne choisit jamais le mot de passe d'un autre, il lui
       transmet de quoi le choisir. Le refus du serveur (compte fermé : le
       rouvrir d'abord) s'affiche tel quel. */
    b.onclick = async () => {
      const id = b.getAttribute('data-lien');
      b.disabled = true;
      direSousLaLigne(id, '');
      const rr = await jfetchSur(`/api/comptes/${id}/activation`, { method: 'POST', body: '{}' });
      if (rr.status === 401) { location.reload(); return; }
      if (!rr.ok) {
        b.disabled = false;
        rendreLeFocus(b);
        montrerMessage(direSousLaLigne(id, erreurDe(rr)));
        return;
      }
      const c = comptes.find((x) => String(x.id) === String(id)) || {};
      await montrerLien(c.email, rr.data.activation);
    };
  });
  body.querySelectorAll('[data-jetons]').forEach((b) => {
    const id = b.getAttribute('data-jetons');
    const ligneJetons = body.querySelector(`.jetons-de[data-pour="${id}"]`);
    const qui = String((comptes.find((x) => String(x.id) === String(id)) || {}).email || '');
    /* Les jetons, (re)lus dans la ligne dépliée ; → vrai s'ils se lisent.
       La réponse d'un geste se LIT : un jeton déjà révoqué (404) ou une
       base qui ne répond pas (503) ne passent pas pour un succès. Et si le
       superadmin vient de révoquer sa propre session, la requête suivante
       rend 401 : on recharge. */
    const deplier = async () => {
      const cell = ligneJetons.querySelector('td');
      cell.innerHTML = '<p class="loading">chargement…</p>';
      ligneJetons.hidden = false;
      b.setAttribute('aria-expanded', 'true');
      const rr = await jfetchSur(`/api/comptes/${id}/jetons`);
      if (rr.status === 401) { location.reload(); return false; }
      if (!rr.ok) { cell.innerHTML = `<div class="error">${escHtml(erreurDe(rr))}</div>`; return false; }
      cell.innerHTML = htmlJetonsAdmin(Array.isArray(rr.data.jetons) ? rr.data.jetons : [], id, qui);
      const msgJetons = () => cell.querySelector('[data-msg-jetons]');
      const revoquer = async (geste, url, fait) => {
        // Le refus d'un jeton se lit sur SA ligne ; celui de « Tout révoquer », au pied, sous le geste.
        const ligne = geste.closest('li');
        const refus = (ligne && ligne.querySelector('[data-msg-jeton]')) || msgJetons();
        geste.disabled = true;
        direMessage(refus, '');
        direMessage(msgJetons(), '');
        const d = await jfetchSur(url, { method: 'DELETE' });
        if (d.status === 401) { location.reload(); return; }
        if (!d.ok) {
          // Refusé : le geste reste et reprend le focus perdu ; son refus se lit à côté, à l'écran.
          geste.disabled = false;
          rendreLeFocus(geste);
          direMessage(refus, erreurDe(d));
          montrerMessage(refus);
          return;
        }
        /* La liste se relit ; le message qui dit l'effet s'y pose (ou sous
           la ligne, si elle ne se relit pas) et prend le focus perdu. */
        const lu = await deplier();
        const m = lu ? msgJetons() : direSousLaLigne(id, fait, true);
        if (lu) direMessage(m, fait, true);
        rendreLeFocus(m);
      };
      cell.querySelectorAll('[data-revoquer-de]').forEach((x) => {
        x.onclick = () => revoquer(x, `/api/comptes/${id}/jetons/${x.getAttribute('data-revoquer-de')}`,
          'Accès révoqué.');
      });
      const tout = cell.querySelector('[data-tout]');
      // Tout révoquer : le message dit l'effet sur TOUS les jetons (et le serveur annule aussi ses liens d'activation).
      if (tout) {
        tout.onclick = () => revoquer(tout, `/api/comptes/${id}/jetons`,
          `Tous les accès de ${qui} sont révoqués.`);
      }
      return true;
    };
    b.onclick = async () => {
      if (!ligneJetons.hidden) { ligneJetons.hidden = true; b.setAttribute('aria-expanded', 'false'); return; }
      await deplier();
    };
  });
}

/* ── L'onglet « Journal » : qui a vu quoi ─────────────────────────────────
   Le journal des accès sur 7, 30, 90 ou 180 jours (le serveur le borne à
   180 jours). Les lignes servies sont les 500 plus récentes ; chaque lecture
   de KPI en écrit une, une instance active les dépasse en un jour : le
   TOTAL et les refus de la fenêtre viennent du serveur (`total`, `refus`),
   jamais du nombre de lignes reçues. « Refus seulement » ne lit que les
   refus (`quoi=refus`) — une série de connexions refusées, plus ancienne
   que les 500 dernières lectures, reste lisible. `jours` : la fenêtre (30
   par défaut) ; `seulsRefus` : le filtre. */
const JOURS_JOURNAL = [7, 30, 90, 180];
const LIGNES_JOURNAL = 500;

function nombreJournal(n) { return Number(n).toLocaleString('fr-FR'); }

/* La phrase du journal : ce que la fenêtre compte (le serveur le compte),
   puis ce que la table en montre. Sans compte du serveur, la page ne
   prétend rien : 500 lignes reçues sont « les plus récentes », pas le
   total. */
function resumeJournal(n, data, lignes, seulsRefus) {
  const s = (k) => (k > 1 ? 's' : '');
  const nb = nombreJournal;
  const total = Number.isInteger(data.total) ? data.total : null;
  const refus = Number.isInteger(data.refus) ? data.refus : null;
  const montre = lignes.length;
  const recus = lignes.filter((l) => l.quoi === 'refus').length;
  // Ce que la fenêtre compte, puis la part montrée quand ce n'est qu'une part.
  let compte;
  let part = null;
  if (total === null) {
    compte = montre >= LIGNES_JOURNAL
      ? `${seulsRefus ? 'les refus les plus récents' : 'les lignes les plus récentes'}, ${nb(montre)} — `
        + `la période en compte peut-être davantage${!seulsRefus && recus ? ` ; ${nb(recus)} refus parmi elles` : ''}`
      : `${nb(montre)} ${seulsRefus ? 'refus' : `ligne${s(montre)}`}${!seulsRefus && recus ? `, dont ${nb(recus)} refus`
        : ''}`;
  } else if (seulsRefus) {
    const r = refus === null ? montre : refus;
    compte = `${nb(r)} refus, sur ${nb(total)} ligne${s(total)} en tout`;
    if (montre < r) part = `Ci-dessous, les ${nb(montre)} plus récents`;
  } else {
    compte = `${nb(total)} ligne${s(total)}${refus ? `, dont ${nb(refus)} refus` : ''}`;
    if (montre < total) part = `Ci-dessous, les ${nb(montre)} plus récentes`;
  }
  return `<p class="vue-doux admin-journal-resume">${escHtml(`Qui a vu quoi, sur ${n} jours : ${compte}. ${
    part || 'Les plus récentes d’abord'} ; le journal garde 180 jours.`)}</p>`;
}

/* Ce que dit chaque ligne du journal, lisible : la nature (`quoi`) en mots
   du cockpit, le profil par son LIBELLÉ (sa clé en bulle, comme dans
   « Comptes » et le menu), la carte lue par son TITRE (sa clé en bulle) et
   sa période en mois. Une valeur inconnue reste telle quelle, échappée. */
const QUOI_JOURNAL = { kpi: 'carte', kpi_sql: 'KPI en SQL', refresh: 'recalcul', connexion: 'connexion',
  deconnexion: 'déconnexion', compte: 'compte', jeton: 'accès', tableau: 'tableau', note: 'note',
  rapport: 'rapport', doctrine: 'doctrine', groupe: 'groupe', proposition: 'proposition', demande: 'demande', mcp: 'MCP',
  champs: 'champs', table_calculee: 'table calculée' };
const PAS_JOURNAL = 20;

function detailJournal(l) {
  const brut = String(l.detail || '');
  // Une connexion range le navigateur (son User-Agent) : lisible, l'en-tête brut au survol.
  if (l.quoi === 'connexion' && brut) return `<span title="${escHtml(brut)}">${escHtml(clientLisible(brut))}</span>`;
  // Une clé de licence demandée range l'état du core (« a_jour ») : en mots, comme sur la page Licence. Ses jours aussi.
  if (l.quoi === 'licence') {
    const a = /^actualisation : ([a-z_]+)(.*)$/.exec(brut);
    const dit = a && Object.prototype.hasOwnProperty.call(ETATS_ACTUALISATION, a[1]) ? ETATS_ACTUALISATION[a[1]] + a[2] : brut;
    return escHtml(dit.replace(/\b\d{4}-\d{2}-\d{2}\b/g, jourLicence));
  }
  // Un rapport ouvert range son mois.
  if (l.quoi === 'rapport' && PERIODE_MOIS_RX.test(brut)) return escHtml(periodeLibelle({ debut: brut, fin: brut }));
  const m = l.quoi === 'kpi' ? /^(\S+)(?: (\d{4}-\d{2}):(\d{4}-\d{2}))?$/.exec(brut) : null;
  if (!m) return escHtml(brut === 'refresh' ? 'tout recalculer' : brut.replace(/^kpi_sql : /, 'KPI en SQL : '));
  const k = typeof kpiParCle === 'function' ? kpiParCle(m[1]) : null;
  const titre = !k ? m[1] : (estKpiSql(k) ? titreSql(k) : String(k.title || k.key || ''));
  const periode = m[2] && m[3] ? ` · ${periodeLibelle({ debut: m[2], fin: m[3] })}` : '';
  return `<span title="${escHtml(brut)}">${escHtml(titre)}${escHtml(periode)}</span>`;
}

// Le jour d'une ligne (« AAAA-MM-JJ », à l'heure du navigateur), ou '' ; son heure (« 20:32 »), ou la valeur reçue.
function jourJournal(ts) {
  const t = String(heureServeur(ts) || '');
  return /^\d{4}-\d{2}-\d{2}/.test(t) ? t.slice(0, 10) : '';
}
function heureJournal(ts) {
  const m = /^\d{4}-\d{2}-\d{2}[ T](\d{2}:\d{2})/.exec(String(heureServeur(ts) || ''));
  return m ? m[1] : String(ts || '—');
}

/* Les lignes du journal, regroupées par JOUR (un intertitre de date,
   l'heure seule sur la ligne), `n` au plus : « Voir plus » en ajoute
   PAS_JOURNAL. Sans cela, la page serait très longue sur un téléphone.
   `libelles` : le libellé de chaque profil (le serveur les donne avec les
   lignes). */
function lignesJournalHtml(lignes, n, libelles) {
  let jour = null;
  const out = [];
  for (const l of lignes.slice(0, n)) {
    const j = jourJournal(l.ts);
    if (j && j !== jour) {
      out.push(`<tr class="journal-jour"><th colspan="5" scope="colgroup">${escHtml(dateCompte(j))}</th></tr>`);
      jour = j;
    }
    const profil = l.profil ? String(l.profil) : '';
    const libelle = profil && libelles && typeof libelles[profil] === 'string' && libelles[profil].trim()
      ? libelles[profil] : '';
    out.push(`<tr class="${l.quoi === 'refus' ? 'journal-refus' : ''}">
        <td data-libelle="Quand" class="admin-quand">${escHtml(heureJournal(l.ts))}</td>
        <td data-libelle="Qui" class="admin-qui">${escHtml(l.email || '—')}</td>
        <td data-libelle="Profil" class="journal-profil">${libelle && libelle !== profil
    ? `<span title="${escHtml(profil)}">${escHtml(libelle)}</span>` : escHtml(profil || '—')}</td>
        <td data-libelle="Quoi" class="journal-quoi">${l.quoi === 'refus' ? '<span class="badge-etat badge-refus">refus</span>'
    : escHtml(QUOI_JOURNAL[l.quoi] || l.quoi || '')}</td>
        <td data-libelle="Détail" class="admin-detail">${detailJournal(l)}</td></tr>`);
  }
  return out.join('');
}

async function rendreAdminJournal(body, page, jours, seulsRefus, geste) {
  const n = JOURS_JOURNAL.includes(jours) ? jours : 30;
  const filtre = seulsRefus === true;
  /* Le DERNIER choix gagne : « 7 jours » puis
     « 180 jours », la réponse des 7 jours arrivée après celle des 180
     écrasait la page — « 7 jours » actif, alors que le dernier clic était
     180. Un jeton par corps d'onglet : une réponse qui n'est plus la
     dernière demandée n'écrit rien. */
  const jeton = String(Number((body.dataset && body.dataset.journal) || 0) + 1);
  if (body.dataset) body.dataset.journal = jeton;
  const r = await jfetchSur(`/api/comptes/journal?jours=${n}&limite=${LIGNES_JOURNAL}${filtre ? '&quoi=refus' : ''}`);
  if (body.dataset && body.dataset.journal !== jeton) return;
  if (r.status === 401) { location.reload(); return; }
  const segment = `<div class="subtab-nav admin-jours" role="group" aria-label="Période du journal">${
    JOURS_JOURNAL.map((j) => `<button type="button" class="subtab${j === n ? ' active' : ''}" data-jours="${j}"
      aria-pressed="${j === n}">${j} jours</button>`).join('')}</div>
    <button type="button" class="vue-btn second petit admin-filtre" data-refus-seuls aria-pressed="${filtre}">Refus
      seulement</button>`;
  let contenu;
  let resume = '';
  let lignes = [];
  let libelles = {};
  if (!r.ok) {
    contenu = `<p class="vue-alerte" role="alert">Le journal n’a pas pu être lu : ${escHtml(erreurDe(r))}</p>`;
  } else {
    lignes = Array.isArray(r.data.lignes) ? r.data.lignes : [];
    libelles = r.data.profils && typeof r.data.profils === 'object' ? r.data.profils : {};
    resume = resumeJournal(n, r.data || {}, lignes, filtre);
    contenu = `<div class="table-scroll admin-table-scroll"><table class="comptes-table admin-table
        admin-table-journal"><thead><tr><th>Quand</th><th>Qui</th><th>Profil</th><th>Quoi</th><th>Détail</th></tr></thead>
      <tbody>${lignesJournalHtml(lignes, PAS_JOURNAL, libelles)
      || `<tr><td colspan="5" class="dim">${filtre ? 'aucun refus sur cette période'
        : 'rien sur cette période'}</td></tr>`}</tbody></table></div>
      <div class="journal-plus" hidden><button type="button" class="vue-btn second petit" data-journal-plus></button>
        <span class="vue-doux" role="status" aria-live="polite"></span></div>`;
  }
  body.innerHTML = `<div class="admin-journal"><section class="vue-carte admin-liste admin-journal-carte"
      aria-labelledby="journal-titre">
      <div class="vue-carte-tete admin-barre"><h2 id="journal-titre" tabindex="-1">Le journal des accès</h2>
        <div class="admin-journal-choix">${segment}</div></div>
      ${resume}${contenu}</section></div>`;
  body.querySelectorAll('[data-jours]').forEach((b) => {
    b.onclick = () => rendreAdminJournal(body, page, Number(b.getAttribute('data-jours')), filtre, 'jours');
  });
  const bascule = body.querySelector('[data-refus-seuls]');
  if (bascule) bascule.onclick = () => rendreAdminJournal(body, page, n, !filtre, 'refus');
  /* « Voir plus » : les lignes déjà reçues (500 au plus), PAS_JOURNAL de plus
     à chaque fois — sans relire le serveur. Le compte de ce qui est montré
     se lit à voix haute. */
  const plus = body.querySelector('.journal-plus');
  let montrees = Math.min(PAS_JOURNAL, lignes.length);
  const majPlus = () => {
    if (!plus) return;
    const reste = lignes.length - montrees;
    plus.hidden = reste <= 0;
    const b = plus.querySelector('[data-journal-plus]');
    if (b) b.textContent = `Voir ${Math.min(PAS_JOURNAL, reste)} de plus`;
    const dit = plus.querySelector('.vue-doux');
    if (dit) dit.textContent = `${nombreJournal(montrees)} sur ${nombreJournal(lignes.length)}`;
  };
  majPlus();
  const voirPlus = plus && plus.querySelector('[data-journal-plus]');
  if (voirPlus) {
    voirPlus.onclick = () => {
      montrees = Math.min(lignes.length, montrees + PAS_JOURNAL);
      const tbody = body.querySelector('.admin-table-journal tbody');
      if (tbody) tbody.innerHTML = lignesJournalHtml(lignes, montrees, libelles);
      majPlus();
      // Tout est montré : le bouton disparaît, le focus (qui y était) va au titre du journal.
      if (plus.hidden) rendreLeFocus(body.querySelector('#journal-titre'));
    };
  }
  // Redessiné par un geste : le focus perdu revient au bouton pressé.
  if (geste) rendreLeFocus(geste === 'refus' ? bascule : body.querySelector(`[data-jours="${n}"]`));
}

/* Les deux pages s'enregistrent comme les autres pages du châssis
   (cards.js) : `showTab` les rend quand le serveur les annonce. */
registerVue('compte', rendreMonCompte);
registerVue('admin', rendreAdministration);

/* ═══ L'ADMINISTRATION DU MCP — l'onglet « MCP » (superadmin) ═════════════
   Un onglet de la page « Administration » (`#admin/mcp`) : la coquille liste
   ses onglets à l'appel (`ongletsAdmin`) et appelle
   `rendreAdminMcp(body, page)` — `body` vidé par elle, `page` =
   { rafraichir(), redemarrage() }. Rien d'autre n'est branché : cette
   déclaration suffit à faire paraître l'onglet et son entrée du menu.

   Ce qu'il montre vient de GET /api/mcp :
   l'état du serveur, l'adresse à coller dans Claude, l'accès ouvert ou
   fermé, les outils, les connexions Claude, les clients enregistrés,
   l'usage et ce que chaque profil y lit. Chaque geste est UNE requête ; le
   refus du serveur s'affiche tel quel, dans la section du geste, le succès
   en couleur de succès, et le focus revient où il était — au bouton pressé
   sur un refus. Le temps de la requête, la page se dit occupée (à l'œil et
   à voix haute, d'une couleur neutre) et le bouton pressé garde le focus,
   visible. Un serveur qui ne répond pas (le réseau, un redémarrage) se dit
   de même, et rend la page utilisable ; un geste passé dont la relecture
   échoue corrige l'état que la page garde de la réponse du serveur, et
   s'en redessine. Un outil fermé ou rouvert envoie la liste entière des
   outils fermés ET celle qu'il a vue (`si_inchange`) : changée entre-temps
   par un autre superadmin ou par la ligne de commande, le serveur refuse
   (409, rien ne s'écrit) et la page se relit — jamais un outil rouvert
   parce que la page l'avait lu ouvert. Chaque message se lit aussi à
   voix haute par UNE zone `aria-live` qui ne se redessine jamais (une zone
   recréée avec la page ne s'annonce pas). Toute donnée venue de la base ou
   d'un client — un email, le nom
   qu'un client OAuth s'est donné, un hôte — passe par `escHtml`, dans des
   attributs entre guillemets doubles. Une réponse tardive — celle d'une
   lecture ou d'un geste — n'écrit rien quand l'onglet a changé entre-temps. */
let RENDU_MCP = 0;
// Les deux réglages, nommés pour le superadmin quand l'un ne se lit plus.
const REGLAGES_MCP = {
  ouvert: 'Le réglage de l’accès des agents est illisible : l’accès reste fermé — à faire : choisir Ouvert '
    + 'ou Fermé dans « Accès des agents ».',
  outils_fermes: 'La liste des outils fermés est illisible : les outils qui écrivent restent fermés — à faire : '
    + 'ouvrir ou fermer un outil dans « Les outils ».',
  // Sans moteur, « Les outils » n'existe pas (leur liste vient de lui) : un BOUTON la réenregistre en
  // clair (`d.reenregistrer`, le corps que le serveur a préparé : les écrivains gardés fermés) — plus de
  // commande à taper. La commande reste le recours, avec l'interpréteur de
  // l'instance (`.venv/bin/python`, le seul qui ait le pilote de la base) : « demander » écrit, la
  // liste illisible le ferme déjà — la réécrire en clair ne ferme ni ne rouvre rien.
  outils_fermes_sans_moteur: ['La liste des outils fermés est illisible : les outils qui écrivent restent '
    + 'fermés — à faire : l’enregistrer de nouveau. Cela n’ouvre aucun outil.', 'Sinon, dans le '
    + 'terminal de l’installation :', '« demander » est déjà fermé : la commande réécrit la liste, sans rien ouvrir '
    + 'ni fermer d’autre.'],
};
const RECOURS_MCP = '.venv/bin/python -m core.mcp_admin_core outil demander --fermer';

// Une heure du serveur (une connexion, un client, un réglage), dite à celle du navigateur quand on le peut.
function dateMcp(s) {
  const t = String(heureServeur(s) || '');
  if (!/^\d{4}-\d{2}-\d{2}/.test(t)) return '—';
  return `${t.slice(8, 10)}/${t.slice(5, 7)}/${t.slice(0, 4)}${t.length >= 16 ? ` ${t.slice(11, 16)}` : ''}`;
}

function nombreMcp(n, un, plusieurs) {
  return `${n} ${n > 1 ? plusieurs : un}`;
}

function puceMcp(etat, texte, titre) {
  return `<span class="puce puce-${etat}"${titre ? ` title="${escHtml(titre)}"` : ''}>${escHtml(texte)}</span>`;
}

// Une bascule Ouvert / Fermé : toute bascule du cockpit est un segment.
function segmentMcp(ouvert, attrs, etiquette) {
  return `<div class="subtab-nav mcp-seg" role="group" aria-label="${escHtml(etiquette)}">`
    + `<button type="button" class="subtab${ouvert ? ' active' : ''}" aria-pressed="${ouvert}" ${attrs} data-valeur="1">Ouvert</button>`
    + `<button type="button" class="subtab${ouvert ? '' : ' active'}" aria-pressed="${!ouvert}" ${attrs} data-valeur="0">Fermé</button>`
    + '</div>';
}

// Le message d'une section se VOIT ici ; il se lit à voix haute par la zone
// `[data-mcp-annonce]`, qui ne se redessine pas (direMcp écrit les deux).
function sectionMcp(cle, titre, contenu, tete) {
  return `<section class="vue-carte mcp-carte mcp-s-${cle}" aria-labelledby="mcp-t-${cle}">
      <div class="vue-carte-tete"><h2 id="mcp-t-${cle}" tabindex="-1">${escHtml(titre)}</h2>${tete || ''}</div>
      ${contenu}
      <p class="form-msg mcp-msg" data-msg="${cle}"></p>
    </section>`;
}

function compteMcp(c) {
  const nom = (c && (c.nom_affiche || c.email)) || '—';
  const mail = c && c.email && c.email !== nom ? `<span class="vue-doux">${escHtml(c.email)}</span>` : '';
  return `<span class="mcp-qui"><b>${escHtml(nom)}</b> ${mail}</span>`;
}

// Une phrase du serveur, dite comme une phrase : un point final si elle n'en a pas.
function phraseServeur(t) {
  const x = String(t || '').trim();
  return x && !/[.!?…]$/.test(x) ? `${x}.` : x;
}

function etatMcpHtml(d) {
  const n = (d.connexions || []).length;
  const connexions = n ? nombreMcp(n, 'connexion Claude', 'connexions Claude') : 'Aucune connexion Claude';
  // Aucune connexion n'est un fait neutre, pas un succès : la pastille sans teinte.
  const puceConnexions = n ? puceMcp('renseigne', connexions) : puceMcp('neutre', connexions);
  const puces = d.monte
    ? [puceMcp('deja', 'En marche'),
      d.oauth ? puceMcp('deja', 'Connexion par mot de passe') : puceMcp('remplir', 'Connexion par clé d’API seulement'),
      d.oauth ? (d.secret_pose ? puceMcp('deja', 'Accès gardés au redémarrage')
        : puceMcp('exemple', 'Accès coupés à chaque redémarrage', 'MCP_OAUTH_SECRET n’est pas défini')) : '',
      d.ouvert ? puceMcp('deja', 'Ouvert aux agents') : puceMcp('exemple', 'Fermé aux agents'),
      puceConnexions]
    : [puceMcp('exemple', 'Arrêté'), puceConnexions];
  const avis = [];
  if (!d.monte) {
    avis.push(`<p class="vue-alerte">${escHtml(phraseCapitale(d.cause || 'L’accès de Claude n’est pas en marche sur ce cockpit.'))}</p>`);
  }
  if (d.redemarrage_requis) {
    const raisons = (d.redemarrage_raisons || []).map((r) => escHtml(r)).join(' ; ');
    avis.push(`<p class="vue-alerte"><b>Redémarrage requis</b>${raisons ? ` : ${raisons}` : ''} — à faire : ${d.poste
      ? 'relancer le cockpit sur cet ordinateur' : 'demander à la personne qui maintient l’installation de redémarrer le cockpit'}.</p>`);
  }
  const sansOutils = !d.monte || !(d.outils || []).length;
  (d.illisibles || []).forEach((cle) => {
    const dit = cle === 'outils_fermes' && sansOutils ? REGLAGES_MCP.outils_fermes_sans_moteur
      : (cle === 'ouvert' || cle === 'outils_fermes') && REGLAGES_MCP[cle];
    if (Array.isArray(dit)) {
      const bouton = d.reenregistrer && typeof d.reenregistrer === 'object'
        ? '<div class="vue-actions"><button type="button" class="vue-btn petit" data-mcp-reenregistrer>'
          + 'Enregistrer la liste de nouveau</button></div>' : '';
      avis.push(`<div class="vue-alerte"><p>${escHtml(dit[0])}</p>${bouton}<p>${escHtml(dit[1])}</p> `
        + `<code class="mcp-commande">${escHtml(RECOURS_MCP)}</code> <p>${escHtml(dit[2])}</p></div>`);
    } else if (dit) avis.push(`<p class="vue-alerte">${escHtml(dit)}</p>`);
  });
  let blocSecret = '';
  if (d.monte && d.oauth && !d.secret_pose) {
    blocSecret = '<div class="mcp-secret"><p class="vue-doux">Chaque redémarrage du cockpit coupe les accès de '
      + 'Claude : certains reviennent seuls, les autres redemandent l’autorisation. Il manque un secret '
      + '(<code>MCP_OAUTH_SECRET</code>).</p>'
      + (d.poste
        ? '<div class="vue-actions"><button type="button" class="vue-btn petit" data-mcp-secret>Créer le secret '
          + 'sur cet ordinateur</button></div>'
        : '<p class="vue-doux">La personne qui maintient l’installation l’ajoute dans les réglages de '
          + 'l’hébergeur.</p>')
      + '</div>';
  }
  const ident = d.monte && (d.nom || d.version)
    ? `<span class="vue-doux mcp-ident">${escHtml(d.nom || '')}${d.version ? ` · version ${escHtml(d.version)}` : ''}</span>`
    : '';
  return sectionMcp('etat', 'État', `<div class="vue-puces">${puces.join('')}</div>${avis.join('')}${blocSecret}`, ident);
}

function connecterMcpHtml(d) {
  const origine = (typeof location !== 'undefined' && location && location.origin) || '';
  const url = `${origine}${d.chemin || '/mcp'}`;
  const poste = cockpitDuPoste()
    ? '<p class="vue-avis">Cette adresse ne marche que sur cet ordinateur : seul un Claude installé ici peut '
      + 's’y connecter. Donnez à l’équipe l’adresse du cockpit en ligne '
      + '(<code>https://&lt;domaine&gt;/mcp</code>).</p>'
    : '';
  const sansOauth = d.monte && !d.oauth
    ? '<p class="vue-doux">Ici, Claude ne se connecte pas avec un mot de passe, mais avec une clé d’API du compte '
      + '(Mon compte › Clés d’API), dans l’en-tête <code>Authorization: Bearer</code>.</p>'
    : '';
  return sectionMcp('connecter', 'Connecter Claude', `
      <div class="mcp-url"><code data-mcp-url>${escHtml(url)}</code>
        <button type="button" class="vue-btn petit second" data-mcp-copier>Copier l’adresse</button></div>
      <ol class="mcp-etapes">
        <li>Dans Claude, ouvrez <b>Réglages › Connecteurs</b>.</li>
        <li>Choisissez <b>Ajouter un connecteur personnalisé</b>, puis collez l’adresse ci-dessus.</li>
        <li>Connectez-vous avec l’email et le mot de passe de votre compte du cockpit.</li>
      </ol>
      <p class="vue-doux">Chaque personne connecte son propre Claude : il voit ce qu’elle a le droit de voir,
        et signe à son nom ce qu’il écrit.</p>${poste}${sansOauth}`);
}

function accesMcpHtml(d) {
  const maj = (d.maj || {}).ouvert;
  const quand = maj && maj.le
    ? `<p class="vue-doux mcp-maj">Dernier changement le ${escHtml(dateMcp(maj.le))}${maj.par ? ` par ${escHtml(maj.par)}` : ''}.</p>`
    : '';
  let texte = d.ouvert
    ? 'Les agents connectés lisent et écrivent, chacun avec les droits de son compte.'
    : 'Aucun agent ne peut plus rien lire ni écrire. Leurs connexions sont gardées : elles reprennent dès '
      + 'que vous rouvrez.';
  // Arrêté : rien ne répond ici — le réglage vaut pour plus tard, et pour
  // un serveur MCP lancé à part sur la même base.
  if (!d.monte) {
    texte = 'L’accès de Claude n’est pas en marche sur ce cockpit. Ce réglage s’appliquera dès qu’il le sera. Il '
      + 'vaut déjà pour un accès lancé à part, sur la même base.';
  }
  return sectionMcp('acces', 'Accès des agents', `
      ${segmentMcp(!!d.ouvert, 'data-mcp-ouvert', 'Accès des agents')}
      <p class="mcp-texte">${texte}</p>${quand}`);
}

function outilsMcpHtml(d) {
  const outils = d.outils || [];
  if (!outils.length) return '';
  const fermes = outils.filter((o) => o.ferme).length;
  const ligne = (o) => `<li class="mcp-outil${o.ferme ? ' ferme' : ''}" data-outil="${escHtml(o.nom)}">
      <div class="mcp-outil-texte"><div class="mcp-outil-nom"><code>${escHtml(o.nom)}</code>${o.brief
        ? '<span class="badge-etat" title="Claude doit d’abord lire vos règles (l’outil « brief »)">après lecture des règles</span>' : ''}</div>
        <p>${escHtml(o.resume || '')}</p></div>
      ${segmentMcp(!o.ferme, `data-mcp-outil="${escHtml(o.nom)}"`, `Outil ${o.nom}`)}</li>`;
  const groupe = (titre, aide, liste) => (liste.length ? `<div class="mcp-groupe">
      <h3>${escHtml(titre)} <span class="vue-doux">${escHtml(aide)}</span></h3>
      <ul class="mcp-outils">${liste.map(ligne).join('')}</ul></div>` : '');
  return sectionMcp('outils', 'Les outils', `<div class="mcp-groupes">
      ${groupe('Lisent', `${outils.filter((o) => !o.ecrit).length} : les données, avec les droits du compte`, outils.filter((o) => !o.ecrit))}
      ${groupe('Écrivent', `${outils.filter((o) => o.ecrit).length} : dans la base du cockpit, au nom du compte. `
        + 'Les tables calculées vont dans vos données.', outils.filter((o) => o.ecrit))}</div>
      <p class="vue-doux">Claude ne voit plus un outil fermé, et ne peut plus l’appeler.
        Fermer « brief » ne ferme pas les outils marqués « après lecture des règles », car « search_docs » les ouvre
        aussi, et une conversation qui les a ouverts les garde deux heures : fermez-les un à un.</p>`,
    `<span class="vue-doux">${escHtml(nombreMcp(outils.length, 'outil', 'outils'))}${fermes
      ? ` · ${escHtml(nombreMcp(fermes, 'fermé', 'fermés'))}` : ''}</span>`);
}

function connexionsMcpHtml(d) {
  const liste = d.connexions || [];
  // Le dernier usage : le jour seul, comme « Mon compte ». Le serveur le note quand Claude renouvelle son accès, une
  // fois par heure au plus : une minute affichée serait fausse.
  const corps = liste.length
    ? `<table class="mcp-table"><thead><tr><th>Compte</th><th>Application</th><th>Ouverte le</th>
        <th>Dernier usage le</th><th>Expire le</th><th><span class="mcp-cache">Action</span></th></tr></thead><tbody>
      ${liste.map((c) => `<tr>
        <td data-label="Compte" class="mcp-libre">${compteMcp(c.compte)}</td>
        <td data-label="Application" class="mcp-libre">${escHtml(c.client || '—')}</td>
        <td data-label="Ouverte le" class="mcp-date">${escHtml(dateMcp(c.cree))}</td>
        <td data-label="Dernier usage le" class="mcp-date">${escHtml(dateMcp(c.dernier_usage).slice(0, 10))}</td>
        <td data-label="Expire le" class="mcp-date">${escHtml(dateMcp(c.expire))}</td>
        <td class="mcp-geste"><button type="button" class="vue-btn petit second" data-mcp-revoquer="${Number(c.id) || 0}"
          data-qui="${escHtml((c.compte && (c.compte.nom_affiche || c.compte.email)) || '')}">Révoquer</button></td></tr>`).join('')}
      </tbody></table>`
    : '<p class="mcp-vide">Aucune connexion Claude ouverte.</p>';
  /* Arrêté ici, un serveur MCP lancé à part relit la base : la révocation y vaut sous dix secondes.
     Monté ici, toute voie du cockpit qui révoque (« Mon compte », l'onglet Comptes, un mot de passe
     changé, un compte fermé) prévient le moteur par le pont : tout de suite. */
  const effet = d.monte ? 'Quand vous révoquez une connexion, elle se ferme tout de suite.'
    : 'Quand vous révoquez une connexion, elle se ferme sous dix secondes.';
  const ailleurs = d.monte
    ? 'Changer son mot de passe, fermer un compte ou révoquer depuis « Mon compte » les ferme aussi tout de suite.'
    : 'Changer son mot de passe ou fermer un compte les révoque toutes, sous dix secondes.';
  return sectionMcp('connexions', 'Connexions Claude ouvertes', `${corps}
      <p class="vue-doux">${effet} Une connexion ouverte avant la dernière mise à jour du cockpit garde son accès au
        plus une heure. ${ailleurs}</p>`,
    liste.length ? `<span class="vue-doux">${escHtml(String(liste.length))}</span>` : '');
}

function clientsMcpHtml(d) {
  if (!d.monte || !d.oauth) return '';
  const liste = d.clients || [];
  const corps = liste.length
    ? `<ul class="mcp-clients">${liste.map((c) => `<li>
        <div class="mcp-client-texte"><b>${escHtml(c.nom || 'Application sans nom')}</b>
          <span class="vue-doux">${(c.hotes_de_retour || []).length
            ? `renvoie vers ${(c.hotes_de_retour || []).map((h) => escHtml(h)).join(', ')}` : 'aucune adresse de retour'}
            · enregistrée le ${escHtml(dateMcp(c.enregistre_le))}
            · ${escHtml(nombreMcp(Number(c.connexions) || 0, 'connexion', 'connexions'))}</span></div>
        <button type="button" class="vue-btn petit second" data-mcp-oublier="${escHtml(c.id)}"
          data-nom="${escHtml(c.nom || '')}">Oublier</button></li>`).join('')}</ul>`
    : '<p class="mcp-vide">Aucune application enregistrée.</p>';
  const plus = (d.clients_total || 0) > liste.length
    ? `<p class="vue-doux">Les ${escHtml(String(liste.length))} plus récentes sur ${escHtml(String(d.clients_total))}.</p>` : '';
  return sectionMcp('clients', 'Applications enregistrées', `${corps}${plus}
      <p class="vue-doux">Une application s’enregistre seule à sa première connexion. Elle choisit son nom ; l’adresse
        indiquée est celle où elle renvoie. L’oublier ne ferme pas ses connexions : révoquez-les une à une. Cette liste
        peut se vider quand le cockpit est remis en ligne : les applications s’enregistrent alors de nouveau.</p>`);
}

function barresMcp(lignes, libelle) {
  const max = Math.max(1, ...lignes.map((l) => Number(l.appels) || 0));
  return `<ul class="mcp-barres">${lignes.map((l) => {
    const n = Number(l.appels) || 0;
    return `<li><span class="mcp-barre-nom">${libelle(l)}</span> <span class="mcp-barre-n">${escHtml(String(n))}</span>`
      + `<span class="mcp-barre" aria-hidden="true"><span style="--part: ${Math.round((n / max) * 100)}%"></span></span></li>`;
  }).join('')}</ul>`;
}

function usageMcpHtml(d) {
  const u = d.usage;
  if (!u) {
    return sectionMcp('usage', 'Usage sur 30 jours', '<p class="mcp-vide">Pas de mesure ici : l’usage ne se compte '
      + 'que sur une base MySQL. Il n’y en a pas avec SQLite, ni en démonstration.</p>');
  }
  const comptes = (u.par_compte || []).slice(0, 8);
  const outils = (u.par_outil || []).slice(0, 8);
  const total = (u.par_outil || []).reduce((s, o) => s + (Number(o.appels) || 0), 0);
  if (!total) {
    return sectionMcp('usage', `Usage sur ${u.jours || 30} jours`, '<p class="mcp-vide">Aucun appel sur la période.</p>');
  }
  return sectionMcp('usage', `Usage sur ${u.jours || 30} jours`, `
      <div class="mcp-deux-col">
        <div><h3>Par compte</h3>
          ${barresMcp(comptes, (l) => escHtml(l.nom_affiche || l.email || '—'))}</div>
        <div><h3>Par outil</h3>
          ${barresMcp(outils, (l) => `<code>${escHtml(l.outil)}</code>`)}</div>
      </div>${u.autres ? `<p class="vue-doux">${escHtml(nombreMcp(u.autres, 'appel fait', 'appels faits'))} par d’anciens `
        + 'accès, sans compte.</p>' : ''}`,
    `<span class="vue-doux">${escHtml(nombreMcp(total, 'appel', 'appels'))}</span>`);
}

function profilsMcpHtml(d) {
  const liste = d.profils || [];
  if (!d.monte || !liste.length) return '';
  const total = Number(d.kpis_total) || 0;
  const lus = (p) => {
    if (!p.connu_du_moteur) return '<span class="vue-doux">aucun : ses comptes sont refusés</span>';
    if (p.erreur) {
      // La mesure échoue à la connexion du profil, mais aussi après : l'univers que lit le badge
      // (la base méta), la lecture des droits. La classe se lit au survol.
      return `<span class="vue-doux" title="${escHtml(p.erreur)}">droits non vérifiés : la connexion du profil `
        + 'ou la lecture de ses droits a échoué</span>';
    }
    // UNE valeur par cellule : sur un téléphone, la cellule est une grille libellé | valeur.
    return `<span class="mcp-val">${escHtml(String(p.kpis_visibles))} <span class="vue-doux">sur ${escHtml(String(total))}</span></span>`;
  };
  const lien = typeof rendreAdminProfils === 'function' && typeof ouvrirAdministration === 'function'
    ? '<button type="button" class="vue-lien mcp-vers-profils" data-mcp-profils>Gérer les profils</button>' : '';
  const demo = d.demo
    ? '<p class="vue-avis">En démonstration, tous les profils lisent la même base inventée : ce tableau ne les '
      + 'distingue pas.</p>' : '';
  return sectionMcp('profils', 'Ce que chaque profil y voit', `${demo}
      <table class="mcp-table"><thead><tr><th>Profil</th><th>Accès</th><th>KPI lus</th></tr></thead><tbody>
      ${liste.map((p) => `<tr>
        <td data-label="Profil" class="mcp-libre"><span class="mcp-qui"><b>${escHtml(p.label || p.nom)}</b> <code>${escHtml(p.nom)}</code></span></td>
        <td data-label="Accès">${p.connu_du_moteur ? puceMcp('deja', 'Actif')
          : puceMcp('exemple', 'Après un redémarrage', 'Ce profil a été ajouté depuis le dernier démarrage du cockpit')}</td>
        <td data-label="KPI lus">${lus(p)}</td></tr>`).join('')}
      </tbody></table>
      <p class="vue-doux">Les droits SQL du profil limitent les KPI, la doctrine vivante et le SQL libre. Ils sont
        relus toutes les cinq minutes.</p>`, lien);
}

/* L'onglet : charge, dessine, branche. `suite` (interne) : le message à
   dire après un geste, l'élément où rendre le focus, et `d`, l'état que la
   page garde — corrigé par le geste de la réponse du serveur. La page garde
   sa racine et sa zone d'annonce d'un rendu à l'autre : seul `.mcp-contenu`
   se redessine — et, sa racine partie (la coquille a vidé `body`), une suite
   n'écrit rien. */
async function rendreAdminMcp(body, page, suite) {
  if (!body) return;
  let racine = suite ? body.querySelector('.mcp-admin') : null;
  if (suite && !racine) return;
  RENDU_MCP += 1;
  const n = RENDU_MCP;
  if (racine) racine.setAttribute('data-rendu', String(n));
  else {
    body.innerHTML = `<div class="mcp-admin" data-rendu="${n}">
        <p class="mcp-cache" data-mcp-annonce role="status" aria-live="polite"></p>
        <div class="mcp-contenu"><p class="loading">Chargement…</p></div></div>`;
    racine = body.querySelector('.mcp-admin');
  }
  let res = null;
  try {
    res = await jfetch('/api/mcp');
  } catch (_e) { /* le serveur ne répond pas : dit ci-dessous */ }
  // Une réponse tardive : la coquille a vidé `body` (un autre onglet), ou un
  // rendu plus récent a pris la main — rien ne s'écrit.
  if (!body.querySelector(`.mcp-admin[data-rendu="${n}"]`)) return;
  if (res && res.status === 401) { location.reload(); return; }
  if (res && res.ok) {
    dessinerMcp(body, page, res.data || {});
    if (suite) {
      direMcp(body, suite.section, suite.message, suite.ok);
      focusMcp(body, suite);
    }
    return;
  }
  if (suite && suite.d) {
    // Le geste a réussi, la relecture non — le serveur muet, ou un refus : la
    // page se redessine de l'état qu'elle gardait, corrigé par le geste, le
    // dit dans la section du geste, et rend le focus.
    dessinerMcp(body, page, suite.d);
    direMcp(body, suite.section, `${suite.message} ${relectureMcp(res)}`);
    focusMcp(body, suite);
    return;
  }
  const quoi = !res ? 'Le serveur ne répond pas — à faire : réessayer dans un instant, ou recharger la page.'
    : res.status === 403 ? 'Réservé aux superadmins.' : erreurDe(res);
  // Réessayer rejoue l'onglet (la coquille) ; un refus de droits ne se réessaie pas.
  const contenu = racine.querySelector('.mcp-contenu');
  contenu.innerHTML = `<p class="vue-alerte" role="alert">${escHtml(quoi)}</p>${res && res.status === 403 ? ''
    : '<div class="vue-actions"><button type="button" class="vue-btn petit second" data-mcp-reessayer>Réessayer'
      + '</button></div>'}`;
  const reessayer = contenu.querySelector('[data-mcp-reessayer]');
  if (reessayer) reessayer.addEventListener('click', () => reessayerMcp(body, page));
}

/* « Réessayer » : la coquille rejoue l'onglet dans un `body` NEUF, posé à la
   place de l'ancien — le bouton pressé disparaît avec lui, et le focus
   tombait sur BODY. Le rendu fini, le focus va au titre de la page relue,
   dont le retour s'annonce (sa zone existait avant la réponse), ou au
   nouveau « Réessayer » si la panne persiste. */
async function reessayerMcp(body, page) {
  const parent = body.parentNode;
  try {
    if (page && typeof page.rafraichir === 'function') await page.rafraichir();
    else await rendreAdminMcp(body, page);
  } catch (_e) { /* la coquille dit sa panne */ }
  const racine = (parent || body).querySelector('.mcp-admin');
  if (!racine) return;
  const titre = racine.querySelector('#mcp-t-etat');
  const cible = titre || racine.querySelector('[data-mcp-reessayer]');
  if (titre) {
    const annonce = racine.querySelector('[data-mcp-annonce]');
    if (annonce) annonce.textContent = 'Page relue.';
  }
  if (cible && typeof cible.focus === 'function') cible.focus();
}

// La page, dessinée d'un état (celui du serveur, ou celui que la page garde
// quand sa relecture a échoué) puis branchée.
function dessinerMcp(body, page, d) {
  const contenu = body.querySelector('.mcp-contenu');
  contenu.removeAttribute('aria-busy');
  contenu.innerHTML = `${etatMcpHtml(d)}
      <div class="mcp-deux">${d.monte ? connecterMcpHtml(d) : ''}${accesMcpHtml(d)}</div>
      ${outilsMcpHtml(d)}
      ${connexionsMcpHtml(d)}
      <div class="mcp-deux">${clientsMcpHtml(d)}${usageMcpHtml(d)}</div>
      ${profilsMcpHtml(d)}`;
  brancherAdminMcp(body, page, d);
}

// Pourquoi la page ne s'est pas relue, et quoi faire. Le changement, lui, est
// fait : le « réessayer » du serveur se lirait « refaire ».
function pasRelue(pourquoi) {
  return `La page n’a pas pu se mettre à jour : ${pourquoi.replace(/ — à faire : [^]*$/, '')} — à faire : recharger la page.`;
}

function relectureMcp(res) {
  return pasRelue(!res ? 'le serveur ne répond pas' : res.status === 403 ? 'réservé aux superadmins' : erreurDe(res));
}

/* La réponse d'un réglage — les réglages EN VIGUEUR — corrige l'état que la
   page garde (`d`, en place) : si sa relecture échoue, la page s'en
   redessine, et le geste suivant en part. Il envoie la liste ENTIÈRE des
   outils fermés, avec celle qu'il a vue (`si_inchange`) : partie d'un état
   périmé — un outil fermé depuis par un autre superadmin, ou par la ligne
   de commande —, le serveur la refuse (409) au lieu de rouvrir sans le dire
   l'outil fermé. Ce qui vient de s'écrire se lit de nouveau ; une liste
   encore illisible (`"*ecriture"`) ferme les écrivains, comme au serveur. */
function prendreReglagesMcp(d, envoye, recu) {
  const lu = Object.assign({}, envoye, recu || {});
  if (typeof lu.ouvert === 'boolean') d.ouvert = lu.ouvert;
  if (Array.isArray(lu.outils_fermes)) {
    const fermes = new Set(lu.outils_fermes);
    (d.outils || []).forEach((o) => { o.ferme = fermes.has(o.nom) || (!!o.ecrit && fermes.has('*ecriture')); });
  }
  d.illisibles = (d.illisibles || []).filter((cle) => !(cle in envoye));
}

// Le focus revient où il était — la bascule pressée —, sinon au titre de la
// section du geste : le clavier ne repart pas du haut de la page.
function focusMcp(body, suite) {
  const cible = (suite.focus && body.querySelector(suite.focus)) || body.querySelector(`#mcp-t-${suite.section}`);
  if (cible && typeof cible.focus === 'function') cible.focus();
}

// Le message se voit dans sa section, et se lit à voix haute par la zone
// d'annonce, qui existait avant lui (une zone neuve ne s'annonce pas).
// `etat` : vrai pour un succès (`--good`), 'encours' pour l'attente (une
// couleur neutre : `.form-msg` est rouge, la couleur d'un refus), rien pour
// un refus.
function direMcp(body, section, texte, etat) {
  const msg = body.querySelector(`[data-msg="${section}"]`);
  if (msg) {
    msg.textContent = texte || '';
    msg.classList.toggle('ok', etat === true);
    msg.classList.toggle('encours', etat === 'encours');
  }
  const annonce = body.querySelector('[data-mcp-annonce]');
  if (annonce) annonce.textContent = texte || '';
}

function brancherAdminMcp(body, page, d) {
  const refaire = (section, message, ok, focus) => rendreAdminMcp(body, page, { section, message, ok, focus, d });
  const contenu = body.querySelector('.mcp-contenu');
  // Un geste à la fois. Le bouton pressé GARDE le focus — `aria-disabled`,
  // pas `disabled` : un bouton désactivé le perd, et Tab repartirait du haut
  // du document — ; les autres se désactivent. La page se dit occupée, à
  // l'œil (`aria-busy` : les boutons pâlissent) et à voix haute
  // (« Enregistrement… », dans la section et la zone d'annonce).
  let enCours = false;
  const occupe = (b) => {
    enCours = !!b;
    contenu.querySelectorAll('button').forEach((x) => {
      x.disabled = !!b && x !== b;
      if (b && x === b) x.setAttribute('aria-disabled', 'true');
      else x.removeAttribute('aria-disabled');
    });
    if (b) contenu.setAttribute('aria-busy', 'true');
    else contenu.removeAttribute('aria-busy');
  };
  const sur = (sel, fn) => body.querySelectorAll(sel).forEach((b) => b.addEventListener('click', () => {
    if (!enCours) fn(b);
  }));
  // UNE requête : → la réponse, ou null quand le serveur ne répond pas — la
  // page se rend utilisable, le dit dans la section, et rend le focus au
  // bouton pressé ; un refus fait de même avec le texte du serveur. Un 401
  // recharge (init() pose la connexion). `relire` (un réglage : la bascule
  // où rendre le focus) : un 409 dit que l'état a changé entre-temps — rien
  // ne s'est écrit ; la page se relit, et le refus se lit dans la section
  // relue. La page partie entre-temps (la coquille a vidé `body`, ou l'a
  // redessinée), la réponse n'écrit rien.
  const geste = async (b, section, url, opts, relire) => {
    occupe(b);
    direMcp(body, section, 'Enregistrement…', 'encours');
    let r;
    try {
      r = await jfetch(url, opts);
    } catch (_e) {
      r = null;
    }
    if (body.querySelector('.mcp-contenu') !== contenu) return null;
    if (r && r.status === 401) { location.reload(); return null; }
    if (r && r.status === 409 && relire) {
      await refaire(section, erreurDe(r), false, relire);
      return null;
    }
    if (!r || !r.ok) {
      occupe(null);
      direMcp(body, section, r ? erreurDe(r) : ECRITURE_MUETTE);
      if (b && typeof b.focus === 'function') b.focus();
      return null;
    }
    return r;
  };

  sur('[data-mcp-copier]', async () => {
    const url = (body.querySelector('[data-mcp-url]') || {}).textContent || '';
    try {
      await navigator.clipboard.writeText(url);
      direMcp(body, 'connecter', 'Adresse copiée dans le presse-papiers.', true);
    } catch (_e) {
      direMcp(body, 'connecter', COPIE_IMPOSSIBLE);
    }
  });

  const regler = async (b, corps, section, focus) => {
    const r = await geste(b, section, '/api/mcp/reglages', { method: 'PUT', body: JSON.stringify(corps) }, focus);
    if (!r) return;
    prendreReglagesMcp(d, corps, r.data);
    // Arrêté ici, un serveur MCP lancé à part relit la base : le serveur dit le délai.
    const sous = Number(r.data && r.data.effectif_sous_s) || 0;
    await refaire(section, sous > 0 ? `Réglage enregistré : il s’applique sous ${sous} secondes.`
      : 'Réglage enregistré : il s’applique aussitôt.', true, focus);
  };
  // Un réglage illisible se lit « fermé » : presser la valeur déjà pressée
  // l'enregistre de nouveau — sans rien rouvrir.
  const illisible = (cle) => (d.illisibles || []).includes(cle);
  sur('[data-mcp-ouvert]', (b) => {
    const ouvrir = b.dataset.valeur === '1';
    if (ouvrir === !!d.ouvert && !illisible('ouvert')) return;
    if (!ouvrir && d.ouvert && !demander('Fermer l’accès à tous les agents ? Ils ne pourront plus rien '
      + 'lire ni écrire jusqu’à ce que vous le rouvriez. Leurs connexions sont gardées.')) return;
    regler(b, { ouvert: ouvrir }, 'acces', `[data-mcp-ouvert][data-valeur="${ouvrir ? '1' : '0'}"]`);
  });
  // Sans moteur, la liste illisible se réenregistre telle que le serveur l'a préparée (ses écrivains
  // fermés, `si_inchange` : changée entre-temps, 409 et la page relue).
  sur('[data-mcp-reenregistrer]', (b) => {
    if (d.reenregistrer && typeof d.reenregistrer === 'object') regler(b, d.reenregistrer, 'etat', '#mcp-t-etat');
  });
  // La liste entière, et celle que la page a vue : le serveur refuse (409) une liste partie d'un
  // état qu'un autre superadmin, ou la ligne de commande, a changé depuis.
  sur('[data-mcp-outil]', (b) => {
    const nom = b.dataset.mcpOutil;
    const ouvrir = b.dataset.valeur === '1';
    const vus = (d.outils || []).filter((o) => o.ferme).map((o) => o.nom).sort();
    const fermes = new Set(vus);
    if (ouvrir !== fermes.has(nom) && !illisible('outils_fermes')) return;
    if (ouvrir) fermes.delete(nom); else fermes.add(nom);
    regler(b, { outils_fermes: [...fermes].sort(), si_inchange: vus }, 'outils',
      `[data-mcp-outil="${nom}"][data-valeur="${ouvrir ? '1' : '0'}"]`);
  });

  sur('[data-mcp-revoquer]', async (b) => {
    const qui = b.dataset.qui || 'ce compte';
    const id = Number(b.dataset.mcpRevoquer) || 0;
    if (!demander(`Révoquer la connexion Claude de ${qui} ? Elle se ferme ${d.monte ? 'tout de suite'
      : 'sous dix secondes'} ; pour revenir, la personne devra reconnecter son Claude.`)) return;
    const r = await geste(b, 'connexions', `/api/mcp/connexions/${id}`, { method: 'DELETE' });
    if (!r) return;
    d.connexions = (d.connexions || []).filter((c) => (Number(c.id) || 0) !== id);
    const effet = r.data && r.data.effectif && r.data.effectif !== 'immediat'
      ? `Connexion révoquée : elle se ferme ${r.data.effectif}.` : 'Connexion révoquée.';
    await refaire('connexions', (r.data && r.data.detail) || effet, true);
  });

  sur('[data-mcp-oublier]', async (b) => {
    const nom = b.dataset.nom || 'sans nom';
    const id = b.dataset.mcpOublier || '';
    if (!demander(`Oublier l’application « ${nom} » ? Ses connexions restent ouvertes ; si elle revient, elle `
      + 's’enregistre de nouveau toute seule.')) return;
    const r = await geste(b, 'clients', `/api/mcp/clients/${encodeURIComponent(id)}`, { method: 'DELETE' });
    if (!r) return;
    const avant = (d.clients || []).length;
    d.clients = (d.clients || []).filter((c) => c.id !== id);
    d.clients_total = Math.max(0, (Number(d.clients_total) || 0) - (avant - d.clients.length));
    await refaire('clients', (r.data && r.data.detail) || 'Application oubliée.', true);
  });

  sur('[data-mcp-secret]', async (b) => {
    const r = await geste(b, 'etat', '/api/mcp/secret', { method: 'POST', body: '{}' });
    if (!r) return;
    if (r.data && r.data.redemarrage && page && typeof page.redemarrage === 'function') {
      page.redemarrage();
      return;
    }
    occupe(null);
    direMcp(body, 'etat', [r.data && r.data.detail, r.data && r.data.a_faire].filter(Boolean).join(' '), true);
    b.focus();
  });

  sur('[data-mcp-profils]', () => { ouvrirAdministration('profils'); });
}

/* ═══════════════════════════════════════════════════════════════════════
   L'ADMINISTRATION — l'onglet « Licence »

   La licence du cockpit telle que le SERVEUR la juge (GET /api/licence, le
   verdict de licence_core.droit — jamais la clé) : son état, l'instance
   qu'elle désigne, son niveau, la fin de la période payée, le dernier jour
   servi, les jours qui restent, la source de la clé retenue, la phrase du
   juge. Deux gestes, de superadmin comme l'onglet (le serveur refuse les
   deux aux autres comptes, 403) :
   · « Vérifier de nouveau » — POST /api/licence/actualiser : le serveur
     demande la clé courante à Naolytics (elle a pu s'y renouveler) ;
     ce qu'il en dit se lit sous le geste — son plafond
     aussi (5 par 10 minutes, 10 par jour : un 429 dit l'attente) ;
   · « Enregistrer la clé » — la clé que Naolytics remet, collée : POST
     /api/licence, sans ses blancs, le même geste que l'écran d'arrêt
     (poserCleLicence) ; le refus du serveur tel quel.
   Le verdict qu'un geste rend corrige META et le bandeau ; un
   verdict qui bloque pose l'écran de licence : la reprise passe par
   Naolytics.

   La page garde sa racine et sa zone d'annonce (`[data-licence-annonce]`,
   lue à voix haute) d'un rendu à l'autre : seul `.licence-contenu` se
   redessine, et la page se relit après chaque geste. Une réponse tardive
   — la coquille a vidé `body`, ou un rendu plus récent a pris la main —
   n'écrit rien. `suite` (interne) : le message du geste, sa section, où
   rendre le focus, et `v`, le verdict que le geste a rendu — la page s'en
   dessine si sa relecture échoue.
   ═══════════════════════════════════════════════════════════════════════ */
let RENDU_LICENCE = 0;

const LIBELLES_LICENCE = {
  ok: 'Licence valide', expiring: 'À renouveler — mois de grâce', expired: 'Suspendue — période terminée',
  lapsed: 'Suspendue — période terminée', revoked: 'Suspendue — révoquée par Naolytics',
  unknown: 'Suspendue — aucune clé valable',
};
const SOURCES_LICENCE = {
  fichier: 'le fichier .doctrine-licence de l’installation', environnement: 'l’environnement du serveur',
  base: 'la base du cockpit (une clé enregistrée ici)',
};

// Une phrase de la licence, telle qu'une personne la lit : ses dates en français, « l'accès de Claude » là où le
// juge écrit « le MCP » (ses mots servent aussi au terminal, et la synchro les reconnaît), un point final.
function phraseLicence(t) {
  return phraseServeur(String(t || '').replace(/\b\d{4}-\d{2}-\d{2}\b/g, jourLicence)
    .replace(/\ble MCP\b/g, 'l’accès de Claude')
    // Une vérification qui a échoué ne dit rien de la clé : en coller une autre n'y ferait rien.
    .replace(/aucune clé de licence valable pour cette instance \(vérification impossible.*$/i,
      'votre licence n’a pas pu être vérifiée. Le cockpit, l’accès de Claude et les calculs sont suspendus ; vos données '
      + 'restent accessibles. Cliquez sur « Vérifier de nouveau ». Si cela dure, prévenez la personne qui maintient '
      + 'l’installation.')
    // La cause d'une clé non valable, dans les mots du terminal : ici, coller une clé dit pourquoi elle est refusée.
    .replace(/ pour cette instance \(.*\)(?= :)/, ''));
}

// La même en tête de ligne : sa première lettre en capitale.
function phraseCapitale(t) {
  const x = phraseLicence(t);
  return x ? x[0].toUpperCase() + x.slice(1) : x;
}

/* Les jours servis APRÈS aujourd'hui (`jours_restants`, compté par le
   serveur jusqu'à l'arrêt) : 0 le dernier jour, négatif une fois arrêté. */
function joursLicence(n) {
  if (typeof n !== 'number' || !Number.isFinite(n)) return '—';
  if (n > 0) return `${n} jour${n > 1 ? 's' : ''} après aujourd’hui`;
  if (n === 0) return 'aucun : aujourd’hui est le dernier jour';
  return 'aucun : le cockpit est arrêté';
}

// Ce que l'abonnement attend, quand la clé sert encore : '' s'il n'attend rien. Sans prix dans la clé, rien ne se
// souscrit d'ici : l'essai est terminé, et la section dit où écrire.
function abonnementARegler(v) {
  const A = statutLicence(v) === 'ok' ? abonnementDe(v) : null;
  if (A && A.etat === 'a_souscrire' && !eurosRonds(A.prix)) return 'Essai gratuit terminé';
  return (A && ABONNEMENT_A_REGLER[A.etat]) || '';
}

// Le contrat de licence de la version installée, dans le dépôt public de Naolytics.
function lienContrat(texte) {
  const version = String(licenceDeMeta().core_version || '');
  const ou = /^\d+\.\d+\.\d+$/.test(version) ? `v${version}` : 'main';
  return `<a href="https://github.com/naolytics/naolytics/blob/${ou}/LICENCE.md" target="_blank"
    rel="noopener noreferrer">${escHtml(texte)}</a>`;
}

// La puce d'état : le bon d'une licence valide, l'alerte de la grâce ou d'un abonnement à régler, le refus d'une
// suspension.
function puceLicence(v) {
  const st = statutLicence(v);
  if (v.bloque === true || LICENCE_ARRET.has(st)) return '<span class="puce puce-arret">Licence suspendue</span>';
  if (st === 'expiring') return '<span class="puce puce-exemple">Licence à renouveler</span>';
  const attendu = abonnementARegler(v);
  if (attendu) return `<span class="puce puce-exemple">${escHtml(attendu)}</span>`;
  if (st === 'ok') return '<span class="puce puce-deja">Licence valide</span>';
  return '<span class="puce puce-remplir">État non communiqué</span>';
}

function sectionLicence(cle, titre, contenu) {
  return `<section class="vue-carte licence-carte licence-s-${cle}" aria-labelledby="licence-t-${cle}">
      <div class="vue-carte-tete"><h2 id="licence-t-${cle}" tabindex="-1">${escHtml(titre)}</h2></div>
      ${contenu}
    </section>`;
}

function etatLicenceHtml(v) {
  const st = statutLicence(v);
  // À l'abonnement, la clé ne porte pas une période payée : elle se renouvelle d'elle-même avant sa fin.
  const abonnement = abonnementDe(v);
  const suspendue = v.bloque === true || LICENCE_ARRET.has(st);
  // Le message du juge renvoie à cette page ; lue ici, la marche à suivre est un peu plus bas.
  const message = abonnement && abonnement.etat === 'a_souscrire' && !eurosRonds(abonnement.prix)
    ? `${phraseAbonnement(abonnement)} : la marche à suivre est plus bas.` : v.message;
  const fait = (dt, dd) => `<div><dt>${escHtml(dt)}</dt><dd>${dd}</dd></div>`;
  const source = v.source ? (SOURCES_LICENCE[v.source] || String(v.source)) : 'aucune clé valable';
  const puces = puceLicence(v) + (v.revoquee === true ? '<span class="puce puce-arret">Révoquée par Naolytics</span>' : '');
  return sectionLicence('etat', 'La licence', `<div class="vue-puces">${puces}</div>
      ${message ? `<p class="licence-message">${escHtml(phraseCapitale(message))}</p>` : ''}
      <dl class="compte-faits licence-faits">
        ${fait('Installation', v.instance_id ? `<code>${escHtml(String(v.instance_id))}</code>` : '—')}
        ${fait('Niveau', escHtml(v.tier ? String(v.tier) : '—'))}
        ${fait(abonnement ? 'Clé à renouveler avant le' : 'Fin de la période', escHtml(jourLicence(v.fin)))}
        ${fait(suspendue ? 'Dernier jour prévu par la clé' : 'Sans nouvelle clé, arrêt après le',
    escHtml(jourLicence(v.dernier_jour)))}
        ${fait('Jours restants', escHtml(joursLicence(v.jours_restants)))}
        ${fait('Clé retenue', escHtml(source))}
        ${fait('Statut', escHtml(abonnementARegler(v) || LIBELLES_LICENCE[st] || st || '—'))}
        ${fait('Contrat', lienContrat('Lire le contrat de licence'))}
      </dl>
      <p class="vue-doux">${abonnement
    ? `La clé de licence se renouvelle seule, quand le cockpit se met à jour. « Vérifier de nouveau » la demande tout
        de suite : utile après un paiement, pour mettre l’abonnement à jour ici.`
    : contributionDe(v) ? 'La période avance avec votre contribution. « Vérifier de nouveau » met la licence à jour tout de suite.'
      : `Tant qu’elle est à jour chez Naolytics, la licence se renouvelle seule, quand le cockpit se met à jour.
        « Vérifier de nouveau » la demande tout de suite.`}</p>
      <div class="vue-actions"><button type="button" class="vue-btn petit second"
        data-licence-actualiser>Vérifier de nouveau</button></div>
      <p class="form-msg licence-msg" data-msg="etat"></p>`);
}

function cleLicenceHtml() {
  return sectionLicence('cle', 'Enregistrer une clé', `<form class="dv-form licence-form" data-licence-form autocomplete="off">
      <label>Coller la nouvelle clé de licence<textarea name="cle" rows="4" required spellcheck="false"
        autocomplete="off" autocapitalize="off"></textarea></label>
      <p class="dv-aide">Naolytics vous envoie cette clé. Le cockpit vérifie qu’elle est authentique et faite pour
        lui. Elle s’applique tout de suite, sans redémarrage.</p>
      <div class="dv-form-pied"><button type="submit" class="vue-btn petit">Enregistrer la clé</button>
        <span class="form-msg licence-msg" data-msg="cle"></span></div></form>`);
}

/* Un message sous ce qu'il dit : `etat` vrai pour un succès, 'encours' pour
   l'attente (une couleur neutre), rien pour un refus. */
function direEtat(msg, texte, etat) {
  if (!msg) return;
  msg.textContent = texte || '';
  msg.classList.toggle('ok', etat === true);
  msg.classList.toggle('encours', etat === 'encours');
}

/* Le verdict qu'un geste rend : META le prend (sous les clés que lit
   l'écran de la licence), le bandeau suit. Un verdict qui bloque pose
   l'écran de licence. */
function prendreVerdictLicence(v) {
  if (!v || typeof v !== 'object') return;
  if (v.bloque === true) { signalerLicenceBloquee(v); return; }
  if (META && typeof META === 'object') {
    const neuf = Object.assign({}, licenceDeMeta(), v);
    delete neuf.posee;
    const st = statutLicence(v);
    if (st) neuf.status = st;
    if (v.fin) neuf.expires = v.fin;
    META.licence = neuf;
  }
  try { majBandeauLicence(); } catch (_e) { /* le bandeau n'est pas vital */ }
}

async function rendreAdminLicence(body, page, suite) {
  if (!body) return;
  let racine = suite ? body.querySelector('.licence-admin') : null;
  if (suite && !racine) return;
  RENDU_LICENCE += 1;
  const n = RENDU_LICENCE;
  if (racine) racine.setAttribute('data-rendu', String(n));
  else {
    body.innerHTML = `<div class="licence-admin" data-rendu="${n}">
        <p class="licence-annonce" data-licence-annonce role="status" aria-live="polite"></p>
        <div class="licence-contenu"><p class="loading">Chargement de la licence…</p></div></div>`;
    racine = body.querySelector('.licence-admin');
  }
  const res = await jfetchSur('/api/licence', { method: 'GET' });
  if (!body.querySelector(`.licence-admin[data-rendu="${n}"]`)) return;
  if (res.status === 401) { location.reload(); return; }
  const lu = res.ok ? verdictDe(res.data) : null;
  const v = lu || (suite && suite.v) || null;
  if (v) {
    dessinerLicence(body, page, v);
    if (suite) {
      // Le geste a abouti, la relecture non : la page se dessine du verdict du geste, et le dit.
      direLicence(body, suite.section, lu ? suite.message : `${suite.message} ${relectureLicence(res)}`,
        lu ? suite.ok : false);
      // `focus: null` : la page s'est relue d'elle-même, le focus reste où il est.
      const cible = suite.focus === null ? null
        : (suite.focus && body.querySelector(suite.focus)) || body.querySelector(`#licence-t-${suite.section}`);
      if (cible && typeof cible.focus === 'function') cible.focus();
    }
    return;
  }
  const quoi = res.status === 403 ? 'Réservé aux superadmins.'
    : (res.ok ? 'La réponse du serveur est illisible — à faire : recharger la page.' : erreurDe(res));
  // Réessayer rejoue l'onglet (la coquille) ; un refus de droits ne se réessaie pas.
  const contenu = racine.querySelector('.licence-contenu');
  contenu.innerHTML = `<p class="vue-alerte" role="alert">${escHtml(quoi)}</p>${res.status === 403 ? ''
    : '<div class="vue-actions"><button type="button" class="vue-btn petit second" data-licence-reessayer>Réessayer'
      + '</button></div>'}`;
  const reessayer = contenu.querySelector('[data-licence-reessayer]');
  if (reessayer) reessayer.onclick = () => reessayerLicence(body, page);
}

// « Réessayer » : la coquille rejoue l'onglet dans un corps neuf ; le focus va à la page relue, ou au nouveau bouton.
async function reessayerLicence(body, page) {
  const parent = body.parentNode;
  try {
    if (page && typeof page.rafraichir === 'function') await page.rafraichir();
    else await rendreAdminLicence(body, page);
  } catch (_e) { /* la coquille dit sa panne */ }
  const racine = (parent || body).querySelector('.licence-admin');
  const cible = racine && (racine.querySelector('#licence-t-etat') || racine.querySelector('[data-licence-reessayer]'));
  if (cible && typeof cible.focus === 'function') cible.focus();
}

const relectureLicence = (res) => pasRelue(res.status === 403 ? 'réservé aux superadmins' : erreurDe(res));

/* Le message d'un geste se voit sous lui, et se lit à voix haute par la zone
   d'annonce, qui existait avant lui. `etat` : vrai pour un succès,
   'encours' pour l'attente (une couleur neutre), rien pour un refus. */
function direLicence(body, section, texte, etat) {
  direEtat(body.querySelector(`.licence-contenu [data-msg="${section}"]`), texte, etat);
  const annonce = body.querySelector('[data-licence-annonce]');
  if (annonce) annonce.textContent = texte || '';
}

function dessinerLicence(body, page, v) {
  const contenu = body.querySelector('.licence-contenu');
  contenu.removeAttribute('aria-busy');
  // Une licence à l'abonnement a SA section, une licence à la contribution a la sienne, en tête ;
  // une autre n'a rien à régler ici.
  const A = abonnementDe(v);
  const choix = contributionDe(v);
  contenu.innerHTML = `${choix ? contributionLicenceHtml() : ''}${etatLicenceHtml(v)}${
    A ? abonnementLicenceHtml(A) : ''}${cleLicenceHtml()}`;
  brancherAdminLicence(body, page, v);
  if (choix) {
    rendreContribution(contenu.querySelector('.licence-s-contribution'), {
      v, dire: (texte, etat) => direLicence(body, 'contribution', texte, etat),
      // Le choix a changé la licence : la page se relit, et redit ce qui vient d'être fait.
      apres: (texte, verdict) => {
        prendreVerdictLicence(verdict);
        if (verdict && verdict.bloque === true) return;       // l'écran de licence est posé
        // La clé redemandée à l'ouverture, sans que personne n'ait rien fait : rien ne se dit, le focus reste où il est.
        rendreAdminLicence(body, page, { section: 'contribution', message: texte, ok: true,
          focus: texte ? '#licence-t-contribution' : null, v: verdict || v });
      },
    });
  }
  ouvrirAbonnement(contenu, {
    essai: !!A && A.etat === 'essai',
    // L'arrêt change le verdict : la page se relit, et redit ce que le geste a fait.
    apresArret: (texte, verdict) => rendreAdminLicence(body, page,
      { section: 'abonnement', message: texte, ok: true, focus: '#licence-t-abonnement', v: verdict || v }),
  });
}

function brancherAdminLicence(body, page, v) {
  const racine = body.querySelector('.licence-admin');
  const contenu = body.querySelector('.licence-contenu');
  const rendu = racine && racine.getAttribute('data-rendu');
  // La page redessinée (un autre geste, la coquille) : la réponse n'écrit rien.
  const vivant = () => !!body.querySelector(`.licence-admin[data-rendu="${rendu}"]`);
  // Un geste à la fois : les boutons se désactivent le temps de la requête, la page se dit occupée.
  let enCours = false;
  const occupe = (oui) => {
    enCours = !!oui;
    contenu.querySelectorAll('button').forEach((b) => { b.disabled = !!oui; });
    if (oui) contenu.setAttribute('aria-busy', 'true');
    else contenu.removeAttribute('aria-busy');
  };
  const refaire = (section, message, ok, focus, verdict) => rendreAdminLicence(body, page,
    { section, message, ok, focus, v: verdict || v });

  const actualiser = contenu.querySelector('[data-licence-actualiser]');
  if (actualiser) {
    actualiser.onclick = async () => {
      if (enCours) return;
      occupe(true);
      direLicence(body, 'etat', 'Demande à Naolytics…', 'encours');
      const r = await jfetchSur('/api/licence/actualiser', { method: 'POST', body: '{}' });
      if (!vivant()) return;
      if (r.status === 401) { location.reload(); return; }
      if (!r.ok) {
        occupe(false);
        direLicence(body, 'etat', erreurDe(r));
        rendreLeFocus(actualiser);
        return;
      }
      const neuf = verdictDe(r.data);
      prendreVerdictLicence(neuf);
      if (neuf && neuf.bloque === true) return;               // l'écran de licence est posé
      const a = r.data && r.data.actualisation;
      const ok = !!(a && (a.etat === 'renouvelee' || a.etat === 'a_jour'));
      await refaire('etat', phraseCapitale(texteActualisation(a)) || 'Licence relue.', ok,
        '[data-licence-actualiser]', neuf);
    };
  }

  const form = contenu.querySelector('[data-licence-form]');
  if (form) {
    form.onsubmit = async (ev) => {
      if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
      if (enCours) return;
      const msg = form.querySelector('[data-msg="cle"]');
      const bouton = form.querySelector('button[type="submit"]');
      const res = await poserCleLicence(texteDuChamp(form, 'cle'), msg, occupe);
      if (!vivant()) return;
      if (!res) {
        direLicence(body, 'cle', msg ? msg.textContent : '');
        rendreLeFocus(bouton);
        return;
      }
      prendreVerdictLicence(res.v);
      if (res.v && res.v.bloque === true) return;             // l'écran de licence est posé
      const posee = res.posee !== false;
      // Sur le poste, le serveur l'écrit aussi dans le dépôt (`fichier_ecrit`) : elle part avec le prochain commit.
      const fichier = res.r.data && res.r.data.fichier_ecrit === true
        ? ' Elle est aussi écrite dans les fichiers de l’installation : dites-le à la personne qui la maintient.' : '';
      await refaire('cle', posee
        ? `Clé enregistrée.${res.v && res.v.message ? ` ${phraseCapitale(res.v.message)}` : ''}${fichier}`
        : 'Cette clé n’est pas plus récente que celle en place : rien n’a changé.', posee,
      '[data-licence-form] button', res.v);
    };
  }
}

/* ═══════════════════════════════════════════════════════════════════════
   L'ABONNEMENT — la licence par utilisateur

   À l'abonnement, la licence se paie par utilisateur et par mois, après
   un essai gratuit, sans carte — sa durée et le prix viennent de l'éditeur
   (la clé, puis GET /api/licence/abonnement), jamais d'ici. RIEN NE SE
   BLOQUE : l'essai terminé, le cockpit propose l'abonnement — le bandeau,
   cette section d'Administration › Licence — et continue de servir. Ce que la
   section dit d'abord vient du verdict de la licence (`abonnement`, que le
   juge lit dans la clé : l'essai, s'il est terminé, l'abonnement en cours,
   un prélèvement en échec), sans rien demander à personne. Le reste ne se
   demande qu'au geste (`ouvrirAbonnement`) : GET /api/licence/abonnement
   rend ce que le cockpit compte (`a_prelever`, les comptes techniques), le
   prix, l'abonnement et le dernier règlement.

   Le calcul se lit en clair — le nombre d'utilisateurs, le prix, le total
   par mois — avec les nombres du serveur : sont comptés les comptes ouverts
   dont la personne a choisi son mot de passe, pas les comptes techniques.
   « Ouvrir la page de paiement » (POST /api/licence/abonnement, sans
   nombre : le serveur compte lui-même) ouvre dans un nouvel onglet la page
   de paiement, dont seule la FORME est admise (`PAGE_DE_PAIEMENT`), et la
   section dit sur quel site elle s'ouvre ; un lien la rouvre si le
   navigateur l'a bloquée. Tant que l'essai court, la page n'enregistre que
   le moyen de paiement : le premier prélèvement attend sa fin. Avant le
   geste, la section dit que le montant suivra le nombre d'utilisateurs ;
   l'abonnement souscrit, qu'il le suit à quelques jours près et qu'une
   forte hausse se prélève par paliers (les bornes sont celles du control
   plane, le cockpit n'en écrit aucune). Le paiement
   fait, « Vérifier de nouveau » rapporte la clé qui le dit. « Arrêter
   l'abonnement » (POST /api/licence/abonnement/arret) se confirme d'un
   second clic ; le verdict que l'arrêt rend corrige META, et la page se
   relit (`apresArret`). Aucun texte ne nomme le prestataire.
   ═══════════════════════════════════════════════════════════════════════ */
let RENDU_ABONNEMENT = 0;

// `12050` → « 120,50 € » ; un montant que Naolytics tait (`null`) → « — ».
function eurosDe(centimes) {
  if (centimes === null || centimes === undefined || centimes === '') return '—';
  const n = Number(centimes);
  return Number.isFinite(n) ? `${(n / 100).toFixed(2).replace('.', ',')} €` : '—';
}

const montantConnu = (v) => typeof v === 'number' && Number.isFinite(v);

/* La FORME d'une page de paiement, et elle seule — la règle de abonnement_core.PAGE_DE_PAIEMENT, en entier : la
   page de l'éditeur, en https, sur un nom de domaine (ni adresse IP, ni port, ni identifiants), au plus cinq
   segments de chemin, et une transaction (`?_ptxn=txn_…`). Son adresse n'est écrite nulle part ici : elle vient
   du service, et la personne lit sur quel site elle s'ouvre. */
const PAGE_DE_PAIEMENT = new RegExp('^https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,24}'
  + '(?:/[A-Za-z0-9_~-][A-Za-z0-9._~-]{0,100}){0,5}/?\\?_ptxn=txn_[a-z0-9]{1,64}$');

const ETATS_PRELEVEMENT = {
  en_attente: 'Une page de paiement est ouverte : l’abonnement commence quand le moyen de paiement y est enregistré.',
  en_echec: 'Le dernier prélèvement a échoué : ouvrez la page de paiement pour enregistrer un nouveau moyen de '
    + 'paiement.',
  arrete: 'L’abonnement est arrêté : plus rien n’est prélevé.',
};

// « 1 utilisateur », « 12 utilisateurs ».
function utilisateursDits(n) {
  return `${n} utilisateur${n > 1 ? 's' : ''}`;
}

// Le site d'une adresse https, pour dire à la personne où s'ouvre la page de paiement.
function siteDe(url) {
  const m = /^https:\/\/([^/?#]+)/.exec(String(url || ''));
  return m ? m[1] : 'le site de l’éditeur';
}

// La section d'Administration › Licence : l'état, lu dans le verdict, et le geste qui déplie le reste.
function abonnementLicenceHtml(A) {
  const prix = eurosRonds(A.prix);
  // Sans prix dans la clé, et rien ne court : l'abonnement se prépare avec l'éditeur, rien ne se souscrit d'ici.
  if (!prix && (A.etat === 'essai' || A.etat === 'a_souscrire')) {
    return sectionLicence('abonnement', 'L’abonnement', `<p class="licence-message abonnement-etat">${
      escHtml(phraseCapitale(phraseAbonnement(A)))}</p>${surDevisHtml('https://naolytics.ai/tarifs/')}
      <p class="form-msg licence-msg" data-msg="abonnement"></p>`);
  }
  const tarif = prix ? `coûte ${prix} HT par utilisateur et par mois` : 'se paie par utilisateur et par mois';
  const geste = A.etat === 'actif' ? 'Voir mon abonnement'
    : (A.etat === 'en_echec' ? 'Mettre à jour le paiement' : 'Souscrire l’abonnement');
  return sectionLicence('abonnement', 'L’abonnement', `<p class="licence-message abonnement-etat">${
    escHtml(phraseCapitale(phraseAbonnement(A)))}</p>
      <p class="vue-doux">L’abonnement ${escHtml(tarif)}, après un essai gratuit. Un utilisateur est une
        personne dont le compte est ouvert et qui a choisi son mot de passe. Les comptes techniques ne comptent pas
        (Administration › Comptes). Vous payez l’hébergement et l’IA à part, à leurs fournisseurs.</p>
      <div class="vue-actions"><button type="button" class="vue-btn petit${A.etat === 'actif' ? ' second' : ''}"
        data-abonnement-ouvrir>${geste}</button></div>
      <div class="abonnement" data-abonnement hidden></div>
      <p class="form-msg licence-msg" data-msg="abonnement"></p>`);
}

// Où écrire pour un abonnement sur devis. L'adresse vient de l'éditeur, ou d'ici : une page https, rien d'autre.
const PAGE_DE_CONTACT = /^https:\/\/(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}(?:\/[A-Za-z0-9._~-]{1,100}){0,5}\/?$/;

function surDevisHtml(contact) {
  return `<p class="vue-doux abonnement-devis">Contactez-nous pour une proposition adaptée à votre entreprise. L’IA et
      l’hébergement sont facturés séparément.</p>${PAGE_DE_CONTACT.test(contact)
    ? `<div class="vue-actions"><a class="vue-btn petit" href="${escHtml(contact)}" target="_blank"
      rel="noopener noreferrer">Nous contacter</a></div>` : ''}`;
}

// Le bouton déplie le bloc voisin, qui se demande alors au serveur.
function ouvrirAbonnement(racine, options) {
  if (!racine) return;
  for (const b of racine.querySelectorAll('[data-abonnement-ouvrir]')) {
    b.onclick = () => {
      const el = racine.querySelector('[data-abonnement]');
      if (!el) return;
      el.hidden = false;
      b.hidden = true;
      rendreAbonnement(el, options || {});
    };
  }
}

async function rendreAbonnement(el, options) {
  if (!el) return;
  const opts = options || {};
  RENDU_ABONNEMENT += 1;
  const n = String(RENDU_ABONNEMENT);
  el.setAttribute('data-rendu-abonnement', n);
  el.innerHTML = '<p class="loading">Chargement de l’abonnement…</p>';
  const res = await jfetchSur('/api/licence/abonnement', { method: 'GET' });
  // Un rendu plus récent a pris la main, ou le bloc a quitté la page : rien ne s'écrit.
  if (el.getAttribute('data-rendu-abonnement') !== n) return;
  if (res.status === 401) { location.reload(); return; }
  if (!res.ok) {
    el.innerHTML = `<p class="vue-alerte" role="alert">${escHtml(phraseCapitale(erreurDe(res)))}</p>
      <div class="vue-actions"><button type="button" class="vue-btn petit second"
        data-abonnement-reessayer>Réessayer</button></div>`;
    const b = el.querySelector('[data-abonnement-reessayer]');
    if (b) b.onclick = () => rendreAbonnement(el, opts);
    return;
  }
  dessinerAbonnement(el, res.data || {}, opts);
}

function abonnementHtml(c, opts) {
  if (c.a_l_abonnement === false) {
    return `<p class="vue-doux abonnement-autre">Cette licence n’est pas à l’abonnement : il n’y a rien à souscrire
      ici.</p>`;
  }
  const prix = Number.isInteger(c.prix) && c.prix > 0 ? c.prix : null;
  const n = Number.isInteger(c.a_prelever) && c.a_prelever > 0 ? c.a_prelever : null;
  const comptes = c.comptes && typeof c.comptes === 'object' ? c.comptes : {};
  const a = c.abonnement && typeof c.abonnement === 'object' ? c.abonnement : null;
  const d = c.derniere && typeof c.derniere === 'object' ? c.derniere : null;
  const actif = !!a && a.statut === 'actif';
  const lignes = [];
  // Sur devis, et rien ne court : aucun calcul, aucune page de paiement — où écrire.
  if (typeof c.contact === 'string' && c.contact && !actif && !(a && a.statut === 'en_echec')) {
    return surDevisHtml(c.contact);
  }
  if (n !== null && prix !== null) {
    lignes.push(`<p class="abonnement-calcul"><b>${utilisateursDits(n)} × ${escHtml(eurosRonds(prix))} HT = ${
      escHtml(eurosRonds(n * prix))} HT par mois</b></p>`);
  } else if (n === null) {
    lignes.push('<p class="vue-doux abonnement-calcul">Le nombre d’utilisateurs n’est pas disponible pour '
      + 'l’instant.</p>');
  }
  const t = Number.isInteger(comptes.techniques) ? comptes.techniques : 0;
  if (t > 0) {
    lignes.push(`<p class="vue-doux abonnement-techniques">${t} compte${t > 1 ? 's' : ''} technique${t > 1 ? 's' : ''}
      non compté${t > 1 ? 's' : ''}.</p>`);
  }
  if (actif) {
    const combien = Number.isInteger(a.personnes) && montantConnu(a.montant)
      ? ` : ${utilisateursDits(a.personnes)}, ${escHtml(eurosRonds(a.montant))} HT par mois` : '';
    lignes.push(`<p class="abonnement-cours">Abonnement en cours${combien}. Le montant suit le nombre
      d’utilisateurs du cockpit, à quelques jours près. Si ce nombre augmente beaucoup, le montant monte par étapes,
      d’une facture à l’autre.</p>`);
    if (a.premier_prelevement) {
      lignes.push(`<p class="vue-doux abonnement-premier">L’essai gratuit continue : rien n’est prélevé avant le ${
        escHtml(jourLicence(a.premier_prelevement))}.</p>`);
    }
    if (a.arret_prevu) {
      lignes.push(`<p class="abonnement-arret-prevu">Il s’arrête le ${escHtml(jourLicence(a.arret_prevu))} : plus
        rien ne sera prélevé ensuite.</p>`);
    }
  } else if (a && ETATS_PRELEVEMENT[a.statut]) {
    lignes.push(`<p class="abonnement-cours">${escHtml(ETATS_PRELEVEMENT[a.statut])}</p>`);
  }
  if (d) {
    const quand = d.reglee_le ? ` le ${escHtml(jourLicence(String(d.reglee_le).slice(0, 10)))}` : '';
    lignes.push(`<p class="vue-doux abonnement-derniere">${montantConnu(d.montant)
      ? `Dernier règlement : ${escHtml(eurosRonds(d.montant) || eurosDe(d.montant))} HT${quand ? `,${quand}` : ''}.`
      : `Dernier règlement${quand}.`}</p>`);
  }
  if (c.paiement_en_ligne !== true) {
    lignes.push(`<p class="vue-doux abonnement-hors-ligne">Le paiement en ligne n’est pas encore ouvert : il n’y a
      rien à faire pour l’instant, et votre essai continue.</p>`);
    return lignes.join('');
  }
  let geste = '';
  if (actif) {
    geste = a.arret_prevu ? '' : `<button type="button" class="vue-btn petit second"
      data-abonnement-arreter>Arrêter l’abonnement</button>`;
  } else {
    if (opts.essai && c.essai_fin) {
      lignes.push(`<p class="vue-doux abonnement-essai">Pendant l’essai, rien n’est prélevé : la page enregistre
        votre moyen de paiement, et le premier prélèvement a lieu le ${escHtml(jourLicence(c.essai_fin))}.</p>`);
    }
    // Avant de payer : le montant de la page n'est pas figé, il suivra le nombre de comptes.
    lignes.push(`<p class="vue-doux abonnement-suivi">Le montant suit ensuite le nombre d’utilisateurs du cockpit,
      à la hausse comme à la baisse, sans nouvelle page de paiement.</p>`);
    lignes.push(`<p class="vue-doux abonnement-contrat">En souscrivant, vous acceptez le ${
      lienContrat('contrat de licence')}.</p>`);
    geste = `<button type="button" class="vue-btn petit" data-abonnement-souscrire${n === null ? ' disabled' : ''}>Ouvrir
      la page de paiement</button>`;
  }
  return `${lignes.join('')}
    <div class="dv-form-pied abonnement-pied">${geste}
      <span class="form-msg abonnement-msg" data-msg="abonnement-geste" aria-live="polite"></span></div>
    <p class="abonnement-paiement" hidden></p>`;
}

function dessinerAbonnement(el, c, opts) {
  el.innerHTML = abonnementHtml(c, opts);
  const msg = el.querySelector('[data-msg="abonnement-geste"]');
  const lien = el.querySelector('.abonnement-paiement');
  const rendu = el.getAttribute('data-rendu-abonnement');
  const vivant = () => el.getAttribute('data-rendu-abonnement') === rendu;

  const souscrire = el.querySelector('[data-abonnement-souscrire]');
  if (souscrire) {
    souscrire.onclick = async () => {
      if (souscrire.disabled) return;
      souscrire.disabled = true;
      direMessage(msg, 'Ouverture de la page de paiement…');
      // Sans nombre : le serveur compte lui-même les utilisateurs.
      const r = await jfetchSur('/api/licence/abonnement', { method: 'POST', body: '{}' });
      if (!vivant()) return;
      souscrire.disabled = false;
      if (r.status === 401) { location.reload(); return; }
      if (!r.ok) {
        direMessage(msg, phraseCapitale(erreurDe(r)));
        rendreLeFocus(souscrire);
        return;
      }
      const data = r.data || {};
      // La forme d'une page de paiement et elle seule : le serveur l'a déjà vérifiée, le front ne l'ouvre pas autrement.
      if (data.statut !== 'a_payer' || typeof data.url !== 'string' || !PAGE_DE_PAIEMENT.test(data.url)) {
        direMessage(msg, 'La réponse du service est illisible : réessayez plus tard. Aucune page n’a été ouverte.');
        return;
      }
      let ouverte = null;
      try {
        if (typeof window !== 'undefined' && window && typeof window.open === 'function') {
          // Sans `Referer` : l'adresse du cockpit — le domaine du client — ne part pas avec la page.
          ouverte = window.open(data.url, '_blank', 'noopener,noreferrer');
        }
      } catch (_e) { /* un navigateur qui bloque l'onglet : le lien reste */ }
      const combien = Number.isInteger(data.personnes) && montantConnu(data.montant)
        ? `, pour ${utilisateursDits(data.personnes)} (${eurosRonds(data.montant)} HT par mois)` : '';
      const premier = data.premier_prelevement
        ? ` Rien n’est prélevé avant le ${jourLicence(data.premier_prelevement)} : la page enregistre le moyen de `
          + 'paiement.' : '';
      direMessage(msg, `La page de paiement s’ouvre dans un nouvel onglet, sur ${siteDe(data.url)}${combien}.${premier}`
        + ' Une fois le paiement enregistré, revenez ici : « Vérifier de nouveau » met l’abonnement à jour.', true);
      if (lien) {
        lien.hidden = false;
        lien.innerHTML = `<a href="${escHtml(data.url)}" target="_blank" rel="noopener noreferrer">${
          ouverte ? 'Rouvrir la page de paiement' : 'Ouvrir la page de paiement'}</a>`;
      }
    };
  }

  const arreter = el.querySelector('[data-abonnement-arreter]');
  if (arreter) {
    let confirme = false;
    arreter.onclick = async () => {
      if (arreter.disabled) return;
      // Un second clic confirme : l'arrêt ne part pas d'un clic égaré.
      if (!confirme) {
        confirme = true;
        arreter.textContent = 'Confirmer l’arrêt';
        direMessage(msg, 'L’abonnement s’arrêtera à la fin du mois payé, ou tout de suite si rien n’a encore '
          + 'été prélevé. Plus rien ne sera prélevé ensuite. Sans essai ni abonnement, vous n’aurez plus le '
          + 'droit d’utiliser Naolytics. Vous garderez trente jours pour exporter vos données. Cliquez de '
          + 'nouveau pour confirmer.');
        return;
      }
      arreter.disabled = true;
      direMessage(msg, 'Arrêt en cours…');
      const r = await jfetchSur('/api/licence/abonnement/arret', { method: 'POST', body: '{}' });
      if (!vivant()) return;
      if (r.status === 401) { location.reload(); return; }
      if (!r.ok) {
        arreter.disabled = false;
        direMessage(msg, phraseCapitale(erreurDe(r)));
        rendreLeFocus(arreter);
        return;
      }
      const data = r.data || {};
      // Le plafond du jour des vérifications plein : la clé n'a pas été redemandée, le serveur dit quand elle viendra.
      const differee = data.actualisation === null && typeof data.detail === 'string' && data.detail
        ? ` ${phraseCapitale(data.detail)}` : '';
      const texte = `${data.arret_prevu
        ? `L’abonnement s’arrêtera le ${jourLicence(data.arret_prevu)} : plus rien ne sera prélevé ensuite.`
        : 'Abonnement arrêté : plus rien ne sera prélevé.'}${differee}`;
      if (data.licence && typeof data.licence === 'object') prendreVerdictLicence(data.licence);
      direMessage(msg, texte, true);
      if (typeof opts.apresArret === 'function') opts.apresArret(texte, data.licence);
    };
  }
}

/* ═══════════════════════════════════════════════════════════════════════
   LA CONTRIBUTION — le montant mensuel d'une licence particulière

   Une licence convenue par écrit avec l'éditeur peut se régler par une
   contribution mensuelle, dont le montant s'écrit ici. La clé le dit
   (`contributionDe`), à un superadmin seulement. Le même bloc en deux
   places : en tête d'Administration › Licence, et sur l'écran d'arrêt, où un
   choix suffit à relancer le cockpit. Il se lit chez l'éditeur à
   l'ouverture de la page (GET /api/licence/contribution), et dit où en est
   l'entreprise (`etatContribution`) :
   - `a_venir` : rien n'est demandé, et le jour de la question ;
   - `a_choisir` : la question, et un champ VIDE ;
   - `en_attente` : une page de paiement ouverte, et aucun paiement reçu ;
   - `actif` : le montant, son prochain prélèvement, une hausse qui attend ;
   - `en_echec` : le dernier prélèvement n'est pas passé ;
   - `choisie` : la question est réglée pour cette période.

   LE CHAMP EST VIDE : ni valeur, ni exemple, ni curseur, ni moyenne. Le
   minimum du paiement en ligne ne se dit qu'à qui a écrit moins. Vide n'est
   pas zéro (`montantSaisi`), et zéro se confirme comme un montant : avant
   chaque envoi, la personne relit ce qui se passera (`confirmerHtml`). Le
   texte devient des centimes entiers ICI, sans passer par un nombre à
   virgule, et c'est le montant relu qui part.

   LES CONDITIONS NE SONT PAS ICI : ce que l'entreprise a accepté
   (`conditions`), et la phrase qui annonce la suite (`annonce`), viennent de
   l'éditeur avec l'état.

   RIEN NE SE DIT PAYÉ sans l'éditeur : la page de paiement (par sa forme
   seule, `PAGE_DE_PAIEMENT`) s'ouvre dans un nouvel onglet ; « Vérifier mon
   paiement » relit l'état, et ne confirme que le montant attendu
   (`issueDuPaiement`). Un envoi qui échoue relit l'état aussi, puis dit
   pourquoi. Quand l'éditeur en sait plus que la clé (un paiement arrivé, un
   choix fait ailleurs), la clé se redemande une fois (`cleEnRetard`), et la
   page se relit. Aucun texte ne nomme le prestataire.

   L'hôte (`hote`) : `v` (le verdict affiché), `arretee` (l'écran d'arrêt),
   `dire(texte, etat)` (le message sous le bloc), `apres(texte, verdict)`
   (la licence a changé).
   ═══════════════════════════════════════════════════════════════════════ */
let RENDU_CONTRIBUTION = 0;
// Un état appris de l'éditeur ne redemande la clé qu'une fois : jamais une boucle.
const CLES_REDEMANDEES = new Set();
const QUESTION_CONTRIBUTION = 'Quelle valeur Naolytics a-t-il pour votre entreprise ?';

const titreContributionHtml = (t) => `<div class="vue-carte-tete"><h2 id="licence-t-contribution" tabindex="-1">${
  escHtml(t)}</h2></div>`;

// Le bloc, avant sa lecture. `annonce` : sans zone d'annonce autour (l'écran d'arrêt), le message se lit à voix haute
// lui-même — et reste donc dans la page, même vide.
function contributionBlocHtml(annonce) {
  return `<div class="contribution" data-contribution>${titreContributionHtml('Votre contribution')}
      <p class="loading">Chargement de votre contribution…</p></div>
    ${annonce ? '<p class="form-msg contribution-msg" data-msg="contribution" aria-live="polite"></p>'
    : '<p class="form-msg licence-msg" data-msg="contribution"></p>'}
    <details class="contribution-conditions" data-contribution-conditions hidden></details>`;
}

function contributionLicenceHtml() {
  return `<section class="vue-carte licence-carte licence-s-contribution" aria-labelledby="licence-t-contribution">${
    contributionBlocHtml(false)}</section>`;
}

const prelevementDe = (c) => (c.abonnement && typeof c.abonnement === 'object' ? c.abonnement : null);
// « 120,50 € HT par mois » ; un montant que l'éditeur tait (une clé échue) → ''.
const parMois = (centimes) => (eurosRonds(centimes) ? `${eurosRonds(centimes)} HT par mois` : '');
// Le montant qu'un paiement attend : celui d'une hausse, ou le premier.
const montantAttendu = (c) => { const a = prelevementDe(c); return a ? (a.a_confirmer || a.montant) : null; };

function etatContribution(c) {
  const a = prelevementDe(c);
  if (c.a_la_contribution !== true) return 'autre';
  if (c.ouverte !== true) return 'a_venir';
  if (a && (a.statut === 'actif' || a.statut === 'en_echec' || a.statut === 'en_attente')) return a.statut;
  return c.a_choisir === true ? 'a_choisir' : 'choisie';
}

/* L'éditeur en sait-il plus que la clé ? Une période plus longue, une autre
   question, un autre prélèvement, ou un autre modèle de licence. */
function cleEnRetard(v, c) {
  const k = contributionDe(v);
  if (!k) return false;
  if (c.a_la_contribution !== true) return true;
  const a = prelevementDe(c);
  const statut = a && (a.statut === 'actif' || a.statut === 'en_echec') ? a.statut : 'aucun';
  return (!!c.fin && !!v.fin && c.fin > v.fin) || k.statut !== statut || (k.demande || null) !== (c.demande || null);
}

/* Ce que la personne a écrit → `{centimes}`, un entier, ou `{erreur}`. Une
   virgule ou un point, deux décimales au plus ; les espaces et le signe €
   s'ôtent. Rien ne s'arrondit ni ne se devine. */
function montantSaisi(texte, c) {
  const t = String(texte || '').replace(/[\s€]/g, '');
  if (!t) return { erreur: 'Écrivez un montant, ou choisissez « Ne rien verser pour cette période ».' };
  if (t[0] === '-') return { erreur: 'Écrivez un montant positif, ou zéro.' };
  const m = /^(\d{1,12})(?:[.,](\d{1,2}))?$/.exec(t);
  if (!m) return { erreur: 'Écrivez le montant en chiffres, avec deux décimales au plus.' };
  const centimes = Number(m[1]) * 100 + Number((m[2] || '').padEnd(2, '0'));
  if (centimes > 0 && centimes < c.minimum_en_ligne) {
    return { erreur: `Le paiement en ligne commence à ${eurosRonds(c.minimum_en_ligne)} HT par mois. Vous pouvez aussi `
      + 'ne rien verser.' };
  }
  if (Number.isInteger(c.montant_max) && centimes > c.montant_max) {
    return { erreur: `Vérifiez le montant : il dépasse ${eurosRonds(c.montant_max)} par mois.` };
  }
  return { centimes };
}

// Ce qui arrive sans réponse : rien n'est prélevé, et le dernier jour servi.
function sansReponseDit(c, arretee) {
  if (arretee) return 'Votre choix relance le cockpit, même si vous ne versez rien.';
  return `Sans réponse de votre part, rien n’est prélevé${c.dernier_jour
    ? `, et le cockpit s’arrête après le ${jourLicence(c.dernier_jour)}` : ''}.`;
}

const boutonContribution = (quoi, texte, second) => `<button type="button" class="vue-btn petit${second ? ' second' : ''}"
  data-contribution-${quoi}>${escHtml(texte)}</button>`;

// Le champ, vide, et les deux réponses. `retour` : la personne venait modifier, elle peut renoncer.
function saisieHtml(c, retour) {
  const rien = boutonContribution('zero', 'Ne rien verser pour cette période', true);
  const annuler = retour ? boutonContribution('revenir', 'Annuler', true) : '';
  // Le paiement en ligne fermé : seul zéro se choisit, et la page le dit.
  if (c.paiement_en_ligne !== true) {
    return `<p class="vue-doux">Le paiement en ligne n’est pas encore ouvert. Pour l’instant, vous pouvez seulement
      choisir de ne rien verser. La question vous sera reposée.</p><div class="vue-actions">${rien}${annuler}</div>`;
  }
  return `<form class="dv-form contribution-form" data-contribution-form autocomplete="off" novalidate>
      <label>Montant mensuel HT en euros<input name="montant" type="text" inputmode="decimal" autocomplete="off"
        spellcheck="false"></label>
      <div class="dv-form-pied"><button type="submit" class="vue-btn petit">Continuer</button>${rien}${annuler}</div>
    </form>`;
}

// Où en est l'entreprise, et ce qu'elle peut faire.
function etatContributionHtml(c, arretee) {
  const a = prelevementDe(c);
  const d = c.derniere && typeof c.derniere === 'object' ? c.derniere : null;
  const faits = (lignes) => `<dl class="compte-faits licence-faits">${lignes.filter(Boolean).map(([dt, dd]) => (
    `<div><dt>${escHtml(dt)}</dt><dd>${escHtml(dd)}</dd></div>`)).join('')}</dl>`;
  const dire = (texte) => `<p class="licence-message">${escHtml(texte)}</p>`;
  const doux = (texte) => `<p class="vue-doux">${escHtml(texte)}</p>`;
  const quand = (jour) => (jour ? `, le ${jourLicence(jour)}` : '');
  const fin = c.fin ? ['Fin de la période', jourLicence(c.fin)] : null;
  const paye = d && d.montant > 0 ? ['Dernier paiement',
    `${eurosRonds(d.montant)} HT${quand(String(d.reglee_le || '').slice(0, 10))}`] : null;
  const modifier = boutonContribution('changer', 'Modifier ma contribution', true);
  const verifier = boutonContribution('verifier', 'Vérifier mon paiement', true);
  const autre = boutonContribution('changer', 'Choisir un autre montant', true);
  // Un montant que l'éditeur tait ne se renvoie pas : la personne l'écrit de nouveau.
  const reprendre = montantAttendu(c) ? boutonContribution('reprendre', 'Reprendre le paiement') : '';
  const actions = (...b) => `<div class="vue-actions">${b.join('')}</div>`;

  switch (etatContribution(c)) {
    case 'a_venir':
      return titreContributionHtml('Votre contribution')
        + dire(`Rien ne vous est demandé${c.demande ? ` avant le ${jourLicence(c.demande)}` : ' pour l’instant'}.`)
        + (c.annonce ? doux(c.annonce) : '') + doux(sansReponseDit(c, arretee));
    case 'a_choisir':
      return titreContributionHtml(QUESTION_CONTRIBUTION)
        + dire('Choisissez votre contribution mensuelle pour toute l’entreprise. Vous pourrez la modifier à tout '
          + 'moment. Un montant positif sera prélevé chaque mois après votre confirmation.')
        + saisieHtml(c, false) + doux(sansReponseDit(c, arretee));
    case 'en_attente':
      return titreContributionHtml('Votre paiement n’est pas confirmé')
        + dire(`${parMois(a.montant) ? `Vous avez choisi ${parMois(a.montant)}. ` : ''}Si vous venez de payer, `
          + 'attendez un instant, puis vérifiez.')
        + (arretee ? '' : doux(`Sans paiement ni autre choix, rien n’est prélevé${c.dernier_jour
          ? `, et le cockpit s’arrête après le ${jourLicence(c.dernier_jour)}` : ''}.`))
        + actions(reprendre, verifier, autre);
    case 'en_echec':
      return titreContributionHtml('Votre prélèvement a échoué')
        + dire(`${parMois(a.montant) ? `Vous avez choisi ${parMois(a.montant)}. ` : ''}Le dernier prélèvement n’est `
          + 'pas passé.')
        + (arretee || !c.dernier_jour ? '' : doux('Sans paiement ni autre choix, le cockpit s’arrête après le '
          + `${jourLicence(c.dernier_jour)}.`))
        + actions(reprendre, autre);
    case 'actif':
      return titreContributionHtml('Votre contribution')
        // Elle se prélève, et la période est finie : l'éditeur n'a pas reçu la confirmation du dernier paiement.
        + dire(arretee || c.passee === true ? 'Votre contribution est prélevée chaque mois, mais votre dernier paiement '
          + 'n’est pas confirmé. Contactez Naolytics : vous n’avez rien d’autre à payer.'
          : parMois(a.montant) ? `Vous versez ${parMois(a.montant)}, pour toute l’entreprise.`
            : 'Votre contribution est prélevée chaque mois.')
        + faits([a.arret_prevu ? ['Fin du prélèvement', jourLicence(a.arret_prevu)]
          : a.prochain_prelevement ? ['Prochain prélèvement', `${parMois(a.montant) ? `${eurosRonds(a.montant)} HT, le `
            : ''}${jourLicence(a.prochain_prelevement)}`] : null, fin, paye])
        + (parMois(a.a_confirmer) ? doux(`Le passage à ${parMois(a.a_confirmer)} attend votre accord sur la page de `
          + 'paiement. D’ici là, rien ne change.') + actions(reprendre, verifier, modifier) : actions(modifier));
    case 'choisie':
      return titreContributionHtml('Votre contribution')
        + dire(!d ? `Rien ne vous est demandé${c.demande ? ` avant le ${jourLicence(c.demande)}` : ' pour l’instant'}.`
          : d.montant > 0 ? 'Votre dernier mois est payé. Aucun autre prélèvement n’est prévu.'
            : 'Vous avez choisi de ne rien verser pour cette période.')
        + faits([fin, c.demande ? ['Prochaine question', jourLicence(c.demande)] : null, paye])
        + actions(modifier);
    default:
      return titreContributionHtml('Votre contribution')
        + dire('Votre licence a changé : il n’y a plus rien à choisir ici. Rechargez la page.');
  }
}

/* Ce qui se passera, relu avant l'envoi. → le titre, les phrases, le bouton.
   La TVA est celle de la page de paiement : le cockpit ne la calcule pas. */
function confirmerHtml(c, centimes, arretee) {
  const a = prelevementDe(c);
  const court = !!a && (a.statut === 'actif' || a.statut === 'en_echec');
  const points = [];
  let titre;
  let bouton;
  if (centimes === 0) {
    titre = 'Ne rien verser pour cette période';
    bouton = 'Confirmer';
    points.push(`Rien n’est prélevé, et le cockpit ${arretee ? 'repart' : 'reste ouvert'}.`);
    if (court) {
      points.push(`Le prélèvement${parMois(a.montant) ? ` de ${parMois(a.montant)}` : ''} s’arrête. Un mois déjà payé n’est `
        + 'pas remboursé.');
    } else if (a && a.statut === 'en_attente') points.push('La page de paiement déjà ouverte se ferme.');
    points.push('La question vous sera reposée le mois prochain.');
  } else {
    titre = `Votre contribution : ${parMois(centimes)}`;
    const le = a && a.prochain_prelevement ? ` du ${jourLicence(a.prochain_prelevement)}` : '';
    // Un montant qui court ne monte, ou ne reprend, que confirmé sur la page de paiement.
    const page = !a || a.statut !== 'actif' || !!a.arret_prevu || !(centimes <= a.montant);
    bouton = page ? 'Ouvrir la page de paiement' : 'Confirmer ce montant';
    if (!page) {
      points.push(centimes === a.montant ? 'C’est votre montant actuel. Il reste prélevé chaque mois.'
        : `Le nouveau montant s’applique au prochain prélèvement${le ? `, celui${le}` : ''}.`);
      if (centimes < a.montant) points.push('Le mois en cours est déjà payé : il n’est pas remboursé.');
      if (a.a_confirmer) points.push('La hausse en attente est annulée.');
      points.push('La TVA s’ajoute à ce montant.');
    } else {
      points.push('La TVA s’ajoute à ce montant. La page de paiement affiche le total.');
      // Un prélèvement qui s'arrête aujourd'hui laisse la place tout de suite.
      if (a && a.statut === 'actif' && (le || !a.arret_prevu)) {
        points.push(`${le ? 'Rien n’est prélevé aujourd’hui. ' : ''}Le nouveau montant s’applique au prochain `
          + `prélèvement${le ? `, celui${le}` : ''}.`);
        if (!a.arret_prevu) points.push('Tant que vous ne le confirmez pas sur la page de paiement, rien ne change.');
      } else if (c.premier_prelevement) {
        points.push('Rien n’est prélevé aujourd’hui : ce mois est déjà payé. Le premier prélèvement a lieu le '
          + `${jourLicence(c.premier_prelevement)}, puis chaque mois, à la même date.`);
      } else {
        points.push('Le premier prélèvement a lieu quand vous validez le paiement. Les suivants ont lieu chaque mois, à '
          + 'la même date.');
      }
    }
    points.push('Vous pourrez changer ce montant ou l’arrêter à tout moment.');
  }
  return `${titreContributionHtml(titre)}
    <ul class="contribution-points">${points.map((p) => `<li>${escHtml(p)}</li>`).join('')}</ul>
    <div class="vue-actions">${boutonContribution('confirmer', bouton)}${
  boutonContribution('revenir', centimes === 0 ? 'Revenir' : 'Modifier le montant', true)}</div>`;
}

// La page de paiement est ouverte : où, ce qui reste à faire, et rien qui se dise payé.
function paiementHtml(centimes, url, premier) {
  return `${titreContributionHtml(`Votre contribution : ${parMois(centimes)}`)}
    <p class="licence-message">La page de paiement s’ouvre dans un nouvel onglet, sur ${escHtml(siteDe(url))}. Si rien ne
      s’ouvre, utilisez le bouton.</p>
    <p class="vue-doux">${escHtml(premier
    ? `Confirmez-y le nouveau montant aujourd’hui : il sera prélevé à partir du ${jourLicence(premier)}. D’ici là, rien `
      + 'ne change.'
    : 'Une fois le paiement validé, revenez ici et vérifiez-le.')}</p>
    <div class="vue-actions"><a class="vue-btn petit" data-contribution-page href="${escHtml(url)}" target="_blank"
      rel="noopener noreferrer">Ouvrir la page de paiement</a>${
  boutonContribution('verifier', 'Vérifier mon paiement', true)}</div>`;
}

// Les conditions que l'entreprise a acceptées, en entier, repliées : un titre et son texte par point.
function conditionsHtml(k) {
  const quand = k.acceptees_le ? ` le ${jourLicence(String(k.acceptees_le).slice(0, 10))}` : '';
  const points = String(k.texte || '').split(/\n\s*\n/).map((p) => p.trim().split('\n')).map(([tete, ...suite]) => (
    /^\d+\. /.test(tete) && suite.length ? `<p><b>${escHtml(tete)}</b>${escHtml(suite.join(' '))}</p>`
      : `<p>${escHtml([tete, ...suite].join(' '))}</p>`));
  return `<summary>Les conditions acceptées${escHtml(quand)}</summary><div class="contribution-texte">${
    points.join('')}</div>`;
}

/* Lire l'état chez l'éditeur, puis le dessiner. `suite` : ce qui vient de se
   passer — `dit` (et `etat`), ou `verifie` (la personne revient de la page
   de paiement, et `attendu` est le montant qu'elle y a validé) — ; le titre
   prend alors le focus. */
async function rendreContribution(racine, hote, suite) {
  const el = racine && racine.querySelector('[data-contribution]');
  if (!el) return;
  const s = suite || {};
  RENDU_CONTRIBUTION += 1;
  const n = String(RENDU_CONTRIBUTION);
  el.setAttribute('data-rendu-contribution', n);
  // Un rendu plus récent a pris la main : rien ne s'écrit.
  const vivant = () => el.getAttribute('data-rendu-contribution') === n;
  const res = await jfetchSur('/api/licence/contribution', { method: 'GET' });
  if (!vivant()) return;
  if (res.status === 401) { location.reload(); return; }
  if (!res.ok) {
    el.innerHTML = `${titreContributionHtml('Votre contribution')}
      <p class="vue-alerte" role="alert">${escHtml(phraseCapitale(erreurDe(res)))}</p>
      <div class="vue-actions">${boutonContribution('reessayer', 'Réessayer', true)}</div>`;
    hote.dire(s.dit || '');
    const b = el.querySelector('[data-contribution-reessayer]');
    b.onclick = () => { b.disabled = true; rendreContribution(racine, hote, { dit: '' }); };
    if (suite) focaliser(b);
    return;
  }
  const c = res.data || {};
  if (cleEnRetard(hote.v, c)) {
    const a = prelevementDe(c);
    const appris = [c.a_la_contribution, c.fin, c.demande, a && a.statut].join('|');
    if (!CLES_REDEMANDEES.has(appris)) {
      CLES_REDEMANDEES.add(appris);
      const r = await jfetchSur('/api/licence/actualiser', { method: 'POST', body: '{}' });
      if (!vivant()) return;
      if (r.status === 401) { location.reload(); return; }
      const v = r.ok ? verdictDe(r.data) : null;
      if (v && !cleEnRetard(v, c)) { hote.apres(ditDe(c, s), v); return; }
    }
  }
  dessinerContribution(racine, c, hote, suite);
  const dit = ditDe(c, s);
  if (dit || suite) hote.dire(dit, s.verifie ? issueDuPaiement(c, s.attendu).etat : s.etat);
}

/* Au retour de la page de paiement, ce que l'éditeur en sait → `{texte,
   etat}`. Un prélèvement qui court n'est pas celui qu'on vient de valider
   quand son montant n'est pas `attendu` : une hausse que le prélèvement du
   mois a devancée ne vaut plus. */
function issueDuPaiement(c, attendu) {
  const a = prelevementDe(c);
  const e = etatContribution(c);
  if (e === 'en_attente' || (e === 'actif' && a.a_confirmer)) {
    return { texte: 'Votre paiement n’est pas encore confirmé. Attendez un instant, puis vérifiez de nouveau.',
      etat: 'encours' };
  }
  if (e === 'actif' && (!attendu || !a.montant || a.montant === attendu)) {
    return { texte: 'C’est confirmé. Merci.', etat: true };
  }
  return { texte: e === 'actif' ? `Ce changement n’a pas été confirmé. Vous versez toujours ${parMois(a.montant)}.`
    : 'Ce paiement n’a pas été confirmé.', etat: false };
}

// Ce que la page dit après sa lecture : l'issue d'un paiement, ou ce que la suite apporte.
const ditDe = (c, s) => (s.verifie ? issueDuPaiement(c, s.attendu).texte : s.dit || '');

function dessinerContribution(racine, c, hote, suite) {
  const el = racine.querySelector('[data-contribution]');
  const rendu = el.getAttribute('data-rendu-contribution');
  const vivant = () => el.getAttribute('data-rendu-contribution') === rendu;
  const conditions = racine.querySelector('[data-contribution-conditions]');
  if (conditions) {
    conditions.hidden = !(c.conditions && c.conditions.texte);
    conditions.innerHTML = conditions.hidden ? '' : conditionsHtml(c.conditions);
  }
  let enCours = false;
  let saisie = '';          // ce que la personne a écrit : « Modifier le montant » le lui rend
  let centimes = null;      // le montant qu'elle relit, et lui seul part

  const occupe = (oui) => {
    enCours = !!oui;
    el.querySelectorAll('button').forEach((b) => { b.disabled = !!oui; });
  };
  const sur = (quoi, action) => {
    const b = el.querySelector(`[data-contribution-${quoi}]`);
    if (b) b.onclick = () => { if (!enCours) action(); };
  };
  const montrer = (html, focus) => {
    el.innerHTML = html;
    brancher();
    if (focus) { hote.dire(''); focaliser(el.querySelector(focus)); }
  };
  const etat = (focus) => montrer(etatContributionHtml(c, hote.arretee), focus);
  const relire = (dit, e) => rendreContribution(racine, hote, { dit, etat: e });
  const confirmer = (montant) => { centimes = montant; montrer(confirmerHtml(c, montant, hote.arretee), 'h2'); };
  // Le champ : celui de la question, ou celui de qui vient modifier son choix.
  const ecrire = () => {
    centimes = null;
    if (etatContribution(c) === 'a_choisir') etat('h2');
    else montrer(`${titreContributionHtml('Modifier ma contribution')}${saisieHtml(c, true)}`, 'h2');
    const champ = el.querySelector('[name="montant"]');
    if (champ) { champ.value = saisie; focaliser(champ); }
  };

  const envoyer = async () => {
    const montant = centimes;
    occupe(true);
    hote.dire('Un instant…', 'encours');
    const r = await jfetchSur('/api/licence/contribution', { method: 'POST', body: JSON.stringify({ montant }) });
    if (!vivant()) return;
    if (r.status === 401) { location.reload(); return; }
    const data = r.data || {};
    if (!r.ok) {
      const pourquoi = phraseCapitale(erreurDe(r));
      // Refusé avant d'avoir rien changé : la personne corrige, ou attend. Sinon l'état se relit d'abord.
      if (r.status === 422 || r.status === 429 || r.status === 403) { occupe(false); hote.dire(pourquoi); return; }
      relire(pourquoi);
      return;
    }
    // La forme d'une page de paiement et elle seule : le serveur l'a déjà vérifiée, le front ne l'ouvre pas autrement.
    if (data.statut === 'a_payer' && typeof data.url === 'string' && PAGE_DE_PAIEMENT.test(data.url)) {
      try {
        // Sans `Referer` : l'adresse du cockpit — le domaine du client — ne part pas avec la page.
        window.open(data.url, '_blank', 'noopener,noreferrer');
      } catch (_e) { /* un navigateur qui bloque l'onglet : le bouton reste */ }
      occupe(false);
      montrer(paiementHtml(montant, data.url, data.premier_prelevement), 'h2');
    } else if (data.statut === 'modifiee') {
      relire(`C’est enregistré : ${parMois(montant)}, au prochain prélèvement.`, true);
    } else if (data.statut === 'reglee') {
      // Le plafond du jour des vérifications plein : la clé n'a pas été redemandée, le serveur dit quand elle viendra.
      const differee = data.actualisation === null && data.detail ? ` ${phraseCapitale(data.detail)}` : '';
      hote.apres(`C’est enregistré : rien n’est prélevé pour cette période.${differee}`, verdictDe(data));
    } else {
      relire('La réponse du service est illisible. Aucune page n’a été ouverte.');
    }
  };

  function brancher() {
    sur('changer', ecrire);
    sur('zero', () => confirmer(0));
    sur('confirmer', envoyer);
    sur('revenir', () => (centimes ? ecrire() : etat('h2')));
    sur('reprendre', () => { centimes = montantAttendu(c); envoyer(); });
    sur('verifier', () => {
      occupe(true);
      rendreContribution(racine, hote, { verifie: true, attendu: centimes || montantAttendu(c) });
    });
    const form = el.querySelector('[data-contribution-form]');
    if (form) {
      form.onsubmit = (ev) => {
        if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
        if (enCours) return;
        saisie = texteDuChamp(form, 'montant');
        const lu = montantSaisi(saisie, c);
        if (lu.erreur) { hote.dire(lu.erreur); focaliser(form.querySelector('[name="montant"]')); return; }
        confirmer(lu.centimes);
      };
    }
  }

  const tenu = suite || focusDans(el);
  etat();
  if (tenu) focaliser(el.querySelector('h2'));
}

// Le focus est-il dans `el` ? Son contenu va être remplacé : il reviendra à son titre.
function focusDans(el) {
  let n = document.activeElement;
  while (n && n !== el) n = n.parentNode;
  return n === el;
}

/* ═══════════════════════════════════════════════════════════════════════
   LES INVITATIONS — Administration › Invitations

   Chaque instance dispose de liens pour inviter d'autres dirigeants à
   installer Naolytics. Le control plane les tient, le
   cockpit les relaie (/api/invitations, au superadmin) : les liens
   disponibles, le formulaire « Inviter un dirigeant » — le nom de
   l'entreprise, et « Votre nom », pré-rempli du prénom et du nom du compte
   (`expediteur_propose`), corrigeable, exigé : l'invitation dit qui
   l'envoie, et le formulaire le dit au dirigeant avant qu'il n'émette —
   son nom, et celui de son entreprise tel que l'invitation le citera
   (`entreprise`), ou qu'elle ne la nommera pas (`entreprise` nul : son nom
   ne passe pas la règle) ; aucune coordonnée —, puis chaque invitation
   et son état daté au jour — envoyée, ouverte, installation en cours,
   installée, installation interrompue, expirée, annulée —, « Annuler » sur
   celles qui attendent, et UN nombre : les entreprises installées à la
   suite des siennes, toutes branches confondues — jamais un nom au-delà du
   premier rang, ni un compte par invité, ni classement, ni comparaison. Le
   nom d'une invitation annulée, ou expirée depuis longtemps, est purgé par
   Naolytics : « — ». Les deux noms saisis passent un jeu de signes fermé (le
   serveur juge) : ils paraissent dans la page que lit l'agent de
   l'entreprise invitée. Le nom de l'expéditeur que le dirigeant a corrigé
   survit au redessin de la page (`EXPEDITEUR_SAISI`).

   Le lien émis se montre UNE fois (rendreSecret : masqué, copié ou
   affiché à la demande), avec la phrase à coller dans Claude ; il vit
   dans `.invitations-lien`, hors de la liste qui se redessine, et
   disparaît avec la page. Le dirigeant l'envoie lui-même. Une réponse
   tardive n'écrit rien (`data-rendu`).
   ═══════════════════════════════════════════════════════════════════════ */
let RENDU_INVITATIONS = 0;
// Le nom de l'expéditeur tel que le dirigeant l'a écrit : il prime sur celui
// du compte au redessin qui suit un geste (un refus ne le fait pas retaper).
let EXPEDITEUR_SAISI = null;

const ETATS_INVITATION = {
  envoyee: ['envoyée', 'emise_le'], ouverte: ['ouverte', 'ouverte_le'],
  en_cours: ['installation en cours depuis le', 'acceptee_le'], installee: ['installée', 'installee_le'],
  interrompue: ['installation interrompue, commencée le', 'acceptee_le'],
  expiree: ['expirée', 'expire_le'], annulee: ['annulée', 'annulee_le'],
};

function jourInvitation(iso) {
  return typeof iso === 'string' && iso ? jourLicence(iso.slice(0, 10)) : '—';
}

// L'état d'une invitation, en une ligne : « ouverte le 2 oct. 2026 · expire le 15 oct. 2026 ».
function etatInvitation(i) {
  const e = ETATS_INVITATION[i.etat];
  if (!e) return 'état inconnu';
  const [mot, champ] = e;
  const jour = jourInvitation(i[champ]);
  const texte = i.etat === 'en_cours' || i.etat === 'interrompue' ? `${mot} ${jour}` : `${mot} le ${jour}`;
  return (i.etat === 'envoyee' || i.etat === 'ouverte') && i.expire_le
    ? `${texte} · expire le ${jourInvitation(i.expire_le)}` : texte;
}

function nombreEntreprises(n) {
  return `${n} entreprise${n > 1 ? 's' : ''}`;
}

function invitationsHtml(d) {
  const dispo = typeof d.disponibles === 'number' ? d.disponibles : 0;
  const liberes = typeof d.liberes_par_installation === 'number' ? d.liberes_par_installation : 1;
  const rend = liberes > 1 ? `son lien, et ${liberes - 1} de plus` : 'son lien';
  const lignes = Array.isArray(d.invitations) ? d.invitations : [];
  // Le nom sous lequel l'invitation citera l'entreprise du dirigeant ; vide, elle ne la nommera pas.
  const entreprise = typeof d.entreprise === 'string' ? d.entreprise.trim() : '';
  const liste = lignes.length ? `<ul class="invitations-liste">${lignes.map((i) => {
    const attend = i.etat === 'envoyee' || i.etat === 'ouverte';
    return `<li class="invitation invitation-${escHtml(String(i.etat || 'inconnu'))}">
        <span class="invitation-nom">${escHtml(i.nom || '—')}</span>
        <span class="invitation-etat">${escHtml(etatInvitation(i))}</span>
        ${attend ? `<button type="button" class="vue-btn petit second invitation-annuler" data-invitation-annuler="${
    escHtml(i.ref)}">Annuler</button>` : ''}</li>`;
  }).join('')}</ul>` : '<p class="vue-doux invitations-vide">Aucune invitation pour l’instant.</p>';
  // La chaîne : un seul nombre, toutes branches confondues — jamais un compte par invité.
  const chaine = typeof d.chaine === 'number' && d.chaine > 0
    ? `<p class="invitations-total">${escHtml(nombreEntreprises(d.chaine))} installée${
      d.chaine > 1 ? 's' : ''} à la suite des vôtres.</p>` : '';
  return `${sectionLicence('inviter', 'Inviter un dirigeant', `<p class="invitations-dispo"><b>${
    dispo ? `${escHtml(String(dispo))} lien${dispo > 1 ? 's' : ''} disponible${dispo > 1 ? 's' : ''}`
      : 'Aucun lien disponible pour l’instant'}</b></p>
      <p class="vue-doux">Un lien sert une fois, pour une entreprise, pendant quatorze jours. Vous l’envoyez vous-même.
        S’il expire ou si vous l’annulez, vous le récupérez. Quand une entreprise invitée installe Naolytics, vous
        récupérez ${rend}.</p>
      <form class="dv-form invitations-form" data-invitations-form autocomplete="off">
        <label>Nom de l’entreprise invitée<input name="nom" maxlength="80" autocomplete="off"
          spellcheck="false"></label>
        <p class="vue-doux invitations-nom-aide">Des lettres, des chiffres, des espaces et . , &amp; ' ’ ( ) + - :
          80 caractères au plus.</p>
        <label>Votre nom<input name="expediteur" maxlength="60" required autocomplete="name"
          spellcheck="false" value="${escHtml(String(EXPEDITEUR_SAISI !== null ? EXPEDITEUR_SAISI
    : (typeof d.expediteur_propose === 'string' ? d.expediteur_propose : '')))}"></label>
        <p class="vue-doux invitations-expediteur-aide">${entreprise ? `Votre nom et celui de votre entreprise, « ${
    escHtml(entreprise)} », apparaîtront sur l’invitation.`
    : 'Votre nom apparaîtra sur l’invitation, sans celui de votre entreprise.'}</p>
        <div class="dv-form-pied"><button type="submit" class="vue-btn petit"${dispo ? ''
    : ' disabled'}>Créer le lien</button>
          <span class="form-msg licence-msg" data-msg="inviter"></span></div></form>`)}
    ${sectionLicence('liste', 'Vos invitations', `${chaine}${liste}
      <p class="form-msg licence-msg" data-msg="liste"></p>`)}`;
}

async function rendreAdminInvitations(body, page) {
  if (!body) return;
  RENDU_INVITATIONS += 1;
  const n = RENDU_INVITATIONS;
  let racine = body.querySelector('.invitations-admin');
  if (racine) racine.setAttribute('data-rendu', String(n));
  else {
    body.innerHTML = `<div class="invitations-admin" data-rendu="${n}">
        <p class="licence-annonce" data-invitations-annonce role="status" aria-live="polite"></p>
        <div class="invitations-lien" hidden></div>
        <div class="invitations-contenu"><p class="loading">Chargement des invitations…</p></div></div>`;
    racine = body.querySelector('.invitations-admin');
  }
  const res = await jfetchSur('/api/invitations', { method: 'GET' });
  if (!body.querySelector(`.invitations-admin[data-rendu="${n}"]`)) return;
  if (res.status === 401) { location.reload(); return; }
  const contenu = racine.querySelector('.invitations-contenu');
  if (!res.ok) {
    contenu.innerHTML = `<p class="vue-alerte" role="alert">${escHtml(phraseCapitale(erreurDe(res)))}</p>${
      res.status === 403 || res.status === 402 ? '' : '<div class="vue-actions"><button type="button" '
        + 'class="vue-btn petit second" data-invitations-reessayer>Réessayer</button></div>'}`;
    const b = contenu.querySelector('[data-invitations-reessayer]');
    if (b) b.onclick = () => rendreAdminInvitations(body, page);
    return;
  }
  contenu.innerHTML = invitationsHtml(res.data || {});
  brancherInvitations(body, page, String(n));
}

// Le message d'un geste, sous lui, et dans la zone d'annonce qui survit au rendu.
function direInvitations(body, section, texte, ok) {
  const msg = body.querySelector(`.invitations-contenu [data-msg="${section}"]`);
  if (msg) direMessage(msg, texte, ok);
  const annonce = body.querySelector('[data-invitations-annonce]');
  if (annonce) annonce.textContent = texte || '';
}

// Le lien émis : montré une fois, avec la phrase à coller — hors de la liste, qui se redessine.
function montrerLienInvitation(body, d) {
  const zone = body.querySelector('.invitations-lien');
  if (!zone) return;
  zone.hidden = false;
  zone.innerHTML = `<section class="vue-carte licence-carte invitations-emise" aria-labelledby="invitations-t-emise">
      <div class="vue-carte-tete"><h2 id="invitations-t-emise" tabindex="-1">Le lien pour ${
  escHtml(d.nom || '—')}</h2></div>
      <div class="secret-bloc" data-secret="lien"></div><div class="secret-bloc" data-secret="phrase"></div></section>`;
  const jusquau = d.expire_le ? `, jusqu’au ${jourInvitation(d.expire_le)}` : '';
  rendreSecret(zone.querySelector('[data-secret="lien"]'), {
    titre: 'Le lien d’invitation', valeur: d.url || '',
    conseil: `Envoyez-le vous-même au dirigeant invité. Il sert une fois, sur un seul ordinateur${jusquau}. `
      + 'Copiez-le maintenant : il ne s’affichera plus. Si vous le perdez, annulez-le et créez-en un autre.' });
  rendreSecret(zone.querySelector('[data-secret="phrase"]'), {
    titre: 'La phrase à coller dans Claude', valeur: d.commande_app || '',
    conseil: 'Le dirigeant invité, ou son référent, la colle dans l’app Claude ouverte dans un dossier vide : '
      + 'Claude fait l’installation avec lui.' });
}

function brancherInvitations(body, page, rendu) {
  const contenu = body.querySelector('.invitations-contenu');
  const vivant = () => !!body.querySelector(`.invitations-admin[data-rendu="${rendu}"]`);
  let enCours = false;
  const occupe = (oui) => {
    enCours = !!oui;
    contenu.querySelectorAll('button').forEach((b) => { if (oui) b.disabled = true; });
    if (oui) contenu.setAttribute('aria-busy', 'true');
    else contenu.removeAttribute('aria-busy');
  };
  // Après un geste : la page se relit, et redit son message.
  const relire = async (section, texte, ok) => {
    await rendreAdminInvitations(body, page);
    direInvitations(body, section, texte, ok);
  };
  const form = contenu.querySelector('[data-invitations-form]');
  if (form) {
    form.onsubmit = async (ev) => {
      if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
      if (enCours) return;
      const nom = String(texteDuChamp(form, 'nom') || '').trim();
      const expediteur = String(texteDuChamp(form, 'expediteur') || '').trim();
      if (!nom) { direInvitations(body, 'inviter', 'Indiquez le nom de l’entreprise invitée.'); return; }
      if (!expediteur) {
        direInvitations(body, 'inviter', 'Indiquez votre nom : il apparaîtra sur l’invitation.');
        return;
      }
      EXPEDITEUR_SAISI = expediteur;
      occupe(true);
      direInvitations(body, 'inviter', 'Demande du lien à Naolytics…');
      const r = await jfetchSur('/api/invitations', { method: 'POST', body: JSON.stringify({ nom, expediteur }) });
      if (!vivant()) return;
      if (r.status === 401) { location.reload(); return; }
      if (!r.ok) {
        occupe(false);
        await relire('inviter', phraseCapitale(erreurDe(r)), false);
        return;
      }
      montrerLienInvitation(body, r.data || {});
      await relire('inviter', `Lien créé pour ${nom} : copiez-le ci-dessus, il ne s’affichera plus.`, true);
      const titre = body.querySelector('#invitations-t-emise');
      if (titre && typeof titre.focus === 'function') titre.focus();
    };
  }
  for (const b of contenu.querySelectorAll('[data-invitation-annuler]')) {
    b.onclick = async () => {
      if (enCours) return;
      const ref = b.getAttribute('data-invitation-annuler');
      occupe(true);
      const r = await jfetchSur(`/api/invitations/${encodeURIComponent(ref)}/annuler`, { method: 'POST', body: '{}' });
      if (!vivant()) return;
      if (r.status === 401) { location.reload(); return; }
      await relire('liste', r.ok ? 'Invitation annulée : son lien ne marche plus, et vous pouvez en créer un autre.'
        : phraseCapitale(erreurDe(r)), r.ok);
    };
  }
}

/* ═══ La carte des invitations — au premier tableau en ligne ════════════
   Quand le premier tableau devient officiel (`META.invitations.
   premier_tableau_le`, dit aux seuls superadmins), la valeur se voit : une
   carte, en tête de la page, propose au dirigeant d'inviter — une fois, jusqu'à
   « Voir les invitations » ou « Plus tard », retenus dans ce navigateur. Le
   relevé mensuel la reprend ensuite, chaque mois. Elle ne demande rien au
   serveur. */
const CARTE_INVITATIONS = 'doctrine.carte-invitations';

function carteInvitationsVue() {
  try { return localStorage.getItem(CARTE_INVITATIONS) === 'vue'; } catch (_e) { return false; }
}

function marquerCarteInvitations() {
  try { localStorage.setItem(CARTE_INVITATIONS, 'vue'); } catch (_e) { /* la carte reviendra : rien de grave */ }
}

function majCarteInvitations() {
  const C = (META && META.compte) || null;
  const quand = META && META.invitations && META.invitations.premier_tableau_le;
  const aDire = !!(C && C.superadmin === true) && typeof quand === 'string' && !!quand
    && typeof rendreAdminInvitations === 'function' && !carteInvitationsVue();
  let el = $('#carte-invitations');
  if (!aDire) { if (el) el.remove(); return; }
  if (!el) {
    el = document.createElement('div');
    el.id = 'carte-invitations';
    el.className = 'carte-invitations';
    const apres = $('#voyant-cache') || $('#bandeau-licence') || $('#tabs');
    if (!apres) return;
    apres.insertAdjacentElement('afterend', el);
  }
  el.innerHTML = `<p class="ci-texte"><b>Votre premier tableau est en ligne.</b> Vous pouvez inviter des
      dirigeants de votre entourage à installer Naolytics.</p>
    <button type="button" class="ci-voir">Voir les invitations</button>
    <button type="button" class="ci-plus-tard">Plus tard</button>`;
  el.querySelector('.ci-voir').onclick = () => {
    marquerCarteInvitations();
    el.remove();
    ouvrirAdministration('invitations');
  };
  el.querySelector('.ci-plus-tard').onclick = () => {
    marquerCarteInvitations();
    el.remove();
  };
}

/* ═══ LA DOCTRINE VIVANTE — les fenêtres ════════════════════════════════
   Écrire une version, lire l'historique d'une ancre : deux fenêtres du
   dialogue d'information, qui parlent au serveur par jfetch — comme celles
   des comptes, ci-dessus. La page « Règles et cap » qui les ouvre, et les
   pièces qu'elles partagent avec elle (lireVivante, natureVue, piedEntree,
   rendreMarkdown…), vivent dans cards.js : elles ne s'appellent qu'au clic,
   jamais au chargement. Elles vivent ici, à côté de jfetch et du dialogue
   qu'elles emploient : cards.js se joue aussi SEUL, sans core.js
   (tests/test_rapports_ui.py, son source passé par l'entrée standard de
   node). */

/* ── Écrire une règle, avec tous ses réglages ───────────────────────────
   Une seule fenêtre, pour une première version comme pour la suivante. Le
   serveur juge tout — compte, nature, mandat, mesure, sources, secret — et
   ses refus s'affichent tels quels, en français ; la page ne fait que ne
   pas offrir ce qu'elle sait refusé (« décidé » à qui ne décide d'aucun
   domaine, un « décidé » gardé pour soi). L'auteur est le compte connecté, jamais un champ.

   Deux boutons, et c'est la personne qui choisit (`partage`) : « Proposer à
   tous » — la règle attend la décision de qui décide de son périmètre, en
   vigueur aussitôt si c'est elle — ou « Garder pour moi » — elle ne sert
   qu'à son Claude. Rien ne devient commun sans ce geste. Une demande se
   reprend dans la même fenêtre (`reprise`) : ses champs reviennent, et la
   nouvelle la remplace (`suite_de`).

   La confrontation : une ancre qui a déjà des versions courantes — que le
   profil du compte lit ; les autres n'existent pas pour lui — répond 409,
   avec elles. La fenêtre les montre et demande ce que fait la nouvelle
   des versions cochées — les remplacer, les compléter, les contredire —,
   puis renvoie. Rien ne s'écrase sans ce choix. */
const RELATIONS_VUE = [
  ['remplace', 'Remplacer', 'les versions cochées ne sont plus en vigueur ; l’historique les garde'],
  ['complete', 'Compléter', 'la vôtre s’ajoute ; les versions cochées restent en vigueur'],
  ['contredit', 'Contredire', 'les versions cochées restent en vigueur ; elles et la vôtre sont marquées « En '
    + 'conflit » jusqu’à ce qu’un responsable en garde une'],
];

// L'ancre comme le serveur la range : sans blancs autour, en minuscules.
function normaliserAncre(a) { return vueTexte(a).trim().toLowerCase(); }

/* L'ancre proposée depuis le titre — « regle/le-chiffre-d-affaires-net » :
   le genre en tête, 120 caractères au plus. Modifiable : c'est elle qui
   relie les versions successives d'une même entrée. */
function ancreProposee(genre, titre) {
  const slug = sansAccentVue(titre).replace(/œ/g, 'oe').replace(/æ/g, 'ae')
    .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
  if (!slug) return '';
  const prefixe = sansAccentVue(genre).replace(/[^a-z0-9_-]+/g, '');
  return (prefixe ? `${prefixe}/${slug}` : slug).slice(0, 120).replace(/[-/]+$/, '');
}

// Les natures offertes, dans l'ordre de précédence : « décidé » à qui décide d'un domaine seulement.
function naturesOffertes(W) {
  const permises = W.natures.map((n) => n.cle);
  return ORDRE_NATURES_VUE.filter((k) => permises.includes(k) && (k !== 'decide' || W.mandats.length > 0));
}

/* Les versions courantes d'une ancre (le 409), cochées par défaut, et le
   choix de ce que la nouvelle en fait. `duCadre` : une section du cadre se
   modifie en entier — elle remplace, et rien d'autre ne s'offre (le serveur
   refuse qu'elle complète ou contredise). `modifiee` : le numéro de la règle
   que l'on modifie — elle seule est cochée, et « Remplacer » choisi. */
function htmlConfrontation(existant, duCadre, modifiee) {
  const relations = RELATIONS_VUE.filter(([cle]) => !duCadre || cle === 'remplace');
  const liste = trierEntrees(vueTableau(existant)
    .filter((e) => e && typeof e === 'object' && !Array.isArray(e)).map(lireEntree));
  const versions = liste.length ? `<ul class="dv-existant">${liste.map((e) => `<li>
        <label class="dv-choix">${e.id !== null ? `<input type="checkbox" name="remplace" value="${e.id}"${
    modifiee && e.id !== modifiee ? '' : ' checked'}>` : ''}
          <span class="dv-entree-tete">${natureVue(e.nature)}<b class="dv-entree-titre">${escHtml(e.titre || 'Sans titre')}</b>${e.conflit
    ? badgeVue('confirmer', 'En conflit') : ''}</span></label>
        ${htmlTexteRegle(e.texte)}
        <p class="dv-entree-pied">${piedEntree(e, null, false).map((m) => `<span>${m}</span>`).join('')}</p>
      </li>`).join('')}</ul>` : '';
  return `<div class="dv-confronte">
      <p class="vue-alerte">${modifiee ? 'Vous modifiez une règle en vigueur' : `Cette ancre a déjà ${liste.length
    ? plurielVue(liste.length, 'version en vigueur', 'versions en vigueur') : 'des versions en vigueur'}`}. Cochez celles
        que la vôtre concerne, et dites ce qu’elle en fait. Rien n’est effacé.</p>
      ${versions}
      <fieldset class="dv-relation"><legend>Votre version…</legend>
        ${relations.map(([cle, mot, aide]) => `<label class="dv-choix"><input type="radio" name="relation" value="${cle}"${
    duCadre || (modifiee && cle === 'remplace') ? ' checked' : ''}>
          <span><b>${mot}</b> — ${aide}</span></label>`).join('')}
      </fieldset>
    </div>`;
}

// Un périmètre dans la liste du formulaire : son libellé, et ce qu'il faut en savoir.
function perimetreVue(g) {
  return `${g.libelle}${g.transversal ? ' (transversal)' : ''}${g.responsable ? '' : ' — sans responsable'}`;
}

/* La fenêtre d'écriture, pure. `V` : la doctrine vivante lue (`lireVivante`),
   ou sa charge brute — relue ici. `existant` : les versions courantes que
   le serveur a opposées (409). `reprise` : la demande que l'on reprend
   (`lireDemande`) — ses champs préremplis, son numéro en `suite_de`.
   Ouverte sur le CADRE, elle n'offre que lui, et ce qu'il admet : il se
   déclare ou se suppose (ni « décidé » ni « mesuré »), ne porte ni domaine
   ni périmètre — il décrit toute l'entreprise —, ni sources — chaque
   profil le lit. Ouverte ailleurs, elle n'offre pas le cadre. Une règle
   tient en 800 caractères, une section du cadre en 5 000 (`auPlusVue`) :
   le serveur refuse plus long — le champ, lui, ne coupe pas un texte collé.
   `modele` : une entrée (`lireEntree`) dont les champs préremplissent la
   fenêtre, sans `suite_de` — la règle EN VIGUEUR que l'on modifie, avec
   dans `existant` les versions de son ancre ; ou, sans numéro, un texte
   commencé dans le cerveau. */
function htmlFormVersion(genre, V, existant, reprise, modele) {
  const W = lireVivante(V);
  const D = reprise && typeof reprise === 'object' && !Array.isArray(reprise) && vueEntier(reprise.id) !== null
    ? reprise : null;
  // Ce qui préremplit : la demande reprise, sinon l'entrée modifiée.
  const P = D || (modele && typeof modele === 'object' && !Array.isArray(modele) ? modele : null);
  // Le texte que celui-ci corrige, s'il a un numéro : un texte commencé n'en a pas.
  const avant = P && vueEntier(P.id) !== null ? P : {};
  const voulu = motVue(P ? P.genre : genre);
  const duCadre = voulu === 'cadre' && W.genres.some((g) => g.cle === 'cadre');
  const genres = W.genres.filter((g) => (g.cle === 'cadre') === duCadre);
  const choisi = genres.some((g) => g.cle === voulu) ? voulu : (genres.length ? genres[0].cle : '');
  const natures = naturesOffertes(W).filter((k) => !duCadre || k === 'declare' || k === 'hypothese');
  let defaut = natures.includes('declare') ? 'declare' : (natures[0] || '');
  if (choisi === 'decision' && natures.includes('decide')) defaut = 'decide';
  const natureReprise = P ? sansAccentVue(P.nature) : '';
  if (natureReprise && natures.includes(natureReprise)) defaut = natureReprise;
  // Les valeurs d'une reprise : tout ce qui vient de la base est échappé, en attribut comme en texte.
  const val = (v) => (P && vueTexte(v).trim() ? ` value="${escHtml(vueTexte(v))}"` : '');
  const repris = (v) => (P ? escHtml(vueTexte(v)) : '');
  const domaineRepris = P ? motVue(P.domaine) : '';
  const M = vueObjet(P ? P.mesure : null);
  const option = (valeur, libelle, oui) =>
    `<option value="${escHtml(valeur)}"${oui ? ' selected' : ''}>${escHtml(libelle)}</option>`;
  const nature = (k) => {
    const dite = (W.natures.find((n) => n.cle === k) || {}).libelle || NATURES_VUE[k][0];
    const aide = NATURES_VUE[k][1];
    return `${dite.charAt(0).toUpperCase()}${dite.slice(1)} — ${aide.charAt(0).toLowerCase()}${aide.slice(1)}`;
  };
  const cache = (visible) => (visible ? '' : ' hidden');
  return `<form class="dv-form dv-form-version">
    ${D ? `<input type="hidden" name="suite_de" value="${escHtml(String(vueEntier(D.id)))}">
    <p class="vue-alerte">Vous modifiez la demande n° ${escHtml(String(vueEntier(D.id)))} : à l’envoi, ce texte la
      remplace.</p>${D.etat === 'a_reformuler' && vueTexte(D.motif).trim()
    ? `<div class="dv-reponse"><b>La question</b><p>${escHtml(vueTexte(D.motif))}</p></div>` : ''}` : ''}
    <div class="dv-deux">
      <label>Genre<select name="genre">${genres.map((g) => option(g.cle, g.libelle, g.cle === choisi)).join('')}</select></label>
      <label>Nature<select name="nature">${natures.map((k) => option(k, nature(k), k === defaut)).join('')}</select></label>
    </div>
    ${duCadre ? `<p class="dv-aide">Le cadre décrit toute l’entreprise, et tout le monde le lit. Pour parler de données
      réservées, écrivez une règle ou une décision, avec ses sources. Si vous le proposez à tous, un groupe
      transversal décide, ou un superadmin s’il n’y en a pas.</p>` : ''}
    ${duCadre ? '' : (W.mandats.length ? `<label class="dv-si-decide"${cache(defaut === 'decide')}>Domaine<select name="domaine">${
    W.mandats.map((d, i) => option(d, d, W.mandats.includes(domaineRepris) ? d === domaineRepris : i === 0)).join('')}</select>
      <span class="dv-aide">Écrivez « décidé » seulement sur un sujet que « Qui décide de quoi » confie à ce domaine. Le
        cockpit vérifie que vous décidez du domaine, pas du sujet.</span></label>`
    : '<p class="dv-aide">« Décidé » est réservé à qui décide d’un domaine. Sinon, écrivez '
      + '« déclaré » : une personne qui décide du domaine tranchera.</p>')}
    ${!duCadre && W.perimetres.length ? `<label class="dv-si-pas-decide"${cache(defaut !== 'decide')}>Domaine<select name="perimetre">${
    option('', 'Celui de mon groupe', !W.perimetres.some((g) => g.cle === domaineRepris))}${
    W.perimetres.map((g) => option(g.cle, perimetreVue(g), g.cle === domaineRepris)).join('')}</select>
      <span class="dv-aide">Si vous la proposez à tous, un responsable de ce domaine décide. Si vous n’en choisissez pas,
        c’est un responsable de votre groupe, ou d’un groupe transversal.</span></label>` : ''}
    <label>Titre<input type="text" name="titre" maxlength="190" required autocomplete="off"
      placeholder="L’essentiel en une phrase"${val(P && P.titre)}>${auPlusVue(90, avant.titre)}</label>
    <label>Ancre<input type="text" name="ancre" maxlength="120" required autocomplete="off" spellcheck="false"
      placeholder="${escHtml(choisi || 'regle')}/…"${val(P && P.ancre)}>
      <span class="dv-aide">Elle est proposée d’après le titre, et vous pouvez la changer : minuscules, chiffres et / _ . -
        Toutes les versions d’une même entrée ont la même ancre.</span></label>
    <label>Texte<textarea name="texte" rows="${duCadre ? 12 : 6}" maxlength="${duCadre ? 20000 : 8000}" required
      placeholder="${duCadre ? 'La section, comme vous la diriez à quelqu’un qui arrive dans l’entreprise.'
    : 'La règle, le mot ou le piège, comme vous l’expliqueriez à un collègue.'}">${
    repris(P && P.texte)}</textarea>${auPlusVue(duCadre ? 5000 : 800, avant.texte)}</label>
    ${duCadre ? '' : `<label>Sources<input type="text" name="sources" autocomplete="off" spellcheck="false"
      placeholder="schema.table, schema.autre_table"${val(P && vueTableau(P.sources).join(', '))}>
      <span class="dv-aide">Les tables dont parle ce texte, parmi celles que vous pouvez lire. Seules les personnes qui ont
        accès à ces tables le liront. Laissez vide pour que tout le monde le lise.</span></label>`}
    <div class="dv-deux">
      <label>Valide du<input type="date" name="valide_du"${val(P && P.valide_du)}></label>
      <label>Valide au<input type="date" name="valide_au"${val(P && P.valide_au)}></label>
    </div>
    ${duCadre ? '' : `<fieldset class="dv-si-mesure"${cache(defaut === 'mesure')}><legend>La mesure</legend>
      <label>Requête<textarea name="mesure_requete" rows="4" spellcheck="false"
        placeholder="SELECT … FROM schema.table …">${repris(M.requete)}</textarea></label>
      <label>Résultat<input type="text" name="mesure_resultat" maxlength="2000" autocomplete="off"${val(M.resultat)}></label>
      <label>Mesurée le<input type="date" name="mesure_le"${val(M.le)}></label>
      <span class="dv-aide">Une requête SELECT, avec le nom complet de chaque table (schema.table). Le cockpit la lance
        avec vos droits et garde son résultat, à côté du vôtre : 50 lignes au plus, des nombres et des dates
        seulement. Ceux qui ont accès à ces tables verront ces nombres : n’y mettez pas un nombre propre à une
        personne. Le cockpit la relance une fois par jour. Si le résultat change, ou si elle ne marche plus, la
        règle est marquée « mesure à revoir » : pour un chiffre qui bouge, fixez des dates. Ses tables s’ajoutent
        aux sources. Sans date, la mesure est celle du jour.</span>
    </fieldset>`}
    <div class="dv-confrontation">${existant
    ? htmlConfrontation(existant, duCadre, P && !D ? vueEntier(P.id) : null) : ''}</div>
    <div class="dv-form-pied"><button type="submit" class="vue-btn dv-envoyer" data-partage="commune">Proposer à tous</button>
      <button type="submit" class="vue-btn second dv-envoyer dv-envoyer-perso" data-partage="personnelle"${
  cache(defaut !== 'decide')}>Garder pour moi</button>
      <span class="form-msg" aria-live="polite"></span></div>
    <p class="dv-aide">« Proposer à tous » : un responsable de son domaine décide ; si c’est vous, elle entre en vigueur
      tout de suite. « Garder pour moi » : seule votre IA s’en sert. Personne d’autre ne la lit, et vous pourrez la
      proposer plus tard.</p>
  </form>`;
}

/* Un contrôle du formulaire par son nom. Par `elements` : ceux qui y sont
   ENCORE — l'accès nommé du formulaire lui-même se souvient des contrôles
   retirés (la confrontation vidée rendrait un bouton radio disparu, et sa
   valeur). Sans `elements` (un formulaire factice, des valeurs nues) : le
   nom lui-même. */
function champDe(form, nom) {
  if (!form || typeof form !== 'object') return undefined;
  const E = form.elements;
  const x = E && typeof E === 'object' ? E[nom] : form[nom];
  return x === null ? undefined : x;
}

/* Lire un champ : un élément de formulaire (sa `value`, celle de la case
   cochée d'un groupe), ou une valeur nue. */
function valeurChamp(form, nom) {
  const x = champDe(form, nom);
  if (x === undefined) return '';
  return vueTexte(typeof x === 'object' ? x.value : x);
}

// Les numéros cochés : une case seule, un groupe (RadioNodeList), ou une liste nue.
function idsCoches(form, nom) {
  const x = champDe(form, nom);
  if (x === undefined) return [];
  let liste = [x];
  if (typeof x === 'object' && typeof x.checked !== 'boolean' && typeof x.length === 'number') liste = Array.from(x);
  const ids = [];
  for (const c of liste) {
    const n = vueEntier(c && typeof c === 'object' ? (c.checked === false ? null : c.value) : c);
    if (n !== null && n > 0 && !ids.includes(n)) ids.push(n);
  }
  return ids;
}

/* Le corps du POST : les champs du contrat, rien d'autre — ni auteur, ni
   autorité (le serveur les pose).
   Les champs facultatifs vides ne partent pas. `partage` : le bouton
   choisi (« commune » ou « personnelle ») — sans lui, le serveur refuse.
   Le domaine : pour un « décidé », l'un de ceux dont le compte décide ;
   sinon le périmètre choisi ; `suite_de` : la demande que cette version reprend. */
function corpsVersion(form, partage) {
  const lire = (nom) => valeurChamp(form, nom).trim();
  const nature = sansAccentVue(lire('nature'));
  const corps = {
    ancre: normaliserAncre(lire('ancre')),
    genre: lire('genre'),
    nature,
    titre: lire('titre'),
    texte: lire('texte'),
    sources: lire('sources').split(/[\s,;]+/).filter(Boolean),
  };
  if (nature === 'decide') corps.domaine = lire('domaine');
  else if (lire('perimetre')) corps.domaine = lire('perimetre');
  if (nature === 'mesure') {
    corps.mesure = { requete: lire('mesure_requete'), resultat: lire('mesure_resultat') };
    if (lire('mesure_le')) corps.mesure.le = lire('mesure_le');
  }
  if (lire('valide_du')) corps.valide_du = lire('valide_du');
  if (lire('valide_au')) corps.valide_au = lire('valide_au');
  const relation = sansAccentVue(lire('relation'));
  if (relation) {
    corps.relation = relation;
    corps.remplace = idsCoches(form, 'remplace');
  }
  const suite = vueEntier(lire('suite_de'));
  if (suite !== null && suite > 0) corps.suite_de = suite;
  if (partage === 'commune' || partage === 'personnelle') corps.partage = partage;
  return corps;
}

// Le partage que dit le bouton pressé : « Garder pour moi », sinon « Proposer à tous ».
function partageDuBouton(bouton) {
  return bouton && typeof bouton.getAttribute === 'function' && bouton.getAttribute('data-partage') === 'personnelle'
    ? 'personnelle' : 'commune';
}

/* Ce qui manque avant d'envoyer — le reste, le serveur le juge et le dit.
   `confrontation` : le serveur a opposé des versions courantes à CETTE ancre. */
function manqueVersion(corps, confrontation) {
  const C = vueObjet(corps);
  const vide = (v) => !vueTexte(v).trim();
  if (vide(C.titre)) return 'Donnez un titre : l’essentiel en une ligne.';
  if (vide(C.ancre)) return 'Donnez une ancre : elle est proposée d’après le titre.';
  if (vide(C.texte)) return 'Écrivez le texte de l’entrée.';
  if (vide(C.nature)) return 'Choisissez sa nature.';
  if (C.nature === 'decide' && vide(C.domaine)) return 'Pour « décidé », choisissez un domaine dont vous décidez.';
  if (C.nature === 'mesure' && (vide(vueObjet(C.mesure).requete) || vide(vueObjet(C.mesure).resultat))) {
    return 'Pour « mesuré », donnez la mesure : la requête et son résultat.';
  }
  if (confrontation && vide(C.relation)) {
    return 'Cette ancre a déjà des versions en vigueur : choisissez de les remplacer, de les compléter ou de '
      + 'les contredire.';
  }
  if (C.relation === 'remplace' && !vueTableau(C.remplace).length) return 'Cochez la ou les versions que la vôtre remplace.';
  // Contredire vise : seules les versions cochées passent « En conflit », avec la vôtre.
  if (C.relation === 'contredit' && !vueTableau(C.remplace).length) return 'Cochez la ou les versions que la vôtre contredit.';
  return '';
}

/* Ce que le circuit répond d'une demande rangée ou d'un geste : son état
   (`personnelle`, `proposee`, `validee`…), son numéro, la version écrite
   quand elle entre en vigueur, qui en décide, les périmètres qu'elle
   touche quand il y en a plusieurs (`touche`), les règles en vigueur
   qu'elle redit peut-être (`doublons`), et l'avertissement. */
function resultatCircuit(D) {
  return { ok: true, etat: motVue(D.etat), demande: vueEntier(D.demande), version: vueEntier(D.version),
    par: motVue(D.par), groupe: motVue(D.groupe), touche: vueTableau(D.touche),
    doublons: lireDoublons(D.doublons), avertissement: motVue(D.avertissement) };
}

/* L'envoi, pur : { ok, etat, demande, version, par, groupe, touche, doublons, avertissement }
   | { ok: false, conflit: true, existant, message } | { ok: false, message }. */
async function envoyerVersion(corps) {
  let r;
  try {
    r = await jfetch('/api/doctrine/versions', { method: 'POST', body: JSON.stringify(corps) });
  } catch (_e) {
    return { ok: false, message: TEXTE_MUET };
  }
  const D = vueObjet(r.data);
  if (r.ok) return resultatCircuit(D);
  if (r.status === 401) { location.reload(); return { ok: false, message: 'connexion requise' }; }
  // 409 avec les versions courantes : la confrontation. Sans elles : une demande qui a changé d'état.
  if (r.status === 409 && Array.isArray(D.existant)) {
    return { ok: false, conflit: true, existant: vueTableau(D.existant),
      message: 'Choisissez ci-dessus ce que fait votre version, puis envoyez à nouveau.' };
  }
  if (r.status === 501) {
    return { ok: false, message: 'Ce cockpit ne peut pas enregistrer de règle : il lui manque une mise à jour. '
      + 'Dites-le à la personne qui maintient l’installation.' };
  }
  return { ok: false, message: vueTexte(erreurDe(r, TEXTE_MUET)) };
}

// Qui décide d'une demande, tel qu'il se dit après « par » : juste pour un responsable comme pour plusieurs.
function quiDecideVue(r) {
  const R = vueObjet(r);
  const par = motVue(R.par);
  if (par === 'responsable') return `un responsable du domaine${motVue(R.groupe) ? ` « ${motVue(R.groupe)} »` : ''}`;
  if (par === 'transversal') return 'un responsable d’un groupe transversal';
  if (par === 'superadmin') return 'un superadmin';
  return 'un responsable de son domaine';
}

// Les périmètres qu'une règle touche, quand il y en a plusieurs : aucun de leurs responsables n'en décide seul.
function toucheVue(r) {
  const touche = vueTableau(vueObjet(r).touche);
  if (!touche.length) return '';
  const noms = touche.map(motVue).filter(Boolean).map((g) => `« ${g} »`);
  if (touche.some((g) => g === null)) noms.push('une règle sans domaine');
  return ` Elle touche plus d’un domaine (${noms.join(', ')}) : aucun de leurs responsables n’en décide seul.`;
}

/* Ce que le serveur a constaté en rangeant la règle : elle redit peut-être
   une règle en vigueur sur une autre ancre. Un constat sous la confirmation,
   jamais un refus ; les titres viennent de la base : échappés. */
function htmlDejaDit(r) {
  const ds = lireDoublons(vueObjet(r).doublons);
  return ds.length ? `<p class="vue-doux">Peut-être déjà écrit ailleurs : ${escHtml(doublonsVue(ds))}. Si c’est `
    + 'la même règle, complétez-la ou remplacez-la.</p>' : '';
}

/* La confirmation, selon ce que la règle est devenue : en vigueur (son
   auteur décide de ce périmètre), gardée pour soi, retirée, ou proposée —
   elle se suit alors dans « Demandes ». Tout est échappé : le nom d'un groupe
   vient de la base. */
function htmlVersionEcrite(r) {
  const R = vueObjet(r);
  const etat = motVue(R.etat);
  const demande = vueEntier(R.demande);
  const version = vueEntier(R.version);
  const avertissement = motVue(R.avertissement);
  const numero = demande !== null ? ` — demande n° ${demande}` : '';
  let titre = `Proposée${numero}`;
  let texte = `Elle sera décidée par ${quiDecideVue(R)}.${toucheVue(R)} D’ici là, elle ne sert qu’à vous. La réponse sera `
    + 'dans « Demandes ».';
  if (etat === 'validee') {
    titre = `En vigueur${version !== null ? ` — n° ${version}` : ''}`;
    texte = 'Vous décidez de ce domaine : la règle s’applique tout de suite, signée et datée. '
      + 'L’historique garde chaque version.';
  } else if (etat === 'personnelle') {
    titre = `Gardée pour vous${numero}`;
    texte = 'Seule votre IA s’en sert : personne d’autre ne la lit, et elle n’engage pas l’entreprise. Vous '
      + 'pourrez la proposer à tous depuis « Vos règles ».';
  } else if (etat === 'retiree') {
    titre = 'Retirée';
    texte = 'Votre IA ne s’en sert plus.';
  }
  return `<div class="vue-envoyee" role="status">${iconeVue('coche')}<div><b>${escHtml(titre)}</b>
    <p>${escHtml(texte)} La page se met à jour derrière cette fenêtre.</p></div></div>
    ${htmlDejaDit(R)}${avertissement ? `<p class="vue-alerte">${escHtml(majuscule(avertissement))}.</p>` : ''}
    <div class="dv-form-pied">${etat === 'proposee' && demande !== null && demandesServies()
    ? `<button type="button" class="vue-btn second" data-demande="${demande}">Voir ma demande</button>` : ''}<button type="button"
      class="vue-btn second" data-fermer>Fermer</button></div>`;
}

/* La fenêtre dit ce que la règle est devenue ; derrière, la page se relit sur
   place (showTab fermerait la fenêtre) : « Règles et cap », ou, dans
   « Demandes », celle qui vient de naître. */
function direVersionEcrite(body, r) {
  body.innerHTML = htmlVersionEcrite(r);
  const fermer = body.querySelector('[data-fermer]');
  if (fermer) fermer.onclick = fermerDialogue;
  const voir = body.querySelector('[data-demande]');
  if (voir) voir.onclick = () => { fermerDialogue(); ouvrirDemande(voir.getAttribute('data-demande')); };
  // Avant la page derrière, qui le prendrait en se relisant.
  rendreLeFocus(voir || fermer);
  rafraichirDoctrine();
  suivreLaDemande(r.demande);
}

/* Les gestes de la fenêtre : l'ancre suit le titre et le genre tant qu'on
   ne l'a pas écrite soi-même — ni confrontée : après un 409, elle reste
   celle dont on a vu les versions ; la nature montre le domaine (décidé)
   ou la mesure (mesuré) ; une ancre changée à la main oublie la
   confrontation d'une autre. */
function brancherFormVersion(form) {
  const champ = (nom) => { const x = champDe(form, nom); return x && typeof x === 'object' ? x : null; };
  const titre = champ('titre');
  const ancre = champ('ancre');
  const genre = champ('genre');
  const nature = champ('nature');
  // Une ancre déjà là (une demande reprise) est celle qu'on a écrite : le titre ne la refait pas.
  let touchee = !!(ancre && vueTexte(ancre.value).trim());
  const confrontee = () => (form.dataset && form.dataset.confrontation) || '';
  const oublier = () => {
    if (!confrontee() || !ancre || normaliserAncre(ancre.value) === confrontee()) return;
    const zone = form.querySelector('.dv-confrontation');
    if (zone) zone.innerHTML = '';
    delete form.dataset.confrontation;
  };
  const proposer = () => {
    if (touchee || confrontee() || !ancre || !titre) return;
    ancre.value = ancreProposee(genre ? genre.value : '', titre.value);
  };
  if (titre) titre.oninput = proposer;
  if (genre) genre.onchange = proposer;
  if (ancre) ancre.oninput = () => { touchee = vueTexte(ancre.value).trim() !== ''; oublier(); };
  const montrer = () => {
    const n = nature ? nature.value : '';
    const mesure = form.querySelector('.dv-si-mesure');
    const domaine = form.querySelector('.dv-si-decide');
    const perimetre = form.querySelector('.dv-si-pas-decide');
    const perso = form.querySelector('.dv-envoyer-perso');
    if (mesure) mesure.hidden = n !== 'mesure';
    if (domaine) domaine.hidden = n !== 'decide';
    // Un « décidé » : un domaine dont on décide, pas un périmètre ; et il ne se garde pas pour soi.
    if (perimetre) perimetre.hidden = n === 'decide';
    if (perso) perso.hidden = n === 'decide';
  };
  if (nature) nature.onchange = montrer;
  montrer();
  // Un titre déjà là, sans ancre : un texte commencé dans le cerveau.
  proposer();
}

/* `partage` : ce que dit le bouton pressé (`partageDuBouton`) — sans lui
   (Entrée dans un champ), « commune » : la règle est proposée, rien n'entre
   en vigueur sans décision. */
async function soumettreVersion(form, body, partage) {
  const msg = form.querySelector('.form-msg');
  const dire = (t) => { if (msg) msg.textContent = t; };
  const corps = corpsVersion(form, partage === 'personnelle' ? 'personnelle' : 'commune');
  const confrontee = form.dataset ? form.dataset.confrontation : '';
  const manque = manqueVersion(corps, !!confrontee && confrontee === corps.ancre);
  if (manque) { dire(manque); return { ok: false, message: manque }; }
  // Les deux boutons se figent le temps de l'envoi : un double clic n'écrit pas deux demandes.
  const boutons = typeof form.querySelectorAll === 'function' ? Array.from(form.querySelectorAll('.dv-envoyer'))
    : [form.querySelector('.dv-envoyer')].filter(Boolean);
  for (const b of boutons) b.disabled = true;
  dire('');
  const r = await envoyerVersion(corps);
  for (const b of boutons) b.disabled = false;
  if (r.ok) {
    // La confirmation reste : l'avertissement se lit avant de fermer.
    direVersionEcrite(body, r);
    return r;
  }
  if (r.conflit) {
    const zone = form.querySelector('.dv-confrontation');
    if (zone) zone.innerHTML = htmlConfrontation(r.existant, corps.genre === 'cadre');
    if (form.dataset) form.dataset.confrontation = corps.ancre;
  }
  dire(r.message);
  return r;
}

/* `V` : la doctrine vivante de la page (ses genres, ses natures, les
   mandats du compte, les périmètres) ; sans elle, les défauts — et pas de
   « décidé ». `reprise` : la demande que l'on reprend. `modele` : la règle
   en vigueur que l'on modifie — la fenêtre montre déjà les versions de son
   ancre —, ou un texte commencé. */
function ouvrirEcriture(genre, V, reprise, modele) {
  const M = vueObjet(modele);
  const existant = vueEntier(M.id) === null ? null : lireVivante(V).entrees.filter((e) => e.ancre === M.ancre);
  const quoi = genre === 'cadre' ? 'section' : 'règle';
  const body = ouvrirDialogue(reprise ? `Modifier ${reprise.depot ? 'la' : 'votre'} règle`
    : (existant ? `Modifier la ${quoi}` : `Ajouter une ${quoi}`));
  body.innerHTML = htmlFormVersion(genre, V, existant, reprise, modele);
  const form = body.querySelector('form');
  if (!form) return null;
  if (existant && form.dataset) form.dataset.confrontation = normaliserAncre(M.ancre);
  brancherFormVersion(form);
  form.onsubmit = async (ev) => {
    if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
    const r = await soumettreVersion(form, body, partageDuBouton(ev && ev.submitter));
    if (r.ok && modele) cvEcrite(vueEntier(M.id), r.version);
    return r;
  };
  return form;
}

/* ── Une règle gardée pour soi ──────────────────────────────────────────
   Son auteur la propose à tous, ou la retire, depuis « Règles et cap » : une
   petite fenêtre dit ce que cela fait, et un bouton le fait. Proposée, elle
   se décide dans « Demandes ». Le serveur juge (`POST /api/demandes/{id}`) :
   ses refus s'affichent tels quels. */
const GESTES_DEMANDE_VUE = {
  proposer: { titre: 'Proposer à tous', bouton: 'Proposer',
    dit: 'Un responsable de son domaine y répondra. S’il l’accepte, elle s’applique à tous. Si c’est vous qui '
      + 'décidez, elle s’applique tout de suite.' },
  retirer: { titre: 'Retirer la règle', bouton: 'Retirer',
    dit: 'Votre IA ne s’en servira plus. C’est définitif.' },
};

function htmlFormGesteDemande(d, geste) {
  const G = Object.prototype.hasOwnProperty.call(GESTES_DEMANDE_VUE, geste) ? GESTES_DEMANDE_VUE[geste] : null;
  const D = vueObjet(d);
  const id = vueEntier(D.id);
  if (!G || id === null) return '';
  return `<form class="dv-form dv-form-geste">
    <p><b>${escHtml(motVue(D.titre) || 'Sans titre')}</b> <span class="vue-doux">— demande n° ${id}${motVue(D.ancre)
    ? `, <code>${escHtml(motVue(D.ancre))}</code>` : ''}</span></p>
    <p class="vue-doux">${G.dit}</p>
    <div class="dv-form-pied"><button type="submit" class="vue-btn dv-envoyer">${G.bouton}</button>
      <span class="form-msg" aria-live="polite"></span></div>
  </form>`;
}

// Le sujet a reçu une autre règle depuis : la sienne se modifie, pour dire ce qu'elle en fait.
const SUJET_CHANGE = 'Une autre règle est entrée en vigueur sur ce sujet depuis votre demande. Cliquez sur « Modifier » '
  + 'pour dire ce que la vôtre en fait.';

// L'envoi d'un geste, pur : le résultat du circuit (`resultatCircuit`), ou { ok: false, message }.
async function envoyerGesteDemande(id, geste) {
  const r = await jfetchSur(`/api/demandes/${encodeURIComponent(vueTexte(id))}`, { method: 'POST', body: JSON.stringify({ geste }) });
  const D = vueObjet(r.data);
  if (r.ok) { majNombreDemandes(D.compteur); return resultatCircuit(vueObjet(D.fait)); }
  if (r.status === 401) { location.reload(); return { ok: false, message: 'connexion requise' }; }
  return { ok: false, message: Array.isArray(D.existant) ? SUJET_CHANGE : vueTexte(erreurDe(r, ECRITURE_MUETTE)) };
}

async function soumettreGesteDemande(form, body, d, geste) {
  const msg = form.querySelector('.form-msg');
  const dire = (t) => { if (msg) msg.textContent = t; };
  const bouton = form.querySelector('.dv-envoyer');
  if (bouton) bouton.disabled = true;
  dire('');
  const r = await envoyerGesteDemande(vueObjet(d).id, geste);
  if (bouton) bouton.disabled = false;
  if (!r.ok) { dire(r.message); return r; }
  direVersionEcrite(body, r);
  return r;
}

function ouvrirGesteDemande(d, geste) {
  const G = Object.prototype.hasOwnProperty.call(GESTES_DEMANDE_VUE, geste) ? GESTES_DEMANDE_VUE[geste] : null;
  if (!G) return null;
  const body = ouvrirDialogue(G.titre);
  body.innerHTML = htmlFormGesteDemande(d, geste);
  const form = body.querySelector('form');
  if (!form) return null;
  form.onsubmit = (ev) => {
    if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
    return soumettreGesteDemande(form, body, d, geste);
  };
  return form;
}

/* ═══ ADMINISTRATION › GROUPES ══════════════════════════════════════════
   Les groupes matérialisent la structure de l'entreprise là où elle
   décide de ses règles : un par domaine de « Qui décide de quoi » — le
   commercial, la finance, le marketing… Chacun a un ou plusieurs
   responsables, qui décident des règles de son périmètre : le premier qui
   répond décide. Un groupe transversal décide de ce qui n'a pas de périmètre,
   de ce qui en touche plusieurs, et de ce dont le groupe n'a pas de
   responsable. Le superadmin y lit ce qui attend. Une ligne par
   groupe : son nom, son état et la raison ; « Régler » ouvre sa fenêtre,
   où chaque réglage est UN geste (la route n'en prend qu'un par requête).
   Réservé à un superadmin en session de navigateur : le serveur le juge
   (`/api/doctrine/groupes`), l'onglet ne fait que montrer ses refus. */
let RENDU_GROUPES = 0;

// Ce qu'un groupe transversal décide : un seul texte, pour la fenêtre qui le crée et celle qui le règle.
const GROUPE_TRANSVERSAL = 'Transversal : il décide des sujets sans domaine, de ceux qui en touchent '
  + 'plusieurs, et de ceux dont le groupe n’a pas de responsable.';

/* Les comptes qu'un groupe peut nommer : ouverts, et pas techniques — un
   responsable est une personne. Un compte déjà nommé reste dans la liste
   (`gardes`), fermé ou technique : la liste ne ment pas sur ce qui est.
   Les nommés d'abord, puis par adresse : on les voit sans chercher. */
function comptesDeGroupe(comptes, gardes) {
  const garde = new Set((Array.isArray(gardes) ? gardes : []).map((x) => Number(x)));
  return (Array.isArray(comptes) ? comptes : [])
    .filter((c) => c && Number.isInteger(c.id) && ((c.actif && !c.technique) || garde.has(c.id)))
    .sort((a, b) => garde.has(b.id) - garde.has(a.id) || String(a.email || '').localeCompare(String(b.email || '')));
}

// Un groupe servi, lu avec ses défauts : une charge difforme ne casse rien.
function lireGroupe(g) {
  const G = g && typeof g === 'object' && !Array.isArray(g) ? g : {};
  const comptes = (x) => (Array.isArray(x) ? x : [])
    .filter((c) => c && Number.isInteger(c.compte_id))
    .map((c) => ({ id: c.compte_id, email: typeof c.email === 'string' ? c.email : '' }));
  return { cle: typeof G.cle === 'string' ? G.cle : '', libelle: typeof G.libelle === 'string' ? G.libelle : '',
    transversal: G.transversal === true, ferme: G.ferme === true,
    role: typeof G.role === 'string' ? G.role : '', responsables: comptes(G.responsables),
    membres: comptes(G.membres),
    enAttente: Number.isInteger(G.en_attente) && G.en_attente > 0 ? G.en_attente : 0,
    attendDepuis: typeof G.attend_depuis === 'string' ? G.attend_depuis : '' };
}

/* « 3 demandes en attente depuis le 02/12/2026 » : ce qui attend sur un
   périmètre — un nombre et une date, jamais un titre. Une file que
   personne ne vide doit se voir de qui nomme les responsables. */
function attenteVue(n, depuis) {
  if (!n) return '';
  return `${plurielVue(n, 'demande en attente', 'demandes en attente')}${depuis ? ` depuis le ${dateVue(depuis)}` : ''}`;
}

// L'état d'un groupe, en un badge et sa raison.
function etatGroupe(g) {
  if (g.ferme) return ['', 'Fermé', 'il ne décide plus de rien'];
  if (g.responsables.length) {
    const qui = g.responsables.map((r) => r.email || `compte n° ${r.id}`).join(', ');
    const n = g.responsables.length;
    return [' badge-deja', n > 1 ? `${n} responsables` : 'Responsable nommé', g.role ? `${qui} · ${g.role}` : qui];
  }
  return [' badge-confirmer', 'Sans responsable', g.transversal ? 'il ne décide de rien pour l’instant'
    : 'ses demandes vont à un groupe transversal, ou à un superadmin s’il n’y en a pas'];
}

function htmlGroupes(d) {
  const D = d && typeof d === 'object' ? d : {};
  const groupes = (Array.isArray(D.groupes) ? D.groupes : []).map(lireGroupe).filter((g) => g.cle);
  const liste = groupes.length ? `<ul class="groupes-liste">${groupes.map((g) => {
    const [classe, mot, raison] = etatGroupe(g);
    const n = g.membres.length;
    return `<li class="groupe${g.ferme ? ' groupe-ferme' : ''}">
        <div class="groupe-tete"><span class="groupe-nom">${escHtml(g.libelle || g.cle)}</span>
          <code>${escHtml(g.cle)}</code>
          <span class="badge-etat${classe}">${mot}</span>${g.transversal
    ? ' <span class="badge-etat">Transversal</span>' : ''}
          <span class="groupe-raison">${escHtml(raison)}${g.ferme ? '' : ` · ${n ? `${n} membre${n > 1 ? 's' : ''}`
    : 'aucun membre'}`}${g.enAttente ? ` · <b>${escHtml(attenteVue(g.enAttente, g.attendDepuis))}</b>` : ''}</span></div>
        <button type="button" class="vue-btn petit second groupe-regler${HABITS_DE_LIGNE['Régler']}" data-groupe-regler="${escHtml(g.cle)}"
          aria-label="${escHtml(`Régler le groupe ${g.libelle || g.cle}`)}">Régler</button></li>`;
  }).join('')}</ul>` : '<p class="vue-doux groupes-vide">Aucun groupe pour l’instant. Quand une règle est '
    + 'proposée, une personne qui a le mandat de son domaine décide. S’il n’y en a pas, c’est un superadmin.</p>';
  const H = vueObjet(D.hors_groupes);
  const hors = attenteVue(Number.isInteger(H.en_attente) && H.en_attente > 0 ? H.en_attente : 0,
    typeof H.attend_depuis === 'string' ? H.attend_depuis : '');
  return `<section class="vue-carte licence-carte groupes-s-liste" aria-labelledby="groupes-t-liste">
      <div class="vue-carte-tete"><h2 id="groupes-t-liste" tabindex="-1">Les groupes de l’entreprise</h2></div>
      <p class="vue-doux">Créez un groupe par domaine de « Qui décide de quoi » : le commercial, la finance, le marketing…
        Nommez un ou plusieurs responsables : ils décident des règles proposées dans ce domaine. Une règle va dans le
        domaine des règles déjà en vigueur sur son sujet ou, si le sujet est nouveau, dans celui qu’elle indique. Un
        groupe transversal décide des sujets sans domaine, de ceux qui en touchent plusieurs, et de ceux dont le groupe
        n’a pas de responsable. S’il n’y en a pas, un superadmin décide.</p>
      ${liste}
      ${hors ? `<p class="vue-doux groupes-hors">Hors de ces groupes : <b>${escHtml(hors)}</b>, sans domaine, sur
        plusieurs, ou sur un domaine sans groupe ouvert. Une personne qui a le mandat de ce domaine décide, s’il y en
        a une. Sinon, c’est un responsable transversal, ou un superadmin, dans « Demandes ».</p>` : ''}
      <p class="form-msg licence-msg" data-msg="liste"></p>
    </section>
    <section class="vue-carte licence-carte groupes-s-creer" aria-labelledby="groupes-t-creer">
      <div class="vue-carte-tete"><h2 id="groupes-t-creer" tabindex="-1">Créer un groupe</h2></div>
      <form class="dv-form groupes-form" data-groupes-form autocomplete="off">
        <label>Nom du groupe<input name="libelle" maxlength="80" required autocomplete="off"
          placeholder="Finance"></label>
        <label class="dv-choix"><input type="checkbox" name="transversal"> ${GROUPE_TRANSVERSAL}</label>
        <p class="dv-aide">Sa clé vient du nom (« finance ») : c’est elle qu’une règle indique comme domaine. Elle ne
          changera plus et ne pourra pas resservir. Tout le monde peut lire le nom d’un groupe et le rôle de ses
          responsables : n’y mettez ni nom de personne, ni projet confidentiel.</p>
        <div class="dv-form-pied"><button type="submit" class="vue-btn petit">Créer le groupe</button>
          <span class="form-msg licence-msg" data-msg="creer"></span></div>
      </form>
    </section>`;
}

// Quelqu'un a réglé cette liste depuis que la fenêtre l'a lue (409) : rien n'est parti, et la fenêtre la montre à jour.
const LISTE_CHANGEE = 'Quelqu’un a changé cette liste entre-temps. La voici à jour. Vos changements n’ont pas été enregistrés.';

/* La fenêtre d'un groupe : un formulaire par réglage (`data-reglage`), un
   seul envoyé à la fois. `message` : ce que le dernier réglage a fait, ou
   `LISTE_CHANGEE` ; `attend` : ce qui reste à enregistrer, dit dessous.
   `comptes` : la liste lue, ou null quand elle n'a pas pu l'être — les
   responsables et les membres ne se règlent alors pas : un envoi sans la
   liste retirerait tous les responsables, ou tous les membres. */
function htmlReglerGroupe(g, comptes, message, attend) {
  const G = lireGroupe(g);
  const reste = attend ? `<p>Pas encore enregistré : ${escHtml(attend)}.</p>` : '';
  let dit = '';
  if (message === LISTE_CHANGEE) dit = `<div class="vue-alerte" role="alert">${escHtml(message)}${reste}</div>`;
  else if (message) {
    dit = `<div class="vue-envoyee" role="status">${typeof iconeVue === 'function' ? iconeVue('coche') : ''}
      <div><b>${escHtml(message)}</b>${reste}</div></div>`;
  }
  if (G.ferme) {
    return `${dit}<form class="dv-form groupe-reglage" data-reglage="rouvrir">
      <p class="vue-doux">Ce groupe est fermé : il ne décide plus de rien, et aucune règle ne peut plus l’indiquer. Si
        vous le rouvrez, il faudra nommer de nouveau ses responsables et ses membres.</p>
      <div class="dv-form-pied"><button type="submit" class="vue-btn petit">Rouvrir le groupe</button>
        <span class="form-msg" aria-live="polite"></span></div></form>`;
  }
  const nommes = G.responsables.map((r) => r.id);
  const membres = G.membres.map((m) => m.id);
  // Chacun choisit son nom : celui qui se ferait passer pour une adresse ne se montre pas.
  const qui = (c) => {
    const nom = nomAfficheCompte(c);
    const email = String(c.email || '') || `compte n° ${c.id}`;
    return nom && !nom.normalize('NFKC').includes('@') ? `${nom} (${email})` : email;
  };
  /* Les comptes à cocher : une case chacun, la même liste pour les responsables et pour les membres. Un compte
     nommé depuis que la page a lu les comptes y est aussi : sans sa case, enregistrer le retirerait. */
  const lus = (Array.isArray(comptes) ? comptes : []).map((c) => vueObjet(c).id);
  const tous = (Array.isArray(comptes) ? comptes : []).concat(G.responsables.concat(G.membres)
    .filter((c, i, liste) => !lus.includes(c.id) && liste.findIndex((x) => x.id === c.id) === i));
  const cases = (nom, coches) => comptesDeGroupe(tous, coches)
    .map((c) => `<label class="dv-choix"><input type="checkbox" name="${nom}" value="${c.id}"${
      coches.includes(c.id) ? ' checked' : ''}> ${escHtml(qui(c))}</label>`).join('')
    || '<p class="vue-doux">Aucun compte ouvert à nommer : invitez-les dans « Comptes ».</p>';
  const nomEtFermeture = htmlNomEtFermetureGroupe(G);
  if (!Array.isArray(comptes)) {
    return `${dit}<p class="vue-alerte" role="alert">Les comptes n’ont pas pu être lus : impossible de choisir ici
      les responsables et les membres de ce groupe. Fermez cette fenêtre, puis rechargez la page.</p>${nomEtFermeture}`;
  }
  return `${dit}<form class="dv-form groupe-reglage" data-reglage="responsables">
      <fieldset><legend>Les responsables</legend>
        ${cases('responsables', nommes)}
        <p class="dv-aide">Ne cochez que les personnes qui décident dans ce domaine. Le premier qui répond à une
          règle proposée décide pour tous. Les autres lisent sa réponse, même s’ils sont nommés après. Une règle
          qu’un responsable écrit lui-même s’applique tout de suite. Chacun peut aussi rendre un tableau officiel, et
          ne décide que des règles dont il peut lire les sources. Une personne décochée perd ces droits, et ses
          tableaux officiels dans ce domaine passent «\u00a0Officiel · suspendu\u00a0».</p>
        <label>Rôle<input name="role" maxlength="120" autocomplete="off" placeholder="la direction financière"
          value="${escHtml(G.role)}">
          <span class="dv-aide">Le rôle affiché avec leurs décisions, jamais un nom.</span></label>
        <div class="dv-form-pied"><button type="submit" class="vue-btn petit">Enregistrer les responsables</button>
          <span class="form-msg" aria-live="polite"></span></div>
      </fieldset></form>
    <form class="dv-form groupe-reglage" data-reglage="membres">
      <fieldset><legend>Les membres</legend>
        ${cases('membres', membres)}
        <p class="dv-aide">Une règle proposée sans domaine va au groupe de son auteur, quand il n’est membre que
          d’un seul.</p>
        <div class="dv-form-pied"><button type="submit" class="vue-btn petit">Enregistrer les membres</button>
          <span class="form-msg" aria-live="polite"></span></div>
      </fieldset></form>${nomEtFermeture}`;
}

// Les deux réglages qui ne demandent pas la liste des comptes : le nom et la portée, la fermeture.
function htmlNomEtFermetureGroupe(G) {
  return `
    <form class="dv-form groupe-reglage" data-reglage="nom">
      <fieldset><legend>Le nom et la portée</legend>
        <label>Nom du groupe<input name="libelle" maxlength="80" required autocomplete="off"
          value="${escHtml(G.libelle)}"></label>
        <label class="dv-choix"><input type="checkbox" name="transversal"${G.transversal ? ' checked' : ''}>
          ${GROUPE_TRANSVERSAL}</label>
        <div class="dv-form-pied"><button type="submit" class="vue-btn petit">Enregistrer</button>
          <span class="form-msg" aria-live="polite"></span></div>
      </fieldset></form>
    <form class="dv-form groupe-reglage" data-reglage="fermer">
      <fieldset><legend>Fermer le groupe</legend>
        <p class="dv-aide">Un groupe fermé ne décide plus de rien : ses responsables perdent ces droits, leurs tableaux
          officiels dans ce domaine passent «\u00a0Officiel · suspendu\u00a0», et ses membres sont retirés. Les règles
          déjà acceptées restent en vigueur. Sa clé ne pourra pas resservir.</p>
        <div class="dv-form-pied"><button type="submit" class="vue-btn petit second">Fermer le groupe</button>
          <span class="form-msg" aria-live="polite"></span></div>
      </fieldset></form>`;
}

/* Le corps d'UN réglage, pur : la route n'en prend qu'un par requête. Rend
   `{ corps, fait }` — ou `{ manque }`, ce qu'il faut écrire d'abord. Une
   liste part entière, avec celle que la fenêtre a lue (`si_inchange`) :
   changée entre-temps, le serveur la refuse. La portée ne part que si la case
   a changé : renommer un groupe ne rend pas celle qu'on vient de lui retirer. */
function corpsReglageGroupe(form, reglage, g) {
  const lus = (cle) => lireGroupe(g)[cle].map((c) => c.id);
  if (reglage === 'responsables') {
    const ids = idsCoches(form, 'responsables');
    const corps = { responsables: ids, si_inchange: lus('responsables') };
    // Le rôle part toujours avec les comptes cochés : vidé, il ne reste pas.
    return ids.length ? { corps: Object.assign(corps, { role: valeurChamp(form, 'role').trim() }), fait: 'Responsables enregistrés' }
      : { corps, fait: 'Le groupe n’a plus de responsable' };
  }
  if (reglage === 'membres') {
    return { corps: { membres: idsCoches(form, 'membres'), si_inchange: lus('membres') }, fait: 'Membres enregistrés' };
  }
  if (reglage === 'nom') {
    const libelle = valeurChamp(form, 'libelle').trim();
    if (!libelle) return { manque: 'Écrivez le nom du groupe.' };
    const el = champDe(form, 'transversal');
    const transversal = !!(el && el.checked);
    return { corps: transversal === lireGroupe(g).transversal ? { libelle } : { libelle, transversal }, fait: 'Enregistré' };
  }
  if (reglage === 'fermer') return { corps: { ferme: true }, fait: 'Groupe fermé' };
  if (reglage === 'rouvrir') return { corps: { ferme: false }, fait: 'Groupe rouvert' };
  return { manque: 'Réglage inconnu.' };
}

// L'envoi d'un réglage, pur : { ok, groupe } | { ok: false, message, groupe? } — le groupe relu, quand sa liste a changé.
async function envoyerReglageGroupe(cle, corps) {
  const r = await jfetchSur(`/api/doctrine/groupes/${encodeURIComponent(String(cle || ''))}`,
    { method: 'POST', body: JSON.stringify(corps) });
  if (r.ok) return { ok: true, groupe: r.data };
  if (r.status === 401) { location.reload(); return { ok: false, message: 'connexion requise' }; }
  const relu = vueObjet(r.data).groupe;
  return r.status === 409 && relu ? { ok: false, message: LISTE_CHANGEE, groupe: relu }
    : { ok: false, message: String(erreurDe(r)) };
}

// Ce qu'une fenêtre redessinée peut garder : le nom de chaque réglage, tel qu'il se dit.
const REGLAGES_GARDES = { responsables: 'les responsables', membres: 'les membres', nom: 'le nom' };

/* Les champs d'un formulaire changés depuis l'affichage, et pas enregistrés :
   `{ champ: { checked, value } }` — une case se reconnaît à son nom et à son compte. */
function champsChanges(form) {
  const out = {};
  for (const i of Array.from(form.querySelectorAll('input'))) {
    const change = i.type === 'checkbox' ? typeof i.checked === 'boolean' && i.checked !== i.hasAttribute('checked')
      : typeof i.value === 'string' && i.value !== (i.getAttribute('value') || '');
    if (change) out[cleChampChange(i)] = { checked: i.checked, value: i.value };
  }
  return out;
}

function cleChampChange(i) { return `${i.getAttribute('name')} ${i.type === 'checkbox' ? i.getAttribute('value') : ''}`; }

/* La fenêtre de réglage : chaque formulaire envoie SON réglage ; réussi —
   ou refusé parce que la liste a changé entre-temps —, la fenêtre se
   redessine sur le groupe relu, et l'onglet derrière se relit (`apres`). Ce
   qui est coché ou écrit dans les autres formulaires sans être enregistré
   reste en place, et se dit (`restes`). */
function ouvrirReglerGroupe(g, comptes, apres, message, restes) {
  const G = lireGroupe(g);
  const R = G.ferme ? {} : vueObjet(restes);
  const attend = Object.keys(REGLAGES_GARDES).filter((k) => Object.keys(vueObjet(R[k])).length).map((k) => REGLAGES_GARDES[k]);
  const body = ouvrirDialogue(`Régler le groupe «\u00a0${G.libelle || G.cle}\u00a0»`);
  body.innerHTML = htmlReglerGroupe(g, comptes, message, attend.join(', '));
  // Ce que le réglage a fait se lit en tête : la fenêtre y revient.
  if (message) body.scrollTop = 0;
  const forms = typeof body.querySelectorAll === 'function' ? Array.from(body.querySelectorAll('[data-reglage]')) : [];
  for (const form of forms) {
    const reglage = form.getAttribute('data-reglage');
    const garde = vueObjet(R[reglage]);
    for (const i of Array.from(form.querySelectorAll('input'))) Object.assign(i, garde[cleChampChange(i)]);
    form.onsubmit = async (ev) => {
      if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
      const msg = form.querySelector('.form-msg');
      const dire = (t) => { if (msg) msg.textContent = t; };
      const lu = corpsReglageGroupe(form, reglage, G.cle ? g : null);
      if (lu.manque) { dire(lu.manque); return { ok: false, message: lu.manque }; }
      const bouton = form.querySelector('.vue-btn');
      if (bouton) bouton.disabled = true;
      dire('');
      const r = await envoyerReglageGroupe(G.cle, lu.corps);
      if (bouton) bouton.disabled = false;
      if (!r.groupe) { dire(r.message); return r; }
      const autres = forms.filter((x) => x !== form).map((x) => [x.getAttribute('data-reglage'), champsChanges(x)]);
      ouvrirReglerGroupe(r.groupe, comptes, apres, r.ok ? lu.fait : r.message, Object.fromEntries(autres));
      if (typeof apres === 'function') apres();
      return r;
    };
  }
  return forms;
}

async function rendreAdminGroupes(body, page) {
  if (!body) return;
  RENDU_GROUPES += 1;
  const n = RENDU_GROUPES;
  let racine = body.querySelector('.groupes-admin');
  if (racine) racine.setAttribute('data-rendu', String(n));
  else {
    body.innerHTML = `<div class="groupes-admin" data-rendu="${n}">
        <p class="lecteur-seul" data-groupes-annonce role="status" aria-live="polite"></p>
        <div class="groupes-contenu"><p class="loading">Chargement des groupes…</p></div></div>`;
    racine = body.querySelector('.groupes-admin');
  }
  const [res, cpt] = await Promise.all([jfetchSur('/api/doctrine/groupes?fermes=1', { method: 'GET' }),
    jfetchSur('/api/comptes', { method: 'GET' })]);
  // Une réponse tardive n'écrase pas l'onglet qu'on a quitté, ni un rendu plus récent.
  if (!body.querySelector(`.groupes-admin[data-rendu="${n}"]`)) return;
  if (res.status === 401) { location.reload(); return; }
  const contenu = racine.querySelector('.groupes-contenu');
  if (!res.ok) {
    contenu.innerHTML = `<p class="vue-alerte" role="alert">Les groupes n’ont pas pu être lus : ${
      escHtml(erreurDe(res))}</p>${res.status === 403 || res.status === 501 ? ''
      : '<div class="vue-actions"><button type="button" class="vue-btn petit second" data-groupes-reessayer>'
        + 'Réessayer</button></div>'}`;
    const b = contenu.querySelector('[data-groupes-reessayer]');
    if (b) b.onclick = () => rendreAdminGroupes(body, page);
    return;
  }
  const d = res.data || {};
  // null : la liste n'a pas pu être lue — la fenêtre d'un groupe ne règle alors ni responsables ni membres.
  const comptes = cpt.ok && Array.isArray(cpt.data.comptes) ? cpt.data.comptes : null;
  contenu.innerHTML = htmlGroupes(d);
  const dire = (section, texte, ok) => {
    const msg = contenu.querySelector(`[data-msg="${section}"]`);
    if (msg) direMessage(msg, texte, ok);
    const annonce = body.querySelector('[data-groupes-annonce]');
    if (annonce) annonce.textContent = texte || '';
  };
  if (!cpt.ok) dire('liste', `Les comptes n’ont pas pu être lus : ${erreurDe(cpt)}. Vous pourrez nommer un `
    + 'responsable plus tard.');
  const relire = () => rendreAdminGroupes(body, page);
  contenu.querySelectorAll('[data-groupe-regler]').forEach((b) => {
    b.onclick = () => {
      const cle = b.getAttribute('data-groupe-regler');
      const g = (Array.isArray(d.groupes) ? d.groupes : []).find((x) => x && x.cle === cle);
      if (g) ouvrirReglerGroupe(g, comptes, relire);
    };
  });
  const form = contenu.querySelector('[data-groupes-form]');
  if (form) {
    form.onsubmit = async (ev) => {
      if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
      const libelle = String(texteDuChamp(form, 'libelle') || '').trim();
      if (!libelle) { dire('creer', 'Écrivez le nom du groupe.'); return; }
      const el = champDe(form, 'transversal');
      const bouton = form.querySelector('.vue-btn');
      if (bouton) bouton.disabled = true;
      const r = await jfetchSur('/api/doctrine/groupes', { method: 'POST',
        body: JSON.stringify({ libelle, transversal: !!(el && el.checked) }) });
      if (bouton) bouton.disabled = false;
      if (r.status === 401) { location.reload(); return; }
      if (!r.ok) { dire('creer', String(erreurDe(r))); return; }
      await rendreAdminGroupes(body, page);
      const cree = lireGroupe(r.data);
      const apres = body.querySelector('.groupes-contenu [data-msg="liste"]');
      // Un domaine qui portait déjà un mandat : ses titulaires sont responsables du groupe dès sa création.
      const deja = cree.responsables.map((r2) => r2.email || `compte n° ${r2.id}`).join(', ');
      if (apres) {
        direMessage(apres, `Groupe « ${cree.libelle || cree.cle} » créé. ${deja ? `Responsables déjà nommés : ${deja}.`
          : 'Nommez ses responsables.'}`, true);
      }
      const annonce = body.querySelector('[data-groupes-annonce]');
      if (annonce) annonce.textContent = `Groupe ${cree.libelle || cree.cle} créé.`;
    };
  }
}

/* ── L'historique d'une ancre ───────────────────────────────────────────
   Toutes ses versions lisibles au profil, la plus récente d'abord, chacune
   avec son état : courante, remplacée ou retirée (et par quel numéro), ou
   l'acte de retrait lui-même. L'état se DÉDUIT des relations quand le
   serveur ne le dit pas. Le conflit, lui, se lit tel que le serveur le
   sert : il le juge sur les versions que le lecteur lit — une contradiction
   hors de son profil ne marque rien ici —, et seulement sur les versions
   visées et celle qui les contredit, jamais l'ancre entière. Une ancre dont
   le lecteur ne lit aucune version n'a, pour lui, aucune version. */
function etatsDesVersions(liste) {
  const etats = new Map();
  const parId = new Map(liste.filter((v) => v.id !== null).map((v) => [v.id, v]));
  const chrono = liste.slice().sort((a, b) => (a.id === null ? Infinity : a.id) - (b.id === null ? Infinity : b.id)
    || a.cree_le.localeCompare(b.cree_le));
  for (const v of chrono) {
    if (v.relation === 'retrait') etats.set(v, { etat: 'retrait', par: null });
    if (v.relation !== 'remplace' && v.relation !== 'retrait') continue;
    for (const id of v.remplace) {
      const cible = parId.get(id);
      if (cible && cible !== v) etats.set(cible, { etat: v.relation === 'retrait' ? 'retiree' : 'remplacee', par: v.id });
    }
  }
  for (const v of liste) {
    const deduit = etats.get(v) || { etat: 'courante', par: null };
    etats.set(v, v.etat ? { etat: v.etat, par: v.etat === deduit.etat ? deduit.par : null } : deduit);
  }
  for (const v of liste) {
    const s = etats.get(v);
    s.conflit = s.etat === 'courante' && v.conflit;
  }
  return etats;
}

const ETIQUETTES_VERSION = {
  courante: ['renseigne', 'En vigueur'], remplacee: ['neutre', 'Remplacée'],
  retiree: ['neutre', 'Retirée'], retrait: ['neutre', 'Retrait'],
};

function htmlHistorique(ancre, versions) {
  const a = motVue(ancre);
  const liste = vueTableau(versions).filter((v) => v && typeof v === 'object' && !Array.isArray(v)).map(lireEntree);
  if (!liste.length) {
    // Une ancre libre, et une ancre dont aucune version n'est lisible au
    // profil, se lisent pareil : la page n'en sait pas plus que le lecteur.
    return `<p class="vue-vide">Aucune version pour ${a ? `l’ancre <code>${escHtml(a)}</code>` : 'cette ancre'}.</p>`;
  }
  const etats = etatsDesVersions(liste);
  const recentes = liste.map((v, i) => [v, i]).sort(([x, i], [y, j]) =>
    (y.id === null ? -1 : y.id) - (x.id === null ? -1 : x.id) || y.cree_le.localeCompare(x.cree_le) || i - j)
    .map(([v]) => v);
  return `<div class="dv-historique">
    <p class="vue-doux">${plurielVue(liste.length, 'version', 'versions')}${a ? ` de <code>${escHtml(a)}</code>` : ''},
      la plus récente d’abord. Rien ne s’efface : une version remplacée ou retirée reste lisible ici.</p>
    <ol class="dv-versions">${recentes.map((v) => {
    const s = etats.get(v);
    const [etat, mot] = ETIQUETTES_VERSION[s.etat];
    const libelle = s.par !== null && (s.etat === 'remplacee' || s.etat === 'retiree') ? `${mot} par n° ${s.par}` : mot;
    return `<li class="dv-version dv-version-${s.etat}">
        <div class="dv-entree-tete">${badgeVue(etat, libelle)}${s.conflit ? badgeVue('confirmer', 'En conflit') : ''}${
  v.relation === 'retrait' ? '' : natureVue(v.nature)}<b class="dv-entree-titre">${escHtml(v.titre || 'Sans titre')}</b></div>
        ${htmlTexteRegle(v.texte)}${htmlMesure(v)}
        <p class="dv-entree-pied">${piedEntree(v, null, false).map((m) => `<span>${m}</span>`).join('')}</p>
      </li>`;
  }).join('')}</ol>
  </div>`;
}

/* Une réponse tardive n'écrase pas la fenêtre ouverte entre-temps. */
let _seqHistorique = 0;

async function ouvrirHistorique(ancre) {
  const a = motVue(ancre);
  const titre = 'Historique';
  const body = ouvrirDialogue(titre);
  const seq = ++_seqHistorique;
  const lu = await lireRouteVue(`/api/doctrine/versions?ancre=${encodeURIComponent(a)}`);
  const tete = document.querySelector('#info-title');
  if (seq !== _seqHistorique || (tete && tete.textContent !== titre)) return false;
  if (lu.erreur) {
    body.innerHTML = `<p class="vue-alerte">L’historique n’a pas pu être lu : ${escHtml(lu.erreur)}.</p>`;
    return false;
  }
  const D = vueObjet(lu.data);
  body.innerHTML = htmlHistorique(motVue(D.ancre) || a, D.versions);
  return true;
}

/* ═══ LES PROFILS DE DROITS — l'onglet « Profils » de l'administration ═══
   Un profil est un niveau de droits : un utilisateur SQL en LECTURE, non
   nominatif, déclaré dans .doctrine.json — ses GRANT bornent ce que voient
   les comptes qui s'y rattachent. Cet onglet les montre tels que le
   serveur les PROUVE (sa connexion, ses cartes, ses comptes) et, sur le
   poste, les crée, change leurs sources, leur libellé, ou les supprime
   (les gestes et leurs gardes : core/profils_core.py ; les routes :
   `_monter_profils`, core/server_core.py).

   Le front ne décide rien : `capacites` vient du serveur (le poste, l'URL
   d'administration, la démonstration, la relance), chaque geste désactivé
   dit pourquoi, et chaque refus du serveur s'affiche tel quel. Créer,
   modifier, supprimer se jouent en deux temps : le PLAN (ce qui change, le
   SQL masqué, le cluster nommé), puis la confirmation par le mot de passe
   — le sien, re-saisi : le serveur le vérifie contre le compte connecté et
   ne l'apprend jamais d'ailleurs. Après un geste qui a écrit .env ou
   .doctrine.json, le cockpit du poste redémarre : la coquille
   (`page.redemarrage()`) attend son retour, puis redessine l'onglet —
   l'annonce du geste (`profilsAnnonce`) survit à ce redessin.

   `rendreAdminProfils(body, page)` : le contrat des onglets de
   l'administration (`ongletsAdmin`, la coquille) — `body` à remplir,
   `page` = { rafraichir(), redemarrage() }. */
let profilsAnnonce = null;

const PROFILS_ETATS = {
  ok: ['deja', 'Droits vérifiés', 'Ses droits sont vérifiés : il ne voit que ce qu’ils permettent.'],
  echec: ['exemple', 'À corriger', 'Ses droits ne sont pas confirmés : voir le détail.'],
  non_mesure: ['remplir', 'Non vérifiés', 'Ses droits n’ont pas pu être relus d’ici.'],
  demo: ['confirmer', 'Démonstration', 'En démonstration, tous les profils lisent la même base.'],
};
const PROFILS_NOM_RX = /^[a-z][a-z0-9_]{0,15}$/;
// Comme le serveur (`profils_core.valider_libelle`) : les caractères de
// format invisibles (Unicode Cf) aussi — deux libellés se liraient pareil.
const PROFILS_LIBELLE_INTERDITS = /[<>"'`\u0000-\u001f\u007f-\u009f\p{Cf}]/u;
const PROFILS_FILTRE_DES = 12;      // tables : au-delà, un champ pour filtrer

// Un champ d'un formulaire, par son nom.
function champProfil(form, nom) {
  return form.querySelector(`[name="${nom}"]`);
}

function plurielProfil(n, un, plusieurs) {
  return `${n} ${n > 1 ? plusieurs : un}`;
}

// Deux pictogrammes de plus que le menu n'a pas (ICONES_NAV), au même trait.
const PROFILS_ICONES = { plus: '<path d="M12 5v14"/><path d="M5 12h14"/>', coche: '<path d="M20 6 9 17l-5-5"/>',
  chevron: '<path d="m9 18 6-6-6-6"/>' };
function iconeProfil(nom) {
  return PROFILS_ICONES[nom] ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
    + `stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${PROFILS_ICONES[nom]}</svg>`
    : svgIcone(nom);
}

/* La raison pour laquelle un geste n'est pas permis ici — '' s'il l'est.
   Les raisons de la page (le poste, l'administration SQL) se lisent aussi
   dans le bandeau ; celles d'un profil (ses comptes, le dernier) sous ses
   gestes. */
function raisonGesteProfil(cap, geste, p) {
  if (!cap.poste) return 'À faire depuis le cockpit de votre ordinateur : ici, vous pouvez seulement les consulter.';
  if (geste === 'modifier' && cap.demo) {
    return 'Impossible en démonstration : tous les profils lisent la même base inventée.';
  }
  if (!cap.demo && geste !== 'renommer' && !cap.admin_sql) {
    return 'L’adresse d’administration de la base de données n’est pas enregistrée sur cet ordinateur.';
  }
  // Sans sa variable, le serveur ne sait pas QUEL utilisateur SQL régler : il refuserait.
  if (geste === 'modifier' && p && !cap.demo && !p.url_posee) {
    return 'Sa variable n’est pas définie sur cet ordinateur : votre IA doit d’abord la définir.';
  }
  if (geste === 'supprimer' && p) {
    const n = (p.comptes || []).length;
    if (n) {
      return `${plurielProfil(n, 'compte y est rattaché', 'comptes y sont rattachés')} : `
        + `${n > 1 ? 'donnez-leur' : 'donnez-lui'} d’abord un autre profil (onglet Comptes).`;
    }
    if (p.dernier) return 'C’est le dernier profil : sans lui, on ne peut créer aucun compte.';
  }
  return '';
}

function boutonGesteProfil(geste, libelle, raison, classes, attrs) {
  return `<button type="button" class="${classes}" data-geste="${geste}"${attrs || ''}${
    raison ? ` disabled title="${escHtml(raison)}"` : ''}>${libelle}</button>`;
}

/* Le compte rendu d'un geste, en tête de l'onglet : `ok` (fait, en vert),
   `info` (la réponse perdue), `alerte` (le serveur a répondu un échec APRÈS
   la confirmation — un ordre a pu passer : le constat du serveur, tel quel).
   Toujours focalisable (tabindex="-1") : l'onglet reposé y porte le focus.
   `relancer` : un fichier a changé, et ce cockpit ne se relance pas seul. */
const PROFILS_RELANCER = '<p>Relancez le cockpit sur cet ordinateur : l’accès de Claude et la connexion des profils '
  + 'prendront alors ce changement en compte.</p>';
function htmlAnnonceProfils(a) {
  if (!a) return '';
  if (a.nature === 'info') {
    return `<p class="profils-avis profils-avis-info" tabindex="-1">${svgIcone('bouclier')}<span>${escHtml(a.texte)}</span></p>`;
  }
  if (a.nature === 'alerte') {
    return `<div class="vue-alerte profils-echec" tabindex="-1">${svgIcone('alerte')}<div>
        <b>${escHtml(a.titre || 'L’action n’a pas abouti')}</b><p>${escHtml(a.texte)}</p>${
  a.relancer ? PROFILS_RELANCER : ''}</div></div>`;
  }
  const reporter = (a.a_reporter || []).length
    ? `<div class="profils-reporter"><b>Ensuite, en production</b> — à transmettre à la personne qui maintient
        l’installation :<ul>${a.a_reporter.map((x) => `<li>${escHtml(x)}</li>`).join('')}</ul></div>` : '';
  return `<div class="vue-envoyee profils-fait" tabindex="-1">${iconeProfil('coche')}<div>
      <b>${escHtml(a.titre)}</b>
      ${a.relu ? `<p>Droits vérifiés dans la base de données : ${escHtml(a.relu)}.</p>` : ''}
      ${a.relancer ? PROFILS_RELANCER : ''}
      ${(a.fait || []).length ? `<details class="profils-repli"><summary>Le détail</summary><pre class="profils-sql-texte">${
        a.fait.map((x) => escHtml(x)).join('\n')}</pre></details>` : ''}
      ${reporter}</div></div>`;
}

/* Ce que la page permet ici, dit une fois : une INFORMATION (lecture
   seule, démonstration, relance à la main) sur le fond de l'accent ; ce
   qui MANQUE pour agir (l'URL d'administration) sur celui de l'alerte. */
function htmlCapacitesProfils(cap) {
  const avis = [];
  if (!cap.poste) {
    avis.push(['info', '<b>Lecture seule ici.</b> Pour créer, changer ou supprimer un profil, utilisez le '
      + 'cockpit de votre ordinateur : lui seul a l’adresse d’administration de la base de données. Un '
      + 'déploiement met ensuite ces changements en production.']);
  } else if (cap.demo) {
    avis.push(['info', '<b>Démonstration.</b> Un profil n’y est qu’un nom et un libellé : tous lisent la '
      + 'même base inventée. Vous choisirez ses sources quand l’entrepôt sera connecté.']);
  } else if (!cap.admin_sql) {
    avis.push(['alerte', '<b>L’adresse d’administration de la base de données n’est pas enregistrée sur cet '
      + 'ordinateur.</b> Il la faut pour créer un profil, changer ses sources ou le supprimer. Vous pouvez déjà '
      + 'le renommer. Demandez à votre IA où la coller : vous le ferez vous-même, dans votre terminal.']);
  }
  if (cap.poste && !cap.recharge) {
    avis.push(['info', 'Après un changement, relancez le cockpit sur cet ordinateur : l’accès de Claude et la '
      + 'connexion des profils le prendront alors en compte.']);
  }
  if (!avis.length) return '';
  /* UN bandeau d'information au plus : les informations se suivent dans le
     même (deux ou trois bandeaux lavande s'empilaient) ; ce qui MANQUE garde
     le sien, sur le fond de l'alerte. */
  const infos = avis.filter(([nature]) => nature === 'info').map(([, x]) => x);
  const alertes = avis.filter(([nature]) => nature !== 'info');
  const bandeaux = alertes.concat(infos.length ? [['info', infos.join(' ')]] : []);
  return `<div class="profils-capacites" id="profils-capacites">${bandeaux.map(([nature, x]) =>
    `<p class="profils-avis profils-avis-${nature}">${svgIcone(nature === 'info' ? 'bouclier' : 'alerte')}<span>${
      x}</span></p>`).join('')}</div>`;
}

function htmlOrphelinsProfils(orphelins) {
  const liste = Array.isArray(orphelins) ? orphelins : [];
  if (!liste.length) return '';
  const n = liste.length;
  const qui = liste.slice(0, 8).map((c) => `${escHtml(c.nom_affiche || c.email || '')}, profil <code>${
    escHtml(c.profil || '?')}</code>`).join(' ; ') + (n > 8 ? ` et ${n - 8} autres` : '');
  const aller = typeof ouvrirAdministration === 'function'
    ? ' <button type="button" class="vue-btn second petit" data-aller="comptes">Ouvrir Comptes</button>' : '';
  return `<div class="vue-alerte profils-orphelins">${svgIcone('alerte')}<div>
      <b>${plurielProfil(n, 'compte est rattaché', 'comptes sont rattachés')} à un profil qui n’est plus
        déclaré</b> — ${n > 1 ? 'ils ne voient' : 'il ne voit'} aucune carte : ${qui}.
      À faire : ${n > 1 ? 'leur' : 'lui'} donner un profil déclaré, dans l’onglet Comptes.${aller}</div></div>`;
}

/* Un nom de source dans une puce : une coupure permise après le point
   (`etl_meta.` puis `conformite_reports`), jamais au milieu d'un nom. */
function sourceProfil(nom) {
  return escHtml(nom).replace('.', '.<wbr>');
}

// Un schéma entier se dit en mots — la notation `schéma.*` est celle du SQL.
function sourceEntiereProfil(schema) {
  return `<span class="profils-source"><code>${sourceProfil(schema)}</code> <span class="profils-portee">(tout le schéma)</span></span>`;
}

// Ce qu'un profil lit, tel que SA connexion le relit.
function htmlLitProfil(p, cap) {
  const preuve = p.preuve || {};
  if (cap.demo || preuve.etat === 'demo') return 'Toute la base inventée (démonstration).';
  const lit = preuve.lit || {};
  const noms = [...(lit.schemas || []).map(sourceEntiereProfil),
    ...(lit.tables || []).map((x) => `<code>${sourceProfil(x)}</code>`)];
  if (noms.length) return `<span class="profils-sources-lues">${noms.join('')}</span>`;
  if (preuve.etat === 'ok') return 'Rien : ses droits ne donnent accès à aucune source.';
  return `<span class="vue-doux">${preuve.droits ? escHtml(preuve.droits) : 'non relu'}</span>`;
}

function htmlCartesProfil(p) {
  const c = p.cartes || {};
  if (c.erreur) return '<span class="vue-doux">inconnues : ses droits ne peuvent pas être relus d’ici</span>';
  const masquees = Array.isArray(c.masquees) ? c.masquees : [];
  const resume = `${plurielProfil(Number(c.visibles) || 0, 'visible', 'visibles')} · ${
    masquees.length ? plurielProfil(masquees.length, 'masquée', 'masquées') : 'aucune masquée'}`;
  if (!masquees.length) return resume;
  return `<details class="profils-masquees profils-repli"><summary>${resume}</summary><ul>${
    masquees.map((t) => `<li>${escHtml(t)}</li>`).join('')}</ul></details>`;
}

function htmlComptesProfil(p) {
  const comptes = Array.isArray(p.comptes) ? p.comptes : [];
  if (!comptes.length) return '<span class="vue-doux">Aucun compte</span>';
  const noms = comptes.slice(0, 6).map((c) => `${escHtml(c.nom_affiche || c.email || '')}${
    c.actif === false ? ' <span class="vue-doux">(fermé)</span>' : ''}`);
  return noms.join(', ') + (comptes.length > 6 ? ` et ${comptes.length - 6} autres` : '');
}

function htmlConnexionProfil(p, cap) {
  if (cap.demo) return '<span class="vue-doux">ne s’applique pas en démonstration</span>';
  const qui = (p.preuve || {}).utilisateur;
  // La variable telle que CE serveur la lit : celui du poste, ou le déployé.
  const ici = cap.poste ? 'cet ordinateur' : 'ce serveur';
  return `<code>${escHtml(p.url_env || '')}</code>${qui ? ` · <code>${escHtml(qui)}</code>` : ''} — ${
    p.url_posee ? `définie sur ${ici}` : `<span class="profils-absente">absente de ${ici}</span>`}`;
}

// Les gestes d'une carte : le libellé de leur bouton, qui nomme aussi leur raison.
const PROFILS_GESTES = { modifier: 'Modifier les sources', renommer: 'Renommer', supprimer: 'Supprimer' };

// La consigne de la preuve : elle s'adresse à l'agent, citée telle quelle.
function htmlConsigneProfil(a_faire) {
  return a_faire
    ? `<details class="profils-repli"><summary>La consigne pour votre IA</summary><p class="dv-aide">Transmettez-lui ce
          texte tel quel.</p><blockquote class="profils-consigne">${escHtml(a_faire)}</blockquote></details>` : '';
}

function htmlCarteProfil(p, i, cap) {
  const preuve = p.preuve || {};
  const [etat, libelle, bulle] = PROFILS_ETATS[preuve.etat] || PROFILS_ETATS.non_mesure;
  /* Une preuve « ok » peut porter une note (un droit encore accordé sous un
     motif de LIKE, qui ne couvre rien aujourd'hui) : elle se dit sans
     alarme, l'habit reste « Droits vérifiés ». */
  let constat = '';
  if ((preuve.etat === 'echec' || preuve.etat === 'non_mesure') && preuve.detail) {
    constat = `<div class="vue-alerte profil-constat"><p>${escHtml(preuve.detail)}</p>${htmlConsigneProfil(preuve.a_faire)}</div>`;
  } else if (preuve.etat === 'ok' && preuve.note) {
    constat = `<div class="profil-constat profil-note"><p><b>Sans urgence</b> — ${escHtml(preuve.note)}</p>${
      htmlConsigneProfil(preuve.a_faire)}</div>`;
  }
  const r = {};
  ['modifier', 'renommer', 'supprimer'].forEach((g) => { r[g] = raisonGesteProfil(cap, g, p); });
  /* Une raison de la PAGE (le poste, l'administration SQL, la démonstration)
     se lit dans le bandeau ; une raison du PROFIL (ses comptes, le dernier),
     sous ses gestes. Le bouton désactivé désigne l'une ou l'autre. */
  /* « Modifier les sources » grisé en démonstration : la raison se lit sous
     les gestes de chaque carte — le bandeau de la page est loin, et seul
     « Supprimer » se justifiait à côté du bouton. */
  const dePage = (g) => Boolean(raisonGesteProfil(cap, g)) && !(g === 'modifier' && cap.demo && cap.poste);
  const idRaison = (g) => (g === 'supprimer' ? `profil-raison-${i}` : `profil-raison-${i}-${g}`);
  // Dans l'ordre des boutons, chacune nommée par son geste : deux boutons
  // grisés ne laissent pas deviner à l'œil quelle phrase vaut pour lequel.
  const propres = ['modifier', 'supprimer'].filter((g) => r[g] && !dePage(g));
  const raison = (g) => `<p class="profil-raison" id="${idRaison(g)}"><b>${PROFILS_GESTES[g]}</b> — ${
    escHtml(r[g].charAt(0).toLowerCase() + r[g].slice(1))}</p>`;
  const decrit = (g) => {
    if (!r[g]) return '';
    return dePage(g) ? ' aria-describedby="profils-capacites"' : ` aria-describedby="${idRaison(g)}"`;
  };
  return `<article class="vue-carte profil-carte" data-index="${i}" data-profil="${escHtml(p.nom)}">
      <header class="profil-tete">
        <span class="vue-tuile">${svgIcone('bouclier')}</span>
        <div class="profil-nom"><h3>${escHtml(p.label || p.nom)}</h3>
          <span class="profil-cle">${escHtml(p.nom)}</span></div>
        <span class="puce puce-${etat}" title="${escHtml(bulle)}">${escHtml(libelle)}</span>
      </header>
      <dl class="profils-faits">
        <div><dt>Lit</dt><dd>${htmlLitProfil(p, cap)}</dd></div>
        <div><dt>Cartes</dt><dd>${htmlCartesProfil(p)}</dd></div>
        <div><dt>Comptes</dt><dd>${htmlComptesProfil(p)}</dd></div>
        <div><dt>Connexion</dt><dd>${htmlConnexionProfil(p, cap)}</dd></div>
        ${p.kpis_sql ? `<div><dt>KPI en SQL partagés</dt><dd>${plurielProfil(p.kpis_sql, 'écrit', 'écrits')} avec ce profil</dd></div>` : ''}
      </dl>
      ${constat}
      <footer class="profil-gestes">
        ${boutonGesteProfil('modifier', PROFILS_GESTES.modifier, r.modifier, 'vue-btn second petit', decrit('modifier'))}
        ${boutonGesteProfil('renommer', PROFILS_GESTES.renommer, r.renommer, 'vue-btn second petit', decrit('renommer'))}
        ${boutonGesteProfil('supprimer', PROFILS_GESTES.supprimer, r.supprimer, 'vue-btn second petit profils-danger',
    decrit('supprimer'))}
        ${propres.map(raison).join('')}
        <p class="form-msg profil-msg" role="status" aria-live="polite"></p>
      </footer>
    </article>`;
}

function htmlProfils(d, annonce) {
  const cap = d.capacites || {};
  const profils = Array.isArray(d.profils) ? d.profils : [];
  const raison = raisonGesteProfil(cap, 'creer');
  return `<div class="profils">
    <div class="profils-annonce" role="status" aria-live="polite">${htmlAnnonceProfils(annonce)}</div>
    ${htmlCapacitesProfils(cap)}
    ${htmlOrphelinsProfils(d.orphelins)}
    <section class="vue-section profils-section" aria-labelledby="profils-titre">
      <div class="vue-section-tete profils-tete">
        <div>
          <h2 class="profils-section-titre" id="profils-titre">Les profils de droits</h2>
          <p class="vue-doux">Un profil est un utilisateur SQL en lecture seule. Ses droits décident de ce que voient les
            comptes qui l’utilisent : une carte ne s’affiche que s’il peut lire ses tables.</p>
        </div>
        ${boutonGesteProfil('creer', `${iconeProfil('plus')}Nouveau profil`, raison, 'vue-btn petit',
    raison ? ' aria-describedby="profils-capacites"' : '')}
      </div>
      <div class="profils-zone" data-profils-zone></div>
      ${profils.length ? `<div class="profils-grille">${profils.map((p, i) => htmlCarteProfil(p, i, cap)).join('')}</div>`
    : `<div class="etat-vide"><strong>Aucun profil déclaré.</strong> Sans profil, on ne peut ni créer
          de compte, ni connecter Claude : créez-en un${raison ? ' depuis le cockpit de votre ordinateur' : ''}.</div>`}
    </section>
  </div>`;
}

/* La coquille vient de reposer l'onglet : la zone live est née remplie, et
   un lecteur d'écran ne l'annoncerait pas toujours — le focus, tombé sur
   <body>, va au compte rendu du geste, qui se lit (et se voit). */
function focusAnnonceProfils(body) {
  const fait = body.querySelector('.profils-annonce [tabindex="-1"]');
  if (!fait) return;
  if (typeof fait.focus === 'function') fait.focus();
  if (typeof fait.scrollIntoView === 'function') fait.scrollIntoView({ block: 'nearest' });
}

async function rendreAdminProfils(body, page) {
  if (!body) return;
  const jeton = `p${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
  const enPlace = body.querySelector('.profils');
  if (enPlace) {
    enPlace.dataset.attente = jeton;
    enPlace.setAttribute('aria-busy', 'true');
  } else {
    body.innerHTML = `<div class="profils-attente" data-attente="${jeton}" aria-busy="true">
      <div class="loading">Lecture des profils, de leurs droits et de leurs cartes…</div></div>`;
  }
  let r;
  try {
    r = await jfetch('/api/profils');
  } catch (_e) {
    r = { ok: false, status: 0, data: { error: REESSAYEZ } };
  }
  // Une réponse tardive n'écrase pas l'onglet qu'on a quitté entre-temps.
  if (!body.querySelector(`[data-attente="${jeton}"]`)) return;
  if (r.status === 401) { location.reload(); return; }
  if (!r.ok) {
    /* Le compte rendu d'un geste en attente — un échec après la
       confirmation, quand le cockpit ne se laisse pas encore relire — ne se
       perd pas : il reste au-dessus du refus, jusqu'à la prochaine lecture
       réussie. Un cockpit muet ou en panne (0, 5xx) offre cette lecture : le
       segment « Profils », déjà actif, ne relit rien, et recharger la page
       perdrait le constat. */
    const garde = profilsAnnonce
      ? `<div class="profils-annonce" role="status" aria-live="polite">${htmlAnnonceProfils(profilsAnnonce)}</div>` : '';
    const relire = !r.status || r.status >= 500
      ? '<button type="button" class="vue-btn second petit" data-relire>Réessayer</button>' : '';
    const refus = `<div class="vue-alerte profils-illisible" role="alert"><p>${
      escHtml(erreurDe(r, relire ? REESSAYEZ : ''))}</p>${relire}</div>`;
    body.innerHTML = garde ? `<div class="profils">${garde}${refus}</div>` : refus;
    const bouton = body.querySelector('[data-relire]');
    if (bouton) {
      bouton.onclick = () => (page && typeof page.rafraichir === 'function'
        ? page.rafraichir() : rendreAdminProfils(body, page));
    }
    focusAnnonceProfils(body);
    return;
  }
  const d = r.data || {};
  const annonce = profilsAnnonce;
  profilsAnnonce = null;
  body.innerHTML = htmlProfils(d, annonce);
  focusAnnonceProfils(body);
  const ctx = {
    body, d, cap: d.capacites || {},
    rejouer: () => rendreAdminProfils(body, page),
  };
  ctx.rafraichir = page && typeof page.rafraichir === 'function' ? () => page.rafraichir() : ctx.rejouer;
  ctx.redemarrer = page && typeof page.redemarrage === 'function' ? () => page.redemarrage() : ctx.rafraichir;
  brancherProfils(ctx);
}

function brancherProfils(ctx) {
  const { body, d } = ctx;
  const nouveau = body.querySelector('.profils-tete [data-geste="creer"]');
  if (nouveau) nouveau.onclick = () => ouvrirFormProfil(ctx, 'creer', null, nouveau);
  const aller = body.querySelector('[data-aller="comptes"]');
  if (aller) aller.onclick = () => ouvrirAdministration('comptes');
  body.querySelectorAll('.profil-carte').forEach((carte) => {
    const p = (d.profils || [])[Number(carte.dataset.index)];
    if (!p) return;
    const geste = (g) => carte.querySelector(`[data-geste="${g}"]`);
    const m = geste('modifier');
    if (m) m.onclick = () => ouvrirFormProfil(ctx, 'modifier', p, m);
    const n = geste('renommer');
    if (n) n.onclick = () => renommerProfil(ctx, p, carte, n);
    const s = geste('supprimer');
    if (s) s.onclick = () => planProfil(ctx, { geste: 'supprimer', nom: p.nom }, null, s, carte.querySelector('.profil-msg'));
  });
}

/* ── Le formulaire : un profil neuf, ou les sources d'un profil ────────── */

// Les sources cochées : ce que le profil lit aujourd'hui (modifier), ou rien.
function sourcesCocheesProfil(p) {
  const lit = (p && p.preuve && p.preuve.lit) || {};
  return { schemas: new Set(lit.schemas || []), tables: new Set(lit.tables || []) };
}

/* Pourquoi un schéma ne se donne pas entier : le serveur le dit (`bloque`,
   `couvre` — `profils_core.sources_proposees`), la page ne l'invente pas.
   Un schéma dont le nom couvrirait la base méta ou un schéma du serveur
   n'est pas la base méta : le serveur ne le bloque que s'il lit des jokers
   dans un nom de base (`partial_revokes` inactif), où chaque droit de
   schéma s'accorde échappé et la raison est une défense en profondeur —
   accordé un jour tel quel, le nom se lirait comme un motif de LIKE. Sous
   `partial_revokes` actif, le nom est littéral : rien ne se bloque ainsi. */
function raisonNonEntierProfil(s) {
  if (s.bloque === 'meta') {
    return 'On ne donne jamais accès à toute la base du cockpit (comptes, accès, journaux, chiffres des cartes) : '
      + 'choisissez ses tables non sensibles, une à une.';
  }
  if (s.bloque === 'joker_meta' || s.bloque === 'serveur') {
    return 'Donné tel quel sur tout le schéma, ce droit couvrirait aussi '
      + `${s.bloque === 'joker_meta' ? 'la base du cockpit' : 'le schéma du serveur'} `
      + `<code>${escHtml(s.couvre || '')}</code> : le _ y remplace n’importe quel caractère. Par prudence, `
      + 'choisissez ses tables une à une.';
  }
  return 'On ne peut pas donner tout ce schéma : choisissez ses tables, une à une.';
}

function htmlSourcesProfil(sources, coche) {
  const total = sources.reduce((n, s) => n + (s.tables || []).length, 0);
  const schemas = sources.map((s, i) => {
    const tout = s.entier && coche.schemas.has(s.schema);
    const tables = (s.tables || []).map((t) => {
      const cle = `${s.schema}.${t}`;
      return `<label class="dv-choix" data-nom="${escHtml(cle.toLowerCase())}"><input type="checkbox"
          data-table="${escHtml(cle)}"${tout || coche.tables.has(cle) ? ' checked' : ''}${tout ? ' disabled' : ''}>
          <span>${escHtml(t)}</span></label>`;
    }).join('');
    const ouvert = tout || (s.tables || []).some((t) => coche.tables.has(`${s.schema}.${t}`));
    return `<details class="profils-schema" data-schema-bloc="${i}"${ouvert || sources.length === 1 ? ' open' : ''}>
        <summary><span class="profils-chevron">${iconeProfil('chevron')}</span>
          <span class="profils-schema-nom">${escHtml(s.schema)}</span>
          <span class="vue-doux profils-nombre">${plurielProfil((s.tables || []).length, 'table', 'tables')}</span>
          <span class="profils-compte" data-compte></span></summary>
        <div class="profils-schema-corps">
          ${s.entier ? `<label class="dv-choix profils-tout"><input type="checkbox" data-schema="${escHtml(s.schema)}"${
    tout ? ' checked' : ''}> <span><b>Tout le schéma</b> <span class="dv-aide">— ses tables d’aujourd’hui et
            celles à venir</span></span></label>`
    : `<p class="dv-aide">${raisonNonEntierProfil(s)}</p>`}
          <div class="profils-tables">${tables || '<span class="dv-aide">aucune table visible</span>'}</div>
        </div></details>`;
  }).join('');
  return `${total > PROFILS_FILTRE_DES ? `<label class="profils-filtre"><span class="profils-cache">Filtrer les
      tables</span><input type="search" data-filtre placeholder="Filtrer les tables…" autocomplete="off"></label>` : ''}
    ${schemas}`;
}

function htmlFormProfil(mode, d, p) {
  const cap = d.capacites || {};
  const sources = Array.isArray(d.sources) ? d.sources : [];
  const coche = sourcesCocheesProfil(p);
  // Ce que le profil lit aujourd'hui et que la liste ne propose pas : la
  // modification le lui retirerait — la page le dit avant.
  const offert = new Set();
  sources.forEach((s) => { if (s.entier) offert.add(`${s.schema}.*`); (s.tables || []).forEach((t) => offert.add(`${s.schema}.${t}`)); });
  const hors = mode === 'modifier'
    ? [...[...coche.schemas].map((s) => `${s}.*`), ...coche.tables].filter((x) => !offert.has(x)) : [];
  /* Sa preuve n'aboutit pas (sa connexion refusée d'ici) : ce qu'il lit
     aujourd'hui n'a pas pu être lu, et rien n'est coché — sans le dire, le
     formulaire laissait croire qu'il ne lit rien, et une seule case cochée
     lui retirait tout le reste. */
  const rienLu = mode === 'modifier' && p && p.preuve && p.preuve.etat !== 'ok'
    && !coche.schemas.size && !coche.tables.size;
  let lit;
  if (cap.demo) {
    // Une phrase d'aide, pas un troisième bandeau : celui de la page le dit déjà.
    lit = '<p class="dv-aide">En démonstration, il n’y a pas de sources à choisir : tous les profils lisent la '
      + 'même base inventée.</p>';
  } else if (d.sources_erreur) {
    lit = `<div class="vue-alerte">Les sources n’ont pas pu être lues : ${escHtml(d.sources_erreur)}</div>`;
  } else if (!sources.length) {
    lit = '<div class="vue-alerte">Aucune source à proposer : la connexion du cockpit à la base n’en voit aucune. '
      + 'Demandez à votre IA de vérifier les droits de cette connexion.</div>';
  } else {
    lit = `<fieldset class="profils-sources"><legend>Ce qu’il peut lire</legend>
        ${rienLu ? `<div class="vue-alerte" data-rien-lu>Impossible de savoir d’ici ce que ce profil lit aujourd’hui :
          rien n’est coché. Cochez tout ce qu’il doit lire. Avant d’appliquer quoi que ce soit, le plan vous dira ce
          qui lui serait retiré.</div>` : ''}
        ${hors.length ? `<div class="vue-alerte">Il lit aussi ${hors.map((x) => (x.endsWith('.*')
    ? sourceEntiereProfil(x.slice(0, -2)) : `<code>${sourceProfil(x)}</code>`)).join(', ')},
          que cette liste ne propose pas : le plan le lui retirerait.</div>` : ''}
        ${htmlSourcesProfil(sources, coche)}</fieldset>`;
  }
  const titre = mode === 'creer' ? 'Nouveau profil' : `Les sources de « ${escHtml(p.label || p.nom)} »`;
  const champs = mode === 'creer'
    ? `<div class="dv-deux">
        <label>Nom<input name="nom" required maxlength="16" autocomplete="off" spellcheck="false"
          autocapitalize="off" aria-describedby="profils-aide-nom" placeholder="finance">
          <span class="dv-aide" id="profils-aide-nom">Minuscules, chiffres et _, 16 signes au plus. Il ne changera plus :
            les comptes et les KPI s’y réfèrent.</span></label>
        <label>Libellé<input name="label" maxlength="80" autocomplete="off" aria-describedby="profils-aide-libelle"
          placeholder="Finance — lecture des comptes">
          <span class="dv-aide" id="profils-aide-libelle">Ce que voit ce profil, en quelques mots.</span></label>
      </div>` : '';
  const bloque = !cap.demo && (d.sources_erreur || !sources.length);
  return `<section class="vue-carte profils-panneau" aria-labelledby="profils-panneau-titre">
      <div class="vue-carte-tete"><h2 id="profils-panneau-titre" tabindex="-1">${titre}</h2></div>
      <form class="dv-form profils-form" novalidate>
        ${champs}
        ${lit}
        <div class="dv-form-pied">
          <button type="submit" class="vue-btn petit"${bloque ? ' disabled' : ''}>Continuer</button>
          <button type="button" class="vue-btn second petit" data-fermer>Annuler</button>
          <span class="form-msg" role="status" aria-live="polite"></span>
        </div>
      </form></section>`;
}

// Les sources que le formulaire coche → {schemas, tables}.
function sourcesDuFormProfil(form) {
  const schemas = [...form.querySelectorAll('input[data-schema]')].filter((c) => c.checked).map((c) => c.dataset.schema);
  const entiers = new Set(schemas);
  const tables = [...form.querySelectorAll('input[data-table]')]
    .filter((c) => c.checked && !entiers.has(c.dataset.table.split('.')[0])).map((c) => c.dataset.table);
  return { schemas, tables };
}

function compterSchemaProfil(bloc) {
  const tout = bloc.querySelector('input[data-schema]');
  const cases = [...bloc.querySelectorAll('input[data-table]')];
  const n = cases.filter((c) => c.checked).length;
  const compte = bloc.querySelector('[data-compte]');
  if (compte) {
    compte.textContent = tout && tout.checked ? 'tout le schéma' : (n ? plurielProfil(n, 'table cochée', 'tables cochées') : '');
  }
}

function ouvrirFormProfil(ctx, mode, p, declencheur, valeurs) {
  const zone = ctx.body.querySelector('[data-profils-zone]');
  if (!zone) return;
  zone.innerHTML = htmlFormProfil(mode, ctx.d, p);
  const form = zone.querySelector('form');
  const msg = form.querySelector('.form-msg');
  const fermer = () => {
    zone.innerHTML = '';
    if (declencheur && typeof declencheur.focus === 'function') declencheur.focus();
  };
  const nom = champProfil(form, 'nom');
  const libelle = champProfil(form, 'label');
  if (valeurs) {
    if (nom) nom.value = valeurs.nom || '';
    if (libelle) libelle.value = valeurs.label || '';
    const s = new Set((valeurs.sources || {}).schemas || []);
    const t = new Set((valeurs.sources || {}).tables || []);
    form.querySelectorAll('input[data-schema]').forEach((c) => { c.checked = s.has(c.dataset.schema); });
    form.querySelectorAll('input[data-table]').forEach((c) => {
      c.checked = t.has(c.dataset.table) || s.has(c.dataset.table.split('.')[0]);
      c.disabled = s.has(c.dataset.table.split('.')[0]);
    });
  }
  form.querySelectorAll('.profils-schema').forEach((bloc) => {
    compterSchemaProfil(bloc);
    const tout = bloc.querySelector('input[data-schema]');
    if (tout) {
      tout.onchange = () => {
        bloc.querySelectorAll('input[data-table]').forEach((c) => { c.checked = tout.checked; c.disabled = tout.checked; });
        compterSchemaProfil(bloc);
      };
    }
    bloc.querySelectorAll('input[data-table]').forEach((c) => { c.onchange = () => compterSchemaProfil(bloc); });
  });
  const filtre = form.querySelector('[data-filtre]');
  if (filtre) {
    filtre.oninput = () => {
      const q = filtre.value.trim().toLowerCase();
      form.querySelectorAll('.profils-tables label[data-nom]').forEach((l) => {
        l.hidden = Boolean(q) && !l.dataset.nom.includes(q);
      });
      if (q) form.querySelectorAll('.profils-schema').forEach((b) => { b.open = true; });
    };
  }
  form.querySelector('[data-fermer]').onclick = fermer;
  form.onkeydown = (ev) => { if (ev.key === 'Escape') { ev.preventDefault(); fermer(); } };
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const demande = { geste: mode, nom: mode === 'creer' ? nom.value.trim() : p.nom };
    if (mode === 'creer') {
      demande.label = libelle.value.trim();
      if (!PROFILS_NOM_RX.test(demande.nom)) {
        msg.textContent = 'Le nom : des minuscules, des chiffres et _, 16 signes au plus, une lettre d’abord.';
        nom.focus();
        return;
      }
      if (PROFILS_LIBELLE_INTERDITS.test(demande.label)) {
        msg.textContent = 'Le libellé : du texte sur une ligne, sans < > " \' ni `, ni caractère invisible.';
        libelle.focus();
        return;
      }
    }
    if (!ctx.cap.demo) {
      demande.sources = sourcesDuFormProfil(form);
      if (!demande.sources.schemas.length && !demande.sources.tables.length) {
        msg.textContent = 'Cochez ce que ce profil lit : un schéma entier, ou des tables.';
        return;
      }
    }
    await planProfil(ctx, demande, form, declencheur);
  };
  const premier = nom || [...form.querySelectorAll('input[type="checkbox"]')].find((c) => !c.disabled)
    || zone.querySelector('h2');
  if (premier && typeof premier.focus === 'function') premier.focus();
}

/* ── Le plan, puis la confirmation ───────────────────────────────────── */

/* Un message d'attente : neutre (`.attente`), jamais l'encre d'un refus. */
function attenteProfil(msg, texte) {
  if (!msg) return;
  msg.textContent = texte;
  msg.classList.toggle('attente', Boolean(texte));
}

/* Un bouton désactivé pendant sa requête perd le focus (le navigateur le
   rend à <body>) : rendu actif, il le reprend — sinon le clavier repart du
   haut de la page. `avait` : le geste tenait le focus à son départ ;
   `champs` : les autres éléments du geste (le mot de passe où l'on a tapé
   Entrée…), dont le focus passe aussi à `el` — là où le refus se corrige. */
function focusActuelProfil() {
  return typeof document !== 'undefined' && document ? document.activeElement : null;
}
function rendreFocusProfil(el, avait, champs) {
  if (!el || !avait || typeof el.focus !== 'function') return;
  const actif = focusActuelProfil();
  if (!actif || actif === el || actif === document.body || (champs || []).includes(actif)) el.focus();
}

/* `msg` : la zone où le geste se dit — celle du formulaire, sinon celle de
   la CARTE dont le geste part (supprimer) : près du bouton, là où l'œil et
   le focus sont, jamais en haut de l'onglet. */
async function planProfil(ctx, demande, form, declencheur, zoneMsg) {
  const msg = form ? form.querySelector('.form-msg') : (zoneMsg || ctx.body.querySelector('.profils-annonce'));
  const envoyer = form ? form.querySelector('button[type="submit"]') : declencheur;
  const avait = Boolean(envoyer) && focusActuelProfil() === envoyer;
  if (envoyer) { envoyer.disabled = true; envoyer.setAttribute('aria-busy', 'true'); }
  attenteProfil(msg, 'Lecture de la base de données…');
  let r;
  try {
    r = await jfetch('/api/profils/plan', { method: 'POST', body: JSON.stringify(demande) });
  } catch (_e) {
    r = { ok: false, status: 0, data: { error: REESSAYEZ } };
  }
  if (envoyer) { envoyer.disabled = false; envoyer.removeAttribute('aria-busy'); }
  if (r.status === 401) { location.reload(); return; }
  attenteProfil(msg, '');
  if (!r.ok) {
    if (msg) {
      msg.textContent = erreurDe(r);
      if (typeof msg.scrollIntoView === 'function') msg.scrollIntoView({ block: 'nearest' });
    }
    rendreFocusProfil(envoyer, avait);
    return;
  }
  montrerPlanProfil(ctx, r.data.plan || {}, demande, declencheur);
}

const PROFILS_TITRES_PLAN = { creer: 'Créer', modifier: 'Changer les sources de', supprimer: 'Supprimer' };

function htmlPlanProfil(plan, avertissement) {
  const nom = escHtml(plan.label || plan.nom || '');
  const ecarts = plan.ecarts || {};
  const ligne = (classe, signe, dit, x) => `<li class="${classe}"><b aria-hidden="true">${signe}</b><span><span
      class="profils-cache">${dit} : </span>${escHtml(x)}</span></li>`;
  const lignes = [...(ecarts.ajoute || []).map((x) => ligne('ajoute', '+', 'Ajouté', x)),
    ...(ecarts.retire || []).map((x) => ligne('retire', '−', 'Retiré', x))];
  const faits = [];
  if (plan.cluster) faits.push(['Serveur', `<code>${escHtml(plan.cluster)}</code>`]);
  if (plan.utilisateur) faits.push(['Utilisateur SQL', `<code>${escHtml(plan.utilisateur)}</code>`]);
  if (plan.variable) faits.push(['Variable', `<code>${escHtml(plan.variable)}</code>`]);
  if (plan.aujourd_hui) faits.push(['Aujourd’hui', escHtml(plan.aujourd_hui)]);
  if ((plan.fichiers || []).length) {
    faits.push(['Fichiers', `<ul class="profils-liste">${plan.fichiers.map((f) => `<li><code>${escHtml(f)}</code></li>`).join('')}</ul>`]);
  }
  const avert = [...(avertissement ? [avertissement] : []), ...(plan.avertissements || [])];
  const supprimer = plan.geste === 'supprimer';
  const confirmer = plan.rien_a_faire
    ? `<div class="dv-form-pied"><button type="button" class="vue-btn second" data-retour>Revenir</button></div>`
    : `<form class="dv-form profils-confirmer" novalidate>
        ${plan.confirmer_nom ? `<label><span>Pour confirmer, saisissez le nom du profil : <code>${escHtml(plan.nom)}</code></span>
          <input name="nom_confirme" autocomplete="off" spellcheck="false" autocapitalize="off" required></label>` : ''}
        <label>Votre mot de passe<input type="password" name="mot_de_passe" autocomplete="current-password" required
          aria-describedby="profils-aide-mdp"><span class="dv-aide" id="profils-aide-mdp">Celui de votre compte, pour
          vérifier que c’est bien vous.</span></label>
        <div class="dv-form-pied">
          <button type="submit" class="vue-btn${supprimer ? ' profils-danger plein' : ''}">${
    supprimer ? 'Supprimer définitivement' : 'Appliquer'}</button>
          <button type="button" class="vue-btn second" data-retour>Revenir</button>
          <span class="form-msg" role="status" aria-live="polite"></span>
        </div>
      </form>`;
  return `<section class="vue-carte profils-panneau profils-plan" aria-labelledby="profils-plan-titre">
      <div class="vue-carte-tete"><div><p class="vue-surtitre">Le plan — rien n’est encore fait</p>
        <h2 id="profils-plan-titre" tabindex="-1">${PROFILS_TITRES_PLAN[plan.geste] || ''} « ${nom} »</h2></div></div>
      <p class="profils-resume">${escHtml(plan.resume || '')}</p>
      ${lignes.length ? `<ul class="profils-ecarts" aria-label="Ce qui change">${lignes.join('')}</ul>` : ''}
      ${faits.length ? `<dl class="profils-faits">${faits.map(([t, v]) => `<div><dt>${t}</dt><dd>${v}</dd></div>`).join('')}</dl>` : ''}
      ${avert.length ? `<div class="vue-alerte profils-avertissements"><ul class="profils-liste">${
    avert.map((x) => `<li>${escHtml(x)}</li>`).join('')}</ul></div>` : ''}
      ${(plan.ordres || []).length ? `<details class="profils-sql profils-repli"><summary>Les ordres SQL exacts (mots de passe masqués)</summary>
        <pre class="profils-sql-texte">${plan.ordres.map((o) => escHtml(o)).join(';\n')};</pre></details>` : ''}
      ${(plan.a_reporter || []).length ? `<div class="profils-reporter"><b>Ensuite, en production</b> — à transmettre à
        la personne qui maintient l’installation :<ul>${plan.a_reporter.map((x) => `<li>${escHtml(x)}</li>`).join('')}</ul></div>` : ''}
      ${confirmer}
    </section>`;
}

const PROFILS_FAITS = { creer: 'Profil créé', modifier: 'Sources changées', supprimer: 'Profil supprimé' };

function montrerPlanProfil(ctx, plan, demande, declencheur, avertissement) {
  const zone = ctx.body.querySelector('[data-profils-zone]');
  if (!zone) return;
  zone.innerHTML = htmlPlanProfil(plan, avertissement);
  const titre = zone.querySelector('#profils-plan-titre');
  if (titre && typeof titre.focus === 'function') titre.focus();
  if (typeof zone.scrollIntoView === 'function') zone.scrollIntoView({ block: 'nearest' });
  const revenir = () => {
    if (demande.geste === 'supprimer') {
      zone.innerHTML = '';
      if (declencheur && typeof declencheur.focus === 'function') declencheur.focus();
      return;
    }
    const p = (ctx.d.profils || []).find((x) => x.nom === demande.nom) || null;
    ouvrirFormProfil(ctx, demande.geste, p, declencheur, demande);
  };
  zone.querySelectorAll('[data-retour]').forEach((b) => { b.onclick = revenir; });
  const form = zone.querySelector('form.profils-confirmer');
  if (!form) return;
  const msg = form.querySelector('.form-msg');
  const confirme = champProfil(form, 'nom_confirme');
  const mdp = champProfil(form, 'mot_de_passe');
  form.onkeydown = (ev) => { if (ev.key === 'Escape') { ev.preventDefault(); revenir(); } };
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    if (plan.confirmer_nom && confirme.value.trim() !== plan.nom) {
      msg.textContent = `Saisissez exactement « ${plan.nom} » pour confirmer.`;
      confirme.focus();
      return;
    }
    if (!mdp.value) {
      msg.textContent = 'Saisissez le mot de passe de votre compte.';
      mdp.focus();
      return;
    }
    const bouton = form.querySelector('button[type="submit"]');
    // Le geste part du bouton, ou d'Entrée dans le mot de passe ou le nom confirmé.
    const champs = [bouton, mdp, confirme].filter(Boolean);
    const avait = champs.includes(focusActuelProfil());
    bouton.disabled = true;
    bouton.setAttribute('aria-busy', 'true');
    attenteProfil(msg, 'Application en cours…');
    let r;
    try {
      r = await jfetch('/api/profils/appliquer', { method: 'POST', body: JSON.stringify({
        empreinte: plan.empreinte, mot_de_passe: mdp.value }) });
    } catch (_e) {
      /* La réponse ne revient pas : le cockpit du poste redémarre peut-être
         déjà (il a écrit .env ou .doctrine.json). Rien ne se rejoue à
         l'aveugle : la page relit l'état du serveur. */
      mdp.value = '';
      profilsAnnonce = { nature: 'info', texte: 'Le cockpit n’a pas répondu : il redémarre peut-être. La page '
        + 'se met à jour : vérifiez le profil avant de recommencer.' };
      ctx.redemarrer();
      return;
    }
    mdp.value = '';
    bouton.disabled = false;
    bouton.removeAttribute('aria-busy');
    attenteProfil(msg, '');
    if (r.status === 401) { location.reload(); return; }
    if (r.status === 409 && r.data && r.data.plan) {
      // L'état a changé depuis l'affichage : le plan neuf, à relire et confirmer.
      montrerPlanProfil(ctx, r.data.plan, demande, declencheur, erreurDe(r));
      return;
    }
    if (r.status >= 500) {
      /* Un échec APRÈS la confirmation : un ordre a pu passer (DROP USER,
         CREATE USER), un fichier ne pas s'écrire — ce plan n'est plus « rien
         n'est encore fait », et rien ne doit inviter à le rejouer. Il se
         ferme ; le constat du serveur s'annonce en tête de l'onglet, que la
         page relit (le focus y va). Un fichier a pu s'écrire avant la panne :
         le cockpit redémarre alors, et la page attend son retour avant de
         relire — le serveur le dit (`redemarrage`) ; une réponse qui ne le
         dit pas (un intermédiaire) se traite comme un redémarrage possible. */
      const echec = r.data || {};
      zone.innerHTML = '';
      profilsAnnonce = { nature: 'alerte', titre: `L’action n’a pas abouti — ${plan.label || plan.nom}`,
        texte: erreurDe(r), relancer: echec.relancer === true };
      if (echec.redemarrage === false) ctx.rafraichir(); else ctx.redemarrer();
      return;
    }
    if (!r.ok) {
      msg.textContent = erreurDe(r);
      /* Un refus qui tient au mot de passe (refusé, trop d'essais, attendu) :
         effacé, le focus y revient pour le re-saisir. Un autre (le plan
         expiré, un autre geste en cours) : le bouton prend le focus — que sa
         désactivation lui avait pris, ou que tenait le champ vidé où l'on a
         tapé Entrée — « Revenir » est à côté. */
      rendreFocusProfil([400, 403, 429].includes(r.status) ? mdp : bouton, avait, champs);
      return;
    }
    const res = r.data.resultat || {};
    profilsAnnonce = {
      nature: 'ok', titre: `${PROFILS_FAITS[res.geste] || 'Fait'} — ${res.nom || plan.nom}`,
      relu: res.relu, relancer: res.relancer, fait: res.fait, a_reporter: res.a_reporter,
    };
    if (res.redemarrage) ctx.redemarrer(); else ctx.rafraichir();
  };
}

/* ── Renommer : le libellé seul, sous l'en-tête de sa carte ─────────── */
function renommerProfil(ctx, p, carte, bouton) {
  const tete = carte.querySelector('.profil-tete');
  if (!tete || carte.querySelector('.profil-renommer')) return;
  const form = document.createElement('form');
  form.className = 'profil-renommer';
  form.noValidate = true;
  form.innerHTML = `<label><span>Nouveau libellé — la clé <code>${escHtml(p.nom)}</code> ne change pas</span>
      <input name="label" maxlength="80" autocomplete="off" value="${escHtml(p.label || p.nom)}"></label>
    <div class="profil-renommer-pied">
      <button type="submit" class="vue-btn petit">Enregistrer</button>
      <button type="button" class="vue-btn second petit" data-annuler>Annuler</button>
      <span class="form-msg" role="status" aria-live="polite"></span>
    </div>`;
  tete.insertAdjacentElement('afterend', form);
  const msg = form.querySelector('.form-msg');
  const annuler = () => {
    form.remove();
    if (bouton && typeof bouton.focus === 'function') bouton.focus();
  };
  form.querySelector('[data-annuler]').onclick = annuler;
  form.onkeydown = (ev) => { if (ev.key === 'Escape') { ev.preventDefault(); annuler(); } };
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const label = champProfil(form, 'label').value.trim();
    if (PROFILS_LIBELLE_INTERDITS.test(label)) {
      msg.textContent = 'Du texte sur une ligne, sans < > " \' ni `, ni caractère invisible.';
      return;
    }
    const envoyer = form.querySelector('button[type="submit"]');
    const avait = focusActuelProfil() === envoyer;
    envoyer.disabled = true;
    let r;
    try {
      r = await jfetch(`/api/profils/${encodeURIComponent(p.nom)}/libelle`, { method: 'PUT', body: JSON.stringify({ label }) });
    } catch (_e) {
      r = { ok: false, status: 0, data: { error: REESSAYEZ } };
    }
    envoyer.disabled = false;
    if (r.status === 401) { location.reload(); return; }
    if (!r.ok) {
      msg.textContent = erreurDe(r);
      // Le bouton, que sa désactivation avait privé du focus, le reprend.
      rendreFocusProfil(envoyer, avait);
      return;
    }
    const res = r.data || {};
    profilsAnnonce = {
      nature: 'ok', titre: `Libellé enregistré — ${(res.profil || {}).label || label}`,
      relancer: res.relancer, a_reporter: res.a_reporter,
    };
    if (res.redemarrage) ctx.redemarrer(); else ctx.rafraichir();
  };
  const champ = champProfil(form, 'label');
  if (champ && typeof champ.focus === 'function') { champ.focus(); if (typeof champ.select === 'function') champ.select(); }
}

/* ═══ LES TABLEAUX ET « MON ESPACE » — les gestes ════════════════════════
   Épingler une carte, composer un tableau depuis Mon espace, le renommer,
   le partager ou le rendre personnel, le rendre officiel, en retirer une
   carte — ou toutes celles hors du profil —, le supprimer : chaque geste
   est une requête, et le serveur juge tout — le compte, la portée, le
   mandat, les cartes validées, celles que le profil lit. Ses refus
   s'affichent tels quels ; la page ne fait que ne pas offrir ce qu'elle
   sait refusé (`modifiable`, `supprimable`, les mandats, `masquees`). Le
   front ne connaît que les cartes que le lecteur voit : c'est ce qu'il
   envoie, et le serveur garde les autres — sauf quand le lecteur demande
   à les retirer (`retirer_masquees`). Les pages qui les montrent
   (rendreEspace, rendreTableau) et leurs pièces vivent dans cards.js ;
   elles n'appellent ces gestes qu'au clic. */

/* Une écriture → { ok: true, statut, data } | { ok: false, statut,
   message, cles }. Le message est celui du serveur, tel quel ; `cles` : les
   cartes non validées d'un refus d'officialisation (422). Un 401 recharge :
   init() pose la connexion. */
async function ecrireTableaux(url, methode, corps) {
  let r;
  try {
    r = await jfetch(url, corps === undefined ? { method: methode } : { method: methode, body: JSON.stringify(corps) });
  } catch (_e) {
    return { ok: false, statut: 0, message: ECRITURE_MUETTE, cles: [] };
  }
  const D = r.data && typeof r.data === 'object' && !Array.isArray(r.data) ? r.data : {};
  if (r.status === 401) { location.reload(); return { ok: false, statut: 401, message: 'connexion requise', cles: [] }; }
  if (r.ok) return { ok: true, statut: r.status, data: D };
  return { ok: false, statut: r.status, message: erreurDe(r, r.status >= 500 ? ECRITURE_MUETTE : ''),
    cles: Array.isArray(D.cles) ? D.cles.filter((c) => typeof c === 'string') : [] };
}

/* Le corps d'un PUT, avec la `version` que la page a lue : le serveur n'écrit
   pas par-dessus ce qu'elle n'a pas vu (409, « relis-le »). Sans version
   lue (un serveur qui ne la sert pas), le corps tel quel. */
function avecVersion(corps, t) {
  const v = t && Number.isSafeInteger(t.version) && t.version > 0 ? t.version : null;
  return v === null ? corps : Object.assign({}, corps, { version: v });
}

// Le titre d'une carte, en TEXTE (l'appelant l'échappe) ; sa clé si la page ne la connaît pas.
function titreCarte(cle) {
  const k = kpiParCle(cle);
  if (!k) return String(cle);
  return (estKpiSql(k) ? titreSql(k) : texteKpi(k.title)) || String(cle);
}

function demander(question) {
  return !!(typeof window !== 'undefined' && window && typeof window.confirm === 'function'
    && window.confirm(question));
}

function fermerDialogue() {
  const ov = $('#info-overlay');
  if (ov && ov.style) ov.style.display = 'none';
}

/* Mon espace tel que le serveur vient de le rendre (`{espace}`) : ses
   cartes visibles deviennent celles de la page. null : il n'existe plus. */
function retenirEspace(E) {
  if (!META) return;
  if (E === null) META.espace = null;
  else if (!E || typeof E !== 'object' || !Array.isArray(E.cartes)) return;
  else {
    META.espace = Object.assign({}, META.espace && typeof META.espace === 'object' ? META.espace : {},
      { cartes: E.cartes.filter((c) => typeof c === 'string' && c) });
  }
  // Le menu suit : Mon espace y entre avec sa première carte, en sort avec la dernière.
  majEntreeEspace();
}

/* Un tableau que le serveur vient de rendre (`{tableau}`) : le menu le
   connaît sous son titre et sa portée du moment. → {id, titre, portee}. */
function retenirTableau(brut) {
  const t = tableauDeMeta(brut);
  if (!t || !META) return t;
  META.tableaux = trierTableaux(tableauxDeMeta().filter((x) => x.id !== t.id).concat([t]));
  majEntreeTableaux();
  return t;
}

function oublierTableau(id) {
  if (!META) return;
  META.tableaux = tableauxDeMeta().filter((x) => x.id !== id);
  majEntreeTableaux();
}

/* La liste que la page vient de relire (`/api/tableaux`, lue par
   lireTableaux) fait foi : le menu et les libellés de Mon espace la
   suivent — un tableau supprimé ailleurs quitte le menu ; des tableaux
   retenus faute de verdict, le menu le dit (ou ne le dit plus). */
function synchroniserTableaux(T) {
  if (!META || !T || typeof T !== 'object' || !Array.isArray(T.tableaux)) return;
  META.tableaux = T.tableaux.map(tableauDeMeta).filter(Boolean);
  if (T.mesureIndisponible === true) META.tableaux_mesure = 'indisponible';
  else delete META.tableaux_mesure;
  retenirEspace(T.espace);
  majEntreeTableaux();
  majBoutonsEspace();
}

// Le bouton « Mon espace » du panneau dit l'état.
function majBoutonsEspace() {
  document.querySelectorAll('[data-epingler]').forEach((b) => {
    const cle = b.getAttribute('data-epingler');
    if (cle && !b.disabled) b.textContent = libelleEspace(cle);
  });
}

/* Le micro-retour d'un geste « Mon espace » : fait, le bouton le dit un
   instant, puis revient à l'état ; refusé, la phrase s'écrit dans `msg`, à
   côté (un bouton de pied de panneau ne s'élargit pas). */
function direEspace(bouton, msg, cle, texte, refus) {
  if (msg) {
    msg.textContent = refus ? texte : '';
    msg.hidden = !refus;
    msg.className = `kpi-epingle-msg${refus ? ' refus' : ''}`;
  }
  if (refus || !bouton) return;
  bouton.textContent = texte;
  setTimeout(() => { if (bouton.textContent === texte) bouton.textContent = libelleEspace(cle); }, 1800);
}

/* Épingler une carte à Mon espace — ou l'en retirer : le geste suit l'état
   au moment du clic. Le serveur rend Mon espace ; ses cartes deviennent
   celles de la page. Sur Mon espace, la page se re-pose. */
async function basculerEspace(cle, bouton, msg) {
  if (!cle || !META) return null;
  const retirer = dansEspace(cle);
  if (bouton) bouton.disabled = true;
  const r = retirer
    ? await ecrireTableaux(`/api/espace/cartes/${encodeURIComponent(cle)}`, 'DELETE')
    : await ecrireTableaux('/api/espace/cartes', 'POST', { cle });
  if (bouton) bouton.disabled = false;
  if (!r.ok) { direEspace(bouton, msg, cle, r.message, true); return r; }
  if (Object.prototype.hasOwnProperty.call(r.data, 'espace')) {
    retenirEspace(r.data.espace);
  } else {
    // Le serveur n'a pas rendu l'espace : la page suit le geste qu'il a accepté.
    const cartes = cartesEspace().filter((c) => c !== cle);
    if (!retirer) cartes.push(cle);
    retenirEspace({ cartes });
  }
  majBoutonsEspace();
  direEspace(bouton, msg, cle, retirer ? 'Retirée de Mon espace' : 'Ajoutée à Mon espace');
  if (currentTab === 'espace') rafraichirPage();
  return r;
}

/* « Ajouter à Mon espace », dans le panneau (ouvrirKpi), d'où qu'il s'ouvre : posé
   quand Mon espace est servi, remis à zéro à chaque ouverture. */
function poserEpingle(cle) {
  const b = $('#kpi-epingler');
  const msg = $('#kpi-epingle-msg');
  if (msg) { msg.hidden = true; msg.textContent = ''; msg.className = 'kpi-epingle-msg'; }
  if (!b) return false;
  b.onclick = null;
  b.disabled = false;
  if (!cle || !espaceServi()) { b.hidden = true; b.removeAttribute('data-epingler'); return false; }
  b.setAttribute('data-epingler', cle);
  b.textContent = libelleEspace(cle);
  b.hidden = false;
  b.onclick = () => basculerEspace(cle, b, msg);
  return true;
}

/* Re-poser la page ouverte — Mon espace ou un tableau — après un geste,
   EN PLACE (pas de « chargement… » : le lecteur garde sa position) et sans
   showTab, qui fermerait le dialogue. Sur un onglet : rien. */
function rafraichirPage() {
  const board = $('#board');
  const cle = currentTab;
  if (!board || !cle) return null;
  let rendu = null;
  try {
    if (cle === 'espace' && vueActive('espace')) rendu = RENDUS_VUES.espace(board, { enPlace: true });
    else if (estTableau(cle) && typeof rendreTableau === 'function') rendu = rendreTableau(board, cle, { enPlace: true });
  } catch (e) { vueEnPanne(board, cle, e); return null; }
  if (!rendu || typeof rendu.then !== 'function') return rendu;
  // La carte du panneau resté ouvert a pu quitter la page, ou n'y avoir plus de voisine : « Sa place » s'en va.
  return rendu.then((pose) => { if (_panneauKpi) poserPlace(_panneauKpi.cle); return pose; })
    .catch((e) => vueEnPanne(board, cle, e));
}

// Le refus d'un geste de l'en-tête, sous l'en-tête du tableau.
function direTableau(texte, refus) {
  const el = document.querySelector('#board .tdb-msg');
  if (!el) return;
  el.textContent = texte;
  if (el.classList) el.classList.toggle('refus', !!refus);
}

/* ═══ LES TABLEAUX ET « MON ESPACE » — ranger les cartes ══════════════════
   Mon espace et un tableau que le lecteur modifie se RANGENT : une poignée
   par carte (`.ck-poignee`, visible au survol et au focus, toujours sur un
   écran tactile), à glisser à la souris ou au doigt (pointer events, avec un
   repère de dépôt avant/après — latéral entre deux cartes côte à côte), au
   clavier (Espace ou Entrée saisit, les flèches déplacent, Origine et Fin
   envoient en tête ou en fin, Entrée pose, Échap annule ; le focus reste
   sur la poignée, la position s'annonce dans une zone `aria-live`), et
   depuis le panneau du chiffre (« Sa place » : « Monter », « Descendre »,
   « En premier », « En dernier »).
   Chaque déplacement se voit tout de suite (le nœud de la carte se déplace,
   jamais cloné : ses identifiants sont globaux) et s'écrit ensuite — une
   écriture à la fois PAR CIBLE, même d'une page quittée à la même page
   rouverte, la dernière volonté gagne, la version suivie après chaque
   réponse (`PUT /api/espace/ordre`, `PUT /api/tableaux/{id}/ordre`).
   La volonté se FIXE quand le geste finit (posée, déposée, rangée) : jamais
   relue plus tard sur le plateau — une saisie au clavier en cours n'y est
   pas encore, une autre page n'y est pour rien —, et elle part même si le
   lecteur a quitté la page entre-temps.
   La page envoie TOUTES les cartes que le serveur dit visibles, celles
   qu'elle ne connaît pas encore remises à leur place (le serveur exige une
   permutation, et garde lui-même celles hors du profil) ; un 409 relit la
   page (elle avait changé ailleurs), tout autre refus remet l'ordre d'avant
   — le focus rendu, le refus dit une fois et montré sur la carte.
   Pas de re-pose après un succès : les graphiques et la position restent.
   Rien de tout cela tant que la mesure des droits est indisponible (la page
   ne voit pas tout, elle n'écrit pas), ni sous deux cartes. */
const ORDRE_AIDE = 'Pour ranger cette carte au clavier : Espace ou Entrée la saisit, les flèches la déplacent, '
  + 'Origine et Fin l’envoient en tête ou en fin, Entrée la pose, Échap annule. À la souris ou au doigt : '
  + 'glissez la poignée.';
const ORDRE_CONFLIT = 'L’ordre n’a pas été enregistré : la page avait changé entre-temps, dans un autre onglet '
  + 'par exemple. Elle est à jour : refaites le déplacement.';
// Le refus, sur la carte du geste (la raison complète est sous l'en-tête, parfois hors de l'écran). Sans réponse du
// serveur, personne ne sait si l'ordre est enregistré : la phrase vient seule.
const refusOrdre = (debut, raison) => (raison === ECRITURE_MUETTE ? raison
  : `${debut} : ${raison.replace(/^ordre non enregistré : /, '')}`);
const ORDRE_CONFLIT_CARTE = 'la page avait changé entre-temps ; elle est à jour.';
// Six points : la poignée, dessinée à l'encre du texte (currentColor).
const ICONE_POIGNEE = '<svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><g fill="currentColor">'
  + '<circle cx="5.5" cy="3.5" r="1.3"/><circle cx="10.5" cy="3.5" r="1.3"/><circle cx="5.5" cy="8" r="1.3"/>'
  + '<circle cx="10.5" cy="8" r="1.3"/><circle cx="5.5" cy="12.5" r="1.3"/><circle cx="10.5" cy="12.5" r="1.3"/>'
  + '</g></svg>';
// Le seuil (px) au-delà duquel un appui sur la poignée devient un glisser : en deçà, un simple appui.
const ORDRE_SEUIL_PX = 5;
/* Le délai (ms) avant d'écrire le refus d'un 409 dans la page relue : la
   relecture recrée la zone qui parle (`.tdb-msg`, role=status), et une zone
   posée avec son texte ne s'annonce pas — elle doit être dans l'arbre
   d'accessibilité AVANT que le texte n'y arrive. */
const ORDRE_DIRE_APRES_MS = 150;
let _ordreEtat = null;
/* Les écritures d'ordre : UNE file par cible (son URL), partagée par les
   pages qui la rangent. Une page rouverte pendant qu'une volonté de la
   précédente attend encore n'ajoute pas un second écrivain : sa volonté
   remplace celle qui attend — la dernière gagne — et part après la réponse
   en vol, avec la version que celle-ci a rendue. `connu` : ce que le
   serveur a confirmé en dernier pour cette cible (`{id, version, cartes}`)
   — une page lue avant cette réponse s'y recale (`recalerCible`). */
const _filesOrdre = new Map();

/* Le rangement est-il offert sur ce plateau ? `cible` : ce que la page a lu
   (`T.espace`, ou le tableau `t`) — sa version et ses cartes se mettent à
   jour EN PLACE après chaque écriture (« Partager comme tableau »,
   « Renommer » lisent ce même objet). → `{cle, url, cible}`, ou null. */
function ordreOffert(cle, cible, kpis) {
  if (!cible || typeof cible !== 'object' || cible.mesureIndisponible === true) return null;
  if (!Array.isArray(kpis) || kpis.length < 2 || !Array.isArray(cible.cartes)) return null;
  if (cle === 'espace') return { cle, url: '/api/espace/ordre', cible };
  if (estTableau(cle) && cible.modifiable === true && Number.isSafeInteger(cible.id) && cible.id > 0) {
    return { cle, url: `/api/tableaux/${cible.id}/ordre`, cible };
  }
  return null;
}

// Des clés de cartes : des chaînes, sans doublon, dans l'ordre.
function clesOrdre(v) {
  const out = [];
  for (const c of Array.isArray(v) ? v : []) if (typeof c === 'string' && c && !out.includes(c)) out.push(c);
  return out;
}

/* L'ordre à ENVOYER : les clés que la page montre, dans l'ordre du plateau
   (`montrees`), et chaque autre clé que le serveur dit visible (`servies` —
   un KPI écrit depuis le chargement, que la page ne connaît pas encore)
   remise juste après la clé montrée qui la précédait, en tête s'il n'y en a
   pas : le serveur exige TOUTES les cartes que le lecteur voit, et une
   oubliée ferait refuser l'ordre. Une clé montrée que le serveur ne sert
   plus ne s'envoie pas. Pure. */
function ordreAEnvoyer(servies, montrees) {
  const S = clesOrdre(servies);
  const M = clesOrdre(montrees).filter((c) => S.includes(c));
  const vues = new Set(M);
  const apres = new Map();
  let ancre = null;
  for (const c of S) {
    if (vues.has(c)) { ancre = c; continue; }
    if (!apres.has(ancre)) apres.set(ancre, []);
    apres.get(ancre).push(c);
  }
  const out = (apres.get(null) || []).slice();
  for (const c of M) out.push(c, ...(apres.get(c) || []));
  return out;
}

function memeOrdre(a, b) {
  return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((c, i) => c === b[i]);
}

/* Le titre d'une carte en TEXTE, tel que le lecteur le voit : celui d'un KPI
   en SQL est du texte (la carte l'échappe) ; celui d'un module est du HTML
   du dépôt (la carte le pose tel quel) — ses balises tombent, ses entités
   se lisent. L'appelant l'échappe. */
function titreOrdre(cle) {
  const k = kpiParCle(cle);
  if (k && estKpiSql(k)) return titreSql(k);
  const texte = String(titreCarte(cle)).replace(/<[^>]*>/g, '')
    .replace(/&(lt|gt|quot|#39|nbsp|amp);/g, (_m, e) => ({ lt: '<', gt: '>', quot: '"', '#39': '\'', nbsp: ' ', amp: '&' }[e]));
  return texte.replace(/\s+/g, ' ').trim() || String(cle);
}

// Les cartes du plateau qui se rangent (enfants directs, portant leur clé), dans l'ordre affiché.
function cartesDuPlateau(board) {
  return Array.from((board && board.children) || []).filter((c) => c && c.classList
    && c.classList.contains('card') && typeof c.getAttribute === 'function' && c.getAttribute('data-cle'));
}

// Celles qu'on VOIT : une carte qu'une charge `hidden` a cachée ne compte pas dans les positions.
function cartesVisiblesDuPlateau(board) {
  return cartesDuPlateau(board).filter((c) => !(c.style && c.style.display === 'none'));
}

function ordreDuPlateau(board) { return cartesDuPlateau(board).map((c) => c.getAttribute('data-cle')); }

function mouvementReduit() {
  try {
    return !!(typeof window !== 'undefined' && window.matchMedia
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  } catch (_e) { return false; }
}

function defilementPage() {
  const w = typeof window !== 'undefined' ? window : null;
  return { x: (w && Number(w.scrollX)) || 0, y: (w && Number(w.scrollY)) || 0 };
}

// Montre une carte, au plus près : rien ne défile si on la voit déjà.
function montrerCarte(carte) {
  if (carte && typeof carte.scrollIntoView === 'function') carte.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}

/* Déplace des cartes en les faisant GLISSER vers leur nouvelle place (on
   mesure, on déplace, on rejoue l'écart) — sauf pour qui a demandé moins
   de mouvement, ou sans mesure possible. `montrer` : la carte à faire voir,
   À SA NOUVELLE PLACE — avant que le glissement ne la reporte, un instant,
   là d'où elle vient : mesurée là, elle semblerait visible et filerait hors
   de l'écran. Ce défilement-là ne fait pas glisser les cartes restées en
   place (il se retranche de l'écart) ; celui du navigateur (l'ancrage du
   défilement), si, puisqu'il les a bougées à l'écran. */
function avecGlissement(board, deplacer, montrer) {
  const cartes = cartesVisiblesDuPlateau(board);
  const mesurer = !mouvementReduit() && cartes.length > 0
    && cartes.every((c) => typeof c.getBoundingClientRect === 'function');
  const avant = mesurer ? new Map(cartes.map((c) => [c, c.getBoundingClientRect()])) : null;
  deplacer();
  const d0 = defilementPage();
  if (montrer) montrerCarte(montrer);
  if (!avant) return;
  const d1 = defilementPage();
  const bougees = [];
  for (const c of cartes) {
    const a = avant.get(c);
    const b = c.getBoundingClientRect();
    const dx = a.left - b.left - (d1.x - d0.x);
    const dy = a.top - b.top - (d1.y - d0.y);
    if (!dx && !dy) continue;
    c.style.transition = 'none';
    c.style.transform = `translate(${Math.round(dx)}px, ${Math.round(dy)}px)`;
    bougees.push(c);
  }
  if (!bougees.length) return;
  // Lire une mesure force la mise en page : l'écart se pose avant de s'animer.
  void board.offsetWidth;
  for (const c of bougees) {
    c.style.transition = 'transform .2s cubic-bezier(.2, .7, .2, 1)';
    c.style.transform = '';
  }
  setTimeout(() => { for (const c of bougees) if (!c.style.transform) c.style.transition = ''; }, 260);
}

/* Place `carte` au rang `rang` parmi les cartes VISIBLES (les cachées gardent
   leur place). Le nœud se déplace, jamais cloné. → le rang obtenu. */
function placerCarte(board, carte, rang) {
  const visibles = cartesVisiblesDuPlateau(board);
  const autres = visibles.filter((c) => c !== carte);
  const r = Math.max(0, Math.min(rang, autres.length));
  if (visibles.indexOf(carte) === r) return r;
  let ref = autres[r] || null;
  if (!ref && autres.length) {
    const enfants = Array.from(board.children);
    ref = enfants[enfants.indexOf(autres[autres.length - 1]) + 1] || null;
  }
  board.insertBefore(carte, ref);
  return r;
}

// Remet les cartes du plateau dans `ordre` (celles qu'il ne nomme pas gardent leur ordre, à la suite).
function appliquerOrdre(board, ordre) {
  const cartes = cartesDuPlateau(board);
  if (!cartes.length) return;
  const voulu = clesOrdre(ordre);
  const rang = (c) => { const i = voulu.indexOf(c.getAttribute('data-cle')); return i < 0 ? voulu.length : i; };
  const triees = cartes.slice().sort((a, b) => rang(a) - rang(b) || cartes.indexOf(a) - cartes.indexOf(b));
  if (memeOrdre(triees, cartes)) return;
  const enfants = Array.from(board.children);
  const fin = enfants[enfants.indexOf(cartes[cartes.length - 1]) + 1] || null;
  for (const c of triees) board.insertBefore(c, fin);
}

// La zone de CE plateau (posée par brancherOrdre) : un plateau quitté n'annonce rien sur le suivant.
function annoncerOrdre(etat, texte) {
  if (etat.zone) etat.zone.textContent = texte;
}

function positionOrdre(etat, carte) {
  const visibles = cartesVisiblesDuPlateau(etat.board);
  return `position ${visibles.indexOf(carte) + 1} sur ${visibles.length}`;
}

// Une carte posée le montre un instant (un anneau d'accent qui s'efface).
function marquerPosee(carte) {
  if (!carte || !carte.classList) return;
  carte.classList.remove('posee');
  void carte.offsetWidth;
  carte.classList.add('posee');
  setTimeout(() => { if (carte.classList) carte.classList.remove('posee'); }, 900);
}

// L'ordre a changé : le panneau ouvert dit ce qui est possible pour sa carte.
function majOrdreUi(etat) {
  if (_panneauKpi && etat === _ordreEtat) poserPlace(_panneauKpi.cle);
}

/* Le plateau qu'on range est-il encore celui qu'on regarde ? La page
   ouverte, et SES cartes : une relecture (`rafraichirPage`) re-pose
   #board — le même élément — et emporte la zone d'annonce de l'état. */
function plateauVivant(etat) {
  return _ordreEtat === etat && currentTab === etat.cle && etat.board.isConnected !== false
    && !!etat.zone && etat.zone.parentNode === etat.board;
}

/* Le geste en cours s'interrompt, sans rien écrire : un glisser rend son
   pointeur, sa translation, son défilement (rAF) et la classe du plateau ;
   une saisie au clavier se relâche. Pour un plateau qui s'en va, ou qui
   revient à l'ordre que le serveur a confirmé (un refus). */
function lacherOrdre(etat) {
  const g = etat.glisse;
  etat.glisse = null;
  if (g) {
    oublierEchap(g);
    if (g.image && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(g.image);
    try {
      if (typeof g.poignee.releasePointerCapture === 'function') g.poignee.releasePointerCapture(g.id);
    } catch (_e) { /* déjà relâché */ }
    g.carte.classList.remove('en-deplacement');
    g.carte.style.transform = '';
    marquerCible(etat, null);
  }
  if (etat.board.classList) etat.board.classList.remove('ordre-glisse');
  finirSaisie(etat);
}

/* La page qu'on range s'en va (showTab, une page re-posée : afficherVue,
   un nouveau plateau : brancherOrdre). Une saisie au clavier se pose là où
   elle est — le focus la quitte, comme Tab — tant que le plateau est encore
   là ; un glisser s'annule. L'écriture en cours, elle, va au bout : la
   dernière volonté gagne, sans plus toucher l'écran. */
function quitterOrdre() {
  const etat = _ordreEtat;
  if (!etat) return;
  if (etat.saisie && plateauVivant(etat)) poserAuClavier(etat);
  _ordreEtat = null;
  lacherOrdre(etat);
}

/* Déplace `carte` au rang `rang` (parmi les visibles), en glissant, et rend
   le focus à `focus` — déplacer un nœud le lui fait perdre. Le blur que ce
   déplacement provoque ne pose pas une saisie au clavier (`etat.bouge`). */
function deplacerCarte(etat, carte, rang, focus) {
  etat.bouge = true;
  try {
    // La note d'un refus part avec le geste suivant, DANS le glissement : la grille glisse, elle ne saute pas.
    avecGlissement(etat.board, () => { effacerRefusOrdre(etat.board); placerCarte(etat.board, carte, rang); }, carte);
    if (focus && typeof focus.focus === 'function') focus.focus({ preventScroll: true });
  } finally { etat.bouge = false; }
  alignerLesChiffres(etat.board);
  majOrdreUi(etat);
}

// La file d'écriture d'une cible (son URL), créée au premier usage.
function fileOrdre(url) {
  let f = _filesOrdre.get(url);
  if (!f) {
    f = { enVol: null, voulu: null, connu: null };
    _filesOrdre.set(url, f);
  }
  return f;
}

/* Une page lue AVANT la dernière réponse de sa cible (rouverte pendant
   qu'une écriture volait) se recale sur ce que le serveur a confirmé
   depuis : sa version, ses cartes — le même tableau seulement (son
   numéro : Mon espace recréé repart de la version 1), jamais en arrière
   (une page relue après, ou un autre onglet, en sait plus). → vrai si la
   page avait du retard. */
function recalerCible(f, cible) {
  const c = f && f.connu;
  if (!c || !cible || typeof cible !== 'object' || !Number.isSafeInteger(c.id) || c.id !== cible.id) return false;
  if (!(c.version > (Number.isSafeInteger(cible.version) ? cible.version : 0))) return false;
  cible.version = c.version;
  cible.cartes = c.cartes.slice();
  return true;
}

/* La page OUVERTE sur la même cible que l'écriture qui vient de réussir —
   une autre page que celle du geste : la même, rouverte — montre-t-elle
   l'ordre d'avant ? Elle se recale (sa version : sa prochaine volonté ne
   reçoit pas un 409 pour un ordre qu'elle a elle-même voulu) et, si le
   lecteur n'y range pas déjà, ses cartes rejoignent l'ordre que le serveur
   garde, en glissant — le focus gardé. Un geste en cours, ou sa volonté en
   attente, part après, avec la bonne version, et gagne. */
function recalerPageOuverte(f, ecrivain) {
  const ouvert = _ordreEtat;
  if (!ouvert || ouvert === ecrivain || ouvert.url !== ecrivain.url || !plateauVivant(ouvert)) return;
  if (!recalerCible(f, ouvert.cible)) return;
  if (ouvert.saisie || ouvert.glisse || (f.voulu && f.voulu.etat === ouvert)) return;
  const focus = focusDuPlateau(ouvert);
  ouvert.bouge = true;
  try {
    avecGlissement(ouvert.board, () => appliquerOrdre(ouvert.board, ouvert.cible.cartes));
    rendreFocusOrdre(ouvert.board, focus);
  } finally { ouvert.bouge = false; }
  majOrdreUi(ouvert);
}

/* L'écriture : une à la fois, par cible (`fileOrdre`). La VOLONTÉ se fixe
   quand le geste finit — l'ordre du plateau à cet instant, et la clé de la
   carte qu'on a bougée (`cle`) — : jamais relue plus tard, où le plateau
   peut porter une saisie au clavier pas encore posée, ou une autre page
   (#board est le même élément d'une page à l'autre). Un geste pendant
   qu'une écriture vole remplace la volonté en attente — fût-elle celle
   d'une page quittée depuis : la même page rouverte écrit dans la même
   file ; elle part ensuite, avec la version que la réponse a rendue —
   même si le lecteur a quitté la page : la dernière volonté gagne. Ce qui
   touche l'écran (un refus) ne se fait que sur le plateau encore regardé.
   → la dernière réponse, ou null. */
function enregistrerOrdre(etat, cle) {
  const f = fileOrdre(etat.url);
  if (plateauVivant(etat)) {
    f.voulu = { etat, cartes: ordreDuPlateau(etat.board), cle: typeof cle === 'string' ? cle : null };
    effacerRefusOrdre(etat.board);
  }
  if (f.enVol) return f.enVol;
  f.enVol = (async () => {
    let derniere = null;
    // Au tour suivant : `enVol` est posé AVANT que la boucle ne puisse finir — un ordre inchangé
    // finirait sinon tout de suite, et `enVol`, posé après coup, bloquerait toute écriture suivante.
    await null;
    try {
      while (f.voulu) {
        const voulu = f.voulu;
        const e = voulu.etat;
        f.voulu = null;
        recalerCible(f, e.cible);
        const cartes = ordreAEnvoyer(e.cible.cartes, voulu.cartes);
        if (memeOrdre(cartes, clesOrdre(e.cible.cartes))) continue;
        const r = await ecrireTableaux(e.url, 'PUT', avecVersion({ cartes }, e.cible));
        derniere = r;
        if (r.ok) {
          retenirOrdre(e, r.data, cartes);
          if (Number.isSafeInteger(e.cible.id) && Number.isSafeInteger(e.cible.version)) {
            f.connu = { id: e.cible.id, version: e.cible.version, cartes: e.cible.cartes.slice() };
          }
          recalerPageOuverte(f, e);
          continue;
        }
        /* Un refus : les volontés suivantes de la MÊME page, bâties sur l'ordre refusé, tombent avec
           lui ; celle d'une autre page (la même, rouverte) part encore — elle part de ce qu'elle a lu. */
        if (r.statut === 401 || (f.voulu && f.voulu.etat === e)) f.voulu = null;
        if (r.statut !== 401 && plateauVivant(e)) refuserOrdre(e, r, voulu.cle);
        if (!f.voulu) return r;
      }
      return derniere;
    } finally { f.enVol = null; }
  })();
  return f.enVol;
}

/* Un rangement refusé, sur le plateau encore regardé. Le geste en cours
   s'interrompt et la page revient à l'ordre que le serveur a confirmé — un
   409 la relit (elle avait changé ailleurs). Le focus reste où il était :
   déplacer un nœud le lui fait perdre, le relire le remplace — la poignée
   ou le libellé de sa carte se retrouvent par la clé. Le refus se dit UNE
   fois aux lecteurs d'écran (sous l'en-tête, `role=status` ; la zone
   d'annonce se tait — après un 409, un instant après la relecture, qui a
   recréé la zone) et se voit sur la carte du geste, revenue. */
function refuserOrdre(etat, r, cle) {
  const focus = focusDuPlateau(etat);
  lacherOrdre(etat);
  annoncerOrdre(etat, '');
  if (r.statut === 409) {
    const relue = rafraichirPage();
    const dire = (pose) => {
      if (pose === false || currentTab !== etat.cle) return;
      rendreFocusOrdre(etat.board, focus);
      const carte = noterRefusOrdre(etat.board, cle, ORDRE_CONFLIT_CARTE);
      /* La relecture a recréé la zone qui parle, VIDE : le refus s'y écrit un instant après
         (ORDRE_DIRE_APRES_MS) — posé dans la même tâche, il entrait dans l'arbre d'accessibilité
         avec elle et ne s'annonçait pas. Seulement si c'est encore elle, sur la même page, et
         qu'aucun geste n'a suivi (il a emporté la note de la carte). */
      const zone = document.querySelector('#board .tdb-msg');
      const note = carte ? carte.querySelector('.ordre-refus') : null;
      if (!zone) return;
      setTimeout(() => {
        if (zone.isConnected === false || currentTab !== etat.cle || (note && !note.parentNode)) return;
        zone.textContent = ORDRE_CONFLIT;
        if (zone.classList) zone.classList.add('refus');
      }, ORDRE_DIRE_APRES_MS);
    };
    if (relue && typeof relue.then === 'function') relue.then(dire);
    else dire();
    return;
  }
  /* Tout autre refus : l'ordre d'avant — le dernier que le serveur a confirmé —, son refus tel quel
     sous l'en-tête. La note se pose DANS le glissement : la grille glisse vers sa place, elle ne saute pas. */
  etat.bouge = true;
  try {
    const carte = cle ? cartesDuPlateau(etat.board).find((c) => c.getAttribute('data-cle') === cle) || null : null;
    avecGlissement(etat.board, () => {
      noterRefusOrdre(etat.board, cle, r.message, false);
      appliquerOrdre(etat.board, etat.cible.cartes);
    }, carte);
    rendreFocusOrdre(etat.board, focus);
  } finally { etat.bouge = false; }
  majOrdreUi(etat);
  direTableau(refusOrdre('L’ordre n’a pas été enregistré', r.message), true);
}

/* Ce qui a le focus dans le plateau : l'élément, et de quoi le retrouver
   dans une page relue — la clé de sa carte, et s'il était sur son libellé
   plutôt que sur la poignée. null : ailleurs. */
function focusDuPlateau(etat) {
  const a = typeof document !== 'undefined' ? document.activeElement : null;
  if (!a || a.nodeType !== 1 || typeof etat.board.contains !== 'function' || !etat.board.contains(a)) return null;
  const carte = typeof a.closest === 'function' ? a.closest('.card') : null;
  return { el: a, cle: carte ? carte.getAttribute('data-cle') : null,
    titre: !!(typeof a.closest === 'function' && a.closest('.ck-ouvrir')) };
}

/* Le focus rendu (sans faire défiler) : au même élément s'il est encore là,
   sinon à son pendant relu — pas si le lecteur l'a porté hors du plateau
   entre-temps (pendant la relecture d'un 409). */
function rendreFocusOrdre(board, f) {
  if (!f) return;
  const actif = document.activeElement;
  if (actif && actif !== document.body && !board.contains(actif)) return;
  let el = f.el && f.el.isConnected !== false && board.contains(f.el) ? f.el : null;
  if (!el && f.cle) {
    const carte = cartesDuPlateau(board).find((c) => c.getAttribute('data-cle') === f.cle);
    el = carte ? (f.titre ? carte.querySelector('.ck-ouvrir')
      : carte.querySelector('.ck-poignee') || carte.querySelector('.ck-ouvrir')) : null;
  }
  if (el && typeof el.focus === 'function' && document.activeElement !== el) el.focus({ preventScroll: true });
}

/* Le refus se voit là où le geste a eu lieu : une note sur la carte
   revenue — du texte, pas une zone `aria-live` : le message de l'en-tête
   parle, une fois — et un anneau qui s'efface ; la carte vient dans la
   fenêtre, au plus près (`montrer` false : l'appelant la montre, à sa
   place). La note reste jusqu'au geste suivant, qui l'emporte dans son
   glissement : retirée seule au bout de quelques secondes, elle faisait
   remonter d'un coup toute la grille sous le pointeur — et bouger les
   cibles d'un glisser entamé entre-temps. Le message de l'en-tête reste.
   Le panneau ouvert sur cette carte le dit aussi : sur un téléphone, il
   cache la page. → la carte notée, ou null. */
function noterRefusOrdre(board, cle, raison, montrer) {
  effacerRefusOrdre(board);
  const carte = cle ? cartesDuPlateau(board).find((c) => c.getAttribute('data-cle') === cle) : null;
  if (!carte) return null;
  const note = document.createElement('p');
  note.className = 'ordre-refus';
  note.textContent = refusOrdre('Déplacement non enregistré', raison);
  const tete = carte.querySelector('.ck-tete');
  if (tete && tete.parentNode === carte) tete.insertAdjacentElement('afterend', note);
  else carte.insertBefore(note, carte.firstChild || null);
  carte.classList.add('refusee');
  direPlace(cle, note.textContent);
  if (montrer !== false) montrerCarte(carte);
  /* L'anneau, lui, s'en va après son animation (sans effet sur la mise en page) : une carte
     déplacée garderait sinon la classe — et rejouerait l'anneau rouge à chaque déplacement du
     nœud. Seulement si c'est encore sa note : une note plus récente garde son anneau. */
  setTimeout(() => {
    if (note.parentNode && carte.classList) carte.classList.remove('refusee');
  }, 1500);
  return carte;
}

function effacerRefusOrdre(board) {
  for (const n of board.querySelectorAll('.ordre-refus')) n.remove();
  for (const c of board.querySelectorAll('.card.refusee')) c.classList.remove('refusee');
  direPlace('', '');
}

/* Le serveur a rangé : ce qu'il rend devient la vérité de la page — ses
   cartes visibles, sa version (la suivante part avec elle) ; Mon espace,
   les libellés de la page aussi. Jamais `retenirTableau` pour Mon espace :
   il n'entre pas dans la liste « Tableaux ». */
function retenirOrdre(etat, data, envoyees) {
  const D = data && typeof data === 'object' ? data : {};
  const servi = D.espace && typeof D.espace === 'object' ? D.espace
    : (D.tableau && typeof D.tableau === 'object' ? D.tableau : null);
  const cartes = servi && Array.isArray(servi.cartes) ? clesOrdre(servi.cartes) : envoyees;
  etat.cible.cartes = cartes;
  if (servi && Number.isSafeInteger(servi.version) && servi.version > 0) etat.cible.version = servi.version;
  if (etat.cle === 'espace') retenirEspace({ cartes });
  // Un refus affiché plus tôt ne vaut plus — sur CETTE page seulement.
  const msg = plateauVivant(etat) ? document.querySelector('#board .tdb-msg') : null;
  if (msg && msg.classList && msg.classList.contains('refus')) direTableau('', false);
}

/* ── Le clavier ── */
function saisirAuClavier(etat, carte, poignee) {
  if (etat.saisie) poserAuClavier(etat);
  etat.saisie = { carte, poignee, avant: ordreDuPlateau(etat.board) };
  carte.classList.add('saisie');
  poignee.setAttribute('aria-pressed', 'true');
  annoncerOrdre(etat, `« ${titreOrdre(carte.getAttribute('data-cle'))} » saisie, ${positionOrdre(etat, carte)}. `
    + 'Les flèches la déplacent, Entrée la pose, Échap annule.');
}

function finirSaisie(etat) {
  const s = etat.saisie;
  etat.saisie = null;
  if (!s) return null;
  s.carte.classList.remove('saisie');
  s.poignee.setAttribute('aria-pressed', 'false');
  return s;
}

function poserAuClavier(etat) {
  const s = finirSaisie(etat);
  if (!s) return null;
  annoncerOrdre(etat, `« ${titreOrdre(s.carte.getAttribute('data-cle'))} » posée, ${positionOrdre(etat, s.carte)}.`);
  if (memeOrdre(s.avant, ordreDuPlateau(etat.board))) return null;
  marquerPosee(s.carte);
  return enregistrerOrdre(etat, s.carte.getAttribute('data-cle'));
}

function annulerAuClavier(etat) {
  const s = finirSaisie(etat);
  if (!s) return;
  etat.bouge = true;
  try {
    avecGlissement(etat.board, () => appliquerOrdre(etat.board, s.avant), s.carte);
    if (typeof s.poignee.focus === 'function') s.poignee.focus({ preventScroll: true });
  } finally { etat.bouge = false; }
  majOrdreUi(etat);
  annoncerOrdre(etat, `Déplacement annulé : « ${titreOrdre(s.carte.getAttribute('data-cle'))} » revient en `
    + `${positionOrdre(etat, s.carte)}.`);
}

const TOUCHES_SAISIR = new Set([' ', 'Spacebar', 'Enter']);

function clavierPoignee(etat, poignee, ev) {
  const touche = ev && ev.key;
  const stop = () => { if (typeof ev.preventDefault === 'function') ev.preventDefault(); };
  if (etat.glisse && (touche === 'Escape' || touche === 'Esc')) { stop(); finirGlisse(etat, null, true); return; }
  const carte = poignee.closest('.card');
  if (!carte) return;
  const saisie = etat.saisie && etat.saisie.carte === carte;
  if (!saisie) {
    if (TOUCHES_SAISIR.has(touche)) { stop(); saisirAuClavier(etat, carte, poignee); }
    return;
  }
  if (TOUCHES_SAISIR.has(touche)) { stop(); poserAuClavier(etat); return; }
  if (touche === 'Escape' || touche === 'Esc') {
    stop();
    if (typeof ev.stopPropagation === 'function') ev.stopPropagation();
    annulerAuClavier(etat);
    return;
  }
  if (touche === 'Tab') { poserAuClavier(etat); return; }
  const visibles = cartesVisiblesDuPlateau(etat.board);
  const i = visibles.indexOf(carte);
  let rang = null;
  if (touche === 'ArrowUp' || touche === 'ArrowLeft') rang = i - 1;
  else if (touche === 'ArrowDown' || touche === 'ArrowRight') rang = i + 1;
  else if (touche === 'Home') rang = 0;
  else if (touche === 'End') rang = visibles.length - 1;
  if (rang === null) return;
  stop();
  rang = Math.max(0, Math.min(rang, visibles.length - 1));
  if (rang !== i) deplacerCarte(etat, carte, rang, poignee);
  annoncerOrdre(etat, `« ${titreOrdre(carte.getAttribute('data-cle'))} » : ${positionOrdre(etat, carte)}.`);
}

/* ── La souris et le doigt (pointer events) ──
   Un appui sur la poignée ne devient un glisser qu'au-delà de quelques
   pixels ; la carte suit alors le pointeur (une translation : la grille ne
   bouge pas tant qu'on n'a pas posé), un repère dit où elle ira — avant ou
   après la carte la plus proche, sur le côté quand les cartes partagent la
   ligne —, la page défile près des bords. Posée, elle glisse à sa place ;
   Échap ou un pointeur perdu l'annule. */
function cibleDuGlisse(etat, x, y) {
  const g = etat.glisse;
  const visibles = cartesVisiblesDuPlateau(etat.board);
  const autres = visibles.filter((c) => c !== g.carte);
  let proche = null;
  let distance = Infinity;
  for (const c of autres) {
    const r = c.getBoundingClientRect();
    const dx = Math.max(r.left - x, 0, x - r.right);
    const dy = Math.max(r.top - y, 0, y - r.bottom);
    const d = dx * dx + dy * dy;
    if (d < distance) { distance = d; proche = c; }
    if (!d) break;
  }
  if (!proche) return null;
  const r = proche.getBoundingClientRect();
  const largeur = typeof etat.board.getBoundingClientRect === 'function' ? etat.board.getBoundingClientRect().width : 0;
  const cote = largeur > 0 && r.width < largeur * 0.75;
  const apres = cote ? x > r.left + r.width / 2 : y > r.top + r.height / 2;
  const rang = autres.indexOf(proche) + (apres ? 1 : 0);
  // Poser là ne changerait rien : pas de repère.
  if (rang === visibles.indexOf(g.carte)) return { rang, carte: null };
  return { rang, carte: proche, apres, cote };
}

function marquerCible(etat, cible) {
  for (const c of etat.board.querySelectorAll('.cible-avant, .cible-apres')) {
    c.classList.remove('cible-avant');
    c.classList.remove('cible-apres');
    c.classList.remove('cible-cote');
  }
  if (!cible || !cible.carte) return;
  cible.carte.classList.add(cible.apres ? 'cible-apres' : 'cible-avant');
  if (cible.cote) cible.carte.classList.add('cible-cote');
}

/* La carte suit le pointeur À L'ÉCRAN : le défilement de la page depuis
   l'appui — vertical (près des bords), ou horizontal (un pavé tactile,
   Maj + molette) — se rajoute à la translation. */
function suivreGlisse(etat) {
  const g = etat.glisse;
  if (!g || !g.actif) return;
  const d = defilementPage();
  const dx = g.x - g.x0 + (d.x - g.defile0.x);
  const dy = g.y - g.y0 + (d.y - g.defile0.y);
  g.carte.style.transform = `translate(${Math.round(dx)}px, ${Math.round(dy)}px)`;
  g.cible = cibleDuGlisse(etat, g.x, g.y);
  marquerCible(etat, g.cible);
}

// Près du haut ou du bas de la fenêtre, la page défile — d'autant plus vite qu'on s'approche du bord.
function defilerPendantGlisse(etat) {
  const g = etat.glisse;
  if (!g) return;
  g.image = 0;
  // Le plateau re-posé sous le pointeur (une relecture, l'historique) : le glisser s'arrête là.
  if (!plateauVivant(etat) || g.poignee.isConnected === false) { lacherOrdre(etat); return; }
  if (!g.actif || typeof window === 'undefined' || typeof window.scrollBy !== 'function') return;
  const h = window.innerHeight || 0;
  const zone = 72;
  let v = 0;
  if (g.y < zone) v = -Math.ceil((zone - g.y) / 4);
  else if (h && g.y > h - zone) v = Math.ceil((g.y - (h - zone)) / 4);
  if (!v) return;
  window.scrollBy(0, v);
  suivreGlisse(etat);
  if (typeof requestAnimationFrame === 'function') g.image = requestAnimationFrame(() => defilerPendantGlisse(etat));
}

function commencerGlisse(etat, poignee, ev) {
  if (!ev || (ev.pointerType === 'mouse' && ev.button !== 0) || ev.isPrimary === false) return;
  const carte = poignee.closest('.card');
  if (!carte || typeof carte.getBoundingClientRect !== 'function') return;
  if (etat.saisie) poserAuClavier(etat);
  /* La poignée garde le pointeur ; ni sélection de texte ni défilement (style : `user-select`,
     `touch-action`). Le focus reste celui du navigateur — jamais posé par script sur un appui :
     l'anneau d'accent est celui du clavier. */
  etat.glisse = { carte, poignee, id: ev.pointerId, x0: ev.clientX, y0: ev.clientY, x: ev.clientX, y: ev.clientY,
    defile0: defilementPage(), actif: false, cible: null, image: 0 };
  try { if (typeof poignee.setPointerCapture === 'function') poignee.setPointerCapture(ev.pointerId); } catch (_e) { /* rien à capturer */ }
}

function poursuivreGlisse(etat, ev) {
  const g = etat.glisse;
  if (!g || !ev || (g.id !== undefined && ev.pointerId !== g.id)) return;
  g.x = ev.clientX;
  g.y = ev.clientY;
  if (!g.actif) {
    if (Math.hypot(g.x - g.x0, g.y - g.y0) < ORDRE_SEUIL_PX) return;
    g.actif = true;
    fermerPopovers();
    ecouterEchap(etat, g);
    g.carte.classList.add('en-deplacement');
    etat.board.classList.add('ordre-glisse');
    annoncerOrdre(etat, `« ${titreOrdre(g.carte.getAttribute('data-cle'))} » saisie, ${positionOrdre(etat, g.carte)}.`);
  }
  suivreGlisse(etat);
  if (!g.image) defilerPendantGlisse(etat);
}

/* Échap annule un glisser OÙ QUE SOIT LE FOCUS : un appui ne le pose pas par
   script, et Safari — comme Firefox sous macOS — ne focalise pas un bouton
   cliqué ; lu sur la seule poignée, Échap n'annulait rien chez eux. Un
   écouteur du document, en capture, le temps du glisser actif : il prend la
   touche avant tout autre (une fenêtre, la présentation ne se ferment pas
   avec), puis s'en va (`oublierEchap`, au dépôt comme à l'abandon). */
function ecouterEchap(etat, g) {
  if (typeof document === 'undefined' || typeof document.addEventListener !== 'function') return;
  g.echap = (ev) => {
    if (!ev || (ev.key !== 'Escape' && ev.key !== 'Esc') || etat.glisse !== g) return;
    if (typeof ev.preventDefault === 'function') ev.preventDefault();
    if (typeof ev.stopPropagation === 'function') ev.stopPropagation();
    finirGlisse(etat, null, true);
  };
  document.addEventListener('keydown', g.echap, true);
}

function oublierEchap(g) {
  if (!g || !g.echap) return;
  if (typeof document !== 'undefined' && typeof document.removeEventListener === 'function') {
    document.removeEventListener('keydown', g.echap, true);
  }
  g.echap = null;
}

function finirGlisse(etat, ev, annule) {
  const g = etat.glisse;
  if (!g || (ev && g.id !== undefined && ev.pointerId !== undefined && ev.pointerId !== g.id)) return null;
  etat.glisse = null;
  oublierEchap(g);
  if (g.image && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(g.image);
  try {
    if (typeof g.poignee.releasePointerCapture === 'function') g.poignee.releasePointerCapture(g.id);
  } catch (_e) { /* déjà relâché */ }
  marquerCible(etat, null);
  etat.board.classList.remove('ordre-glisse');
  if (!g.actif) return null;
  const cible = annule ? null : g.cible;
  const bouge = cible && cible.carte;
  // Déplacer le nœud fait perdre le focus : rendu à la poignée — seulement si elle l'avait.
  const focus = typeof document !== 'undefined' && document.activeElement === g.poignee;
  etat.bouge = true;
  try {
    avecGlissement(etat.board, () => {
      g.carte.classList.remove('en-deplacement');
      g.carte.style.transform = '';
      // La note d'un refus part avec ce geste, dans le glissement — jamais pendant le glisser : ses cibles ne bougent pas.
      if (bouge) effacerRefusOrdre(etat.board);
      if (bouge) placerCarte(etat.board, g.carte, cible.rang);
    });
    if (focus && document.activeElement !== g.poignee && typeof g.poignee.focus === 'function') {
      g.poignee.focus({ preventScroll: true });
    }
  } finally { etat.bouge = false; }
  const titre = titreOrdre(g.carte.getAttribute('data-cle'));
  if (!bouge) {
    annoncerOrdre(etat, annule ? `Déplacement annulé : « ${titre} » reste en ${positionOrdre(etat, g.carte)}.`
      : `« ${titre} » reste en ${positionOrdre(etat, g.carte)}.`);
    return null;
  }
  majOrdreUi(etat);
  marquerPosee(g.carte);
  annoncerOrdre(etat, `« ${titre} » posée, ${positionOrdre(etat, g.carte)}.`);
  return enregistrerOrdre(etat, g.carte.getAttribute('data-cle'));
}

/* ── Depuis le panneau du chiffre ── */
// `quoi` : monter, descendre, premier, dernier. null : la carte y est déjà.
function rangerCarte(etat, cle, quoi) {
  const visibles = cartesVisiblesDuPlateau(etat.board);
  const i = visibles.findIndex((c) => c.getAttribute('data-cle') === cle);
  const rang = { monter: i - 1, descendre: i + 1, premier: 0, dernier: visibles.length - 1 }[quoi];
  if (i < 0 || !Number.isInteger(rang) || rang < 0 || rang >= visibles.length || rang === i) return null;
  const carte = visibles[i];
  deplacerCarte(etat, carte, rang, null);
  marquerPosee(carte);
  annoncerOrdre(etat, `« ${titreOrdre(cle)} » : ${positionOrdre(etat, carte)}.`);
  return enregistrerOrdre(etat, cle);
}

/* « Sa place », dans le panneau d'une carte qui se range : où elle est, et
   où l'envoyer. On ne monte pas la première, on ne descend pas la dernière :
   le bouton le dit sans perdre le focus (`aria-disabled`). */
const PLACES = [['monter', 'Monter'], ['descendre', 'Descendre'], ['premier', 'En premier'], ['dernier', 'En dernier']];
function poserPlace(cle) {
  const bloc = $('#bloc-place');
  if (!bloc) return;
  const etat = _ordreEtat && plateauVivant(_ordreEtat) ? _ordreEtat : null;
  const visibles = etat ? cartesVisiblesDuPlateau(etat.board) : [];
  const i = visibles.findIndex((c) => c.getAttribute('data-cle') === cle);
  if (i < 0) { poserPartieKpi('bloc-place', ''); return; }
  if (bloc.hidden || !bloc.querySelector('[data-place]')) {
    poserPartieKpi('bloc-place', `${titreKpi('Sa place', '<span class="pk-doux" id="kpi-place-dit"></span>')}
      <div class="pk-actions">${PLACES.map(([quoi, nom]) =>
    `<button type="button" class="btn" data-place="${quoi}">${nom}</button>`).join('')}</div>
      <p class="kpi-retrait-msg refus" id="kpi-place-msg" hidden></p>`);
  }
  const dit = $('#kpi-place-dit');
  if (dit) dit.textContent = `Carte ${i + 1} sur ${visibles.length}`;
  bloc.querySelectorAll('[data-place]').forEach((b) => {
    const quoi = b.getAttribute('data-place');
    const non = ['monter', 'premier'].includes(quoi) ? i === 0 : i === visibles.length - 1;
    if (non) b.setAttribute('aria-disabled', 'true');
    else b.removeAttribute('aria-disabled');
    b.onclick = () => rangerCarte(etat, cle, quoi);
  });
}

// Un rangement refusé, dans le panneau ouvert sur cette carte. Du texte seul : l'en-tête de la page l'annonce déjà.
function direPlace(cle, refus) {
  const msg = $('#kpi-place-msg');
  if (!msg) return;
  msg.textContent = _panneauKpi && _panneauKpi.cle === cle ? refus : '';
  msg.hidden = !msg.textContent;
}

/* Branche le rangement sur un plateau posé (poserPlateau) : l'aide que les
   poignées citent (`aria-describedby`), la zone qui annonce, et les gestes
   — posés en propriétés (`onX`), la convention du dépôt. → l'état. */
function brancherOrdre(board, offert) {
  // Le plateau d'avant ne garde rien d'accroché (un glisser, son défilement, la classe de #board).
  quitterOrdre();
  const etat = { board, cle: offert.cle, url: offert.url, cible: offert.cible, saisie: null, glisse: null,
    bouge: false, zone: null };
  _ordreEtat = etat;
  // Lue pendant qu'une écriture de cette cible répondait : la page se pose dans l'ordre que le serveur a confirmé depuis.
  if (recalerCible(fileOrdre(etat.url), etat.cible)) appliquerOrdre(board, etat.cible.cartes);
  if (!board.querySelector('#ordre-aide')) {
    const aide = document.createElement('p');
    aide.id = 'ordre-aide';
    aide.className = 'ordre-aide';
    aide.hidden = true;
    aide.textContent = ORDRE_AIDE;
    board.appendChild(aide);
  }
  if (!board.querySelector('.ordre-annonce')) {
    const zone = document.createElement('p');
    zone.className = 'ordre-annonce';
    zone.setAttribute('role', 'status');
    zone.setAttribute('aria-live', 'polite');
    board.appendChild(zone);
  }
  etat.zone = board.querySelector('.ordre-annonce');
  for (const p of board.querySelectorAll('.ck-poignee')) {
    p.onkeydown = (ev) => clavierPoignee(etat, p, ev);
    // Espace et Entrée sont pris au keydown : le clic qu'ils produiraient au relâché n'arrive pas.
    p.onkeyup = (ev) => {
      if (ev && TOUCHES_SAISIR.has(ev.key) && typeof ev.preventDefault === 'function') ev.preventDefault();
    };
    /* Un clic qui ne vient pas d'un pointeur (`detail` 0 : un lecteur d'écran en mode navigation,
       VoiceOver, une commande vocale) saisit la carte, ou la pose ; le pointeur a son propre geste. */
    p.onclick = (ev) => {
      if (!ev || ev.detail !== 0) return;
      const carte = p.closest('.card');
      if (!carte) return;
      if (etat.saisie && etat.saisie.carte === carte) poserAuClavier(etat);
      else saisirAuClavier(etat, carte, p);
    };
    // Le focus quitte une carte saisie au clavier (Tab, un clic ailleurs) : elle se pose là où elle est.
    p.onblur = () => { if (etat.saisie && etat.saisie.poignee === p && !etat.bouge) poserAuClavier(etat); };
    p.onpointerdown = (ev) => commencerGlisse(etat, p, ev);
    p.onpointermove = (ev) => poursuivreGlisse(etat, ev);
    p.onpointerup = (ev) => finirGlisse(etat, ev, false);
    p.onpointercancel = (ev) => finirGlisse(etat, ev, true);
    // Le pointeur perdu sans avoir été relâché (une fenêtre qui prend la main) : on annule.
    p.onlostpointercapture = (ev) => { if (etat.glisse && etat.glisse.poignee === p) finirGlisse(etat, ev, true); };
  }
  majOrdreUi(etat);
  return etat;
}

/* Les gestes de l'en-tête (`data-tdb-geste`) : `t` le tableau ouvert (lu
   par lireTableau), `T` la charge de /api/tableaux (lireTableaux). */
function gesteTableau(geste, t, T, bouton) {
  if (geste === 'partager-espace') return ouvrirPartage(T);
  if (geste === 'retirer-masquees') return retirerMasquees(t, T, bouton);
  if (!t) return null;
  if (geste === 'renommer') return ouvrirRenommer(t);
  if (geste === 'partager') return changerPortee(t, 'partage', bouton);
  if (geste === 'personnel') return changerPortee(t, 'personnel', bouton);
  if (geste === 'officiel') return ouvrirOfficiel(t, T);
  if (geste === 'supprimer') return supprimerTableau(t, bouton);
  return null;
}

// Le formulaire d'une fenêtre, et ce qu'il dit.
function formDialogue(titre, html, envoyer) {
  const body = ouvrirDialogue(titre);
  body.innerHTML = html;
  const form = body.querySelector('form');
  if (!form) return null;
  form.onsubmit = (ev) => {
    if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
    return envoyer(form);
  };
  return form;
}

async function soumettreDialogue(form, requete, reussi) {
  const msg = form.querySelector('.form-msg');
  const bouton = form.querySelector('.tdb-envoyer');
  if (bouton) bouton.disabled = true;
  if (msg) msg.textContent = '';
  const r = await requete();
  if (bouton) bouton.disabled = false;
  if (!r.ok) { if (msg) msg.textContent = r.message; return r; }
  fermerDialogue();
  reussi(r);
  return r;
}

function direForm(form, texte) {
  const msg = form.querySelector('.form-msg');
  if (msg) msg.textContent = texte;
  return { ok: false, message: texte };
}

/* « Partager comme tableau » : un tableau NEUF, des cartes de Mon espace
   que le lecteur voit, dans leur ordre ; Mon espace ne change pas. La
   portée : partagé (le geste le dit) ou personnel. */
function ouvrirPartage(T) {
  const E = T && T.espace ? T.espace : { cartes: cartesEspace(), masquees: 0 };
  return formDialogue('Partager comme tableau', htmlFormPartage(E), (form) => {
    const titre = valeurChamp(form, 'titre').trim();
    if (!titre) return direForm(form, 'Donnez-lui un titre : ce que ces cartes disent ensemble.');
    if (!E.cartes.length) return direForm(form, 'Mon espace est vide : épinglez d’abord les cartes à réunir.');
    const portee = valeurChamp(form, 'portee') === 'personnel' ? 'personnel' : 'partage';
    return soumettreDialogue(form, () => ecrireTableaux('/api/tableaux', 'POST', { titre, cartes: E.cartes, portee }),
      (r) => {
        const t = retenirTableau(r.data.tableau);
        // Sans le tableau dans la réponse, la page se relit : la liste relue le montrera.
        if (t) allerVers(cleDeTableau(t.id));
        else rafraichirPage();
      });
  });
}

function ouvrirRenommer(t) {
  return formDialogue('Renommer le tableau', htmlFormRenommer(t), (form) => {
    const titre = valeurChamp(form, 'titre').trim();
    if (!titre) return direForm(form, 'Donnez un titre au tableau.');
    return soumettreDialogue(form, () => ecrireTableaux(`/api/tableaux/${t.id}`, 'PUT', avecVersion({ titre }, t)), (r) => {
      retenirTableau(r.data.tableau);
      rafraichirPage();
    });
  });
}

// Les cartes non validées qui retiennent un tableau, par leur titre, et comment les faire valider.
function direNonValidees(cles) {
  const une = cles.length === 1;
  const sql = cles.filter((c) => c.startsWith('sql_')).length;
  const la = une ? 'la' : 'les';
  return `${une ? 'Cette carte n’est pas validée' : 'Ces cartes ne sont pas validées'} : ${
    cles.map(titreCarte).join(', ')}. Retirez-${la}, ou faites-${la} valider avec un chiffre connu, qui ne vient pas ${
    une ? 'd’elle' : 'd’elles'}.${sql ? ' Pour un KPI en SQL, le responsable de la BI clique sur « Valider ce '
    + 'chiffre ».' : ''}${sql < cles.length ? ` ${sql ? 'Pour les autres, voyez' : 'Voyez'} avec la personne `
    + 'qui maintient l’installation.' : ''}`;
}

/* « Rendre officiel » : pour toute l'entreprise (`domaine` null), par le
   responsable de la BI, ou pour un domaine, sous un mandat ; toutes les
   cartes validées — le serveur le vérifie, sur la version que la page a lue
   (rien ne s'engage sur un tableau changé depuis : 409). Refusé (422), son
   message dit les cartes non validées ; la fenêtre les nomme par leur titre
   quand la page les montre toutes, et ajoute sinon les titres de celles
   qu'elle montre. */
function ouvrirOfficiel(t, T) {
  return formDialogue('Rendre officiel', htmlFormOfficiel(t, T), async (form) => {
    const domaine = valeurChamp(form, 'domaine').trim();
    const r = await soumettreDialogue(form, () => ecrireTableaux(`/api/tableaux/${t.id}/officiel`, 'POST',
      avecVersion({ domaine: domaine === '*' ? null : domaine }, t)),
      (ok) => {
        retenirTableau(ok.data.tableau);
        rafraichirPage();
      });
    const vues = r.ok ? [] : r.cles.filter((c) => t.cartes.includes(c));
    if (vues.length) direForm(form, vues.length === r.cles.length && !t.masquees ? direNonValidees(vues)
      : `${r.message} — sur ce tableau : ${vues.map(titreCarte).join(', ')}.`);
    return r;
  });
}

async function changerPortee(t, portee, bouton) {
  const question = portee === 'partage'
    ? `Partager « ${t.titre} » ? Tout le monde pourra l’ouvrir ; chacun n’y verra que les cartes auxquelles il `
      + 'a accès. '
      + TITRE_LU_DE_TOUS
    : `Rendre « ${t.titre} » personnel ? Vous serez seul à le voir : il disparaît chez les autres.`;
  if (!demander(question)) return null;
  if (bouton) bouton.disabled = true;
  const r = await ecrireTableaux(`/api/tableaux/${t.id}`, 'PUT', avecVersion({ portee }, t));
  if (bouton) bouton.disabled = false;
  if (!r.ok) { direTableau(r.message, true); return r; }
  retenirTableau(r.data.tableau);
  rafraichirPage();
  return r;
}

async function supprimerTableau(t, bouton) {
  const question = t.portee === 'personnel'
    ? `Supprimer « ${t.titre} » ? Ses cartes, elles, ne changent pas.`
    : `Supprimer « ${t.titre} » pour tous ceux qui le voient ? Ses cartes, elles, ne changent pas.`;
  if (!demander(question)) return null;
  if (bouton) bouton.disabled = true;
  const r = await ecrireTableaux(`/api/tableaux/${t.id}`, 'DELETE');
  if (bouton) bouton.disabled = false;
  if (!r.ok) { direTableau(r.message, true); return r; }
  oublierTableau(t.id);
  const suite = vueActive('espace') ? 'espace' : (((META && META.tabs) || [])[0] || {}).key;
  if (suite) allerVers(suite);
  else rafraichirPage();
  return r;
}

/* « Retirer de ce tableau » (le panneau d'un chiffre ouvert d'un tableau que
   le lecteur peut modifier) : les cartes qu'il voit, moins celle-ci — le
   serveur garde celles qu'il ne voit pas. Pas tant que la mesure de ses
   droits est indisponible : la page ne voit pas tout. */
async function retirerDuTableau(t, cle, bouton) {
  if (!t || !t.modifiable || t.mesureIndisponible || !cle || !Array.isArray(t.cartes)) return null;
  const pourTous = t.portee === 'personnel' ? '' : ' pour tous ceux qui le voient';
  if (!demander(`Retirer « ${titreCarte(cle)} » de « ${t.titre} »${pourTous} ? La carte, elle, ne change pas.`)) return null;
  if (bouton) bouton.disabled = true;
  const r = await ecrireTableaux(`/api/tableaux/${t.id}`, 'PUT',
    avecVersion({ cartes: t.cartes.filter((c) => c !== cle) }, t));
  if (bouton) bouton.disabled = false;
  if (!r.ok) { direTableau(r.message, true); return r; }
  retenirTableau(r.data.tableau);
  rafraichirPage();
  return r;
}

function poserRetraitTableau(P) {
  const b = $('#kpi-retirer-tableau');
  if (!b) return;
  const t = P.tableau;
  b.hidden = !(t && t.modifiable && !t.mesureIndisponible);
  b.disabled = false;
  b.onclick = async () => {
    const r = await retirerDuTableau(t, P.cle, b);
    if (!r || _panneauKpi !== P) return;
    if (r.ok) { fermerFenetreKpi(false); return; }
    const msg = $('#kpi-retrait-msg');
    if (!msg) return;
    msg.textContent = r.message;
    msg.hidden = false;
    msg.className = 'kpi-retrait-msg refus';
  };
}

/* « Retirer les N cartes que vous ne voyez pas » — sur un tableau que le
   lecteur modifie (`t`), ou sur Mon espace (`t` null : celui de `T`). Ces
   cartes, il ne peut ni les nommer ni les garder : elles QUITTENT le
   tableau, pour tous ceux qui le voient. Le corps ne dit que
   `retirer_masquees` (et la `version` lue) : le serveur garde celles que le
   lecteur voit, dans l'ordre, et ne retire que sur un « non » sûr — son
   refus s'affiche tel quel. Rien ne part tant que la mesure des droits est
   indisponible. La page se relit ensuite. */
async function retirerMasquees(t, T, bouton) {
  const E = !t && T && T.espace ? T.espace : null;
  const cible = t || E;
  const n = cible ? Math.max(0, Number(cible.masquees) || 0) : 0;
  if (!cible || !(cible.id > 0) || !n || cible.mesureIndisponible || (t && !t.modifiable)) return null;
  const une = n === 1;
  const quoi = une ? 'la carte que vous ne voyez pas' : `les ${n} cartes que vous ne voyez pas`;
  const de = E ? 'Mon espace' : `« ${t.titre} »`;
  // Pour tous ceux qui le lisent — sauf Mon espace et un tableau personnel : son lecteur, c'est lui.
  const ou = E ? 'Mon espace' : `ce tableau${t.portee === 'personnel' ? '' : ' pour tous ceux qui le voient'}`;
  const question = `Retirer ${quoi} de ${de} ? ${une ? 'Elle quitte' : 'Elles quittent'} ${ou} ; vous ne pouvez pas `
    + `savoir ${une ? 'laquelle c’est' : 'lesquelles ce sont'}.`;
  if (!demander(question)) return null;
  if (bouton) bouton.disabled = true;
  const r = await ecrireTableaux(`/api/tableaux/${cible.id}`, 'PUT', avecVersion({ retirer_masquees: true }, cible));
  if (bouton) bouton.disabled = false;
  if (!r.ok) { direTableau(r.message, true); return r; }
  // Mon espace n'entre pas dans la liste des tableaux : la page relue le suit.
  if (t) retenirTableau(r.data.tableau);
  rafraichirPage();
  return r;
}

/* ═══════════════════════════════════════════════════════════════════════
   LES DONNÉES — ce que veulent dire les tables et leurs champs

   Une PAGE du châssis (`#donnees`), que le menu du compte ouvre à qui fait
   évoluer la BI, et à un superadmin (`vues.donnees`). Le serveur juge tout,
   sous le profil du compte (`/api/donnees`) ; un superadmin qui n'est pas
   responsable de la BI lit seulement (`modifiable`). La liste des tables,
   puis une table et ses champs (`#donnees/<schema.table>`) : une ligne par
   objet, réglée dans une fenêtre qui n'envoie que ce qui a changé. Un lien
   et un champ calculé naissent chez Claude : ici ils se lisent, se
   reprennent d'une version, et se retirent. Une TABLE CALCULÉE naît aussi
   chez Claude : ici elle dit sa requête, sa dernière reconstruction et ce qui
   la lit ; elle revient à une version passée, se retire, se remet en service.
   Celle qu'un profil lirait sans lire tout ce dont elle vient attend l'accord
   d'un superadmin dans « Demandes ». Les noms, les descriptions, les formules,
   les requêtes et les noms de colonnes viennent de la base : tout s'échappe.
   ═══════════════════════════════════════════════════════════════════════ */
let _seqDonnees = 0;
// Ce que la prochaine lecture de la page dit, sous son titre : `{ texte, refus }`.
let _ditDonnees = null;

// La table qu'une adresse désigne (`#donnees/<table>`, encodée), et le lien vers elle.
function tableDeLAdresse(sous) {
  try { return decodeURIComponent(sous || ''); } catch (_e) { return String(sous || ''); }
}
function ouvrirDonnees(table) { ouvrirPageReservee('donnees', table ? encodeURIComponent(table) : ''); }
function routeDonnees(table) { return `/api/donnees/${encodeURIComponent(table)}`; }

// Une table, un champ ou une version servis, lus avec leurs défauts : une charge difforme ne casse rien.
function lireDonnee(d) {
  const D = vueObjet(d);
  const t = (cle) => (typeof D[cle] === 'string' ? D[cle] : '');
  return { table: t('table'), champ: t('champ'), type: t('type'), nom: t('nom'), description: t('description'),
    lien: t('lien'), lienNom: t('lien_nom'), formule: t('formule'), par: t('par'), le: t('le'),
    masque: D.masque === true, combien: Number.isInteger(D.champs) ? D.champs : 0,
    calculee: D.calculee === true, erreur: t('erreur') };
}

// Une table calculée servie — en place, en attente d'un accord, retirée —, ou une de ses versions, lue de même.
function lireCalculee(d) {
  const D = vueObjet(d);
  const t = (cle) => (typeof D[cle] === 'string' ? D[cle] : '');
  const noms = (l) => vueTableau(l).filter((x) => typeof x === 'string').join(', ');
  return { id: [D.id, D.version].find(Number.isInteger) || 0, table: t('table'), titre: t('titre') || t('table'),
    description: t('description'), requete: t('requete'), par: t('par'), le: t('le'), autoriseePar: t('autorisee_par'),
    autoriseePour: noms(D.autorisee_pour), refusee: D.refusee === true, champs: noms(D.champs), erreur: t('erreur'),
    retiree: D.retiree === true, sansDroit: D.auteur_sans_droit === true, aMoi: D.a_moi === true,
    decidable: D.decidable === true,
    retirable: D.retirable === true, enPlace: D.en_place !== false,
    construiteLe: t('construite_le'), lignes: Number.isInteger(D.lignes) ? D.lignes : 0,
    luePar: typeof D.lue_par === 'string' ? D.lue_par : null,
    profils: vueTableau(D.profils).map((p) => ({ profil: vueTexte(vueObjet(p).profil), tables: noms(vueObjet(p).tables) }))
      .filter((p) => p.profil && p.tables) };
}

// Ce que Claude a posé sur un champ, en une phrase : un calcul, ou la table où il mène.
function faitDonnee(c) {
  if (c.formule) return `= ${c.formule}`;
  return c.lien ? `Relié à ${c.lienNom ? `« ${c.lienNom} »` : c.lien.split('.').slice(0, 2).join('.')}` : '';
}

/* Le bouton d'une ligne : « Ouvrir » est un chevron, et toute la ligne se
   clique ; « Modifier », « Régler » restent des mots, sans cadre ; un autre
   geste garde le sien. */
const HABITS_DE_LIGNE = { Ouvrir: ' va', Modifier: ' discret', 'Régler': ' discret' };

/* Une ligne : le nom que l'entreprise donne — à défaut, celui de la base, en
   gris —, l'état en mots, ce qu'on en dit, un fait, et son bouton. */
function ligneDonnee(d, fait, bouton) {
  const code = d.champ || d.table;
  const etats = [d.formule ? 'Calculé' : '', d.calculee ? 'Calculée' : '', d.erreur ? 'En échec' : '',
    d.masque ? (d.champ ? 'Masqué' : 'Masquée') : ''].filter(Boolean);
  return `<li class="groupe${d.nom ? '' : ' donnee-muette'}">
      <div class="groupe-tete"><span class="groupe-nom"${d.type ? ` title="${escHtml(d.type)}"` : ''}>${
  escHtml(d.nom || code)}</span>${d.nom ? ` <code>${escHtml(code)}</code>` : ''}${
  etats.map((e) => ` <span class="badge-etat${e === 'En échec' ? ' badge-refus' : ''}">${e}</span>`).join('')}
        ${[d.description, fait].filter(Boolean).map((x) => `<span class="groupe-raison">${escHtml(x)}</span>`).join('')}</div>
      ${bouton ? `<button type="button" class="vue-btn petit second groupe-regler${HABITS_DE_LIGNE[bouton] || ''}" data-donnee="${escHtml(code)}"
        aria-label="${escHtml(`${bouton} ${d.nom || code}`)}">${bouton}</button>` : ''}</li>`;
}

function listeDonnees(lignes) { return `<ul class="groupes-liste">${lignes.join('')}</ul>`; }

// Une part de la liste, repliée : ce qui n'a pas de nom, ce qui est masqué.
function repliDonnees(titre, lignes, ouvert) {
  return lignes.length ? `<details class="dv-mesure donnees-repli"${ouvert ? ' open' : ''}><summary>${titre} (${
    lignes.length})</summary>${listeDonnees(lignes)}</details>` : '';
}

function lignesDonnee(n) { return `${Number(n || 0).toLocaleString('fr-FR')} ${n > 1 ? 'lignes' : 'ligne'}`; }

// Ce qu'un accord ouvre : qui lira la table sans lire tout ce dont elle vient, et ce qu'elle contient.
function accordDonnee(x) {
  return [...x.profils.map((p) => `Le profil ${p.profil} lira cette table. Elle vient de ${p.tables}, qu’il ne lit pas `
    + 'aujourd’hui, ou pas en entier.'),
  x.champs ? `Elle contient ${lignesDonnee(x.lignes)}, et ces champs : ${x.champs}.` : ''].filter(Boolean);
}

// Une table à autoriser : ce qui s'est passé, ce que l'accord ouvre, et ce qui bloque.
function direDemandeDonnee(x) {
  return [x.description,
    x.retiree ? `Elle était en service jusqu’au ${dateVue(x.le)}. Un droit a changé : elle attend à nouveau un accord. ${
      x.profils.length || x.sansDroit ? '' : 'D’après les derniers droits relevés, l’autoriser ne montrerait rien de plus à personne. '}Les cartes qui la lisent reviendront avec elle.` : '',
    ...accordDonnee(x),
    x.sansDroit ? 'Son auteur ne lit plus toutes ses tables d’origine : elle ne pourra être autorisée que s’il retrouve ce '
      + 'droit.' : '',
    x.decidable || x.sansDroit ? '' : 'Un superadmin qui lit ces tables doit l’autoriser.'].filter(Boolean);
}

// Pour qui décide, ce qu'il peut faire au lieu de l'autoriser.
function sinonDonnee(x) {
  if (x.sansDroit) return 'Sinon, refusez-la : un responsable de la BI qui les lit peut la refaire avec son IA.';
  return x.retiree && x.profils.length
    ? 'Sinon, refusez-la : le responsable de la BI peut la refaire dans un endroit que ce profil ne lit pas.' : '';
}

// La requête d'une table calculée, repliée — ou pourquoi elle ne se montre pas.
function htmlRequeteDonnee(x) {
  return x.requete ? `<details class="dv-mesure donnees-repli"><summary>Sa requête</summary><pre class="profils-sql-texte">${
    escHtml(x.requete)}</pre></details>`
    : '<p class="vue-doux">Votre profil ne lit pas toutes ses tables d’origine : sa requête ne s’affiche pas.</p>';
}

// D'où vient une table calculée, ce qui la lit, ce qu'on y peut.
function htmlCalculDonnees(d, modifiable) {
  if (!vueObjet(d).calcul) return '';
  const c = lireCalculee(d.calcul);
  const suite = 'L’installation réessaie après chaque synchronisation. Si cela dure, demandez à votre IA.';
  const alerte = c.enPlace ? (c.erreur ? `Sa dernière reconstruction a échoué : ${c.erreur}. La table garde ses données `
    + `d’avant. ${suite}` : '') : `Elle n’est pas encore en place${c.erreur ? ` : ${c.erreur}` : ''}. ${suite}`;
  return `<section class="vue-carte" aria-labelledby="donnees-c">
      <div class="vue-carte-tete"><h2 id="donnees-c">D’où vient cette table ?</h2>${c.retirable
    ? '<button type="button" class="vue-btn petit second" data-donnee-retirer-table>Retirer la table</button>' : ''}</div>
      ${alerte ? `<p class="vue-alerte" role="alert">${escHtml(alerte)}</p>` : ''}
      <p>Elle est calculée à partir d’autres tables, et reconstruite après chaque synchronisation.${c.enPlace
    ? ` La dernière fois : ${escHtml(dateCompte(c.construiteLe, true))}, ${lignesDonnee(c.lignes)}.` : ''}</p>
      ${c.luePar ? `<p>Ce qui la lit, parmi ce que vous voyez : ${escHtml(c.luePar)}.</p>` : ''}
      <p class="vue-doux">Publiée par ${escHtml(c.par)}, le ${escHtml(dateVue(c.le))}${
  c.autoriseePar ? `, avec l’accord de ${escHtml(c.autoriseePar)}${
    c.autoriseePour ? ` (profils : ${escHtml(c.autoriseePour)})` : ''}` : ''}.</p>
      ${htmlRequeteDonnee(c)}
      <details class="dv-mesure donnees-repli" data-donnee-calculs><summary>Versions précédentes</summary><div></div></details>
      ${modifiable ? '<p class="vue-doux">Pour la changer, demandez à votre IA.</p>' : ''}
      <p class="form-msg" role="status" aria-live="polite" data-donnee-calcul-msg></p>
    </section>`;
}

const DONNEES_LECTURE_SEULE = 'C’est le responsable de la BI qui modifie ces pages. Vous le choisissez dans '
  + 'Administration › Comptes.';

function htmlDonnees(d) {
  const D = vueObjet(d);
  const tables = vueTableau(D.tables).map(lireDonnee).filter((t) => t.table);
  const ligne = (t) => ligneDonnee(t, t.erreur ? `Sa dernière reconstruction a échoué : ${t.erreur}.`
    : plurielVue(t.combien, 'champ', 'champs'), 'Ouvrir');
  const nommees = tables.filter((t) => t.nom && !t.masque);
  const muettes = tables.filter((t) => !t.nom && !t.masque);
  const masquees = tables.filter((t) => t.masque);
  const retirees = vueTableau(D.retirees).map(lireCalculee).filter((x) => x.table && x.id);
  return `<header class="vue-entete"><div>
      <h1 class="vue-titre" tabindex="-1">Données</h1>
      <p class="vue-chapo">Ce que contiennent vos tables, dans les mots de l’entreprise. Votre IA s’en sert pour
        répondre à vos questions. Commencez par les tables les plus utiles.</p>
      <p class="vue-doux">${D.modifiable === true ? 'Le plus simple est de demander à votre IA : « regarde la table des '
        + 'factures, et propose-moi un nom pour chaque champ ». Elle propose, vous corrigez, puis vous confirmez.'
    : escHtml(DONNEES_LECTURE_SEULE)}</p>
    </div></header>
    <section class="vue-carte" aria-labelledby="donnees-t">
      <div class="vue-carte-tete"><h2 id="donnees-t">Vos tables</h2></div>
      ${tables.length ? '' : '<p class="vue-doux">Votre profil ne lit aucune table.</p>'}
      ${nommees.length ? listeDonnees(nommees.map(ligne)) : ''}
      ${repliDonnees('Sans nom encore', muettes.map(ligne), !nommees.length)}
      ${repliDonnees('Masquées', masquees.map(ligne), false)}
      ${repliDonnees('Retirées', retirees.map((x) => `<li class="groupe donnee-muette">
      <div class="groupe-tete"><span class="groupe-nom">${escHtml(x.titre)}</span> <code>${escHtml(x.table)}</code>
        <span class="groupe-raison">${escHtml(`Retirée${x.par ? ` par ${x.par}` : ''}, le ${dateVue(x.le)}.`)}</span>
        <span class="form-msg groupe-raison" role="status" aria-live="polite"></span></div>
      <button type="button" class="vue-btn petit second groupe-regler" data-donnee-remettre="${escHtml(x.table)}"
        data-version="${x.id}" aria-label="${escHtml(`Remettre en service ${x.titre}`)}">Remettre en service</button></li>`), false)}
      ${D.modifiable === true ? `<p class="vue-doux">Plusieurs chiffres croisent les mêmes tables, ou les regroupent de la
        même façon ? Demandez à votre IA d’en faire une table : « fais une table des factures par client et par mois ».
        L’installation la reconstruit après chaque synchronisation.</p>` : ''}
    </section>`;
}

function htmlTableDonnees(d) {
  const T = lireDonnee(d);
  const modifiable = vueObjet(d).modifiable === true;
  const champs = vueTableau(vueObjet(d).champs).map(lireDonnee).filter((c) => c.champ);
  const ligne = (c) => ligneDonnee(c, faitDonnee(c), modifiable ? 'Modifier' : '');
  return `<header class="vue-entete"><div>
      <p class="vue-doux"><button type="button" class="dv-lien" data-donnees-liste>← Toutes les tables</button></p>
      <h1 class="vue-titre" tabindex="-1">${escHtml(T.nom || T.table)}</h1>
      <p class="vue-chapo">${escHtml(T.description || 'Cette table n’a pas encore de description.')}</p>
      ${T.nom || T.masque ? `<p class="vue-doux"><code>${escHtml(T.table)}</code>${
    T.masque ? ' <span class="badge-etat">Masquée</span>' : ''}</p>` : ''}
    </div>${modifiable ? `<div class="vue-actions"><button type="button" class="vue-btn petit second" data-donnee=""
      aria-label="${escHtml(`Modifier la table ${T.nom || T.table}`)}">Modifier</button></div>` : ''}</header>
    ${modifiable ? '' : `<p class="vue-doux">${escHtml(DONNEES_LECTURE_SEULE)}</p>`}
    ${htmlCalculDonnees(d, modifiable)}
    <section class="vue-carte" aria-labelledby="donnees-t">
      <div class="vue-carte-tete"><h2 id="donnees-t">Ses champs</h2></div>
      ${listeDonnees(champs.filter((c) => !c.masque).map(ligne))}
      ${repliDonnees('Masqués', champs.filter((c) => c.masque).map(ligne), false)}
      ${modifiable ? `<p class="vue-doux">Pour ajouter un calcul ou relier deux tables, demandez à votre IA : « ajoute
        le délai de paiement, de la facture à son règlement », « relie le client à sa fiche ». Elle vous montre ce
        qu’elle va écrire. Vous confirmez, et le résultat apparaît ici.</p>` : ''}
    </section>`;
}

/* ── La fenêtre d'une table ou d'un champ ───────────────────────────────── */

function htmlReglerDonnee(d) {
  const fait = faitDonnee(d);
  const retirer = d.formule ? 'Retirer ce champ' : (d.lien ? 'Retirer le lien' : '');
  return `<form class="dv-form" data-donnee-form autocomplete="off">
      <label>Nom<input name="nom" maxlength="80" autocomplete="off" value="${escHtml(d.nom)}"
        placeholder="${d.champ ? 'Date de la facture' : 'Factures'}"></label>
      <label>Description<textarea name="description" maxlength="500" rows="3"
        placeholder="Ce que contient ${d.champ ? 'ce champ' : 'cette table'}.">${escHtml(d.description)}</textarea></label>
      <p class="dv-aide">Tous ceux qui lisent cette table verront ces mots : n’y mettez ni chiffre de
        l’entreprise, ni nom de personne.
        Pour dire ce qu’on compte ou ce qu’on exclut, écrivez une règle dans « Règles et cap ».</p>
      <p class="dv-aide" data-donnee-fait${fait ? '' : ' hidden'}>${escHtml(fait)}</p>
      ${d.champ ? ['lien', 'formule'].map((a) => `<input type="hidden" name="${a}" value="${escHtml(d[a])}">`).join('') : ''}
      <label class="dv-choix"><input type="checkbox" name="masque"${d.masque ? ' checked' : ''}>
        ${d.champ ? 'Masquer ce champ' : 'Masquer cette table'}</label>
      <p class="dv-aide">${d.champ
    ? 'Un champ masqué sort de la liste. Il n’est pas protégé : ceux qui le lisaient peuvent toujours le lire.'
    : 'Une table masquée sort de la liste. Elle n’est pas protégée : ceux qui la lisaient peuvent toujours la lire.'}</p>
      <div class="dv-form-pied"><button type="submit" class="vue-btn petit">Enregistrer</button>
        ${retirer ? `<button type="button" class="vue-btn petit second" data-donnee-retirer>${retirer}</button>` : ''}
        <span class="form-msg" role="status" aria-live="polite"></span></div>
    </form>
    <details class="dv-mesure donnees-repli" data-donnee-passe><summary>Versions précédentes</summary><div></div>
    </details>`;
}

/* Le corps d'une fenêtre, pur : SEULEMENT ce qui a changé — `d.lien` est vide
   quand le profil ne lit pas la table visée, et l'envoyer retirerait un lien
   que personne n'a touché. → `{ change }`, ou `{ manque }`. */
function corpsDonnee(form, d) {
  const change = {};
  for (const a of ['nom', 'description']) {
    const v = texteDuChamp(form, a).replace(/\s+/g, ' ').trim();
    if (v !== d[a]) change[a] = v;
  }
  const masque = form.querySelector('[name="masque"]');
  if (masque && !!masque.checked !== d.masque) change.masque = !!masque.checked;
  for (const a of ['lien', 'formule']) {
    if (form.querySelector(`[name="${a}"]`) && texteDuChamp(form, a) !== d[a]) change[a] = texteDuChamp(form, a);
  }
  return Object.keys(change).length ? { change } : { manque: 'Rien n’a changé.' };
}

// Ce que l'essai d'un lien ou d'un calcul repris a constaté, à la suite d'« Enregistré. »
function essaiDonnee(data) {
  const premier = (cle) => vueObjet(Object.values(vueObjet(vueObjet(data)[cle]))[0]);
  const l = premier('liens');
  const c = premier('calculs');
  if (l.essayees > 0) return ` ${Number(l.retrouvees)} valeurs sur ${Number(l.essayees)} se retrouvent dans l’autre table.`;
  return c.vides > 0 ? ` Ce calcul est vide sur ${Number(c.vides)} des ${Number(c.lignes)} lignes essayées.` : '';
}

/* La fenêtre : envoyer (seulement ce qui change), retirer un champ calculé ou
   un lien, relire ce qu'on en disait et le reprendre — « Reprendre » remplit
   le formulaire, rien ne part sans « Enregistrer ». `apres(texte)` : la page
   se relit, et dit le résultat sur la ligne du champ. */
function ouvrirReglerDonnee(table, d, apres) {
  const body = ouvrirDialogue(`Modifier « ${d.nom || d.champ || table} »`);
  body.innerHTML = htmlReglerDonnee(d);
  const form = body.querySelector('[data-donnee-form]');
  const msg = form.querySelector('.form-msg');
  const envoyer = async (change, dit) => {
    const boutons = Array.from(form.querySelectorAll('.vue-btn'));
    boutons.forEach((b) => { b.disabled = true; });
    direMessage(msg, '');
    const r = await jfetchSur(routeDonnees(table), { method: 'POST',
      body: JSON.stringify(d.champ ? { champs: [Object.assign({ champ: d.champ }, change)] } : change) });
    boutons.forEach((b) => { b.disabled = false; });
    if (r.status === 401) { location.reload(); return; }
    // Un texte tapé se copie avant de recharger ; masquer ou retirer n'en porte pas.
    const muet = change.nom || change.description ? TEXTE_MUET : ECRITURE_MUETTE;
    if (!r.ok) { direMessage(msg, r.status ? erreurDe(r, muet) : muet); rendreLeFocus(boutons[0]); return; }
    fermerDialogue();
    await apres((dit || 'Enregistré.') + essaiDonnee(r.data));
  };
  form.onsubmit = (ev) => {
    if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
    const lu = corpsDonnee(form, d);
    if (lu.manque) { direMessage(msg, lu.manque); return null; }
    return envoyer(lu.change);
  };
  const retirer = form.querySelector('[data-donnee-retirer]');
  if (retirer) {
    retirer.onclick = () => (demander(d.formule
      ? `Retirer le champ calculé « ${d.nom || d.champ} » ? Votre IA ne s’en servira plus.`
      : 'Retirer ce lien ? Votre IA ne saura plus comment relier ces deux tables.')
      ? envoyer(d.formule ? { formule: '' } : { lien: '' }, d.formule ? 'Champ calculé retiré.' : 'Lien retiré.') : null);
  }
  const passe = body.querySelector('[data-donnee-passe]');
  let lu = false;
  passe.ontoggle = async () => {
    if (lu || !passe.open) return;
    lu = true;
    const zone = passe.querySelector('div');
    zone.innerHTML = '<p class="loading">chargement…</p>';
    const r = await jfetchSur(`${routeDonnees(table)}/versions?champ=${encodeURIComponent(d.champ)}`, { method: 'GET' });
    if (!r.ok) { lu = false; zone.innerHTML = `<p class="vue-alerte" role="alert">${escHtml(erreurDe(r))}</p>`; return; }
    const versions = vueTableau(vueObjet(r.data).versions).map(lireDonnee);
    zone.innerHTML = htmlPasseDonnee(versions);
    zone.querySelectorAll('[data-donnee-reprendre]').forEach((b) => {
      b.onclick = () => reprendreDonnee(form, d, versions[Number(b.getAttribute('data-donnee-reprendre'))]);
    });
  };
  return form;
}

function htmlPasseDonnee(versions) {
  if (versions.length < 2) return '<p class="vue-doux">Aucune version précédente.</p>';
  return `<ol class="dv-versions">${versions.slice(1).map((v, i) => {
    const dits = [v.description, v.masque ? 'masqué' : '', v.lien ? `relié à ${v.lien}` : '',
      v.formule ? `= ${v.formule}` : ''].filter(Boolean).join(' · ');
    return `<li class="dv-version"><div class="dv-entree-tete"><span class="dv-entree-titre">${
      escHtml(v.nom || 'Sans nom')}</span>
        <button type="button" class="dv-lien" data-donnee-reprendre="${i + 1}">Reprendre</button></div>${
  dits ? `<p>${escHtml(dits)}</p>` : ''}
        <p class="dv-entree-pied">${escHtml([v.le ? dateVue(v.le) : '', v.par].filter(Boolean).join(' · '))}</p></li>`;
  }).join('')}</ol>`;
}

function reprendreDonnee(form, d, v) {
  if (!v) return;
  const poser = (nom, valeur) => {
    const el = form.querySelector(`[name="${nom}"]`);
    if (el) el.value = valeur;
  };
  poser('nom', v.nom);
  poser('description', v.description);
  const masque = form.querySelector('[name="masque"]');
  if (masque) masque.checked = v.masque;
  poser('lien', v.lien);
  if (v.formule) poser('formule', v.formule);
  const fait = form.querySelector('[data-donnee-fait]');
  const dit = faitDonnee(v.formule || !d.formule ? v : d);
  fait.textContent = dit;
  fait.hidden = !dit;
  const msg = form.querySelector('.form-msg');
  direMessage(msg, 'Version reprise. Relisez, puis enregistrez.', true);
  montrerMessage(msg);
}

/* ── Une table calculée : le retour, le retrait ─────────────────────────── */

/* Une décision sur une table calculée : le bouton attend, un refus se dit à
   côté de lui, et `apres(data)` suit un accord du serveur. Ce qui a changé
   entre-temps (409) se relit : la page montrait autre chose. */
async function deciderDonnee(bouton, msg, url, corps, relire, apres) {
  bouton.disabled = true;
  direMessage(msg, 'En cours…', true);
  const r = await jfetchSur(url, { method: 'POST', body: JSON.stringify(corps || {}) });
  bouton.disabled = false;
  if (r.status === 401) { location.reload(); return; }
  if (r.status === 409) { await relire(erreurDe(r), true); return; }
  if (!r.ok) { direMessage(msg, erreurDe(r)); rendreLeFocus(bouton); return; }
  await apres(vueObjet(r.data));
}

// Ce qu'une publication vient de faire, en une phrase.
function issueDonnee(verbe, data) {
  if (data.etat === 'demandee') return `${verbe}, mais elle attend l’accord d’un superadmin : suivez-la dans « Demandes ».`;
  const perdues = vueTableau(data.perdues).filter((x) => typeof x === 'string').join(', ');
  return (data.en_place === false ? `${verbe}. La prochaine synchronisation la mettra en place.`
    : `${verbe} : ${lignesDonnee(data.lignes)}.`) + (perdues ? ` Elle n’a plus ces champs : ${perdues}.` : '');
}

/* Les boutons d'une table calculée : celui de la liste (remettre en service),
   ceux de sa page (ses versions, son retrait).
   `relire(texte, refus)` : la page se relit, et dit le résultat, ou le refus ;
   retirée, la table n'a plus de page : la liste le dit (`_ditDonnees`). */
function brancherCalculees(contenu, d, table, relire) {
  contenu.querySelectorAll('[data-donnee-remettre]').forEach((b) => {
    b.onclick = () => deciderDonnee(b, b.parentNode.querySelector('.form-msg'),
      `${routeDonnees(b.getAttribute('data-donnee-remettre'))}/reprendre`, { version: Number(b.getAttribute('data-version')) },
      relire, (data) => relire(issueDonnee('Table remise en service', data)));
  });
  const msg = contenu.querySelector('[data-donnee-calcul-msg]');
  const retirer = contenu.querySelector('[data-donnee-retirer-table]');
  const { luePar } = lireCalculee(vueObjet(d).calcul);
  if (retirer) {
    retirer.onclick = () => (demander(`Retirer cette table ? ${luePar ? `Ce qui la lit ne marchera plus. Parmi ce que `
      + `vous voyez : ${luePar}. ` : ''}${vueObjet(d).modifiable === true ? 'Vous pourrez la remettre en service depuis la liste des tables.'
      : 'Le responsable de la BI pourra la remettre en service.'}`)
      ? deciderDonnee(retirer, msg, `${routeDonnees(table)}/retirer`, null, relire, () => {
        _ditDonnees = { texte: 'Table retirée.' };
        ouvrirDonnees('');
      }) : null);
  }
  const passe = contenu.querySelector('[data-donnee-calculs]');
  if (!passe) return;
  let lu = false;
  passe.ontoggle = async () => {
    if (lu || !passe.open) return;
    lu = true;
    const zone = passe.querySelector('div');
    zone.innerHTML = '<p class="loading">chargement…</p>';
    const r = await jfetchSur(`${routeDonnees(table)}/calculs`, { method: 'GET' });
    if (!r.ok) { lu = false; zone.innerHTML = `<p class="vue-alerte" role="alert">${escHtml(erreurDe(r))}</p>`; return; }
    zone.innerHTML = htmlCalculsPasses(vueTableau(vueObjet(r.data).versions).map(lireCalculee), vueObjet(d).modifiable === true);
    zone.querySelectorAll('[data-donnee-version]').forEach((b) => {
      b.onclick = () => (demander(`Remettre cette version en service ? Elle remplace celle d’aujourd’hui.${
        luePar ? ` Ce qui la lit, parmi ce que vous voyez : ${luePar}.` : ''}`)
        ? deciderDonnee(b, msg, `${routeDonnees(table)}/reprendre`, { version: Number(b.getAttribute('data-donnee-version')) },
          relire, (data) => relire(issueDonnee('Version remise en service', data))) : null);
    });
  };
}

// Les versions d'avant celle qui est en place.
function htmlCalculsPasses(versions, modifiable) {
  if (!versions.length) return '<p class="vue-doux">Aucune version précédente.</p>';
  return `<ol class="dv-versions">${versions.map((v) => `<li class="dv-version"><div class="dv-entree-tete">
        <span class="dv-entree-titre">${escHtml(dateCompte(v.le, true))}</span> <span class="vue-doux">${escHtml(v.par)}</span>
        ${modifiable ? `<button type="button" class="dv-lien" data-donnee-version="${v.id}">Remettre en service</button>` : ''}</div>
        <pre class="profils-sql-texte">${escHtml(v.requete)}</pre></li>`).join('')}</ol>`;
}

/* ── La page ────────────────────────────────────────────────────────────── */

/* Le résultat d'une écriture, sur la ligne de ce qu'elle a changé : nommer trente
   champs ne ramène pas trente fois en haut de la page. Une ligne repliée (un
   champ qu'on vient de masquer) s'ouvre ; la table elle-même, ou une ligne
   partie (un champ calculé retiré) : sous le titre. */
function direSurLaDonnee(racine, champ, texte, refus) {
  const annonce = racine.querySelector('[data-donnees-annonce]');
  if (annonce) annonce.textContent = texte;
  const bouton = champ && Array.from(racine.querySelectorAll('[data-donnee]'))
    .find((b) => b.getAttribute('data-donnee') === champ);
  const titre = racine.querySelector('.vue-titre');
  const msg = document.createElement(bouton ? 'span' : 'p');
  msg.className = `form-msg${bouton ? ' groupe-raison' : ''}`;
  msg.setAttribute('data-donnee-msg', '');
  direMessage(msg, texte, !refus);
  if (!bouton) {
    (titre ? titre.parentNode : racine.querySelector('.donnees-contenu')).appendChild(msg);
    montrerMessage(msg);
    rendreLeFocus(msg);
    return;
  }
  bouton.parentNode.querySelector('.groupe-tete').appendChild(msg);
  for (let n = bouton.parentNode; n && n !== racine; n = n.parentNode) {
    if (String(n.tagName || '').toUpperCase() === 'DETAILS') n.open = true;
  }
  rendreLeFocus(bouton);
}

async function rendreDonnees(board, _cle, sous) {
  currentSubtab = sous || null;
  board.innerHTML = `<div class="vue vue-donnees"><p class="lecteur-seul" data-donnees-annonce role="status"
      aria-live="polite"></p><div class="donnees-contenu"><p class="loading">chargement…</p></div></div>`;
  return lireDonnees(board.querySelector('.vue-donnees'), sous ? tableDeLAdresse(sous) : '');
}

async function lireDonnees(racine, table) {
  const seq = ++_seqDonnees;
  const contenu = racine.querySelector('.donnees-contenu');
  const r = await jfetchSur(table ? routeDonnees(table) : '/api/donnees', { method: 'GET' });
  // Une réponse tardive n'écrase ni la page suivante, ni un rendu plus récent.
  if (seq !== _seqDonnees || !racine.parentNode) return;
  if (r.status === 401) { location.reload(); return; }
  if (!r.ok) {
    contenu.innerHTML = `<p class="vue-alerte" role="alert">${table ? 'Cette table n’a pas pu être lue'
      : 'Vos tables n’ont pas pu être lues'} : ${escHtml(erreurDe(r))}</p><div class="vue-actions">${
  table ? '<button type="button" class="vue-btn petit second" data-donnees-liste>Toutes les tables</button>' : ''}
      <button type="button" class="vue-btn petit second" data-donnees-reessayer>Réessayer</button></div>`;
  } else contenu.innerHTML = table ? htmlTableDonnees(r.data) : htmlDonnees(r.data);
  contenu.querySelectorAll('[data-donnees-liste]').forEach((b) => { b.onclick = () => ouvrirDonnees(''); });
  const encore = contenu.querySelector('[data-donnees-reessayer]');
  if (encore) encore.onclick = () => lireDonnees(racine, table);
  if (r.ok) {
    brancherCalculees(contenu, r.data, table, async (texte, refus) => {
      _ditDonnees = { texte, refus };
      await lireDonnees(racine, table);
    });
  }
  const champs = table && r.ok ? vueTableau(r.data.champs).map(lireDonnee) : [];
  contenu.querySelectorAll('[data-donnee]').forEach((b) => {
    const code = b.getAttribute('data-donnee');
    b.onclick = () => {
      if (!table) { ouvrirDonnees(code); return null; }
      const d = code ? champs.find((c) => c.champ === code) : Object.assign(lireDonnee(r.data), { champ: '' });
      return d && ouvrirReglerDonnee(table, d, async (texte) => {
        await lireDonnees(racine, table);
        direSurLaDonnee(racine, d.champ, texte);
      });
    };
  });
  if (_ditDonnees && r.ok) {
    direSurLaDonnee(racine, '', _ditDonnees.texte, _ditDonnees.refus);
    _ditDonnees = null;
  }
}

registerVue('donnees', rendreDonnees);

/* ═══════════════════════════════════════════════════════════════════════
   LES DEMANDES

   Une PAGE du châssis (`#demandes`), dans le menu, pour tout compte. Un
   chiffre manque, un chiffre paraît faux, une carte ne s'ouvre pas : on le
   demande ici, ou là où l'on bloque (`ouvrirNouvelleDemande`), et la réponse
   se lit au même endroit. Qui répond y trouve celles de l'équipe : à décider,
   puis à traiter. Une RÈGLE proposée à tous et une TABLE à autoriser y sont
   des demandes comme les autres (`genre`). Chacune a sa page
   (`#demandes/<numéro>`, `#demandes/table-<numéro>`) : on y répond sous son
   texte. Le serveur juge tout (`/api/demandes`) : un chiffre qu'un compte ne
   lit pas ne lui est jamais nommé. Les textes viennent des comptes : tout
   s'échappe.
   ═══════════════════════════════════════════════════════════════════════ */
let _seqDemandes = 0;
// Ce que la prochaine page dit en tête : le résultat d'un geste, `{ texte, refus }`.
let _ditDemandes = null;

// L'état d'une demande : son mot, et la teinte de son badge.
const ETATS_DES_DEMANDES = {
  en_attente: ['En attente', ''], a_preciser: ['À préciser', 'badge-exemple'], acceptee: ['Acceptée', 'badge-confirmer'],
  terminee: ['Terminée', 'badge-deja'], refusee: ['Refusée', 'badge-refus'], retiree: ['Retirée', ''],
  // Une règle seulement : gardée pour soi, ou modifiée depuis.
  personnelle: ['Personnelle', ''], reformulee: ['Remplacée', ''],
};

// Ce qu'une règle ou une table a de particulier, pour qui y répond.
const SORTES_DES_DEMANDES = { regle: 'C’est une règle : acceptée, elle s’applique à tous.', table: 'C’est une table à autoriser.' };
// Une règle se signe sous le compte de son auteur : fermé, il n'en signe plus.
const REGLE_SANS_AUTEUR = 'C’est une règle, et le compte de son auteur est fermé.';

/* Les gestes : le bouton ; puis, pour ceux qui portent un texte, ce qu'on
   demande à la personne, le bouton qui l'envoie, et ce qui manque sans lui. */
const GESTES_DES_DEMANDES = {
  accepter: { mot: 'Accepter' },
  autoriser: { mot: 'Autoriser' },
  proposer: { mot: 'Proposer à tous' },
  informer: { mot: 'Donner des nouvelles', question: 'Où en est-elle ?', envoyer: 'Envoyer',
    exemple: 'Elle sera prête lundi.', manque: 'Écrivez où elle en est.' },
  terminer: { mot: 'C’est fait', question: 'Que répondez-vous ?', envoyer: 'Envoyer la réponse', manque: 'Écrivez votre réponse.' },
  preciser: { mot: 'Demander une précision', question: 'Que voulez-vous savoir ?', envoyer: 'Envoyer la question',
    exemple: 'Sur quelle période, et pour quelle équipe ?', manque: 'Écrivez votre question.' },
  refuser: { mot: 'Refuser', question: 'Pourquoi ?', envoyer: 'Refuser la demande',
    exemple: 'Dites-le comme vous le diriez de vive voix.', manque: 'Dites pourquoi.' },
  repondre: { question: 'Votre réponse', envoyer: 'Envoyer', manque: 'Écrivez votre réponse.' },
  retirer: { mot: 'Retirer la demande' },
};

// Le suivi : ce que dit chaque étape à qui l'a faite, à qui lit le nom de l'autre, et sans nom.
const SUIVI_DES_DEMANDES = {
  envoyer: ['Vous l’envoyez', 'l’envoie', 'Elle est envoyée'],
  repondre: ['Vous répondez', 'répond', 'Une réponse est envoyée'],
  retirer: ['Vous la retirez', 'la retire', 'Elle est retirée'],
  accepter: ['Vous l’acceptez', 'l’accepte', 'Elle est acceptée'],
  informer: ['Vous donnez des nouvelles', 'donne des nouvelles', 'Des nouvelles sont données'],
  preciser: ['Vous demandez une précision', 'demande une précision', 'Une précision est demandée'],
  refuser: ['Vous la refusez', 'la refuse', 'Elle est refusée'],
  terminer: ['Vous la terminez', 'la termine', 'Elle est terminée'],
};

/* ── Dire quand, dire l'essentiel ───────────────────────────────────────── */

const MOIS_LONGS = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre',
  'novembre', 'décembre'];

// « aujourd’hui », « hier », « le 17 décembre » — avec l'année quand ce n'est pas celle-ci. À l'heure du navigateur.
function jourDit(iso, maintenant) {
  const j = jourJournal(iso);
  if (!j) return '';
  const n = maintenant || new Date();
  const le = new Date(+j.slice(0, 4), +j.slice(5, 7) - 1, +j.slice(8, 10));
  const ecart = Math.round((new Date(n.getFullYear(), n.getMonth(), n.getDate()) - le) / 86400000);
  if (ecart === 0) return 'aujourd’hui';
  if (ecart === 1) return 'hier';
  return `le ${le.getDate() === 1 ? '1er' : le.getDate()} ${MOIS_LONGS[le.getMonth()]}${
    le.getFullYear() === n.getFullYear() ? '' : ` ${le.getFullYear()}`}`;
}

// « aujourd’hui à 9 h 12 » : l'heure ne se coupe pas en bout de ligne.
function quandDit(iso) {
  const m = /^(\d{2}):(\d{2})$/.exec(heureJournal(iso));
  return [jourDit(iso), m ? `${Number(m[1])}\u00a0h\u00a0${m[2]}` : ''].filter(Boolean).join(' à ');
}

function majuscule(t) { return t.charAt(0).toUpperCase() + t.slice(1); }

// Un texte sur une ligne de liste, coupé à un mot.
function extraitDit(t, max = 160) {
  const dit = String(t || '').replace(/\s+/g, ' ').trim();
  if (dit.length <= max) return dit;
  const court = dit.slice(0, max);
  return `${court.slice(0, Math.max(court.lastIndexOf(' '), 0) || max).replace(/[ ,;:.]+$/, '')}…`;
}

/* ── Une demande, lue avec ses défauts ──────────────────────────────────── */

/* `lien` : ce que la réponse montre ; à défaut, une fois terminée, le chiffre dont la demande parlait.
   `cle` : son adresse, une table n'a pas de numéro de demande. `gestes` : ceux que le serveur ouvre ;
   d'une table, il dit seulement qui peut en décider. */
function demandeLue(d) {
  const D = vueObjet(d);
  const genre = ['regle', 'table'].includes(D.genre) ? D.genre : '';
  const id = Number.isInteger(D.id) ? D.id : 0;
  const table = genre === 'table' ? lireCalculee(D.table) : null;
  const t = (cle) => (typeof D[cle] === 'string' ? D[cle] : '');
  const vers = (cle) => {
    const L = vueObjet(D[cle]);
    return typeof L.lien === 'string' && typeof L.titre === 'string' ? { lien: L.lien, titre: L.titre } : null;
  };
  const etat = Object.prototype.hasOwnProperty.call(ETATS_DES_DEMANDES, t('etat')) ? t('etat') : 'en_attente';
  const aMoi = D.a_moi === true;
  const surLaTable = table && etat === 'en_attente'
    ? [table.decidable ? 'autoriser' : '', aMoi ? 'retirer' : (table.decidable ? 'refuser' : '')] : [];
  return { id, cle: `${table ? 'table-' : ''}${id}`, genre, table, regle: genre === 'regle' && D.regle ? lireDemande(D.regle) : null,
    depot: D.depot === true, etat, titre: t('titre'), texte: t('texte'), verifie: t('verifie'),
    reponse: t('reponse'), periode: t('periode'), auteur: t('auteur') || 'Un compte supprimé', adresse: t('adresse'), profil: t('profil'),
    aQui: t('a_qui'), repondPar: t('repond_par'), repondAutre: D.repond_autre === true, creeLe: t('cree_le'),
    repondLe: t('repond_le'), acces: D.acces === true,
    aMoi, lue: D.lue === true, parti: D.parti === true, aPlusieurs: D.a_plusieurs === true, sujet: vers('sujet'),
    lien: vers('lien') || (etat === 'terminee' ? vers('sujet') : null), gestes: table ? surLaTable : vueTableau(D.gestes),
    suivi: vueTableau(D.suivi).map(vueObjet) };
}

// `cle` : une demande (son numéro, ou `table-<numéro>`) ; sans elle, la liste.
function ouvrirDemande(cle) { ouvrirPageReservee('demandes', cle ? String(cle) : ''); }

// Les demandes s'ouvrent-elles dans ce cockpit ? Sans compte, il n'y en a pas.
function demandesServies() { return pageDuMenuServie('demandes'); }

/* Ce que nomme une demande : `kpi:<clé>` ou `tableau:<numéro>` → la clé d'un
   chiffre ('' pour un tableau). */
function chiffreDuLien(lien) { return lien.startsWith('kpi:') ? lien.slice(4) : ''; }

/* Un chiffre écrit depuis le chargement de la page n'y est pas encore : ce que
   la page connaît se relit d'abord. → le chiffre, ou null. */
async function chiffreRelu(cle) {
  if (!kpiParCle(cle)) {
    const r = await jfetchSur('/api/meta', { method: 'GET' });
    const M = r.ok ? vueObjet(r.data) : {};
    if (Array.isArray(M.kpis)) META.kpis = M.kpis;
    if (M.kpis_sql !== undefined) META.kpis_sql = M.kpis_sql;
    _indexRech = null;
  }
  return kpiParCle(cle) || null;
}

const CHIFFRE_NEUF = 'Ce chiffre vient d’être ajouté : rechargez la page pour le voir.';

// Le chiffre ou le tableau qu'une demande nomme. → faux quand la page ne le connaît pas.
async function ouvrirLienDemande(lien) {
  const cle = chiffreDuLien(lien);
  if (!cle) { allerVers(cleDeTableau(lien.slice(lien.indexOf(':') + 1))); return true; }
  if (!await chiffreRelu(cle)) return false;
  ouvrirKpi(cle);
  return true;
}

/* Le chiffre que montre la réponse, avec sa carte de tous les jours : on le
   voit sans rien ouvrir. S'il suit la période, son bouton vient avec lui. */
async function poserChiffreDemande(hote) {
  const k = await chiffreRelu(hote.getAttribute('data-demande-chiffre'));
  if (!hote.parentNode) return;
  if (!k) { hote.innerHTML = `<p class="vue-doux">${CHIFFRE_NEUF}</p>`; return; }
  if (periodeUtile([k])) periodePoserBarre(hote);
  poserCartes(hote, [k], { sections: false });
  brancherCartes(hote);
  marquerPerimees();
  chargerKpis([k], 'demandes', false);
}

/* ── Le nombre, dans le menu ────────────────────────────────────────────── */

/* Ce qui attend la personne, sur l'entrée « Demandes » : une demande à
   décider, une question qu'on lui pose, une réponse qu'elle n'a pas lue
   (`META.demandes`). Rien : aucun nombre. */
function poserNombreDemandes(a) {
  const n = META && Number.isInteger(META.demandes) ? META.demandes : 0;
  const deja = a.querySelector('.nav-nombre');
  if (deja) deja.remove();
  if (n < 1) return a;
  const s = document.createElement('span');
  s.className = 'nav-nombre';
  s.innerHTML = `<span class="lecteur-seul"> : </span>${n > 99 ? '99+' : n}<span class="lecteur-seul"> à voir</span>`;
  a.appendChild(s);
  return a;
}

function majNombreDemandes(n) {
  if (!META || !Number.isInteger(n)) return;
  META.demandes = n;
  document.querySelectorAll('#tabs a').forEach((a) => {
    if (a.dataset.chassis === '1' && a.dataset.tab === 'demandes') poserNombreDemandes(a);
  });
}

/* ── La liste ───────────────────────────────────────────────────────────── */

// Chacun choisit son nom : là où l'on répond, l'adresse de son compte le suit. Écrite depuis le dépôt, une demande se signale.
function quiDemande(d, adresse) {
  return `${d.auteur}${adresse ? ` (${adresse})` : ''}${d.profil ? `, profil ${d.profil}` : ''}${
    d.depot ? ', signature non vérifiée' : ''}.`;
}

/* Une règle que l'agent du dépôt a écrite au nom de ce compte : la page le dit, et ne
   l'appelle pas « votre règle ». */
const A_VOTRE_NOM = 'écrite à votre nom par la personne qui maintient l’installation';
function deSaMain(d) { return d.aMoi && !d.depot; }

// Le mot d'un état, et sa teinte : une règle acceptée s'applique, il n'en reste rien à faire.
function etatDit(d) {
  const [mot, teinte] = ETATS_DES_DEMANDES[d.etat];
  return [mot, d.genre === 'regle' && d.etat === 'acceptee' ? 'badge-deja' : teinte];
}

// Ce qu'on dit à son IA pour qu'elle traite une demande : elle ne commence que si on le lui dit.
function phrasePourTraiter(id) { return `Traite la demande n° ${id}.`; }

// Son IA peut-elle s'en charger ? Un accès se donne à la main, dans « Comptes » ; une règle, une table se décident ici.
function seTraite(d) { return !d.genre && !d.acces; }

/* Où en est une demande, en une ligne. Pour qui l'a faite : ce qu'on lui
   répond, et quand. Pour qui y répond : qui la fait, depuis quand, et qui
   d'autre y a répondu. */
function ouEnEstLaDemande(d, pourQuiRepond) {
  const dit = d.reponse ? `«\u00a0${extraitDit(d.reponse)}\u00a0»` : '';
  const quand = jourDit(d.repondLe || d.creeLe);
  if (pourQuiRepond) {
    const qui = d.aMoi ? (d.depot ? `${majuscule(A_VOTRE_NOM)}.` : 'Votre demande.') : quiDemande(d);
    const acces = d.acces ? ' C’est une demande d’accès.' : '';
    const sorte = d.genre === 'regle' && d.parti ? REGLE_SANS_AUTEUR : SORTES_DES_DEMANDES[d.genre];
    const par = d.repondAutre ? ` par ${d.repondPar || 'quelqu’un d’autre'}` : '';
    if (d.etat === 'en_attente') return `${qui} ${majuscule(jourDit(d.creeLe))}.${d.genre ? ` ${sorte}` : acces}`;
    if (d.etat === 'a_preciser') return `${qui} Question posée ${quand}${par} : ${dit}${d.parti ? ' Son compte est fermé.' : ''}`;
    // Un texte porte le nom de qui l'a écrit : quelqu'un d'autre a pu accepter la demande avant.
    const signe = `${majuscule(quand)}${par && `,${par}`}`;
    if (d.etat === 'acceptee' && !d.genre) return `${qui} ${dit ? `Acceptée. ${signe} : ${dit}` : `Acceptée ${quand}${par}.${acces}`}`;
    return `${qui} ${signe}${dit ? ` : ${dit}` : '.'}`;
  }
  if (d.etat === 'en_attente') {
    return `${d.depot ? `${majuscule(A_VOTRE_NOM)}, ${quand}` : `Envoyée ${quand}${d.aQui ? ` à ${d.aQui}` : ''}`}.${
      d.table ? ' Un superadmin doit l’autoriser.' : ''}`;
  }
  if (d.etat === 'a_preciser') return `${d.repondPar ? `${d.repondPar} vous demande` : 'On vous demande'} : ${dit}`;
  if (!dit && d.repondPar) return `Par ${d.repondPar}, ${quand}.`;
  return `${majuscule(quand)}${dit ? ` : ${dit}` : '.'}`;
}

function motDuLien(lien) { return chiffreDuLien(lien) ? 'Voir le chiffre' : 'Voir le tableau'; }

/* Une ligne : le titre, qui ouvre la demande, son état, où elle en est, et un
   bouton. Il est plein seulement quand c'est à la personne de répondre.
   `phrase` : à dire à son IA — sauf quand quelqu'un a déjà écrit ce qu'elle
   attend, que la ligne dit alors. */
function ligneDemande(d, { recue, etat, plein, vers, phrase } = {}) {
  const [mot, teinte] = etatDit(d);
  const lien = vers && d.lien ? d.lien.lien : '';
  let dit = plein ? 'Répondre' : 'Ouvrir';
  let vise = `data-demande="${d.cle}"`;
  if (lien) [dit, vise] = [motDuLien(lien), `data-demande-lien="${escHtml(lien)}"`];
  if (phrase && seTraite(d) && !d.reponse) [dit, vise] = [COPIER_LA_PHRASE, `data-demande-phrase="${d.id}"`];
  return `<li class="groupe">
      <div class="groupe-tete"><a class="groupe-nom demande-titre" href="#demandes/${d.cle}" data-demande="${d.cle}">${escHtml(d.titre)}</a>${
  etat ? ` <span class="badge-etat ${teinte}">${mot}</span>` : ''}
        <span class="groupe-raison">${escHtml(ouEnEstLaDemande(d, recue))}</span></div>
      <button type="button" class="vue-btn petit${plein ? '' : ' second'} groupe-regler${HABITS_DE_LIGNE[dit] || ''}" ${vise}
        aria-label="${escHtml(`${dit} : ${d.titre}`)}">${dit}</button></li>`;
}

const COPIER_LA_PHRASE = 'Copier la phrase';

/* La phrase part dans le presse-papiers, et le bouton le dit un instant. Il ne
   s'ouvre qu'en https ou sur ce poste. Sinon, la page d'une demande montre déjà
   sa phrase, et la liste l'écrit (`msg`). */
async function copierLaPhrase(bouton, msg) {
  if (bouton.textContent !== COPIER_LA_PHRASE) return;
  const phrase = phrasePourTraiter(bouton.getAttribute('data-demande-phrase'));
  const nom = bouton.getAttribute('aria-label');
  const dire = (mot, dit) => { bouton.textContent = mot; if (nom) bouton.setAttribute('aria-label', dit || mot); };
  try {
    await navigator.clipboard.writeText(phrase);
    dire('Phrase copiée');
  } catch (_e) {
    dire('Copie impossible');
    direMessage(msg, `Dites à votre IA : « ${phrase} »`);
    if (msg) montrerMessage(msg);
  }
  setTimeout(() => dire(COPIER_LA_PHRASE, nom), 1800);
}

// Ce qu'un geste vient de faire, ou ce qui l'a empêché, sous le titre de la page.
function htmlDit(dit) {
  if (!dit) return '';
  if (dit.refus) return `<p class="vue-alerte" role="alert" data-demande-dit>${escHtml(dit.texte)}</p>`;
  return `<div class="vue-envoyee" role="status" data-demande-dit>${iconeVue('coche')}<div>${escHtml(dit.texte)}</div></div>`;
}

function carteDemandes(cle, titre, corps, bouton) {
  return `<section class="vue-carte" aria-labelledby="demandes-${cle}">
      <div class="vue-carte-tete"><h2 id="demandes-${cle}">${titre}</h2>${bouton || ''}</div>${corps}</section>`;
}

const TABLES_MUETTES = 'Les tables à autoriser n’ont pas pu être lues : vos données ne répondent pas. Rechargez la page dans un instant.';

function htmlDemandesDuCompte(data, dit) {
  const D = vueObjet(data);
  const lues = (cle) => vueTableau(D[cle]).map(demandeLue).filter((d) => d.id);
  const repond = D.repond === true;
  // Une question qu'on lui pose d'abord, puis une réponse qu'il n'a pas lue ; ensuite, la plus récente.
  const rang = (d) => (d.etat === 'a_preciser' ? 0 : (d.repondLe && !d.lue ? 1 : 2));
  const miennes = lues('miennes').sort((a, b) => rang(a) - rang(b))
    .map((d) => ligneDemande(d, { etat: true, plein: d.etat === 'a_preciser', vers: true }));
  const siennes = miennes.length || !repond ? carteDemandes('m', 'Vos demandes', miennes.length ? listeDonnees(miennes)
    : '<p class="vue-doux">Vous n’avez encore rien demandé.</p>') : '';
  const tete = `<header class="vue-entete"><div>
      <h1 class="vue-titre" tabindex="-1">Demandes</h1>
      <p class="vue-chapo">${repond ? 'Ce que votre équipe vous demande.'
    : 'Il vous manque un chiffre ? Un chiffre vous paraît faux ? Dites-le ici, ou à votre IA.'}</p>
    </div><div class="vue-actions"><button type="button" class="vue-btn second" data-demande-neuve>Nouvelle demande</button></div></header>
    ${htmlDit(dit)}<p class="form-msg" role="status" aria-live="polite" data-demandes-msg></p>`;
  if (!repond) {
    return `${tete}${siennes}<p class="vue-doux">Vos collègues ne voient pas vos demandes. Seules les personnes qui y
      répondent les lisent.</p>`;
  }
  const lignes = (cle, opts) => lues(cle).map((d) => ligneDemande(d, Object.assign({ recue: true }, opts)));
  const aDecider = lignes('a_decider', { plein: true });
  const aTraiter = lignes('a_traiter', { phrase: true });
  const laquelle = lues('a_traiter').find((d) => seTraite(d) && !d.reponse);
  const ailleurs = Math.max(0, vueEntier(D.masquees) || 0);
  const autre = aDecider.length ? ['autre ', 'autres '] : ['', ''];
  // Le domaine a peut-être un autre responsable, qui les lit : cette personne ne le sait pas, elle voit si l'on répond.
  const alors = vueObjet(META.compte).superadmin ? 'Seule une personne qui les lit peut y répondre.'
    : 'Seul un responsable qui les lit peut y répondre. Si personne ne répond, dites-le à un superadmin.';
  return `${tete}
    ${carteDemandes('d', 'À décider', `${aDecider.length ? listeDonnees(aDecider)
    : '<p class="vue-doux">Aucune demande n’attend votre réponse.</p>'}${ailleurs ? `<p class="vue-doux">${plurielVue(ailleurs,
  `${autre[0]}demande porte`, `${autre[1]}demandes portent`)} sur des données que votre profil ne lit pas. ${alors}</p>` : ''}${
  D.tables_muettes === true ? `<p class="vue-alerte">${TABLES_MUETTES}</p>` : ''}`)}
    ${aTraiter.length ? carteDemandes('t', 'À traiter', `<p class="vue-doux">${laquelle
    ? `Dites à votre IA laquelle traiter : « ${phrasePourTraiter(laquelle.id)} »`
    : 'Quand c’est fait, ouvrez la demande et dites-le.'}</p>${listeDonnees(aTraiter)}`) : ''}
    ${siennes}
    <div class="demandes-replis">${repliDonnees('En attente d’une précision', lignes('a_preciser'), false)}${
  repliDonnees('Chez le responsable de la BI', lignes('ailleurs', { etat: true }), false)}${
  repliDonnees('Terminées et refusées', lignes('closes', { etat: true }), false)}</div>`;
}

/* ── La page d'une demande ──────────────────────────────────────────────── */

/* Les gestes que la page offre, parmi ceux que le serveur ouvre. Qui l'a
   faite la retire, ou la dit faite quand c'est à lui d'y répondre ; qui y
   répond la décide, dit où elle en est, puis que c'est fait. On n'écrit pas à
   une personne partie. */
function gestesOfferts(d) {
  const preciser = d.parti || d.etat === 'a_preciser' ? '' : 'preciser';
  let voulus = d.aMoi ? [d.etat === 'a_preciser' ? '' : 'terminer']
    : [d.etat === 'acceptee' ? 'terminer' : 'accepter', d.parti ? '' : 'informer', preciser, 'refuser'];
  if (d.genre) voulus = ['accepter', 'autoriser', preciser, 'refuser'];
  return voulus.filter((g) => g && d.gestes.includes(g));
}

/* Ce qu'on écrit sur une règle se lit de son auteur, et des autres personnes qui en
   décident. Elles ne lisent pas toujours les mêmes règles : la forme le rappelle. Le
   serveur coupe court à une raison de table trop longue. */
function formeDemande(geste, d) {
  const G = GESTES_DES_DEMANDES[geste];
  const genre = vueObjet(d).genre;
  return `<form class="dv-form" data-demande-forme="${geste}" autocomplete="off">
      <label>${G.question}<textarea name="texte" maxlength="${genre === 'table' ? 500 : 2000}" rows="3"${
  G.exemple ? ` placeholder="${G.exemple}"` : ''}></textarea>${genre === 'regle' ? `<span class="dv-aide">Tout le monde ne lit pas
        les mêmes règles : ne citez pas une règle réservée.</span>` : ''}</label>
      <div class="dv-form-pied"><button type="submit" class="vue-btn petit">${G.envoyer}</button>${
  geste === 'repondre' ? '' : '<button type="button" class="vue-btn petit second" data-demande-annuler>Annuler</button>'}
        <span class="form-msg" role="status" aria-live="polite"></span></div>
    </form>`;
}

// Une demande en attente ou retirée n'a pas de réponse à montrer ; un accord sans un mot, seul son auteur l'apprend.
function reponseMontree(d) {
  return !!d.repondLe && !['en_attente', 'retiree'].includes(d.etat) && (d.aMoi || d.etat !== 'acceptee' || !!d.reponse);
}

// Une règle renvoyée se corrige chez son auteur : qui en décide n'a rien à y faire, la page lui dit où elle en est.
function attenteDeLAuteur(d) {
  if (!d.regle || d.aMoi || d.etat !== 'a_preciser') return '';
  return `<p class="vue-doux">${d.parti ? 'Le compte de son auteur est fermé : la question restera sans réponse. Si la règle est juste, '
    + 'écrivez-la vous-même, dans « Règles et cap ».' : `${escHtml(d.auteur)} n’a pas encore répondu.`}</p>`;
}

// La question posée, ou la réponse : qui, quand, le texte, et le chiffre ou le tableau qu'elle montre.
function htmlReponseDemande(d) {
  if (!reponseMontree(d)) return '';
  const sansUnMot = d.table ? 'Aucune raison n’a été écrite.'
    : (d.genre ? 'La règle est acceptée.' : 'Votre demande est acceptée. Vous lirez la suite ici.');
  const texte = d.reponse || (d.table || d.etat === 'acceptee' ? sansUnMot : '');
  return carteDemandes('r', ['a_preciser', 'reformulee'].includes(d.etat) ? 'La question' : 'La réponse', `
      <p class="vue-doux">${escHtml(majuscule([d.repondPar, quandDit(d.repondLe)].filter(Boolean).join(', ')))}.</p>
      ${texte ? `<p class="demande-texte">${escHtml(texte)}</p>` : ''}${attenteDeLAuteur(d)}
      ${!d.lien ? '' : (chiffreDuLien(d.lien.lien) ? `<div class="demande-chiffre" data-demande-chiffre="${escHtml(chiffreDuLien(d.lien.lien))}"></div>`
    : `<div class="vue-actions"><button type="button" class="vue-btn petit" data-demande-lien="${escHtml(d.lien.lien)}">Ouvrir « ${
      escHtml(d.lien.titre)} »</button></div>`)}
      ${d.aMoi && d.gestes.includes('repondre') ? formeDemande('repondre') : ''}${
  d.regle && d.aMoi && d.etat === 'a_preciser' ? `<div class="vue-actions">${boutonModifier('Modifier la règle', true)}</div>` : ''}`);
}

/* Dire à son IA de la traiter : la phrase, et son bouton. Un accès se donne à la
   main ; ce qui n'est pas accepté ne se traite pas. */
function htmlPourTraiter(d) {
  if (!seTraite(d)) return d.etat === 'acceptee' ? '<p>Elle est acceptée. Donnez l’accès, puis dites-le ici.</p>' : '';
  return `<p>Pour la traiter, dites à votre IA :</p>
      <div class="demande-phrase"><p>${phrasePourTraiter(d.id)}</p><button type="button" class="vue-btn petit second"
        data-demande-phrase="${d.id}">${COPIER_LA_PHRASE}</button></div>
      <p class="vue-doux">${d.aMoi || d.parti ? '' : `Quand c’est fait, elle répond à ${escHtml(d.auteur)}. `}Si vous vous en
        occupez sans elle, dites ici que c’est fait.</p>`;
}

/* Ce qu'on lit avant de décider : une règle dit à qui elle s'appliquera, une
   table ce qu'on peut faire d'autre, et ce qui n'a pas de réponse le dit. */
function htmlAvantDeRepondre(d) {
  if (d.regle) {
    if (d.parti) {
      return '<p>Le compte de son auteur est fermé : elle ne peut plus être acceptée. Si elle est juste, écrivez-la vous-même, dans '
        + '« Règles et cap ».</p>';
    }
    if (deSaMain(d)) return '<p>Vous décidez de ce domaine : acceptée, votre règle s’applique à tous.</p>';
    const relue = d.regle.interrompue || (d.regle.relecture && d.regle.relecture.sienne && d.regle.relecture.a_jour !== false);
    return `<p>${SORTES_DES_DEMANDES.regle}</p>${relue ? ''
      : `<p class="vue-doux">Vous voulez l’avis de votre IA ? Dites-lui : « Relis la demande n° ${d.id}. »</p>`}`;
  }
  if (d.table) return sinonDonnee(d.table) ? `<p class="vue-doux">${escHtml(sinonDonnee(d.table))}</p>` : '';
  if (d.etat === 'acceptee') return htmlPourTraiter(d);
  return d.etat === 'a_preciser' && !d.parti ? `<p>${escHtml(d.auteur)} n’a pas encore répondu.</p>` : '';
}

function htmlDecisionDemande(d) {
  const gestes = gestesOfferts(d);
  if (!gestes.length) return '';
  /* Aucun bouton plein tant que l'auteur n'a pas répondu à la question, ni sous la phrase à dire à son IA,
     ni quand il ne reste qu'à refuser. */
  const calme = d.etat === 'a_preciser' || (d.regle && d.parti) || (seTraite(d) && (d.aMoi || d.etat === 'acceptee'));
  const boutons = `<div class="vue-actions" data-demande-choix>${gestes.map((g, i) => `<button type="button"
        class="vue-btn petit${i || calme ? ' second' : ''}" data-demande-geste="${g}">${GESTES_DES_DEMANDES[g].mot}</button>`).join('')}
        <span class="form-msg" role="status" aria-live="polite"></span></div>`;
  if (d.aMoi && !d.genre) return carteDemandes('g', 'À traiter', `${htmlPourTraiter(d)}${boutons}`);
  // Une table autorisée quitte « Demandes » : seul un refus se lit, et la page le dit au moment de l'écrire.
  const lecteur = d.table || d.aMoi ? '' : (d.parti ? 'Cette personne n’a pas accès au cockpit : elle ne lira pas votre réponse.'
    : `${escHtml(d.auteur)} lira votre réponse dans le cockpit${d.depot ? '' : ', ou son IA la lui dira'}.`)
    + (d.aPlusieurs ? ` Les autres personnes qui en décident la liront${d.parti ? '' : ' aussi'}.` : '');
  return carteDemandes('g', 'Votre réponse', `${htmlAvantDeRepondre(d)}${boutons}
      <div data-demande-zone></div>${lecteur ? `<p class="vue-doux">${lecteur}</p>` : ''}`);
}

// Le suivi, dès qu'il y a plus que l'envoi. Un texte déjà montré plus haut (la dernière réponse) ne se redit pas.
function htmlSuiviDemande(d) {
  if (d.suivi.length < 2) return '';
  const derniere = reponseMontree(d) && d.reponse ? d.suivi.map((e) => e.texte).lastIndexOf(d.reponse) : -1;
  return carteDemandes('s', 'Le suivi', `<ol class="demande-etapes">${d.suivi.map((e, i) => {
    const mots = Object.prototype.hasOwnProperty.call(SUIVI_DES_DEMANDES, e.geste) ? SUIVI_DES_DEMANDES[e.geste] : null;
    if (!mots) return '';
    const qui = e.depot === true ? 'La personne qui maintient l’installation' : vueTexte(e.qui);
    const fait = e.moi === true ? `${mots[0]}${e.ia === true ? ', avec votre IA' : ''}`
      : (qui ? `${qui} ${mots[1]}${e.ia === true ? ', avec son IA' : ''}` : mots[2]);
    const texte = i === derniere ? '' : vueTexte(e.texte);
    return `<li><span class="vue-doux">${escHtml(majuscule(quandDit(vueTexte(e.le))))}</span><span class="demande-texte">${
      escHtml(`${fait}${texte ? ` : «\u00a0${texte}\u00a0»` : '.'}`)}</span></li>`;
  }).join('')}</ol>`);
}

/* Ce que son auteur peut faire d'une demande, à côté de son titre : la retirer ;
   d'une règle, aussi la modifier, ou la proposer à tous quand il la gardait. */
function gestesDeLAuteur(d) {
  if (!d.aMoi || !d.gestes.includes('retirer')) return '';
  const geste = (g) => (d.gestes.includes(g) ? `<button type="button" class="vue-btn petit second" data-demande-geste="${g}">${
    g === 'retirer' && d.regle ? 'Retirer la règle' : GESTES_DES_DEMANDES[g].mot}</button>` : '');
  return `<div class="vue-actions"><span class="form-msg" role="status" aria-live="polite"></span>${geste('proposer')}${
    d.regle && d.etat !== 'a_preciser' ? boutonModifier('Modifier') : ''}${geste('retirer')}</div>`;
}

function boutonModifier(mot, plein) {
  return `<button type="button" class="vue-btn petit${plein ? '' : ' second'}" data-regle-modifier>${mot}</button>${
    plein ? '<span class="form-msg" role="status" aria-live="polite"></span>' : ''}`;
}

/* ── Une règle proposée, une table à autoriser ──────────────────────────── */

// La règle telle qu'elle s'appliquera : son texte, sa mesure, et d'où elle vient.
function htmlRegleDemandee(d) {
  const r = d.regle;
  // Le pied d'un « décidé » nomme déjà son domaine.
  const domaine = r.groupe && !(sansAccentVue(r.nature) === 'decide' && r.domaine) ? [`domaine ${escHtml(r.groupe)}`] : [];
  const pied = [natureVue(r.nature)].concat(domaine,
    piedEntree(Object.assign({}, r, { id: null, auteur: '', cree_le: '' }), new Date(), true)).filter(Boolean);
  return carteDemandes('t', deSaMain(d) ? 'Votre règle' : 'La règle', `${htmlTexteRegle(r.texte)}${htmlMesure(r)}
      <p class="dv-entree-pied">${pied.map((m) => `<span>${m}</span>`).join('')}</p>`, gestesDeLAuteur(d));
}

/* Ce que la règle ferait des règles en vigueur qu'elle nomme. Sans numéro, un
   complément s'ajoute à celles de son sujet. */
function effetDeLaRegle(r) {
  const n = r.cibles.length;
  const verbe = { remplace: 'Elle remplacera', retrait: 'Elle retirera', contredit: 'Elle contredit' }[r.relation];
  const vises = verbe ? `${verbe} ${n > 1 ? 'les règles' : 'la règle'}` : `Elle s’ajoutera ${n > 1 ? 'aux règles' : 'à la règle'}`;
  return `${vises} ${ciblesVue(r)}.${r.relation === 'contredit'
    ? ` ${n > 1 ? 'Toutes' : 'Les deux'} resteront en vigueur, marquées « En conflit ».` : ''}`;
}

/* Autour d'une règle, pour qui en décide : ce qu'elle change, les autres règles
   du sujet, un doublon, un domaine qu'elle demande, et l'avis de son IA. */
function htmlAutourDeLaRegle(d) {
  const r = d.regle;
  if (!r || !d.gestes.includes('accepter')) return '';
  const n = r.autres === null ? 0 : r.autres.length;
  const lignes = [
    r.interrompue ? 'Elle a été acceptée, mais son enregistrement s’est arrêté en route. Cliquez sur « Accepter » pour le finir.' : '',
    r.cibles.length ? effetDeLaRegle(r) : '',
    r.autres === null ? 'Les autres règles sur ce sujet n’ont pas pu être lues : il y en a peut-être.' : '',
    n ? `${plurielVue(n, 'autre règle est en vigueur', 'autres règles sont en vigueur')} sur ce sujet : ${autresVue(r.autres)}. `
      + `Celle-ci s’y ajoutera, sans ${n > 1 ? 'les' : 'la'} remplacer.` : '',
    r.doublons.length ? `Peut-être déjà écrit ailleurs : ${doublonsVue(r.doublons)}.` : '',
    perimetreNomme(r) ? `Elle demande le domaine « ${perimetreNomme(r)} ». Son sujet n’y est pas encore : acceptée, elle y sera `
      + 'rangée.' : ''].filter(Boolean);
  if (!lignes.length && !r.relecture) return '';
  return carteDemandes('a', 'Avant de répondre', `${lignes.map((l) => `<p>${escHtml(l)}</p>`).join('')}${
    r.relecture ? htmlRelecture(r.relecture) : ''}`);
}

// Une table à autoriser : ce qu'elle montre, à qui, et sa requête. Refusée, il n'en reste que le nom.
function htmlTableDemandee(d) {
  const x = d.table;
  return carteDemandes('t', d.aMoi ? 'Votre table' : 'La table', `${
    (x.refusee ? [] : direDemandeDonnee(x)).map((l) => `<p>${escHtml(l)}</p>`).join('')}
      <p class="vue-doux"><code>${escHtml(x.table)}</code></p>${htmlRequeteDonnee(x)}`, gestesDeLAuteur(d));
}

/* « Modifier » sa règle : la fenêtre d'écriture, avec ses champs. Ce qu'on peut
   y choisir — les domaines, les natures — vient de « Règles et cap ». */
async function modifierLaRegle(d, bouton) {
  const msg = bouton.parentNode.querySelector('.form-msg');
  bouton.disabled = true;
  direMessage(msg, '');
  const doc = await lireRouteVue('/api/doctrine');
  bouton.disabled = false;
  if (doc.erreur) { direMessage(msg, `Vos règles n’ont pas pu être lues : ${doc.erreur}.`); rendreLeFocus(bouton); return; }
  if (bouton.isConnected !== false) {
    ouvrirEcriture(d.regle.genre, lireDoctrine(doc.data).vivante, Object.assign({ depot: d.depot }, d.regle));
  }
}

// Sous le titre : qui la fait, son numéro, et quand.
function chapoDemande(d) {
  const quand = quandDit(d.creeLe);
  if (d.table) {
    if (d.aMoi) return d.etat === 'en_attente' ? `Votre table à autoriser, ${quand}.` : 'Votre table.';
    return `${quiDemande(d, d.adresse)} Table à autoriser, ${quand}.`;
  }
  if (d.aMoi && d.depot) return `Demande n° ${d.id}, ${A_VOTRE_NOM}, ${quand}.`;
  return `${d.aMoi ? 'Votre demande' : `${quiDemande(d, d.adresse)} Demande`} n° ${d.id}${
    d.aMoi && d.aQui ? `. Envoyée à ${d.aQui}` : ''}, ${quand}.`;
}

function htmlTexteDemande(d) {
  const superadmin = !!(META.compte && META.compte.superadmin);
  return carteDemandes('t', d.aMoi ? 'Votre demande' : 'Sa demande', `<p class="demande-texte">${escHtml(d.texte)}</p>
      ${d.sujet ? `<p class="vue-doux">À propos de <button type="button" class="dv-lien" data-demande-lien="${escHtml(d.sujet.lien)}">${
    escHtml(d.sujet.titre)}</button>${d.periode ? `, ${escHtml(d.periode)}` : ''}</p>` : ''}
      ${d.acces && !d.aMoi && superadmin ? `<p class="vue-doux">C’est une demande d’accès. Pour le donner, changez le profil de cette
        personne dans <button type="button" class="dv-lien" data-demande-admin="comptes">Comptes</button>. Elle verra tout ce que lit
        son nouveau profil : vérifiez-le d’abord dans <button type="button" class="dv-lien" data-demande-admin="profils">Profils</button>.</p>` : ''}`,
  gestesDeLAuteur(d));
}

function htmlPageDemande(d, dit) {
  const [mot, teinte] = etatDit(d);
  const demande = (d.table ? htmlTableDemandee : (d.regle ? htmlRegleDemandee : htmlTexteDemande))(d);
  const verifie = d.verifie ? carteDemandes('v', d.aMoi ? 'Ce que votre IA a vérifié' : 'Ce que son IA a vérifié',
    `<p class="demande-texte">${escHtml(d.verifie)}</p>`) : htmlAutourDeLaRegle(d);
  const reponse = htmlReponseDemande(d) + htmlDecisionDemande(d);
  // Sa propre règle, quand il en décide : il la relit avant de l'accepter.
  const reponseDAbord = d.aMoi && !(d.genre && gestesOfferts(d).length);
  return `<header class="vue-entete"><div>
      <p class="vue-doux"><button type="button" class="dv-lien" data-demandes-liste>← Demandes</button></p>
      <div class="demande-tete"><h1 class="vue-titre" tabindex="-1">${escHtml(d.titre)}</h1>
        <span class="badge-etat ${teinte}">${mot}</span></div>
      <p class="vue-chapo">${escHtml(chapoDemande(d))}</p>
    </div></header>
    ${htmlDit(dit)}
    <p class="form-msg" role="status" aria-live="polite" data-demandes-msg></p>
    ${reponseDAbord ? reponse + demande + verifie : demande + verifie + reponse}
    ${htmlSuiviDemande(d)}`;
}

// Ce qu'un geste vient de faire, dit à qui l'a fait. `fait` : ce que le circuit rend d'une règle.
function suiteDuGeste(geste, d, fait) {
  if (d.aMoi) {
    const la = d.depot ? 'La' : 'Votre';
    if (vueObjet(fait).etat === 'proposee') return `${la} règle est proposée. Elle sera décidée par ${quiDecideVue(fait)}.`;
    if (vueObjet(fait).etat === 'validee') return `${la} règle est acceptée : elle s’applique à tous.`;
    return { repondre: 'Votre réponse est envoyée.', retirer: `${la} ${d.genre ? { regle: 'règle', table: 'table' }[d.genre]
      : 'demande'} est retirée.` }[geste] || 'C’est noté.';
  }
  if (d.parti) return 'C’est noté.';
  return { accepter: `Acceptée${d.genre === 'regle' ? ' : elle s’applique à tous' : ''}. ${d.auteur} le lira dans « Demandes ».`,
    informer: `C’est envoyé. ${d.auteur} le lira dans « Demandes ».`,
    preciser: `Votre question est envoyée. ${d.genre ? `La règle revient ici, sous un nouveau numéro, quand ${d.auteur} l’a modifiée.`
      : `La demande revient ici quand ${d.auteur} a répondu.`}`,
    refuser: `Refusée. ${d.auteur} lira votre raison.`,
    terminer: `Terminée. ${d.auteur} lira votre réponse.` }[geste] || 'C’est noté.';
}

// Ce que le circuit signale d'une règle proposée ou acceptée : un texte proche, ou qui pourra la lire.
function signaleDuGeste(fait) {
  const F = vueObjet(fait);
  const proches = lireDoublons(F.doublons);
  const mot = motVue(F.avertissement);
  return `${proches.length ? ` Peut-être déjà écrit ailleurs : ${doublonsVue(proches)}.` : ''}${mot ? ` ${majuscule(mot)}.` : ''}`;
}

/* ── Lire, poser, répondre ──────────────────────────────────────────────── */

async function rendreDemandes(board, _cle, sous) {
  const id = /^(table-)?[1-9]\d{0,9}$/.test(sous || '') ? sous : '';
  const dit = _ditDemandes;
  _ditDemandes = null;
  currentSubtab = id || null;
  board.innerHTML = '<div class="vue vue-demandes"><div class="demandes-contenu"><p class="loading">chargement…</p></div></div>';
  return chargerDemandes(board.querySelector('.vue-demandes'), id, dit);
}

// Retour à la liste, qui dit ce qui vient de se passer.
function direSurLaListe(dit) {
  _ditDemandes = dit;
  ouvrirDemande('');
}

/* La liste, une demande, ou une table à autoriser : elle n'a pas de route à
   elle, la liste la porte. */
async function lireDemandesDe(id) {
  const table = id.startsWith('table-') ? Number(id.slice(6)) : 0;
  const r = await jfetchSur(id && !table ? `/api/demandes/${id}` : '/api/demandes', { method: 'GET' });
  if (!r.ok || !table) return r;
  const D = vueObjet(r.data);
  const d = vueTableau(D.a_decider).concat(vueTableau(D.miennes)).map(vueObjet).find((x) => x.genre === 'table' && x.id === table);
  if (d) return { ok: true, status: 200, data: Object.assign({}, d, { compteur: D.compteur }) };
  return D.tables_muettes === true ? { ok: false, status: 503, data: { error: 'vos données ne répondent pas' } }
    : { ok: false, status: 404, data: {} };
}

async function chargerDemandes(racine, id, dit) {
  const seq = ++_seqDemandes;
  const contenu = racine.querySelector('.demandes-contenu');
  const r = await lireDemandesDe(id);
  // Une réponse tardive n'écrase ni la page suivante, ni un rendu plus récent.
  if (seq !== _seqDemandes || !racine.parentNode) return;
  if (r.status === 401) { location.reload(); return; }
  if (r.ok) { poserDemandes(racine, id, r.data, dit); return; }
  // Un geste l'a fait partir d'ici (quelqu'un a répondu avant) : la liste le dit.
  if (id && dit && r.status === 404) { direSurLaListe(dit); return; }
  contenu.innerHTML = `${dit ? `<p class="vue-alerte" role="alert">${escHtml(dit.texte)}</p>` : ''}
    <p class="vue-alerte" role="alert">${r.status === 404 ? 'Cette demande n’existe pas, ou vous n’y avez pas accès.'
    : `Les demandes n’ont pas pu être lues : ${escHtml(erreurDe(r))}`}</p><div class="vue-actions">${
  id ? '<button type="button" class="vue-btn petit second" data-demandes-liste>Toutes les demandes</button>' : ''}${
  r.status === 404 ? '' : '<button type="button" class="vue-btn petit second" data-demandes-reessayer>Réessayer</button>'}</div>`;
  contenu.querySelectorAll('[data-demandes-liste]').forEach((b) => { b.onclick = () => ouvrirDemande(''); });
  const encore = contenu.querySelector('[data-demandes-reessayer]');
  if (encore) encore.onclick = () => chargerDemandes(racine, id, dit);
}

/* La règle modifiée dans sa fenêtre a un nouveau numéro : la page derrière la
   montre, et l'adresse le dit, sans showTab. */
function suivreLaDemande(numero) {
  const page = currentTab === 'demandes' && numero ? document.querySelector('.vue-demandes') : null;
  if (!page) return null;
  currentSubtab = String(numero);
  if (vueActive('demandes') && typeof history !== 'undefined' && history && typeof history.replaceState === 'function') {
    history.replaceState(history.state, '', `#demandes/${numero}`);
  }
  return chargerDemandes(page, currentSubtab);
}

/* La liste (`id` vide), ou une demande. Ce qu'on y lit est lu : le nombre de la
   barre suit. `dit` : ce qu'un geste vient de faire, `{ texte, refus }` ; `ecrit`,
   ce que la personne avait écrit quand quelqu'un d'autre a répondu avant elle. */
function poserDemandes(racine, id, data, dit) {
  const contenu = racine.querySelector('.demandes-contenu');
  const d = id ? demandeLue(data) : null;
  const devance = d && dit && dit.ecrit !== undefined && d.repondAutre && !['en_attente', 'retiree'].includes(d.etat);
  contenu.innerHTML = d ? htmlPageDemande(d, devance ? { refus: true,
    texte: `${d.repondPar || 'Quelqu’un'} a répondu avant vous.${dit.ecrit}` } : dit) : htmlDemandesDuCompte(data, dit);
  majNombreDemandes(vueObjet(data).compteur);
  contenu.querySelectorAll('[data-demandes-liste]').forEach((b) => { b.onclick = () => ouvrirDemande(''); });
  contenu.querySelectorAll('[data-demande]').forEach((b) => {
    b.onclick = (ev) => { if (ev) ev.preventDefault(); ouvrirDemande(b.getAttribute('data-demande')); };
  });
  contenu.querySelectorAll('[data-demande-phrase]').forEach((b) => {
    b.onclick = () => copierLaPhrase(b, d ? null : contenu.querySelector('[data-demandes-msg]'));
  });
  contenu.querySelectorAll('[data-demande-lien]').forEach((b) => {
    b.onclick = async () => {
      if (!await ouvrirLienDemande(b.getAttribute('data-demande-lien'))) {
        const msg = contenu.querySelector('[data-demandes-msg]');
        direMessage(msg, CHIFFRE_NEUF);
        montrerMessage(msg);
      }
    };
  });
  contenu.querySelectorAll('[data-demande-admin]').forEach((b) => {
    b.onclick = () => ouvrirAdministration(b.getAttribute('data-demande-admin'));
  });
  contenu.querySelectorAll('[data-demande-neuve]').forEach((b) => { b.onclick = () => ouvrirNouvelleDemande(); });
  if (d) brancherGestesDemande(racine, d);
  const chiffre = contenu.querySelector('[data-demande-chiffre]');
  if (chiffre) poserChiffreDemande(chiffre).catch(() => { /* la réponse se lit sans lui */ });
  rendreLeFocus(contenu.querySelector('[data-demande-dit]') || contenu.querySelector('.vue-titre'));
  const vues = d ? [d] : ['miennes', 'a_traiter'].flatMap((cle) => vueTableau(vueObjet(data)[cle]).map(demandeLue));
  if (vues.some((x) => x.aMoi && x.repondLe && !x.lue)) direDemandesLues(Number(id));
}

// Sans réponse du serveur, le nombre reste : la prochaine lecture le reprendra.
async function direDemandesLues(id) {
  const r = await jfetchSur('/api/demandes/lues', { method: 'POST', body: JSON.stringify(id ? { id } : {}) });
  if (r.ok) majNombreDemandes(vueObjet(r.data).compteur);
}

/* L'envoi d'un geste. Une table se décide par `/api/donnees` : retirer la
   sienne, c'est la refuser. */
function envoyerGeste(d, geste, texte) {
  const [url, corps] = d.table
    ? [`/api/donnees/demandes/${d.id}/${geste === 'autoriser' ? 'autoriser' : 'refuser'}`, texte ? { raison: texte } : {}]
    : [`/api/demandes/${d.id}`, texte ? { geste, texte } : { geste }];
  return jfetchSur(url, { method: 'POST', body: JSON.stringify(corps) });
}

/* Quelqu'un est passé avant, ou le geste ne se fait plus tel quel : la phrase à
   dire. Le serveur l'explique pour une règle et pour une table. */
function direDepasse(r, d, ecrit) {
  if (r.status === 404) {
    return `Vous ne pouvez plus y répondre : elle a eu sa réponse, elle a été retirée, ou votre profil ne la lit plus.${ecrit}`;
  }
  if (Array.isArray(vueObjet(r.data).existant)) return SUJET_CHANGE;
  return d.genre ? `${erreurDe(r)}${ecrit}` : `Cette demande a changé entre-temps. La voici à jour.${ecrit}`;
}

function brancherGestesDemande(racine, d) {
  const contenu = racine.querySelector('.demandes-contenu');
  const figer = (oui) => contenu.querySelectorAll('[data-demande-geste], [data-demande-annuler], [type="submit"]')
    .forEach((b) => { b.disabled = oui; });
  const envoyer = async (geste, texte, bouton, msg) => {
    figer(true);
    direMessage(msg, geste === 'autoriser' ? 'En cours…' : '', true);
    const r = await envoyerGeste(d, geste, texte);
    figer(false);
    if (r.status === 401) { location.reload(); return; }
    if (!racine.parentNode) return;
    // Elle a changé entre-temps : la page se relit, et rend ce que la personne avait écrit.
    if (r.status === 409 || r.status === 404) {
      const ecrit = texte ? ` Vous aviez écrit : « ${texte} »` : '';
      await chargerDemandes(racine, d.cle, { refus: true, texte: direDepasse(r, d, ecrit), ecrit });
      return;
    }
    if (!r.ok) {
      direMessage(msg, r.status ? erreurDe(r, TEXTE_MUET) : (texte ? TEXTE_MUET : ECRITURE_MUETTE));
      rendreLeFocus(bouton);
      return;
    }
    // Décidée, une table n'a plus de page.
    if (d.table) {
      direSurLaListe({ texte: geste === 'autoriser' ? issueDonnee('Table autorisée', vueObjet(r.data)) : suiteDuGeste(geste, d) });
      return;
    }
    const { fait } = vueObjet(r.data);
    poserDemandes(racine, d.cle, r.data, { texte: suiteDuGeste(geste, d, fait) + signaleDuGeste(fait) });
  };
  const brancherForme = (form) => {
    const geste = form.getAttribute('data-demande-forme');
    form.onsubmit = (ev) => {
      if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
      const texte = texteDuChamp(form, 'texte').trim();
      const msg = form.querySelector('.form-msg');
      if (!texte) { direMessage(msg, GESTES_DES_DEMANDES[geste].manque); return null; }
      return envoyer(geste, texte, form.querySelector('[type="submit"]'), msg);
    };
  };
  contenu.querySelectorAll('[data-demande-forme]').forEach(brancherForme);
  contenu.querySelectorAll('[data-regle-modifier]').forEach((b) => { b.onclick = () => modifierLaRegle(d, b); });
  const choix = contenu.querySelector('[data-demande-choix]');
  const zone = contenu.querySelector('[data-demande-zone]');
  contenu.querySelectorAll('[data-demande-geste]').forEach((b) => {
    const geste = b.getAttribute('data-demande-geste');
    const msg = b.parentNode.querySelector('.form-msg');
    b.onclick = () => {
      // Sa propre demande se dit faite sans un mot : personne n'attend la réponse.
      if (!GESTES_DES_DEMANDES[geste].question || d.aMoi) {
        const retrait = d.regle ? `Retirer cette règle ? ${d.depot ? '' : 'Votre IA ne s’en servira plus. '}C’est définitif.`
          : 'Retirer cette demande ? Personne n’y répondra plus.';
        return geste !== 'retirer' || demander(retrait) ? envoyer(geste, '', b, msg) : null;
      }
      choix.hidden = true;
      zone.innerHTML = formeDemande(geste, d);
      const form = zone.querySelector('form');
      brancherForme(form);
      form.querySelector('[data-demande-annuler]').onclick = () => {
        zone.innerHTML = '';
        choix.hidden = false;
        focaliser(b);
      };
      focaliser(form.querySelector('textarea'));
      return null;
    };
  });
}

/* ── « Nouvelle demande » ───────────────────────────────────────────────── */

/* Dépose une demande. `C` : `sujet` (un chiffre), `periode` (celle qu'on a sous les yeux), `acces` (il manque un
   droit). → la demande lue ; ou la phrase du refus ; null : la session est fermée, la page se recharge. */
async function deposerDemande(C, texte) {
  const r = await jfetchSur('/api/demandes', { method: 'POST',
    body: JSON.stringify({ texte, sujet: C.sujet || null, periode: C.periode || null, acces: C.acces === true }) });
  if (r.status === 401) { location.reload(); return null; }
  if (!r.ok) return r.status ? erreurDe(r, TEXTE_MUET) : TEXTE_MUET;
  return demandeLue(r.data);
}

/* Un chiffre que son profil ne lit pas (403) : la demande part de là où la
   personne le découvre, avec ce qu'elle voyait écrit — qui l'accorde ne lit
   pas toujours ce chiffre. `cle` vide : aucune carte ne lui est ouverte. */
function offreDAcces(e, cle) {
  return e && e.status === 403 && demandesServies()
    ? ` <button type="button" class="dv-lien" data-demander-acces="${escHtml(cle)}">Demander l’accès</button>` : '';
}

function brancherAcces(racine) {
  racine.querySelectorAll('[data-demander-acces]').forEach((b) => {
    const cle = b.getAttribute('data-demander-acces');
    b.onclick = () => {
      fermerFenetreKpi();
      ouvrirNouvelleDemande({ acces: true, sujet: cle, texte: cle ? `Je voudrais voir « ${titreCarte(cle)} ». ` : '' });
    };
  });
}

/* Un seul champ, avec les mots de la personne. `contexte` : `acces` quand il
   lui manque un droit, sur le chiffre `sujet` ; `texte`, ce qu'elle a déjà
   tapé. Ce qui ne va pas dans un chiffre se dit dans son panneau
   (ouvrirSignalement). */
function ouvrirNouvelleDemande(contexte) {
  const C = vueObjet(contexte);
  const body = ouvrirDialogue('Nouvelle demande');
  const question = C.acces ? 'Que voulez-vous voir, et pourquoi ?' : 'De quoi avez-vous besoin ?';
  body.innerHTML = `<form class="dv-form" data-demande-ecrire autocomplete="off">
      <label>${question}<textarea name="texte" maxlength="4000" rows="4"${C.acces ? ''
    : ' placeholder="Chaque lundi, il me faut les ventes de la semaine, par vendeur."'}>${escHtml(C.texte || '')}</textarea></label>
      <div class="dv-form-pied"><button type="submit" class="vue-btn petit">Envoyer</button>
        <span class="form-msg" role="status" aria-live="polite"></span></div>
      <p class="dv-aide">Elle part à la personne qui peut vous répondre.</p>
    </form>`;
  const form = body.querySelector('form');
  const champ = form.querySelector('textarea');
  const msg = form.querySelector('.form-msg');
  const bouton = form.querySelector('[type="submit"]');
  form.onsubmit = async (ev) => {
    if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
    const texte = texteDuChamp(form, 'texte').trim();
    if (!texte) { direMessage(msg, 'Écrivez votre demande.'); return; }
    bouton.disabled = true;
    direMessage(msg, '');
    const d = await deposerDemande(C, texte);
    bouton.disabled = false;
    if (d === null) return;
    if (typeof d === 'string') { direMessage(msg, d); rendreLeFocus(bouton); return; }
    // La fenêtre a pu être fermée, ou rouverte sur autre chose, pendant l'envoi.
    if (form.parentNode) direDemandeEnvoyee(body, d);
    const page = currentTab === 'demandes' && !currentSubtab ? document.querySelector('.vue-demandes') : null;
    if (page) await chargerDemandes(page, '');
  };
  focaliser(champ);
  // Un texte déjà posé se continue : le curseur se met au bout.
  if (C.texte && champ.setSelectionRange) champ.setSelectionRange(champ.value.length, champ.value.length);
  return form;
}

// Qui répond aux demandes se répond à lui-même : la sienne ne part nulle part, elle l'attend.
function direDemandeEnvoyee(body, d) {
  const aLui = d.etat === 'acceptee';
  const suite = aLui ? 'Elle vous attend dans « Demandes ».'
    : `${d.aQui ? `${d.aQui} va vous répondre. ` : ''}Vous suivez la réponse dans « Demandes ».`;
  $('#info-title').textContent = `Votre demande est ${aLui ? 'enregistrée' : 'envoyée'}`;
  body.innerHTML = `<div class="vue-envoyee" role="status">${iconeVue('coche')}<div>${escHtml(suite)}</div></div>
    <div class="dv-form-pied"><button type="button" class="vue-btn petit second" data-demande="${d.id}">Voir ma demande</button></div>`;
  const voir = body.querySelector('[data-demande]');
  voir.onclick = () => { fermerDialogue(); ouvrirDemande(d.id); };
  focaliser(voir);
}

registerVue('demandes', rendreDemandes);
