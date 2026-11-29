/* Test en ligne du PC Organisation : coeur des pages candidat.
 *
 * - Accueil (#formation-accueil) : formulaire e-mail + 4 chiffres.
 * - Test (#formation-test, attribut data-etat = etat client du serveur) :
 *   avertissement, prise de poste, epreuves dans l'ordre, ecran de fin.
 *
 * API exposee aux modules d'epreuve (window.Formation) :
 *   api(path, body, opts)    fetch JSON + X-CSRFToken ; 401 session -> ecran de session perdue
 *   action(epreuve, donnees) envoi immediat, file de reemission, t_ms = performance.now() - t0
 *   epreuves                 registre {id: {intro(el, enonce, coef), jouer(el, enonce, coef, fini)}}
 *                            (intro est appele avant /debut : enonce vaut null)
 *   son                      {actif, bip(), chirp()}, actif par defaut (bouton « Son » pour couper)
 *   voix                     {precharger(fichiers), jouer(fichier), couper()} : voix ElevenLabs
 *                            pregenerees (static/audio/formation), le texte s'affiche toujours aussi
 *   groupe()                 minuteurs et ecouteurs arretes ensemble (toutArreter a la fin d'une epreuve)
 *   entete(lead, chrono)     en-tete de l'ecran courant ; chrono(totalMs, depart, groupe, fin) compte a rebours
 * Aucun score ni aucune bonne reponse n'est affiche par le coeur.
 */
