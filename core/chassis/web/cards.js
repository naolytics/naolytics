/* La BIBLIOTHÈQUE DE CARTES — le châssis (MANAGED par doctrine-core).

   Tous les types de cartes vivent ICI, et seulement ici. Une
   instance ne modifie pas un composant : elle le consomme, et une
   amélioration s'écrit dans le core puis redescend partout — c'est la
   valeur du partage (docs/method/methode.md, § 6). Recopié d'une instance à
   l'autre, un composant ne s'améliorerait qu'à un endroit.

   Le contrat : un composant ne connaît AUCUN libellé métier — les mots
   viennent du payload du KPI ou d'une déclaration du registre, comme les
   couleurs viennent des jetons. Chargé APRÈS core.js, AVANT app.js.
   Tout est en script global.

   Les TYPES GÉNÉRIQUES (section « LES CARTES GÉNÉRIQUES », en fin de
   fichier) et leur payload. Tout est facultatif sauf ce qui est dit ; un
   texte (`*_txt`, `libelle`, `note`…) s'affiche tel quel, échappé ; un
   état (`etat`) est `bon` | `moyen` | `mauvais` | `info` | `neutre` (ou
   leurs synonymes `fait`, `atteint`, `en_cours`, `retard`, `bloque`,
   `decide`, `a_faire`) ou un nom de jeton (`serie-3`, `bleu`) ; un
   `format` est `eur` | `eur_k` | `pct` (fmtValeur). Toute carte accepte
   `note` (une ligne sous le rendu ; d'une jauge, dans son panneau) et `vide_txt` (la phrase quand il n'y a
   rien à montrer ; pour la chaleur, le texte d'une case vide) ; une charge
   `{error}` se dit comme partout.

   · jauge (largeur 3) — un chiffre, sa tendance, sa cible :
     {value, unit, valeur_txt, delta_pct, delta_abs (l'écart en valeur, dans
      l'unité du chiffre, ou `delta_abs_unite`), good_direction: up|down, subtitle,
      objectif, objectif_txt, echelle: [a, b], echelle_txt: [a, b],
      etat, etat_txt, serie: [n…] (l'étincelle), repere: {min, max, libelle,
      sens, tolerance}}. Sans `etat`, le repère juge la valeur.
   · cascade (largeur 6) — d'un départ à une arrivée, ce que chaque étape
     ajoute ou retire :
     {etapes: [{libelle, valeur, type: depart|total|arrivee (sinon un pas),
      etat, valeur_txt, sous_txt, acquis (la part acquise d'un pas visé)}],
      format, hauteur, legende: [{texte, etat, forme: 'visee'}]}.
   · chaleur (largeur 12) — une grille lignes × colonnes :
     {colonnes: [txt], lignes: [txt], cellules: [[{valeur_txt, sous_txt,
      ecart_txt, repere_txt, etat, titre} | null]], vide_txt (une case vide ;
      défaut « — »), legende: [{texte, etat}]}. Une seule ligne, huit colonnes
     au plus : des chiffres côte à côte, chacun ce qu'il a fait (`ecart_txt`,
     teinté de son état) et face à quoi (`repere_txt`).
   · classement (largeur 6) — des lignes rangées, une barre chacune :
     {lignes: [{libelle, valeur, valeur_txt, etat, chip, chip_etat,
      detail}], max, format, total_txt}.
   · compte_resultat (largeur 12) — des postes mois par mois, sommés sur la
     période, en trois vues (le compte, la cascade, mois par mois) :
     {mois: [AAAA-MM], valeurs: {cle: [n par mois]} ou scenarios: {sc: {cle:
      […]}} + libelles_scenarios: [[sc, libellé]] + scenario_defaut,
      phases: {mois: reel|prevision|preparation} ou prevus: [mois] —
       `preparation` : un mois RÉEL hors de l'activité courante (amorçage,
       mise en route, arrêt), dit sous son mois, jamais hachuré ; son mot
       vient de `libelles.preparation`,
      postes: [{libelle, cle | cles: […], groupe, style: produit|charge|
       sous_total|resultat|dont, nature, repere (nom ou objet), base (la
       sous-base du repère), base_txt}],
      groupes: [{id, titre, total (le libellé du sous-total), repere, base,
       base_txt}],
      base: cle | [cles] (ce qui vaut 100 % : la colonne « part »),
      reperes: {nom: {min, max, libelle, sens: bas|haut|entre, tolerance}},
      cascade: [{libelle, cle | cles | groupe, type: depart|total|arrivee,
       signe, etat}], lignes_mois: [{libelle, cle | cles | groupe, style}],
      vues: [[compte|cascade|mois, libellé]], vue_defaut, format, decimales,
      libelles: {poste, montant, part, part_suffixe, repere, reel, prevu,
       scenario, vue, mois_reels, mois_prevus, prevision, preparation,
       hors_periode, sans_base, compte, cascade, mois}, masquer_nuls (un
       poste simple nul se tait, sauf `toujours`), periode: true (suit la
       période)}.
     Une étape de cascade retranche son montant (`signe` -1) ; un bout
     (départ, total, arrivée) le pose tel quel. Une valeur absente (null)
     n'est jamais un zéro (`nombreCarte`) : une case dont rien n'est connu
     se lit « — », et un mois où la base n'a aucune valeur connue reste
     dans la vue mois par mois mais sort des totaux, de la part, des
     repères et de la cascade — le résumé le dit (`libelles.sans_base`).
   · mensuel (largeur 12) — un tableau qui suit la période, sa ligne TOTAL
     agrégée sur les mois retenus : son contrat est en tête de sa section,
     « LE TABLEAU MENSUEL », plus bas.

   Les graphiques (line, bar) ont leur contrat dans core.js (renderChart) :
   couleurs par nom, états et infobulles par point, références, seconde
   mesure, chiffre en tête, réel/prévu. Les repères se jugent tous par
   jugerRepere.

   Le tableau (`table`) et le chiffre (`scalar`) ont le leur dans core.js
   (« LE TEXTE D'UNE CHARGE », « LE TEXTE D'UN TABLEAU ») : leurs textes
   s'échappent ; du HTML ne s'y pose que déclaré (`{html}`), un lien par
   `{text, href}`. */

/* LE TEXTE DES CARTES board, roadmap, charge, alerte, insights et funnel :
   du texte, dont les chevrons s'échappent (`texteHtml`). Une mise en forme
   nue y reste : <strong>, <em>, <b> et <i>, sans attribut ni balise dedans.
   <code> et <span> n'y mettent rien en forme : elles s'ôtent, leur texte reste.

   Cinq champs font exception, `badge`, `blocs`, `pied`, `total` (d'un
   board) et `survol` : le module y compose du HTML, et y échappe lui-même
   ce qu'il a lu en base. */
const MISE_EN_FORME = /<(strong|em|b|i)>[^<>]*<\/\1>/g;
function texteEnrichi(v) {
  const t = String(v === null || v === undefined ? '' : v).replace(/<\/?(?:code|span)\b[^<>]*>/g, '');
  let out = '';
  let fin = 0;
  for (const m of t.matchAll(MISE_EN_FORME)) {
    out += phraseHtml(t.slice(fin, m.index)) + m[0];
    fin = m.index + m[0].length;
  }
  return out + phraseHtml(t.slice(fin));
}

/* Une valeur rangée dans un attribut, telle que `dataset` la rendra. */
const enAttribut = (v) => escHtml(JSON.stringify(v));
/* Une valeur posée dans un `style` : coupée au premier « ; », elle n'y ajoute
   pas une autre règle. */
const enStyle = (v) => escHtml(String(v ?? '').split(';')[0]);

// --- Le board (type "board") : des colonnes de cartes, pas un tableau -------
// Chacune se lit d'un coup d'œil, sans défilement interne.
// Payload : {cols, colonnes:[{titre, couleur, note, cartes:[{...}]}]}
function renderBoard(el, d) {
  const carte = (k, couleurDefaut) => {
    const chips = (k.chips || []).map((p) => `<span class="rm-chip ${escHtml(p.classe || '')}">${texteEnrichi(p.texte)}</span>`).join('');
    const blocs = (k.blocs || []).map((b) => `<div class="bcard-bloc">${b}</div>`).join('');
    const resp = k.responsable
      ? `<span class="bcard-resp"><span class="ini">${initiales(k.responsable)}</span>${texteEnrichi(k.responsable)}</span>` : '';
    const pied = (resp || k.pied) ? `<div class="bcard-pied">${resp}${k.pied || ''}</div>` : '';
    // Le détail va au survol : la carte reste lisible à la projection, la
    // profondeur reste accessible à la question.
    const survol = k.survol ? ` data-survol="${enAttribut(k.survol)}"` : '';
    return `<div class="bcard${k.survol ? ' surv' : ''}" style="--c:${enStyle(k.couleur || couleurDefaut)}"${survol}>
        <div class="bcard-head"><h5>${texteEnrichi(k.titre)}</h5>${k.badge || ''}</div>
        ${k.objectif ? `<div class="obj">${texteEnrichi(k.objectif)}</div>` : ''}
        ${chips ? `<div class="bcard-chips">${chips}</div>` : ''}
        ${k.pourquoi ? `<div class="pourquoi">${texteEnrichi(k.pourquoi)}</div>` : ''}
        ${blocs}${pied}</div>`;
  };
  // Mode GRILLE : toutes les cartes à plat. Préféré quand les groupes sont
  // très déséquilibrés, où des colonnes gâcheraient la largeur.
  const corps = d.cartes
    ? `<div class="rm-board" style="--cols:${enStyle(d.cols || 3)}">
         ${d.cartes.map((k) => carte(k, d.couleur)).join('')}</div>`
    : `<div class="rm-board" style="--cols:${enStyle(d.cols || d.colonnes.length)}">
         ${d.colonnes.map((c) => `<div class="rm-bcol${c.compact ? ' compact' : ''}" style="--c:${enStyle(c.couleur)}">
            <div class="rm-bcol-head"><span class="pt"></span><h4>${texteEnrichi(c.titre)}</h4>
            ${c.note ? `<span class="somme">${texteEnrichi(c.note)}</span>` : ''}<span class="n">${c.cartes.length}</span></div>
            <div class="bcards">${c.cartes.length
              ? c.cartes.map((k) => carte(k, c.couleur)).join('')
              : '<div class="bcard vide">—</div>'}</div></div>`).join('')}</div>`;
  el.innerHTML = corps + (d.total ? `<div class="board-total">${d.total}</div>` : '')
    + (d.survol ? '<div class="rm-carte" hidden></div>' : '');
  if (d.survol) brancherSurvol(el);
  // Les liens [data-gokpi] (« Vérifier : <KPI> → ») sont pris en charge par le
  // délégué installé au démarrage — les rebrancher ici les ferait tirer deux fois.
}

// Survol partagé board/frise : une carte flottante qui suit l'élément et reste
// dans la zone visible (installerCarteFlottante). Ancrée sur le conteneur,
// sinon elle remonte au body (contexte de positionnement différent en mode
// présentation).
function brancherSurvol(el) {
  const carte = el.querySelector('.rm-carte');
  if (!carte) return;
  el.style.position = 'relative';
  installerCarteFlottante(el, carte, [
    ['.bcard[data-survol]', (c) => JSON.parse(c.dataset.survol)],
    ['.rm-parque[data-survol]', (s) => s.dataset.survol],
  ]);
}

function initiales(nom) {
  return String(nom).replace(/[^\p{L} ]/gu, '').split(/\s+/).filter(Boolean)
    .slice(0, 2).map((m) => m[0].toUpperCase()).join('');
}

// --- La frise de roadmap (type "roadmap") -----------------------------------

// La carte de détail d'une barre vient du SERVEUR (`p.survol`) : c'est la même
// que celle des boards, avec la prochaine étape, l'échéance, les blockers, les
// risques et les métriques vivantes : un même objet ne se rend qu'une fois.
function friseDetail(p) {
  return p.survol
    // Payload sans `survol` : on le dit au lieu d'ouvrir une carte vide. Le
    // prochain calcul du KPI l'efface.
    || `<div class="rm-carte-head"><strong>${texteEnrichi(p.titre)}</strong></div>
        <div class="rm-t-muted">Détail indisponible : ce KPI a été calculé
        avant l'ajout de la carte. Cliquez sur « Recalculer ».</div>`;
}

// --- Plan de charge : grille personne × mois -------------------------------
// Une case = un mois pour une personne, teintée par le nombre de chantiers
// simultanés. Le creux se voit autant que la surcharge — c'est ce qui permet
// de décider à qui confier la ligne suivante. Quels chantiers : au survol.
function renderCharge(el, d, big = false) {
  el.style.position = 'relative';
  const labelW = big ? 220 : 170;
  const head = d.mois.map((m) => `<div class="ch-mois${
    m === d.mois_courant ? ' now' : ''}">${fmtMois(m)}</div>`).join('');
  const lignes = d.personnes.map((p) => {
    const cells = p.cellules.map((c, i) => {
      // Le détail passe par la carte flottante (survol + clic pour épingler),
      // pas par un `title` natif : lent à apparaître et tronqué.
      const surv = c.survol ? ` data-survol="${enAttribut(c.survol)}"` : '';
      return `<div class="ch-cell ${escHtml(c.etat)}${d.mois[i] === d.mois_courant ? ' now' : ''}"${surv}>
              ${c.n ? texteEnrichi(c.n) : ''}</div>`;
    }).join('');
    return `<div class="ch-ligne">
        <div class="ch-nom" title="${escHtml(p.occupes)} mois occupés · pic ${escHtml(p.pic)}">${texteEnrichi(p.nom)}</div>
        <div class="ch-piste">${cells}</div></div>`;
  }).join('');
  el.innerHTML = `<div class="ch-legende">
      <span><i class="lg libre"></i>libre</span>
      <span><i class="lg ok"></i>1 chantier</span>
      <span><i class="lg tendu"></i>${texteEnrichi(d.seuils.tendu)} : tendu</span>
      <span><i class="lg surcharge"></i>${texteEnrichi(d.seuils.surcharge)} et plus : surcharge</span>
    </div>
    <div class="ch-grille" style="--lw:${labelW}px;--n:${d.mois.length}">
      <div class="ch-ligne ch-head"><div class="ch-nom"></div>
        <div class="ch-piste">${head}</div></div>
      ${lignes}
    </div>
    ${d.note ? `<div class="board-total">${texteEnrichi(d.note)}</div>` : ''}
    <div class="rm-carte" hidden></div>`;
  installerCarteFlottante(el, el.querySelector('.rm-carte'),
                          [['.ch-cell[data-survol]', (c) => JSON.parse(c.dataset.survol)]]);
  estomperLesBords(el);
}

function renderRoadmap(el, d, key, big = false) {
  // La carte de survol se positionne dans ce conteneur : il doit l'ancrer,
  // sinon elle remonte au body (contexte différent en présentation).
  el.style.position = 'relative';
  const n = d.mois.length;
  const labelW = big ? 300 : 250;
  const head = d.mois.map((m) => `<div class="rm-mois${
    m === d.mois_courant ? ' now' : ''}">${fmtMois(m)}</div>`).join('');
  let rows = '';
  for (const cat of d.categories) {
    if (!cat.projets.length) continue;
    rows += `<div class="rm-cat" style="--c:${enStyle(cat.couleur)}">
        <span class="rm-pastille"></span>${texteEnrichi(cat.label)}
        <span class="rm-cat-n">${cat.projets.length}</span></div>`;
    for (const p of cat.projets) {
      const span = p.fin_idx - p.debut_idx + 1;
      rows += `<div class="rm-ligne">
        <div class="rm-titre" title="${texteHtml(p.pourquoi || '').replace(/"/g, '&quot;')}">${texteEnrichi(p.titre)}</div>
        <div class="rm-piste">
          ${d.mois.map((m, i) => `<div class="rm-cell${m === d.mois_courant ? ' now' : ''}" style="grid-column:${i + 1}"></div>`).join('')}
          <div class="rm-barre st-${escHtml(p.statut)}${p.externe ? ' ext' : ''}${p.deborde_avant ? ' av' : ''}${p.deborde_apres ? ' ap' : ''}"
               style="--c:${enStyle(cat.couleur)}; grid-column:${enStyle(p.debut_idx + 1)} / span ${enStyle(span)}"
               data-p="${enAttribut(friseDetail(p))}">
            ${p.jo != null
              ? `<span class="rm-charge">${fmtHtml(p.jo)} JO · ${texteEnrichi(p.equipe)} pers.</span>`
              : ''}
            <span class="rm-taille">${texteEnrichi(p.taille)}</span>
          </div>
        </div>
      </div>`;
    }
  }
  // L'avancement lu dans un outil externe est facultatif : il se lit au survol
  // d'une barre quand il est là, et son absence ne pose aucun bandeau d'erreur.
  el.innerHTML = `<div class="rm-frise${big ? ' big' : ''}"
      style="--label-w:${labelW}px; --n:${n}">
      <div class="rm-entete"><div class="rm-titre rm-legende">${d.maj ? `mis à jour le ${texteEnrichi(d.maj)}` : ''}</div>
      <div class="rm-piste rm-mois-row">${head}</div></div>
      ${rows}
    </div>
    <div class="rm-pied">
        <span class="rm-lg st-en_cours">en cours</span>
        <span class="rm-lg st-suivi">suivi</span>
        <span class="rm-lg st-prevu">prévu</span>
        <span class="rm-lg st-pause">en pause</span>
        <span class="rm-lg st-livre">livré</span>
        <span class="rm-sep"></span>
        <span>S ~1 semaine · M ~2 semaines · L ~1 mois · XL ~3 mois
          — charge = personnes × jours ouvrés de la période</span>
    </div>
    <div class="rm-carte" hidden></div>`;

  // Survol d'une barre : aperçu ; clic : épinglé (mêmes règles que le board,
  // sinon impossible de suivre un lien).
  installerCarteFlottante(el, el.querySelector('.rm-carte'),
                          [['.rm-barre', (b) => JSON.parse(b.dataset.p)]]);
  estomperLesBords(el);
}

// --- L'organigramme (type "orgchart") --------------------------------------
//
// Des cartes reliées par des traits, une vue par direction, reconstruites à
// chaque calcul depuis les rattachements de la source.
//
// Deux vues, parce qu'un grand arbre déployé d'un coup fait des mètres de
// large et ne se lit pas : « Direction » montre les premiers niveaux, et
// chaque direction montre son équipe complète, précédée de son rattachement
// hiérarchique.
function renderOrga(el, d, big = false) {
  const parId = new Map(d.noeuds.map((n) => [n.id, n]));
  const enfants = new Map();
  for (const n of d.noeuds) {
    if (n.parent !== null && parId.has(n.parent)) {
      if (!enfants.has(n.parent)) enfants.set(n.parent, []);
      enfants.get(n.parent).push(n.id);
    }
  }
  const profondeur = new Map();
  const marquer = (id, p) => {
    profondeur.set(id, p);
    (enfants.get(id) || []).forEach((k) => marquer(k, p + 1));
  };
  d.racines.forEach((r) => marquer(r, 0));

  const replies = new Set();   // nœuds volontairement fermés
  let vue = 'direction';

  const chips = [`<button class="og-chip active" data-vue="direction">Comité de direction</button>`]
    .concat(d.departements.map((dep) => `<button class="og-chip" data-vue="${escHtml(dep.id)}"
        style="--c:${enStyle(dep.couleur)}"><i></i>${escHtml(dep.nom)}
        <span class="og-chip-n">${escHtml(dep.n)}</span></button>`)).join('');

  // Le PDF appartient à l'instance : la carte en donne l'URL (`pdf`), le
  // châssis ne fait que la télécharger. Sans URL, pas de bouton.
  async function telecharger(btn) {
    const libelle = btn.textContent;
    btn.disabled = true;
    btn.title = '';
    btn.textContent = 'génération…';
    try {
      const r = await fetch(d.pdf);
      if (!r.ok) {
        // La phrase du serveur dit la CAUSE (Chrome absent, droits RH) : au survol du bouton. Sans phrase, rien.
        const j = await r.json().catch(() => null);
        btn.title = j && typeof j.error === 'string' ? j.error : '';
        throw new Error(`${r.status}`);
      }
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = (r.headers.get('content-disposition') || '')
        .match(/filename="?([^";]+)/)?.[1] || 'organigramme.pdf';
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      btn.textContent = 'PDF non créé : réessayez';
      console.error('export organigramme :', e.message);
      setTimeout(() => { btn.textContent = libelle; btn.disabled = false; }, 4000);
      return;
    }
    btn.textContent = libelle;
    btn.disabled = false;
  }

  // Chaîne de rattachement d'un nœud jusqu'à la racine : c'est elle qui situe
  // une direction dans l'entreprise.
  const ancetres = (id) => {
    const out = [];
    let n = parId.get(id);
    while (n && n.parent !== null && parId.has(n.parent)) {
      out.push(n.parent);
      n = parId.get(n.parent);
    }
    return out;
  };

  function visibles() {
    if (vue === 'direction') {
      // Deux niveaux seulement : la vue de direction. Descendre plus bas
      // ici rendait l'arbre plus large que l'écran, donc la vue s'ouvrait sur
      // du vide — la racine, centrée, tombait hors champ. Le détail de chaque
      // équipe est à un clic, dans la vue de sa direction.
      return new Set(d.noeuds.filter((n) => profondeur.get(n.id) <= 1).map((n) => n.id));
    }
    const dep = Number(vue);
    const set = new Set();
    for (const n of d.noeuds) {
      if (n.dept_id === dep) {
        set.add(n.id);
        ancetres(n.id).forEach((a) => set.add(a));
      }
    }
    return set;
  }

  function carte(n, horsVue) {
    const kids = enfants.get(n.id) || [];
    const ferme = replies.has(n.id);
    const badges = n.badges.map((b) => `<span class="og-badge">${escHtml(b)}</span>`).join('');
    const equipe = n.n_total
      ? `<span class="og-equipe" title="${escHtml(n.n_directs)} direct${
        n.n_directs > 1 ? 's' : ''} · ${escHtml(n.n_total)} au total">${escHtml(n.n_total)}</span>` : '';
    // L'absence en cours est signalée SANS son motif : la présence est une
    // information d'organisation, sa raison est une donnée de santé.
    const abs = n.absent
      ? `<span class="og-abs" title="absent·e aujourd'hui${
        n.absence_longue ? ' — absence longue' : ''}">${n.absence_longue ? '◐' : '○'}</span>`
      : '';
    return `<div class="og-carte${horsVue ? ' hors' : ''}${ferme ? ' ferme' : ''}"
        style="--c:${enStyle(n.couleur)}" data-id="${escHtml(n.id)}"${kids.length ? ' data-pliable="1"' : ''}>
        <div class="og-nom">${escHtml(n.nom)}${abs}</div>
        ${n.poste ? `<div class="og-poste">${escHtml(n.poste)}</div>` : ''}
        ${badges || equipe ? `<div class="og-meta">${badges}${equipe}</div>` : ''}
        ${kids.length && ferme ? `<span class="og-plus">+${escHtml(n.n_total)}</span>` : ''}
      </div>`;
  }

  function noeud(id, vis) {
    const n = parId.get(id);
    const kids = (enfants.get(id) || []).filter((k) => vis.has(k));
    const sous = (kids.length && !replies.has(id))
      ? `<ul>${kids.map((k) => noeud(k, vis)).join('')}</ul>` : '';
    return `<li>${carte(n, vue !== 'direction' && n.dept_id !== Number(vue))}${sous}</li>`;
  }

  function dessiner() {
    const vis = visibles();
    // En vue « direction », on replie par défaut au 3e niveau ; en vue par
    // direction, tout est déployé : une équipe tient à l'écran.
    const racines = d.racines.filter((r) => vis.has(r));
    const arbre = racines.length
      ? `<ul>${racines.map((r) => noeud(r, vis)).join('')}</ul>`
      : '<div class="dim">aucune personne rattachée à cette direction</div>';
    $(`#og-corps-${el.dataset.ogId}`).innerHTML = arbre;
    el.querySelectorAll('.og-chip').forEach((b) => b.classList.toggle(
      'active', b.dataset.vue === String(vue)));
    const n = vis.size;
    $(`#og-info-${el.dataset.ogId}`).textContent = vue === 'direction'
      ? `${n} personnes · le comité et ses rattachements directs. Cliquez sur une direction pour voir toute son `
        + 'équipe'
      : `${n} cartes affichées (équipe + chaîne de rattachement) · cliquez sur une carte pour replier son équipe`;
    // Un arbre plus large que sa fenêtre s'ouvre CENTRÉ SUR SA RACINE : c'est
    // le sens de lecture. On vise la carte racine elle-même plutôt que le
    // milieu de la largeur totale (un arbre déséquilibré n'a pas sa racine au
    // centre), et on attend la frame suivante : avant la mise en page, les
    // largeurs mesurées valent zéro et le calcul partirait en biais.
    requestAnimationFrame(() => {
      const sc = el.querySelector('.og-scroll');
      const racine = sc && sc.querySelector('.og-tree > ul > li > .og-carte');
      if (!sc || !racine || !sc.clientWidth) return;
      sc.scrollLeft = racine.offsetLeft + racine.offsetWidth / 2 - sc.clientWidth / 2;
      suivreLeBord(sc);
    });
  }

  const uid = Math.random().toString(36).slice(2, 8);
  el.dataset.ogId = uid;
  el.innerHTML = `<div class="og-barre">${chips}
      ${d.pdf ? '<button class="og-pdf" title="Le document complet, en PDF">↓ PDF</button>' : ''}
    </div>
    <div class="og-info dim" id="og-info-${uid}"></div>
    <div class="og-scroll${big ? ' grand' : ''}"><div class="og-tree" id="og-corps-${uid}"></div></div>
    ${d.note ? `<div class="board-total">${phraseHtml(d.note)}</div>` : ''}`;
  el.querySelectorAll('.og-chip').forEach((b) => {
    b.onclick = () => { vue = b.dataset.vue === 'direction' ? 'direction' : Number(b.dataset.vue);
      replies.clear(); dessiner(); };
  });
  const pdf = el.querySelector('.og-pdf');
  if (pdf) pdf.onclick = (e) => telecharger(e.currentTarget);
  el.addEventListener('click', (e) => {
    const c = e.target.closest('.og-carte[data-pliable]');
    if (!c || !el.contains(c)) return;
    const id = Number(c.dataset.id);
    if (replies.has(id)) replies.delete(id); else replies.add(id);
    dessiner();
  });
  dessiner();
}

const ALERTE_MESURES = {
  'mesuré': 'Mesuré dans les données',
  'lu dans le code': 'Lu dans le code de l’application, pas dans les données',
  'non mesurable': 'Cette donnée n’est pas dans la base : impossible à mesurer ici',
};

function renderAlerte(el, d, key) {
  const risques = d.risques || [];
  const ligne = (r) => {
    const mesure = String(r.mesure ?? '');
    return `<li class="al-risque grav-${escHtml(r.gravite || 'moyenne')}">
      <div class="al-tete">
        <span class="al-nature" title="${ALERTE_MESURES[mesure] || ''}">${texteEnrichi(mesure.charAt(0).toUpperCase() + mesure.slice(1))}</span>
        ${r.chiffre ? `<span class="al-chiffre">${texteEnrichi(r.chiffre)}</span>` : ''}
      </div>
      <h4>${texteEnrichi(r.titre)}</h4>
      <p>${texteEnrichi(r.corps)}</p>
    </li>`;
  };
  /* Replié par DÉFAUT : les titres et les chiffres suffisent à alerter. L'alerte
     doit se voir, pas repousser les graphiques hors de l'écran. */
  el.innerHTML = `
    <div class="al-bandeau niveau-${escHtml(d.niveau || 'attention')}">
      <span class="al-pastille" aria-hidden="true"></span>
      <strong>${texteEnrichi(d.titre || 'Alerte')}</strong>
      <span class="al-n">${risques.length} point${risques.length > 1 ? 's' : ''}</span>
      <button class="al-plier" aria-expanded="false">Voir le détail</button>
    </div>
    <ul class="al-liste replie">${risques.map(ligne).join('')}</ul>
    ${d.note ? `<div class="lf-note replie">${texteEnrichi(d.note)}</div>` : ''}`;
  const b = el.querySelector('.al-plier');
  b.onclick = () => {
    const ouvert = el.querySelector('.al-liste').classList.toggle('replie') === false;
    el.querySelector('.lf-note')?.classList.toggle('replie', !ouvert);
    b.setAttribute('aria-expanded', String(ouvert));
    b.textContent = ouvert ? 'Replier' : 'Voir le détail';
  };
}

/* Synthèse d'onglet (type "insights") : trois familles de blocs, trois rôles.

   CONSTAT = ce que la donnée dit · RECO = ce qu'on peut décider avec ça · À
   VÉRIFIER = ce que la donnée NE peut pas dire et qui se voit à l'écran. Les
   séparer visuellement n'est pas cosmétique : un lecteur pressé qui confond un
   constat mesuré et un point à vérifier repart avec une fausse certitude. Les
   familles se suivent donc, chacune sous son nom, un bloc par ligne — ce qu'il
   dit et son chiffre à gauche, le texte à droite, sur toute la largeur —, et
   le POIDS ordonne les blocs à l'intérieur (fort d'abord).

   Un filtre en tête permet de ne lire qu'une famille ; une synthèse d'une
   seule famille n'en a pas besoin. */
const INSIGHT_FAMILLES = [
  { genre: 'constat', titre: 'Constats', dit: 'mesurés' },
  { genre: 'reco', titre: 'Recommandations', dit: 'à décider' },
  { genre: 'verif', titre: 'À vérifier', dit: 'à l\'écran' },
];
const INSIGHT_POIDS = { fort: 0, moyen: 1, faible: 2 };

function renderInsights(el, d, key) {
  const blocs = d.blocs || [];
  if (!blocs.length) { el.innerHTML = '<div class="dim">aucune synthèse</div>'; return; }
  const st = { genre: 'tout' };

  /* L'en-tête d'une analyse : la question, sa date — et surtout si elle est
     FIGÉE (chiffres arrêtés à une date, source hors DWH) ou VIVANTE
     (recalculée à chaque synchro). Sans ce mot, un chiffre figé lu sur un
     dashboard synchronisé toutes les heures passe pour du jour. Sa source et
     la façon de la refaire sont dans « Détail et source ». */
  const entete = (e) => {
    if (!e) return '';
    const meta = [e.fige ? 'Chiffres arrêtés' : 'Recalculée à chaque mise à jour', e.date].filter(Boolean).join(' · ');
    return `<div class="ins-entete">
        ${e.question ? `<b>${texteEnrichi(e.question)}</b>` : ''}
        <span class="ins-meta">${texteEnrichi(meta)}</span></div>`;
  };

  // « mesuré », sous « Constats mesurés », ne se redit pas.
  const carte = (b, f) => `<article class="ins-bloc"><div>
      <h4>${texteEnrichi(b.titre)}</h4>
      ${b.chiffre ? `<div class="ins-chiffre">${texteEnrichi(b.chiffre)}</div>` : ''}
      ${b.mesure && `${b.mesure}s` !== f.dit ? `<span class="ins-mesure">${texteEnrichi(b.mesure)}</span>` : ''}</div>
      <p>${texteEnrichi(b.corps)}</p>
    </article>`;

  const colonne = (f) => {
    const liste = blocs.filter((b) => b.genre === f.genre)
      .sort((a, b) => (INSIGHT_POIDS[a.poids] ?? 1) - (INSIGHT_POIDS[b.poids] ?? 1));
    if (!liste.length) return '';
    return `<section class="ins-col">
        <header><h3>${f.titre}</h3><span class="ins-pastille">${f.dit}</span><span class="ins-n">${liste.length}</span></header>
        ${liste.map((b) => carte(b, f)).join('')}
      </section>`;
  };

  const presentes = INSIGHT_FAMILLES.filter((f) => blocs.some((b) => b.genre === f.genre));
  const dessiner = () => {
    const familles = presentes.filter((f) => st.genre === 'tout' || f.genre === st.genre);
    el.querySelector('.ins-grille').innerHTML = familles.map(colonne).join('');
    el.querySelectorAll('.lf-chip').forEach((b) => b.classList.toggle(
      'active', b.dataset.genre === st.genre));
  };

  el.innerHTML = `
    ${entete(d.entete)}
    ${presentes.length < 2 ? '' : `<div class="lf-controls"><div class="lf-presets">
      <button class="lf-chip" data-genre="tout">Tout</button>
      ${presentes.map((f) => `<button class="lf-chip" data-genre="${f.genre}">${f.titre}</button>`).join('')}
    </div></div>`}
    <div class="ins-grille"></div>
    ${d.note ? `<div class="lf-note">${texteEnrichi(d.note)}</div>` : ''}`;
  el.querySelectorAll('.lf-chip').forEach((b) => {
    b.onclick = () => { st.genre = b.dataset.genre; dessiner(); };
  });
  dessiner();
  const E = d.entete || {};
  poserLaPhrase(el, [E.source ? `Source : ${E.source}` : '', E.recalcul ? `Recalcul : ${E.recalcul}` : '']);
}

/* L'entonnoir, en barres décroissantes plutôt qu'en trapèze : la LARGEUR porte
   le volume restant, et chaque étape affiche les deux taux qui ne se déduisent
   pas l'un de l'autre — le passage depuis l'étape PRÉCÉDENTE (où ça casse) et
   la part du TOTAL d'entrée (ce qu'il reste). Un trapèze dessiné à l'échelle
   rendrait les dernières étapes illisibles dès que l'entonnoir se resserre
   beaucoup. Une seule teinte : ses étapes sont une même population. */
function renderFunnel(el, d, grand = false) {
  const max = Math.max(...d.etapes.map((e) => e.valeur), 1);
  // Le jeton lui-même, pas sa valeur du moment : l'entonnoir n'a pas de
  // canevas, changer d'apparence ne le redessine pas — la feuille le
  // repeint (la valeur lue reste le repli d'une instance sans jeton).
  const c = `var(--serie-1, ${serie(0)})`;
  const lignes = d.etapes.map((e) => {
    const largeur = Math.max(100 * e.valeur / max, 0.6);
    const chute = e.pct_prec === null || e.pct_prec === undefined ? ''
      : `<span class="fn-chute${e.pct_prec < 50 ? ' fn-alerte' : ''}">${fmtHtml(e.pct_prec)} %</span>`;
    return `<div class="fn-ligne">
        <div class="fn-nom">${texteEnrichi(e.nom)}</div>
        <div class="fn-piste">
          <div class="fn-barre" style="width:${largeur}%;background:color-mix(in srgb, ${c} 24%, transparent)"></div>
          <div class="fn-val">${fmtHtml(e.valeur)}</div>
        </div>
        <div class="fn-taux">${chute}<span class="fn-part">${fmtHtml(e.pct_total)} % du total</span></div>
      </div>`;
  }).join('');
  el.innerHTML = `<div class="funnel${grand ? ' funnel-grand' : ''}">${lignes}</div>`
    + (d.sous_titre ? `<div class="fn-note">${texteEnrichi(majuscule(d.sous_titre))}</div>` : '');
}


