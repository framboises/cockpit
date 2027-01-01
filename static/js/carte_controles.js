/* =====================================================================
   Controles communs des cartes de Cockpit, meme dessin que Looker :
     - en bas a droite : zoom, et a sa gauche le choix du fond (Plan, ACO, IGN) ;
     - en bas a gauche : case du carroyage, coordonnees GPS du pointeur (ou du
       centre quand la souris est hors de la carte, et au doigt), echelle, zoom.
   A charger apres leaflet.js et tuiles_ign.js, avec carte_controles.css.

   CarteControles.poser(map, { fonds: [{ nom, titre, couche }] })
     fonds   : couches deja creees ; celle qui est sur la carte est active.
               Absent : Plan / ACO / IGN crees ici, Plan affiche.
     choisir : function (fond) a la place du changement de couche (page qui
               gere elle-meme ses fonds) ; actif : function (fond) -> booleen.
   Renvoie { maj } : a appeler si `actif` change sans passer par les boutons.
   Le zoom par defaut de Leaflet est retire.
   ===================================================================== */
(function () {
  "use strict";
  if (!window.L) return;

  var LARGEUR_ETROITE = 560, LARGEUR_MOYENNE = 760, BARRE_MAX_PX = 90;
  var URL_IGN = "https://data.geopf.fr/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile&LAYER=ORTHOIMAGERY.ORTHOPHOTOS&STYLE=normal&TILEMATRIXSET=PM&FORMAT=image/jpeg&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}";

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function fondsStandard() {
    return [
      { nom: "Plan", titre: "OpenStreetMap", couche: L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { attribution: "&copy; OpenStreetMap", maxNativeZoom: 19, maxZoom: 22 }) },
      { nom: "ACO", titre: "Vue aerienne ACO", couche: L.tileLayer("/tiles/{z}/{x}/{y}.png", { attribution: "ACO", tms: true, maxZoom: 22 }) },
      { nom: "IGN", titre: "Vue aerienne IGN", couche: L.tileLayer(URL_IGN, { attribution: "IGN-F/Geoplateforme", maxNativeZoom: 19, maxZoom: 22 }) },
    ];
  }

  /* ---- carroyage : lu une fois par page, cases de 100 m ---- */
  var grille = null;
  function lireGrille() {
    if (!grille) {
      grille = fetch("/api/grid-ref").then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) { return d && d.lines && d.lines.v_lines && d.lines.h_lines ? d.lines : null; })
        .catch(function () { return null; });
    }
    return grille;
  }
  function lettres(i) {
    return (i < 26 ? "" : String.fromCharCode(64 + Math.floor(i / 26))) + String.fromCharCode(65 + i % 26);
  }
  // Meme regle que pcorg.js gridCellFromMeta ; "" hors du carroyage
  function caseDe(g, lat, lng) {
    var v = g.v_lines, h = g.h_lines, c = -1, r = -1, i;
    for (i = 0; i < v.length - 1; i++) if (lng >= v[i].lng && lng < v[i + 1].lng) { c = i - (g.col_offset || 0); break; }
    for (i = 0; i < h.length - 1; i++) if (lat <= h[i].lat && lat > h[i + 1].lat) { r = i + 1 - (g.row_offset || 0); break; }
    return c < 0 || r < 1 ? "" : lettres(c) + r;
  }

  /* ---- echelle : longueur ronde (1, 2, 5 x 10^n) tenant dans la barre ---- */
  function echelle(map) {
    var s = map.getSize(), y = s.y / 2;
    var m = map.distance(map.containerPointToLatLng([0, y]), map.containerPointToLatLng([BARRE_MAX_PX, y]));
    if (!(m > 0)) return null;
    var p = Math.pow(10, Math.floor(Math.log(m) / Math.LN10)), k = m / p, v = (k >= 5 ? 5 : k >= 2 ? 2 : 1) * p;
    return { px: Math.round(BARRE_MAX_PX * v / m), texte: v >= 1000 ? v / 1000 + " km" : v >= 1 ? v + " m" : Math.round(v * 100) + " cm" };
  }

  function controle(map, position, noeud) {
    var c = L.control({ position: position });
    c.onAdd = function () {
      L.DomEvent.disableClickPropagation(noeud);
      L.DomEvent.disableScrollPropagation(noeud);
      return noeud;
    };
    c.addTo(map);
  }

  function poser(map, o) {
    o = o || {};
    var fonds = o.fonds;
    if (!fonds) { fonds = fondsStandard(); fonds[0].couche.addTo(map); }
    if (map.zoomControl) { map.zoomControl.remove(); map.zoomControl = null; }

    /* bas droite : fonds puis zoom */
    var droite = el("div", "cc-droite"), groupe = el("div", "cc-verre cc-fonds"), zoom = el("div", "cc-verre cc-zoom");
    groupe.setAttribute("role", "group");
    groupe.setAttribute("aria-label", "Fond de carte");
    function actif(f) { return o.actif ? o.actif(f) : map.hasLayer(f.couche); }
    fonds.forEach(function (f) {
      f.bouton = el("button", "", f.nom);
      f.bouton.type = "button";
      f.bouton.title = "Fond de carte : " + (f.titre || f.nom);
      f.bouton.addEventListener("click", function () {
        if (o.choisir) o.choisir(f);
        else if (!map.hasLayer(f.couche)) {
          fonds.forEach(function (x) { if (x !== f) map.removeLayer(x.couche); });
          f.couche.addTo(map);
          if (f.couche.bringToBack) f.couche.bringToBack();
        }
        maj();
      });
      groupe.appendChild(f.bouton);
    });
    function maj() {
      fonds.forEach(function (f) { f.bouton.setAttribute("aria-pressed", actif(f) ? "true" : "false"); });
    }
    [["+", "Zoomer", "zoomIn"], ["\u2212", "Dezoomer", "zoomOut"]].forEach(function (z) {
      var b = el("button", "", z[0]);
      b.type = "button"; b.title = z[1];
      b.setAttribute("aria-label", z[1]);
      b.addEventListener("click", function (e) { map[z[2]](e.shiftKey ? 3 : 1); });
      zoom.appendChild(b);
    });
    if (fonds.length > 1) droite.appendChild(groupe);
    droite.appendChild(zoom);
    controle(map, "bottomright", droite);

    /* bas gauche : position, echelle, zoom */
    var gauche = el("div", "cc-verre cc-position"), source = el("span", "cc-source"), carreau = el("span", "cc-case");
    var gps = el("span", "cc-gps"), ech = el("span", "cc-echelle"), barre = el("i"), long = el("span"), niveau = el("span", "cc-niveau");
    carreau.title = "Case du carroyage";
    gps.title = "Latitude, longitude";
    ech.title = "Echelle";
    ech.appendChild(barre); ech.appendChild(long);
    [source, carreau, gps, ech, niveau].forEach(function (n) { gauche.appendChild(n); });
    controle(map, "bottomleft", gauche);

    var survol = null, image = 0, lignes = null;
    function position() {
      image = 0;
      if (!map._loaded) return;
      var p = (survol || map.getCenter()).wrap(), k = lignes ? caseDe(lignes, p.lat, p.lng) : "";
      source.textContent = survol ? "Pointeur" : "Centre";
      source.classList.toggle("is-pointeur", !!survol);
      carreau.textContent = k;
      carreau.hidden = !k;
      gps.textContent = p.lat.toFixed(5) + ", " + p.lng.toFixed(5);
    }
    function vue() {
      if (!map._loaded) return;
      position();
      var e = echelle(map), z = map.getZoom();
      ech.hidden = !e;
      if (e) { barre.style.width = e.px + "px"; long.textContent = e.texte; }
      niveau.textContent = "Zoom " + (Math.round(z * 10) / 10).toString().replace(".", ",");
      zoom.firstChild.disabled = z >= map.getMaxZoom();
      zoom.lastChild.disabled = z <= map.getMinZoom();
    }
    map.on("mousemove", function (e) { survol = e.latlng; if (!image) image = requestAnimationFrame(position); });
    map.on("mouseout", function () { survol = null; position(); });
    map.on("load moveend zoomend resize", vue);
    map.on("layeradd layerremove", function (e) { if (e.layer instanceof L.TileLayer) maj(); });

    function taille() { var c = map.getContainer(), l = c.clientWidth; c.classList.toggle("cc-etroit", l < LARGEUR_ETROITE); c.classList.toggle("cc-moyen", l < LARGEUR_MOYENNE); }
    map.getContainer().classList.add("cc-carte");
    map.on("resize", taille);
    map.whenReady(taille);
    lireGrille().then(function (g) { lignes = g; position(); });
    maj();
    vue();
    return { maj: maj };
  }

  window.CarteControles = { poser: poser };
})();
