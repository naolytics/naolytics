/* L'apparence choisie, posée AVANT le premier rendu (MANAGED par doctrine-core).

   Chargé dans le <head> de la coquille, avant les feuilles de style — le
   gabarit index.html le référence, et le serveur l'ajoute à une coquille
   qui ne le fait pas. Sans lui, la page s'afficherait un instant dans
   l'autre thème avant que core.js, en fin de page, ne pose le choix.

   Le choix vit dans le stockage du navigateur, sous `doctrine.theme` :
   'light' ou 'dark' ; rien (ou toute autre valeur), c'est le système
   (Auto). Il se fait dans le menu du compte (core.js, « L'APPARENCE »),
   qui garde la même clé et les mêmes valeurs. Un stockage refusé
   (navigation privée) laisse le système : rien ne casse. Aucune couleur
   ici : les jetons des deux thèmes vivent dans web/instance.css. */
(function () {
  try {
    var t = window.localStorage ? window.localStorage.getItem('doctrine.theme') : null;
    if (t === 'light' || t === 'dark') document.documentElement.setAttribute('data-theme', t);
  } catch (e) { /* stockage refusé : l'apparence du système */ }
})();