/* ─── Enregistrement ─────────────────────────────────────────────────── */
// La largeur de chaque type se déclare avec lui (registerCard), pas dans la
// feuille par la classe nue du type.
registerCard('roadmap', renderRoadmap, { largeur: 12 });
registerCard('charge', (el, d, key, grand) => renderCharge(el, d, grand), { largeur: 12 });
registerCard('board', renderBoard, { largeur: 12 });
registerCard('orgchart', (el, d, key, grand) => renderOrga(el, d, grand), { largeur: 12 });
registerCard('funnel', (el, d, key, grand) => renderFunnel(el, d, grand));
registerCard('insights', renderInsights, { largeur: 12 });
registerCard('alerte', renderAlerte, { largeur: 12 });


/* Carte « non mesuré ».

   Une table dont une colonne vaut « non mesuré » doit se DISTINGUER d'une
   table dont une colonne vaut 0. Le renderer générique afficherait les deux de la même
   encre. Celui-ci met le « non mesuré » en évidence et rappelle la règle
   sous le tableau — sauf dans le panneau, qui la dit déjà en tête. */
function renderNonMesure(el, d, key) {
  const lignes = d.rows.map((r) => `<tr>${r.map((c, i) => {
    const v = String(c ?? '');
    const nm = /^non mesuré$/i.test(v.trim());
    const cls = nm ? ' class="nm-vide"' : (i === 0 ? ' class="nm-sujet"' : '');
    return `<td${cls}>${escHtml(phraseDite(v))}</td>`;
  }).join('')}</tr>`).join('');
  el.innerHTML = `<div class="nm-wrap"><table class="nm-table">
      <thead><tr>${d.columns.map((c) => `<th>${escHtml(phraseDite(c))}</th>`).join('')}</tr></thead>
      <tbody>${lignes}</tbody></table></div>`
    + (d.subtitle && !el.closest('#kpi-overlay') ? `<div class="nm-note">${phraseHtml(majuscule(d.subtitle))}</div>` : '');
  estomperLesBords(el);
}

registerCard('non_mesure', (el, d, key) => renderNonMesure(el, d, key), { largeur: 12 });

/* ═══════════════════════════════════════════════════════════════════════
   LA CONFORMITÉ — les rapports mensuels, là où le DAF les lit

   Le rapport de conformité se range dans la base méta de l'instance, pas
   dans le dépôt du client : sur le disque ÉPHÉMÈRE du worker, une copie
   s'effacerait au déploiement suivant. Cette carte est la fenêtre par
   laquelle on l'ouvre.

   Elle se nourrit SEULE (`/api/rapports`), sans passer par le cache des
   KPI : ce n'est pas un chiffre du métier, c'est l'état de l'instrument.
   Le payload d'un éventuel KPI de type `conformite` est donc ignoré.

   Elle n'écrit AUCUNE phrase. Le texte de ses sections vient du
   moteur (`markdown`, que la route sert depuis
   `conformite_core.render_markdown`) : un second rendu, réécrit ici,
   serait une seconde vérité.
   ═══════════════════════════════════════════════════════════════════════ */

/* Les valeurs du rapport RESTENT chez le client : le JSON téléchargé est
   fabriqué dans le navigateur, à partir de ce que la route a servi — il ne
   passe par aucun tiers, et aucune URL n'est à protéger. */
