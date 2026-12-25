// mes_ecrans.js - Page "Mes ecrans" (/mes-ecrans) : liste des emplacements,
// creation en deux temps, affichage, copie de l'adresse, suppression.
//
// Chaque ecriture porte la version lue (ecrans_perso.py) : si la liste a
// change ailleurs, le serveur rend 409 et la page se recharge sans rien ecraser.
// Donnees posees par textContent seulement, jamais par innerHTML.
(function () {
  "use strict";

  var API = "/api/ecrans";
  var MAX = window.__ecransMax;
  var TYPES = {
    tele: { label: "Télé", icone: "tv" },
    ordinateur: { label: "Écran d'ordinateur", icone: "desktop_windows" },
    petit: { label: "Petit afficheur", icone: "speed" }
  };
  var MESSAGES = {
    nom_invalide: "Donnez un nom de 1 à 40 caractères.",
    type_invalide: "Choisissez un type d'écran.",
    grille_invalide: "Cette disposition n'existe pas pour ce type d'écran.",
    bloc_inconnu: "Un des blocs n'existe pas ou plus dans Cockpit.",
    bloc_en_double: "Un même bloc ne peut figurer qu'une fois par écran.",
    hors_grille: "Un des blocs dépasse de l'écran.",
    chevauchement: "Deux blocs se chevauchent.",
    trop_petit: "Un des blocs est trop petit pour être lisible.",
    zone_invalide: "La zone du radar n'est pas valable.",
    bloc_non_autorise: "Vous n'avez pas accès aux données d'un des blocs.",
    borne_refusee: "Un compte d'afficheur ne peut pas avoir d'écrans personnalisés.",
    utilisateur_inconnu: "Votre compte est introuvable dans Cockpit. Contactez un administrateur.",
    ecran_inconnu: "Cet écran n'existe plus. La liste a été rechargée.",
    limite_atteinte: "Vous avez déjà " + MAX + " écrans, le maximum. Supprimez-en un pour en créer un autre.",
    version_perimee: "Vos écrans ont changé entre-temps, sans doute dans un autre onglet. La liste a été rechargée : vérifiez, puis recommencez.",
    session: "Votre session a expiré. Reconnectez-vous pour continuer.",
    csrf: "La page est restée ouverte trop longtemps. Rechargez-la, puis recommencez.",
    reseau: "Cockpit ne répond pas. Vérifiez votre connexion, puis recommencez.",
    inconnue: "Une erreur est survenue. Réessayez dans un instant."
  };
  // La liste affichee ne correspond plus a celle du serveur
  var LISTE_DEPASSEE = ["version_perimee", "limite_atteinte", "ecran_inconnu"];

  var etat = { version: 0, ecrans: [], catalogue: {} };
  var occupe = false;   // une ecriture a la fois

  function $(id) { return document.getElementById(id); }
  var liste = $("ecr-liste");
  var dialogue = $("ecr-dialogue");

  // ------------------------------------------------------------------
  // Outils DOM
  // ------------------------------------------------------------------

  function el(tag, classe, texte) {
    var n = document.createElement(tag);
    if (classe) n.className = classe;
    if (texte !== undefined) n.textContent = texte;
    return n;
  }

  function icone(nom) {
    var n = el("span", "material-symbols-outlined", nom);
    n.setAttribute("aria-hidden", "true");
    return n;
  }

  function bouton(classe, nomIcone, texte, action) {
    var b = el("button", classe);
    b.type = "button";
    if (nomIcone) b.appendChild(icone(nomIcone));
    b.appendChild(el("span", "", texte));
    b.addEventListener("click", action);
    return b;
  }

  // ------------------------------------------------------------------
  // API : rend les donnees, ou rejette avec un code de MESSAGES
  // ------------------------------------------------------------------

  function appeler(methode, url, corps, rejeu) {
    var options = { method: methode, cache: "no-store", credentials: "same-origin", headers: {} };
    if (corps) {
      options.headers["Content-Type"] = "application/json";
      options.headers["X-CSRFToken"] = document.querySelector('meta[name="csrf-token"]').content;
      options.body = JSON.stringify(corps);
    }
    return fetch(url, options).catch(function () { throw "reseau"; }).then(function (rep) {
      return rep.json().catch(function () { return {}; }).then(function (d) {
        if (rep.ok && d.version !== undefined) return d;
        if (rep.status === 401) throw "session";
        if (d.code === "csrf" && !rejeu) {
          return window.CockpitCsrf.refresh().then(function (r) {
            if (r.ok) return appeler(methode, url, corps, true);
            throw r.expired ? "session" : "reseau";
          });
        }
        throw d.erreur || d.code || "inconnue";
      });
    });
  }

  function message(code) {
    return Object.prototype.hasOwnProperty.call(MESSAGES, code) ? MESSAGES[code] : MESSAGES.inconnue;
  }

  // Rend true si la liste est a jour a l'ecran
  function charger() {
    liste.setAttribute("aria-busy", "true");
    return appeler("GET", API).then(function (d) {
      etat.version = d.version;
      etat.ecrans = d.ecrans;
      etat.catalogue = {};
      d.catalogue.forEach(function (b) { etat.catalogue[b.id] = b; });
      dessiner();
      return true;
    }, function (code) {
      dessinerPanne(code);
      return false;
    });
  }

  // Ecriture : la version est ajoutee ici. En cas d'echec, recharge la liste si
  // elle est depassee, puis rejette avec le code.
  function ecrire(methode, url, corps) {
    occupe = true;
    return appeler(methode, url, Object.assign({}, corps, { version: etat.version })).then(function (d) {
      occupe = false;
      etat.version = d.version;
      return d.ecran;
    }, function (code) {
      var suite = LISTE_DEPASSEE.indexOf(code) >= 0 ? charger() : Promise.resolve();
      return suite.then(function () { occupe = false; throw code; });
    });
  }

  // ------------------------------------------------------------------
  // Liste
  // ------------------------------------------------------------------

  function dimensions(ecran) {
    return ecran.grille.split("x").map(Number);
  }

  function descriptionGrille(ecran) {
    var d = dimensions(ecran);
    var texte = "grille " + d[0] + " x " + d[1];
    if (ecran.type !== "petit") return texte;
    var n = d[0] * d[1];
    return n + (n > 1 ? " instruments, " : " instrument, ") + texte;
  }

  // Un bloc absent du catalogue est un bloc dont le droit a ete retire
  function bloc(ident) {
    return etat.catalogue[ident] || { label: "bloc non autorisé", icone: "lock" };
  }

  // Schema de l'ecran : decoratif, la liste des blocs est ecrite en dessous
  function apercu(ecran) {
    var d = dimensions(ecran);
    var cadre = el("div", "ecr-apercu ecr-apercu-" + ecran.type);
    cadre.setAttribute("aria-hidden", "true");
    var dalle = el("div", "ecr-dalle");
    dalle.style.setProperty("--c", d[0]);
    dalle.style.setProperty("--l", d[1]);
    function poser(classe, x, y, w, h) {
      var n = el("span", classe);
      n.style.gridColumn = (x + 1) + " / span " + w;
      n.style.gridRow = (y + 1) + " / span " + h;
      dalle.appendChild(n);
      return n;
    }
    if (ecran.type === "petit") {
      for (var i = 0; i < d[0] * d[1]; i++) poser("ecr-case", i % d[0], Math.floor(i / d[0]), 1, 1);
    }
    ecran.blocs.forEach(function (b) {
      poser("ecr-bloc", b.x, b.y, b.w, b.h).appendChild(icone(bloc(b.bloc).icone));
    });
    cadre.appendChild(dalle);
    return cadre;
  }

  function carte(ecran) {
    var type = TYPES[ecran.type];
    var url = "/mes-ecrans/" + encodeURIComponent(ecran.id);
    var art = el("article", "ecr-carte");
    var titre = el("h2", "ecr-nom", ecran.nom);
    titre.id = "ecr-nom-" + ecran.id;
    art.setAttribute("aria-labelledby", titre.id);

    var infos = el("p", "ecr-infos");
    infos.appendChild(icone(type.icone));
    infos.appendChild(el("span", "", type.label + ", " + descriptionGrille(ecran)));

    var noms = ecran.blocs.map(function (b) { return bloc(b.bloc).label; });
    var contenu = el("p", "ecr-contenu", noms.length ? noms.join(", ") : "Aucun bloc pour l'instant.");

    var pied = el("div", "ecr-pied");
    var actions = el("div", "ecr-actions");
    var afficher = el("a", "ecr-btn ecr-btn-principal");
    afficher.href = url;
    afficher.target = "_blank";
    afficher.rel = "noopener";
    afficher.title = "Ouvrir dans un nouvel onglet";
    afficher.appendChild(icone("open_in_new"));
    afficher.appendChild(el("span", "", "Afficher"));
    actions.appendChild(afficher);
    actions.appendChild(bouton("ecr-btn", "link", "Copier l'adresse", function () {
      copier(window.location.origin + url, pied, ecran);
    }));
    var supprimer = bouton("ecr-btn ecr-btn-danger", "delete", "Supprimer", function () {
      confirmer(ecran, pied, actions, supprimer);
    });
    actions.appendChild(supprimer);
    // "Afficher" ou "Supprimer" se repetent d'une carte a l'autre
    Array.prototype.forEach.call(actions.children, function (a) {
      a.setAttribute("aria-describedby", titre.id);
    });
    pied.appendChild(actions);

    [apercu(ecran), titre, infos, contenu, pied].forEach(function (n) { art.appendChild(n); });
    return art;
  }

  function emplacementVide() {
    var b = el("button", "ecr-vide");
    b.type = "button";
    b.appendChild(icone("add"));
    b.appendChild(el("span", "ecr-vide-titre", "Créer un écran"));
    b.appendChild(el("span", "ecr-vide-texte", "Télé, écran d'ordinateur ou petit afficheur"));
    b.addEventListener("click", ouvrirCreation);
    return b;
  }

  function dessiner() {
    var n = etat.ecrans.length;
    liste.replaceChildren();
    etat.ecrans.forEach(function (e) { liste.appendChild(carte(e)); });
    for (var i = n; i < MAX; i++) liste.appendChild(emplacementVide());
    $("ecr-compte").textContent = n + " sur " + MAX;
    liste.setAttribute("aria-busy", "false");
  }

  function dessinerPanne(code) {
    var p = el("div", "ecr-panne");
    p.setAttribute("role", "alert");
    p.appendChild(el("p", "", "Vos écrans n'ont pas pu être chargés. " + message(code)));
    p.appendChild(bouton("ecr-btn", "refresh", "Réessayer", charger));
    liste.replaceChildren(p);
    $("ecr-compte").textContent = "";
    liste.setAttribute("aria-busy", "false");
  }

  // ------------------------------------------------------------------
  // Copier l'adresse
  // ------------------------------------------------------------------

  function copier(adresse, pied, ecran) {
    // Presse-papiers absent hors HTTPS, ou refuse par le navigateur
    var essai = navigator.clipboard ? navigator.clipboard.writeText(adresse) : Promise.reject();
    essai.then(function () {
      showToast("success", "Adresse de « " + ecran.nom + " » copiée.");
    }, function () {
      var zone = pied.querySelector(".ecr-adresse");
      if (!zone) {
        zone = el("label", "ecr-adresse", "Copie automatique impossible. Copiez cette adresse :");
        var champ = el("input", "ecr-champ");
        champ.type = "text";
        champ.readOnly = true;
        champ.value = adresse;
        zone.appendChild(champ);
        pied.appendChild(zone);
      }
      zone.querySelector("input").select();
    });
  }

  // ------------------------------------------------------------------
  // Supprimer : confirmation a la place des actions de la carte
  // ------------------------------------------------------------------

  function confirmer(ecran, pied, actions, origine) {
    var boite = el("div", "ecr-confirmation");
    boite.setAttribute("role", "group");
    var question = el("p", "", "Supprimer « " + ecran.nom + " » ? Sa composition sera perdue.");
    question.id = "ecr-question-" + ecran.id;
    boite.setAttribute("aria-labelledby", question.id);

    function fermer() {
      boite.remove();
      actions.hidden = false;
      origine.focus();
    }
    var annuler = bouton("ecr-btn", "", "Annuler", fermer);
    annuler.setAttribute("aria-describedby", question.id);
    var oui = bouton("ecr-btn ecr-btn-rouge", "delete", "Supprimer", function () {
      if (occupe) return;
      oui.disabled = annuler.disabled = true;
      ecrire("DELETE", API + "/" + encodeURIComponent(ecran.id), {}).then(function () {
        etat.ecrans = etat.ecrans.filter(function (e) { return e.id !== ecran.id; });
        dessiner();
        liste.querySelector(".ecr-vide").focus();
        showToast("success", "« " + ecran.nom + " » est supprimé.");
      }, function (code) {
        showToast("error", message(code), 8000);
        if (boite.isConnected) fermer();
        else focusListe();
      });
    });
    boite.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !occupe) fermer();
    });

    var ligne = el("div", "ecr-actions");
    ligne.appendChild(annuler);
    ligne.appendChild(oui);
    boite.appendChild(question);
    boite.appendChild(ligne);
    actions.hidden = true;
    pied.insertBefore(boite, actions);
    annuler.focus();
  }

  function focusListe() {
    var cible = liste.querySelector("a, button");
    if (cible) cible.focus();
  }

  // ------------------------------------------------------------------
  // Creation : 1. nom, 2. type (et grille du petit afficheur)
  // ------------------------------------------------------------------

  var champNom = $("ecr-nom");
  var etape = 1;

  function choix(nom) {
    var r = dialogue.querySelector('input[name="' + nom + '"]:checked');
    return r ? r.value : null;
  }

  function erreurCreation(texte) { $("ecr-erreur").textContent = texte; }

  function allerEtape(n) {
    etape = n;
    erreurCreation("");
    champNom.removeAttribute("aria-invalid");
    $("ecr-pas-nom").hidden = n !== 1;
    $("ecr-pas-type").hidden = n !== 2;
    $("ecr-etape").textContent = "Étape " + n + " sur 2";
    $("ecr-retour").textContent = n === 1 ? "Annuler" : "Retour";
    $("ecr-valider").textContent = n === 1 ? "Continuer" : "Créer l'écran";
    (n === 1 ? champNom : dialogue.querySelector('input[name="type"]:checked') ||
      dialogue.querySelector('input[name="type"]')).focus();
  }

  function majGrilles() { $("ecr-grilles").hidden = choix("type") !== "petit"; }

  function ouvrirCreation() {
    if (occupe) return;
    $("ecr-form").reset();
    majGrilles();
    dialogue.showModal();
    allerEtape(1);
  }

  function refuserNom() {
    allerEtape(1);
    champNom.setAttribute("aria-invalid", "true");
    erreurCreation(message("nom_invalide"));
  }

  function creer() {
    var corps = { nom: champNom.value.trim(), type: choix("type"), blocs: [] };
    if (!corps.type) return erreurCreation(message("type_invalide"));
    if (corps.type === "petit") corps.grille = choix("grille");
    erreurCreation("");
    $("ecr-valider").disabled = true;
    ecrire("POST", API, corps).then(function (ecran) {
      etat.ecrans.push(ecran);
      dessiner();
      dialogue.close();
      liste.children[etat.ecrans.length - 1].querySelector("a").focus();
      showToast("success", "« " + ecran.nom + " » est créé.");
    }, function (code) {
      if (code === "nom_invalide") return refuserNom();
      // Plus de place, ou session expiree : le bandeau de reconnexion de
      // session_portail.js serait inaccessible sous le dialogue
      if (code === "session" || !liste.querySelector(".ecr-vide")) {
        dialogue.close();
        focusListe();
        showToast("error", message(code), 8000);
      } else {
        erreurCreation(message(code));
      }
    }).finally(function () { $("ecr-valider").disabled = false; });
  }

  $("ecr-form").addEventListener("submit", function (e) {
    e.preventDefault();
    if (occupe) return;
    if (etape === 2) creer();
    else if (champNom.value.trim()) allerEtape(2);
    else refuserNom();
  });
  $("ecr-form").addEventListener("change", function () { erreurCreation(""); majGrilles(); });
  $("ecr-retour").addEventListener("click", function () {
    if (occupe) return;
    if (etape === 2) allerEtape(1);
    else dialogue.close();
  });
  $("ecr-fermer").addEventListener("click", function () { if (!occupe) dialogue.close(); });
  // Echap : natif, retenu pendant l'envoi
  dialogue.addEventListener("cancel", function (e) { if (occupe) e.preventDefault(); });
  // Le navigateur rend le focus au bouton d'origine, sauf s'il a ete redessine
  dialogue.addEventListener("close", function () {
    if (document.activeElement === document.body) {
      var vide = liste.querySelector(".ecr-vide");
      if (vide) vide.focus();
    }
  });

  // Editeur : ouvrirEditeur(ecran) n'est pas encore fourni
  window.MesEcrans = { ouvrirEditeur: undefined };

  charger();
})();
