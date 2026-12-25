// ecrans_moteur.js - Affichage d'un ecran personnalise (/mes-ecrans/<id>) :
// grille, rafraichissement, fraicheur, pannes. Le contenu des blocs vient de
// EcransBlocs (ecrans_blocs.js).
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

  function raisonPeremption(r, maintenant) {
    if (mesureAncienne(r, maintenant) || (r.perime && r.releve_a)) {
      return "Périmé : relevé de " + outils.heure(r.releve_a) + ", " + outils.ilYA(r.releve_a, maintenant);
    }
    if (lectureAncienne(r, maintenant)) {
      return "Non rafraîchi : lu à " + outils.heure(r.lu_a) + ", " + outils.ilYA(r.lu_a, maintenant);
    }
    return "Mesure absente ou trop ancienne, lu à " + outils.heure(r.lu_a);
  }

  // ------------------------------------------------------------------
  // Affichage
  // ------------------------------------------------------------------

  function demarrer(ecran, racine) {
    var catalogue = window.__ecranBlocs;
    var etat;
    var blocs = {};            // id -> { noeud, corps, pied, options, reponse, succes, vu }
    var decalage = 0;          // horloge du serveur - horloge de la machine
    var ecranLu = performance.now();
    var succes = null;         // derniere reponse du serveur (ms, horloge du serveur)
    var refus = null;          // "session" | "compte" : le serveur repond, mais refuse
    var supprime = false;
    var voileAffiche = "";
    var detail = null;         // id du bloc ouvert en grand

    function maintenant() { return Date.now() + decalage; }

    // --- Structure ---------------------------------------------------

    var nom = el("h1", "ecran-nom");
    var edition = el("span", "ecran-edition");
    var liaison = el("span", "ecran-liaison");
    var horloge = el("span", "ecran-horloge");
    var plein = el("button", "ecran-plein");
    var grille = el("main", "ecran-grille");
    var voile = el("div", "ecran-voile");
    voile.setAttribute("role", "alert");
    voile.hidden = true;
    var tete = el("header", "ecran-tete", nom, edition, liaison, horloge);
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

    // Detail d'un bloc (Ordinateur) : meme rendu, sans limite de place
    var fenetre = null;
    var grand = null;          // memes cles qu'une entree de `blocs`
    if (ecran.type === "ordinateur") {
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
      fenetre.addEventListener("click", function (e) { if (e.target === fenetre) fenetre.close(); });
      fenetre.addEventListener("close", function () { detail = null; });
      racine.append(fenetre);
    }

    function entete(info) { return [icone(info.icone), el("span", "", info.label)]; }

    function ouvrirDetail(id) {
      detail = id;
      grand.titre.replaceChildren.apply(grand.titre, entete(catalogue[id]));
      fenetre.showModal();
      grand.noeud.scrollTop = 0;
      dessinerBloc(id);
    }

    function rendu(id) {
      var f = window.EcransBlocs[id];
      return typeof f === "function" ? f : null;
    }

    function construire() {
      var dims = ecran.grille.split("x");
      document.title = ecran.nom + " -- COCKPIT";
      nom.textContent = ecran.nom;
      grille.style.setProperty("--c", dims[0]);
      grille.style.setProperty("--l", dims[1]);
      if (fenetre && fenetre.open) fenetre.close();
      var anciens = blocs;
      blocs = {};
      grille.replaceChildren();
      // "petit" : rendu par instruments, pas encore fourni
      (ecran.type === "petit" ? [] : ecran.blocs).forEach(function (b) {
        var info = catalogue[b.bloc] || { label: b.bloc, icone: "help", min_w: 3, min_h: 2 };
        var corps = el("div", "ecb-corps");
        var pied = el("div", "ecb-pied");
        var titre = el.apply(null, ["h2", "ecb-titre"].concat(entete(info)));
        var noeud = el("section", "ecb", titre, corps, pied);
        noeud.style.gridColumn = (b.x + 1) + " / span " + b.w;
        noeud.style.gridRow = (b.y + 1) + " / span " + b.h;
        // Un bloc plus grand que son minimum grossit, chiffre principal en tete
        var part = Math.min(b.w / info.min_w, b.h / info.min_h);
        noeud.style.setProperty("--texte", Math.min(1.5, Math.sqrt(part)).toFixed(3));
        noeud.style.setProperty("--chiffre", Math.min(1.8, Math.sqrt(part)).toFixed(3));
        if (fenetre && rendu(b.bloc)) {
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
      var avant = etat ? etat.sources : {};
      etat = creerEtat(Object.keys(blocs).filter(rendu));
      Object.keys(etat.sources).forEach(function (id) { if (avant[id]) etat.sources[id] = avant[id]; });
      dessiner();
    }

    // --- Blocs -------------------------------------------------------

    function remplir(cible, id, situation, enDetail) {
      var b = blocs[id];
      var r = b.reponse;
      cible.noeud.dataset.etat = situation;
      cible.pied.replaceChildren();
      if (situation === "attente") {
        cible.corps.replaceChildren(outils.message("Chargement", "hourglass_empty"));
        return;
      }
      if (situation === "refuse") {
        cible.corps.replaceChildren(outils.message("Non autorisé", "lock"));
        cible.pied.append("Votre groupe n'a pas accès à cette donnée.");
        return;
      }
      if (situation === "perime") {
        cible.pied.append(el("strong", "ecb-alerte", icone("history"), el("span", "", raisonPeremption(r, maintenant()))));
      }
      var mention = r && r.mention ? el("span", "", r.mention) : "";
      if (situation !== "panne") {
        // Le pied d'abord : le rendu coupe ses listes a la hauteur qui reste
        cible.pied.append(mention);
        if (situation === "ok") {
          cible.pied.append(el("span", "", r.releve_a ? "relevé de " + outils.heure(r.releve_a) : "lu à " + outils.heure(r.lu_a)));
        }
        try {
          var mentionAffichee = rendu(id)(cible.corps, r.donnees, { type: ecran.type, options: b.options,
            reponse: r, maintenant: maintenant(), detail: enDetail });
          if (mentionAffichee && mention) mention.remove();
          return;
        } catch (e) {
          if (!b.erreur) console.error("[Ecran] bloc " + id, e);   // une fois, pas a chaque lecture
          b.erreur = true;
          cible.noeud.dataset.etat = "panne";
        }
      }
      cible.corps.replaceChildren(outils.message("Données indisponibles", "cloud_off"));
      cible.pied.replaceChildren(b.succes ? "Dernières données à " + outils.heure(b.succes) : "");
    }

    function situationDe(id) {
      var r = blocs[id].reponse;
      return !r && rendu(id) ? "attente" : etatBloc(r, maintenant());
    }

    function dessinerBloc(id) {
      var b = blocs[id];
      var situation = situationDe(id);
      b.vu = situation + Math.floor(maintenant() / 60000);
      remplir(b, id, situation, false);
      if (detail === id) remplir(grand, id, situation, true);
    }

    // Redessine ce qui a change d'etat ou de minute ; tout si `force`
    function dessiner(force) {
      Object.keys(blocs).forEach(function (id) {
        if (force || blocs[id].vu !== situationDe(id) + Math.floor(maintenant() / 60000)) dessinerBloc(id);
      });
    }

    // --- Messages sur tout l'ecran -----------------------------------

    function choisirVoile() {
      if (supprime) return ["supprime", "Cet écran a été supprimé", "Il n'existe plus dans « Mes écrans ».", "/mes-ecrans", "Voir mes écrans"];
      if (refus === "session" || (window.CockpitSession && window.CockpitSession.coupee())) {
        return ["session", "Votre session a expiré", "Reconnectez-vous pour reprendre l'affichage." + derniere(),
          window.CockpitSession ? window.CockpitSession.lienConnexion() : window.location.href, "Se reconnecter"];
      }
      if (refus) return ["compte", "Accès refusé", "Votre compte n'a plus accès à cet affichage. Contactez un administrateur de Cockpit."];
      if (injoignable(etat, performance.now())) {
        return ["injoignable", "Cockpit ne répond pas", "Nouvel essai automatique, sans rien à faire." + derniere()];
      }
      if (ecran.type === "petit") {
        return ["petit", "Affichage pas encore disponible", "Les instruments du petit afficheur arrivent bientôt. Votre écran est bien enregistré.", "/mes-ecrans", "Voir mes écrans"];
      }
      if (!ecran.blocs.length) return ["vide", "Cet écran est vide", "Ajoutez-lui des blocs depuis « Mes écrans » : ils apparaîtront ici.", "/mes-ecrans", "Voir mes écrans"];
      return null;
    }

    function derniere() { return succes ? " Dernières données reçues à " + outils.heure(succes) + "." : ""; }

    function majVoile() {
      var v = choisirVoile();
      var cle = v ? v.join("|") : "";
      if (cle === voileAffiche) return;
      voileAffiche = cle;
      voile.hidden = !v;
      voile.replaceChildren();
      grille.inert = Boolean(v);
      if (!v) return;
      if (fenetre && fenetre.open) fenetre.close();      // il passerait devant
      voile.dataset.motif = v[0];
      voile.append(el("p", "ecran-voile-titre", v[1]), el("p", "", v[2]));
      if (v[3]) {
        var lien = el("a", "ecran-lien", v[4]);
        lien.href = v[3];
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
        recevoir(d);
        succes = maintenant();
      }).catch(function (e) {
        refus = e === "session" || e === "compte" ? e : null;
        noterEchec(etat, performance.now());
      }).then(actualiser);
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
      var lu = d.ecrans.filter(function (e) { return e.id === ecran.id; })[0];
      if (!lu) {
        supprime = true;
        clearInterval(minuterie);
      } else if (JSON.stringify(lu) !== JSON.stringify(ecran)) {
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
      interroger();
      actualiser();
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

    construire();
    garderAllume();
    var minuterie = setInterval(tic, S);
    tic();
  }

  var EcransMoteur = {
    demarrer: demarrer, creerEtat: creerEtat, sourcesDues: sourcesDues, noterEnvoi: noterEnvoi,
    noterReponse: noterReponse, noterEchec: noterEchec, injoignable: injoignable,
    etatBloc: etatBloc, raisonPeremption: raisonPeremption
  };

  if (enNode) module.exports = EcransMoteur;
  else window.EcransMoteur = EcransMoteur;
})();