function telechargerRapport(mois, rapport) {
  const blob = new Blob([JSON.stringify(rapport, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `conformite-${mois}.json`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

/* Le Markdown du moteur ET des instances, rendu en HTML.

   Deux lecteurs : le rapport de conformité (titres, paragraphes, puces,
   gras — la matière produite ici même) et la doctrine de
   l'instance (`docs/00-instance.md`, `docs/00-journal.md`), écrite à la
   main et par l'agent : citations, code, tableaux, listes numérotées ou
   imbriquées, liens. Toujours pas de bibliothèque de 40 Kio : un
   sous-ensemble tenu, et une règle qui ne bouge pas — L'ÉCHAPPEMENT VIENT
   D'ABORD. Un `<` dans un libellé d'incident ou dans une règle métier ne
   devient jamais une balise ; aucun HTML brut ne traverse ; un lien ne
   devient cliquable que s'il mène en http(s), jamais par `javascript:`,
   `data:` ou un chemin relatif.

   ET LE TEXTE SE VOIT ENTIER : l'IA le lit tout, la personne qui valide une
   règle doit le voir aussi. L'adresse d'un lien, le numéro d'un élément de
   liste ou une cellule de trop s'affichent tels qu'ils sont écrits.

   Les niveaux de titre glissent de deux crans (`#` → h3, `##` → h4, `###`
   → h5, `####` → h6) : le rendu vit toujours SOUS le titre de la page ou
   de la section qui l'accueille. */
function grasMd(texte) {
  return escHtml(texte).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
}

const MD_URL_SURE = /^https?:\/\/[^\s<>]+$/i;

/* Une ligne : le code d'abord, puis les liens, mis de côté le temps du
   gras et de l'italique. Rien ne s'interprète dans un code, un `**` dans
   une adresse n'y pose pas une balise, et un gras peut contenir les deux.
   Une étoile collée à un code (`a`*`b`), ou seule entre parenthèses
   (count(*)), reste une étoile. Le caractère nul sert de repère : il est
   retiré de l'entrée. */
function mdEnLigne(texte) {
  const decote = [];
  const garder = (html) => `\u0000${decote.push(html) - 1}\u0000`;
  const remettre = (t) => t.replace(/\u0000(\d+)\u0000/g, (_x, i) => decote[Number(i)] || '');
  return remettre(escHtml(String(texte == null ? '' : texte).replace(/\u0000/g, ''))
    .replace(/`([^`]+)`/g, (_tout, code) => garder(`<code>${code}</code>`))
    // Une adresse peut porter UN niveau de parenthèses (« …/Doctrine_(méthode) »), jamais un code.
    .replace(/\[([^\]]+)\]\(((?:[^()\s]|\([^()\s]*\))+)\)/g, (tout, libelle, url) => {
      if (url.includes('\u0000')) return tout;
      const lien = MD_URL_SURE.test(url)
        ? garder(`<a href="${url}" target="_blank" rel="noopener noreferrer">${remettre(libelle)}</a>`) : libelle;
      return libelle === url ? lien : `${lien} (${garder(url)})`;
    })
    .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
    .replace(/(^|[^\w*\u0000])\*([^\s*)](?:[^*]*[^\s*(])?)\*(?![\w*])/g, '$1<i>$2</i>'));
}

/* Les cellules d'une ligne de tableau. Un `\|` reste un caractère ; sans
   lookbehind : un navigateur un peu ancien refuserait le fichier entier. */
function mdCellules(ligne) {
  let s = ligne.trim().replace(/\\\|/g, '\u0001');
  if (s.startsWith('|')) s = s.slice(1);
  if (s.endsWith('|')) s = s.slice(0, -1);
  return s.split('|').map((c) => c.trim().replace(/\u0001/g, '|'));
}

const MD_SEPARATEUR = /^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$/;
// Le titre se lit en deux temps, ses « # » de fin à part : un seul motif serait très lent sur
// une longue suite d’espaces.
const MD_TITRE = /^(#{1,6})\s(.*)$/;
const MD_FIN_DE_TITRE = /(^|\s)#+$/;
// Trois chiffres au plus : « 2014. 20 % » est une année, pas le numéro d’un élément.
const MD_ELEMENT = /^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$/;
const MD_FILET = /^([-*_])(?:\s*\1){2,}$/;
// Un bloc de code s'ouvre avec le nom de son langage, ou rien ; il se ferme sans rien derrière.
const MD_LANGAGE = /^`{3,}\s*(?:sql|mysql|python|py|json|js|ts|bash|sh|shell|text|txt|yaml|yml|html|css|csv|xml|md|markdown|diff)?$/i;
const MD_CLOTURE = /^`{3,}$/;
// Les citations imbriquées se rendent jusqu'à cette profondeur ; au-delà, le
// texte reste, à plat : des milliers de « > » ne font pas tomber la page de
// qui affiche l'entrée.
const MD_CITATIONS_MAX = 8;
// Un tableau plus large reste du texte : personne ne le lirait, et vingt mille signes suffiraient à
// fabriquer cinquante millions de cellules.
const MD_COLONNES_MAX = 60;

function rendreMarkdown(md) {
  return mdBlocs(md, 0);
}

// Le texte d'une règle. Une ligne qui s'ouvre par une étiquette (« Raison : … ») fait son paragraphe : en Markdown,
// elle se collerait à la précédente.
function htmlTexteRegle(texte) {
  return texte.trim() ? `<div class="md">${rendreMarkdown(texte.replace(/\n(?=\p{Lu}[^\n:.]{0,40} : )/gu, '\n\n'))}</div>` : '';
}

// Le rendu, à une profondeur de citation donnée : `rendreMarkdown` n'a qu'un
// argument — un `.map(rendreMarkdown)` ne lui passe pas un index pour profondeur.
function mdBlocs(md, niveau) {
  // U+2028 et U+2029 finissent une ligne ici aussi : aucun motif ci-dessus ne les traverse.
  const lignes = String(md == null ? '' : md).split(/\r\n?|[\n\u2028\u2029]/);
  const html = [];
  let para = [];
  const listes = [];          // la pile des listes ouvertes : {type, indent, n}, n le dernier numéro
  let apresBlanc = false;     // une ligne vide DANS une liste : la suite dira si elle continue
  const fermerPara = () => {
    if (para.length) html.push(`<p>${mdEnLigne(para.join(' '))}</p>`);
    para = [];
  };
  const fermerListes = () => {
    while (listes.length) html.push(`</li></${listes.pop().type}>`);
    apresBlanc = false;
  };
  const debutTableau = (i) => lignes[i].trim().startsWith('|')
    && i + 1 < lignes.length && MD_SEPARATEUR.test(lignes[i + 1].trim())
    && mdCellules(lignes[i]).length <= MD_COLONNES_MAX;
  let i = 0;
  while (i < lignes.length) {
    const brute = lignes[i];
    const l = brute.trim();

    // Le code en bloc : rien ne s'interprète jusqu'à la clôture (ou la fin).
    if (l.startsWith('```')) {
      fermerPara(); fermerListes();
      const code = MD_LANGAGE.test(l) ? [] : [l.replace(/^`+\s*/, '')];
      i += 1;
      while (i < lignes.length && !MD_CLOTURE.test(lignes[i].trim())) { code.push(lignes[i]); i += 1; }
      html.push(`<pre><code>${escHtml(code.join('\n'))}</code></pre>`);
      i += 1;
      continue;
    }
    if (!l) {
      fermerPara();
      if (listes.length) apresBlanc = true;
      i += 1;
      continue;
    }
    const titre = MD_TITRE.exec(l);
    const filet = MD_FILET.test(l);
    const citation = l.startsWith('>');
    const tableau = debutTableau(i);
    let element = filet ? null : MD_ELEMENT.exec(brute);
    // « 2026. Une année… » au fil d'un paragraphe n'ouvre pas une liste :
    // seul un « 1. » interrompt un paragraphe (la règle de CommonMark).
    if (element && para.length && /\d/.test(element[2]) && parseInt(element[2], 10) !== 1) {
      element = null;
    }

    if (element) {
      fermerPara();
      const indent = element[1].replace(/\t/g, '    ').length;
      const type = /\d/.test(element[2]) ? 'ol' : 'ul';
      while (listes.length && listes[listes.length - 1].indent > indent) {
        html.push(`</li></${listes.pop().type}>`);
      }
      const haut = listes[listes.length - 1];
      if (haut && haut.indent === indent && haut.type !== type) {
        html.push(`</li></${listes.pop().type}>`);
      }
      const courant = listes[listes.length - 1];
      const n = type === 'ol' ? parseInt(element[2], 10) : 0;
      if (courant && courant.indent === indent) {
        // Un numéro qui ne suit pas le précédent se garde : l'écran ne renumérote pas.
        html.push(`</li><li${type === 'ol' && n !== courant.n + 1 ? ` value="${n}"` : ''}>${mdEnLigne(element[3])}`);
        courant.n = n;
      } else {
        listes.push({ type, indent, n });
        html.push(`<${type}${type === 'ol' && n !== 1 ? ` start="${n}"` : ''}><li>${mdEnLigne(element[3])}`);
      }
      apresBlanc = false;
      i += 1;
      continue;
    }
    /* Une ligne ordinaire sous une liste : collée à l'élément, ou indentée
       après une ligne vide, elle le prolonge ; revenue à la marge après une
       ligne vide, elle referme la liste. Un titre, une citation, un filet
       ou un tableau la referment toujours. */
    if (listes.length) {
      const indentee = /^ {2,}/.test(brute.replace(/\t/g, '    '));
      if (!titre && !filet && !citation && !tableau && (!apresBlanc || indentee)) {
        html.push(` ${mdEnLigne(l)}`);
        apresBlanc = false;
        i += 1;
        continue;
      }
      fermerListes();
    }
    if (titre) {
      fermerPara();
      const n = Math.min(titre[1].length, 4) + 2;
      html.push(`<h${n}>${mdEnLigne(titre[2].trim().replace(MD_FIN_DE_TITRE, '').trim())}</h${n}>`);
      i += 1;
      continue;
    }
    if (filet) {
      fermerPara();
      html.push('<hr>');
      i += 1;
      continue;
    }
    if (citation) {
      fermerPara();
      const dedans = [];
      while (i < lignes.length && lignes[i].trim().startsWith('>')) {
        dedans.push(lignes[i].trim().replace(/^>\s?/, ''));
        i += 1;
      }
      html.push(`<blockquote>${niveau + 1 < MD_CITATIONS_MAX ? mdBlocs(dedans.join('\n'), niveau + 1)
        : `<p>${mdEnLigne(dedans.join(' '))}</p>`}</blockquote>`);
      continue;
    }
    if (tableau) {
      fermerPara();
      const tete = mdCellules(l);
      i += 2;
      const corps = [];
      while (i < lignes.length && lignes[i].trim().startsWith('|')) {
        corps.push(mdCellules(lignes[i]));
        i += 1;
      }
      const ligne = (cells, balise) => {
        const manque = tete.length - cells.length;      // une ligne trop courte finit par un vide
        if (manque < 0) cells.push(cells.splice(tete.length - 1).join(' | '));      // trop longue : tout dans la dernière
        return `<tr>${cells.map((c) => `<${balise}>${mdEnLigne(c)}</${balise}>`).join('')}${
          manque > 0 ? `<td colspan="${manque}"></td>` : ''}</tr>`;
      };
      html.push(`<div class="md-table"><table><thead>${ligne(tete, 'th')}</thead>`
        + `<tbody>${corps.map((c) => ligne(c, 'td')).join('')}</tbody></table></div>`);
      continue;
    }
    para.push(l);
    i += 1;
  }
  fermerPara();
  fermerListes();
  return html.join('');
}

/* « août 2026 » — les mois du châssis, pas un deuxième calendrier.
   Un mois difforme (une ligne écrite hors du moteur, qui valide le format)
   se rend TEL QUEL plutôt qu'en « undefined 2026 » ou « null null » : on ne
   sait pas le nommer, on ne fait pas semblant. */
const MOIS_RX = /^\d{4}-(0[1-9]|1[0-2])$/;

function moisLisible(m) {
  const s = String(m == null ? '' : m);
  if (!MOIS_RX.test(s)) return s || '—';
  return `${MOIS_COURTS[parseInt(s.slice(5, 7), 10) - 1]} ${s.slice(0, 4)}`;
}

/* Un ancien mois peut avoir enregistré une alerte de licence dans ce champ.
   La liste signale le rapport à ouvrir ; seul son contenu sépare l'état des
   contrôles, la version et le service du mainteneur. */
function etatConformite(niveau) {
  if (niveau === 'alert') return { classe: 'niveau-alert', mot: 'signal à examiner' };
  if (niveau === 'ok') return { classe: 'niveau-ok', mot: 'rapport disponible' };
  return { classe: '', mot: 'statut inconnu' };
}

/* Le RELEVÉ : le rapport du dernier mois, ouvert par un superadmin, porte
   juste sous « L'usage ce mois-ci » — ce que l'outil a fait — la
   contribution, quand la licence en porte une
   (`contributionDe`), et un mot des invitations. Le choix se fait dans
   Administration › Licence : le relevé y mène, il ne le refait pas. Le
   Markdown se coupe avant la section qui suit l'usage ; sans elle, ce bloc
   ferme le rapport. Ailleurs (un mois plus ancien, un
   autre compte, ou core.js absent), le rapport seul. */
const SECTION_USAGE = "\n## L'usage ce mois-ci";

function couperApresUsage(md) {
  const t = String(md || '');
  const i = t.indexOf(SECTION_USAGE);
  const j = i < 0 ? -1 : t.indexOf('\n## ', i + SECTION_USAGE.length);
  return j < 0 ? [t, ''] : [t.slice(0, j), t.slice(j)];
}

function releveDuDirigeant(mois, dernier) {
  return !!mois && mois === dernier && typeof META !== 'undefined' && !!(META && META.compte
    && META.compte.superadmin === true) && typeof ouvrirAdministration === 'function';
}

function brancherReleve(detail) {
  for (const [sel, onglet] of [['.conf-contribution-voir', 'licence'], ['.conf-invitations-voir', 'invitations']]) {
    const voir = detail.querySelector(sel);
    if (voir) {
      voir.onclick = () => {
        const ov = $('#info-overlay');
        if (ov && ov.style) ov.style.display = 'none';
        ouvrirAdministration(onglet);
      };
    }
  }
}

const RELEVE_HTML = `<section class="conf-invitations"><h4>Vos invitations</h4>
      <p>Vous pouvez inviter des dirigeants de votre entourage à installer Naolytics.</p>
      <button type="button" class="ghost conf-invitations-voir">Voir les invitations</button></section>`;

// Où en est la contribution, en une phrase, et le chemin vers son écran — rien sous une autre licence.
function contributionReleveHtml() {
  const k = typeof contributionDe === 'function' ? contributionDe(licenceDeMeta()) : null;
  if (!k) return '';
  const phrase = {
    a_choisir: 'Une question vous attend : choisissez votre contribution mensuelle.',
    en_echec: 'Le dernier prélèvement a échoué. Reprenez le paiement, ou changez de montant.',
    actif: 'Votre contribution est prélevée chaque mois. Vous pouvez la modifier à tout moment.',
  }[k.etat] || `La question vous sera posée${k.demande ? ` le ${jourLicence(k.demande)}` : ' plus tard'}.`;
  return `<section class="conf-contribution"><h4>Votre contribution</h4>
      <p>${escHtml(phrase)}</p>
      <button type="button" class="ghost conf-contribution-voir">${k.etat === 'a_choisir' ? 'Choisir ma contribution'
    : 'Voir ma contribution'}</button></section>`;
}

const releveHtml = () => `<div class="conf-releve">${contributionReleveHtml()}${RELEVE_HTML}</div>`;

async function ouvrirMoisConformite(ligne, mois, dernier) {
  const detail = ligne.querySelector('.conf-detail');
  const bouton = ligne.querySelector('.conf-mois');
  const ouvert = bouton.getAttribute('aria-expanded') === 'true';
  bouton.setAttribute('aria-expanded', String(!ouvert));
  detail.hidden = ouvert;
  if (ouvert || detail.dataset.charge === 'oui') return;
  detail.innerHTML = '<div class="loading">chargement…</div>';
  let d;
  try {
    d = await jget(`/api/rapports/${mois}`);
  } catch (e) {
    /* Le message d'une exception `jget` est « 503 /api/rapports/2026-08 » :
       un code et un chemin ne disent rien au DAF, et lui laissent croire
       qu'il a mal cliqué. On traduit, et on distingue « momentanément
       illisible » de « ce mois n'existe pas ». */
    detail.innerHTML = `<div class="error">${escHtml(messageRapport(e, mois))}</div>`;
    return;
  }
  detail.dataset.charge = 'oui';
  /* `markdown` peut être nul : rapport rangé par une version antérieure, ou
     moteur de rendu absent côté socle. Un panneau vide et muet laisserait
     croire que le mois est vide — le JSON, lui, est toujours là. */
  const releve = releveDuDirigeant(mois, dernier);
  const [avant, apres] = couperApresUsage(d.markdown);
  const rendu = d.markdown
    ? `<div class="conf-rapport">${releve ? `${rendreMarkdown(avant)}${releveHtml()}${rendreMarkdown(apres)}`
      : rendreMarkdown(d.markdown)}</div>`
    : '<div class="conf-vide">Ce rapport ne peut pas s’afficher : il date d’une version antérieure. Vous pouvez '
      + 'le télécharger en entier ci-dessous.</div>';
  detail.innerHTML = `${rendu}${!d.markdown && releve ? releveHtml() : ''}
    <div class="conf-pied">
      <button type="button" class="ghost conf-json">Télécharger le rapport (JSON)</button>
    </div>`;
  detail.querySelector('.conf-json').onclick = () => telechargerRapport(mois, d.rapport);
  if (releve) brancherReleve(detail);
}

/* Un code HTTP n'est pas une phrase. Les deux cas que le DAF doit pouvoir
   distinguer : « la base n'a pas répondu » (ça revient tout seul, ou c'est
   une panne à signaler) et « ce mois n'existe pas » (il n'a jamais été
   construit). Un « 503 /api/rapports » ne dit ni l'un ni l'autre. */
function messageRapport(e, mois) {
  const code = String(e && e.message || '').slice(0, 3);
  if (code === '503') {
    return 'Impossible d’afficher la conformité pour l’instant : la base ne répond pas. Le rapport existe, il '
      + 'reviendra dès qu’elle répondra.';
  }
  if (code === '404') {
    return mois ? `Aucun rapport n’a été construit pour ${moisLisible(mois)}.`
      : 'Ce cockpit ne propose pas encore la liste des rapports.';
  }
  if (code === '403' || code === '401') {
    return 'Votre profil n’a pas accès aux rapports de conformité. Demandez l’accès à un superadmin.';
  }
  return 'La conformité n’a pas pu être chargée. Réessayez dans quelques minutes.';
}

function renderConformite(el) {
  el.innerHTML = '<div class="loading">chargement…</div>';
  return jget('/api/rapports').then((d) => {
    const liste = (d && d.rapports) || [];
    /* « Vide » et « illisible » ne se disent pas pareil : le premier est une
       attente normale, le second est une panne. Rendre le second comme le
       premier ferait AFFIRMER à la carte qu'aucun rapport n'a jamais été
       produit — le doute exact que ce rapport existe pour lever. */
    if (d && d.lisible === false) {
      el.innerHTML = '<div class="error">La liste des rapports n’a pas pu être lue : la base du cockpit ne '
        + 'répond pas. Réessayez dans quelques minutes. Les rapports déjà construits sont intacts.</div>';
      return;
    }
    if (!liste.length) {
      el.innerHTML = '<div class="conf-vide">Aucun rapport de conformité enregistré '
        + 'pour l’instant. Le premier est construit le 1er du mois suivant.</div>';
      return;
    }
    el.innerHTML = `<ul class="conf-liste">${liste.map((r) => {
      const e = etatConformite(r.level);
      return `<li class="conf-ligne">
        <button type="button" class="conf-mois" aria-expanded="false">
          <span class="conf-pastille ${e.classe}" aria-hidden="true"></span>
          <span class="conf-libelle">${escHtml(moisLisible(r.month))}</span>
          <span class="conf-etat">${e.mot}</span>
          <span class="conf-att">${r.generated_at ? `construit le ${escHtml(dateCompte(r.generated_at))}` : ''}</span>
        </button>
        <div class="conf-detail" hidden></div></li>`;
    }).join('')}</ul>`;
    // Le dernier mois construit : c'est lui qui porte le relevé du dirigeant.
    const dernier = liste.map((r) => String(r.month || '')).filter((m) => MOIS_RX.test(m)).sort().pop();
    el.querySelectorAll('.conf-ligne').forEach((ligne, i) => {
      ligne.querySelector('.conf-mois').onclick =
        () => ouvrirMoisConformite(ligne, liste[i].month, dernier);
    });
  }).catch((e) => {
    /* La liste ne répond pas : on le DIT. Une carte muette laisserait croire
       qu'aucun rapport n'a jamais été produit — exactement le doute que ce
       rapport existe pour lever. */
    el.innerHTML = `<div class="error">${escHtml(messageRapport(e, null))}</div>`;
  });
}

/* Deux places, un seul rendu : le menu de compte l'ouvre en fenêtre (la
   conformité décrit l'INSTRUMENT, pas l'activité — comme les outils, elle ne
   dispute pas sa place aux chiffres), et une instance qui préfère la poser
   dans un onglet déclare un KPI de type `conformite`. */
function ouvrirConformite() {
  const ov = $('#info-overlay') || buildInfoDialog();
  $('#info-title').textContent = 'Conformité';
  $('#info-body').innerHTML = '';
  ov.style.display = 'flex';
  renderConformite($('#info-body'));
}

/* La carte se garde comme le menu (`META.rapports`) : une instance qui
   déclare un KPI de type `conformite` sans avoir branché la clé `rapports`
   du socle le lit en français, jamais en message technique. */
registerCard('conformite', (el) => {
  if (!META.rapports) {
    el.innerHTML = '<div class="conf-vide">Ce cockpit ne propose pas encore les rapports de conformité.</div>';
    return undefined;
  }
  return renderConformite(el);
});

/* ═══════════════════════════════════════════════════════════════════════
   LES VUES DU COCKPIT — « Règles et cap », « Mon espace » et les tableaux

   Les pages que le châssis rend lui-même, chacune nourrie par sa route
   (`/api/doctrine`, `/api/tableaux`). « Règles et cap » dit la doctrine de
   l'instance, pas un chiffre du métier. core.js fait l'aiguillage
   (`registerVue`, les clés réservées) ; tout le rendu vit ici.

   Leurs mots sont ceux de la MÉTHODE, jamais ceux d'un métier. Ce qui est
   propre à l'entreprise — sa doctrine, ses tableaux — arrive par les routes
   et s'échappe ; rien ne s'invente pour combler un vide : un bloc sans
   matière se dit « À remplir », il ne se fabrique pas d'exemple. Une route
   absente ou en panne laisse une phrase, jamais une page cassée : chaque
   champ se lit avec son défaut.

   La grammaire des états : Déjà là (fourni par Naolytics, vrai dès
   aujourd'hui), À confirmer (ce que l'agent a compris), Exemple (inventé
   pour la démonstration), À remplir — et Renseigné, quand l'entreprise l'a
   écrit ou branché. Chaque état est une classe ; ses teintes sont des
   jetons (style.css).
   ═══════════════════════════════════════════════════════════════════════ */

function vueTableau(v) { return Array.isArray(v) ? v : []; }
function vueObjet(v) { return v && typeof v === 'object' && !Array.isArray(v) ? v : {}; }
function vueTexte(v) { return v === null || v === undefined ? '' : String(v); }
function vueEntier(v) {
  if (v === null || v === undefined || v === '' || typeof v === 'boolean') return null;
  const n = Number(v);
  return Number.isFinite(n) ? Math.trunc(n) : null;
}
function plurielVue(n, un, plusieurs) { return `${n} ${n > 1 ? plusieurs : un}`; }

/* ── Les dates — telles que le serveur les écrit ────────────────────────
   Une date seule reste une date : aucun fuseau ne la déplace d'un jour.
   Un instant UTC (« …Z » ou décalé) se dit à l'heure du lecteur ; un
   instant sans fuseau se lit tel quel. Ce qui n'est pas une date se rend
   tel quel, échappé par l'appelant : on ne sait pas le lire, on ne fait
   pas semblant. */
function vueDeux(n) { return String(n).padStart(2, '0'); }

function instantVue(v) {
  const s = vueTexte(v).trim();
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?\s*(Z|[+-]\d{2}:?\d{2})?)?$/.exec(s);
  if (!m) return null;
  if (m[4] === undefined) return { a: m[1], mo: m[2], j: m[3], h: null, mi: null };
  if (m[6]) {
    const decal = m[6] === 'Z' ? 'Z' : m[6].replace(/^([+-]\d{2}):?(\d{2})$/, '$1:$2');
    const d = new Date(`${m[1]}-${m[2]}-${m[3]}T${m[4]}:${m[5]}:00${decal}`);
    if (!Number.isNaN(+d)) {
      return { a: String(d.getFullYear()), mo: vueDeux(d.getMonth() + 1), j: vueDeux(d.getDate()),
        h: vueDeux(d.getHours()), mi: vueDeux(d.getMinutes()) };
    }
  }
  return { a: m[1], mo: m[2], j: m[3], h: m[4], mi: m[5] };
}

function dateVue(v) { const d = instantVue(v); return d ? `${d.j}/${d.mo}/${d.a}` : vueTexte(v); }

/* ── La marque — lue dans la coquille de l'instance ─────────────────────
   Aucune donnée structurée du core ne porte le nom de l'entreprise (rien
   de ce qui descend ne le porte, et c'est voulu) : c'est la coquille de
   l'instance qui le dit, dans sa marque — déménagée dans le menu par le
   châssis. */
function marqueCockpit() {
  for (const sel of ['.cockpit-marque h1', 'header .brand h1', 'header h1', '.cockpit-marque']) {
    let el = null;
    try { el = document.querySelector(sel); } catch (_e) { el = null; }
    const t = el ? vueTexte(el.textContent).replace(/\s+/g, ' ').trim() : '';
    if (t) return t;
  }
  return '';
}

/* « de <marque> », et « d’<marque> » devant une voyelle : l'élision. Le h reste
   de côté — muet ou aspiré, le châssis ne peut pas le savoir. */
function deMarqueVue(marque) {
  const m = vueTexte(marque).trim();
  if (!m) return '';
  return /^[aeiouyàâäéèêëîïôöùûüœæ]/i.test(m) ? `d’${m}` : `de ${m}`;
}

/* ── Les pièces : icônes, puces d'état, badges, liens ───────────────── */
const ICONES_VUE = {
  coche: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  fleche: '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>',
};

function iconeVue(nom) {
  return `<svg class="ic ic-${nom}" viewBox="0 0 24 24" fill="none" stroke="currentColor" `
    + `stroke-width="${nom === 'coche' ? '2.6' : '1.8'}" stroke-linecap="round" stroke-linejoin="round" `
    + `aria-hidden="true">${ICONES_VUE[nom] || ''}</svg>`;
}

const ETATS_VUE = {
  deja: 'Déjà là', confirmer: 'À confirmer', exemple: 'Exemple', remplir: 'À remplir',
  renseigne: 'Renseigné', neutre: '',
};
// `en_base` : la section ne garde qu'un pointeur — elle est écrite, en base.
const ETAT_DE_SECTION = { a_remplir: 'remplir', a_confirmer: 'confirmer', renseigne: 'renseigne',
  en_base: 'renseigne' };

function etatVue(etat) {
  return Object.prototype.hasOwnProperty.call(ETATS_VUE, etat) ? etat : 'remplir';
}
function etatDeSection(etat) {
  return Object.prototype.hasOwnProperty.call(ETAT_DE_SECTION, etat) ? ETAT_DE_SECTION[etat] : 'remplir';
}

/* Une puce : ce dont on parle, dans l'habit de son état. Le libellé de
   l'état va au survol. */
function puceVue(etat, texte) {
  const e = etatVue(etat);
  const coche = e === 'deja' || e === 'renseigne' ? iconeVue('coche') : '';
  return `<span class="puce puce-${e}"${ETATS_VUE[e] ? ` title="${ETATS_VUE[e]}"` : ''}>`
    + `${coche}${escHtml(texte)}</span>`;
}

// Un badge : l'état lui-même, en un mot.
function badgeVue(etat, texte) {
  const e = etatVue(etat);
  return `<span class="badge-etat badge-${e}">${escHtml(texte || ETATS_VUE[e])}</span>`;
}

/* Un lien vers une page ou un onglet : un vrai `href` (il s'ouvre dans un
   nouvel onglet), et `data-va` pour rester dans la page (brancherVue).
   `contenu` est du HTML déjà échappé par l'appelant. */
function lienVue(cle, contenu, classe) {
  return `<a href="#${escHtml(cle)}" data-va="${escHtml(cle)}"${classe ? ` class="${classe}"` : ''}>${contenu}</a>`;
}

/* ── Les charges des routes, lues avec leur défaut ──────────────────────
   Une clé absente ou renommée, une valeur nulle : la page s'affiche vide,
   jamais cassée. */
function lireDoctrine(d) {
  const D = vueObjet(d);
  const M = vueObjet(D.methode);
  return {
    sections: vueTableau(D.sections).filter((s) => s && typeof s === 'object'),
    journal: vueTableau(D.journal).filter((l) => l && typeof l === 'object'),
    lois: vueTableau(M.lois).map(vueTexte).filter((l) => l.trim()),
    familles: vueTableau(M.familles).map((f) => (typeof f === 'string' ? { cle: f, titre: f } : vueObjet(f)))
      .filter((f) => f.titre || f.cle),
    // Des sections vivent en base : le fichier ne les montre plus.
    sectionsEnBase: D.sections_en_base === true,
    vivante: lireVivante(D.vivante),
  };
}

/* ── La doctrine vivante, lue avec ses défauts ──────────────────────────
   Les entrées COURANTES de la base méta, telles que `/api/doctrine` les
   sert sous `vivante` : filtrées au profil du lecteur (les masquées se
   COMPTENT), chacune signée, datée, qualifiée par sa nature. Sans
   `vivante` (un serveur sans doctrine vivante), `servie` est faux et la
   page n'en dit rien. Les lecteurs rendent les clés du contrat, normalisées :
   relire une lecture ne change rien (la fenêtre d'écriture relit ce que la
   page a lu). */
const ORDRE_NATURES_VUE = ['decide', 'mesure', 'declare', 'hypothese'];   // la précédence
const GENRES_VUE = [['cadre', 'Cadre'], ['vocabulaire', 'Vocabulaire'], ['regle', 'Règles'],
  ['piege', 'Pièges'], ['decision', 'Décisions']];                          // l'ordre de lecture
const ETATS_VERSION_VUE = ['courante', 'remplacee', 'retiree', 'retrait'];

// Un mot venu du serveur : une chaîne ou un nombre, jamais « [object Object] ».
function motVue(v) { return typeof v === 'string' || typeof v === 'number' ? String(v).trim() : ''; }

function rangNatureVue(n) {
  const i = ORDRE_NATURES_VUE.indexOf(sansAccentVue(n));
  return i < 0 ? ORDRE_NATURES_VUE.length : i;
}

function lireEntree(e) {
  const E = vueObjet(e);
  const M = vueObjet(E.mesure);
  const K = vueObjet(M.constat);
  const R = vueObjet(M.controle);
  const constate = M.constat && typeof M.constat === 'object' && !Array.isArray(M.constat) && motVue(K.le);
  const etat = sansAccentVue(motVue(E.etat));
  // Une liste, ou la chaîne « a.b, c » qu'un serveur plus libre rendrait.
  const liste = (v) => (typeof v === 'string' ? v.split(/[\s,;]+/) : vueTableau(v));
  return {
    id: vueEntier(E.id),
    // Son rang (`trierCadre`) : la première version de son ancre.
    depuis: vueEntier(E.depuis),
    ancre: motVue(E.ancre),
    genre: motVue(E.genre),
    nature: motVue(E.nature),
    titre: motVue(E.titre),
    texte: typeof E.texte === 'string' ? E.texte : motVue(E.texte),
    sources: liste(E.sources).map(motVue).filter(Boolean),
    domaine: motVue(E.domaine),
    autorite: motVue(E.autorite),
    valide_du: motVue(E.valide_du),
    valide_au: motVue(E.valide_au),
    mesure: E.mesure && typeof E.mesure === 'object' && !Array.isArray(E.mesure)
      ? { requete: motVue(M.requete), resultat: motVue(M.resultat), le: motVue(M.le),
        // Ce que la requête a rendu quand elle a tourné — absent d'une mesure d'avant ce contrôle.
        constat: constate
          ? { le: motVue(K.le), lignes: vueEntier(K.lignes), texte: typeof K.texte === 'string' ? K.texte : '' }
          : null,
        // Son dernier rejeu, que le serveur pose sur une règle en vigueur : ce qu'il en
        // dit, jamais ce que la requête rend aujourd'hui. Sans constat, il n'y a rien à rejouer.
        controle: constate && Object.hasOwn(REJEU_VUE, motVue(R.etat)) && motVue(R.le)
          ? { le: motVue(R.le), etat: motVue(R.etat), depuis: motVue(R.depuis), erreur: motVue(R.erreur) }
          : null } : null,
    relation: sansAccentVue(motVue(E.relation)),
    remplace: liste(E.remplace).map(vueEntier).filter((n) => n !== null),
    auteur: motVue(E.auteur),
    cree_le: motVue(E.cree_le),
    porte: motVue(E.porte),
    conflit: E.conflit === true,
    // Le domaine dont relève son sujet, et si ce compte en décide — null quand le serveur ne le dit pas.
    perimetre: motVue(E.perimetre),
    decide: typeof E.decide === 'boolean' ? E.decide : null,
    // Les chiffres dont elle parle, par leur clé : ceux que le lecteur voit, le plus proche d'abord (`liens_core`).
    chiffres: vueTableau(E.chiffres).map(motVue).filter(Boolean),
    // L'état d'une version d'historique, quand le serveur le dit (il voit
    // aussi les versions hors du profil) ; sinon la page le déduit.
    etat: ETATS_VERSION_VUE.includes(etat) ? etat : '',
  };
}

/* Les genres dans l'ordre de lecture de la page — le cadre, puis les mots —,
   puis ceux que le serveur ajouterait ; ses libellés quand il en donne. */
function lireGenres(g) {
  const connus = new Map(GENRES_VUE);
  const lus = [];
  for (const x of vueTableau(g)) {
    const G = x && typeof x === 'object' ? x : { cle: x };
    const cle = motVue(G.cle);
    if (!cle || lus.some((l) => l.cle === cle)) continue;
    lus.push({ cle, libelle: motVue(G.libelle) || connus.get(cle) || cle });
  }
  if (!lus.length) return GENRES_VUE.map(([cle, libelle]) => ({ cle, libelle }));
  const rang = (cle) => { const i = GENRES_VUE.findIndex(([c]) => c === cle); return i < 0 ? GENRES_VUE.length : i; };
  return lus.map((l, i) => [l, i]).sort((a, b) => rang(a[0].cle) - rang(b[0].cle) || a[1] - b[1]).map(([l]) => l);
}

// Les natures que le serveur accepte, parmi celles que la page sait nommer.
function lireNatures(n) {
  const lues = [];
  for (const x of vueTableau(n)) {
    const N = x && typeof x === 'object' ? x : { cle: x };
    const cle = sansAccentVue(motVue(N.cle));
    if (!ORDRE_NATURES_VUE.includes(cle) || lues.some((l) => l.cle === cle)) continue;
    lues.push({ cle, libelle: motVue(N.libelle) || NATURES_VUE[cle][0] });
  }
  return lues.length ? lues : ORDRE_NATURES_VUE.map((cle) => ({ cle, libelle: NATURES_VUE[cle][0] }));
}

function lireVivante(v) {
  const servie = !!(v && typeof v === 'object' && !Array.isArray(v)) && v.servie !== false;
  const W = vueObjet(v);
  const mandats = [];
  for (const m of vueTableau(W.mandats)) {
    const d = motVue(m && typeof m === 'object' ? m.domaine : m);
    if (d && !mandats.includes(d)) mandats.push(d);
  }
  const compte = (x) => Math.max(0, vueEntier(x) || 0);
  return {
    servie,
    // Sans numéro, une règle ne s'ouvre ni ne se change : elle ne se montre pas.
    entrees: vueTableau(W.entrees).map(lireEntree).filter((e) => e.id !== null),
    // Faux seulement quand le serveur le dit : la base méta n'a pas répondu.
    lisible: W.lisible !== false,
    masquees: compte(W.masquees),
    conflits: compte(W.conflits),
    ecrire: W.ecrire === true,
    mandats,
    genres: lireGenres(W.genres),
    natures: lireNatures(W.natures),
    tronque: W.tronque === true,
    // Le circuit des règles : ce serveur range des demandes ; les périmètres qu'une règle peut nommer.
    circuit: W.circuit === true,
    perimetres: lirePerimetres(W.perimetres),
  };
}

/* ═══ « RÈGLES ET CAP » ═════════════════════════════════════════════════
   Ce que l'IA de l'entreprise sait d'elle. Les règles vivent en base : elles
   se lisent et se travaillent dans LE CERVEAU, une image où chacune est un
   point (plus bas, « LE CERVEAU »). Puis celles que le lecteur garde pour
   lui ; ce que les fichiers portent ENCORE — les sections de
   `docs/00-instance.md`, tel qu'elles sont écrites, avec leur état, et les
   décisions du journal ; et la méthode, commune à toutes les entreprises,
   repliée. */
const NATURES_VUE = {
  mesure: ['Mesuré', 'Constaté dans les données, à une date'],
  declare: ['Déclaré', 'Dit par une personne ou un document, sans mesure'],
  hypothese: ['Hypothèse', 'Supposé : à confirmer ou à mesurer'],
  decide: ['Décidé', 'Tranché par qui décide du domaine, et daté'],
};

function sansAccentVue(s) {
  return vueTexte(s).normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().trim();
}

function natureVue(n) {
  const cle = sansAccentVue(n);
  if (!Object.prototype.hasOwnProperty.call(NATURES_VUE, cle)) {
    return cle ? `<span class="nature">${escHtml(n)}</span>` : '';
  }
  const [libelle, titre] = NATURES_VUE[cle];
  return `<span class="nature nature-${cle}" title="${titre}">${libelle}</span>`;
}

// Une ancre sûre et unique par section : l'ordre la rend unique, le slug lisible.
function ancreSection(s, i) {
  const slug = sansAccentVue(s.slug || s.titre).replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 48);
  return `dv-${i}${slug ? `-${slug}` : ''}`;
}

/* Le corps d'une section, sans son titre s'il y est resté (la page le
   pose déjà) ; les `[ADAPTER]` du gabarit deviennent la puce « À remplir ». */
function corpsDeSection(s) {
  const lignes = vueTexte(s.markdown).replace(/\r\n?/g, '\n').split('\n');
  const premiere = lignes.findIndex((l) => l.trim());
  const titre = vueTexte(s.titre).trim();
  if (premiere >= 0 && /^#{1,6}\s/.test(lignes[premiere].trim())
      && lignes[premiere].trim().replace(/^#{1,6}\s+/, '').trim() === titre) {
    lignes.splice(premiere, 1);
  }
  return lignes.join('\n');
}

function rendreSectionMd(corps) {
  return rendreMarkdown(corps).replace(/\[ADAPTER\]/g, '<span class="md-adapter">À remplir</span>');
}

/* ── Une entrée en base ─────────────────────────────────────────────────
   Tout ce qui vient de la base s'échappe ; le texte passe par le Markdown
   sûr. Face aux versions d'une même ancre, la précédence ordonne : décidé,
   mesuré, déclaré, hypothèse, puis la plus récente, au jour où elle
   s'applique, à défaut à celui où elle est écrite (`doctrine_core._trier`). */
function trierEntrees(entrees) {
  const jour = (e) => e.valide_du || e.cree_le;
  return entrees.map((e, i) => [e, i]).sort(([a, i], [b, j]) => rangNatureVue(a.nature) - rangNatureVue(b.nature)
    || jour(b).localeCompare(jour(a)) || (b.id || 0) - (a.id || 0) || i - j).map(([e]) => e);
}

/* Le cadre se lit dans son ordre : celui où chaque section est entrée en
   base — celui du fichier, pour un cadre importé. Une section modifiée
   garde sa place : ce qui la range est `depuis`, le numéro de la première
   version de son ancre, que le serveur pose (`doctrine_core.ordre_du_cadre`,
   le même ordre) ; sans lui, le numéro de l'entrée. Aucune précédence entre
   elles : chacune dit autre chose. L'image du cerveau range de même chaque
   zone : une règle corrigée n'y bouge pas. */
function trierCadre(entrees) {
  const rang = (e) => e.depuis || e.id || 0;
  return entrees.map((e, i) => [e, i]).sort(([a, i], [b, j]) => rang(a) - rang(b)
    || (a.id || 0) - (b.id || 0) || i - j).map(([e]) => e);
}

// « AAAA-MM-JJ » du jour du lecteur ; '' si la date donnée n'en est pas une.
function isoDuJourVue(maintenant) {
  const d = maintenant && typeof maintenant.getFullYear === 'function' ? maintenant : new Date();
  if (Number.isNaN(+d)) return '';
  return `${d.getFullYear()}-${vueDeux(d.getMonth() + 1)}-${vueDeux(d.getDate())}`;
}

/* « valide du 01/01/2026 au 31/12/2026 » — et, le jour venu, qu'elle est
   échue ou pas encore en vigueur : elle reste courante, le lecteur le sait. */
function validiteVue(du, au, maintenant) {
  const D = instantVue(du);
  const A = instantVue(au);
  let t = '';
  if (motVue(du) && motVue(au)) t = `valide du ${dateVue(du)} au ${dateVue(au)}`;
  else if (motVue(du)) t = `valide à partir du ${dateVue(du)}`;
  else if (motVue(au)) t = `valide jusqu’au ${dateVue(au)}`;
  else return '';
  const jour = isoDuJourVue(maintenant);
  if (A && jour && `${A.a}-${A.mo}-${A.j}` < jour) t += ' · échue';
  else if (D && jour && `${D.a}-${D.mo}-${D.j}` > jour) t += ' · pas encore en vigueur';
  return t;
}

const RELATIONS_MOTS = { remplace: 'remplace', complete: 'complète', contredit: 'contredit', retrait: 'retire' };

/* Qui a écrit une entrée, tel qu'on le lit partout (le brief, le MCP, la
   CLI) : son adresse — et « (signature non vérifiée) » quand elle est entrée
   par la CLI ou l'import, et non sous son compte, au cockpit ou par le MCP.
   Le serveur sert `porte` ; la page ne l'invente pas. */
const PORTES_DU_DEPOT = ['cli', 'import'];

function auteurVue(e) {
  const auteur = motVue(e && e.auteur);
  if (!auteur) return '';
  return PORTES_DU_DEPOT.includes(sansAccentVue(motVue(e.porte))) ? `${auteur} (signature non vérifiée)` : auteur;
}

// « contredit n° 12 » : ce qu'une version fait des versions qu'elle vise.
function relationVue(e) {
  if (!e.remplace.length || !Object.prototype.hasOwnProperty.call(RELATIONS_MOTS, e.relation)) return '';
  return `${RELATIONS_MOTS[e.relation]} ${e.remplace.map((n) => `n° ${n}`).join(', ')}`;
}

/* Le pied d'une entrée ou d'une version : des morceaux de HTML, chacun
   déjà échappé. */
function piedEntree(e, maintenant, avecAncre) {
  const decide = sansAccentVue(e.nature) === 'decide';
  return [
    e.id !== null ? `n° ${e.id}` : '',
    escHtml(auteurVue(e)),
    e.cree_le ? escHtml(dateVue(e.cree_le)) : '',
    decide && e.domaine ? `domaine ${escHtml(e.domaine)}` : '',
    decide && e.autorite ? `décidé par : ${escHtml(e.autorite)}` : '',
    escHtml(validiteVue(e.valide_du, e.valide_au, maintenant)),
    escHtml(relationVue(e)),
    e.relation === 'retrait' ? '' : (e.sources.length
      ? `sources : ${e.sources.map((s) => `<code>${escHtml(s)}</code>`).join(', ')}` : 'lisible par tous'),
    avecAncre && e.ancre ? `<code>${escHtml(e.ancre)}</code>` : '',
  ].filter(Boolean);
}

/* La mesure d'un « mesuré » : le résultat que son auteur déclare en vue, sa
   requête repliée — et ce que le serveur en sait. Une mesure dont la requête
   a tourné porte son CONSTAT : ce qu'elle a rendu sous le profil de son
   auteur, dit à côté de ce qu'il déclare. Une mesure d'avant ce contrôle
   n'en porte pas : sa requête se lisait sous ce profil (EXPLAIN), sans plus. */
const MESURE_VERIFIEE = 'Requête vérifiée avec les droits de son auteur, sans être lancée. Le résultat est '
  + 'celui que l’auteur indique.';
const MESURE_EXECUTEE = 'Requête lancée avec les droits de son auteur. Le résultat en titre est celui que '
  + 'l’auteur indique.';
// Un constat ne garde que des nombres et des dates : un texte de l'entrepôt (un nom, un
// libellé) ne se recopie pas dans la doctrine. La phrase du serveur
// (`doctrine_core.CONSTAT_SANS_TEXTE`).
const CONSTAT_SANS_TEXTE = 'contenu non gardé : seuls les nombres et les dates le sont';

// Le nombre de lignes d'un constat, quand le serveur le donne.
function lignesConstat(C) {
  return Number.isInteger(C.lignes) ? plurielVue(C.lignes, 'ligne', 'lignes') : '';
}

// Le constat en quelques mots, pour le titre replié : la valeur quand elle tient en une ligne.
function constatCourt(C) {
  if (!C.texte) return `constaté : ${[lignesConstat(C), 'contenu non gardé'].filter(Boolean).join(', ')}`;
  return C.texte.includes('\n') ? `constaté : ${plurielVue(C.lignes || 0, 'ligne', 'lignes')}` : `constaté : ${C.texte}`;
}

function htmlConstat(C) {
  if (!C) return '';
  const quand = C.le ? ` le ${escHtml(dateVue(C.le))}` : '';
  if (!C.texte) {
    return `<p class="vue-doux">Constaté${quand} : ${[lignesConstat(C), CONSTAT_SANS_TEXTE].filter(Boolean).join(', ')}.</p>`;
  }
  return C.texte.includes('\n')
    ? `<p class="vue-doux">Constaté${quand} :</p><div class="md"><pre><code>${escHtml(C.texte)}</code></pre></div>`
    : `<p class="vue-doux">Constaté${quand} : <b>${escHtml(C.texte)}</b></p>`;
}

/* Le rejeu d'une règle mesurée, tel que le serveur le dit
   (`doctrine_core.controle_dit`) : elle rend toujours ce qu'elle rendait,
   elle ne rend plus ce qu'elle rendait, elle ne s'exécute plus — avec la
   classe de l'erreur, jamais son détail, ni ce que la requête rend
   aujourd'hui —, ou, pour une première anomalie que le rejeu reprend (rien
   à revoir encore), elle n'a pas pu tourner ou elle a rendu autre chose
   cette fois. `perime` ne vient pas du rejeu : le serveur le dit d'une
   règle dont le dernier rejeu ne confirme plus rien — trop vieux, ou daté
   dans le futur —, ou qu'il a écartée ; il donne la cause des deux
   derniers cas — pour une règle écartée, avec le jour de sa reprise, tant
   qu'elle est attendue (`controles_core._attendue`). */
const REJEU_VUE = {
  tient: 'elle donne toujours le même résultat',
  a_change: 'elle ne donne plus le même résultat',
  a_confirmer: 'elle n’a pas pu tourner cette fois ; elle sera relancée',
  en_erreur: 'elle ne tourne plus avec les droits de son auteur',
  perime: 'rien ne dit qu’elle donne encore le même résultat',
};
// Pourquoi le rejeu ne tourne pas pour une règle, quand le serveur n'en donne pas la cause.
const REJEU_ARRETE = 'cause possible : les calculs de nuit, la licence, ou la connexion de son profil';
const REJEU_ECART_A_CONFIRMER = 'elle a donné un autre résultat cette fois ; le prochain essai dira s’il a '
  + 'vraiment changé';
const REJEU_A_REVOIR = ['a_change', 'en_erreur', 'perime'];
const MESURE_A_REVOIR = 'Rien ne prouve plus le chiffre de cette règle : son auteur, ou une personne qui en décide, '
  + 'doit la remplacer ou la retirer.';
const MESURE_SANS_REJEU = 'Ne remplacez pas la règle : demandez à la personne qui maintient l’installation de '
  + 'remettre sa vérification en marche.';

// Une règle que son dernier rejeu ne confirme plus — pas une première anomalie.
function mesureARevoir(e) {
  const R = e && e.mesure && e.mesure.controle;
  return !!R && REJEU_A_REVOIR.includes(R.etat);
}

function htmlControle(R) {
  if (!R || !Object.hasOwn(REJEU_VUE, R.etat)) return '';
  if (R.etat === 'perime') {
    // La cause du serveur peut porter un jour — la reprise d'une règle écartée — : il se
    // dit comme les autres dates de la page.
    const cause = String(R.erreur || REJEU_ARRETE)
      .replace(/\b\d{4}-\d{2}-\d{2}\b/g, (jour) => dateVue(jour));
    return `<p class="vue-doux">Cette règle n’est plus vérifiée depuis le ${escHtml(dateVue(R.le))} : ${
      REJEU_VUE.perime}. ${escHtml(phraseCapitale(cause))} ${MESURE_SANS_REJEU}</p>`;
  }
  const revoir = REJEU_A_REVOIR.includes(R.etat);
  const depuis = revoir && R.depuis ? `, depuis le ${escHtml(dateVue(R.depuis))}` : '';
  const dit = R.etat === 'a_confirmer' && !R.erreur ? REJEU_ECART_A_CONFIRMER : REJEU_VUE[R.etat];
  const classe = R.etat !== 'tient' && R.etat !== 'a_change' && R.erreur ? ` (${escHtml(R.erreur)})` : '';
  return `<p class="vue-doux">Relancée le ${escHtml(dateVue(R.le))} : ${dit}${depuis}${classe}.${
    revoir ? ` ${MESURE_A_REVOIR}` : ''}</p>`;
}

function htmlMesure(e) {
  const M = e.mesure;
  if (!M || !(M.requete || M.resultat)) return '';
  const C = M.constat;
  return `<details class="dv-mesure"><summary>La mesure${M.le ? ` du ${escHtml(dateVue(M.le))}` : ''}${M.resultat
    ? ` : ${escHtml(M.resultat)}` : ''}${C ? ` — ${escHtml(constatCourt(C))}` : ''}${
    mesureARevoir(e) ? ' — à revoir' : ''}</summary><p class="vue-doux">${
    C ? MESURE_EXECUTEE : MESURE_VERIFIEE}</p>${htmlConstat(C)}${htmlControle(M.controle)}${M.requete
    ? `<div class="md"><pre><code>${escHtml(M.requete)}</code></pre></div>` : ''}</details>`;
}

/* ═══ LE CERVEAU — la base de règles, en une image ══════════════════════
   Un point par règle en vigueur que le lecteur lit, rangé par genre dans une
   zone. Un point creux attend d'être relu (`aRelire`) ; relu, il est plein :
   le cerveau s'allume à mesure qu'on y travaille. Un trait relie une règle aux
   mots de l'entreprise qu'elle emploie.

   À côté, un panneau : ce qui reste à faire, la liste d'une zone ou d'une
   recherche, ou une règle — elle se confirme, se corrige et se retire sur
   place. Qui en décide (`decide`) la change tout de suite ; les autres
   proposent. Le serveur juge tout (`POST /api/doctrine/versions`), et ses
   refus s'affichent tels quels. Ce que le profil ne lit pas se COMPTE, il ne
   se nomme pas.

   Le dessin double le panneau : ce qu'il montre s'atteint aussi au clavier.
   Il ne dépend que des règles, sans hasard : les mêmes règles donnent la
   même image, et une règle corrigée garde sa place. */

// Une zone : où elle naît dans l'image, le mot d'une de ses règles, son bouton « Ajouter », ce qu'on y range.
const CV_ZONES = {
  cadre: { x: 215, y: 300, un: 'Cadre', ajouter: 'Ajouter une section',
    dit: 'Le métier, le cap, les sources, qui décide de quoi. Tout le monde le lit.' },
  vocabulaire: { x: 395, y: 470, un: 'Mot', ajouter: 'Ajouter un mot', dit: 'Les mots de l’entreprise, et ce qu’ils veulent dire ici.' },
  regle: { x: 745, y: 585, un: 'Règle', ajouter: 'Ajouter une règle', dit: 'Ce qu’on compte, ce qu’on exclut, comment on calcule.' },
  piege: { x: 745, y: 300, un: 'Piège', ajouter: 'Ajouter un piège', dit: 'Les erreurs à ne plus refaire avec vos données.' },
  decision: { x: 470, y: 170, un: 'Décision', ajouter: 'Ajouter une décision', dit: 'Ce que l’entreprise a tranché, et pourquoi.' },
};
// Un genre que la page ne connaît pas se range au milieu.
const CV_AILLEURS = { x: 600, y: 350, un: 'Règle', ajouter: 'Ajouter', dit: '' };

function cvZone(genre) { return Object.hasOwn(CV_ZONES, genre) ? CV_ZONES[genre] : CV_AILLEURS; }
// Sa couleur : le rang du genre dans l'ordre de lecture, 1 à 5 ; 6 pour les autres.
function cvTeinte(genre) { const i = GENRES_VUE.findIndex(([c]) => c === genre); return i < 0 ? 6 : i + 1; }

// Le cerveau, vu de côté, le front à gauche ; son tronc ; le point d'où part la spirale.
const CV_L = 1000;
const CV_H = 760;
const CV_CENTRE = [510, 350];
const CV_CONTOUR = [[92, 408], [62, 340], [74, 262], [120, 188], [190, 128], [280, 84], [378, 56], [480, 44], [584, 48],
  [684, 72], [772, 114], [846, 174], [902, 250], [934, 336], [936, 420], [906, 486], [868, 520], [884, 566], [864, 618],
  [806, 656], [728, 664], [656, 640], [612, 600], [560, 604], [500, 626], [424, 636], [344, 620], [276, 584], [226, 534],
  [204, 486], [150, 462], [112, 440]];
const CV_TRONC = [[668, 600], [664, 690], [646, 744], [596, 744], [580, 690], [548, 590]];

// Une courbe lisse et fermée qui passe par chaque point.
function cvCourbe(points) {
  const p = (i) => points[(i + points.length) % points.length];
  return `${points.reduce((d, b, i) => {
    const [a, c, e] = [p(i - 1), p(i + 1), p(i + 2)];
    const vers = (k) => [b[k] + (c[k] - a[k]) / 6, c[k] - (e[k] - b[k]) / 6];
    const [[x1, x2], [y1, y2]] = [vers(0), vers(1)];
    return `${d}C${x1.toFixed(1)} ${y1.toFixed(1)} ${x2.toFixed(1)} ${y2.toFixed(1)} ${c.join(' ')}`;
  }, `M${points[0].join(' ')}`)}Z`;
}

// Un point est-il dans le contour, à `marge` au moins du bord ?
function cvDedans(x, y, marge) {
  let dedans = false;
  for (let i = 0, j = CV_CONTOUR.length - 1; i < CV_CONTOUR.length; j = i, i += 1) {
    const [ax, ay] = CV_CONTOUR[j];
    const [bx, by] = CV_CONTOUR[i];
    if ((by > y) !== (ay > y) && x < ((ax - bx) * (y - by)) / (ay - by) + bx) dedans = !dedans;
    const t = Math.max(0, Math.min(1, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / ((bx - ax) ** 2 + (by - ay) ** 2)));
    if (Math.hypot(x - ax - t * (bx - ax), y - ay - t * (by - ay)) < marge) return false;
  }
  return dedans;
}

/* Les places : une spirale de tournesol dans le contour, régulière sans être une grille. Leur nombre va par
   paliers : une règle de plus ne déplace pas les autres. */
const CV_PALIERS = [90, 130, 180, 250, 340, 460, 620, 840, 1140];
const cvPlacesGardees = new Map();

function cvPlaces(n) {
  const combien = CV_PALIERS.find((p) => p >= n * 1.12) || Math.ceil(n * 1.12);
  if (cvPlacesGardees.has(combien)) return cvPlacesGardees.get(combien);
  const angle = Math.PI * (3 - Math.sqrt(5));
  const poser = (pas) => {
    const places = [];
    for (let k = 0; pas * Math.sqrt(k + 0.5) < 640; k += 1) {
      const r = pas * Math.sqrt(k + 0.5);
      const [x, y] = [CV_CENTRE[0] + r * Math.cos(k * angle), CV_CENTRE[1] + r * Math.sin(k * angle)];
      if (cvDedans(x, y, Math.max(9, pas * 0.42))) places.push([x, y]);
    }
    return places;
  };
  // Le plus grand écart qui laisse assez de places.
  let [bas, haut] = [4, 120];
  for (let i = 0; i < 24; i += 1) {
    const pas = (bas + haut) / 2;
    if (poser(pas).length >= combien) bas = pas; else haut = pas;
  }
  const out = { r: Math.min(11, bas * 0.62), places: poser(bas).slice(0, combien) };
  cvPlacesGardees.set(combien, out);
  return out;
}

/* Le dessin, pur : à chaque règle sa place. Chaque zone grandit autour de son germe jusqu'à son nombre de
   règles, puis le germe va à son centre ; dans la zone, la plus ancienne est au milieu.
   → { r, points: [{ e, x, y }], vides: [[x, y]] } */
function cvDessin(entrees) {
  const { r, places } = cvPlaces(entrees.length);
  const zones = [...new Set(entrees.map((e) => e.genre))].sort((a, b) => cvTeinte(a) - cvTeinte(b) || a.localeCompare(b))
    .map((genre) => ({ germe: [cvZone(genre).x, cvZone(genre).y], regles: trierCadre(entrees.filter((e) => e.genre === genre)) }));
  const loin = (p, q) => (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2;
  let aQui = places.map(() => -1);
  for (let tour = 0; tour < 20; tour += 1) {
    const paires = zones.flatMap((z, i) => places.map((p, k) => [loin(p, z.germe) / z.regles.length, i, k]));
    paires.sort((a, b) => a[0] - b[0]);
    aQui = places.map(() => -1);
    const reste = zones.map((z) => z.regles.length);
    for (const [, i, k] of paires) if (reste[i] > 0 && aQui[k] < 0) { aQui[k] = i; reste[i] -= 1; }
    zones.forEach((z, i) => {
      const siennes = places.filter((_p, k) => aQui[k] === i);
      z.germe = [0, 1].map((c) => siennes.reduce((s, p) => s + p[c], 0) / siennes.length);
    });
  }
  const points = zones.flatMap((z, i) => {
    const siennes = places.filter((_p, k) => aQui[k] === i).sort((p, q) => loin(p, z.germe) - loin(q, z.germe));
    return z.regles.map((e, k) => ({ e, x: siennes[k][0], y: siennes[k][1] }));
  });
  return { r, points, vides: places.filter((_p, k) => aQui[k] < 0) };
}

/* ── Ce que la page sait d'une règle ────────────────────────────────────── */

/* À relire : personne ne l'a confirmée. Elle vient d'un import, ou c'est une hypothèse ; ce que le dépôt propose, lui,
   a été accepté dans « Demandes ». « C'est juste » en écrit la même version, signée de qui la confirme. */
function aRelire(e) { return e.porte === 'import' || sansAccentVue(e.nature) === 'hypothese'; }

/* Le titre d'une règle, en une ligne sans marques Markdown. Une ligne du journal importée met le sien en gras, puis
   le raconte : « **Le CA se lit net** — il se lisait brut ». Le gras suffit quand le texte redit le titre entier, signe
   pour signe ; sinon, le titre se montre entier. */
function cvTitre(e) {
  const nu = (t) => vueTexte(t).replace(/\*\*|`/g, '').replace(/\s+/g, ' ').trim();
  const [titre, texte] = [nu(e.titre), nu(e.texte)];
  const gras = /^\*\*([^*]+)\*\*/.exec(vueTexte(e.titre));
  // Un titre trop long finit par « … », souvent au milieu d'un mot : le texte le continue. Sinon, « 4 » n'est pas « 45 ».
  const entier = titre.replace(/ ?…$/, '');
  const i = texte.indexOf(entier);
  const redit = i >= 0 && (entier !== titre || !/^[.,]?[\p{L}\p{N}]/u.test(texte.slice(i + entier.length)));
  return (gras && redit ? nu(gras[1]) : titre) || 'Sans titre';
}

// Un texte réduit à ses mots, entre deux blancs : « L’OR, HT » → « l or ht ».
function cvMots(t) { return ` ${sansAccentVue(t).replace(/[^\p{L}\p{N}%€]+/gu, ' ').trim()} `; }

const cvMotsGardes = new WeakMap();
function cvMotsDe(e) {
  if (!cvMotsGardes.has(e)) cvMotsGardes.set(e, cvMots(`${e.titre} ${e.texte} ${e.ancre} ${e.id}`));
  return cvMotsGardes.get(e);
}

/* Les liens : [règle, mot] pour chaque mot du vocabulaire qu'une règle emploie, d'après le titre du mot
   (« Devis accepté, refusé »), et deux règles d'une même ancre. Un sigle court (« OR », « CA ») se
   cherche en capitales : autrement, il se confondrait avec un mot courant. */
function cvLiens(entrees) {
  const mots = entrees.filter((e) => e.genre === 'vocabulaire').map((e) => [e, e.titre.replace(/\([^)]*\)/g, ' ')
    .split(/[,;/:]| ou | et /).map((m) => m.trim()).filter((m) => m.length > 1 && /\p{L}/u.test(m)).map((m) => {
      if (m.length < 5 && m === m.toUpperCase()) {
        const sigle = new RegExp(`(^|[^\\p{L}\\p{N}])${m.replace(/[^\p{L}\p{N}]/gu, '.')}($|[^\\p{L}\\p{N}])`, 'u');
        return (x) => sigle.test(`${x.titre}\n${x.texte}`);
      }
      const mot = cvMots(m).trimEnd();
      return (x) => [' ', 's ', 'x '].some((fin) => cvMotsDe(x).includes(mot + fin));
    })]);
  const liens = [];
  const ancres = new Map();
  for (const e of entrees) {
    for (const [mot, formes] of mots) if (mot !== e && formes.some((dit) => dit(e))) liens.push([e, mot]);
    if (ancres.has(e.ancre)) liens.push([ancres.get(e.ancre), e]); else ancres.set(e.ancre, e);
  }
  return liens;
}

/* ── L'état de la page : ce qu'on regarde, ce qu'on a commencé ───────────
   `id` : la règle ouverte. `zone`, `quoi` (une des tâches), `q`, `domaine` :
   ce qui filtre. `mode` : lire, modifier, retirer, ajouter. `brouillons` : les
   textes commencés, qui survivent au clic sur un autre point — un par règle
   (son numéro), un par section à écrire (son titre), et '' pour une règle
   neuve, ou pour le texte d'une règle retirée entre-temps ; `ajout` : lequel
   de ces deux derniers on écrit. `aEcrire` : les sections que le fichier garde
   encore vides. */
function cvNeuf() {
  return { W: null, aEcrire: [], id: null, zone: '', quoi: '', q: '', domaine: '', mode: 'lire', ajout: '',
    dit: '', erreur: '', envoi: false, neuve: null, brouillons: new Map(), dessin: null, liens: [], trace: 0 };
}
let CV = cvNeuf();
const CV_SANS_DOMAINE = '-';
const CV_TACHES = {
  relire: { titre: 'À relire', mots: ['règle à relire', 'règles à relire'], garde: (e) => e.decide === true && aRelire(e) },
  conflit: { titre: 'Règles qui se contredisent', mots: ['règle en contredit une autre', 'règles se contredisent'], garde: (e) => e.conflit },
  mesure: { titre: 'Chiffres à revérifier', mots: ['chiffre à revérifier', 'chiffres à revérifier'], garde: (e) => mesureARevoir(e) },
};

function cvRegle() { return CV.id === null ? null : CV.W.entrees.find((e) => e.id === CV.id) || null; }

// Le texte commencé sur une règle s'ouvre avec elle. Si elle a changé depuis, il attend sous « Modifier ».
function cvBrouillon(e) {
  const b = CV.brouillons.get(e.id);
  return b && b.id === e.id ? b : null;
}

// Ce que la règle n° `id` est devenue dans `W` : elle-même, la version qui a pris sa place, ou null.
function cvSuite(id, W) {
  const avant = CV.W ? CV.W.entrees : [];
  const elle = avant.find((e) => e.id === id);
  const la = W.entrees.find((e) => e.id === id);
  if (la || !elle) return la || null;
  const absentes = (de, dans) => de.filter((e) => e.ancre === elle.ancre && !dans.some((x) => x.id === e.id));
  const neuves = absentes(W.entrees, avant);
  // Changée plusieurs fois depuis, sa version d'aujourd'hui vise un numéro que la page n'a pas vu. Si une autre règle
  // de l'ancre a changé aussi, on ne sait plus laquelle elle remplace : aucune.
  const seule = neuves.length === 1 && neuves[0].remplace.length > 0 && absentes(avant, W.entrees).length === 1;
  return neuves.find((e) => e.remplace.includes(id)) || (seule ? neuves[0] : null);
}

function cvFiltre() { return !!(CV.zone || CV.quoi || CV.q.trim() || CV.domaine); }

// Zone par zone ; le cadre dans son ordre, les mots de A à Z, le reste du plus récent au plus ancien.
function cvRanger(entrees) {
  return [...new Set(entrees.map((e) => e.genre))].sort((a, b) => cvTeinte(a) - cvTeinte(b)).flatMap((genre) => {
    const siennes = trierCadre(entrees.filter((e) => e.genre === genre));
    if (genre === 'vocabulaire') return siennes.sort((a, b) => a.titre.localeCompare(b.titre, 'fr'));
    return genre === 'cadre' ? siennes : siennes.reverse();
  });
}

// Les règles que les filtres gardent, dans l'ordre où elles se lisent ; ce qu'on cherche, d'abord dans les titres.
function cvChoix() {
  const garde = Object.hasOwn(CV_TACHES, CV.quoi) ? CV_TACHES[CV.quoi].garde : () => true;
  const cherche = cvMots(CV.q).trimEnd();
  const lues = CV.W.entrees.filter((e) => (!CV.zone || e.genre === CV.zone) && garde(e)
    && (!CV.domaine || (e.perimetre || CV_SANS_DOMAINE) === CV.domaine) && cvMotsDe(e).includes(cherche));
  const titre = (e) => cvMots(e.titre).includes(cherche);
  return [...cvRanger(lues.filter(titre)), ...cvRanger(lues.filter((e) => !titre(e)))];
}

// Le nom d'un domaine : celui de son groupe, sinon sa clé, écrite comme un nom (« bi » → « BI »). `W` : les règles lues.
function cvDomaine(cle, W = CV.W) {
  const g = W.perimetres.find((p) => p.cle === cle);
  if (g) return g.libelle;
  const mot = motVue(cle).replace(/[-_]+/g, ' ');
  return mot.length < 4 ? mot.toUpperCase() : majuscule(mot);
}

// L'image suit les règles ; leurs liens aussi.
function cvDessiner() {
  CV.dessin = cvDessin(CV.W.entrees);
  CV.liens = cvLiens(CV.W.entrees);
  CV.trace += 1;
}

/* La page vient d'être lue. Relue en place (`garde`), elle montre ce qu'on regardait ; sinon elle repart de
   l'accueil, ou de la règle qu'on vient lire depuis un chiffre (`_regleAttendue`). Un texte commencé suit sa règle,
   qui a pu changer de numéro ; si elle est retirée, il attend sous « Ajouter une règle », sauf si on y a déjà
   commencé un autre texte. */
let _regleAttendue = null;
function cvReprendre(W, aEcrire, garde) {
  const suite = (cle) => (typeof cle === 'number' ? cvSuite(cle, W) : null);
  const brouillons = new Map(CV.brouillons);
  const libre = () => { const b = brouillons.get(''); return !b || !`${b.titre}${b.texte}`.trim(); };
  let attend = null;
  for (const [cle, b] of CV.brouillons) {
    const la = suite(cle);
    const ou = la ? la.id : (typeof cle === 'number' && libre() ? '' : cle);
    if (ou !== cle) { brouillons.delete(cle); brouillons.set(ou, b); }
    if (cle === CV.id) attend = ou;
  }
  const e = suite(CV.id);
  CV = Object.assign(garde ? CV : Object.assign(cvNeuf(), { trace: CV.trace }), { W, aEcrire, brouillons });
  // La règle ouverte a changé : elle se lit d'abord. Retirée, son texte commencé peut en faire une neuve.
  if (CV.id !== null && (!e || e.id !== CV.id)) {
    const commence = attend !== null;
    Object.assign(CV, commence && !e ? { mode: 'ajouter', ajout: attend } : { mode: 'lire' }, commence ? { erreur: e
      ? 'Cette règle vient de changer. Votre texte est gardé : relisez-la, puis cliquez sur « Modifier ».'
      : 'Cette règle a été retirée, ou réservée à d’autres profils. Votre texte est gardé : cliquez sur « Ajouter » pour en faire une règle neuve.' } : {});
    cvOuvrir(e);
  }
  if (_regleAttendue !== null) {
    cvOuvrir(W.entrees.find((x) => x.id === _regleAttendue));
    _regleAttendue = null;
  }
  cvDessiner();
}

/* ── L'image et ses zones ───────────────────────────────────────────────── */

// Les points que l'image garde en vue ; null : tous. Pendant la relecture, ce qui est relu reste allumé.
function cvEnVue() {
  return CV.quoi === 'relire' || !cvFiltre() ? null : new Set(cvChoix());
}

// L'allure d'un point : relu ou à relire, en conflit, choisi, qui vient de changer, hors du filtre.
function cvClasses(e, gardees) {
  return [`cv-t${cvTeinte(e.genre)}`, aRelire(e) && 'creux', (e.conflit || mesureARevoir(e)) && 'en-alerte', e.id === CV.id && 'choisi',
    e.id === CV.neuve && 'neuve', gardees && !gardees.has(e) && 'hors'].filter(Boolean).join(' ');
}

function htmlImage() {
  const { r, points, vides } = CV.dessin;
  const gardees = cvEnVue();
  const rond = (x, y, rayon, plus) => `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${rayon.toFixed(1)}"${plus}/>`;
  return `<svg class="cv-dessin" viewBox="0 0 ${CV_L} ${CV_H}" role="img" data-trace="${CV.trace}"
      aria-label="${plurielVue(points.length, 'règle', 'règles')}, une par point, rangées par zone">
      <path class="cv-tronc" d="${cvCourbe(CV_TRONC)}"/><path class="cv-contour" d="${cvCourbe(CV_CONTOUR)}"/>
      <g class="cv-vides">${vides.map(([x, y]) => rond(x, y, r * 0.4, '')).join('')}</g><g class="cv-traits"></g>
      <g class="cv-points">${points.map((p) => rond(p.x, p.y, r, ` data-id="${p.e.id}" class="${cvClasses(p.e, gardees)}"`)).join('')}</g>
    </svg>`;
}

// Les genres du serveur, puis ceux que des règles portent sans qu'il les annonce : on les lit, on n'y ajoute rien.
function cvGenres() {
  const connus = CV.W.genres.map((g) => g.cle);
  const libelles = new Map(GENRES_VUE);
  const autres = [...new Set(CV.W.entrees.map((e) => e.genre))].filter((g) => g && !connus.includes(g));
  return CV.W.genres.concat(autres.map((g) => ({ cle: g, libelle: libelles.get(g) || g, ferme: true })));
}

// Les zones, autour de l'image : la légende, le filtre, et le chemin du clavier.
function htmlZones() {
  return cvGenres().map((g) => {
    const siennes = CV.W.entrees.filter((e) => e.genre === g.cle);
    const relire = siennes.filter(CV_TACHES.relire.garde).length;
    return `<button type="button" class="cv-zone cv-t${cvTeinte(g.cle)}" data-cv="zone:${escHtml(g.cle)}" aria-pressed="${
      CV.zone === g.cle}"><i class="cv-rond" aria-hidden="true"></i><span><b>${escHtml(g.libelle)}</b> ${siennes.length}${
      relire ? `<small>${relire} à relire</small>` : ''}</span></button>`;
  }).join('');
}

function htmlOutilsCerveau() {
  const domaines = [...new Set(CV.W.entrees.map((e) => e.perimetre).filter(Boolean))].sort((a, b) => cvDomaine(a).localeCompare(cvDomaine(b), 'fr'));
  const option = ([v, t]) => `<option value="${escHtml(v)}"${CV.domaine === v ? ' selected' : ''}>${escHtml(t)}</option>`;
  return `<div class="cv-cherche"><input type="search" name="cv-q" value="${escHtml(CV.q)}" placeholder="Chercher un mot, une règle"
      aria-label="Chercher un mot, une règle" autocomplete="off" spellcheck="false"></div>${domaines.length ? `<select name="cv-domaine"
      aria-label="Domaine">${[['', 'Tous les domaines'], ...domaines.map((d) => [d, cvDomaine(d)]), [CV_SANS_DOMAINE, 'Sans domaine']]
    .map(option).join('')}</select>` : ''}`;
}

/* ── Le panneau ─────────────────────────────────────────────────────────── */

function cvBouton(geste, mot, classe) {
  return `<button type="button" class="${classe || 'vue-btn second petit'}" data-cv="${escHtml(geste)}">${mot}</button>`;
}

// Une règle dans une liste : son point, son titre.
function htmlLigneRegle(e, plus) {
  return `<li><button type="button" class="cv-ligne cv-t${cvTeinte(e.genre)}${aRelire(e) ? ' creux' : ''}" data-cv="voir:${e.id}"><i
      class="cv-rond" aria-hidden="true"></i><span>${escHtml(cvTitre(e))}${plus ? `<small>${plus}</small>` : ''}</span></button></li>`;
}

// Ce que la dernière écriture a fait, ou ce qui l'a empêchée.
function htmlSuiteCerveau() {
  if (CV.erreur) return `<p class="vue-alerte">${CV.erreur}</p>`;
  return CV.dit ? `<div class="cv-fait">${iconeVue('coche')}<div>${CV.dit}</div></div>` : '';
}

// Où en est la relecture, parmi les règles dont ce compte décide.
function htmlAvancee() {
  const miennes = CV.W.entrees.filter((e) => e.decide);
  const relues = miennes.filter((e) => !aRelire(e)).length;
  return relues === miennes.length ? '' : `<div class="cv-avancee"><progress max="${miennes.length}" value="${relues}"
      aria-label="Règles relues"></progress><span>${plurielVue(relues, 'règle relue', 'règles relues')} sur ${miennes.length}</span></div>`;
}

function htmlAccueilCerveau() {
  const W = CV.W;
  const tache = (geste, mots) => `<li>${cvBouton(geste, `<span>${escHtml(mots)}</span>${iconeVue('fleche')}`, 'cv-tache')}</li>`;
  const taches = Object.entries(CV_TACHES).map(([cle, t]) => [cle, t, W.entrees.filter(t.garde).length]).filter(([, , n]) => n)
    .map(([cle, t, n]) => tache(`tache:${cle}`, plurielVue(n, ...t.mots)))
    .concat(W.ecrire ? CV.aEcrire.map((titre) => tache(`section:${titre}`, `À écrire : ${titre}`)) : []);
  const signees = W.entrees.filter((e) => !aRelire(e) && e.porte !== 'demo')
    .sort((a, b) => b.cree_le.localeCompare(a.cree_le) || b.id - a.id).slice(0, 5);
  const notes = [
    W.masquees ? `${plurielVue(W.masquees, 'règle réservée', 'règles réservées')} à d’autres profils.` : '',
    W.tronque ? `Seules les ${W.entrees.length} règles les plus importantes s’affichent. Demandez les autres à votre IA.` : '',
    W.ecrire ? '' : 'Pour modifier une règle, connectez-vous à votre compte.'].filter(Boolean);
  return `<h2 class="cv-titre" tabindex="-1">${W.entrees.length ? plurielVue(W.entrees.length, 'règle', 'règles') : 'Aucune règle pour l’instant'}</h2>
    ${W.entrees.length ? '' : '<p class="vue-doux">Le cerveau se remplit pendant l’installation, puis au fil du travail.</p>'}
    ${taches.length ? `<section class="cv-bloc"><h3>À faire</h3>${htmlAvancee()}<ul class="cv-liste">${taches.join('')}</ul></section>` : ''}
    ${signees.length ? `<section class="cv-bloc"><h3>Derniers changements</h3><ul class="cv-liste">${signees.map((e) =>
    htmlLigneRegle(e, escHtml([dateVue(e.cree_le), auteurVue(e)].filter(Boolean).join(', ')))).join('')}</ul></section>` : ''}
    ${W.ecrire ? `<div class="vue-actions">${cvBouton('ajouter:', 'Ajouter une règle')}</div>` : ''}
    ${notes.map((n) => `<p class="vue-doux">${n}</p>`).join('')}`;
}

function htmlListeCerveau(choix) {
  const T = Object.hasOwn(CV_TACHES, CV.quoi) ? CV_TACHES[CV.quoi] : null;
  const cherche = CV.q.trim();
  const zone = cvGenres().find((g) => g.cle === CV.zone);
  const domaine = CV.domaine === CV_SANS_DOMAINE ? 'Sans domaine' : cvDomaine(CV.domaine);
  const titre = T ? T.titre : (cherche ? `« ${cherche} »` : (zone ? zone.libelle : domaine));
  const vide = cherche ? 'Aucune règle n’en parle.' : (T ? 'Tout est à jour.' : 'Rien d’écrit pour l’instant.');
  return `<div class="cv-chemin">${cvBouton('accueil:', 'Tout le cerveau', 'dv-lien')}</div>
    <h2 class="cv-titre" tabindex="-1">${escHtml(titre)} <span>${choix.length}</span></h2>
    ${!T && !cherche && CV.zone ? `<p class="vue-doux">${cvZone(CV.zone).dit}</p>` : ''}
    ${CV.quoi === 'relire' && choix.length ? `${htmlAvancee()}<p class="vue-doux">Personne ne les a encore confirmées. Lisez-les une par une, et
      dites si c’est juste.</p><div class="vue-actions">${cvBouton(`voir:${choix[0].id}`, 'Commencer', 'vue-btn petit')}</div>` : ''}
    ${choix.length ? `<ul class="cv-liste">${choix.map((e) => htmlLigneRegle(e)).join('')}</ul>` : `<p class="vue-vide">${vide}</p>`}
    ${CV.W.ecrire && zone && !zone.ferme && !T ? `<div class="vue-actions">${
    cvBouton(`ajouter:${CV.zone}`, cvZone(CV.zone).ajouter)}</div>` : ''}`;
}

// D'où vient une règle, en une phrase.
function cvSignature(e) {
  const le = e.cree_le ? ` le ${dateVue(e.cree_le)}` : '';
  if (e.porte === 'demo') return 'Un exemple, pour la démonstration.';
  if (e.porte === 'import') return `Reprise de vos documents${le}. Personne ne l’a encore relue ici.`;
  const par = e.auteur ? ` par ${auteurVue(e)}` : '';
  return sansAccentVue(e.nature) === 'hypothese' ? `Une hypothèse écrite${par}${le}. Personne ne l’a encore confirmée.` : `Signée${par}${le}.`;
}

// Sous une règle : d'où elle vient, qui l'a décidée, jusqu'à quand elle vaut.
function htmlPiedRegle(e) {
  const autorite = sansAccentVue(e.nature) === 'decide' && e.autorite && e.autorite !== e.domaine
    ? ` Décidé par : ${escHtml(e.autorite.replace(/`/g, ''))}.` : '';
  const validite = validiteVue(e.valide_du, e.valide_au, new Date());
  return `<p class="vue-doux">${escHtml(cvSignature(e))}${autorite}${validite ? ` ${escHtml(majuscule(validite))}.` : ''}</p>`;
}

// Au-dessus de son titre : sa couleur, sa sorte, son domaine, ce qui l'empêche de faire foi.
function htmlSorteRegle(e, W) {
  return `<p class="cv-genre cv-t${cvTeinte(e.genre)}${aRelire(e) ? ' creux' : ''}"><i class="cv-rond" aria-hidden="true"></i>${
    [cvZone(e.genre).un, e.perimetre ? escHtml(cvDomaine(e.perimetre, W)) : ''].filter(Boolean).join(' · ')}${
    e.conflit ? badgeVue('confirmer', 'En conflit') : ''}${mesureARevoir(e) ? badgeVue('confirmer', 'Mesure à revoir') : ''}</p>`;
}

/* La borne du serveur, sous le champ. Un texte déjà plus long se corrige, sans s'allonger : `avant`, le sien. */
function auPlusVue(court, avant) {
  return `<span class="dv-aide">${Math.max(court, vueTexte(avant).length).toLocaleString('fr-FR')} caractères au plus.</span>`;
}

/* Un formulaire du panneau. `B` : le texte commencé ; `avant` : la règle qu'il corrige ; `domaines` : [clé, mot],
   vide quand il n'y a rien à choisir ; `aide` : ce qui se passe à l'envoi. */
function htmlFormCerveau(geste, B, { avant, genres, domaines, bouton, aide, options }) {
  const choix = (nom, mot, liste, choisi) => `<label>${mot}<select name="${nom}">${liste.map(([v, t]) =>
    `<option value="${escHtml(v)}"${v === choisi ? ' selected' : ''}>${escHtml(t)}</option>`).join('')}</select></label>`;
  return `<form class="dv-form" data-cv-form="${geste}" autocomplete="off">
      ${genres ? choix('genre', 'Zone', genres, B.genre) : ''}
      <label>Titre<input type="text" name="titre" maxlength="190" required placeholder="L’essentiel en une phrase" value="${escHtml(B.titre)}">
        ${auPlusVue(90, avant && avant.titre)}</label>
      <label>Texte<textarea name="texte" rows="9" maxlength="${B.genre === 'cadre' ? 20000 : 8000}" required
        placeholder="Comme vous l’expliqueriez à un collègue">${escHtml(B.texte)}</textarea>
        ${auPlusVue(B.genre === 'cadre' ? 5000 : 800, avant && avant.texte)}</label>
      ${domaines.length > 1 ? choix('domaine', 'Domaine', domaines, B.domaine) : ''}
      <p class="dv-aide">${aide}</p>
      <div class="dv-form-pied"><button type="submit" class="vue-btn petit">${bouton}</button>${cvBouton('annuler:', 'Annuler')}${
  cvBouton(options, 'Plus d’options', 'dv-lien')}</div>
    </form>`;
}

/* Les domaines où qui en décide peut ranger une règle : le sien d'abord, puis ceux dont il décide. Sans domaine,
   elle va dans n'importe lequel ; elle ne le perd plus ensuite. Un sujet change de domaine en entier : aucun choix
   quand une autre règle porte la même ancre. */
function cvDomaines(e) {
  if (e.genre === 'cadre' || !e.decide || CV.W.entrees.some((x) => x !== e && x.ancre === e.ancre)) return [];
  const decidee = sansAccentVue(e.nature) === 'decide';
  const tous = [e.perimetre, ...CV.W.mandats, ...(e.perimetre || decidee ? [] : CV.W.perimetres.map((p) => p.cle))];
  return [...new Set(tous)].filter((d) => d || !decidee).map((d) => [d, d ? cvDomaine(d) : 'Sans domaine']);
}

// Ce que son lecteur ne peut pas demander de remplacer : un « décidé », une mesure sans sa requête. Il le contredit.
function cvContredit(e) {
  const nature = sansAccentVue(e.nature);
  return !e.decide && (nature === 'decide' || (nature === 'mesure' && !(e.mesure && e.mesure.requete)));
}

// Une règle change ce que l'IA sait, jamais le calcul d'une carte : la page le dit avant d'enregistrer.
const CV_CALCULS = ' Les cartes gardent leur calcul : pour le changer, demandez-le à votre IA.';

// Avant d'enregistrer, la page dit qui lira le texte : l'historique le garde, même corrigé ensuite.
function htmlModifierRegle(e) {
  const date = (choisir) => `Si la règle change à partir d’une date, ${choisir} « Compléter ».`;
  let lu = 'Tout le monde lira le nouveau.';
  if (e.sources.length) lu = date('ouvrez « Plus d’options » et choisissez');
  else if (e.genre !== 'cadre') {
    lu = `Tout le monde lira le nouveau : pour le réserver à qui a accès à certaines données, ouvrez « Plus d’options ». ${date('choisissez-y')}`;
  }
  return htmlFormCerveau('modifier', CV.brouillons.get(e.id) || { genre: e.genre, titre: cvTitre(e), texte: e.texte, domaine: e.perimetre }, {
    avant: e, domaines: cvDomaines(e), options: `options:${e.id}`, bouton: e.decide ? 'Enregistrer' : 'Proposer',
    aide: e.decide ? `Votre texte remplace l’ancien tout de suite, y compris pour le passé. L’historique garde l’ancien. ${lu}${e.genre === 'cadre' ? '' : CV_CALCULS}`
      : `Un responsable lira votre version, puis ${cvContredit(e) ? 'gardera la bonne' : 'décidera'}. D’ici là, la règle ne change pas.` });
}

function htmlAjouterRegle() {
  const B = CV.brouillons.get(CV.ajout);
  const Z = cvZone(B.genre);
  const cles = B.genre === 'cadre' ? [] : [...new Set(['', ...CV.W.perimetres.map((p) => p.cle), ...CV.W.mandats])];
  return `<div class="cv-chemin">${cvBouton('retour:', 'Retour', 'dv-lien')}</div>
    <h2 class="cv-titre" tabindex="-1">${Z.ajouter}</h2>
    ${htmlFormCerveau('ajouter', B, { genres: CV.W.genres.map((g) => [g.cle, g.libelle]), options: 'options:', bouton: 'Ajouter',
    domaines: cles.map((d) => [d, d ? cvDomaine(d) : (CV.W.perimetres.length ? 'Celui de mon groupe' : 'Sans domaine')]),
    aide: `${Z.dit}${B.genre === 'cadre' ? '' : ` Une fois en vigueur, ${(B.sources || []).length ? 'seuls ceux qui lisaient l’ancienne la liront.'
      : 'tout le monde la lira : pour la réserver à qui a accès à certaines données, ouvrez « Plus d’options ».'}${CV_CALCULS}`}` })}`;
}

function htmlRetirerRegle(e) {
  return `<form class="dv-form cv-bloc" data-cv-form="retirer" autocomplete="off">
      <p>${e.decide ? 'Votre IA ne la suivra plus. L’historique la garde.' : 'Un responsable décidera. D’ici là, elle reste en vigueur.'}</p>
      <label>Pourquoi ? (facultatif)<input type="text" name="texte" maxlength="500"></label>
      <div class="dv-form-pied"><button type="submit" class="vue-btn petit">${e.decide ? 'Retirer' : 'Proposer'}</button>${
  cvBouton('annuler:', 'Annuler')}</div>
    </form>`;
}

// Celles qui disent le contraire d'elle, sur le même sujet. En garder une demande de décider de toutes.
function cvContraires(e) { return e.conflit ? CV.W.entrees.filter((x) => x.ancre === e.ancre && x.conflit && x !== e) : []; }
function cvTranche(e) { return CV.W.ecrire && [e, ...cvContraires(e)].every((x) => x.decide); }

/* Ce qu'on peut faire d'une règle. `decide` absent : le serveur n'a pas pu dire qui en décide, la page n'offre
   rien. Ce que le lecteur ne pourrait pas retirer — un « décidé », une mesure —, il propose de le corriger. Une
   mesure se corrige avec sa requête, dans la fenêtre d'écriture ; à revoir, elle ne se signe pas : ce serait prendre
   pour bon le chiffre qu'elle ne prouve plus. */
function htmlGestesRegle(e) {
  if (!CV.W.ecrire || e.decide === null) return '';
  const retirable = e.decide || ['declare', 'hypothese'].includes(sansAccentVue(e.nature));
  const signer = cvContraires(e).length ? (cvTranche(e) ? cvBouton(`garder:${e.id}`, 'Garder celle-ci', 'vue-btn petit') : '')
    : (e.decide && aRelire(e) ? cvBouton(`juste:${e.id}`, 'C’est juste', 'vue-btn petit') : '');
  const requete = !!(e.mesure && e.mesure.requete);
  return `${e.decide && sansAccentVue(e.nature) === 'mesure' && !requete
    ? '<p class="vue-doux">Sa requête manque : confirmée ou corrigée, elle passera de « mesuré » à « déclaré ».</p>' : ''}
    <div class="vue-actions cv-gestes">${mesureARevoir(e) ? '' : signer}${
  cvBouton(`${requete ? 'options' : 'modifier'}:${e.id}`, e.decide ? 'Modifier' : 'Proposer une correction')}${
  retirable ? cvBouton(`retirer:${e.id}`, e.decide ? 'Retirer' : 'Proposer de la retirer') : ''}</div>`;
}

// Qui décide de ces règles en garde une ; l'historique garde les autres.
function htmlConflit(e) {
  const autres = cvContraires(e);
  const garder = cvTranche(e);
  return autres.length ? `<section class="cv-bloc"><h3>${autres.length > 1 ? 'D’autres règles disent' : 'Une autre règle dit'} le contraire</h3>
    ${autres.map((x) => `<div class="dv-reponse"><b>${escHtml(cvTitre(x))}</b>${htmlTexteRegle(x.texte)}${
    garder && !mesureARevoir(x) ? `<div class="vue-actions">${cvBouton(`garder:${x.id}`, 'Garder celle-ci')}</div>` : ''}</div>`).join('')}${
    garder ? '' : '<p class="vue-doux">Un responsable doit choisir.</p>'}</section>` : '';
}

function htmlRegle(e) {
  const choix = cvChoix();
  const i = choix.indexOf(e);
  const liees = [...new Set(CV.liens.filter((l) => l.includes(e)).map(([a, b]) => (a === e ? b : a)))];
  const pas = (n, mot, classe) => `<button type="button" class="cv-pas${classe}" data-cv="voir:${choix[(i + n + choix.length) % choix.length].id}"
      aria-label="${mot}">${iconeVue('fleche')}</button>`;
  const tete = `<div class="cv-chemin">${cvBouton(cvFiltre() ? 'retour:' : 'accueil:', cvFiltre() ? 'Retour à la liste' : 'Tout le cerveau', 'dv-lien')}${
    cvFiltre() && i >= 0 && choix.length > 1 ? `<span>${i + 1} sur ${choix.length}${pas(-1, 'Précédente', ' avant')}${pas(1, 'Suivante', '')}</span>` : ''}</div>
    ${htmlSorteRegle(e, CV.W)}`;
  if (CV.mode === 'modifier' || cvBrouillon(e)) return `${tete}<h2 class="cv-titre" tabindex="-1">Modifier</h2>${htmlModifierRegle(e)}`;
  return `${tete}
    <h2 class="cv-titre" tabindex="-1">${escHtml(cvTitre(e))}</h2>
    ${htmlTexteRegle(e.texte)}${htmlMesure(e)}
    ${htmlPiedRegle(e)}
    ${CV.mode === 'retirer' ? htmlRetirerRegle(e) : htmlGestesRegle(e)}
    ${htmlConflit(e)}
    ${htmlChiffresConcernes(e)}
    ${liees.length ? `<section class="cv-bloc"><h3>Reliée à</h3><div class="cv-liees">${liees.slice(0, 12).map((x) => cvBouton(`voir:${x.id}`,
    `<i class="cv-rond" aria-hidden="true"></i><span>${escHtml(cvTitre(x))}</span>`, `cv-lien cv-t${cvTeinte(x.genre)}${aRelire(x) ? ' creux' : ''}`)).join('')}${
    liees.length > 12 ? `<span class="vue-doux">et ${plurielVue(liees.length - 12, 'autre', 'autres')}</span>` : ''}</div></section>` : ''}
    <details class="cv-details"><summary>Détails</summary><p class="dv-entree-pied">${natureVue(e.nature)}${
  piedEntree(e, new Date(), true).map((m) => `<span>${m}</span>`).join('')}${cvBouton(`historique:${e.ancre}`, 'Historique', 'dv-lien')}</p></details>`;
}

function htmlPanneau() {
  if (CV.mode === 'ajouter') return htmlAjouterRegle();
  const e = cvRegle();
  if (e) return htmlRegle(e);
  return cvFiltre() ? htmlListeCerveau(cvChoix()) : htmlAccueilCerveau();
}

function htmlCerveau() {
  if (!CV.W.servie) return '';
  if (!CV.W.lisible) {
    return '<p class="vue-alerte">Les règles n’ont pas pu être lues : la base du cockpit ne répond pas. Rechargez la page dans quelques minutes.</p>';
  }
  return `<section class="cv" aria-label="Le cerveau de l’entreprise">
      <div class="cv-scene"><div class="cv-outils">${htmlOutilsCerveau()}</div><div class="cv-zones">${htmlZones()}</div>
        <div class="cv-image">${htmlImage()}<div class="cv-bulle" hidden></div></div>
        ${CV.W.entrees.some(aRelire) ? `<p class="cv-legende"><span><i class="cv-rond" aria-hidden="true"></i>relue</span><span class="creux"><i
          class="cv-rond" aria-hidden="true"></i>à relire</span></p>` : ''}</div>
      <div class="cv-panneau"><div class="cv-dit" role="status">${htmlSuiteCerveau()}</div><div class="cv-contenu">${htmlPanneau()}</div></div>
    </section>`;
}

/* ── Écrire ─────────────────────────────────────────────────────────────── */

/* Le corps d'une écriture sur la règle `e` : une nouvelle version de son ancre, avec tous ses champs. Qui en
   décide la remplace, ou la retire. Les autres proposent ; ce qu'ils ne peuvent pas remplacer (`cvContredit`), leur
   texte le contredit, et un responsable tranche. */
function cvCorps(e, relation, champs) {
  const nature = sansAccentVue(e.nature);
  const prouvee = nature === 'mesure' && !!(e.mesure && e.mesure.requete);
  const corps = { partage: 'commune', ancre: e.ancre, genre: e.genre, nature: nature === 'decide' && e.decide ? 'decide' : 'declare',
    titre: e.titre, texte: e.texte, sources: e.sources, domaine: e.domaine, valide_du: e.valide_du, valide_au: e.valide_au,
    relation: cvContredit(e) ? 'contredit' : relation, remplace: [e.id] };
  if (prouvee && relation === 'remplace') {
    corps.nature = 'mesure';
    corps.mesure = { requete: e.mesure.requete, resultat: e.mesure.resultat, le: e.mesure.le };
  }
  return Object.assign(corps, champs);
}

// Garder une version, parmi celles qui se contredisent : elle les remplace toutes. Face à une décision, c'en est une.
function cvCorpsGarder(e) {
  const toutes = CV.W.entrees.filter((x) => x.ancre === e.ancre && x.conflit);
  const decidee = toutes.find((x) => sansAccentVue(x.nature) === 'decide');
  const corps = cvCorps(e, 'remplace', Object.assign({ remplace: toutes.map((x) => x.id) }, decidee ? { nature: 'decide', domaine: decidee.domaine } : {}));
  if (decidee) delete corps.mesure;
  return corps;
}

// Une règle neuve. Une décision, dans un domaine dont le compte décide, est « décidée » ; le reste est « déclaré ».
function cvCorpsNeuf(B, W = CV.W) {
  const [domaine, sources] = B.genre === 'cadre' ? ['', []] : [B.domaine, B.sources || []];
  const section = B.genre === 'cadre' && B.section ? B.section : B.titre;
  return { partage: 'commune', ancre: ancreProposee(B.genre, section), genre: B.genre, titre: B.titre, texte: B.texte, sources, domaine,
    nature: B.genre === 'decision' && W.mandats.includes(domaine) ? 'decide' : 'declare' };
}

/* Une règle vient de changer : la page le sait sans tout relire. Les versions remplacées s'en vont ; la neuve prend
   leur place dans l'image (`depuis`). `r` : ce que le serveur en a fait. → les versions remplacées. */
function cvPoser(corps, r) {
  const { version } = r;
  const visees = CV.W.entrees.filter((x) => vueTableau(corps.remplace).includes(x.id));
  CV.W.entrees = CV.W.entrees.filter((x) => !visees.includes(x));
  if (corps.relation !== 'retrait') {
    const M = vueObjet(typeof META === 'undefined' ? null : META);
    // Une décision relue telle quelle reste à qui l'a prise ; réécrite, le serveur dira à qui elle est (`_DECISION`).
    const relue = visees.find((x) => sansAccentVue(x.nature) === 'decide'
      && ['domaine', 'titre', 'texte', 'valide_du', 'valide_au'].every((k) => x[k] === corps[k]));
    CV.W.entrees.push(lireEntree(Object.assign({}, corps, { id: version, porte: 'web', auteur: vueObjet(M.compte).email, decide: true,
      cree_le: new Date().toISOString(), autorite: relue ? relue.autorite : '', perimetre: corps.domaine || r.groupe || (visees[0] || {}).perimetre,
      chiffres: (visees[0] || {}).chiffres, depuis: Math.min(version, ...visees.map((x) => x.depuis || x.id)) })));
    CV.neuve = version;
  }
  cvDessiner();
  return visees;
}

// Le panneau se fige le temps d'un envoi : un double clic n'écrit pas deux fois.
function cvFiger(envoi) {
  CV.envoi = envoi;
  const panneau = document.querySelector('.cv-panneau');
  if (panneau) panneau.classList.toggle('envoi', envoi);
}

// Ce qu'une écriture a fait : elle s'applique, ou elle attend une décision.
function cvDire(corps, r) {
  if (r.etat !== 'validee') {
    // Personne ne pourrait en décider : le serveur le dit, et pourquoi.
    const seul = /^(personne|aucune des personnes) /.test(r.avertissement) ? `<p>${escHtml(majuscule(r.avertissement))}.</p>` : '';
    return `<p>Proposée : ${escHtml(quiDecideVue(r))} décidera.</p>${seul}${r.demande !== null && demandesServies()
      ? cvBouton(`demande:${r.demande}`, 'Voir ma demande', 'dv-lien') : ''}`;
  }
  const mot = { retrait: 'Retirée', remplace: 'Signée' }[corps.relation] || 'Ajoutée';
  // Retirée, elle quitte l'image : son historique s'ouvre encore d'ici.
  return `<p>${mot} : « ${escHtml(cvTitre(corps))} ».</p>${corps.relation === 'retrait'
    ? cvBouton(`historique:${corps.ancre}`, 'Historique', 'dv-lien') : (corps.relation ? '' : htmlDejaDit(r))}`;
}

/* Un refus : le texte commencé reste, sa raison se lit au-dessus. Une règle que quelqu'un a changée ou retirée
   entre-temps : la page se relit, et dit où attend le texte commencé (`cvReprendre`). */
function cvRefuser(corps, r) {
  const message = vueTexte(r.message);
  const deja = r.conflit ? CV.W.entrees.find((x) => x.ancre === corps.ancre) : null;
  const change = !r.conflit && corps.relation && /^(remplace|relation) :/.test(message);
  CV.dit = '';
  if (change) CV.erreur = 'Cette règle vient de changer.';
  else if (deja) CV.erreur = `Une règle porte déjà ce titre. ${cvBouton(`voir:${deja.id}`, 'La voir', 'dv-lien')}`;
  else CV.erreur = r.conflit ? 'Une règle porte déjà ce titre. Changez-le.' : `${escHtml(majuscule(message))}.`;
  const panneau = document.querySelector('.cv-panneau');
  if (panneau) {
    panneau.querySelector('.cv-dit').innerHTML = htmlSuiteCerveau();
    panneau.scrollTop = 0;
  }
  if (change) rafraichirDoctrine();
  return r;
}

async function cvEnvoyer(corps) {
  if (CV.envoi) return null;
  const suite = cvChoix();
  const rang = suite.indexOf(cvRegle());
  const partis = corps.relation ? corps.remplace : [CV.ajout];
  cvFiger(true);
  const r = await envoyerVersion(corps);
  cvFiger(false);
  if (!r.ok) return cvRefuser(corps, r);
  for (const cle of partis) CV.brouillons.delete(cle);
  Object.assign(CV, { dit: cvDire(corps, r), erreur: '' });
  const ouverte = cvRegle();
  const visees = r.etat === 'validee' ? cvPoser(corps, r) : [];
  // Encore sur elle : la suivante de la tâche, ou elle-même, à jour — à moins d'avoir ouvert autre chose entre-temps.
  if (r.etat === 'validee' && (CV.mode === 'ajouter' || (ouverte && !cvRegle()))) {
    const reste = cvChoix();
    const neuve = CV.W.entrees.find((x) => x.id === r.version) || null;
    cvOuvrir(CV.quoi ? suite.slice(rang + 1).find((x) => reste.includes(x)) || reste[0] || null : neuve);
  }
  CV.mode = 'lire';
  cvMontrer(true);
  // Ce que seul le serveur sait : une section que le fichier gardait vide vit en base ; un conflit est levé, ou non.
  if ((corps.genre === 'cadre' && !corps.relation) || visees.some((x) => x.conflit)) rafraichirDoctrine();
  return r;
}

// Un texte commencé ici — sur la règle n° `id`, ou null — est parti par la fenêtre d'écriture : la page, en se
// relisant, montre ce qu'il est devenu.
function cvEcrite(id, version) {
  CV.brouillons.delete(id === null ? CV.ajout : id);
  Object.assign(CV, { mode: 'lire', dit: '', erreur: '' }, version === null ? {} : { id: version, neuve: version });
}

/* ── Les gestes ─────────────────────────────────────────────────────────── */

function cvOuvrir(e) { CV.id = e ? e.id : null; }

// Un trait d'une règle à une autre, qui s'incurve vers le centre du cerveau.
function cvTrait(a, b) {
  const milieu = [(a.x + b.x) / 2, (a.y + b.y) / 2].map((v, i) => (v + (CV_CENTRE[i] - v) * 0.2).toFixed(1));
  return `M${a.x.toFixed(1)} ${a.y.toFixed(1)}Q${milieu.join(' ')} ${b.x.toFixed(1)} ${b.y.toFixed(1)}`;
}

/* Reposer ce que l'état a changé, sans toucher au champ où l'on écrit. `lire` : l'attention va au panneau — son
   titre prend le focus, et il vient à l'écran quand il est sous l'image. */
function cvMontrer(lire) {
  const cv = document.querySelector('.cv');
  if (!cv) return;
  const un = (sel) => cv.querySelector(sel);
  if (un('.cv-dessin').getAttribute('data-trace') !== String(CV.trace)) {
    un('.cv-image').innerHTML = `${htmlImage()}<div class="cv-bulle" hidden></div>`;
  } else {
    const gardees = cvEnVue();
    const parId = new Map(CV.W.entrees.map((e) => [String(e.id), e]));
    for (const rond of un('.cv-points').children) rond.setAttribute('class', cvClasses(parId.get(rond.getAttribute('data-id')), gardees));
  }
  const e = cvRegle();
  const place = new Map(CV.dessin.points.map((p) => [p.e, p]));
  un('.cv-traits').innerHTML = e ? `<path class="cv-t${cvTeinte(e.genre)}" d="${CV.liens.filter((l) => l.includes(e))
    .map(([a, b]) => cvTrait(place.get(a), place.get(b))).join('')}"/>` : '';
  un('.cv-zones').innerHTML = htmlZones();
  // La zone qui parle reste en place : un lecteur d'écran l'annonce quand elle change.
  un('.cv-dit').innerHTML = htmlSuiteCerveau();
  un('.cv-contenu').innerHTML = htmlPanneau();
  poserValeursCourtes(un('.cv-contenu'));
  if (!lire) return;
  un('.cv-bulle').hidden = true;
  const panneau = un('.cv-panneau');
  panneau.scrollTop = 0;
  if (panneau.getBoundingClientRect().top >= un('.cv-image').getBoundingClientRect().bottom && panneau.scrollIntoView) {
    panneau.scrollIntoView({ block: 'start' });
  }
  const titre = un('.cv-titre');
  if (titre && titre.focus) titre.focus({ preventScroll: true });
}

