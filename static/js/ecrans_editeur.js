// ecrans_editeur.js - Editeur d'un ecran personnalise, dans la page "Mes ecrans".
//
//   EcransEditeur.ouvrir(ecran, hote)     hote : voir mes_ecrans.js
//   EcransEditeur.reprendre(hote)         rouvre un travail mis de cote avant une reconnexion
//   EcransEditeur.options[bloc] = function (conteneur, pose, changer) {}
//     reglages propres a un bloc : remplit `conteneur` quand ce bloc est choisi.
//     pose : { bloc, x, y, w, h, options }, a ne pas modifier ; changer(options)
//     remplace ses options. Sans entree ici, rien ne s'affiche et les options
//     enregistrees repartent telles quelles.
//
// L'apercu est celui de l'ecran affiche (EcransMoteur.creerApercu) a sa taille
// d'origine, reduit par transform : memes proportions, memes coupures de listes.
// Le placement vient d'EcransGrille, qui refuse ce que le serveur refuserait.
// Rien n'est enregistre sans le bouton. Donnees posees par textContent seulement.
(function () {
  "use strict";

  var enNode = typeof module === "object" && module.exports;

  // ------------------------------------------------------------------
  // Comparaisons (fonctions pures)
  // ------------------------------------------------------------------

  // Contenu d'un ecran ; l'ordre des blocs ne compte pas
  function cle(e) {
    return JSON.stringify([e.nom.trim(), e.grille, e.blocs.map(function (b) {
      return JSON.stringify([b.bloc, b.x, b.y, b.w, b.h, b.options]);
    }).sort()]);
  }

  // Apres un refus pour version depassee : ce qu'est devenu l'ecran sur le serveur
  function comparer(serveur, reference, envoye) {
    if (!serveur) return "supprime";
    if (cle(serveur) === cle(envoye)) return "enregistre";     // seule la reponse s'etait perdue
    return cle(serveur) === cle(reference) ? "intact" : "modifie";
  }

  if (enNode) {
    module.exports = { cle: cle, comparer: comparer };
    return;
  }

  // ------------------------------------------------------------------

  var G = window.EcransGrille;
  var O = window.EcransBlocs.outils;
  var el = O.el;
  var INFOS = window.__ecranBlocs;         // tous les blocs, meme ceux dont le droit a ete retire
  // Taille d'origine de l'apercu et de son texte (--base, ecrans.css)
  var FORMATS = {
    tele: { l: 1920, h: 1080, base: 24 },
    ordinateur: { l: 1440, h: 900, base: 14.4 },
    petit: { l: 1024, h: 600, base: 22 }
  };
  var ETROIT = window.matchMedia("(max-width: 820px)");       // comme ecrans.css
  var SEUIL_PX = 5;                        // en dessous, on choisit le bloc sans le deplacer
  var BROUILLON = "cockpit-ecran-brouillon";
  var AIDE = "Cliquez sur un bloc de la liste pour l'ajouter, puis faites-le glisser pour le placer.";
  var DIRECTIONS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

  function $(id) { return document.getElementById(id); }
  var page = $("ecr-editeur");
  var champNom = $("ecr-ed-nom");
  var question = $("ecr-question");
  var scene = $("ecr-scene");
  var options = {};

  var hote = null;
  var ecran = null;          // travail en cours ; null : editeur ferme
  var reference = null;      // dernier contenu connu du serveur
  var version = 0;           // celle de `reference`, et non celle de la liste
  var choisi = null;         // id du bloc choisi
  var reglages = null;       // id du bloc dont les reglages sont affiches
  var envoi = false;
  var geste = null;
  var echelle = 1;

  function copie(x) { return JSON.parse(JSON.stringify(x)); }
  function petit() { return ecran.type === "petit"; }
  function pose(id) { return G.trouver(ecran.blocs, id); }
  function nomme(id) { return "« " + INFOS[id].label + " »"; }
  function noms(ids) { return ids.map(nomme).join(", "); }
  function modifie() { return ecran !== null && cle(ecran) !== cle(reference); }
  function autorise(id) { return Boolean(hote.etat.catalogue[id]); }

  function dire(texte, alerte) {
    var n = $("ecr-ed-message");
    n.textContent = texte;
    n.classList.toggle("ecr-ed-alerte", Boolean(alerte));
  }

  // ------------------------------------------------------------------
  // Apercu
  // ------------------------------------------------------------------

  var titre = el("div", "ecran-nom");
  var grille = el("div", "ecran-grille");
  var dalle = el("div", "ecran", el("div", "ecran-tete", titre), grille);
  var cible = el("div", "ecr-cible");
  scene.append(dalle);

  var apercu = window.EcransMoteur.creerApercu(grille, INFOS, function (code) {
    $("ecr-ed-panne").textContent = !code ? "" : "L'aperçu ne reçoit plus de données : " +
      (code === "reseau" ? "Cockpit ne répond pas. Nouvel essai automatique." : "votre session a expiré, ou votre accès a été retiré.");
  });

  function mettreALEchelle() {
    if (!ecran) return;
    var f = FORMATS[ecran.type];
    var zone = scene.parentElement;
    echelle = Math.min(zone.clientWidth / f.l, ETROIT.matches ? Infinity : zone.clientHeight / f.h);
    dalle.className = "ecran ecran-" + ecran.type;
    dalle.style.width = f.l + "px";
    dalle.style.height = f.h + "px";
    dalle.style.setProperty("--base", f.base + "px");
    dalle.style.setProperty("--e", echelle);
    dalle.style.transform = "scale(" + echelle + ")";
    scene.style.width = f.l * echelle + "px";
    scene.style.height = f.h * echelle + "px";
  }

  function boutonIcone(classe, icone, nom) {
    var b = el("button", classe, O.icone(icone));
    b.type = "button";
    b.setAttribute("aria-label", nom);
    b.title = nom;
    return b;
  }

  // Prise (tout le bloc), retrait et poignee de taille, poses une fois par noeud
  function equiper(id) {
    var noeud = apercu.noeud(id);
    if (noeud.querySelector(".ecr-prise")) return;
    var prise = el("button", "ecr-prise");
    prise.type = "button";
    prise.setAttribute("aria-describedby", "ecr-ed-clavier");
    prise.addEventListener("focus", function () { choisir(id); });
    prise.addEventListener("click", function () { choisir(id); });
    prise.addEventListener("keydown", function (e) { auClavier(e, id); });
    suivre(prise, id, false);
    var retirer = boutonIcone("ecr-retirer", "close", "Retirer " + INFOS[id].label);
    retirer.addEventListener("click", function () { enlever(id); });
    noeud.append(prise, retirer);
    if (petit()) return;
    // Au clavier : Maj + fleches sur la prise, ou les boutons du panneau
    var poignee = el("span", "ecr-poignee", O.icone("open_in_full"));
    poignee.title = "Tirer pour changer la taille";
    suivre(poignee, id, true);
    noeud.append(poignee);
  }

  // ------------------------------------------------------------------
  // Affichage de l'editeur
  // ------------------------------------------------------------------

  function position(b) {
    return "colonne " + (b.x + 1) + ", ligne " + (b.y + 1) + (petit() ? "" : ", " + b.w + " cases sur " + b.h);
  }

  function rafraichir() {
    if (choisi && !pose(choisi)) choisi = null;
    apercu.montrer(ecran);
    ecran.blocs.forEach(function (b) {
      equiper(b.bloc);
      var noeud = apercu.noeud(b.bloc);
      noeud.classList.toggle("ecr-choisi", b.bloc === choisi);
      noeud.classList.toggle("ecr-sans-droit", !autorise(b.bloc));
      var prise = noeud.querySelector(".ecr-prise");
      prise.setAttribute("aria-label", INFOS[b.bloc].label + (autorise(b.bloc) ? "" : ", accès retiré") + ", " + position(b));
      prise.setAttribute("aria-pressed", String(b.bloc === choisi));
    });
    $("ecr-ed-vide").hidden = ecran.blocs.length > 0;
    dessinerCatalogue();
    dessinerPanneau();
    majEtat();
  }

  function dessinerCatalogue() {
    Array.prototype.forEach.call($("ecr-catalogue").children, function (li) {
      var b = li.firstElementChild;
      var place = Boolean(pose(b.dataset.bloc));
      b.classList.toggle("ecr-pose", place);
      b.lastElementChild.textContent = place ? "Sur l'écran" : "Ajouter";
    });
  }

  function construireCatalogue() {
    $("ecr-catalogue").replaceChildren.apply($("ecr-catalogue"), Object.keys(hote.etat.catalogue).map(function (id) {
      var b = el("button", "ecr-article", O.icone(INFOS[id].icone), el("span", "", INFOS[id].label), el("span", "ecr-article-etat"));
      b.type = "button";
      b.dataset.bloc = id;
      b.addEventListener("click", function () { ajouter(id); });
      return el("li", "", b);
    }));
  }

  function dessinerPanneau() {
    var b = choisi && pose(choisi);
    $("ecr-panneau").hidden = !b;
    $("ecr-panneau-droit").hidden = !b || autorise(choisi);
    if (b) {
      $("ecr-panneau-nom").textContent = INFOS[choisi].label;
      $("ecr-panneau-position").textContent = position(b);
      $("ecr-panneau-taille").hidden = petit();
    }
    if (reglages === choisi) return;       // un reglage en cours de saisie garde le focus
    reglages = choisi;
    var id = choisi;
    var zone = $("ecr-panneau-options");
    zone.replaceChildren();
    if (id && options[id]) {
      options[id](zone, b, function (nouvelles) {
        ecran.blocs = ecran.blocs.map(function (p) {
          return p.bloc === id ? Object.assign({}, p, { options: nouvelles }) : p;
        });
        rafraichir();
      });
    }
  }

  function majEtat() {
    var change = modifie();
    $("ecr-ed-etat").textContent = envoi ? "Enregistrement..." : change ? "Changements non enregistrés" : "Tout est enregistré";
    $("ecr-ed-etat").classList.toggle("ecr-ed-change", change && !envoi);
    $("ecr-ed-enregistrer").disabled = envoi;
    titre.textContent = ecran.nom;
  }

  // ------------------------------------------------------------------
  // Actions, communes a la souris, au doigt et au clavier
  // ------------------------------------------------------------------

  function choisir(id) {
    if (choisi === id) return;
    choisi = id;
    rafraichir();
  }

  function appliquer(blocs, texte) {
    ecran.blocs = blocs;
    rafraichir();
    dire(texte);
  }

  function ajouter(id) {
    choisi = id;
    if (pose(id)) {
      rafraichir();
      dire(nomme(id) + " est déjà sur l'écran. Un bloc n'y figure qu'une fois.");
      return;
    }
    var w = petit() ? 1 : INFOS[id].min_w;
    var h = petit() ? 1 : INFOS[id].min_h;
    var p = G.placeLibre(ecran.blocs, ecran.grille, w, h);
    if (!p) {
      choisi = null;
      rafraichir();
      dire(petit()
        ? "Toutes les cases sont prises. Retirez un instrument, ou choisissez une grille plus grande."
        : "Pas assez de place pour " + nomme(id) + " : il lui faut " + w + " cases sur " + h +
          " d'un seul tenant. Réduisez, déplacez ou retirez un bloc.", true);
      return;
    }
    appliquer(ecran.blocs.concat({ bloc: id, x: p.x, y: p.y, w: w, h: h, options: {} }), nomme(id) + " est ajouté.");
  }

  function enlever(id) {
    var droit = autorise(id);
    var dansLeBloc = apercu.noeud(id).contains(document.activeElement);
    var panneau = $("ecr-panneau").contains(document.activeElement);
    appliquer(ecran.blocs.filter(function (b) { return b.bloc !== id; }), nomme(id) + " est retiré.");
    if (!dansLeBloc && !panneau) return;
    // Le bouton utilise a disparu
    var suite = droit ? $("ecr-catalogue").querySelector('[data-bloc="' + id + '"]') : grille.querySelector(".ecr-prise");
    (suite || $("ecr-ed-enregistrer")).focus({ preventScroll: true });
  }

  function bouger(id, d) {
    var b = pose(id);
    var x = b.x + d[0], y = b.y + d[1];
    var dims = G.dimensions(ecran.grille);
    if (x < 0 || y < 0 || x + b.w > dims.colonnes || y + b.h > dims.lignes) {
      return dire(nomme(id) + " touche déjà le bord de l'écran.", true);
    }
    var apres = petit() ? G.echanger(ecran.blocs, id, x, y) : G.pousser(ecran.blocs, id, d[0], d[1], ecran.grille);
    if (apres === ecran.blocs) return dire("Pas de place libre de ce côté pour " + nomme(id) + ".", true);
    appliquer(apres, nomme(id) + " : " + position(G.trouver(apres, id)) + ".");
  }

  function tailler(id, d) {
    if (petit()) return dire("Sur un petit afficheur, chaque instrument occupe une case.", true);
    var b = pose(id);
    var refus = refusTaille(id, b.w + d[0], b.h + d[1]);
    if (refus) return dire(refus, true);
    var apres = G.redimensionner(ecran.blocs, id, b.w + d[0], b.h + d[1], ecran.grille, INFOS[id]);
    appliquer(apres, nomme(id) + " : " + position(G.trouver(apres, id)) + ".");
  }

  // Pourquoi cette taille est impossible, ou null
  function refusTaille(id, w, h) {
    var b = pose(id);
    var dims = G.dimensions(ecran.grille);
    if (w < INFOS[id].min_w || h < INFOS[id].min_h) return nomme(id) + " ne serait plus lisible en plus petit.";
    if (b.x + w > dims.colonnes || b.y + h > dims.lignes) return nomme(id) + " touche déjà le bord de l'écran.";
    var genants = G.genants(ecran.blocs, id, { x: b.x, y: b.y, w: w, h: h });
    return genants.length ? nomme(id) + " ne peut pas grandir davantage : " + noms(genants) + " occupe déjà la place." : null;
  }

  function auClavier(e, id) {
    if (e.key === "Escape" && geste) return finirGeste(false);
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    var d = DIRECTIONS[e.key];
    if (d) (e.shiftKey ? tailler : bouger)(id, d);
    else if (e.key === "Delete" || e.key === "Backspace") enlever(id);
    else return;
    e.preventDefault();
  }

  function changerGrille(voulue) {
    var apres = G.changerGrille(ecran.blocs, voulue);
    if (!apres) {
      var d = G.dimensions(voulue);
      var cases = d.colonnes * d.lignes;
      var trop = ecran.blocs.length - cases;
      dire("Cette grille n'a que " + cases + (cases > 1 ? " cases" : " case") + " pour vos " + ecran.blocs.length +
        " instruments. Retirez-en " + trop + ", puis choisissez-la de nouveau.", true);
      cocherGrille();
      return;
    }
    var deplaces = apres.filter(function (b, i) { return b !== ecran.blocs[i]; });
    ecran.grille = voulue;
    appliquer(apres, deplaces.length ? "Grille changée. Déplacé pour tenir : " +
      noms(deplaces.map(function (b) { return b.bloc; })) + "." : "Grille changée.");
  }

  function cocherGrille() {
    Array.prototype.forEach.call(document.getElementsByName("ed-grille"), function (r) { r.checked = r.value === ecran.grille; });
  }

  // ------------------------------------------------------------------
  // Glisser : deplacer par la prise, changer la taille par la poignee
  // ------------------------------------------------------------------

  function suivre(source, id, taille) {
    source.addEventListener("pointerdown", function (e) {
      if (!e.isPrimary || e.button !== 0 || geste) return;
      if (taille) e.preventDefault();
      choisir(id);
      geste = { id: id, taille: taille, x: e.clientX, y: e.clientY, actif: false, apres: null, refus: null, source: source, pointeur: e.pointerId };
      source.setPointerCapture(e.pointerId);
    });
    source.addEventListener("pointermove", function (e) { if (geste && geste.source === source && e.isPrimary) avancer(e); });
    source.addEventListener("pointerup", function (e) { if (geste && geste.source === source && e.isPrimary) finirGeste(true); });
    source.addEventListener("pointercancel", function () { if (geste && geste.source === source) finirGeste(false); });
  }

  function borner(v, min, max) { return Math.max(min, Math.min(max, v)); }

  function avancer(e) {
    var dx = e.clientX - geste.x, dy = e.clientY - geste.y;
    if (!geste.actif && Math.max(Math.abs(dx), Math.abs(dy)) < SEUIL_PX) return;
    var b = pose(geste.id);
    var noeud = apercu.noeud(geste.id);
    var dims = G.dimensions(ecran.grille);
    var cadre = grille.getBoundingClientRect();
    var cx = Math.round(dx / (cadre.width / dims.colonnes));
    var cy = Math.round(dy / (cadre.height / dims.lignes));
    if (!geste.actif) {
      geste.actif = true;
      noeud.classList.add("ecr-en-main");
      grille.append(cible);
    }
    var place;
    if (geste.taille) {
      // La cible reste a la derniere taille possible
      var w = borner(b.w + cx, INFOS[b.bloc].min_w, dims.colonnes - b.x);
      var h = borner(b.h + cy, INFOS[b.bloc].min_h, dims.lignes - b.y);
      geste.refus = refusTaille(b.bloc, w, h);
      if (!geste.refus) geste.apres = G.redimensionner(ecran.blocs, b.bloc, w, h, ecran.grille, INFOS[b.bloc]);
      place = G.trouver(geste.apres || ecran.blocs, b.bloc);
    } else {
      noeud.style.transform = "translate(" + dx / echelle + "px, " + dy / echelle + "px)";
      place = { x: borner(b.x + cx, 0, dims.colonnes - b.w), y: borner(b.y + cy, 0, dims.lignes - b.h), w: b.w, h: b.h };
      var genants = petit() ? [] : G.genants(ecran.blocs, b.bloc, place);
      geste.refus = genants.length ? "Pas de place ici pour " + nomme(b.bloc) + " : " + noms(genants) + " occupe déjà cet endroit." : null;
      geste.apres = petit() ? G.echanger(ecran.blocs, b.bloc, place.x, place.y)
        : G.deplacer(ecran.blocs, b.bloc, place.x, place.y, ecran.grille);
    }
    cible.style.gridColumn = (place.x + 1) + " / span " + place.w;
    cible.style.gridRow = (place.y + 1) + " / span " + place.h;
    cible.classList.toggle("ecr-refuse", Boolean(geste.refus) && !geste.taille);
  }

  function finirGeste(valider) {
    var g = geste;
    geste = null;
    if (g.source.hasPointerCapture(g.pointeur)) g.source.releasePointerCapture(g.pointeur);
    if (!g.actif) return;
    var noeud = apercu.noeud(g.id);
    noeud.style.transform = "";
    noeud.classList.remove("ecr-en-main");
    cible.remove();
    if (!valider) return dire("Geste annulé.");
    if (g.apres && g.apres !== ecran.blocs) appliquer(g.apres, nomme(g.id) + " : " + position(G.trouver(g.apres, g.id)) + ".");
    if (g.refus) dire(g.refus, true);
  }

  // ------------------------------------------------------------------
  // Questions : [valeur, texte, classe]. Rend la valeur choisie, "" pour Echap
  // ------------------------------------------------------------------

  function demander(titreQuestion, texte, choix) {
    $("ecr-question-titre").textContent = titreQuestion;
    $("ecr-question-texte").textContent = texte;
    $("ecr-question-choix").replaceChildren.apply($("ecr-question-choix"), choix.map(function (c) {
      var b = el("button", "ecr-btn " + (c[2] || ""), c[1]);
      b.value = c[0];
      return b;
    }));
    question.returnValue = "";
    question.showModal();
    return new Promise(function (repondre) {
      question.addEventListener("close", function () { repondre(question.returnValue); }, { once: true });
    });
  }

  // ------------------------------------------------------------------
  // Enregistrer : rend true si le travail est enregistre
  // ------------------------------------------------------------------

  function finEnvoi() {
    envoi = false;
    majEtat();
  }

  function refuserNom() {
    champNom.setAttribute("aria-invalid", "true");
    champNom.focus();
    dire(hote.message("nom_invalide"), true);
    return false;
  }

  function enregistrer() {
    if (envoi) return Promise.resolve(false);
    if (!ecran.nom.trim()) return Promise.resolve(refuserNom());
    if (!modifie()) {
      dire("Tout est déjà enregistré.");
      return Promise.resolve(true);
    }
    var envoye = copie(ecran);
    envoi = true;
    majEtat();
    dire("Enregistrement en cours.");
    return hote.appeler("PUT", "/api/ecrans/" + encodeURIComponent(ecran.id),
      { version: version, nom: ecran.nom.trim(), grille: ecran.grille, blocs: ecran.blocs }).then(function (d) {
      hote.etat.version = d.version;
      hote.etat.ecrans = hote.etat.ecrans.map(function (e) { return e.id === d.ecran.id ? d.ecran : e; });
      return reussi(d.ecran, envoye);
    }, function (code) { return echouer(code, envoye); });
  }

  function reussi(enregistre, envoye) {
    version = hote.etat.version;
    reference = copie(enregistre);
    if (cle(ecran) === cle(envoye)) {           // sinon : change pendant l'envoi, a garder
      ecran = copie(enregistre);
      champNom.value = ecran.nom;
    }
    finEnvoi();
    dire("Enregistré. Si cet écran est déjà affiché quelque part, il se met à jour en une minute environ.");
    return true;
  }

  function echouer(code, envoye) {
    if (code === "version_perimee" || code === "ecran_inconnu" || code === "bloc_non_autorise") {
      return hote.charger().then(function (relue) {
        if (relue) {
          construireCatalogue();
          rafraichir();
          return code === "bloc_non_autorise" ? expliquerDroit() : resoudre(envoye);
        }
        finEnvoi();
        dire((code === "bloc_non_autorise" ? hote.message(code) : "Vos écrans ont changé dans un autre onglet.") +
          " Cockpit n'a pas pu les relire : recommencez dans un instant. Votre travail reste affiché.", true);
        return false;
      });
    }
    finEnvoi();
    if (code === "nom_invalide") return refuserNom();
    dire(code === "session" ? "Votre session a expiré, rien n'est enregistré. Reconnectez-vous : vous retrouverez votre travail ici."
      // La reponse a pu se perdre apres l'ecriture : resoudre() le verra au prochain essai
      : code === "reseau" ? "Cockpit ne répond pas : l'enregistrement n'est pas confirmé. Votre travail reste affiché, recommencez dans un instant."
      : hote.message(code) + " Rien n'est enregistré, votre travail reste affiché.", true);
    return false;
  }

  function surLeServeur() {
    return hote.etat.ecrans.filter(function (e) { return e.id === ecran.id; })[0];
  }

  // Droit retire depuis l'ouverture, sur un bloc pas encore enregistre
  function expliquerDroit() {
    finEnvoi();
    var serveur = surLeServeur();
    var fautifs = ecran.blocs.map(function (b) { return b.bloc; }).filter(function (id) {
      return !autorise(id) && !(serveur && G.trouver(serveur.blocs, id));
    });
    dire(fautifs.length ? "Vous n'avez plus accès à " + noms(fautifs) + " : retirez-le pour pouvoir enregistrer."
      : hote.message("bloc_non_autorise"), true);
    return false;
  }

  function resoudre(envoye) {
    var serveur = surLeServeur();
    var sort = comparer(serveur, reference, envoye);
    if (sort === "enregistre") return reussi(serveur, envoye);
    finEnvoi();
    if (sort === "supprime") {
      dire("Cet écran a été supprimé dans un autre onglet : il ne peut plus être enregistré. " +
        "Votre travail reste affiché tant que vous ne quittez pas l'éditeur.", true);
      return false;
    }
    dire("Rien n'est enregistré pour l'instant.", true);
    var suite;
    if (sort === "intact") {
      version = hote.etat.version;
      suite = demander("Vos écrans ont changé ailleurs", "Un autre de vos écrans a été créé, modifié ou supprimé dans un autre onglet. Celui-ci n'a pas bougé : vous pouvez l'enregistrer sans rien écraser.",
        [["", "Continuer l'édition"], ["remplacer", "Enregistrer", "ecr-btn-principal"]]);
    } else {
      suite = demander("Cet écran a été modifié ailleurs", "Une autre version de « " + serveur.nom +
        " » a été enregistrée dans un autre onglet. Une seule des deux peut être gardée.",
        [["", "Continuer l'édition"], ["recharger", "Recharger l'autre version"], ["remplacer", "Garder la mienne", "ecr-btn-principal"]]);
    }
    return suite.then(function (choix) {
      if (choix === "recharger") {
        charger(serveur);
        dire("L'autre version est chargée.");
        return false;
      }
      if (choix === "remplacer") {
        reference = copie(serveur);
        version = hote.etat.version;
        return enregistrer();
      }
      return false;
    });
  }

  // ------------------------------------------------------------------
  // Ouvrir, quitter
  // ------------------------------------------------------------------

  // `serveur` : contenu a la version hote.etat.version ; `travail` : a reprendre par-dessus
  function charger(serveur, travail) {
    reference = copie(serveur);
    ecran = copie(travail || serveur);
    version = hote.etat.version;
    choisi = reglages = null;
    $("ecr-panneau-options").replaceChildren();
    champNom.value = ecran.nom;
    champNom.removeAttribute("aria-invalid");
    $("ecr-ed-grilles").hidden = !petit();
    cocherGrille();
    mettreALEchelle();
    construireCatalogue();
    rafraichir();
  }

  function ouvrir(aModifier, hoteDonne, travail) {
    hote = hoteDonne;
    $("ecr-accueil").hidden = true;
    page.hidden = false;
    ecran = aModifier;           // la mise a l'echelle depend du type
    charger(aModifier, travail);
    dire(AIDE);
    apercu.demarrer();
    page.focus();
  }

  function fermer() {
    var id = ecran.id;
    apercu.arreter();
    ecran = null;
    page.hidden = true;
    $("ecr-accueil").hidden = false;
    hote.revenir(id);
  }

  // Rend true si l'on peut quitter
  function peutQuitter() {
    if (envoi) {
      dire("Enregistrement en cours : patientez un instant.");
      return Promise.resolve(false);
    }
    if (!modifie()) return Promise.resolve(true);
    return demander("Quitter sans enregistrer ?", "Vos changements sur « " + (ecran.nom.trim() || reference.nom) + " » ne sont pas enregistrés.",
      [["", "Continuer l'édition"], ["perdre", "Quitter sans enregistrer", "ecr-btn-danger"], ["garder", "Enregistrer et quitter", "ecr-btn-principal"]])
      .then(function (choix) {
        if (choix === "garder") return enregistrer().then(function (fait) { return fait && !modifie(); });
        return choix === "perdre";
      });
  }

  // Session expiree : session_portail.js ne laisse plus rien partir de cette page.
  // Le travail attend le retour de la connexion, dans cet onglet seulement
  function mettreDeCote() {
    try {
      sessionStorage.setItem(BROUILLON, JSON.stringify({ ecran: ecran, reference: reference, version: version }));
      return true;
    } catch (e) { return false; }        // stockage refuse : la question habituelle
  }

  function reprendre(hoteDonne) {
    var garde = null;
    try {
      garde = JSON.parse(sessionStorage.getItem(BROUILLON));
      sessionStorage.removeItem(BROUILLON);
    } catch (e) { return; }
    // Absent de la liste : supprime depuis, ou un autre compte s'est connecte
    if (!garde || !hoteDonne.etat.ecrans.some(function (e) { return e.id === garde.ecran.id; })) return;
    ouvrir(garde.reference, hoteDonne, garde.ecran);
    version = garde.version;             // modifie entre-temps : conflit annonce a l'enregistrement
    dire("Votre travail est de retour. Il n'est pas encore enregistré.", true);
  }

  $("ecr-ed-fermer").addEventListener("click", function () {
    peutQuitter().then(function (oui) { if (oui) fermer(); });
  });
  $("ecr-ed-enregistrer").addEventListener("click", function () { enregistrer(); });
  champNom.addEventListener("input", function () {
    ecran.nom = champNom.value;
    champNom.removeAttribute("aria-invalid");
    majEtat();
  });
  $("ecr-ed-grilles").addEventListener("change", function (e) { changerGrille(e.target.value); });
  $("ecr-panneau").addEventListener("click", function (e) {
    var b = e.target.closest("button[data-action]");
    if (!b) return;
    var d = (b.dataset.pas || "0,0").split(",").map(Number);
    if (b.dataset.action === "bouger") bouger(choisi, d);
    else if (b.dataset.action === "tailler") tailler(choisi, d);
    else enlever(choisi);
  });

  // Lien suivi dans cet onglet (menu, reconnexion) : la question dans la page.
  // Le reste (fermeture, retour, rechargement) : beforeunload
  document.addEventListener("click", function (e) {
    var lien = e.target.closest && e.target.closest("a[href]");
    if (!lien || !modifie() || e.defaultPrevented || lien.target === "_blank" || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    function partir() {
      ecran = null;
      window.location.href = lien.href;
    }
    if (window.CockpitSession && window.CockpitSession.coupee() && mettreDeCote()) return partir();
    peutQuitter().then(function (oui) { if (oui) partir(); });
  });
  window.addEventListener("beforeunload", function (e) {
    if (!modifie()) return;
    e.preventDefault();
    e.returnValue = "";
  });
  new ResizeObserver(mettreALEchelle).observe(scene.parentElement);

  window.EcransEditeur = { ouvrir: ouvrir, reprendre: reprendre, options: options };
})();
