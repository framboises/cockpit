// ecrans_radar.js - Radar de pluie des ecrans personnalises, sur la zone choisie
// par l'utilisateur. Pose EcransBlocs.radar et EcransInstruments.radar : a charger
// apres eux (et apres leaflet.js), avant ecrans_moteur.js.
//
//   EcransRadar.rendre(noeud, donnees, contexte)   meme contrat qu'EcransBlocs[id]
//   EcransRadar.choisirZone(noeud, bbox, zone, onChange)
//     carte a cadrer et raccourcis ; onChange(zone) a chaque changement. Rend la
//     fonction qui detruit la carte. bbox null : couverture encore inconnue
//   EcransRadar.borner(zone, bbox)      zone toujours montrable, dans l'emprise
//   EcransRadar.zoneAutour(km, bbox)    carre de `km` de chaque cote du circuit
//
// Une carte Leaflet et une minuterie par noeud, gardees d'une reponse a l'autre.
// Le moteur vide un bloc en panne et reconstruit sa grille sans prevenir : la
// minuterie detruit la carte des que son noeud n'est plus affiche (tic()).
// Pas de pluie et pas de mesure sont deux choses : "Pas de pluie" ne s'ecrit que
// si l'image, lue pixel par pixel sur la carte montree, est vide et couvre tout.
(function () {
  "use strict";

  var enNode = typeof module === "object" && module.exports;
  var O = (enNode ? require("./ecrans_blocs.js") : window.EcransBlocs).outils;
  var el = O.el;

  var S = 1000;
  var CIRCUIT = { lat: 47.93827, lng: 0.22295 };
  var KM_LAT = 111.32;                      // km par degre de latitude
  var KM_LNG = KM_LAT * Math.cos(CIRCUIT.lat * Math.PI / 180);
  var MIN_KM = 5;                           // une dizaine de points de mesure de cote
  var RACCOURCIS_KM = [10, 20, 40];
  var IMAGE_MS = 550;
  var PAUSE_MS = 3 * S;                     // sur la derniere observation
  var CHARGEMENT_MS = 15 * S;               // au-dela, l'image est comptee manquante
  var NOUVEL_ESSAI_MS = 30 * S;             // image manquante, redemandee a la reponse suivante
  var TUILE_MAX_MS = 5 * 60 * S;            // entre deux essais d'une tuile du fond

  // Couleurs des images (PALETTE_MMH et rendre_png, tools/Meteo/grille.py) :
  // [a partir de, en mm/h, couleur]. rendre_png peint chaque couleur jusqu'a SA
  // borne et rien sous 0,2 : la premiere couleur de PALETTE_MMH ne sort jamais.
  var LEGENDE = [
    [0.2, "100,170,255"], [1, "50,120,245"], [2.5, "40,200,120"], [5, "245,220,60"],
    [10, "250,150,40"], [20, "235,60,50"], [40, "170,30,110"], [80, "110,20,130"]
  ];

  // ------------------------------------------------------------------
  // Zones (fonctions pures) : { west, south, east, north } en degres
  // ------------------------------------------------------------------

  function valable(z) {
    return Boolean(z) && [z.west, z.south, z.east, z.north].every(Number.isFinite) && z.west < z.east && z.south < z.north;
  }

  function disjointes(a, b) {
    return a.west >= b.east || a.east <= b.west || a.south >= b.north || a.north <= b.south;
  }

  // Un axe : la partie de [a, b] dans [min, max], elargie a `cote` sans en sortir
  function bornerAxe(a, b, min, max, cote) {
    a = Math.max(a, min);
    b = Math.min(b, max);
    if (b - a >= cote) return [a, b];
    if (max - min <= cote) return [min, max];
    var debut = Math.min(Math.max((a + b - cote) / 2, min), max - cote);
    return [debut, Math.min(debut + cote, max)];
  }

  function borner(zone, bbox) {
    if (!valable(zone)) return bbox || null;
    if (bbox && disjointes(zone, bbox)) return bbox;
    var e = bbox || { west: -Infinity, south: -Infinity, east: Infinity, north: Infinity };
    var x = bornerAxe(zone.west, zone.east, e.west, e.east, MIN_KM / KM_LNG);
    var y = bornerAxe(zone.south, zone.north, e.south, e.north, MIN_KM / KM_LAT);
    return { west: x[0], south: y[0], east: x[1], north: y[1] };
  }

  function zoneAutour(km, bbox) {
    var dx = km / KM_LNG, dy = km / KM_LAT;
    return borner({ west: CIRCUIT.lng - dx, south: CIRCUIT.lat - dy, east: CIRCUIT.lng + dx, north: CIRCUIT.lat + dy }, bbox);
  }

  function memeZone(a, b) {
    return ["west", "south", "east", "north"].every(function (c) { return Math.abs(a[c] - b[c]) < 1e-6; });
  }

  // [nom, zone] ; enceinte : BBOX_SITE_DEFAUT de meteo.py
  function raccourcis(bbox, enceinte) {
    return [["Enceinte du circuit", borner(enceinte, bbox)]].concat(RACCOURCIS_KM.map(function (km) {
      return [km + " km autour du circuit", zoneAutour(km, bbox)];
    }));
  }

  function dimensions(z) {
    return Math.round((z.east - z.west) * KM_LNG) + " x " + Math.round((z.north - z.south) * KM_LAT) + " km";
  }

  function decrire(zone, bbox, enceinte) {
    if (!valable(zone)) return "Toute la couverture du radar";
    if (bbox && disjointes(zone, bbox)) return "Zone hors de la couverture du radar : toute la couverture est affichée";
    var connue = raccourcis(bbox, enceinte).filter(function (r) { return memeZone(r[1], zone); })[0];
    return connue ? connue[0] : "Zone de " + dimensions(borner(zone, bbox));
  }

  // ------------------------------------------------------------------
  // Animation (fonctions pures) : images de la source, dans l'ordre recu
  // ------------------------------------------------------------------

  // Le serveur ecarte la prevision d'un calcul trop ancien ; entre deux reponses,
  // seule l'heure de chaque image est a rejuger
  function jouables(images, chargee, maintenant) {
    return images.filter(function (i) {
      return chargee(i) && (i.flux !== "prevision" || Date.parse(i.valid_at) > maintenant);
    });
  }

  function derniereObservation(liste) {
    return liste.filter(function (i) { return i.flux !== "prevision"; }).pop() || null;
  }

  function suivante(liste, courante) {
    var i = liste.indexOf(courante);
    if (i < 0) return derniereObservation(liste) || liste[0] || null;
    return liste[(i + 1) % liste.length];
  }

  function duree(liste, image) { return image === derniereObservation(liste) ? PAUSE_MS : IMAGE_MS; }

  // L'image a montrer. o : depart (tout n'est pas encore charge, ou vient de l'etre),
  // echue (son temps est passe), figee (choisie au curseur), masquee, reduit
  function choisir(liste, courante, o) {
    if (o.depart || (o.reduit && !o.figee)) return suivante(liste, null);
    if (liste.indexOf(courante) < 0 || (o.echue && !o.figee && !o.masquee)) return suivante(liste, courante);
    return courante;
  }

  // Tout ce que l'ecran ecrit a cote de l'image montree (null : aucune).
  // images : celles de la source ; etatDe(image) : "attente", "chargee" ou "manquante" ;
  // pluie : etatPluie(). avis : { texte, court (Petit afficheur), icone }.
  // "Dernière image" est celle de la source, meme quand elle n'a pas pu etre chargee ;
  // tant qu'on l'attend, rien n'est affirme sur la pluie. Un temps sec lu sur une
  // image plus ancienne porte toujours son age.
  function annoncer(images, etatDe, image, pluie, limite_s, maintenant) {
    var attendue = derniereObservation(images);
    var etat = attendue && etatDe(attendue);
    var l = { heure: null, perimee: false, pause: false, avis: [] };
    function avis(texte, icone, court) { l.avis.push({ texte: texte, court: court === undefined ? texte : court, icone: icone }); }
    if (!image) {
      if (images.some(function (i) { return etatDe(i) === "attente"; })) avis("Chargement", "hourglass_empty");
      else avis("Images indisponibles", "cloud_off");
      return l;
    }

    var prevue = image.flux === "prevision";
    // La plus recente que l'on puisse montrer : l'animation s'y arrete
    l.pause = image === derniereObservation(images.filter(function (i) { return etatDe(i) === "chargee"; }));
    l.perimee = l.pause && Boolean(limite_s) && maintenant - Date.parse(image.valid_at) > limite_s * S;
    l.heure = O.heure(image.valid_at);
    l.nature = prevue ? "prévu" : "observé";
    var ecart = prevue ? O.dansCombien(image.valid_at, maintenant) : O.ilYA(image.valid_at, maintenant);
    l.ecart = ecart + (l.perimee ? ", périmé" : image === attendue ? ", dernière image" : "");

    if (etat === "attente") avis("Chargement", "hourglass_empty");
    else if (pluie === "sec") avis("Pas de pluie" + (prevue ? " prévue" : image === attendue && !l.perimee ? "" : " " + ecart), "check");
    else if (pluie === "incomplet") avis(prevue ? "Prévision incomplète" : "Mesure incomplète", "help");
    var manquantes = images.filter(function (i) { return etatDe(i) === "manquante"; }).length;
    if (etat === "manquante") {
      avis("Image de " + O.heure(attendue.valid_at) + " indisponible", "broken_image", O.heure(attendue.valid_at) + " absente");
      manquantes -= 1;
    }
    if (manquantes) {
      var combien = manquantes + (etat === "manquante" ? " " + O.pluriel(manquantes, "autre") : "") + " ";
      avis(combien + O.pluriel(manquantes, "image") + " " + O.pluriel(manquantes, "manquante"), "broken_image",
        combien + O.pluriel(manquantes, "absente"));
    }
    return l;
  }

  function cleImage(i) { return [i.flux, i.valid_at, i.url, i.couverture_pct].join("|"); }

  // Une entree { image, etat, depuis } par image recue ; celles deja connues restent
  // les memes. t et depuis : performance.now()
  function fusionner(avant, images, t) {
    var connues = {};
    avant.forEach(function (e) { connues[cleImage(e.image)] = e; });
    var entrees = images.map(function (image) { return connues[cleImage(image)] || { image: image }; });
    return { entrees: entrees,
      aCharger: entrees.filter(function (e) { return !e.etat || (e.etat === "manquante" && t - e.depuis >= NOUVEL_ESSAI_MS); }),
      retirees: avant.filter(function (e) { return entrees.indexOf(e) < 0; }) };
  }

  // Pixels d'une image de l x h couvrant bbox, ou null si la zone n'en touche aucun
  function cadrePixels(zone, bbox, l, h) {
    if (disjointes(zone, bbox)) return null;
    // Arrondi au millionieme : 0.5 * 100 ne doit pas deborder d'un pixel
    function net(v) { return Math.round(v * 1e6) / 1e6; }
    function pixel(v, min, max, n) { return net((v - min) / (max - min) * n); }
    var x0 = Math.max(0, Math.floor(pixel(zone.west, bbox.west, bbox.east, l)));
    var x1 = Math.min(l, Math.ceil(pixel(zone.east, bbox.west, bbox.east, l)));
    var y0 = Math.max(0, Math.floor(pixel(zone.north, bbox.north, bbox.south, h)));
    var y1 = Math.min(h, Math.ceil(pixel(zone.south, bbox.north, bbox.south, h)));
    return { x: x0, y: y0, l: x1 - x0, h: y1 - y0 };
  }

  // pixels : RGBA de la partie montree, ou null. Une image sans mesure est
  // transparente comme une image sans pluie : seule sa couverture les separe.
  function etatPluie(image, pixels) {
    if (!pixels || image.couverture_pct !== 100) return "incomplet";
    for (var i = 3; i < pixels.length; i += 4) if (pixels[i]) return "pluie";
    return "sec";
  }

  var EcransRadar = { borner: borner, zoneAutour: zoneAutour, decrire: decrire, jouables: jouables,
    derniereObservation: derniereObservation, suivante: suivante, duree: duree, choisir: choisir, annoncer: annoncer, fusionner: fusionner,
    cadrePixels: cadrePixels, etatPluie: etatPluie };
  if (enNode) {
    module.exports = EcransRadar;
    return;
  }

  // ------------------------------------------------------------------
  // Carte
  // ------------------------------------------------------------------

  var CREDIT = "Météo-France, © OpenStreetMap";
  var emprise = null;        // derniere couverture recue, pour l'editeur
  var mouvementReduit = window.matchMedia("(prefers-reduced-motion: reduce)");

  function bornes(z) { return [[z.south, z.west], [z.north, z.east]]; }

  function zoneVue(carte) {
    var b = carte.getBounds();
    return { west: b.getWest(), south: b.getSouth(), east: b.getEast(), north: b.getNorth() };
  }

  // Fond "plan" de balises_mur.html, assombri par ecrans.css. Sur Tele en 4K, des
  // tuiles deux fois plus grandes : les noms grandissent comme le reste
  function poserFond(carte) {
    var echelle = parseFloat(getComputedStyle(document.documentElement).fontSize) / 16 || 1;
    var n = Math.max(0, Math.round(Math.log2(echelle)));
    return L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
      { maxNativeZoom: 19, maxZoom: 19, tileSize: 256 * Math.pow(2, n), zoomOffset: -n }).addTo(carte);
  }

  function poserReperes(carte, bbox) {
    // Hors couverture : grise, sinon une carte vide y passerait pour un temps sec
    if (bbox) {
      L.polygon([[[-85, -180], [85, -180], [85, 180], [-85, 180]],
        [[bbox.south, bbox.west], [bbox.north, bbox.west], [bbox.north, bbox.east], [bbox.south, bbox.east]]],
      { className: "ecrad-hors", interactive: false }).addTo(carte);
    }
    L.marker(CIRCUIT, { interactive: false, keyboard: false,
      icon: L.divIcon({ className: "ecrad-circuit", iconSize: null, html: el("span", "", "Circuit") }) }).addTo(carte);
  }

  // ------------------------------------------------------------------
  // Affichage
  // ------------------------------------------------------------------

  var vues = new WeakMap();          // noeud -> vue

  function maintenant(vue) { return Date.now() + vue.decalage; }

  function creerVue(noeud, donnees, contexte) {
    var instrument = contexte.type === "petit" && !contexte.detail;
    var vue = { noeud: noeud, bbox: donnees.bbox, detail: contexte.detail, entrees: [], affichee: null, courante: null,
      figee: false, lancee: false, echeance: 0, cadree: "", deplacee: false, cadrage: false, tuiles: [], minuterie: null };
    vue.bandeau = el("div", "ecrad-bandeau");
    vue.surface = el("div", "ecrad-carte");
    vue.avis = el("div", "ecrad-avis");
    var scene = el("div", "ecrad-scene", vue.surface, vue.avis, el("span", "ecrad-credit", CREDIT));
    var legende = el("div", "ecrad-legende", el("span", "", "mm/h"));
    LEGENDE.forEach(function (c) {
      var couleur = el("i");
      couleur.style.background = "rgb(" + c[1] + ")";
      legende.append(el("span", "ecrad-couleur", couleur, el("span", "", String(c[0]).replace(".", ","))));
    });
    vue.racine = instrument ? el("div", "ecrad ecrad-instrument", scene, legende, vue.bandeau)
      : el("div", "ecrad", vue.bandeau, vue.detail ? creerCurseur(vue) : null, scene, legende);
    noeud.replaceChildren(vue.racine);
    if (instrument) noeud.prepend(el("h2", "eci-titre", el("span", "", window.EcransInstruments.titres.radar)));

    var libre = Boolean(vue.detail);
    vue.carte = L.map(vue.surface, { zoomSnap: 0, zoomControl: false, attributionControl: false, trackResize: false,
      zoomAnimation: false, fadeAnimation: false, markerZoomAnimation: false, inertia: false, boxZoom: false,
      dragging: libre, touchZoom: libre, scrollWheelZoom: libre, keyboard: libre,
      doubleClickZoom: libre && contexte.type !== "petit",         // un toucher y ferme le detail
      maxBoundsViscosity: 1 });
    if (libre) {
      L.control.zoom({ zoomInTitle: "Zoomer", zoomOutTitle: "Dézoomer" }).addTo(vue.carte);
      vue.surface.setAttribute("aria-label", "Carte du radar");
    } else vue.surface.setAttribute("aria-hidden", "true");
    vue.carte.on("moveend", function () {
      if (vue.cadrage) return;
      vue.deplacee = true;
      if (vue.affichee) dire(vue);
    });
    // Nouvel essai sans fin mais de plus en plus espace : l'ecran reste ouvert des jours
    poserFond(vue.carte).on("tileerror", function (e) {
      var essais = (e.tile.essais || 0) + 1;
      e.tile.essais = essais;
      if (!e.tile.adresse) e.tile.adresse = e.tile.src;
      vue.tuiles.push({ tuile: e.tile, a: performance.now() + Math.min(S * Math.pow(2, essais), TUILE_MAX_MS) });
    });
    poserReperes(vue.carte, vue.bbox);
    // Rouvert aussitot, un detail repart de la zone choisie, sans attendre tic()
    var fenetre = vue.detail && noeud.closest("dialog");
    if (fenetre) fenetre.addEventListener("close", function () { if (vues.get(noeud) === vue) detruire(vue); }, { once: true });
    vues.set(noeud, vue);
    return vue;
  }

  function detruire(vue) {
    clearTimeout(vue.minuterie);
    vue.entrees.forEach(oublier);
    vue.carte.remove();
    if (vue.racine.parentNode === vue.noeud) vue.noeud.replaceChildren();
    if (vues.get(vue.noeud) === vue) vues.delete(vue.noeud);
  }

  // Le nombre de pixels de la carte ou la zone a change ; une carte deplacee a la
  // main (detail) garde sa vue
  function cadrer(vue) {
    var l = vue.surface.clientWidth, h = vue.surface.clientHeight;
    if (!l || !h) return;
    var cle = [l, h, JSON.stringify(vue.zone)].join();
    if (cle === vue.cadree) return;
    vue.cadree = cle;
    vue.cadrage = true;
    vue.carte.invalidateSize({ pan: false });
    vue.carte.setMinZoom(0);
    // La zone reste entiere, avec le moins possible de hors couverture autour
    vue.carte.setMaxBounds(bornes(vue.bbox));
    if (!vue.deplacee) vue.carte.fitBounds(bornes(vue.zone), { animate: false });
    if (vue.detail) vue.carte.setMinZoom(vue.carte.getBoundsZoom(bornes(vue.bbox)));
    vue.cadrage = false;
  }

  // --- Images ---------------------------------------------------------

  function oublier(entree) {
    if (entree.couche) entree.couche.remove();
    entree.img.onload = entree.img.onerror = null;
    if (!entree.couche) entree.img.src = "";       // coupe la requete
  }

  // Redemandee, une image reste "manquante" jusqu'a son arrivee : sinon l'ecran
  // reviendrait a "Chargement" a chaque reponse
  function charger(vue, entree) {
    if (entree.img) oublier(entree);
    entree.etat = entree.etat || "attente";
    entree.pluie = {};
    entree.depuis = performance.now();
    entree.img = new Image();
    entree.img.onload = function () {
      entree.etat = "chargee";
      // L'element deja charge est lui-meme pose sur la carte : rien n'est redemande
      entree.couche = L.imageOverlay(entree.img, bornes(vue.bbox), { opacity: 0.72 });
      avancer(vue);
    };
    entree.img.onerror = function () {
      entree.etat = "manquante";
      avancer(vue);
    };
    entree.img.src = entree.image.url;
  }

  function recevoirImages(vue, images) {
    var suite = fusionner(vue.entrees, images, performance.now());
    vue.entrees = suite.entrees;
    suite.aCharger.forEach(function (e) { charger(vue, e); });
    suite.retirees.forEach(function (e) { if (e !== vue.affichee) oublier(e); });     // celle-la, une fois remplacee
  }

  var toile = document.createElement("canvas").getContext("2d", { willReadFrequently: true });

  // Sur la partie visible de la carte, qui contient la zone choisie
  function pluieVisible(vue, entree) {
    var l = entree.img.naturalWidth, h = entree.img.naturalHeight;
    var c = cadrePixels(zoneVue(vue.carte), vue.bbox, l, h);
    var cle = JSON.stringify(c);
    if (entree.pluie.cle === cle) return entree.pluie.etat;
    var pixels = null;
    if (c) {
      toile.canvas.width = c.l;
      toile.canvas.height = c.h;
      toile.drawImage(entree.img, -c.x, -c.y);
      pixels = toile.getImageData(0, 0, c.l, c.h).data;
    }
    entree.pluie = { cle: cle, etat: etatPluie(entree.image, pixels) };
    return entree.pluie.etat;
  }

  // --- Animation ------------------------------------------------------

  function tic(vue) {
    // Bloc vide ou retire, detail ou editeur ferme
    if (!vue.racine.isConnected || !vue.racine.getClientRects().length) return detruire(vue);
    if (!document.hidden) {
      cadrer(vue);
      relancerTuiles(vue);
      avancer(vue);
    }
    var attente = document.hidden ? S : Math.max(50, Math.min(S, vue.echeance - performance.now()));
    vue.minuterie = setTimeout(function () { tic(vue); }, attente);
  }

  function relancerTuiles(vue) {
    var t = performance.now();
    vue.tuiles = vue.tuiles.filter(function (r) {
      if (!r.tuile.isConnected) return false;
      if (r.a > t) return true;
      r.tuile.src = r.tuile.adresse + "?essai=" + r.tuile.essais;
      return false;
    });
  }

  function entreeDe(vue, image) { return vue.entrees.filter(function (e) { return e.image === image; })[0]; }

  function avancer(vue) {
    var t = performance.now();
    vue.entrees.forEach(function (e) {
      if (e.etat !== "attente" || t - e.depuis < CHARGEMENT_MS) return;
      oublier(e);
      e.etat = "manquante";
    });
    // Jusqu'a ce que tout soit charge, et au depart de l'animation : l'instant present
    var depart = !vue.lancee;
    if (depart) {
      vue.lancee = !vue.entrees.some(function (e) { return e.etat === "attente"; });
      vue.echeance = t + PAUSE_MS;
    }
    var liste = vue.liste = jouables(vue.entrees.map(function (e) { return e.image; }),
      function (i) { return entreeDe(vue, i).etat === "chargee"; }, maintenant(vue));
    var image = choisir(liste, vue.courante, { depart: depart, echue: t >= vue.echeance, figee: vue.figee,
      masquee: document.hidden, reduit: mouvementReduit.matches });
    if (liste.indexOf(vue.courante) < 0) vue.figee = false;   // prevision passee pendant qu'on la regardait
    // Une seule image : l'echeance avance aussi, sinon la minuterie s'emballe
    if (image !== vue.courante || t >= vue.echeance) vue.echeance = t + (image ? duree(liste, image) : S);
    vue.courante = image;
    montrer(vue, image && entreeDe(vue, image));
  }

  function montrer(vue, entree) {
    var avant = vue.affichee;
    if (avant !== entree) {
      // La nouvelle d'abord : la carte n'est jamais nue entre deux images
      if (entree) entree.couche.addTo(vue.carte);
      if (avant) avant.couche.remove();
      vue.affichee = entree || null;
      if (avant && vue.entrees.indexOf(avant) < 0) oublier(avant);
    }
    dire(vue);
  }

  function pastille(nature) {
    return el("span", "ecrad-nature" + (nature === "prévu" ? " ecrad-prevu" : ""),
      O.icone(nature === "prévu" ? "schedule" : "radar"), el("span", "", nature));
  }

  // Bandeau et avis ; ne touche au document que si le texte change
  function dire(vue) {
    var image = vue.affichee && vue.affichee.image;
    var l = annoncer(vue.entrees.map(function (e) { return e.image; }), function (i) { return entreeDe(vue, i).etat; },
      image, image && vue.cadree ? pluieVisible(vue, vue.affichee) : "", vue.limite_s, maintenant(vue));
    var cle = JSON.stringify([l, vue.detail && vue.liste.length]);
    if (cle === vue.dit) return;
    vue.dit = cle;

    vue.bandeau.classList.toggle("ecb-perimee", l.perimee);
    vue.racine.classList.toggle("ecrad-pause", l.pause);
    if (l.heure) {
      vue.bandeau.replaceChildren(
        // Une prevision n'est pas une mesure : jamais barree
        el("span", "ecrad-heure", l.nature === "prévu" ? l.heure : O.valeur(l.heure)), pastille(l.nature), el("span", "ecrad-ecart", l.ecart));
    } else vue.bandeau.replaceChildren(el("span", "ecrad-heure", "--:--"));
    vue.avis.classList.toggle("ecrad-sans-image", !l.heure);
    vue.avis.replaceChildren.apply(vue.avis, l.avis.map(function (a) {
      var pareil = a.court === a.texte;
      return el("span", "", O.icone(a.icone), el("span", pareil ? "" : "ecrad-long", a.texte),
        pareil ? null : el("span", "ecrad-court", a.court));
    }));
    if (vue.curseur) majCurseur(vue, l);
  }

  // Detail : la seule facon de parcourir les images si l'animation est refusee
  function creerCurseur(vue) {
    var c = vue.curseur = el("input", "ecrad-curseur");
    c.type = "range";
    c.min = 0;
    c.setAttribute("aria-label", "Heure de l'image");
    c.addEventListener("input", function () {
      vue.figee = true;                 // jusqu'a la fermeture du detail
      vue.courante = vue.liste[c.value] || vue.courante;
      avancer(vue);
    });
    // Sur Petit afficheur, un toucher ferme le detail
    c.addEventListener("click", function (e) { e.stopPropagation(); });
    return c;
  }

  function majCurseur(vue, l) {
    var c = vue.curseur;
    c.disabled = vue.liste.length < 2;
    c.max = Math.max(0, vue.liste.length - 1);
    c.value = Math.max(0, vue.liste.indexOf(vue.courante));
    c.setAttribute("aria-valuetext", l.heure ? l.heure + ", " + l.nature : "aucune image");
  }

  function rendre(noeud, donnees, contexte) {
    var vue = vues.get(noeud);
    if (donnees.bbox) emprise = donnees.bbox;
    var vide = !donnees.images.length || !donnees.bbox;
    // Le moteur a vide le noeud, ou la couverture a change
    if (vue && (vide || vue.racine.parentNode !== noeud || !memeZone(vue.bbox, donnees.bbox))) {
      detruire(vue);
      vue = null;
    }
    if (vide) {
      if (contexte.type === "petit" && !contexte.detail) {
        window.EcransInstruments.annoncer(noeud, window.EcransInstruments.titres.radar, "Radar indisponible", "cloud_off");
      } else noeud.replaceChildren(O.message("Radar indisponible", "cloud_off"));
      return;
    }
    var nouvelle = !vue;
    if (nouvelle) vue = creerVue(noeud, donnees, contexte);
    vue.decalage = contexte.maintenant - Date.now();
    vue.limite_s = contexte.reponse.limite_s;
    vue.zone = borner(contexte.options.zone, vue.bbox);
    recevoirImages(vue, donnees.images);
    cadrer(vue);
    avancer(vue);
    if (nouvelle) tic(vue);
  }

  // ------------------------------------------------------------------
  // Choix de la zone (editeur)
  // ------------------------------------------------------------------

  function choisirZone(noeud, bbox, zone, onChange) {
    var choisie = borner(zone, bbox) || zoneAutour(RACCOURCIS_KM[2], null);
    var propositions = raccourcis(bbox, window.__radarEnceinte);
    var cadrage = false;
    var surface = el("div", "ecr-zone-carte");
    surface.setAttribute("aria-label", "Zone montrée par le radar. Flèches pour déplacer, + et - pour zoomer.");
    var statut = el("p", "ecr-zone-statut");
    statut.setAttribute("aria-live", "polite");
    var boutons = propositions.map(function (r) {
      var b = el("button", "ecr-btn", r[0].replace(" autour du circuit", "").replace(" du circuit", ""));
      b.type = "button";
      b.setAttribute("aria-label", r[0]);
      b.addEventListener("click", function () {
        choisie = r[1];
        montrerZone();
        onChange(choisie);
      });
      return b;
    });
    var groupe = el.apply(null, ["div", "ecr-zone-raccourcis"].concat(boutons));
    groupe.setAttribute("role", "group");
    groupe.setAttribute("aria-label", "Raccourcis");
    noeud.replaceChildren(groupe, surface, statut, el("p", "ecr-aide", (bbox
      ? "En gris : hors de la couverture du radar. " : "Couverture du radar inconnue pour l'instant : la zone y sera ramenée à l'affichage. ") +
      "Un point de mesure tous les 500 m environ. " + CREDIT));

    var anime = !mouvementReduit.matches;
    var carte = L.map(surface, { zoomSnap: 0, zoomControl: false, attributionControl: false, trackResize: false,
      zoomAnimation: anime, fadeAnimation: anime, inertia: anime, maxBoundsViscosity: 1 });
    L.control.zoom({ zoomInTitle: "Zoomer", zoomOutTitle: "Dézoomer" }).addTo(carte);
    poserFond(carte);
    poserReperes(carte, bbox);

    function ecrire() {
      statut.textContent = decrire(choisie, bbox, window.__radarEnceinte) + (bbox && memeZone(choisie, bbox) ? " (toute la couverture)" : "");
      boutons.forEach(function (b, i) { b.setAttribute("aria-pressed", String(memeZone(propositions[i][1], choisie))); });
    }

    function montrerZone() {
      cadrage = true;
      carte.stop();
      carte.fitBounds(bornes(choisie), { animate: false });
      cadrage = false;
      ecrire();
    }

    function dimensionner() {
      cadrage = true;
      carte.invalidateSize({ pan: false });
      carte.setMinZoom(0);
      // On ne peut pas viser plus petit que ce que borner() garderait
      carte.setMaxZoom(carte.getBoundsZoom(bornes(zoneAutour(MIN_KM / 2, null))));
      if (bbox) carte.setMaxBounds(bornes(bbox));
      montrerZone();
      if (bbox) carte.setMinZoom(carte.getBoundsZoom(bornes(bbox)));
      cadrage = false;
    }

    carte.on("moveend", function () {
      if (cadrage) return;
      choisie = borner(zoneVue(carte), bbox);
      ecrire();
      onChange(choisie);
    });
    window.addEventListener("resize", dimensionner);
    dimensionner();

    return function () {
      window.removeEventListener("resize", dimensionner);
      carte.remove();
      noeud.replaceChildren();
    };
  }

  EcransRadar.rendre = rendre;
  EcransRadar.choisirZone = choisirZone;
  EcransRadar.emprise = function () { return emprise; };
  window.EcransRadar = EcransRadar;
  window.EcransBlocs.radar = rendre;
  if (window.EcransInstruments) window.EcransInstruments.radar = rendre;
})();