// Aller ailleurs dans le cerveau : ce qu'une écriture a dit s'efface.
function cvAller(etat) {
  Object.assign(CV, { mode: 'lire', dit: '', erreur: '', neuve: null }, etat);
  const outils = document.querySelector('.cv-outils');
  if (outils && ('q' in etat || 'domaine' in etat)) outils.innerHTML = htmlOutilsCerveau();
  cvMontrer(true);
}

const CV_ACCUEIL = { id: null, zone: '', quoi: '', q: '', domaine: '' };
const CV_GESTES = {
  accueil: () => cvAller(CV_ACCUEIL),
  retour: () => cvAller({ id: null }),
  zone: (genre) => cvAller({ id: null, quoi: '', zone: CV.zone === genre && CV.id === null ? '' : genre }),
  tache: (quoi) => cvAller(Object.assign({}, CV_ACCUEIL, { quoi })),
  voir: (id) => {
    cvOuvrir(CV.W.entrees.find((e) => e.id === vueEntier(id)));
    cvAller({});
  },
  modifier: () => cvAller({ mode: 'modifier' }),
  retirer: () => cvAller({ mode: 'retirer' }),
  annuler: () => {
    if (CV.mode !== 'retirer') CV.brouillons.delete(CV.mode === 'ajouter' ? CV.ajout : CV.id);
    cvAller({});
  },
  // Un texte commencé reste, dans la zone où l'on veut maintenant le ranger.
  ajouter: (genre) => {
    const B = CV.brouillons.get('') || { titre: '', texte: '', genre: 'regle', domaine: CV.domaine === CV_SANS_DOMAINE ? '' : CV.domaine };
    CV.brouillons.set('', Object.assign(B, genre ? { genre } : {}));
    cvAller({ mode: 'ajouter', ajout: '', id: null });
  },
  section: (titre) => {
    if (!CV.brouillons.has(titre)) CV.brouillons.set(titre, { genre: 'cadre', titre, texte: '', domaine: '', section: titre });
    cvAller({ mode: 'ajouter', ajout: titre, id: null });
  },
  juste: () => cvEnvoyer(cvCorps(cvRegle(), 'remplace')),
  garder: (id) => cvEnvoyer(cvCorpsGarder(CV.W.entrees.find((e) => e.id === vueEntier(id)))),
  // La fenêtre d'écriture, sur le texte commencé : sources, dates, mesure.
  options: (id) => {
    const B = CV.brouillons.get(id ? CV.id : CV.ajout);
    const e = id ? cvRegle() : { id: null, sources: B.sources };
    return ouvrirEcriture(B ? B.genre : e.genre, CV.W, null, Object.assign({}, e, B ? { genre: B.genre, titre: B.titre, texte: B.texte,
      domaine: B.domaine } : {}, B && B.section ? { ancre: ancreProposee('cadre', B.section) } : {}));
  },
  historique: (ancre) => ouvrirHistorique(ancre),
  demande: (id) => ouvrirDemande(id),
};

