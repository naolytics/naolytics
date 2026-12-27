/* Les réglages du front de CETTE instance — les « coutures » du core.

   Le front vient de core/web (managé) : core.js déclare ces variables, ce
   fichier leur donne leur valeur, puis appelle init() — en DERNIER. Aucune
   couleur ici : les jetons vivent dans web/instance.css.

   Ce que l'agent change :
   - MAIN_SYNC_KEY : la source dont la date de synchro s'affiche — la même
     que `freshness_source` de .doctrine.json. `demo` en démonstration (la
     date de construction de la base), le nom de la source critique quand
     la première source arrive (étape 3 de l'installation) ;
   - HEALTH_DETAIL_TAB : l'onglet qui détaille la santé des données, quand
     il existe. */

MAIN_SYNC_KEY = 'demo';
HEALTH_DETAIL_TAB = null;

/* Le monogramme de la marque : la première lettre du nom de l'entreprise —
   tant que le logo du client n'est pas posé (`python3 -m core.marque_core
   poser <image>` remplace le monogramme par l'image). */
(() => {
  const nom = document.querySelector('header .brand h1');
  const logo = document.querySelector('header .brand .logo');
  const lettre = (nom?.textContent || '').trim().charAt(0);
  if (logo && logo.tagName !== 'IMG' && lettre) logo.textContent = lettre.toUpperCase();
})();

init();
