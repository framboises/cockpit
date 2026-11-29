/* Epreuve 1 : le canal radio (maquette test_pcorg.html, RENDER.radio).
 * Indicatif PC Org, procedure « Appele de Appelant, parlez » ; le candidat prend
 * les appels a PC Org des postes fixes du Sud-Est, et des moyens mobiles
 * (Patrouille, Tango, Moto) quand le message porte sur un lieu du Sud-Est.
 * Horaires calcules sur le temps ecoule depuis le debut (comme correction.py) :
 * message k affiche de debut_k a fin_k, en ms de jeu x coef ; le creneau d'un
 * message vaut sa cadence, allongee a duree_ms + MARGE_VOIX si sa voix est plus
 * longue. La voix part a l'affichage, le texte s'affiche en meme temps.
 * Une prise envoie {type: "prise", msg, t_ms}. Pendant l'epreuve, retour neutre
 * (« pris », « passé ») : l'enonce ne porte pas la reponse. Entrainement :
 * 2 messages avec retour juste / faux, rien n'est enregistre, rejouable. */
(function () {
  "use strict";
  var F = window.Formation;
  var PREMIER = 800, CADENCE = 8000, CADENCE_PRIO = 6400, SEUIL_PRIO = 2000, MARGE_VOIX = 1500;
  // Meme liste que radio_secteur de formation/banque_pcorg.json.
  var POSTES_FIXES = "Placiers du Houx, Camping du Houx, Porte Est";
  var LIEUX = "Camping du Houx (allées H), Porte Est, parking P7G, Paddock CIK, chemin aux Bœufs";

  function horaires(messages) {
    var t = PREMIER, out = [];
    messages.forEach(function (m) {
      var c = m.priorite ? CADENCE_PRIO : CADENCE;
      if (typeof m.duree_ms === "number") c = Math.max(c, m.duree_ms + MARGE_VOIX);
      out.push({debut: t, fin: t + c});
      t += c;
    });
    return out;
  }

  function regles(coef) {
    return "<div class=\"rules\"><h3>Règles</h3><ul>" +
      "<li>Vous êtes l'opérateur du PC Organisation chargé du <b>département Sud-Est</b>, sur le canal Sud-Est. " +
      "Votre indicatif radio : <b>PC Org</b>.</li>" +
      "<li>Procédure radio : <b>Appelé de Appelant, parlez</b>. « PC Org de Patrouille 2, parlez » veut dire " +
      "que Patrouille 2 appelle le PC Org. Le message suit.</li>" +
      "<li>Le PC Org a plusieurs opérateurs, un par département : tous les appels « PC Org de… » ne sont pas pour " +
      "vous. Prenez seulement :<ul>" +
      "<li>les appels des <b>postes fixes du Sud-Est</b> : " + POSTES_FIXES + ", quel que soit le message ;</li>" +
      "<li>les appels d'une <b>Patrouille</b>, d'un <b>Tango</b> ou d'une <b>Moto</b> seulement si le message " +
      "concerne un <b>lieu du Sud-Est</b> : " + LIEUX + ".</li></ul></li>" +
      "<li>Un appel d'un autre département, ou un échange entre deux équipes (« Tango 2 de Tango 1… ») : ne faites " +
      "rien. C'est le silence radio.</li>" +
      "<li>Pour prendre un message : bouton <b>Je prends</b> ou barre d'espace, pendant qu'il est affiché.</li>" +
      "<li>Un message <b>PRIORITÉ</b> pour vous doit être pris en moins de " + F.secondes(SEUIL_PRIO / 1000 * coef) +
      " secondes.</li>" +
      "<li>Les messages sont dits à voix haute et affichés en même temps.</li></ul></div>";
  }

  // Deroule le canal dans `el`. opts : {t0, groupe, envoyer(action)|null, fin()}
  function canal(el, messages, coef, opts) {
    var g = opts.groupe, t0 = opts.t0, h = horaires(messages), pris = {};
    var juge = !opts.envoyer;  // entrainement : retour juste / faux ; epreuve : retour neutre
    el.innerHTML = "<div class=\"radio\"><div class=\"radio-top\"><span>CANAL SUD-EST · VOUS : PC ORG</span>" +
      "<div class=\"wave\" aria-hidden=\"true\">" + new Array(15).join("<i></i>") + "</div></div>" +
      "<div class=\"live\" aria-live=\"polite\">Écoute du canal…</div>" +
      "<button class=\"take\" type=\"button\">" + F.ico("radio") + "<span>Je prends</span></button>" +
      "<p class=\"rappel\">Pour vous : " + POSTES_FIXES + " ; Patrouille, Tango ou Moto si le lieu est au Sud-Est (" +
      LIEUX + ").</p><ul class=\"log\"></ul></div>";
    var wave = el.querySelector(".wave"), live = el.querySelector(".live");
    var bouton = el.querySelector(".take"), journal = el.querySelector(".log");

    var ecoule = function () { return performance.now() - t0; };
    var noter = function (texte, cls) {
      var li = document.createElement("li");
      li.className = cls;
      li.textContent = texte;
      journal.insertBefore(li, journal.firstChild);
    };
    // Message affiche a l'instant t (ms reelles) : meme regle que correction.py.
    var courant = function (t) {
      var j = t / coef;
      for (var k = 0; k < h.length; k++) if (h[k].debut <= j && j < h[k].fin) return k;
      return -1;
    };
    var prendre = function () {
      var t = ecoule();  // un seul instant : choix du message et t_ms envoye (non arrondi)
      var k = courant(t);
      if (k < 0 || pris[k]) return;
      pris[k] = true;
      var m = messages[k];
      var dt = (t - h[k].debut * coef) / 1000;
      if (opts.envoyer) opts.envoyer({type: "prise", msg: m.id, t_ms: t});
      if (!juge) {
        noter("Pris · " + m.texte, "na");
        F.son.bip(1000, 0.05);
      } else if (m.pour_moi) {
        noter("Pris (" + F.secondes(dt) + " s) · " + m.texte, "ok");
        F.son.bip(1400, 0.05);
      } else {
        noter("Pris à tort · " + m.texte, "ko");
        F.son.bip(220, 0.15, "sawtooth");
      }
    };
    bouton.onclick = prendre;
    g.on(document, "keydown", function (e) {
      if (e.code !== "Space" && e.key !== " ") return;
      // Focus sur un bouton ou un champ : la barre d'espace garde son effet normal
      // (sur « Je prends », le clic natif prend le message).
      var tag = (e.target && e.target.tagName) || "";
      if (/^(INPUT|SELECT|TEXTAREA|BUTTON|SUMMARY|A)$/.test(tag)) return;
      e.preventDefault();
      if (!e.repeat) prendre();
    });

    var afficher = function (k) {
      var m = messages[k];
      live.textContent = m.texte;
      live.classList.toggle("prio", !!m.priorite);
      wave.classList.add("on");
      F.voix.jouer(m.audio);
      g.later(function () { wave.classList.remove("on"); }, typeof m.duree_ms === "number" ? m.duree_ms : 1500);
    };
    var clore = function (k) {
      if (pris[k]) return;
      var m = messages[k];
      if (!juge) noter("Passé · " + m.texte, "na");
      else if (m.pour_moi) noter("Manqué · " + m.texte, "ko");
      else noter("Laissé passer · " + m.texte, "na");
    };
    var depuis = function (msJeu) { return t0 + msJeu * coef - performance.now(); };
    h.forEach(function (x, k) {
      g.later(function () { afficher(k); }, depuis(x.debut));
      g.later(function () { clore(k); }, depuis(x.fin));
    });
    var derniere = h[h.length - 1].fin;
    g.later(function () {
      F.voix.couper();
      live.textContent = "Fin du trafic radio.";
      live.classList.remove("prio");
      bouton.disabled = true;
    }, depuis(derniere));
    g.later(opts.fin, depuis(derniere) + 600);
    return derniere * coef;
  }

  function entrainement(el, coef) {
    var contenu = null, groupe = null;
    el.innerHTML = "<div class=\"entrainement\"><h3>Entraînement</h3><p>Deux messages pour vous exercer. " +
      "Rien n'est enregistré : vous pouvez recommencer autant de fois que vous le souhaitez.</p>" +
      "<div class=\"row\">" + F.btn("", "ghost", "entrainement", "Lancer l'entraînement") + "</div>" +
      "<div class=\"zone\"></div></div>";
    var bouton = el.querySelector("button"), zone = el.querySelector(".zone");
    var lancer = function () {
      if (groupe) groupe.stop();
      groupe = F.groupe();
      F.libelle(bouton, "raz", "Recommencer l'entraînement");
      // l'ecran est ajuste a la fenetre : amener la zone d'entrainement sous les yeux
      setTimeout(function () { F.montrer(zone.parentNode); }, 60);
      canal(zone, contenu, coef, {t0: performance.now(), groupe: groupe, envoyer: null, fin: function () {
        var p = document.createElement("p");
        p.className = "enreg";
        p.textContent = "Entraînement terminé. Vous pouvez le recommencer ou commencer l'épreuve.";
        zone.appendChild(p);
      }});
    };
    bouton.onclick = function () {
      if (contenu) { lancer(); return; }
      bouton.disabled = true;
      F.api("/api/entrainement/radio").then(function (r) {
        bouton.disabled = false;
        if (r.status === 200 && r.data && r.data.ok && r.data.contenu && r.data.contenu.length) {
          contenu = r.data.contenu;
          F.voix.preparerEnonce(contenu);
          lancer();
        } else if (r.status !== 401) {
          zone.innerHTML = "<p class=\"erreur\">Entraînement indisponible pour le moment.</p>";
        }
      });
    };
  }

  F.epreuves.radio = {
    intro: function (el, enonce, coef) {
      F.entete("Le canal est chargé. Prenez vos messages, laissez passer les autres.");
      el.innerHTML = regles(coef) + "<div></div>";
      entrainement(el.lastChild, coef);
    },
    jouer: function (el, enonce, coef, fini) {
      F.entete("Vous êtes PC Org, département Sud-Est. Prenez les appels du Sud-Est, laissez passer les autres.", true);
      var g = F.groupe();
      var total = canal(el, enonce.messages, coef, {
        t0: F.t0, groupe: g, fin: fini,
        envoyer: function (a) { F.action("radio", a); }
      });
      F.chrono(total, F.t0, g);
    }
  };
})();