// Le point le plus proche de la souris ou du doigt, parmi ceux qui sont en vue, ou null s'il n'y en a pas tout près.
function cvPointSous(ev, svg) {
  const cadre = svg.getBoundingClientRect();
  // L'image tient en entier dans son cadre, au milieu : un point du dessin fait `echelle` pixels.
  const echelle = Math.min(cadre.width / CV_L, cadre.height / CV_H);
  if (!echelle) return null;
  const [dx, dy] = [(cadre.width - CV_L * echelle) / 2, (cadre.height - CV_H * echelle) / 2];
  const [x, y] = [ev.clientX - cadre.left, ev.clientY - cadre.top];
  const gardees = cvEnVue();
  let [proche, d] = [null, Math.max(CV.dessin.r * 1.6 * echelle, 18)];
  for (const { e, x: ex, y: ey } of CV.dessin.points) {
    const p = { e, x: dx + ex * echelle, y: dy + ey * echelle, large: cadre.width };
    const la = Math.hypot(p.x - x, p.y - y);
    if (la < d && (!gardees || gardees.has(e))) [proche, d] = [p, la];
  }
  return proche;
}

// Au survol, le titre de la règle.
function cvSurvoler(ev) {
  const svg = ev.target.closest('.cv-dessin');
  const p = svg ? cvPointSous(ev, svg) : null;
  const bulle = document.querySelector('.cv-bulle');
  bulle.hidden = !p;
  if (svg) svg.style.cursor = p ? 'pointer' : '';
  if (!p) return;
  bulle.textContent = cvTitre(p.e);
  bulle.style.left = `${Math.max(120, Math.min(p.large - 120, p.x))}px`;
  bulle.style.top = `${p.y - 10}px`;
}

/* Garder ce qu'on tape : un clic sur un autre point ne le perd pas. → le texte commencé, ou null. Il garde les
   sources de sa règle : retirée entre-temps, elle ne devient pas, une fois réécrite, lisible par tous. */
function cvSaisir(form) {
  const geste = form.getAttribute('data-cv-form');
  if (geste === 'retirer') return null;
  const e = geste === 'modifier' ? cvRegle() : null;
  const cle = e ? e.id : CV.ajout;
  const B = Object.assign({}, CV.brouillons.get(cle), { titre: texteDuChamp(form, 'titre'), texte: texteDuChamp(form, 'texte') },
    e ? { id: e.id, genre: e.genre, domaine: e.perimetre, sources: e.sources } : { genre: texteDuChamp(form, 'genre') });
  if (form.querySelector('[name="domaine"]')) B.domaine = texteDuChamp(form, 'domaine');
  CV.brouillons.set(cle, B);
  return B;
}

function cvSoumettre(form) {
  const B = cvSaisir(form);
  const e = cvRegle();
  if (!B) return cvEnvoyer(cvCorps(e, 'retrait', { texte: texteDuChamp(form, 'texte').trim() || 'Sans raison écrite.' }));
  Object.assign(B, { titre: B.titre.trim(), texte: B.texte.trim() });
  if (!e) return cvEnvoyer(cvCorpsNeuf(B));
  return cvEnvoyer(cvCorps(e, 'remplace', Object.assign({ titre: B.titre, texte: B.texte }, B.domaine === e.perimetre ? {} : { domaine: B.domaine })));
}

// Un seul écouteur par geste, sur la section : ce qu'elle contient se repose sans se rebrancher.
function brancherCerveau(cv) {
  cv.onclick = (ev) => {
    const bouton = ev.target.closest('[data-cv]');
    if (bouton) {
      const [geste, ...reste] = bouton.getAttribute('data-cv').split(':');
      return CV_GESTES[geste](reste.join(':'));
    }
    const svg = ev.target.closest('.cv-dessin');
    const p = svg && cvPointSous(ev, svg);
    return p ? CV_GESTES.voir(p.e.id) : null;
  };
  cv.oninput = (ev) => {
    const form = ev.target.closest('form');
    if (form) cvSaisir(form);
    else if (ev.target.getAttribute('name') === 'cv-q') {
      Object.assign(CV, { id: null, quoi: '', mode: 'lire', dit: '', erreur: '', q: ev.target.value });
      cvMontrer();
    }
  };
  cv.onchange = (ev) => {
    const nom = ev.target.getAttribute('name');
    if (nom === 'cv-domaine') cvAller({ id: null, domaine: ev.target.value });
    // La zone d'une règle neuve : ce qu'on y range et ses domaines changent, le texte reste.
    else if (nom === 'genre') { cvSaisir(ev.target.closest('form')); cvMontrer(); cv.querySelector('[name="genre"]').focus(); }
  };
  cv.onsubmit = (ev) => { ev.preventDefault(); return cvSoumettre(ev.target); };
  cv.onmousemove = cvSurvoler;
  cv.onmouseleave = () => { cv.querySelector('.cv-bulle').hidden = true; };
}

/* ═══ LES RÈGLES D'UN CHIFFRE — dans son panneau ════════════════════════
   Le panneau d'un chiffre (core.js, « LE PANNEAU D'UN CHIFFRE ») montre les règles qui en parlent, la plus proche
   d'abord (`GET /api/kpi/<clé>/regles`, `liens_core`). Une règle s'y lit, s'y corrige et s'y ajoute sans quitter le
   chiffre ; elle dit les autres chiffres qu'elle concerne. Corriger une règle change ce que suit l'IA, pas le calcul
   des cartes : le panneau le dit, et offre d'en demander la mise à jour. Les mots, la signature et l'envoi sont ceux
   du cerveau ; rien ici ne touche à ce qu'on y regarde (`CV`). `_panneauKpi.W` : les règles lues. */
const LIGNES_EN_VUE = 6;

// Une liste du panneau : ses premières lignes, les autres sous « Voir les N autres ».
function htmlListeKpi(lignes, unAutre, autres) {
  const reste = lignes.slice(LIGNES_EN_VUE);
  const liste = (l) => `<ul class="pk-liste">${l.map((x) => `<li>${x}</li>`).join('')}</ul>`;
  return `${liste(lignes.slice(0, LIGNES_EN_VUE))}${reste.length ? `<details class="pk-autres"><summary>${
    reste.length > 1 ? `Voir les ${reste.length} ${autres}` : `Voir ${unAutre}`}</summary>${liste(reste)}</details>` : ''}`;
}

function htmlLigneKpi(attribut, mot, bout, avant = '', classe = '') {
  return `<button type="button" class="pk-ligne${classe}" ${attribut}>${avant}<span>${escHtml(mot)}</span>${bout}${CHEVRON_KPI}</button>`;
}

/* Les chiffres qu'une règle concerne, chacun ouvre son panneau (`data-gokpi`). Un tableau, un graphique le disent ;
   la valeur d'un chiffre seul arrive ensuite (`poserValeursCourtes`). */
function htmlChiffresConcernes(e, suite = '') {
  const lignes = vueTableau(e.chiffres).map(kpiParCle).filter(Boolean).map((k) => htmlLigneKpi(`data-gokpi="${escHtml(k.key)}"`,
    titreOrdre(k.key), k.type === 'scalar' ? `<small data-valeur="${escHtml(k.key)}"></small>` : `<small>${sorteDeKpi(k)}</small>`));
  return lignes.length ? `<section class="cv-bloc"><h3>Les chiffres concernés</h3>${
    htmlListeKpi(lignes, 'l’autre', 'autres')}${suite}</section>` : '';
}

function sorteDeKpi(k) {
  if (k.type === 'table') return 'Tableau';
  return !CARD_RENDERERS[k.type] && ['bar', 'timeseries', 'line', 'pie'].includes(k.type) ? 'Graphique' : '';
}

// Les valeurs, une par une, pour ménager la base ; celles d'une liste repliée quand on la déplie.
async function poserValeursCourtes(racine) {
  if (!racine || !racine.querySelectorAll) return;
  racine.querySelectorAll('.pk-autres').forEach((d) => { d.ontoggle = () => (d.open ? poserValeursCourtes(d) : null); });
  for (const hote of racine.querySelectorAll('[data-valeur]')) {
    const repliee = hote.closest('.pk-autres');
    if (hote.textContent || hote.isConnected === false || (repliee && repliee !== racine && !repliee.open)) continue;
    const valeur = await valeurCourte(hote.getAttribute('data-valeur'));
    if (valeur) hote.textContent = valeur;
  }
}

/* Lue par le panneau (ouvrirKpi). Le chiffre refusé, ou sans règles en base : la partie ne s'affiche pas. */
async function poserReglesKpi(cle) {
  const P = _panneauKpi;
  const r = await jfetchSur(`/api/kpi/${encodeURIComponent(cle)}/regles`, { method: 'GET' });
  if (_panneauKpi !== P) return;
  if (r.status === 401) { location.reload(); return; }
  const D = r.ok ? vueObjet(r.data) : {};
  P.tables = vueTableau(D.tables).map(vueObjet);
  P.W = D.vivante ? lireVivante(D.vivante) : null;
  P.reglesMuettes = r.status === 0 || r.status >= 500 || (!!P.W && !P.W.lisible);
  montrerReglesKpi();
  if (P.tables.length && !$('#bloc-source').hidden) poserSourceKpi();
}

function montrerReglesKpi() {
  const P = _panneauKpi;
  const titre = titreKpi('Les règles de ce chiffre');
  let html = '';
  if (P.reglesMuettes) html = `${titre}<p class="pk-doux">Les règles n’ont pas pu être lues. Réessayez dans un instant.</p>`;
  else if (P.W && P.W.servie) {
    const lignes = P.W.entrees.map((e) => htmlLigneKpi(`data-regle="${e.id}"`, cvTitre(e),
      `<small>${e.conflit ? 'En conflit' : cvZone(e.genre).un}</small>`, '<i class="cv-rond" aria-hidden="true"></i>',
      ` cv-t${cvTeinte(e.genre)}${aRelire(e) ? ' creux' : ''}`));
    const ecrire = (classe) => (P.W.ecrire ? `<button type="button" class="${classe}" data-kpi="ecrire">Écrire une règle</button>` : '');
    html = titre + (lignes.length ? `${htmlListeKpi(lignes, 'l’autre', 'autres')}${ecrire('pk-lien')}`
      : `<div class="pk-vide"><p>Aucune règle ne parle encore de ce chiffre.</p>${ecrire('btn')}</div>`);
  }
  const bloc = poserPartieKpi('bloc-regles', html);
  if (!bloc) return;
  bloc.querySelectorAll('[data-regle]').forEach((b) => { b.onclick = () => ouvrirRegleKpi(vueEntier(b.getAttribute('data-regle'))); });
  const neuve = bloc.querySelector('[data-kpi="ecrire"]');
  if (neuve) neuve.onclick = () => ecrireRegleKpi();
}

/* Une règle, dans le panneau. `fait` : ce qui vient de lui arriver, en HTML ; `maj` : « corrigee » ou « neuve », pour
   offrir la mise à jour des calculs. Une mesure se corrige avec sa requête, deux règles qui se contredisent se
   départagent : pour cela, « Règles et cap ». */
function ouvrirRegleKpi(id, fait = '', maj = '') {
  const P = _panneauKpi;
  const e = P && P.W && P.W.entrees.find((x) => x.id === id);
  if (!e) { revenirAuChiffre(); return; }
  const ici = !(e.mesure && e.mesure.requete) && !e.conflit && P.W.ecrire && e.decide !== null;
  const { vue, bas } = montrerVueKpi(`${fait}
    <div>${htmlSorteRegle(e, P.W)}<h2 class="pk-titre">${escHtml(cvTitre(e))}</h2></div>
    <div class="pk-texte">${htmlTexteRegle(e.texte)}</div>${htmlMesure(e)}
    ${htmlPiedRegle(e)}${e.conflit ? `<p>Une autre règle dit le contraire.${P.W.ecrire && vueActive('doctrine')
    ? ' Choisissez laquelle garder dans « Règles et cap ».' : ''}</p>` : ''}
    ${htmlChiffresConcernes(e, htmlMiseAJour(e, maj))}`, [
    ici ? `<button type="button" class="btn" data-kpi="modifier">${e.decide ? 'Modifier' : 'Proposer une correction'}</button>` : '',
    vueActive('doctrine') ? '<button type="button" class="pk-lien" data-kpi="cerveau">Voir dans Règles et cap</button>' : ''].join(''));
  $('#kpi-retour').onclick = () => revenirAuChiffre($(`#bloc-regles [data-regle="${id}"]`));
  const agir = (quoi, faire) => { const b = (bas || vue).querySelector(`[data-kpi="${quoi}"]`); if (b) b.onclick = faire; };
  agir('modifier', () => modifierRegleKpi(e));
  agir('cerveau', () => voirDansLeCerveau(e.id));
  brancherMiseAJour(vue, e, maj);
  brancherDemandePartie(vue);
  poserValeursCourtes(vue);
}

// « Règles et cap », sur cette règle : la page ouverte la montre, sinon elle s'ouvre dessus.
function voirDansLeCerveau(id) {
  fermerFenetreKpi(false);
  if (currentTab === 'doctrine' && CV.W && CV.W.entrees.some((x) => x.id === id) && document.querySelector('.cv')) {
    CV_GESTES.voir(id);
    return;
  }
  _regleAttendue = id;
  allerVers('doctrine');
}

/* Corriger une règle ne change aucun calcul : la page le dit, et la demande part en un clic, avec le nom de la règle
   et ceux des chiffres. */
function htmlMiseAJour(e, maj) {
  if (!maj || !demandesServies()) return '';
  const plusieurs = vueTableau(e.chiffres).length > 1;
  const [leur, demandez] = plusieurs ? ['Leur calcul', 'demandez leur mise à jour'] : ['Son calcul', 'demandez sa mise à jour'];
  return `<div class="pk-maj"><p>${leur} n’a pas changé. ${maj === 'neuve' ? `S’il ne suit pas cette règle, ${demandez}.`
    : `Si la règle a changé de sens, ${demandez}.`}</p>
      <button type="button" class="btn solid" data-kpi="maj">Demander la mise à jour</button>
      <p class="form-msg" role="status" aria-live="polite"></p></div>`;
}

function brancherMiseAJour(vue, e, maj) {
  const b = vue.querySelector('[data-kpi="maj"]');
  if (!b) return;
  const P = _panneauKpi;
  const noms = vueTableau(e.chiffres).filter(kpiParCle).map((c) => `« ${titreOrdre(c)} »`);
  b.onclick = async () => {
    b.disabled = true;
    const d = await deposerDemande({ sujet: P.cle }, `${maj === 'neuve' ? 'Nouvelle règle' : 'Règle corrigée'} : « ${cvTitre(e)} ». `
      + `Vérifiez que le calcul la suit, et mettez-le à jour si besoin : ${noms.join(', ')}.`);
    b.disabled = false;
    if (d === null) return;
    const boite = b.closest('.pk-maj');
    if (typeof d === 'string') { direMessage(boite.querySelector('.form-msg'), d); rendreLeFocus(b); return; }
    if (!boite.parentNode) return;
    boite.outerHTML = htmlDemandePartie(d);
    brancherDemandePartie(vue);
    rendreLeFocus(vue.querySelector('[data-demande]'));
  };
}

/* Un formulaire de règle dans le panneau. `garde` : la clé de son texte commencé (`_textesKpi`), qui survit à la
   fermeture. `envoyer(B)` : ce qu'il fait des champs ; il rend la phrase du refus, ou ''. */
function formRegleKpi(garde, B, { avant, titre, rangs, max, aide, bouton, annuler, envoyer }) {
  const { vue, bas } = montrerVueKpi(`<form id="kpi-form" class="pk-form" autocomplete="off">
      <h2>${titre}</h2>
      <label>Titre<input type="text" name="titre" maxlength="190" required placeholder="L’essentiel en une phrase" value="${
  escHtml(B.titre)}">${auPlusVue(90, avant && avant.titre)}</label>
      <label>La règle<textarea name="texte" rows="${rangs}" maxlength="${max}" required
        placeholder="Comme vous l’expliqueriez à un collègue">${
  escHtml(B.texte)}</textarea>${auPlusVue(800, avant && avant.texte)}</label>
      <p class="pk-doux">${aide}</p>
      <p class="form-msg" role="status" aria-live="polite"></p></form>`,
  `<button type="submit" form="kpi-form" class="btn solid">${bouton}</button>
      <button type="button" class="btn" data-kpi="annuler">Annuler</button>`);
  const form = vue.querySelector('form');
  const part = bas.querySelector('[type="submit"]');
  form.oninput = () => _textesKpi.set(garde, { titre: texteDuChamp(form, 'titre'), texte: texteDuChamp(form, 'texte') });
  bas.querySelector('[data-kpi="annuler"]').onclick = () => { _textesKpi.delete(garde); annuler(); };
  form.onsubmit = async (ev) => {
    if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
    if (part.disabled) return;
    const lus = { titre: texteDuChamp(form, 'titre').trim(), texte: texteDuChamp(form, 'texte').trim() };
    const msg = form.querySelector('.form-msg');
    if (!lus.titre || !lus.texte) { direMessage(msg, 'Écrivez un titre et la règle.'); return; }
    _textesKpi.set(garde, lus);
    part.disabled = true;
    direMessage(msg, '');
    const refus = await envoyer(lus);
    part.disabled = false;
    if (refus && form.parentNode) { direMessage(msg, refus); rendreLeFocus(part); }
  };
}

function modifierRegleKpi(e) {
  const P = _panneauKpi;
  const garde = `regle:${e.id}`;
  formRegleKpi(garde, _textesKpi.get(garde) || { titre: cvTitre(e), texte: e.texte }, {
    avant: e, titre: e.decide ? 'Modifier la règle' : 'Proposer une correction', rangs: 11, max: 8000,
    bouton: e.decide ? 'Enregistrer' : 'Proposer',
    aide: e.decide ? 'Votre IA suivra ce texte dès que vous l’enregistrez. Le calcul des chiffres, lui, ne change pas.'
      : `Un responsable lira votre version, puis ${cvContredit(e) ? 'gardera la bonne' : 'décidera'}. D’ici là, la règle ne change pas.`,
    annuler: () => ouvrirRegleKpi(e.id),
    envoyer: async (B) => {
      const corps = cvCorps(e, 'remplace', B);
      const r = await envoyerVersion(corps);
      if (_panneauKpi !== P) { if (r.ok) _textesKpi.delete(garde); return ''; }
      if (r.ok) { await regleEnregistree(P, garde, r, e, corps, 'corrigee'); return ''; }
      if (!/^(remplace|relation) :/.test(vueTexte(r.message))) return `${majuscule(vueTexte(r.message)).replace(/\.$/, '')}.`;
      // Quelqu'un l'a changée entre-temps : le texte commencé suit sa nouvelle version, qui se lit d'abord.
      await poserReglesKpi(P.cle);
      if (_panneauKpi !== P) return '';
      const la = P.W && P.W.entrees.find((x) => x.ancre === e.ancre);
      if (!la) return 'Cette règle vient d’être retirée.';
      _textesKpi.delete(garde);
      _textesKpi.set(`regle:${la.id}`, B);
      ouvrirRegleKpi(la.id, '<p class="vue-alerte">Cette règle vient de changer. Votre texte est gardé : relisez-la, puis cliquez '
        + `sur « ${la.decide ? 'Modifier' : 'Proposer une correction'} ».</p>`);
      return '';
    } });
}

/* Une règle écrite depuis un chiffre le nomme en dernière ligne : c'est ce qui la fait paraître sous lui
   (`liens_core`), quel que soit le reste du texte. */
