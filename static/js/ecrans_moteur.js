// ecrans_moteur.js - Affichage d'un ecran personnalise (/mes-ecrans/<id>) :
// grille, rafraichissement, fraicheur, pannes. Le contenu des blocs vient de
// EcransBlocs (ecrans_blocs.js), ou d'EcransInstruments (ecrans_instruments.js)
// sur Petit afficheur, ou l'on passe d'un ecran a l'autre en glissant.
//
// L'ecran peut rester ouvert des jours : une seule minuterie, une seule requete
// en vol, aucun ecouteur pose hors de demarrer() et construire(). La fraicheur
// est rejugee ici a chaque seconde, meme si le serveur ne repond plus.
// Deux horloges : performance.now() pour les delais, celle du serveur (Date.now()
// corrigee a chaque reponse) pour l'age des donnees.
(function () {
  "use strict";

  var S = 1000;
  var DELAI_MS = 15 * S;                    // reponse attendue au plus tard
  var REPRISES_MS = [5 * S, 10 * S, 30 * S];
  var INJOIGNABLE_MS = 60 * S;
  var VEILLE_MS = 30 * S;                   // minuterie arretee si longtemps : la machine dormait
  var ANOMALIE_MS = 30 * S;                 // pause apres une erreur de ce code
  var DETAIL_MS = 20 * S;                   // detail d'un instrument, sans y toucher
  var GLISSER_PX = 60;
  var TREMBLER_PX = 15;                     // un doigt ne reste jamais immobile
  var RYTHME_DEFAUT_S = 60;                 // source sans rythme, et relecture de l'ecran

  var enNode = typeof module === "object" && module.exports;
  var outils = (enNode ? require("./ecrans_blocs.js") : window.EcransBlocs).outils;
  var el = outils.el;
  var icone = outils.icone;

  // ------------------------------------------------------------------
  // Rafraichissement (fonctions pures, temps en ms d'une horloge monotone)
  // ------------------------------------------------------------------

  function creerEtat(ids) {
    var sources = {};
    ids.forEach(function (id) { sources[id] = { recue: null, rythme_s: RYTHME_DEFAUT_S }; });
    return { sources: sources, envoi: null, echecs: 0, echecDepuis: null, reprise: 0 };
  }

  function libre(etat, maintenant) { return etat.envoi === null && maintenant >= etat.reprise; }

  function sourcesDues(etat, maintenant) {
    if (!libre(etat, maintenant)) return [];
    return Object.keys(etat.sources).filter(function (id) {
      var s = etat.sources[id];
      return s.recue === null || maintenant - s.recue >= s.rythme_s * S;
    });
  }

  function noterEnvoi(etat, maintenant) { etat.envoi = maintenant; }

  function noterReponse(etat, reponses, maintenant) {
    etat.envoi = null;
    etat.echecs = 0;
    etat.echecDepuis = null;
    etat.reprise = 0;
    Object.keys(reponses).forEach(function (id) {
      if (etat.sources[id]) etat.sources[id] = { recue: maintenant, rythme_s: reponses[id].rythme_s || RYTHME_DEFAUT_S };
    });
  }

  function noterEchec(etat, maintenant) {
    if (etat.echecDepuis === null) etat.echecDepuis = etat.envoi === null ? maintenant : etat.envoi;
    etat.envoi = null;
    etat.reprise = maintenant + REPRISES_MS[Math.min(etat.echecs, REPRISES_MS.length - 1)];
    etat.echecs++;
  }

  // Au reveil, seuls comptent les echecs a venir : ceux d'avant, ou la requete
  // coupee par la veille, ne disent rien du serveur. Nouvel essai aussitot.
  function noterReveil(etat, maintenant) {
    if (etat.envoi !== null) etat.envoi = maintenant;
    etat.echecDepuis = null;
    etat.reprise = 0;
  }

  // Le serveur a repondu, le navigateur n'a pas su traiter sa reponse
  function noterAnomalie(etat, maintenant) {
    etat.envoi = null;
    etat.reprise = maintenant + ANOMALIE_MS;
  }

  // Echec attendu de lire() : code connu, coupure, delai depasse, JSON illisible
  function estPanne(e) {
    return typeof e === "string" || Boolean(e && ["TypeError", "AbortError", "SyntaxError"].indexOf(e.name) >= 0);
  }

  function injoignable(etat, maintenant) {
    return etat.echecDepuis !== null && maintenant - etat.echecDepuis >= INJOIGNABLE_MS;
  }

  // ------------------------------------------------------------------
  // Fraicheur (fonctions pures, `maintenant` : horloge du serveur, en ms)
  // ------------------------------------------------------------------

  function mesureAncienne(r, maintenant) {
    return Boolean(r.releve_a && r.limite_s && maintenant - Date.parse(r.releve_a) > r.limite_s * S);
  }

  // Trois lectures manquees, plus le delai d'une requete
  function lectureAncienne(r, maintenant) {
    return maintenant - Date.parse(r.lu_a) > 3 * r.rythme_s * S + DELAI_MS;
  }

  function etatBloc(r, maintenant) {
    if (!r || !r.ok) return r && r.erreur === "non_autorise" ? "refuse" : "panne";
    return r.perime || mesureAncienne(r, maintenant) || lectureAncienne(r, maintenant) ? "perime" : "ok";
  }

  // { motif, instant } ; instant null si aucune mesure n'est datee
  function causePeremption(r, maintenant) {
    if (mesureAncienne(r, maintenant) || (r.perime && r.releve_a)) return { motif: "Périmé : relevé de ", instant: r.releve_a };
    if (lectureAncienne(r, maintenant)) return { motif: "Non rafraîchi : lu à ", instant: r.lu_a };
    return { motif: "Mesure absente ou trop ancienne, lu à ", instant: null };
  }

  function raisonPeremption(r, maintenant) {
    var c = causePeremption(r, maintenant);
    return c.motif + outils.heure(c.instant || r.lu_a) + (c.instant ? ", " + outils.ilYA(c.instant, maintenant) : "");
  }

  // Pour un instrument : l'age seul
  function agePeremption(r, maintenant) {
    var instant = causePeremption(r, maintenant).instant;
    return instant ? outils.ilYA(instant, maintenant) : "aucune mesure à jour";
  }

  // Ce dont depend le dessin d'un bloc entre deux reponses : l'etat, la minute
  // (ages, comptes a rebours) et la peremption propre a chaque terrain
  function cleDessin(r, situation, maintenant) {
    var terrains = r && r.donnees && r.donnees.terrains;
    return [situation, Math.floor(maintenant / 60000)].concat(terrains
      ? outils.classerTerrains(terrains, r.limite_s, maintenant).terrains.map(function (t) { return t.perime; }) : []).join();
  }

  // Message sur tout l'ecran, le plus grave d'abord, ou null.
  // s : { supprime, refus, coupee, connexion, injoignable, vide, succes (ms ou null),
  //       autres (petits ecrans ou glisser) }
  function choisirVoile(s) {
    var derniere = s.succes ? " Dernières données reçues à " + outils.heure(s.succes) + "." : "";
    function versEcrans(motif, titre, texte) {
      return { motif: motif, titre: titre, texte: texte, lien: "/mes-ecrans", action: "Voir mes écrans" };
    }
    if (s.supprime) return versEcrans("supprime", "Cet écran a été supprimé", "Il n'existe plus dans « Mes écrans »."
      + (s.autres ? " Glissez pour passer à un autre écran." : ""));
    if (s.refus === "session" || s.coupee) {
      return { motif: "session", titre: "Votre session a expiré", lien: s.connexion, action: "Se reconnecter",
        texte: "Reconnectez-vous pour reprendre l'affichage." + derniere };
    }
    if (s.refus) {
      return { motif: "compte", titre: "Accès refusé",
        texte: "Votre compte n'a plus accès à cet affichage. Contactez un administrateur de Cockpit." };
    }
    if (s.injoignable) {
      return { motif: "injoignable", titre: "Cockpit ne répond pas",
        texte: "Nouvel essai automatique, sans rien à faire." + derniere };
    }
    if (s.vide) return versEcrans("vide", "Cet écran est vide", "Ajoutez-lui des blocs depuis « Mes écrans » : ils apparaîtront ici.");
    return null;
  }

  // ------------------------------------------------------------------
  // Gestes du petit afficheur (fonctions pures)
  // ------------------------------------------------------------------

  // Deplacement en px : "toucher", "suivant", "precedent", ou null (ignore)
  function geste(dx, dy) {
    if (Math.max(Math.abs(dx), Math.abs(dy)) <= TREMBLER_PX) return "toucher";
    if (Math.abs(dx) <= GLISSER_PX || Math.abs(dx) <= Math.abs(dy)) return null;
    return dx < 0 ? "suivant" : "precedent";
  }

  function rang(ecrans, id) { return ecrans.map(function (e) { return e.id; }).indexOf(id); }

  // En boucle ; null s'il n'y a pas d'autre ecran. Depuis un ecran supprime : le
  // premier ou le dernier de ceux qui restent
  function ecranVoisin(ecrans, id, pas) {
    var i = rang(ecrans, id);
    if (i < 0) return ecrans[pas > 0 ? 0 : ecrans.length - 1] || null;
    return ecrans.length < 2 ? null : ecrans[(i + pas + ecrans.length) % ecrans.length];
  }

  // ------------------------------------------------------------------
  // Affichage
  // ------------------------------------------------------------------

  // petits : type petit seulement, tous les ecrans de ce type du compte
  function demarrer(ecran, racine, petits) {
    var petit = ecran.type === "petit";
    var catalogue = window.__ecranBlocs;
    var etat;
    var blocs = {};            // id -> { noeud, corps, pied, options, reponse, succes, vu }
    var decalage = 0;          // horloge du serveur - horloge de la machine
    var ecranLu = performance.now();
    var succes = null;         // derniere reponse du serveur (ms, horloge du serveur)
    var refus = null;          // "session" | "compte" : le serveur repond, mais refuse
    var supprime = false;
    var anomalie = "";         // derniere erreur de traitement signalee
    var vuA = performance.now();
    var voileAffiche = "";
    var detail = null;         // id du bloc ouvert en grand

    function maintenant() { return Date.now() + decalage; }

    // --- Structure ---------------------------------------------------

    var nom = el("h1", "ecran-nom");
    var edition = el("span", "ecran-edition");
    var position = petit ? el("span", "ecran-position") : null;       // "2 / 3"
    var liaison = el("span", "ecran-liaison");
    var horloge = el("span", "ecran-horloge");
    var plein = el("button", "ecran-plein");
    var grille = el("main", "ecran-grille");
    var voile = el("div", "ecran-voile");
    voile.setAttribute("role", "alert");
    voile.hidden = true;
    var tete = el("header", "ecran-tete", nom, edition, position, liaison, horloge);
    racine.replaceChildren(tete, grille, voile);

    plein.type = "button";
    if (document.fullscreenEnabled) {
      var majPlein = function () {
        var actif = Boolean(document.fullscreenElement);
        plein.replaceChildren(icone(actif ? "fullscreen_exit" : "fullscreen"));
        plein.title = actif ? "Quitter le plein écran" : "Plein écran";
        plein.setAttribute("aria-label", plein.title);
      };
      plein.addEventListener("click", function () {
        var essai = document.fullscreenElement ? document.exitFullscreen()
          : document.documentElement.requestFullscreen();
        essai.catch(function () {});        // refuse par le navigateur : rien ne change
      });
      document.addEventListener("fullscreenchange", majPlein);
      majPlein();
      tete.append(plein);
    }

    // Detail d'un bloc (Ordinateur, Petit afficheur) : rendu d'EcransBlocs, sans
    // limite de place
    var fenetre = null;
    var grand = null;          // memes cles qu'une entree de `blocs`
    var toucheA = 0;           // derniere action dans le detail
    if (ecran.type === "ordinateur" || petit) {
      var fermer = el("button", "ecran-fermer", icone("close"));
      fermer.type = "button";
      fermer.setAttribute("aria-label", "Fermer");
      fenetre = el("dialog", "ecran-detail");
      grand = { titre: el("h2", "ecb-titre"), corps: el("div", "ecb-corps"), pied: el("div", "ecb-pied") };
      grand.noeud = el("div", "ecb ecb-detail", grand.corps, grand.pied);
      grand.titre.id = "ecran-detail-titre";
      fenetre.append(el("div", "ecran-detail-tete", grand.titre, fermer), grand.noeud);
      fenetre.setAttribute("aria-labelledby", grand.titre.id);
      fermer.addEventListener("click", function () { fenetre.close(); });
      fenetre.addEventListener("click", function (e) { if (petit || e.target === fenetre) fenetre.close(); });
      fenetre.addEventListener("close", function () { detail = null; });
      if (petit) {
        ["pointerdown", "wheel", "keydown"].forEach(function (nomEvenement) {
          fenetre.addEventListener(nomEvenement, function () { toucheA = performance.now(); }, { passive: true });
        });
      }
      racine.append(fenetre);
    }

    function entete(info) { return [icone(info.icone), el("span", "", info.label)]; }

    function ouvrirDetail(id) {
      detail = id;
      grand.titre.replaceChildren.apply(grand.titre, entete(catalogue[id]));
      toucheA = performance.now();
      fenetre.showModal();
      grand.noeud.scrollTop = 0;
      dessinerBloc(id);
    }

    function rendu(id, enDetail) {
      var f = (petit && !enDetail ? window.EcransInstruments : window.EcransBlocs)[id];
      return typeof f === "function" ? f : null;
    }

    function construire() {
      var dims = ecran.grille.split("x");
      document.title = ecran.nom + " -- COCKPIT";
      nom.textContent = ecran.nom;
      majPosition();
      grille.style.setProperty("--c", dims[0]);
      grille.style.setProperty("--l", dims[1]);
      if (fenetre && fenetre.open) fenetre.close();
      var anciens = blocs;
      blocs = {};
      grille.replaceChildren();
      ecran.blocs.forEach(function (b) {
        var info = catalogue[b.bloc] || { label: b.bloc, icone: "help", min_w: 3, min_h: 2 };
        var corps = el("div", "ecb-corps");
        var pied = el("div", "ecb-pied");
        // Un instrument porte son propre titre, plus court
        var titre = petit ? null : el.apply(null, ["h2", "ecb-titre"].concat(entete(info)));
        var noeud = el("section", petit ? "ecb eci" : "ecb", titre, corps, pied);
        noeud.style.gridColumn = (b.x + 1) + " / span " + b.w;
        noeud.style.gridRow = (b.y + 1) + " / span " + b.h;
        // Un bloc plus grand que son minimum grossit, chiffre principal en tete
        var part = petit ? 1 : Math.min(b.w / info.min_w, b.h / info.min_h);
        noeud.style.setProperty("--texte", Math.min(1.5, Math.sqrt(part)).toFixed(3));
        noeud.style.setProperty("--chiffre", Math.min(1.8, Math.sqrt(part)).toFixed(3));
        if (fenetre && rendu(b.bloc, true)) {
          var bouton = el("button", "ecb-ouvrir");
          bouton.type = "button";
          bouton.setAttribute("aria-label", "Détail : " + info.label);
          bouton.addEventListener("click", function () { ouvrirDetail(b.bloc); });
          noeud.append(bouton);
        }
        grille.append(noeud);
        var ancien = anciens[b.bloc] || {};
        blocs[b.bloc] = { noeud: noeud, corps: corps, pied: pied, options: b.options || {},
          reponse: ancien.reponse, succes: ancien.succes || null, vu: "" };
      });
      var avant = etat;
      etat = creerEtat(Object.keys(blocs).filter(function (id) { return rendu(id); }));
      if (avant) {
        Object.keys(etat.sources).forEach(function (id) { if (avant.sources[id]) etat.sources[id] = avant.sources[id]; });
        // Requete en vol, echecs et reprise ne dependent pas de l'ecran montre
        etat = Object.assign({}, avant, { sources: etat.sources });
      }
      dessiner();
    }

    // --- D'un petit ecran a l'autre ------------------------------------

    function majPosition() {
      if (petit) position.textContent = petits.length > 1 ? (rang(petits, ecran.id) + 1) + " / " + petits.length : "";
    }

    // Sans recharger la page : elle quitterait le plein ecran
    function passer(pas) {
      var voisin = ecranVoisin(petits, ecran.id, pas);
      if (!voisin) return false;
      supprime = false;
      ecranLu = -Infinity;       // relire la liste juste apres : il a pu etre supprime ailleurs
      ecran = voisin;
      history.replaceState(null, "", "/mes-ecrans/" + ecran.id);
      construire();
      tic();
      return true;
    }

    function ecouterGestes() {
      var depart = null;
      var avaler = false;      // le clic qui suit un geste n'ouvre rien
      racine.addEventListener("pointerdown", function (e) {
        depart = e.isPrimary && e.button === 0 ? { x: e.clientX, y: e.clientY } : null;    // deux doigts : rien
        avaler = !e.isPrimary;
      });
      racine.addEventListener("pointerup", function (e) {
        if (!depart || !e.isPrimary) return;
        var g = geste(e.clientX - depart.x, e.clientY - depart.y);
        depart = null;
        avaler = g !== "toucher";
        if (avaler && g && !fenetre.open) passer(g === "suivant" ? 1 : -1);
      });
      racine.addEventListener("pointercancel", function () { depart = null; });
      racine.addEventListener("click", function (e) {
        if (!avaler || e.detail === 0) return;      // detail 0 : clavier
        avaler = false;
        e.preventDefault();
        e.stopPropagation();
      }, true);
      ["dragstart", "contextmenu"].forEach(function (nomEvenement) {
        racine.addEventListener(nomEvenement, function (e) { e.preventDefault(); });
      });
      document.addEventListener("keydown", function (e) {
        if (fenetre.open || e.altKey || e.ctrlKey || e.metaKey) return;
        var pas = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
        if (!pas || !passer(pas)) return;
        // La case qui avait le focus n'existe plus
        var cible = racine.querySelector(voile.hidden ? ".ecb-ouvrir" : ".ecran-lien");
        if (cible) cible.focus();
      });
    }

    // --- Blocs -------------------------------------------------------

    function remplir(cible, id, situation, enDetail) {
      var b = blocs[id];
      var r = b.reponse;
      var instrument = petit && !enDetail;       // sans pied, sauf l'age d'une mesure perimee
      function annoncer(texte, nomIcone) {
        if (instrument) window.EcransInstruments.annoncer(cible.corps, window.EcransInstruments.titres[id] || id, texte, nomIcone);
        else cible.corps.replaceChildren(outils.message(texte, nomIcone));
      }
      cible.noeud.dataset.etat = situation;
      cible.pied.replaceChildren();
      if (situation === "attente") {
        annoncer("Chargement", "hourglass_empty");
        return;
      }
      if (situation === "refuse") {
        annoncer("Non autorisé", "lock");
        if (!instrument) cible.pied.append("Votre groupe n'a pas accès à cette donnée.");
        return;
      }
      if (situation === "perime") {
        cible.pied.append(el("strong", "ecb-alerte", icone("history"), el("span", "",
          (instrument ? agePeremption : raisonPeremption)(r, maintenant()))));
      }
      var mention = r && r.mention ? el("span", "", r.mention) : "";
      if (situation !== "panne") {
        // Le pied d'abord : le rendu coupe ses listes a la hauteur qui reste
        if (!instrument) cible.pied.append(mention);
        if (situation === "ok" && !instrument) {
          cible.pied.append(el("span", "", r.releve_a ? "relevé de " + outils.heure(r.releve_a) : "lu à " + outils.heure(r.lu_a)));
        }
        try {
          var mentionAffichee = rendu(id, enDetail)(cible.corps, r.donnees, { type: ecran.type, options: b.options,
            reponse: r, maintenant: maintenant(), detail: enDetail });
          if (mentionAffichee && mention) mention.remove();
          return;
        } catch (e) {
          if (!b.erreur) console.error("[Ecran] bloc " + id, e);   // une fois, pas a chaque lecture
          b.erreur = true;
          cible.noeud.dataset.etat = "panne";
        }
      }
      annoncer("Données indisponibles", "cloud_off");
      cible.pied.replaceChildren(b.succes && !instrument ? "Dernières données à " + outils.heure(b.succes) : "");
    }

    function situationDe(id) {
      var r = blocs[id].reponse;
      return !r && rendu(id) ? "attente" : etatBloc(r, maintenant());
    }

    function dessinerBloc(id) {
      var b = blocs[id];
      var situation = situationDe(id);
      b.vu = cleDessin(b.reponse, situation, maintenant());
      remplir(b, id, situation, false);
      if (detail === id) remplir(grand, id, situation, true);
    }

    // Redessine ce que le temps a change ; tout si `force`
    function dessiner(force) {
      Object.keys(blocs).forEach(function (id) {
        if (force || blocs[id].vu !== cleDessin(blocs[id].reponse, situationDe(id), maintenant())) dessinerBloc(id);
      });
    }

    // --- Messages sur tout l'ecran -----------------------------------

    function majVoile() {
      var session = window.CockpitSession;
      var v = choisirVoile({ supprime: supprime, refus: refus, coupee: Boolean(session && session.coupee()),
        connexion: session ? session.lienConnexion() : window.location.href,
        injoignable: injoignable(etat, performance.now()), vide: !ecran.blocs.length, succes: succes,
        autres: petit && petits.length > 0 });
      var cle = v ? JSON.stringify(v) : "";
      if (cle === voileAffiche) return;
      voileAffiche = cle;
      voile.hidden = !v;
      voile.replaceChildren();
      grille.inert = Boolean(v);
      if (!v) return;
      if (fenetre && fenetre.open) fenetre.close();      // il passerait devant
      voile.dataset.motif = v.motif;
      voile.append(el("p", "ecran-voile-titre", v.titre), el("p", "", v.texte));
      if (v.lien) {
        var lien = el("a", "ecran-lien", v.action);
        lien.href = v.lien;
        voile.append(lien);
      }
    }

    // --- Requetes ----------------------------------------------------

    // Rend le corps JSON, ou rejette : "session", "compte" ou "reseau"
    function lire(url) {
      var controle = new AbortController();
      var garde = setTimeout(function () { controle.abort(); }, DELAI_MS);
      return fetch(url, { cache: "no-store", credentials: "same-origin", redirect: "manual", signal: controle.signal })
        .then(function (rep) {
          if (rep.status === 401) throw "session";
          // Redirection : compte sans acces a Cockpit (role_required)
          if (rep.type === "opaqueredirect" || rep.status === 403 || rep.status === 404) throw "compte";
          if (!rep.ok) throw "reseau";
          return rep.json();
        })
        .finally(function () { clearTimeout(garde); });
    }

    function demander(url, recevoir) {
      noterEnvoi(etat, performance.now());
      lire(url).then(function (d) {
        refus = null;
        try {
          recevoir(d);
          succes = maintenant();
        } catch (e) { signalerAnomalie(e); }
      }, function (e) {
        if (!estPanne(e)) return signalerAnomalie(e);
        veiller();
        refus = e === "session" || e === "compte" ? e : null;
        noterEchec(etat, performance.now());
      }).then(actualiser);
    }

    // Erreur de ce code : dite dans la console, jamais comme une coupure. Les
    // blocs non rafraichis se perimeront d'eux-memes.
    function signalerAnomalie(e) {
      if (String(e) !== anomalie) console.error("[Ecran] réponse non traitée", e);
      anomalie = String(e);
      noterAnomalie(etat, performance.now());
    }

    // Appele aussi avant de noter un echec : au reveil, il peut preceder la minuterie
    function veiller() {
      var t = performance.now();
      if (t - vuA > VEILLE_MS) noterReveil(etat, t);
      vuA = t;
    }

    function recevoirDonnees(d) {
      decalage = Date.parse(d.maintenant) - Date.now();
      noterReponse(etat, d.sources, performance.now());
      edition.textContent = d.event + " " + d.year;
      Object.keys(d.sources).forEach(function (id) {
        if (!blocs[id]) return;
        var r = blocs[id].reponse = d.sources[id];
        if (r.ok) blocs[id].succes = r.releve_a || r.lu_a;
        dessinerBloc(id);
      });
    }

    // L'ecran a pu etre modifie ou supprime depuis un autre poste
    function recevoirEcrans(d) {
      noterReponse(etat, {}, performance.now());
      ecranLu = performance.now();
      if (petit) {
        petits = d.ecrans.filter(function (e) { return e.type === "petit"; });
        majPosition();
      }
      var lu = d.ecrans.filter(function (e) { return e.id === ecran.id; })[0];
      if (!lu) supprime = true;      // plus aucune requete : voir interroger()
      else if (JSON.stringify(lu) !== JSON.stringify(ecran)) {
        ecran = lu;
        construire();
      }
    }

    function interroger() {
      var t = performance.now();
      if (supprime || !libre(etat, t) || (window.CockpitSession && window.CockpitSession.coupee())) return;
      var dues = sourcesDues(etat, t);
      if (dues.length) demander("/api/ecrans/donnees?sources=" + dues.join(","), recevoirDonnees);
      else if (t - ecranLu >= RYTHME_DEFAUT_S * S) demander("/api/ecrans", recevoirEcrans);
    }

    // --- Horloge -----------------------------------------------------

    function ecrire(noeud, texte) { if (noeud.textContent !== texte) noeud.textContent = texte; }

    function actualiser() {
      ecrire(horloge, outils.heure(maintenant()));
      ecrire(liaison, etat.echecs ? "Connexion interrompue" : "");
      dessiner();
      majVoile();
    }

    function tic() {
      veiller();
      interroger();
      actualiser();
      if (petit && fenetre.open && performance.now() - toucheA >= DETAIL_MS) fenetre.close();
    }

    // Ecran maintenu allume ; le navigateur relache le verrou des que la page
    // est masquee : il est redemande a son retour
    function garderAllume() {
      if (!navigator.wakeLock || document.visibilityState !== "visible") return;
      navigator.wakeLock.request("screen").catch(function () {});
    }

    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState !== "visible") return;
      garderAllume();
      tic();
    });
    // La place disponible change : les listes sont recoupees
    var image = 0;
    new ResizeObserver(function () {
      cancelAnimationFrame(image);
      image = requestAnimationFrame(function () { dessiner(true); });
    }).observe(grille);
    if (document.fonts) document.fonts.ready.then(function () { dessiner(true); });

    if (petit) ecouterGestes();
    construire();
    garderAllume();
    setInterval(tic, S);
    tic();
  }

  var EcransMoteur = {
    demarrer: demarrer, creerEtat: creerEtat, sourcesDues: sourcesDues, noterEnvoi: noterEnvoi,
    noterReponse: noterReponse, noterEchec: noterEchec, noterReveil: noterReveil,
    noterAnomalie: noterAnomalie, estPanne: estPanne, injoignable: injoignable, etatBloc: etatBloc,
    raisonPeremption: raisonPeremption, agePeremption: agePeremption, geste: geste, ecranVoisin: ecranVoisin,
    cleDessin: cleDessin, choisirVoile: choisirVoile
  };

  if (enNode) module.exports = EcransMoteur;
  else window.EcransMoteur = EcransMoteur;
})();
