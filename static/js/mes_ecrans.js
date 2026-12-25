// mes_ecrans.js - Page "Mes ecrans" (/mes-ecrans) : liste des emplacements,
// creation en deux temps, affichage, copie de l'adresse, suppression. Edition :
// ecrans_editeur.js, ouvert par window.MesEcrans.ouvrirEditeur(ecran).
//
// Chaque ecriture porte la version lue (ecrans_perso.py) : si la liste a
// change ailleurs, le serveur rend 409 et la page se recharge sans rien ecraser.
// Donnees posees par textContent seulement, jamais par innerHTML.
(function () {
  "use strict";

  var API = "/api/ecrans";
  var DELAI_MS = 15000;      // reponse attendue au plus tard
  var enNode = typeof module === "object" && module.exports;
  var MAX = enNode ? 0 : window.__ecransMax;
  var TYPES = {
    tele: { label: "Télé", icone: "tv" },
    ordinateur: { label: "Écran d'ordinateur", icone: "desktop_windows" },
    petit: { label: "Petit afficheur", icone: "speed" }
  };
  var MESSAGES = {
    nom_invalide: "Donnez un nom de 1 à 40 caractères, sans caractère invisible.",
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
    ecran_inconnu: "Cet écran n'existe plus.",
    limite_atteinte: "Vous avez déjà " + MAX + " écrans, le maximum. Supprimez-en un pour en créer un autre.",
    version_perimee: "Vos écrans ont changé entre-temps, sans doute dans un autre onglet.",
    session: "Votre session a expiré. Reconnectez-vous pour continuer.",
    csrf: "La page est restée ouverte trop longtemps. Rechargez-la, puis recommencez.",
    reseau: "Cockpit ne répond pas. Vérifiez votre connexion, puis recommencez.",
    inconnue: "Une erreur est survenue. Réessayez dans un instant."
  };
  // La liste affichee ne correspond plus a celle du serveur
  var LISTE_DEPASSEE = ["version_perimee", "limite_atteinte", "ecran_inconnu"];

  // ------------------------------------------------------------------
  // API : rend les donnees, ou rejette avec un code de MESSAGES
  // ------------------------------------------------------------------

  function appeler(methode, url, corps, rejeu) {
    var controle = new AbortController();
    var garde = setTimeout(function () { controle.abort(); }, DELAI_MS);
    var options = { method: methode, cache: "no-store", credentials: "same-origin", headers: {}, signal: controle.signal };
    if (corps) {
      options.headers["Content-Type"] = "application/json";
      options.headers["X-CSRFToken"] = document.querySelector('meta[name="csrf-token"]').content;
      options.body = JSON.stringify(corps);
    }
    return fetch(url, options).then(function (rep) {
      return rep.json().catch(function (e) {
        if (e.name !== "SyntaxError") throw e;     // coupure ou delai, et non un corps qui n'est pas du JSON
        return {};
      }).then(function (d) { return { rep: rep, d: d }; });
    }).catch(function () { throw "reseau"; }).finally(function () { clearTimeout(garde); }).then(function (lu) {
      var rep = lu.rep, d = lu.d;
      if (rep.ok && d.version !== undefined) return d;
      if (rep.status === 401) throw "session";
      if (d.code === "csrf" && !rejeu) {
        return nouveauJeton().then(function (r) {
          if (r.ok) return appeler(methode, url, corps, true);
          throw r.expired ? "session" : "reseau";
        });
      }
      throw d.erreur || d.code || "inconnue";
    });
  }

  // csrf_refresh.js n'a pas de delai maximal
  function nouveauJeton() {
    var garde;
    return Promise.race([window.CockpitCsrf.refresh(), new Promise(function (fini) {
      garde = setTimeout(function () { fini({ ok: false }); }, DELAI_MS);
    })]).finally(function () { clearTimeout(garde); });
  }

  // relue : la liste a pu etre rechargee apres un refus de LISTE_DEPASSEE
  function message(code, relue) {
    var texte = Object.prototype.hasOwnProperty.call(MESSAGES, code) ? MESSAGES[code] : MESSAGES.inconnue;
    if (code !== "version_perimee" && code !== "ecran_inconnu") return texte;
    return texte + (relue ? " La liste a été rechargée : vérifiez, puis recommencez."
      : " La liste n'a pas pu être rechargée : recommencez dans un instant.");
  }

  if (enNode) {
    module.exports = { appeler: appeler, message: message };
    return;
  }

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
  // elle est depassee, puis rejette avec { code, relue }.
  function ecrire(methode, url, corps) {
    occupe = true;
    return appeler(methode, url, Object.assign({}, corps, { version: etat.version })).then(function (d) {
      occupe = false;
      etat.version = d.version;
      return d.ecran;
    }, function (code) {
      var suite = LISTE_DEPASSEE.indexOf(code) >= 0 ? charger() : Promise.resolve();
      return suite.then(function (relue) { occupe = false; throw { code: code, relue: relue }; });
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
    var modifier = bouton("ecr-btn", "edit", "Modifier", function () { if (!occupe) ouvrirEditeur(ecran); });
    modifier.dataset.modifier = ecran.id;
    actions.appendChild(modifier);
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
    p.appendChild(bouton("ecr-btn", "refresh", "Réessayer", chargerEtReprendre));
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
      }, function (e) {
        showToast("error", message(e.code, e.relue), 8000);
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
      ouvrirEditeur(ecran);
      showToast("success", "« " + ecran.nom + " » est créé. Il ne reste qu'à le remplir.");
    }, function (e) {
      if (e.code === "nom_invalide") return refuserNom();
      // Plus de place, ou session expiree : le bandeau de reconnexion de
      // session_portail.js serait inaccessible sous le dialogue
      if (e.code === "session" || etat.ecrans.length >= MAX) {
        dialogue.close();
        focusListe();
        showToast("error", message(e.code, e.relue), 8000);
      } else {
        erreurCreation(message(e.code, e.relue));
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

  // ------------------------------------------------------------------
  // Editeur (ecrans_editeur.js)
  // ------------------------------------------------------------------

  var hote = {
    etat: etat, appeler: appeler, message: message, charger: charger,
    // Editeur ferme : la liste, a jour, et le bouton d'ou l'on venait. relire : un
    // enregistrement n'est pas confirme, aucun ecran d'avant ne doit pouvoir etre rouvert
    revenir: function (id, relire) {
      if (relire) liste.replaceChildren(el("p", "ecr-relecture", "Relecture de vos écrans..."));
      (relire || liste.querySelector(".ecr-panne") ? charger() : Promise.resolve(dessiner())).then(function () {
        var origine = liste.querySelector('[data-modifier="' + id + '"]');
        if (origine) origine.focus();
        else focusListe();
      });
    }
  };

  function ouvrirEditeur(ecran) { window.EcransEditeur.ouvrir(ecran, hote); }

  window.MesEcrans = { ouvrirEditeur: ouvrirEditeur };

  // ------------------------------------------------------------------
  // Zone du radar : reglage du bloc dans l'editeur, carte dans un dialogue
  // ------------------------------------------------------------------

  window.EcransEditeur.options.radar = function (conteneur, pose, changer) {
    var zone = pose.options.zone || null;
    var texte = el("span", "ecr-zone-actuelle");
    function dire() { texte.textContent = window.EcransRadar.decrire(zone, window.EcransRadar.emprise(), window.__radarEnceinte); }
    dire();
    conteneur.append(bouton("ecr-btn", "crop_free", "Choisir la zone", function () {
      choisirZoneRadar(zone, function (choisie) {
        zone = choisie;
        dire();
        changer(Object.assign({}, pose.options, { zone: zone }));
      });
    }), texte);
  };

  function choisirZoneRadar(zone, valider) {
    var fenetre = $("ecr-zone");
    var cadre = $("ecr-zone-choix");
    var choisie = null;
    // Memes proportions que la carte de l'apercu : le cadrage y sera le meme
    var apercuRadar = document.querySelector("#ecr-scene .ecrad-scene");
    cadre.style.setProperty("--ratio", apercuRadar ? apercuRadar.clientWidth / apercuRadar.clientHeight : 1.6);
    fenetre.returnValue = "";
    fenetre.showModal();
    var fermerCarte = window.EcransRadar.choisirZone(cadre, window.EcransRadar.emprise(), zone, function (z) { choisie = z; });
    fenetre.addEventListener("close", function () {
      fermerCarte();
      if (fenetre.returnValue === "choisir" && choisie) valider(choisie);
    }, { once: true });
  }

  // Un travail mis de cote avant une reconnexion attend la premiere lecture reussie
  function chargerEtReprendre() {
    charger().then(function (lue) { if (lue) window.EcransEditeur.reprendre(hote); });
  }

  chargerEtReprendre();
})();