function ecrireRegleKpi() {
  const P = _panneauKpi;
  const garde = `neuve:${P.cle}`;
  const nom = titreOrdre(P.cle);
  const ligne = `Chiffre concerné : ${/\p{L}/u.test(nom) ? nom : `\`${P.cle}\``}.`;
  formRegleKpi(garde, _textesKpi.get(garde) || { titre: '', texte: '' }, { titre: 'Nouvelle règle', rangs: 7, max: 7800,
    bouton: 'Ajouter', aide: `Une fois en vigueur, elle s’affichera sous « ${escHtml(nom)} », et tout le monde la lira.`,
    annuler: () => revenirAuChiffre($('#bloc-regles [data-kpi="ecrire"]')),
    envoyer: async (B) => {
      const corps = cvCorpsNeuf({ genre: 'regle', titre: B.titre, domaine: '',
        texte: B.texte.includes(ligne) ? B.texte : `${B.texte}\n\n${ligne}` }, P.W);
      const r = await envoyerVersion(corps);
      if (_panneauKpi !== P) { if (r.ok) _textesKpi.delete(garde); return ''; }
      if (r.ok) { await regleEnregistree(P, garde, r, null, corps, 'neuve'); return ''; }
      return r.conflit ? 'Une règle porte déjà ce titre. Changez-le.' : `${majuscule(vueTexte(r.message)).replace(/\.$/, '')}.`;
    } });
}

/* La règle est partie. En vigueur, elle se relit telle que le serveur la rend ; proposée, elle attend une décision, et
   l'ancienne reste. Son texte peut ne plus nommer ce chiffre : elle se montre quand même, une dernière fois. */
async function regleEnregistree(P, garde, r, avant, corps, maj) {
  _textesKpi.delete(garde);
  if (r.etat !== 'validee') {
    const fait = `<div class="pk-fait" role="status">${iconeVue('coche')}<div>Proposée : ${escHtml(quiDecideVue(r))} décidera.${
      r.demande !== null && demandesServies() ? ` <button type="button" class="pk-lien" data-demande="${r.demande}">Voir ma demande</button>` : ''}</div></div>`;
    if (avant) ouvrirRegleKpi(avant.id, fait);
    else { montrerVueKpi(fait, ''); brancherDemandePartie($('#kpi-vue')); }
    return;
  }
  await poserReglesKpi(P.cle);
  if (_panneauKpi !== P) return;
  if (P.W && !P.W.entrees.some((x) => x.id === r.version)) {
    P.W.entrees.push(lireEntree(Object.assign({}, avant, corps, { id: r.version, porte: 'web', decide: true, conflit: false,
      auteur: vueObjet(META.compte).email, cree_le: new Date().toISOString() })));
  }
  ouvrirRegleKpi(r.version, `<div class="pk-fait" role="status">${iconeVue('coche')}<div>Règle enregistrée. Votre IA la suit déjà.</div></div>`, maj);
  // Le cerveau, s'il est à l'écran, montre la règle telle qu'elle est maintenant.
  if (document.querySelector('.cv')) rafraichirDoctrine();
}

/* ═══ VOS RÈGLES — celles que vous gardez pour vous ═════════════════════
   Une règle que son auteur garde pour lui ne sert qu'à son IA. Elle se lit
   ici (`GET /api/doctrine/demandes`) : il la propose à tous, la modifie ou
   la retire. Proposée, elle est une demande : elle se suit et se décide dans
   « Demandes » (core.js), qui la lit avec les fonctions de ce bloc. Les
   fenêtres vivent dans core.js aussi (ouvrirGesteDemande, ouvrirEcriture) :
   elles ne s'appellent qu'au clic. */

// Les périmètres qu'une règle peut nommer : les groupes ouverts de l'entreprise.
function lirePerimetres(p) {
  const lus = [];
  for (const x of vueTableau(p)) {
    const G = vueObjet(x);
    const cle = motVue(G.cle);
    if (!cle || lus.some((l) => l.cle === cle)) continue;
    lus.push({ cle, libelle: motVue(G.libelle) || cle, transversal: G.transversal === true,
      responsable: G.responsable === true });
  }
  return lus;
}

// Une règle demandée : ses champs, ceux d'une entrée, son état, et ce que sa décision en dit.
function lireDemande(d) {
  const D = vueObjet(d);
  return Object.assign(lireEntree(D), {
    etat: motVue(D.etat),
    groupe: motVue(D.groupe),
    motif: typeof D.motif === 'string' ? D.motif.trim() : '',
    interrompue: D.interrompue === true,
    // Ce qu'elle vise, ou ce à quoi un complément écrit sans numéro s'ajoute — servi à qui en
    // décide seulement : il les lit.
    cibles: vueTableau(D.cibles).map(vueObjet)
      .map((c) => ({ id: vueEntier(c.id), titre: motVue(c.titre), perimetre: motVue(c.perimetre) }))
      .filter((c) => c.id !== null),
    // Les règles en vigueur qui disent la même chose ailleurs — servies à qui en décide.
    doublons: lireDoublons(D.doublons),
    // Les AUTRES règles en vigueur sur son sujet, et sa dernière relecture — à qui en décide.
    autres: lireAutres(D.autres),
    relecture: lireRelecture(D.relecture),
  });
}

/* Les AUTRES règles en vigueur sur le sujet d'une demande, qu'elle ne vise
   ni ne complète : acceptée, elle s'appliquerait à côté d'elles. Servies à
   qui en décide, parmi ce que SON profil lit ; `null` : elles n'ont pas pu
   se lire — « non lues », jamais « aucune ». `autresVue` les dit. Texte
   brut : l'appelant l'échappe. */
function lireAutres(v) {
  if (v === null) return null;
  return vueTableau(v).map(vueObjet).map((x) => ({ id: vueEntier(x.id), titre: motVue(x.titre) }))
    .filter((x) => x.id !== null);
}

function autresVue(autres) {
  return autres.map((x) => `n° ${x.id}${x.titre ? ` « ${x.titre} »` : ''}`).join(' ; ');
}

/* La relecture d'une demande qui se montre à qui en décide : l'avis d'un
   agent — « rien à redire » ou « à revoir » —, rangé sous le compte d'une personne
   qui en décide. La SIENNE (`sienne`) porte ses motifs, et `a_jour` : faux
   quand le sujet a changé depuis ; celle d'un autre compte, ni l'un ni
   l'autre — ses motifs citent ce que lit SON profil. null sans relecture,
   ou si elle est difforme. */
const AVIS_RELECTURE_VUE = { passe: 'rien à redire', a_revoir: 'à revoir' };

function lireRelecture(v) {
  const R = vueObjet(v);
  if (!Object.prototype.hasOwnProperty.call(AVIS_RELECTURE_VUE, R.avis)) return null;
  const sienne = R.sienne === true;
  return { avis: R.avis, sienne, motifs: sienne && typeof R.motifs === 'string' ? R.motifs.trim() : '',
    a_jour: sienne && typeof R.a_jour === 'boolean' ? R.a_jour : null, par: motVue(R.par), le: motVue(R.le) };
}

/* L'avis de l'IA, pour qui décide : ses motifs quand ils sont les siens — le
   texte d'un agent, rendu tel quel, jamais du HTML ni du Markdown —, de quel
   compte il vient, et ce qui manque : un sujet qui a changé depuis, ou des
   motifs qui ne se lisent pas d'ici. */
function htmlRelecture(r) {
  const de = r.sienne ? 'votre IA' : `l’IA ${r.par ? `de ${escHtml(r.par)}` : 'd’un compte qui en décide'}`;
  let suite = '';
  if (!r.sienne) suite = ' Seul ce compte peut lire ses motifs.';
  else if (r.a_jour === false) suite = ' Le sujet a changé depuis : faites-la relire.';
  return `<div class="dv-reponse"><b>L’avis de ${de}${r.le ? `, le ${escHtml(dateVue(r.le))}` : ''} : ${
    AVIS_RELECTURE_VUE[r.avis]}</b>${r.motifs ? `<p>${escHtml(r.motifs)}</p>` : ''}<p class="vue-doux">La décision
    reste la vôtre.${suite}</p></div>`;
}

/* Les doublons d'une règle : les règles en vigueur d'une AUTRE ancre qui
   portent le même texte ou le même titre, parmi ce que le lecteur lit — un
   constat du serveur, jamais un refus. `doublonsVue` les dit : « même titre
   que n° 12 « Le CA net » (regle/ca) ». Texte brut : l'appelant l'échappe. */
function lireDoublons(v) {
  return vueTableau(v).map(vueObjet)
    .map((x) => ({ id: vueEntier(x.id), ancre: motVue(x.ancre), titre: motVue(x.titre),
      meme: x.meme === 'texte' ? 'texte' : 'titre' }))
    .filter((x) => x.id !== null);
}

function doublonsVue(ds) {
  return ds.map((x) => `même ${x.meme} que n° ${x.id}${x.titre ? ` « ${x.titre} »` : ''}${
    x.ancre ? ` (${x.ancre})` : ''}`).join(' ; ');
}

/* « n° 12 « Le CA net » (domaine finance) » : ce qu'une demande vise, dit
   à qui en décide — le titre et le domaine de la règle qu'elle remplace,
   retire, complète ou contredit. Un complément écrit sans numéro ne vise
   rien : ce sont alors les règles auxquelles il s'ajoute. Texte brut :
   l'appelant l'échappe. */
function ciblesVue(d) {
  return d.cibles.map((c) => `n° ${c.id}${c.titre ? ` « ${c.titre} »` : ''} (${c.perimetre
    ? `domaine ${c.perimetre}` : 'sans domaine'})`).join(' ; ');
}

/* Le périmètre qu'une règle NOMME sans que sa demande y soit rangée : son
   sujet porte des règles sans périmètre, ou de plusieurs, et elle est allée
   à qui décide du reste — '' sinon. L'accepter donne ce domaine à la règle :
   qui décide le lit avant de répondre. */
function perimetreNomme(d) {
  const D = vueObjet(d);
  const domaine = motVue(D.domaine);
  return domaine && domaine !== motVue(D.groupe) ? domaine : '';
}

/* La charge de `GET /api/doctrine/demandes`, lue avec ses défauts : une
   charge absente ou difforme ne montre rien — jamais une panne. */
function lireDemandes(v) {
  const W = vueObjet(v);
  return {
    personnelles: vueTableau(W.personnelles).map(lireDemande).filter((d) => d.id !== null),
    proposees: Math.max(0, vueEntier(W.proposees) || 0),
  };
}

// Une règle gardée pour soi : son texte se déplie, puis ce qu'on peut en faire.
function htmlRegleGardee(d) {
  const titre = d.titre || 'Sans titre';
  const gestes = [['proposer', 'Proposer à tous', ''], ['reprendre', 'Modifier', ' second'], ['retirer', 'Retirer', ' second']];
  return `<li class="dv-entree">
      <div class="dv-entree-tete">${natureVue(d.nature)}<b class="dv-entree-titre">${escHtml(titre)}</b></div>
      ${d.texte.trim() ? `<details class="dv-mesure"><summary>Le texte</summary>${htmlTexteRegle(d.texte)}</details>`
    : ''}${htmlMesure(d)}
      <p class="dv-entree-pied"><span>demande n° ${d.id}</span>${d.groupe ? `<span>domaine ${escHtml(d.groupe)}</span>` : ''}${
  d.ancre ? `<span><code>${escHtml(d.ancre)}</code></span>` : ''}</p>
      <div class="dv-form-pied dv-gestes">${gestes.map(([g, mot, classe]) => `<button type="button" class="vue-btn${classe} petit"
        data-geste="${g}:${d.id}" aria-label="${escHtml(`${mot} : ${titre}`)}">${mot}</button>`).join('')}</div>
    </li>`;
}

/* La section, sous le cerveau. Rien gardé, rien
   proposé, ou un serveur d'avant le circuit : rien de posé. `erreur` : la
   route n'a pas répondu — une ligne honnête, pas « aucune ». */
function htmlVosRegles(C, W, erreur) {
  if (!W.servie || !W.circuit || !W.ecrire || !(erreur || C.personnelles.length || C.proposees)) return '';
  const section = (corps) => `<section class="dv-section" id="dv-circuit">
      <header class="dv-tete"><h2>Vos règles</h2></header><div class="dv-corps">${corps}</div></section>`;
  if (erreur) {
    return section(`<p class="vue-alerte">Vos règles n’ont pas pu être lues : ${escHtml(erreur)}. Il y en a peut-être.</p>`);
  }
  const n = C.proposees;
  return section(`${C.personnelles.length ? `
      <p class="vue-doux">Vous les gardez pour vous : seule votre IA s’en sert.</p>
      <ul class="dv-entrees">${C.personnelles.map(htmlRegleGardee).join('')}</ul>` : ''}${n ? `
      <p class="vue-doux">Vous avez proposé ${plurielVue(n, 'règle', 'règles')} à tous : ${n > 1 ? 'suivez-les' : 'suivez-la'} dans
        <button type="button" class="dv-lien" data-vers-demandes>Demandes</button>.</p>` : ''}`);
}

/* La page. `donnees.enPlace` : elle se relit sous les yeux du lecteur, le cerveau garde ce qu'il montrait. */
function htmlDoctrine(V, donnees) {
  const D = vueObjet(donnees);
  const R = lireDoctrine(D.doctrine);
  const W = R.vivante;
  const qui = deMarqueVue(V.marque);
  const entete = `<header class="vue-entete">
      <div><h1 class="vue-titre">Règles et cap</h1>
        <p class="vue-chapo">Tout ce que votre IA sait ${qui ? escHtml(qui) : 'de l’entreprise'}${W.servie && W.lisible && !D.erreur
    ? `, une règle par point. Cliquez sur un point pour ${W.ecrire ? 'la lire ou la corriger' : 'la lire'}` : ''}.</p></div>
      ${V.demo === true ? `<div class="vue-avis">${badgeVue('exemple')}<span>En démonstration, ce qui est écrit ici
        vient de vos échanges avec votre IA et reste à confirmer. La méthode, elle, est déjà en place. La page se remplit pendant
        l’installation, puis au fil du travail.</span></div>` : ''}
    </header>`;
  // Rien n'a été lu : la page ne dit pas « aucune décision », elle n'en sait rien.
  if (D.erreur) {
    return `<div class="vue vue-doctrine">${entete}
      <p class="vue-alerte">Les règles de l’entreprise n’ont pas pu être lues : ${escHtml(D.erreur)}.</p></div>`;
  }
  // Le vocabulaire et les pièges du fichier ne sont pas des sections du cadre : le cerveau ne les propose pas à écrire.
  cvReprendre(W, R.sections.filter((s) => s.etat === 'a_remplir' && !['vocabulaire', 'pieges'].includes(s.role))
    .map((s) => motVue(s.titre)).filter(Boolean), D.enPlace === true);
  /* Une partie : une ligne qui s'ouvre — son nom, puis ce qu'il en reste à faire. Sous le cerveau, elles sont
     repliées ; sans lui, elles sont toute la page, et se lisent d'emblée. */
  const partie = (id, titre, etats, corps) => `<details class="dv-section" id="${id}"${W.servie ? '' : ' open'}>
      <summary class="dv-tete"><h2>${titre}</h2>${etats ? `<span class="dv-etats">${etats}</span>` : ''}</summary>
      <div class="dv-corps">${corps}</div>
    </details>`;
  const sections = R.sections.map((s, i) => {
    const corps = corpsDeSection(s);
    const etat = etatDeSection(s.etat);
    return partie(ancreSection(s, i), escHtml(s.titre || 'Sans titre'),
      `${etat === 'renseigne' ? '' : badgeVue(etat)}${vueTableau(s.natures).map(natureVue).join('')}`,
      corps.trim() ? `<div class="md">${rendreSectionMd(corps)}</div>` : '<p class="vue-vide">Rien d’écrit pour l’instant.</p>');
  }).join('');
  // Le cerveau dit lui-même qu'il est vide ; sans lui, le fichier est la seule place.
  const vide = R.sectionsEnBase || W.servie ? '' : '<p class="vue-vide">Les règles de l’entreprise ne sont pas encore écrites.</p>';

  // Les décisions que le fichier porte encore. Sans base, il est leur seule place : la page dit comment elles s'écrivent.
  const decisions = R.journal.length || !W.servie ? partie('dv-decisions',
    W.servie ? 'Les décisions du journal' : 'Les décisions · tout l’historique', '', R.journal.length ? `<div class="md-table"><table class="dv-journal"><thead><tr><th>Date</th>
      <th>Avant → après</th><th>Raison</th><th>Décidé par</th><th>Effet sur les KPI validés</th></tr></thead>
      <tbody>${R.journal.map((l) => `<tr><td class="n">${escHtml(dateVue(l.date))}</td><td>${mdEnLigne(l.decision)}</td>
        <td>${mdEnLigne(l.raison)}</td><td>${mdEnLigne(l.autorite)}</td><td>${mdEnLigne(l.effet)}</td></tr>`).join('')}
      </tbody></table></div>
      <p class="vue-doux">Chaque décision a sa date d’effet : avant cette date, c’est l’ancienne règle qui compte.</p>`
    : `<p class="vue-vide">Aucune décision pour l’instant. Toute décision qui change un chiffre, une définition
      ou une convention s’écrit ici, avec sa date et le rôle de la personne qui a décidé, jamais son nom.</p>`) : '';

  const methode = `<details class="dv-section" id="dv-methode">
    <summary class="dv-tete"><h2>La méthode, commune à toutes les entreprises</h2></summary><div class="dv-corps">
    <p class="vue-doux">Les règles que votre IA suit à chaque réponse. Elles se mettent à jour avec le cockpit.</p>
    ${R.lois.length ? `<ul class="vue-coches">${R.lois.map((l) =>
    `<li>${iconeVue('coche')}<span>${mdEnLigne(l)}</span></li>`).join('')}</ul>`
    : '<p class="vue-vide">Les règles de la méthode n’ont pas été trouvées.</p>'}
    ${R.familles.length ? `<div class="dv-familles"><span class="vue-sous-titre">${plurielVue(R.familles.length,
    'famille de pièges déjà connue', 'familles de pièges déjà connues')}</span>
      <div class="vue-puces">${R.familles.map((f) => puceVue('neutre', f.titre || f.cle)).join('')}</div></div>` : ''}
  </div></details>`;

  return `<div class="vue vue-doctrine">${entete}${htmlCerveau()}
    <div class="dv-principal">${htmlVosRegles(lireDemandes(D.demandes), W, D.erreurDemandes)}${sections || vide}${decisions}${methode}</div>
  </div>`;
}

/* Re-poser « Règles et cap » après une écriture faite dans une fenêtre,
   SANS showTab : il ferme #info-overlay, et la confirmation — l'avertissement
   d'une version lisible par tous compris — disparaîtrait avant d'être lue.
   La page se relit en place, sans « chargement… » : le lecteur garde sa
   position. Sur une autre page, rien. */
function rafraichirDoctrine() {
  if (typeof currentTab === 'undefined' || currentTab !== 'doctrine') return null;
  const board = document.querySelector('#board');
  if (!board) return null;
  return Promise.resolve(rendreDoctrine(board, { enPlace: true })).catch((e) => {
    if (typeof vueEnPanne === 'function') vueEnPanne(board, 'doctrine', e);
  });
}

/* ═══ LES TABLEAUX ET « MON ESPACE » ════════════════════════════════════
   Mon espace (`#espace`) : les cartes qu'un compte épingle, sous un
   en-tête ; un tableau (`#tdb-<id>`) : des cartes réunies sous un titre,
   personnel, partagé ou officiel. L'en-tête se pose ici, depuis
   `/api/tableaux` ; les cartes, par le mécanisme des onglets (core.js :
   poserPlateau). Tout ce qui vient de la base — titre, propriétaire,
   domaine — s'échappe ; ce que le profil ne voit pas se COMPTE (« N cartes
   réservées à d'autres profils »), il ne se nomme jamais : le serveur ne sert que
   les clés que le lecteur voit. Les gestes (épingler, partager, renommer,
   rendre officiel, retirer les cartes hors du profil, supprimer) vivent
   dans core.js. */
const CLE_CARTE_VUE = /^[a-z0-9_]{1,64}$/;   // tableaux_core.CLE_RX : un segment d'URL, un identifiant
const PORTEES_VUE = ['personnel', 'partage', 'officiel'];
// Pourquoi un officiel n'engage pas (tableaux_core.MOTIFS_SUSPENDU) : des motifs fixes, jamais un nom.
const MOTIFS_SUSPENDU_VUE = ['mandat', 'rejeu', 'calibration'];

// Un nombre servi (un entier positif ou nul), ou null : un champ absent n'est pas un zéro.
function nombreVue(v) {
  const n = vueEntier(v);
  return n !== null && n >= 0 ? n : null;
}

// Les clés d'une liste servie : sûres, sans doublon, dans l'ordre.
function lireCartesVue(v) {
  const out = [];
  for (const c of vueTableau(v)) if (typeof c === 'string' && CLE_CARTE_VUE.test(c) && !out.includes(c)) out.push(c);
  return out;
}

// La version d'un tableau (le témoin qu'un PUT renvoie), ou null.
function versionVue(v) {
  const n = vueEntier(v);
  return n !== null && n > 0 ? n : null;
}

function lireTableau(t) {
  const T = vueObjet(t);
  const id = vueEntier(T.id);
  const portee = motVue(T.portee);
  return {
    id: id !== null && id > 0 ? id : null,
    titre: motVue(T.titre),
    portee: PORTEES_VUE.includes(portee) ? portee : 'personnel',
    domaine: motVue(T.domaine),
    proprietaire: motVue(T.proprietaire),
    // Seul `true` ouvre un geste : un champ absent n'en ouvre aucun.
    modifiable: T.modifiable === true,
    supprimable: T.supprimable === true,
    cartes: lireCartesVue(T.cartes),
    masquees: Math.max(0, vueEntier(T.masquees) || 0),
    // Des cartes qui ne se jugent pas (la mesure des droits en panne) : ni comptées, ni retirables.
    mesureIndisponible: T.mesure === 'indisponible',
    officialiseLe: motVue(T.officialise_le),
    modifieLe: motVue(T.modifie_le),
    version: versionVue(T.version),
    // Un officiel n'engage que si le serveur le dit (`engage: true`) — vérifié à sa lecture.
    engage: T.engage === true,
    suspendu: vueTableau(T.suspendu).filter((m) => MOTIFS_SUSPENDU_VUE.includes(m)),
    // Les nombres d'une suspension : servis seulement à qui voit toutes ses cartes — sinon null.
    nonConfirmees: nombreVue(T.non_confirmees),
    enDerive: nombreVue(T.en_derive),
    verifieLe: motVue(T.verifie_le),
    // La dernière vérification datée dans le futur (une horloge fausse) : elle ne confirme rien.
    rejeuFutur: T.rejeu_futur === true,
    // Aucune vérification depuis la mise à jour du core : le même drapeau pour tout lecteur.
    aucunRejeu: T.aucun_rejeu === true,
  };
}

/* `GET /api/tableaux`, lu avec ses défauts : `espace` null tant que rien
   n'est épinglé ; `mandats`, les domaines du lecteur ; `entreprise`, il est
   responsable de la BI ; `calibrees`, ses cartes visibles et validées ;
   `mesureIndisponible` quand des tableaux d'autres ont été retenus faute de
   verdict (`mesure: "indisponible"` au niveau de la liste — un booléen,
   jamais un nombre). */
function lireTableaux(d) {
  const D = vueObjet(d);
  const E = D.espace && typeof D.espace === 'object' && !Array.isArray(D.espace) ? D.espace : null;
  const mandats = [];
  for (const m of vueTableau(D.mandats)) {
    const dom = motVue(m && typeof m === 'object' ? m.domaine : m);
    if (dom && !mandats.includes(dom)) mandats.push(dom);
  }
  const tableaux = [];
  for (const brut of vueTableau(D.tableaux)) {
    const t = lireTableau(brut);
    if (t.id !== null && !tableaux.some((x) => x.id === t.id)) tableaux.push(t);
  }
  return {
    tableaux,
    espace: E ? { id: vueEntier(E.id), cartes: lireCartesVue(E.cartes),
      masquees: Math.max(0, vueEntier(E.masquees) || 0), version: versionVue(E.version),
      mesureIndisponible: E.mesure === 'indisponible' } : null,
    mandats,
    entreprise: D.entreprise === true,
    calibrees: lireCartesVue(D.calibrees),
    mesureIndisponible: D.mesure === 'indisponible',
  };
}

// Un officiel suspendu : il reste officiel, il n'engage pas — son badge le dit.
function badgePortee(portee, suspendu) {
  const p = PORTEES_VUE.includes(portee) ? portee : 'personnel';
  if (p === 'officiel' && suspendu) {
    return '<span class="badge-etat badge-portee badge-portee-suspendu">Officiel · suspendu</span>';
  }
  return `<span class="badge-etat badge-portee badge-portee-${p}">${escHtml(LIBELLES_PORTEES[p])}</span>`;
}

/* Les cartes que leur vérification ne confirme pas, en clair : celles qui ne
   TOMBENT PLUS JUSTE, celles qui ne sont plus validées — des NOMBRES, jamais
   un nom, et seulement à qui voit toutes les cartes (le serveur ne les sert
   qu'à lui ; la page ne les dit pas davantage à qui en voit moins : par
   soustraction, il déduirait l'état d'une carte qu'il ne voit pas). */
function cartesNonConfirmees(t) {
  const n = t.nonConfirmees;
  const d = t.enDerive;
  const voitTout = !t.masquees && !t.mesureIndisponible;
  const out = [];
  if (voitTout && n !== null && d !== null && d <= n) {
    if (d) out.push(d === 1 ? '1 carte ne tombe plus juste' : `${d} cartes ne tombent plus juste`);
    if (n - d) out.push(n - d === 1 ? '1 carte n’est plus validée' : `${n - d} cartes ne sont plus validées`);
  }
  return out.length ? out : ['au moins une de ses cartes n’est pas confirmée'];
}

/* Aucune vérification depuis la mise à jour du core (`aucun_rejeu`) : ni une
   date, ni des cartes « qui ne sont plus validées », et rien à
   signaler : la prochaine y pourvoit. */
const AUCUN_REJEU = 'ses cartes n’ont pas encore été vérifiées depuis la dernière mise à jour';

// Une vérification qui se dit par sa date : trop vieille, ou datée dans le futur.
function rejeuDate(t, motifs) {
  return motifs.includes('rejeu') && !!t.verifieLe;
}

// Aucune vérification depuis la mise à jour : ce que la phrase dit à la place des cartes non confirmées.
function sansAucunRejeu(t, motifs) {
  return t.aucunRejeu && !rejeuDate(t, motifs) && (motifs.includes('rejeu') || motifs.includes('calibration'));
}

/* Pourquoi un officiel est suspendu, en clair — des motifs fixes, jamais un
   nom de carte : son propriétaire n'a plus le droit de l'engager ; une
   vérification trop vieille, ou datée dans le futur (sa date le dit) ; aucune
   depuis la mise à jour ; des cartes qui ne sont plus confirmées. */
function raisonsSuspendu(t) {
  const out = [];
  const motifs = t.suspendu.length ? t.suspendu : ['calibration'];
  if (motifs.includes('mandat')) {
    out.push(t.domaine ? `son propriétaire n’a plus le mandat du domaine ${t.domaine}`
      : 'son propriétaire n’est plus responsable de la BI');
  }
  if (rejeuDate(t, motifs)) {
    const le = dateVue(t.verifieLe);
    out.push(t.rejeuFutur ? `la dernière vérification de ses cartes est datée du ${le}, dans le futur : elle ne confirme rien`
      : `la dernière vérification de ses cartes date du ${le} : elle ne confirme plus rien`);
  } else if (sansAucunRejeu(t, motifs)) {
    out.push(AUCUN_REJEU);
  } else if (motifs.includes('rejeu') || motifs.includes('calibration')) {
    out.push(...cartesNonConfirmees(t));
  }
  return out.join(' ; ');
}

/* Ce que la portée veut dire pour le lecteur — du TEXTE. Un officiel ne
   promet que ce que sa lecture a vérifié : il engage — et ses autres mois ne
   sont pas vérifiés —, ou il est suspendu, et la phrase dit pourquoi et quoi
   faire. Quand son propriétaire n'a plus le droit de l'engager, un lecteur
   qui a ce droit (`T`) compose un autre tableau avec ses cartes ; les autres
   savent qui prévenir. */
function phrasePortee(t, T) {
  if (t.portee === 'officiel') {
    if (!t.engage) {
      const motifs = t.suspendu.length ? t.suspendu : ['calibration'];
      const rejeu = (motifs.includes('rejeu') || motifs.includes('calibration')) && !sansAucunRejeu(t, motifs);
      const mandat = motifs.includes('mandat');
      let faire = 'prévenez le responsable de la BI';
      if (mandat && (t.domaine ? T.mandats.includes(t.domaine) : T.entreprise)) {
        faire = 'demandez à votre IA d’en composer un autre avec ses cartes, puis rendez-le officiel';
      } else if (mandat && t.domaine) faire = 'prévenez un responsable de ce domaine ; s’il n’y en a pas, un superadmin en nomme un (Administration › Groupes)';
      else if (T.entreprise) faire = 'demandez à votre IA quelle carte, et pourquoi';
      const aFaire = rejeu || mandat ? ` À faire : ${faire}.` : '';
      return `Officiel, mais suspendu : il n’engage plus. Pourquoi : ${raisonsSuspendu(t)}.${aFaire} Tout le monde `
        + 'peut l’ouvrir, chacun selon ses droits.';
    }
    return `Officiel : il engage ${t.domaine ? `le domaine « ${t.domaine} »` : 'toute l’entreprise'}. Chacune de ses `
      + 'cartes est validée sur une période passée : les autres mois sont calculés, pas vérifiés. Tout le monde '
      + 'peut l’ouvrir, chacun selon ses droits.';
  }
  if (t.portee === 'partage') return 'Partagé : tout le monde peut l’ouvrir, et chacun n’y voit que les cartes '
    + 'auxquelles il a accès.';
  return 'Personnel : vous seul le voyez.';
}

// « Retirer les N cartes que vous ne voyez pas » — le libellé du geste, accordé.
function libelleRetraitMasquees(n) {
  return n === 1 ? 'Retirer la carte que vous ne voyez pas' : `Retirer les ${n} cartes que vous ne voyez pas`;
}

/* Les gestes que l'en-tête offre — ceux que le serveur dit permis :
   modifier (renommer, partager ou rendre personnel, rendre officiel quand il
   est responsable de la BI ou tient un mandat, retirer les cartes hors du
   profil quand il y en a — jamais pendant que la mesure des droits est
   indisponible : ce qu'on ne sait pas juger ne part pas) et supprimer. Un
   officiel ne change plus de portée. */
function gestesTableau(t, T) {
  const out = [];
  if (t.modifiable) {
    out.push(['renommer', 'Renommer']);
    if (t.portee === 'personnel') out.push(['partager', 'Partager']);
    else if (t.portee === 'partage') out.push(['personnel', 'Rendre personnel']);
    if (t.portee !== 'officiel' && T && (T.entreprise || vueTableau(T.mandats).length)) out.push(['officiel', 'Rendre officiel']);
    if (t.masquees > 0 && !t.mesureIndisponible) out.push(['retirer-masquees', libelleRetraitMasquees(t.masquees)]);
  }
  if (t.supprimable) out.push(['supprimer', 'Supprimer']);
  return out;
}

/* L'en-tête d'une page de cartes : le titre (HTML déjà échappé), une ligne
   de morceaux (HTML déjà échappé), la phrase de la portée (texte), les
   gestes, et une ligne pour la réponse d'un geste. Il prend la largeur du
   plateau ; les cartes suivent. */
function htmlEnteteTdb(titre, morceaux, note, gestes) {
  const boutons = gestes.map(([geste, libelle]) => `<button type="button" class="vue-btn second petit${
    geste === 'supprimer' ? ' tdb-supprimer' : ''}" data-tdb-geste="${geste}">${escHtml(libelle)}</button>`).join('');
  return `<header class="tdb-entete">
      <div class="tdb-entete-texte">
        <h1 class="tdb-titre">${titre}</h1>
        ${morceaux.length ? `<p class="tdb-meta">${morceaux.map((m) => `<span>${m}</span>`).join('')}</p>` : ''}
        ${note ? `<p class="tdb-note">${escHtml(note)}</p>` : ''}
      </div>
      ${boutons ? `<div class="tdb-actions">${boutons}</div>` : ''}
      <p class="tdb-msg" role="status" aria-live="polite"></p>
    </header>`;
}

/* Ce qu'est Mon espace ; puis, seulement quand ranger est offert (core.js :
   ordreOffert — deux cartes que la page connaît, la mesure des droits lue),
   comment le ranger. */
const ESPACE_NOTE = 'Vos cartes épinglées, pour vous seul.';
const ESPACE_NOTE_RANGER = 'Glissez-les pour les ranger.';

// Mon espace sans carte : il DIT comment en ajouter une.
function htmlEspaceVide(masquees) {
  return `<section class="vue-carte tdb-vide tdb-plein">
      <h2>${masquees ? 'Vous n’avez plus accès aux cartes de Mon espace' : 'Mon espace est vide'}</h2>
      <p>Épinglez les cartes que vous regardez chaque jour :</p>
      <ul class="tdb-comment">
        <li>dans un onglet, cliquez sur un chiffre ou sur le titre d’une carte, puis sur <b>Ajouter à Mon espace</b> ;</li>
        <li>avec <b>Rechercher</b><span class="raccourci-clavier"> (⌘K)</span>, ouvrez un chiffre : il a le
          même bouton.</li>
      </ul>
      <p class="vue-doux">Chaque carte s’ajoute à la fin. Rangez-les ensuite comme vous voulez, avec leur poignée. Le cockpit
        s’ouvrira sur elles.</p>
    </section>`;
}

/* La page Mon espace, avant ses cartes. `T` : lireTableaux, ou null quand
   la route n'a pas pu être lue (`erreur`). */
function htmlEspace(V, T, erreur) {
  const E = T && T.espace ? T.espace : null;
  const cartes = E ? E.cartes : [];
  const masquees = E ? E.masquees : 0;
  const indisponible = !!(E && E.mesureIndisponible);
  const morceaux = [badgePortee('personnel'), cartes.length ? plurielVue(cartes.length, 'carte', 'cartes') : '',
    masquees ? `${plurielVue(masquees, 'carte réservée', 'cartes réservées')} à d’autres profils` : '',
    indisponible ? `des cartes peuvent manquer : ${SANS_VERDICT}` : ''].filter(Boolean);
  const gestes = [];
  if (!erreur && T) {
    if (cartes.length) gestes.push(['partager-espace', 'Partager comme tableau']);
    // Mon espace se retire par son numéro : sans lui, pas de geste ; sans mesure des droits, non plus.
    if (masquees > 0 && E.id > 0 && !indisponible) gestes.push(['retirer-masquees', libelleRetraitMasquees(masquees)]);
  }
  let corps = '';
  if (erreur) corps = `<p class="vue-alerte tdb-plein">Mon espace n’a pas pu être lu : ${escHtml(erreur)}.</p>`;
  else if (!cartes.length && indisponible) {
    corps = `<p class="vue-alerte tdb-plein">Les cartes de Mon espace ne peuvent pas s’afficher pour `
      + `l’instant : ${SANS_VERDICT}. ${FAIRE_SANS_VERDICT}</p>`;
  } else if (!cartes.length) corps = htmlEspaceVide(masquees);
  const ranger = !erreur && !!T && typeof ordreOffert === 'function' && typeof kpisDesCartes === 'function'
    && !!ordreOffert('espace', E, kpisDesCartes(cartes));
  return htmlEnteteTdb('Mon espace', morceaux, ranger ? `${ESPACE_NOTE} ${ESPACE_NOTE_RANGER}` : ESPACE_NOTE, gestes)
    + corps;
}

/* La page d'un tableau, avant ses cartes : son titre, sa portée — un
   officiel dit ce que sa lecture a vérifié : « Officiel · suspendu » et
   pourquoi, ou « vérifié le … » —, son propriétaire, son domaine
   s'il est officiel, depuis quand, la date de son contenu s'il a changé
   depuis, ses cartes comptées — celles hors du profil comptées à part, et
   la mesure des droits dite quand elle manque —, les gestes permis. Un
   tableau que la liste ne rend pas (supprimé, personnel à un autre compte,
   à un autre sans aucune carte que le lecteur voie, inconnu) se lit comme
   inexistant — et quand la liste dit que la mesure en a retenu, la page le
   dit aussi (TABLEAUX_RETENUS), sans rien de plus. */
function htmlTableau(V, T, t, erreur) {
  const vues = vueObjet(V && V.vues);
  const retour = vues.espace ? `<p>${lienVue('espace', `Revenir à Mon espace ${iconeVue('fleche')}`, 'vue-lien')}</p>` : '';
  if (erreur) {
    return `<div class="tdb-plein tdb-message"><p class="vue-alerte">Ce tableau n’a pas pu être lu : ${
      escHtml(erreur)}.</p>${retour}</div>`;
  }
  if (!t) {
    // Des tableaux retenus faute de verdict : celui-ci en est peut-être — la liste le dit, sans plus.
    const retenus = T && T.mesureIndisponible ? `<p class="vue-alerte">${escHtml(TABLEAUX_RETENUS)}</p>` : '';
    return `<div class="tdb-plein tdb-message"><h1 class="tdb-titre">Tableau introuvable</h1>
      <p class="vue-vide">Ce tableau n’existe pas, a été supprimé, ou n’est pas partagé avec vous.</p>
      ${retenus}${retour}</div>`;
  }
  const officiel = t.portee === 'officiel';
  // Le contenu d'un officiel modifié APRÈS son officialisation porte sa propre date.
  const modifie = officiel && t.officialiseLe && t.modifieLe && t.modifieLe > t.officialiseLe;
  const morceaux = [
    badgePortee(t.portee, officiel && !t.engage),
    t.proprietaire ? `par ${escHtml(t.proprietaire)}` : '',
    officiel ? (t.domaine ? `domaine ${escHtml(t.domaine)}` : 'toute l’entreprise') : '',
    officiel && t.officialiseLe ? `officiel depuis le ${escHtml(dateVue(t.officialiseLe))}` : '',
    modifie ? `contenu modifié le ${escHtml(dateVue(t.modifieLe))}` : '',
    officiel && t.engage && t.verifieLe ? `vérifié le ${escHtml(dateVue(t.verifieLe))}` : '',
    plurielVue(t.cartes.length, 'carte', 'cartes'),
    t.masquees ? `${plurielVue(t.masquees, 'carte réservée', 'cartes réservées')} à d’autres profils` : '',
    t.mesureIndisponible ? `des cartes peuvent manquer : ${SANS_VERDICT}` : '',
  ].filter(Boolean);
  let vide = '';
  if (!t.cartes.length) {
    let dit = 'Ce tableau n’a aucune carte.';
    if (t.mesureIndisponible) dit = `Ses cartes ne peuvent pas s’afficher pour l’instant : ${SANS_VERDICT}. ${FAIRE_SANS_VERDICT}`;
    else if (t.masquees) dit = 'Vous n’avez accès à aucune carte de ce tableau.';
    vide = `<p class="vue-vide tdb-plein">${dit}</p>`;
  }
  return htmlEnteteTdb(escHtml(t.titre || 'Sans titre'), morceaux, phrasePortee(t, T),
    gestesTableau(t, T)) + vide;
}

// « Partager comme tableau » : un titre, une portée ; les cartes sont celles de Mon espace.
function htmlFormPartage(E) {
  const n = vueTableau(E && E.cartes).length;
  const masquees = Math.max(0, vueEntier(E && E.masquees) || 0);
  let horsProfil = '';
  if (masquees === 1) horsProfil = ' La carte que vous ne voyez pas n’y sera pas.';
  else if (masquees > 1) horsProfil = ` Les ${masquees} cartes que vous ne voyez pas n’y seront pas.`;
  return `<form class="dv-form tdb-form">
    <p class="vue-doux">Un tableau réunit ${n > 1 ? `les ${n} cartes` : 'la carte'} de Mon espace sous un titre, dans
      cet ordre. Mon espace ne change pas.${horsProfil}</p>
    <label>Titre<input type="text" name="titre" maxlength="120" required autocomplete="off"
      placeholder="Par exemple : Les ventes du mois"></label>
    <p class="dv-aide">${escHtml(TITRE_LU_DE_TOUS)}</p>
    <fieldset><legend>Qui peut le voir</legend>
      <label class="dv-choix"><input type="radio" name="portee" value="partage" checked>
        <span><b>Partagé</b> : tout le monde peut l’ouvrir, et chacun n’y voit que les cartes auxquelles
          il a accès.</span></label>
      <label class="dv-choix"><input type="radio" name="portee" value="personnel">
        <span><b>Personnel</b> : vous seul le voyez.</span></label>
    </fieldset>
    <p class="dv-aide">Il pourra devenir officiel ensuite, quand toutes ses cartes seront validées.</p>
    <div class="dv-form-pied"><button type="submit" class="vue-btn tdb-envoyer">Créer le tableau</button>
      <span class="form-msg" aria-live="polite"></span></div>
  </form>`;
}

function htmlFormRenommer(t) {
  return `<form class="dv-form tdb-form">
    <label>Titre<input type="text" name="titre" maxlength="120" required autocomplete="off"
      value="${escHtml(t.titre)}"></label>
    ${t.portee === 'personnel' ? '' : '<p class="dv-aide">Tous ceux qui voient ce tableau verront le nouveau '
      + 'titre.</p>'}
    <div class="dv-form-pied"><button type="submit" class="vue-btn tdb-envoyer">Renommer</button>
      <span class="form-msg" aria-live="polite"></span></div>
  </form>`;
}

/* « Rendre officiel » : ce qu'il engage — toute l'entreprise, pour le
   responsable de la BI, ou le domaine d'un mandat du lecteur ; un seul choix
   ne se demande pas, plusieurs se choisissent (`*` : toute l'entreprise) —
   et ses cartes à valider, par leur titre (il les voit). Ce qui bloque
   d'avance désactive l'envoi ; le serveur juge de toute façon. */
function htmlFormOfficiel(t, T) {
  const entreprise = !!(T && T.entreprise);
  const choix = (entreprise ? [['*', 'toute l’entreprise']] : [])
    .concat(vueTableau(T && T.mandats).map((d) => [d, `le domaine « ${d} »`]));
  const validees = new Set(vueTableau(T && T.calibrees));
  const non = t.cartes.filter((c) => !validees.has(c));
  const raisons = [];
  if (!choix.length) raisons.push('Pour le rendre officiel, il faut être responsable de la BI ou avoir le '
    + 'mandat d’un domaine.');
  if (!t.cartes.length) raisons.push('Un tableau officiel doit avoir au moins une carte.');
  if (non.length) {
    const la = non.length === 1 ? 'la' : 'les';
    raisons.push(`${plurielVue(non.length, 'carte n’est pas validée', 'cartes ne sont pas validées')} : retirez-${la} du `
      + `tableau, ou ${entreprise ? `validez-${la}` : `demandez au responsable de la BI de ${la} valider`}.`);
  }
  if (t.masquees) {
    raisons.push(`${plurielVue(t.masquees, 'carte est réservée', 'cartes sont réservées')} à d’autres profils : `
      + 'vous ne pouvez pas savoir si '
      + `${t.masquees === 1 ? 'elle est validée' : 'elles sont validées'}.`);
  }
  // Où se valide une carte : un KPI en SQL, dans son panneau ; un KPI du dépôt, dans calibration.json.
  const ou = (c) => (!entreprise ? '' : c.startsWith('sql_') ? ' : cliquez sur son titre, puis sur « Valider ce chiffre »'
    : ' : elle est écrite dans le code, voyez avec la personne qui maintient l’installation');
  const bloque = raisons.length > 0;
  return `<form class="dv-form tdb-form">
    <p class="vue-doux">Un tableau officiel engage : chacune de ses cartes est validée sur une période passée. Dès que
      l’une ne tombe plus juste, il n’engage plus, et il le dit.</p>
    ${t.portee === 'personnel' ? `<p class="dv-aide">${escHtml(TITRE_LU_DE_TOUS)}</p>` : ''}
    ${choix.length > 1 ? `<label>Il engage<select name="domaine" required><option value="" selected disabled>Choisissez
      </option>${choix.map(([d, dit]) => `<option value="${escHtml(d)}">${escHtml(dit)}</option>`).join('')}</select></label>` : ''}
    ${choix.length === 1 ? `<input type="hidden" name="domaine" value="${escHtml(choix[0][0])}">
    <p class="vue-doux">Il engagera ${escHtml(choix[0][1])}.</p>` : ''}
    <p class="tdb-calibrage">${plurielVue(t.cartes.length - non.length, 'carte validée', 'cartes validées')} sur
      ${t.cartes.length}</p>
    ${non.length ? `<ul class="tdb-non-calibrees">${non.map((c) => `<li>${escHtml(titreCarte(c) + ou(c))}</li>`).join('')}</ul>` : ''}
    ${bloque ? `<p class="vue-alerte">${raisons.map(escHtml).join(' ')}</p>` : ''}
    <div class="dv-form-pied"><button type="submit" class="vue-btn tdb-envoyer"${bloque ? ' disabled' : ''}>Rendre
      officiel</button><span class="form-msg" aria-live="polite"></span></div>
  </form>`;
}