(function () {
  "use strict";

  var F = window.Formation = window.Formation || {};
  F.epreuves = F.epreuves || {};

  var BASE = (document.body && document.body.getAttribute("data-base")) || "/test-pc-organisation";
  var RETOURS_MS = [500, 1000, 2000, 4000, 8000];

  F.reduit = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

  // ------------------------------------------------------------ utilitaires

  F.esc = function (s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return {"&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;"}[c];
    });
  };

  // 2 -> "2", 2.66 -> "2,7"
  F.secondes = function (x) {
    var r = Math.round(x * 10) / 10;
    return (r % 1 === 0 ? String(r) : r.toFixed(1)).replace(".", ",");
  };

  // 240000 -> "4 minutes", 319200 -> "5 min 19 s"
  F.duree = function (ms) {
    var s = Math.round(ms / 1000), m = Math.floor(s / 60), r = s % 60;
    if (r === 0) return m + (m > 1 ? " minutes" : " minute");
    return m + " min " + r + " s";
  };

  F.mmss = function (ms) {
    var s = Math.max(0, Math.ceil(ms / 1000));
    return String(Math.floor(s / 60)).padStart(2, "0") + ":" + String(s % 60).padStart(2, "0");
  };

  function csrf() {
    var m = document.querySelector("meta[name=\"csrf-token\"]");
    return m ? m.getAttribute("content") : "";
  }

  F.toast = function (t) {
    var d = document.createElement("div");
    d.className = "toast";
    d.setAttribute("role", "status");
    d.textContent = t;
    document.body.appendChild(d);
    setTimeout(function () { d.remove(); }, 2400);
  };

  // ------------------------------------------------------------ icones
  // Pictogrammes des boutons (traces Lucide, licence ISC), dessines en ligne : aucune ressource tierce.
  var ICONES = {
    suivant: '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
    retour: '<path d="m12 19-7-7 7-7"/><path d="M19 12H5"/>',
    son: '<path d="M11 4.7a.7.7 0 0 0-1.2-.5L6.4 7.6A1.4 1.4 0 0 1 5.4 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.4a1.4 1.4 0 0 1 1 .4l3.4 3.4a.7.7 0 0 0 1.2-.5z"/><path d="M16 9a5 5 0 0 1 0 6"/><path d="M19.4 18.4a9 9 0 0 0 0-12.8"/>',
    muet: '<path d="M11 4.7a.7.7 0 0 0-1.2-.5L6.4 7.6A1.4 1.4 0 0 1 5.4 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.4a1.4 1.4 0 0 1 1 .4l3.4 3.4a.7.7 0 0 0 1.2-.5z"/><path d="m22 9-6 6"/><path d="m16 9 6 6"/>',
    jouer: '<path d="M6 3.5v17a.5.5 0 0 0 .8.4l13-8.5a.5.5 0 0 0 0-.8l-13-8.5a.5.5 0 0 0-.8.4z"/>',
    ok: '<path d="M20 6 9 17l-5-5"/>',
    non: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    reessayer: '<path d="M21 12a9 9 0 1 1-9-9c2.5 0 4.8 1 6.5 2.8L21 8"/><path d="M21 3v5h-5"/>',
    raz: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
    enregistrer: '<path d="M15.2 3a2 2 0 0 1 1.4.6l3.8 3.8a2 2 0 0 1 .6 1.4V19a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M17 21v-7a1 1 0 0 0-1-1H8a1 1 0 0 0-1 1v7"/><path d="M7 3v4a1 1 0 0 0 1 1h7"/>',
    passer: '<path d="m5 4 10 8-10 8z"/><path d="M19 5v14"/>',
    entrer: '<path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/><path d="m10 17 5-5-5-5"/><path d="M15 12H3"/>',
    refuser: '<circle cx="12" cy="12" r="10"/><path d="m4.9 4.9 14.2 14.2"/>',
    radio: '<path d="M4.9 19.1C1 15.2 1 8.8 4.9 4.9"/><path d="M7.8 16.2c-2.3-2.3-2.3-6.1 0-8.5"/><circle cx="12" cy="12" r="2"/><path d="M16.2 7.8c2.3 2.3 2.3 6.1 0 8.5"/><path d="M19.1 4.9C23 8.8 23 15.1 19.1 19"/>',
    entrainement: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>'
  };
  F.ico = function (nom) {
    return "<svg class=\"ico\" viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2\" " +
      "stroke-linecap=\"round\" stroke-linejoin=\"round\" aria-hidden=\"true\" focusable=\"false\">" + (ICONES[nom] || "") + "</svg>";
  };
  // Libelle d'un bouton avec son pictogramme (le texte reste le nom accessible).
  F.libelle = function (bouton, nom, texte) {
    bouton.innerHTML = F.ico(nom) + "<span>" + F.esc(texte) + "</span>";
  };
  function btn(id, cls, nom, texte) {
    return "<button class=\"btn" + (cls ? " " + cls : "") + "\" type=\"button\"" + (id ? " id=\"" + id + "\"" : "") + ">" +
      F.ico(nom) + "<span>" + texte + "</span></button>";
  }
  F.btn = btn;

  // Fait defiler le bloc principal pour montrer `el` sous l'en-tete fixe de l'epreuve.
  F.montrer = function (el) {
    var st = document.getElementById("formation-test");
    if (!el || !st || st.scrollHeight <= st.clientHeight) return;
    var tete = document.getElementById("f-tete");
    var marge = (tete ? tete.offsetHeight : 0) + 8;
    var cible = st.scrollTop + el.getBoundingClientRect().top - st.getBoundingClientRect().top - marge;
    try { st.scrollTo({top: cible, behavior: F.reduit ? "auto" : "smooth"}); } catch (e) { st.scrollTop = cible; }
  };

  // ------------------------------------------------------------ son

  var actx = null;
  F.son = {
    actif: true,  // le test est parle (voix) : son actif, bouton « Son » pour le couper
    bip: function (freq, dur, type, vol) {
      if (!F.son.actif) return;
      try {
        actx = actx || new (window.AudioContext || window.webkitAudioContext)();
        var o = actx.createOscillator(), g = actx.createGain();
        o.type = type || "square";
        o.frequency.value = freq || 880;
        g.gain.value = vol || 0.04;
        o.connect(g);
        g.connect(actx.destination);
        o.start();
        o.stop(actx.currentTime + (dur || 0.08));
      } catch (e) { /* son indisponible : sans importance */ }
    },
    chirp: function () {
      F.son.bip(1250, 0.05);
      setTimeout(function () { F.son.bip(900, 0.05); }, 70);
    }
  };

  // ------------------------------------------------------------ voix
  // Fichiers generes une fois (scripts/formation_voix.py) et publies CHIFFRES
  // (AES-GCM, iv 12 octets en tete) : prechargement des octets pendant la lecture
  // des regles (GET /api/voix/<epreuve>, noms seulement), cle recue avec l'enonce
  // (/debut) puis dechiffrement + decodage aussitot (preparerEnonce). Une voix
  // est {f, k} ; une chaine (essai.mp3) est un fichier en clair. Absente, en
  // retard (plus de 1,5 s apres son heure) ou son coupe : rien ne joue, le texte
  // affiche suffit pour repondre.
  var AUDIO_BASE = (function () {
    var src = document.currentScript && document.currentScript.src;
    return src ? src.replace(/js\/formation\/core\.js.*$/, "audio/formation/") : "/static/audio/formation/";
  })();
  var octets = {}, prets = {}, voixEnCours = null, fileVoix = [], RETARD_MAX = 1500, ATTENTE_FILE_MAX = 8000;
  function contexte() {
    actx = actx || new (window.AudioContext || window.webkitAudioContext)();
    if (actx.state === "suspended") actx.resume();
    return actx;
  }
  // Le navigateur n'autorise le son qu'apres un geste : chaque clic reveille le contexte.
  document.addEventListener("pointerdown", function () { try { contexte(); } catch (e) { /* sans son */ } }, true);
  document.addEventListener("keydown", function () { try { contexte(); } catch (e) { /* sans son */ } }, true);
  function telecharger(f) {
    if (!octets[f]) {
      octets[f] = fetch(AUDIO_BASE + f, {credentials: "same-origin"}).then(function (r) {
        return r.ok ? r.arrayBuffer() : null;
      }).catch(function () { return null; });
    }
    return octets[f];
  }
  function b64(s) {
    var bin = atob(s), out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }
  function decoder(buf) {
    if (!buf) return null;
    return new Promise(function (ok) { contexte().decodeAudioData(buf, ok, function () { ok(null); }); });
  }
  function nomVoix(v) { return typeof v === "string" ? v : (v && v.f) || null; }
  // Promesse du son decode (AudioBuffer ou null), mise en cache.
  function preparer(v) {
    var f = nomVoix(v);
    if (!f) return Promise.resolve(null);
    if (!prets[f]) {
      prets[f] = telecharger(f).then(function (buf) {
        if (!buf) return null;
        if (typeof v === "string") return decoder(buf);
        if (!(window.crypto && crypto.subtle) || !v.k) return null;
        var data = new Uint8Array(buf);
        return crypto.subtle.importKey("raw", b64(v.k), {name: "AES-GCM"}, false, ["decrypt"]).then(function (cle) {
          return crypto.subtle.decrypt({name: "AES-GCM", iv: data.slice(0, 12)}, cle, data.slice(12));
        }).then(decoder);
      }).catch(function () { return null; });
    }
    return prets[f];
  }
  function lancer(buf, fin) {
    var c = contexte(), src = c.createBufferSource();
    src.buffer = buf;
    src.connect(c.destination);
    src.onended = fin || null;
    src.start();
    return src;
  }
  function suivantFile() {
    if (voixEnCours || !fileVoix.length) return;
    var x = fileVoix.shift();
    if (performance.now() - x.t > ATTENTE_FILE_MAX) { suivantFile(); return; }
    var demande = {};
    voixEnCours = demande;
    preparer(x.v).then(function (buf) {
      if (voixEnCours !== demande) return;
      if (!buf || !F.son.actif) { voixEnCours = null; suivantFile(); return; }
      try {
        demande.src = lancer(buf, function () {
          if (voixEnCours === demande) { voixEnCours = null; suivantFile(); }
        });
      } catch (e) { voixEnCours = null; suivantFile(); }
    });
  }
  F.voix = {
    precharger: function (fichiers) { (fichiers || []).forEach(telecharger); },
    // Toutes les voix d'un enonce, des sa reception : dechiffrees et decodees a l'avance.
    preparerEnonce: function (enonce) {
      (function parcourir(x) {
        if (Array.isArray(x)) { x.forEach(parcourir); return; }
        if (!x || typeof x !== "object") return;
        if (x.audio && typeof x.audio === "object" && x.audio.f) preparer(x.audio);
        if (x.audio_reaction && x.audio_reaction.f) preparer(x.audio_reaction);
        Object.keys(x).forEach(function (k) { if (k !== "audio" && k !== "audio_reaction") parcourir(x[k]); });
      })(enonce);
    },
    // Joue tout de suite (coupe la voix en cours) : radio, appelant, main courante.
    jouer: function (v) {
      F.voix.couper();
      if (!nomVoix(v) || !F.son.actif) return;
      var demande = {t: performance.now()};
      voixEnCours = demande;
      preparer(v).then(function (buf) {
        if (!buf || voixEnCours !== demande || !F.son.actif || performance.now() - demande.t > RETARD_MAX) return;
        try {
          demande.src = lancer(buf, function () { if (voixEnCours === demande) voixEnCours = null; });
        } catch (e) { /* sans son : le texte suffit */ }
      });
    },
    // A la suite des autres (appels simultanes des patrouilles) ; trop attendu (8 s) : abandonne.
    file: function (v) {
      if (!nomVoix(v) || !F.son.actif) return;
      fileVoix.push({v: v, t: performance.now()});
      suivantFile();
    },
    // Canal libre (aucune voix en cours ni en attente) : pour repeter un appel sans en couper un autre.
    libre: function () { return !voixEnCours && !fileVoix.length; },
    couper: function () {
      fileVoix = [];
      if (voixEnCours && voixEnCours.src) { try { voixEnCours.src.stop(); } catch (e) { /* deja fini */ } }
      voixEnCours = null;
    }
  };

  // ------------------------------------------------------------ minuteurs

  var groupes = [];
  F.groupe = function () {
    var ids = [], ecouteurs = [], arrete = false;
    var g = {
      later: function (fn, ms) {
        if (arrete) return null;
        var id = setTimeout(fn, Math.max(0, ms));
        ids.push(["t", id]);
        return id;
      },
      every: function (fn, ms) {
        if (arrete) return null;
        var id = setInterval(fn, ms);
        ids.push(["i", id]);
        return id;
      },
      on: function (cible, evt, fn) {
        if (arrete) return;
        cible.addEventListener(evt, fn);
        ecouteurs.push([cible, evt, fn]);
      },
      stop: function () {
        arrete = true;
        ids.forEach(function (x) { if (x[0] === "t") clearTimeout(x[1]); else clearInterval(x[1]); });
        ecouteurs.forEach(function (x) { x[0].removeEventListener(x[1], x[2]); });
        ids = [];
        ecouteurs = [];
      },
      get arrete() { return arrete; }
    };
    groupes.push(g);
    return g;
  };
  F.toutArreter = function () {
    groupes.forEach(function (g) { g.stop(); });
    groupes = [];
  };

  // ------------------------------------------------------------ API

  var perdue = false;

  F.api = function (path, body, opts) {
    opts = opts || {};
    // referrerPolicy : le controle HTTPS de Flask-WTF exige un Referer de meme origine si X-Forwarded-Proto
    // devient un jour fiable ; les pages gardent Referrer-Policy: no-referrer pour la navigation.
    var init = {method: body === undefined ? "GET" : "POST", credentials: "same-origin", cache: "no-store",
                referrerPolicy: "same-origin", headers: {"Accept": "application/json"}};
    if (body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.headers["X-CSRFToken"] = csrf();
      init.body = JSON.stringify(body);
    }
    var minuterie = null;
    if (window.AbortController) {
      var ctrl = new AbortController();
      init.signal = ctrl.signal;
      minuterie = setTimeout(function () { ctrl.abort(); }, opts.timeout || 15000);
    }
    return fetch(BASE + path, init).then(function (res) {
      return res.text().then(function (txt) {
        var data = null;
        try { data = JSON.parse(txt); } catch (e) { data = null; }
        return {status: res.status, data: data};
      });
    }, function () {
      return {status: 0, data: null};
    }).then(function (r) {
      if (minuterie) clearTimeout(minuterie);
      if (r.status === 401 && r.data && r.data.error === "session") {
        sessionPerdue();
      } else if (r.status === 400 && (!r.data || r.data.code === "csrf" || r.data.error === "csrf")) {
        // Jeton CSRF expire : nouveau jeton puis un seul rejeu ; rechargement seulement en dernier recours
        // (un rechargement pendant une epreuve la clot).
        if (opts.rejeu) { jetonExpire(); return r; }
        return renouvelerJeton().then(function (ok) {
          if (!ok) { jetonExpire(); return r; }
          var o = {};
          for (var k in opts) if (Object.prototype.hasOwnProperty.call(opts, k)) o[k] = opts[k];
          o.rejeu = true;
          return F.api(path, body, o);
        });
      }
      return r;
    });
  };

  function renouvelerJeton() {
    return fetch(BASE + "/api/csrf", {credentials: "same-origin", cache: "no-store", referrerPolicy: "same-origin",
                                     headers: {"Accept": "application/json"}}).then(function (res) {
      return res.ok ? res.json() : null;
    }).then(function (d) {
      var m = document.querySelector("meta[name=\"csrf-token\"]");
      if (!d || !d.csrf_token || !m) return false;
      m.setAttribute("content", d.csrf_token);
      return true;
    }, function () { return false; });
  }

  function aReessayer(status) {
    return status === 0 || status === 429 || status === 502 || status === 503 || status === 504;
  }

  function attente(essai) {
    return RETOURS_MS[Math.min(essai, RETOURS_MS.length - 1)];
  }

  // ------------------------------------------------------------ actions au fil de l'eau

  // Une action reemise apres un timeout a pu etre enregistree deux fois : elle garde son `aid`, et
  // correction.journal ne compte que la premiere recue (drapeau `doublon`, sans effet sur le score).
  var MAX_ESSAIS = 5;
  var file = [], envoi = false, attenteVide = [];
  F.t0 = 0;

  F.maintenant = function () {
    return Math.round(performance.now() - F.t0);
  };

  var nbActions = 0, prefixe = Math.random().toString(36).slice(2, 10);
  function idAction() {
    nbActions++;
    return prefixe + "-" + nbActions;
  }

  F.action = function (epreuve, donnees) {
    if (perdue) return;
    var corps = {};
    for (var k in donnees) {
      if (Object.prototype.hasOwnProperty.call(donnees, k)) corps[k] = donnees[k];
    }
    if (typeof corps.t_ms !== "number") corps.t_ms = F.maintenant();
    // Identifiant d'action : une reemission apres timeout garde le meme, le serveur ne compte que la premiere.
    corps.aid = idAction();
    file.push({epreuve: epreuve, corps: corps, essais: 0});
    pomper();
  };

  function signalerVide() {
    var w = attenteVide;
    attenteVide = [];
    w.forEach(function (fn) { fn(); });
  }

  function pomper() {
    if (envoi || perdue) return;
    if (!file.length) { signalerVide(); return; }
    envoi = true;
    var it = file[0];
    F.api("/api/epreuve/" + encodeURIComponent(it.epreuve) + "/action", it.corps).then(function (r) {
      envoi = false;
      if (perdue) return;
      if (aReessayer(r.status)) {
        it.essais++;
        // Apres MAX_ESSAIS, l'action reste en tete de file sans nouvel essai automatique : la prochaine
        // action relance l'envoi, et /fin part quand meme a l'expiration de vider().
        if (it.essais < MAX_ESSAIS) setTimeout(pomper, attente(it.essais - 1));
        else it.essais = 0;
        return;
      }
      file.shift();  // accepte, ou refuse pour de bon (epreuve close, corps invalide) : on passe
      pomper();
    });
  }

  // Promesse resolue quand la file est vide, ou apres `ms` au plus.
  function vider(ms) {
    return new Promise(function (resolve) {
      if (!file.length && !envoi) { resolve(); return; }
      var fait = false;
      var fin = function () { if (!fait) { fait = true; resolve(); } };
      attenteVide.push(fin);
      setTimeout(fin, ms);
    });
  }

  // ------------------------------------------------------------ garde de la page

  var garde = false;
  window.addEventListener("beforeunload", function (e) {
    if (!garde) return undefined;
    e.preventDefault();
    e.returnValue = "";
    return "";
  });

  function jetonExpire() {
    garde = false;
    window.location.reload();
  }

  // ------------------------------------------------------------ accueil

  function initAccueil() {
    var form = document.getElementById("formation-connexion");
    if (!form) return;
    var msg = document.getElementById("formation-message");
    var bouton = form.querySelector("button[type=submit]");
    var tel = form.elements.tel4;
    tel.addEventListener("input", function () {
      tel.value = tel.value.replace(/\D/g, "").slice(0, 4);
    });
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var email = form.elements.email.value.trim();
      var tel4 = tel.value.trim();
      if (!email || !/^\d{4}$/.test(tel4)) {
        msg.textContent = "Saisissez votre adresse e-mail et les 4 derniers chiffres de votre téléphone mobile.";
        return;
      }
      bouton.disabled = true;
      msg.textContent = "";
      F.api("/api/connexion", {email: email, tel4: tel4}).then(function (r) {
        bouton.disabled = false;
        var d = r.data || {};
        if (r.status === 200 && d.ok) {
          window.location.href = BASE + "/test";
        } else if (r.status === 401 || r.status === 429) {
          msg.textContent = d.message || "Ces informations ne correspondent à aucune candidature.";
        } else if (r.status === 403 && d.fenetre === "dispense") {
          msg.textContent = d.message || "Vous êtes dispensé de ce test.";
        } else if (r.status === 403) {
          msg.textContent = {
            avant: "Le test n'est pas encore ouvert.",
            apres: "Le test est fermé.",
            non_configure: "Le test n'est pas encore disponible."
          }[d.fenetre] || "Le test n'est pas ouvert en ce moment.";
        } else {
          msg.textContent = "Service momentanément indisponible, réessayez dans un instant.";
        }
      });
    });
  }

  // ------------------------------------------------------------ test : ecrans

  var DEROULE = [
    {id: "brief", h: "20:55", t: "Prise de poste"},
    {id: "radio", h: "21:15", t: "Le canal radio"},
    {id: "appel", h: "21:45", t: "Le 38 17"},
    {id: "mc", h: "22:30", t: "La main courante"},
    {id: "patrouilles", h: "23:30", t: "Les patrouilles"},
    {id: "acces", h: "01:30", t: "Contrôle d'accès"},
    {id: "logique", h: "03:00", t: "La relève"},
    {id: "situations", h: "05:00", t: "Le pic du matin"},
    {id: "fin", h: "06:00", t: "Fin de vacation"}
  ];
  var EPREUVES = ["radio", "appel", "mc", "patrouilles", "acces", "logique", "situations"];

  // Rappel permanent (texte fixe, aucune donnee) : qui est qui sur le canal Sud-Est.
  var QUI_FAIT_QUOI = "<details class=\"qfq\" open><summary>Qui fait quoi</summary><ul>" +
    "<li><b>Vous</b> : PC Org (indicatif radio), l'opérateur du PC Organisation chargé du département Sud-Est.</li>" +
    "<li><b>Patrouille</b> 1, 2, 3… : sécurité (bagarre, intrusion, personne agressive).</li>" +
    "<li><b>Tango</b> 1, 2… : technique (barrière, éclairage, électricité).</li>" +
    "<li><b>Secours</b> 1, 2… : blessés, malaises.</li>" +
    "<li><b>Moto</b> 1, 2… : circulation, parkings.</li>" +
    "<li><b>Placiers du Houx</b>, <b>Camping du Houx</b>, <b>Porte Est</b> : postes fixes du département Sud-Est." +
    " Eux aussi vous appellent.</li>" +
    "<li><b>Chef de poste Tribune 40</b>, <b>Porte Nord</b>… : postes d'autres départements.</li></ul></details>";

  var stage = null, etat = null, courant = null, avisMontre = false;

  function etape(id) {
    for (var i = 0; i < DEROULE.length; i++) if (DEROULE[i].id === id) return DEROULE[i];
    return {id: id, h: "", t: ""};
  }

  function etatEpreuve(id) {
    var l = (etat && etat.epreuves) || [];
    for (var i = 0; i < l.length; i++) if (l[i].id === id) return l[i].etat;
    return "a_faire";
  }

  function coef() {
    var c = etat && Number(etat.coef);
    return c && isFinite(c) && c > 0 ? c : 1;
  }

  function dessinerNav() {
    var nav = document.getElementById("f-nav");
    if (!nav) return;
    var html = "<div class=\"navlabel\">Déroulé de la nuit</div><ol>";
    DEROULE.forEach(function (g) {
      var s = "";
      if (EPREUVES.indexOf(g.id) >= 0) {
        var e = etatEpreuve(g.id);
        if (e === "terminee") s = "<span class=\"s done\" aria-label=\"faite\">✓</span>";
        else if (e === "abandonnee") s = "<span class=\"s\" aria-label=\"interrompue\">–</span>";
        else if (e === "passee") s = "<span class=\"s\" aria-label=\"passée\">»</span>";
        else s = "<span class=\"s\" aria-hidden=\"true\">·</span>";
      }
      var titre = "<span class=\"t\">" + F.esc(g.t) + "</span>";
      // Compte test : chaque epreuve du deroule est un bouton pour y aller directement.
      if (compteTest() && EPREUVES.indexOf(g.id) >= 0) {
        titre = "<button type=\"button\" class=\"t aller\" data-aller=\"" + g.id + "\" title=\"Aller à cette épreuve " +
          "(compte test)\">" + F.esc(g.t) + "</button>";
      }
      html += "<li" + (g.id === courant ? " aria-current=\"step\"" : "") + "><span class=\"h\">" + g.h +
        "</span>" + titre + s + "</li>";
    });
    html += "</ol>";
    if (compteTest()) {
      html += "<p class=\"compte-test\">Compte test : cliquez sur une épreuve pour y aller.</p>" +
        btn("f-raz", "ghost raz", "raz", "Remise à zéro");
    }
    nav.innerHTML = html;
    if (compteTest() && !nav.dataset.ecoute) {
      nav.dataset.ecoute = "1";  // un seul ecouteur : la nav est redessinee a chaque ecran
      nav.addEventListener("click", function (ev) {
        var b = ev.target.closest ? ev.target.closest("button") : null;
        if (!b || b.disabled) return;
        if (b.id === "f-raz") actionTest(b, "/api/test/remise-a-zero");
        else if (b.getAttribute("data-aller")) actionTest(b, "/api/test/aller/" + b.getAttribute("data-aller"));
      });
    }
  }

  function compteTest() { return !!(etat && etat.peut_passer === true); }

  // Compte test : saut vers une epreuve ou remise a zero, puis l'ecran qui en decoule.
  // L'epreuve en cours est abandonnee cote client (minuteurs arretes) : le serveur l'a passee.
  function actionTest(bouton, chemin) {
    bouton.disabled = true;
    F.api(chemin, {}).then(function (r) {
      if (r.status === 200 && r.data && r.data.ok) {
        F.toutArreter();
        garde = false;
        avisMontre = true;  // pas d'avis « épreuve interrompue » pour un saut volontaire
        aller(r.data.etat);
        return;
      }
      bouton.disabled = false;
      F.toast("Action impossible pour le moment.");
    });
  }

  // Prepare l'ecran `id` : nav, horloge, en-tete et corps vides. Renvoie le corps.
  function ecran(id) {
    F.toutArreter();
    courant = id;
    var g = etape(id);
    var horloge = document.getElementById("f-horloge");
    if (horloge && g.h) horloge.textContent = g.h;
    dessinerNav();
    var aide = id === "brief" || EPREUVES.indexOf(id) >= 0 ? QUI_FAIT_QUOI : "";
    stage.innerHTML = "<div id=\"f-tete\"></div>" + aide + "<div id=\"f-corps\"></div>";
    window.scrollTo(0, 0);
    stage.scrollTop = 0;  // ecran ajuste a la fenetre : c'est le bloc principal qui defile
    return document.getElementById("f-corps");
  }

  F.entete = function (lead, chrono, eyebrow) {
    var tete = document.getElementById("f-tete");
    if (!tete) return;
    var ancien = document.getElementById("f-timer");
    var texteTimer = ancien ? ancien.textContent : "--:--";
    var bas = ancien ? ancien.classList.contains("low") : false;
    var g = etape(courant);
    var k = EPREUVES.indexOf(courant);
    var eb = eyebrow != null ? eyebrow : g.h + (k >= 0 ? " · épreuve " + (k + 1) + " / " + EPREUVES.length : "");
    var html = "<div class=\"stage-head\"><div><div class=\"eyebrow\">" + F.esc(eb) + "</div>" +
      "<h2 tabindex=\"-1\">" + F.esc(g.t) + "</h2>" +
      (lead ? "<p class=\"lead\">" + F.esc(lead) + "</p>" : "") + "</div>" +
      (chrono ? "<div class=\"timer\" id=\"f-timer\" role=\"timer\" aria-label=\"Temps restant\">" + F.esc(texteTimer) + "</div>" : "") +
      "</div>";
    if (k >= 0) {
      html += "<p class=\"garde\">Ne rechargez pas la page et n'utilisez pas le bouton retour : " +
        "l'épreuve en cours serait perdue et comptée en l'état.</p>";
    }
    tete.innerHTML = html;
    var t = document.getElementById("f-timer");
    if (t && bas) t.classList.add("low");
  };

  // Focus sur le premier element utile apres un nouveau rendu (clavier, lecteur d'ecran).
  F.focus = function (el) {
    if (el && el.focus) el.focus({preventScroll: true});
  };

  function focaliserTitre() {
    var h = stage.querySelector("h2");
    if (h) h.focus({preventScroll: true});
  }

  // Compte a rebours visible, calcule sur le temps ecoule depuis `depart` (performance.now()).
  F.chrono = function (totalMs, depart, groupe, fin) {
    var finie = false;
    var dessiner = function () {
      var reste = totalMs - (performance.now() - depart);
      var el = document.getElementById("f-timer");
      if (el) {
        el.textContent = F.mmss(reste);
        el.classList.toggle("low", reste <= 10000);
      }
      if (reste <= 0 && !finie) {
        finie = true;
        if (fin) fin();
      }
    };
    dessiner();
    groupe.every(dessiner, 250);
  };

  // ------------------------------------------------------------ test : parcours

  function aller(e) {
    if (perdue) return;
    etat = e || etat;
    if (!etat || etat.statut === "non_commence") return avertissement();
    if (etat.statut === "terminee" || etat.statut === "interrompue") return fin();
    if (etat.statut !== "en_cours") return fin();
    var id = etat.epreuve_courante;
    if (!id) return fin();
    if (etatEpreuve(id) === "en_cours") {
      // Epreuve ouverte sans page pour la jouer : on la clot, jamais de second essai.
      return cloreOrpheline(id);
    }
    if (id === "radio" && etatEpreuve("radio") === "a_faire") return priseDePoste();
    return introEpreuve(id);
  }

  function rafraichir() {
    return F.api("/api/etat").then(function (r) {
      if (r.status === 200 && r.data && r.data.ok) { aller(r.data.etat); return; }
      if (perdue) return;
      var corps = ecran(courant || "brief");
      F.entete("");
      corps.innerHTML = "<p>Impossible de joindre le serveur.</p><div class=\"row actions\">" +
        btn("f-reessai", "", "reessayer", "Réessayer") + "</div>";
      document.getElementById("f-reessai").onclick = rafraichir;
    });
  }

  function cloreOrpheline(id) {
    F.api("/api/epreuve/" + id + "/fin", {}).then(function (r) {
      if (r.status === 200 && r.data && r.data.ok) aller(r.data.etat);
      else rafraichir();
    });
  }

  function avertissement() {
    var corps = ecran("brief");
    F.entete("Lisez attentivement : ces règles s'appliquent dès que vous cliquez sur « Commencer ».",
             false, "AVANT DE COMMENCER");
    var h2 = stage.querySelector("h2");
    if (h2) h2.textContent = "Avertissement";
    corps.innerHTML =
      "<div class=\"rules\"><h3>Une seule fois</h3><ul>" +
      "<li>Vous ne passerez ce test <b>qu'une seule fois</b> : il n'y a aucune possibilité de recommencer.</li>" +
      "<li>Toute épreuve interrompue (fermeture de la page, rechargement, coupure de connexion) est " +
      "<b>perdue et comptée en l'état</b>. Elle ne sera pas rejouée.</li>" +
      "<li>7 épreuves, dans l'ordre, sans retour en arrière. Ne rechargez pas la page et n'utilisez pas " +
      "le bouton retour du navigateur.</li></ul></div>" +
      "<div class=\"rules\"><h3>Votre installation</h3><ul>" +
      "<li>Au calme, seul, sur un ordinateur ou une tablette en mode paysage. Pas de téléphone.</li>" +
      "<li>Une connexion stable : de préférence filaire ou un bon Wi-Fi. Évitez le partage de connexion 4G.</li>" +
      "<li>Batterie branchée, notifications coupées.</li>" +
      "<li>Environ 25 minutes devant vous, sans interruption.</li>" +
      "<li>Le test est parlé (radio, appels) : un casque ou des haut-parleurs, volume réglé. Le texte " +
      "s'affiche aussi à l'écran.</li></ul></div>" +
      "<label class=\"accord\"><input type=\"checkbox\" id=\"f-accord\"><span>J'ai compris que je ne peux " +
      "passer ce test qu'une seule fois. Je le fais seul, sur un ordinateur, dans un endroit calme, et j'ai " +
      "devant moi environ 25 minutes sans interruption.</span></label>" +
      "<div class=\"row actions\">" + btn("f-commencer", "big", "suivant", "Commencer").replace("type=\"button\"", "type=\"button\" disabled") + "</div>" +
      "<div id=\"f-confirmer\"></div><p class=\"erreur\" id=\"f-erreur\" role=\"alert\"></p>";
    var accord = document.getElementById("f-accord");
    var bouton = document.getElementById("f-commencer");
    var zone = document.getElementById("f-confirmer");
    var erreur = document.getElementById("f-erreur");
    accord.onchange = function () {
      bouton.disabled = !accord.checked;
      if (!accord.checked) zone.innerHTML = "";
    };
    bouton.onclick = function () {
      if (!accord.checked) return;
      zone.innerHTML = "<div class=\"confirmer\" role=\"alertdialog\" aria-labelledby=\"f-conf-t\">" +
        "<p id=\"f-conf-t\"><b>Le test démarre maintenant et ne pourra pas être recommencé.</b> " +
        "Vous êtes prêt ?</p><div class=\"row\">" +
        btn("f-oui", "", "ok", "Oui, je commence") + btn("f-non", "ghost", "non", "Pas encore") + "</div></div>";
      var oui = document.getElementById("f-oui");
      oui.focus();
      document.getElementById("f-non").onclick = function () { zone.innerHTML = ""; bouton.focus(); };
      oui.onclick = function () {
        oui.disabled = true;
        erreur.textContent = "";
        F.api("/api/commencer", {accepte: true}).then(function (r) {
          if (perdue) return;
          if (r.status === 200 && r.data && r.data.ok) { aller(r.data.etat); return; }
          oui.disabled = false;
          if (r.status === 403) {
            erreur.textContent = "Le test n'est pas ouvert en ce moment : il ne peut pas être commencé.";
          } else {
            erreur.textContent = "Service momentanément indisponible, réessayez dans un instant.";
          }
        });
      };
    };
    focaliserTitre();
  }

  function priseDePoste() {
    var corps = ecran("brief");
    F.entete("Samedi soir, grande épreuve de 24 heures. Le public est au maximum, la nuit commence. " +
             "Vous prenez votre poste au PC Organisation pour une vacation de nuit : sept épreuves courtes, " +
             "environ 25 minutes.");
    corps.innerHTML =
      "<div class=\"rules\"><h3>Votre poste cette nuit</h3><ul>" +
      "<li>Vous êtes l'opérateur du PC Organisation chargé du <b>département Sud-Est</b>, sur le canal Sud-Est. " +
      "Votre indicatif radio : <b>PC Org</b>. Vous parlez par radio aux équipes de terrain.</li>" +
      "<li>Procédure radio : <b>Appelé de Appelant, parlez</b>. « PC Org de Patrouille 2, parlez » veut " +
      "dire que Patrouille 2 appelle le PC Org.</li>" +
      "<li>Qui fait quoi : rappelé en haut de chaque épreuve, inutile de l'apprendre par cœur.</li>" +
      "<li>Une personne qui ne répond plus est toujours une urgence vitale.</li></ul></div>" +
      "<div class=\"rules\"><h3>Avant de commencer</h3><ul>" +
      "<li>Toutes les règles sont rappelées à chaque épreuve : aucune connaissance du site ni expérience " +
      "n'est nécessaire.</li>" +
      "<li>Certaines épreuves sont chronométrées. Faites de votre mieux, la perfection n'est pas attendue.</li>" +
      "<li>Chaque épreuve démarre quand vous cliquez sur « Commencer » : prenez le temps de lire ses règles " +
      "avant.</li>" +
      "<li>Le test est parlé : vérifiez votre son maintenant. Le texte s'affiche aussi à l'écran ; le bouton " +
      "« Son » en haut de l'écran coupe les voix.</li></ul></div>" +
      "<div class=\"row actions\">" + btn("f-essai-son", "ghost", "son", "Tester le son") +
      btn("f-poste", "big", "suivant", "Prendre mon poste") +
      "<span class=\"enreg essai-texte\" id=\"f-essai-texte\" role=\"status\"></span></div>";
    document.getElementById("f-essai-son").onclick = function () {
      if (!F.son.actif) {
        F.son.actif = true;
        var b = document.getElementById("f-son");
        if (b) { b.setAttribute("aria-pressed", "true"); F.libelle(b, "son", "Son"); }
      }
      F.voix.jouer("essai.mp3");
      document.getElementById("f-essai-texte").textContent =
        "« PC Org de Patrouille 2, parlez. Essai radio, comment me recevez-vous ? »";
    };
    document.getElementById("f-poste").onclick = function () {
      F.son.chirp();
      introEpreuve("radio");
    };
    focaliserTitre();
  }

  function aEteInterrompue() {
    return EPREUVES.some(function (id) { return etatEpreuve(id) === "abandonnee"; });
  }

  function introEpreuve(id) {
    var corps = ecran(id);
    var mod = F.epreuves[id];
    F.entete("");
    var avis = "";
    if (!avisMontre && aEteInterrompue()) {
      avisMontre = true;
      avis = "<div class=\"avis\" role=\"status\">Une épreuve a été interrompue : elle est comptée en l'état " +
        "et ne sera pas rejouée. Le test continue à l'épreuve suivante.</div>";
    }
    if (!mod) {
      // Module absent (script non charge) : l'epreuve est ouverte puis close sans action.
      corps.innerHTML = avis + "<div class=\"rules\"><h3>Épreuve indisponible</h3><p>Cette épreuve n'est pas " +
        "disponible pour le moment. Cliquez sur « Continuer » pour passer à la suivante.</p></div>" +
        "<div class=\"row actions\">" + btn("f-go", "", "suivant", "Continuer") + "</div>" +
        "<p class=\"erreur\" id=\"f-erreur\" role=\"alert\"></p>";
      document.getElementById("f-go").onclick = function () { demarrer(id, null); };
      focaliserTitre();
      return;
    }
    var zone = document.createElement("div");
    corps.innerHTML = avis;
    corps.appendChild(zone);
    mod.intro(zone, null, coef());
    // voix de l'epreuve chargees pendant la lecture des regles (noms de fichiers seulement)
    F.api("/api/voix/" + id).then(function (r) {
      if (r.status === 200 && r.data && r.data.ok) F.voix.precharger(r.data.fichiers);
    });
    var row = document.createElement("div");
    row.className = "row actions";
    row.innerHTML = btn("f-go", "big", "jouer", "Commencer l'épreuve");
    corps.appendChild(row);
    var err = document.createElement("p");
    err.className = "erreur";
    err.id = "f-erreur";
    err.setAttribute("role", "alert");
    corps.appendChild(err);
    document.getElementById("f-go").onclick = function () { demarrer(id, mod); };
    boutonPasser(row, id);
    focaliserTitre();
  }

  // Compte test de l'equipe (fictif, essais illimites) : sauter une epreuve pour en essayer une
  // seule. Le serveur refuse (403) pour un vrai candidat, a qui le bouton n'est jamais montre.
  function boutonPasser(row, id) {
    if (!etat || etat.peut_passer !== true) return;
    var b = document.createElement("button");
    b.type = "button";
    b.className = "btn ghost";
    F.libelle(b, "passer", "Passer cette épreuve (compte test)");
    b.onclick = function () {
      b.disabled = true;
      F.api("/api/epreuve/" + id + "/passer", {}).then(function (r) {
        if (r.status === 200 && r.data && r.data.ok) { aller(r.data.etat); return; }
        b.disabled = false;
        rafraichir();
      });
    };
    row.appendChild(b);
  }

  function demarrer(id, mod, essai) {
    essai = essai || 0;
    var bouton = document.getElementById("f-go");
    var err = document.getElementById("f-erreur");
    if (bouton) { bouton.disabled = true; F.libelle(bouton, mod ? "jouer" : "suivant", "Démarrage…"); }
    F.api("/api/epreuve/" + id + "/debut", {}).then(function (r) {
      if (perdue) return;
      if (r.status === 200 && r.data && r.data.ok) {
        F.toutArreter();  // entrainement eventuel
        F.voix.couper();
        F.voix.preparerEnonce(r.data.enonce);  // cles recues : dechiffrement et decodage aussitot
        // Reponse precedente perdue : le serveur renvoie le meme enonce et le temps deja ecoule.
        var ecoule = typeof r.data.ecoule_ms === "number" && r.data.ecoule_ms > 0 ? r.data.ecoule_ms : 0;
        F.t0 = performance.now() - ecoule;
        garde = true;
        var corps = ecran(id);
        var une = false;
        var fini = function () {
          if (une) return;
          une = true;
          terminer(id);
        };
        if (!mod) { fini(); return; }
        try {
          mod.jouer(corps, r.data.enonce, coef(), fini);
        } catch (e) {
          if (window.console) console.error(e);
          fini();
        }
        return;
      }
      if (r.status === 409) { rafraichir(); return; }
      // Reseau coupe ou timeout : l'epreuve a pu demarrer cote serveur. On redemande /debut (le serveur
      // rend le meme enonce a la meme session tant qu'aucune action n'est recue), jamais /etat qui
      // trouverait l'epreuve en cours et la clorait.
      if (aReessayer(r.status) && essai < 8) {
        if (err) err.textContent = "Connexion lente, nouvel essai…";
        setTimeout(function () { demarrer(id, mod, essai + 1); }, attente(essai));
        return;
      }
      if (bouton) { bouton.disabled = false; F.libelle(bouton, mod ? "jouer" : "suivant", mod ? "Commencer l'épreuve" : "Continuer"); }
      if (err) err.textContent = "Service momentanément indisponible, réessayez dans un instant.";
    });
  }

  function terminer(id) {
    F.toutArreter();
    var corps = ecran(id);
    F.entete("Enregistrement de l'épreuve…");
    corps.innerHTML = "<div class=\"result\"><p role=\"status\">Enregistrement en cours, ne fermez pas la page.</p></div>";
    vider(20000).then(function () { envoyerFin(id, 0); });
  }

  function envoyerFin(id, essai) {
    F.api("/api/epreuve/" + id + "/fin", {}).then(function (r) {
      if (perdue) return;
      if (r.status === 200 && r.data && r.data.ok) {
        garde = false;
        etat = r.data.etat;
        return transition(id);
      }
      if (r.status === 409) {
        garde = false;
        return rafraichir();
      }
      if (aReessayer(r.status) && essai < 8) {
        setTimeout(function () { envoyerFin(id, essai + 1); }, attente(essai));
        return;
      }
      var corps = document.getElementById("f-corps");
      if (!corps) return;
      corps.innerHTML = "<div class=\"result\"><p>La fin de l'épreuve n'a pas pu être enregistrée. Vérifiez " +
        "votre connexion puis réessayez.</p><div class=\"row\" style=\"justify-content:center\">" +
        btn("f-reessai", "", "reessayer", "Réessayer") + "</div></div>";
      document.getElementById("f-reessai").onclick = function () { envoyerFin(id, 0); };
    });
  }

  function transition(id) {
    var corps = ecran(id);
    F.entete("Épreuve terminée.");
    var suivante = etat.statut === "en_cours" && etat.epreuve_courante ? etat.epreuve_courante : "fin";
    var g = etape(suivante);
    corps.innerHTML = "<div class=\"result\"><p class=\"fort\">Vos réponses ont été enregistrées.</p>" +
      "<p>" + (suivante === "fin" ? "C'était la dernière épreuve." : "Épreuve suivante : <b>" + F.esc(g.t) + "</b> (" +
      F.esc(g.h) + " dans la vacation).") + "</p>" +
      "<div class=\"row\" style=\"justify-content:center\">" +
      btn("f-suite", "big", "suivant", suivante === "fin" ? "Terminer le test" : "Continuer vers l'épreuve suivante") +
      "</div></div>";
    var b = document.getElementById("f-suite");
    b.onclick = function () { aller(etat); };
    b.focus();
  }

  function fin() {
    garde = false;
    var corps = ecran("fin");
    F.entete("6 h, la relève arrive. Merci pour cette nuit au PC Organisation.");
    var premier = etat && etat.statut === "interrompue"
      ? "Votre test a été interrompu. Les épreuves faites ont été enregistrées et comptent en l'état."
      : "Votre test est terminé et vos réponses ont été enregistrées.";
    corps.innerHTML = "<div class=\"result\"><p class=\"fort\">" + F.esc(premier) + "</p>" +
      "<p>L'équipe de sélection vous contactera par e-mail ; les convocations partent au plus tard le 4 décembre.</p>" +
      "<p>Vous pouvez fermer cette page.</p></div>";
    focaliserTitre();
  }

  function sessionPerdue() {
    if (perdue || !stage) return;
    perdue = true;
    garde = false;
    file = [];
    F.toutArreter();
    courant = null;
    dessinerNav();
    stage.innerHTML = "<div class=\"stage-head\"><div><div class=\"eyebrow\">SESSION</div>" +
      "<h2 tabindex=\"-1\">Session interrompue</h2></div></div>" +
      "<div class=\"result\"><p class=\"fort\">Votre session a été ouverte ailleurs ou a expiré.</p>" +
      "<p>Si le test est ouvert dans un autre onglet ou un autre navigateur, c'est là qu'il continue.</p>" +
      "<div class=\"row\" style=\"justify-content:center\"><a class=\"btn\" href=\"" + F.esc(BASE) + "\">" +
      F.ico("retour") + "<span>Revenir à l'accueil</span></a></div></div>";
    focaliserTitre();
  }

  function initTest() {
    stage = document.getElementById("formation-test");
    if (!stage) return;
    var son = document.getElementById("f-son");
    if (son) {
      son.setAttribute("aria-pressed", String(F.son.actif));
      F.libelle(son, F.son.actif ? "son" : "muet", "Son");
      son.onclick = function () {
        F.son.actif = !F.son.actif;
        son.setAttribute("aria-pressed", String(F.son.actif));
        F.libelle(son, F.son.actif ? "son" : "muet", "Son");
        if (F.son.actif) F.son.chirp(); else F.voix.couper();
      };
    }
    var e = null;
    try { e = JSON.parse(stage.getAttribute("data-etat") || "null"); } catch (x) { e = null; }
    if (!e) { rafraichir(); return; }
    aller(e);
  }

  document.addEventListener("DOMContentLoaded", function () {
    initAccueil();
    initTest();
  });
})();
