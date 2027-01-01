/* =========================================================================
   Plans interieurs des batiments sur la carte des cameras (cameras_plans.py).
   Un seul batiment dessine a la fois : celui le plus proche du centre de la
   partie visible. Boite "Plan" en haut a droite de la carte : afficher /
   masquer, etage, tout le dessin. Traits en canvas, sous les cones et pins.

   CamerasPlans.create({map, box, getJSON, pad, onChange}) ->
     load()                 batiments et associations groupe -> batiment
     batimentAt(lat, lng)   batiment contenant le point (10 m de tolerance)
     etageCourant(b)        niveau affiche pour ce batiment, ou null
     masque(lat, lng, niv)  camera d'un AUTRE etage que celui affiche
     ouvrir(cle)            cadre la carte sur le batiment et affiche son plan
   ========================================================================= */
(function () {
    "use strict";

    var ZOOM_MIN = 16, ZOOM_TEXTES = 19, TEXTES_MAX = 90, TOLERANCE_M = 10;
    // Ordre = ordre de dessin ; epaisseurs pour les zooms 17 a 22
    var STYLES = {
        autre: ["#94a3b8", [0.5, 0.5, 0.6, 0.7, 0.8, 1]],
        equipement: ["#94a3b8", [0.6, 0.6, 0.7, 0.9, 1, 1.2]],
        escalier: ["#b45309", [0.4, 0.6, 0.8, 1.1, 1.4, 1.7]],
        cloison: ["#475569", [0.6, 0.8, 1, 1.4, 1.8, 2.3]],
        ouverture: ["#0284c7", [0.5, 0.7, 1, 1.3, 1.7, 2.1]],
        mur: ["#0f172a", [1, 1.4, 1.9, 2.5, 3.2, 4]],
    };

    function el(tag, cls, text) {
        var e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text !== undefined && text !== null) e.textContent = text;
        return e;
    }

    function create(o) {
        var map = o.map, T = { bats: [], liens: {}, loaded: false, on: false, tout: false, actif: null, niveaux: {}, cache: {}, seq: 0, masquees: 0 };
        var pane = map.createPane("plans");
        pane.style.zIndex = 350;
        pane.style.pointerEvents = "none";
        var rendu = L.canvas({ pane: "plans", padding: 0.3 });
        var couche = L.layerGroup().addTo(map), noms = L.layerGroup().addTo(map);
        var traits = {};

        function load() {
            return o.getJSON("/api/cameras/plans").then(function (r) {
                T.bats = r.batiments || [];
                T.liens = r.groupes || {};
                T.bats.forEach(function (b) { b.bounds = L.latLngBounds([].concat.apply([], b.contour)); });
                T.loaded = true;
                suivre();
            });
        }
        function parCle(cle) { return T.bats.filter(function (b) { return b.cle === cle; })[0] || null; }

        // Distance (m) du point au contour, 0 s'il est dedans
        function distance(b, lat, lng) {
            var kx = 111320 * Math.cos(lat * Math.PI / 180), ky = 110574, best = Infinity;
            for (var r = 0; r < b.contour.length; r++) {
                var a = b.contour[r], dedans = false;
                for (var i = 0, j = a.length - 1; i < a.length; j = i++) {
                    var x1 = (a[j][1] - lng) * kx, y1 = (a[j][0] - lat) * ky, x2 = (a[i][1] - lng) * kx, y2 = (a[i][0] - lat) * ky;
                    if ((y1 > 0) !== (y2 > 0) && 0 < (x2 - x1) * (0 - y1) / (y2 - y1) + x1) dedans = !dedans;
                    var dx = x2 - x1, dy = y2 - y1, l = dx * dx + dy * dy;
                    var t = l ? Math.max(0, Math.min(1, -(x1 * dx + y1 * dy) / l)) : 0;
                    best = Math.min(best, Math.hypot(x1 + t * dx, y1 + t * dy));
                }
                if (dedans) return 0;
            }
            return best;
        }
        function batimentAt(lat, lng) {
            var best = null, d = TOLERANCE_M;
            T.bats.forEach(function (b) {
                var x = distance(b, lat, lng);
                if (x === 0 && d > 0 || x < d) { d = x; best = b; }
            });
            return best;
        }

        function etageDe(b) {
            var n = T.niveaux[b.cle];
            if (b.etages.some(function (e) { return e.niveau === n; })) return n;
            // Rez-de-chaussee, sinon l'etage le plus proche
            return b.etages.slice().sort(function (x, y) { return Math.abs(x.niveau) - Math.abs(y.niveau); })[0].niveau;
        }
        function etageCourant(b) { return b && T.on && T.actif === b && map.getZoom() >= ZOOM_MIN ? etageDe(b) : null; }
        function masque(lat, lng, niveau) {
            if (niveau === null || niveau === undefined) return false;
            var n = etageCourant(T.actif);
            return n !== null && n !== niveau && distance(T.actif, lat, lng) < TOLERANCE_M;
        }

        // Batiment suivi : le plus proche du centre visible (volet deduit)
        function suivre() {
            var avant = T.actif, z = map.getZoom();
            T.actif = null;
            if (z >= ZOOM_MIN) {
                var s = map.getSize(), c = map.containerPointToLatLng([(o.pad() + s.x) / 2, s.y / 2]), vue = map.getBounds(), d = Infinity;
                T.bats.forEach(function (b) {
                    if (!vue.intersects(b.bounds)) return;
                    var x = distance(b, c.lat, c.lng);
                    if (x < d) { d = x; T.actif = b; }
                });
            }
            if (avant !== T.actif) { dessiner(); o.onChange(); } else styler();
            boite();
        }

        function charger(b, n) {
            var k = b.cle + "/" + n + "/" + (T.tout ? 1 : 0);
            if (!T.cache[k]) {
                T.cache[k] = o.getJSON("/api/cameras/plans/trace?batiment=" + encodeURIComponent(b.cle) + "&niveau=" + n + (T.tout ? "&tout=1" : ""));
                T.cache[k].catch(function () { delete T.cache[k]; });
            }
            return T.cache[k];
        }
        function dessiner() {
            var seq = ++T.seq, b = T.actif, n = etageCourant(b);
            T.erreur = ""; T.charge = false;
            if (n === null) { vider(); return; }
            T.charge = true;
            charger(b, n).then(function (r) {
                if (seq !== T.seq) return;
                T.charge = false;
                vider();
                L.polygon(b.contour, { pane: "plans", renderer: rendu, interactive: false, weight: 1, color: "#475569", fillColor: "#ffffff", fillOpacity: 0.86 }).addTo(couche);
                Object.keys(STYLES).forEach(function (k) {
                    if (!(r.traits[k] || []).length) return;
                    traits[k] = L.polyline(r.traits[k], { pane: "plans", renderer: rendu, interactive: false, color: STYLES[k][0], weight: 1, smoothFactor: 0.6 }).addTo(couche);
                });
                T.textes = r.textes.sort(function (x, y) { return x.p - y.p || x.t.length - y.t.length; });
                styler();
                boite();
            }).catch(function (e) {
                if (seq !== T.seq) return;
                T.charge = false; T.erreur = e.message;
                vider(); boite();
            });
        }
        function vider() { couche.clearLayers(); noms.clearLayers(); traits = {}; T.textes = []; }

        // Epaisseurs et noms de pieces selon le zoom et la vue
        function styler() {
            var i = Math.max(0, Math.min(5, Math.round(map.getZoom()) - 17));
            Object.keys(traits).forEach(function (k) {
                var w = STYLES[k][1][i];
                if (traits[k].options.weight !== w) traits[k].setStyle({ weight: w });
            });
            noms.clearLayers();
            if (!(T.textes || []).length || map.getZoom() < ZOOM_TEXTES) return;
            var s = map.getSize(), poses = [];
            for (var j = 0; j < T.textes.length && poses.length < TEXTES_MAX; j++) {
                var t = T.textes[j], p = map.latLngToContainerPoint([t.lat, t.lng]);
                if (p.x < 0 || p.y < 0 || p.x > s.x || p.y > s.y) continue;
                var w = t.t.length * 6.4 + 10, r = [p.x - w / 2, p.y - 9, p.x + w / 2, p.y + 9];
                if (poses.some(function (q) { return r[0] < q[2] && r[2] > q[0] && r[1] < q[3] && r[3] > q[1]; })) continue;
                poses.push(r);
                L.marker([t.lat, t.lng], { pane: "plans", interactive: false, keyboard: false,
                    icon: L.divIcon({ className: "cm-plan-nom", html: el("span", "", t.t), iconSize: [0, 0] }) }).addTo(noms);
            }
        }

        function changer() { dessiner(); boite(); o.onChange(); }
        function bouton(cls, texte, on, titre, fn) {
            var x = el("button", cls, texte);
            x.type = "button"; x.title = titre;
            x.setAttribute("aria-pressed", on ? "true" : "false");
            x.addEventListener("click", fn);
            return x;
        }
        // Plan d'etage (murs et porte) : Material Symbols n'en a pas, "floor" est un escalier
        function icoPlan() {
            var ns = "http://www.w3.org/2000/svg", s = document.createElementNS(ns, "svg"), p = document.createElementNS(ns, "path");
            s.setAttribute("class", "cm-plan-ico"); s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true");
            p.setAttribute("d", "M9 21H3V3h18v18h-7M3 11h8M11 3v4M21 13h-6v3");
            s.appendChild(p);
            return s;
        }
        // Une ligne : nom du batiment (afficher / masquer), etages, "Tout" ;
        // les messages dessous, seulement s'il y en a
        function boite() {
            var b = T.actif, box = o.box;
            box.hidden = !b;
            if (!b) return;
            box.textContent = "";
            var ligne = el("div", "cm-plan-ligne");
            var tg = bouton("cm-plan-toggle", "", T.on, T.on ? "Masquer le plan" : "Afficher le plan interieur (importe dans Looker)", function () { T.on = !T.on; changer(); });
            tg.appendChild(icoPlan());
            tg.appendChild(el("span", "", b.nom));
            ligne.appendChild(tg);
            box.appendChild(ligne);
            if (!T.on) return;
            var n = etageDe(b), fl = el("div", "cm-plan-etages");
            b.etages.forEach(function (e) {
                fl.appendChild(bouton("", e.nom, e.niveau === n, "Etage " + e.nom, function () { T.niveaux[b.cle] = e.niveau; changer(); }));
            });
            ligne.appendChild(fl);
            ligne.appendChild(bouton("cm-plan-tout", "Tout", T.tout, "Tout le dessin : mobilier, vehicules, exterieurs", function () { T.tout = !T.tout; changer(); }));
            var notes = el("div", "cm-plan-notes"), alerte = b.etages.filter(function (e) { return e.niveau === n; })[0].alerte;
            if (T.charge) notes.appendChild(el("small", "", "Chargement du plan..."));
            if (T.erreur) notes.appendChild(el("small", "is-warn", "Plan indisponible (" + T.erreur + ")"));
            if (T.masquees) notes.appendChild(el("small", "", T.masquees + (T.masquees > 1 ? " cameras masquees" : " camera masquee") + " : autre etage"));
            if (alerte) {
                var al = el("small", "is-warn", alerte);
                al.title = "Recaler l'etage dans Looker, avec 3 ou 4 points eloignes";
                notes.appendChild(al);
            }
            if (notes.firstChild) box.appendChild(notes);
        }

        function cadrer(cle, options) {
            var b = parCle(cle);
            if (b) map.fitBounds(b.bounds, options);
            return !!b;
        }
        map.on("moveend", suivre);
        return {
            load: load, batimentAt: batimentAt, etageCourant: etageCourant, masque: masque, cadrer: cadrer, parCle: parCle,
            ouvrir: function (cle, options) { T.on = true; if (cadrer(cle, options)) { suivre(); changer(); } },
            setMasquees: function (n) { if (T.masquees !== n) { T.masquees = n; boite(); } },
            loaded: function () { return T.loaded; }, batiments: function () { return T.bats; }, liens: function () { return T.liens; },
        };
    }

    window.CamerasPlans = { create: create };
})();