/* ── Le rendu : lire les routes, poser la page, brancher les liens ─────
   Une page lue en retard (on a changé de page entre-temps) ne s'écrit
   pas : le numéro de rendu le garantit. Un 401 recharge — init() pose
   alors le formulaire de connexion ; une route absente se dit en clair.
   Tout autre refus rend SON corps : le refus du serveur porte le « à
   faire » qui le répare, et c'est la seule surface où le lecteur le
   verra — un statut nu (« 503 /api/doctrine ») ne dit rien. */
let _seqVue = 0;

async function lireRouteVue(url) {
  let r;
  try {
    r = await jfetch(url, { method: 'GET' });
  } catch (e) {
    // fetch ne rejette que si la requête n'a pas abouti : pas de réponse à lire.
    return { data: null, erreur: 'le serveur ne répond pas' };
  }
  if (r.ok) return { data: r.data, erreur: null };
  if (r.status === 401) { location.reload(); return { data: null, erreur: 'connexion requise' }; }
  if (r.status === 404) return { data: null, erreur: 'ce cockpit ne propose pas encore cette fonction' };
  return { data: null, erreur: vueTexte(erreurDe(r)) };
}

function contexteVue() {
  const M = vueObjet(typeof META === 'undefined' ? null : META);
  const actives = {};
  for (const cle of ['espace', 'doctrine']) {
    actives[cle] = typeof vueActive === 'function' ? vueActive(cle) : false;
  }
  return {
    demo: M.demo === true,
    marque: marqueCockpit(),
    vues: actives,
    aujourdhui: new Date(),
  };
}

function brancherVue(racine) {
  racine.querySelectorAll('[data-va]').forEach((a) => {
    a.onclick = (e) => { e.preventDefault(); allerVers(a.getAttribute('data-va')); };
  });
  racine.querySelectorAll('[data-ancre]').forEach((a) => {
    a.onclick = (e) => {
      e.preventDefault();
      const cible = document.getElementById(a.getAttribute('data-ancre'));
      if (cible && cible.scrollIntoView) cible.scrollIntoView({ behavior: 'smooth', block: 'start' });
    };
  });
}

/* `opts.enPlace` : la page déjà posée reste jusqu'à la réponse (une relecture
   après une écriture) — le lecteur garde sa position. */
async function afficherVue(board, cle, routes, construire, opts) {
  const seq = ++_seqVue;
  // Le plateau qui se range s'en va avec la page (core.js : quitterOrdre) — rien n'y reste accroché.
  const quitter = () => { if (typeof quitterOrdre === 'function') quitterOrdre(); };
  if (!(opts && typeof opts === 'object' && opts.enPlace === true)) {
    quitter();
    board.innerHTML = '<div class="vue"><p class="loading">chargement…</p></div>';
  }
  // Une route : son adresse, ou une fonction qui lit (deux lectures qui se suivent).
  const lus = await Promise.all(routes.map((r) => (typeof r === 'function' ? r() : lireRouteVue(r))));
  if (seq !== _seqVue || currentTab !== cle) return false;
  quitter();
  board.innerHTML = construire(contexteVue(), lus);
  brancherVue(board);
  return true;
}

/* La doctrine, PUIS les règles que ce compte garde pour lui : elles ne se
   lisent que sous un compte, sur un serveur qui tient le circuit
   (`vivante.circuit`, `vivante.ecrire`) — sans quoi leur route répondrait 401
   ou 501, et la page d'une instance sans comptes se rechargerait en boucle. */
async function lireDoctrineEtDemandes() {
  const doc = await lireRouteVue('/api/doctrine');
  const W = vueObjet(vueObjet(doc.data).vivante);
  const demandes = W.circuit === true && W.ecrire === true
    ? await lireRouteVue('/api/doctrine/demandes') : { data: null, erreur: null };
  return { data: doc.data, erreur: doc.erreur, demandes: demandes.data, erreurDemandes: demandes.erreur };
}

function rendreDoctrine(board, opts) {
  let R = null;
  let C = null;
  const versUneRegle = _regleAttendue !== null;
  let depliees = [];
  return afficherVue(board, 'doctrine', [lireDoctrineEtDemandes], (V, [doc]) => {
    R = lireDoctrine(doc.data);
    C = lireDemandes(doc.demandes);
    // Relue sous les yeux du lecteur, la page garde les parties qu'il a dépliées.
    depliees = Array.from(board.querySelectorAll('details.dv-section')).filter((d) => d.open).map((d) => d.id);
    return htmlDoctrine(V, { doctrine: doc.data, erreur: doc.erreur, demandes: doc.demandes,
      erreurDemandes: doc.erreurDemandes, enPlace: !!opts && opts.enPlace === true });
  }, opts).then((pose) => {
    if (!pose || !R) return;
    board.querySelectorAll('details.dv-section').forEach((d) => { if (depliees.includes(d.id)) d.open = true; });
    /* Les gestes d'une règle gardée pour soi (`data-geste="<geste>:<numéro>"`) :
       « Modifier » rouvre la fenêtre d'écriture sur elle, les autres leur
       fenêtre. Un numéro glissé ne fait rien. */
    board.querySelectorAll('[data-geste]').forEach((b) => {
      b.onclick = () => {
        const [geste, numero] = vueTexte(b.getAttribute('data-geste')).split(':');
        const d = C.personnelles.find((x) => x.id === vueEntier(numero));
        if (!d) return null;
        if (geste === 'reprendre') return ouvrirEcriture(d.genre, R.vivante, d);
        return ouvrirGesteDemande(d, geste);
      };
    });
    board.querySelectorAll('[data-vers-demandes]').forEach((b) => { b.onclick = () => ouvrirDemande(0); });
    const cerveau = board.querySelector('.cv');
    if (!cerveau) return;
    brancherCerveau(cerveau);
    // Venu d'un chiffre lire une règle : l'attention va au panneau, sous l'image d'un téléphone.
    if (versUneRegle) { cvMontrer(true); return; }
    poserValeursCourtes(cerveau);
    // Relue sous les yeux du lecteur, la page a perdu le focus : il revient au panneau, sans la faire défiler.
    if (opts && opts.enPlace === true && focusPerdu()) cerveau.querySelector('.cv-titre').focus({ preventScroll: true });
  });
}

// Les gestes de l'en-tête d'un tableau ou de Mon espace (core.js : gesteTableau).
function brancherGestes(board, t, T) {
  board.querySelectorAll('[data-tdb-geste]').forEach((b) => {
    b.onclick = () => gesteTableau(b.getAttribute('data-tdb-geste'), t, T, b);
  });
}

/* Mon espace et un tableau : l'en-tête depuis /api/tableaux (une réponse
   tardive ne s'écrit pas : afficherVue), puis les cartes par le mécanisme
   des onglets. La liste relue fait foi pour le menu. `opts.enPlace` : la
   page reste jusqu'à la réponse (après un geste). */
function rendreEspace(board, opts) {
  let T = null;
  return afficherVue(board, 'espace', ['/api/tableaux'], (V, [lu]) => {
    T = lu.erreur ? null : lireTableaux(lu.data);
    return htmlEspace(V, T, lu.erreur);
  }, opts).then((pose) => {
    if (!pose || !T) return pose;
    synchroniserTableaux(T);
    brancherGestes(board, null, T);
    // `ordre` : ce que la page a lu de Mon espace — ses cartes et sa version suivent chaque rangement.
    if (T.espace && T.espace.cartes.length) poserPlateau(board, 'espace', T.espace.cartes, { ordre: T.espace });
    return pose;
  });
}

function rendreTableau(board, cle, opts) {
  const id = idDeTableau(cle);
  let T = null;
  let t = null;
  return afficherVue(board, cle, ['/api/tableaux'], (V, [lu]) => {
    T = lu.erreur ? null : lireTableaux(lu.data);
    t = T ? T.tableaux.find((x) => x.id === id) || null : null;
    return htmlTableau(V, T, t, lu.erreur);
  }, opts).then((pose) => {
    if (!pose || !T) return pose;
    synchroniserTableaux(T);
    if (!t) return pose;
    brancherGestes(board, t, T);
    // Un tableau qu'il modifie se range (poserPlateau en juge : `modifiable`, la mesure des droits).
    if (t.cartes.length) poserPlateau(board, cle, t.cartes, { tableau: t, ordre: t });
    return pose;
  });
}

/* L'enregistrement, sous garde : ce fichier se charge aussi sans core.js
   (les tests des fonctions pures de la conformité). */
if (typeof registerVue === 'function') {
  registerVue('espace', rendreEspace);
  registerVue('doctrine', rendreDoctrine);
}

/* ═══════════════════════════════════════════════════════════════════════
   LES CARTES GÉNÉRIQUES — jauge, cascade, chaleur, classement, compte de
   résultat

   Des types qui manquaient au core, sans un mot de métier : les mots
   viennent du payload (le contrat est en tête de ce fichier), les couleurs
   des jetons (varEtat, core.js), la mise en forme de style.css (« Les
   cartes génériques », préfixe rendu-) ; aucune bascule n'y change toutes
   les cartes à la fois.
   Rien ne s'exécute au chargement hors des registerCard : ce fichier se
   charge aussi seul (les tests des fonctions pures de la conformité).
   ═══════════════════════════════════════════════════════════════════════ */

// Un texte du payload, échappé ; rien pour une valeur absente.
/* Un cadre qui défile de côté le dit : son bord s'estompe (core.js, suivreLeBord). */
function estomperLesBords(el) {
  el.querySelectorAll('.rendu-cascade-cols, .rendu-chaleur-defile, .rm-frise, .ch-grille, .nm-wrap').forEach((c) => suivreLeBord(c));
}

function texteCarte(v) {
  return v === null || v === undefined ? '' : escHtml(phraseDite(v));
}

// La phrase d'une carte qui n'a rien à montrer : celle du payload d'abord.
function videCarte(d, defaut) {
  return `<div class="rendu-vide">${texteCarte((d && d.vide_txt) || defaut)}</div>`;
}

/* La note d'une carte. Quand elle finit par sa phrase de dates et de source
   (`subtitle`), celle-ci se lit à la demande, sous « Détail et source ».
   `dedans` : la note s'écrit déjà dans ce détail, elle n'en ouvre pas un autre. */
const phraseDeCarte = (d) => (d && typeof d.subtitle === 'string' ? d.subtitle.trim() : '');
function noteSeule(d) {
  const phrase = phraseDeCarte(d);
  let note = d && d.note ? String(d.note) : '';
  if (phrase && note.trim().endsWith(phrase)) note = note.trim().slice(0, -phrase.length).replace(/[\s—–·-]+$/u, '');
  return note ? `<div class="rendu-note">${texteCarte(note)}</div>` : '';
}
function noteCarte(d, dedans = false) {
  const phrase = phraseDeCarte(d) && `<div class="subtitle">${texteCarte(phraseDeCarte(d))}</div>`;
  return noteSeule(d) + (dedans ? phrase : detailEtSourceHtml(phrase));
}

/* Une charge illisible, ou qui répond qu'elle ne sait pas ({error}) : la
   phrase, jamais un rendu cassé. Vrai quand la carte est posée. loadKpi
   intercepte déjà `error` ; une vue d'onglets ou un appel direct, non. */
function carteSansRendu(el, d) {
  if (!d || typeof d !== 'object' || Array.isArray(d)) {
    el.innerHTML = videCarte(null, 'Rien à afficher.');
    return true;
  }
  if (d.error) {
    el.innerHTML = typeof sansReponse === 'function' ? sansReponse(d.error)
      : `<div class="rendu-vide">${texteCarte(d.error)}</div>`;
    return true;
  }
  return false;
}

// Un nombre du payload, ou null : une case vide n'est pas un zéro.
function nombreCarte(v) {
  if (v === null || v === undefined || v === '' || typeof v === 'boolean') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function pastilleEtat(etat, texte) {
  if (texte === null || texte === undefined || texte === '') return '';
  return `<span class="rendu-pastille" style="--c:${varEtat(etat || 'neutre')}"><i></i>${texteCarte(texte)}</span>`;
}

/* La légende d'une carte : [{texte, etat, forme}] ; `forme: 'visee'` dit
   la hachure d'une cascade (ce qui est visé, pas encore acquis). */
function legendeCarte(liste) {
  const items = (Array.isArray(liste) ? liste : []).filter((l) => l && typeof l === 'object' && l.texte);
  if (!items.length) return '';
  return `<div class="rendu-legende">${items.map((l) => `<span${l.forme === 'visee' ? ' data-forme="visee"' : ''}
    style="--c:${varEtat(l.etat || 'neutre')}"><i></i>${texteCarte(l.texte)}</span>`).join('')}</div>`;
}

/* ── Les repères ──────────────────────────────────────────────────────────
   Un repère est une fourchette fixée à l'avance — celle d'une profession,
   un objectif : {min, max, libelle, sens, tolerance}. Il ne change jamais
   la valeur, il la JUGE : bon, moyen (dans la tolérance, 10 % du seuil par
   défaut), mauvais. Le sens dit ce qui est bien : `bas`, un plafond (un
   coût, ≤ max) ; `haut`, un plancher (une marge, ≥ min) ; `entre`, la
   fourchette. Sans sens : plafond s'il y a un max, plancher sinon —
   `sensDefaut` le fixe pour une famille (un résultat se lit en plancher).
   Rend '' quand il n'y a rien à juger. */
function jugerRepere(valeur, repere, sensDefaut) {
  // L'ordre inverse (repère, valeur) se lit aussi : les deux se sont écrits.
  if (valeur && typeof valeur === 'object' && !(repere && typeof repere === 'object')) {
    return jugerRepere(repere, valeur, sensDefaut);
  }
  if (sensDefaut && typeof sensDefaut === 'object') {
    const o = sensDefaut;
    return jugerRepere(valeur, o.tolerance !== undefined ? Object.assign({}, repere, { tolerance: o.tolerance }) : repere,
      o.sens || (o.resultat ? 'haut' : undefined));
  }
  if (!repere || typeof repere !== 'object') return '';
  const v = nombreCarte(valeur);
  const min = nombreCarte(repere.min);
  const max = nombreCarte(repere.max);
  if (v === null || (min === null && max === null)) return '';
  const tol = nombreCarte(repere.tolerance) !== null ? Math.max(0, nombreCarte(repere.tolerance)) : 0.1;
  const marge = (x) => Math.abs(x) * tol;
  const sens = ['bas', 'haut', 'entre'].find((s) => s === repere.sens)
    || ['bas', 'haut', 'entre'].find((s) => s === sensDefaut)
    || (max !== null ? 'bas' : 'haut');
  const lu = sens === 'entre' && (min === null || max === null) ? (max !== null ? 'bas' : 'haut')
    : sens === 'bas' && max === null ? 'haut'
      : sens === 'haut' && min === null ? 'bas' : sens;
  if (lu === 'bas') return v <= max ? 'bon' : (v <= max + marge(max) ? 'moyen' : 'mauvais');
  if (lu === 'haut') return v >= min ? 'bon' : (v >= min - marge(min) ? 'moyen' : 'mauvais');
  if (v >= min && v <= max) return 'bon';
  return v >= min - marge(min) && v <= max + marge(max) ? 'moyen' : 'mauvais';
}

// Ce que dit un repère sans libellé : sa fourchette.
function texteRepere(repere) {
  if (!repere || typeof repere !== 'object') return '';
  if (repere.libelle) return String(repere.libelle);
  const min = nombreCarte(repere.min);
  const max = nombreCarte(repere.max);
  if (min !== null && max !== null) return `${fmtValeur(min)} à ${fmtValeur(max)}`;
  if (max !== null) return `≤ ${fmtValeur(max)}`;
  return min !== null ? `≥ ${fmtValeur(min)}` : '';
}

// La pastille d'un repère : sa couleur est le jugement, son texte le repère.
function repereHtml(valeur, repere, texte, sensDefaut) {
  if (!repere || typeof repere !== 'object') return '';
  return pastilleEtat(jugerRepere(valeur, repere, sensDefaut) || 'neutre', texte || texteRepere(repere));
}

/* ── L'étincelle : la tendance sans axe ───────────────────────────────────
   Une courbe minuscule en SVG ; `objectif` trace un pointillé, le dernier
   point est marqué. Moins de deux points : rien (une ligne ne se tire pas
   d'un point). */
function etincelle(valeurs, opts) {
  const o = opts || {};
  const v = (Array.isArray(valeurs) ? valeurs : []).map(nombreCarte);
  const pleins = v.filter((x) => x !== null);
  if (pleins.length < 2) return '';
  const L = Number(o.largeur) > 0 ? Number(o.largeur) : 120;
  const H = Number(o.hauteur) > 0 ? Number(o.hauteur) : 34;
  const obj = nombreCarte(o.objectif);
  const bornes = obj === null ? pleins : pleins.concat(obj);
  let min = Math.min(...bornes);
  let max = Math.max(...bornes);
  if (max === min) { max += 1; min -= 1; }
  const x = (i) => 3 + (i * (L - 6)) / Math.max(1, v.length - 1);
  const y = (val) => 3 + (H - 6) * (1 - (val - min) / (max - min));
  let chemin = '';
  v.forEach((val, i) => {
    if (val === null) return;
    chemin += `${chemin && i > 0 && v[i - 1] !== null ? 'L' : 'M'}${x(i).toFixed(1)},${y(val).toFixed(1)} `;
  });
  let dernier = v.length - 1;
  while (v[dernier] === null) dernier -= 1;
  const ligneObjectif = obj === null ? '' : `<line class="rendu-etincelle-objectif" x1="0" x2="${L}"
      y1="${y(obj).toFixed(1)}" y2="${y(obj).toFixed(1)}"/>`;
  /* `large` : toute la largeur de la carte. Le dessin s'étire, ses traits non ;
     le dernier point est un trait sans longueur, à bouts ronds — un cercle
     s'étirerait avec le dessin. */
  if (o.large) {
    return `<svg class="rendu-etincelle rendu-etincelle-large" viewBox="0 0 ${L} ${H}" preserveAspectRatio="none"
      style="--c:var(--accent)" aria-hidden="true">${ligneObjectif}
      <path d="${chemin.trim()}"/><path class="rendu-etincelle-point" d="M${x(dernier).toFixed(1)},${
  y(v[dernier]).toFixed(1)} h.01"/></svg>`;
  }
  return `<svg class="rendu-etincelle" viewBox="0 0 ${L} ${H}" width="${L}" height="${H}"
      style="--c:${varEtat(o.etat || 'neutre')}" aria-hidden="true">${ligneObjectif}
      <path d="${chemin.trim()}"/><circle cx="${x(dernier).toFixed(1)}" cy="${y(v[dernier]).toFixed(1)}" r="2.6"/></svg>`;
}

/* ── La jauge ─────────────────────────────────────────────────────────────
   Le chiffre et ce qui se lit dessous (les pièces d'un scalaire :
   `.big`/`.unit`, puis sousLeChiffreHtml — « Copier le chiffre » les lit
   pareil), son étincelle, sa pastille d'état, et une piste remplie jusqu'à
   la valeur avec un repère à l'objectif. Les bornes de la piste viennent du payload
   (`echelle`) ou se déduisent de la valeur et de l'objectif. */
function jaugeHtml(d) {
  const val = nombreCarte(d.value);
  const obj = nombreCarte(d.objectif);
  if (val === null || obj === null) return '';
  const ech = Array.isArray(d.echelle) && d.echelle.length === 2 && d.echelle.every((x) => nombreCarte(x) !== null)
    ? d.echelle.map(Number) : null;
  const haut = Math.max(val, obj);
  const [a, b] = ech || [Math.min(0, val, obj), haut > 0 ? haut * 1.25 : (Math.min(val, obj) < 0 ? 0 : 1)];
  const pos = (x) => Math.max(0, Math.min(100, (100 * (x - a)) / ((b - a) || 1)));
  const txt = Array.isArray(d.echelle_txt) ? d.echelle_txt : [];
  const etat = d.etat || jugerRepere(val, d.repere) || 'info';
  /* Le texte de la cible, sous l'échelle, s'ancre au bord qu'elle approche
     et ne prend que la place qui lui reste : centré sur un objectif
     au bout de la piste, il sortait de la carte — et faisait défiler la page
     de côté sur un téléphone. */
  const p = pos(obj);
  const ancre = p > 66 ? 'fin' : (p < 34 ? 'debut' : 'milieu');
  const place = ancre === 'fin' ? p : (ancre === 'debut' ? 100 - p : 2 * Math.min(p, 100 - p));
  return `<div class="rendu-jauge" style="--c:${varEtat(etat)}">
      <div class="rendu-jauge-piste"><span class="rendu-jauge-rempli" style="width:${pos(val).toFixed(1)}%"></span>
        <span class="rendu-jauge-objectif" style="left:${p.toFixed(1)}%"></span></div>
      <div class="rendu-jauge-echelle"><span>${texteCarte(txt[0])}</span>
        <span class="rendu-jauge-cible" data-ancre="${ancre}" style="left:${p.toFixed(1)}%;max-width:${place.toFixed(1)}%">${
  texteCarte(d.objectif_txt)}</span>
        <span>${texteCarte(txt[1])}</span></div></div>`;
}

function renderJauge(el, d, key, grand = false) {
  if (carteSansRendu(el, d)) return;
  const evolution = evolutionHtml({ ...d, delta_pct: nombreCarte(d.delta_pct) });
  const valeur = d.valeur_txt !== undefined && d.valeur_txt !== null
    ? d.valeur_txt : fmtValeur(nombreCarte(d.value), d.format, d.decimales);
  const etat = d.etat || jugerRepere(d.value, d.repere);
  const dit = d.etat_txt || (d.repere && etat ? texteRepere(d.repere) : '');
  // Sur sa carte : le chiffre, sa courbe en grand, et son repère en toutes lettres (core.js, chiffreDeCarteHtml).
  const carte = grand ? null : carteDe(el);
  if (carte) {
    const courbe = etincelle(d.serie, { objectif: d.objectif, largeur: 240, hauteur: 46, large: true });
    // Une fourchette dit déjà que le chiffre est une estimation. Un repère long montre son seuil ; ses mots, au détail.
    const phrase = String(dit).charAt(0).toUpperCase() + String(dit).slice(1);
    const seuil = phrase.length > 48 ? phrase.split(/,\s+(?![^()]*\))/)[0] : phrase;
    const repere = !dit || (d.etat_txt && fourchetteDite(d.subtitle)) ? ''
      : `<p class="chiffre-repere"${['mauvais', 'moyen'].includes(etat) ? ` data-hors style="--c:${varEtat(etat)}"` : ''}>${
        texteCarte(seuil)}</p>`;
    el.innerHTML = chiffreDeCarteHtml(carte, d, { valeur, poser: texteCarte, evolution, courbe,
      piste: courbe ? '' : jaugeHtml(d), repere,
      note: (repere && seuil !== phrase ? `<div class="subtitle">${texteCarte(phrase)}</div>` : '') + noteSeule(d) });
    return;
  }
  const pastille = dit ? pastilleEtat(etat || 'neutre', dit) : '';
  el.innerHTML = `<div class="rendu-tuile"${grand ? ' data-grand' : ''}>
      <div class="rendu-tuile-haut">
        <div class="big" style="--large:${largeurDuChiffre(valeur)}">${texteCarte(valeur)}<span class="unit">${
    texteCarte(d.unit)}</span></div>
        ${etincelle(d.serie, { objectif: d.objectif, etat: etat || 'neutre', largeur: grand ? 180 : 96,
    hauteur: grand ? 48 : 32 })}
      </div>
      ${pastille}
      ${jaugeHtml(d)}
      ${sousLeChiffreHtml(d, evolution, texteCarte)}
    </div>${noteCarte(d)}`;
}

/* ── La cascade ───────────────────────────────────────────────────────────
   Des colonnes : un départ, chaque pas (ce qu'il ajoute ou retire),
   l'arrivée — un total intermédiaire se pose où il tombe. Un pas peut dire
   ce qui est ACQUIS (plein) dans ce qu'il VISE (hachuré). La hauteur suit
   l'échelle de toute la cascade, le zéro compris. */
const BOUTS_DE_CASCADE = ['depart', 'arrivee', 'total'];
function cascadeHtml(c, grand = false) {
  const etapes = (Array.isArray(c && c.etapes) ? c.etapes : [])
    .filter((e) => e && typeof e === 'object' && nombreCarte(e.valeur) !== null);
  if (!etapes.length) return '';
  let cumul = 0;
  const cols = etapes.map((e) => {
    const v = nombreCarte(e.valeur);
    const bout = BOUTS_DE_CASCADE.includes(e.type);
    const avant = bout ? 0 : cumul;
    cumul = bout ? v : cumul + v;
    return { e, v, bout, bas: Math.min(avant, cumul), haut: Math.max(avant, cumul) };
  });
  const min = Math.min(0, ...cols.map((k) => k.bas));
  const max = Math.max(0, ...cols.map((k) => k.haut));
  const H = grand ? 300 : (Number(c.hauteur) > 0 ? Number(c.hauteur) : 210);
  const echelle = (v) => ((v - min) * H) / ((max - min) || 1);
  const zero = echelle(0).toFixed(1);
  const col = (k) => {
    const e = k.e;
    const etat = e.etat || (k.v >= 0 ? 'bon' : 'mauvais');
    const hauteur = Math.max(2, echelle(k.haut) - echelle(k.bas));
    const acquisLu = nombreCarte(e.acquis);
    const vise = !k.bout && acquisLu !== null;
    const acquis = vise && k.v ? `<span class="rendu-cascade-acquis" style="height:${
      (100 * Math.max(0, Math.min(1, acquisLu / k.v))).toFixed(1)}%"></span>` : '';
    const valeurTxt = e.valeur_txt !== undefined && e.valeur_txt !== null ? e.valeur_txt
      : `${!k.bout && k.v > 0 ? '+' : ''}${fmtValeur(k.v, c.format, c.decimales)}`;
    return `<div class="rendu-cascade-col" data-nature="${k.bout ? 'bout' : 'pas'}">
        <div class="rendu-cascade-zone" style="height:${H}px">
          <span class="rendu-cascade-zero" style="bottom:${zero}px"></span>
          <span class="rendu-cascade-barre"${vise ? ' data-forme="visee"' : ''}
            style="--c:${varEtat(etat)};bottom:${echelle(k.bas).toFixed(1)}px;height:${hauteur.toFixed(1)}px">${acquis}</span>
          <span class="rendu-cascade-val" style="bottom:${(echelle(k.haut) + 4).toFixed(1)}px">${texteCarte(valeurTxt)}</span>
        </div>
        <span class="rendu-cascade-gabarit" aria-hidden="true">${texteCarte(valeurTxt)}</span>
        <div class="rendu-cascade-lib">${texteCarte(e.libelle)}${e.sous_txt
          ? `<small>${texteCarte(e.sous_txt)}</small>` : ''}</div>
      </div>`;
  };
  return `<div class="rendu-cascade"><div class="rendu-cascade-cols">${cols.map(col).join('')}</div>
    ${legendeCarte(c.legende)}</div>`;
}

function renderCascade(el, d, key, grand = false) {
  if (carteSansRendu(el, d)) return;
  el.innerHTML = (cascadeHtml(d, grand) || videCarte(d, 'Aucune étape à montrer.')) + noteCarte(d);
  estomperLesBords(el);
}

/* ── La chaleur : une grille lignes × colonnes ────────────────────────────
   Chaque case a sa couleur d'état, sa valeur, une précision ; une case
   sans valeur (`null`) dit le mot du payload (`vide_txt`, « — » sinon) —
   une case vide n'est pas un zéro, et ce n'est pas au core de dire
   pourquoi elle l'est. */
/* Une ligne de huit chiffres au plus, chacun sa précision (la journée en
   cours) : des chiffres côte à côte, pas une grille de couleurs. Le nom de
   la colonne, la valeur, ce qu'elle a fait (`ecart_txt`), face à quoi
   (`repere_txt`) ; sans ces deux champs, `sous_txt` les donne. La couleur
   d'état ne teint que l'écart. Le nom de la ligne, une date, se lit à côté du
   titre de la partie ; les phrases entières, la légende et la note, derrière
   « Comparaisons et sources ». */
const ECART_EN_TETE = /^([+\-−–=]\s?\d[\d\s.,]*(?:\s?(?:%|pts?|points?)(?![\p{L}]))?)\s*(.*)$/u;
function ecartEtRepere(c) {
  if (c.ecart_txt || c.repere_txt) return [c.ecart_txt || '', c.repere_txt || ''];
  const bouts = String(c.sous_txt ?? '').split(/\s+·\s+/).map((x) => x.trim()).filter(Boolean);
  const k = bouts.findIndex((x) => ECART_EN_TETE.test(x));
  if (k < 0) return ['', bouts.join(' · ')];
  const [, ecart, suite] = ECART_EN_TETE.exec(bouts[k]);
  return [ecart.trim(), suite || bouts.find((_x, i) => i !== k) || ''];
}

/* Des chiffres côte à côte : le nom, le nombre et son unité en léger, ce
   qu'il a fait, teinté de son état, et face à quoi, puis une ligne grise.
   `chiffres` : [{nom, valeur, unite, ecart, repere, ligne, etat, titre}] — une
   valeur sans nombre (« rien », « non mesuré ») se lit en mots. Les cartes
   composées d'une instance (web/cartes) s'en servent aussi. */
function chiffresEnLigneHtml(chiffres, classe = '') {
  const un = (c) => {
    const val = String(c.valeur === undefined || c.valeur === null ? '—' : c.valeur);
    const m = /^([^\d]*\d[\d\s.,]*?)(\s*[^\d\s.,].*)?$/u.exec(val);
    const unite = [m && m[2] ? m[2].trim() : '', c.unite].filter(Boolean).join(' ');
    return `<div class="${classe}rendu-mesure" style="--c:${varEtat(c.etat || 'neutre')}"${
      c.titre ? ` title="${texteCarte(c.titre)}"` : ''}${c.vide ? ' data-vide' : ''}><span class="rendu-mesure-nom">${
      texteCarte(c.nom)}</span><b${m || val === '—' ? '' : ' data-mot'}>${texteCarte(m ? m[1] : val)}${
      unite ? `<span class="rendu-mesure-unite"> ${texteCarte(unite)}</span>` : ''}</b>${c.ecart || c.repere
      ? `<small>${c.ecart ? `<span class="rendu-mesure-ecart">${texteCarte(c.ecart)}</span> ` : ''}${texteCarte(c.repere)}</small>` : ''}${
      c.ligne ? `<small>${texteCarte(c.ligne)}</small>` : ''}</div>`;
  };
  const n = chiffres.length;
  const cols = n <= 4 ? Math.max(1, n) : (n % 3 === 0 || n === 5 ? 3 : 4);
  return `<div class="rendu-mesures" style="--cols:${cols}">${chiffres.map(un).join('')}</div>`;
}

function mesuresHtml(d, cols, ligne, rang, vide) {
  const cases = chiffresEnLigneHtml(cols.map((nom, j) => {
    const c = rang[j];
    if (!c || typeof c !== 'object') return { nom, valeur: vide, vide: true };
    const [ecart, repere] = ecartEtRepere(c);
    return { nom, ecart, repere, etat: c.etat, titre: c.titre, valeur: c.valeur_txt !== undefined && c.valeur_txt !== null
      ? c.valeur_txt : fmtValeur(nombreCarte(c.valeur), d.format, d.decimales) };
  }), 'rendu-chaleur-case ');
  const phrases = cols.map((nom, j) => (rang[j] && rang[j].sous_txt
    ? `<li><b>${texteCarte(nom)}</b> ${texteCarte(rang[j].sous_txt)}</li>` : '')).join('');
  return `<p class="rendu-mesures-quand">${texteCarte(ligne)}</p>${cases}${
    detailEtSourceHtml(`<ul class="rendu-mesures-suite">${phrases}</ul>${legendeCarte(d.legende)}${noteCarte(d, true)}`, 'Comparaisons et sources')}`;
}

// La date de ces chiffres se lit à côté du titre de la partie, quand il est aussi celui de la carte.
function direAuTitre(el) {
  const quand = el.querySelector('.rendu-mesures-quand');
  const carte = carteDe(el);
  const tete = carte && carte.classList.contains('nom-dit') ? carte.previousElementSibling : null;
  if (!quand || !tete || !tete.classList.contains('section-head')) return;
  let suite = tete.querySelector('.section-suite');
  if (!suite) {
    suite = document.createElement('span');
    suite.className = 'section-suite';
    tete.appendChild(suite);
  }
  if (!suite.dataset.dite) suite.dataset.dite = suite.textContent;
  suite.textContent = [suite.dataset.dite, quand.textContent].filter(Boolean).join(' · ');
  quand.hidden = true;
}

function renderChaleur(el, d) {
  if (carteSansRendu(el, d)) return;
  const cols = Array.isArray(d.colonnes) ? d.colonnes : [];
  const lignes = Array.isArray(d.lignes) ? d.lignes : [];
  if (!cols.length || !lignes.length) {
    el.innerHTML = `<div class="rendu-vide">Rien à afficher.</div>${noteCarte(d)}`;
    return;
  }
  const cellules = Array.isArray(d.cellules) ? d.cellules : [];
  const vide = d.vide_txt === undefined || d.vide_txt === null ? '—' : d.vide_txt;
  const seule = Array.isArray(cellules[0]) ? cellules[0] : [];
  if (lignes.length === 1 && cols.length <= 8 && seule.some((c) => c && (c.sous_txt || c.ecart_txt))) {
    el.innerHTML = mesuresHtml(d, cols, lignes[0], seule, vide);
    direAuTitre(el);
    return;
  }
  // Des cases qui disent leur précision se lisent en tableau : seul un état
  // qui juge teinte son chiffre. Sans précision, la couleur du fond parle.
  const dites = cellules.some((r) => Array.isArray(r) && r.some((c) => c && c.sous_txt));
  const teinte = (c) => (dites && !/^(?:bon|fait|atteint|mauvais|retard|bloque|moyen|attention)$/.test(c.etat || '')
    ? 'var(--text)' : varEtat(c.etat || 'neutre'));
  const tete = `<div class="rendu-chaleur-coin"></div>${cols.map((c) => `<div class="rendu-chaleur-col">${
    texteCarte(c)}</div>`).join('')}`;
  const corps = lignes.map((lib, i) => {
    const rang = Array.isArray(cellules[i]) ? cellules[i] : [];
    const cases = cols.map((_c, j) => {
      const c = rang[j];
      if (!c || typeof c !== 'object') return `<div class="rendu-chaleur-case" data-vide>${texteCarte(vide)}</div>`;
      const val = c.valeur_txt !== undefined && c.valeur_txt !== null ? c.valeur_txt
        : fmtValeur(nombreCarte(c.valeur), d.format, d.decimales);
      return `<div class="rendu-chaleur-case" style="--c:${teinte(c)}"${
        c.titre ? ` title="${texteCarte(c.titre)}"` : ''}><b>${texteCarte(val)}</b>${
        c.sous_txt ? `<small>${texteCarte(c.sous_txt)}</small>` : ''}</div>`;
    }).join('');
    return `<div class="rendu-chaleur-ligne">${texteCarte(lib)}</div>${cases}`;
  }).join('');
  const suite = `${legendeCarte(d.legende)}${noteCarte(d, dites)}`;
  el.innerHTML = `<div class="rendu-chaleur-defile"${dites ? ' data-dites' : ''}><div class="rendu-chaleur" style="--n:${cols.length}">${
    tete}${corps}</div></div>${dites ? detailEtSourceHtml(suite) : suite}`;
  estomperLesBords(el);
}

