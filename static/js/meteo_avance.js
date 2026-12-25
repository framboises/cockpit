// ==========================================================================
// METEO AVANCEE — radar sur la carte, contrainte thermique, vigilance
//
// Trois apports, greffes sur l'existant sans le remplacer :
//   1. une couche radar animee sur la carte (observation puis prevision)
//   2. des sections dans le bloc "Analyse Meteo" : WBGT, vigilance, sols
//   3. une pastille de vigilance dans le bandeau du header
//
// PRINCIPE : aucun calcul meteorologique ici. Les indices de contrainte
// thermique viennent de meteo_thermique.py cote serveur -- une formule qui
// engage une decision d'exploitation doit vivre a un seul endroit, testable,
// et pas etre dupliquee dans du JavaScript.
// ==========================================================================
(function () {
  "use strict";

  var API = {
    analyse: "/api/meteo/analyse",
    vigilance: "/api/meteo/vigilance",
    sequence: "/api/meteo/radar/sequence?minutes=60",
    etat: "/api/meteo/etat"
  };

  // Couleurs de vigilance Meteo-France. Restituees telles quelles : ce sont
  // celles du producteur, on ne les reinterprete pas.
  var VIGILANCE = {
    vert:   { fond: "rgba(0,131,0,0.14)",   trait: "#008300", texte: "Pas de vigilance particuliere" },
    jaune:  { fond: "rgba(245,200,60,0.16)", trait: "#e0b400", texte: "Soyez attentif" },
    orange: { fond: "rgba(245,150,40,0.18)", trait: "#f59628", texte: "Soyez tres vigilant" },
    rouge:  { fond: "rgba(220,50,50,0.20)",  trait: "#dc3232", texte: "Vigilance absolue" }
  };

  var NIVEAUX = {
    normal:          { trait: "#3987e5", libelle: "Normal" },
    vigilance:       { trait: "#e0b400", libelle: "Vigilance" },
    vigilance_haute: { trait: "#f59628", libelle: "Vigilance haute" },
    danger:          { trait: "#dc3232", libelle: "Danger" },
    danger_extreme:  { trait: "#8b1a5a", libelle: "Danger extreme" }
  };

  var etat = { analyse: null, vigilance: null, sequence: null };

  function get(url) {
    return fetch(url).then(function (r) {
      if (!r.ok) throw new Error(url + " -> " + r.status);
      return r.json();
    });
  }

  // Une infobulle vide est pire que pas d'infobulle : le curseur devient un
  // point d'interrogation, l'utilisateur survole, et rien ne vient. C'etait le
  // cas de .wbgt-reserve, dont le title valait [].join(" ; ") -- soit "" --
  // des que le modele n'emettait aucune reserve. Ce helper pose l'attribut ET
  // l'aspect cliquable UNIQUEMENT s'il y a quelque chose a lire.
  function infobulle(element, texte) {
    if (!element) return element;
    var contenu = (texte || "").toString().trim();
    if (!contenu) {
      element.removeAttribute("title");
      element.classList.remove("a-infobulle");
      return element;
    }
    element.setAttribute("title", contenu);
    element.classList.add("a-infobulle");
    return element;
  }

  function el(tag, cls, texte) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (texte !== undefined && texte !== null) n.textContent = String(texte);
    return n;
  }

  function heureCourte(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    return isNaN(d) ? String(iso).slice(11, 16)
                    : String(d.getHours()).padStart(2, "0") + ":" +
                      String(d.getMinutes()).padStart(2, "0");
  }

  // ========================================================================
  // 1. RADAR SUR LA CARTE
  // ========================================================================

  var radar = {
    couche: null, images: [], index: 0, timer: null, actif: false,
    rafraichissement: null
  };

  // La collecte pousse une observation et un run PIAF toutes les 5 minutes.
  // Sans rechargement, un radar laisse ouvert finissait par ne montrer que du
  // passe : les "previsions" chargees a l'ouverture etaient echues.
  var RADAR_RAFRAICHISSEMENT_MS = 5 * 60 * 1000;

  function carte() {
    return (window.CockpitMapView && window.CockpitMapView.getMap)
      ? window.CockpitMapView.getMap() : null;
  }

  function chargerSequence() {
    return get(API.sequence).then(function (d) {
      etat.sequence = d;
      radar.images = d.images || [];
      return d;
    });
  }

  function indexDerniereObservation() {
    var derniere = 0;
    radar.images.forEach(function (im, i) { if (im.flux === "observation") derniere = i; });
    return derniere;
  }

  function rafraichirSequence() {
    if (!radar.actif) return;
    var courante = radar.images[radar.index];
    chargerSequence().then(function () {
      if (!radar.actif || !radar.images.length) return;
      // Meme instant et meme flux dans la nouvelle sequence : l'operateur qui
      // regardait "+30 min" ne doit pas etre renvoye ailleurs. Si cet instant
      // est sorti de la fenetre glissante, on se recale sur le present.
      var cible = -1;
      if (courante) {
        radar.images.forEach(function (im, i) {
          if (cible < 0 && im.flux === courante.flux && im.valid_at === courante.valid_at) cible = i;
        });
      }
      var curseur = document.querySelector("#radar-barre .radar-curseur");
      if (curseur) curseur.max = Math.max(0, radar.images.length - 1);
      afficherImage(cible >= 0 ? cible : indexDerniereObservation());
    }).catch(function (e) {
      // On garde la sequence precedente : mieux vaut des images un peu
      // anciennes qu'une carte qui se vide sur une erreur passagere.
      console.warn("[Meteo] rafraichissement radar:", e);
    });
  }

  function afficherImage(i) {
    var m = carte();
    if (!m || !radar.images.length) return;
    i = ((i % radar.images.length) + radar.images.length) % radar.images.length;
    radar.index = i;
    var image = radar.images[i];
    // Chaque image sur SA grille : la zone de collecte a pu changer entre deux
    var b = image.bbox;
    var bornes = [[b.south, b.west], [b.north, b.east]];

    if (!radar.couche) {
      radar.couche = L.imageOverlay(image.url, bornes, {
        opacity: 0.72, interactive: false, zIndex: 450
      }).addTo(m);
    } else {
      radar.couche.setUrl(image.url);
      radar.couche.setBounds(bornes);
    }
    majBarreRadar(image);
    // La couche Vent (meteo_vent.js) suit le meme curseur en mode Pluie + Vent.
    document.dispatchEvent(new CustomEvent("cockpit:radar-image", {
      detail: { valid_at: image.valid_at, flux: image.flux }
    }));
  }

  function majBarreRadar(image) {
    var barre = document.getElementById("radar-barre");
    if (!barre || !image) return;
    var prevision = image.flux === "prevision";
    barre.querySelector(".radar-heure").textContent = heureCourte(image.valid_at);
    var badge = barre.querySelector(".radar-type");
    badge.textContent = prevision
      ? ("prevision +" + (image.echeance_min || "?") + " min")
      : "observation";
    badge.style.color = prevision ? "#f59628" : "#3987e5";
    var curseur = barre.querySelector(".radar-curseur");
    if (curseur) curseur.value = radar.index;
    var maxi = barre.querySelector(".radar-max");
    if (maxi) {
      maxi.textContent = (image.max_mmh > 0)
        ? (image.max_mmh.toFixed(1) + " mm/h") : "pas de precipitation";
    }
  }

  // Echelle de tools/Meteo/grille.py (PALETTE_MMH) : la-bas chaque couleur va
  // JUSQU'A sa borne, ici `de` est la borne BASSE. La premiere couleur de la
  // palette (sous 0,2 mm/h) n'est jamais dessinee. A modifier EN MEME TEMPS que
  // la palette de rendu et LEGENDE d'ecrans_radar.js, sinon la legende ment.
  var LEGENDE_RADAR = [
    { de: 0.2, rgb: "100,170,255" },
    { de: 1,   rgb: "50,120,245" },
    { de: 2.5, rgb: "40,200,120" },
    { de: 5,   rgb: "245,220,60" },
    { de: 10,  rgb: "250,150,40" },
    { de: 20,  rgb: "235,60,50" },
    { de: 40,  rgb: "170,30,110" },
    { de: 80,  rgb: "110,20,130" }
  ];

  function majBoutonsLecture() {
    var enCours = !!radar.timer;
    var play = document.getElementById("radar-play");
    var pause = document.getElementById("radar-pause");
    if (play) play.classList.toggle("active", enCours);
    if (pause) pause.classList.toggle("active", !enCours);
  }

  function jouer() {
    arreter();
    radar.timer = setInterval(function () { afficherImage(radar.index + 1); }, 550);
    majBoutonsLecture();
  }

  function arreter() {
    if (radar.timer) { clearInterval(radar.timer); radar.timer = null; }
    majBoutonsLecture();
  }

  function construireLegende() {
    var legende = el("div", "radar-legende");
    legende.appendChild(el("span", "radar-legende-titre", "mm/h"));
    var echelle = el("div", "radar-legende-echelle");
    LEGENDE_RADAR.forEach(function (c) {
      var case_ = el("div", "radar-legende-case");
      case_.appendChild(el("span", "radar-legende-couleur")).style.background = "rgb(" + c.rgb + ")";
      case_.appendChild(el("span", "radar-legende-valeur", String(c.de).replace(".", ",")));
      echelle.appendChild(case_);
    });
    legende.appendChild(echelle);
    return legende;
  }

  function basculerRadar() {
    var m = carte();
    if (!m) { return; }
    if (radar.actif) {
      arreter();
      if (radar.rafraichissement) {
        clearInterval(radar.rafraichissement);
        radar.rafraichissement = null;
      }
      if (radar.couche) { m.removeLayer(radar.couche); radar.couche = null; }
      radar.actif = false;
      majBoutonRadar();
      var barre = document.getElementById("radar-barre");
      if (barre) barre.style.display = "none";
      document.dispatchEvent(new CustomEvent("cockpit:radar-etat", { detail: { actif: false } }));
      return Promise.resolve(false);
    }
    return chargerSequence().then(function () {
      if (!radar.images.length) {
        if (window.showToast) window.showToast("Aucune image radar disponible", "error");
        return;
      }
      radar.actif = true;
      construireBarre();
      // On demarre sur la derniere observation, pas sur la premiere image :
      // c'est l'instant present qui interesse, le passe se rejoue ensuite.
      afficherImage(indexDerniereObservation());
      majBoutonRadar();
      if (radar.rafraichissement) clearInterval(radar.rafraichissement);
      radar.rafraichissement = setInterval(rafraichirSequence, RADAR_RAFRAICHISSEMENT_MS);
      document.dispatchEvent(new CustomEvent("cockpit:radar-etat", { detail: { actif: true } }));
      return true;
    }).catch(function (e) {
      console.error("[Meteo] sequence radar:", e);
      if (window.showToast) window.showToast("Radar indisponible", "error");
      return false;
    });
  }

  // Pilotage par la couche Vent (bascule Pluie / Vent / Rafales / Pluie + Vent).
  window.CockpitMeteoRadar = {
    actif: function () { return radar.actif; },
    activer: function () { return Promise.resolve(radar.actif ? true : basculerRadar()); },
    desactiver: function () { return Promise.resolve(radar.actif ? basculerRadar() : false); },
    majBouton: majBoutonRadar
  };

  function majBoutonRadar() {
    var b = document.getElementById("radar-toggle");
    if (!b) return;
    // "active" et non "actif" : c'est la classe que style.css applique deja
    // aux autres bascules de la carte (.cockpit-tile-switcher .tile-btn.active).
    // Bouton unique de la meteo sur la carte (pluie, vent, rafales, nuages) :
    // actif des qu'une des couches l'est.
    var vent = window.CockpitMeteoVent && window.CockpitMeteoVent.actif();
    b.classList.toggle("active", radar.actif || !!vent);
    b.title = (radar.actif || vent) ? "Masquer la météo de la carte"
                                    : "Météo sur la carte : pluie, vent, rafales, nuages";
  }

  function construireBarre() {
    var existante = document.getElementById("radar-barre");
    if (existante) {
      // La sequence est rechargee a chaque ouverture : son nombre d'images
      // varie avec la fenetre glissante, le curseur doit suivre.
      var c = existante.querySelector(".radar-curseur");
      if (c) c.max = Math.max(0, radar.images.length - 1);
      existante.style.display = "flex";
      return;
    }

    var conteneur = document.getElementById("cockpit-map");
    if (!conteneur) return;

    var barre = el("div", "radar-barre");
    barre.id = "radar-barre";

    var play = el("button", "radar-btn");
    play.id = "radar-play";
    play.title = "Lecture";
    play.appendChild(el("span", "material-symbols-outlined", "play_arrow"));
    play.addEventListener("click", jouer);

    var pause = el("button", "radar-btn active");
    pause.id = "radar-pause";
    pause.title = "Pause";
    pause.appendChild(el("span", "material-symbols-outlined", "pause"));
    pause.addEventListener("click", arreter);

    var curseur = document.createElement("input");
    curseur.type = "range";
    curseur.className = "radar-curseur";
    curseur.min = 0;
    curseur.max = Math.max(0, radar.images.length - 1);
    curseur.value = 0;
    curseur.addEventListener("input", function () {
      arreter();
      afficherImage(parseInt(curseur.value, 10));
    });

    var infos = el("div", "radar-infos");
    infos.appendChild(el("span", "radar-heure", "--:--"));
    infos.appendChild(el("span", "radar-type", ""));
    infos.appendChild(el("span", "radar-max", ""));

    var source = el("span", "radar-source", "Source : Meteo-France");

    var controles = el("div", "radar-ligne");
    controles.appendChild(play);
    controles.appendChild(pause);
    controles.appendChild(curseur);
    controles.appendChild(infos);

    var bas = el("div", "radar-ligne radar-ligne-bas");
    bas.appendChild(construireLegende());
    bas.appendChild(source);

    barre.appendChild(controles);
    barre.appendChild(bas);
    conteneur.appendChild(barre);

    // Leaflet capte les evenements souris : sans cela, deplacer le curseur
    // ferait glisser la carte.
    if (window.L && L.DomEvent) {
      L.DomEvent.disableClickPropagation(barre);
      L.DomEvent.disableScrollPropagation(barre);
    }
  }

  function poserBoutonRadar() {
    var m = carte();
    if (!m || document.getElementById("radar-toggle")) return;

    // Memes classes que les autres bascules de la carte (map_view.js:234) :
    // cockpit-tile-switcher + tile-btn, dont l'etat .active est deja style
    // dans style.css. Rien a redupliquer, et le bouton suit automatiquement
    // toute evolution du theme.
    var controle = L.control({ position: "topright" });
    controle.onAdd = function () {
      var div = L.DomUtil.create("div", "leaflet-bar cockpit-tile-switcher cockpit-radar-ctrl");
      var bouton = document.createElement("button");
      bouton.className = "tile-btn";
      bouton.id = "radar-toggle";
      bouton.title = "Météo sur la carte : pluie, vent, rafales, nuages";
      var icone = el("span", "material-symbols-outlined", "partly_cloudy_day");
      icone.style.fontSize = "20px";
      bouton.appendChild(icone);
      div.appendChild(bouton);
      L.DomEvent.disableClickPropagation(div);
      // Un seul bouton : meteo_vent.js choisit la couche (dernier mode utilise)
      bouton.addEventListener("click", function () {
        if (window.CockpitMeteoVent && window.CockpitMeteoVent.bouton) window.CockpitMeteoVent.bouton();
        else basculerRadar();
      });
      return div;
    };
    controle.addTo(m);
  }

  // ========================================================================
  // 2. SECTIONS DU BLOC ANALYSE METEO
  // ========================================================================

  function sectionVigilance(v) {
    var s = el("section", "meteo-section");
    var titre = el("h4", null, "Vigilance Meteo-France — Sarthe");
    s.appendChild(titre);

    if (!v || !v.disponible) {
      s.appendChild(el("p", "meteo-vide", "Aucun bulletin collecte."));
      return s;
    }

    // La pastille porte la couleur DU JOUR, pas le maximum de toutes les
    // echeances. Elle prenait le maximum : un jaune annonce pour demain faisait
    // afficher "jaune" ici pendant que la jauge du cockpit disait "vert" pour
    // le meme instant. Les deux lisent desormais couleur_jour, calculee une
    // seule fois cote serveur (meteo.niveau_vigilance).
    var couleurJour = v.couleur_jour || "vert";
    var couleurMax = v.couleur_max || couleurJour;
    var style = VIGILANCE[couleurJour] || VIGILANCE.vert;

    var carte_ = el("div", "vigilance-carte");
    carte_.style.background = style.fond;
    carte_.style.borderLeft = "4px solid " + style.trait;

    var entete = el("div", "vigilance-entete");
    var pastille = el("span", "vigilance-pastille", couleurJour.toUpperCase());
    pastille.style.background = style.trait;
    entete.appendChild(pastille);
    entete.appendChild(el("span", "vigilance-libelle", style.texte));
    entete.appendChild(el("span", "vigilance-quand", "en cours"));

    // Ce qui monte plus tard s'annonce, sans jamais remplacer l'etat courant.
    if (couleurMax !== couleurJour) {
      var suite = el("span", "vigilance-a-venir",
        "annonce : " + couleurMax.toUpperCase() + " a venir");
      suite.style.color = (VIGILANCE[couleurMax] || {}).trait || "inherit";
      entete.appendChild(suite);
    }
    carte_.appendChild(entete);

    (v.echeances || []).forEach(function (p) {
      var ligne = el("div", "vigilance-periode" + (p.courante ? " courante" : ""));
      var quand = p.echeance === "J" ? "Aujourd'hui" : "Demain";
      var titre = el("strong", null, quand + (p.courante ? " (en cours)" : ""));
      ligne.appendChild(titre);
      var pastilleP = el("span", "vigilance-pastille-mini", (p.couleur || "vert").toUpperCase());
      pastilleP.style.background = (VIGILANCE[p.couleur] || VIGILANCE.vert).trait;
      ligne.appendChild(pastilleP);
      if (!(p.phenomenes || []).length) {
        ligne.appendChild(el("span", "vigilance-phen", "aucun phenomene signale"));
      } else {
        p.phenomenes.forEach(function (nom) {
          var tag = el("span", "vigilance-phen", nom);
          tag.style.color = (VIGILANCE[p.couleur] || {}).trait || "inherit";
          tag.style.fontWeight = "600";
          ligne.appendChild(tag);
        });
      }
      carte_.appendChild(ligne);
    });

    // Regle non negociable : l'horodatage accompagne toujours la valeur, et
    // un bulletin perime se declare tel plutot que de passer pour courant.
    var pied = el("div", "vigilance-pied");
    pied.textContent = "Bulletin du " + (v.update_time || "?") +
      (v.age_h !== null && v.age_h !== undefined ? "  (il y a " + v.age_h + " h)" : "");
    // La peremption vient du serveur (meteo.etat_vigilance), etablie sur la
    // validite que Meteo-France publie dans le bulletin. Elle reposait ici sur
    // un seuil d'age de 6 h, qui declarait perime un bulletin courant tous les
    // jours de midi a 16 h -- les publications sont a 6 h et 16 h locales.
    if (v.perime) {
      pied.textContent += "  —  PERIME (validite depassee), a ne pas utiliser tel quel";
      pied.style.color = "#dc3232";
      pied.style.fontWeight = "700";
    } else if (v.retard_collecte) {
      // Couvre encore l'instant present, mais plus confirme depuis un cycle
      // de publication : une reactualisation a pu passer inapercue.
      pied.textContent += "  —  NON RAFRAICHIE, verifier la collecte";
      pied.style.color = "#f59628";
      pied.style.fontWeight = "700";
    } else if (v.valide_jusqua) {
      pied.textContent += "  ·  valide jusqu a " +
        String(v.valide_jusqua).slice(11, 16) + " UTC";
    }
    carte_.appendChild(pied);
    s.appendChild(carte_);
    return s;
  }

  // Le champ wbgt_fiabilite vaut "sous_estime", "surestime" ou "hors_domaine".
  // Affiche tel quel, c'est du jargon interne ; explique, c'est une reserve
  // utile a qui doit decider d'une rotation d'equipes.
  var LIBELLE_FIABILITE = {
    sous_estime: "indice probablement sous-estime",
    surestime: "indice probablement surestime",
    hors_domaine: "hors domaine de validite"
  };
  var EXPLICATION_FIABILITE = {
    sous_estime: "L'approximation employee minore l'indice dans ces conditions : "
      + "la contrainte reelle est probablement superieure a la valeur affichee.",
    surestime: "L'approximation employee majore l'indice dans ces conditions : "
      + "la contrainte reelle est probablement inferieure a la valeur affichee.",
    hors_domaine: "Conditions hors du domaine ou l'approximation a ete etablie : "
      + "la valeur est indicative et ne doit pas fonder seule une decision."
  };

  function sectionThermique(analyse) {
    var s = el("section", "meteo-section");
    s.appendChild(el("h4", null, "Contrainte thermique — WBGT"));

    s.appendChild(el("p", "meteo-note",
      "WBGT approche a partir de la temperature et de l'humidite (methode du " +
      "Bureau of Meteorology australien), temperature humide selon Stull (2011). " +
      "Le rayonnement et le vent n'entrent pas dans ce calcul : l'indice est " +
      "signale comme surestime la nuit, par vent soutenu ou par forte humidite."));

    var grille = el("div", "wbgt-jours");
    (analyse.jours || []).forEach(function (jour) {
      var ct = jour.contrainte;
      if (!ct || !ct.pic) return;
      var niveau = NIVEAUX[ct.pic.wbgt_niveau] || NIVEAUX.normal;

      var carte_ = el("div", "wbgt-jour ouvrable");
      carte_.style.borderTop = "3px solid " + niveau.trait;
      // Ces cartes portent une date et ressemblent a des onglets : elles
      // n'etaient pourtant liees a rien, et cliquer dessus ne faisait rien.
      // Elles ouvrent desormais le detail du jour, comme les vignettes de la
      // barre laterale.
      carte_.setAttribute("role", "button");
      carte_.setAttribute("tabindex", "0");
      infobulle(carte_, "Ouvrir le detail du " + jour.date);
      carte_.addEventListener("click", function () {
        if (window.openMeteoModal) window.openMeteoModal(jour.date);
      });
      carte_.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          if (window.openMeteoModal) window.openMeteoModal(jour.date);
        }
      });
      carte_.appendChild(el("div", "wbgt-date", jour.date));
      var val = el("div", "wbgt-valeur", ct.pic.wbgt_c + " °C");
      val.style.color = niveau.trait;
      carte_.appendChild(val);
      carte_.appendChild(el("div", "wbgt-niveau", niveau.libelle));
      carte_.appendChild(el("div", "wbgt-detail", "pic a " + ct.pic.heure));

      if (ct.heures_au_dessus > 0) {
        carte_.appendChild(el("div", "wbgt-plage",
          ct.heures_au_dessus + " h >= " + ct.seuil_vigilance + " °C  (" +
          ct.debut + " - " + ct.fin + ")"));
      }
      if (ct.pic.wbgt_consigne) {
        carte_.appendChild(el("div", "wbgt-consigne", ct.pic.wbgt_consigne));
      }
      if (ct.pic.wbgt_fiabilite && ct.pic.wbgt_fiabilite !== "bonne") {
        var motifs = (ct.pic.wbgt_reserves || []).filter(function (x) { return x; });
        var res = el("div", "wbgt-reserve", "! " + LIBELLE_FIABILITE[ct.pic.wbgt_fiabilite]
          || ("! " + ct.pic.wbgt_fiabilite));
        // A defaut de motif detaille, l'infobulle explique au moins le mot :
        // "sous_estime" seul n'apprend rien a qui n'a pas ecrit le code.
        infobulle(res, motifs.length ? motifs.join(" ; ")
          : (EXPLICATION_FIABILITE[ct.pic.wbgt_fiabilite] || ""));
        carte_.appendChild(res);
      }
      grille.appendChild(carte_);
    });

    if (!grille.children.length) {
      s.appendChild(el("p", "meteo-vide",
        "Indice non calculable : l'humidite manque sur ces echeances."));
    } else {
      s.appendChild(grille);
    }
    return s;
  }

  function sectionSol(analyse) {
    var s = el("section", "meteo-section");
    s.appendChild(el("h4", null, "Humidite des sols — risque incendie et portance"));
    var sol = analyse.sol;
    if (!sol) {
      s.appendChild(el("p", "meteo-vide", "Aucune donnee SWI collectee."));
      return s;
    }

    s.appendChild(el("p", "meteo-note",
      "SWI : reserve en eau du sol, de 0 (point de fletrissement) a 1 et au-dela " +
      "(sol sature). SSWI sur 10 jours : anomalie par rapport a la normale. " +
      "Maille SAFRAN 8 km du circuit. C'est l'indicateur de secheresse installee, " +
      "la ou un cumul de pluie ne dit rien de la reserve du sol."));

    var ligne = el("div", "sol-ligne");
    function bloc(libelle, valeur, couleur, note, explication) {
      var b = el("div", "sol-bloc");
      b.style.borderLeft = "3px solid " + couleur;
      b.appendChild(el("div", "sol-libelle", libelle));
      var v = el("div", "sol-valeur", valeur);
      v.style.color = couleur;
      b.appendChild(v);
      if (note) b.appendChild(el("div", "sol-note", note));
      // Ces quatre indicateurs sont des sigles : sans explication au survol,
      // ils n'apprennent rien a qui n'a pas lu la documentation SIM2.
      return infobulle(b, explication);
    }

    var swi = sol.swi;
    var couleurSwi = swi < 0.2 ? "#dc3232" : (swi < 0.4 ? "#f59628" : "#008300");
    var etatSwi = swi < 0.2 ? "sols tres secs" : (swi < 0.4 ? "sols secs" : "reserve correcte");
    ligne.appendChild(bloc("SWI", (swi !== null ? swi.toFixed(3) : "--"), couleurSwi, etatSwi,
      "Indice d humidite des sols, de 0 (point de fletrissement, la plante ne peut "
      + "plus extraire d eau) a 1 (capacite au champ) et au-dela si le sol est sature. "
      + "En dessous de 0,2 la reserve utile est quasi epuisee : c est le volet risque "
      + "incendie. Au-dessus de 1, c est la portance des parkings en herbe qui est en jeu. "
      + "Source Meteo-France SIM2, maille SAFRAN 8 km du circuit."));

    var anomalie = sol.sswi_10j;
    var couleurAno = anomalie < -1 ? "#dc3232" : (anomalie < -0.5 ? "#f59628" : "#008300");
    ligne.appendChild(bloc("SSWI 10 j",
      (anomalie !== null ? (anomalie > 0 ? "+" : "") + anomalie.toFixed(2) : "--"),
      couleurAno, anomalie < -1 ? "anomalie marquee" : "dans la normale",
      "Ecart a la normale saisonniere sur dix jours, en ecarts-types. Zero = saison "
      + "ordinaire, -1 = plus sec que neuf annees sur dix. Le SWI dit l etat du sol, "
      + "le SSWI dit si cet etat est inhabituel pour la saison."));

    ligne.appendChild(bloc("ETP", (sol.etp !== null ? sol.etp + " mm" : "--"),
      "#3987e5", "evapotranspiration",
      "Evapotranspiration potentielle du jour : hauteur d eau que le sol et la "
      + "vegetation peuvent perdre. Comparee a la pluie, elle donne le bilan hydrique — "
      + "ETP superieure a la pluie signifie que le sol continue de s assecher."));
    ligne.appendChild(bloc("Pluie", (sol.preliq !== null ? sol.preliq + " mm" : "--"),
      "#3987e5", "sur la maille",
      "Pluie liquide du jour sur la maille SAFRAN de 8 km, et non sur le pluviometre "
      + "du circuit : c est la valeur qui alimente le bilan du sol ci-contre."));

    s.appendChild(ligne);

    // Tendance sur 30 jours, en barres : dit si l'assechement se poursuit.
    var serie = analyse.sol_serie || [];
    if (serie.length > 3) {
      var spark = el("div", "sol-spark");
      var vals = serie.map(function (x) { return x.swi; }).filter(function (x) { return x !== null; });
      var mini = Math.min.apply(null, vals), maxi = Math.max.apply(null, vals);
      var etendue = (maxi - mini) || 1;
      serie.forEach(function (x) {
        var barre = el("div", "sol-barre");
        var h = x.swi === null ? 0 : ((x.swi - mini) / etendue) * 100;
        barre.style.height = Math.max(4, h) + "%";
        barre.style.background = x.swi < 0.2 ? "#dc3232" : (x.swi < 0.4 ? "#f59628" : "#008300");
        infobulle(barre, x.date + " — SWI " + (x.swi !== null ? x.swi.toFixed(3) : "non mesure"));
        spark.appendChild(barre);
      });
      s.appendChild(el("div", "sol-spark-titre", "SWI sur 30 jours"));
      s.appendChild(spark);
    }
    return s;
  }

  function sectionRadar(analyse) {
    var s = el("section", "meteo-section");
    s.appendChild(el("h4", null, "Radar de precipitations"));
    var r = analyse.radar;
    if (!r || !r.png) {
      s.appendChild(el("p", "meteo-vide", "Aucune image radar collectee."));
      return s;
    }
    s.appendChild(el("p", "meteo-note",
      "Lame d'eau observee, maille 500 m, actualisee toutes les 5 minutes. " +
      "L'API ne sert que la derniere image : l'animation du passe n'existe que " +
      "si la collecte n'a pas ete interrompue."));

    var ligne = el("div", "radar-resume");
    ligne.appendChild(el("span", null, "Derniere image : " + heureCourte(r.valid_at)));
    ligne.appendChild(el("span", null,
      r.max_mmh > 0 ? ("maximum " + r.max_mmh + " mm/h sur la zone")
                    : "aucune precipitation detectee"));
    var bouton = el("button", "meteo-bouton", "Afficher sur la carte");
    bouton.addEventListener("click", function () {
      var panneau = document.getElementById("meteo-panel-close");
      if (panneau) panneau.click();
      if (!radar.actif) basculerRadar();
    });
    ligne.appendChild(bouton);
    s.appendChild(ligne);
    return s;
  }

  // ========================================================================
  // MODE DASHBOARD : synthese + table horaire complete
  // ========================================================================

  function tuile(libelle, valeur, note, couleur) {
    var t = el("div", "dash-tuile");
    if (couleur) t.style.borderLeftColor = couleur;
    t.appendChild(el("div", "dash-tuile-libelle", libelle));
    var v = el("div", "dash-tuile-valeur", valeur);
    if (couleur) v.style.color = couleur;
    t.appendChild(v);
    if (note) t.appendChild(el("div", "dash-tuile-note", note));
    return t;
  }

  function synthese(analyse, vigilance) {
    var bloc = el("div", "dash-synthese");
    var jours = analyse.jours || [];
    var heures = [];
    jours.forEach(function (j) { heures = heures.concat(j.heures || []); });
    if (!heures.length) return bloc;

    function extremum(champ, comparateur) {
      var v = heures.map(function (h) { return h[champ]; })
                    .filter(function (x) { return x !== null && x !== undefined; });
      return v.length ? v.reduce(comparateur) : null;
    }
    var tmax = extremum("temperature_c", function (a, b) { return Math.max(a, b); });
    var tmin = extremum("temperature_c", function (a, b) { return Math.min(a, b); });
    var rafale = extremum("vent_rafale_kmh", function (a, b) { return Math.max(a, b); });
    var pluie = heures.reduce(function (s, h) { return s + (h.pluie_mm || 0); }, 0);
    var wbgt = extremum("wbgt_c", function (a, b) { return Math.max(a, b); });

    var vigCouleur = "vert";
    var ordre = ["vert", "jaune", "orange", "rouge"];
    // Meme regle que la pastille et que la jauge du cockpit : l'etat courant.
    if (vigilance && vigilance.couleur_jour) vigCouleur = vigilance.couleur_jour;
    bloc.appendChild(tuile("Vigilance", vigCouleur.toUpperCase(),
      (vigilance && vigilance.perime) ? "bulletin perime" : "Meteo-France",
      (VIGILANCE[vigCouleur] || VIGILANCE.vert).trait));

    bloc.appendChild(tuile("Temperature",
      (tmax !== null ? tmax.toFixed(0) + " °C" : "--"),
      (tmin !== null ? "mini " + tmin.toFixed(0) + " °C" : ""), "#3987e5"));

    var niveauWbgt = NIVEAUX[(heures.filter(function (h) { return h.wbgt_c === wbgt; })[0] || {}).wbgt_niveau] || NIVEAUX.normal;
    bloc.appendChild(tuile("WBGT max",
      (wbgt !== null ? wbgt.toFixed(1) + " °C" : "--"),
      niveauWbgt.libelle, niveauWbgt.trait));

    bloc.appendChild(tuile("Rafale max",
      (rafale !== null ? rafale.toFixed(0) + " km/h" : "--"), "sur 4 jours",
      rafale >= 80 ? "#dc3232" : (rafale >= 60 ? "#f59628" : "#3987e5")));

    bloc.appendChild(tuile("Cumul pluie", pluie.toFixed(1) + " mm", "sur 4 jours",
      pluie >= 30 ? "#f59628" : "#3987e5"));

    // Orage : la foudre declenche une mise a l'abri, pas la pluie.
    var orages = heures.filter(function (h) {
      return h.orage && (h.orage.niveau === "avere" || h.orage.niveau === "possible");
    });
    bloc.appendChild(tuile("Orage",
      orages.length ? orages.length + " h" : "aucun",
      orages.length ? "foudre prevue" : "sur 4 jours",
      orages.length ? "#dc3232" : "#008300"));

    if (analyse.sol && analyse.sol.swi !== null && analyse.sol.swi !== undefined) {
      var swi = analyse.sol.swi;
      bloc.appendChild(tuile("SWI sols", swi.toFixed(3),
        swi < 0.2 ? "tres secs" : (swi < 0.4 ? "secs" : "reserve correcte"),
        swi < 0.2 ? "#dc3232" : (swi < 0.4 ? "#f59628" : "#008300")));
    }
    return bloc;
  }

  var COLONNES = [
    ["heure", "Heure", function (h) { return h.heure; }],
    ["temperature_c", "T °C", function (h) { return fmt(h.temperature_c, 0); }],
    ["tw_c", "Th °C", function (h) { return fmt(h.tw_c, 1); }],
    ["wbgt_c", "WBGT", function (h) { return fmt(h.wbgt_c, 1); }],
    ["humidite_pct", "HR %", function (h) { return fmt(h.humidite_pct, 0); }],
    ["pluie_mm", "Pluie", function (h) { return fmt(h.pluie_mm, 1); }],
    ["vent_moyen_kmh", "Vent", function (h) { return fmt(h.vent_moyen_kmh, 0); }],
    ["vent_rafale_kmh", "Rafale", function (h) { return fmt(h.vent_rafale_kmh, 0); }],
    ["vent_direction", "Dir", function (h) { return h.vent_direction || "--"; }],
    ["nebulosite_pct", "Nuages", function (h) { return fmt(h.nebulosite_pct, 0); }],
    ["rayonnement_wm2", "Soleil", function (h) { return fmt(h.rayonnement_wm2, 0); }],
    ["cape", "CAPE", function (h) { return fmt(h.cape, 0); }],
    ["foudre", "Foudre", function (h) { return fmt(h.foudre, 1); }],
    ["visibilite_m", "Visib km", function (h) {
      return h.visibilite_m == null ? "--" : (h.visibilite_m / 1000).toFixed(1); }],
    ["pression_hpa", "Pression", function (h) { return fmt(h.pression_hpa, 0); }],
    ["source", "Modele", function (h) { return h.source || "--"; }]
  ];

  function fmt(v, d) { return (v === null || v === undefined) ? "--" : Number(v).toFixed(d); }

  // Seuils d'alerte par colonne. La couleur ne porte jamais l'information
  // seule : la valeur reste lisible, la couleur ne fait que la hierarchiser.
  function classeSeuil(cle, h) {
    var v = h[cle];
    if (v === null || v === undefined) return "";
    if (cle === "vent_rafale_kmh") return v >= 80 ? "seuil-critique" : (v >= 60 ? "seuil-danger" : (v >= 40 ? "seuil-vigilance" : ""));
    if (cle === "pluie_mm") return v >= 15 ? "seuil-critique" : (v >= 5 ? "seuil-danger" : (v >= 1 ? "seuil-vigilance" : ""));
    if (cle === "wbgt_c") return v >= 30 ? "seuil-critique" : (v >= 28 ? "seuil-danger" : (v >= 25 ? "seuil-vigilance" : ""));
    if (cle === "temperature_c") return v >= 35 ? "seuil-critique" : (v >= 30 ? "seuil-danger" : (v <= 2 ? "seuil-vigilance" : ""));
    if (cle === "cape") return v >= 2500 ? "seuil-critique" : (v >= 1500 ? "seuil-danger" : (v >= 800 ? "seuil-vigilance" : ""));
    if (cle === "foudre") return v > 0.5 ? "seuil-critique" : (v > 0 ? "seuil-danger" : "");
    if (cle === "visibilite_m") return v < 1000 ? "seuil-critique" : (v < 5000 ? "seuil-danger" : "");
    return "";
  }

  function tableHoraire(jour) {
    var enveloppe = el("div", "dash-table-wrap");
    var table = el("table", "dash-heures");

    var thead = document.createElement("thead");
    var trh = document.createElement("tr");
    COLONNES.forEach(function (c) { trh.appendChild(el("th", null, c[1])); });
    thead.appendChild(trh);
    table.appendChild(thead);

    var tbody = document.createElement("tbody");
    (jour.heures || []).forEach(function (h) {
      var tr = document.createElement("tr");
      var heureNum = parseInt(String(h.heure || "0").split(":")[0], 10);
      // Les heures nocturnes sont attenuees : elles restent lisibles mais ne
      // captent pas l'oeil, l'exploitation se joue de jour.
      if (heureNum < 7 || heureNum >= 22) tr.className = "nuit";
      COLONNES.forEach(function (c) {
        var td = el("td", classeSeuil(c[0], h), c[2](h));
        if (c[0] === "vent_direction" && h.vent_direction_deg != null) {
          td.textContent = "";
          var fleche = el("span", "dash-fleche", "↓");
          // La fleche pointe vers OU VA le vent : la direction meteo dit d'ou
          // il vient, on ajoute donc 180 degres pour l'affichage.
          fleche.style.transform = "rotate(" + ((h.vent_direction_deg + 180) % 360) + "deg)";
          fleche.title = "vient du " + h.vent_direction + " (" + h.vent_direction_deg + "°)";
          td.appendChild(fleche);
          td.appendChild(document.createTextNode(" " + h.vent_direction));
        }
        if (c[0] === "wbgt_c" && h.wbgt_fiabilite && h.wbgt_fiabilite !== "bonne") {
          td.textContent += " !";
          td.title = (h.wbgt_reserves || []).join(" ; ");
        }
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    enveloppe.appendChild(table);
    return enveloppe;
  }

  function sectionDashboard(analyse, vigilance) {
    var s = el("section", "meteo-section");
    s.id = "meteo-sec-dashboard";
    s.appendChild(el("h4", null, "Tableau de bord — 4 jours heure par heure"));
    s.appendChild(synthese(analyse, vigilance));

    s.appendChild(el("p", "meteo-note",
      "Th : temperature humide. WBGT : contrainte thermique (! = valeur a relire, " +
      "survolez). Soleil : rayonnement en W/m2. CAPE : energie disponible pour " +
      "la convection. La fleche de vent pointe vers ou il souffle. " +
      "Source : Meteo-France."));

    (analyse.jours || []).forEach(function (jour) {
      var titre = el("div", "dash-jour-titre", jour.date);
      var sources = {};
      (jour.heures || []).forEach(function (h) { if (h.source) sources[h.source] = 1; });
      titre.appendChild(el("span", "dash-source", Object.keys(sources).join(" + ")));
      s.appendChild(titre);
      s.appendChild(tableHoraire(jour));
    });
    return s;
  }

  function basculerDashboard() {
    var panneau = document.getElementById("meteo-panel");
    if (!panneau) return;
    var actif = panneau.classList.toggle("dashboard");
    var bouton = document.getElementById("meteo-dash-toggle");
    if (bouton) {
      bouton.querySelector("span").textContent = actif ? "close_fullscreen" : "table_rows";
      bouton.title = actif ? "Vue compacte" : "Tableau de bord complet";
    }
    var section = document.getElementById("meteo-sec-dashboard");
    if (actif && !section && etat.analyse) {
      var corps = document.getElementById("meteo-panel-body");
      corps.insertBefore(sectionDashboard(etat.analyse, etat.vigilance), corps.firstChild);
    } else if (section) {
      section.style.display = actif ? "" : "none";
    }
  }

  function poserBoutonDashboard() {
    var entete = document.querySelector(".meteo-panel-header");
    if (!entete || document.getElementById("meteo-dash-toggle")) return;
    var bouton = el("button", "meteo-dash-toggle");
    bouton.id = "meteo-dash-toggle";
    bouton.title = "Tableau de bord complet";
    bouton.appendChild(el("span", "material-symbols-outlined", "table_rows"));
    bouton.addEventListener("click", basculerDashboard);
    var fermer = document.getElementById("meteo-panel-close");
    if (fermer) entete.insertBefore(bouton, fermer);
    else entete.appendChild(bouton);
  }

  function injecterSections() {
    var corps = document.getElementById("meteo-panel-body");
    if (!corps || !etat.analyse) return;

    ["meteo-sec-vigilance", "meteo-sec-thermique", "meteo-sec-sol", "meteo-sec-radar"]
      .forEach(function (id) {
        var n = document.getElementById(id);
        if (n) n.remove();
      });

    var sections = [
      ["meteo-sec-vigilance", sectionVigilance(etat.vigilance)],
      ["meteo-sec-thermique", sectionThermique(etat.analyse)],
      ["meteo-sec-radar", sectionRadar(etat.analyse)],
      ["meteo-sec-sol", sectionSol(etat.analyse)]
    ];
    // En tete du panneau : la vigilance et la contrainte thermique passent
    // avant les graphiques, elles portent la decision.
    var premier = corps.firstChild;
    sections.forEach(function (paire) {
      paire[1].id = paire[0];
      corps.insertBefore(paire[1], premier);
    });
  }

  // ========================================================================
  // 3. PASTILLE DE VIGILANCE DANS LE BANDEAU
  // ========================================================================

  function pastilleBandeau(v) {
    var hote = document.getElementById("meteo-previsions");
    if (!hote || !v || !v.disponible) return;

    var couleurMax = "vert";
    var ordre = ["vert", "jaune", "orange", "rouge"];
    (v.periodes || []).forEach(function (p) {
      if (ordre.indexOf(p.couleur_max) > ordre.indexOf(couleurMax)) couleurMax = p.couleur_max;
    });
    // La jauge du widget Meteo porte desormais la vigilance (elle prime sur
    // les seuils internes, cf. app.py). Cette pastille ne se justifie donc
    // plus que pour le cas que la jauge ne peut pas montrer : un bulletin
    // perime, qui n'eleve plus le niveau mais doit rester visible.
    if (!v.perime) return;

    var ancienne = document.getElementById("vigilance-pastille-bandeau");
    if (ancienne) ancienne.remove();

    var style = VIGILANCE[couleurMax] || VIGILANCE.vert;
    var p = el("div", "vigilance-bandeau");
    p.id = "vigilance-pastille-bandeau";
    p.style.background = style.trait;
    var phen = [];
    (v.periodes || []).forEach(function (per) {
      (per.phenomenes || []).forEach(function (x) {
        if (phen.indexOf(x.nom) === -1) phen.push(x.nom);
      });
    });
    p.textContent = v.perime ? "VIGILANCE PERIMEE"
                             : ("VIGILANCE " + couleurMax.toUpperCase() +
                                (phen.length ? " — " + phen.join(", ") : ""));
    p.title = "Bulletin Meteo-France du " + (v.update_time || "?");
    hote.insertBefore(p, hote.firstChild);
  }

  // ========================================================================
  // Amorce
  // ========================================================================

  function charger() {
    return Promise.all([
      get(API.analyse).catch(function () { return null; }),
      get(API.vigilance).catch(function () { return null; })
    ]).then(function (res) {
      etat.analyse = res[0];
      etat.vigilance = res[1];
      if (etat.analyse) injecterSections();
      if (etat.vigilance) pastilleBandeau(etat.vigilance);
    });
  }

  function amorcer() {
    if (!document.getElementById("meteo-panel-body")) return;
    charger();
    poserBoutonDashboard();
    // La carte peut n'etre prete qu'apres ce script : on attend qu'elle existe
    // plutot que de supposer un ordre de chargement.
    var essais = 0;
    var attente = setInterval(function () {
      if (carte()) { clearInterval(attente); poserBoutonRadar(); }
      else if (++essais > 40) { clearInterval(attente); }
    }, 300);
    setInterval(charger, 10 * 60 * 1000);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", amorcer);
  } else {
    amorcer();
  }

  window.MeteoAvancee = {
    recharger: charger,
    basculerRadar: basculerRadar,
    basculerDashboard: basculerDashboard,
    etat: function () { return etat; }
  };
})();

// ==========================================================================
// MODALE METEO DU JOUR — remplacement de openMeteoModal
//
// La modale d'origine (meteo.js) affichait un tableau historique et une
// courbe temperature/pluie. Elle est ici remplacee par un tableau de bord
// complet, sans toucher a meteo.js : on surcharge la fonction globale.
//
// L'historique sur 5 ans est CONSERVE -- c'est la seule vue qui replace la
// journee dans son contexte pluriannuel, et elle n'existe nulle part ailleurs.
// ==========================================================================
(function () {
  "use strict";

  var originale = window.openMeteoModal;
  if (typeof originale !== "function") return;

  function E(tag, cls, txt) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (txt !== undefined && txt !== null) n.textContent = String(txt);
    return n;
  }
  function F(v, d) { return (v === null || v === undefined) ? "--" : Number(v).toFixed(d); }
  function ou(v) { return (v === null || v === undefined) ? "--" : v; }

  var NIV = {
    normal: "#3987e5", vigilance: "#e0b400", vigilance_haute: "#f59628",
    danger: "#dc3232", danger_extreme: "#8b1a5a"
  };

  function tuileM(libelle, valeur, note, couleur) {
    var t = E("div", "dash-tuile");
    if (couleur) t.style.borderLeftColor = couleur;
    t.appendChild(E("div", "dash-tuile-libelle", libelle));
    var v = E("div", "dash-tuile-valeur", valeur);
    if (couleur) v.style.color = couleur;
    t.appendChild(v);
    if (note) t.appendChild(E("div", "dash-tuile-note", note));
    return t;
  }

  function syntheseJour(jour) {
    var bloc = E("div", "dash-synthese");
    var h = jour.heures || [];
    if (!h.length) return bloc;

    function ext(champ, f) {
      var v = h.map(function (x) { return x[champ]; })
               .filter(function (x) { return x !== null && x !== undefined; });
      return v.length ? v.reduce(f) : null;
    }
    var max = function (a, b) { return Math.max(a, b); };
    var min = function (a, b) { return Math.min(a, b); };

    var tmax = ext("temperature_c", max), tmin = ext("temperature_c", min);
    bloc.appendChild(tuileM("Temperature", F(tmax, 0) + " °C",
      "mini " + F(tmin, 0) + " °C", "#3987e5"));

    var ct = jour.contrainte;
    if (ct && ct.pic) {
      var couleur = NIV[ct.pic.wbgt_niveau] || NIV.normal;
      bloc.appendChild(tuileM("WBGT max", F(ct.pic.wbgt_c, 1) + " °C",
        ct.heures_au_dessus > 0
          ? (ct.heures_au_dessus + " h >= " + ct.seuil_vigilance + " °C")
          : "sous le seuil", couleur));
    }

    var rafale = ext("vent_rafale_kmh", max);
    // Direction dominante : celle de l'heure la plus ventee, la seule qui
    // compte pour savoir quelle structure est exposee.
    var plusVentee = h.filter(function (x) { return x.vent_rafale_kmh === rafale; })[0] || {};
    var tuileVent = tuileM("Rafale max", F(rafale, 0) + " km/h",
      plusVentee.vent_direction ? ("de " + plusVentee.vent_direction) : "",
      rafale >= 80 ? "#dc3232" : (rafale >= 60 ? "#f59628" : "#3987e5"));
    if (plusVentee.vent_direction_deg != null) {
      var rose = E("span", "mj-rose", "↓");
      rose.style.transform = "rotate(" + ((plusVentee.vent_direction_deg + 180) % 360) + "deg)";
      rose.title = "souffle vers le " + plusVentee.vent_direction_deg + "°";
      tuileVent.appendChild(rose);
    }
    bloc.appendChild(tuileVent);

    var pluie = h.reduce(function (s, x) { return s + (x.pluie_mm || 0); }, 0);
    var heuresPluie = h.filter(function (x) { return (x.pluie_mm || 0) > 0.1; }).length;
    bloc.appendChild(tuileM("Cumul pluie", pluie.toFixed(1) + " mm",
      heuresPluie ? (heuresPluie + " h de pluie") : "journee seche",
      pluie >= 15 ? "#dc3232" : (pluie >= 5 ? "#f59628" : "#3987e5")));

    var orages = h.filter(function (x) {
      return x.orage && (x.orage.niveau === "avere" || x.orage.niveau === "possible");
    });
    bloc.appendChild(tuileM("Orage", orages.length ? orages.length + " h" : "aucun",
      orages.length ? (orages[0].heure + " -> " + orages[orages.length - 1].heure)
                    : "foudre non prevue",
      orages.length ? "#dc3232" : "#008300"));

    var ray = ext("rayonnement_wm2", max);
    var neb = h.map(function (x) { return x.nebulosite_pct; })
               .filter(function (x) { return x != null; });
    var nebMoy = neb.length ? neb.reduce(function (a, b) { return a + b; }, 0) / neb.length : null;
    bloc.appendChild(tuileM("Ensoleillement", F(ray, 0) + " W/m2",
      nebMoy !== null ? ("nuages " + F(nebMoy, 0) + " %") : "", "#e0b400"));

    return bloc;
  }

  var COLS_M = [
    ["heure", "Heure", function (h) { return h.heure; }],
    ["temperature_c", "T °C", function (h) { return F(h.temperature_c, 1); }],
    ["tw_c", "Th °C", function (h) { return F(h.tw_c, 1); }],
    ["wbgt_c", "WBGT", function (h) { return F(h.wbgt_c, 1); }],
    ["humidex", "Humidex", function (h) { return F(h.humidex, 1); }],
    ["humidite_pct", "HR %", function (h) { return F(h.humidite_pct, 0); }],
    ["pluie_mm", "Pluie mm", function (h) { return F(h.pluie_mm, 1); }],
    ["vent_moyen_kmh", "Vent", function (h) { return F(h.vent_moyen_kmh, 0); }],
    ["vent_rafale_kmh", "Rafale", function (h) { return F(h.vent_rafale_kmh, 0); }],
    ["vent_direction", "Dir", function (h) { return h.vent_direction || "--"; }],
    ["nebulosite_pct", "Nuages %", function (h) { return F(h.nebulosite_pct, 0); }],
    ["rayonnement_wm2", "W/m2", function (h) { return F(h.rayonnement_wm2, 0); }],
    ["cape", "CAPE", function (h) { return F(h.cape, 0); }],
    ["foudre", "Foudre", function (h) { return F(h.foudre, 2); }],
    ["visibilite_m", "Vis km", function (h) {
      return h.visibilite_m == null ? "--" : (h.visibilite_m / 1000).toFixed(1); }],
    ["pression_hpa", "hPa", function (h) { return F(h.pression_hpa, 0); }],
    ["revision_temp", "Revis.", function (h) {
      var r = h.revision_temp;
      return (r === null || r === undefined || r === 0) ? "" : (r > 0 ? "+" : "") + r; }],
    ["source", "Modele", function (h) { return h.source || "--"; }]
  ];

  function seuilM(cle, h) {
    var v = h[cle];
    if (v === null || v === undefined) return "";
    if (cle === "vent_rafale_kmh") return v >= 80 ? "seuil-critique" : (v >= 60 ? "seuil-danger" : (v >= 40 ? "seuil-vigilance" : ""));
    if (cle === "pluie_mm") return v >= 15 ? "seuil-critique" : (v >= 5 ? "seuil-danger" : (v >= 1 ? "seuil-vigilance" : ""));
    if (cle === "wbgt_c") return v >= 30 ? "seuil-critique" : (v >= 28 ? "seuil-danger" : (v >= 25 ? "seuil-vigilance" : ""));
    if (cle === "humidex") return v >= 45 ? "seuil-critique" : (v >= 40 ? "seuil-danger" : (v >= 30 ? "seuil-vigilance" : ""));
    if (cle === "temperature_c") return v >= 35 ? "seuil-critique" : (v >= 30 ? "seuil-danger" : (v <= 2 ? "seuil-vigilance" : ""));
    if (cle === "cape") return v >= 2500 ? "seuil-critique" : (v >= 1500 ? "seuil-danger" : (v >= 800 ? "seuil-vigilance" : ""));
    if (cle === "foudre") return v > 0.5 ? "seuil-critique" : (v > 0 ? "seuil-danger" : "");
    if (cle === "visibilite_m") return v < 1000 ? "seuil-critique" : (v < 5000 ? "seuil-danger" : "");
    return "";
  }

  function tableJour(jour) {
    var wrap = E("div", "mj-table-wrap");
    var table = E("table", "dash-heures");
    var thead = document.createElement("thead");
    var trh = document.createElement("tr");
    COLS_M.forEach(function (c) { trh.appendChild(E("th", null, c[1])); });
    thead.appendChild(trh); table.appendChild(thead);

    var tbody = document.createElement("tbody");
    (jour.heures || []).forEach(function (h) {
      var tr = document.createElement("tr");
      var hn = parseInt(String(h.heure || "0").split(":")[0], 10);
      if (hn < 7 || hn >= 22) tr.className = "nuit";
      COLS_M.forEach(function (c) {
        var td = E("td", seuilM(c[0], h), c[2](h));
        if (c[0] === "vent_direction" && h.vent_direction_deg != null) {
          td.textContent = "";
          var fl = E("span", "dash-fleche", "↓");
          fl.style.transform = "rotate(" + ((h.vent_direction_deg + 180) % 360) + "deg)";
          fl.title = "vient du " + h.vent_direction + " (" + h.vent_direction_deg + "°)";
          td.appendChild(fl);
          td.appendChild(document.createTextNode(" " + h.vent_direction));
        }
        if (c[0] === "wbgt_c" && h.wbgt_fiabilite && h.wbgt_fiabilite !== "bonne") {
          td.textContent += " !";
          td.title = (h.wbgt_reserves || []).join(" ; ");
        }
        if (c[0] === "revision_temp" && h.revision_temp) {
          td.title = "Le modele s'est ravise de " + h.revision_temp +
                     " °C depuis le passage precedent";
        }
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    wrap.appendChild(table);
    return wrap;
  }

  function construire(date, jour, historique) {
    var hote = document.getElementById("meteo-details");
    if (!hote) return;
    hote.textContent = "";

    var entete = E("div", "mj-entete");

    // Navigation entre jours : la modale s'ouvrait sur une date et ne
    // permettait plus d'en changer -- il fallait la fermer, retrouver la
    // vignette et rouvrir. Les fleches parcourent l'horizon disponible.
    var dispo = jourDisponibles();
    var rang = dispo.indexOf(date);
    function fleche(libelle, cible, titre) {
      var b = E("button", "mj-nav" + (cible ? "" : " inactif"), libelle);
      if (cible) {
        infobulle(b, titre);
        b.addEventListener("click", function () { window.openMeteoModal(cible); });
      } else {
        b.disabled = true;
      }
      return b;
    }
    var precedent = rang > 0 ? dispo[rang - 1] : null;
    var suivant = (rang >= 0 && rang < dispo.length - 1) ? dispo[rang + 1] : null;
    entete.appendChild(fleche("‹", precedent, precedent ? "Jour precedent : " + precedent : ""));

    entete.appendChild(E("span", "mj-titre", "Meteo du " + date));
    var sources = {};
    (jour.heures || []).forEach(function (h) { if (h.source) sources[h.source] = 1; });
    entete.appendChild(E("span", "mj-sous",
      Object.keys(sources).join(" + ") + " — Source : Meteo-France"));
    entete.appendChild(fleche("›", suivant, suivant ? "Jour suivant : " + suivant : ""));
    var fermer = E("button", "mj-fermer", "×");
    fermer.addEventListener("click", function () {
      // Retirer l'elargissement : la modale #meteoModal est partagee, la
      // laisser en 1320 px deformerait le prochain contenu qui l'utilise.
      var m = document.getElementById("meteoModal");
      if (m) m.classList.remove("meteo-modal-large");
      if (window.closeMeteoModal) window.closeMeteoModal();
    });
    entete.appendChild(fermer);
    hote.appendChild(entete);

    var corps = E("div", "mj-corps");
    corps.appendChild(syntheseJour(jour));

    var onglets = E("div", "mj-onglets");
    var vues = {};
    [["heures", "Heure par heure"], ["courbes", "Courbes"], ["histo", "Historique 5 ans"]]
      .forEach(function (paire, i) {
        var b = E("button", "mj-onglet" + (i === 0 ? " actif" : ""), paire[1]);
        b.addEventListener("click", function () {
          onglets.querySelectorAll(".mj-onglet").forEach(function (x) { x.classList.remove("actif"); });
          b.classList.add("actif");
          Object.keys(vues).forEach(function (k) { vues[k].classList.remove("actif"); });
          vues[paire[0]].classList.add("actif");
          if (paire[0] === "courbes") dessiner(jour);
        });
        onglets.appendChild(b);
        var v = E("div", "mj-vue" + (i === 0 ? " actif" : ""));
        vues[paire[0]] = v;
      });
    corps.appendChild(onglets);

    vues.heures.appendChild(tableJour(jour));

    // Deux cadres : thermique et pluie d'un cote, vent de l'autre. Chacun a
    // ses axes visibles ; voir le commentaire de dessiner().
    [["Temperature, WBGT et pluie", "mj-canvas"],
     ["Vent et rafales", "mj-canvas-vent"]].forEach(function (paire) {
      vues.courbes.appendChild(E("div", "mj-graph-titre", paire[0]));
      var cadre = E("div", "mj-graph");
      var canvas = document.createElement("canvas");
      canvas.id = paire[1];
      cadre.appendChild(canvas);
      vues.courbes.appendChild(cadre);
    });

    vues.histo.appendChild(tableHistorique(historique));

    Object.keys(vues).forEach(function (k) { corps.appendChild(vues[k]); });
    hote.appendChild(corps);
  }

  function tableHistorique(historique) {
    var wrap = E("div", "mj-table-wrap");
    if (!historique || !Object.keys(historique).length) {
      wrap.appendChild(E("p", "meteo-vide", "Aucun historique disponible."));
      return wrap;
    }
    var table = E("table", "dash-heures");
    var thead = document.createElement("thead");
    var trh = document.createElement("tr");
    ["Annee", "Precip. mois", "T min mois", "T max mois", "T moy mois", "T jour", "Pluie jour"]
      .forEach(function (t) { trh.appendChild(E("th", null, t)); });
    thead.appendChild(trh); table.appendChild(thead);

    var tbody = document.createElement("tbody");
    Object.keys(historique).sort().reverse().forEach(function (annee) {
      var d = historique[annee];
      var tr = document.createElement("tr");
      tr.appendChild(E("td", null, annee));
      // ou() plutot que ?? : le reste du fichier est en ES5, et une seule
      // syntaxe recente suffirait a casser la page sur un navigateur ancien.
      tr.appendChild(E("td", null, ou(d["Précipitations Totales Mois (mm)"]) + " mm"));
      tr.appendChild(E("td", null, ou(d["Température Min Mois (°C)"]) + " °C"));
      tr.appendChild(E("td", null, ou(d["Température Max Mois (°C)"]) + " °C"));
      tr.appendChild(E("td", null, ou(d["Température Moyenne Mois (°C)"]) + " °C"));
      var tj = d["Température Jour (°C)"];
      tr.appendChild(E("td", null, (tj && tj.max != null)
        ? (tj.max + " / " + ou(tj.min) + " °C") : (d.message || "--")));
      tr.appendChild(E("td", null, d["Précipitations Jour (mm)"] != null
        ? d["Précipitations Jour (mm)"] + " mm" : "--"));
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    wrap.appendChild(table);
    return wrap;
  }

  var graphiques = [];
  // Dates couvertes par /api/meteo/analyse, memorisees a chaque chargement :
  // elles bornent la navigation d'un jour a l'autre dans la modale.
  var joursConnus = [];
  function jourDisponibles() { return joursConnus.slice(); }

  var COMMUN = {
    responsive: true, maintainAspectRatio: false,
    interaction: { mode: "index", intersect: false },
    plugins: { legend: { labels: { boxWidth: 12, font: { size: 11 } } } }
  };

  // DEUX GRAPHIQUES, PAS UN
  //
  // Il n'y en avait qu'un, portant quatre series sur trois axes -- dont celui
  // des rafales, declare `display: false`. La courbe du vent flottait donc sans
  // aucune graduation : impossible de lire une valeur, impossible de la situer
  // par rapport a un seuil. Une courbe qu'on ne peut pas quantifier est pire
  // qu'une courbe absente, elle donne l'illusion d'une information.
  //
  // Separer resout le probleme sans mentir sur les echelles : chaque panneau
  // porte des grandeurs comparables et TOUS ses axes sont visibles. Le panneau
  // vent porte en plus les seuils operationnels, ce qui en fait une aide a la
  // decision et non un simple trace.
  function dessiner(jour) {
    if (typeof Chart === "undefined") return;
    graphiques.forEach(function (g) { g.destroy(); });
    graphiques = [];
    var h = jour.heures || [];
    var heures = h.map(function (x) { return x.heure; });

    var c1 = document.getElementById("mj-canvas");
    if (c1) {
      graphiques.push(new Chart(c1.getContext("2d"), {
        type: "line",
        data: {
          labels: heures,
          datasets: [
            { label: "Temperature (°C)", data: h.map(function (x) { return x.temperature_c; }),
              borderColor: "#dc3232", yAxisID: "y1", tension: 0.3, fill: false },
            { label: "WBGT (°C)", data: h.map(function (x) { return x.wbgt_c; }),
              borderColor: "#f59628", yAxisID: "y1", tension: 0.3, fill: false, borderDash: [5, 4] },
            { label: "Pluie (mm)", data: h.map(function (x) { return x.pluie_mm; }),
              backgroundColor: "rgba(57,135,229,0.45)", borderColor: "#3987e5",
              yAxisID: "y2", type: "bar" }
          ]
        },
        options: Object.assign({}, COMMUN, {
          scales: {
            y1: { type: "linear", position: "left",
                  title: { display: true, text: "degres C" } },
            y2: { type: "linear", position: "right", beginAtZero: true,
                  title: { display: true, text: "pluie (mm)" }, grid: { display: false } }
          }
        })
      }));
    }

    var c2 = document.getElementById("mj-canvas-vent");
    if (c2) {
      var rafales = h.map(function (x) { return x.vent_rafale_kmh; });
      var maxi = Math.max.apply(null, rafales.filter(function (x) {
        return x !== null && x !== undefined;
      }).concat([50]));
      graphiques.push(new Chart(c2.getContext("2d"), {
        type: "line",
        data: {
          labels: heures,
          datasets: [
            { label: "Rafales (km/h)", data: rafales,
              borderColor: "#008300", backgroundColor: "rgba(0,131,0,0.12)",
              tension: 0.3, fill: true },
            { label: "Vent moyen (km/h)",
              data: h.map(function (x) { return x.vent_moyen_kmh; }),
              borderColor: "#7dd3fc", tension: 0.3, fill: false, borderDash: [4, 3] },
            // Seuils internes Cockpit, traces en pointille : ils situent la
            // courbe au lieu de laisser l'oeil estimer.
            { label: "Vigilance 40 km/h", data: heures.map(function () { return 40; }),
              borderColor: "rgba(234,179,8,0.75)", borderWidth: 1.5,
              borderDash: [6, 5], pointRadius: 0, fill: false },
            { label: "Danger 60 km/h", data: heures.map(function () { return 60; }),
              borderColor: "rgba(249,115,22,0.75)", borderWidth: 1.5,
              borderDash: [6, 5], pointRadius: 0, fill: false }
          ]
        },
        options: Object.assign({}, COMMUN, {
          scales: {
            y: { type: "linear", beginAtZero: true,
                 suggestedMax: Math.max(70, Math.ceil(maxi / 10) * 10),
                 title: { display: true, text: "km/h" } }
          }
        })
      }));
    }
  }

  // La modale peut etre fermee par plusieurs chemins (croix d'origine, clic
  // sur l'overlay, Echap). On surcharge donc aussi la fermeture, plutot que de
  // ne nettoyer que depuis notre propre bouton.
  var fermerOriginal = window.closeMeteoModal;
  if (typeof fermerOriginal === "function") {
    window.closeMeteoModal = function () {
      var m = document.getElementById("meteoModal");
      if (m) m.classList.remove("meteo-modal-large");
      graphiques.forEach(function (g) { g.destroy(); });
      graphiques = [];
      return fermerOriginal.apply(this, arguments);
    };
  }

  window.openMeteoModal = function (date) {
    var modal = document.getElementById("meteoModal");
    var overlay = document.getElementById("modalOverlay");
    var hote = document.getElementById("meteo-details");
    if (!modal || !overlay || !hote) return originale.apply(this, arguments);

    modal.classList.add("meteo-modal-large");
    hote.textContent = "";
    hote.appendChild(E("div", "mj-entete", "Chargement..."));
    overlay.classList.add("show");
    modal.classList.add("show");
    modal.setAttribute("aria-hidden", "false");
    document.documentElement.style.overflow = "hidden";
    document.body.style.overflow = "hidden";

    Promise.all([
      fetch("/api/meteo/analyse").then(function (r) { return r.json(); }),
      fetch("/historique_meteo/" + encodeURIComponent(date))
        .then(function (r) { return r.json(); }).catch(function () { return null; })
    ]).then(function (res) {
      joursConnus = ((res[0] || {}).jours || []).map(function (j) { return j.date; });
      var jour = ((res[0] || {}).jours || []).filter(function (j) { return j.date === date; })[0];
      if (!jour) {
        // Repli sur la modale d'origine plutot qu'un ecran vide : la date
        // demandee peut sortir de l'horizon de /api/meteo/analyse.
        modal.classList.remove("meteo-modal-large");
        return originale.call(window, date);
      }
      construire(date, jour, res[1]);
    }).catch(function (e) {
      console.error("[Meteo] modale du jour:", e);
      modal.classList.remove("meteo-modal-large");
      originale.call(window, date);
    });
  };
})();