/* ── Le classement ────────────────────────────────────────────────────────
   Des lignes dans l'ordre du payload (le serveur classe : il sait sur quoi),
   une barre chacune, proportionnelle à la plus grande (ou à `max`). */
function renderClassement(el, d) {
  if (carteSansRendu(el, d)) return;
  const lignes = (Array.isArray(d.lignes) ? d.lignes : []).filter((l) => l && typeof l === 'object');
  if (!lignes.length) {
    el.innerHTML = videCarte(d, 'Rien à classer.') + noteCarte(d);
    return;
  }
  const absolue = (l) => Math.abs(nombreCarte(l.valeur) || 0);
  const max = nombreCarte(d.max) > 0 ? nombreCarte(d.max) : (Math.max(...lignes.map(absolue)) || 1);
  el.innerHTML = `<ol class="rendu-classement">${lignes.map((l, i) => {
    const largeur = Math.max(0.8, Math.min(100, (100 * absolue(l)) / max));
    const val = l.valeur_txt !== undefined && l.valeur_txt !== null ? l.valeur_txt
      : fmtValeur(nombreCarte(l.valeur), d.format, d.decimales);
    const rang = l.rang !== undefined && l.rang !== null ? l.rang : i + 1;
    return `<li style="--c:${l.etat ? varEtat(l.etat) : 'var(--serie-1, var(--accent))'}">
      ${rang === '' ? '' : `<span class="rendu-classement-rang">${texteCarte(rang)}</span>`}
      <div class="rendu-classement-corps">
        <div class="rendu-classement-haut"><span class="rendu-classement-lib">${texteCarte(l.libelle)}</span>
          ${l.chip ? `<span class="rendu-puce" style="--c:${varEtat(l.chip_etat || 'neutre')}">${texteCarte(l.chip)}</span>` : ''}
          <b>${texteCarte(val)}</b></div>
        <div class="rendu-classement-piste"><span style="width:${largeur.toFixed(1)}%"></span></div>
        ${l.detail ? `<div class="rendu-classement-detail">${texteCarte(l.detail)}</div>` : ''}
      </div></li>`;
  }).join('')}</ol>${d.total_txt ? `<div class="rendu-total">${texteCarte(d.total_txt)}</div>` : ''}${noteCarte(d)}`;
}

/* ── Le compte de résultat ────────────────────────────────────────────────
   Des postes mois par mois, sommés sur la période choisie : le réel puis le
   prévu, la part de la base (le chiffre d'affaires d'un compte, le total
   d'un budget), les repères, les scénarios de prévision, et trois vues —
   le compte, la cascade, mois par mois. Tout se DÉCLARE dans la charge :
   l'ordre des lignes, leurs groupes et sous-totaux, la cascade, les mots.
   L'état d'une carte (scénario, vue) se garde par élément : deux comptes
   d'un onglet, la carte et son panneau ne se commandent pas l'un
   l'autre ; un changement de période le garde. */
const ETATS_DES_COMPTES = new WeakMap();
const LIBELLES_DU_COMPTE = {
  poste: 'Poste', montant: 'Montant', part: 'Part', part_suffixe: '', repere: 'Repère',
  reel: 'dont réel', prevu: 'dont prévu', scenario: 'Scénario', vue: 'Vue',
  mois_reels: 'mois de réel', mois_prevus: 'mois de prévu', prevision: 'prévu', preparation: 'hors activité courante',
  hors_periode: 'Aucun mois de ce compte dans la période choisie.',
  sans_base: 'sans base connue, hors des totaux',
  compte: 'Compte', cascade: 'Cascade', mois: 'Mois par mois',
};
const STYLES_DU_COMPTE = ['produit', 'charge', 'sous_total', 'resultat', 'dont'];

// Les mois de la charge que la période retient (toute la charge sans période).
function moisDuCompte(d, mois) {
  if (d.periode === true && typeof periodeBornes === 'function') {
    let b = null;
    try { b = periodeBornes(); } catch (_e) { b = null; }
    if (b && b.debut && b.fin) {
      const dans = typeof periodeDans === 'function' ? (m) => periodeDans(m, b) : (m) => m >= b.debut && m <= b.fin;
      return mois.map((m, i) => (dans(m) ? i : -1)).filter((i) => i >= 0);
    }
  }
  return mois.map((_m, i) => i);
}

/* Le modèle d'un compte : la charge lue une fois, défensivement — une clé
   absente se lit vide, jamais en exception. */
function modeleCompte(d) {
  const L = Object.assign({}, LIBELLES_DU_COMPTE, d.libelles && typeof d.libelles === 'object' ? d.libelles : {});
  const mois = Array.isArray(d.mois) ? d.mois.map(String) : [];
  const scen = d.scenarios && typeof d.scenarios === 'object' && !Array.isArray(d.scenarios) ? d.scenarios : null;
  const libSc = Array.isArray(d.libelles_scenarios)
    ? d.libelles_scenarios.filter((x) => Array.isArray(x) && x.length >= 2).map((x) => [String(x[0]), x[1]])
    : (d.libelles_scenarios && typeof d.libelles_scenarios === 'object'
      ? Object.entries(d.libelles_scenarios).map(([k, v]) => [k, v]) : []);
  const cles = scen ? Object.keys(scen) : [];
  const scenarios = libSc.filter(([k]) => cles.includes(k)).concat(cles.filter((k) => !libSc.some(([x]) => x === k))
    .map((k) => [k, k]));
  const postes = (Array.isArray(d.postes) ? d.postes : []).filter((p) => p && typeof p === 'object');
  const groupes = {};
  (Array.isArray(d.groupes) ? d.groupes : (d.groupes && typeof d.groupes === 'object'
    ? Object.entries(d.groupes).map(([id, g]) => Object.assign({ id }, g)) : []))
    .forEach((g) => { if (g && typeof g === 'object' && g.id !== undefined) groupes[String(g.id)] = g; });
  const reperes = d.reperes && typeof d.reperes === 'object' ? d.reperes : {};
  return { L, mois, scen, scenarios, postes, groupes, reperes };
}

/* Ce qu'une ligne somme : `cles` (une liste), `cle` (une série), ou
   `groupe` (les postes simples du groupe). */
function clesDuCompte(M, x) {
  if (!x || typeof x !== 'object') return [];
  if (Array.isArray(x.cles)) return x.cles.map(String);
  if (x.cle !== undefined && x.cle !== null) return [String(x.cle)];
  if (x.groupe !== undefined && x.groupe !== null && x.cles === undefined) {
    return M.postes.filter((p) => String(p.groupe) === String(x.groupe) && !['sous_total', 'resultat', 'dont']
      .includes(p.style)).flatMap((p) => clesDuCompte(M, { cle: p.cle, cles: p.cles }));
  }
  return [];
}

function htmlCompte(d, etat) {
  const M = modeleCompte(d);
  const { L, mois } = M;
  const idx = moisDuCompte(d, mois);
  const phase = (i) => (d.phases && typeof d.phases === 'object' ? d.phases[mois[i]] : undefined);
  const prevusLus = indicesPrevus(d, mois.length);
  const prevus = idx.filter((i) => prevusLus.has(i));
  const reels = idx.filter((i) => !prevusLus.has(i));
  const sc = M.scen && M.scen[etat.scenario] ? etat.scenario : (M.scenarios[0] || [null])[0];
  const serieDe = (cle) => {
    const s = (M.scen && sc && M.scen[sc] && M.scen[sc][cle]) || (d.valeurs && d.valeurs[cle]);
    return Array.isArray(s) ? s : [];
  };
  /* La somme des valeurs CONNUES, null si aucune ne l'est : une case vide
     n'est pas un zéro (`nombreCarte`, la règle de toutes les cartes). */
  const somme = (cles, ii) => {
    let t = 0;
    let vu = false;
    for (const i of ii) {
      for (const c of cles) {
        const x = nombreCarte(serieDe(c)[i]);
        if (x !== null) { t += x; vu = true; }
      }
    }
    return vu ? t : null;
  };
  const plus = (a, b) => (a === null && b === null ? null : (a || 0) + (b || 0));
  const decimales = Number.isInteger(d.decimales) ? d.decimales : 0;
  const montant = (x) => fmtValeur(x, d.format || null, decimales);
  const pct1 = (x, base) => (base && x !== null ? Math.round((1000 * x) / base) / 10 : null);   // au dixième : une part égale à son repère au dixième près le tient
  const pctTxt = (p) => (p === null ? '' : `${p.toLocaleString('fr-FR', { maximumFractionDigits: 1 })} %`);
  const signe = (x) => (x === null ? '' : (x > 0.5 ? 'pos' : (x < -0.5 ? 'neg' : '')));
  const baseCles = clesDuCompte(M, Array.isArray(d.base) ? { cles: d.base } : { cle: d.base });
  /* Les mois des TOTAUX : ceux où la base a une valeur connue. Un mois sans
     base (ses ventes pas encore arrivées) garderait ses charges et perdrait
     sa base : chaque part, chaque repère, le résultat même en seraient
     faussés sans rien dire — la règle du ratio de `mensuelAgreger`. Il
     reste dans la vue mois par mois, ses cases vides en « — », et le
     résumé le nomme. Une base qui n'est connue sur aucun mois ne retire
     rien (la part, elle, se tait). */
  const baseConnue = (i) => baseCles.some((c) => nombreCarte(serieDe(c)[i]) !== null);
  const totaux = baseCles.length && idx.some(baseConnue) ? idx.filter(baseConnue) : idx;
  const ecartes = idx.filter((i) => !totaux.includes(i));
  const reelsT = totaux.filter((i) => !prevusLus.has(i));
  const prevusT = totaux.filter((i) => prevusLus.has(i));
  const baseTot = baseCles.length ? somme(baseCles, totaux) : null;
  const repereDe = (r) => (r && typeof r === 'object' ? r : (r !== undefined && r !== null ? M.reperes[r] : null)) || null;
  const vuesConnues = { compte: true, cascade: Array.isArray(d.cascade) && d.cascade.length > 0, mois: idx.length > 0 };
  const vues = (Array.isArray(d.vues) && d.vues.length ? d.vues : [['compte'], ['cascade'], ['mois']])
    .map((v) => (Array.isArray(v) ? v : [v])).filter(([v]) => vuesConnues[v])
    .map(([v, lib]) => [v, lib || L[v]]);
  const vue = vues.some(([v]) => v === etat.vue) ? etat.vue : (vues[0] || ['compte'])[0];
  const choix = (liste, attr, actif) => `<span class="rendu-segment" role="group">${liste.map(([cle, lib]) => `<button
    type="button" data-${attr}="${texteCarte(cle)}" aria-pressed="${cle === actif}">${texteCarte(lib)}</button>`).join('')}</span>`;
  /* Les scénarios ne diffèrent que sur le prévu : sans mois prévu dans la
     période, le choix ne changerait rien — il ne se montre pas. Sans
     phases déclarées, ce sont des comptes entiers : il se montre. */
  const phasesDites = !!(d.phases || d.prevus);
  const montrerScenarios = M.scenarios.length > 1 && (prevus.length > 0 || !phasesDites);
  const resume = idx.length
    ? `${texteCarte(periodeMoisCourt(mois[idx[0]]))} → ${texteCarte(periodeMoisCourt(mois[idx[idx.length - 1]]))}${
      phasesDites ? ` · ${[reels.length ? `${reels.length} ${texteCarte(L.mois_reels)}` : '',
        prevus.length ? `${prevus.length} ${texteCarte(L.mois_prevus)}` : ''].filter(Boolean).join(', ')}` : ''}${
      ecartes.length ? ` · <span class="rendu-cr-ecartes">${ecartes.length} mois ${texteCarte(L.sans_base)} (${
        ecartes.map((i) => texteCarte(periodeMoisCourt(mois[i]))).join(', ')})</span>` : ''}`
    : texteCarte(L.hors_periode);
  const tete = `<div class="rendu-cr-tete">
      <div class="rendu-cr-resume">${resume}</div>
      <div class="rendu-cr-choix">${montrerScenarios ? `<span class="rendu-cr-lab">${texteCarte(L.scenario)}</span>${
        choix(M.scenarios, 'cr-scenario', sc)}` : ''}${vues.length > 1 ? `<span class="rendu-cr-lab">${
        texteCarte(L.vue)}</span>${choix(vues, 'cr-vue', vue)}` : ''}</div>
    </div>`;
  if (!idx.length) return { html: tete + videCarte(null, L.hors_periode), sc, vue };
  let corps = '';
  if (vue === 'cascade') {
    const etapes = [];
    for (const c of d.cascade) {
      if (!c || typeof c !== 'object') continue;
      const x = somme(clesDuCompte(M, c), totaux);
      const bout = BOUTS_DE_CASCADE.includes(c.type);
      const s = Number(c.signe) === 1 || Number(c.signe) === -1 ? Number(c.signe) : (bout ? 1 : -1);
      // Une étape dont rien n'est connu ne se dessine pas : ni un pas, ni un zéro.
      if (x === null) continue;
      const v = s * x;
      // Un pas nul ne se dessine pas : une colonne de rien brouille la lecture.
      if (!bout && Math.abs(v) < 0.5 && !c.toujours) continue;
      const part = !bout ? pct1(Math.abs(x), baseTot) : null;
      etapes.push({
        libelle: c.libelle, valeur: v, type: bout ? c.type : undefined,
        etat: c.etat || (c.type === 'depart' ? 'info' : (v >= 0 ? 'bon' : 'mauvais')),
        valeur_txt: `${!bout && v > 0 ? '+' : ''}${montant(v)}`,
        sous_txt: part === null ? '' : `${pctTxt(part)}${L.part_suffixe ? ` ${L.part_suffixe}` : ''}`,
      });
    }
    corps = cascadeHtml({ etapes, hauteur: 240 }, etat.grand) || videCarte(null, 'Aucune étape à montrer.');
  } else if (vue === 'mois') {
    const lignes = (Array.isArray(d.lignes_mois) && d.lignes_mois.length ? d.lignes_mois : M.postes)
      .filter((l) => l && typeof l === 'object');
    const marque = (i) => (prevusLus.has(i) ? L.prevision : (phase(i) === 'preparation' ? L.preparation : ''));
    corps = `<div class="rendu-cr-defile"><table class="rendu-cr-table"><thead><tr><th>${texteCarte(L.poste)}</th>${
      idx.map((i) => `<th${prevusLus.has(i) ? ' data-prevu' : ''}>${texteCarte(periodeMoisCourt(mois[i]))}${
        marque(i) ? `<small>${texteCarte(marque(i))}</small>` : ''}</th>`).join('')}</tr></thead><tbody>${
      lignes.map((l) => {
        const cles = clesDuCompte(M, l);
        const style = STYLES_DU_COMPTE.includes(l.style) ? l.style : '';
        return `<tr data-style="${style}"><td>${texteCarte(l.libelle)}</td>${idx.map((i) => {
          const x = somme(cles, [i]);
          return `<td class="rendu-cr-num"${prevusLus.has(i) ? ' data-prevu' : ''}${
            style === 'resultat' && signe(x) ? ` data-signe="${signe(x)}"` : ''}>${texteCarte(montant(x))}</td>`;
        }).join('')}</tr>`;
      }).join('')}</tbody></table></div>`;
  } else {
    const avecPart = baseCles.length > 0 && !!baseTot;
    const avecReperes = M.postes.some((p) => repereDe(p.repere)) || Object.values(M.groupes).some((g) => repereDe(g.repere));
    const reelEtPrevu = reelsT.length > 0 && prevusT.length > 0;
    const nCols = 2 + (avecPart ? 1 : 0) + (avecReperes ? 1 : 0) + (reelEtPrevu ? 2 : 0);
    const masquerNuls = d.masquer_nuls !== false;
    const ligne = (p, styleForce) => {
      const cles = clesDuCompte(M, p);
      const style = styleForce || (STYLES_DU_COMPTE.includes(p.style) ? p.style : '');
      const r = somme(cles, reelsT);
      const pv = somme(cles, prevusT);
      const tot = plus(r, pv);
      // Un poste simple vide (ou inconnu) sur la période se tait ; une ligne
      // de structure reste, « — » si rien n'en est connu.
      if (masquerNuls && !['produit', 'sous_total', 'resultat'].includes(style)
        && (tot === null || Math.abs(tot) < 0.5) && !p.toujours) return '';
      const part = avecPart ? pct1(tot, baseTot) : null;
      const rep = repereDe(p.repere);
      // Le repère se juge sur la part de la base, ou sur une sous-base propre
      // à la ligne (un coût rapporté à sa propre famille de produits).
      const sousBase = p.base !== undefined && p.base !== null
        ? clesDuCompte(M, Array.isArray(p.base) ? { cles: p.base } : { cle: p.base }) : null;
      const juge = sousBase ? pct1(tot, somme(sousBase, totaux)) : pct1(tot, baseTot);
      const texte = rep ? (sousBase ? `${pctTxt(juge)}${p.base_txt ? ` ${p.base_txt}` : ''} · ${texteRepere(rep)}`
        : texteRepere(rep)) : '';
      return `<tr data-style="${style}"><td>${texteCarte(p.libelle)}${p.nature ? `<small>${texteCarte(p.nature)}</small>` : ''}</td>
        <td class="rendu-cr-num"${style === 'resultat' && signe(tot) ? ` data-signe="${signe(tot)}"` : ''}>${
          texteCarte(montant(tot))}</td>${avecPart ? `<td class="rendu-cr-num rendu-cr-part">${pctTxt(part)}</td>` : ''}${
          avecReperes ? `<td class="rendu-cr-repere">${rep
            ? pastilleEtat(jugerRepere(juge, rep, style === 'resultat' ? 'haut' : undefined) || 'neutre', texte) : ''}</td>` : ''}${
          reelEtPrevu ? `<td class="rendu-cr-num">${texteCarte(montant(r))}</td><td class="rendu-cr-num" data-prevu>${
            texteCarte(montant(pv))}</td>` : ''}</tr>`;
    };
    /* Les groupes : des postes consécutifs qui partagent `groupe`. Leur
       déclaration (`groupes`) peut poser un titre avant eux et un
       sous-total après — le total d'un groupe sans déclaration ne
       s'invente pas. */
    let rows = '';
    let courant;
    const fermer = (g) => {
      const decl = g === undefined ? null : M.groupes[String(g)];
      if (decl && decl.total) {
        rows += ligne({ libelle: decl.total, groupe: g, repere: decl.repere, base: decl.base, base_txt: decl.base_txt },
          'sous_total');
      }
    };
    M.postes.forEach((p) => {
      const g = p.groupe === undefined || p.groupe === null ? undefined : String(p.groupe);
      if (g !== courant) {
        fermer(courant);
        courant = g;
        const decl = g === undefined ? null : M.groupes[g];
        if (decl && decl.titre) rows += `<tr data-style="groupe"><td colspan="${nCols}">${texteCarte(decl.titre)}</td></tr>`;
      }
      rows += ligne(p);
    });
    fermer(courant);
    corps = `<div class="rendu-cr-defile"><table class="rendu-cr-table"><thead><tr><th>${texteCarte(L.poste)}</th><th>${
      texteCarte(L.montant)}</th>${avecPart ? `<th>${texteCarte(L.part)}</th>` : ''}${
      avecReperes ? `<th class="rendu-cr-repere">${texteCarte(L.repere)}</th>` : ''}${reelEtPrevu ? `<th>${texteCarte(L.reel)}</th><th data-prevu>${
        texteCarte(L.prevu)}</th>` : ''}</tr></thead><tbody>${rows}</tbody></table></div>`;
  }
  return { html: tete + corps, sc, vue };
}

function renderCompteResultat(el, d, key, grand = false) {
  if (carteSansRendu(el, d)) return;
  if (!Array.isArray(d.mois) || !d.mois.length) {
    el.innerHTML = videCarte(d, 'Aucun mois à montrer.') + noteCarte(d);
    return;
  }
  // L'état gardé ne vaut que pour la même carte : le panneau réutilise son
  // corps d'un KPI à l'autre.
  const lu = ETATS_DES_COMPTES.get(el);
  const garde = lu && lu.key === key ? lu : {};
  const etat = { scenario: garde.scenario !== undefined ? garde.scenario : d.scenario_defaut,
    vue: garde.vue !== undefined ? garde.vue : d.vue_defaut, grand };
  const { html, sc, vue } = htmlCompte(d, etat);
  ETATS_DES_COMPTES.set(el, { key, scenario: sc, vue });
  el.innerHTML = html + noteCarte(d);
  // Un seul écouteur, réaffecté à chaque rendu : rien ne s'empile.
  el.onclick = (e) => {
    const cible = e && e.target && typeof e.target.closest === 'function' ? e.target : null;
    const b = cible && (cible.closest('[data-cr-vue]') || cible.closest('[data-cr-scenario]'));
    if (!b) return;
    const choisi = Object.assign({}, ETATS_DES_COMPTES.get(el));
    if (b.getAttribute('data-cr-vue') !== null) choisi.vue = b.getAttribute('data-cr-vue');
    if (b.getAttribute('data-cr-scenario') !== null) choisi.scenario = b.getAttribute('data-cr-scenario');
    ETATS_DES_COMPTES.set(el, choisi);
    renderCompteResultat(el, d, key, grand);
    // Le redessin remplace le bouton activé : le focus du clavier retombait
    // sur la page. Il revient au bouton qui porte le même choix.
    const attr = b.getAttribute('data-cr-vue') !== null ? 'data-cr-vue' : 'data-cr-scenario';
    const meme = el.querySelector(`[${attr}="${b.getAttribute(attr)}"]`);
    if (meme && typeof meme.focus === 'function') meme.focus();
  };
  /* Une charge mensuelle suit la période : la carte se redessine, sans
     requête — tant qu'elle est encore là : un autre rendu posé depuis dans
     le même élément (le panneau passé à un autre KPI) ne se fait pas
     écraser. */
  if (d.periode === true && typeof periodeAbonner === 'function') {
    periodeAbonner(el, () => {
      if (String(el.innerHTML).indexOf('rendu-cr-tete') >= 0) renderCompteResultat(el, d, key, grand);
    });
  }
}

/* L'enregistrement, avec la largeur de chaque type. `depliee: 'rendu'` :
   une carte qui porte sa valeur canonique (`value`) sans s'y réduire
   s'ouvre en entier. Une instance qui garde un type du même nom (chargé
   après) le remplace : c'est voulu, le temps de sa migration. */
registerCard('jauge', renderJauge, { largeur: 3 });
registerCard('cascade', renderCascade, { largeur: 6, depliee: 'rendu' });
registerCard('chaleur', (el, d) => renderChaleur(el, d), { largeur: 12, depliee: 'rendu' });
registerCard('classement', (el, d) => renderClassement(el, d), { largeur: 6, depliee: 'rendu' });
registerCard('compte_resultat', renderCompteResultat, { largeur: 12, depliee: 'rendu' });

/* ═══════════════════════════════════════════════════════════════════════
   LE TABLEAU MENSUEL (type « mensuel ») — un tableau qui suit la période

   Des valeurs par mois et des colonnes qui disent comment les lire et
   comment les AGRÉGER sur la période choisie : la carte ne montre que les
   mois de la période (core.js : periodeBornes) et recalcule sa ligne
   TOTAL — une somme se somme, une moyenne se moyenne, un RATIO se calcule
   sur les sommes (jamais en moyenne de ratios), un solde se lit au dernier
   mois connu, que le TOTAL nomme quand ce n'est pas le dernier de la
   période. Le serveur n'est pas rappelé : la charge porte tous ses mois. Une
   période qui déborde ces mois (plus longue que l'historique, en partie à
   venir) : le TOTAL nomme ceux qu'il couvre, du premier mois porté au
   dernier (`periodeCouverture`, la règle de la note et du MCP).

     {"periode": true, "mois": ["AAAA-MM", …],
      "valeurs": {"<cle>": [une valeur par mois, alignée sur `mois`]},
      "colonnes": [{"titre": "…", "cle": "<cle>", "agregat": "somme"},
                   {"titre": "…", "num": "<cle>", "den": "<cle>", "facteur": 100,
                    "agregat": "ratio", "format": "pct"},
                   {"titre": "…", "cle": "<cle>", "agregat": "moyenne" | "dernier",
                    "decimales": 1, "unite": "…"}],
      "prevus": ["AAAA-MM", …],     // mois lus dans une prévision : « (prév.) »
      "phases": {"AAAA-MM": "prevision"},   // la même convention que les graphiques
      "transpose": false,           // vrai : les mois en colonnes (des flux)
      "ordre": "desc" | "asc", "total": "Total de la période", "titre_mois": "Mois",
      "note": "…"}

   Aucun mot du métier ici : les titres, le libellé du total et la note
   viennent du payload, et s'échappent. Le rendu final est celui des
   tableaux du core (renderTable) : la ligne TOTAL y reste épinglée. */
/* Une valeur INCONNUE (absente, vide, non numérique) n'est jamais un zéro :
   un mois dont la source arrive en retard se dit « — », et ne pèse sur
   aucun total — la règle de toutes les cartes (`nombreCarte`). */

function mensuelValeur(c, d, i) {
  const v = d.valeurs || {};
  if (c.num) {
    // Un ratio n'a de valeur que si son numérateur ET son dénominateur sont
    // connus : un numérateur manquant n'est pas un taux de 0 %.
    const num = nombreCarte((v[c.num] || [])[i]);
    const den = nombreCarte((v[c.den] || [])[i]);
    return num !== null && den ? num / den * (c.facteur || 1) : null;
  }
  return nombreCarte((v[c.cle] || [])[i]);
}

function mensuelAgreger(c, d, idx) {
  const v = d.valeurs || {};
  const agregat = c.agregat || (c.num ? 'ratio' : 'somme');
  if (agregat === 'ratio' && c.num) {
    // Le ratio des SOMMES, sur les seuls mois où les deux termes sont
    // connus : un mois sans numérateur ne compte ni en haut ni en bas —
    // sinon son dénominateur, sommé seul, ferait baisser le taux.
    let num = 0;
    let den = 0;
    for (const i of idx) {
      const n = nombreCarte((v[c.num] || [])[i]);
      const q = nombreCarte((v[c.den] || [])[i]);
      if (n === null || q === null) continue;
      num += n;
      den += q;
    }
    return den ? num / den * (c.facteur || 1) : null;
  }
  const xs = idx.map((i) => mensuelValeur(c, d, i)).filter((x) => x !== null);
  // Une somme sans aucune valeur connue sur la période n'est pas 0 : « — ».
  if (agregat === 'somme' && c.cle) return xs.length ? xs.reduce((s, x) => s + x, 0) : null;
  if (agregat === 'moyenne') return xs.length ? xs.reduce((s, x) => s + x, 0) / xs.length : null;
  // Un SOLDE se lit à la fin de la période : la dernière valeur connue
  // (`mensuelDernier` dit de quel mois, quand ce n'est pas le dernier).
  if (agregat === 'dernier') {
    const j = mensuelDernier(c, d, idx);
    return j === null ? null : mensuelValeur(c, d, idx[j]);
  }
  return null;
}

// La place, dans `idx`, du dernier mois dont la colonne est connue — ou null.
function mensuelDernier(c, d, idx) {
  for (let j = idx.length - 1; j >= 0; j--) if (mensuelValeur(c, d, idx[j]) !== null) return j;
  return null;
}

/* Arrondie à `decimales` (une au défaut d'un %, zéro sinon), suivie de son
   unité : un nombre, ou du TEXTE que le tableau échappe. Des décimales
   DÉCLARÉES se tiennent : `fmt`, le format commun des cellules, n'en garde
   aucune au-delà de mille et deux au plus en dessous. */
function mensuelCellule(x, c) {
  if (x === null || x === undefined || !Number.isFinite(x)) return null;
  const declarees = Number.isInteger(c.decimales) && c.decimales >= 0 && c.decimales <= 6;
  const dec = declarees ? c.decimales : (c.format === 'pct' ? 1 : 0);
  const n = Math.round(x * 10 ** dec) / 10 ** dec;
  const texte = declarees
    ? n.toLocaleString('fr-FR', { minimumFractionDigits: dec, maximumFractionDigits: dec }) : null;
  const unite = c.format === 'pct' ? '%' : (typeof c.unite === 'string' ? c.unite : '');
  if (unite) return `${texte === null ? fmt(n) : texte} ${unite}`;
  return texte === null ? n : texte;
}

function renderMensuel(el, d, key) {
  const mois = Array.isArray(d.mois) ? d.mois : [];
  // `periode: true` : le tableau suit la période (le cockpit le redessine
  // quand elle change) ; sans, il montre tous ses mois.
  const b = d.periode === true && typeof periodeBornes === 'function' ? periodeBornes() : null;
  const dans = (m) => !b || periodeDans(m, b);
  const idx = mois.map((m, i) => (dans(m) ? i : -1)).filter((i) => i >= 0);
  if (!idx.length) {
    el.innerHTML = '<div class="periode-vide">Aucun mois de ce tableau dans la période choisie.</div>';
    return;
  }
  // Les mois prévus : la convention de toutes les cartes (`indicesPrevus` :
  // `prevus`, ou `phases` où seul « prevision » l'est), et le même mot que
  // les graphiques, « (prév.) ».
  const ixPrevus = typeof indicesPrevus === 'function' ? indicesPrevus(d, mois.length)
    : new Set(mois.map((m, i) => (Array.isArray(d.prevus) && d.prevus.includes(m) ? i : -1)).filter((i) => i >= 0));
  const prevus = new Set([...ixPrevus].map((i) => mois[i]));
  const court = typeof periodeMoisCourt === 'function' ? periodeMoisCourt : (m) => String(m);
  // Ce que ce tableau passe à renderTable est du TEXTE, que le rendu
  // échappe ; ses deux mentions (« (prév.) », le mois d'un solde) sont du
  // HTML à lui, qu'il déclare (`{html}`) en y échappant ce qu'il y met — à
  // côté du texte de la cellule (`text`), que lit le filtre d'un anneau.
  const libMois = (m) => (prevus.has(m)
    ? { html: `${texteHtml(court(m))} <small class="mensuel-prevu">(prév.)</small>`, text: court(m) } : court(m));
  const cols = (Array.isArray(d.colonnes) ? d.colonnes : []).filter((c) => c && typeof c === 'object');
  const nPrevus = idx.filter((i) => prevus.has(mois[i])).length;
  // La cellule du TOTAL d'une colonne : un solde lu avant le dernier mois de
  // la période (le relevé du mois n'est pas arrivé) dit de quel mois il est
  // — sinon il passerait pour le solde de fin de période.
  const celluleTotal = (c) => {
    const x = mensuelCellule(mensuelAgreger(c, d, idx), c);
    const agregat = c.agregat || (c.num ? 'ratio' : 'somme');
    const j = agregat === 'dernier' && x !== null ? mensuelDernier(c, d, idx) : null;
    if (j === null || j === idx.length - 1) return x;
    const lu = typeof x === 'number' ? fmt(x) : x;
    return { html: `${texteHtml(lu)} <small class="mensuel-lu">(${texteHtml(court(mois[idx[j]]))})</small>`, text: lu };
  };
  /* Le libellé du TOTAL dit ce qu'il somme. La période peut déborder les
     mois du tableau — un historique plus court qu'elle (« Depuis le début de
     l'activité », « Choisir les mois »), une année ou un exercice en partie à
     venir : le total nomme alors ses mois, sur ceux de la période (« Total
     sur 8 des 12 mois (…) ») — « Total de la période » mentirait. */
  const libelle = typeof d.total === 'string' && d.total ? d.total : null;
  const dont = nPrevus ? `dont ${nPrevus} mois prévu${nPrevus > 1 ? 's' : ''}` : '';
  const couverture = b && typeof periodeCouverture === 'function' ? periodeCouverture(d, b) : null;
  let total;
  if (couverture) {
    const plage = couverture.premier === couverture.dernier ? court(couverture.premier)
      : `${court(couverture.premier)} → ${court(couverture.dernier)}`;
    const quoi = `${couverture.n} des ${couverture.N} mois (${[plage, dont].filter(Boolean).join(', ')})`;
    total = libelle ? `${libelle} — ${quoi}` : `Total sur ${quoi}`;
  } else {
    total = (libelle || 'Total de la période') + (dont ? ` (${dont})` : '');
  }
  const titre = (c) => (c.titre === undefined || c.titre === null ? '' : String(c.titre));
  let table;
  if (d.transpose) {
    const ordre = d.ordre === 'desc' ? [...idx].reverse() : idx;
    table = {
      columns: [String(d.titre_mois || ''), ...ordre.map((i) => libMois(mois[i])), total],
      rows: cols.map((c) => [titre(c), ...ordre.map((i) => mensuelCellule(mensuelValeur(c, d, i), c)),
        celluleTotal(c)]),
      page_size: 0,
    };
  } else {
    const ordre = d.ordre === 'asc' ? idx : [...idx].reverse();
    // La ligne du total se DÉCLARE épinglée (`total_epingle`) : son libellé
    // reste celui de la charge, sans le préfixe « TOTAL » de la convention
    // d'avant, qui le redoublait à l'écran.
    table = {
      columns: [String(d.titre_mois || 'Mois'), ...cols.map(titre)],
      rows: [[total, ...cols.map(celluleTotal)],
        ...ordre.map((i) => [libMois(mois[i]), ...cols.map((c) => mensuelCellule(mensuelValeur(c, d, i), c))])],
      page_size: 0, total_epingle: true,
    };
  }
  renderTable(el, table, key);
  if (d.note) el.insertAdjacentHTML('beforeend', `<div class="chart-note">${phraseHtml(d.note)}</div>`);
}

registerCard('mensuel', (el, d, key) => renderMensuel(el, d, key), { largeur: 12 });
